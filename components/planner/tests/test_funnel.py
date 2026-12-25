"""Unit tests for the code between the two model steps on flights (`funnel.py`): the hard
filter, the lining up of the journeys, the bound on candidates, the price check, the rows,
the fork and the cut, and code's order; through the graph, on the fake airline and a scripted
model (`conftest.py`). A round trip on its dates is 16 rows (4 flights out by 4 back), each
with 4 fares.
"""

import math
import re
from datetime import date, timedelta
from decimal import Decimal

import pytest
from conftest import (
    D1,
    D2,
    D3,
    EVERYTHING,
    ROUND_TRIP,
    THREE,
    flights,
    graph,
    holding,
    journey,
    journeys_of,
    liking,
    line_of,
    numbers,
    ordering,
    planned,
    predicate,
    ranked,
    request,
    rows_in,
    tickets_of,
    totals,
    translated,
)

from planner import candidates, notes
from planner.notes import NOT_TRANSLATED
from planner.prompts import render
from planner.ranking import LOW_MARKS_LABEL


# The hard filter


async def test_a_hard_predicate_on_a_journey_field_removes_every_candidate_breaking_it(
    model, airline, hotels
):
    model.translation = translated(hard=[predicate("stops", "==", "0", reading="nonstop")])

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert len(plan.alternatives) == 9 and not any("1C" in numbers(a) for a in plan.alternatives)
    assert model.variables("rank_flights")["hard"] == "nonstop (every journey stops == 0)"
    # the must was met; the note says only that no row was ranked
    assert "set aside" not in plan.note


async def test_a_hard_predicate_on_one_journey_tests_that_journey_alone(model, airline, hotels):
    model.translation = translated(hard=[predicate("airline", "==", "LC", journey=2)])

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert {numbers(a)[1] for a in plan.alternatives} == {"1L"}
    assert {numbers(a)[0] for a in plan.alternatives} == {"1N", "2N", "1C", "1L"}


async def test_a_hard_predicate_on_an_item_field_removes_every_candidate_breaking_it(
    model, airline, hotels
):
    model.translation = translated(hard=[predicate("tickets", "==", "1", level="item")])

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert {tickets_of(a) for a in plan.alternatives} == {1}
    assert {numbers(a) for a in plan.alternatives} == {
        (o, b) for o in ("1N", "2N", "1C") for b in ("1N", "2N", "1C")
    } | {("1L", "1L")}


async def test_a_hard_predicate_leaving_nothing_is_set_aside_and_said_in_the_note(
    model, airline, hotels
):
    model.translation = translated(
        hard=[
            predicate(
                "day", "==", "2026-09-01", journey=1, reading="out on the first of September"
            ),
            predicate("total", "<", "1", level="item", reading="almost free"),
            predicate("stops", "==", "0", reading="nonstop"),
        ]
    )

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert len(plan.alternatives) == 9  # the nonstop must applied, the other two set aside
    first = "out on the first of September (journey 1 day == 2026-09-01)"
    assert notes.set_aside("choice of flights", first, True) in plan.note
    assert "almost free (total < 1.00)" in plan.note
    assert model.variables("rank_flights")["set_aside"].count("(") == 2


async def test_a_must_written_twice_and_set_aside_is_said_once_in_the_note(model, airline, hotels):
    free = predicate("total", "<", "1", level="item", reading="almost free")
    model.translation = translated(hard=[free, free])
    model.rank = lambda lines: [ranked("R01")]

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert model.variables("rank_flights")["set_aside"].count("almost free") == 2
    assert plan.note == (
        "This firm requirement was set aside: almost free (total < 1.00). Firm requirements are "
        "applied one after another, and no choice of flights still open at its turn met it."
    )


async def test_predicates_dropped_as_invalid_are_counted_in_the_note(model, airline, hotels):
    model.translation = translated(
        hard=[predicate("seats", "==", "2"), predicate("stops", "==", "none")],
        order=[ordering("airline")],
    )

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert len(plan.alternatives) == 16  # nothing filtered
    assert (
        "3 of the filters, orderings, and terms said not to matter, as written from the wishes, "
        "did not fit the offers' fields or the terms open to dismissal and were dropped."
    ) in plan.note


