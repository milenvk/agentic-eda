"""The conversation log read back, with no framework: the routing lookup, a turn's window, the
earlier entries read on the model's asking, and the view of the window as the model reads it
(design 06, What a model turn answers and reads).

The routing lookup finds the Front Desk's own reply in a workflow, so that a fact of the workflow
is told on that reply's channel: the requester keeps the correlation id of its request with what
it needs on the answer's return.

A turn answers every message of the customer not yet answered: each above the `Customer`'s
answered mark, up to the newest stored when the turn runs. A message sent while a turn runs is
stored when that turn ends, since the customer's events run one after another, and the next turn
answers it. The window is counted in the customer's messages: the unanswered messages, the
eight messages of the customer before the first of them, and every entry between and after,
under a cap of 60 rows. Where the rows from the eighth message before exceed the cap, the window
opens on a later message of the customer, so it always opens on the customer's words; the rows
from the first unanswered message on are never cut. A turn's calls and their answers stand in
one entry, so the window never cuts a call from its answer. The entries left out are read on
the model's asking, 20 at a time.

The view yields the window as the log stands, in order, in a plain chat shape (`Said`,
`Response`, `Results`): the unanswered messages last, with any fact stored between or after
them at its place. The adapter maps it into the framework's messages.

Every reader places a row by its kind's placement (`messages.PLACEMENTS`), which raises on a
kind it does not hold, and a record by its type's (`RECORDS_SHOWN`), which does too:

- the customer's words are the user's;
- a `run` entry is the model's responses, each with its text beside its calls, every call by
  its name and with its arguments as given, followed by the answers stored with them; a call of a
  read, by the class stored with it, was not kept and its answer is shown as a stub
  (`NOT_KEPT`); a record of a choice written from a call is shown in that call's answer and
  nowhere else; a call whose request a later call of its turn replaced holds one added field
  naming the later call; a call shown as a stub keeps both;
- an `agent` entry is the model's own words;
- a record of a fact is the result of its desk's update, the desk read from the record's
  `desk`, its argument the fact's event type; any other record not shown in a call (a choice
  ended by a later entry, a turn failed, a record of what was sent, written from no call and
  standing after the model's words, or a choice named by no call of the window) is the result
  of the agency's system (`AGENCY_SYSTEM`), holding the record's `record_type` and its text;
- a call of a name no longer offered, or whose stored arguments are no JSON object, is shown as
  a stub (`NOT_REPLAYED`), since a route may refuse it.

The conversation is one across the channels. Where an entry shown stands on another channel than
the one shown before it, the view holds an update of the move before it (`CHANNEL`), a call of the
view's own with no argument, its result the two channels: `moved_from` and `moved_to`. None stands
before the first entry shown, so every view opens on the customer's words, and a window on one
channel holds none. The channel of the newest message answered is a value of the prompt, so the
channel of every entry is known.

A call of the view bears a name of a tool offered or one of the view's own (`VIEWS_OWN`).

A customer's message answers only what was shown before it was written, and one rule decides
whether it was (`written_after`): stored after the record showing it, in the log's order, and
sent after that record was saved, the message's time, stamped by its channel, later than the
record's. A message stored before the record was written before it, whatever the two clocks
read. The confirmation reads a "yes" by it, and every tool binding a list told to the customer
reads by it the lists told in the window (`told_in`): a proposal or a question of a trip.

Every id is generated from the entry's `seq` and the call's position, 0 for the update of a move
leading to the entry, so a turn run again on an unchanged log reads the same history.
"""

import json
from dataclasses import dataclass
from datetime import datetime

from agentic_eda.contracts import binding_of
from agentic_eda.state_view import StateView
from travel_agency.events.booking import ClarificationRequested, ProposalReady
from travel_agency.reference import proposal_reference, trip_reference

from .causes import marked
from .messages import placed

CUSTOMER_MESSAGES = 8  # the customer's messages before the first unanswered one in a window
ROWS = 60  # the most rows of a window, but for the rows from the first unanswered message on
EARLIER = 20  # the entries read back by one call of `read_earlier_messages`

# The call showing a record of no call and a record of unknown writer. No tool of the agent's
# bears it, nor a name of `UPDATES`.
AGENCY_SYSTEM = "agency_system_update"

# The call showing a record of a fact received, by the record's desk.
UPDATES = {
    "booking_desk": "booking_desk_update",
    "destination_desk": "destination_desk_update",
    "support_desk": "support_desk_update",
}

# The call showing a move of the conversation to another channel, before the first entry on that
# channel.
CHANNEL = "channel_update"

