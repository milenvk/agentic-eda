"""The five acts on the event dashboard: every event published, and every reception reported.

The dashboard reads from the beginning, so its history holds the acts' events. Each test
reads `planning` and `booking` from the beginning, as its own consumer, and polls the
dashboard's `/history` until each event read there has a published entry, each event of a type
consumed by the Planner or the Booking agent has a received entry from that component, and a
channel of the workflow or wishes phase, a short-lived client closed before this test, appears among the
receivers of an event read. The test's own reader has a client name of another prefix, so its
receptions (and those of the reader of an earlier phase) never stand in for a channel's.

The `dashboard` phase runs on the dashboard started with the stack. The `dashboard_replay`
phase runs on a dashboard started again after the five acts, as a new consumer: its history is
the broker's history read again, and it comes in time order.
"""

import asyncio
import json
import os
import time
import urllib.request
from contextlib import suppress
from datetime import datetime
from uuid import uuid4

import pytest
from agentic_eda.broker import WireEvent
from agentic_eda.connect import event_broker
from conftest import PATIENCE
from travel_agency import event_types

DASHBOARD = os.environ["DASHBOARD_URL"]
POLL_SECONDS = 0.5
DEADLINE_SECONDS = 30
QUIET_SECONDS = 5  # with nothing new for this long, the topics have been read to their end

# The types consumed by each component, under its client name (`COMPONENT_NAME` in its
# Dockerfile). The test's image holds no component package, so the lists are written out here.
SUBSCRIBED = {
    # components/planner/planner/wiring.py: eda.consumes(PlanRequested)
    "PlannerAgent": {event_types.PLAN_REQUESTED},
    # components/booking_agent/booking_agent/wiring.py: eda.consumes(TripRequested, ...)
    "BookingAgent": {
        event_types.TRIP_REQUESTED,
        event_types.TRIP_CHANGE_REQUESTED,
        event_types.OPTION_SELECTION_REQUESTED,
        event_types.PROPOSAL_REJECTION_REQUESTED,
        event_types.PLAN_PROPOSED,
    },
}
# The channels opened by `open_channel` in conftest.py (one or more a test, each closed when its
# test ends). Only the workflow and wishes phases open channels before the dashboard's phases.
TESTS_CLIENT = "IntegrationTests-"
# The reader below, one a phase: a prefix of its own, so it is never taken for a channel.
READER_CLIENT = "DashboardReader-"
# The types received by a channel of the workflow and wishes phases: `Channel.listen` in conftest.py subscribes
# to `TO_THE_CUSTOMER`, read from customer_channel.py.
TO_THE_CHANNELS = {
    event_types.TRIP_CREATED,
    event_types.TRIP_REQUEST_REJECTED,
    event_types.TRIP_CHANGED,
    event_types.TRIP_ACTION_REFUSED,
    event_types.PROPOSAL_READY,
    event_types.CLARIFICATION_REQUESTED,
    event_types.ITINERARY_APPROVED,
    event_types.PLAN_REQUESTED,
    event_types.PLAN_PROPOSED,
}


def history() -> list[dict]:
    with urllib.request.urlopen(DASHBOARD + "/history", timeout=10) as response:
        return json.loads(response.read())


async def published_on_planning_and_booking() -> list[WireEvent]:
    """Every event on the two topics, read from the beginning by a consumer group of its own."""
    reader = f"{READER_CLIENT}{uuid4().hex[:8]}"
    read: list[WireEvent] = []

    async def keep(event: WireEvent) -> None:
        read.append(event)

    async with event_broker(reader, start="beginning") as broker:
        await broker.subscribe("planning.*", keep)
        await broker.subscribe("booking.*", keep)
        listening = asyncio.create_task(broker.run())
        try:
            waited = 0.0
            while not read and waited < PATIENCE:
                await asyncio.sleep(POLL_SECONDS)
                waited += POLL_SECONDS
            seen = -1
            while len(read) != seen:
                seen = len(read)
                await asyncio.sleep(QUIET_SECONDS)
        finally:
            listening.cancel()
            with suppress(asyncio.CancelledError):
                await listening
    return read


def missing_from(entries: list[dict], read: list[WireEvent]) -> list[str]:
    """The entries absent from the history: an event's publication, a component's reception of
    it, and a reception of an event read by a channel of the workflow or wishes phase, never by a reader
    of the dashboard's phases."""
    published = {entry["event"]["id"] for entry in entries if entry["kind"] == "published"}
    receptions = [entry for entry in entries if entry["kind"] == "received"]
    received = {(entry["receiver"], entry["causationid"]) for entry in receptions}
    missing = [f"published {e.type} {e.id}" for e in read if e.id not in published]
    for receiver, types in SUBSCRIBED.items():
        missing += [
            f"{receiver} received {e.type} {e.id}"
            for e in read
            if e.type in types and (receiver, e.id) not in received
        ]
    to_the_channels = {e.id for e in read if e.type in TO_THE_CHANNELS}
    if not any(
        receiver.startswith(TESTS_CLIENT) and causation in to_the_channels
        for receiver, causation in received
    ):
        missing.append(f"a reception by a channel named {TESTS_CLIENT}*")
    return missing


async def every_event_shown() -> list[dict]:
    """Poll the history until every event of the acts is shown, published and received, and
    return the last history read."""
    read = await published_on_planning_and_booking()
    assert read, "nothing was read on planning and booking"
    assert {e.type for e in read} & SUBSCRIBED["PlannerAgent"]
    assert {e.type for e in read} & SUBSCRIBED["BookingAgent"]

    deadline = time.monotonic() + DEADLINE_SECONDS
    while missing := missing_from(entries := history(), read):
        if time.monotonic() > deadline:
            break
        await asyncio.sleep(POLL_SECONDS)
    assert not missing, f"{len(missing)} entries missing from the history, such as {missing[:5]}"
    return entries


@pytest.mark.dashboard
async def test_every_event_of_the_acts_is_shown_published_and_received():
    await every_event_shown()


@pytest.mark.dashboard_replay
async def test_a_dashboard_started_after_the_acts_replays_them_in_time_order():
    entries = await every_event_shown()

    times = [datetime.fromisoformat(entry["at"]) for entry in entries]
    assert times == sorted(times), "the history is not in time order"
    # Every entry kept since the start is numbered once.
    steps = sorted(entry["step"] for entry in entries)
    assert steps == list(range(1, len(steps) + 1))
