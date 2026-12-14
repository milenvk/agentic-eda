"""The suite's fixtures: the day of the run, the Booking agent's stores, a client of the
running TripsView, and the whole trips of `whole_trips`, one fixture each under the
builder's name.

The suite runs in the Booking agent's image beside a running `trips-view` and the suite's
PostgreSQL, and reaches TripsView by its REST routes and by its MCP tools at `/mcp`. The
fixtures of whole trips are named for the phases after this one: each is described by its
builder's docstring.
"""

import os
from datetime import UTC, datetime

import httpx
import pytest
import whole_trips
from agentic_eda import connect
from booking_agent.prepare import PLANS
from whole_trips import Booking, Built, Days


@pytest.fixture
def days() -> Days:
    """The days of the trips, counted from the day of the run, as the Trip's clock reads it."""
    return Days(datetime.now(UTC).date())


@pytest.fixture
async def booking():
    """The Booking agent's stores, opened as its activator opens them."""
    async with connect.journal(os.environ["COMPONENT_NAME"], created_table=PLANS) as journal:
        yield Booking(journal)


@pytest.fixture
async def trips_view():
    """A client of the running TripsView."""
    async with httpx.AsyncClient(base_url=os.environ["TRIPS_VIEW_URL"], timeout=10) as client:
        yield client


def _whole_trip(name: str):
    builder = getattr(whole_trips, name)

    @pytest.fixture(name=name)
    async def built(booking: Booking, days: Days) -> Built:
        return await builder(booking, days)

    built.__doc__ = builder.__doc__
    return built


planning_trip = _whole_trip("planning_trip")
proposed_trip = _whole_trip("proposed_trip")
clarification_trip = _whole_trip("clarification_trip")
approved_trip = _whole_trip("approved_trip")
reopened_trip = _whole_trip("reopened_trip")
approved_again_trip = _whole_trip("approved_again_trip")
scoped_trip = _whole_trip("scoped_trip")
party_removed_trip = _whole_trip("party_removed_trip")
merged_trip = _whole_trip("merged_trip")
without_wish_trip = _whole_trip("without_wish_trip")
blank_trip = _whole_trip("blank_trip")
