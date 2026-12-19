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
- a group asked within the limit is one item; one past it is split and marked, or, asked as one
  booking, refused; over seeded trips, each group asked as one booking is one item, or the call
  is refused;
- on each tool and each carrier (a group, a flights addition, a flights replacement), journeys
  asked as one booking past the limit stage nothing, and each way out stages the request meant:
  the same journeys not asked as one booking, cut by the tool, or stated in bookings within the
  limit, each asked as one booking;
- where a budget covers those journeys alone (a group's own, an addition's own, a budget on the
  item replaced), the refusal has a sentence of its own naming the budget, and each way out with
  the budget stages the request meant: the agency's arrangement, the budget covering the items
  cut together, or the customer's split, a budget stated on each booking;
- a group asked naming a place of no journey, a journey twice, no journey, or journeys of
  different parties is refused, and so is a new trip stating one journey twice (its route and
  day), whatever the parties of each; the call stages nothing;
- a change writing one journey twice, or one equal to a journey of a flights item left in force
  by it, is refused, naming where the other stands; a journey of an item replaced or removed by
  the change, or of other parties, is written;
- in a change, an item written keeps the number of the item in force holding most of its
  journeys, a replacement its own, and an item taking no number is added;
- a budget stated on a group covers every item written from it, together, and a group past the
  limit with a budget, asked as one booking, is refused; a budget in force follows its journeys;
  a split or a join across the items of a budget carried is refused unless the call leaves them
  whole, a budget stated by the call is refused where code's cut leaves its items not whole, and
  a budget of an addition on items holding one is refused;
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
from facts import ANNA, DAVID, TRIP_ID, d, items
from front_desk import coverage, grouping, operations, sentences
from front_desk import requirements as composing
from front_desk.requirements import Refused
from pydantic import ValidationError
from scripted import call
from test_trip_tools import (
    CHANGE,
    REQUESTED,
    a_turn,
    change,
    party,
    read_trip,
    refused,
    staged,
    stated_of,
)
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


def a_trip(
    chance: random.Random, asking: bool, booking: bool = False
) -> tuple[list[grouping.Journey], list[grouping.Asked]]:
    """Up to 14 journeys of three sets of parties on days drawn at random, each route and day
    once, as a new trip states them, and, where `asking`, up to two groups asked, each of
    journeys of one set of parties: none asked as one booking, or, where `booking`, each asked
    as one booking or not at random."""
    count = chance.randint(1, 14)
    journeys, taken = [], set()
    while len(journeys) < count:
        origin, destination = chance.sample(CODES[:6], 2)
        parties = chance.choice(PARTY_SETS)
        day = chance.randint(0, 40)
        if (origin, destination, day) not in taken:
            taken.add((origin, destination, day))
            journeys.append(journey(origin, destination, day, parties, len(journeys) + 1))
    asked: list[grouping.Asked] = []
    if asking:
        free = list(journeys)
        for _ in range(chance.randint(1, 2)):
            if not free:
                break
            parties = chance.choice(free).parties
            same = [each for each in free if each.parties == parties]
            group = chance.sample(same, chance.randint(1, len(same)))
            one_booking = booking and chance.random() < 0.5
            asked.append(grouping.Asked(tuple(each.place for each in group), one_booking))
            free = [each for each in free if each not in group]
    return journeys, asked


def groups_read(journeys, asked) -> list[list[int]]:
    """The groups of a trip by the test's own reading: each group asked, then the journeys left
    by their set of parties."""
    taken = {place for group in asked for place in group.places}
    rest: dict[frozenset, list[int]] = {}
    for each in journeys:
        if each.place not in taken:
            rest.setdefault(each.parties, []).append(each.place)
    return [list(group.places) for group in asked] + list(rest.values())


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


BOOKINGS = pytest.mark.parametrize(
    "one_booking", [False, True], ids=["not one booking", "one booking"]
)


def asked(*places: int, one_booking: bool = False) -> grouping.Asked:
    return grouping.Asked(places, one_booking)


