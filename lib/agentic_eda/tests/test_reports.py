"""Unit tests for receive reports: their envelope, their data, and which events have one."""

import uuid
from datetime import datetime, timedelta, timezone

from agentic_eda import reports
from agentic_eda.broker import WireEvent


def make_event(**overrides) -> WireEvent:
    fields = dict(
        id="event-1",
        type="booking.TripRequested",
        source="FrontDesk",
        data={"destination": "Lisbon"},
        time="2026-08-16T00:00:00+00:00",
        subject="trip",
    )
    fields.update(overrides)
    return WireEvent(**fields)


def report_of(event: WireEvent) -> WireEvent:
    return reports.received(event, "Planner", "planner-7f9c")


def test_an_event_of_any_context_but_log_is_reported():
    assert reports.is_reported(make_event())
    assert reports.is_reported(make_event(type="system.HeartbeatSent"))
    assert reports.is_reported(make_event(type="logistics.ParcelSent"))  # a context, not a prefix


def test_a_report_is_never_itself_reported():
    assert not reports.is_reported(make_event(type=reports.EVENT_RECEIVED))
    assert not reports.is_reported(make_event(type="log.SomethingElse"))


def test_a_report_is_the_receivers_event_on_the_log_topic():
    before = datetime.now(timezone.utc)
    report = report_of(make_event())

    assert report.type == "log.EventReceived" == reports.EVENT_RECEIVED
    assert report.source == "Planner"
    assert report.datacontenttype == "application/json"
    assert before - timedelta(seconds=1) <= report.time <= datetime.now(timezone.utc)
    assert report.time.utcoffset() == timedelta(0)
    uuid.UUID(report.id)


def test_each_report_has_an_id_of_its_own():
    event = make_event()
    assert report_of(event).id != report_of(event).id


def test_a_report_is_caused_by_the_event_and_keeps_its_correlation_and_key():
    report = report_of(make_event(correlationid="journey-1", partitionkey="trip-1"))

    assert report.causationid == "event-1"
    assert report.correlationid == "journey-1"
    assert report.partitionkey == "trip-1"


def test_an_event_without_a_correlation_starts_one_and_a_report_without_a_key_has_none():
    report = report_of(make_event())

    assert report.causationid == "event-1"
    assert report.correlationid == "event-1"
    assert "partitionkey" not in report.model_dump(exclude_none=True)


def test_a_report_holds_the_event_as_received_without_its_identity_token():
    event = make_event(correlationid="journey-1", identitytoken="signed")
    report = report_of(event)

    assert report.data == {
        "event": {
            "specversion": "1.0",
            "id": "event-1",
            "type": "booking.TripRequested",
            "source": "FrontDesk",
            "time": "2026-08-16T00:00:00Z",
            "subject": "trip",
            "correlationid": "journey-1",
            "data": {"destination": "Lisbon"},
        },
        "receiver": "Planner",
        "replica": "planner-7f9c",
    }  # nothing of the broker: no topic, partition or offset
