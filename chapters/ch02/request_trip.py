"""The customer's seat: asks planning for the plan of every item of a trip, and waits for each
plan as an event.

A trip starts a workflow. The script generates the workflow's `correlationid`, and the
Planner's activator copies it to everything caused by the requests. Each plan names the
request answered as its `causationid`, so a plan is matched to its request by that alone,
and the script keeps each request with the number of its item. The script stands in for the
Booking agent of chapter 3, with a trip number of its own: it hands each request's `subject`,
the trip's number, and its order, the trip and the item, where it publishes the request, and
the Planner echoes both on the plan. One item's events stay in order, and the items of a trip,
like two trips, never wait for each other.
"""

import asyncio
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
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
    Wish,
)

SOURCE = "RequestTripScript"
SHOWN = 5  # the alternatives listed of each plan, each with its fares; the audit record holds every one

MONDAY, FRIDAY = 0, 4  # as `date.weekday` numbers the days

# The demo's own output is the show; keep client libraries to real errors.
console.quiet_client_logs()


@dataclass(frozen=True)
class Trip:
    """A trip of the script's own: its number, and each item's plan request beside the item's
    number, in the order of the items."""

    trip_id: int
    items: list[tuple[int, PlanRequested]]


@dataclass(frozen=True)
class Sent:
    """A plan request as published, beside the number of its item: the script's own record of
    the request, and the one source of a plan's item."""

    item: int
    event: WireEvent


def lisbon_trip() -> Trip:
    """The running example: New York to Lisbon for two, with three days in Madrid on the way.

    Three items: the flights of three journeys, and a stay in each city.
    """
    trip_id = new_trip_id()
    first = ahead(MONDAY, weeks=21)
    madrid_day, lisbon_day, home_day = (first + timedelta(days=n) for n in (0, 3, 7))
    flights = FlightsWanted(
        kind="flights",
        journeys=[
            journey("NYC", "MAD", madrid_day),
            journey("MAD", "LIS", lisbon_day),
            journey("LIS", "NYC", home_day),
        ],
    )
    madrid = StayWanted(kind="stay", city="MAD", check_in=madrid_day, check_out=lisbon_day, rooms=1)  # fmt: skip
    lisbon = StayWanted(kind="stay", city="LIS", check_in=lisbon_day, check_out=home_day, rooms=1)  # fmt: skip
    return Trip(
        trip_id,
        [
            (1, plan_request(flights, 2, wishes("We would take a stop to save real money."), [])),
            (2, plan_request(madrid, 2, wishes("Quiet, walkable neighbourhoods."), [])),
            (3, plan_request(lisbon, 2, wishes("Quiet, walkable neighbourhoods."), [])),
        ],
    )


def ahead(weekday: int, weeks: int, today: date | None = None) -> date:
    """The first day of this day of the week at least `weeks` weeks from today. A trip's days are
    counted from today, so the demo runs on any day; the simulated prices change with the day
    and with the days of the week a trip covers, so a trip keeps its days of the week."""
    earliest = (today or datetime.now(UTC).date()) + timedelta(weeks=weeks)
    return earliest + timedelta(days=(weekday - earliest.weekday()) % 7)


def plan_request(wanted, adults, wishes, children, price=None) -> PlanRequested:
    return PlanRequested(
        wanted=wanted, adults=adults, children=children, price=price, wishes=wishes
    )


def at_most(amount: int, currency: str = "USD") -> PriceRange:
    """A price range of a highest total alone, a liking: an alternative may break it."""
    return PriceRange(at_most=PriceLimit(amount=Money(amount=amount, currency=currency), firm=False))


def wishes(*for_the_item: str, across: Sequence[str] = ()) -> list[Wish]:
    """The parties' wishes as fields, each of ordinary strength: those judged on the item, then
    those judged across the whole."""
    return [
        *(Wish(words=words, strength="important", judged="item") for words in for_the_item),
        *(Wish(words=words, strength="important", judged="whole") for words in across),
    ]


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


async def request_plans(broker: EventBroker, trip: Trip) -> list[Sent]:
    """Publish a trip's plan requests as the first events of one new workflow, each about the
    trip and in the lane of its trip and its item."""
    workflow = {"correlationid": str(uuid4())}
    sent = []
    for item, request in trip.items:
        published = await publish_fact(
            broker,
            SOURCE,
            request,
            attributes=workflow,
            subject=str(trip.trip_id),
            order_by=(trip.trip_id, item),
        )
        console.show("PUBLISHED", published)
        sent.append(Sent(item, published))
    return sent


def answers(request: WireEvent, event: WireEvent) -> bool:
    """A plan answers the request named as its cause."""
    return getattr(event, "causationid", None) == request.id


async def show_plans(broker: EventBroker, requests: list[Sent], patience: float | None = None):
    """Show each request's plan as it arrives, until all are answered or patience ends."""
    unanswered = list(requests)
    all_answered = asyncio.Event()

    async def show(event: WireEvent) -> None:
        sent = next((s for s in unanswered if answers(s.event, event)), None)
        if sent is None:
            return  # another workflow's plan
        unanswered.remove(sent)
        print(flush=True)
        console.show("RECEIVED", event)
        plan = PlanProposed.model_validate(event.data)
        print("\n".join(plan_lines(sent.item, plan)), flush=True)
        console.success(f"the plan of item {sent.item} arrived in its request's workflow.")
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


def plan_lines(item: int, plan: PlanProposed) -> list[str]:
    """A plan as the demo prints it, under its request's item number: the first SHOWN
    alternatives, each with its fares, and the note whole, on a line of its own, since the card
    clips it."""
    lines = [f"  item {item}: {len(plan.alternatives)} alternatives"]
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
