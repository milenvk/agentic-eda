"""The form of a channel, read by the Front Desk before it writes (design 06, Channel forms):

- on the chat's form, the text of a record of every type is the one stored in
  `records_on_chat.json`, byte for byte;
- in brief, each option of a proposal is told with no rationale, no pick (and nothing said of
  one) and no validity of its prices, and every other fact is told as in full;
- the record of a choice awaiting ends in a part of its own, `ask`, in every form of record
  before it, and no other record holds one.
"""

import json
import pathlib
import typing
from datetime import UTC, datetime

import pytest
from facts import (
    ANNA,
    DAVID,
    TRIP_ID,
    clarification_requested,
    everything,
    given_up,
    itinerary_approved,
    moved,
    option,
    passed,
    proposal_ready,
    stay_pick,
    suggestion,
    suggestion_pack_ready,
    support_ticket_resolved,
    the_picks,
    trip_action_refused,
    trip_created,
    trip_request_rejected,
    varied_picks,
    wish,
)
from front_desk import notifications, records, selection, shown
from front_desk.customer import PendingSelection
from front_desk.messages import RecordType
from test_records import every_request, request_record
from travel_agency.events.booking import ProposalReady
from travel_agency.events.customer import FORMS

AT = datetime(2027, 2, 1, tzinfo=UTC)
AFTER_THE_PRICES = datetime(2027, 2, 4, tzinfo=UTC)

QUIET = given_up(wish("w1", "a quiet hotel", by=[ANNA, DAVID]), David=DAVID)
RICH = option(1, the_picks(), broken=[passed(everything(), 1000, 90)], gives_up=[QUIET])
VARIED = option(2, varied_picks(), label="Most flexible", rationale="Free cancellation.")
# An option ending in a wish not met: no limit passed, and no price held.
NOT_QUOTED = option(3, [stay_pick(2, 10, 14, "Hotel Alfama", 480, quoted=False)], gives_up=[QUIET])
SUGGESTED = [suggestion("Stay 3 a day later", "Item 3 a day later.", moved(1, 3))]

FACTS = {
    "trip created, no wish": trip_created(),
    "trip created, wishes": trip_created(
        wish("w1", "a quiet room", items=[2], strength="must"), wish("w2", "no early starts")
    ),
    "trip request rejected": trip_request_rejected(),
    "proposal": proposal_ready([RICH, VARIED, NOT_QUOTED]),
    "proposal, suggestions": proposal_ready([RICH, VARIED], SUGGESTED),
    "question": clarification_requested(),
    "question, suggestions": clarification_requested(SUGGESTED),
    "approved": itinerary_approved(),
    "refused": trip_action_refused(),
    "ideas": suggestion_pack_ready(),
    "no ideas": suggestion_pack_ready(found=False),
    "support": support_ticket_resolved(),
}


def restated(chosen, at: datetime = AT) -> selection.Restated:
    return selection.Restated(TRIP_ID, 1, chosen.rank, chosen, at, call="call-1")


def told(fact, channel: str = "chat") -> dict:
    return records.fact_received(fact, "event-1", FORMS[channel])


def records_on_chat() -> dict[str, dict]:
    """A record of every type, by a name of its own: each fact, and each ending of a choice."""
    held = PendingSelection(trip_id=TRIP_ID, proposal=1, rank=3, restatement_seq=5)
    new_trip, change = every_request()
    return {
        **{name: told(fact) for name, fact in FACTS.items()},
        "choice awaiting, after a line of code's": records.choice_awaiting(restated(RICH)),
        "choice awaiting, after a wish not met": records.choice_awaiting(restated(NOT_QUOTED)),
        "choice awaiting, prices expired": records.choice_awaiting(
            restated(RICH, AFTER_THE_PRICES)
        ),
        "choice sent": records.choice_sent(held, "event-1", 5),
        "choice ended by a later entry": records.choice_ended(held, 5, None),
        "choice ended by another": records.choice_ended(held, 5, restated(RICH)),
        "choice ended by the same": records.choice_ended(restated(RICH), None, restated(RICH)),
        "turn failed, one message": records.turn_failed([2]),
        "turn failed, several messages": records.turn_failed([2, 3]),
        "new trip sent": request_record(new_trip),
        "change sent": request_record(change),
        "suggestion taken, reopening": records.request_sent(
            shown.parts("suggestion_taken", {"reopens_approved_trip": True}, TRIP_ID), TRIP_ID
        ),
    }


