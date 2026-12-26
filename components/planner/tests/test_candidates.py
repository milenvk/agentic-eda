"""Unit tests for the flights specialist's candidates: every way of covering the journeys with
tickets, built from every offer, checked for price, bounded, and grouped into rows."""

import ast
import itertools
import random
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

from conftest import GONE, flight_offer, itinerary

import pytest

from planner import candidates
from planner.candidates import (
    bound,
    build,
    cheaper,
    count,
    groups,
    legs_of,
    rows_of,
    splits,
    timed,
)
from travel_agency.events import planning

OUT_DAY = datetime(2027, 5, 10, tzinfo=UTC)
BACK_DAY = datetime(2027, 5, 17, tzinfo=UTC)


def out(name="1K", airline="KZ", hour=8, hours=3, stops=0, day=OUT_DAY):
    return itinerary(airline, name, "LON", "LIS", day + timedelta(hours=hour), hours, stops)


def back(name="2K", airline="KZ", hour=10, hours=3, stops=0, day=BACK_DAY):
    return itinerary(airline, name, "LIS", "LON", day + timedelta(hours=hour), hours, stops)


def one_way(offer_id, flown, price, fare="BASIC", airline="KZ"):
    return flight_offer(offer_id, airline, fare, price, flown)


def a_return(offer_id, flown_out, flown_back, price, fare="BASIC", airline="KZ"):
    return flight_offer(offer_id, airline, fare, price, flown_out, flown_back)


def by_group(one_ways, returns=()):
    """The offers by group: one-way tickets per journey, and returns covering every journey."""
    found = {(k,): [legs_of(offer, (k,)) for offer in offers] for k, offers in enumerate(one_ways)}
    every = tuple(range(len(one_ways)))
    if len(one_ways) > 1:
        found[every] = [legs_of(offer, every) for offer in returns]
    return found


def built(one_ways, returns=()):
    """Candidates from one-way offers per journey and return offers, by the Planner's splits,
    with the price check."""
    return cheaper(build(splits(len(one_ways)), by_group(one_ways, returns)))


# The splits: every way of dividing the journeys into tickets


def test_the_splits_are_every_partition_of_the_journeys_one_ticket_first_and_every_journey_apart_last():
    assert splits(1) == [((0,),)]
    assert splits(2) == [((0, 1),), ((0,), (1,))]
    three = splits(3)
    assert three[0] == ((0, 1, 2),) and three[-1] == ((0,), (1,), (2,))
    assert set(three) == {
        ((0, 1, 2),),
        ((0, 1), (2,)),
        ((0, 2), (1,)),
        ((0,), (1, 2)),
        ((0,), (1,), (2,)),
    }
    assert len(three) == 5
    four = splits(4)
    assert len(four) == 15 and len(set(four)) == 15
    assert four[0] == ((0, 1, 2, 3),) and four[-1] == ((0,), (1,), (2,), (3,))
    assert ((0, 3), (1, 2)) in four and ((0, 2), (1, 3)) in four and ((0, 3), (1,), (2,)) in four
    for split in four:  # each journey once; each group in travel order; groups by first journey
        assert sorted(k for group in split for k in group) == [0, 1, 2, 3]
        assert all(list(group) == sorted(group) for group in split)
        assert [group[0] for group in split] == sorted(group[0] for group in split)
    assert len(groups(four)) == 15  # every group of journeys, each once: 4 one-way, 11 of several


def test_the_most_journeys_split_every_way_is_the_planning_contracts():
    """The name is imported from the planning contract, and no name assigned in the module begins
    `MOST_JOURNEYS`."""
    tree = ast.parse(Path(candidates.__file__).read_text())
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "travel_agency.events.planning"
        for alias in node.names
    }
    assigned = {
        node.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)
    }

    assert "MOST_JOURNEYS" in imported
    assert not {name for name in assigned if name.startswith("MOST_JOURNEYS")}
    assert candidates.MOST_JOURNEYS == planning.MOST_JOURNEYS == 5


def test_up_to_five_journeys_every_way_of_splitting_and_past_five_the_two_plain_ways_only():
    assert len(splits(5)) == 52
    assert splits(6) == [((0, 1, 2, 3, 4, 5),), ((0,), (1,), (2,), (3,), (4,), (5,))]
    assert groups(splits(9)) == [tuple(range(9))] + [(k,) for k in range(9)]


