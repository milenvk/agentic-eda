"""The answers of code about combinations, against a brute-force listing of them all:
by hand on small trips, on six trips with no combination valid for the firm limits, and on
6,000 generated trips; the combination closest to an option approved earlier, by hand and on
2,000 generated trips; and the limits of the build."""

import random
import time
from collections import Counter
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import brute_force
import generated
import pytest
from booking_agent import combinations
from booking_agent.combinations import (
    LIMITS,
    PARTIALS,
    SECONDS,
    Choice,
    Limits,
    TooLarge,
    answer,
    answered,
    build_order,
    nearest,
)
from booking_agent.requirements import (
    coverage,
    dates_or_rooms_changed,
    passed_and_unchanged,
    suggestions,
)
from booking_agent.timeline import links, planned_days
from conftest import (
    ANNA,
    DAVID,
    J,
    P,
    breaking,
    budget,
    d,
    flights,
    flown,
    limit,
    stay,
    stayed,
    trip,
    usd,
)
from travel_agency.events.booking import BrokenLimit, Pick


def picks(found) -> tuple:
    return tuple((c.item, c.alternative, c.fare) for c in found.choices)


def no_check(requirements):
    return None


# A journey on the 10th with a window of a day after, and a stay from the 10th to the 12th
# linked to it: the first two items of most hand-written trips below.
OUT_AND_STAY = (flights(1, [P(ANNA)], J(10, 0, 1)), stay(2, [P(ANNA)], 10, 12))


def test_a_partial_beaten_on_price_is_kept_when_it_alone_is_extensible():
    t = trip(*OUT_AND_STAY)
    plans = {1: [flown([d(10)], [100]), flown([d(11)], [200])], 2: [stayed(d(11), d(12), [100])]}
    found = answer(t, plans)
    assert picks(found.cheapest) == ((1, 1, 0), (2, 0, 0))
    assert found.cheapest.total == Decimal("300.00")


def test_a_partial_beaten_on_price_is_kept_for_a_firm_budgets_subtotal():
    t = trip(
        *OUT_AND_STAY,
        flights(3, [P(ANNA)], J(20)),
        budgets=[budget("flights", at_most=limit(100))],
    )
    plans = {
        1: [flown([d(10)], [90]), flown([d(11)], [50])],
        2: [stayed(d(10), d(12), [10]), stayed(d(11), d(12), [80])],
        3: [flown([d(20)], [40])],
    }
    found = answer(t, plans)
    assert picks(found.cheapest) == ((1, 1, 0), (2, 1, 0), (3, 0, 0))
    assert found.cheapest.sums == (Decimal("90.00"),)


def test_a_partial_beaten_on_price_is_kept_for_a_firm_lowest_total_of_several_items():
    # The flights must cost at least 140 together: the dearer outbound alone reaches it.
    t = trip(
        *OUT_AND_STAY,
        flights(3, [P(ANNA)], J(20)),
        budgets=[budget("flights", at_least=limit(140))],
    )
    plans = {
        1: [flown([d(10)], [50]), flown([d(11)], [100])],
        2: [stayed(d(10), d(12), [80]), stayed(d(11), d(12), [10])],
        3: [flown([d(20)], [40])],
    }
    found = answer(t, plans)
    assert picks(found.cheapest) == ((1, 1, 0), (2, 1, 0), (3, 0, 0))
    assert brute_force.same(found.cheapest, brute_force.answers(t, plans).cheapest)


def test_a_firm_lowest_total_on_one_item_removes_its_fares_below_it():
    t = trip(*OUT_AND_STAY, budgets=[budget([1], at_least=limit(150))])
    plans = {1: [flown([d(10)], [100, 160, 200])], 2: [stayed(d(10), d(12), [100])]}
    found = answer(t, plans)
    assert picks(found.cheapest) == ((1, 0, 1), (2, 0, 0))
    assert found.nearest is None  # computed only where nothing is valid


def test_a_firm_lowest_total_on_one_item_removes_its_fares_below_it_before_the_build():
    t = trip(*OUT_AND_STAY, budgets=[budget([1], at_least=limit(150))])
    plans = {1: [flown([d(10)], [100, 160, 200])], 2: [stayed(d(10), d(12), [100])]}
    built = combinations._Trip(t, plans, among=None)
    fares = [option.choice.fare for option in built.options_at(0, nearest=False, asked=False)]
    assert fares == [1, 2]  # the fare of 100 is never tried
    every = built.options_at(0, nearest=True, asked=False)  # the nearest removes no fare
    assert [option.choice.fare for option in every] == [0, 1, 2]


def test_a_soft_limit_decides_no_validity():
    t = trip(*OUT_AND_STAY, budgets=[budget(at_most=limit(10, firm=False))])
    plans = {1: [flown([d(10)], [100])], 2: [stayed(d(10), d(12), [100])]}
    found = answer(t, plans)
    assert found.valid and found.cheapest.sums == (Decimal("200.00"),)
    assert found.cheapest.past == 0


def test_the_answers_of_a_small_trip_each_by_its_own_measure():
    t = trip(flights(1, [P(ANNA)], J(10, 1, 1)), stay(2, [P(ANNA)], 10, 13))
    plans = {
        1: [
            flown([d(10)], [300, 250], minutes=[90], best=1),
            flown([d(9)], [200], minutes=[60]),
            flown([d(11)], [150], minutes=[300]),
        ],
        2: [
            stayed(d(10), d(13), [400], best=0),
            stayed(d(9), d(13), [500]),
            stayed(d(11), d(13), [300]),
        ],
    }
    found = answer(t, plans)
    assert picks(found.cheapest) == ((1, 2, 0), (2, 2, 0))  # 450, arriving on the 11th
    assert picks(found.cheapest_on_dates_asked) == ((1, 0, 1), (2, 0, 0))  # 650
    assert picks(found.fastest) == ((1, 1, 0), (2, 1, 0))  # 60 minutes, 700
    assert picks(found.best_value) == ((1, 0, 1), (2, 0, 0))
    assert found.valid and found.in_full


def test_the_best_value_combination_is_absent_when_an_item_has_no_best_value_fare():
    t = trip(*OUT_AND_STAY)
    plans = {1: [flown([d(10)], [100], best=0)], 2: [stayed(d(10), d(12), [100])]}
    assert answer(t, plans).best_value is None


def test_the_best_value_combination_is_absent_when_it_is_not_valid():
    t = trip(*OUT_AND_STAY)
    plans = {
        1: [flown([d(10)], [100]), flown([d(11)], [100], best=0)],
        2: [stayed(d(10), d(12), [100], best=0)],
    }
    found = answer(t, plans)
    assert found.best_value is None and found.valid  # its days do not line up


def test_a_tie_gives_the_combination_of_the_lower_places_on_every_run():
    t = trip(*OUT_AND_STAY)
    plans = {
        1: [flown([d(10)], [100, 100]), flown([d(10)], [100])],
        2: [stayed(d(10), d(12), [100]), stayed(d(10), d(12), [100])],
    }
    for _ in range(3):
        assert picks(answer(t, plans).cheapest) == ((1, 0, 0), (2, 0, 0))


def test_the_build_takes_each_stay_right_after_the_journeys_linked_to_it():
    # The flights are numbered first; the order of the build puts each stay after its own.
    t = trip(
        flights(1, [P(ANNA)], J(10)),
        flights(2, [P(ANNA)], J(13)),
        flights(3, [P(ANNA)], J(16)),
        stay(4, [P(ANNA)], 10, 13),
        stay(5, [P(ANNA)], 13, 16),
    )
    assert [item.item for item in build_order(t, links(t))] == [1, 2, 4, 3, 5]


