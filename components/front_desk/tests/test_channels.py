"""One conversation on two channels, on in-memory ports with the scripted model (design 06, the
Front Desk):

- a customer's message is stored on the channel of its event, and announced with that channel;
- a turn answers every waiting message in one reply, and each of its entries is on the channel of
  the newest message answered, announced by that channel's event: a turn failed too, and a choice
  restated, confirmed or ended by the turn;
- a fact is told on the channel of the Front Desk's reply in the fact's workflow, wherever the
  message starting the workflow was written; with no reply, it is told on no channel;
- a choice restated on one channel is confirmed on the other, since the rule of a "yes" is one of
  `seq` and time;
- the tables keyed by channel hold the same channels, and an entry on a channel of no table fails
  its activation, storing nothing.

Where a test shows that nothing is told, or that telling raises, it then supplies the one thing
missing and shows the fact told.
"""

import typing

import pytest
import scripted
from conftest import ANNA, iso
from facts import TRIP_ID, option, support_ticket_resolved, the_picks, trip_created
from front_desk import turns
from front_desk.customer import SEEDED
from scripted import call
from travel_agency.events.customer import Channel, MessageReceived
from trips_read import REFERENCE, proposal, trip_read

ON_CHAT, BY_SMS = "customer.ChatFrontDeskSent", "customer.SmsFrontDeskSent"
RECEIVED = "customer.MessageReceived"
SELECTED = "booking.OptionSelectionRequested"
IDEAS = "destination.InspirationRequested"
PHONE = SEEDED[0].phone

PROPOSE = call("propose_selection", proposal_reference=f"{REFERENCE}-1", rank=1)
CONFIRM = call("confirm_selection")
ASK_IDEAS = call("request_inspiration", origin="BOS", preferences="Sun.", budget_usd=3000)


def announced(talking) -> list[tuple[str, int]]:
    """Each entry announced to the customer, as its event's type and its `seq`, in order."""
    sent = [e for e in talking.broker.published if e.type in (ON_CHAT, BY_SMS)]
    return [(e.type, e.data["seq"]) for e in sent]


def channels(talking) -> list[tuple[str, str | None, str]]:
    """Each stored entry, as its kind, its record's type and its channel, by `seq`."""
    return [(m["kind"], m.get("record_type"), m["channel"]) for m in talking.messages(ANNA)]


async def answering(talking, publish, words: str, id: str, *calls: dict) -> None:
    """One message of Anna's, published by `publish` (`say` or `text`), and its turn: the
    scripted model makes the calls given in one response, then answers in words."""
    rules = [scripted.answers(*calls, **scripted.opening(words))] if calls else []
    scripted.script(*rules, scripted.says("Noted.", times=None))
    await publish(ANNA, words, id)
    await talking.settled()
    assert talking.broker.failed == [] and talking.broker.poisoned == []


def a_trip(trips) -> None:
    trips.add(ANNA, TRIP_ID, trip_read(proposals=[proposal(1, [option(1, the_picks())])]))


# --- a message stored, and a turn's entries


async def test_a_text_is_stored_by_sms_and_announced_with_its_channel(storing):
    await storing.text(ANNA, "Lisbon in March?", "sms-1")
    await storing.settled()

    (stored,) = storing.messages(ANNA)
    assert stored == {
        "customer_id": ANNA,
        "seq": 1,
        "created_at": iso(storing.clock.readings[0]),
        "channel": "sms",
        "direction": "inbound",
        "content": "Lisbon in March?",
        "correlation_id": "sms-1",
        "kind": "customer",
    }
    (received,) = storing.answered("sms-1")
    assert (received.type, received.data) == (
        RECEIVED,
        {"customer_id": ANNA, "seq": 1, "channel": "sms"},
    )


async def test_a_text_is_answered_by_sms_and_its_turns_calls_are_stored_there_too(talking):
    await answering(talking, talking.text, "Ideas, please.", "sms-1", ASK_IDEAS)

    assert channels(talking) == [
        ("customer", None, "sms"),
        ("run", None, "sms"),
        ("agent", None, "sms"),
    ]
    (sent,) = talking.broker.of_type(BY_SMS)
    assert sent.data == {
        "customer_id": ANNA,
        "seq": 3,
        "to_phone": PHONE,
        "text": "Noted.",
        "kind": "agent",
    }
    assert sent.correlationid == "sms-1"
    assert announced(talking) == [(BY_SMS, 3)]


