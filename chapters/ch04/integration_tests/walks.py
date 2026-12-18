"""The trips of the three walks, as the customer states them and as the Front Desk passes them on.

Every date is counted from the chapter's first day (`days.first_day`), so a trip keeps its days
of the week on every run, and none is written out. Every amount resting on a price is stated
with a margin, and `test_the_walks_amounts.py` reads its premise on the trips of 104 weekly days
of a run through the simulators' public search routes.

- Walk 1: Anna alone, from New York to Lisbon, a round trip and a stay of one room.
- Walk 5: Anna from New York and David from London, a shared stay in Lisbon with a room each,
  David's journey to Lisbon a day either way. Whether a day of his window is cheaper than the
  day asked for is a price of the day, so the walk's week is the first one, from the first day
  on, with the day after the day asked for the cheapest of the three by a margin
  (`week_of_walk_5`).
- Walk 6: Anna and David from New York to Barcelona, booked apart, a round trip and a stay for
  both with a room each, wishes met by no hotel together, a firm budget below every
  combination, and a day trip to Madrid added after the approval.
"""

import string
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

import days
from suppliers import Airline, Hotels

ANNA, DAVID = 1, 2  # the parties' numbers on a trip of both, Anna first
DAY = timedelta(days=1)


def said(day: date) -> str:
    """A day as a customer writes it: the day of the week, the day, the month and the year."""
    return f"{day:%A} {day.day} {day:%B %Y}"


def journey(origin: str, destination: str, on: date, before: int = 0, after: int = 0) -> dict:
    stated = {"origin": origin, "destination": destination, "departure_date": on.isoformat()}
    if before or after:
        stated |= {"days_before": before, "days_after": after}
    return stated


def budget(amount: int, firm: bool = False) -> dict:
    """A budget for the whole trip, its highest total in US dollars and no lowest: both ends
    stated, as a replacement states a limit whole (`replaced`)."""
    total = {"amount": f"{amount}.00", "firm": firm}
    return {"target": "everything", "currency": "USD", "at_most": total, "at_least": None}


def replaced(stated: dict) -> dict:
    """The `change_trip` operation replacing the budget for the target of `stated` with its
    limit, stated whole."""
    limit = {end: stated[end] for end in ("currency", "at_most", "at_least")}
    return {"replace": {"budget": {"target": stated["target"], "with": limit}}}


def party(name: str) -> dict:
    return {"name": name, "adults": 1, "children": [], "infants_held": 0}


def fares(item: int, plan: dict) -> list[tuple[str, Decimal, dict]]:
    """Every fare of the plan of the item given: its code, as the proposing request names it,
    its total, and its alternative. The item is the caller's, which found the plan by its key."""
    return [
        (f"{item}-{place:02d}{letter}", Decimal(fare["total"]["amount"]), alternative)
        for place, alternative in enumerate(plan["alternatives"], 1)
        for letter, fare in zip(string.ascii_lowercase, alternative["fares"], strict=False)
    ]


# --- Walk 1


@dataclass(frozen=True)
class Walk1:
    first: date  # Anna's day of departure from New York

    @property
    def check_in(self) -> date:
        return self.first + DAY  # the overnight flight lands the next day

    @property
    def home(self) -> date:
        return self.first + 7 * DAY

    BUDGET = 5000

    @property
    def request(self) -> str:
        return (
            f"Hello! I would like a trip from New York to Lisbon for myself, flying out on "
            f"{said(self.first)} and back on {said(self.home)}, with a hotel in Lisbon from "
            f"{said(self.check_in)} to {said(self.home)}. A hotel near the river would be "
            f"lovely. I can spend about {self.BUDGET} USD in all."
        )

    WISHES = "A hotel near the river would be lovely."

    @property
    def request_trip(self) -> dict:
        return {
            "parties": [party("Anna")],
            "flights": [
                {
                    "parties": ["Anna"],
                    "journeys": [
                        journey("NYC", "LIS", self.first),
                        journey("LIS", "NYC", self.home),
                    ],
                }
            ],
            "stays": [
                {
                    "parties": ["Anna"],
                    "city": "LIS",
                    "check_in": self.check_in.isoformat(),
                    "check_out": self.home.isoformat(),
                    "rooms": 1,
                }
            ],
            "budgets": [budget(self.BUDGET)],
            "wishes": self.WISHES,
            "written_by": "Anna",
        }

    def flights(self) -> list[tuple[str, str, date]]:
        return [("NYC", "LIS", self.first), ("LIS", "NYC", self.home)]


