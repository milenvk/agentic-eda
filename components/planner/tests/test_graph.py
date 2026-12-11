"""Unit tests for the Planner's graph, and for the agent as the activator hosts it."""

import asyncio
import importlib
import json
import sys
from contextlib import asynccontextmanager
from datetime import date, timedelta
from decimal import Decimal

import pytest
from conftest import (
    ROUND_TRIP,
    flights,
    graph,
    journey,
    journeys_of,
    liking,
    ordering,
    planned,
    predicate,
    ranked,
    ranked_stay,
    request,
    stay,
    totals,
    translated,
)
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.event_hooks import register_serde_event_listener

from agentic_eda import connect, console, eda
from agentic_eda.activator import Activator
from agentic_eda.broker import PoisonPill, WireEvent
from agentic_eda.contracts import data_of
from planner import plan as planner_plan
from planner import prompts
from planner.graph import build_graph
from planner.plan import CAP
from planner.prompts import render
from planner.ranking import Ranking, ranking_for
from planner.wishes import Translation
from travel_agency.event_types import PLAN_PROPOSED, PLAN_REQUESTED
from travel_agency.events.planning import PlanProposed, PlanRequested


def ids(alternative) -> tuple[str, ...]:
    offered = alternative.offered
    if offered.kind == "stay":
        return (offered.offer.offer_id,)
    return tuple(ticket.offer.offer_id for ticket in offered.tickets)


def departures(alternative) -> tuple[date, ...]:
    return tuple(j.segments[0].departs.date() for j in journeys_of(alternative))


# Routing


async def test_a_flights_item_is_planned_by_the_flights_specialist_alone(model, airline, hotels):
    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert airline.searches and not hotels.asked
    assert model.prompts() == ["translate_flights", "rank_flights"]
    assert {alternative.offered.kind for alternative in plan.alternatives} == {"flights"}


async def test_a_stay_is_planned_by_the_stays_specialist_alone(model, airline, hotels):
    plan = await planned(graph(model, airline, hotels), request(stay(), item=2), "[1,2]")

    assert hotels.asked and not airline.searches
    assert model.prompts() == ["translate_stays", "rank_stays"]
    assert (plan.trip_id, plan.item, plan.request_id) == (1, 2, "1-2")  # the request answered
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
    plan = await planned(
        graph(model, airline, hotels), request(eight_days_to_begin, item=2), "[1,2]"
    )

    assert plan.alternatives == []
    assert "does not search a window of more than 3 days" in plan.unavailable_reason
    assert hotels.asked == []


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
    plan = await planned(graph(model, airline, hotels), request(later, item=2), "[1,2]")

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
    plan = await planned(
        graph(model, airline, hotels), request(from_the_first_day, item=2), "[1,2]"
    )

    assert plan.alternatives == [] and plan.unavailable_reason
    assert hotels.asked == []


# The budget


async def test_a_budget_below_every_offer_neither_drops_nor_reorders_an_alternative(
    model, airline, hotels
):
    # Whether an alternative is over the item's budget is the Booking agent's judgement.
    model.rank = lambda lines: [ranked("R16"), ranked("R02", "FLEX")]

    without = await planned(graph(model, airline, hotels), request(ROUND_TRIP))
    below = await planned(graph(model, airline, hotels), request(ROUND_TRIP, budget=500))

    assert min(totals(without.alternatives)) == Decimal("720.00")
    assert len(below.alternatives) == 16 and below.unavailable_reason is None  # one a row
    assert below.alternatives == without.alternatives  # every one, in the same order
    assert below.note == without.note
    assert "budget on this item: 500.00 USD" in model.asked[-2][1]["item"]  # shown, never applied

    without = await planned(graph(model, airline, hotels), request(stay(), item=2), "[1,2]")
    below = await planned(
        graph(model, airline, hotels), request(stay(), item=2, budget=100), "[1,2]"
    )

    assert min(totals(without.alternatives)) == Decimal("210.00")
    assert len(below.alternatives) == 4 and below.unavailable_reason is None  # one a row
    assert below.alternatives == without.alternatives
    assert below.note == without.note
    assert "budget on this item: 100.00 USD" in model.asked[-2][1]["item"]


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
    airline.slots = [("N1", "WW", 0, 6, 7, 600)]  # two offers a journey

    plan = await planned(graph(model, airline, hotels), request(every_other_day(8)))

    assert plan.alternatives and plan.unavailable_reason is None
    assert len(airline.searches) == 8 and len(airline.return_searches) == 1  # the two plain ways


async def test_an_item_of_nine_journeys_is_searched_on_no_day_and_says_why(model, airline, hotels):
    airline.slots = [("N1", "WW", 0, 6, 7, 600)]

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
    airline.slots = [("N1", "WW", 0, 6, 7, 600), ("L1", "LC", 0, 20, 7, 450)]

    plan = await planned(graph(model, airline, hotels), request(six))

    size = len(json.dumps(data_of(plan)).encode())
    assert 0 < len(plan.alternatives) <= CAP and size <= planner_plan.EVENT_BYTES
    assert "cheapest" in {a.basis for a in plan.alternatives}  # the fastest and best value too
    assert len(airline.searches) == 6 and len(airline.return_searches) == 1  # the two plain ways


