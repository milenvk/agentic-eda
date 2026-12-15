"""Opening a broker or a store: the one place any component names an implementation.

Every component's entry point calls ``event_broker`` and receives something it
can publish to and subscribe on. None of them names Kafka, reads a broker
address, or knows how the connection is closed. Swapping in another broker, or
a test double, is a change to this function alone. ``state_store`` is the same
function for the StateStore port, called by the activator for an agent only
reading its state, and the functions after it open the ports beside
the store: the journal of an agent that writes its state, with the stores written
through it, and the read-only views of the components around it.

Where the database is, and the schema and the table of a component's states, are
deployment facts: ``STATE_STORE_URL``, ``STATE_STORE_SCHEMA`` (``public`` when
unset), and ``STATE_STORE_TABLE``.
"""

import os
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

from . import reports
from .broker import EventBrokerConnection
from .journal import Journal
from .kafka_broker import KafkaEventBroker
from .postgres_journal import PostgresJournal
from .postgres_state_store import PostgresStateStore
from .postgres_state_view import PostgresStateView
from .state import StateStore
from .state_view import StateView


@asynccontextmanager
async def event_broker(
    client_name: str, start: str = "now"
) -> AsyncIterator[EventBrokerConnection]:
    """Open the configured broker for one component, and close it on the way out.

    ``client_name`` identifies the component to the broker. Where the broker
    lives is a deployment fact, read here from the environment.

    ``start`` chooses where a component reads from the first time it subscribes.
    The default, ``"now"``, delivers what is published from that moment onward,
    which is the one promise every broker can keep. ``"beginning"`` asks for the
    history the broker still holds, and an adapter backed by a broker without a
    durable log must refuse it rather than quietly starting from now.

    ``MAX_ATTEMPTS``, when set, caps the deliveries of one event to a component before
    the adapter parks it on the context's dead-letter topic. Unset, a failing event is
    delivered again without end.

    ``REPORT_RECEIVED_EVENTS``, when ``"1"``, has the adapter publish a ``log.EventReceived``
    for each event received by the component, for a tool such as the event dashboard. Unset,
    empty or ``"0"``, nothing is reported.
    """
    max_attempts = os.environ.get("MAX_ATTEMPTS")
    report_received = _report_received()
    async with KafkaEventBroker(
        os.environ["KAFKA_BOOTSTRAP_SERVERS"],
        client_name=client_name,
        start=start,
        max_attempts=int(max_attempts) if max_attempts else None,
        report_received=report_received,
    ) as broker:
        yield broker


def _report_received() -> bool:
    value = os.environ.get(reports.SETTING, "")
    if value not in ("", "0", "1"):
        raise ValueError(f'{reports.SETTING} must be "1", "0" or empty, not {value!r}')
    return value == "1"


@asynccontextmanager
async def state_store(client_name: str) -> AsyncIterator[StateStore]:
    """Open the configured state store for one component, and close it on the way out.

    The database's address, the table holding the component's states, and the table's
    schema are deployment facts, read from ``STATE_STORE_URL``, ``STATE_STORE_TABLE``, and
    ``STATE_STORE_SCHEMA``. Without a schema named, the tables are in ``public``.
    """
    async with PostgresStateStore(
        os.environ["STATE_STORE_URL"],
        os.environ["STATE_STORE_TABLE"],
        client_name=client_name,
        schema=os.environ.get("STATE_STORE_SCHEMA", "public"),
    ) as store:
        yield store


def _schema() -> str:
    return os.environ.get("STATE_STORE_SCHEMA", "public")


@asynccontextmanager
async def journal(client_name: str, created_table: str | None = None) -> AsyncIterator[Journal]:
    """Open the journal of a component that writes its state, with the stores written through it.

    It carries the component's state store, on ``STATE_STORE_TABLE``, as ``state_store``,
    and, where ``created_table`` is named, the store of the states created with the
    aggregate as ``created_store``: one activation's writes to both are one transaction.
    """
    opened = PostgresJournal(os.environ["STATE_STORE_URL"], client_name=client_name, schema=_schema())  # fmt: skip
    async with AsyncExitStack() as stores:
        await stores.enter_async_context(opened)
        opened.state_store = await stores.enter_async_context(
            PostgresStateStore(table=os.environ["STATE_STORE_TABLE"], journal=opened)
        )
        if created_table is not None:
            opened.created_store = await stores.enter_async_context(
                PostgresStateStore(table=created_table, journal=opened)
            )
        yield opened


@asynccontextmanager
async def state_view(client_name: str, table: str | None = None) -> AsyncIterator[StateView]:
    """Open a read-only view of committed states: ``STATE_STORE_TABLE``, or the table named."""
    async with PostgresStateView(
        os.environ["STATE_STORE_URL"],
        table or os.environ["STATE_STORE_TABLE"],
        client_name=client_name,
        schema=_schema(),
    ) as view:
        yield view