# A return as sold, and the price check


def test_a_return_cheaper_than_its_own_one_way_tickets_is_one_candidate_of_one_ticket():
    result = built(
        [[one_way("o", out(), 300)], [one_way("b", back(), 300)]],
        [a_return("r", out(), back(), 480)],
    )

    (candidate,) = result.candidates
    assert candidate.tickets == 1 and candidate.ids == ("r",) and candidate.total == 48_000
    # every journey, the return's offer
    assert [leg.offer.offer_id for leg in candidate.legs] == ["r", "r"]
    assert result.price_check == Counter({"cheaper: 1 ticket": 1})


def test_one_way_tickets_cheaper_than_the_return_of_the_same_flights_and_fares_win():
    result = built(
        [[one_way("o", out(), 200)], [one_way("b", back(), 200)]],
        [a_return("r", out(), back(), 480)],
    )

    (candidate,) = result.candidates
    assert candidate.tickets == 2 and candidate.ids == ("o", "b") and candidate.total == 40_000
    assert result.price_check == Counter({"cheaper: 2 tickets": 1})


def test_at_an_equal_price_the_single_ticket_is_kept():
    one_ways = [[one_way("o", out(), 240)], [one_way("b", back(), 240)]]
    returns = [a_return("r", out(), back(), 480)]
    result = built(one_ways, returns)

    (candidate,) = result.candidates
    assert candidate.ids == ("r",)
    assert result.price_check == Counter({"equal: 1 ticket": 1})
    # whichever way of buying is checked first
    two_first = sorted(build(splits(2), by_group(one_ways, returns)), key=lambda c: -c.tickets)
    assert [c.ids for c in cheaper(two_first).candidates] == [("r",)]


def test_every_way_of_buying_the_same_flights_is_built_and_compared_only_by_the_price_check():
    found = by_group(
        [[one_way("o", out(), 200)], [one_way("b", back(), 200)]],
        [a_return("r", out(), back(), 480)],
    )

    every = build(splits(2), found)

    assert sorted(t.ids for t in every) == [("o", "b"), ("r",)]  # the dearer return kept by `build`
    assert [t.ids for t in cheaper(every).candidates] == [("o", "b")]
    assert [t.ids for t in cheaper([t for t in every if t.tickets == 1]).candidates] == [("r",)]


def test_a_return_and_one_way_tickets_of_other_flights_or_fares_are_never_compared():
    result = built(
        [
            [one_way("o", out(), 100), one_way("of", out(), 150, fare="FLEX")],
            [one_way("b", back(), 100)],
        ],
        [
            a_return("r", out(), back(name="9K"), 480),
            a_return("rf", out(), back(), 600, fare="FLEX"),
        ],
    )

    assert sorted(t.ids for t in result.candidates) == [("o", "b"), ("of", "b"), ("r",), ("rf",)]
    assert result.price_check == Counter()


# Three journeys: five ways of buying the same flights


def third(name="3K", hour=9, day=BACK_DAY + timedelta(days=3)):
    return itinerary("KZ", name, "LON", "MAD", day + timedelta(hours=hour), 2)


def three_ways(whole, return_first_and_third, one_ways):
    """The same flights on three journeys, sold as one ticket of three journeys, as a return
    covering the first and the third with a one-way ticket between, and as three one-way
    tickets, each at the price given."""
    return {
        (0,): [legs_of(one_way("o1", out(), one_ways[0]), (0,))],
        (1,): [legs_of(one_way("o2", back(), one_ways[1]), (1,))],
        (2,): [legs_of(one_way("o3", third(), one_ways[2]), (2,))],
        (0, 1, 2): [
            legs_of(flight_offer("m", "KZ", "BASIC", whole, out(), back(), third()), (0, 1, 2))
        ],
        (0, 2): [
            legs_of(
                flight_offer("r13", "KZ", "BASIC", return_first_and_third, out(), third()), (0, 2)
            )
        ],
    }


