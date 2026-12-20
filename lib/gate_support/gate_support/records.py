"""Readers of the records a run leaves, for a gate deciding an outcome: the events on the
broker, the reports of events received, the audit record, and a customer's messages as the
Front Desk stores them.

A gate decides from these records and never from a component's log text, where a reworded line
would pass for an outcome never reached.
"""

import asyncio
import json
import os
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

import psycopg
from aiokafka import AIOKafkaConsumer, TopicPartition

from agentic_eda.broker import WireEvent
from agentic_eda.kafka_broker import decode
from agentic_eda.reports import EVENT_RECEIVED

ASSIGNED_WITHIN = 10  # seconds for a reader outside any group to be given its partitions


async def read_events(bootstrap_servers: str, topics: Iterable[str]) -> list[WireEvent]:
    """Every event on the topics, read from the beginning to the end reported by the broker at
    the start of the reading. The reader joins no consumer group, so it commits nothing and
    takes no partition from a component, and a topic not yet created holds nothing."""
    consumer = AIOKafkaConsumer(bootstrap_servers=bootstrap_servers, enable_auto_commit=False)
    await consumer.start()
    try:
        created = await consumer.topics()
        partitions = await _all_partitions(consumer, [t for t in topics if t in created])
        if not partitions:
            return []
        await consumer.seek_to_beginning(*partitions)
        ends = await consumer.end_offsets(partitions)
        records = []
        remaining = [partition for partition in partitions if ends[partition] > 0]
        while remaining:
            batch = await consumer.getmany(*remaining, timeout_ms=1000)
            for partition_records in batch.values():
                records.extend(partition_records)
            remaining = [p for p in remaining if await consumer.position(p) < ends[p]]
    finally:
        await consumer.stop()
    return [decode(record) for record in records]


async def _all_partitions(consumer: AIOKafkaConsumer, topics: list[str]) -> list[TopicPartition]:
    """Every partition of the topics, assigned to the consumer. Outside a group, a consumer
    subscribed to topics is assigned all of their partitions once it has their metadata."""
    if not topics:
        return []
    consumer.subscribe(topics)
    for _ in range(ASSIGNED_WITHIN * 10):
        counts = [consumer.partitions_for_topic(topic) for topic in topics]
        if all(counts) and len(consumer.assignment()) == sum(len(count) for count in counts):
            return list(consumer.assignment())
        await asyncio.sleep(0.1)
    raise RuntimeError(f"the partitions of {', '.join(topics)} were not assigned in {ASSIGNED_WITHIN} s")  # fmt: skip


def in_time_order(events: Iterable[WireEvent]) -> list[WireEvent]:
    """The events in the order of their `time`: a topic keeps order per partition alone."""
    return sorted(events, key=lambda event: event.time)


@dataclass(frozen=True)
class Reception:
    """One report of an event received: the receiver, the received event's id, and the
    report's time, which is when the event was handed to the receiver's handlers."""

    receiver: str
    event_id: str
    time: datetime


@dataclass
class Receptions:
    """The reports of events received (`log.EventReceived`). A component reports only where
    `REPORT_RECEIVED_EVENTS` is set."""

    items: list[Reception]

    @classmethod
    def of(cls, events: Iterable[WireEvent]) -> "Receptions":
        return cls(
            [
                Reception(event.data["receiver"], event.data["event"]["id"], event.time)
                for event in events
                if event.type == EVENT_RECEIVED
            ]
        )

    def by(self, receiver: str, event_id: str) -> list[Reception]:
        return [r for r in self.items if r.receiver == receiver and r.event_id == event_id]

    def count(self, receiver: str, event_id: str) -> int:
        return len(self.by(receiver, event_id))

    def receivers(self, event_id: str) -> list[str]:
        return sorted(r.receiver for r in self.items if r.event_id == event_id)


def read_audit(path: str | os.PathLike) -> list[dict] | None:
    """The audit record, one event per whole line, or None before the consumer creates it. A
    last line with no newline is still being written, and is left for the next reading; a
    whole line failing to parse raises."""
    if not os.path.exists(path):
        return None
    with open(path) as record:
        *whole, _ = record.read().split("\n")
    return [json.loads(line) for line in whole]


def read_messages(state_store_url: str, customer_id: int) -> list[tuple[dict, int]]:
    """A customer's messages stored by the Front Desk, each with its row's version, in the order
    of `seq`."""
    query = (
        "SELECT state, version FROM customer.messages WHERE (state->>'customer_id')::int = %s"
    )
    with psycopg.connect(state_store_url) as connection:
        found = connection.execute(query, (customer_id,)).fetchall()
    return sorted(found, key=lambda row: row[0]["seq"])