async def test_alternatives_are_dropped_from_the_end_until_the_plan_fits_keeping_the_three(
    model, airline, hotels, monkeypatch
):
    monkeypatch.setattr(planner_plan, "EVENT_BYTES", 12_000)

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert 3 <= len(plan.alternatives) < 16
    assert len(json.dumps(data_of(plan)).encode()) <= 12_000
    assert {"cheapest", "fastest", "best value"} <= {a.basis for a in plan.alternatives}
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


async def test_a_plan_cut_at_its_places_counts_the_alternatives_open_where_more_than_the_rows(
    model, airline, hotels, monkeypatch
):
    """Two rows ranked in fares other than those of the cheapest and the best value: 16 rows
    and those two bases make 18 alternatives."""
    monkeypatch.setattr(planner_plan, "CAP", 17)
    model.rank = lambda lines: [ranked("R16", "FLEX"), ranked("R06", "BASIC out, FLEX back")]

    plan = await planned(graph(model, airline, hotels), request(ROUND_TRIP))

    assert len(plan.alternatives) == 17
    assert (
        "The plan holds 17 alternatives, the most a plan holds, of 18 choices of flights open."
        in plan.note
    )


def test_fewer_places_than_bases_keep_the_first_bases_listed_and_no_other_alternative():
    # `kept` reads only whether an entry is a basis: a name stands in for each alternative.
    names = ["other 1", "basis 1", "other 2", "basis 2", "basis 3"]
    entries = [planner_plan.Entry(name, name.startswith("basis")) for name in names]

    def kept(n: int) -> list[str]:
        return [entry.alternative for entry in planner_plan.kept(entries, n)]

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
    await planned(graph(model, airline, hotels), request(stay(), item=2), "[1,2]")

    # A file left out of the package and a variable missing from a file both fail here.
    rendered = {name: render(name, **variables) for name, variables in model.asked}
    assert set(rendered) == {"translate_flights", "rank_flights", "translate_stays", "rank_stays"}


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
    assert journeys_of(second.alternatives[0])[0].segments[0].origin == "YTO"  # on the same thread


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
            compiled, asked = graph(model, airline, hotels), request(wanted, item=item)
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


async def test_what_is_known_of_the_trip_reaches_the_translation_as_its_context(
    model, airline, hotels
):
    class Known:
        def __init__(self) -> None:
            self.asked: list[str] = []

        async def context_for(self, key: str) -> str:
            self.asked.append(key)
            return "prefers aisle seats"

    known = Known()
    compiled = build_graph(ask=model, airline=airline, hotels=hotels, hydration=known)

    await planned(compiled, request(ROUND_TRIP))

    assert known.asked == ["1"]  # by the trip's id
    assert model.variables("translate_flights")["context"] == "prefers aisle seats"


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
    monkeypatch.setattr(
        prompts.litellm,
        "get_supported_openai_params",
        lambda **_: ["response_format", "max_tokens"],
    )
    monkeypatch.setenv("PLANNER_MODEL", "some/model")
    monkeypatch.setenv("COMPONENT_NAME", "PlannerAgent")
    monkeypatch.delitem(sys.modules, "planner.app", raising=False)

    hosting = importlib.import_module("planner.app")

    from planner import agent

    assert attached["app"] is hosting.app and attached["agent"] is agent.agent
    assert attached["consumes"].classes == (PlanRequested,)
    assert attached["produces"] is PlanProposed


async def test_hosted_by_the_activator_it_answers_an_item_under_the_items_key(
    model, airline, hotels, monkeypatch
):
    published: list[WireEvent] = []
    handlers = {}

    class StubBroker:
        async def publish(self, event_type, source, data, id=None, attributes=None) -> WireEvent:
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
    asked = WireEvent(
        id="req-1", type=PLAN_REQUESTED, source="RequestTripScript", data=data, partitionkey="[1,1]"
    )

    async with activator.running():
        with pytest.raises(PoisonPill):  # parked or acknowledged, never delivered again
            await handlers[PLAN_REQUESTED](asked)
    assert airline.searches == []


@pytest.mark.parametrize("answer", [Translation, Ranking, ranking_for(["R01a", "R01b"])])
def test_no_model_fills_a_union_every_value_is_text_or_a_plain_optional(answer):
    schema = answer.model_json_schema()
    text = json.dumps(schema)
    assert "discriminator" not in text and "oneOf" not in text
    for definition in [schema, *schema.get("$defs", {}).values()]:
        for name, field in definition["properties"].items():
            if "anyOf" in field:  # only a plain optional: one kind of value, or null
                assert len(field["anyOf"]) == 2 and {"type": "null"} in field["anyOf"], name