async def test_a_turn_failed_is_told_by_sms(talking):
    """The model calls a tool in every response, until the limit of requests."""
    scripted.script(scripted.answers(ASK_IDEAS, times=None))
    await talking.text(ANNA, "Ideas, please.", "sms-1")
    await talking.settled()

    assert channels(talking) == [("customer", None, "sms"), ("record", "turn_failed", "sms")]
    assert announced(talking) == [(BY_SMS, 2)]


@pytest.mark.parametrize(
    "first, second, newest, event",
    [("say", "text", "sms", BY_SMS), ("text", "say", "chat", ON_CHAT)],
    ids=["chat, then sms", "sms, then chat"],
)
async def test_messages_waiting_on_two_channels_are_answered_once_where_the_newest_was_written(
    talking, first, second, newest, event
):
    """The first message activates the turn, so its workflow is the turn's; the reply, and the
    outcome of the turn's request after it, are told on the second message's channel. The first
    message's own channel gets no entry."""
    scripted.script(
        scripted.answers(ASK_IDEAS, contains=["First.", "Second."]),
        scripted.says("Both noted.", times=None),
    )
    await getattr(talking, first)(ANNA, "First.", "m-1")
    await getattr(talking, second)(ANNA, "Second.", "m-2")
    await talking.settled()

    (asked,) = talking.broker.of_type(IDEAS)
    assert asked.correlationid == "m-1"
    await talking.tell(support_ticket_resolved(), "fact-1", correlation="m-1")
    await talking.settled()

    started, answered, *written = talking.messages(ANNA)
    assert started["channel"] != newest and answered["channel"] == newest
    assert [(m["kind"], m["channel"]) for m in written] == [
        ("run", newest),
        ("agent", newest),
        ("record", newest),
    ]
    assert written[1]["answers"] == [1, 2]
    assert announced(talking) == [(event, 4), (event, 5)]
    assert talking.broker.failed == []


# --- a fact told, by the reply of its workflow


async def test_a_fact_of_a_text_is_told_by_sms_after_the_customer_went_on_by_chat(talking):
    await answering(talking, talking.text, "Ideas, please.", "sms-1", ASK_IDEAS)
    await answering(talking, talking.say, "And good morning.", "chat-1")

    await talking.tell(support_ticket_resolved(), "fact-1", correlation="sms-1")
    await talking.settled()

    told = talking.messages(ANNA)[-1]
    assert (told["record_type"], told["channel"]) == ("fact_received", "sms")
    (sent,) = talking.answered("fact-1")
    assert (sent.type, sent.data["to_phone"]) == (BY_SMS, PHONE)
    assert sent.data["text"] == told["content"]


async def the_reply(desk, channel: str) -> None:
    """The Front Desk's reply in the workflow `flow-1`, stored on a channel."""
    await desk.store_message(
        ANNA,
        created_at=iso(desk.clock.now()),
        channel=channel,
        direction="outbound",
        content="Your request is with the booking desk.",
        correlation_id="flow-1",
        kind="agent",
        sent=[],
        answers=[1],
        turn=1,
    )


async def test_a_fact_is_told_on_no_channel_until_a_reply_of_its_workflow_stands(storing):
    """The customer's message alone, on a channel with a phone number to reach, tells no channel;
    the same fact, once the reply is stored, is told on the reply's channel, chat, though the
    message was a text."""
    await storing.text(ANNA, "A trip to Lisbon, please.", "flow-1")
    await storing.settled()
    await storing.tell(trip_created(), "fact-1", correlation="flow-1")
    await storing.settled()

    assert storing.answered("fact-1") == []
    assert [m["kind"] for m in storing.messages(ANNA)] == ["customer"]
    assert storing.broker.failed == [] and storing.broker.poisoned == []

    await the_reply(storing, "chat")
    await storing.tell(trip_created(), "fact-2", correlation="flow-1")
    await storing.settled()

    (sent,) = storing.answered("fact-2")
    assert (sent.type, sent.data["seq"]) == (ON_CHAT, 3)


