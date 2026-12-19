"""How a trip's journeys make its flights items, computed by the Front Desk's code
(`grouping.py`), and the budgets carried with them:

- every journey is in exactly one item, no item holds more journeys than the limit, and a group
  of n journeys is ceil(n / limit) items;
- an item's journeys are made by the same parties and stand in travel order, and with no group
  asked, two items not split share no set of parties;
- a group past the limit is cut where the stops are longest, and the earliest stops on equal
  sums; a group ending where it starts keeps its first and last journey in one item; the cut
  equals an exhaustive search over every set of cuts;
- the items are the same whatever the call's order of journeys on distinct days, and under a
  shift of every date;
- a group asked within the limit is one item, and one past it is split and marked;
- a group asked naming a place of no journey, a journey twice, no journey, or journeys of
  different parties is refused, and so is a new trip stating one journey twice (its route and
  day), whatever the parties of each; the call stages nothing;
- in a change, an item written keeps the number of the item in force holding most of its
  journeys, a replacement its own, and an item taking no number is added;
- a budget stated on a group covers every item written from it, together; a budget in force
  follows its journeys; a split or a join across a budget's items is refused unless the call
  leaves that budget's items whole, and a budget of an addition on items holding one is refused;
- over seeded trips and changes, no item composed is past the limit, and no two budgets cover the
  same items.

A test of a whole call composes it with the Front Desk's own functions on the trip of
`trips_read`, the parties Anna (1) and David (2); a test of the tool calls it in a turn.
"""

import collections
import itertools
import math
import random
from datetime import date, timedelta

import pytest
from facts import ANNA, DAVID, d, items
from front_desk import coverage, grouping, operations, sentences
from front_desk import requirements as composing
from front_desk.requirements import Refused
from pydantic import ValidationError
from scripted import call
from test_trip_tools import REQUESTED, a_turn, party, refused, staged
from travel_agency.events import planning
from travel_agency.events.booking import Participation, Party, TripItem, TripRequirements
from travel_agency.events.planning import FlightsWanted, OriginDestination
from trips_read import budget, limit, trip_read

TODAY = date(2027, 2, 1)
START = date(2027, 4, 1)  # the first day of a generated group
CODES = [a + b + "X" for a in "ABCDEFGH" for b in "ABCDEFGH"]  # city codes, each three letters
MOSTS = range(2, 7)  # the limits a property is checked for


def journey(origin: str, destination: str, day: int, parties=(ANNA,), place: int = 1):
    return grouping.Journey(origin, destination, START + timedelta(days=day), frozenset(parties),
                            place)  # fmt: skip


def chain(days: list[int], closed: bool = False, parties=(ANNA,)) -> list[grouping.Journey]:
    """Journeys on the days given, from city to city, the last ending at the first's origin where
    the group is `closed`; each place its index from 1."""
    cities = [CODES[n] for n in range(len(days) + 1)]
    if closed:
        cities[-1] = cities[0]
    return [
        journey(cities[n], cities[n + 1], day, parties, n + 1) for n, day in enumerate(days)
    ]


def apart(stops: list[int]) -> list[int]:
    """The days of journeys from day 0, each stop between two of them as long as given."""
    return list(itertools.accumulate([0, *stops]))


def places(found: list[grouping.Item]) -> list[tuple[int, ...]]:
    return [item.places for item in found]


def cut(group: list[grouping.Journey], most: int) -> list[tuple[int, ...]]:
    return places(grouping.packed(group, 1, most))


# --- an exhaustive search, the test's own reading of the natural break


def by_search(group: list[grouping.Journey], most: int) -> set[tuple[int, ...]]:
    """The items of one group in travel order by trying every set of cuts: the greatest sum of
    stop lengths, then the set of stops coming first, sorted."""
    n = len(group)
    held = [each.place for each in group]
    if n <= most:
        return {tuple(held)}
    k = math.ceil(n / most)
    stop = {c: (group[c].departure_date - group[c - 1].departure_date).days for c in range(1, n)}

    def chosen(sets):
        return min(sets, key=lambda cuts: (-sum(stop[c] for c in cuts), cuts), default=None)

    if group[-1].destination == group[0].origin:
        def wraps(cuts):
            middle = all(b - a <= most for a, b in zip(cuts, cuts[1:]))
            return middle and cuts[0] + n - cuts[-1] <= most

        cuts = chosen([c for c in itertools.combinations(range(1, n), k) if wraps(c)])
        if cuts is not None:
            middles = {tuple(held[a:b]) for a, b in zip(cuts, cuts[1:])}
            return {tuple(held[: cuts[0]] + held[cuts[-1] :]), *middles}

    def runs(cuts):
        return all(b - a <= most for a, b in zip((0, *cuts), (*cuts, n)))

    cuts = chosen([c for c in itertools.combinations(range(1, n), k - 1) if runs(c)])
    bounds = (0, *cuts, n)
    return {tuple(held[a:b]) for a, b in zip(bounds, bounds[1:])}