async def test_a_term_said_not_to_matter_outside_the_vocabulary_is_counted_with_the_others_dropped(
    model, airline, hotels
):
    model.translation = translated(does_not_matter=["the weather", "day"])

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert (
        "1 of the filters, orderings, and terms said not to matter, as written from the wishes, "
        "did not fit the offers' fields or the terms open to dismissal and was dropped."
    ) in plan.note
    assert model.variables("rank_flights")["dismissed"] == "day"


async def test_an_answer_with_a_soft_requirement_of_an_unknown_importance_is_no_translation(
    model, airline, hotels
):
    model.translation = {  # the model's answer as written, read through the answer's class
        "hard": [{"level": "journey", "journey": None, "field": "stops", "op": "==",
                  "values": ["0"], "reading": "nonstop"}],
        "soft": [{"text": "nonstop if we can", "importance": "urgent", "predicate": None}],
        "order": [],
        "does_not_matter": [],
    }  # fmt: skip
    model.rank = lambda lines: [ranked("R01")]

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    # Not read as normal, and the rest of the answer not kept: no filter, no liking.
    assert len(plan.alternatives) == 16
    assert model.variables("rank_flights")["soft"] == "- none stated"
    assert NOT_TRANSLATED in plan.note


# Every candidate lines up


async def test_a_journey_departs_three_hours_or_more_after_the_one_before_it_lands(
    model, airline, hotels
):
    """On one day: 1N lands at 13:00, and of the flights onward only 1L, at 20:00, departs three
    hours or more later; 2N lands at 20:00 and 1C at 19:00, too late for any."""
    same_day = flights(journey("NYC", "BOS", "2026-10-01"), journey("BOS", "LIS", "2026-10-01"))

    plan = await planned(graph(model, airline, hotels), request(same_day))

    assert plan.alternatives
    assert {numbers(a) for a in plan.alternatives} == {("1N", "1L")}
    for alternative in plan.alternatives:
        first, second = journeys_of(alternative)
        assert second.segments[0].departs - first.segments[-1].arrives >= timedelta(hours=3)


async def test_journeys_lining_up_with_less_than_three_hours_between_them_make_no_plan_and_say_why(
    model, airline, hotels
):
    # lands 20:00; departs 22:00
    airline.slots = [("2N", "WW", 0, 14, 6, 640), ("1M", "WW", 0, 22, 1, 300)]
    same_day = flights(journey("NYC", "BOS", "2026-10-01"), journey("BOS", "LIS", "2026-10-01"))

    plan = await planned(graph(model, airline, hotels), request(same_day))

    assert plan.alternatives == []
    assert plan.unavailable_reason == (
        "No choice of flights lines up: no flight found departs three hours or more after the "
        "one before it lands."
    )


# The bound on candidates


async def test_above_the_most_candidates_the_one_way_tickets_are_reduced_first_and_the_note_says_so(
    model, airline, hotels, monkeypatch
):
    """Three journeys on their days: 8 one-way tickets a journey, 20 tickets of each pair of
    journeys, and 56 of all three make 1,048 candidates."""
    monkeypatch.setattr(candidates, "MOST_CANDIDATES", 200)

    plan = await planned(graph(model, airline, hotels), request(THREE))

    assert plan.alternatives
    assert (
        "The offers found make 1,048 candidates, more than the 200 built for one item, "
        "so code kept the best one-way tickets of each journey by code's order, as many as fit."
    ) in plan.note


async def test_where_one_one_way_ticket_a_journey_still_makes_too_many_the_tickets_of_the_groups_are_reduced_too(
    model, airline, hotels, monkeypatch
):
    monkeypatch.setattr(candidates, "MOST_CANDIDATES", 100)  # 117 with one one-way ticket a journey

    plan = await planned(graph(model, airline, hotels), request(THREE))

    assert plan.alternatives
    assert (
        "The offers found make 1,048 candidates, more than the 100 built for one item, "
        "so code kept the best one-way ticket of each journey by code's order, "
        "then the best tickets of each group of journeys, as many as fit."
    ) in plan.note


