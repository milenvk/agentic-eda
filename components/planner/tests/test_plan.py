"""Unit tests for the rank node and the plan of a flights item (`graph.py`, `notes.py`): the
ranking read, the bases, the places filled for variety, the note when a model call fails, and
an offer looked up by its group and its id; through the graph, on the fake airline and a
scripted model (`conftest.py`).
"""

import re
import threading
from string import Formatter
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest
from conftest import (
    EVERYTHING,
    ROUND_TRIP,
    SLOTS,
    THREE,
    FakeAirline,
    bases_of,
    days,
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
    stay,
    tickets_of,
    totals,
    translated,
    usd,
    variants_on,
)

from planner import graph as graph_module
from planner import notes
from planner import plan as planner_plan
from planner.notes import NOT_RANKED, NOT_TRANSLATED, RATIONALE
from planner.ranking import GIVES_UP_AT_MOST, Ranked
from planner.state import Bought, RowFare, RowFares
from travel_agency.events.planning import Stay, StayFare

# The ranking, and the plan


async def test_the_plan_holds_the_ranked_rows_in_the_models_order_and_fare_then_the_others_in_codes_order(
    model, airline, hotels
):
    model.translation = translated(does_not_matter=EVERYTHING)
    model.rank = lambda lines: [
        ranked("R16", "FLEX", "nothing"),
        ranked("R06", "BASIC out, FLEX back", "a stop each way"),
    ]

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    first, second, *others = plan.alternatives
    # FLEX, one ticket
    assert numbers(first) == ("1L", "1L") and totals([first]) == [Decimal("1200.00")]
    assert first.label == "Put first for the wishes"
    assert (
        first.rationale
        == "Ranked 1 of 16 by the model for the parties' wishes. It gives up: nothing."
    )
    assert numbers(second) == ("1C", "1C") and tickets_of(second) == 2  # mixed fares: two tickets
    assert second.rationale.endswith("It gives up: a stop each way.")
    in_order = [a for a in others if not a.fares[0].bases]
    assert totals(in_order) == sorted(totals(in_order))  # code's order: here the price alone
    # the second row ranked holds the cheapest, here also the best value, in another fare,
    # right after the ranked fare
    assert [first.fares[1].bases, second.fares[1].bases] == [[], ["cheapest", "best value"]]
    # one alternative a row: no row is in the plan twice
    assert len(plan.alternatives) == 16


async def test_the_cheapest_the_fastest_and_the_best_value_are_always_in_the_plan_with_their_bases(
    model, airline, hotels
):
    model.rank = lambda lines: [ranked(code) for code in rows_in(lines)[:3]]

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    by_basis = {basis: alternative for basis, (alternative, _) in bases_of(plan).items()}
    assert numbers(by_basis["cheapest"]) == ("1C", "1C")
    assert numbers(by_basis["fastest"]) == ("2N", "2N")
    # 1C both ways at 720: its stop and 22 hours of travel cost 520, less than any other's
    assert numbers(by_basis["best value"]) == ("1C", "1C")
    assert bases_of(plan)["best value"][1].bases == ["cheapest", "best value"]
    assert (
        by_basis["fastest"].rationale
        == "The least time travelling of every choice of flights on the dates asked for."
    )


SLOW_C1 = [*SLOTS[:2], ("1C", "WW", 1, 8, 20, 400), SLOTS[3]]  # 1C takes 20 hours
# true whatever the parties dismissed: a term dismissed costs nothing
BEST_VALUE = (
    "The best price against convenience (travel time, stops and a bad hour, each unless "
    "dismissed by the parties) of every choice of flights on the dates asked for."
)


@pytest.mark.parametrize(
    "dismissed, best",
    [
        ([], ("1L", "1L")),  # 900, and 400 for 14 hours and a bad hour each way
        (["travel_time"], ("1C", "1C")),  # 720, and 80 for a stop each way
        (EVERYTHING, ("1C", "1C")),  # the price alone: the cheapest
    ],
)
async def test_the_best_value_is_the_first_by_price_against_convenience_with_the_terms_dismissed_free(
    model, airline, hotels, dismissed, best
):
    airline.slots = SLOW_C1
    model.translation = translated(does_not_matter=dismissed)

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    alternative, fare = holding(plan, "best value")
    assert numbers(alternative) == best and numbers(holding(plan, "cheapest")[0]) == ("1C", "1C")
    if best == ("1L", "1L"):  # no bar of nonstop journeys
        assert fare.total.amount == Decimal("900.00") and fare.bases == ["best value"]
        assert alternative.label == "Best value"
        assert alternative.rationale == BEST_VALUE


async def test_the_best_value_reads_no_ordering_key_of_the_parties(model, airline, hotels):
    """A key on the departure time frees its journeys from the cost of a bad hour in code's
    order, and 1L both ways would then be the best value (900 and 280 for its hours); the best
    value is taken without it: 2N both ways, 1,044 and 240."""
    airline.slots = [SLOTS[0], ("2N", "WW", 0, 14, 6, 580), SLOW_C1[2], SLOTS[3]]
    model.translation = translated(order=[ordering("departure_time", "higher")])

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert numbers(holding(plan, "best value")[0]) == ("2N", "2N")