@pytest.mark.parametrize(
    "whole, around, one_ways, kept, outcomes",
    [
        # 450 below 500 and 550
        (500, 300, (200, 150, 200), ("r13", "o2"), {"cheaper: 2 tickets": 2}),
        (420, 300, (200, 150, 200), ("m",), {"cheaper: 1 ticket": 2}),  # 420 below 450 and 550
        # 490 against 490 of 3 tickets
        (
            500,
            340,
            (200, 150, 140),
            ("r13", "o2"),
            {"cheaper: 2 tickets": 1, "equal: 2 tickets": 1},
        ),
        # 450 equal: the fewer tickets
        (450, 300, (200, 150, 200), ("m",), {"equal: 1 ticket": 1, "cheaper: 1 ticket": 1}),
    ],
    ids=[
        "a return with a one-way ticket between",
        "one ticket of three journeys",
        "equal: fewer tickets",
        "equal: one ticket",
    ],
)
def test_the_price_check_keeps_the_cheapest_of_three_ways_of_buying_the_same_flights_and_at_an_equal_price_the_fewest_tickets(
    whole, around, one_ways, kept, outcomes
):
    every = build(splits(3), three_ways(whole, around, one_ways))
    # three ways built, none assumed dearer
    assert sorted(len(c.offers) for c in every) == [1, 2, 3]

    result = cheaper(every)

    (candidate,) = result.candidates
    assert candidate.ids == kept
    assert result.price_check == Counter(outcomes)


# Every combination of tickets, each journey after the one before lands


def test_every_combination_of_one_way_tickets_is_built_across_airlines_and_fares():
    outs = [
        one_way("o1", out(), 100),
        one_way("o2", out(), 130, fare="FLEX"),
        one_way("o3", out("1L", "LC"), 90, airline="LC"),
    ]
    backs = [one_way("b1", back(), 100), one_way("b2", back("2L", "LC"), 80, airline="LC")]

    result = built([outs, backs])

    assert len(result.candidates) == count(((0,), (1,)), timed(by_group([outs, backs]))) == 6
    mixed = next(t for t in result.candidates if t.ids == ("o2", "b2"))
    assert (mixed.tickets, mixed.fares, mixed.total) == (2, ("FLEX", "BASIC"), 21_000)
    assert [leg.airline for leg in mixed.legs] == ["KZ", "LC"]


def test_a_journey_departing_before_the_one_before_it_lands_makes_no_candidate():
    outs = [one_way("o", out(hour=8, hours=3), 100)]
    backs = [
        one_way("early", back(day=OUT_DAY, hour=10), 100),
        one_way("late", back(day=OUT_DAY, hour=15), 100),
    ]

    result = built(
        [outs, backs], [a_return("bad", out(hour=8, hours=3), back(day=OUT_DAY, hour=10), 150)]
    )

    assert [t.ids for t in result.candidates] == [("o", "late")]  # out lands at 11:00


def test_two_journeys_line_up_only_with_three_hours_between_on_one_ticket_or_on_two():
    """Out lands at 11:00: a journey departing at 13:59 is too soon, one at 14:00 lines up,
    whether it is a one-way ticket or the second journey of a return."""
    assert candidates.SHORTEST_STOPOVER == 180
    outs = [one_way("o", out(hour=8, hours=3), 100)]
    in_time = back("2B", day=OUT_DAY, hour=14, hours=1)
    too_soon = itinerary("KZ", "1B", "LIS", "LON", OUT_DAY + timedelta(hours=13, minutes=59), 1)
    backs = [one_way("soon", too_soon, 100), one_way("in time", in_time, 100)]
    returns = [
        a_return("r soon", out(hour=8, hours=3), too_soon, 150),
        a_return("r in time", out(hour=8, hours=3), in_time, 150),
    ]
    found = by_group([outs, backs], returns)

    every = build(splits(2), found)

    assert sorted(t.ids for t in every) == [("o", "in time"), ("r in time",)]
    assert sum(count(split, timed(found)) for split in splits(2)) == 2
    assert not candidates.lines_up(legs_of(returns[0], (0, 1))) and candidates.lines_up(
        legs_of(returns[1], (0, 1))
    )


