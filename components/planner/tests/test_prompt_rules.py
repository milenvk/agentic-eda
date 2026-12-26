"""The words sent to the Planner's model, tested by short rule anchors rather than full copies of
them: one clause for each rule, standing once in its text. The rules of a prompt stand in its
file, and those of an answer in the descriptions of its classes. The rules of both kinds of item
are worded alike, so each stands here once and is looked for in the file of either kind."""

from importlib import resources
import re
from string import Formatter

import pytest
from planner import prompts
from planner.flights import SEARCHED_IN_PART
from planner.ranking import LOW_MARKS_LABEL, Ranked, Ranking
from planner.wishes import KeyText, PredicateText, SoftText, Translation

# The rules of both translations, each by its name and its clause
TRANSLATIONS: list[tuple[str, str]] = [
    ("task", "translate the parties' wishes into four lists for code to run"),
    ("tested_exactly", "and tests them exactly"),
    ("weighed_later", "A later step reads what remains and weighs the other wishes"),
    ("fields_listed", "The fields that code can test are listed below, one on a line"),
    ("currency", "Prices are in {currency}"),
    ("nothing_more", "Write what the wishes say and nothing more"),
    ("budget_tested_by_code", "The budget shown with the item is not yours to translate"),
    (
        "limit_stated_by_the_wishes",
        "only where the wishes themselves state one that the budget does not hold",
    ),
    ("one_list_a_wish", "Each wish goes in one list"),
    ("one_test_an_entry", "An entry of `hard` or `soft` holds one test of one field"),
    (
        "across_in_words",
        "A wish that depends on a choice made for another item, as those judged across several "
        "items do, goes in `soft` alone, in words with no test",
    ),
    (
        "across_no_figure",
        "that choice is not shown here, and any figure would be a guess",
    ),
    (
        "across_settled_by_this_item",
        "A wish under that heading that this item settles by itself is translated like any other",
    ),
    (
        "hard_firm_and_certain",
        "takes a requirement only when the parties state it as firm and you are certain which "
        "test expresses it, with no threshold of your own choosing",
    ),
    (
        "hard_label_decides",
        "A label of strength says how firm a wish is, whatever its words, since it may be newer "
        "than they are",
    ),
    ("hard_words_with_no_label", "With no label the words say it"),
    ("hard_plain_limit", "a limit stated without a hedge"),
    ("hard_plain_statement", "a plain statement of fact"),
    ("hard_no_liking", 'a liking, such as "we would rather" or "ideally", is not'),
    ("hard_not_merely_asked", "neither is something simply asked for"),
    ("hard_wrong_test", "A wrong hard test can lose the right choice for good"),
    (
        "soft_test_wherever_possible",
        "Give a requirement a test wherever a field can express it, even a vague one",
    ),
    ("soft_removes_nothing", "Code removes nothing for a soft test"),
    (
        "soft_no_test",
        "Leave the test null only where no field expresses the requirement, for a wish that "
        "depends on another item, or for a pure wish for more or less with no edge to draw",
    ),
    (
        "importance_as_emphasized",
        "high for a firm wish kept here, low for one labelled nice to have, and normal where they "
        "add none",
    ),
    (
        "importance_ranked",
        "Where they put one wish above another and neither has a label, the lowest is low, the "
        "highest high and any between normal",
    ),
    (
        "order_least_or_most",
        "takes the wishes for less or more of something with no threshold, where the parties ask "
        "for the least or the most to be had",
    ),
    ("order_above_another", "or put the wish above another"),
    ("order_next_key_decides", "decides only between those the first counts as equal"),
    (
        "order_liking",
        "stays in `soft` where it is a liking, or asks for neither the least nor the most",
    ),
    ("order_above_no_other", "and is placed above no other"),
    ("order_below_a_requirement", "where it is placed below a requirement of `soft`"),
    ("order_two_alike", "where the parties ask for two alike and put neither first"),
    ("order_next_key", "Placed directly below a key, it is the next key all the same"),
    ("open_vocabulary", "`does_not_matter` is written in these words: {vocabulary}"),
    ("open_term", "Write a word where the parties leave its term open for the whole"),
    ("open_no_weight", "Code then gives that term no weight at all"),
    ("open_wish_on_the_term", "stays in the other lists, wherever it is placed"),
    (
        "in_doubt",
        "When in doubt, leave a wish out of `hard`, `order` and `does_not_matter` and keep it in "
        "`soft`",
    ),
    ("empty_list", "A list with nothing to hold is empty, and that is a right answer"),
    ("wishes_quoted", "under the agency's headings and with its labels of strength"),
]