async def test_a_fare_holding_several_bases_is_marked_with_each_and_its_alternative_names_each(
    model, airline, hotels
):
    airline.slots = [SLOTS[0], ("2N", "WW", 0, 14, 6, 300)]  # 2N: the cheapest and the fastest
    model.translation = translated(does_not_matter=EVERYTHING)

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    alternative, fare = holding(plan, "cheapest")
    assert fare.bases == ["cheapest", "fastest", "best value"]
    assert alternative.label == "Cheapest, fastest and best value"
    assert alternative.rationale == (
        "The lowest total of every alternative on the dates asked for. "
        "The least time travelling of every choice of flights on the dates asked for. "
        f"{BEST_VALUE}"
    )
    # one fare, one alternative: the three bases take one place
    assert sum(1 for a in plan.alternatives for f in a.fares if f.bases) == 1


async def test_what_a_row_gives_up_is_kept_as_its_rationale_a_figure_and_all(
    model, airline, hotels
):
    model.rank = lambda lines: [
        ranked("R03", "BASIC", "  it costs 120.00 more and lands at 20:00. "),
        ranked("R05", "BASIC", "a stop " * 100),
        ranked("R07", "BASIC", "stop, " * 100),
    ]

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    first, second, third = plan.alternatives[:3]
    assert first.rationale == (
        "Ranked 1 of 16 by the model for the parties' wishes. It gives up: "
        "it costs 120.00 more and lands at 20:00."
    )
    said = second.rationale.split(" It gives up: ", 1)[1]
    assert said.startswith("a stop a stop") and said.endswith("stop...")  # cut at a word
    assert len(said) <= GIVES_UP_AT_MOST + len("...")
    # the punctuation before the cut left out
    assert third.rationale.endswith(" stop, stop...")


async def test_a_ranking_naming_rows_or_fares_never_shown_is_read_for_what_it_names_rightly(
    model, airline, hotels
):
    model.rank = lambda lines: [
        ranked("R99"),
        ranked("R01", "ECONOMY"),
        ranked("R03"),
        ranked("R03", "FLEX"),
        ranked("R05"),
    ]

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    ranked_rows = [a for a in plan.alternatives if a.rationale.startswith("Ranked")]
    assert [numbers(a) for a in ranked_rows] == [("1N", "2N"), ("1C", "1N")]
    assert ranked_rows[0].rationale.startswith("Ranked 1 of 16")


async def test_every_total_is_the_sum_of_its_offers_as_quoted(model, airline, hotels):
    window = flights(
        journey("NYC", "LIS", "2026-10-01", 1, 1), journey("LIS", "NYC", "2026-10-04", 1, 1)
    )

    plan = await planned(graph(model, airline, hotels), request(window))

    for fare in (f for a in plan.alternatives for f in a.fares):
        quoted = {ticket.offer.offer_id: ticket.offer.price.amount for ticket in fare.tickets}
        assert fare.total.amount == sum(quoted.values())
        assert len(fare.tickets) == len(quoted)


async def test_every_alternatives_journeys_are_in_time_order_three_hours_apart_and_its_total_is_its_tickets(
    model, airline, hotels
):
    """The Planner's own rules on a plan: neither is the shared contract's."""
    window = flights(
        journey("NYC", "BOS", "2026-10-01", 1, 1),
        journey("BOS", "LIS", "2026-10-01", 1, 1),
        journey("LIS", "NYC", "2026-10-02", 1, 0),
    )

    plan = await planned(graph(model, airline, hotels), request(window))

    assert len(plan.alternatives) > 10
    for alternative in plan.alternatives:
        flown = journeys_of(alternative)
        assert [j.journey for j in flown] == [1, 2, 3]
        assert all(
            later.segments[0].departs - earlier.segments[-1].arrives >= timedelta(hours=3)
            for earlier, later in zip(flown, flown[1:])
        )
        for fare in alternative.fares:
            assert fare.total.amount == sum(t.offer.price.amount for t in fare.tickets)
            assert {t.offer.price.currency for t in fare.tickets} == {fare.total.currency}


# The plan's places after the rows shown, filled for variety


FILLED = (
    "Then, up to the plan's {places} alternatives: "
    "one choice for each departure time of day (in three-hour bands, each journey), airline, "
    "airport and pair of days not yet among those above, these taking turns in that order{fit}, "
    "then the next choices that are not near-copies of one above (the same airlines and days, "
    "every departure within an hour, the price within 2 percent); "
    "each the most balanced of those left on price, convenience and the soft wishes together, "
    "every measure scaled and summed, with no weights."
)


# The fixed opening of the note's sentence on the variety, read from the Planner's own constant:
# the text before its first placeholder.
OPENING = next(Formatter().parse(notes.FILLED))[0]


def numbers_on(line: str) -> tuple[str, ...]:
    """The first flight of each journey of a ranking request's line, as `numbers` gives them."""
    return tuple(re.findall(r" (?:out|back) \w\w(\d\w)", line))


