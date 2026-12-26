"""The state class of an entry of the conversation log: its channel and its direction are each
one of their literals, and its time is aware; each row has one `kind`, and holds the fields of
its kind alone: a customer's entry none, an `agent` entry its `sent` items and the messages
answered by its turn, and a record its type, its event, its reference and its parts, its
`content` the parts as joined by code, a record of a turn failed the messages answered too. A
record speaking of a trip holds its id, and of a proposal its number, beside the reference
written from them.
Every row written by a model turn names the turn (`turn`), and no other row does."""

import typing
from datetime import UTC, datetime

import pytest
from front_desk.messages import (
    BY_A_TURN,
    NAME,
    Called,
    Message,
    Part,
    RecordType,
    SentRequest,
    joined,
)
from pydantic import ValidationError
from travel_agency.reference import trip_id_of

TRIP = trip_id_of("79K4LU")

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
AGENT = {**AGENT, "answers": [2, 3], "turn": 2}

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
    "trip_id": TRIP,
    "proposal": 1,
    "desk": "booking_desk",
    "parts": PARTS,
    "content": joined([Part.model_validate(part) for part in PARTS]),
}
AWAITING = {
    **FACT,
    "record_type": "choice_awaiting",
    "event_type": None,
    "event_id": None,
    "desk": None,
    "rank": 2,
    "turn": 2,
}
CHOICE_SENT = {
    **FACT,
    "record_type": "choice_sent",
    "event_type": "booking.OptionSelectionRequested",
    "awaiting_seq": 4,
    "desk": None,
    "turn": 2,
}
ENDED = {**FACT, "record_type": "choice_ended", "event_type": None, "event_id": None}
ENDED = {**ENDED, "desk": None}
ENDED = {**ENDED, "reference": "79K4LU-1", "awaiting_seq": 4, "cause": "replaced", "turn": 2}
FAILED = {**FACT, "record_type": "turn_failed", "event_type": None, "event_id": None}
FAILED = {**FAILED, "desk": None}
RUN = {
    **STORED,
    "direction": "outbound",
    "kind": "run",
    "content": "",
    "turn": 2,
    "steps": [
        {
            "text": "Let me look.",
            "calls": [
                {
                    "name": "change_trip",
                    "arguments": '{"trip": "79K4LU",  "reason": "x"}',
                    "answer": {"sent_to": "booking_desk"},
                    "tool_class": "kept",
                    "records": [7],
                    "replaced_by": 2,
                }
            ],
        }
    ],
}
FAILED = {**FAILED, "reference": None, "trip_id": None, "proposal": None}
FAILED = {**FAILED, "parts": [PARTS[0]], "content": PARTS[0]["text"]}
# A fact of a trip and of no proposal: its reference the trip's.
OF_A_TRIP = {**FACT, "event_type": "booking.TripCreated", "reference": "79K4LU", "proposal": None}
FAILED = {**FAILED, "answers": [2, 3], "turn": 2}

# The record of what was sent for a change: its trip, a party's name quoted from the request, its
# turn, and no event.
NAMED = [{"text": "shown.change: 79K4LU"},
         {"text": "Anna", "quoted_from": "request"}]  # fmt: skip
WHAT_WAS_SENT = {**FACT, "record_type": "request_sent", "event_type": None, "event_id": None}
WHAT_WAS_SENT = {**WHAT_WAS_SENT, "desk": None, "proposal": None, "reference": "79K4LU"}
WHAT_WAS_SENT = {**WHAT_WAS_SENT, "parts": NAMED, "turn": 2}
WHAT_WAS_SENT["content"] = joined([Part.model_validate(part) for part in NAMED])


@pytest.mark.parametrize(
    "row",
    [STORED, AGENT, FACT, OF_A_TRIP, AWAITING, CHOICE_SENT, ENDED, FAILED, RUN, WHAT_WAS_SENT],
)
def test_each_kind_holds_its_own_fields(row):
    held = Message.model_validate(row).model_dump(exclude_none=True)
    assert held == {key: value for key, value in row.items() if value is not None}


