"""Unit tests for the parties' concerns and the cut, on points and on candidates of a toy
specialist.

The miss of a soft predicate against the predicate's own test, every open choice measured on
every concern, the choices beaten by no other against a comparison of every pair, and the cut
to a number of rows.
"""

import random
from datetime import date

import pytest

from planner.concerns import Measures, _at_most, cut, measured, miss, unbeaten
from planner.facts import Concern, Row
from planner.fields import KINDS, Field
from planner.wishes import OrderKey, Predicate, Soft, Wishes

# The miss of a soft predicate


def predicate(kind: str, op: str, value, level: str = "item") -> Predicate:
    """A predicate on a field of one kind, read as the value itself."""
    return Predicate(
        Field(level, "field", kind, "a field", lambda value: value), None, op, value, ""
    )


NUMBER_TESTS = [
    ("==", 5),
    ("!=", 5),
    ("<", 5),
    ("<=", 5),
    (">", 5),
    (">=", 5),
    ("in", frozenset({3, 4, 8})),
    ("not_in", frozenset({3, 4, 5, 8})),
]
DAYS = [date(2027, 5, day) for day in range(1, 13)]
DAY_TESTS = [
    ("==", DAYS[5]),
    ("!=", DAYS[5]),
    ("<", DAYS[5]),
    ("<=", DAYS[5]),
    (">", DAYS[5]),
    (">=", DAYS[5]),
    ("in", frozenset({DAYS[3], DAYS[8]})),
    ("not_in", frozenset(DAYS[3:6])),
]
CODE_TESTS = [
    ("==", "LHR"),
    ("!=", "LHR"),
    ("in", frozenset({"LHR", "LGW"})),
    ("not_in", frozenset({"LHR", "LGW"})),
]


@pytest.mark.parametrize("kind", ["integer", "minutes", "money", "time"])
@pytest.mark.parametrize("op, value", NUMBER_TESTS)
def test_the_miss_of_a_number_is_0_exactly_when_the_predicate_passes(kind, op, value):
    tested = predicate(kind, op, value)

    assert [miss(tested, [actual]) == 0 for actual in range(12)] == [
        tested.holds(actual) for actual in range(12)
    ]


@pytest.mark.parametrize("op, value", DAY_TESTS)
def test_the_miss_of_a_day_is_0_exactly_when_the_predicate_passes(op, value):
    tested = predicate("day", op, value)

    assert [miss(tested, [day]) == 0 for day in DAYS] == [tested.holds(day) for day in DAYS]


@pytest.mark.parametrize("op, value", CODE_TESTS)
def test_the_miss_of_a_code_is_0_exactly_when_the_predicate_passes(op, value):
    tested = predicate("code", op, value)

    assert [miss(tested, [code]) for code in ("LHR", "LGW", "STN")] == [
        0 if tested.holds(code) else 1 for code in ("LHR", "LGW", "STN")
    ]


@pytest.mark.parametrize("kind", ["integer", "minutes", "money", "time", "day", "code"])
def test_a_field_with_no_value_misses_nothing(kind):
    assert miss(predicate(kind, "==", {"day": DAYS[0], "code": "LHR"}.get(kind, 5)), [None]) == 0


@pytest.mark.parametrize(
    "op, value, actual, units",
    [
        ("==", 5, 8, 3),
        ("==", 5, 3, 2),
        ("!=", 5, 5, 1),
        ("<", 5, 5, 1),  # the nearest value passing is 4
        ("<", 5, 7, 3),
        ("<=", 5, 7, 2),
        (">", 5, 5, 1),
        (">", 5, 2, 4),
        (">=", 5, 2, 3),
        ("in", frozenset({3, 9}), 5, 2),  # the nearest value listed
        ("in", frozenset({3, 9}), 8, 1),
        ("not_in", frozenset({5}), 5, 1),  # the nearest value not listed
        ("not_in", frozenset({4, 5, 6, 7}), 5, 2),
    ],
)
def test_the_miss_is_counted_in_the_fields_units_to_the_nearest_value_passing(
    op, value, actual, units
):
    assert miss(predicate("minutes", op, value), [actual]) == units