@BOOKINGS
@pytest.mark.parametrize("most", MOSTS)
def test_a_group_asked_within_the_limit_is_exactly_one_item(most, one_booking):
    journeys = chain(apart([1] * most))  # most + 1 journeys

    found = grouping.grouped(journeys, [asked(*range(2, most + 2), one_booking=one_booking)], most)

    assert places(found) == [(1,), tuple(range(2, most + 2))]
    assert [item.split_of for item in found] == [None, None]


@pytest.mark.parametrize("most", MOSTS)
def test_a_group_asked_over_the_limit_not_as_one_booking_is_split_and_marked(most):
    journeys = chain(apart([1] * most))  # most + 1 journeys

    found = grouping.grouped(journeys, [asked(*range(1, most + 2))], most)

    assert len(found) == 2
    assert {item.split_of for item in found} == {1}
    assert {item.written_from for item in found} == {1}


@pytest.mark.parametrize("most", MOSTS)
def test_a_group_asked_over_the_limit_as_one_booking_is_refused_naming_its_count(most):
    """The second group asked holds most + 1 journeys, asked as one booking."""
    journeys = chain(apart([1] * (most + 1)))  # most + 2 journeys

    with pytest.raises(Refused) as raised:
        grouping.grouped(
            journeys, [asked(1), asked(*range(2, most + 3), one_booking=True)], most
        )

    assert (raised.value.cause, raised.value.said) == (
        "journeys_grouped_wrong",
        sentences.ALL["journeys_grouped_wrong.limit"].of(group=2, count=most + 1, most=most),
    )


def test_over_seeded_trips_a_group_asked_as_one_booking_is_one_item_or_the_call_is_refused():
    """Each group asked as one booking is exactly one item, its journeys and no other; a call
    holding one past the limit is refused; the seeds reach both."""
    reached = collections.Counter()
    for seed, most in TRIPS:
        journeys, groups = a_trip(random.Random(seed), asking=True, booking=True)
        past = [g for g in groups if g.one_booking and len(g.places) > most]
        try:
            found = grouping.grouped(journeys, groups, most)
        except Refused as refusal:
            assert past and refusal.said.sentence.name == "journeys_grouped_wrong.limit", seed
            reached["refused"] += 1
            continue
        assert not past, (seed, most)
        for group in groups:
            if group.one_booking:
                (item,) = [item for item in found if set(item.places) & set(group.places)]
                assert sorted(item.places) == sorted(group.places), (seed, most)
                reached["one item"] += 1
    assert reached["refused"] and reached["one item"], reached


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


def group(*places: int, one_booking: bool = False, **more) -> dict:
    """A group of `bought_together`, as a model writes it."""
    return {"journeys": list(places), "one_booking": one_booking, **more}


TWO_PARTIES = [party("Anna"), party("David")]
ASKED = [
    journey_stated("NYC", "LIS", 10),
    journey_stated("LIS", "NYC", 17),
    journey_stated("NYC", "MAD", 10, "David"),
]


@pytest.mark.parametrize(
    "groups, expected",
    [
        ([group(1, 4)], ("journeys_grouped_wrong.place", {"group": 1, "place": 4, "count": 3})),
        ([group(1), group(2, 1)],
         ("journeys_grouped_wrong.twice", {"place": 1, "first": 1, "second": 2})),
        ([group(1, 2), group()], ("journeys_grouped_wrong.empty", {"group": 2})),
        ([group(1, 3)], ("journeys_grouped_wrong.parties", {"group": 1})),
    ],
    ids=["a place of no journey", "a journey twice", "an empty group", "parties differing"],
)  # fmt: skip
async def test_a_group_asked_wrong_stages_nothing_and_says_which(talking, groups, expected):
    sentence, values = expected
    opened = call(
        "request_trip", budgets=[], parties=TWO_PARTIES, journeys=ASKED, bought_together=groups
    )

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
    opened = call("request_trip", budgets=[], parties=TWO_PARTIES, journeys=journeys)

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


def replaced(number: int, *legs, parties=BOTH, one_booking: bool = False) -> dict:
    with_ = {"parties": list(parties), "journeys": whole(*legs)}
    return {"replace": {"flights": {"number": number, "one_booking": one_booking, "with": with_}}}


