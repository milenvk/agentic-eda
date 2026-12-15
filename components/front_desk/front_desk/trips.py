"""The Front Desk's reads of a trip: the MCP client of `TripsView`, a read's time limit, and the
trip as the model is shown it.

`TripsView` answers for one customer: its `get_trip` answers `{"found": false}` for a trip of
another customer, as for a trip never created, and `{"found": true, "trip": ...}` for the
customer's own. Its client reads the field `found`, and raises a `LookupError` where it is
false; any error of a tool of `TripsView` raises `Unread`, whatever its words, since no words
of it are read, and so does a malformed answer: a `found` that is no bool, or `found: true`
with no trip. A read not answered within `TIMEOUT` raises `TimeoutError`. A tool returns
`Unread` and `TimeoutError` to the model as an observation that the trip could not be read now,
so the turn goes on. A `TripsView` refusing the connection fails the turn, and the message's
event is delivered again.

What the model is shown of a trip is the read with its ids left out: the trip is named by its
reference and each proposal by its proposal reference, and the next numbers never used are
not shown, since only the Front Desk's own code numbers a new item or party. The wishes in
force are shown as `TripsView` returns them, each under its id with its words, the names of
the parties asking it, where it applies and its strength, and each item with the ids of its
wishes. Each budget, and each limit passed by an option, is shown with its coverage in the
form of its key (`coverage.key`), so two coverages naming one budget read the same; no budget
is numbered, and no limit is joined to a budget in force, since a limit is told by the
coverage written by its own proposal's revision.

A plan asked for is the plan recorded last for an item, and may answer the brief of another
revision than the one in force, as on a trip approved again on an earlier revision. It is
shown under its own key, apart from the proposals, and never as an option of the trip: the
options are a proposal's alone.
"""

import asyncio
import json
from typing import Protocol

from mcp import Client
from pydantic import TypeAdapter
from travel_agency.events.booking import Budget, Covers

from . import coverage

TIMEOUT = 0.8  # seconds: a read of `TripsView` not answered by then is an observation


class Unread(Exception):
    """An error of a tool of `TripsView`, or an answer of no known shape: the read failed, and
    says nothing of the trip."""


class Trips(Protocol):
    """The two reads of `TripsView`'s MCP tools, as the turn calls them."""

    async def get_trip(self, customer_id: int, trip_id: int, include_plans: bool = False) -> dict:
        """The trip as `TripsView` returns it; a `LookupError` for a trip not the customer's,
        and `Unread` for another error."""
        ...

    async def list_customer_trips(self, customer_id: int) -> dict:
        """The customer's trips, each with the keys of `TripsView`'s `TripListed` alone."""
        ...


class TripsViewClient:
    """The client of `TripsView`'s MCP tools at `/mcp`, one session a read. `server` is the
    address of `/mcp`, or in a test an MCP server in this process."""

    def __init__(self, server) -> None:
        self.server = server

    async def get_trip(self, customer_id: int, trip_id: int, include_plans: bool = False) -> dict:
        asked = {"customer_id": customer_id, "trip_id": trip_id, "include_plans": include_plans}
        answer = await self._call("get_trip", asked)
        found = answer.get("found") if isinstance(answer, dict) else None
        if not isinstance(found, bool):
            raise Unread(f"TripsView's answer holds no field found of true or false: {answer}")
        if not found:
            raise LookupError(f"customer {customer_id} has no trip {trip_id}")
        if not isinstance(answer.get("trip"), dict):
            raise Unread(f"TripsView's answer found the trip and holds none: {answer}")
        return answer["trip"]

    async def list_customer_trips(self, customer_id: int) -> dict:
        return await self._call("list_customer_trips", {"customer_id": customer_id})

    async def _call(self, tool: str, arguments: dict) -> dict:
        async with Client(self.server) as client:
            called = await client.call_tool(tool, arguments)
        said = " ".join(getattr(part, "text", "") for part in called.content)
        if called.is_error:
            raise Unread(said)
        # A tool's typed answer is its structured content; another answer is its text, as JSON.
        return called.structured_content or json.loads(said)


async def read(call):
    """A read of `TripsView` within its time limit: `TimeoutError` past it."""
    async with asyncio.timeout(TIMEOUT):
        return await call


def listed_trip(trip: dict) -> dict:
    """A trip of the customer's list, by its reference and status, with its parties' names and
    its items; no id. A listed trip holds the keys of `TripListed` and is read for no other."""
    return {
        "trip_reference": trip["trip_reference"],
        "status": trip["status"],
        "parties": [party["name"] for party in trip["parties"]],
        "items": [{"item": item["item"], "wanted": item["wanted"]} for item in trip["items"]],
    }


def shown_trip(read: dict) -> dict:
    """One trip as the model is shown it: no id, no next number, each coverage in the form of
    its key (the budgets of every suggestion's requirements too), the wishes in force with the
    names of the parties asking each, and a plan apart from the options."""
    trip = {
        "trip_reference": read["trip_reference"],
        "status": read["status"],
        "requirements_revision": read["requirements_revision"],
        "parties": read["parties"],
        "items": read["items"],
        "wishes": [
            {**wish, "asked_by": [asking["name"] or asking["party"] for asking in wish["asked_by"]]}
            for wish in read["wishes"]
        ],
        "budgets": [_budget(each) for each in read["budgets"]],
        "proposals": [_proposal(each) for each in read["proposals"]],
        "clarification": _clarification(read["clarification"]),
        "accepted": read["accepted"],
    }
    if read.get("plans") is not None:
        trip["found_by_planning"] = [
            {key: plan[key] for key in ("item", "alternatives", "unavailable_reason", "note")}
            for plan in read["plans"]
        ]
    return trip


COVERS = TypeAdapter(Covers)


def keyed(covers: dict) -> dict:
    """A coverage in the form of its key: the kind, with its kinds or items sorted, each once."""
    kind, parts = coverage.key(COVERS.validate_python(covers))
    if kind == "everything":
        return {"kind": kind}
    return {"kind": kind, kind: list(parts)}


def _budget(budget: dict) -> dict:
    stated = Budget.model_validate(budget).model_dump(mode="json")
    return {**stated, "covers": keyed(budget["covers"])}


def _suggestion(suggestion: dict) -> dict:
    """A suggestion with the budgets of its requirements in the form of their key."""
    requirements = suggestion["requirements"]
    budgets = [_budget(each) for each in requirements["budgets"]]
    return {**suggestion, "requirements": {**requirements, "budgets": budgets}}


def _clarification(clarification: dict | None) -> dict | None:
    if clarification is None:
        return None
    return {**clarification, "suggestions": [_suggestion(s) for s in clarification["suggestions"]]}


def _proposal(proposal: dict) -> dict:
    return {
        **proposal,
        "suggestions": [_suggestion(each) for each in proposal["suggestions"]],
        "options": [
            {
                **option,
                "broken_limits": [
                    {**limit, "covers": keyed(limit["covers"])} for limit in option["broken_limits"]
                ],
            }
            for option in proposal["options"]
        ],
    }
