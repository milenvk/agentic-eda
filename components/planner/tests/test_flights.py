"""Unit tests for the flights specialist's pipeline, on a fake airline and a scripted model.

Each day of the fake airline, on every route: WW flies N1 (06:00, 7h, 600), N2 (14:00, 6h,
640) and C1 (08:00, one stop, 11h, 400), LC flies L1 (20:00, 7h, 450); each in BASIC and in
FLEX (150 more). WW sells a return at 90 percent of its one-way prices, LC at their sum. A
round trip on its dates is therefore 16 rows (4 flights out by 4 back), each with 4 fares.
"""

import math
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from conftest import (
    ROUND_TRIP,
    FakeAirline,
    variants_on,
    flight_offer,
    flights,
    itinerary,
    journey,
    liking,
    line_of,
    ordering,
    predicate,
    ranked,
    request,
    rows_in,
    translated,
)

from agentic_eda.hydration import NoHydration
from planner import candidates
from planner import fields as fields_module
from planner import flights as flights_module
from planner import plan as planner_plan
from planner.graph import IN_CODES_ORDER, NOT_RANKED, NOT_TRANSLATED, RATIONALE, build_graph
from planner.prompts import render
from planner.ranking import GIVES_UP_AT_MOST, Ranked
from planner.suppliers import Itinerary
from planner.wishes import read
from travel_agency.events.planning import FlightSegment

ASKED = (date(2026, 10, 1), date(2026, 10, 4))
EVERYTHING = ["day", "nights", "hour", "stops", "travel_time"]  # the general value is the price


def graph(model, airline, hotels, rank_rows=60):
    return build_graph(ask=model, airline=airline, hotels=hotels, hydration=NoHydration(), rank_rows=rank_rows)  # fmt: skip


async def planned(compiled, asked, thread="[1,1]"):
    state = await compiled.ainvoke({"request": asked}, config={"configurable": {"thread_id": thread}})
    return state["plan"]


def journeys_of(alternative) -> list:
    """Each journey's flights, in travel order, whichever ticket covers it."""
    covered = [(j.journey, j) for ticket in alternative.offered.tickets for j in ticket.journeys]
    return [j for _, j in sorted(covered, key=lambda pair: pair[0])]


def numbers(alternative) -> tuple[str, ...]:
    return tuple(j.segments[0].number for j in journeys_of(alternative))


def cents_on(line: str) -> list[int]:
    """The totals of a ranking request's line, in cents."""
    return [int(amount.replace(",", "").replace(".", "")) for amount in re.findall(r" ([\d,]+\.\d\d)", line.split(" | ")[-2])]  # fmt: skip


def days(alternative) -> tuple[date, ...]:
    return tuple(j.segments[0].departs.date() for j in journeys_of(alternative))


def totals(alternatives) -> list[Decimal]:
    return [a.total.amount for a in alternatives]


def shape(alternative) -> list[list[int]]:
    """The journeys of each ticket, such as [[1, 3], [2]]."""
    return [[j.journey for j in ticket.journeys] for ticket in alternative.offered.tickets]


def tickets_of(alternative) -> int:
    return len(alternative.offered.tickets)


D1, D2, D3, D4 = date(2026, 10, 1), date(2026, 10, 4), date(2026, 10, 8), date(2026, 10, 12)
THREE = flights(journey("NYC", "MAD", "2026-10-01"), journey("MAD", "LIS", "2026-10-04"), journey("LIS", "NYC", "2026-10-08"))  # fmt: skip


# The search


async def test_every_day_of_the_window_is_searched_one_way_and_as_returns_in_travel_order(model, airline, hotels):  # fmt: skip
    window = flights(journey("NYC", "LIS", "2026-10-01", 1, 1), journey("LIS", "NYC", "2026-10-02", 1, 0))

    await planned(graph(model, airline, hotels), request(window))

    assert sorted((origin, day) for origin, _, day in airline.searches) == [
        ("LIS", date(2026, 10, 1)), ("LIS", date(2026, 10, 2)),
        ("NYC", date(2026, 9, 30)), ("NYC", date(2026, 10, 1)), ("NYC", date(2026, 10, 2)),
    ]  # fmt: skip
    # Every combination of days with the way back on or after the way out.
    assert sorted(airline.return_searches) == [
        (date(2026, 9, 30), date(2026, 10, 1)), (date(2026, 9, 30), date(2026, 10, 2)),
        (date(2026, 10, 1), date(2026, 10, 1)), (date(2026, 10, 1), date(2026, 10, 2)),
        (date(2026, 10, 2), date(2026, 10, 2)),
    ]  # fmt: skip


async def test_a_journey_alone_is_searched_for_one_way_offers_only(model, airline, hotels):
    one_way = flights(journey("NYC", "LIS", "2026-10-01"))

    plan = await planned(graph(model, airline, hotels), request(one_way))

    assert airline.return_searches == []
    assert len(plan.alternatives) == 4  # four flights, a row each, each in its best fare
    assert {tickets_of(a) for a in plan.alternatives} == {1}


async def test_every_group_of_journeys_is_searched_as_one_ticket_neighbours_or_not(model, airline, hotels):  # fmt: skip
    await planned(graph(model, airline, hotels), request(THREE))

    assert sorted(airline.searches) == [("LIS", "NYC", D3), ("MAD", "LIS", D2), ("NYC", "MAD", D1)]
    nyc_mad, mad_lis, lis_nyc = ("NYC", "MAD"), ("MAD", "LIS"), ("LIS", "NYC")
    assert sorted(zip(airline.return_routes, airline.return_searches)) == sorted([
        ((nyc_mad, mad_lis), (D1, D2)),
        ((nyc_mad, lis_nyc), (D1, D3)),  # the first and the third journey: not neighbours
        ((mad_lis, lis_nyc), (D2, D3)),
        ((nyc_mad, mad_lis, lis_nyc), (D1, D2, D3)),
    ])  # fmt: skip


async def test_a_group_of_journeys_sold_by_no_airline_contributes_no_ticket(model, airline, hotels):
    airline.unsold = {(("NYC", "MAD"), ("LIS", "NYC")), (("NYC", "MAD"), ("MAD", "LIS"), ("LIS", "NYC"))}  # fmt: skip

    plan = await planned(graph(model, airline, hotels), request(THREE))

    assert plan.alternatives and plan.unavailable_reason is None
    assert not any([1, 3] in shape(a) or [1, 2, 3] in shape(a) for a in plan.alternatives)
    assert any([1, 2] in shape(a) or [2, 3] in shape(a) for a in plan.alternatives)


def test_the_searches_of_an_item_are_counted_before_any_is_made():
    """One a journey and day, and one a group of journeys and combination of their days in
    travel order; counted without listing them."""
    three = request(flights(journey("NYC", "MAD", "2026-10-01", 3, 3), journey("MAD", "LIS", "2026-10-05", 3, 3), journey("LIS", "NYC", "2026-10-09", 3, 3)))  # fmt: skip
    journeys = three.wanted.journeys
    listed = sum(
        len(flights_module.window(journeys[g[0]])) if len(g) == 1 else len(flights_module.in_travel_order([journeys[k] for k in g]))  # fmt: skip
        for g in candidates.groups(candidates.splits(3))
    )

    assert flights_module.searches(three) == listed == 463  # under MOST_SEARCHES: searched
    four = request(flights(*journeys, journey("NYC", "LON", "2026-10-13", 3, 3)))
    assert flights_module.searches(four) > flights_module.MOST_SEARCHES == 600
    forty = request(flights(*[journey("NYC", "LIS", str(D1 + timedelta(days=n))) for n in range(40)]))  # fmt: skip
    assert flights_module.searches(forty) == 41  # past five journeys, the two plain ways only
    forty_moving = request(flights(*[journey("NYC", "LIS", str(D1 + timedelta(days=n)), 1, 1) for n in range(40)]))  # fmt: skip
    assert flights_module.searches(forty_moving) > 600  # the days of one ticket of all forty, never listed


async def test_an_item_needing_more_searches_than_the_most_is_searched_on_no_day_and_says_why(model, airline, hotels):  # fmt: skip
    four = flights(*[journey(a, b, str(day), 3, 3) for (a, b), day in zip([("NYC", "MAD"), ("MAD", "LIS"), ("LIS", "LON"), ("LON", "NYC")], (D1, D2, D3, D4))])  # fmt: skip

    plan = await planned(graph(model, airline, hotels), request(four))

    assert plan.alternatives == []
    assert "does not search more than 600 times for one item" in plan.unavailable_reason
    assert "NYC to MAD, MAD to LIS, LIS to LON, and LON to NYC" in plan.unavailable_reason
    assert airline.searches == [] and airline.return_searches == [] and model.prompts() == []


async def test_the_requests_to_the_airline_are_bounded_by_one_constant(model, airline, hotels):
    airline.delay = 0.01
    window = flights(journey("NYC", "LIS", "2026-10-01", 3, 3), journey("LIS", "NYC", "2026-10-08", 3, 3))  # fmt: skip

    await planned(graph(model, airline, hotels), request(window))

    assert len(airline.searches) == 14 and len(airline.return_searches) == 49
    assert airline.most_in_flight == flights_module.AT_ONCE == 8


