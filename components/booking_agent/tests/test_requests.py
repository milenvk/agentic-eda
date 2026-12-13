"""The two requests of the Booking agent's model, rendered from the prompt files of the
installed package with values formatted by code. Today is 1 February 2027 on the Trip's clock;
the trips travel in March 2027."""

import logging
import re
from datetime import timedelta

import pytest
from booking_agent import trip as trip_module
from booking_agent.prompts import render, text
from booking_agent.requests import propose_request, scope_request
from booking_agent.trip import ItemAnswer, ScopedWish
from conftest import ANNA, BEA, CARL, DAVID, J, P, budget, d, flights, flown, limit, stay, stayed
from conftest import trip as trip_of
from trips import NOW, answered, change_requested, option, planned, quoted, rejected, selected

# The first measurements ran on one trip of five items and one budget, and their texts said so;
# a request for any other trip says nothing of it.
FIRST_MEASURED = ("five", "the trip's budget", "every such choice")


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(trip_module, "now", lambda: NOW)


TWO = trip_of(
    flights(1, [P(ANNA)], J(10), J(14)),
    stay(2, [P(ANNA)], 10, 14),
    budgets=[budget(at_most=limit(900, firm=False))],
    preferences="an early flight out",
)
SIX = trip_of(
    flights(1, [P(ANNA)], J(10, 1, 1), J(20)),
    flights(2, [P(DAVID)], J(11, 0, 2), J(20)),
    flights(3, [P(BEA), P(CARL)], J(12), J(18)),
    stay(4, [P(ANNA), P(DAVID)], 10, 15),
    stay(5, [P(BEA), P(CARL)], 12, 18, rooms=2),
    stay(6, [P(ANNA), P(DAVID)], 15, 20),
    budgets=[
        budget(at_most=limit(9000), at_least=limit(2000, firm=False)),
        budget("stay", at_most=limit(4000, firm=False)),
        budget([3], at_most=limit(1500)),
    ],
    preferences="a hotel near the river; a direct flight for Bea",
)


def proposing_turn(requirements, found):
    trip, plans = planned(requirements, found, wishes=_wishes(requirements))
    assert trip.combine(plans) == []
    return trip


def _wishes(requirements) -> list[ScopedWish]:
    items = [item.item for item in requirements.items]
    return [
        ScopedWish(
            wish=wish.strip(),
            scope="items",
            items=[ItemAnswer(item=n, applies=n == items[-1], reason="read") for n in items],
        )
        for wish in requirements.preferences.split(";")
    ]


def found_for(requirements) -> dict:
    """Two alternatives of two fares for every item, on the days asked for."""
    found = {}
    for item in requirements.items:
        wanted = item.wanted
        if wanted.kind == "flights":
            days = [j.departure_date for j in wanted.journeys]
            found[item.item] = [flown(days, [300, 340], best=0), flown(days, [280, 320])]
        else:
            found[item.item] = [
                stayed(wanted.check_in, wanted.check_out, [400, 380], best=0),
                stayed(wanted.check_in, wanted.check_out, [420, 390]),
            ]
    return found


@pytest.mark.parametrize("requirements", [TWO, SIX], ids=["two items", "six items"])
def test_no_request_holds_a_constant_of_the_one_trip_measured_first(requirements):
    trip = proposing_turn(requirements, found_for(requirements))
    for request in (scope_request(requirements), propose_request(trip)):
        for constant in FIRST_MEASURED:
            assert constant not in request.lower()
    assert "{" not in propose_request(trip) and "}" not in propose_request(trip)


def test_every_prompt_renders_from_the_installed_package_with_the_agents_variables():
    trip = proposing_turn(SIX, found_for(SIX))
    assert scope_request(SIX).startswith(text("scope").splitlines()[0])
    assert propose_request(trip).startswith(text("propose").splitlines()[0])
    with pytest.raises(KeyError):
        render("propose")  # a variable missing from the caller fails, never renders empty
    with pytest.raises(ValueError, match="written nowhere in scope: rooms"):
        render("scope", parties="", items="", text="", rooms="")  # nor one the file lacks


def test_a_scoping_request_holds_no_budget():
    said = scope_request(SIX)
    assert "a hotel near the river; a direct flight for Bea" in said
    assert "9,000" not in said and "1,500" not in said and "budget" not in said.lower()
    assert "4. a stay in LIS for Party 1 and Party 2" in said


def test_the_proposing_request_says_code_prices_every_option_and_names_no_other_tool():
    trip = proposing_turn(TWO, found_for(TWO))
    said = " ".join(propose_request(trip).split())
    assert "Code prices every option you present" in said
    assert "`price`" not in said and "two passes" not in said


