"""Unit tests for the envelope's rules: an effect's correlation and cause, and the credential."""

import pytest

from agentic_eda import envelope
from agentic_eda.broker import WireEvent
from agentic_eda.envelope import ContextAttributes, caused_by, correlation_of


def attributes(**extensions) -> ContextAttributes:
    return ContextAttributes(id="event-1", type="booking.TripRequested", source="s", **extensions)


def wire_event(**extensions) -> WireEvent:
    return WireEvent(id="event-1", type="booking.TripRequested", source="s", data={}, **extensions)


@pytest.fixture(params=[attributes, wire_event], ids=["the attributes", "the wire event"])
def cause(request):
    return request.param


def test_an_effect_keeps_the_correlation_of_its_cause(cause):
    assert correlation_of(cause(correlationid="journey-1")) == "journey-1"


def test_an_effect_of_a_cause_without_a_correlation_starts_one_at_the_causes_id(cause):
    assert correlation_of(cause()) == "event-1"


def test_a_correlation_is_kept_as_the_cause_carries_it_even_empty(cause):
    """Only an absent correlation starts a workflow: an empty one is carried as it is."""
    assert correlation_of(cause(correlationid="")) == ""


def test_a_correlation_of_another_kind_than_text_is_kept_as_its_text(cause):
    assert correlation_of(cause(correlationid=7)) == "7"


def test_an_effect_is_caused_by_its_cause_and_keeps_its_correlation(cause):
    assert caused_by(cause(correlationid="journey-1")) == {
        "correlationid": "journey-1",
        "causationid": "event-1",
    }
    assert caused_by(cause()) == {"correlationid": "event-1", "causationid": "event-1"}


def test_the_identity_token_is_named_by_its_attribute_on_the_wire():
    assert envelope.IDENTITY_TOKEN == "identitytoken"
