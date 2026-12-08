"""Unit tests for the Planner's graph, and for the agent as the activator hosts it."""

import asyncio
import json
import threading
from contextlib import asynccontextmanager
from datetime import date, timedelta
from decimal import Decimal

import pytest
from conftest import GONE, HOTELS, ROUND_TRIP, SOON, flights, journey, request, stay

from agentic_eda import connect, eda
from agentic_eda.activator import Activator
from agentic_eda.broker import PoisonPill, WireEvent
from agentic_eda.contracts import data_of
from agentic_eda.hydration import NoHydration
from planner import graph as planner_graph
from planner import tickets
from planner.graph import CAP, FlightsBrief, StayBrief, build_graph
from planner.prompts import render
from travel_agency.event_types import PLAN_PROPOSED, PLAN_REQUESTED
from travel_agency.events.planning import PlanProposed, PlanRequested

THREE_JOURNEYS = flights(
    journey("NYC", "MAD", "2026-10-01"), journey("MAD", "LIS", "2026-10-04"), journey("LIS", "NYC", "2026-10-08")
)  # fmt: skip


def graph(model, airline, hotels):
    return build_graph(ask=model, airline=airline, hotels=hotels, hydration=NoHydration())


async def planned(compiled, asked: PlanRequested, thread: str = "[1,1]") -> PlanProposed:
    state = await compiled.ainvoke({"request": asked}, config={"configurable": {"thread_id": thread}})
    return state["plan"]


def ids(alternative) -> tuple[str, ...]:
    offered = alternative.offered
    if offered.kind == "stay":
        return (offered.offer.offer_id,)
    return tuple(flight.offer.offer_id for flight in offered.flights)


def totals(alternatives) -> list[Decimal]:
    return [alternative.total.amount for alternative in alternatives]


def departures(alternative) -> tuple[date, ...]:
    return tuple(flight.segments[0].departs.date() for flight in alternative.offered.flights)


def flight_numbers(alternative) -> list[str]:
    return [flight.segments[0].number for flight in alternative.offered.flights]


# Routing


async def test_a_flights_item_is_planned_by_the_flights_specialist_alone(model, airline, hotels):
    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert airline.searches and not hotels.asked
    assert model.prompts() == ["brief_flights", "order"]
    assert {alternative.offered.kind for alternative in plan.alternatives} == {"flights"}


async def test_a_stay_is_planned_by_the_stays_specialist_alone(model, airline, hotels):
    plan = await planned(graph(model, airline, hotels), request(stay(), item=2), "[1,2]")

    assert hotels.asked and not airline.searches
    assert model.prompts() == ["brief_stay", "order"]
    assert (plan.trip_id, plan.item, plan.request_id) == (1, 2, "1-2")  # the request answered
    assert {alternative.offered.kind for alternative in plan.alternatives} == {"stay"}


# Flights on the dates asked for


async def test_a_ticket_of_two_journeys_is_offered_whole(model, airline, hotels):
    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    cheapest = next(a for a in plan.alternatives if a.basis == "cheapest")
    out, back = cheapest.offered.flights
    assert (out.segments[0].origin, back.segments[0].origin) == ("NYC", "LIS")  # travel order
    assert ids(cheapest) == ("C1-NYCLIS-1001-BASIC", "C1-LISNYC-1004-BASIC")  # the offers, as made
    assert cheapest.total.amount == out.offer.price.amount + back.offer.price.amount == Decimal("800.00")  # fmt: skip
    assert out.fare_conditions == "exchange for 150, no refund"


async def test_a_round_trip_of_mixed_fare_brands_is_put_forward_whole_with_the_picks_first(
    model, airline, hotels
):
    model.pick = lambda codes: [codes[40], codes[7], codes[63]]

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert len(plan.alternatives) == 64  # every ticket found: eight offers each way, brands mixed
    listed = model.variables("order")
    assert listed["count"] == 64
    picked = [a.rationale for a in plan.alternatives[:3]]
    assert all(reason.endswith("suits them") for reason in picked)  # the model's reasons
    assert totals(plan.alternatives[3:]) == sorted(totals(plan.alternatives[3:]))  # then by price
    assert len({ids(a) for a in plan.alternatives}) == 64


async def test_under_the_cap_every_offer_is_put_forward_the_picks_first_the_rest_cheapest_first(
    model, airline, hotels
):
    airline.offers_per_journey = {("LIS", "NYC"): 4}  # 8 out and 4 back: 32 tickets
    model.pick = lambda codes: [codes[30], codes[2], codes[17], codes[9], codes[25]]

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert len(plan.alternatives) == 32
    named = codes_named = [line for line in model.variables("order")["offers"].splitlines()]
    assert len(named) == 32
    first_five = [a.rationale for a in plan.alternatives[:5]]
    assert first_five == [f"{code} suits them" for code in ("T31", "T03", "T18", "T10", "T26")]
    rest = plan.alternatives[5:]
    assert totals(rest) == sorted(totals(rest))
    assert all(a.rationale.endswith("cheapest first.") or a.basis != "other" for a in rest)
    assert codes_named  # listed one per line, each with its code


