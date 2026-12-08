"""The LiveRelay port: a signal from one process to whichever process holds a live connection.

A reply for a customer is handled by one replica of a channel, and the customer's browser
is connected to any replica. The relay carries a short signal between them: "message 12 of
this customer is stored". It is not the broker: a signal nobody is listening for is lost,
and that is fine, because the content is a stored message and a browser that reconnects
reads it from the store. A payload is therefore never content: a position and a few short
fields, small enough for every backend.

This module is the port alone. The PostgreSQL adapter is in ``postgres_live_relay`` and the
in-memory one in ``memory_live_relay``.
"""

from collections.abc import AsyncIterator
from typing import Protocol


class LiveRelay(Protocol):
    async def publish(self, channel_key: str, payload: dict) -> None:
        """Signal everyone streaming this channel now. Nobody listening is not an error."""
        ...

    def stream(self, channel_key: str) -> AsyncIterator[dict]:
        """The channel's signals, as they come, until the caller stops iterating."""
        ...
