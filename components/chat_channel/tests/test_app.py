"""The channel's routes, its socket and its subscription, over in-memory ports: a message's
event on the broker, the relay's signals, and the frames reaching a browser."""

import asyncio
import json
import logging
import os
import subprocess
import sys
from contextlib import asynccontextmanager
from typing import get_args

import pytest
from agentic_eda.broker import InvalidEventFormat
from agentic_eda.publishing import derived_id, publish_fact
from chat_channel import app as served
from chat_channel.memory_live_relay import InMemoryLiveRelay
from pydantic import ValidationError
from sockets import Socket, frames_of, settle
from travel_agency.characters import allowed_characters
from travel_agency.event_types import CHAT_CUSTOMER_SENT, CHAT_FRONT_DESK_SENT, MESSAGE_RECEIVED
from travel_agency.events.customer import SENT_TO, ChatFrontDeskSent, MessageReceived, Source

WORDS = "Two nights in Lisbon in May, please."


def sent_id(scoped: str) -> str:
    return derived_id("ChatChannel", scoped, CHAT_CUSTOMER_SENT, 0)


async def post(client, account: str, client_msg_id: str, text: str = WORDS):
    return await client.post(f"/customers/{account}/messages", json={"client_msg_id": client_msg_id, "text": text})  # fmt: skip


async def test_a_message_becomes_one_event_keyed_by_the_customer_under_an_id_scoped_to_that_customer(
    client, broker
):
    response = await post(client, "anna", "cmsg-1")

    assert response.status_code == 202, response.text
    [event] = broker.published
    assert event.type == CHAT_CUSTOMER_SENT
    assert event.source == "ChatChannel"
    assert event.id == sent_id("1:cmsg-1")
    assert event.correlationid == event.id
    assert event.partitionkey == "1"
    assert event.data == {"customer_id": 1, "client_msg_id": "cmsg-1", "text": WORDS}
    assert response.json() == {"id": event.id}


async def test_the_same_client_msg_id_of_anna_and_of_david_gives_two_ids(client, broker):
    await post(client, "anna", "cmsg-1")
    await post(client, "david", "cmsg-1")

    anna, david = broker.published
    assert (anna.id, david.id) == (sent_id("1:cmsg-1"), sent_id("2:cmsg-1"))
    assert anna.id != david.id
    assert (anna.partitionkey, david.partitionkey) == ("1", "2")


async def test_a_message_posted_twice_is_published_under_one_id(client, broker):
    await post(client, "anna", "cmsg-1")
    await post(client, "anna", "cmsg-1")

    first, again = broker.published
    assert first.id == again.id == sent_id("1:cmsg-1")
    assert first.correlationid == again.correlationid == first.id


async def test_a_post_signals_the_typing_indicator_before_it_publishes_and_the_signal_holds_no_text(
    client, broker, relay
):
    await post(client, "anna", "cmsg-1")

    # The signal was sent with no event yet published, and the event followed it.
    assert relay.signals == [("chat:1", {"typing": True}, 0)]
    assert len(broker.published) == 1
    assert WORDS not in json.dumps(relay.signals)


async def test_an_unknown_account_is_refused_with_404_and_publishes_nothing(client, broker, relay):
    posted = await post(client, "zoe", "cmsg-1")
    read = await client.get("/customers/zoe/messages")

    assert (posted.status_code, read.status_code) == (404, 404)
    assert broker.published == []
    assert relay.signals == []


async def test_an_unknown_accounts_socket_is_closed_with_1008_and_publishes_nothing(opened, broker, relay):  # fmt: skip
    async with Socket("zoe") as socket:
        closed = await socket.received()
        socket.send({"client_msg_id": "cmsg-1", "text": WORDS})

    assert closed["type"] == "websocket.close"
    assert closed["code"] == 1008
    assert broker.published == []
    assert relay.signals == []


