"""`Message`: one entry of a customer's conversation log, a state of its own, created with the
`Customer` by the activation storing it and never committed again.

Declared here, as `Customer` is in `customer.py`, and imported by no other component: a reader
in another component, such as the chat channel, reads plain values through a `StateView`.

Each entry has one author, named by `kind` and set by its writer: the customer's words, the
model's words of a turn (`agent`), a record written by code (`record`), or a turn's calls as
the model made them (`run`), kept by code and hidden from the customer. The library declares
one class for a table, so the kinds cannot be classes of their own: a validator gives each
entry the fields of its kind alone, a constraint of the schema and no guard over behaviour. An
`agent` entry holds the fields of each request sent by its turn (`sent`); a record holds its
type, the event it tells, its reference, and its text in parts, each free text a part of its
own naming its source (`quoted_from`): the desk of the fact holding it, or the request, for a
party's name in the record of what was sent (`request_sent`). A part asking the customer for an
answer says so in a field (`ask`), by which each channel finds the ask, to show it in its own form.
A record speaking of a trip holds the trip's id (`trip_id`), and of a proposal the proposal's number
(`proposal`), beside the reference written from them: a reader takes the trip and the proposal from
the two fields, never from the reference's text. A turn's closing entry, its `agent` entry or its
record of the turn failed, names the `seq` of each message of the customer answered by the turn
(`answers`): a reader takes the messages answered from it, and never from a correlation id, which is
the activating message's for every entry of the turn. Every entry written by a turn (its records,
its `run`, its `agent` entry, and its record of the turn failed) names the turn (`turn`), the `seq`
of its activating message; the customer's words and a record of a fact name none. A `run` holds the
turn's steps: each response of the model's holding calls, with its text beside them and each call by
its name, its arguments as the raw text given by the model, its tool's class (`kept` or `read`, from
the agent's two lists), its answer (none for a read, whose answer is not kept), the records written
from it, and the later call of the turn replacing its request. `content` stays the whole text, empty
for a `run`.

Every row holds its `kind`: a volume written by a build before the field is started anew, and
no reader takes a row with none (design 06, The `Message` State).
"""

from typing import Literal, NamedTuple

from pydantic import (
    AwareDatetime,
    JsonValue,
    BaseModel,
    Field,
    field_validator,
    model_serializer,
    model_validator,
)

from travel_agency.events.customer import Ask, Channel, Desk, RequestSent, Source, WishShown
from travel_agency.reference import proposal_reference, trip_reference

from .causes import SentBack

RecordType = Literal[
    "fact_received", "choice_awaiting", "choice_sent", "choice_ended", "turn_failed",
    "request_sent",
]

Kind = Literal["customer", "agent", "record", "run"]


class Placement(NamedTuple):
    """How every reader places an entry of one kind."""

    faces_customer: bool  # announced by an event of its own, and ending a selection held over
    read_as: Literal["user", "words", "record", "calls"]  # in the model's view
    author: str  # in a list of entries read by the model


# Each kind's placement, read by every reader asking how an entry is shown or whether it faces
# the customer: `turns.stage`, `turns.announced_all`, the window, the view and the entries read
# back (`history`). A kind missing here raises, and so does a row with no kind.
PLACEMENTS: dict[str, Placement] = {
    "customer": Placement(False, "user", "customer"),
    "agent": Placement(True, "words", "front desk"),
    "record": Placement(True, "record", "agency's system"),
    "run": Placement(False, "calls", "front desk"),
}


def placed(row: dict) -> Placement:
    """The placement of a stored row, by its `kind`. A kind missing from `PLACEMENTS` raises, and
    so does a row with no kind."""
    kind = row.get("kind")
    if kind not in PLACEMENTS:
        raise ValueError(f"no placement for an entry of kind {kind!r}")
    return PLACEMENTS[kind]


# The kinds of entry facing the customer: an entry of either is announced by an event of its
# own and ends a pending selection held over (`turns.stage`).
CUSTOMER_FACING = frozenset(kind for kind in Kind.__args__ if PLACEMENTS[kind].faces_customer)

# How a quoted part stands in a record's whole text, read by the model in the history: a party's
# name after code's label, a wish not met after code's mark, and any other text of a desk in
# quotation marks. The desk itself is named once, by a line of code's above its texts
# (`notifications.Told.from_desk`).
NAME = "Name"
WISH_MARKS: dict[WishShown, str] = {"not_met": "\N{CROSS MARK}"}


