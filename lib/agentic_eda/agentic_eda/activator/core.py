"""The agent activator: it carries events across the boundary, and the agent never learns how.

One activation is one inbound event handed to the agent. The activator validates the
event's data into the class the agent declared, invokes the agent through its
framework's adapter, reduces what comes back to the classes the agent may answer with,
and publishes each with its envelope. Every outbound event passes through ``_publish``,
so the outbound boundary is one function.

For an agent that declared its state, the activator also keeps that state: before the
activation it asks the store whether the event was already handled, loads the state the
event's key names (or creates one for an event that starts a new state), and hands it to
the agent through the activation; after the activation it commits the state with the
version it loaded and the event's id, then publishes, then acknowledges. An activation that
answered nothing, or with a class the agent did not declare, fails before the commit, so
its redelivery runs the agent again; and once the commit is made, the publish follows even
if the activation is cancelled meanwhile, so the state and the facts it records never part.

A commit the store refuses as stale means that another activation of the same state
committed first. The activator then loads the state again and runs the activation again at
once, on the committed state, a bounded number of times before it hands the refusal to the
adapter like any other failure of a port.

Every fact leaves under an id derived from the inbound event, so an activation run again
states the same facts under the same ids. An event that can never be handled, malformed or
about a state missing from the store, is raised as a ``PoisonPill`` for the adapter to park
or acknowledge, and a failure of a port call as a ``PortFailure``, which an adapter capping
the attempts does not count: the event is sound.
"""

import asyncio
import json
import logging
import os
from contextlib import AsyncExitStack, asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from pydantic import BaseModel, ValidationError

from .. import connect
from ..broker import PARTITION_KEY, EventBroker, PoisonPill, PortFailure, WireEvent
from ..contracts import EventContract, Nothing, binding_of
from ..delivery import delivering
from ..envelope import ContextAttributes
from ..publishing import derived_id, publish_fact
from ..state import StaleVersion, StateStore
from .adapters import adapter_for
from .declarations import Consumes, State, produced_classes

log = logging.getLogger("Activator")

# How many times an activation is run again at once after the store refused its commit.
# Each refusal means another event of the same state committed first, and a state has few
# events, so conflicts end by themselves; a store refusing every commit must not turn into
# a loop of model calls without a pause.
RERUNS_AFTER_A_REFUSED_COMMIT = 3


class NoAnswer(RuntimeError):
    """An activation that had to answer published nothing. Raising redelivers the event."""


class RejectedAnswer(ValueError):
    """What the agent answered with is not one of the classes it declared."""


@dataclass
class Activation:
    """One inbound event under activation: what the agent's code may read and answer.

    ``request`` is the event as the class the agent declared, ``state`` the business state
    the activator loaded for an agent with a ``state`` declaration, and ``answer`` is how
    code that cannot return, such as an LLM's tool, hands the activator its one event.
    """

    event: WireEvent
    request: EventContract
    activator: "Activator"
    state: BaseModel | None = None
    published: list[WireEvent] = field(default_factory=list)
    answered: EventContract | None = None
    state_id: int | None = None
    version: int | None = None

    def answer(self, fact: EventContract) -> None:
        """Hand the activator the activation's one event, to publish once the state is committed."""
        if self.answered is not None:
            raise RuntimeError(
                f"the activation already answered with {type(self.answered).__name__}"
            )
        self.answered = fact


# Set before the agent is invoked. asyncio carries it into every task a framework spawns
# and into a worker thread, so anything running inside finds its activation.
_ACTIVATION: ContextVar[Activation | None] = ContextVar("activation", default=None)


def activation() -> Activation:
    """The running activation, from anywhere inside the agent: its code, a tool, a prompt."""
    running = _ACTIVATION.get()
    if running is None:
        raise RuntimeError("there is no activation running")
    return running


async def publish(fact: EventContract) -> WireEvent:
    """State a fact from inside an activation: the code twin of a publish tool.

    For an agent that must commit one fact before it goes on to the next. It is the
    same path a returned answer takes, so the class is one the agent declared.
    """
    running = _ACTIVATION.get()
    if running is None:
        raise RuntimeError("publish is only available inside an activation")
    activator = running.activator
    return await activator._publish(activator._outbound(fact), running)