def test_no_combination_with_an_item_found_empty():
    t = trip(*OUT_AND_STAY)
    found = answer(t, {1: [flown([d(10)], [100])], 2: []})
    assert not found.valid and found.nearest is None


# Six trips with no combination valid for the firm limits. In each, the nearest combination is
# the brute-force listing's, the first suggestion moves exactly the firm limits it passes, each
# to its sum, and the requirements so changed hold a valid combination.

ROUND_TRIP = (
    flights(1, [P(ANNA)], J(10, 0, 1), J(14)),
    stay(2, [P(ANNA)], 10, 14),
)
ROUND_TRIP_PLANS = {
    1: [flown([d(10), d(14)], [300, 350]), flown([d(11), d(14)], [200, 260])],
    2: [stayed(d(10), d(14), [400, 480]), stayed(d(11), d(14), [330, 390])],
}
TWO_STAYS = (
    flights(1, [P(ANNA), P(DAVID)], J(10), J(16)),
    stay(2, [P(ANNA), P(DAVID)], 10, 13),
    flights(3, [P(ANNA), P(DAVID)], J(13)),
    stay(4, [P(ANNA), P(DAVID)], 13, 16),
)
TWO_STAYS_PLANS = {
    1: [flown([d(10), d(16)], [600, 700])],
    2: [stayed(d(10), d(13), [300, 360]), stayed(d(10), d(13), [420])],
    3: [flown([d(13)], [120, 150])],
    4: [stayed(d(13), d(16), [280, 330]), stayed(d(13), d(16), [450])],
}

NO_VALID = {
    "a firm lowest total on one item, every fare of it below it": (
        trip(*ROUND_TRIP, budgets=[budget([2], at_least=limit(500))]),
        ROUND_TRIP_PLANS,
        {(1, "at_least")},
    ),
    "a firm lowest total on several items, reached by no combination": (
        trip(*TWO_STAYS, budgets=[budget("stay", at_least=limit(900))]),
        TWO_STAYS_PLANS,
        {(1, "at_least")},
    ),
    "a firm highest total on one item, every fare of it above it": (
        trip(*ROUND_TRIP, budgets=[budget([1], at_most=limit(150))]),
        ROUND_TRIP_PLANS,
        {(1, "at_most")},
    ),
    "a firm highest total on several items, reached by no combination": (
        trip(*TWO_STAYS, budgets=[budget("stay", at_most=limit(500))]),
        TWO_STAYS_PLANS,
        {(1, "at_most")},
    ),
    "two firm limits each passed by every combination, a trip's and its flights'": (
        trip(
            *TWO_STAYS,
            budgets=[
                budget(at_most=limit(1200)),
                budget("flights", at_most=limit(650)),
            ],
        ),
        TWO_STAYS_PLANS,
        {(1, "at_most"), (2, "at_most")},
    ),
    "two firm limits each met by some combination and by none together": (
        trip(
            *TWO_STAYS,
            budgets=[
                budget("stay", at_least=limit(700)),
                budget(at_most=limit(1400)),
            ],
        ),
        TWO_STAYS_PLANS,
        # The stays at 690 (10 below) make the trip 1,410 (10 above): 20 past in all, as the
        # stays at 700 with the trip at 1,420, and of the lower total. Both limits move.
        {(1, "at_least"), (2, "at_most")},
    ),
}


@pytest.mark.parametrize("name", list(NO_VALID))
def test_with_no_combination_valid_for_the_firm_limits_the_first_suggestion_leaves_one(name):
    requirements, plans, expected = NO_VALID[name]
    found = answer(requirements, plans)
    listed = brute_force.answers(requirements, plans)
    assert not found.valid and listed.cheapest is None
    assert brute_force.same(found.nearest, listed.nearest)
    assert found.nearest.past > 0
    passed = {
        (position, end)
        for position, (b, total) in enumerate(zip(requirements.budgets, found.nearest.sums), 1)
        for end in ("at_most", "at_least")
        if getattr(b, end) is not None
        and getattr(b, end).firm
        and (total - getattr(b, end).amount.amount) * (1 if end == "at_most" else -1) > 0
    }
    assert passed == expected
    first = suggestions(requirements, wishes=[], nearest_sums=found.nearest.sums, check=no_check)[0]
    for position, b in enumerate(requirements.budgets, 1):
        for end in ("at_most", "at_least"):
            was, now = getattr(b, end), getattr(first.requirements.budgets[position - 1], end)
            if (position, end) in passed:
                assert now.amount.amount == found.nearest.sums[position - 1]
                assert now.firm and now.amount.currency == was.amount.currency
            else:
                assert now == was
    assert first.requirements.items == requirements.items
    assert answer(first.requirements, plans).valid


def test_the_two_firm_limits_met_by_none_together_are_each_met_by_some_combination():
    requirements, plans, _ = NO_VALID[
        "two firm limits each met by some combination and by none together"
    ]
    listed = brute_force.listing(requirements, plans)
    stays_least = requirements.budgets[0].at_least.amount.amount
    trip_most = requirements.budgets[1].at_most.amount.amount
    assert any(c.sums[0] >= stays_least for c in listed)
    assert any(c.sums[1] <= trip_most for c in listed)
    assert not any(c.sums[0] >= stays_least and c.sums[1] <= trip_most for c in listed)


def test_a_firm_lowest_total_above_every_fare_of_its_item_is_found_and_not_nothing():
    # The item has fares: the cause is the firm budget, so the nearest combination exists.
    requirements, plans, _ = NO_VALID["a firm lowest total on one item, every fare of it below it"]
    found = answer(requirements, plans)
    assert found.nearest is not None
    assert found.nearest.sums == (Decimal("480.00"),)  # the dearest fare, the least below


@pytest.mark.parametrize("seeds", [range(1000), range(1000, 2000), range(2000, 3000)])
def test_the_answers_equal_a_brute_force_listing_on_generated_trips(seeds, record_property):
    """3,000 seeds with windows and 3,000 without: 6,000 trips in all."""
    seen: Counter = Counter()
    wrong: list = []
    for seed in seeds:
        for windows in (False, True):
            requirements, plans = generated.case(seed, windows)
            _tally(seen, requirements, plans)
            listed = brute_force.answers(requirements, plans)
            found = answer(requirements, plans, limits=None)
            compared = {
                "cheapest": (found.cheapest, listed.cheapest),
                "cheapest on the dates asked": (
                    found.cheapest_on_dates_asked,
                    listed.cheapest_on_dates_asked,
                ),
                "fastest": (found.fastest, listed.fastest),
                "best value": (found.best_value, listed.best_value),
                "nearest": (nearest(requirements, plans, limits=None), listed.nearest),
            }
            if not found.valid:
                compared["nearest of the answers"] = (found.nearest, listed.nearest)
            for name, (mine, theirs) in compared.items():
                if not brute_force.same(mine, theirs):
                    wrong.append((seed, windows, name))
            ignored = nearest(_soft(requirements), plans, limits=None)
            theirs = listed.cheapest_firm_limits_ignored
            if (ignored is None) != (theirs is None) or (
                ignored is not None
                and (picks(ignored), ignored.total) != (theirs.choices, theirs.total)
            ):
                wrong.append((seed, windows, "cheapest with the firm limits ignored"))
            if found.valid:
                seen["valid"] += 1
            elif any(not alternatives for alternatives in plans.values()):
                seen["none valid: an item found empty"] += 1
            elif listed.nearest is None:
                seen["none valid: the dates do not meet"] += 1
            else:
                seen["none valid: a firm limit passed by the nearest"] += 1
            seen["best value found"] += found.best_value is not None
            seen["cheapest on the dates asked found"] += found.cheapest_on_dates_asked is not None
    record_property("seen", dict(seen))
    print(
        f"\ngenerated trips of seeds {seeds.start}..{seeds.stop - 1}: {dict(sorted(seen.items()))}"
    )
    assert wrong == []
    # each kind of firm limit is generated often enough to be tested (of 2,000 trips)
    assert seen["firm lowest on one item"] >= 200
    assert seen["firm lowest on several"] >= 400
    assert seen["firm lowest beside an overlapping firm highest"] >= 150
    assert seen["none valid: a firm limit passed by the nearest"] >= 200


