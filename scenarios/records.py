"""What the tests read: the audit record, the stores, and TripsView's REST routes; the pacing of a
customer's messages; and the check that nothing is lost and nothing told twice.

The walks read their events from the audit record, which holds every event of the five
contexts named by the stack's `AUDIT_CONTEXTS`. A test never sleeps for an outcome: it waits
for an event in the record, a row, or a request of the scripted model, reading again every half
second until `PATIENCE` seconds have passed.
"""

import json
import os
import time
import urllib.request
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

import psycopg
from agentic_eda.contracts import render_key
from agentic_eda.journal import handled_label
from gate_support.records import read_audit, read_messages
from gate_support.scripted import answering, scripted_only, turns_of, unanswered
from travel_agency import event_types

from chat import Chat
from phone import Phone

# The label of the Front Desk's notes of handled events, on its table of customers.
FRONT_DESK_HANDLED = handled_label("FrontDesk", "customers")

# The two events of each channel, by the channel of a stored row: a customer's message sent, and
# an entry of the Front Desk's announced. The gate reads both of every channel.
SENT_ON = {
    "chat": event_types.CHAT_CUSTOMER_SENT,
    "sms": event_types.SMS_CUSTOMER_SENT,
}
ANNOUNCED_ON = {
    "chat": event_types.CHAT_FRONT_DESK_SENT,
    "sms": event_types.SMS_FRONT_DESK_SENT,
}

# Seconds to wait for one event, row or request: a real model's turn may take minutes where the
# scripted model's takes a moment.
PATIENCE = 90 if answering() else 300
EVERY = 0.5  # seconds between two readings

# The eight facts of other contexts told to the customer by the Front Desk.
TOLD = {
    event_types.TRIP_CREATED,
    event_types.TRIP_REQUEST_REJECTED,
    event_types.PROPOSAL_READY,
    event_types.CLARIFICATION_REQUESTED,
    event_types.ITINERARY_APPROVED,
    event_types.TRIP_ACTION_REFUSED,
    event_types.SUGGESTION_PACK_READY,
    event_types.SUPPORT_TICKET_RESOLVED,
}


def waited[T](found: Callable[[], T | None], what: str, patience: float = PATIENCE) -> T:
    """The first value other than None returned by `found`, read again until it comes."""
    deadline = time.monotonic() + patience
    while True:
        value = found()
        if value is not None:
            return value
        if time.monotonic() > deadline:
            raise AssertionError(f"waited {patience} s for {what}")
        time.sleep(EVERY)


# --- the audit record


def audit_record() -> list[dict]:
    """Every event recorded so far by the audit consumer, in the order recorded: none before
    its first, since the consumer creates the file then. A last line still being written is left
    for the next reading (`read_audit`)."""
    return read_audit(os.environ["AUDIT_LOG"]) or []


def events(event_type: str, **attributes) -> list[dict]:
    """The events of a type in the audit record, each once by its id, with the attributes given
    (`correlationid`, `causationid`, `partitionkey`) and, under `data`, the fields given."""
    data = attributes.pop("data", {})
    seen, found = set(), []
    for event in audit_record():
        if event["type"] != event_type or event["id"] in seen:
            continue
        if all(event.get(k) == v for k, v in attributes.items()) and all(
            event["data"].get(k) == v for k, v in data.items()
        ):
            seen.add(event["id"])
            found.append(event)
    return found


def receipts(sent_id: str) -> list[dict]:
    """Every record of a `MessageReceived` caused by the customer's message of the id given,
    each record counted, so a receipt published twice under one id is counted twice."""
    return [
        e
        for e in audit_record()
        if e["type"] == event_types.MESSAGE_RECEIVED and e["causationid"] == sent_id
    ]


def announced(**attributes) -> list[dict]:
    """The events announcing an entry of the Front Desk's, on any channel, with the attributes
    given, each once: those of one activation are on one channel, in the order published."""
    return [e for event_type in ANNOUNCED_ON.values() for e in events(event_type, **attributes)]


# The types naming their trip by their `subject`: a subject is its publisher's, and Booking is
# the one requester of planning here, so the subject of a planning event is a trip's id.
PLANNING = {event_types.PLAN_REQUESTED, event_types.PLAN_PROPOSED}


def lanes(trip_id: int, *items: int) -> list[str]:
    """The keys of a trip's plan requests for the items given, as the library renders them from
    the trip and the item, sorted: a test compares the keys of the events read with these,
    whole."""
    return sorted(render_key((trip_id, item)) for item in items)


def of_trip(trip_id: int, event_type: str, caused_by: dict | None = None) -> list[dict]:
    """The events of a type about one trip, or only those caused by the event given: a planning
    event by its `subject`, a booking event by the trip's id in its data, each read strictly, so
    an event of the type with no such attribute or field raises."""
    if event_type in PLANNING:
        found = [e for e in events(event_type) if e["subject"] == str(trip_id)]
    else:
        found = [e for e in events(event_type) if e["data"]["trip_id"] == trip_id]
    return found if caused_by is None else [e for e in found if e["causationid"] == caused_by["id"]]


