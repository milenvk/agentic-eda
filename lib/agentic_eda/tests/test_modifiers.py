"""The subject and the key of a published fact: ``subject=``, ``order_by=`` and ``echo=``.

Each modifier is handed at the component (``attach``, and the ``Activator`` it builds) or at
the publish (``answer`` and ``eda.publish``), takes the same values and the same checks at
both, and is refused by the same table: a ``TypeError`` where the component is built, a
``RejectedAnswer`` before the commit where a fact is handed. For each attribute of each fact
the publish's source wins, then the component's, then the default. The broker, the journal
and its store are the in-memory adapters, and each activator is attached as an application
attaches one.
"""

from contextlib import asynccontextmanager

import pytest
from pydantic import BaseModel
from starlette.applications import Starlette

from agentic_eda import connect, eda
from agentic_eda.activator import Activator, RejectedAnswer
from agentic_eda.broker import InvalidEventFormat, WireEvent, filled
from agentic_eda.contracts import render_key
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.memory_journal import InMemoryJournal
from agentic_eda.publishing import derived_id
from agentic_eda.reports import received
from agentic_eda.state import StaleVersion

ITEM_ASKED = "planning.ItemAsked"
ITEM_PLANNED = "planning.ItemPlanned"
TRIP_OPENED = "booking.TripOpened"
TRIP_NOTED = "booking.TripNoted"
TRIP_KEPT = "booking.TripKept"
WISH_NOTED = "booking.WishNoted"


@eda.event(ITEM_ASKED, order_per=eda.stated)
class ItemAsked(eda.EventContract):
    """A request about one item of a trip, its order handed by its publisher."""

    words: str


@eda.event(ITEM_PLANNED, order_per=eda.stated)
class ItemPlanned(eda.EventContract):
    words: str


@eda.event(TRIP_OPENED)
class TripOpened(eda.EventContract):
    origin: str


@eda.event(TRIP_NOTED, order_per="trip_id")
class TripNoted(eda.EventContract):
    trip_id: int


@eda.event(TRIP_KEPT, order_per="trip_id")
class TripKept(eda.EventContract):
    trip_id: int


@eda.event(WISH_NOTED)
class WishNoted(eda.EventContract):
    """An event keeping no order."""

    words: str


class Trip(BaseModel):
    trip_id: int
    asked: int = 0


@pytest.fixture
def journal() -> InMemoryJournal:
    return InMemoryJournal("BookingAgent", "trips")


@pytest.fixture
def broker(monkeypatch, journal) -> InMemoryBroker:
    broker = InMemoryBroker()

    @asynccontextmanager
    async def fake_event_broker(client_name, start="now"):
        yield broker

    @asynccontextmanager
    async def fake_journal(client_name, created_table=None):
        yield journal

    monkeypatch.setattr(connect, "event_broker", fake_event_broker)
    monkeypatch.setattr(connect, "journal", fake_journal)
    return broker


def planner(agent, produces=(ItemPlanned,), **modifiers) -> Activator:
    """An agent with no state, answering a request about an item."""
    return Activator(agent, consumes=eda.consumes(ItemAsked), produces=eda.produces(*produces), source="Planner", **modifiers)  # fmt: skip


def booking(agent, produces=(ItemAsked, TripKept, WishNoted), **modifiers) -> Activator:
    """An agent with a state: a trip, opened by one event and named by the other."""
    return Activator(
        agent,
        consumes=eda.consumes(TripOpened, TripNoted),
        produces=eda.produces(*produces),
        state=eda.state(Trip, key="trip_id", created_by=[TripOpened]),
        source="BookingAgent",
        **modifiers,
    )


def asked(**attributes) -> WireEvent:
    return filled(ITEM_ASKED, "Booking", {"words": "a quiet hotel"}, id="ask-1", attributes=attributes)  # fmt: skip


def noted(trip_id: int, **attributes) -> WireEvent:
    return filled(TRIP_NOTED, "Elsewhere", {"trip_id": trip_id}, id="note-1", attributes=attributes)  # fmt: skip


async def a_trip(journal) -> int:
    store = journal.state_store
    trip_id = await store.create("seed")
    await store.commit(trip_id, {}, 0, "seed")
    return trip_id


async def activate(activator, broker, event: WireEvent) -> list[WireEvent]:
    """Hand one event to the activator, as the broker does, raising what it raises."""
    async with activator.running():
        await activator.activate(event)
    return broker.published


