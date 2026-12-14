"""The PostgreSQL relay against a running database, named by STATE_STORE_URL: a signal crosses
from the replica handling a reply to the replica holding the socket."""

import asyncio
import os
from uuid import uuid4

import pytest
from chat_channel.postgres_live_relay import PostgresLiveRelay
from sockets import Socket

pytestmark = pytest.mark.postgres


async def test_a_signal_crosses_from_one_connection_to_another():
    url, channel = os.environ["STATE_STORE_URL"], f"chat:{uuid4().hex[:6]}"
    async with PostgresLiveRelay(url) as holding_the_socket, PostgresLiveRelay(url) as handling_the_reply:  # fmt: skip
        async with holding_the_socket.stream(channel) as signals:
            await handling_the_reply.publish(channel, {"seq": 12})
            received = await asyncio.wait_for(anext(signals), timeout=5)

    assert received == {"seq": 12}


@pytest.fixture
async def relay():
    """The relay of the replica holding the socket, on PostgreSQL."""
    async with PostgresLiveRelay(os.environ["STATE_STORE_URL"]) as holding_the_socket:
        yield holding_the_socket


async def test_a_signal_published_right_after_the_socket_opens_reaches_it(opened):
    async with PostgresLiveRelay(os.environ["STATE_STORE_URL"]) as handling_the_reply:
        async with Socket("anna") as socket:
            assert (await socket.received())["type"] == "websocket.accept"
            await handling_the_reply.publish("chat:1", {"typing": True})
            typing = await socket.frame()

    assert typing == {"typing": True}