# --- the combination closest to the option approved earlier


def flying(numbers: str, *fares: tuple, days=(10, 14), carrier: str = "WW"):
    """Flights by their numbers, one a journey ("401 402"), each fare its total and its tickets,
    each ticket its journeys and its conditions."""
    found = flown([d(day) for day in days], [total for total, *_ in fares])
    journeys = [
        journey.model_copy(
            update={
                "segments": [
                    journey.segments[0].model_copy(update={"number": n, "carrier": carrier})
                ]
            }
        )
        for journey, n in zip(found.offered.journeys, numbers.split(), strict=True)
    ]
    made = []
    for fare, (_, *tickets) in zip(found.fares, fares, strict=True):
        covered = [
            fare.tickets[0].model_copy(update={"journeys": on, "fare_conditions": conditions})
            for on, conditions in tickets
        ]
        made.append(fare.model_copy(update={"tickets": covered}))
    offered = found.offered.model_copy(update={"journeys": journeys})
    return found.model_copy(update={"offered": offered, "fares": made})


def staying(hotel: str, *fares: tuple, rooms: int = 1, days=(10, 14)):
    """A hotel by its name, each fare its total and its rate plan."""
    found = stayed(d(days[0]), d(days[1]), [total for total, _ in fares])
    made = [
        fare.model_copy(update={"rate_plan": plan})
        for fare, (_, plan) in zip(found.fares, fares, strict=True)
    ]
    offered = found.offered.model_copy(update={"hotel": hotel, "rooms": rooms})
    return found.model_copy(update={"offered": offered, "fares": made})


def approved(plans: dict, *places: tuple) -> list[Pick]:
    """The picks of an option approved earlier, each by its item and its places in the plan."""
    return [
        Pick(item=item, offered=plans[item][a].offered, fare=plans[item][a].fares[f])
        for item, a, f in places
    ]


RETURN = [([1, 2], "refundable")]
SAVER = [([1, 2], "no refund")]
ROUND = (flights(1, [P(ANNA)], J(10), J(14)), stay(2, [P(ANNA)], 10, 14))
# The option approved is 1-01a and 2-01a, 300 and 400: refundable flights and a flexible rate.
APPROVED_PLANS = {
    1: [
        flying("401 402", (300, *RETURN), (200, *SAVER)),
        flying("501 502", (250, *RETURN), (100, *SAVER)),
    ],
    2: [
        staying("Alfama", (400, "FLEXIBLE"), (330, "SAVER")),
        staying("Chiado", (240, "FLEXIBLE"), (150, "SAVER")),
    ],
}
APPROVED = approved(APPROVED_PLANS, (1, 0, 0), (2, 0, 0))
WHEN_APPROVED = trip(*ROUND)  # the requirements approved


def closest_of(
    requirements, plans=APPROVED_PLANS, earlier=APPROVED, passed=(), before=WHEN_APPROVED, held=()
):
    """The closest combination's picks, equal to those found by the listing. `passed` holds the
    limits passed by the option approved, as it states them, `before` the requirements approved,
    and `held` the items held to planning's marks."""
    not_held = passed_and_unchanged(requirements, passed)
    on_any_days = dates_or_rooms_changed(before, requirements)
    found = answer(
        requirements,
        plans,
        earlier=earlier,
        on_any_days=on_any_days,
        not_held=not_held,
        held_to_marks=held,
    ).closest
    listed = brute_force.answers(requirements, plans, earlier, passed, on_any_days, held)
    assert brute_force.same(found, listed.closest)
    return None if found is None else picks(found)


def test_the_closest_combination_is_the_option_approved_where_it_is_still_valid():
    assert closest_of(trip(*ROUND)) == ((1, 0, 0), (2, 0, 0))


def test_no_closest_combination_without_earlier_picks_or_with_no_valid_combination():
    assert closest_of(trip(*ROUND), earlier=[]) is None
    assert closest_of(trip(*ROUND, budgets=[budget(at_most=limit(10))])) is None


def test_the_same_flights_and_hotel_come_before_their_terms():
    """Within 550, the terms approved fit on other flights and another hotel (490 together);
    the flights and the hotel approved fit on other terms alone (530), and they are closer."""
    assert closest_of(trip(*ROUND, budgets=[budget(at_most=limit(550))])) == (
        (1, 0, 1),
        (2, 0, 1),
    )


def test_no_soft_limit_passed_comes_before_the_flights_and_hotel_kept():
    """Within a liking of 500, one of the two is replaced and keeps its terms; and where no
    combination keeps within a liking, the liking decides nothing."""
    liking = [budget(at_most=limit(500, firm=False))]
    assert closest_of(trip(*ROUND, budgets=liking)) == ((1, 0, 1), (2, 1, 0))
    beyond_reach = [budget(at_most=limit(10, firm=False))]
    assert closest_of(trip(*ROUND, budgets=beyond_reach)) == ((1, 0, 0), (2, 0, 0))
    lowest = [budget(at_least=limit(900, firm=False))]
    assert closest_of(trip(*ROUND, budgets=lowest)) == ((1, 0, 0), (2, 0, 0))


def test_a_pick_replaced_keeps_its_terms_where_it_can():
    """The flights approved are gone: of the others, the ones on the terms approved, dearer."""
    plans = {**APPROVED_PLANS, 1: APPROVED_PLANS[1][1:]}
    assert closest_of(trip(*ROUND), plans) == ((1, 0, 0), (2, 0, 0))


def test_the_lowest_total_decides_between_combinations_as_close():
    dearer = flying("601 602", (280, *RETURN))
    plans = {**APPROVED_PLANS, 1: [dearer, APPROVED_PLANS[1][1]]}
    assert closest_of(trip(*ROUND), plans) == ((1, 1, 0), (2, 0, 0))


def test_a_return_ticket_and_two_single_tickets_of_its_conditions_are_the_same_terms():
    singles = [([1], "refundable"), ([2], "refundable")]
    mixed = [([1], "refundable"), ([2], "no refund")]
    plans = {
        **APPROVED_PLANS,
        1: [flying("401 402", (150, *mixed), (290, *singles), (295, *RETURN))],
    }
    assert closest_of(trip(*ROUND), plans) == ((1, 0, 1), (2, 0, 0))


@pytest.mark.parametrize(
    "other",
    [
        flying("401 403", (100, *RETURN)),
        flying("401 402", (100, *RETURN), days=(10, 13)),
    ],
    ids=["another number on one journey", "another day of one journey"],
)
def test_flights_of_another_number_or_day_are_not_the_same_flights(other):
    requirements = trip(flights(1, [P(ANNA)], J(10), J(14, 1)))
    plans = {1: [other, flying("401 402", (300, *SAVER))]}
    earlier = approved(APPROVED_PLANS, (1, 0, 0))
    assert closest_of(requirements, plans, earlier) == ((1, 1, 0),)


@pytest.mark.parametrize(
    "other",
    [
        staying("Alfama", (100, "FLEXIBLE"), rooms=2),
        staying("Alfama", (100, "FLEXIBLE"), days=(10, 13)),
        staying("Chiado", (100, "FLEXIBLE")),
    ],
    ids=["another number of rooms", "other dates", "another hotel"],
)
def test_a_stay_of_another_hotel_or_dates_or_rooms_is_not_the_same_hotel(other):
    ranged = stay(2, [P(ANNA)], 10, 14, earliest_check_out=13, latest_check_out=14)
    plans = {2: [other, staying("Alfama", (300, "SAVER"))]}
    earlier = approved(APPROVED_PLANS, (2, 0, 0))
    assert closest_of(trip(ranged), plans, earlier) == ((2, 1, 0),)