async def test_a_frame_from_the_browser_is_published_as_a_post_is_and_shows_the_typing_indicator(
    opened, broker
):
    async with Socket("anna") as socket:
        assert (await socket.received())["type"] == "websocket.accept"
        socket.send({"client_msg_id": "cmsg-7", "text": WORDS})
        typing = await socket.frame()
        await settle()
        assert socket.nothing_more()  # the socket is still open

    [event] = broker.published
    assert event.id == event.correlationid == sent_id("1:cmsg-7")
    assert event.data == {"customer_id": 1, "client_msg_id": "cmsg-7", "text": WORDS}
    assert typing == {"typing": True}


async def test_the_messages_route_returns_the_latest_last_ordered_by_seq(client, stored):
    # Anna's fourth message is stored before her third, and David's beside them.
    for customer, seq, direction, content in [
        (1, 1, "inbound", "Hello"),
        (1, 2, "outbound", "Hello, Anna. Where to?"),
        (2, 1, "inbound", "Hi there"),
        (1, 4, "outbound", "Trip #1 is opened."),
        (1, 3, "inbound", "Lisbon"),
        (1, 5, "outbound", "The plans are on their way."),
    ]:
        await (stored.said if direction == "inbound" else stored.agent)(customer, seq, content)

    latest = await client.get("/customers/anna/messages", params={"last": 3})
    every = await client.get("/customers/anna/messages")

    assert latest.status_code == 200, latest.text
    assert [message["seq"] for message in latest.json()["messages"]] == [3, 4, 5]
    assert latest.json()["messages"][0] == {"seq": 3, "kind": "customer", "text": "Lisbon"}
    assert [message["seq"] for message in every.json()["messages"]] == [1, 2, 3, 4, 5]


async def test_the_messages_route_returns_the_latest_last_of_the_chat_alone(client, stored):
    """The latest `last` stored rows of the chat, however many texts are stored after them."""
    await stored.said(1, 1, "Hello")
    await stored.agent(1, 2, "Hello, Anna. Where to?")
    await stored.said(1, 3, "Lisbon")
    for seq in (4, 5, 6):
        await stored.said(1, seq, "By text now", channel="sms")

    latest = await client.get("/customers/anna/messages", params={"last": 2})
    every = await client.get("/customers/anna/messages")

    assert [message["seq"] for message in latest.json()["messages"]] == [2, 3]
    assert [message["seq"] for message in every.json()["messages"]] == [1, 2, 3]


async def test_two_front_desk_messages_delivered_out_of_seq_order_reach_the_socket_as_two_frames_each_holding_its_seq(
    opened, stored, broker
):
    await stored.said(1, 1, WORDS)
    await stored.agent(1, 2, "Which dates suit you?")
    await stored.agent(1, 3, "Trip #1 is opened.")
    await served.subscribe(broker)
    delivering = asyncio.create_task(broker.run())
    try:
        async with Socket("anna") as socket:
            assert (await socket.received())["type"] == "websocket.accept"
            for seq, text in [(3, "Trip #1 is opened."), (2, "Which dates suit you?")]:
                await publish_fact(broker, "FrontDesk", ChatFrontDeskSent(customer_id=1, seq=seq, text=text))  # fmt: skip
            await broker.settled()
            frames = [await socket.frame(), await socket.frame()]
            await settle()
            assert socket.nothing_more()
    finally:
        delivering.cancel()

    assert frames == [
        {"seq": 3, "kind": "agent", "text": "Trip #1 is opened.", "sent": []},
        {"seq": 2, "kind": "agent", "text": "Which dates suit you?", "sent": []},
    ]
    assert broker.failed == []


async def test_a_relay_payload_holds_no_text(opened, stored, broker, relay):
    reply = "Your trip to Lisbon is ready to approve."
    await stored.agent(1, 2, reply)
    await served.subscribe(broker)
    delivering = asyncio.create_task(broker.run())
    try:
        await publish_fact(broker, "FrontDesk", ChatFrontDeskSent(customer_id=1, seq=2, text=reply))
        await broker.settled()
    finally:
        delivering.cancel()

    assert [(channel, payload) for channel, payload, _ in relay.signals] == [("chat:1", {"seq": 2})]
    assert reply not in json.dumps(relay.signals)
    assert broker.failed == []


