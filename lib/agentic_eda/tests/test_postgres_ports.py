"""The ports beside the state store against a running PostgreSQL, named by STATE_STORE_URL."""

import asyncio
import os
from contextlib import asynccontextmanager
from uuid import uuid4

import pytest
from pydantic import BaseModel

from agentic_eda import connect, eda
from agentic_eda.activator import Activator
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.postgres_journal import PostgresJournal
from agentic_eda.postgres_live_relay import PostgresLiveRelay
from agentic_eda.postgres_state_store import PostgresStateStore
from agentic_eda.postgres_state_view import PostgresStateView
from agentic_eda.state import StaleVersion

pytestmark = pytest.mark.postgres


def a_schema() -> str:
    return f"s_{uuid4().hex[:8]}"  # a schema per test: the suite runs against a database that keeps its rows


@pytest.fixture
async def desk():
    """A component with a state and the states created with it, over one journal, in a schema of its own."""
    schema = a_schema()
    journal = PostgresJournal(os.environ["STATE_STORE_URL"], client_name="FrontDesk", schema=schema)
    async with journal, PostgresStateStore(table="customers", journal=journal) as customers, PostgresStateStore(table="messages", journal=journal) as messages:  # fmt: skip
        id = await customers.create("seed:anna")
        await customers.commit(id, {"customer_id": id, "name": "Anna"}, 0, "seed:anna")
        yield journal, customers, messages, id, schema


async def test_two_components_keep_tables_of_the_same_name_apart_in_their_schemas():
    url = os.environ["STATE_STORE_URL"]
    async with PostgresStateStore(url, "things", "One", schema=a_schema()) as one, PostgresStateStore(url, "things", "Two", schema=a_schema()) as two:  # fmt: skip
        first = await one.create("req")
        await one.commit(first, {"owner": "one"}, 0, "ev")
        second = await two.create("req")  # the same request id, in another schema: another row

        assert await two.load(second) == ({}, 0)
        assert await one.handled(first, "ev") and not await two.handled(second, "ev")


async def test_the_aggregate_and_two_created_states_are_committed_together(desk):
    journal, customers, messages, id, _ = desk
    async with journal.transaction():
        await customers.commit(id, {"customer_id": id, "name": "Anna", "messages": 2}, 1, "ev-1")
        for position, content in enumerate(["hello", "hi"]):
            message = await messages.create(f"ev-1:{position}")
            await messages.commit(message, {"customer_id": id, "content": content}, 0, "ev-1")

    assert (await customers.load(id))[1] == 2
    assert [(await messages.load(m))[0]["content"] for m in (1, 2)] == ["hello", "hi"]
    assert await customers.handled(id, "ev-1") and await messages.handled(2, "ev-1")


async def test_a_refused_version_takes_the_created_states_and_the_handled_event_down_with_it(desk):
    journal, customers, messages, id, _ = desk
    for created_first in (True, False):
        with pytest.raises(StaleVersion):
            async with journal.transaction():
                if not created_first:
                    await customers.commit(id, {"customer_id": id, "name": "Anna M."}, 0, "ev-1")  # stale
                message = await messages.create("ev-1:0")
                await messages.commit(message, {"customer_id": id, "content": "hello"}, 0, "ev-1")
                await customers.commit(id, {"customer_id": id, "name": "Anna M."}, 0, "ev-1")  # stale

    assert await customers.load(id) == ({"customer_id": id, "name": "Anna"}, 1)
    async with journal.connection() as connection:
        assert await (await connection.execute("SELECT count(*) FROM messages")).fetchone() == (0,)
    assert not await customers.handled(id, "ev-1")


async def test_a_created_state_is_created_once_under_its_generated_id(desk):
    journal, customers, messages, id, _ = desk
    async with journal.transaction():
        await customers.commit(id, {"customer_id": id, "name": "Anna"}, 1, "ev-1")
        first = await messages.create("ev-1:0")
        await messages.commit(first, {"customer_id": id}, 0, "ev-1")

    # Delivered twice past the handled check, the second insert finds the first row.
    assert await messages.create("ev-1:0") == first
    with pytest.raises(StaleVersion):
        await messages.commit(first, {"customer_id": id}, 0, "ev-1")


