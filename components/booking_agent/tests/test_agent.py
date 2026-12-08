"""The Booking agent through the activator: the workflow on the in-memory broker.

Two agents share the broker: the Booking agent on ADK, with a scripted LLM for the reply,
and a stand-in for the Planner, a plain function answering every planning request with the
same proposal. The store is the in-memory one.
"""

from contextlib import asynccontextmanager

import pytest
from conftest import CUSTOMER, FakeLlm, calls, proposal, says, trip_request

from agentic_eda import connect, eda
from agentic_eda.activator import Activator, NoAnswer
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.memory_journal import InMemoryJournal
from agentic_eda.memory_state_store import InMemoryStateStore
from agentic_eda.publishing import publish_fact
from booking_agent.agent import build_agent
from booking_agent.trip import Trip
from travel_agency import event_types as types
from travel_agency.events.booking import (
    ClarificationRequested,
    CustomerReplied,
    ItineraryApproved,
    ItineraryRejected,
    ProposalReady,
    TripChanged,
    TripCreated,
    TripRequested,
    TripRequestRejected,
)
from travel_agency.events.planning import ItineraryProposed, ItineraryRequested

CHANNEL = "CustomerChannel"


@pytest.fixture
def system(monkeypatch) -> tuple[InMemoryBroker, InMemoryStateStore]:
    broker, journal = InMemoryBroker(), InMemoryJournal("BookingAgent", "trips")

    @asynccontextmanager
    async def fake_event_broker(client_name, start="now"):
        yield broker

    @asynccontextmanager
    async def fake_journal(client_name, created_table=None):
        yield journal

    monkeypatch.setattr(connect, "event_broker", fake_event_broker)
    monkeypatch.setattr(connect, "journal", fake_journal)
    return broker, journal.state_store


def booking_agent(llm: FakeLlm) -> Activator:
    return Activator(
        build_agent(llm),
        consumes=eda.consumes(
            TripRequested, TripCreated, ItineraryProposed, CustomerReplied, ItineraryRejected, TripChanged
        ),
        produces=eda.produces(
            TripCreated, TripRequestRejected, ItineraryRequested, ProposalReady,
            ItineraryApproved, ItineraryRejected, TripChanged, ClarificationRequested, eda.Nothing,
        ),
        state=eda.state(Trip, key="trip_id", created_by=[TripRequested]),
        source="BookingAgent",
    )  # fmt: skip


def planner() -> Activator:
    proposals = iter(range(1, 100))

    async def plan(request: ItineraryRequested) -> ItineraryProposed:
        return proposal(request.trip_id, f"p-{next(proposals)}", request_id=request.request_id)

    return Activator(
        plan,
        consumes=eda.consumes(ItineraryRequested),
        produces=eda.produces(ItineraryProposed),
        source="ItineraryPlannerAgent",
    )


async def request(broker: InMemoryBroker, **changes):
    event = await publish_fact(
        broker, CHANNEL, trip_request(**changes), attributes={"correlationid": "wf-1"}
    )
    await broker.settled()
    return event


async def reply(broker: InMemoryBroker, words: str, proposal_id: str = "p-1", trip_id: int = 1, question: str | None = None):  # fmt: skip
    """What the customer said and, when booking asked one, the question being answered."""
    await publish_fact(
        broker,
        CHANNEL,
        CustomerReplied(trip_id=trip_id, customer_id=CUSTOMER, proposal_id=proposal_id, words=words, answering=question),  # fmt: skip
        attributes={"correlationid": "wf-1"},
    )
    await broker.settled()


async def redeliver(broker: InMemoryBroker, event) -> None:
    """The same event once more, as a broker delivers one that was never acknowledged."""
    await broker.publish(event.type, event.source, event.data, id=event.id, attributes={"correlationid": "wf-1", "partitionkey": event.partitionkey})  # fmt: skip
    await broker.settled()


def types_published(broker: InMemoryBroker) -> list[str]:
    return [event.type for event in broker.published]


# --- the activations with no LLM call


async def test_a_request_becomes_a_trip_a_planning_request_and_a_proposal_for_the_customer(system, llm):  # fmt: skip
    broker, store = system
    async with booking_agent(llm).running(), planner().running():
        requested = await request(broker)

    assert types_published(broker) == [
        types.TRIP_REQUESTED,
        types.TRIP_CREATED,
        types.ITINERARY_REQUESTED,
        types.ITINERARY_PROPOSED,
        types.PROPOSAL_READY,
    ]
    created, planning, _, ready = broker.published[1:]
    assert created.causationid == requested.id and created.partitionkey == "1"
    assert planning.causationid == created.id  # the trip's own event caused the request
    assert all(event.correlationid == "wf-1" for event in broker.published)
    assert ready.data["proposal_id"] == "p-1"
    assert (created.data["trip_reference"], ready.data["proposal_reference"]) == ("4SZLCW", "4SZLCW-1")  # fmt: skip
    assert requested.partitionkey == str(CUSTOMER)  # the request: no trip yet, so the customer
    assert all(event.data["customer_id"] == CUSTOMER for event in (created, ready))
    assert llm.requests == []  # no LLM was called for any of this
    document, version = await store.load(1)
    assert (document["status"], version) == ("proposed", 3)