async def test_the_order_step_is_told_every_offer_is_put_forward_under_the_cap(model, airline, hotels):
    await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    prompt = render("order", **model.variables("order"))
    assert "Every offer listed is put forward" in prompt
    assert "is lost" not in prompt  # said only when the Planner must cut


async def test_above_the_cap_the_first_64_are_kept_with_the_cheapest_the_fastest_and_the_best_value(
    model, airline, hotels
):
    airline.offers_per_journey = {("NYC", "LIS"): 10, ("LIS", "NYC"): 10}  # 100 tickets
    model.pick = lambda codes: codes[-10:]  # the ten dearest

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert len(plan.alternatives) == CAP == 64
    assert model.prompts()[-1] == "order_cut"
    assert "is lost" in render("order_cut", **model.variables("order_cut"))
    bases = [a.basis for a in plan.alternatives]
    assert {"cheapest", "fastest", "best value"} <= set(bases)
    assert all(a.rationale.endswith("suits them") for a in plan.alternatives[:10])


async def test_a_ticket_of_three_journeys_is_ordered_by_journey_and_cut_to_64(model, airline, hotels):
    model.pick = lambda codes: [code for code in codes if code.endswith("-02")]  # each journey's second

    plan = await planned(graph(model, airline, hotels), request(THREE_JOURNEYS))

    assert model.prompts() == ["brief_flights", "order_journeys"]
    listed = model.variables("order_journeys")
    assert listed["count"] == 512  # whole tickets found: too many to list
    assert len(codes := [json.loads(line)["code"] for line in listed["offers"].splitlines() if line.startswith("{")]) == 24  # fmt: skip
    assert codes[0] == "J1-01"
    assert len(plan.alternatives) == 64
    first = plan.alternatives[0]
    assert ids(first) == ("N1-NYCMAD-1001-FLEX", "N1-MADLIS-1004-FLEX", "N1-LISNYC-1008-FLEX")  # the named offers
    assert {"cheapest", "fastest", "best value"} <= {a.basis for a in plan.alternatives}


async def test_above_100_tickets_at_most_five_offers_of_each_journey_named_by_the_model_are_used(
    model, airline, hotels
):
    model.pick = lambda codes: list(reversed(codes))  # all eight of every journey, the dearest first

    plan = await planned(graph(model, airline, hotels), request(THREE_JOURNEYS))

    # The first five named of each journey are its offers 08 to 04: N2 on FLEX, C1, and C2.
    built = [a for a in plan.alternatives if a.rationale == planner_graph.BUILT_FROM_NAMED]
    assert built
    for alternative in built:
        for flight in alternative.offered.flights:
            assert flight.segments[0].number in {"N2", "C1", "C2"}
            assert not flight.offer.offer_id.startswith("N2-") or flight.offer.offer_id.endswith("-FLEX")


async def test_above_100_tickets_a_journey_with_no_offer_named_keeps_the_models_picks_for_the_others(
    model, airline, hotels
):
    model.pick = lambda codes: ["J1-02", "J2-03"]  # none named for the third journey

    plan = await planned(graph(model, airline, hotels), request(THREE_JOURNEYS))

    first = plan.alternatives[:8]  # one ticket for each of the third journey's eight offers
    assert {ids(a)[:2] for a in first} == {("N1-NYCMAD-1001-FLEX", "N2-MADLIS-1004-BASIC")}
    assert [ids(a)[2] for a in first] == [
        "C1-LISNYC-1008-BASIC", "C2-LISNYC-1008-BASIC", "C1-LISNYC-1008-FLEX", "C2-LISNYC-1008-FLEX",
        "N1-LISNYC-1008-BASIC", "N2-LISNYC-1008-BASIC", "N1-LISNYC-1008-FLEX", "N2-LISNYC-1008-FLEX",
    ]  # fmt: skip
    assert {a.rationale for a in first} == {planner_graph.BUILT_FROM_NAMED_AND_CHEAPEST}
    assert plan.alternatives[8].basis == "cheapest"  # then every other ticket, by price


async def test_codes_never_listed_are_passed_over_before_the_first_ten_are_taken(model, airline, hotels):
    never_listed = [f"T{n}" for n in range(100, 110)]
    model.pick = lambda codes: never_listed + [codes[40], codes[7], codes[63]]

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert [a.rationale for a in plan.alternatives[:3]] == ["T41 suits them", "T08 suits them", "T64 suits them"]  # fmt: skip

    never_listed = [f"S{n}" for n in range(100, 110)]
    model.pick = lambda codes: never_listed + [codes[5], codes[2], codes[7]]

    plan = await planned(graph(model, airline, hotels), request(stay(), item=2), "[1,2]")

    assert [a.rationale for a in plan.alternatives[:3]] == ["S06 suits them", "S03 suits them", "S08 suits them"]  # fmt: skip


async def test_an_offer_code_never_listed_is_passed_over(model, airline, hotels):
    model.pick = lambda codes: ["T99", "J1-01", "t03", "", codes[4]]

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert len(plan.alternatives) == 64
    assert [a.rationale for a in plan.alternatives if a.rationale.endswith("suits them")] == ["T05 suits them"]  # fmt: skip
    assert plan.alternatives[0].rationale == "T05 suits them"

    model.pick = lambda codes: ["J9-01", "J1-99", "T01", "J1", codes[1]]
    plan = await planned(graph(model, airline, hotels), request(THREE_JOURNEYS, event_id="req-2"), "[1,3]")  # fmt: skip

    assert len(plan.alternatives) == 64


