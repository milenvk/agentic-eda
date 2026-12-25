"""The verdict of a first option on a reopened trip (`closeness` and `closest` of
`evals/judge.py`): the wishes first, then the flights and hotels of the earlier choice kept, then
those kept on whatever days and with whatever rooms where the parties changed the dates or the
rooms since (`moved`), then its terms.

The figures are held against a listing of every combination (`brute_force.py`) on generated
trips, each with an earlier choice drawn from its plans. On the same trips, the combination
closest to the earlier choice by the order of the business (no soft limit passed, then the same
flights or hotel on the most items, then the same on whatever days and rooms on the most items,
then the same terms on the most items, then the lowest total),
computed here from the listing, is one of those named right by the verdict.
"""

import random
from collections import Counter
from dataclasses import replace

import brute_force
import generated
import pytest
from booking_agent.requirements import budget_name, coverage
from conftest import ANNA, J, P, budget, d, flights, flown, limit, stay, stayed
from conftest import trip as trip_of
from judge import (
    Closeness,
    ItemTest,
    Keep,
    Limits,
    NotJudged,
    SoftLimit,
    Together,
    Wish,
    closeness,
    closest,
    same_on_any_days,
    same_terms,
    same_thing,
)
from test_judge import plans_of
from travel_agency.events.planning import FareTicket

TRIPS = 600
FLEX, BASIC = "free exchange, refund for 100", "exchange for 150, no refund"


def picks_of(plans, choices) -> dict:
    """What is offered and the fare chosen, by item, for a combination of the listing."""
    found = {}
    for item, alternative, fare in choices:
        chosen = plans[item][alternative]
        found[item] = (chosen.offered, chosen.fares[fare])
    return found


def ticketed(fare, *conditions: tuple[list[int], str]):
    """The fare bought as the tickets given, each by its journeys and its conditions."""
    tickets = [FareTicket(journeys=j, fare_conditions=words, offer=None) for j, words in conditions]
    return fare.model_copy(update={"tickets": tickets})


def rated(fare, rate_plan: str):
    return fare.model_copy(update={"rate_plan": rate_plan})


def numbered(alternative, number: str):
    """The alternative with its first segment under another flight number."""
    journeys = [j.model_copy(deep=True) for j in alternative.offered.journeys]
    journeys[0].segments[0].number = number
    offered = alternative.offered.model_copy(update={"journeys": journeys})
    return alternative.model_copy(update={"offered": offered})


def in_hotel(alternative, name: str):
    offered = alternative.offered.model_copy(update={"hotel": name})
    return alternative.model_copy(update={"offered": offered})


# --- the two facts compared


def test_the_same_flights_are_the_same_numbers_on_the_same_days_for_every_journey():
    earlier = flown([d(10), d(14)], [500])
    same = same_thing((earlier.offered, earlier.fares[0]))
    dearer = flown([d(10), d(14)], [900])
    assert same(dearer.offered, dearer.fares[0])
    for other in (
        flown([d(11), d(14)], [500]),  # a journey on another day
        flown([d(10), d(15)], [500]),
        numbered(earlier, "999"),
        flown([d(10)], [500]),  # a journey fewer
    ):
        assert not same(other.offered, other.fares[0])


def test_the_same_hotel_is_the_same_hotel_on_the_same_dates_with_the_same_rooms():
    earlier = stayed(d(10), d(14), [400])
    same = same_thing((earlier.offered, earlier.fares[0]))
    assert same(earlier.offered, rated(earlier.fares[0], "ADVANCE"))
    two_rooms = earlier.offered.model_copy(update={"rooms": 2})
    for other in (
        in_hotel(earlier, "Hotel Baixa").offered,
        stayed(d(11), d(14), [400]).offered,
        stayed(d(10), d(13), [400]).offered,
        two_rooms,
    ):
        assert not same(other, earlier.fares[0])


def test_the_same_terms_are_the_conditions_of_every_journeys_ticket_on_whatever_flights():
    flight = flown([d(10), d(14)], [500])
    approved = ticketed(flight.fares[0], ([1, 2], FLEX))
    same = same_terms((flight.offered, approved))
    other = numbered(flight, "999").offered
    assert same(other, ticketed(flight.fares[0], ([1, 2], FLEX)))
    assert same(other, ticketed(flight.fares[0], ([1], FLEX), ([2], FLEX)))
    assert not same(flight.offered, ticketed(flight.fares[0], ([1], FLEX), ([2], BASIC)))
    assert not same(flight.offered, ticketed(flight.fares[0], ([1, 2], BASIC)))


def test_the_same_terms_of_a_stay_are_its_rate_plan_in_whatever_hotel():
    room = stayed(d(10), d(14), [400])
    same = same_terms((room.offered, room.fares[0]))
    assert same(in_hotel(room, "Hotel Baixa").offered, room.fares[0])
    assert not same(room.offered, rated(room.fares[0], "ADVANCE"))


