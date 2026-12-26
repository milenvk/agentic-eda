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

An activation states its facts through one verb, ``answer``, called any number of times by
its code and by a model's tools alike, and they are published in the order handed over,
after the commit. It may also stage new states of a second class, declared beside its
state, and the activator creates them in the transaction committing the state: both, or
neither.

Each fact leaves with a ``subject`` and a ``partitionkey`` resolved apart: the source named
where it was handed (``answer(..., subject=, order_by=, echo=)``), else the one named at
the component (``attach(..., subject=, order_by=, echo=)``), else the default, the state's
id for the subject and the class's own fields for the key. The modifiers are checked by one
table at both levels, and the attributes are resolved before anything is committed, onto a
record travelling beside the fact.

A commit the store refuses as stale means that another activation of the same state
committed first. The activator then waits a short random time, loads the state again, and
runs the activation again on the committed state, a bounded number of times before it hands
the refusal to the adapter like any other failure of a port.

Every fact leaves under an id derived from the inbound event, so an activation run again
states the same facts under the same ids. An event that can never be handled is raised for the
adapter to park or acknowledge: as an ``UnprocessableEvent`` where its state is missing from
the store, and as its subclass ``InvalidEventFormat`` where it is malformed. A failure of a
port call is raised as a ``PortFailure``, not counted by an adapter capping the attempts: the
event is sound.
"""

import asyncio
import json
import logging
import os
import random
from collections import Counter
from collections.abc import Iterable
from contextlib import AsyncExitStack, asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from pydantic import BaseModel, ValidationError

from .. import connect
from ..broker import (
    PARTITION_KEY,
    EventBroker,
    InvalidEventFormat,
    PortFailure,
    UnprocessableEvent,
    WireEvent,
)
from ..contracts import EventContract, Nothing, binding_of, read_tolerantly, stated
from ..delivery import delivering
from ..envelope import IDENTITY_TOKEN, ContextAttributes, caused_by
from ..journal import Journal
from ..publishing import Modifiers, derived_id, echoed_key, modifiers, resolved, send
from ..state import StaleVersion, StateStore
from .adapters import adapter_for
from .declarations import Consumes, Created, InField, State, produced_classes

log = logging.getLogger("Activator")

# How many times an activation is run again after the store refused its commit, each run
# after a wait of its own. Each refusal means another event of the same state committed
# first, and a state has few events, so conflicts end by themselves; a store refusing every
# commit must not turn into a loop of model calls without end.
RERUNS_AFTER_A_REFUSED_COMMIT = 5

# The longest wait before a rerun, in seconds. The wait is random, so activations of one
# state refused together do not load the same version and collide again.
LONGEST_WAIT_BEFORE_A_RERUN = 0.1

# The random draw and the clock of that wait, by name, so a test can stand in for them.
_uniform = random.uniform
_sleep = asyncio.sleep


class NoAnswer(RuntimeError):
    """An activation that had to answer published nothing. Raising redelivers the event."""


class RejectedAnswer(ValueError):
    """What the agent answered with cannot be published: a class not declared, or modifiers
    refused by the table."""


@dataclass(frozen=True)
class Handed:
    """The modifiers handed with one call of ``answer`` or ``publish``, as handed: checked
    before the commit, by the same function as the component's."""

    subject: object = None
    order_by: object = None
    echo: object = None

    def named(self) -> list[str]:
        return [name for name, value in vars(self).items() if value is not None]


@dataclass(frozen=True)
class Answered:
    """A fact handed to ``answer``, with the modifiers of its call."""

    fact: object
    handed: Handed


@dataclass(frozen=True)
class Outbound:
    """A fact as it leaves: validated, with every attribute of its envelope resolved."""

    fact: EventContract
    attributes: dict[str, str]


