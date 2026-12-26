"""Publishing an event instance: the one place its type, its key, its subject and its id are derived.

The activator publishes every answer through ``resolved`` and ``send``, and any publisher
outside an activation through ``publish_fact``, which calls the same two: a demo script, an
edge adapter, a relay. An event's key is therefore the same whichever of them publishes it:
read from the event's own data, or rendered from the values handed with it, by one rule. An
event stated in answer to another gets its id from ``derived_id``, for the same reason: the
same cause gives the same id, whoever publishes.

Three modifiers change what a fact is published with: ``subject=`` (a text), ``order_by=``
(a tuple of values, for a class whose order is stated at the publish) and ``echo=`` (what
``echo`` returns, naming the attributes copied from the cause). The activator takes them at
two levels, the component and the publish, and ``modifiers`` checks both by one table of
refusals.
"""

import uuid
from dataclasses import dataclass

from .broker import PARTITION_KEY, EventBroker, InvalidEventFormat, WireEvent
from .contracts import EventContract, binding_of, data_of, key_of, render_key, stated
from .envelope import ContextAttributes

SUBJECT = "subject"

# The attributes open to an echo's copy from a cause to a fact. Every other attribute is its
# publisher's own.
ECHOED = (SUBJECT, PARTITION_KEY)


@dataclass(frozen=True)
class Echo:
    """What ``echo`` returns: the names of the attributes to copy, as handed, checked where used."""

    names: tuple


def echo(*names: str) -> Echo:
    """Copy the named attributes from the cause to each fact: ``subject``, ``partitionkey``, or both.

    ``eda.echo("subject", "partitionkey")`` at the component, or at the publish for the facts
    of one call. A cause with no ``subject`` gives facts with none. A cause whose
    ``partitionkey`` is missing or is no non-empty text is an ``InvalidEventFormat``: at the
    component it is parked before the agent runs, so an agent consuming events published with
    no key echoes the key at the publish, where the fact is resolved.
    """
    return Echo(names)


@dataclass(frozen=True)
class Modifiers:
    """One level's modifiers, checked: the subject, the key rendered, the attributes echoed."""

    subject: str | None = None
    key: str | None = None
    echoed: frozenset[str] = frozenset()

    def __bool__(self) -> bool:
        return self.subject is not None or self.key is not None or bool(self.echoed)

    @property
    def names_a_key(self) -> bool:
        return self.key is not None or PARTITION_KEY in self.echoed


NONE = Modifiers()


def modifiers(subject=None, order_by=None, echo=None) -> Modifiers:
    """One level's modifiers checked into a record: the one table of refusals, as ``TypeError``.

    ``None`` names no source at the level. Refused: a subject that is no text or is empty;
    an ``order_by`` refused by ``render_key``; an echo not returned by ``echo``, naming
    nothing, an attribute twice, or one but ``subject`` and ``partitionkey``; and one
    attribute from two sources at one level.
    """
    if subject is not None and (not isinstance(subject, str) or not subject):
        raise TypeError(f"subject is a non-empty text, not {subject!r}")
    key = None if order_by is None else render_key(order_by)
    echoed = frozenset() if echo is None else _echoed(echo)
    if subject is not None and SUBJECT in echoed:
        raise TypeError("subject= and an echo of subject name two sources of one attribute: name one")  # fmt: skip
    if key is not None and PARTITION_KEY in echoed:
        raise TypeError("order_by= and an echo of partitionkey name two sources of one attribute: name one")  # fmt: skip
    return Modifiers(subject=subject, key=key, echoed=echoed)


def _echoed(handed) -> frozenset[str]:
    if not isinstance(handed, Echo):
        raise TypeError(f"echo takes what eda.echo(...) returns, not {handed!r}")
    names = handed.names
    if not names:
        raise TypeError("an echo names subject, partitionkey or both: this one names nothing")
    strangers = [name for name in names if name not in ECHOED]
    if strangers:
        raise TypeError(f"an echo copies subject and partitionkey alone, not {strangers}")
    if len(set(names)) != len(names):
        raise TypeError(f"an echo names each attribute once: {list(names)}")
    return frozenset(names)


