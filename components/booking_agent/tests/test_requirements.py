"""`revised` and the list of suggestions, with every expected result written by hand."""

from decimal import Decimal

import pytest
from booking_agent.requirements import (
    FewerRooms,
    MovedLimit,
    MovedLimits,
    WiderJourney,
    WiderStayEnd,
    WithoutWish,
    covered,
    moved_limits,
    revised,
    rooms,
    suggestions,
)
from conftest import ANNA, DAVID, J, P, budget, d, flights, limit, stay, trip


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
    preferences="a quiet hotel; nonstop flights",
)
WISHES = ["a quiet hotel", "nonstop flights"]


def changed(before, after) -> set[str]:
    """The parts of the requirements differing between the two, read field by field."""
    parts = {
        f"item {one.item}"
        for one, other in zip(before.items, after.items, strict=True)
        if one.wanted.model_dump() != other.wanted.model_dump()
        or one.parties != other.parties
        or one.preferences != other.preferences
    }
    parts |= {
        f"budget {position}"
        for position, (one, other) in enumerate(zip(before.budgets, after.budgets, strict=True), 1)
        if one.model_dump() != other.model_dump()
    }
    if before.preferences != after.preferences:
        parts.add("the free text")
    if before.parties != after.parties:
        parts.add("the parties")
    return parts


def test_every_suggestion_listed_changes_a_brief_or_a_limit():
    found = listed(LISBON, WISHES, sums=[Decimal("3100.00"), Decimal("900.00")])
    expected = {
        "Raise the highest total of the trip to 3,100.00 USD": {"budget 1"},
        "One room fewer in stay 2": {"item 2"},
        "Items 1 and 2 a day earlier": {"item 1", "item 2"},
        "Items 1 and 2 a day later": {"item 1", "item 2"},
        "Item 3 a day earlier": {"item 3"},
        "Item 3 a day later": {"item 3"},
        "A day more either way for journey 1 of item 1": {"item 1"},
        "A day more either way for journey 2 of item 1": {"item 1"},
        "A day more either way to check in at stay 3": {"item 3"},
        "A day more either way to check out at stay 3": {"item 3"},
        "Without the wish: a quiet hotel": {"the free text"},
        "Without the wish: nonstop flights": {"the free text"},
    }
    assert {s.label: changed(LISBON, s.requirements) for s in found} == expected
    by_label = {s.label: s.requirements for s in found}
    assert by_label["One room fewer in stay 2"].items[1].wanted.rooms == 1
    flown = by_label["A day more either way for journey 2 of item 1"].items[0].wanted.journeys
    assert (flown[1].days_before, flown[1].days_after) == (3, 3)
    assert by_label["Without the wish: a quiet hotel"].preferences == "nonstop flights"
    assert by_label["Raise the highest total of the trip to 3,100.00 USD"].budgets[
        0
    ].at_most.amount.amount == Decimal("3100.00")


def test_the_list_holds_each_kind_in_its_fixed_order():
    found = listed(LISBON, WISHES, sums=[Decimal("3100.00"), Decimal("900.00")])
    assert [s.label for s in found] == [
        "Raise the highest total of the trip to 3,100.00 USD",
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
        == "The highest total of the trip raised from 3,000.00 USD to 3,100.00 USD."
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
            MovedLimit(1, "at_most", Decimal("1100.00")),
            MovedLimit(2, "at_least", Decimal("600.00")),
        )
    )
    first = listed(two, sums=sums)[0]
    assert first.label == "Move 2 firm limits to the sums of the nearest trip"
    assert first.summary == (
        "The highest total of the trip raised from 1,000.00 USD to 1,100.00 USD; "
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


def test_without_a_wish_the_free_text_holds_the_other_wishes():
    found = revised(LISBON, WithoutWish(tuple(WISHES), 0))
    assert found.preferences == "nonstop flights"
    assert found.items == LISBON.items
    three = revised(LISBON, WithoutWish(("a", "b", "c"), 1))
    assert three.preferences == "a; c"


def test_one_room_fewer_states_the_rooms():
    assert revised(LISBON, FewerRooms(2)).items[1].wanted.rooms == 1


@pytest.mark.parametrize(
    "covers, expected",
    [("everything", [1, 2, 3]), ("stay", [2, 3]), ("flights", [1]), ([3, 1], [1, 3])],
)
def test_the_items_covered_by_a_budget_however_it_is_written(covers, expected):
    assert covered(budget(covers, at_most=limit(1)), LISBON) == expected
