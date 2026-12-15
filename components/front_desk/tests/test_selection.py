"""The pending selection, a state of the `Customer` changed by code alone (design 06, Confirming
a Selection): set by `propose_selection` and told in a record of the choice awaiting, sent by
`confirm_selection` with `booking.OptionSelectionRequested` and a record of the choice sent, and
ended, told in a record, where another choice replaces it or any customer-facing entry of a
later activation follows its record. Each test counts the selections published:

- the call orders one at a time: a selection proposed and confirmed in the next message; both
  tools in one turn; a selection held, then a turn proposing another and confirming, or
  confirming and proposing another of the same trip or of another trip; a fact told, a turn on
  another subject or a turn at the limit between the record and "yes"; a second "yes"; a "yes"
  delivered again; a "yes" whose time is not later than the record's, or stored before it; a
  call of `propose_selection` refused for each reason, then a confirmation;
- the table of transitions inside one turn, over every sequence of up to three calls from four
  starts, with no model of its own; the state across turns, over every sequence of up to five
  steps, the invariants read after every prefix;
- the classes of two choices in one message, of a choice replaced by the same option, of each
  kind of later entry, and of each kind of entry by whether it faces the customer; the one
  place of construction of the request; a fact committing during a confirming turn, in memory and on
  PostgreSQL; a refused commit; a selection stored by the build before the log's kinds;
- a restating turn stores the record of the choice awaiting, then the model's words, holding a
  `sent` item for each request staged beside it, in the order of the calls;
- beside them: a reference of another customer's proposal, or of no proposal, records nothing;
  "book it" with two live proposals and a question asked stages nothing; the two tools of one
  response run one after another; the record's `created_at` is taken again on a rerun;
- the restatement: a record written by code from a read of `TripsView`, each pick under its
  item's number and each limit passed in the words of the proposal's record, each free text
  quoted from the booking desk, an expired option told with its expiry, and a limit of an
  earlier proposal told as that proposal's record told it, whatever the budgets in force hold
  by then.
"""

import ast
import itertools
import typing
from collections import Counter
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Literal
from uuid import uuid4

import pytest
import scripted
from pydantic import model_validator
from agentic_eda import connect
from agentic_eda.activator import Activation
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.memory_state_view import InMemoryStateView
from agentic_eda.publishing import derived_id, publish_fact
from conftest import ANNA, DAVID, SOURCE, Clock, Desk, committed_meanwhile, iso
from facts import (
    TRIP_ID,
    clarification_requested,
    everything,
    flights_pick,
    items,
    itinerary_approved,
    kinds,
    moved,
    option,
    passed,
    proposal_ready,
    requirements,
    stay_pick,
    suggestion,
    suggestion_pack_ready,
    support_ticket_resolved,
    the_picks,
    trip_action_refused,
    trip_created,
    trip_request_rejected,
    varied_picks,
)
from front_desk import agent, messages, notifications, prepare, records, selection, turns
from front_desk import trips as shown_trips
from front_desk import app as served
from front_desk.customer import SEEDED, Customer, PendingSelection
from front_desk.messages import Message, joined
from scripted import call
from travel_agency.events.booking import (
    OptionSelectionRequested,
    ProposalReady,
    ProposalRejectionRequested,
    TripChangeRequested,
    TripRequested,
)
from travel_agency.events.customer import ChatCustomerReceived
from travel_agency.events.destination import InspirationRequested
from travel_agency.events.support import SupportRequested
from travel_agency.reference import proposal_reference, trip_reference
from trips_read import REFERENCE, budget, limit, proposal, trip_read

RECEIVED = "customer.ChatCustomerReceived"
SENT = "customer.ChatFrontDeskSent"
SELECTED = "booking.OptionSelectionRequested"

FIRST = f"{REFERENCE}-1"
OTHER = 5120  # a second trip of Anna's
OTHER_FIRST = f"{trip_reference(OTHER)}-1"
OPTION_1 = option(1, the_picks())
OPTION_2 = option(2, varied_picks(), label="Most flexible", rationale="Free cancellation.")
MODEL_WORDS = "Here is the option again: please confirm it."  # sent after code's restatement

# `confirm_selection`'s answer with no selection awaiting, kept as a sentence until the tools
# answer in fields.
NOTHING_HELD = (
    "No selection awaits the customer's confirmation, so nothing was passed on. Where the "
    "customer chooses an option, call propose_selection with the proposal's reference and the "
    "option's rank: the customer confirms it in the next message."
)

CLOSING = (
    "Answer yes in your next message to pass this choice on to the booking desk. This choice "
    "is not passed on before then."
)

# Option 1 of the trip's first proposal, as code restates it.
B = "From the booking desk: "  # code's label of a quoted part of the booking desk
RESTATED_1 = f"""\
Please confirm your choice: option 1 of proposal {FIRST}.

Option 1: 1,490.00 USD.
{B}Lowest price
{B}The lowest total, with both stays near the river.
  item 1: flights for 620.00 USD: JFK 10 March 08:00 UTC to LIS 10 March 15:00 UTC, nonstop \
(WW401); LIS 17 March 08:00 UTC to JFK 17 March 15:00 UTC, nonstop (WW402)
  item 2: Hotel Alfama, 4 stars, in LIS from 10 March 2027 to 14 March 2027, 1 double room, \
FLEXIBLE (free until the day before), 480.00 USD
  item 3: Casa Baixa, 4 stars, in LIS from 14 March 2027 to 17 March 2027, 1 double room, \
FLEXIBLE (free until the day before), 390.00 USD
    does not meet:
{B}a quiet room
  Prices held until 3 February 2027 at 12:00 UTC.

{CLOSING}"""


def propose(rank: int, reference: str = FIRST) -> dict:
    return call("propose_selection", proposal_reference=reference, rank=rank)


CONFIRM = call("confirm_selection")


def a_trip(*options, **read) -> dict:
    """Anna's trip, its first proposal holding the options given (options 1 and 2 by default)."""
    return trip_read(proposals=[proposal(1, options or (OPTION_1, OPTION_2))], **read)


async def turn(
    talking, said: str, id: str, *calls: dict, at: datetime | None = None, runs: int = 1
) -> list:
    """One message of Anna's: the scripted model calls the tools given in one response, then
    answers with `MODEL_WORDS`; with no call, it answers with them at once. A turn run again
    after its commit is refused calls them again, in each of its `runs`. Returns the tools'
    answers, in order, as the model read them."""
    rules = [scripted.answers(*calls, last_contains=[said], times=runs)] if calls else []
    scripted.script(*rules, scripted.says(MODEL_WORDS, times=None))
    await talking.say(ANNA, said, id, at=at)
    await talking.settled()
    assert talking.broker.failed == [] and talking.broker.poisoned == []
    return scripted.tool_answers(scripted.requests()[-1]) if calls else []


def selections(talking) -> list:
    return talking.broker.of_type(SELECTED)


def received(id: str) -> str:
    """The id of the `ChatCustomerReceived` of the customer's message `id`."""
    return derived_id(SOURCE, id, RECEIVED, 0)


async def pending(talking) -> dict | None:
    (customer, _) = await talking.customer(ANNA)
    return customer["pending_selection"]


def held(rank: int, seq: int, number: int = 1) -> dict:
    return {"trip_id": TRIP_ID, "proposal": number, "rank": rank, "restatement_seq": seq}


def last_reply(talking) -> str:
    """The model's words of the last turn: its `agent` entry, stored last."""
    return talking.messages(ANNA)[-1]["content"]


def last_restated(talking) -> str:
    """The text of the last record of a choice awaiting."""
    return [m for m in talking.messages(ANNA) if m.get("record_type") == "choice_awaiting"][-1][
        "content"
    ]


def last_sent(talking) -> list[str]:
    """The requests of the `sent` items of the last turn's `agent` entry."""
    return [item["request"] for item in talking.messages(ANNA)[-1]["sent"]]


# --- the pending state, one call order at a time

CHOSEN_1 = f"Passed on to the booking desk: your choice of option 1 of proposal {FIRST}."


def ended_text(
    rank: int, reference: str = FIRST, replaced: bool = False, same: bool = False
) -> str:
    """The text of a record of a choice ended, as code writes it: after a later entry, replaced
    by another option, or replaced by the same option named again (`same`), with no request to
    name it again."""
    opening = f"No longer awaiting your yes: your choice of option {rank} of proposal {reference}"
    if same:
        return (
            f"{opening}, replaced by the same choice, made again. This choice was not passed on "
            "to the booking desk."
        )
    cause = ", replaced by a newer choice" if replaced else ""
    return (
        f"{opening}{cause}. This choice was not passed on to the booking desk. To choose this "
        "option, name it again."
    )


def the_records(talking, after: int = 0) -> list[tuple]:
    """Each record stored after `seq` `after`, as its type, cause and `awaiting_seq`."""
    return [
        (m["record_type"], m.get("cause"), m.get("awaiting_seq"))
        for m in talking.messages(ANNA)
        if m.get("kind") == "record" and m["seq"] > after
    ]


async def test_1_a_selection_proposed_and_confirmed_in_the_next_message_sends_one(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())
    (restated,) = await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))

    assert restated == {
        "restated": f"Option 1 of proposal {FIRST} is restated to the customer by code, as this "
        "turn's reply in place of yours. The customer confirms it in the next message, and the "
        "choice is not passed on before then. End the turn with a short reply."
    }
    restatement, words = talking.messages(ANNA)[1:]
    assert (restatement["seq"], restatement["record_type"]) == (2, "choice_awaiting")
    assert restatement["content"] == RESTATED_1
    assert (words["seq"], words["kind"], words["content"]) == (3, "agent", MODEL_WORDS)
    told = [(e.data["text"], e.data["kind"]) for e in talking.broker.of_type(SENT)]
    assert told == [(RESTATED_1, "record"), (MODEL_WORDS, "agent")]
    assert await pending(talking) == held(1, 2)
    assert selections(talking) == []

    (answer,) = await turn(talking, "Yes, please.", "chat-2", CONFIRM)

    (selected,) = selections(talking)
    assert selected.data == {"trip_id": TRIP_ID, "customer_id": ANNA, "proposal": 1, "rank": 1}
    assert selected.id == derived_id(SOURCE, received("chat-2"), SELECTED, 0)
    assert "passed_on" in answer
    chosen = talking.messages(ANNA)[4]
    assert (chosen["record_type"], chosen["content"], chosen["awaiting_seq"]) == (
        "choice_sent",
        CHOSEN_1,
        2,
    )
    assert (chosen["event_type"], chosen["event_id"]) == (SELECTED, selected.id)
    assert await pending(talking) is None