async def test_a_journey_departs_after_the_one_before_it_lands(model, airline, hotels):
    same_day = flights(journey("NYC", "BOS", "2026-10-01"), journey("BOS", "LIS", "2026-10-01"))

    plan = await planned(graph(model, airline, hotels), request(same_day))

    for alternative in plan.alternatives:
        first, second = alternative.offered.flights
        assert second.segments[0].departs > first.segments[-1].arrives


async def test_best_value_is_the_cheapest_ticket_of_nonstop_journeys_and_fastest_the_least_time(
    model, airline, hotels
):
    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    by_basis = {a.basis: a for a in plan.alternatives if a.basis != "other"}
    assert ids(by_basis["best value"]) == ("N1-NYCLIS-1001-BASIC", "N1-LISNYC-1004-BASIC")
    assert ids(by_basis["fastest"])[0].startswith("N")  # seven hours, against eleven with a stop
    assert ids(by_basis["cheapest"]) == ("C1-NYCLIS-1001-BASIC", "C1-LISNYC-1004-BASIC")


# Across a window


async def test_a_window_is_searched_on_every_day_and_lists_the_cheapest_ticket_of_each_other_date_combination(
    model, airline, hotels
):
    window = flights(journey("NYC", "LIS", "2026-10-01", 1, 1), journey("LIS", "NYC", "2026-10-04", 0, 1))
    airline.savings = {date(2026, 9, 30): 200}

    plan = await planned(graph(model, airline, hotels), request(window))

    searched = {(origin, day) for origin, _, day, _ in airline.searches}
    assert searched == {("NYC", date(2026, 9, 30)), ("NYC", date(2026, 10, 1)), ("NYC", date(2026, 10, 2)), ("LIS", date(2026, 10, 4)), ("LIS", date(2026, 10, 5))}  # fmt: skip
    assert model.variables("order")["count"] == 64  # shown the dates asked for only
    asked = (date(2026, 10, 1), date(2026, 10, 4))
    on_asked = [a for a in plan.alternatives if departures(a) == asked]
    others = [a for a in plan.alternatives if departures(a) != asked]
    assert len(on_asked) + len(others) == len(plan.alternatives) == 64  # the cap
    assert {"cheapest", "fastest", "best value"} <= {a.basis for a in on_asked}
    assert plan.alternatives.index(on_asked[-1]) < plan.alternatives.index(others[0]) if others else True


async def test_a_window_lists_one_ticket_per_other_date_combination_cheapest_first(model, airline, hotels):
    airline.offers_per_journey = {("NYC", "LIS"): 2, ("LIS", "NYC"): 2}  # 4 tickets a combination
    window = flights(journey("NYC", "LIS", "2026-10-01", 1, 1), journey("LIS", "NYC", "2026-10-04", 0, 1))
    airline.savings = {date(2026, 9, 30): 200, date(2026, 10, 5): 50}

    plan = await planned(graph(model, airline, hotels), request(window))

    asked = (date(2026, 10, 1), date(2026, 10, 4))
    on_asked = [a for a in plan.alternatives if departures(a) == asked]
    others = [a for a in plan.alternatives if departures(a) != asked]
    assert len(on_asked) == 4  # every ticket on the dates asked for
    assert len(others) == 5  # one per other combination of 3 days out and 2 days back
    assert len({departures(a) for a in others}) == 5
    assert totals(others) == sorted(totals(others))
    assert departures(others[0]) == (date(2026, 9, 30), date(2026, 10, 5))  # the cheapest days
    assert plan.alternatives[:4] == on_asked


async def test_a_window_of_four_days_is_a_plan_with_no_alternative_and_no_search(model, airline, hotels):
    # A window of at most three days is the Trip's check; the Planner guards its own search too.
    window = flights(journey("NYC", "LIS", "2026-10-05", 4, 0))

    plan = await planned(graph(model, airline, hotels), request(window))

    assert plan.alternatives == []
    assert "does not search a window of more than 3 days" in plan.unavailable_reason
    assert airline.searches == []

    eight_days_to_begin = stay(earliest_check_in="2026-09-27", latest_check_in="2026-10-04")
    plan = await planned(graph(model, airline, hotels), request(eight_days_to_begin, item=2), "[1,2]")

    assert plan.alternatives == []
    assert "does not search a window of more than 3 days" in plan.unavailable_reason
    assert hotels.asked == []


async def test_a_window_of_three_days_either_way_is_searched(model, airline, hotels):
    window = flights(journey("NYC", "LIS", "2026-10-05", 3, 3))

    plan = await planned(graph(model, airline, hotels), request(window))

    assert {day for *_, day, _ in airline.searches} == {date(2026, 10, 2) + timedelta(days=n) for n in range(7)}  # fmt: skip
    assert plan.alternatives and plan.unavailable_reason is None

    # A party joining two nights later, with a window of two days: five days to begin.
    later = stay(check_out="2026-10-08", earliest_check_in="2026-10-01", latest_check_in="2026-10-05")
    plan = await planned(graph(model, airline, hotels), request(later, item=2), "[1,2]")

    assert {q.check_in for q in hotels.asked} == {date(2026, 10, 1) + timedelta(days=n) for n in range(5)}  # fmt: skip
    assert plan.alternatives and plan.unavailable_reason is None