# How the view shows a record of each type: as its desk's update, a fact being written from no
# call; or in the answer of the call it was written from, and, named by no call of the window,
# as the agency system's. A type missing here raises, wherever its record stands.
RECORDS_SHOWN = {
    "fact_received": "desk_update",
    "choice_awaiting": "system_or_its_call",
    "choice_sent": "system_or_its_call",
    "choice_ended": "system_or_its_call",
    "turn_failed": "system_or_its_call",
    "request_sent": "system_or_its_call",
}

# The call standing for a call no route takes again: a name no longer offered, or arguments
# that are no JSON object.
NOT_REPLAYED = "call_not_replayed"

# Every name of a call emitted by the view and by no tool: the agency's system, each desk's
# update, the update of a move to another channel, and the stub of a call not replayed.
VIEWS_OWN = (AGENCY_SYSTEM, *UPDATES.values(), CHANNEL, NOT_REPLAYED)

# The answer of a read, which is not kept.
NOT_KEPT = {
    "not_kept": "A read's answer is not stored: call the tool again to read what holds now."
}

# Code's sentence beside the cause of a call sent back by the framework, by its mark: the
# framework's own text is not kept.
SENT_BACK = {
    "schema_refused": "The call's arguments did not fit the tool's parameters, so the call was "
    "sent back and nothing was passed on.",
    "unknown_tool": "No tool has the call's name, so the call was sent back and nothing was "
    "passed on.",
}


@dataclass(frozen=True)
class Said:
    """The customer's words."""

    text: str


@dataclass(frozen=True)
class Call:
    """A call in a response, its arguments as the raw text stored."""

    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class Response:
    """A response of the model's: its words, its calls, or both."""

    text: str | None
    calls: tuple[Call, ...]


@dataclass(frozen=True)
class Result:
    """The answer of one call."""

    id: str
    name: str
    content: object


@dataclass(frozen=True)
class Results:
    """The answers of a response's calls, in order."""

    results: tuple[Result, ...]


Shown = Said | Response | Results


async def routing(view: StateView, customer_id: int, correlation_id: str) -> dict | None:
    """The Front Desk's reply in the workflow, its `agent` entry, or None where the workflow holds
    none (a trip opened by a script). A turn stages its requests under the correlation id of its
    activating event and stores its entries with it, and a turn staging a request always stores
    its `agent` entry: the entry found is the reply of the turn sending the request. The
    customer's message of the workflow is no guide, since one turn answers messages of several
    channels, on the channel of the newest."""
    found = await view.find(
        customer_id=customer_id, correlation_id=correlation_id, kind="agent", last=1
    )
    return found[0] if found else None


@dataclass(frozen=True)
class Logged:
    """An entry's place in the log, its `seq`, and its time, its `created_at`: stamped by its
    channel for a customer's message, and taken when its activation staged it for an entry of
    the Front Desk."""

    seq: int
    at: datetime

    @classmethod
    def of(cls, row: dict) -> "Logged":
        """The place and the time of a stored row."""
        return cls(row["seq"], datetime.fromisoformat(row["created_at"]))


def written_after(message: Logged, record: Logged) -> bool:
    """Whether the customer's message was written after the record was shown: stored after it in
    the log's order, and sent after it was saved, its time later than the record's. A message
    stored before the record was written before it, whatever the two clocks read; one stored
    after it and sent no later than it was saved was written before the customer could see it.
    The one rule of the order of a reply and what it answers (design 06, Which Proposal a Reply
    Names)."""
    return message.seq > record.seq and message.at > record.at


# The event type of each record telling a list for the customer to answer.
PROPOSAL_READY = binding_of(ProposalReady).type
QUESTION_ASKED = binding_of(ClarificationRequested).type


@dataclass(frozen=True)
class Told:
    """A list told to the customer in the log, for a reply to bind: a proposal of a trip, by its
    number, or a question of the trip, numbering none."""

    logged: Logged  # the place and the time of its record
    trip_id: int
    proposal: int | None  # None for a question

    @property
    def reference(self) -> str:
        """The reference named by its record: the proposal's, or for a question its trip's."""
        if self.proposal is None:
            return trip_reference(self.trip_id)
        return proposal_reference(self.trip_id, self.proposal)


def told_in(rows: list[dict]) -> list[Told]:
    """Each list told in the rows, in their order: a record of a fact received of type
    `booking.ProposalReady` or `booking.ClarificationRequested`, read by its fields. Such a
    record naming no trip, or a proposal's naming no number, raises, since it would read as no
    list told: every such record names them, as a volume of an earlier build is started anew."""
    told = []
    for row in rows:
        if row.get("record_type") != "fact_received":
            continue
        kind = row.get("event_type")
        if kind not in (PROPOSAL_READY, QUESTION_ASKED):
            continue
        number = row.get("proposal") if kind == PROPOSAL_READY else None
        if row.get("trip_id") is None or (kind == PROPOSAL_READY and number is None):
            raise ValueError(
                f"the record of a list told, row {row['seq']}, names no trip or number"
            )
        told.append(Told(Logged.of(row), row["trip_id"], number))
    return told


