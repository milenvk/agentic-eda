"""Unit tests for the Planner's graph, and for the agent as the activator hosts it."""

import ast
import asyncio
import importlib
import json
import logging
import sys
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from importlib import resources
from pathlib import Path
from string import Formatter

import pytest
from conftest import (
    EVERYTHING,
    ROUND_TRIP,
    bases_of,
    declarations,
    flights,
    graph,
    journey,
    journeys_of,
    liking,
    line_of,
    numbers,
    ordering,
    planned,
    predicate,
    price_range,
    ranked,
    ranked_stay,
    request,
    rows_in,
    stay,
    translated,
)
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.event_hooks import register_serde_event_listener
from pydantic import ValidationError

from agentic_eda import connect, console, eda
from agentic_eda.activator import Activator
from agentic_eda.broker import InvalidEventFormat, WireEvent
from agentic_eda.contracts import data_of
from planner import graph as graph_module
from planner import notes
from planner import plan as planner_plan
from planner import prompts
from planner.plan import CAP
from planner.prompts import render
from planner.ranking import LOW_MARKS_LABEL, RANKED_AT_MOST, Ranking, ranking_for
from planner.state import PlannerState
from planner.wishes import Translation
from travel_agency.event_types import PLAN_PROPOSED, PLAN_REQUESTED
from travel_agency.events.planning import Alternative, PlanProposed, PlanRequested


def ids(alternative) -> tuple[str, ...]:
    """The offers' ids of an alternative's first fare."""
    fare = alternative.fares[0]
    if fare.kind == "stay":
        return (fare.offer.offer_id,)
    return tuple(ticket.offer.offer_id for ticket in fare.tickets)


def departures(alternative) -> tuple[date, ...]:
    return tuple(j.segments[0].departs.date() for j in journeys_of(alternative))


# Routing


async def test_a_flights_item_is_planned_by_the_flights_specialist_alone(model, airline, hotels):
    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert airline.searches and not hotels.asked
    assert model.prompts() == ["translate_flights", "rank_flights"]
    assert {alternative.offered.kind for alternative in plan.alternatives} == {"flights"}


async def test_a_stay_is_planned_by_the_stays_specialist_alone(model, airline, hotels):
    plan = await planned(graph(model, airline, hotels), request(stay()), "[1,2]")

    assert hotels.asked and not airline.searches
    assert model.prompts() == ["translate_stays", "rank_stays"]
    assert {alternative.offered.kind for alternative in plan.alternatives} == {"stay"}


# Across a window


async def test_a_window_of_four_days_is_a_plan_with_no_alternative_and_no_search(
    model, airline, hotels
):
    # A window of at most three days is the Trip's check; the Planner guards its own search too.
    window = flights(journey("NYC", "LIS", "2026-10-05", 4, 0))

    plan = await planned(graph(model, airline, hotels), request(window))

    assert plan.alternatives == []
    assert "does not search a window of more than 3 days" in plan.unavailable_reason
    assert airline.searches == [] and airline.return_searches == []

    later = flights(journey("NYC", "LIS", "2026-10-05", 0, 4))
    plan = await planned(graph(model, airline, hotels), request(later, event_id="req-2"))
    assert plan.alternatives == [] and plan.unavailable_reason == (
        "The Planner does not search a window of more than 3 days either way of a day: the "
        "journey from NYC to LIS may depart 0 days before 2026-10-05 and 4 days after it."
    )
    assert airline.searches == [] and airline.return_searches == []

    eight_days_to_begin = stay(earliest_check_in="2026-09-27", latest_check_in="2026-10-04")
    plan = await planned(graph(model, airline, hotels), request(eight_days_to_begin), "[1,2]")

    assert plan.alternatives == []
    assert "does not search a window of more than 3 days" in plan.unavailable_reason
    assert hotels.asked == []


