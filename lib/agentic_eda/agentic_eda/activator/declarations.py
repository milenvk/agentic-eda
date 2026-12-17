"""What an agent's module declares: the events it reacts to, the events it answers with,
and, for an agent that owns business state, the class holding that state and the class of
the states created with it."""

from dataclasses import dataclass
from types import NoneType
from typing import Annotated, Union, get_args

from pydantic import BaseModel, Field, ValidationError, create_model

from ..broker import PARTITION_KEY
from ..contracts import NOT_DATA, EventContract, Nothing, binding_of
from ..envelope import ContextAttributes

# The extension attributes of the library's own, open to a locator's naming beside the
# context attributes. ``identitytoken`` is a credential, and never one.
EXTENSIONS = ("correlationid", "causationid", PARTITION_KEY)


@dataclass(frozen=True)
class Consumes:
    classes: tuple[type[EventContract], ...]
    interrupting: frozenset[type[EventContract]]

    def by_type(self) -> dict[str, type[EventContract]]:
        return {binding_of(cls).type: cls for cls in self.classes}


class PureConsumer:
    """What ``produces()`` with no classes returns: an agent that answers with nothing."""


@dataclass(frozen=True)
class InField:
    """What ``eda.field(name)`` returns: a value read from a field of the event's data."""

    name: str

    def read(self, request: EventContract):
        return getattr(request, self.name)

    def __str__(self) -> str:
        return f"field {self.name}"


@dataclass(frozen=True)
class InAttribute:
    """What ``eda.attribute(name)`` returns: a value read from an attribute of the event."""

    name: str

    def read(self, request: EventContract):
        return getattr(request.attributes_, self.name, None)

    def __str__(self) -> str:
        return f"attribute {self.name}"


def field(name: str) -> InField:
    """A field of an event's data, by its name, checked against each class where it is declared."""
    return InField(name)


def attribute(name: str) -> InAttribute:
    """An attribute of an event: a context attribute, or one of the library's extensions."""
    if name not in ContextAttributes.model_fields and name not in EXTENSIONS:
        raise TypeError(f"{name!r} is neither a context attribute nor an extension of the library {list(EXTENSIONS)}")  # fmt: skip
    return InAttribute(name)


@dataclass(frozen=True)
class State:
    cls: type[BaseModel]
    key: str
    created_by: tuple[type[EventContract], ...]
    # Read and never committed: the default for a state created by none of the agent's events.
    read_only: bool
    # The classes locating the state's id elsewhere than in a field named by ``key``.
    key_for: tuple[tuple[type[EventContract], InField | InAttribute], ...] = ()

    def locator_for(self, cls: type[EventContract]) -> InField | InAttribute:
        """Where an event of ``cls`` holds the state's id: as ``key_for`` says, else the key's field."""
        return dict(self.key_for).get(cls, InField(self.key))


@dataclass(frozen=True)
class Created:
    """What ``eda.created()`` returns: a class of states created with the agent's state."""

    cls: type[BaseModel]
    table: str


def consumes(*classes: type[EventContract], interrupting=()) -> Consumes:
    """The event classes an agent reacts to, checked the moment the module loads.

    An option about particular classes names them, and they are among the declared ones.
    """
    for cls in classes:
        _require_event(cls)
    strangers = [cls.__name__ for cls in interrupting if cls not in classes]
    if strangers:
        raise TypeError(f"interrupting names classes not among the consumed ones: {strangers}")
    return Consumes(classes=tuple(classes), interrupting=frozenset(interrupting))


def produces(*classes: type[EventContract]):
    """The event classes an agent answers with, which is also its typed-output schema.

    One class comes back as itself. Wherever there is a choice, several classes or a
    class and ``Nothing``, a wrapper comes back holding their union under one field,
    because a strict schema wants an object at its root and refuses a union there. Hand
    the result to the framework's typed-output line either way.
    """
    if not classes:
        return PureConsumer
    for cls in classes:
        if cls is not Nothing:
            _require_event(cls)
            _require_strict(cls)
    if len(classes) == 1 and classes[0] is not Nothing:
        return classes[0]
    members = Union[classes]  # noqa: UP007 - built at run time from the declared classes
    fact = (
        (Annotated[members, Field(discriminator="event_type")], ...)
        if len(classes) > 1
        else (members, ...)
    )
    answer = create_model("Answer", fact=fact)
    answer.__produces__ = tuple(classes)
    return answer