class Part(BaseModel):
    """One part of a record's text: code's own text, or one free text, on one line, with its
    source named by the record's writer: the desk of a fact, from the fact's class and field, or
    the request, for a party's name in the record of what was sent."""

    text: str
    quoted_from: Source | None = Field(
        default=None,
        description="The desk of the fact holding the text, or the request; None for code's own.",
    )
    wish: WishShown | None = Field(
        default=None,
        description="What the part says of a wish: not met. None for a part of no such wish.",
    )
    ask: Ask | None = Field(
        default=None,
        description="What the part, code's own, asks of the customer: a yes to the choice "
        "restated. None for a part asking nothing.",
    )

    @model_validator(mode="after")
    def _a_quoted_part_holds_one_line(self):
        if self.quoted_from is not None and len(self.text.splitlines()) > 1:
            raise ValueError("a quoted part holds one line")
        if self.wish is not None and self.quoted_from in (None, "request"):
            raise ValueError("a wish not met is quoted from a desk")
        return self

    @model_validator(mode="after")
    def _an_ask_is_codes_own(self):
        if self.ask is not None and self.quoted_from is not None:
            raise ValueError("an ask is code's own part, and quoted from nothing")
        return self


class SentRequest(BaseModel):
    """A request sent by a staging tool of the turn, as fields of the turn's `agent` entry: the
    channel writes its marker from them. No free text: every value is an enumerated value, a
    reference, or the published event's type and id. The values of `desk` and `request` are the
    customer context's (`SENT_TO`), read by each channel too."""

    desk: Desk
    request: RequestSent
    reference: str | None = Field(
        default=None, description="The trip or proposal reference; none for a new trip or ideas."
    )
    event_type: str
    event_id: str


def joined(parts: list[Part]) -> str:
    """A record's whole text: its parts one under the other, each quoted part on its own line, in
    a form no line of code's has (`NAME`, `WISH_MARKS`)."""
    return "\n".join(map(_as_text, parts))


def _as_text(part: Part) -> str:
    if part.quoted_from is None:
        return part.text
    if part.quoted_from == "request":
        return f"{NAME}: {part.text}"
    if part.wish is not None:
        return f"  {WISH_MARKS[part.wish]} {part.text}"
    return f'  "{part.text}"'


# The class of a tool, by the agent's two lists: its answers kept, or a read, never kept.
ToolClass = Literal["kept", "read"]


class Called(BaseModel):
    """One call of the model's in a turn, as made, with what code kept of it."""

    name: str
    arguments: str = Field(description="The arguments as the raw text given by the model.")
    tool_class: ToolClass | None = Field(
        description="The class of the call's tool, set from the agent's two lists as the call is "
        "stored: `kept`, its answer stored, or `read`, its answer never stored. None for a call "
        "sent back for a name of no tool, alone. No default: a call of an earlier build, naming "
        "no class, is refused."
    )
    answer: JsonValue = Field(
        default=None, description="The tool's answer, as returned; none for a read."
    )
    records: list[int] = Field(
        default_factory=list,
        description="The `seq` of each record of a choice written at the turn's end from it.",
    )
    replaced_by: int | None = Field(
        default=None,
        description="The position in the turn, from 1, of the later call replacing its request.",
    )
    sent_back: SentBack | None = Field(
        default=None,
        description="For a call sent back by PydanticAI before its tool ran, why: its mark, read "
        "from the framework's typed part. Such a call holds no answer.",
    )

    @model_validator(mode="after")
    def _a_call_holds_what_its_class_and_its_mark_allow(self):
        if self.sent_back is not None and self.answer is not None:
            raise ValueError("a call sent back holds its mark and no answer")
        if (self.tool_class is None) != (self.sent_back == "unknown_tool"):
            raise ValueError(
                "a call holds its tool's class, unless sent back for a name of no tool"
            )
        if self.tool_class == "read" and self.answer is not None:
            raise ValueError("a read's answer is never kept")
        if self.tool_class == "kept" and self.sent_back is None and self.answer is None:
            raise ValueError("a kept call run by its tool holds its answer")
        return self


class Step(BaseModel):
    """One response of the model's holding calls, with its text beside them."""

    text: str | None = None
    calls: list[Called] = Field(min_length=1)


# Whether a record of each type is written by a model turn, and so names it (`turn`): always,
# never, or by its writer, for a choice ended after a later entry, which a turn or a fact's
# telling may stage. A choice replaced is ended by a turn alone.
BY_A_TURN: dict[str, Literal["always", "never", "by_its_writer"]] = {
    "fact_received": "never",
    "choice_awaiting": "always",
    "choice_sent": "always",
    "choice_ended": "by_its_writer",
    "turn_failed": "always",
    "request_sent": "always",
}

# The fields of a record, each held by the record types named.
RECORD_FIELDS: dict[str, set[str]] = {
    "event_type": {"fact_received", "choice_sent"},
    "event_id": {"fact_received", "choice_sent"},
    "desk": {"fact_received"},
    "rank": {"choice_awaiting"},
    "cause": {"choice_ended"},
    "answers": {"turn_failed"},
}