@dataclass
class Activation:
    """One inbound event under activation: what the agent's code may read and answer.

    ``request`` is the event as the class the agent declared, and ``state`` the business
    state the activator loaded for an agent with a ``state`` declaration. ``answer`` hands
    the activator facts to publish, from the agent's code and from an LLM's tool alike, and
    ``create`` stages a new state of the class declared with ``eda.created``. ``answered``
    and ``staged`` hold what was handed over, in order: a created state is read here by the
    activation staging it, since a view shows committed states only.
    """

    event: WireEvent
    request: EventContract
    activator: "Activator"
    state: BaseModel | None = None
    published: list[WireEvent] = field(default_factory=list)
    answered: list[EventContract] = field(default_factory=list)
    staged: list[BaseModel] = field(default_factory=list)
    state_id: int | None = None
    version: int | None = None
    # Each fact of ``answered`` with the modifiers of its call, in the same order.
    answers: list[Answered] = field(default_factory=list, repr=False)

    def answer(self, *facts: EventContract, subject=None, order_by=None, echo=None) -> None:
        """Add facts to the activation's answer, to publish in the order handed over once the state is committed.

        Called any number of times, by code and by an operation's tool alike: nothing tells
        a fact of code from the event of a model's call but its place in that order. The
        modifiers apply to the facts of this call, winning over the component's: ``subject``
        a text, ``order_by`` the values of the key of a class whose order is stated at the
        publish, and ``echo`` what ``eda.echo(...)`` returns. They are checked before the
        commit, and a modifier handed with no fact is refused here, having nothing to apply to.
        """
        handed = Handed(subject=subject, order_by=order_by, echo=echo)
        if not facts:
            if handed.named():
                raise RejectedAnswer(f"{', '.join(handed.named())} handed with no fact to apply to")
            return
        self.answered.extend(facts)
        self.answers.extend(Answered(fact, handed) for fact in facts)

    def create(self, state: BaseModel) -> None:
        """Stage a new state of the class declared with ``eda.created``, to create at the commit.

        It is created under an id generated from the event's id and its place among the
        states staged here, so a rerun or a redelivery creates it once.
        """
        declared = self.activator._created
        if declared is None:
            held = self.activator._state.cls.__name__ if self.activator._state else "state"
            raise RuntimeError(f"{self.activator.source} declares no state created with its {held}")  # fmt: skip
        if not isinstance(state, declared.cls):
            raise TypeError(
                f"{type(state).__name__} is not {declared.cls.__name__}, the class of the "
                f"states created with the agent's state"
            )
        self.staged.append(state)

    def ids_of(self, facts: Iterable[EventContract]) -> list[str]:
        """The id of each of these facts on publication, the facts answered next, in this order.

        For code recording a fact's id in the state committed before the fact is published.
        The facts already published or answered by the activation come before them, and the
        activator publishes every fact under the id given here.
        """
        stated = [event.type for event in self.published]
        stated += [binding_of(fact).type for fact in self.answered if not isinstance(fact, Nothing)]
        return self._ids_after(stated, facts)

    def _ids_after(self, stated: list[str], facts: Iterable[EventContract]) -> list[str]:
        """The rule of every published id, written here alone.

        A fact's id is derived from the component's name, the activating event's id, the
        fact's type, and its place among the facts of that type stated by the activation:
        those of ``stated``, a list of types, and the facts before it here.
        """
        counts = Counter(stated)
        ids = []
        for fact in facts:
            event_type = binding_of(fact).type
            ids.append(derived_id(self.activator.source, self.event.id, event_type, counts[event_type]))  # fmt: skip
            counts[event_type] += 1
        return ids


# Set before the agent is invoked. asyncio carries it into every task a framework spawns
# and into a worker thread, so anything running inside finds its activation.
_ACTIVATION: ContextVar[Activation | None] = ContextVar("activation", default=None)


def activation() -> Activation:
    """The running activation, from anywhere inside the agent: its code, a tool, a prompt."""
    running = _ACTIVATION.get()
    if running is None:
        raise RuntimeError("there is no activation running")
    return running


async def publish(fact: EventContract, *, subject=None, order_by=None, echo=None) -> WireEvent:
    """State a fact from inside an activation: the code twin of a publish tool.

    For an agent that must commit one fact before it goes on to the next. It is the
    path of a returned answer, so the class is one declared by the agent, and the
    modifiers are those of ``answer``, resolved and checked by the same functions, here in
    the call: a refusal is raised in the agent's frame, and nothing is published.
    """
    running = _ACTIVATION.get()
    if running is None:
        raise RuntimeError("publish is only available inside an activation")
    activator = running.activator
    outbound = activator._outbound(fact, Handed(subject=subject, order_by=order_by, echo=echo), running)  # fmt: skip
    return await activator._publish(outbound, running)