async def test_the_next_window_shows_the_restatement_and_the_choice_as_results_of_their_calls(
    talking, trips
):
    """The record of the choice awaiting is the result of the call of `propose_selection`, and
    the record of the choice sent the result of the call of `confirm_selection`, each built from
    the record's fields: no response of the model's holds either text, so the history shows the
    model calling `confirm_selection`, never writing a record."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    await turn(talking, "Yes, please.", "chat-2", CONFIRM)
    await turn(talking, "Thanks.", "chat-3")

    restatement, chosen = talking.messages(ANNA)[1], talking.messages(ANNA)[4]
    assert (restatement["record_type"], restatement["reference"], restatement["rank"]) == (
        "choice_awaiting",
        FIRST,
        1,
    )
    assert (chosen["record_type"], chosen["content"]) == ("choice_sent", CHOSEN_1)
    assert talking.messages(ANNA)[5]["content"] == MODEL_WORDS
    messages = scripted.requests()[-1]["messages"][1:]  # after the instructions
    shown = [
        (m["role"], m.get("content"), [c["function"]["name"] for c in m.get("tool_calls") or []])
        for m in messages
    ]
    assert shown == [
        ("user", f"Take option 1 of {FIRST}.", []),
        ("assistant", None, ["propose_selection"]),
        ("tool", RESTATED_1, []),
        ("assistant", MODEL_WORDS, []),
        ("user", "Yes, please.", []),
        ("assistant", None, ["confirm_selection"]),
        ("tool", CHOSEN_1, []),
        ("assistant", MODEL_WORDS, []),
        ("user", "Thanks.", []),
    ]
    assert messages[1]["tool_calls"][0]["function"]["arguments"] == (
        f'{{"proposal_reference":"{FIRST}","rank":1}}'
    )
    assert [m["tool_call_id"] for m in messages if m["role"] == "tool"] == [
        c["id"] for m in messages for c in m.get("tool_calls") or []
    ]


async def test_both_tools_in_one_turn_propose_first_send_none(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())
    trips.delay = 0.05  # the read of propose_selection is slow: confirm_selection waits for it
    restated, refused = await turn(
        talking, f"Book option 2 of {FIRST}.", "chat-1", propose(2), CONFIRM
    )

    assert selections(talking) == []
    assert "restated" in restated
    assert refused["error"].startswith("propose_selection was called in this turn")
    assert await pending(talking) == held(2, 2)
    assert last_restated(talking).startswith(
        f"Please confirm your choice: option 2 of proposal {FIRST}."
    )


async def test_a_held_selection_then_one_turn_proposing_another_and_confirming_sends_none(
    talking, trips
):
    """The proposal replaces the selection held, told in a record, and the confirmation finds
    the one just set, its record not committed: nothing is sent."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    _, refused = await turn(
        talking, "Rather option 2, yes, book it.", "chat-2", propose(2), CONFIRM
    )

    assert refused["error"].startswith("propose_selection was called in this turn")
    assert selections(talking) == []
    assert the_records(talking, after=3) == [
        ("choice_ended", "replaced", 2),
        ("choice_awaiting", None, None),
    ]
    assert talking.messages(ANNA)[4]["content"] == ended_text(1, replaced=True)
    assert await pending(talking) == held(2, 6)
    assert last_restated(talking).startswith(
        f"Please confirm your choice: option 2 of proposal {FIRST}."
    )


async def test_a_held_selection_then_one_turn_confirming_and_proposing_another_sends_the_first(
    talking, trips
):
    """Option 2 of the trip sent in this turn sets nothing: its answer names the option sent,
    and no second "yes" is asked for."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    confirmed, again = await turn(
        talking, "Yes, and also show me option 2 to book.", "chat-2", CONFIRM, propose(2)
    )

    (selected,) = selections(talking)
    assert (selected.data["proposal"], selected.data["rank"]) == (1, 1)
    assert "passed_on" in confirmed
    assert again == {
        "passed_on_already": f"Option 1 of proposal {FIRST} is passed on to the booking desk in "
        "this turn already, so it is not restated."
    }
    chosen, words = talking.messages(ANNA)[-2:]
    assert (chosen["seq"], chosen["record_type"], chosen["content"]) == (5, "choice_sent", CHOSEN_1)
    assert chosen["event_id"] == selected.id
    assert (words["kind"], words["sent"]) == ("agent", [])
    assert await pending(talking) is None


async def test_a_turn_confirming_then_proposing_an_option_of_another_trip_sets_it(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())
    trips.add(ANNA, OTHER, a_trip(trip_id=OTHER))
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    confirmed, restated = await turn(
        talking, "Yes, and option 1 of the other.", "chat-2", CONFIRM, propose(1, OTHER_FIRST)
    )

    assert "passed_on" in confirmed and "restated" in restated
    assert len(selections(talking)) == 1
    assert the_records(talking, after=4) == [
        ("choice_sent", None, 2),
        ("choice_awaiting", None, None),
    ]
    assert await pending(talking) == {**held(1, 6), "trip_id": OTHER}


async def test_a_fact_told_between_the_restatement_and_yes_ends_the_choice(talking, trips):
    """The fact's activation ends the selection held, in a record staged just before the
    fact's own, in its commit; the "yes" then finds nothing held."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    await talking.tell(support_ticket_resolved(), id="fact-1", correlation="chat-1")
    await talking.settled()

    ending, told = talking.messages(ANNA)[3:]
    assert (ending["record_type"], ending["cause"], ending["awaiting_seq"]) == (
        "choice_ended",
        "later_entry",
        2,
    )
    assert (ending["reference"], ending["content"]) == (FIRST, ended_text(1))
    assert told["record_type"] == "fact_received"
    assert [e.data["seq"] for e in talking.answered("fact-1")] == [4, 5]
    assert await pending(talking) is None

    (answer,) = await turn(talking, "Yes, please.", "chat-2", CONFIRM)

    assert selections(talking) == []
    assert answer["error"].startswith("No selection awaits the customer's confirmation")