def added(*legs, parties=BOTH, budget_of=None, one_booking: bool = False) -> dict:
    entry = {"parties": list(parties), "journeys": whole(*legs), "one_booking": one_booking}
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


SEVENS = pytest.mark.parametrize(
    "seven, kept, other",
    [
        ([*BEFORE, *FIVE], FIVE, BEFORE),
        ([*FIVE, *AFTER], FIVE, AFTER),
    ],
    ids=["two added before", "two added after"],
)  # fmt: skip


@SEVENS
def test_an_item_replaced_over_the_limit_keeps_its_number_on_the_part_holding_most(
    seven, kept, other
):
    """Its journeys not asked as one booking."""
    made = changed(five_read(), replaced(2, *seven))

    assert flights_of(made) == {1: HOME, 2: kept, 3: ONE, 4: other}
    assert made.content["split_at_limit"] == [
        {"items": [2, 4], "most_journeys": planning.MOST_JOURNEYS}
    ]


def limit_refused(place: int, count: int) -> tuple[str, sentences.Said]:
    """The refusal of a change's flights operation at `place`, asked as one booking and holding
    `count` journeys."""
    return "journeys_grouped_wrong", sentences.ALL["journeys_grouped_wrong.limit_change"].of(
        place=place, count=count, most=planning.MOST_JOURNEYS
    )


@SEVENS
def test_an_item_replaced_over_the_limit_as_one_booking_is_refused(seven, kept, other):
    assert refusal_of(lambda: changed(five_read(), replaced(2, *seven, one_booking=True))) == (
        limit_refused(1, 7)
    )


def limit_budget_refused(
    place: int, count: int, budget: sentences.Said
) -> tuple[str, sentences.Said]:
    """The refusal of a change's flights operation at `place`, asked as one booking, holding
    `count` journeys, and covered by `budget`: its own, or a budget on items in force."""
    return "journeys_grouped_wrong", sentences.ALL["journeys_grouped_wrong.limit_change_budget"].of(
        place=place, count=count, most=planning.MOST_JOURNEYS, budget=budget.text
    )


def budget_said(*numbers: int) -> sentences.Said:
    """A budget in force on the items numbered, as a refusal names it."""
    return sentences.ALL["part.budget"].of(coverage=coverage.words(items(*numbers)))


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


SIX_STATED = [journey_stated(o, t, day) for o, t, day in [*FIVE, ("AMS", "VIE", 20)]]
USD_900 = {"currency": "USD", "at_most": {"amount": "900", "firm": True}}


def test_a_groups_budget_split_by_the_limit_not_as_one_booking_covers_both_items_together():
    made = opened_trip(SIX_STATED, [group(1, 2, 3, 4, 5, 6, budget=USD_900)])

    assert [item.item for item in made.requirements.items] == [1, 2]
    (each,) = made.requirements.budgets
    assert coverage.key(each.covers) == ("items", (1, 2))
    assert made.split_at_limit == [
        {"items": [1, 2], "most_journeys": planning.MOST_JOURNEYS}
    ]


def test_a_group_with_a_budget_past_the_limit_as_one_booking_is_refused_by_its_own_sentence():
    """Its ways out keep the budget: one budget covers no bookings of the customer's apart."""
    groups = [group(1, 2, 3, 4, 5, 6, one_booking=True, budget=USD_900)]

    assert refusal_of(lambda: opened_trip(SIX_STATED, groups)) == (
        "journeys_grouped_wrong",
        sentences.ALL["journeys_grouped_wrong.limit_budget"].of(
            group=1, count=6, most=planning.MOST_JOURNEYS
        ),
    )


SIX_ADDED = [("FAO", "OPO", 21), ("OPO", "FAO", 22), ("FAO", "OPO", 23), ("OPO", "FAO", 24),
             ("FAO", "OPO", 27), ("OPO", "MAD", 28)]  # fmt: skip


def test_an_additions_own_budget_split_by_the_limit_not_as_one_booking_covers_both_items():
    made = changed(five_read(), added(*SIX_ADDED, budget_of="900"))

    assert items_budgets(made) == [(4, 5)]


