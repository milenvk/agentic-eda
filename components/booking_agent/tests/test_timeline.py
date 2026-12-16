"""Lining up the dates, by hand: every expected result below (days, links, validity) is written
by hand and never computed by the functions under test. March 2027 throughout."""

import ast
import random
from datetime import timedelta
from pathlib import Path

import brute_force
import generated
import pytest
from booking_agent import timeline as timeline_module
from booking_agent.requirements import Shift, WiderJourney, WiderStayEnd, revised
from booking_agent.timeline import (
    Ambiguous,
    Link,
    PlannedDays,
    can_line_up,
    days_of,
    lines_up,
    links,
    links_of,
    nights,
    planned_days,
    travel_minutes,
)
from conftest import ANNA, BEA, CARL, DAVID, J, P, d, fl, flights, flown, st, stay, trip
from travel_agency.events.planning import StayWanted


def two_party_trip():
    """Anna's ticket (out on the 10th, back on the 17th), David's ticket (out on the 9th
    overnight, back on the 17th), a shared stay in Lisbon from the 10th to the 13th, a shared
    hop on the 13th, and a shared stay in Porto from the 13th to the 17th."""
    return trip(
        flights(1, [P(ANNA)], J(10, 1, 1), J(17, 1, 1)),
        flights(2, [P(DAVID)], J(9, 1, 1), J(17, 1, 1)),
        stay(3, [P(ANNA), P(DAVID)], 10, 13),
        flights(4, [P(ANNA), P(DAVID)], J(13, 1, 1)),
        stay(5, [P(ANNA), P(DAVID)], 13, 17),
    )


TWO_PARTY_LINKS = {
    Link(3, ANNA, "arriving", 1, 0, 0),
    Link(3, DAVID, "arriving", 2, 0, 1),
    Link(3, ANNA, "leaving", 4, 0, 0),
    Link(3, DAVID, "leaving", 4, 0, 0),
    Link(5, ANNA, "arriving", 4, 0, 0),
    Link(5, DAVID, "arriving", 4, 0, 0),
    Link(5, ANNA, "leaving", 1, 1, 0),
    Link(5, DAVID, "leaving", 2, 1, 0),
}


def simple_trip(window: int = 2):
    """One party, a return ticket on the 10th and the 14th, a stay from the 10th to the 14th."""
    return trip(
        flights(1, [P(ANNA)], J(10, window, window), J(14, window, window)),
        stay(2, [P(ANNA)], 10, 14),
    )


def item(requirements, number):
    return next(each for each in requirements.items if each.item == number)


def journeys(requirements, number):
    return [
        (j.departure_date.day, j.days_before, j.days_after)
        for j in item(requirements, number).wanted.journeys
    ]


def dates(requirements, number):
    wanted = item(requirements, number).wanted
    return (wanted.check_in.day, wanted.check_out.day)


def days(*four):
    return PlannedDays(*(d(day) for day in four))


def test_a_journey_moved_at_the_arriving_end_without_its_stay_leaves_a_night_without_a_room():
    t = simple_trip()
    found = links(t)
    assert set(found) == {Link(2, ANNA, "arriving", 1, 0, 0), Link(2, ANNA, "leaving", 1, 1, 0)}
    assert not lines_up(t, found, {1: fl(11, 14), 2: st(10, 14)})  # the 10th without Anna
    assert lines_up(t, found, {1: fl(11, 14), 2: st(11, 14)})


def test_a_journey_moved_at_the_leaving_end_without_its_stay_leaves_a_night_without_a_room():
    t = simple_trip()
    found = links(t)
    assert not lines_up(t, found, {1: fl(10, 13), 2: st(10, 14)})
    assert not lines_up(t, found, {1: fl(10, 15), 2: st(10, 14)})  # the 14th without a room
    assert lines_up(t, found, {1: fl(10, 15), 2: st(10, 15)})


