"""The three requests of the Booking agent's model, rendered from the prompt files of the
installed package with values formatted by code. Today is 1 February 2027 on the Trip's clock;
the trips travel in March 2027."""

import dataclasses
import logging
import re
from datetime import timedelta

import pytest
from booking_agent import trip as trip_module
from booking_agent.prompts import render, text
from booking_agent.requests import (
    item_preferences,
    merge_request,
    propose_request,
    scope_request,
)
from booking_agent.trip import ItemAnswer, ReadWish, Trip
from conftest import ANNA, BEA, CARL, DAVID, J, P, budget, d, flights, flown, limit, stay, stayed
from conftest import trip as trip_of
from travel_agency.events.booking import Items, Party, WholeTrip, Wish
from trips import (
    NOW,
    answer_with,
    answered,
    change_requested,
    ids,
    option,
    planned,
    quoted,
    rejected,
    requested,
    selected,
)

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
)
# The parties' words of each trip, by its count of items.
WORDS = {2: "an early flight out", 6: "a hotel near the river; a direct flight for Bea"}


def proposing_turn(requirements, found):
    trip, plans = planned(requirements, found, wishes=_wishes(requirements))
    assert trip.combine(plans, ids=ids) == []
    return trip


def scoping(requirements) -> Trip:
    """A trip opened on a request stating its words, waiting for the scoping turn."""
    trip = Trip(trip_id=1)
    trip.open(requested(requirements, preferences=WORDS[len(requirements.items)]))
    return trip