def test_an_addition_with_a_budget_past_the_limit_as_one_booking_is_refused_by_its_own_sentence():
    assert refusal_of(
        lambda: changed(five_read(), added(*SIX_ADDED, budget_of="900", one_booking=True))
    ) == limit_budget_refused(1, 6, sentences.ALL["added.budget.one"].of())


def test_a_budget_on_an_item_replaced_over_the_limit_not_as_one_booking_names_the_item_added():
    six = [*FIVE, ("AMS", "VIE", 20)]

    made = changed(five_read([on(2)]), replaced(2, *six))

    assert items_budgets(made) == [(2, 4)]


@pytest.mark.parametrize("numbers", [(2,), (2, 3)], ids=["on the item", "on it and another"])
def test_an_item_under_a_budget_replaced_past_the_limit_as_one_booking_has_its_sentence(numbers):
    six = [*FIVE, ("AMS", "VIE", 20)]

    assert refusal_of(
        lambda: changed(five_read([on(*numbers)]), replaced(2, *six, one_booking=True))
    ) == limit_budget_refused(1, 6, budget_said(*numbers))


def test_an_item_replaced_past_the_limit_beside_its_budget_removed_has_the_plain_sentence():
    """The call removes the budget covering the item, so no budget covers the journeys asked."""
    six = [*FIVE, ("AMS", "VIE", 20)]
    stated = (replaced(2, *six, one_booking=True), {"remove": {"items_budget": [2]}})

    assert refusal_of(lambda: changed(five_read([on(2)]), *stated)) == limit_refused(1, 6)


@BOOKINGS
def test_a_join_under_a_budget_on_both_items_names_the_item_joined(one_booking):
    both = joined(TWO, THREE)

    made = changed(
        join_read(TWO, THREE, [on(1, 2)]), replaced(1, *both, one_booking=one_booking), removed(2)
    )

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


@BOOKINGS
@pytest.mark.parametrize("b", [THREE, OTHER_TWO], ids=["counts differing", "equal counts"])
@pytest.mark.parametrize("written", ["replace a, remove b", "replace b, remove a"])
def test_a_join_across_a_budgets_edge_is_refused(b, written, one_booking):
    """The budget is on item 1 alone, and item 2 joins it."""
    both = joined(TWO, b)
    a, b_ = (replaced(n, *both, one_booking=one_booking) for n in (1, 2))
    calls = {"replace a, remove b": (a, removed(2)), "replace b, remove a": (b_, removed(1))}

    assert refusal_of(lambda: changed(join_read(TWO, b, [on(1)]), *calls[written])) == (
        budget_refused((1,), 2)
    )


@BOOKINGS
def test_a_budget_on_the_item_removed_by_a_join_is_refused(one_booking):
    both = joined(THREE, TWO)
    joining = replaced(1, *both, one_booking=one_booking)

    assert refusal_of(
        lambda: changed(join_read(THREE, TWO, [on(2)]), joining, removed(2))
    ) == budget_refused((2,), 1)


def test_a_budget_on_an_item_removed_with_nothing_written_from_it_names_an_absent_item():
    cause, _ = refusal_of(lambda: changed(join_read(TWO, THREE, [on(2)]), removed(2)))

    assert cause == "budget_names_absent_item"


@BOOKINGS
def test_a_budget_replaced_by_the_call_is_not_rewritten_where_its_items_stay_whole(one_booking):
    moved = [*FIVE[:4], ("BER", "AMS", 14)]
    anew = budget_on_2_anew()

    made = changed(five_read([on(2)]), replaced(2, *moved, one_booking=one_booking), anew)

    (each,) = made.requirements.budgets
    assert coverage.key(each.covers) == ("items", (2,))
    assert str(each.at_most.amount.amount) == "700.00"


@BOOKINGS
def test_an_additions_own_budget_on_items_holding_a_budget_is_refused(one_booking):
    """Item 2 removed and its five journeys added again with a budget of their own: the addition
    takes number 2, where a budget stands, and the call is refused."""
    adding = added(*FIVE, budget_of="500", one_booking=one_booking)

    assert refusal_of(lambda: changed(five_read([on(2)]), removed(2), adding)) == (
        "budget_in_force", sentences.ALL["budget_in_force"].of(coverage=coverage.words(items(2)))
    )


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


