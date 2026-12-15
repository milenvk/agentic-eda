"""The state class of a message: its channel and its direction are each one of their literals,
and its time is aware; a message of the Front Desk names its parts, code's texts and the model's
words, and a message of the customer names none."""

from datetime import UTC, datetime

import pytest
from front_desk.messages import Message
from pydantic import ValidationError

STORED = {
    "customer_id": 1,
    "seq": 1,
    "created_at": datetime(2027, 2, 1, 9, 30, tzinfo=UTC),
    "channel": "chat",
    "direction": "inbound",
    "content": "Lisbon in March?",
    "correlation_id": "workflow-1",
}


PARTS = {
    "code_parts": [
        {
            "tool": "confirm_selection",
            "arguments": {},
            "text": "Passed on to the booking desk: your choice of option 1 of proposal 79K4LU-1.",
        }
    ],
    "model_words": "Thanks, the answer follows here.",
}


def test_a_message_holds_its_fields():
    assert Message.model_validate(STORED).model_dump() == {
        **STORED,
        "code_parts": None,
        "model_words": None,
    }


def test_a_message_of_the_front_desk_holds_its_parts():
    sent = {**STORED, "direction": "outbound", **PARTS}
    assert Message.model_validate(sent).model_dump() == sent


@pytest.mark.parametrize(
    "parts",
    [
        {"code_parts": [], "model_words": "Noted."},
        {"code_parts": PARTS["code_parts"], "model_words": None},
        {"code_parts": None, "model_words": ""},
    ],
)
def test_a_message_of_the_front_desk_holds_code_texts_or_the_models_words(parts):
    assert Message.model_validate({**STORED, "direction": "outbound", **parts})


@pytest.mark.parametrize(
    "parts",
    [{}, {"code_parts": [], "model_words": None}, {"code_parts": None, "model_words": None}],
)
def test_a_message_of_the_front_desk_naming_no_part_is_refused(parts):
    """So a writer of the Front Desk's messages cannot leave the parts out, and the message
    read as wholly the model's words."""
    with pytest.raises(ValidationError, match="code's texts or the model's words"):
        Message.model_validate({**STORED, "direction": "outbound", **parts})


@pytest.mark.parametrize(
    "parts", [{"model_words": "Hello."}, {"code_parts": []}, {"code_parts": PARTS["code_parts"]}]
)
def test_a_message_of_the_customer_naming_a_part_is_refused(parts):
    with pytest.raises(ValidationError, match="message of the customer"):
        Message.model_validate({**STORED, **parts})


@pytest.mark.parametrize(
    "field, value",
    [
        ("channel", "portal"),
        ("channel", "phone"),
        ("direction", "sideways"),
        ("direction", "both"),
    ],
)
def test_a_channel_or_a_direction_outside_its_literals_is_refused(field, value):
    with pytest.raises(ValidationError):
        Message.model_validate({**STORED, field: value})


def test_a_time_with_no_offset_is_refused():
    with pytest.raises(ValidationError):
        Message.model_validate({**STORED, "created_at": datetime(2027, 2, 1, 9, 30)})


def test_each_channel_and_direction_of_the_literals_is_held():
    for channel in ("chat", "email", "sms"):
        for direction in ("inbound", "outbound"):
            parts = PARTS if direction == "outbound" else {}
            held = Message.model_validate(
                {**STORED, "channel": channel, "direction": direction, **parts}
            )
            assert (held.channel, held.direction) == (channel, direction)