async def test_a_window_of_a_huge_number_of_days_raises_nothing(model, airline, hotels):
    window = flights(journey("NYC", "LIS", "2026-10-05", 10**9, 10**9))

    plan = await planned(graph(model, airline, hotels), request(window))

    assert plan.alternatives == [] and plan.unavailable_reason
    assert airline.searches == []

    from_the_first_day = stay(earliest_check_in="0001-01-01", latest_check_out="9999-12-31")
    plan = await planned(graph(model, airline, hotels), request(from_the_first_day, item=2), "[1,2]")

    assert plan.alternatives == [] and plan.unavailable_reason
    assert hotels.asked == []


# Stays


async def test_a_stay_on_its_dates_is_ordered_like_a_ticket_and_best_value_has_four_stars(
    model, airline, hotels
):
    model.pick = lambda codes: [codes[5]]

    plan = await planned(graph(model, airline, hotels), request(stay(), item=2), "[1,2]")

    assert len(plan.alternatives) == 8  # four hotels, two rates each: all put forward
    assert plan.alternatives[0].rationale == "S06 suits them"
    by_basis = {a.basis: a.offered for a in plan.alternatives if a.basis != "other"}
    assert by_basis["cheapest"].hotel == "Pensão Central"
    assert by_basis["best value"].hotel == "Palácio Verde"  # the cheapest of four stars or more
    assert "fastest" not in by_basis  # a stay has none
    first = plan.alternatives[0].offered
    assert (first.rooms, first.check_in, first.check_out) == (1, date(2026, 10, 1), date(2026, 10, 4))


async def test_a_stay_across_its_range_of_days_is_ordered_by_distance_from_the_dates_then_price(
    model, airline, hotels
):
    ranged = stay(earliest_check_in="2026-09-30", latest_check_in="2026-10-02", latest_check_out="2026-10-05")
    hotels.full = {("Palácio Verde", date(2026, 10, 1))}  # full on the dates asked for alone

    plan = await planned(graph(model, airline, hotels), request(ranged, item=2), "[1,2]")

    pairs = {(q.check_in, q.check_out) for q in hotels.asked}
    assert len(pairs) == 6  # three days to begin, two to end, all at least one night
    assert model.variables("order")["count"] == 6  # shown the dates asked for only
    asked = [a for a in plan.alternatives if (a.offered.check_in, a.offered.check_out) == (date(2026, 10, 1), date(2026, 10, 4))]  # fmt: skip
    assert plan.alternatives[: len(asked)] == asked
    others = plan.alternatives[len(asked):]

    def distance(a) -> int:
        return abs((a.offered.check_in - date(2026, 10, 1)).days) + abs((a.offered.check_out - date(2026, 10, 4)).days)  # fmt: skip

    assert [(distance(a), a.total.amount) for a in others] == sorted((distance(a), a.total.amount) for a in others)  # fmt: skip
    assert any(a.offered.hotel == "Palácio Verde" for a in others)  # still priced on other days
    assert len(plan.alternatives) <= CAP


async def test_a_stay_ending_on_or_before_its_first_day_is_a_plan_with_no_alternative_and_its_reason(
    model, airline, hotels
):
    # Dates in order are the Trip's check: the Planner answers the request as sent, and never fails.
    for n, (check_in, check_out) in enumerate([("2026-10-04", "2026-10-01"), ("2026-10-04", "2026-10-04")]):  # fmt: skip
        wanted = stay(check_in=check_in, check_out=check_out)

        plan = await planned(graph(model, airline, hotels), request(wanted, item=2, event_id=f"req-{n}"), "[1,2]")  # fmt: skip

        assert plan.alternatives == []
        assert "no night" in plan.unavailable_reason
    assert hotels.asked == []  # no question with no night is sent to the hotels


async def test_a_stay_whose_ranges_miss_its_days_is_planned_on_its_days(model, airline, hotels):
    # A range holding the day asked for is the Trip's check: the Planner plans the stay as sent.
    odd = stay(earliest_check_in="2026-10-02", latest_check_out="2026-10-03")

    plan = await planned(graph(model, airline, hotels), request(odd, item=2), "[1,2]")
    assert len(plan.alternatives) == 8
    assert {(q.check_in, q.check_out) for q in hotels.asked} == {(date(2026, 10, 1), date(2026, 10, 4))}

    hotels.nothing = True
    plan = await planned(graph(model, airline, hotels), request(odd, item=2, event_id="req-2"), "[1,2]")
    assert plan.alternatives == [] and "LIS" in plan.unavailable_reason


async def test_rooms_refused_as_too_few_are_searched_one_more_at_a_time_and_said_in_the_note(
    model, airline, hotels
):
    hotels.fewest_rooms = 2

    plan = await planned(graph(model, airline, hotels), request(stay(rooms=1), item=2), "[1,2]")

    assert [q.rooms for q in hotels.asked] == [1, 2]
    assert {a.offered.rooms for a in plan.alternatives} == {2}  # one number of rooms in a plan
    assert "2 rooms" in plan.note


