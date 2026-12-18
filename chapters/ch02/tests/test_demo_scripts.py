"""Chapter-level tests: what the three demo scripts publish, and how a plan is matched."""

from datetime import UTC, date, datetime

import pytest
from malformed_request import NOT_A_PLAN_REQUEST
from overlapping_requests import first_day, nairobi_trip, sydney_trip
from pydantic import ValidationError
from request_trip import FRIDAY, MONDAY, ahead, answers, lisbon_trip, plan_lines, request_plans, wishes

from agentic_eda.broker import WireEvent
from agentic_eda.contracts import render_key
from supplier_world import world
from travel_agency.event_types import PLAN_PROPOSED, PLAN_REQUESTED
from travel_agency.events.planning import PlanProposed, PlanRequested, Wish


class RecordingBroker:
    def __init__(self) -> None:
        self.published: list[WireEvent] = []

    async def publish(self, event_type, source, data, id=None, attributes=None) -> WireEvent:
        event = WireEvent(id=id or f"e-{len(self.published)}", type=event_type, source=source, data=data, **attributes)  # fmt: skip
        self.published.append(event)
        return event


def plan(**attributes) -> WireEvent:
    return WireEvent(id="p-1", type=PLAN_PROPOSED, source="PlannerAgent", data={}, **attributes)


def requests_of(trip) -> list[PlanRequested]:
    return [request for _, request in trip.items]


def test_the_running_example_is_the_trip_chapter_1_opens_with_one_request_per_item():
    trip = lisbon_trip()
    flights, madrid, lisbon = requests_of(trip)
    flown = [(j.origin, j.destination) for j in flights.wanted.journeys]
    assert flown == [("NYC", "MAD"), ("MAD", "LIS"), ("LIS", "NYC")]  # one item of three journeys
    assert [stay.wanted.city for stay in (madrid, lisbon)] == ["MAD", "LIS"]
    assert (madrid.wanted.check_out - madrid.wanted.check_in).days == 3  # three days in Madrid
    assert [item for item, _ in trip.items] == [1, 2, 3]  # the script's own numbers
    assert all((r.adults, r.children, r.price) == (2, [], None) for r in (flights, madrid, lisbon))
    assert all(j.days_before is None and j.days_after is None for j in flights.wanted.journeys)


def test_the_demos_days_are_counted_from_today_on_their_own_days_of_the_week():
    assert ahead(MONDAY, weeks=21, today=date(2026, 12, 12)) == date(2027, 5, 10)
    assert ahead(FRIDAY, weeks=28, today=date(2026, 12, 12)) == date(2027, 7, 2)
    today = datetime.now(UTC).date()
    flights, madrid, _ = requests_of(lisbon_trip())
    leaving = flights.wanted.journeys[0].departure_date
    assert leaving.weekday() == MONDAY and 147 <= (leaving - today).days < 154
    assert madrid.wanted.check_in == leaving
    assert first_day().weekday() == FRIDAY and (first_day() - today).days >= 196
    nairobi, sydney = requests_of(nairobi_trip())[0], requests_of(sydney_trip())[0]
    assert nairobi.wanted.journeys[0].departure_date == first_day()
    assert (sydney.wanted.journeys[0].departure_date - first_day()).days == 1


async def test_a_trips_requests_are_one_workflow_each_ordered_within_its_item():
    broker = RecordingBroker()
    trip = lisbon_trip()

    sent = await request_plans(broker, trip)
    requests = [each.event for each in sent]

    assert [r.type for r in requests] == [PLAN_REQUESTED] * 3
    assert [each.item for each in sent] == [1, 2, 3]  # each kept with its item's number
    # The key handed at the publish: the trip and the item, rendered by the library.
    assert [r.partitionkey for r in requests] == [render_key((trip.trip_id, n)) for n in (1, 2, 3)]
    assert all(r.subject == str(trip.trip_id) for r in requests)  # the trip, the request's subject
    assert len({r.correlationid for r in requests}) == 1  # one workflow
    # a label of its own
    assert requests[0].correlationid not in (requests[0].id, str(trip.trip_id))
    first = requests_of(trip)[0].model_copy(update={"attributes_": None})
    assert PlanRequested.model_validate(requests[0].data) == first
    assert "days_before" not in requests[0].data["wanted"]["journeys"][0]  # unset, so left out
    assert requests[0].data["price"] is None  # required, so there, null included