@pytest.mark.parametrize("ranking", ["none", "two rows", "failing"])
async def test_the_fill_follows_the_rows_shown_and_moves_none_of_them_whatever_the_ranking(
    model, airline, hotels, ranking
):
    """Of the 16 rows of a round trip, 4 are shown to the ranking. They hold the plan's first
    four places, the ranked ones first; the 12 others follow, the same with every ranking. The
    rows shown hold every band of departure times, both airlines, and every airport, and no row
    is a near copy of another, so the 12 follow by their balance alone. Two rows of the same
    flights the other way round have the same balance, and the row listed first comes first."""
    # by the general value: 1,240, 1,300, 1,392, 1,436
    in_codes_order = [("1C", "1C"), ("1L", "1L"), ("2N", "2N"), ("1N", "2N")]
    by_balance = [
        ("2N", "1N"),
        ("2N", "1L"),
        ("1L", "2N"),
        ("1C", "2N"),
        ("2N", "1C"),
        ("1N", "1N"),
        ("1N", "1L"),
        ("1L", "1N"),
        ("1N", "1C"),
        ("1C", "1N"),
        ("1C", "1L"),
        ("1L", "1C"),
    ]
    if ranking == "failing":
        model.failing = {"rank_flights"}
    elif ranking == "two rows":
        model.rank = lambda lines: [
            ranked(rows_in(lines)[2], "FLEX", "a dearer fare"),
            ranked(rows_in(lines)[0]),
        ]

    plan = await planned(graph(model, airline, hotels, rank_rows=4), request(ROUND_TRIP))

    lines = model.variables("rank_flights")["lines"].splitlines()
    shown = [numbers_on(line) for line in lines]
    first, filled = plan.alternatives[:4], plan.alternatives[4:16]
    assert len(shown) == 4 and {numbers(a) for a in first} == set(shown)
    if ranking == "two rows":
        assert [numbers(a) for a in first[:2]] == [shown[2], shown[0]]  # in the model's order
        assert totals(first)[0] > totals(first)[2]  # in the fare chosen by the model
        assert [a.rationale.startswith("Ranked") for a in first] == [True, True, False, False]
        assert [numbers(a) for a in first[2:]] == [
            row for row in in_codes_order if row not in (shown[2], shown[0])
        ]
    else:
        assert [numbers(a) for a in first] == in_codes_order
    assert [numbers(a) for a in filled] == by_balance
    assert len(filled) == 12 and not {numbers(a) for a in filled} & set(shown)
    assert FILLED.format(places=64, fit="") in plan.note


async def test_a_value_missing_from_the_plan_is_added_by_its_most_balanced_row_not_its_first_by_day(
    model, airline, hotels
):
    """A journey free to depart a day early, with one row shown: 1C on the day asked for, the
    cheapest. No departure at 14:00 is in the plan, and 2N departs at 14:00 on both days: the
    row added is 2N on the day asked for, the more balanced of the two for its day, and the
    later of the two by day. LC's turn then adds 1L on the day asked for, and the turn of the
    days adds 2N a day early, the most balanced row of that day."""
    a_day_early = flights(journey("NYC", "LIS", "2026-10-01", 1, 0))

    plan = await planned(graph(model, airline, hotels, rank_rows=1), request(a_day_early))

    asked_for, early = date(2026, 10, 1), date(2026, 9, 30)
    assert [(numbers(a)[0], days(a)[0]) for a in plan.alternatives[:4]] == [
        ("1C", asked_for),
        ("2N", asked_for),
        ("1L", asked_for),
        ("2N", early),
    ]


async def test_a_row_added_for_variety_says_so_or_is_a_basis(model, airline, hotels):
    plan = await planned(graph(model, airline, hotels, rank_rows=1), request(ROUND_TRIP))

    shown, *added = plan.alternatives
    assert shown.fares[0].bases == ["cheapest", "best value"] and len(added) == 15
    # a basis keeps its own label and rationale
    assert {basis for a in added for basis in a.fares[0].bases} == {"fastest"}
    for alternative in added:
        (basis,) = alternative.fares[0].bases or ["other"]
        if basis == "other":
            assert (alternative.label, alternative.rationale) == (
                "Another choice of flights",
                "Added so that the plan covers more departure times, airlines, airports and days.",
            )
        else:
            assert (alternative.label, alternative.rationale) == (
                basis.capitalize(),
                RATIONALE[basis],
            )


async def test_the_note_tells_the_fill_only_where_it_added_a_row_and_as_many_as_fit_only_where_a_value_is_left_out(
    model, airline, hotels, monkeypatch
):
    every_row_shown = await planned(
        graph(model, airline, hotels, rank_rows=16), request(ROUND_TRIP)
    )
    filled = await planned(
        graph(model, airline, hotels, rank_rows=4), request(ROUND_TRIP, event_id="req-2"), "[1,2]"
    )
    monkeypatch.setattr(planner_plan, "CAP", 4)
    airline.slots = SLOW_C1  # the best value is 1L both ways, a row not shown
    bases_last = await planned(
        graph(model, airline, hotels, rank_rows=2), request(ROUND_TRIP, event_id="req-3"), "[1,3]"
    )
    airline.slots = list(SLOTS)
    window = flights(
        journey("NYC", "LIS", "2026-10-01", 1, 1), journey("LIS", "NYC", "2026-10-04", 1, 1)
    )
    days_left_out = await planned(
        graph(model, airline, hotels, rank_rows=2), request(window, event_id="req-4"), "[1,4]"
    )
    no_place = await planned(
        graph(model, airline, hotels, rank_rows=4), request(ROUND_TRIP, event_id="req-5"), "[1,5]"
    )

    assert OPENING not in (every_row_shown.note or "")
    assert OPENING in filled.note  # where the sentence is due
    assert FILLED.format(places=64, fit="") in filled.note
    # The two rows shown fly at 08:00 and at 14:00 with WW. The fill has the place left by them
    # and by the best value's row, placed last: LC at 20:00 both ways, so no value is left out.
    # (1C is slow here, so the best value is not the cheapest.)
    assert [(numbers(a), a.label) for a in bases_last.alternatives[3:]] == [
        (("1L", "1L"), "Best value")
    ]
    assert FILLED.format(places=4, fit="") in bases_last.note
    # Over a window, pairs of days are left out
    assert FILLED.format(places=4, fit=", as many as fit") in days_left_out.note
    assert len(days_left_out.alternatives) == 4
    assert OPENING not in no_place.note  # the rows shown and the bases fill the plan
    assert OPENING in days_left_out.note
    # After code's other sentences, and before the ranking's and the plan's
    cut, fill, ranking, size = (
        days_left_out.note.index(words)
        for words in (
            "Of ",
            OPENING,
            NOT_RANKED,
            "The plan holds 4 alternatives,",
        )
    )
    assert cut < fill < ranking < size