async def test_never_more_rooms_than_adults(model, airline, hotels):
    hotels.fewest_rooms = 3  # two adults: two rooms at most

    plan = await planned(graph(model, airline, hotels), request(stay(rooms=1), item=2), "[1,2]")

    assert [q.rooms for q in hotels.asked] == [1, 2]
    assert plan.alternatives == []
    assert "do not fit" in plan.unavailable_reason


# The brief: a limit for a must, none for a liking


async def test_a_must_sets_the_searchs_limit(model, airline, hotels):
    model.flights_brief = FlightsBrief(max_stops=0, max_price=None, departure_dates=[])

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert {stops for *_, stops in airline.searches} == {0}  # asked of the airline as nonstop
    assert all(f.segments[0].number.startswith("N") for a in plan.alternatives for f in a.offered.flights)  # fmt: skip
    assert plan.note is None


async def test_a_liking_sets_no_limit(model, airline, hotels):
    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))  # the brief: no limit

    assert {stops for *_, stops in airline.searches} == {1}
    assert any(f.segments[0].number.startswith("C") for a in plan.alternatives for f in a.offered.flights)  # fmt: skip


async def test_the_brief_is_told_to_write_a_limit_for_a_must_alone(model, airline, hotels):
    await planned(graph(model, airline, hotels), request(ROUND_TRIP))
    await planned(graph(model, airline, hotels), request(stay(), item=2), "[1,2]")

    for prompt in ("brief_flights", "brief_stay"):
        text = render(prompt, **model.variables(prompt))
        assert "only for a wish stated as a must" in text
        assert "nonstop if we can" in text  # the preferences text, as composed by booking


async def test_a_must_that_finds_nothing_is_searched_again_without_it(model, airline, hotels):
    airline.flies_nonstop = False
    model.flights_brief = FlightsBrief(max_stops=0, max_price=None, departure_dates=[])

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert [stops for *_, stops in airline.searches] == [0, 1, 0, 1]  # each journey, asked twice
    assert plan.alternatives
    assert "nonstop" in plan.note


async def test_a_price_must_and_a_day_must_are_applied_by_code(model, airline, hotels):
    window = flights(journey("NYC", "LIS", "2026-10-01", 2, 2), journey("LIS", "NYC", "2026-10-04"))
    model.flights_brief = FlightsBrief(max_stops=None, max_price=1000, departure_dates=["2026-10-02", None])  # fmt: skip

    plan = await planned(graph(model, airline, hotels), request(window))

    assert {day for origin, _, day, _ in airline.searches if origin == "NYC"} == {date(2026, 10, 2)}
    assert all(a.total.amount <= 1000 for a in plan.alternatives)
    assert plan.note is None


async def test_a_price_must_no_ticket_meets_is_dropped_and_said_in_the_note(model, airline, hotels):
    model.flights_brief = FlightsBrief(max_stops=None, max_price=500, departure_dates=[])

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert len(plan.alternatives) == 64  # every ticket, as with no limit
    assert min(totals(plan.alternatives)) == Decimal("800.00")
    assert "No ticket was found for 500.00 or less" in plan.note


async def test_a_day_must_no_flight_meets_is_searched_again_on_every_day_of_the_window(
    model, airline, hotels
):
    window = flights(journey("NYC", "LIS", "2026-10-01", 1, 1), journey("LIS", "NYC", "2026-10-04"))
    model.flights_brief = FlightsBrief(max_stops=None, max_price=None, departure_dates=["2026-10-02", None])  # fmt: skip
    airline.flies_on = {date(2026, 9, 30), date(2026, 10, 1), date(2026, 10, 4)}

    plan = await planned(graph(model, airline, hotels), request(window))

    out = [day for origin, _, day, _ in airline.searches if origin == "NYC"]
    assert out == [date(2026, 10, 2), date(2026, 9, 30), date(2026, 10, 1), date(2026, 10, 2)]
    assert plan.alternatives
    assert "No flight from NYC to LIS was found on 2026-10-02" in plan.note


async def test_a_stay_day_must_no_hotel_meets_is_searched_again_on_every_day_of_the_range(
    model, airline, hotels
):
    ranged = stay(earliest_check_in="2026-09-30", latest_check_in="2026-10-02")
    model.stay_brief = StayBrief(max_price=None, area=None, check_in="2026-10-02", check_out=None)
    hotels.full = {(hotel, date(2026, 10, 2)) for hotel, *_ in HOTELS}

    plan = await planned(graph(model, airline, hotels), request(ranged, item=2), "[1,2]")

    assert hotels.asked[0].check_in == date(2026, 10, 2)  # the must, asked first
    assert {q.check_in for q in hotels.asked[1:]} == {date(2026, 9, 30), date(2026, 10, 1), date(2026, 10, 2)}  # fmt: skip
    assert plan.alternatives
    assert "on the days asked for in the wishes" in plan.note


