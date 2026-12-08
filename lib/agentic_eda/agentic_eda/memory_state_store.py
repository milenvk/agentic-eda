"""In-memory adapter for the StateStore port, for tests and nothing else.

A store writes through a journal, as the PostgreSQL store does: the journal given to it,
shared with the component's other stores, or else one of its own. Its handled-event notes are the
journal's, under the label of the store's table.
"""

from .journal import handled_label
from .state import StaleVersion


class InMemoryStateStore:
    def __init__(self, table: str = "states", journal=None) -> None:
        if journal is None:
            from .memory_journal import InMemoryJournal

            journal = InMemoryJournal(state_table=None)
        self._table = table
        self._journal = journal
        self.rows: dict[int, dict] = {}  # id -> {"request_event_id", "state", "version"}
        journal.join(self)

    @property
    def handled_events(self) -> frozenset[tuple[int, str]]:
        """The events recorded against this table's states, as ``(id, event_id)``: for a test to read."""
        label = handled_label(self._journal.client_name, self._table)
        return frozenset(
            (int(scope_id), event_id)
            for noted, scope_id, event_id in self._journal.handled_events
            if noted == label
        )

    async def create(self, request_event_id: str) -> int:
        for id, row in self.rows.items():
            if row["request_event_id"] == request_event_id:
                return id
        id = max(self.rows, default=0) + 1
        self.rows[id] = {"request_event_id": request_event_id, "state": {}, "version": 0}
        return id

    async def load(self, id: int) -> tuple[dict, int] | None:
        row = self.rows.get(id)
        return None if row is None else (dict(row["state"]), row["version"])

    async def handled(self, id: int, event_id: str) -> bool:
        return await self._journal.handled(self._table, id, event_id)

    async def commit(self, id: int, state: dict, expected_version: int, event_id: str) -> None:
        async with self._journal.transaction():
            row = self.rows[id]
            if row["version"] != expected_version:
                raise StaleVersion(f"state {id} is at version {row['version']}, not {expected_version}")  # fmt: skip
            row["state"] = dict(state)
            row["version"] += 1
            if not await self._journal.record_handled(self._table, id, event_id):
                # Another delivery of the event committed it after this one's handled check.
                raise StaleVersion(f"event {event_id} was already handled for state {id}")
