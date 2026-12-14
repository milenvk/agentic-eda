"""The app's two views over in-memory stores, and a client calling its REST routes.

Each document is committed through the store's own port, as the Booking agent's activator
commits it, so a view shows it as committed. TripsView's clock is set to `documents.NOW`.
"""

from collections.abc import Callable

import httpx
import pytest
from agentic_eda.memory_state_store import InMemoryStateStore
from agentic_eda.memory_state_view import InMemoryStateView
from documents import NOW
from trips_view import app as served
from trips_view import trips


class Stored:
    """The tables `trips` and `plans`, as the Booking agent commits them."""

    def __init__(self) -> None:
        self.trips = InMemoryStateStore("trips")
        self.plans = InMemoryStateStore("plans")

    async def trip(self, document: Callable[[int], dict]) -> int:
        """Commit the Trip built for the next id of the table, and return that id."""
        trip_id = await self.trips.create(f"request-{len(self.trips.rows) + 1}")
        await self.trips.commit(trip_id, document(trip_id), 0, f"event-{trip_id}")
        return trip_id

    async def plan(self, document: dict) -> None:
        plan_id = await self.plans.create(f"answer-{len(self.plans.rows) + 1}")
        await self.plans.commit(plan_id, document, 0, f"answer-{plan_id}")


@pytest.fixture
def stored(monkeypatch) -> Stored:
    tables = Stored()
    monkeypatch.setattr(served.views, "trips", InMemoryStateView(tables.trips))
    monkeypatch.setattr(served.views, "plans", InMemoryStateView(tables.plans))
    monkeypatch.setattr(trips, "now", lambda: NOW)
    return tables


@pytest.fixture
async def client(stored):
    transport = httpx.ASGITransport(app=served.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://trips-view") as calling:
        yield calling
