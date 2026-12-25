"""What a proposing turn shows, as data: the cut to the cap with what is always kept, every fare
under the code of its place, the earlier choice's codes, and code's combinations with their
sums. Every expected value is written by hand."""

from booking_agent.catalogue import (
    BEST_VALUE,
    CAP,
    CHEAPEST,
    CLOSEST,
    FASTEST,
    ON_DATES_ASKED,
    Kept,
    Shown,
    catalogue,
    computed,
    cut,
    earlier_choice,
    shares,
)
from booking_agent.combinations import answer
from booking_agent.pricing import Priced
from conftest import ANNA, J, P, breaking, d, flights, flown, stay, stayed, trip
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
    assert found.alternative == 0  # the same hotel on the same days, by another offer


def test_an_earlier_pick_with_its_fare_gone_names_the_first_alternative_on_offer_buying_the_same():
    """The flights and the hotel, every journey and the stay, on their days and with as many
    rooms, in an alternative with a fare on offer."""
    out_and_home = quoted(flown([d(10), d(14)], [380]), "f-gone")
    others = [
        quoted(flown([d(10), d(15)], [300]), "f-1"),  # home a day later
        quoted(flown([d(10)], [150]), "f-2"),  # a journey fewer
        quoted(flown([d(10), d(14)], [300]), "f-3"),  # the same, its one fare lapsed
        quoted(flown([d(10), d(14)], [300]), "f-4"),
        quoted(flown([d(10), d(14)], [300]), "f-5"),
    ]
    on_offer = {1: {(0, 0), (1, 0), (3, 0), (4, 0)}}
    (found,) = earlier_choice([pick(1, out_and_home)], {1: others}, on_offer)
    assert (found.code, found.alternative, found.alternative_code) == (None, 3, "1-04")
    (gone,) = earlier_choice([pick(1, out_and_home)], {1: others[:3]}, {1: {(0, 0), (1, 0)}})
    assert (gone.code, gone.alternative, gone.alternative_code) == (None, None, None)
    (still,) = earlier_choice([pick(1, others[3])], {1: others}, on_offer)
    assert (still.code, still.alternative) == ("1-04a", None)  # the fare itself is there


def test_the_alternative_named_for_an_earlier_pick_with_its_fare_gone_is_kept_past_the_cap():
    stays = [on_offer_as(stayed(d(10), d(14), [300]), hotel=f"Hotel {n}") for n in range(4)]
    stays.append(stayed(d(10), d(14), [999]))
    stays = [quoted(each, f"h-{n}") for n, each in enumerate(stays)]
    gone = quoted(stayed(d(10), d(14), [380]), "h-gone")
    on_offer = {2: one_fare_each(5)}
    earlier = earlier_choice([pick(2, gone)], {2: stays}, on_offer)
    found = catalogue(on_offer=on_offer, cap=2, suggestions=[], computed=[], earlier=earlier)
    assert [each.alternative for each in found.shown] == [0, 4]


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


# The option approved earlier: the first flights at 250.00, and the hotel at 400.00.
APPROVED = [pick(1, PLANS[1][0], 1), pick(2, PLANS[2][0])]


def closest_of(earlier, plans=PLANS, requirements=ROUND, on_any_days=False, held=None):
    """The combinations computed, the last named the closest to the picks given."""
    on_offer = {
        item: {(a, f) for a, each in enumerate(alternatives) for f in range(len(each.fares))}
        for item, alternatives in plans.items()
    }
    found = computed(
        answer(
            requirements,
            plans,
            earlier=earlier,
            on_any_days=on_any_days,
            held_to_marks=held or {},
        ),
        requirements=requirements,
        plans=plans,
        on_offer=on_offer,
        rejected={},
        earlier=earlier,
        on_any_days=on_any_days,
        held_to_marks=held or {},
    )
    assert not any(c.held_to_marks for c in found if CLOSEST not in c.names)
    assert [c for c in found if c.kept] == [c for c in found if CLOSEST in c.names]
    return next(c for c in found if CLOSEST in c.names)


