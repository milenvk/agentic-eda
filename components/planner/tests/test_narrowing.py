"""Unit tests for the code between the two model steps, on candidates of a toy specialist.

The fork on PLANNER_RANK_ROWS, the cut above it, the parties' keys compared in bands, the
general value, and the listing of the rows for the ranking.
"""

from datetime import date

import pytest

from planner.fields import KINDS, Field, Schema
from planner.facts import Concern, Row
from planner.narrowing import Order, band, band_width, narrow
from planner.wishes import KeyText, OrderKey, PredicateText, SoftText, Translation, read

# fmt: off
PRICE = Field("item", "total", "money", "the price", lambda t: t["price"])
MINUTES = Field("item", "total_travel_minutes", "minutes", "the minutes", lambda t: t["minutes"])
DEPARTS = Field("journey", "departure_time", "time", "the time it departs", lambda t: t["departs"])
DAY = Field("journey", "day", "day", "the day it departs", lambda t: t["day"])
STOPS = Field("journey", "stops", "integer", "the stops", lambda t: t["stops"])
# fmt: on
VOCABULARY = ("stops",)


class Toy:
    """A specialist of one journey: a candidate is a dict, a row is its flight, a variant its fare.
    Its concerns are the price and the stops, the stops open to dismissal."""

    def __init__(self) -> None:
        self.valued: list[tuple] = []

    def rows(self, candidates: list[dict]) -> list[Row]:
        by: dict[str, dict] = {}
        for t in candidates:
            by.setdefault(t["flight"], {})[t["fare"]] = t
        return sorted(
            (
                Row(flight, dict(sorted(v.items(), key=lambda kv: kv[1]["price"])), listing=flight)
                for flight, v in by.items()
            ),
            key=lambda row: row.listing,
        )

    def passes(self, predicate):
        return lambda t: predicate.holds(predicate.field.get(t))

    def key_value(self, key, t):
        return key.field.get(t)

    def value(self, t, dismissed, keys):
        self.valued.append(tuple(dismissed))
        return t["price"] + (0 if "stops" in dismissed else 4_000 * t["stops"])

    def price(self, t):
        return t["price"]

    def concerns(self, dismissed):
        found = [Concern("price", lambda t: t["price"]), Concern("stops", lambda t: t["stops"])]
        return found[:1] if "stops" in dismissed else found

    def tested(self, predicate):
        return lambda t: [predicate.field.get(t)]

    def repeats(self, key):
        return "price" if (key.field.name, key.direction) == ("total", "lower") else None


def candidate(
    flight: str,
    fare="BASIC",
    price=10_000,
    minutes=120,
    departs=600,
    day=date(2027, 5, 10),
    stops=0,
) -> dict:
    return {
        "flight": flight,
        "fare": fare,
        "price": price,
        "minutes": minutes,
        "departs": departs,
        "day": day,
        "stops": stops,
    }


def schema() -> Schema:
    return Schema([PRICE, MINUTES, DEPARTS, DAY, STOPS], journeys=1, values={("stops", 0): {0, 1}})


def soft(field, op, value, importance, level="journey", text=None) -> SoftText:
    written = PredicateText(
        level=level,
        journey=None,
        field=field,
        op=op,
        values=[value],
        reading=text or f"{field} {op} {value}",
    )
    return SoftText(text=text or f"{field} {op} {value}", importance=importance, predicate=written)


def key(field, direction="lower") -> KeyText:
    return KeyText(field=field, direction=direction, journey=None, reading="")


def wishes(soft_texts=(), keys=(), dismissed=()):
    return read(
        Translation(
            hard=[], soft=list(soft_texts), order=list(keys), does_not_matter=list(dismissed)
        ),
        schema(),
        VOCABULARY,
    )


def flights(n: int, **facts) -> list[dict]:
    return [candidate(f"F{k:03d}", **facts) for k in range(n)]


# The fork, and the cut above it


def test_at_most_the_limit_every_row_goes_to_the_ranking_and_no_cut_is_made():
    toy = Toy()
    rows = toy.rows(flights(60, stops=1))
    nonstop = wishes([soft("stops", "==", "0", "high")])

    narrowed = narrow(rows, 60, nonstop, toy)

    assert len(narrowed.rows) == 60 and narrowed.open == 60
    assert narrowed.measures is None  # no cut: no choice is measured