# --- the verdict on a small trip

SMALL = trip_of(
    flights(1, [P(ANNA)], J(10)),
    stay(2, [P(ANNA)], 10, 14),
    budgets=[budget(at_most=limit(800, firm=False))],
)
BUDGET = SoftLimit("the budget", coverage(SMALL.budgets[0].covers), "at_most")


def small_plans() -> dict:
    """The flight approved at 500 and another at 300, and the hotel approved at 400 (flexible) or
    at 310 (paid in advance), and another hotel at 250, flexible."""
    approved, other = flown([d(10)], [500]), numbered(flown([d(10)], [300]), "999")
    hotel = stayed(d(10), d(14), [400, 310])
    fares = [hotel.fares[0], rated(hotel.fares[1], "ADVANCE")]
    hotel = hotel.model_copy(update={"fares": fares})
    return {1: [approved, other], 2: [hotel, in_hotel(stayed(d(10), d(14), [250]), "Baixa")]}


def small(*places: tuple[int, int, int], checks=(BUDGET,), plans=None) -> Closeness:
    plans = plans or small_plans()
    return closeness(SMALL, checks, earlier_of(plans), picks_of(plans, places), moved=False)


def earlier_of(plans) -> dict:
    return picks_of(small_plans(), [(1, 0, 0), (2, 0, 0)])


def test_the_flights_and_the_hotel_kept_come_before_the_terms_and_no_total_counts():
    # Within 800: 500 + 250 (the flight; every term), 300 + 400 (the hotel; every term),
    # 300 + 310 (the hotel, on other terms), 300 + 250 (neither; every term).
    plans = small_plans()
    best = closest(SMALL, plans, [BUDGET], earlier_of(plans), moved=False)
    assert best == Closeness(wishes=1, things=1, things_on_any_days=0, terms=2)
    assert small((1, 0, 0), (2, 1, 0)) == best
    assert small((1, 1, 0), (2, 0, 0)) == best  # at another total
    assert small((1, 1, 0), (2, 0, 1)) == Closeness(1, 1, 0, 1) < best
    assert small((1, 1, 0), (2, 1, 0)) == Closeness(1, 0, 0, 2) < Closeness(1, 1, 0, 0)
    assert small((1, 0, 0), (2, 0, 0)) == Closeness(0, 2, 0, 2) < best  # past the limit


def test_a_wish_against_a_pick_comes_before_every_pick_kept():
    plans = small_plans()
    refused = plans[1][0].offered
    against = ItemTest("another flight", 1, lambda offered, fare: offered != refused, "flight")
    best = closest(SMALL, plans, [against, BUDGET], earlier_of(plans), moved=False)
    assert best == Closeness(2, 1, 0, 2) == small((1, 1, 0), (2, 0, 0), checks=[against, BUDGET])


def test_a_kept_pick_is_no_wish():
    """The hotel's rate gone: the check naming the same hotel is a `Keep`, so it chooses nothing
    before closeness does. As a wish it would leave the flight with the hotel's other rate past
    the limit, and so the other flight."""
    plans = small_plans()
    hotel = plans[2][0]
    plans[2][0] = hotel.model_copy(update={"fares": hotel.fares[1:]})
    same = same_thing((hotel.offered, hotel.fares[0]))
    kept, wished = Keep("the same hotel", 2, same), ItemTest("the same hotel", 2, same, "hotel")
    flight_kept = (1, 0, 0), (2, 1, 0)
    best = closest(SMALL, plans, [kept, BUDGET], earlier_of(plans), moved=False)
    assert best == Closeness(1, 1, 0, 2) == small(*flight_kept, checks=[kept, BUDGET], plans=plans)
    as_wish = closest(SMALL, plans, [wished, BUDGET], earlier_of(plans), moved=False)
    assert small(*flight_kept, checks=[wished, BUDGET], plans=plans) < as_wish


def test_an_item_left_out_of_the_trip_is_kept_by_no_combination():
    plans = small_plans()
    earlier = {**earlier_of(plans), 3: earlier_of(plans)[1]}
    assert closest(SMALL, plans, [BUDGET], earlier, moved=False) == Closeness(1, 1, 0, 2)
    picks = picks_of(plans, [(1, 0, 0), (2, 1, 0)])
    assert closeness(SMALL, [BUDGET], earlier, picks, moved=False) == Closeness(1, 1, 0, 2)


