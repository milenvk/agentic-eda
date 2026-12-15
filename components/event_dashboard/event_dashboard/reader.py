"""Reading the events: one connection to the ``EventBroker`` port, as any component opens one.

The dashboard opens the broker at the beginning under a client name generated at each start,
so each start is a new consumer and reads again the history held by the broker. It subscribes
to each shown context and to ``log``, for the receive reports, and it publishes nothing. The
delivery loop runs inside ``agentic_eda.delivery.delivering``, so a loop ending for any
reason other than the server's shutdown ends the process.
"""

import os
import re
import secrets
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass

from agentic_eda import connect, reports
from agentic_eda.broker import EventBroker, EventBrokerConnection, EventHandler
from agentic_eda.delivery import delivering

from .entries import DEFAULT_HISTORY

CONTEXTS = "DASHBOARD_CONTEXTS"
HISTORY = "DASHBOARD_HISTORY"

CLIENT_PREFIX = "EventDashboard-"

OpenBroker = Callable[..., AbstractAsyncContextManager[EventBrokerConnection]]


class SettingError(ValueError):
    """A setting refused at start. The message names the setting."""


@dataclass(frozen=True)
class Settings:
    contexts: tuple[str, ...]
    history: int = DEFAULT_HISTORY


def read_settings(environ: Mapping[str, str] = os.environ) -> Settings:
    """The dashboard's settings, or a ``SettingError`` naming the refused one.

    ``REPORT_RECEIVED_EVENTS`` is refused too: the dashboard is not drawn, and adds nothing
    to ``log``.
    """
    if environ.get(reports.SETTING, "").strip():
        raise SettingError(
            f"{reports.SETTING} is set on the dashboard: leave it unset, since the dashboard "
            "is not drawn and adds nothing to log"
        )
    return Settings(contexts=_contexts(environ.get(CONTEXTS)), history=_history(environ.get(HISTORY)))  # fmt: skip


def _contexts(value: str | None) -> tuple[str, ...]:
    if value is None:
        raise SettingError(f"{CONTEXTS} is unset: name the contexts to show, such as planning,booking")  # fmt: skip
    names: list[str] = []
    for name in (part.strip() for part in value.split(",")):
        if name and name not in names:
            names.append(name)
    if not names:
        raise SettingError(f"{CONTEXTS} names no context: name the contexts to show, such as planning,booking")  # fmt: skip
    if "log" in names:
        raise SettingError(
            f"{CONTEXTS} names log, the context of the receive reports: the dashboard would "
            "take the reports for published events"
        )
    return tuple(names)


def _history(value: str | None) -> int:
    if value is None or not value.strip():
        return DEFAULT_HISTORY
    if not re.fullmatch(r"[0-9]+", value.strip()) or int(value) < 1:
        raise SettingError(f"{HISTORY} must be a positive integer, not {value!r}")
    return int(value)


def client_name() -> str:
    """A client name generated at each start: ``EventDashboard-`` and eight hexadecimal digits.

    A new name has no position on the broker, so every start reads from the beginning. A
    fixed name would resume from the previous run's position, and a new process, with an
    empty history, would hold only the events published after that position.
    """
    return CLIENT_PREFIX + secrets.token_hex(4)


def subscriptions(contexts: tuple[str, ...]) -> list[str]:
    """Each shown context by its prefix, for the published events, and ``log``, for the reports."""
    return [f"{context}.*" for context in contexts] + ["log.*"]


async def subscribe(broker: EventBroker, contexts: tuple[str, ...], handle: EventHandler) -> None:
    for subscription in subscriptions(contexts):
        await broker.subscribe(subscription, handle)


@asynccontextmanager
async def reading(
    settings: Settings, handle: EventHandler, open_broker: OpenBroker = connect.event_broker
) -> AsyncIterator[None]:
    """Open the broker at the beginning, subscribe, and deliver for as long as the block runs."""
    async with open_broker(client_name(), start="beginning") as broker:
        await subscribe(broker, settings.contexts, handle)
        async with delivering(broker):
            yield