@pytest.mark.parametrize("kind", ["flights", "stay"])
async def test_an_item_its_search_finds_unavailable_goes_from_the_search_to_its_plan_past_the_validator(
    model, airline, hotels, monkeypatch, kind
):
    validated = []
    for name in ("_validate_flights", "_validate_stays"):
        validator = getattr(graph_module, name)

        def recorded(state, validator=validator, name=name):
            validated.append(name)
            return validator(state)

        monkeypatch.setattr(graph_module, name, recorded)
    airline.refused = "LIS"
    wanted = (
        ROUND_TRIP if kind == "flights" else stay(check_in="2026-10-04", check_out="2026-10-04")
    )

    plan = await planned(graph(model, airline, hotels), request(wanted))

    assert plan.alternatives == [] and plan.unavailable_reason
    assert validated == []


async def test_a_window_of_three_days_either_way_is_searched(model, airline, hotels):
    window = flights(journey("NYC", "LIS", "2026-10-05", 3, 3))

    plan = await planned(graph(model, airline, hotels), request(window))

    assert {day for *_, day in airline.searches} == {
        date(2026, 10, 2) + timedelta(days=n) for n in range(7)
    }
    assert plan.alternatives and plan.unavailable_reason is None

    # A party joining two nights later, with a window of two days: five days to begin.
    later = stay(
        check_out="2026-10-08", earliest_check_in="2026-10-01", latest_check_in="2026-10-05"
    )
    plan = await planned(graph(model, airline, hotels), request(later), "[1,2]")

    assert {q.check_in for q in hotels.asked} == {
        date(2026, 10, 1) + timedelta(days=n) for n in range(5)
    }
    assert plan.alternatives and plan.unavailable_reason is None


async def test_a_window_of_a_huge_number_of_days_raises_nothing(model, airline, hotels):
    window = flights(journey("NYC", "LIS", "2026-10-05", 10**9, 10**9))

    plan = await planned(graph(model, airline, hotels), request(window))

    assert plan.alternatives == [] and plan.unavailable_reason
    assert airline.searches == []

    from_the_first_day = stay(earliest_check_in="0001-01-01", latest_check_out="9999-12-31")
    plan = await planned(graph(model, airline, hotels), request(from_the_first_day), "[1,2]")

    assert plan.alternatives == [] and plan.unavailable_reason
    assert hotels.asked == []


# The price range


AT_MOST_1000 = "the total at most 1,000.00 USD, the limit placed on this item"


async def test_a_soft_end_of_the_price_range_removes_no_row_and_marks_those_past_it(
    model, airline, hotels
):
    model.translation = translated(does_not_matter=EVERYTHING)

    plan = await planned(
        graph(model, airline, hotels), request(ROUND_TRIP, price=price_range(1000))
    )

    assert len(plan.alternatives) == 16 and plan.unavailable_reason is None  # one a row
    asked = model.variables("rank_flights")
    assert asked["soft"] == (
        f"- the highest total placed on this item (normal; read as: {AT_MOST_1000} "
        "(total <= 1,000.00))"
    )
    for alternative in plan.alternatives:
        for fare in alternative.fares:
            past = fare.total.amount > 1000
            assert past == (AT_MOST_1000 in fare.breaks + alternative.breaks)
    # the line of a row with every fare past the limit is marked so
    assert any(line.endswith(f"breaks: {AT_MOST_1000}") for line in asked["lines"].splitlines())
    assert "budget on this item: at most 1,000.00 USD (a liking)" in asked["item"]


async def test_a_requirement_of_low_importance_reaches_the_rankings_lines_apart_from_the_others(
    model, airline, hotels
):
    model.translation = translated(
        soft=[liking("a nonstop", "low", predicate("stops", "==", "0", reading="nonstop"))]
    )

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP, price=price_range(800)))

    lines = model.variables("rank_flights")["lines"].splitlines()
    low = f" | {LOW_MARKS_LABEL}nonstop"
    with_a_stop = [line for line in lines if "1C+" in line]
    assert with_a_stop and len(with_a_stop) < len(lines)
    assert all(line.endswith(low) == (line in with_a_stop) for line in lines)
    # the budget's end is of normal importance, so its mark stays in the first part
    at_most_800 = "the total at most 800.00 USD, the limit placed on this item"
    assert any(line.endswith(f" | breaks: {at_most_800}{low}") for line in lines)
    # the plan names every liking broken, whatever its importance
    assert any("nonstop" in alternative.breaks for alternative in plan.alternatives)