def test_an_item_with_no_earlier_pick_and_a_pick_of_no_item_count_for_nothing():
    """The item added takes its cheapest fare; the pick of an item gone is passed over."""
    requirements = trip(*ROUND, stay(3, [P(DAVID)], 20, 22))
    plans = {
        **APPROVED_PLANS,
        3: [staying("Baixa", (90, "FLEXIBLE"), (80, "SAVER"), days=(20, 22))],
    }
    gone = APPROVED[0].model_copy(update={"item": 9})
    assert closest_of(requirements, plans, [*APPROVED, gone]) == ((1, 0, 0), (2, 0, 0), (3, 0, 1))


# The trip a night longer, or with a room more: the flights and the hotel approved are there on
# other days or with other rooms alone, and dearer than the others on the terms approved.
LONGER = (flights(1, [P(ANNA)], J(10), J(15)), stay(2, [P(ANNA)], 10, 15))
CHEAPER_FLIGHTS = flying("501 502", (100, *RETURN), days=(10, 15))


def test_a_night_added_keeps_the_hotel_approved_before_a_lower_total():
    plans = {
        1: [flying("401 402", (300, *RETURN), days=(10, 15))],
        2: [
            staying("Chiado", (900, "FLEXIBLE"), days=(10, 15)),
            staying("Alfama", (1000, "FLEXIBLE"), days=(10, 15)),
        ],
    }
    assert closest_of(trip(*LONGER), plans) == ((1, 0, 0), (2, 1, 0))


def test_a_room_added_alone_keeps_the_hotel_approved_before_a_lower_total():
    plans = {
        1: APPROVED_PLANS[1],
        2: [
            staying("Chiado", (480, "FLEXIBLE"), rooms=2),
            staying("Alfama", (800, "FLEXIBLE"), rooms=2),
        ],
    }
    two_rooms = trip(ROUND[0], stay(2, [P(ANNA)], 10, 14, rooms=2))
    assert closest_of(two_rooms, plans) == ((1, 0, 0), (2, 1, 0))


def test_one_journey_of_two_moved_to_another_day_keeps_the_flights_approved():
    plans = {1: [CHEAPER_FLIGHTS, flying("401 402", (400, *RETURN), days=(10, 15))]}
    earlier = approved(APPROVED_PLANS, (1, 0, 0))
    assert closest_of(trip(LONGER[0]), plans, earlier) == ((1, 1, 0),)


@pytest.mark.parametrize(
    "other",
    [
        flying("401 402", (400, *RETURN), days=(10, 15), carrier="XX"),
        flying("402 401", (400, *RETURN), days=(10, 15)),
    ],
    ids=["the numbers of another carrier", "the numbers in another order"],
)
def test_a_flight_of_another_carrier_or_number_is_another_flight_on_other_days_too(other):
    earlier = approved(APPROVED_PLANS, (1, 0, 0))
    assert closest_of(trip(LONGER[0]), {1: [other, CHEAPER_FLIGHTS]}, earlier) == ((1, 1, 0),)


def test_the_pick_approved_exactly_comes_before_the_same_on_other_days():
    """Dearer and on other terms, the flights on the days approved come first."""
    either_day = trip(flights(1, [P(ANNA)], J(10), J(14, 0, 1)))
    moved = flying("401 402", (200, *RETURN), days=(10, 15))
    plans = {1: [moved, flying("401 402", (500, *SAVER))]}
    earlier = approved(APPROVED_PLANS, (1, 0, 0))
    assert closest_of(either_day, plans, earlier) == ((1, 1, 0),)


def test_the_hotel_approved_on_other_days_comes_before_the_same_terms():
    plans = {
        2: [
            staying("Chiado", (500, "FLEXIBLE"), days=(10, 15)),
            staying("Alfama", (700, "SAVER"), days=(10, 15)),
        ]
    }
    earlier = approved(APPROVED_PLANS, (2, 0, 0))
    assert closest_of(trip(LONGER[1]), plans, earlier) == ((2, 1, 0),)


def test_no_soft_limit_passed_comes_before_the_hotel_approved_on_other_days():
    plans = {
        2: [
            staying("Chiado", (500, "FLEXIBLE"), days=(10, 15)),
            staying("Alfama", (700, "FLEXIBLE"), days=(10, 15)),
        ]
    }
    earlier = approved(APPROVED_PLANS, (2, 0, 0))
    liking = trip(LONGER[1], budgets=[budget(at_most=limit(600, firm=False))])
    assert closest_of(liking, plans, earlier) == ((2, 0, 0),)


# --- what is kept of a ticket, journey by journey

ONE_WAYS = [([1], "refundable"), ([2], "refundable")]
SAVER_ONE_WAYS = [([1], "no refund"), ([2], "no refund")]
THE_FLIGHTS = approved(APPROVED_PLANS, (1, 0, 0))  # 401 on the 10th, 402 on the 14th
ROUND_TRIP = trip(ROUND[0])


@pytest.mark.parametrize("kept", ["401 802", "801 402"], ids=["the flight out", "the flight home"])
@pytest.mark.parametrize("tickets", [RETURN, SAVER, ONE_WAYS, SAVER_ONE_WAYS])
def test_a_flight_kept_comes_before_a_cheaper_ticket_changing_both(kept, tickets):
    """The ticket approved is gone. A flight of it is still sold, on a return ticket or on two
    one-way tickets, dearer than two other flights on the terms approved."""
    plans = {1: [flying("501 502", (100, *RETURN)), flying(kept, (650, *tickets))]}
    assert closest_of(ROUND_TRIP, plans, THE_FLIGHTS) == ((1, 1, 0),)


def test_a_flight_of_a_connection_is_not_a_journey_kept():
    """The first of two flights is the one approved, and the journey is another."""
    direct = flying("401 802", (650, *RETURN))
    first, second = direct.offered.journeys
    (flight,) = first.segments
    onward = flight.model_copy(update={"number": "77", "departs": flight.arrives})
    connecting = first.model_copy(update={"segments": [flight, onward]})
    offered = direct.offered.model_copy(update={"journeys": [connecting, second]})
    plans = {1: [flying("501 502", (100, *RETURN)), direct.model_copy(update={"offered": offered})]}
    assert closest_of(ROUND_TRIP, plans, THE_FLIGHTS) == ((1, 0, 0),)


def test_two_flights_kept_come_before_a_hotel_kept():
    """Within 560 the ticket or the hotel is replaced, and replacing the ticket costs less."""
    asked = trip(*ROUND, budgets=[budget(at_most=limit(560))])
    plans = {
        1: [flying("401 402", (300, *RETURN)), flying("501 502", (100, *RETURN))],
        2: [staying("Alfama", (400, "FLEXIBLE")), staying("Chiado", (240, "FLEXIBLE"))],
    }
    assert closest_of(asked, plans) == ((1, 0, 0), (2, 1, 0))


def test_one_flight_kept_weighs_as_a_hotel_kept():
    """Within 560 one of the two is replaced: with one flight or the hotel kept, the terms are the
    same, and the lowest total decides."""
    asked = trip(*ROUND, budgets=[budget(at_most=limit(560))])
    hotels = [staying("Alfama", (400, "FLEXIBLE")), staying("Chiado", (240, "FLEXIBLE"))]
    other = flying("501 502", (100, *RETURN))
    for total, expected in ((300, ((1, 1, 0), (2, 0, 0))), (250, ((1, 0, 0), (2, 1, 0)))):
        plans = {1: [flying("401 802", (total, *RETURN)), other], 2: hotels}
        assert closest_of(asked, plans) == expected