async def test_the_airlines_refusal_is_a_plan_with_no_alternative_and_its_reason(model, airline, hotels):  # fmt: skip
    airline.refused = "LIS"

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert plan.alternatives == [] and "LIS is no city code" in plan.unavailable_reason
    assert model.prompts() == []


async def test_an_airline_offering_nothing_ends_in_a_plan_with_no_alternative(model, airline, hotels):
    airline.flies_on = set()

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert plan.alternatives == [] and "NYC to LIS" in plan.unavailable_reason
    assert model.prompts() == []


async def test_an_expired_offer_is_never_put_forward(model, airline, hotels):
    airline.expired = {"C1"}

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert len(plan.alternatives) == 9  # 3 flights each way
    assert not any("C1" in numbers(a) for a in plan.alternatives)

    airline.expired = {"N1", "N2", "C1", "L1"}
    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP, event_id="req-2"), "[1,2]")
    assert plan.alternatives == [] and "expired" in plan.unavailable_reason


async def test_a_journey_departs_three_hours_or_more_after_the_one_before_it_lands(model, airline, hotels):  # fmt: skip
    """On one day: N1 lands at 13:00, and of the flights onward only L1, at 20:00, departs three
    hours or more later; N2 lands at 20:00 and C1 at 19:00, too late for any."""
    same_day = flights(journey("NYC", "BOS", "2026-10-01"), journey("BOS", "LIS", "2026-10-01"))

    plan = await planned(graph(model, airline, hotels), request(same_day))

    assert plan.alternatives
    assert {numbers(a) for a in plan.alternatives} == {("N1", "L1")}
    for alternative in plan.alternatives:
        first, second = journeys_of(alternative)
        assert second.segments[0].departs - first.segments[-1].arrives >= timedelta(hours=3)


async def test_journeys_lining_up_with_less_than_three_hours_between_them_make_no_plan_and_say_why(model, airline, hotels):  # fmt: skip
    airline.slots = [("N2", "WW", 0, 14, 6, 640), ("M1", "WW", 0, 22, 1, 300)]  # lands 20:00; departs 22:00
    same_day = flights(journey("NYC", "BOS", "2026-10-01"), journey("BOS", "LIS", "2026-10-01"))

    plan = await planned(graph(model, airline, hotels), request(same_day))

    assert plan.alternatives == []
    assert plan.unavailable_reason == "No choice of flights lines up: no flight found departs three hours or more after the one before it lands."  # fmt: skip


# The translation


async def test_the_translation_is_shown_the_item_its_fares_the_schema_and_the_wishes(model, airline, hotels):  # fmt: skip
    await planned(graph(model, airline, hotels), request(ROUND_TRIP, budget=900))

    asked = model.variables("translate_flights")
    assert "journey 1: NYC to LIS, asked for Thu 2026-10-01; it may depart that day only" in asked["item"]  # fmt: skip
    assert "budget on this item: 900.00 USD" in asked["item"]
    assert "- BASIC: exchange for 150, no refund" in asked["fares"]
    assert "- airline (level journey; a code; ops == != in not_in): the airline selling the journey's ticket. Values: LC, WW." in asked["schema"]  # fmt: skip
    assert "- tickets (level item; a whole number; ops == != < <= > >= in not_in): how many tickets buy the journeys together" in asked["schema"]  # fmt: skip
    assert "Values: 1, 2." in asked["schema"]
    text = render("translate_flights", **asked)
    assert "write no predicate and no order key from it" in text  # a budget is no filter
    assert "is LOW: code never removes a candidate for a low requirement" in text  # the known miss
    assert "A TICKET is" in text and "one ticket or several" in text
    assert "booking" not in text.lower() and "cheaper than" not in text and "costs less" not in text  # no way of buying said cheaper  # fmt: skip
    ranking = render("rank_flights", **model.variables("rank_flights"))
    assert "A ticket is" in ranking and "booking" not in ranking.lower() and "cheaper than" not in ranking
    assert "nonstop if we can" in text


# The hard filter


async def test_a_hard_predicate_on_a_journey_field_removes_every_candidate_breaking_it(model, airline, hotels):  # fmt: skip
    model.translation = translated(hard=[predicate("stops", "==", "0", reading="nonstop")])

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert len(plan.alternatives) == 9 and not any("C1" in numbers(a) for a in plan.alternatives)
    assert model.variables("rank_flights")["hard"] == "nonstop (every journey stops == 0)"
    assert "set aside" not in plan.note  # the must was met; the note says only that no row was ranked


async def test_a_hard_predicate_on_one_journey_tests_that_journey_alone(model, airline, hotels):
    model.translation = translated(hard=[predicate("airline", "==", "LC", journey=2)])

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert {numbers(a)[1] for a in plan.alternatives} == {"L1"}
    assert {numbers(a)[0] for a in plan.alternatives} == {"N1", "N2", "C1", "L1"}


async def test_a_hard_predicate_on_an_item_field_removes_every_candidate_breaking_it(model, airline, hotels):  # fmt: skip
    model.translation = translated(hard=[predicate("tickets", "==", "1", level="item")])

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert {tickets_of(a) for a in plan.alternatives} == {1}
    assert {numbers(a) for a in plan.alternatives} == {(o, b) for o in ("N1", "N2", "C1") for b in ("N1", "N2", "C1")} | {("L1", "L1")}  # fmt: skip


async def test_a_hard_predicate_leaving_nothing_is_set_aside_and_said_in_the_note(model, airline, hotels):
    model.translation = translated(
        hard=[
            predicate("day", "==", "2026-09-01", journey=1, reading="out on the first of September"),
            predicate("total", "<", "1", level="item", reading="almost free"),
            predicate("stops", "==", "0", reading="nonstop"),
        ]
    )

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert len(plan.alternatives) == 9  # the nonstop must applied, the other two set aside
    assert "No choice of flights met this must of the wishes, so it was set aside: out on the first of September (journey 1 day == 2026-09-01)." in plan.note  # fmt: skip
    assert "almost free (total < 1.00)" in plan.note
    assert model.variables("rank_flights")["set_aside"].count("(") == 2


async def test_predicates_dropped_as_invalid_are_counted_in_the_note(model, airline, hotels):
    model.translation = translated(
        hard=[predicate("seats", "==", "2"), predicate("stops", "==", "none")],
        order=[ordering("airline")],
    )

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert len(plan.alternatives) == 16  # nothing filtered
    assert "3 of the filters, orderings, and terms said not to matter, as written from the wishes, did not fit the offers' fields or the terms open to dismissal and were dropped." in plan.note  # fmt: skip


async def test_a_term_said_not_to_matter_outside_the_vocabulary_is_counted_with_the_others_dropped(model, airline, hotels):  # fmt: skip
    model.translation = translated(does_not_matter=["the weather", "day"])

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert "1 of the filters, orderings, and terms said not to matter, as written from the wishes, did not fit the offers' fields or the terms open to dismissal and was dropped." in plan.note  # fmt: skip
    assert model.variables("rank_flights")["dismissed"] == "day"


# The price check, as the plan shows it


async def test_one_return_ticket_cheaper_than_its_one_way_tickets_is_the_plans_flights(model, airline, hotels):  # fmt: skip
    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    cheapest = next(a for a in plan.alternatives if a.basis == "cheapest")
    assert numbers(cheapest) == ("C1", "C1") and cheapest.total.amount == Decimal("720.00")  # 0.9 of 800
    (ticket,) = cheapest.offered.tickets  # one ticket covering both journeys, with its one offer
    assert shape(cheapest) == [[1, 2]] and ticket.offer.offer_id.startswith("R-")
    assert ticket.offer.price.amount == Decimal("720.00") and ticket.fare_conditions == "exchange for 150, no refund"  # fmt: skip
    assert [len(j.segments) for j in ticket.journeys] == [2, 2]  # C1 changes planes both ways


async def test_two_one_way_tickets_of_two_airlines_each_carry_their_own_offer(model, airline, hotels):  # fmt: skip
    model.translation = translated(hard=[predicate("airline", "==", "WW", journey=1), predicate("airline", "==", "LC", journey=2)])  # fmt: skip

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert plan.alternatives and {tickets_of(a) for a in plan.alternatives} == {2}
    for alternative in plan.alternatives:
        assert shape(alternative) == [[1], [2]]
        out, back = alternative.offered.tickets
        assert out.offer.offer_id != back.offer.offer_id
        assert alternative.total.amount == out.offer.price.amount + back.offer.price.amount