# When a model call fails


async def test_no_translation_is_no_filter_and_no_key_and_the_note_says_the_wishes_were_not_weighed(
    model, airline, hotels
):
    model.failing = {"translate_flights"}
    model.translation = translated(hard=[predicate("stops", "==", "0")])  # never read

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert len(plan.alternatives) == 16  # no filter
    assert NOT_TRANSLATED in plan.note and "not weighed" in plan.note
    assert (
        "the model gave no usable answer" in NOT_TRANSLATED
        and "could not be reached" not in NOT_TRANSLATED
    )
    assert "rank_flights" in model.prompts()  # the ranking still reads the wishes


async def test_no_ranking_is_codes_order_and_the_note_says_the_wishes_were_not_weighed(
    model, airline, hotels
):
    model.failing = {"rank_flights"}
    model.translation = translated(does_not_matter=EVERYTHING)

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert totals(plan.alternatives) == sorted(totals(plan.alternatives))
    assert NOT_RANKED in plan.note
    assert (
        "the model gave no usable answer" in NOT_RANKED and "could not be reached" not in NOT_RANKED
    )
    assert "named no row" not in plan.note  # no answer at all: nothing to say of its entries
    assert not any(a.rationale.startswith("Ranked") for a in plan.alternatives)


class FaultOfCode(Exception):
    """A fault in code's own work, never the model's."""


def faulty(*_args, **_kwargs):
    raise FaultOfCode("a fault in code's own work")


async def test_a_fault_in_codes_work_for_the_translation_raises_and_is_never_noted_as_the_models(
    model, airline, hotels, monkeypatch
):
    flights_faulty = replace(graph_module.FLIGHTS, translation_variables=faulty)
    monkeypatch.setattr(graph_module, "FLIGHTS", flights_faulty)

    with pytest.raises(FaultOfCode):
        await planned(graph(model, airline, hotels), request(ROUND_TRIP))
    assert model.prompts() == []


async def test_the_requests_of_both_models_are_prepared_off_the_event_loop(
    model, airline, hotels, monkeypatch
):
    """Over many offers each takes seconds, and the broker's client answers on the loop."""
    ran = {}
    for name in ("FLIGHTS", "STAYS"):
        specialist = getattr(graph_module, name)
        changed = {}
        for part in ("translation_variables", "ranking_variables"):

            def noting(*args, made=getattr(specialist, part), key=(name, part)):
                ran[key] = threading.current_thread()
                return made(*args)

            changed[part] = noting
        monkeypatch.setattr(graph_module, name, replace(specialist, **changed))

    await planned(graph(model, airline, hotels), request(ROUND_TRIP))
    await planned(graph(model, airline, hotels), request(stay()), "[1,2]")

    assert len(ran) == 4 and threading.main_thread() not in ran.values()


async def test_a_fault_in_codes_work_for_the_ranking_raises_and_is_never_noted_as_the_models(
    model, airline, hotels, monkeypatch
):
    monkeypatch.setattr(graph_module, "variant_codes", faulty)

    with pytest.raises(FaultOfCode):
        await planned(graph(model, airline, hotels), request(ROUND_TRIP))
    assert model.prompts() == ["translate_flights"]


@pytest.mark.parametrize(
    "answered, said",
    [
        (lambda lines: [], "The model's ranking named no row."),
        (
            lambda lines: [ranked("R999")],
            (
                "The model's ranking named no row usable: "
                "1 entry of it was dropped, 1 naming a code not shown."
            ),
        ),
        (
            lambda lines: [ranked("R999"), ranked("R98"), ranked("R01", "ECONOMY")],
            (
                "The model's ranking named no row usable: "
                "3 entries of it were dropped, 3 naming a code not shown."
            ),
        ),
    ],
    ids=["empty", "one code never shown", "codes and a fare never shown"],
)
async def test_a_ranking_naming_no_usable_row_is_codes_order_and_the_note_says_so_and_why(
    model, airline, hotels, answered, said
):
    model.translation = translated(does_not_matter=EVERYTHING)
    model.rank = answered

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert totals(plan.alternatives) == sorted(totals(plan.alternatives))
    assert not any(a.rationale.startswith("Ranked") for a in plan.alternatives)
    assert NOT_RANKED in plan.note and said in plan.note


async def test_the_ranking_is_asked_for_the_codes_shown_and_its_choice_read_by_its_code(
    model, airline, hotels
):
    model.rank = lambda lines: [
        Ranked(code="R06b", gives_up="a stop each way"),
        Ranked(code="R06a", gives_up=""),
    ]

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    lines = model.variables("rank_flights")["lines"]
    shown = [code for line in lines.splitlines() for code in variants_on(line).values()]
    answered = model.answers["rank_flights"]
    assert answered.model_json_schema()["$defs"]["Ranked"]["properties"]["code"]["enum"] == shown
    assert len(shown) == 16 * 4 and shown[:4] == ["R01a", "R01b", "R01c", "R01d"]
    assert "R06b BASIC out, FLEX back " in line_of(lines, "R06")
    first = plan.alternatives[0]
    assert numbers(first) == ("1C", "1C") and tickets_of(first) == 2  # R06b: BASIC out, FLEX back
    assert first.rationale.endswith("It gives up: a stop each way.")
    # R06a: the same row again
    assert sum(a.rationale.startswith("Ranked") for a in plan.alternatives) == 1