async def test_a_front_desk_message_reaches_every_socket_of_its_customer_and_no_other_customers(
    opened, stored, broker
):
    # Anna's message and David's are both stored at seq 2.
    await stored.agent(1, 2, "Your trip to Lisbon is ready to approve.")
    await stored.agent(2, 2, "Your trip to Kyoto is ready to approve.")
    await served.subscribe(broker)
    delivering = asyncio.create_task(broker.run())
    try:
        async with Socket("anna") as anna, Socket("anna") as anna_too, Socket("david") as david:
            for socket in (anna, anna_too, david):
                assert (await socket.received())["type"] == "websocket.accept"
            await publish_fact(broker, "FrontDesk", ChatFrontDeskSent(customer_id=1, seq=2, text="Your trip to Lisbon is ready to approve."))  # fmt: skip
            await broker.settled()
            frames = [await anna.frame(), await anna_too.frame()]
            await settle()
            assert anna.nothing_more() and anna_too.nothing_more()
            assert david.nothing_more()
    finally:
        delivering.cancel()

    lisbon = "Your trip to Lisbon is ready to approve."
    assert frames == [{"seq": 2, "kind": "agent", "text": lisbon, "sent": []}] * 2


# --- a customer's own message, stored: a frame on each open socket of that customer


@asynccontextmanager
async def consuming(broker):
    """The channel's subscriptions, delivered while the context lasts."""
    await served.subscribe(broker)
    running = asyncio.create_task(broker.run())
    try:
        yield
    finally:
        running.cancel()


async def test_a_stored_message_reaches_every_socket_of_its_customer_and_names_the_senders_id_to_the_sender(
    opened, stored, broker
):
    async with (
        consuming(broker),
        Socket("anna") as tab,
        Socket("anna") as other_tab,
        Socket("david") as david,
    ):
        for socket in (tab, other_tab, david):
            assert (await socket.received())["type"] == "websocket.accept"
        # Each tab sends a message of its own, so an id shared between the sockets shows whichever
        # socket is woken first.
        shown = {tab: [], other_tab: []}
        for seq, (sender, client_msg_id) in enumerate([(tab, "cmsg-7"), (other_tab, "cmsg-8")], 1):
            sender.send({"client_msg_id": client_msg_id, "text": WORDS})
            assert [await tab.frame(), await other_tab.frame()] == [{"typing": True}] * 2
            await settle()
            sent = broker.published[-1]
            await stored.said(1, seq, WORDS, correlation_id=sent.id)
            await publish_fact(broker, "FrontDesk", MessageReceived(customer_id=1, seq=seq, channel="chat"))  # fmt: skip
            await broker.settled()
            for socket, frames in shown.items():
                frames.append(await socket.frame())
            assert sent.id not in json.dumps(list(shown.values()))
        await settle()
        assert all(socket.nothing_more() for socket in (tab, other_tab, david))

    first, second = ({"seq": seq, "kind": "customer", "text": WORDS} for seq in (1, 2))
    assert shown[tab] == [{**first, "client_msg_id": "cmsg-7"}, second]
    assert shown[other_tab] == [first, {**second, "client_msg_id": "cmsg-8"}]
    assert broker.failed == []


