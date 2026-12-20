"""The walks' premises resting on a price, read on the trips of 104 weekly days of a run.

The walks' dates are counted from the day of the run, and the simulated prices change with the
dates, so each premise is read here on the trip of each of 104 days, one a week from today: the
trip asked for by a walk run on that day. The prices are read from the simulators' public
answers, asked as the Planner asks them.

- Walk 1: two ways or more to fly the round trip, and two hotels or more with a room left, since
  the first proposal's second option names the second alternative of each item's plan.
- Walk 5: a week is found, within `WEEKS_SEARCHED` from the first day, with the day after the
  day asked for the cheapest of David's three days, by the margin (`walks.week_of_walk_5`); and
  on that week the budget holds the cheapest combination on the dates asked for.
- Walk 6: the firm budget is below every combination of the flights and the stay; the budget
  raised with the day trip holds the cheapest combination of the three items; no hotel is both
  on the beach and in the Gothic Quarter; and some hotel has two rooms left.

Walks 5 and 6 assert their premises again on their own runs: Walk 5 another day cheaper on its
plans, and its option on the dates asked for within the budget; Walk 6 no hotel of its stay's
plan both on the beach and in the Gothic Quarter, the nearest combination above the firm budget,
and the proposal with the day trip within the raised one. Walk 1 does not: where a plan holds one
alternative, its first proposal names a fare not offered, and the walk fails there.
"""

import time
from datetime import UTC, datetime, timedelta

import pytest
from suppliers import Airline, Hotels
from walks import WEEKS_SEARCHED, Walk1, Walk5, Walk6, beach, gothic_quarter, week_of_walk_5

from gate_support import days

pytestmark = pytest.mark.walks

WEEKS = 104  # a simulated day of a run a week, for two years


def test_the_walks_premises_hold_on_the_trips_of_two_years_of_days():
    started = time.monotonic()
    airline, hotels = Airline(), Hotels()
    today = datetime.now(UTC).date()
    missed, weeks_needed, below, above, raised, ways = [], [], [], [], [], []
    for week in range(WEEKS):
        run = today + timedelta(weeks=week)
        first = days.first_day(run)
        # Walk 1: a second alternative of each item.
        walk = Walk1(first)
        flights = airline.ways(walk.flights(), adults=1)
        hotels_left = len(hotels.availability("LIS", walk.check_in, walk.home, rooms=1, adults=1))
        ways.append(min(flights, hotels_left))
        if flights < 2 or hotels_left < 2:
            missed.append(f"{first}: {flights} ways to fly and {hotels_left} hotels for Walk 1")
        # Walk 5: a cheaper day after the day asked for, and the budget holding the dates asked.
        found = week_of_walk_5(run, airline, hotels)
        if found is None:
            missed.append(f"{first}: no cheaper day in {WEEKS_SEARCHED} weeks")
        else:
            weeks_needed.append(found)
            walk = Walk5(first + timedelta(weeks=found))
            total = (
                airline.cheapest([("NYC", "LIS", walk.first), ("LIS", "NYC", walk.home)], 1)
                + airline.cheapest(walk.davids_flights(walk.asked), 1)
                + hotels.cheapest("LIS", walk.asked, walk.home, rooms=2, adults=2)
            )
            below.append(Walk5.BUDGET - total)
            if total > Walk5.BUDGET:
                missed.append(f"{walk.first}: the dates asked for cost {total}")
        # Walk 6: the firm limit below every combination, the raised one above the cheapest.
        walk = Walk6(first)
        least = walk.cheapest(airline, hotels)
        above.append(least - Walk6.FIRM)
        if least <= Walk6.FIRM:
            missed.append(f"{first}: a combination at {least}")
        with_day_trip = walk.cheapest(airline, hotels, with_day_trip=True)
        raised.append(Walk6.RAISED - with_day_trip)
        if with_day_trip > Walk6.RAISED:
            missed.append(f"{first}: the three items cost {with_day_trip}")
        offers = hotels.availability("BCN", walk.check_in, walk.home, rooms=2, adults=2)
        if not offers:
            missed.append(f"{first}: no hotel in Barcelona has two rooms left")
        if any(beach(o["area"]) and gothic_quarter(o["area"]) for o in offers):
            missed.append(f"{first}: a hotel on the beach in the Gothic Quarter")
    assert missed == []
    print(
        f"{WEEKS} days of a run: Walk 1 had {min(ways)} choices an item at the least; "
        f"Walk 5 found its week within {max(weeks_needed)} weeks, the "
        f"budget left {min(below)} at the least; Walk 6's cheapest combination passed the firm "
        f"{Walk6.FIRM} by {min(above)} at the least, and the raised {Walk6.RAISED} left "
        f"{min(raised)} at the least over the three items; {time.monotonic() - started:.1f} s"
    )
