"""A long trip on the latest chapter's stack: nine flights, past the limit of one flights item.

Anna asks for a tour of nine flights, from New York through Reykjavik and Europe to Istanbul,
with a week in Barcelona between the fifth flight and the sixth. The Front Desk's one call of
`request_trip` states the nine journeys, each made by Anna, and asks for no group. The tool
computes the flights items: the nine journeys of one party are one group, and the booking
contract refuses a flights item of more than five journeys (`MOST_JOURNEYS`, the planning
contract's), so the tool splits the group into the fewest items, two, at its natural break. The
tour ends far from where it starts, so the break falls at the longest stop, Barcelona. The
answer tells the split (`split_at_limit`), the trip is opened with both items, each is planned,
and the Booking agent proposes, with no rejection and no question.

The tour stays within one continent after its first flight, and every route of it is flown on
every day by the airline simulator, so each item's plan holds an alternative, and the proposal
names the first fare of each. On a real model, the checks of the scripted model's record are
passed over (`scripted_only`).
"""

import json
from dataclasses import dataclass
from datetime import date, timedelta
from math import ceil

import pytest
from records import events, exchange, lanes, of_trip
from walks import DAY, journey, party, said

from gate_support import days
from gate_support.scripted import (
    FRONT_DESK,
    LOG_CALLS,
    answered,
    booking_turns,
    on_message,
    option,
    planner,
    presenting,
    replies,
    script,
    scripted_only,
    unanswered,
)
from travel_agency import event_types as types
from travel_agency.events.planning import MOST_JOURNEYS

pytestmark = pytest.mark.long_trip

WEEK = 10  # the weeks after the first day of a run's trips, a week of no other test's trip

# The cities of the tour, by their codes, as the customer names them.
CITIES = {
    "NYC": "New York",
    "REK": "Reykjavik",
    "LON": "London",
    "PAR": "Paris",
    "ROM": "Rome",
    "BCN": "Barcelona",
    "MAD": "Madrid",
    "LIS": "Lisbon",
    "OPO": "Porto",
    "IST": "Istanbul",
}


@dataclass(frozen=True)
class Tour:
    """Anna's tour: nine flights on single days, a week in Barcelona after the fifth."""

    first: date

    # Each flight: its origin, its destination, and its day, counted from the first.
    FLIGHTS = (
        ("NYC", "REK", 0),
        ("REK", "LON", 3),
        ("LON", "PAR", 6),
        ("PAR", "ROM", 9),
        ("ROM", "BCN", 12),
        ("BCN", "MAD", 19),
        ("MAD", "LIS", 22),
        ("LIS", "OPO", 25),
        ("OPO", "IST", 28),
    )
    BREAK = 5  # the flights before the longest stop, Barcelona

    def journeys(self) -> list[dict]:
        return [journey(a, b, self.first + n * DAY) for a, b, n in self.FLIGHTS]

    @property
    def request(self) -> str:
        legs = [
            f"from {CITIES[a]} to {CITIES[b]} on {said(self.first + n * DAY)}"
            for a, b, n in self.FLIGHTS
        ]
        return (
            f"Hello, this is Anna. I would like flights for a tour, for myself alone: "
            f"{'; '.join(legs)}. I need no hotel, and I have no spending limit in mind."
        )

    @property
    def request_trip(self) -> dict:
        """The `request_trip` call stating the tour's journeys, each made by Anna, no group,
        and no budget, as Anna says: the tool computes the items."""
        flown = [{**each, "parties": ["Anna"]} for each in self.journeys()]
        return {"parties": [party("Anna")], "journeys": flown, "budgets": [], "written_by": "Anna"}


def turn_of(text: str) -> dict:
    """The last request of the Front Desk's turn answering the customer's message `text`: the
    turn's every call and every answer stand after the message in it."""
    turn = [
        r
        for r in answered(FRONT_DESK)
        if [m for m in r["messages"] if m.get("role") == "user"][-1].get("content") == text
    ]
    return max(turn, key=lambda r: len(r["messages"]))


