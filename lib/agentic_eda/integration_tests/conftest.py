"""What the gate's tests share: the bank's side of the broker, its tables, and the waits.

The tests stand in for the bank's customers, who request transfers, and for the services
answering the checks of each transfer. Everything else is the real thing: the Transfer desk
in two replicas, Kafka, and PostgreSQL. A test decides from records alone: the events on the
broker, read to their end with no consumer group, and the rows of the bank's schema.
"""

import asyncio
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import uuid4

import psycopg
import pytest
from agentic_eda.broker import WireEvent
from agentic_eda.connect import event_broker
from agentic_eda.envelope import caused_by
from agentic_eda.journal import handled_label
from agentic_eda.kafka_broker import decode, topic_for
from agentic_eda.publishing import publish_fact
from agentic_eda.reports import EVENT_RECEIVED
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from aiokafka.structs import TopicPartition
from bank.desk import DESK
from bank.events import (
    CHECK_REQUESTED,
    CHECKS,
    TRANSFER_CLEARED,
    CheckAnswered,
    TransferRequested,
)

BOOTSTRAP = os.environ["KAFKA_BOOTSTRAP_SERVERS"]
PATIENCE = 60  # seconds to wait for a record
EVERY = 0.5  # seconds between two readings
SOURCE = "BankTests"  # the customers and the checking services, as the tests stand in for them


@dataclass(frozen=True)
class Record:
    """One record of a topic, as Kafka holds it, with its event."""

    partition: int
    offset: int
    key: bytes | None
    value: bytes
    headers: tuple
    event: WireEvent


@asynccontextmanager
async def reading(topic: str) -> AsyncIterator[tuple[AIOKafkaConsumer, list[TopicPartition]]]:
    """A consumer in no group, assigned every partition of a topic: none for a topic not yet
    created. Outside a group, a consumer subscribed to a topic is assigned all of its
    partitions once it has read the topic's metadata."""
    consumer = AIOKafkaConsumer(bootstrap_servers=BOOTSTRAP, enable_auto_commit=False)
    await consumer.start()
    try:
        if topic not in await consumer.topics():
            yield consumer, []
            return
        consumer.subscribe([topic])
        for _ in range(100):
            count = consumer.partitions_for_topic(topic)
            if count and len(consumer.assignment()) == len(count):
                break
            await asyncio.sleep(0.1)
        else:
            raise AssertionError(f"the partitions of {topic} were not assigned in 10 seconds")
        yield consumer, sorted(consumer.assignment())
    finally:
        await consumer.stop()


async def records_of(topic: str) -> list[Record]:
    """Every record of a topic, read from the beginning to the end offsets reported by the
    broker, in the order of each partition. The reader commits nothing, and a topic not yet
    created holds nothing."""
    async with reading(topic) as (consumer, partitions):
        if not partitions:
            return []
        await consumer.seek_to_beginning(*partitions)
        ends = await consumer.end_offsets(partitions)
        found = []
        remaining = [partition for partition in partitions if ends[partition] > 0]
        while remaining:
            batch = await consumer.getmany(*remaining, timeout_ms=1000)
            for records in batch.values():
                found.extend(records)
            remaining = [p for p in remaining if await consumer.position(p) < ends[p]]
    found.sort(key=lambda record: (record.partition, record.offset))
    return [
        Record(r.partition, r.offset, r.key, r.value, tuple(r.headers or ()), decode(r))
        for r in found
    ]


async def partitions_of(topic: str) -> set[int]:
    """The numbers of a topic's partitions."""
    async with reading(topic) as (_, partitions):
        return {partition.partition for partition in partitions}


async def deliver_again(record: Record) -> None:
    """Put a record on its topic a second time, byte for byte: the same event, delivered twice."""
    producer = AIOKafkaProducer(bootstrap_servers=BOOTSTRAP)
    await producer.start()
    try:
        topic = topic_for(record.event.type)
        await producer.send_and_wait(topic, record.value, key=record.key, headers=list(record.headers))  # fmt: skip
    finally:
        await producer.stop()


async def until[T](read: Callable[[], Awaitable[T]], what: str) -> T:
    """The first reading holding something, read every `EVERY` seconds for up to `PATIENCE`;
    an empty reading at the end fails, naming what is missing."""
    deadline = asyncio.get_running_loop().time() + PATIENCE
    while True:
        found = await read()
        if found:
            return found
        if asyncio.get_running_loop().time() >= deadline:
            raise AssertionError(f"not within {PATIENCE}s: {what}")
        await asyncio.sleep(EVERY)


@pytest.fixture
async def broker():
    async with event_broker(SOURCE) as opened:
        yield opened


@dataclass(frozen=True)
class Transfer:
    """A transfer requested by a test: its id, its workflow, and the request of each check."""

    id: int
    correlation_id: str
    requests: dict[str, Record]


