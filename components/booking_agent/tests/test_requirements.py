"""`revised` and the list of suggestions, with every expected result written by hand."""

from decimal import Decimal
from types import SimpleNamespace

import pytest
from booking_agent import requirements as requirements_module
from booking_agent.requirements import (
    FewerRooms,
    MovedLimit,
    MovedLimits,
    WiderJourney,
    WiderStayEnd,
    WithoutWish,
    budget_name,
    budget_on,
    covered,
    coverage,
    dates_or_rooms_changed,
    limit_passed,
    moved_limits,
    passed_and_unchanged,
    revised,
    rooms,
    suggestions,
    wishes_stated_since,
)
from conftest import ANNA, DAVID, J, P, budget, d, flights, limit, stay, trip, usd
from travel_agency.events.booking import BrokenLimit, Items, WholeTrip, Wish
from travel_agency.events.planning import Money


def no_check(requirements):
    return None


def listed(requirements, wishes=(), sums=None, check=no_check):
    return suggestions(requirements, wishes=list(wishes), nearest_sums=sums, check=check)


# Anna and David fly out on the 10th and home on the 14th, to a stay of two rooms; Anna alone
# then stays from the 20th to the 22nd with no journey, with a range of her own at the end.
LISBON = trip(
    flights(1, [P(ANNA), P(DAVID)], J(10, 1, 1), J(14, 3, 2)),
    stay(2, [P(ANNA), P(DAVID)], 10, 14, rooms=2),
    stay(3, [P(ANNA)], 20, 22, earliest_check_out=21, latest_check_out=23),
    budgets=[
        budget(at_most=limit(3000)),
        budget("stay", at_least=limit(800, firm=False)),
    ],
)
WISHES = [
    Wish(
        id="w1",
        words="a quiet hotel",
        asked_by=[ANNA, DAVID],
        applies_to=Items(kind="items", items=[2, 3]),
        strength="important",
    ),
    Wish(
        id="w2",
        words="nonstop flights",
        asked_by=[ANNA, DAVID],
        applies_to=WholeTrip(kind="trip"),
        strength="must",
    ),
]


def changed(before, after) -> set[str]:
    """The parts of the requirements differing between the two, read field by field."""
    parts = {
        f"item {one.item}"
        for one, other in zip(before.items, after.items, strict=True)
        if one.wanted.model_dump() != other.wanted.model_dump() or one.parties != other.parties
    }
    parts |= {
        f"the budget on {budget_name(one.covers)}"
        for one, other in zip(before.budgets, after.budgets, strict=True)
        if one.model_dump() != other.model_dump()
    }
    if before.parties != after.parties:
        parts.add("the parties")
    return parts


def test_every_suggestion_listed_changes_a_brief_or_a_limit():
    found = listed(LISBON, WISHES, sums=[Decimal("3100.00"), Decimal("900.00")])
    expected = {
        "Raise the highest total of the whole trip to 3,100.00 USD": {
            "the budget on the whole trip"
        },
        "One room fewer in stay 2": {"item 2"},
        "Items 1 and 2 a day earlier": {"item 1", "item 2"},
        "Items 1 and 2 a day later": {"item 1", "item 2"},
        "Item 3 a day earlier": {"item 3"},
        "Item 3 a day later": {"item 3"},
        "A day more either way for journey 1 of item 1": {"item 1"},
        "A day more either way for journey 2 of item 1": {"item 1"},
        "A day more either way to check in at stay 3": {"item 3"},
        "A day more either way to check out at stay 3": {"item 3"},
        "Without the wish: a quiet hotel": set(),
        "Without the wish: nonstop flights": set(),
    }
    assert {s.label: changed(LISBON, s.requirements) for s in found} == expected
    withdrawn = {s.label: s.withdrawn_wishes for s in found if s.withdrawn_wishes}
    assert withdrawn == {
        "Without the wish: a quiet hotel": ["w1"],
        "Without the wish: nonstop flights": ["w2"],
    }
    by_label = {s.label: s.requirements for s in found}
    assert by_label["One room fewer in stay 2"].items[1].wanted.rooms == 1
    flown = by_label["A day more either way for journey 2 of item 1"].items[0].wanted.journeys
    assert (flown[1].days_before, flown[1].days_after) == (3, 3)
    assert by_label["Raise the highest total of the whole trip to 3,100.00 USD"].budgets[
        0
    ].at_most.amount.amount == Decimal("3100.00")