async def test_a_firm_end_of_the_price_range_filters_and_one_leaving_nothing_is_set_aside(
    model, airline, hotels
):
    firm = await planned(
        graph(model, airline, hotels),
        request(ROUND_TRIP, price=price_range(at_least=900, firm=("at_least",))),
    )
    nothing = await planned(
        graph(model, airline, hotels),
        request(ROUND_TRIP, event_id="req-2", price=price_range(500, firm=("at_most",))),
        "[1,2]",
    )

    totals_kept = [f.total.amount for a in firm.alternatives for f in a.fares]
    assert totals_kept and min(totals_kept) >= 900
    assert model.variables("rank_flights")["hard"] == (
        "the total at least 900.00 USD, the limit placed on this item (total >= 900.00)"
    )
    assert len(nothing.alternatives) == 16  # set aside: the rows stay as they were
    limit = "the total at most 500.00 USD, the limit placed on this item (total <= 500.00)"
    assert notes.set_aside("choice of flights", limit, True) in nothing.note


async def test_a_row_5_past_a_soft_limit_is_kept_by_the_cut_where_one_200_past_is_beaten(
    model, airline, hotels
):
    """One journey, three flights: 1N at 500 in six hours, 2N at 605 in five, 3N at 800 in six.
    2N is 5 past the limit of 600 and the fastest, so no other beats it; 3N is 200 past and
    beaten by 1N on every concern. The limit is a measure, never a cutoff."""
    airline.slots = [
        ("1N", "WW", 0, 10, 6, 500),
        ("2N", "WW", 0, 12, 5, 605),
        ("3N", "WW", 0, 10, 6, 800),
    ]
    one_way = flights(journey("NYC", "LIS", "2026-10-01"))

    plan = await planned(
        graph(model, airline, hotels, rank_rows=2), request(one_way, price=price_range(600))
    )

    lines = model.variables("rank_flights")["lines"]
    assert [line.split(" | ")[2][:4] for line in lines.splitlines()] == ["WW1N", "WW2N"]
    assert line_of(lines, "R02").endswith(
        "breaks: the total at most 600.00 USD, the limit placed on this item"
    )
    assert "code kept the 2 beaten by no other choice" in plan.note
    assert "how far each soft requirement is missed" in plan.note


# The size of a plan


LOOP = [("NYC", "MAD"), ("MAD", "LIS"), ("LIS", "LON"), ("LON", "NYC")]


def every_other_day(n: int, window: int | None = None) -> dict:
    """Flights of `n` journeys round the loop, one every other day from 2026-10-01."""
    start = date(2026, 10, 1)
    return flights(
        *[
            journey(*LOOP[k % 4], str(start + timedelta(days=2 * k)), window, window)
            for k in range(n)
        ]
    )


async def test_an_item_of_eight_journeys_is_planned(model, airline, hotels):
    airline.slots = [("1N", "WW", 0, 6, 7, 600)]  # two offers a journey

    plan = await planned(graph(model, airline, hotels), request(every_other_day(8)))

    assert plan.alternatives and plan.unavailable_reason is None
    assert len(airline.searches) == 8 and len(airline.return_searches) == 1  # the two plain ways


async def test_an_item_of_nine_journeys_is_searched_on_no_day_and_says_why(model, airline, hotels):
    airline.slots = [("1N", "WW", 0, 6, 7, 600)]

    plan = await planned(graph(model, airline, hotels), request(every_other_day(9)))

    assert plan.alternatives == []
    assert (
        plan.unavailable_reason
        == "The Planner does not plan more than 8 journeys in one item: this item has 9."
    )
    assert airline.searches == [] and airline.return_searches == [] and model.prompts() == []


async def test_an_item_of_forty_journeys_is_refused_for_its_journeys_before_its_searches_are_counted(
    model, airline, hotels
):
    plan = await planned(graph(model, airline, hotels), request(every_other_day(40, window=1)))

    assert (
        plan.alternatives == []
        and "more than 8 journeys in one item: this item has 40" in plan.unavailable_reason
    )
    assert airline.searches == [] and airline.return_searches == []


