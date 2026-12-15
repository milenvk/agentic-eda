"""The state class of an entry of the conversation log: its channel and its direction are each
one of their literals, and its time is aware; each row has one `kind`, and holds the fields of
its kind alone: a customer's entry none, an `agent` entry its `sent` items, and a record its
type, its event, its reference and its parts, its `content` the parts as joined by code."""

import typing
from datetime import UTC, datetime

import pytest
from front_desk.messages import Message, Part, SentRequest, joined
from pydantic import ValidationError

STORED = {
    "customer_id": 1,
    "seq": 1,
    "created_at": datetime(2027, 2, 1, 9, 30, tzinfo=UTC),
    "channel": "chat",
    "direction": "inbound",
    "content": "Lisbon in March?",
    "correlation_id": "workflow-1",
    "kind": "customer",
}

SENT = {
    "desk": "booking_desk",
    "request": "trip_change",
    "reference": "79K4LU",
    "event_type": "booking.TripChangeRequested",
    "event_id": "6a1b4c2e-0000-5000-8000-000000000001",
}
AGENT = {**STORED, "direction": "outbound", "kind": "agent", "content": "Noted.", "sent": [SENT]}

PARTS = [
    {"text": "Proposal 79K4LU-1 is ready, with 1 option.\n\nOption 1: 1,234.00 USD."},
    {"text": "Riverside comfort", "quoted_from": "booking_desk"},
    {"text": "  Prices held until 3 February 2027 at 12:00 UTC."},
]
FACT = {
    **STORED,
    "direction": "outbound",
    "kind": "record",
    "record_type": "fact_received",
    "event_type": "booking.ProposalReady",
    "event_id": "event-1",
    "reference": "79K4LU-1",
    "parts": PARTS,
    "content": joined([Part.model_validate(part) for part in PARTS]),
}
AWAITING = {
    **FACT,
    "record_type": "choice_awaiting",
    "event_type": None,
    "event_id": None,
    "rank": 2,
}
CHOICE_SENT = {
    **FACT,
    "record_type": "choice_sent",
    "event_type": "booking.OptionSelectionRequested",
    "awaiting_seq": 4,
}
ENDED = {**FACT, "record_type": "choice_ended", "event_type": None, "event_id": None}
ENDED = {**ENDED, "reference": "79K4LU-1", "awaiting_seq": 4, "cause": "replaced"}
FAILED = {**FACT, "record_type": "turn_failed", "event_type": None, "event_id": None}
FAILED = {**FAILED, "reference": None, "parts": [PARTS[0]], "content": PARTS[0]["text"]}


@pytest.mark.parametrize("row", [STORED, AGENT, FACT, AWAITING, CHOICE_SENT, ENDED, FAILED])
def test_each_kind_holds_its_own_fields(row):
    held = Message.model_validate(row).model_dump(exclude_none=True)
    assert held == {key: value for key, value in row.items() if value is not None}


def test_the_content_of_a_record_is_its_parts_one_under_the_other_each_quoted_part_labelled():
    assert FACT["content"] == (
        "Proposal 79K4LU-1 is ready, with 1 option.\n\nOption 1: 1,234.00 USD.\n"
        "From the booking desk: Riverside comfort\n"
        "  Prices held until 3 February 2027 at 12:00 UTC."
    )


def test_a_row_with_no_kind_is_refused():
    """So every writer staging a row names its author."""
    with pytest.raises(ValidationError, match="kind"):
        Message.model_validate({key: value for key, value in STORED.items() if key != "kind"})


