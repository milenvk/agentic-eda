"""Unit tests for publish_fact and derived_id: an event instance published with its type, its key, and its id."""

import uuid

import pytest
from examples import PLAN_REQUESTED, REQUEST, PlanRequested

from agentic_eda import eda
from agentic_eda.broker import WireEvent
from agentic_eda.contracts import EventContract, event, render_key, stated
from agentic_eda.publishing import derived_id, publish_fact


class RecordingBroker:
    async def publish(self, event_type, source, data, id=None, attributes=None) -> WireEvent:
        return WireEvent(id="e-1", type=event_type, source=source, data=data, **(attributes or {}))


async def test_the_type_the_data_and_the_key_come_from_the_event():
    request = PlanRequested.model_validate(REQUEST)

    published = await publish_fact(RecordingBroker(), "RequestTripScript", request)

    assert published.type == PLAN_REQUESTED
    assert published.source == "RequestTripScript"
    assert published.data == REQUEST
    assert published.partitionkey == "trip-1"


async def test_the_publisher_adds_what_only_it_knows():
    request = PlanRequested.model_validate(REQUEST)
    attributes = {"correlationid": "workflow-7"}

    published = await publish_fact(RecordingBroker(), "RequestTripScript", request, attributes)

    assert published.correlationid == "workflow-7"
    assert attributes == {"correlationid": "workflow-7"}  # the caller's dictionary is left alone


async def test_an_event_declaring_no_order_is_published_without_a_key():
    @event("system.SweepDue")
    class SweepDue(EventContract):
        pass

    published = await publish_fact(RecordingBroker(), "Scheduler", SweepDue())

    assert not hasattr(published, "partitionkey")


def test_a_derived_id_repeats_for_one_cause_and_tells_the_rest_apart():
    one = derived_id("Planner", "req-1", "planning.PlanProposed", 0)

    assert one == derived_id("Planner", "req-1", "planning.PlanProposed", 0)
    assert uuid.UUID(one).version == 5 and len(one) == 36  # a fixed-length hash, whatever the depth
    others = {
        derived_id("Booking", "req-1", "planning.PlanProposed", 0),  # another component
        derived_id("Planner", "req-1", "planning.PlanRequestSuperseded", 0),  # another type
        derived_id("Planner", "req-1", "planning.PlanProposed", 1),  # the next of its type
        derived_id("Planner", "req-2", "planning.PlanProposed", 0),  # another cause
    }
    assert one not in others and len(others) == 4


async def test_a_publisher_passes_the_id_it_derived():
    request = PlanRequested.model_validate(REQUEST)

    class KeepingBroker(RecordingBroker):
        async def publish(self, event_type, source, data, id=None, attributes=None):
            return WireEvent(id=id or "generated", type=event_type, source=source, data=data, **(attributes or {}))  # fmt: skip

    derived = await publish_fact(KeepingBroker(), "Script", request, id="derived-1")
    generated = await publish_fact(KeepingBroker(), "Script", request)

    assert (derived.id, generated.id) == ("derived-1", "generated")


# --- the subject and the key handed to a publisher outside an activation


@event("planning.ItemAsked", order_per=stated)
class ItemAsked(EventContract):
    """A class with its order handed by its publisher."""

    words: str


class CountingBroker(RecordingBroker):
    def __init__(self) -> None:
        self.calls = 0

    async def publish(self, *args, **kwargs):
        self.calls += 1
        return await super().publish(*args, **kwargs)


async def test_a_publisher_hands_the_subject_and_the_order_of_a_stated_class():
    published = await publish_fact(
        RecordingBroker(), "Script", ItemAsked(words="a quiet hotel"), {"correlationid": "w-1"},
        subject="42", order_by=(42, 1),
    )  # fmt: skip

    assert (published.subject, published.partitionkey) == ("42", "[42,1]")
    assert published.partitionkey == render_key((42, 1))
    assert published.correlationid == "w-1"


@pytest.mark.parametrize("key", ["[42,1]", "a lane", 'a,b "c"', "Å:ß"])
async def test_a_key_handed_whole_as_one_value_is_published_byte_for_byte(key):
    published = await publish_fact(RecordingBroker(), "Script", ItemAsked(words="w"), order_by=(key,))  # fmt: skip

    assert published.partitionkey.encode() == key.encode()


@pytest.mark.parametrize(
    ("fact", "attributes", "handed", "message"),
    [
        (ItemAsked(words="w"), {}, {"order_by": ("",)}, "order_by"),
        (ItemAsked(words="w"), {}, {"order_by": [42, 1]}, "order_by"),
        (ItemAsked(words="w"), {"subject": "42"}, {"subject": "42", "order_by": (42,)}, "subject"),  # fmt: skip
        (ItemAsked(words="w"), {"partitionkey": "[42,1]"}, {}, "no key was handed"),
        (ItemAsked(words="w"), {}, {"subject": "", "order_by": (42,)}, "subject"),
        (PlanRequested.model_validate(REQUEST), {}, {"order_by": (42,)}, "keeps its order by its own fields"),  # fmt: skip
    ],
    ids=["an empty key", "a list", "a subject twice", "a key in the attributes alone",
         "an empty subject", "a key for a class ordered by its fields"],
)  # fmt: skip
async def test_what_cannot_be_published_is_refused_before_the_broker_is_called(fact, attributes, handed, message):  # fmt: skip
    broker = CountingBroker()

    with pytest.raises(TypeError, match=message):
        await publish_fact(broker, "Script", fact, attributes, **handed)
    assert broker.calls == 0


async def test_a_publisher_outside_an_activation_has_no_cause_to_echo():
    broker = CountingBroker()

    with pytest.raises(TypeError, match="echo"):
        await publish_fact(broker, "Script", ItemAsked(words="w"), order_by=(42,), echo=eda.echo("subject"))  # fmt: skip
    assert broker.calls == 0


async def test_a_subject_alone_leaves_the_key_to_the_class():
    @event("system.SweepDue")
    class SweepDue(EventContract):
        pass

    keyed = await publish_fact(RecordingBroker(), "Script", PlanRequested.model_validate(REQUEST), subject="trip-1")  # fmt: skip
    unkeyed = await publish_fact(RecordingBroker(), "Script", SweepDue(), subject="sweep-3")

    assert (keyed.subject, keyed.partitionkey) == ("trip-1", "trip-1")
    assert unkeyed.subject == "sweep-3" and not hasattr(unkeyed, "partitionkey")


async def test_the_fields_key_wins_over_a_key_in_the_attributes_as_before():
    published = await publish_fact(
        RecordingBroker(),
        "Script",
        PlanRequested.model_validate(REQUEST),
        {"partitionkey": "other"},
    )

    assert published.partitionkey == "trip-1"