def test_a_sentence_about_something_absent_is_left_out():
    trip = proposing_turn(TWO, found_for(TWO))
    said = propose_request(trip)
    assert "Planning found more alternatives than are shown" not in said  # nothing was cut
    assert "rejected by the parties" not in said
    assert "approved earlier" not in said.split("The parties:")[1]
    assert "Why no combination can be shown" not in said


def test_the_request_shows_every_budget_with_its_firmness_and_codes_combinations_priced():
    trip = proposing_turn(SIX, found_for(SIX))
    said = propose_request(trip)
    budgets = said.split("The budgets:")[1].split("The items:")[0]
    assert budgets.splitlines()[1:4] == [
        (
            "  the budget on the whole trip: a firm highest total of 9,000.00 USD and a soft "
            "lowest total of 2,000.00 USD"
        ),
        "  the budget on the stays: a soft highest total of 4,000.00 USD",
        "  the budget on item 3: a firm highest total of 1,500.00 USD",
    ]
    assert not re.search(r"budget \d", said)  # a budget is named by what it covers
    computed = said.split("The combinations computed by code, already priced:")[1]
    assert re.search(r"  the cheapest[^:\n]*: (\d-\d\d[a-d] ){5}\d-\d\d[a-d]: total ", computed)
    assert said.rstrip().splitlines()[-1].startswith("    6-02")  # the catalogue last


CUT = (
    "Planning found more alternatives than are shown; for each item cut, the first in "
    "planning's order are shown, with those of the combinations computed by code: "
)


def test_plans_of_more_alternatives_than_the_cap_show_each_items_first_with_codes_four_kept(
    caplog,
):
    """At a cap of 80, two items of 64 alternatives each show 40 each: the first ones in
    planning's order, and the alternatives of code's four combinations, placed last here."""
    requirements = trip_of(flights(1, [P(ANNA)], J(10, 0, 1), J(14)), stay(2, [P(ANNA)], 10, 14))
    out = [flown([d(10), d(14)], [500 - n], [60 + n, 60]) for n in range(60)] + [
        flown([d(11), d(14)], [100], [200, 200]),  # 1-61: the cheapest, a day late
        flown([d(10), d(14)], [150], [200, 200]),  # 1-62: the cheapest on the days asked for
        flown([d(10), d(14)], [460], [20, 20]),  # 1-63: the fastest
        flown([d(10), d(14)], [470], [300, 300], best=0),  # 1-64: of best value
    ]
    stays = [stayed(d(10), d(14), [900 - n]) for n in range(61)] + [
        stayed(d(11), d(14), [150]),  # 2-62: the cheapest, a day late
        stayed(d(10), d(14), [200]),  # 2-63: the cheapest on the days asked for
        stayed(d(10), d(14), [800], best=0),  # 2-64: of best value
    ]
    trip, plans = planned(requirements, {1: out, 2: stays})
    with caplog.at_level(logging.INFO):
        assert trip.combine(plans, cap=80) == []

    said = propose_request(trip)
    counts = "item 1, 40 of 64 shown; item 2, 40 of 64 shown"
    assert f"{CUT}{counts}\n\nThe alternatives, item by item:" in said  # the cut, recorded
    assert counts in caplog.text
    catalogue = said.split("The alternatives, item by item:")[1]
    shown = re.findall(r"^  (\d-\d\d): ", catalogue, flags=re.MULTILINE)
    assert len(shown) == 80
    assert [code for code in shown if code.startswith("1-")] == [
        *(f"1-{n:02d}" for n in range(1, 37)),
        "1-61",
        "1-62",
        "1-63",
        "1-64",
    ]
    assert [code for code in shown if code.startswith("2-")] == [
        *(f"2-{n:02d}" for n in range(1, 38)),
        "2-62",
        "2-63",
        "2-64",
    ]
    computed = said.split("The combinations computed by code, already priced:")[1]
    assert "  the cheapest: 1-61a 2-62a: total 250.00 USD" in computed
    assert "  the cheapest on the dates asked for: 1-62a 2-63a: total 350.00 USD" in computed
    assert "  the fastest: 1-63a 2-63a: total 660.00 USD" in computed
    assert "  the one of best-value fares: 1-64a 2-64a: total 1,270.00 USD" in computed


