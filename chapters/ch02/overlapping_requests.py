"""Act 3: two customers at once, and one audit record that still reads as two stories.

Both trips' plan requests are published before any is answered, so their events interleave
on the broker. Each plan carries its request's `correlationid`, which is all it takes to
pull one workflow out of the record afterwards.
"""

import asyncio
from datetime import date

from request_trip import SOURCE, journey, new_trip_id, plan_request, request_plans, show_plans, wishes

from agentic_eda.connect import event_broker
from travel_agency.events.planning import Child, FlightsWanted, Money, PlanRequested, StayWanted


def nairobi_trip() -> list[PlanRequested]:
    trip_id = new_trip_id()
    flights = FlightsWanted(
        kind="flights",
        journeys=[
            journey("SAO", "NBO", date(2027, 7, 2), window=2),  # the price matters, the day less
            journey("NBO", "SAO", date(2027, 7, 9), window=2),
        ],
    )
    stay = StayWanted(kind="stay", city="NBO", check_in=date(2027, 7, 2), check_out=date(2027, 7, 9), rooms=1)  # fmt: skip
    return [
        plan_request(trip_id, 1, flights, 1, wishes("Price matters more than speed."), []),
        plan_request(trip_id, 2, stay, 1, wishes("Close to wildlife, somewhere calm."), [], Money(amount=1500, currency="USD")),  # fmt: skip
    ]


def sydney_trip() -> list[PlanRequested]:
    trip_id = new_trip_id()
    family = [Child(age=6, own_seat=True), Child(age=10, own_seat=True)]
    flights = FlightsWanted(
        kind="flights",
        journeys=[
            journey("TYO", "SYD", date(2027, 7, 3)),
            journey("SYD", "AKL", date(2027, 7, 7)),
            journey("AKL", "TYO", date(2027, 7, 11)),
        ],
    )
    sydney = StayWanted(kind="stay", city="SYD", check_in=date(2027, 7, 3), check_out=date(2027, 7, 7), rooms=1)  # fmt: skip
    auckland = StayWanted(kind="stay", city="AKL", check_in=date(2027, 7, 7), check_out=date(2027, 7, 11), rooms=1)  # fmt: skip
    return [
        plan_request(trip_id, 1, flights, 2, wishes("Nonstop flights only."), family),
        plan_request(trip_id, 2, sydney, 2, wishes("Near the water, nothing noisy at night."), family),  # fmt: skip
        plan_request(trip_id, 3, auckland, 2, wishes("Near the water, nothing noisy at night."), family),  # fmt: skip
    ]


async def main() -> None:
    async with event_broker(SOURCE) as broker:
        trips = [
            await request_plans(broker, nairobi_trip()),
            await request_plans(broker, sydney_trip()),
        ]
        await show_plans(broker, [request for trip in trips for request in trip])
        print("\nTo read one of the workflows from the audit record:\n", flush=True)
        for trip in trips:
            print(f"  grep {trip[0].correlationid} data/audit.log", flush=True)
        print(flush=True)


if __name__ == "__main__":
    asyncio.run(main())
