"""Unit tests for the Kafka adapter: codec, generated ids, topics, lanes, and commit discipline.

aiokafka is replaced with fakes: no broker, no network.
"""

import asyncio
import gc
import json
import logging
import uuid
from collections.abc import Callable
from contextlib import asynccontextmanager, suppress
from types import SimpleNamespace

import pytest
from aiokafka.errors import CommitFailedError, IllegalStateError, KafkaError
from aiokafka.structs import TopicPartition

from agentic_eda import broker as port
from agentic_eda import kafka_broker
from agentic_eda.broker import InvalidEventFormat, PortFailure, UnprocessableEvent, WireEvent
from agentic_eda.kafka_broker import KafkaEventBroker, decode, encode, topic_for
from agentic_eda.lanes import Watermark

BOOKING = TopicPartition("booking", 0)


class FakeProducer:
    """Records what the adapter sends instead of talking to Kafka."""

    last: "FakeProducer" = None

    def __init__(self, **config: object) -> None:
        self.config = config
        self.sent: list[tuple[str, bytes, bytes | None, list]] = []
        self.deliveries: list[asyncio.Future] = []  # one per send, for a test to settle
        FakeProducer.last = self

    async def start(self) -> None:
        pass

    async def stop(self) -> None:
        pass

    async def send_and_wait(
        self, topic: str, value: bytes, key: bytes | None = None, headers: list | None = None
    ) -> None:
        self.sent.append((topic, value, key, headers or []))

    async def send(
        self, topic: str, value: bytes, key: bytes | None = None, headers: list | None = None
    ) -> asyncio.Future:
        """Queue the record, as the real producer does, and return its pending delivery."""
        self.sent.append((topic, value, key, headers or []))
        delivery = asyncio.get_running_loop().create_future()
        self.deliveries.append(delivery)
        return delivery


class FakeConsumer:
    """Serves the prepared batches to the adapter and records what it is told.

    ``prepared`` is filled by a test before the adapter constructs its consumer;
    each ``getmany`` returns the next batch, or nothing while paused.
    """

    last: "FakeConsumer" = None
    prepared: list[dict] = []
    refusals: list[Exception] = []  # raised by the next commits, one each

    def __init__(self, **config: object) -> None:
        self.config = config
        self.topics: tuple[str, ...] = ()
        self.listener = None
        self.calls: list[str] = []
        self.commits: list[dict] = []
        self.seeks: list[tuple[TopicPartition, int]] = []
        self.served: dict[TopicPartition, list] = {}
        self.committed_position: int | None = None  # the group's committed position
        self.position_now: int | Exception = 0  # where the consumer reads next
        self._paused: set[TopicPartition] = set()
        FakeConsumer.last = self

    def subscribe(self, topics=(), listener=None) -> None:
        self.topics = tuple(topics)
        self.listener = listener

    async def start(self) -> None:
        self.calls.append("start")

    async def stop(self) -> None:
        self.calls.append("stop")

    def assignment(self) -> set[TopicPartition]:
        return {BOOKING}

    def paused(self) -> set[TopicPartition]:
        return set(self._paused)

    def pause(self, *partitions: TopicPartition) -> None:
        if partitions and not self._paused:
            self.calls.append("pause")
        self._paused.update(partitions)

    def resume(self, *partitions: TopicPartition) -> None:
        if partitions:
            self.calls.append("resume")
        self._paused.difference_update(partitions)

    async def getmany(self, *partitions, timeout_ms: int = 0, max_records=None) -> dict:
        await asyncio.sleep(0)  # a real fetch yields; the lanes get to run
        if self._paused or not FakeConsumer.prepared:
            return {}
        batch = FakeConsumer.prepared.pop(0)
        for partition, records in batch.items():
            self.served.setdefault(partition, []).extend(records)
        return batch

    def seek(self, partition: TopicPartition, offset: int) -> None:
        """Serve the partition's records from that offset on again, as a real consumer refetches them."""
        self.calls.append("seek")
        self.seeks.append((partition, offset))
        by_offset = {r.offset: r for r in self.served.get(partition, [])}  # each record once
        again = [by_offset[o] for o in sorted(by_offset) if o >= offset]
        FakeConsumer.prepared.insert(0, {partition: again})

    async def commit(self, offsets=None) -> None:
        if FakeConsumer.refusals:
            raise FakeConsumer.refusals.pop(0)
        self.calls.append("commit")
        self.commits.append(dict(offsets))

    async def committed(self, partition: TopicPartition) -> int | None:
        self.calls.append("committed")
        return self.committed_position

    async def position(self, partition: TopicPartition) -> int:
        if isinstance(self.position_now, Exception):
            raise self.position_now
        return self.position_now


@pytest.fixture
def fake_kafka(monkeypatch):
    monkeypatch.setattr(kafka_broker, "AIOKafkaProducer", FakeProducer)
    monkeypatch.setattr(kafka_broker, "AIOKafkaConsumer", FakeConsumer)
    FakeConsumer.prepared = []
    FakeConsumer.refusals = []
    FakeConsumer.last = None
    return FakeConsumer


def make_event(**overrides) -> WireEvent:
    fields = dict(
        id="event-1",
        type="booking.TripRequested",
        source="test",
        data={"destination": "Lisbon"},
        time="2026-08-16T00:00:00+00:00",
        subject="trip",
    )
    fields.update(overrides)
    return WireEvent(**fields)


def record(offset: int, event: WireEvent, key: bytes | None = None) -> SimpleNamespace:
    message = encode(event)
    return SimpleNamespace(
        topic=BOOKING.topic,
        offset=offset,
        key=key,
        value=message.value,
        headers=list(message.headers.items()),
    )


