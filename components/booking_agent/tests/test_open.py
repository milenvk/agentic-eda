"""Every check of `open`, each refusal with its reason written by hand. Today is 1 February
2027 on the Trip's clock; the trips travel in March 2027 (d(10) is 10 March)."""

from datetime import date

import pytest
from booking_agent import trip as trip_module
from booking_agent.checks import check
from booking_agent.requirements import suggestions
from booking_agent.trip import Trip
from conftest import ANNA, BEA, DAVID, J, P, budget, flights, limit, stay, trip
from travel_agency.events.booking import Budget, Everything, TripItem, TripRequestRejected
from travel_agency.events.planning import Money, OriginDestination, PriceLimit, StayWanted
from trips import NOW, requested


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(trip_module, "now", lambda: NOW)


def opening(requirements):
    """The answer to a request: the fact of the trip opened, or the rejection."""
    trip, request = Trip(trip_id=1), requested(requirements)
    return trip.open(request) or trip.created(request)


def eur(amount) -> PriceLimit:
    return PriceLimit(amount=Money(amount=str(amount), currency="EUR"), firm=False)


def on(day: date, before: int = 0) -> OriginDestination:
    """A journey departing on a day of February, with a window of days before it."""
    return OriginDestination(
        origin="NYC", destination="LIS", departure_date=day, days_before=before, days_after=0
    )


def stay_on(item: int, check_in: date, check_out: date) -> TripItem:
    wanted = StayWanted(kind="stay", city="LIS", check_in=check_in, check_out=check_out)
    return TripItem(item=item, wanted=wanted, parties=[P(ANNA)])


def lisbon(*, budgets=(), stay_item=None, flights_item=None):
    """Anna and David fly to Lisbon on the 10th and home on the 14th, and share a stay between."""
    return trip(
        flights_item or flights(1, [P(ANNA), P(DAVID)], J(10), J(14)),
        stay_item or stay(2, [P(ANNA), P(DAVID)], 10, 14),
        budgets=budgets,
    )


def test_a_request_passing_every_check_opens_the_trip():
    created = opening(lisbon(budgets=[budget(at_most=limit(3000))]))
    assert (created.trip_id, created.customer_id, created.requirements_revision) == (1, 1, 1)
    assert created.trip_reference == "4SZLCW"
    assert created.conversation_id == "conversation-1"
    assert created.requirements == lisbon(budgets=[budget(at_most=limit(3000))])