class Activator:
    def __init__(
        self,
        agent,
        *,
        consumes: Consumes,
        produces,
        source: str | None,
        state: State | None = None,
        created: Created | None = None,
        adapter=None,
        subject: str | None = None,
        order_by: tuple | None = None,
        echo=None,
    ):
        if not isinstance(consumes, Consumes):
            raise TypeError("pass what eda.consumes(...) returned as `consumes`")
        if state is not None and not isinstance(state, State):
            raise TypeError("pass what eda.state(...) returned as `state`")
        if created is not None and not isinstance(created, Created):
            raise TypeError("pass what eda.created(...) returned as `created`")
        if created is not None and (state is None or state.read_only):
            raise TypeError("a created state is committed with the agent's state: declare a state written by the agent")  # fmt: skip
        self.source = source or os.environ.get("COMPONENT_NAME")
        if not self.source:
            raise RuntimeError("name the component: pass `source` or set COMPONENT_NAME")
        self._agent = agent
        self._consumes = consumes
        self._consumed = consumes.by_type()
        self._answer_schema = produces
        self._produced = produced_classes(produces)
        self._state = state
        self._created = created
        if state is not None:
            _require_every_event_to_name_its_state(consumes, state)
        self._modifiers = modifiers(subject=subject, order_by=order_by, echo=echo)
        _require_something_to_modify(self._modifiers, self._produced)
        self._adapter = adapter or adapter_for(agent)
        self._adapter.check(agent, self._produced)
        self._broker: EventBroker | None = None
        self._journal: Journal | None = None
        self._store: StateStore | None = None
        self._created_store: StateStore | None = None

    @asynccontextmanager
    async def running(self):
        """Open the broker and, for an agent with state, its store; deliver until closed.

        An agent writing its state opens the store through a journal, with the store of the
        states created with it, so one transaction commits both.
        """
        async with AsyncExitStack() as opened:
            self._broker = await opened.enter_async_context(connect.event_broker(self.source))
            if self._state is not None and not self._state.read_only:
                created_table = None if self._created is None else self._created.table
                self._journal = await opened.enter_async_context(connect.journal(self.source, created_table))  # fmt: skip
                self._store, self._created_store = self._journal.state_store, self._journal.created_store  # fmt: skip
            elif self._state is not None:
                self._store = await opened.enter_async_context(connect.state_store(self.source))
            for event_type in self._consumed:
                await self._broker.subscribe(event_type, self.activate)
            async with delivering(self._broker):
                yield self

    async def activate(self, event: WireEvent) -> None:
        """One activation: returning acknowledges the event, raising redelivers it.

        An ``UnprocessableEvent`` is the exception: the event can never be handled, and the
        adapter parks or acknowledges it instead of delivering it again.

        A commit refused as stale is not raised at once. Another activation of the same
        state committed first, so this one is run again on the committed state, in the same
        lane, after a random wait, and only the last refusal reaches the adapter.
        """
        request = self._validated(event)
        if request is None:
            raise InvalidEventFormat(f"{event.type} {event.id} never validates")
        if PARTITION_KEY in self._modifiers.echoed:
            echoed_key(event)  # known before the agent runs, so a cause with no key is parked now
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
                # The lane waits, and the event loop does not.
                await _sleep(_uniform(0, LONGEST_WAIT_BEFORE_A_RERUN))

    async def _activate_once(self, event: WireEvent, request: EventContract) -> None:
        """One run of the activation: load, invoke, check the answer, commit, publish."""
        # A new activation for every run: a run after a refused commit starts from the
        # committed state, with no staged answer and no staged state, and states its facts
        # under the same ids.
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

    async def _commit_and_publish(self, facts: list[Outbound | Nothing], activation: Activation) -> None:  # fmt: skip
        await self._commit(activation)
        for fact in facts:
            if isinstance(fact, Nothing):
                log.info("%s answered nothing to %s: %s", self.source, activation.event.id, fact.reason)  # fmt: skip
            else:
                await self._publish(fact, activation)

    def _facts(self, result, activation: Activation) -> list[Outbound | Nothing]:
        """What the activation answered, as it may leave: checked before anything is committed.

        The facts handed to ``answer`` come first, each with the modifiers of its call; only
        where none was handed over is the answer read out of the agent's result, with none.
        """
        answers = activation.answers or [Answered(self._adapter.extract_answer(result, self._produced), Handed())]  # fmt: skip
        facts = []
        for answered in answers:
            for fact in self._reduce(answered.fact):
                if not isinstance(fact, Nothing):
                    facts.append(self._outbound(fact, answered.handed, activation))
                elif answered.handed.named():
                    raise RejectedAnswer(f"{', '.join(answered.handed.named())} handed with Nothing, which is never published")  # fmt: skip
                else:
                    facts.append(fact)
        if not facts and not activation.published:
            event = activation.event
            raise NoAnswer(
                f"{self.source} answered nothing to {event.type} {event.id}; "
                f"an agent that may have nothing to say declares Nothing and says so"
            )
        return facts

    def _validated(self, event: WireEvent) -> EventContract | None:
        """The event's data in its class, read tolerantly: a field unknown to the class is ignored."""
        cls = self._consumed[event.type]
        attributes = ContextAttributes(**event.model_dump(exclude={"data", IDENTITY_TOKEN}))
        try:
            return read_tolerantly(cls, {**event.data, "attributes_": attributes})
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
            state_id = self._state_id_of(activation)
        if not declared.read_only and await _port("the state store", self._store.handled(state_id, event.id)):  # fmt: skip
            log.info(
                "%s already handled %s for %s %s", self.source, event.id, declared.key, state_id
            )
            return False
        loaded = await _port("the state store", self._store.load(state_id))
        if loaded is None:
            # Nothing creates it later, so the event would fail the same way every time.
            raise UnprocessableEvent(f"{self.source} has no {declared.cls.__name__} {state_id} for {event.type} {event.id}")  # fmt: skip
        document, activation.version = loaded
        # The row's id is the state's id, on a new state and a loaded one alike. A row written
        # by a later build may hold a field unknown to this build: it is read tolerantly.
        activation.state = read_tolerantly(declared.cls, {**document, declared.key: state_id})
        activation.state_id = state_id
        return True

    def _state_id_of(self, activation: Activation) -> int:
        """The state's id, read where the event's class locates it, or an ``InvalidEventFormat``."""
        event, declared = activation.event, self._state
        locator = declared.locator_for(self._consumed[event.type])
        named = locator.read(activation.request)
        # No state is named, and none ever will be for this event.
        if named is None:
            raise InvalidEventFormat(f"{event.type} {event.id} names no {declared.cls.__name__}: its {locator} is missing or null")  # fmt: skip
        try:
            return int(named)
        except (TypeError, ValueError):
            raise InvalidEventFormat(f"{event.type} {event.id} names no {declared.cls.__name__}: its {locator} {named!r} is no id") from None  # fmt: skip

    async def _commit(self, activation: Activation) -> None:
        if self._state is None or self._state.read_only:
            return
        await _port("the state store", self._commit_with_the_created_states(activation))

    async def _commit_with_the_created_states(self, activation: Activation) -> None:
        """The state and the states created with it: together, or not at all.

        Each created state is inserted under an id generated from the event's id and its
        place among the staged states, then committed at version 0, so a second delivery
        finds the row and its commit is refused.
        """
        event_id = activation.event.id
        async with self._journal.transaction():
            await self._store.commit(
                activation.state_id,
                activation.state.model_dump(mode="json"),
                activation.version,
                event_id,
            )  # refused as stale, it takes the created states down with it
            for position, created in enumerate(activation.staged):
                created_id = await self._created_store.create(f"{event_id}:{position}")
                await self._created_store.commit(created_id, created.model_dump(mode="json"), 0, event_id)  # fmt: skip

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

    def _outbound(self, fact, handed: Handed, activation: Activation) -> Outbound:
        """A fact as it may leave: one of the declared classes, validated again on the way out,
        with its envelope resolved from the modifiers of its call, the component's, and the
        defaults.

        A provider enforces a schema's shape and not its constraints, and an instance may
        have been built without validation.
        """
        if not isinstance(fact, self._produced) or isinstance(fact, Nothing):
            raise RejectedAnswer(
                f"{type(fact).__name__} is not among what {self.source} declared it produces"
            )
        checked = type(fact).model_validate(fact.model_dump(exclude={"attributes_"}))
        try:
            publish = modifiers(subject=handed.subject, order_by=handed.order_by, echo=handed.echo)  # fmt: skip
            attributes = resolved(checked, publish, self._modifiers, activation.event, self._default_subject(activation))  # fmt: skip
        except TypeError as refused:
            raise RejectedAnswer(str(refused)) from refused
        return Outbound(checked, {**caused_by(activation.event), **attributes})

    def _default_subject(self, activation: Activation) -> str | None:
        """The subject of a fact naming none: the state's id, for an agent with a state."""
        return None if activation.state_id is None else str(activation.state_id)

    async def _publish(self, outbound: Outbound, activation: Activation) -> WireEvent:
        """Publish one outbound fact with its envelope: the one path out of a component.

        The id is derived from the inbound event, the fact's type, and its place among the
        facts of that type published by this activation, so a rerun states it under the same
        id: the rule of ``Activation.ids_of``, through the same function.
        """
        published_types = [earlier.type for earlier in activation.published]
        (fact_id,) = activation._ids_after(published_types, [outbound.fact])
        published = await _port(
            "the event broker",
            send(self._broker, self.source, outbound.fact, outbound.attributes, fact_id),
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
    created: Created | None = None,
    source: str | None = None,
    adapter=None,
    subject: str | None = None,
    order_by: tuple | None = None,
    echo=None,
):
    """Attach the activator to the app that hosts the agent: the developer's one line.

    The activator starts and stops with the app's lifespan, so attach to the app that is
    run. A sub-application mounted inside another has no lifespan of its own. An app may
    host two activators of one component: each has its own subscriptions and its own
    modifiers, and both share the component's name.

    ``subject``, ``order_by`` and ``echo`` apply to every fact of the attachment, as at the
    publish, which wins over them: a ``subject`` here wins over the state's id on every
    fact, and ``echo=eda.echo("subject", "partitionkey")`` copies both from each cause, a
    cause with no key being parked before the agent runs. A key named here needs every
    produced class to state its order at the publish (``order_per=eda.stated``).
    """
    activator = Activator(
        agent,
        consumes=consumes,
        produces=produces,
        source=source,
        state=state,
        created=created,
        adapter=adapter,
        subject=subject,
        order_by=order_by,
        echo=echo,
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
    """Checked at import: an agent with state consumes only events about that state, each
    locating its id where the declaration says."""
    unconsumed = [cls.__name__ for cls, _ in state.key_for if cls not in consumes.classes]
    if unconsumed:
        raise TypeError(f"key_for names {unconsumed}, not consumed by the agent")
    located = dict(state.key_for)
    for cls, locator in located.items():
        if isinstance(locator, InField) and locator.name not in cls.model_fields:
            raise TypeError(f"{cls.__name__} has no field {locator.name!r}, named by key_for")
    strangers = [
        cls.__name__
        for cls in consumes.classes
        if cls not in state.created_by and cls not in located and state.key not in cls.model_fields
    ]
    if strangers:
        raise TypeError(
            f"{strangers} carry no {state.key!r} and do not create a {state.cls.__name__}: "
            f"name them in `created_by`, give them the field, or locate it in `key_for`"
        )


def _require_something_to_modify(handed: Modifiers, produced: tuple[type[EventContract], ...]) -> None:  # fmt: skip
    """Checked at import: the component's modifiers apply to every fact of its publishing."""
    if not handed:
        return
    published = [cls for cls in produced if cls is not Nothing]
    if not published:
        raise TypeError("modifiers at the component of an agent producing no class have nothing to apply to")  # fmt: skip
    ordered_otherwise = [cls.__name__ for cls in published if binding_of(cls).order_per is not stated]  # fmt: skip
    if handed.names_a_key and ordered_otherwise:
        raise TypeError(
            f"{ordered_otherwise} keep their order by their own fields, or keep none, so a key "
            f"named at the component would reach them: name the source at the publish"
        )
