"""The answers of code about combinations, against a brute-force listing of them all:
by hand on small trips, on six trips with no combination valid for the firm limits, and on
6,000 generated trips; and the limits of the build."""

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
from booking_agent.requirements import suggestions
from booking_agent.timeline import links, planned_days
from conftest import (
    ANNA,
    DAVID,
    J,
    P,
    budget,
    d,
    flights,
    flown,
    limit,
    stay,
    stayed,
    trip,
)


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
