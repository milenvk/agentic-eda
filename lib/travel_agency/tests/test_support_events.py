"""Unit tests for the support context's contracts: a request for help, and its resolution."""

import pytest
from pydantic import ValidationError

from agentic_eda.contracts import NOT_DATA, binding_of, data_of, key_of
from travel_agency import event_types
from travel_agency.events import support
from travel_agency.events.support import SupportRequested, SupportTicketResolved

REQUESTED = {
    "ticket_id": "sup-1",
    "customer_id": 7,
    "trip_id": 42,
    "summary": "A receipt for the hotel",
    "details": "The receipt of the stay in Lisbon is needed for an expense claim.",
}
RESOLVED = {"ticket_id": "sup-1", "customer_id": 7, "trip_id": 42, "resolution": "Sent by email."}


def fields_of(cls) -> dict[str, object]:
    """The fields of an event class holding its data, each with its type, the envelope's
    attributes left out."""
    return {
        name: field.annotation for name, field in cls.model_fields.items() if name not in NOT_DATA
    }


def test_the_support_context_has_exactly_its_two_events():
    declared = {
        cls
        for cls in vars(support).values()
        if isinstance(cls, type) and cls.__module__ == support.__name__
    }
    assert declared == {SupportRequested, SupportTicketResolved}


def test_each_contract_is_bound_to_its_type_and_keyed_by_the_ticket():
    assert binding_of(SupportRequested).type == event_types.SUPPORT_REQUESTED
    assert binding_of(SupportTicketResolved).type == event_types.SUPPORT_TICKET_RESOLVED
    assert event_types.SUPPORT_REQUESTED == "support.SupportRequested"
    assert event_types.SUPPORT_TICKET_RESOLVED == "support.SupportTicketResolved"
    for cls, fields in ((SupportRequested, REQUESTED), (SupportTicketResolved, RESOLVED)):
        assert binding_of(cls).order_per == "ticket_id"
        assert key_of(cls(**fields)) == "sup-1"


def test_each_contract_holds_its_fields_and_no_other():
    ticket = {"ticket_id": str, "customer_id": int, "trip_id": int | None}
    assert fields_of(SupportRequested) == ticket | {"summary": str, "details": str}
    assert fields_of(SupportTicketResolved) == ticket | {"resolution": str}
    assert data_of(SupportRequested(**REQUESTED)) == REQUESTED
    assert data_of(SupportTicketResolved(**RESOLVED)) == RESOLVED


@pytest.mark.parametrize("cls, fields", [(SupportRequested, REQUESTED), (SupportTicketResolved, RESOLVED)])  # fmt: skip
def test_a_ticket_may_name_no_trip_and_then_the_trip_is_left_out_of_the_data(cls, fields):
    """The one optional field defaults to None, the only default allowed by the contract rule."""
    assert cls.model_fields["trip_id"].default is None
    without = cls(**{key: value for key, value in fields.items() if key != "trip_id"})
    assert without.trip_id is None
    assert "trip_id" not in data_of(without)


@pytest.mark.parametrize("cls, fields", [(SupportRequested, REQUESTED), (SupportTicketResolved, RESOLVED)])  # fmt: skip
def test_every_field_but_the_trip_is_required(cls, fields):
    for name in fields_of(cls).keys() - {"trip_id"}:
        assert cls.model_fields[name].is_required(), name
        with pytest.raises(ValidationError, match=name):
            cls(**{key: value for key, value in fields.items() if key != name})
