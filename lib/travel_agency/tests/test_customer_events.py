"""Unit tests for the customer context's contracts: their keys and their fields."""

from typing import Literal, get_args

import pytest
from pydantic import ValidationError

from agentic_eda.contracts import NOT_DATA, EventContract, binding_of, data_of, key_of
from travel_agency import event_types
from travel_agency.events import customer
from travel_agency.events.customer import (
    Channel,
    ChatCustomerSent,
    ChatFrontDeskSent,
    MessageReceived,
    SmsCustomerSent,
    SmsFrontDeskSent,
)

SENT = {"customer_id": 7, "client_msg_id": "c-1", "text": "Two weeks in Lisbon in May."}
RECEIVED = {"customer_id": 7, "seq": 3, "channel": "chat"}
FRONT_DESK = {"customer_id": 7, "seq": 4, "text": "Which dates suit you?"}
TEXTED = {
    "customer_id": 7,
    "message_id": "m-1",
    "from_phone": "+14155550101",
    "text": "And a hotel near the river.",
}
TEXTED_BACK = {
    "customer_id": 7,
    "seq": 6,
    "to_phone": "+14155550101",
    "text": "The booking desk has it.",
    "kind": "agent",
}
CONTRACTS = [
    (ChatCustomerSent, SENT),
    (SmsCustomerSent, TEXTED),
    (MessageReceived, RECEIVED),
    (ChatFrontDeskSent, FRONT_DESK),
    (SmsFrontDeskSent, TEXTED_BACK),
]


def fields_of(cls) -> dict[str, object]:
    """The fields of a class holding its data, each with its type, the envelope's attributes
    left out."""
    return {
        name: field.annotation for name, field in cls.model_fields.items() if name not in NOT_DATA
    }


def test_the_customer_context_has_exactly_its_five_events():
    declared = {
        cls
        for cls in vars(customer).values()
        if isinstance(cls, type)
        and issubclass(cls, EventContract)
        and cls.__module__ == customer.__name__
    }
    assert declared == {cls for cls, _ in CONTRACTS}


@pytest.mark.parametrize(
    "cls, event_type",
    [
        (ChatCustomerSent, event_types.CHAT_CUSTOMER_SENT),
        (SmsCustomerSent, event_types.SMS_CUSTOMER_SENT),
        (MessageReceived, event_types.MESSAGE_RECEIVED),
        (ChatFrontDeskSent, event_types.CHAT_FRONT_DESK_SENT),
        (SmsFrontDeskSent, event_types.SMS_FRONT_DESK_SENT),
    ],
)
def test_each_contract_is_bound_to_its_type_in_the_customer_context(cls, event_type):
    assert binding_of(cls).type == event_type == f"customer.{cls.__name__}"


@pytest.mark.parametrize("cls, fields", CONTRACTS)
def test_every_message_of_one_customer_is_keyed_by_the_customer(cls, fields):
    assert binding_of(cls).order_per == "customer_id"
    assert key_of(cls(**fields)) == "7"


def test_a_customers_message_holds_the_customer_the_pages_own_id_and_the_words():
    assert fields_of(ChatCustomerSent) == {"customer_id": int, "client_msg_id": str, "text": str}
    assert data_of(ChatCustomerSent(**SENT)) == SENT


def test_a_text_holds_the_customer_the_gateways_own_id_the_phone_and_the_words():
    assert fields_of(SmsCustomerSent) == {
        "customer_id": int,
        "message_id": str,
        "from_phone": str,
        "text": str,
    }
    assert data_of(SmsCustomerSent(**TEXTED)) == TEXTED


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


def test_a_text_of_the_front_desk_holds_the_phone_too_and_always_its_kind():
    assert fields_of(SmsFrontDeskSent) == {
        "customer_id": int,
        "seq": int,
        "to_phone": str,
        "text": str,
        "kind": Literal["agent", "record"],
    }
    for kind in ("agent", "record"):
        held = {**TEXTED_BACK, "kind": kind}
        assert data_of(SmsFrontDeskSent(**held)) == held
    with pytest.raises(ValidationError):
        SmsFrontDeskSent(**{**TEXTED_BACK, "kind": "run"})


def test_an_entry_published_before_its_kind_still_validates_and_names_none():
    """The field is additive: an event published before it holds no kind, and its data leaves
    the field out where it is None."""
    assert ChatFrontDeskSent(**FRONT_DESK).kind is None
    assert data_of(ChatFrontDeskSent(**FRONT_DESK)) == FRONT_DESK
    with pytest.raises(ValidationError):
        ChatFrontDeskSent(**FRONT_DESK, kind="run")


@pytest.mark.parametrize("cls, fields", CONTRACTS)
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
    Desk for its `sent` items and by each channel for its markers: each request has one desk."""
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


def test_the_form_of_each_channel_built_is_declared_as_data_and_email_declares_none():
    """What a channel's reader takes: the most characters of the model's words, and how a fact's
    record is written. A channel not built yet declares no form."""
    assert {channel: form.model_dump() for channel, form in customer.FORMS.items()} == {
        "chat": {"reply_characters": None, "records": "full"},
        "sms": {"reply_characters": 480, "records": "brief"},
    }
    assert set(customer.FORMS) == set(get_args(Channel)) - {"email"}


@pytest.mark.parametrize(
    "form",
    [
        {"records": "full"},
        {"reply_characters": 480},
        {"reply_characters": 480, "records": "short"},
        {"reply_characters": 0, "records": "brief"},
    ],
)
def test_a_form_stating_no_limit_no_records_or_a_value_out_of_its_schema_is_refused(form):
    with pytest.raises(ValidationError):
        customer.Form(**form)


def test_a_part_asks_the_customer_to_confirm_a_choice_and_nothing_else():
    assert get_args(customer.Ask) == ("confirm_choice",)
