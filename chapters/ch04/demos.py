"""The Python side of `demos.sh`: the scripted model's rules of each act, and the check of each act.

`demos.sh` runs the README's commands, and runs this script in the image of the acts (the
chapter mounted at /chapter): before each act on the scripted model, to load the act's rules,
and after each act, to check its outcome. A check reads the act's outcome from records: the
events in the audit record, each customer's entries as the Front Desk stored them, and, on the
scripted model, its record of requests. It never reads a component's log lines or a model's
words, where a reworded line would pass for an act with no outcome.

On the scripted model, a check asks for what the README says each act shows. With `--real`, the
model of the reader's `.env` answers, so a check asks only for the outcome named by the README:
the events and the stored entries, never a value written by the scripted answers. The messages of
Act 5 are fixed in both modes, so both ask for the dates and the option stated by them.

Inside the stack:

    python demos.py script-model <act>    loads the rules of the act into the scripted model
    python demos.py check <act>           exits 0 once the act has ended as the README says
"""

import asyncio
import json
import os
import sys
import time
from dataclasses import dataclass, field
from datetime import date, timedelta

import another_customers_trip
import customer
import delivered_twice
import text_messages
from web_chat import ANNA, ASKS, CUSTOMER_IDS, DAVID, LABELS, TO_BOOKING, said, trips_of

from gate_support import days
from gate_support.records import read_audit, read_messages
from gate_support.scripted import (
    BOOKING,
    FRONT_DESK,
    PROPOSE_TOOLS,
    answering,
    calls,
    on_message,
    option,
    planner,
    presenting,
    read_then_change,
    record,
    replies,
    says,
    scoping,
    script,
    wish,
)
from travel_agency import event_types as types
from travel_agency.events.customer import FORMS, Channel
from travel_agency.reference import proposal_reference, trip_reference

ANNA_ID, DAVID_ID = CUSTOMER_IDS[ANNA], CUSTOMER_IDS[DAVID]
DAY = timedelta(days=1)
PATIENCE = 60  # seconds for the last records of an act to be written
EVERY = 2  # seconds between two readings
NEW_TRIP = ("booking_desk", "new_trip")  # the desk and the request of a new trip's marker


@dataclass
class Records:
    """What a check reads: every line of the audit record (an event a delivery, in the order
    recorded), each customer's stored entries by the customer's id, in the order of `seq`, and
    the scripted model's record of requests, None where the reader's model answers."""

    audit: list[dict]
    rows: dict[int, list[dict]]
    requests: dict | None

    def events(self, event_type: str, **data) -> list[dict]:
        """The events of a type, each once by its id, holding the fields given in their data."""
        seen, found = set(), []
        for event in self.audit:
            if event["type"] != event_type or event["id"] in seen:
                continue
            if all(event["data"].get(key) == value for key, value in data.items()):
                seen.add(event["id"])
                found.append(event)
        return found

    def trips(self, customer_id: int) -> list[dict]:
        """The trips opened for a customer, by their `booking.TripCreated`, in the order of id."""
        created = self.events(types.TRIP_CREATED, customer_id=customer_id)
        return sorted(created, key=lambda event: event["data"]["trip_id"])

    def of_trip(self, event_type: str, trip: dict) -> list[dict]:
        return self.events(event_type, trip_id=trip["data"]["trip_id"])

    def entries(self, customer_id: int, **fields) -> list[dict]:
        """A customer's stored entries holding the fields given."""
        rows = self.rows.get(customer_id, [])
        return [row for row in rows if all(row.get(k) == v for k, v in fields.items())]


# --- the check of each act


def findings(act: int, records: Records, first: date) -> list[str]:
    """The README's promises for the end of the act, each one missing from the records: none when
    the act has ended as told. `first` is the first day of the acts' trips."""
    found = CHECKS[act](records, first)
    if records.requests is not None:
        found += scripted_findings(records.requests)
    return found


def trip_findings(records: Records, trip: dict) -> list[str]:
    """A new trip as the README tells it: the turn sending the request marks it under its words and
    stores the record of what was sent, and the trip opened and each of its proposals are told."""
    trip_id = trip["data"]["trip_id"]
    requested = [e for e in records.events(types.TRIP_REQUESTED) if e["id"] == trip["causationid"]]
    if not requested:
        return [f"trip {trip_id} answers no {types.TRIP_REQUESTED} of the audit record"]
    workflow = requested[0]["correlationid"]
    found = []
    words = records.entries(ANNA_ID, kind="agent", correlation_id=workflow)
    if not any((each["desk"], each["request"]) == NEW_TRIP for row in words for each in row.get("sent") or []):  # fmt: skip
        found.append(
            f"no entry of the front desk's words marks the new trip of trip {trip_id} as sent to "
            "the booking desk"
        )
    if not records.entries(ANNA_ID, record_type="request_sent", correlation_id=workflow):
        found.append(f"the turn sending trip {trip_id} stored no record of what was sent")
    proposals = records.of_trip(types.PROPOSAL_READY, trip)
    if not proposals:
        found.append(f"trip {trip_id} has no {types.PROPOSAL_READY}")
    for fact in [trip, *proposals]:
        found += told_findings(records, fact, trip_id)
    return found