async def test_a_created_states_note_is_under_its_own_tables_label(desk):
    journal, customers, messages, anna, _ = desk
    david = await customers.create("seed:david")
    await customers.commit(david, {"customer_id": david, "name": "David"}, 0, "seed:david")
    async with journal.transaction():
        await customers.commit(anna, {"customer_id": anna, "name": "Anna"}, 1, "ev-1")
        for position in range(2):
            message = await messages.create(f"ev-1:{position}")
            await messages.commit(message, {"customer_id": anna}, 0, "ev-1")

    assert message == david  # the second message's id is David's
    async with journal.connection() as connection:
        notes = await (await connection.execute("SELECT namespace, scope_id FROM handled_events WHERE event_id = 'ev-1' ORDER BY 1, 2")).fetchall()  # fmt: skip
    assert notes == [("FrontDesk:customers", str(anna)), ("FrontDesk:messages", "1"), ("FrontDesk:messages", "2")]  # fmt: skip
    assert not await customers.handled(david, "ev-1")  # David was never reached by the event
    assert await messages.handled(david, "ev-1")


async def test_an_event_recorded_twice_as_handled_raises_nothing(desk):
    journal, _, _, id, _ = desk
    assert await journal.record_handled("customers", id, "ev-9")
    assert not await journal.record_handled("customers", id, "ev-9")  # already there: the caller is told

    assert await journal.handled("customers", id, "ev-9")
    assert not await journal.handled("messages", id, "ev-9")


async def test_a_reader_sees_the_committed_states_and_creates_nothing(desk):
    journal, customers, messages, id, schema = desk
    url = os.environ["STATE_STORE_URL"]
    pending = await customers.create("req-not-committed")
    async with journal.transaction():
        await customers.commit(id, {"customer_id": id, "name": "Anna"}, 1, "ev-1")
        for seq in range(1, 6):
            message = await messages.create(f"ev-1:{seq}")
            await messages.commit(message, {"customer_id": id if seq != 3 else 99, "seq": seq}, 0, "ev-1")  # fmt: skip

    async with PostgresStateView(url, "customers", "ChatChannel", schema=schema) as states, PostgresStateView(url, "messages", "ChatChannel", schema=schema) as said:  # fmt: skip
        assert (await states.get(id))["name"] == "Anna"
        assert await states.get(pending) is None  # created, never committed: hidden
        assert [s["customer_id"] for s in await states.find(name="Anna")] == [id]
        assert await states.find(name="David") == []
        assert [m["seq"] for m in await said.find(customer_id=id)] == [1, 2, 4, 5]
        assert [m["seq"] for m in await said.find(customer_id=id, last=2)] == [4, 5]  # the newest, oldest first
        assert [m["seq"] for m in await said.find(customer_id=99, seq=3, last=1)] == [3]
        assert await said.find(customer_id=7, last=2) == []


async def test_a_reader_finds_json_scalars_by_key_and_json_type(desk):
    """The same assertions as on the in-memory view: the two views agree."""
    journal, customers, _, id, schema = desk
    for n, document in enumerate([{"flag": 1}, {"flag": True}, {"other": 1}, {"tags": ["a", "b"]}]):
        row = await customers.create(f"r{n}")
        await customers.commit(row, document, 0, f"e{n}")

    async with PostgresStateView(os.environ["STATE_STORE_URL"], "customers", "Reader", schema=schema) as view:  # fmt: skip
        assert await view.find(flag=True) == [{"flag": True}]  # True is no 1
        assert await view.find(flag=1) == [{"flag": 1}]
        assert await view.find(flag=1.0) == [{"flag": 1}]  # one JSON number
        assert await view.find(missing=0) == []
        assert await view.find(tags="a") == []  # a list holding the value is no match
        for refused in (None, ["a"], {"a": 1}):
            with pytest.raises(TypeError, match="tags"):
                await view.find(tags=refused)


