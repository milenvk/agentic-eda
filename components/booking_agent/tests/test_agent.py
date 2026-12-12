"""The Booking agent through the activator and the ADK adapter, on the scripted model.

The agent runs as it is attached in `app.py`: the in-memory broker and stores stand in for
Kafka and PostgreSQL, and the scripted model, reached through LiteLLM's `openai/` route,
stands in for the provider. Each test loads the model's answers, publishes the customer's
requests and planning's answers, and reads the events published and every request made by
the agent. Today is 1 February 2027 on the Trip's clock; the trips travel in March 2027.
"""

import threading
from collections.abc import Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta

import pytest
import scripted
from agentic_eda import connect, eda
from agentic_eda.activator import Activator
from agentic_eda.activator.adapters.adk import AdkAdapter
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.memory_journal import InMemoryJournal
from agentic_eda.memory_state_view import InMemoryStateView
from agentic_eda.publishing import publish_fact
from booking_agent import trip as trip_module
from booking_agent.agent import PROPOSING_CALLS, SCOPING_CALLS, build_agent
from booking_agent.trip import Plan, Trip
from conftest import ANNA, DAVID, J, P, budget, d, flights, flown, limit, stay, stayed
from conftest import trip as trip_of
from google.adk.agents.invocation_context import LlmCallsLimitExceededError
from scripted import answers, ask, call, present, says, scope, wish
from travel_agency.events.booking import (
    ClarificationRequested,
    ItineraryApproved,
    OptionSelectionRequested,
    ProposalReady,
    ProposalRejected,
    ProposalRejectionRequested,
    TripActionRefused,
    TripChanged,
    TripChangeRequested,
    TripCreated,
    TripRequested,
    TripRequestRejected,
)
from travel_agency.events.planning import PlanProposed, PlanRequested
from trips import NOW, STATED, answered, nothing_found, quoted, requested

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

    @asynccontextmanager
    async def event_broker(client_name, start="now"):
        yield broker

    @asynccontextmanager
    async def opened_journal(client_name, created_table=None):
        yield journal

    monkeypatch.setattr(connect, "event_broker", event_broker)
    monkeypatch.setattr(connect, "journal", opened_journal)
    monkeypatch.setattr(trip_module, "now", lambda: NOW)
    scripted.script()
    return System(broker, journal)


def booking(system: System) -> Activator:
    """The Booking agent attached as `app.py` attaches it, on the in-memory ports."""
    agent = build_agent(plans=InMemoryStateView(system.journal.created_store))
    return Activator(
        agent,
        consumes=eda.consumes(
            TripRequested,
            TripChangeRequested,
            OptionSelectionRequested,
            ProposalRejectionRequested,
            PlanProposed,
        ),
        produces=eda.produces(
            TripCreated,
            TripRequestRejected,
            TripChanged,
            TripActionRefused,
            PlanRequested,
            ProposalReady,
            ClarificationRequested,
            ProposalRejected,
            ItineraryApproved,
            eda.Nothing,
        ),
        state=eda.state(Trip, key="trip_id", created_by=[TripRequested]),
        created=eda.created(Plan, table="plans"),
        source=SOURCE,
        adapter=AdkAdapter(max_llm_calls=SCOPING_CALLS + PROPOSING_CALLS),
    )


async def send(system: System, fact, id: str) -> None:
    await publish_fact(
        system.broker, "Script", fact, attributes={"time": STATED.isoformat()}, id=id
    )
    await system.broker.settled()


def requested_plans(system: System, cause: str) -> list[PlanRequested]:
    return [
        PlanRequested.model_validate(e.data)
        for e in system.broker.published
        if e.type == "planning.PlanRequested" and getattr(e, "causationid", None) == cause
    ]


async def planned(system: System, requirements=PAIR, found=FOUND) -> str:
    """The trip requested and every item answered: the id of the last answer, whose activation
    combines. An item found with nothing is answered with planning's reason."""
    await send(system, requested(requirements), "request-1")
    last = ""
    for n, plan_request in enumerate(requested_plans(system, "request-1")):
        alternatives = found[plan_request.item]
        answer = (
            answered(plan_request, *alternatives)
            if alternatives
            else nothing_found(plan_request, "no hotel has rooms on those dates")
        )
        last = f"answer-{n}"
        await send(system, answer, last)
    return last