def told_findings(records: Records, fact: dict, trip_id: int, channel: Channel = "chat") -> list[str]:  # fmt: skip
    if telling(records, fact, channel):
        return []
    return [
        f"{fact['type']} {fact['id']} of trip {trip_id} is told in no record on the channel "
        f"{channel}"
    ]


def telling(records: Records, fact: dict, channel: Channel) -> list[dict]:
    """The records telling a fact on a channel, by the fact's id."""
    customer_id = fact["data"]["customer_id"]
    return records.entries(
        customer_id, record_type="fact_received", event_id=fact["id"], channel=channel
    )


def annas_trip(records: Records, act: int) -> tuple[dict | None, list[str]]:
    """The trip of the act: Act 1 opens Anna's first trip, and Act 2 her second."""
    trips = records.trips(ANNA_ID)
    if len(trips) != act:
        return None, [f"Anna holds {len(trips)} trip(s) by the end of Act {act}, where {act} are due"]  # fmt: skip
    return trips[-1], []


def act_1(records: Records, first: date) -> list[str]:
    """A trip in one chat: the trip opened and proposed, an option restated in a record and
    passed on by a yes, and the approval told."""
    trip, found = annas_trip(records, 1)
    if trip is None:
        return found
    trip_id = trip["data"]["trip_id"]
    found += trip_findings(records, trip)
    selections = records.of_trip(types.OPTION_SELECTION_REQUESTED, trip)
    approvals = records.of_trip(types.ITINERARY_APPROVED, trip)
    if not selections:
        found.append(f"no option of trip {trip_id} was passed on: 0 {types.OPTION_SELECTION_REQUESTED}")  # fmt: skip
    elif len(selections) > 1:
        found.append(f"{len(selections)} options of trip {trip_id} were passed on, where one is")
    if len(approvals) != 1:
        found.append(f"trip {trip_id} has {len(approvals)} {types.ITINERARY_APPROVED}, where the act ends on one")  # fmt: skip
    if found:
        return found
    (selection,), (approved,) = selections, approvals
    found += told_findings(records, approved, trip_id)
    found += choice_findings(records, selection, trip_id)
    if records.requests is not None:
        found += scripted_trip_findings(records, trip, act_1_trip(first))
        chosen = (approved["data"]["proposal"], approved["data"]["rank"])
        if chosen != CHOSEN:
            found.append(f"the option approved is {chosen}, where the scripted customer chooses {CHOSEN}")  # fmt: skip
    return found


def choice_findings(records: Records, selection: dict, trip_id: int) -> list[str]:
    """The choice passed on is told in a record, after the record restating the same option."""
    sent = records.entries(ANNA_ID, record_type="choice_sent", event_id=selection["id"], channel="chat")  # fmt: skip
    if not sent:
        return [f"the choice passed on for trip {trip_id} is told in no record of the chat"]
    chosen = selection["data"]
    restated = records.entries(
        ANNA_ID,
        record_type="choice_awaiting",
        channel="chat",
        seq=sent[0].get("awaiting_seq"),
        trip_id=trip_id,
        proposal=chosen["proposal"],
        rank=chosen["rank"],
    )
    if not restated:
        return [f"the choice passed on for trip {trip_id} follows no record of the option restated"]  # fmt: skip
    return []


def act_2(records: Records, first: date) -> list[str]:
    """Two parties and a journey that may move a day: the trip opened and its first proposal told."""
    trip, found = annas_trip(records, 2)
    if trip is None:
        return found
    found += trip_findings(records, trip)
    if records.requests is not None and not found:
        found += scripted_trip_findings(records, trip, act_2_trip(first))
    return found


def davids_messages(records: Records) -> list[dict]:
    """David's messages, each once by its event's id, in the order recorded."""
    return records.events(types.CHAT_CUSTOMER_SENT, customer_id=DAVID_ID)