async def test_a_ranking_naming_a_usable_row_adds_nothing_to_the_note(model, airline, hotels):
    model.translation = translated(does_not_matter=EVERYTHING)
    model.rank = lambda lines: [ranked("R999"), ranked("R01")]

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert plan.alternatives[0].rationale.startswith("Ranked 1 of 16")
    assert plan.note is None


async def test_with_both_model_calls_failing_the_plan_is_in_order_of_the_general_value(
    model, airline, hotels
):
    model.failing = {"translate_flights", "rank_flights"}

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert len(plan.alternatives) == 16
    assert NOT_TRANSLATED in plan.note and NOT_RANKED in plan.note
    first = plan.alternatives[0]  # 720 + 22h x 20 + 2 stops x 40 = 1,240, the lowest general value
    assert numbers(first) == ("1C", "1C")


# A window changes a round trip's plan


async def test_a_round_trip_window_puts_forward_a_cheaper_day(model, airline, hotels):
    """David's journey may move a day either way; a day earlier is 300 cheaper on every flight."""
    on_the_day = await planned(
        graph(model, airline, hotels),
        request(
            flights(journey("LON", "LIS", "2026-10-01"), journey("LIS", "LON", "2026-10-04")),
            event_id="req-0",
        ),
        "[1,0]",
    )
    window = flights(journey("LON", "LIS", "2026-10-01", 1, 1), journey("LIS", "LON", "2026-10-04"))
    airline.savings = {date(2026, 9, 30): 300}

    plan = await planned(graph(model, airline, hotels), request(window))

    other_days = [a for a in plan.alternatives if days(a)[0] != date(2026, 10, 1)]
    assert other_days, "no alternative of another day of the window reaches the plan"
    cheapest_overall = min(totals(plan.alternatives))
    assert cheapest_overall < min(totals(on_the_day.alternatives))
    assert days(next(a for a in plan.alternatives if totals([a])[0] == cheapest_overall))[
        0
    ] == date(2026, 9, 30)
    assert days(plan.alternatives[0])[0] == date(2026, 9, 30)  # first by code's order, unranked


async def test_the_chapter_2_nairobi_window_reaches_the_plan(model, airline, hotels):
    """Chapter 2's own demo: a window of two days each way, 'the price matters, the day less'."""
    window = flights(
        journey("SAO", "NBO", "2027-07-02", 2, 2), journey("NBO", "SAO", "2027-07-09", 2, 2)
    )
    airline.savings = {date(2027, 7, 3): 400}
    model.translation = translated(
        order=[ordering("total", reading="the price matters")], does_not_matter=["day"]
    )

    plan = await planned(graph(model, airline, hotels), request(window, adults=1))

    combinations = {days(a) for a in plan.alternatives}
    assert len(combinations) > 1, "every alternative is on the dates asked for"
    assert days(plan.alternatives[0])[0] == date(2027, 7, 3)  # the cheaper day first
    assert {"cheapest", "fastest", "best value"} <= set(bases_of(plan))
    assert len(plan.alternatives) == 64
    assert "Of 400 choices of flights open, " in plan.note
    assert (
        " beaten by no other choice on price, travel time, stops, early or late hours, "
        "nights and flexibility together"
    ) in plan.note
    assert (
        "The plan holds 64 alternatives, the most a plan holds, of 400 choices of flights open."
        in plan.note
    )


# An offer is looked up by its group and its id


class RouteBlindAirline(FakeAirline):
    """Names a one-way offer by its flight, day, and fare alone, so that one flight name on two
    routes is one id for two offers; the flights from JNB cost 100 more than the others."""

    async def search(self, journey, adults, children):
        offers = await super().search(journey, adults, children)
        extra = Decimal(100) if journey.origin == "JNB" else Decimal(0)
        return [
            offer.model_copy(
                update={
                    "offer_id": offer.offer_id.replace(
                        f"-{journey.origin}{journey.destination}-", "-"
                    ),
                    "price": offer.price.model_copy(update={"amount": offer.price.amount + extra}),
                }
            )
            for offer in offers
        ]


async def test_two_journeys_through_one_hub_give_each_ticket_its_own_journey_and_price(
    model, hotels
):
    """Cape Town to Johannesburg, then on to Bogotá on the same day: 1N is one id on both
    routes, and only 1N out and 1L onward line up, so each ticket must be its own group's offer."""
    airline = RouteBlindAirline()
    through = flights(journey("CPT", "JNB", "2026-10-01"), journey("JNB", "BOG", "2026-10-01"))

    plan = await planned(graph(model, airline, hotels), request(through))

    assert plan.alternatives
    for alternative in plan.alternatives:
        first, onward_flown = alternative.offered.journeys
        assert (first.segments[0].origin, onward_flown.segments[0].origin) == ("CPT", "JNB")
        assert (first.segments[0].number, onward_flown.segments[0].number) == ("1N", "1L")
        for fare in alternative.fares:
            out, onward = fare.tickets
            assert (out.journeys, onward.journeys) == ([1], [2])
            assert fare.total.amount == out.offer.price.amount + onward.offer.price.amount
    _, cheapest = holding(plan, "cheapest")
    # 1N from CPT; 1L from JNB, 100 more
    assert cheapest.total.amount == Decimal("600") + Decimal("550")


