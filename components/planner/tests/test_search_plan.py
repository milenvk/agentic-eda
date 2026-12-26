"""Unit tests for the plan of the search (`search_plan.py`): one budget of searches, spent first
on every one-way search, then on the tickets of several journeys in the order of the days moved."""

import itertools
import re
import time
from collections import Counter
from datetime import date, timedelta

import pytest
from conftest import (
    FakeAirline,
    flights,
    graph,
    journey,
    planned,
    predicate,
    request,
    stay,
    translated,
)
from planner import candidates, notes, prompts, search_plan
from planner.flights import SEARCHED_IN_PART
from planner.search_plan import MOST_SEARCHES, LeftOut, plan_of_search, window
from planner.specialists import FLIGHTS, STAYS

DAY = r"\d{4}-\d{2}-\d{2}"
LOOP = [("NYC", "MAD"), ("MAD", "LIS"), ("LIS", "LON"), ("LON", "PAR"), ("PAR", "NYC")]


def item(journeys: int, either_way: int, apart: int = 10):
    """An item of so many journeys, each with a window of so many days either way, the days asked
    for `apart` days from one another."""
    start = date(2026, 10, 10)
    return request(
        flights(
            *[
                journey(
                    *LOOP[n % 5], str(start + timedelta(days=apart * n)), either_way, either_way
                )
                for n in range(journeys)
            ]
        )
    )


def moved(wanted, search) -> int:
    """The days moved from the days asked for, over every journey of the search."""
    asked = [wanted.wanted.journeys[k].departure_date for k in search.group]
    return sum(abs((day - on).days) for day, on in zip(search.days, asked, strict=True))


def every_search(wanted) -> set:
    """Every group on every combination of its days in travel order, listed one by one."""
    journeys = wanted.wanted.journeys
    return {
        (group, days)
        for group in candidates.groups(candidates.splits(len(journeys)))
        for days in itertools.product(*(window(journeys[k]) for k in group))
        if list(days) == sorted(days)
    }


@pytest.fixture
def airline(monkeypatch):
    """An airline of two flights a day on every route, and a low bound on candidates, so that a
    wide item is planned within a second."""
    monkeypatch.setattr(candidates, "MOST_CANDIDATES", 500)
    selling = FakeAirline()
    selling.slots = selling.slots[:2]
    return selling


@pytest.mark.parametrize(
    ("journeys", "either_way", "one_way", "rounds", "covered", "of_the_next"),
    [
        (5, 1, 15, [26, 150, 320, 320, 160, 32], 2, 89),
        (4, 2, 20, [11, 56, 152, 256, 304], 3, 105),
        (4, 3, 28, [11, 56, 152, 312], 3, 41),
    ],
)
def test_past_the_budget_the_rounds_of_the_fewest_days_moved_are_searched_whole_and_the_next_in_part(
    journeys, either_way, one_way, rounds, covered, of_the_next
):
    wanted = item(journeys, either_way)
    plan = plan_of_search(wanted)

    assert (len(plan.one_way), plan.rounds[: len(rounds)]) == (one_way, rounds)
    searched = Counter(moved(wanted, search) for search in plan.several)
    assert searched == {**dict(enumerate(rounds[: covered + 1])), covered + 1: of_the_next}
    assert len(plan.searches) == MOST_SEARCHES == 600
    needed = len(every_search(wanted))
    assert plan.left_out == LeftOut(days_moved_covered=covered, searched=600, needed=needed)


@pytest.mark.parametrize(
    "wanted",
    [item(1, 3), item(2, 3), item(3, 3), item(4, 1), item(3, 3, apart=1), item(3, 2, apart=0)],
    ids=["one", "two", "three", "four", "windows overlapping", "one day asked for"],
)
def test_an_item_within_the_budget_is_searched_whole_each_search_once(wanted):
    plan = plan_of_search(wanted)

    assert plan.left_out is None
    assert Counter((s.group, s.days) for s in plan.searches) == Counter(every_search(wanted))


def test_a_round_ending_with_the_budget_is_covered_and_an_item_of_just_the_budget_is_whole(
    monkeypatch,
):
    wanted = item(3, 1)
    whole = plan_of_search(wanted)
    first_two, needed = 9 + sum(whole.rounds[:2]), len(whole.searches)

    monkeypatch.setattr(search_plan, "MOST_SEARCHES", first_two)
    cut = plan_of_search(wanted)
    assert cut.left_out == LeftOut(days_moved_covered=1, searched=first_two, needed=needed)
    monkeypatch.setattr(search_plan, "MOST_SEARCHES", needed)
    assert plan_of_search(wanted).left_out is None