async def test_a_must_on_the_whole_choice_is_told_of_the_choices_built_where_the_bound_left_some_out(
    model, airline, hotels, monkeypatch
):
    """A must on one journey is tested on every offer found, before the bound; one on the whole
    choice, such as its total, on the candidates built from the offers kept."""
    monkeypatch.setattr(candidates, "MOST_CANDIDATES", 200)
    model.translation = translated(
        hard=[
            predicate("stops", ">=", "3", reading="three stops"),
            predicate("total", "<", "1", level="item", reading="almost free"),
        ]
    )

    plan = await planned(graph(model, airline, hotels), request(THREE))

    assert "more than the 200 built for one item" in plan.note
    for must, of_every in (
        ("three stops (every journey stops >= 3)", True),
        ("almost free (total < 1.00)", False),
    ):
        assert notes.set_aside("choice of flights", must, of_every) in plan.note


async def test_where_the_one_way_tickets_kept_under_the_bound_never_line_up_the_plan_says_why(
    model, airline, hotels, monkeypatch
):
    """Out and back on one day, with no return sold: the best one-way tickets by code's order
    (1L, then 1C, then 2N each way) land too late for any flight back, and 1N out, the only
    flight to line up, comes fourth. A bound of no candidate keeps the first three."""
    monkeypatch.setattr(candidates, "MOST_CANDIDATES", 0)
    airline.unsold = {(("NYC", "LIS"), ("LIS", "NYC"))}
    same_day = flights(journey("NYC", "LIS", "2026-10-01"), journey("LIS", "NYC", "2026-10-01"))

    plan = await planned(graph(model, airline, hotels), request(same_day))

    assert plan.alternatives == []
    assert plan.unavailable_reason == (
        "No choice of flights among those compared lines up: no flight in them departs three "
        "hours or more after the one before it lands. Not every choice of flights was compared, "
        "so another may line up."
    )


# The price check, as the plan shows it


ASKED = (date(2026, 10, 1), date(2026, 10, 4))


async def test_one_return_ticket_cheaper_than_its_one_way_tickets_is_the_plans_flights(
    model, airline, hotels
):
    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    cheapest, fare = holding(plan, "cheapest")
    # 0.9 of 800
    assert numbers(cheapest) == ("1C", "1C") and fare.total.amount == Decimal("720.00")
    (ticket,) = fare.tickets  # one ticket covering both journeys, with its one offer
    assert ticket.journeys == [1, 2] and ticket.offer.offer_id.startswith("R-")
    assert (
        ticket.offer.price.amount == Decimal("720.00")
        and ticket.fare_conditions == "exchange for 150, no refund"
    )
    # 1C changes planes both ways
    assert [len(j.segments) for j in cheapest.offered.journeys] == [2, 2]


async def test_two_one_way_tickets_of_two_airlines_each_carry_their_own_offer(
    model, airline, hotels
):
    model.translation = translated(
        hard=[
            predicate("airline", "==", "WW", journey=1),
            predicate("airline", "==", "LC", journey=2),
        ]
    )

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert plan.alternatives and {tickets_of(a) for a in plan.alternatives} == {2}
    for fare in (f for a in plan.alternatives for f in a.fares):
        out, back = fare.tickets
        assert (out.journeys, back.journeys) == ([1], [2])
        assert out.offer.offer_id != back.offer.offer_id
        assert fare.total.amount == out.offer.price.amount + back.offer.price.amount


async def test_a_return_ticket_with_a_one_way_ticket_between_its_journeys_is_the_plans_flights(
    model, airline, hotels
):
    """WW's one-way tickets are on sale on the day of the second journey: its return covering
    the first and the third journey (0.9 of 800) and its one-way ticket between (half of
    400) make 920, below one ticket of three journeys (1,080) and below three one-way tickets
    (1,000)."""
    airline.sale[("WW", D2)] = Decimal("0.5")
    model.translation = translated(hard=[predicate("airline", "==", "WW")])

    plan = await planned(graph(model, airline, hotels), request(THREE))

    cheapest, fare = holding(plan, "cheapest")
    assert numbers(cheapest) == ("1C", "1C", "1C")
    around, between = fare.tickets
    assert (around.journeys, between.journeys) == ([1, 3], [2])
    assert around.offer.offer_id.startswith("R-") and around.offer.price.amount == Decimal("720.00")
    origins = [j.segments[0].origin for j in cheapest.offered.journeys]
    assert origins == ["NYC", "MAD", "LIS"]  # the return from NYC and LIS, the one-way from MAD
    assert between.offer.price.amount == Decimal("200.00")
    assert fare.total.amount == Decimal("920.00")


