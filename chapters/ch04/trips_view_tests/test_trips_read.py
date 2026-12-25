"""TripsView's reading classes against Trip documents committed by the Booking agent's own
code: each whole trip of `whole_trips` is read through the running TripsView's REST route,
with no error, and what the read returns is compared with what the Trip holds. Its MCP tool
`get_trip` answers `{"found": true, "trip": ...}` with the route's trip, and `{"found": false}`
where the route answers 404."""

import os

import pytest
import whole_trips
from mcp import Client
from booking_agent.trip import Trip
from whole_trips import ANNA, CUSTOMER, DAVID

STATUSES = {
    "planning_trip": "planning",
    "proposed_trip": "proposed",
    "clarification_trip": "awaiting clarification",
    "approved_trip": "approved",
    "reopened_trip": "planning",
    "approved_again_trip": "approved",
}


async def read(trips_view, trip: Trip, **params) -> dict:
    response = await trips_view.get(f"/customers/{CUSTOMER}/trips/{trip.trip_id}", params=params)
    assert response.status_code == 200, response.text
    return response.json()


async def mcp_read(trip_id: int, customer_id: int = CUSTOMER) -> dict:
    """`get_trip` called over MCP on the running TripsView, as the Front Desk calls it."""
    asked = {"customer_id": customer_id, "trip_id": trip_id}
    async with Client(f"{os.environ['TRIPS_VIEW_URL']}/mcp") as mcp:
        called = await mcp.call_tool("get_trip", asked)
    assert not called.is_error, called.content
    return called.structured_content


def json(values) -> list:
    return [value.model_dump(mode="json") for value in values]


def items_held(found: dict) -> list[dict]:
    return [{key: item[key] for key in ("item", "wanted", "parties")} for item in found["items"]]


def wishes_held(trip: Trip) -> list[dict]:
    """The wishes in force as the Trip holds them, each with its parties' names beside their
    numbers, as TripsView returns them."""
    names = {party.party: party.name for party in trip.requirements.parties}
    return [
        {
            "id": wish.id,
            "words": wish.words,
            "asked_by": [{"party": n, "name": names[n]} for n in wish.asked_by],
            "applies_to": wish.applies_to.model_dump(mode="json"),
            "strength": wish.strength,
        }
        for wish in trip.revision.wishes
    ]


@pytest.mark.parametrize("name", list(STATUSES))
async def test_a_trip_at_each_status_is_read_as_the_trip_holds_it(name, booking, days, trips_view):
    built = await getattr(whole_trips, name)(booking, days)
    trip = built.trip
    found = await read(trips_view, trip)
    assert found["status"] == trip.status == STATUSES[name]
    assert found["trip_reference"] == trip.reference
    assert found["requirements_revision"] == trip.requirements_revision
    assert found["parties"] == json(trip.requirements.parties)
    assert items_held(found) == json(trip.requirements.items)
    assert found["budgets"] == json(trip.requirements.budgets)
    assert [p["requirements_revision"] for p in found["proposals"]] == [
        p.requirements_revision for p in trip.proposals
    ]
    for shown, proposal in zip(found["proposals"], trip.proposals, strict=True):
        assert shown["options"] == json(proposal.options)
        assert shown["suggestions"] == json(proposal.suggestions)
        assert shown["is_expired"] is False and shown["quotes_valid_until"] is not None
    assert (found["accepted"] is not None) == (trip.status == "approved")
    if trip.status == "approved":
        assert found["accepted"]["proposal"] == trip.accepted.proposal
        assert found["accepted"]["picks"] == json(trip.accepted.picks)
    if trip.status == "awaiting clarification":
        assert found["clarification"]["question"] == trip.clarification.question
        assert found["clarification"]["suggestions"] == json(trip.clarification.suggestions)
    else:
        assert found["clarification"] is None


async def test_a_reopened_trip_is_read_with_no_accepted_option(reopened_trip, trips_view):
    trip = reopened_trip.trip
    found = await read(trips_view, trip)
    assert trip.accepted is not None and trip.requirements_revision == 2
    assert found["accepted"] is None
    assert found["items"][1]["wanted"]["rooms"] == 3


async def test_the_option_passing_a_soft_limit_is_read_with_its_coverage(proposed_trip, trips_view):
    found = await read(trips_view, proposed_trip.trip)
    (option,) = found["proposals"][0]["options"]
    assert option["broken_limits"] == [
        {
            "covers": {"kind": "kinds", "kinds": ["stay"]},
            "end": "at_most",
            "limit": {"amount": "500.00", "currency": "USD"},
            "by": {"amount": "100.00", "currency": "USD"},
        }
    ]
    covers = [budget["covers"] for budget in found["budgets"]]
    assert len(covers) == 2
    assert {"kind": "kinds", "kinds": ["stay"]} in covers
    assert {"kind": "items", "items": [1]} in covers


async def test_the_wishes_read_by_the_scope_are_read_wish_by_wish(scoped_trip, trips_view):
    trip = scoped_trip.trip
    found = await read(trips_view, trip)
    assert found["wishes"] == wishes_held(trip)
    assert [(w["id"], w["words"], [p["name"] for p in w["asked_by"]]) for w in found["wishes"]] == [
        ("w1", "a quiet room", ["Anna"]),
        ("w2", "direct flights", ["Anna", "David"]),
        ("w3", "to walk everywhere", ["David"]),
    ]
    assert found["wishes"][2]["applies_to"] == {"kind": "trip"}
    assert {item["item"]: item["wishes"] for item in found["items"]} == {1: ["w2"], 2: ["w1"]}


