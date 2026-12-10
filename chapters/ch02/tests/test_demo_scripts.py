"""Chapter-level tests: what the three demo scripts publish, and how a plan is matched."""

import json

import pytest
from malformed_request import NOT_A_PLAN_REQUEST
from overlapping_requests import nairobi_trip, sydney_trip
from pydantic import ValidationError
from request_trip import answers, lisbon_trip, request_plans

from agentic_eda.broker import WireEvent
from supplier_world import world
from travel_agency.event_types import PLAN_PROPOSED, PLAN_REQUESTED
from travel_agency.events.planning import PlanRequested


class RecordingBroker:
    def __init__(self) -> None:
        self.published: list[WireEvent] = []

    async def publish(self, event_type, source, data, id=None, attributes=None) -> WireEvent:
        event = WireEvent(id=id or f"e-{len(self.published)}", type=event_type, source=source, data=data, **attributes)  # fmt: skip
        self.published.append(event)
        return event


def plan(**attributes) -> WireEvent:
    return WireEvent(id="p-1", type=PLAN_PROPOSED, source="PlannerAgent", data={}, **attributes)


def test_the_running_example_is_the_trip_chapter_1_opens_with_one_request_per_item():
    flights, madrid, lisbon = lisbon_trip()
    flown = [(j.origin, j.destination) for j in flights.wanted.journeys]
    assert flown == [("NYC", "MAD"), ("MAD", "LIS"), ("LIS", "NYC")]  # one item of three journeys
    assert [stay.wanted.city for stay in (madrid, lisbon)] == ["MAD", "LIS"]
    assert (madrid.wanted.check_out - madrid.wanted.check_in).days == 3  # three days in Madrid
    assert [request.item for request in (flights, madrid, lisbon)] == [1, 2, 3]
    assert len({request.trip_id for request in (flights, madrid, lisbon)}) == 1
    assert all((r.adults, r.children, r.budget) == (2, [], None) for r in (flights, madrid, lisbon))
    assert all(j.days_before is None and j.days_after is None for j in flights.wanted.journeys)


async def test_a_trips_requests_are_one_workflow_each_ordered_within_its_item():
    broker = RecordingBroker()
    trip = lisbon_trip()

    requests = await request_plans(broker, trip)

    assert [r.type for r in requests] == [PLAN_REQUESTED] * 3
    assert [json.loads(r.partitionkey) for r in requests] == [[trip[0].trip_id, n] for n in (1, 2, 3)]
    assert len({r.correlationid for r in requests}) == 1  # one workflow
    assert requests[0].correlationid not in (requests[0].id, str(trip[0].trip_id))  # a label of its own
    assert PlanRequested.model_validate(requests[0].data) == trip[0].model_copy(update={"attributes_": None})
    assert "days_before" not in requests[0].data["wanted"]["journeys"][0]  # unset, so left out
    assert requests[0].data["budget"] is None  # required, so there, null included


async def test_every_trip_is_a_workflow_of_its_own():
    broker = RecordingBroker()
    first = await request_plans(broker, nairobi_trip())
    second = await request_plans(broker, sydney_trip())
    assert first[0].correlationid != second[0].correlationid
    assert {r.partitionkey for r in first}.isdisjoint(r.partitionkey for r in second)


async def test_a_plan_answers_the_request_it_names_as_its_cause():
    first, second, _ = await request_plans(RecordingBroker(), lisbon_trip())

    assert answers(first, plan(causationid=first.id, correlationid=first.correlationid))
    assert not answers(first, plan(causationid=second.id, correlationid=first.correlationid))  # another item  # fmt: skip
    assert not answers(first, plan())  # an event outside any workflow


def test_the_malformed_request_breaks_the_contract_in_three_places():
    with pytest.raises(ValidationError) as rejected:
        PlanRequested.model_validate(NOT_A_PLAN_REQUEST)
    broken = {error["loc"][0] for error in rejected.value.errors()}
    assert broken == {"wanted", "adults", "budget"}


@pytest.mark.parametrize("trip", [lisbon_trip(), nairobi_trip(), sydney_trip()])
def test_every_city_a_demo_names_is_one_the_suppliers_know(trip):
    for request in trip:
        wanted = request.wanted
        if wanted.kind == "flights":
            codes = [code for j in wanted.journeys for code in (j.origin, j.destination)]
        else:
            codes = [wanted.city]
        for code in codes:
            assert code in world.CITIES, code