def turns() -> list[str]:
    return list(scripted.by_turn(scripted.requests()))


# --- the proposing turn, and its count of model requests


async def test_a_turn_presenting_only_codes_own_combinations_costs_one_request(system):
    scripted.script(answers(present(CHEAPEST, FASTEST)))
    async with booking(system).running():
        last = await planned(system)

    (proposal,) = system.of_turn(last)
    assert [len(option.picks) for option in proposal.itineraries] == [2, 2]
    assert turns() == ["propose"]
    assert system.broker.failed == []


async def test_an_option_code_did_not_compute_is_presented_at_the_first_request(system):
    scripted.script(answers(present(UNSEEN)))
    async with booking(system).running():
        last = await planned(system)

    (proposal,) = system.of_turn(last)
    assert str(proposal.itineraries[0].total.amount) == "740.00"
    assert turns() == ["propose"]


async def test_a_proposing_request_holds_the_built_text_and_no_events_json(system):
    scripted.script(answers(present(CHEAPEST)))
    async with booking(system).running():
        last = await planned(system)

    (record,) = scripted.requests()
    said = "\n".join(str(message.get("content")) for message in record["messages"])
    assert "The alternatives, item by item:" in said and "1-02a" in said
    assert '"request_id"' not in said and '"alternatives"' not in said
    assert len(system.of_turn(last)) == 1


async def test_the_propose_agent_offers_present_and_request_clarification_alone(system):
    scripted.script(answers(present(CHEAPEST)))
    async with booking(system).running():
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
    async with booking(system).running():
        last = await planned(system)

    _, second = scripted.requests()
    assert NO_FARE in second["last_message"]
    assert len(system.of_turn(last)) == 1


async def test_a_trip_whose_every_item_has_one_alternative_of_one_fare_costs_no_request(system):
    found = {1: [flown([d(10), d(14)], [300])], 2: [stayed(d(10), d(14), [400])]}
    async with booking(system).running():
        last = await planned(system, found=found)

    assert [type(e).__name__ for e in system.of_turn(last)] == ["ProposalReady"]
    assert scripted.requests() == []


# --- how a proposing turn ends, kept by the agent


async def test_a_third_refused_present_hands_the_turn_to_codes_rule_at_three_requests(system):
    """Each refusal is the Trip's own reason, answered to the model, which tries again in the
    same turn; the third ends the turn, and code answers by its rule."""
    scripted.script(answers(present(["1-09a", "2-01a"]), times=None))
    async with booking(system).running():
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
    async with booking(system).running():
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
    async with booking(system).running():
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
    async with booking(system).running():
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
    async with booking(system).running():
        last = await planned(system, found={1: FOUND[1], 2: [lapsing]})

    first, second = scripted.requests()
    assert first["messages"][1] == second["messages"][1]  # the built text, unchanged
    (proposal,) = system.of_turn(last)
    assert proposal.itineraries[0].total.amount == 740


# --- both turns in one activation


PAIR_WITH_WISHES = PAIR.model_copy(
    update={"preferences": "a quiet hotel", "budgets": [budget(at_most=limit(2000))]}
)
QUIET = scope(wish("a quiet hotel", {1: False, 2: True}))


async def test_the_proposing_request_after_a_scoping_turn_holds_nothing_of_the_scoping_turn(
    system,
):
    found = {1: FOUND[1], 2: FOUND[2]}
    scripted.script(answers(QUIET), answers(present(CHEAPEST)))
    async with booking(system).running():
        await send(system, requested(PAIR_WITH_WISHES), "request-1")
        plans = requested_plans(system, "request-1")
        await send(system, answered(plans[0], *found[1]), "answer-0")
        await send(system, answered(plans[1], *found[2]), "answer-1")

    _, proposing = scripted.requests()
    assert [message["role"] for message in proposing["messages"]] == ["system", "user"]
    said = proposing["messages"][1]["content"]
    assert "The alternatives, item by item:" in said
    assert "Break the text into separate wishes" not in said
    assert len(system.of_turn("answer-1")) == 1