REFUSED = {
    "items numbered with a gap": (
        trip(flights(1, [P(ANNA)], J(10), J(14)), stay(3, [P(ANNA)], 10, 14)),
        "the items are numbered from 1 with no gap, not 1 and 3",
    ),
    "parties numbered with a gap": (
        trip(flights(1, [P(ANNA), P(BEA)], J(10), J(14))),
        "the parties are numbered from 1 with no gap, not 1 and 3",
    ),
    "a party named by an item and absent": (
        lisbon().model_copy(update={"parties": lisbon().parties[:1]}),
        (
            "item 1 is for party 2, absent from the trip; "
            "item 2 is for party 2, absent from the trip"
        ),
    ),
    "a party named twice by one item": (
        lisbon(stay_item=stay(2, [P(ANNA), P(ANNA), P(DAVID)], 10, 14)),
        "item 2 names party 1 twice",
    ),
    "a journey departing today": (
        trip(flights(1, [P(ANNA)], on(date(2027, 2, 1)))),
        "journey 1 of item 1 may depart on 2027-02-01, not after today",
    ),
    "a journey whose window starts today": (
        trip(flights(1, [P(ANNA)], on(date(2027, 2, 3), before=2))),
        "journey 1 of item 1 may depart on 2027-02-01, not after today",
    ),
    "journeys out of travel order": (
        trip(flights(1, [P(ANNA)], J(14), J(10))),
        "journey 2 of item 1 departs before journey 1",
    ),
    "a stay checking out before it checks in": (
        lisbon(stay_item=stay(2, [P(ANNA), P(DAVID)], 14, 10)),
        "stay 2 checks out on 2027-03-10, not after it checks in on 2027-03-14",
    ),
    "a stay checking in today": (
        trip(stay_on(1, date(2027, 2, 1), date(2027, 2, 3))),
        "stay 1 may check in on 2027-02-01, not after today",
    ),
    "a party's first night before the stay": (
        lisbon(stay_item=stay(2, [P(ANNA, 9, 12), P(DAVID)], 10, 14)),
        "party 1's first night in stay 2, 2027-03-09, is outside the stay's dates",
    ),
    "a party's last night after the stay": (
        lisbon(stay_item=stay(2, [P(ANNA, None, 15), P(DAVID)], 10, 14)),
        "party 1's last night in stay 2 ends on 2027-03-15, outside the stay's dates",
    ),
    "a party with no night": (
        lisbon(stay_item=stay(2, [P(ANNA, 12, 12), P(DAVID)], 10, 14)),
        "party 1 has no night in stay 2, from 2027-03-12 to 2027-03-12",
    ),
    "dates of its own on a flights item's participation": (
        lisbon(flights_item=flights(1, [P(ANNA, 10, 14), P(DAVID)], J(10), J(14))),
        "item 1 states dates of its own for party 1: flights take no dates of a party's own",
    ),
    "a window of four days before": (
        trip(flights(1, [P(ANNA)], J(10, 4, 0))),
        "journey 1 of item 1 may move 4 days earlier, more than 3",
    ),
    "a window of four days after": (
        trip(flights(1, [P(ANNA)], J(10, 0, 4))),
        "journey 1 of item 1 may move 4 days later, more than 3",
    ),
    "a stay's own range of four days": (
        trip(stay(1, [P(ANNA)], 10, 14, earliest_check_in=6)),
        (
            "stay 1's earliest check-in, 2027-03-06, is not within 3 days before its check-in, "
            "2027-03-10"
        ),
    ),
    "a stay's own range on the wrong side": (
        trip(stay(1, [P(ANNA)], 10, 14, latest_check_out=13)),
        (
            "stay 1's latest check-out, 2027-03-13, is not within 3 days after its check-out, "
            "2027-03-14"
        ),
    ),
    "a range at an end where the stay is linked": (
        lisbon(stay_item=stay(2, [P(ANNA), P(DAVID)], 10, 14, earliest_check_in=9)),
        "stay 2 is linked to its journeys at check-in, so it states no range of its own there",
    ),
    "two journeys able to be the arriving one": (
        trip(
            flights(1, [P(ANNA)], J(10)),
            stay(2, [P(ANNA)], 10, 14),
            flights(3, [P(ANNA)], J(10)),
        ),
        (
            "party 1: journey 1 of item 1, journey 1 of item 3 could each be the arriving one "
            "of stay 2"
        ),
    ),
    "a budget naming an item absent from the trip": (
        lisbon(budgets=[budget([2, 5], at_most=limit(900))]),
        "the budget on items 2 and 5 names item 5, absent from the trip",
    ),
    "a budget covering no item": (
        trip(flights(1, [P(ANNA)], J(10), J(14)), budgets=[budget("stay", at_most=limit(900))]),
        "the budget on the stays covers no item of the trip",
    ),
    "a budget with no end": (
        lisbon(budgets=[budget()]),
        "the budget on the whole trip states neither a highest nor a lowest total",
    ),
    "a budget's end of nothing": (
        lisbon(budgets=[budget(at_most=limit(0))]),
        "the highest total of the whole trip, 0.00 USD, is not above zero",
    ),
    "a budget's ends in two currencies": (
        lisbon(
            budgets=[
                Budget(covers=Everything(kind="everything"), at_least=limit(500), at_most=eur(900))
            ]
        ),
        "the budget on the whole trip states its ends in two currencies, USD and EUR",
    ),
    "an item numbered twice": (
        trip(
            flights(1, [P(ANNA)], J(10), J(14)),
            stay(2, [P(ANNA)], 10, 14),
            stay(2, [P(ANNA)], 20, 22),
        ),
        "item 2 is numbered twice",
    ),
    "two budgets covering no item": (
        trip(
            flights(1, [P(ANNA)], J(10), J(14)),
            budgets=[budget("stay", at_most=limit(900)), budget([3], at_least=limit(100))],
        ),
        (
            "the budget on the stays covers no item of the trip; the budget on item 3 names item "
            "3, absent from the trip; the budget on item 3 covers no item of the trip"
        ),
    ),
    "two budgets on the same coverage, covering no item": (
        trip(
            flights(1, [P(ANNA)], J(10), J(14)),
            budgets=[budget("stay", at_most=limit(900)), budget("stay", at_least=limit(100))],
        ),
        (
            "the budget on the stays covers no item of the trip; the trip holds more than one "
            "budget on the stays"
        ),
    ),
    "three budgets on the stays": (
        lisbon(budgets=[budget("stay", at_most=limit(900 + n)) for n in range(3)]),
        "the trip holds more than one budget on the stays",
    ),
    "two budgets on the same items written in two orders": (
        lisbon(budgets=[budget([1, 2], at_most=limit(900)), budget([2, 1], at_most=limit(950))]),
        "the trip holds more than one budget on items 1 and 2",
    ),
    "two budgets on the same kinds written in two orders": (
        lisbon(
            budgets=[
                budget("flights and stay", at_most=limit(900)),
                budget("stay and flights", at_most=limit(950)),
            ]
        ),
        "the trip holds more than one budget on the flights and the stays",
    ),
    "a budget on the whole trip and one on every kind of it": (
        lisbon(
            budgets=[budget(at_most=limit(900)), budget("flights and stay", at_most=limit(950))]
        ),
        (
            "the budget on the whole trip and the budget on the flights and the stays cover the "
            "same items: items 1 and 2"
        ),
    ),
    "two budgets naming only items absent from the trip": (
        lisbon(budgets=[budget([5], at_most=limit(900)), budget([6], at_least=limit(1000))]),
        (
            "the budget on item 5 names item 5, absent from the trip; "
            "the budget on item 5 covers no item of the trip; "
            "the budget on item 6 names item 6, absent from the trip; "
            "the budget on item 6 covers no item of the trip"
        ),
    ),
}


