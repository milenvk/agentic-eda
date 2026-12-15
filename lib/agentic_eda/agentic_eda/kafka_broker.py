"""Kafka adapter for the EventBroker port.

Everything Kafka-specific lives here: topic naming, the CloudEvents wire codec,
consumer groups, and offset commits. No component imports aiokafka.
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable, Iterable
from datetime import datetime, timezone
from functools import partial

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from aiokafka.abc import ConsumerRebalanceListener
from aiokafka.errors import CommitFailedError, IllegalStateError
from aiokafka.structs import ConsumerRecord, TopicPartition
from cloudevents.core.bindings import kafka
from cloudevents.core.v1.event import CloudEvent

from . import reports
from .broker import EventHandler, PoisonPill, PortFailure, WireEvent, handlers_for
from .console import format_event
from .lanes import Attempts, Lanes, Watermark

# Every event a component publishes or receives passes through this adapter,
# so this one logger shows each component's side of the conversation.
log = logging.getLogger("EventBroker")


def topic_for(event_type: str) -> str:
    """Map an event type to a Kafka topic: the adapter's business, never an agent's.

    One topic per bounded context, named by the type's prefix: every ``booking``
    event is on the ``booking`` topic. A broker keeps order per key within one
    topic, and all of an aggregate's events belong to one context, so one topic
    per context is what keeps them in order. The type travels inside the event,
    and the consumer dispatches on it.
    """
    context, _, _ = event_type.partition(".")
    return context


def encode(event: WireEvent) -> kafka.KafkaMessage:
    """CloudEvents 1.0 structured JSON, written by the CloudEvents SDK.

    The binding puts the whole event in the record's value, marks it with the
    format's content type, and takes the record key from the ``partitionkey``
    attribute, which is the ordering rule this adapter keeps.
    """
    # Python objects, not their JSON forms: the SDK wants `time` as a datetime and
    # writes the RFC 3339 string itself.
    attributes = event.model_dump(exclude={"data"}, exclude_none=True)
    return kafka.to_structured_event(CloudEvent(attributes, event.data))


def decode(record: ConsumerRecord) -> WireEvent:
    """Read a record as an event, whichever content mode it arrived in.

    A producer outside this system may send binary mode (``ce_`` headers); the
    binding detects the mode, and the attributes and data map one to one.
    """
    message = kafka.KafkaMessage(dict(record.headers or ()), record.key, record.value)
    envelope = kafka.from_kafka_event(message)
    return WireEvent(**envelope.get_attributes(), data=envelope.get_data())


def _decoded(record: ConsumerRecord) -> WireEvent:
    """The record as an event, or a ``PoisonPill`` where it is no CloudEvent."""
    try:
        return decode(record)
    except Exception as error:
        # The same bytes fail the same way on every delivery, so a retry would never end.
        raise PoisonPill(f"{record.topic} offset {record.offset} is no CloudEvent: {error!r}") from error


class _PartitionListener(ConsumerRebalanceListener):
    """What the adapter does when the group hands partitions out.

    On assignment it announces that the component is listening: nothing else
    can tell a reader when a subscriber is live, and a subscriber receives only
    what is published after it subscribes. It also notes the partitions, so the
    delivery loop commits a starting position for each one without a position.
    On revocation it commits what has finished, while the partitions are still
    its own to commit, and forgets them.
    """

    def __init__(
        self,
        client_name: str,
        commit: Callable[[], Awaitable[None]],
        forget: Callable[[Iterable[TopicPartition]], None],
        note: Callable[[Iterable[TopicPartition]], None],
    ) -> None:
        self._client_name = client_name
        self._commit = commit
        self._forget = forget
        self._note = note

    async def on_partitions_revoked(self, revoked) -> None:
        await self._commit()
        self._forget(revoked)

    async def on_partitions_assigned(self, assigned) -> None:
        self._note(assigned)
        # A subscriber receives only what follows it, so the moment it is listening
        # is the moment that matters to anyone about to publish.
        log.info("%s is subscribed and waiting for events", self._client_name)


# Where a component that has never subscribed before begins reading. "now" is the
# default because it is the one promise every broker can keep; "beginning" asks for
# history, which only a log-backed broker can serve.
_START_POSITIONS = {"now": "latest", "beginning": "earliest"}


class KafkaEventBroker:
    """Satisfies the EventBroker port against a Kafka cluster.

    ``client_name`` identifies the component and becomes its consumer group:
    distinct components each receive every event, while replicas sharing a name
    compete for them.

    ``start`` chooses where a brand-new consumer group begins. It has no effect
    once the group has read anything, because from then on the component resumes
    from its own committed position.

    ``max_in_flight`` caps the events one process handles at once, across every
    partition key. Events sharing a partition key are still handled one at a time and in order.

    ``retry_delay`` is how long the loop waits before it delivers a failed activation's
    event again. ``stop_timeout`` is how long a shutdown waits for the activations in
    flight to finish before it cancels them.

    ``max_attempts`` caps the deliveries of one record to this process: at the cap the
    record is parked on its context's dead-letter topic, ``dlq.<context>``, with its key,
    and the loop moves past it. Unset, a failing record is delivered again without end.
    A ``PortFailure`` counts toward no cap, since the event is sound, and a ``PoisonPill``
    is parked at once, or acknowledged where there is no cap. A record that is no
    CloudEvent is a ``PoisonPill`` too.
    """

    def __init__(
        self,
        bootstrap_servers: str,
        client_name: str,
        start: str = "now",
        max_in_flight: int = 64,
        retry_delay: float = 5.0,
        stop_timeout: float = 30.0,
        max_attempts: int | None = None,
        report_received: bool = False,
    ) -> None:
        if start not in _START_POSITIONS:
            raise ValueError(
                f"start must be one of {sorted(_START_POSITIONS)}, not {start!r}"
            )
        self._bootstrap_servers = bootstrap_servers
        self._client_name = client_name
        self._start = start
        self._max_in_flight = max_in_flight
        self._retry_delay = retry_delay
        self._stop_timeout = stop_timeout
        self._max_attempts = max_attempts
        self._report_received = report_received
        self._producer: AIOKafkaProducer | None = None
        self._handlers: dict[str, list[EventHandler]] = {}

    async def __aenter__(self) -> "KafkaEventBroker":
        # Idempotence keeps a retried send from landing twice, or out of order.
        self._producer = AIOKafkaProducer(
            bootstrap_servers=self._bootstrap_servers, enable_idempotence=True
        )
        await self._producer.start()
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self._producer.stop()

    async def publish(
        self,
        event_type: str,
        source: str,
        data: dict,
        id: str | None = None,
        attributes: dict[str, str] | None = None,
    ) -> WireEvent:
        attributes = dict(attributes or {})
        attributes.setdefault("time", datetime.now(timezone.utc).isoformat())
        attributes.setdefault("datacontenttype", "application/json")
        event = WireEvent(
            id=id or str(uuid.uuid4()),
            type=event_type,
            source=source,
            data=data,
            **attributes,
        )
        # The codec takes the record key from the partition key: events sharing one
        # land on one partition, and the broker keeps a partition in order.
        message = encode(event)
        await self._producer.send_and_wait(
            topic_for(event.type),
            message.value,
            key=message.key.encode() if isinstance(message.key, str) else message.key,
            headers=list(message.headers.items()),
        )
        log.info("\n%s", format_event("PUBLISHED", event))
        return event

    async def subscribe(self, event_type: str, handler: EventHandler) -> None:
        self._handlers.setdefault(event_type, []).append(handler)

    def _handlers_for(self, event_type: str) -> list[EventHandler]:
        return handlers_for(self._handlers, event_type)

    async def run(self) -> None:
        """Consume the subscribed topics until cancelled.

        Every turn of the loop does three things, and none of them waits for
        the others: fetch a batch, hand each record to its key's lane, and
        commit what has finished. A record is committed only after its handlers
        return, and only up to the watermark, so a consumer that dies
        mid-handler never confirms the event: the broker delivers it again on
        restart. A partition without a committed position has its starting
        position committed once it is assigned, so that holds for the first
        record of a partition too.

        A handler that raises stops its lane. The loop then starts nothing new,
        lets the other lanes finish, commits what finished, and seeks every
        partition back to its first unfinished record, so the failed event, and
        whatever was fetched behind it, is delivered again after a pause. With
        ``max_attempts`` set, the record is parked on the dead-letter topic at
        the cap instead, and finished.

        Cancelled, the loop fetches nothing more, gives the activations in flight
        ``stop_timeout`` to finish, commits what finished, and only then leaves
        the group, so a shutdown cuts no activation short and replays no finished
        work on restart.
        """
        consumer = AIOKafkaConsumer(
            bootstrap_servers=self._bootstrap_servers,
            group_id=self._client_name,
            enable_auto_commit=False,
            auto_offset_reset=_START_POSITIONS[self._start],
            metadata_max_age_ms=5_000,  # discover topics created after startup quickly
        )
        lanes = Lanes(self._max_in_flight)
        watermark, attempts = Watermark(), Attempts()
        commit = partial(self._commit_finished, consumer, watermark)
        newly_assigned: set[TopicPartition] = set()

        def forget(partitions: Iterable[TopicPartition]) -> None:
            watermark.forget(partitions)
            attempts.forget(partitions)
            newly_assigned.difference_update(partitions)

        consumer.subscribe(
            topics=sorted({topic_for(event_type) for event_type in self._handlers}),
            listener=_PartitionListener(self._client_name, commit, forget, newly_assigned.update),
        )
        await consumer.start()
        try:
            while True:
                room = 0 if lanes.failure is not None else self._max_in_flight - lanes.in_flight
                if room > 0:
                    consumer.resume(*consumer.paused())
                else:
                    # Polling never stops, or the group would drop this consumer.
                    # A paused partition returns nothing until a lane frees.
                    consumer.pause(*consumer.assignment())
                # The client refuses a batch size of zero; while paused, the one is never filled.
                batches = await consumer.getmany(timeout_ms=200, max_records=max(room, 1))
                for partition, records in batches.items():
                    for record in records:
                        watermark.fetched(partition, record.offset)
                        if lanes.failure is not None:
                            continue  # after a failure, nothing new starts
                        if self._passes_by(record):
                            # A topic carries its whole context. A type nobody here handles
                            # is finished at once and waits in no lane: a component's own
                            # facts share their key with the events it does handle.
                            watermark.finished(partition, record.offset)
                            continue
                        # No key means no order: the record gets a lane of its own.
                        lanes.submit(
                            record.key or (partition, record.offset),
                            partial(self._handle, watermark, attempts, partition, record),
                        )
                await commit()
                await self._commit_starts(consumer, watermark, newly_assigned)
                if lanes.failure is not None and lanes.in_flight == 0:
                    await self._take_again(consumer, watermark, lanes.failure)
                    lanes = Lanes(self._max_in_flight)
        except asyncio.CancelledError:
            await lanes.finish(self._stop_timeout)
            await commit()
            raise
        finally:
            await lanes.close()
            await consumer.stop()

    def _passes_by(self, record: ConsumerRecord) -> bool:
        """Whether the record is an event of a type nobody here subscribed to.

        A record that is no CloudEvent does not pass by: it goes to a lane, where it is
        parked like any other event that can never be handled.
        """
        try:
            return not self._handlers_for(decode(record).type)
        except Exception:
            return False

    async def _handle(
        self,
        watermark: Watermark,
        attempts: Attempts,
        partition: TopicPartition,
        record: ConsumerRecord,
    ) -> None:
        try:
            event = _decoded(record)
            handlers = self._handlers_for(event.type)
            if handlers:  # a topic carries its whole context; other types pass by untouched
                log.info("\n%s", format_event("RECEIVED", event))
                if self._report_received:
                    await reports.report(event, self._client_name, self._send_unawaited)
                for handler in handlers:
                    await handler(event)
        except PortFailure:
            raise  # the event is sound: delivered again, and counted toward no cap
        except PoisonPill as poison:
            await self._park(record, poison, attempts=1)
        except Exception as error:
            failed = attempts.failed(partition, record.offset)
            if self._max_attempts is None or failed < self._max_attempts:
                raise
            await self._park(record, error, failed)
        attempts.done(partition, record.offset)
        watermark.finished(partition, record.offset)

    async def _send_unawaited(self, event: WireEvent) -> asyncio.Future:
        """Queue one event on the producer, with no card, and return its pending delivery."""
        message = encode(event)
        return await self._producer.send(
            topic_for(event.type),
            message.value,
            key=message.key.encode() if isinstance(message.key, str) else message.key,
            headers=list(message.headers.items()),
        )

    async def _park(self, record: ConsumerRecord, error: Exception, attempts: int) -> None:
        """Dead-letter a record that will not be handled, or acknowledge it where there is no cap.

        The record goes to ``dlq.<context>`` as it was, key included, so a replay keeps
        per-key order, with the failure and the attempt count in two headers.
        """
        if self._max_attempts is None:
            log.info("%s acknowledged %s offset %d, which cannot be handled: %r", self._client_name, record.topic, record.offset, error)  # fmt: skip
            return
        headers = list(record.headers or ())
        headers += [("failure", repr(error).encode()), ("attempts", str(attempts).encode())]
        await self._producer.send_and_wait(
            f"dlq.{record.topic}", record.value, key=record.key, headers=headers
        )
        log.error("%s parked %s offset %d on dlq.%s after %d attempt(s): %r", self._client_name, record.topic, record.offset, record.topic, attempts, error)  # fmt: skip

    async def _take_again(
        self, consumer: AIOKafkaConsumer, watermark: Watermark, failure: Exception
    ) -> None:
        """Seek every partition back to its first unfinished record, after a pause.

        Everything that finished is committed by now. The failed record, and whatever
        was fetched behind it, is fetched and handled again, in order: at-least-once,
        kept by the adapter without leaving the group.
        """
        log.warning(
            "an activation failed: %r; its event is delivered again in %.0fs",
            failure,
            self._retry_delay,
        )
        await asyncio.sleep(self._retry_delay)
        positions = watermark.positions()
        for partition in consumer.assignment():
            if partition in positions:
                consumer.seek(partition, positions[partition])
        watermark.forget(positions)

    async def _commit_finished(self, consumer: AIOKafkaConsumer, watermark: Watermark) -> None:
        """Commit the positions moved since the last commit.

        A commit the group refuses means that a rebalance has already happened, for example
        after this consumer stalled past its session timeout. The records concerned were
        never committed, so their new owner receives them again, and the loop goes on.
        """
        offsets = watermark.advanced()
        if not offsets:
            return
        try:
            await consumer.commit(offsets)
        except (CommitFailedError, IllegalStateError) as refused:
            log.warning(
                "%s could not commit its finished events: the group has reassigned its "
                "partitions (%r). Their new owner receives the uncommitted events again.",
                self._client_name,
                refused,
            )

    async def _commit_starts(
        self,
        consumer: AIOKafkaConsumer,
        watermark: Watermark,
        newly_assigned: set[TopicPartition],
    ) -> None:
        """Commit the starting position of each newly assigned partition without a position.

        A group resumes a partition from its committed position, and reads a partition
        without one from the end. Left without one, a consumer killed before its first
        record on a partition had finished would resume past that record, and the
        record would never be delivered again.
        """
        partitions = set(newly_assigned)
        unfinished = watermark.positions()
        try:
            starts = {}
            for partition in partitions:
                if await consumer.committed(partition) is None:
                    # Records fetched already have moved the consumer's position past them.
                    starts[partition] = (
                        unfinished[partition]
                        if partition in unfinished
                        else await consumer.position(partition)
                    )
            if starts:
                await consumer.commit(starts)
        except (IllegalStateError, CommitFailedError):
            return  # the group is reassigning its partitions; the next turn repeats the check
        newly_assigned.difference_update(partitions)