SHARED = trip(
    flights(1, [P(ANNA)], J(10, 2, 2), J(14, 2, 2)),
    flights(2, [P(DAVID)], J(10, 2, 2), J(14, 2, 2)),
    stay(3, [P(ANNA), P(DAVID)], 10, 14),
)


@pytest.mark.parametrize(
    "stay_days, lined_up",
    [
        ((10, 15), True),
        ((11, 15), False),
        ((10, 14), False),
        ((11, 13), False),
        ((10, 13), False),
        ((9, 15), False),
    ],
)
def test_a_shared_stay_lines_up_exactly_from_the_earlier_first_night_to_the_later_last(
    stay_days, lined_up
):
    # Anna moves a day later at both ends (11, 15); David a day earlier at the leaving end.
    picks = {1: fl(11, 15), 2: fl(10, 13), 3: st(*stay_days)}
    assert lines_up(SHARED, links(SHARED), picks) is lined_up


def test_a_shared_stay_is_planned_for_the_days_of_both_windows():
    # the earliest first night: least of 8..12 and 8..12; the latest end likewise 12..16
    assert planned_days(SHARED, links(SHARED), 3) == days(8, 12, 12, 16)


JOINING_LATE = trip(
    flights(1, [P(ANNA)], J(10, 1, 1), J(15)),
    flights(2, [P(DAVID)], J(12, 2, 2), J(15)),
    stay(3, [P(ANNA), P(DAVID, f=12)], 10, 15),
)


def test_a_party_joining_late_is_linked_to_its_own_journeys():
    assert set(links(JOINING_LATE)) == {
        Link(3, ANNA, "arriving", 1, 0, 0),
        Link(3, ANNA, "leaving", 1, 1, 0),
        Link(3, DAVID, "arriving", 2, 0, 0),
        Link(3, DAVID, "leaving", 2, 1, 0),
    }


def test_a_party_joining_late_with_a_window_widens_the_stays_days():
    # check-in: least of Anna's 9..11 and David's 10..14, so from the 9th to the 11th
    assert planned_days(JOINING_LATE, links(JOINING_LATE), 3) == days(9, 11, 15, 15)


@pytest.mark.parametrize(
    "picks, lined_up",
    [
        ({1: fl(10, 15), 2: fl(13, 15), 3: st(10, 15)}, True),
        ({1: fl(11, 15), 2: fl(10, 15), 3: st(10, 15)}, True),  # David now earlier than Anna
        ({1: fl(11, 15), 2: fl(10, 15), 3: st(11, 15)}, False),
        ({1: fl(9, 15), 2: fl(14, 15), 3: st(9, 15)}, True),  # one night for David
    ],
)
def test_a_party_joining_late_lines_up_with_either_party_first(picks, lined_up):
    assert lines_up(JOINING_LATE, links(JOINING_LATE), picks) is lined_up


def test_a_party_with_dates_of_its_own():
    # Bea stays from the 11th to the 13th by her own dates, with no journey; Anna flies.
    t = trip(
        flights(1, [P(ANNA)], J(10, 1, 1), J(14, 1, 1)),
        stay(2, [P(ANNA), P(BEA, f=11, t=13)], 10, 14),
    )
    found = links(t)
    assert set(found) == {Link(2, ANNA, "arriving", 1, 0, 0), Link(2, ANNA, "leaving", 1, 1, 0)}
    assert nights(item(t, 2), BEA, links_of(found, 2), {1: fl(10, 14)}) == (d(11), d(13))
    assert lines_up(t, found, {1: fl(10, 14), 2: st(10, 14)})
    assert lines_up(t, found, {1: fl(11, 13), 2: st(11, 13)})
    assert not lines_up(t, found, {1: fl(11, 13), 2: st(10, 14)})
    assert lines_up(t, found, {1: fl(11, 15), 2: st(11, 15)})
    # check-in: least of Anna's 9..11 and Bea's 11; check-out: greatest of 13..15 and 13
    assert planned_days(t, found, 2) == days(9, 11, 13, 15)


