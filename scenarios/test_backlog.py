"""Phase `backlog` of the gate: messages published while the Front Desk is stopped.

The gate's shell stops `front-desk` after David's trip is proposed, and starts it again once the
messages are published, so every message of the backlog is stored before the first is handled.
David's "take option 2" and his "yes" are two such messages: one turn, run by the first one's
activation, answers both in one reply, and the second one's activation answers nothing. A choice
set in a turn waits for the customer's next message, so the "yes" of the same turn confirms
nothing, and the choice awaits. Anna's 25 messages are answered by one turn in one reply, its
request holding all of them.

The scripted rules are loaded while the Front Desk is stopped, since it answers the backlog as
soon as it runs. On a real model, the checks of the scripted answers and of the scripted model's
record are passed over (`scripted_only`).
"""

import json
from pathlib import Path

import pytest
from conftest import ANNA_ID, DAVID_ID
from records import events, exchange, messages_of, of_trip, one, receipts, words
from trips import Lisbon, opened, two_options

from gate_support.scripted import (
    FRONT_DESK,
    REPLY,
    also,
    answered,
    on_message,
    opening,
    planner,
    replies,
    says,
    script,
    scripted_only,
    turns_of,
    unanswered,
)
from travel_agency import event_types as types

LEFT_FOR_THE_NEXT_PHASE = Path("/state/backlog.json")
NOTES = 25  # Anna's messages of the backlog
PROPOSED = '"proposed_in_this_turn"'  # confirm_selection's outcome, after a choice of the turn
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
            # One turn answers the choice and the yes: the option set, and the yes read too.
            {
                "model": FRONT_DESK,
                "answer": {
                    "tool_calls": [
                        {
                            "name": "propose_selection",
                            "arguments": {"proposal_reference": f"{ref}-1", "rank": 2},
                        },
                        {"name": "confirm_selection", "arguments": {}},
                    ]
                },
                **opening(YES),
                "times": None,
            },  # fmt: skip
            says(FRONT_DESK, NOT_CONFIRMED, last_contains=[PROPOSED], times=None),
            says(FRONT_DESK, REPLY, **opening(f"of {NOTES}, to keep in mind"), times=None),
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
def test_take_option_2_and_yes_published_before_the_start_get_one_turn_and_one_reply(david):
    trip = left()
    ref, posted = trip["ref"], trip["posted"]
    received, reply = answered_once(posted["chosen"], chosen(ref))
    sent = types.CHAT_FRONT_DESK_SENT
    restatement = one(sent, "the restatement", causationid=received["id"], data={"kind": "record"})
    received_yes = one(types.CHAT_CUSTOMER_RECEIVED, YES, causationid=posted["yes"])
    also([on_message("Thank you, I will read it first.", reply="You are welcome.")])
    exchange(david, "Thank you, I will read it first.")

    # Both stored before the first was handled; one turn answered both, after them.
    seqs = [e["data"]["seq"] for e in (received, received_yes, restatement, reply)]
    assert seqs[1] == seqs[0] + 1 and seqs[2] > seqs[1] and seqs[3] > seqs[2]
    assert events(sent, causationid=received_yes["id"]) == []  # the yes's activation: nothing
    stored = {m["seq"]: m for m, _ in messages_of(DAVID_ID)}
    assert f"option 2 of proposal {ref}-1" in stored[seqs[2]]["content"]
    # The turn's rows and events take the activating message's correlation id, and its words
    # name the two messages answered.
    assert stored[seqs[3]]["correlation_id"] == posted["chosen"]
    assert stored[seqs[3]]["answers"] == seqs[:2]
    assert {e["correlationid"] for e in events(sent, causationid=received["id"])} == {
        posted["chosen"]
    }
    # The choice set in the turn waits for the next message: the yes of the same turn confirms
    # nothing, and nothing is sent; the choice awaits.
    assert of_trip(trip["trip_id"], types.OPTION_SELECTION_REQUESTED) == []
    assert stored[seqs[2]]["record_type"] == "choice_awaiting"
    check_the_turn_as_scripted(ref, stored[seqs[3]])


@scripted_only
def check_the_turn_as_scripted(ref: str, words_row: dict) -> None:
    """The one turn on the scripted model's record, opened by the yes, the later message, with
    the choice before it; confirm_selection's answer naming the choice awaiting; and the turn's
    words as scripted."""
    (first,) = turns_of(YES)
    assert chosen(ref) in str(first["messages"]) and len(turns_of(chosen(ref))) == 0
    (why,) = [r for r in answered(FRONT_DESK) if PROPOSED in r["last_message"]]
    assert f'"awaiting":{{"proposal":"{ref}-1","rank":2}}' in why["last_message"]
    assert words_row["content"] == NOT_CONFIRMED
    assert unanswered() == []


@pytest.mark.backlog_answered
def test_25_messages_stored_before_the_start_get_one_turn_and_one_reply(anna):
    posted = left()["posted"]["notes"]
    received, reply = answered_once(posted[0], note(1))
    also([on_message("That is all of my notes.", reply="Thank you, all noted.")])
    exchange(anna, "That is all of my notes.")

    later = [one(types.CHAT_CUSTOMER_RECEIVED, note(n), causationid=each)
             for n, each in enumerate(posted[1:], 2)]  # fmt: skip
    sent = types.CHAT_FRONT_DESK_SENT
    assert all(events(sent, causationid=each["id"]) == [] for each in later)
    seqs = [received["data"]["seq"]] + [each["data"]["seq"] for each in later]
    assert seqs == list(range(seqs[0], seqs[0] + NOTES))  # stored in order, before the reply
    assert reply["data"]["seq"] > seqs[-1]
    for each in posted:
        assert len(receipts(each)) == 1
    stored = {m["seq"]: m for m, _ in messages_of(ANNA_ID)}
    assert [stored[seq]["content"] for seq in seqs] == [note(n) for n in range(1, NOTES + 1)]
    assert stored[reply["data"]["seq"]]["answers"] == seqs
    check_the_backlogs_request_as_scripted()


@scripted_only
def check_the_backlogs_request_as_scripted() -> None:
    """The one turn's request on the scripted model's record holds every message of the backlog,
    the last one last."""
    (first,) = turns_of(note(NOTES))
    held = [str(m.get("content")) for m in first["messages"] if m.get("role") == "user"]
    assert held[-NOTES:] == [note(n) for n in range(1, NOTES + 1)]
    assert unanswered() == []