def test_the_list_holds_each_kind_in_its_fixed_order():
    found = listed(LISBON, WISHES, sums=[Decimal("3100.00"), Decimal("900.00")])
    assert [s.label for s in found] == [
        "Raise the highest total of the whole trip to 3,100.00 USD",
        "One room fewer in stay 2",
        "Items 1 and 2 a day earlier",
        "Items 1 and 2 a day later",
        "Item 3 a day earlier",
        "Item 3 a day later",
        "A day more either way for journey 1 of item 1",
        "A day more either way for journey 2 of item 1",
        "A day more either way to check in at stay 3",
        "A day more either way to check out at stay 3",
        "Without the wish: a quiet hotel",
        "Without the wish: nonstop flights",
    ]
    assert (
        found[0].summary
        == "The highest total of the whole trip raised from 3,000.00 USD to 3,100.00 USD."
    )


def test_a_suggestion_of_items_linked_together_is_listed_once():
    found = listed(LISBON)
    earlier = [s for s in found if s.label.endswith("a day earlier")]
    assert [s.label for s in earlier] == ["Items 1 and 2 a day earlier", "Item 3 a day earlier"]


def test_a_stay_of_one_room_lists_no_one_room_fewer():
    one_room = trip(
        flights(1, [P(ANNA), P(DAVID)], J(10), J(14)),
        stay(2, [P(ANNA), P(DAVID)], 10, 14, rooms=1),
        stay(3, [P(ANNA)], 20, 22),  # no rooms stated: one room, for its one party
    )
    assert not [s for s in listed(one_room) if "room" in s.label]
    assert rooms(one_room.items[2]) == 1


def test_a_stay_of_no_rooms_stated_has_one_room_a_party_and_lists_one_fewer():
    two_parties = trip(
        flights(1, [P(ANNA), P(DAVID)], J(10), J(14)), stay(2, [P(ANNA), P(DAVID)], 10, 14)
    )
    (fewer,) = [s for s in listed(two_parties) if "room" in s.label]
    assert fewer.requirements.items[1].wanted.rooms == 1
    assert fewer.summary == "Stay 2 in 1 room, not 2."


def test_a_soft_limit_passed_is_never_listed():
    soft = trip(
        flights(1, [P(ANNA)], J(10), J(14)),
        stay(2, [P(ANNA)], 10, 14),
        budgets=[budget(at_most=limit(1000, firm=False))],
    )
    assert moved_limits(soft, [Decimal("1500.00")]).moves == ()
    assert not [s for s in listed(soft, sums=[Decimal("1500.00")]) if "total" in s.label]


def test_the_first_suggestion_moves_every_firm_limit_passed_each_to_its_sum():
    two = trip(
        flights(1, [P(ANNA)], J(10), J(14)),
        stay(2, [P(ANNA)], 10, 14),
        budgets=[
            budget(at_most=limit(1000)),
            budget("stay", at_least=limit(700)),
            budget("flights", at_most=limit(900)),  # met: not moved
        ],
    )
    sums = [Decimal("1100.00"), Decimal("600.00"), Decimal("500.00")]
    assert moved_limits(two, sums) == MovedLimits(
        (
            MovedLimit(coverage(two.budgets[0].covers), "at_most", Decimal("1100.00")),
            MovedLimit(coverage(two.budgets[1].covers), "at_least", Decimal("600.00")),
        )
    )
    first = listed(two, sums=sums)[0]
    assert first.label == "Move 2 firm limits to the sums of the nearest trip"
    assert first.summary == (
        "The highest total of the whole trip raised from 1,000.00 USD to 1,100.00 USD; "
        "the lowest total of the stays lowered from 700.00 USD to 600.00 USD."
    )
    moved = first.requirements.budgets
    assert (moved[0].at_most.amount.amount, moved[0].at_most.firm) == (Decimal("1100.00"), True)
    assert (moved[1].at_least.amount.amount, moved[1].at_least.firm) == (Decimal("600.00"), True)
    assert moved[2] == two.budgets[2]


def test_no_sums_given_lists_no_limit():
    assert not [s for s in listed(LISBON) if "total" in s.label]