async def test_a_request_that_fails_the_checks_is_rejected_under_the_customers_key(system, llm):  # fmt: skip
    broker, store = system
    async with booking_agent(llm).running():
        await request(broker, budget={"amount": 0, "currency": "USD"})

    (rejected,) = broker.of_type(types.TRIP_REQUEST_REJECTED)
    assert rejected.partitionkey == str(CUSTOMER) and "more than nothing" in rejected.data["reason"]
    assert rejected.data["conversation_id"] == "conv-1"  # the requester matches its answer by it
    assert broker.of_type(types.TRIP_CREATED) == []
    assert (await store.load(1))[0]["status"] == "new"  # the row exists; no trip does


async def test_a_redelivered_request_creates_nothing_twice(system, llm):
    broker, _ = system
    async with booking_agent(llm).running():
        requested = await request(broker)
        await broker.publish(requested.type, requested.source, requested.data, id=requested.id, attributes={"correlationid": "wf-1", "partitionkey": requested.partitionkey})  # fmt: skip
        await broker.settled()

    assert len(broker.of_type(types.TRIP_CREATED)) == 1


async def test_a_proposal_the_trip_refuses_is_acknowledged_with_nothing(system, llm):
    broker, store = system
    async with booking_agent(llm).running(), planner().running():
        await request(broker)
        # The Planner's activation ran twice (published, then died before acknowledging):
        # a second proposal for the same request, under ids of its own.
        again = proposal(1, "p-1-again", request_id="1-1")
        await publish_fact(broker, "ItineraryPlannerAgent", again, attributes={"correlationid": "wf-1"})  # fmt: skip
        await broker.settled()
        second = broker.of_type(types.ITINERARY_PROPOSED)[-1]

    assert broker.failed == []  # answered, with Nothing: the event is done
    document, version = await store.load(1)
    assert [p["proposal_id"] for p in document["proposals"]] == ["p-1"]
    assert (1, second.id) in store.handled_events and version == 4
    assert len(broker.of_type(types.PROPOSAL_READY)) == 1


# --- the reply, read by the LLM into one operation


async def test_the_llm_reads_the_reply_against_the_proposal_and_approves(system):
    broker, store = system
    llm = FakeLlm(script=[calls("approve", proposal_id="p-1", rank=1)], requests=[])
    async with booking_agent(llm).running(), planner().running():
        await request(broker)
        await reply(broker, "The one with the morning flights, please.")

    (approved,) = broker.of_type(types.ITINERARY_APPROVED)
    assert approved.data == {"trip_id": 1, "customer_id": CUSTOMER, "proposal_id": "p-1", "rank": 1}
    assert (await store.load(1))[0]["status"] == "approved"
    # The LLM saw the proposal and the words, once: an accepted operation ends its turn.
    assert len(llm.requests) == 1
    prompt = llm.requests[0].config.system_instruction
    assert "best value, 3,100 USD" in prompt
    reply_as_sent = llm.requests[0].contents[-1].parts[0].text
    assert "p-1" in reply_as_sent and "morning flights" in reply_as_sent  # the id is in the reply, not the prose
    assert len(llm.requests[0].contents) == 1  # no history re-sent


async def test_a_refused_operation_returns_to_the_llm_as_an_observation(system):
    broker, _ = system
    llm = FakeLlm(
        script=[calls("approve", proposal_id="p-1", rank=4), calls("approve", proposal_id="p-1", rank=3)],  # fmt: skip
        requests=[],
    )
    async with booking_agent(llm).running(), planner().running():
        await request(broker)
        await reply(broker, "The evening one.")

    (approved,) = broker.of_type(types.ITINERARY_APPROVED)
    assert approved.data["rank"] == 3
    observation = llm.requests[1].contents[-1].parts[0].function_response.response
    assert "no itinerary ranked 4" in str(observation)


async def test_one_response_makes_one_decision_and_a_second_call_in_it_is_refused(system):
    broker, store = system
    both = [*calls("request_clarification", proposal_id="p-1", question="Morning or evening?"), *calls("approve", proposal_id="p-1", rank=1)]  # fmt: skip
    llm = FakeLlm(script=[both], requests=[])
    async with booking_agent(llm).running(), planner().running():
        await request(broker)
        await reply(broker, "The first one, or maybe not.")

    (asked,) = broker.of_type(types.CLARIFICATION_REQUESTED)
    assert asked.data["question"] == "Morning or evening?"
    assert broker.of_type(types.ITINERARY_APPROVED) == []  # the second decision was refused
    assert (await store.load(1))[0]["status"] == "awaiting clarification"
    assert broker.failed == []


