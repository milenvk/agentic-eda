"""Unit tests for the airline simulator, called over HTTP as a customer of it would."""

from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from airline_reservation_system_sim import app as airline
from airline_reservation_system_sim import flights
from supplier_world import world

LISBON_TRIP = {
    "originLocationCode": "NYC",
    "destinationLocationCode": "LIS",
    "departureDate": "2026-10-01",
    "adults": 2,
}
LONDON_TO_LISBON = {"originLocationCode": "LON", "destinationLocationCode": "LIS"}
TORONTO_TO_MARRAKECH = {"originLocationCode": "YTO", "destinationLocationCode": "RAK"}
TRAVELERS = [{"id": "1", "name": {"firstName": "Ada", "lastName": "Lovelace"}}]
A_WEEK = [f"2026-10-{day:02d}" for day in range(1, 8)]  # Thursday 1 October to Wednesday 7
ADULTS = [{"id": "1", "travelerType": "ADULT"}, {"id": "2", "travelerType": "ADULT"}]


@pytest.fixture
def client() -> TestClient:
    airline.offers.clear()
    airline.orders.clear()
    return TestClient(airline.app)


def search(client: TestClient, **changes) -> list[dict]:
    response = client.get("/v2/shopping/flight-offers", params={**LISBON_TRIP, **changes})
    assert response.status_code == 200, response.text
    return response.json()["data"]


def journeys(*legs: tuple[str, str, str], travelers=ADULTS, **criteria) -> dict:
    """A search body on the Amadeus shape: one origin and destination per journey."""
    return {
        "currencyCode": "USD",
        "originDestinations": [
            {
                "id": str(n),
                "originLocationCode": origin,
                "destinationLocationCode": destination,
                "departureDateTimeRange": {"date": on},
            }
            for n, (origin, destination, on) in enumerate(legs, start=1)
        ],
        "travelers": travelers,
        "sources": ["GDS"],
        **criteria,
    }


def search_journeys(client: TestClient, *legs, **more) -> list[dict]:
    response = client.post("/v2/shopping/flight-offers", json=journeys(*legs, **more))
    assert response.status_code == 200, response.text
    return response.json()["data"]


def order_for(offer: dict) -> dict:
    return {"data": {"type": "flight-order", "flightOffers": [offer], "travelers": TRAVELERS}}


def segments(offer: dict, journey: int = 0) -> list[dict]:
    return offer["itineraries"][journey]["segments"]


def carrier(offer: dict) -> str:
    return segments(offer)[0]["carrierCode"]


def at(endpoint: dict) -> datetime:
    return datetime.fromisoformat(endpoint["at"])


def flown(itinerary: dict) -> tuple[str, ...]:
    return tuple(s["carrierCode"] + s["number"] for s in itinerary["segments"])


def basic(offers: list[dict]) -> list[dict]:
    return [o for o in offers if o["brandedFare"] == "BASIC"]


