"""Unit tests for the flights specialist's own parts (`flights.py`): the search and the
validator, the text shown to the model, the general value, the concerns of the cut, the axes
of the plan's variety, and the time of day; through the graph, on the fake airline and a
scripted model (`conftest.py`), and on candidates built by hand.
"""

import ast
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from conftest import (
    D1,
    D2,
    D3,
    D4,
    EVERYTHING,
    ROUND_TRIP,
    THREE,
    FakeAirline,
    flight_offer,
    flights,
    graph,
    itinerary,
    journey,
    journeys_of,
    line_of,
    numbers,
    ordering,
    planned,
    predicate,
    price_range,
    request,
    rows_in,
    shape,
    tickets_of,
    translated,
)

from planner import candidates
from planner import fields as fields_module
from planner import flights as flights_module
from planner import suppliers
from planner.narrowing import Order, listed
from planner.prompts import render
from planner.suppliers import Itinerary
from planner.wishes import Wishes, read
from travel_agency.events import planning
from travel_agency.events.planning import FlightSegment


# The search, and the validator


async def test_every_day_of_the_window_is_searched_one_way_and_as_returns_in_travel_order(
    model, airline, hotels
):
    window = flights(
        journey("NYC", "LIS", "2026-10-01", 1, 1), journey("LIS", "NYC", "2026-10-02", 1, 0)
    )

    await planned(graph(model, airline, hotels), request(window))

    assert sorted((origin, day) for origin, _, day in airline.searches) == [
        ("LIS", date(2026, 10, 1)),
        ("LIS", date(2026, 10, 2)),
        ("NYC", date(2026, 9, 30)),
        ("NYC", date(2026, 10, 1)),
        ("NYC", date(2026, 10, 2)),
    ]
    # Every combination of days with the way back on or after the way out.
    assert sorted(airline.return_searches) == [
        (date(2026, 9, 30), date(2026, 10, 1)),
        (date(2026, 9, 30), date(2026, 10, 2)),
        (date(2026, 10, 1), date(2026, 10, 1)),
        (date(2026, 10, 1), date(2026, 10, 2)),
        (date(2026, 10, 2), date(2026, 10, 2)),
    ]


async def test_a_journey_alone_is_searched_for_one_way_offers_only(model, airline, hotels):
    one_way = flights(journey("NYC", "LIS", "2026-10-01"))

    plan = await planned(graph(model, airline, hotels), request(one_way))

    assert airline.return_searches == []
    assert len(plan.alternatives) == 4  # four flights, a row each, each in its best fare
    assert {tickets_of(a) for a in plan.alternatives} == {1}


async def test_every_group_of_journeys_is_searched_as_one_ticket_neighbours_or_not(
    model, airline, hotels
):
    await planned(graph(model, airline, hotels), request(THREE))

    assert sorted(airline.searches) == [("LIS", "NYC", D3), ("MAD", "LIS", D2), ("NYC", "MAD", D1)]
    nyc_mad, mad_lis, lis_nyc = ("NYC", "MAD"), ("MAD", "LIS"), ("LIS", "NYC")
    assert sorted(zip(airline.return_routes, airline.return_searches)) == sorted(
        [
            ((nyc_mad, mad_lis), (D1, D2)),
            ((nyc_mad, lis_nyc), (D1, D3)),  # the first and the third journey: not neighbours
            ((mad_lis, lis_nyc), (D2, D3)),
            ((nyc_mad, mad_lis, lis_nyc), (D1, D2, D3)),
        ]
    )


async def test_a_group_of_journeys_sold_by_no_airline_contributes_no_ticket(model, airline, hotels):
    airline.unsold = {
        (("NYC", "MAD"), ("LIS", "NYC")),
        (("NYC", "MAD"), ("MAD", "LIS"), ("LIS", "NYC")),
    }

    plan = await planned(graph(model, airline, hotels), request(THREE))

    assert plan.alternatives and plan.unavailable_reason is None
    assert not any([1, 3] in shape(a) or [1, 2, 3] in shape(a) for a in plan.alternatives)
    assert any([1, 2] in shape(a) or [2, 3] in shape(a) for a in plan.alternatives)


async def test_an_offer_covering_another_number_of_journeys_than_its_search_is_left_out(
    model, hotels
):
    class AlsoOfferingAReturn(FakeAirline):
        """Answers a one-way search with a return too, the cheapest of all."""

        async def search(self, journey, adults, children):
            offers = await super().search(journey, adults, children)
            day = datetime.combine(journey.departure_date, datetime.min.time(), UTC)
            there = itinerary("WW", "1S", journey.origin, journey.destination, day, 7)
            later = day + timedelta(days=3)
            back = itinerary("WW", "2S", journey.destination, journey.origin, later, 7)
            return [*offers, flight_offer("stray return", "WW", "BASIC", 1, there, back)]

    plan = await planned(
        graph(model, AlsoOfferingAReturn(), hotels),
        request(flights(journey("NYC", "LIS", "2026-10-01"))),
    )

    assert len(plan.alternatives) == 4  # the four flights of the day
    assert "stray return" not in {
        ticket.offer.offer_id for a in plan.alternatives for f in a.fares for ticket in f.tickets
    }


