"""The customer's seat: asks planning for the plan of every item of a trip, and waits for each
plan as an event.

A trip starts a workflow. The script generates the workflow's `correlationid`, and the
Planner's activator copies it to everything caused by the requests. Each plan names the
request answered as its `causationid`, so a plan is matched to its request by that alone.
The request's class names the trip and the item as the fields keeping its order, so
`publish_fact` sets both as the `partitionkey`: one item's events stay in order, and the
items of a trip, like two trips, never wait for each other.
"""

import asyncio
import time
from datetime import date
from uuid import uuid4

from agentic_eda import console
from agentic_eda.broker import EventBroker, WireEvent
from agentic_eda.connect import event_broker
from agentic_eda.publishing import publish_fact
from travel_agency.event_types import PLAN_PROPOSED
from travel_agency.events.planning import (
    FlightsFare,
    FlightsWanted,
    Money,
    OriginDestination,
    PlanProposed,
    PlanRequested,
    PriceLimit,
    PriceRange,
    StayFare,
    StayWanted,
)

SOURCE = "RequestTripScript"
SHOWN = 5  # the alternatives listed of each plan, each with its fares; the audit record holds every one

# The demo's own output is the show; keep client libraries to real errors.
console.quiet_client_logs()


def lisbon_trip() -> list[PlanRequested]:
    """The running example: New York to Lisbon for two, with three days in Madrid on the way.

    Three items: the flights of three journeys, and a stay in each city.
    """
    trip_id = new_trip_id()
    flights = FlightsWanted(
        kind="flights",
        journeys=[
            journey("NYC", "MAD", date(2027, 5, 10)),
            journey("MAD", "LIS", date(2027, 5, 13)),
            journey("LIS", "NYC", date(2027, 5, 17)),
        ],
    )
    madrid = StayWanted(kind="stay", city="MAD", check_in=date(2027, 5, 10), check_out=date(2027, 5, 13), rooms=1)  # fmt: skip
    lisbon = StayWanted(kind="stay", city="LIS", check_in=date(2027, 5, 13), check_out=date(2027, 5, 17), rooms=1)  # fmt: skip
    return [
        plan_request(trip_id, 1, flights, 2, wishes("We would take a stop to save real money."), []),  # fmt: skip
        plan_request(trip_id, 2, madrid, 2, wishes("Quiet, walkable neighbourhoods."), []),
        plan_request(trip_id, 3, lisbon, 2, wishes("Quiet, walkable neighbourhoods."), []),
    ]


def plan_request(trip_id, item, wanted, adults, preferences, children, price=None) -> PlanRequested:
    return PlanRequested(
        trip_id=trip_id,
        item=item,
        request_id=f"{trip_id}-{item}",  # the item's first request; from chapter 3 the Trip numbers them
        wanted=wanted,
        adults=adults,
        children=children,
        price=price,
        preferences=preferences,
    )


def at_most(amount: int, currency: str = "USD") -> PriceRange:
    """A price range of a highest total alone, a liking: an alternative may break it."""
    return PriceRange(at_most=PriceLimit(amount=Money(amount=amount, currency=currency), firm=False))


def wishes(*for_the_item: str) -> str:
    """The preferences text, composed as booking composes it from chapter 3: the wishes that
    apply to this item, then the wishes judged across the whole trip."""
    numbered = "\n".join(f"{n}. {wish}" for n, wish in enumerate(for_the_item, start=1))
    return f"Wishes for this item:\n{numbered}\n\nWishes for the whole trip:\nNone."


def journey(
    origin: str, destination: str, on: date, window: int | None = None
) -> OriginDestination:
    """A journey on a date, or within so many days before and after it."""
    return OriginDestination(
        origin=origin,
        destination=destination,
        departure_date=on,
        days_before=window,
        days_after=window,
    )


def new_trip_id() -> int:
    """The Booking agent assigns trip ids from chapter 3; until then the script picks one."""
    return time.time_ns()


async def request_plans(broker: EventBroker, trip: list[PlanRequested]) -> list[WireEvent]:
    """Publish a trip's plan requests as the first events of one new workflow."""
    workflow = {"correlationid": str(uuid4())}
    requests = []
    for request in trip:
        published = await publish_fact(broker, SOURCE, request, attributes=workflow)
        console.show("PUBLISHED", published)
        requests.append(published)
    return requests


def answers(request: WireEvent, event: WireEvent) -> bool:
    """A plan answers the request named as its cause."""
    return getattr(event, "causationid", None) == request.id


async def show_plans(broker: EventBroker, requests: list[WireEvent], patience: float | None = None):
    """Show each request's plan as it arrives, until all are answered or patience ends."""
    unanswered = list(requests)
    all_answered = asyncio.Event()

    async def show(event: WireEvent) -> None:
        request = next((r for r in unanswered if answers(r, event)), None)
        if request is None:
            return  # another workflow's plan
        unanswered.remove(request)
        print(flush=True)
        console.show("RECEIVED", event)
        plan = PlanProposed.model_validate(event.data)
        print("\n".join(plan_lines(plan)), flush=True)
        console.success(f"the plan of item {plan.item} arrived in its request's workflow.")
        if not unanswered:
            all_answered.set()

    await broker.subscribe(PLAN_PROPOSED, show)
    consuming = asyncio.create_task(broker.run())
    waited = 0
    while not all_answered.is_set() and (patience is None or waited < patience):
        try:
            await asyncio.wait_for(all_answered.wait(), timeout=15)
        except TimeoutError:
            waited += 15
            print(f"Still waiting for {len(unanswered)} plan(s)...", flush=True)
    consuming.cancel()
    return unanswered


def plan_lines(plan: PlanProposed) -> list[str]:
    """A plan as the demo prints it: the first SHOWN alternatives, each with its fares, and
    the note whole, on a line of its own, since the card clips it."""
    lines = [f"  item {plan.item}: {len(plan.alternatives)} alternatives"]
    for alternative in plan.alternatives[:SHOWN]:
        lines.append(f"    {alternative.label}:")
        lines += [f"      {fare_text(fare)}" for fare in alternative.fares]
    if plan.unavailable_reason:
        lines.append(f"    none: {plan.unavailable_reason}")
    if plan.note:
        lines.append(f"  note: {plan.note}")
    return lines


def fare_text(fare: FlightsFare | StayFare) -> str:
    """One fare: its total, its tickets or its rate plan and room, and its bases."""
    total = f"{fare.total.amount:,} {fare.total.currency}"
    if fare.kind == "flights":
        bought = "one ticket" if len(fare.tickets) == 1 else f"{len(fare.tickets)} tickets"
    else:
        bought = f"{fare.rate_plan}, {fare.room}"
    bases = f" ({', '.join(fare.bases)})" if fare.bases else ""
    return f"{total}, {bought}{bases}"


async def main() -> None:
    async with event_broker(SOURCE) as broker:
        requests = await request_plans(broker, lisbon_trip())
        print("\nNothing is blocked; waiting for the plans...\n", flush=True)
        await show_plans(broker, requests)


if __name__ == "__main__":
    asyncio.run(main())