@BOOKINGS
@pytest.mark.parametrize(
    "in_replacement, in_addition",
    [(FIVE[:2], FIVE[2:]), (FIVE[2:], FIVE[:2])],
    ids=["the addition holding more", "the replacement holding more"],
)
def test_a_split_written_by_the_call_under_a_budget_is_refused(
    in_replacement, in_addition, one_booking
):
    stated = (replaced(2, *in_replacement, one_booking=one_booking),
              added(*in_addition, one_booking=one_booking))  # fmt: skip

    assert refusal_of(lambda: changed(five_read([on(2)]), *stated)) == budget_refused((2,), 2)


@pytest.mark.parametrize(
    "one_booking, expected",
    [(False, budget_refused((2,), 2)), (True, limit_budget_refused(1, 6, budget_said(2)))],
    ids=["not one booking", "one booking"],
)
def test_a_budget_stated_anew_beside_its_item_replaced_over_the_limit_is_refused(
    one_booking, expected
):
    six = [*FIVE, ("AMS", "VIE", 20)]
    anew = budget_on_2_anew()
    replacing = replaced(2, *six, one_booking=one_booking)

    assert refusal_of(lambda: changed(five_read([on(2)]), replacing, anew)) == expected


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


# --- the limit, for what is stated: the refusal of a call asked as one booking past it, and each
# way out, a call accepted staging the request meant, on each tool


def flights_staged(stated) -> dict[int, list[tuple]]:
    """Each flights item of staged requirements, by number, with its journeys as written above."""
    return {
        item.item: [(j.origin, j.destination, j.departure_date.day) for j in item.wanted.journeys]
        for item in stated.items
        if item.wanted.kind == "flights"
    }


def opening(groups: list[dict]) -> dict:
    return call("request_trip", budgets=[], parties=[party("Anna")], journeys=SIX_STATED,
                bought_together=groups)  # fmt: skip


SIX = [*FIVE, ("AMS", "VIE", 20)]  # the six journeys of SIX_STATED, as written above


async def test_request_trip_refuses_a_group_past_the_limit_asked_as_one_booking(talking):
    (answer,) = await a_turn(talking, [opening([group(1, 2, 3, 4, 5, 6, one_booking=True)])])

    assert answer == refused(
        "journeys_grouped_wrong",
        "journeys_grouped_wrong.limit",
        group=1,
        count=6,
        most=planning.MOST_JOURNEYS,
    )
    assert staged(talking, REQUESTED) == []


@pytest.mark.parametrize("groups", [[group(1, 2, 3, 4, 5, 6)], []], ids=["a group", "no group"])
async def test_request_trip_way_out_the_same_journeys_not_asked_as_one_booking(talking, groups):
    """The code arranges them: cut at the natural break, and told as split."""
    (answer,) = await a_turn(talking, [opening(groups)])

    (request,) = staged(talking, REQUESTED)
    assert flights_staged(stated_of(request)) == {1: SIX[:5], 2: SIX[5:]}
    assert answer["content"]["split_at_limit"] == [
        {"items": [1, 2], "most_journeys": planning.MOST_JOURNEYS}
    ]


async def test_request_trip_way_out_groups_within_the_limit_each_asked_as_one_booking(talking):
    groups = [group(1, 2, 3, one_booking=True), group(4, 5, 6, one_booking=True)]

    (answer,) = await a_turn(talking, [opening(groups)])

    (request,) = staged(talking, REQUESTED)
    assert flights_staged(stated_of(request)) == {1: SIX[:3], 2: SIX[3:]}
    assert answer["content"]["split_at_limit"] == []


async def test_change_trip_refuses_an_addition_past_the_limit_asked_as_one_booking(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, five_read())

    (answer,) = await a_turn(talking, [change(added(*SIX_ADDED, one_booking=True))])

    assert answer == refused(
        "journeys_grouped_wrong",
        "journeys_grouped_wrong.limit_change",
        place=1,
        count=6,
        most=planning.MOST_JOURNEYS,
    )
    assert staged(talking, CHANGE) == []


