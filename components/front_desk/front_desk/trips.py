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
not shown, since only the Front Desk's own code numbers a new item or party. Its parties, items
and budgets are shown in the form taken by an operation of `change_trip`
(`requirements.shown`): each part under the key of its kind, an item's parties by their
numbers, and each coverage in the form of its key (`coverage.key`), so two coverages naming one
budget read the same. The wishes in force are shown each under its id with its words, the
numbers of the parties asking it, where it applies and its strength; an item holds no wish id,
since each wish names its items. A suggestion is shown by its number, its label, its summary
and the wishes withdrawn by it, and its computed requirements are hidden: the model takes a
suggestion by its number, and copies no second trip into operations. Each limit passed by an
option is shown with its coverage in the form of its key, and no limit is joined to a budget in
force, since a limit is told by the coverage written by its own proposal's revision. Each wish
given up by an option is shown as the option holds it: the wish as it was in force then, and
the parties left without it, by number and name.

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
from travel_agency.events.booking import Covers, TripItem, TripRequirements

from . import coverage
from .requirements import item_shown, shown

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
    """A trip of the customer's list, by its reference and status, with its parties by number
    and name and its items in the form shown; no id and no budget. A listed trip holds the keys
    of `TripListed` and is read for no other."""
    items = [TripItem.model_validate(item) for item in trip["items"]]
    return {
        "trip_reference": trip["trip_reference"],
        "status": trip["status"],
        "parties": [{"party": party["party"], "name": party["name"]} for party in trip["parties"]],
        "flights": [item_shown(item) for item in items if item.wanted.kind == "flights"],
        "stays": [item_shown(item) for item in items if item.wanted.kind == "stay"],
    }


def shown_trip(read: dict) -> dict:
    """One trip as the model is shown it: no id and no next number; its parts in the form taken
    by an operation (`requirements.shown`); the wishes in force, each under its id with the
    numbers of the parties asking it; each suggestion without its requirements; and a plan apart
    from the options."""
    stated = TripRequirements.model_validate(
        {key: read[key] for key in ("parties", "items", "budgets")}
    )
    trip = {
        "trip_reference": read["trip_reference"],
        "status": read["status"],
        "requirements_revision": read["requirements_revision"],
        **shown(stated),
        "wishes": [
            {
                "wish": wish["id"],
                "words": wish["words"],
                "asked_by": [asking["party"] for asking in wish["asked_by"]],
                "applies_to": wish["applies_to"],
                "strength": wish["strength"],
            }
            for wish in read["wishes"]
        ],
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
    return coverage.content(coverage.key(COVERS.validate_python(covers)))


def _suggestions(suggestions: list[dict]) -> list[dict]:
    """The suggestions of a list, each by its number from 1, its label, its summary and the
    wishes withdrawn by it: its computed requirements hidden, so no second trip is copied into
    operations."""
    return [
        {
            "suggestion": number,
            "label": each["label"],
            "summary": each["summary"],
            "withdrawn_wishes": each["withdrawn_wishes"],
        }
        for number, each in enumerate(suggestions, 1)
    ]


def _clarification(clarification: dict | None) -> dict | None:
    if clarification is None:
        return None
    return {**clarification, "suggestions": _suggestions(clarification["suggestions"])}


def _proposal(proposal: dict) -> dict:
    return {
        **proposal,
        "suggestions": _suggestions(proposal["suggestions"]),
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