def test_the_miss_of_a_day_is_counted_in_days():
    assert miss(predicate("day", "<=", date(2027, 5, 14)), [date(2027, 5, 16)]) == 2
    assert (
        miss(
            predicate("day", "in", frozenset({date(2027, 5, 10), date(2027, 5, 20)})),
            [date(2027, 5, 13)],
        )
        == 3
    )


def test_a_predicate_on_every_journey_sums_the_misses_of_its_journeys():
    not_early = predicate("time", ">=", 8 * 60, level="journey")

    assert miss(not_early, [7 * 60 + 30, 8 * 60, 6 * 60 + 40]) == 30 + 0 + 80


def test_a_code_counts_1_on_however_many_journeys_it_is_missed():
    from_heathrow = predicate("code", "==", "LHR", level="journey")

    assert miss(from_heathrow, ["LGW", "LHR", "STN"]) == 1
    assert miss(from_heathrow, ["LHR", "LHR"]) == 0


def test_money_counts_the_miss_as_a_percentage_of_the_predicates_value():
    assert miss(predicate("money", "<=", 50_000), [60_000]) == 20.0
    assert miss(predicate("money", "<", 50_000), [50_000]) == 0.002  # a cent, of 500.00
    # of the nearest value listed
    assert miss(predicate("money", "in", frozenset({10_000, 40_000})), [30_000]) == 25.0
    assert miss(predicate("money", "<=", 0), [700]) == 100.0  # of no amount: the whole


def test_money_midway_between_two_values_listed_counts_the_miss_against_the_lower():
    # 100.00 from both, as a percentage of 100.00, never of 300.00
    assert miss(predicate("money", "in", frozenset({10_000, 30_000})), [20_000]) == 100.0


def test_money_missed_on_several_values_counts_the_steps_against_the_last_values_whole():
    # Money is a field of the whole item in both specialists, so it is tested on one value; a
    # field of every journey would sum the steps, 100.00 and 50.00, against 400.00, the last.
    on_every_journey = predicate("money", "in", frozenset({10_000, 40_000}), level="journey")

    assert miss(on_every_journey, [20_000, 35_000]) == 37.5


def test_money_to_avoid_counts_the_miss_as_a_percentage_of_the_failing_value_itself():
    # a cent, of 400.00
    assert miss(predicate("money", "not_in", frozenset({10_000, 40_000})), [40_000]) == 0.0025
    # two cents down to the nearest value not listed, of 300.00
    assert (
        miss(predicate("money", "not_in", frozenset({29_999, 30_000, 30_001, 30_002})), [30_000])
        == 0.006667
    )


def test_each_kind_of_the_table_has_a_miss():
    values = {"integer": 3, "minutes": 3, "money": 300, "time": 3, "day": date(2027, 5, 3)}
    wanted = {"integer": 1, "minutes": 1, "money": 100, "time": 1, "day": date(2027, 5, 1)}

    missed = {
        kind: miss(predicate(kind, "<=", wanted[kind]), [values[kind]])
        for kind in KINDS
        if kind != "code"
    }

    assert missed == {"integer": 2, "minutes": 2, "money": 200.0, "time": 2, "day": 2}
    assert miss(predicate("code", "==", "KZ"), ["RL"]) == 1


def test_the_miss_of_a_field_of_a_kind_missing_from_the_table_raises():
    unknown = predicate("integer", "<=", 1)
    object.__setattr__(unknown.field, "kind", "colour")  # past the check made when it is built

    with pytest.raises(ValueError, match="colour"):
        miss(unknown, [3])
    with pytest.raises(ValueError, match="colour"):
        miss(unknown, [1])  # passing, and still of no kind known


# Every open choice measured on every concern