def act_3(records: Records, first: date) -> list[str]:
    """A message delivered twice: two deliveries under one id, the message stored once, one
    `customer.MessageReceived`, and one reply."""
    messages = davids_messages(records)
    if len(messages) != 1:
        return [f"David sent {len(messages)} message(s) by the end of Act 3, where 1 is due"]
    id = messages[0]["id"]
    found = []
    delivered = sum(1 for event in records.audit if event["id"] == id)
    if delivered != 2:
        found.append(f"the audit record holds David's message {id} {delivered} time(s), where it is delivered twice")  # fmt: skip
    stored = records.entries(DAVID_ID, kind="customer", correlation_id=id)
    if len(stored) != 1:
        found.append(f"David's message {id} was stored {len(stored)} time(s), where it is stored once")  # fmt: skip
    received = [e for e in records.events(types.MESSAGE_RECEIVED) if e["causationid"] == id]
    if len(received) != 1:
        found.append(f"David's message {id} has {len(received)} {types.MESSAGE_RECEIVED}, where it has one")  # fmt: skip
    replies = [e for e in records.events(types.CHAT_FRONT_DESK_SENT, kind="agent") if e["correlationid"] == id]  # fmt: skip
    if len(replies) != 1:
        found.append(f"David's message {id} has {len(replies)} replies of the front desk, where it has one")  # fmt: skip
    return found


def act_4(records: Records, first: date) -> list[str]:
    """Another customer's trip: David's message naming Anna's latest trip is answered with no
    request sent, and David holds no trip."""
    messages = davids_messages(records)
    if len(messages) != 2:
        return [f"David sent {len(messages)} message(s) by the end of Act 4, where 2 are due"]
    id = messages[-1]["id"]
    found = []
    sent = [e["type"] for t in TO_BOOKING for e in records.events(t) if e["correlationid"] == id]
    if sent:
        found.append(f"a request of David's workflow {id} reached booking: {', '.join(sent)}")
    words = records.entries(DAVID_ID, kind="agent", correlation_id=id)
    if not words:
        found.append(f"no words of the front desk answer David's message {id}")
    elif any(row.get("sent") for row in words):
        found.append("the front desk's words answering David mark a request sent")
    davids = records.trips(DAVID_ID)
    if davids:
        found.append(f"David holds {len(davids)} trip(s), where he holds none")
    annas = records.trips(ANNA_ID)
    if records.requests is not None and annas:
        reference = annas[-1]["data"]["trip_reference"]
        if not refused_read(records.requests, reference):
            found.append(
                f"the front desk never read {reference} for David and was told no trip of his holds it"  # fmt: skip
            )
    return found


def act_5(records: Records, first: date) -> list[str]:
    """One conversation on two channels: the change of Act 1's trip texted, answered and proposed by
    SMS, the proposal in brief; a question in the chat answered there; and an option of the proposal
    restated, passed on and approved in the chat. The answer and the proposal come in either
    order."""
    trips = records.trips(ANNA_ID)
    if not trips:
        return ["Anna holds no trip, where Act 5 changes the trip of Act 1"]
    trip = trips[0]
    trip_id = trip["data"]["trip_id"]
    texts = records.events(types.SMS_CUSTOMER_SENT)
    if [each["data"]["from_phone"] for each in texts] != [text_messages.ANNAS_PHONE]:
        return [
            f"the audit record holds {len(texts)} texts, where Anna's one text is due and a number "
            "of no customer leaves none"
        ]
    text = texts[0]["id"]
    texted = records.entries(ANNA_ID, kind="customer", channel="sms", correlation_id=text)
    if len(texted) != 1:
        return [f"Anna's text {text} was stored {len(texted)} time(s) by SMS, where it is stored once"]  # fmt: skip
    found = channel_findings(records) + answer_findings(records, texted[0])
    changes = [e for e in records.of_trip(types.TRIP_CHANGE_REQUESTED, trip) if e["correlationid"] == text]  # fmt: skip
    if not changes:
        return [*found, f"Anna's text sent no {types.TRIP_CHANGE_REQUESTED} for trip {trip_id}"]
    proposals = records.of_trip(types.PROPOSAL_READY, trip)
    answering_it = [e for e in proposals if e["correlationid"] == text]
    if not answering_it:
        return [*found, f"the change of trip {trip_id} sent by the text {text} has no {types.PROPOSAL_READY}"]  # fmt: skip
    changed = answering_it[0]
    for fact, channel in ((proposals[0], "chat"), (changed, "sms")):
        found += told_findings(records, fact, trip_id, channel)
        found += form_findings(records, fact, channel)
    chats = [row for row in records.entries(ANNA_ID, kind="customer", channel="chat") if row["seq"] > texted[0]["seq"]]  # fmt: skip
    if chats:
        found += answer_findings(records, chats[0])
    else:
        found.append("Anna wrote nothing in the chat after her text")
    found += moved_findings(records, trip, changes[-1])
    found += approval_findings(records, trip, changed["data"]["proposal"])
    if records.requests is not None and not found:
        found += scripted_change_findings(changes[-1], first)
    return found


