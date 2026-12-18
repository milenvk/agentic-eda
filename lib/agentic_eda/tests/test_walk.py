"""The walk naming what a tolerant read drops, held against what a tolerant read drops.

For each annotation form through which validation can reach a class keeping undeclared
fields, an example state holds such a class through that form. A strict read keeps an
undeclared key there, a tolerant read drops it, and the walk names the class; on the two
controls, which hold no such class, the key is kept either way and the walk names nothing. So
the walk is compared with Pydantic's behaviour, and not with the shape of a schema.
"""

import dataclasses
from typing import Annotated, Any, Literal, NamedTuple

import pytest
from pydantic import BaseModel, ConfigDict, Field, RootModel, create_model
from pydantic.dataclasses import dataclass as pydantic_dataclass
from typing_extensions import TypeAliasType, TypedDict

from agentic_eda import eda
from agentic_eda.envelope import ContextAttributes

UNDECLARED = "c-1"
ENVELOPE = {"id": "e-1", "type": "t", "source": "s", "causationid": UNDECLARED}

type Aliased = ContextAttributes | None
AliasedByCall = TypeAliasType("AliasedByCall", ContextAttributes | None)
type Box[T] = list[T]


class Sub(ContextAttributes):
    pass


class Loose(BaseModel, extra="allow"):
    a: int = 0


class Node(BaseModel):
    kids: list["Node"] = []
    cause: ContextAttributes | None = None


class Cat(BaseModel):
    kind: Literal["cat"] = "cat"
    cause: ContextAttributes | None = None


class Dog(BaseModel):
    kind: Literal["dog"] = "dog"


class Holder[T](BaseModel):
    it: T


@dataclasses.dataclass
class Plain:
    cause: ContextAttributes


@pydantic_dataclass(config=ConfigDict(extra="allow"))
class LooseData:
    a: int = 0


class LooseDict(TypedDict):
    __pydantic_config__ = ConfigDict(extra="allow")
    a: int


class Pair(NamedTuple):
    cause: ContextAttributes
    n: int


# The form, the annotation of the state's one field, a value of it, and the class expected.
FORMS = [
    ("the class itself", ContextAttributes, ENVELOPE, ContextAttributes),
    ("a union with None", ContextAttributes | None, ENVELOPE, ContextAttributes),
    ("a list", list[ContextAttributes], [ENVELOPE], ContextAttributes),
    ("a dictionary's values", dict[str, ContextAttributes], {"k": ENVELOPE}, ContextAttributes),
    ("a tuple", tuple[ContextAttributes, ...], [ENVELOPE], ContextAttributes),
    (
        "Annotated",
        Annotated[ContextAttributes, Field(description="d")],
        ENVELOPE,
        ContextAttributes,
    ),
    ("a type statement", Aliased, ENVELOPE, ContextAttributes),
    ("a TypeAliasType", AliasedByCall, ENVELOPE, ContextAttributes),
    ("a generic alias", Box[ContextAttributes], [ENVELOPE], ContextAttributes),
    ("a forward reference as text", "ContextAttributes | None", ENVELOPE, ContextAttributes),
    ("a recursive class", Node, {"kids": [{"cause": ENVELOPE}]}, ContextAttributes),
    (
        "a discriminated union",
        Annotated[Cat | Dog, Field(discriminator="kind")],
        {"kind": "cat", "cause": ENVELOPE},
        ContextAttributes,
    ),
    ("a subclass", Sub, ENVELOPE, Sub),
    ("a generic model", Holder[ContextAttributes], {"it": ENVELOPE}, ContextAttributes),
    ("a root model", RootModel[ContextAttributes], ENVELOPE, ContextAttributes),
    ("a plain dataclass", Plain, {"cause": ENVELOPE}, ContextAttributes),
    ("a named tuple", Pair, [ENVELOPE, 1], ContextAttributes),
    ("a model of its own", Loose, {"a": 1, "causationid": UNDECLARED}, Loose),
    ("a Pydantic dataclass", LooseData, {"a": 1, "causationid": UNDECLARED}, LooseData),
    ("a typed dictionary", LooseDict, {"a": 1, "causationid": UNDECLARED}, LooseDict),
    ("Any, the first control", Any, ENVELOPE, None),
    ("dict, the second control", dict, ENVELOPE, None),
]


def a_state_holding(annotation) -> type[BaseModel]:
    state = create_model("State", __config__=ConfigDict(extra="forbid"), held=(annotation, ...))
    state.model_rebuild(_types_namespace={"ContextAttributes": ContextAttributes})
    return state


def holds_the_undeclared_key(value, seen=None) -> bool:
    """Whether the undeclared value is anywhere in what a read built, extras included."""
    seen = set() if seen is None else seen
    if id(value) in seen:
        return False
    seen.add(id(value))
    if value == UNDECLARED:
        return True
    if isinstance(value, BaseModel):
        kept = [value.__dict__, value.__pydantic_extra__ or {}]
        return any(holds_the_undeclared_key(each, seen) for each in kept)
    if isinstance(value, dict):
        return any(holds_the_undeclared_key(each, seen) for each in value.values())
    if isinstance(value, (list, tuple)):
        return any(holds_the_undeclared_key(each, seen) for each in value)
    if hasattr(value, "__dict__"):
        return holds_the_undeclared_key(vars(value), seen)
    return False


@pytest.mark.parametrize(("form", "annotation", "value", "expected"), FORMS, ids=[form[0] for form in FORMS])  # fmt: skip
def test_the_walk_names_a_class_wherever_a_tolerant_read_drops_its_undeclared_fields(form, annotation, value, expected):  # fmt: skip
    state = a_state_holding(annotation)

    strict = holds_the_undeclared_key(state.model_validate({"held": value}))
    tolerant = holds_the_undeclared_key(eda.read_tolerantly(state, {"held": value}))

    assert strict
    assert tolerant == (expected is None)
    assert eda.keeping_undeclared(state) == ([] if expected is None else [expected])


def test_the_walk_refuses_a_class_whose_annotations_did_not_resolve():
    class Unresolved(BaseModel):
        held: "NamedNowhere"  # noqa: F821

    with pytest.raises(TypeError, match="Unresolved"):
        eda.keeping_undeclared(Unresolved)
    with pytest.raises(TypeError, match="Unresolved"):
        eda.classes_reached(Unresolved)


def test_the_walk_refuses_to_leave_out_a_field_missing_from_the_class():
    with pytest.raises(TypeError, match="no field 'attributes'"):
        eda.keeping_undeclared(a_state_holding(int), skip=("attributes",))


def test_a_root_model_wrapping_a_model_has_no_field_of_its_own_to_leave_out():
    with pytest.raises(TypeError, match="no field 'id'"):
        eda.keeping_undeclared(RootModel[ContextAttributes], skip=("id",))


def test_a_field_left_out_is_not_walked():
    state = a_state_holding(ContextAttributes | None)

    assert eda.keeping_undeclared(state, skip=("held",)) == []
    assert ContextAttributes not in eda.classes_reached(state, skip=("held",))


def test_the_classes_reached_are_every_class_reached_by_a_validation_the_class_included():
    class Inner(BaseModel):
        n: int

    class Middle(BaseModel):
        inner: list[Inner]

    class Outer(BaseModel):
        middle: Middle | None = None
        pair: Pair | None = None

    reached = eda.classes_reached(Outer)

    assert reached[0] is Outer
    assert {Middle, Inner, ContextAttributes} <= set(reached)  # the last through a named tuple
    assert eda.keeping_undeclared(Outer) == [ContextAttributes]
