"""What the integration tests share: the customer channel, the scripted LLM, and the stores.

The tests stand in for the customer channel, as the demo scripts do, and send the scripts'
requests. Everything else is the real thing: the components in their own images, the two
simulators, Kafka, and PostgreSQL. Only the model is scripted, so every run reads the same
answers: each rule below matches one prompt of today's agents by a sentence of its own.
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
from customer_channel import LISBON, TO_THE_CUSTOMER  # noqa: E402
from second_thoughts import NEW_WORDS  # noqa: E402
from travel_agency import event_types  # noqa: E402

SCRIPTED_LLM = os.environ["SCRIPTED_LLM_URL"]
PATIENCE = 90  # seconds to wait for one event


def says(model: str, contains: list[str], answer: dict, **rule) -> dict:
    return {"model": model, "contains": contains, "answer": {"content": json.dumps(answer)}, **rule}


def calls(model: str, contains: list[str], tool: str, arguments: dict, **rule) -> dict:
    answer = {"tool_calls": [{"name": tool, "arguments": arguments}]}
    return {"model": model, "contains": contains, "answer": answer, **rule}


# The Planner's four prompts, each answered for every plan. A translation naming no filter, no
# soft requirement and no order, and a ranking naming no row: code's own order stands, and the
# plan says the rows were not ranked.
NO_TRANSLATION = {"hard": [], "soft": [], "order": [], "does_not_matter": []}
TRANSLATE_FLIGHTS = "You prepare one item for a travel agency: flights"
TRANSLATE_STAYS = "You prepare one item for a travel agency: a hotel stay"
RANK_FLIGHTS = "You plan one item for a travel agency: flights"
RANK_STAYS = "You plan one item for a travel agency: a hotel stay"


def planner(translation_seconds: float = 0) -> list[dict]:
    """The Planner's rules, its translations taking the seconds given."""
    slow = {"times": None, "delay_seconds": translation_seconds}
    return [
        says("planner", [TRANSLATE_FLIGHTS], NO_TRANSLATION, **slow),
        says("planner", [TRANSLATE_STAYS], NO_TRANSLATION, **slow),
        says("planner", [RANK_FLIGHTS], {"order": []}, times=None),
        says("planner", [RANK_STAYS], {"order": []}, times=None),
    ]


# The Booking agent's three prompts, `scope.v1.md`, `merge.v1.md` and `propose.v1.md`: the
# scoping and merge prompts by their first sentences, and the proposing prompt by a sentence of
# today's text alone, so that a request built from an older text finds no rule.
SCOPING = "You read the wishes of the parties of a trip"
MERGING = "You keep the list of the wishes of the parties of a trip"
PROPOSING = "A wish held by several parties is each party's own"


def wish(text: str, *items: int, by: list[int], strength: str = "important") -> dict:
    answers = [{"item": n, "applies": n in items, "reason": "as written"} for n in range(1, 6)]
    return {"wish": text, "asked_by": by, "strength": strength, "scope": "items", "items": answers}


# The scripts' wishes, read as a careful reader reads them: who asks each, how firm, and where.
SCOPE = [
    wish("Anna: I only fly nonstop, the flight we share included.", 1, 3, by=[1], strength="must"),
    wish("David: the cheapest fare for my own flights is fine.", 2, by=[2]),
    wish("A quiet hotel in Madrid.", 4, by=[1, 2]),
    wish("A hotel with a pool in Lisbon.", LISBON, by=[1, 2]),
]
FIRST_FARES = ["1-01a", "2-01a", "3-01a", "4-01a", "5-01a"]  # the first fare of every item


def present(*options: list[str]) -> dict:
    return {
        "options": [
            {"fares": fares, "label": f"option {n}", "rationale": "as read", "gives_up": []}
            for n, fares in enumerate(options, 1)
        ],
        "suggestions": [],
    }


EARLIER_AND_LATER = ["S3", "S4"]  # the suggestions of every date a day earlier, and a day later


def pool_in_lisbon(alternative: str, fare: str, hotel: str) -> list[dict]:
    """The Booking agent's proposing rule for the second act: one option, every item's first fare
    and the hotel with a pool, and two suggestions of the list. It matches the request showing
    the hotel under the code given, read from the hotel's plan, so a wrong code finds no rule."""
    answer = present([*FIRST_FARES[:-1], alternative + fare])
    answer["suggestions"] = EARLIER_AND_LATER
    showing = f"{alternative}: {hotel},"
    return [calls("booking-agent", [PROPOSING, showing], "present", answer, times=None)]


def flights_later(seconds: float) -> list[dict]:
    """The Planner's translation of a flights item, taking the seconds given: the stays' plans
    come first."""
    return [says("planner", [TRANSLATE_FLIGHTS], NO_TRANSLATION, times=None, delay_seconds=seconds)]


def merging() -> list[dict]:
    """The Booking agent's merge rule for the fifth act: Anna's new words, that a stop is fine,
    withdraw her wish to fly nonstop, `w1`, as a careful reader reads them. It matches the merge
    request holding her words alone, once."""
    withdrawn = {"added": [], "changed": [], "withdrawn": ["w1"]}
    return [calls("booking-agent", [MERGING, NEW_WORDS], "merge", withdrawn)]


