"""Entries: each event as the page shows it, from the ``WireEvent`` alone, in a bounded history.

An entry is a JSON object of one of two kinds. A published entry holds an event of a shown
context, as published. A received entry holds a ``log.EventReceived``: the event as one
receiver got it, with the receiver, its replica, and the report's own id and time. Neither
kind holds an ``identitytoken``, since a credential is not shown on the page.

Every entry has a time, ``at``, set when it is built: the published event's ``time``, or the
report's ``time`` for a received entry, and the server's clock where that time is missing.
The history is kept in the order of ``at``, since a replay reads each topic on its own and
arrival order is then no time order.
"""

import bisect
import logging
import math
from collections.abc import Callable, Collection
from datetime import datetime, timezone

from agentic_eda import reports
from agentic_eda.broker import EventHandler, WireEvent
from agentic_eda.envelope import IDENTITY_TOKEN

log = logging.getLogger("EventDashboard")

# The bound on the history when DASHBOARD_HISTORY is unset.
DEFAULT_HISTORY = 5000


class MalformedReport(ValueError):
    """A ``log.EventReceived`` lacking a field read here, or holding a value of the wrong kind."""


def context_of(event_type: str) -> str:
    return event_type.partition(".")[0]


Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def instant(time: datetime | None, clock: Clock = utc_now) -> str:
    """An entry's ``at``: the time given, or the clock's where none is, in ISO 8601 UTC.

    Every ``at`` has one form, ``YYYY-MM-DDTHH:MM:SS.ffffffZ``, so the page reads each one
    alike. A time with no offset is taken as UTC.
    """
    chosen = time if isinstance(time, datetime) else clock()
    if chosen.tzinfo is None:
        chosen = chosen.replace(tzinfo=timezone.utc)
    return chosen.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def published(event: WireEvent, clock: Clock = utc_now) -> dict:
    """The published entry of an event, less its step. Its ``at`` is the event's ``time``."""
    return {
        "at": instant(event.time, clock),
        "kind": "published",
        "event": event.model_dump(mode="json", exclude_none=True, exclude={IDENTITY_TOKEN}),
    }


def received(report: WireEvent, clock: Clock = utc_now) -> dict:
    """The received entry of a ``log.EventReceived``, less its step.

    Its ``at`` is the report's ``time``. Raises ``MalformedReport`` where a field is missing or
    of the wrong kind. A report with no ``time`` is malformed, so in practice the clock
    stands in for a missing time on a published entry only.
    """
    causationid = getattr(report, "causationid", None)
    event = report.data.get("event")
    receiver = report.data.get("receiver")
    replica = report.data.get("replica")
    if not isinstance(causationid, str):
        raise MalformedReport("its causationid is missing or not a string")
    if not isinstance(event, dict):
        raise MalformedReport("its data.event is missing or not an object")
    if not isinstance(receiver, str):
        raise MalformedReport("its data.receiver is missing or not a string")
    if not isinstance(replica, str):
        raise MalformedReport("its data.replica is missing or not a string")
    if not isinstance(report.time, datetime):
        raise MalformedReport("its time is missing")
    envelope = report.model_dump(mode="json", include={"id", "time"})
    return {
        "at": instant(report.time, clock),
        "kind": "received",
        "event": {name: value for name, value in event.items() if name != IDENTITY_TOKEN},
        "causationid": causationid,
        "receiver": receiver,
        "replica": replica,
        "report": {"id": envelope["id"], "time": envelope["time"]},
    }


def finite(value: object) -> object:
    """The value with every ``NaN``, ``Infinity`` and ``-Infinity`` in it replaced by None.

    An entry then always encodes as valid JSON, on the stream and on ``/history`` alike.
    """
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {name: finite(item) for name, item in value.items()}
    if isinstance(value, list | tuple):
        return [finite(item) for item in value]
    return value


def entry_of(event: WireEvent, contexts: Collection[str], clock: Clock = utc_now) -> dict | None:
    """The entry of one delivered event, less its step, or None for an event not shown.

    A ``log.EventReceived`` is a received entry, and an event of any other ``log`` type is
    passed by. An event of a shown context is a published entry. The clock is read for an
    entry's ``at`` where its time is missing.
    """
    context = context_of(event.type)
    if context == "log":
        return finite(received(event, clock)) if event.type == reports.EVENT_RECEIVED else None
    if context in contexts:
        return finite(published(event, clock))
    return None


class History:
    """The entries kept since the process started, numbered, in the order of their time, bounded.

    The entries are held in ``(at, step)`` order. A step is the entry's arrival number: from 1
    in each process, in the order of the calls to ``add``, and given to a kept entry alone, so
    the steps sent are 1 to N with no gap. When the history is full, the entry with the
    oldest ``at`` is dropped, and a new entry older than every entry of a full history is
    neither kept nor numbered. Each listener is called with every kept entry, right after it
    is kept.
    """

    def __init__(self, bound: int = DEFAULT_HISTORY) -> None:
        if bound < 1:
            raise ValueError(f"a history holds at least one entry, not {bound}")
        self.bound = bound
        self._entries: list[dict] = []
        self._keys: list[tuple[datetime, int]] = []
        self._last_step = 0
        self._listeners: list[Callable[[dict], None]] = []

    def add(self, entry: dict) -> dict | None:
        """Keep an entry at its place in time, and return it numbered, or None where it is too
        old for a full history."""
        key = (datetime.fromisoformat(entry["at"]), self._last_step + 1)
        if len(self._entries) >= self.bound and key < self._keys[0]:
            return None
        self._last_step += 1
        numbered = {"step": self._last_step, **entry}
        place = bisect.bisect_right(self._keys, key)
        self._keys.insert(place, key)
        self._entries.insert(place, numbered)
        if len(self._entries) > self.bound:
            del self._keys[0]
            del self._entries[0]
        for listener in list(self._listeners):
            listener(numbered)
        return numbered

    def entries(self) -> list[dict]:
        """The entries in ``(at, step)`` order."""
        return list(self._entries)

    def listen(self, listener: Callable[[dict], None]) -> None:
        self._listeners.append(listener)


def handler(contexts: Collection[str], history: History) -> EventHandler:
    """The dashboard's one handler: it builds an entry, keeps it, and returns.

    It never raises, since a raising handler would have the event delivered again after a
    pause. A malformed report is skipped with one WARNING naming its id.
    """

    async def handle(event: WireEvent) -> None:
        try:
            entry = entry_of(event, contexts)
        except MalformedReport as malformed:
            log.warning("skipped the malformed report %s: %s", event.id, malformed)
            return
        except Exception:
            log.exception("skipped event %s, which could not be made an entry", event.id)
            return
        if entry is None:
            return
        try:
            history.add(entry)
        except Exception:
            log.exception("could not keep the entry of event %s", event.id)

    return handle
