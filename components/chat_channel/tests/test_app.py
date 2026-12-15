"""The channel's routes, its socket and its subscription, over in-memory ports: a message's
event on the broker, the relay's signals, and the frames reaching a browser."""

import asyncio
import json
import logging
import os
import subprocess
import sys
from contextlib import asynccontextmanager

import pytest
from agentic_eda.publishing import derived_id, publish_fact
from chat_channel import app as served
from chat_channel.memory_live_relay import InMemoryLiveRelay
from sockets import Socket, settle
from travel_agency.event_types import CHAT_CUSTOMER_SENT, CHAT_FRONT_DESK_SENT
from travel_agency.events.customer import ChatFrontDeskSent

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
]
FACT = {
    "record_type": "fact_received",
    "event_type": "booking.ProposalReady",
    "event_id": "event-ready",
    "reference": "QFREML-1",
}
CHANGED = "I have asked for the change of your trip."


async def anna_of_every_kind(stored) -> None:
    """Anna's words, the model's words with two requests sent, a record, a turn's calls (`run`),
    and a row of a kind unknown to the channel."""
    await stored.said(1, 1, WORDS)
    await stored.agent(1, 2, CHANGED, TRIP_CHANGE, IDEAS)
    await stored.record(1, 3, PARTS, **FACT)
    await stored.message(1, 4, "outbound", "[calls of the turn]", kind="run")
    await stored.message(1, 5, "outbound", "A note.", kind="note")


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
        "From the booking desk: A quiet hotel near the river",
        "parts": [
            {"text": "Proposal QFREML-1 is ready, with 1 option."},
            {"text": "A quiet hotel near the river", "quoted_from": "booking_desk"},
        ],
    },
]


def holds_no_event(sent: object) -> bool:
    shown = json.dumps(sent)
    return all(word not in shown for word in ("event", "record_type", "direction", "created_at"))


async def test_the_route_holds_each_entry_by_its_fields_and_no_event_and_no_row_of_another_kind(
    client, stored
):
    await anna_of_every_kind(stored)

    read = await client.get("/customers/anna/messages")

    assert read.status_code == 200, read.text
    assert read.json() == {"messages": ENTRIES}
    assert holds_no_event(read.json())


async def frames_of(relay, *seqs: int) -> list[dict]:
    """The frames reaching Anna's socket for the `seq`s signalled on the relay, in that order."""
    async with Socket("anna") as socket:
        assert (await socket.received())["type"] == "websocket.accept"
        for seq in seqs:
            await relay.publish("chat:1", {"seq": seq})
        await settle()
        frames = []
        while not socket.nothing_more():
            frames.append(await socket.frame())
    return frames


async def test_the_frame_is_the_routes_entry_and_a_row_of_another_kind_is_sent_in_no_frame(
    opened, stored, relay
):
    await anna_of_every_kind(stored)

    frames = await frames_of(relay, 2, 3, 4, 5)

    assert frames == ENTRIES[1:]
    assert holds_no_event(frames)


async def test_a_row_stored_before_kind_is_sent_as_the_customers_or_the_front_desks_words(
    client, stored, relay
):
    """The page's safe reading: an inbound row of no kind is the customer's, and an outbound one
    is shown in the front desk's element with no marker, never as a record."""
    await stored.message(1, 1, "inbound", "Hello")
    await stored.message(1, 2, "outbound", "Proposal QFREML-1 is ready, with 1 option.")
    older = [
        {"seq": 1, "kind": "customer", "text": "Hello"},
        {
            "seq": 2,
            "kind": "agent",
            "text": "Proposal QFREML-1 is ready, with 1 option.",
            "sent": [],
        },
    ]

    read = await client.get("/customers/anna/messages")
    frames = await frames_of(relay, 2)

    assert read.json() == {"messages": older}
    assert frames == older[1:]


async def test_a_line_forged_by_the_model_arrives_as_its_words_with_no_marker_and_no_part(
    opened, stored, relay
):
    """The model writes code's line of a choice passed on and calls nothing: its row is an
    `agent` entry with no `sent` item, and its frame holds no marker's field and no part."""
    forged = "Passed on to the booking desk: your choice of option 2 of proposal QFREML-1."
    await stored.agent(1, 2, forged)

    (frame,) = await frames_of(relay, 2)

    assert frame == {"seq": 2, "kind": "agent", "text": forged, "sent": []}


async def test_an_invalid_front_desk_message_ends_as_a_poison_pill_and_signals_nothing(
    opened, broker, relay
):
    await served.subscribe(broker)
    delivering = asyncio.create_task(broker.run())
    try:
        await broker.publish(CHAT_FRONT_DESK_SENT, "FrontDesk", {"customer_id": 1})
        await broker.settled()
    finally:
        delivering.cancel()

    [(event, _)] = broker.poisoned
    assert event.type == CHAT_FRONT_DESK_SENT
    assert broker.failed == []
    assert relay.signals == []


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