async def test_a_return_ticket_with_a_one_way_ticket_between_its_journeys_is_the_plans_flights(model, airline, hotels):  # fmt: skip
    """WW's one-way tickets are on sale on the day of the second journey: its return covering
    the first and the third journey (0.9 of 800) and its one-way ticket between (half of
    400) make 920, below one ticket of three journeys (1,080) and below three one-way tickets
    (1,000)."""
    airline.sale[("WW", D2)] = Decimal("0.5")
    model.translation = translated(hard=[predicate("airline", "==", "WW")])

    plan = await planned(graph(model, airline, hotels), request(THREE))

    cheapest = next(a for a in plan.alternatives if a.basis == "cheapest")
    assert shape(cheapest) == [[1, 3], [2]] and numbers(cheapest) == ("C1", "C1", "C1")
    around, between = cheapest.offered.tickets
    assert around.offer.offer_id.startswith("R-") and around.offer.price.amount == Decimal("720.00")
    assert [j.segments[0].origin for j in around.journeys] == ["NYC", "LIS"]
    assert between.offer.price.amount == Decimal("200.00") and between.journeys[0].segments[0].origin == "MAD"  # fmt: skip
    assert cheapest.total.amount == Decimal("920.00")


async def test_two_returns_one_inside_the_other_are_the_plans_flights(model, airline, hotels):
    """A return with a week away costs 0.8 of its one-way prices, and every other ticket of
    several journeys their sum: a round trip from New York with a round trip to Madrid inside
    it. At an equal price, the nested returns (two tickets) win over the outer return with two
    one-way tickets inside (three)."""
    four = flights(journey("NYC", "LIS", "2026-10-01"), journey("LIS", "MAD", "2026-10-03"), journey("MAD", "LIS", "2026-10-05"), journey("LIS", "NYC", "2026-10-09"))  # fmt: skip
    airline.return_factor = lambda airline_, days: Decimal("0.8") if len(days) == 2 and (days[-1] - days[0]).days >= 7 else Decimal(1)  # fmt: skip
    model.translation = translated(hard=[predicate("airline", "==", "WW")])

    plan = await planned(graph(model, airline, hotels), request(four))

    cheapest = next(a for a in plan.alternatives if a.basis == "cheapest")
    assert shape(cheapest) == [[1, 4], [2, 3]] and numbers(cheapest) == ("C1",) * 4
    outer, inner = cheapest.offered.tickets
    assert outer.offer.price.amount == Decimal("640.00") and inner.offer.price.amount == Decimal("800.00")  # fmt: skip
    assert [j.segments[-1].destination for j in inner.journeys] == ["MAD", "LIS"]
    assert cheapest.total.amount == Decimal("1440.00")


async def test_at_an_equal_price_the_single_ticket_is_kept(model, airline, hotels):
    model.translation = translated(hard=[predicate("airline", "==", "LC")])

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    (lc,) = plan.alternatives  # LC's return costs exactly its two one-way tickets
    assert tickets_of(lc) == 1 and lc.total.amount == Decimal("900.00")


async def test_on_a_sale_day_the_one_way_tickets_win_over_the_return(model, airline, hotels):
    for day in ASKED:
        airline.sale[("WW", day)] = Decimal("0.5")
    model.translation = translated(hard=[predicate("airline", "==", "WW")])

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert {tickets_of(a) for a in plan.alternatives} == {2}
    cheapest = next(a for a in plan.alternatives if a.basis == "cheapest")
    assert cheapest.total.amount == Decimal("400.00")  # half of 400 each way, below 720


async def test_a_firm_single_ticket_keeps_a_return_dearer_than_its_own_one_way_tickets(model, airline, hotels):  # fmt: skip
    # The hard filter on the candidates comes before the price check, so a single ticket wanted
    # as a must is never lost to its own cheaper one-way tickets.
    for day in ASKED:
        airline.sale[("WW", day)] = Decimal("0.5")
    model.translation = translated(hard=[predicate("tickets", "==", "1", level="item", reading="a single ticket")])  # fmt: skip

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert {tickets_of(a) for a in plan.alternatives} == {1}
    by_flights = {numbers(a): a for a in plan.alternatives}
    assert set(by_flights) == {(o, b) for o in ("N1", "N2", "C1") for b in ("N1", "N2", "C1")} | {("L1", "L1")}  # fmt: skip
    assert by_flights[("C1", "C1")].total.amount == Decimal("720.00")  # WW's return, above its 400 on sale
    assert "set aside" not in plan.note  # the must was met


async def test_two_tickets_at_most_keep_the_cheapest_way_of_buying_in_two_tickets(model, airline, hotels):  # fmt: skip
    """WW's one-way tickets on sale every day: three of them are cheapest, so a must of two
    tickets at most keeps WW's return with a one-way ticket instead, still below its ticket of
    three journeys."""
    for day in (D1, D2, D3):
        airline.sale[("WW", day)] = Decimal("0.5")
    model.translation = translated(hard=[predicate("tickets", "<=", "2", level="item", reading="two tickets at most")])  # fmt: skip

    plan = await planned(graph(model, airline, hotels), request(THREE))

    assert plan.alternatives and {tickets_of(a) for a in plan.alternatives} == {1, 2}
    ww = next(a for a in plan.alternatives if numbers(a) == ("C1", "C1", "C1") and a.total.amount < Decimal("1000"))  # fmt: skip
    assert tickets_of(ww) == 2 and ww.total.amount == Decimal("920.00")  # 0.9 of 800, and 200
    assert "set aside" not in (plan.note or "")  # the must was met


# The fork, and the cut above it

UNBEATEN = "beaten by no other choice on price, travel time, stops, early or late hours, days, nights and flexibility together"  # fmt: skip
UNBEATEN_WITH_A_LIKING = "beaten by no other choice on price, travel time, stops, early or late hours, days, nights, flexibility and how far each soft requirement is missed together"  # fmt: skip
BEST_FIRST = "the best on each of these first, then the most balanced"


async def test_at_the_limit_every_row_is_ranked_and_one_more_starts_the_cut(model, airline, hotels):
    """N1 out, at 06:00, breaks the liking. Each row of it with another flight back is beaten
    by the row of the same flights the other way round, alike but for the liking; N1 both
    ways is beaten by no other, every cheaper pair of nonstop flights landing at 03:00."""
    model.translation = translated(soft=[liking("not early out", "high", predicate("departure_time", ">=", "07:00", journey=1, reading="not early out"))])  # fmt: skip

    every = await planned(graph(model, airline, hotels, rank_rows=16), request(ROUND_TRIP))
    at_the_limit = model.variables("rank_flights")
    model.asked.clear()
    plan = await planned(graph(model, airline, hotels, rank_rows=15), request(ROUND_TRIP, event_id="req-2"), "[1,2]")  # fmt: skip
    one_more = model.variables("rank_flights")

    unbeaten = UNBEATEN_WITH_A_LIKING
    assert (at_the_limit["count"], at_the_limit["applied"], at_the_limit["cut"]) == (16, "none", "none")
    assert "beaten by no other" not in (every.note or "")
    assert (one_more["open"], one_more["count"], one_more["applied"]) == (16, 13, "none")
    assert one_more["cut"] == f"none; instead, code kept the 13 choices of flights {unbeaten}"
    assert f"Of 16 choices of flights open, code kept the 13 {unbeaten}, for the model to rank." in plan.note  # fmt: skip
    (early,) = [line for line in one_more["lines"].splitlines() if " out WWN1 " in line]
    assert " back WWN1 " in early and early.endswith("| breaks: not early out")


@pytest.mark.parametrize("importance", ["high", "normal", "low"])
async def test_a_soft_requirement_of_any_importance_removes_no_row_and_marks_the_rows_breaking_it(model, airline, hotels, importance):  # fmt: skip
    model.translation = translated(soft=[liking("a nonstop would be nice", importance, predicate("stops", "==", "0", reading="nonstop"))])  # fmt: skip

    plan = await planned(graph(model, airline, hotels, rank_rows=12), request(ROUND_TRIP))

    asked = model.variables("rank_flights")
    unbeaten = UNBEATEN_WITH_A_LIKING
    assert (asked["applied"], asked["count"]) == ("none", 12)
    assert asked["cut"] == f"none; instead, code kept 12 of the 16 choices of flights {unbeaten}: {BEST_FIRST}"  # fmt: skip
    assert f"Of 16 choices of flights open, 16 were {unbeaten}; code kept 12 of them for the model to rank: {BEST_FIRST}." in plan.note  # fmt: skip
    lines = asked["lines"].splitlines()
    assert all(line.endswith("| breaks: nothing") for line in lines if "C1+" not in line)
    assert all(line.endswith("| breaks: nonstop") for line in lines if "C1+" in line)
    assert any(" out WWC1+" in line and " back WWC1+" in line for line in lines)  # the cheapest, with a stop each way  # fmt: skip


async def test_an_order_key_repeating_no_concern_is_named_in_the_cut_as_the_travellers_own_ordering(model, airline, hotels):  # fmt: skip
    """The lowest total repeats the price and adds no concern. The earliest departure out is a
    concern of its own: of two rows of the same flights the other way round, alike on every
    other concern, the row departing earlier beats the other, so 10 rows of 16 are kept."""
    model.translation = translated(order=[ordering("departure_time", journey=1, reading="out as early as possible"), ordering("total", reading="the cheaper the better")])  # fmt: skip

    plan = await planned(graph(model, airline, hotels, rank_rows=12), request(ROUND_TRIP))

    asked = model.variables("rank_flights")
    unbeaten = "beaten by no other choice on price, travel time, stops, early or late hours, days, nights, flexibility and the travellers' own ordering together"  # fmt: skip
    assert asked["cut"] == f"none; instead, code kept the 10 choices of flights {unbeaten}"
    assert f"Of 16 choices of flights open, code kept the 10 {unbeaten}, for the model to rank." in plan.note  # fmt: skip


