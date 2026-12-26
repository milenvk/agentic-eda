"""The words sent to the Booking agent's model, tested by short rule anchors rather than full copies
of them: one clause for each rule, standing once in its text. The rules of a prompt stand in its
file, and those of a tool in the descriptions of the tool and of its arguments. The rules of
reading one wish stand in a file of their own, rendered into the scoping and the merge requests,
and in neither of their files."""

from importlib import resources
import re

import pytest
from booking_agent import prompts
from booking_agent import trip as trip_module
from booking_agent.requests import merge_request, scope_request
from booking_agent.trip import ChangedWish, GivenUpWish, Option, ReadWish, Trip
from test_requests import NAMED, NAMED_WISHES, SIX, merging, scoping
from trips import NOW

RULES: dict[str, list[tuple[str, str]]] = {
    "scope": [
        ("scope_role", "You read the wishes of the parties of a trip"),
        ("scope_separate_wishes", "Break the text into separate wishes"),
        ("scope_every_wish", "and record every one, whichever party asks it"),
        ("scope_only_the_text_states_wishes", "Only the parties' text states wishes"),
        ("scope_answer_by_a_call", "Give your answer by a call of `scope_wishes`, never as text"),
        ("scope_the_writer", "The text is written by:"),
    ],
    "merge": [
        ("merge_role", "You keep the list of the wishes of the parties of a trip"),
        ("merge_answer_by_a_call", "Give your answer by a call of `merge_wishes`, never as text"),
        ("merge_list_read_first", "Read the new words against the list first"),
        ("merge_taken_back", "A wish in force is withdrawn where the words take it back"),
        (
            "merge_said_again",
            "A wish in force said again in other words, and altered in nothing else",
        ),
        (
            "merge_keep_the_words",
            "keeps the words shown in the list, its `wish` left null, unless what it asks has changed",
        ),
        ("merge_another_partys_wish", "Another party's wish stands, even where the new words ask"),
        ("merge_stated_by_no_wish", "A wish stated by the new words and by no wish in force"),
        (
            "merge_nothing_stated",
            "New words stating no wish, and nothing about one in force, change nothing",
        ),
        (
            "merge_the_rest_stays",
            "the rest stays as the list shows it, since the words that set it are not in this",
        ),
        ("merge_only_new_words", "Only the new words state what the parties now wish"),
        (
            "merge_changed_items",
            "name in `changed` every wish in force of scope `items` that is not withdrawn",
        ),
        ("merge_the_writer", "The new words are written by:"),
    ],
    "wish_reading": [
        ("wish_reading_the_writer", '"I", "me" and "my" are the party writing'),
        ("wish_reading_we", '"We" and "us" are the party writing with the parties it speaks for'),
        (
            "wish_reading_we_not_narrowed",
            "Where the words do not say which those are, the last rule of this list decides",
        ),
        ("wish_reading_reported", "A wish reported for another party is that party's"),
        (
            "wish_reading_no_party_named",
            "Where the words do not say whose wish it is, every party asks it",
        ),
        ("wish_reading_flying_in_general", "A party's wish about flying in general applies"),
        (
            "wish_reading_across_items",
            "Several items together, or the trip as a whole: the wish has scope `trip`",
        ),
        (
            "wish_reading_several_parties",
            "A wish stated for several parties at once is each party's own",
        ),
        (
            "wish_reading_manner_of_asking",
            "by what the parties say of the wish, not by how politely or how briefly they ask",
        ),
        ("wish_reading_in_doubt", "and any wish in doubt"),
        (
            "wish_reading_words_of_strength",
            "Words saying how much a wish matters set the strength of the wish they speak of",
        ),
    ],
    "propose": [
        ("propose_answer_by_a_call", "Every answer is a call of a tool"),
        (
            "propose_code_of_a_fare",
            "The code of a fare is the item's number, the alternative's place and",
        ),
        ("propose_times", "All times are UTC"),
        ("propose_soft_limit", "A soft limit is a liking"),
        (
            "propose_weight_of_a_broken_wish",
            "What a broken wish weighs for the whole trip is yours to judge",
        ),
        ("propose_wish_on_the_whole_option", "A wish applying to the whole option takes the items"),
        ("propose_dates_line_up", "The dates of an option must line up"),
        ("propose_everything_shown", "Choose from everything shown"),
        (
            "propose_breaking_nothing_first",
            "First the options that break nothing, differing in ways the parties would notice",
        ),
        ("propose_tradeoffs", "With fewer than three of these, add tradeoffs"),
        ("propose_strength", "Weigh the wishes by the strength stated on each"),
        ("propose_compromise", "may be chosen as a compromise for a stronger wish"),
        (
            "propose_must_not_met",
            "An option not meeting a must is a tradeoff, whatever else it keeps",
        ),
        ("propose_shared_wish", "A wish held by several parties is each party's own"),
        (
            "propose_first_option_has_its_own_section",
            "the next section decides the first of them, and the rules here choose those after it",
        ),
        (
            "propose_closest_as_it_stands",
            "it is the first option as it stands, unless something said speaks",
        ),
        (
            "propose_wishes_settled_by_the_count",
            "show no broken wish, those wishes are settled there",
        ),
        (
            "propose_wishes_planning_could_not_judge",
            "speak against such a wish, since planning marks only what it could judge",
        ),
        (
            "propose_broken_wish_still_shown",
            "still shown, the count did not tell one wish from another, nor a stronger from a weaker",
        ),
        ("propose_words_not_read_by_code", "Code read no words, so check the picks against"),
        (
            "propose_look_once_after_a_replacement",
            "Only after a replacement, look once at each flight or stay given up by code",
        ),
        (
            "propose_first_option_without_the_closest",
            "Where no such combination is shown, the first option is the option approved",
        ),
        ("propose_limits_of_the_picks", "by their dates or a limit, firm or soft"),
        (
            "propose_wish_broken_when_approved",
            "speak against a pick only if the parties have raised them since: a wish already broken "
            "by the pick approved",
        ),
        (
            "propose_limit_passed_when_approved",
            "a soft limit marked in its budget's line as already passed.",
        ),
        (
            "propose_each_flight_on_its_own",
            "Each stay, and each journey's flight with its connections, is kept or replaced on its",
        ),
        (
            "propose_words_reach_only_what_they_name",
            "Words against some speak against those alone, or all of a kind where they name it",
        ),
        (
            "propose_replace_nothing_unasked",
            "they did not object to it, so replacing it is a second change",
        ),
        (
            "propose_replacement",
            "It answers what was said, or the objection stands. Of those answering it and fitting "
            "the other picks",
        ),
        (
            "propose_replacement_keeping_the_other_flights",
            "take first those keeping the item's other flights, then the closest",
        ),
        (
            "propose_order_of_the_closest",
            "the closest is found by this order, code's too, and by no other likeness",
        ),
        ("propose_closest_flights", "1. the most flights and stays kept on the same days and with"),
        (
            "propose_closest_on_other_days",
            "2. only where the parties changed the dates or a number of rooms since the approval, "
            "the most kept on other days",
        ),
        (
            "propose_closest_terms",
            "3. the same terms, counted for an item only where every journey of it keeps",
        ),
        ("propose_closest_total", "4. the lowest total."),
        (
            "propose_tell_what_was_kept",
            "Say in its rationale which flights and stays were kept, which on other days",
        ),
        (
            "propose_reasons_of_rejections",
            "Read every reason the parties gave with a rejection",
        ),
        (
            "propose_reason_no_longer_counting",
            "It stops counting where they have said otherwise since, or have since approved an "
            "option holding what it spoke against",
        ),
        (
            "propose_ask_after_a_rejection",
            "Ask them a question only where nothing shown answers it, or where their words leave",
        ),
        (
            "propose_ask",
            "Where the alternatives shown cannot be combined into any option, ask",
        ),
        ("propose_suggestions", "Name the suggestions worth their thought"),
        (
            "propose_wishes_in_force",
            "Only the wishes listed as in force are wishes of the trip",
        ),
        (
            "propose_the_approval_counted_from",
            "`before the approval` and `since the approval` are counted from their yes to it",
        ),
        (
            "propose_changes_since_the_approval",
            "What the parties said with each change since the approval, in the order said",
        ),
    ],
}