class Activator:
    def __init__(
        self,
        agent,
        *,
        consumes: Consumes,
        produces,
        source: str | None,
        state: State | None = None,
        adapter=None,
    ):
        if not isinstance(consumes, Consumes):
            raise TypeError("pass what eda.consumes(...) returned as `consumes`")
        if state is not None and not isinstance(state, State):
            raise TypeError("pass what eda.state(...) returned as `state`")
        self.source = source or os.environ.get("COMPONENT_NAME")
        if not self.source:
            raise RuntimeError("name the component: pass `source` or set COMPONENT_NAME")
        self._agent = agent
        self._consumes = consumes
        self._consumed = consumes.by_type()
        self._answer_schema = produces
        self._produced = produced_classes(produces)
        self._state = state
        if state is not None:
            _require_every_event_to_name_its_state(consumes, state)
        self._adapter = adapter or adapter_for(agent)
        self._adapter.check(agent, self._produced)
        self._broker: EventBroker | None = None
        self._store: StateStore | None = None

    @asynccontextmanager
    async def running(self):
        """Open the broker and, for an agent with state, the store; deliver until closed."""
        async with AsyncExitStack() as opened:
            self._broker = await opened.enter_async_context(connect.event_broker(self.source))
            if self._state is not None:
                self._store = await opened.enter_async_context(connect.state_store(self.source))
            for event_type in self._consumed:
                await self._broker.subscribe(event_type, self.activate)
            async with delivering(self._broker):
                yield self

    async def activate(self, event: WireEvent) -> None:
        """One activation: returning acknowledges the event, raising redelivers it.

        A ``PoisonPill`` is the exception: the event can never be handled, and the adapter
        parks or acknowledges it instead of delivering it again.

        A commit refused as stale is not raised at once. Another activation of the same
        state committed first, so this one is run again on the committed state, in the same
        lane, and only the last refusal reaches the adapter.
        """
        request = self._validated(event)
        if request is None:
            raise PoisonPill(f"{event.type} {event.id} never validates")
        for rerun in range(RERUNS_AFTER_A_REFUSED_COMMIT + 1):
            try:
                return await self._activate_once(event, request)
            except StaleVersion as refused:
                if rerun == RERUNS_AFTER_A_REFUSED_COMMIT:
                    raise
                log.warning(
                    "%s: the commit for %s %s was refused (%s); the activation runs again "
                    "on the committed state, rerun %d of %d",
                    self.source, event.type, event.id, refused, rerun + 1, RERUNS_AFTER_A_REFUSED_COMMIT,
                )  # fmt: skip

    async def _activate_once(self, event: WireEvent, request: EventContract) -> None:
        """One run of the activation: load, invoke, check the answer, commit, publish."""
        # A new activation for every run: a run after a refused commit starts from the
        # committed state and from no staged answer, and states its facts under the same ids.
        activation = Activation(event=event, request=request, activator=self)
        if self._state is not None and not await self._load(activation):
            return  # acknowledged: already handled
        token = _ACTIVATION.set(activation)
        try:
            result = await self._adapter.invoke(self._agent, request, self._thread_id(activation))
            # A pure consumer answers nothing by design; everything else is checked first, so
            # an activation that cannot be completed commits no state and records no event id.
            facts = self._facts(result, activation) if self._produced else []
            # A shutdown between the commit and the publish would leave the state advanced
            # and the fact unsaid, with the redelivery skipped as handled: so once the commit
            # starts, the step runs to its end, and the cancellation waits.
            await _to_the_end(self._commit_and_publish(facts, activation))
        finally:
            _ACTIVATION.reset(token)

    async def _commit_and_publish(self, facts: list[EventContract], activation: Activation) -> None:
        await self._commit(activation)
        for fact in facts:
            if isinstance(fact, Nothing):
                log.info("%s answered nothing to %s: %s", self.source, activation.event.id, fact.reason)  # fmt: skip
            else:
                await self._publish(fact, activation)

    def _facts(self, result, activation: Activation) -> list[EventContract]:
        """What the activation answered, as it may leave: checked before anything is committed."""
        answer = activation.answered
        if answer is None:
            answer = self._adapter.extract_answer(result, self._produced)
        facts = [
            fact if isinstance(fact, Nothing) else self._outbound(fact)
            for fact in self._reduce(answer)
        ]
        if not facts and not activation.published:
            event = activation.event
            raise NoAnswer(
                f"{self.source} answered nothing to {event.type} {event.id}; "
                f"an agent that may have nothing to say declares Nothing and says so"
            )
        return facts

    def _validated(self, event: WireEvent) -> EventContract | None:
        cls = self._consumed[event.type]
        attributes = ContextAttributes(**event.model_dump(exclude={"data", "identitytoken"}))
        try:
            return cls.model_validate({**event.data, "attributes_": attributes})
        except ValidationError as error:
            log.warning("%s rejected %s %s:\n%s", self.source, event.type, event.id, error)
            return None

    async def _load(self, activation: Activation) -> bool:
        """Find or create the event's state and put it on the activation; False means handled."""
        declared, event = self._state, activation.event
        if isinstance(activation.request, declared.created_by):
            # An event about no state yet, such as a request: it starts one, and a
            # redelivery of it finds the one it started.
            state_id = await _port("the state store", self._store.create(event.id))
        else:
            state_id = int(getattr(activation.request, declared.key))
        if not declared.read_only and await _port("the state store", self._store.handled(state_id, event.id)):  # fmt: skip
            log.info("%s already handled %s for %s %s", self.source, event.id, declared.key, state_id)
            return False
        loaded = await _port("the state store", self._store.load(state_id))
        if loaded is None:
            # Nothing creates it later, so the event would fail the same way every time.
            raise PoisonPill(f"{self.source} has no {declared.cls.__name__} {state_id} for {event.type} {event.id}")  # fmt: skip
        document, activation.version = loaded
        # The row's id is the state's id, on a new state and a loaded one alike.
        activation.state = declared.cls.model_validate({**document, declared.key: state_id})
        activation.state_id = state_id
        return True

    async def _commit(self, activation: Activation) -> None:
        if self._state is None or self._state.read_only:
            return
        await _port(
            "the state store",
            self._store.commit(
                activation.state_id,
                activation.state.model_dump(mode="json"),
                activation.version,
                activation.event.id,
            ),
        )

    def _thread_id(self, activation: Activation) -> str:
        # The state's id where there is one, else the key, so everything about one trip
        # shares a thread; an event without either gets a thread of its own.
        if activation.state_id is not None:
            return str(activation.state_id)
        event = activation.event
        return str(getattr(event, PARTITION_KEY, None) or event.id)

    def _reduce(self, answer) -> list[EventContract]:
        """Turn what the agent answered into instances of the classes it declared."""
        if answer is None:
            # Code cannot drift the way a model can, so where code answers, no answer is
            # Nothing, if the agent declared that it may have nothing to say.
            if self._adapter.code_answers and Nothing in self._produced:
                return [Nothing(reason="the agent returned no answer")]
            return []
        if isinstance(answer, (list, tuple)):
            return [fact for item in answer for fact in self._reduce(item)]
        if isinstance(answer, str):
            try:
                answer = json.loads(answer)
            except json.JSONDecodeError as error:
                raise RejectedAnswer(f"the answer is not JSON: {answer[:200]!r}") from error
        if isinstance(answer, dict):
            answer = self._parsed(answer)
        if hasattr(type(answer), "__produces__"):
            answer = answer.fact  # the wrapper, unwrapped
        if not isinstance(answer, self._produced):
            raise RejectedAnswer(
                f"{type(answer).__name__} is not among what {self.source} declared it produces"
            )
        return [answer]

    def _parsed(self, answer: dict) -> EventContract:
        candidates = (self._answer_schema, *self._produced)
        errors = []
        for cls in candidates:
            try:
                return cls.model_validate(answer)
            except ValidationError as error:
                errors.append(f"{cls.__name__}: {error}")
        raise RejectedAnswer("the answer fits none of the declared classes:\n" + "\n".join(errors))

    def _outbound(self, fact) -> EventContract:
        """A fact as it may leave: one of the declared classes, validated again on the way out.

        A provider enforces a schema's shape and not its constraints, and an instance may
        have been built without validation.
        """
        if not isinstance(fact, self._produced) or isinstance(fact, Nothing):
            raise RejectedAnswer(
                f"{type(fact).__name__} is not among what {self.source} declared it produces"
            )
        return type(fact).model_validate(fact.model_dump(exclude={"attributes_"}))

    async def _publish(self, fact: EventContract, activation: Activation) -> WireEvent:
        """Publish one outbound fact with its envelope: the one path out of a component.

        The id is derived from the inbound event, the fact's type, and its place among the
        facts of that type this activation has stated, so a rerun states it under the same id.
        """
        inbound = activation.event
        event_type = binding_of(fact).type
        ordinal = sum(1 for earlier in activation.published if earlier.type == event_type)
        attributes = {
            "correlationid": str(getattr(inbound, "correlationid", inbound.id)),
            "causationid": inbound.id,
        }
        published = await _port(
            "the event broker",
            publish_fact(
                self._broker,
                self.source,
                fact,
                attributes,
                id=derived_id(self.source, inbound.id, event_type, ordinal),
            ),
        )
        activation.published.append(published)
        return published