@pytest.mark.parametrize(
    "operations, expected",
    [
        ([added(*SIX_ADDED)], {4: SIX_ADDED[:4], 5: SIX_ADDED[4:]}),  # cut at the longest stop
        ([added(*SIX_ADDED[:3], one_booking=True), added(*SIX_ADDED[3:], one_booking=True)],
         {4: SIX_ADDED[:3], 5: SIX_ADDED[3:]}),
    ],
    ids=["not asked as one booking", "two additions, each asked as one booking"],
)  # fmt: skip
async def test_change_trip_ways_out_of_an_addition_past_the_limit(
    talking, trips, operations, expected
):
    trips.add(ANNA, TRIP_ID, five_read())

    await a_turn(talking, [change(*operations)])

    (request,) = staged(talking, CHANGE)
    assert flights_staged(stated_of(request)) == {1: HOME, 2: FIVE, 3: ONE, **expected}


async def test_change_trip_refuses_a_replacement_past_the_limit_asked_as_one_booking(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, five_read())

    _, answer = await a_turn(
        talking, [read_trip()], [change(replaced(2, *FIVE, *AFTER, one_booking=True))]
    )

    assert answer == refused(
        "journeys_grouped_wrong",
        "journeys_grouped_wrong.limit_change",
        place=1,
        count=7,
        most=planning.MOST_JOURNEYS,
    )
    assert staged(talking, CHANGE) == []


@pytest.mark.parametrize(
    "operations, expected",
    [
        ([replaced(2, *FIVE, *AFTER)], {2: FIVE, 4: AFTER}),
        ([replaced(2, *FIVE[2:], *AFTER, one_booking=True),
          added(*FIVE[:2], one_booking=True)], {2: [*FIVE[2:], *AFTER], 4: FIVE[:2]}),
    ],
    ids=["not asked as one booking", "a replacement and an addition, each one booking"],
)  # fmt: skip
async def test_change_trip_ways_out_of_a_replacement_past_the_limit(
    talking, trips, operations, expected
):
    trips.add(ANNA, TRIP_ID, five_read())

    await a_turn(talking, [read_trip()], [change(*operations)])

    (request,) = staged(talking, CHANGE)
    assert flights_staged(stated_of(request)) == {1: HOME, 3: ONE, **expected}


# --- the ways out where a budget covers the journeys asked as one booking past the limit: the
# agency's arrangement, the budget covering the items cut together; or the customer's split, the
# budget restated on each booking


def budgets_staged(stated) -> dict[tuple, str]:
    """Each budget on items of staged requirements, by its items, with its highest total."""
    found = {}
    for each in stated.budgets:
        kind, numbers = coverage.key(each.covers)
        if kind == "items":
            found[numbers] = str(each.at_most.amount.amount)
    return found


def at_most_usd(amount: str) -> dict:
    return {"currency": "USD", "at_most": {"amount": amount, "firm": True}}


async def test_request_trip_refuses_a_group_with_a_budget_past_the_limit_asked_as_one_booking(
    talking,
):
    groups = [group(1, 2, 3, 4, 5, 6, one_booking=True, budget=at_most_usd("900"))]

    (answer,) = await a_turn(talking, [opening(groups)])

    assert answer == refused(
        "journeys_grouped_wrong",
        "journeys_grouped_wrong.limit_budget",
        group=1,
        count=6,
        most=planning.MOST_JOURNEYS,
    )
    assert staged(talking, REQUESTED) == []


@pytest.mark.parametrize(
    "groups, expected_flights, expected_budgets, split",
    [
        ([group(1, 2, 3, 4, 5, 6, budget=at_most_usd("900"))], {1: SIX[:5], 2: SIX[5:]},
         {(1, 2): "900.00"}, [{"items": [1, 2], "most_journeys": planning.MOST_JOURNEYS}]),
        ([group(1, 2, 3, one_booking=True, budget=at_most_usd("400")),
          group(4, 5, 6, one_booking=True, budget=at_most_usd("500"))], {1: SIX[:3], 2: SIX[3:]},
         {(1,): "400.00", (2,): "500.00"}, []),
    ],
    ids=["the agency's arrangement", "the customer's split, a budget on each booking"],
)  # fmt: skip
async def test_request_trip_ways_out_of_a_group_with_a_budget_past_the_limit(
    talking, groups, expected_flights, expected_budgets, split
):
    (answer,) = await a_turn(talking, [opening(groups)])

    (request,) = staged(talking, REQUESTED)
    assert flights_staged(stated_of(request)) == expected_flights
    assert budgets_staged(stated_of(request)) == expected_budgets
    assert answer["content"]["split_at_limit"] == split