def a_group(chance: random.Random) -> list[grouping.Journey]:
    """A group of 6 to 11 journeys in travel order, its stops of 0 to 9 days, closed or open."""
    stops = [chance.randint(0, 9) for _ in range(chance.randint(5, 10))]
    return chain(apart(stops), closed=chance.random() < 0.5)


# --- a trip's journeys, generated with their parties and the groups asked

PARTY_SETS = [frozenset({ANNA}), frozenset({DAVID}), frozenset({ANNA, DAVID})]


def a_trip(chance: random.Random, asking: bool) -> tuple[list[grouping.Journey], list[list[int]]]:
    """Up to 14 journeys of three sets of parties on days drawn at random, each route and day
    once, as a new trip states them, and, where `asking`, up to two groups asked, each of
    journeys of one set of parties."""
    count = chance.randint(1, 14)
    journeys, taken = [], set()
    while len(journeys) < count:
        origin, destination = chance.sample(CODES[:6], 2)
        parties = chance.choice(PARTY_SETS)
        day = chance.randint(0, 40)
        if (origin, destination, day) not in taken:
            taken.add((origin, destination, day))
            journeys.append(journey(origin, destination, day, parties, len(journeys) + 1))
    asked: list[list[int]] = []
    if asking:
        free = list(journeys)
        for _ in range(chance.randint(1, 2)):
            if not free:
                break
            parties = chance.choice(free).parties
            same = [each for each in free if each.parties == parties]
            group = chance.sample(same, chance.randint(1, len(same)))
            asked.append([each.place for each in group])
            free = [each for each in free if each not in group]
    return journeys, asked


def groups_read(journeys, asked) -> list[list[int]]:
    """The groups of a trip by the test's own reading: each group asked, then the journeys left
    by their set of parties."""
    taken = {place for group in asked for place in group}
    rest: dict[frozenset, list[int]] = {}
    for each in journeys:
        if each.place not in taken:
            rest.setdefault(each.parties, []).append(each.place)
    return [list(group) for group in asked] + list(rest.values())


TRIPS = [(seed, most) for seed in range(300) for most in MOSTS]


# --- every journey in one item, no item past the limit, each group in its count of items


@pytest.mark.parametrize("asking", [False, True])
def test_every_journey_is_in_one_item_none_over_the_limit_each_group_in_its_count(asking):
    for seed, most in TRIPS:
        journeys, asked = a_trip(random.Random(seed), asking)

        found = grouping.grouped(journeys, asked, most)

        held = sorted(place for item in found for place in item.places)
        assert held == [each.place for each in journeys], (seed, most)
        assert all(len(item.places) <= most for item in found), (seed, most)
        for group in groups_read(journeys, asked):
            holding = [item for item in found if set(item.places) & set(group)]
            assert {p for item in holding for p in item.places} == set(group), (seed, most)
            assert len(holding) == math.ceil(len(group) / most), (seed, most)


# --- the parties of an item, and its travel order


@pytest.mark.parametrize("asking", [False, True])
def test_an_items_journeys_have_one_set_of_parties_and_stand_in_travel_order(asking):
    for seed, most in TRIPS:
        journeys, asked = a_trip(random.Random(seed), asking)
        by_place = {each.place: each for each in journeys}

        found = grouping.grouped(journeys, asked, most)

        for item in found:
            held = [by_place[place] for place in item.places]
            assert len({each.parties for each in held}) == 1, (seed, most)
            order = [(each.departure_date, each.place) for each in held]
            assert order == sorted(order), (seed, most)
        if not asked:
            whole = [by_place[item.places[0]].parties for item in found if item.split_of is None]
            split = {by_place[item.places[0]].parties for item in found if item.split_of}
            assert len(whole) == len(set(whole)) and not set(whole) & split, (seed, most)