def test_a_guest_with_no_journey_beside_a_linked_party():
    t = trip(
        flights(1, [P(ANNA)], J(10, 1, 1), J(14, 1, 1)),
        stay(2, [P(ANNA), P(CARL)], 10, 14),
    )
    found = links(t)
    assert nights(item(t, 2), CARL, links_of(found, 2), {1: fl(11, 13)}) == (None, None)
    assert lines_up(t, found, {1: fl(11, 13), 2: st(11, 13)})
    assert not lines_up(t, found, {1: fl(11, 13), 2: st(10, 14)})


def test_a_stay_of_guests_alone_uses_its_own_window():
    t = trip(stay(1, [P(CARL)], 10, 12, earliest_check_in=9, latest_check_in=11))
    found = links(t)
    assert found == ()
    assert lines_up(t, found, {1: st(9, 12)})
    assert lines_up(t, found, {1: st(11, 12)})
    assert not lines_up(t, found, {1: st(8, 12)})
    assert not lines_up(t, found, {1: st(10, 13)})  # no range at the leaving end
    assert planned_days(t, found, 1) == days(9, 11, 12, 12)


def test_consecutive_daily_hops_on_separate_tickets_link_each_stay_to_its_own_days_journeys():
    t = trip(
        flights(1, [P(ANNA)], J(10)),
        stay(2, [P(ANNA)], 10, 11),
        flights(3, [P(ANNA)], J(11)),
        stay(4, [P(ANNA)], 11, 12),
        flights(5, [P(ANNA)], J(12)),
    )
    assert set(links(t)) == {
        Link(2, ANNA, "arriving", 1, 0, 0),
        Link(2, ANNA, "leaving", 3, 0, 0),
        Link(4, ANNA, "arriving", 3, 0, 0),
        Link(4, ANNA, "leaving", 5, 0, 0),
    }


def test_consecutive_daily_hops_on_one_ticket_of_three_journeys():
    t = trip(
        flights(1, [P(ANNA)], J(10), J(11), J(12)),
        stay(2, [P(ANNA)], 10, 11),
        stay(3, [P(ANNA)], 11, 12),
    )
    # stay 3: the journey of the 11th (that day) comes before the journey of the 10th
    assert set(links(t)) == {
        Link(2, ANNA, "arriving", 1, 0, 0),
        Link(2, ANNA, "leaving", 1, 1, 0),
        Link(3, ANNA, "arriving", 1, 1, 0),
        Link(3, ANNA, "leaving", 1, 2, 0),
    }


def test_a_shift_of_one_linked_item_moves_the_whole_closure():
    t = two_party_trip()
    assert set(links(t)) == TWO_PARTY_LINKS
    moved = revised(t, Shift(1, 2))
    assert set(links(moved)) == TWO_PARTY_LINKS  # the same links, with the same offsets
    assert journeys(moved, 1) == [(12, 1, 1), (19, 1, 1)]
    assert journeys(moved, 2) == [(11, 1, 1), (19, 1, 1)]
    assert dates(moved, 3) == (12, 15)
    assert journeys(moved, 4) == [(15, 1, 1)]
    assert dates(moved, 5) == (15, 19)


def test_a_shift_carries_a_participations_own_dates_and_leaves_unlinked_items():
    t = trip(
        flights(1, [P(ANNA)], J(10), J(14)),
        stay(2, [P(ANNA), P(BEA, f=11, t=13)], 10, 14),
        stay(3, [P(ANNA)], 20, 22),  # not linked
    )
    moved = revised(t, Shift(2, -1))
    assert journeys(moved, 1) == [(9, 0, 0), (13, 0, 0)]
    assert item(moved, 2).parties == [P(ANNA), P(BEA, f=10, t=12)]
    assert dates(moved, 2) == (9, 13)
    assert dates(moved, 3) == (20, 22)