async def test_a_scoping_request_holds_no_budget(system):
    scripted.script(answers(QUIET))
    async with booking(system).running():
        await send(system, requested(PAIR_WITH_WISHES), "request-1")

    (scoping,) = scripted.requests()
    said = "\n".join(str(message.get("content")) for message in scoping["messages"])
    assert "a quiet hotel" in said
    assert "2,000" not in said and "budget" not in said.lower()
    assert scoping["tools"] == ["scope"]


SCOPING = "Break the text into separate wishes"
PROPOSING = "The alternatives, item by item:"
REFUSED = present(["1-09a", "2-01a"])  # refused by the Trip: no such fare


async def test_both_turns_at_their_most_end_by_codes_rule_within_the_limit_of_six(system):
    """One activation with both turns, each at its most: three refused scoping calls, then three
    refused presents. Six requests, the limit given where the agent is attached, and still one
    event of the turn and no failed activation. A request added to either turn fails this test."""
    refused_scope = answers(call("scope", wishes="all of it"), times=None, contains=[SCOPING])
    scripted.script(refused_scope, answers(present(CHEAPEST), contains=[PROPOSING]))
    async with booking(system).running():
        await send(system, requested(PAIR_WITH_WISHES), "request-1")
        plans = requested_plans(system, "request-1")
        await send(system, answered(plans[0], *FOUND[1]), "answer-0")
        await send(system, answered(plans[1], *FOUND[2]), "answer-1")
        scripted.script(refused_scope, answers(REFUSED, times=None, contains=[PROPOSING]))
        # A change of the parties is scoped again; read the same way, it plans nothing.
        parties = [
            party.model_copy(update={"name": "Anna"}) if party.party == ANNA else party
            for party in PAIR_WITH_WISHES.parties
        ]
        named = PAIR_WITH_WISHES.model_copy(update={"parties": parties})
        await send(system, changed(named), "change-1")

    assert SCOPING_CALLS + PROPOSING_CALLS == 6
    assert turns() == ["scope"] * 3 + ["propose"] * 3
    assert system.published("change-1") == ["booking.TripChanged", "booking.ProposalReady"]
    (proposal,) = system.of_turn("change-1")
    assert "were not weighed" in proposal.itineraries[0].rationale
    assert plans[1].preferences.endswith("  1. a quiet hotel")  # the whole text, trip-wide
    assert system.broker.failed == []


async def test_a_change_altering_no_wish_party_or_item_costs_no_scoping_request(system):
    scripted.script(answers(QUIET), answers(present(CHEAPEST)))
    async with booking(system).running():
        await send(system, requested(PAIR_WITH_WISHES), "request-1")
        plans = requested_plans(system, "request-1")
        await send(system, answered(plans[0], *FOUND[1]), "answer-0")
        await send(system, answered(plans[1], *FOUND[2]), "answer-1")
        scripted.script(answers(present(CHEAPEST)))
        lowered = PAIR_WITH_WISHES.model_copy(update={"budgets": [budget(at_most=limit(1900))]})
        await send(system, changed(lowered), "change-1")

    assert turns() == ["propose"]
    assert system.published("change-1") == ["booking.TripChanged", "booking.ProposalReady"]


# --- a later turn of a trip: its request holds its own lines, never an earlier turn's


EARLIER = "The option the parties approved earlier, item by item:"


def built_text(record: dict) -> str:
    """The text built for the turn, in place of the activating event."""
    return record["messages"][1]["content"]


async def test_a_rejection_turns_first_request_holds_the_rejections_reason(system):
    scripted.script(answers(present(CHEAPEST, FASTEST)))
    async with booking(system).running():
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
    async with booking(system).running():
        await send(system, requested(PAIR_WITH_WISHES), "request-1")
        plans = requested_plans(system, "request-1")
        await send(system, answered(plans[0], *FOUND[1]), "answer-0")
        await send(system, answered(plans[1], *FOUND[2]), "answer-1")
        _, first = scripted.requests()
        (proposal,) = system.of_turn("answer-1")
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

    assert EARLIER not in built_text(first)
    assert f"{EARLIER}\n  item 1: 1-01a, " in built_text(reopened)
    assert "the hotel is too loud" not in built_text(reopened)
    assert f"{EARLIER}\n  item 1: 1-01a, " in built_text(rejected)
    assert "the hotel is too loud" in built_text(rejected)
    assert len({built_text(first), built_text(reopened), built_text(rejected)}) == 3
    assert [len(system.of_turn(cause)) for cause in ("change-1", "rejection-1")] == [1, 1]