ON_CHAT = json.loads(pathlib.Path(__file__).with_name("records_on_chat.json").read_text())


@pytest.mark.parametrize("name", ON_CHAT)
def test_a_record_on_the_chats_form_is_the_stored_one_byte_for_byte(name):
    assert records_on_chat()[name]["content"] == ON_CHAT[name]


def test_the_stored_records_hold_every_type_and_every_fact():
    written = records_on_chat()
    assert set(written) == set(ON_CHAT)
    assert {each["record_type"] for each in written.values()} == set(typing.get_args(RecordType))
    assert {type(fact) for fact in FACTS.values()} == set(notifications.DESKS)


# --- a proposal in brief

BRIEF = """\
Proposal 79K4LU-1 is ready, with 3 options.

Option 1: 1,490.00 USD.
From the booking desk:
  "Lowest price"
  Wishes not met by this option:
  \N{CROSS MARK} a quiet hotel (for David)
  Over the soft highest total of 1,000.00 USD on the whole trip, by 90.00 USD.

Option 2: 1,280.00 USD.
From the booking desk:
  "Most flexible"

Option 3: 480.00 USD.
From the booking desk:
  "Lowest price"
  Wishes not met by this option:
  \N{CROSS MARK} a quiet hotel (for David)

From the booking desk:
Suggestions:
1.
  "Stay 3 a day later"
  "Item 3 a day later.\""""


def test_a_proposal_in_brief_leaves_out_each_options_rationale_picks_and_validity_alone():
    """The option's number, total, label, wishes not met and limits passed stay, and so do the
    suggestions, in full."""
    fact = proposal_ready([RICH, VARIED, NOT_QUOTED], SUGGESTED)
    assert told(fact, "sms")["content"] == BRIEF


@pytest.mark.parametrize(
    "name", [name for name, fact in FACTS.items() if not isinstance(fact, ProposalReady)]
)
def test_every_other_fact_is_told_in_brief_as_in_full(name):
    assert told(FACTS[name], "sms") == told(FACTS[name], "chat")


def test_the_form_of_a_record_is_read_from_its_field_and_from_no_channel():
    """The SMS form with its records in full writes the chat's record."""
    full = FORMS["sms"].model_copy(update={"records": "full"})
    fact = FACTS["proposal"]
    assert records.fact_received(fact, "event-1", full) == told(fact, "chat")
    assert told(fact, "sms") != told(fact, "chat")


# --- the ask


def test_the_record_of_a_choice_awaiting_alone_asks_in_a_last_part_of_its_own():
    for name, record in records_on_chat().items():
        asked = [part.ask for part in record["parts"]]
        if record["record_type"] == "choice_awaiting":
            assert asked == [*[None] * (len(asked) - 1), "confirm_choice"], name
            assert record["parts"][-1].text == records.CONFIRMING
        else:
            assert set(asked) == {None}, name


def test_a_line_after_an_ask_is_no_part_of_it():
    """Code's lines following each other are one part, and an ask is joined to none of them, on
    either side."""
    writing = notifications.Told("booking_desk").line("Before.").ask("Yes?", "confirm_choice")
    parts = writing.line("After.").parts
    assert [(p.text, p.ask) for p in parts] == [
        ("Before.", None),
        ("Yes?", "confirm_choice"),
        ("After.", None),
    ]
