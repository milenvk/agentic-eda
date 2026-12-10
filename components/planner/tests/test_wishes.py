"""Unit tests for the schema of fields and the reading of the translation's answer.

The model writes every value as text; code parses it by the field's type and checks each
predicate and each order key against the schema. One not fitting is dropped and counted,
never repaired.
"""

from datetime import date

import pytest

from planner.fields import Field, Schema, parse
from planner.narrowing import band_words
from planner.wishes import KeyText, PredicateText, SoftText, Translation, read

DISMISSABLE = ("day", "nights", "hour", "stops", "travel_time")

# fmt: off
STOPS = Field("journey", "stops", "integer", "the stops on the way", lambda part: part["stops"])
LAYOVER = Field("journey", "shortest_layover_minutes", "minutes", "the shortest change", lambda part: part["layover"])
DEPARTS = Field("journey", "departure_time", "time", "the time of day it departs", lambda part: part["departs"])
DAY = Field("journey", "day", "day", "the day it departs", lambda part: part["day"])
AIRLINE = Field("journey", "airline", "code", "the airline", lambda part: part["airline"])
TOTAL = Field("item", "total", "money", "the price of every ticket together", lambda candidate: candidate["total"])
NIGHTS = Field("item", "nights", "integer", "the nights away", lambda candidate: candidate["nights"])
# fmt: on


def schema() -> Schema:
    values = {
        ("stops", 0): {0, 1},
        ("stops", 1): {0, 1},
        ("shortest_layover_minutes", 0): {50, 90},
        ("shortest_layover_minutes", 1): {75},
        ("departure_time", 0): {360, 840},
        ("departure_time", 1): {420, 1200},
        ("day", 0): {date(2027, 5, 9), date(2027, 5, 10)},
        ("day", 1): {date(2027, 5, 17)},
        ("airline", 0): {"KZ", "RL"},
        ("airline", 1): {"KZ", "NV"},
        ("total", None): {45_000, 190_000},
        ("nights", None): {7, 8},
    }
    return Schema([STOPS, LAYOVER, DEPARTS, DAY, AIRLINE, TOTAL, NIGHTS], journeys=2, values=values)


def predicate(
    field, op="==", values=("0",), level="journey", journey=None, reading=""
) -> PredicateText:
    return PredicateText(
        level=level, journey=journey, field=field, op=op, values=list(values), reading=reading
    )


def translation(hard=(), soft=(), order=(), does_not_matter=()) -> Translation:
    return Translation(
        hard=list(hard), soft=list(soft), order=list(order), does_not_matter=list(does_not_matter)
    )


def hard(*predicates):
    return read(translation(hard=predicates), schema(), DISMISSABLE)


# Values, parsed by type from text


@pytest.mark.parametrize(
    "field, text, value",
    [
        (STOPS, "1", 1),
        (STOPS, " 0 ", 0),
        (LAYOVER, "60", 60),
        (DEPARTS, "07:30", 450),
        (DEPARTS, "24:00", 1440),
        # the travel day starts at 04:00: before it, the night before's
        (DEPARTS, "03:59", 1440 + 239),
        (DEPARTS, "00:00", 1440),
        (DEPARTS, "04:00", 240),
        (DAY, "2027-05-10", date(2027, 5, 10)),
        (TOTAL, "450.5", 45_050),  # money in cents
        (TOTAL, "1,200", 120_000),
        (AIRLINE, "KZ", "KZ"),
    ],
)
def test_a_value_is_parsed_from_text_by_the_fields_type(field, text, value):
    assert parse(field, text, schema().codes(field)) == value


@pytest.mark.parametrize(
    "field, text",
    [
        (STOPS, "two"),
        (STOPS, "1.5"),
        (STOPS, "-1"),
        (LAYOVER, "an hour"),
        (DEPARTS, "25:00"),
        (DEPARTS, "25:10"),  # past 24:00
        (DEPARTS, "07:60"),
        (DEPARTS, "7.30"),
        (DAY, "2027-02-30"),
        (DAY, "10 May"),
        (TOTAL, "cheap"),
        (TOTAL, "450.123"),
        (AIRLINE, "XX"),  # no offer of the window is of that airline
        (AIRLINE, "kz"),  # a code is written exactly as listed
    ],
)
def test_a_value_not_of_the_fields_type_is_none(field, text):
    assert parse(field, text, schema().codes(field)) is None