@pytest.mark.parametrize("numbers", ["401 402", "401 802", "501 502"])
def test_a_ticket_refundable_for_one_flight_of_two_does_not_come_before_a_cheaper_one(numbers):
    """The flights are alike on both fares, and the terms of a ticket are kept whole or not."""
    refundable_out = [([1], "refundable"), ([2], "no refund")]
    plans = {1: [flying(numbers, (650, *refundable_out), (100, *SAVER))]}
    assert closest_of(ROUND_TRIP, plans, THE_FLIGHTS) == ((1, 0, 1),)
    plans = {1: [flying(numbers, (650, *ONE_WAYS), (100, *SAVER))]}
    assert closest_of(ROUND_TRIP, plans, THE_FLIGHTS) == ((1, 0, 0),)


def test_a_flight_kept_comes_before_the_terms_of_the_ticket():
    plans = {1: [flying("501 502", (100, *RETURN)), flying("401 802", (100, *SAVER))]}
    assert closest_of(ROUND_TRIP, plans, THE_FLIGHTS) == ((1, 1, 0),)


def test_one_flight_on_another_day_is_kept_only_where_the_dates_changed():
    """The flight home approved on the 14th is left on the 15th alone, the flight out is gone, and
    two other flights cost less. The 15th was open before the change of dates too."""
    before = trip(flights(1, [P(ANNA)], J(10), J(14, 0, 1)))
    moved = trip(flights(1, [P(ANNA)], J(10), J(15, 1)))
    plans = {
        1: [
            flying("501 502", (100, *RETURN), days=(10, 15)),
            flying("801 402", (650, *SAVER), days=(10, 15)),
        ]
    }
    assert closest_of(before, plans, THE_FLIGHTS, before=before) == ((1, 0, 0),)
    assert closest_of(moved, plans, THE_FLIGHTS, before=before) == ((1, 1, 0),)


def test_a_flight_kept_on_its_day_comes_before_two_on_other_days():
    before = trip(flights(1, [P(ANNA)], J(10, 0, 1), J(14, 0, 1)))
    moved = trip(flights(1, [P(ANNA)], J(11, 1), J(15, 1)))
    plans = {
        1: [
            flying("401 402", (100, *RETURN), days=(11, 15)),
            flying("401 802", (650, *SAVER), days=(10, 14)),
        ]
    }
    assert closest_of(moved, plans, THE_FLIGHTS, before=before) == ((1, 1, 0),)


def test_a_journey_added_to_an_item_counts_for_nothing_and_the_other_is_kept():
    one_way = approved({1: [flying("401", (300, *ONE_WAY), days=(10,))]}, (1, 0, 0))
    plans = {
        1: [
            flying("501 401", (100, *RETURN)),
            flying("401 802", (650, *SAVER)),
            flying("401 803", (640, *SAVER)),
        ]
    }
    before = trip(flights(1, [P(ANNA)], J(10)))
    assert closest_of(ROUND_TRIP, plans, one_way, before=before) == ((1, 2, 0),)


def test_a_journey_added_to_an_item_leaves_no_terms_kept():
    one_way = approved({1: [flying("401", (300, *ONE_WAY), days=(10,))]}, (1, 0, 0))
    plans = {1: [flying("401 802", (650, *RETURN), (100, *SAVER))]}
    before = trip(flights(1, [P(ANNA)], J(10)))
    assert closest_of(ROUND_TRIP, plans, one_way, before=before) == ((1, 0, 1),)


# A flight on the 10th or a day later, approved on the 10th and sold out there since: it is left on
# the 11th alone, dearer and on other terms than another flight on the 10th.
ONE_WAY, ONE_WAY_SAVER = [([1], "refundable")], [([1], "no refund")]
EITHER_DAY = flights(1, [P(ANNA)], J(10, 0, 1))
SOLD_OUT = {
    1: [
        flying("501", (250, *ONE_WAY), days=(10,)),
        flying("401", (320, *ONE_WAY_SAVER), days=(11,)),
    ]
}
ON_THE_TENTH = approved({1: [flying("401", (300, *ONE_WAY), days=(10,))]}, (1, 0, 0))


def test_a_flight_sold_out_on_its_day_is_not_kept_a_day_later_where_no_date_changed():
    asked = trip(EITHER_DAY)
    assert closest_of(asked, SOLD_OUT, ON_THE_TENTH, before=asked) == ((1, 0, 0),)


def test_a_flight_sold_out_on_its_day_is_kept_a_day_later_where_a_date_changed():
    a_day_later = trip(flights(1, [P(ANNA)], J(11, 1)))  # the same days open, another asked for
    found = closest_of(a_day_later, SOLD_OUT, ON_THE_TENTH, before=trip(EITHER_DAY))
    assert found == ((1, 1, 0),)


def test_a_night_added_to_a_stay_keeps_the_flights_of_an_item_asked_for_as_before():
    """The flights' own request, home on the 14th or a day later, is the one approved."""
    flexible = flights(1, [P(ANNA)], J(10), J(14, 0, 1))
    before, longer = trip(flexible, ROUND[1]), trip(flexible, LONGER[1])
    plans = {
        1: [CHEAPER_FLIGHTS, flying("401 402", (400, *SAVER), days=(10, 15))],
        2: [staying("Alfama", (500, "FLEXIBLE"), days=(10, 15))],
    }
    assert closest_of(longer, plans, before=before) == ((1, 1, 0), (2, 0, 0))


def test_a_party_moving_its_own_first_night_keeps_the_hotel_approved():
    """Anna is alone in the stay, so it checks in on her first night: the 11th, the stay's own
    dates left as they were."""
    later = trip(stay(2, [P(ANNA, 11)], 10, 14))
    plans = {
        2: [
            staying("Chiado", (300, "FLEXIBLE"), days=(11, 14)),
            staying("Alfama", (400, "FLEXIBLE"), days=(11, 14)),
        ]
    }
    earlier = approved(APPROVED_PLANS, (2, 0, 0))
    assert closest_of(later, plans, earlier, before=trip(ROUND[1])) == ((2, 1, 0),)


def test_an_item_added_alone_keeps_no_flight_on_another_day():
    added = trip(EITHER_DAY, stay(3, [P(DAVID)], 20, 22))
    plans = {**SOLD_OUT, 3: [staying("Baixa", (90, "FLEXIBLE"), days=(20, 22))]}
    found = closest_of(added, plans, ON_THE_TENTH, before=trip(EITHER_DAY))
    assert found == ((1, 0, 0), (3, 0, 0))


def broken(amount, covers="everything", end: str = "at_most") -> BrokenLimit:
    """A soft limit passed by the option approved, as that option states it."""
    on = budget(covers, at_most=limit(amount)).covers
    return BrokenLimit(covers=on, end=end, limit=usd(amount), by=usd(1))


# The option approved, 700 in all, passed a liking of 600 for the whole trip.
LIKING = budget(at_most=limit(600, firm=False))
AS_APPROVED = ((1, 0, 0), (2, 0, 0))


def test_a_soft_limit_passed_at_the_approval_and_unchanged_is_not_held():
    asked = trip(*ROUND, budgets=[LIKING])
    assert closest_of(asked, passed=[broken(600)]) == AS_APPROVED
    assert closest_of(asked) != AS_APPROVED
    lowest = trip(*ROUND, budgets=[budget(at_least=limit(730, firm=False))])
    plans = {**APPROVED_PLANS, 2: [*APPROVED_PLANS[2], staying("Baixa", (500, "FLEXIBLE"))]}
    assert closest_of(lowest, plans, passed=[broken(730, end="at_least")]) == AS_APPROVED
    assert closest_of(lowest, plans) == ((1, 0, 0), (2, 2, 0))