def test_the_searches_of_an_item_are_counted_before_any_is_made():
    """One a journey and day, and one a group of journeys and combination of their days in
    travel order; counted without listing them."""
    three = request(
        flights(
            journey("NYC", "MAD", "2026-10-01", 3, 3),
            journey("MAD", "LIS", "2026-10-05", 3, 3),
            journey("LIS", "NYC", "2026-10-09", 3, 3),
        )
    )
    journeys = three.wanted.journeys
    listed = sum(
        len(flights_module.window(journeys[g[0]]))
        if len(g) == 1
        else len(flights_module.in_travel_order([journeys[k] for k in g]))
        for g in candidates.groups(candidates.splits(3))
    )

    assert flights_module.searches(three) == listed == 463  # under MOST_SEARCHES: searched
    four = request(flights(*journeys, journey("NYC", "LON", "2026-10-13", 3, 3)))
    assert flights_module.searches(four) > flights_module.MOST_SEARCHES == 600
    forty = request(
        flights(*[journey("NYC", "LIS", str(D1 + timedelta(days=n))) for n in range(40)])
    )
    assert flights_module.searches(forty) == 41  # past five journeys, the two plain ways only
    forty_moving = request(
        flights(*[journey("NYC", "LIS", str(D1 + timedelta(days=n)), 1, 1) for n in range(40)])
    )
    # the days of one ticket of all forty, never listed
    assert flights_module.searches(forty_moving) > 600


def test_the_most_journeys_searched_is_the_planners_own():
    """The guard's bound is a fact of the airline's timeout, not of the planning contract: the
    name is assigned in the module, and no name beginning `MOST_JOURNEYS` is imported from the
    planning contract."""
    tree = ast.parse(Path(flights_module.__file__).read_text())
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "travel_agency.events.planning"
        for alias in node.names
    }
    assigned = {
        node.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)
    }

    assert "MOST_JOURNEYS_SEARCHED" in assigned
    assert not {name for name in imported if name.startswith("MOST_JOURNEYS")}
    assert flights_module.MOST_JOURNEYS_SEARCHED == 8 > planning.MOST_JOURNEYS


async def test_an_item_needing_more_searches_than_the_most_is_searched_on_no_day_and_says_why(
    model, airline, hotels
):
    four = flights(
        *[
            journey(a, b, str(day), 3, 3)
            for (a, b), day in zip(
                [("NYC", "MAD"), ("MAD", "LIS"), ("LIS", "LON"), ("LON", "NYC")], (D1, D2, D3, D4)
            )
        ]
    )

    plan = await planned(graph(model, airline, hotels), request(four))

    assert plan.alternatives == []
    assert "does not search more than 600 times for one item" in plan.unavailable_reason
    assert "NYC to MAD, MAD to LIS, LIS to LON, and LON to NYC" in plan.unavailable_reason
    assert airline.searches == [] and airline.return_searches == [] and model.prompts() == []


async def test_the_requests_to_the_airline_are_bounded_by_one_constant(model, airline, hotels):
    airline.delay = 0.01
    window = flights(
        journey("NYC", "LIS", "2026-10-01", 3, 3), journey("LIS", "NYC", "2026-10-08", 3, 3)
    )

    await planned(graph(model, airline, hotels), request(window))

    assert len(airline.searches) == 14 and len(airline.return_searches) == 49
    assert airline.most_in_flight == suppliers.AT_ONCE == 8


async def test_the_airlines_refusal_is_a_plan_with_no_alternative_and_its_reason(
    model, airline, hotels
):
    airline.refused = "LIS"

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert plan.alternatives == [] and "LIS is no city code" in plan.unavailable_reason
    assert model.prompts() == []


async def test_an_airline_offering_nothing_ends_in_a_plan_with_no_alternative(
    model, airline, hotels
):
    airline.flies_on = set()

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert plan.alternatives == [] and "NYC to LIS" in plan.unavailable_reason
    assert model.prompts() == []


async def test_an_expired_offer_is_never_put_forward(model, airline, hotels):
    airline.expired = {"1C"}

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert len(plan.alternatives) == 9  # 3 flights each way
    assert not any("1C" in numbers(a) for a in plan.alternatives)

    airline.expired = {"1N", "2N", "1C", "1L"}
    plan = await planned(
        graph(model, airline, hotels), request(ROUND_TRIP, event_id="req-2"), "[1,2]"
    )
    assert plan.alternatives == [] and "expired" in plan.unavailable_reason


# The text shown to the model


async def test_the_translation_is_shown_the_item_its_fares_the_schema_and_the_wishes(
    model, airline, hotels
):
    await planned(graph(model, airline, hotels), request(ROUND_TRIP, price=price_range(900)))

    asked = model.variables("translate_flights")
    assert (
        "journey 1: NYC to LIS, asked for Thu 2026-10-01; it may depart that day only"
        in asked["item"]
    )
    assert "budget on this item: at most 900.00 USD (a liking)" in asked["item"]
    assert "- BASIC: exchange for 150, no refund" in asked["fares"]
    assert (
        "- airline (level journey; a code; ops == != in not_in): "
        "the airline selling the journey's ticket. Values: LC, WW."
    ) in asked["schema"]
    assert (
        "- tickets (level item; a whole number; ops == != < <= > >= in not_in): "
        "how many tickets buy the journeys together"
    ) in asked["schema"]
    assert "Values: 1, 2." in asked["schema"]
    text = render("translate_flights", **asked)
    # no way of buying said cheaper
    assert "booking" not in text.lower() and "cheaper than" not in text and "costs less" not in text
    ranking = render("rank_flights", **model.variables("rank_flights"))
    assert "booking" not in ranking.lower() and "cheaper than" not in ranking
    assert "nonstop if we can" in text