def test_one_row_more_than_the_limit_starts_the_cut_and_every_open_choice_is_measured():
    toy = Toy()
    rows = toy.rows([candidate(f"F{k:03d}", price=10_000 + 100 * k) for k in range(61)])

    narrowed = narrow(rows, 60, wishes(), toy)

    assert narrowed.open == 61 and narrowed.unbeaten_rows == 1
    assert [row.key for row in narrowed.rows] == ["F000"]  # the cheapest beats every other
    assert narrowed.measures.concerns == ["price", "stops"]
    assert narrowed.measures.row_of == list(range(61))  # the rows beaten are measured too
    assert narrowed.measures.vectors[60] == (16_000, 0)


@pytest.mark.parametrize("importance", ["high", "normal", "low"])
def test_a_soft_predicate_of_any_importance_removes_no_row_beaten_by_no_other(importance):
    """The cheapest row breaks the liking, and the cheapest row meeting it costs far more:
    both go to the ranking, where a cutoff at the liking would remove the first."""
    toy = Toy()
    stopping = [candidate(f"S{k:03d}", stops=1, price=9_000 + 100 * k) for k in range(51)]
    nonstop = [candidate(f"N{k:03d}", price=15_000 + 100 * k) for k in range(49)]
    liked = wishes([soft("stops", "==", "0", importance)])

    narrowed = narrow(toy.rows(stopping + nonstop), 60, liked, toy)

    assert narrowed.open == 100
    assert sorted(row.key for row in narrowed.rows) == ["N000", "S000"]
    assert narrowed.measures.concerns == [
        "price",
        "stops",
        "how far each soft requirement is missed",
    ]


def test_a_row_is_kept_whole_with_its_variants_beaten_by_another():
    toy = Toy()
    candidates = [candidate(f"F{k:03d}", price=20_000 + 100 * k) for k in range(70)]
    candidates += [candidate(f"F{k:03d}", fare="FLEX", price=30_000 + 100 * k) for k in range(70)]

    narrowed = narrow(toy.rows(candidates), 60, wishes(), toy)

    assert [row.key for row in narrowed.rows] == ["F000"]
    assert list(narrowed.rows[0].variants) == ["BASIC", "FLEX"]  # FLEX is beaten by BASIC, and kept


def test_more_rows_beaten_by_no_other_than_the_limit_are_cut_to_the_limit():
    toy = Toy()
    candidates = [
        candidate("Z9", price=10_000, stops=2),
        candidate("M5", price=11_000, stops=1),
        candidate("A0", price=12_000),
    ]
    candidates += [candidate(f"F{k:03d}", price=20_000 + 100 * k, stops=2) for k in range(60)]

    narrowed = narrow(toy.rows(candidates), 2, wishes(), toy)

    assert (narrowed.open, narrowed.unbeaten_rows) == (63, 3)
    # the best on the price, and on the stops
    assert {row.key for row in narrowed.rows} == {"Z9", "A0"}


# The order: the parties' keys in bands, then the general value, then the price


@pytest.mark.parametrize(
    "field, direction, value, best, expected",
    [
        (PRICE, "lower", 10_000, 10_000, 0),
        (PRICE, "lower", 10_199, 10_000, 0),  # within 2 percent: a tie
        (PRICE, "lower", 10_200, 10_000, 1),
        (PRICE, "lower", 10_500, 10_000, 2),
        (PRICE, "lower", 10_404, 10_000, 2),  # exactly two bands, whatever the rounding
        (PRICE, "higher", 10_000, 10_500, 2),
        (PRICE, "lower", 500, 0, 1),  # a free offer is the best: any price is a band after it
        (PRICE, "lower", 0, 0, 0),
        (MINUTES, "lower", 129, 120, 0),  # within 10 minutes
        (MINUTES, "lower", 130, 120, 1),
        (DEPARTS, "lower", 614, 600, 0),  # within 15 minutes
        (DEPARTS, "lower", 615, 600, 1),
        (DEPARTS, "higher", 600, 660, 4),
        (DAY, "lower", date(2027, 5, 11), date(2027, 5, 10), 1),  # a day, exactly
        (STOPS, "lower", 1, 0, 1),
    ],
)
def test_a_key_is_compared_in_bands_counted_from_the_best_value(
    field, direction, value, best, expected
):
    (written,) = wishes(
        keys=[KeyText(field=field.name, direction=direction, journey=None, reading="")]
    ).keys
    assert band(written, value, best) == expected