def _wishes(requirements) -> list[ReadWish]:
    items = [item.item for item in requirements.items]
    return [
        ReadWish(
            wish=wish.strip(),
            asked_by=[ANNA],
            strength="important",
            scope="items",
            items=[ItemAnswer(item=n, applies=n == items[-1], reason="read") for n in items],
        )
        for wish in WORDS[len(requirements.items)].split(";")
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
    for request in (scope_request(scoping(requirements)), propose_request(trip)):
        for constant in FIRST_MEASURED:
            assert constant not in request.lower()
    assert "{" not in propose_request(trip) and "}" not in propose_request(trip)


def test_every_prompt_renders_from_the_installed_package_with_the_agents_variables():
    trip = proposing_turn(SIX, found_for(SIX))
    assert scope_request(scoping(SIX)).startswith(text("scope").splitlines()[0])
    merged = merge_request(merging(NAMED, NAMED_WISHES, preferences="a pool"))
    assert merged.startswith(text("merge").splitlines()[0]) and "{" not in merged
    assert propose_request(trip).startswith(text("propose").splitlines()[0])
    brief = trip.brief(6).preferences
    assert brief.startswith(text("item_wishes").splitlines()[0]) and "{" not in brief
    labels = text("item_wishes").strip().split("\n\n")[3:]
    assert labels == ["{wish} (a must)", "{wish} (nice to have)"]  # each after a wish's words
    with pytest.raises(KeyError):
        render("propose")  # a variable missing from the caller fails, never renders empty
    with pytest.raises(ValueError, match="written nowhere in scope: rooms"):
        render("scope", parties="", items="", text="", rooms="")  # nor one the file lacks
    with pytest.raises(KeyError):
        render("merge", parties="", items="", text="", writer="", wishes="")  # changed_items


def test_a_scoping_request_holds_no_budget():
    said = scope_request(scoping(SIX))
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


@pytest.mark.parametrize("cause", ["nothing further found", "a new cause"])
def test_a_proposing_turn_of_a_cause_the_request_does_not_name_raises(cause):
    trip = proposing_turn(TWO, found_for(TWO))
    trip._proposing = dataclasses.replace(trip.proposing, cause=cause)
    with pytest.raises(ValueError, match=cause):
        propose_request(trip)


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
        assert trip.combine(plans, cap=80, ids=ids) == []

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
    trip.combine(plans, ids=ids)
    trip.present([option("1-01a", "2-01a"), option("1-02a", "2-02a")])
    trip.reject(rejected(trip, 1, "the hotel is too far out"))
    trip.combine(plans, ids=ids)
    trip.present([option("1-01b", "2-01b")])
    trip.approve(selected(trip, 2), ids=ids)
    later = requirements.model_copy(update={"budgets": [budget([2], at_most=limit(395))]})
    trip.change(change_requested(trip, later, reason="the hotel must cost less"))
    (again,) = trip.request_planning(plans, reason="the hotel must cost less", ids=ids)
    gone = quoted(stayed(d(10), d(14), [390]), "h-9")  # the earlier hotel's rate is gone
    plans.append(trip.record_answer(answered(again, gone)))
    assert trip.combine(plans, ids=ids) == []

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
    trip.combine(plans, ids=ids)
    trip.present([option("1-01a", "2-01a")])
    trip.reject(rejected(trip, 1, "the hotel is too far out"))
    monkeypatch.setattr(trip_module, "now", lambda: NOW + timedelta(hours=2))
    (again,) = trip.combine(plans, ids=ids)
    plans.append(trip.record_answer(answered(again, *found_again)))
    assert trip.combine(plans, ids=ids) == []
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


# --- the scoping request


NAMES = {ANNA: "Anna", DAVID: "David", BEA: "Bea", CARL: "Carl"}
NAMED = SIX.model_copy(
    update={"parties": [p.model_copy(update={"name": NAMES[p.party]}) for p in SIX.parties]}
)


def test_the_scoping_request_names_the_party_writing_after_the_items():
    trip = Trip(trip_id=1)
    trip.open(requested(NAMED, preferences=WORDS[6], written_by=DAVID))
    said = scope_request(trip)
    assert said.endswith(
        "  6. a stay in LIS for Anna and David: check-in 2027-03-15, check-out 2027-03-20, "
        "2 rooms\n\n"
        "The text is written by: party 2, David\n\n"
        "The parties' wishes:\n"
        "a hotel near the river; a direct flight for Bea\n"
    )


def test_a_scoping_request_with_no_writer_leaves_the_writers_line_out():
    said = scope_request(scoping(SIX))
    assert "written by" not in said and "\n\n\n" not in said
    assert said.endswith(
        "check-out 2027-03-20, 2 rooms\n\n"
        "The parties' wishes:\n"
        "a hotel near the river; a direct flight for Bea\n"
    )


def test_the_scoping_request_shows_the_words_without_the_spaces_at_their_ends():
    trip = Trip(trip_id=1)
    trip.open(requested(SIX, preferences="  a hotel near the river\n "))
    assert scope_request(trip).endswith("The parties' wishes:\na hotel near the river\n")


# --- an item's text for the Planner


def on(words: str, strength: str = "important", *items: int) -> Wish:
    """A wish in force with the words given: on the items named, or across the trip."""
    where = Items(kind="items", items=list(items)) if items else WholeTrip(kind="trip")
    return Wish(id="w1", words=words, asked_by=[ANNA], applies_to=where, strength=strength)


# Twenty texts of plan requests recorded by the evaluation (`evals/runs/plan_requests.jsonl`),
# by case, revision and item: the words of the wishes applying, those of the wishes judged
# across the trip, and the text composed for them by the tree at commit 06aff02.
ORDINARY = [
    (  # base-1, revision 1, item 4
        [],
        [],
        "No wish of the parties applies to this item.",
    ),
    (  # base-12, revision 1, item 1
        [],
        ["Keep the total as low as possible."],
        (
            "No wish of the parties applies to this item.\n"
            "\n"
            "The parties' wishes that are judged across the whole trip, not on one item alone:\n"
            "  1. Keep the total as low as possible."
        ),
    ),
    (  # hard-23, revision 1, item 4
        [],
        [
            "A five-star hotel in one city, not both: whichever city works out cheaper.",
            "In the other city something simple and walkable.",
            "Please do not go over 5,500 all in.",
        ],
        (
            "No wish of the parties applies to this item.\n"
            "\n"
            "The parties' wishes that are judged across the whole trip, not on one item alone:\n"
            "  1. A five-star hotel in one city, not both: whichever city works out cheaper.\n"
            "  2. In the other city something simple and walkable.\n"
            "  3. Please do not go over 5,500 all in."
        ),
    ),
    (  # base-1, revision 1, item 1
        ["Anna flies nonstop only, on every flight she takes, the shared one included."],
        [],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. Anna flies nonstop only, on every flight she takes, the shared one included."
        ),
    ),
    (  # base-12, revision 1, item 4
        ["The Madrid hotel must be cancellable without penalty."],
        ["Keep the total as low as possible."],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. The Madrid hotel must be cancellable without penalty.\n"
            "\n"
            "The parties' wishes that are judged across the whole trip, not on one item alone:\n"
            "  1. Keep the total as low as possible."
        ),
    ),
    (  # hard-23, revision 1, item 1
        ["No flights for Anna that land in the middle of the night."],
        [
            "A five-star hotel in one city, not both: whichever city works out cheaper.",
            "In the other city something simple and walkable.",
            "Please do not go over 5,500 all in.",
        ],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. No flights for Anna that land in the middle of the night.\n"
            "\n"
            "The parties' wishes that are judged across the whole trip, not on one item alone:\n"
            "  1. A five-star hotel in one city, not both: whichever city works out cheaper.\n"
            "  2. In the other city something simple and walkable.\n"
            "  3. Please do not go over 5,500 all in."
        ),
    ),
    (  # base-13, revision 1, item 4
        [
            "We are light sleepers and want a quiet hotel in Madrid.",
            "Both hotels must be cancellable without penalty and every flight changeable without a fee.",
        ],
        [],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. We are light sleepers and want a quiet hotel in Madrid.\n"
            "  2. Both hotels must be cancellable without penalty and every flight changeable without a fee."
        ),
    ),
    (  # hard-21, revision 1, item 3
        ["No flight before 10 in the morning for David.", "Nonstop flights for Anna."],
        ["Otherwise keep it as cheap as you can."],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. No flight before 10 in the morning for David.\n"
            "  2. Nonstop flights for Anna.\n"
            "\n"
            "The parties' wishes that are judged across the whole trip, not on one item alone:\n"
            "  1. Otherwise keep it as cheap as you can."
        ),
    ),
    (  # hard-23, revision 1, item 3
        [
            "No flights for Anna that land in the middle of the night.",
            "Not the early flight to Lisbon on the 13th.",
        ],
        [
            "A five-star hotel in one city, not both: whichever city works out cheaper.",
            "In the other city something simple and walkable.",
            "Please do not go over 5,500 all in.",
        ],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. No flights for Anna that land in the middle of the night.\n"
            "  2. Not the early flight to Lisbon on the 13th.\n"
            "\n"
            "The parties' wishes that are judged across the whole trip, not on one item alone:\n"
            "  1. A five-star hotel in one city, not both: whichever city works out cheaper.\n"
            "  2. In the other city something simple and walkable.\n"
            "  3. Please do not go over 5,500 all in."
        ),
    ),
    (  # hard-21, revision 1, item 1
        [
            "Anna has to fly back into the same airport she leaves from.",
            "Both of us need to have landed in Madrid by 6 pm on the 10th.",
            "Nonstop flights for Anna.",
        ],
        ["Otherwise keep it as cheap as you can."],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. Anna has to fly back into the same airport she leaves from.\n"
            "  2. Both of us need to have landed in Madrid by 6 pm on the 10th.\n"
            "  3. Nonstop flights for Anna.\n"
            "\n"
            "The parties' wishes that are judged across the whole trip, not on one item alone:\n"
            "  1. Otherwise keep it as cheap as you can."
        ),
    ),
    (  # base-6, revision 1, item 1
        [],
        [
            "What matters most to us is the shortest total time spent travelling. Price comes second."
        ],
        (
            "No wish of the parties applies to this item.\n"
            "\n"
            "The parties' wishes that are judged across the whole trip, not on one item alone:\n"
            "  1. What matters most to us is the shortest total time spent travelling. Price comes second."
        ),
    ),
    (  # hard-24, revision 1, item 5
        [],
        ["We will not pay more than 2,800 dollars in total."],
        (
            "No wish of the parties applies to this item.\n"
            "\n"
            "The parties' wishes that are judged across the whole trip, not on one item alone:\n"
            "  1. We will not pay more than 2,800 dollars in total."
        ),
    ),
    (  # base-1, revision 1, item 2
        ["David wants the cheapest option for his own ticket."],
        [],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. David wants the cheapest option for his own ticket."
        ),
    ),
    (  # base-10, revision 1, item 4
        ["In Madrid we want to be in the middle of things, close to tapas bars."],
        [],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. In Madrid we want to be in the middle of things, close to tapas bars."
        ),
    ),
    (  # base-10, revision 1, item 5
        ["We want a quiet hotel in Lisbon."],
        [],
        ("The parties' wishes that apply to this item:\n  1. We want a quiet hotel in Lisbon."),
    ),
    (  # base-11, revision 1, item 2
        ["David wants to fly home nonstop at the end of the trip."],
        [],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. David wants to fly home nonstop at the end of the trip."
        ),
    ),
    (  # base-13, revision 1, item 1
        [
            "Both hotels must be cancellable without penalty and every flight changeable without a fee."
        ],
        [],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. Both hotels must be cancellable without penalty and every flight changeable without a fee."
        ),
    ),
    (  # base-2, revision 1, item 1
        [
            "Anna and David want to meet in Madrid: both should land there on 10 May between 6 am and noon."
        ],
        [],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. Anna and David want to meet in Madrid: both should land there on 10 May between 6 am and noon."
        ),
    ),
    (  # base-3, revision 1, item 4
        ["In Madrid we want a hotel in a quiet area, away from bars and nightlife."],
        [],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. In Madrid we want a hotel in a quiet area, away from bars and nightlife."
        ),
    ),
    (  # base-4, revision 1, item 1
        [
            "Our plans may change. We want to be able to cancel both hotels without any penalty, and to change every flight without a change fee."
        ],
        [],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. Our plans may change. We want to be able to cancel both hotels without any penalty, and to change every flight without a change fee."
        ),
    ),
]


