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
- the table of transitions inside one turn, over every sequence of up to three calls from three
  starts, with no model of its own; the state across turns, over every sequence of up to five
  steps, the invariants read after every prefix;
- the classes of two choices in one message, of a choice replaced by the same option, of each
  kind of later entry, and of each kind of entry by whether it faces the customer; the one
  place of construction of the request; a fact committing during a confirming turn, in memory and on
  PostgreSQL; a refused commit; a selection naming no record of a choice awaiting, as the build
  before the log's kinds stored it, fails its turn;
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
import json
import typing
from collections import Counter
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
import scripted
from agentic_eda import connect, eda
from agentic_eda.activator import Activation
from agentic_eda.envelope import ContextAttributes
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.memory_state_view import InMemoryStateView
from agentic_eda.publishing import derived_id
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
from front_desk.sentences import ALL
from pydantic_ai.usage import RunUsage
from scripted import call
from travel_agency.events.booking import (
    OptionSelectionRequested,
    ProposalReady,
    ProposalRejectionRequested,
    TripChangeRequested,
    TripRequested,
)
from travel_agency.events.customer import FORMS, MessageReceived
from travel_agency.events.destination import InspirationRequested
from travel_agency.events.support import SupportRequested
from travel_agency.reference import proposal_reference, trip_reference
from trips_read import REFERENCE, budget, limit, proposal, trip_read

RECEIVED = "customer.MessageReceived"
SENT = "customer.ChatFrontDeskSent"
SELECTED = "booking.OptionSelectionRequested"

FIRST = f"{REFERENCE}-1"
OTHER = 5120  # a second trip of Anna's
OTHER_FIRST = f"{trip_reference(OTHER)}-1"
OPTION_1 = option(1, the_picks())
OPTION_2 = option(2, varied_picks(), label="Most flexible", rationale="Free cancellation.")
MODEL_WORDS = "Here is the option again: please confirm it."  # sent after code's restatement

# `confirm_selection`'s answer with no selection awaiting.
NOTHING_HELD = {"outcome": "nothing_held"}


def option_of(proposal: str, rank: int) -> dict:
    """An option as the selection tools' answers name it."""
    return {"proposal": proposal, "rank": rank}


def unchanged(called: dict, sent: dict) -> dict:
    """`propose_selection`'s answer for a trip whose choice was sent in this turn."""
    return {"selection": "unchanged", "called": called, "sent": sent}


CLOSING = (
    "Answer yes in your next message to pass this choice on to the booking desk. This choice "
    "is not passed on before then."
)

# Option 1 of the trip's first proposal, as code restates it.
B = "From the booking desk:"  # code's line naming the desk, once above its texts
RESTATED_1 = f"""\
Please confirm your choice: option 1 of proposal {FIRST}.

Option 1: 1,490.00 USD.
{B}
  "Lowest price"
  "The lowest total, with both stays near the river."
  - item 1: flights for 620.00 USD: JFK 10 March 08:00 UTC to LIS 10 March 15:00 UTC, nonstop \
(WW401); LIS 17 March 08:00 UTC to JFK 17 March 15:00 UTC, nonstop (WW402)
  - item 2: Hotel Alfama, 4 stars, in LIS from 10 March 2027 to 14 March 2027, 1 double room, \
FLEXIBLE (free until the day before), 480.00 USD
  - item 3: Casa Baixa, 4 stars, in LIS from 14 March 2027 to 17 March 2027, 1 double room, \
FLEXIBLE (free until the day before), 390.00 USD
  item 3 does not meet:
  \N{CROSS MARK} a quiet room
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
    after its commit is refused calls them again, in each of its `runs`, on the turn's opening
    request: the message, and after it a fact stored meanwhile at its place in the log.
    Returns the tools' answers, in order, as the model read them."""
    rules = [scripted.answers(*calls, **scripted.opening(said), times=runs)] if calls else []
    scripted.script(*rules, scripted.says(MODEL_WORDS, times=None))
    await talking.say(ANNA, said, id, at=at)
    await talking.settled()
    assert talking.broker.failed == [] and talking.broker.unprocessable == []
    # Each run makes two requests: its opening, answered with the calls, then the words.
    requested = scripted.requests()
    return scripted.tool_answers(requested[-1], requested[-2]) if calls else []


def selections(talking) -> list:
    return talking.broker.of_type(SELECTED)


def received(id: str) -> str:
    """The id of the `MessageReceived` of the customer's message `id`."""
    return derived_id(SOURCE, id, RECEIVED, 0)


async def pending(talking) -> dict | None:
    (customer, _) = await talking.customer(ANNA)
    return customer["pending_selection"]


def held(rank: int, seq: int, number: int = 1) -> dict:
    return {"trip_id": TRIP_ID, "proposal": number, "rank": rank, "restatement_seq": seq}


def last_entry(talking) -> dict:
    """The last turn's `agent` entry, stored last but the records of what was sent after it."""
    return [m for m in talking.messages(ANNA) if m["kind"] == "agent"][-1]