async def test_a_change_of_one_items_budget_plans_that_item_alone(system):
    scripted.script(answers(present(CHEAPEST)))
    async with booking(system).running():
        await planned(system)
        on_the_stay = PAIR.model_copy(update={"budgets": [budget([2], at_most=limit(900))]})
        await send(system, changed(on_the_stay), "change-1")

    (again,) = requested_plans(system, "change-1")
    assert again.item == 2 and again.price.at_most.amount.amount == 900
    assert system.published("change-1") == ["booking.TripChanged", "planning.PlanRequested"]


def changed(requirements, revision: int = 1) -> TripChangeRequested:
    return TripChangeRequested(
        trip_id=1,
        customer_id=1,
        requirements=requirements,
        requirements_revision=revision,
        reason="a change",
    )


async def test_each_plan_request_is_caused_by_the_request_that_activated_booking(system):
    scripted.script(answers(present(CHEAPEST)))
    async with booking(system).running():
        await planned(system)
        on_the_stay = PAIR.model_copy(update={"budgets": [budget([2], at_most=limit(900))]})
        await send(system, changed(on_the_stay), "change-1")

    causes = [e.causationid for e in system.broker.published if e.type == "planning.PlanRequested"]
    assert causes == ["request-1", "request-1", "change-1"]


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
    async with booking(system).running():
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
    async with booking(system).running():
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
    async with booking(system).running():
        last = await planned(system)

    (proposal,) = system.of_turn(last)
    assert proposal.itineraries[0].label == "option 1"  # the fallback model's own choice
    assert [record["model"] for record in scripted.requests()] == [scripted.FALLBACK]


async def test_a_scoping_model_answering_with_an_error_records_the_whole_text_as_one_wish(
    system,
):
    scripted.script()
    async with booking(system).running():
        await send(system, requested(PAIR_WITH_WISHES), "request-1")

    plans = requested_plans(system, "request-1")
    assert [p.preferences.endswith("  1. a quiet hotel") for p in plans] == [True, True]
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
    async with booking(system).running():
        await planned(system)

    (thread,) = threads
    assert thread is not threading.main_thread()


async def test_a_present_writing_the_codes_otherwise_names_the_same_combination(system):
    scripted.script(answers(present([" 2-01a", "1-01b "])))
    async with booking(system).running():
        last = await planned(system)

    (proposal,) = system.of_turn(last)
    assert proposal.itineraries[0].total.amount == 740
    assert proposal.itineraries[0].label == "option 1"  # the model's own option, not code's


async def test_the_limit_of_model_calls_is_shared_by_the_two_turns_of_an_activation(system):
    """With a limit of five, both turns at their most fail at the fifth request, with nothing
    committed and nothing published, code's own events included."""
    refused_scope = answers(call("scope", wishes="all of it"), times=None, contains=[SCOPING])
    scripted.script(refused_scope, answers(present(CHEAPEST), contains=[PROPOSING]))
    activator = booking(system)
    async with activator.running():
        await send(system, requested(PAIR_WITH_WISHES), "request-1")
        plans = requested_plans(system, "request-1")
        await send(system, answered(plans[0], *FOUND[1]), "answer-0")
        await send(system, answered(plans[1], *FOUND[2]), "answer-1")
        before = await system.journal.state_store.load(1)
        activator._adapter.max_llm_calls = 5
        scripted.script(refused_scope, answers(REFUSED, times=None, contains=[PROPOSING]))
        parties = [
            party.model_copy(update={"name": "Anna"}) if party.party == ANNA else party
            for party in PAIR_WITH_WISHES.parties
        ]
        named = PAIR_WITH_WISHES.model_copy(update={"parties": parties})
        await send(system, changed(named), "change-1")

    assert turns() == ["scope"] * 3 + ["propose"] * 2
    ((_, error),) = system.broker.failed
    assert isinstance(error, LlmCallsLimitExceededError)
    assert system.published("change-1") == []
    assert await system.journal.state_store.load(1) == before
