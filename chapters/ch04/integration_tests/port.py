"""Publishing through the port, where a test needs it: a message delivered twice under one id, an
event of the record delivered again, a trip opened by a script, and the answers of
`DestinationInspirationAgent` and `SupportAdapter`, since neither component is built yet.

Every id generated here is generated from the customer and a value of the test's own, as the chat
channel generates the id of a posted message, so that no id is shared by two customers.
"""

import asyncio
from uuid import uuid4

from agentic_eda.connect import event_broker
from agentic_eda.contracts import EventContract
from agentic_eda.publishing import derived_id, publish_fact

SOURCE = "IntegrationTests"


def generated(customer_id: int, kind: str) -> str:
    """A new id of the customer's, generated from the customer and a value of its own: `kind` is
    an event's type, for the id of an event, or `"conversation"`, for the id of a conversation."""
    return derived_id(SOURCE, f"{customer_id}:{uuid4().hex}", kind, 0)


def publish(fact: EventContract, attributes: dict, id: str, times: int = 1) -> None:
    """Publish an event instance through the port under the id given, the number of times given,
    each time with the same attributes."""

    async def published() -> None:
        async with event_broker(f"{SOURCE}-{uuid4().hex[:8]}") as broker:
            for _ in range(times):
                await publish_fact(broker, SOURCE, fact, attributes, id=id)

    asyncio.run(published())


def publish_again(recorded: dict) -> None:
    """Publish an event of the audit record again, as it was recorded: its id, its source, its data,
    and its attributes."""
    envelope = ("id", "type", "source", "data", "specversion", "datacontenttype")
    attributes = {k: v for k, v in recorded.items() if k not in envelope}

    async def published() -> None:
        async with event_broker(f"{SOURCE}-{uuid4().hex[:8]}") as broker:
            await broker.publish(
                recorded["type"],
                recorded["source"],
                recorded["data"],
                id=recorded["id"],
                attributes=attributes,
            )

    asyncio.run(published())