def answering(*facts, **handed):
    async def agent(request):
        eda.activation().answer(*facts, **handed)

    return agent


def returning(*facts):
    async def agent(request):
        return list(facts)

    return agent


PLANNED = ItemPlanned(words="a hotel by the sea")
WISH = WishNoted(words="a quiet room")
KEYED = {"subject": "42", "partitionkey": "[42,1]", "correlationid": "w-1"}


# --- the defaults


async def test_a_fact_of_an_agent_with_a_state_carries_the_states_id_as_its_subject(broker, journal):  # fmt: skip
    trip_id = await a_trip(journal)

    (fact,) = await activate(booking(answering(WISH)), broker, noted(trip_id))

    assert fact.subject == str(trip_id) and not hasattr(fact, "partitionkey")


async def test_a_fact_answering_an_event_that_creates_the_state_carries_the_new_states_id(broker, journal):  # fmt: skip
    opened = filled(TRIP_OPENED, "Script", {"origin": "NYC"}, id="open-1")

    (fact,) = await activate(booking(answering(WISH)), broker, opened)

    assert fact.subject == "1"  # the id of the trip created for the event, named by no other event


async def test_a_fact_of_an_agent_with_no_state_carries_no_subject_unless_one_is_handed(broker):
    async def agent(request):
        eda.activation().answer(WISH)
        eda.activation().answer(WISH, subject="wishes-3")

    plain, handed = await activate(planner(agent, produces=(WishNoted,)), broker, asked(**KEYED))

    assert plain.subject is None and handed.subject == "wishes-3"


async def test_a_fact_of_a_class_ordered_by_its_fields_carries_its_fields_key(broker, journal):
    trip_id = await a_trip(journal)

    (fact,) = await activate(booking(answering(TripKept(trip_id=trip_id))), broker, noted(trip_id))

    assert fact.partitionkey == str(trip_id)


# --- the precedence: the publish, then the component, then the default


@pytest.mark.parametrize(
    ("component", "publish", "subject", "key"),
    [
        ({"echo": eda.echo("subject", "partitionkey")}, {"subject": "7"}, "7", "[42,1]"),
        ({"subject": "7"}, {"echo": eda.echo("subject"), "order_by": (9,)}, "42", "9"),
        ({"echo": eda.echo("subject", "partitionkey")}, {"order_by": (9, 2)}, "42", "[9,2]"),
        ({"order_by": (9, 2)}, {"echo": eda.echo("partitionkey")}, None, "[42,1]"),
    ],
    ids=[
        "the component's echo, the publish's subject",
        "the component's subject, the publish's echo",
        "the component's echo, the publish's order",
        "the component's order, the publish's echo",
    ],
)
async def test_the_publish_wins_its_attribute_and_the_other_comes_from_the_component(broker, component, publish, subject, key):  # fmt: skip
    (fact,) = await activate(planner(answering(PLANNED, **publish), **component), broker, asked(**KEYED))  # fmt: skip

    assert (fact.subject, fact.partitionkey) == (subject, key)


async def test_a_publish_naming_one_attribute_leaves_the_other_to_its_default(broker, journal):
    trip_id = await a_trip(journal)
    agent = answering(ItemAsked(words="w"), order_by=(trip_id, 1))

    (fact,) = await activate(booking(agent), broker, noted(trip_id))

    assert (fact.subject, fact.partitionkey) == (str(trip_id), f"[{trip_id},1]")


async def test_a_stated_fact_with_no_key_at_either_level_is_refused_before_the_commit(broker, journal):  # fmt: skip
    trip_id = await a_trip(journal)

    with pytest.raises(RejectedAnswer, match="ItemAsked.*no key was handed"):
        await activate(booking(answering(ItemAsked(words="w"), subject="7")), broker, noted(trip_id))  # fmt: skip
    assert broker.published == []
    assert await journal.state_store.load(trip_id) == ({}, 1)


async def test_a_subject_at_the_component_wins_over_the_states_id_on_every_fact(broker, journal):
    opened = filled(TRIP_OPENED, "Script", {"origin": "NYC"}, id="open-1")

    (fact,) = await activate(booking(answering(WISH), subject="trips"), broker, opened)

    assert fact.subject == "trips"


