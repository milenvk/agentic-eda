"""The Trip's operations inside the library's activations, on its in-memory adapters: the facts
handed to `answer` are published in that order after the commit, a plan is created with the
Trip under an id generated from the answer's event id and its position, and a rejected
request leaves its blank row: a redelivery of the request is found already handled, and the
fact of a request holds the wishes read in the run committed.

The agent here is the code path of a request and of an answer, the scoping turn scripted: no
model is called, and combining is not part of it. Nothing in it calls `eda.publish`."""

from contextlib import asynccontextmanager

import pytest
from agentic_eda import connect, eda
from agentic_eda.activator import Activator
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.memory_journal import InMemoryJournal
from agentic_eda.publishing import derived_id, publish_fact
from booking_agent import trip as trip_module
from booking_agent.trip import ItemAnswer, Option, Plan, ReadWish, Trip
from conftest import ANNA, DAVID, J, P, budget, d, flights, flown, stay, stayed, trip
from travel_agency.events.booking import (
    ClarificationRequested,
    ProposalReady,
    TripCreated,
    TripRequested,
    TripRequestRejected,
)
from travel_agency.events.planning import PlanProposed, PlanRequested
from trips import NOW, STATED, answered, requested

SOURCE = "BookingAgent"

# Anna and David fly out on the 10th and home on the 14th, and share a stay between; the hotel
# is to be quiet.
PAIR = trip(flights(1, [P(ANNA), P(DAVID)], J(10), J(14)), stay(2, [P(ANNA), P(DAVID)], 10, 14))
WORDS = "a quiet hotel"
SCOPED = [
    ReadWish(
        wish="a quiet hotel",
        asked_by=[ANNA, DAVID],
        strength="important",
        scope="items",
        items=[
            ItemAnswer(item=1, applies=False, reason="flights"),
            ItemAnswer(item=2, applies=True, reason="the hotel"),
        ],
    )
]


async def booking(request) -> None:
    """The code path of a request and of an answer, handing every fact to `answer` in order."""
    activation = eda.activation()
    trip = activation.state
    if isinstance(request, TripRequested):
        rejected = trip.open(request)
        if rejected is not None:
            activation.answer(rejected)
            return
        if trip.scoping_due:
            trip.scope(SCOPED)
        activation.answer(trip.created(request), *trip.request_planning())
        return
    plan = trip.record_answer(request)
    if plan is None:
        activation.answer(eda.Nothing(reason=f"no request {request.request_id} is awaited"))
        return
    activation.create(plan)
    activation.answer(eda.Nothing(reason="other answers are awaited"))


@pytest.fixture
def journal() -> InMemoryJournal:
    return InMemoryJournal(SOURCE, "trips", created_table="plans")


@pytest.fixture
def broker(monkeypatch, journal) -> InMemoryBroker:
    broker = InMemoryBroker()

    @asynccontextmanager
    async def event_broker(client_name, start="now"):
        yield broker

    @asynccontextmanager
    async def opened_journal(client_name, created_table=None):
        yield journal

    monkeypatch.setattr(connect, "event_broker", event_broker)
    monkeypatch.setattr(connect, "journal", opened_journal)
    monkeypatch.setattr(trip_module, "now", lambda: NOW)
    return broker


def activator() -> Activator:
    return Activator(
        booking,
        consumes=eda.consumes(TripRequested, PlanProposed),
        produces=eda.produces(TripCreated, TripRequestRejected, PlanRequested, eda.Nothing),
        state=eda.state(Trip, key="trip_id", created_by=[TripRequested]),
        created=eda.created(Plan, table="plans"),
        source=SOURCE,
    )


async def send(broker, fact, id: str):
    return await publish_fact(
        broker, "Script", fact, attributes={"time": STATED.isoformat()}, id=id
    )


def answered_since(broker, cause: str) -> list[str]:
    return [
        event.type for event in broker.published if getattr(event, "causationid", None) == cause
    ]