async def test_a_plan_of_six_journeys_stays_under_the_size_of_an_event(model, airline, hotels):
    six = every_other_day(6)
    # four offers a journey
    airline.slots = [("1N", "WW", 0, 6, 7, 600), ("1L", "LC", 0, 20, 7, 450)]

    plan = await planned(graph(model, airline, hotels), request(six))

    size = len(json.dumps(data_of(plan)).encode())
    assert 0 < len(plan.alternatives) <= CAP and size <= planner_plan.EVENT_BYTES
    assert "cheapest" in bases_of(plan)  # the fastest and best value too
    assert len(airline.searches) == 6 and len(airline.return_searches) == 1  # the two plain ways


async def test_a_plan_of_eight_journeys_keeps_its_64_alternatives_by_dropping_spare_fares_first(
    model, airline, hotels
):
    """Four fares an alternative of eight journeys pass the size of an event: the fares holding
    no basis go first, from the last alternative back, and no alternative is dropped."""
    airline.slots = [("1N", "WW", 0, 6, 7, 600), ("1L", "LC", 0, 20, 7, 450)]

    plan = await planned(graph(model, airline, hotels), request(every_other_day(8)))

    size = len(json.dumps(data_of(plan)).encode())
    assert len(plan.alternatives) == 64 and size <= planner_plan.EVENT_BYTES
    fares = [len(a.fares) for a in plan.alternatives]
    assert fares[0] == 4 and fares[-1] == 1 and fares == sorted(fares, reverse=True)
    assert "cheapest" in bases_of(plan)  # the fastest and the best value with it, all nonstop
    assert "the most fitting in the size of an event" not in plan.note
    spare = 4 * 64 - sum(fares)
    assert (
        f"{spare} fares holding no basis were left out, so that the plan fits in the size of an "
        "event."
    ) in plan.note


async def test_alternatives_are_dropped_from_the_end_until_the_plan_fits_keeping_the_three(
    model, airline, hotels, monkeypatch
):
    monkeypatch.setattr(planner_plan, "EVENT_BYTES", 12_000)

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert 3 <= len(plan.alternatives) < 16
    assert len(json.dumps(data_of(plan)).encode()) <= 12_000
    assert {"cheapest", "fastest", "best value"} <= set(bases_of(plan))
    assert (
        f"The plan holds {len(plan.alternatives)} alternatives, "
        "the most fitting in the size of an event."
    ) in plan.note


async def test_a_plan_cut_at_its_places_says_how_many_choices_were_open(
    model, airline, hotels, monkeypatch
):
    monkeypatch.setattr(planner_plan, "CAP", 10)

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert len(plan.alternatives) == 10
    assert (
        "The plan holds 10 alternatives, the most a plan holds, of 16 choices of flights open."
        in plan.note
    )
    assert "size of an event" not in plan.note


async def test_a_row_ranked_in_one_fare_and_a_basis_in_another_takes_one_place(
    model, airline, hotels, monkeypatch
):
    """Two rows ranked in fares other than those of the cheapest and the best value: each is
    one alternative, the basis a mark on another of its fares, so the 16 rows fit in 17 places
    and no sentence on the places is said."""
    monkeypatch.setattr(planner_plan, "CAP", 17)
    model.rank = lambda lines: [ranked("R16", "FLEX"), ranked("R06", "BASIC out, FLEX back")]

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert len(plan.alternatives) == 16
    assert {"cheapest", "best value"} <= set(bases_of(plan))
    assert "the most a plan holds" not in (plan.note or "")


async def test_the_places_of_a_plan_cut_after_the_rows_shown_are_full_and_hold_the_bases(
    model, airline, hotels, monkeypatch
):
    """Of 16 rows, 4 shown, each ranked in its FLEX fare: a row shown holding a basis in
    another fare takes one place, the fill leaves a place for each basis not yet in the plan,
    and the 10 places are full."""
    monkeypatch.setattr(planner_plan, "CAP", 10)
    model.rank = lambda lines: [ranked(code, "FLEX") for code in rows_in(lines)]

    plan = await planned(graph(model, airline, hotels, rank_rows=4), request(ROUND_TRIP))

    assert len(plan.alternatives) == 10
    assert len({numbers(a) for a in plan.alternatives}) == 10  # one alternative a row
    assert {"cheapest", "fastest", "best value"} <= set(bases_of(plan))
    assert (
        "The plan holds 10 alternatives, the most a plan holds, of 16 choices of flights open."
        in plan.note
    )


