"""The Front Desk's key of a coverage, and its words for the customer: the key is
the kind, with its kinds or its items sorted and each taken once, and the words are written
from the key alone, for every coverage accepted by the contract."""

from itertools import product

import pytest
from front_desk import coverage
from pydantic import TypeAdapter
from travel_agency.events.booking import Covers

COVERS = TypeAdapter(Covers)


def covers(kind: str, *parts) -> object:
    """A coverage as the contract reads it from its JSON."""
    if kind == "everything":
        return COVERS.validate_python({"kind": "everything"})
    field = "kinds" if kind == "kinds" else "items"
    return COVERS.validate_python({"kind": kind, field: list(parts)})


def every_list(of: tuple, longest: int):
    """Every list of the values given, of one to `longest` entries, in any order and with any
    repeat."""
    for length in range(1, longest + 1):
        yield from (list(each) for each in product(of, repeat=length))


def test_the_key_is_the_kind_with_its_parts_sorted_and_each_taken_once():
    assert coverage.key(covers("everything")) == ("everything", ())
    assert coverage.key(covers("kinds", "stay", "flights", "stay")) == (
        "kinds",
        ("flights", "stay"),
    )
    assert coverage.key(covers("items", 5, 4, 5)) == ("items", (4, 5))


@pytest.mark.parametrize(
    "one, other",
    [
        (("items", 5, 4, 5), ("items", 4, 5)),
        (("items", 3, 1, 2), ("items", 1, 2, 3)),
        (("kinds", "stay", "stay"), ("kinds", "stay")),
        (("kinds", "stay", "flights"), ("kinds", "flights", "stay")),
    ],
)
def test_two_coverages_differing_in_order_or_repeats_alone_have_one_key(one, other):
    assert coverage.key(covers(*one)) == coverage.key(covers(*other))


def test_a_kind_and_the_items_it_covers_are_two_keys():
    assert coverage.key(covers("kinds", "stay")) != coverage.key(covers("items", 2, 3))


@pytest.mark.parametrize(
    "written, words",
    [
        (("everything",), "the whole trip"),
        (("kinds", "flights"), "the flights"),
        (("kinds", "stay"), "the stays"),
        (("kinds", "flights", "stay"), "the flights and the stays"),
        (("items", 5), "item 5"),
        (("items", 4, 5), "items 4 and 5"),
        (("items", 1, 2, 3), "items 1, 2 and 3"),
    ],
)
def test_the_words_of_each_kind_of_coverage(written, words):
    assert coverage.words(covers(*written)) == words


def test_the_words_answer_for_every_coverage_the_contract_accepts_and_depend_on_the_key_alone():
    written = [covers("everything")]
    written += [covers("kinds", *each) for each in every_list(("flights", "stay"), 4)]
    written += [covers("items", *each) for each in every_list((1, 2, 3, 4), 4)]

    by_key: dict[tuple, str] = {}
    for each in written:
        said = coverage.words(each)
        assert said and said == by_key.setdefault(coverage.key(each), said)

    names = list(by_key.values())
    assert len(names) == len(set(names))  # no two keys share a name
    assert len(by_key) == 1 + 3 + 15  # everything; three sets of kinds; fifteen sets of items


def test_no_word_of_a_coverage_numbers_a_budget():
    for each in [covers("everything"), covers("kinds", "stay"), covers("items", 2, 3)]:
        assert "budget" not in coverage.words(each)
