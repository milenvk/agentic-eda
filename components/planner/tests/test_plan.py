"""Unit tests for the rank node and the plan of a flights item (`graph.py`, `notes.py`): the
ranking read, the bases, the places filled for variety, the note when a model call fails, and
an offer looked up by its group and its id; through the graph, on the fake airline and a
scripted model (`conftest.py`).
"""

import re
from datetime import date, timedelta
from decimal import Decimal

import pytest
from conftest import (
    EVERYTHING,
    ROUND_TRIP,
    FakeAirline,
    days,
    flights,
    graph,
    journey,
    journeys_of,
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
    variants_on,
)

from planner import plan as planner_plan
from planner.notes import IN_CODES_ORDER, NOT_RANKED, NOT_TRANSLATED, RATIONALE
from planner.ranking import GIVES_UP_AT_MOST, Ranked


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
    assert numbers(first) == ("L1", "L1") and first.total.amount == Decimal("1200.00")
    assert first.label == "Put first for the wishes"
    assert (
        first.rationale
        == "Ranked 1 of 16 by the model for the travellers' wishes. It gives up: nothing."
    )
    assert numbers(second) == ("C1", "C1") and tickets_of(second) == 2  # mixed fares: two tickets
    assert second.rationale.endswith("It gives up: a stop each way.")
    in_order = [a for a in others if a.basis == "other"]
    assert totals(in_order) == sorted(totals(in_order))  # code's order: here the price alone
    # rows ranked in other fares
    assert {a.basis for a in others[-2:]} == {"cheapest", "best value"}
    # one a row, and two bases in fares other than the ranked ones
    assert len(plan.alternatives) == 18


async def test_the_cheapest_the_fastest_and_the_best_value_are_always_in_the_plan_with_their_bases(
    model, airline, hotels
):
    model.rank = lambda lines: [ranked(code) for code in rows_in(lines)[:3]]

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    by_basis = {a.basis: a for a in plan.alternatives if a.basis != "other"}
    assert numbers(by_basis["cheapest"]) == ("C1", "C1")
    assert numbers(by_basis["fastest"]) == ("N2", "N2")
    assert numbers(by_basis["best value"]) == ("L1", "L1")  # 900, the cheapest nonstop both ways
    assert (
        by_basis["fastest"].rationale
        == "The least time travelling of every choice of flights on the dates asked for."
    )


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
        "Ranked 1 of 16 by the model for the travellers' wishes. It gives up: "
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
    assert [numbers(a) for a in ranked_rows] == [("N1", "N2"), ("C1", "N1")]
    assert ranked_rows[0].rationale.startswith("Ranked 1 of 16")


async def test_every_total_is_the_sum_of_its_offers_as_quoted(model, airline, hotels):
    window = flights(
        journey("NYC", "LIS", "2026-10-01", 1, 1), journey("LIS", "NYC", "2026-10-04", 1, 1)
    )

    plan = await planned(graph(model, airline, hotels), request(window))

    for alternative in plan.alternatives:
        quoted = {
            ticket.offer.offer_id: ticket.offer.price.amount
            for ticket in alternative.offered.tickets
        }
        assert alternative.total.amount == sum(quoted.values())
        assert tickets_of(alternative) == len(quoted)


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
        assert alternative.total.amount == sum(
            t.offer.price.amount for t in alternative.offered.tickets
        )
        assert {t.offer.price.currency for t in alternative.offered.tickets} == {
            alternative.total.currency
        }


# The plan's places after the rows shown, filled for variety


FILLED = (
    "Then, for Booking, up to the plan's {places} alternatives: "
    "one choice for each departure time of day (in three-hour bands, each journey), airline, "
    "airport and pair of days not yet among those above, these taking turns in that order{fit}, "
    "then the next choices that are not near-copies of one above (the same airlines and days, "
    "every departure within an hour, the price within 2 percent); "
    "each the most balanced of those left on price, convenience and the soft wishes together, "
    "every measure scaled and summed, with no weights."
)


