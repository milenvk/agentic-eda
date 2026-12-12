"""Unit tests for the simulators' world: its reach, its routes, and its reproducibility."""

from itertools import combinations

from supplier_world import world
from supplier_world.world import CITIES


def test_the_world_reaches_every_inhabited_continent():
    continents = {city.continent for city in CITIES.values()}
    assert continents == {"Africa", "Asia", "Europe", "North America", "Oceania", "South America"}
    assert len(CITIES) >= 30
    assert all(city.airports and len(city.hotels) >= 3 for city in CITIES.values())


def test_every_pair_of_cities_is_connected_nonstop_or_through_one_hub():
    stranded = [
        (a.name, b.name)
        for a, b in combinations(CITIES.values(), 2)
        if not world.nonstop(a, b) and not world.connections(a, b)
    ]
    assert stranded == []


def test_distances_are_the_real_ones_near_enough():
    assert 5_300 < world.distance_km(CITIES["NYC"], CITIES["LIS"]) < 5_500
    assert 7_700 < world.distance_km(CITIES["TYO"], CITIES["SYD"]) < 7_900


def test_routes_follow_continents_and_hubs():
    assert world.nonstop(CITIES["LIS"], CITIES["OPO"])  # one continent
    assert world.nonstop(CITIES["NYC"], CITIES["LIS"])  # New York is a hub
    assert not world.nonstop(CITIES["YTO"], CITIES["RAK"])  # neither is, an ocean apart
    assert not world.nonstop(CITIES["LON"], CITIES["SYD"])  # a hub, and still out of range
    assert not world.nonstop(CITIES["LIS"], CITIES["LIS"])

    through = world.connections(CITIES["SAO"], CITIES["NBO"])
    assert through[0].name == "Johannesburg"  # the shortest detour comes first


def test_a_city_is_found_by_name_city_code_or_airport():
    assert [c.code for c in world.find_cities("lisbon")] == ["LIS"]
    assert [c.code for c in world.find_cities("NYC")] == ["NYC"]
    assert [c.code for c in world.find_cities("ewr")] == ["NYC"]  # a nearby airport
    assert world.find_cities("Atlantis") == []


def test_the_same_question_rolls_the_same_dice():
    first = world.dice("flights", "NYC", "LIS", "2026-10-01").random()
    assert first == world.dice("flights", "NYC", "LIS", "2026-10-01").random()
    assert first != world.dice("flights", "NYC", "LIS", "2026-10-02").random()


def test_the_airlines_are_full_service_with_a_hub_of_their_own_or_low_cost_with_none():
    airlines = world.AIRLINES
    assert len(airlines) >= 10
    assert all(len(code) == 2 and code == airline.code for code, airline in airlines.items())
    assert len({airline.name for airline in airlines.values()}) == len(airlines)
    for airline in airlines.values():
        if airline.kind == "full-service":
            hub = CITIES[airline.hub]
            assert hub.hub and hub.continent == airline.continent, airline.code
        else:
            assert airline.kind == "low-cost" and airline.hub is None, airline.code
    hubs = [airline.hub for airline in airlines.values() if airline.hub]
    assert len(hubs) == len(set(hubs))  # a hub of its own
    assert set(hubs) == {city.code for city in CITIES.values() if city.hub}  # every hub is one


def test_every_continent_has_full_service_and_low_cost_airlines_of_its_own():
    for continent in {city.continent for city in CITIES.values()}:
        kinds = {a.kind for a in world.AIRLINES.values() if a.continent == continent}
        assert kinds == {"full-service", "low-cost"}, continent


def test_an_airline_is_found_by_its_code_and_its_hubs_by_city():
    assert world.AIRLINES["WW"].kind == "full-service"
    assert world.hub_airline(CITIES["LIS"]).hub == "LIS"
    assert world.hub_airline(CITIES["OPO"]) is None  # Porto is no airline's hub


def test_every_city_has_twenty_to_thirty_hotels_by_its_size_and_a_hub_at_least_twenty_five():
    counts = {code: len(city.hotels) for code, city in CITIES.items()}
    assert all(20 <= n <= 30 for n in counts.values()), counts
    assert all(counts[code] >= 25 for code, city in CITIES.items() if city.hub)
    assert 800 <= sum(counts.values()) <= 900
    for city in CITIES.values():
        names = [hotel.name for hotel in city.hotels]
        assert len(names) == len(set(names)), city.code  # no two hotels of a city share a name


def test_a_hotel_keeps_its_place_in_its_city_since_its_offers_are_named_by_it():
    lisbon = [(h.name, h.stars, h.nightly) for h in CITIES["LIS"].hotels[:4]]
    madrid = [h.name for h in CITIES["MAD"].hotels[:4]]

    assert lisbon == [
        ("Pátio das Andorinhas", 3, 140),
        ("Bairro Alto Nights", 3, 110),
        ("Grande Avenida Lisboa", 5, 380),
        ("Miradouro Chiado", 4, 230),
    ]
    assert madrid == [
        "Hostal de las Letras",
        "Malasaña Verbena",
        "Casa del Retiro",
        "Gran Hotel Castellana",
    ]


def test_a_hotels_price_fits_its_stars():
    bands = {2: (30, 150), 3: (50, 250), 4: (90, 450), 5: (200, 900)}
    for city in CITIES.values():
        by_stars: dict[int, list[float]] = {}
        for hotel in city.hotels:
            low, high = bands[hotel.stars]
            assert low <= hotel.nightly <= high, (city.code, hotel.name)
            by_stars.setdefault(hotel.stars, []).append(hotel.nightly)
        medians = [sorted(p)[len(p) // 2] for _, p in sorted(by_stars.items())]
        assert medians == sorted(medians), city.code  # more stars cost more, as a rule


def test_a_hotels_amenities_are_of_the_fixed_list_each_once_in_its_order():
    order = {amenity: n for n, amenity in enumerate(world.AMENITIES)}
    every = [hotel for city in CITIES.values() for hotel in city.hotels]

    assert len(world.AMENITIES) == 8
    for hotel in every:
        places = [order[amenity] for amenity in hotel.amenities]
        assert places == sorted(set(places)), hotel.name
    assert {amenity for hotel in every for amenity in hotel.amenities} == set(world.AMENITIES)


def test_every_city_has_a_hotel_near_its_airport():
    for city in CITIES.values():
        assert any("airport" in hotel.area for hotel in city.hotels), city.code