def test_fewer_places_than_bases_keep_the_first_bases_listed_and_no_other_alternative():
    # `kept` reads only whether an entry is a basis: a name stands in for each choice.
    names = ["other 1", "basis 1", "other 2", "basis 2", "basis 3"]
    entries = [planner_plan.Entry(name, name.startswith("basis")) for name in names]

    def kept(n: int) -> list[str]:
        return [entry.placed for entry in planner_plan.kept(entries, n)]

    assert kept(2) == ["basis 1", "basis 2"]
    assert kept(4) == ["other 1", "basis 1", "basis 2", "basis 3"]


def test_a_plan_given_no_alternative_and_no_reason_says_that_nothing_was_found():
    plan = planner_plan.plan(request(ROUND_TRIP), [], [])

    assert plan.alternatives == []
    assert plan.unavailable_reason == "Nothing was found for this item."


async def test_an_alternative_too_large_for_an_event_alone_is_no_alternative_with_that_reason(
    model, airline, hotels, monkeypatch
):
    monkeypatch.setattr(planner_plan, "EVENT_BYTES", 400)

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert plan.alternatives == [] and "size" in plan.unavailable_reason


# The prompts and the request


async def test_every_prompt_renders_from_the_installed_package(model, airline, hotels):
    await planned(graph(model, airline, hotels), request(ROUND_TRIP))
    await planned(graph(model, airline, hotels), request(stay()), "[1,2]")

    # A file left out of the package and a variable missing from a file both fail here.
    rendered = {name: render(name, **variables) for name, variables in model.asked}
    assert set(rendered) == {"translate_flights", "rank_flights", "translate_stays", "rank_stays"}
    # And a variable handed for no slot of the file fails here too: the names handed by the
    # graph, but the two booleans of the flights, read by the marks alone, equal the file's slots, read by
    # Python's own reader of a format string.
    for name, variables in model.asked:
        written = resources.files(prompts).joinpath(f"{name}.v1.md").read_text(encoding="utf-8")
        slots = {slot for _, slot, _, _ in Formatter().parse(written) if slot}
        told = {"whole_search", "part_search"} if name.endswith("flights") else set()
        assert set(variables) == slots | told, name


async def test_both_suppliers_are_asked_for_the_whole_party(model, airline, hotels):
    family = {"children": [{"age": 1, "own_seat": False}, {"age": 7, "own_seat": True}]}

    await planned(graph(model, airline, hotels), request(ROUND_TRIP, **family))
    await planned(graph(model, airline, hotels), request(stay(), **family), "[1,2]")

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
    assert journeys_of(second.alternatives[0])[0].segments[0].origin == "YTO"  # on the same thread


@pytest.mark.parametrize(
    ("wanted", "held", "expire"),
    [
        (request(ROUND_TRIP), "offers", lambda airline, hotels: airline.expired.add("1C")),
        (request(stay()), "stays", lambda airline, hotels: hotels.expired.add("Grande Avenida")),
    ],
    ids=["flights", "stays"],
)
@pytest.mark.parametrize("dropping", [False, True])
async def test_the_validator_hands_back_the_offers_only_where_it_drops_one(
    model, airline, hotels, wanted, held, expire, dropping
):
    """Every value handed back is written to the checkpoint again, on the event loop."""
    if dropping:
        expire(airline, hotels)
    config = {"configurable": {"thread_id": "one"}}
    updates, states = {}, []
    async for mode, given in graph(model, airline, hotels).astream(
        {"request": wanted}, config=config, stream_mode=["updates", "values"]
    ):
        if mode == "updates":
            updates |= given
        else:
            states.append(given.get(held, []))

    kind = "flights" if held == "offers" else "stays"
    found = updates[f"{kind}_search"][held]
    every = [offer for group in found for offer in group.offers] if held == "offers" else found
    left = states[-1]
    kept = [offer for group in left for offer in group.offers] if held == "offers" else left
    now = datetime.now(UTC)
    assert kept == [offer for offer in every if offer.valid_until > now]
    assert (len(kept) < len(every)) == dropping
    assert (held in (updates[f"{kind}_validator"] or {})) == dropping


