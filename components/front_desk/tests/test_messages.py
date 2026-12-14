"""The state class of a message: its channel and its direction are each one of their literals,
and its time is aware."""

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


def test_a_message_holds_its_fields():
    assert Message.model_validate(STORED).model_dump() == STORED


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
            held = Message.model_validate({**STORED, "channel": channel, "direction": direction})
            assert (held.channel, held.direction) == (channel, direction)