async def test_a_call_refused_by_the_trips_rules_leaves_the_decision_to_the_next_call(system):
    broker, store = system
    both = [*calls("approve", proposal_id="p-1", rank=4), *calls("approve", proposal_id="p-1", rank=3)]  # fmt: skip
    llm = FakeLlm(script=[both], requests=[])
    async with booking_agent(llm).running(), planner().running():
        await request(broker)
        await reply(broker, "The evening one.")

    (approved,) = broker.of_type(types.ITINERARY_APPROVED)
    assert approved.data["rank"] == 3
    assert (await store.load(1))[0]["status"] == "approved"


async def test_an_ambiguous_reply_earns_a_question_and_the_next_reply_settles_it(system):
    broker, store = system
    llm = FakeLlm(
        script=[
            calls("request_clarification", proposal_id="p-1", question="Which of the three itineraries?", options=["1", "2", "3"]),  # fmt: skip
            calls("approve", proposal_id="p-1", rank=2),
        ],
        requests=[],
    )
    async with booking_agent(llm).running(), planner().running():
        await request(broker)
        await reply(broker, "Sounds good.")
        assert (await store.load(1))[0]["status"] == "awaiting clarification"
        await reply(broker, "The second one.", question="Which of the three itineraries?")

    (asked,) = broker.of_type(types.CLARIFICATION_REQUESTED)
    assert asked.data["question"] == "Which of the three itineraries?"
    assert "You already asked" not in llm.requests[0].config.system_instruction  # the line is left out
    assert "You already asked: Which of the three" in llm.requests[1].config.system_instruction
    assert broker.of_type(types.ITINERARY_APPROVED)[0].data["rank"] == 2


async def test_a_change_and_a_rejection_each_send_the_trip_back_to_planning(system):
    broker, store = system
    later = [f"{trip_request().origin_destinations[0].departure_date.year}-05-{day}" for day in (11, 13, 17)]  # fmt: skip
    llm = FakeLlm(
        script=[
            # The arguments as an LLM sends them: dates as strings, the budget as a JSON object.
            calls("change", reason="leaving a day later, the Tuesday fares are too high", departure_dates=later, budget={"amount": 3000, "currency": "USD"}),  # fmt: skip
            calls("reject", proposal_id="p-2", reason="all of them are too expensive"),
        ],
        requests=[],
    )
    async with booking_agent(llm).running(), planner().running():
        await request(broker)
        await reply(broker, "Could we leave a day later? The Tuesday fares are too high.")
        await reply(broker, "No, all of them are too expensive.", proposal_id="p-2")

    (changed,) = broker.of_type(types.TRIP_CHANGED)
    assert changed.data["requirements"]["origin_destinations"][0]["departure_date"] == later[0]
    assert changed.data["requirements"]["budget"] == {"amount": 3000, "currency": "USD"}
    (rejected,) = broker.of_type(types.ITINERARY_REJECTED)
    planning = broker.of_type(types.ITINERARY_REQUESTED)
    assert [event.data.get("reason") for event in planning] == [
        None,
        "leaving a day later, the Tuesday fares are too high",
        "all of them are too expensive",
    ]
    assert planning[1].causationid == changed.id and planning[2].causationid == rejected.id
    assert [event.data["proposal_id"] for event in broker.of_type(types.PROPOSAL_READY)] == ["p-1", "p-2", "p-3"]  # fmt: skip
    assert (await store.load(1))[0]["status"] == "proposed"


async def test_an_llm_that_answers_nothing_fails_before_the_commit_so_the_reply_is_read_again(system):  # fmt: skip
    broker, store = system
    llm = FakeLlm(script=[says(""), calls("approve", proposal_id="p-1", rank=2)], requests=[])
    async with booking_agent(llm).running(), planner().running():
        await request(broker)
        await reply(broker, "The second one.")
        ((failed, error),) = broker.failed
        assert isinstance(error, NoAnswer)
        assert (await store.load(1))[0]["status"] == "proposed"  # as loaded: nothing was committed
        assert (1, failed.id) not in store.handled_events
        await redeliver(broker, failed)

    assert len(llm.requests) == 2  # the redelivery reached the LLM
    assert broker.of_type(types.ITINERARY_APPROVED)[0].data["rank"] == 2


async def test_an_llm_that_answers_in_prose_instead_of_a_tool_call_fails_the_activation(system):
    broker, store = system
    llm = FakeLlm(script=[says("I think they like it.")], requests=[])
    async with booking_agent(llm).running(), planner().running():
        await request(broker)
        await reply(broker, "Sounds good.")

    ((failed, error),) = broker.failed
    assert failed.type == types.CUSTOMER_REPLIED and "not JSON" in str(error)
    assert (await store.load(1))[0]["status"] == "proposed"  # nothing was committed