async def test_every_trip_is_a_workflow_of_its_own():
    broker = RecordingBroker()
    first = [each.event for each in await request_plans(broker, nairobi_trip())]
    second = [each.event for each in await request_plans(broker, sydney_trip())]
    assert first[0].correlationid != second[0].correlationid
    assert {r.partitionkey for r in first}.isdisjoint(r.partitionkey for r in second)


async def test_a_plan_answers_the_request_it_names_as_its_cause():
    sent = await request_plans(RecordingBroker(), lisbon_trip())
    first, second, _ = (each.event for each in sent)

    assert answers(first, plan(causationid=first.id, correlationid=first.correlationid))
    assert not answers(first, plan(causationid=second.id, correlationid=first.correlationid))  # another item  # fmt: skip
    assert not answers(first, plan())  # an event outside any workflow


def test_the_malformed_request_breaks_the_contract_in_three_places():
    with pytest.raises(ValidationError) as rejected:
        PlanRequested.model_validate(NOT_A_PLAN_REQUEST)
    broken = {error["loc"][0] for error in rejected.value.errors()}
    assert broken == {"wanted", "adults", "price"}


@pytest.mark.parametrize("trip", [lisbon_trip(), nairobi_trip(), sydney_trip()])
def test_every_city_a_demo_names_is_one_the_suppliers_know(trip):
    for request in requests_of(trip):
        wanted = request.wanted
        if wanted.kind == "flights":
            codes = [code for j in wanted.journeys for code in (j.origin, j.destination)]
        else:
            codes = [wanted.city]
        for code in codes:
            assert code in world.CITIES, code


def test_the_nairobi_stay_carries_a_price_range_of_a_highest_total_a_liking():
    _, stay = requests_of(nairobi_trip())
    assert (stay.price.at_most.amount.amount, stay.price.at_most.firm, stay.price.at_least) == (1500, False, None)  # fmt: skip


SEGMENT = {"carrier": "WW", "number": "421", "origin": "JFK", "destination": "MAD", "departs": "2027-05-10T08:30:00Z", "arrives": "2027-05-10T15:40:00Z"}  # fmt: skip


def fare(total: str, tickets: int = 1, bases: list[str] | None = None) -> dict:
    one = [{"journeys": [1], "fare_conditions": "no refund", "offer": None}]
    return {"kind": "flights", "tickets": one * tickets, "total": {"amount": total, "currency": "USD"}, "bases": bases or [], "breaks": []}  # fmt: skip


def test_the_demo_prints_each_alternative_with_its_fares_and_the_note_whole_on_a_line_of_its_own():
    note = "Of 400 choices of flights open, code kept 30 for the model to rank. " * 3  # past a card's row
    alternative = {"label": "Put first for the wishes", "rationale": "Ranked 1 of 30.", "offered": {"kind": "flights", "journeys": [{"journey": 1, "segments": [SEGMENT]}]}, "breaks": [], "fares": [fare("1200.00"), fare("900.00", bases=["cheapest"])]}  # fmt: skip
    plan = PlanProposed.model_validate({"alternatives": [alternative], "note": note})

    assert plan_lines(1, plan) == [
        "  item 1: 1 alternatives",
        "    Put first for the wishes:",
        "      1,200.00 USD, one ticket",
        "      900.00 USD, one ticket (cheapest)",
        f"  note: {note}",
    ]


def test_the_wishes_travel_as_fields_judged_on_the_item_then_across_the_whole():
    """Fields, each of ordinary strength, in the order given: the Planner's own renderer
    (`planner.prompts.item_wishes`) writes them for its model."""
    assert wishes("Quiet.", "Near the river.") == [
        Wish(words="Quiet.", strength="important", judged="item"),
        Wish(words="Near the river.", strength="important", judged="item"),
    ]
    assert wishes("Quiet.", across=["Land together."]) == [
        Wish(words="Quiet.", strength="important", judged="item"),
        Wish(words="Land together.", strength="important", judged="whole"),
    ]
    assert wishes() == []