@pytest.mark.parametrize("applying, across, composed", ORDINARY)
def test_the_text_of_wishes_of_ordinary_strength_is_byte_equal_to_the_text_of_06aff02(
    applying, across, composed
):
    assert (
        item_preferences(
            [on(words, "important", 1) for words in applying], [on(words) for words in across]
        )
        == composed
    )


def test_a_must_and_a_nice_to_have_carry_their_labels_after_their_words():
    composed = item_preferences(
        [on("a nonstop flight", "must", 1), on("an aisle seat", "important", 1)],
        [on("under 2,000 overall", "must"), on("landing together", "nice to have")],
    )
    assert composed == (
        "The parties' wishes that apply to this item:\n"
        "  1. a nonstop flight (a must)\n"
        "  2. an aisle seat\n\n"
        "The parties' wishes that are judged across the whole trip, not on one item alone:\n"
        "  1. under 2,000 overall (a must)\n"
        "  2. landing together (nice to have)"
    )
    assert item_preferences([on("a view", "nice to have", 1)], []) == (
        "The parties' wishes that apply to this item:\n  1. a view (nice to have)"
    )


def test_a_wish_of_a_strength_with_no_label_raises():
    unknown = Wish.model_construct(
        id="w1",
        words="a view",
        asked_by=[ANNA],
        applies_to=WholeTrip(kind="trip"),
        strength="essential",
    )
    with pytest.raises(KeyError, match="essential"):
        item_preferences([], [unknown])