async def until(condition: Callable[[], object], timeout: float = 2.0) -> None:
    async with asyncio.timeout(timeout):
        await asyncio.sleep(0)  # the loop's task gets its first turn before any check
        while not condition():
            await asyncio.sleep(0)


@asynccontextmanager
async def running(broker: KafkaEventBroker):
    """The delivery loop as a task, cancelled on the way out like a shutdown."""
    task = asyncio.create_task(broker.run())
    try:
        yield task
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


async def run_until(broker: KafkaEventBroker, condition: Callable[[], object]) -> None:
    """Run the loop until ``condition`` holds, or the loop ends on its own."""
    async with running(broker) as task:
        await until(lambda: condition() or task.done())
        if task.done():
            task.result()  # a handler's failure surfaces here


def test_the_topic_is_the_event_types_context():
    assert topic_for("booking.TripRequested") == "booking"
    assert topic_for("planning.PlanProposed") == "planning"


def test_encode_decode_round_trip():
    event = make_event(myextension="x")
    assert decode(record(0, event)) == event


def test_an_event_in_binary_mode_decodes_the_same_way():
    # A producer outside this system may send binary mode, where the attributes
    # travel as headers and the value holds the data alone.
    event = make_event()
    binary = SimpleNamespace(
        offset=0,
        key=None,
        headers=[
            ("ce_specversion", b"1.0"),
            ("ce_id", b"event-1"),
            ("ce_type", b"booking.TripRequested"),
            ("ce_source", b"test"),
            ("ce_time", b"2026-08-16T00:00:00+00:00"),
            ("ce_subject", b"trip"),
        ],
        value=json.dumps(event.data).encode(),
    )

    assert decode(binary) == event


def test_envelope_is_cloudevents_structured_json():
    message = encode(make_event())
    assert message.headers["content-type"] == b"application/cloudevents+json"
    envelope = json.loads(message.value)
    assert envelope["specversion"] == "1.0"
    assert envelope["id"] == "event-1"
    assert envelope["type"] == "booking.TripRequested"
    assert envelope["source"] == "test"
    assert envelope["data"] == {"destination": "Lisbon"}
    # attributes sit at the top level of the envelope, per the structured format
    assert envelope["subject"] == "trip"


async def test_publish_generates_id_time_and_datacontenttype(fake_kafka):
    async with KafkaEventBroker("kafka:9092", client_name="test") as broker:
        published = await broker.publish("booking.SomethingHappened", "test", {"a": 1})

    uuid.UUID(published.id)  # a real UUID was generated
    topic, raw, key, _headers = FakeProducer.last.sent[0]
    envelope = json.loads(raw)
    assert topic == "booking"
    assert key is None  # nothing asked for order
    assert envelope["id"] == published.id
    assert envelope["datacontenttype"] == "application/json"
    assert "time" in envelope


async def test_publish_keeps_what_the_caller_supplies(fake_kafka):
    async with KafkaEventBroker("kafka:9092", client_name="test") as broker:
        published = await broker.publish(
            "booking.SomethingHappened",
            "test",
            {"a": 1},
            id="chosen-id",
            attributes={"time": "2026-08-16T00:00:00+00:00", "subject": "chosen"},
        )

    assert published.id == "chosen-id"
    envelope = json.loads(FakeProducer.last.sent[0][1])
    assert envelope["id"] == "chosen-id"
    assert envelope["time"].startswith("2026-08-16T00:00:00")
    assert envelope["subject"] == "chosen"


async def test_the_partitionkey_becomes_the_record_key(fake_kafka):
    async with KafkaEventBroker("kafka:9092", client_name="test") as broker:
        await broker.publish(
            "booking.SomethingHappened", "test", {}, attributes={"partitionkey": "trip-1"}
        )

    assert FakeProducer.last.sent[0][2] == b"trip-1"
    assert FakeProducer.last.config["enable_idempotence"] is True


async def test_the_kafka_broker_publishes_the_event_filled_by_the_port(fake_kafka, monkeypatch):
    stated = port.filled("booking.SomethingHappened", "test", {"a": 1}, id="chosen-id")
    monkeypatch.setattr(port, "filled", lambda *args, **kwargs: stated)
    monkeypatch.setattr(kafka_broker, "filled", port.filled, raising=False)
    async with KafkaEventBroker("kafka:9092", client_name="test") as broker:
        published = await broker.publish("booking.SomethingHappened", "test", {"a": 1}, id="chosen-id")  # fmt: skip

    assert published is stated
    assert decode(sent_record(FakeProducer.last.sent[0])) == stated


async def test_a_published_event_and_a_report_are_sent_in_one_encoding(fake_kafka):
    """An event handed over unawaited, as a report is, goes out as the same record as one published."""
    async with KafkaEventBroker("kafka:9092", client_name="test") as broker:
        published = await broker.publish(
            "booking.SomethingHappened", "test", {"a": 1}, attributes={"partitionkey": "trip-1"}
        )
        await broker._send_unawaited(published)

    by_publish, unawaited = FakeProducer.last.sent
    assert by_publish == unawaited
    assert by_publish[0] == "booking" and by_publish[2] == b"trip-1"


async def test_a_component_subscribes_to_the_topics_of_its_events_contexts(fake_kafka):
    broker = KafkaEventBroker("kafka:9092", client_name="AuditConsumer")

    async def handler(event: WireEvent) -> None:
        pass

    await broker.subscribe("booking.TripRequested", handler)
    await broker.subscribe("booking.TripChanged", handler)
    await broker.subscribe("planning.PlanProposed", handler)
    await run_until(broker, lambda: fake_kafka.last and "start" in fake_kafka.last.calls)

    consumer = fake_kafka.last
    assert consumer.topics == ("booking", "planning")
    assert consumer.config["group_id"] == "AuditConsumer"
    assert consumer.config["enable_auto_commit"] is False


