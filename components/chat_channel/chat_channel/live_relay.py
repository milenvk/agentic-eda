"""The LiveRelay port: a signal from one replica of the chat channel to the replicas holding a
customer's sockets.

The event of a stored entry, a reply or the customer's own message, is handled by one replica of
the channel, and the customer's browser is connected to any replica. The relay carries a short signal between them: "message 12 of
this customer is stored". It is not the broker: a signal with nobody listening is lost, and
that is fine, because the content is a stored message, and a browser connecting again reads it
from the store. A payload is therefore never content: a position and a few short fields, small
enough for every backend.

This module is the port alone. The PostgreSQL adapter is in ``postgres_live_relay`` and the
in-memory one in ``memory_live_relay``.
"""

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager
from typing import Protocol


class LiveRelay(Protocol):
    async def publish(self, channel_key: str, payload: dict) -> None:
        """Signal every stream of this channel open now. A channel with no stream is no error."""
        ...

    def stream(self, channel_key: str) -> AbstractAsyncContextManager[AsyncIterator[dict]]:
        """A subscription to the channel, and the iterator of its signals as they come.

        The subscription is in place once the context is entered: a signal published after
        that point is kept for the iterator, even before the first read. Leaving the context
        ends the subscription.
        """
        ...