def test_a_wider_window_on_a_linked_journey_changes_its_stays_briefs():
    t = two_party_trip()
    assert planned_days(t, links(t), 3) == days(9, 11, 12, 14)
    wider = revised(t, WiderJourney(4, 0))  # the hop, a day more either way
    assert journeys(wider, 4) == [(13, 2, 2)]
    assert journeys(wider, 1) == [(10, 1, 1), (17, 1, 1)]  # no other journey changes
    assert item(wider, 3).wanted.earliest_check_out is None  # a linked end has no range
    assert set(links(wider)) == TWO_PARTY_LINKS
    # the Lisbon stay's leaving end and the Porto stay's arriving end follow the hop
    assert planned_days(wider, links(wider), 3) == days(9, 11, 11, 15)
    assert planned_days(wider, links(wider), 5) == days(11, 15, 16, 18)


def test_a_wider_window_at_an_unlinked_end_of_a_stay_gives_it_a_range_of_its_own():
    t = trip(flights(1, [P(ANNA)], J(10)), stay(2, [P(ANNA)], 10, 13))
    wider = revised(t, WiderStayEnd(2, "leaving"))
    assert journeys(wider, 1) == [(10, 0, 0)]
    wanted = item(wider, 2).wanted
    assert (wanted.earliest_check_in, wanted.latest_check_in) == (None, None)
    assert (wanted.earliest_check_out, wanted.latest_check_out) == (d(12), d(14))


def test_a_shared_stay_with_an_arriving_journey_moved_to_its_leaving_day_has_zero_nights():
    t = trip(
        flights(1, [P(ANNA)], J(10), J(14)),
        flights(2, [P(DAVID)], J(11, 0, 3), J(14)),
        stay(3, [P(ANNA), P(DAVID, f=11)], 10, 14),
    )
    found = links(t)
    assert lines_up(t, found, {1: fl(10, 14), 2: fl(13, 14), 3: st(10, 14)})
    assert not lines_up(t, found, {1: fl(10, 14), 2: fl(14, 14), 3: st(10, 14)})


def test_a_two_night_stay_with_a_three_day_window_never_lines_up_with_negative_nights():
    t = trip(flights(1, [P(ANNA)], J(10, 3, 3), J(12, 3, 3)), stay(2, [P(ANNA)], 10, 12))
    found = links(t)
    assert planned_days(t, found, 2) == days(7, 13, 9, 15)
    assert not lines_up(t, found, {1: fl(13, 9), 2: st(13, 9)})
    assert not lines_up(t, found, {1: fl(13, 9), 2: st(9, 13)})
    assert not lines_up(t, found, {1: fl(12, 12), 2: st(12, 12)})
    assert lines_up(t, found, {1: fl(12, 13), 2: st(12, 13)})


def test_a_party_linked_at_one_end_arriving_on_or_after_the_check_out():
    # Anna is linked at the arriving end alone; Bea's own dates fix the check-out (12th).
    t = trip(flights(1, [P(ANNA)], J(10, 0, 3)), stay(2, [P(ANNA), P(BEA, f=10, t=12)], 10, 12))
    found = links(t)
    assert set(found) == {Link(2, ANNA, "arriving", 1, 0, 0)}
    assert lines_up(t, found, {1: fl(11), 2: st(10, 12)})
    assert not lines_up(t, found, {1: fl(12), 2: st(10, 12)})
    assert not lines_up(t, found, {1: fl(13), 2: st(10, 12)})


def test_a_party_alone_arriving_on_or_after_the_stays_own_check_out():
    t = trip(flights(1, [P(ANNA)], J(10, 0, 3)), stay(2, [P(ANNA)], 10, 12))
    found = links(t)
    assert not lines_up(t, found, {1: fl(12), 2: st(12, 12)})
    assert not lines_up(t, found, {1: fl(13), 2: st(13, 12)})
    assert lines_up(t, found, {1: fl(11), 2: st(11, 12)})