async def test_a_message_stored_before_its_publish_returns_still_names_the_senders_id(
    opened, stored, broker, relay, monkeypatch
):
    """The broker, the Front Desk and the relay may all be done before the socket's `publish`
    returns: the socket holds the id from before the publish."""
    publish = broker.publish

    async def stored_at_once(event_type, source, data, **keywords):
        event = await publish(event_type, source, data, **keywords)
        await stored.said(1, 1, WORDS, correlation_id=event.id)
        await relay.publish("chat:1", {"seq": 1})
        await settle()
        return event

    monkeypatch.setattr(broker, "publish", stored_at_once)
    async with Socket("anna") as tab:
        assert (await tab.received())["type"] == "websocket.accept"
        tab.send({"client_msg_id": "cmsg-7", "text": WORDS})
        assert await tab.frame() == {"typing": True}
        own = await tab.frame()

    assert own == {"seq": 1, "kind": "customer", "text": WORDS, "client_msg_id": "cmsg-7"}


async def test_the_senders_id_is_named_once_and_by_the_customers_own_entry_alone(
    opened, stored, broker, relay
):
    """Every entry of the turn holds the correlation id of the customer's message: the id sent
    by the page is named by the `customer` entry. A signal repeated names it no more."""
    async with Socket("anna") as tab:
        assert (await tab.received())["type"] == "websocket.accept"
        tab.send({"client_msg_id": "cmsg-7", "text": WORDS})
        assert await tab.frame() == {"typing": True}
        await settle()
        [sent] = broker.published
        await stored.said(1, 1, WORDS, correlation_id=sent.id)
        await stored.message(1, 2, "outbound", "Asked.", kind="agent", correlation_id=sent.id)
        for seq in (2, 1, 1):
            await relay.publish("chat:1", {"seq": seq})
        frames = [await tab.frame() for _ in range(3)]

    said = {"seq": 1, "kind": "customer", "text": WORDS}
    asked = {"seq": 2, "kind": "agent", "text": "Asked.", "sent": []}
    assert frames == [asked, {**said, "client_msg_id": "cmsg-7"}, said]


async def test_a_message_posted_on_the_route_is_echoed_with_no_client_msg_id(
    client, stored, broker, relay
):
    async with Socket("anna") as tab:
        assert (await tab.received())["type"] == "websocket.accept"
        posted = await post(client, "anna", "cmsg-1")
        await stored.said(1, 1, WORDS, correlation_id=posted.json()["id"])
        await relay.publish("chat:1", {"seq": 1})
        frames = [await tab.frame(), await tab.frame()]

    assert frames == [{"typing": True}, {"seq": 1, "kind": "customer", "text": WORDS}]


@pytest.mark.parametrize("channel", ["sms", "email"])
async def test_a_message_of_another_channel_is_skipped_by_the_events_field(
    opened, stored, broker, relay, channel
):
    await stored.said(1, 1, WORDS, channel=channel)
    async with consuming(broker):
        await publish_fact(broker, "FrontDesk", MessageReceived(customer_id=1, seq=1, channel=channel))  # fmt: skip
        await broker.settled()

    assert relay.signals == []
    assert broker.failed == [] and broker.unprocessable == []


async def test_an_entry_of_another_channel_is_sent_in_no_frame(opened, stored, relay):
    await stored.agent(1, 1, "On the chat.")
    await stored.message(1, 2, "outbound", "By text.", kind="agent", channel="sms")

    frames = await frames_of(relay, 1, 2)

    assert [frame["seq"] for frame in frames] == [1]


# --- the frame: the stored row's fields, on the socket and on the route alike

# Two requests sent by one turn, and a record of a fact with a free text of the booking desk, as
# the Front Desk stores them: each with its event's type and id.
TRIP_CHANGE = {
    "desk": "booking_desk",
    "request": "trip_change",
    "reference": "QFREML",
    "event_type": "booking.TripChangeRequested",
    "event_id": "event-change",
}
IDEAS = {
    "desk": "destination_desk",
    "request": "ideas",
    "event_type": "destination.InspirationRequested",
    "event_id": "event-ideas",
}
PARTS = [
    {"text": "Proposal QFREML-1 is ready, with 1 option.", "quoted_from": None},
    {"text": "A quiet hotel near the river", "quoted_from": "booking_desk"},
    {"text": "a pool (for Anna)", "quoted_from": "booking_desk", "wish": "not_met"},
]
FACT = {
    "record_type": "fact_received",
    "event_type": "booking.ProposalReady",
    "event_id": "event-ready",
    "reference": "QFREML-1",
}
CHANGED = "I have asked for the change of your trip."


