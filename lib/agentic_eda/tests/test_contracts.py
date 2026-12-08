"""Unit tests for the @event binding: a class, its type on the wire, and its ordering."""

from datetime import date

import pytest
from examples import (
    ITINERARY_PROPOSED,
    ITINERARY_REQUESTED,
    REQUEST,
    ItineraryProposed,
    ItineraryRequested,
)
from pydantic import BaseModel, ConfigDict

from pydantic import Field

from agentic_eda.contracts import (
    EventContract,
    Nothing,
    binding_of,
    data_of,
    event,
    key_of,
    meanings_of,
)

def test_the_decorator_binds_a_class_to_its_type_and_its_ordering():
    binding = binding_of(ItineraryProposed)
    assert binding.type == ITINERARY_PROPOSED
    assert binding.order_per == "trip_id"
    assert binding_of(ItineraryRequested).type == ITINERARY_REQUESTED


def test_an_instance_carries_its_class_binding():
    assert binding_of(ItineraryRequested.model_validate(REQUEST)).order_per == "trip_id"


def test_the_binding_adds_the_discriminator_a_union_needs():
    assert ItineraryProposed.model_fields["event_type"].default == ITINERARY_PROPOSED


def test_a_model_is_never_asked_to_fill_the_attributes():
    assert "attributes_" not in ItineraryProposed.model_json_schema()["properties"]
    assert ItineraryRequested.model_validate(REQUEST).attributes_ is None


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
    assert key_of(ItineraryRequested.model_validate(REQUEST)) == "trip-1"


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

    assert key_of(Aliased(tripId=1, day=date(2027, 5, 10))) == '[1,"2027-05-10"]'  # a JSON value each


def test_a_key_of_several_fields_names_two_or_more_different_fields_each_with_a_value():
    for order_per in (("trip_id",), ("trip_id", "trip_id")):
        with pytest.raises(TypeError, match="one field, or a tuple of two or more different fields"):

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

    bound = event(TheirRequest, "planning.ItineraryRequested", order_per="trip_id")
    request = bound(trip_id="trip-1")

    assert isinstance(request, TheirRequest)  # the agent still receives its own class
    assert isinstance(request, EventContract)
    assert binding_of(bound).type == "planning.ItineraryRequested"
    assert binding_of(TheirRequest) is None  # the original is left as it was


def test_an_unset_optional_field_is_left_out_of_the_published_data():
    class Budget(BaseModel):
        amount: float
        note: str | None = None

    @event("planning.Asked", order_per="trip_id")
    class Asked(EventContract):
        trip_id: str
        budget: Budget | None  # required, so published, null included
        car_class: str | None = None  # optional, so left out while unset

    assert data_of(Asked(trip_id="t-1", budget=None)) == {"trip_id": "t-1", "budget": None}
    stated = Asked(trip_id="t-1", budget=Budget(amount=2800), car_class="compact")
    assert data_of(stated) == {
        "trip_id": "t-1",
        "budget": {"amount": 2800.0},
        "car_class": "compact",
    }
    assert Asked.model_validate(data_of(stated)) == stated  # nothing is lost on the way


def test_a_contracts_meanings_are_its_docstrings_and_descriptions_as_text():
    class Budget(BaseModel):
        """An amount in one currency."""

        amount: float
        currency: str = Field(description="ISO 4217 code, such as USD.")

    class Traveller(BaseModel):  # nothing is said about it, so it has no lines of its own
        age: int

    @event("planning.Asked", order_per="trip_id")
    class Asked(EventContract):
        """Someone asks for a plan."""

        trip_id: str
        note: str | None  # a plain value with no description is left out
        budget: Budget | None = Field(description="Null means no limit.")
        travellers: list[Traveller]

    assert meanings_of(Asked).splitlines() == [
        "Asked: Someone asks for a plan.",
        "  budget (Budget or null): Null means no limit.",
        "  travellers (list of Traveller)",  # named, so the way to the class is stated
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


def test_nothing_is_an_answer_with_a_reason():
    assert Nothing(reason="no advisories affect a reserved destination").event_type == "nothing"
    assert binding_of(Nothing) is None  # it is never published
