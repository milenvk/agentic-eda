"""The app over in-memory ports, and a client calling its HTTP routes (a socket: `sockets.py`).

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
from chat_channel import app as served
from chat_channel.memory_live_relay import InMemoryLiveRelay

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


ANNA = {"customer_id": 1, "web_account_id": "anna", "full_name": "Anna Morales"}
DAVID = {"customer_id": 2, "web_account_id": "david", "full_name": "David Chen"}
# The Front Desk's label for each source of a quoted part, in a record's whole text.
SOURCES = {
    "booking_desk": "From the booking desk",
    "destination_desk": "From the destination desk",
    "support_desk": "From the support desk",
}


class Stored:
    """The Front Desk's tables `customers` and `messages`, written as plain documents."""

    def __init__(self) -> None:
        self.customers = InMemoryStateStore("customers")
        self.messages = InMemoryStateStore("messages")

    async def customer(self, document: dict) -> None:
        id = await self.customers.create(f"seed:customer:{document['web_account_id']}")
        await self.customers.commit(id, document, 0, f"seed:customer:{document['web_account_id']}")

    async def message(
        self, customer_id: int, seq: int, direction: str, content: str, **fields
    ) -> None:
        """One stored message, with the fields of the Front Desk's `Message`: those of its kind,
        given in `fields`, or none, as a row stored before `kind`."""
        id = await self.messages.create(f"message-{len(self.messages.rows) + 1}")
        document = {
            "customer_id": customer_id,
            "seq": seq,
            "created_at": f"2030-01-01T10:{seq:02d}:00Z",
            "channel": "chat",
            "direction": direction,
            "content": content,
            "correlation_id": f"workflow-{seq}",
            **fields,
        }
        await self.messages.commit(id, document, 0, f"message-{id}")

    async def said(self, customer_id: int, seq: int, words: str) -> None:
        """The customer's words."""
        await self.message(customer_id, seq, "inbound", words, kind="customer")

    async def agent(self, customer_id: int, seq: int, words: str, *sent: dict) -> None:
        """The model's words of a turn, with each request sent by the turn."""
        await self.message(customer_id, seq, "outbound", words, kind="agent", sent=list(sent))

    async def record(self, customer_id: int, seq: int, parts: list[dict], **fields) -> None:
        """A record written by code, its text the parts as the Front Desk joins them."""
        content = "\n".join(
            part["text"]
            if part["quoted_from"] is None
            else f"{SOURCES[part['quoted_from']]}: {part['text']}"
            for part in parts
        )
        await self.message(
            customer_id, seq, "outbound", content, kind="record", parts=parts, **fields
        )


class RecordedRelay(InMemoryLiveRelay):
    """The in-memory relay, recording each signal with the number of events published
    before it."""

    def __init__(self, broker: InMemoryBroker) -> None:
        super().__init__()
        self._broker = broker
        self.signals: list[tuple[str, dict, int]] = []

    async def publish(self, channel_key: str, payload: dict) -> None:
        self.signals.append((channel_key, payload, len(self._broker.published)))
        await super().publish(channel_key, payload)


@pytest.fixture
async def stored() -> Stored:
    tables = Stored()
    await tables.customer(ANNA)
    await tables.customer(DAVID)
    return tables


@pytest.fixture
def broker() -> InMemoryBroker:
    return InMemoryBroker()


@pytest.fixture
def relay(broker) -> RecordedRelay:
    return RecordedRelay(broker)


@pytest.fixture
def opened(monkeypatch, stored, broker, relay) -> None:
    """The app's ports, set as its lifespan would open them."""
    monkeypatch.setattr(served.opened, "broker", broker)
    monkeypatch.setattr(served.opened, "directory", served.CustomerDirectory(InMemoryStateView(stored.customers)))  # fmt: skip
    monkeypatch.setattr(served.opened, "messages", InMemoryStateView(stored.messages))
    monkeypatch.setattr(served.opened, "relay", relay)


@pytest.fixture
async def client(opened):
    transport = httpx.ASGITransport(app=served.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://chat-channel") as calling:
        yield calling
