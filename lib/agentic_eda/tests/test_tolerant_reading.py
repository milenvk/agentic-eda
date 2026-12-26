"""A fact is built strictly and read tolerantly: an event at the boundary and a state at its load.

Every event class refuses an undeclared field where it is built, by its base, and so may a
state's class, with ``extra="forbid"``; the activator still reads an event or a stored document
holding one, as a consumer of an earlier build must. The examples are the library's own, driven through an
activator on the in-memory broker, journal and store.
"""

from contextlib import asynccontextmanager

import pytest
from pydantic import BaseModel, ValidationError, computed_field

from agentic_eda import connect, eda
from agentic_eda.activator import Activator, RejectedAnswer
from agentic_eda.contracts import data_of
from agentic_eda.envelope import ContextAttributes
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.memory_journal import InMemoryJournal

ROOM_ASKED = "lodging.RoomAsked"
ROOM_HELD = "lodging.RoomHeld"
STAY_OPENED = "lodging.StayOpened"
NIGHT_ADDED = "lodging.NightAdded"
STAY_NOTED = "lodging.StayNoted"


class Room(BaseModel, extra="forbid"):
    beds: int


class View(BaseModel):  # no configuration: an undeclared key inside it is ignored
    side: str


@eda.event(ROOM_ASKED, order_per="trip_id")
class RoomAsked(eda.EventContract):
    trip_id: int
    room: Room
    view: View | None


@eda.event(ROOM_HELD, order_per="trip_id")
class RoomHeld(eda.EventContract):
    trip_id: int
    beds: int


ASKED = {"trip_id": 7, "room": {"beds": 2}, "view": {"side": "sea"}}


@eda.event(STAY_OPENED)
class StayOpened(eda.EventContract):
    guest: str


@eda.event(NIGHT_ADDED, order_per="stay_id")
class NightAdded(eda.EventContract):
    stay_id: int


@eda.event(STAY_NOTED, order_per="stay_id")
class StayNoted(eda.EventContract):
    stay_id: int
    nights: int


class Bed(BaseModel, extra="forbid"):
    kind: str


class Stay(BaseModel, extra="forbid"):
    stay_id: int
    nights: int = 0
    bed: Bed | None = None


class Counted(BaseModel, extra="forbid"):
    stay_id: int
    nights: int = 0

    @computed_field
    @property
    def long(self) -> bool:
        return self.nights > 2


class Tracked(BaseModel):  # no configuration, as every state of the application at first
    stay_id: int
    nights: int = 0
    guest: str  # no default: a document without it is no document of this class


class Caused(BaseModel, extra="forbid"):
    stay_id: int
    nights: int = 0
    causes: list[ContextAttributes] = []  # stored by no state of the application


@pytest.fixture
def journal() -> InMemoryJournal:
    return InMemoryJournal("Lodging", "stays")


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


def holder(agent) -> Activator:
    return Activator(agent, consumes=eda.consumes(RoomAsked), produces=eda.produces(RoomHeld), source="Lodging")  # fmt: skip


async def hold(request):
    return RoomHeld(trip_id=request.trip_id, beds=request.room.beds)


def keeper(cls, agent=None, created=True) -> Activator:
    async def add_a_night(request):
        stay = eda.activation().state
        stay.nights += 1
        return StayNoted(stay_id=stay.stay_id, nights=stay.nights)

    if created:
        consumes, state = eda.consumes(StayOpened, NightAdded), eda.state(cls, key="stay_id", created_by=[StayOpened])  # fmt: skip
    else:
        consumes, state = eda.consumes(NightAdded), eda.state(cls, key="stay_id", read_only=False)  # fmt: skip
    return Activator(
        agent or add_a_night,
        consumes=consumes,
        produces=eda.produces(StayNoted),
        state=state,
        source="Lodging",
    )


async def a_stay(journal, document: dict) -> int:
    store = journal.state_store
    stay_id = await store.create("seed")
    await store.commit(stay_id, document, 0, "seed")
    return stay_id


async def deliver(activator, broker, event_type, data) -> None:
    async with activator.running():
        await broker.publish(event_type, "Elsewhere", data)
        await broker.settled()


# --- the boundary: an event of another component


async def test_an_inbound_event_with_fields_unknown_to_its_forbidding_class_is_read(broker):
    seen = []

    async def agent(request):
        seen.append(request)
        return await hold(request)

    data = {**ASKED, "floor": 3, "room": {"beds": 2, "cot": True}}
    await deliver(holder(agent), broker, ROOM_ASKED, data)

    (request,) = seen
    assert request.model_dump(exclude={"attributes_"}) == {
        "trip_id": 7, "room": {"beds": 2}, "view": {"side": "sea"}, "event_type": ROOM_ASKED,
    }  # fmt: skip
    assert broker.of_type(ROOM_HELD)[0].data == {"trip_id": 7, "beds": 2}
    assert broker.failed == [] and broker.unprocessable == []


