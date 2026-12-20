"""Unit tests for the @event binding: a class, its type on the wire, its ordering, its defaults,
and its refusal of a field it does not declare."""

import dataclasses
from datetime import date

import pytest
from examples import (
    PLAN_PROPOSED,
    PLAN_REQUESTED,
    REQUEST,
    PlanProposed,
    PlanRequested,
)
from pydantic import BaseModel, ConfigDict, ValidationError, create_model
from pydantic.dataclasses import dataclass as pydantic_dataclass
from typing_extensions import TypeAliasType, TypedDict

from pydantic import Field

from agentic_eda.contracts import (
    EventContract,
    Nothing,
    binding_of,
    data_of,
    event,
    key_of,
    meanings_of,
    render_key,
    stated,
)
from agentic_eda.envelope import ContextAttributes


def test_the_decorator_binds_a_class_to_its_type_and_its_ordering():
    binding = binding_of(PlanProposed)
    assert binding.type == PLAN_PROPOSED
    assert binding.order_per == "trip_id"
    assert binding_of(PlanRequested).type == PLAN_REQUESTED


def test_an_instance_carries_its_class_binding():
    assert binding_of(PlanRequested.model_validate(REQUEST)).order_per == "trip_id"


def test_the_binding_adds_the_discriminator_a_union_needs():
    assert PlanProposed.model_fields["event_type"].default == PLAN_PROPOSED


def test_a_model_is_never_asked_to_fill_the_attributes():
    assert "attributes_" not in PlanProposed.model_json_schema()["properties"]
    assert PlanRequested.model_validate(REQUEST).attributes_ is None


def test_an_event_declaring_no_order_keeps_none():
    @event("system.SweepDue")
    class SweepDue(EventContract):
        pass

    assert binding_of(SweepDue).order_per is None


def test_order_per_names_a_field_the_class_has():
    with pytest.raises(TypeError, match="no field 'trip'"):

        @event("planning.Something", order_per="trip")
        class Something(EventContract):
            trip_id: str


def test_order_per_names_a_field_every_event_has_a_value_for():
    with pytest.raises(TypeError, match="Something.trip_id may be missing or null"):

        @event("planning.Something", order_per="trip_id")
        class Something(EventContract):
            trip_id: str | None


def test_the_key_is_read_from_the_events_own_data():
    assert key_of(PlanRequested.model_validate(REQUEST)) == "trip-1"


def test_an_event_declaring_no_order_has_no_key():
    @event("system.SweepDue")
    class SweepDue(EventContract):
        pass

    assert key_of(SweepDue()) is None


def test_a_key_of_two_fields_is_the_json_array_of_their_values_byte_for_byte():
    @event("planning.PlanRequested", order_per=("trip_id", "item"))
    class PlanRequested(EventContract):
        item: int
        trip_id: int

    assert binding_of(PlanRequested).order_per == ("trip_id", "item")
    assert key_of(PlanRequested(trip_id=42, item=1)).encode() == b"[42,1]"  # in the order named
    assert key_of(PlanRequested(trip_id=4, item=21)) != key_of(PlanRequested(trip_id=42, item=1))


def test_no_value_of_a_key_of_several_fields_passes_for_a_separator():
    @event("planning.Noted", order_per=("trip_id", "note"))
    class Noted(EventContract):
        trip_id: str
        note: str

    assert key_of(Noted(trip_id="a:b", note="")) == '["a:b",""]'
    assert key_of(Noted(trip_id="a", note="b:")) == '["a","b:"]'
    assert key_of(Noted(trip_id="Å", note="x")) == '["Å","x"]'  # the same bytes in every process


def test_a_key_of_two_fields_with_an_excluded_field():
    @event("planning.Excluded", order_per=("trip_id", "item"))
    class Excluded(EventContract):
        trip_id: int
        item: str = Field(exclude=True)  # left out of the data, and still part of the key

    assert key_of(Excluded(trip_id=1, item="hotel")) == '[1,"hotel"]'


def test_a_key_of_two_fields_with_a_field_serialized_under_an_alias():
    @event("planning.Aliased", order_per=("trip_id", "day"))
    class Aliased(EventContract):
        model_config = ConfigDict(serialize_by_alias=True)
        trip_id: int = Field(alias="tripId")
        day: date

    assert (
        key_of(Aliased(tripId=1, day=date(2027, 5, 10))) == '[1,"2027-05-10"]'
    )  # a JSON value each