@pytest.mark.parametrize(
    "changed",
    [limit(550, firm=False), limit(650, firm=False), limit(600, firm=True)],
    ids=["lowered", "raised", "made firm"],
)
def test_a_limit_changed_since_the_approval_is_held(changed):
    found = closest_of(trip(*ROUND, budgets=[budget(at_most=changed)]), passed=[broken(600)])
    assert found == closest_of(trip(*ROUND, budgets=[budget(at_most=changed)])) != AS_APPROVED


def test_a_firm_limit_is_held_though_it_is_named_among_the_limits_not_held():
    asked = trip(*ROUND, budgets=[budget(at_most=limit(600))])
    named = {(coverage(asked.budgets[0].covers), "at_most")}
    found = answer(asked, APPROVED_PLANS, earlier=APPROVED, not_held=named).closest
    assert found.past == 0 and found.total <= 600


def test_of_two_soft_limits_the_one_not_passed_at_the_approval_is_held():
    """A liking of 350 on the stays came since: the hotel approved is taken at its other rate, and
    630 in all passes the liking of 600 as the option approved did."""
    hotel = budget("stay", at_most=limit(350, firm=False))
    asked = trip(*ROUND, budgets=[LIKING, hotel])
    assert closest_of(asked, passed=[broken(600)]) == ((1, 0, 0), (2, 0, 1))
    assert closest_of(asked) == ((1, 0, 1), (2, 0, 1))
    assert closest_of(asked, passed=[broken(600), broken(350, "stay")]) == AS_APPROVED


def test_an_item_added_does_not_change_the_budget():
    asked = trip(*ROUND, stay(3, [P(DAVID)], 20, 22), budgets=[LIKING])
    added = staying("Baixa", (90, "FLEXIBLE"), (80, "SAVER"), days=(20, 22))
    plans = {**APPROVED_PLANS, 3: [added]}
    assert closest_of(asked, plans, passed=[broken(600)]) == (*AS_APPROVED, (3, 0, 1))


# --- the marks of planning, counted on the items held to them

LATE = "a flight home after noon"  # broken by the flights approved, once it is asked for
# The option approved is 1-01a and 2-01a, 700 in all; 1-02 keeps the flight out alone, at 380.
MARKED_PLANS = {
    1: [
        breaking(APPROVED_PLANS[1][0], LATE),
        flying("401 502", (380, *RETURN), (350, *SAVER)),
        flying("501 502", (250, *RETURN)),
    ],
    2: APPROVED_PLANS[2],
}


def test_an_item_held_to_marks_takes_a_fare_with_none_though_it_keeps_less():
    """The flight out stays, since the marks come before what is kept and leave its order as it
    is. Within a liking of 750 the flights with no mark fit with the hotel approved on its other
    rate alone, and the terms of one item are given up, no more."""
    assert closest_of(trip(*ROUND), MARKED_PLANS, held={1}) == ((1, 1, 0), (2, 0, 0))
    within = trip(*ROUND, budgets=[budget(at_most=limit(750, firm=False))])
    assert closest_of(within, MARKED_PLANS, held={1}) == ((1, 1, 0), (2, 0, 1))


def test_an_item_not_held_keeps_its_pick_whatever_its_marks():
    assert closest_of(trip(*ROUND), MARKED_PLANS) == AS_APPROVED
    assert closest_of(trip(*ROUND), MARKED_PLANS, held={2}) == AS_APPROVED


def test_the_marks_of_a_fare_count_with_those_of_its_alternative_and_the_fewest_come_first():
    """The fare approved breaks one liking alone and its flights another: two in all. The other
    fare of the flights breaks one, and so do the other flights, which keep less."""
    plans = {
        1: [
            breaking(breaking(APPROVED_PLANS[1][0], LATE), "a refund", fare=0),
            breaking(APPROVED_PLANS[1][1], "a direct flight"),
        ],
        2: APPROVED_PLANS[2],
    }
    assert closest_of(trip(*ROUND), plans, held={1}) == ((1, 0, 1), (2, 0, 0))


def test_an_item_held_with_every_fare_marked_alike_decides_nothing():
    plans = {**MARKED_PLANS, 1: [breaking(each, LATE) for each in MARKED_PLANS[1]]}
    assert closest_of(trip(*ROUND), plans, held={1}) == AS_APPROVED


def test_an_item_held_with_no_fare_free_of_marks_leaves_the_others_answered():
    plans = {**MARKED_PLANS, 2: [breaking(each, "a pool") for each in MARKED_PLANS[2]]}
    assert closest_of(trip(*ROUND), plans, held={1, 2}) == ((1, 1, 0), (2, 0, 0))


def test_no_soft_limit_passed_comes_before_the_fewest_marks():
    """The flights with no mark cost 350 at least, with a hotel at 150: a liking of 400 is out of
    their reach, and is met by the flights approved on their other fare."""
    plans = {1: MARKED_PLANS[1][:2], 2: MARKED_PLANS[2]}
    within = trip(*ROUND, budgets=[budget(at_most=limit(400, firm=False))])
    assert closest_of(within, plans, held={1}) == ((1, 0, 1), (2, 1, 1))


def test_the_marks_change_no_answer_but_the_closest():
    asked = trip(*ROUND)
    held = answer(asked, MARKED_PLANS, earlier=APPROVED, held_to_marks={1, 2})
    plain = answer(asked, MARKED_PLANS, earlier=APPROVED)
    assert held.closest != plain.closest
    assert replace(held, closest=None) == replace(plain, closest=None)


def test_no_build_is_made_twice_where_no_soft_limit_is_left_to_hold(monkeypatch):
    made = []
    build = combinations._Trip.build

    def counted(self, deadline, *, closest=False, **asked):
        made.append(closest)
        return build(self, deadline, closest=closest, **asked)

    monkeypatch.setattr(combinations._Trip, "build", counted)
    out_of_reach = trip(*ROUND, budgets=[budget(at_most=limit(10, firm=False))])
    for passed, builds in (([], 2), ([broken(10)], 1)):
        made.clear()
        not_held = passed_and_unchanged(out_of_reach, passed)
        answer(out_of_reach, APPROVED_PLANS, earlier=APPROVED, not_held=not_held)
        assert made.count(True) == builds