def test_a_suggestion_failing_the_rules_of_a_request_is_not_listed():
    def no_date_before_the_tenth(requirements):
        for item in requirements.items:
            wanted = item.wanted
            days = (
                [j.departure_date for j in wanted.journeys]
                if wanted.kind == "flights"
                else [wanted.check_in]
            )
            if min(days) < d(10):
                return "a date is past"
        return None

    labels = [s.label for s in listed(LISBON, check=no_date_before_the_tenth)]
    assert "Items 1 and 2 a day earlier" not in labels
    assert "Items 1 and 2 a day later" in labels


def test_at_most_twelve_suggestions_are_listed():
    many = trip(
        *(flights(n, [P(ANNA)], J(2 * n + 8)) for n in range(1, 8)),
    )
    found = listed(many)
    assert len(found) == 12
    assert found[-1].label == "Item 6 a day later"  # 7 items: 14 shifts, cut at 12


def test_a_journey_widened_to_three_days_lists_no_wider_window():
    widest = trip(flights(1, [P(ANNA)], J(10, 3, 3)), stay(2, [P(ANNA)], 10, 14))
    assert not [s for s in listed(widest) if "journey 1 of item 1" in s.label]
    one_way = revised(widest, WiderJourney(1, 0))
    assert one_way == widest  # changes nothing


def test_a_journey_a_day_wider_stops_at_three_days_each_way():
    t = trip(flights(1, [P(ANNA)], J(10, 3, 1)))
    wider = revised(t, WiderJourney(1, 0)).items[0].wanted.journeys[0]
    assert (wider.days_before, wider.days_after) == (3, 2)


def test_a_linked_end_of_a_stay_lists_no_range_of_its_own():
    t = trip(flights(1, [P(ANNA)], J(10)), stay(2, [P(ANNA)], 10, 13))
    labels = [s.label for s in listed(t)]
    assert "A day more either way to check in at stay 2" not in labels
    assert "A day more either way to check out at stay 2" in labels


def test_an_unlinked_end_a_day_wider_never_passes_three_days():
    t = trip(stay(1, [P(ANNA)], 10, 13, earliest_check_in=8, latest_check_in=12))
    wanted = revised(t, WiderStayEnd(1, "arriving")).items[0].wanted
    assert (wanted.earliest_check_in, wanted.latest_check_in) == (d(7), d(13))
    wanted = revised(t, WiderStayEnd(1, "leaving")).items[0].wanted
    assert (wanted.earliest_check_out, wanted.latest_check_out) == (d(12), d(14))


def test_without_a_wish_the_requirements_stay_as_they_are():
    assert revised(LISBON, WithoutWish("w1")) == LISBON


def test_a_suggestion_is_listed_twice_only_with_the_same_requirements_and_the_same_ids():
    """Every suggestion leaving a wish out holds the requirements in force: the ids withdrawn
    tell them apart, so none is dropped as a suggestion listed before."""
    found = [s for s in listed(LISBON, WISHES) if s.withdrawn_wishes]
    assert [s.withdrawn_wishes for s in found] == [["w1"], ["w2"]]
    assert found[0].requirements == found[1].requirements == LISBON
    twice = listed(LISBON, [WISHES[0], WISHES[0]])
    assert [s.withdrawn_wishes for s in twice if s.withdrawn_wishes] == [["w1"]]


def test_one_room_fewer_states_the_rooms():
    assert revised(LISBON, FewerRooms(2)).items[1].wanted.rooms == 1


@pytest.mark.parametrize(
    "covers, expected",
    [("everything", [1, 2, 3]), ("stay", [2, 3]), ("flights", [1]), ([3, 1], [1, 3])],
)
def test_the_items_covered_by_a_budget_however_it_is_written(covers, expected):
    assert covered(budget(covers, at_most=limit(1)), LISBON) == expected


# A coverage of a kind no budget is written with: refused by the contract, so only built here.
UNKNOWN_COVERS = SimpleNamespace(kind="segments", kinds=["flights"], items=[1])


def test_a_coverage_of_a_kind_with_no_rule_raises():
    with pytest.raises(ValueError, match="segments"):
        covered(SimpleNamespace(covers=UNKNOWN_COVERS), LISBON)
    with pytest.raises(ValueError, match="segments"):
        coverage(UNKNOWN_COVERS)
    with pytest.raises(ValueError, match="segments"):
        requirements_module._named(("segments", (1,)))


