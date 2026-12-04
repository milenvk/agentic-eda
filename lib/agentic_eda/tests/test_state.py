"""The activator around an agent that declared its state: find or create, load, commit.

The broker and the store are the in-memory adapters, so no Kafka and no PostgreSQL.
"""

import asyncio
from contextlib import asynccontextmanager

import pytest
from pydantic import BaseModel, Field

from agentic_eda import connect, eda
from agentic_eda.activator import Activator, NoAnswer
from agentic_eda.broker import PoisonPill, PortFailure
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.memory_state_store import InMemoryStateStore
from agentic_eda.publishing import derived_id
from agentic_eda.state import StaleVersion

# A small copy of the book's trip: a request with no trip yet, the trip it creates, and
# the request the trip then makes.

TRIP_REQUESTED = "booking.TripRequested"
TRIP_CREATED = "booking.TripCreated"
ITINERARY_REQUESTED = "planning.ItineraryRequested"


@eda.event(TRIP_REQUESTED, order_per="conversation_id")
class TripRequested(eda.EventContract):
    conversation_id: str
    origin: str


@eda.event(TRIP_CREATED, order_per="trip_id")
class TripCreated(eda.EventContract):
    trip_id: int
    origin: str


@eda.event(ITINERARY_REQUESTED, order_per="trip_id")
class ItineraryRequested(eda.EventContract):
    trip_id: int
    origin: str


class Trip(BaseModel):
    trip_id: int
    status: str = "new"
    origin: str | None = None
    planned: int = 0

    def open(self, request: TripRequested) -> TripCreated:
        self.status, self.origin = "requested", request.origin
        return TripCreated(trip_id=self.trip_id, origin=self.origin)

    def request_planning(self) -> ItineraryRequested:
        self.status, self.planned = "planning", self.planned + 1
        return ItineraryRequested(trip_id=self.trip_id, origin=self.origin)


async def booking_agent(request):
    trip = eda.activation().state
    if isinstance(request, TripRequested):
        return trip.open(request)
    return trip.request_planning()


@pytest.fixture
def system(monkeypatch) -> tuple[InMemoryBroker, InMemoryStateStore]:
    broker, store = InMemoryBroker(), InMemoryStateStore()

    @asynccontextmanager
    async def fake_event_broker(client_name, start="now"):
        yield broker

    @asynccontextmanager
    async def fake_state_store(client_name):
        yield store

    monkeypatch.setattr(connect, "event_broker", fake_event_broker)
    monkeypatch.setattr(connect, "state_store", fake_state_store)
    return broker, store


def activator(agent=booking_agent, **options) -> Activator:
    return Activator(
        agent,
        consumes=eda.consumes(TripRequested, TripCreated),
        produces=eda.produces(TripCreated, ItineraryRequested),
        state=eda.state(Trip, key="trip_id", created_by=[TripRequested]),
        source="BookingAgent",
        **options,
    )


async def request(broker, conversation="conv-1", id=None):
    """A request as a script publishes it: keyed by the conversation, labelled with it too."""
    return await broker.publish(
        TRIP_REQUESTED,
        "Script",
        {"conversation_id": conversation, "origin": "NYC"},
        id=id,
        attributes={"partitionkey": conversation, "correlationid": conversation},
    )


# --- the declaration


def test_a_state_is_built_from_its_key_alone():
    class Loose(BaseModel):
        trip_id: int
        origin: str  # no default: the activator could not create one for a request

    with pytest.raises(TypeError, match="every other field needs a default"):
        eda.state(Loose, key="trip_id")
    with pytest.raises(TypeError, match="no field 'id'"):
        eda.state(Trip, key="id")


def test_a_creating_event_is_an_event_about_no_state_yet():
    with pytest.raises(TypeError, match="not an @event class"):
        eda.state(Trip, key="trip_id", created_by=[Trip])
    with pytest.raises(TypeError, match="carries 'trip_id'"):
        eda.state(Trip, key="trip_id", created_by=[TripCreated])