def test_the_content_of_a_record_is_its_parts_one_under_the_other_each_quoted_part_on_a_line():
    assert FACT["content"] == (
        "Proposal 79K4LU-1 is ready, with 1 option.\n\nOption 1: 1,234.00 USD.\n"
        '  "Riverside comfort"\n'
        "  Prices held until 3 February 2027 at 12:00 UTC."
    )


def test_a_name_quoted_from_the_request_stands_under_the_requests_label():
    assert WHAT_WAS_SENT["content"] == f"shown.change: 79K4LU\n{NAME}: Anna"


@pytest.mark.parametrize(
    "named, row",
    [
        ("naming no turn", {**WHAT_WAS_SENT, "turn": None}),
        ("naming an event", {**WHAT_WAS_SENT, "event_type": "booking.TripChangeRequested",
                             "event_id": "event-1"}),
        ("quoting a source of no record", {**WHAT_WAS_SENT, "parts": [
            {"text": "Anna", "quoted_from": "the_model"}]}),
    ],
    ids=lambda each: each if isinstance(each, str) else "",
)  # fmt: skip
def test_a_record_of_what_was_sent_names_its_turn_and_no_event(named, row):
    with pytest.raises(ValidationError):
        Message.model_validate(row)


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
    ("a turn failed naming a trip", {**FAILED, "reference": "79K4LU", "trip_id": TRIP}),
    ("a reference with no trip", {**FACT, "trip_id": None, "proposal": None}),
    ("a trip with no reference", {**OF_A_TRIP, "reference": None}),
    ("a proposal with no trip", {**FACT, "trip_id": None, "reference": None}),
    ("a reference of another trip", {**FACT, "trip_id": TRIP + 1}),
    ("a reference of another proposal", {**FACT, "proposal": 2}),
    ("a trip's reference beside a proposal", {**FACT, "reference": "79K4LU"}),
    ("a proposal's reference with no proposal", {**OF_A_TRIP, "reference": "79K4LU-1"}),
    ("a customer's entry naming a trip", {**STORED, "trip_id": TRIP}),
    ("the model's words naming a proposal", {**AGENT, "trip_id": TRIP, "proposal": 1}),
    ("a run naming a trip", {**RUN, "trip_id": TRIP}),
    ("a fact naming no desk", {**FACT, "desk": None}),
    ("a choice awaiting naming a desk", {**AWAITING, "desk": "booking_desk"}),
    ("a run coming in", {**RUN, "direction": "inbound"}),
    ("a run with no steps", {**RUN, "steps": None}),
    ("a run with empty steps", {**RUN, "steps": []}),
    ("a run with a step of no call", {**RUN, "steps": [{"text": "Hm.", "calls": []}]}),
    ("a run with words", {**RUN, "content": "I called change_trip."}),
    ("a run with sent items", {**RUN, "sent": []}),
    ("a run with a record's type", {**RUN, "record_type": "turn_failed"}),
    ("the model's words with steps", {**AGENT, "steps": RUN["steps"]}),
    ("a record with steps", {**FACT, "steps": RUN["steps"]}),
    ("a customer's entry with steps", {**STORED, "steps": RUN["steps"]}),
    ("the model's words naming no message answered", {**AGENT, "answers": None}),
    ("the model's words answering no message", {**AGENT, "answers": []}),
    ("a turn failed naming no message answered", {**FAILED, "answers": None}),
    ("a turn failed answering no message", {**FAILED, "answers": []}),
    ("a fact naming messages answered", {**FACT, "answers": [2]}),
    ("a choice awaiting naming messages answered", {**AWAITING, "answers": [2]}),
    ("a customer's entry naming messages answered", {**STORED, "answers": [1]}),
    ("a run naming messages answered", {**RUN, "answers": [2]}),
    ("the model's words naming no turn", {**AGENT, "turn": None}),
    ("a run naming no turn", {**RUN, "turn": None}),
    ("a turn failed naming no turn", {**FAILED, "turn": None}),
    ("a choice awaiting naming no turn", {**AWAITING, "turn": None}),
    ("a choice sent naming no turn", {**CHOICE_SENT, "turn": None}),
    ("a choice replaced naming no turn", {**ENDED, "turn": None}),
    ("a customer's entry naming a turn", {**STORED, "turn": 1}),
    ("a fact naming a turn", {**FACT, "turn": 2}),
]