async def test_a_fact_routed_to_a_channel_of_no_table_fails_and_with_a_row_it_is_told(
    desk, monkeypatch
):
    """Email is a channel of the contracts with no event announcing it: the activation fails,
    storing nothing. With a row in the table, the same fact is told."""
    await the_reply(desk, "email")
    await desk.tell(trip_created(), "fact-1", correlation="flow-1")
    await desk.settled()

    ((failed, error),) = desk.broker.failed
    assert failed.id == "fact-1" and "email" in str(error)
    assert desk.answered("fact-1") == []
    assert len(desk.messages(ANNA)) == 1

    monkeypatch.setitem(turns.ANNOUNCED, "email", turns.ANNOUNCED["chat"])
    await desk.tell(trip_created(), "fact-2", correlation="flow-1")
    await desk.settled()

    assert [m["channel"] for m in desk.messages(ANNA)] == ["email", "email"]
    assert len(desk.answered("fact-2")) == 1


# --- a choice across the channels


async def test_a_choice_restated_by_sms_is_confirmed_on_chat(talking, trips):
    a_trip(trips)
    await answering(talking, talking.text, "Option 1, please.", "sms-1", PROPOSE)
    await answering(talking, talking.say, "Yes, please.", "chat-1", CONFIRM)

    (selected,) = talking.broker.of_type(SELECTED)
    assert selected.data == {"trip_id": TRIP_ID, "customer_id": ANNA, "proposal": 1, "rank": 1}
    assert channels(talking) == [
        ("customer", None, "sms"),
        ("record", "choice_awaiting", "sms"),
        ("run", None, "sms"),
        ("agent", None, "sms"),
        ("customer", None, "chat"),
        ("record", "choice_sent", "chat"),
        ("run", None, "chat"),
        ("agent", None, "chat"),
    ]
    assert announced(talking) == [(BY_SMS, 2), (BY_SMS, 4), (ON_CHAT, 6), (ON_CHAT, 8)]


async def test_a_choice_ended_by_a_turn_on_the_other_channel_is_told_ended_there(talking, trips):
    a_trip(trips)
    await answering(talking, talking.text, "Option 1, please.", "sms-1", PROPOSE)
    await answering(talking, talking.say, "Is breakfast included?", "chat-1")

    assert channels(talking)[4:] == [
        ("customer", None, "chat"),
        ("record", "choice_ended", "chat"),
        ("agent", None, "chat"),
    ]
    assert announced(talking)[2:] == [(ON_CHAT, 6), (ON_CHAT, 7)]


async def test_a_choice_ended_by_a_fact_told_on_the_other_channel_is_told_ended_there(
    talking, trips
):
    a_trip(trips)
    await answering(talking, talking.say, "Ideas, please.", "chat-1", ASK_IDEAS)
    await answering(talking, talking.text, "Option 1, please.", "sms-1", PROPOSE)
    await talking.tell(support_ticket_resolved(), "fact-1", correlation="chat-1")
    await talking.settled()

    assert channels(talking)[-2:] == [
        ("record", "choice_ended", "chat"),
        ("record", "fact_received", "chat"),
    ]
    assert [e.type for e in talking.answered("fact-1")] == [ON_CHAT, ON_CHAT]


# --- the tables


def test_the_tables_keyed_by_channel_hold_the_same_channels():
    """The channel of each event of a customer's message, and the event announcing an entry on
    each channel: a channel in one and missing from the other would take a message it cannot
    answer. Email is in the contracts, and in no table yet."""
    assert set(turns.STORED_ON.values()) == set(turns.ANNOUNCED) == {"chat", "sms"}
    assert len(set(turns.STORED_ON.values())) == len(turns.STORED_ON)
    assert set(turns.ANNOUNCED) < set(typing.get_args(Channel))


async def test_a_turn_on_a_channel_of_no_table_fails_before_the_model_is_asked(talking):
    """The message of a channel with no announcing event is answered by no turn, and no request
    is made of the model for a reply never announced."""
    await talking.store_message(
        ANNA,
        created_at=iso(talking.clock.now()),
        channel="email",
        direction="inbound",
        content="Lisbon in March?",
        correlation_id="mail-1",
        kind="customer",
    )
    scripted.script(scripted.says("Noted.", times=None))
    await talking.tell(
        MessageReceived(customer_id=ANNA, seq=1, channel="email"), "mail-2", correlation="mail-1"
    )
    await talking.settled()

    ((failed, error),) = talking.broker.failed
    assert failed.id == "mail-2" and "email" in str(error)
    assert scripted.requests() == []
    assert len(talking.messages(ANNA)) == 1