@pytest.mark.parametrize(
    "covers, name",
    [
        ("everything", "the whole trip"),
        ("flights", "the flights"),
        ("stay", "the stays"),
        ("stay and flights", "the flights and the stays"),
        ([5], "item 5"),
        ([5, 4], "items 4 and 5"),
        ([3, 1, 2], "items 1, 2 and 3"),
    ],
)
def test_a_budget_is_named_by_what_it_covers(covers, name):
    """A trip holds no two budgets on the same items, so what a budget covers names it, written
    as the parties would say it. Items are named as written, those absent from the trip too."""
    assert budget_name(budget(covers, at_most=limit(1)).covers) == name


def on(covers):
    """The coverage of a budget on `covers`, written as `budget` takes it."""
    return coverage(budget(covers, at_most=limit(1)).covers)


def test_a_budget_is_found_by_what_it_covers():
    assert budget_on(LISBON, on("stay")) is LISBON.budgets[1]
    assert budget_on(LISBON, on("everything")) is LISBON.budgets[0]
    with pytest.raises(ValueError, match="no budget on the flights"):
        budget_on(LISBON, on("flights"))


@pytest.mark.parametrize(
    "written, asked",
    [
        ([1, 2], [2, 1]),
        ([2, 1], [1, 2]),
        ([2, 2, 1], [1, 2]),
        ("stay and flights", "flights and stay"),
        ("flights and stay and stay", "stay and flights"),
    ],
)
def test_a_budget_is_found_by_its_coverage_in_any_order_and_with_repeats(written, asked):
    """A budget's key is its kind and its items or kinds sorted, each once: the key of its name,
    and of the rule of one budget on any set of items."""
    one = LISBON.model_copy(update={"budgets": [budget(written, at_most=limit(2000))]})
    assert on(written) == on(asked)
    assert budget_on(one, on(asked)) is one.budgets[0]
    assert budget_name(budget(written).covers) == budget_name(budget(asked).covers)


def test_a_kind_and_the_items_covered_by_it_are_two_coverages():
    """The key reads no item of the trip: a budget on the stays is not found as items 2 and 3,
    though it covers them. The rule of one budget on any set of items refuses a trip holding
    both (`checks.py`), so in a trip passing the rules each key names one set of items."""
    assert covered(LISBON.budgets[1], LISBON) == [2, 3]
    assert on("stay") != on([2, 3])
    with pytest.raises(ValueError, match="no budget on items 2 and 3"):
        budget_on(LISBON, on([2, 3]))
    with pytest.raises(ValueError, match="no budget on the flights and the stays"):
        budget_on(LISBON, on("flights and stay"))


def test_two_coverages_have_one_name_exactly_when_they_have_one_key():
    """A name is written from the key alone, and no two keys have one name, so a budget named
    and a budget looked up are the same budget."""
    written = [
        "everything",
        "flights",
        "stay",
        "stay and flights",
        "flights and stay",
        [1],
        [1, 1],
        [2],
        [1, 2],
        [2, 1],
        [1, 2, 3],
        [12],
    ]
    for one in written:
        for other in written:
            same_name = budget_name(budget(one).covers) == budget_name(budget(other).covers)
            assert same_name == (on(one) == on(other)), (one, other)


def test_a_coverage_is_a_hashable_key_and_a_moved_limit_hashes():
    """A moved limit holds its budget's key, not the requirements' `covers` (a model holding a
    list), so moves can be held in a set or as a dictionary's keys."""
    assert hash(on([2, 1])) == hash(on([1, 2]))
    moved = MovedLimit(on([2, 1]), "at_most", Decimal("900.00"))
    assert moved in {MovedLimit(on([1, 2]), "at_most", Decimal("900.00"))}
    assert hash(MovedLimits((moved,))) == hash(MovedLimits((moved,)))


def test_a_firm_limit_passed_is_named_by_its_budget_with_the_sum():
    assert limit_passed(LISBON.budgets[0], "at_most", Decimal("3100.00")) == (
        "the firm highest total of the whole trip, 3,000.00 USD, at 3,100.00 USD"
    )


