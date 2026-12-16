"""TripsView: the Booking agent's committed trips, read-only, over REST and MCP.

A stateless view over two tables of the Booking agent, `trips` and `plans`, each read through
a `StateView`, which shows committed rows alone. It subscribes to no event, writes nothing, and
calls no model. Its two surfaces answer alike: the REST routes, for scripts and the gate, and
two MCP tools at `/mcp`, the Front Desk's reads of a trip. A customer reads its own trips
alone: a trip of another customer, the blank Trip of a refused request, and a trip never
created are each not found, alike, so that a refusal tells nothing of a trip. REST answers 404
for it; the MCP tool `get_trip` answers a structured result, `{"found": false}`, beside
`{"found": true, "trip": ...}`, so that its caller reads a field and no words. Any other failure
of a tool stays an error of the tool.
"""

import os
from contextlib import asynccontextmanager

from agentic_eda import connect
from agentic_eda.state_view import StateView
from fastapi import FastAPI, HTTPException
from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

from . import trips
from .trips import TripAnswer, TripList, TripRead

TRIPS, PLANS = "trips", "plans"  # the Booking agent's tables, in its schema


class Views:
    """The two views, opened by the app's lifespan. A test sets views of its own."""

    trips: StateView | None = None
    plans: StateView | None = None


views = Views()


def shown(customer_id: int, document: dict) -> trips.StoredTrip | None:
    """The stored trip, where it is shown to the customer: a trip of its own, and not the
    blank Trip of a refused request; None otherwise. Both reads go through this one rule."""
    trip = trips.stored(document)
    if trip.blank or trip.customer_id != customer_id:
        return None
    return trip


async def customer_trips(customer_id: int) -> TripList:
    """The customer's trips, in their order of creation, the blank Trip left out."""
    documents = await views.trips.find(customer_id=customer_id)
    found = [shown(customer_id, document) for document in documents]
    return TripList(trips=[trips.listed(trip) for trip in found if trip is not None])


async def customer_trip(customer_id: int, trip_id: int, include_plans: bool) -> TripRead | None:
    """The customer's trip, with its plans where asked; None where the customer has no such
    trip."""
    document = await views.trips.get(trip_id)
    trip = None if document is None else shown(customer_id, document)
    if trip is None:
        return None
    plans = await views.plans.find(trip_id=trip_id) if include_plans else None
    return trips.trip_read(trip, plans, trips.now())


def not_found(customer_id: int, trip_id: int) -> str:
    return f"customer {customer_id} has no trip {trip_id}"


# --- MCP, at `/mcp`

mcp = MCPServer("TripsView")


@mcp.tool()
async def get_trip(customer_id: int, trip_id: int, include_plans: bool = False) -> TripAnswer:
    """A trip of the customer, as the Booking agent holds it: its status, parties, items and
    wishes in force, budgets, proposals with their options and suggestions, the validity of
    their offers, the open question, and the accepted option while it stands. With
    `include_plans`, every alternative planned for each item. `found` is false, with no trip,
    where the customer holds no such trip."""
    found = await customer_trip(customer_id, trip_id, include_plans)
    if found is None:
        return TripAnswer(found=False)
    return TripAnswer(found=True, trip=found)


@mcp.tool()
async def list_customer_trips(customer_id: int) -> TripList:
    """The customer's trips, each with its reference, status, parties and items."""
    return await customer_trips(customer_id)


# MCP's check of a request's host name, against a page of another site reaching TripsView
# through the browser: TripsView answers under its service name on the compose network, and as
# `localhost` or `127.0.0.1` on the machine itself, and refuses any other name.
mcp_app = mcp.streamable_http_app(
    transport_security=TransportSecuritySettings(
        allowed_hosts=["trips-view:*", "localhost:*", "127.0.0.1:*"]
    )
)


# --- the app, and REST


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Open the two views and MCP's sessions while the app runs. A view creates nothing: the
    Booking agent's preparation step creates the tables."""
    name = os.environ["COMPONENT_NAME"]
    async with (
        connect.state_view(name, table=TRIPS) as trips_view,
        connect.state_view(name, table=PLANS) as plans_view,
        mcp.session_manager.run(),
    ):
        views.trips, views.plans = trips_view, plans_view
        yield


app = FastAPI(title="TripsView", lifespan=lifespan)


@app.get("/customers/{customer_id}/trips")
async def list_trips(customer_id: int) -> TripList:
    return await customer_trips(customer_id)


@app.get("/customers/{customer_id}/trips/{trip_id}")
async def read_trip(customer_id: int, trip_id: int, include_plans: bool = False) -> TripRead:
    found = await customer_trip(customer_id, trip_id, include_plans)
    if found is None:
        raise HTTPException(status_code=404, detail=not_found(customer_id, trip_id))
    return found


# Last, so that every route above is matched first: MCP's own app serves `/mcp`.
app.mount("/", mcp_app)