async def anna_of_every_kind(stored) -> None:
    """Anna's words, the model's words with two requests sent, a record, and a turn's calls
    (`run`), a kind hidden from the customer."""
    await stored.said(1, 1, WORDS)
    await stored.agent(1, 2, CHANGED, TRIP_CHANGE, IDEAS)
    await stored.record(1, 3, PARTS, **FACT)
    await stored.message(1, 4, "outbound", "[calls of the turn]", kind="run")


# Each entry as the page reads it: the fields of rule 2 alone.
ENTRIES = [
    {"seq": 1, "kind": "customer", "text": WORDS},
    {
        "seq": 2,
        "kind": "agent",
        "text": CHANGED,
        "sent": [
            {"desk": "booking_desk", "request": "trip_change", "reference": "QFREML"},
            {"desk": "destination_desk", "request": "ideas"},
        ],
    },
    {
        "seq": 3,
        "kind": "record",
        "text": "Proposal QFREML-1 is ready, with 1 option.\n"
        '  "A quiet hotel near the river"\n'
        "  \N{CROSS MARK} a pool (for Anna)",
        "parts": [
            {"text": "Proposal QFREML-1 is ready, with 1 option."},
            {"text": "A quiet hotel near the river", "quoted_from": "booking_desk"},
            {"text": "a pool (for Anna)", "quoted_from": "booking_desk", "wish": "not_met"},
        ],
    },
]


def holds_no_event(sent: object) -> bool:
    shown = json.dumps(sent)
    return all(word not in shown for word in ("event", "record_type", "direction", "created_at"))


async def test_the_route_holds_each_entry_by_its_fields_and_no_event_and_no_row_of_a_hidden_kind(
    client, stored
):
    await anna_of_every_kind(stored)

    read = await client.get("/customers/anna/messages")

    assert read.status_code == 200, read.text
    assert read.json() == {"messages": ENTRIES}
    assert holds_no_event(read.json())


async def test_the_frame_is_the_routes_entry_and_a_row_of_a_hidden_kind_is_sent_in_no_frame(
    opened, stored, relay
):
    await anna_of_every_kind(stored)

    frames = await frames_of(relay, 2, 3, 4)

    assert frames == ENTRIES[1:]
    assert holds_no_event(frames)


def test_every_kind_of_the_front_desks_is_shown_or_hidden_by_the_channels_one_table():
    """The channel's table, its own copy of the Front Desk's kinds, kept by hand as the SMS
    channel's is, since a channel imports no class of the Front Desk's: three kinds shown, one
    hidden."""
    assert served.SHOWN == {"customer", "agent", "record"} and served.HIDDEN == {"run"}
    assert served.entry({"seq": 4, "kind": "run", "content": ""}) is None


@pytest.mark.parametrize("kind", [None, "note", "Customer"])
def test_a_row_of_no_kind_or_of_a_kind_in_neither_list_raises(kind):
    """A row with no kind, as an earlier build stored it, is read by no reader: an earlier volume
    is started anew. A kind named in neither list raises, so a kind added later is never hidden
    in silence."""
    row = {"seq": 1, "direction": "outbound", "content": "Hello"}
    if kind is not None:
        row["kind"] = kind

    with pytest.raises(ValueError, match="kind"):
        served.entry(row)


