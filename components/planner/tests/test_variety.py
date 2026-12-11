"""Unit tests for the plan's places filled for variety, on choices of a toy specialist.

The balance ordering the open rows, the coverage of each axis in turn, the next best not a
near copy, and the places left in the plan.
"""

from planner.concerns import Measures
from planner.facts import Row
from planner.variety import balanced, fill


class Toy:
    """A specialist of two axes of variety, the time of day first, then the airline. A near
    copy flies with the same airline at a price within 5 of the other's."""

    def variety(self, t):
        return [{t["time"]}, {t["airline"]}]

    def near_copy(self, t, other):
        return t["airline"] == other["airline"] and abs(t["price"] - other["price"]) <= 5


def choice(name: str, time: str = "morning", airline: str = "WW", price: int = 100) -> dict:
    return {"name": name, "time": time, "airline": airline, "price": price}


def names(choices: list[dict]) -> list[str]:
    return [t["name"] for t in choices]


PLACED = [choice("P")]  # the plan so far: one choice in the morning, with WW, at 100


# The balance: the open rows, the most balanced first


def measures(vectors: list[tuple], rows: list[int]) -> Measures:
    return Measures([f"concern {n}" for n in range(len(vectors[0]))], rows, vectors)


def rows_of(*keys: str) -> list[Row]:
    return [Row(key, {}) for key in keys]


def test_the_open_rows_are_ordered_by_the_sum_of_their_measures_each_scaled_from_the_best_to_the_worst():
    rows = rows_of("A", "B", "C", "D")
    # balances 1, 1, 0.8, and 1.1
    found = measures([(0, 10), (10, 0), (4, 4), (2, 9)], [0, 1, 2, 3])

    # a tie: the row listed first
    assert [row.key for row in balanced(rows, found)] == ["C", "A", "B", "D"]


def test_the_measures_are_scaled_over_every_open_choice_a_choice_beaten_by_another_included():
    """Among A and B alone, each the best on one concern, the balances tie at 1. C is beaten by
    A, and its price stretches the scale: B, close to A on the price, is the more balanced."""
    rows = rows_of("A", "B", "C")

    assert [row.key for row in balanced(rows[:2], measures([(0, 4), (2, 0)], [0, 1]))] == ["A", "B"]
    assert [row.key for row in balanced(rows, measures([(0, 4), (2, 0), (10, 4)], [0, 1, 2]))] == [
        "B",
        "A",
        "C",
    ]


def test_a_rows_balance_is_that_of_its_most_balanced_choice():
    rows = rows_of("A", "B")
    # row A holds the balance 0.35, row B 2 and 0
    found = measures([(3, 3), (10, 10), (1, 2)], [0, 1, 1])

    assert [row.key for row in balanced(rows, found)] == ["B", "A"]


# Coverage: one row for each value of an axis missing from the plan, the axes taking turns


def test_a_value_missing_from_the_plan_is_added_by_the_most_balanced_row_holding_it():
    others = [
        choice("A", "evening", price=110),
        choice("B", "evening", price=120),
        choice("C", "noon", price=130),
    ]

    added, covered = fill(PLACED, others, 3, Toy())

    # the evening by A, before B; B adds no value, and no place is left for it
    assert names(added) == ["A", "C"]
    assert covered


def test_the_axes_take_turns_in_the_specialists_order():
    others = [
        choice("A", airline="LC", price=110),
        choice("B", "noon", price=120),
        choice("C", airline="RL", price=130),
        choice("D", "evening", price=140),
    ]

    added, covered = fill(PLACED, others, 64, Toy())

    # a time of day, an airline, a time of day, an airline
    assert names(added) == ["B", "A", "D", "C"]
    assert covered