def moved_findings(records: Records, trip: dict, change: dict) -> list[str]:
    """The dates of the change, stated by the text: the flight home on the day after the one in
    force, and the hotel until that day. The requirements in force are those of the revision
    answered by the change, held by the fact opening the trip or changing it."""
    trip_id, revision = trip["data"]["trip_id"], change["data"]["requirements_revision"]
    facts = [trip, *records.of_trip(types.TRIP_CHANGED, trip)]
    before = [e["data"] for e in facts if e["data"]["requirements_revision"] == revision]
    if not before:
        return [f"the change of trip {trip_id} answers revision {revision}, held by no fact"]
    due = text_messages.home_a_day_later(before[0]["requirements"]).isoformat()
    wanted = [item["wanted"] for item in change["data"]["requirements"]["items"]]
    home = [each["journeys"][-1]["departure_date"] for each in wanted if each["kind"] == "flights"]
    until = [each["check_out"] for each in wanted if each["kind"] == "stay"]
    return [
        f"the change of trip {trip_id} {said} {held}, where Anna's text asks for {due}"
        for said, held in (("flies home on", home), ("keeps the hotel until", until))
        if held != [due]
    ]


def approval_findings(records: Records, trip: dict, proposal: int) -> list[str]:
    """One option of the proposal passed on, restated before, and approved, each told in the chat:
    the option named by the act's script."""
    trip_id = trip["data"]["trip_id"]
    found, passed = [], {}
    for event_type, due in (
        (types.OPTION_SELECTION_REQUESTED, "the act passes on one"),
        (types.ITINERARY_APPROVED, "the act ends on one"),
    ):
        events = [e for e in records.of_trip(event_type, trip) if e["data"]["proposal"] == proposal]
        passed[event_type] = events
        if len(events) != 1:
            found.append(f"proposal {proposal} of trip {trip_id} has {len(events)} {event_type}, where {due}")  # fmt: skip
    if found:
        return found
    (selection,), (approved,) = passed.values()
    found += choice_findings(records, selection, trip_id)
    found += told_findings(records, approved, trip_id)
    if (rank := approved["data"]["rank"]) != text_messages.OPTION:
        found.append(
            f"option {rank} of proposal {proposal} of trip {trip_id} is approved, where the act's "
            f"script chooses option {text_messages.OPTION}"
        )
    return found


def answer_findings(records: Records, message: dict) -> list[str]:
    """A message of Anna's answered by the front desk's words on its own channel."""
    words = records.entries(ANNA_ID, kind="agent", channel=message["channel"])
    if any(message["seq"] in row["answers"] for row in words):
        return []
    return [
        f"no words of the front desk on the channel {message['channel']} answer message "
        f"{message['seq']}"
    ]


def channel_findings(records: Records) -> list[str]:
    """The channel of every entry of Anna's written by the Front Desk: a turn's entries stand on the
    channel of the newest message answered by it, and a fact's record on the channel of the front
    desk's words in the fact's workflow."""
    rows = records.entries(ANNA_ID)
    channels = {row["seq"]: row["channel"] for row in rows}
    newest = {row["turn"]: max(row["answers"]) for row in rows if row.get("answers")}
    replied = {row["correlation_id"]: row["channel"] for row in rows if row["kind"] == "agent"}
    found, turns = [], set()
    for row in rows:
        turn, channel = row.get("turn"), row["channel"]
        if turn in newest and turn not in turns and channel != channels[newest[turn]]:
            turns.add(turn)
            found.append(
                f"the turn {turn} wrote on {channel}, where the newest message answered, "
                f"{newest[turn]}, was written on {channels[newest[turn]]}"
            )
        if row.get("record_type") == "fact_received":
            due = replied.get(row["correlation_id"])
            if channel != due:
                found.append(
                    f"entry {row['seq']} tells a fact on the channel {channel}, where the reply of "
                    f"its workflow stands on the channel {due}"
                )
    return found


def form_findings(records: Records, proposal: dict, channel: Channel) -> list[str]:
    """The record of a proposal in the form declared by its channel: its quoted parts, in their
    order, are those of that form, and no other."""
    form = FORMS[channel].records
    due = quoted_parts(proposal["data"], form)
    return [
        f"the record of {proposal['type']} {proposal['id']} on the channel {channel} quotes "
        f"{held}, where a {form} record quotes {due}"
        for record in telling(records, proposal, channel)
        if (held := [quoted(part["text"], part.get("wish")) for part in record["parts"] if part.get("quoted_from")]) != due  # fmt: skip
    ]


def quoted_parts(proposal: dict, form: str) -> list[str]:
    """The quoted parts of a proposal's record, from the fact's own fields: each option's label, in
    a full record its rationale and the likings not met by each fare, and the wishes given up; then
    the label and the summary of each suggestion."""
    due = []
    for option in proposal["itineraries"]:
        due.append(quoted(option["label"]))
        if form == "full":
            due.append(quoted(option["rationale"]))
            due += [quoted(each, "not_met") for pick in option["picks"] for each in pick["fare"]["breaks"]]  # fmt: skip
        due += [quoted(each["wish"]["words"], "not_met") for each in option["gives_up"]]
    for each in proposal["suggestions"]:
        due += [quoted(each["label"]), quoted(each["summary"])]
    return due