# Rows naming a value outside the customer context's contracts: a desk, a request, a pair of
# them not set by the Front Desk, and a source and a mark of a quoted part.
UNKNOWN_VALUES = {
    "desk": {"kind": "agent", "sent": [{"desk": "front_desk", "request": "help"}]},
    "request": {"kind": "agent", "sent": [{"desk": "booking_desk", "request": "refund"}]},
    "pair": {"kind": "agent", "sent": [{"desk": "support_desk", "request": "new_trip"}]},
    "source": {"kind": "record", "parts": [{"text": "Hi", "quoted_from": "front_desk"}]},
    "wish": {
        "kind": "record",
        "parts": [{"text": "Hi", "quoted_from": "booking_desk", "wish": "met"}],
    },
    "ask": {"kind": "record", "parts": [{"text": "Hi", "ask": "pay"}]},
}


@pytest.mark.parametrize("fields", UNKNOWN_VALUES.values(), ids=UNKNOWN_VALUES)
def test_a_row_naming_a_desk_a_request_a_pair_a_source_a_mark_or_an_ask_unknown_to_the_contracts_raises(
    fields,
):
    """The page's tables hold a row for each value of the contracts, so a frame holding any
    other value is never built."""
    with pytest.raises(ValidationError):
        served.entry({"seq": 1, "content": "Done.", **fields})


def test_a_row_holding_each_pair_set_by_the_front_desk_and_each_source_is_an_entry():
    sent = [{"desk": desk, "request": request} for request, desk in SENT_TO.items()]
    parts = [{"text": "A quiet hotel", "quoted_from": source} for source in get_args(Source)]

    assert served.entry({"seq": 1, "kind": "agent", "content": "Done.", "sent": sent}).sent
    assert served.entry({"seq": 2, "kind": "record", "content": "", "parts": parts}).parts


async def test_a_line_forged_by_the_model_arrives_as_its_words_with_no_marker_and_no_part(
    opened, stored, relay
):
    """The model writes code's line of a choice passed on and calls nothing: its row is an
    `agent` entry with no `sent` item, and its frame holds no marker's field and no part."""
    forged = "Passed on to the booking desk: your choice of option 2 of proposal QFREML-1."
    await stored.agent(1, 2, forged)

    (frame,) = await frames_of(relay, 2)

    assert frame == {"seq": 2, "kind": "agent", "text": forged, "sent": []}


@pytest.mark.parametrize("event_type", [MESSAGE_RECEIVED, CHAT_FRONT_DESK_SENT])
async def test_an_invalid_event_of_the_front_desk_is_unprocessable_and_signals_nothing(
    opened, broker, relay, event_type
):
    await served.subscribe(broker)
    delivering = asyncio.create_task(broker.run())
    try:
        await broker.publish(event_type, "FrontDesk", {"customer_id": 1})
        await broker.settled()
    finally:
        delivering.cancel()

    [(event, error)] = broker.unprocessable
    assert event.type == event_type and isinstance(error, InvalidEventFormat)
    assert broker.failed == []
    assert relay.signals == []


@pytest.mark.parametrize(
    "contract, event_type, fields",
    [
        (MessageReceived, MESSAGE_RECEIVED, {"channel": "chat"}),
        (ChatFrontDeskSent, CHAT_FRONT_DESK_SENT, {"text": "Lisbon is ready."}),
    ],
)
async def test_an_event_of_a_later_build_holding_a_field_unknown_here_is_signalled(
    opened, broker, relay, contract, event_type, fields
):
    """The event's class refuses the field where it is built, and the channel reads it tolerantly."""
    data = {"customer_id": 1, "seq": 2, **fields, "a_field_of_a_later_build": 1}
    with pytest.raises(ValidationError, match="a_field_of_a_later_build"):
        contract.model_validate(data)
    await served.subscribe(broker)
    delivering = asyncio.create_task(broker.run())
    try:
        await broker.publish(event_type, "FrontDesk", data)
        await broker.settled()
    finally:
        delivering.cancel()

    assert [(channel, payload) for channel, payload, _ in relay.signals] == [("chat:1", {"seq": 2})]
    assert broker.unprocessable == [] and broker.failed == []