async def test_its_checkpointer_refuses_none_of_the_classes_held_by_its_state(
    model, airline, hotels
):
    """Each item runs twice on one thread, so the second run restores the first one's state.
    The checkpointer of the graph as built refuses every class of the Planner's own not listed
    in `CHECKPOINTED`: no class may be refused, and the plans must equal those of the same
    graph on a plain `InMemorySaver()`, which restores any class."""
    model.translation = translated(
        hard=[predicate("arrival_time", "<=", "22:00", reading="we must land by 22:00")],
        soft=[liking("nonstop", "high", predicate("stops", "==", "0"))],
        order=[ordering("price")],
    )
    model.rank = lambda lines: [ranked("R01"), ranked("R02", "FLEX", "dearer")]
    model.stays_translation = translated(hard=[predicate("stars", ">=", "4")])
    model.rank_stays = lambda lines: [ranked_stay("R01")]

    async def each_item_twice(permissive: bool) -> list:
        plans = []
        for wanted, item in ((ROUND_TRIP, 1), (stay(), 2)):
            compiled, asked = graph(model, airline, hotels), request(wanted)
            if permissive:
                compiled.checkpointer = InMemorySaver()  # the same graph, on LangGraph's default
            await planned(compiled, asked, f"[1,{item}]")
            plans.append(await planned(compiled, asked, f"[1,{item}]"))
        return plans

    events: list = []
    unregister = register_serde_event_listener(events.append)
    try:
        as_built = await each_item_twice(permissive=False)
    finally:
        unregister()

    # A refused class comes back as its data, and pydantic rebuilds it, so the plans alone
    # cannot show a refusal: LangGraph's event can.
    assert [event for event in events if event["kind"] == "msgpack_blocked"] == []
    assert as_built == await each_item_twice(permissive=True)


def test_the_graphs_state_refuses_a_name_it_does_not_declare():
    """The state is built strictly, so a value handed under a name of no field fails where the
    state is built, by that name, and is never dropped."""
    with pytest.raises(ValidationError) as refused:
        PlannerState(request=request(ROUND_TRIP), known_before="aisle seats")
    (error,) = refused.value.errors()
    assert (error["type"], error["loc"]) == ("extra_forbidden", ("known_before",))


async def test_the_wishes_reach_both_prompts_as_the_planners_own_template_renders_them(
    model, airline, hotels
):
    must = {"words": "a window seat", "strength": "must", "judged": "item"}
    await planned(graph(model, airline, hotels), request(ROUND_TRIP, wishes=[must]))

    rendered = prompts.item_wishes(request(ROUND_TRIP, wishes=[must]).wishes)
    assert model.variables("translate_flights")["wishes"] == rendered
    assert model.variables("rank_flights")["wishes"] == rendered


async def test_each_ranking_is_told_the_most_entries_read_from_its_answer(model, airline, hotels):
    """The count named by the prompts is the count held by the reading of the answer, so no
    entry asked for is dropped as past it."""
    await planned(graph(model, airline, hotels), request(ROUND_TRIP))
    await planned(graph(model, airline, hotels), request(stay()), "[1,2]")

    assert model.variables("rank_flights")["keep"] == RANKED_AT_MOST
    assert model.variables("rank_stays")["keep"] == RANKED_AT_MOST


def test_the_agent_module_knows_nothing_of_events():
    from planner import agent

    assert hasattr(agent.agent, "ainvoke")  # a compiled graph, as its developer built it
    assert not hasattr(agent, "eda")  # its events consumed and produced are declared in app.py