# --- the proposing request: the words said, and the wishes in force


WORDS_SAID = (
    "The parties' words about their wishes, in the order they were said. The list below is "
    "what is in force: a wish since withdrawn, or of a party no longer on the trip, may still "
    "stand in these words, and is no wish of the trip:"
)
IN_FORCE = (
    "The wishes in force, each under its id, with its strength, the parties asking it, and the "
    "items it applies to:"
)


def between(said: str, start: str, end: str) -> str:
    return said.split(start)[1].split(end)[0]


def test_the_proposing_request_shows_each_text_said_on_a_numbered_line_in_the_order_said():
    trip, plans = planned(TWO, found_for(TWO), wishes=_wishes(TWO))
    for words in ("a window seat", "  and a late checkout\n"):
        assert trip.change(change_requested(trip, TWO, preferences=words)) is None
        trip.merge_unanswered()
    plans += answer_with(trip, trip.request_planning(plans, ids=ids), found_for(TWO))
    assert trip.combine(plans, ids=ids) == []
    said = propose_request(trip)
    assert between(said, WORDS_SAID, IN_FORCE) == (
        "\n  1. an early flight out\n  2. a window seat\n  3. and a late checkout\n\n"
    )


def test_the_proposing_request_shows_one_text_said_as_it_is_and_none_as_none():
    said = propose_request(proposing_turn(TWO, found_for(TWO)))
    assert between(said, WORDS_SAID, IN_FORCE) == "\nan early flight out\n\n"
    trip, plans = planned(TWO, found_for(TWO))
    assert trip.combine(plans, ids=ids) == []
    said = propose_request(trip)
    assert between(said, WORDS_SAID, "\n\n") == "\nnone"
    assert IN_FORCE not in said  # no wish in force, so the heading's line is left out