def test_a_moved_limit_is_made_on_the_budget_named_however_the_budgets_are_ordered():
    """The budget moved is the one with the coverage named, not one at a place in the list."""
    reordered = LISBON.model_copy(update={"budgets": list(reversed(LISBON.budgets))})
    moved = MovedLimit(on("everything"), "at_most", Decimal(3200))
    after = revised(reordered, MovedLimits((moved,)))
    assert after.budgets[1].at_most.amount.amount == Decimal(3200)
    assert after.budgets[0] == reordered.budgets[0]


def test_a_moved_limit_is_made_on_the_budget_however_its_items_are_written():
    written = LISBON.model_copy(update={"budgets": [budget([3, 2], at_most=limit(2000))]})
    after = revised(written, MovedLimits((MovedLimit(on([2, 3]), "at_most", Decimal(2100)),)))
    assert after.budgets[0].at_most.amount.amount == Decimal(2100)
    assert after.budgets[0].covers == written.budgets[0].covers  # kept as written


# --- the limits passed by an option approved, and unchanged since


def passed(covers, end: str = "at_most", amount=None) -> BrokenLimit:
    """A soft limit passed by an option, as the option states it."""
    on_items = budget(covers, at_most=limit(1)).covers
    return BrokenLimit(covers=on_items, end=end, limit=amount or usd(900), by=usd(50))


def in_force(*budgets):
    return LISBON.model_copy(update={"budgets": list(budgets)})


def test_a_limit_passed_at_the_approval_stands_for_the_same_limit_in_force_alone():
    """The same items in any order, the same end and the same amount, still soft."""
    soft = limit(900, firm=False)
    asked = in_force(budget([2, 3], at_most=soft, at_least=limit(900, firm=False)))
    assert passed_and_unchanged(asked, [passed([3, 2])]) == {(on([2, 3]), "at_most")}
    assert passed_and_unchanged(asked, [passed([2, 3], "at_least")]) == {(on([2, 3]), "at_least")}
    assert passed_and_unchanged(asked, [passed([2, 3], amount=usd("900.00"))])
    euros = Money(amount=Decimal(900), currency="EUR")
    for other in (
        passed([2]),
        passed("stay"),
        passed([2, 3], amount=usd(901)),
        passed([2, 3], amount=usd(899)),
        passed([2, 3], amount=euros),
    ):
        assert passed_and_unchanged(asked, [other]) == frozenset()
    for changed in (in_force(budget([2, 3], at_most=limit(900))), in_force()):
        assert passed_and_unchanged(changed, [passed([2, 3])]) == frozenset()


def test_each_limit_passed_at_the_approval_stands_for_its_own_end_and_budget():
    asked = in_force(
        budget(at_most=limit(3000, firm=False)), budget("stay", at_most=limit(900, firm=False))
    )
    assert passed_and_unchanged(asked, [passed("stay")]) == {(on("stay"), "at_most")}
    both = [passed("stay"), passed("everything", amount=usd(3000))]
    assert len(passed_and_unchanged(asked, both)) == 2


# --- the wishes stated since an approval, by the items they apply to


def asked(id: str, words: str, *items: int, strength: str = "important", by=(ANNA,)) -> Wish:
    """A wish on the items named, or on the whole trip where none is."""
    where = Items(kind="items", items=list(items)) if items else WholeTrip(kind="trip")
    return Wish(id=id, words=words, asked_by=list(by), applies_to=where, strength=strength)


QUIET = asked("w1", "a quiet hotel", 2, 3)


@pytest.mark.parametrize(
    ("in_force", "since"),
    [
        ([QUIET, asked("w2", "a pool", 3)], {3: ("w2",)}),
        ([asked("w1", "a quiet hotel by the river", 2, 3)], {2: ("w1",), 3: ("w1",)}),
        ([asked("w1", "a quiet hotel", 2, 3, strength="must")], {2: ("w1",), 3: ("w1",)}),
        ([asked("w1", "a quiet hotel", 2, 3, 4)], {4: ("w1",)}),
        (
            [asked("w1", "a quiet hotel", 1, 2, 3), asked("w2", "a pool", 1), asked("w3", "a", 1)],
            {1: ("w1", "w2", "w3")},
        ),
    ],
    ids=["another wish", "other words", "another strength", "another item", "several on one item"],
)
def test_a_wish_is_stated_since_on_an_item_where_none_of_its_id_words_and_strength_applied(
    in_force, since
):
    assert wishes_stated_since([QUIET], in_force) == since


