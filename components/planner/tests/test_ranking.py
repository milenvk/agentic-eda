"""Unit tests for the ranking's answer as code reads it, and for code's marks on a row."""

from collections import Counter

import pytest
from pydantic import ValidationError

from planner.fields import Field, Schema
from planner.facts import Row, variant_codes
from planner.ranking import (
    LOW_MARKS_LABEL,
    RANKED_AT_MOST,
    Ranked,
    Ranking,
    broken,
    gives_up,
    listing,
    marks,
    ranking_for,
    read_ranking,
)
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
    assert variant_codes("R07", Row("a", {"BASIC": 1, "FLEX": 2})) == {
        "BASIC": "R07a",
        "FLEX": "R07b",
    }
    four = Row("a", {"BASIC": 1, "BASIC out, FLEX back": 2, "FLEX out, BASIC back": 3, "FLEX": 4})
    assert list(variant_codes("R12", four).values()) == ["R12a", "R12b", "R12c", "R12d"]
    many = Row("a", {f"fare {n}": n for n in range(28)})
    assert list(variant_codes("R01", many).values())[25:] == ["R01z", "R01aa", "R01ab"]


def test_the_answer_built_for_a_call_takes_the_codes_shown_and_no_other():
    answered = ranking_for(["R01a", "R01b", "R02a"])

    read = answered.model_validate(
        {"order": [{"code": "R01b", "gives_up": ""}, {"code": "R02a", "gives_up": "a stop"}]}
    )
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

    assert [(e.code, e.candidate, e.gives_up) for e in entries] == [
        ("R02", "b-basic", "R02a gives up"),
        ("R01", "a-flex", "R01b gives up"),
    ]
    assert dropped == Counter()


def test_a_code_never_shown_is_dropped_and_counted_and_a_row_named_twice_counts_once():
    entries, dropped = read_ranking(
        answer("R09a", "R02b", "r01a", "R01", "R01a", "R01b", " R03a "), ROWS
    )

    assert [(e.code, e.candidate) for e in entries] == [("R01", "a-basic"), ("R03", "c-mixed")]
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
        SoftText(
            text="cheap",
            importance="normal",
            predicate=PredicateText(
                level="item",
                journey=None,
                field="total",
                op="<=",
                values=["200"],
                reading="at most 200",
            ),
        ),
        SoftText(
            text="nonstop",
            importance="high",
            predicate=PredicateText(
                level="journey",
                journey=None,
                field="stops",
                op="==",
                values=["0"],
                reading="nonstop",
            ),
        ),
    ]
    wishes = read(Translation(hard=[], soft=soft, order=[], does_not_matter=[]), schema, ())

    def passes(predicate):
        return lambda t: predicate.holds(predicate.field.get(t))

    row = Row("a", {"BASIC": {"price": 15_000, "stops": 1}, "FLEX": {"price": 25_000, "stops": 1}})
    clean = Row("b", {"BASIC": {"price": 15_000, "stops": 0}})

    assert marks(row, wishes.soft, passes) == "breaks: at most 200 (FLEX only); nonstop"
    assert marks(clean, wishes.soft, passes) == "breaks: nothing"


DEAR_WITH_A_STOP = Row(
    "a", {"BASIC": {"price": 15_000, "stops": 1}, "FLEX": {"price": 25_000, "stops": 1}}
)
CHEAP_AND_NONSTOP = Row("b", {"BASIC": {"price": 15_000, "stops": 0}})


def marked(row: Row, **importance: str) -> str:
    """The marks of a row against a total of at most 200 and no stop, each of the importance
    named for its field, and one requirement of low importance in words alone."""
    price = Field("item", "total", "money", "the price", lambda t: t["price"])
    stops = Field("journey", "stops", "integer", "the stops", lambda t: t["stops"])
    schema = Schema([price, stops], journeys=1, values={("stops", 0): {0, 1}})
    tests = {
        "total": PredicateText(level="item", journey=None, field="total", op="<=", values=["200"], reading="at most 200"),
        "stops": PredicateText(level="journey", journey=None, field="stops", op="==", values=["0"], reading="nonstop"),
    }  # fmt: skip
    soft = [
        SoftText(text=field, importance=importance[field], predicate=tests[field])
        for field in importance
    ]
    soft.append(SoftText(text="a friendly crew", importance="low", predicate=None))
    wishes = read(Translation(hard=[], soft=soft, order=[], does_not_matter=[]), schema, ())
    return marks(row, wishes.soft, lambda p: lambda t: p.holds(p.field.get(t)))


def test_a_row_missing_only_a_requirement_of_low_importance_breaks_nothing_and_says_so_apart():
    assert marked(DEAR_WITH_A_STOP, stops="low") == f"breaks: nothing | {LOW_MARKS_LABEL}nonstop"


@pytest.mark.parametrize("importance", ["high", "normal"])
def test_a_row_missing_a_low_requirement_and_another_shows_each_in_its_part(importance):
    # the variants are named in either part where only some of them miss a requirement
    assert marked(DEAR_WITH_A_STOP, total=importance, stops="low") == (
        f"breaks: at most 200 (FLEX only) | {LOW_MARKS_LABEL}nonstop"
    )
    assert marked(DEAR_WITH_A_STOP, total="low", stops=importance) == (
        f"breaks: nonstop | {LOW_MARKS_LABEL}at most 200 (FLEX only)"
    )