def test_no_valid_combination_has_no_closeness_and_a_build_past_its_limits_is_not_judged():
    plans = small_plans()
    firm = trip_of(*SMALL.items, budgets=[budget(at_most=limit(100, firm=True))])
    assert closest(firm, plans, [], earlier_of(plans), moved=False) is None
    with pytest.raises(NotJudged):
        closest(
            SMALL,
            plans,
            [BUDGET],
            earlier_of(plans),
            moved=False,
            limits=Limits(partials=0, seconds=60.0),
        )


# --- a wish settled by the approval: known then, failed by the pick approved, not raised since

ROOMY = trip_of(*SMALL.items, budgets=[budget(at_most=limit(2000, firm=False))])
KEPT, SWITCHED = [(1, 0, 0), (2, 0, 0)], [(1, 0, 0), (2, 1, 0)]


def quiet(*settled: int) -> ItemTest:
    """A wish on the hotel, failed by the one approved and met by the Baixa."""
    in_baixa = lambda offered, fare: offered.hotel == "Baixa"
    return ItemTest("quiet", 2, in_baixa, "quiet", settled=frozenset(settled))


def measures(requirements, checks, plans=None):
    """The best measure of the small trip, and a reader of one combination's."""
    plans = plans or small_plans()
    earlier = earlier_of(plans)
    best = closest(requirements, plans, checks, earlier, moved=False)
    return best, lambda places: closeness(
        requirements, checks, earlier, picks_of(plans, places), moved=False
    )


def test_a_settled_wish_does_not_count_against_the_pick_approved():
    best, of = measures(ROOMY, [quiet(2), BUDGET])
    assert best == Closeness(2, 2, 0, 2) == of(KEPT)
    assert of(SWITCHED) == Closeness(2, 1, 0, 2) < best  # the wish met, and a pick replaced unasked


def test_a_wish_not_settled_comes_before_the_pick_approved():
    best, of = measures(ROOMY, [quiet(), BUDGET])
    assert best == Closeness(2, 1, 0, 2) == of(SWITCHED)
    assert of(KEPT) == Closeness(1, 2, 0, 2) < best


def test_a_settled_wish_still_counts_against_a_replacement_failing_it():
    plans = small_plans()
    plans[2] = [plans[2][1], in_hotel(plans[2][1], "Another")]  # the hotel approved is gone
    best, of = measures(ROOMY, [quiet(2), BUDGET], plans)
    assert best == Closeness(2, 1, 0, 2) == of([(1, 0, 0), (2, 0, 0)])
    assert of([(1, 0, 0), (2, 1, 0)]) == Closeness(1, 1, 0, 2) < best


def test_a_settled_wish_does_not_count_against_the_hotel_approved_on_other_terms():
    best, of = measures(ROOMY, [quiet(2), BUDGET])
    assert of([(1, 0, 0), (2, 0, 1)]) == Closeness(2, 2, 0, 1) < best


def test_a_settled_wish_keeps_the_hotel_approved_where_its_rate_alone_is_gone():
    plans = small_plans()
    earlier = earlier_of(plans)
    approved = plans[2][0]
    plans[2] = [approved.model_copy(update={"fares": approved.fares[1:]}), plans[2][1]]
    best = closest(ROOMY, plans, [quiet(2), BUDGET], earlier, moved=False)
    kept, switched = (picks_of(plans, places) for places in (KEPT, SWITCHED))
    checks = [quiet(2), BUDGET]
    assert best == Closeness(2, 2, 0, 1) == closeness(ROOMY, checks, earlier, kept, moved=False)
    assert closeness(ROOMY, checks, earlier, switched, moved=False) == Closeness(2, 1, 0, 2) < best


def test_a_soft_limit_passed_by_the_option_approved_counts_against_it_unless_settled():
    # Within 800 either the hotel or the flight is replaced, and the settled wish chooses neither.
    best, of = measures(SMALL, [quiet(2), BUDGET])
    assert of(KEPT) == Closeness(1, 2, 0, 2) < best == Closeness(2, 1, 0, 2)
    assert of(SWITCHED) == best == of([(1, 1, 0), (2, 0, 0)])
    best, of = measures(SMALL, [quiet(2), replace(BUDGET, settled=True)])
    assert of(KEPT) == best == Closeness(2, 2, 0, 2)


def test_a_wish_over_two_items_is_settled_for_the_item_whose_pick_failed_it_alone():
    approved = small_plans()[1][0].offered
    tests = {1: lambda offered, fare: offered == approved, 2: quiet().test}
    both = Wish("both", tests, "both", settled=frozenset({1, 2}))
    best, of = measures(ROOMY, [both])
    assert best == Closeness(1, 2, 0, 2) == of(KEPT)
    assert of([(1, 1, 0), (2, 0, 0)]) == Closeness(0, 1, 0, 2)  # the flight met the wish until now


