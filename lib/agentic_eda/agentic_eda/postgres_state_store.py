"""PostgreSQL adapter for the StateStore port.

The state table, named by the component's configuration (``trips`` for the Booking agent),
holds one row per state: a serial ``id``, the ``request_event_id`` that created it under a
unique index, the ``version``, and the ``state`` document as JSONB, with the document's
``status`` copied into a column for anyone reading the table. The events that changed a
state are recorded in ``handled_events``, which the Journal keeps for every store of the
component under the label of each store's table, and that is how a redelivered event is
recognised. A second table of the component, holding the states created with its
aggregate, is a second store on the same Journal, the table being a parameter of each.

The tables are created on first use if they are missing, inside the component's schema.
Creation is safe for one process at a time: two processes creating one missing table at
once fail one of them, so a component with replicas creates its tables in a step of its own
before any replica starts.
"""

from psycopg import sql
from psycopg.types.json import Jsonb

from .postgres_journal import PostgresJournal
from .state import StaleVersion

_STATES = """
CREATE TABLE IF NOT EXISTS {table} (
    id SERIAL PRIMARY KEY,
    request_event_id TEXT NOT NULL UNIQUE,
    version INTEGER NOT NULL DEFAULT 0,
    state JSONB NOT NULL DEFAULT '{{}}',
    status TEXT GENERATED ALWAYS AS (state->>'status') STORED
)
"""


class PostgresStateStore:
    """The store of one table over a Journal: its own, or one shared with the component's other stores.

    Given a database address, the store opens a Journal of its own and closes it on the way
    out. Given a Journal, it writes through that one, and a commit made inside the Journal's
    transaction is committed with the transaction's other writes.
    """

    def __init__(
        self,
        conninfo: str | None = None,
        table: str | None = None,
        client_name: str = "agentic_eda",
        schema: str = "public",
        *,
        journal: PostgresJournal | None = None,
    ) -> None:
        if table is None:
            raise TypeError("name the store's table")
        self._owns_its_journal = journal is None
        self._journal = journal or PostgresJournal(conninfo, client_name=client_name, schema=schema)
        self._table_name = table
        self._table = sql.Identifier(table)

    async def __aenter__(self) -> "PostgresStateStore":
        if self._owns_its_journal:
            await self._journal.__aenter__()
        async with self._journal.connection() as connection:
            await connection.execute(sql.SQL(_STATES).format(table=self._table))
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        if self._owns_its_journal:
            await self._journal.__aexit__(*exc_info)

    async def create(self, request_event_id: str) -> int:
        async with self._journal.connection() as connection:
            inserted = await connection.execute(
                sql.SQL(
                    "INSERT INTO {table} (request_event_id) VALUES (%s) "
                    "ON CONFLICT (request_event_id) DO NOTHING RETURNING id"
                ).format(table=self._table),
                (request_event_id,),
            )
            row = await inserted.fetchone()
            if row is None:  # the request already created its state
                found = await connection.execute(
                    sql.SQL("SELECT id FROM {table} WHERE request_event_id = %s").format(
                        table=self._table
                    ),
                    (request_event_id,),
                )
                row = await found.fetchone()
            return row[0]

    async def load(self, id: int) -> tuple[dict, int] | None:
        async with self._journal.connection() as connection:
            selected = await connection.execute(
                sql.SQL("SELECT state, version FROM {table} WHERE id = %s").format(
                    table=self._table
                ),
                (id,),
            )
            row = await selected.fetchone()
            return None if row is None else (row[0], row[1])

    async def handled(self, id: int, event_id: str) -> bool:
        return await self._journal.handled(self._table_name, id, event_id)

    async def commit(self, id: int, state: dict, expected_version: int, event_id: str) -> None:
        async with self._journal.transaction(), self._journal.connection() as connection:
            updated = await connection.execute(
                sql.SQL(
                    "UPDATE {table} SET state = %s, version = version + 1 "
                    "WHERE id = %s AND version = %s"
                ).format(table=self._table),
                (Jsonb(state), id, expected_version),
            )
            if updated.rowcount != 1:
                raise StaleVersion(f"state {id} is no longer at version {expected_version}")
            if not await self._journal.record_handled(self._table_name, id, event_id):
                # Another delivery of the event committed it after this one's handled check.
                raise StaleVersion(f"event {event_id} was already handled for state {id}")