@pytest.mark.parametrize(
    "in_force",
    [
        [QUIET],
        [asked("w1", "a quiet hotel", 3)],
        [asked("w1", "a quiet hotel", 3, 2, by=(DAVID, ANNA))],
        [QUIET, asked("w2", "at most two hotels")],
        [asked("w1", "a quiet hotel")],
        [],
    ],
    ids=["untouched", "off an item", "asked by another too", "on the trip", "now the trip", "gone"],
)
def test_no_item_is_asked_about_by_a_wish_untouched_or_withdrawn_or_on_the_whole_trip(in_force):
    assert wishes_stated_since([QUIET], in_force) == {}


def test_a_wish_on_the_whole_trip_applied_to_an_item_since_is_stated_since():
    assert wishes_stated_since([asked("w1", "quiet")], [asked("w1", "quiet", 2)]) == {2: ("w1",)}


# --- the dates and the rooms changed since the approval

# Anna's flights, home on the 14th or a day later, and a stay of Anna and David with two rooms.
FLYING = flights(1, [P(ANNA)], J(10), J(14, 0, 1))
STAYING = stay(2, [P(ANNA), P(DAVID)], 10, 14)


@pytest.mark.parametrize(
    "item",
    [
        flights(1, [P(ANNA)], J(10), J(15, 0, 1)),
        flights(1, [P(ANNA)], J(10), J(14, 0, 2)),
        flights(1, [P(ANNA)], J(10), J(15, 1, 0)),
        flights(1, [P(ANNA)], J(10)),
        stay(2, [P(ANNA), P(DAVID)], 10, 15),
        stay(2, [P(ANNA), P(DAVID)], 11, 14),
        stay(2, [P(ANNA), P(DAVID)], 10, 14, latest_check_out=15),
        stay(2, [P(ANNA), P(DAVID, 11)], 10, 14),
        stay(2, [P(ANNA), P(DAVID)], 10, 14, rooms=1),
        stay(2, [P(ANNA), P(DAVID), P(3)], 10, 14),
        stay(2, [P(ANNA)], 10, 14),
    ],
    ids=[
        "a journey's day",
        "a journey's window",
        "another day in the same window",
        "a journey fewer",
        "a night more",
        "a night fewer",
        "a stay's own range",
        "a party's own nights",
        "the rooms stated",
        "a party more, and its room",
        "a party fewer, and its room",
    ],
)
def test_an_item_asking_for_other_dates_or_rooms_changes_them(item):
    before = trip(FLYING, STAYING)
    after = trip(*(item if each.item == item.item else each for each in before.items))
    assert dates_or_rooms_changed(before, after) and dates_or_rooms_changed(after, before)


@pytest.mark.parametrize(
    "after",
    [
        trip(FLYING, STAYING),
        trip(FLYING, STAYING, stay(3, [P(ANNA)], 14, 16)),
        trip(FLYING),
        trip(FLYING, STAYING, budgets=[budget(at_most=limit(900))]),
        trip(flights(1, [P(ANNA), P(DAVID)], J(10), J(14, 0, 1)), STAYING),
        trip(FLYING, stay(2, [P(ANNA)], 10, 14, rooms=2)),
        trip(FLYING, stay(2, [P(ANNA), P(DAVID)], 10, 14, rooms=2)),
        trip(FLYING, stay(2, [P(ANNA), P(DAVID)], 10, 14, earliest_check_in=10)),
        trip(FLYING, stay(2, [P(ANNA), P(DAVID, 10, 14)], 10, 14)),
        trip(FLYING, stay(2, [P(ANNA), P(3, 11, 13)], 10, 14)),
    ],
    ids=[
        "nothing",
        "an item added",
        "an item removed",
        "a budget",
        "a party added to flights",
        "a party fewer in as many rooms",
        "as many rooms, now stated",
        "the day asked for, written as a range",
        "the stay's nights, stated for a party",
        "a party with nights of its own in the place of another",
    ],
)
def test_any_other_change_leaves_the_dates_and_the_rooms_as_they_were(after):
    assert not dates_or_rooms_changed(trip(FLYING, STAYING), after)
