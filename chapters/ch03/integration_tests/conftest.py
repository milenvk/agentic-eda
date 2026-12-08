"""What the integration tests share: the customer channel, the scripted LLM, and the Trip's row.

The tests stand in for the customer channel, as the demo scripts do, and reuse the scripts'
request. Everything else is the real thing: the components in their own images, Kafka, and
PostgreSQL. Only the model is scripted, so every run reads the same answers.
"""

import asyncio
import json
import os
import sys
import urllib.request
from contextlib import suppress
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest

# The demo scripts are located in the chapter directory, not in a package.
sys.path.insert(0, str(Path(__file__).parent.parent))

from agentic_eda.broker import EventBroker, WireEvent  # noqa: E402
from agentic_eda.connect import event_broker  # noqa: E402
from agentic_eda.publishing import publish_fact  # noqa: E402
from travel_agency import event_types  # noqa: E402

SCRIPTED_LLM = os.environ["SCRIPTED_LLM_URL"]
PATIENCE = 90  # seconds to wait for one event

TO_THE_CUSTOMER = [
    event_types.TRIP_CREATED,
    event_types.TRIP_REQUEST_REJECTED,
    event_types.PROPOSAL_READY,
    event_types.CLARIFICATION_REQUESTED,
    event_types.ITINERARY_APPROVED,
    event_types.ITINERARY_REJECTED,
    event_types.TRIP_CHANGED,
]


def says(model: str, contains: list[str], answer: dict, **rule) -> dict:
    return {"model": model, "contains": contains, "answer": {"content": json.dumps(answer)}, **rule}


def calls(model: str, contains: list[str], tool: str, arguments: dict, **rule) -> dict:
    answer = {"tool_calls": [{"name": tool, "arguments": arguments}]}
    return {"model": model, "contains": contains, "answer": answer, **rule}


# The Planner's judgement, scripted once for every plan. With no offer picked and no
# itinerary judged, the Planner falls back on arithmetic: the cheapest and the fastest offers.
PLANNER = [
    says(
        "itinerary-planner",
        ["Two searches work for you"],
        {"journeys": [], "stays": [], "note": "Favour the lowest total."},
        times=None,
    ),
    says("itinerary-planner", ["You search flights"], {"offer_ids": [], "reason": "by price"}, times=None),  # fmt: skip
    says("itinerary-planner", ["You search hotels"], {"offer_ids": [], "reason": "by price"}, times=None),  # fmt: skip
    says("itinerary-planner", ["Rank them for this customer"], {"judgements": []}, times=None),
]


def scripted(method: str, path: str, body=None) -> dict:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        SCRIPTED_LLM + path, data=data, method=method, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read())


def script(rules: list[dict]) -> None:
    """Start a scenario: these rules and an empty record."""
    scripted("PUT", "/rules", rules)


def also(rules: list[dict]) -> None:
    """Add rules once the scenario knows what they must say, such as a proposal's id."""
    scripted("POST", "/rules", rules)


def unanswered() -> list[dict]:
    return scripted("GET", "/requests")["unanswered"]


class Channel:
    """One workflow as the customer channel sees it: what it publishes, and what comes back."""

    def __init__(self, broker: EventBroker, correlation_id: str | None = None) -> None:
        self.broker = broker
        self.correlation_id = correlation_id or str(uuid4())
        self.arrived: asyncio.Queue[WireEvent] = asyncio.Queue()

    async def listen(self) -> None:
        for event_type in TO_THE_CUSTOMER:
            await self.broker.subscribe(event_type, self._receive)

    async def _receive(self, event: WireEvent) -> None:
        if getattr(event, "correlationid", None) == self.correlation_id:
            await self.arrived.put(event)

    async def say(self, fact, **attributes: str) -> WireEvent:
        return await publish_fact(
            self.broker, "IntegrationTests", fact, {"correlationid": self.correlation_id, **attributes}
        )  # fmt: skip

    async def hear(self, patience: float = PATIENCE) -> WireEvent:
        """The next event booking publishes for this workflow."""
        return await asyncio.wait_for(self.arrived.get(), timeout=patience)

    async def hears_nothing_for(self, seconds: float) -> bool:
        with suppress(TimeoutError):
            await asyncio.wait_for(self.arrived.get(), timeout=seconds)
            return False
        return True


@pytest.fixture
async def open_channel():
    """Open a channel on a workflow: a new one, or one a previous phase started."""
    opened = []

    async def open_(correlation_id: str | None = None) -> Channel:
        # A consumer group of its own, reading from the beginning: the test hears what was
        # published while it was joining, and what an earlier phase left on the topic.
        connection = event_broker(f"IntegrationTests-{uuid4().hex[:8]}", start="beginning")
        broker = await connection.__aenter__()
        channel = Channel(broker, correlation_id)
        await channel.listen()
        opened.append((connection, asyncio.create_task(broker.run())))
        return channel

    yield open_
    for connection, listening in opened:
        listening.cancel()
        with suppress(asyncio.CancelledError):
            await listening
        await connection.__aexit__(None, None, None)


async def trip_row(where: str, value) -> tuple | None:
    """A trip's row in PostgreSQL: its id, its status, and its version."""
    async with await psycopg.AsyncConnection.connect(os.environ["STATE_STORE_URL"]) as connection:
        found = await connection.execute(
            f"SELECT id, state->>'status', version FROM trips WHERE {where} = %s", (value,)
        )
        return await found.fetchone()


def audit_record() -> list[dict]:
    """Every event the audit consumer has recorded so far."""
    with open(os.environ["AUDIT_LOG"]) as record:
        return [json.loads(line) for line in record]


def cheapest_rank(ready: WireEvent) -> int:
    return min(ready.data["itineraries"], key=lambda i: i["total"]["amount"])["rank"]