# The rules of both rankings, each by its name and its clause
RANKINGS: list[tuple[str, str]] = [
    ("firm_applied", "that breaks a firm requirement named below as applied"),
    ("set_aside", "is set aside instead, and named below too"),
    ("set_aside_nearest", "the nearer a row comes to it the better"),
    ("firm_not_applied", "A firm wish named in neither place has removed nothing"),
    ("code_to_name", "led by its own code, which is the one to name"),
    ("currency", "Prices are in {currency}"),
    ("marks_exact", "The marks are exact, computed by code"),
    (
        "threshold_chosen",
        "Where a wish gave no figure, the test's threshold was chosen for it, so a near miss "
        "gives up little",
    ),
    ("wishes_first", "Follow the wishes first"),
    ("weight_by_importance", "A requirement weighs as the importance shown with it below says"),
    ("best_first", "Put first what serves the parties best"),
    (
        "across_not_weighed",
        "Only a wish that depends on a choice made for another item is not yours to weigh, since "
        "that choice is not shown here",
    ),
    ("across_kept_open", "that differ in what the wish turns on, so that one of them can fit"),
    ("at_most", "at most {keep}; code places the others after yours"),
    ("reason_kept", "your words are kept as its reason"),
    ("wishes_quoted", "under the agency's headings and with its labels of strength"),
    ("requirements_read", "as read from their wishes and from the item's budget"),
    ("cut", "Left out of the list by an ordering of code alone: {cut}"),
    ("listed_by_day", "The rows are listed by {listed_by}."),
    (
        "own_order",
        "The rows are listed in the parties' own order, as stated above: {own_order}, then by "
        "price against convenience.",
    ),
    ("own_order_holds", "and the rows' {compared} need no comparing"),
    ("own_order_another_code", "name another, and the row stands where that"),
    ("order_against_the_marks", "A row moves up past another only where the one above breaks a"),
    ("order_against_a_requirement_set_aside", "a row clearly nearer to it goes first"),
    ("order_against_all_else", "All else decides only between rows equal in the order"),
    ("too_like_another", "too like one above it unnamed rather than move it down"),
]