async def test_a_trip_is_created_with_its_plan_requests_handed_to_answer_in_order(broker, journal):
    async with activator().running():
        await send(broker, requested(PAIR, preferences=WORDS), "request-1")
        await broker.settled()

    assert answered_since(broker, "request-1") == [
        "booking.TripCreated",
        "planning.PlanRequested",
        "planning.PlanRequested",
    ]
    created, first, second = broker.published[1:]
    assert created.id == derived_id(SOURCE, "request-1", "booking.TripCreated", 0)
    assert second.id == derived_id(SOURCE, "request-1", "planning.PlanRequested", 1)
    assert (first.data["request_id"], second.data["request_id"]) == ("1-1", "1-2")
    assert second.data["preferences"] == (
        "The parties' wishes that apply to this item:\n  1. a quiet hotel"
    )
    document, version = await journal.state_store.load(1)
    assert (document["status"], version) == ("planning", 1)
    assert broker.failed == []


async def test_a_rejected_request_leaves_its_blank_row_and_its_redelivery_is_recognised(
    broker, journal
):
    refused = requested(PAIR.model_copy(update={"budgets": [budget()]}), preferences=WORDS)
    async with activator().running():
        await send(broker, refused, "request-1")
        await send(broker, refused, "request-1")  # the same event, delivered again
        await broker.settled()

    assert answered_since(broker, "request-1") == ["booking.TripRequestRejected"]
    store = journal.state_store
    assert list(store.rows) == [1]
    document, version = await store.load(1)
    assert Trip.model_validate(document) == Trip(trip_id=1)
    assert (document["status"], version) == ("new", 1)
    assert store.handled_events == {(1, "request-1")}
    assert broker.failed == []


async def test_a_plan_is_created_under_an_id_generated_from_the_answers_id_and_its_position(
    broker, journal
):
    async with activator().running():
        await send(broker, requested(PAIR, preferences=WORDS), "request-1")
        await broker.settled()
        request = PlanRequested.model_validate(broker.of_type("planning.PlanRequested")[1].data)
        await send(broker, answered(request), "answer-1")
        await send(broker, answered(request), "answer-1")  # delivered again
        await broker.settled()

    plans = journal.created_store.rows
    assert [row["request_event_id"] for row in plans.values()] == ["answer-1:0"]
    (row,) = plans.values()
    assert (row["state"]["request_id"], row["state"]["item"], row["version"]) == ("1-2", 2, 1)
    assert answered_since(broker, "answer-1") == []
    document, version = await journal.state_store.load(1)
    assert document["items"][1]["plan"]["request_id"] == "1-2"
    assert version == 2
    assert broker.failed == []


async def test_an_answer_to_no_awaited_request_answers_nothing(broker, journal):
    async with activator().running():
        await send(broker, requested(PAIR, preferences=WORDS), "request-1")
        await broker.settled()
        before, _ = await journal.state_store.load(1)
        request = PlanRequested.model_validate(broker.of_type("planning.PlanRequested")[0].data)
        stray = answered(request).model_copy(update={"request_id": "1-9"})
        await send(broker, stray, "answer-9")
        await broker.settled()

    assert answered_since(broker, "answer-9") == []
    assert journal.created_store.rows == {}
    after, _ = await journal.state_store.load(1)
    assert after == before
    assert broker.failed == []


