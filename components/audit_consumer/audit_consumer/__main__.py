"""Runs the Audit Consumer against the configured broker."""

import asyncio
import functools
import os

from agentic_eda import console
from agentic_eda.connect import event_broker
from travel_agency import event_types

from .consumer import SOURCE, record

# One subscription per event type of chapters 1 to 3, where AUDIT_CONTEXTS is unset. From
# chapter 4 the chapter's compose file sets the contexts, and the consumer subscribes to one
# context prefix for each (the port has no subscribe-all). This list gains no later type.
EVENT_TYPES = [
    event_types.PLAN_REQUESTED,
    event_types.PLAN_PROPOSED,
    event_types.TRIP_REQUESTED,
    event_types.TRIP_REQUEST_REJECTED,
    event_types.TRIP_CREATED,
    event_types.OPTION_SELECTION_REQUESTED,
    event_types.PROPOSAL_REJECTION_REQUESTED,
    event_types.TRIP_CHANGE_REQUESTED,
    event_types.PROPOSAL_READY,
    event_types.ITINERARY_APPROVED,
    event_types.PROPOSAL_REJECTED,
    event_types.TRIP_CHANGED,
    event_types.CLARIFICATION_REQUESTED,
    event_types.TRIP_ACTION_REFUSED,
]


def subscriptions(contexts: str) -> list[str]:
    """`AUDIT_CONTEXTS`: a list of contexts separated by commas, one `"<context>.*"` prefix
    for each context named. Unset or empty, each type of `EVENT_TYPES` by its constant. A name
    that is no context of the event-type constants stops the consumer at start."""
    if not contexts.strip():
        return list(EVENT_TYPES)
    known = sorted(
        {
            value.partition(".")[0]
            for name, value in vars(event_types).items()
            if name.isupper() and isinstance(value, str)
        }
    )
    named = [name.strip() for name in contexts.split(",")]
    for name in named:
        if name not in known:
            raise RuntimeError(
                f"AUDIT_CONTEXTS must name contexts of the event types separated by commas, "
                f"among {', '.join(known)}; {name!r} is not one"
            )
    return [f"{name}.*" for name in dict.fromkeys(named)]


async def main() -> None:
    console.configure_logging()
    handler = functools.partial(record, os.environ.get("AUDIT_LOG", "/data/audit.log"))
    subscribed = subscriptions(os.environ.get("AUDIT_CONTEXTS", ""))
    async with event_broker(SOURCE) as broker:
        for event_type in subscribed:
            await broker.subscribe(event_type, handler)
        await broker.run()


if __name__ == "__main__":
    asyncio.run(main())