async def test_a_turn_on_another_subject_ends_the_choice_and_a_yes_after_it_sends_none(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    await turn(talking, "Is breakfast included?", "chat-2")

    assert the_records(talking, after=3) == [("choice_ended", "later_entry", 2)]
    ending, words = talking.messages(ANNA)[4:]
    assert (ending["seq"], words["seq"], words["kind"]) == (5, 6, "agent")
    assert await pending(talking) is None

    (answer,) = await turn(talking, "Yes, please.", "chat-3", CONFIRM)

    assert selections(talking) == []
    assert "error" in answer
    assert the_records(talking, after=6) == []


async def test_a_second_yes_sends_none(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    await turn(talking, "Yes, please.", "chat-2", CONFIRM)
    (answer,) = await turn(talking, "Yes, yes.", "chat-3", CONFIRM)

    (selected,) = selections(talking)
    assert selected.id == derived_id(SOURCE, received("chat-2"), SELECTED, 0)
    assert "error" in answer
    assert await pending(talking) is None


async def test_a_yes_delivered_again_sends_one_under_one_id(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    await turn(talking, "Yes, please.", "chat-2", CONFIRM)
    requests = len(scripted.requests())

    await talking.say(ANNA, "Yes, please.", "chat-2")  # the chat channel's event again
    await talking.settled()
    (again,) = talking.broker.of_type(RECEIVED)[1:]
    attributes = again.model_dump(exclude={"id", "type", "source", "data"}, exclude_none=True)
    await talking.broker.publish(  # the turn's own event again
        again.type,
        again.source,
        again.data,
        id=again.id,
        attributes={k: str(v) for k, v in attributes.items()},
    )
    await talking.settled()

    (selected,) = selections(talking)
    assert selected.id == derived_id(SOURCE, received("chat-2"), SELECTED, 0)
    assert len(scripted.requests()) == requests
    assert len(talking.messages(ANNA)) == 6


@pytest.mark.parametrize("before", [timedelta(seconds=1), timedelta(0)])
async def test_a_yes_whose_time_is_not_later_than_the_record_sends_none_and_ends_it(
    talking, trips, before
):
    """The record's `created_at` is a reading of the tests' clock; the event of "yes" is timed
    by the test: a second before it, or at the same moment. The yes is stored after the
    record, and its turn's words end the choice."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    restated_at = datetime.fromisoformat(talking.messages(ANNA)[1]["created_at"])

    (answer,) = await turn(talking, "Yes, please.", "chat-2", CONFIRM, at=restated_at - before)

    assert talking.messages(ANNA)[3]["created_at"] == iso(restated_at - before)
    assert selections(talking) == []
    assert answer["error"].startswith(
        f"The customer's message was sent before the restatement of option 1 of proposal {FIRST} "
        "was saved"
    )
    assert the_records(talking, after=4) == [("choice_ended", "later_entry", 2)]
    assert await pending(talking) is None


async def test_a_yes_a_second_after_the_record_sends_one(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 2 of {FIRST}.", "chat-1", propose(2))
    restated_at = datetime.fromisoformat(talking.messages(ANNA)[1]["created_at"])

    await turn(talking, "Yes, please.", "chat-2", CONFIRM, at=restated_at + timedelta(seconds=1))

    (selected,) = selections(talking)
    assert selected.data == {"trip_id": TRIP_ID, "customer_id": ANNA, "proposal": 1, "rank": 2}


async def test_a_yes_stored_before_the_record_confirms_nothing_whatever_the_clocks(talking, trips):
    """Design 06's case of "take option 1" and "yes" stored before the first is handled, with
    the chat channel's clock 30 seconds ahead of the Front Desk's: the "yes" was sent after the
    record was saved by the two clocks, and was stored before it, so it confirms nothing, and
    its turn's words end the choice."""
    trips.add(ANNA, TRIP_ID, a_trip())
    scripted.script(
        scripted.answers(propose(1), last_contains=["Take option 1"]),
        scripted.answers(CONFIRM, last_contains=["Yes, please."]),
        scripted.says(MODEL_WORDS, times=None),
    )
    ahead = talking.clock.now() + timedelta(seconds=30)
    await talking.say(ANNA, f"Take option 1 of {FIRST}.", "chat-1", at=ahead)
    await talking.say(ANNA, "Yes, please.", "chat-2", at=ahead + timedelta(seconds=1))
    await talking.settled()

    messages = talking.messages(ANNA)
    assert [(m["seq"], m["kind"], m.get("record_type")) for m in messages] == [
        (1, "customer", None),
        (2, "customer", None),
        (3, "record", "choice_awaiting"),
        (4, "agent", None),
        (5, "record", "choice_ended"),
        (6, "agent", None),
    ]
    assert messages[1]["created_at"] > messages[2]["created_at"]  # the "yes" is later by time
    (refused,) = scripted.tool_answers(scripted.requests()[-1])
    assert "before" in refused["error"]
    assert selections(talking) == []
    assert await pending(talking) is None


async def test_after_a_turn_at_the_limit_the_choice_is_ended_and_named_again_it_confirms_once(
    talking, trips
):
    """The turn of "yes" reaches the limit: the selection held ends beside the record of the
    turn failed. A "yes" said again sends nothing; the option named again is restated, and the
    "yes" answering it sends one selection."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    scripted.script(scripted.answers(CONFIRM, times=None))
    await talking.say(ANNA, "Yes, please.", "chat-2")
    await talking.settled()

    assert len(scripted.requests()) == 10
    assert the_records(talking, after=4) == [
        ("choice_ended", "later_entry", 2),
        ("turn_failed", None, None),
    ]
    assert selections(talking) == []
    assert await pending(talking) is None

    (answer,) = await turn(talking, "Yes, again.", "chat-3", CONFIRM)
    assert answer["error"].startswith("No selection awaits the customer's confirmation")
    await turn(talking, f"Option 1 of {FIRST}, then.", "chat-4", propose(1))
    assert last_restated(talking) == RESTATED_1
    await turn(talking, "Yes, please.", "chat-5", CONFIRM)

    (selected,) = selections(talking)
    assert selected.id == derived_id(SOURCE, received("chat-5"), SELECTED, 0)


async def test_no_answer_of_a_confirm_then_a_propose_of_that_option_is_an_error(talking, trips):
    """The prompt reads an answer under "error" as nothing passed on: after `confirm_selection`,
    `propose_selection` of the option confirmed answers under another key, and so does a second
    `confirm_selection`."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    answers = await turn(talking, "Yes, please.", "chat-2", CONFIRM, propose(1), CONFIRM)

    assert [list(answer) for answer in answers] == [
        ["passed_on"],
        ["passed_on_already"],
        ["passed_on_already"],
    ]
    assert len(selections(talking)) == 1


async def test_a_turn_confirming_then_proposing_the_option_confirmed_restates_nothing(
    talking, trips
):
    """The model answers "yes" with `confirm_selection` and then `propose_selection` of the
    option just confirmed: the selection leaves once, nothing is restated, so no second "yes" is
    asked for, and a second "yes" sends nothing."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    confirmed, again = await turn(talking, "Yes, please.", "chat-2", CONFIRM, propose(1))

    assert "passed_on" in confirmed
    assert again == {
        "passed_on_already": f"Option 1 of proposal {FIRST} is passed on to the booking desk in "
        "this turn already, so it is not restated."
    }
    chosen, words = talking.messages(ANNA)[-2:]
    assert (chosen["record_type"], chosen["content"]) == ("choice_sent", CHOSEN_1)
    assert (words["content"], words["sent"]) == (MODEL_WORDS, [])
    assert [m.get("record_type") for m in talking.messages(ANNA)].count("choice_awaiting") == 1
    assert await pending(talking) is None

    (answer,) = await turn(talking, "Yes.", "chat-3", CONFIRM)

    assert "error" in answer
    (selected,) = selections(talking)
    assert selected.id == derived_id(SOURCE, received("chat-2"), SELECTED, 0)


async def test_a_turn_confirming_then_proposing_an_option_of_another_proposal_of_its_trip_sets_none(
    talking, trips
):
    """A trip whose choice is sent in the turn takes no new choice in that turn, whatever its
    proposal: the answer names the option sent."""
    two = trip_read(proposals=[proposal(1, (OPTION_1, OPTION_2)), proposal(2, (OPTION_1,))])
    trips.add(ANNA, TRIP_ID, two)
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    second = propose(1, f"{REFERENCE}-2")
    confirmed, again = await turn(talking, "Yes, and that of -2.", "chat-2", CONFIRM, second)

    assert "passed_on" in confirmed
    assert again == {
        "passed_on_already": f"Option 1 of proposal {FIRST} is passed on to the booking desk in "
        "this turn already, so it is not restated."
    }
    assert the_records(talking, after=4) == [("choice_sent", None, 2)]
    assert await pending(talking) is None


DAVIDS = 5121  # a trip of David's
DAVIDS_FIRST = f"{trip_reference(DAVIDS)}-1"

# Every way a call of `propose_selection` is refused, with a selection held: the calls before
# it in the turn, the call refused, the key of its answer, and the failure of every read of
# `TripsView` set for the turn, if any. A trip sent in this turn is the one way with the
# selection held sent first: the call after it is refused with the selection out of `S` already.
REFUSALS = {
    "no such proposal": ((), propose(1, f"{REFERENCE}-3"), "error", None),
    "no such option": ((), propose(9), "error", None),
    "no proposal reference": ((), propose(1, "option one"), "error", None),
    "another customer's proposal": ((), propose(1, DAVIDS_FIRST), "error", None),
    "a read timed out": ((), propose(1), "error", TimeoutError()),
    "a read failed": ((), propose(1), "error", shown_trips.Unread("the store is not reachable")),
    "a trip sent in this turn": ((CONFIRM,), propose(2), "passed_on_already", None),
}


@pytest.mark.parametrize("refusal", REFUSALS)
async def test_a_turn_calling_propose_selection_confirms_nothing_though_the_call_is_refused(
    talking, trips, refusal
):
    """Any call of `propose_selection`, refused for any reason too, takes the selection held out
    of the turn's variable at the call's entry: the confirmation after it sends nothing, and a
    selection held and not sent ends at the turn's words."""
    before, refused_call, key, failure = REFUSALS[refusal]
    trips.add(ANNA, TRIP_ID, a_trip())
    trips.add(DAVID, DAVIDS, a_trip(trip_id=DAVIDS, customer_id=DAVID))
    await turn(talking, CHOSEN, "chat-1", propose(1))
    trips.failure = failure
    *_, refused, confirmed = await turn(
        talking, "Yes, or another one.", "chat-2", *before, refused_call, CONFIRM
    )

    assert list(refused) == [key]
    assert "passed_on" not in confirmed
    assert len(selections(talking)) == len(before)
    ending = [("choice_sent", None, 2)] if before else [("choice_ended", "later_entry", 2)]
    assert the_records(talking, after=4) == ending
    assert await pending(talking) is None


async def test_a_message_stored_before_the_record_or_sent_before_it_was_saved_confirms_nothing():
    """The state's comparison: the turn's own message stored before the record of the choice
    awaiting confirms nothing, whatever its time; stored after it, the times decide. A row
    named by the selection that is no record of a choice awaiting confirms nothing."""
    held_one = PendingSelection(trip_id=TRIP_ID, proposal=1, rank=1, restatement_seq=3)
    customer = Customer(**{**SEEDED[0].model_dump(), "pending_selection": held_one})
    record = {"seq": 3, "kind": "record", "record_type": "choice_awaiting"}
    saved = "2027-02-01T09:30:00Z"

    async def standing(row: dict, seq: int, at: str) -> str:
        view = Rows({3: {**row, "customer_id": ANNA, "created_at": saved}})
        loaded = await selection.loaded(view, customer, {"seq": seq, "created_at": at})
        return loaded.standing

    assert await standing(record, 2, "2027-02-01T09:31:00Z") == "before_record"
    assert await standing(record, 4, "2027-02-01T09:31:00Z") == "sendable"
    assert await standing(record, 4, saved) == "before_record"
    assert await standing(record, 4, "2027-02-01T09:29:59Z") == "before_record"
    old_row = {"seq": 3, "direction": "outbound", "content": RESTATED_1}
    assert await standing(old_row, 4, "2027-02-01T09:31:00Z") == "no_record"
    awaiting_not = {**record, "record_type": "fact_received"}
    assert await standing(awaiting_not, 4, "2027-02-01T09:31:00Z") == "no_record"


class Rows:
    """A view of stored rows by `seq`, for a test of the state with no store."""

    def __init__(self, rows: dict[int, dict]) -> None:
        self.rows = {seq: {"state": row, "version": 1} for seq, row in rows.items()}

    async def find(self, *, last: int | None = None, **values) -> list[dict]:
        found = [
            row["state"]
            for _, row in sorted(self.rows.items())
            if all(row["state"].get(key) == value for key, value in values.items())
        ]
        return found if last is None else found[-last:]


async def test_confirm_selection_called_twice_in_one_turn_sends_one(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    confirmed, again = await turn(talking, "Yes, please.", "chat-2", CONFIRM, CONFIRM)

    assert "passed_on" in confirmed
    assert again == {
        "passed_on_already": "The selection is passed on in this turn already: nothing more was."
    }
    assert "error" not in again
    assert len(selections(talking)) == 1


# --- the table of transitions, inside one turn, over every sequence of up to three calls

# The alphabet of calls: `propose_selection` of the held option (option 1 of the first
# proposal), of another option of the same proposal, of an option of another trip; refused for
# each reason given by a reference alone (a reference of no proposal, a rank of no option, a
# string that is no proposal reference, another customer's proposal); and `confirm_selection`. A call
# for a trip sent in the turn is refused too, wherever one of the first three follows a
# confirmation sending. A read not answered refuses the call as these do
# (`test_a_turn_calling_propose_selection_confirms_nothing_though_the_call_is_refused`).
ALPHABET = ("own", "other", "trip", "no_proposal", "no_option", "no_reference", "davids", "confirm")
CALLS = {
    "own": propose(1),
    "other": propose(2),
    "trip": propose(1, OTHER_FIRST),
    "no_proposal": propose(1, f"{REFERENCE}-3"),
    "no_option": propose(9),
    "no_reference": propose(1, "option one"),
    "davids": propose(1, DAVIDS_FIRST),
    "confirm": CONFIRM,
}
NAMED = {"own": (TRIP_ID, 1, 1), "other": (TRIP_ID, 1, 2), "trip": (OTHER, 1, 1)}
SEQUENCES = [calls for length in (1, 2, 3) for calls in itertools.product(ALPHABET, repeat=length)]
STARTS = ("nothing", "sendable", "before_record", "no_record")


def by_the_table(start: str, calls: tuple) -> dict:
    """What design 06's table of transitions makes of the calls, from the start: the
    requests staged, the turn's variable at its end, and the records of the turn's end, each
    as its type, its cause, the choice it names (`H` for the one loaded), and for a choice
    replaced the choice replacing it."""
    held = None if start == "nothing" else "H"
    sendable = start == "sendable"
    sent_trips, staged, changes = set(), [], []
    for call_made in calls:
        if call_made == "confirm":
            if held == "H" and sendable:
                staged.append(NAMED["own"])
                sent_trips.add(TRIP_ID)
                changes.append(("choice_sent", None, "H", None))
                held = None
            continue
        entering = held
        held = None if held == "H" else held  # any call of `propose_selection`, at its entry
        chosen = NAMED.get(call_made)
        if chosen is None or chosen[0] in sent_trips:
            continue  # refused: no such proposal or option, or a trip sent in this turn
        if entering is not None:
            changes.append(("choice_ended", "replaced", entering, chosen))
        held = chosen
    touched = any(name == "H" for _, _, name, _ in changes)
    ending = (
        [("choice_ended", "later_entry", "H", None)] if start != "nothing" and not touched else []
    )
    awaiting = [("choice_awaiting", None, held, None)] if held not in (None, "H") else []
    return {"staged": staged, "held": held, "records": ending + changes + awaiting}


def as_stored(record: tuple, loaded_seq: int) -> tuple:
    """A record of the table as its row holds it: type, cause, `awaiting_seq`, reference, rank,
    and the text of code's own, but for a choice awaiting, whose text is tested apart. A choice
    replaced by the same option is told so."""
    record_type, cause, choice, by = record
    trip_id, number, rank = NAMED["own"] if choice == "H" else choice
    named = f"{trip_reference(trip_id)}-{number}"
    if record_type == "choice_awaiting":
        return (record_type, None, None, named, rank)
    awaiting = loaded_seq if choice == "H" else None
    if record_type == "choice_sent":
        return (record_type, None, awaiting, named, None, CHOSEN_1)
    same = by == (trip_id, number, rank)
    text = ended_text(rank, named, replaced=cause == "replaced", same=same)
    return (record_type, cause, awaiting, named, None, text)


CHOSEN = f"Take option 1 of {FIRST}."


async def started(talking, start: str) -> int:
    """Anna's conversation brought to the start, and the `seq` of the row restating the option
    loaded, if any: with nothing held; the option restated, the turn's message to come after
    its record; or the selection held under a row of an earlier build. From the start
    `before_record` the caller says the two messages, the turn's own stored before the
    restating turn runs."""
    if start == "sendable":
        await turn(talking, CHOSEN, "chat-1", propose(1))
        return 2
    if start == "no_record":
        return await earlier_build(talking, said=[CHOSEN])
    return 3 if start == "before_record" else 0


async def earlier_build(talking, said: list[str], restated_after: int | None = None) -> int:
    """Anna's messages `said` and a restatement of option 1, as the build before the log's kinds
    stored them: rows with no `kind`, the restatement one outbound row of code's text in
    `code_parts`, and the `Customer`'s pending selection naming its `seq`. The restatement is
    stored after the first `restated_after` messages (all by default). Returns its `seq`."""
    restated_after = len(said) if restated_after is None else restated_after
    restatement = None
    for n, text in enumerate([*said, None]):
        if n == restated_after:
            arguments = {"proposal_reference": FIRST, "rank": 1}
            restatement = await talking.store_message(
                ANNA,
                created_at=iso(talking.clock.now()),
                channel="chat",
                direction="outbound",
                content=RESTATED_1,
                correlation_id="chat-0",
                code_parts=[
                    {"tool": "propose_selection", "arguments": arguments, "text": RESTATED_1}
                ],
            )
        if text is not None:
            await talking.store_message(
                ANNA,
                created_at=iso(talking.clock.now()),
                channel="chat",
                direction="inbound",
                content=text,
                correlation_id=f"chat-0-{n}",
            )
    customers = talking.journal.state_store
    customer, version = await customers.load(ANNA)
    stored = {**customer, "pending_selection": held(1, restatement)}
    await customers.commit(ANNA, stored, version, "earlier-build")
    return restatement


@pytest.mark.parametrize("calls", SEQUENCES, ids=["-".join(calls) for calls in SEQUENCES])
@pytest.mark.parametrize("start", STARTS)
async def test_every_sequence_of_calls_moves_the_state_by_the_table(
    talking, trips, monkeypatch, start, calls
):
    """584 sequences from each of four starts: the requests staged, the turn's variable, the
    `Customer`'s selection after the commit and the records, against the table; and four
    properties, whatever the table says: no confirmation after a proposal sends, a selection
    sent was recorded before the turn's message, at most one is sent, and the selection after
    the commit is none or one set by this turn, never the one loaded."""
    trips.add(ANNA, TRIP_ID, a_trip())
    trips.add(ANNA, OTHER, a_trip(trip_id=OTHER))
    trips.add(DAVID, DAVIDS, a_trip(trip_id=DAVIDS, customer_id=DAVID))
    loaded_seq = await started(talking, start)
    variables = []
    conversing = agent.converse

    async def kept(turn_deps, window, seq):
        reply = await conversing(turn_deps, window, seq)
        variables.append(turn_deps.selection.held)
        return reply

    monkeypatch.setattr(agent, "converse", kept)
    restating = [scripted.answers(propose(1), last_contains=[CHOSEN])]
    scripted.script(
        *(restating if start == "before_record" else []),
        scripted.answers(*[CALLS[c] for c in calls], last_contains=["Go on."]),
        scripted.says(MODEL_WORDS, times=None),
    )
    if start == "before_record":
        await talking.say(ANNA, CHOSEN, "chat-1")
    await talking.say(ANNA, "Go on.", "chat-2")
    await talking.settled()
    assert talking.broker.failed == [] and talking.broker.poisoned == []
    own = [m for m in talking.messages(ANNA) if m["content"] == "Go on."][0]["seq"]
    answers = scripted.tool_answers(scripted.requests()[-1])
    expected = by_the_table(start, calls)

    staged = [(e.data["trip_id"], e.data["proposal"], e.data["rank"]) for e in selections(talking)]
    assert staged == expected["staged"]
    end = variables[-1]
    if expected["held"] == "H":
        assert isinstance(end, selection.Held) and end.selection.restatement_seq == loaded_seq
    elif expected["held"] is None:
        assert end is None
    else:
        assert (end.trip_id, end.proposal, end.rank) == expected["held"]
    entries = [e.data["seq"] for e in talking.answered(received("chat-2")) if e.type == SENT]
    turns_records = [
        m for m in talking.messages(ANNA) if m["seq"] in entries and m["kind"] == "record"
    ]
    shown = [
        (r["record_type"], r.get("cause"), r.get("awaiting_seq"), r["reference"], r.get("rank"))
        + ((r["content"],) if r["record_type"] != "choice_awaiting" else ())
        for r in turns_records
    ]
    assert shown == [as_stored(record, loaded_seq) for record in expected["records"]]
    after = await pending(talking)
    if expected["held"] in (None, "H"):
        assert after is None
    else:
        (awaiting,) = [r for r in turns_records if r["record_type"] == "choice_awaiting"]
        trip_id, number, rank = expected["held"]
        assert after == {**held(rank, awaiting["seq"], number), "trip_id": trip_id}

    # The four properties.
    for place, call_made in enumerate(calls):
        if call_made == "confirm" and any(c != "confirm" for c in calls[:place]):
            assert "passed_on" not in answers[place]
    for record in turns_records:
        if record["record_type"] == "choice_sent":
            assert record["awaiting_seq"] < own
    assert len(staged) <= 1
    assert after is None or after["restatement_seq"] > own


# --- across turns, over every sequence of up to five steps, with no model and no broker

FACTS = [
    trip_created,
    trip_request_rejected,
    proposal_ready,
    clarification_requested,
    itinerary_approved,
    trip_action_refused,
    suggestion_pack_ready,
    support_ticket_resolved,
]


RECORD_TYPES = ("fact_received", "choice_awaiting", "choice_sent", "choice_ended", "turn_failed")


@dataclass
class Branch:
    """One path of steps: the `Customer` and the rows committed, each row's activation, the
    turn's own message of each activation of a turn, the selections published, and the clock."""

    customer: Customer
    rows: dict[int, dict] = field(default_factory=dict)  # by `seq`, as the in-memory store
    activation_of: dict[int, int] = field(default_factory=dict)  # by `seq`
    own_of: dict[int, int] = field(default_factory=dict)  # by activation: the turn's message
    calls_of: dict[int, list[str]] = field(default_factory=dict)  # by activation: its tools
    published: list[tuple[int, OptionSelectionRequested]] = field(default_factory=list)
    activations: int = 0
    seconds: int = 0

    def copy(self) -> "Branch":
        return Branch(
            self.customer.model_copy(deep=True),
            dict(self.rows),
            dict(self.activation_of),
            dict(self.own_of),
            dict(self.calls_of),
            list(self.published),
            self.activations,
            self.seconds,
        )

    def now(self) -> datetime:
        self.seconds += 1
        return datetime(2027, 2, 1, 9, 30, tzinfo=UTC) + timedelta(seconds=self.seconds)


class Run:
    """The activations of one step, on the branch: each staged on an `Activation` of its own, as
    the activator hands it, and committed by the test with the `Customer` it holds."""

    plan: list[dict] = []  # the calls of the next turn
    at_the_limit = False  # whether the next turn ends at the limit of requests
    offset = 0  # of the facts' classes, by the walk (`fact_at`)
    told: set[tuple[int, int]] = set()  # each fact told, as its position and its class
    branch: Branch

    @classmethod
    async def converse(cls, turn_deps, window, seq):
        """The model of the steps: the calls planned, made on the turn's tools in order, then
        the words, or None at the limit."""
        for planned in cls.plan:
            tool = getattr(agent, planned["name"])
            await tool(SimpleNamespace(deps=turn_deps), **planned["arguments"])
        return None if cls.at_the_limit else MODEL_WORDS

    @classmethod
    async def activated(cls, request, handler) -> Activation:
        branch = cls.branch
        branch.activations += 1
        activator = SimpleNamespace(source=SOURCE, _created=SimpleNamespace(cls=Message))
        event = SimpleNamespace(id=f"event-{branch.activations}", type="test")
        activation = Activation(
            event=event,
            request=request,
            activator=activator,
            state=branch.customer.model_copy(deep=True),
        )
        await handler(activation)
        branch.customer = activation.state
        for entry in activation.staged:
            branch.rows[entry.seq] = {"state": entry.model_dump(mode="json"), "version": 1}
            branch.activation_of[entry.seq] = branch.activations
        for fact in activation.answered:
            if isinstance(fact, OptionSelectionRequested):
                branch.published.append((branch.activations, fact))
        return activation


class Running:
    """The store read by the view of the messages: the rows of the branch running."""

    @property
    def rows(self) -> dict[int, dict]:
        return Run.branch.rows


async def stored(text: str, at: datetime | None = None) -> int:
    """A customer's message stored by the activation storing it, through the turn's `stage`."""
    branch = Run.branch
    when = at or branch.now()
    seq = branch.customer.message_count + 1

    async def storing(activation):
        turns.stage(
            activation,
            channel="chat",
            direction="inbound",
            kind="customer",
            content=text,
            correlation_id=f"m-{seq}",
            created_at=when,
        )

    await Run.activated(None, storing)
    return seq


async def answered(seq: int, *calls: dict, at_the_limit: bool = False) -> None:
    """The turn answering message `seq`, its model making the calls given."""
    Run.plan, Run.at_the_limit = list(calls), at_the_limit
    request = ChatCustomerReceived(customer_id=ANNA, seq=seq)
    await Run.activated(request, lambda activation: turns.turn(activation, request))
    Run.branch.own_of[Run.branch.activations] = seq
    Run.branch.calls_of[Run.branch.activations] = [each["name"] for each in calls]


async def told(fact) -> None:
    """A fact of another desk, in the workflow of Anna's first message."""
    fact.attributes_ = SimpleNamespace(correlationid="m-1", id="fact")
    await Run.activated(fact, lambda activation: turns.tell(activation, fact))


def fact_at(position: int, offset: int) -> int:
    """The class of a fact told at a position of a walk, among `FACTS`: shifted by the walk's
    offset, so that over the walks each class is told at each position."""
    return (position + offset) % len(FACTS)


async def step(name: str, depth: int) -> None:
    """One step of the alphabet across turns, at position `depth` of its walk."""
    if name == "restating":
        await answered(await stored(CHOSEN), propose(1))
    elif name == "restating, then confirming":
        await answered(await stored(CHOSEN), propose(1), CONFIRM)
    elif name == "confirming, then restating another":
        await answered(await stored("Yes, and option 2."), CONFIRM, propose(2))
    elif name == "a refused proposal, then confirming":
        await answered(await stored("Option 9, or yes."), propose(9), CONFIRM)
    elif name == "two proposals, then confirming":
        await answered(
            await stored("Option 2, no, option 1. Yes."), propose(2), propose(1), CONFIRM
        )
    elif name == "a yes stored before the record":
        chosen, yes = await stored(CHOSEN), await stored("Yes.")
        await answered(chosen, propose(1))
        await answered(yes, CONFIRM)
    elif name == "a yes received while the restating turn ran":
        sent_at = Run.branch.now()
        await answered(await stored(CHOSEN), propose(1))
        await answered(await stored("Yes.", at=sent_at), CONFIRM)
    elif name == "a yes after the record":
        await answered(await stored("Yes."), CONFIRM)
    elif name == "a reply confirming nothing":
        await answered(await stored("Is breakfast included?"))
    elif name == "a fact told":
        told_class = fact_at(depth, Run.offset)
        Run.told.add((depth, told_class))
        await told(FACTS[told_class]())
    elif name == "a turn failed":
        await answered(await stored("Yes."), CONFIRM, at_the_limit=True)


STEPS = (
    "restating",
    "restating, then confirming",
    "confirming, then restating another",
    "a refused proposal, then confirming",
    "two proposals, then confirming",
    "a yes stored before the record",
    "a yes received while the restating turn ran",
    "a yes after the record",
    "a reply confirming nothing",
    "a fact told",
    "a turn failed",
)

# The first step of each walk, with the offset of its facts' classes: each step but a fact
# told, at its place in `STEPS`, and a fact told of each class. Over the walks every class is
# told at every position: at the first by the walks starting with a fact, at each later one by
# the offsets 0 to 10.
FIRSTS = [(name, n) for n, name in enumerate(STEPS) if name != "a fact told"] + [
    ("a fact told", told_class) for told_class in range(len(FACTS))
]


def test_the_walks_tell_each_fact_class_at_each_position():
    told = {
        (position, fact_at(position, offset))
        for name, offset in FIRSTS
        for position in range(5)
        if position > 0 or name == "a fact told"
    }
    assert told == {(position, n) for position in range(5) for n in range(len(FACTS))}


def breaches(branch: Branch) -> list[str]:
    """Every breach of the state's invariants on the rows and the selections published."""
    rows = [branch.rows[seq]["state"] for seq in sorted(branch.rows)]
    records = [row for row in rows if row["kind"] == "record"]
    found = []
    held = branch.customer.pending_selection
    if held is not None:
        (restating,) = [row for row in rows if row["seq"] == held.restatement_seq]
        if restating.get("record_type") != "choice_awaiting":
            found.append(f"the selection held names {restating['seq']}, no choice awaiting")
        setter = branch.activation_of[held.restatement_seq]
        for row in rows:
            later = row["seq"] > held.restatement_seq and row["direction"] == "outbound"
            if later and branch.activation_of[row["seq"]] != setter:
                found.append(f"the selection held outlives entry {row['seq']}")
    for awaiting in [r for r in records if r["record_type"] == "choice_awaiting"]:
        closing = [
            r
            for r in records
            if r["record_type"] in ("choice_sent", "choice_ended")
            and r.get("awaiting_seq") == awaiting["seq"]
        ]
        due = 0 if held is not None and held.restatement_seq == awaiting["seq"] else 1
        if len(closing) != due:
            found.append(f"choice {awaiting['seq']}: {len(closing)} records closing it")
    sent = [r for r in records if r["record_type"] == "choice_sent"]
    by_activation = Counter(branch.activation_of[r["seq"]] for r in sent)
    if by_activation != Counter(n for n, _ in branch.published):
        found.append(f"selections sent {by_activation}, published {branch.published}")
    for n, request in branch.published:
        (record,) = [r for r in sent if branch.activation_of[r["seq"]] == n]
        (awaiting,) = [r for r in rows if r["seq"] == record["awaiting_seq"]]
        named = (proposal_reference(request.trip_id, request.proposal), request.rank)
        if (awaiting["reference"], awaiting["rank"]) != named:
            found.append(f"activation {n} sends {named}, its record names another")
        if branch.activation_of[awaiting["seq"]] == n:
            found.append(f"activation {n} sends the choice it set")
        if awaiting["seq"] >= branch.own_of[n]:
            found.append(f"activation {n} sends a choice recorded after its message")
        calls = branch.calls_of[n]
        if "propose_selection" in calls[: calls.index("confirm_selection")]:
            found.append(f"activation {n} sends after a call of propose_selection")
    if len({r["awaiting_seq"] for r in sent}) != len(sent):
        found.append("a choice sent twice")
    return found


async def explored(branch: Branch, path: tuple, depth: int, counted: list) -> None:
    """Every path from `branch` of up to `depth` more steps, the invariants read after each."""
    counted.append(branch)
    assert breaches(branch) == [], path
    if depth == 0:
        return
    for name in STEPS:
        Run.branch = branch.copy()
        await step(name, len(path))
        await explored(Run.branch, (*path, name), depth - 1, counted)


@pytest.mark.parametrize(
    "first, offset", FIRSTS, ids=[f"{name} {offset}" for name, offset in FIRSTS]
)
async def test_after_every_prefix_of_every_sequence_of_five_steps_the_state_holds(
    monkeypatch, trips, first, offset
):
    """Eleven steps (five call orders of a turn: restating; restating, then confirming;
    confirming, then restating another; a proposal refused, then confirming; two proposals,
    then confirming; a yes stored before the record, a yes received while the restating turn
    ran, a yes after the record, a reply confirming nothing, a fact told, and a turn failed),
    every sequence of up to five, from the first step given, a fact told at each position of a
    class shifted by the walk's offset: after every prefix, a selection held has no
    customer-facing entry of a later activation after its record; every record of a choice
    awaiting is followed by exactly one record sending or ending it, or is the one held; and
    `OptionSelectionRequested` is published exactly where a record of the choice sent is
    staged, for that choice, recorded by an earlier activation before the turn's own message,
    at most once for a choice, by a turn calling no `propose_selection` before its
    confirmation. The harness commits with no version check and never reruns, so it holds no
    interleaving: the tests of a fact committing during a confirming turn do."""
    trips.add(ANNA, TRIP_ID, a_trip())
    Run.offset, Run.told = offset, set()
    monkeypatch.setattr(turns.opened, "messages", InMemoryStateView(Running()))
    monkeypatch.setattr(turns.opened, "trips", trips)
    monkeypatch.setattr(agent, "converse", Run.converse)
    monkeypatch.setattr(turns, "now", lambda: Run.branch.now())
    Run.branch = Branch(customer=SEEDED[0].model_copy(deep=True))
    await stored("Lisbon in March, please.")
    root = Run.branch
    counted: list = []
    Run.branch = root.copy()
    await step(first, 0)
    await explored(Run.branch, (first,), 4, counted)

    assert len(counted) == sum(len(STEPS) ** n for n in range(5))
    positions = range(0 if first == "a fact told" else 1, 5)
    assert Run.told == {(position, fact_at(position, offset)) for position in positions}
    reached = Counter(
        (row["state"]["record_type"], row["state"].get("cause"))
        for each in counted
        for row in each.rows.values()
        if row["state"]["kind"] == "record"
    )
    assert {kind for kind, _ in reached} == set(RECORD_TYPES)
    assert ("choice_ended", "later_entry") in reached and ("choice_ended", "replaced") in reached
    assert sum(len(each.published) for each in counted) > 0


# --- every case of a choice replaced or ended, and the one place of a request for a selection


@pytest.mark.parametrize("start", ["nothing", "sendable"], ids=["nothing held", "a selection held"])
@pytest.mark.parametrize(
    "first, second, trip_ids",
    [
        (propose(1), propose(2), (TRIP_ID, TRIP_ID)),
        (propose(2), propose(1, OTHER_FIRST), (TRIP_ID, OTHER)),
    ],
    ids=["one trip", "two trips"],
)
async def test_two_proposals_in_one_turn_leave_one_awaiting_and_one_told_as_replaced(
    talking, trips, start, first, second, trip_ids
):
    """Two choices in one message, on one trip or two, with a selection held or
    none: the first is told as replaced, naming no record, and the second awaits."""
    trips.add(ANNA, TRIP_ID, a_trip())
    trips.add(ANNA, OTHER, a_trip(trip_id=OTHER))
    if start == "sendable":
        await turn(talking, CHOSEN, "chat-1", propose(1))
    before = len(talking.messages(ANNA))
    await turn(talking, "This one, no, that one.", "chat-2", first, second)

    records_of_turn = [m for m in talking.messages(ANNA)[before + 1 :] if m["kind"] == "record"]
    held_ending = [("choice_ended", "replaced", 2)] if start == "sendable" else []
    assert [(m["record_type"], m.get("cause"), m.get("awaiting_seq")) for m in records_of_turn] == [
        *held_ending,
        ("choice_ended", "replaced", None),
        ("choice_awaiting", None, None),
    ]
    first_rank = first["arguments"]["rank"]
    assert records_of_turn[-2]["content"] == ended_text(first_rank, FIRST, replaced=True)
    after = await pending(talking)
    assert (after["trip_id"], after["rank"]) == (trip_ids[1], second["arguments"]["rank"])
    assert after["restatement_seq"] == records_of_turn[-1]["seq"]
    assert selections(talking) == []


@pytest.mark.parametrize("start", ["nothing", "sendable"], ids=["set in the turn", "held"])
@pytest.mark.parametrize("rank, same", [(1, True), (2, False)], ids=["the same", "another"])
async def test_a_choice_replaced_by_the_same_option_is_not_asked_to_be_named_again(
    talking, trips, start, rank, same
):
    """The text of a choice replaced is chosen by the option replacing it: the same option,
    named again in the turn, is told as made again, with no request to name it again; another
    option is told as a newer choice, and the customer may name the first again. The record
    keeps the one cause, `replaced`."""
    trips.add(ANNA, TRIP_ID, a_trip())
    calls = [propose(rank)] if start == "sendable" else [propose(1), propose(rank)]
    if start == "sendable":
        await turn(talking, CHOSEN, "chat-1", propose(1))
    before = len(talking.messages(ANNA))
    await turn(talking, "Option 1, please, or that one.", "chat-2", *calls)

    ended, awaiting = [m for m in talking.messages(ANNA)[before + 1 :] if m["kind"] == "record"]
    awaiting_seq = 2 if start == "sendable" else None
    assert (ended["record_type"], ended["cause"], ended.get("awaiting_seq")) == (
        "choice_ended",
        "replaced",
        awaiting_seq,
    )
    assert ended["content"] == ended_text(1, FIRST, replaced=True, same=same)
    assert ("name it again" in ended["content"]) is not same
    assert (awaiting["record_type"], awaiting["rank"]) == ("choice_awaiting", rank)


LATER_ENTRIES = [
    *[(f"the fact {each.__name__}", each) for each in FACTS],
    ("a turn's words", None),
    ("a turn failed", "limit"),
]


@pytest.mark.parametrize(
    "later", [each for _, each in LATER_ENTRIES], ids=[name for name, _ in LATER_ENTRIES]
)
async def test_each_kind_of_later_entry_ends_the_choice_in_its_own_commit(talking, trips, later):
    """After each kind of later entry, the selection is cleared and its ending
    staged in the commit of the entry, the record just before it; and a later yes passes
    nothing on."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, CHOSEN, "chat-1", propose(1))
    (_, version) = await talking.customer(ANNA)
    if later is None:
        await turn(talking, "Is breakfast included?", "chat-2")
        cause = received("chat-2")
    elif later == "limit":
        scripted.script(scripted.answers(call("lookup_agency_faq", topic="fees"), times=None))
        await talking.say(ANNA, "Go on.", "chat-2")
        await talking.settled()
        cause = received("chat-2")
    else:
        await talking.tell(later(), id="fact-1", correlation="chat-1")
        await talking.settled()
        cause = "fact-1"

    ending, entry = [
        m
        for m in talking.messages(ANNA)
        if m["seq"] in [e.data["seq"] for e in talking.answered(cause) if e.type == SENT]
    ][:2]
    assert (ending["record_type"], ending["cause"], ending["awaiting_seq"]) == (
        "choice_ended",
        "later_entry",
        2,
    )
    assert entry["seq"] == ending["seq"] + 1
    (customer, after) = await talking.customer(ANNA)
    assert customer["pending_selection"] is None
    assert after == version + (2 if later in (None, "limit") else 1)  # stored, then answered

    (answer,) = await turn(talking, "Yes, please.", "chat-3", CONFIRM)

    assert "error" in answer
    assert selections(talking) == []


# Every kind of entry, and whether it faces the customer: an entry of a customer-facing kind
# is announced by its own event and ends a selection held over. `run` is the kind of a model
# run's entry, hidden from the customer; the class does not hold it yet, so the test builds its
# entry with a class holding it (`WithRun`).
KINDS = {"customer": False, "agent": True, "record": True, "run": False}


def test_every_kind_of_entry_is_placed_as_facing_the_customer_or_not():
    """A kind added to the class fails here until it is placed: facing the customer, or not."""
    held_kinds = set(typing.get_args(Message.model_fields["kind"].annotation))
    assert held_kinds <= KINDS.keys()
    assert messages.CUSTOMER_FACING == {kind for kind, facing in KINDS.items() if facing}


class WithRun(Message):
    """`Message` holding the kind `run` too: an outbound entry of no other kind's fields."""

    kind: Literal["customer", "agent", "record", "run"]

    @model_validator(mode="after")
    def _the_fields_of_its_kind(self):
        if self.kind == "run":
            return self
        return Message._the_fields_of_its_kind(self)


# An entry of each kind, as its writer stages it.
ENTRY = {
    "customer": {"kind": "customer", "direction": "inbound", "content": "Is breakfast included?"},
    "agent": {"kind": "agent", "direction": "outbound", "content": MODEL_WORDS, "sent": []},
    "record": {"direction": "outbound", **records.turn_failed()},
    "run": {"kind": "run", "direction": "outbound", "content": "The run of the turn."},
}


@pytest.mark.parametrize("kind", KINDS)
def test_an_entry_ends_a_selection_held_over_and_is_announced_where_its_kind_faces_the_customer(
    monkeypatch, kind
):
    """Each kind of entry staged while the `Customer` holds a selection set by an earlier
    activation: an entry of a customer-facing kind ends it, its record staged just before the
    entry, and is announced by an event of its own; a customer's entry and a run's entry end
    nothing and are announced by none."""
    monkeypatch.setattr(turns, "Message", WithRun)
    loaded = PendingSelection(trip_id=TRIP_ID, proposal=1, rank=1, restatement_seq=2)
    customer = Customer(**{**SEEDED[0].model_dump(), "message_count": 3})
    customer.pending_selection = loaded
    activation = Activation(
        event=SimpleNamespace(id="event-1", type="test"),
        request=None,
        activator=SimpleNamespace(source=SOURCE, _created=SimpleNamespace(cls=Message)),
        state=customer,
    )
    fields = {"channel": "chat", "correlation_id": "chat-1", "created_at": AT, **ENTRY[kind]}

    entry = turns.stage(activation, **fields)

    facing = KINDS[kind]
    staged = [(each.kind, each.record_type) for each in activation.staged]
    assert staged == ([("record", "choice_ended")] if facing else []) + [(kind, entry.record_type)]
    assert (activation.state.pending_selection is None) is facing
    announced = [event.seq for event in turns.announced_all(activation)]
    assert (entry.seq in announced) is facing
    assert announced == [each.seq for each in activation.staged if KINDS[each.kind]]


def test_option_selection_requested_is_constructed_in_one_place_of_the_package():
    """Read from the syntax trees of the package: one call constructing
    `OptionSelectionRequested`, in the selection's state, where a confirmation sends it."""
    package = Path(selection.__file__).parent
    found = []
    for module in sorted(package.glob("*.py")):
        for node in ast.walk(ast.parse(module.read_text())):
            if isinstance(node, ast.Call):
                called = node.func
                name = getattr(called, "id", None) or getattr(called, "attr", None)
                if name == "OptionSelectionRequested":
                    found.append((module.name, node.lineno))
    assert [name for name, _ in found] == ["selection.py"]


# --- a fact committing during a confirming turn, and a refused commit


def fact_told_meanwhile(desk, fact, correlation: str):
    """A coroutine committing, as another activation does, a fact told through the Front Desk's
    own telling: its records staged by `turns.tell` on the `Customer` loaded, and committed
    with it, the version check refusing the activation running."""

    async def told_meanwhile():
        customers, messages = desk.journal.state_store, desk.journal.created_store
        loaded, version = await customers.load(ANNA)
        fact.attributes_ = SimpleNamespace(correlationid=correlation, id="fact-meanwhile")
        activation = Activation(
            event=SimpleNamespace(id="fact-meanwhile", type="test"),
            request=fact,
            activator=SimpleNamespace(source=SOURCE, _created=SimpleNamespace(cls=Message)),
            state=Customer.model_validate(loaded),
        )
        await turns.tell(activation, fact)
        await customers.commit(ANNA, activation.state.model_dump(mode="json"), version, "meanwhile")
        for entry in activation.staged:
            id = await messages.create(f"meanwhile-{entry.seq}")
            await messages.commit(id, entry.model_dump(mode="json"), 0, f"meanwhile-{entry.seq}")

    return told_meanwhile


async def test_a_fact_committing_during_the_confirming_turn_ends_the_choice_and_sends_nothing(
    talking, trips, monkeypatch
):
    """The rerun loads the selection ended by the fact's commit: nothing is sent, the refused
    run's records are stored nowhere, and the rerun stores no ending of its own."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, CHOSEN, "chat-1", propose(1))
    told_meanwhile = fact_told_meanwhile(talking, support_ticket_resolved(), "chat-1")
    refused = committed_meanwhile(monkeypatch, talking.journal, received("chat-2"), told_meanwhile)

    (again,) = await turn(talking, "Yes, please.", "chat-2", CONFIRM, runs=2)
    requested = scripted.requests()

    assert refused == [received("chat-2")]
    assert len(requested) == 4  # two for each run
    (first_run,) = scripted.tool_answers(requested[1])
    assert "passed_on" in first_run  # the refused run sent: the race is the test's subject
    assert selections(talking) == []
    assert [(m["seq"], m["kind"], m.get("record_type")) for m in talking.messages(ANNA)] == [
        (1, "customer", None),
        (2, "record", "choice_awaiting"),
        (3, "agent", None),
        (4, "customer", None),
        (5, "record", "choice_ended"),
        (6, "record", "fact_received"),
        (7, "agent", None),
    ]
    assert again["error"].startswith("No selection awaits the customer's confirmation")
    assert await pending(talking) is None


async def test_a_refused_commit_publishes_nothing_and_stores_no_record(talking, trips, monkeypatch):
    """A confirming turn refused once: its run's records and its request are neither stored nor
    published; the rerun's are, once."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, CHOSEN, "chat-1", propose(1))

    async def customer_committed():
        customers = talking.journal.state_store
        customer, version = await customers.load(ANNA)
        await customers.commit(ANNA, customer, version, "another-activation")

    refused = committed_meanwhile(
        monkeypatch, talking.journal, received("chat-2"), customer_committed
    )
    await turn(talking, "Yes, please.", "chat-2", CONFIRM, runs=2)

    assert refused == [received("chat-2")]
    (selected,) = selections(talking)
    assert selected.id == derived_id(SOURCE, received("chat-2"), SELECTED, 0)
    assert the_records(talking, after=4) == [("choice_sent", None, 2)]
    assert [e.data["seq"] for e in talking.broker.of_type(SENT)] == [2, 3, 5, 6]


# --- a `Customer` and rows stored by the build before the log's kinds


async def test_a_selection_of_an_earlier_build_is_never_sent_and_ends_at_the_next_entry(
    talking, trips
):
    """Rows in the form of the build before the log's kinds: the selection names a row with
    no `kind`, no record of a choice awaiting. A yes after it is not sendable: the turn's words
    end the selection in a record, and the option named again confirms as ever."""
    trips.add(ANNA, TRIP_ID, a_trip())
    restatement = await earlier_build(talking, said=[CHOSEN])
    (answer,) = await turn(talking, "Yes, please.", "chat-2", CONFIRM)

    assert answer == {"error": NOTHING_HELD}
    assert selections(talking) == []
    assert the_records(talking, after=restatement) == [("choice_ended", "later_entry", restatement)]
    assert await pending(talking) is None

    await turn(talking, CHOSEN, "chat-3", propose(1))
    await turn(talking, "Yes, please.", "chat-4", CONFIRM)

    (selected,) = selections(talking)
    assert selected.id == derived_id(SOURCE, received("chat-4"), SELECTED, 0)


async def test_a_selection_of_an_earlier_build_with_a_message_stored_before_it_is_never_sent(
    talking, trips
):
    """The case left by the rule of the earlier build accepting the restating turn's own entry:
    a yes stored before the restatement of an earlier build, answered after it, and a yes
    after it, each with `confirm_selection` called. Neither sends."""
    trips.add(ANNA, TRIP_ID, a_trip())
    restatement = await earlier_build(talking, said=[CHOSEN, "Yes, please."], restated_after=2)
    assert restatement == 3
    scripted.script(
        scripted.answers(CONFIRM, last_contains=["Yes, please."]),
        scripted.says(MODEL_WORDS, times=None),
    )
    request = ChatCustomerReceived(customer_id=ANNA, seq=2)
    await publish_fact(talking.broker, SOURCE, request, {"correlationid": "chat-0-1"}, id="r-2")
    await talking.settled()
    assert talking.broker.failed == [] and talking.broker.poisoned == []

    (answer,) = scripted.tool_answers(scripted.requests()[-1])
    assert answer == {"error": NOTHING_HELD}
    assert the_records(talking, after=3) == [("choice_ended", "later_entry", 3)]

    (again,) = await turn(talking, "Yes, please.", "chat-3", CONFIRM)

    assert "error" in again
    assert selections(talking) == []
    assert await pending(talking) is None


@pytest.mark.postgres
async def test_on_postgres_a_fact_committing_during_the_confirming_turn_ends_the_choice(
    monkeypatch, scripted_model, trips
):
    """On PostgreSQL, through the app's own lifespan: a fact told while a confirming turn runs
    commits first, ending the selection, and the turn's rerun loads the selection ended, so
    nothing is sent."""
    schema = f"s_{uuid4().hex[:8]}"
    monkeypatch.setenv("STATE_STORE_SCHEMA", schema)
    monkeypatch.setenv("STATE_STORE_TABLE", "customers")
    await prepare.prepare()
    broker, journals, opening = InMemoryBroker(), [], connect.journal

    @asynccontextmanager
    async def event_broker(client_name, start="now"):
        yield broker

    @asynccontextmanager
    async def journal(client_name, created_table=None):
        async with opening(client_name, created_table) as opened:
            journals.append(opened)
            yield opened

    monkeypatch.setattr(connect, "event_broker", event_broker)
    monkeypatch.setattr(connect, "journal", journal)
    monkeypatch.setattr(turns.opened, "messages", None)  # set by the app's lifespan
    monkeypatch.setattr(turns.opened, "trips", None)
    clock = Clock()
    monkeypatch.setattr(turns, "now", clock.now)
    trips.add(ANNA, TRIP_ID, a_trip())
    async with served.app.router.lifespan_context(served.app):
        monkeypatch.setattr(turns.opened, "trips", trips)
        desk = Desk(broker, journals[0], clock)
        await turn(desk, CHOSEN, "chat-1", propose(1))
        told_meanwhile = fact_told_meanwhile(desk, support_ticket_resolved(), "chat-1")
        refused = committed_meanwhile(monkeypatch, desk.journal, received("chat-2"), told_meanwhile)
        (again,) = await turn(desk, "Yes, please.", "chat-2", CONFIRM, runs=2)
        requested = scripted.requests()
        rows = await turns.opened.messages.find(customer_id=ANNA)
        (customer, _) = await desk.customer(ANNA)

    assert refused == [received("chat-2")]
    assert len(requested) == 4  # two for each run
    (first_run,) = scripted.tool_answers(requested[1])
    assert "passed_on" in first_run  # the refused run sent: the race is the test's subject
    assert broker.of_type(SELECTED) == []
    assert [(m["seq"], m["kind"], m.get("record_type")) for m in rows] == [
        (1, "customer", None),
        (2, "record", "choice_awaiting"),
        (3, "agent", None),
        (4, "customer", None),
        (5, "record", "choice_ended"),
        (6, "record", "fact_received"),
        (7, "agent", None),
    ]
    assert again["error"].startswith("No selection awaits the customer's confirmation")
    assert customer["pending_selection"] is None


# --- a restating turn beside the turn's other requests

SUPPORT = "support.SupportRequested"


async def test_a_request_staged_beside_a_restatement_is_marked_on_the_turns_entry(talking, trips):
    """One message asking two things: the support request leaves, the restatement is the record
    of the choice awaiting, and the model's words after it hold the request's `sent` item."""
    trips.add(ANNA, TRIP_ID, a_trip())
    support = call("request_support", summary="A refund", details="The fee of last month.")
    said = f"Ask support for my refund, and take option 1 of {FIRST}."
    await turn(talking, said, "chat-1", support, propose(1))

    assert len(talking.broker.of_type(SUPPORT)) == 1
    assert last_restated(talking) == RESTATED_1
    assert (last_reply(talking), last_sent(talking)) == (MODEL_WORDS, ["help"])
    assert await pending(talking) == held(1, 2)


async def test_two_requests_staged_beside_a_restatement_are_marked_in_the_order_of_the_calls(
    talking, trips
):
    """The `sent` items stand in the order of the calls, on the entry after the record."""
    trips.add(ANNA, TRIP_ID, a_trip())
    support = call("request_support", summary="A refund", details="The fee of last month.")
    ideas = call("request_inspiration", origin="Boston", preferences="Sun.", budget_usd=3000)
    said = f"Ask support for my refund, find me ideas, and take option 1 of {FIRST}."
    await turn(talking, said, "chat-1", support, ideas, propose(1))

    assert last_restated(talking) == RESTATED_1
    assert last_sent(talking) == ["help", "ideas"]


SUGGESTED = suggestion("Stay 3 a day later", "Item 3 a day later.", moved(1, 3))


async def test_a_change_beside_a_restatement_tells_its_notes_in_the_tools_answers_alone(
    talking, trips
):
    """Two `change_trip` calls for an approved trip, the first removing item 2 and with it its
    budget, then the choice of an option: the tools' answers tell the items and budgets leaving
    and the trip reopened, and no text of code's repeats them; the one change is marked once."""
    in_force = [budget(items(2), at_most=limit(900))]
    trips.add(ANNA, TRIP_ID, a_trip(status="approved", budgets=in_force))
    removed = call("change_trip", trip=REFERENCE, reason="No first stay.", remove_items=[2])
    worded = call("change_trip", trip=REFERENCE, reason="Quiet.", wishes="A quiet room.")
    said = f"Drop the first stay, a quiet room, and take option 1 of {FIRST}."
    first, second, _ = await turn(talking, said, "chat-1", removed, worded, propose(1))

    assert "items_left" in first and "budgets_left" in first and "approved" in second
    assert last_restated(talking) == RESTATED_1
    assert (last_reply(talking), last_sent(talking)) == (MODEL_WORDS, ["trip_change"])
    assert "Leaving the trip" not in str(talking.messages(ANNA))


async def test_a_suggestion_taken_on_an_approved_trip_is_marked_and_its_answer_tells_it(
    talking, trips
):
    choices = proposal(1, (OPTION_1, OPTION_2), suggestions=[SUGGESTED])
    trips.add(ANNA, TRIP_ID, trip_read(status="approved", proposals=[choices]))
    taken = call("take_suggestion", trip_reference=REFERENCE, suggestion=1)
    said = f"The later stay, and take option 1 of {FIRST}."
    answer, _ = await turn(talking, said, "chat-1", taken, propose(1))

    assert "approved" in answer
    assert last_restated(talking) == RESTATED_1
    assert last_sent(talking) == ["suggestion_taken"]


TAKE = call("take_suggestion", trip_reference=REFERENCE, suggestion=1)
QUIET = call("change_trip", trip=REFERENCE, reason="Quiet.", wishes="A quiet room.")
LATER = call("change_trip", trip=REFERENCE, reason="Later.", wishes="Flights after ten.")
TWO_ROOMS = call(
    "change_trip", trip=REFERENCE, reason="Rooms.", set_rooms=[{"item": 2, "rooms": 2}]
)


@pytest.mark.parametrize(
    "calls, marked, not_sent",
    [
        ([TAKE, QUIET], "suggestion_taken", 'the words "A quiet room."'),
        (
            [
                TAKE,
                call(
                    "change_trip",
                    trip=REFERENCE,
                    reason="Two rooms, quiet.",
                    set_rooms=[{"item": 2, "rooms": 2}],
                    wishes="A quiet room.",
                ),
            ],
            "suggestion_taken",
            'the words "A quiet room." and the changes of this call',
        ),
        # Changes asked beside the suggestion, with no words
        (
            [TAKE, TWO_ROOMS],
            "suggestion_taken",
            "its changes",
        ),
        ([QUIET, TAKE], "trip_change", "suggestion 1 of the list"),
        # The part not sent is carried by a second change of the trip
        (
            [QUIET, TAKE, LATER],
            "trip_change",
            "suggestion 1 of the list",
        ),
    ],
    ids=["words", "words and changes", "changes alone", "a suggestion", "a second change after"],
)
async def test_the_part_of_a_change_not_sent_is_told_in_its_tools_answer(
    talking, trips, calls, marked, not_sent
):
    """A second call for a trip with its change staged in the turn already sends nothing, but a
    second `change_trip` after a change of `change_trip`: the tool's answer tells the model the
    part not sent, the one change is marked once, and no text of code's tells the part."""
    choices = proposal(1, (OPTION_1, OPTION_2), suggestions=[SUGGESTED])
    trips.add(ANNA, TRIP_ID, trip_read(proposals=[choices]))
    said = f"Change my trip, and take option 1 of {FIRST}."
    answers = await turn(talking, said, "chat-1", *calls, propose(1))

    (refused,) = [answer for answer in answers if "error" in answer]
    assert f"not sent are {not_sent}" in refused["error"]
    assert len(talking.broker.of_type("booking.TripChangeRequested")) == 1
    assert last_restated(talking) == RESTATED_1
    assert last_sent(talking) == [marked]


REJECT = call("reject_proposal", proposal_reference=FIRST, reason="Too early.")


@pytest.mark.parametrize(
    "calls, marked",
    [
        ([LATER, REJECT], "trip_change"),
        ([REJECT, LATER], "proposal_rejection"),
        ([REJECT, TWO_ROOMS], "proposal_rejection"),
        (
            [
                REJECT,
                call(
                    "change_trip",
                    trip=REFERENCE,
                    reason="Two rooms, quiet.",
                    set_rooms=[{"item": 2, "rooms": 2}],
                    wishes="A quiet room.",
                ),
            ],
            "proposal_rejection",
        ),
        ([REJECT, TAKE], "proposal_rejection"),
    ],
    ids=["a rejection after", "words after", "changes after", "both after", "a suggestion after"],
)
async def test_the_second_of_a_rejection_and_a_change_is_not_sent_and_the_first_marked(
    talking, trips, calls, marked
):
    """The second of a rejection and a change of one trip stages nothing, and its tool's answer
    says so; the first is marked once on the turn's entry."""
    choices = proposal(1, (OPTION_1, OPTION_2), suggestions=[SUGGESTED])
    trips.add(ANNA, TRIP_ID, trip_read(proposals=[choices]))
    said = f"Not these, flights after ten, and take option 1 of {FIRST}."
    _, refused, _ = await turn(talking, said, "chat-1", *calls, propose(1))

    assert "error" in refused
    assert last_restated(talking) == RESTATED_1
    assert last_sent(talking) == [marked]


KINDS_MARKED = [
    (
        ProposalRejectionRequested(trip_id=TRIP_ID, customer_id=ANNA, proposal=1, reason="Early."),
        ("booking_desk", "proposal_rejection", FIRST),
    ),
    (
        TripChangeRequested(
            trip_id=TRIP_ID,
            customer_id=ANNA,
            requirements=requirements(),
            requirements_revision=1,
            preferences="",
            withdrawn_wishes=[],
            reason="Two more nights.",
        ),
        ("booking_desk", "trip_change", REFERENCE),
    ),
    (
        TripRequested(
            **requirements().model_dump(), conversation_id="c", customer_id=ANNA, preferences=""
        ),
        ("booking_desk", "new_trip", None),
    ),
    (
        SupportRequested(ticket_id="t", customer_id=ANNA, summary="A refund.", details="The fee."),
        ("support_desk", "help", None),
    ),
    (
        InspirationRequested(
            conversation_id="c",
            customer_id=ANNA,
            origin="Boston",
            preferences="Sun.",
            budget_usd=3000,
        ),
        ("destination_desk", "ideas", None),
    ),
]


@pytest.mark.parametrize("request_staged, fields", KINDS_MARKED)
def test_each_kind_of_request_staged_by_a_tool_is_marked_from_its_class_and_typed_fields(
    request_staged, fields
):
    item = records.sent_item(request_staged, "event-1")
    assert (item.desk, item.request, item.reference) == fields
    assert (item.event_type, item.event_id) == (
        f"{type(request_staged).__module__.rsplit('.', 1)[1]}.{type(request_staged).__name__}",
        "event-1",
    )


def test_every_kind_of_request_produced_by_the_front_desk_has_a_marker_or_a_record():
    """The requests declared by the app's activator, its own chat events and `Nothing` left
    out, are the kinds marked by a `sent` item, and the selection, told by its record."""
    from agentic_eda.contracts import Nothing
    from front_desk import app as served
    from travel_agency.events.customer import ChatCustomerReceived, ChatFrontDeskSent

    own = {ChatCustomerReceived, ChatFrontDeskSent, Nothing}
    requests = set(served.activator._produced) - own
    marked = {type(request) for request, _ in KINDS_MARKED}
    assert requests == marked | {OptionSelectionRequested}
    chosen = OptionSelectionRequested(trip_id=TRIP_ID, customer_id=ANNA, proposal=1, rank=2)
    with pytest.raises(TypeError):
        records.sent_item(chosen, "event-1")
    assert records.choice_sent(chosen, "event-1", 2)["content"] == (
        f"Passed on to the booking desk: your choice of option 2 of proposal {FIRST}."
    )


# --- beside them


async def test_a_reference_of_another_customers_proposal_returns_a_tool_message_and_records_nothing(
    talking, trips
):
    davids = 5120
    trips.add(DAVID, davids, a_trip(trip_id=davids, customer_id=DAVID))
    named = f"{trip_reference(davids)}-1"
    (answer,) = await turn(talking, f"Take option 1 of {named}.", "chat-1", propose(1, named))

    assert answer == {"error": f"No proposal of this customer has the reference {named}."}
    assert await pending(talking) is None
    assert last_reply(talking) == MODEL_WORDS
    assert selections(talking) == []


@pytest.mark.parametrize(
    "named,rank,error",
    [
        (f"{REFERENCE}-3", 1, f"No proposal of this customer has the reference {REFERENCE}-3."),
        (
            f"{REFERENCE}-1",
            3,
            f"Proposal {REFERENCE}-1 has no option 3: its options are 1 and 2.",
        ),
        ("option two", 1, "'option two' is no proposal reference."),
    ],
)
async def test_a_reference_of_no_proposal_or_a_rank_of_no_option_records_nothing(
    talking, trips, named, rank, error
):
    trips.add(ANNA, TRIP_ID, a_trip())
    (answer,) = await turn(talking, "Take that one.", "chat-1", propose(rank, named))

    assert answer["error"].startswith(error)
    assert await pending(talking) is None
    assert last_reply(talking) == MODEL_WORDS


async def test_book_it_with_two_live_proposals_and_a_question_asked_stages_nothing(talking, trips):
    """Scenario 2: the scripted model reads the customer's trips and asks which one is meant."""
    other = 5120
    trips.add(ANNA, TRIP_ID, a_trip())
    trips.add(ANNA, other, a_trip(trip_id=other))
    question = f"Which one do you mean: {FIRST} or {trip_reference(other)}-1?"
    scripted.script(
        scripted.answers(call("list_customer_trips"), last_contains=["Book it."]),
        scripted.says(question),
    )
    await talking.say(ANNA, "Book it.", "chat-1")
    await talking.settled()

    assert last_reply(talking) == question
    assert await pending(talking) is None
    assert talking.answered(received("chat-1"))[1:] == []
    assert selections(talking) == []


def test_the_two_tools_run_alone_each_and_in_the_order_of_their_calls():
    """A tool declared `sequential` waits for the calls before it, runs alone,
    and the calls after it start once it ends."""
    from front_desk.agent import tools

    assert tools.tools["propose_selection"].sequential
    assert tools.tools["confirm_selection"].sequential


async def test_the_restatements_created_at_is_taken_again_on_a_rerun(talking, trips, monkeypatch):
    trips.add(ANNA, TRIP_ID, a_trip())

    async def notification_told():
        await talking.store_message(
            ANNA,
            created_at=iso(talking.clock.now()),
            channel="chat",
            direction="outbound",
            content="Support answered your request.",
            correlation_id="flow-of-a-ticket",
        )

    refused = committed_meanwhile(
        monkeypatch, talking.journal, received("chat-1"), notification_told
    )
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1), runs=2)

    assert refused == [received("chat-1")]
    told, restatement, words = talking.messages(ANNA)[1:]
    assert (told["seq"], restatement["seq"], words["seq"]) == (2, 3, 4)
    assert restatement["content"] == RESTATED_1
    assert restatement["created_at"] > told["created_at"]
    assert await pending(talking) == held(1, 3)

    await turn(talking, "Yes, please.", "chat-2", CONFIRM)
    assert len(selections(talking)) == 1


async def test_the_words_of_a_restating_turn_are_sent_as_written_after_codes_restatement(
    talking, trips
):
    """The model's words claim a selection recorded: they are sent as written, after the record
    of the choice awaiting, read by no code, and the turn asks no second reply of the model."""
    trips.add(ANNA, TRIP_ID, a_trip())
    scripted.script(
        scripted.answers(propose(1), last_contains=["Take option 1"]),
        scripted.says("I have recorded your selection of option 1.", times=None),
    )
    await talking.say(ANNA, f"Take option 1 of {FIRST}.", "chat-1")
    await talking.settled()

    assert len(scripted.requests()) == 2
    assert last_restated(talking) == RESTATED_1
    assert last_reply(talking) == "I have recorded your selection of option 1."
    assert selections(talking) == []


async def test_a_confirmation_refused_with_nothing_held_stages_nothing_and_tells_no_line(
    talking, trips
):
    """`confirm_selection` sends nothing with no selection held: no line of code tells a
    choice, and the model's words are sent as written, read by no code."""
    trips.add(ANNA, TRIP_ID, a_trip())
    scripted.script(
        scripted.answers(CONFIRM, last_contains=["Yes, book it."]),
        scripted.says("Which option would you like?", last_contains=['"error"']),
    )
    await talking.say(ANNA, "Yes, book it.", "chat-1")
    await talking.settled()

    assert len(scripted.requests()) == 2
    assert last_reply(talking) == "Which option would you like?"
    assert selections(talking) == []


async def test_propose_selection_reads_the_trip_without_its_plans(talking, trips):
    """What planning found is never an option; the restatement reads a proposal's."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))

    assert trips.calls == [("get_trip", ANNA, TRIP_ID, False)]


# --- the restatement

AT = datetime(2027, 2, 1, 9, 30, tzinfo=UTC)


def restated_text(chosen, at: datetime = AT) -> str:
    """The text of the record of the choice awaiting `chosen`, of the first proposal."""
    restated = selection.Restated(TRIP_ID, 1, chosen.rank, chosen, at)
    return records.choice_awaiting(restated)["content"]


def option_text(chosen) -> str:
    """The lines of an option as code's records tell it."""
    writing = notifications.Told("booking_desk")
    notifications.option_parts(chosen, writing)
    return joined(writing.parts)


def told_lines(*options) -> list[str]:
    """The lines of the proposal's record."""
    fact = ProposalReady(
        trip_id=TRIP_ID,
        customer_id=ANNA,
        proposal=1,
        proposal_reference=FIRST,
        requirements_revision=1,
        itineraries=list(options),
        suggestions=[],
    )
    return joined(notifications.told(fact)).splitlines()


def test_the_restatement_tells_each_pick_under_its_items_number_as_the_notification_does():
    text = restated_text(OPTION_2)

    option_lines = told_lines(OPTION_1, OPTION_2)[-len(option_text(OPTION_2).splitlines()) :]
    assert option_lines[:2] == ["Option 2: 1,280.00 USD.", f"{B}Most flexible"]
    assert "\n".join(option_lines) in text
    for pick in OPTION_2.picks:
        assert f"  item {pick.item}: " in text


@pytest.mark.parametrize(
    "covers,words",
    [
        (everything(), "the whole trip"),
        (kinds("flights"), "the flights"),
        (kinds("stay"), "the stays"),
        (kinds("stay", "flights"), "the flights and the stays"),
        (kinds("stay", "stay"), "the stays"),
        (items(3), "item 3"),
        (items(3, 2, 3), "items 2 and 3"),
        (items(2, 3), "items 2 and 3"),
        (items(5), "item 5"),
    ],
)
def test_the_restatement_names_a_limits_budget_by_coverage_words(covers, words):
    chosen = option(1, the_picks(), broken=[passed(covers, 1400, 90)])
    text = restated_text(chosen)

    line = f"  Over the soft highest total of 1,400.00 USD on {words}, by 90.00 USD."
    assert line in text
    assert line in "\n".join(told_lines(chosen))


def expired(pick, until: datetime):
    """The pick with every offer valid until `until`."""
    fare = pick.fare
    if fare.kind == "flights":
        tickets = [
            t.model_copy(update={"offer": t.offer.model_copy(update={"valid_until": until})})
            for t in fare.tickets
        ]
        fare = fare.model_copy(update={"tickets": tickets})
    else:
        fare = fare.model_copy(
            update={"offer": fare.offer.model_copy(update={"valid_until": until})}
        )
    return pick.model_copy(update={"fare": fare})


def test_an_expired_option_is_restated_with_its_expiry():
    until = datetime(2027, 1, 31, 12, 0, tzinfo=UTC)
    chosen = option(1, [expired(pick, until) for pick in the_picks()])
    text = restated_text(chosen)

    assert "  Prices held until 31 January 2027 at 12:00 UTC." in text.splitlines()
    assert (
        "Its prices were held until 31 January 2027 at 12:00 UTC, and that time has passed: the "
        "booking desk refuses this option as it stands, and its answer tells you what follows."
    ) in text.splitlines()
    assert text.endswith(CLOSING)


def test_an_option_held_past_the_time_given_tells_no_expiry():
    text = restated_text(OPTION_1)

    assert "has passed" not in text
    assert text == RESTATED_1


def test_an_option_expiring_at_the_time_given_is_expired():
    until = AT
    chosen = option(1, [flights_pick(), expired(stay_pick(2, 10, 14, "Hotel Alfama", 480), until)])
    text = restated_text(chosen)

    assert "that time has passed" in text


async def test_an_earlier_proposals_limit_is_restated_as_its_notification_told_it(talking, trips):
    """Proposal 1 passed the limit on the stays. Then the budget for everything was changed and
    the budget on the stays left with a removal: the budgets in force hold the whole trip's
    alone, with other amounts, and a later proposal answers that revision. Option 1 of
    proposal 1 is restated with the sentence of its notification, word for word."""
    first = option(1, the_picks(), broken=[passed(kinds("stay"), 800, 70)])
    later = option(1, the_picks()[:2], label="After the change")
    read = trip_read(
        budgets=[budget(everything(), at_most=limit(5000))],
        proposals=[proposal(1, [first], revision=1), proposal(2, [later], revision=3)],
        revision=3,
    )
    trips.add(ANNA, TRIP_ID, read)
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))

    sentence = "  Over the soft highest total of 800.00 USD on the stays, by 70.00 USD."
    assert sentence in "\n".join(told_lines(first))
    restated = last_restated(talking)
    assert sentence in restated
    assert "5,000.00" not in restated
    assert option_text(first) in restated
