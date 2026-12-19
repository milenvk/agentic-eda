"""Chapter-level tests: the check of the acts' fixed amounts, on prices given in place of the
simulators' answers."""

from datetime import date
from decimal import Decimal

from amounts import cheapest, week_found
from customer_channel import LISBON, the_trip

ON = date(2027, 1, 3)
WITHIN = {1: Decimal(900), 2: Decimal(600), 3: Decimal(700), 4: Decimal(800), LISBON: Decimal("1451.92")}  # fmt: skip


def test_a_week_with_the_budget_holding_the_cheapest_fares_and_every_pool_past_the_limit_passes():
    assert week_found(ON, WITHIN) == []


def test_a_week_with_the_cheapest_fares_past_the_budget_is_found_out():
    found = week_found(ON, {**WITHIN, 1: Decimal(2000)})
    assert len(found) == 1 and "the cheapest wished fares add up to 5551.92" in found[0]


def test_a_week_with_a_hotel_with_a_pool_within_the_limit_is_found_out():
    found = week_found(ON, {**WITHIN, LISBON: Decimal(990)})
    assert len(found) == 1 and "a hotel with a pool at 990" in found[0]


def test_a_week_with_no_fare_meeting_an_items_wish_is_found_out():
    found = week_found(ON, {**WITHIN, 4: None})
    assert len(found) == 1 and "no fare meets the wish of item 4" in found[0]


class Offers:
    """The simulators' answers, the same offers for every question."""

    def __init__(self, one_way, journeys, stays) -> None:
        self.answers = {"one_way": one_way, "journeys": journeys, "availability": stays}

    def one_way(self, *_):
        return self.answers["one_way"]

    def journeys(self, *_):
        return self.answers["journeys"]

    def availability(self, *_):
        return self.answers["availability"]


def flight(total: float, stops: int = 0) -> dict:
    segments = [{}] * (stops + 1)
    return {"price": {"total": total}, "itineraries": [{"segments": segments}]}


def test_the_cheapest_flights_meeting_the_wish_are_the_lesser_of_one_ways_and_a_return_fare():
    trip = the_trip(conversation_id="amounts", today=ON)
    (anna,) = [item for item in trip.items if item.item == 1]  # her flights out and home, nonstop
    offers = Offers([flight(100.0, stops=1), flight(300.0)], [flight(500.0), flight(450.0, stops=1)], [])  # fmt: skip
    assert cheapest(anna, trip, offers, offers) == Decimal(500)  # 300 out, 300 home, or 500 both
    offers.answers["journeys"] = [flight(650.0)]
    assert cheapest(anna, trip, offers, offers) == Decimal(600)


def test_the_cheapest_stay_meeting_the_wish_and_none_where_no_stay_meets_it():
    trip = the_trip(conversation_id="amounts", today=ON)
    (lisbon,) = [item for item in trip.items if item.item == LISBON]
    pool, parking = {"total": 1500.0, "amenities": ["pool"]}, {"total": 900.0, "amenities": ["parking"]}  # fmt: skip
    assert cheapest(lisbon, trip, Offers([], [], []), Offers([], [], [pool, parking])) == Decimal(1500)  # fmt: skip
    assert cheapest(lisbon, trip, Offers([], [], []), Offers([], [], [parking])) is None