def test_a_key_of_several_fields_names_two_or_more_different_fields_each_with_a_value():
    for order_per in (("trip_id",), ("trip_id", "trip_id")):
        with pytest.raises(
            TypeError, match="one field, or a tuple of two or more different fields"
        ):

            @event("planning.Something", order_per=order_per)
            class Something(EventContract):
                trip_id: int

    with pytest.raises(TypeError, match="Something.item may be missing or null"):

        @event("planning.Something", order_per=("trip_id", "item"))
        class Something(EventContract):
            trip_id: int
            item: int | None


def test_the_function_form_binds_a_class_you_do_not_own():
    class TheirRequest(BaseModel):
        trip_id: str

    bound = event(TheirRequest, "planning.PlanRequested", order_per="trip_id")
    request = bound(trip_id="trip-1")

    assert isinstance(request, TheirRequest)  # the agent still receives its own class
    assert isinstance(request, EventContract)
    assert binding_of(bound).type == "planning.PlanRequested"
    assert binding_of(TheirRequest) is None  # the original is left as it was


def test_an_unset_optional_field_is_left_out_of_the_published_data():
    class Budget(BaseModel):
        amount: float
        note: str | None = None

    @event("planning.Asked", order_per="trip_id")
    class Asked(EventContract):
        trip_id: str
        budget: Budget | None  # required, so published, null included
        room_type: str | None = None  # optional, so left out while unset

    assert data_of(Asked(trip_id="t-1", budget=None)) == {"trip_id": "t-1", "budget": None}
    stated = Asked(trip_id="t-1", budget=Budget(amount=2800), room_type="double")
    assert data_of(stated) == {
        "trip_id": "t-1",
        "budget": {"amount": 2800.0},
        "room_type": "double",
    }
    assert Asked.model_validate(data_of(stated)) == stated  # nothing is lost on the way


def test_a_contracts_meanings_are_its_docstrings_and_descriptions_as_text():
    class Budget(BaseModel):
        """An amount in one currency."""

        amount: float
        currency: str = Field(description="ISO 4217 code, such as USD.")

    class Person(BaseModel):  # nothing is said about it, so it has no lines of its own
        age: int

    @event("planning.Asked", order_per="trip_id")
    class Asked(EventContract):
        """Someone asks for a plan."""

        trip_id: str
        note: str | None  # a plain value with no description is left out
        budget: Budget | None = Field(description="Null means no limit.")
        people: list[Person]

    assert meanings_of(Asked).splitlines() == [
        "Asked: Someone asks for a plan.",
        "  budget (Budget or null): Null means no limit.",
        "  people (list of Person)",  # named, so the way to the class is stated
        "Budget: An amount in one currency.",
        "  currency: ISO 4217 code, such as USD.",
    ]


def test_the_only_default_a_contract_may_have_is_none():
    class Room(BaseModel):
        beds: int = 2

    with pytest.raises(TypeError, match="Asked.priority has a default"):

        @event("planning.Asked")
        class Asked(EventContract):
            priority: str = "normal"

    with pytest.raises(TypeError, match="Room.beds has a default"):

        @event("planning.Stayed")
        class Stayed(EventContract):
            rooms: list[Room]  # a class inside a contract is part of the contract


class RoomOfTwo(BaseModel):
    beds: int = 2


type Rooms = list[RoomOfTwo] | None
RoomsByCall = TypeAliasType("RoomsByCall", list[RoomOfTwo] | None)
type Caused = ContextAttributes | None


@dataclasses.dataclass
class Bed:
    kind: str = "double"


@pydantic_dataclass
class Cot:
    size: str = "small"


class Pillows(TypedDict):
    count: int


@pytest.mark.parametrize(
    ("annotation", "named"),
    [
        (Rooms, "RoomOfTwo.beds"),
        (RoomsByCall, "RoomOfTwo.beds"),
        (Caused, "ContextAttributes.specversion"),
        (list[Bed], "Bed.kind"),
        (Cot | None, "Cot.size"),
    ],
    ids=["a type statement", "a TypeAliasType", "the attributes behind an alias",
         "a plain dataclass", "a Pydantic dataclass"],
)  # fmt: skip
def test_a_default_is_found_through_every_form_validation_opens(annotation, named):
    """The data of a dataclass is published without its defaults too (``exclude_defaults``)."""
    with pytest.raises(TypeError, match=f"{named} has a default"):
        event(create_model("Asked", __base__=EventContract, held=(annotation, ...)), "planning.Asked")  # fmt: skip


def test_a_typed_dictionary_and_the_events_own_attributes_and_type_hold_no_default_to_refuse():
    @event("planning.Asked")
    class Asked(EventContract):
        pillows: Pillows | None  # a typed dictionary has no default

    assert binding_of(Asked).type == "planning.Asked"


