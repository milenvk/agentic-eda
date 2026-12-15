"""Phase `backlog` of the gate: messages published while the Front Desk is stopped.

The gate's shell stops `front-desk` after David's trip is proposed, and starts it again once the
messages are published, so every message of the backlog is stored before the first is handled.
David's "take option 2" and his "yes" are two such messages: each gets one turn and one reply, the
first turn's request does not hold the second, and the "yes", stored before the record of the
choice awaiting, confirms nothing, and its turn ends the choice in a record. Anna's 25 messages
each get a turn and a reply, and the first turn's request holds its own message, however many
messages are stored after it.

The scripted rules are loaded while the Front Desk is stopped, since it answers the backlog as
soon as it runs.
"""

import json
from pathlib import Path

import pytest
from conftest import ANNA_ID, DAVID_ID
from records import exchange, messages_of, of_trip, one, receipts, words
from scripted import (
    FRONT_DESK,
    REPLY,
    also,
    answered,
    on_message,
    planner,
    replies,
    says,
    script,
    turns_of,
    unanswered,
)
from trips import Lisbon, opened, two_options

from travel_agency import event_types as types

LEFT_FOR_THE_NEXT_PHASE = Path("/state/backlog.json")
NOTES = 25  # Anna's messages of the backlog
CONFIRMS_NOTHING = "confirms nothing"  # in confirm_selection's answer, for a message too early
NOT_CONFIRMED = "Please read the option restated above, and answer it in a new message."


def note(n: int) -> str:
    return f"Note {n} of {NOTES}, to keep in mind for my next trip."


def chosen(ref: str) -> str:
    return f"Take option 2 of {ref}-1, please."


YES = "Yes, go ahead with it."


def left() -> dict:
    return json.loads(LEFT_FOR_THE_NEXT_PHASE.read_text())


@pytest.mark.backlog_opened
def test_davids_trip_is_proposed_before_the_front_desk_stops(david):
    script(replies() + planner())
    created = opened(david, Lisbon("David", week=7), two_options()).fact(types.TRIP_CREATED)
    trip = {"trip_id": created["data"]["trip_id"], "ref": created["data"]["trip_reference"]}
    LEFT_FOR_THE_NEXT_PHASE.write_text(json.dumps(trip))


@pytest.mark.backlog_published
def test_the_messages_are_published_while_the_front_desk_is_stopped(anna, david):
    trip = left()
    ref = trip["ref"]
    script(
        replies()
        + [
            on_message(chosen(ref), "propose_selection", proposal_reference=f"{ref}-1", rank=2),
            on_message(YES, "confirm_selection"),
            says(FRONT_DESK, NOT_CONFIRMED, last_contains=[CONFIRMS_NOTHING], times=None),
            says(FRONT_DESK, REPLY, last_contains=[f"of {NOTES}, to keep in mind"], times=None),
        ]
    )
    posted = {"chosen": david.post(chosen(ref)), "yes": david.post(YES)}
    posted["notes"] = [anna.post(note(n)) for n in range(1, NOTES + 1)]
    LEFT_FOR_THE_NEXT_PHASE.write_text(json.dumps({**trip, "posted": posted}))


def answered_once(posted: str, text: str) -> tuple[dict, dict]:
    """The message stored, and the one entry of its turn's words, waited for."""
    received = one(types.CHAT_CUSTOMER_RECEIVED, text, causationid=posted)
    return received, words(received, f"the words answering {text!r}")


@pytest.mark.backlog_answered
def test_take_option_2_and_yes_published_before_the_start_get_a_turn_and_a_reply_each(david):
    trip = left()
    ref, posted = trip["ref"], trip["posted"]
    received, _ = answered_once(posted["chosen"], chosen(ref))
    sent = types.CHAT_FRONT_DESK_SENT
    restatement = one(sent, "the restatement", causationid=received["id"], data={"kind": "record"})
    received_yes, reply = answered_once(posted["yes"], YES)
    also([on_message("Thank you, I will read it first.", reply="You are welcome.")])
    exchange(david, "Thank you, I will read it first.")

    # Both stored before the first was handled: the "yes" next to the choice, and the
    # restatement after both.
    seqs = [e["data"]["seq"] for e in (received, received_yes, restatement, reply)]
    assert seqs[1] == seqs[0] + 1 and seqs[2] > seqs[1] and seqs[3] > seqs[2]
    stored = {m["seq"]: m for m, _ in messages_of(DAVID_ID)}
    assert f"option 2 of proposal {ref}-1" in stored[seqs[2]]["content"]
    # One turn each, and the first turn's request does not hold the second message.
    (first,) = turns_of(chosen(ref))
    assert len(turns_of(YES)) == 1
    assert not any(YES in str(m.get("content")) for m in first["messages"])
    # The "yes" was stored before the record of the choice awaiting: it confirms nothing, and
    # nothing is sent. Its turn's words end the choice, told in a record just before them.
    assert of_trip(trip["trip_id"], types.OPTION_SELECTION_REQUESTED) == []
    (why,) = [r for r in answered(FRONT_DESK) if CONFIRMS_NOTHING in r["last_message"]]
    assert "was sent before the restatement" in why["last_message"]
    assert stored[seqs[3]]["content"] == NOT_CONFIRMED
    ending = one(sent, "the choice ended", causationid=received_yes["id"], data={"kind": "record"})
    assert ending["data"]["seq"] == seqs[3] - 1
    row = stored[ending["data"]["seq"]]
    assert (row["record_type"], row["cause"], row["awaiting_seq"]) == (
        "choice_ended",
        "later_entry",
        seqs[2],
    )
    assert unanswered() == []


@pytest.mark.backlog_answered
def test_25_messages_stored_before_the_start_get_a_turn_and_a_reply_each(anna):
    posted = left()["posted"]["notes"]
    answers = [answered_once(each, note(n)) for n, each in enumerate(posted, 1)]
    also([on_message("That is all of my notes.", reply="Thank you, all noted.")])
    exchange(anna, "That is all of my notes.")

    seqs = [received["data"]["seq"] for received, _ in answers]
    assert seqs == list(range(seqs[0], seqs[0] + NOTES))  # stored in order, before any reply
    assert min(reply["data"]["seq"] for _, reply in answers) > seqs[-1]
    for n, each in enumerate(posted, 1):
        assert len(receipts(each)) == 1
        assert len(turns_of(note(n))) == 1
    # The first turn's request holds its own message, the last one of the request, and none of
    # the 24 stored after it.
    (first,) = turns_of(note(1))
    held = [str(m.get("content")) for m in first["messages"]]
    assert held[-1] == note(1)
    assert not any(note(n) in text for n in range(2, NOTES + 1) for text in held)
    stored = {m["seq"]: m for m, _ in messages_of(ANNA_ID)}
    assert [stored[seq]["content"] for seq in seqs] == [note(n) for n in range(1, NOTES + 1)]
    assert unanswered() == []