async def test_a_subscriber_starts_at_the_tail_by_default(fake_kafka):
    """A late subscriber receives what follows it and nothing earlier.

    Brokers without a durable log cannot hand history to a subscriber that
    arrives after the fact, so the default promises only what all of them do.
    """
    broker = KafkaEventBroker("kafka:9092", client_name="AuditConsumer")

    async def handler(event: WireEvent) -> None:
        pass

    await broker.subscribe("booking.A", handler)
    await run_until(broker, lambda: fake_kafka.last is not None)

    assert fake_kafka.last.config["auto_offset_reset"] == "latest"


async def test_a_component_can_ask_for_the_history_the_broker_still_holds(fake_kafka):
    """The patterns that need history say so. Replay becomes a decision visible
    in the component's own code instead of a broker setting it never mentions."""
    broker = KafkaEventBroker("kafka:9092", client_name="Observer", start="beginning")

    async def handler(event: WireEvent) -> None:
        pass

    await broker.subscribe("booking.A", handler)
    await run_until(broker, lambda: fake_kafka.last is not None)

    assert fake_kafka.last.config["auto_offset_reset"] == "earliest"


def test_an_unknown_starting_point_is_refused():
    """Silently falling back to the default would hide the one thing the caller
    was explicit about."""
    with pytest.raises(ValueError, match="beginning"):
        KafkaEventBroker("kafka:9092", client_name="Observer", start="earliest")


async def test_a_subscriber_announces_itself_once_it_is_listening(caplog):
    """A subscriber receives only what follows it, so anything about to publish
    needs to know when it is listening. Assignment is that moment, and the demo's
    third act tells the reader to wait for this line."""

    async def commit() -> None:
        pass

    noted: set[TopicPartition] = set()
    listener = kafka_broker._PartitionListener(
        "AuditConsumer", commit, Watermark().forget, noted.update
    )

    with caplog.at_level(logging.INFO, logger="EventBroker"):
        await listener.on_partitions_assigned([BOOKING])

    assert "AuditConsumer is subscribed and waiting for events" in caplog.text
    assert noted == {BOOKING}


async def test_a_revoked_partition_is_committed_and_then_forgotten():
    """The partitions are still the consumer's during the callback, which is the
    last moment it may commit them; whatever finishes later belongs to the new owner."""
    commits: list[str] = []
    watermark = Watermark()

    async def commit() -> None:
        commits.append(str(watermark.advanced()))

    listener = kafka_broker._PartitionListener("test", commit, watermark.forget, set().update)
    watermark.fetched(BOOKING, 0)
    watermark.fetched(BOOKING, 1)
    watermark.finished(BOOKING, 0)

    await listener.on_partitions_revoked([BOOKING])
    watermark.finished(BOOKING, 1)

    assert commits == [str({BOOKING: 1})]
    assert watermark.advanced() == {}


async def test_a_partition_without_a_position_has_its_start_committed(fake_kafka):
    """A group reads a partition without a committed position from the end. Without this
    commit, a consumer killed during its first record there would resume past the record."""
    broker = KafkaEventBroker("kafka:9092", client_name="test")

    async with running(broker):
        await until(lambda: fake_kafka.last)
        consumer = fake_kafka.last
        consumer.position_now = 7
        await consumer.listener.on_partitions_assigned([BOOKING])
        await until(lambda: consumer.commits)

    assert consumer.commits == [{BOOKING: 7}]


async def test_a_partition_with_a_committed_position_is_left_alone(fake_kafka):
    broker = KafkaEventBroker("kafka:9092", client_name="test")

    async with running(broker):
        await until(lambda: fake_kafka.last)
        consumer = fake_kafka.last
        consumer.committed_position = 3
        await consumer.listener.on_partitions_assigned([BOOKING])
        await until(lambda: "committed" in consumer.calls)

    assert consumer.commits == []
    assert consumer.calls.count("committed") == 1  # asked once per assignment


async def test_the_start_of_a_partition_being_read_is_its_first_unfinished_record(fake_kafka):
    """A fetch moves the consumer's position past the records it returned, so that
    position would confirm a record still in flight."""
    broker = KafkaEventBroker("kafka:9092", client_name="test")
    handler = Gated()
    await broker.subscribe("booking.TripRequested", handler)
    fake_kafka.prepared.append(batch((5, "a", b"trip-1")))

    async with running(broker):
        await until(lambda: handler.started == ["a"])
        consumer = fake_kafka.last
        consumer.position_now = 6
        await consumer.listener.on_partitions_assigned([BOOKING])
        await until(lambda: consumer.commits)
        assert consumer.commits == [{BOOKING: 5}]
        handler.release("a")


async def test_a_partition_taken_away_meanwhile_is_tried_again(fake_kafka):
    """The group may reassign its partitions between the question and the commit. The
    loop goes on, and commits the start once the partition is its own again."""
    broker = KafkaEventBroker("kafka:9092", client_name="test")

    async with running(broker) as loop:
        await until(lambda: fake_kafka.last)
        consumer = fake_kafka.last
        consumer.position_now = IllegalStateError("Partition booking-0 is not assigned")
        await consumer.listener.on_partitions_assigned([BOOKING])
        await until(lambda: consumer.calls.count("committed") >= 2)
        assert not loop.done() and consumer.commits == []
        consumer.position_now = 7
        await until(lambda: consumer.commits)

    assert consumer.commits == [{BOOKING: 7}]