# The fares of an alternative


def test_a_rows_fares_beaten_by_no_other_come_first_each_part_by_likings_broken_then_total():
    # (likings broken, total, flexibility), in code's order: f1 is beaten by f2 and f5 by f3
    measures = [(1, 100, 2), (0, 300, 2), (0, 250, 0), (1, 120, 0), (2, 90, 2), (1, 150, 1)]

    assert planner_plan.in_order(measures) == [2, 0, 3, 4, 1, 5]
    # alike on all three, the fares keep code's order
    assert planner_plan.in_order([(0, 100, 1), (0, 100, 1)]) == [0, 1]


async def test_a_row_placed_by_code_shows_first_its_fare_breaking_fewest_likings_then_cheapest(
    model, airline, hotels
):
    model.translation = translated(
        soft=[liking("flexible", "normal", predicate("fare", "==", "FLEX", reading="flexible"))],
        does_not_matter=EVERYTHING,
    )

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    by_code = [a for a in plan.alternatives if not a.fares[0].bases]
    assert by_code and all(a.label == "Another choice of flights" for a in by_code)
    for alternative in by_code:
        first, *others = alternative.fares
        # FLEX both ways breaks nothing; every other fare breaks the liking on some journey
        assert first.breaks == [] and all(f.breaks == ["flexible"] for f in others)
        conditions = {t.fare_conditions for t in first.tickets}
        assert conditions == {"free exchange, refund for 100"}


async def test_a_row_of_eight_fares_with_a_liking_on_one_journey_shows_its_cheapest_among_four(
    model, airline, hotels
):
    model.translation = translated(
        soft=[
            liking(
                "flexible out",
                "normal",
                predicate("fare", "==", "FLEX", journey=1, reading="flexible out"),
            )
        ],
        does_not_matter=EVERYTHING,
    )

    plan = await planned(graph(model, airline, hotels, rank_rows=100), request(THREE))

    alternative, cheapest = holding(plan, "cheapest")
    assert len(alternative.fares) == 4  # of the row's eight
    assert {t.fare_conditions for t in cheapest.tickets} == {"exchange for 150, no refund"}
    assert cheapest.breaks == ["flexible out"]
    # placed by code, the row shows first a fare keeping the liking, the cheapest of those
    first = alternative.fares[0]
    assert first is not cheapest and first.breaks == []
    assert first.tickets[0].fare_conditions == "free exchange, refund for 100"


async def test_the_fares_of_a_row_are_ordered_with_their_flexibility(model, airline, hotels):
    """1N both ways, a liking for a flexible fare out. FLEX both ways and FLEX out, BASIC back
    cost 1,350 each and keep the liking, but only the first has a free exchange back, so it
    beats the second; BASIC both ways, at 1,080, is beaten by none. So BASIC both ways comes
    second, before the mixed fare beaten by FLEX both ways."""
    model.translation = translated(
        soft=[
            liking(
                "flexible out",
                "normal",
                predicate("fare", "==", "FLEX", journey=1, reading="flexible out"),
            )
        ]
    )

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    (n1,) = [a for a in plan.alternatives if numbers(a) == ("1N", "1N")]
    flex, basic = "free exchange, refund for 100", "exchange for 150, no refund"
    assert [(f.total.amount, [t.fare_conditions for t in f.tickets]) for f in n1.fares] == [
        (Decimal("1350.00"), [flex]),
        (Decimal("1080.00"), [basic]),
        (Decimal("1350.00"), [flex, basic]),
        (Decimal("1350.00"), [basic, flex]),
    ]


async def test_a_row_placed_for_its_basis_shows_that_basis_fare_first(
    model, airline, hotels, monkeypatch
):
    """1C is slow, so the best value is 1L both ways on BASIC; with a liking for a flexible
    fare, the row's fare breaking fewest likings is FLEX. The two rows shown and the best
    value's row fill the three places: placed for its basis, the row shows its BASIC fare
    first."""
    airline.slots = SLOW_C1
    model.translation = translated(
        soft=[liking("flexible", "normal", predicate("fare", "==", "FLEX", reading="flexible"))]
    )
    monkeypatch.setattr(planner_plan, "CAP", 3)

    plan = await planned(graph(model, airline, hotels, rank_rows=2), request(ROUND_TRIP))

    last = plan.alternatives[-1]
    assert numbers(last) == ("1L", "1L") and last.label == "Best value"
    assert last.fares[0].bases == ["best value"] and last.fares[0].breaks == ["flexible"]
    assert last.fares[1].breaks == []  # FLEX both ways, the fare a row placed by code shows first


# The plan's shape: the choices of one row joined into one alternative, with its fares


def _stay_of(bought: list[Bought]) -> tuple[Stay, StayFare]:
    """A row's fare as the plan states it, named by its offer's id as its rate plan."""
    stay = Stay(kind="stay", city="LIS", hotel="Casa do Bairro", stars=3, area="Alfama", amenities=[], rooms=1, check_in=date(2026, 10, 1), check_out=date(2026, 10, 4))  # fmt: skip
    fare = StayFare(kind="stay", room="double", rate_plan=bought[0].offer_id, cancellation="none", offer=None, backup=None, total=usd(300), bases=[], breaks=[])  # fmt: skip
    return stay, fare