def numbers_on(line: str) -> tuple[str, ...]:
    """The first flight of each journey of a ranking request's line, as `numbers` gives them."""
    return tuple(re.findall(r" (?:out|back) \w\w(\w\d)", line))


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
    in_codes_order = [("C1", "C1"), ("L1", "L1"), ("N2", "N2"), ("N1", "N2")]
    by_balance = [
        ("N2", "N1"),
        ("N2", "L1"),
        ("L1", "N2"),
        ("C1", "N2"),
        ("N2", "C1"),
        ("N1", "N1"),
        ("N1", "L1"),
        ("L1", "N1"),
        ("N1", "C1"),
        ("C1", "N1"),
        ("C1", "L1"),
        ("L1", "C1"),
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
        assert first[0].total.amount > first[2].total.amount  # in the fare chosen by the model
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
    """A journey free to depart a day early, with one row shown: C1 on the day asked for, the
    cheapest. No departure at 14:00 is in the plan, and N2 departs at 14:00 on both days: the
    row added is N2 on the day asked for, the more balanced of the two for its day, and the
    later of the two by day. LC's turn then adds L1 on the day asked for, and the turn of the
    days adds N2 a day early, the most balanced row of that day."""
    a_day_early = flights(journey("NYC", "LIS", "2026-10-01", 1, 0))

    plan = await planned(graph(model, airline, hotels, rank_rows=1), request(a_day_early))

    asked_for, early = date(2026, 10, 1), date(2026, 9, 30)
    assert [(numbers(a)[0], days(a)[0]) for a in plan.alternatives[:4]] == [
        ("C1", asked_for),
        ("N2", asked_for),
        ("L1", asked_for),
        ("N2", early),
    ]


async def test_a_row_added_for_variety_is_another_choice_in_codes_order_or_a_basis(
    model, airline, hotels
):
    plan = await planned(graph(model, airline, hotels, rank_rows=1), request(ROUND_TRIP))

    shown, *added = plan.alternatives
    assert shown.basis == "cheapest" and len(added) == 15
    # a basis keeps its own label and rationale
    assert {a.basis for a in added} == {"fastest", "best value", "other"}
    for alternative in added:
        if alternative.basis == "other":
            assert (alternative.label, alternative.rationale) == (
                "Another choice of flights",
                IN_CODES_ORDER,
            )
        else:
            assert (alternative.label, alternative.rationale) == (
                alternative.basis.capitalize(),
                RATIONALE[alternative.basis],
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
    monkeypatch.setattr(planner_plan, "CAP", 3)
    one_place = await planned(
        graph(model, airline, hotels, rank_rows=2), request(ROUND_TRIP, event_id="req-3"), "[1,3]"
    )
    no_place = await planned(
        graph(model, airline, hotels, rank_rows=3), request(ROUND_TRIP, event_id="req-4"), "[1,4]"
    )

    assert "for Booking" not in (every_row_shown.note or "")
    assert FILLED.format(places=64, fit="") in filled.note
    # The two rows shown fly at 08:00 and at 14:00 with WW: 20:00 out, 20:00 back, and LC are
    # missing
    assert FILLED.format(places=3, fit=", as many as fit") in one_place.note
    assert "for Booking" not in no_place.note  # the rows shown fill the plan
    # After code's other sentences, and before the ranking's and the plan's
    cut, fill, ranking, size = (
        one_place.note.index(words)
        for words in (
            "Of 16 choices of flights open,",
            "Then, for Booking,",
            NOT_RANKED,
            "The plan holds 3 alternatives,",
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
    assert numbers(first) == ("C1", "C1") and tickets_of(first) == 2  # R06b: BASIC out, FLEX back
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
    assert numbers(first) == ("C1", "C1")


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
    assert days(next(a for a in plan.alternatives if a.total.amount == cheapest_overall))[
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
    assert {"cheapest", "fastest", "best value"} <= {a.basis for a in plan.alternatives}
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
    """Cape Town to Johannesburg, then on to Bogotá on the same day: N1 is one id on both
    routes, and only N1 out and L1 onward line up, so each ticket must be its own group's offer."""
    airline = RouteBlindAirline()
    through = flights(journey("CPT", "JNB", "2026-10-01"), journey("JNB", "BOG", "2026-10-01"))

    plan = await planned(graph(model, airline, hotels), request(through))

    assert plan.alternatives
    for alternative in plan.alternatives:
        out, onward = alternative.offered.tickets
        assert [j.journey for j in out.journeys] == [1] and out.journeys[0].segments[
            0
        ].origin == "CPT"
        assert [j.journey for j in onward.journeys] == [2] and onward.journeys[0].segments[
            0
        ].origin == "JNB"
        assert (out.journeys[0].segments[0].number, onward.journeys[0].segments[0].number) == (
            "N1",
            "L1",
        )
        assert alternative.total.amount == out.offer.price.amount + onward.offer.price.amount
    cheapest = next(a for a in plan.alternatives if a.basis == "cheapest")
    # N1 from CPT; L1 from JNB, 100 more
    assert cheapest.total.amount == Decimal("600") + Decimal("550")