async def request_transfer(broker, amount: int = 250_00) -> Transfer:
    """Request a transfer, and wait for the Transfer desk to ask its checks."""
    correlation_id = str(uuid4())
    fact = TransferRequested(from_account="ACC-1001", to_account="ACC-2002", amount=amount)
    await publish_fact(broker, SOURCE, fact, {"correlationid": correlation_id})

    async def requests() -> dict[str, Record]:
        asked = [
            r
            for r in await records_of(topic_for(CHECK_REQUESTED))
            if r.event.type == CHECK_REQUESTED and r.event.correlationid == correlation_id
        ]
        return {r.event.data["check"]: r for r in asked} if len(asked) == len(CHECKS) else {}

    asked = await until(requests, f"the checks of the transfer of workflow {correlation_id}")
    (transfer_id,) = {r.event.data["transfer_id"] for r in asked.values()}
    return Transfer(transfer_id, correlation_id, asked)


TRIES = 12  # transfers requested, at most, to find one whose checks span every partition


async def request_transfer_on_every_partition(broker) -> Transfer:
    """Request transfers until one has its checks on every partition of their topic, so that
    its answers reach every replica of the desk, each replica reading partitions of its own."""
    every = await partitions_of(topic_for(CHECK_REQUESTED))
    for _ in range(TRIES):
        transfer = await request_transfer(broker)
        if {r.partition for r in transfer.requests.values()} == every:
            return transfer
    raise AssertionError(f"no transfer in {TRIES} had its checks on every partition {every}")


async def answer(broker, transfer: Transfer, check: str, outcome: str) -> WireEvent:
    """Answer one check of a transfer, as the service of that check, caused by its request."""
    fact = CheckAnswered(transfer_id=transfer.id, check=check, outcome=outcome)
    return await publish_fact(broker, SOURCE, fact, caused_by(transfer.requests[check].event))


async def answer_at_once(broker, transfer: Transfer, outcome: str = "passed") -> dict[str, WireEvent]:  # fmt: skip
    """Answer every check of a transfer at once, and return each answer by its check."""
    answers = await asyncio.gather(*(answer(broker, transfer, c, outcome) for c in CHECKS))
    return dict(zip(CHECKS, answers, strict=True))


async def cleared_of(transfer: Transfer) -> list[WireEvent]:
    """The TransferCleared events of a transfer on the broker."""
    return [
        r.event
        for r in await records_of(topic_for(TRANSFER_CLEARED))
        if r.event.type == TRANSFER_CLEARED and r.event.data["transfer_id"] == transfer.id
    ]


async def until_cleared(transfer: Transfer) -> list[WireEvent]:
    return await until(lambda: cleared_of(transfer), f"the TransferCleared of transfer {transfer.id}")  # fmt: skip


async def receipts_of(event: WireEvent) -> list[dict]:
    """The Transfer desk's reports of receiving an event, one for each delivery."""
    return [
        r.event.data
        for r in await records_of(topic_for(EVENT_RECEIVED))
        if r.event.data["receiver"] == DESK and r.event.data["event"]["id"] == event.id
    ]


async def rows(query: str, *values) -> list[tuple]:
    """The rows of a query on the bank's schema."""
    schema = os.environ["STATE_STORE_SCHEMA"]
    url = os.environ["STATE_STORE_URL"]
    async with await psycopg.AsyncConnection.connect(url, options=f"-c search_path={schema}") as connection:  # fmt: skip
        found = await connection.execute(query, values)
        return await found.fetchall()


async def transfer_row(transfer: Transfer) -> tuple[dict, int]:
    """The Transfer's document and its version."""
    ((state, version),) = await rows(
        "SELECT state, version FROM transfers WHERE id = %s", transfer.id
    )
    return state, version


@dataclass(frozen=True)
class Result:
    """A row of `check_results`: a state created with a Transfer."""

    id: int
    request_event_id: str
    version: int
    state: dict

    def __getattr__(self, name: str):
        try:
            return self.state[name]
        except KeyError:
            raise AttributeError(name) from None


async def results_of(transfer: Transfer) -> list[Result]:
    """The results created with a transfer, in the order of the Transfer's commits."""
    found = await rows(
        "SELECT id, request_event_id, version, state FROM check_results "
        "WHERE (state->>'transfer_id')::int = %s",
        transfer.id,
    )
    return sorted((Result(*row) for row in found), key=lambda result: result.loaded_version)


async def notes_of(event: WireEvent, table: str) -> list[str]:
    """The ids of the states of one table recorded as changed by an event: one per commit."""
    found = await rows(
        "SELECT scope_id FROM handled_events WHERE namespace = %s AND event_id = %s",
        handled_label(DESK, table),
        event.id,
    )
    return [scope_id for (scope_id,) in found]
