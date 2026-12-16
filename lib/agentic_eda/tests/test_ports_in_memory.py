"""The ports beside the state store, on their in-memory adapters: what each one promises."""

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from agentic_eda import broker as port
from agentic_eda.broker import filled, handlers_for
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.memory_journal import InMemoryJournal
from agentic_eda.memory_state_store import InMemoryStateStore
from agentic_eda.memory_state_view import InMemoryStateView
from agentic_eda.state import StaleVersion, StateStore

# --- the state view


async def test_a_view_shows_committed_states_and_hides_a_row_not_yet_committed():
    store = InMemoryStateStore()
    committed = await store.create("req-1")
    await store.commit(committed, {"trip_id": committed, "customer_id": 1, "status": "requested"}, 0, "req-1")  # fmt: skip
    pending = await store.create("req-2")  # created for a request, nothing committed yet
    view = InMemoryStateView(store)

    assert (await view.get(committed))["status"] == "requested"
    assert await view.get(pending) is None and await view.get(99) is None
    assert [state["trip_id"] for state in await view.find(customer_id=1)] == [committed]
    assert await view.find(customer_id=2) == []


async def test_a_view_finds_json_scalars_by_key_and_json_type():
    """The same assertions as on the PostgreSQL view: the two views agree."""
    store = InMemoryStateStore()
    for n, document in enumerate([{"flag": 1}, {"flag": True}, {"other": 1}, {"tags": ["a", "b"]}]):
        row = await store.create(f"r{n}")
        await store.commit(row, document, 0, f"e{n}")
    view = InMemoryStateView(store)

    assert await view.find(flag=True) == [{"flag": True}]  # True is no 1
    assert await view.find(flag=1) == [{"flag": 1}]
    assert await view.find(flag=1.0) == [{"flag": 1}]  # one JSON number
    assert await view.find(missing=0) == []
    assert await view.find(tags="a") == []  # a list holding the value is no match
    for refused in (None, ["a"], {"a": 1}):
        with pytest.raises(TypeError, match="tags"):
            await view.find(tags=refused)


# --- the journal


async def test_a_refused_transaction_leaves_neither_the_aggregate_nor_the_states_created_with_it():
    journal = InMemoryJournal("FrontDesk", "customers", created_table="messages")
    customers, messages = journal.state_store, journal.created_store
    id = await customers.create("seed")
    await customers.commit(id, {"name": "Anna"}, 0, "seed")

    with pytest.raises(StaleVersion):
        async with journal.transaction():
            message = await messages.create("ev-1:0")
            await messages.commit(message, {"customer_id": id, "content": "hello"}, 0, "ev-1")
            await customers.commit(id, {"name": "Anna M."}, 0, "ev-1")  # a stale version

    assert await customers.load(id) == ({"name": "Anna"}, 1)
    assert messages.rows == {} and not await customers.handled(id, "ev-1")
    # Run again, the transaction creates its state once.
    async with journal.transaction():
        await customers.commit(id, {"name": "Anna M."}, 1, "ev-1")
        message = await messages.create("ev-1:0")
        await messages.commit(message, {"customer_id": id, "content": "hello"}, 0, "ev-1")
    assert list(messages.rows) == [message] and await messages.load(message) == ({"customer_id": id, "content": "hello"}, 1)  # fmt: skip


async def test_a_handled_note_is_under_its_own_tables_label():
    journal = InMemoryJournal("FrontDesk", "customers", created_table="messages")
    customers, messages = journal.state_store, journal.created_store
    anna, david = await customers.create("seed:anna"), await customers.create("seed:david")
    await customers.commit(anna, {"name": "Anna"}, 0, "ev-1")
    first, second = await messages.create("ev-1:0"), await messages.create("ev-1:1")
    await messages.commit(first, {"customer_id": anna}, 0, "ev-1")
    await messages.commit(second, {"customer_id": anna}, 0, "ev-1")

    assert second == david  # a message's id equals another customer's
    assert ("FrontDesk:messages", str(second), "ev-1") in journal.handled_events
    assert await messages.handled(second, "ev-1")
    assert not await customers.handled(david, "ev-1")  # David was never reached by the event
    assert await journal.handled("customers", anna, "ev-1") and not await journal.handled("customers", david, "ev-1")  # fmt: skip


