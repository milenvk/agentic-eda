"""The Trip's operations inside the library's activations, on its in-memory adapters: the facts
handed to `answer` are published in that order after the commit, each plan request under the id
recorded for it by the Trip, a plan is created with the Trip under an id generated from the answer's
event id and its position, and a rejected request leaves its blank row: a redelivery of the
request is found already handled, and the fact of a request holds the wishes read in the run
committed.

The agent here is the code path of a request and of an answer, the scoping turn scripted: no
model is called, and combining is not part of it. Nothing in it calls `eda.publish`. Its state
is located as Booking's wiring locates it, and planning's answers come from the stand-in
Planner, attached through the library as the Planner is."""

from contextlib import asynccontextmanager

import pytest
from agentic_eda import connect, eda
from agentic_eda.activator import Activator
from agentic_eda.broker import InvalidEventFormat, UnprocessableEvent, WireEvent
from agentic_eda.contracts import data_of, render_key
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.memory_journal import InMemoryJournal
from agentic_eda.publishing import derived_id, publish_fact
from booking_agent import trip as trip_module
from booking_agent.agent import hand_over
from booking_agent.trip import ItemAnswer, Option, Plan, ReadWish, Trip
from booking_agent.wiring import declarations
from conftest import ANNA, DAVID, J, P, budget, d, flights, flown, stay, stayed, trip
from planners import SOURCE as PLANNER
from pydantic import ValidationError
from planners import Planner, answer_to, delivered_again, expected
from travel_agency.events.booking import (
    ClarificationRequested,
    ProposalReady,
    TripCreated,
    TripRequested,
    TripRequestRejected,
)
from travel_agency.event_types import PLAN_REQUESTED
from travel_agency.events.planning import PlanProposed, PlanRequested
from trips import NOW, STATED, requested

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
            trip.scope_wishes(SCOPED)
        hand_over(trip.created(request), *trip.request_planning(ids=activation.ids_of))
        return
    plan = trip.record_answer(request)
    if plan is None:
        answering = request.attributes_.causationid
        activation.answer(eda.Nothing(reason=f"no request {answering} is awaited"))
        return
    activation.create(plan)
    activation.answer(eda.Nothing(reason="other answers are awaited"))


@pytest.fixture
def journal() -> InMemoryJournal:
    return InMemoryJournal(SOURCE, "trips", created_table="plans")


@pytest.fixture
def broker() -> InMemoryBroker:
    return InMemoryBroker()


@pytest.fixture(autouse=True)
def planner(monkeypatch, broker, journal) -> Planner:
    """The stand-in Planner, answering each request at once with the alternatives found for its
    item; it connects to its stepped delivery, and Booking to the broker itself."""
    planner = Planner(broker, expected(1, {1: [FOUND[1]], 2: [FOUND[2]]}))

    @asynccontextmanager
    async def event_broker(client_name, start="now"):
        yield planner.delivery if client_name == PLANNER else broker

    @asynccontextmanager
    async def opened_journal(client_name, created_table=None):
        yield journal

    monkeypatch.setattr(connect, "event_broker", event_broker)
    monkeypatch.setattr(connect, "journal", opened_journal)
    monkeypatch.setattr(trip_module, "now", lambda: NOW)
    return planner


# Anna and David's flights and stay, as planning finds them.
FOUND = {1: flown([d(10), d(14)], [300]), 2: stayed(d(10), d(14), [400, 350])}


def activator(agent=booking, produced=()) -> Activator:
    """A code agent of Booking's, its state located as Booking's wiring locates it."""
    return Activator(
        agent,
        consumes=eda.consumes(TripRequested, PlanProposed),
        produces=eda.produces(
            TripCreated, TripRequestRejected, PlanRequested, *produced, eda.Nothing
        ),
        state=declarations()["state"],
        created=eda.created(Plan, table="plans"),
        source=SOURCE,
    )


async def stored(journal) -> Trip:
    document, _ = await journal.state_store.load(1)
    return eda.read_tolerantly(Trip, document)


def awaited(trip: Trip) -> list[str]:
    """The ids of the requests recorded as awaited by the Trip, in the order of the items."""
    return [record.awaited.request_id for record in trip.items if record.awaited is not None]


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
    assert second.data["wishes"] == [{"words": "a quiet hotel", "strength": "important", "judged": "item"}]  # fmt: skip
    document, version = await journal.state_store.load(1)
    assert (document["status"], version) == ("planning", 1)
    assert broker.failed == []


