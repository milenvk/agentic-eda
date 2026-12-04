"""The PostgreSQL adapter against a running database, named by STATE_STORE_URL.

Skipped without one: the chapter's `compose.tests.yaml` runs this file with a database.
"""

import asyncio
import os
from contextlib import asynccontextmanager
from uuid import uuid4

import pytest
from pydantic import BaseModel

from agentic_eda import connect, eda
from agentic_eda.activator import Activator
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.postgres_state_store import PostgresStateStore
from agentic_eda.state import StaleVersion

pytestmark = pytest.mark.skipif("STATE_STORE_URL" not in os.environ, reason="no database")


@pytest.fixture
async def store():
    # A table per test, so the suite runs against a database that keeps its rows.
    table = f"states_{uuid4().hex[:8]}"
    async with PostgresStateStore(os.environ["STATE_STORE_URL"], table, "tests") as opened:
        yield opened


async def test_a_request_creates_its_state_once(store):
    request = str(uuid4())
    id = await store.create(request)
    assert await store.create(request) == id
    assert await store.create(str(uuid4())) != id
    assert await store.load(id) == ({}, 0)
    assert await store.load(10**6) is None


async def test_a_commit_writes_the_state_and_records_its_cause_in_one_transaction(store):
    id = await store.create(str(uuid4()))
    await store.commit(id, {"status": "requested", "trip_id": id}, 0, "ev-1")

    assert await store.load(id) == ({"status": "requested", "trip_id": id}, 1)
    assert await store.handled(id, "ev-1") and not await store.handled(id, "ev-2")
    with pytest.raises(StaleVersion):
        await store.commit(id, {"status": "planning"}, 0, "ev-2")
    assert not await store.handled(id, "ev-2")  # the refused commit recorded nothing


# --- two replicas of one writer on one table: the conflict the version check resolves

PAGE_VIEWED = "site.PageViewed"
VIEW_COUNTED = "site.ViewCounted"


@eda.event(PAGE_VIEWED, order_per="page_id")
class PageViewed(eda.EventContract):
    page_id: int


@eda.event(VIEW_COUNTED, order_per="page_id")
class ViewCounted(eda.EventContract):
    page_id: int
    views: int


class Page(BaseModel):
    page_id: int
    views: int = 0


async def test_two_replicas_on_one_state_resolve_their_conflict_by_a_rerun(store, monkeypatch):
    """Each replica gets one event of the same page, as two topics of one key can reach two
    replicas. The first loads and waits; the second commits; the first's commit is refused,
    and its rerun counts on top of the committed state. No view is lost and none is stated twice."""
    page_id = await store.create("seed")
    await store.commit(page_id, {"page_id": page_id, "views": 0}, 0, "seed")
    brokers = {"first": InMemoryBroker(), "second": InMemoryBroker()}
    replicas = iter(brokers.values())
    first_has_loaded, second_has_committed = asyncio.Event(), asyncio.Event()
    runs = {"first": 0, "second": 0}

    @asynccontextmanager
    async def next_broker(client_name, start="now"):
        yield next(replicas)

    @asynccontextmanager
    async def shared_store(client_name):
        yield store

    monkeypatch.setattr(connect, "event_broker", next_broker)
    monkeypatch.setattr(connect, "state_store", shared_store)

    def replica(name: str) -> Activator:
        async def count(view):
            page = eda.activation().state
            runs[name] += 1
            if name == "first" and runs[name] == 1:
                first_has_loaded.set()
                await second_has_committed.wait()  # the model call, during which the other commits
            page.views += 1
            return ViewCounted(page_id=page.page_id, views=page.views)

        return Activator(
            count,
            consumes=eda.consumes(PageViewed),
            produces=eda.produces(ViewCounted),
            # A view creates no page: the state is declared writable by naming a creator
            # that this test never sends.
            state=eda.state(Page, key="page_id", created_by=[PageOpened]),
            source="ViewCounter",
        )

    async with replica("first").running(), replica("second").running():
        await brokers["first"].publish(PAGE_VIEWED, "Site", {"page_id": page_id}, id=f"view-a-{page_id}")  # fmt: skip
        await first_has_loaded.wait()
        await brokers["second"].publish(PAGE_VIEWED, "Site", {"page_id": page_id}, id=f"view-b-{page_id}")  # fmt: skip
        await brokers["second"].settled()
        second_has_committed.set()
        await brokers["first"].settled()

    assert runs == {"first": 2, "second": 1}  # one refused commit, one rerun
    assert await store.load(page_id) == ({"page_id": page_id, "views": 2}, 3)
    (counted_by_second,) = brokers["second"].of_type(VIEW_COUNTED)
    (counted_by_first,) = brokers["first"].of_type(VIEW_COUNTED)  # stated once, after the rerun
    assert (counted_by_second.data["views"], counted_by_first.data["views"]) == (1, 2)
    assert brokers["first"].failed == [] and brokers["second"].failed == []


@eda.event("site.PageOpened")
class PageOpened(eda.EventContract):
    address: str
