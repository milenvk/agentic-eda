"""Receive reports: one event for each event received by a component, for a tool to read.

A broker shows what was published, and nothing of who received it. With
``REPORT_RECEIVED_EVENTS`` set, an adapter publishes a ``log.EventReceived`` for each
event handed to its handlers: the event as received, with the receiver and its replica.
It holds nothing of the broker, so a report reads the same on any broker. A tool such
as the event dashboard reads them on the ``log`` topic.

A report is best effort. It is queued and never awaited, because a consumer waiting on
its own report would be slower, and one failing on it would fail an event with nothing
wrong. A lost report is a missing line in a tool, with a warning in the component's log.
"""

import asyncio
import logging
import socket
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from functools import partial

from .broker import PARTITION_KEY, WireEvent

log = logging.getLogger("EventBroker")

# How an adapter hands over one event without awaiting its delivery. It returns the
# pending delivery where its broker gives one, and None where it gives none.
SendUnawaited = Callable[[WireEvent], Awaitable[asyncio.Future | None]]

# The deployment setting: "1" turns reporting on, and unset, empty or "0" leaves it off.
SETTING = "REPORT_RECEIVED_EVENTS"

# The library's own event type. Its context, ``log``, is a technical namespace like
# ``system``, owned by the library and by no application.
EVENT_RECEIVED = "log.EventReceived"


def is_reported(event: WireEvent) -> bool:
    """Whether receiving the event is reported: never for an event of the ``log`` context.

    A report about a report says nothing new, and each one would call for another.
    """
    context, _, _ = event.type.partition(".")
    return context != "log"


def received(event: WireEvent, receiver: str, replica: str) -> WireEvent:
    """The report of one received event, with the envelope of any effect of that event.

    Its ``causationid`` is the received event's id, and its ``correlationid`` is the
    received event's own, or the received event's id where it has none: the activator's
    rule. It keeps the received event's ``partitionkey``, so the reports of one key keep
    their order on the ``log`` topic. Its own id is generated. Its data holds the event as
    received, less the ``identitytoken``: a credential stays out of a report, as it stays
    out of a model's context.
    """
    attributes = {
        "correlationid": str(getattr(event, "correlationid", event.id)),
        "causationid": event.id,
    }
    partitionkey = getattr(event, PARTITION_KEY, None)
    if partitionkey is not None:
        attributes[PARTITION_KEY] = partitionkey
    return WireEvent(
        id=str(uuid.uuid4()),
        type=EVENT_RECEIVED,
        source=receiver,
        time=datetime.now(timezone.utc),
        datacontenttype="application/json",
        data={
            "event": event.model_dump(mode="json", exclude_none=True, exclude={"identitytoken"}),
            "receiver": receiver,
            "replica": replica,
        },
        **attributes,
    )


async def report(event: WireEvent, receiver: str, send: SendUnawaited) -> None:
    """Report the event as received by ``receiver``: best effort, its delivery never awaited.

    Every adapter makes this one call, right before its handlers, with its own way of
    handing an event over unawaited. A report must neither slow the consumer nor fail an
    event with nothing wrong, so a failure to build, hand over or deliver it is one
    warning, and the handlers run as without a report.
    """
    if not is_reported(event):
        return
    try:
        delivery = await send(received(event, receiver, socket.gethostname()))
    except Exception as error:
        log.warning("%s could not report receiving event %s: %r", receiver, event.id, error)
        return
    if delivery is not None:
        delivery.add_done_callback(partial(_delivered, receiver, event.id))


def _delivered(receiver: str, event_id: str, delivery: asyncio.Future) -> None:
    """Warn of a report lost on delivery; reading its exception also marks it as seen."""
    if delivery.cancelled():
        return
    error = delivery.exception()
    if error is not None:
        log.warning("%s could not report receiving event %s: %r", receiver, event_id, error)
