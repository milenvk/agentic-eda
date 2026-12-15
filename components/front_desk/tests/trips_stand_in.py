"""A stand-in for the Front Desk's client of `TripsView`: the two reads of its MCP tools, answered
from documents added by a test, with no server.

It answers as the client does on `TripsView`'s answers: a customer reads its own trips alone,
and a trip of another customer, or one never added, is not found, a `LookupError` as the client
raises it where `TripsView` answers `found` false. Its list holds each trip
with the keys of `TripsView`'s `TripListed` alone, so a reading of a listed trip passing here
passes against `TripsView`. A test may make it slow, to stand for a `TripsView` that does not
answer in time, or make every read raise an error of its choosing, and reads back every call
made.
"""

import asyncio

# The keys of a trip listed by `TripsView` (`TripListed`): a trip read by `get_trip` holds more.
LISTED = ("trip_id", "trip_reference", "status", "requirements_revision", "parties", "items")


class TripNotFound(LookupError):
    """A trip not held by the customer: `TripsView`'s `get_trip` answering `found` false."""


class TripsViewStandIn:
    def __init__(self) -> None:
        self.trips: dict[int, dict] = {}  # by trip id: the trip read, as `get_trip` returns it
        self.owners: dict[int, int] = {}  # by trip id: the trip's customer
        self.calls: list[tuple] = []  # every call, in order: (tool, arguments...)
        self.delay: float = 0  # seconds before each answer: a slow `TripsView`
        self.failure: Exception | None = None  # raised by every read, where a test sets one

    def add(self, customer_id: int, trip_id: int, trip: dict) -> None:
        """A trip of the customer, as `get_trip` returns it."""
        self.trips[trip_id] = trip
        self.owners[trip_id] = customer_id

    async def get_trip(self, customer_id: int, trip_id: int, include_plans: bool = False) -> dict:
        self.calls.append(("get_trip", customer_id, trip_id, include_plans))
        await asyncio.sleep(self.delay)
        if self.failure is not None:
            raise self.failure
        if self.owners.get(trip_id) != customer_id:
            raise TripNotFound(f"customer {customer_id} has no trip {trip_id}")
        return self.trips[trip_id]

    async def list_customer_trips(self, customer_id: int) -> dict:
        """The customer's trips, in the order added, as `list_customer_trips` returns them: each
        with the keys of `TripListed` alone."""
        self.calls.append(("list_customer_trips", customer_id))
        await asyncio.sleep(self.delay)
        if self.failure is not None:
            raise self.failure
        held = [trip for id, trip in self.trips.items() if self.owners[id] == customer_id]
        return {"trips": [{k: v for k, v in trip.items() if k in LISTED} for trip in held]}
