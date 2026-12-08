"""The activator around an agent that declared its state: find or create, load, commit.

The broker, the journal, and its stores are the in-memory adapters, so no Kafka and no
PostgreSQL.
"""

import asyncio
from contextlib import asynccontextmanager

import pytest
from examples import OFFER_MADE, OPTION_NOTED, Offer, OfferMade, OptionNoted
from pydantic import BaseModel, Field

from agentic_eda import connect, eda
from agentic_eda.activator import Activator, NoAnswer, core
from agentic_eda.broker import PoisonPill, PortFailure
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.memory_journal import InMemoryJournal
from agentic_eda.memory_state_store import InMemoryStateStore
from agentic_eda.publishing import derived_id
from agentic_eda.state import Refused, StaleVersion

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


class Plan(BaseModel):
    """A state created with the trip: one per planning request, never changed afterwards."""

    trip_id: int
    origin: str


@pytest.fixture
def journal() -> InMemoryJournal:
    return InMemoryJournal("BookingAgent", "trips", created_table="plans")


@pytest.fixture
def system(monkeypatch, journal) -> tuple[InMemoryBroker, InMemoryStateStore]:
    broker, store = InMemoryBroker(), journal.state_store

    @asynccontextmanager
    async def fake_event_broker(client_name, start="now"):
        yield broker

    @asynccontextmanager
    async def fake_journal(client_name, created_table=None):
        yield journal

    @asynccontextmanager
    async def fake_state_store(client_name):
        yield store  # an agent that only reads the state opens the store alone

    monkeypatch.setattr(connect, "event_broker", fake_event_broker)
    monkeypatch.setattr(connect, "journal", fake_journal)
    monkeypatch.setattr(connect, "state_store", fake_state_store)
    return broker, store