def test_the_app_hosting_the_agent_declares_the_events_consumed_and_produced(monkeypatch):
    attached = {}
    attach = eda.attach

    def recorded(app, agent, **declared):
        attached.update(app=app, agent=agent, **declared)
        return attach(app, agent, **declared)

    monkeypatch.setattr(eda, "attach", recorded)
    monkeypatch.setattr(console, "configure_logging", lambda: None)  # the tests' logging kept
    monkeypatch.setenv("COMPONENT_NAME", "PlannerAgent")
    monkeypatch.delitem(sys.modules, "planner.app", raising=False)

    hosting = importlib.import_module("planner.app")

    from planner import agent

    assert attached["app"] is hosting.app and attached["agent"] is agent.agent
    assert isinstance(hosting.activator, Activator)
    assert attached["consumes"].classes == (PlanRequested,)
    assert attached["produces"] is PlanProposed
    # every plan about its request's subject, and in its request's lane
    assert attached["echo"] == eda.echo("subject", "partitionkey")


async def test_the_app_checks_the_model_route_before_the_activator_starts(monkeypatch):
    opened = []

    @asynccontextmanager
    async def never_opened(client_name, start="now"):
        opened.append(client_name)
        yield None

    monkeypatch.setattr(connect, "event_broker", never_opened)
    monkeypatch.setattr(console, "configure_logging", lambda: None)
    monkeypatch.delenv("PLANNER_MODEL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.setenv("COMPONENT_NAME", "PlannerAgent")
    monkeypatch.delitem(sys.modules, "planner.app", raising=False)

    hosting = importlib.import_module("planner.app")

    with pytest.raises(RuntimeError, match="PLANNER_MODEL or LLM_MODEL"):
        async with hosting.app.router.lifespan_context(hosting.app):
            pass
    assert opened == []


def hosted(model, airline, hotels, monkeypatch, published: list | None = None):
    """The Planner's graph on the fakes, behind an activator built with the app's declarations on a
    stub broker: the handlers subscribed, by type, and the activator."""
    handlers = {}

    class StubBroker:
        async def publish(self, event_type, source, data, id=None, attributes=None) -> WireEvent:
            if published is None:
                raise AssertionError("nothing is published")
            event = WireEvent(
                id=id or "p-1", type=event_type, source=source, data=data, **attributes
            )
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
    activator = Activator(graph(model, airline, hotels), **declarations(monkeypatch), source="PlannerAgent")  # fmt: skip
    return handlers, activator


async def test_a_valid_request_published_with_no_key_is_parked_before_any_model_is_asked(
    model, airline, hotels, monkeypatch
):
    """The Planner echoes the request's key on its plan: a request with none is an invalid event
    at the start, naming the attribute, and nothing is searched, asked or published."""
    handlers, activator = hosted(model, airline, hotels, monkeypatch)
    asked = WireEvent(
        id="req-9",
        type=PLAN_REQUESTED,
        source="RequestTripScript",
        data=data_of(request(stay())),
        subject="a subject of the requester's",
    )

    async with activator.running():
        with pytest.raises(InvalidEventFormat, match="partitionkey") as parked:
            await handlers[PLAN_REQUESTED](asked)
    assert PLAN_REQUESTED in str(parked.value) and "req-9" in str(parked.value)
    assert model.asked == [] and hotels.asked == []


async def test_a_request_holding_a_field_unknown_to_its_class_is_planned_as_any_other(
    model, airline, hotels, monkeypatch
):
    """The class refuses an undeclared field where a fact is built, and the activator reads an
    inbound event tolerantly: a field of a later build is ignored, never refused."""
    published: list[WireEvent] = []
    handlers, activator = hosted(model, airline, hotels, monkeypatch, published)
    asked = WireEvent(
        id="req-1",
        type=PLAN_REQUESTED,
        source="RequestTripScript",
        data={**data_of(request(stay())), "seating": "together"},
        partitionkey="a lane",
        subject="a subject",
    )

    async with activator.running():
        await handlers[PLAN_REQUESTED](asked)

    (plan,) = published
    assert (plan.type, plan.causationid) == (PLAN_PROPOSED, "req-1")
    assert (plan.subject, plan.partitionkey) == ("a subject", "a lane")
    assert PlanProposed.model_validate(plan.data).alternatives


async def test_hosted_by_the_activator_it_copies_a_key_and_a_subject_it_cannot_read(
    model, airline, hotels, monkeypatch, caplog
):
    published: list[WireEvent] = []
    handlers, activator = hosted(model, airline, hotels, monkeypatch, published)
    asked = WireEvent(
        id="req-1",
        type=PLAN_REQUESTED,
        source="RequestTripScript",
        data=data_of(request(stay())),
        correlationid="req-1",
        partitionkey='a lane, of no shape: ,:"é',
        subject="a subject of the requester's",
    )

    with caplog.at_level(logging.INFO, logger="PlannerAgent"):
        async with activator.running():
            await handlers[PLAN_REQUESTED](asked)

    (plan,) = published
    assert plan.type == PLAN_PROPOSED
    assert (plan.causationid, plan.correlationid) == ("req-1", "req-1")
    # Both copied byte for byte from the request, unread: the Planner reads no key.
    assert plan.subject == "a subject of the requester's"
    assert plan.partitionkey == 'a lane, of no shape: ,:"é'
    # Its log lines name the request by its event id.
    assert any("request req-1" in record.getMessage() for record in caplog.records)
    assert PlanProposed.model_validate(plan.data).alternatives  # a valid contract, on the wire
    # money as text
    assert isinstance(plan.data["alternatives"][0]["fares"][0]["total"]["amount"], str)


async def test_a_plan_request_with_an_amount_too_large_for_money_is_parked_as_never_valid(
    model, airline, hotels, monkeypatch
):
    handlers, activator = hosted(model, airline, hotels, monkeypatch)
    too_large = {"at_most": {"amount": {"amount": "1e30", "currency": "USD"}, "firm": True}}
    data = {**data_of(request(ROUND_TRIP)), "price": too_large}
    asked = WireEvent(
        id="req-1",
        type=PLAN_REQUESTED,
        source="RequestTripScript",
        data=data,
        partitionkey="a lane",
    )

    async with activator.running():
        with pytest.raises(InvalidEventFormat):  # parked or acknowledged, never delivered again
            await handlers[PLAN_REQUESTED](asked)
    assert airline.searches == []


# The classes of the model's answers: each call's `response_format`.
ANSWERS = [Translation, Ranking, ranking_for(["R01a", "R01b"])]


def test_every_answer_asked_of_the_model_is_a_class_of_the_list():
    """Each call of `ask` in the Planner names its answer's class: a translation, or a ranking
    built for the codes shown."""
    calls = [
        node
        for path in Path(planner_plan.__file__).parent.glob("*.py")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "ask"
    ]
    assert sorted(ast.unparse(call.args[1]) for call in calls) == ["Translation", "ranking_for(codes)"]  # fmt: skip


# The classes of a supplier's values, by their names in a JSON schema.
SUPPLIED = {"Stay", "StayFare"}


def classes_in(schema: dict) -> set[str]:
    """The names of the classes held by a JSON schema at any depth: its own and its
    definitions'."""
    defined = schema.get("$defs", {})
    names = {schema.get("title"), *(d.get("title") for d in defined.values())}
    return {*(key.rsplit("__", 1)[-1] for key in defined), *names} - {None}


@pytest.mark.parametrize("answer", ANSWERS)
def test_no_answer_of_the_model_reaches_a_supplier_value_through_its_schema(answer):
    """The premise of the class "supplier value" of the Front Desk's records: no model writes a
    `Stay` or a `StayFare`. The Planner's code copies the hotel's offer into its plan, and the
    schema of no answer of the model holds either class."""
    assert SUPPLIED <= classes_in(Alternative.model_json_schema())  # the search finds them
    assert not SUPPLIED & classes_in(answer.model_json_schema())


@pytest.mark.parametrize("answer", ANSWERS)
def test_no_model_fills_a_union_every_value_is_text_or_a_plain_optional(answer):
    schema = answer.model_json_schema()
    text = json.dumps(schema)
    assert "discriminator" not in text and "oneOf" not in text
    for definition in [schema, *schema.get("$defs", {}).values()]:
        for name, field in definition["properties"].items():
            if "anyOf" in field:  # only a plain optional: one kind of value, or null
                assert len(field["anyOf"]) == 2 and {"type": "null"} in field["anyOf"], name