def test_the_closest_combination_alone_holds_the_items_held_to_marks_with_their_wishes():
    plans = {**PLANS, 1: [breaking(PLANS[1][0], "a late flight"), *PLANS[1][1:]]}
    found = closest_of(APPROVED, plans, held={1: ("w2", "w3")})
    assert found.held_to_marks == {1: ("w2", "w3")}
    assert found.priced.choices[0].alternative != 0
    assert closest_of(APPROVED, plans).held_to_marks == {}


def of_rate(alternative, *plans: str):
    """The hotel with its fares on the rate plans given."""
    fares = [
        fare.model_copy(update={"rate_plan": plan})
        for fare, plan in zip(alternative.fares, plans, strict=True)
    ]
    return alternative.model_copy(update={"fares": fares})


def test_the_closest_combination_says_for_each_item_what_it_keeps_of_the_option_approved():
    """The flights approved are kept; the hotel approved is on another rate plan; the third
    item's hotel is another; and the fourth item had no pick."""
    requirements = trip(*ROUND.items, stay(3, [P(ANNA)], 20, 22), stay(4, [P(ANNA)], 24, 26))
    chosen = stayed(d(20), d(22), [100])
    elsewhere = chosen.model_copy(
        update={"offered": chosen.offered.model_copy(update={"hotel": "Hotel Chiado"})}
    )
    plans = {
        **PLANS,
        2: [of_rate(PLANS[2][0], "SAVER", "PREPAID")],
        3: [elsewhere],
        4: [stayed(d(24), d(26), [100])],
    }
    found = closest_of([*APPROVED, pick(3, chosen)], plans, requirements)
    assert found.kept == (
        Kept(1, "the pick approved"),
        Kept(2, "other terms"),
        Kept(3, "another pick"),
        Kept(4, "no earlier pick"),
    )


def test_a_room_of_another_type_on_the_rate_plan_approved_is_not_the_pick_approved():
    single = PLANS[2][0].model_copy(
        update={"fares": [f.model_copy(update={"room": "single"}) for f in PLANS[2][0].fares]}
    )
    found = closest_of(APPROVED, {**PLANS, 2: [single]})
    assert found.kept == (Kept(1, "the pick approved"), Kept(2, "other terms"))


def on_offer_as(alternative, **changed):
    return alternative.model_copy(
        update={"offered": alternative.offered.model_copy(update=changed)}
    )


def test_the_closest_combination_tells_the_same_on_other_days_or_with_other_rooms_apart():
    """The trip is a night longer: the flight home leaves a day later on the terms approved, the
    hotel is there on its other rate alone, and the third item's hotel has a room more. Where no
    date and no room changed, each of them is another flight or another pick."""
    requirements = trip(
        flights(1, [P(ANNA)], J(10), J(15)), stay(2, [P(ANNA)], 10, 15), stay(3, [P(ANNA)], 20, 22)
    )
    third = stayed(d(20), d(22), [100])
    plans = {
        1: [flown([d(10), d(15)], [280])],
        2: [of_rate(stayed(d(10), d(15), [500]), "SAVER")],
        3: [on_offer_as(third, rooms=2)],
    }
    earlier = [*APPROVED, pick(3, third)]
    assert closest_of(earlier, plans, requirements, on_any_days=True).kept == (
        Kept(1, "the same flight", journey=1),
        Kept(1, "other days or rooms", journey=2),
        Kept(2, "other days or rooms, on other terms"),
        Kept(3, "other days or rooms"),
    )
    unchanged = closest_of(earlier, plans, requirements).kept
    assert unchanged == (
        Kept(1, "the same flight", journey=1),
        Kept(1, "another flight", journey=2),
        Kept(2, "another pick"),
        Kept(3, "another pick"),
    )


# --- told by journey, where the journeys of an item differ


def flying(*numbers: str, days=(10, 14), tickets=(([1, 2], "no refund"),)):
    """Flights at one fare, one a journey, by their numbers, on the tickets given, each by its
    journeys and its conditions."""
    found = flown([d(day) for day in days], [300])
    journeys = [
        j.model_copy(update={"segments": [j.segments[0].model_copy(update={"number": number})]})
        for j, number in zip(found.offered.journeys, numbers, strict=True)
    ]
    (fare,) = found.fares
    made = [
        fare.tickets[0].model_copy(update={"journeys": on, "fare_conditions": conditions})
        for on, conditions in tickets
    ]
    fare = fare.model_copy(update={"tickets": made})
    return on_offer_as(found, journeys=journeys).model_copy(update={"fares": [fare]})