def test_journeys_of_parties_sharing_a_first_party_are_items_apart():
    """Anna alone and Anna with David are two sets of parties, so two items."""
    journeys = [
        journey("AAX", "ABX", 0, (ANNA,), 1),
        journey("ABX", "AAX", 3, (ANNA, DAVID), 2),
    ]

    assert places(grouping.grouped(journeys, [], 5)) == [(1,), (2,)]


# --- a group past the limit, cut at the natural break


@pytest.mark.parametrize("most", MOSTS)
def test_a_closed_group_over_the_limit_holds_its_first_and_last_journey_in_one_item(most):
    chance = random.Random(most)
    for _ in range(200):
        stops = [chance.randint(0, 9) for _ in range(chance.randint(most, 3 * most))]
        group = chain(apart(stops), closed=True)

        found = cut(group, most)

        (holding,) = [item for item in found if 1 in item]
        assert len(group) in holding, (stops, most)


def test_the_cut_equals_an_exhaustive_search_on_2000_seeded_groups():
    for seed in range(2000):
        chance = random.Random(seed)
        group, most = a_group(chance), chance.choice(MOSTS)

        assert set(cut(group, most)) == by_search(group, most), (seed, most)


@pytest.mark.parametrize(
    "stops, expected",
    [
        ([2] * 5, [(1, 3, 4, 5, 6), (2,)]),
        ([2] * 10, [(1, 8, 9, 10, 11), (2,), (3, 4, 5, 6, 7)]),
        ([2, 2, 7, 2, 2], [(1, 4, 5, 6), (2, 3)]),
    ],
    ids=["six of equal stops", "eleven of equal stops", "six with a long stop after the third"],
)
def test_on_equal_sums_a_closed_group_is_cut_at_the_earliest_stops(stops, expected):
    assert cut(chain(apart(stops), closed=True), 5) == expected


def test_a_way_out_and_back_inside_an_open_group_is_cut_at_its_longest_stop():
    """The second and third journeys go out and back, the longest stop between them."""
    group = chain(apart([2, 10, 2, 2, 2, 2]))
    group[2] = journey(group[1].destination, group[1].origin, 12, place=3)
    group[3] = journey(group[1].origin, "HHX", 14, place=4)

    assert group[-1].destination != group[0].origin
    assert cut(group, 5) == [(1, 2), (3, 4, 5, 6, 7)]


@pytest.mark.parametrize(
    "group, expected",
    [
        (chain(apart([3, 3, 3, 9, 3, 3, 3, 3]), closed=True), [(1, 2, 3, 4, 9), (5, 6, 7, 8)]),
        (chain(apart([2] * 9)), [(1, 2, 3, 4, 5), (6, 7, 8, 9, 10)]),
        (chain(apart([2, 6, 2, 6, 2]), closed=True), [(1, 2, 5, 6), (3, 4)]),
    ],
    ids=["nine closed, a long stop after the fourth", "ten open", "six out and back"],
)
def test_the_pinned_groups_are_cut_as_written(group, expected):
    assert cut(group, 5) == expected


def test_a_closed_group_no_set_of_cuts_fits_is_cut_as_an_open_one():
    group = chain(apart([1, 2, 3]), closed=True)

    assert cut(group, 1) == [(1,), (2,), (3,), (4,)]


# --- the call's order, and a shift of every date


def routes(found: list[grouping.Item], journeys) -> list[tuple]:
    by_place = {each.place: each for each in journeys}
    return [
        tuple((by_place[p].origin, by_place[p].destination, by_place[p].departure_date)
              for p in item.places)
        for item in found
    ]  # fmt: skip


def test_the_items_are_the_same_whatever_the_calls_order_and_under_a_shift_of_dates():
    for seed, most in TRIPS:
        chance = random.Random(seed)
        journeys, _ = a_trip(chance, asking=False)
        days = chance.sample(range(60), len(journeys))
        journeys = [
            journey(j.origin, j.destination, day, j.parties, j.place)
            for j, day in zip(journeys, days)
        ]
        shuffled = chance.sample(journeys, len(journeys))
        shuffled = [journey(j.origin, j.destination, (j.departure_date - START).days, j.parties,
                            place) for place, j in enumerate(shuffled, 1)]  # fmt: skip
        shifted = [journey(j.origin, j.destination, (j.departure_date - START).days + 37,
                           j.parties, j.place) for j in journeys]  # fmt: skip

        first = routes(grouping.grouped(journeys, [], most), journeys)

        assert routes(grouping.grouped(shuffled, [], most), shuffled) == first, (seed, most)
        moved = routes(grouping.grouped(shifted, [], most), shifted)
        back = [tuple((o, t, day - timedelta(days=37)) for o, t, day in item) for item in moved]
        assert back == first, (seed, most)


