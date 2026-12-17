"""The trips of the gate's phases after the walks, as the customer states them and as the Front Desk
passes them on, and the opening of one up to its first proposal.

Each trip is a flight from New York to Lisbon and back with a hotel in Lisbon between, as Walk
1's is, a whole number of weeks after the chapter's first day: Walk 1's premise of two ways or
more to fly and two hotels or more is read on the trips of 104 weekly days by
`test_the_walks_amounts.py`, so a proposal naming the second alternative of each item's plan
names a fare offered. Each test takes a week of its own, so no two trips of a run share their
words.
"""

from dataclasses import dataclass
from datetime import date, timedelta

import days
from records import Exchange, exchange
from scripted import BOOKING, PROPOSING, also, calls, on_message, option, presenting
from walks import DAY, budget, journey, party, said

from chat import Chat
from travel_agency import event_types as types
from travel_agency.events.booking import TripRequested


@dataclass(frozen=True)
class Lisbon:
    """One party's trip from New York to Lisbon: the flights are item 1 and the stay item 2."""

    name: str  # the party's name
    week: int  # the weeks after the chapter's first day
    wishes: str = ""  # the customer's words about wishes, as said
    budgets: tuple[dict, ...] = ()  # each as the Front Desk's tool states it

    @property
    def first(self) -> date:
        return days.first_day() + timedelta(weeks=self.week)

    @property
    def check_in(self) -> date:
        return self.first + DAY  # the overnight flight lands the next day

    @property
    def home(self) -> date:
        return self.first + 7 * DAY

    @property
    def request(self) -> str:
        return " ".join(
            [
                f"Hello, this is {self.name}. I would like a trip from New York to Lisbon for "
                f"myself, flying out on {said(self.first)} and back on {said(self.home)}, with a "
                f"hotel in Lisbon from {said(self.check_in)} to {said(self.home)}.",
                *([self.wishes] if self.wishes else []),
                *(budget_said(b) for b in self.budgets),
                *([] if self.budgets else [NO_BUDGET]),
            ]
        )

    @property
    def request_trip(self) -> dict:
        stated = {
            "parties": [party(self.name)],
            "flights": [{"parties": [self.name], "journeys": self.journeys()}],
            "stays": [
                {
                    "parties": [self.name],
                    "city": "LIS",
                    "check_in": self.check_in.isoformat(),
                    "check_out": self.home.isoformat(),
                    "rooms": 1,
                }
            ],
            "budgets": list(self.budgets),
            "written_by": self.name,
        }
        return stated | ({"wishes": self.wishes} if self.wishes else {})

    def journeys(self) -> list[dict]:
        return [journey("NYC", "LIS", self.first), journey("LIS", "NYC", self.home)]

    def requested(self, customer_id: int, conversation_id: str) -> TripRequested:
        """The trip as a script requests it through the port, with no words about wishes."""
        wanted = [
            {"kind": "flights", "journeys": self.journeys()},
            {
                "kind": "stay",
                "city": "LIS",
                "check_in": self.check_in.isoformat(),
                "check_out": self.home.isoformat(),
            },
        ]
        return TripRequested(
            parties=[{"party": 1, "name": self.name, "adults": 1, "children": []}],
            items=[
                {"item": n, "wanted": each, "parties": [{"party": 1}]}
                for n, each in enumerate(wanted, 1)
            ],
            budgets=[],
            conversation_id=conversation_id,
            customer_id=customer_id,
            preferences="",
        )


NO_BUDGET = "I have no spending limit in mind."


def budget_said(stated: dict) -> str:
    """A budget as the customer says it."""
    target = {"everything": "in all", "flights": "for the flights", "stays": "for the hotel"}
    amount = stated["at_most"]["amount"].removesuffix(".00")
    return f"I can spend about {amount} USD {target[stated['target']]}."


def stays_budget(amount: int) -> dict:
    """A budget for the stays, its highest total in US dollars, a liking."""
    return {**budget(amount), "target": "stays"}


@dataclass(frozen=True)
class TwoToLisbon:
    """Anna from New York and David from London, sharing a hotel in Lisbon with a room apiece and
    no budget: Anna's flights are item 1, David's item 2, and the stay item 3."""

    week: int
    wishes: str

    @property
    def first(self) -> date:
        return days.first_day() + timedelta(weeks=self.week)

    @property
    def check_in(self) -> date:
        return self.first + DAY

    @property
    def home(self) -> date:
        return self.first + 8 * DAY

    @property
    def request(self) -> str:
        return (
            f"Hello! Please plan a trip to Lisbon for David and me. I fly from New York on "
            f"{said(self.first)}, and David flies from London on {said(self.check_in)}. We "
            f"share a hotel in Lisbon from {said(self.check_in)} to {said(self.home)}, a room "
            f"apiece, and each of us flies home on {said(self.home)}. We have not set a budget. "
            f"{self.wishes}"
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
                        journey("LON", "LIS", self.check_in),
                        journey("LIS", "LON", self.home),
                    ],
                },
            ],
            "stays": [
                {
                    "parties": ["Anna", "David"],
                    "city": "LIS",
                    "check_in": self.check_in.isoformat(),
                    "check_out": self.home.isoformat(),
                    "rooms": 2,
                }
            ],
            "budgets": [],
            "wishes": self.wishes,
            "written_by": "Anna",
        }

    def stay(self, parties: list[int], rooms: int) -> dict:
        """The stay, item 3, as a replacement states it whole: its parties by their numbers and
        its rooms as given, every other field as `request_trip` stated it."""
        return {
            "parties": parties,
            "own_dates": [],
            "city": "LIS",
            "check_in": self.check_in.isoformat(),
            "check_out": self.home.isoformat(),
            "check_in_days_before": 0,
            "check_in_days_after": 0,
            "check_out_days_before": 0,
            "check_out_days_after": 0,
            "rooms": rooms,
        }


# The two options of a first proposal: the first fare of each item's first alternative, then of
# its second.
FIRST, SECOND = ["1-01a", "2-01a"], ["1-02a", "2-02a"]


def two_options() -> dict:
    """The proposing rule presenting the two options, once."""
    return presenting(option(FIRST, "first"), option(SECOND, "second"))


def naming(*options: dict, suggestion: str) -> list[dict]:
    """The proposing rules presenting the options and naming the suggestion of the label given,
    one rule for each possible code (S1 to S12, the most listed): each fits only the request
    listing that suggestion under its code, so the answer names the code listed."""
    return [
        calls(
            BOOKING,
            "present",
            {"options": list(options), "suggestions": [f"S{n}"]},
            contains=[PROPOSING, f"S{n}: {suggestion}."],
        )
        for n in range(1, 13)
    ]


def opened(chat: Chat, trip: Lisbon | TwoToLisbon, *rules: dict) -> Exchange:
    """The trip asked for in the chat, opened, and its first proposal told; `rules` are Booking's
    rules for its turns, loaded with the Front Desk's rule for the request."""
    also([on_message(trip.request, "request_trip", **trip.request_trip), *rules])
    return exchange(chat, trip.request, types.TRIP_CREATED, types.PROPOSAL_READY)
