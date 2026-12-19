"""A stay's ends linked to journeys: which ends state a range of the stay's own. Every expected
result is written by hand. May 2027 throughout."""

from travel_agency.events.booking import TripRequirements
from travel_agency.stay_links import OwnRange, links, own_range_at_linked_end


def requirements(departures: list[str], **stay) -> TripRequirements:
    """Anna's flights, one journey for each departure day, and her stay in Lisbon from the
    10th to the 17th, with the stay's other fields given."""
    journeys = [
        {"origin": "NYC", "destination": "LIS", "departure_date": day} for day in departures
    ]
    flights = {"kind": "flights", "journeys": journeys}
    wanted = {"kind": "stay", "city": "LIS", "check_in": "2027-05-10", "check_out": "2027-05-17"}
    return TripRequirements.model_validate(
        {
            "parties": [{"party": 1, "name": "Anna", "adults": 1, "children": []}],
            "items": [
                {"item": 1, "wanted": flights, "parties": [{"party": 1}]},
                {"item": 2, "wanted": {**wanted, **stay}, "parties": [{"party": 1}]},
            ],
            "budgets": [],
        }
    )


def ranges(trip: TripRequirements) -> tuple[OwnRange, ...]:
    return own_range_at_linked_end(trip, links(trip))


def test_a_range_at_a_check_in_tied_to_the_arriving_journey_is_found_at_that_end_alone():
    trip = requirements(["2027-05-10", "2027-05-17"], earliest_check_in="2027-05-09")
    assert ranges(trip) == (OwnRange(stay=2, end="arriving"),)


def test_a_range_at_a_check_out_tied_to_the_leaving_journey_is_found_at_that_end_alone():
    trip = requirements(["2027-05-10", "2027-05-17"], latest_check_out="2027-05-19")
    assert ranges(trip) == (OwnRange(stay=2, end="leaving"),)


def test_a_range_at_a_check_in_tied_to_an_overnight_journey_of_the_day_before_is_found():
    trip = requirements(["2027-05-09"], latest_check_in="2027-05-11")
    assert ranges(trip) == (OwnRange(stay=2, end="arriving"),)


def test_a_range_at_an_end_tied_to_no_journey_is_the_stays_own_to_state():
    trip = requirements(["2027-05-10"], earliest_check_out="2027-05-16")
    assert ranges(trip) == ()