def _row(*names: str, broken: tuple[str, ...] = (), kept_by: tuple[str, ...] = ()) -> RowFares:
    """A row of fares in code's order, each named by its offer's id, breaking a liking of its
    own name and every liking of `broken`, but for the fares named in `kept_by`."""
    fares = [
        RowFare(
            bought=[Bought(offer_id=name, group=[])],
            broken=[*(() if name in kept_by else broken), f"{name} breaks"],
        )
        for name in names
    ]
    return RowFares(fares=fares)


def _placed(row: int, fare: int, label: str, basis: str | None = None) -> planner_plan.Entry:
    """A choice of a row placed in one fare, that fare marked with its basis where it has one."""
    marks = ((fare, (basis,)),) if basis else ()
    placed = planner_plan.Placed(row, fare, label, f"why {label}", marks)
    return planner_plan.Entry(placed, basis is not None)


def test_one_row_placed_twice_is_one_alternative_at_its_first_place_its_basis_a_mark_on_that_fare():
    rows = [_row("a0", "a1", "a2", "a3", "a4", broken=("nonstop",)), _row("b0")]
    entries = [
        _placed(0, 2, "Put first for the wishes"),
        _placed(1, 0, "Another stay"),
        _placed(0, 0, "Cheapest", "cheapest"),
    ]

    first, second = planner_plan.joined(entries, rows, _stay_of)

    assert (first.label, first.rationale) == ("Put first for the wishes", "why Put first for the wishes")  # fmt: skip
    # the first fare is the first choice's, the basis's fare follows, then code's order, four at most
    assert [f.rate_plan for f in first.fares] == ["a2", "a0", "a1", "a3"]
    assert [f.bases for f in first.fares] == [[], ["cheapest"], [], []]
    assert [f.breaks for f in first.fares] == [["a2 breaks"], ["a0 breaks"], ["a1 breaks"], ["a3 breaks"]]  # fmt: skip
    assert first.breaks == ["nonstop"]
    assert (second.label, [f.rate_plan for f in second.fares]) == ("Another stay", ["b0"])


def test_a_row_of_eight_fares_shows_four_and_the_fare_holding_a_basis_is_always_among_them():
    rows = [_row(*(f"f{n}" for n in range(8)))]
    entries = [_placed(0, 5, "Put first for the wishes"), _placed(0, 7, "Cheapest", "cheapest")]

    (alternative,) = planner_plan.joined(entries, rows, _stay_of)

    assert planner_plan.FARES_AT_MOST == 4
    assert [f.rate_plan for f in alternative.fares] == ["f5", "f7", "f0", "f1"]
    assert alternative.fares[1].bases == ["cheapest"]


def test_the_likings_are_judged_over_the_shown_fares_not_the_whole_row():
    # "nonstop" is kept only by a4, the fifth fare in code's order, a fare not shown by the
    # alternative: every fare shown breaks it, so it is the alternative's
    rows = [_row("a0", "a1", "a2", "a3", "a4", broken=("nonstop",), kept_by=("a4",))]

    (alternative,) = planner_plan.joined([_placed(0, 0, "Another stay")], rows, _stay_of)

    assert [f.rate_plan for f in alternative.fares] == ["a0", "a1", "a2", "a3"]
    assert alternative.breaks == ["nonstop"]
    assert [f.breaks for f in alternative.fares] == [["a0 breaks"], ["a1 breaks"], ["a2 breaks"], ["a3 breaks"]]  # fmt: skip

    # kept by a shown fare, a liking is a mark on each shown fare breaking it
    rows = [_row("a0", "a1", "a2", broken=("nonstop",), kept_by=("a1",))]
    (alternative,) = planner_plan.joined([_placed(0, 0, "Another stay")], rows, _stay_of)
    assert alternative.breaks == []
    assert [f.breaks for f in alternative.fares] == [["nonstop", "a0 breaks"], ["a1 breaks"], ["nonstop", "a2 breaks"]]  # fmt: skip


def test_past_the_size_of_an_event_the_fares_holding_no_basis_go_first_from_the_last_alternative_back(
    monkeypatch,
):
    rows = [_row(*(f"r{r}f{n}" for n in range(4))) for r in range(3)]
    entries = [
        _placed(0, 0, "Put first for the wishes"),
        _placed(1, 0, "Another stay"),
        _placed(2, 0, "Another stay"),
        _placed(0, 3, "Cheapest", "cheapest"),
    ]
    whole = planner_plan.plan(request(stay()), entries, [], rows=rows, item=_stay_of)
    assert [len(a.fares) for a in whole.alternatives] == [4, 4, 4]
    # room for all but four fares: alternative 3 loses its three spare fares, then alternative 2
    # its last one; the first fares, and the fare holding a basis, stay
    probe = planner_plan.joined(planner_plan.kept(entries, 4), rows, _stay_of, spare=4)
    probed = whole.model_copy(update={"alternatives": probe, "note": _spared(4)})
    monkeypatch.setattr(planner_plan, "EVENT_BYTES", planner_plan.size(probed))

    cut = planner_plan.plan(request(stay()), entries, [], rows=rows, item=_stay_of)

    assert [[f.rate_plan for f in a.fares] for a in cut.alternatives] == [
        ["r0f0", "r0f3", "r0f1", "r0f2"],
        ["r1f0", "r1f1", "r1f2"],
        ["r2f0"],
    ]
    assert cut.alternatives[0].fares[1].bases == ["cheapest"]
    # no alternative dropped: the note says how many fares were left out
    assert cut.note == (
        "4 fares holding no basis were left out, so that the plan fits in the size of an event."
    )


