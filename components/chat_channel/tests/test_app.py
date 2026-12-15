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
        await stored.message(customer, seq, direction, content)

    latest = await client.get("/customers/anna/messages", params={"last": 3})
    every = await client.get("/customers/anna/messages")

    assert latest.status_code == 200, latest.text
    assert [message["seq"] for message in latest.json()["messages"]] == [3, 4, 5]
    assert latest.json()["messages"][0] == {
        "seq": 3,
        "direction": "inbound",
        "content": "Lisbon",
        "created_at": "2030-01-01T10:03:00Z",
    }
    assert [message["seq"] for message in every.json()["messages"]] == [1, 2, 3, 4, 5]


async def test_two_front_desk_messages_delivered_out_of_seq_order_reach_the_socket_as_two_frames_each_holding_its_seq(
    opened, stored, broker
):
    await stored.message(1, 1, "inbound", WORDS)
    await stored.message(1, 2, "outbound", "Which dates suit you?")
    await stored.message(1, 3, "outbound", "Trip #1 is opened.")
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
        {"seq": 3, "text": "Trip #1 is opened."},
        {"seq": 2, "text": "Which dates suit you?"},
    ]
    assert broker.failed == []


async def test_a_relay_payload_holds_no_text(opened, stored, broker, relay):
    reply = "Your trip to Lisbon is ready to approve."
    await stored.message(1, 2, "outbound", reply)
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
    await stored.message(1, 2, "outbound", "Your trip to Lisbon is ready to approve.")
    await stored.message(2, 2, "outbound", "Your trip to Kyoto is ready to approve.")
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

    assert frames == [{"seq": 2, "text": "Your trip to Lisbon is ready to approve."}] * 2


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
