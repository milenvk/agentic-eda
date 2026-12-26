"""The Booking agent through the activator and the ADK adapter, on the scripted model.

The agent runs as it is attached in `app.py`: the in-memory broker and stores stand in for
Kafka and PostgreSQL, and the scripted model, reached through LiteLLM's `openai/` route,
stands in for the provider. The stand-in Planner runs beside the agent, attached through the
library as the Planner is, and holds each plan request until a test answers it. Each test loads
the model's answers, publishes the customer's requests, answers planning's requests through the
stand-in, and reads the events published and every request made by the agent. Today is
1 February 2027 on the Trip's clock; the trips travel in March 2027.
"""

import logging
import threading
import typing
from collections.abc import Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta
from types import SimpleNamespace

import pytest
import scripted
from agentic_eda import connect, eda
from agentic_eda.activator import Activator
from agentic_eda.broker import WireEvent
from agentic_eda.contracts import render_key
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.memory_journal import InMemoryJournal
from agentic_eda.memory_state_view import InMemoryStateView
from agentic_eda.publishing import publish_fact
from booking_agent import trip as trip_module
from booking_agent.agent import MERGING_CALLS, PROPOSING_CALLS, build_agent
from booking_agent.prompts import text
from booking_agent.trip import Trip
from booking_agent.wiring import declarations
from conftest import ANNA, DAVID, J, P, budget, d, flights, flown, limit, stay, stayed
from conftest import trip as trip_of
from google.adk.agents.invocation_context import LlmCallsLimitExceededError
from planners import SOURCE as PLANNER
from planners import Planner, expected
from pydantic import TypeAdapter
from scripted import answers, ask, call, merge_wishes, present, restated, says, scope_wishes, wish
from travel_agency.events.booking import (
    ClarificationRequested,
    OptionSelectionRequested,
    ProposalReady,
    ProposalRejectionRequested,
    TripChanged,
    TripChangeRequested,
)
from travel_agency.event_types import PLAN_REQUESTED
from travel_agency.events.planning import Alternative, PlanProposed, PlanRequested
from trips import NOW, STATED, judged_across, judged_on_item, quoted, requested

SOURCE = "BookingAgent"
TURN_EVENTS = ("booking.ProposalReady", "booking.ClarificationRequested")

# Anna and David fly from New York to Lisbon on the 10th and home on the 14th, and share a stay
# between. The first flights are fast, at two fares; the second slow and cheaper.
PAIR = trip_of(
    flights(1, [P(ANNA), P(DAVID)], J(10), J(14)),
    stay(2, [P(ANNA), P(DAVID)], 10, 14),
)
FOUND = {
    1: [flown([d(10), d(14)], [300, 340], best=0), flown([d(10), d(14)], [250], [180, 180])],
    2: [stayed(d(10), d(14), [400, 380], best=0)],
}
# Code's combinations: the cheapest, on the dates asked for, 1-02a 2-01b; the fastest 1-01a
# 2-01b; the one of best-value fares 1-01a 2-01a. One computed by nobody: 1-01b 2-01a.
CHEAPEST, FASTEST, BEST = ["1-02a", "2-01b"], ["1-01a", "2-01b"], ["1-01a", "2-01a"]
UNSEEN = ["1-01b", "2-01a"]


@pytest.fixture(scope="session")
def provider():
    with scripted.Server() as server:
        yield server


@dataclass
class System:
    broker: InMemoryBroker
    journal: InMemoryJournal
    planner: Planner  # the stand-in Planner, holding each request until a test answers it

    def published(self, cause: str) -> list[str]:
        """The types published in answer to one event, in order."""
        return [e.type for e in self.broker.published if getattr(e, "causationid", None) == cause]

    def of_turn(self, cause: str) -> list:
        """The events of a proposing turn: a proposal or a question, published in answer to one
        event."""
        found = [
            e
            for e in self.broker.published
            if getattr(e, "causationid", None) == cause and e.type in TURN_EVENTS
        ]
        return [
            (ProposalReady if e.type == TURN_EVENTS[0] else ClarificationRequested).model_validate(
                e.data
            )
            for e in found
        ]


