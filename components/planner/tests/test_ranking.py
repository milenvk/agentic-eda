"""Unit tests for the ranking's answer as code reads it, and for code's marks on a row."""

from collections import Counter

import pytest
from pydantic import ValidationError

from planner.fields import Field, Schema
from planner.narrowing import Row, variant_codes
from planner.ranking import RANKED_AT_MOST, Ranked, Ranking, listing, marks, ranking_for, read_ranking
from planner.wishes import KeyText, PredicateText, SoftText, Translation, read

ROWS = {
    "R01": Row("a", {"BASIC": "a-basic", "FLEX": "a-flex"}),
    "R02": Row("b", {"BASIC": "b-basic"}),
    "R03": Row("c", {"BASIC out, FLEX back": "c-mixed"}),
}


def answer(*codes: str) -> Ranking:
    return Ranking(order=[Ranked(code=code, gives_up=f"{code} gives up") for code in codes])


# Each variant of a row has a code of its own


def test_a_variant_is_named_by_its_rows_code_and_a_letter_in_the_order_shown():
    assert variant_codes("R01", Row("a", {"BASIC": 1})) == {"BASIC": "R01a"}
    assert variant_codes("R07", Row("a", {"BASIC": 1, "FLEX": 2})) == {"BASIC": "R07a", "FLEX": "R07b"}
    four = Row("a", {"BASIC": 1, "BASIC out, FLEX back": 2, "FLEX out, BASIC back": 3, "FLEX": 4})
    assert list(variant_codes("R12", four).values()) == ["R12a", "R12b", "R12c", "R12d"]
    many = Row("a", {f"fare {n}": n for n in range(28)})
    assert list(variant_codes("R01", many).values())[25:] == ["R01z", "R01aa", "R01ab"]


def test_the_answer_built_for_a_call_takes_the_codes_shown_and_no_other():
    answered = ranking_for(["R01a", "R01b", "R02a"])

    read = answered.model_validate({"order": [{"code": "R01b", "gives_up": ""}, {"code": "R02a", "gives_up": "a stop"}]})  # fmt: skip
    assert [entry.code for entry in read.order] == ["R01b", "R02a"]
    with pytest.raises(ValidationError):
        answered.model_validate({"order": [{"code": "R03a", "gives_up": ""}]})
    with pytest.raises(ValidationError):
        answered.model_validate({"order": [{"code": "R01", "gives_up": ""}]})  # a row, not a choice
    codes = answered.model_json_schema()["$defs"]["Ranked"]["properties"]["code"]
    assert codes["enum"] == ["R01a", "R01b", "R02a"]
    assert set(Ranked.model_fields) == {"code", "gives_up"}  # no fare and no rate plan written


# The answer as code reads it


def test_the_choices_named_are_read_best_first_each_in_the_variant_of_its_code():
    entries, dropped = read_ranking(answer("R02a", "R01b"), ROWS)

    assert [(e.code, e.fare, e.candidate, e.gives_up) for e in entries] == [
        ("R02", "BASIC", "b-basic", "R02a gives up"),
        ("R01", "FLEX", "a-flex", "R01b gives up"),
    ]
    assert dropped == Counter()


def test_a_code_never_shown_is_dropped_and_counted_and_a_row_named_twice_counts_once():
    entries, dropped = read_ranking(answer("R09a", "R02b", "r01a", "R01", "R01a", "R01b", " R03a "), ROWS)

    assert [(e.code, e.fare) for e in entries] == [("R01", "BASIC"), ("R03", "BASIC out, FLEX back")]
    assert dropped == Counter({"unknown_code": 4, "repeated": 1})


def test_entries_past_the_most_ranked_are_dropped_and_counted():
    many = {f"R{n:02d}": Row(n, {"BASIC": n}) for n in range(1, 41)}

    entries, dropped = read_ranking(answer(*[f"{code}a" for code in many]), many)

    assert RANKED_AT_MOST == 30
    assert len(entries) == 30 and dropped == Counter({"past_limit": 10})


def test_no_answer_is_no_entry():
    assert read_ranking(None, ROWS) == ([], Counter())


def test_code_marks_a_row_with_each_soft_requirement_broken_naming_the_fares_where_only_some_break():
    price = Field("item", "total", "money", "the price", lambda t: t["price"])
    stops = Field("journey", "stops", "integer", "the stops", lambda t: t["stops"])
    schema = Schema([price, stops], journeys=1, values={("stops", 0): {0, 1}})
    soft = [
        SoftText(text="cheap", importance="normal", predicate=PredicateText(level="item", journey=None, field="total", op="<=", values=["200"], reading="at most 200")),  # fmt: skip
        SoftText(text="nonstop", importance="low", predicate=PredicateText(level="journey", journey=None, field="stops", op="==", values=["0"], reading="nonstop")),  # fmt: skip
    ]
    wishes = read(Translation(hard=[], soft=soft, order=[], does_not_matter=[]), schema, ())

    def passes(predicate):
        return lambda t: predicate.holds(predicate.field.get(t))

    row = Row("a", {"BASIC": {"price": 15_000, "stops": 1}, "FLEX": {"price": 25_000, "stops": 1}})
    clean = Row("b", {"BASIC": {"price": 15_000, "stops": 0}})

    assert marks(row, wishes.soft_predicates(), passes) == "breaks: at most 200 (FLEX only); nonstop"
    assert marks(clean, wishes.soft_predicates(), passes) == "breaks: nothing"


# The sentence telling the ranking how its lines are listed


def keys(*written: tuple[str, str]):
    price = Field("item", "total", "money", "the price", lambda t: t["price"])
    departs = Field("journey", "departure_time", "time", "the time it departs", lambda t: t["departs"])  # fmt: skip
    stops = Field("journey", "stops", "integer", "the stops", lambda t: t["stops"])
    schema = Schema([price, departs, stops], journeys=1, values={})
    order = [KeyText(field=field, direction=direction, journey=None, reading="") for field, direction in written]  # fmt: skip
    return read(Translation(hard=[], soft=[], order=order, does_not_matter=[]), schema, ()).keys


def test_with_no_key_the_lines_are_said_to_be_listed_by_day():
    assert listing([]) == "The lines are listed by day."


def test_with_one_key_the_lines_are_said_to_be_in_the_travellers_order_with_nothing_to_compare():
    assert listing(keys(("total", "lower"))) == (
        "The lines are in the travellers' own order, as stated above: by total, lower first (in bands of 2 percent), "  # fmt: skip
        "then by price against convenience. You need not compare the lines' total. "
        "Change the order only for what the wishes ask beyond it."
    )


def test_with_two_keys_the_sentence_names_both_in_their_order():
    assert listing(keys(("departure_time", "lower"), ("stops", "lower"))) == (
        "The lines are in the travellers' own order, as stated above: by departure_time, lower first (in bands of 15 minutes), "  # fmt: skip
        "then by stops, lower first, then by price against convenience. You need not compare the lines' departure_time or stops. "  # fmt: skip
        "Change the order only for what the wishes ask beyond it."
    )