def test_the_items_text_lists_its_price_range_each_end_a_liking_or_firm_after_the_words_of_a_budget():  # fmt: skip
    """The line's first words are those of a budget, so no text read by a model changes for
    an item with no range."""
    ranged = price_range(at_most=600, at_least=300, firm=("at_least",))

    assert flights_module.item_text(request(ROUND_TRIP)).endswith("\nbudget on this item: none")
    assert flights_module.item_text(request(ROUND_TRIP, price=ranged)).endswith(
        "\nbudget on this item: at most 600.00 USD (a liking), at least 300.00 USD (firm)"
    )
    assert fields_module.price_line(request(price=price_range(at_least=1250)).price) == (
        "budget on this item: at least 1,250.00 USD (a liking)"
    )


async def test_the_rows_are_listed_by_day_each_with_every_fare_its_total_and_tickets(
    model, airline, hotels
):
    await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    lines = model.variables("rank_flights")["lines"]
    assert rows_in(lines) == [f"R{n:02d}" for n in range(1, 17)]
    first = line_of(lines, "R01")
    assert first.startswith(
        "R01 | Thu 2026-10-01 to Sun 2026-10-04, 3 nights | out WW1N NYC 06:00 > LIS 13:00, "
        "nonstop, 7h00 | back WW1N LIS 06:00 > NYC 13:00, nonstop, 7h00 | "
    )
    assert (
        " | R01a BASIC 1,080.00, one ticket; R01b BASIC out, FLEX back 1,350.00, 2 tickets; "
        "R01c FLEX out, BASIC back 1,350.00, 2 tickets; R01d FLEX 1,350.00, one ticket | "
    ) in first
    assert "> HUB (change, 1h00)" in line_of(lines, "R02")
    asked = model.variables("rank_flights")
    assert (asked["listed_by"], asked["own_order"], asked["compared"]) == ("day", "", "")


def test_a_fare_whose_terms_differ_by_airline_is_listed_once_for_each_airline_selling_it():
    flown = itinerary("KZ", "1", "NYC", "LIS", datetime(2026, 10, 1, 8, tzinfo=UTC), 7)
    offers = [
        flight_offer("a", "KZ", "BASIC", 100, flown),
        flight_offer("b", "KZ", "FLEX", 200, flown),
        flight_offer("c", "WW", "FLEX", 200, flown).model_copy(
            update={"fare_conditions": "free exchange, no refund"}
        ),
    ]

    assert flights_module.fares_text(offers) == (
        "- BASIC: exchange for 150, no refund\n"
        "- FLEX (WW): free exchange, no refund\n"
        "- FLEX (KZ): free exchange, refund for 100"
    )


# The general value


def test_the_general_value_weighs_hours_stops_bad_hours_days_and_nights_and_leaves_out_what_is_dismissed():
    asked = request(
        flights(journey("NYC", "LIS", "2026-10-01", 1, 1), journey("LIS", "NYC", "2026-10-04"))
    )
    specialist = flights_module.Flights(asked)
    # a day early, at 06:00
    early = itinerary("WW", "1E", "NYC", "LIS", datetime(2026, 9, 30, 6, tzinfo=UTC), 7, stops=1)
    home = itinerary("WW", "1H", "LIS", "NYC", datetime(2026, 10, 4, 12, tzinfo=UTC), 7)
    out = candidates.legs_of(flight_offer("o", "WW", "BASIC", 300, early), (0,))
    back = candidates.legs_of(flight_offer("b", "WW", "BASIC", 300, home), (1,))
    candidate = candidates.Candidate(
        out + back, (out[0].offer, back[0].offer), ((0,), (1,)), 60_000
    )

    # 600 + 20 an hour for 14 hours + 40 a stop + 60 a bad hour + 25 a day moved + 25 a night more
    assert specialist.value(candidate, [], []) == 60_000 + 100 * (280 + 40 + 60 + 25 + 25)
    assert specialist.value(candidate, ["stops", "day"], []) == 60_000 + 100 * (280 + 60 + 25)
    assert specialist.value(candidate, EVERYTHING, []) == 60_000
    departure_first = read(
        translated(order=[ordering("departure_time", journey=1)]),
        flights_module.schema(asked, candidates.splits(2), {}),
        flights_module.VOCABULARY,
    ).keys
    assert specialist.value(candidate, [], departure_first) == 60_000 + 100 * (280 + 40 + 25 + 25)


def test_an_order_key_on_the_departure_time_of_every_journey_frees_every_journey_of_its_bad_hour():
    asked = request(ROUND_TRIP)
    specialist = flights_module.Flights(asked)
    out = itinerary("WW", "1E", "NYC", "LIS", datetime(2026, 10, 1, 5, 30, tzinfo=UTC), 7)
    home = itinerary("WW", "2E", "LIS", "NYC", datetime(2026, 10, 4, 5, 30, tzinfo=UTC), 7)
    legs = candidates.legs_of(flight_offer("r", "WW", "BASIC", 1000, out, home), (0, 1))
    candidate = candidates.Candidate(legs, (legs[0].offer,), ((0, 1),), 100_000)
    departure_first = read(
        translated(order=[ordering("departure_time")]),
        flights_module.schema(asked, candidates.splits(2), {}),
        flights_module.VOCABULARY,
    ).keys

    # 20 an hour for 14 hours, and 60 for each journey departing at 05:30
    assert specialist.value(candidate, [], []) == 100_000 + 100 * (280 + 60 + 60)
    assert specialist.value(candidate, [], departure_first) == 100_000 + 100 * 280