async def test_two_returns_one_inside_the_other_are_the_plans_flights(model, airline, hotels):
    """A return with a week away costs 0.8 of its one-way prices, and every other ticket of
    several journeys their sum: a round trip from New York with a round trip to Madrid inside
    it. At an equal price, the nested returns (two tickets) win over the outer return with two
    one-way tickets inside (three)."""
    four = flights(
        journey("NYC", "LIS", "2026-10-01"),
        journey("LIS", "MAD", "2026-10-03"),
        journey("MAD", "LIS", "2026-10-05"),
        journey("LIS", "NYC", "2026-10-09"),
    )
    airline.return_factor = lambda airline_, days: (
        Decimal("0.8") if len(days) == 2 and (days[-1] - days[0]).days >= 7 else Decimal(1)
    )
    model.translation = translated(hard=[predicate("airline", "==", "WW")])

    plan = await planned(graph(model, airline, hotels), request(four))

    cheapest, fare = holding(plan, "cheapest")
    assert numbers(cheapest) == ("1C",) * 4
    outer, inner = fare.tickets
    assert (outer.journeys, inner.journeys) == ([1, 4], [2, 3])
    assert outer.offer.price.amount == Decimal("640.00") and inner.offer.price.amount == Decimal(
        "800.00"
    )
    landing = [cheapest.offered.journeys[n - 1].segments[-1].destination for n in inner.journeys]
    assert landing == ["MAD", "LIS"]
    assert fare.total.amount == Decimal("1440.00")


@pytest.mark.parametrize("first", ["one ticket", "one-way tickets"])
async def test_at_an_equal_price_the_single_ticket_is_kept(
    model, airline, hotels, monkeypatch, first
):
    """Whichever way of buying is built, and so checked, first."""
    if first == "one-way tickets":
        every_way = candidates.splits
        monkeypatch.setattr(candidates, "splits", lambda journeys: every_way(journeys)[::-1])
    model.translation = translated(hard=[predicate("airline", "==", "LC")])

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    (lc,) = plan.alternatives  # LC's return costs exactly its two one-way tickets
    assert tickets_of(lc) == 1 and totals([lc]) == [Decimal("900.00")]


async def test_on_a_sale_day_the_one_way_tickets_win_over_the_return(model, airline, hotels):
    for day in ASKED:
        airline.sale[("WW", day)] = Decimal("0.5")
    model.translation = translated(hard=[predicate("airline", "==", "WW")])

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert {tickets_of(a) for a in plan.alternatives} == {2}
    _, fare = holding(plan, "cheapest")
    assert fare.total.amount == Decimal("400.00")  # half of 400 each way, below 720


async def test_a_firm_single_ticket_keeps_a_return_dearer_than_its_own_one_way_tickets(
    model, airline, hotels
):
    # The hard filter on the candidates comes before the price check, so a single ticket wanted
    # as a must is never lost to its own cheaper one-way tickets.
    for day in ASKED:
        airline.sale[("WW", day)] = Decimal("0.5")
    model.translation = translated(
        hard=[predicate("tickets", "==", "1", level="item", reading="a single ticket")]
    )

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert {tickets_of(a) for a in plan.alternatives} == {1}
    by_flights = {numbers(a): a for a in plan.alternatives}
    assert set(by_flights) == {(o, b) for o in ("1N", "2N", "1C") for b in ("1N", "2N", "1C")} | {
        ("1L", "1L")
    }
    # WW's return, above its 400 on sale
    assert totals([by_flights[("1C", "1C")]]) == [Decimal("720.00")]
    assert "set aside" not in plan.note  # the must was met