async def test_a_note_recorded_twice_changes_nothing():
    journal = InMemoryJournal("FrontDesk", "customers")
    assert await journal.record_handled("customers", 1, "ev-9")
    assert not await journal.record_handled("customers", 1, "ev-9")  # already there: the caller is told

    assert journal.handled_events == {("FrontDesk:customers", "1", "ev-9")}


async def test_the_newest_states_come_last_in_creation_order():
    store = InMemoryStateStore("messages")
    for seq in range(1, 6):
        id = await store.create(f"ev-{seq}:0")
        await store.commit(id, {"customer_id": 1 if seq != 3 else 2, "seq": seq}, 0, f"ev-{seq}")
    view = InMemoryStateView(store)

    assert [state["seq"] for state in await view.find(customer_id=1)] == [1, 2, 4, 5]
    assert [state["seq"] for state in await view.find(customer_id=1, last=2)] == [4, 5]
    assert [state["seq"] for state in await view.find(customer_id=1, last=9)] == [1, 2, 4, 5]
    assert [state["seq"] for state in await view.find(customer_id=2, seq=3, last=1)] == [3]
    assert await view.find(customer_id=3, last=2) == []


def test_the_state_store_is_four_methods_and_no_other():
    methods = {name for name, value in vars(StateStore).items() if callable(value) and not name.startswith("_")}  # fmt: skip
    assert methods == {"create", "load", "handled", "commit"}


# --- the envelope of a published event


def test_a_published_event_is_filled_with_a_generated_id_the_time_and_its_content_type():
    before = datetime.now(timezone.utc)
    event = filled("booking.SomethingHappened", "test", {"a": 1})

    uuid.UUID(event.id)
    assert before <= event.time <= datetime.now(timezone.utc)
    assert event.time.utcoffset() == timedelta(0)
    assert event.datacontenttype == "application/json"
    assert (event.type, event.source, event.data) == ("booking.SomethingHappened", "test", {"a": 1})
    assert filled("booking.SomethingHappened", "test", {}).id != event.id


def test_what_the_publisher_supplies_is_kept_in_the_filled_event():
    supplied = {"time": "2026-08-16T00:00:00+00:00", "datacontenttype": "text/plain", "correlationid": "journey-1"}  # fmt: skip
    event = filled("booking.SomethingHappened", "test", {}, id="chosen-id", attributes=supplied)

    assert event.id == "chosen-id"
    assert event.time == datetime(2026, 8, 16, tzinfo=timezone.utc)
    assert event.datacontenttype == "text/plain"
    assert event.correlationid == "journey-1"
    assert supplied == {"time": "2026-08-16T00:00:00+00:00", "datacontenttype": "text/plain", "correlationid": "journey-1"}  # fmt: skip


async def test_the_in_memory_broker_publishes_the_event_filled_by_the_port(monkeypatch):
    stated = filled("booking.SomethingHappened", "test", {"a": 1}, id="chosen-id")
    monkeypatch.setattr(port, "filled", lambda *args, **kwargs: stated)
    monkeypatch.setattr("agentic_eda.memory_broker.filled", port.filled, raising=False)
    broker = InMemoryBroker()
    published = await broker.publish("booking.SomethingHappened", "test", {"a": 1}, id="chosen-id")

    assert published is stated and broker.published == [stated]


# --- subscriptions


def test_a_subscription_names_a_type_or_a_whole_context_and_nothing_else_is_a_pattern():
    async def audit(event): ...
    async def planner(event): ...

    subscriptions = {"planning.PlanRequested": [planner, audit], "planning.*": [audit], "booking.*": [audit], "*": [planner]}  # fmt: skip

    assert handlers_for(subscriptions, "planning.PlanRequested") == [planner, audit]  # once each, in order
    assert handlers_for(subscriptions, "planning.PlanProposed") == [audit]
    assert handlers_for(subscriptions, "booking.TripCreated") == [audit]
    assert handlers_for(subscriptions, "customer.ChatCustomerSent") == []  # "*" subscribes to nothing


async def test_the_in_memory_broker_delivers_a_context_subscription():
    broker, seen = InMemoryBroker(), []

    async def record(event):
        seen.append(event.type)

    await broker.subscribe("booking.*", record)
    delivering = asyncio.create_task(broker.run())
    await broker.publish("booking.TripCreated", "s", {})
    await broker.publish("planning.PlanRequested", "s", {})
    await broker.publish("booking.TripChanged", "s", {})
    await broker.settled()
    delivering.cancel()

    assert seen == ["booking.TripCreated", "booking.TripChanged"]