# The concerns


def names(specialist, dismissed=()) -> list[str]:
    return [concern.name for concern in specialist.concerns(list(dismissed))]


def test_the_concerns_of_flights_are_the_price_the_convenience_and_the_flexibility_without_the_terms_dismissed():
    round_trip = flights_module.Flights(request(ROUND_TRIP))
    one_way = flights_module.Flights(request(flights(journey("NYC", "LIS", "2026-10-01"))))
    every = [
        "price",
        "travel time",
        "stops",
        "early or late hours",
        "days",
        "nights",
        "flexibility",
    ]

    assert names(round_trip) == every
    # one journey has no nights
    assert names(one_way) == [name for name in every if name != "nights"]
    for term, name in {
        "travel_time": "travel time",
        "stops": "stops",
        "hour": "early or late hours",
        "day": "days",
        "nights": "nights",
    }.items():
        assert names(round_trip, [term]) == [other for other in every if other != name]
    # the flexibility is open to no dismissal
    assert names(round_trip, EVERYTHING) == ["price", "flexibility"]


def test_each_concern_measures_a_candidate_over_every_journey_lower_being_better():
    asked = request(
        flights(journey("NYC", "LIS", "2026-10-01", 1, 1), journey("LIS", "NYC", "2026-10-04"))
    )
    specialist = flights_module.Flights(asked)
    # a day early, at 06:00
    early = itinerary("WW", "1E", "NYC", "LIS", datetime(2026, 9, 30, 6, tzinfo=UTC), 7, stops=1)
    home = itinerary("WW", "1H", "LIS", "NYC", datetime(2026, 10, 4, 12, tzinfo=UTC), 7)
    out = candidates.legs_of(flight_offer("o", "WW", "BASIC", 300, early), (0,))
    back = candidates.legs_of(flight_offer("b", "WW", "FLEX", 300, home), (1,))
    candidate = candidates.Candidate(
        out + back, (out[0].offer, back[0].offer), ((0,), (1,)), 60_000
    )

    measured = {concern.name: concern.measure(candidate) for concern in specialist.concerns([])}

    # 14 hours, one stop, a takeoff at 06:00 (two thirds of an early hour), a day moved, a night
    # more, and one journey of two on a fare with no free exchange
    assert measured == {
        "price": 60_000,
        "travel time": 840,
        "stops": 1,
        "early or late hours": 0.666667,
        "days": 1,
        "nights": 1,
        "flexibility": 1,
    }


@pytest.mark.parametrize(
    "departs, hours, counted",
    [
        ((8, 0), 12, 0),  # 08:00 to 20:00: neither early nor late
        ((7, 59), 12, 0.005556),  # a minute before 08:00: a 180th of an early takeoff
        ((6, 30), 12, 0.5),
        ((5, 0), 12, 1),
        ((4, 0), 12, 1),  # never more than one for a takeoff
        ((20, 0), 2, 0),  # a takeoff at 20:00 and a landing at 22:00
        ((21, 0), 2, 0.25 + 0.25),  # a takeoff an hour late of four, a landing an hour late of four
        ((0, 30), 7, 1),  # a takeoff after midnight is late, on the travel day
        ((12, 0), 14, 1),  # a landing at 02:00
        ((10, 0), 20, 0.5),  # a landing at 06:00, an hour early of two
        ((23, 0), 4, 0.75 + 1),  # a takeoff at 23:00, a landing at 03:00
    ],
)
def test_an_early_or_late_hour_is_graded_by_how_far_the_takeoff_and_the_landing_are_from_the_day(
    departs, hours, counted
):
    leg = leg_at(datetime(2027, 5, 10, *departs, tzinfo=UTC), hours)
    candidate = candidates.Candidate((leg,), (leg.offer,), ((0,),), 100)

    assert flights_module.early_or_late(candidate) == counted


def test_a_predicate_tests_the_item_one_journey_or_every_journey_of_a_candidate():
    asked = request(ROUND_TRIP)
    specialist = flights_module.Flights(asked)
    written = [
        predicate("total", "<=", "900", level="item"),
        predicate("departure_time", ">=", "07:00", journey=2),
        predicate("stops", "==", "0"),
    ]
    total, back_at, stops = read(
        translated(hard=written),
        flights_module.schema(asked, candidates.splits(2), {}),
        flights_module.VOCABULARY,
    ).hard
    out = candidates.legs_of(
        flight_offer(
            "o",
            "WW",
            "BASIC",
            400,
            itinerary("WW", "1C", "NYC", "LIS", datetime(2026, 10, 1, 8, tzinfo=UTC), 11, stops=1),
        ),
        (0,),
    )
    back = candidates.legs_of(
        flight_offer(
            "b",
            "WW",
            "BASIC",
            600,
            itinerary("WW", "1N", "LIS", "NYC", datetime(2026, 10, 4, 6, tzinfo=UTC), 7),
        ),
        (1,),
    )
    candidate = candidates.Candidate(
        out + back, (out[0].offer, back[0].offer), ((0,), (1,)), 100_000
    )

    assert specialist.tested(total)(candidate) == [100_000]
    assert specialist.tested(back_at)(candidate) == [6 * 60]
    assert specialist.tested(stops)(candidate) == [1, 0]
    assert [specialist.passes(p)(candidate) for p in (total, back_at, stops)] == [
        False,
        False,
        False,
    ]