def test_the_proposing_request_shows_the_one_text_said_without_the_spaces_at_its_ends():
    trip = Trip(trip_id=1)
    trip.open(requested(TWO, preferences="  an early flight out \n"))
    trip.scope(_wishes(TWO))
    plans = answer_with(trip, trip.request_planning(ids=ids), found_for(TWO))
    assert trip.combine(plans, ids=ids) == []
    said = propose_request(trip)
    assert between(said, WORDS_SAID, IN_FORCE) == "\nan early flight out\n\n"


def test_the_proposing_request_shows_each_wish_in_force_under_its_id_with_strength_and_parties():
    def wish(words, asked_by, strength, *applying):
        if not applying:
            return ReadWish(
                wish=words, asked_by=asked_by, strength=strength, scope="trip", items=[]
            )
        answers = [ItemAnswer(item=n, applies=n in applying, reason="read") for n in range(1, 7)]
        return ReadWish(
            wish=words, asked_by=asked_by, strength=strength, scope="items", items=answers
        )

    wishes = [
        wish("Anna only flies nonstop", [ANNA], "must", 1, 4),
        wish("a hotel near the river", [CARL, ANNA, BEA], "nice to have", 5),
        wish("landing together", [DAVID, ANNA], "important"),
    ]
    trip, plans = planned(NAMED, found_for(NAMED), wishes=wishes)
    assert trip.combine(plans, ids=ids) == []
    shown = between(propose_request(trip), IN_FORCE, "\n\n")
    assert shown.splitlines()[1:] == [
        "  w1 (must; asked by Anna): Anna only flies nonstop: items 1 and 4",
        "  w2 (nice to have; asked by Anna, Bea and Carl): a hotel near the river: item 5",
        "  w3 (important; asked by Anna and David): landing together: the whole option",
    ]


# --- the merge request


def read_on(words: str, asked_by, strength: str, *applying: int, items=range(1, 7)) -> ReadWish:
    """A wish as the model reads it: on the items named, answering for every item given;
    judged across the trip where none is named."""
    if not applying:
        return ReadWish(wish=words, asked_by=asked_by, strength=strength, scope="trip", items=[])
    answers = [ItemAnswer(item=n, applies=n in applying, reason="read") for n in items]
    return ReadWish(wish=words, asked_by=asked_by, strength=strength, scope="items", items=answers)


NAMED_WISHES = [
    read_on("Anna only flies nonstop", [ANNA], "must", 1),
    read_on("a hotel near the river", [CARL, ANNA, BEA], "nice to have", 5),
    read_on("landing together", [DAVID, ANNA], "important"),
]


def merging(requirements, wishes, changed=None, **change) -> Trip:
    """A trip opened on the requirements given, read as the wishes given, then changed as told
    (to the requirements `changed`, the same where none), the merge due."""
    trip = Trip(trip_id=1)
    trip.open(requested(requirements, preferences="the parties' words"))
    trip.scope(list(wishes))
    stated = change_requested(trip, requirements if changed is None else changed, **change)
    assert trip.change(stated) is None
    assert trip.merge_due
    return trip