def key_on(kind: str) -> OrderKey:
    """An order key on a field of one kind; a kind missing from the table is written past the
    check made when a field is built."""
    field = Field("item", "x", "integer", "a field", lambda t: t)
    object.__setattr__(field, "kind", kind)
    return OrderKey(field, "lower", None, "")


def test_each_kind_an_order_key_may_take_has_its_band_and_a_width_of_none_ties_only_equal_values():
    orderable = [kind for kind, entry in KINDS.items() if entry.orderable]

    assert {kind: band_width(key_on(kind)) for kind in orderable} == {
        "integer": None,
        "minutes": "10 minutes",
        "money": "2 percent",
        "time": "15 minutes",
        "day": None,
    }
    assert {kind: band(key_on(kind), 3, 1) for kind in ("integer", "day")} == {
        "integer": 2,
        "day": 2,
    }


@pytest.mark.parametrize("kind", ["code", "colour"])
def test_a_key_on_a_kind_with_no_band_raises(kind):
    with pytest.raises(ValueError, match=kind):
        band(key_on(kind), 3, 1)
    with pytest.raises(ValueError, match=kind):
        band_width(key_on(kind))


def test_an_absent_value_counts_as_the_best():
    (written,) = wishes(keys=[key("total_travel_minutes")]).keys
    assert band(written, None, 120) == 0

    toy = Toy()
    rows = toy.rows(
        [
            candidate("A", price=12_000, minutes=None),
            candidate("B", price=10_000, minutes=100),
            candidate("C", price=9_000, minutes=200),  # ten bands after the best
        ]
    )
    order = Order(rows, wishes(keys=[key("total_travel_minutes")]), toy)
    # A shares the best band with B, and the general value puts B first.
    assert [row.key for row in sorted(rows, key=order.row)] == ["B", "A", "C"]

    no_value = toy.rows(
        [candidate(name, price=p, minutes=None) for name, p in zip("ABC", [3, 1, 2])]
    )
    keyed = Order(no_value, wishes(keys=[key("total_travel_minutes")]), toy)
    unkeyed = Order(no_value, wishes(), toy)
    # with no value anywhere, the key orders nothing
    assert sorted(no_value, key=keyed.row) == sorted(no_value, key=unkeyed.row)


def test_the_first_key_decides_and_a_near_tie_falls_to_the_next_key():
    toy = Toy()
    candidates = [
        candidate("A", price=10_000, minutes=300),
        candidate("B", price=10_150, minutes=200),  # within 2 percent of A: a tie on price
        candidate("C", price=10_300, minutes=100),  # a band dearer
    ]
    rows = toy.rows(candidates)
    order = Order(rows, wishes(keys=[key("total"), key("total_travel_minutes")]), toy)

    assert [row.key for row in sorted(rows, key=order.row)] == ["B", "A", "C"]


def test_with_no_key_rows_are_in_order_of_the_general_value_then_the_price():
    toy = Toy()
    rows = toy.rows(
        [
            candidate("A", price=10_000, stops=1),
            candidate("B", price=12_000),
            candidate("C", price=11_000, stops=1),
            candidate("0", price=14_000),  # listed first by day, and as good as A at a higher price
        ]
    )
    order = Order(rows, wishes(), toy)

    # 120, 140 and 140 (the cheaper first), 150
    assert [row.key for row in sorted(rows, key=order.row)] == ["B", "A", "0", "C"]


def test_a_term_dismissed_by_the_parties_is_left_out_of_the_general_value():
    toy = Toy()
    rows = toy.rows([candidate("A", price=10_000, stops=1), candidate("B", price=12_000)])
    order = Order(rows, wishes(dismissed=["stops"]), toy)

    assert [row.key for row in sorted(rows, key=order.row)] == ["A", "B"]
    assert set(toy.valued) == {("stops",)}