def test_an_order_key_on_the_lowest_total_travel_time_or_stops_of_every_journey_repeats_a_concern():
    asked = request(ROUND_TRIP)
    specialist = flights_module.Flights(asked)
    written = [
        ordering("total"),
        ordering("total_travel_minutes"),
        ordering("travel_minutes"),
        ordering("stops"),
        ordering("total", "higher"),
        ordering("travel_minutes", journey=1),
        ordering("stops", journey=2),
        ordering("departure_time"),
    ]
    keys = read(
        translated(order=written),
        flights_module.schema(asked, candidates.splits(2), {}),
        flights_module.VOCABULARY,
    ).keys

    assert [specialist.repeats(key) for key in keys] == [
        "price",
        "travel time",
        "travel time",
        "stops",
        None,
        None,
        None,
        None,
    ]


# The axes of the plan's variety, and the near copies


def flying(*journeys: tuple, total: int = 50_000) -> candidates.Candidate:
    """A candidate of one-way tickets: each journey's airline, airports, and takeoff."""
    legs = tuple(
        candidates.legs_of(
            flight_offer(
                f"o{k}",
                airline,
                "BASIC",
                100,
                itinerary(airline, "1X", origin, destination, departs, 2),
            ),
            (k,),
        )[0]
        for k, (airline, origin, destination, departs) in enumerate(journeys)
    )
    return candidates.Candidate(
        legs, tuple(leg.offer for leg in legs), tuple((k,) for k in range(len(legs))), total
    )


def at(hour: int, minute: int = 0, day: int = 1) -> datetime:
    return datetime(2026, 10, day, hour, minute, tzinfo=UTC)


def round_trip(
    out: datetime, back: datetime, total: int = 50_000, airlines: tuple[str, str] = ("WW", "WW")
) -> candidates.Candidate:
    return flying((airlines[0], "NYC", "LIS", out), (airlines[1], "LIS", "NYC", back), total=total)


def test_the_axes_of_variety_are_each_journeys_departure_band_the_airlines_the_airports_and_the_days():
    specialist = flights_module.Flights(request(ROUND_TRIP))
    candidate = flying(("WW", "JFK", "LIS", at(6)), ("LC", "LIS", "EWR", at(1, 30, day=4)))

    # 06:00 is in the third band of three hours; 01:30 is 25:30 of the travel day, in the ninth
    assert specialist.variety(candidate) == [
        {2},
        {8},
        {"WW", "LC"},
        {(0, "from", "JFK"), (0, "to", "LIS"), (1, "from", "LIS"), (1, "to", "EWR")},
        {(date(2026, 10, 1), date(2026, 10, 4))},
    ]


def test_a_near_copy_flies_the_same_airlines_on_the_same_days_within_an_hour_at_a_price_within_2_percent():
    specialist = flights_module.Flights(request(ROUND_TRIP))
    one = round_trip(at(9), at(17, day=4))

    def near(other: candidates.Candidate) -> bool:
        return specialist.near_copy(one, other)

    assert near(one)
    # Each test on its edge: an hour earlier and an hour later, at 2 percent more
    assert near(round_trip(at(8), at(18, day=4), total=51_000))
    # 2 percent of the lower price
    assert specialist.near_copy(round_trip(at(8), at(18, day=4), total=51_000), one)
    # a minute more than an hour, on one journey
    assert not near(round_trip(at(7, 59), at(17, day=4)))
    assert not near(round_trip(at(9), at(18, 1, day=4)))
    assert not near(round_trip(at(9), at(17, day=4), total=51_001))  # a cent more than 2 percent
    assert not near(round_trip(at(9), at(17, day=4), total=48_999))
    # another airline on one journey
    assert not near(round_trip(at(9), at(17, day=4), airlines=("WW", "LC")))
    late, next_day = round_trip(at(9), at(23, 30, day=4)), round_trip(at(9), at(0, 10, day=5))
    assert not specialist.near_copy(late, next_day)  # 40 minutes apart, on another day


def test_the_airlines_of_a_near_copy_are_those_of_every_journey_together():
    specialist = flights_module.Flights(request(ROUND_TRIP))
    one = round_trip(at(9), at(17, day=4), airlines=("WW", "LC"))

    assert specialist.near_copy(one, round_trip(at(9), at(17, day=4), airlines=("LC", "WW")))


# A time of day is compared on the travel day


def leg_at(departs: datetime, hours: float):
    (leg,) = candidates.legs_of(
        flight_offer("o", "WW", "BASIC", 100, itinerary("WW", "1X", "JFK", "LIS", departs, hours))
    )
    return leg


