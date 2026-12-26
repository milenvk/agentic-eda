"""The Front Desk over in-memory ports, and the fixtures handed on to the tests of its turn.

`desk` runs the app's own activator on an in-memory broker and journal, with Anna and David
seeded by the preparation step's own function and the view of the messages set as the app's
lifespan sets it, and with no model: a turn stores its reply alone, on whose channel a fact is
told. `storing` runs the same with the turn left out whole, for the tests of storing.
`talking` runs the same with the model turn, its model the scripted one and its `TripsView`
the stand-in. One `Clock` stands for the Front Desk's clock and times every event published
by a test. `provider` serves the scripted model on a port of this machine, `silent` stands in
for a provider accepting each request and never answering it, and `trips` stands in for the
client of `TripsView`. For the evaluation's tests, `reporting` sets the usage reported on
each answer, and `priced` gives the scripted model a row of the prices.

The suite runs twice: with no database, and with PostgreSQL. A test marked `postgres` needs
the database named by `STATE_STORE_URL`. Without the variable it is skipped; with it, every
one of them must run, and a skipped one fails the run.
"""

import os
import socketserver
import threading
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import litellm
import pytest
import scripted
from agentic_eda import connect, eda
from agentic_eda.broker import WireEvent
from agentic_eda.contracts import EventContract
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.memory_journal import InMemoryJournal
from agentic_eda.memory_state_view import InMemoryStateView
from agentic_eda.publishing import publish_fact
from front_desk import app as served
from front_desk import prepare, turns
from travel_agency.events.customer import ChatCustomerSent, SmsCustomerSent
from trips_stand_in import TripsViewStandIn

SOURCE = "FrontDesk"
ANNA, DAVID = 1, 2
STARTS = datetime(2027, 2, 1, 9, 30, tzinfo=UTC)  # the first reading of the tests' clock

HAS_A_DATABASE = "STATE_STORE_URL" in os.environ
skipped_with_a_database: list[str] = []


def pytest_collection_modifyitems(items):
    if HAS_A_DATABASE:
        return
    no_database = pytest.mark.skip(reason="no database: STATE_STORE_URL is not set")
    for item in items:
        if "postgres" in item.keywords:
            item.add_marker(no_database)


def pytest_runtest_logreport(report):
    if HAS_A_DATABASE and report.skipped and "postgres" in report.keywords:
        skipped_with_a_database.append(report.nodeid)


def pytest_sessionfinish(session):
    if skipped_with_a_database:
        print(f"\nskipped although a database is there: {skipped_with_a_database}")
        session.exitstatus = 1


def iso(at: datetime) -> str:
    """A moment as a stored message holds it."""
    return at.isoformat().replace("+00:00", "Z")


@dataclass
class Clock:
    """The tests' one clock, read by the Front Desk as `turns.now` and by `Desk` for the time of
    each event published: every reading is one second after the one before, so a customer's
    message said after a message of the Front Desk is later than it, and a rerun of an
    activation reads a new time."""

    readings: list[datetime] = field(default_factory=list)

    def now(self) -> datetime:
        reading = STARTS + timedelta(seconds=len(self.readings))
        self.readings.append(reading)
        return reading