async def test_an_order_at_the_component_puts_every_fact_in_one_lane(broker):
    agent = answering(PLANNED, ItemPlanned(words="a cabin"))

    facts = await activate(planner(agent, order_by=("plans",)), broker, asked())

    assert [fact.partitionkey for fact in facts] == ["plans", "plans"]


# --- the echo


@pytest.mark.parametrize("level", ["component", "publish"])
async def test_an_echo_copies_the_causes_subject_and_key(broker, level):
    echo = {"echo": eda.echo("subject", "partitionkey")}
    activator = planner(answering(PLANNED, **echo)) if level == "publish" else planner(answering(PLANNED), **echo)  # fmt: skip

    (fact,) = await activate(activator, broker, asked(**KEYED))

    assert (fact.subject, fact.partitionkey) == ("42", "[42,1]")
    assert (fact.correlationid, fact.causationid) == ("w-1", "ask-1")


@pytest.mark.parametrize("level", ["component", "publish"])
async def test_an_echo_of_a_cause_with_no_subject_gives_a_fact_with_none(broker, journal, level):
    trip_id = await a_trip(journal)
    echo = {"echo": eda.echo("subject")}
    agent = answering(WISH, **echo) if level == "publish" else answering(WISH)
    activator = booking(agent) if level == "publish" else booking(agent, **echo)

    (fact,) = await activate(activator, broker, noted(trip_id))

    assert fact.subject is None  # the state's id, the default, does not step in


@pytest.mark.parametrize(
    "attributes",
    [{}, {"partitionkey": ""}, {"partitionkey": 42}],
    ids=["no key", "an empty key", "a key of no text"],
)
async def test_an_echo_of_the_key_at_the_component_parks_a_cause_without_one_before_the_agent_runs(broker, attributes):  # fmt: skip
    invoked = []

    async def agent(request):
        invoked.append(request)
        return PLANNED

    with pytest.raises(InvalidEventFormat, match=f"{ITEM_ASKED} ask-1 .*partitionkey"):
        await activate(planner(agent, echo=eda.echo("partitionkey")), broker, asked(**attributes))
    assert invoked == [] and broker.published == []


@pytest.mark.parametrize(
    "attributes",
    [{}, {"partitionkey": ""}, {"partitionkey": 42}],
    ids=["no key", "an empty key", "a key of no text"],
)
async def test_an_echo_of_the_key_at_the_publish_refuses_a_cause_without_one_before_the_commit(broker, journal, attributes):  # fmt: skip
    trip_id = await a_trip(journal)
    invoked = []

    async def agent(request):
        invoked.append(request)
        eda.activation().state.asked += 1
        eda.activation().answer(ItemAsked(words="w"), echo=eda.echo("partitionkey"))

    with pytest.raises(InvalidEventFormat, match=f"{TRIP_NOTED} note-1 .*partitionkey"):
        await activate(booking(agent), broker, noted(trip_id, **attributes))
    assert len(invoked) == 1  # the agent ran: the publish's echo is known once it is handed
    assert broker.published == []
    assert await journal.state_store.load(trip_id) == ({}, 1)


async def test_an_echo_of_the_key_through_publish_raises_in_the_agents_frame(broker):
    caught = []

    async def agent(request):
        try:
            await eda.publish(PLANNED, echo=eda.echo("partitionkey"))
        except InvalidEventFormat as error:
            caught.append(error)  # the agent's to handle: the library adds nothing for it
        return ItemPlanned(words="a cabin")

    (answered,) = await activate(planner(agent, order_by=(1,)), broker, asked())

    assert len(caught) == 1 and f"{ITEM_ASKED} ask-1" in str(caught[0]) and "partitionkey" in str(caught[0])  # fmt: skip
    assert answered.data == {"words": "a cabin"}  # the call published nothing


async def test_an_event_both_malformed_and_keyless_is_refused_for_its_data_alone(broker, caplog):
    activator = planner(returning(PLANNED), echo=eda.echo("partitionkey"))
    malformed = filled(ITEM_ASKED, "Script", {"word": 3}, id="ask-1", attributes={"correlationid": "w-1"})  # fmt: skip

    with pytest.raises(InvalidEventFormat, match="never validates") as refused:
        await activate(activator, broker, malformed)

    assert "partitionkey" not in str(refused.value)
    assert "words" in caplog.text and "partitionkey" not in caplog.text
    with pytest.raises(InvalidEventFormat, match="partitionkey"):  # the same event made valid
        await activate(activator, broker, asked(correlationid="w-1"))