async def test_two_tickets_at_most_keep_the_cheapest_way_of_buying_in_two_tickets(
    model, airline, hotels
):
    """WW's one-way tickets on sale every day: three of them are cheapest, so a must of two
    tickets at most keeps WW's return with a one-way ticket instead, still below its ticket of
    three journeys."""
    for day in (D1, D2, D3):
        airline.sale[("WW", day)] = Decimal("0.5")
    model.translation = translated(
        hard=[predicate("tickets", "<=", "2", level="item", reading="two tickets at most")]
    )

    plan = await planned(graph(model, airline, hotels), request(THREE))

    assert plan.alternatives and {tickets_of(a) for a in plan.alternatives} == {1, 2}
    ww = next(
        a
        for a in plan.alternatives
        if numbers(a) == ("1C", "1C", "1C") and totals([a])[0] < Decimal("1000")
    )
    assert tickets_of(ww) == 2 and totals([ww]) == [Decimal("920.00")]  # 0.9 of 800, and 200
    assert "set aside" not in (plan.note or "")  # the must was met


# A wish naming the number of tickets


async def test_a_liking_for_one_ticket_keeps_the_single_ticket_as_a_row_beside_its_cheaper_one_way_tickets(
    model, airline, hotels
):
    """WW's one-way offers are on sale on the day out, so its two one-way tickets cost less
    than its return of the same flights; the return is still a row, unmarked, for the liking."""
    airline.sale[("WW", ASKED[0])] = Decimal("0.5")
    one_ticket = predicate("tickets", "==", "1", level="item", reading="everything on one ticket")
    model.translation = translated(soft=[liking("one ticket if possible", "high", one_ticket)])

    await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    lines = model.variables("rank_flights")["lines"].splitlines()
    same = [
        line for line in lines if "out WW1N NYC 06:00" in line and "back WW1N LIS 06:00" in line
    ]
    single, two = sorted(same, key=lambda line: "2 tickets" in line)
    assert (
        ", one ticket" in single
        and "2 tickets" not in single
        and single.endswith("| breaks: nothing")
    )
    assert ", one ticket" not in two and two.endswith("| breaks: everything on one ticket")
    assert " BASIC 1,080.00, one ticket" in single and " BASIC 900.00, 2 tickets" in two


async def test_an_order_key_on_the_tickets_makes_the_same_flights_on_each_number_of_tickets_a_row(
    model, airline, hotels
):
    airline.sale[("WW", ASKED[0])] = Decimal("0.5")
    model.translation = translated(order=[ordering("tickets", reading="fewer tickets")])

    await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    lines = model.variables("rank_flights")["lines"].splitlines()
    same = [
        line for line in lines if "out WW1N NYC 06:00" in line and "back WW1N LIS 06:00" in line
    ]
    # in the parties' order: the single ticket first
    single, two = same
    assert " BASIC 1,080.00, one ticket" in single and "2 tickets" not in single
    assert " BASIC 900.00, 2 tickets" in two and ", one ticket" not in two


async def test_with_no_wish_naming_the_tickets_the_same_flights_are_one_row(model, airline, hotels):
    airline.sale[("WW", ASKED[0])] = Decimal("0.5")

    await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    lines = model.variables("rank_flights")["lines"].splitlines()
    assert len(lines) == 16
    (same,) = [
        line for line in lines if "out WW1N NYC 06:00" in line and "back WW1N LIS 06:00" in line
    ]
    assert ", one ticket" not in same.split(" | ")[-2]  # the cheaper one-way tickets alone


# The fork, and the cut above it


UNBEATEN = (
    "beaten by no other choice on price, travel time, stops, early or late hours, days, "
    "nights and flexibility together"
)


UNBEATEN_WITH_A_LIKING = (
    "beaten by no other choice on price, travel time, stops, early or late hours, days, nights, "
    "flexibility and how far each soft requirement is missed together"
)


BEST_FIRST = "the best on each of these first, then the most balanced"


