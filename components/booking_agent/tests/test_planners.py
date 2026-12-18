"""The stand-in Planner of Booking's tests and evaluation: a code agent attached through the
library, as the Planner is, its delivery stepped in two modes, and each of its answers found
by the request named in its `causationid`.

The requests here are a Trip's own, published as Booking publishes them: under the ids recorded
by the Trip, with the trip's id as their subject. No Booking agent runs: the stand-in alone is
under test, and the broker's delivery loop runs by itself, as a component's activator runs it."""

from contextlib import asynccontextmanager

import pytest
from agentic_eda import connect
from agentic_eda.contracts import render_key
from agentic_eda.delivery import delivering
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.publishing import publish_fact
from conftest import ANNA, DAVID, J, P, flights, flown, stay, stayed
from conftest import d as day
from conftest import trip as trip_of
from planners import SOURCE, Planner, answer_to, expected
from travel_agency.event_types import PLAN_PROPOSED
from travel_agency.events.planning import PlanProposed
from trips import opened

PAIR = trip_of(flights(1, [P(ANNA), P(DAVID)], J(10), J(14)), stay(2, [P(ANNA), P(DAVID)], 10, 14))
FOUND = {1: [flown([day(10), day(14)], [300])], 2: [stayed(day(10), day(14), [400])]}


@pytest.fixture
async def broker():
    broker = InMemoryBroker()
    async with delivering(broker):
        yield broker


def connected(monkeypatch, broker: InMemoryBroker, planner: Planner) -> None:
    """The stand-in connects to its stepped delivery under its client name, and anyone else to
    the broker itself."""

    @asynccontextmanager
    async def event_broker(client_name, start="now"):
        yield planner.delivery if client_name == SOURCE else broker

    monkeypatch.setattr(connect, "event_broker", event_broker)


async def published(broker: InMemoryBroker, asked) -> None:
    """A Trip's plan request, published as Booking publishes it: under its id, about its trip,
    in the lane of the trip and its item."""
    await publish_fact(
        broker,
        "BookingAgent",
        asked.request,
        id=asked.request_id,
        subject="1",
        order_by=(1, asked.item),
    )


def answered(broker: InMemoryBroker) -> list[PlanProposed]:
    return [e for e in broker.published if e.type == PLAN_PROPOSED]


async def test_in_the_immediate_mode_each_request_is_answered_in_the_settling_of_its_publish(
    monkeypatch, broker
):
    planner = Planner(broker, expected(1, FOUND))
    connected(monkeypatch, broker, planner)
    _, asked = opened(PAIR)
    async with planner.running():
        for each in asked:
            await published(broker, each)
        await broker.settled()

    answers = answered(broker)
    assert [answer.causationid for answer in answers] == [each.request_id for each in asked]
    assert [answer.subject for answer in answers] == ["1", "1"]  # the request's own, echoed
    assert [answer.partitionkey for answer in answers] == [render_key((1, 1)), render_key((1, 2))]
    plans = [PlanProposed.model_validate(answer.data) for answer in answers]
    assert [plan.alternatives for plan in plans] == [FOUND[1], FOUND[2]]
    assert planner.answered == [each.request_id for each in asked]
    assert broker.failed == []


async def test_in_the_immediate_mode_an_item_found_with_nothing_is_answered_with_a_reason(
    monkeypatch, broker
):
    planner = Planner(broker, expected(1, {1: FOUND[1], 2: []}))
    connected(monkeypatch, broker, planner)
    _, asked = opened(PAIR)
    async with planner.running():
        for each in asked:
            await published(broker, each)
        await broker.settled()

    stay_plan = PlanProposed.model_validate(answer_to(broker, asked[1].request_id).data)
    assert stay_plan.alternatives == [] and stay_plan.unavailable_reason


async def test_in_the_held_mode_a_request_is_answered_when_the_driver_names_it(monkeypatch, broker):
    planner = Planner(broker, expected(1, FOUND), held=True)
    connected(monkeypatch, broker, planner)
    _, (flights_asked, stay_asked) = opened(PAIR)
    async with planner.running():
        await published(broker, flights_asked)
        await published(broker, stay_asked)
        await broker.settled()
        kept = [event.id for event in planner.delivery.kept]
        none_yet = answered(broker)
        by_key = await planner.answer(key=render_key((1, 2)))
        by_id = await planner.answer(id=flights_asked.request_id)

    assert kept == [flights_asked.request_id, stay_asked.request_id]
    assert none_yet == []
    assert (by_key.causationid, by_id.causationid) == (stay_asked.request_id, flights_asked.request_id)  # fmt: skip
    assert answered(broker) == [by_key, by_id]
    assert planner.delivery.kept == []


async def test_in_the_held_mode_a_request_never_named_is_left_unanswered(monkeypatch, broker):
    planner = Planner(broker, expected(1, FOUND), held=True)
    connected(monkeypatch, broker, planner)
    _, (flights_asked, stay_asked) = opened(PAIR)
    async with planner.running():
        await published(broker, flights_asked)
        await published(broker, stay_asked)
        await broker.settled()
        await planner.answer(id=stay_asked.request_id)

    assert [event.id for event in planner.delivery.kept] == [flights_asked.request_id]
    assert [answer.causationid for answer in answered(broker)] == [stay_asked.request_id]


async def test_in_the_held_mode_a_request_named_by_no_kept_event_raises(monkeypatch, broker):
    planner = Planner(broker, expected(1, FOUND), held=True)
    connected(monkeypatch, broker, planner)
    async with planner.running():
        with pytest.raises(LookupError, match="no request kept"):
            await planner.answer(id="a request never published")
        with pytest.raises(TypeError, match="by its key or by its event id"):
            await planner.answer()


async def test_a_request_under_a_key_not_expected_is_never_answered(monkeypatch, broker):
    planner = Planner(broker, expected(1, {2: FOUND[2]}))
    connected(monkeypatch, broker, planner)
    _, (flights_asked, _) = opened(PAIR)
    async with planner.running():
        await published(broker, flights_asked)
        await broker.settled()

    ((_, error),) = broker.failed
    assert isinstance(error, LookupError) and render_key((1, 1)) in str(error)
    assert answered(broker) == []


async def test_a_stand_in_stopped_answers_nothing_more(monkeypatch, broker):
    planner = Planner(broker, expected(1, FOUND))
    connected(monkeypatch, broker, planner)
    _, (flights_asked, _) = opened(PAIR)
    async with planner.running():
        pass
    await published(broker, flights_asked)
    await broker.settled()

    assert answered(broker) == [] and broker.failed == []


async def test_the_answer_to_a_request_is_the_one_plan_naming_it(monkeypatch, broker):
    planner = Planner(broker, expected(1, FOUND))
    connected(monkeypatch, broker, planner)
    _, (flights_asked, _) = opened(PAIR)
    async with planner.running():
        await published(broker, flights_asked)
        await broker.settled()

    assert answer_to(broker, flights_asked.request_id).causationid == flights_asked.request_id
    with pytest.raises(LookupError, match="no plan answers"):
        answer_to(broker, "a request never published")
    again = answer_to(broker, flights_asked.request_id)
    await broker.publish(again.type, again.source, again.data, attributes={"causationid": again.causationid})  # fmt: skip
    with pytest.raises(LookupError, match="2 plans answer"):
        answer_to(broker, flights_asked.request_id)