def kept_of(alternative, approved=None, on_any_days=False) -> tuple[Kept, ...]:
    """What is kept of a ticket approved, 610 out and 620 home, by the one alternative left."""
    days = [journey.segments[0].departs.day for journey in alternative.offered.journeys]
    requirements = trip(flights(1, [P(ANNA)], *(J(day) for day in days)))
    earlier = [pick(1, approved or flying("610", "620"))]
    return closest_of(earlier, {1: [alternative]}, requirements, on_any_days).kept


SINGLES = (([1], "no refund"), ([2], "no refund"))


def test_the_journeys_of_an_item_are_told_apart_where_one_flight_alone_is_kept():
    for tickets in ((([1, 2], "no refund"),), SINGLES):
        assert kept_of(flying("610", "940", tickets=tickets)) == (
            Kept(1, "the same flight", journey=1),
            Kept(1, "another flight", journey=2),
        )


def test_the_journeys_of_an_item_are_told_apart_by_their_terms_and_their_days():
    mixed = (([1], "no refund"), ([2], "full refund"))
    assert kept_of(flying("610", "620", tickets=mixed)) == (
        Kept(1, "the same flight", journey=1),
        Kept(1, "other terms", journey=2),
    )
    a_day_later = flying("610", "620", days=(10, 15))
    assert kept_of(a_day_later, on_any_days=True) == (
        Kept(1, "the same flight", journey=1),
        Kept(1, "other days or rooms", journey=2),
    )
    assert kept_of(a_day_later) == (
        Kept(1, "the same flight", journey=1),
        Kept(1, "another flight", journey=2),
    )
    assert kept_of(flying("940", "620", days=(10, 15), tickets=mixed), on_any_days=True) == (
        Kept(1, "another flight", journey=1),
        Kept(1, "other days or rooms, on other terms", journey=2),
    )


def test_an_item_whose_journeys_keep_the_same_is_told_once():
    assert kept_of(flying("610", "620", tickets=SINGLES)) == (Kept(1, "the pick approved"),)
    dearer = (([1, 2], "full refund"),)
    assert kept_of(flying("610", "620", tickets=dearer)) == (Kept(1, "other terms"),)
    assert kept_of(flying("930", "940")) == (Kept(1, "another pick"),)
    later = flying("610", "620", days=(11, 15))
    assert kept_of(later, on_any_days=True) == (Kept(1, "other days or rooms"),)


def test_a_journey_added_or_left_out_since_the_approval_has_the_item_told_by_journey():
    """A ticket of one journey keeping its flight is not the ticket of two approved."""
    single = flying("610", days=(10,), tickets=(([1], "no refund"),))
    assert kept_of(flying("610", "940"), approved=single) == (
        Kept(1, "the same flight", journey=1),
        Kept(1, "no earlier flight", journey=2),
    )
    assert kept_of(single) == (Kept(1, "the same flight", journey=1),)


def test_an_item_of_another_kind_since_the_approval_keeps_nothing():
    room = stayed(d(10), d(14), [100])
    assert kept_of(flying("610", "620"), approved=room) == (Kept(1, "another pick"),)


def test_the_closest_combination_coinciding_with_another_is_one_entry_under_both_names():
    found = closest_of([pick(1, PLANS[1][1]), pick(2, PLANS[2][0], 1)], {**PLANS, 1: PLANS[1][1:]})
    assert found.names == (CHEAPEST, ON_DATES_ASKED, FASTEST, CLOSEST)
    assert found.kept == (Kept(1, "the pick approved"), Kept(2, "the pick approved"))


def test_the_alternatives_of_codes_combinations_are_kept_past_their_items_share():
    """A cap of two gives each item one alternative; the cheapest combination's flights are
    the second, kept beside the first."""
    shown = catalogue(
        on_offer=ON_OFFER, cap=2, suggestions=[], computed=combinations_of(), earlier=()
    ).shown
    assert [s.codes for s in shown] == [("1-01a", "1-01b"), ("1-02a",), ("2-01a", "2-01b")]