# --- an activation creating states with its aggregate, through the activator

NOTE_ASKED = "desk.NoteAsked"
NOTES_TAKEN = "desk.NotesTaken"


@eda.event(NOTE_ASKED, order_per="customer_id")
class NoteAsked(eda.EventContract):
    customer_id: int
    text: str


@eda.event(NOTES_TAKEN, order_per="customer_id")
class NotesTaken(eda.EventContract):
    customer_id: int
    count: int


class Customer(BaseModel):
    customer_id: int
    notes: int = 0


class Note(BaseModel):
    customer_id: int
    seq: int
    text: str


@pytest.fixture
def desk_on_postgres(monkeypatch):
    """The broker in memory, the journal and both tables on the database, opened by `connect`."""
    broker = InMemoryBroker()

    @asynccontextmanager
    async def fake_event_broker(client_name, start="now"):
        yield broker

    monkeypatch.setattr(connect, "event_broker", fake_event_broker)
    monkeypatch.setenv("STATE_STORE_TABLE", "customers")
    monkeypatch.setenv("STATE_STORE_SCHEMA", (schema := a_schema()))
    return broker, schema


def note_taker(agent) -> Activator:
    return Activator(
        agent,
        consumes=eda.consumes(NoteAsked),
        produces=eda.produces(NotesTaken),
        state=eda.state(Customer, key="customer_id", read_only=False),
        created=eda.created(Note, table="notes"),
        source="Desk",
    )


async def take_two_notes(request: NoteAsked) -> NotesTaken:
    customer = eda.activation().state
    for text in (request.text, f"{request.text}, again"):
        customer.notes += 1
        eda.activation().create(Note(customer_id=customer.customer_id, seq=customer.notes, text=text))
    return NotesTaken(customer_id=customer.customer_id, count=customer.notes)


async def a_customer(schema: str) -> int:
    url = os.environ["STATE_STORE_URL"]
    async with PostgresStateStore(url, "customers", "Desk", schema=schema) as customers:
        id = await customers.create("seed")
        await customers.commit(id, {"customer_id": id}, 0, "seed")
        return id


async def test_an_activation_commits_its_aggregate_and_creates_two_states_in_one_transaction(desk_on_postgres):  # fmt: skip
    broker, schema = desk_on_postgres
    id = await a_customer(schema)
    async with note_taker(take_two_notes).running():
        await broker.publish(NOTE_ASKED, "Script", {"customer_id": id, "text": "hello"}, id="ask-1")
        await broker.publish(NOTE_ASKED, "Script", {"customer_id": id, "text": "hello"}, id="ask-1")  # redelivered
        await broker.settled()

    async with PostgresStateView(os.environ["STATE_STORE_URL"], "notes", "Reader", schema=schema) as notes, PostgresStateView(os.environ["STATE_STORE_URL"], "customers", "Reader", schema=schema) as customers:  # fmt: skip
        assert [(n["seq"], n["text"]) for n in await notes.find(customer_id=id)] == [(1, "hello"), (2, "hello, again")]  # fmt: skip
        assert (await customers.get(id))["notes"] == 2
    assert [e.data["count"] for e in broker.of_type(NOTES_TAKEN)] == [2]  # the redelivery caused nothing twice
    assert broker.failed == []


async def count_the_ask(request: NoteAsked) -> NotesTaken:
    """An activation changing the aggregate alone, with no state created beside it."""
    customer = eda.activation().state
    customer.notes += 1
    return NotesTaken(customer_id=customer.customer_id, count=customer.notes)