PRICE = Field("item", "total", "money", "the price", lambda t: t["price"])
MINUTES = Field("item", "minutes", "minutes", "the minutes", lambda t: t["minutes"])
CHANGE = Field("item", "change", "minutes", "the change of flights", lambda t: t.get("change"))
DAY = Field("item", "day", "day", "the day", lambda t: t["day"])
MISSED = "how far each soft requirement is missed"
ORDERING = "the parties' own ordering"


class Toy:
    """A specialist of two concerns, the price and the minutes, the minutes open to dismissal;
    an order key on the lowest of either repeats it."""

    def concerns(self, dismissed):
        found = [Concern("price", lambda t: t["price"]), Concern("minutes", lambda t: t["minutes"])]
        return found[:1] if "minutes" in dismissed else found

    def tested(self, predicate):
        return lambda t: [predicate.field.get(t)]

    def repeats(self, key):
        return {("total", "lower"): "price", ("minutes", "lower"): "minutes"}.get(
            (key.field.name, key.direction)
        )

    def key_value(self, key, t):
        return key.field.get(t)


def choice(price: int, minutes: int, **facts) -> dict:
    return {"price": price, "minutes": minutes, "day": date(2027, 5, 10), **facts}


def key(field: Field, direction: str = "lower") -> OrderKey:
    return OrderKey(field, direction, None, "")


def test_every_variant_of_every_open_row_is_measured_on_each_of_the_specialists_concerns():
    basic, flex, other = choice(100, 60), choice(150, 60), choice(90, 80)
    rows = [Row("A", {"BASIC": basic, "FLEX": flex}), Row("B", {"BASIC": other})]

    found = measured(rows, Wishes(), Toy())

    assert found.concerns == ["price", "minutes"]
    assert found.row_of == [0, 0, 1]  # each choice's row, by its place among the open rows
    assert found.vectors == [(100, 60), (150, 60), (90, 80)]


def test_a_concern_dismissed_by_the_parties_is_left_to_the_specialist_to_leave_out():
    found = measured([Row("A", {"BASIC": choice(100, 60)})], Wishes(dismissed=["minutes"]), Toy())

    assert (found.concerns, found.vectors) == (["price"], [(100,)])


def test_each_soft_predicate_is_a_concern_of_its_own_measured_by_its_miss():
    short = Soft("short", "low", Predicate(MINUTES, None, "<=", 60, "at most an hour"))
    cheap = Soft("cheap", "high", Predicate(PRICE, None, "<=", 100, "at most 1.00"))
    quiet = Soft("quiet", "normal", None)  # no field expresses it: no concern
    rows = [
        Row("A", {"BASIC": choice(100, 60)}),
        Row("B", {"BASIC": choice(90, 80)}),
        Row("C", {"BASIC": choice(120, 45)}),
    ]

    found = measured(rows, Wishes(soft=[short, cheap, quiet]), Toy())

    assert found.concerns == ["price", "minutes", MISSED, MISSED]
    assert found.vectors == [(100, 60, 0, 0), (90, 80, 20, 0), (120, 45, 0, 20.0)]


def test_an_order_key_repeating_a_concern_adds_none_and_another_adds_one():
    rows = [
        Row("A", {"BASIC": choice(100, 60, change=30)}),
        Row("B", {"BASIC": choice(90, 80, change=50)}),
    ]
    # the same key twice adds one
    wishes = Wishes(keys=[key(PRICE), key(CHANGE), key(MINUTES), key(CHANGE)])

    found = measured(rows, wishes, Toy())

    assert found.concerns == ["price", "minutes", ORDERING]
    assert found.vectors == [(100, 60, 30), (90, 80, 50)]


def test_an_order_key_repeating_a_concern_dismissed_or_preferring_its_higher_values_adds_one():
    rows = [Row("A", {"BASIC": choice(100, 60)}), Row("B", {"BASIC": choice(90, 80)})]
    wishes = Wishes(keys=[key(MINUTES), key(PRICE, "higher")], dismissed=["minutes"])

    found = measured(rows, wishes, Toy())

    assert found.concerns == ["price", ORDERING, ORDERING]
    # the higher the better: the value negated
    assert found.vectors == [(100, 60, -100), (90, 80, -90)]