async def test_two_soft_requirements_are_named_once_in_the_cut(model, airline, hotels):
    nonstop = liking("a nonstop would be nice", "normal", predicate("stops", "==", "0", reading="nonstop"))  # fmt: skip
    not_early = liking("not early out", "high", predicate("departure_time", ">=", "07:00", journey=1, reading="not early out"))  # fmt: skip
    model.translation = translated(soft=[nonstop, not_early])

    plan = await planned(graph(model, airline, hotels, rank_rows=15), request(ROUND_TRIP))

    asked = model.variables("rank_flights")
    assert asked["cut"] == f"none; instead, code kept the 13 choices of flights {UNBEATEN_WITH_A_LIKING}"  # fmt: skip
    assert f"Of 16 choices of flights open, code kept the 13 {UNBEATEN_WITH_A_LIKING}, for the model to rank." in plan.note  # fmt: skip


async def test_the_rows_are_listed_by_day_each_with_every_fare_its_total_and_tickets(model, airline, hotels):  # fmt: skip
    await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    lines = model.variables("rank_flights")["lines"]
    assert rows_in(lines) == [f"R{n:02d}" for n in range(1, 17)]
    first = line_of(lines, "R01")
    assert first.startswith("R01 | Thu 2026-10-01 to Sun 2026-10-04, 3 nights | out WWN1 NYC 06:00 > LIS 13:00, nonstop, 7h00 | back WWN1 LIS 06:00 > NYC 13:00, nonstop, 7h00 | ")  # fmt: skip
    assert " | R01a BASIC 1,080.00, one ticket; R01b BASIC out, FLEX back 1,350.00, 2 tickets; R01c FLEX out, BASIC back 1,350.00, 2 tickets; R01d FLEX 1,350.00, one ticket | " in first  # fmt: skip
    assert "> HUB (change, 1h00)" in line_of(lines, "R02")
    assert model.variables("rank_flights")["listing"] == "The lines are listed by day."


async def test_with_a_key_the_rows_are_listed_in_the_travellers_order_and_the_codes_follow_it(model, airline, hotels):  # fmt: skip
    model.translation = translated(order=[ordering("total", reading="the cheaper the better")])
    model.rank = lambda lines: [ranked("R01")]

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    asked = model.variables("rank_flights")
    assert rows_in(asked["lines"]) == [f"R{n:02d}" for n in range(1, 17)]
    lowest = [min(cents_on(line)) for line in asked["lines"].splitlines()]
    bands = [math.floor(math.log(t / lowest[0]) / math.log(1.02) + 1e-9) for t in lowest]
    assert lowest[0] == min(lowest) and bands == sorted(bands)  # the lowest total first, in bands
    assert "out WWC1+WWC1x NYC 08:00" in line_of(asked["lines"], "R01") and "back WWC1+WWC1x LIS 08:00" in line_of(asked["lines"], "R01")  # fmt: skip
    assert numbers(plan.alternatives[0]) == ("C1", "C1")  # R01 as listed
    assert asked["listing"].startswith("The lines are in the travellers' own order, as stated above: by total, lower first")  # fmt: skip
    assert asked["listing"] in render("rank_flights", **asked)


# The order: the travellers' keys, then the general value


async def test_the_travellers_keys_order_the_rows_listed_and_the_rows_after_the_ranked(model, airline, hotels):  # fmt: skip
    model.translation = translated(order=[ordering("total_travel_minutes")])

    plan = await planned(graph(model, airline, hotels, rank_rows=4), request(ROUND_TRIP))

    shown = model.variables("rank_flights")["lines"]
    assert len(rows_in(shown)) == 4
    assert " out WWN2 " in line_of(shown, "R01") and " back WWN2 " in line_of(shown, "R01")
    assert " out WWC1+" in line_of(shown, "R04") and " back WWC1+" in line_of(shown, "R04")  # 22 hours: kept for its price, last by the key  # fmt: skip
    first = plan.alternatives[0]
    assert numbers(first) == ("N2", "N2")  # 12 hours, the least


async def test_with_every_term_dismissed_code_orders_the_rows_by_price(model, airline, hotels):
    model.translation = translated(does_not_matter=EVERYTHING)

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert totals(plan.alternatives) == sorted(totals(plan.alternatives))


def test_the_general_value_weighs_hours_stops_bad_hours_days_and_nights_and_leaves_out_what_is_dismissed():
    asked = request(flights(journey("NYC", "LIS", "2026-10-01", 1, 1), journey("LIS", "NYC", "2026-10-04")))
    specialist = flights_module.Flights(asked)
    early = itinerary("WW", "E1", "NYC", "LIS", datetime(2026, 9, 30, 6, tzinfo=UTC), 7, stops=1)  # a day early, at 06:00
    home = itinerary("WW", "H1", "LIS", "NYC", datetime(2026, 10, 4, 12, tzinfo=UTC), 7)
    out = candidates.legs_of(flight_offer("o", "WW", "BASIC", 300, early), (0,))
    back = candidates.legs_of(flight_offer("b", "WW", "BASIC", 300, home), (1,))
    candidate = candidates.Candidate(out + back, (out[0].offer, back[0].offer), ((0,), (1,)), 60_000)

    # 600 + 20 an hour for 14 hours + 40 a stop + 60 a bad hour + 25 a day moved + 25 a night more
    assert specialist.value(candidate, [], []) == 60_000 + 100 * (280 + 40 + 60 + 25 + 25)
    assert specialist.value(candidate, ["stops", "day"], []) == 60_000 + 100 * (280 + 60 + 25)
    assert specialist.value(candidate, EVERYTHING, []) == 60_000
    departure_first = read(translated(order=[ordering("departure_time", journey=1)]), flights_module.schema(asked, candidates.splits(2), {}), flights_module.VOCABULARY).keys  # fmt: skip
    assert specialist.value(candidate, [], departure_first) == 60_000 + 100 * (280 + 40 + 25 + 25)


# The concerns


def names(specialist, dismissed=()) -> list[str]:
    return [concern.name for concern in specialist.concerns(list(dismissed))]


def test_the_concerns_of_flights_are_the_price_the_convenience_and_the_flexibility_without_the_terms_dismissed():  # fmt: skip
    round_trip = flights_module.Flights(request(ROUND_TRIP))
    one_way = flights_module.Flights(request(flights(journey("NYC", "LIS", "2026-10-01"))))
    every = ["price", "travel time", "stops", "early or late hours", "days", "nights", "flexibility"]  # fmt: skip

    assert names(round_trip) == every
    assert names(one_way) == [name for name in every if name != "nights"]  # one journey has no nights  # fmt: skip
    for term, name in {"travel_time": "travel time", "stops": "stops", "hour": "early or late hours", "day": "days", "nights": "nights"}.items():  # fmt: skip
        assert names(round_trip, [term]) == [other for other in every if other != name]
    assert names(round_trip, EVERYTHING) == ["price", "flexibility"]  # the flexibility is open to no dismissal  # fmt: skip


def test_each_concern_measures_a_candidate_over_every_journey_lower_being_better():
    asked = request(flights(journey("NYC", "LIS", "2026-10-01", 1, 1), journey("LIS", "NYC", "2026-10-04")))
    specialist = flights_module.Flights(asked)
    early = itinerary("WW", "E1", "NYC", "LIS", datetime(2026, 9, 30, 6, tzinfo=UTC), 7, stops=1)  # a day early, at 06:00
    home = itinerary("WW", "H1", "LIS", "NYC", datetime(2026, 10, 4, 12, tzinfo=UTC), 7)
    out = candidates.legs_of(flight_offer("o", "WW", "BASIC", 300, early), (0,))
    back = candidates.legs_of(flight_offer("b", "WW", "FLEX", 300, home), (1,))
    candidate = candidates.Candidate(out + back, (out[0].offer, back[0].offer), ((0,), (1,)), 60_000)

    measured = {concern.name: concern.measure(candidate) for concern in specialist.concerns([])}

    # 14 hours, one stop, a takeoff at 06:00 (two thirds of an early hour), a day moved, a night
    # more, and one journey of two on a fare with no free exchange
    assert measured == {"price": 60_000, "travel time": 840, "stops": 1, "early or late hours": 0.666667, "days": 1, "nights": 1, "flexibility": 1}  # fmt: skip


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
def test_an_early_or_late_hour_is_graded_by_how_far_the_takeoff_and_the_landing_are_from_the_day(departs, hours, counted):  # fmt: skip
    leg = leg_at(datetime(2027, 5, 10, *departs, tzinfo=UTC), hours)
    candidate = candidates.Candidate((leg,), (leg.offer,), ((0,),), 100)

    assert flights_module.early_or_late(candidate) == counted