def test_the_merge_request_shows_the_parties_items_wishes_and_new_words_in_their_order():
    said = merge_request(merging(NAMED, NAMED_WISHES, preferences="  and a pool, please \n"))
    assert said.endswith(
        "The parties:\n"
        "  party 1, Anna: 1 adult\n"
        "  party 2, David: 1 adult\n"
        "  party 3, Bea: 1 adult\n"
        "  party 4, Carl: 1 adult\n"
        "\n"
        "The items:\n"
        "  1. flights for Anna: journey 1, NYC to LIS on 2027-03-10 (or up to 1 day before and "
        "1 day after); journey 2, NYC to LIS on 2027-03-20\n"
        "  2. flights for David: journey 1, NYC to LIS on 2027-03-11 (or up to 0 days before and "
        "2 days after); journey 2, NYC to LIS on 2027-03-20\n"
        "  3. flights for Bea and Carl: journey 1, NYC to LIS on 2027-03-12; journey 2, NYC to "
        "LIS on 2027-03-18\n"
        "  4. a stay in LIS for Anna and David: check-in 2027-03-10, check-out 2027-03-15, 2 rooms\n"
        "  5. a stay in LIS for Bea and Carl: check-in 2027-03-12, check-out 2027-03-18, 2 rooms\n"
        "  6. a stay in LIS for Anna and David: check-in 2027-03-15, check-out 2027-03-20, "
        "2 rooms\n"
        "\n"
        "The wishes in force:\n"
        "  w1 (must; asked by party 1, Anna; scope items: item 1): Anna only flies nonstop\n"
        "  w2 (nice to have; asked by parties 1, 3 and 4, Anna, Bea and Carl; scope items: "
        "item 5): a hotel near the river\n"
        "  w3 (important; asked by parties 1 and 2, Anna and David; scope trip): landing "
        "together\n"
        "\n"
        "The parties' new words about their wishes:\n"
        "and a pool, please\n"
    )
    assert "written by" not in said and "\n\n\n" not in said  # no writer: the line left out
    assert "The items new or changed" not in said  # none: the line left out
    assert "9,000" not in said and "budget" not in said.lower()


def test_the_merge_request_shows_the_wishes_in_force_in_the_order_of_their_ids():
    trip = merging(NAMED, NAMED_WISHES, preferences="a pool")
    w2, w10 = (
        Wish(
            id=id,
            words=words,
            asked_by=[DAVID],
            applies_to=Items(kind="items", items=[2, 4]),
            strength="important",
        )
        for id, words in (("w2", "an aisle seat"), ("w10", "a late checkout"))
    )
    trip.revision.wishes = [w10, w2]
    assert between(merge_request(trip), "The wishes in force:\n", "\n\n").splitlines() == [
        "  w2 (important; asked by party 2, David; scope items: items 2 and 4): an aisle seat",
        "  w10 (important; asked by party 2, David; scope items: items 2 and 4): a late checkout",
    ]


def test_a_merge_request_with_no_wish_in_force_shows_none():
    trip = merging(NAMED, [], preferences="a pool")
    assert "The wishes in force:\n  none\n\n" in merge_request(trip)


ANNA_AND_DAVID = trip_of(
    flights(1, [P(ANNA)], J(10), J(14)),
    flights(2, [P(DAVID)], J(10), J(14)),
    stay(3, [P(ANNA), P(DAVID)], 10, 14),
)
ANNA_AND_DAVID = ANNA_AND_DAVID.model_copy(
    update={
        "parties": [p.model_copy(update={"name": NAMES[p.party]}) for p in ANNA_AND_DAVID.parties]
    }
)
THEIR_WISHES = [
    read_on("an aisle seat", [ANNA, DAVID], "important", 1, 2, items=(1, 2, 3)),
    read_on("a quiet hotel", [ANNA, DAVID], "important", 3, items=(1, 2, 3)),
]
# Bea joins, on a stay of her own.
WITH_BEA = ANNA_AND_DAVID.model_copy(
    update={
        "parties": [*ANNA_AND_DAVID.parties, Party(party=BEA, name="Bea", adults=1, children=[])],
        "items": [*ANNA_AND_DAVID.items, stay(4, [P(BEA)], 10, 14)],
    }
)
LINE_OF_ITEMS = "The items new or changed are "