def test_a_day_trip_inside_a_stay_is_not_linked_to_it():
    # Anna flies in on the 9th overnight, takes a day trip on the 12th, flies home on the 15th.
    t = trip(
        flights(1, [P(ANNA)], J(9), J(15)),
        stay(2, [P(ANNA)], 10, 15),
        flights(3, [P(ANNA)], J(12), J(12)),
    )
    assert set(links(t)) == {Link(2, ANNA, "arriving", 1, 0, 1), Link(2, ANNA, "leaving", 1, 1, 0)}


def test_a_day_trip_on_the_first_nights_day_is_taken_for_the_arriving_journey():
    # Linking reads dates alone: a day trip of two journeys on the 10th, the first night's own
    # day, comes before the overnight flight of the 9th, and its two journeys are ambiguous.
    flown_in = flights(1, [P(ANNA)], J(9), J(15))
    lisbon = stay(2, [P(ANNA)], 10, 15)
    with pytest.raises(Ambiguous):
        links(trip(flown_in, lisbon, flights(3, [P(ANNA)], J(10), J(10))))
    one_way = trip(flown_in, lisbon, flights(3, [P(ANNA)], J(10)))
    assert set(links(one_way)) == {
        Link(2, ANNA, "arriving", 3, 0, 0),
        Link(2, ANNA, "leaving", 1, 1, 0),
    }


def test_two_arriving_candidates_on_the_same_day_are_ambiguous():
    t = trip(flights(1, [P(ANNA)], J(10)), flights(2, [P(ANNA)], J(10)), stay(3, [P(ANNA)], 10, 12))
    with pytest.raises(Ambiguous, match="arriving one of stay 3"):
        links(t)


def test_two_leaving_candidates_are_ambiguous():
    t = trip(flights(1, [P(ANNA)], J(12), J(12)), stay(2, [P(ANNA)], 10, 12))
    with pytest.raises(Ambiguous, match="leaving one of stay 2"):
        links(t)


def test_a_journey_on_the_first_nights_day_comes_before_one_of_the_day_before():
    t = trip(flights(1, [P(ANNA)], J(9)), flights(2, [P(ANNA)], J(10)), stay(3, [P(ANNA)], 10, 12))
    assert set(links(t)) == {Link(3, ANNA, "arriving", 2, 0, 0)}


def request(t, number) -> StayWanted:
    """The stay wanted of a plan request for a linked stay: its planned days in the range
    fields, validated by planning's contract."""
    planned = planned_days(t, links(t), number)
    wanted = item(t, number).wanted
    return StayWanted.model_validate(
        {
            **wanted.model_dump(),
            "rooms": 1,
            "earliest_check_in": planned.earliest_check_in,
            "latest_check_in": planned.latest_check_in,
            "earliest_check_out": planned.earliest_check_out,
            "latest_check_out": planned.latest_check_out,
        }
    )


def test_the_plan_request_of_a_one_night_stay_may_hold_overlapping_ranges():
    t = trip(flights(1, [P(ANNA)], J(10, 1, 1), J(11, 1, 1)), stay(2, [P(ANNA)], 10, 11))
    wanted = request(t, 2)
    ranges = (
        wanted.earliest_check_in,
        wanted.latest_check_in,
        wanted.earliest_check_out,
        wanted.latest_check_out,
    )
    assert ranges == (d(9), d(11), d(10), d(12))  # the contract admits ranges overlapping


