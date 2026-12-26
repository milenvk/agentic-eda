"""Where each consumed event locates the id of the agent's state: a field of its data by
default, or the field or the attribute named for its class in ``key_for``.

Every declaration is checked where it is made or where the activator is built, and a value
unusable by an activation is an invalid event naming the event and the locator. The broker, the
journal and its store are the in-memory adapters.
"""

from contextlib import asynccontextmanager

import pytest
from pydantic import BaseModel

from agentic_eda import connect, eda
from agentic_eda.activator import Activator
from agentic_eda.broker import InvalidEventFormat
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.memory_journal import InMemoryJournal

TRIP_REQUESTED = "booking.TripRequested"
PLAN_PROPOSED = "planning.PlanProposed"
TRIP_NOTED = "booking.TripNoted"
TRIP_RECORDED = "booking.TripRecorded"


@eda.event(TRIP_REQUESTED)
class TripRequested(eda.EventContract):
    origin: str


@eda.event(PLAN_PROPOSED)
class PlanProposed(eda.EventContract):
    """An answer naming its trip in an attribute alone."""

    alternatives: list[str]


@eda.event(TRIP_NOTED)
class TripNoted(eda.EventContract):
    """An event naming its trip in a field of another name."""

    booked_trip: int | None


@eda.event(TRIP_RECORDED, order_per="trip_id")
class TripRecorded(eda.EventContract):
    trip_id: int
    plans: int


class Trip(BaseModel):
    trip_id: int
    plans: int = 0


async def booking(request):
    trip = eda.activation().state
    trip.plans += 1
    return TripRecorded(trip_id=trip.trip_id, plans=trip.plans)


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


def booking_agent(key_for, consumes=(TripRequested, PlanProposed, TripNoted)) -> Activator:
    return Activator(
        booking,
        consumes=eda.consumes(*consumes),
        produces=eda.produces(TripRecorded),
        state=eda.state(Trip, key="trip_id", key_for=key_for, created_by=[TripRequested]),
        source="BookingAgent",
    )


LOCATORS = {PlanProposed: eda.attribute("subject"), TripNoted: eda.field("booked_trip")}


async def a_trip(journal) -> int:
    store = journal.state_store
    trip_id = await store.create("seed")
    await store.commit(trip_id, {}, 0, "seed")
    return trip_id


# --- the declaration


def test_the_key_names_the_states_own_field_by_its_name_or_as_a_field():
    assert eda.state(Trip, key="trip_id").key == "trip_id"
    assert eda.state(Trip, key=eda.field("trip_id")).key == "trip_id"


def test_the_key_is_never_an_attribute():
    with pytest.raises(TypeError, match="key names a field of the state"):
        eda.state(Trip, key=eda.attribute("subject"))


@pytest.mark.parametrize("name", ["subject", "id", "time", "correlationid", "causationid", "partitionkey"])  # fmt: skip
def test_an_attribute_is_a_context_attribute_or_one_of_the_librarys_extensions(name):
    assert eda.attribute(name).name == name


@pytest.mark.parametrize("name", ["identitytoken", "contextpath", "tripid", ""])
def test_any_other_attribute_is_refused(name):
    with pytest.raises(TypeError, match="neither a context attribute nor an extension of the library"):  # fmt: skip
        eda.attribute(name)


def test_a_class_both_locating_the_state_and_creating_it_is_refused():
    with pytest.raises(TypeError, match=r"TripRequested.*both in key_for and in created_by"):
        eda.state(Trip, key="trip_id", key_for={TripRequested: eda.attribute("subject")}, created_by=[TripRequested])  # fmt: skip


def test_key_for_maps_an_event_class_to_a_locator():
    with pytest.raises(TypeError, match="not an @event class"):
        eda.state(Trip, key="trip_id", key_for={Trip: eda.attribute("subject")})
    with pytest.raises(TypeError, match="eda.field"):
        eda.state(Trip, key="trip_id", key_for={PlanProposed: "subject"})


def test_a_class_in_key_for_not_consumed_by_the_agent_is_refused():
    with pytest.raises(TypeError, match=r"key_for names \['TripNoted'\], not consumed by the agent"):  # fmt: skip
        booking_agent(LOCATORS, consumes=(TripRequested, PlanProposed))


def test_a_field_not_declared_by_its_class_is_refused_when_the_activator_is_built():
    with pytest.raises(TypeError, match=r"TripNoted has no field 'trip'"):
        booking_agent({**LOCATORS, TripNoted: eda.field("trip")})
    with pytest.raises(TypeError, match=r"\['PlanProposed'\] carry no 'trip_id'"):
        # The default for a class not in key_for: a field of the key's name.
        booking_agent({TripNoted: eda.field("booked_trip")})


# --- the activation


async def test_each_event_locates_its_trip_as_its_class_declares(broker, journal):
    trip_id = await a_trip(journal)

    async with booking_agent(LOCATORS).running():
        await broker.publish(PLAN_PROPOSED, "Planner", {"alternatives": ["by train"]}, attributes={"subject": str(trip_id)})  # fmt: skip
        await broker.publish(TRIP_NOTED, "Elsewhere", {"booked_trip": trip_id})
        await broker.settled()

    assert [event.data for event in broker.of_type(TRIP_RECORDED)] == [
        {"trip_id": trip_id, "plans": 1},
        {"trip_id": trip_id, "plans": 2},
    ]
    assert broker.failed == [] and broker.unprocessable == []


@pytest.mark.parametrize(
    ("event_type", "data", "attributes", "message"),
    [
        (PLAN_PROPOSED, {"alternatives": []}, {}, "its attribute subject is missing or null"),
        (TRIP_NOTED, {"booked_trip": None}, {}, "its field booked_trip is missing or null"),
        (
            PLAN_PROPOSED,
            {"alternatives": []},
            {"subject": "seven"},
            "its attribute subject 'seven' is no id",
        ),
    ],
    ids=["a missing attribute", "a null field", "a value int() refuses"],
)
async def test_a_value_locating_no_state_is_an_invalid_event_naming_the_event_and_its_locator(broker, journal, event_type, data, attributes, message):  # fmt: skip
    async with booking_agent(LOCATORS).running():
        event = await broker.publish(event_type, "Elsewhere", data, attributes=attributes)
        await broker.settled()

    ((refused, error),) = broker.unprocessable
    assert refused.id == event.id and isinstance(error, InvalidEventFormat)
    assert str(error).startswith(f"{event_type} {event.id} names no Trip")
    assert message in str(error)
    assert broker.failed == [] and broker.of_type(TRIP_RECORDED) == []