async def test_a_stay_price_must_is_applied_by_code_and_dropped_when_nothing_meets_it(
    model, airline, hotels
):
    model.stay_brief = StayBrief(max_price=500, area=None, check_in=None, check_out=None)
    plan = await planned(graph(model, airline, hotels), request(stay(), item=2), "[1,2]")
    assert len(plan.alternatives) == 5 and max(totals(plan.alternatives)) <= 500
    assert plan.note is None

    model.stay_brief = StayBrief(max_price=100, area=None, check_in=None, check_out=None)
    plan = await planned(graph(model, airline, hotels), request(stay(), item=2, event_id="req-2"), "[1,2]")
    assert len(plan.alternatives) == 8
    assert "No stay was found for 100.00 or less" in plan.note


@pytest.mark.parametrize("too_large", [1e30, float("inf")])
async def test_a_price_limit_too_large_for_money_is_no_limit_and_said_in_the_note(
    model, airline, hotels, too_large
):
    model.flights_brief = FlightsBrief(max_stops=None, max_price=too_large, departure_dates=[])
    model.stay_brief = StayBrief(max_price=too_large, area=None, check_in=None, check_out=None)

    flights_plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))
    stay_plan = await planned(graph(model, airline, hotels), request(stay(), item=2), "[1,2]")

    assert len(flights_plan.alternatives) == 64 and len(stay_plan.alternatives) == 8
    assert "no price limit" in flights_plan.note and "no price limit" in stay_plan.note


async def test_a_stay_must_on_the_area_is_applied_by_code_and_dropped_when_nothing_has_it(
    model, airline, hotels
):
    model.stay_brief = StayBrief(max_price=None, area="Alfama", check_in=None, check_out=None)
    plan = await planned(graph(model, airline, hotels), request(stay(), item=2), "[1,2]")
    assert {a.offered.hotel for a in plan.alternatives} == {"Casa do Bairro"}

    model.stay_brief = StayBrief(max_price=None, area="Belém", check_in=None, check_out=None)
    plan = await planned(graph(model, airline, hotels), request(stay(), item=2, event_id="req-2"), "[1,2]")
    assert len(plan.alternatives) == 8
    assert "Belém" in plan.note


# The validator


async def test_a_budget_below_every_offer_neither_drops_nor_reorders_an_alternative(model, airline, hotels):
    # Whether an alternative is over the item's budget is the Booking agent's judgement.
    model.pick = lambda codes: [codes[-1], codes[1]]

    without = await planned(graph(model, airline, hotels), request(ROUND_TRIP))
    below = await planned(graph(model, airline, hotels), request(ROUND_TRIP, budget=500))

    assert min(totals(without.alternatives)) == Decimal("800.00")
    assert len(below.alternatives) == 64 and below.unavailable_reason is None
    assert below.alternatives == without.alternatives  # every one, in the same order
    assert below.note == without.note

    without = await planned(graph(model, airline, hotels), request(stay(), item=2), "[1,2]")
    below = await planned(graph(model, airline, hotels), request(stay(), item=2, budget=100), "[1,2]")

    assert min(totals(without.alternatives)) == Decimal("210.00")
    assert len(below.alternatives) == 8 and below.unavailable_reason is None
    assert below.alternatives == without.alternatives
    assert below.note == without.note


async def test_an_expired_offer_is_never_put_forward(model, airline, hotels):
    airline.valid_until = SOON - timedelta(hours=3)

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert plan.alternatives == []
    assert "expired" in plan.unavailable_reason


async def test_an_expired_flight_is_dropped_and_the_others_are_put_forward(model, airline, hotels):
    airline.expired = {"C1"}  # the cheapest flight of each journey, on both fares

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert len(plan.alternatives) == 36  # six offers each way
    assert not any("C1" in flight_numbers(a) for a in plan.alternatives)
    cheapest = next(a for a in plan.alternatives if a.basis == "cheapest")
    assert flight_numbers(cheapest) == ["C2", "C2"] and cheapest.total.amount == Decimal("880.00")


async def test_every_stay_expired_ends_in_a_plan_with_no_alternative_and_its_reason(model, airline, hotels):  # fmt: skip
    hotels.valid_until = GONE

    plan = await planned(graph(model, airline, hotels), request(stay(), item=2), "[1,2]")

    assert plan.alternatives == []
    assert "expired" in plan.unavailable_reason


async def test_an_expired_stay_is_dropped_and_the_others_are_put_forward(model, airline, hotels):
    hotels.expired = {"Pensão Central"}  # the cheapest hotel, on both rates

    plan = await planned(graph(model, airline, hotels), request(stay(), item=2), "[1,2]")

    assert len(plan.alternatives) == 6
    assert "Pensão Central" not in {a.offered.hotel for a in plan.alternatives}
    assert next(a for a in plan.alternatives if a.basis == "cheapest").offered.hotel == "Casa do Bairro"


# Nothing found


async def test_an_airline_offering_nothing_ends_in_a_plan_with_no_alternative_and_its_reason(
    model, airline, hotels
):
    airline.flies_on = set()

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert plan.alternatives == []
    assert "NYC to LIS" in plan.unavailable_reason
    assert "order" not in model.prompts()


async def test_hotels_offering_nothing_end_in_a_plan_with_no_alternative(model, airline, hotels):
    hotels.nothing = True

    plan = await planned(graph(model, airline, hotels), request(stay(), item=2), "[1,2]")

    assert plan.alternatives == [] and "LIS" in plan.unavailable_reason