@pytest.mark.parametrize(
    "frame",
    [
        '{"text": "no client_msg_id"}',
        "Two nights in Lisbon",
        '["cmsg-1", "Two nights in Lisbon"]',
        '{"client_msg_id": "", "text": "Two nights in Lisbon"}',
        '{"client_msg_id": "cmsg-1", "text": ""}',
    ],
)
async def test_a_malformed_frame_from_the_browser_is_refused_with_1007_and_publishes_nothing(
    opened, broker, relay, frame
):
    async with Socket("anna") as socket:
        assert (await socket.received())["type"] == "websocket.accept"
        socket.send_text(frame)
        closed = await socket.received()

    assert closed["type"] == "websocket.close"
    assert closed["code"] == 1007
    assert broker.published == []
    assert relay.signals == []


@pytest.mark.parametrize(
    "body",
    [{"client_msg_id": "", "text": WORDS}, {"client_msg_id": "cmsg-1", "text": ""}],
)
async def test_an_empty_client_msg_id_or_text_is_refused_with_422(client, broker, relay, body):
    response = await client.post("/customers/anna/messages", json=body)

    assert response.status_code == 422
    assert broker.published == []
    assert relay.signals == []


# --- the characters of a message: those allowed by `travel_agency.characters`

EVERY_CHARACTER = [chr(point) for point in range(0x110000)]
# A family as one emoji: three emoji joined by a zero-width joiner (U+200D, of the category Cf).
FAMILY = "\U0001f468‍\U0001f469‍\U0001f467"


def allowed(character: str) -> bool:
    try:
        return allowed_characters(character) == character
    except ValueError:
        return False


@pytest.mark.parametrize("field", ["client_msg_id", "text"])
def test_each_field_of_a_message_holds_every_character_allowed_and_no_other(field):
    """Over the whole of Unicode: one message holds every character allowed, and each of the
    others is refused on its own, among allowed words."""
    every_allowed = "".join(filter(allowed, EVERY_CHARACTER))
    message = {"client_msg_id": "cmsg-1", "text": WORDS, field: every_allowed}

    assert getattr(served.Sent(**message), field) == every_allowed
    refused = [character for character in EVERY_CHARACTER if not allowed(character)]
    assert refused
    for character in refused:
        with pytest.raises(ValidationError):
            served.Sent(**{**message, field: f"Lisbon {character} in May"})


# Bodies posted as raw JSON, so a lone surrogate is written as a JSON escape, as a client sends it.
REFUSED_BODIES = {
    "U+0000": '{"client_msg_id": "cmsg-1", "text": "Two nights\\u0000 in Lisbon"}',
    "a lone surrogate": '{"client_msg_id": "cmsg-1", "text": "Two nights \\ud83d in Lisbon"}',
    "an escape": '{"client_msg_id": "cmsg-1", "text": "\\u001b[31mTwo nights in Lisbon"}',
    "U+0085": '{"client_msg_id": "cmsg-1", "text": "Two nights\\u0085in Lisbon"}',
    "U+0000 in the id": '{"client_msg_id": "cmsg\\u00001", "text": "Two nights in Lisbon"}',
}


@pytest.mark.parametrize("body", REFUSED_BODIES.values(), ids=REFUSED_BODIES)
async def test_a_posted_message_holding_a_character_refused_is_refused_with_422(
    client, broker, relay, body
):
    response = await client.post(
        "/customers/anna/messages", content=body, headers={"content-type": "application/json"}
    )

    assert response.status_code == 422, response.text
    assert broker.published == []
    assert relay.signals == []


@pytest.mark.parametrize("body", REFUSED_BODIES.values(), ids=REFUSED_BODIES)
async def test_a_frame_holding_a_character_refused_is_refused_with_1007(opened, broker, relay, body):  # fmt: skip
    async with Socket("anna") as socket:
        assert (await socket.received())["type"] == "websocket.accept"
        socket.send_text(body)
        closed = await socket.received()

    assert (closed["type"], closed["code"]) == ("websocket.close", 1007)
    assert broker.published == []
    assert relay.signals == []