# --- a group asked


@pytest.mark.parametrize("most", MOSTS)
def test_a_group_asked_within_the_limit_is_exactly_one_item(most):
    journeys = chain(apart([1] * most))  # most + 1 journeys

    found = grouping.grouped(journeys, [list(range(2, most + 2))], most)

    assert places(found) == [(1,), tuple(range(2, most + 2))]
    assert [item.split_of for item in found] == [None, None]


@pytest.mark.parametrize("most", MOSTS)
def test_a_group_asked_over_the_limit_is_split_and_marked(most):
    journeys = chain(apart([1] * most))  # most + 1 journeys

    found = grouping.grouped(journeys, [[*range(1, most + 2)]], most)

    assert len(found) == 2
    assert {item.split_of for item in found} == {1}
    assert {item.written_from for item in found} == {1}


def test_on_a_new_trip_items_leaving_on_one_day_keep_the_calls_order():
    """David's journey is written first, so David's item is numbered first."""
    journeys = [
        journey("BAX", "BBX", 4, (DAVID,), 1),
        journey("AAX", "ABX", 4, (ANNA,), 2),
        journey("CAX", "CBX", 2, (ANNA, DAVID), 3),
    ]

    assert places(grouping.grouped(journeys, [], 5)) == [(3,), (1,), (2,)]


def journey_stated(origin: str, destination: str, day: int, *parties: str) -> dict:
    return {"origin": origin, "destination": destination, "departure_date": d(day).isoformat(),
            "parties": list(parties) or ["Anna"]}  # fmt: skip


TWO_PARTIES = [party("Anna"), party("David")]
ASKED = [
    journey_stated("NYC", "LIS", 10),
    journey_stated("LIS", "NYC", 17),
    journey_stated("NYC", "MAD", 10, "David"),
]


@pytest.mark.parametrize(
    "groups, expected",
    [
        ([{"journeys": [1, 4]}], ("journeys_grouped_wrong.place", {"group": 1, "place": 4,
                                                                    "count": 3})),
        ([{"journeys": [1]}, {"journeys": [2, 1]}],
         ("journeys_grouped_wrong.twice", {"place": 1, "first": 1, "second": 2})),
        ([{"journeys": [1, 2]}, {"journeys": []}], ("journeys_grouped_wrong.empty", {"group": 2})),
        ([{"journeys": [1, 3]}], ("journeys_grouped_wrong.parties", {"group": 1})),
    ],
    ids=["a place of no journey", "a journey twice", "an empty group", "parties differing"],
)  # fmt: skip
async def test_a_group_asked_wrong_stages_nothing_and_says_which(talking, groups, expected):
    sentence, values = expected
    opened = call("request_trip", parties=TWO_PARTIES, journeys=ASKED, bought_together=groups)

    (answer,) = await a_turn(talking, [opened])

    assert answer == refused("journeys_grouped_wrong", sentence, **values)
    assert staged(talking, REQUESTED) == []


@pytest.mark.parametrize(
    "second", [["David"], ["Anna"], ["Anna", "David"]], ids=["each party", "one party", "both"]
)
async def test_a_journey_stated_twice_stages_nothing_and_says_which(talking, second):
    """The flight to Lisbon on the 10th stated again, as the third journey: once for each party,
    twice for one, or again for both."""
    journeys = [journey_stated("NYC", "LIS", 10), journey_stated("LIS", "NYC", 17),
                journey_stated("NYC", "LIS", 10, *second)]  # fmt: skip
    opened = call("request_trip", parties=TWO_PARTIES, journeys=journeys)

    (answer,) = await a_turn(talking, [opened])

    assert answer == refused(
        "journeys_grouped_wrong", "journeys_grouped_wrong.stated_twice", first=1, second=3
    )
    assert staged(talking, REQUESTED) == []


# --- the numbers kept by a change

BOTH = (ANNA, DAVID)


def flown(*legs: tuple[str, str, int]) -> list[OriginDestination]:
    return [OriginDestination(origin=o, destination=t, departure_date=d(day)) for o, t, day in legs]


def item_in_force(number: int, *legs, parties=BOTH) -> TripItem:
    return TripItem(
        item=number,
        wanted=FlightsWanted(kind="flights", journeys=flown(*legs)),
        parties=[Participation(party=n) for n in parties],
    )