@pytest.mark.parametrize(
    "names",
    [("id",), ("causationid",), ("correlationid",), ("type",), ("source",), ("time",),
     ("contextpath",), ("identitytoken",), ("subject", "subject"), ()],
)  # fmt: skip
def test_an_echo_names_subject_and_partitionkey_alone_once_each_at_the_component(names):
    with pytest.raises(TypeError, match="echo"):
        planner(returning(PLANNED), echo=eda.echo(*names))


@pytest.mark.parametrize(
    "names",
    [("id",), ("causationid",), ("correlationid",), ("type",), ("source",), ("time",),
     ("contextpath",), ("identitytoken",), ("subject", "subject"), ()],
)  # fmt: skip
async def test_an_echo_names_subject_and_partitionkey_alone_once_each_at_the_publish(broker, names):  # fmt: skip
    with pytest.raises(RejectedAnswer, match="echo"):
        await activate(planner(answering(PLANNED, echo=eda.echo(*names))), broker, asked(**KEYED))
    assert broker.published == []


async def test_an_echo_is_what_eda_echo_returns(broker):
    with pytest.raises(TypeError, match="eda.echo"):
        planner(returning(PLANNED), echo=("subject",))
    with pytest.raises(RejectedAnswer, match="eda.echo"):
        await activate(planner(answering(PLANNED, echo="subject")), broker, asked(**KEYED))


# --- the refusals, at each level


BAD_SUBJECTS = ["", 42]
BAD_ORDERS = [[42, 1], (), (True, 1), 42, 1.5, (None,), (1.5,), ("",)]
TWO_SOURCES = [
    {"subject": "7", "echo": eda.echo("subject")},
    {"order_by": (7,), "echo": eda.echo("partitionkey")},
]


@pytest.mark.parametrize("subject", BAD_SUBJECTS)
def test_a_subject_of_no_text_is_refused_at_the_component(subject):
    with pytest.raises(TypeError, match="subject"):
        planner(returning(PLANNED), subject=subject)


@pytest.mark.parametrize("subject", BAD_SUBJECTS)
async def test_a_subject_of_no_text_is_refused_at_the_publish_before_the_commit(broker, journal, subject):  # fmt: skip
    trip_id = await a_trip(journal)

    with pytest.raises(RejectedAnswer, match="subject"):
        await activate(booking(answering(WISH, subject=subject)), broker, noted(trip_id))
    assert broker.published == [] and await journal.state_store.load(trip_id) == ({}, 1)


@pytest.mark.parametrize("order_by", BAD_ORDERS)
def test_an_order_with_no_key_is_refused_at_the_component(order_by):
    with pytest.raises(TypeError, match="order_by"):
        planner(returning(PLANNED), order_by=order_by)


@pytest.mark.parametrize("order_by", BAD_ORDERS)
async def test_an_order_with_no_key_is_refused_at_the_publish_before_the_commit(broker, journal, order_by):  # fmt: skip
    trip_id = await a_trip(journal)

    with pytest.raises(RejectedAnswer, match="order_by"):
        await activate(booking(answering(ItemAsked(words="w"), order_by=order_by)), broker, noted(trip_id))  # fmt: skip
    assert broker.published == [] and await journal.state_store.load(trip_id) == ({}, 1)


@pytest.mark.parametrize("handed", TWO_SOURCES, ids=["subject", "partitionkey"])
def test_one_attribute_from_two_sources_is_refused_at_the_component(handed):
    with pytest.raises(TypeError, match="two sources"):
        planner(returning(PLANNED), **handed)


@pytest.mark.parametrize("handed", TWO_SOURCES, ids=["subject", "partitionkey"])
async def test_one_attribute_from_two_sources_is_refused_at_the_publish(broker, handed):
    with pytest.raises(RejectedAnswer, match="two sources"):
        await activate(planner(answering(PLANNED, **handed)), broker, asked(**KEYED))
    assert broker.published == []