async def test_change_trip_refuses_an_addition_with_a_budget_past_the_limit_asked_as_one_booking(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, five_read())

    (answer,) = await a_turn(
        talking, [change(added(*SIX_ADDED, budget_of="900", one_booking=True))]
    )

    assert answer == refused(
        "journeys_grouped_wrong",
        "journeys_grouped_wrong.limit_change_budget",
        place=1,
        count=6,
        most=planning.MOST_JOURNEYS,
        budget=sentences.ALL["added.budget.one"].of().text,
    )
    assert staged(talking, CHANGE) == []


@pytest.mark.parametrize(
    "operations, expected_flights, expected_budgets",
    [
        ([added(*SIX_ADDED, budget_of="900")], {4: SIX_ADDED[:4], 5: SIX_ADDED[4:]},
         {(4, 5): "900.00"}),
        ([added(*SIX_ADDED[:3], budget_of="400", one_booking=True),
          added(*SIX_ADDED[3:], budget_of="500", one_booking=True)],
         {4: SIX_ADDED[:3], 5: SIX_ADDED[3:]}, {(4,): "400.00", (5,): "500.00"}),
    ],
    ids=["the agency's arrangement", "the customer's split, a budget on each booking"],
)  # fmt: skip
async def test_change_trip_ways_out_of_an_addition_with_a_budget_past_the_limit(
    talking, trips, operations, expected_flights, expected_budgets
):
    trips.add(ANNA, TRIP_ID, five_read())

    await a_turn(talking, [change(*operations)])

    (request,) = staged(talking, CHANGE)
    assert flights_staged(stated_of(request)) == {1: HOME, 2: FIVE, 3: ONE, **expected_flights}
    assert budgets_staged(stated_of(request)) == expected_budgets


async def test_change_trip_refuses_an_item_under_a_budget_replaced_past_the_limit_as_one_booking(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, five_read([on(2)]))

    _, answer = await a_turn(
        talking, [read_trip()], [change(replaced(2, *FIVE, *AFTER, one_booking=True))]
    )

    assert answer == refused(
        "journeys_grouped_wrong",
        "journeys_grouped_wrong.limit_change_budget",
        place=1,
        count=7,
        most=planning.MOST_JOURNEYS,
        budget=budget_said(2).text,
    )
    assert staged(talking, CHANGE) == []


def budget_on_2_restated(amount: str) -> dict:
    """The budget on item 2 replaced, at most `amount` dollars."""
    limit_whole = {**at_most_usd(amount), "at_least": None}
    return {"replace": {"items_budget": {"items": [2], "with": limit_whole}}}


@pytest.mark.parametrize(
    "operations, expected_flights, expected_budgets",
    [
        ([replaced(2, *FIVE, *AFTER)], {2: FIVE, 4: AFTER}, {(2, 4): "900.00"}),
        ([replaced(2, *FIVE[2:], *AFTER, one_booking=True),
          added(*FIVE[:2], budget_of="300", one_booking=True), budget_on_2_restated("600")],
         {2: [*FIVE[2:], *AFTER], 4: FIVE[:2]}, {(2,): "600.00", (4,): "300.00"}),
        ([removed(2), {"remove": {"items_budget": [2]}},
          added(*FIVE[:2], budget_of="300", one_booking=True),
          added(*FIVE[2:], *AFTER, budget_of="600", one_booking=True)],
         {2: [*FIVE[2:], *AFTER], 4: FIVE[:2]}, {(2,): "600.00", (4,): "300.00"}),
    ],
    ids=["the agency's arrangement", "the customer's split, the item's budget restated",
         "the customer's split, each booking added with its own budget"],
)  # fmt: skip
async def test_change_trip_ways_out_of_an_item_under_a_budget_replaced_past_the_limit(
    talking, trips, operations, expected_flights, expected_budgets
):
    trips.add(ANNA, TRIP_ID, five_read([on(2)]))

    await a_turn(talking, [read_trip()], [change(*operations)])

    (request,) = staged(talking, CHANGE)
    assert flights_staged(stated_of(request)) == {1: HOME, 3: ONE, **expected_flights}
    assert budgets_staged(stated_of(request)) == expected_budgets