async def test_a_rerun_after_a_refused_commit_sees_none_of_the_refused_runs_calls(broker, journal):
    """The proposing turn and the calls made in it belong to the run: a run whose commit is
    refused leaves nothing behind, and its rerun starts from the trip as committed."""
    plans: dict[str, Plan] = {}
    seen: list[tuple[int, object]] = []

    async def proposing(request) -> None:
        activation = eda.activation()
        trip = activation.state
        if isinstance(request, TripRequested):
            await booking(request)
            return
        plan = trip.record_answer(request)
        activation.create(plan)
        plans[plan.request_id] = plan
        if trip.awaiting:
            activation.answer(eda.Nothing(reason="other answers are awaited"))
            return
        seen.append((len(trip.proposals), trip.proposing))
        activation.answer(*trip.combine(list(plans.values())))
        option = Option(fares=["1-01a", "2-01b"], label="one", rationale="as asked", gives_up=[])
        activation.answer(trip.present([option]))
        if len(seen) == 1:  # another replica commits the trip first, once
            journal.state_store.rows[trip.trip_id]["version"] += 1

    proposing_activator = Activator(
        proposing,
        consumes=eda.consumes(TripRequested, PlanProposed),
        produces=eda.produces(
            TripCreated,
            TripRequestRejected,
            PlanRequested,
            ProposalReady,
            ClarificationRequested,
            eda.Nothing,
        ),
        state=eda.state(Trip, key="trip_id", created_by=[TripRequested]),
        created=eda.created(Plan, table="plans"),
        source=SOURCE,
    )
    found = {1: flown([d(10), d(14)], [300]), 2: stayed(d(10), d(14), [400, 350])}
    async with proposing_activator.running():
        await send(broker, requested(PAIR, preferences=WORDS), "request-1")
        await broker.settled()
        for n, event in enumerate(broker.of_type("planning.PlanRequested")):
            request = PlanRequested.model_validate(event.data)
            await send(broker, answered(request, found[request.item]), f"answer-{n}")
        await broker.settled()

    assert seen == [(0, None), (0, None)]
    assert answered_since(broker, "answer-1") == ["booking.ProposalReady"]
    document, _ = await journal.state_store.load(1)
    assert len(document["proposals"]) == 1 and document["status"] == "proposed"
    assert broker.failed == []


async def test_a_redelivered_request_publishes_one_fact_holding_the_wishes_of_the_trip(
    broker, journal
):
    async with activator().running():
        await send(broker, requested(PAIR, preferences=WORDS), "request-1")
        await send(broker, requested(PAIR, preferences=WORDS), "request-1")  # delivered again
        await broker.settled()

    (created,) = broker.of_type("booking.TripCreated")
    document, _ = await journal.state_store.load(1)
    trip = Trip.model_validate(document)
    assert TripCreated.model_validate(created.data).wishes == trip.revision.wishes
    assert [wish["id"] for wish in created.data["wishes"]] == ["w1"]
    assert trip.wishes_read == 1
    assert broker.failed == []


async def test_a_rerun_after_a_refused_commit_publishes_the_fact_composed_by_the_first_run(
    broker, journal
):
    """The ids of the wishes are generated in the run: a run whose commit is refused leaves no
    count behind, so its rerun generates the same ids and composes the same fact."""
    composed: list[TripCreated] = []

    async def refused_once(request) -> None:
        activation = eda.activation()
        trip = activation.state
        trip.open(request)
        trip.scope(SCOPED)
        composed.append(trip.created(request))
        activation.answer(composed[-1], *trip.request_planning())
        if len(composed) == 1:  # another replica commits the trip first, once
            journal.state_store.rows[trip.trip_id]["version"] += 1

    refusing = Activator(
        refused_once,
        consumes=eda.consumes(TripRequested),
        produces=eda.produces(TripCreated, TripRequestRejected, PlanRequested, eda.Nothing),
        state=eda.state(Trip, key="trip_id", created_by=[TripRequested]),
        created=eda.created(Plan, table="plans"),
        source=SOURCE,
    )
    async with refusing.running():
        await send(broker, requested(PAIR, preferences=WORDS), "request-1")
        await broker.settled()

    first, second = composed
    assert first == second
    (created,) = broker.of_type("booking.TripCreated")
    assert TripCreated.model_validate(created.data) == first
    assert [wish.id for wish in first.wishes] == ["w1"]
    assert broker.failed == []