def layovers(offer: dict) -> list[int]:
    legs = segments(offer)
    return [
        int((at(later["departure"]) - at(earlier["arrival"])).total_seconds() // 60)
        for earlier, later in zip(legs, legs[1:])
    ]


def clock(endpoint: dict) -> str:
    return at(endpoint).strftime("%H:%M")


# Finding a city


def test_a_city_is_found_by_name_with_the_code_covering_its_airports(client):
    found = client.get("/v1/reference-data/locations", params={"keyword": "new york"}).json()
    assert found["data"] == [{"subType": "CITY", "name": "New York", "iataCode": "NYC"}]


# One-way offers: who flies a route, and when


def test_the_same_search_finds_the_same_offers_at_the_same_prices(client):
    def facts(offers):
        return [(o["id"], o["price"]["total"], segments(o)) for o in offers]

    assert facts(search(client)) == facts(search(client))
    assert facts(search(client)) != facts(search(client, departureDate="2026-10-02"))


def test_a_long_haul_route_is_flown_by_five_airlines_or_more_each_one_to_three_times_a_day(client):
    assert world.distance_km(world.CITIES["NYC"], world.CITIES["LIS"]) >= flights.LONG_HAUL_KM
    for day in A_WEEK:
        offers = basic(search(client, departureDate=day))
        per_airline = Counter(carrier(o) for o in offers)
        assert len(per_airline) >= 5
        assert set(per_airline.values()) <= {1, 2, 3}
        nonstop = {carrier(o) for o in offers if len(segments(o)) == 1}
        one_stop = {carrier(o) for o in offers if len(segments(o)) == 2}
        assert 1 <= len(nonstop) < len(one_stop)  # a few nonstop, most with a stop


def test_a_long_haul_connection_is_made_at_the_airlines_own_hub(client):
    for offer in search(client):
        legs = segments(offer)
        assert {leg["carrierCode"] for leg in legs} == {carrier(offer)}  # one airline throughout
        if len(legs) == 2:
            hub = world.CITIES[world.AIRLINES[carrier(offer)].hub]
            assert legs[0]["arrival"]["iataCode"] == legs[1]["departure"]["iataCode"]
            assert legs[0]["arrival"]["iataCode"] in hub.airports


def test_a_long_haul_nonstop_flies_overnight_eastbound_and_by_day_westbound(client):
    east = [o for o in search(client) if len(segments(o)) == 1]
    west = [
        o for o in search(client, originLocationCode="LIS", destinationLocationCode="NYC")
        if len(segments(o)) == 1
    ]  # fmt: skip
    assert east and west
    for offer in east:
        (flight,) = segments(offer)
        assert clock(flight["departure"]) >= "17:00"
        assert at(flight["arrival"]).date() > at(flight["departure"]).date()  # the next morning
    for offer in west:
        (flight,) = segments(offer)
        assert "07:00" <= clock(flight["departure"]) <= "17:00"
        assert at(flight["arrival"]).date() == at(flight["departure"]).date()

    def hours(offer):
        (flight,) = segments(offer)
        return (at(flight["arrival"]) - at(flight["departure"])).total_seconds() / 3600

    assert 6 < max(map(hours, east)) < min(map(hours, west)) < 9  # the jet stream, eastbound


def test_a_layover_is_sometimes_tight_and_mostly_longer(client):
    found = {}
    for origin, destination in (("NYC", "LIS"), ("LIS", "NYC"), ("SAO", "NBO"), ("TYO", "SYD")):
        route = {"originLocationCode": origin, "destinationLocationCode": destination}
        for day in A_WEEK:
            for offer in basic(search(client, **route, departureDate=day)):
                if len(segments(offer)) == 2:
                    found[offer["id"]] = layovers(offer)[0]
    minutes = list(found.values())
    assert min(minutes) >= flights.SHORTEST_LAYOVER
    tight = sum(1 for m in minutes if m < 60)
    assert 0 < tight < len(minutes) / 2


def test_a_connection_is_made_at_one_airport_with_time_to_change_planes(client):
    # Neither city is a hub and an ocean lies between them, so every journey has a stop.
    offers = search(client, **TORONTO_TO_MARRAKECH)
    assert offers
    assert search(client, **TORONTO_TO_MARRAKECH, nonStop=True) == []
    for offer in offers:
        first, onward = segments(offer)
        assert first["arrival"]["iataCode"] == onward["departure"]["iataCode"]
        assert at(onward["departure"]) - at(first["arrival"]) >= timedelta(minutes=flights.SHORTEST_LAYOVER)  # fmt: skip


def test_a_continental_route_is_flown_by_several_airlines_each_two_to_four_times_a_day(client):
    assert world.distance_km(world.CITIES["LON"], world.CITIES["LIS"]) < flights.LONG_HAUL_KM
    for day in A_WEEK:
        offers = basic(search(client, **LONDON_TO_LISBON, departureDate=day))
        nonstop = Counter(carrier(o) for o in offers if len(segments(o)) == 1)
        connecting = {carrier(o) for o in offers if len(segments(o)) == 2}
        assert len(nonstop) >= 4
        assert set(nonstop.values()) <= {2, 3, 4}
        assert 1 <= len(connecting) <= 2 and connecting <= set(nonstop)  # also a connection
        kinds = {world.AIRLINES[code].kind for code in nonstop}
        assert kinds == {"full-service", "low-cost"}


def test_low_cost_airlines_fly_at_the_worse_hours_and_full_service_at_civilised_ones(client):
    for day in A_WEEK:
        midday = Counter()
        for offer in basic(search(client, **LONDON_TO_LISBON, departureDate=day)):
            first, last = segments(offer)[0], segments(offer)[-1]
            departs, lands = clock(first["departure"]), clock(last["arrival"])
            if world.AIRLINES[carrier(offer)].kind == "full-service":
                assert "07:00" <= departs <= "20:30", offer["id"]
            elif not ("05:45" <= departs <= "06:45" or lands >= "23:00"):
                midday[carrier(offer)] += 1
        assert set(midday.values()) <= {1}  # at most one mid-day flight each


def test_each_airline_has_its_own_price_level_a_day_so_the_cheapest_changes(client):
    cheapest = []
    for day in A_WEEK:
        offers = basic(search(client, **LONDON_TO_LISBON, departureDate=day))
        cheapest.append(carrier(min(offers, key=lambda o: o["price"]["total"])))
    assert len(set(cheapest)) >= 2


def test_an_early_or_a_late_flight_costs_less_than_the_same_airlines_midday_flight(client):
    compared = 0
    for day in A_WEEK:
        by_airline = defaultdict(list)
        for offer in basic(search(client, **LONDON_TO_LISBON, departureDate=day)):
            if len(segments(offer)) == 1:
                by_airline[carrier(offer)].append(offer)
        for offers in by_airline.values():
            day_time = [o for o in offers if "07:00" <= clock(segments(o)[0]["departure"]) <= "20:30"]  # fmt: skip
            off_hours = [o for o in offers if o not in day_time]
            for cheap in off_hours:
                for dear in day_time:
                    assert cheap["price"]["total"] < dear["price"]["total"]
                    compared += 1
    assert compared


def test_every_airline_sells_two_branded_fares_on_every_flight(client):
    offers = search(client) + search(client, **LONDON_TO_LISBON)
    fares = defaultdict(set)
    for offer in offers:
        fares[flown(offer["itineraries"][0])].add(offer["brandedFare"])
    assert set(map(frozenset, fares.values())) == {frozenset({"BASIC", "FLEX"})}


def test_a_stop_is_the_cheaper_and_slower_way_to_fly(client):
    offers = basic(search(client))
    nonstop = [o for o in offers if len(segments(o)) == 1]
    one_stop = [o for o in offers if len(segments(o)) == 2]

    def mean_price(found):
        return sum(o["price"]["total"] for o in found) / len(found)

    def minutes(offer):
        return at(segments(offer)[-1]["arrival"]) - at(segments(offer)[0]["departure"])

    assert nonstop and one_stop
    assert mean_price(one_stop) < mean_price(nonstop)
    assert max(map(minutes, nonstop)) < min(map(minutes, one_stop))
    assert {segments(o)[0]["departure"]["iataCode"] for o in search(client)} <= {"JFK", "EWR"}
    assert all(len(segments(o)) == 1 for o in search(client, nonStop=True))


def test_a_fare_says_what_a_change_and_a_refund_are_charged(client):
    basic_fare = next(o for o in search(client) if o["brandedFare"] == "BASIC")
    flex = next(o for o in search(client) if o["brandedFare"] == "FLEX")

    assert basic_fare["fareRules"][1] == {
        "category": "REFUND",
        "maxPenaltyAmount": None,
        "notApplicable": True,
    }
    assert flex["price"]["total"] > basic_fare["price"]["total"]
    assert flex["price"]["currency"] == "USD"


def test_a_child_flies_for_less_and_a_held_infant_for_a_tenth(client):
    def cheapest(**party) -> float:
        return min(o["price"]["total"] for o in search(client, **party))

    couple = cheapest(adults=2)
    adult_fare = couple / 2

    assert cheapest(adults=2, children=1) == pytest.approx(couple + 0.75 * adult_fare, abs=0.02)
    assert cheapest(adults=2, infants=1) == pytest.approx(couple + 0.1 * adult_fare, abs=0.02)
    assert search(client, adults=2, children=1, infants=1)[0]["id"].endswith("2ADT1CHD1INF")


def test_an_adult_holds_one_infant_at_most(client):
    asked = {**LISBON_TRIP, "adults": 1, "infants": 2}
    response = client.get("/v2/shopping/flight-offers", params=asked)
    assert response.status_code == 400
    assert "infant" in response.json()["detail"]


def test_a_party_of_more_than_nine_is_refused_with_the_airlines_reason_by_get_as_by_post(client):
    for party in ({"adults": 10}, {"adults": 9, "children": 1}):
        response = client.get("/v2/shopping/flight-offers", params={**LISBON_TRIP, **party})
        assert response.status_code == 400, response.text
        assert response.json()["detail"] == "one search seats 9 travellers at most"
    ten = [{"id": str(n), "travelerType": "ADULT"} for n in range(1, 11)]
    response = client.post("/v2/shopping/flight-offers", json=journeys(("NYC", "LIS", "2026-10-01"), travelers=ten))  # fmt: skip
    assert response.status_code == 400
    assert response.json()["detail"] == "one search seats 9 travellers at most"
    response = client.get("/v2/shopping/flight-offers", params={**LISBON_TRIP, "adults": 0})
    assert response.status_code == 400 and "one adult at least" in response.json()["detail"]


def test_an_airport_code_keeps_the_journey_to_that_airport(client):
    from_newark = search(client, originLocationCode="EWR")
    assert from_newark
    assert {segments(o)[0]["departure"]["iataCode"] for o in from_newark} == {"EWR"}


def test_an_unknown_city_code_is_refused_with_where_to_find_one(client):
    response = client.get(
        "/v2/shopping/flight-offers", params={**LISBON_TRIP, "destinationLocationCode": "XXX"}
    )
    assert response.status_code == 400
    assert "/v1/reference-data/locations" in response.json()["detail"]


# Searching several journeys at once: return offers


def test_a_search_for_one_journey_by_post_finds_the_one_way_offers(client):
    by_post = search_journeys(client, ("NYC", "LIS", "2026-10-01"))
    by_get = search(client)
    assert [(o["id"], o["price"]) for o in by_post] == [(o["id"], o["price"]) for o in by_get]


def test_a_search_for_two_journeys_finds_return_offers_of_one_airline_in_one_fare(client):
    offers = search_journeys(client, ("NYC", "LIS", "2026-10-01"), ("LIS", "NYC", "2026-10-05"))
    assert len({carrier(o) for o in offers}) >= 5
    assert len({o["id"] for o in offers}) == len(offers)
    for offer in offers:
        out, back = offer["itineraries"]
        assert {s["carrierCode"] for i in (out, back) for s in i["segments"]} == {carrier(offer)}
        assert at(back["segments"][0]["departure"]) > at(out["segments"][-1]["arrival"])
        assert (out["segments"][0]["departure"]["at"][:10], back["segments"][0]["departure"]["at"][:10]) == ("2026-10-01", "2026-10-05")  # fmt: skip
        assert offer["brandedFare"] in ("BASIC", "FLEX")


def one_ways_of(client: TestClient, legs) -> dict:
    """Each one-way offer of the journeys, by its flights and fare."""
    found = {}
    for origin, destination, on in legs:
        route = {"originLocationCode": origin, "destinationLocationCode": destination}
        for offer in search(client, **route, departureDate=on):
            found[flown(offer["itineraries"][0]), offer["brandedFare"]] = offer
    return found


def ratios(client: TestClient, *legs) -> dict[str, set[float]]:
    """Per kind of airline, each return's price over the sum of its one-way offers' prices,
    leaving out an airline selling a journey on sale."""
    one_ways = one_ways_of(client, legs)
    found = defaultdict(set)
    for offer in search_journeys(client, *legs):
        airline_of = world.AIRLINES[carrier(offer)]
        if any(flights.on_sale(airline_of, *leg_of(leg)) for leg in legs):
            continue
        parts = [one_ways[flown(i), offer["brandedFare"]] for i in offer["itineraries"]]
        total = sum(part["price"]["total"] for part in parts)
        found[airline_of.kind].add(round(offer["price"]["total"] / total, 2))
    return found


def leg_of(leg: tuple[str, str, str]) -> tuple:
    origin, destination, on = leg
    return world.CITIES[origin], world.CITIES[destination], date.fromisoformat(on)


def test_a_full_service_return_costs_less_than_its_one_ways_and_least_with_a_saturday_night(client):
    weekday = ratios(client, ("LON", "LIS", "2026-10-05"), ("LIS", "LON", "2026-10-08"))
    saturday = ratios(client, ("LON", "LIS", "2026-10-01"), ("LIS", "LON", "2026-10-05"))
    assert weekday["full-service"] == {0.88} and saturday["full-service"] == {0.80}

    weekday = ratios(client, ("NYC", "LIS", "2026-10-05"), ("LIS", "NYC", "2026-10-08"))
    saturday = ratios(client, ("NYC", "LIS", "2026-10-01"), ("LIS", "NYC", "2026-10-05"))
    assert weekday["full-service"] == {0.70} and saturday["full-service"] == {0.62}


def test_a_low_cost_return_costs_exactly_its_one_ways(client):
    legs = (("LON", "LIS", "2026-10-01"), ("LIS", "LON", "2026-10-05"))
    one_ways = one_ways_of(client, legs)
    low_cost = [o for o in search_journeys(client, *legs) if world.AIRLINES[carrier(o)].kind == "low-cost"]  # fmt: skip
    assert low_cost
    for offer in low_cost:
        parts = [one_ways[flown(i), offer["brandedFare"]]["price"]["total"] for i in offer["itineraries"]]  # fmt: skip
        assert offer["price"]["total"] == round(sum(parts), 2)


def test_on_a_few_sale_days_a_full_service_airlines_one_ways_cost_less_than_its_return(client):
    lon, lis = world.CITIES["LON"], world.CITIES["LIS"]
    flying = {carrier(o) for o in search(client, **LONDON_TO_LISBON)}
    full_service = [world.AIRLINES[code] for code in flying if world.AIRLINES[code].kind == "full-service"]  # fmt: skip
    days = [date(2026, 10, 1) + timedelta(days=n) for n in range(365)]
    on_sale = {(a.code, d) for a in full_service for d in days if flights.on_sale(a, lon, lis, d)}
    assert 0 < len(on_sale) < 0.15 * len(full_service) * len(days)  # a few
    assert {(code, d) for code, d in on_sale if not flights.on_sale(world.AIRLINES[code], lis, lon, d)} == set()  # both ways  # fmt: skip

    code, day = min((code, d) for code, d in on_sale if (code, d + timedelta(days=3)) in on_sale)
    legs = (("LON", "LIS", str(day)), ("LIS", "LON", str(day + timedelta(days=3))))
    one_ways = one_ways_of(client, legs)
    returns = [o for o in search_journeys(client, *legs) if carrier(o) == code]
    assert returns
    for offer in returns:
        parts = [one_ways[flown(i), offer["brandedFare"]]["price"]["total"] for i in offer["itineraries"]]  # fmt: skip
        assert sum(parts) < offer["price"]["total"]


def test_both_readers_of_an_airlines_kind_refuse_a_kind_neither_names():
    # Built past its validation: the world's airlines are full-service or low-cost alone.
    charter = world.Airline.model_construct(**(world.AIRLINES["UN"].model_dump() | {"kind": "charter"}))  # fmt: skip
    lon, lis = world.CITIES["LON"], world.CITIES["LIS"]
    with pytest.raises(ValueError, match="charter"):
        flights.on_sale(charter, lon, lis, date(2026, 10, 1))
    flight = flights.Flight(charter, [], 100.0, 1.0)
    with pytest.raises(ValueError, match="charter"):
        flights._return((flight, flight), "BASIC", flights.Party(1, 0, 0), long_haul=False)


def test_an_open_jaw_trip_is_priced_like_a_return(client):
    legs = (("NYC", "MAD", "2026-10-01"), ("LIS", "NYC", "2026-10-05"))
    assert search_journeys(client, *legs)
    assert ratios(client, *legs)["full-service"] == {0.62}


def test_a_trip_of_three_journeys_finds_offers_of_one_airline_for_all_three(client):
    legs = (
        ("NYC", "MAD", "2026-10-01"),
        ("MAD", "LIS", "2026-10-04"),
        ("LIS", "NYC", "2026-10-08"),
    )
    offers = search_journeys(client, *legs)
    assert offers
    assert all(len(o["itineraries"]) == 3 for o in offers)


def test_a_search_of_several_journeys_seats_and_holds_travellers_by_their_type(client):
    family = [
        {"id": "1", "travelerType": "ADULT"},
        {"id": "2", "travelerType": "CHILD"},
        {"id": "3", "travelerType": "HELD_INFANT", "associatedAdultId": "1"},
    ]
    legs = (("NYC", "LIS", "2026-10-01"), ("LIS", "NYC", "2026-10-05"))
    assert search_journeys(client, *legs, travelers=family)[0]["id"].endswith("1ADT1CHD1INF")

    two_infants = [*family, {"id": "4", "travelerType": "HELD_INFANT", "associatedAdultId": "1"}]
    asked = journeys(*legs, travelers=two_infants)
    response = client.post("/v2/shopping/flight-offers", json=asked)
    assert response.status_code == 400
    assert "infant" in response.json()["detail"]


def test_a_search_of_several_journeys_may_ask_for_nonstop_flights_only(client):
    legs = (("NYC", "LIS", "2026-10-01"), ("LIS", "NYC", "2026-10-05"))
    nonstop = {"searchCriteria": {"flightFilters": {"connectionRestriction": {"maxNumberOfConnections": 0}}}}  # fmt: skip
    offers = search_journeys(client, *legs, **nonstop)
    assert offers
    assert all(len(i["segments"]) == 1 for o in offers for i in o["itineraries"])


def test_a_search_of_several_journeys_refuses_an_unknown_city(client):
    legs = (("NYC", "XXX", "2026-10-01"), ("XXX", "NYC", "2026-10-05"))
    response = client.post("/v2/shopping/flight-offers", json=journeys(*legs))
    assert response.status_code == 400
    assert "/v1/reference-data/locations" in response.json()["detail"]


# Offer ids: one offer, one flight on one route


def every_route() -> list[tuple]:
    cities = list(world.CITIES.values())
    return [(flights.Place(a, a.airports), flights.Place(b, b.airports)) for a in cities for b in cities if a.code != b.code]  # fmt: skip


def itineraries_of(offer) -> tuple:
    return tuple(tuple((s.carrier_code + s.number, s.departure.iata_code, s.arrival.iata_code, s.departure.at) for s in i.segments) for i in offer.itineraries)  # fmt: skip


@pytest.mark.parametrize("day", [date(2027, 5, 10), date(2027, 6, 29)])
def test_no_two_one_way_offers_of_a_day_share_an_id_over_every_route(day):
    """An airline numbers its flights per route, so one number may fly several routes; the
    route in the id keeps their offers apart. 2027-05-10 is the day of GG981's four routes."""
    party = flights.Party(1, 0, 0)
    named: dict[str, set] = defaultdict(set)
    for origin, destination in every_route():
        for offer in flights.search(origin, destination, day, party, False):
            named[offer.id].add(itineraries_of(offer))
    assert len(named) > 10_000
    assert {offer_id: flown for offer_id, flown in named.items() if len(flown) > 1} == {}
    again = {o.id for o in flights.search(*every_route()[0], day, party, False)}
    assert again <= set(named)  # the same search, the same ids


def test_no_two_offers_of_several_journeys_share_an_id_over_a_sample_of_chained_routes():
    """Journeys chained through one city on one day and the next (X to Y, then Y to Z), as a
    trip planned item by item asks for them: a sample of the routes, as the suite's time allows."""
    import random

    party = flights.Party(1, 0, 0)
    cities = list(world.CITIES.values())
    pick = random.Random("chained routes")
    named: dict[str, set] = defaultdict(set)
    day = date(2027, 6, 29)
    for _ in range(60):
        x, y, z = pick.sample(cities, 3)
        legs = [(flights.Place(x, x.airports), flights.Place(y, y.airports), day), (flights.Place(y, y.airports), flights.Place(z, z.airports), day + timedelta(days=pick.choice((0, 1))))]  # fmt: skip
        for offer in flights.search_journeys(legs, party, False):
            named[offer.id].add(itineraries_of(offer))
        for origin, destination, on in legs:
            for offer in flights.search(origin, destination, on, party, False):
                named[offer.id].add(itineraries_of(offer))
    assert {offer_id: flown for offer_id, flown in named.items() if len(flown) > 1} == {}


def test_a_flight_number_flying_two_routes_is_two_offers_and_each_is_priced_as_made(client):
    """GG981 flies from Bangkok and from New York to San Francisco on 2027-05-10: the offer of
    each route is priced as that route's flight, whichever route was searched last."""
    day = "2027-05-10"
    found = {}
    for origin in ("BKK", "NYC"):
        offers = search(client, originLocationCode=origin, destinationLocationCode="SFO", departureDate=day, adults=1)  # fmt: skip
        found[origin] = next(o for o in basic(offers) if flown(o["itineraries"][0]) == ("GG981",))
    assert found["BKK"]["id"] != found["NYC"]["id"]

    body = {"data": {"type": "flight-offers-pricing", "flightOffers": [found["BKK"]]}}
    confirmed = client.post("/v1/shopping/flight-offers/pricing", json=body).json()["data"]["flightOffers"][0]  # fmt: skip
    assert segments(confirmed)[0]["departure"]["iataCode"] == "BKK"
    assert confirmed["price"] == found["BKK"]["price"]


def test_searches_drop_the_offers_past_their_expiry(client):
    stale = search(client)[0]
    airline.offers[stale["id"]].expires_at = datetime.now(UTC) - timedelta(seconds=1)
    kept = search(client, departureDate="2026-10-02")[0]

    search(client, **LONDON_TO_LISBON, departureDate="2026-10-03")

    assert stale["id"] not in airline.offers and kept["id"] in airline.offers
    search_journeys(client, ("NYC", "LIS", "2026-10-01"), ("LIS", "NYC", "2026-10-05"))
    assert all(offer.expires_at > datetime.now(UTC) for offer in airline.offers.values())


def test_searches_at_the_same_time_drop_the_expired_offers_without_an_error(client):
    """FastAPI runs the endpoints in threads, so several searches may drop expired offers at once."""
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace

    past = datetime.now(UTC) - timedelta(seconds=1)
    airline.offers.update({f"old-{n}": SimpleNamespace(id=f"old-{n}", expires_at=past) for n in range(400_000)})  # fmt: skip

    with ThreadPoolExecutor(max_workers=8) as pool:
        searches = [pool.submit(airline._keep, []) for _ in range(8)]
    failures = [search.exception() for search in searches if search.exception()]

    assert failures == [] and not any(offer_id.startswith("old-") for offer_id in airline.offers)


# Confirming a price and holding seats


def test_a_price_is_confirmed_for_an_offer_the_airline_made(client):
    offer = search(client)[0]
    tampered = {**offer, "price": {"currency": "USD", "total": 1.0}}
    body = {"data": {"type": "flight-offers-pricing", "flightOffers": [tampered]}}

    confirmed = client.post("/v1/shopping/flight-offers/pricing", json=body).json()
    assert confirmed["data"]["flightOffers"][0]["price"] == offer["price"]  # as it was quoted

    tampered["id"] = "an-offer-nobody-made"
    assert client.post("/v1/shopping/flight-offers/pricing", json=body).status_code == 400


def test_an_expired_offer_is_refused(client):
    offer = search(client)[0]
    airline.offers[offer["id"]].expires_at = datetime.now(UTC) - timedelta(seconds=1)
    body = {"data": {"type": "flight-offers-pricing", "flightOffers": [offer]}}

    response = client.post("/v1/shopping/flight-offers/pricing", json=body)
    assert response.status_code == 400
    assert "expired" in response.json()["detail"]


def test_an_order_holds_seats_until_it_is_cancelled(client):
    body = order_for(search(client)[0])

    created = client.post("/v1/booking/flight-orders", json=body)
    assert created.status_code == 201
    order = created.json()["data"]
    assert order["ticketingAgreement"]["option"] == "DELAY_TO_CANCEL"
    assert order["travelers"] == TRAVELERS

    path = f"/v1/booking/flight-orders/{order['id']}"
    assert client.get(path).json()["data"] == order
    assert client.delete(path).status_code == 204
    assert client.get(path).status_code == 404


def test_a_return_offer_is_priced_ordered_and_cancelled_as_one_offer(client):
    offer = search_journeys(client, ("NYC", "LIS", "2026-10-01"), ("LIS", "NYC", "2026-10-05"))[0]
    body = {"data": {"type": "flight-offers-pricing", "flightOffers": [offer]}}
    confirmed = client.post("/v1/shopping/flight-offers/pricing", json=body).json()["data"]
    assert confirmed["flightOffers"][0]["price"] == offer["price"]
    assert len(confirmed["flightOffers"][0]["itineraries"]) == 2

    order = client.post("/v1/booking/flight-orders", json=order_for(offer)).json()["data"]
    assert [o["id"] for o in order["flightOffers"]] == [offer["id"]]  # one order, one offer
    path = f"/v1/booking/flight-orders/{order['id']}"
    assert client.get(path).json()["data"] == order
    assert client.delete(path).status_code == 204
    assert client.get(path).status_code == 404


def test_a_hold_lapses_by_itself(client):
    body = order_for(search(client)[0])
    order = client.post("/v1/booking/flight-orders", json=body).json()["data"]

    held = airline.orders[order["id"]]
    held.ticketing_agreement.date_time = datetime.now(UTC) - timedelta(seconds=1)

    assert client.get(f"/v1/booking/flight-orders/{order['id']}").status_code == 404
