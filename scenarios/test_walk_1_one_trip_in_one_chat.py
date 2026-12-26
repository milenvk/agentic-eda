"""Walk 1 of design 07: one trip in one chat, from Anna's first message to the approval.

Anna writes in the web chat through the chat channel's routes; the Front Desk, the Booking agent
and the Planner run on the scripted model, and the simulators are real. Anna's words hold a wish,
so the scoping turn reads it; her new words about the flight run the merge turn, which adds a
wish; two proposals are live when she writes "option 2" with no reference, so the model asks
which one; she names the first, the option is restated, and her "yes" passes it on. The first
proposal's options name the first fare of the first alternative of each item's plan, then of the
second, so each plan needs two alternatives or more, a premise read on the trips of 104 days by
`test_the_walks_amounts.py`; the second proposal names the first alternatives' fares again.
On a real model, the checks of the scripted answers are passed over (`scripted_only`).
"""

import pytest
import records
from conftest import ANNA_ID
from records import events, exchange, lanes, messages_of, of_trip, told
from walks import ANNA, Walk1

from gate_support import days
from gate_support.scripted import (
    FRONT_DESK,
    answered,
    also,
    booking_turns,
    merging,
    on_message,
    option,
    planner,
    presenting,
    replies,
    script,
    scoping,
    scripted_only,
    unanswered,
    wish,
)
from travel_agency import event_types as types

pytestmark = pytest.mark.walks

CHANGE = "Could I have a morning flight out instead?"
STILL_VALID = "Is the first offer still valid?"
BOOK_FIRST = "Book the first one, option 2."
YES = "Yes, that is the one."


def test_one_trip_in_one_chat_from_the_first_message_to_the_approval(anna):
    walk = Walk1(days.first_day())
    script(
        replies()
        + [on_message(walk.request, "request_trip", **walk.request_trip)]
        + planner()
        + [
            scoping(wish("A hotel near the river", 2, by=[ANNA], items=2)),
            presenting(option(["1-01a", "2-01a"], "first"), option(["1-02a", "2-02a"], "second")),
        ]
    )

    # Steps 1 to 9: the request, the trip opened, the first proposal told.
    opened = exchange(anna, walk.request, types.TRIP_CREATED, types.PROPOSAL_READY)
    created, first = opened.fact(types.TRIP_CREATED), opened.fact(types.PROPOSAL_READY)
    trip_id, ref = created["data"]["trip_id"], created["data"]["trip_reference"]
    (requested,) = events(types.TRIP_REQUESTED, correlationid=opened.posted)
    assert requested["partitionkey"] == str(ANNA_ID)  # no trip yet: ordered by the customer
    assert created["causationid"] == requested["id"]
    assert created["partitionkey"] == str(trip_id)
    # One plan request an item, caused by the request and published with the trip.
    planned = of_trip(trip_id, types.PLAN_REQUESTED)
    assert sorted(e["partitionkey"] for e in planned) == lanes(trip_id, 1, 2)
    assert {e["causationid"] for e in planned} == {requested["id"]}
    assert first["data"]["proposal_reference"] == f"{ref}-1"

    # Step 10: new words about the flight, merged into the list; one item planned again.
    also(
        [
            on_message(
                CHANGE,
                "change_trip",
                trip_reference=ref,
                reason="Anna asks for a morning flight out",
                operations=[{"add": {"wish": CHANGE}}],
                written_by="Anna",
            ),
            merging(CHANGE, added=[wish("A morning flight out", 1, by=[ANNA], items=2)]),
            presenting(option(["1-01a", "2-01a"], "first")),
        ]
    )
    changed = exchange(anna, CHANGE, types.PROPOSAL_READY)
    (change,) = events(types.TRIP_CHANGE_REQUESTED, correlationid=changed.posted)
    (trip_changed,) = of_trip(trip_id, types.TRIP_CHANGED)
    assert trip_changed["data"]["requirements_revision"] == 2
    assert changed.fact(types.PROPOSAL_READY)["data"]["proposal_reference"] == f"{ref}-2"
    check_the_change_as_scripted(trip_id, change)

    # Step 11: the trip read from TripsView in the turn, with no event.
    also([on_message(STILL_VALID, "get_trip", trip_reference=ref)])
    exchange(anna, STILL_VALID)
    check_the_read_as_scripted(ref)

    # Step 12: two proposals are live and none is named, so the model asks, and nothing is sent.
    asked = f"Which proposal do you mean, {ref}-1 or {ref}-2?"
    also([on_message(BOOK_FIRST, reply=asked)])
    exchange(anna, BOOK_FIRST)

    # Steps 13 and 14: the option restated by code, then confirmed in a message of its own.
    chosen = f"{ref}-1, option 2."
    also(
        [
            on_message(chosen, "propose_selection", proposal_reference=f"{ref}-1", rank=2),
            on_message(YES, "confirm_selection"),
        ]
    )
    restated = exchange(anna, chosen)
    with anna.socket() as socket:
        confirmed = exchange(anna, YES, types.ITINERARY_APPROVED)
        approval = confirmed.fact(types.ITINERARY_APPROVED)
        # Anna's own message, the turn's entries and the approval reach the socket as frames of
        # the fields of the rows written by the Front Desk: the customer's words, the record of
        # the choice sent, the model's words, and the record of the fact.
        yes_seq = confirmed.received["data"]["seq"]
        wanted = {yes_seq} | {e["data"]["seq"] for e in confirmed.records()}
        wanted |= {confirmed.reply["data"]["seq"], told(approval)["data"]["seq"]}
        arrived = []
        while not wanted <= {frame["seq"] for frame in arrived}:
            frame = socket.frame(seconds=30)
            if "seq" in frame:
                arrived.append(frame)

    # What a test checks.
    (selection,) = of_trip(trip_id, types.OPTION_SELECTION_REQUESTED)
    assert selection["correlationid"] == confirmed.posted  # sent by the confirming message alone
    assert (selection["data"]["proposal"], selection["data"]["rank"]) == (1, 2)
    assert [e["data"]["proposal"] for e in of_trip(trip_id, types.PROPOSAL_READY)] == [1, 2]
    (approved,) = of_trip(trip_id, types.ITINERARY_APPROVED)
    assert approved["data"]["proposal"] == 1 and approved["data"]["rank"] == 2
    assert approved["data"]["requirements_revision"] == 1  # revision 1 back in force
    assert len(events(types.TRIP_REQUESTED, data={"customer_id": ANNA_ID})) >= 1
    assert len(events(types.TRIP_REQUESTED, correlationid=opened.posted)) == 1
    assert len(of_trip(trip_id, types.TRIP_CREATED)) == 1
    # Each of Anna's messages is stored before its turn runs: the turn answers the event of the
    # message stored, and its reply comes after it.
    stored = {m["seq"]: m for m in anna.messages(last=200)}
    for each in (opened, changed, restated, confirmed):
        seq = each.received["data"]["seq"]
        assert (stored[seq]["kind"], stored[seq]["text"]) == ("customer", each.text)
        assert each.reply["data"]["seq"] > seq
    # The entries through the chat channel: the trip told by its reference in a record, the
    # option restated by code in a record, the request sent marked by the fields of the turn's
    # words, and the frames of the socket as the route holds them, with no event.
    assert stored[told(created)["data"]["seq"]]["kind"] == "record"
    assert ref in stored[told(created)["data"]["seq"]]["text"]
    (restatement,) = restated.records()
    assert stored[restatement["data"]["seq"]]["kind"] == "record"
    assert f"{ref}-1" in stored[restatement["data"]["seq"]]["text"]
    request_words = stored[opened.reply["data"]["seq"]]
    assert request_words["kind"] == "agent"
    assert request_words["sent"] == [{"desk": "booking_desk", "request": "new_trip"}]
    assert stored[changed.reply["data"]["seq"]]["sent"] == [
        {"desk": "booking_desk", "request": "trip_change", "reference": ref}
    ]
    # The message is posted on the route, so its one frame names no `client_msg_id`.
    said = [frame for frame in arrived if frame["kind"] == "customer"]
    assert said == [{"seq": yes_seq, "kind": "customer", "text": YES}]
    entries = sorted((f for f in arrived if f["kind"] != "customer"), key=lambda f: f["seq"])
    assert [frame["kind"] for frame in entries] == ["record", "agent", "record"]
    # The rows as the Front Desk stored them: the restatement a record of the choice awaiting,
    # and the choice passed on a record naming the request published.
    rows = {m["seq"]: m for m, _ in messages_of(ANNA_ID)}
    assert rows[restatement["data"]["seq"]]["record_type"] == "choice_awaiting"
    (chosen,) = confirmed.records()
    assert rows[chosen["data"]["seq"]]["event_id"] == selection["id"]
    assert rows[chosen["data"]["seq"]]["awaiting_seq"] == restatement["data"]["seq"]
    assert not any(row.get("record_type") == "choice_ended" for row in rows.values())
    assert all(stored[frame["seq"]] == frame for frame in arrived)
    assert not any("event" in key for entry in stored.values() for key in entry)
    assert not any("event" in str(frame) for frame in arrived)
    check_the_wishes_and_the_turns_as_scripted(created, trip_changed)