def test_a_ticket_between_the_journeys_of_another_keeps_three_hours_on_both_sides():
    first = out(hour=8, hours=3)  # lands 11:00
    third = itinerary("KZ", "3K", "LON", "MAD", OUT_DAY + timedelta(hours=20), 2)  # departs 20:00
    around = legs_of(flight_offer("r13", "KZ", "BASIC", 300, first, third), (0, 2))
    between = [
        ("fits", 14, 3),  # 14:00 to 17:00: three hours on each side
        ("lands late", 14, 3.5),  # lands 17:30, under three hours before 20:00
        ("departs early", 13, 4),  # departs 13:00, two hours after 11:00
    ]
    found = {
        (0, 2): [around],
        (1,): [
            legs_of(
                one_way(
                    name,
                    itinerary("KZ", f"{n}B", "LIS", "LON", OUT_DAY + timedelta(hours=h), hours),
                    100,
                ),
                (1,),
            )
            for n, (name, h, hours) in enumerate(between, 1)
        ],
    }

    assert [t.ids for t in build([((0, 2), (1,))], found)] == [("r13", "fits")]
    assert count(((0, 2), (1,)), timed(found)) == 1


def test_a_candidate_of_three_journeys_may_be_three_one_way_tickets():
    legs = [
        [one_way("a", out(), 100)],
        [one_way("b", back(), 100)],
        [one_way("c", third(), 100)],
    ]

    (candidate,) = built(legs).candidates

    assert candidate.ids == ("a", "b", "c") and candidate.tickets == 3 and candidate.total == 30_000


def test_a_ticket_of_journeys_not_neighbours_lines_up_with_the_ticket_between_them():
    """A return covering the first and the third journey, and a one-way ticket between: the
    second must depart after the first lands and land before the third departs."""
    found = {
        (0, 2): [legs_of(flight_offer("r13", "KZ", "BASIC", 300, out(), third()), (0, 2))],
        (1,): [
            legs_of(one_way("between", back(), 100), (1,)),
            # before the first lands
            legs_of(one_way("too early", back(day=OUT_DAY, hour=9), 100), (1,)),
            # after the third departs
            legs_of(
                one_way("too late", back(day=BACK_DAY + timedelta(days=3), hour=20), 100), (1,)
            ),
        ],
    }

    (candidate,) = build([((0, 2), (1,))], found)

    assert candidate.ids == ("r13", "between") and candidate.split == ((0, 2), (1,))
    assert [leg.journey for leg in candidate.legs] == [0, 1, 2]
    assert [leg.offer.offer_id for leg in candidate.legs] == ["r13", "between", "r13"]
    assert count(((0, 2), (1,)), timed(found)) == 1


def test_two_returns_one_inside_the_other_make_a_candidate_of_two_tickets():
    fourth = itinerary("KZ", "4K", "MAD", "LON", BACK_DAY + timedelta(days=6, hours=9), 2)
    inner_out = itinerary("KZ", "5K", "LIS", "OPO", BACK_DAY + timedelta(hours=1), 1)
    inner_back = itinerary("KZ", "6K", "OPO", "LIS", BACK_DAY + timedelta(days=1, hours=1), 1)
    found = {
        (0, 3): [legs_of(flight_offer("outer", "KZ", "BASIC", 500, out(), fourth), (0, 3))],
        (1, 2): [legs_of(flight_offer("inner", "KZ", "BASIC", 150, inner_out, inner_back), (1, 2))],
    }

    (candidate,) = build([((0, 3), (1, 2))], found)

    assert (
        candidate.ids == ("outer", "inner") and candidate.tickets == 2 and candidate.total == 65_000
    )
    assert [leg.offer.offer_id for leg in candidate.legs] == ["outer", "inner", "inner", "outer"]