def said(row: dict) -> bool:
    """Whether a row is the customer's words, by its kind's placement."""
    return placed(row).read_as == "user"


@dataclass(frozen=True)
class Window:
    """A turn's window: its rows by `seq`, the last message answered before the turn (the
    mark), and the messages answered by the turn, the newest last."""

    rows: list[dict]
    answered: int
    unanswered: list[dict]


async def window(view: StateView, customer_id: int, seq: int, count: int, answered: int) -> Window:
    """The window of the turn triggered by message `seq`, above the `Customer`'s mark
    `answered`. `count` is the customer's count of entries, so the read reaches back past every
    later entry to the `ROWS` before the first message to answer, and a backlog of later
    messages pushes none of them out.

    A `LookupError` where message `seq` is not stored, or is an entry of the Front Desk: the
    same on every delivery. A `RuntimeError` where it is stored beyond the read, as with a
    `count` loaded before many later entries were stored: the event is delivered again, and its
    next delivery loads the count again."""
    reach = min(seq, answered + 1)
    read = await view.find(customer_id=customer_id, last=max(count - reach, 0) + ROWS)
    ordered = sorted(read, key=lambda row: row["seq"])
    own = [row for row in ordered if row["seq"] == seq]
    if not own:
        own = await view.find(customer_id=customer_id, seq=seq)
        if not own:
            raise LookupError(f"no message {seq} of customer {customer_id} is stored")
        if said(own[0]):
            raise RuntimeError(
                f"message {seq} of customer {customer_id} is stored, and not among the "
                f"{len(read)} read with the count {count}: the count is behind"
            )
    if not said(own[0]):
        raise LookupError(
            f"message {seq} of customer {customer_id} is the Front Desk's, and a turn answers "
            "a message of the customer's alone"
        )
    unanswered = [row for row in ordered if row["seq"] > answered and said(row)]
    first = unanswered[0]["seq"]
    before = [row for row in ordered if row["seq"] < first]
    from_first = [row for row in ordered if row["seq"] >= first]
    starts = [row["seq"] for row in before if said(row)][-CUSTOMER_MESSAGES:] + [first]
    for start in starts:  # the earliest opening within the cap, at a message of the customer
        if len([row for row in before if row["seq"] >= start]) + len(from_first) <= ROWS:
            break
    return Window([row for row in before if row["seq"] >= start] + from_first, answered, unanswered)


async def earlier(view: StateView, customer_id: int, before: int, count: int) -> list[dict]:
    """The `EARLIER` entries before entry `before`, by `seq`. `count` is the customer's count of
    entries, so the read reaches back past every later entry, as the window's does."""
    if before <= 1:
        return []
    read = await view.find(customer_id=customer_id, last=max(count - before + 1, 0) + EARLIER)
    ordered = sorted(read, key=lambda row: row["seq"])
    return [row for row in ordered if row["seq"] < before][-EARLIER:]


def entry(row: dict) -> dict:
    """A stored entry as the model reads it in the list of `read_earlier_messages`: its `seq`, its
    `kind`, its author set by its kind, its channel, its time, and its text; for the model's words,
    each request sent by its desk, request and reference; for a turn's calls, each by its name and
    arguments, with no answer."""
    placement = placed(row)
    read = {"seq": row["seq"], "kind": row["kind"], "from": placement.author}
    read |= {"channel": row["channel"], "at": row["created_at"]}
    if placement.read_as == "calls":
        read["calls"] = [
            {"name": made["name"], "arguments": made["arguments"]}
            for step in row["steps"]
            for made in step["calls"]
        ]
        return read
    if placement.read_as not in ("user", "words", "record"):
        raise ValueError(f"no reading back for an entry read as {placement.read_as!r}")
    read["text"] = row["content"]
    sent = [
        {key: item[key] for key in ("desk", "request", "reference")}
        for item in row.get("sent") or []
    ]
    if sent:
        read["sent"] = sent
    return read


def call_id(seq: int, position: int) -> str:
    """The id of a call of the view: the entry's `seq` and the call's position, counted from 1, 0
    being the update of a move leading to the entry."""
    return f"fd_{seq}_{position}"


def view(window: list[dict], offered: frozenset[str]) -> list[Shown]:
    """The window's rows as the model reads them, in the log's order, `offered` being the names
    of the tools offered to the model now."""
    rows = {row["seq"]: row for row in window}
    shown_in_calls = {
        record
        for row in window
        if placed(row).read_as == "calls"
        for step in row["steps"]
        for made in step["calls"]
        for record in made.get("records") or []
    }
    history: list[Shown] = []
    channel = None  # the channel of the entry shown last
    for row in window:
        shown = shown_row(row, rows, shown_in_calls, offered)
        if not shown:
            continue
        if channel not in (None, row["channel"]):
            history += move(row, channel)
        history += shown
        channel = row["channel"]
    return history