def quoted(text: str, wish: str | None = None) -> str:
    """A quoted part as compared: a desk's text, or, for a wish, what the part's field says of it,
    since code writes the names of the parties into its words."""
    return on_one_line(text) if wish is None else f"a wish {wish}"


def on_one_line(text: str) -> str:
    """A desk's text as a quoted part holds it: its line breaks replaced by spaces."""
    return " ".join(text.splitlines())


CHECKS = {1: act_1, 2: act_2, 3: act_3, 4: act_4, 5: act_5}


# --- what the scripted answers make every run show


@dataclass(frozen=True)
class Trip:
    """A trip as the scripted model's request states it, in the terms of the request sent."""

    parties: list[str]
    items: list[tuple]
    budgets: list[tuple]
    wishes: list[tuple] = field(default_factory=list)  # as read by booking for a trip opened


def stated(requirements: dict) -> tuple[list[str], list[tuple], list[tuple]]:
    """The parties' names, the items and the budgets of a request, as values to compare: an item
    by its number, kind and parties, with each journey and its window or the stay's city, dates and
    rooms; a budget by what it covers, its highest total and its firmness."""
    names = [party["name"] for party in requirements["parties"]]
    items = []
    for item in requirements["items"]:
        wanted, parties = item["wanted"], [p["party"] for p in item["parties"]]
        if wanted["kind"] == "flights":
            details = [
                (j["origin"], j["destination"], j["departure_date"], j.get("days_before"), j.get("days_after"))  # fmt: skip
                for j in wanted["journeys"]
            ]
        else:
            details = (wanted["city"], wanted["check_in"], wanted["check_out"], wanted.get("rooms"))
        items.append((item["item"], wanted["kind"], parties, details))
    budgets = [
        (
            budget["covers"]["kind"],
            budget["at_most"]["amount"]["amount"],
            budget["at_most"]["amount"]["currency"],
            budget["at_most"]["firm"],
        )
        for budget in requirements["budgets"]
    ]
    return names, items, budgets


def read_wishes(created: dict) -> list[tuple]:
    """The wishes of a trip opened: id, parties asking, words, and the items where each applies."""
    return [
        (w["id"], w["asked_by"], w["words"], w["applies_to"].get("items", "trip"))
        for w in created["data"]["wishes"]
    ]


def scripted_trip_findings(records: Records, trip: dict, wanted: Trip) -> list[str]:
    trip_id = trip["data"]["trip_id"]
    (requested,) = [e for e in records.events(types.TRIP_REQUESTED) if e["id"] == trip["causationid"]]  # fmt: skip
    names, items, budgets = stated(requested["data"])
    found = [
        f"the request of trip {trip_id} holds {what} {held}, where the scripted model sends {sent}"
        for what, held, sent in (
            ("parties", names, wanted.parties),
            ("items", items, wanted.items),
            ("budgets", budgets, wanted.budgets),
        )
        if held != sent
    ]
    if requested["data"].get("written_by") != 1:
        found.append(f"the words of trip {trip_id} are written by party {requested['data'].get('written_by')}, where Anna, party 1, writes them")  # fmt: skip
    wishes = read_wishes(trip)
    if wishes != wanted.wishes:
        found.append(f"trip {trip_id}'s wishes as read are {wishes}, where the scripted model reads {wanted.wishes}")  # fmt: skip
    return found


def scripted_change_findings(change: dict, first: date) -> list[str]:
    """The change as the scripted model states it."""
    trip_id, wanted = change["data"]["trip_id"], act_5_trip(first)
    names, items, budgets = stated(change["data"]["requirements"])
    return [
        f"the change of trip {trip_id} holds {what} {held}, where the scripted model sends {sent}"
        for what, held, sent in (
            ("parties", names, wanted.parties),
            ("items", items, wanted.items),
            ("budgets", budgets, wanted.budgets),
        )
        if held != sent
    ]


def scripted_findings(requests: dict) -> list[str]:
    """A request of a component with no rule to answer it: the scripted model refused it."""
    unanswered = requests["unanswered"]
    if not unanswered:
        return []
    models = ", ".join(sorted({record["model"] for record in unanswered}))
    return [f"the scripted model answered no rule to {len(unanswered)} request(s) of: {models}"]


def refused_read(requests: dict, reference: str) -> bool:
    """Whether the Front Desk's model called `get_trip` with the reference given, and the tool
    answered with the cause `no_such_trip`: a tool's answer is a JSON object of fields."""
    for request in requests["answered"]:
        if request["model"] != "front-desk":
            continue
        reads = {
            call["id"]
            for message in request["messages"]
            for call in message.get("tool_calls") or []
            if call["function"]["name"] == "get_trip"
            and json.loads(call["function"]["arguments"]).get("trip_reference") == reference
        }
        for message in request["messages"]:
            if message.get("role") == "tool" and message.get("tool_call_id") in reads:
                if answer_of(message).get("cause") == "no_such_trip":
                    return True
    return False