@dataclass
class Desk:
    """The Front Desk running on in-memory ports, with a test's helpers to publish and to read."""

    broker: InMemoryBroker
    journal: InMemoryJournal
    clock: Clock

    async def say(
        self,
        customer_id: int,
        text: str,
        id: str,
        at: datetime | None = None,
        client_msg_id: str = "",
    ) -> WireEvent:
        """A customer's chat message, published as the chat channel publishes it: the event's
        own id is its correlation id, and its time the clock's next reading, unless `at` is
        given."""
        fact = ChatCustomerSent(
            customer_id=customer_id, client_msg_id=client_msg_id or id, text=text
        )
        attributes = {"time": (at or self.clock.now()).isoformat(), "correlationid": id}
        return await publish_fact(self.broker, "ChatChannel", fact, attributes, id=id)

    async def text(
        self, customer_id: int, text: str, id: str, at: datetime | None = None
    ) -> WireEvent:
        """A customer's text, published as the SMS channel publishes it: as `say`, from the phone
        of the stored `Customer`."""
        (customer, _) = await self.customer(customer_id)
        fact = SmsCustomerSent(
            customer_id=customer_id, message_id=id, from_phone=customer["phone"], text=text
        )
        attributes = {"time": (at or self.clock.now()).isoformat(), "correlationid": id}
        return await publish_fact(self.broker, "SmsChannel", fact, attributes, id=id)

    async def tell(self, fact: EventContract, id: str, correlation: str) -> WireEvent:
        """A fact of another context, published in the workflow named by `correlation`."""
        attributes = {"time": self.clock.now().isoformat(), "correlationid": correlation}
        return await publish_fact(self.broker, "BookingAgent", fact, attributes, id=id)

    async def settled(self) -> None:
        await self.broker.settled()

    def answered(self, cause: str) -> list[WireEvent]:
        """The events published by the Front Desk in answer to one event, in order."""
        return [
            event for event in self.broker.published if getattr(event, "causationid", None) == cause
        ]

    def messages(self, customer_id: int) -> list[dict]:
        """The customer's stored messages, by `seq`."""
        rows = self.journal.created_store.rows.values()
        found = [row["state"] for row in rows if row["state"].get("customer_id") == customer_id]
        return sorted(found, key=lambda message: message["seq"])

    def message_versions(self) -> list[int]:
        return [row["version"] for row in self.journal.created_store.rows.values()]

    async def customer(self, customer_id: int) -> tuple[dict, int]:
        """The stored `Customer` and its version."""
        return await self.journal.state_store.load(customer_id)

    async def answered_up_to(self, customer_id: int, seq: int) -> None:
        """The `Customer`'s answered mark set at `seq`, as the turns answering the messages up to
        it set it: a log written straight into the table holds no turn to set it."""
        customers = self.journal.state_store
        customer, version = await customers.load(customer_id)
        marked = {**customer, "answered_seq": seq}
        await customers.commit(customer_id, marked, version, f"answered-{customer_id}-{seq}")

    async def store_message(self, customer_id: int, **written) -> int:
        """A message written straight into the table, as no activation of this chapter writes
        it (an outbound mail of Chapter 5, for one), under the next `seq` of the `Customer`'s
        count, the count raised with it: the next message stored takes the `seq` after it."""
        customers, messages = self.journal.state_store, self.journal.created_store
        customer, version = await customers.load(customer_id)
        seq = customer["message_count"] + 1
        raised = {**customer, "message_count": seq}
        await customers.commit(customer_id, raised, version, f"written-{customer_id}-{seq}")
        id = await messages.create(f"written-{customer_id}-{seq}")
        document = {"customer_id": customer_id, "seq": seq, **written}
        await messages.commit(id, document, 0, f"written-{customer_id}-{seq}")
        return seq


@pytest.fixture
def journal() -> InMemoryJournal:
    return InMemoryJournal(SOURCE, "customers", created_table="messages")


@asynccontextmanager
async def running(monkeypatch, journal: InMemoryJournal):
    """The app's activator running on in-memory ports, Anna and David seeded."""
    broker = InMemoryBroker()

    @asynccontextmanager
    async def event_broker(client_name, start="now"):
        yield broker

    @asynccontextmanager
    async def opened_journal(client_name, created_table=None):
        yield journal

    monkeypatch.setattr(connect, "event_broker", event_broker)
    monkeypatch.setattr(connect, "journal", opened_journal)
    monkeypatch.setattr(turns.opened, "messages", InMemoryStateView(journal.created_store))
    clock = Clock()
    monkeypatch.setattr(turns, "now", clock.now)
    await prepare.seed(journal.state_store)
    async with served.activator.running():
        yield Desk(broker, journal, clock)


async def left_out(activation, request) -> None:
    """The model turn of a test of storing: it answers nothing and stores nothing."""
    activation.answer(eda.Nothing(reason="the model turn is left out of this test"))


REPLY = "The desks have your request."  # the words of a turn with no model


async def replied(activation, request) -> None:
    """The model turn of a test of telling, with no model asked: the turn's reply alone, its
    `agent` entry, on its message's channel and under its workflow, as a turn stores it."""
    activation.state.answered_seq = request.seq
    turns.stage(
        activation,
        turn=request.seq,
        channel=request.channel,
        direction="outbound",
        correlation_id=turns.correlation_of(request),
        created_at=turns.now(),
        kind="agent",
        content=REPLY,
        sent=[],
        answers=[request.seq],
    )
    activation.answer(*turns.announced_all(activation))


@pytest.fixture
async def desk(monkeypatch, journal):
    """The Front Desk with no model: each stored message is answered by `replied`, so a fact of
    its workflow finds the reply telling its channel."""
    monkeypatch.setattr(turns, "turn", replied)
    async with running(monkeypatch, journal) as running_desk:
        yield running_desk


@pytest.fixture
async def storing(monkeypatch, journal):
    """The Front Desk with the model turn left out: the handling of a stored message answers
    `eda.Nothing`, so a test of storing reads no reply."""
    monkeypatch.setattr(turns, "turn", left_out)
    async with running(monkeypatch, journal) as running_desk:
        yield running_desk


