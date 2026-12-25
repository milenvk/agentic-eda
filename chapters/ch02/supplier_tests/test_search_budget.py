"""The Planner's one budget of searches, on both running simulators: a ticket on the days asked
for or near them is searched for, one on days far from them is not, and the plan's note says so. A
must met only by a ticket not searched for is told as met by none compared, never as met by none.

The right answer of each case is fixed by the evaluation's own search, which has no budget, so
that a loss by the Planner's search shows. The case `RESIDUE` is built to lose its right answer.
"""

from datetime import date, timedelta

import planner_eval
import pytest
from planner_cases import (
    CASES,
    CHEAPER,
    FLEXIBLE,
    GEMS,
    ITEMS,
    RESIDUE,
    hard,
    journey,
    translation,
    wishes,
)

from agentic_eda.envelope import ContextAttributes
from planner import candidates, notes, prompts, suppliers_clients
from planner.graph import build_graph
from planner.ranking import Ranking
from planner.search_plan import MOST_SEARCHES, plan_of_search
from travel_agency.events.planning import PlanRequested

_fixed: dict[str, planner_eval.Fixed] = {}


async def fixed(case) -> planner_eval.Fixed:
    """The case's right answers, fixed once for every test here."""
    if case.id not in _fixed:
        found, rejected = await planner_eval.fix([case])
        assert rejected == {}
        _fixed[case.id] = found[case.id]
    return _fixed[case.id]


def moved(request, group, days) -> int:
    """The days moved from the days asked for by one ticket, over all its journeys."""
    asked = [request.wanted.journeys[k].departure_date for k in group]
    return sum(abs((day - on).days) for day, on in zip(days, asked, strict=True))


async def test_the_residues_right_answer_is_bought_on_days_in_no_search_of_the_plan():
    request = planner_eval.request_of(RESIDUE)
    plan = plan_of_search(request)
    searched = {(s.group, s.days) for s in plan.searches}
    furthest = max(moved(request, s.group, s.days) for s in plan.several)

    assert len(searched) == MOST_SEARCHES < plan.left_out.needed
    right = (await fixed(RESIDUE)).tickets
    assert right
    for tickets in right.values():
        lost = tickets - searched
        assert lost and all(len(group) > 1 for group, _ in lost)
        # lost in a round never begun, so by no order inside a round
        assert min(moved(request, *ticket) for ticket in lost) > furthest


async def test_the_residues_plan_holds_alternatives_without_the_right_answer_and_its_note_says_why():
    right = await fixed(RESIDUE)
    graph = build_graph(
        ask=planner_eval.PerfectModel(RESIDUE, right),
        airline=suppliers_clients.airline(),
        hotels=suppliers_clients.hotels(),
        rank_rows=60,
    )
    request = planner_eval.request_of(RESIDUE)
    state = await graph.ainvoke(
        {"request": request}, config={"configurable": {"thread_id": RESIDUE.id}}
    )
    plan = state["plan"]

    assert plan.alternatives and plan.unavailable_reason is None
    assert planner_eval.place_of(plan, right.right) is None
    funnel = planner_eval.funnel_of(RESIDUE, state, 60)
    assert planner_eval.lost_at(funnel, state, right.right, []) is planner_eval.Step.SEARCH
    assert notes.search_cut_short(plan_of_search(request).left_out) in plan.note


@pytest.mark.parametrize(("case", "days"), [(FLEXIBLE[0], 0), (FLEXIBLE[1], 1)], ids=["F1", "F2"])
async def test_a_right_answer_near_the_days_asked_for_is_searched_past_the_budget(case, days):
    request = planner_eval.request_of(case)
    plan = plan_of_search(request)
    searched = {(s.group, s.days) for s in plan.searches}

    assert plan.left_out is not None
    right = (await fixed(case)).tickets
    assert right
    for tickets in right.values():
        assert tickets <= searched
        several = [ticket for ticket in tickets if len(ticket[0]) > 1]
        assert max(moved(request, *ticket) for ticket in several) == days
        assert sum(moved(request, *ticket) for ticket in tickets) == days