# --- a journey of a change stated once


def stated_twice(place: int, other: sentences.Said, leg: tuple) -> tuple[str, sentences.Said]:
    origin, destination, day = leg
    return "journeys_grouped_wrong", sentences.ALL["journeys_grouped_wrong.stated_twice_change"].of(
        origin=origin, destination=destination, date=d(day), place=place, other=other
    )


def operation(place: int) -> sentences.Said:
    return sentences.ALL["listed.operation"].of(place=place)


@pytest.mark.parametrize(
    "stated, expected",
    [
        ((added(("FAO", "OPO", 25), ("OPO", "FAO", 27)), added(("OPO", "FAO", 27))),
         stated_twice(2, operation(1), ("OPO", "FAO", 27))),
        ((added(("FAO", "OPO", 25), ("FAO", "OPO", 25)),),
         stated_twice(1, operation(1), ("FAO", "OPO", 25))),
        ((replaced(1, *HOME, ("FAO", "OPO", 25)), added(("FAO", "OPO", 25))),
         stated_twice(2, operation(1), ("FAO", "OPO", 25))),
        ((added(*ONE),), stated_twice(1, sentences.ALL["part.flights"].of(number=3), ONE[0])),
        ((replaced(2, *FIVE[:4]), added(*ONE)),
         stated_twice(2, sentences.ALL["part.flights"].of(number=3), ONE[0])),
    ],
    ids=["by two additions", "twice in one addition", "by a replacement and an addition",
         "an item in force left", "an item in force left, beside a replacement"],
)  # fmt: skip
def test_a_journey_written_twice_by_a_change_or_held_already_is_refused(stated, expected):
    assert refusal_of(lambda: changed(five_read(), *stated)) == expected


@pytest.mark.parametrize(
    "stated",
    [
        (replaced(3, *ONE, ("LIS", "OPO", 25)),),
        (removed(3), added(*ONE, ("LIS", "OPO", 25))),
        (added(*ONE, parties=(ANNA,)),),
    ],
    ids=["the item replaced", "the item removed", "the journey of other parties"],
)
def test_a_journey_equal_to_one_of_an_item_replaced_or_removed_by_the_change_is_written(stated):
    made = changed(five_read(), *stated)

    assert ONE[0] in [leg for legs in flights_of(made).values() for leg in legs]


# --- no item composed past the limit


def seeded_journeys(chance: random.Random, count: int, first: int) -> list[tuple]:
    days = sorted(chance.sample(range(first, first + 200), count))
    legs = []
    for day in days:
        origin, destination = chance.sample(CODES[:8], 2)
        legs.append((origin, destination, day))
    return legs


def legs_after(chance: random.Random, first: int, out: date) -> list[dict]:
    """Up to three times the limit of seeded journeys as a change states them whole, from the
    day `out` on, each day `first` days on from the seed's own."""
    more = seeded_journeys(chance, chance.randint(1, 3 * planning.MOST_JOURNEYS), first)
    return [{"origin": o, "destination": t,
             "departure_date": (out + timedelta(days=day - first)).isoformat(),
             "days_before": 0, "days_after": 0} for o, t, day in more]  # fmt: skip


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
        read = trip_read(stated=made.requirements, next_item=len(made.requirements.items) + 1)
        parties = [each.party for each in next(
            item for item in flights if item.item == number).parties]  # fmt: skip
        replacing = legs_after(chance, 300, out)
        adding = legs_after(chance, 600, out + timedelta(days=300))
        calls = [
            {"replace": {"flights": {"number": number, "one_booking": False, "with": {
                "parties": parties, "journeys": replacing}}}},
            {"add": {"flights": {"parties": parties, "journeys": adding[::-1],
                                 "one_booking": False}}},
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
