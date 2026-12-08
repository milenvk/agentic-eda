"""Unit tests for the Audit Consumer."""

import json

from agentic_eda.broker import WireEvent
from audit_consumer.consumer import audit_line, record


def make_event(event_id: str) -> WireEvent:
    return WireEvent(
        id=event_id,
        type="booking.TripRequested",
        source="RequestTripScript",
        data={"destination": "Lisbon"},
        time="2026-08-16T00:00:00+00:00",
    )


def test_audit_line_is_the_full_fact_as_json():
    line = json.loads(audit_line(make_event("event-1")))
    assert line == {
        "specversion": "1.0",
        "id": "event-1",
        "type": "booking.TripRequested",
        "source": "RequestTripScript",
        "time": "2026-08-16T00:00:00Z",
        "data": {"destination": "Lisbon"},
    }


async def test_record_appends_one_line_per_event(tmp_path):
    log_path = str(tmp_path / "audit.log")

    await record(log_path, make_event("event-1"))
    await record(log_path, make_event("event-2"))

    lines = open(log_path).read().splitlines()
    assert [json.loads(line)["id"] for line in lines] == ["event-1", "event-2"]


def test_it_subscribes_to_every_event_type_the_system_has():
    """Through chapter 3 a subscription names one type, so the list follows the catalog."""
    from audit_consumer.__main__ import EVENT_TYPES
    from travel_agency import event_types

    declared = {value for name, value in vars(event_types).items() if name.isupper()}
    assert sorted(EVENT_TYPES) == sorted(declared)
    assert len(EVENT_TYPES) == len(set(EVENT_TYPES)) == 14  # two of planning, twelve of booking
