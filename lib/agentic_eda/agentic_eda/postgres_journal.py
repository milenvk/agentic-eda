"""PostgreSQL adapter for the Journal: one schema of one database, and one transaction over it.

Every statement here is PostgreSQL's own. The port, in ``journal``, names no database.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar

from psycopg import AsyncConnection, sql
from psycopg_pool import AsyncConnectionPool

from .journal import handled_label

_HANDLED_EVENTS = """
CREATE TABLE IF NOT EXISTS handled_events (
    namespace TEXT NOT NULL,
    scope_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    PRIMARY KEY (namespace, scope_id, event_id)
)
"""


class PostgresJournal:
    """One schema of one PostgreSQL database, for one component.

    ``schema`` keeps a component's tables apart from another's in the same database, and
    is created on first use. ``client_name`` names the component in the labels of its
    handled events.
    """

    def __init__(self, conninfo: str, *, client_name: str = "agentic_eda", schema: str = "public") -> None:  # fmt: skip
        self.client_name = client_name
        # The stores written through this journal, set by ``connect.journal``: the
        # component's state store, and the store of the states created with it, if any.
        self.state_store = None
        self.created_store = None
        self._schema = sql.Identifier(schema)
        self._pool = AsyncConnectionPool(
            conninfo, open=False, configure=self._in_its_schema, kwargs={"application_name": client_name}
        )  # fmt: skip
        # The transaction running in this task, if any: the stores find it here and join it.
        self._transaction: ContextVar[AsyncConnection | None] = ContextVar("transaction", default=None)  # fmt: skip

    async def _in_its_schema(self, connection: AsyncConnection) -> None:
        """Every connection of the pool reads and writes the component's schema, unqualified."""
        await connection.set_autocommit(True)  # a setting, not a transaction to leave open
        await connection.execute(sql.SQL("SET search_path TO {}").format(self._schema))
        await connection.set_autocommit(False)

    async def open(self) -> None:
        """Open the connections and create nothing: all a reader of the schema needs."""
        await self._pool.open()

    async def __aenter__(self) -> "PostgresJournal":
        await self.open()
        async with self.connection() as connection:
            await connection.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(self._schema))
            await connection.execute(_HANDLED_EVENTS)
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self._pool.close()

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[None]:
        """Everything the stores write inside the block is committed together, or not at all.

        A block inside a block joins the outer one, so a store's own write is the same call
        with or without a transaction around it.
        """
        if self._transaction.get() is not None:
            yield
            return
        async with self._pool.connection() as connection, connection.transaction():
            token = self._transaction.set(connection)
            try:
                yield
            finally:
                self._transaction.reset(token)

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[AsyncConnection]:
        """The running transaction's connection, or one of the pool's for a single call."""
        running = self._transaction.get()
        if running is not None:
            yield running
            return
        async with self._pool.connection() as connection:
            yield connection

    async def handled(self, table: str, scope_id: int, event_id: str) -> bool:
        async with self.connection() as connection:
            selected = await connection.execute(
                "SELECT 1 FROM handled_events WHERE namespace = %s AND scope_id = %s AND event_id = %s",
                (handled_label(self.client_name, table), str(scope_id), event_id),
            )
            return await selected.fetchone() is not None

    async def record_handled(self, table: str, scope_id: int, event_id: str) -> bool:
        async with self.connection() as connection:
            inserted = await connection.execute(
                "INSERT INTO handled_events (namespace, scope_id, event_id) VALUES (%s, %s, %s) "
                "ON CONFLICT (namespace, scope_id, event_id) DO NOTHING RETURNING 1",
                (handled_label(self.client_name, table), str(scope_id), event_id),
            )
            return await inserted.fetchone() is not None  # no row: the note was already there