@pytest.mark.parametrize("turn", [2, None])
def test_a_choice_ended_by_a_later_entry_names_the_turn_writing_it_or_none(turn):
    """A later entry ends a choice held over in a turn, or in the telling of a fact: the record
    of its ending names the turn where a turn wrote it, and none where a fact's telling did."""
    held = Message.model_validate({**ENDED, "cause": "later_entry", "turn": turn})
    assert held.turn == turn


def test_every_record_type_says_whether_a_turn_writes_it():
    assert set(BY_A_TURN) == set(typing.get_args(RecordType))


@pytest.mark.parametrize("named, row", MIXED, ids=[named for named, _ in MIXED])
def test_each_mixed_form_is_refused(named, row):
    with pytest.raises(ValidationError):
        Message.model_validate(row)


def test_a_wish_not_met_is_a_text_of_a_desk_marked_from_its_field():
    unmet = Part(text="a pool (for Anna)", quoted_from="booking_desk", wish="not_met")
    assert joined([Part(text="Not met:"), unmet]) == "Not met:\n  \N{CROSS MARK} a pool (for Anna)"
    for source in (None, "request"):
        with pytest.raises(ValidationError, match="quoted from a desk"):
            Part(text="a pool", quoted_from=source, wish="not_met")


@pytest.mark.parametrize("quoted_from", ["booking_desk", "request"])
def test_an_ask_stands_on_codes_own_part_alone(quoted_from):
    """An ask is code's: a text of a desk, or a party's name, asks the customer for nothing. It
    changes no text of the record."""
    asking = Part(text="Answer yes.", ask="confirm_choice")
    assert joined([Part(text="Option 1.\n"), asking]) == "Option 1.\n\nAnswer yes."
    with pytest.raises(ValidationError, match="ask"):
        Part(text="Answer yes.", quoted_from=quoted_from, ask="confirm_choice")
    with pytest.raises(ValidationError, match="ask"):
        Part(text="Answer yes.", ask="pay")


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


# --- a call's class, a field of its own


CALLED = {"name": "change_trip", "arguments": "{}"}


@pytest.mark.parametrize(
    "fields",
    [
        {"tool_class": "kept", "answer": {"staged": "new"}},
        {"tool_class": "read", "answer": None},
        {"tool_class": "kept", "answer": None, "sent_back": "schema_refused"},
        {"tool_class": "read", "answer": None, "sent_back": "schema_refused"},
        {"tool_class": None, "answer": None, "sent_back": "unknown_tool"},
    ],
)
def test_a_call_holds_its_tools_class_beside_what_the_class_allows(fields):
    assert Called.model_validate({**CALLED, **fields}).tool_class == fields["tool_class"]


@pytest.mark.parametrize(
    "why, fields",
    [
        ("no class at all", {"answer": {"staged": "new"}}),
        ("a read holding an answer", {"tool_class": "read", "answer": {"status": "planning"}}),
        ("a kept call run and holding no answer", {"tool_class": "kept", "answer": None}),
        ("no class for a call of a tool", {"tool_class": None, "answer": {"staged": "new"}}),
        ("no class for a call refused by its schema",
         {"tool_class": None, "sent_back": "schema_refused"}),
        ("a class for a call of a name of no tool",
         {"tool_class": "read", "sent_back": "unknown_tool"}),
    ],
)  # fmt: skip
def test_a_call_whose_class_and_answer_disagree_is_refused(why, fields):
    with pytest.raises(ValidationError):
        Called.model_validate({**CALLED, **fields})


def test_a_kind_named_by_no_branch_raises_in_both_checks_of_the_fields():
    """The kinds are named one by one in the checks of a row's fields: a kind outside them,
    refused by the schema first, would raise there too, never fall to the record's
    branch."""
    odd = Message.model_construct(**{**STORED, "kind": "letter"})

    with pytest.raises(ValueError, match="letter"):
        odd._the_fields_of_its_kind()
    with pytest.raises(ValueError, match="letter"):
        odd._its_turn()