def test_a_rows_place_is_that_of_its_best_fare():
    toy = Toy()
    rows = toy.rows(
        [
            candidate("A", price=15_000),
            candidate("A", fare="FLEX", price=9_000),
            candidate("B", price=10_000),
        ]
    )
    order = Order(rows, wishes(keys=[key("total")]), toy)

    (first, second) = sorted(rows, key=order.row)
    assert first.key == "A" and order.best(first)["fare"] == "FLEX"


# The listing: the rows go to the ranking in the parties' own order, or by day


def test_with_one_key_the_rows_go_to_the_ranking_in_its_order():
    toy = Toy()
    rows = toy.rows(
        [candidate("A", price=12_000), candidate("B", price=10_000), candidate("C", price=11_000)]
    )

    narrowed = narrow(rows, 60, wishes(keys=[key("total")]), toy)

    assert [row.key for row in narrowed.rows] == ["B", "C", "A"]


def test_with_two_keys_the_rows_go_to_the_ranking_by_the_first_a_near_tie_falling_to_the_second():
    toy = Toy()
    rows = toy.rows(
        [
            candidate("A", price=10_000, minutes=300),
            candidate("B", price=10_150, minutes=200),
            candidate("C", price=10_300, minutes=100),
        ]
    )

    narrowed = narrow(rows, 60, wishes(keys=[key("total"), key("total_travel_minutes")]), toy)

    assert [row.key for row in narrowed.rows] == ["B", "A", "C"]


def test_with_the_keys_tied_the_rows_go_to_the_ranking_by_the_general_value_then_the_price():
    toy = Toy()
    rows = toy.rows(
        [
            candidate("A", price=12_000, minutes=100),  # a general value of 12,000
            candidate("B", price=8_000, minutes=100, stops=1),  # 12,000 too, at a lower price
            candidate("C", price=11_000, minutes=105),  # 11,000, in the same band of minutes
        ]
    )

    narrowed = narrow(rows, 60, wishes(keys=[key("total_travel_minutes")]), toy)

    assert [row.key for row in narrowed.rows] == ["C", "B", "A"]


def test_with_no_key_the_rows_go_to_the_ranking_listed_by_day():
    toy = Toy()
    rows = toy.rows(
        [candidate("A", price=12_000), candidate("B", price=10_000), candidate("C", price=11_000)]
    )

    narrowed = narrow(rows, 60, wishes(), toy)

    assert [row.key for row in narrowed.rows] == ["A", "B", "C"]


# The rows kept by the cut are listed as every row is


def test_the_rows_kept_by_the_cut_are_listed_in_the_parties_order():
    toy = Toy()
    candidates = [
        candidate("A", price=10_000, minutes=300),
        candidate("B", price=11_000, minutes=200),
        candidate("C", price=12_000, minutes=100),
    ]
    candidates += [candidate(f"F{k:03d}", price=20_000 + 100 * k, minutes=400) for k in range(60)]

    narrowed = narrow(toy.rows(candidates), 30, wishes(keys=[key("total_travel_minutes")]), toy)

    # the key is a concern of its own: fewer minutes for a higher price
    assert narrowed.unbeaten_rows == 3
    assert narrowed.measures.concerns == ["price", "stops", "the parties' own ordering"]
    assert [row.key for row in narrowed.rows] == ["C", "B", "A"]  # the least minutes first


def test_with_no_key_the_rows_kept_by_the_cut_are_listed_by_day():
    toy = Toy()
    candidates = [
        candidate("Z9", price=10_000, stops=2),
        candidate("M5", price=11_000, stops=1),
        candidate("A0", price=12_000),
    ]
    candidates += [candidate(f"F{k:03d}", price=20_000 + 100 * k, stops=2) for k in range(60)]

    narrowed = narrow(toy.rows(candidates), 2, wishes(), toy)

    # the cut keeps Z9 first, for its price
    assert [row.key for row in narrowed.rows] == ["A0", "Z9"]