def read_of(*flights: TripItem, budgets=()) -> dict:
    stated = TripRequirements(
        parties=[Party(party=ANNA, name="Anna", adults=1, children=[]),
                 Party(party=DAVID, name="David", adults=1, children=[])],
        items=list(flights),
        budgets=list(budgets),
    )  # fmt: skip
    return trip_read(stated=stated, next_item=max(item.item for item in flights) + 1)


def whole(*legs: tuple[str, str, int]) -> list[dict]:
    return [{"origin": o, "destination": t, "departure_date": d(day).isoformat(),
             "days_before": 0, "days_after": 0} for o, t, day in legs]  # fmt: skip


def replaced(number: int, *legs, parties=BOTH) -> dict:
    with_ = {"parties": list(parties), "journeys": whole(*legs)}
    return {"replace": {"flights": {"number": number, "with": with_}}}


def added(*legs, parties=BOTH, budget_of=None) -> dict:
    entry = {"parties": list(parties), "journeys": whole(*legs)}
    if budget_of is not None:
        entry["budget"] = {"currency": "USD", "at_most": {"amount": budget_of, "firm": True}}
    return {"add": {"flights": entry}}


def removed(number: int) -> dict:
    return {"remove": {"flights": number}}


def changed(read: dict, *stated: dict) -> operations.Changed:
    named = operations.read([operations.Operation.model_validate(each) for each in stated])
    return operations.changed(operations.start(read), named, "Anna", TODAY)


def flights_of(made: operations.Changed) -> dict[int, list[tuple]]:
    """Each flights item after the call, by number, with its journeys as written above."""
    return {
        item.item: [(j.origin, j.destination, j.departure_date.day) for j in item.wanted.journeys]
        for item in made.requirements.items
        if item.wanted.kind == "flights"
    }


def items_budgets(made: operations.Changed) -> list[tuple[int, ...]]:
    found = [coverage.key(each.covers) for each in made.requirements.budgets]
    return sorted(parts for kind, parts in found if kind == "items")


HOME = [("NYC", "LIS", 2), ("LIS", "NYC", 30)]  # item 1
FIVE = [("MAD", "BCN", 5), ("BCN", "ROM", 7), ("ROM", "PAR", 9), ("PAR", "BER", 11),
        ("BER", "AMS", 13)]  # item 2  # fmt: skip
ONE = [("OPO", "LIS", 20)]  # item 3
BEFORE = [("OPO", "FAX", 1), ("FAX", "MAD", 2)]  # two journeys before item 2's, a long stop after
AFTER = [("AMS", "VIE", 16), ("VIE", "PRG", 17)]  # two journeys after item 2's, a long stop before


def five_read(budgets=()) -> dict:
    return read_of(item_in_force(1, *HOME), item_in_force(2, *FIVE), item_in_force(3, *ONE),
                   budgets=budgets)  # fmt: skip


def test_a_change_moving_no_journey_between_items_keeps_every_number():
    moved = [*FIVE[:4], ("BER", "AMS", 14)]

    made = changed(five_read(), replaced(2, *moved), removed(1), added(("FAO", "OPO", 25)))

    assert flights_of(made) == {2: moved, 3: ONE, 4: [("FAO", "OPO", 25)]}


@pytest.mark.parametrize(
    "seven, kept, other",
    [
        ([*BEFORE, *FIVE], FIVE, BEFORE),
        ([*FIVE, *AFTER], FIVE, AFTER),
    ],
    ids=["two added before", "two added after"],
)  # fmt: skip
def test_an_item_replaced_over_the_limit_keeps_its_number_on_the_part_holding_most(
    seven, kept, other
):
    made = changed(five_read(), replaced(2, *seven))

    assert flights_of(made) == {1: HOME, 2: kept, 3: ONE, 4: other}
    assert made.content["split_at_limit"] == [
        {"items": [2, 4], "most_journeys": planning.MOST_JOURNEYS}
    ]


TWO = [("MAD", "BCN", 5), ("BCN", "MAD", 8)]
THREE = [("ROM", "PAR", 6), ("PAR", "BER", 9), ("BER", "ROM", 12)]


def join_read(a: list, b: list, budgets=()) -> dict:
    return read_of(item_in_force(1, *a), item_in_force(2, *b), budgets=budgets)


def joined(a: list, b: list) -> list:
    return sorted([*a, *b], key=lambda leg: leg[2])


