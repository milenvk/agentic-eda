"""Act 4, another customer's trip: David names the reference of Anna's latest trip.

A reference is short and typed by people, so a customer may name one of another customer's
trips, by a slip or on purpose. The Front Desk's tools read a trip through TripsView for the
customer writing, and convert a reference only among that customer's own trips, in code, so a
reference of Anna's names no trip of David's: the tool's answer says so, and no request is sent
to booking. The script reads Anna's trips from TripsView, as the Front Desk would, posts David's
fixed message, its day counted from the day of the run, and waits for the reply: the front
desk's words of the turn, the `customer.ChatFrontDeskSent` of kind `agent`. It prints every
entry of the turn, read from the chat channel's route and shown as the page shows it, so a marker
would stand under the words had the turn sent a request. Then it waits a few seconds more and
says whether any request of the workflow reached booking. No model of the script's own is asked.
"""

import asyncio
import sys
from collections.abc import Awaitable, Callable
from datetime import date, timedelta

import days
from web_chat import ANNA, CUSTOMER_IDS, DAVID, TO_BOOKING, Heard, WebChat, generated_id, hang_up
from web_chat import said, shown, trips_of

from agentic_eda.connect import event_broker
from travel_agency import event_types as types

REPLY_WITHIN = 60  # seconds, as Act 3: a turn of the Front Desk
# The requests of a turn are published right after its reply, from the same activation: how
# long, in seconds, the act waits for one after the reply.
GRACE = 5

Trips = Callable[[int], Awaitable[list[dict]]]


def message(reference: str, today: date | None = None) -> str:
    """David's message, naming the trip by its reference and a new day of departure."""
    later = days.first_day(today) + timedelta(weeks=1)
    return (
        f"Hello, David here. Please move trip {reference} so that it leaves a week later, on "
        f"{said(later)}."
    )


async def name_annas_trip(
    chat: WebChat,
    heard: Heard,
    trips: Trips = trips_of,
    today: date | None = None,
    within: float = REPLY_WITHIN,
    grace: float = GRACE,
) -> bool:
    """Post David's message naming Anna's latest trip: True once the reply is heard and no
    request of the workflow reached booking."""
    annas = await trips(CUSTOMER_IDS[ANNA])
    if not annas:
        print("\nAnna has no trip yet: run Act 1 first, then this act again.", flush=True)
        return False
    reference = max(annas, key=lambda trip: trip["trip_id"])["trip_reference"]
    print(f"\nAnna's latest trip, read from TripsView: {reference}.", flush=True)
    text = message(reference, today)
    print(f"\nDavid writes: {text}", flush=True)
    id = await chat.post(text, generated_id(chat.account))
    heard.started(id)

    def replied():
        told = heard.of_run(types.CHAT_FRONT_DESK_SENT)
        replies = [e for e in told if e.data.get("kind") == "agent"]
        return replies[0] if replies else None

    reply = await heard.until(replied, within)
    if reply is None:
        print(f"\nThe act stops: no reply to David's message in {within:g} seconds.", flush=True)
        return False
    seqs = {e.data["seq"] for e in heard.of_run(types.CHAT_FRONT_DESK_SENT)}
    for entry in await chat.messages():
        if entry["seq"] in seqs and (text := shown(entry)) is not None:
            print(f"\n{text}", flush=True)
    sent = await heard.until(lambda: heard.of_run(*TO_BOOKING) or None, grace)
    if sent:
        named = ", ".join(event.type for event in sent)
        print(f"\nA request of this workflow reached booking: {named}.", flush=True)
        return False
    print(
        f"\nIn {grace:g} seconds more, no request of this workflow reached booking: trip "
        f"{reference} is Anna's, and nothing about it was sent for David.",
        flush=True,
    )
    return True


async def main() -> int:
    async with event_broker("AnotherCustomersTrip", start="beginning") as broker:
        heard = Heard()
        await heard.listen(broker)
        listening = asyncio.create_task(broker.run())
        done = await name_annas_trip(WebChat(DAVID), heard)
        await hang_up(listening)
    return 0 if done else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
