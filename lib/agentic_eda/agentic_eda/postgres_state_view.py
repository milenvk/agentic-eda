"""PostgreSQL adapter for the StateView: committed rows of one state table, read with ``@>``."""

from psycopg import sql
from psycopg.types.json import Jsonb

from .postgres_journal import PostgresJournal
from .state_view import require_a_count, require_json_scalars


class PostgresStateView:
    """The view over a state table in one schema, through a Journal of its own."""

    def __init__(self, conninfo: str, table: str, client_name: str = "agentic_eda", schema: str = "public") -> None:  # fmt: skip
        self._journal = PostgresJournal(conninfo, client_name=client_name, schema=schema)
        self._table = sql.Identifier(table)

    async def __aenter__(self) -> "PostgresStateView":
        await self._journal._pool.open()  # a reader creates nothing: no schema, no table
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self._journal.__aexit__(*exc_info)

    async def get(self, id: int) -> dict | None:
        async with self._journal.connection() as connection:
            selected = await connection.execute(
                sql.SQL("SELECT state FROM {table} WHERE id = %s AND version > 0").format(table=self._table),  # fmt: skip
                (id,),
            )
            row = await selected.fetchone()
            return None if row is None else row[0]

    async def find(self, *, last: int | None = None, **values) -> list[dict]:
        require_a_count(last)
        require_json_scalars(values)
        async with self._journal.connection() as connection:
            if last is None:
                selected = await connection.execute(
                    sql.SQL(
                        "SELECT state FROM {table} WHERE version > 0 AND state @> %s ORDER BY id"
                    ).format(table=self._table),
                    (Jsonb(values),),
                )
                return [row[0] for row in await selected.fetchall()]
            # The newest, read from the end, then put back in the order they were created.
            selected = await connection.execute(
                sql.SQL(
                    "SELECT state FROM {table} WHERE version > 0 AND state @> %s ORDER BY id DESC LIMIT %s"
                ).format(table=self._table),
                (Jsonb(values), last),
            )
            return [row[0] for row in await selected.fetchall()][::-1]
