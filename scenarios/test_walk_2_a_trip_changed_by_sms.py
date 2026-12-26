"""The first half of Walk 2 of design 07, on Chapter 4's two channels: a trip opened in the web
chat and changed by SMS.

Anna's trip is proposed in the chat. A text of a number of no customer is answered at the webhook
and leaves no event and no row. Then Anna texts to leave a day later: her text is stored and
answered in the same conversation, the turn reads the trip and replaces its flights and its stay,
and the change's proposal is told where its request was answered, by SMS and in brief, while the
chat holds what it held before.
Walk 2's mail, and its selection by mail, are Chapter 5's. On a real model, the checks of the
scripted answers are passed over (`scripted_only`).
"""

from uuid import uuid4

import pytest
from chat import Chat
from conftest import ANNA_ID, ANNAS_NUMBER
from phone import Phone
from records import entries, events, exchange, facing, lanes, messages_of, of_trip, told
from trips import FIRST, Lisbon, opened
from walks import ANNA, DAY, journey, said

from gate_support.scripted import (
    also,
    booking_turns,
    option,
    planner,
    presenting,
    read_then_change,
    replies,
    script,
    scripted_only,
    unanswered,
)
from travel_agency import event_types as types

pytestmark = pytest.mark.walks

UNKNOWN = "+14155550199"  # a number of no customer


def a_day_later(trip: Lisbon) -> list[dict]:
    """The operations of the change, each item stated whole: the outbound journey a day later, and
    the stay from the day after it."""
    legs = [
        journey("NYC", "LIS", trip.first + DAY) | {"days_before": 0, "days_after": 0},
        journey("LIS", "NYC", trip.home) | {"days_before": 0, "days_after": 0},
    ]
    stay = {
        "parties": [ANNA],
        "own_dates": [],
        "city": "LIS",
        "check_in": (trip.check_in + DAY).isoformat(),
        "check_out": trip.home.isoformat(),
        "check_in_days_before": 0,
        "check_in_days_after": 0,
        "check_out_days_before": 0,
        "check_out_days_after": 0,
        "rooms": 1,
    }
    flights = {"parties": [ANNA], "journeys": legs}
    return [
        {"replace": {"flights": {"number": 1, "one_booking": False, "with": flights}}},
        {"replace": {"stay": {"number": 2, "with": stay}}},
    ]


def test_a_trip_opened_in_the_chat_is_changed_by_sms_and_proposed_there(anna, annas_phone):
    trip = Lisbon("Anna", week=9)
    script(replies() + planner())
    created = opened(anna, trip, presenting(option(FIRST, "first"))).fact(types.TRIP_CREATED)
    trip_id, ref = created["data"]["trip_id"], created["data"]["trip_reference"]
    in_the_chat = anna.messages(last=200)
    stored_before = len(messages_of(ANNA_ID))

    # A number of no customer: the webhook's answer, and nothing else.
    refused = Phone(UNKNOWN).text("Leave a day later, please.", uuid4().hex)
    assert refused == {
        "accepted": False,
        "reply": "This number is for registered Travel Agency customers only.",
    }

    # Step 3: the change by SMS, a turn of the same conversation.
    later = f"Could I leave on {said(trip.first + DAY)} instead, for {ref}?"
    also(
        [presenting(option(FIRST, "a day later"))],
        ahead=read_then_change(
            later,
            ref,
            reason="Anna leaves a day later",
            operations=a_day_later(trip),
            written_by="Anna",
        ),
    )
    changed = exchange(annas_phone, later, types.PROPOSAL_READY)
    proposal = changed.fact(types.PROPOSAL_READY)
    assert proposal["data"]["proposal_reference"] == f"{ref}-2"
    (trip_changed,) = of_trip(trip_id, types.TRIP_CHANGED)
    assert trip_changed["correlationid"] == changed.posted
    planned_again = of_trip(trip_id, types.PLAN_REQUESTED)[2:]
    assert sorted(e["partitionkey"] for e in planned_again) == lanes(trip_id, 1, 2)

    # Every entry of the turn, and the proposal, are announced by SMS to Anna's number.
    by_sms = [*entries(changed.received), told(proposal)]
    assert {e["type"] for e in by_sms} == {types.SMS_FRONT_DESK_SENT}
    assert {e["data"]["to_phone"] for e in by_sms} == {ANNAS_NUMBER}
    # The refused text left no event and no row.
    texts = events(types.SMS_CUSTOMER_SENT)
    assert [e["data"]["from_phone"] for e in texts if e["data"]["text"] != later] == []
    assert UNKNOWN not in {e["data"]["from_phone"] for e in texts}
    rows = [m for m, _ in messages_of(ANNA_ID)][stored_before:]
    assert {m["channel"] for m in rows} == {"sms"}

    check_each_channel_shows_its_own(anna, annas_phone, in_the_chat, rows, changed, ref)
    check_the_change_as_scripted()


def check_each_channel_shows_its_own(
    chat: Chat, phone: Phone, in_the_chat: list, rows: list, changed, ref: str
) -> None:
    """The chat's entries as before the text; and on the phone, the text whole, the turn's words
    with the change's marker on a line of the channel's, the record of what was sent in numbered
    segments, and the proposal in brief, as the form of SMS says."""
    assert chat.messages(last=200) == in_the_chat
    shown = {entry["seq"]: entry for entry in phone.messages(last=200)}
    faced = [m["seq"] for m in rows if m["kind"] == "customer" or facing(m)]
    assert sorted(shown) == faced
    assert shown[changed.received["data"]["seq"]]["segments"] == [changed.text]
    words = shown[changed.reply["data"]["seq"]]
    assert words["sender"] == "Travel Agency front desk"
    assert words["segments"][-1].endswith(f"Sent: a change of trip {ref} (booking desk)")
    (sent,) = [m["seq"] for m in rows if m.get("record_type") == "request_sent"]
    count = len(shown[sent]["segments"])
    assert count > 1  # the record holds two items stated whole
    for number, segment in enumerate(shown[sent]["segments"], start=1):
        assert segment.startswith(f"{number}/{count} ") and len(segment) <= 160
    telling = told(changed.fact(types.PROPOSAL_READY))["data"]["seq"]
    assert shown[telling]["sender"] == shown[sent]["sender"] == "Travel Agency records"
    check_the_proposal_in_brief(ref, telling)


def check_the_proposal_in_brief(ref: str, telling: int) -> None:
    """The trip's two proposals, each as stored: the first told in the chat with the picks of its
    option, and the second by SMS with its option and no pick."""
    first, second = (
        next(m for m, _ in messages_of(ANNA_ID) if m.get("reference") == f"{ref}-{n}")
        for n in (1, 2)
    )
    assert (first["channel"], second["channel"], second["seq"]) == ("chat", "sms", telling)
    assert "\nOption 1: " in first["content"] and "\nOption 1: " in second["content"]
    assert "\n  - item 1: " in first["content"] and "\n  - item 1: " not in second["content"]


@scripted_only
def check_the_change_as_scripted() -> None:
    """Dates alone changed, so the Booking agent asked no model for a merge."""
    assert booking_turns() == ["propose", "propose"]
    assert unanswered() == []