@pytest.mark.parametrize("seeds", [range(500), range(500, 1000)])
def test_the_closest_combination_equals_a_brute_force_listing_on_generated_trips(seeds):
    """1,000 seeds with windows and 1,000 without: 2,000 trips in all, of flights, hotels and terms
    alike at times, on the days approved and on others, and of soft limits passed at the approval,
    each with dates or rooms changed since the approval and with none, and of likings broken,
    counted on the items held to them. The other answers stay as they are without the earlier
    picks."""
    seen: Counter = Counter()
    wrong: list = []
    for seed in seeds:
        for windows in (False, True):
            requirements, plans, earlier, passed, held = generated.approved_case(seed, windows)
            not_held = passed_and_unchanged(requirements, passed)
            every = brute_force.listing(requirements, plans)
            expected = {}
            for on_any_days in (False, True):
                found = answer(
                    requirements,
                    plans,
                    earlier=earlier,
                    on_any_days=on_any_days,
                    not_held=not_held,
                    held_to_marks=held,
                    limits=None,
                )
                expected[on_any_days] = brute_force.closest(
                    requirements, plans, earlier, every, passed, on_any_days, held
                )
                if not brute_force.same(found.closest, expected[on_any_days]):
                    wrong.append((seed, windows, on_any_days, "closest"))
            if replace(found, closest=None) != answer(requirements, plans, limits=None):
                wrong.append((seed, windows, "another answer"))
            seen["found"] += found.closest is not None
            seen["not the cheapest"] += found.closest not in (None, found.cheapest)
            soft = any(
                end and not end.firm
                for b in requirements.budgets
                for end in (b.at_most, b.at_least)
            )
            seen["beside a soft limit"] += soft and found.closest is not None
            if expected[True] is None:
                continue
            seen["decided by the change of dates or rooms"] += expected[True] != expected[False]
            seen["a ticket kept in part"] += brute_force.kept_in_part(
                plans, earlier, expected[False]
            )
            for kind in brute_force.moved(plans, earlier, expected[True]):
                seen[f"{kind} kept on other days or with other rooms"] += 1
            every_limit_held = brute_force.closest(
                requirements, plans, earlier, every, on_any_days=True, held=held
            )
            seen["decided by a limit not held"] += every_limit_held != expected[True]
            no_item_held = brute_force.closest(requirements, plans, earlier, every, passed, True)
            seen["decided by the likings broken"] += no_item_held != expected[True]
            seen["no item held"] += not held
    print(f"\n{dict(sorted(seen.items()))}")
    assert wrong == []
    # each case is generated often enough to be tested (of 1,000 trips)
    assert seen["found"] >= 500 and seen["not the cheapest"] >= 400
    assert seen["beside a soft limit"] >= 200
    for kind in ("flights", "stay"):
        assert seen[f"{kind} kept on other days or with other rooms"] >= 100
    assert seen["a ticket kept in part"] >= 100
    assert seen["decided by a limit not held"] >= 30
    assert seen["decided by the change of dates or rooms"] >= 80
    assert seen["decided by the likings broken"] >= 150 and seen["no item held"] >= 300


def _soft(requirements):
    budgets = [
        b.model_copy(
            update={
                end: getattr(b, end).model_copy(update={"firm": False})
                for end in ("at_most", "at_least")
                if getattr(b, end) is not None
            }
        )
        for b in requirements.budgets
    ]
    return requirements.model_copy(update={"budgets": budgets})


def _tally(seen: Counter, requirements, plans) -> None:
    seen["trips"] += 1
    seen[f"items={len(requirements.items)}"] += 1
    seen["fares of two to four"] += all(
        2 <= len(alt.fares) <= 4 for alts in plans.values() for alt in alts
    )
    for b in requirements.budgets:
        covered = [
            item.item
            for item in requirements.items
            if b.covers.kind == "everything"
            or (b.covers.kind == "kinds" and item.wanted.kind in b.covers.kinds)
            or (b.covers.kind == "items" and item.item in b.covers.items)
        ]
        for end in ("at_most", "at_least"):
            limit_ = getattr(b, end)
            if limit_ is not None:
                seen[f"{end} {'firm' if limit_.firm else 'soft'}"] += 1
        if b.at_least is not None and b.at_least.firm:
            seen["firm lowest on one item" if len(covered) == 1 else "firm lowest on several"] += 1
            if any(
                other is not b
                and other.at_most is not None
                and other.at_most.firm
                and set(covered) & set(_covered(other, requirements))
                for other in requirements.budgets
            ):
                seen["firm lowest beside an overlapping firm highest"] += 1


def _covered(b, requirements) -> list[int]:
    return [
        item.item
        for item in requirements.items
        if b.covers.kind == "everything"
        or (b.covers.kind == "kinds" and item.wanted.kind in b.covers.kinds)
        or (b.covers.kind == "items" and item.item in b.covers.items)
    ]


# The limits of the build.


def thirteen_items(window: int, alternatives: int, fares: int, flights_first: bool = False):
    """Anna and David: their own outbound flights, five shared stays joined by four shared
    hops, their own return flights; prices to the cent and minutes to the minute, so that
    ties are rare."""
    rng = random.Random(7)
    both = [P(ANNA), P(DAVID)]
    shapes = [("flights", [P(ANNA)], [0]), ("flights", [P(DAVID)], [0])]
    day = 0
    for n in range(5):
        shapes.append(("stay", both, (day, day + 3)))
        day += 3
        if n < 4:
            shapes.append(("flights", both, [day]))
    shapes += [("flights", [P(ANNA)], [day]), ("flights", [P(DAVID)], [day])]
    if flights_first:
        shapes = [s for s in shapes if s[0] == "flights"] + [s for s in shapes if s[0] == "stay"]
    items, plans = [], {}
    for number, (kind, parties, days) in enumerate(shapes, 1):
        if kind == "flights":
            items.append(flights(number, parties, *(J(10 + x, window, window) for x in days)))
            plans[number] = [
                flown(
                    [d(10 + x + rng.randint(-window, window)) for x in days],
                    [Decimal(rng.randrange(10000, 60000)) / 100 for _ in range(fares)],
                    [rng.randrange(60, 900) for _ in days],
                )
                for _ in range(alternatives)
            ]
        else:
            items.append(stay(number, parties, 10 + days[0], 10 + days[1]))
            plans[number] = []
    requirements = trip(
        *items,
        budgets=[budget(at_most=limit(10**6)), budget("stay", at_most=limit(10**6))],
    )
    found = links(requirements)
    for item in requirements.items:
        if item.wanted.kind == "stay":
            planned = planned_days(requirements, found, item.item)
            ins = _between(planned.earliest_check_in, planned.latest_check_in)
            outs = _between(planned.earliest_check_out, planned.latest_check_out)
            plans[item.item] = [
                stayed(
                    rng.choice(ins),
                    rng.choice(outs),
                    [Decimal(rng.randrange(8000, 30000)) / 100 for _ in range(fares)],
                )
                for _ in range(alternatives)
            ]
    return requirements, plans


def _between(first: date, last: date) -> list[date]:
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


@pytest.mark.parametrize("window", [0, 1, 3])
def test_thirteen_items_of_ten_alternatives_are_answered_within_a_second(window):
    requirements, plans = thirteen_items(window, alternatives=10, fares=2)
    started = time.perf_counter()
    found = answer(requirements, plans)
    seconds = time.perf_counter() - started
    print(f"\nthirteen items of ten alternatives of two fares, window {window}: {seconds:.3f} s")
    assert seconds < 1.0
    assert found.in_full


@pytest.mark.parametrize("window", [0, 1])  # no combination of the trip of three is valid
def test_the_closest_combination_of_thirteen_items_is_found_within_the_same_second(window):
    """The picks approved earlier are dear ones, a soft limit covers the whole trip, and every
    item is held to marks found on some of its fares."""
    requirements, plans = thirteen_items(window, alternatives=10, fares=2)
    plans = generated.marked(random.Random(7), generated.varied(random.Random(7), plans))
    liking = budget("flights", at_most=limit(2000, firm=False))
    requirements = requirements.model_copy(update={"budgets": [*requirements.budgets, liking]})
    fastest = answer(requirements, plans).fastest
    earlier = approved(plans, *picks(fastest))
    started = time.perf_counter()
    found = answer(requirements, plans, earlier=earlier, on_any_days=True, held_to_marks=set(plans))
    seconds = time.perf_counter() - started
    print(f"\nthirteen items with an option approved earlier, window {window}: {seconds:.3f} s")
    assert found.closest is not None and seconds < 1.0


