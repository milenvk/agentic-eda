"""Walk 5 of design 07: two parties and flexible dates, from Anna's message to the proposal.

Anna flies from New York and David from London; they share a stay in Lisbon, and David's
journey to Lisbon may move by a day either way. The walk's week is the first one with the day
after the day asked for the cheapest of David's three days (`walks.week_of_walk_5`), and the
walk asserts a cheaper day again on the plans of its own run, and its option on the dates asked
for within the budget. Anna's flights are planned last: their translation is held while the test
reads the plans of David's flights and of the stay, and writes the proposing answer from them
before the proposing turn asks. The answer names the cheapest combination on the dates asked
for and the cheapest on another day of David's window, each with the first fare of Anna's plan.
On a real model, the steps and checks of the scripted answers are passed over (`scripted_only`).
"""

import re
import time
from datetime import date, timedelta
from decimal import Decimal

import pytest
from records import events, exchange, lanes, of_trip, told, waited
from walks import ANNA, DAVID, Walk5, fares, week_of_walk_5

from agentic_eda.contracts import render_key
from gate_support import days
from gate_support.scripted import (
    BOOKING,
    PLANNER,
    PROPOSING,
    TRANSLATE_FLIGHTS,
    also,
    booking_turns,
    flights_later,
    holding,
    on_message,
    option,
    planner,
    presenting,
    replies,
    script,
    scoping,
    scripted_only,
    unanswered,
    wish,
)
from travel_agency import event_types as types

pytestmark = pytest.mark.walks

AISLE = "An aisle seat on Anna's flights"
RIVER = "A hotel with a view of the river"
HELD = 15  # seconds Anna's flights wait for their translation, while the test reads the others


def departs(alternative: dict) -> date:
    """The day of a flights alternative's first journey."""
    return date.fromisoformat(alternative["offered"]["journeys"][0]["segments"][0]["departs"][:10])


def cheapest(found: list[tuple[str, Decimal]]) -> tuple[str, Decimal] | None:
    return min(found, key=lambda fare: fare[1], default=None)


def cheapest_leaving(item: int, plan: dict, on: date) -> tuple[str, Decimal] | None:
    """The cheapest fare of a plan of flights, its first journey departing on the day given."""
    return cheapest([(code, total) for code, total, a in fares(item, plan) if departs(a) == on])


def cheapest_stay(item: int, plan: dict, check_in: date, check_out: date) -> tuple[str, Decimal] | None:  # fmt: skip
    """The cheapest fare of a plan of a stay on the dates given."""
    dated = (check_in.isoformat(), check_out.isoformat())
    return cheapest(
        [
            (code, total)
            for code, total, a in fares(item, plan)
            if (a["offered"]["check_in"], a["offered"]["check_out"]) == dated
        ]
    )


def plan_of(trip_id: int, item: int) -> dict:
    """The plan of an item, waited for: the plan in the lane of the trip and the item, its key
    compared whole with the key rendered for them."""
    lane = render_key((trip_id, item))

    def found():
        each = of_trip(trip_id, types.PLAN_PROPOSED)
        each = [e["data"] for e in each if e["partitionkey"] == lane]
        return each[0] if each else None

    return waited(found, f"the plan of item {item} of trip {trip_id}")


def computed(request: str) -> dict[str, list[str]]:
    """The combinations computed by code in a proposing request: their fares' codes, by the name
    of each measure answered."""
    found = {}
    for names, codes in re.findall(
        r"^  ([a-z ,-]+?): ((?:\d+-\d{2}[a-z] ?)+): total", request, re.M
    ):
        for name in names.split(" and "):
            found[name] = codes.split()
    return found


def test_two_parties_and_flexible_dates_proposed_on_the_dates_asked_for_and_a_cheaper_day(anna):
    week = week_of_walk_5()
    assert week is not None, "no week holds a cheaper day for David"
    walk = Walk5(days.first_day() + timedelta(weeks=week))
    script(
        replies()
        + [on_message(walk.request, "request_trip", **walk.request_trip)]
        + flights_later(HELD, AISLE)
        + planner()
        + [scoping(wish(AISLE, 1, by=[ANNA], items=3), wish(RIVER, 3, by=[ANNA, DAVID], items=3))]
    )

    # Steps 1 to 3: the request, the wishes read, three plan requests with the trip.
    opened = exchange(anna, walk.request, types.TRIP_CREATED)
    created = opened.fact(types.TRIP_CREATED)
    trip_id, ref = created["data"]["trip_id"], created["data"]["trip_reference"]
    (requested,) = events(types.TRIP_REQUESTED, correlationid=opened.posted)

    # Step 4: the items planned, and the proposing answer written from the plans of this run.
    answer_from_the_plans(walk, trip_id)

    # Steps 5 and 6: the proposal, told on chat.
    ready = opened.then(types.PROPOSAL_READY).fact(types.PROPOSAL_READY)

    # What a test checks.
    planned = of_trip(trip_id, types.PLAN_REQUESTED)
    # No second planning round: its requests would be answered before the proposing turn, so
    # none can still be in flight once the proposal is told.
    assert sorted(e["partitionkey"] for e in planned) == lanes(trip_id, 1, 2, 3)
    assert {e["causationid"] for e in planned} == {requested["id"]} == {created["causationid"]}
    # One proposal, every option's dates lining up and each total the sum of its picks.
    assert ready["data"]["proposal_reference"] == f"{ref}-1"
    options = ready["data"]["itineraries"]
    for each in options:
        picks = {p["item"]: p for p in each["picks"]}
        stay_pick = picks[3]["offered"]
        assert stay_pick["check_in"] == min(walk.asked, departs(picks[2])).isoformat()
        assert stay_pick["check_out"] == walk.home.isoformat()
        total = sum(Decimal(p["fare"]["total"]["amount"]) for p in each["picks"])
        assert Decimal(each["total"]["amount"]) == total
    # The proposal told on chat, read through the chat channel.
    stored = {m["seq"]: m for m in anna.messages(last=100)}
    told_seq = told(ready)["data"]["seq"]
    assert stored[told_seq]["kind"] == "record"
    assert f"{ref}-1" in stored[told_seq]["text"]
    check_the_proposal_as_scripted(walk, trip_id, created, planned, options)


