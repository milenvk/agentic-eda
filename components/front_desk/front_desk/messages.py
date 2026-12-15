"""`Message`: one entry of a customer's conversation log, a state of its own, created with the
`Customer` by the activation storing it and never committed again.

Declared here, as `Customer` is in `customer.py`, and imported by no other component: a reader
in another component, such as the chat channel, reads plain values through a `StateView`.

Each entry has one author, named by `kind` and set by its writer: the customer's words, the
model's words of a turn (`agent`), or a record written by code (`record`). The library declares
one class for a table, so the kinds cannot be classes of their own: a validator gives each
entry the fields of its kind alone, a constraint of the schema and no guard over behaviour. An
`agent` entry holds the fields of each request sent by its turn (`sent`); a record holds its
type, the event it tells, its reference, and its text in parts, each free text a part of its
own naming the desk of the fact holding it (`quoted_from`). `content` stays the whole text.

The fields were added to the class after entries without them were stored: such a row holds
none of them and is never rewritten. An inbound one is the customer's words to every reader. In
the model's view, an outbound one is a record of unknown writer, never the model's words; the
chat channel shows it in the front desk's element with no marker, never as a record (design 06,
the frame).
"""

from typing import Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    Field,
    field_validator,
    model_serializer,
    model_validator,
)

from travel_agency.events.customer import Desk, RequestSent

RecordType = Literal[
    "fact_received", "choice_awaiting", "choice_sent", "choice_ended", "turn_failed"
]

# The kinds of entry facing the customer: an entry of either is announced by an event of its
# own and ends a pending selection held over (`turns.stage`). A kind added later faces the
# customer only where it is named here.
CUSTOMER_FACING = frozenset({"agent", "record"})

# Code's label for each source of a quoted part, in a record's whole text.
LABELS = {
    "booking_desk": "From the booking desk",
    "destination_desk": "From the destination desk",
    "support_desk": "From the support desk",
}


class Part(BaseModel):
    """One part of a record's text: code's own text, or one free text of a desk's fact, on one
    line, with the desk named by the record's writer from the fact's class and field."""

    text: str
    quoted_from: Desk | None = Field(
        default=None, description="The desk of the fact holding the text; None for code's own."
    )

    @model_validator(mode="after")
    def _a_quoted_part_holds_one_line(self):
        if self.quoted_from is not None and len(self.text.splitlines()) > 1:
            raise ValueError("a quoted part holds one line")
        return self


class SentRequest(BaseModel):
    """A request sent by a staging tool of the turn, as fields of the turn's `agent` entry: the
    channel writes its marker from them. No free text: every value is an enumerated value, a
    reference, or the published event's type and id. The values of `desk` and `request` are the
    customer context's (`SENT_TO`), read by the chat channel too."""

    desk: Desk
    request: RequestSent
    reference: str | None = Field(
        default=None, description="The trip or proposal reference; none for a new trip or ideas."
    )
    event_type: str
    event_id: str


def joined(parts: list[Part]) -> str:
    """A record's whole text: its parts one under the other, each quoted part on its own line
    after code's label for its source."""
    return "\n".join(
        part.text if part.quoted_from is None else f"{LABELS[part.quoted_from]}: {part.text}"
        for part in parts
    )


# The fields of a record, each held by the record types named.
RECORD_FIELDS: dict[str, set[str]] = {
    "event_type": {"fact_received", "choice_sent"},
    "event_id": {"fact_received", "choice_sent"},
    "rank": {"choice_awaiting"},
    "cause": {"choice_ended"},
}


class Message(BaseModel):
    customer_id: int
    seq: int = Field(description="The entry's position in the customer's conversation.")
    created_at: AwareDatetime = Field(
        description="For a customer's message, the `time` of the event carrying it, stamped by "
        "its channel; for an entry of the Front Desk, the time its activation staged it."
    )
    channel: Literal["chat", "email", "sms"]
    direction: Literal["inbound", "outbound"]
    content: str = Field(
        description="The whole text: the customer's words, the model's words, or a record's "
        "parts as joined by code."
    )
    correlation_id: str = Field(
        description="The correlation id of the event causing the entry: for a customer's "
        "message, the id of the workflow started by it; for an entry of the Front Desk, the "
        "correlation id of the fact or the message answered."
    )
    kind: Literal["customer", "agent", "record"] = Field(description="The entry's one author.")
    sent: list[SentRequest] | None = Field(
        default=None,
        description="For an `agent` entry, each request sent by its turn's staging tools, in "
        "the order of the calls; empty where it sent none.",
    )
    record_type: RecordType | None = None
    event_type: str | None = Field(
        default=None, description="For a fact received or a choice sent, the event's type."
    )
    event_id: str | None = Field(
        default=None, description="For a fact received or a choice sent, the event's id."
    )
    reference: str | None = Field(
        default=None, description="The trip or proposal reference a record speaks of."
    )
    rank: int | None = Field(default=None, description="For a choice awaiting, the option's rank.")
    awaiting_seq: int | None = Field(
        default=None,
        description="For a choice sent or ended, the `seq` of the record of the choice awaiting.",
    )
    cause: Literal["replaced", "later_entry"] | None = Field(
        default=None, description="For a choice ended, why it ended."
    )
    parts: list[Part] | None = Field(default=None, description="For a record, its text in order.")

    @model_serializer(mode="wrap")
    def _the_fields_of_its_kind_alone(self, handler):
        """A row is stored with the fields of its kind alone: a field of another kind, None,
        is left out."""
        return {key: value for key, value in handler(self).items() if value is not None}

    @field_validator("parts")
    @classmethod
    def _parts_hold_text(cls, parts):
        if parts is not None and not parts:
            raise ValueError("a record holds at least one part")
        return parts

    @model_validator(mode="after")
    def _the_fields_of_its_kind(self):
        """Each entry holds the fields of its kind alone, so no row holds two authors."""
        record = [
            name
            for name in ("record_type", "event_type", "event_id", "reference", "rank")
            + ("awaiting_seq", "cause", "parts")
            if getattr(self, name) is not None
        ]
        if self.kind == "customer":
            if self.direction != "inbound" or record or self.sent is not None:
                raise ValueError("a customer's entry is inbound and holds no field of another kind")
        elif self.kind == "agent":
            if self.direction != "outbound" or record or self.sent is None:
                raise ValueError("an agent entry is outbound and holds its sent items alone")
        else:
            self._a_record()
        return self

    def _a_record(self) -> None:
        if self.direction != "outbound" or self.sent is not None:
            raise ValueError("a record is outbound and holds no sent items")
        if self.record_type is None or self.parts is None:
            raise ValueError("a record holds its type and its parts")
        if self.content != joined(self.parts):
            raise ValueError("a record's content is its parts as joined by code")
        for name, types in RECORD_FIELDS.items():
            if (getattr(self, name) is not None) != (self.record_type in types):
                raise ValueError(f"{name} belongs to a record of {sorted(types)} alone")
        if self.record_type == "choice_sent" and self.awaiting_seq is None:
            raise ValueError("a record of a choice sent names the record of the choice awaiting")
        if (
            self.record_type not in ("choice_sent", "choice_ended")
            and self.awaiting_seq is not None
        ):
            raise ValueError("awaiting_seq belongs to a record of a choice sent or ended alone")
        if self.record_type == "turn_failed" and self.reference is not None:
            raise ValueError("a record of a turn failed names no trip")
