"""PostgreSQL adapter for the LiveRelay, on LISTEN and NOTIFY."""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from psycopg import AsyncConnection, sql


class PostgresLiveRelay:
    """The relay on PostgreSQL's LISTEN and NOTIFY: no table, and nothing kept.

    A stream holds a connection of its own for as long as its context is entered, since a
    LISTEN holds for the session of the connection running it. The publishing connection is
    opened once and never again, so after a restart of the database the chat channel is
    restarted too.
    """

    def __init__(self, conninfo: str) -> None:
        self._conninfo = conninfo
        self._publishing: AsyncConnection | None = None

    async def __aenter__(self) -> "PostgresLiveRelay":
        self._publishing = await AsyncConnection.connect(self._conninfo, autocommit=True)
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self._publishing.close()

    async def publish(self, channel_key: str, payload: dict) -> None:
        await self._publishing.execute("SELECT pg_notify(%s, %s)", (channel_key, json.dumps(payload)))  # fmt: skip

    @asynccontextmanager
    async def stream(self, channel_key: str) -> AsyncIterator[AsyncIterator[dict]]:
        async with await AsyncConnection.connect(self._conninfo, autocommit=True) as listening:
            await listening.execute(sql.SQL("LISTEN {}").format(sql.Identifier(channel_key)))
            notifications = listening.notifies()
            try:
                yield (json.loads(notification.payload) async for notification in notifications)
            finally:
                await notifications.aclose()  # it holds the connection's lock until closed