# Every shape of this file with a stay, apart from the ambiguous ones, and each stay's planned
# days by hand: (earliest check-in, latest check-in, earliest check-out, latest check-out).
SHAPES = {
    "a return ticket": (simple_trip(), {2: (8, 12, 12, 16)}),
    "two parties": (two_party_trip(), {3: (9, 11, 12, 14), 5: (12, 14, 16, 18)}),
    "a shared stay": (SHARED, {3: (8, 12, 12, 16)}),
    "a party joining late": (JOINING_LATE, {3: (9, 11, 15, 15)}),
    "a party joining late, the other on exact days": (
        trip(
            flights(1, [P(ANNA)], J(10)),
            flights(2, [P(DAVID)], J(12, 2, 2)),
            stay(3, [P(ANNA), P(DAVID, f=12)], 10, 15),
        ),
        {3: (10, 10, 15, 15)},
    ),
    "a party with dates of its own": (
        trip(
            flights(1, [P(ANNA)], J(10, 1, 1), J(14, 1, 1)),
            stay(2, [P(ANNA), P(BEA, f=11, t=13)], 10, 14),
        ),
        {2: (9, 11, 13, 15)},
    ),
    "a guest beside a linked party": (
        trip(
            flights(1, [P(ANNA)], J(10, 1, 1), J(14, 1, 1)),
            stay(2, [P(ANNA), P(CARL)], 10, 14),
        ),
        {2: (9, 11, 13, 15)},
    ),
    "guests alone": (
        trip(stay(1, [P(CARL)], 10, 12, earliest_check_in=9, latest_check_in=11)),
        {1: (9, 11, 12, 12)},
    ),
    "daily hops on separate tickets": (
        trip(
            flights(1, [P(ANNA)], J(10)),
            stay(2, [P(ANNA)], 10, 11),
            flights(3, [P(ANNA)], J(11)),
            stay(4, [P(ANNA)], 11, 12),
            flights(5, [P(ANNA)], J(12)),
        ),
        {2: (10, 10, 11, 11), 4: (11, 11, 12, 12)},
    ),
    "daily hops on one ticket": (
        trip(
            flights(1, [P(ANNA)], J(10), J(11), J(12)),
            stay(2, [P(ANNA)], 10, 11),
            stay(3, [P(ANNA)], 11, 12),
        ),
        {2: (10, 10, 11, 11), 3: (11, 11, 12, 12)},
    ),
    "a linked stay and an unlinked one": (
        trip(
            flights(1, [P(ANNA)], J(10), J(14)),
            stay(2, [P(ANNA), P(BEA, f=11, t=13)], 10, 14),
            stay(3, [P(ANNA)], 20, 22),
        ),
        {2: (10, 10, 14, 14), 3: (20, 20, 22, 22)},
    ),
    "a stay linked at the arriving end alone": (
        trip(flights(1, [P(ANNA)], J(10)), stay(2, [P(ANNA)], 10, 13)),
        {2: (10, 10, 13, 13)},
    ),
    "zero nights": (
        trip(
            flights(1, [P(ANNA)], J(10), J(14)),
            flights(2, [P(DAVID)], J(11, 0, 3), J(14)),
            stay(3, [P(ANNA), P(DAVID, f=11)], 10, 14),
        ),
        {3: (10, 10, 14, 14)},
    ),
    "negative nights": (
        trip(flights(1, [P(ANNA)], J(10, 3, 3), J(12, 3, 3)), stay(2, [P(ANNA)], 10, 12)),
        {2: (7, 13, 9, 15)},
    ),
    "linked at one end beside a party of its own dates": (
        trip(flights(1, [P(ANNA)], J(10, 0, 3)), stay(2, [P(ANNA), P(BEA, f=10, t=12)], 10, 12)),
        {2: (10, 10, 12, 12)},
    ),
    "linked at one end alone": (
        trip(flights(1, [P(ANNA)], J(10, 0, 3)), stay(2, [P(ANNA)], 10, 12)),
        {2: (10, 13, 12, 12)},
    ),
    "a day trip inside a stay": (
        trip(
            flights(1, [P(ANNA)], J(9), J(15)),
            stay(2, [P(ANNA)], 10, 15),
            flights(3, [P(ANNA)], J(12), J(12)),
        ),
        {2: (10, 10, 15, 15)},
    ),
    "a one-way excursion on the first night's day": (
        trip(
            flights(1, [P(ANNA)], J(9), J(15)),
            stay(2, [P(ANNA)], 10, 15),
            flights(3, [P(ANNA)], J(10)),
        ),
        {2: (10, 10, 15, 15)},
    ),
    "a journey on the first night's day and one the day before": (
        trip(flights(1, [P(ANNA)], J(9)), flights(2, [P(ANNA)], J(10)), stay(3, [P(ANNA)], 10, 12)),
        {3: (10, 10, 12, 12)},
    ),
    "a one-night stay": (
        trip(flights(1, [P(ANNA)], J(10, 1, 1), J(11, 1, 1)), stay(2, [P(ANNA)], 10, 11)),
        {2: (9, 11, 10, 12)},
    ),
}
CASES = [
    (name, number, expected)
    for name, (_, stays) in SHAPES.items()
    for number, expected in stays.items()
]