def wished(*written, order=()):
    asked = request(flights(journey("NYC", "LIS", "2027-05-10")))
    schema = flights_module.schema(asked, candidates.splits(1), {})
    return flights_module.Flights(asked), read(
        translated(hard=list(written), order=list(order)), schema, flights_module.VOCABULARY
    )


def test_a_landing_after_midnight_counts_as_late_at_night_on_the_travel_day():
    late = leg_at(datetime(2027, 5, 10, 21, 0, tzinfo=UTC), 6 + 47 / 60)  # lands 03:47 the next day
    morning = leg_at(datetime(2027, 5, 10, 22, 0, tzinfo=UTC), 8.5)  # lands 06:30 the next day
    # lands 01:03 the next day
    small_hours = leg_at(datetime(2027, 5, 10, 18, 0, tzinfo=UTC), 7 + 3 / 60)
    evening = leg_at(datetime(2027, 5, 10, 14, 0, tzinfo=UTC), 7)  # lands 21:00
    assert fields_module.DAY_STARTS == 4 * 60

    specialist, by_22 = wished(predicate("arrival_time", "<=", "22:00", reading="land by 22:00"))
    test = specialist.leg_passes(by_22.hard[0])
    # A time of day alone: the day of a landing is arrival_days_later's.
    assert [test(leg) for leg in (late, morning, small_hours, evening)] == [
        False,
        True,
        False,
        True,
    ]

    specialist, by_noon = wished(
        predicate("arrival_time", "<=", "12:00", reading="land in the morning")
    )
    test = specialist.leg_passes(by_noon.hard[0])
    assert [test(leg) for leg in (late, morning, small_hours, evening)] == [
        False,
        True,
        False,
        False,
    ]

    specialist, small = wished(
        predicate("arrival_time", "<=", "02:00", reading="land by two at night")
    )
    test = specialist.leg_passes(small.hard[0])
    assert [test(leg) for leg in (late, morning, small_hours, evening)] == [False, True, True, True]


def test_an_order_key_on_a_time_of_day_puts_a_landing_after_midnight_after_one_before_it():
    specialist, wishes = wished(order=[ordering("arrival_time", reading="land early")])
    (key,) = wishes.keys
    late = candidates.Candidate(
        (leg_at(datetime(2027, 5, 10, 18, 0, tzinfo=UTC), 7 + 3 / 60),), (), ((0,),), 100
    )
    evening = candidates.Candidate(
        (leg_at(datetime(2027, 5, 10, 14, 0, tzinfo=UTC), 7),), (), ((0,),), 100
    )

    assert specialist.key_value(key, evening) < specialist.key_value(key, late)


def test_a_time_of_day_is_shown_as_the_clock_shows_it_and_the_schema_says_the_rule():
    late = leg_at(datetime(2027, 5, 10, 21, 0, tzinfo=UTC), 6 + 47 / 60)
    evening = leg_at(datetime(2027, 5, 10, 14, 0, tzinfo=UTC), 7)
    asked = request(flights(journey("NYC", "LIS", "2027-05-10")))
    schema = flights_module.schema(asked, candidates.splits(1), {(0,): [(late,), (evening,)]})
    arrival = next(f for f in flights_module.journey_fields() if f.name == "arrival_time")

    assert fields_module.show(arrival, arrival.get(late)) == "03:47"
    rule = (
        "times of day run from 04:00 to 03:59 the next morning: "
        "a landing at 01:30 is late at night, never early in the morning"
    )
    text = schema.text("USD")
    assert (
        "- arrival_time (level journey; a time of day HH:MM, UTC; "
        f"ops == != < <= > >= in not_in): the time of day the journey lands; {rule}. Values: "
        "21:00 to 03:47."
    ) in text
    assert rule in text.split("- departure_time ")[1].split("\n")[0]


async def test_a_must_to_land_by_22_removes_the_landing_after_midnight(model, airline, hotels):
    model.translation = translated(
        hard=[predicate("arrival_time", "<=", "22:00", reading="we must land by 22:00")]
    )

    plan = await planned(
        graph(model, airline, hotels), request(flights(journey("NYC", "LIS", "2026-10-01")))
    )

    # 1L lands at 03:00
    assert plan.alternatives and "1L" not in {numbers(a)[0] for a in plan.alternatives}
    assert all(
        j.segments[-1].arrives.date() == j.segments[0].departs.date()
        for a in plan.alternatives
        for j in journeys_of(a)
    )


# An order key on the shortest change


def changing(day: int, wait: int):
    """A journey from JFK to LIS through HUB on 10 May and the days after, changing in `wait`
    minutes."""
    departs = datetime(2027, 5, 10 + day, 8, tzinfo=UTC)
    onward = departs + timedelta(hours=2, minutes=wait)
    return Itinerary(
        segments=[
            FlightSegment(
                carrier="WW",
                number="1",
                origin="JFK",
                destination="HUB",
                departs=departs,
                arrives=departs + timedelta(hours=2),
            ),
            FlightSegment(
                carrier="WW",
                number="2",
                origin="HUB",
                destination="LIS",
                departs=onward,
                arrives=onward + timedelta(hours=2),
            ),
        ]
    )


