"""What a channel reads of the Front Desk's: the parts of a record and the requests sent of an
entry, from a stored row's fields, and an event announcing an entry."""

import pytest
from agentic_eda.broker import InvalidEventFormat, WireEvent
from pydantic import ValidationError
from travel_agency.conversation import Part, SentItem, parts_of, read, sent_of
from travel_agency.events.customer import MessageReceived


def test_a_records_parts_are_read_by_their_fields_and_a_field_of_a_later_build_is_left_out():
    row = {
        "parts": [
            {"text": "Option 1.", "quoted_from": None, "wish": None},
            {"text": "a quiet room", "quoted_from": "booking_desk", "wish": "not_met"},
            {"text": "Anna", "quoted_from": "request", "colour": "red"},
            {"text": "Answer yes.", "quoted_from": None, "ask": "confirm_choice"},
        ]
    }
    assert parts_of(row) == [
        Part(text="Option 1."),
        Part(text="a quiet room", quoted_from="booking_desk", wish="not_met"),
        Part(text="Anna", quoted_from="request"),
        Part(text="Answer yes.", ask="confirm_choice"),
    ]


@pytest.mark.parametrize(
    "field, value", [("quoted_from", "a_new_desk"), ("wish", "met"), ("ask", "pay")]
)
def test_a_part_naming_a_source_a_mark_or_an_ask_outside_the_contracts_raises(field, value):
    with pytest.raises(ValidationError, match=field):
        parts_of({"parts": [{"text": "Hello.", field: value}]})


def test_the_requests_sent_are_read_by_their_fields_and_name_no_event():
    row = {
        "sent": [
            {
                "desk": "booking_desk",
                "request": "trip_change",
                "reference": "K7M2QX",
                "event_type": "booking.TripChangeRequested",
                "event_id": "event-1",
            },
            {"desk": "destination_desk", "request": "ideas", "reference": None},
        ]
    }
    changed, ideas = sent_of(row)
    assert changed.model_dump() == {
        "desk": "booking_desk",
        "request": "trip_change",
        "reference": "K7M2QX",
    }
    assert ideas == SentItem(desk="destination_desk", request="ideas")


def test_a_request_sent_to_another_desk_than_its_own_raises():
    with pytest.raises(ValidationError, match="ideas is sent to the destination_desk"):
        sent_of({"sent": [{"desk": "booking_desk", "request": "ideas"}]})


def event(**data) -> WireEvent:
    return WireEvent(
        id="e-1",
        type="customer.MessageReceived",
        source="FrontDesk",
        correlationid="flow-1",
        partitionkey="1",
        data=data,
    )


def test_an_event_of_the_front_desk_is_read_with_a_field_of_a_later_build_ignored():
    held = read(MessageReceived, event(customer_id=1, seq=3, channel="sms", mood="calm"))
    assert held == MessageReceived(customer_id=1, seq=3, channel="sms")


def test_an_event_holding_no_message_is_an_invalid_event():
    with pytest.raises(InvalidEventFormat, match="customer.MessageReceived e-1 holds no message"):
        read(MessageReceived, event(customer_id=1))