def test_a_predicate_tests_the_item_one_journey_or_every_journey_of_a_candidate():
    asked = request(ROUND_TRIP)
    specialist = flights_module.Flights(asked)
    written = [predicate("total", "<=", "900", level="item"), predicate("departure_time", ">=", "07:00", journey=2), predicate("stops", "==", "0")]  # fmt: skip
    total, back_at, stops = read(translated(hard=written), flights_module.schema(asked, candidates.splits(2), {}), flights_module.VOCABULARY).hard  # fmt: skip
    out = candidates.legs_of(flight_offer("o", "WW", "BASIC", 400, itinerary("WW", "C1", "NYC", "LIS", datetime(2026, 10, 1, 8, tzinfo=UTC), 11, stops=1)), (0,))  # fmt: skip
    back = candidates.legs_of(flight_offer("b", "WW", "BASIC", 600, itinerary("WW", "N1", "LIS", "NYC", datetime(2026, 10, 4, 6, tzinfo=UTC), 7)), (1,))  # fmt: skip
    candidate = candidates.Candidate(out + back, (out[0].offer, back[0].offer), ((0,), (1,)), 100_000)  # fmt: skip

    assert specialist.tested(total)(candidate) == [100_000]
    assert specialist.tested(back_at)(candidate) == [6 * 60]
    assert specialist.tested(stops)(candidate) == [1, 0]
    assert [specialist.passes(p)(candidate) for p in (total, back_at, stops)] == [False, False, False]  # fmt: skip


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
    keys = read(translated(order=written), flights_module.schema(asked, candidates.splits(2), {}), flights_module.VOCABULARY).keys  # fmt: skip

    assert [specialist.repeats(key) for key in keys] == ["price", "travel time", "travel time", "stops", None, None, None, None]  # fmt: skip


# The ranking, and the plan


async def test_the_plan_holds_the_ranked_rows_in_the_models_order_and_fare_then_the_others_in_codes_order(model, airline, hotels):  # fmt: skip
    model.translation = translated(does_not_matter=EVERYTHING)
    model.rank = lambda lines: [ranked("R16", "FLEX", "nothing"), ranked("R06", "BASIC out, FLEX back", "a stop each way")]  # fmt: skip

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    first, second, *others = plan.alternatives
    assert numbers(first) == ("L1", "L1") and first.total.amount == Decimal("1200.00")  # FLEX, one ticket
    assert first.label == "Put first for the wishes"
    assert first.rationale == "Ranked 1 of 16 by the model for the travellers' wishes. It gives up: nothing."
    assert numbers(second) == ("C1", "C1") and tickets_of(second) == 2  # mixed fares: two tickets
    assert second.rationale.endswith("It gives up: a stop each way.")
    in_order = [a for a in others if a.basis == "other"]
    assert totals(in_order) == sorted(totals(in_order))  # code's order: here the price alone
    assert {a.basis for a in others[-2:]} == {"cheapest", "best value"}  # rows ranked in other fares
    assert len(plan.alternatives) == 18  # one a row, and two bases in fares other than the ranked ones


async def test_the_cheapest_the_fastest_and_the_best_value_are_always_in_the_plan_with_their_bases(model, airline, hotels):  # fmt: skip
    model.rank = lambda lines: [ranked(code) for code in rows_in(lines)[:3]]

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    by_basis = {a.basis: a for a in plan.alternatives if a.basis != "other"}
    assert numbers(by_basis["cheapest"]) == ("C1", "C1")
    assert numbers(by_basis["fastest"]) == ("N2", "N2")
    assert numbers(by_basis["best value"]) == ("L1", "L1")  # 900, the cheapest nonstop both ways
    assert by_basis["fastest"].rationale == "The least time travelling of every choice of flights on the dates asked for."


async def test_what_a_row_gives_up_is_kept_as_its_rationale_a_figure_and_all(model, airline, hotels):
    model.rank = lambda lines: [ranked("R03", "BASIC", "  it costs 120.00 more and lands at 20:00. "), ranked("R05", "BASIC", "a stop " * 100)]  # fmt: skip

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    first, second = plan.alternatives[:2]
    assert first.rationale == "Ranked 1 of 16 by the model for the travellers' wishes. It gives up: it costs 120.00 more and lands at 20:00."  # fmt: skip
    said = second.rationale.split(" It gives up: ", 1)[1]
    assert said.startswith("a stop a stop") and said.endswith("stop...")  # cut at a word
    assert len(said) <= GIVES_UP_AT_MOST + len("...")


async def test_a_ranking_naming_rows_or_fares_never_shown_is_read_for_what_it_names_rightly(model, airline, hotels):  # fmt: skip
    model.rank = lambda lines: [ranked("R99"), ranked("R01", "ECONOMY"), ranked("R03"), ranked("R03", "FLEX"), ranked("R05")]  # fmt: skip

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    ranked_rows = [a for a in plan.alternatives if a.rationale.startswith("Ranked")]
    assert [numbers(a) for a in ranked_rows] == [("N1", "N2"), ("C1", "N1")]
    assert ranked_rows[0].rationale.startswith("Ranked 1 of 16")


async def test_every_total_is_the_sum_of_its_offers_as_quoted(model, airline, hotels):
    window = flights(journey("NYC", "LIS", "2026-10-01", 1, 1), journey("LIS", "NYC", "2026-10-04", 1, 1))  # fmt: skip

    plan = await planned(graph(model, airline, hotels), request(window))

    for alternative in plan.alternatives:
        quoted = {ticket.offer.offer_id: ticket.offer.price.amount for ticket in alternative.offered.tickets}  # fmt: skip
        assert alternative.total.amount == sum(quoted.values())
        assert tickets_of(alternative) == len(quoted)


async def test_every_alternatives_journeys_are_in_time_order_three_hours_apart_and_its_total_is_its_tickets(model, airline, hotels):  # fmt: skip
    """The Planner's own rules on a plan: neither is the shared contract's."""
    window = flights(journey("NYC", "BOS", "2026-10-01", 1, 1), journey("BOS", "LIS", "2026-10-01", 1, 1), journey("LIS", "NYC", "2026-10-02", 1, 0))  # fmt: skip

    plan = await planned(graph(model, airline, hotels), request(window))

    assert len(plan.alternatives) > 10
    for alternative in plan.alternatives:
        flown = journeys_of(alternative)
        assert [j.journey for j in flown] == [1, 2, 3]
        assert all(later.segments[0].departs - earlier.segments[-1].arrives >= timedelta(hours=3) for earlier, later in zip(flown, flown[1:]))  # fmt: skip
        assert alternative.total.amount == sum(t.offer.price.amount for t in alternative.offered.tickets)  # fmt: skip
        assert {t.offer.price.currency for t in alternative.offered.tickets} == {alternative.total.currency}  # fmt: skip


# The plan's places after the rows shown, filled for variety

FILLED = "Then, for Booking, up to the plan's {places} alternatives: one choice for each departure time of day (in three-hour bands, each journey), airline, airport and pair of days not yet among those above, these taking turns in that order{fit}, then the next choices that are not near-copies of one above (the same airlines and days, every departure within an hour, the price within 2 percent); each the most balanced of those left on price, convenience and the soft wishes together, every measure scaled and summed, with no weights."  # fmt: skip


def flying(*journeys: tuple, total: int = 50_000) -> candidates.Candidate:
    """A candidate of one-way tickets: each journey's airline, airports, and takeoff."""
    legs = tuple(
        candidates.legs_of(flight_offer(f"o{k}", airline, "BASIC", 100, itinerary(airline, "X1", origin, destination, departs, 2)), (k,))[0]  # fmt: skip
        for k, (airline, origin, destination, departs) in enumerate(journeys)
    )
    return candidates.Candidate(legs, tuple(leg.offer for leg in legs), tuple((k,) for k in range(len(legs))), total)  # fmt: skip


def at(hour: int, minute: int = 0, day: int = 1) -> datetime:
    return datetime(2026, 10, day, hour, minute, tzinfo=UTC)


def round_trip(out: datetime, back: datetime, total: int = 50_000, airlines: tuple[str, str] = ("WW", "WW")) -> candidates.Candidate:  # fmt: skip
    return flying((airlines[0], "NYC", "LIS", out), (airlines[1], "LIS", "NYC", back), total=total)


def numbers_on(line: str) -> tuple[str, ...]:
    """The first flight of each journey of a ranking request's line, as `numbers` gives them."""
    return tuple(re.findall(r" (?:out|back) \w\w(\w\d)", line))


def test_the_axes_of_variety_are_each_journeys_departure_band_the_airlines_the_airports_and_the_days():  # fmt: skip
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