@pytest.mark.parametrize("refusal", [CommitFailedError("the group has rebalanced"), IllegalStateError("not assigned")])  # fmt: skip
async def test_a_commit_the_group_refuses_is_a_rebalance_that_happened_and_the_loop_goes_on(fake_kafka, caplog, refusal):  # fmt: skip
    """A consumer that stalled past its session timeout comes back to a group that has
    moved on. Its commit is refused, the new owner receives the events again, and the
    loop keeps delivering: before this rule the loop ended there and consumed nothing more."""
    broker = KafkaEventBroker("kafka:9092", client_name="BookingAgent")
    handled = []

    async def handler(event: WireEvent) -> None:
        handled.append(event.id)

    await broker.subscribe("booking.TripRequested", handler)
    fake_kafka.refusals.append(refusal)
    fake_kafka.prepared.append({BOOKING: [record(0, make_event(id="first"))]})
    fake_kafka.prepared.append({BOOKING: [record(1, make_event(id="second"))]})

    with caplog.at_level(logging.WARNING, logger="EventBroker"):
        await run_until(broker, lambda: fake_kafka.last and fake_kafka.last.commits)

    assert handled == ["first", "second"]  # the loop outlived the refused commit
    assert fake_kafka.last.commits == [{BOOKING: 2}]
    assert "the group has reassigned its partitions" in caplog.text


async def test_a_refused_commit_on_revocation_does_not_stop_the_listener(fake_kafka):
    """The revocation callback commits too, and a refusal there must not break the rebalance."""
    broker = KafkaEventBroker("kafka:9092", client_name="BookingAgent")
    consumer, watermark = FakeConsumer(), Watermark()
    fake_kafka.refusals.append(CommitFailedError("the group has rebalanced"))
    listener = kafka_broker._PartitionListener(
        "BookingAgent",
        lambda: broker._commit_finished(consumer, watermark),
        watermark.forget,
        set().update,
    )
    watermark.fetched(BOOKING, 0)
    watermark.finished(BOOKING, 0)

    await listener.on_partitions_revoked([BOOKING])

    assert consumer.commits == [] and watermark.positions() == {}  # refused, then forgotten


async def test_commit_happens_only_after_the_handler_finishes(fake_kafka):
    broker = KafkaEventBroker("kafka:9092", client_name="test")

    async def handler(event: WireEvent) -> None:
        fake_kafka.last.calls.append(f"handled {event.id}")  # one log with the consumer's

    await broker.subscribe("booking.TripRequested", handler)
    fake_kafka.prepared.append({BOOKING: [record(0, make_event())]})
    await run_until(broker, lambda: fake_kafka.last and fake_kafka.last.commits)

    consumer = fake_kafka.last
    assert consumer.calls == ["start", "handled event-1", "commit", "stop"]
    assert consumer.commits == [{BOOKING: 1}]


async def test_other_types_on_the_topic_are_acknowledged_untouched(fake_kafka):
    """A context topic carries every type of its context. A type nobody here
    subscribed to is committed like any other, and no handler sees it."""
    broker = KafkaEventBroker("kafka:9092", client_name="test")
    seen: list[str] = []

    async def handler(event: WireEvent) -> None:
        seen.append(event.type)

    await broker.subscribe("booking.TripRequested", handler)
    fake_kafka.prepared.append(
        {BOOKING: [record(0, make_event(type="booking.TripChanged"))]}
    )
    await run_until(broker, lambda: fake_kafka.last and fake_kafka.last.commits)

    assert seen == []
    assert fake_kafka.last.commits == [{BOOKING: 1}]


async def test_a_type_nobody_handles_is_finished_at_once_and_waits_in_no_lane(fake_kafka, monkeypatch):  # fmt: skip
    """A component's own facts share their key with the events it handles: a customer's
    reply and the request it answers. Passing them by before the lanes keeps them from
    queueing behind a slow activation of the same key."""
    submitted = []
    submit = kafka_broker.Lanes.submit

    def recording(self, key, work):
        submitted.append(key)
        return submit(self, key, work)

    monkeypatch.setattr(kafka_broker.Lanes, "submit", recording)
    broker = KafkaEventBroker("kafka:9092", client_name="FrontDesk")
    handled = []

    async def handler(event: WireEvent) -> None:
        handled.append(event.type)

    await broker.subscribe("customer.ChatCustomerSent", handler)
    fake_kafka.prepared.append(
        {
            BOOKING: [
                record(0, make_event(id="sent", type="customer.ChatFrontDeskSent"), key=b"1"),
                record(1, make_event(id="said", type="customer.ChatCustomerSent"), key=b"1"),
            ]
        }
    )
    await run_until(broker, lambda: fake_kafka.last and fake_kafka.last.commits)

    assert handled == ["customer.ChatCustomerSent"]
    assert submitted == [b"1"]  # one lane item: the event with a handler
    assert fake_kafka.last.commits[-1] == {BOOKING: 2}  # both are confirmed


async def test_a_context_subscription_reads_the_contexts_topic_and_every_type_on_it(fake_kafka):
    broker = KafkaEventBroker("kafka:9092", client_name="AuditConsumer")
    recorded = []

    async def audit(event: WireEvent) -> None:
        recorded.append(event.type)

    await broker.subscribe("booking.*", audit)
    await broker.subscribe("planning.*", audit)
    fake_kafka.prepared.append(
        {BOOKING: [record(0, make_event(type="booking.TripCreated")), record(1, make_event(type="booking.TripChanged"))]}  # fmt: skip
    )
    await run_until(broker, lambda: fake_kafka.last and fake_kafka.last.commits)

    assert fake_kafka.last.topics == ("booking", "planning")  # a prefix is its context's topic
    assert recorded == ["booking.TripCreated", "booking.TripChanged"]