def last_reply(talking) -> str:
    """The model's words of the last turn: its `agent` entry."""
    return last_entry(talking)["content"]


def last_restated(talking) -> str:
    """The text of the last record of a choice awaiting."""
    return [m for m in talking.messages(ANNA) if m.get("record_type") == "choice_awaiting"][-1][
        "content"
    ]


def last_sent(talking) -> list[str]:
    """The requests of the `sent` items of the last turn's `agent` entry."""
    return [item["request"] for item in last_entry(talking)["sent"]]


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
        "selection": "set",
        "proposal": FIRST,
        "rank": 1,
        "confirmed_by": "a_later_message",
    }
    restatement, made, words = talking.messages(ANNA)[1:]
    assert (restatement["seq"], restatement["record_type"]) == (2, "choice_awaiting")
    assert restatement["content"] == RESTATED_1
    assert (made["seq"], made["kind"]) == (3, "run")
    assert (words["seq"], words["kind"], words["content"]) == (4, "agent", MODEL_WORDS)
    told = [(e.data["text"], e.data["kind"]) for e in talking.broker.of_type(SENT)]
    assert told == [(RESTATED_1, "record"), (MODEL_WORDS, "agent")]
    assert await pending(talking) == held(1, 2)
    assert selections(talking) == []

    (answer,) = await turn(talking, "Yes, please.", "chat-2", CONFIRM)

    (selected,) = selections(talking)
    assert selected.data == {"trip_id": TRIP_ID, "customer_id": ANNA, "proposal": 1, "rank": 1}
    assert selected.id == derived_id(SOURCE, received("chat-2"), SELECTED, 0)
    assert answer == {
        "outcome": "sent",
        "sent_to": "booking_desk",
        "proposal": FIRST,
        "rank": 1,
        "next": "selection_recorded_or_refused",
    }
    chosen = talking.messages(ANNA)[5]
    assert (chosen["record_type"], chosen["content"], chosen["awaiting_seq"]) == (
        "choice_sent",
        CHOSEN_1,
        2,
    )
    assert (chosen["event_type"], chosen["event_id"]) == (SELECTED, selected.id)
    assert await pending(talking) is None


async def test_the_next_window_shows_each_record_of_a_choice_in_the_answer_of_its_call(
    talking, trips
):
    """The record of the choice awaiting is shown in the answer of the call of
    `propose_selection`, and the record of the choice sent in the answer of the call of
    `confirm_selection`, each call as the model made it: no response of the model's holds
    either text, and neither record stands anywhere else, so the history shows the model
    calling `confirm_selection`, never writing a record."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    await turn(talking, "Yes, please.", "chat-2", CONFIRM)
    await turn(talking, "Thanks.", "chat-3")

    rows = talking.messages(ANNA)
    restatement, chosen = rows[1], rows[5]
    assert (restatement["record_type"], restatement["reference"], restatement["rank"]) == (
        "choice_awaiting",
        FIRST,
        1,
    )
    assert (chosen["record_type"], chosen["content"]) == ("choice_sent", CHOSEN_1)
    messages = scripted.requests()[-1]["messages"][1:]  # after the instructions
    shown = [
        (m["role"], m.get("content") if m["role"] != "tool" else None,
         [c["function"]["name"] for c in m.get("tool_calls") or []])
        for m in messages
    ]  # fmt: skip
    assert shown == [
        ("user", f"Take option 1 of {FIRST}.", []),
        ("assistant", None, ["propose_selection"]),
        ("tool", None, []),
        ("assistant", MODEL_WORDS, []),
        ("user", "Yes, please.", []),
        ("assistant", None, ["confirm_selection"]),
        ("tool", None, []),
        ("assistant", MODEL_WORDS, []),
        ("user", "Thanks.", []),
    ]
    restated, sent = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
    assert restated["records"] == [{"record_type": "choice_awaiting", "text": RESTATED_1}]
    assert restated["selection"] == "set"
    assert sent["records"] == [{"record_type": "choice_sent", "text": CHOSEN_1}]
    assert sent["outcome"] == "sent"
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
    assert restated["selection"] == "set"
    assert refused == {
        "outcome": "proposed_in_this_turn",
        "left": None,
        "awaiting": option_of(FIRST, 2),
    }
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

    assert refused == {
        "outcome": "proposed_in_this_turn",
        "left": option_of(FIRST, 1),
        "awaiting": option_of(FIRST, 2),
    }
    assert selections(talking) == []
    assert the_records(talking, after=3) == [
        ("choice_ended", "replaced", 2),
        ("choice_awaiting", None, None),
    ]
    assert talking.messages(ANNA)[5]["content"] == ended_text(1, replaced=True)
    assert await pending(talking) == held(2, 7)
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
    assert confirmed["outcome"] == "sent"
    assert again == unchanged(option_of(FIRST, 2), option_of(FIRST, 1))
    chosen, _, words = talking.messages(ANNA)[-3:]
    assert (chosen["seq"], chosen["record_type"], chosen["content"]) == (6, "choice_sent", CHOSEN_1)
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

    assert (confirmed["outcome"], restated["selection"]) == ("sent", "set")
    assert len(selections(talking)) == 1
    assert the_records(talking, after=4) == [
        ("choice_sent", None, 2),
        ("choice_awaiting", None, None),
    ]
    assert await pending(talking) == {**held(1, 7), "trip_id": OTHER}


async def test_a_fact_told_between_the_restatement_and_yes_ends_the_choice(talking, trips):
    """The fact's activation ends the selection held, in a record staged just before the
    fact's own, in its commit; the "yes" then finds nothing held."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    await talking.tell(support_ticket_resolved(), id="fact-1", correlation="chat-1")
    await talking.settled()

    ending, told = talking.messages(ANNA)[4:]
    assert (ending["record_type"], ending["cause"], ending["awaiting_seq"]) == (
        "choice_ended",
        "later_entry",
        2,
    )
    assert (ending["reference"], ending["content"]) == (FIRST, ended_text(1))
    assert told["record_type"] == "fact_received"
    assert [e.data["seq"] for e in talking.answered("fact-1")] == [5, 6]
    assert await pending(talking) is None

    (answer,) = await turn(talking, "Yes, please.", "chat-2", CONFIRM)

    assert selections(talking) == []
    assert answer == NOTHING_HELD