def test_a_near_copy_flies_the_same_airlines_on_the_same_days_within_an_hour_at_a_price_within_2_percent():  # fmt: skip
    specialist = flights_module.Flights(request(ROUND_TRIP))
    one = round_trip(at(9), at(17, day=4))

    def near(other: candidates.Candidate) -> bool:
        return specialist.near_copy(one, other)

    assert near(one)
    # Each test on its edge: an hour earlier and an hour later, at 2 percent more
    assert near(round_trip(at(8), at(18, day=4), total=51_000))
    assert specialist.near_copy(round_trip(at(8), at(18, day=4), total=51_000), one)  # 2 percent of the lower price  # fmt: skip
    assert not near(round_trip(at(7, 59), at(17, day=4)))  # a minute more than an hour, on one journey
    assert not near(round_trip(at(9), at(18, 1, day=4)))
    assert not near(round_trip(at(9), at(17, day=4), total=51_001))  # a cent more than 2 percent
    assert not near(round_trip(at(9), at(17, day=4), total=48_999))
    assert not near(round_trip(at(9), at(17, day=4), airlines=("WW", "LC")))  # another airline on one journey  # fmt: skip
    late, next_day = round_trip(at(9), at(23, 30, day=4)), round_trip(at(9), at(0, 10, day=5))
    assert not specialist.near_copy(late, next_day)  # 40 minutes apart, on another day


def test_the_airlines_of_a_near_copy_are_those_of_every_journey_together():
    specialist = flights_module.Flights(request(ROUND_TRIP))
    one = round_trip(at(9), at(17, day=4), airlines=("WW", "LC"))

    assert specialist.near_copy(one, round_trip(at(9), at(17, day=4), airlines=("LC", "WW")))


@pytest.mark.parametrize("ranking", ["none", "two rows", "failing"])
async def test_the_fill_follows_the_rows_shown_and_moves_none_of_them_whatever_the_ranking(model, airline, hotels, ranking):  # fmt: skip
    """Of the 16 rows of a round trip, 4 are shown to the ranking. They hold the plan's first
    four places, the ranked ones first; the 12 others follow, the same with every ranking. The
    rows shown hold every band of departure times, both airlines, and every airport, and no row
    is a near copy of another, so the 12 follow by their balance alone. Two rows of the same
    flights the other way round have the same balance, and the row listed first comes first."""
    in_codes_order = [("C1", "C1"), ("L1", "L1"), ("N2", "N2"), ("N1", "N2")]  # by the general value: 1,240, 1,300, 1,392, 1,436  # fmt: skip
    by_balance = [("N2", "N1"), ("N2", "L1"), ("L1", "N2"), ("C1", "N2"), ("N2", "C1"), ("N1", "N1"), ("N1", "L1"), ("L1", "N1"), ("N1", "C1"), ("C1", "N1"), ("C1", "L1"), ("L1", "C1")]  # fmt: skip
    if ranking == "failing":
        model.failing = {"rank_flights"}
    elif ranking == "two rows":
        model.rank = lambda lines: [ranked(rows_in(lines)[2], "FLEX", "a dearer fare"), ranked(rows_in(lines)[0])]  # fmt: skip

    plan = await planned(graph(model, airline, hotels, rank_rows=4), request(ROUND_TRIP))

    lines = model.variables("rank_flights")["lines"].splitlines()
    shown = [numbers_on(line) for line in lines]
    first, filled = plan.alternatives[:4], plan.alternatives[4:16]
    assert len(shown) == 4 and {numbers(a) for a in first} == set(shown)
    if ranking == "two rows":
        assert [numbers(a) for a in first[:2]] == [shown[2], shown[0]]  # in the model's order
        assert first[0].total.amount > first[2].total.amount  # in the fare chosen by the model
        assert [a.rationale.startswith("Ranked") for a in first] == [True, True, False, False]
        assert [numbers(a) for a in first[2:]] == [row for row in in_codes_order if row not in (shown[2], shown[0])]  # fmt: skip
    else:
        assert [numbers(a) for a in first] == in_codes_order
    assert [numbers(a) for a in filled] == by_balance
    assert len(filled) == 12 and not {numbers(a) for a in filled} & set(shown)
    assert FILLED.format(places=64, fit="") in plan.note


async def test_a_value_missing_from_the_plan_is_added_by_its_most_balanced_row_not_its_first_by_day(model, airline, hotels):  # fmt: skip
    """A journey free to depart a day early, with one row shown: C1 on the day asked for, the
    cheapest. No departure at 14:00 is in the plan, and N2 departs at 14:00 on both days: the
    row added is N2 on the day asked for, the more balanced of the two for its day, and the
    later of the two by day. LC's turn then adds L1 on the day asked for, and the turn of the
    days adds N2 a day early, the most balanced row of that day."""
    a_day_early = flights(journey("NYC", "LIS", "2026-10-01", 1, 0))

    plan = await planned(graph(model, airline, hotels, rank_rows=1), request(a_day_early))

    asked_for, early = date(2026, 10, 1), date(2026, 9, 30)
    assert [(numbers(a)[0], days(a)[0]) for a in plan.alternatives[:4]] == [("C1", asked_for), ("N2", asked_for), ("L1", asked_for), ("N2", early)]  # fmt: skip


async def test_a_row_added_for_variety_is_another_choice_in_codes_order_or_a_basis(model, airline, hotels):  # fmt: skip
    plan = await planned(graph(model, airline, hotels, rank_rows=1), request(ROUND_TRIP))

    shown, *added = plan.alternatives
    assert shown.basis == "cheapest" and len(added) == 15
    assert {a.basis for a in added} == {"fastest", "best value", "other"}  # a basis keeps its own label and rationale  # fmt: skip
    for alternative in added:
        if alternative.basis == "other":
            assert (alternative.label, alternative.rationale) == ("Another choice of flights", IN_CODES_ORDER)  # fmt: skip
        else:
            assert (alternative.label, alternative.rationale) == (alternative.basis.capitalize(), RATIONALE[alternative.basis])  # fmt: skip


async def test_the_note_tells_the_fill_only_where_it_added_a_row_and_as_many_as_fit_only_where_a_value_is_left_out(model, airline, hotels, monkeypatch):  # fmt: skip
    every_row_shown = await planned(graph(model, airline, hotels, rank_rows=16), request(ROUND_TRIP))
    filled = await planned(graph(model, airline, hotels, rank_rows=4), request(ROUND_TRIP, event_id="req-2"), "[1,2]")  # fmt: skip
    monkeypatch.setattr(planner_plan, "CAP", 3)
    one_place = await planned(graph(model, airline, hotels, rank_rows=2), request(ROUND_TRIP, event_id="req-3"), "[1,3]")  # fmt: skip
    no_place = await planned(graph(model, airline, hotels, rank_rows=3), request(ROUND_TRIP, event_id="req-4"), "[1,4]")  # fmt: skip

    assert "for Booking" not in (every_row_shown.note or "")
    assert FILLED.format(places=64, fit="") in filled.note
    # The two rows shown fly at 08:00 and at 14:00 with WW: 20:00 out, 20:00 back, and LC are missing
    assert FILLED.format(places=3, fit=", as many as fit") in one_place.note
    assert "for Booking" not in no_place.note  # the rows shown fill the plan
    # After code's other sentences, and before the ranking's and the plan's
    cut, fill, ranking, size = (one_place.note.index(words) for words in ("Of 16 choices of flights open,", "Then, for Booking,", NOT_RANKED, "The plan holds 3 alternatives,"))  # fmt: skip
    assert cut < fill < ranking < size


# When a model call fails


async def test_no_translation_is_no_filter_and_no_key_and_the_note_says_the_wishes_were_not_weighed(model, airline, hotels):  # fmt: skip
    model.failing = {"translate_flights"}
    model.translation = translated(hard=[predicate("stops", "==", "0")])  # never read

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert len(plan.alternatives) == 16  # no filter
    assert NOT_TRANSLATED in plan.note and "not weighed" in plan.note
    assert "the model gave no usable answer" in NOT_TRANSLATED and "could not be reached" not in NOT_TRANSLATED  # fmt: skip
    assert "rank_flights" in model.prompts()  # the ranking still reads the wishes


async def test_no_ranking_is_codes_order_and_the_note_says_the_wishes_were_not_weighed(model, airline, hotels):  # fmt: skip
    model.failing = {"rank_flights"}
    model.translation = translated(does_not_matter=EVERYTHING)

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert totals(plan.alternatives) == sorted(totals(plan.alternatives))
    assert NOT_RANKED in plan.note
    assert "the model gave no usable answer" in NOT_RANKED and "could not be reached" not in NOT_RANKED  # fmt: skip
    assert "named no row" not in plan.note  # no answer at all: nothing to say of its entries
    assert not any(a.rationale.startswith("Ranked") for a in plan.alternatives)


@pytest.mark.parametrize(
    "answered, said",
    [
        (lambda lines: [], "The model's ranking named no row."),
        (lambda lines: [ranked("R999")], "The model's ranking named no row usable: 1 entry of it was dropped, 1 naming a code not shown."),  # fmt: skip
        (lambda lines: [ranked("R999"), ranked("R98"), ranked("R01", "ECONOMY")], "The model's ranking named no row usable: 3 entries of it were dropped, 3 naming a code not shown."),  # fmt: skip
    ],
    ids=["empty", "one code never shown", "codes and a fare never shown"],
)
async def test_a_ranking_naming_no_usable_row_is_codes_order_and_the_note_says_so_and_why(model, airline, hotels, answered, said):  # fmt: skip
    model.translation = translated(does_not_matter=EVERYTHING)
    model.rank = answered

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert totals(plan.alternatives) == sorted(totals(plan.alternatives))
    assert not any(a.rationale.startswith("Ranked") for a in plan.alternatives)
    assert NOT_RANKED in plan.note and said in plan.note