def test_two_low_requirements_missed_stand_in_the_second_part_together():
    assert marked(DEAR_WITH_A_STOP, total="low", stops="low") == (
        f"breaks: nothing | {LOW_MARKS_LABEL}at most 200 (FLEX only); nonstop"
    )


def test_a_row_missing_no_low_requirement_has_no_second_part():
    assert marked(CHEAP_AND_NONSTOP, total="low", stops="low") == "breaks: nothing"
    assert marked(DEAR_WITH_A_STOP, stops="high") == "breaks: nonstop"


def test_each_fare_of_a_row_is_read_for_every_liking_broken_by_it_by_the_test_of_the_marks():
    price = Field("item", "total", "money", "the price", lambda t: t["price"])
    stops = Field("journey", "stops", "integer", "the stops", lambda t: t["stops"])
    schema = Schema([price, stops], journeys=1, values={("stops", 0): {0, 1}})

    def soft(field: str, op: str, value: str, reading: str, level: str) -> SoftText:
        tested = PredicateText(level=level, journey=None, field=field, op=op, values=[value], reading=reading)  # fmt: skip
        return SoftText(text=reading, importance="normal", predicate=tested)

    likings = [soft("total", "<=", "200", "at most 200", "item"), soft("stops", "==", "0", "nonstop", "journey")]  # fmt: skip
    wishes = read(Translation(hard=[], soft=likings, order=[], does_not_matter=[]), schema, ())

    def passes(predicate):
        return lambda t: predicate.holds(predicate.field.get(t))

    row = Row("a", {"BASIC": {"price": 15_000, "stops": 1}, "FLEX": {"price": 25_000, "stops": 1}})
    clean = Row("b", {"BASIC": {"price": 15_000, "stops": 0}})

    # the same test as the marks', on every fare of the row, in the order of the likings
    assert broken(row, wishes.soft_predicates(), passes) == {"BASIC": ["nonstop"], "FLEX": ["at most 200", "nonstop"]}  # fmt: skip
    assert broken(clean, wishes.soft_predicates(), passes) == {"BASIC": []}


def test_a_soft_requirement_read_in_no_words_is_named_by_its_expression():
    stops = Field("journey", "stops", "integer", "the stops", lambda t: t["stops"])
    schema = Schema([stops], journeys=1, values={("stops", 0): {0, 1}})
    unread = PredicateText(
        level="journey", journey=None, field="stops", op="==", values=["0"], reading=""
    )
    wishes = read(
        Translation(
            hard=[],
            soft=[SoftText(text="nonstop", importance="high", predicate=unread)],
            order=[],
            does_not_matter=[],
        ),
        schema,
        (),
    )
    (predicate,) = wishes.soft_predicates()

    def passes(predicate):
        return lambda t: predicate.holds(predicate.field.get(t))

    row = Row("a", {"BASIC": {"stops": 1}})
    assert marks(row, wishes.soft, passes) == "breaks: every journey stops == 0"
    assert predicate.words() == "stops (every journey stops == 0)"


# What the model says a choice gives up


def test_what_a_choice_gives_up_is_cut_at_a_word_and_the_cut_marked_without_its_punctuation():
    assert gives_up("x" * 400) == "x" * 300 + "..."  # no word to cut at: cut at the most
    cut = gives_up("stop, " * 100)
    assert cut == "stop, " * 49 + "stop..."  # never "stop,..."
    assert gives_up("  it lands late. ") == "it lands late."


# The values telling the ranking how its lines are listed: the sentences are the prompt files'


def keys(*written: tuple[str, str]):
    # fmt: off
    price = Field("item", "total", "money", "the price", lambda t: t["price"])
    departs = Field("journey", "departure_time", "time", "the time it departs", lambda t: t["departs"])
    stops = Field("journey", "stops", "integer", "the stops", lambda t: t["stops"])
    # fmt: on
    schema = Schema([price, departs, stops], journeys=1, values={})
    order = [
        KeyText(field=field, direction=direction, journey=None, reading="")
        for field, direction in written
    ]
    return read(Translation(hard=[], soft=[], order=order, does_not_matter=[]), schema, ()).keys


def test_with_no_key_the_lines_are_listed_by_day_and_no_order_of_the_parties_is_told():
    assert listing([]) == {"listed_by": "day", "own_order": "", "compared": ""}


def test_with_one_key_the_parties_order_is_told_with_its_band_and_the_field_compared_by_it():
    assert listing(keys(("total", "lower"))) == {
        "listed_by": "",
        "own_order": "by total, lower first (in bands of 2 percent)",
        "compared": "total",
    }


def test_with_two_keys_both_are_told_in_their_order():
    assert listing(keys(("departure_time", "lower"), ("stops", "lower"))) == {
        "listed_by": "",
        "own_order": (
            "by departure_time, lower first (in bands of 15 minutes), then by stops, lower first"
        ),
        "compared": "departure_time or stops",
    }


def test_a_field_of_two_keys_is_named_once_among_the_fields_compared():
    twice = listing(keys(("stops", "lower"), ("total", "lower"), ("stops", "higher")))

    assert twice["compared"] == "stops or total"
