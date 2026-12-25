"""Each prompt file of the Booking agent, tested by short rule anchors rather than full copies of
its words. Each rule names a file, a unique rule name, and one clause standing once in that file.
The rules of reading one wish stand in a file of their own, rendered into the scoping and the
merge requests, and in neither of their files."""

from importlib import resources
import re

import pytest
from booking_agent import prompts
from booking_agent import trip as trip_module
from booking_agent.requests import merge_request, scope_request
from test_requests import NAMED, NAMED_WISHES, SIX, merging, scoping
from trips import NOW

RULES: dict[str, list[tuple[str, str]]] = {
    "scope": [
        ("scope_role", "wishes of the parties of a trip, for a travel agency"),
        ("scope_separate_wishes", "Break the text into separate wishes"),
    ],
    "merge": [
        ("merge_role", "list of the wishes of the parties of a trip"),
        (
            "merge_changed_items",
            "every wish in force of scope `items` and not in `withdrawn` is written in `changed`",
        ),
    ],
    "wish_reading": [
        ("wish_reading_named_party", "A name is that party"),
        ("wish_reading_the_writer", "are the party writing, when the request says who writes"),
        ("wish_reading_some_people", "A word for some people of the trip is the party holding"),
        ("wish_reading_we", "every party of the trip when the words do not narrow it"),
        ("wish_reading_reported", "A wish reported for another party is that party's"),
        ("wish_reading_no_party_said", "When the words do not say whose wish it is"),
        ("wish_reading_one_item", "judged by looking at one item by itself has scope `items`"),
        ("wish_reading_flying_in_general", "about flying in general applies to every ticket"),
        ("wish_reading_that_one_only", "applies to that one only"),
        ("wish_reading_several_parties", "is each party's own wish where it can be judged"),
        ("wish_reading_reason_given", "The reason given for a wish does not change where"),
        ("wish_reading_across_items", "has scope `trip`"),
        ("wish_reading_must", "`must`: the parties state it as firm"),
        ("wish_reading_nice_to_have", "`nice to have`: the parties place it below another"),
        ("wish_reading_in_doubt", "In doubt, a wish is `important`"),
        ("wish_reading_words_of_strength", "set that wish's strength: they are not a wish"),
    ],
    "propose": [
        ("propose_role", "trip options to propose to the parties, for a travel agency"),
        ("propose_code_prices", "Code prices every option you present"),
        ("propose_shared_wish", "held by several parties is each party's own"),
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