def test_an_agent_with_state_consumes_only_events_about_it():
    @eda.event("system.SweepDue")
    class SweepDue(eda.EventContract):
        pass

    with pytest.raises(TypeError, match=r"\['SweepDue'\] carry no 'trip_id'"):
        Activator(
            booking_agent,
            consumes=eda.consumes(TripRequested, SweepDue),
            produces=eda.produces(TripCreated),
            state=eda.state(Trip, key="trip_id", created_by=[TripRequested]),
            source="BookingAgent",
        )


# --- one activation with state


async def test_a_request_creates_the_state_and_the_agent_reaches_its_next_step_through_its_own_event(system):  # fmt: skip
    broker, store = system
    async with activator().running():
        await request(broker)
        await broker.settled()

    created, planning = broker.of_type(TRIP_CREATED) + broker.of_type(ITINERARY_REQUESTED)
    assert created.data == {"trip_id": 1, "origin": "NYC"}  # the store assigned the id
    assert created.partitionkey == "1" and created.correlationid == "conv-1"
    assert planning.causationid == created.id  # the planning request, caused by the trip's own event
    document, version = await store.load(1)
    assert document["status"] == "planning" and document["trip_id"] == 1
    assert version == 2  # one commit per activation
    assert broker.failed == []


async def test_a_redelivered_request_finds_its_trip_and_causes_nothing_twice(system):
    broker, store = system
    async with activator().running():
        await request(broker, id="req-1")
        await request(broker, id="req-1")  # the same event, delivered again
        await broker.settled()

    assert len(broker.of_type(TRIP_CREATED)) == 1
    assert len(store.rows) == 1


async def test_an_event_about_a_state_the_store_never_had_is_a_poison_pill(system):
    broker, _ = system
    async with activator().running():
        await broker.publish(TRIP_CREATED, "Elsewhere", {"trip_id": 99, "origin": "NYC"})
        await broker.settled()

    assert broker.of_type(ITINERARY_REQUESTED) == []
    assert broker.failed == []  # never retried: nothing creates the trip later
    ((poisoned, poison),) = broker.poisoned
    assert poisoned.type == TRIP_CREATED and "has no Trip 99" in str(poison)


async def test_a_failing_store_is_a_port_failure_and_not_the_events(system, monkeypatch):
    broker, store = system

    async def down(*args, **kwargs):
        raise ConnectionError("the database is down")

    monkeypatch.setattr(store, "commit", down)
    async with activator().running():
        await request(broker)
        await broker.settled()

    ((_, error),) = broker.failed  # redelivered, and counted toward no cap
    assert isinstance(error, PortFailure) and isinstance(error.__cause__, ConnectionError)
    assert broker.of_type(TRIP_CREATED) == []  # nothing published before the commit


async def test_the_state_is_not_committed_when_the_answer_is_rejected(system):
    broker, store = system

    async def drifting(request):
        eda.activation().state.status = "changed"
        return "not an event"

    async with activator(drifting).running():
        await request(broker)
        await broker.settled()

    document, version = await store.load(1)
    assert (document, version) == ({}, 0)  # the row stays as created
    assert len(broker.failed) == 1


async def test_an_activation_that_answers_nothing_commits_nothing_so_its_redelivery_runs_again(system):  # fmt: skip
    broker, store = system
    seen: list[str] = []

    async def silent_once(request):
        seen.append(request.attributes_.id)
        if isinstance(request, TripRequested):
            return eda.activation().state.open(request)
        if seen.count(request.attributes_.id) == 1:
            return None  # the first time, the agent answers nothing at all
        return eda.activation().state.request_planning()

    async with activator(silent_once).running():
        await request(broker)
        await broker.settled()
        ((failed, error),) = broker.failed
        assert isinstance(error, NoAnswer)
        document, version = await store.load(1)
        assert (document["status"], version) == ("requested", 1)  # as loaded: not committed
        assert (1, failed.id) not in store.handled_events
        await broker.publish(failed.type, failed.source, failed.data, id=failed.id, attributes={"partitionkey": "1", "correlationid": "conv-1"})  # fmt: skip
        await broker.settled()

    assert len(broker.of_type(ITINERARY_REQUESTED)) == 1  # the redelivery ran the agent again
    assert (await store.load(1))[0]["status"] == "planning"