# Hard predicates: each way of being invalid


def test_a_valid_predicate_is_kept_with_its_value_in_codes_terms():
    wishes = hard(
        predicate("stops", "==", ["0"], journey=None, reading="nonstop"),
        predicate("departure_time", ">=", ["10:00"], journey=1, reading="no early flight out"),
        predicate("airline", "not_in", ["RL", "NV"]),
        predicate("total", "<=", ["900"], level="item"),
    )

    stops, departs, airline, total = wishes.hard
    assert (stops.field, stops.journey, stops.op, stops.value) == (STOPS, None, "==", 0)
    assert (departs.journey, departs.value) == (0, 600)  # journey 1 is the first, index 0
    assert airline.value == frozenset({"RL", "NV"})
    assert total.value == 90_000
    assert stops.expression() == "every journey stops == 0"
    assert departs.expression() == "journey 1 departure_time >= 10:00"
    assert total.expression() == "total <= 900.00"
    assert departs.words() == "no early flight out (journey 1 departure_time >= 10:00)"
    assert not wishes.dropped


@pytest.mark.parametrize(
    "written, why",
    [
        (predicate("seats"), "unknown_field"),
        (predicate("stops", level="item"), "wrong_level"),
        (predicate("total", "<=", ["900"], level="journey"), "wrong_level"),
        (predicate("stops", journey=0), "bad_journey"),
        (predicate("stops", journey=3), "bad_journey"),  # the item has two journeys
        (predicate("total", "<=", ["900"], level="item", journey=1), "bad_journey"),
        (predicate("stops", "=", ["0"]), "unknown_op"),
        (predicate("stops", "between", ["0", "1"]), "unknown_op"),
        (predicate("airline", "<", ["KZ"]), "op_not_for_field"),
        (predicate("stops", "==", ["none"]), "bad_value"),
        (predicate("stops", "==", ["0", "1"]), "bad_value"),  # one value for a comparison
        (predicate("stops", "==", []), "bad_value"),
        (predicate("stops", "in", []), "bad_value"),
        (predicate("airline", "in", ["KZ", "XX"]), "bad_value"),
        (predicate("day", "==", ["2027-05-32"]), "bad_value"),
    ],
)
def test_a_predicate_not_fitting_the_schema_is_dropped_and_counted_never_repaired(written, why):
    wishes = hard(written, predicate("stops", "<=", ["1"]))

    assert [p.expression() for p in wishes.hard] == ["every journey stops <= 1"]  # the other kept
    assert wishes.dropped == {f"hard {why}": 1}
    assert wishes.invalid == 1


def test_a_value_is_never_repaired():
    wishes = hard(
        predicate("departure_time", ">=", ["10"]), predicate("total", "<=", ["$900"], level="item")
    )

    assert wishes.hard == []
    assert wishes.dropped == {"hard bad_value": 2}


def test_a_predicate_holds_where_the_field_has_no_value():
    (layover,) = hard(predicate("shortest_layover_minutes", ">=", ["60"])).hard

    assert layover.holds(None)  # a nonstop flight has no change, so a change of an hour holds
    assert layover.holds(75) and not layover.holds(50)


# Soft requirements


def test_a_soft_requirement_keeps_its_text_and_importance_and_its_predicate_where_valid():
    wishes = read(
        translation(
            soft=[
                SoftText(
                    text="no tight connections",
                    importance="high",
                    predicate=predicate(
                        "shortest_layover_minutes", ">=", ["60"], reading="an hour to change"
                    ),
                ),
                SoftText(text="a cheap ticket", importance="Normal", predicate=None),
                SoftText(
                    text="not too late",
                    importance="urgent",
                    predicate=predicate("arrival", "<=", ["22:00"]),
                ),
                SoftText(text="", importance="low", predicate=None),
            ]
        ),
        schema(),
        DISMISSABLE,
    )

    layover, cheap, late = wishes.soft
    assert (layover.text, layover.importance, layover.predicate.value) == (
        "no tight connections",
        "high",
        60,
    )
    assert (cheap.importance, cheap.predicate) == ("normal", None)
    # An importance not among high, normal, and low is read as normal; an invalid predicate
    # leaves the requirement as text alone; an empty requirement is dropped. Each is counted.
    assert (late.importance, late.predicate) == ("normal", None)
    assert wishes.dropped == {
        "soft unknown_importance": 1,
        "soft unknown_field": 1,
        "soft empty": 1,
    }
    # Of the three, only the predicate not fitting the schema is invalid.
    assert wishes.invalid == 1


