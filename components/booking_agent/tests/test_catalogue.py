"""What a proposing turn shows, as data: the cut to the cap with what is always kept, every fare
under the code of its place, the earlier choice's codes, and code's combinations with their
sums. Every expected value is written by hand."""

from booking_agent.catalogue import (
    BEST_VALUE,
    CAP,
    CHEAPEST,
    FASTEST,
    ON_DATES_ASKED,
    Shown,
    catalogue,
    computed,
    cut,
    earlier_choice,
    shares,
)
from booking_agent.combinations import answer
from booking_agent.pricing import Priced
from conftest import ANNA, J, P, d, flights, flown, stay, stayed, trip
from travel_agency.events.booking import Pick
from trips import quoted


def one_fare_each(count: int) -> set[tuple[int, int]]:
    return {(place, 0) for place in range(count)}


def test_the_cap_is_150_alternatives():
    assert CAP == 150


def test_every_item_gets_an_equal_share_and_a_short_item_passes_the_remainder_on():
    assert shares({1: 10, 2: 3, 3: 50}, 30) == {1: 10, 2: 3, 3: 17}
    assert shares({1: 20, 2: 20, 3: 20}, 10) == {1: 4, 2: 3, 3: 3}
    assert shares({1: 5, 2: 6}, 150) == {1: 5, 2: 6}


def test_an_items_list_is_cut_from_the_end_of_the_planners_order():
    shown = cut({1: one_fare_each(6), 2: one_fare_each(6)}, cap=6, kept={})
    assert [(s.item, s.alternative) for s in shown] == [
        (1, 0),
        (1, 1),
        (1, 2),
        (2, 0),
        (2, 1),
        (2, 2),
    ]


def test_a_kept_alternative_counts_within_its_items_share_and_keeps_its_code():
    shown = cut({1: one_fare_each(6), 2: one_fare_each(6)}, cap=6, kept={2: {5}})
    assert [s.codes for s in shown if s.item == 2] == [("2-01a",), ("2-02a",), ("2-06a",)]


def test_kept_alternatives_beyond_a_share_pass_the_cap():
    shown = cut({1: one_fare_each(4), 2: one_fare_each(4)}, cap=2, kept={1: {2, 3}})
    assert [(s.item, s.alternative) for s in shown] == [(1, 2), (1, 3), (2, 0)]


def test_an_alternative_is_shown_with_its_fares_on_offer_alone():
    shown = cut({1: {(0, 0), (0, 2), (1, 1)}}, cap=CAP, kept={})
    assert shown == (Shown(1, 0, (0, 2)), Shown(1, 1, (1,)))
    assert [s.codes for s in shown] == [("1-01a", "1-01c"), ("1-02b",)]


def pick(item: int, alternative, fare: int = 0) -> Pick:
    return Pick(item=item, offered=alternative.offered, fare=alternative.fares[fare])


def test_an_earlier_pick_is_named_by_the_first_fare_on_offer_holding_its_offer_ids():
    stays = [
        quoted(stayed(d(10), d(14), [400]), "h-other"),
        quoted(stayed(d(10), d(14), [380, 350]), "h-kept", "h-cheap"),
        quoted(stayed(d(10), d(14), [350]), "h-cheap"),  # the same offer, later in the order
    ]
    on_offer = {2: {(0, 0), (1, 0), (1, 1), (2, 0)}}
    (found,) = earlier_choice([pick(2, stays[1], 1)], {2: stays}, on_offer)
    assert (found.place, found.code) == ((1, 1), "2-02b")


def test_an_earlier_pick_no_longer_offered_has_no_code():
    stays = [quoted(stayed(d(10), d(14), [400]), "h-other")]
    gone = quoted(stayed(d(10), d(14), [380]), "h-gone")
    (found,) = earlier_choice([pick(2, gone)], {2: stays}, {2: {(0, 0)}})
    assert found.code is None and found.pick == pick(2, gone)


# Anna flies out on the 10th and home on the 14th, staying between. The first flights are the
# faster, and their first fare and the hotel's first fare hold the basis best value.
ROUND = trip(flights(1, [P(ANNA)], J(10), J(14)), stay(2, [P(ANNA)], 10, 14))
PLANS = {
    1: [
        quoted(flown([d(10), d(14)], [300, 250], minutes=[400, 400], best=0), "f1a", "f1b"),
        quoted(flown([d(10), d(14)], [200], minutes=[600, 600]), "f2a"),
    ],
    2: [quoted(stayed(d(10), d(14), [400, 350], best=0), "h1a", "h1b")],
}
ON_OFFER = {1: {(0, 0), (0, 1), (1, 0)}, 2: {(0, 0), (0, 1)}}


def combinations_of(rejected=None):
    return computed(
        answer(ROUND, PLANS),
        requirements=ROUND,
        plans=PLANS,
        on_offer=ON_OFFER,
        rejected=rejected or {},
    )


def test_codes_combinations_are_shown_priced_once_under_the_name_of_every_measure_answered():
    found = combinations_of()
    assert [(c.names, c.priced.codes, c.priced.total.amount) for c in found] == [
        ((CHEAPEST, ON_DATES_ASKED), ("1-02a", "2-01b"), 550),
        ((FASTEST,), ("1-01b", "2-01b"), 600),
        ((BEST_VALUE,), ("1-01a", "2-01a"), 700),
    ]
    assert all(isinstance(c.priced, Priced) for c in found)


def test_a_rejected_combination_of_code_is_not_shown():
    found = combinations_of({((("f2a",), None), (("h1b",), None)): "too early"})
    assert [c.names for c in found] == [(FASTEST,), (BEST_VALUE,)]


def test_with_no_answers_code_shows_no_combination():
    assert computed(None, requirements=ROUND, plans=PLANS, on_offer=ON_OFFER, rejected={}) == ()


def test_the_alternatives_of_codes_combinations_are_kept_past_their_items_share():
    """A cap of two gives each item one alternative; the cheapest combination's flights are
    the second, kept beside the first."""
    shown = catalogue(
        on_offer=ON_OFFER, cap=2, suggestions=[], computed=combinations_of(), earlier=()
    ).shown
    assert [s.codes for s in shown] == [("1-01a", "1-01b"), ("1-02a",), ("2-01a", "2-01b")]