def test_a_value_covered_meanwhile_by_the_row_of_another_axis_is_skipped():
    others = [
        choice("A", "noon", "LC", 110),
        choice("B", "evening", price=120),
        choice("C", airline="RL", price=130),
    ]

    added, covered = fill(PLACED, others, 64, Toy())

    # noon by A, which flies with LC too: the airlines' turn goes to RL
    assert names(added) == ["A", "C", "B"]
    assert covered


def test_the_turns_stop_when_no_place_is_left_and_the_values_left_out_are_told():
    others = [
        choice("A", airline="LC", price=110),
        choice("B", "noon", price=120),
        choice("C", airline="RL", price=130),
        choice("D", "evening", price=140),
    ]

    added, covered = fill(PLACED, others, 3, Toy())

    assert names(added) == ["B", "A"]
    assert not covered  # the evening and RL are left out


def test_the_last_place_taken_by_the_last_value_missing_leaves_none_out():
    others = [choice("A", airline="LC", price=110), choice("B", "noon", price=120)]

    assert fill(PLACED, others, 3, Toy()) == ([others[1], others[0]], True)


# Then the next best: the other rows by balance, a near copy of a choice of the plan skipped


def test_once_every_value_is_covered_the_next_most_balanced_rows_follow_without_the_near_copies():
    """A is a near copy of P, placed before the fill, and C of B, added by it. D is added first,
    for its time of day, and only once."""
    others = [
        choice("A", price=104),
        choice("B", price=106),
        choice("C", price=109),
        choice("D", "noon", price=200),
        choice("E", price=112),
    ]

    added, covered = fill(PLACED, others, 64, Toy())

    assert names(added) == ["D", "B", "E"]
    assert covered


def test_the_next_best_stop_when_no_place_is_left():
    others = [
        choice("A", price=104),
        choice("B", price=106),
        choice("C", price=109),
        choice("D", "noon", price=200),
        choice("E", price=112),
    ]

    added, covered = fill(PLACED, others, 3, Toy())

    assert names(added) == ["D", "B"]
    assert covered


# No place left, and no row open beyond those placed


def test_a_plan_with_no_place_left_is_filled_with_nothing():
    others = [choice("A", "noon", price=110)]

    assert fill(PLACED, others, 1, Toy()) == ([], False)  # noon is left out
    # more placed than the plan holds
    assert fill(PLACED + [choice("Q", price=300)], others, 1, Toy()) == ([], False)


def test_with_no_other_row_open_nothing_is_added_and_nothing_is_left_out():
    assert fill(PLACED, [], 64, Toy()) == ([], True)


# The places kept for the bases not yet in the plan


def row(choice: dict) -> str:
    """A toy choice's row: its name, a variant of a row being named after it, as "A fare"."""
    return choice["name"].split()[0]


def test_the_fill_leaves_free_a_place_for_each_basis_not_yet_in_the_plan():
    others = [choice("A", "noon", price=110), choice("B", "evening", price=120)]
    basis = choice("X", "night", "LC", price=90)  # placed after the fill

    added, covered = fill(PLACED, others, 3, Toy(), then=[basis], row=row)

    assert names(added) == ["A"]  # three places: P, A, and the basis's
    assert not covered  # the evening is left out


def test_a_row_of_a_basis_added_by_the_fill_takes_its_own_place():
    others = [choice("X", "noon", price=110), choice("B", "evening", price=120)]
    basis = choice("X fare", "noon", price=90)  # another variant of row X

    added, covered = fill(PLACED, others, 3, Toy(), then=[basis], row=row)

    assert names(added) == ["X", "B"]  # X's place was kept for it: the places are full
    assert covered


def test_whether_every_value_missing_is_in_the_plan_is_decided_with_the_bases_placed():
    others = [choice("A", "noon", price=110), choice("B", "evening", price=120)]
    basis = choice("X", "evening", "LC", price=90)  # it brings the evening, and LC

    added, covered = fill(PLACED, others, 3, Toy(), then=[basis], row=row)

    assert names(added) == ["A"]
    assert covered  # the evening is in the plan, by the basis's row