@pytest.fixture
async def talking(monkeypatch, journal, scripted_model, trips):
    """The Front Desk with its model turn: the model is the scripted one, its rules loaded by
    the test, and `TripsView` is the stand-in."""
    monkeypatch.setattr(turns.opened, "trips", trips)
    async with running(monkeypatch, journal) as running_desk:
        yield running_desk


def committed_meanwhile(monkeypatch, journal: InMemoryJournal, event_id: str, write) -> list:
    """A test double of another activation committing the `Customer` during an activation: just
    before the commit of the activation of `event_id`, the first time alone, the coroutine
    `write()` commits the `Customer` (a notification told meanwhile, say), so that the version
    check refuses the activation's commit and the activation runs again on the committed state.
    Returns the list of the refusals made, filled as they happen."""
    transaction = journal.transaction
    refused: list[str] = []

    @asynccontextmanager
    async def refusing():
        try:
            committing = eda.activation().event.id
        except RuntimeError:  # a commit of no activation: the test's own writing
            committing = None
        if committing == event_id and not refused:
            refused.append(event_id)
            await write()
        async with transaction():
            yield

    monkeypatch.setattr(journal, "transaction", refusing)
    return refused


@pytest.fixture(scope="session")
def provider():
    """The scripted model on a port of this machine, for the whole session. A test of a turn
    loads its rules with `scripted.script(...)` and names the model `openai/front-desk`."""
    with scripted.Server() as server:
        yield server


@pytest.fixture
def scripted_model(monkeypatch, provider) -> scripted.Server:
    """The Front Desk's model settings pointed at the scripted model, its rules emptied."""
    for name in (
        "FRONT_DESK_MODEL",
        "FRONT_DESK_FALLBACK_MODEL",
        "LLM_FALLBACK_MODEL",
        "LLM_TEMPERATURE",
        "LLM_REASONING_EFFORT",
        "LLM_TIMEOUT_SECONDS",
        "PROMPT_VERSION",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LLM_MODEL", f"openai/{scripted.MODEL}")
    monkeypatch.setenv("OPENAI_API_BASE", provider.base)
    monkeypatch.setenv("OPENAI_API_KEY", "scripted")
    scripted.script()
    return provider


class Silent(socketserver.ThreadingTCPServer):
    """A provider stand-in on a port of this machine: it accepts each connection, reads what it
    is sent, and never answers, as a provider stalling on a request does. `requests` counts the
    connections taken, one for each attempt of a call."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self) -> None:
        self.requests = 0
        self.closed = threading.Event()

        class Stalling(socketserver.BaseRequestHandler):
            def handle(handler) -> None:
                self.requests += 1
                handler.request.settimeout(0.1)
                while not self.closed.is_set():
                    try:
                        if not handler.request.recv(65536):
                            return  # the client gave up and closed the connection
                    except TimeoutError:
                        continue

        super().__init__(("127.0.0.1", 0), Stalling)
        self.base = f"http://127.0.0.1:{self.server_address[1]}"


@pytest.fixture
def silent():
    """A provider that never answers, served for one test."""
    server = Silent()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.closed.set()
    server.shutdown()
    server.server_close()


@pytest.fixture
def trips() -> TripsViewStandIn:
    """A stand-in for the client of `TripsView`, holding no trip until a test adds one."""
    return TripsViewStandIn()


@pytest.fixture
def reporting(monkeypatch):
    """The provider's stand-in reporting the usage set by the test on each answer: input and
    output tokens, or None for an answer reporting no usage."""
    shipped = litellm.acompletion
    reported = {"usage": (1234, 56)}

    async def acompletion(**arguments):
        response = await shipped(**arguments)
        if reported["usage"] is None:
            response.usage = None
        else:
            response.usage.prompt_tokens, response.usage.completion_tokens = reported["usage"]
        return response

    monkeypatch.setattr(litellm, "acompletion", acompletion)
    return reported


@pytest.fixture
def priced(monkeypatch) -> dict:
    """The scripted model priced by a row of its own, as the person running a local model
    writes one: at the prices of Claude Haiku 5.5's first tier, with no tier above, so the
    evaluation's cost guard reads its runs."""
    import front_desk_eval

    first = front_desk_eval.PRICES["anthropic/claude-haiku-5-5"][0]
    row = (front_desk_eval.Tier(first.input_usd, first.output_usd, None),)
    monkeypatch.setitem(front_desk_eval.PRICES, f"openai/{scripted.MODEL}", row)
    return row