async def test_the_two_requests_of_one_activation_are_published_under_the_ids_the_trip_records(
    broker, journal
):
    async with activator().running():
        await send(broker, requested(PAIR, preferences=WORDS), "request-1")
        await broker.settled()

    published = broker.of_type(PLAN_REQUESTED)
    assert len({event.id for event in published}) == 2
    assert [event.id for event in published] == awaited(await stored(journal))
    assert all(set(event.data).isdisjoint({"trip_id", "item", "request_id"}) for event in published)


async def test_each_plan_request_is_about_its_trip_and_in_the_lane_of_its_trip_and_its_item(
    broker, journal
):
    """Booking hands the order where it publishes each request, the library renders it, and the
    request's subject is the trip's id, the default of a fact of an agent with a state."""
    async with activator().running():
        await send(broker, requested(PAIR, preferences=WORDS), "request-1")
        await broker.settled()

    published = broker.of_type(PLAN_REQUESTED)
    assert [event.partitionkey for event in published] == [render_key((1, n)) for n in (1, 2)]
    assert [event.subject for event in published] == ["1", "1"]


async def test_a_request_delivered_again_after_a_failed_run_publishes_and_records_the_same_ids(
    broker, journal
):
    """The ids are derived from the request's own id, so a run after a failure gives the same."""
    runs: list[list[str]] = []

    async def failing_once(request) -> None:
        activation = eda.activation()
        trip = activation.state
        trip.open(request)
        trip.scope_wishes(SCOPED)
        asked = trip.request_planning(ids=activation.ids_of)
        runs.append([each.request_id for each in asked])
        hand_over(trip.created(request), *asked)
        if len(runs) == 1:
            raise RuntimeError("the replica stops before its commit")

    async with activator(failing_once).running():
        await send(broker, requested(PAIR, preferences=WORDS), "request-1")
        await broker.settled()
        await send(broker, requested(PAIR, preferences=WORDS), "request-1")  # delivered again
        await broker.settled()

    first, second = runs
    assert first == second
    assert [event.id for event in broker.of_type(PLAN_REQUESTED)] == second
    assert awaited(await stored(journal)) == second
    ((_, error),) = broker.failed
    assert str(error) == "the replica stops before its commit"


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
    assert eda.read_tolerantly(Trip, document) == Trip(trip_id=1)
    assert (document["status"], version) == ("new", 1)
    assert store.handled_events == {(1, "request-1")}
    assert broker.failed == []


async def test_a_plan_is_created_under_an_id_generated_from_the_answers_id_and_its_position(
    broker, journal, planner
):
    async with activator().running(), planner.running():
        await send(broker, requested(PAIR, preferences=WORDS), "request-1")
        await broker.settled()
        stay_asked = broker.of_type(PLAN_REQUESTED)[1]
        answer = answer_to(broker, stay_asked.id)
        await delivered_again(broker, answer)
        await broker.settled()

    plans = journal.created_store.rows
    assert sorted(row["request_event_id"] for row in plans.values()) == sorted(
        f"{answer_to(broker, event.id).id}:0" for event in broker.of_type(PLAN_REQUESTED)
    )
    (row,) = [row for row in plans.values() if row["request_event_id"] == f"{answer.id}:0"]
    assert (row["state"]["request_id"], row["state"]["item"], row["version"]) == (stay_asked.id, 2, 1)  # fmt: skip
    assert answered_since(broker, answer.id) == []
    document, version = await journal.state_store.load(1)
    assert document["items"][1]["plan"]["request_id"] == stay_asked.id
    assert version == 3
    assert broker.failed == []


def an_answer(request: WireEvent) -> PlanProposed:
    """An answer to a request, with the alternatives found for the item of its rendered key:
    for a test of an answer given by no Planner, published by hand with an envelope of the
    test's own. A key not expected raises."""
    found = {render_key((1, item)): [alternative] for item, alternative in FOUND.items()}
    return PlanProposed(alternatives=found[request.partitionkey])


async def published_by_hand(broker, request: WireEvent, data: dict, **attributes) -> None:
    """An answer of the test's own to a request, its data as given: about the request's trip,
    named by its `causationid` and in its lane unless told otherwise."""
    envelope = {"causationid": request.id, "partitionkey": request.partitionkey, **attributes}
    if envelope.get("subject", "") is None:
        del envelope["subject"]
    else:
        envelope.setdefault("subject", request.subject)
    await broker.publish("planning.PlanProposed", PLANNER, data, id="answer-1", attributes=envelope)
    await broker.settled()


