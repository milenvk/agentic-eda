"""The fixtures of whole trips, committed as the Booking agent commits them: one commit for each
activation, and the offers quoted by the Trip's clock."""

from datetime import UTC, datetime, timedelta

import booking_agent.trip
import pytest
import whole_trips

BUILDERS = [
    "planning_trip",
    "proposed_trip",
    "clarification_trip",
    "approved_trip",
    "reopened_trip",
    "approved_again_trip",
    "scoped_trip",
    "party_removed_trip",
    "merged_trip",
    "without_wish_trip",
    "blank_trip",
]


@pytest.mark.parametrize("name", BUILDERS)
async def test_no_fixture_commits_a_trip_of_a_customer_at_status_new(name, booking, days):
    # The Booking agent commits an activation ending in a turn once, with the turn's question
    # or proposal: never the Trip between the last answer and the turn.
    await getattr(whole_trips, name)(booking, days)
    assert booking.committed
    assert [
        (state["status"], state["customer_id"])
        for state in booking.committed
        if state["status"] == "new" and state["customer_id"] is not None
    ] == []


def test_an_offer_is_valid_for_two_days_by_the_trips_clock(days, monkeypatch):
    at = datetime.now(UTC).replace(microsecond=0) - timedelta(days=3)
    monkeypatch.setattr(booking_agent.trip, "now", lambda: at)
    offers = [
        *(ticket.offer for fare in whole_trips.flown(days, [900]).fares for ticket in fare.tickets),
        *(fare.offer for fare in whole_trips.stayed(days, [600]).fares),
    ]
    assert [offer.valid_until for offer in offers] == [at + timedelta(days=2)] * 2
