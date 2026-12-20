"""Event contracts: one Pydantic class per kind of event, bound with ``@event``.

An ``@event`` class is the contract for a kind of event: what its data holds, which
type names it on the wire, and, for an event with an order to keep, the field or fields
keeping that order, or ``stated`` where the values are handed at the publish. The
``WireEvent`` of the port is a different thing: one occurrence on the wire, the envelope
around that data.

A fact is built strictly and read tolerantly. Every event class refuses an undeclared field
where it is built, by the configuration of its base (``extra="forbid"``), and a record written
elsewhere, an inbound event's data or a state's stored document, is read by
``read_tolerantly``, with any field unknown to the class ignored.
"""

import dataclasses
import json
from types import NoneType
from typing import Literal, get_args

from pydantic import BaseModel, create_model
from pydantic.json_schema import SkipJsonSchema
from pydantic_core import to_jsonable_python

from .envelope import ContextAttributes


# The two fields of an event class that are not its data: the envelope carries both.
NOT_DATA = {"attributes_", "event_type"}


class EventContract(BaseModel, extra="forbid"):
    """The base of every event class: its data, with the event's attributes beside it.

    A field the class does not declare is refused wherever a fact is built, by keyword, from a
    dictionary or from JSON, so a writer still naming a removed field fails at that name. A
    record written elsewhere is read by ``read_tolerantly``, which ignores such a field.

    ``attributes_`` is filled by the activator on the way in and overwritten on the
    way out. It is left out of the JSON schema, so a model reads it and is never asked
    to fill it.
    """

    attributes_: SkipJsonSchema[ContextAttributes | None] = None


class Nothing(EventContract):
    """The answer of an agent that decided to publish nothing, and why.

    A positive answer rather than silence: the activator logs the reason and publishes
    nothing, and an agent that simply failed to answer is still caught. As every event class,
    it refuses an undeclared field.
    """

    event_type: Literal["nothing"] = "nothing"
    reason: str


class Stated:
    """The declaration of a class whose order is handed where each fact is published."""

    def __repr__(self) -> str:
        return "eda.stated"


# Declares, in ``@event(..., order_per=stated)``, that a class keeps an order whose values
# are handed by its publisher at the publish (``order_by=``), and held in no field of its data.
stated = Stated()


@dataclasses.dataclass(frozen=True)
class Binding:
    """What ``@event`` records about a class: its type on the wire and its ordering.

    ``order_per`` is the name of the one field keeping the order, a tuple of the names of
    several, or ``stated``, for an order handed where each fact is published.
    """

    type: str
    order_per: str | tuple[str, ...] | Stated | None


def data_of(fact: EventContract) -> dict:
    """An event's data as it is published: its own fields, as JSON values.

    An optional field left at its default is left out, as an unset attribute of the
    envelope is. A required field is always there, null included. Nothing stated is lost
    that way, because `@event` refuses a class with any default other than None.
    """
    return fact.model_dump(mode="json", exclude=NOT_DATA, exclude_defaults=True)


def key_of(fact: EventContract) -> str | None:
    """The key an event is ordered by: the values of the fields named by its class, if any.

    The key is read from the event's own fields, by their names, so a field left out of the
    data or serialized under an alias still has its place in the key, and it is rendered by
    the one rule of every key (``_rendered``). A class whose order is stated at the publish
    has no key in its fields, and asking for one is refused: ``None`` would read as no order.
    """
    order_per = binding_of(fact).order_per
    if order_per is None:
        return None
    if order_per is stated:
        raise TypeError(f"{type(fact).__name__} declares its order stated at the publish: its key is handed there")  # fmt: skip
    names = (order_per,) if isinstance(order_per, str) else order_per
    return _rendered(tuple(getattr(fact, name) for name in names))


def render_key(values: tuple) -> str:
    """The key of the values handed with a fact of a class whose order is stated at the publish.

    ``values`` is a tuple of one value or more, each an ``int`` or a ``str``, rendered by the
    rule of ``key_of``, so the same values give the same bytes whether a class holds them in
    its fields or a publisher hands them: ``(42, 1)`` gives ``[42,1]``. A key handed whole is
    one text value, rendered as that text, so a key of one text and a key of several values
    can be equal (``("[42,1]",)`` and ``(42, 1)``) and then share a lane, as two fields
    holding those values would. Nothing takes a key back apart, so the lane is all they share.
    Refused, as a ``TypeError``: no tuple, an empty one, a ``bool`` (``true`` on the wire), a
    value of another type, and an empty text as the only value, which would be no key.
    """
    if not isinstance(values, tuple):
        raise TypeError(f"order_by is a tuple of values, not {type(values).__name__}: {values!r}")  # fmt: skip
    if not values:
        raise TypeError("order_by holds one value or more: it is empty")
    strangers = [value for value in values if isinstance(value, bool) or not isinstance(value, (int, str))]  # fmt: skip
    if strangers:
        raise TypeError(f"order_by holds values of int or str alone, not {strangers!r}")
    if values == ("",):
        raise TypeError("order_by holds an empty text as its only value, which is no key")
    return _rendered(values)