def test_the_count_of_every_split_equals_the_candidates_built():
    """The count lines the journeys up without building a candidate, groups neighbours or not.
    Every journey on one day, three flights each, an hour long: some choices do not line up."""
    flown = [
        [
            itinerary(
                "KZ", f"{k}{n}J", "AAA", "BBB", OUT_DAY + timedelta(hours=1 + 4 * k + 2 * n), 1
            )
            for n in range(3)
        ]
        for k in range(4)
    ]
    found = {
        group: [
            legs_of(
                flight_offer(
                    "-".join(i.segments[0].number for i in choice), "KZ", "BASIC", 100, *choice
                ),
                group,
            )
            for choice in itertools.product(*(flown[k] for k in group))
        ]
        for group in groups(splits(4))
    }
    stopover = timedelta(minutes=candidates.SHORTEST_STOPOVER)
    lining_up = sum(
        1
        for choice in itertools.product(*flown)
        if all(b.departs >= a.arrives + stopover for a, b in zip(choice, choice[1:]))
    )
    assert 0 < lining_up < 3**4

    for split in splits(4):
        assert count(split, timed(found)) == len(build([split], found)) == lining_up, split


def generated(chance: random.Random, journeys: int) -> dict:
    """Random offers of every group of the journeys: a few flights a journey, over two days, each
    sold in one fare or more, so that many offers share their times and many never line up."""

    def flown(k: int):
        starts = OUT_DAY + timedelta(hours=8 * k + chance.randrange(0, 30))
        return itinerary("KZ", f"{k}{chance.randrange(9)}G", "AAA", "BBB", starts, 2)

    timetable = [[flown(k) for _ in range(chance.randrange(1, 6))] for k in range(journeys)]
    return {
        group: [
            legs_of(flight_offer(f"{group}{n}{fare}", "KZ", fare, 100, *choice), group)
            for n in range(chance.randrange(0, 9))
            for choice in [[chance.choice(timetable[k]) for k in group]]
            for fare in ("BASIC", "FLEX")[: chance.randrange(1, 3)]
        ]
        for group in groups(splits(journeys))
    }


