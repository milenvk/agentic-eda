"""Each prompt file of the Planner, tested by short rule anchors rather than full copies of its
words. Each rule names a file, a unique rule name, and one clause standing once in that file."""

from importlib import resources
import re

import pytest
from planner import prompts

RULES: dict[str, list[tuple[str, str]]] = {
    "translate_flights": [
        ("translate_flights_role", "flights of one or more journeys. Code holds every offer"),
        (
            "translate_flights_ticket",
            "A TICKET is one airline's offer in one fare at one price",
        ),
        (
            "translate_flights_candidate",
            "one ticket or several, together covering every journey once",
        ),
        (
            "translate_flights_low_importance",
            "is LOW: the later step is shown that it matters less.",
        ),
        (
            "translate_flights_budget_no_filter",
            "write no predicate and no order key from it",
        ),
        (
            "translate_flights_travel_day",
            "Times of day run from 04:00 to 03:59 the next morning: "
            "a landing at 01:30 is late at night, never early in the morning.",
        ),
    ],
    "translate_stays": [
        ("translate_stays_role", "every offer of every pair of dates of the stay's range"),
        (
            "translate_stays_low_importance",
            "is LOW: the later step is shown that it matters less.",
        ),
        (
            "translate_stays_nights_dismissed",
            "nights: the LENGTH of the stay, written ONLY where the parties say that the number of "
            "nights does not matter or matters less",
        ),
        (
            "translate_stays_fixed_nights_free_days",
            'A fixed number of nights on free days ("five nights, any five in the range") is not '
            "nights: the nights are a predicate (nights == 5), and the days are free (day).",
        ),
        (
            "translate_stays_budget_no_filter",
            "write no predicate and no order key from it",
        ),
        ("translate_stays_examples_heading", "Five examples:"),
        (
            "translate_stays_five_nights_example",
            '- "Five nights, any five in the range; as cheap as it gets." -> hard: '
            'nights == 5, reading "five nights". order: total, lower, reading "as cheap as it '
            'gets". does_not_matter: day.',
        ),
    ],
    "rank_flights": [
        ("rank_flights_role", "order the choices of flights worth proposing to the parties"),
        (
            "rank_flights_ticket",
            "A ticket is one airline's offer in one fare at one price",
        ),
        (
            "rank_flights_fare_by_code",
            "the fare you choose for it, named by its code exactly as listed, such as `R01b` (one "
            "code a row at most),",
        ),
        (
            "rank_flights_days_asked_for",
            '- Unless the parties say that the days do not matter ("day" among what they say '
            "does not matter, below), the days asked for are the better days where nothing in "
            "the wishes speaks for other days. Where they say so, a choice on other days is as "
            "good as one on the days asked for.",
        ),
        ("rank_flights_listed_by_day", "The lines are listed by {listed_by}."),
        (
            "rank_flights_own_order",
            "The lines are in the parties' own order, as stated above: {own_order}, then by price "
            "against convenience. You need not compare the lines' {compared}.",
        ),
        (
            "rank_flights_beyond_the_order",
            "Change the order only for what the wishes ask beyond it.",
        ),
        ("rank_flights_answer_codes", "Answer with the codes exactly as listed."),
    ],
    "rank_stays": [
        ("rank_stays_role", "order the stays worth proposing to the parties"),
        (
            "rank_stays_rate_plan_by_code",
            "the rate plan you choose for it, named by its code exactly as listed, such as `R01b` "
            "(one code a row at most),",
        ),
        (
            "rank_stays_dates_asked_for",
            '- Unless the parties say that the dates do not matter ("day" among what they say '
            "does not matter, below), the dates asked for are the better dates where nothing in "
            "the wishes speaks for other dates. Where they say so, a stay on other dates is as "
            "good as one on the dates asked for.",
        ),
        ("rank_stays_listed_by_day", "The lines are listed by {listed_by}."),
        (
            "rank_stays_own_order",
            "The lines are in the parties' own order, as stated above: {own_order}, then by price "
            "against convenience. You need not compare the lines' {compared}.",
        ),
        (
            "rank_stays_beyond_the_order",
            "Change the order only for what the wishes ask beyond it.",
        ),
        ("rank_stays_answer_codes", "Answer with the codes exactly as listed."),
    ],
    "item_wishes": [
        ("item_wishes_applying", "wishes that apply to this item:"),
        ("item_wishes_none", "No wish of the parties"),
        ("item_wishes_across", "judged across several items together"),
        ("item_wishes_must", "(a must)"),
        ("item_wishes_nice", "(nice to have)"),
    ],
}

ANCHORS = [(file, rule, anchor) for file, rules in RULES.items() for rule, anchor in rules]


def words(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def shipped_prompt_files() -> set[str]:
    return {
        entry.name.removesuffix(".v1.md")
        for entry in resources.files(prompts).iterdir()
        if entry.name.endswith(".v1.md")
    }


def test_every_prompt_file_holds_its_rules_and_every_rule_has_one_name():
    assert set(RULES) == shipped_prompt_files()
    assert all(RULES.values())
    names = [rule for _, rule, _ in ANCHORS]
    assert len(set(names)) == len(names)


@pytest.mark.parametrize(
    ("file", "anchor"),
    [(file, anchor) for file, _, anchor in ANCHORS],
    ids=[rule for _, rule, _ in ANCHORS],
)
def test_each_rule_anchor_stands_once_in_its_prompt_file(file, anchor):
    assert words(prompts.text(file)).count(words(anchor)) == 1