@scripted_only
def check_the_change_as_scripted(trip_id: int, change: dict) -> None:
    """Step 10 as the scripted answers make it: the change as sent, Anna's new words as said, no
    wish withdrawn, written by her party; the merged wish applied to the flights alone, planned
    again."""
    sent = change["data"]
    assert (sent["preferences"], sent["withdrawn_wishes"], sent["written_by"]) == (CHANGE, [], ANNA)
    replanned = of_trip(trip_id, types.PLAN_REQUESTED, caused_by=change)
    assert [e["partitionkey"] for e in replanned] == lanes(trip_id, 1)


@scripted_only
def check_the_read_as_scripted(ref: str) -> None:
    """Step 11 on the scripted model's record: the trip read in the turn names both proposals."""
    (read,) = [r for r in answered(FRONT_DESK) if '"requirements_revision"' in r["last_message"]]
    assert f"{ref}-1" in read["last_message"] and f"{ref}-2" in read["last_message"]


@scripted_only
def check_the_wishes_and_the_turns_as_scripted(created: dict, trip_changed: dict) -> None:
    """The lists of wishes as the scripted turns read them, from the audit record, and Booking's
    model turns, one request a turn, with an answer for every request."""
    assert [(w["id"], w["asked_by"], w["words"]) for w in created["data"]["wishes"]] == [
        ("w1", [ANNA], "A hotel near the river")
    ]
    assert [(w["id"], w["words"]) for w in trip_changed["data"]["wishes"]] == [
        ("w1", "A hotel near the river"),
        ("w2", "A morning flight out"),
    ]
    assert booking_turns() == ["scope", "propose", "merge", "propose"]
    assert unanswered() == []


def test_a_planning_event_with_no_subject_fails_the_selection_by_trip(monkeypatch):
    """A planning event names its trip by its `subject` alone, so a record holding one with no
    subject is an error naming the attribute, never an event of no trip."""
    unnamed = {"id": "r1", "type": types.PLAN_REQUESTED, "data": {}}
    monkeypatch.setattr(records, "audit_record", lambda: [unnamed])

    with pytest.raises(KeyError, match="subject"):
        of_trip(7, types.PLAN_REQUESTED)
