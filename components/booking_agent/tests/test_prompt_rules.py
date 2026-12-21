"""Each prompt file of the Booking agent, tested by short rule anchors rather than full copies of
its words. Each rule names a file, a unique rule name, and one clause standing once in that file."""

from importlib import resources
import re

import pytest
from booking_agent import prompts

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