@pytest.mark.parametrize("agent, notes", [(count_the_ask, 1), (take_two_notes, 2)])
async def test_one_event_delivered_to_two_replicas_is_applied_once(monkeypatch, agent, notes):
    """A rebalance can deliver one event to two replicas. The second passes the handled check,
    the first commits the event, and only then does the second load the customer, a version
    on: its commit is refused all the same, and its rerun finds the event handled."""
    schema = a_schema()
    id = await a_customer(schema)
    replicas = iter([InMemoryBroker(), InMemoryBroker()])

    @asynccontextmanager
    async def next_broker(client_name, start="now"):
        yield next(replicas)

    monkeypatch.setattr(connect, "event_broker", next_broker)
    monkeypatch.setenv("STATE_STORE_TABLE", "customers")
    monkeypatch.setenv("STATE_STORE_SCHEMA", schema)
    first, second = note_taker(agent), note_taker(agent)
    checked, committed = asyncio.Event(), asyncio.Event()
    async with first.running(), second.running():
        check = second._store.handled

        async def checks_then_waits(state_id: int, event_id: str) -> bool:
            answer = await check(state_id, event_id)
            checked.set()
            await committed.wait()  # the first replica commits between this check and the load
            return answer

        second._store.handled = checks_then_waits
        asked = {"customer_id": id, "text": "hello"}
        await second._broker.publish(NOTE_ASKED, "Script", asked, id="ask-1")
        await checked.wait()
        await first._broker.publish(NOTE_ASKED, "Script", asked, id="ask-1")
        await first._broker.settled()
        committed.set()
        await second._broker.settled()
        brokers = [first._broker, second._broker]

    async with PostgresStateStore(os.environ["STATE_STORE_URL"], "customers", "Desk", schema=schema) as customers:  # fmt: skip
        assert await customers.load(id) == ({"customer_id": id, "notes": notes}, 2)  # the seed, then one commit
    assert [e.data["count"] for broker in brokers for e in broker.of_type(NOTES_TAKEN)] == [notes]  # one fact
    assert brokers[0].failed == [] and brokers[1].failed == []


async def test_a_refused_commit_creates_no_state_and_its_rerun_creates_them_once(desk_on_postgres):
    broker, schema = desk_on_postgres
    id = await a_customer(schema)
    runs = []

    async def another_replica_commits_meanwhile(request: NoteAsked) -> NotesTaken:
        runs.append(1)
        answered = await take_two_notes(request)
        if len(runs) == 1:
            async with PostgresStateStore(os.environ["STATE_STORE_URL"], "customers", "Desk", schema=schema) as other:  # fmt: skip
                await other.commit(id, {"customer_id": id, "notes": 5}, 1, "elsewhere")
        return answered

    async with note_taker(another_replica_commits_meanwhile).running():
        await broker.publish(NOTE_ASKED, "Script", {"customer_id": id, "text": "hello"}, id="ask-1")
        await broker.settled()

    assert len(runs) == 2
    async with PostgresStateView(os.environ["STATE_STORE_URL"], "notes", "Reader", schema=schema) as notes:  # fmt: skip
        assert [n["seq"] for n in await notes.find(customer_id=id)] == [6, 7]  # the rerun's, on the committed state
    (taken,) = broker.of_type(NOTES_TAKEN)
    assert taken.data["count"] == 7 and broker.failed == []


async def test_a_signal_crosses_from_one_connection_to_another():
    url, channel = os.environ["STATE_STORE_URL"], f"chat:{uuid4().hex[:6]}"
    received = []
    async with PostgresLiveRelay(url) as holding_the_socket, PostgresLiveRelay(url) as handling_the_reply:  # fmt: skip

        async def listen() -> None:
            async for signal in holding_the_socket.stream(channel):
                received.append(signal)
                return

        listening = asyncio.create_task(listen())
        await asyncio.sleep(0.3)  # the stream is listening by now
        await handling_the_reply.publish(channel, {"seq": 12})
        await asyncio.wait_for(listening, timeout=5)

    assert received == [{"seq": 12}]