@pytest.mark.parametrize("handed", [{"order_by": (1,)}, {"echo": eda.echo("partitionkey")}])
def test_a_key_at_the_component_of_an_agent_producing_a_class_ordered_otherwise_is_refused(handed):  # fmt: skip
    for produces in [(ItemPlanned, TripKept), (ItemPlanned, WishNoted, eda.Nothing)]:
        with pytest.raises(TypeError, match="name the source at the publish"):
            planner(returning(PLANNED), produces=produces, **handed)
    # Nothing among the classes changes nothing.
    planner(returning(PLANNED), produces=(ItemPlanned, eda.Nothing), **handed)


@pytest.mark.parametrize("handed", [{"order_by": (1,)}, {"echo": eda.echo("partitionkey")}])
async def test_a_key_at_the_publish_for_a_fact_ordered_otherwise_is_refused(broker, journal, handed):  # fmt: skip
    trip_id = await a_trip(journal)
    mixed = answering(ItemAsked(words="w"), TripKept(trip_id=trip_id), **handed)

    with pytest.raises(RejectedAnswer, match="TripKept keeps its order by its own fields"):
        await activate(booking(mixed), broker, noted(trip_id, partitionkey="k"))
    assert broker.published == []


async def test_a_subject_at_the_publish_applies_to_facts_of_every_order(broker, journal):
    trip_id = await a_trip(journal)
    agent = answering(TripKept(trip_id=trip_id), WISH, subject="7")

    keyed, unkeyed = await activate(booking(agent), broker, noted(trip_id))

    assert (keyed.subject, keyed.partitionkey) == ("7", str(trip_id))
    assert unkeyed.subject == "7" and not hasattr(unkeyed, "partitionkey")


@pytest.mark.parametrize("handed", [{"subject": "7"}, {"order_by": (1,)}, {"echo": eda.echo("subject")}])  # fmt: skip
def test_modifiers_at_the_component_of_an_agent_producing_nothing_are_refused(handed):
    with pytest.raises(TypeError, match="nothing to apply to"):
        Activator(returning(), consumes=eda.consumes(ItemAsked), produces=eda.produces(), source="Planner", **handed)  # fmt: skip


@pytest.mark.parametrize("handed", [{"subject": "7"}, {"echo": eda.echo("subject")}])
async def test_modifiers_handed_with_nothing_are_refused(broker, handed):
    agent = answering(eda.Nothing(reason="nothing to plan"), **handed)

    with pytest.raises(RejectedAnswer, match="Nothing"):
        await activate(planner(agent, produces=(ItemPlanned, eda.Nothing)), broker, asked(**KEYED))


@pytest.mark.parametrize(
    "handed",
    [{"subject": "42"}, {"order_by": (42, 1)}, {"echo": eda.echo("subject")}],
    ids=["subject", "order_by", "echo"],
)
async def test_a_modifier_handed_with_no_fact_is_refused_by_the_call(broker, handed):
    refused = []

    async def agent(request):
        running = eda.activation()
        running.answer()  # no fact and no modifier: nothing, as before
        try:
            running.answer(**handed)
        except RejectedAnswer as error:
            refused.append(error)
        running.answer(PLANNED)

    await activate(planner(agent, order_by=(1,)), broker, asked())

    assert len(refused) == 1 and next(iter(handed)) in str(refused[0])


# --- the records beside the facts


async def test_each_fact_keeps_the_keywords_of_its_own_call_even_where_facts_are_equal(broker):
    async def agent(request):
        running = eda.activation()
        running.answer(ItemPlanned(words="same"), subject="first", order_by=(1,))
        running.answer(ItemPlanned(words="same"), subject="second", order_by=(2,))

    first, second = await activate(planner(agent), broker, asked())

    assert first.data == second.data
    assert [(first.subject, first.partitionkey), (second.subject, second.partitionkey)] == [("first", "1"), ("second", "2")]  # fmt: skip


async def test_facts_of_one_call_share_its_keywords_and_calls_differ(broker):
    async def agent(request):
        running = eda.activation()
        running.answer(PLANNED, ItemPlanned(words="a cabin"), order_by=(1,))
        running.answer(ItemPlanned(words="a barn"), subject="s", order_by=(2,))

    facts = await activate(planner(agent), broker, asked())

    assert [(fact.subject, fact.partitionkey) for fact in facts] == [(None, "1"), (None, "1"), ("s", "2")]  # fmt: skip