def _rendered(values: tuple) -> str:
    """The one rule of every key: one value's text, or the JSON array of several.

    The array is compact and escapes no character (``[42,1]``), so no value can pass for a
    separator, and each value is the JSON value Pydantic serializes it as.
    """
    if len(values) == 1:
        return str(values[0])
    jsonable = [to_jsonable_python(value) for value in values]
    return json.dumps(jsonable, separators=(",", ":"), ensure_ascii=False)


def read_tolerantly[Model: BaseModel](cls: type[Model], data) -> Model:
    """A record written elsewhere, read into ``cls`` with every undeclared field ignored.

    The library reads an inbound event's data and a state's stored document by this one
    function, so a class refusing an undeclared field where its own component builds it
    (``extra="forbid"``) still reads a record of a later build or of another component.
    A missing required field is still refused, by its name.

    What it drops: the value given here wins over the configuration of every class nested
    in the record, so a nested class keeping undeclared fields (``extra="allow"``) loses
    them. ``ContextAttributes`` is such a class, its extension attributes being undeclared
    fields: a state storing one, by itself or inside a stored event, is read back without
    them, and so is an event's data nesting such a class. An instance handed in, as the
    activator hands an event's ``attributes_``, passes whole. So a state stores no
    ``ContextAttributes``, a contract nests no class keeping undeclared fields, and
    ``keeping_undeclared`` names the classes that would be read without them.
    """
    return cls.model_validate(data, extra="ignore")


# The nodes of a core schema naming a class: a model, a dataclass, or a typed dictionary.
_CLASS_NODES = ("model", "dataclass", "typed-dict")


def classes_reached(cls: type[BaseModel], skip: tuple[str, ...] = ()) -> list[type]:
    """Every class reached by a validation of ``cls``, ``cls`` first: each model, dataclass and
    typed dictionary of its core schema, in the order met, each named once.

    It reads the schema run by validation itself, pydantic-core's, so a class is reached here
    through any annotation opened by validation: a union, a container, ``Annotated``, an
    alias, a forward reference, a recursive class behind a definition, a dataclass or a named
    tuple holding it. ``skip`` names fields of ``cls`` itself left out. Refused: a class
    whose annotations did not resolve, which has no schema to read, and a field to leave out
    missing from ``cls``.
    """
    return [node["cls"] for node in _class_nodes(cls, skip)]


def keeping_undeclared(cls: type[BaseModel], skip: tuple[str, ...] = ()) -> list[type]:
    """The classes reached from ``cls`` with undeclared fields dropped by ``read_tolerantly``.

    Each keeps undeclared fields by its configuration (``extra="allow"``): a model, a
    dataclass or a typed dictionary. The walk is ``classes_reached``'s and reads every node
    of the schema, a computed field's serialization among them, so it may name a class never
    read by validation: it errs on the side of naming one.
    """
    return [node["cls"] for node in _class_nodes(cls, skip) if _keeps_undeclared(node)]


def _keeps_undeclared(node: dict) -> bool:
    config = node.get("config") or {}
    return "allow" in (node.get("extra_behavior"), config.get("extra_fields_behavior"))