async def test_the_ranking_is_asked_for_the_codes_shown_and_its_choice_read_by_its_code(model, airline, hotels):  # fmt: skip
    model.rank = lambda lines: [Ranked(code="R06b", gives_up="a stop each way"), Ranked(code="R06a", gives_up="")]  # fmt: skip

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    lines = model.variables("rank_flights")["lines"]
    shown = [code for line in lines.splitlines() for code in variants_on(line).values()]
    answered = model.answers["rank_flights"]
    assert answered.model_json_schema()["$defs"]["Ranked"]["properties"]["code"]["enum"] == shown
    assert len(shown) == 16 * 4 and shown[:4] == ["R01a", "R01b", "R01c", "R01d"]
    assert "R06b BASIC out, FLEX back " in line_of(lines, "R06")
    first = plan.alternatives[0]
    assert numbers(first) == ("C1", "C1") and tickets_of(first) == 2  # R06b: BASIC out, FLEX back
    assert first.rationale.endswith("It gives up: a stop each way.")
    assert sum(a.rationale.startswith("Ranked") for a in plan.alternatives) == 1  # R06a: the same row again


async def test_a_ranking_naming_a_usable_row_adds_nothing_to_the_note(model, airline, hotels):
    model.translation = translated(does_not_matter=EVERYTHING)
    model.rank = lambda lines: [ranked("R999"), ranked("R01")]

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert plan.alternatives[0].rationale.startswith("Ranked 1 of 16")
    assert plan.note is None


async def test_with_both_model_calls_failing_the_plan_is_in_order_of_the_general_value(model, airline, hotels):  # fmt: skip
    model.failing = {"translate_flights", "rank_flights"}

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert len(plan.alternatives) == 16
    assert NOT_TRANSLATED in plan.note and NOT_RANKED in plan.note
    first = plan.alternatives[0]  # 720 + 22h x 20 + 2 stops x 40 = 1,240, the lowest general value
    assert numbers(first) == ("C1", "C1")


# A window changes a round trip's plan


async def test_a_round_trip_window_puts_forward_a_cheaper_day(model, airline, hotels):
    """David's journey may move a day either way; a day earlier is 300 cheaper on every flight."""
    on_the_day = await planned(graph(model, airline, hotels), request(flights(journey("LON", "LIS", "2026-10-01"), journey("LIS", "LON", "2026-10-04")), event_id="req-0"), "[1,0]")  # fmt: skip
    window = flights(journey("LON", "LIS", "2026-10-01", 1, 1), journey("LIS", "LON", "2026-10-04"))
    airline.savings = {date(2026, 9, 30): 300}

    plan = await planned(graph(model, airline, hotels), request(window))

    other_days = [a for a in plan.alternatives if days(a)[0] != date(2026, 10, 1)]
    assert other_days, "no alternative of another day of the window reaches the plan"
    cheapest_overall = min(totals(plan.alternatives))
    assert cheapest_overall < min(totals(on_the_day.alternatives))
    assert days(next(a for a in plan.alternatives if a.total.amount == cheapest_overall))[0] == date(2026, 9, 30)  # fmt: skip
    assert days(plan.alternatives[0])[0] == date(2026, 9, 30)  # first by code's order, unranked


async def test_the_chapter_2_nairobi_window_reaches_the_plan(model, airline, hotels):
    """Chapter 2's own demo: a window of two days each way, 'the price matters, the day less'."""
    window = flights(journey("SAO", "NBO", "2027-07-02", 2, 2), journey("NBO", "SAO", "2027-07-09", 2, 2))  # fmt: skip
    airline.savings = {date(2027, 7, 3): 400}
    model.translation = translated(order=[ordering("total", reading="the price matters")], does_not_matter=["day"])  # fmt: skip

    plan = await planned(graph(model, airline, hotels), request(window, adults=1))

    combinations = {days(a) for a in plan.alternatives}
    assert len(combinations) > 1, "every alternative is on the dates asked for"
    assert days(plan.alternatives[0])[0] == date(2027, 7, 3)  # the cheaper day first
    assert {"cheapest", "fastest", "best value"} <= {a.basis for a in plan.alternatives}
    assert len(plan.alternatives) == 64
    assert "Of 400 choices of flights open, " in plan.note
    assert " beaten by no other choice on price, travel time, stops, early or late hours, nights and flexibility together" in plan.note  # fmt: skip
    assert "The plan holds 64 alternatives, the most a plan holds, of 400 choices of flights open." in plan.note  # fmt: skip


# The bound on candidates


async def test_above_the_most_candidates_the_one_way_tickets_are_reduced_first_and_the_note_says_so(model, airline, hotels, monkeypatch):  # fmt: skip
    """Three journeys on their days: 8 one-way tickets a journey, 20 tickets of each pair of
    journeys, and 56 of all three make 1,048 candidates."""
    monkeypatch.setattr(candidates, "MOST_CANDIDATES", 200)

    plan = await planned(graph(model, airline, hotels), request(THREE))

    assert plan.alternatives
    assert "The offers found make 1,048 candidates, more than the 200 built for one item, so code kept the best one-way tickets of each journey by code's order, as many as fit." in plan.note  # fmt: skip


async def test_where_one_one_way_ticket_a_journey_still_makes_too_many_the_tickets_of_the_groups_are_reduced_too(model, airline, hotels, monkeypatch):  # fmt: skip
    monkeypatch.setattr(candidates, "MOST_CANDIDATES", 100)  # 117 with one one-way ticket a journey

    plan = await planned(graph(model, airline, hotels), request(THREE))

    assert plan.alternatives
    assert "The offers found make 1,048 candidates, more than the 100 built for one item, so code kept the best one-way ticket of each journey by code's order, then the best tickets of each group of journeys, as many as fit." in plan.note  # fmt: skip


# The time spent


async def test_code_between_the_model_steps_runs_off_the_event_loop(model, airline, hotels, monkeypatch):  # fmt: skip
    import threading

    from planner import graph as planner_graph

    threads = []
    between = planner_graph._between

    def recorded(*args):
        threads.append(threading.current_thread())
        return between(*args)

    monkeypatch.setattr(planner_graph, "_between", recorded)

    await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert threads and threading.main_thread() not in threads


@pytest.mark.parametrize("limit", [1, 60])
async def test_any_whole_number_of_rows_of_at_least_one_is_a_limit(model, airline, hotels, limit):
    plan = await planned(graph(model, airline, hotels, rank_rows=limit), request(ROUND_TRIP))

    assert len(plan.alternatives) == 16
    if limit == 1:
        assert model.prompts() == ["translate_flights"]  # one row: nothing to rank
        assert f"Of 16 choices of flights open, 16 were {UNBEATEN}; code kept 1 of them for the model to rank: {BEST_FIRST}." in plan.note  # fmt: skip


# An offer is looked up by its group and its id


class RouteBlindAirline(FakeAirline):
    """Names a one-way offer by its flight, day, and fare alone, so that one flight name on two
    routes is one id for two offers; the flights from JNB cost 100 more than the others."""

    async def search(self, journey, adults, children):
        offers = await super().search(journey, adults, children)
        extra = Decimal(100) if journey.origin == "JNB" else Decimal(0)
        return [
            offer.model_copy(update={"offer_id": offer.offer_id.replace(f"-{journey.origin}{journey.destination}-", "-"), "price": offer.price.model_copy(update={"amount": offer.price.amount + extra})})  # fmt: skip
            for offer in offers
        ]


async def test_two_journeys_through_one_hub_give_each_ticket_its_own_journey_and_price(model, hotels):  # fmt: skip
    """Cape Town to Johannesburg, then on to Bogotá on the same day: N1 is one id on both
    routes, and only N1 out and L1 onward line up, so each ticket must be its own group's offer."""
    airline = RouteBlindAirline()
    through = flights(journey("CPT", "JNB", "2026-10-01"), journey("JNB", "BOG", "2026-10-01"))

    plan = await planned(graph(model, airline, hotels), request(through))

    assert plan.alternatives
    for alternative in plan.alternatives:
        out, onward = alternative.offered.tickets
        assert [j.journey for j in out.journeys] == [1] and out.journeys[0].segments[0].origin == "CPT"
        assert [j.journey for j in onward.journeys] == [2] and onward.journeys[0].segments[0].origin == "JNB"  # fmt: skip
        assert (out.journeys[0].segments[0].number, onward.journeys[0].segments[0].number) == ("N1", "L1")  # fmt: skip
        assert alternative.total.amount == out.offer.price.amount + onward.offer.price.amount
    cheapest = next(a for a in plan.alternatives if a.basis == "cheapest")
    assert cheapest.total.amount == Decimal("600") + Decimal("550")  # N1 from CPT; L1 from JNB, 100 more


# A time of day is compared on the travel day