async def test_both_sides_of_the_conversation_are_logged(fake_kafka, caplog):
    caplog.set_level(logging.INFO, logger="EventBroker")
    broker = KafkaEventBroker("kafka:9092", client_name="test")

    async with broker:
        await broker.publish("booking.SomethingHappened", "test", {"a": 1})
    assert "PUBLISHED" in caplog.text

    async def handler(event: WireEvent) -> None:
        pass

    await broker.subscribe("booking.TripRequested", handler)
    fake_kafka.prepared.append({BOOKING: [record(0, make_event())]})
    await run_until(broker, lambda: fake_kafka.last and fake_kafka.last.commits)
    assert "RECEIVED" in caplog.text


async def test_a_failed_activation_is_delivered_again_after_a_pause(fake_kafka):
    broker = KafkaEventBroker("kafka:9092", client_name="test", retry_delay=0)
    attempts: list[str] = []

    async def flaky_handler(event: WireEvent) -> None:
        attempts.append(event.id)
        if len(attempts) == 1:
            raise RuntimeError("killed mid-inference")

    await broker.subscribe("booking.TripRequested", flaky_handler)
    fake_kafka.prepared.append({BOOKING: [record(0, make_event())]})
    await run_until(broker, lambda: fake_kafka.last and fake_kafka.last.commits)

    assert attempts == ["event-1", "event-1"]
    assert fake_kafka.last.seeks == [(BOOKING, 0)]  # back to the record that failed
    assert fake_kafka.last.calls.index("seek") < fake_kafka.last.calls.index("commit")
    assert fake_kafka.last.commits == [{BOOKING: 1}]  # nothing committed until it succeeded


async def test_a_shutdown_lets_the_work_in_flight_finish_and_commits_it(fake_kafka):
    broker = KafkaEventBroker("kafka:9092", client_name="test", stop_timeout=1)
    gated = Gated()
    await broker.subscribe("booking.TripRequested", gated)
    fake_kafka.prepared.append({BOOKING: [record(0, make_event())]})
    async with running(broker):
        await until(lambda: gated.started)
        asyncio.get_running_loop().call_later(0.02, gated.release, "event-1")
    # Leaving `running()` cancelled the loop while the activation was still running.
    calls = fake_kafka.last.calls
    assert fake_kafka.last.commits == [{BOOKING: 1}]
    assert calls.index("commit") < calls.index("stop")


async def test_a_shutdown_waits_no_longer_than_its_timeout(fake_kafka):
    broker = KafkaEventBroker("kafka:9092", client_name="test", stop_timeout=0.01)
    gated = Gated()  # never released
    await broker.subscribe("booking.TripRequested", gated)
    fake_kafka.prepared.append({BOOKING: [record(0, make_event())]})
    async with running(broker):
        await until(lambda: gated.started)

    assert fake_kafka.last.commits == []  # cancelled unfinished: the event comes back on restart
    assert "stop" in fake_kafka.last.calls


async def test_a_failure_waits_for_the_other_lanes_and_cancels_none_of_them(fake_kafka):
    broker = KafkaEventBroker("kafka:9092", client_name="test", retry_delay=0)
    handled: list[str] = []
    gate = asyncio.Event()

    async def handler(event: WireEvent) -> None:
        if event.id == "event-1" and "event-1" not in handled:
            handled.append(event.id)
            raise RuntimeError("killed mid-inference")
        if event.id == "event-2" and "event-2" not in handled:
            await gate.wait()  # a long activation on another key, in flight when event-1 fails
        handled.append(event.id)

    await broker.subscribe("booking.TripRequested", handler)
    fake_kafka.prepared.append(batch((0, "event-1", b"trip-1"), (1, "event-2", b"trip-2")))
    async with running(broker):
        await until(lambda: "event-1" in handled)
        await asyncio.sleep(0.01)
        assert fake_kafka.last.seeks == []  # the seek waits for trip-2's activation
        gate.set()
        await until(lambda: fake_kafka.last.commits)

    assert handled == ["event-1", "event-2", "event-1", "event-2"]  # finished work behind the failure comes back too
    assert fake_kafka.last.seeks == [(BOOKING, 0)]
    assert fake_kafka.last.commits == [{BOOKING: 2}]


async def test_a_record_failing_max_attempts_times_is_parked_and_passed(fake_kafka):
    broker = KafkaEventBroker("kafka:9092", client_name="test", retry_delay=0, max_attempts=3)
    handled: list[str] = []

    async def handler(event: WireEvent) -> None:
        handled.append(event.id)
        if event.id == "event-1":
            raise RuntimeError("the model answered in prose")

    await broker.subscribe("booking.TripRequested", handler)
    fake_kafka.prepared.append(batch((0, "event-1", b"trip-1"), (1, "event-2", b"trip-1")))
    async with broker:
        await run_until(broker, lambda: fake_kafka.last and fake_kafka.last.commits and fake_kafka.last.commits[-1] == {BOOKING: 2})  # fmt: skip
        sent = FakeProducer.last.sent

    assert handled == ["event-1"] * 3 + ["event-2"]  # three attempts, then the lane moves on
    ((topic, value, key, headers),) = sent
    assert (topic, key) == ("dlq.booking", b"trip-1")  # the context's DLQ, key preserved
    assert json.loads(value)["id"] == "event-1"  # the record as it was
    assert ("attempts", b"3") in headers and any(name == "failure" for name, _ in headers)
    assert fake_kafka.last.seeks == [(BOOKING, 0)] * 2  # two retries, no seek after the parking


async def test_a_port_failure_counts_toward_no_cap(fake_kafka):
    broker = KafkaEventBroker("kafka:9092", client_name="test", retry_delay=0, max_attempts=2)
    attempts: list[str] = []

    async def handler(event: WireEvent) -> None:
        attempts.append(event.id)
        if len(attempts) < 5:
            raise PortFailure("the state store failed: connection refused")

    await broker.subscribe("booking.TripRequested", handler)
    fake_kafka.prepared.append({BOOKING: [record(0, make_event(), b"trip-1")]})
    async with broker:
        await run_until(broker, lambda: fake_kafka.last and fake_kafka.last.commits)
        assert FakeProducer.last.sent == []  # nothing parked: the event was sound all along

    assert attempts == ["event-1"] * 5
    assert fake_kafka.last.commits == [{BOOKING: 1}]


