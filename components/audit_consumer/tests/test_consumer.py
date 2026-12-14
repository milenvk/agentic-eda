"""Unit tests for the Audit Consumer."""

import contextlib
import json
import re

import pytest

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


# The types of Chapters 1 to 3, two of planning and twelve of booking, each named here.
THE_FOURTEEN = [
    "planning.PlanRequested",
    "planning.PlanProposed",
    "booking.TripRequested",
    "booking.TripRequestRejected",
    "booking.TripCreated",
    "booking.OptionSelectionRequested",
    "booking.ProposalRejectionRequested",
    "booking.TripChangeRequested",
    "booking.ProposalReady",
    "booking.ItineraryApproved",
    "booking.ProposalRejected",
    "booking.TripChanged",
    "booking.ClarificationRequested",
    "booking.TripActionRefused",
]


class Recorder:
    """A broker standing in for Kafka: it records each subscription and delivers nothing."""

    def __init__(self) -> None:
        self.opened = False
        self.subscribed: list[str] = []

    async def subscribe(self, event_type: str, handler) -> None:
        self.subscribed.append(event_type)

    async def run(self) -> None:
        return None


@pytest.fixture
def broker(monkeypatch, tmp_path) -> Recorder:
    """`main` run against the recorder in place of the configured broker."""
    from audit_consumer import __main__ as entry

    recorder = Recorder()

    @contextlib.asynccontextmanager
    async def event_broker(source: str):
        recorder.opened = True
        yield recorder

    monkeypatch.setattr(entry, "event_broker", event_broker)
    monkeypatch.setenv("AUDIT_LOG", str(tmp_path / "audit.log"))
    return recorder


async def run_main() -> None:
    from audit_consumer.__main__ import main

    await main()


@pytest.mark.parametrize("setting", [None, "", "   "], ids=["unset", "empty", "spaces"])
async def test_unset_it_subscribes_to_each_type_of_chapters_1_to_3_once_and_to_no_prefix(
    broker, monkeypatch, setting
):
    if setting is None:
        monkeypatch.delenv("AUDIT_CONTEXTS", raising=False)
    else:
        monkeypatch.setenv("AUDIT_CONTEXTS", setting)

    await run_main()

    assert broker.subscribed == THE_FOURTEEN


@pytest.mark.parametrize(
    "setting, prefixes",
    [
        (
            "booking,customer,destination,planning,support",
            ["booking.*", "customer.*", "destination.*", "planning.*", "support.*"],
        ),
        (" booking , customer,booking", ["booking.*", "customer.*"]),
    ],
    ids=["every context", "spaces and a name twice"],
)
async def test_set_it_subscribes_to_one_prefix_for_each_context_named_and_to_no_exact_type(
    broker, monkeypatch, setting, prefixes
):
    """Spaces around a name are dropped, and a name given twice is subscribed once, where it
    first appears."""
    monkeypatch.setenv("AUDIT_CONTEXTS", setting)

    await run_main()

    assert broker.subscribed == prefixes


@pytest.mark.parametrize("named", ["policy", "booking,billing", "Booking", "booking.*", "booking,"])
async def test_a_name_that_is_no_context_of_the_event_types_stops_it_at_start(
    broker, monkeypatch, named
):
    """`policy` is a context of the designs with no event type yet, so it is refused too, and
    so is the empty name after a trailing comma."""
    monkeypatch.setenv("AUDIT_CONTEXTS", named)
    wrong = named.split(",")[-1]

    with pytest.raises(RuntimeError, match=re.escape(repr(wrong))):
        await run_main()

    assert not broker.opened and broker.subscribed == []