def test_past_a_limit_the_closest_combination_comes_from_the_request_alone_too():
    requirements, plans = thirteen_items(0, alternatives=10, fares=2)
    plans = generated.varied(random.Random(7), plans)
    broken = [3, 2, 1, *[3] * 7]  # the likings broken by each alternative of the second item
    marked = [breaking(each, *["a"] * n) for each, n in zip(plans[2], broken, strict=True)]
    plans = {**plans, 2: marked}
    earlier = approved(plans, *((number, 1, 0) for number in plans))
    shown = {number: {(0, 0), (2, 0), (2, 1)} for number in plans}
    found = answered(
        requirements,
        plans,
        earlier=earlier,
        held_to_marks={2},
        fallback=lambda: shown,
        limits=Limits(partials=50),
    )
    assert not found.in_full
    alone = answer(
        requirements, plans, among=shown, earlier=earlier, held_to_marks={2}, limits=None
    ).closest
    assert found.closest == alone and alone is not None
    assert alone.choices[1].alternative == 2  # the fewest marks of the fares shown
    assert all((c.alternative, c.fare) in shown[c.item] for c in alone.choices)


def test_a_closest_combination_past_a_limit_is_left_out_and_takes_no_other_answer_away(caplog):
    # Five likings with both ends, each on one item and the last: held as firm, they leave no
    # partial to drop, and without them the other answers keep a few partials.
    items = [flights(n, [P(ANNA)], J(n)) for n in range(1, 7)]
    ends = {"at_least": limit(0, firm=False), "at_most": limit(10**6, firm=False)}
    requirements = trip(*items, budgets=[budget([n, 6], **ends) for n in range(1, 6)])
    plans = {n: [flown([d(n)], [n + a]) for a in range(10)] for n in range(1, 7)}
    earlier = approved(plans, *((n, 1, 0) for n in plans))
    within = Limits(partials=1000)
    found = answer(requirements, plans, earlier=earlier, limits=within)
    assert found == answer(requirements, plans, limits=within) and found.valid
    assert "the combination closest to the option approved earlier is left out" in caplog.text
    assert answer(requirements, plans, earlier=earlier, limits=None).closest is not None


def test_the_limits_of_the_build_are_200000_partials_and_two_seconds():
    assert (PARTIALS, SECONDS) == (200_000, 2.0)
    assert (LIMITS.partials, LIMITS.seconds, LIMITS.clock) == (200_000, 2.0, time.monotonic)


def test_a_build_keeping_more_than_200000_partials_stops():
    # Six flights items of twenty fares, and five budgets with both ends firm, each covering
    # one item and the last: every partial differs on the subtotal of an open budget with both
    # ends firm, so none is dropped, and the fifth item would make 3,200,000.
    items = [flights(n, [P(ANNA)], J(n)) for n in range(1, 7)]
    budgets = [budget([n, 6], at_least=limit(0), at_most=limit(10**6)) for n in range(1, 6)]
    requirements = trip(*items, budgets=budgets)
    plans = {
        n: [flown([d(n)], [n + a * 20 + f for f in range(2)]) for a in range(10)]
        for n in range(1, 7)
    }
    started = time.perf_counter()
    with pytest.raises(TooLarge, match="200000 partial combinations"):
        answer(requirements, plans, limits=Limits(seconds=600))
    print(f"\nstopped past 200,000 partials in {time.perf_counter() - started:.2f} s")


def test_a_build_past_two_seconds_stops_by_the_clock():
    requirements, plans = thirteen_items(1, alternatives=10, fares=2)
    readings = iter([0.0, 1.0, 1.9, 2.1])

    def clock() -> float:
        return next(readings, 99.0)

    with pytest.raises(TooLarge, match="2.0 seconds"):
        answer(requirements, plans, limits=Limits(clock=clock))
    assert answer(requirements, plans, limits=Limits(clock=lambda: 0.0)).valid


def test_the_answers_are_computed_on_the_places_named_and_in_full_within_the_limits():
    requirements = trip(*OUT_AND_STAY)
    plans = {1: [flown([d(10)], [100, 90])], 2: [stayed(d(10), d(12), [100])]}
    found = answered(requirements, plans, among={1: {(0, 0)}, 2: {(0, 0)}}, fallback=dict)
    assert picks(found.cheapest) == ((1, 0, 0), (2, 0, 0)) and found.in_full


def test_past_a_limit_the_answers_come_from_the_alternatives_of_the_request_alone():
    requirements, plans = thirteen_items(1, alternatives=10, fares=2)
    shown = {number: {(0, 0)} for number in plans}  # one fare an item, as if cut
    found = answered(requirements, plans, fallback=lambda: shown, limits=Limits(partials=50))
    assert not found.in_full
    alone = answer(requirements, plans, among=shown, limits=None)
    assert found == replace(alone, in_full=False)
    for combination in (found.cheapest, found.fastest, found.nearest):
        if combination is not None:
            assert all((c.alternative, c.fare) in shown[c.item] for c in combination.choices)


def test_past_the_time_limit_the_fallback_runs_with_a_fresh_deadline():
    requirements, plans = thirteen_items(1, alternatives=10, fares=2)
    shown = {number: {(0, 0)} for number in plans}
    readings = iter([0.0, 5.0])  # the first computation stops; the clock then stands at 5.0
    found = answered(
        requirements,
        plans,
        fallback=lambda: shown,
        limits=Limits(clock=lambda: next(readings, 5.0)),
    )
    assert found == replace(answer(requirements, plans, among=shown, limits=None), in_full=False)


def test_when_the_fallback_keeps_too_many_partials_too_code_computes_no_combination():
    requirements, plans = thirteen_items(1, alternatives=10, fares=2)
    shown = {number: {(a, f) for a in range(5) for f in range(2)} for number in plans}
    asked = []

    def fallback():
        asked.append(True)
        return shown

    found = answered(requirements, plans, fallback=fallback, limits=Limits(partials=10))
    assert asked == [True] and found is None


def test_when_the_fallback_passes_two_seconds_too_code_computes_no_combination():
    requirements, plans = thirteen_items(1, alternatives=10, fares=2)
    shown = {number: {(0, 0)} for number in plans}
    ticking = iter(range(0, 10**6, 5))  # five seconds between two readings of the clock
    found = answered(
        requirements, plans, fallback=lambda: shown, limits=Limits(clock=lambda: next(ticking))
    )
    assert found is None


def stays_only(firm, seed: int = 1):
    """Six stays of fifty alternatives of four fares, prices to the cent, and one budget on
    the whole trip with firm ends: no partial is dropped for another of a different total."""
    rng = random.Random(seed)
    items = [stay(n, [P(ANNA)], 10 + 3 * n, 12 + 3 * n) for n in range(1, 7)]
    plans = {
        n: [
            stayed(
                d(10 + 3 * n),
                d(12 + 3 * n),
                [Decimal(rng.randrange(10000, 90000)) / 100 for _ in range(4)],
            )
            for _ in range(50)
        ]
        for n in range(1, 7)
    }
    return trip(*items, budgets=[budget(**firm)]), plans


@pytest.mark.parametrize(
    "firm",
    [{"at_least": limit(1000)}, {"at_least": limit(1000), "at_most": limit(3000)}],
    ids=["a firm lowest total on everything", "a firm range on everything"],
)
def test_a_trip_defeating_the_pruning_is_stopped_within_the_limits_fallback_included(firm):
    requirements, plans = stays_only(firm)
    shown = {number: {(a, f) for a in range(25) for f in range(4)} for number in plans}
    started = time.perf_counter()
    found = answered(requirements, plans, fallback=lambda: shown)
    seconds = time.perf_counter() - started
    said = "none computed" if found is None else f"in_full={found.in_full}"
    print(f"\n{firm}: {said} in {seconds:.2f} s")
    assert seconds < 2 * (SECONDS + 0.1) + 0.5  # two computations, each within its limit


def test_a_choice_names_the_places_of_its_alternative_and_fare_from_0():
    t = trip(*OUT_AND_STAY)
    plans = {1: [flown([d(10)], [300, 100])], 2: [stayed(d(10), d(12), [100])]}
    assert answer(t, plans).cheapest.choices == (Choice(1, 0, 1), Choice(2, 0, 0))