def test_every_one_way_search_comes_first_and_the_rounds_follow_the_days_moved():
    wanted = item(5, 3)
    plan = plan_of_search(wanted)

    assert [(s.group, s.days) for s in plan.searches[:35]] == [
        ((k,), (day,)) for k, asked in enumerate(wanted.wanted.journeys) for day in window(asked)
    ]
    grouped = plan.searches[35:]
    assert all(len(s.group) > 1 for s in grouped)
    assert [moved(wanted, s) for s in grouped] == sorted(moved(wanted, s) for s in grouped)


def test_inside_a_round_come_the_tickets_of_fewer_journeys_then_travel_order_then_the_earliest_days():
    wanted = item(4, 2)
    plan = plan_of_search(wanted)

    placed = [(moved(wanted, s), len(s.group), s.group, s.days) for s in plan.several]
    assert placed == sorted(placed)
    # the last round, begun and not ended: every pair of it, and no ticket of all four journeys
    assert Counter(size for days, size, _, _ in placed if days == 4) == {2: 24, 3: 81}


def test_a_window_open_on_one_side_alone_moves_that_way_alone():
    wanted = request(
        flights(
            journey("NYC", "LIS", "2026-10-01", 0, 3), journey("LIS", "NYC", "2026-10-09", 2, 0)
        )
    )
    plan = plan_of_search(wanted)

    assert plan.rounds == [1, 2, 3, 3, 2, 1]
    assert {(s.group, s.days) for s in plan.searches} == every_search(wanted)


@pytest.mark.parametrize("apart", [0, 1, 10])
def test_the_searches_past_the_budget_are_counted_and_never_listed(apart):
    """Eight journeys, three days either way: 5,764,801 combinations of days for one ticket."""
    started = time.perf_counter()
    plan = plan_of_search(item(8, 3, apart))

    assert time.perf_counter() - started < 2
    assert len(plan.searches) == 600
    if apart == 10:
        assert plan.left_out.needed == 7**8 + 56


async def test_the_search_asks_the_airline_for_what_its_plan_holds_and_no_more(
    model, airline, hotels
):
    wanted = item(4, 2)

    await planned(graph(model, airline, hotels), wanted)

    plan = plan_of_search(wanted)
    assert len(airline.searches) + len(airline.return_searches) == len(plan.searches) == 600
    routes = [(j.origin, j.destination) for j in wanted.wanted.journeys]
    assert sorted(airline.searches) == sorted(
        (*routes[s.group[0]], s.days[0]) for s in plan.one_way
    )
    assert sorted(zip(airline.return_routes, airline.return_searches)) == sorted(
        (tuple(routes[k] for k in s.group), s.days) for s in plan.several
    )


async def test_a_search_cut_short_is_planned_and_its_note_and_its_state_say_so(
    model, airline, hotels
):
    for wanted, left_out in (
        (item(4, 2), LeftOut(days_moved_covered=3, searched=600, needed=1295)),
        (item(3, 1), None),
    ):
        compiled = graph(model, airline, hotels)
        config = {"configurable": {"thread_id": "one"}}
        # Twice on one thread: the second run restores the first one's state.
        await compiled.ainvoke({"request": wanted}, config=config)
        state = await compiled.ainvoke({"request": wanted}, config=config)

        assert state["plan"].alternatives and state["plan"].unavailable_reason is None
        assert state["left_out"] == left_out
        said = notes.search_cut_short(LeftOut(days_moved_covered=3, searched=600, needed=1295))
        assert (said in state["plan"].note) == (left_out is not None)


async def ended(compiled, wanted) -> dict:
    """The graph's state at the end of one request."""
    return await compiled.ainvoke(
        {"request": wanted}, config={"configurable": {"thread_id": "one"}}
    )