def test_an_order_key_on_the_shortest_change_over_every_journey_takes_the_shortest():
    nonstop = itinerary("WW", "3", "LIS", "JFK", datetime(2027, 5, 17, 8, tzinfo=UTC), 7)
    two_tight = candidates.Candidate(
        candidates.legs_of(
            flight_offer("A", "WW", "BASIC", 500, changing(0, 60), changing(7, 60)), (0, 1)
        ),
        (),
        ((0, 1),),
        50_000,
    )
    one_easy = candidates.Candidate(
        candidates.legs_of(flight_offer("B", "WW", "BASIC", 500, changing(0, 90), nonstop), (0, 1)),
        (),
        ((0, 1),),
        50_000,
    )
    specialist = flights_module.Flights(request())
    field = next(f for f in flights_module.journey_fields() if f.name == "shortest_layover_minutes")
    key = flights_module.OrderKey(field, "higher", None, "the longer the change the better")

    assert (specialist.key_value(key, two_tight), specialist.key_value(key, one_easy)) == (60, 90)


def test_an_order_key_on_the_shortest_change_counts_the_change_of_any_journey():
    """The shortest change is the second journey's, so the first journey's alone is not read."""
    legs = candidates.legs_of(
        flight_offer("r", "WW", "BASIC", 500, changing(0, 90), changing(7, 60)), (0, 1)
    )
    candidate = candidates.Candidate(legs, (legs[0].offer,), ((0, 1),), 50_000)
    asked = request(ROUND_TRIP)
    (key,) = read(
        translated(order=[ordering("shortest_layover_minutes", "higher")]),
        flights_module.schema(asked, candidates.splits(2), {}),
        flights_module.VOCABULARY,
    ).keys

    assert flights_module.Flights(asked).key_value(key, candidate) == 60


def test_an_order_key_on_the_shortest_change_puts_a_nonstop_choice_in_the_best_band():
    """A nonstop choice has no change: it counts as the best, so it shares the best band with
    the shortest change, and the general value orders the two."""
    asked = request(
        flights(journey("JFK", "LIS", "2027-05-10"), journey("LIS", "JFK", "2027-05-17"))
    )
    specialist = flights_module.Flights(asked)
    home = itinerary("WW", "3", "LIS", "JFK", datetime(2027, 5, 17, 8, tzinfo=UTC), 7)

    def one_ticket(offer_id: str, price: int, out: Itinerary) -> candidates.Candidate:
        legs = candidates.legs_of(flight_offer(offer_id, "WW", "BASIC", price, out, home), (0, 1))
        return candidates.Candidate(legs, (legs[0].offer,), ((0, 1),), 100 * price)

    def direct(hour: int) -> Itinerary:
        return itinerary("WW", f"{hour}D", "JFK", "LIS", datetime(2027, 5, 10, hour, tzinfo=UTC), 4)

    shortest_first = read(
        translated(order=[ordering("shortest_layover_minutes")]),
        flights_module.schema(asked, candidates.splits(2), {}),
        flights_module.VOCABULARY,
    )

    def ids(rows) -> list[tuple[str, ...]]:
        return [row.choices()[0].ids for row in rows]

    rows = specialist.rows(
        [
            one_ticket("nonstop", 600, direct(8)),  # a general value of 820
            one_ticket("an hour", 500, changing(0, 60)),  # 780
            one_ticket("two hours", 400, changing(0, 120)),  # 700, six bands of minutes after
        ]
    )
    assert ids(listed(rows, shortest_first, specialist)) == [
        ("an hour",),
        ("nonstop",),
        ("two hours",),
    ]

    # Where no choice has a change, the key orders nothing.
    nonstop = specialist.rows([one_ticket(f"at {h}", 900 - 50 * h, direct(h)) for h in (8, 9, 10)])
    assert ids(listed(nonstop, shortest_first, specialist)) == ids(
        sorted(nonstop, key=Order(nonstop, Wishes(), specialist).row)
    )


def test_an_order_key_on_a_number_of_every_journey_sums_the_journeys_numbers():
    asked = request(ROUND_TRIP)
    specialist = flights_module.Flights(asked)
    out = itinerary("WW", "1C", "NYC", "LIS", datetime(2026, 10, 1, 8, tzinfo=UTC), 11, stops=1)
    home = itinerary("WW", "1C", "LIS", "NYC", datetime(2026, 10, 4, 8, tzinfo=UTC), 5, stops=1)
    legs = candidates.legs_of(flight_offer("r", "WW", "BASIC", 700, out, home), (0, 1))
    candidate = candidates.Candidate(legs, (legs[0].offer,), ((0, 1),), 70_000)
    stops, minutes = read(
        translated(order=[ordering("stops"), ordering("travel_minutes")]),
        flights_module.schema(asked, candidates.splits(2), {}),
        flights_module.VOCABULARY,
    ).keys

    assert specialist.key_value(stops, candidate) == 1 + 1
    assert specialist.key_value(minutes, candidate) == (11 + 5) * 60


def test_an_order_key_over_every_journey_on_a_day_or_a_time_reads_the_first_journey_alone():
    asked = request(ROUND_TRIP)
    out = itinerary("WW", "1", "NYC", "LIS", datetime(2026, 10, 1, 8, tzinfo=UTC), 7)
    home = itinerary("WW", "2", "LIS", "NYC", datetime(2026, 10, 4, 12, tzinfo=UTC), 5)
    legs = candidates.legs_of(flight_offer("r", "WW", "BASIC", 700, out, home), (0, 1))
    candidate = candidates.Candidate(legs, (legs[0].offer,), ((0, 1),), 70_000)
    day, departs, lands = read(
        translated(order=[ordering(f) for f in ("day", "departure_time", "arrival_time")]),
        flights_module.schema(asked, candidates.splits(2), {}),
        flights_module.VOCABULARY,
    ).keys
    specialist = flights_module.Flights(asked)

    assert specialist.key_value(day, candidate) == out.departs.date()
    assert specialist.key_value(departs, candidate) == 8 * 60
    assert specialist.key_value(lands, candidate) == 15 * 60


