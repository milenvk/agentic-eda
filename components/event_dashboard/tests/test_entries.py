"""Events to entries, both kinds, their time, and the bounded history in time order."""

import json
import logging
from datetime import datetime, timedelta, timezone

import pytest
from agentic_eda import reports
from agentic_eda.broker import WireEvent

from event_dashboard import entries
from event_dashboard.entries import History, entry_of, handler

CONTEXTS = ("planning", "booking")


def event(event_id="event-1", event_type="booking.TripRequested", **attributes) -> WireEvent:
    return WireEvent(
        id=event_id,
        type=event_type,
        source=attributes.pop("source", "RequestTripScript"),
        time=attributes.pop("time", "2026-08-16T10:15:02.123+00:00"),
        datacontenttype="application/json",
        data=attributes.pop("data", {"destination": "Lisbon"}),
        **attributes,
    )


def report_of(received: WireEvent, receiver="BookingAgent", replica="booking-agent-1") -> WireEvent:
    return reports.received(received, receiver, replica)


def test_a_published_entry_is_the_event_whole_without_null_attributes():
    published = event(correlationid="flow-1", partitionkey="trip-1")

    assert entry_of(published, CONTEXTS) == {
        "at": "2026-08-16T10:15:02.123000Z",
        "kind": "published",
        "event": {
            "specversion": "1.0",
            "id": "event-1",
            "type": "booking.TripRequested",
            "source": "RequestTripScript",
            "time": "2026-08-16T10:15:02.123000Z",
            "datacontenttype": "application/json",
            "data": {"destination": "Lisbon"},
            "correlationid": "flow-1",
            "partitionkey": "trip-1",
        },
    }


def test_a_received_entry_holds_the_event_as_received_with_its_receiver_and_report():
    received = event(correlationid="flow-1")
    report = report_of(received)

    entry = entry_of(report, CONTEXTS)

    assert entry["kind"] == "received"
    assert entry["event"] == received.model_dump(mode="json", exclude_none=True)
    assert entry["causationid"] == "event-1" == entry["event"]["id"]
    assert entry["receiver"] == "BookingAgent"
    assert entry["replica"] == "booking-agent-1"
    assert entry["report"] == {
        "id": report.id,
        "time": report.model_dump(mode="json")["time"],
    }
    assert entry["report"]["time"].endswith("Z")
    # Its time is the report's, not the time of the event received.
    assert entry["at"] == report.time.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    assert entry["at"] != entry["event"]["time"]


def test_a_published_entry_is_at_its_events_time_in_utc():
    entry = entry_of(event(time="2026-08-16T12:15:02.5+02:00"), CONTEXTS)

    assert entry["at"] == "2026-08-16T10:15:02.500000Z"
    assert entry["event"]["time"] == "2026-08-16T12:15:02.500000+02:00"  # the event as published


def test_an_entry_with_no_time_is_at_the_moment_it_is_read():
    read_at = datetime(2026, 12, 14, 9, 30, 5, 123000, tzinfo=timezone.utc)

    entry = entry_of(event(time=None), CONTEXTS, clock=lambda: read_at)

    assert "time" not in entry["event"]
    assert entry["at"] == "2026-12-14T09:30:05.123000Z"


def test_the_clock_is_read_only_where_the_time_is_missing():
    def no_clock():
        raise AssertionError("the clock was read")

    assert entry_of(event(), CONTEXTS, clock=no_clock)["at"] == "2026-08-16T10:15:02.123000Z"
    assert entry_of(report_of(event()), CONTEXTS, clock=no_clock)["at"].endswith("Z")


def test_neither_kind_carries_an_identitytoken():
    carrying = event(identitytoken="secret-token")
    report = report_of(carrying)
    # A report written by another adapter could still hold one: it is left out here too.
    report.data["event"]["identitytoken"] = "secret-token"

    published = entry_of(carrying, CONTEXTS)
    received = entry_of(report, CONTEXTS)

    assert "identitytoken" not in published["event"]
    assert "identitytoken" not in received["event"]
    assert "secret-token" not in repr(published) + repr(received)


def test_non_finite_numbers_become_null_in_both_kinds():
    nan, inf = float("nan"), float("inf")
    published = event(data={"price": nan, "limits": [inf, -inf, 1.5], "nested": {"rate": nan}})
    report = report_of(event(data={"price": 1.0}))
    report.data["event"]["data"]["price"] = nan

    for entry in (entry_of(published, CONTEXTS), entry_of(report, CONTEXTS)):
        json.dumps(entry, allow_nan=False)  # valid JSON
    assert entry_of(published, CONTEXTS)["event"]["data"] == {
        "price": None,
        "limits": [None, None, 1.5],
        "nested": {"rate": None},
    }
    assert entry_of(report, CONTEXTS)["event"]["data"] == {"price": None}


def test_another_log_type_is_passed_by_without_a_line(caplog):
    later_kind = event(event_type="log.EventHandled", data={"anything": 1})

    assert entry_of(later_kind, CONTEXTS) is None
    assert caplog.records == []


def test_an_event_of_a_context_not_shown_makes_no_entry():
    assert entry_of(event(event_type="customer.PreferencesUpdated"), CONTEXTS) is None