@pytest.mark.parametrize("requirements, reason", REFUSED.values(), ids=REFUSED.keys())
def test_every_check_of_open_refuses_with_its_reason(requirements, reason):
    trip = Trip(trip_id=1)
    answer = trip.open(requested(requirements))
    assert isinstance(answer, TripRequestRejected)
    assert answer.reason == reason
    assert (answer.customer_id, answer.conversation_id) == (1, "conversation-1")


def test_two_budgets_covering_the_same_items_written_two_ways_are_refused():
    """One written on the kind of stays and one on the stay's number: the same items."""
    requirements = lisbon(
        budgets=[budget("stay", at_most=limit(900)), budget([2], at_most=limit(1000))]
    )
    assert opening(requirements).reason == (
        "the budget on the stays and the budget on item 2 cover the same items: item 2"
    )


def test_a_lowest_total_above_its_highest_is_refused_whatever_their_firmness():
    requirements = lisbon(
        budgets=[budget([2], at_least=limit(900), at_most=limit(800, firm=False))]
    )
    assert opening(requirements).reason == (
        "the lowest total of item 2, 900.00 USD, is above its highest total, 800.00 USD"
    )


def test_a_hotels_lowest_total_above_the_trips_highest_is_refused():
    requirements = lisbon(
        budgets=[budget(at_most=limit(1500, firm=False)), budget([2], at_least=limit(1600))]
    )
    assert opening(requirements).reason == (
        "the lowest total of item 2, 1,600.00 USD, is above the highest total of the whole "
        "trip, 1,500.00 USD, and the budget on the whole trip covers all of its items"
    )


def test_a_stays_lowest_total_above_the_highest_total_of_the_stays_is_refused():
    requirements = trip(
        flights(1, [P(ANNA)], J(10), J(14)),
        stay(2, [P(ANNA)], 10, 12),
        stay(3, [P(ANNA)], 12, 14),
        budgets=[budget([3], at_least=limit(900)), budget("stay", at_most=limit(800, firm=False))],
    )
    assert opening(requirements).reason == (
        "the lowest total of item 3, 900.00 USD, is above the highest total of the stays, "
        "800.00 USD, and the budget on the stays covers all of its items"
    )


def test_a_lowest_total_on_a_budget_of_several_items_is_accepted():
    requirements = lisbon(budgets=[budget(at_least=limit(500, firm=False))])
    assert opening(requirements).requirements == requirements


def test_a_lowest_total_equal_to_its_highest_is_accepted():
    requirements = lisbon(budgets=[budget([2], at_least=limit(800), at_most=limit(800))])
    assert opening(requirements).requirements == requirements


def test_a_parts_lowest_total_equal_to_the_wholes_highest_is_accepted():
    requirements = lisbon(budgets=[budget(at_most=limit(1500)), budget([2], at_least=limit(1500))])
    assert opening(requirements).requirements == requirements


def test_a_refused_request_leaves_the_blank_trip_as_it_was():
    trip = Trip(trip_id=1)
    trip.open(requested(lisbon(budgets=[budget()])))
    assert trip == Trip(trip_id=1)
    assert (trip.status, trip.customer_id, trip.revisions) == ("new", None, [])


def test_the_suggestions_are_checked_by_the_rules_of_open():
    """A journey departing on 2 February: a day earlier, or a window a day wider, would depart
    today, so neither is listed under the rules of a request."""
    requirements = trip(flights(1, [P(ANNA)], on(date(2027, 2, 2))))

    def listed(rules):
        found = suggestions(requirements, wishes=[], nearest_sums=None, check=rules)
        return [suggestion.label for suggestion in found]

    assert listed(lambda _: None) == [
        "Item 1 a day earlier",
        "Item 1 a day later",
        "A day more either way for journey 1 of item 1",
    ]
    assert listed(lambda changed: check(changed, today=NOW.date())) == ["Item 1 a day later"]