def test_the_merge_request_names_the_items_new_or_changed_and_none_for_no_new_words():
    said = merge_request(merging(ANNA_AND_DAVID, THEIR_WISHES, WITH_BEA))
    (line,) = [each for each in said.splitlines() if each.startswith(LINE_OF_ITEMS)]
    assert line == (
        "The items new or changed are item 4: for each of them, every wish in force of scope "
        "`items` and not in `withdrawn` is written in `changed` and says whether it applies to "
        "it, with an answer for every item of the trip. A wish on items that applies to no item "
        "any more is named in `withdrawn`."
    )
    assert said.endswith("The parties' new words about their wishes:\nnone\n")
    stays = [
        ANNA_AND_DAVID.items[0].model_copy(update={"parties": [P(DAVID)]}),
        ANNA_AND_DAVID.items[1].model_copy(update={"parties": [P(ANNA)]}),
        ANNA_AND_DAVID.items[2],
        stay(4, [P(BEA)], 10, 14),
    ]
    swapped = WITH_BEA.model_copy(update={"items": stays})
    said = merge_request(merging(ANNA_AND_DAVID, THEIR_WISHES, swapped))
    assert f"{LINE_OF_ITEMS}items 1, 2 and 4: " in said


def test_a_writer_added_by_the_change_is_shown_in_the_merge_request():
    """D14: a change adding party 3 and written by party 3, stating new words, is accepted."""
    trip = merging(
        ANNA_AND_DAVID, THEIR_WISHES, WITH_BEA, preferences="I would like a pool.", written_by=BEA
    )
    said = merge_request(trip)
    assert (
        "\n\nThe new words are written by: party 3, Bea\n\n"
        "The parties' new words about their wishes:\nI would like a pool.\n"
    ) in said


def test_a_writer_absent_from_the_trip_after_the_change_is_not_shown_in_the_merge_request():
    without_david = trip_of(flights(1, [P(ANNA)], J(10), J(14)), stay(3, [P(ANNA)], 10, 14))
    without_david = without_david.model_copy(update={"parties": [ANNA_AND_DAVID.parties[0]]})
    trip = merging(
        ANNA_AND_DAVID,
        THEIR_WISHES,
        without_david,
        preferences="I am leaving; Anna wants a pool.",
        written_by=DAVID,
    )
    said = merge_request(trip)
    assert "written by" not in said and "\n\n\n" not in said
    assert "  w1 (important; asked by party 1, Anna; scope items: item 1): an aisle seat" in said


def test_a_merge_request_is_written_only_while_a_merge_is_due():
    trip = merging(NAMED, NAMED_WISHES, preferences="a pool")
    trip.merge_unanswered()
    with pytest.raises(RuntimeError, match="not waiting for a merge"):
        merge_request(trip)


# --- the words said, as stored


def test_every_request_shows_the_stored_words_as_they_are():
    """The words are stripped once, where they enter the Trip (`open` and `change`), so no
    request strips them again: words stored with spaces at their ends keep them."""
    trip = scoping(SIX)
    trip.revision.said = [" a hotel near the river "]
    assert scope_request(trip).endswith("The parties' wishes:\n a hotel near the river \n")
    trip = merging(NAMED, NAMED_WISHES, preferences="a pool")
    trip._merging = dataclasses.replace(trip.merging, words=" a pool ")
    assert merge_request(trip).endswith("The parties' new words about their wishes:\n a pool \n")
    trip = proposing_turn(TWO, found_for(TWO))
    trip.revision.said = [" an early flight out "]
    assert between(propose_request(trip), WORDS_SAID, IN_FORCE) == "\n an early flight out \n\n"
    trip.revision.said = [" an early flight out ", " a window seat "]
    assert between(propose_request(trip), WORDS_SAID, IN_FORCE) == (
        "\n  1.  an early flight out \n  2.  a window seat \n\n"
    )
