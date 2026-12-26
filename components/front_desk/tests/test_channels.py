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
- the turn is told the channel of the newest message answered and that channel's form, and its
  history names each move between the channels;
- a proposal is told in the form of the channel it is told on, and a choice is restated in full
  on every channel;
- the tables keyed by channel hold the same channels, and an entry on a channel of no table fails
  its activation, storing nothing.

Where a test shows that nothing is told, or that telling raises, it then supplies the one thing
missing and shows the fact told.
"""

import ast
import json
import pathlib
import typing

import pytest
import scripted
from conftest import ANNA, iso
from facts import (
    TRIP_ID,
    option,
    proposal_ready,
    support_ticket_resolved,
    the_picks,
    trip_created,
)
from front_desk import agent, history, records, turns
from front_desk.customer import SEEDED
from scripted import call
from travel_agency.events.customer import FORMS, Channel, MessageReceived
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
    assert talking.broker.failed == [] and talking.broker.unprocessable == []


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
    assert storing.broker.failed == [] and storing.broker.unprocessable == []

    await the_reply(storing, "chat")
    await storing.tell(trip_created(), "fact-2", correlation="flow-1")
    await storing.settled()

    (sent,) = storing.answered("fact-2")
    assert (sent.type, sent.data["seq"]) == (ON_CHAT, 3)


async def test_a_fact_routed_to_a_channel_of_no_table_fails_and_with_a_row_it_is_told(
    desk, monkeypatch
):
    """Email is a channel of the contracts with no event announcing it: the activation fails,
    storing nothing. With a row in each table, the same fact is told."""
    await the_reply(desk, "email")
    await desk.tell(trip_created(), "fact-1", correlation="flow-1")
    await desk.settled()

    ((failed, error),) = desk.broker.failed
    assert failed.id == "fact-1" and "email" in str(error)
    assert desk.answered("fact-1") == []
    assert len(desk.messages(ANNA)) == 1

    monkeypatch.setitem(turns.ANNOUNCED, "email", turns.ANNOUNCED["chat"])
    monkeypatch.setitem(FORMS, "email", FORMS["chat"])
    await desk.tell(trip_created(), "fact-2", correlation="flow-1")
    await desk.settled()

    assert [m["channel"] for m in desk.messages(ANNA)] == ["email", "email"]
    assert len(desk.answered("fact-2")) == 1


# --- the channel's form, and the channel told to the model


@pytest.mark.parametrize("publish, channel", [("say", "chat"), ("text", "sms")])
async def test_a_proposal_is_told_in_the_form_of_the_channel_of_its_workflows_reply(
    talking, publish, channel
):
    await answering(talking, getattr(talking, publish), "Ideas, please.", "m-1", ASK_IDEAS)
    fact = proposal_ready([option(1, the_picks())])
    await talking.tell(fact, "fact-1", correlation="m-1")
    await talking.settled()

    told = talking.messages(ANNA)[-1]
    written = records.fact_received(fact, "fact-1", FORMS[channel])
    assert (told["channel"], told["content"]) == (channel, written["content"])
    assert ("Hotel Alfama" in told["content"]) == (channel == "chat")


@pytest.mark.parametrize("publish", ["say", "text"])
async def test_a_choice_is_restated_in_full_on_every_channel(talking, trips, publish):
    """The customer commits to every pick and every date, so no form shortens them."""
    a_trip(trips)
    await answering(talking, getattr(talking, publish), "Option 1, please.", "m-1", PROPOSE)

    (restated,) = [m for m in talking.messages(ANNA) if m.get("record_type") == "choice_awaiting"]
    for shown in ("The lowest total", "Hotel Alfama", "Casa Baixa", "Prices held until"):
        assert shown in restated["content"]
    assert restated["parts"][-1]["ask"] == "confirm_choice"


def system_text() -> str:
    """The instructions of the last request made of the model."""
    system, *_ = scripted.requests()[-1]["messages"]
    assert system["role"] == "system"
    return system["content"]


async def test_the_model_is_told_the_channel_of_the_newest_message_and_its_form(talking):
    """The first message activates the turn on the chat; the newest, a text, sets the channel and
    its limit of characters. The next turn, on the chat, is told of no limit."""
    scripted.script(scripted.says("Noted.", times=None))
    await talking.say(ANNA, "First.", "m-1")
    await talking.text(ANNA, "Second.", "m-2")
    await talking.settled()

    day, seeded = turns.day_of(talking.messages(ANNA)[1]), SEEDED[0]
    by_sms = agent.instructions_for(day, seeded, "sms", FORMS["sms"])
    assert system_text() == by_sms.rstrip("\n")
    assert str(FORMS["sms"].reply_characters) in by_sms

    await talking.say(ANNA, "Third.", "m-3")
    await talking.settled()
    on_chat = agent.instructions_for(day, seeded, "chat", FORMS["chat"])
    assert system_text() == on_chat.rstrip("\n")
    assert str(FORMS["sms"].reply_characters) not in on_chat


async def test_a_turn_reads_each_move_between_the_channels_at_its_place(talking):
    """Two messages waiting on two channels, and a fact of the chat's workflow stored after them:
    the rule of the turn's opening fits the request whatever stands after the last message."""
    await answering(talking, talking.say, "Ideas, please.", "chat-1", ASK_IDEAS)
    scripted.script(
        scripted.answers(ASK_IDEAS, **scripted.opening("Second.")), scripted.says("Noted.")
    )
    newest = iso(talking.clock.now())
    for text, channel in (("First.", "chat"), ("Second.", "sms")):
        await talking.store_message(
            ANNA, created_at=newest, channel=channel, direction="inbound", content=text,
            correlation_id=text, kind="customer",
        )  # fmt: skip
    await talking.tell(support_ticket_resolved(), "fact-1", correlation="chat-1")
    await talking.settled()
    received = MessageReceived(customer_id=ANNA, seq=4, channel="chat")
    await talking.tell(received, "received-1", correlation="First.")
    await talking.settled()

    assert talking.broker.failed == [] and scripted.unanswered() == []
    opening = scripted.requests()[0]["messages"]
    last = max(n for n, m in enumerate(opening) if m["role"] == "user")
    told = [json.loads(m["content"]) for m in opening
            if m["role"] == "tool" and "moved_to" in m["content"]]  # fmt: skip
    assert told == [
        {"moved_from": "chat", "moved_to": "sms"},
        {"moved_from": "sms", "moved_to": "chat"},
    ]
    after = [c["function"]["name"] for m in opening[last:] for c in m.get("tool_calls") or []]
    assert after == [history.CHANNEL, "support_desk_update"]
    assert talking.messages(ANNA)[-1]["channel"] == "sms"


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
    """The channel of each event of a customer's message, the event announcing an entry on each
    channel, and the form of each: a channel in one and missing from another would take a message
    it cannot answer. Email is in the contracts, and in no table yet."""
    assert set(turns.STORED_ON.values()) == set(turns.ANNOUNCED) == set(FORMS) == {"chat", "sms"}
    assert len(set(turns.STORED_ON.values())) == len(turns.STORED_ON)
    assert set(turns.ANNOUNCED) < set(typing.get_args(Channel))


def test_a_channels_name_stands_in_a_table_keyed_by_channel_and_in_no_condition():
    """Over the package's source: each string naming a channel is a key or a value of `STORED_ON`
    or `ANNOUNCED`, so what a channel changes is read from its row."""
    channels, named = set(typing.get_args(Channel)), {}
    for source in pathlib.Path(turns.__file__).parent.glob("*.py"):
        tree = ast.parse(source.read_text())
        held = {
            id(each)
            for table in ast.walk(tree)
            if isinstance(table, ast.AnnAssign)
            and ast.unparse(table.target) in ("STORED_ON", "ANNOUNCED")
            for each in ast.walk(table)
        }
        for each in ast.walk(tree):
            if isinstance(each, ast.Constant) and each.value in channels:
                named.setdefault(id(each) in held, []).append((source.name, each.lineno))
    assert named.get(True) and False not in named, named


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
