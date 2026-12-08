"""In-memory adapter for the Journal, for tests and nothing else.

It holds the component's in-memory state store and, for an agent that creates states with
its aggregate, the store of their table. Its transaction puts every store on it and the
handled-event notes back as they were when the block fails, as a database would.
"""

import copy
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar

from .journal import handled_label
from .memory_state_store import InMemoryStateStore


class InMemoryJournal:
    """The journal and the stores on it: ``state_table`` names the store of the aggregate,
    ``created_table`` the store of the states created with it. A store made on its own,
    with no journal given, writes through a journal of its own, made with ``state_table=None``.
    """

    def __init__(self, client_name: str = "agentic_eda", state_table: str | None = "states", created_table: str | None = None) -> None:  # fmt: skip
        self.client_name = client_name
        self.handled_events: set[tuple[str, str, str]] = set()  # (label, scope_id, event_id)
        self._stores: list[InMemoryStateStore] = []
        self._inside: ContextVar[bool] = ContextVar("inside", default=False)
        self.state_store = None if state_table is None else InMemoryStateStore(state_table, journal=self)  # fmt: skip
        self.created_store = None if created_table is None else InMemoryStateStore(created_table, journal=self)  # fmt: skip

    def join(self, store: InMemoryStateStore) -> None:
        """A store writing through this journal: its rows are put back with the notes."""
        self._stores.append(store)

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[None]:
        if self._inside.get():  # a block inside a block joins the outer one
            yield
            return
        before = copy.deepcopy((self.handled_events, [store.rows for store in self._stores]))
        token = self._inside.set(True)
        try:
            yield
        except BaseException:
            self.handled_events, rows = before
            for store, kept in zip(self._stores, rows, strict=True):
                store.rows = kept
            raise
        finally:
            self._inside.reset(token)

    async def handled(self, table: str, scope_id: int, event_id: str) -> bool:
        return (handled_label(self.client_name, table), str(scope_id), event_id) in self.handled_events

    async def record_handled(self, table: str, scope_id: int, event_id: str) -> bool:
        note = (handled_label(self.client_name, table), str(scope_id), event_id)
        if note in self.handled_events:
            return False
        self.handled_events.add(note)
        return True