def activator(agent=booking_agent, source="BookingAgent", **options) -> Activator:
    return Activator(
        agent,
        consumes=eda.consumes(TripRequested, TripCreated),
        produces=eda.produces(TripCreated, ItineraryRequested),
        state=eda.state(Trip, key="trip_id", created_by=[TripRequested]),
        source=source,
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
        eda.state(Loose, key="trip_id", created_by=[TripRequested])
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


def requester(agent) -> Activator:
    """An activator of trip requests alone, so none of its facts comes back to it."""
    return Activator(
        agent,
        consumes=eda.consumes(TripRequested),
        produces=eda.produces(TripCreated, ItineraryRequested),
        state=eda.state(Trip, key="trip_id", created_by=[TripRequested]),
        created=eda.created(Plan, table="plans"),
        source="BookingAgent",
    )


async def test_one_activation_answers_with_several_events_published_in_the_order_handed_over(system):  # fmt: skip
    broker, store = system
    versions_at_publish = []
    publishing = broker.publish

    async def publish(event_type, *args, **kwargs):
        if event_type != TRIP_REQUESTED:
            versions_at_publish.append((await store.load(1))[1])
        return await publishing(event_type, *args, **kwargs)

    broker.publish = publish

    async def in_three_calls(request):
        trip, activation = eda.activation().state, eda.activation()
        activation.answer(trip.open(request))
        activation.answer(trip.request_planning(), trip.request_planning())  # one call, two facts

    async with requester(in_three_calls).running():
        await request(broker)
        await broker.settled()

    inbound, *published = broker.published
    assert [event.type for event in published] == [TRIP_CREATED, ITINERARY_REQUESTED, ITINERARY_REQUESTED]  # fmt: skip
    assert versions_at_publish == [1, 1, 1]  # one commit, and every fact after it
    assert published[2].id == derived_id("BookingAgent", inbound.id, ITINERARY_REQUESTED, 1)


async def test_a_code_answer_and_a_returned_answer_are_not_mixed(system):
    broker, _ = system

    async def both(request):
        trip = eda.activation().state
        eda.activation().answer(trip.open(request))
        return trip.request_planning()  # read only where nothing was handed to answer

    async with requester(both).running():
        await request(broker)
        await broker.settled()

    assert [event.type for event in broker.published[1:]] == [TRIP_CREATED]


# --- an operation's tool, on the function adapter: a model's two calls in one response


def offering(agent) -> Activator:
    return Activator(
        agent,
        consumes=eda.consumes(OfferMade),
        produces=eda.produces(OptionNoted),
        state=eda.state(Offer, key="trip_id", created_by=[OfferMade]),
        source="Offering",
    )


def two_calls_in_one_response(operation: str):
    """A tool's two calls, each of its operation: an accepted one answers, a refused one adds nothing."""

    async def agent(request):
        offer = eda.activation().state
        for option in ("A", "B"):
            try:
                eda.activation().answer(getattr(offer, operation)(option))
            except Refused:
                pass

    return agent


async def test_two_calls_in_one_response_both_run_and_both_events_are_published_in_call_order(system):  # fmt: skip
    broker, store = system
    async with offering(two_calls_in_one_response("note")).running():
        await broker.publish(OFFER_MADE, "Script", {"customer_id": 7})
        await broker.settled()

    assert [event.data["option"] for event in broker.of_type(OPTION_NOTED)] == ["A", "B"]
    assert (await store.load(1))[0]["noted"] == ["A", "B"]


async def test_a_second_call_refused_by_the_states_own_rule_adds_nothing(system):
    broker, store = system
    async with offering(two_calls_in_one_response("accept")).running():
        await broker.publish(OFFER_MADE, "Script", {"customer_id": 7})
        await broker.settled()

    assert [event.data["option"] for event in broker.of_type(OPTION_NOTED)] == ["A"]
    assert (await store.load(1))[0] == {"trip_id": 1, "waiting": False, "noted": ["A"]}  # as the first call left it
    assert broker.failed == []


# --- states created with the aggregate


def plan_each_request(times: int = 2):
    async def agent(request):
        trip = eda.activation().state
        facts = [trip.open(request)]
        for _ in range(times):
            facts.append(trip.request_planning())
            eda.activation().create(Plan(trip_id=trip.trip_id, origin=trip.origin))
        eda.activation().answer(*facts)

    return agent


async def test_the_states_created_with_the_aggregate_are_committed_with_it(system, journal):
    broker, store = system
    async with requester(plan_each_request()).running():
        await request(broker, id="req-1")
        await broker.settled()

    plans = journal.created_store
    assert (await store.load(1))[0]["planned"] == 2
    assert [plans.rows[id]["request_event_id"] for id in plans.rows] == ["req-1:0", "req-1:1"]
    assert [(await plans.load(id)) for id in plans.rows] == [({"trip_id": 1, "origin": "NYC"}, 1)] * 2
    assert len(broker.of_type(ITINERARY_REQUESTED)) == 2


async def test_a_redelivered_event_creates_nothing_twice(system, journal):
    broker, _ = system
    async with requester(plan_each_request()).running():
        await request(broker, id="req-1")
        await request(broker, id="req-1")
        await broker.settled()

    assert len(journal.created_store.rows) == 2
    assert len(broker.of_type(ITINERARY_REQUESTED)) == 2


async def test_a_refused_commit_creates_no_state_and_its_rerun_creates_them_once(system, journal, monkeypatch):  # fmt: skip
    broker, store = system
    trip_id = await a_trip(store)
    another_writer_commits_first(journal, monkeypatch, times=1)
    runs = []

    async def agent(request):
        trip = eda.activation().state
        runs.append(trip.planned)
        eda.activation().create(Plan(trip_id=trip.trip_id, origin=f"after {trip.planned}"))
        return trip.request_planning()

    async with activator(agent, created=eda.created(Plan, table="plans")).running():
        await created(broker, trip_id)
        await broker.settled()

    assert runs == [0, 5]
    plans = journal.created_store
    assert [(await plans.load(id))[0]["origin"] for id in plans.rows] == ["after 5"]  # the rerun's alone


async def test_a_created_states_note_is_under_its_own_tables_label(system, journal):
    broker, store = system
    async with requester(plan_each_request()).running():
        await request(broker, conversation="anna", id="req-anna")
        await broker.settled()
    david = await store.create("req-david")  # a second trip, whose id equals the second plan's

    plans = journal.created_store
    assert david == list(plans.rows)[1] == 2
    assert await plans.handled(david, "req-anna")
    assert not await store.handled(david, "req-anna")  # the event never reached this trip
    assert ("BookingAgent:plans", "2", "req-anna") in journal.handled_events


async def test_a_created_state_is_declared_with_a_state_the_agent_writes(system):
    with pytest.raises(TypeError, match="committed with the agent's state"):
        Activator(
            booking_agent,
            consumes=eda.consumes(TripCreated),
            produces=eda.produces(),
            state=eda.state(Trip, key="trip_id"),  # read only
            created=eda.created(Plan, table="plans"),
            source="Observer",
        )
    with pytest.raises(TypeError, match="not a Pydantic class"):
        eda.created(dict, table="plans")


async def test_only_a_state_of_the_declared_class_is_created(system):
    broker, _ = system

    async def wrong_class(request):
        eda.activation().create(Trip(trip_id=7))
        return eda.activation().state.open(request)

    async def undeclared(request):
        eda.activation().create(Plan(trip_id=7, origin="NYC"))
        return eda.activation().state.open(request)

    async with requester(wrong_class).running(), activator(undeclared, source="Other").running():
        await request(broker)
        await broker.settled()

    errors = sorted(str(error) for _, error in broker.failed)
    assert errors == ["Other declares no state created with its Trip", "Trip is not Plan, the class of the states created with the agent's state"]  # fmt: skip


# --- a commit the store refuses: another activation of the same state committed first


async def a_trip(store) -> int:
    """A trip as its request left it: requested, and nothing planned yet."""
    id = await store.create("req-0")
    await store.commit(id, {"trip_id": id, "status": "requested", "origin": "NYC"}, 0, "req-0")
    return id


def another_writer_commits_first(journal, monkeypatch, times: int, also=lambda id: None) -> None:
    """Before each of the next ``times`` transactions, another replica commits to the same trip.

    The other replica planned five times, so a run on the committed state is told apart
    from a run on the state loaded first. Its commit is a transaction of its own, made
    before this one's, and the store then refuses this one's commit by itself.
    """
    store, transaction, left = journal.state_store, journal.transaction, [times]

    def before_this_transaction():
        if left[0] > 0:
            left[0] -= 1
            (id, row), *_ = store.rows.items()
            row["state"] = {**row["state"], "planned": row["state"].get("planned", 0) + 5}
            row["version"] += 1
            also(id)
        return transaction()

    monkeypatch.setattr(journal, "transaction", before_this_transaction)


async def created(broker, trip_id: int, id: str = "created-1"):
    return await broker.publish(TRIP_CREATED, "BookingAgent", {"trip_id": trip_id, "origin": "NYC"}, id=id)  # fmt: skip


async def test_a_refused_commit_runs_the_activation_again_on_the_committed_state(system, journal, monkeypatch, caplog):  # fmt: skip
    broker, store = system
    trip_id = await a_trip(store)
    another_writer_commits_first(journal, monkeypatch, times=1)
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
    assert "rerun 1 of 5" in caplog.text


async def test_a_commit_refused_every_time_reaches_the_adapter_after_five_reruns_each_after_a_wait(system, journal, monkeypatch):  # fmt: skip
    broker, store = system
    trip_id = await a_trip(store)
    another_writer_commits_first(journal, monkeypatch, times=99)
    timeline = []

    def uniform(low, high):
        timeline.append(("drawn", low, high))
        return 0.042

    async def sleep(seconds):
        timeline.append(("waited", seconds))  # the clock, stood in for: no time passes

    monkeypatch.setattr(core, "_uniform", uniform)
    monkeypatch.setattr(core, "_sleep", sleep)

    async def agent(request):
        timeline.append("run")
        return eda.activation().state.request_planning()

    async with activator(agent).running():
        await created(broker, trip_id)
        await broker.settled()

    wait = [("drawn", 0, 0.1), ("waited", 0.042)]
    assert timeline == ["run", *([*wait, "run"] * 5)]  # the first run and five reruns, a wait before each
    ((_, error),) = broker.failed  # then it is the adapter's: delivered again after its pause
    assert isinstance(error, StaleVersion) and isinstance(error, PortFailure)
    assert broker.of_type(ITINERARY_REQUESTED) == []


async def test_a_rerun_ends_at_the_handled_check_when_another_replica_handled_the_event(system, journal, monkeypatch):  # fmt: skip
    broker, store = system
    trip_id = await a_trip(store)
    # The other replica's commit was for this very event, delivered to both after a rebalance.
    another_writer_commits_first(
        journal, monkeypatch, times=1, also=lambda id: journal.handled_events.add(("BookingAgent:trips", str(id), "created-1"))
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


async def plan_and_keep_the_plan(request):
    """An activation creating a state with the trip: a plan, beside the planning request."""
    trip = eda.activation().state
    eda.activation().create(Plan(trip_id=trip.trip_id, origin=trip.origin))
    return trip.request_planning()


@pytest.mark.parametrize("agent, plans", [(booking_agent, 0), (plan_and_keep_the_plan, 1)])
async def test_one_event_delivered_to_two_replicas_is_applied_once(journal, monkeypatch, agent, plans):  # fmt: skip
    """A rebalance can deliver one event to two replicas. The second passes the handled check,
    the first commits the event, and only then does the second load the trip, a version on:
    its commit is refused all the same, and its rerun finds the event handled."""
    store = journal.state_store
    trip_id = await a_trip(store)
    replicas = iter([InMemoryBroker(), InMemoryBroker()])

    @asynccontextmanager
    async def next_broker(client_name, start="now"):
        yield next(replicas)

    @asynccontextmanager
    async def one_database(client_name, created_table=None):
        yield journal  # the two replicas of one component write to one database

    monkeypatch.setattr(connect, "event_broker", next_broker)
    monkeypatch.setattr(connect, "journal", one_database)
    check, answers = store.handled, []
    checked, committed = asyncio.Event(), asyncio.Event()

    async def the_first_check_waits(id: int, event_id: str) -> bool:
        answers.append(await check(id, event_id))
        if len(answers) == 1:  # the second replica's check, the first one made
            checked.set()
            await committed.wait()  # the first replica commits between this check and the load
        return answers[-1]

    monkeypatch.setattr(store, "handled", the_first_check_waits)
    first, second = (activator(agent, created=eda.created(Plan, table="plans")) for _ in range(2))
    async with first.running(), second.running():
        await created(second._broker, trip_id)
        await checked.wait()
        await created(first._broker, trip_id)
        await first._broker.settled()
        committed.set()
        await second._broker.settled()
        brokers = [first._broker, second._broker]

    document, version = await store.load(trip_id)
    assert (document["planned"], version) == (1, 2)  # the seed, then one commit
    assert [len(broker.of_type(ITINERARY_REQUESTED)) for broker in brokers] == [1, 0]  # one fact
    assert len(journal.created_store.rows) == plans
    assert answers == [False, False, True]  # the second replica's rerun ended at the check
    assert brokers[0].failed == [] and brokers[1].failed == []


async def test_a_fact_stated_mid_activation_is_stated_again_under_the_same_id_on_a_rerun(system, journal, monkeypatch):  # fmt: skip
    broker, store = system
    trip_id = await a_trip(store)
    another_writer_commits_first(journal, monkeypatch, times=1)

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


async def test_an_agent_writing_its_state_opens_the_journal_with_the_broker(system, journal, monkeypatch):  # fmt: skip
    opened = []

    @asynccontextmanager
    async def fake_journal(client_name, created_table=None):
        opened.append((client_name, created_table))
        yield journal

    monkeypatch.setattr(connect, "journal", fake_journal)
    async with activator().running(), requester(plan_each_request()).running():
        pass
    assert opened == [("BookingAgent", None), ("BookingAgent", "plans")]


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