@pytest.mark.parametrize(
    ("wanted", "whole"), [(item(3, 1), True), (item(4, 2), False)], ids=["whole", "cut short"]
)
async def test_a_must_set_aside_is_met_by_no_choice_only_where_the_search_was_whole(
    model, airline, hotels, wanted, whole
):
    model.translation = translated(hard=[predicate("stops", ">=", "3", reading="three stops")])

    state = await ended(graph(model, airline, hotels), wanted)

    must = "three stops (every journey stops >= 3)"
    assert notes.set_aside("choice of flights", must, whole) in state["plan"].note
    assert ("Not every choice of flights was compared" in state["plan"].note) == (not whole)
    asked = prompts.render(FLIGHTS.rank, **model.variables(FLIGHTS.rank))
    (told,) = [line for line in asked.splitlines() if line.endswith(must)]
    assert ("though a choice not found may" in told) == (not whole)


@pytest.mark.parametrize(
    ("wanted", "whole"), [(item(3, 1), True), (item(4, 2), False)], ids=["whole", "cut short"]
)
async def test_a_plan_with_no_flight_keeps_how_far_the_search_went_and_claims_no_more_than_it_saw(
    model, airline, hotels, wanted, whole
):
    airline.flies_on = set()

    state = await ended(graph(model, airline, hotels), wanted)

    assert state["plan"].alternatives == []
    assert state["left_out"] == plan_of_search(wanted).left_out
    assert (state["left_out"] is None) == whole
    days = ", ".join(str(day) for day in window(wanted.wanted.journeys[0]))
    every = f"The airline offered no flight from NYC to MAD on {days}."
    assert (state["plan"].unavailable_reason == every) == whole
    assert state["plan"].unavailable_reason.startswith(every.removesuffix("."))


@pytest.mark.parametrize("either_way", [1, 3])
async def test_journeys_never_lining_up_are_told_of_every_choice_only_where_the_search_was_whole(
    model, airline, hotels, either_way
):
    """Four journeys asked for on one day, the only day flown: every flight leaves too late for
    another on it."""
    wanted = item(4, either_way, apart=0)
    airline.slots = [("2N", "WW", 0, 14, 6, 640), ("1M", "WW", 0, 22, 1, 300)]
    airline.flies_on = {wanted.wanted.journeys[0].departure_date}
    whole = plan_of_search(wanted).left_out is None

    state = await ended(graph(model, airline, hotels), wanted)

    assert whole == (either_way == 1) and state["plan"].alternatives == []
    said = state["plan"].unavailable_reason
    assert said.startswith("No choice of flights lines up: ") == whole
    assert ("among those compared" in said) == (not whole)


async def test_both_prompts_are_told_whether_the_search_was_whole_and_the_ranking_how_far_it_went(
    model, airline, hotels
):
    for wanted, whole, cut_short in ((item(4, 2), False, "3"), (item(3, 1), True, "")):
        model.asked.clear()
        await planned(graph(model, airline, hotels), wanted)

        for prompt in (FLIGHTS.translate, FLIGHTS.rank):
            variables = model.variables(prompt)
            assert variables["whole_search"] is whole and variables["part_search"] is not whole
            prompts.render(prompt, **variables)  # every variable has a place in the file
        assert model.variables(FLIGHTS.rank)["cut_short"] == cut_short


async def test_a_row_says_that_a_ticket_may_be_missing_only_past_the_days_searched_in_full(
    model, airline, hotels
):
    late = [predicate("day", "==", f"2026-10-{day}", journey=n) for n, day in ((1, 12), (2, 22))]
    for wanted, hard, whole, past in (
        (item(4, 2), [], False, False),
        (item(4, 2), late, False, True),  # two journeys moved by two days each: more than 3
        (item(3, 1), [], True, False),
    ):
        model.asked.clear()
        model.translation = translated(hard=hard)
        await planned(graph(model, airline, hotels), wanted)

        asked = [j.departure_date for j in wanted.wanted.journeys]
        for line in model.variables(FLIGHTS.rank)["lines"].splitlines():
            days = [date.fromisoformat(day) for day in re.findall(DAY, line.split(" | ")[1])]
            moved = sum(abs((day - on).days) for day, on in zip(days, asked, strict=True))
            assert (moved > 3) == past
            assert line.endswith(f" | {SEARCHED_IN_PART}") == past


async def test_the_prompts_of_a_stay_are_told_nothing_of_the_search(model, airline, hotels):
    await planned(graph(model, airline, hotels), request(stay()))

    for prompt in (STAYS.translate, STAYS.rank):
        variables = model.variables(prompt)
        assert not {"whole_search", "part_search", "cut_short"} & set(variables)
        prompts.render(prompt, **variables)  # and their files mark no line