def booking(proposing_seconds: float = 0) -> list[dict]:
    """The Booking agent's rules: the scope above, and one option of every item's first fare,
    the proposing turn taking the seconds given."""
    return [
        calls("booking-agent", [SCOPING], "scope", {"wishes": SCOPE}, times=None),
        calls(
            "booking-agent",
            [PROPOSING],
            "present",
            present(FIRST_FARES),
            times=None,
            delay_seconds=proposing_seconds,
        ),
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
    """Add rules once the scenario knows what they must say, ahead of the ones loaded."""
    scripted("POST", "/rules", rules)


def unanswered() -> list[dict]:
    return scripted("GET", "/requests")["unanswered"]


def holding(prompt: str) -> int:
    """How many requests of the Booking agent, answered or not, hold a prompt's sentence."""
    record = scripted("GET", "/requests")
    return sum(
        any(prompt in str(message.get("content")) for message in r["messages"])
        for r in [*record["answered"], *record["unanswered"]]
        if r["model"] == "booking-agent"
    )


# The tools offered by each turn: the proposing turn is one pass, with no tool but its two ends.
TURNS = {("scope",): "scope", ("merge",): "merge", ("present", "request_clarification"): "propose"}


def booking_requests() -> list[str]:
    """The turn of each request of the Booking agent answered so far, by the tools it offers;
    a request offering other tools is named by them, and fails every test comparing turns."""
    answered = scripted("GET", "/requests")["answered"]
    return [
        TURNS.get(tuple(sorted(r["tools"])), f"tools {r['tools']}")
        for r in answered
        if r["model"] == "booking-agent"
    ]


class Channel:
    """One workflow as the customer channel sees it: what it publishes, and what comes back."""

    def __init__(self, broker: EventBroker, correlation_id: str | None = None) -> None:
        self.broker = broker
        self.correlation_id = correlation_id or str(uuid4())
        self.arrived: asyncio.Queue[WireEvent] = asyncio.Queue()
        self.passed: list[WireEvent] = []  # the events heard while waiting for another

    async def listen(self) -> None:
        for event_type in TO_THE_CUSTOMER:
            await self.broker.subscribe(event_type, self._receive)

    async def _receive(self, event: WireEvent) -> None:
        if getattr(event, "correlationid", None) == self.correlation_id:
            await self.arrived.put(event)

    async def say(self, fact, **attributes: str) -> WireEvent:
        return await publish_fact(
            self.broker,
            "IntegrationTests",
            fact,
            {"correlationid": self.correlation_id, **attributes},
        )

    async def hear(self, *wanted: str, patience: float = PATIENCE) -> WireEvent:
        """The next event of the workflow of a type wanted; the others are kept in `passed`."""
        while True:
            event = await asyncio.wait_for(self.arrived.get(), timeout=patience)
            if event.type in wanted:
                return event
            self.passed.append(event)

    async def hears_none_of(self, *types: str, seconds: float) -> bool:
        """Whether no event of these types arrives within the seconds given."""
        with suppress(TimeoutError):
            await self.hear(*types, patience=seconds)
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


async def rows(query: str, *values) -> list[tuple]:
    async with await psycopg.AsyncConnection.connect(os.environ["STATE_STORE_URL"]) as connection:
        found = await connection.execute(query, values)
        return await found.fetchall()


async def trip_row(where: str, value) -> tuple | None:
    """A trip's row in PostgreSQL: its id, its status, and its version."""
    found = await rows(f"SELECT id, state->>'status', version FROM trips WHERE {where} = %s", value)
    return found[0] if found else None


async def plans_of(trip_id: int) -> list[dict]:
    """The plans recorded for a trip, each a state created with the Trip, in their order."""
    found = await rows(
        "SELECT state FROM plans WHERE (state->>'trip_id')::int = %s ORDER BY id", trip_id
    )
    return [state for (state,) in found]


def audit_record() -> list[dict]:
    """Every event the audit consumer has recorded so far.

    An event's line ends with a newline, and the consumer appends the line while the tests read:
    a last line with no newline is still being written, so it is left for the next reading. A
    whole line failing to parse still raises."""
    with open(os.environ["AUDIT_LOG"]) as record:
        *whole, _ = record.read().split("\n")
    return [json.loads(line) for line in whole]


EVERY = 0.5  # seconds between two readings of the audit record


async def recorded(event: WireEvent) -> None:
    """Wait until the audit record holds an event, found by its id, for up to `PATIENCE` seconds.

    The audit consumer reads Kafka on its own, so an event heard on a channel may not be recorded
    yet. A test waits for the last event heard on its channel before reading the record: a key's
    events on one topic are recorded in their order, so the earlier ones are recorded too."""
    deadline = asyncio.get_running_loop().time() + PATIENCE
    while not any(e["id"] == event.id for e in audit_record()):
        if asyncio.get_running_loop().time() >= deadline:
            raise AssertionError(f"the audit record never held {event.type} {event.id}")
        await asyncio.sleep(EVERY)


def last_heard(channel, event_type: str) -> WireEvent:
    """The last event of a type heard on a channel while it waited for another.

    Events of two topics are recorded in no fixed order, so a test reading the record for a
    second topic waits for that topic's last event heard as well."""
    heard = [event for event in channel.passed if event.type == event_type]
    assert heard, f"no {event_type} was heard on the channel"
    return heard[-1]


PLANNING = {event_types.PLAN_REQUESTED, event_types.PLAN_PROPOSED}  # the types naming no trip


def of_trip(trip_id: int, event_type: str) -> list[dict]:
    """The events of a type about one trip in the audit record, in the order recorded.

    A planning event names its trip by its `subject`, a subject being its publisher's, and
    Booking is the one requester of planning here, so the subject of a planning event is a
    trip's id. A booking event names it in its data. Each is read strictly: an event of the
    type with no such attribute or field raises."""
    if event_type in PLANNING:
        return [e for e in audit_record() if e["type"] == event_type and e["subject"] == str(trip_id)]  # fmt: skip
    return [e for e in audit_record() if e["type"] == event_type and e["data"]["trip_id"] == trip_id]  # fmt: skip
