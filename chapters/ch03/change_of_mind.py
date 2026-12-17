"""The customer changes their mind: a tradeoff, a higher limit, and one item planned again.

The second act of the demo. The trip of the first act holds one more budget, a highest total
on the stay in Lisbon, a liking set below the price of every hotel there with a pool. Every
combination is still valid, since a soft limit decides nothing, so the first proposal holds
tradeoffs, each saying what it breaks: a wish given up, or the limit passed with the amount.
The customer reads the option with a hotel with a pool, sees by how much it passes the limit,
and raises the limit by that amount rounded up to the next hundred, in their own words, with
the whole requirements and the number of the revision read. The limit covers one item alone,
so it is that item's price range: its brief changes, and the stay in Lisbon is the one item
planned again. A second proposal follows, and the customer selects an option of it.
"""

import asyncio
from decimal import ROUND_CEILING, Decimal
from uuid import uuid4

from customer_channel import (
    ANSWER_WITHIN,
    CUSTOMER_ID,
    LISBON,
    ON_LISBON,
    SOURCE,
    Conversation,
    hang_up,
    open_trip,
    proposed,
    select,
    the_trip,
)

from agentic_eda import console
from agentic_eda.connect import event_broker
from travel_agency import event_types
from travel_agency.events.booking import (
    ProposalReady,
    TripChangeRequested,
    TripCreated,
    TripItinerary,
)

STEP = 100  # USD: the customer raises the limit by whole hundreds


def raise_by(ready: ProposalReady) -> int | None:
    """What the customer adds to the Lisbon limit, read from the proposal: how far the option
    with a hotel with a pool in Lisbon passes the limit, rounded up to the next hundred (the
    least, where several options have one). A model may leave the pool out of every option
    passing the limit: the script then says so and takes the option passing it by the least.
    None when no option passes the limit. A limit passed names its budget by what the budget
    covers, so the Lisbon limit is the one on the stay in Lisbon alone."""
    passing = [
        (broken.by.amount, with_a_pool(option))
        for option in ready.itineraries
        for broken in option.broken_limits
        if broken.covers == ON_LISBON and broken.end == "at_most"
    ]
    if not passing:
        return None
    amounts = [by for by, pool in passing if pool]
    if not amounts:
        print(
            "  No option with a hotel with a pool in Lisbon passes the limit on it, so the "
            "customer takes the option passing the limit by the least.",
            flush=True,
        )
        amounts = [by for by, _ in passing]
    return rounded_up(min(amounts))


def with_a_pool(option: TripItinerary) -> bool:
    """Whether the option's hotel in Lisbon lists a pool among its amenities."""
    return any(
        pick.item == LISBON and pick.offered.kind == "stay" and "pool" in pick.offered.amenities
        for pick in option.picks
    )


def rounded_up(amount: Decimal) -> int:
    """An amount rounded up to the next hundred: 451.92 is 500, and 400.00 stays 400."""
    return int((amount / STEP).to_integral_value(rounding=ROUND_CEILING)) * STEP


def reason(by: int) -> str:
    """The customer's words for the change."""
    return f"We can spend {by:,} more on the hotel in Lisbon: the pool matters to us."


def raised(created: TripCreated, ready: ProposalReady, by: int) -> TripChangeRequested:
    """The whole requirements with the Lisbon limit raised by the amount given, read from the
    revision answered by the proposal: a change names the revision read when it was composed."""
    requirements = created.requirements.model_copy(deep=True)
    (lisbon,) = [b for b in requirements.budgets if b.covers == ON_LISBON]
    lisbon.at_most.amount.amount += Decimal(by)
    return TripChangeRequested(
        trip_id=ready.trip_id,
        customer_id=CUSTOMER_ID,
        requirements=requirements,
        requirements_revision=ready.requirements_revision,
        preferences="",
        withdrawn_wishes=[],
        reason=reason(by),
    )


async def change(conversation: Conversation, created: TripCreated, ready: ProposalReady) -> None:
    """Raise the Lisbon limit by what the proposal shows, then follow the item planned again to
    the second proposal, and select an option of it."""
    by = raise_by(ready)
    if by is None:
        console.success(
            "no option of the proposal passes the limit on the Lisbon hotel, so the customer "
            "has nothing to raise; the script stops here."
        )
        return
    print(f'\nThe customer writes: "{reason(by)}"\n', flush=True)
    # The change's plan requests are on planning's topic and may arrive before
    # `booking.TripChanged`, so the count starts before the change is published.
    conversation.passed.clear()
    await conversation.say(raised(created, ready, by))
    answer = await conversation.hear(
        event_types.TRIP_CHANGED, event_types.TRIP_ACTION_REFUSED, within=ANSWER_WITHIN
    )
    if answer.type == event_types.TRIP_ACTION_REFUSED:
        console.success(f"booking refused the change: {answer.data['reason']}.")
        return
    again = await proposed(conversation)
    # Each request's lane, whole, as its event holds it, in the order of arrival.
    asked = [e.partitionkey for e in conversation.passed if e.type == event_types.PLAN_REQUESTED]
    lanes = ", ".join(asked) or "none"
    console.success(f"{len(asked)} plan request(s) after the change, in lane(s) {lanes}.")
    if again is not None:
        await select(conversation, again)


async def main() -> None:
    async with event_broker(SOURCE, start="beginning") as broker:
        conversation = Conversation(broker)
        await conversation.listen()
        listening = asyncio.create_task(broker.run())

        request = the_trip(conversation_id=str(uuid4()), lisbon_limit=True)
        opened = await open_trip(conversation, request)
        ready = None if opened is None else await proposed(conversation)
        if ready is not None:
            await change(conversation, TripCreated.model_validate(opened.data), ready)
        await hang_up(listening)


if __name__ == "__main__":
    asyncio.run(main())