class Message(BaseModel):
    customer_id: int
    seq: int = Field(description="The entry's position in the customer's conversation.")
    created_at: AwareDatetime = Field(
        description="For a customer's message, the `time` of the event carrying it, stamped by "
        "its channel; for an entry of the Front Desk, the time its activation staged it."
    )
    channel: Channel
    direction: Literal["inbound", "outbound"]
    content: str = Field(
        description="The whole text: the customer's words, the model's words, or a record's "
        "parts as joined by code."
    )
    correlation_id: str = Field(
        description="The correlation id of the event causing the entry: for a customer's "
        "message, the id of the workflow started by it; for an entry of the Front Desk, the "
        "correlation id of the fact told, or of a turn's activating message, normally the "
        "oldest it answers, as the activator gives it to the turn's events."
    )
    kind: Kind = Field(description="The entry's one author.")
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
    trip_id: int | None = Field(
        default=None, description="For a record speaking of a trip, the trip's id."
    )
    proposal: int | None = Field(
        default=None,
        description="For a record speaking of a proposal, its number within the trip.",
    )
    desk: Desk | None = Field(
        default=None, description="For a fact received, the desk sending it, set from its class."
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
    steps: list[Step] | None = Field(
        default=None, description="For a `run`, the turn's responses holding calls, in order."
    )
    answers: list[int] | None = Field(
        default=None,
        description="For a turn's closing entry, its `agent` entry or its record of the turn "
        "failed: the `seq` of each message of the customer answered by the turn, in order.",
    )
    turn: int | None = Field(
        default=None,
        description="For an entry written by a model turn (its records, its `run` entry, its "
        "`agent` entry, or its record of the turn failed): the `seq` of the message whose "
        "`MessageReceived` activated the turn. None for the customer's words and for an "
        "entry written by the telling of a fact.",
    )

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

    @field_validator("answers")
    @classmethod
    def _answers_name_a_message(cls, answers):
        if answers is not None and not answers:
            raise ValueError("a turn answers at least one message")
        return answers

    @model_validator(mode="after")
    def _the_fields_of_its_kind(self):
        """Each entry holds the fields of its kind alone, so no row holds two authors."""
        record = [
            name
            for name in ("record_type", "event_type", "event_id", "reference", "rank", "desk")
            + ("trip_id", "proposal", "awaiting_seq", "cause", "parts")
            if getattr(self, name) is not None
        ]
        steps = self.steps is not None
        answers = self.answers is not None
        if self.kind == "customer":
            if self.direction != "inbound" or record or self.sent is not None or steps or answers:
                raise ValueError("a customer's entry is inbound and holds no field of another kind")
        elif self.kind == "agent":
            if self.direction != "outbound" or record or self.sent is None or steps:
                raise ValueError("an agent entry is outbound and holds its sent items alone")
            if not answers:
                raise ValueError("an agent entry names the messages answered by its turn")
        elif self.kind == "run":
            if self.direction != "outbound" or record or self.sent is not None or not self.steps:
                raise ValueError("a run is outbound and holds its steps alone")
            if answers:
                raise ValueError("a run names no message answered: its turn's closing entry does")
            if self.content:
                raise ValueError("a run's content is empty: the customer reads none of it")
        elif self.kind == "record":
            if steps:
                raise ValueError("a record holds no steps")
            self._a_record()
        else:
            raise ValueError(f"no fields are named for an entry of kind {self.kind!r}")
        self._its_turn()
        return self

    def _its_turn(self) -> None:
        """A row written by a model turn names the turn, and a row written by no turn names
        none: the customer's words, and a record of a fact. A choice ended after a later entry
        names one where a turn wrote it, as its writer sets it."""
        if self.kind == "customer":
            written = "never"
        elif self.kind in ("agent", "run"):
            written = "always"
        elif self.kind != "record":
            raise ValueError(f"no turn is named for an entry of kind {self.kind!r}")
        elif self.record_type == "choice_ended" and self.cause == "replaced":
            written = "always"
        else:
            written = BY_A_TURN[self.record_type]
        if written == "always" and self.turn is None:
            raise ValueError(f"an entry of a turn names its turn: {self.kind} {self.record_type}")
        if written == "never" and self.turn is not None:
            raise ValueError(f"no turn writes this entry: {self.kind} {self.record_type}")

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
        self._its_subject()

    def _its_subject(self) -> None:
        """A record speaking of a trip holds the trip's id, and of a proposal the proposal's
        number, and its reference is the one written from them: the fields and the reference
        cannot name two trips."""
        if (self.trip_id is None) != (self.reference is None):
            raise ValueError("a record holds a reference exactly where it holds a trip's id")
        if self.trip_id is None:
            if self.proposal is not None:
                raise ValueError("a record naming a proposal names its trip")
            return
        if self.proposal is None:
            written = trip_reference(self.trip_id)
        else:
            written = proposal_reference(self.trip_id, self.proposal)
        if self.reference != written:
            raise ValueError(f"the reference {self.reference} is not {written}, of its fields")