# A model that cannot be reached


async def test_when_the_model_cannot_be_reached_the_plan_is_ordered_by_price_and_says_so(
    model, airline, hotels
):
    model.failing = {"brief_flights", "order"}

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert len(plan.alternatives) == 64
    assert {stops for *_, stops in airline.searches} == {1}  # no limit written
    others = [a for a in plan.alternatives]
    assert totals(others) == sorted(totals(others))
    assert "not weighed" in plan.note


async def test_when_the_brief_alone_fails_the_note_says_no_limit_was_written_and_the_order_is_the_models(
    model, airline, hotels
):
    model.failing = {"brief_flights"}
    model.pick = lambda codes: [codes[-1]]  # the dearest ticket, put first by the model

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert {stops for *_, stops in airline.searches} == {1}  # no limit written
    assert plan.alternatives[0].rationale == "T64 suits them"  # the model's order
    assert "no limit was written" in plan.note
    assert "ordered by price" not in plan.note
    assert "named by the model" in plan.note


async def test_when_the_order_alone_fails_the_note_says_the_limits_were_applied_and_the_order_is_by_price(
    model, airline, hotels
):
    model.flights_brief = FlightsBrief(max_stops=0, max_price=None, departure_dates=[])
    model.failing = {"order"}

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert {stops for *_, stops in airline.searches} == {0}  # the brief's limit, applied
    assert totals(plan.alternatives) == sorted(totals(plan.alternatives))
    assert "no limit was written" not in plan.note
    assert "limits were written from the wishes and applied" in plan.note
    assert "ordered by price" in plan.note


async def test_when_a_stays_order_alone_fails_the_note_says_the_brief_set_no_limit(
    model, airline, hotels
):
    model.failing = {"order"}  # the brief answers, with no limit

    plan = await planned(graph(model, airline, hotels), request(stay(), item=2), "[1,2]")

    assert totals(plan.alternatives) == sorted(totals(plan.alternatives))
    assert "set no limit" in plan.note and "ordered by price" in plan.note
    assert "no limit was written" not in plan.note


# The ticket search


async def test_the_ticket_search_runs_off_the_event_loop(model, airline, hotels, monkeypatch):
    threads = []
    search = tickets.cheapest_first

    def recorded(*args, **kwargs):
        threads.append(threading.current_thread())
        yield from search(*args, **kwargs)

    monkeypatch.setattr(tickets, "cheapest_first", recorded)

    await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert threads and threading.main_thread() not in threads


async def test_a_ticket_search_past_its_steps_is_cut_and_the_plan_says_so(
    model, airline, hotels, monkeypatch, caplog
):
    monkeypatch.setattr(tickets, "MOST_STEPS", 20)

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert 0 < len(plan.alternatives) < 64  # the tickets found before the cut
    assert "search for tickets was cut after 20 steps" in plan.note
    assert "stopped after 20 steps" in caplog.text


# The size of a plan


async def test_a_ticket_of_forty_journeys_stays_under_the_size_of_an_event(model, airline, hotels):
    start = date(2026, 10, 1)
    loop = [("NYC", "MAD"), ("MAD", "LIS"), ("LIS", "LON"), ("LON", "NYC")]
    long_ticket = flights(*[journey(*loop[n % 4], str(start + timedelta(days=n))) for n in range(40)])

    plan = await planned(graph(model, airline, hotels), request(long_ticket))

    size = len(json.dumps(data_of(plan)).encode())
    assert 0 < len(plan.alternatives) <= CAP and size <= planner_graph.EVENT_BYTES
    assert {"cheapest", "fastest", "best value"} <= {a.basis for a in plan.alternatives}


async def test_alternatives_are_dropped_from_the_end_until_the_plan_fits_keeping_the_three(
    model, airline, hotels, monkeypatch
):
    monkeypatch.setattr(planner_graph, "EVENT_BYTES", 12_000)
    model.pick = lambda codes: codes[-10:]

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert 3 <= len(plan.alternatives) < 64
    assert len(json.dumps(data_of(plan)).encode()) <= 12_000
    assert {"cheapest", "fastest", "best value"} <= {a.basis for a in plan.alternatives}


async def test_an_alternative_too_large_for_an_event_alone_is_no_alternative_with_that_reason(
    model, airline, hotels, monkeypatch
):
    monkeypatch.setattr(planner_graph, "EVENT_BYTES", 400)

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert plan.alternatives == [] and "size" in plan.unavailable_reason


# The prompts and the request


async def test_the_brief_is_told_the_meaning_of_the_requests_fields(model, airline, hotels):
    await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    prompt = render("brief_flights", **model.variables("brief_flights"))
    assert "  budget (Money or null): A limit placed on this item alone" in prompt
    assert "  wanted (FlightsWanted or StayWanted): The flights or the stay wanted" in prompt
    assert "  own_seat: False only for an infant under 2 held by an adult." in prompt