@pytest.mark.parametrize(
    "name, number, expected", CASES, ids=[f"{name}, stay {n}" for name, n, _ in CASES]
)
def test_the_plan_request_of_every_stay_of_every_shape_above_is_valid_by_its_contract(
    name, number, expected
):
    wanted = request(SHAPES[name][0], number)
    found = (
        wanted.earliest_check_in,
        wanted.latest_check_in,
        wanted.earliest_check_out,
        wanted.latest_check_out,
    )
    assert found == tuple(d(day) for day in expected)


def some_days(rng: random.Random, item) -> set:
    """One to six choices of days near those asked for: each journey's departure day, or a
    stay's check-in and check-out, moved by up to two days."""
    near = timedelta(days=1)
    found = set()
    for _ in range(rng.randint(1, 6)):
        if item.wanted.kind == "flights":
            days = sorted(
                j.departure_date + rng.randint(-2, 2) * near for j in item.wanted.journeys
            )
            found.add(tuple(days))
        else:
            check_in = item.wanted.check_in + rng.randint(-2, 2) * near
            check_out = max(check_in + near, item.wanted.check_out + rng.randint(-2, 2) * near)
            found.add((check_in, check_out))
    return found


@pytest.mark.parametrize("windows", [False, True])
def test_a_stay_can_line_up_exactly_when_some_choice_of_every_choice_does(windows):
    """Against trying every choice, on 2,000 generated trips of each kind: once on the days of
    their plans, and once on days chosen at random near those asked for."""
    rng = random.Random(47)
    tried = {True: 0, False: 0}
    for seed in range(2000):
        requirements, plans = generated.case(seed, windows)
        found = links(requirements)
        planned = {
            item: {days_of(alternative.offered) for alternative in alternatives}
            for item, alternatives in plans.items()
        }
        near = {item.item: some_days(rng, item) for item in requirements.items}
        for item in requirements.items:
            if item.wanted.kind != "stay":
                continue
            stay_links = links_of(found, item.item)
            for choices in (planned, near):
                expected = brute_force.stay_lines_up(item, stay_links, choices)
                assert can_line_up(item, stay_links, choices) == expected, (seed, item.item)
                tried[expected] += 1
    assert min(tried.values()) > 500, tried


def test_the_travel_time_of_flights_is_each_journeys_first_departure_to_its_last_arrival():
    offered = flown([d(10), d(14)], [300], minutes=[400, 515]).offered
    assert travel_minutes(offered) == 915


def test_the_travel_time_of_flights_is_computed_in_one_place():
    """Read from the syntax trees of the package and of its evaluation: a journey's minutes are
    computed in `travel_minutes` alone, which serves the time shown to the model, the fastest
    combination, and the evaluation's fastest."""
    package = Path(timeline_module.__file__).parent
    found = []
    for path in sorted([*package.glob("*.py"), *(package.parent / "evals").glob("*.py")]):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.FunctionDef):
                computed = any(
                    isinstance(inner, ast.Attribute) and inner.attr == "total_seconds"
                    for inner in ast.walk(node)
                )
                if computed:
                    found.append(f"{path.name}:{node.name}")
    assert found == ["timeline.py:travel_minutes"]
