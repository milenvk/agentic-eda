"""The EventBroker port — the only thing a component knows about the world outside itself."""

import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from typing import Protocol

from .envelope import ContextAttributes


class WireEvent(ContextAttributes):
    """A business fact as it travels: its context attributes plus its data.

    This is the shape a CloudEvent takes on the wire, so the record here and the
    JSON out there are one thing. Its data is a dict: a contract (``contracts.py``)
    is applied where the event is consumed, never by the broker.
    """

    data: dict


EventHandler = Callable[[WireEvent], Awaitable[None]]


class PortFailure(RuntimeError):
    """A port failed, not the event: a store or a broker unreachable, or a write it refused.

    An adapter delivers the event again and counts the attempt toward no cap, since nothing
    about the event is wrong. The activator raises every failure of its port calls under
    this class, and a store raises its own refusals as subclasses of it.
    """


class UnprocessableEvent(ValueError):
    """An event that can never be handled: it fails the same way on every delivery.

    Raised as this class where the event is well formed and names something missing, such as
    a state unknown to the store, and as ``InvalidEventFormat`` where the event itself is
    malformed. An adapter with a dead-letter topic parks the event there at once; one without
    acknowledges it, so that it never blocks the events behind it.
    """


class InvalidEventFormat(UnprocessableEvent):
    """A malformed event: its bytes, its envelope or its data cannot be read as declared."""


# The CloudEvents partitioning extension: the attribute an adapter orders by. Events
# sharing its value are delivered in publish order, one at a time, to one consumer.
# Producers set it, adapters read it, and neither spells the name twice.
PARTITION_KEY = "partitionkey"


class EventBroker(Protocol):
    """What a component may do: state a fact, and react to a kind of fact."""

    async def publish(
        self,
        event_type: str,
        source: str,
        data: dict,
        id: str | None = None,
        attributes: dict[str, str] | None = None,
    ) -> WireEvent:
        """Record that something happened.

        Returns the event as published, with whatever the caller left to the
        broker filled in: its id, the time, and the rest of the envelope.
        """
        ...

    async def subscribe(self, event_type: str, handler: EventHandler) -> None:
        """Call ``handler`` for every event of the given type.

        Returning from the handler acknowledges the event; raising delivers it again, with
        two exceptions: an ``UnprocessableEvent`` is parked or acknowledged, and a ``PortFailure``
        counts toward no cap on the attempts.
        """
        ...


class EventBrokerConnection(EventBroker, Protocol):
    """An open broker: everything above, plus the loop that delivers events.

    Agents and handlers depend on ``EventBroker``, because publishing and
    subscribing is all their business logic ever does. Only a component's entry
    point needs this wider surface, to hand control to the broker once its
    subscriptions are registered. ``connect.event_broker`` opens and closes it.
    """

    async def run(self) -> None:
        """Deliver subscribed events until cancelled."""
        ...


def filled(
    event_type: str,
    source: str,
    data: dict,
    id: str | None = None,
    attributes: dict[str, str] | None = None,
) -> WireEvent:
    """The event as published, from the arguments of ``publish``: one definition for every adapter.

    What the caller leaves unset is filled in: a generated id, the time now in UTC, and
    ``application/json`` as the content type. What the caller supplies is kept.
    """
    attributes = dict(attributes or {})
    attributes.setdefault("time", datetime.now(timezone.utc).isoformat())
    attributes.setdefault("datacontenttype", "application/json")
    return WireEvent(
        id=id or str(uuid.uuid4()), type=event_type, source=source, data=data, **attributes
    )


def handlers_for(subscriptions: dict[str, list[EventHandler]], event_type: str) -> list[EventHandler]:  # fmt: skip
    """The handlers an event of this type reaches: one definition for every adapter.

    A subscription names an event type exactly, or a whole context as ``"<context>.*"``,
    which is every type of that context, those added later included. Nothing else is a
    pattern. A handler subscribed both ways is called once, and handlers are called in the
    order they subscribed.
    """
    context, _, _ = event_type.partition(".")
    matched: list[EventHandler] = []
    for subscribed, handlers in subscriptions.items():
        if subscribed in (event_type, f"{context}.*"):
            matched.extend(handler for handler in handlers if handler not in matched)
    return matched
