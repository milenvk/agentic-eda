"""The ports beside the state store, on their in-memory adapters: what each one promises."""

import asyncio

import pytest

from agentic_eda.broker import handlers_for
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.memory_journal import InMemoryJournal
from agentic_eda.memory_live_relay import InMemoryLiveRelay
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


# --- the live relay


async def test_a_signal_reaches_everyone_streaming_its_channel_and_nobody_else():
    relay = InMemoryLiveRelay()
    received: dict[str, list] = {"anna": [], "anna too": [], "david": []}

    async def listen(name: str, channel: str) -> None:
        async for signal in relay.stream(channel):
            received[name].append(signal)

    listening = [asyncio.create_task(listen("anna", "chat:1")), asyncio.create_task(listen("anna too", "chat:1")), asyncio.create_task(listen("david", "chat:2"))]  # fmt: skip
    await asyncio.sleep(0)
    await relay.publish("chat:1", {"seq": 12})
    await relay.publish("chat:9", {"seq": 1})  # nobody is listening, and that is no error
    await asyncio.sleep(0)
    for task in listening:
        task.cancel()

    assert received == {"anna": [{"seq": 12}], "anna too": [{"seq": 12}], "david": []}


# --- subscriptions


def test_a_subscription_names_a_type_or_a_whole_context_and_nothing_else_is_a_pattern():
    async def audit(event): ...
    async def planner(event): ...

    subscriptions = {"planning.ItineraryRequested": [planner, audit], "planning.*": [audit], "booking.*": [audit], "*": [planner]}  # fmt: skip

    assert handlers_for(subscriptions, "planning.ItineraryRequested") == [planner, audit]  # once each, in order
    assert handlers_for(subscriptions, "planning.ItineraryProposed") == [audit]
    assert handlers_for(subscriptions, "booking.TripCreated") == [audit]
    assert handlers_for(subscriptions, "customer.ChatCustomerSent") == []  # "*" subscribes to nothing


async def test_the_in_memory_broker_delivers_a_context_subscription():
    broker, seen = InMemoryBroker(), []

    async def record(event):
        seen.append(event.type)

    await broker.subscribe("booking.*", record)
    delivering = asyncio.create_task(broker.run())
    await broker.publish("booking.TripCreated", "s", {})
    await broker.publish("planning.ItineraryRequested", "s", {})
    await broker.publish("booking.TripChanged", "s", {})
    await broker.settled()
    delivering.cancel()

    assert seen == ["booking.TripCreated", "booking.TripChanged"]