def state(cls: type[BaseModel], *, key: str | InField, key_for=None, created_by=(), read_only: bool | None = None) -> State:  # fmt: skip
    """The class holding the agent's business state, the field naming one state's id, where
    each consumed event locates that id, and the event classes that start a new one.

    ``key`` is the state's own field holding its id, by name or as ``eda.field(name)``. The
    activator loads the state named by the id in a consumed event: in a field of the same name,
    or where ``key_for`` locates it for the event's class, ``eda.field(name)`` or
    ``eda.attribute(name)``, as a plan names its trip in its ``subject``::

        eda.state(Trip, key="trip_id", key_for={PlanProposed: eda.attribute("subject")},
                  created_by=[TripRequested])

    It creates a state for an event of a ``created_by`` class, which is how a request becomes
    a trip; such an event names no state yet, so its class has no such field and no locator.
    A new state is built from its id alone, so every other field has a default. With no
    ``created_by`` the agent reads state written by another component, and the activator never
    commits it.

    ``read_only=False`` with no ``created_by`` declares a state existing before the agent's
    first event and written by the agent: accounts seeded before the component starts. Nothing builds such a state from its id alone, so its fields need no default.
    """
    if not (isinstance(cls, type) and issubclass(cls, BaseModel)):
        raise TypeError(f"{cls!r} is not a Pydantic class")
    if isinstance(key, InAttribute):
        raise TypeError(f"key names a field of the state {cls.__name__} holding its id, not {key}")  # fmt: skip
    key = key.name if isinstance(key, InField) else key
    if key not in cls.model_fields:
        raise TypeError(f"{cls.__name__} has no field {key!r} to hold its id")
    key_for = dict(key_for or {})
    for event_cls, locator in key_for.items():
        _require_event(event_cls)
        if not isinstance(locator, (InField, InAttribute)):
            raise TypeError(f"key_for maps {event_cls.__name__} to {locator!r}: map it to eda.field(name) or eda.attribute(name)")  # fmt: skip
    created_by = tuple(created_by)
    both = [event_cls.__name__ for event_cls in key_for if event_cls in created_by]
    if both:
        raise TypeError(f"{both} are both in key_for and in created_by: an event creating the state locates none")  # fmt: skip
    if read_only is None:
        read_only = not created_by
    if read_only and created_by:
        raise TypeError(
            f"a {cls.__name__} created by the agent's own events is written, not only read"
        )
    if created_by:
        try:
            cls.model_validate({key: 0})
        except ValidationError as error:
            raise TypeError(
                f"a new {cls.__name__} is built from its {key} alone, so every other field "
                f"needs a default:\n{error}"
            ) from error
    for event_cls in created_by:
        _require_event(event_cls)
        if key in event_cls.model_fields:
            raise TypeError(
                f"{event_cls.__name__} carries {key!r}, so it is about a {cls.__name__} "
                f"that exists and cannot create one"
            )
    return State(cls=cls, key=key, created_by=created_by, read_only=read_only, key_for=tuple(key_for.items()))  # fmt: skip


def created(cls: type[BaseModel], *, table: str) -> Created:
    """The class of the states created with the agent's state by an activation, and their table.

    Declared beside ``state``, as the Booking agent's plans beside its trip. An activation
    stages a new one with ``eda.activation().create(...)``, and the activator creates the
    staged states in their table in the transaction committing the agent's state: both, or
    neither. A created state is never changed afterwards, and it is read through a
    ``StateView``.
    """
    if not (isinstance(cls, type) and issubclass(cls, BaseModel)):
        raise TypeError(f"{cls!r} is not a Pydantic class")
    if not table:
        raise TypeError(f"name the table holding the {cls.__name__} states")
    return Created(cls=cls, table=table)


def produced_classes(declaration) -> tuple[type[EventContract], ...]:
    """The classes behind whatever ``produces`` returned."""
    if declaration is PureConsumer:
        return ()
    return getattr(declaration, "__produces__", (declaration,))


def _require_event(cls: type) -> None:
    if binding_of(cls) is None:
        raise TypeError(f"{getattr(cls, '__name__', cls)!r} is not an @event class")


def _require_strict(cls: type[BaseModel]) -> None:
    # A strict schema makes every property required, so a field that may be left out is
    # written as a union with None, which a model can still answer.
    for name, field in cls.model_fields.items():
        if name in NOT_DATA or field.is_required():
            continue
        if NoneType not in get_args(field.annotation):
            raise TypeError(
                f"{cls.__name__}.{name} may be left out and cannot be null, which a strict "
                f"schema cannot express: declare it as `{name}: ... | None = None`"
            )
