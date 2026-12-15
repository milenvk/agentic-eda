"""The two MCP tools, called through an MCP client as the Front Desk calls them: they list by
exactly their names, and answer as the REST routes do. `get_trip` answers in a structured
result: `{"found": true, "trip": ...}`, the trip as the REST route returns it, or
`{"found": false}` for a trip absent, blank, or of another customer, where the route answers
404; any other failure stays an error of the tool."""

from datetime import timedelta

import pytest
from documents import (
    ANNA,
    DAVID,
    NOW,
    accepted,
    blank,
    everything,
    flights,
    flown,
    limit,
    option,
    party,
    pick,
    plan,
    proposal,
    requirements,
    revision,
    stay,
    stayed,
    trip,
    wish,
)
from mcp import Client
from trips_view import app as served

LATER = NOW + timedelta(days=1)
STATED = requirements(
    [party(ANNA, adults=2), party(DAVID)],
    [flights(1, [ANNA, DAVID], 10, 14), stay(2, [ANNA, DAVID], 10, 14)],
    [everything(at_most=limit(3000, firm=False))],
)
OUT = flown(10, 14, [900], valid_until=LATER)
HOTEL = stayed(10, 14, [600, 550], valid_until=LATER)
CHOSEN = option(1, [pick(1, OUT), pick(2, HOTEL)])


def approved(trip_id: int) -> dict:
    return trip(
        trip_id,
        "approved",
        [revision(1, STATED, [wish("w1", "a quiet room", [ANNA], [2], "must")])],
        proposals=[proposal(1, [CHOSEN])],
        accepted=accepted(1, CHOSEN),
        wishes_read=1,
    )


async def test_the_two_tools_list_by_exactly_those_names():
    async with Client(served.mcp) as client:
        tools = (await client.list_tools()).tools
    assert sorted(tool.name for tool in tools) == ["get_trip", "list_customer_trips"]
    by_name = {tool.name: tool for tool in tools}
    assert set(by_name["get_trip"].input_schema["properties"]) == {
        "customer_id",
        "trip_id",
        "include_plans",
    }
    assert by_name["get_trip"].input_schema["required"] == ["customer_id", "trip_id"]
    assert by_name["list_customer_trips"].input_schema["required"] == ["customer_id"]
    answer = by_name["get_trip"].output_schema
    assert set(answer["properties"]) == {"found", "trip"}
    assert answer["required"] == ["found"]


async def test_get_trip_answers_as_the_rest_route_does(stored, client):
    trip_id = await stored.trip(approved)
    await stored.plan(plan(trip_id, 1, f"{trip_id}-1", OUT))
    await stored.plan(plan(trip_id, 2, f"{trip_id}-2", HOTEL))
    async with Client(served.mcp) as mcp:
        for include_plans in (False, True):
            asked = {"customer_id": ANNA, "trip_id": trip_id, "include_plans": include_plans}
            called = await mcp.call_tool("get_trip", asked)
            route = f"/customers/{ANNA}/trips/{trip_id}"
            answered = await client.get(route, params={"include_plans": include_plans})
            assert not called.is_error, called.content
            assert answered.status_code == 200
            assert called.structured_content == {"found": True, "trip": answered.json()}
        plain = await mcp.call_tool("get_trip", {"customer_id": ANNA, "trip_id": trip_id})
    assert plain.structured_content["trip"]["plans"] is None


async def test_list_customer_trips_answers_as_the_rest_route_does(stored, client):
    await stored.trip(approved)
    await stored.trip(lambda n: trip(n, "planning", [revision(1, STATED)], customer_id=DAVID))
    await stored.trip(approved)
    async with Client(served.mcp) as mcp:
        for customer in (ANNA, DAVID, 7):
            called = await mcp.call_tool("list_customer_trips", {"customer_id": customer})
            answered = await client.get(f"/customers/{customer}/trips")
            assert not called.is_error, called.content
            assert called.structured_content == answered.json()
    assert len(answered.json()["trips"]) == 0


@pytest.mark.parametrize("which", ["another customer's", "never created", "blank"])
async def test_a_trip_not_found_is_found_false_of_the_tool_as_it_is_a_404_of_the_route(
    stored, client, which
):
    davids = await stored.trip(
        lambda n: trip(n, "planning", [revision(1, STATED)], customer_id=DAVID)
    )
    blank_one = await stored.trip(blank)
    trip_id = {"another customer's": davids, "never created": blank_one + 1, "blank": blank_one}
    asked = {"customer_id": ANNA, "trip_id": trip_id[which]}
    async with Client(served.mcp) as mcp:
        called = await mcp.call_tool("get_trip", asked)
    answered = await client.get(f"/customers/{ANNA}/trips/{trip_id[which]}")

    assert not called.is_error, called.content
    assert called.structured_content == {"found": False}
    assert answered.status_code == 404


async def test_another_failure_of_get_trip_stays_an_error_of_the_tool(stored, monkeypatch):
    async def unreachable(trip_id):
        raise ConnectionError("the store is not reachable")

    monkeypatch.setattr(served.views.trips, "get", unreachable)
    async with Client(served.mcp) as mcp:
        called = await mcp.call_tool("get_trip", {"customer_id": ANNA, "trip_id": 1})

    assert called.is_error
    assert called.structured_content is None