async def test_a_shutdown_does_not_part_a_commit_from_its_publish(system, monkeypatch):
    broker, store = system
    parked, released = asyncio.Event(), asyncio.Event()
    real_publish = broker.publish

    async def slow_publish(event_type, *args, **kwargs):
        if event_type == TRIP_CREATED:
            parked.set()
            await released.wait()  # the broker is slow, and the component is stopped meanwhile
        return await real_publish(event_type, *args, **kwargs)

    monkeypatch.setattr(broker, "publish", slow_publish)
    async with activator().running():
        await request(broker)
        await asyncio.wait_for(parked.wait(), 2)
        asyncio.get_running_loop().call_later(0.05, released.set)
    # Leaving `running()` cancelled the delivery loop with the activation parked at its publish.
    assert len(broker.of_type(TRIP_CREATED)) == 1  # published all the same
    assert (await store.load(1))[0]["status"] == "requested"


async def test_code_that_cannot_return_hands_its_answer_to_the_activation(system):
    broker, store = system

    async def through_a_tool(request):
        eda.activation().answer(await booking_agent(request))  # as an LLM's tool would

    async with activator(through_a_tool).running():
        await request(broker)
        await broker.settled()

    (created,) = broker.of_type(TRIP_CREATED)
    assert created.data["trip_id"] == 1
    assert (await store.load(1))[0]["status"] == "planning"  # and its own event was consumed


async def test_an_activation_answers_once(system):
    broker, _ = system

    async def twice(request):
        trip = eda.activation().state
        eda.activation().answer(trip.open(request))
        eda.activation().answer(trip.request_planning())

    async with activator(twice).running():
        await request(broker)
        await broker.settled()

    ((_, error),) = broker.failed
    assert "already answered with TripCreated" in str(error)


# --- a commit the store refuses: another activation of the same state committed first


async def a_trip(store) -> int:
    """A trip as its request left it: requested, and nothing planned yet."""
    id = await store.create("req-0")
    await store.commit(id, {"trip_id": id, "status": "requested", "origin": "NYC"}, 0, "req-0")
    return id


def another_writer_commits_first(store, monkeypatch, times: int, also=lambda id, event_id: None) -> None:  # fmt: skip
    """Before each of the next ``times`` commits, another replica commits to the same trip.

    The other replica planned five times, so a run on the committed state is told apart
    from a run on the state loaded first. The store then refuses the commit by itself.
    """
    committing, left = store.commit, [times]

    async def commit(id, state, expected_version, event_id):
        if left[0] > 0:
            left[0] -= 1
            row = store.rows[id]
            row["state"] = {**row["state"], "planned": row["state"].get("planned", 0) + 5}
            row["version"] += 1
            also(id, event_id)
        await committing(id, state, expected_version, event_id)

    monkeypatch.setattr(store, "commit", commit)


async def created(broker, trip_id: int, id: str = "created-1"):
    return await broker.publish(TRIP_CREATED, "BookingAgent", {"trip_id": trip_id, "origin": "NYC"}, id=id)  # fmt: skip


async def test_a_refused_commit_runs_the_activation_again_on_the_committed_state(system, monkeypatch, caplog):  # fmt: skip
    broker, store = system
    trip_id = await a_trip(store)
    another_writer_commits_first(store, monkeypatch, times=1)
    seen = []

    async def agent(request):
        trip = eda.activation().state
        seen.append(trip.planned)
        return trip.request_planning()

    async with activator(agent).running():
        event = await created(broker, trip_id)
        await broker.settled()

    assert seen == [0, 5]  # the second run reasons over what the other replica committed
    (planning,) = broker.of_type(ITINERARY_REQUESTED)  # the refused run published nothing
    assert planning.id == derived_id("BookingAgent", event.id, ITINERARY_REQUESTED, 0)
    document, version = await store.load(trip_id)
    assert document["planned"] == 6 and version == 3  # the seed, the other replica, this one
    assert broker.failed == []  # the adapter never heard of the conflict
    assert "rerun 1 of 3" in caplog.text