def test_every_journey_field_an_order_key_may_take_is_read_over_every_journey_by_a_rule_of_its_own():
    orderable = {
        f.name for f in flights_module.journey_fields() if fields_module.KINDS[f.kind].orderable
    }

    assert set(flights_module.OVER_EVERY_JOURNEY) == orderable


def test_an_order_key_over_every_journey_on_a_field_with_no_rule_raises():
    asked = request(ROUND_TRIP)
    out = itinerary("WW", "1C", "NYC", "LIS", datetime(2026, 10, 1, 8, tzinfo=UTC), 11, stops=1)
    home = itinerary("WW", "1C", "LIS", "NYC", datetime(2026, 10, 4, 8, tzinfo=UTC), 5, stops=1)
    legs = candidates.legs_of(flight_offer("r", "WW", "BASIC", 700, out, home), (0, 1))
    candidate = candidates.Candidate(legs, (legs[0].offer,), ((0, 1),), 70_000)
    seats = fields_module.Field("journey", "seats_left", "integer", "the seats left", lambda leg: 9)
    key = flights_module.OrderKey(seats, "higher", None, "")

    with pytest.raises(ValueError, match="seats_left"):
        flights_module.Flights(asked).key_value(key, candidate)


# The bound on candidates, in code's order


def test_under_the_bound_each_journeys_one_way_tickets_are_ordered_by_the_keys_applying_to_it(
    monkeypatch,
):
    """Six one-way tickets each way and no return make 36 candidates; the bound keeps three
    each way. A key of one journey orders that journey's tickets alone, the general value the
    others'; a key of the whole item orders every journey's tickets."""
    monkeypatch.setattr(candidates, "MOST_CANDIDATES", 9)
    asked = request(ROUND_TRIP)
    specialist = flights_module.Flights(asked)
    splits = candidates.splits(2)
    schema = flights_module.schema(asked, splits, {})

    def one_way(k: int, name: str, price: int, departs: datetime, hours: int):
        origin, destination = ("NYC", "LIS") if k == 0 else ("LIS", "NYC")
        flown = itinerary("WW", name, origin, destination, departs, hours)
        return candidates.legs_of(
            flight_offer(f"{k + 1}-{name}", "WW", "BASIC", price, flown), (k,)
        )

    def kept(found, *order) -> list[list[str]]:
        wishes = read(translated(order=list(order)), schema, flights_module.VOCABULARY)
        reduced = candidates.bound(splits, found, specialist.best_first(wishes)).offers
        return [[legs[0].offer.offer_id for legs in reduced[(k,)]] for k in (0, 1)]

    # Each way, departures from 08:00 to 13:00, the later the dearer.
    by_hour = {
        (k,): [
            one_way(k, f"{h}H", 100 + 10 * h, datetime(2026, 10, day, h, tzinfo=UTC), 2)
            for h in range(8, 14)
        ]
        for k, day in ((0, 1), (1, 4))
    }
    assert kept(by_hour, ordering("departure_time", "higher", journey=2)) == [
        ["1-8H", "1-9H", "1-10H"],  # the best by the general value: the cheapest
        ["2-13H", "2-12H", "2-11H"],  # the latest
    ]

    # Each way, journeys of 2 to 7 hours, the longer the cheaper: the general value prefers them.
    by_length = {
        (k,): [
            one_way(k, f"{n}X", 1000 - 100 * n, datetime(2026, 10, day, 9, tzinfo=UTC), n)
            for n in range(2, 8)
        ]
        for k, day in ((0, 1), (1, 4))
    }
    assert kept(by_length) == [["1-7X", "1-6X", "1-5X"], ["2-7X", "2-6X", "2-5X"]]
    assert kept(by_length, ordering("total_travel_minutes")) == [
        ["1-2X", "1-3X", "1-4X"],
        ["2-2X", "2-3X", "2-4X"],
    ]


# More than five journeys


async def test_an_item_of_six_journeys_is_covered_in_the_two_plain_ways_and_the_note_says_so(
    model, airline, hotels
):
    start = date(2026, 10, 1)
    loop = [("NYC", "MAD"), ("MAD", "LIS"), ("LIS", "LON"), ("LON", "NYC")]
    six = request(
        flights(*[journey(*loop[n % 4], str(start + timedelta(days=2 * n))) for n in range(6)])
    )

    assert flights_module.searches(six) == 7  # one a journey, and one of all six
    plan = await planned(graph(model, airline, hotels), six)

    assert len(airline.searches) == 6 and len(airline.return_searches) == 1
    assert {len(f.tickets) for a in plan.alternatives for f in a.fares} <= {1, 6}
    assert (
        "The item's 6 journeys are covered in two ways only, "
        "one ticket for every journey or a one-way ticket for each, "
        "since the ways of dividing more than 5 journeys into tickets grow past any use."
    ) in plan.note