def calls_of_the_turn(request: dict) -> list[tuple[dict, dict]]:
    """The turn's calls after the customer's last message, the log's own calls left out: each
    call's arguments and its tool's answer, paired by the call's id and read as the fields of
    their JSON."""
    messages = request["messages"]
    users = [n for n, m in enumerate(messages) if m.get("role") == "user"]
    later = messages[users[-1] + 1 :]
    answers = {m["tool_call_id"]: m["content"] for m in later if m.get("role") == "tool"}
    return [
        (json.loads(c["function"]["arguments"]), json.loads(answers[c["id"]]))
        for m in later
        if m.get("role") == "assistant"
        for c in m.get("tool_calls") or []
        if c["function"]["name"] not in LOG_CALLS
    ]


def test_nine_flights_in_one_call_are_split_by_the_tool_into_two_planned_items(anna):
    tour = Tour(days.first_day() + timedelta(weeks=WEEK))
    every = tour.journeys()
    # The premise: the nine journeys are past the contract's limit, and fit in two items.
    assert len(every) > MOST_JOURNEYS and ceil(len(every) / MOST_JOURNEYS) == 2
    # The turn's first request calls `request_trip` once, with the nine journeys; the request
    # holding its answer gets the reply of `replies()`.
    script(
        replies()
        + [on_message(tour.request, "request_trip", **tour.request_trip)]
        + planner()
        + [presenting(option(["1-01a", "2-01a"], "the tour"))]
    )

    opened = exchange(anna, tour.request, types.TRIP_CREATED)
    check_the_call_as_scripted(tour)

    # One request passed on, holding the two items.
    (requested,) = events(types.TRIP_REQUESTED, correlationid=opened.posted)
    counted = [len(i["wanted"]["journeys"]) for i in requested["data"]["items"]]
    assert counted == [Tour.BREAK, len(every) - Tour.BREAK]
    reply = {m["seq"]: m for m in anna.messages(last=200)}[opened.reply["data"]["seq"]]
    assert reply["sent"] == [{"desk": "booking_desk", "request": "new_trip"}]

    # The trip holds both items, each journey as stated, cut at the longest stop, and each item
    # is planned.
    created = opened.fact(types.TRIP_CREATED)
    trip_id = created["data"]["trip_id"]
    items = created["data"]["requirements"]["items"]
    held = [
        [(j["origin"], j["destination"], j["departure_date"]) for j in i["wanted"]["journeys"]]
        for i in items
    ]
    stated = [(j["origin"], j["destination"], j["departure_date"]) for j in every]
    assert held == [stated[: Tour.BREAK], stated[Tour.BREAK :]]
    planned = of_trip(trip_id, types.PLAN_REQUESTED)
    assert sorted(e["partitionkey"] for e in planned) == lanes(trip_id, 1, 2)

    # The Booking agent proposes: nothing refuses the request, and no question is asked.
    proposed = opened.then(types.PROPOSAL_READY).fact(types.PROPOSAL_READY)
    assert proposed["data"]["trip_id"] == trip_id
    plans = of_trip(trip_id, types.PLAN_PROPOSED)
    assert len(plans) == 2 and all(plan["data"]["alternatives"] for plan in plans)
    assert events(types.TRIP_REQUEST_REJECTED, correlationid=opened.posted) == []
    assert of_trip(trip_id, types.CLARIFICATION_REQUESTED) == []
    check_the_turns_as_scripted()


@scripted_only
def check_the_call_as_scripted(tour: Tour) -> None:
    """The turn's one call on the scripted model's record, staged as a new trip, its answer
    telling the split: items 1 and 2, written from one group past the limit."""
    ((arguments, answer),) = calls_of_the_turn(turn_of(tour.request))
    assert len(arguments["journeys"]) == len(tour.journeys())
    assert "bought_together" not in arguments
    assert (answer.get("cause"), answer.get("staged")) == (None, "new")
    split = [{"items": [1, 2], "most_journeys": MOST_JOURNEYS}]
    assert answer["content"]["split_at_limit"] == split


@scripted_only
def check_the_turns_as_scripted() -> None:
    """Booking's one model turn, the proposing one: no words, so no scoping turn."""
    assert booking_turns() == ["propose"]
    assert unanswered() == []