def test_an_event_class_nested_in_an_events_data_is_refused_by_its_type():
    """Its type is a default, left out of the published data, and its attributes keep
    undeclared fields, which a tolerant read drops."""

    @event("planning.Inner")
    class Inner(EventContract):
        note: str

    with pytest.raises(TypeError, match="Inner.event_type has a default"):

        @event("planning.Outer")
        class Outer(EventContract):
            inner: Inner


def test_a_class_whose_annotations_did_not_resolve_is_refused_at_binding():
    """Its nested classes cannot be read, and no class seen would pass for a clean one."""
    with pytest.raises(TypeError, match="Asked has annotations that did not resolve"):

        @event("planning.Asked")
        class Asked(EventContract):
            later: "DeclaredNowhere"  # noqa: F821


# --- the refusal of an undeclared field


def test_every_event_class_refuses_an_undeclared_field_however_it_is_built():
    @event("planning.Asked")
    class Asked(EventContract):  # nothing declared: the base refuses
        note: str

    builds = [
        lambda: Asked(note="n", floor=3),
        lambda: Asked.model_validate({"note": "n", "floor": 3}),
        lambda: Asked.model_validate_json('{"note": "n", "floor": 3}'),
        lambda: Nothing(reason="no room", floor=3),
    ]
    for build in builds:
        with pytest.raises(ValidationError) as refused:
            build()
        (error,) = refused.value.errors()
        assert (error["type"], error["loc"]) == ("extra_forbidden", ("floor",))


def test_the_function_form_binds_a_class_to_refuse_an_undeclared_field():
    class Theirs(BaseModel):  # no configuration of its own
        trip_id: int

    bound = event(Theirs, "planning.Theirs")

    with pytest.raises(ValidationError, match="floor"):
        bound(trip_id=1, floor=3)
    assert Theirs(trip_id=1, floor=3).trip_id == 1  # the original is left as it was


@pytest.mark.parametrize("rule", ["allow", "ignore"])
def test_a_class_declaring_another_rule_for_an_undeclared_field_is_refused_at_binding(rule):
    with pytest.raises(TypeError, match=f"Asked declares extra={rule!r}"):

        @event("planning.Asked")
        class Asked(EventContract, extra=rule):
            note: str

    class Theirs(BaseModel, extra=rule):
        trip_id: int

    with pytest.raises(TypeError, match=f"Theirs declares extra={rule!r}"):
        event(Theirs, "planning.Theirs")


def test_nothing_is_an_answer_with_a_reason():
    assert Nothing(reason="no advisories affect a reserved destination").event_type == "nothing"
    assert binding_of(Nothing) is None  # it is never published


# --- the order handed at publish


@event("planning.ItemAsked", order_per=stated)
class ItemAsked(EventContract):
    """A class with its order handed by its publisher at the publish."""

    words: str


def test_a_class_may_declare_that_its_order_is_handed_at_publish():
    assert binding_of(ItemAsked).order_per is stated


def test_the_key_of_a_class_whose_order_is_handed_is_never_read_from_its_fields():
    with pytest.raises(TypeError, match="ItemAsked"):
        key_of(ItemAsked(words="a quiet hotel"))  # never None, which would read as no order


def test_the_key_of_values_handed_is_the_key_of_the_same_values_held_in_fields():
    @event("planning.Held", order_per=("first", "second"))
    class Held(EventContract):
        first: int | str
        second: int | str

    @event("planning.One", order_per="only")
    class One(EventContract):
        only: int | str

    pairs = [(42, 1), ("a,b", "c:d"), ('say "hi"', 7), ("Å", "ß"), (0, "")]
    for pair in pairs:
        assert render_key(pair).encode() == key_of(Held(first=pair[0], second=pair[1])).encode()
    for value in (42, "a lane", "a,b", 'q"', "Å"):
        assert render_key((value,)).encode() == key_of(One(only=value)).encode()
    assert render_key((42, 1)) == "[42,1]"


def test_a_key_of_one_text_equal_to_the_key_of_several_values_is_one_lane():
    """No reader takes a key apart, so the two share a lane, as two fields would."""
    assert render_key(("[42,1]",)) == render_key((42, 1))


@pytest.mark.parametrize(
    "values",
    [[42, 1], 42, "42", (), (True, 1), (1, False), (None,), (1.5,), ((42, 1),), ("",)],
    ids=["a list", "a bare int", "a bare text", "empty", "a bool", "a bool second",
         "None", "a float", "a nested tuple", "an empty text alone"],
)  # fmt: skip
def test_values_with_no_key_are_refused(values):
    with pytest.raises(TypeError, match="order_by"):
        render_key(values)