def _class_nodes(cls: type[BaseModel], skip: tuple[str, ...]) -> list[dict]:
    """The nodes of the core schema of ``cls`` naming a class, each class once, in the order met.

    A definition is walked where a reference names it, so a field left out leaves out what
    only it refers to.
    """
    if not getattr(cls, "__pydantic_complete__", False):
        raise TypeError(f"{cls.__name__} has annotations that did not resolve: it has no schema to walk")  # fmt: skip
    root = cls.__pydantic_core_schema__
    definitions = _definitions(root)
    own_fields = _fields_of(cls, root, definitions)
    missing = [name for name in skip if own_fields is None or name not in own_fields["fields"]]
    if missing:
        raise TypeError(f"{cls.__name__} has no field {missing[0]!r} to leave out")
    found, seen, waiting = {}, set(), [root]
    while waiting:
        node = waiting.pop()
        if isinstance(node, list):
            waiting.extend(reversed(node))
            continue
        if not isinstance(node, dict) or id(node) in seen:
            continue
        seen.add(id(node))
        kind = node.get("type")
        if kind in _CLASS_NODES and node.get("cls") is not None:
            found.setdefault(node["cls"], node)
        if kind == "definition-ref":
            waiting.append(definitions[node["schema_ref"]])
        elif kind == "definitions":
            waiting.append(node["schema"])
        elif node is own_fields:
            waiting.extend(reversed([field for name, field in node["fields"].items() if name not in skip]))  # fmt: skip
            waiting.extend(value for key, value in node.items() if key != "fields")
        else:
            waiting.extend(reversed(list(node.values())))
    return list(found.values())


def _definitions(node, found: dict | None = None) -> dict:
    """Every node of a schema holding a ``ref``, by it: what a ``definition-ref`` names."""
    found = {} if found is None else found
    if isinstance(node, list):
        for each in node:
            _definitions(each, found)
    elif isinstance(node, dict):
        if "type" in node and isinstance(node.get("ref"), str):
            found.setdefault(node["ref"], node)
        for each in node.values():
            _definitions(each, found)
    return found


def _fields_of(cls: type[BaseModel], root: dict, definitions: dict) -> dict | None:
    """The node holding the fields of ``cls`` itself, the target of ``skip``.

    It is met first on the way down from the root, through a definition, a reference, the
    model of ``cls``, and any validator wrapping its fields. A root model holds none, even
    one wrapping another model: the walk stops at a model of another class.
    """
    node = root
    while isinstance(node, dict) and node.get("type") != "model-fields":
        if node.get("type") == "model" and node.get("cls") is not cls:
            return None
        if node.get("type") == "definition-ref":
            node = definitions[node["schema_ref"]]
        else:
            node = node.get("schema")
    return node


def meanings_of(contract: type[BaseModel]) -> str:
    """What a contract's fields mean, as text for a prompt.

    Each class of the contract is one line with its docstring. Beneath it, one line per
    field that has a description or holds another class, which the line names:
    `budget (Money or null): Upper limit for the whole trip.` The text is read from the
    contract's JSON Schema, so an LLM is told what any other reader of the schema is told.
    """
    schema = contract.model_json_schema()
    classes = {schema["title"]: schema, **schema.get("$defs", {})}
    lines = []
    for name, described in classes.items():
        fields = [_meaning(*field) for field in described.get("properties", {}).items()]
        fields = [line for line in fields if line]
        if "description" in described or fields:
            lines += [f"{name}: {described.get('description', '')}".rstrip(": "), *fields]
    return "\n".join(lines)


def _meaning(field: str, about: dict) -> str:
    """One field's line, or nothing where the schema says nothing beyond its plain type."""
    held = _classes_held(about)
    name = f"{field} ({held})" if held else field
    if "description" in about:
        return f"  {name}: {about['description']}"
    return f"  {name}" if held else ""


def _classes_held(about: dict) -> str:
    """The classes a field holds, in words: `Money or null`, `list of Stay`."""
    if "$ref" in about:
        return about["$ref"].rsplit("/", 1)[-1]
    if about.get("type") == "array":
        held = _classes_held(about.get("items", {}))
        return f"list of {held}" if held else ""
    options = about.get("anyOf") or about.get("oneOf") or []
    held = [_classes_held(option) for option in options]
    if not any(held):
        return ""  # plain values only
    return " or ".join(one or option["type"] for one, option in zip(held, options, strict=True))


def binding_of(given: object) -> Binding | None:
    """The binding of an event class or of an instance of one, if it has one."""
    cls = given if isinstance(given, type) else type(given)
    return getattr(cls, "__event__", None)