def answer_of(message: dict) -> dict:
    try:
        answer = json.loads(message.get("content") or "")
    except ValueError:
        return {}
    return answer if isinstance(answer, dict) else {}


# --- the acts on the scripted model

CUSTOMER = "customer"  # the scripted customer's model: LLM_MODEL is openai/customer in compose.demos.yaml
TRIPS = 20  # the trip ids a choice is scripted for: the store generates the id of Act 1's trip
CHOSEN = (1, 2)  # the proposal and the rank chosen by the scripted customer of Act 1
YES = "Yes, that is the one."
CHANGED = 2  # the number of the proposal answering Act 5's change: Act 1 holds the first


def act_1_message(first: date) -> str:
    return (
        f"Hello! I would like a new trip for myself: from New York to Lisbon on {said(first)}, "
        f"and back on {said(first + 7 * DAY)}, with a hotel in Lisbon from "
        f"{said(first + DAY)} to {said(first + 7 * DAY)}, one room. A hotel near the river "
        f"would be lovely. I can spend about 2,500 USD on the whole trip, a rough figure."
    )


def act_2_message(first: date) -> str:
    return (
        f"Hello! A new trip to Lisbon for the travellers, my colleague David Chen and me. I fly "
        f"from New York on {said(first)}; David flies from London on {said(first + DAY)}, and "
        f"his flight may leave a day earlier or later where that day is cheaper. The travellers "
        f"share a hotel in Lisbon from {said(first + DAY)} to {said(first + 8 * DAY)}, a room "
        f"each, and fly home on {said(first + 8 * DAY)}: me to New York, David to London. "
        f"{ACT_2_WISHES} We can spend roughly 8,000 USD on the whole trip."
    )


ACT_1_WISHES = "A hotel near the river would be lovely."
ACT_2_WISHES = (
    "I would like an aisle seat on my own flights, and the travellers would like a hotel with "
    "a view of the river."
)


def journey(origin: str, destination: str, on: date, parties: list[str], **window: int) -> dict:
    return {"origin": origin, "destination": destination, "departure_date": on.isoformat(), "parties": parties, **window}  # fmt: skip


def adult(name: str) -> dict:
    return {"name": name, "adults": 1, "children": [], "infants_held": 0}


def about(amount: int) -> dict:
    """A budget for the whole trip, its highest total a liking."""
    limit = {"amount": f"{amount}.00", "firm": False}
    return {"target": "everything", "currency": "USD", "at_most": limit, "at_least": None}


def act_1_request(first: date) -> dict:
    """The scripted Front Desk's `request_trip` for Act 1's message."""
    back = first + 7 * DAY
    return {
        "parties": [adult("Anna")],
        "journeys": [
            journey("NYC", "LIS", first, ["Anna"]),
            journey("LIS", "NYC", back, ["Anna"]),
        ],
        "stays": [
            {"parties": ["Anna"], "city": "LIS", "check_in": (first + DAY).isoformat(), "check_out": back.isoformat(), "rooms": 1}  # fmt: skip
        ],
        "budgets": [about(2500)],
        "wishes": ACT_1_WISHES,
        "written_by": "Anna",
    }


def act_2_request(first: date) -> dict:
    """The scripted Front Desk's `request_trip` for Act 2's message."""
    david, home = first + DAY, first + 8 * DAY
    both = ["Anna", "David Chen"]
    return {
        "parties": [adult(name) for name in both],
        "journeys": [
            journey("NYC", "LIS", first, ["Anna"]),
            journey("LIS", "NYC", home, ["Anna"]),
            journey("LON", "LIS", david, ["David Chen"], days_before=1, days_after=1),
            journey("LIS", "LON", home, ["David Chen"]),
        ],
        "stays": [
            {"parties": both, "city": "LIS", "check_in": david.isoformat(), "check_out": home.isoformat(), "rooms": 2}  # fmt: skip
        ],
        "budgets": [about(8000)],
        "wishes": ACT_2_WISHES,
        "written_by": "Anna",
    }


RIVER = "A hotel near the river"
AISLE = "An aisle seat on Anna's flights"
RIVER_VIEW = "A hotel with a view of the river"


def act_1_trip(first: date) -> Trip:
    """Act 1's trip as the scripted answers make it."""
    back = first + 7 * DAY
    return Trip(
        parties=["Anna"],
        items=[
            (1, "flights", [1], [("NYC", "LIS", first.isoformat(), None, None), ("LIS", "NYC", back.isoformat(), None, None)]),  # fmt: skip
            (2, "stay", [1], ("LIS", (first + DAY).isoformat(), back.isoformat(), 1)),
        ],
        budgets=[("everything", "2500.00", "USD", False)],
        wishes=[("w1", [1], RIVER, [2])],
    )