async def test_an_unprocessable_event_is_parked_at_once(fake_kafka):
    broker = KafkaEventBroker("kafka:9092", client_name="test", retry_delay=0, max_attempts=3)
    attempts: list[str] = []

    async def handler(event: WireEvent) -> None:
        attempts.append(event.id)
        raise UnprocessableEvent("BookingAgent has no Trip 1 for booking.TripRequested event-1")

    await broker.subscribe("booking.TripRequested", handler)
    fake_kafka.prepared.append({BOOKING: [record(0, make_event(), b"trip-1")]})
    async with broker:
        await run_until(broker, lambda: fake_kafka.last and fake_kafka.last.commits)
        ((topic, _, key, headers),) = FakeProducer.last.sent

    assert attempts == ["event-1"]  # no retry: it would fail the same way
    assert (topic, key) == ("dlq.booking", b"trip-1")
    assert ("attempts", b"1") in headers
    assert fake_kafka.last.seeks == []
    assert fake_kafka.last.commits == [{BOOKING: 1}]


async def test_without_a_cap_an_unprocessable_event_is_acknowledged(fake_kafka, caplog):
    broker = KafkaEventBroker("kafka:9092", client_name="test", retry_delay=0)
    attempts: list[str] = []

    async def handler(event: WireEvent) -> None:
        attempts.append(event.id)
        raise InvalidEventFormat("booking.TripRequested event-1 never validates")

    await broker.subscribe("booking.TripRequested", handler)
    fake_kafka.prepared.append({BOOKING: [record(0, make_event(), b"trip-1")]})
    caplog.set_level(logging.INFO)
    async with broker:
        await run_until(broker, lambda: fake_kafka.last and fake_kafka.last.commits)
        assert FakeProducer.last.sent == []  # no dead-letter topic to park it on

    assert attempts == ["event-1"]
    assert fake_kafka.last.seeks == []
    assert fake_kafka.last.commits == [{BOOKING: 1}]
    assert "cannot be handled" in caplog.text


def not_a_cloudevent(offset: int, key: bytes | None = None) -> SimpleNamespace:
    """A record some other producer wrote to the topic: JSON, and no event."""
    return SimpleNamespace(
        topic=BOOKING.topic, offset=offset, key=key, value=b'{"hello": "world"}', headers=[]
    )


async def test_a_record_that_is_no_cloudevent_is_parked_at_once(fake_kafka):
    broker = KafkaEventBroker("kafka:9092", client_name="test", retry_delay=0, max_attempts=3)
    handled: list[str] = []

    async def handler(event: WireEvent) -> None:
        handled.append(event.id)

    await broker.subscribe("booking.TripRequested", handler)
    fake_kafka.prepared.append(
        {BOOKING: [not_a_cloudevent(0, b"trip-1"), record(1, make_event(), b"trip-1")]}
    )
    async with broker:
        await run_until(broker, lambda: fake_kafka.last and fake_kafka.last.commits and fake_kafka.last.commits[-1] == {BOOKING: 2})  # fmt: skip
        ((topic, value, key, headers),) = FakeProducer.last.sent

    assert handled == ["event-1"]  # the event behind it is not held up
    assert (topic, value, key) == ("dlq.booking", b'{"hello": "world"}', b"trip-1")
    assert dict(headers)["failure"].startswith(b"InvalidEventFormat(")
    assert ("attempts", b"1") in headers
    assert fake_kafka.last.seeks == []  # no retry: the same bytes would fail the same way


async def test_without_a_cap_a_record_that_is_no_cloudevent_is_acknowledged(fake_kafka, caplog):
    broker = KafkaEventBroker("kafka:9092", client_name="test", retry_delay=0)

    async def handler(event: WireEvent) -> None:
        raise AssertionError("no event was decoded, so no handler runs")

    await broker.subscribe("booking.TripRequested", handler)
    fake_kafka.prepared.append({BOOKING: [not_a_cloudevent(0)]})
    caplog.set_level(logging.INFO)
    async with broker:
        await run_until(broker, lambda: fake_kafka.last and fake_kafka.last.commits)
        assert FakeProducer.last.sent == []

    assert fake_kafka.last.seeks == []
    assert fake_kafka.last.commits == [{BOOKING: 1}]
    assert "is no CloudEvent" in caplog.text


class Gated:
    """A handler that blocks each event until the test releases it by id."""

    def __init__(self) -> None:
        self.started: list[str] = []
        self.gates: dict[str, asyncio.Event] = {}

    async def __call__(self, event: WireEvent) -> None:
        self.started.append(event.id)
        await self.gates.setdefault(event.id, asyncio.Event()).wait()

    def release(self, *ids: str) -> None:
        for event_id in ids:
            self.gates.setdefault(event_id, asyncio.Event()).set()


def batch(*items: tuple[int, str, bytes | None]) -> dict:
    """Records for one partition: (offset, event id, record key)."""
    return {BOOKING: [record(offset, make_event(id=id), key) for offset, id, key in items]}


async def test_events_sharing_a_key_are_handled_one_at_a_time_in_order(fake_kafka):
    broker = KafkaEventBroker("kafka:9092", client_name="test")
    handler = Gated()
    await broker.subscribe("booking.TripRequested", handler)
    fake_kafka.prepared.append(batch((0, "a", b"trip-1"), (1, "b", b"trip-1"), (2, "c", b"trip-1")))

    async with running(broker):
        await until(lambda: handler.started == ["a"])
        handler.release("a")
        await until(lambda: handler.started == ["a", "b"])
        handler.release("b", "c")
        await until(lambda: fake_kafka.last.commits == [{BOOKING: 1}, {BOOKING: 3}])