@pytest.mark.parametrize(
    "a, b, number",
    [(TWO, THREE, 2), (THREE, TWO, 1)],
    ids=["the second holding more", "the first holding more"],
)
@pytest.mark.parametrize("written", ["replace a, remove b", "replace b, remove a"])
def test_a_join_keeps_the_number_of_the_item_holding_more_whichever_way_written(
    a, b, number, written
):
    both = joined(a, b)
    calls = {"replace a, remove b": (replaced(1, *both), removed(2)),
             "replace b, remove a": (replaced(2, *both), removed(1))}  # fmt: skip

    made = changed(join_read(a, b), *calls[written])

    assert flights_of(made) == {number: both}


@pytest.mark.parametrize(
    "written, number", [("replace a, remove b", 1), ("replace b, remove a", 2)]
)
def test_a_join_of_equal_counts_keeps_the_number_replaced(written, number):
    other = [("ROM", "PAR", 6), ("PAR", "ROM", 9)]
    both = joined(TWO, other)
    calls = {"replace a, remove b": (replaced(1, *both), removed(2)),
             "replace b, remove a": (replaced(2, *both), removed(1))}  # fmt: skip

    made = changed(join_read(TWO, other), *calls[written])

    assert flights_of(made) == {number: both}


@pytest.mark.parametrize(
    "in_replacement, in_addition, expected",
    [
        (FIVE[:2], FIVE[2:], {2: FIVE[2:], 4: FIVE[:2]}),
        (FIVE[2:], FIVE[:2], {2: FIVE[2:], 4: FIVE[:2]}),
    ],
    ids=["the addition holding more", "the replacement holding more"],
)
def test_a_split_written_by_the_call_keeps_the_number_on_the_part_holding_more(
    in_replacement, in_addition, expected
):
    made = changed(five_read(), replaced(2, *in_replacement), added(*in_addition))

    assert flights_of(made) == {1: HOME, 3: ONE, **expected}


def test_a_one_journey_item_whose_date_moves_keeps_its_number():
    made = changed(five_read(), replaced(3, ("OPO", "LIS", 21)))

    assert flights_of(made) == {1: HOME, 2: FIVE, 3: [("OPO", "LIS", 21)]}


# --- the budgets carried


def on(*numbers: int, amount: int = 900):
    return budget(items(*numbers), at_most=limit(amount))


def opened_trip(journeys: list[dict], groups: list[dict]) -> composing.Opened:
    return composing.opened(
        [composing.PartyStated.model_validate(party("Anna"))],
        [composing.JourneyStated.model_validate(each) for each in journeys],
        [composing.FlightsGroup.model_validate(each) for each in groups],
        [],
        [],
        None,
        TODAY,
    )


def test_a_groups_budget_split_by_the_limit_covers_both_items_together():
    six = [journey_stated(o, t, day) for o, t, day in [*FIVE, ("AMS", "VIE", 20)]]
    usd = {"currency": "USD", "at_most": {"amount": "900", "firm": True}}

    made = opened_trip(six, [{"journeys": [1, 2, 3, 4, 5, 6], "budget": usd}])

    assert [item.item for item in made.requirements.items] == [1, 2]
    (each,) = made.requirements.budgets
    assert coverage.key(each.covers) == ("items", (1, 2))
    assert made.split_at_limit == [
        {"items": [1, 2], "most_journeys": planning.MOST_JOURNEYS}
    ]


def test_an_additions_own_budget_split_by_the_limit_covers_both_items_together():
    six = [("FAO", "OPO", 21), ("OPO", "FAO", 22), ("FAO", "OPO", 23), ("OPO", "FAO", 24),
           ("FAO", "OPO", 27), ("OPO", "MAD", 28)]  # fmt: skip

    made = changed(five_read(), added(*six, budget_of="900"))

    assert items_budgets(made) == [(4, 5)]


def test_a_budget_on_an_item_replaced_over_the_limit_names_the_item_added_with_it():
    six = [*FIVE, ("AMS", "VIE", 20)]

    made = changed(five_read([on(2)]), replaced(2, *six))

    assert items_budgets(made) == [(2, 4)]


def test_a_join_under_a_budget_on_both_items_names_the_item_joined():
    both = joined(TWO, THREE)

    made = changed(join_read(TWO, THREE, [on(1, 2)]), replaced(1, *both), removed(2))

    assert flights_of(made) == {2: both}
    assert items_budgets(made) == [(2,)]