def one(event_type: str, what: str, **attributes) -> dict:
    """The one event of a type with these attributes, waited for."""
    return only(lambda: events(event_type, **attributes), f"{event_type} for {what}")


def only(read: Callable[[], list[dict]], what: str) -> dict:
    """The one event returned by `read`, waited for; more than one fails."""

    def found():
        each = read()
        assert len(each) <= 1, f"{len(each)} {what}"
        return each[0] if each else None

    return waited(found, what)


def told(fact: dict) -> dict:
    """The `*FrontDeskSent` of the record telling a fact, waited for: the fact's activation
    stages it after the record of a choice ended by it, if one was held, and that record has
    its own event."""
    what = f"the record telling {fact['type']} {fact['id']}"

    def found():
        each = announced(causationid=fact["id"])
        if not each:
            return None
        rows = {m["seq"]: m for m, _ in messages_of(each[0]["data"]["customer_id"])}
        telling = [
            e for e in each if rows.get(e["data"]["seq"], {}).get("record_type") == "fact_received"
        ]
        assert len(telling) <= 1, f"{len(telling)} records of {what}"
        return telling[0] if telling else None

    return waited(found, what)


def words(received: dict, what: str) -> dict:
    """The `*FrontDeskSent` of a turn's `agent` entry, the model's words, waited for. A turn
    publishes its records of a choice before it, so they are published by then, and its records
    of what was sent after it."""
    return only(lambda: announced(causationid=received["id"], data={"kind": "agent"}), what)


def entries(received: dict) -> list[dict]:
    """Every `*FrontDeskSent` of a turn, in the order published: its records of a choice, its
    words, then its records of what was sent."""
    return announced(causationid=received["id"])


@dataclass
class Exchange:
    """A customer's message and what came of it: the event published for it, the reply, and the
    facts of its workflow, each told."""

    text: str
    posted: str  # the id of the message's event, the workflow's correlation id
    received: dict  # the `MessageReceived` of the message stored
    reply: dict  # the `*FrontDeskSent` of the turn's `agent` entry, the model's words
    facts: list[dict] = field(default_factory=list)

    def records(self) -> list[dict]:
        """The `*FrontDeskSent` of each record of the turn, in order."""
        return [e for e in entries(self.received) if e["data"].get("kind") == "record"]

    def fact(self, event_type: str) -> dict:
        (found,) = [f for f in self.facts if f["type"] == event_type]
        return found

    def then(self, *facts: str) -> "Exchange":
        """Wait for each fact of the workflow named, of a type given, in that order, to be told."""
        for event_type in facts:

            def next_one(event_type=event_type):
                known = {f["id"] for f in self.facts}
                each = events(event_type, correlationid=self.posted)
                each = [e for e in each if e["id"] not in known]
                return each[0] if each else None

            fact = waited(next_one, f"{event_type} of the workflow of {self.text!r}")
            told(fact)
            self.facts.append(fact)
        return self


def exchange(channel: Chat | Phone, text: str, *facts: str) -> Exchange:
    """Post a message on a channel, and wait for its reply and for each fact of its workflow named
    to be told: the next message is posted only once they are, so no fact commits during a later
    turn by the test's own pacing."""
    posted = channel.post(text)
    received = one(event_types.MESSAGE_RECEIVED, text, causationid=posted)
    reply = words(received, f"the words answering {text!r}")
    return Exchange(text, posted, received, reply).then(*facts)


@scripted_only
def every_request_answered() -> None:
    """The scripted model answered every request so far."""
    assert unanswered() == []


@scripted_only
def answered_by_one_turn(text: str) -> None:
    """One turn of the Front Desk on the scripted model's record answers the customer's message."""
    assert len(turns_of(text)) == 1


def record_of(stored: dict, told_event: dict) -> dict:
    """The stored row of an entry announced, or nothing where none is stored."""
    return stored.get(told_event["data"]["customer_id"], {}).get(told_event["data"]["seq"], {})


def failed_turn(row: dict) -> bool:
    """Whether a row is the record of a turn failed at the limit of model requests."""
    return row.get("record_type") == "turn_failed"


def an_ending(row: dict) -> bool:
    """Whether a row is the record of a choice ended by a later entry, staged by the entry's
    activation just before the entry."""
    return row.get("record_type") == "choice_ended" and row.get("cause") == "later_entry"


# --- the stores, and TripsView


def rows(query: str, *values) -> list[tuple]:
    with psycopg.connect(os.environ["STATE_STORE_URL"]) as connection:
        return connection.execute(query, values).fetchall()