async def test_a_must_met_only_by_a_ticket_not_searched_for_is_told_as_met_by_none_compared():
    """Four journeys, two days either way, on one ticket and each on the last day of its window:
    the airlines sell such tickets, moved by eight days in all, past the budget."""
    cities = ["LON", "MAD", "LIS", "ROM"]
    asked = [date(2027, 5, 3) + timedelta(days=5 * k) for k in range(4)]
    last = [day + timedelta(days=2) for day in asked]
    request = PlanRequested(
        wanted={
            "kind": "flights",
            "journeys": [
                journey(cities[k], cities[(k + 1) % 4], day, 2) for k, day in enumerate(asked)
            ],
        },
        adults=1,
        children=[],
        price=None,
        wishes=wishes("One ticket for everything, every flight on the last day of its window."),
        attributes_=ContextAttributes(id="far", type="planning.PlanRequested", source="tests"),
    )
    on_one_ticket = hard(
        "tickets", "<=", "1", level="item", journey=None, reading="everything on one ticket"
    )
    on_last_days = [
        hard("day", "==", str(day), journey=k, reading=f"journey {k} on its last day")
        for k, day in enumerate(last, start=1)
    ]
    rendered = {}

    async def model(name, answer, **variables):
        rendered[name] = prompts.render(name, **variables)
        if name == "translate_flights":
            return translation([on_one_ticket, *on_last_days], [], [CHEAPER])
        return Ranking(order=[])

    dated = [
        wanted.model_copy(update={"departure_date": day, "days_before": None, "days_after": None})
        for wanted, day in zip(request.wanted.journeys, last, strict=True)
    ]
    sold = await suppliers_clients.airline().search_return(dated, 1, [])
    assert any(candidates.lines_up(candidates.legs_of(offer, (0, 1, 2, 3))) for offer in sold)
    assert ((0, 1, 2, 3), tuple(last)) not in {
        (s.group, s.days) for s in plan_of_search(request).searches
    }

    graph = build_graph(
        ask=model,
        airline=suppliers_clients.airline(),
        hotels=suppliers_clients.hotels(),
        rank_rows=60,
    )
    state = await graph.ainvoke({"request": request}, config={"configurable": {"thread_id": "far"}})

    must = "everything on one ticket (tickets <= 1)"
    note = state["plan"].note
    assert state["plan"].alternatives and state["left_out"] is not None
    assert notes.set_aside("choice of flights", must, of_every=False) in note
    assert notes.set_aside("choice of flights", must, of_every=True) not in note
    told = [line for line in rendered["rank_flights"].splitlines() if line.endswith(must)]
    assert len(told) == 1 and "no choice still open met them" not in told[0]


async def test_with_a_perfect_model_every_flexible_case_finds_its_right_answer_first():
    records = await planner_eval.dry_run(FLEXIBLE)

    assert [(r["case"], r["place"], r["lost_at"]) for r in records if not r["first"]] == []
    # the last one is within the budget: its search is whole
    whole = [plan_of_search(planner_eval.request_of(c)).left_out is None for c in FLEXIBLE]
    assert whole == [False, False, True]


async def test_the_judge_filters_each_journeys_flights_before_combining_them_and_loses_none():
    """On an item read both ways: the ways made of the flights passing are the ways passing."""
    case = next(c for c in CASES if c.item == "three journeys")
    request, item, firm = planner_eval.request_of(case), ITEMS[case.item], RESIDUE.firm

    every = await planner_eval.candidates(item, request)
    before = await planner_eval.candidates(item, request, firm)

    after = [way for way in every if all(map(firm, way.legs))]
    assert 0 < len(before) == len(after) < len(every)
    assert {planner_eval.ids_of(w) for w in before} == {planner_eval.ids_of(w) for w in after}


def test_the_flexible_cases_are_a_set_of_their_own_and_the_residue_is_in_none():
    assert planner_eval.SETS["flexible"] == FLEXIBLE
    assert planner_eval.SETS["all"] == CASES + GEMS and len(CASES + GEMS) == 43
    assert not any(RESIDUE in cases for cases in planner_eval.SETS.values())
    assert planner_eval.BY_ID[RESIDUE.id] is RESIDUE  # a record of it is read all the same