async def test_an_answer_holding_a_field_unknown_to_its_class_is_recorded(broker, journal):
    """Booking reads planning's answer tolerantly: a field of a later build is ignored."""
    async with activator().running():
        await send(broker, requested(PAIR, preferences=WORDS), "request-1")
        await broker.settled()
        request = broker.of_type(PLAN_REQUESTED)[1]
        data = {**data_of(an_answer(request)), "rating": "five stars"}
        await published_by_hand(broker, request, data)

    (row,) = journal.created_store.rows.values()
    assert (row["state"]["request_id"], row["state"]["item"]) == (request.id, 2)
    assert broker.failed == [] and broker.unprocessable == []


async def test_an_answer_in_a_lane_of_no_shape_is_recorded_on_the_item_awaiting_its_cause(
    broker, journal
):
    """Booking reads no key: the item is the one awaiting the request the answer names."""
    async with activator().running():
        await send(broker, requested(PAIR, preferences=WORDS), "request-1")
        await broker.settled()
        request = broker.of_type(PLAN_REQUESTED)[1]
        data = data_of(an_answer(request))
        await published_by_hand(broker, request, data, partitionkey="a lane, of no shape")

    (row,) = journal.created_store.rows.values()
    assert (row["state"]["request_id"], row["state"]["item"]) == (request.id, 2)
    assert (await stored(journal)).record(2).plan.request_id == request.id


async def test_an_answer_of_the_earlier_shape_validates_and_is_parked_for_its_missing_subject(
    broker, journal
):
    """A plan of the earlier build holds the three removed fields in its data and no subject:
    read tolerantly it validates, and no Trip is named."""
    async with activator().running():
        await send(broker, requested(PAIR, preferences=WORDS), "request-1")
        await broker.settled()
        request = broker.of_type(PLAN_REQUESTED)[1]
        before, _ = await journal.state_store.load(1)
        earlier = {**data_of(an_answer(request)), "trip_id": 1, "item": 2, "request_id": "1-2"}
        await published_by_hand(broker, request, earlier, subject=None)

    ((_, error),) = broker.unprocessable
    assert isinstance(error, InvalidEventFormat)
    assert "subject" in str(error) and "never validates" not in str(error)
    assert journal.created_store.rows == {}
    assert (await journal.state_store.load(1))[0] == before


async def test_a_stored_trip_holding_fields_of_a_later_build_is_loaded_and_its_answer_recorded(
    broker, journal, planner
):
    """The Trip is built strictly and loaded tolerantly: a key unknown to this build, at the top
    of the stored document and inside an awaited brief, is ignored, and the answer is recorded."""
    async with activator().running():
        await send(broker, requested(PAIR, preferences=WORDS), "request-1")
        await broker.settled()
        row = journal.state_store.rows[1]
        row["state"]["rating"] = "five stars"
        for record in row["state"]["items"]:
            record["awaited"]["brief"]["seating"] = "together"
        version = row["version"]
        async with planner.running():  # the requests delivered to the Planner, and answered
            for request in broker.of_type(PLAN_REQUESTED):
                await delivered_again(broker, request)
            await broker.settled()

    assert len(journal.created_store.rows) == 2
    assert journal.state_store.rows[1]["version"] > version
    assert broker.failed == [] and broker.unprocessable == []


async def test_a_stored_brief_of_the_earlier_build_fails_at_load_by_its_missing_wishes(
    broker, journal, planner
):
    """A brief holding the earlier text of preferences and no wishes is a row of an earlier
    build: the tolerant load forgives an unknown field and never a missing one."""
    async with activator().running():
        await send(broker, requested(PAIR, preferences=WORDS), "request-1")
        await broker.settled()
        row = journal.state_store.rows[1]
        brief = row["state"]["items"][1]["awaited"]["brief"]
        del brief["wishes"]
        brief["preferences"] = "The parties' wishes that apply to this item:\n  1. a quiet hotel"
        version = row["version"]
        async with planner.running():  # the request delivered to the Planner, and answered
            await delivered_again(broker, broker.of_type(PLAN_REQUESTED)[1])
            await broker.settled()

    ((_, error),) = broker.failed
    assert isinstance(error, ValidationError)
    assert [(e["type"], e["loc"][-1]) for e in error.errors()] == [("missing", "wishes")]
    assert journal.state_store.rows[1]["version"] == version
    assert journal.created_store.rows == {}


