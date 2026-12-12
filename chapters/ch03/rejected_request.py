"""A request that is no business request: it passes the contract and fails the Trip's rules.

Anna's journeys are out of order, the way home first, which no field constraint can catch, so
the event validates at the boundary and reaches the Booking agent, whose `open` operation
checks the rules in code and answers `booking.TripRequestRejected` under the customer's key,
with every reason. No trip is opened, no model is asked, and planning is never asked.
"""

import asyncio
from uuid import uuid4

from customer_channel import TRIP_WITHIN, Conversation, hang_up, the_trip

from agentic_eda import console
from agentic_eda.connect import event_broker
from travel_agency import event_types
from travel_agency.events.booking import TripRequested

SOURCE = "RejectedRequestScript"

console.quiet_client_logs()


def out_of_order(request: TripRequested) -> TripRequested:
    """The same request with the journeys of the first item in reverse order."""
    refused = request.model_copy(deep=True)
    refused.items[0].wanted.journeys.reverse()
    return refused


async def main() -> None:
    async with event_broker(SOURCE, start="beginning") as broker:
        conversation = Conversation(broker)
        await conversation.listen()
        listening = asyncio.create_task(broker.run())

        await conversation.say(out_of_order(the_trip(conversation_id=str(uuid4()))))
        print(
            "\nThe event is valid against its contract; the Trip's rules are another matter...\n",
            flush=True,
        )
        answer = await conversation.hear(
            event_types.TRIP_REQUEST_REJECTED, event_types.TRIP_CREATED, within=TRIP_WITHIN
        )
        if answer.type == event_types.TRIP_REQUEST_REJECTED:
            console.success(
                f"refused by the Trip, with the reason: {answer.data['reason']}. No trip is opened."
            )
        await hang_up(listening)


if __name__ == "__main__":
    asyncio.run(main())