def of(file: str, rules: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """The rules of both kinds of item under their names in one file."""
    return [(f"{file}_{rule}", anchor) for rule, anchor in rules]


RULES: dict[str, list[tuple[str, str]]] = {
    "translate_flights": [
        *of("translate_flights", TRANSLATIONS),
        ("translate_flights_offers_held", "Code holds the offers of the item's days"),
        ("translate_flights_offers_found", "Code holds the offers found for the item's days"),
        ("translate_flights_ticket", "A ticket is one airline's offer in one fare at one price"),
        (
            "translate_flights_choice",
            "one ticket, or several that together cover every journey once",
        ),
        ("translate_flights_times", "All times are UTC, and the wishes speak of the same times"),
        (
            "translate_flights_limit_a_person",
            "A limit stated for each person is multiplied by the people of the item",
        ),
        ("translate_flights_limit_with_children", "where children travel, who pay less"),
        ("translate_flights_open_hour", "`hour` for the time of day"),
        ("translate_flights_example", 'reading "every journey landing by 22:00"'),
    ],
    "translate_stays": [
        *of("translate_stays", TRANSLATIONS),
        ("translate_stays_offers_held", "every offer of every pair of dates in the stay's range"),
        ("translate_stays_choice", "A choice is one offer: one hotel's rooms"),
        (
            "translate_stays_limit_a_night",
            "A limit stated for a night or a room is multiplied by the nights asked for and the "
            "rooms of the item",
        ),
        ("translate_stays_limit_nights_not_fixed", "where the nights are not fixed"),
        (
            "translate_stays_area_never_hard",
            "A wish about an area or a feel that no field states exactly is never hard",
        ),
        (
            "translate_stays_area_by_hotels",
            "Express a wish about an area or a feel by the hotels whose areas fit it",
        ),
        (
            "translate_stays_nights_dismissed",
            "write `nights` only where the length itself is left open",
        ),
        (
            "translate_stays_fixed_nights_free_days",
            "a fixed number of nights on free days is a test of `nights`, with `day` written here",
        ),
        (
            "translate_stays_fixed_nights_example",
            'hard: level item, journey null, nights == 6, reading "six nights". order: stars, '
            'higher, journey null, reading "as many stars as possible". does_not_matter: day.',
        ),
    ],
    "rank_flights": [
        *of("rank_flights", RANKINGS),
        ("rank_flights_task", "order the choices of flights worth proposing to the parties"),
        ("rank_flights_ticket", "A ticket is one airline's offer in one fare at one price"),
        ("rank_flights_later_landing", "`+1` after a landing means that it is on the day after"),
        ("rank_flights_cheapest_way", "is already bought the cheapest way"),
        ("rank_flights_set_aside_met_by_none", "since no choice still open met them: "),
        ("rank_flights_set_aside_met_by_none_found", "though a choice not found may"),
        ("rank_flights_cheapest_way_found", "the cheapest way among the tickets found"),
        ("rank_flights_searched_in_part", f"ends with one more part, `{SEARCHED_IN_PART}`"),
        ("rank_flights_compared_with_those_found", "Compare a choice only with the others found"),
        ("rank_flights_times", "All times are UTC, and the wishes speak of the same times"),
        (
            "rank_flights_no_default",
            "neither the lowest total nor the most convenient flights win by default",
        ),
        (
            "rank_flights_days_asked_for",
            "The days asked for are the better ones, unless the wishes speak for others or leave "
            "the days open.",
        ),
        (
            "rank_flights_days_dismissed",
            "Anything shown below as not mattering, such as `day`, weighs nothing, or less than the "
            "wish placed above it.",
        ),
    ],
    "rank_stays": [
        *of("rank_stays", RANKINGS),
        ("rank_stays_task", "order the stays worth proposing to the parties"),
        ("rank_stays_total", "A total is the price of the whole stay"),
        (
            "rank_stays_no_default",
            "neither the lowest total nor the grandest hotel wins by default",
        ),
        (
            "rank_stays_dates_asked_for",
            "The dates asked for are the better ones, unless the wishes speak for others or leave "
            "the dates open.",
        ),
        (
            "rank_stays_dates_dismissed",
            "Anything shown below as not mattering, such as `day`, weighs nothing, or less than the "
            "wish placed above it.",
        ),
        (
            "rank_stays_few_rooms",
            "between two stays serving the parties alike, put the one with fewer rooms first",
        ),
    ],
    "item_wishes": [
        ("item_wishes_applying", "The parties' wishes for this item:"),
        ("item_wishes_none", "The parties have no wish for this item by itself"),
        ("item_wishes_across", "judged across several items together, not on this item alone"),
        ("item_wishes_must", "(a must, which is firm)"),
        ("item_wishes_nice", "(nice to have, a liking)"),
    ],
}

# The rules true only of a search made whole, and those true only of a search cut short: a request
# holds none of the other kind's. Only the flights' search can be cut short.
OF_A_WHOLE_SEARCH = {
    "translate_flights_offers_held",
    "rank_flights_cheapest_way",
    "rank_flights_set_aside_met_by_none",
}
OF_A_PART_SEARCH = {
    "translate_flights_offers_found",
    "rank_flights_cheapest_way_found",
    "rank_flights_searched_in_part",
    "rank_flights_compared_with_those_found",
    "rank_flights_set_aside_met_by_none_found",
}

ANCHORS = [(file, rule, anchor) for file, rules in RULES.items() for rule, anchor in rules]


def described(answer: type, field: str) -> str:
    return answer.model_fields[field].description


# Each rule of an answer, with the description holding it: a class's own, or a field's.
DESCRIBED: list[tuple[str, str, str]] = [
    ("test_run_on_every_choice", PredicateText.__doc__, "run by code on every choice"),
    ("test_level", described(PredicateText, "level"), "as listed for the field"),
    (
        "test_every_journey",
        described(PredicateText, "journey"),
        "null to test a journey field on every journey",
    ),
    ("test_field", described(PredicateText, "field"), "exactly as listed"),
    ("test_operator", described(PredicateText, "op"), "as listed for the field"),
    (
        "test_forms_of_a_value",
        described(PredicateText, "values"),
        "an amount in digits with at most two decimals and no currency",
    ),
    (
        "test_number_of_values",
        described(PredicateText, "values"),
        "One value, or one or more for in and not_in",
    ),
    (
        "test_reading_names_the_threshold",
        described(PredicateText, "reading"),
        "with any threshold chosen for it",
    ),
    ("requirement_text", described(SoftText, "text"), "short, in the parties' sense"),
    ("requirement_importance", described(SoftText, "importance"), "how much it matters"),
    (
        "requirement_no_test",
        described(SoftText, "predicate"),
        "null where no field expresses it, where it depends on another item, or where it is a "
        "pure wish for more or less",
    ),
    ("key_field", described(KeyText, "field"), "never a field of codes"),
    ("key_direction", described(KeyText, "direction"), "the value preferred"),
    (
        "key_first_journey_alone",
        described(KeyText, "journey"),
        "by a day or a time of day of the first journey alone",
    ),
    ("key_for_each_journey", described(KeyText, "journey"), "takes a key for each"),
    ("key_reading", described(KeyText, "reading"), "The wish in plain words, as read"),
    ("list_hard", described(Translation, "hard"), "tests every choice must pass"),
    (
        "list_hard_set_aside",
        described(Translation, "hard"),
        "Code sets aside one that would leave no choice",
    ),
    ("list_soft", described(Translation, "soft"), "Every other requirement of the wishes"),
    ("list_order", described(Translation, "order"), "most important first"),
    (
        "list_does_not_matter",
        described(Translation, "does_not_matter"),
        "what the parties say does not matter, or matters less than something they named",
    ),
    (
        "ranked_code",
        described(Ranked, "code"),
        "The choice's code exactly as listed, such as R01b: the row's code and the letter of the "
        "fare or rate plan chosen",
    ),
    (
        "ranked_gives_up",
        described(Ranked, "gives_up"),
        "against the choices ranked above it, in words, in one short sentence",
    ),
    ("ranking_worth_proposing", described(Ranking, "order"), "The choices worth proposing"),
    ("ranking_one_code_a_row", described(Ranking, "order"), "Best first, one code a row at most"),
]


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
    names = [rule for _, rule, _ in ANCHORS] + [rule for rule, _, _ in DESCRIBED]
    assert len(set(names)) == len(names)


def request_text(file: str, whole: bool) -> str:
    """A prompt as a request holds it, on a search made whole or cut short, each variable shown as
    its own slot. The template of the wishes is not rendered as a prompt: its text is the file's."""
    if file == "item_wishes":
        return prompts.text(file)
    slots = {slot for _, slot, _, _ in Formatter().parse(prompts.text(file)) if slot}
    values = {slot: f"{{{slot}}}" for slot in slots}
    if whole and "cut_short" in slots:
        values["cut_short"] = ""
    return prompts.render(file, **values, whole_search=whole, part_search=not whole)


@pytest.mark.parametrize(
    ("file", "rule", "anchor"), ANCHORS, ids=[rule for _, rule, _ in ANCHORS]
)
def test_each_rule_stands_once_in_every_request_it_is_true_of_and_in_no_other(file, rule, anchor):
    for whole, untrue in ((True, OF_A_PART_SEARCH), (False, OF_A_WHOLE_SEARCH)):
        times = words(request_text(file, whole)).count(words(anchor))
        assert times == (0 if rule in untrue else 1), "whole" if whole else "cut short"


@pytest.mark.parametrize("file", ["rank_flights", "rank_stays"])
def test_the_label_written_by_code_before_the_low_marks_stands_once_in_the_legend_of_a_ranking(
    file,
):
    _, after = prompts.text(file).split("\n## How to read the list\n")
    legend = after.split("\n## ")[0]

    assert words(legend).count(words(LOW_MARKS_LABEL)) == 1


@pytest.mark.parametrize(
    ("description", "anchor"),
    [(description, anchor) for _, description, anchor in DESCRIBED],
    ids=[rule for rule, _, _ in DESCRIBED],
)
def test_each_rule_of_an_answer_stands_once_in_its_description(description, anchor):
    assert words(description).count(words(anchor)) == 1