# Each mixed form of two authors in one row, or of the fields of another kind, is refused.
MIXED = [
    ("a customer's entry going out", {**STORED, "direction": "outbound"}),
    ("a customer's entry with sent items", {**STORED, "sent": []}),
    ("a customer's entry with parts", {**STORED, "parts": PARTS}),
    ("a customer's entry with a record's type", {**STORED, "record_type": "turn_failed"}),
    ("the model's words coming in", {**AGENT, "direction": "inbound"}),
    ("the model's words with no sent items", {**AGENT, "sent": None}),
    ("the model's words with parts", {**AGENT, "parts": PARTS}),
    ("the model's words with a record's type", {**AGENT, "record_type": "fact_received"}),
    ("the model's words with an event", {**AGENT, "event_id": "event-1"}),
    ("a record coming in", {**FACT, "direction": "inbound"}),
    ("a record with no type", {**FACT, "record_type": None}),
    ("a record with no parts", {**FACT, "parts": None}),
    ("a record with empty parts", {**FACT, "parts": [], "content": ""}),
    ("a record with sent items", {**FACT, "sent": []}),
    ("a record with words beside its parts", {**FACT, "content": FACT["content"] + "\nSure!"}),
    ("a record with its parts' words changed", {**FACT, "content": "Proposal 79K4LU-1."}),
    ("a fact with no event", {**FACT, "event_id": None}),
    ("a fact with no event type", {**FACT, "event_type": None}),
    ("a choice awaiting with an event", {**AWAITING, "event_id": "event-1"}),
    ("a choice awaiting with no rank", {**AWAITING, "rank": None}),
    ("a fact with a rank", {**FACT, "rank": 2}),
    ("a choice sent with no event", {**CHOICE_SENT, "event_id": None}),
    ("a choice sent naming no choice awaiting", {**CHOICE_SENT, "awaiting_seq": None}),
    ("a fact naming a choice awaiting", {**FACT, "awaiting_seq": 4}),
    ("a choice ended with no cause", {**ENDED, "cause": None}),
    ("a choice sent with a cause", {**CHOICE_SENT, "cause": "replaced"}),
    ("a choice ended with an event", {**ENDED, "event_id": "event-1"}),
    ("a turn failed with an event", {**FAILED, "event_id": "event-1"}),
    ("a turn failed naming a trip", {**FAILED, "reference": "79K4LU"}),
]


@pytest.mark.parametrize("named, row", MIXED, ids=[named for named, _ in MIXED])
def test_each_mixed_form_is_refused(named, row):
    with pytest.raises(ValidationError):
        Message.model_validate(row)


def test_a_quoted_part_holds_one_line():
    for broken in ("two\nlines", "two\rlines", "two lines"):
        with pytest.raises(ValidationError, match="one line"):
            Part(text=broken, quoted_from="booking_desk")
    assert Part(text="code's\n\nlines").text == "code's\n\nlines"


def test_a_sent_item_holds_no_free_text():
    """Its only `str` fields are its reference and its event's type and id; the desk and the
    request are enumerated values, read from the class's schema."""
    strings = {
        name
        for name, field in SentRequest.model_fields.items()
        if str in (typing.get_args(field.annotation) or (field.annotation,))
    }
    assert strings == {"reference", "event_type", "event_id"}
    for name in ("desk", "request"):
        assert typing.get_origin(SentRequest.model_fields[name].annotation) is typing.Literal
    with pytest.raises(ValidationError):
        SentRequest.model_validate({**SENT, "desk": "Passed on to the booking desk"})
    with pytest.raises(ValidationError):
        SentRequest.model_validate({**SENT, "request": "anything"})


@pytest.mark.parametrize(
    "field, value",
    [
        ("channel", "portal"),
        ("channel", "phone"),
        ("direction", "sideways"),
        ("direction", "both"),
        ("kind", "run"),
        ("kind", "model"),
    ],
)
def test_a_channel_a_direction_or_a_kind_outside_its_literals_is_refused(field, value):
    with pytest.raises(ValidationError):
        Message.model_validate({**STORED, field: value})


def test_a_time_with_no_offset_is_refused():
    with pytest.raises(ValidationError):
        Message.model_validate({**STORED, "created_at": datetime(2027, 2, 1, 9, 30)})


def test_each_channel_of_the_literals_is_held_in_each_kind():
    for channel in ("chat", "email", "sms"):
        for row in (STORED, AGENT, FACT):
            held = Message.model_validate({**row, "channel": channel})
            assert (held.channel, held.kind) == (channel, row["kind"])