async def test_a_turn_on_another_subject_ends_the_choice_and_a_yes_after_it_sends_none(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    await turn(talking, "Is breakfast included?", "chat-2")

    assert the_records(talking, after=3) == [("choice_ended", "later_entry", 2)]
    ending, words = talking.messages(ANNA)[5:]
    assert (ending["seq"], words["seq"], words["kind"]) == (6, 7, "agent")
    assert await pending(talking) is None

    (answer,) = await turn(talking, "Yes, please.", "chat-3", CONFIRM)

    assert selections(talking) == []
    assert answer == NOTHING_HELD
    assert the_records(talking, after=7) == []


async def test_a_second_yes_sends_none(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    await turn(talking, "Yes, please.", "chat-2", CONFIRM)
    (answer,) = await turn(talking, "Yes, yes.", "chat-3", CONFIRM)

    (selected,) = selections(talking)
    assert selected.id == derived_id(SOURCE, received("chat-2"), SELECTED, 0)
    assert answer == NOTHING_HELD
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
    assert len(talking.messages(ANNA)) == 8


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

    assert talking.messages(ANNA)[4]["created_at"] == iso(restated_at - before)
    assert selections(talking) == []
    assert answer == {"outcome": "before_record", "held": option_of(FIRST, 1)}
    assert the_records(talking, after=4) == [("choice_ended", "later_entry", 2)]
    assert await pending(talking) is None


async def test_a_yes_a_second_after_the_record_sends_one(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 2 of {FIRST}.", "chat-1", propose(2))
    restated_at = datetime.fromisoformat(talking.messages(ANNA)[1]["created_at"])

    await turn(talking, "Yes, please.", "chat-2", CONFIRM, at=restated_at + timedelta(seconds=1))

    (selected,) = selections(talking)
    assert selected.data == {"trip_id": TRIP_ID, "customer_id": ANNA, "proposal": 1, "rank": 2}


async def test_a_choice_and_a_yes_stored_before_either_is_handled_are_one_turn_sending_nothing(
    talking, trips
):
    """Design 06's case of "take option 1" and "yes" stored before the first is handled: one
    turn answers both, and a choice set in a turn waits for the customer's next message, so
    the yes in the same turn confirms nothing; the choice awaits."""
    trips.add(ANNA, TRIP_ID, a_trip())
    scripted.script(
        scripted.answers(propose(1), CONFIRM, contains=["Take option 1", "Yes, please."]),
        scripted.says(MODEL_WORDS, times=None),
    )
    await talking.say(ANNA, f"Take option 1 of {FIRST}.", "chat-1")
    await talking.say(ANNA, "Yes, please.", "chat-2")
    await talking.settled()

    assert [(m["seq"], m["kind"], m.get("record_type")) for m in talking.messages(ANNA)] == [
        (1, "customer", None),
        (2, "customer", None),
        (3, "record", "choice_awaiting"),
        (4, "run", None),
        (5, "agent", None),
    ]
    requested = scripted.requests()
    restated, refused = scripted.tool_answers(requested[-1], requested[0])
    assert restated["selection"] == "set"
    assert refused["outcome"] == "proposed_in_this_turn"
    assert selections(talking) == []
    assert await pending(talking) == held(1, 3)


async def test_a_yes_then_another_option_in_one_burst_sends_nothing_for_the_first(talking, trips):
    """Option 1 awaits; the customer writes "yes", then "wait, no, option 2", both stored before
    the turn runs: one turn reads both, and nothing is sent for option 1."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    scripted.script(
        scripted.answers(propose(2), contains=["Yes, please.", "Wait, no, option 2."]),
        scripted.says(MODEL_WORDS, times=None),
    )
    await talking.say(ANNA, "Yes, please.", "chat-2")
    await talking.say(ANNA, "Wait, no, option 2.", "chat-3")
    await talking.settled()

    (first,) = [r for r in scripted.requests() if r["messages"][-1]["role"] == "user"]
    assert [m["content"] for m in first["messages"] if m["role"] == "user"][-2:] == [
        "Yes, please.",
        "Wait, no, option 2.",
    ]
    assert selections(talking) == []
    assert await pending(talking) == held(2, 8)
    assert the_records(talking, after=6) == [
        ("choice_ended", "replaced", 2),
        ("choice_awaiting", None, None),
    ]


async def test_a_held_choice_is_sent_only_where_every_message_answered_came_after_its_record(
    talking, trips
):
    """Two messages answered by one turn, the first sent a second before the record of the
    choice awaiting was saved, the second after it: the selection loaded is not sendable."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    saved = datetime.fromisoformat(talking.messages(ANNA)[1]["created_at"])
    scripted.script(
        scripted.answers(CONFIRM, contains=["Yes, please.", "Go ahead."]),
        scripted.says(MODEL_WORDS, times=None),
    )
    await talking.say(ANNA, "Yes, please.", "chat-2", at=saved - timedelta(seconds=1))
    await talking.say(ANNA, "Go ahead.", "chat-3")
    await talking.settled()

    requested = scripted.requests()
    (refused,) = scripted.tool_answers(requested[-1], requested[0])
    assert refused == {"outcome": "before_record", "held": option_of(FIRST, 1)}
    assert selections(talking) == []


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
    assert answer == NOTHING_HELD
    await turn(talking, f"Option 1 of {FIRST}, then.", "chat-4", propose(1))
    assert last_restated(talking) == RESTATED_1
    await turn(talking, "Yes, please.", "chat-5", CONFIRM)

    (selected,) = selections(talking)
    assert selected.id == derived_id(SOURCE, received("chat-5"), SELECTED, 0)


async def test_no_answer_of_a_confirm_then_a_propose_of_that_option_is_an_error(talking, trips):
    """After `confirm_selection`, `propose_selection` of the option confirmed answers that the
    selection is unchanged, naming both options, and a second `confirm_selection` that it was
    sent already: no answer is an error."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    answers = await turn(talking, "Yes, please.", "chat-2", CONFIRM, propose(1), CONFIRM)

    assert [answer.get("outcome", answer.get("selection")) for answer in answers] == [
        "sent",
        "unchanged",
        "sent_already",
    ]
    assert not any("error" in answer for answer in answers)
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

    assert confirmed["outcome"] == "sent"
    assert again == unchanged(option_of(FIRST, 1), option_of(FIRST, 1))
    chosen, _, words = talking.messages(ANNA)[-3:]
    assert (chosen["record_type"], chosen["content"]) == ("choice_sent", CHOSEN_1)
    assert (words["content"], words["sent"]) == (MODEL_WORDS, [])
    assert [m.get("record_type") for m in talking.messages(ANNA)].count("choice_awaiting") == 1
    assert await pending(talking) is None

    (answer,) = await turn(talking, "Yes.", "chat-3", CONFIRM)

    assert answer == NOTHING_HELD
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

    assert confirmed["outcome"] == "sent"
    assert again == unchanged(option_of(f"{REFERENCE}-2", 1), option_of(FIRST, 1))
    assert the_records(talking, after=4) == [("choice_sent", None, 2)]
    assert await pending(talking) is None


DAVIDS = 5121  # a trip of David's
DAVIDS_FIRST = f"{trip_reference(DAVIDS)}-1"

# Every way a call of `propose_selection` is refused, with a selection held: the calls before
# it in the turn, the call refused, the keys of its answer, and the failure of every read of
# `TripsView` set for the turn, if any. A trip sent in this turn is the one way with the
# selection held sent first: the call after it is refused with the selection out of `S` already.
REFUSALS = {
    "no such proposal": ((), propose(1, f"{REFERENCE}-3"), ("cause", "error", "left"), None),
    "no such option": ((), propose(9), ("cause", "error", "left"), None),
    "no proposal reference": ((), propose(1, "option one"), ("cause", "error", "left"), None),
    "another customer's proposal": (
        (),
        propose(1, DAVIDS_FIRST),
        ("cause", "error", "left"),
        None,
    ),
    "a read timed out": ((), propose(1), ("cause", "error", "left"), TimeoutError()),
    "a read failed": (
        (),
        propose(1),
        ("cause", "error", "left"),
        shown_trips.Unread("the store is not reachable"),
    ),
    "a trip sent in this turn": ((CONFIRM,), propose(2), ("selection", "called", "sent"), None),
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

    assert list(refused) == list(key)
    if "left" in key:
        assert refused["left"] == option_of(FIRST, 1)
    assert confirmed["outcome"] != "sent"
    assert len(selections(talking)) == len(before)
    ending = [("choice_sent", None, 2)] if before else [("choice_ended", "later_entry", 2)]
    assert the_records(talking, after=4) == ending
    assert await pending(talking) is None


async def test_a_message_stored_before_the_record_or_sent_before_it_was_saved_confirms_nothing():
    """The state's comparison: the turn's own message stored before the record of the choice
    awaiting confirms nothing, whatever its time; stored after it, the times decide. A row
    named by the selection that is no record of a choice awaiting raises: every selection
    stored names one, as an earlier volume is started anew."""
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
    with pytest.raises(ValueError, match="no record of a choice awaiting"):
        await standing(old_row, 4, "2027-02-01T09:31:00Z")
    awaiting_not = {**record, "record_type": "fact_received"}
    with pytest.raises(ValueError, match="no record of a choice awaiting"):
        await standing(awaiting_not, 4, "2027-02-01T09:31:00Z")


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

    assert confirmed["outcome"] == "sent"
    assert again == {"outcome": "sent_already", "sent": option_of(FIRST, 1)}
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
STARTS = ("nothing", "sendable", "before_record")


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
    its record (`sendable`), or to be sent, by its channel's time, before the record was saved
    (`before_record`, the caller timing it)."""
    if start in ("sendable", "before_record"):
        await turn(talking, CHOSEN, "chat-1", propose(1))
        return 2
    return 0


@pytest.mark.parametrize("calls", SEQUENCES, ids=["-".join(calls) for calls in SEQUENCES])
@pytest.mark.parametrize("start", STARTS)
async def test_every_sequence_of_calls_moves_the_state_by_the_table(
    talking, trips, monkeypatch, start, calls
):
    """584 sequences from each of three starts: the requests staged, the turn's variable, the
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

    async def kept(turn_deps, shown):
        reply = await conversing(turn_deps, shown)
        variables.append(turn_deps.selection.held)
        return reply

    monkeypatch.setattr(agent, "converse", kept)
    scripted.script(
        scripted.answers(*[CALLS[c] for c in calls], last_contains=["Go on."]),
        scripted.says(MODEL_WORDS, times=None),
    )
    at = None
    if start == "before_record":  # sent a second before the record was saved, stored after it
        saved = talking.messages(ANNA)[1]["created_at"]
        at = datetime.fromisoformat(saved) - timedelta(seconds=1)
    await talking.say(ANNA, "Go on.", "chat-2", at=at)
    await talking.settled()
    assert talking.broker.failed == [] and talking.broker.unprocessable == []
    own = [m for m in talking.messages(ANNA) if m["content"] == "Go on."][0]["seq"]
    requested = scripted.requests()
    answers = scripted.tool_answers(requested[-1], requested[0])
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
            assert answers[place].get("outcome") != "sent"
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


def test_the_facts_of_the_walks_are_every_fact_told():
    """The walks' list of facts is compared with the classes told (`notifications.DESKS`): a fact
    added there fails here until the walks tell it."""
    assert {type(told()) for told in FACTS} == set(notifications.DESKS)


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
    async def converse(cls, turn_deps, shown):
        """The model of the steps: the calls planned, made on the turn's tools in order, each
        under an id of its own, then the run: its words, or none at the limit. The run holds no
        new messages, so no `run` entry is stored."""
        for number, planned in enumerate(cls.plan):
            tool = getattr(agent, planned["name"])
            context = SimpleNamespace(deps=turn_deps, tool_call_id=f"call-{number}")
            await tool(context, **planned["arguments"])
        words = None if cls.at_the_limit else MODEL_WORDS
        return agent.Ran(words, [], RunUsage(), at_limit=cls.at_the_limit)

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
            turn=None,
            channel="chat",
            direction="inbound",
            kind="customer",
            content=text,
            correlation_id=f"m-{seq}",
            created_at=when,
        )

    await Run.activated(None, storing)
    return seq


RECEIVED_TYPE = "customer.MessageReceived"


async def answered(seq: int, *calls: dict, at_the_limit: bool = False) -> None:
    """The turn answering message `seq`, its model making the calls given."""
    Run.plan, Run.at_the_limit = list(calls), at_the_limit
    attributes = ContextAttributes(  # as the activator hands the request, in the workflow
        id=f"received-{seq}", type=RECEIVED_TYPE, source=SOURCE, correlationid=f"m-{seq}"
    )
    request = MessageReceived(customer_id=ANNA, seq=seq, channel="chat", attributes_=attributes)
    await Run.activated(request, lambda activation: turns.turn(activation, request))
    Run.branch.own_of[Run.branch.activations] = seq
    Run.branch.calls_of[Run.branch.activations] = [each["name"] for each in calls]


async def told(fact) -> None:
    """A fact of another desk, in the workflow of Anna's first message, answered by a turn before
    the walk's first step: the fact is told on the channel of that reply."""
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
            later = row["seq"] > held.restatement_seq and messages.placed(row).faces_customer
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
    await answered(await stored("Lisbon in March, please."))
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

    assert answer == NOTHING_HELD
    assert selections(talking) == []


# Every kind of entry, and whether it faces the customer: an entry of a customer-facing kind
# is announced by its own event and ends a selection held over. `run` is the kind of a model
# run's entry, hidden from the customer; the class does not hold it yet, so the test builds its
# entry with a class holding it (`WithRun`).
KINDS = {"customer": False, "agent": True, "record": True, "run": False}


def test_every_kind_of_entry_is_placed_as_facing_the_customer_or_not():
    """Every kind of the class has its placement, read by every reader: facing the customer, or
    not; a kind with none raises."""
    held_kinds = set(typing.get_args(Message.model_fields["kind"].annotation))
    assert held_kinds == KINDS.keys() <= messages.PLACEMENTS.keys()
    assert {kind: messages.PLACEMENTS[kind].faces_customer for kind in held_kinds} == KINDS
    assert messages.CUSTOMER_FACING == {kind for kind, facing in KINDS.items() if facing}
    with pytest.raises(ValueError, match="no placement"):
        messages.placed({"kind": "note", "direction": "outbound"})


# An entry of each kind, as its writer stages it, a turn's naming the turn.
ENTRY = {
    "customer": {
        "kind": "customer",
        "direction": "inbound",
        "content": "Is breakfast included?",
        "turn": None,
    },
    "agent": {
        "turn": 3,
        "kind": "agent",
        "direction": "outbound",
        "content": MODEL_WORDS,
        "sent": [],
        "answers": [3],
    },
    "record": {"direction": "outbound", "turn": 3, **records.turn_failed([3])},
    "run": {
        "turn": 3,
        "kind": "run",
        "direction": "outbound",
        "content": "",
        "steps": [{"calls": [{"name": "get_trip", "arguments": "{}", "tool_class": "read"}]}],
    },
}


@pytest.mark.parametrize("kind", KINDS)
def test_an_entry_ends_a_selection_held_over_and_is_announced_where_its_kind_faces_the_customer(
    monkeypatch, kind
):
    """Each kind of entry staged while the `Customer` holds a selection set by an earlier
    activation: an entry of a customer-facing kind ends it, its record staged just before the
    entry, and is announced by an event of its own; a customer's entry and a run's entry end
    nothing and are announced by none."""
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
    assert {each.turn for each in activation.staged} == {ENTRY[kind]["turn"]}
    assert (activation.state.pending_selection is None) is facing
    announced = [event.seq for event in turns.announced_all(activation)]
    assert (entry.seq in announced) is facing
    assert announced == [each.seq for each in activation.staged if KINDS[each.kind]]


def closed_by_call(pending: selection.Pending) -> list[tuple[str, str]]:
    """The records staged by the turn's end, each with the call it was written from, as
    `selection.close` hands them to the stager."""
    staged = []
    customer = Customer(**{**SEEDED[0].model_dump(), "message_count": 3})

    def recorded(call: str, **record) -> SimpleNamespace:
        staged.append((call, record["record_type"]))
        return SimpleNamespace(seq=len(staged) + 3)

    selection.close(pending, customer, {TRIP_ID: "event-1"}, recorded)
    return staged


def test_each_record_of_a_choice_is_staged_with_the_call_making_its_change():
    """The link from a record to its call is carried by each change of the selection, never
    rebuilt from the order of the records: a choice loaded replaced by a first call, that
    choice replaced by a second, and the second held at the end."""
    loaded = PendingSelection(trip_id=TRIP_ID, proposal=1, rank=1, restatement_seq=2)
    pending = selection.Pending(selection.Held(loaded, "sendable"))
    first = selection.Restated(TRIP_ID, 1, 2, OPTION_2, AT, call="call-a")
    second = selection.Restated(TRIP_ID, 1, 1, OPTION_1, AT, call="call-b")
    pending.propose(first, pending.called())
    pending.propose(second, pending.called())

    assert [change.call for change in pending.changes] == ["call-a", "call-b"]
    assert closed_by_call(pending) == [
        ("call-a", "choice_ended"),
        ("call-b", "choice_ended"),
        ("call-b", "choice_awaiting"),
    ]


def test_a_choice_sent_is_staged_with_the_call_confirming_it():
    loaded = PendingSelection(trip_id=TRIP_ID, proposal=1, rank=1, restatement_seq=2)
    pending = selection.Pending(selection.Held(loaded, "sendable"))
    pending.confirm(ANNA, "call-yes")

    assert closed_by_call(pending) == [("call-yes", "choice_sent")]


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
            state=eda.read_tolerantly(Customer, loaded),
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
    (first_run,) = scripted.tool_answers(requested[1], requested[0])
    assert first_run["outcome"] == "sent"  # the refused run sent: the race is the test's subject
    assert selections(talking) == []
    assert [(m["seq"], m["kind"], m.get("record_type")) for m in talking.messages(ANNA)] == [
        (1, "customer", None),
        (2, "record", "choice_awaiting"),
        (3, "run", None),
        (4, "agent", None),
        (5, "customer", None),
        (6, "record", "choice_ended"),
        (7, "record", "fact_received"),
        (8, "run", None),
        (9, "agent", None),
    ]
    assert again == NOTHING_HELD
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
    assert [e.data["seq"] for e in talking.broker.of_type(SENT)] == [2, 4, 6, 8]


# --- a selection naming no record of a choice awaiting


async def test_a_selection_naming_no_record_of_a_choice_awaiting_fails_its_turn(talking, trips):
    """A selection in the form of the build before the log's kinds, naming a row that is no
    record of a choice awaiting, is read by no turn: the turn loading it fails loudly, with no
    model call, nothing sent and no entry of its own. An earlier volume is started anew."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, "Hello.", "chat-1")
    customers = talking.journal.state_store
    customer, version = await customers.load(ANNA)
    stored = {**customer, "pending_selection": held(1, 1)}  # row 1: the customer's words
    await customers.commit(ANNA, stored, version, "earlier-build")
    requests = len(scripted.requests())

    await talking.say(ANNA, "Yes, please.", "chat-2")
    await talking.settled()

    ((failed, error),) = talking.broker.failed
    assert failed.id == received("chat-2")
    assert "no record of a choice awaiting" in str(error)
    assert len(scripted.requests()) == requests and selections(talking) == []
    assert [m["kind"] for m in talking.messages(ANNA)][2:] == ["customer"]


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
    (first_run,) = scripted.tool_answers(requested[1], requested[0])
    assert first_run["outcome"] == "sent"  # the refused run sent: the race is the test's subject
    assert broker.of_type(SELECTED) == []
    assert [(m["seq"], m["kind"], m.get("record_type")) for m in rows] == [
        (1, "customer", None),
        (2, "record", "choice_awaiting"),
        (3, "run", None),
        (4, "agent", None),
        (5, "customer", None),
        (6, "record", "choice_ended"),
        (7, "record", "fact_received"),
        (8, "run", None),
        (9, "agent", None),
    ]
    assert again == NOTHING_HELD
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


def change(reason: str, *operations: dict) -> dict:
    return call(
        "change_trip",
        trip_reference=REFERENCE,
        reason=reason,
        operations=list(operations),
        written_by=None,
    )


async def test_a_change_beside_a_restatement_tells_its_notes_in_its_answer_and_its_record(
    talking, trips
):
    """A `change_trip` call for an approved trip, removing item 2 and its budget and adding
    words, then the choice of an option: the tool's answer tells the parts leaving and the trip
    reopened, and the record of what was sent, after the model's words, shows them; the one
    change is marked once."""
    in_force = [budget(items(2), at_most=limit(900))]
    trips.add(ANNA, TRIP_ID, a_trip(status="approved", budgets=in_force))
    removed = change(
        "No first stay, and quiet.",
        {"remove": {"stay": 2}},
        {"remove": {"items_budget": [2]}},
        {"add": {"wish": "A quiet room."}},
    )
    said = f"Drop the first stay, a quiet room, and take option 1 of {FIRST}."
    first, _ = await turn(talking, said, "chat-1", removed, propose(1))

    stay_2, its_budget = first["content"]["removed"]
    assert (stay_2["stay"], its_budget["items_budget"]) == (2, [2])
    assert first["content"]["reopens_approved_trip"] is True
    assert last_restated(talking) == RESTATED_1
    assert (last_reply(talking), last_sent(talking)) == (MODEL_WORDS, ["trip_change"])
    assert "Leaving the trip" not in str(talking.messages(ANNA))
    record = talking.messages(ANNA)[-1]
    assert record["record_type"] == "request_sent"
    lines = record["content"].split("\n")
    assert {ALL["shown.removed"].of().text, ALL["shown.reopens"].of().text} <= set(lines)


async def test_a_suggestion_taken_on_an_approved_trip_is_marked_and_its_answer_tells_it(
    talking, trips
):
    choices = proposal(1, (OPTION_1, OPTION_2), suggestions=[SUGGESTED])
    trips.add(ANNA, TRIP_ID, trip_read(status="approved", proposals=[choices]))
    taken = call("take_suggestion", trip_reference=REFERENCE, suggestion=1)
    said = f"The later stay, and take option 1 of {FIRST}."
    answer, _ = await turn(talking, said, "chat-1", taken, propose(1))

    assert answer["content"]["reopens_approved_trip"] is True
    assert last_restated(talking) == RESTATED_1
    assert last_sent(talking) == ["suggestion_taken"]


TAKE = call("take_suggestion", trip_reference=REFERENCE, suggestion=1)
QUIET = change("Quiet.", {"add": {"wish": "A quiet room."}})
LATER = change("Later.", {"add": {"wish": "Flights after ten."}})
NO_LATER_STAY = change("No later stay.", {"remove": {"stay": 3}})
NO_LATER_STAY_QUIET = change(
    "No later stay, quiet.", {"remove": {"stay": 3}}, {"add": {"wish": "A quiet room."}}
)


@pytest.mark.parametrize(
    "calls, marked, not_sent",
    [
        ([TAKE, QUIET], "suggestion_taken", [{"part": "wishes"}]),
        (
            [TAKE, NO_LATER_STAY_QUIET],
            "suggestion_taken",
            [{"part": "changes"}, {"part": "wishes"}],
        ),
        # Changes asked beside the suggestion, with no words
        (
            [TAKE, NO_LATER_STAY],
            "suggestion_taken",
            [{"part": "changes"}],
        ),
        ([QUIET, TAKE], "trip_change", [{"part": "suggestion", "suggestion": 1}]),
        # The part not sent is carried by a second change of the trip
        (
            [QUIET, TAKE, LATER],
            "trip_change",
            [{"part": "suggestion", "suggestion": 1}],
        ),
    ],
    ids=["words", "words and changes", "changes alone", "a suggestion", "a second change after"],
)
async def test_the_part_of_a_change_not_sent_is_told_in_its_tools_answer(
    talking, trips, calls, marked, not_sent
):
    """A second call for a trip with its change staged in the turn already sends nothing, but a
    later `change_trip` correcting a change of `change_trip`: the tool's answer tells the model
    the part not sent, the one change is marked once, and no text of code's tells the part."""
    choices = proposal(1, (OPTION_1, OPTION_2), suggestions=[SUGGESTED])
    trips.add(ANNA, TRIP_ID, trip_read(proposals=[choices]))
    said = f"Change my trip, and take option 1 of {FIRST}."
    answers = await turn(talking, said, "chat-1", *calls, propose(1))

    (refused,) = [answer for answer in answers if answer.get("staged") == "nothing"]
    assert refused["not_sent"] == not_sent
    assert len(talking.broker.of_type("booking.TripChangeRequested")) == 1
    assert last_restated(talking) == RESTATED_1
    assert last_sent(talking) == [marked]


REJECT = call("reject_proposal", proposal_reference=FIRST, reason="Too early.")


@pytest.mark.parametrize(
    "calls, marked",
    [
        ([LATER, REJECT], "trip_change"),
        ([REJECT, LATER], "proposal_rejection"),
        ([REJECT, NO_LATER_STAY], "proposal_rejection"),
        ([REJECT, NO_LATER_STAY_QUIET], "proposal_rejection"),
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

    assert refused["staged"] == "nothing"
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
    item = records.sent_item(request_staged, fields[1], "event-1")
    assert (item.desk, item.request, item.reference) == fields
    assert (item.event_type, item.event_id) == (
        f"{type(request_staged).__module__.rsplit('.', 1)[1]}.{type(request_staged).__name__}",
        "event-1",
    )


def test_every_kind_of_request_produced_by_the_front_desk_has_a_marker_or_a_record():
    """The requests declared by the app's activator, its own events of the conversation and
    `Nothing` left out, are the kinds marked by a `sent` item, and the selection, told by its
    record."""
    from agentic_eda.contracts import Nothing
    from front_desk import app as served
    from travel_agency.events.customer import (
        ChatFrontDeskSent,
        MessageReceived,
        SmsFrontDeskSent,
    )

    own = {MessageReceived, ChatFrontDeskSent, SmsFrontDeskSent, Nothing}
    requests = set(served.activator._produced) - own
    marked = {type(request) for request, _ in KINDS_MARKED}
    assert requests == marked | {OptionSelectionRequested}
    chosen = OptionSelectionRequested(trip_id=TRIP_ID, customer_id=ANNA, proposal=1, rank=2)
    with pytest.raises(TypeError):
        records.sent_item(chosen, "trip_change", "event-1")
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

    assert answer == {
        "cause": "no_such_proposal",
        "error": f"No proposal of this customer has the reference {named}.",
    }
    assert await pending(talking) is None
    assert last_reply(talking) == MODEL_WORDS
    assert selections(talking) == []


def test_an_option_missing_from_a_proposal_raises_naming_it_in_fields():
    """The error carries the proposal's reference, the rank named and the ranks held, and the
    tool fills the sentence from them."""
    with pytest.raises(selection.NoOption) as missing:
        selection.chosen(a_trip(), 1, 3)

    assert isinstance(missing.value, LookupError)
    assert (missing.value.proposal, missing.value.rank, missing.value.ranks) == (FIRST, 3, [1, 2])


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
            kind="record",
            record_type="fact_received",
            event_type="support.SupportTicketResolved",
            event_id="event-of-a-ticket",
            desk="support_desk",
            parts=[{"text": "Support answered your request."}],
        )

    refused = committed_meanwhile(
        monkeypatch, talking.journal, received("chat-1"), notification_told
    )
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1), runs=2)

    assert refused == [received("chat-1")]
    told, restatement, made, words = talking.messages(ANNA)[1:]
    assert (told["seq"], restatement["seq"], made["seq"], words["seq"]) == (2, 3, 4, 5)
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
        scripted.says("Which option would you like?", last_contains=['"nothing_held"']),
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
    restated = selection.Restated(TRIP_ID, 1, chosen.rank, chosen, at, call="call-1")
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
    return joined(notifications.told(fact, FORMS["chat"])).splitlines()


def test_the_restatement_tells_each_pick_under_its_items_number_as_the_notification_does():
    text = restated_text(OPTION_2)

    option_lines = told_lines(OPTION_1, OPTION_2)[-len(option_text(OPTION_2).splitlines()) :]
    assert option_lines[:3] == ["Option 2: 1,280.00 USD.", B, '  "Most flexible"']
    assert "\n".join(option_lines) in text
    for pick in OPTION_2.picks:
        assert f"  - item {pick.item}: " in text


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