ANCHORS = [(file, rule, anchor) for file, rules in RULES.items() for rule, anchor in rules]

# Each rule of a tool, with the description holding it: the tool's own, or an argument's.
DESCRIBED: list[tuple[str, str, str]] = [
    ("scope_called_once", Trip.scope_wishes.__doc__, "so a wish left for a second call is lost"),
    (
        "merge_added",
        Trip.merge_wishes.__doc__,
        "`added` holds each wish stated by the new words and not yet in the list",
    ),
    ("merge_not_named", Trip.merge_wishes.__doc__, "named in none of the three stays as it is"),
    ("present_totals", Trip.present.__doc__, "Code adds up the total of each one and states"),
    (
        "question_permitted",
        Trip.request_clarification.__doc__,
        "Permitted where no combination can be shown",
    ),
    (
        "question_refused",
        Trip.request_clarification.__doc__,
        "A refused call asks nothing: do what its reasons say",
    ),
    (
        "wish_in_the_parties_words",
        ReadWish.model_fields["wish"].description,
        "The wish, in the parties' own words as far as possible",
    ),
    (
        "wish_asked_by",
        ReadWish.model_fields["asked_by"].description,
        "The numbers of the parties asking the wish",
    ),
    (
        "wish_strengths",
        ReadWish.model_fields["strength"].description,
        "`must`, `important`, or `nice to have`",
    ),
    (
        "changed_wish_stated_whole",
        ChangedWish.model_fields["wish"].description,
        "then the whole wish as it now stands, in the parties' own words",
    ),
    (
        "changed_wish_words_kept",
        ChangedWish.model_fields["wish"].description,
        "Null, which keeps the words in force, unless what the wish asks has changed",
    ),
    (
        "option_rationale",
        Option.model_fields["rationale"].description,
        "what it trades against the others",
    ),
    (
        "given_up_for_whom",
        GivenUpWish.model_fields["parties"].description,
        "for whom the option does not meet it",
    ),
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


@pytest.mark.parametrize(
    ("file", "anchor"),
    [(file, anchor) for file, _, anchor in ANCHORS],
    ids=[rule for _, rule, _ in ANCHORS],
)
def test_each_rule_anchor_stands_once_in_its_prompt_file(file, anchor):
    assert words(prompts.text(file)).count(words(anchor)) == 1


@pytest.mark.parametrize(
    ("description", "anchor"),
    [(description, anchor) for _, description, anchor in DESCRIBED],
    ids=[rule for rule, _, _ in DESCRIBED],
)
def test_each_rule_of_a_tool_stands_once_in_its_description(description, anchor):
    assert words(description).count(words(anchor)) == 1


def test_the_rules_of_reading_a_wish_stand_in_their_file_alone_and_in_both_requests(monkeypatch):
    """One home: each of the two files names the section by one variable and restates none of
    its rules, and each request rendered holds the section whole, once."""
    monkeypatch.setattr(trip_module, "now", lambda: NOW)
    section = prompts.render("wish_reading")
    for file in ("scope", "merge"):
        written = prompts.text(file)
        assert written.splitlines().count("{wish_reading}") == 1
        for _, anchor in RULES["wish_reading"]:
            assert words(anchor) not in words(written), f"{file} restates: {anchor}"
    scoped = scope_request(scoping(SIX))
    merged = merge_request(merging(NAMED, NAMED_WISHES, preferences="a pool"))
    assert [scoped.count(section), merged.count(section)] == [1, 1]
