"""The app's own lifespan over PostgreSQL: its two views read the Front Desk's tables, a phone
number finds its customer, and an entry sent is read from its stored row."""

import logging
import os
from contextlib import asynccontextmanager
from uuid import uuid4

import pytest
from agentic_eda import connect
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.postgres_state_store import PostgresStateStore
from agentic_eda.publishing import publish_fact
from conftest import ANNA, DAVID, Stored, calling
from sms_channel import app as served
from travel_agency.events.customer import SmsFrontDeskSent

pytestmark = pytest.mark.postgres


@pytest.fixture
async def on_postgres(monkeypatch):
    """The app running on a schema of its own, with Anna and David stored; the broker in memory."""
    url, schema = os.environ["STATE_STORE_URL"], f"s_{uuid4().hex[:8]}"
    monkeypatch.setenv("STATE_STORE_SCHEMA", schema)
    broker = InMemoryBroker()

    @asynccontextmanager
    async def event_broker(client_name, start="now"):
        yield broker

    monkeypatch.setattr(connect, "event_broker", event_broker)
    async with (
        PostgresStateStore(url, "customers", "FrontDesk", schema=schema) as customers,
        PostgresStateStore(url, "messages", "FrontDesk", schema=schema) as messages,
    ):
        stored = Stored(customers, messages)
        await stored.customer(ANNA)
        await stored.customer(DAVID)
        async with served.app.router.lifespan_context(served.app):
            yield stored, broker


async def test_a_text_finds_its_customer_and_a_phone_shows_its_own_entries(on_postgres, caplog):
    stored, broker = on_postgres
    caplog.set_level(logging.INFO)
    body = {"message_id": "m-1", "from_phone": DAVID["phone"], "text": "Rome in May?"}
    async with calling() as client:
        assert (await client.post("/webhooks/sms", json=body)).json() == {"accepted": True}
        unknown = {**body, "from_phone": "+14155550199"}
        assert (await client.post("/webhooks/sms", json=unknown)).json()["accepted"] is False
        (event,) = broker.published
        assert event.data["customer_id"] == 2

        await stored.message(1, "customer", "Rome in May?", customer_id=2)
        await stored.message(2, "agent", "On the chat.", customer_id=2, channel="chat", sent=[])
        await stored.message(3, "agent", "Which dates?", customer_id=2, sent=[])
        fact = SmsFrontDeskSent(
            customer_id=2, seq=3, to_phone=DAVID["phone"], text="Which dates?", kind="agent"
        )
        await publish_fact(broker, "FrontDesk", fact, {"correlationid": event.id})
        await broker.settled()
        shown = (await client.get(f"/phones/{DAVID['phone']}/messages")).json()["messages"]

    assert broker.failed == [] and broker.unprocessable == []
    assert [each["seq"] for each in shown] == [1, 3]
    sent = [r.getMessage() for r in caplog.records if r.getMessage().startswith("sent to")]
    assert sent == [f"sent to {DAVID['phone']} from 'Travel Agency front desk': 'Which dates?'"]