def resolved(
    fact: EventContract,
    publish: Modifiers,
    component: Modifiers = NONE,
    cause: ContextAttributes | None = None,
    default_subject: str | None = None,
) -> dict[str, str]:
    """The ``subject`` and ``partitionkey`` of one fact, each resolved apart.

    For each, the source named at the publish, else the one named at the component, else the
    default: for ``subject`` the text handed as ``default_subject`` (the activation's state
    id), and for ``partitionkey`` the key of the class's own fields, or none. A source of
    the key for a class not stated, and a fact of a stated class with no source, are refused
    as ``TypeError``; an echo of a cause with no key to echo is an ``InvalidEventFormat``.
    """
    attributes = {}
    subject = _subject(publish, component, cause, default_subject)
    if subject is not None:
        attributes[SUBJECT] = subject
    key = _key(fact, publish, component, cause)
    if key is not None:
        attributes[PARTITION_KEY] = key
    return attributes


def _subject(publish: Modifiers, component: Modifiers, cause, default: str | None) -> str | None:
    for level in (publish, component):
        if level.subject is not None:
            return level.subject
        if SUBJECT in level.echoed:
            return cause.subject  # a cause with none gives none: the default does not step in
    return default


def _key(fact: EventContract, publish: Modifiers, component: Modifiers, cause) -> str | None:
    name = type(fact).__name__
    is_stated = binding_of(fact).order_per is stated
    for level in (publish, component):
        if level.names_a_key:
            if not is_stated:
                raise TypeError(f"{name} keeps its order by its own fields, or keeps none: no key is handed for it")  # fmt: skip
            return level.key if level.key is not None else echoed_key(cause)
    if is_stated:
        raise TypeError(f"{name} declares its order stated at the publish, and no key was handed: hand order_by= or echo partitionkey")  # fmt: skip
    return key_of(fact)


def echoed_key(cause: ContextAttributes) -> str:
    """The cause's ``partitionkey``, to copy to a fact: an ``InvalidEventFormat`` where it has none."""
    key = getattr(cause, PARTITION_KEY, None)
    if not isinstance(key, str) or not key:
        raise InvalidEventFormat(f"{cause.type} {cause.id} has no partitionkey to echo: it is missing, or no non-empty text ({key!r})")  # fmt: skip
    return key


# The namespace of every derived id: fixed, so that one cause gives one id in every process.
_DERIVED_IDS = uuid.UUID("5b1f2d4c-8e3a-4f6b-9c7d-2a0e4b6c8d1f")


def derived_id(source: str, cause_id: str, event_type: str, ordinal: int) -> str:
    """The id for ``source``'s fact number ``ordinal`` of ``event_type``, caused by ``cause_id``.

    A name-based UUID (v5): the same cause gives the same id, so an activation run again
    after a redelivery states its facts under the ids of its first run, and a consumer
    deduplicating by id drops the repeats. The source keeps two components answering one
    event apart, and the type keeps a rerun answering in another order on the same ids. It
    is a hash of fixed length, so a chain of any depth carries no history in its ids.
    """
    name = "\n".join((source, cause_id, event_type, str(ordinal)))
    return str(uuid.uuid5(_DERIVED_IDS, name))


async def publish_fact(
    broker: EventBroker,
    source: str,
    fact: EventContract,
    attributes: dict[str, str] | None = None,
    id: str | None = None,
    *,
    subject: str | None = None,
    order_by: tuple | None = None,
) -> WireEvent:
    """Publish an event instance through the port, from outside an activation.

    The type is taken from the event's class, the data from its fields, and the key from
    its fields or, for a class whose order is stated at the publish, from ``order_by``. A key
    copied from another event is handed whole, as one value: ``order_by=(key,)``.
    ``subject`` says what the event is about. ``attributes`` holds what else only the
    publisher knows, such as the workflow's ``correlationid``; a ``partitionkey`` there is
    no key of a stated class. ``id`` is passed where the publisher derives it, and generated
    by the broker where not. There is no cause to echo, so there is no ``echo``. Refused
    before the broker is called, as ``TypeError``: what ``modifiers`` refuses, a ``subject``
    both handed and in ``attributes``, and a fact of a stated class without ``order_by``.
    """
    attributes = dict(attributes or {})
    if subject is not None and SUBJECT in attributes:
        raise TypeError("subject= and a subject in attributes name two subjects: name one")
    attributes.update(resolved(fact, modifiers(subject=subject, order_by=order_by)))
    return await send(broker, source, fact, attributes, id)


async def send(broker: EventBroker, source: str, fact: EventContract, attributes: dict, id: str | None) -> WireEvent:  # fmt: skip
    """Publish a fact with its attributes resolved: its type from its class, its data from its fields."""
    return await broker.publish(binding_of(fact).type, source, data_of(fact), id=id, attributes=attributes)  # fmt: skip