def test_a_forbidding_class_refuses_an_undeclared_field_however_it_is_built():
    with pytest.raises(ValidationError, match="floor"):
        RoomAsked(**ASKED, floor=3)
    with pytest.raises(ValidationError, match="floor"):
        RoomAsked.model_validate({**ASKED, "floor": 3})
    with pytest.raises(ValidationError, match="floor"):
        RoomAsked.model_validate_json('{"trip_id": 7, "room": {"beds": 2}, "view": null, "floor": 3}')  # fmt: skip
    with pytest.raises(ValidationError, match="cot"):
        RoomAsked.model_validate({**ASKED, "room": {"beds": 2, "cot": True}})
    with pytest.raises(ValidationError) as refused:
        RoomAsked(**ASKED, floor=3)
    assert refused.value.errors()[0]["type"] == "extra_forbidden"


async def test_a_code_agents_answer_naming_an_undeclared_field_is_rejected_before_the_commit(broker, journal):  # fmt: skip
    stay_id = await a_stay(journal, {"nights": 0})

    async def agent(request):
        return {"stay_id": stay_id, "nights": 1, "guest": "Ana", "event_type": STAY_NOTED}

    await deliver(keeper(Stay, agent), broker, NIGHT_ADDED, {"stay_id": stay_id})

    ((_, error),) = broker.failed
    assert isinstance(error, RejectedAnswer) and "guest" in str(error)
    assert await journal.state_store.load(stay_id) == ({"nights": 0}, 1)  # the version unchanged
    assert broker.of_type(STAY_NOTED) == []


async def test_a_copy_or_a_construction_naming_an_undeclared_field_publishes_none_of_it(broker):
    built = RoomHeld(trip_id=7, beds=2)
    answers = [
        built.model_copy(update={"floor": 3}),
        RoomHeld.model_construct(trip_id=7, beds=2, floor=3),
    ]
    for answer in answers:
        assert "floor" not in data_of(answer)

    async def agent(request):
        return answers

    activator = Activator(agent, consumes=eda.consumes(RoomAsked), produces=eda.produces(RoomHeld), source="Lodging")  # fmt: skip
    await deliver(activator, broker, ROOM_ASKED, ASKED)

    assert [event.data for event in broker.of_type(ROOM_HELD)] == [{"trip_id": 7, "beds": 2}] * 2


def test_a_nested_class_with_no_configuration_ignores_an_undeclared_key_under_a_forbidding_one():  # fmt: skip
    asked = RoomAsked.model_validate({**ASKED, "view": {"side": "sea", "floor": 3}})

    assert asked.view == View(side="sea")


def test_an_event_class_refuses_an_undeclared_field_by_its_base():
    with pytest.raises(ValidationError, match="floor"):
        StayOpened(guest="Ana", floor=3)
    with pytest.raises(ValidationError, match="floor"):
        eda.Nothing(reason="no room", floor=3)


async def test_an_inbound_event_of_a_class_declaring_nothing_is_read_tolerantly(broker, journal):
    await deliver(keeper(Stay), broker, STAY_OPENED, {"guest": "Ana", "floor": 3})

    assert broker.of_type(STAY_NOTED)[0].data == {"stay_id": 1, "nights": 1}
    assert broker.failed == [] and broker.unprocessable == []


def test_the_attributes_and_the_type_are_fields_of_a_forbidding_class():
    attributes = ContextAttributes(id="e-1", type=ROOM_ASKED, source="s", correlationid="w-1")

    asked = RoomAsked.model_validate({**ASKED, "event_type": ROOM_ASKED, "attributes_": attributes})

    assert asked.attributes_ is attributes


# --- the load: a state's stored document


async def test_a_stored_document_with_keys_unknown_to_its_forbidding_class_is_loaded(broker, journal):  # fmt: skip
    stay_id = await a_stay(journal, {"nights": 1, "floor": 3, "bed": {"kind": "double", "cot": True}})  # fmt: skip

    await deliver(keeper(Stay), broker, NIGHT_ADDED, {"stay_id": stay_id})

    assert broker.of_type(STAY_NOTED)[0].data == {"stay_id": stay_id, "nights": 2}
    document, version = await journal.state_store.load(stay_id)
    assert document == {"stay_id": stay_id, "nights": 2, "bed": {"kind": "double"}}  # dropped
    assert version == 2