async def test_a_commit_refused_every_time_reaches_the_adapter_after_three_reruns(system, monkeypatch):  # fmt: skip
    broker, store = system
    trip_id = await a_trip(store)
    another_writer_commits_first(store, monkeypatch, times=99)
    runs = []

    async def agent(request):
        runs.append(1)
        return eda.activation().state.request_planning()

    async with activator(agent).running():
        await created(broker, trip_id)
        await broker.settled()

    assert len(runs) == 4  # the first run and three reruns, and no fifth
    ((_, error),) = broker.failed  # then it is the adapter's: delivered again after its pause
    assert isinstance(error, StaleVersion) and isinstance(error, PortFailure)
    assert broker.of_type(ITINERARY_REQUESTED) == []


async def test_a_rerun_ends_at_the_handled_check_when_another_replica_handled_the_event(system, monkeypatch):  # fmt: skip
    broker, store = system
    trip_id = await a_trip(store)
    # The other replica's commit was for this very event, delivered to both after a rebalance.
    another_writer_commits_first(
        store, monkeypatch, times=1, also=lambda id, event_id: store.handled_events.add((id, event_id))
    )  # fmt: skip
    runs = []

    async def agent(request):
        runs.append(1)
        return eda.activation().state.request_planning()

    async with activator(agent).running():
        await created(broker, trip_id)
        await broker.settled()

    assert len(runs) == 1  # no second run of the agent, so no second model call
    assert broker.of_type(ITINERARY_REQUESTED) == [] and broker.failed == []
    assert (await store.load(trip_id))[1] == 2  # this replica committed nothing


async def test_a_fact_stated_mid_activation_is_stated_again_under_the_same_id_on_a_rerun(system, monkeypatch):  # fmt: skip
    broker, store = system
    trip_id = await a_trip(store)
    another_writer_commits_first(store, monkeypatch, times=1)

    async def agent(request):
        await eda.publish(eda.activation().state.request_planning())  # out before the commit

    async with activator(agent).running():
        await created(broker, trip_id)
        await broker.settled()

    first, second = broker.of_type(ITINERARY_REQUESTED)
    assert first.id == second.id  # a consumer deduplicating by id drops the repeat
    assert broker.failed == []


async def test_an_agent_whose_state_no_event_creates_reads_it_and_never_commits(system):
    broker, store = system
    seen = []

    async def observe(request):
        seen.append(eda.activation().state.status)
        return "ignored"

    reader = Activator(
        observe,
        consumes=eda.consumes(TripCreated),
        produces=eda.produces(),
        state=eda.state(Trip, key="trip_id"),
        source="Observer",
    )
    async with activator().running(), reader.running():
        await request(broker)
        await broker.settled()

    assert seen == ["planning"]  # the Trip as the writer last committed it
    assert (await store.load(1))[1] == 2  # two commits, both the writer's
    assert len(store.handled_events) == 2  # the reader recorded nothing


async def test_the_activation_is_only_readable_from_inside():
    with pytest.raises(RuntimeError, match="no activation running"):
        eda.activation()


async def test_an_agent_with_state_opens_the_store_with_the_broker(system, monkeypatch):
    opened = []
    broker, store = system

    @asynccontextmanager
    async def fake_state_store(client_name):
        opened.append(client_name)
        yield store

    monkeypatch.setattr(connect, "state_store", fake_state_store)
    async with activator().running():
        pass
    assert opened == ["BookingAgent"]


class FakeGraph:
    """A graph keyed by thread: the state's id is the thread once there is a state."""

    class Input(BaseModel):
        request: TripRequested | TripCreated

    def __init__(self) -> None:
        self.threads = []

    def get_input_schema(self):
        return self.Input

    async def ainvoke(self, state, config=None):
        self.threads.append(config["configurable"]["thread_id"])
        return {"answer": await booking_agent(state["request"])}


FakeGraph.__module__ = "langgraph.graph.state"


async def test_the_state_id_is_the_activation_thread(system):
    broker, _ = system
    graph = FakeGraph()
    async with activator(graph).running():
        await request(broker)
        await broker.settled()
    assert graph.threads == ["1", "1"]  # the request's activation and the trip's own