def leg_at(departs: datetime, hours: float):
    (leg,) = candidates.legs_of(flight_offer("o", "WW", "BASIC", 100, itinerary("WW", "X1", "JFK", "LIS", departs, hours)))  # fmt: skip
    return leg


def wished(*written, order=()):
    asked = request(flights(journey("NYC", "LIS", "2027-05-10")))
    schema = flights_module.schema(asked, candidates.splits(1), {})
    return flights_module.Flights(asked), read(translated(hard=list(written), order=list(order)), schema, flights_module.VOCABULARY)  # fmt: skip


def test_a_landing_after_midnight_counts_as_late_at_night_on_the_travel_day():
    late = leg_at(datetime(2027, 5, 10, 21, 0, tzinfo=UTC), 6 + 47 / 60)  # lands 03:47 the next day
    morning = leg_at(datetime(2027, 5, 10, 22, 0, tzinfo=UTC), 8.5)  # lands 06:30 the next day
    small_hours = leg_at(datetime(2027, 5, 10, 18, 0, tzinfo=UTC), 7 + 3 / 60)  # lands 01:03 the next day
    evening = leg_at(datetime(2027, 5, 10, 14, 0, tzinfo=UTC), 7)  # lands 21:00
    assert fields_module.DAY_STARTS == 4 * 60

    specialist, by_22 = wished(predicate("arrival_time", "<=", "22:00", reading="land by 22:00"))
    test = specialist.leg_passes(by_22.hard[0])
    # A time of day alone: the day of a landing is arrival_days_later's.
    assert [test(leg) for leg in (late, morning, small_hours, evening)] == [False, True, False, True]

    specialist, by_noon = wished(predicate("arrival_time", "<=", "12:00", reading="land in the morning"))
    test = specialist.leg_passes(by_noon.hard[0])
    assert [test(leg) for leg in (late, morning, small_hours, evening)] == [False, True, False, False]

    specialist, small = wished(predicate("arrival_time", "<=", "02:00", reading="land by two at night"))
    test = specialist.leg_passes(small.hard[0])
    assert [test(leg) for leg in (late, morning, small_hours, evening)] == [False, True, True, True]


def test_an_order_key_on_a_time_of_day_puts_a_landing_after_midnight_after_one_before_it():
    specialist, wishes = wished(order=[ordering("arrival_time", reading="land early")])
    (key,) = wishes.keys
    late = candidates.Candidate((leg_at(datetime(2027, 5, 10, 18, 0, tzinfo=UTC), 7 + 3 / 60),), (), ((0,),), 100)  # fmt: skip
    evening = candidates.Candidate((leg_at(datetime(2027, 5, 10, 14, 0, tzinfo=UTC), 7),), (), ((0,),), 100)  # fmt: skip

    assert specialist.key_value(key, evening) < specialist.key_value(key, late)


def test_a_time_of_day_is_shown_as_the_clock_shows_it_and_the_schema_says_the_rule():
    late = leg_at(datetime(2027, 5, 10, 21, 0, tzinfo=UTC), 6 + 47 / 60)
    evening = leg_at(datetime(2027, 5, 10, 14, 0, tzinfo=UTC), 7)
    asked = request(flights(journey("NYC", "LIS", "2027-05-10")))
    schema = flights_module.schema(asked, candidates.splits(1), {(0,): [(late,), (evening,)]})
    arrival = next(f for f in flights_module.journey_fields() if f.name == "arrival_time")

    assert fields_module.show(arrival, arrival.get(late)) == "03:47"
    rule = "times of day run from 04:00 to 03:59 the next morning: a landing at 01:30 is late at night, never early in the morning"  # fmt: skip
    text = schema.text("USD")
    assert f"- arrival_time (level journey; a time of day HH:MM, UTC; ops == != < <= > >= in not_in): the time of day the journey lands; {rule}. Values: 21:00 to 03:47." in text  # fmt: skip
    assert rule in text.split("- departure_time ")[1].split("\n")[0]
    assert rule[0].upper() + rule[1:] in render("translate_flights", vocabulary="", currency="USD", context="", item="", fares="", schema="", wishes="")  # fmt: skip


async def test_a_must_to_land_by_22_removes_the_landing_after_midnight(model, airline, hotels):
    model.translation = translated(hard=[predicate("arrival_time", "<=", "22:00", reading="we must land by 22:00")])  # fmt: skip

    plan = await planned(graph(model, airline, hotels), request(flights(journey("NYC", "LIS", "2026-10-01"))))  # fmt: skip

    assert plan.alternatives and "L1" not in {numbers(a)[0] for a in plan.alternatives}  # L1 lands at 03:00
    assert all(j.segments[-1].arrives.date() == j.segments[0].departs.date() for a in plan.alternatives for j in journeys_of(a))  # fmt: skip


# A wish naming the number of tickets


async def test_a_liking_for_one_ticket_keeps_the_single_ticket_as_a_row_beside_its_cheaper_one_way_tickets(model, airline, hotels):  # fmt: skip
    """WW's one-way offers are on sale on the day out, so its two one-way tickets cost less
    than its return of the same flights; the return is still a row, unmarked, for the liking."""
    airline.sale[("WW", ASKED[0])] = Decimal("0.5")
    one_ticket = predicate("tickets", "==", "1", level="item", reading="everything on one ticket")
    model.translation = translated(soft=[liking("one ticket if possible", "high", one_ticket)])

    await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    lines = model.variables("rank_flights")["lines"].splitlines()
    same = [line for line in lines if "out WWN1 NYC 06:00" in line and "back WWN1 LIS 06:00" in line]
    single, two = sorted(same, key=lambda line: "2 tickets" in line)
    assert ", one ticket" in single and "2 tickets" not in single and single.endswith("| breaks: nothing")  # fmt: skip
    assert ", one ticket" not in two and two.endswith("| breaks: everything on one ticket")
    assert " BASIC 1,080.00, one ticket" in single and " BASIC 900.00, 2 tickets" in two


async def test_with_no_wish_naming_the_tickets_the_same_flights_are_one_row(model, airline, hotels):
    airline.sale[("WW", ASKED[0])] = Decimal("0.5")

    await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    lines = model.variables("rank_flights")["lines"].splitlines()
    assert len(lines) == 16
    (same,) = [line for line in lines if "out WWN1 NYC 06:00" in line and "back WWN1 LIS 06:00" in line]
    assert ", one ticket" not in same.split(" | ")[-2]  # the cheaper one-way tickets alone


# An order key on the shortest change


def changing(day: int, wait: int):
    """A journey from JFK to LIS through HUB on 10 May and the days after, changing in `wait` minutes."""  # fmt: skip
    departs = datetime(2027, 5, 10 + day, 8, tzinfo=UTC)
    onward = departs + timedelta(hours=2, minutes=wait)
    return Itinerary(
        segments=[
            FlightSegment(carrier="WW", number="1", origin="JFK", destination="HUB", departs=departs, arrives=departs + timedelta(hours=2)),  # fmt: skip
            FlightSegment(carrier="WW", number="2", origin="HUB", destination="LIS", departs=onward, arrives=onward + timedelta(hours=2)),  # fmt: skip
        ]
    )


def test_an_order_key_on_the_shortest_change_over_every_journey_takes_the_shortest():
    nonstop = itinerary("WW", "3", "LIS", "JFK", datetime(2027, 5, 17, 8, tzinfo=UTC), 7)
    two_tight = candidates.Candidate(candidates.legs_of(flight_offer("A", "WW", "BASIC", 500, changing(0, 60), changing(7, 60)), (0, 1)), (), ((0, 1),), 50_000)  # fmt: skip
    one_easy = candidates.Candidate(candidates.legs_of(flight_offer("B", "WW", "BASIC", 500, changing(0, 90), nonstop), (0, 1)), (), ((0, 1),), 50_000)  # fmt: skip
    specialist = flights_module.Flights(request())
    field = next(f for f in flights_module.journey_fields() if f.name == "shortest_layover_minutes")
    key = flights_module.OrderKey(field, "higher", None, "the longer the change the better")

    assert (specialist.key_value(key, two_tight), specialist.key_value(key, one_easy)) == (60, 90)


# More than five journeys


async def test_an_item_of_six_journeys_is_covered_in_the_two_plain_ways_and_the_note_says_so(model, airline, hotels):  # fmt: skip
    start = date(2026, 10, 1)
    loop = [("NYC", "MAD"), ("MAD", "LIS"), ("LIS", "LON"), ("LON", "NYC")]
    six = request(flights(*[journey(*loop[n % 4], str(start + timedelta(days=2 * n))) for n in range(6)]))  # fmt: skip

    assert flights_module.searches(six) == 7  # one a journey, and one of all six
    plan = await planned(graph(model, airline, hotels), six)

    assert len(airline.searches) == 6 and len(airline.return_searches) == 1
    assert {len(a.offered.tickets) for a in plan.alternatives} <= {1, 6}
    assert "The item's 6 journeys are covered in two ways only, one ticket for every journey or a one-way ticket for each, since the ways of dividing more than 5 journeys into tickets grow past any use." in plan.note  # fmt: skip