async def test_a_state_built_with_an_unknown_name_by_the_agents_code_is_refused(broker, journal):
    stay_id = await a_stay(journal, {"nights": 1})

    async def agent(request):
        eda.activation().state = Stay(stay_id=stay_id, floor=3)

    await deliver(keeper(Stay, agent), broker, NIGHT_ADDED, {"stay_id": stay_id})

    ((_, error),) = broker.failed
    assert isinstance(error, ValidationError) and "floor" in str(error)
    assert await journal.state_store.load(stay_id) == ({"nights": 1}, 1)


async def test_an_event_creating_a_forbidding_state_with_a_computed_field_creates_it(broker, journal):  # fmt: skip
    await deliver(keeper(Counted), broker, STAY_OPENED, {"guest": "Ana"})

    assert broker.of_type(STAY_NOTED)[0].data == {"stay_id": 1, "nights": 1}
    assert await journal.state_store.load(1) == ({"stay_id": 1, "nights": 1, "long": False}, 1)


async def test_a_stored_document_lacking_a_required_field_fails_at_its_load(broker, journal):
    stay_id = await a_stay(journal, {"nights": 1})

    await deliver(keeper(Tracked, created=False), broker, NIGHT_ADDED, {"stay_id": stay_id})

    ((_, error),) = broker.failed  # delivered again: not an unprocessable event
    assert isinstance(error, ValidationError) and "guest" in str(error)
    assert broker.unprocessable == [] and broker.of_type(STAY_NOTED) == []


async def test_a_forbidding_state_with_a_computed_field_loads_its_own_document(broker, journal):
    stay_id = await a_stay(journal, {"nights": 2, "long": False})

    await deliver(keeper(Counted), broker, NIGHT_ADDED, {"stay_id": stay_id})

    assert await journal.state_store.load(stay_id) == ({"stay_id": stay_id, "nights": 3, "long": True}, 2)  # fmt: skip
    with pytest.raises(ValidationError, match="long"):
        Counted.model_validate({"stay_id": stay_id, "nights": 2, "long": False})


def test_the_tolerant_reading_of_a_class_with_no_configuration_is_its_plain_validation():
    document = {"stay_id": 4, "nights": 2, "guest": "Ana", "floor": 3}

    assert eda.read_tolerantly(Tracked, document) == Tracked.model_validate(document)


async def test_a_stored_context_attributes_loses_its_extension_attributes_at_the_load(broker, journal):  # fmt: skip
    """The residue of the tolerant reading, pinned: a test to remove once Pydantic keeps them."""
    cause = {"id": "e-1", "type": "t", "source": "s", "correlationid": "w-1"}
    stay_id = await a_stay(journal, {"nights": 1, "causes": [cause]})
    seen = []

    async def agent(request):
        stay = eda.activation().state
        seen.append(stay.causes[0])
        return StayNoted(stay_id=stay.stay_id, nights=stay.nights)

    await deliver(keeper(Caused, agent), broker, NIGHT_ADDED, {"stay_id": stay_id})

    (loaded,) = seen
    assert (loaded.id, loaded.type, loaded.source) == ("e-1", "t", "s")
    assert not hasattr(loaded, "correlationid")  # gone
    handed = ContextAttributes(**cause)
    assert eda.read_tolerantly(Caused, {"stay_id": 1, "causes": [handed]}).causes[0] == handed


# --- the residue at the boundary


class Note(BaseModel, extra="allow"):
    text: str


@eda.event("lodging.NoteLeft", order_per="trip_id")
class NoteLeft(eda.EventContract):
    trip_id: int
    note: Note


async def test_an_event_nesting_a_class_keeping_undeclared_fields_reaches_the_agent_without_them(broker):  # fmt: skip
    seen = []

    async def agent(request):
        seen.append(request)

    activator = Activator(agent, consumes=eda.consumes(NoteLeft), produces=eda.produces(), source="Lodging")  # fmt: skip
    async with activator.running():
        await broker.publish(
            "lodging.NoteLeft", "Elsewhere", {"trip_id": 7, "note": {"text": "late", "mood": "calm"}},
            attributes={"correlationid": "w-1"},
        )  # fmt: skip
        await broker.settled()

    (request,) = seen
    assert request.note.text == "late" and not hasattr(request.note, "mood")
    assert request.attributes_.correlationid == "w-1"  # handed as an instance, whole
    assert eda.keeping_undeclared(NoteLeft, skip=("attributes_",)) == [Note]
    assert set(eda.keeping_undeclared(NoteLeft)) == {Note, ContextAttributes}