def act_2_trip(first: date) -> Trip:
    """Act 2's trip as the scripted answers make it: David's journey to Lisbon a day either way."""
    david, home = (first + DAY).isoformat(), (first + 8 * DAY).isoformat()
    return Trip(
        parties=["Anna", "David Chen"],
        items=[
            (1, "flights", [1], [("NYC", "LIS", first.isoformat(), None, None), ("LIS", "NYC", home, None, None)]),  # fmt: skip
            (2, "flights", [2], [("LON", "LIS", david, 1, 1), ("LIS", "LON", home, None, None)]),
            (3, "stay", [1, 2], ("LIS", david, home, 2)),
        ],
        budgets=[("everything", "8000.00", "USD", False)],
        wishes=[("w1", [1], AISLE, [1]), ("w2", [1, 2], RIVER_VIEW, [3])],
    )


def act_5_trip(first: date) -> Trip:
    """Act 1's trip as Act 5's change leaves it: home a day later, and the stay until that day."""
    (number, kind, parties, (out, _)), stay = act_1_trip(first).items
    home = (first + 8 * DAY).isoformat()
    city, check_in, _, rooms = stay[-1]
    return Trip(
        parties=["Anna"],
        items=[
            (number, kind, parties, [out, ("LIS", "NYC", home, None, None)]),
            (*stay[:-1], (city, check_in, home, rooms)),
        ],
        budgets=act_1_trip(first).budgets,
    )


def customer_rules(opening: str, *answers: dict) -> list[dict]:
    """The scripted customer: its first message on the chat's opening, the answers given, and a
    wait on every other message of the agency."""
    first = calls(CUSTOMER, "send", {"text": opening}, last_contains=[customer.OPENING], times=None)  # fmt: skip
    return [*answers, first, calls(CUSTOMER, "wait", {}, times=None)]


def two_options() -> list[dict]:
    """The options proposed for Anna's trip in Acts 1 and 5: the first alternative of each item's
    plan, and the second, each with its label and its rationale."""
    return [
        option([f"1-0{n}a", f"2-0{n}a"], f"The {nth} flights with the {nth} hotel")
        | {"rationale": f"The {nth} choice of the plan for each item."}
        for n, nth in enumerate(("first", "second"), 1)
    ]


def act_1_rules(first: date) -> list[dict]:
    """Anna asks for the trip, chooses option 2 of the proposal, and says yes to the choice
    restated. A choice names the proposal's reference, unknown before the trip is opened, so its
    rules are written for each of the first trip ids. The yes answers an ask, known by the
    terminal's label for the field of the record's part, once the front desk's words follow it."""
    request = act_1_message(first)
    proposal, rank = CHOSEN
    choices, selections = [], []
    for trip_id in range(1, TRIPS + 1):
        named = proposal_reference(trip_id, proposal)
        chosen = f"Option {rank} of proposal {named}, please."
        ready = f"Proposal {named} is ready"  # code's own text of the proposal's record
        choices.append(calls(CUSTOMER, "send", {"text": chosen}, last_contains=[ready], times=None))  # fmt: skip
        selections.append(on_message(chosen, "propose_selection", proposal_reference=named, rank=rank))  # fmt: skip
    confirm = calls(CUSTOMER, "send", {"text": YES}, last_contains=[ASKS["confirm_choice"], LABELS["agent"]], times=None)  # fmt: skip
    return (
        customer_rules(request, confirm, *choices)
        + replies()
        + [on_message(request, "request_trip", **act_1_request(first)), *selections]
        + [on_message(YES, "confirm_selection")]
        + planner()
        + [
            {**scoping(wish(RIVER, 2, by=[1], items=2)), "times": None},
            {**presenting(*two_options()), "times": None},
        ]
    )


def act_2_rules(first: date) -> list[dict]:
    """Anna asks for the trip of the travellers and waits for the proposal. The proposing turn
    names no option, so Booking's code presents its own combinations: David's window makes the
    fares of a written answer a matter of the day's plans."""
    request = act_2_message(first)
    return (
        customer_rules(request)
        + replies()
        + [on_message(request, "request_trip", **act_2_request(first))]
        + planner()
        + [
            {**scoping(wish(AISLE, 1, by=[1], items=3), wish(RIVER_VIEW, 3, by=[1, 2], items=3)), "times": None},  # fmt: skip
            says(BOOKING, "No option is named here.", tools=PROPOSE_TOOLS, times=None),
        ]
    )


def act_3_rules(first: date) -> list[dict]:
    answer = "A trip of this kind can be cancelled for free until 30 days before it leaves."
    return replies() + [on_message(delivered_twice.message(), reply=answer)]


