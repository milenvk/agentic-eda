"""Unit tests for the customer context's contracts: their keys and their fields."""

from typing import Literal, get_args

import pytest
from pydantic import ValidationError

from agentic_eda.contracts import NOT_DATA, binding_of, data_of, key_of
from travel_agency import event_types
from travel_agency.events import customer
from travel_agency.events.customer import (
    Channel,
    ChatCustomerSent,
    ChatFrontDeskSent,
    MessageReceived,
)

SENT = {"customer_id": 7, "client_msg_id": "c-1", "text": "Two weeks in Lisbon in May."}
RECEIVED = {"customer_id": 7, "seq": 3, "channel": "chat"}
FRONT_DESK = {"customer_id": 7, "seq": 4, "text": "Which dates suit you?"}


def fields_of(cls) -> dict[str, object]:
    """The fields of a class holding its data, each with its type, the envelope's attributes
    left out."""
    return {
        name: field.annotation for name, field in cls.model_fields.items() if name not in NOT_DATA
    }


def test_the_customer_context_has_exactly_its_three_events():
    declared = {
        cls
        for cls in vars(customer).values()
        if isinstance(cls, type) and cls.__module__ == customer.__name__
    }
    assert declared == {ChatCustomerSent, MessageReceived, ChatFrontDeskSent}


@pytest.mark.parametrize(
    "cls, event_type",
    [
        (ChatCustomerSent, event_types.CHAT_CUSTOMER_SENT),
        (MessageReceived, event_types.MESSAGE_RECEIVED),
        (ChatFrontDeskSent, event_types.CHAT_FRONT_DESK_SENT),
    ],
)
def test_each_contract_is_bound_to_its_type_in_the_customer_context(cls, event_type):
    assert binding_of(cls).type == event_type == f"customer.{cls.__name__}"


@pytest.mark.parametrize(
    "cls, fields",
    [(ChatCustomerSent, SENT), (MessageReceived, RECEIVED), (ChatFrontDeskSent, FRONT_DESK)],
)
def test_every_message_of_one_customer_is_keyed_by_the_customer(cls, fields):
    assert binding_of(cls).order_per == "customer_id"
    assert key_of(cls(**fields)) == "7"


def test_a_customers_message_holds_the_customer_the_pages_own_id_and_the_words():
    assert fields_of(ChatCustomerSent) == {"customer_id": int, "client_msg_id": str, "text": str}
    assert data_of(ChatCustomerSent(**SENT)) == SENT


def test_the_storing_of_a_message_holds_no_text_only_its_place_in_the_conversation_and_its_channel():
    assert fields_of(MessageReceived) == {"customer_id": int, "seq": int, "channel": Channel}
    assert data_of(MessageReceived(**RECEIVED)) == RECEIVED


def test_one_event_announces_a_stored_message_of_every_channel_and_of_no_other():
    assert get_args(Channel) == ("chat", "email", "sms")
    for channel in get_args(Channel):
        assert MessageReceived(**{**RECEIVED, "channel": channel}).channel == channel
    with pytest.raises(ValidationError, match="channel"):
        MessageReceived(**{**RECEIVED, "channel": "fax"})


def test_a_message_of_the_front_desk_holds_the_customer_its_place_the_text_and_its_kind():
    assert fields_of(ChatFrontDeskSent) == {
        "customer_id": int,
        "seq": int,
        "text": str,
        "kind": Literal["agent", "record"] | None,
    }
    for kind in ("agent", "record"):
        held = {**FRONT_DESK, "kind": kind}
        assert data_of(ChatFrontDeskSent(**held)) == held


def test_an_entry_published_before_its_kind_still_validates_and_names_none():
    """The field is additive: an event published before it holds no kind, and its data leaves
    the field out where it is None."""
    assert ChatFrontDeskSent(**FRONT_DESK).kind is None
    assert data_of(ChatFrontDeskSent(**FRONT_DESK)) == FRONT_DESK
    with pytest.raises(ValidationError):
        ChatFrontDeskSent(**FRONT_DESK, kind="run")


@pytest.mark.parametrize(
    "cls, fields",
    [(ChatCustomerSent, SENT), (MessageReceived, RECEIVED), (ChatFrontDeskSent, FRONT_DESK)],
)
def test_every_field_is_required_and_none_has_a_default(cls, fields):
    optional = {name for name in fields_of(cls) if not cls.model_fields[name].is_required()}
    assert optional == ({"kind"} if cls is ChatFrontDeskSent else set())
    for name in fields:
        assert cls.model_fields[name].is_required(), name
        with pytest.raises(ValidationError, match=name):
            cls(**{key: value for key, value in fields.items() if key != name})


def test_the_customer_is_a_number_and_a_message_is_text():
    with pytest.raises(ValidationError):
        ChatCustomerSent(**{**SENT, "customer_id": "seven"})
    with pytest.raises(ValidationError):
        ChatFrontDeskSent(**{**FRONT_DESK, "text": None})


def test_each_request_sent_has_one_desk_named_by_the_shared_values():
    """The values of a request sent and of its desk are the customer context's, read by the Front
    Desk for its `sent` items and by the chat channel for its markers: each request has one
    desk."""
    assert set(customer.SENT_TO) == set(get_args(customer.RequestSent))
    assert set(customer.SENT_TO.values()) == set(get_args(customer.Desk))
    assert customer.SENT_TO == {
        "new_trip": "booking_desk",
        "trip_change": "booking_desk",
        "suggestion_taken": "booking_desk",
        "proposal_rejection": "booking_desk",
        "ideas": "destination_desk",
        "help": "support_desk",
    }
    assert customer.__annotations__["SENT_TO"] == dict[customer.RequestSent, customer.Desk]


def test_a_quoted_part_names_a_desk_or_the_request_as_its_source():
    """The source of a quoted part is one of the desks, for a text of a desk's fact, or the
    request, for a party's name in the record of what was sent: no desk is named `request`."""
    assert set(get_args(customer.Source)) == {*get_args(customer.Desk), "request"}
    assert "request" not in get_args(customer.Desk)


def test_a_quoted_part_says_of_a_wish_that_it_is_not_met_and_nothing_else():
    """No value says that a wish is met: the Booking agent names the wishes not met alone, and a
    wish it leaves unnamed is no statement that the wish is met."""
    assert get_args(customer.WishShown) == ("not_met",)