def trip_row(trip_id: int) -> tuple[str, int, dict]:
    """A trip's row in the Booking agent's store: its status, its version, and its state."""
    ((state, version),) = rows("SELECT state, version FROM booking.trips WHERE id = %s", trip_id)
    return state["status"], version, state


def messages_of(customer_id: int) -> list[tuple[dict, int]]:
    """A customer's stored messages, each with its row's version, in the order of `seq`."""
    return read_messages(os.environ["STATE_STORE_URL"], customer_id)


def handled(customer_id: int, event_id: str) -> bool:
    """Whether the Front Desk committed an activation of the event for the customer: the commit of
    the `Customer` records the event's id, and an event acknowledged as never to be handled leaves
    no record."""
    query = (
        "SELECT 1 FROM customer.handled_events"
        " WHERE namespace = %s AND scope_id = %s AND event_id = %s"
    )
    return bool(rows(query, FRONT_DESK_HANDLED, str(customer_id), event_id))


def trip_read(customer_id: int, trip_id: int) -> dict:
    """A trip as TripsView's REST route returns it."""
    address = f"{os.environ['TRIPS_VIEW_URL']}/customers/{customer_id}/trips/{trip_id}"
    with urllib.request.urlopen(address, timeout=10) as response:
        return json.loads(response.read())


# --- nothing lost and nothing told twice


# Whether an outbound entry of each kind faces the customer, as the Front Desk's table of kinds
# places it (`front_desk/messages.py`, `PLACEMENTS`): a turn's calls (`run`) are told to nobody.
# A kind missing here raises, and so does a row with no kind.
FACING = {"agent": True, "record": True, "run": False}


def facing(row: dict) -> bool:
    kind = row.get("kind")
    if kind not in FACING:
        raise ValueError(f"no placement for an entry of kind {kind!r}")
    return FACING[kind]


def replied_on(stored: dict[int, dict], correlation: str) -> str | None:
    """The channel of the Front Desk's reply in a workflow, its last `agent` entry; None where the
    workflow holds none."""
    replies = [m for m in stored.values() if m["correlation_id"] == correlation]
    replies = [m for m in replies if m.get("kind") == "agent"]
    return replies[-1]["channel"] if replies else None


