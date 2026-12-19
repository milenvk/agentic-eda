"""The readers of a run's records: the audit record's lines, and the reports of events received.

Reading the broker itself needs Kafka, and is proven by the gates using it.
"""

import json
from datetime import datetime, timezone

from gate_support.records import Receptions, in_time_order, read_audit

from agentic_eda.broker import WireEvent
from agentic_eda.reports import received


def event(id: str, second: int, type_: str = "planning.PlanRequested") -> WireEvent:
    return WireEvent(
        id=id,
        type=type_,
        source="Someone",
        time=datetime(2027, 1, 1, 0, 0, second, tzinfo=timezone.utc),
        data={},
    )


def test_no_audit_record_before_the_consumer_creates_it(tmp_path):
    assert read_audit(tmp_path / "audit.log") is None


def test_the_audit_record_is_read_one_event_per_whole_line(tmp_path):
    path = tmp_path / "audit.log"
    path.write_text(json.dumps({"id": "a"}) + "\n" + json.dumps({"id": "b"}) + "\n")
    assert read_audit(path) == [{"id": "a"}, {"id": "b"}]


def test_a_last_line_still_being_written_is_left_for_the_next_reading(tmp_path):
    path = tmp_path / "audit.log"
    path.write_text(json.dumps({"id": "a"}) + "\n" + '{"id": "b", "ty')
    assert read_audit(path) == [{"id": "a"}]


def test_events_are_put_in_the_order_of_their_time_across_partitions():
    late, early = event("late", 5), event("early", 1)
    assert [e.id for e in in_time_order([late, early])] == ["early", "late"]


def test_receptions_count_the_reports_of_one_event_received_by_one_receiver():
    request = event("request-1", 1)
    other = event("request-2", 2)
    reports = [
        received(request, "PlannerAgent", "a1"),
        received(request, "PlannerAgent", "a1"),
        received(request, "AuditConsumer", "b2"),
        received(other, "PlannerAgent", "a1"),
        event("unrelated", 3),  # an event of another type is no report
    ]
    receptions = Receptions.of(reports)
    assert receptions.count("PlannerAgent", "request-1") == 2
    assert [r.time for r in receptions.by("AuditConsumer", "request-1")] == [reports[2].time]
    assert receptions.count("AuditConsumer", "request-1") == 1
    assert receptions.count("RequestTripScript", "request-1") == 0
    assert receptions.receivers("request-1") == ["AuditConsumer", "PlannerAgent", "PlannerAgent"]