async def test_every_prompt_renders_from_the_installed_package(model, airline, hotels):
    airline.offers_per_journey = {("NYC", "LIS"): 10, ("LIS", "NYC"): 10}
    await planned(graph(model, airline, hotels), request(ROUND_TRIP))
    await planned(graph(model, airline, hotels), request(THREE_JOURNEYS, event_id="req-3"), "[1,3]")
    await planned(graph(model, airline, hotels), request(stay(), item=2), "[1,2]")

    # A file left out of the package and a variable missing from a file both fail here.
    rendered = {name: render(name, **variables) for name, variables in model.asked}
    assert set(rendered) == {"brief_flights", "brief_stay", "order", "order_cut", "order_journeys"}


async def test_both_suppliers_are_asked_for_the_whole_party(model, airline, hotels):
    family = {"children": [{"age": 1, "own_seat": False}, {"age": 7, "own_seat": True}]}

    await planned(graph(model, airline, hotels), request(ROUND_TRIP, **family))
    await planned(graph(model, airline, hotels), request(stay(), item=2, **family), "[1,2]")

    for adults, children in (airline.parties[0], hotels.parties[0]):
        assert adults == 2
        assert [(child.age, child.own_seat) for child in children] == [(1, False), (7, True)]


async def test_a_new_request_for_the_same_item_starts_from_a_clean_state(model, airline, hotels):
    compiled = graph(model, airline, hotels)

    airline.flies_on = set()
    first = await planned(compiled, request(ROUND_TRIP))
    airline.flies_on = None
    from_toronto = flights(journey("YTO", "LIS", "2026-10-01"), journey("LIS", "YTO", "2026-10-04"))
    second = await planned(compiled, request(from_toronto, event_id="req-2"))

    assert first.alternatives == []
    assert second.unavailable_reason is None
    assert second.alternatives[0].offered.flights[0].segments[0].origin == "YTO"  # on the same thread


def test_the_agent_module_knows_nothing_of_events():
    from planner import agent

    assert hasattr(agent.agent, "ainvoke")  # a compiled graph, as its developer built it
    assert not hasattr(agent, "eda")  # its events consumed and produced are declared in app.py


async def test_hosted_by_the_activator_it_answers_an_item_under_the_items_key(
    model, airline, hotels, monkeypatch
):
    published: list[WireEvent] = []
    handlers = {}

    class StubBroker:
        async def publish(self, event_type, source, data, id=None, attributes=None) -> WireEvent:
            event = WireEvent(id=id or "p-1", type=event_type, source=source, data=data, **attributes)
            published.append(event)
            return event

        async def subscribe(self, event_type, handler) -> None:
            handlers[event_type] = handler

        async def run(self) -> None:
            await asyncio.Event().wait()

    @asynccontextmanager
    async def fake_event_broker(client_name, start="now"):
        yield StubBroker()

    monkeypatch.setattr(connect, "event_broker", fake_event_broker)
    activator = Activator(
        graph(model, airline, hotels),
        consumes=eda.consumes(PlanRequested),
        produces=eda.produces(PlanProposed),
        source="PlannerAgent",
    )
    asked = WireEvent(
        id="req-1",
        type=PLAN_REQUESTED,
        source="RequestTripScript",
        data=data_of(request(stay(), item=2)),
        correlationid="req-1",
        partitionkey="[1,2]",
    )

    async with activator.running():
        await handlers[PLAN_REQUESTED](asked)

    (plan,) = published
    assert plan.type == PLAN_PROPOSED
    assert (plan.causationid, plan.correlationid) == ("req-1", "req-1")
    assert plan.partitionkey == "[1,2]"  # the trip and the item, read from the plan itself
    assert PlanProposed.model_validate(plan.data).alternatives  # a valid contract, on the wire
    assert isinstance(plan.data["alternatives"][0]["total"]["amount"], str)  # money as text


async def test_a_plan_request_with_an_amount_too_large_for_money_is_parked_as_never_valid(
    model, airline, hotels, monkeypatch
):
    handlers = {}

    class StubBroker:
        async def publish(self, *args, **kwargs):
            raise AssertionError("nothing is published")

        async def subscribe(self, event_type, handler) -> None:
            handlers[event_type] = handler

        async def run(self) -> None:
            await asyncio.Event().wait()

    @asynccontextmanager
    async def fake_event_broker(client_name, start="now"):
        yield StubBroker()

    monkeypatch.setattr(connect, "event_broker", fake_event_broker)
    activator = Activator(
        graph(model, airline, hotels),
        consumes=eda.consumes(PlanRequested),
        produces=eda.produces(PlanProposed),
        source="PlannerAgent",
    )
    data = {**data_of(request(ROUND_TRIP)), "budget": {"amount": "1e30", "currency": "USD"}}
    asked = WireEvent(id="req-1", type=PLAN_REQUESTED, source="RequestTripScript", data=data, partitionkey="[1,1]")  # fmt: skip

    async with activator.running():
        with pytest.raises(PoisonPill):  # parked or acknowledged, never delivered again
            await handlers[PLAN_REQUESTED](asked)
    assert airline.searches == []


@pytest.mark.parametrize("brief", [FlightsBrief, StayBrief])
def test_each_specialist_has_a_brief_of_its_own_and_no_model_fills_a_union(brief):
    schema = json.dumps(brief.model_json_schema())
    assert "discriminator" not in schema and "oneOf" not in schema and "$ref" not in schema