def _three_rows_of_four_fares() -> tuple[list[RowFares], list]:
    """Three rows of four fares, each placed in its first fare; the first row's last fare in
    code's order holds the cheapest, so it follows that row's first fare."""
    rows = [_row(*(f"r{r}f{n}" for n in range(4))) for r in range(3)]
    entries = [
        _placed(0, 0, "Put first for the wishes"),
        _placed(1, 0, "Another stay"),
        _placed(2, 0, "Another stay"),
        _placed(0, 3, "Cheapest", "cheapest"),
    ]
    return rows, entries


def _spared(n: int) -> str:
    """The note's sentence on `n` spare fares dropped for the size of an event."""
    return (
        f"{n} fares holding no basis were left out, so that the plan fits in the size of an event."
    )


def _sized(rows: list[RowFares], entries: list, spare: int) -> int:
    """The size of the plan of every entry with its first `spare` spare fares dropped, and the
    note's sentence saying so."""
    whole = planner_plan.plan(request(stay()), entries, [], rows=rows, item=_stay_of)
    dropped = planner_plan.joined(entries, rows, _stay_of, spare=spare)
    probed = whole.model_copy(update={"alternatives": dropped, "note": _spared(spare)})
    return planner_plan.size(probed)


def test_every_spare_fare_dropped_reaches_an_alternative_whose_basis_fare_follows_its_first_and_keeps_it(
    monkeypatch,
):
    rows, entries = _three_rows_of_four_fares()
    monkeypatch.setattr(planner_plan, "EVENT_BYTES", _sized(rows, entries, spare=8))

    cut = planner_plan.plan(request(stay()), entries, [], rows=rows, item=_stay_of)

    assert [[f.rate_plan for f in a.fares] for a in cut.alternatives] == [
        ["r0f0", "r0f3"],
        ["r1f0"],
        ["r2f0"],
    ]
    assert cut.alternatives[0].fares[1].bases == ["cheapest"]
    assert cut.note == (
        "8 fares holding no basis were left out, so that the plan fits in the size of an event."
    )


def test_choices_dropped_for_the_size_leave_alternatives_with_no_spare_fare_and_the_note_counts_the_alternatives(
    monkeypatch,
):
    rows, entries = _three_rows_of_four_fares()
    # every spare fare dropped is still one byte too many: a choice goes too
    monkeypatch.setattr(planner_plan, "EVENT_BYTES", _sized(rows, entries, spare=8) - 1)

    cut = planner_plan.plan(request(stay()), entries, [], rows=rows, item=_stay_of)

    assert [[f.rate_plan for f in a.fares] for a in cut.alternatives] == [["r0f0", "r0f3"], ["r1f0"]]  # fmt: skip
    # three choices kept, the cheapest's joined with the first: the plan holds two alternatives
    assert cut.note == "The plan holds 2 alternatives, the most fitting in the size of an event."


def test_a_fare_of_a_basis_holds_the_one_basis_of_its_choice():
    rows = [_row("a0", "a1")]
    entries = [_placed(0, 0, "Cheapest", "cheapest"), _placed(0, 1, "Best value", "best value")]

    (alternative,) = planner_plan.joined(entries, rows, _stay_of)

    assert alternative.label == "Cheapest"
    assert [f.bases for f in alternative.fares] == [["cheapest"], ["best value"]]


async def test_a_row_ranked_in_one_fare_and_a_basis_in_another_is_one_alternative_holding_both(
    model, airline, hotels
):
    model.translation = translated(does_not_matter=EVERYTHING)
    model.rank = lambda lines: [
        ranked("R16", "FLEX", "nothing"),
        ranked("R06", "BASIC out, FLEX back", "a stop each way"),
    ]

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    first, second, *others = plan.alternatives
    assert len(plan.alternatives) == 16  # one place a row
    assert [f.total.amount for f in first.fares[:2]] == [Decimal("1200.00"), Decimal("900.00")]
    cheapest = [f for f in second.fares if f.bases]
    assert [(f.bases, f.total.amount) for f in cheapest] == [
        (["cheapest", "best value"], Decimal("720.00"))
    ]
    assert second.fares.index(cheapest[0]) == 1  # right after the ranked fare
    # the fastest is its row's choice in code's order, placed once
    assert [f.bases for a in others for f in a.fares if f.bases] == [["fastest"]]


async def test_every_fare_is_marked_with_the_likings_broken_by_it_and_kept_by_another_and_the_alternative_with_those_broken_by_every_fare(
    model, airline, hotels
):
    model.translation = translated(
        soft=[
            liking(
                "flexible tickets", "normal", predicate("fare", "==", "FLEX", reading="flexible")
            ),
            liking("nonstop", "normal", predicate("stops", "==", "0", reading="nonstop")),
        ],
        does_not_matter=EVERYTHING,
    )
    model.rank = lambda lines: [ranked("R06", "FLEX")]

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    first = plan.alternatives[0]
    assert numbers(first) == ("1C", "1C") and first.breaks == ["nonstop"]  # one stop each way
    by_fares = {tuple(t.fare_conditions for t in f.tickets): f.breaks for f in first.fares}
    assert by_fares[("free exchange, refund for 100",)] == []  # FLEX both ways, one ticket
    assert all(broken == ["flexible"] for fares, broken in by_fares.items() if "exchange for 150, no refund" in fares)  # fmt: skip