async def test_events_of_different_keys_are_handled_concurrently(fake_kafka):
    broker = KafkaEventBroker("kafka:9092", client_name="test")
    handler = Gated()
    await broker.subscribe("booking.TripRequested", handler)
    fake_kafka.prepared.append(batch((0, "a", b"trip-1"), (1, "b", b"trip-2"), (2, "c", b"trip-3")))

    async with running(broker):
        await until(lambda: handler.started == ["a", "b", "c"])  # none waited for another
        handler.release("a", "b", "c")
        await until(lambda: fake_kafka.last.commits and fake_kafka.last.commits[-1] == {BOOKING: 3})


async def test_an_event_without_a_key_gets_a_lane_of_its_own(fake_kafka):
    broker = KafkaEventBroker("kafka:9092", client_name="test")
    handler = Gated()
    await broker.subscribe("booking.TripRequested", handler)
    fake_kafka.prepared.append(batch((0, "a", None), (1, "b", None)))

    async with running(broker):
        await until(lambda: handler.started == ["a", "b"])
        handler.release("a", "b")


async def test_the_commit_follows_the_watermark_not_the_fastest_lane(fake_kafka):
    """Offsets 0 and 2 finish while 1 is still running: only 0 is confirmed.
    Everything from 1 on would come back after a crash, 2 included."""
    broker = KafkaEventBroker("kafka:9092", client_name="test")
    handler = Gated()
    await broker.subscribe("booking.TripRequested", handler)
    fake_kafka.prepared.append(batch((0, "a", b"trip-1"), (1, "b", b"trip-2"), (2, "c", b"trip-3")))

    async with running(broker):
        await until(lambda: len(handler.started) == 3)
        handler.release("a", "c")
        await until(lambda: fake_kafka.last.commits == [{BOOKING: 1}])
        handler.release("b")
        await until(lambda: fake_kafka.last.commits == [{BOOKING: 1}, {BOOKING: 3}])


async def test_a_full_consumer_pauses_fetching_and_resumes_when_a_lane_frees(fake_kafka):
    broker = KafkaEventBroker("kafka:9092", client_name="test", max_in_flight=2)
    handler = Gated()
    await broker.subscribe("booking.TripRequested", handler)
    fake_kafka.prepared.append(batch((0, "a", b"trip-1"), (1, "b", b"trip-2")))
    fake_kafka.prepared.append(batch((2, "c", b"trip-3")))

    async with running(broker):
        await until(lambda: "pause" in fake_kafka.last.calls)
        await until(lambda: handler.started == ["a", "b"])
        for _ in range(5):
            await asyncio.sleep(0)
        assert handler.started == ["a", "b"]  # the third record is not fetched while full
        handler.release("a")
        await until(lambda: handler.started == ["a", "b", "c"])
        assert fake_kafka.last.calls.index("resume") > fake_kafka.last.calls.index("pause")
        handler.release("b", "c")


# Receive reports: with ``report_received``, the adapter queues a ``log.EventReceived`` for
# each event handed to its handlers, and never awaits its delivery.


def sent_record(sent: tuple) -> SimpleNamespace:
    """A record sent through the fake producer, in the shape read by ``decode``."""
    topic, value, key, headers = sent
    return SimpleNamespace(topic=topic, offset=0, key=key, value=value, headers=headers)


def broker_warnings(caplog) -> list[str]:
    return [
        r.getMessage()
        for r in caplog.records
        if r.name == "EventBroker" and r.levelno == logging.WARNING
    ]


async def test_without_the_setting_nothing_is_reported(fake_kafka, monkeypatch):
    called = []

    async def report(*args) -> None:
        called.append(args)

    monkeypatch.setattr(kafka_broker.reports, "report", report)
    broker = KafkaEventBroker("kafka:9092", client_name="Planner")
    handled = []

    async def handler(event: WireEvent) -> None:
        handled.append(event.id)

    await broker.subscribe("booking.TripRequested", handler)
    fake_kafka.prepared.append({BOOKING: [record(0, make_event())]})
    async with broker:
        await run_until(broker, lambda: fake_kafka.last and fake_kafka.last.commits)

    assert handled == ["event-1"]
    assert called == []
    assert FakeProducer.last.sent == []


async def test_a_received_event_is_reported_on_log_before_its_handlers_run(fake_kafka, monkeypatch):  # fmt: skip
    monkeypatch.setattr(kafka_broker.reports.socket, "gethostname", lambda: "planner-7f9c")
    broker = KafkaEventBroker("kafka:9092", client_name="Planner", report_received=True)
    seen_by_handler: list[list] = []

    async def handler(event: WireEvent) -> None:
        seen_by_handler.append(list(FakeProducer.last.sent))

    await broker.subscribe("booking.TripRequested", handler)
    event = make_event(correlationid="journey-1", partitionkey="trip-1", identitytoken="signed")
    fake_kafka.prepared.append({BOOKING: [record(4, event, key=b"trip-1")]})
    async with broker:
        await run_until(broker, lambda: fake_kafka.last and fake_kafka.last.commits)

    ((sent,),) = seen_by_handler  # queued before the handler was called
    topic, _value, key, _headers = sent
    report = decode(sent_record(sent))
    assert topic == "log"
    assert key == b"trip-1"  # the received event's partition key orders its reports
    uuid.UUID(report.id)  # generated
    assert report.type == "log.EventReceived"
    assert report.source == "Planner"
    assert report.causationid == "event-1"
    assert report.correlationid == "journey-1"  # the received event's own
    assert report.partitionkey == "trip-1"
    assert report.data == {
        "event": event.model_dump(mode="json", exclude_none=True, exclude={"identitytoken"}),
        "receiver": "Planner",
        "replica": "planner-7f9c",
    }  # nothing of the broker: no topic, partition or offset
    assert "identitytoken" not in report.data["event"]
    assert report.data["event"]["correlationid"] == "journey-1"