async def test_at_the_limit_every_row_is_ranked_and_one_more_starts_the_cut(model, airline, hotels):
    """1N out, at 06:00, breaks the liking. Each row of it with another flight back is beaten
    by the row of the same flights the other way round, alike but for the liking; 1N both
    ways is beaten by no other, every cheaper pair of nonstop flights landing at 03:00."""
    model.translation = translated(
        soft=[
            liking(
                "not early out",
                "high",
                predicate("departure_time", ">=", "07:00", journey=1, reading="not early out"),
            )
        ]
    )

    every = await planned(graph(model, airline, hotels, rank_rows=16), request(ROUND_TRIP))
    at_the_limit = model.variables("rank_flights")
    model.asked.clear()
    plan = await planned(
        graph(model, airline, hotels, rank_rows=15), request(ROUND_TRIP, event_id="req-2"), "[1,2]"
    )
    one_more = model.variables("rank_flights")

    unbeaten = UNBEATEN_WITH_A_LIKING
    assert (at_the_limit["count"], at_the_limit["cut"]) == (16, "none")
    assert "beaten by no other" not in (every.note or "")
    assert (one_more["open"], one_more["count"]) == (16, 13)
    assert one_more["cut"] == f"none; instead, code kept the 13 choices of flights {unbeaten}"
    assert (
        f"Of 16 choices of flights open, code kept the 13 {unbeaten}, for the model to rank."
        in plan.note
    )
    (early,) = [line for line in one_more["lines"].splitlines() if " out WW1N " in line]
    assert " back WW1N " in early and early.endswith("| breaks: not early out")


@pytest.mark.parametrize("importance", ["high", "normal", "low"])
async def test_a_soft_requirement_of_any_importance_removes_no_row_and_marks_the_rows_breaking_it(
    model, airline, hotels, importance
):
    model.translation = translated(
        soft=[
            liking(
                "a nonstop would be nice",
                importance,
                predicate("stops", "==", "0", reading="nonstop"),
            )
        ]
    )

    plan = await planned(graph(model, airline, hotels, rank_rows=12), request(ROUND_TRIP))

    asked = model.variables("rank_flights")
    unbeaten = UNBEATEN_WITH_A_LIKING
    assert asked["count"] == 12
    assert "applied" not in asked  # no soft predicate removes a choice, so none is told
    assert (
        asked["cut"]
        == f"none; instead, code kept 12 of the 16 choices of flights {unbeaten}: {BEST_FIRST}"
    )
    assert (
        f"Of 16 choices of flights open, 16 were {unbeaten}; "
        f"code kept 12 of them for the model to rank: {BEST_FIRST}."
    ) in plan.note
    lines = asked["lines"].splitlines()
    missed = (
        f"| breaks: nothing | {LOW_MARKS_LABEL}nonstop"
        if importance == "low"
        else "| breaks: nonstop"
    )
    assert all(line.endswith("| breaks: nothing") for line in lines if "1C+" not in line)
    assert all(line.endswith(missed) for line in lines if "1C+" in line)
    # the cheapest, with a stop each way
    assert any(" out WW1C+" in line and " back WW1C+" in line for line in lines)


async def test_an_order_key_repeating_no_concern_is_named_in_the_cut_as_the_parties_own_ordering(
    model, airline, hotels
):
    """The lowest total repeats the price and adds no concern. The earliest departure out is a
    concern of its own: of two rows of the same flights the other way round, alike on every
    other concern, the row departing earlier beats the other, so 10 rows of 16 are kept."""
    model.translation = translated(
        order=[
            ordering("departure_time", journey=1, reading="out as early as possible"),
            ordering("total", reading="the cheaper the better"),
        ]
    )

    plan = await planned(graph(model, airline, hotels, rank_rows=12), request(ROUND_TRIP))

    asked = model.variables("rank_flights")
    unbeaten = (
        "beaten by no other choice on price, travel time, stops, early or late hours, days, "
        "nights, flexibility and the parties' own ordering together"
    )
    assert asked["cut"] == f"none; instead, code kept the 10 choices of flights {unbeaten}"
    assert (
        f"Of 16 choices of flights open, code kept the 10 {unbeaten}, for the model to rank."
        in plan.note
    )