def nothing_lost_and_nothing_told_twice() -> list[str]:
    """Every breach of "nothing lost and nothing told twice" in the audit record and the store,
    as words; none where it holds.

    Every customer's message of each channel, counted once by its event's id, has one inbound
    message, stored and received on its event's channel, and its activation either a turn's
    entries, one entry of the model's words beside its other records and
    no record of the turn failed, or the record of the turn failed beside nothing but the record of
    a choice it ended, or no entry at all, its message answered by one turn of another message's
    activation; every inbound message is answered by exactly one turn, read from the `answers` of
    the turn's closing entry (its words, or the record of the turn failed), and a turn answers
    the message of its own activation, each of its rows told naming that message as its turn
    (`turn`); every row of a turn, its calls among them, is on the channel of the newest message
    answered by the turn; every fact of the eight classes in a workflow begun by a stored
    message has one record of the fact and one `*FrontDeskSent` for
    it, beside nothing but the record of a choice it ended, each on the channel of the workflow's
    `agent` entry, and none of its rows names a turn;
    every `seq` of a customer occurs once,
    with no gap; every row of `messages` stands at version 1; a customer's outbound entries stored
    are the ones told, by their `seq`, so an entry stored twice and told once is found; and each
    entry is told under its own `kind`, by the event of its own channel."""
    breaches = []
    sent = [(on, e) for on, event_type in SENT_ON.items() for e in events(event_type)]
    received = Counter(e["causationid"] for e in events(event_types.MESSAGE_RECEIVED))
    announced_on = [(on, e) for on, type_ in ANNOUNCED_ON.items() for e in events(type_)]
    told_events = [e for _, e in announced_on]
    words_by_cause = Counter(
        e["causationid"] for e in told_events if e["data"].get("kind") == "agent"
    )
    stored = {}
    for customer_id in sorted({e["data"]["customer_id"] for _, e in sent}):
        messages = messages_of(customer_id)
        stored[customer_id] = {m["seq"]: m for m, _ in messages}
        seqs = [m["seq"] for m, _ in messages]
        if seqs != list(range(1, len(seqs) + 1)):
            breaches.append(f"customer {customer_id}: the seqs are {seqs}")
        breaches += [
            f"customer {customer_id}: message {m['seq']} stands at version {version}"
            for m, version in messages
            if version != 1
        ]
    workflows = set()
    answering = Counter()  # the turns answering each message, by customer and `seq`
    for channel, message in sent:
        customer_id, correlation = message["data"]["customer_id"], message["correlationid"]
        inbound = [
            m
            for m in stored[customer_id].values()
            if m["direction"] == "inbound" and m["correlation_id"] == correlation
        ]
        if len(inbound) != 1 or received[message["id"]] != 1:
            counted = f"{len(inbound)} stored, {received[message['id']]} received"
            breaches.append(f"{message['id']}: {counted}")
            continue
        workflows.add(correlation)
        (receipt,) = events(event_types.MESSAGE_RECEIVED, causationid=message["id"])
        if not channel == inbound[0]["channel"] == receipt["data"]["channel"]:
            breaches.append(
                f"{message['id']}: sent on {channel}, stored on {inbound[0]['channel']}, "
                f"received on {receipt['data']['channel']}"
            )
        turn = [e for e in told_events if e["causationid"] == receipt["id"]]
        if not turn:  # answered by another message's turn, checked below
            continue
        closing = [record_of(stored, e) for e in turn]
        closing = [row for row in closing if row.get("kind") == "agent" or failed_turn(row)]
        answers = sorted({seq for row in closing for seq in row.get("answers") or []})
        answering.update((customer_id, seq) for seq in answers)
        if receipt["data"]["seq"] not in answers:
            breaches.append(f"{message['id']}: its turn answers {answers}, not its own message")
        named = {record_of(stored, e).get("turn") for e in turn}
        if named != {receipt["data"]["seq"]}:
            listed = sorted(named, key=str)
            breaches.append(f"{message['id']}: the rows of its turn name the turns {listed}")
        if answers:
            newest = stored[customer_id].get(max(answers), {}).get("channel")
            own = receipt["data"]["seq"]
            written = [m for m in stored[customer_id].values() if m.get("turn") == own]
            on = sorted({m["channel"] for m in written})
            if on and on != [newest]:
                breaches.append(
                    f"{message['id']}: its turn answers message {max(answers)}, on {newest}, "
                    f"with rows on {', '.join(on)}"
                )
        failed = [e for e in turn if failed_turn(record_of(stored, e))]
        others = [e for e in turn if e not in failed and not an_ending(record_of(stored, e))]
        if failed and others:
            breaches.append(
                f"{message['id']}: the record of the turn failed beside {len(others)} other entries"
            )
        elif not failed and words_by_cause[receipt["id"]] != 1:
            breaches.append(f"{message['id']}: {words_by_cause[receipt['id']]} entries of words")
    for customer_id in sorted(stored):
        for m in stored[customer_id].values():
            turns = answering[(customer_id, m["seq"])]
            if m["direction"] == "inbound" and turns != 1:
                many = "no turn" if turns == 0 else f"{turns} turns"
                breaches.append(f"customer {customer_id}: message {m['seq']} is answered by {many}")
    for event_type in TOLD:
        for fact in events(event_type):
            if fact.get("correlationid") not in workflows:
                continue
            telling = [e for e in told_events if e["causationid"] == fact["id"]]
            facts = [
                e for e in telling if record_of(stored, e).get("record_type") == "fact_received"
            ]
            others = [e for e in telling if e not in facts and not an_ending(record_of(stored, e))]
            if len(facts) != 1 or others:
                breaches.append(f"{event_type} {fact['id']}: told {len(telling)} times")
            answered_on = replied_on(stored[fact["data"]["customer_id"]], fact["correlationid"])
            told_on = sorted({row["channel"] for e in telling if (row := record_of(stored, e))})
            if told_on and told_on != [answered_on]:
                breaches.append(
                    f"{event_type} {fact['id']}: told on {', '.join(told_on)}, its request "
                    f"answered on {answered_on}"
                )
            if any(record_of(stored, e).get("turn") is not None for e in telling):
                breaches.append(f"{event_type} {fact['id']}: a row of its telling names a turn")
    told_seqs = {}
    for e in told_events:
        told_seqs.setdefault(e["data"]["customer_id"], set()).add(e["data"]["seq"])
    for customer_id in sorted(set(stored) | set(told_seqs)):
        outbound = {
            seq
            for seq, m in stored.get(customer_id, {}).items()
            if m["direction"] == "outbound" and facing(m)
        }
        told_ones = told_seqs.get(customer_id, set())
        breaches += [
            f"customer {customer_id}: message {seq} is told and not stored outbound"
            for seq in sorted(told_ones - outbound)
        ]
        breaches += [
            f"customer {customer_id}: message {seq} is stored outbound and not told"
            for seq in sorted(outbound - told_ones)
        ]
    for channel, e in announced_on:
        row = record_of(stored, e)
        if row and row["channel"] != channel:
            breaches.append(f"{e['id']}: announced on {channel}, stored on {row['channel']}")
        if row and row.get("kind") != e["data"].get("kind"):
            breaches.append(
                f"{e['id']}: told as {e['data'].get('kind')}, stored as {row.get('kind')}"
            )
    return breaches