@pytest.fixture
def system(monkeypatch, provider) -> System:
    for name in (
        "BOOKING_MODEL",
        "BOOKING_FALLBACK_MODEL",
        "LLM_FALLBACK_MODEL",
        "LLM_TEMPERATURE",
        "LLM_REASONING_EFFORT",
        "BOOKING_PROPOSING_CAP",
        "PROMPT_VERSION",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LLM_MODEL", f"openai/{scripted.MODEL}")
    monkeypatch.setenv("OPENAI_API_BASE", provider.base)
    monkeypatch.setenv("OPENAI_API_KEY", "scripted")
    broker, journal = InMemoryBroker(), InMemoryJournal(SOURCE, "trips", created_table="plans")
    planner = Planner(broker, expected(1, FOUND), held=True)

    @asynccontextmanager
    async def event_broker(client_name, start="now"):
        yield planner.delivery if client_name == PLANNER else broker

    @asynccontextmanager
    async def opened_journal(client_name, created_table=None):
        yield journal

    monkeypatch.setattr(connect, "event_broker", event_broker)
    monkeypatch.setattr(connect, "journal", opened_journal)
    monkeypatch.setattr(trip_module, "now", lambda: NOW)
    scripted.script()
    return System(broker, journal, planner)


def booking(system: System) -> Activator:
    """The Booking agent attached as `app.py` attaches it, on the in-memory ports."""
    agent = build_agent(plans=InMemoryStateView(system.journal.created_store))
    return Activator(agent, **declarations(), source=SOURCE)


@asynccontextmanager
async def running(system: System, activator: Activator | None = None):
    """The Booking agent running, the stand-in Planner running beside it."""
    async with (activator or booking(system)).running(), system.planner.running():
        yield


async def test_an_activation_of_a_class_the_dispatch_does_not_name_raises(monkeypatch, system):
    """`eda.consumes` refuses any other class at the edge; the dispatch names each class
    answered, and raises on any other in place of answering with nothing."""
    agent = build_agent(plans=InMemoryStateView(system.journal.created_store))
    activation = SimpleNamespace(request=SimpleNamespace(), state=Trip(trip_id=1))
    monkeypatch.setattr(eda, "activation", lambda: activation)
    with pytest.raises(TypeError, match="SimpleNamespace"):
        async for _ in agent._run_async_impl(None):
            pass


async def send(system: System, fact, id: str) -> None:
    await publish_fact(
        system.broker, "Script", fact, attributes={"time": STATED.isoformat()}, id=id
    )
    await system.broker.settled()


def requested_plans(system: System, cause: str) -> list[WireEvent]:
    """The plan requests published in answer to one event, as on the wire, in order."""
    return [
        e
        for e in system.broker.published
        if e.type == "planning.PlanRequested" and getattr(e, "causationid", None) == cause
    ]


def asked(event: WireEvent) -> PlanRequested:
    """What a plan request asks: its data, read as built."""
    return PlanRequested.model_validate(event.data)


def lanes(*items: int) -> list[str]:
    """The keys of trip 1's plan requests for the items given, as the library renders them."""
    return [render_key((1, item)) for item in items]


async def answer_every(system: System, found=FOUND) -> str:
    """Every request held by the stand-in Planner answered with what is found for its item, in
    the order published: the id of the last answer, whose activation combines. An item found
    with nothing is answered with planning's reason."""
    system.planner.alternatives = expected(1, found)
    answers = [await system.planner.answer(id=request.id) for request in system.planner.delivery.kept[:]]  # fmt: skip
    return answers[-1].id


async def planned(system: System, requirements=PAIR, found=FOUND) -> str:
    """The trip requested and every item answered: the id of the last answer, whose activation
    combines."""
    await send(system, requested(requirements), "request-1")
    return await answer_every(system, found)


def turns() -> list[str]:
    return list(scripted.by_turn(scripted.requests()))


# --- the proposing turn, and its count of model requests


async def test_a_turn_presenting_only_codes_own_combinations_costs_one_request(system):
    scripted.script(answers(present(CHEAPEST, FASTEST)))
    async with running(system):
        last = await planned(system)

    (proposal,) = system.of_turn(last)
    assert [len(option.picks) for option in proposal.itineraries] == [2, 2]
    assert turns() == ["propose"]
    assert system.broker.failed == []


async def test_an_option_code_did_not_compute_is_presented_at_the_first_request(system):
    scripted.script(answers(present(UNSEEN)))
    async with running(system):
        last = await planned(system)

    (proposal,) = system.of_turn(last)
    assert str(proposal.itineraries[0].total.amount) == "740.00"
    assert turns() == ["propose"]


async def stored(system: System) -> Trip:
    document, _ = await system.journal.state_store.load(1)
    return eda.read_tolerantly(Trip, document)


async def test_a_proposing_request_holds_the_built_text_and_no_events_json(system):
    scripted.script(answers(present(CHEAPEST)))
    async with running(system):
        last = await planned(system)

    (record,) = scripted.requests()
    said = "\n".join(str(message.get("content")) for message in record["messages"])
    assert heading_of("propose", "catalogue") in said and "1-02a" in said
    recorded = [item.plan.request_id for item in (await stored(system)).items]
    assert len(recorded) == 2 and not [id for id in recorded if id in said]
    assert '"alternatives"' not in said
    assert len(system.of_turn(last)) == 1


async def test_the_propose_agent_offers_present_and_request_clarification_alone(system):
    scripted.script(answers(present(CHEAPEST)))
    async with running(system):
        await planned(system)

    (record,) = scripted.requests()
    assert record["tools"] == ["present", "request_clarification"]


NO_FARE = "option 1: 1-09a names no fare on offer"


async def test_after_a_refused_first_call_the_second_requests_last_message_holds_the_reason(
    system,
):
    scripted.script(
        answers(present(["1-09a", "2-01a"])),
        answers(present(CHEAPEST), last_contains=[NO_FARE]),
    )
    async with running(system):
        last = await planned(system)

    _, second = scripted.requests()
    assert NO_FARE in second["last_message"]
    assert len(system.of_turn(last)) == 1


async def test_a_wish_given_up_is_named_by_id_and_told_by_the_trips_own_record_of_it(system):
    """The entry of an option through the model's call: refused for a party not asking the wish,
    then accepted, the wish and the party's name copied by code."""

    def giving_up(party: int) -> dict:
        entry = {"wish": "w1", "parties": [party]}
        given = {"fares": CHEAPEST, "label": "cheapest", "rationale": "as read"}
        return call("present", options=[{**given, "gives_up": [entry]}], suggestions=[])

    not_asking = "option 1: party 3 does not ask 'w1': the parties asking it are 1 and 2"
    scripted.script(
        answers(scope_wishes(wish("a terrace", {1: False, 2: True}))),
        answers(giving_up(3)),
        answers(giving_up(DAVID), last_contains=[not_asking]),
    )
    async with running(system):
        await send(system, requested(PAIR, preferences="a terrace"), "request-1")
        last = await answer_every(system)

    (proposal,) = system.of_turn(last)
    ((entry,),) = [option.gives_up for option in proposal.itineraries]
    assert (entry.wish.id, entry.wish.words) == ("w1", "a terrace")
    assert entry.model_dump()["parties"] == [{"party": DAVID, "name": "Party 2"}]
    assert turns() == ["scope", "propose", "propose"]


async def test_a_trip_whose_every_item_has_one_alternative_of_one_fare_costs_no_request(system):
    found = {1: [flown([d(10), d(14)], [300])], 2: [stayed(d(10), d(14), [400])]}
    async with running(system):
        last = await planned(system, found=found)

    assert [type(e).__name__ for e in system.of_turn(last)] == ["ProposalReady"]
    assert scripted.requests() == []


# --- how a proposing turn ends, kept by the agent


async def test_a_third_refused_present_hands_the_turn_to_codes_rule_at_three_requests(system):
    """Each refusal is the Trip's own reason, answered to the model, which tries again in the
    same turn; the third ends the turn, and code answers by its rule."""
    scripted.script(answers(present(["1-09a", "2-01a"]), times=None))
    async with running(system):
        last = await planned(system)

    assert turns() == ["propose"] * 3
    told = scripted.tool_answers(scripted.requests()[2])
    assert told == [{"error": NO_FARE}] * 2
    (proposal,) = system.of_turn(last)
    assert "were not weighed" in proposal.itineraries[0].rationale
    assert system.broker.failed == []


async def test_a_fare_cut_by_the_cap_is_not_shown(system, monkeypatch):
    monkeypatch.setenv("BOOKING_PROPOSING_CAP", "2")
    found = {
        1: [
            flown([d(10), d(14)], [300], best=0),
            flown([d(10), d(14)], [310], [90, 90]),
            flown([d(10), d(14)], [320], [100, 100]),
        ],
        2: [stayed(d(10), d(14), [400], best=0)],
    }
    scripted.script(answers(present(["1-01a", "2-01a"])))
    async with running(system):
        last = await planned(system, found=found)

    (first,) = scripted.requests()
    assert "1-03a" not in str(first["messages"])
    assert len(system.of_turn(last)) == 1


NOT_SHOWN = "option 1: 1-03a names no fare shown"


async def test_a_fare_on_offer_but_cut_by_the_cap_is_refused_as_not_shown(system, monkeypatch):
    """The model names a fare cut from its request: refused with the reason, and the model
    presents again in the same turn."""
    monkeypatch.setenv("BOOKING_PROPOSING_CAP", "2")
    found = {
        1: [
            flown([d(10), d(14)], [300], best=0),
            flown([d(10), d(14)], [310], [90, 90]),
            flown([d(10), d(14)], [320], [100, 100]),
        ],
        2: [stayed(d(10), d(14), [400], best=0)],
    }
    scripted.script(
        answers(present(["1-03a", "2-01a"])),
        answers(present(["1-01a", "2-01a"]), last_contains=[NOT_SHOWN]),
    )
    async with running(system):
        last = await planned(system, found=found)

    first, second = scripted.requests()
    assert "1-03a" not in str(first["messages"])
    assert scripted.tool_answers(second) == [{"error": NOT_SHOWN}]
    (proposal,) = system.of_turn(last)
    assert proposal.itineraries[0].total.amount == 700


async def test_a_malformed_present_is_answered_by_its_validation_and_counted_among_the_three(
    system,
):
    scripted.script(answers(call("present", options="1-01a 2-01a"), times=None))
    async with running(system):
        last = await planned(system)

    records = scripted.requests()
    assert len(records) == 3  # the third refused call ends the turn
    refusal = scripted.tool_answers(records[1])[-1]
    assert "Input should be a valid list" in refusal["error"]
    (proposal,) = system.of_turn(last)
    assert "were not weighed" in proposal.itineraries[0].rationale


async def test_both_requests_of_a_turn_show_the_same_text_though_an_offer_lapses_between(
    system, monkeypatch
):
    # The clock passes the offer's end once the model has been asked for the first time.
    later = NOW + timedelta(hours=3)
    monkeypatch.setattr(trip_module, "now", lambda: later if scripted.requests() else NOW)
    lapsing = quoted(FOUND[2][0], "h-1", "h-2", valid_until=NOW + timedelta(hours=1))
    scripted.script(answers(present(["1-09a", "2-01a"])), answers(present(UNSEEN)))
    async with running(system):
        last = await planned(system, found={1: FOUND[1], 2: [lapsing]})

    first, second = scripted.requests()
    assert first["messages"][1] == second["messages"][1]  # the built text, unchanged
    (proposal,) = system.of_turn(last)
    assert proposal.itineraries[0].total.amount == 740


# --- both turns in one activation


PAIR_WITH_WISHES = PAIR.model_copy(update={"budgets": [budget(at_most=limit(2000))]})
WORDS = "a quiet hotel"  # the parties' words on the request for PAIR_WITH_WISHES
QUIET = scope_wishes(wish("a quiet hotel", {1: False, 2: True}))


async def test_the_proposing_request_after_a_scoping_turn_holds_nothing_of_the_scoping_turn(
    system,
):
    found = {1: FOUND[1], 2: FOUND[2]}
    scripted.script(answers(QUIET), answers(present(CHEAPEST)))
    async with running(system):
        await send(system, requested(PAIR_WITH_WISHES, preferences=WORDS), "request-1")
        last = await answer_every(system, found)

    _, proposing = scripted.requests()
    assert [message["role"] for message in proposing["messages"]] == ["system", "user"]
    said = proposing["messages"][1]["content"]
    assert heading_of("propose", "catalogue") in said
    assert text("scope").splitlines()[0] not in said
    assert len(system.of_turn(last)) == 1


async def test_a_scoping_request_holds_no_budget(system):
    scripted.script(answers(QUIET))
    async with running(system):
        await send(system, requested(PAIR_WITH_WISHES, preferences=WORDS), "request-1")

    (scoping,) = scripted.requests()
    said = "\n".join(str(message.get("content")) for message in scoping["messages"])
    assert "a quiet hotel" in said
    assert "2,000" not in said and "budget" not in said.lower()
    assert scoping["tools"] == ["scope_wishes"]


SCOPE_TOOLS = ["scope_wishes"]
MERGE_TOOLS = ["merge_wishes"]
PROPOSE_TOOLS = ["present", "request_clarification"]
REFUSED = present(["1-09a", "2-01a"])  # refused by the Trip: no such fare


def heading_of(name: str, slot: str) -> str:
    """The heading introducing `{slot}`: the part before `{slot}` on its line, or the line above
    where `{slot}` stands alone."""
    token = f"{{{slot}}}"
    lines = text(name).splitlines()
    (index,) = [i for i, each in enumerate(lines) if token in each]
    if lines[index] == token:
        return lines[index - 1]
    return lines[index].split(token)[0]


async def test_a_partys_name_changed_reads_the_wishes_no_more_and_its_proposing_turn_ends_by_codes_rule(
    system,
):
    """The scoping turn at its most, three refused calls, then a change of a party's name: no
    model reads the wishes again, the change plans nothing, and its proposing turn at its most,
    three refused presents, ends by code's rule in one event and no failed activation."""
    refused_scope = answers(call("scope_wishes", wishes="all of it"), times=None, tools=SCOPE_TOOLS)
    scripted.script(refused_scope, answers(present(CHEAPEST), tools=PROPOSE_TOOLS))
    async with running(system):
        await send(system, requested(PAIR_WITH_WISHES, preferences=WORDS), "request-1")
        plans = requested_plans(system, "request-1")
        await answer_every(system)
        scripted.script(refused_scope, answers(REFUSED, times=None, tools=PROPOSE_TOOLS))
        # A party's name changed calls for no merge: the wishes stand, and nothing is planned.
        parties = [
            party.model_copy(update={"name": "Anna"}) if party.party == ANNA else party
            for party in PAIR_WITH_WISHES.parties
        ]
        named = PAIR_WITH_WISHES.model_copy(update={"parties": parties})
        await send(system, changed(named), "change-1")

    assert turns() == ["propose"] * 3
    assert system.published("change-1") == ["booking.TripChanged", "booking.ProposalReady"]
    (proposal,) = system.of_turn("change-1")
    assert "were not weighed" in proposal.itineraries[0].rationale
    assert asked(plans[1]).wishes == [judged_across(WORDS)]  # the whole text, trip-wide
    assert system.broker.failed == []


async def test_a_change_of_the_budget_alone_asks_the_model_for_its_proposing_turn_alone(system):
    scripted.script(answers(QUIET), answers(present(CHEAPEST)))
    async with running(system):
        await send(system, requested(PAIR_WITH_WISHES, preferences=WORDS), "request-1")
        await answer_every(system)
        scripted.script(answers(present(CHEAPEST)))
        lowered = PAIR_WITH_WISHES.model_copy(update={"budgets": [budget(at_most=limit(1900))]})
        await send(system, changed(lowered), "change-1")

    assert turns() == ["propose"]
    assert system.published("change-1") == ["booking.TripChanged", "booking.ProposalReady"]


# --- a later turn of a trip: its request holds its own lines, never an earlier turn's


def built_text(record: dict) -> str:
    """The text built for the turn, in place of the activating event."""
    return record["messages"][1]["content"]


async def test_a_rejection_turns_first_request_holds_the_rejections_reason(system):
    scripted.script(answers(present(CHEAPEST, FASTEST)))
    async with running(system):
        last = await planned(system)
        (first,) = scripted.requests()
        (proposal,) = system.of_turn(last)
        scripted.script(answers(present(UNSEEN)))
        rejection = ProposalRejectionRequested(
            trip_id=1, customer_id=1, proposal=proposal.proposal, reason="too slow and too dear"
        )
        await send(system, rejection, "rejection-1")

    (again,) = scripted.requests()
    assert "too slow and too dear" not in built_text(first)
    assert "too slow and too dear" in built_text(again)
    assert built_text(again) != built_text(first)
    assert len(system.of_turn("rejection-1")) == 1


async def test_a_reopened_trips_turns_each_hold_their_own_lines(system):
    """The change's turn shows the earlier choice; the rejection's turn after it shows the
    earlier choice and the rejection's reason. Neither request is an earlier turn's."""
    scripted.script(answers(QUIET), answers(present(CHEAPEST, FASTEST)))
    async with running(system):
        await send(system, requested(PAIR_WITH_WISHES, preferences=WORDS), "request-1")
        last = await answer_every(system)
        _, first = scripted.requests()
        (proposal,) = system.of_turn(last)
        selection = OptionSelectionRequested(
            trip_id=1, customer_id=1, proposal=proposal.proposal, rank=2
        )
        await send(system, selection, "selection-1")
        scripted.script(answers(present(CHEAPEST)))
        lowered = PAIR_WITH_WISHES.model_copy(update={"budgets": [budget(at_most=limit(1900))]})
        await send(system, changed(lowered), "change-1")
        (reopened,) = scripted.requests()
        (proposal,) = system.of_turn("change-1")
        scripted.script(answers(present(UNSEEN)))
        rejection = ProposalRejectionRequested(
            trip_id=1, customer_id=1, proposal=proposal.proposal, reason="the hotel is too loud"
        )
        await send(system, rejection, "rejection-1")
        (rejected,) = scripted.requests()

    earlier = heading_of("propose", "earlier")
    assert earlier not in built_text(first)
    assert f"{earlier}\n  item 1: 1-01a, " in built_text(reopened)
    assert "the hotel is too loud" not in built_text(reopened)
    assert f"{earlier}\n  item 1: 1-01a, " in built_text(rejected)
    assert "the hotel is too loud" in built_text(rejected)
    assert len({built_text(first), built_text(reopened), built_text(rejected)}) == 3
    assert [len(system.of_turn(cause)) for cause in ("change-1", "rejection-1")] == [1, 1]


async def test_a_change_of_one_items_budget_plans_that_item_alone(system):
    scripted.script(answers(present(CHEAPEST)))
    async with running(system):
        await planned(system)
        on_the_stay = PAIR.model_copy(update={"budgets": [budget([2], at_most=limit(900))]})
        await send(system, changed(on_the_stay), "change-1")

    (again,) = requested_plans(system, "change-1")
    assert again.partitionkey == render_key((1, 2))
    assert asked(again).price.at_most.amount.amount == 900
    assert system.published("change-1") == ["booking.TripChanged", "planning.PlanRequested"]


def changed(
    requirements, revision: int = 1, *, words: str = "", written_by: int | None = None
) -> TripChangeRequested:
    """A change of the trip composed from the revision given: the parties' new words, none
    unless told, and no wish withdrawn."""
    return TripChangeRequested(
        trip_id=1,
        customer_id=1,
        requirements=requirements,
        requirements_revision=revision,
        preferences=words,
        withdrawn_wishes=[],
        written_by=written_by,
        reason="a change",
    )


async def test_each_plan_request_is_caused_by_the_request_that_activated_booking(system):
    scripted.script(answers(present(CHEAPEST)))
    async with running(system):
        await planned(system)
        on_the_stay = PAIR.model_copy(update={"budgets": [budget([2], at_most=limit(900))]})
        await send(system, changed(on_the_stay), "change-1")

    causes = [e.causationid for e in system.broker.published if e.type == "planning.PlanRequested"]
    assert causes == ["request-1", "request-1", "change-1"]


# --- the ids of the plan requests: each published under the id recorded for it by the Trip


def published_requests(system: System, cause: str) -> list[str]:
    """The ids of the plan requests published in answer to one event, in order."""
    return [
        e.id
        for e in system.broker.published
        if e.type == PLAN_REQUESTED and getattr(e, "causationid", None) == cause
    ]


def awaited(trip: Trip) -> list[str]:
    return [record.awaited.request_id for record in trip.items if record.awaited is not None]


async def test_the_requests_of_a_trip_requested_are_published_under_the_ids_it_records(system):
    async with running(system):
        await send(system, requested(PAIR), "request-1")

    ids = published_requests(system, "request-1")
    assert len(set(ids)) == 2 and ids == awaited(await stored(system))


async def test_the_requests_of_a_combination_planning_again_are_published_under_the_ids_it_records(  # fmt: skip
    system,
):
    """The stay's offer lapses before the last answer's activation combines: the stay is
    planned again there, and nothing is proposed."""
    lapsed = quoted(FOUND[2][0], "h-1", "h-2", valid_until=NOW)
    async with running(system):
        last = await planned(system, found={1: FOUND[1], 2: [lapsed]})

    ids = published_requests(system, last)
    assert len(ids) == 1 and ids == awaited(await stored(system))
    assert system.of_turn(last) == []


async def test_the_requests_of_an_approval_planning_again_are_published_under_the_ids_it_records(  # fmt: skip
    system, monkeypatch
):
    """The option chosen holds the stay's offer, expired by the time of the selection: the
    stay is planned again in the selection's activation."""
    expiring = quoted(FOUND[2][0], "h-1", "h-2", valid_until=NOW + timedelta(hours=1))
    scripted.script(answers(present(CHEAPEST)))
    async with running(system):
        last = await planned(system, found={1: FOUND[1], 2: [expiring]})
        (proposal,) = system.of_turn(last)
        monkeypatch.setattr(trip_module, "now", lambda: NOW + timedelta(hours=2))
        selection = OptionSelectionRequested(
            trip_id=1, customer_id=1, proposal=proposal.proposal, rank=1
        )
        await send(system, selection, "selection-1")

    ids = published_requests(system, "selection-1")
    assert len(ids) == 1 and ids == awaited(await stored(system))
    assert system.published("selection-1") == ["booking.TripActionRefused", PLAN_REQUESTED]


async def test_an_answer_naming_no_request_is_answered_with_nothing_and_its_own_reason(
    system, caplog
):
    """An answer with no `causationid` names no request: nothing is recorded, and the reason
    says so."""
    async with running(system):
        await send(system, requested(PAIR), "request-1")
        before = await system.journal.state_store.load(1)
        request = system.broker.of_type(PLAN_REQUESTED)[0]
        answer = PlanProposed(alternatives=FOUND[1])
        with caplog.at_level("INFO", logger="Activator"):
            await publish_fact(
                system.broker,
                PLANNER,
                answer,
                id="answer-of-nothing",
                subject="1",
                order_by=(request.partitionkey,),  # the request's key, copied whole
            )
            await system.broker.settled()

    assert system.published("answer-of-nothing") == []
    assert await system.journal.state_store.load(1) != before  # the event handled is recorded
    assert (await stored(system)).items == read_trip(before).items
    assert system.journal.created_store.rows == {}
    assert "answer-of-nothing names no request: it holds no causationid" in caplog.text
    assert system.broker.failed == [] and system.broker.unprocessable == []


async def test_a_stored_plan_whose_brief_holds_a_field_of_a_later_build_is_read_in_a_later_activation(  # fmt: skip
    system,
):
    """A row of the plans is read tolerantly, as the Trip is: a key unknown to this build in its
    brief is ignored when a later activation of the trip reads the plans committed."""
    scripted.script(answers(present(CHEAPEST, FASTEST)))
    async with running(system):
        last = await planned(system)
        (proposal,) = system.of_turn(last)
        for row in system.journal.created_store.rows.values():
            row["state"]["brief"]["seating"] = "together"
        scripted.script(answers(present(UNSEEN)))
        rejection = ProposalRejectionRequested(
            trip_id=1, customer_id=1, proposal=proposal.proposal, reason="too slow and too dear"
        )
        await send(system, rejection, "rejection-1")

    assert len(system.of_turn("rejection-1")) == 1
    assert system.broker.failed == [] and system.broker.unprocessable == []


def read_trip(loaded) -> Trip:
    document, _ = loaded
    return eda.read_tolerantly(Trip, document)


# --- the branches of the dispatch ending with no turn of the model


async def test_a_request_refused_by_the_trip_is_answered_by_its_refusal_alone(system):
    """The request states words, and no model reads them; no item is planned."""
    async with running(system):
        await send(system, requested(PAIR, preferences=WORDS, written_by=9), "request-1")

    assert system.published("request-1") == ["booking.TripRequestRejected"]
    assert scripted.requests() == [] and scripted.unanswered() == []
    assert system.broker.failed == []


async def test_a_change_refused_by_the_trip_is_answered_by_its_refusal_alone(system):
    """The change states new words, and no model merges them; no item is planned."""
    async with running(system):
        await proposed(system)
        scripted.script()
        await send(system, changed(PAIR_WITH_WISHES, revision=9, words=AISLE), "change-1")

    assert system.published("change-1") == ["booking.TripActionRefused"]
    assert scripted.requests() == [] and scripted.unanswered() == []
    assert system.broker.failed == []


async def test_a_change_planning_nothing_while_answers_are_awaited_leaves_the_combining_to_the_last(
    system,
):
    """A party's name changed before planning answers: the change is recorded, no item is asked
    again, and nothing is combined until the last answer arrives."""
    parties = [party.model_copy(update={"name": "Anna"}) for party in PAIR.parties[:1]]
    named = PAIR.model_copy(update={"parties": [*parties, *PAIR.parties[1:]]})
    scripted.script(answers(present(CHEAPEST)))
    async with running(system):
        await send(system, requested(PAIR), "request-1")
        await send(system, changed(named), "change-1")
        asked_by_then = scripted.requests()
        last = await answer_every(system)

    assert system.published("change-1") == ["booking.TripChanged"]
    assert asked_by_then == []
    assert len(system.of_turn(last)) == 1
    assert system.broker.failed == []


async def test_an_answer_to_no_awaited_request_is_answered_with_nothing_and_creates_no_plan(
    system, caplog
):
    async with running(system):
        await send(system, requested(PAIR), "request-1")
        with caplog.at_level("INFO", logger="Activator"):
            await publish_fact(
                system.broker,
                PLANNER,
                PlanProposed(alternatives=FOUND[1]),
                attributes={"causationid": "request-never-asked"},
                id="answer-1",
                subject="1",
                order_by=(1, 1),
            )
            await system.broker.settled()

    assert system.published("answer-1") == []
    assert "no request request-never-asked is awaited" in caplog.text
    assert system.journal.created_store.rows == {}
    assert system.broker.failed == [] and system.broker.unprocessable == []


async def test_an_answer_arriving_before_the_others_is_kept_as_a_plan_and_answered_with_nothing(
    system, caplog
):
    async with running(system):
        await send(system, requested(PAIR), "request-1")
        with caplog.at_level("INFO", logger="Activator"):
            first = await system.planner.answer(key=render_key((1, 1)))

    assert system.published(first.id) == []
    assert "answers of other items are awaited" in caplog.text
    assert len(system.journal.created_store.rows) == 1
    assert scripted.requests() == [] and scripted.unanswered() == []
    assert system.broker.failed == []


async def test_a_rejection_is_answered_before_the_proposal_of_its_combination(system):
    scripted.script(answers(present(CHEAPEST)))
    async with running(system):
        last = await planned(system)
        (proposal,) = system.of_turn(last)
        scripted.script(answers(present(FASTEST)))
        await send(system, rejecting(proposal.proposal), "rejection-1")

    assert system.published("rejection-1") == ["booking.ProposalRejected", "booking.ProposalReady"]


async def test_a_rejection_refused_by_the_trip_combines_nothing(system):
    scripted.script(answers(present(CHEAPEST)))
    async with running(system):
        await planned(system)
        scripted.script()
        await send(system, rejecting(proposal=9), "rejection-1")

    assert system.published("rejection-1") == ["booking.TripActionRefused"]
    assert scripted.requests() == [] and scripted.unanswered() == []
    assert system.broker.failed == []


def rejecting(proposal: int) -> ProposalRejectionRequested:
    """The customer's rejection of the proposal numbered."""
    return ProposalRejectionRequested(
        trip_id=1, customer_id=1, proposal=proposal, reason="too slow"
    )


# --- every cell of the table of how a proposing turn ends, and its variants


@dataclass(frozen=True)
class Cell:
    """A row of the table: the requirements and the plans leading to it, the accepted call of
    the model, the call refused by the Trip's own state, and the cause filled by code."""

    requirements: object
    found: dict
    accepted: dict
    other: dict  # the other call of a pair: refused after the accepted one
    event: str
    cause: str | None
    rejected: bool = False


FIRM = PAIR.model_copy(update={"budgets": [budget(at_most=limit(500))]})
CELLS = {
    "valid": Cell(PAIR, FOUND, present(CHEAPEST), ask(), "ProposalReady", None),
    "nothing found": Cell(
        PAIR,
        {1: FOUND[1], 2: []},
        ask(),
        present(CHEAPEST),
        "ClarificationRequested",
        "nothing found",
    ),
    "dates do not meet": Cell(
        PAIR,
        {1: FOUND[1], 2: [stayed(d(11), d(14), [400])]},
        ask(),
        present(CHEAPEST),
        "ClarificationRequested",
        "dates do not meet",
    ),
    "firm budget not met": Cell(
        FIRM, FOUND, ask(), present(CHEAPEST), "ClarificationRequested", "firm budget not met"
    ),
    "after a rejection": Cell(
        PAIR, FOUND, present(FASTEST), ask(), "ProposalReady", None, rejected=True
    ),
}
VARIANTS = {
    "accepted": lambda cell: [answers(cell.accepted)],
    "no call": lambda cell: [says("Here are some thoughts.")],
    "three refused calls": lambda cell: [answers(present(["1-09a", "2-09a"]), times=3)],
    "two calls, the accepted first": lambda cell: [answers(cell.accepted, cell.other)],
    "two calls, the accepted second": lambda cell: [answers(cell.other, cell.accepted)],
    "a tool not offered": lambda cell: [
        answers(call("book_flight", code="1-01a")),
        answers(cell.accepted),
    ],
    "a malformed call": lambda cell: [
        answers(call("present", options="1-01a 2-01a")),
        answers(cell.accepted),
    ],
}


async def ended(system: System, cell: Cell, rules: Sequence[dict]) -> str:
    """The proposing turn of a cell run on the rules given: the id of its activating event."""
    if cell.rejected:
        scripted.script(answers(present(CHEAPEST)))
    else:
        scripted.script(*rules)
    last = await planned(system, cell.requirements, cell.found)
    if not cell.rejected:
        return last
    (proposal,) = system.of_turn(last)
    scripted.script(*rules)
    rejection = ProposalRejectionRequested(
        trip_id=1, customer_id=1, proposal=proposal.proposal, reason="too slow"
    )
    await send(system, rejection, "rejection-1")
    return "rejection-1"


@pytest.mark.parametrize("variant", VARIANTS)
@pytest.mark.parametrize("row", CELLS)
async def test_every_cell_ends_in_exactly_one_event_of_the_turn_with_codes_cause(
    system, row, variant
):
    cell = CELLS[row]
    async with running(system):
        cause = await ended(system, cell, VARIANTS[variant](cell))

    (event,) = system.of_turn(cause)
    by_model = variant not in ("no call", "three refused calls")
    if row == "after a rejection" and variant == "two calls, the accepted second":
        expected = "ClarificationRequested"  # the question is permitted after a rejection
    else:
        expected = cell.event
    assert type(event).__name__ == expected
    if isinstance(event, ClarificationRequested):
        assert event.cause == (cell.cause or "nothing further found")
    elif not by_model:
        assert "were not weighed" in event.itineraries[0].rationale
    assert system.broker.failed == []
    assert scripted.unanswered() == []


# --- a model call that raises


async def test_a_model_answering_with_an_error_and_no_fallback_still_ends_in_codes_proposal(
    system,
):
    scripted.script()  # no rule: every request is refused, as by a provider down
    async with running(system):
        last = await planned(system)

    (proposal,) = system.of_turn(last)
    assert "were not weighed" in proposal.itineraries[0].rationale
    # The OpenAI client's two retries, then LiteLLM's two: five requests for one call.
    assert len(scripted.unanswered()) == 5
    assert system.broker.failed == []


async def test_a_model_answering_with_an_error_is_answered_by_the_fallback_model(
    system, monkeypatch
):
    monkeypatch.setenv("BOOKING_FALLBACK_MODEL", f"openai/{scripted.FALLBACK}")
    scripted.script(answers(present(CHEAPEST), model=scripted.FALLBACK))
    async with running(system):
        last = await planned(system)

    (proposal,) = system.of_turn(last)
    assert proposal.itineraries[0].label == "option 1"  # the fallback model's own choice
    assert [record["model"] for record in scripted.requests()] == [scripted.FALLBACK]


async def test_a_scoping_model_answering_with_an_error_records_the_whole_text_as_one_wish(
    system,
):
    scripted.script()
    async with running(system):
        await send(system, requested(PAIR_WITH_WISHES, preferences=WORDS), "request-1")

    plans = requested_plans(system, "request-1")
    assert [asked(p).wishes for p in plans] == [[judged_across(WORDS)]] * 2
    assert system.broker.failed == []


# --- the worker thread, the codes as written, and the model calls of a turn


async def test_combine_runs_off_the_event_loop_in_a_worker_thread(system, monkeypatch):
    threads = []
    combining = Trip.combine

    def recorded(self, *args, **kwargs):
        threads.append(threading.current_thread())
        return combining(self, *args, **kwargs)

    monkeypatch.setattr(Trip, "combine", recorded)
    scripted.script(answers(present(CHEAPEST)))
    async with running(system):
        await planned(system)

    (thread,) = threads
    assert thread is not threading.main_thread()


async def test_a_present_writing_the_codes_otherwise_names_the_same_combination(system):
    scripted.script(answers(present([" 2-01a", "1-01b "])))
    async with running(system):
        last = await planned(system)

    (proposal,) = system.of_turn(last)
    assert proposal.itineraries[0].total.amount == 740
    assert proposal.itineraries[0].label == "option 1"  # the model's own option, not code's


async def test_the_limit_of_model_calls_is_shared_by_the_two_turns_of_an_activation(system):
    """With a limit of five, a merge turn and a proposing turn at their most fail at the sixth
    request, with nothing committed and nothing published, code's own events included."""
    activator = booking(system)
    async with running(system, activator):
        await proposed(system, TRIO, TRIO_FOUND, TRIO_SCOPE, TRIO_WORDS, TRIO_FARES)
        before = await system.journal.state_store.load(1)
        activator._adapter.max_llm_calls = 5
        scripted.script(REFUSED_MERGE, answers(TRIO_REFUSED, times=None, tools=PROPOSE_TOOLS))
        await send(system, changed(SWAPPED), "change-1")

    assert turns() == ["merge"] * 3 + ["propose"] * 2
    ((_, error),) = system.broker.failed
    assert isinstance(error, LlmCallsLimitExceededError)
    assert system.published("change-1") == []
    assert await system.journal.state_store.load(1) == before


# --- the merge turn


AISLE = "an aisle seat for Party 1"
ADD_AISLE = merge_wishes(added=[wish(AISLE, {1: True, 2: False}, by=[ANNA])])
NOT_IN_FORCE = "no wish w9 is in force: name a wish by its id in the list"
REFUSED_MERGE = answers(merge_wishes(withdrawn=["w9"]), times=None, tools=MERGE_TOOLS)

# Anna and David each on a ticket of their own, on the same days, and a stay shared by both.
TRIO = trip_of(
    flights(1, [P(ANNA)], J(10), J(14)),
    flights(2, [P(DAVID)], J(10), J(14)),
    stay(3, [P(ANNA), P(DAVID)], 10, 14),
)
TRIO_FOUND = {1: FOUND[1], 2: FOUND[1], 3: FOUND[2]}
TRIO_WORDS = "an aisle seat for Party 1; a quiet hotel"
TRIO_SCOPE = scope_wishes(
    wish(AISLE, {1: True, 2: False, 3: False}, by=[ANNA]),
    wish("a quiet hotel", {1: False, 2: False, 3: True}),
)
TRIO_FARES = ["1-01a", "2-01a", "3-01a"]
TRIO_REFUSED = present(["1-09a", "2-09a", "3-09a"])  # refused by the Trip: no such fare
# Anna and David swap their tickets: both items are changed, and each brief stays the same.
SWAPPED = TRIO.model_copy(
    update={
        "items": [
            flights(1, [P(DAVID)], J(10), J(14)),
            flights(2, [P(ANNA)], J(10), J(14)),
            TRIO.items[2],
        ]
    }
)


async def proposed(
    system: System,
    requirements=PAIR_WITH_WISHES,
    found=FOUND,
    scoped=QUIET,
    words=WORDS,
    fares=CHEAPEST,
) -> None:
    """The trip requested with the parties' words, read as the scope given, planned, and
    proposed with the fares given."""
    scripted.script(
        answers(scoped, tools=SCOPE_TOOLS), answers(present(fares), tools=PROPOSE_TOOLS)
    )
    await send(system, requested(requirements, preferences=words), "request-1")
    last = await answer_every(system, found)
    assert len(system.of_turn(last)) == 1
    assert scripted.unanswered() == []


def fact_of(system: System, cause: str) -> TripChanged:
    """The fact of a change, published in answer to it."""
    (found,) = [
        TripChanged.model_validate(e.data)
        for e in system.broker.published
        if e.type == "booking.TripChanged" and getattr(e, "causationid", None) == cause
    ]
    return found


def in_force(fact: TripChanged) -> list[tuple]:
    """Each wish of a fact: its id, its words, its parties, and its items, or "trip"."""
    return [
        (
            w.id,
            w.words,
            w.asked_by,
            "trip" if w.applies_to.kind == "trip" else w.applies_to.items,
            w.strength,
        )
        for w in fact.wishes
    ]


def said_in(record: dict) -> str:
    """Every message of a request, as one text."""
    return "\n".join(str(message.get("content")) for message in record["messages"])


async def test_a_change_stating_new_words_makes_one_merge_request_when_its_first_call_is_accepted(
    system,
):
    async with running(system):
        await proposed(system)
        scripted.script(answers(ADD_AISLE, tools=MERGE_TOOLS))
        await send(system, changed(PAIR_WITH_WISHES, words=AISLE), "change-1")

    assert turns() == ["merge"]
    assert system.published("change-1") == ["booking.TripChanged", "planning.PlanRequested"]
    assert in_force(fact_of(system, "change-1")) == [
        ("w1", "a quiet hotel", [ANNA, DAVID], [2], "important"),
        ("w2", AISLE, [ANNA], [1], "important"),
    ]
    (again,) = requested_plans(system, "change-1")  # the wish added plans its item alone again
    assert again.partitionkey == render_key((1, 1))
    assert asked(again).wishes == [judged_on_item(AISLE)]
    assert scripted.unanswered() == [] and system.broker.failed == []


async def test_the_merge_request_holds_the_built_text_no_events_json_and_every_wish_in_force_by_id(
    system,
):
    async with running(system):
        await proposed(system)
        scripted.script(answers(ADD_AISLE, tools=MERGE_TOOLS))
        await send(system, changed(PAIR_WITH_WISHES, words=AISLE), "change-1")

    (record,) = scripted.requests()
    assert record["tools"] == ["merge_wishes"]
    assert [message["role"] for message in record["messages"]] == ["system", "user"]
    built = built_text(record)
    assert built.startswith(text("merge").splitlines()[0])
    assert (
        f"{heading_of('merge', 'wishes')}\n"
        "  w1 (important; asked by parties 1 and 2, Party 1 and Party 2; scope items: item 2): "
        "a quiet hotel\n"
    ) in built
    assert built.endswith(f"{heading_of('merge', 'text')}\n{AISLE}\n")
    said = said_in(record)
    assert '"requirements_revision"' not in said and '"withdrawn_wishes"' not in said


async def test_a_first_request_never_renders_the_merge_prompt_and_a_change_never_the_scoping_one(
    system,
):
    async with running(system):
        scripted.script(
            answers(QUIET, tools=SCOPE_TOOLS), answers(present(CHEAPEST), tools=PROPOSE_TOOLS)
        )
        await send(system, requested(PAIR_WITH_WISHES, preferences=WORDS), "request-1")
        first = scripted.requests()
        scripted.script(answers(ADD_AISLE, tools=MERGE_TOOLS))
        await send(system, changed(PAIR_WITH_WISHES, words=AISLE), "change-1")
        later = scripted.requests()

    assert [record["tools"] for record in first] == [SCOPE_TOOLS]
    assert built_text(first[0]).startswith(text("scope").splitlines()[0])
    assert text("merge").splitlines()[0] not in said_in(first[0])
    assert [record["tools"] for record in later] == [MERGE_TOOLS]
    assert built_text(later[0]).startswith(text("merge").splitlines()[0])
    assert text("scope").splitlines()[0] not in said_in(later[0])


async def test_a_refused_merge_returns_its_reason_to_the_model_and_the_corrected_call_is_accepted(
    system,
):
    async with running(system):
        await proposed(system)
        scripted.script(
            answers(merge_wishes(withdrawn=["w9"]), tools=MERGE_TOOLS),
            answers(ADD_AISLE, tools=MERGE_TOOLS, last_contains=[NOT_IN_FORCE]),
        )
        await send(system, changed(PAIR_WITH_WISHES, words=AISLE), "change-1")

    assert turns() == ["merge", "merge"]
    first, second = scripted.requests()
    assert scripted.tool_answers(second) == [{"error": NOT_IN_FORCE}]
    assert built_text(first) == built_text(second)  # the built text, unchanged
    assert [w[0] for w in in_force(fact_of(system, "change-1"))] == ["w1", "w2"]


async def test_a_third_refused_merge_ends_the_turn_in_codes_fallback(system):
    """The new words become one wish of every party, judged across the trip, and every item is
    planned again with it."""
    async with running(system):
        await proposed(system)
        scripted.script(REFUSED_MERGE)
        await send(system, changed(PAIR_WITH_WISHES, words=f"  {AISLE} "), "change-1")

    assert turns() == ["merge"] * 3
    assert scripted.tool_answers(scripted.requests()[2]) == [{"error": NOT_IN_FORCE}] * 2
    assert in_force(fact_of(system, "change-1")) == [
        ("w1", "a quiet hotel", [ANNA, DAVID], [2], "important"),
        ("w2", AISLE, [ANNA, DAVID], "trip", "important"),
    ]
    assert [p.partitionkey for p in requested_plans(system, "change-1")] == lanes(1, 2)
    assert system.broker.failed == []


async def test_new_words_a_merge_turn_and_a_proposing_turn_at_their_most_stay_within_six(system):
    """New words stating no wish: two refused merges, then a third call naming nothing, so no
    item is planned again; then three refused presents, and code's proposal. Six requests, the
    limit given where the agent is attached, one event of the turn, and no failed activation."""
    async with running(system):
        await proposed(system)
        scripted.script(
            answers(merge_wishes(withdrawn=["w9"]), times=2, tools=MERGE_TOOLS),
            answers(merge_wishes(), tools=MERGE_TOOLS),
            answers(REFUSED, times=None, tools=PROPOSE_TOOLS),
        )
        await send(system, changed(PAIR_WITH_WISHES, words="That all sounds fine."), "change-1")

    assert turns() == ["merge"] * 3 + ["propose"] * 3
    assert system.published("change-1") == ["booking.TripChanged", "booking.ProposalReady"]
    assert [w[0] for w in in_force(fact_of(system, "change-1"))] == ["w1"]
    (proposal,) = system.of_turn("change-1")
    assert "were not weighed" in proposal.itineraries[0].rationale
    assert system.broker.failed == []


async def test_both_turns_at_their_most_end_by_codes_rule_within_the_limit_of_six(system):
    """One activation with both turns, each at its most: three refused merges, then three
    refused presents. The parties swap their tickets, so the merge is due though no words are
    new, and code's fallback leaves every brief as it was. Six requests, the limit given where
    the agent is attached, and still one event of the turn and no failed activation. A request
    added to either turn fails this test."""
    async with running(system):
        await proposed(system, TRIO, TRIO_FOUND, TRIO_SCOPE, TRIO_WORDS, TRIO_FARES)
        scripted.script(REFUSED_MERGE, answers(TRIO_REFUSED, times=None, tools=PROPOSE_TOOLS))
        await send(system, changed(SWAPPED), "change-1")

    assert MERGING_CALLS + PROPOSING_CALLS == 6
    assert turns() == ["merge"] * 3 + ["propose"] * 3
    assert system.published("change-1") == ["booking.TripChanged", "booking.ProposalReady"]
    (proposal,) = system.of_turn("change-1")
    assert "were not weighed" in proposal.itineraries[0].rationale
    assert system.broker.failed == []


def merge_warnings(caplog) -> list[str]:
    return [
        r.getMessage()
        for r in caplog.records
        if r.name == "BookingAgent" and r.levelno == logging.WARNING and "merge" in r.getMessage()
    ]


async def test_a_merge_ending_unanswered_on_items_changed_warns_of_the_items_left_unplaced(
    system, caplog
):
    """The parties swap their tickets and the model never answers: each wish stays where it
    was, so the log names the items whose wishes were not placed again."""
    async with running(system):
        await proposed(system, TRIO, TRIO_FOUND, TRIO_SCOPE, TRIO_WORDS, TRIO_FARES)
        scripted.script(REFUSED_MERGE, answers(TRIO_REFUSED, times=None, tools=PROPOSE_TOOLS))
        with caplog.at_level(logging.WARNING, logger="BookingAgent"):
            await send(system, changed(SWAPPED), "change-1")

    assert turns()[:3] == ["merge"] * 3
    assert merge_warnings(caplog) == [
        "the merge turn ended with no accepted call: the wishes in force are left unplaced on "
        "items 1 and 2, new or changed"
    ]


async def test_a_merge_ending_unanswered_with_no_item_new_or_changed_warns_of_nothing(
    system, caplog
):
    async with running(system):
        await proposed(system)
        scripted.script(REFUSED_MERGE)
        with caplog.at_level(logging.WARNING, logger="BookingAgent"):
            await send(system, changed(PAIR_WITH_WISHES, words=AISLE), "change-1")

    assert turns() == ["merge"] * 3
    assert merge_warnings(caplog) == []


async def test_a_party_leaving_with_no_new_words_asks_no_model_before_its_plan_requests(system):
    """Code removes Anna from the structure; no merge is due."""
    async with running(system):
        await proposed(system, TRIO, TRIO_FOUND, TRIO_SCOPE, TRIO_WORDS, TRIO_FARES)
        scripted.script()
        without_anna = trip_of(flights(2, [P(DAVID)], J(10), J(14)), stay(3, [P(DAVID)], 10, 14))
        await send(system, changed(without_anna), "change-1")

    assert scripted.requests() == [] and scripted.unanswered() == []
    assert system.published("change-1") == ["booking.TripChanged", "planning.PlanRequested"]
    assert in_force(fact_of(system, "change-1")) == [
        ("w2", "a quiet hotel", [DAVID], [3], "important")
    ]
    assert [p.partitionkey for p in requested_plans(system, "change-1")] == lanes(3)


async def test_a_raised_limit_on_one_item_of_a_trip_with_wishes_asks_no_model_and_plans_it_alone(
    system,
):
    """Act 2's change on the Trip: wishes on items in force, and the limit on the stay raised."""
    on_the_stay = PAIR.model_copy(update={"budgets": [budget([2], at_most=limit(900, False))]})
    async with running(system):
        await proposed(system, on_the_stay)
        scripted.script()
        raised = on_the_stay.model_copy(
            update={"budgets": [budget([2], at_most=limit(1000, False))]}
        )
        await send(system, changed(raised), "change-1")

    assert scripted.requests() == [] and scripted.unanswered() == []
    assert system.published("change-1") == ["booking.TripChanged", "planning.PlanRequested"]
    (again,) = requested_plans(system, "change-1")
    assert again.partitionkey == render_key((1, 2))
    assert asked(again).price.at_most.amount.amount == 1000
    assert [w[0] for w in in_force(fact_of(system, "change-1"))] == ["w1"]


async def test_an_item_added_is_shown_to_the_merge_and_each_wish_on_items_says_where_it_applies(
    system,
):
    """No words are new: the merge is due for the item added, and the model restates the wish
    on items in force, under its id, with an answer for every item."""
    added = PAIR_WITH_WISHES.model_copy(
        update={"items": [*PAIR_WITH_WISHES.items, flights(3, [P(ANNA)], J(20))]}
    )
    placed = merge_wishes(changed=[restated("w1", {1: False, 2: True, 3: False})])
    async with running(system):
        await proposed(system)
        scripted.script(answers(placed, tools=MERGE_TOOLS, contains=["item 3"]))
        await send(system, changed(added), "change-1")

    assert turns() == ["merge"]
    assert built_text(scripted.requests()[0]).endswith(
        f"{heading_of('merge', 'text')}\nnone\n"
    )
    assert in_force(fact_of(system, "change-1")) == [
        ("w1", "a quiet hotel", [ANNA, DAVID], [2], "important")
    ]
    assert [p.partitionkey for p in requested_plans(system, "change-1")] == lanes(3)
    assert scripted.unanswered() == []


# --- the premise of a supplier's values

# The classes of a supplier's values, by their names in a JSON schema.
SUPPLIED = {"Stay", "StayFare"}


def classes_in(schema: dict) -> set[str]:
    """The names of the classes held by a JSON schema at any depth: its own and its
    definitions'."""
    defined = schema.get("$defs", {})
    names = {schema.get("title"), *(d.get("title") for d in defined.values())}
    return {*(key.rsplit("__", 1)[-1] for key in defined), *names} - {None}


def test_no_answer_of_the_model_reaches_a_supplier_value_through_its_schema(monkeypatch):
    """The premise of the class "supplier value" of the Front Desk's records: no model writes a
    `Stay` or a `StayFare`. The model answers through the Trip's operations alone, and the
    schema of no operation's parameters holds either class: an option names its fares by their
    codes, and code copies the fares."""
    monkeypatch.setenv("LLM_MODEL", "openai/booking-agent")
    agent = build_agent()
    operations = [
        name
        for turn in (agent.scope, agent.merge, agent.propose)
        for toolset in turn.tools
        for name in toolset._names
    ]
    assert operations == ["scope_wishes", "merge_wishes", "present", "request_clarification"]
    assert SUPPLIED <= classes_in(TypeAdapter(Alternative).json_schema())  # the search finds them
    for name in operations:
        hints = typing.get_type_hints(getattr(Trip, name))
        for parameter, annotation in hints.items():
            if parameter != "return":
                schema = TypeAdapter(annotation).json_schema()
                assert not SUPPLIED & classes_in(schema), f"{name}({parameter})"
