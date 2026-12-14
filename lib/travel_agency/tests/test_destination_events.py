"""Unit tests for the destination context's contracts: a request for ideas, and its answer."""

import pytest
from pydantic import ValidationError

from agentic_eda.contracts import NOT_DATA, binding_of, data_of, key_of
from travel_agency import event_types
from travel_agency.events import destination
from travel_agency.events.destination import (
    DestinationTheme,
    InspirationRequested,
    SuggestionPackReady,
)

REQUESTED = {
    "conversation_id": "conv-1",
    "customer_id": 7,
    "origin": "New York",
    "preferences": "somewhere warm with good food",
    "budget_usd": 3000,
}
THEME = {
    "title": "Food by the sea",
    "destination": "Lisbon",
    "highlights": "fresh fish, tiled streets, and warm evenings",
    "estimated_budget_usd": 2600,
}
READY = {"conversation_id": "conv-1", "customer_id": 7, "themes": [THEME]}


def fields_of(cls) -> dict[str, object]:
    """The fields of a class holding its data, each with its type, the envelope's attributes
    left out."""
    return {
        name: field.annotation for name, field in cls.model_fields.items() if name not in NOT_DATA
    }


def test_the_destination_context_has_exactly_its_two_events_and_the_theme():
    declared = {
        cls
        for cls in vars(destination).values()
        if isinstance(cls, type) and cls.__module__ == destination.__name__
    }
    assert declared == {InspirationRequested, SuggestionPackReady, DestinationTheme}


def test_each_contract_is_bound_to_its_type_and_keyed_by_the_conversation():
    assert binding_of(InspirationRequested).type == event_types.INSPIRATION_REQUESTED
    assert binding_of(SuggestionPackReady).type == event_types.SUGGESTION_PACK_READY
    assert event_types.INSPIRATION_REQUESTED == "destination.InspirationRequested"
    assert event_types.SUGGESTION_PACK_READY == "destination.SuggestionPackReady"
    for cls, fields in ((InspirationRequested, REQUESTED), (SuggestionPackReady, READY)):
        assert binding_of(cls).order_per == "conversation_id"
        assert key_of(cls(**fields)) == "conv-1"


def test_the_request_holds_where_from_what_is_wanted_and_a_budget_in_whole_dollars():
    assert fields_of(InspirationRequested) == {
        "conversation_id": str,
        "customer_id": int,
        "origin": str,
        "preferences": str,
        "budget_usd": int,
    }
    assert data_of(InspirationRequested(**REQUESTED)) == REQUESTED


def test_the_answer_holds_themes_each_with_a_place_and_an_estimate():
    assert fields_of(SuggestionPackReady) == {
        "conversation_id": str,
        "customer_id": int,
        "themes": list[DestinationTheme],
    }
    assert fields_of(DestinationTheme) == {
        "title": str,
        "destination": str,
        "highlights": str,
        "estimated_budget_usd": int,
    }
    ready = SuggestionPackReady(**READY)
    assert (ready.themes[0].destination, ready.themes[0].estimated_budget_usd) == ("Lisbon", 2600)
    assert data_of(ready) == READY


@pytest.mark.parametrize("cls, fields", [(InspirationRequested, REQUESTED), (SuggestionPackReady, READY)])  # fmt: skip
def test_every_field_is_required_and_none_has_a_default(cls, fields):
    for name in fields_of(cls):
        assert cls.model_fields[name].is_required(), name
        with pytest.raises(ValidationError, match=name):
            cls(**{key: value for key, value in fields.items() if key != name})
    for name, field in DestinationTheme.model_fields.items():
        assert field.is_required(), name