async def test_an_emoji_joined_by_a_zero_width_joiner_and_a_tab_and_line_breaks_are_published(
    client, broker
):
    text = f"Two nights in Lisbon\tfor us {FAMILY}\r\nin May, please."

    response = await post(client, "anna", "cmsg-1", text)

    assert response.status_code == 202, response.text
    [event] = broker.published
    assert event.data["text"] == text


async def test_a_lost_typing_signal_is_logged_and_the_message_is_still_published(
    client, broker, relay, monkeypatch, caplog
):
    async def unreachable(channel_key: str, payload: dict) -> None:
        raise ConnectionError("the relay's database is unreachable")

    monkeypatch.setattr(relay, "publish", unreachable)

    with caplog.at_level(logging.WARNING, logger="ChatChannel"):
        response = await post(client, "anna", "cmsg-1")

    assert response.status_code == 202, response.text
    [event] = broker.published
    assert event.id == sent_id("1:cmsg-1")
    assert [record.name for record in caplog.records if record.levelno == logging.WARNING] == ["ChatChannel"]  # fmt: skip


class BrokenView:
    """A view of the messages whose database is lost."""

    async def find(self, **conditions) -> list[dict]:
        raise ConnectionError("the view's database is unreachable")


class LostRelay(InMemoryLiveRelay):
    """A relay whose stream is lost once subscribed, as when its LISTEN connection drops."""

    @asynccontextmanager
    async def stream(self, channel_key: str):
        async def lost():
            raise ConnectionError("the listening connection is lost")
            yield

        yield lost()


async def test_a_failing_view_closes_the_socket_with_1011(opened, broker, monkeypatch):
    monkeypatch.setattr(served.opened, "messages", BrokenView())
    await served.subscribe(broker)
    delivering = asyncio.create_task(broker.run())
    try:
        async with Socket("anna") as socket:
            assert (await socket.received())["type"] == "websocket.accept"
            await publish_fact(broker, "FrontDesk", ChatFrontDeskSent(customer_id=1, seq=2, text=WORDS))  # fmt: skip
            await broker.settled()
            closed = await socket.received()
    finally:
        delivering.cancel()

    assert closed["type"] == "websocket.close"
    assert closed["code"] == 1011


async def test_a_failing_stream_closes_the_socket_with_1011(opened, monkeypatch):
    monkeypatch.setattr(served.opened, "relay", LostRelay())

    async with Socket("anna") as socket:
        assert (await socket.received())["type"] == "websocket.accept"
        closed = await socket.received()

    assert closed["type"] == "websocket.close"
    assert closed["code"] == 1011


async def test_a_failing_publish_closes_the_socket_with_1011(opened, broker, monkeypatch):
    async def unreachable(*arguments, **keywords):
        raise ConnectionError("the broker is unreachable")

    monkeypatch.setattr(broker, "publish", unreachable)

    async with Socket("anna") as socket:
        assert (await socket.received())["type"] == "websocket.accept"
        socket.send({"client_msg_id": "cmsg-1", "text": WORDS})
        closed = await socket.closed()

    assert closed["type"] == "websocket.close"
    assert closed["code"] == 1011


def test_the_app_shows_the_brokers_line_saying_the_channel_is_subscribed():
    """Imported, the app configures logging as the other components do, so the broker's line at
    INFO saying the channel is subscribed is shown, in the components' form, as Chapter 4's gate
    waits for it. A process of its own imports the app, as uvicorn does."""
    said = (
        "logging.getLogger('EventBroker').info('ChatChannel is subscribed and waiting for events')"
    )
    shown = subprocess.run(
        [sys.executable, "-c", f"import logging, chat_channel.app; {said}"],
        env={**os.environ, "COMPONENT_NAME": "ChatChannel"},
        capture_output=True,
        text=True,
        check=True,
    )
    assert "EventBroker: ChatChannel is subscribed and waiting for events" in shown.stderr