def test_a_day_is_measured_by_its_number_and_an_absent_value_counts_as_the_best():
    later = date(2027, 5, 12)
    rows = [
        Row("A", {"BASIC": choice(100, 60, change=30)}),
        Row("B", {"BASIC": choice(90, 80, day=later)}),
        Row("C", {"BASIC": choice(95, 70, change=90)}),
    ]

    shortest = measured(rows, Wishes(keys=[key(CHANGE), key(DAY)]), Toy())
    longest = measured(rows, Wishes(keys=[key(CHANGE, "higher")]), Toy())
    none = measured(rows[1:2], Wishes(keys=[key(CHANGE)]), Toy())

    assert [vector[2:] for vector in shortest.vectors] == [
        (30, date(2027, 5, 10).toordinal()),
        (30, later.toordinal()),
        (90, date(2027, 5, 10).toordinal()),
    ]
    assert [vector[2] for vector in longest.vectors] == [-30, -90, -90]
    assert none.vectors == [(90, 80, 0)]  # no choice has a value


# The choices beaten by no other


def by_every_pair(points: list[tuple]) -> list[int]:
    def beats(q: tuple, p: tuple) -> bool:
        return all(a <= b for a, b in zip(q, p)) and any(a < b for a, b in zip(q, p))

    return [n for n, p in enumerate(points) if not any(beats(q, p) for q in points)]


def test_the_choices_beaten_by_no_other_are_those_of_a_comparison_of_every_pair():
    """Random points of one to six concerns, with many ties and exact duplicates."""
    chance = random.Random(7)
    for _ in range(300):
        count, concerns = chance.randint(0, 120), chance.randint(1, 6)
        spread = [chance.choice([1, 2, 3, 5, 50, 1000]) for _ in range(concerns)]
        points = [tuple(chance.randint(0, most) for most in spread) for _ in range(count)]
        if points and chance.random() < 0.3:
            points += [chance.choice(points) for _ in range(chance.randint(1, 10))]

        assert sorted(unbeaten(points)) == by_every_pair(points), points


def test_identical_choices_never_beat_one_another():
    assert sorted(unbeaten([(1, 2), (1, 2), (2, 1), (2, 2)])) == [0, 1, 2]
    assert sorted(unbeaten([(3, 3), (3, 3)])) == [0, 1]
    assert unbeaten([(3, 3)]) == [0] and unbeaten([]) == []


# Concerns added to the first, the price, each a function of the price and of a chance bit.
ADDED = {
    "a miss": lambda price, bit: max(0, price - 20),  # never falls as the price rises, 0 for many
    "an equal": lambda price, bit: price,
    "a doubled": lambda price, bit: 2 * price,
    "a falling": lambda price, bit: -price,
    "a rising": lambda price, bit: 2 * price + bit,  # rises with the price, a tie broken
}


@pytest.mark.parametrize("added", [[name] for name in ADDED] + [list(ADDED)], ids=", ".join)
def test_a_concern_following_another_leaves_the_choices_beaten_by_no_other_as_they_are(added):
    """Random points with concerns added to the price, the concerns in any order, with many
    ties and exact duplicates."""
    chance = random.Random(11)
    for _ in range(200):
        count, concerns = chance.randint(0, 120), chance.randint(1, 3)
        spread = [chance.choice([30, 60])] + [chance.choice([1, 2, 5, 50]) for _ in range(concerns)]
        order = chance.sample(range(len(spread) + len(added)), len(spread) + len(added))
        points = []
        for _ in range(count):
            point = [chance.randint(0, most) for most in spread]
            point += [ADDED[name](point[0], chance.randint(0, 1)) for name in added]
            points.append(tuple(point[j] for j in order))
        if points and chance.random() < 0.3:
            points += [chance.choice(points) for _ in range(chance.randint(1, 10))]

        assert sorted(unbeaten(points)) == by_every_pair(points), points