async def test_an_answer_to_no_awaited_request_answers_nothing(broker, journal):
    async with activator().running():
        await send(broker, requested(PAIR, preferences=WORDS), "request-1")
        await broker.settled()
        before, _ = await journal.state_store.load(1)
        request = broker.of_type(PLAN_REQUESTED)[0]
        never = {"causationid": "a request never asked"}
        await publish_fact(
            broker,
            PLANNER,
            an_answer(request),
            attributes=never,
            id="answer-9",
            subject="1",
            order_by=(request.partitionkey,),
        )
        await broker.settled()

    assert answered_since(broker, "answer-9") == []
    assert journal.created_store.rows == {}
    after, _ = await journal.state_store.load(1)
    assert after == before
    assert broker.failed == [] and broker.unprocessable == []


@pytest.mark.parametrize(
    "subject, raised, refusal",
    [
        (None, InvalidEventFormat, "names no Trip: its attribute subject is missing or null"),
        ("trip 1", InvalidEventFormat, "names no Trip: its attribute subject 'trip 1' is no id"),
        ("9", UnprocessableEvent, "has no Trip 9"),
    ],
)
async def test_an_answer_whose_subject_locates_no_trip_is_an_unprocessable_event(
    broker, journal, subject, raised, refusal
):
    async with activator().running():
        await send(broker, requested(PAIR, preferences=WORDS), "request-1")
        await broker.settled()
        request = broker.of_type(PLAN_REQUESTED)[0]
        before, _ = await journal.state_store.load(1)
        cause = {"causationid": request.id}
        await publish_fact(
            broker,
            PLANNER,
            an_answer(request),
            attributes=cause,
            subject=subject,
            order_by=(request.partitionkey,),
        )
        await broker.settled()

    ((_, error),) = broker.unprocessable
    assert type(error) is raised and refusal in str(error)
    assert journal.created_store.rows == {}
    after, _ = await journal.state_store.load(1)
    assert after == before


async def test_a_rerun_after_a_refused_commit_sees_none_of_the_refused_runs_calls(
    broker, journal, planner
):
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
        hand_over(*trip.combine(list(plans.values()), ids=activation.ids_of))
        option = Option(fares=["1-01a", "2-01b"], label="one", rationale="as asked", gives_up=[])
        activation.answer(trip.present([option]))
        if len(seen) == 1:  # another replica commits the trip first, once
            journal.state_store.rows[trip.trip_id]["version"] += 1

    async with activator(proposing, (ProposalReady, ClarificationRequested)).running():
        async with planner.running():
            await send(broker, requested(PAIR, preferences=WORDS), "request-1")
            await broker.settled()

    assert seen == [(0, None), (0, None)]
    last = answer_to(broker, broker.of_type(PLAN_REQUESTED)[1].id)
    assert answered_since(broker, last.id) == ["booking.ProposalReady"]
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
    trip = eda.read_tolerantly(Trip, document)
    assert TripCreated.model_validate(created.data).wishes == trip.revision.wishes
    assert [wish["id"] for wish in created.data["wishes"]] == ["w1"]
    assert trip.wishes_read == 1
    assert broker.failed == []


async def test_a_rerun_after_a_refused_commit_publishes_the_fact_composed_by_the_first_run(
    broker, journal
):
    """The ids of the wishes and of the plan requests are generated in the run: a run whose
    commit is refused leaves no count behind, so its rerun generates the same ids, composes the
    same fact, and records the ids of the requests published by it."""
    composed: list[TripCreated] = []
    asked: list[list[str]] = []

    async def refused_once(request) -> None:
        activation = eda.activation()
        trip = activation.state
        trip.open(request)
        trip.scope_wishes(SCOPED)
        composed.append(trip.created(request))
        requests = trip.request_planning(ids=activation.ids_of)
        asked.append([each.request_id for each in requests])
        hand_over(composed[-1], *requests)
        if len(composed) == 1:  # another replica commits the trip first, once
            journal.state_store.rows[trip.trip_id]["version"] += 1

    async with activator(refused_once).running():
        await send(broker, requested(PAIR, preferences=WORDS), "request-1")
        await broker.settled()

    first, second = composed
    assert first == second
    (created,) = broker.of_type("booking.TripCreated")
    assert TripCreated.model_validate(created.data) == first
    assert [wish.id for wish in first.wishes] == ["w1"]
    first_ids, second_ids = asked
    assert first_ids == second_ids == awaited(await stored(journal))
    assert [event.id for event in broker.of_type(PLAN_REQUESTED)] == second_ids
    assert broker.failed == []
