"""The stand-in Planner of Booking's tests and evaluation: a code agent attached through the
library, as the Planner is, so every answer carries the envelope given by the activator, and no
answer is written by hand.

A stand-in answers a plan request with the alternatives expected under the request's key,
compared whole with the keys rendered by the library for the trip and the items expected; a key
not expected raises. It echoes the request's `subject` at the component, as the Planner's own
wiring does. Its delivery is stepped, in one of two modes:

- immediate: each request is answered in the `settled()` of the publish causing it, in the order
  published;
- held: each request is kept until the driver answers it, by its key or its event id, so a test
  chooses which answer arrives, when, and in what order, and may leave a request unanswered.

The answer to a request is the one plan naming the request's id in its `causationid`, under the
id derived by the library, the same on a rerun.

The module is in `evals`, a directory on the path of the evaluation's runner and of the tests
(`pythonpath`).
"""

import asyncio
from collections.abc import Callable, Mapping, Sequence
from contextlib import asynccontextmanager

from agentic_eda import eda
from agentic_eda.activator import Activator
from agentic_eda.broker import PARTITION_KEY, EventHandler, WireEvent
from agentic_eda.contracts import render_key
from agentic_eda.memory_broker import InMemoryBroker
from travel_agency.event_types import PLAN_PROPOSED
from travel_agency.events.planning import Alternative, PlanProposed, PlanRequested

SOURCE = "PlannerAgent"  # the Planner's client name, as its image names it
ECHO = eda.echo("subject")  # the Planner's echo at the component, as in its `wiring.py`
UNAVAILABLE = "nothing was found"  # planning's reason for an item found with nothing


def expected[T](trip_id: int, found: Mapping[int, T]) -> Callable[[PlanRequested], T]:
    """A function giving a request its value: the one given for its item, held under the key
    rendered for the trip and that item, and found by the request's key, whole. A key not
    expected raises."""
    keyed = {render_key((trip_id, item)): value for item, value in found.items()}

    def under_its_key(request: PlanRequested) -> T:
        key = request.attributes_.partitionkey
        if key not in keyed:
            raise LookupError(f"no plan is expected for a request under the key {key!r}")
        return keyed[key]

    return under_its_key


class SteppedDelivery:
    """The in-memory broker as the stand-in's activator sees it, and no other component.

    It publishes to the broker, and its subscriptions are the broker's, held or not: the
    broker's own loop delivers, so this one runs no loop. A stand-in stopped receives nothing
    more."""

    def __init__(self, broker: InMemoryBroker, *, held: bool) -> None:
        self.broker, self.held = broker, held
        self.kept: list[WireEvent] = []  # the requests held, in the order delivered
        self.open = False
        self._handler: EventHandler | None = None

    async def publish(self, event_type, source, data, id=None, attributes=None) -> WireEvent:
        return await self.broker.publish(event_type, source, data, id=id, attributes=attributes)

    async def subscribe(self, event_type: str, handler: EventHandler) -> None:
        self._handler = handler
        await self.broker.subscribe(event_type, self._delivered)

    async def _delivered(self, event: WireEvent) -> None:
        if not self.open:
            return
        if self.held:
            self.kept.append(event)
        else:
            await self._handler(event)

    async def run(self) -> None:
        """Wait until the activator stops: the broker's own loop delivers."""
        await asyncio.Event().wait()

    async def deliver(self, event: WireEvent) -> None:
        """Deliver one request held, then settle everything caused by it."""
        self.kept.remove(event)
        await self._handler(event)
        await self.broker.settled()


class Planner:
    """A stand-in for the Planner, answering each request with the alternatives given by
    `alternatives` for it, or with planning's reason where there are none."""

    def __init__(
        self,
        broker: InMemoryBroker,
        alternatives: Callable[[PlanRequested], Sequence[Alternative]],
        *,
        held: bool = False,
    ) -> None:
        self.alternatives = alternatives
        self.delivery = SteppedDelivery(broker, held=held)
        self.answered: list[str] = []  # the requests answered, by event id, in order
        self.activator = Activator(
            self.plan,
            consumes=eda.consumes(PlanRequested),
            produces=eda.produces(PlanProposed),
            source=SOURCE,
            echo=ECHO,
        )

    async def plan(self, request: PlanRequested) -> PlanProposed:
        """The agent: the request's own fields copied as the Planner copies them, and the
        alternatives expected under its key."""
        found = list(self.alternatives(request))
        self.answered.append(request.attributes_.id)
        return PlanProposed(
            trip_id=request.trip_id,
            item=request.item,
            request_id=request.request_id,
            alternatives=found,
            unavailable_reason=None if found else UNAVAILABLE,
        )

    @asynccontextmanager
    async def running(self):
        """The stand-in attached, connected to its stepped delivery under its client name."""
        self.delivery.open = True
        try:
            async with self.activator.running():
                yield self
        finally:
            self.delivery.open = False

    async def answer(self, *, key: str | None = None, id: str | None = None) -> WireEvent:
        """In the held mode, answer the one request held under a key or an event id, and
        settle everything caused by the answer: the answer."""
        if (key is None) == (id is None):
            raise TypeError("name the request to answer by its key or by its event id")
        named = [
            event
            for event in self.delivery.kept
            if (event.id == id if id is not None else getattr(event, PARTITION_KEY) == key)
        ]
        if len(named) != 1:
            raise LookupError(f"{len(named)} requests held under {key or id}: no request kept to answer")  # fmt: skip
        (event,) = named
        await self.delivery.deliver(event)
        return answer_to(self.delivery.broker, event.id)


def answer_to(broker: InMemoryBroker, request_id: str) -> WireEvent:
    """The answer to a request: the one plan of the broker naming the request's event id in its
    `causationid`, an event delivered again being the same plan. None, or two, raise."""
    found = {
        event.id: event
        for event in broker.published
        if event.type == PLAN_PROPOSED and getattr(event, "causationid", None) == request_id
    }
    if not found:
        raise LookupError(f"no plan answers the request {request_id}")
    if len(found) > 1:
        raise LookupError(f"{len(found)} plans answer the request {request_id}")
    (answer,) = found.values()
    return answer


async def delivered_again(broker: InMemoryBroker, event: WireEvent) -> None:
    """The broker delivering an event once more, whole, as a broker redelivers one after a
    consumer's crash."""
    attributes = event.model_dump(exclude={"specversion", "id", "type", "source", "data"})
    attributes = {name: value for name, value in attributes.items() if value is not None}
    await broker.publish(event.type, event.source, event.data, id=event.id, attributes=attributes)