async def test_a_report_of_an_event_without_a_correlation_or_a_key_starts_one(fake_kafka):
    broker = KafkaEventBroker("kafka:9092", client_name="Planner", report_received=True)

    async def handler(event: WireEvent) -> None:
        pass

    await broker.subscribe("booking.TripRequested", handler)
    fake_kafka.prepared.append({BOOKING: [record(0, make_event())]})
    async with broker:
        await run_until(broker, lambda: fake_kafka.last and fake_kafka.last.commits)

    (sent,) = FakeProducer.last.sent
    report = decode(sent_record(sent))
    assert sent[2] is None  # no key: the received event has no partition key
    assert report.correlationid == "event-1"  # the received event's id starts the correlation
    assert report.causationid == "event-1"
    assert "partitionkey" not in report.model_dump(exclude_none=True)


@pytest.fixture(params=["build", "send"])
def failing_report(request, monkeypatch):
    """A report that fails before it is queued: built, or handed to the producer."""

    def refused(*args, **kwargs):
        raise RuntimeError("no report this time")

    async def unreachable(self, *args, **kwargs):
        raise KafkaError("Kafka is unreachable")

    if request.param == "build":
        monkeypatch.setattr(kafka_broker.reports, "received", refused)
    else:
        monkeypatch.setattr(FakeProducer, "send", unreachable)


async def test_a_report_that_fails_to_be_queued_leaves_the_event_handled(fake_kafka, failing_report, caplog):  # fmt: skip
    caplog.set_level(logging.INFO)
    broker = KafkaEventBroker("kafka:9092", client_name="Planner", report_received=True)
    handled = []

    async def handler(event: WireEvent) -> None:
        handled.append(event.id)

    await broker.subscribe("booking.TripRequested", handler)
    fake_kafka.prepared.append({BOOKING: [record(0, make_event())]})
    async with broker:
        await run_until(broker, lambda: fake_kafka.last and fake_kafka.last.commits)

    assert handled == ["event-1"]
    assert fake_kafka.last.commits == [{BOOKING: 1}]  # acknowledged
    (warning,) = broker_warnings(caplog)
    assert "Planner" in warning and "event-1" in warning
    assert "TripRequested" not in warning


async def test_a_report_lost_on_delivery_is_one_warning_and_its_failure_is_retrieved(fake_kafka, caplog):  # fmt: skip
    caplog.set_level(logging.INFO)
    broker = KafkaEventBroker("kafka:9092", client_name="Planner", report_received=True)
    handled = []

    async def handler(event: WireEvent) -> None:
        handled.append(event.id)

    await broker.subscribe("booking.TripRequested", handler)
    fake_kafka.prepared.append({BOOKING: [record(0, make_event())]})
    async with broker:
        await run_until(broker, lambda: fake_kafka.last and fake_kafka.last.commits)
        (delivery,) = FakeProducer.last.deliveries
        FakeProducer.last.deliveries.clear()
        delivery.set_exception(KafkaError("the leader is gone"))
        await asyncio.sleep(0)  # the done-callback runs
    del delivery
    gc.collect()  # a failure never retrieved is logged here, when the future is collected

    assert handled == ["event-1"]
    assert fake_kafka.last.commits == [{BOOKING: 1}]
    (warning,) = broker_warnings(caplog)
    assert "Planner" in warning and "event-1" in warning
    assert [r for r in caplog.records if r.name == "asyncio"] == []


async def test_a_cancelled_report_passes_the_cancellation_on():
    async def cancelled(event: WireEvent) -> None:
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await kafka_broker.reports.report(make_event(), "Planner", cancelled)


async def test_an_event_of_the_log_context_is_never_reported(fake_kafka):
    broker = KafkaEventBroker("kafka:9092", client_name="Dashboard", report_received=True)
    handled = []

    async def handler(event: WireEvent) -> None:
        handled.append(event.type)

    await broker.subscribe("log.*", handler)
    fake_kafka.prepared.append({BOOKING: [record(0, make_event(type="log.EventReceived"))]})
    async with broker:
        await run_until(broker, lambda: fake_kafka.last and fake_kafka.last.commits)

    assert handled == ["log.EventReceived"]
    assert FakeProducer.last.sent == []


async def test_publish_still_waits_and_prints_its_card_while_a_report_prints_none(fake_kafka, caplog):  # fmt: skip
    caplog.set_level(logging.INFO, logger="EventBroker")
    broker = KafkaEventBroker("kafka:9092", client_name="Planner", report_received=True)

    async def handler(event: WireEvent) -> None:
        pass

    await broker.subscribe("booking.TripRequested", handler)
    fake_kafka.prepared.append({BOOKING: [record(0, make_event())]})
    async with broker:
        await broker.publish("booking.SomethingHappened", "Planner", {"a": 1})
        await run_until(broker, lambda: fake_kafka.last and fake_kafka.last.commits)

    assert [topic for topic, *_ in FakeProducer.last.sent] == ["booking", "log"]
    assert len(FakeProducer.last.deliveries) == 1  # only the report went through send
    messages = [r.getMessage() for r in caplog.records if r.name == "EventBroker"]
    assert sum("PUBLISHED" in m for m in messages) == 1
    assert sum("RECEIVED" in m for m in messages) == 1
    assert not any("log.EventReceived" in m for m in messages)