@pytest.mark.parametrize(
    "spoil",
    [
        lambda data, attributes: data.pop("event"),
        lambda data, attributes: data.pop("receiver"),
        lambda data, attributes: data.pop("replica"),
        lambda data, attributes: data.update(event="not an object"),
        lambda data, attributes: data.update(receiver=7),
        lambda data, attributes: data.update(replica=None),
        lambda data, attributes: attributes.pop("causationid"),
        lambda data, attributes: attributes.pop("time"),
    ],
)
async def test_a_malformed_report_is_skipped_with_one_warning_naming_its_id(spoil, caplog):
    good = report_of(event()).model_dump(mode="json", exclude_none=True)
    data = good.pop("data")
    spoil(data, good)
    malformed = WireEvent(data=data, **good)
    history = History()

    with caplog.at_level(logging.WARNING, logger="EventDashboard"):
        await handler(CONTEXTS, history)(malformed)

    assert history.entries() == []
    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert malformed.id in warnings[0].getMessage()


async def test_the_handler_numbers_the_entries_in_the_order_of_its_calls_and_keeps_them_in_time_order():
    history = History()
    handle = handler(CONTEXTS, history)
    first = event("event-1", time="2026-08-16T10:15:02+00:00")

    await handle(first)
    await handle(event("event-2", "log.EventHandled", data={}))  # passed by: no step
    await handle(report_of(first))  # reported now, after both events
    await handle(event("event-3", "planning.PlanRequested", time="2026-08-16T10:15:03+00:00"))

    assert [(entry["step"], entry["kind"]) for entry in history.entries()] == [
        (1, "published"),
        (3, "published"),
        (2, "received"),
    ]


async def test_the_handler_never_raises(monkeypatch):
    history = History()
    handle = handler(CONTEXTS, history)

    def broken(event, contexts):
        raise RuntimeError("an entry that cannot be built")

    monkeypatch.setattr(entries, "entry_of", broken)
    await handle(event())  # returns

    monkeypatch.undo()

    def failing_listener(entry):
        raise RuntimeError("a listener failing")

    history.listen(failing_listener)
    await handle(event())  # returns
    assert len(history.entries()) == 1


def at(seconds: float) -> str:
    """An entry's time, the seconds given after a fixed instant."""
    instant = datetime(2026, 8, 16, 10, 15, tzinfo=timezone.utc) + timedelta(seconds=seconds)
    return instant.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def entry(event_id: str, seconds: float) -> dict:
    return {"at": at(seconds), "kind": "published", "event": {"id": event_id}}


def ids(history: History) -> list[str]:
    return [kept["event"]["id"] for kept in history.entries()]


def test_the_history_holds_its_entries_in_time_order_with_steps_in_arrival_order():
    history = History()
    for event_id, seconds in [("b", 2), ("d", 4), ("a", 1), ("c", 3), ("c-again", 3)]:
        history.add(entry(event_id, seconds))

    assert ids(history) == ["a", "b", "c", "c-again", "d"]
    # One time, two entries: the earlier arrival first.
    assert [kept["step"] for kept in history.entries()] == [3, 1, 4, 5, 2]


def test_the_bounded_history_drops_its_oldest_entry_first():
    history = History(bound=3)
    for number in range(1, 6):
        history.add(entry(f"event-{number}", number))

    assert [kept["step"] for kept in history.entries()] == [3, 4, 5]
    assert ids(history) == ["event-3", "event-4", "event-5"]


def test_a_full_history_drops_the_entry_of_the_oldest_time_not_the_first_arrived():
    history = History(bound=3)
    for event_id, seconds in [("late", 10), ("early", 1), ("middle", 5)]:
        history.add(entry(event_id, seconds))

    history.add(entry("newest", 20))

    assert ids(history) == ["middle", "late", "newest"]


def test_an_entry_older_than_every_entry_of_a_full_history_is_neither_kept_nor_numbered():
    history = History(bound=2)
    heard: list[dict] = []
    history.listen(heard.append)
    history.add(entry("b", 2))
    history.add(entry("c", 3))

    assert history.add(entry("too-old", 1)) is None

    assert ids(history) == ["b", "c"]
    assert [kept["event"]["id"] for kept in heard] == ["b", "c"]  # never sent
    # The next entry kept takes the next step: the steps sent have no gap.
    assert history.add(entry("d", 4))["step"] == 3
    assert [kept["step"] for kept in history.entries()] == [2, 3]


def test_an_entry_of_the_time_of_the_oldest_in_a_full_history_is_kept_as_the_later():
    history = History(bound=2)
    history.add(entry("a", 1))
    history.add(entry("b", 2))

    history.add(entry("a-again", 1))

    assert ids(history) == ["a-again", "b"]


def test_a_listener_receives_each_entry_numbered():
    history = History()
    heard: list[dict] = []
    history.listen(heard.append)

    history.add(entry("event-1", 1))

    assert heard == [{"step": 1, "at": at(1), "kind": "published", "event": {"id": "event-1"}}]


def test_a_history_of_no_entry_is_refused():
    with pytest.raises(ValueError):
        History(bound=0)