def budget_on_2_anew() -> dict:
    """The budget on item 2 replaced, at most 700 dollars."""
    limit_whole = {"currency": "USD", "at_most": {"amount": "700", "firm": True}, "at_least": None}
    return {"replace": {"items_budget": {"items": [2], "with": limit_whole}}}


def budget_refused(numbers: tuple[int, ...], item: int) -> tuple[str, sentences.Said]:
    return "journeys_grouped_wrong", sentences.ALL["journeys_grouped_wrong.budget"].of(
        coverage=coverage.words(items(*numbers)), item=item
    )


def refusal_of(call_made) -> tuple[str, sentences.Said]:
    with pytest.raises(Refused) as raised:
        call_made()
    return raised.value.cause, raised.value.said


OTHER_TWO = [("ROM", "PAR", 6), ("PAR", "ROM", 9)]


@pytest.mark.parametrize("b", [THREE, OTHER_TWO], ids=["counts differing", "equal counts"])
@pytest.mark.parametrize("written", ["replace a, remove b", "replace b, remove a"])
def test_a_join_across_a_budgets_edge_is_refused(b, written):
    """The budget is on item 1 alone, and item 2 joins it."""
    both = joined(TWO, b)
    calls = {"replace a, remove b": (replaced(1, *both), removed(2)),
             "replace b, remove a": (replaced(2, *both), removed(1))}  # fmt: skip

    assert refusal_of(lambda: changed(join_read(TWO, b, [on(1)]), *calls[written])) == (
        budget_refused((1,), 2)
    )


def test_a_budget_on_the_item_removed_by_a_join_is_refused():
    both = joined(THREE, TWO)

    assert refusal_of(
        lambda: changed(join_read(THREE, TWO, [on(2)]), replaced(1, *both), removed(2))
    ) == budget_refused((2,), 1)


def test_a_budget_on_an_item_removed_with_nothing_written_from_it_names_an_absent_item():
    cause, _ = refusal_of(lambda: changed(join_read(TWO, THREE, [on(2)]), removed(2)))

    assert cause == "budget_names_absent_item"


def test_a_budget_replaced_by_the_call_is_not_rewritten_where_its_items_stay_whole():
    moved = [*FIVE[:4], ("BER", "AMS", 14)]
    anew = budget_on_2_anew()

    made = changed(five_read([on(2)]), replaced(2, *moved), anew)

    (each,) = made.requirements.budgets
    assert coverage.key(each.covers) == ("items", (2,))
    assert str(each.at_most.amount.amount) == "700.00"


def test_an_additions_own_budget_on_items_holding_a_budget_is_refused():
    """Item 2 removed and its five journeys added again with a budget of their own: the addition
    takes number 2, where a budget stands, and the call is refused."""
    assert refusal_of(
        lambda: changed(five_read([on(2)]), removed(2), added(*FIVE, budget_of="500"))
    ) == ("budget_in_force", sentences.ALL["budget_in_force"].of(coverage=coverage.words(items(2))))


def test_no_change_composes_two_budgets_on_the_same_items():
    """Over 2,000 seeded changes of the trip of three flights items under budgets on some of its
    items, each item kept, removed, or replaced by some of its journeys, and the journeys left
    added in groups, some with a budget of their own: each change is refused or composes no two
    budgets on the same items, and the seeds reach the refusal of a budget on items holding one."""
    held = {1: HOME, 2: FIVE, 3: ONE}
    coverages = [c for size in (1, 2, 3) for c in itertools.combinations(held, size)]
    causes = collections.Counter()
    for seed in range(2000):
        chance = random.Random(seed)
        in_force = [on(*each) for each in chance.sample(coverages, chance.randint(1, 3))]
        stated, left = [], []
        for number, legs in held.items():
            verb = chance.choice(["keep", "remove", "replace"])
            if verb == "remove":
                stated.append(removed(number))
                left += legs
            elif verb == "replace":
                kept = chance.sample(range(len(legs)), chance.randint(1, len(legs)))
                stated.append(replaced(number, *(legs[n] for n in sorted(kept))))
                left += [leg for n, leg in enumerate(legs) if n not in kept]
        while left:
            count = chance.randint(1, len(left))
            group, left = sorted(left[:count], key=lambda leg: leg[2]), left[count:]
            stated.append(added(*group, budget_of=chance.choice([None, "500"])))
        try:
            made = changed(five_read(in_force), *stated)
        except Refused as refusal:
            causes[refusal.cause] += 1
            continue
        found = [coverage.key(each.covers) for each in made.requirements.budgets]
        assert len(found) == len(set(found)), seed
    assert causes["budget_in_force"] > 0, causes