# --- Walk 5


@dataclass(frozen=True)
class Walk5:
    first: date  # Anna's day of departure from New York

    @property
    def asked(self) -> date:
        """The day asked for David's journey to Lisbon, and the stay's first night."""
        return self.first + DAY

    @property
    def earlier(self) -> date:
        return self.asked - DAY

    @property
    def later(self) -> date:
        return self.asked + DAY

    @property
    def home(self) -> date:
        return self.first + 8 * DAY

    BUDGET = 8000
    ANNAS_FLIGHTS = "I would like an aisle seat on my flights"
    HOTEL = "we would like a hotel with a view of the river"

    @property
    def request(self) -> str:
        return (
            f"Hello! Please plan a trip to Lisbon for David and me. I fly from New York on "
            f"{said(self.first)}, and David flies from London on {said(self.asked)}; his flight "
            f"may leave a day earlier or later where that day is cheaper. We share a hotel in "
            f"Lisbon from {said(self.asked)} to {said(self.home)}, in separate rooms, and each "
            f"of us flies home on {said(self.home)}. {self.ANNAS_FLIGHTS}, and {self.HOTEL}. We "
            f"can spend about {self.BUDGET} USD in all."
        )

    @property
    def request_trip(self) -> dict:
        return {
            "parties": [party("Anna"), party("David")],
            "flights": [
                {
                    "parties": ["Anna"],
                    "journeys": [
                        journey("NYC", "LIS", self.first),
                        journey("LIS", "NYC", self.home),
                    ],
                },
                {
                    "parties": ["David"],
                    "journeys": [
                        journey("LON", "LIS", self.asked, before=1, after=1),
                        journey("LIS", "LON", self.home),
                    ],
                },
            ],
            "stays": [
                {
                    "parties": ["Anna", "David"],
                    "city": "LIS",
                    "check_in": self.asked.isoformat(),
                    "check_out": self.home.isoformat(),
                    "rooms": 2,
                }
            ],
            "budgets": [budget(self.BUDGET)],
            "wishes": f"{self.ANNAS_FLIGHTS}, and {self.HOTEL}.",
            "written_by": "Anna",
        }

    def davids_flights(self, on: date) -> list[tuple[str, str, date]]:
        return [("LON", "LIS", on), ("LIS", "LON", self.home)]


WEEKS_SEARCHED = 16  # the weeks read for Walk 5's cheaper day, from the first day on
CHEAPER_BY = Decimal("0.98")  # the day after costs at most 98 percent of the day asked for


def week_of_walk_5(
    today: date | None = None, airline: Airline | None = None, hotels: Hotels | None = None
) -> int | None:
    """The first week, counted from the first day, where the day after the day asked for is the
    cheapest of David's three days; None where no week searched holds one.

    On that day his cheapest flights cost at most `CHEAPER_BY` of his cheapest on the day asked
    for, and less than his cheapest on the day before, so the Planner's cut, which keeps the row
    best on price, keeps them. With the shared stay, their combination costs less than the day
    before's, its stay checking in a night sooner at the stay's own price."""
    airline, hotels = airline or Airline(), hotels or Hotels()
    start = days.first_day(today)
    for week in range(WEEKS_SEARCHED):
        walk = Walk5(start + timedelta(weeks=week))
        flights = {
            on: airline.cheapest(walk.davids_flights(on), adults=1)
            for on in (walk.earlier, walk.asked, walk.later)
        }
        stay = hotels.cheapest("LIS", walk.asked, walk.home, rooms=2, adults=2)
        sooner = hotels.cheapest("LIS", walk.earlier, walk.home, rooms=2, adults=2)
        if (
            flights[walk.later] <= flights[walk.asked] * CHEAPER_BY
            and flights[walk.later] < flights[walk.earlier]
            and flights[walk.later] + stay < flights[walk.earlier] + sooner
        ):
            return week
    return None