async def test_two_soft_requirements_are_named_once_in_the_cut(model, airline, hotels):
    nonstop = liking(
        "a nonstop would be nice", "normal", predicate("stops", "==", "0", reading="nonstop")
    )
    not_early = liking(
        "not early out",
        "high",
        predicate("departure_time", ">=", "07:00", journey=1, reading="not early out"),
    )
    model.translation = translated(soft=[nonstop, not_early])

    plan = await planned(graph(model, airline, hotels, rank_rows=15), request(ROUND_TRIP))

    asked = model.variables("rank_flights")
    assert (
        asked["cut"]
        == f"none; instead, code kept the 13 choices of flights {UNBEATEN_WITH_A_LIKING}"
    )
    assert (
        f"Of 16 choices of flights open, code kept the 13 {UNBEATEN_WITH_A_LIKING}, "
        "for the model to rank."
    ) in plan.note


@pytest.mark.parametrize("limit", [1, 60])
async def test_any_whole_number_of_rows_of_at_least_one_is_a_limit(model, airline, hotels, limit):
    plan = await planned(graph(model, airline, hotels, rank_rows=limit), request(ROUND_TRIP))

    assert len(plan.alternatives) == 16
    if limit == 1:
        assert model.prompts() == ["translate_flights"]  # one row: nothing to rank
        # with no ranking asked, the note does not say that one is
        assert (
            f"Of 16 choices of flights open, 16 were {UNBEATEN}; code kept 1 of them: {BEST_FIRST}."
        ) in plan.note
        assert "for the model to rank" not in plan.note


# Code's order: the parties' keys, then the general value


def cents_on(line: str) -> list[int]:
    """The totals of a ranking request's line, in cents."""
    return [
        int(amount.replace(",", "").replace(".", ""))
        for amount in re.findall(r" ([\d,]+\.\d\d)", line.split(" | ")[-2])
    ]


async def test_with_a_key_the_rows_are_listed_in_the_parties_order_and_the_codes_follow_it(
    model, airline, hotels
):
    model.translation = translated(order=[ordering("total", reading="the cheaper the better")])
    model.rank = lambda lines: [ranked("R01")]

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    asked = model.variables("rank_flights")
    assert rows_in(asked["lines"]) == [f"R{n:02d}" for n in range(1, 17)]
    lowest = [min(cents_on(line)) for line in asked["lines"].splitlines()]
    bands = [math.floor(math.log(t / lowest[0]) / math.log(1.02) + 1e-9) for t in lowest]
    assert lowest[0] == min(lowest) and bands == sorted(bands)  # the lowest total first, in bands
    assert "out WW1C+WW91C NYC 08:00" in line_of(
        asked["lines"], "R01"
    ) and "back WW1C+WW91C LIS 08:00" in line_of(asked["lines"], "R01")
    assert numbers(plan.alternatives[0]) == ("1C", "1C")  # R01 as listed
    assert asked["own_order"] == "by total, lower first (in bands of 2 percent)"
    assert (asked["listed_by"], asked["compared"]) == ("", "total")
    assert asked["own_order"] in render("rank_flights", **asked)


async def test_the_parties_keys_order_the_rows_listed_and_the_rows_after_the_ranked(
    model, airline, hotels
):
    model.translation = translated(order=[ordering("total_travel_minutes")])

    plan = await planned(graph(model, airline, hotels, rank_rows=4), request(ROUND_TRIP))

    shown = model.variables("rank_flights")["lines"]
    assert len(rows_in(shown)) == 4
    assert " out WW2N " in line_of(shown, "R01") and " back WW2N " in line_of(shown, "R01")
    # 22 hours: kept for its price, last by the key
    assert " out WW1C+" in line_of(shown, "R04") and " back WW1C+" in line_of(shown, "R04")
    first = plan.alternatives[0]
    assert numbers(first) == ("2N", "2N")  # 12 hours, the least


async def test_with_every_term_dismissed_code_orders_the_rows_by_price(model, airline, hotels):
    model.translation = translated(does_not_matter=EVERYTHING)

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert totals(plan.alternatives) == sorted(totals(plan.alternatives))


# The time spent


async def test_code_between_the_model_steps_runs_off_the_event_loop(
    model, airline, hotels, monkeypatch
):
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