def test_the_request_of_a_reopened_trip_names_each_earlier_pick_with_its_facts():
    """A pick no longer offered is shown with what it was; the reason of the change in force
    and every rejection's reason are shown too."""
    requirements = trip_of(flights(1, [P(ANNA)], J(10), J(14)), stay(2, [P(ANNA)], 10, 14))
    found = {
        1: [
            quoted(flown([d(10), d(14)], [300, 340], best=0), "f-1", "f-2"),
            quoted(flown([d(10), d(14)], [280]), "f-3"),
        ],
        2: [
            quoted(stayed(d(10), d(14), [400, 380], best=0), "h-1", "h-2"),
            quoted(stayed(d(10), d(14), [420]), "h-3"),
        ],
    }
    trip, plans = planned(requirements, found)
    trip.combine(plans)
    trip.present([option("1-01a", "2-01a"), option("1-02a", "2-02a")])
    trip.reject(rejected(trip, 1, "the hotel is too far out"))
    trip.combine(plans)
    trip.present([option("1-01b", "2-01b")])
    trip.approve(selected(trip, 2))
    later = requirements.model_copy(update={"budgets": [budget([2], at_most=limit(395))]})
    trip.change(change_requested(trip, later, reason="the hotel must cost less"))
    (again,) = trip.request_planning(plans, reason="the hotel must cost less")
    gone = quoted(stayed(d(10), d(14), [390]), "h-9")  # the earlier hotel's rate is gone
    plans.append(trip.record_answer(answered(again, gone)))
    assert trip.combine(plans) == []

    said = propose_request(trip)
    earlier = said.split("The option the parties approved earlier, item by item:")[1]
    earlier = earlier.split("\n\n")[0]
    assert (
        "  item 1: 1-01b, journey 1 on 2027-03-10: WW401 JFK 08:00 to LIS 09:00, nonstop" in earlier
    )
    assert (
        "  item 2: no longer offered; it was Hotel Alfama, 4 stars, Alfama, amenities: none "
        "stated; check-in 2027-03-10, check-out 2027-03-14, 1 room; double room, rate FLEXIBLE, "
        "free until the day before"
    ) in earlier
    assert (
        "What the parties said with the change now in force, in their words: the hotel must "
        "cost less"
    ) in said
    reasons = said.split("with its time:")[1].split("\nThe option the parties")[0]
    assert reasons == "\n  2027-02-01 09:30 UTC: the hotel is too far out"


def test_the_codes_of_the_request_name_the_fare_by_its_place():
    trip = proposing_turn(TWO, found_for(TWO))
    catalogue = propose_request(trip).split("The alternatives, item by item:")[1]
    assert "  1-01: journey 1 on 2027-03-10" in catalogue
    assert (
        "    1-01a: journeys 1, 2 on one ticket, no refund. Total 300.00 USD. Bases: best value."
    ) in catalogue
    assert (
        "    2-02b: double room, rate FLEXIBLE, free until the day before. Total 390.00 USD."
    ) in catalogue


def rejected_then_planned_again(monkeypatch, found_again):
    """A trip of a flight and a stay whose option was rejected; the stay's offers lapse, and it
    is planned again with the alternatives given before the next turn opens."""
    requirements = trip_of(flights(1, [P(ANNA)], J(10), J(14)), stay(2, [P(ANNA)], 10, 14))
    soon = NOW + timedelta(hours=1)
    found = {
        1: [quoted(flown([d(10), d(14)], [300, 340], best=0), "f-1", "f-2")],
        2: [quoted(stayed(d(10), d(14), [400, 380], best=0), "h-1", "h-2", valid_until=soon)],
    }
    trip, plans = planned(requirements, found)
    trip.combine(plans)
    trip.present([option("1-01a", "2-01a")])
    trip.reject(rejected(trip, 1, "the hotel is too far out"))
    monkeypatch.setattr(trip_module, "now", lambda: NOW + timedelta(hours=2))
    (again,) = trip.combine(plans)
    plans.append(trip.record_answer(answered(again, *found_again)))
    assert trip.combine(plans) == []
    return propose_request(trip)


REJECTED = "The options rejected by the parties on these requirements"


def test_a_rejected_option_is_shown_by_its_fares_codes_in_the_plans_in_force(monkeypatch):
    later = NOW + timedelta(days=1)
    moved = [
        quoted(stayed(d(10), d(14), [420]), "h-7", valid_until=later),
        quoted(stayed(d(10), d(14), [400]), "h-1", valid_until=later),  # the hotel rejected
    ]
    said = rejected_then_planned_again(monkeypatch, moved)
    shown = said.split(REJECTED)[1].splitlines()[1]
    assert shown == "  1-01a 2-02a: the hotel is too far out"  # its code now, never 2-01a


def test_a_rejected_fare_gone_from_the_plans_is_shown_by_what_it_was(monkeypatch):
    later = NOW + timedelta(days=1)
    gone = [quoted(stayed(d(10), d(14), [420]), "h-7", valid_until=later)]
    said = rejected_then_planned_again(monkeypatch, gone)
    shown = said.split(REJECTED)[1].splitlines()[1]
    assert shown == (
        "  1-01a; item 2, no longer in the plans: Hotel Alfama, 4 stars, Alfama, amenities: none "
        "stated; check-in 2027-03-10, check-out 2027-03-14, 1 room; double room, rate FLEXIBLE, "
        "free until the day before: the hotel is too far out"
    )