async def test_publish_is_resolved_and_checked_as_an_answer_is(broker):
    refused = []

    async def agent(request):
        await eda.publish(PLANNED, subject="s", order_by=(5,))
        try:
            await eda.publish(PLANNED, subject="")
        except RejectedAnswer as error:
            refused.append(error)
        return PLANNED

    first, answered = await activate(planner(agent, echo=eda.echo("partitionkey")), broker, asked(**KEYED))  # fmt: skip

    assert (first.subject, first.partitionkey) == ("s", "5")
    assert (answered.subject, answered.partitionkey) == (None, "[42,1]")
    assert len(refused) == 1 and "subject" in str(refused[0])


async def test_a_returned_answer_takes_the_components_modifiers_and_the_defaults(broker, journal):
    trip_id = await a_trip(journal)
    agent = returning(ItemAsked(words="w"), ItemPlanned(words="v"))

    asking, planning = await activate(
        booking(agent, produces=(ItemAsked, ItemPlanned), echo=eda.echo("partitionkey")),
        broker, noted(trip_id, partitionkey="[7,1]"),
    )  # fmt: skip

    assert (asking.subject, asking.partitionkey) == (str(trip_id), "[7,1]")
    assert (planning.subject, planning.partitionkey) == (str(trip_id), "[7,1]")


async def test_the_keywords_leave_the_facts_answered_and_their_ids_as_they_are(broker):
    seen = []

    async def agent(request):
        running = eda.activation()
        ids = running.ids_of([PLANNED, PLANNED])
        running.answer(PLANNED, subject="s", order_by=(1,))
        running.answer(PLANNED)
        seen.append((ids, list(running.answered)))

    facts = await activate(planner(agent, order_by=(9,)), broker, asked())

    ((ids, answered),) = seen
    assert answered == [PLANNED, PLANNED]
    assert ids == [fact.id for fact in facts]
    assert ids[0] == derived_id("Planner", "ask-1", ITEM_PLANNED, 0)


async def test_a_rerun_after_a_refused_commit_states_the_same_subject_key_and_ids(broker, journal, monkeypatch):  # fmt: skip
    trip_id = await a_trip(journal)
    store = journal.state_store
    commit, refusals = store.commit, [1]

    async def refused_once(*args):
        if refusals:
            refusals.pop()
            raise StaleVersion("another replica committed first")
        return await commit(*args)

    monkeypatch.setattr(store, "commit", refused_once)
    agent = answering(ItemAsked(words="w"), order_by=(trip_id, 1))

    (fact,) = await activate(booking(agent, subject="trips"), broker, noted(trip_id))

    assert (fact.subject, fact.partitionkey) == ("trips", f"[{trip_id},1]")
    assert fact.id == derived_id("BookingAgent", "note-1", ITEM_ASKED, 0)


async def test_a_redelivery_states_the_same_subject_key_and_ids(broker):
    activator = planner(returning(PLANNED), echo=eda.echo("subject", "partitionkey"))

    async with activator.running():
        await activator.activate(asked(**KEYED))
        await activator.activate(asked(**KEYED))  # the same event, delivered again

    first, again = broker.published
    assert (first.id, first.subject, first.partitionkey) == (again.id, again.subject, again.partitionkey)  # fmt: skip
    assert (first.subject, first.partitionkey) == ("42", "[42,1]")


async def test_two_activators_of_one_component_each_keep_their_own_modifiers(broker):
    app = Starlette()
    one = eda.attach(app, returning(PLANNED), consumes=eda.consumes(ItemAsked), produces=eda.produces(ItemPlanned), source="Planner", subject="one", order_by=(1,))  # fmt: skip
    two = eda.attach(app, returning(PLANNED), consumes=eda.consumes(ItemAsked), produces=eda.produces(ItemPlanned), source="Planner", echo=eda.echo("subject", "partitionkey"))  # fmt: skip

    for activator in (one, two):
        async with activator.running():
            await activator.activate(asked(**KEYED))

    first, second = broker.published
    assert (first.subject, first.partitionkey) == ("one", "1")
    assert (second.subject, second.partitionkey) == ("42", "[42,1]")


async def test_the_report_of_a_received_fact_takes_no_modifier(broker):
    (fact,) = await activate(planner(returning(PLANNED), subject="plans", order_by=(3,)), broker, asked())  # fmt: skip

    report = received(fact, "Booking", "booking-1")

    assert report.partitionkey == render_key((3,))  # the received fact's own key, kept
    assert report.subject is None and report.causationid == fact.id
