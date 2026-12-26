"""The app over in-memory ports, and a client calling its routes.

The Front Desk's rows are written as plain documents through the store's own port, so a view
shows them as committed. The suite runs twice: with no database, and with PostgreSQL. A test
marked `postgres` needs the database named by `STATE_STORE_URL`. Without the variable it is
skipped; with it, every one of them must run, and a skipped one fails the run.
"""

import os

import httpx
import pytest
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.memory_state_store import InMemoryStateStore
from agentic_eda.memory_state_view import InMemoryStateView
from sms_channel import app as served

HAS_A_DATABASE = "STATE_STORE_URL" in os.environ
skipped_with_a_database: list[str] = []


def pytest_collection_modifyitems(items):
    if HAS_A_DATABASE:
        return
    no_database = pytest.mark.skip(reason="no database: STATE_STORE_URL is not set")
    for item in items:
        if "postgres" in item.keywords:
            item.add_marker(no_database)


def pytest_runtest_logreport(report):
    if HAS_A_DATABASE and report.skipped and "postgres" in report.keywords:
        skipped_with_a_database.append(report.nodeid)


def pytest_sessionfinish(session):
    if skipped_with_a_database:
        print(f"\nskipped although a database is there: {skipped_with_a_database}")
        session.exitstatus = 1


ANNA = {"customer_id": 1, "phone": "+14155550101", "full_name": "Anna Morales"}
DAVID = {"customer_id": 2, "phone": "+14155550102", "full_name": "David Chen"}


class Stored:
    """The Front Desk's tables `customers` and `messages`, written as plain documents."""

    def __init__(self, customers, messages) -> None:
        self.customers, self.messages = customers, messages

    async def _write(self, store, document: dict, event_id: str) -> None:
        id = await store.create(event_id)
        await store.commit(id, document, 0, event_id)

    async def customer(self, document: dict) -> None:
        await self._write(self.customers, document, f"seed:customer:{document['phone']}")

    async def message(self, seq: int, kind: str, content: str, **fields) -> None:
        """One stored entry, Anna's and by SMS unless `fields` says otherwise, with the fields of
        its kind given in `fields`."""
        document = {
            "customer_id": 1,
            "seq": seq,
            "created_at": f"2030-01-01T10:{seq % 60:02d}:00Z",
            "channel": "sms",
            "direction": "inbound" if kind == "customer" else "outbound",
            "kind": kind,
            "content": content,
            "correlation_id": f"workflow-{seq}",
            **fields,
        }
        await self._write(self.messages, document, f"message-{document['customer_id']}-{seq}")


@pytest.fixture
async def stored() -> Stored:
    tables = Stored(InMemoryStateStore("customers"), InMemoryStateStore("messages"))
    await tables.customer(ANNA)
    await tables.customer(DAVID)
    return tables


@pytest.fixture
def broker() -> InMemoryBroker:
    return InMemoryBroker()


@pytest.fixture
def opened(monkeypatch, stored, broker) -> None:
    """The app's ports, set as its lifespan would open them."""
    directory = served.CustomerDirectory(InMemoryStateView(stored.customers))
    monkeypatch.setattr(served.opened, "broker", broker)
    monkeypatch.setattr(served.opened, "directory", directory)
    monkeypatch.setattr(served.opened, "messages", InMemoryStateView(stored.messages))


def calling() -> httpx.AsyncClient:
    """A client of the app's routes."""
    transport = httpx.ASGITransport(app=served.app)
    return httpx.AsyncClient(transport=transport, base_url="http://sms-channel")


@pytest.fixture
async def client(opened):
    async with calling() as routes:
        yield routes