@scripted_only
def answer_from_the_plans(walk: Walk5, trip_id: int) -> None:
    """Anna's flights are held; David's flights and the stay are planned, and the proposing
    answer is written from their plans and loaded before the proposing turn asks."""
    waited(lambda: holding(PLANNER, TRANSLATE_FLIGHTS, AISLE) or None, "Anna's flights held")
    seen = time.monotonic()
    davids, stay = plan_of(trip_id, 2), plan_of(trip_id, 3)
    # The cheapest on the dates asked for, and the cheapest on another day of David's window:
    # a day later, the stay is the same; a day earlier, it checks in with him, a night sooner.
    # Each is code's own combination of those items, so the catalogue shows its fares.
    asked = [cheapest_leaving(2, davids, walk.asked), cheapest_stay(3, stay, walk.asked, walk.home)]
    others = [
        [cheapest_leaving(2, davids, walk.later), cheapest_stay(3, stay, walk.asked, walk.home)],
        [
            cheapest_leaving(2, davids, walk.earlier),
            cheapest_stay(3, stay, walk.earlier, walk.home),
        ],
    ]
    assert None not in asked, asked
    other = min(
        [picks for picks in others if None not in picks],
        key=lambda picks: sum(total for _, total in picks),
    )
    # The premise on the plans of this run: another day costs less.
    assert sum(t for _, t in other) < sum(t for _, t in asked), (asked, other)
    assert holding(BOOKING, PROPOSING) == [], "the proposing turn asked before its rule was loaded"
    also(
        [
            presenting(
                option(["1-01a", *(code for code, _ in asked)], "David on the day asked for"),
                option(["1-01a", *(code for code, _ in other)], "David on a cheaper day"),
            )
        ]
    )
    # The hold is a race against the clock: its time used is printed, so a drift shows.
    print(f"the proposing rule loaded {time.monotonic() - seen:.2f} s into the {HELD} s hold")


@scripted_only
def check_the_proposal_as_scripted(
    walk: Walk5, trip_id: int, created: dict, planned: list[dict], options: list[dict]
) -> None:
    """The walk as the scripted answers make it: one scoping request, the wishes read and placed
    on their items, the proposing request on the scripted model's record holding code's two
    combinations, and the options chosen: one on the dates asked for and within the budget, one
    on a cheaper day."""
    assert booking_turns() == ["scope", "propose"]  # one scoping request
    assert [(w["words"], w["asked_by"]) for w in created["data"]["wishes"]] == [
        (AISLE, [ANNA]),
        (RIVER, [ANNA, DAVID]),
    ]
    # The wishes of each request under its key, against those expected under the rendered keys.
    briefs = {e["partitionkey"]: [w["words"] for w in e["data"]["wishes"]] for e in planned}
    assert briefs == {render_key((trip_id, 1)): [AISLE], render_key((trip_id, 2)): [], render_key((trip_id, 3)): [RIVER]}  # fmt: skip
    # The proposing request holds code's two combinations, on the dates asked for and on any.
    (request,) = holding(BOOKING, PROPOSING)
    sent = "\n".join(str(m.get("content")) for m in request["messages"])
    combinations = computed(sent)
    on_dates = combinations["the cheapest on the dates asked for"]
    any_day = combinations["the cheapest"]
    assert on_dates != any_day  # a cheaper day than the one asked for
    for code in [*on_dates, *any_day]:
        assert re.search(rf"^    {code}: ", sent, re.M), code  # every fare of both is shown
    by_code = {code: alternative for code, _, alternative in fares(2, plan_of(trip_id, 2))}
    (davids_on_dates,) = [c for c in on_dates if c.startswith("2-")]
    (davids_any_day,) = [c for c in any_day if c.startswith("2-")]
    assert departs(by_code[davids_on_dates]) == walk.asked
    assert departs(by_code[davids_any_day]) != walk.asked
    # An option on the dates asked for and one on a cheaper day.
    days_of_david = [departs({p["item"]: p for p in each["picks"]}[2]) for each in options]
    assert days_of_david[0] == walk.asked and days_of_david[1] in (walk.earlier, walk.later)
    totals = [Decimal(each["total"]["amount"]) for each in options]
    assert totals[1] < totals[0]  # a cheaper day
    # The premise on the plans of this run: the option on the dates asked for within the budget.
    assert totals[0] <= Walk5.BUDGET, totals
    assert unanswered() == []