def test_a_concern_following_another_is_left_out_of_the_whole_numbers(monkeypatch):
    """The miss of a liking on the price never falls as the price rises, and the last concern
    is equal to the price: whole numbers are built for neither."""
    compared = []
    monkeypatch.setattr(
        "planner.concerns._at_most", lambda values: compared.append(values) or _at_most(values)
    )
    points = [(300, 50, 60, 300), (100, 0, 90, 100), (400, 150, 45, 400), (200, 0, 60, 200)]

    assert sorted(unbeaten(points)) == [1, 2, 3]  # the first is beaten by the last, at 200
    assert compared == [[90, 60, 60, 45]]  # the third concern alone, in the order of the price


# The cut


def measures(vectors: list[tuple], rows: list[int] | None = None) -> Measures:
    """Choices measured as given, each a row of its own where no rows are given."""
    return Measures(
        [f"concern {n}" for n in range(len(vectors[0]))], rows or list(range(len(vectors))), vectors
    )


def test_at_most_the_limit_of_rows_beaten_by_no_other_are_all_kept():
    # the last two are beaten by the second
    found = measures([(1, 9), (5, 5), (9, 1), (6, 6), (9, 9)])

    assert cut(found, 3) == ([0, 1, 2], 3)
    assert cut(found, 60) == ([0, 1, 2], 3)


def test_a_row_is_kept_for_one_choice_beaten_by_no_other():
    found = measures([(1, 9), (2, 9), (9, 1), (9, 2)], rows=[0, 0, 1, 2])

    assert cut(found, 5) == ([0, 1], 2)


def test_above_the_limit_the_best_row_on_each_concern_is_kept_first_then_the_most_balanced():
    """Six rows beaten by no other, each concern from 1 to 10: the balance of a choice is the
    sum of its measures, each scaled from 0 at the best to 1 at the worst."""
    # the last is beaten
    found = measures([(1, 10), (2, 8), (3, 6.5), (4, 5), (5, 4), (10, 1), (6, 6)])

    # The best on the first concern, the best on the second, then by balance: 7/9 and 7/9 (a
    # tie, the row listed first before the other), 7.5/9, 8/9.
    assert cut(found, 3) == ([0, 5, 3], 6)
    assert cut(found, 4) == ([0, 5, 3, 4], 6)
    assert cut(found, 5) == ([0, 5, 3, 4, 2], 6)


def test_a_tie_on_a_concern_falls_to_the_lower_price_the_first_concern():
    found = measures([(3, 1, 9), (2, 1, 10), (1, 5, 0)])

    # the cheapest, then of the two best on the second the cheaper
    assert cut(found, 2) == ([2, 1], 3)
    # the same, where the dearer of the two is the more balanced
    assert cut(measures([(3, 1, 0), (2, 1, 10), (1, 5, 5)]), 2) == ([2, 1], 3)


def test_a_tie_on_a_concern_and_on_the_price_falls_to_the_more_balanced_then_to_the_row_listed_first():
    balanced = measures([(1, 0, 10, 0), (1, 0, 0, 2), (0, 5, 20, 8)])  # balances 1.5, 1.25, and 3
    identical = measures([(1, 5), (1, 5), (5, 1), (3, 3)])

    assert cut(balanced, 2) == ([2, 1], 3)
    assert cut(identical, 1) == ([0], 4)


def test_a_limit_smaller_than_the_number_of_concerns_keeps_the_best_on_the_first_concerns_only():
    found = measures([(5, 5, 0), (5, 0, 5), (0, 5, 5)])

    assert cut(found, 2) == ([2, 1], 3)
    assert cut(found, 1) == ([2], 3)


def test_a_rows_balance_is_that_of_its_most_balanced_choice_beaten_by_no_other():
    # Rows 0 and 1 are the best on each concern. Row 2 holds the balances 0.9 and 0.8, row 3 0.85.
    found = measures([(0, 10), (10, 0), (2, 7), (4, 4), (3, 5.5)], rows=[0, 1, 2, 2, 3])

    assert cut(found, 3) == ([0, 1, 2], 4)