def test_a_wish_judged_on_items_together_is_settled_while_all_their_picks_are_kept():
    def dear(settled):
        facts = {n: lambda offered, fare: fare.total.amount for n in (1, 2)}
        return Together(
            "650 at the most", facts, lambda f: sum(f.values()) <= 650, "x", settled=settled
        )

    best, of = measures(ROOMY, [dear(frozenset({1, 2}))])
    assert best == Closeness(1, 2, 0, 2) == of(KEPT)
    assert of(SWITCHED) == Closeness(0, 1, 0, 2)
    best, of = measures(ROOMY, [dear(frozenset())])
    assert best == Closeness(1, 1, 0, 1) == of([(1, 1, 0), (2, 0, 1)]) and of(KEPT).wishes == 0


# --- against the listing, on generated trips


def varied(rng: random.Random, plans) -> dict:
    """The plans with flight numbers, hotels and terms drawn from two of each."""

    def fare_of(fare):
        if fare.kind == "stay":
            return rated(fare, rng.choice(["FLEXIBLE", "ADVANCE"]))
        journeys = fare.tickets[0].journeys
        if len(journeys) > 1 and rng.random() < 0.5:
            return ticketed(fare, *(([j], rng.choice([FLEX, BASIC])) for j in journeys))
        return ticketed(fare, (journeys, rng.choice([FLEX, BASIC])))

    def alternative_of(alternative):
        if alternative.offered.kind == "stay":
            alternative = in_hotel(alternative, rng.choice(["Alfama", "Baixa"]))
        else:
            alternative = numbered(alternative, rng.choice(["401", "999"]))
        return alternative.model_copy(update={"fares": [fare_of(f) for f in alternative.fares]})

    return {item: [alternative_of(a) for a in found] for item, found in plans.items()}


def test_the_verdict_equals_a_listing_and_holds_the_combination_closest_by_the_order_ruled():
    seen = Counter()
    for seed in range(TRIPS):
        rng = random.Random(seed)
        moved = seed % 4 < 2  # the dates or the rooms changed since the approval, or neither
        requirements = generated.requirements_of(rng, rng.randint(2, 4), windows=seed % 2 == 0)
        plans = varied(rng, plans_of(rng, requirements))
        requirements = requirements.model_copy(
            update={"budgets": generated.budgets_of(rng, requirements, plans)}
        )
        listed = brute_force.listing(requirements, plans)
        if not listed:
            continue
        # The earlier choice: a combination of the plans, valid or not on the requirements now.
        earlier = picks_of(plans, rng.choice(listed).choices)
        soft = [
            SoftLimit(f"{budget_name(b.covers)} {end}", coverage(b.covers), end)
            for b in requirements.budgets
            for end in ("at_most", "at_least")
            if getattr(b, end) is not None and not getattr(b, end).firm
        ]
        against = rng.choice(list(earlier))
        refused = same_thing(earlier[against])
        wish = ItemTest("another", against, lambda o, f, no=refused: not no(o, f))
        kept = Keep("keep", against, refused)
        valid = [each for each in listed if each.past == 0]

        def measured(checks, each, trip=(requirements, plans, earlier), moved=moved) -> Closeness:
            asked, offered, before = trip
            return closeness(asked, checks, before, picks_of(offered, each.choices), moved=moved)

        settled = replace(wish, settled=frozenset({against}))
        for checks in ([*soft, kept], [wish, *soft, kept], [settled, *soft, kept]):
            best = closest(requirements, plans, checks, earlier, moved=moved)
            assert best == max((measured(checks, each) for each in valid), default=None), seed
        if not valid:
            seen["none valid"] += 1
            continue
        # The pick refused the wish when approved, so the wish settled chooses nothing.
        unasked = closest(requirements, plans, [*soft, kept], earlier, moved=moved)
        assert best == replace(unasked, wishes=unasked.wishes + 1), seed
        within = [each for each in valid if measured(soft, each).wishes == len(soft)]
        if not within:
            seen["a soft limit always passed"] += 1
            continue
        ruled = min(
            within,
            key=lambda each, moved=moved: (
                -sum(same_thing(earlier[i])(*p) for i, p in picks_of(plans, each.choices).items()),
                -sum(
                    moved and same_on_any_days(earlier[i])(*p)
                    for i, p in picks_of(plans, each.choices).items()
                ),
                -sum(same_terms(earlier[i])(*p) for i, p in picks_of(plans, each.choices).items()),
                each.total,
                each.places,
            ),
        )
        best = closest(requirements, plans, [*soft, kept], earlier, moved=moved)
        assert measured(soft, ruled) == best, seed
        seen["closest a member"] += 1
        seen["not the earlier choice"] += picks_of(plans, ruled.choices) != earlier
    assert seen["closest a member"] > TRIPS / 2 and seen["not the earlier choice"] > 50
    assert seen["none valid"] > 5 and seen["a soft limit always passed"] > 5