def test_a_soft_requirement_with_no_text_takes_its_predicates_reading():
    wishes = read(
        translation(
            soft=[
                SoftText(
                    text="",
                    importance="low",
                    predicate=predicate("stops", "==", ["0"], reading="nonstop"),
                )
            ]
        ),
        schema(),
        DISMISSABLE,
    )

    (nonstop,) = wishes.soft
    assert (nonstop.text, nonstop.importance, nonstop.predicate.value) == ("nonstop", "low", 0)
    assert not wishes.dropped


# Order keys


def test_a_valid_order_key_is_kept_with_its_band():
    wishes = read(
        translation(
            order=[
                KeyText(
                    field="total", direction="lower", journey=None, reading="the cheaper the better"
                ),
                KeyText(
                    field="departure_time",
                    direction="Higher",
                    journey=2,
                    reading="a late flight home",
                ),
                KeyText(
                    field="shortest_layover_minutes",
                    direction="higher",
                    journey=None,
                    reading="room to change",
                ),
                KeyText(field="day", direction="lower", journey=1, reading="as early as can be"),
            ]
        ),
        schema(),
        DISMISSABLE,
    )

    total, late, room, early = wishes.keys
    assert (total.field, total.direction, total.journey, band_words(total)) == (
        TOTAL,
        "lower",
        None,
        "2 percent",
    )
    assert (late.direction, late.journey, band_words(late)) == ("higher", 1, "15 minutes")
    assert band_words(room) == "10 minutes"
    assert band_words(early) == "exactly"
    assert total.words() == "the cheaper the better (total, lower first)"
    assert late.words() == "a late flight home (journey 2 departure_time, higher first)"


@pytest.mark.parametrize(
    "written, why",
    [
        (KeyText(field="price", direction="lower", journey=None, reading=""), "unknown_field"),
        (KeyText(field="airline", direction="lower", journey=None, reading=""), "field_of_codes"),
        (KeyText(field="total", direction="cheaper", journey=None, reading=""), "bad_direction"),
        (KeyText(field="total", direction="lower", journey=1, reading=""), "bad_journey"),
        (KeyText(field="stops", direction="lower", journey=5, reading=""), "bad_journey"),
    ],
)
def test_an_order_key_not_fitting_the_schema_is_dropped_and_counted(written, why):
    wishes = read(translation(order=[written]), schema(), DISMISSABLE)

    assert wishes.keys == []
    assert wishes.dropped == {f"order {why}": 1}


# What does not matter


def test_what_does_not_matter_is_read_from_the_vocabulary_alone_each_word_once():
    wishes = read(
        translation(does_not_matter=["Day", "travel time", "day", "comfort"]), schema(), DISMISSABLE
    )

    assert wishes.dismissed == ["day", "travel_time"]
    assert wishes.dropped == {"does_not_matter outside_the_vocabulary": 1}
    assert wishes.invalid == 1  # counted with the predicates and the keys dropped


def test_no_translation_is_no_filter_no_key_and_nothing_dismissed():
    wishes = read(None, schema(), DISMISSABLE)

    assert (wishes.hard, wishes.soft, wishes.keys, wishes.dismissed) == ([], [], [], [])
    assert wishes.invalid == 0


# The schema as the translation reads it


def test_the_schema_is_shown_with_each_fields_type_operators_and_values_by_journey():
    text = schema().text("USD")

    assert (
        "- stops (level journey; a whole number; ops == != < <= > >= in not_in): "
        "the stops on the way. Values: 0, 1."
    ) in text
    assert (
        "- departure_time (level journey; a time of day HH:MM, UTC; "
        "ops == != < <= > >= in not_in): the time of day it departs. Values: journey 1: "
        "06:00 to 14:00; journey 2: 07:00 to 20:00."
    ) in text
    assert (
        "Values: journey 1: 2027-05-09 (Sun), 2027-05-10 (Mon); journey 2: 2027-05-17 (Mon)."
        in text
    )
    assert "- airline (level journey; a code; ops == != in not_in)" in text
    assert (
        "- total (level item; an amount in USD; ops == != < <= > >= in not_in): "
        "the price of every ticket together. Values: 450.00 to 1,900.00."
    ) in text
    assert "- shortest_layover_minutes (level journey; a number of minutes;" in text