def shown_row(
    row: dict, rows: dict[int, dict], shown_in_calls: set[int], offered: frozenset[str]
) -> list[Shown]:
    """One entry as the model reads it, by its kind's placement: nothing for a record shown in the
    answer of its call."""
    read_as = placed(row).read_as
    if read_as == "user":
        return [Said(row["content"])]
    if read_as == "words":
        return [Response(row["content"], ())]
    if read_as == "calls":
        return replayed(row, rows, offered)
    if read_as == "record":
        showing = RECORDS_SHOWN[row["record_type"]]
        if showing == "desk_update" and row["seq"] in shown_in_calls:
            raise ValueError(f"record {row['seq']} is a fact, written from no call")
        return [] if row["seq"] in shown_in_calls else system_call(row, showing)
    raise ValueError(f"no showing for an entry read as {read_as!r}")


def move(row: dict, moved_from: str) -> list[Shown]:
    """The update of a move of the conversation to the channel of the entry `row`, from the channel
    of the entry shown before it: two values, and no sentence."""
    call = Call(call_id(row["seq"], 0), CHANNEL, "{}")
    told = {"moved_from": moved_from, "moved_to": row["channel"]}
    return [Response(None, (call,)), Results((Result(call.id, call.name, told),))]


def replayed(row: dict, rows: dict[int, dict], offered: frozenset[str]) -> list[Shown]:
    """A `run` entry: each step a response with its calls as made, then their answers."""
    shown: list[Shown] = []
    position = 0
    for step in row["steps"]:
        calls, results = [], []
        for made in step["calls"]:
            position += 1
            id = call_id(row["seq"], position)
            answer = answered(made, row["seq"], rows)
            why = unreplayable(made, offered)
            if why is not None:
                calls.append(Call(id, NOT_REPLAYED, json.dumps({"name": made["name"]})))
                results.append(Result(id, NOT_REPLAYED, {"not_replayed": why, "answer": answer}))
            else:
                calls.append(Call(id, made["name"], made["arguments"]))
                results.append(Result(id, made["name"], answer))
        shown += [Response(step.get("text"), tuple(calls)), Results(tuple(results))]
    return shown


def answered(made: dict, seq: int, rows: dict[int, dict]) -> object:
    """The answer of a stored call as the model reads it, whatever the call is shown as: its
    mark, where the framework sent it back; else by its tool's class, the stub of a read or the
    answer kept; then the records written from it and the later call replacing it, each added as
    a field."""
    sent_back = made.get("sent_back")
    tool_class = made["tool_class"]
    if sent_back is not None:
        answer = marked(sent_back, SENT_BACK[sent_back])
    elif tool_class == "read":
        answer = NOT_KEPT
    elif tool_class == "kept":
        answer = made["answer"]
    else:
        raise ValueError(f"a call of class {tool_class!r} and no mark: {made['name']}")
    added = {}
    if made.get("records"):
        added["records"] = [
            {"record_type": rows[each]["record_type"], "text": rows[each]["content"]}
            for each in made["records"]
            if each in rows
        ]
    if made.get("replaced_by") is not None:
        added["replaced_by"] = call_id(seq, made["replaced_by"])
    if not added:
        return answer
    return {**answer, **added} if isinstance(answer, dict) else {"answer": answer, **added}


def unreplayable(made: dict, offered: frozenset[str]) -> str | None:
    """Why a stored call is not replayed as made, or None: a name no longer offered, or
    arguments that are no JSON object, which a route parses."""
    if made["name"] not in offered:
        return "tool_not_offered"
    try:
        arguments = json.loads(made["arguments"])
    except ValueError:
        return "arguments_not_an_object"
    return None if isinstance(arguments, dict) else "arguments_not_an_object"


def system_call(row: dict, showing: str) -> list[Shown]:
    """A record shown in no call of the model's: a fact as the result of its desk's update, with
    the fact's event type, its text the result; any other as the result of the agency's system,
    holding the record's type and its text."""
    id = call_id(row["seq"], 1)
    if showing == "desk_update":
        call = Call(id, UPDATES[row["desk"]], json.dumps({"event": row["event_type"]}))
        result = row["content"]
    elif showing == "system_or_its_call":
        call = Call(id, AGENCY_SYSTEM, "{}")
        result = {"record_type": row["record_type"], "text": row["content"]}
    else:
        raise ValueError(f"no showing {showing!r} of a record")
    return [Response(None, (call,)), Results((Result(id, call.name, result),))]