async def test_after_a_party_removed_the_wishes_are_read_as_codes_steps_left_them(
    party_removed_trip, trips_view
):
    trip = party_removed_trip.trip
    found = await read(trips_view, trip)
    assert found["wishes"] == wishes_held(trip)
    assert [(w["id"], [p["party"] for p in w["asked_by"]]) for w in found["wishes"]] == [
        ("w1", [ANNA]),
        ("w2", [ANNA]),
    ]
    assert [party["party"] for party in found["parties"]] == [ANNA]
    assert found["next_party"] == 3
    assert {item["item"]: item["wishes"] for item in found["items"]} == {1: ["w2"], 2: ["w1"]}


async def test_after_new_words_the_wishes_are_read_as_the_merge_left_them(merged_trip, trips_view):
    trip = merged_trip.trip
    found = await read(trips_view, trip)
    assert found["wishes"] == wishes_held(trip)
    assert [(w["id"], [p["party"] for p in w["asked_by"]]) for w in found["wishes"]] == [
        ("w1", [ANNA, DAVID]),
        ("w2", [ANNA, DAVID]),
        ("w4", [DAVID]),
    ]
    assert {item["item"]: item["wishes"] for item in found["items"]} == {
        1: ["w2"],
        2: ["w1", "w4"],
    }


async def test_a_suggestion_without_a_wish_is_read_with_its_id_and_the_requirements_in_force(
    without_wish_trip, trips_view
):
    trip = without_wish_trip.trip
    found = await read(trips_view, trip)
    suggestions = found["proposals"][0]["suggestions"]
    (without,) = [each for each in suggestions if each["withdrawn_wishes"]]
    assert without["withdrawn_wishes"] == ["w2"]
    assert without["label"] == "Without the wish: direct flights"
    assert without["requirements"] == trip.requirements.model_dump(mode="json")
    ((entry,),) = [option["gives_up"] for option in found["proposals"][0]["options"]]
    assert entry["wish"] == trip.revision.wishes[1].model_dump(mode="json")
    assert (entry["wish"]["id"], entry["wish"]["words"]) == ("w2", "direct flights")
    assert entry["parties"] == [{"party": DAVID, "name": "David"}]


async def test_the_earlier_option_chosen_again_is_read_on_its_revision(
    approved_again_trip, trips_view
):
    trip = approved_again_trip.trip
    found = await read(trips_view, trip)
    assert found["requirements_revision"] == 1
    assert found["accepted"]["proposal"] == 1
    assert found["items"][1]["wanted"]["rooms"] is None
    assert found["next_item"] == 3 and len(found["proposals"]) == 2


async def test_the_plans_recorded_by_the_trip_are_read_on_request(proposed_trip, trips_view):
    trip = proposed_trip.trip
    assert (await read(trips_view, trip))["plans"] is None
    found = (await read(trips_view, trip, include_plans="true"))["plans"]
    assert [(each["item"], each["request_id"]) for each in found] == [
        (plan.item, plan.request_id) for plan in proposed_trip.plans
    ]
    assert [each["alternatives"] for each in found] == [
        json(plan.alternatives) for plan in proposed_trip.plans
    ]


async def test_the_blank_trip_of_a_refused_request_is_in_no_list_and_not_read(
    blank_trip, planning_trip, trips_view
):
    blank = blank_trip.trip
    assert blank.status == "new" and blank.customer_id is None
    response = await trips_view.get(f"/customers/{CUSTOMER}/trips/{blank.trip_id}")
    assert response.status_code == 404
    assert await mcp_read(blank.trip_id) == {"found": False}
    listed = (await trips_view.get(f"/customers/{CUSTOMER}/trips")).json()["trips"]
    ids = [each["trip_id"] for each in listed]
    assert planning_trip.trip.trip_id in ids and blank.trip_id not in ids


async def test_another_customers_read_of_the_trip_is_not_found(planning_trip, trips_view):
    response = await trips_view.get(f"/customers/2/trips/{planning_trip.trip.trip_id}")
    assert response.status_code == 404
    assert await mcp_read(planning_trip.trip.trip_id, customer_id=2) == {"found": False}


async def test_the_running_view_answers_its_mcp_tools_as_its_rest_routes(approved_trip, trips_view):
    trip = approved_trip.trip
    asked = {"customer_id": CUSTOMER, "trip_id": trip.trip_id, "include_plans": True}
    async with Client(f"{os.environ['TRIPS_VIEW_URL']}/mcp") as mcp:
        called = await mcp.call_tool("get_trip", asked)
        listed = await mcp.call_tool("list_customer_trips", {"customer_id": CUSTOMER})
    assert not called.is_error, called.content
    trip_read = await read(trips_view, trip, include_plans="true")
    assert called.structured_content == {"found": True, "trip": trip_read}
    route = await trips_view.get(f"/customers/{CUSTOMER}/trips")
    assert listed.structured_content == route.json()


async def test_the_plans_of_a_trip_approved_again_are_those_recorded_last_for_its_items(
    approved_again_trip, trips_view
):
    trip = approved_again_trip.trip
    assert [plan.item for plan in approved_again_trip.plans].count(2) == 2
    found = (await read(trips_view, trip, include_plans="true"))["plans"]
    recorded = {record.item: record.plan.request_id for record in trip.items}
    assert [(each["item"], each["request_id"]) for each in found] == [
        (item.item, recorded[item.item]) for item in trip.requirements.items
    ]


async def test_a_request_to_mcp_under_another_host_name_is_refused(trips_view):
    # MCP's check of the host name: TripsView answers under its service name, `localhost` and
    # `127.0.0.1` alone.
    initialize = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "TripsViewSuite", "version": "1"},
        },
    }
    accept = "application/json, text/event-stream"
    response = await trips_view.post(
        "/mcp", json=initialize, headers={"host": "elsewhere.example:8000", "accept": accept}
    )
    assert response.status_code == 421, response.text
    assert response.text == "Invalid Host header"