def event(*args, order_per: str | tuple[str, ...] | Stated | None = None):
    """Bind a class to its event type and, for an event with an order to keep, to the
    field or fields keeping that order.

    As a decorator, on a class of your own::

        @event(PROPOSAL_READY, order_per="trip_id")
        class ProposalReady(EventContract): ...

    As a function, on a class you do not own, which comes back as a subclass an agent
    still receives as an instance of its own class::

        TripChange = event(TripChange, TRIP_CHANGE_REQUESTED, order_per="trip_id")

    ``order_per`` names a required field holding the id of what the events are about, such
    as a trip, or a tuple of two or more such fields, such as a trip and one of its items.
    Events sharing those fields' values are delivered in publish order, one at a time, and
    nothing is promised across values. ``order_per=stated`` declares an order whose values
    are handed where each fact is published (``order_by=``), as a requester's choice::

        @event(PLAN_REQUESTED, order_per=stated)
        class PlanRequested(EventContract): ...

    Without ``order_per`` no order is kept: the event is published without a key. The bound
    class refuses an undeclared field, by the configuration of ``EventContract``, and a class
    declaring another rule for one (``extra="allow"`` or ``extra="ignore"``) is refused here.
    """
    if args and isinstance(args[0], type):
        cls, event_type = args
        return _bind(cls, event_type, order_per)
    (event_type,) = args
    return lambda cls: _bind(cls, event_type, order_per)


def _bind(cls: type[BaseModel], event_type: str, order_per) -> type[EventContract]:
    declared = cls.model_config.get("extra")
    if declared not in (None, "forbid"):
        raise TypeError(f"{cls.__name__} declares extra={declared!r}: an event class refuses a field it does not declare")  # fmt: skip
    bases = (cls,) if issubclass(cls, EventContract) else (cls, EventContract)
    bound = create_model(
        cls.__name__,
        __base__=bases,
        __module__=cls.__module__,
        __doc__=cls.__doc__,
        # What makes a union of event classes discriminated, and what a model's answer
        # names itself with. It never travels in the data: the envelope carries the type.
        event_type=(Literal[event_type], event_type),
    )
    bound.__qualname__ = cls.__qualname__
    _require_no_default_but_none(bound)
    if order_per is stated:
        pass  # the values are handed at the publish, so no field is named
    elif isinstance(order_per, tuple):
        if len(order_per) < 2 or len(set(order_per)) != len(order_per):
            raise TypeError(f"{cls.__name__}: order_per names one field, or a tuple of two or more different fields")  # fmt: skip
        for name in order_per:
            _require_a_value_to_order_by(bound, name)
    elif order_per is not None:
        _require_a_value_to_order_by(bound, order_per)
    bound.__event__ = Binding(type=event_type, order_per=order_per)
    return bound


def _require_a_value_to_order_by(cls: type[BaseModel], name: str) -> None:
    """An event's order is kept within a value, so each field named is there on every event."""
    field = cls.model_fields.get(name)
    if field is None:
        raise TypeError(f"{cls.__name__} has no field {name!r} to keep its order within")
    if not field.is_required() or NoneType in get_args(field.annotation):
        raise TypeError(
            f"{cls.__name__}.{name} may be missing or null, and events without a "
            f"value there would share one key: make the field required"
        )


def _require_no_default_but_none(cls: type[EventContract]) -> None:
    """A default is left out of the published data, so the only one allowed says nothing.

    Every class reached by a validation of ``cls`` is checked (``classes_reached``), through any
    annotation opened by validation, an alias among them: each model and each dataclass, whose
    data is published without its defaults too. A typed dictionary holds no default. The
    attributes and the type of ``cls`` itself are the envelope's, and are left out; an event
    class nested in the data is not, so its type, a default, refuses it. A class whose
    annotations did not resolve is refused, since the classes nested in it cannot be read.
    """
    for reached in classes_reached(cls, skip=tuple(sorted(NOT_DATA))):
        defaulted = _defaulted(reached, skip=NOT_DATA if reached is cls else ())
        if defaulted:
            name = defaulted[0]
            raise TypeError(
                f"{reached.__name__}.{name} has a default, which would be missing from the "
                f"published data: make it required, or declare `{name}: ... | None = None`"
            )


def _defaulted(cls: type, skip) -> list[str]:
    """The fields of a model or a dataclass with a default other than None."""
    fields = getattr(cls, "__pydantic_fields__", None)
    if fields is not None:  # a model, or a Pydantic dataclass
        return [
            name
            for name, field in fields.items()
            if name not in skip
            and not field.is_required()
            and (field.default_factory or field.default is not None)
        ]
    if dataclasses.is_dataclass(cls):
        return [
            field.name
            for field in dataclasses.fields(cls)
            if field.default_factory is not dataclasses.MISSING
            or field.default not in (dataclasses.MISSING, None)
        ]
    return []  # a typed dictionary