@pytest.mark.parametrize(
    "in_replacement, in_addition",
    [(FIVE[:2], FIVE[2:]), (FIVE[2:], FIVE[:2])],
    ids=["the addition holding more", "the replacement holding more"],
)
def test_a_split_written_by_the_call_under_a_budget_is_refused(in_replacement, in_addition):
    assert refusal_of(
        lambda: changed(five_read([on(2)]), replaced(2, *in_replacement), added(*in_addition))
    ) == budget_refused((2,), 2)


def test_a_budget_stated_anew_beside_its_item_replaced_over_the_limit_is_refused():
    six = [*FIVE, ("AMS", "VIE", 20)]
    anew = budget_on_2_anew()

    assert refusal_of(lambda: changed(five_read([on(2)]), replaced(2, *six), anew)) == (
        budget_refused((2,), 2)
    )


def test_a_journey_equal_but_for_its_parties_joins_nothing():
    """Anna's item 1 and David's item 2 each hold a flight from New York to Lisbon on the 5th;
    Anna's other journey moves, under a budget on item 1."""
    read = read_of(
        item_in_force(1, ("NYC", "LIS", 5), ("LIS", "NYC", 12), parties=(ANNA,)),
        item_in_force(2, ("NYC", "LIS", 5), ("LIS", "NYC", 20), parties=(DAVID,)),
        budgets=[on(1)],
    )

    made = changed(read, replaced(1, ("NYC", "LIS", 5), ("LIS", "NYC", 13), parties=(ANNA,)))

    assert flights_of(made)[1] == [("NYC", "LIS", 5), ("LIS", "NYC", 13)]
    assert items_budgets(made) == [(1,)]


# --- no item composed past the limit


def seeded_journeys(chance: random.Random, count: int, first: int) -> list[tuple]:
    days = sorted(chance.sample(range(first, first + 200), count))
    legs = []
    for day in days:
        origin, destination = chance.sample(CODES[:8], 2)
        legs.append((origin, destination, day))
    return legs


def test_no_item_composed_by_a_new_trip_or_a_change_is_over_the_limit():
    most = planning.MOST_JOURNEYS
    for seed in range(2000):
        chance = random.Random(seed)
        legs = seeded_journeys(chance, chance.randint(1, 4 * most), 0)
        stated = [{"origin": o, "destination": t,
                   "departure_date": (date(2027, 3, 1) + timedelta(days=day)).isoformat(),
                   "parties": chance.choice([["Anna"], ["David"], ["Anna", "David"]])}
                  for o, t, day in legs]  # fmt: skip
        try:
            made = composing.opened(
                [composing.PartyStated.model_validate(each) for each in TWO_PARTIES],
                [composing.JourneyStated.model_validate(each) for each in stated],
                [], [], [], None, TODAY,
            )  # fmt: skip
        except Refused as refusal:
            assert refusal.cause == "party_on_no_item", seed
            continue
        assert all(len(each.wanted.journeys) <= most for each in made.requirements.items), seed
        flights = [each for each in made.requirements.items if each.wanted.kind == "flights"]
        number = chance.choice(flights).item
        out = date(2027, 3, 1) + timedelta(days=300)
        more = seeded_journeys(chance, chance.randint(1, 3 * most), 300)
        dated = [(o, t, (out + timedelta(days=day - 300))) for o, t, day in more]
        read = trip_read(stated=made.requirements, next_item=len(made.requirements.items) + 1)
        parties = [each.party for each in next(
            item for item in flights if item.item == number).parties]  # fmt: skip
        legs_whole = [{"origin": o, "destination": t, "departure_date": day.isoformat(),
                       "days_before": 0, "days_after": 0} for o, t, day in dated]  # fmt: skip
        calls = [
            {"replace": {"flights": {"number": number, "with": {
                "parties": parties, "journeys": legs_whole}}}},
            {"add": {"flights": {"parties": parties, "journeys": legs_whole[::-1]}}},
        ]  # fmt: skip
        try:
            after = operations.changed(
                operations.start(read),
                operations.read([operations.Operation.model_validate(c) for c in calls]),
                "Anna",
                TODAY,
            )
        except ValidationError as error:
            pytest.fail(f"seed {seed}: {error}")
        assert all(len(each.wanted.journeys) <= most for each in after.requirements.items), seed