def act_4_rules(first: date) -> list[dict]:
    """The Front Desk reads the trip named by David, and tells him that no trip of his holds it.
    The reference is Anna's latest trip, read from TripsView as the act's script reads it."""
    annas = asyncio.run(trips_of(ANNA_ID))
    reference = max(annas, key=lambda trip: trip["trip_id"])["trip_reference"]
    text = another_customers_trip.message(reference)
    refused = "I cannot find a trip of yours with that reference."
    return [
        says(FRONT_DESK, refused, last_contains=['"no_such_trip"'], times=None),
        on_message(text, "get_trip", trip_reference=reference),
        *replies(),
    ]


def act_5_rules(first: date) -> list[dict]:
    """The Front Desk reads the trip named in Anna's text and replaces its flights and its stay,
    each stated whole; answers her question in the chat; and restates and passes on her choice. The
    trip is read from TripsView as the act's script reads it. Dates alone change, so the Booking
    agent asks no model for a merge."""
    trip = text_messages.trip_to_change(asyncio.run(trips_of(ANNA_ID)))
    reference = trip["trip_reference"]
    proposed = proposal_reference(trip["trip_id"], CHANGED)
    fee = "The agency adds no fee of its own: an option costs the total shown with it."
    return [
        *read_then_change(
            text_messages.change(trip),
            reference,
            operations=act_5_operations(trip, text_messages.home_a_day_later(trip)),
            reason="Anna flies home a day later, and keeps the hotel until that day",
            written_by=trip["parties"][0]["name"],
        ),
        *replies(),
        on_message(text_messages.QUESTION, reply=fee),
        on_message(text_messages.choice(proposed), "propose_selection", proposal_reference=proposed, rank=text_messages.OPTION),  # fmt: skip
        on_message(text_messages.YES, "confirm_selection"),
        *planner(),
        {**presenting(*two_options()), "times": None},
    ]


def act_5_operations(trip: dict, home: date) -> list[dict]:
    """The change of `change_trip`: the flights home and the end of the stay on the day given, every
    other value as TripsView holds it."""
    parties = [party["party"] for party in trip["parties"]]
    wanted = {item["wanted"]["kind"]: (item["item"], item["wanted"]) for item in trip["items"]}
    (flights, flown), (stay, stayed) = wanted["flights"], wanted["stay"]
    journeys = [
        {
            "origin": journey["origin"],
            "destination": journey["destination"],
            "departure_date": journey["departure_date"],
            "days_before": 0,
            "days_after": 0,
        }
        for journey in flown["journeys"]
    ]
    journeys[-1]["departure_date"] = home.isoformat()
    kept = {
        "parties": parties,
        "own_dates": [],
        "city": stayed["city"],
        "check_in": stayed["check_in"],
        "check_out": home.isoformat(),
        "check_in_days_before": 0,
        "check_in_days_after": 0,
        "check_out_days_before": 0,
        "check_out_days_after": 0,
        "rooms": stayed["rooms"],
    }
    flying = {"parties": parties, "journeys": journeys}
    return [
        {"replace": {"flights": {"number": flights, "one_booking": False, "with": flying}}},
        {"replace": {"stay": {"number": stay, "with": kept}}},
    ]


RULES = {1: act_1_rules, 2: act_2_rules, 3: act_3_rules, 4: act_4_rules, 5: act_5_rules}


def script_model(act: int) -> int:
    rules = RULES[act](days.first_day())
    script(rules)  # a new scenario: these rules, and an empty record of requests
    print(f"The scripted model holds {len(rules)} rules for Act {act}.", flush=True)
    return 0


# --- reading the records


def read_records() -> Records:
    """The records of the run so far, at the addresses of the stack's environment: the audit
    record (none before its first event), each customer's stored entries, and, on the scripted
    model, its record of requests."""
    store = os.environ["STATE_STORE_URL"]
    rows = {c: [state for state, _ in read_messages(store, c)] for c in (ANNA_ID, DAVID_ID)}
    requests = record() if answering() else None
    return Records(audit=read_audit(os.environ["AUDIT_LOG"]) or [], rows=rows, requests=requests)


def check(act: int) -> int:
    """Read the records again until the act's findings are none, or patience runs out."""
    deadline = time.monotonic() + PATIENCE
    while True:
        found = findings(act, read_records(), days.first_day())
        if not found or time.monotonic() > deadline:
            break
        time.sleep(EVERY)
    if found:
        print(f"Act {act} did not end as the README says:", *found, sep="\n  ", flush=True)
        return 1
    mode = "on the scripted model" if answering() else "on the .env model"
    print(f"Act {act} ended as the README says ({mode}).", flush=True)
    return 0


def main(arguments: list[str]) -> int:
    match arguments:
        case ["script-model", act] if act in ("1", "2", "3", "4", "5"):
            return script_model(int(act))
        case ["check", act] if act in ("1", "2", "3", "4", "5"):
            return check(int(act))
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