# --- Walk 6


@dataclass(frozen=True)
class Walk6:
    first: date  # the day of departure from New York

    @property
    def check_in(self) -> date:
        return self.first + DAY

    @property
    def home(self) -> date:
        return self.first + 7 * DAY

    @property
    def day_trip(self) -> date:
        return self.first + 4 * DAY

    LIKING = 6000  # the budget of the request, a liking
    FIRM = 1000  # the lowered budget, firm, below every combination with a margin
    RAISED = 5000  # the budget raised as a liking, with a hedge, when the day trip is added
    BEACH = "I would love a hotel on the beach"
    GOTHIC = "David wants one in the Gothic Quarter"

    @property
    def request(self) -> str:
        return (
            f"Hello! David and I would like a trip to Barcelona, both flying from New York on "
            f"{said(self.first)} and back on {said(self.home)}, with a hotel in Barcelona from "
            f"{said(self.check_in)} to {said(self.home)}. Please keep our bookings separate, "
            f"with a room for each of us. {self.BEACH}, and {self.GOTHIC}. We would like to "
            f"spend no more than about {self.LIKING} USD in all."
        )

    @property
    def request_trip(self) -> dict:
        return {
            "parties": [party("Anna"), party("David")],
            "flights": [
                {
                    "parties": ["Anna", "David"],
                    "journeys": [
                        journey("NYC", "BCN", self.first),
                        journey("BCN", "NYC", self.home),
                    ],
                }
            ],
            "stays": [
                {
                    "parties": ["Anna", "David"],
                    "city": "BCN",
                    "check_in": self.check_in.isoformat(),
                    "check_out": self.home.isoformat(),
                    "rooms": 2,
                }
            ],
            "budgets": [budget(self.LIKING)],
            "wishes": f"{self.BEACH}, and {self.GOTHIC}.",
            "written_by": "Anna",
        }

    LOWERED = f"We cannot spend more than {FIRM} USD in all, not a dollar more."

    @property
    def added(self) -> str:
        return (
            f"Please add a day trip to Madrid for both of us on {said(self.day_trip)}, there "
            f"and back the same day. The budget can rise to roughly {self.RAISED} USD for it."
        )

    @property
    def day_trip_flights(self) -> dict:
        """The day trip's flights as a change adds them, naming the parties in force by their
        numbers."""
        return {
            "parties": [ANNA, DAVID],
            "journeys": [
                journey("BCN", "MAD", self.day_trip),
                journey("MAD", "BCN", self.day_trip),
            ],
        }

    def flights(self) -> list[tuple[str, str, date]]:
        return [("NYC", "BCN", self.first), ("BCN", "NYC", self.home)]

    def cheapest(self, airline: Airline, hotels: Hotels, with_day_trip: bool = False) -> Decimal:
        """The cheapest combination of the trip, for both parties, a room each."""
        found = airline.cheapest(self.flights(), adults=2)
        found += hotels.cheapest("BCN", self.check_in, self.home, rooms=2, adults=2)
        if with_day_trip:
            trip = [("BCN", "MAD", self.day_trip), ("MAD", "BCN", self.day_trip)]
            found += airline.cheapest(trip, adults=2)
        return found


def beach(area: str) -> bool:
    return "beach" in area


def gothic_quarter(area: str) -> bool:
    return "Gothic Quarter" in area