@pytest.mark.parametrize("journeys", [1, 2, 3, 4, 5])
def test_the_count_equals_the_candidates_built_and_with_a_most_stops_above_it(journeys):
    """On generated offers: the exact count without a most and at or below it, and above it a
    number above it too."""
    chance = random.Random(journeys)
    made = []
    for _ in range(30):
        found = generated(chance, journeys)
        for split in splits(journeys):
            exact = len(build([split], found))
            made.append(exact)
            assert count(split, timed(found)) == exact, split
            for most in {0, exact // 2, max(0, exact - 1), exact, exact + 1}:
                stopped = count(split, timed(found), most)
                assert stopped == exact if exact <= most else most < stopped <= exact, split
    assert max(made) > 3 and min(made) == 0


def test_a_count_with_a_most_goes_no_further_than_it_needs():
    """Three journeys of 40 one-way tickets each make 64,000 candidates; a count asked whether
    they are more than 100 stops at the first landings passing it."""
    days = [OUT_DAY, BACK_DAY, BACK_DAY + timedelta(days=3)]
    found = {
        (k,): [
            legs_of(one_way(f"{k}-{n}", out(f"{n}K", day=day + timedelta(minutes=n)), 100), (k,))
            for n in range(40)
        ]
        for k, day in enumerate(days)
    }
    apart = ((0,), (1,), (2,))

    assert count(apart, timed(found)) == 64_000
    assert 100 < count(apart, timed(found), 100) <= 2 * 1_600


# The facts of a leg, read by the schema


def test_a_legs_facts_are_read_from_its_offer():
    flown = out(hour=22, hours=4, stops=1)  # through HUB, landing after midnight
    (leg,) = legs_of(one_way("o", flown, 100, fare="FLEX"), (0,))

    assert (leg.journey, leg.airline, leg.fare, leg.stops) == (0, "KZ", "FLEX", 1)
    assert (leg.departure_minute, leg.arrival_minute, leg.days_later) == (22 * 60, 2 * 60, 1)
    assert (leg.minutes, leg.layover) == (240, 60)
    assert (leg.origin, leg.destination) == ("LON", "LIS")
    assert leg.flights == ("KZ1K 2027-05-10T22:00", "KZ91K 2027-05-11T00:30")


# The bound on candidates


def cheapest_first(group, offers):
    return sorted(offers, key=lambda legs: legs[0].offer.price.amount)


def test_above_the_bound_the_one_way_tickets_are_reduced_first_by_the_order_as_many_kept_as_fit(
    monkeypatch,
):
    monkeypatch.setattr(candidates, "MOST_CANDIDATES", 30)
    outs = [one_way(f"o{n}", out(f"{n}K", hour=n % 6), 100 + n) for n in range(10)]
    backs = [one_way(f"b{n}", back(f"{n}B", hour=n % 6), 100 + n) for n in range(3)]
    returns = [
        a_return(f"r{n}", out(f"{n}K", hour=n % 6), back(f"{n}B", hour=n % 6), 150)
        for n in range(4)
    ]
    found = by_group([outs, backs], returns)

    bounded = bound(splits(2), found, cheapest_first)
    reduced = bounded.offers

    # 10 by 3 one-way tickets, and 4 returns
    assert bounded.before == 34 and not bounded.groups_reduced
    # a return of every journey is one candidate: never reduced
    assert reduced[(0, 1)] == found[(0, 1)]
    # the best kept
    assert [legs[0].offer.offer_id for legs in reduced[(0,)]] == [f"o{n}" for n in range(8)]
    # As many as fit, on every journey: 8 by 3 and the 4 returns make 28, and one more one-way
    # ticket out would make 31.
    assert (len(reduced[(0,)]), len(reduced[(1,)])) == (8, 3)
    assert sum(count(split, timed(reduced)) for split in splits(2)) == 28
    one_more = {**reduced, (0,): found[(0,)][:9]}
    assert sum(count(split, timed(one_more)) for split in splits(2)) == 31


def test_where_one_way_tickets_alone_cannot_fit_the_tickets_of_the_groups_are_reduced_next(
    monkeypatch,
):
    """Three journeys: one one-way ticket a journey left still leaves the returns of two
    journeys making too many candidates, so those are reduced too, the best kept."""
    monkeypatch.setattr(candidates, "MOST_CANDIDATES", 40)
    days = [OUT_DAY, BACK_DAY, BACK_DAY + timedelta(days=3)]

    def on(k, n):
        return itinerary("KZ", f"{k}{n}F", "AAA", "BBB", days[k] + timedelta(hours=6 + n), 1)

    found = {
        (k,): [legs_of(one_way(f"o{k}{n}", on(k, n), 100 + n), (k,)) for n in range(5)]
        for k in range(3)
    }
    for group in [(0, 1), (0, 2), (1, 2)]:
        found[group] = [
            legs_of(
                flight_offer(
                    f"r{group}{a}{b}", "KZ", "BASIC", 150 + a + b, on(group[0], a), on(group[1], b)
                ),
                group,
            )
            for a in range(5)
            for b in range(5)
        ]
    found[(0, 1, 2)] = [
        legs_of(flight_offer("m", "KZ", "BASIC", 250, on(0, 0), on(1, 0), on(2, 0)), (0, 1, 2))
    ]

    bounded = bound(splits(3), found, cheapest_first)
    reduced = bounded.offers

    assert bounded.before == 1 + 3 * 25 * 5 + 5**3 and bounded.groups_reduced
    # the one-way tickets first, to the best one
    assert all(len(reduced[(k,)]) == 1 for k in range(3))
    assert sum(count(split, timed(reduced)) for split in splits(3)) <= 40
    assert reduced[(0, 1, 2)] == found[(0, 1, 2)]  # one ticket of every journey: never reduced
    for group in [(0, 1), (0, 2), (1, 2)]:
        kept = [legs[0].offer.offer_id for legs in reduced[group]]
        assert (
            kept
            == [legs[0].offer.offer_id for legs in cheapest_first(group, found[group])][: len(kept)]
        )
        assert 1 <= len(kept) < 25


def test_only_the_first_count_of_the_bound_is_exact_and_the_offers_kept_are_the_same(monkeypatch):
    """The plan's note tells the first count of each split; every later one asks only whether the
    bound is passed, and the offers kept are those of counts made whole."""
    chance = random.Random(7)
    monkeypatch.setattr(candidates, "MOST_CANDIDATES", 12)
    exactly, asked = candidates.count, []

    def stopping(split, offers, most=None):
        asked.append(most)
        return exactly(split, offers, most)

    reduced = 0
    for n in range(40):
        of, found = splits(1 + n % 4), generated(chance, 1 + n % 4)
        asked.clear()
        monkeypatch.setattr(candidates, "count", stopping)
        kept = bound(of, found, cheapest_first)
        monkeypatch.setattr(
            candidates, "count", lambda split, offers, most=None: exactly(split, offers)
        )
        assert kept == bound(of, found, cheapest_first)

        first, later = asked[: len(of)], asked[len(of) :]
        assert set(first) == {None} and all(0 <= most <= 12 for most in later)
        assert bool(later) == (kept.before is not None)
        reduced += kept.groups_reduced
    assert reduced


def test_under_the_bound_nothing_is_reduced():
    found = by_group([[one_way("o", out(), 100)]])

    bounded = bound(splits(1), found, lambda group, offers: offers)

    assert bounded.offers == found and bounded.before is None and not bounded.groups_reduced


def test_a_split_is_any_grouping_of_the_journeys_each_group_bought_as_one_ticket():
    found = {
        (0, 1): [legs_of(a_return("r", out(), back(), 300), (0, 1))],
        (2,): [legs_of(one_way("c", third(), 100), (2,))],
    }

    (candidate,) = build([((0, 1), (2,))], found)

    assert candidate.ids == ("r", "c") and candidate.tickets == 2 and candidate.total == 40_000
    assert [leg.journey for leg in candidate.legs] == [0, 1, 2]
    assert count(((0, 1), (2,)), timed(found)) == 1


# A wish naming the number of tickets


def test_where_a_wish_names_the_tickets_each_number_of_tickets_keeps_its_cheapest_and_is_a_row_of_its_own():
    found = by_group(
        [
            [one_way("o", out(), 200), one_way("of", out(), 300, fare="FLEX")],
            [one_way("b", back(), 200)],
        ],
        [a_return("r", out(), back(), 480), a_return("r2", out(), back(), 490)],
    )
    every = build(splits(2), found)

    assert sorted(t.ids for t in cheaper(every).candidates) == [("o", "b"), ("of", "b")]
    by_tickets = cheaper(every, by_tickets=True)
    # the cheaper return
    assert sorted(t.ids for t in by_tickets.candidates) == [("o", "b"), ("of", "b"), ("r",)]
    assert by_tickets.price_check == Counter({"cheaper: 1 ticket": 1})

    single, two = sorted(
        rows_of(by_tickets.candidates, by_tickets=True), key=lambda row: len(row.variants)
    )
    assert [t.ids for t in single.variants.values()] == [("r",)]
    assert [t.ids for t in two.variants.values()] == [("o", "b"), ("of", "b")]
    # with no such wish: one row of the same flights
    assert len(rows_of(by_tickets.candidates)) == 1


# Rows: one choice of flights with each of its fares


def test_a_row_is_one_choice_of_flights_with_every_fare_open_cheapest_first():
    result = built(
        [
            [one_way("ob", out(), 300), one_way("of", out(), 400, fare="FLEX")],
            [one_way("bb", back(), 300), one_way("bf", back(), 400, fare="FLEX")],
        ],
        [a_return("rb", out(), back(), 500), a_return("rf", out(), back(), 800, fare="FLEX")],
    )

    (row,) = rows_of(result.candidates)
    assert list(row.variants) == ["BASIC", "BASIC out, FLEX back", "FLEX out, BASIC back", "FLEX"]
    assert [t.ids for t in row.variants.values()] == [("rb",), ("ob", "bf"), ("of", "bb"), ("rf",)]


def test_rows_are_listed_by_day_then_departure():
    late = one_way("late", out("5K", hour=15), 100)
    early_next = one_way("next", out("6K", hour=6, day=OUT_DAY + timedelta(days=1)), 90)
    early = one_way("early", out("7K", hour=6), 120)

    listed = rows_of(built([[late, early_next, early]]).candidates)

    assert [row.choices()[0].ids for row in listed] == [("early",), ("late",), ("next",)]


def test_an_expired_offer_is_dropped_by_the_validator_before_any_candidate():
    stale = flight_offer("stale", "KZ", "BASIC", 100, out(), valid_until=GONE)
    fresh = one_way("fresh", out("3K"), 120)

    # build checks no expiry
    assert [t.ids for t in built([[stale, fresh]]).candidates] == [("stale",), ("fresh",)]
    assert candidates.valid([stale, fresh]) == [fresh]