def attach(
    app,
    agent,
    *,
    consumes: Consumes,
    produces,
    state: State | None = None,
    source: str | None = None,
    adapter=None,
):
    """Attach the activator to the app that hosts the agent: the developer's one line.

    The activator starts and stops with the app's lifespan, so attach to the app that is
    run. A sub-application mounted inside another has no lifespan of its own.
    """
    activator = Activator(
        agent, consumes=consumes, produces=produces, source=source, state=state, adapter=adapter
    )
    hosting = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(scope_app):
        async with hosting(scope_app) as hosted:
            async with activator.running():
                yield hosted

    app.router.lifespan_context = lifespan
    return activator


async def _port(name: str, call):
    """Await a port's call, raising what fails as a ``PortFailure``: the event is sound."""
    try:
        return await call
    except PortFailure:
        raise
    except Exception as error:
        raise PortFailure(f"{name} failed: {error!r}") from error


async def _to_the_end(step) -> None:
    """Run ``step`` to its end even if this task is cancelled meanwhile, then let the cancellation through."""
    running = asyncio.ensure_future(step)
    try:
        await asyncio.shield(running)
    except asyncio.CancelledError:
        if not running.done():
            await asyncio.shield(running)  # a second cancellation is let through at once
        raise


def _require_every_event_to_name_its_state(consumes: Consumes, state: State) -> None:
    """Checked at import: an agent with state consumes only events about that state."""
    strangers = [
        cls.__name__
        for cls in consumes.classes
        if cls not in state.created_by and state.key not in cls.model_fields
    ]
    if strangers:
        raise TypeError(
            f"{strangers} carry no {state.key!r} and do not create a {state.cls.__name__}: "
            f"name them in `created_by`, or give them the field"
        )
