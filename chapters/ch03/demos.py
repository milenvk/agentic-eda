"""The Python side of `demos.sh`: the scripted model's rules, and the check of each act.

`demos.sh` runs the README's commands, and after each act it runs `python demos.py check <act>`
in the image of the customer's scripts. A check reads the act's outcome from records: the events
on the broker (the `booking` and `planning` topics, every copy of each, and the `log` topic's
report of each event received), the trips' rows and the plans' rows in PostgreSQL, the audit
record and, on the scripted model, the Booking agent's requests to it. It never reads a
component's log lines, where a reworded line would pass for an act with no outcome.

The mode is the scripted model's address, `SCRIPTED_LLM_URL`. With it, a check holds the act to
every outcome named by the README. With none (`demos.sh --real`), a check holds the act to
the events and the states named by the README alone, never to the scripted answers' decisions:
the wishes read, the options chosen, the items planned again.

The scripted model's rules for each act are located in `scripted_rules.py`, beside this script.

Inside the stack:

    python demos.py script-model <act>   loads the act's rules into the scripted model
    python demos.py pool-rule            in Act 2, adds the rule proposing the hotel with a pool
    python demos.py workflow <act>       prints the act's correlationid and its trip's id
    python demos.py check <act>          exits 0 once the act has ended as the README says
    python demos.py partitions           exits 0 when each topic has three partitions
    python demos.py dashboard            exits 0 once the event dashboard's history shows every
                                         event published and received
    python demos.py dashboard-replay     the same, on a dashboard started again after the acts,
                                         and its history in time order
    python demos.py amounts              exits 0 when the acts' fixed amounts hold on the
                                         simulators, on the trip of every week over two years
"""

import asyncio
import contextlib
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime

import amounts
import psycopg
import scripted_rules
from aiokafka import AIOKafkaConsumer
from change_of_mind import raise_by, reason, with_a_pool
from customer_channel import SOURCE as CUSTOMER_CHANNEL
from customer_channel import (
    ANNA,
    CUSTOMER_ID,
    DAVID,
    LISBON,
    LISBON_AT_MOST,
    ON_LISBON,
    breaks_nothing,
    joined,
)
from gate_support import scripted
from gate_support.records import Receptions, in_time_order, read_audit, read_events
from rejected_request import SOURCE as REJECTED_REQUEST
from second_thoughts import NEW_WORDS

from agentic_eda.broker import WireEvent
from agentic_eda.contracts import render_key
from agentic_eda.kafka_broker import topic_for
from agentic_eda.reports import EVENT_RECEIVED
from travel_agency import event_types as types
from travel_agency.events.booking import (
    ProposalReady,
    TripChanged,
    TripChangeRequested,
    TripCreated,
    Wish,
)
from travel_agency.events.planning import PlanRequested
from travel_agency.events.planning import Wish as PlanningWish
from travel_agency.reference import proposal_reference, trip_reference

BOOKING = "BookingAgent"  # the Booking agent's client name, the source of its events
PLANNER = "PlannerAgent"  # the Planner's
ITEMS = [1, 2, 3, 4, 5]  # Anna and David's trip
REFUSED = "journey 2 of item 1 departs before journey 1"  # Act 4's reason, the Trip's own words
PATIENCE = 30  # seconds for the last events and lines of an act to reach their records
EVERY = 2  # seconds between two readings

# Act 1's wishes as a careful reader reads them, as the README lists them: the id, the
# strength, the parties asking, and the items.
README_WISHES = [
    ("w1", "must", [ANNA], [1, 3]),
    ("w2", "important", [DAVID], [2]),
    ("w3", "important", [ANNA, DAVID], [4]),
    ("w4", "important", [ANNA, DAVID], [LISBON]),
]
# The scripted first proposal of Act 2 names the suggestions of the dates a day earlier and a day
# later.
EARLIER_AND_LATER = [
    "Items 1, 2, 3, 4 and 5 a day earlier",
    "Items 1, 2, 3, 4 and 5 a day later",
]
# The turns asked of the scripted model by the Booking agent in each act.
TURNS = {
    1: ["scope", "propose"],
    2: ["scope", "propose", "propose"],
    3: ["scope", "propose"],
    4: [],
    5: ["scope", "propose", "merge", "propose", "propose"],
}


@dataclass
class Row:
    """A trip's row in PostgreSQL."""

    id: int
    status: str
    version: int
    request_event_id: str


@dataclass
class Scripted:
    """The scripted model's record since the act's rules were loaded: the Booking agent's turns,
    each named by the tools it offers, and the component of each request no rule answered."""

    turns: list[str]
    unanswered: list[str]


@dataclass
class Records:
    """What the run holds: the events of the `booking` and `planning` topics, every copy, in time
    order; the reports of the events received; the trips' rows and the count of each trip's
    plans; the audit record; and the scripted model's record, None with a real model."""

    events: list[WireEvent]
    received: Receptions
    trips: list[Row]
    plans: dict[int, int]  # the count of the plans' rows of each trip, by its id
    audit: list[dict] | None
    scripted: Scripted | None

    def requests(self) -> list[WireEvent]:
        """The trip requests, one for each id, in the order of first publication."""
        first: dict[str, WireEvent] = {}
        for event in self.events:
            if event.type == types.TRIP_REQUESTED:
                first.setdefault(event.id, event)
        return list(first.values())

    def receptions(self, receiver: str, event_id: str) -> int:
        return self.received.count(receiver, event_id)

    def row(self, *, trip_id: int | None = None, request_id: str | None = None) -> Row | None:
        for row in self.trips:
            if row.id == trip_id or row.request_event_id == request_id:
                return row
        return None


@dataclass
class Workflow:
    """One act's conversation: its request, and every event under its `correlationid`."""

    request: WireEvent
    events: list[WireEvent]

    def of(self, event_type: str) -> list[WireEvent]:
        return [event for event in self.events if event.type == event_type]

    def caused_by(self, event_type: str, cause: WireEvent) -> list[WireEvent]:
        return [e for e in self.of(event_type) if getattr(e, "causationid", None) == cause.id]


def workflow_of(records: Records, request: WireEvent) -> Workflow:
    flow = request.correlationid
    return Workflow(request, [e for e in records.events if getattr(e, "correlationid", None) == flow])


def findings(act: int, records: Records) -> list[str]:
    """The README's promises for the end of the act, each one missing from the records: none
    when the act has ended as told. Act N's workflow is the one of the Nth trip request."""
    requests = records.requests()
    if len(requests) < act:
        return [f"{act} trip requests by the end of Act {act}, found {len(requests)}"]
    flow = workflow_of(records, requests[act - 1])
    found = ACTS[act](records, flow) + audit_found(records, flow, counted=act == 1)
    if records.scripted is not None:
        found += turns_found(TURNS[act], records.scripted)
    return found


# What every act shares.


def single(found: list[str], flow: Workflow, event_type: str) -> WireEvent | None:
    events = flow.of(event_type)
    if len(events) != 1:
        found.append(f"one {event_type} in the workflow, found {len(events)}")
        return None
    return events[0]


def lanes(trip_id: int, items) -> list[str]:
    return sorted(render_key((trip_id, item)) for item in items)


def lanes_found(what: str, wanted: list[str], events: list[WireEvent]) -> list[str]:
    asked = sorted(event.partitionkey for event in events)
    if asked == wanted:
        return []
    return [f"plan requests {what}in the lanes {', '.join(wanted)}, found {', '.join(asked) or 'none'}"]  # fmt: skip


def row_found(row: Row | None, trip_id: int, status: str, version: int | None = None) -> list[str]:
    """The trip's row at the status given, and at the version given where one is."""
    wanted = status if version is None else f"{status} at version {version}"
    if row is None:
        said = "no row"
    else:
        said = row.status if version is None else f"{row.status} at version {row.version}"
    return [] if said == wanted else [f"trip {trip_id} is {wanted}, found {said}"]


def selection_found(flow: Workflow, ready: WireEvent) -> list[str]:
    """The customer selects the first option breaking nothing, or the first where none does,
    and booking approves it."""
    found: list[str] = []
    approved = single(found, flow, types.ITINERARY_APPROVED)
    if approved is None:
        return found
    proposal = ProposalReady.model_validate(ready.data)
    clear = [option.rank for option in proposal.itineraries if breaks_nothing(option)]
    rank = clear[0] if clear else proposal.itineraries[0].rank
    selected = (approved.data["proposal"], approved.data["rank"])
    if selected != (proposal.proposal, rank):
        which = "the first option breaking nothing" if clear else "every option breaks something; the first"  # fmt: skip
        found.append(
            f"the customer selected option {selected[1]} of "
            f"{proposal_reference(proposal.trip_id, selected[0])}, {which} is {rank}"
        )
    if approved.data["requirements_revision"] != proposal.requirements_revision:
        found.append(f"the approval is of revision {proposal.requirements_revision}")
    return found


def as_read(wish: Wish) -> tuple:
    """A wish as the README lists it: its id, its strength, the parties asking, and its items,
    or None for the whole trip."""
    items = sorted(wish.applies_to.items) if wish.applies_to.kind == "items" else None
    return (wish.id, wish.strength, wish.asked_by, items)


def read_words(read: list[tuple]) -> str:
    def one(id: str, strength: str, by: list[int], items: list[int] | None) -> str:
        on = "the whole trip" if items is None else joined([str(n) for n in items])
        return f"{id} ({strength}, by {joined([str(n) for n in by])}, on {on})"

    return ", ".join(one(*wish) for wish in read) or "none"


def asking_words(wishes: list[Wish]) -> str:
    """The wishes by id, each with the parties asking it."""
    return ", ".join(f"{w.id} (by {joined([str(n) for n in w.asked_by])})" for w in wishes) or "none"


def turns_found(wanted: list[str], scripted: Scripted) -> list[str]:
    found = []
    if scripted.turns != wanted:
        found.append(
            f"the Booking agent's turns are {', '.join(wanted) or 'none'}; "
            f"found {', '.join(scripted.turns) or 'none'}"
        )
    if scripted.unanswered:
        models = ", ".join(sorted(set(scripted.unanswered)))
        found.append(
            f"the scripted model answered no rule to {len(scripted.unanswered)} request(s) of: {models}"  # fmt: skip
        )
    return found


def proposals(flow: Workflow) -> list[WireEvent]:
    return sorted(flow.of(types.PROPOSAL_READY), key=lambda event: event.data["proposal"])


# Act 1: a trip of five items, proposed and selected.


def first_act(records: Records, flow: Workflow) -> list[str]:
    found: list[str] = []
    request = flow.request
    if request.partitionkey != str(CUSTOMER_ID):
        found.append(f"the request is keyed by the customer's id {CUSTOMER_ID}, found {request.partitionkey}")  # fmt: skip
    if "trip_id" in request.data:
        found.append("the request holds no trip id")
    created = single(found, flow, types.TRIP_CREATED)
    if created is None:
        return found
    trip_id = created.data["trip_id"]
    if (created.partitionkey, created.data["trip_reference"]) != (str(trip_id), trip_reference(trip_id)):  # fmt: skip
        found.append(f"{types.TRIP_CREATED} is keyed by the trip's id and names it {trip_reference(trip_id)}")  # fmt: skip
    asked = flow.of(types.PLAN_REQUESTED)
    found += lanes_found("", lanes(trip_id, ITEMS), asked)
    found += plan_wishes_found(TripCreated.model_validate(created.data), asked)
    for request_of_item in asked:
        plans = flow.caused_by(types.PLAN_PROPOSED, request_of_item)
        if len(plans) != 1:
            found.append(f"the plan request in {request_of_item.partitionkey} is answered by 1 plan, found {len(plans)}")  # fmt: skip
        if PlanRequested.model_validate(request_of_item.data).price is not None:
            found.append(f"the plan request in {request_of_item.partitionkey} carries no price range")  # fmt: skip
    agents = [e for e in flow.events if e.source in (BOOKING, PLANNER)]
    if any(e.subject != str(trip_id) for e in agents):
        found.append(f"every event of the agents carries the trip's id {trip_id} as its subject")
    ready = single(found, flow, types.PROPOSAL_READY)
    if ready is None:
        return found
    if ready.data["proposal_reference"] != proposal_reference(trip_id, 1):
        found.append(f"the proposal is {proposal_reference(trip_id, 1)}")
    found += options_found(ProposalReady.model_validate(ready.data))
    found += selection_found(flow, ready)
    approved = flow.of(types.ITINERARY_APPROVED)
    customers = sorted({e.data["customer_id"] for e in [created, ready, *approved]})
    if customers != [CUSTOMER_ID]:
        found.append(f"every fact of the trip names the customer {CUSTOMER_ID}, found {', '.join(map(str, customers))}")  # fmt: skip
    found += row_found(records.row(trip_id=trip_id), trip_id, "approved", 7)
    if records.plans.get(trip_id, 0) != len(ITEMS):
        found.append(f"the plans table holds the {len(ITEMS)} plans of trip {trip_id}, found {records.plans.get(trip_id, 0)}")  # fmt: skip
    if records.scripted is not None:
        found += wishes_read_found(created)
    return found


def wishes_read_found(created: WireEvent) -> list[str]:
    """The scripted scoping turn's reading of the wishes, as the README lists it."""
    read = [as_read(wish) for wish in TripCreated.model_validate(created.data).wishes]
    if read == README_WISHES:
        return []
    return [f"the wishes read are {read_words(README_WISHES)}; found {read_words(read)}"]


def plan_wishes_found(trip: TripCreated, asked: list[WireEvent]) -> list[str]:
    """Each plan request carries the trip's wishes on its item, then those across the trip, as
    planning's fields."""
    across = [w for w in trip.wishes if w.applies_to.kind == "trip"]
    found = []
    for item in ITEMS:
        lane = render_key((trip.trip_id, item))
        on_item = [w for w in trip.wishes if w.applies_to.kind == "items" and item in w.applies_to.items]  # fmt: skip
        wanted = [
            *(PlanningWish(words=w.words, strength=w.strength, judged="item") for w in on_item),
            *(PlanningWish(words=w.words, strength=w.strength, judged="whole") for w in across),
        ]
        for request in (e for e in asked if e.partitionkey == lane):
            if PlanRequested.model_validate(request.data).wishes != wanted:
                found.append(f"the plan request in {lane} carries the trip's wishes on item {item}, then those across the trip")  # fmt: skip
    return found


def options_found(proposal: ProposalReady) -> list[str]:
    """Every option picks one fare for each item of the trip, and its total is their sum."""
    found = []
    for option in proposal.itineraries:
        items = sorted(pick.item for pick in option.picks)
        if items != ITEMS:
            found.append(f"option {option.rank} picks one fare for each of items {joined([str(n) for n in ITEMS])}, found {joined([str(n) for n in items]) if items else 'none'}")  # fmt: skip
        total = sum(pick.fare.total.amount for pick in option.picks)
        if option.total.amount != total:
            found.append(f"option {option.rank}'s total is the sum of its fares, {total} USD, found {option.total.amount}")  # fmt: skip
    return found


def audit_found(records: Records, flow: Workflow, counted: bool) -> list[str]:
    """Every event of the workflow is in the audit record. In Act 1 the README counts them, by
    the workflow's `correlationid`."""
    if records.audit is None:
        return ["the audit record is missing"]
    recorded = [e for e in records.audit if e.get("correlationid") == flow.request.correlationid]
    if counted:
        if len(recorded) == len(flow.events):
            return []
        return [f"the audit record holds the {len(flow.events)} events of the workflow, found {len(recorded)}"]  # fmt: skip
    ids = {e["id"] for e in recorded}
    missing = sorted({e.id for e in flow.events} - ids)
    if not missing:
        return []
    return [f"the audit record holds every event of the workflow, missing {', '.join(missing)}"]


# Act 2: a limit passed, then raised.


def second_act(records: Records, flow: Workflow) -> list[str]:
    found: list[str] = []
    created = single(found, flow, types.TRIP_CREATED)
    if created is None:
        return found
    trip_id = created.data["trip_id"]
    lisbon = render_key((trip_id, LISBON))
    first_plans = flow.caused_by(types.PLAN_REQUESTED, flow.request)
    found += lanes_found("", lanes(trip_id, ITEMS), first_plans)
    for asked in first_plans:
        if asked.partitionkey == lisbon:
            found += price_found(asked, LISBON_AT_MOST)
    readies = proposals(flow)
    if not readies:
        return [*found, f"a {types.PROPOSAL_READY} in the workflow, found none"]
    first = ProposalReady.model_validate(readies[0].data)
    found += passed_found(first)
    with contextlib.redirect_stdout(io.StringIO()):  # the script's own line, said when it ran
        by = raise_by(first)
    if records.scripted is not None:
        if not any(with_a_pool(o) and passes_lisbon(o) for o in first.itineraries):
            found.append("the first proposal holds the hotel with a pool past the limit on it")
        labels = [s.label for s in first.suggestions]
        if labels != EARLIER_AND_LATER:
            found.append(
                f"the first proposal's suggestions are {', '.join(EARLIER_AND_LATER)}; "
                f"found {', '.join(labels) or 'none'}"
            )
    changes = flow.of(types.TRIP_CHANGE_REQUESTED)
    if not changes:
        # The README's other end: with no option passing the limit, the script stops.
        if by is None and records.scripted is None:
            return found
        return ["the customer sent no change raising the limit", *found]
    change_event = changes[0]
    change = TripChangeRequested.model_validate(change_event.data)
    if by is None:
        return [*found, "a change was sent, with no option of the first proposal passing the limit"]  # fmt: skip
    if change.reason != reason(by):
        found.append(f"the change's reason is {reason(by)!r}, found {change.reason!r}")
    (raised,) = [b for b in change.requirements.budgets if b.covers == ON_LISBON] or [None]
    if raised is None or raised.at_most.amount.amount != LISBON_AT_MOST + by:
        found.append(f"the change raises the limit on the stay in Lisbon to {LISBON_AT_MOST + by}")
    changed = single(found, flow, types.TRIP_CHANGED)
    if changed is not None and changed.data["requirements_revision"] != 2:
        found.append("the change is answered at revision 2")
    if changed is not None and changed.data["reason"] != reason(by):
        found.append(f"{types.TRIP_CHANGED} states the change's reason {reason(by)!r}, found {changed.data['reason']!r}")  # fmt: skip
    again = flow.caused_by(types.PLAN_REQUESTED, change_event)
    found += lanes_found("after the change ", [lisbon], again)
    for asked in again:
        if asked.partitionkey == lisbon:
            found += price_found(asked, LISBON_AT_MOST + by)
    if len(readies) != 2:
        return [*found, f"2 {types.PROPOSAL_READY} in the workflow, found {len(readies)}"]
    second = ProposalReady.model_validate(readies[1].data)
    if (second.proposal, second.requirements_revision) != (2, 2):
        found.append("the second proposal is proposal 2 of revision 2")
    if records.scripted is not None:
        found += same_pool_found(first, second)
    found += selection_found(flow, readies[1])
    found += row_found(records.row(trip_id=trip_id), trip_id, "approved", 9)
    return found


def passes_lisbon(option) -> bool:
    return any(b.covers == ON_LISBON and b.end == "at_most" for b in option.broken_limits)


def hotel_in_lisbon(option):
    """The option's pick of the stay in Lisbon, or None."""
    return next((pick for pick in option.picks if pick.item == LISBON), None)


def passed_found(first: ProposalReady) -> list[str]:
    """Code states the limit on the stay in Lisbon passed by an option, with its amount and by
    how much: the hotel's total less the limit."""
    found = []
    for option in first.itineraries:
        pick = hotel_in_lisbon(option)
        for broken in (b for b in option.broken_limits if b.covers == ON_LISBON and b.end == "at_most"):  # fmt: skip
            by = None if pick is None else pick.fare.total.amount - LISBON_AT_MOST
            if (broken.limit.amount, broken.by.amount) != (LISBON_AT_MOST, by):
                found.append(
                    f"option {option.rank} of the first proposal passes the limit on the stay in "
                    f"Lisbon, {LISBON_AT_MOST} USD, by its hotel's total less the limit, {by} USD, "
                    f"found {broken.by.amount} USD"
                )
    return found


def same_pool_found(first: ProposalReady, second: ProposalReady) -> list[str]:
    """On the scripted model, the second proposal holds the hotel with a pool of the first, now
    within the raised limit."""
    hotels = sorted({hotel_in_lisbon(o).offered.hotel for o in first.itineraries if with_a_pool(o) and passes_lisbon(o)})  # fmt: skip
    within = [hotel_in_lisbon(o).offered.hotel for o in second.itineraries if with_a_pool(o) and not o.broken_limits]  # fmt: skip
    if set(within) & set(hotels):
        return []
    return [f"the second proposal holds {', '.join(hotels) or 'a hotel with a pool'} within the raised limit, found {', '.join(within) or 'none'}"]  # fmt: skip


def price_found(asked: WireEvent, at_most) -> list[str]:
    """The plan request of the stay in Lisbon carries the limit on it as its price range."""
    price = PlanRequested.model_validate(asked.data).price
    limit = None if price is None else price.at_most
    if limit is not None and limit.amount.amount == at_most and not limit.firm:
        return []
    return [f"the plan request in {asked.partitionkey} carries a price range of at most {at_most} USD, a liking"]  # fmt: skip


# Act 3: a request delivered twice.


def third_act(records: Records, flow: Workflow) -> list[str]:
    found: list[str] = []
    request = flow.request
    copies = sum(1 for event in records.events if event.id == request.id)
    if copies != 2:
        found.append(f"the request {request.id} published 2 time(s), found {copies}")
    received = records.receptions(BOOKING, request.id)
    if received != 2:
        found.append(f"the Booking agent received the request {request.id} 2 time(s), found {received}")  # fmt: skip
    created = single(found, flow, types.TRIP_CREATED)
    ready = single(found, flow, types.PROPOSAL_READY)
    if created is None or ready is None:
        return found
    trip_id = created.data["trip_id"]
    row = records.row(request_id=request.id)
    if row is None or row.id != trip_id:
        found.append(f"the request's row is trip {trip_id}")
    found += row_found(row, trip_id, "proposed")
    return found


# Act 4: a request the Trip refuses.


def fourth_act(records: Records, flow: Workflow) -> list[str]:
    found: list[str] = []
    rejected = single(found, flow, types.TRIP_REQUEST_REJECTED)
    if rejected is not None:
        said = (rejected.partitionkey, rejected.data["customer_id"], rejected.data["reason"])
        if said != (str(CUSTOMER_ID), CUSTOMER_ID, REFUSED):
            found.append(f"the request is refused under the customer's key, with the reason {REFUSED!r}")  # fmt: skip
    for event_type in (types.TRIP_CREATED, types.PLAN_REQUESTED):
        if flow.of(event_type):
            found.append(f"no {event_type} in the workflow, found {len(flow.of(event_type))}")
    row = records.row(request_id=flow.request.id)
    if row is None or (row.status, row.version) != ("new", 1):
        said = "no row" if row is None else f"{row.status} at version {row.version}"
        found.append(f"the refused request's row is new at version 1, found {said}")
    return found


# Act 5: second thoughts on the wishes.


def fifth_act(records: Records, flow: Workflow) -> list[str]:
    found: list[str] = []
    created = single(found, flow, types.TRIP_CREATED)
    if created is None:
        return found
    trip_id = created.data["trip_id"]
    changes, changed = flow.of(types.TRIP_CHANGE_REQUESTED), flow.of(types.TRIP_CHANGED)
    if (len(changes), len(changed)) != (2, 2):
        return [
            *found,
            f"2 {types.TRIP_CHANGE_REQUESTED} and 2 {types.TRIP_CHANGED} in the workflow, "
            f"found {len(changes)} and {len(changed)}",
        ]
    readies = proposals(flow)
    if len(readies) != 3:
        return [*found, f"3 {types.PROPOSAL_READY} in the workflow, found {len(readies)}"]
    numbers = [str(e.data["proposal"]) for e in readies]
    at = [str(e.data["requirements_revision"]) for e in readies]
    if (numbers, at) != (["1", "2", "3"], ["1", "2", "3"]):
        found.append(f"the proposals are 1, 2 and 3 at revisions 1, 2 and 3, found {joined(numbers)} at {joined(at)}")  # fmt: skip
    found += lanes_found("", lanes(trip_id, ITEMS), flow.caused_by(types.PLAN_REQUESTED, flow.request))  # fmt: skip
    causes = {flow.request.id, *(change.id for change in changes)}
    others = [e for e in flow.of(types.PLAN_REQUESTED) if getattr(e, "causationid", None) not in causes]  # fmt: skip
    if others:
        found.append(f"every plan request follows the request or one of the two changes, found {len(others)} other")  # fmt: skip
    words, leaving = (TripChangeRequested.model_validate(e.data) for e in changes)
    after_words, after_leaving = (TripChanged.model_validate(e.data) for e in changed)
    read = TripCreated.model_validate(created.data)
    stated = (words.preferences, words.written_by, words.withdrawn_wishes, words.requirements_revision)  # fmt: skip
    if stated != (NEW_WORDS, ANNA, [], 1) or words.requirements != read.requirements:
        found.append("Anna's change states her words alone, written by her, on the requirements as they stood")  # fmt: skip
    items = [item.item for item in leaving.requirements.items]
    alone = all([p.party for p in item.parties] == [ANNA] for item in leaving.requirements.items)
    if [p.party for p in leaving.requirements.parties] != [ANNA] or items != [1, 3, 4, LISBON] or not alone:  # fmt: skip
        found.append("after David left, the requirements are Anna's alone on items 1, 3, 4 and 5")
    if (leaving.preferences, leaving.withdrawn_wishes) != ("", []):
        found.append("David's leaving states no words and withdraws no wish")
    revisions = [after_words.requirements_revision, after_leaving.requirements_revision]
    if revisions != [2, 3]:
        found.append(f"the changes are answered at revisions 2 and 3, found {joined([str(r) for r in revisions])}")  # fmt: skip
    still = [wish.id for wish in after_leaving.wishes if DAVID in wish.asked_by]
    if still:
        found.append(f"after David left, a wish is still asked by him: {', '.join(still)}")
    third = ProposalReady.model_validate(readies[2].data)
    for option in third.itineraries:
        picked = sorted(pick.item for pick in option.picks)
        if picked != [1, 3, 4, LISBON]:
            found.append(f"option {option.rank} of the third proposal picks items 1, 3, 4 and 5, found {joined([str(n) for n in picked]) if picked else 'none'}")  # fmt: skip
    if records.scripted is not None:
        found += wishes_read_found(created)
        found += scripted_fifth_act(flow, trip_id, changes, after_words, after_leaving)
    found += selection_found(flow, readies[2])
    found += row_found(records.row(trip_id=trip_id), trip_id, "approved")
    return found


def scripted_fifth_act(flow, trip_id, changes, after_words, after_leaving) -> list[str]:
    """The scripted merge's decision, `w1` withdrawn and items 1 and 3 planned again, and its
    consequence once David leaves: Anna alone on `w3` and `w4`, and items 3, 4 and 5 planned
    again."""
    found = []
    kept = [(w.id, w.asked_by) for w in after_words.wishes]
    if kept != [("w2", [DAVID]), ("w3", [ANNA, DAVID]), ("w4", [ANNA, DAVID])]:
        found.append(
            "after Anna's words the wishes are w2 (by 2), w3 (by 1 and 2), w4 (by 1 and 2); "
            f"found {asking_words(after_words.wishes)}"
        )
    found += lanes_found(
        "after Anna's words ", lanes(trip_id, [1, 3]), flow.caused_by(types.PLAN_REQUESTED, changes[0])
    )
    left = [(w.id, w.asked_by, w.words) for w in after_leaving.wishes]
    if left != [(w.id, [ANNA], w.words) for w in after_words.wishes if w.id in ("w3", "w4")]:
        found.append(
            "after David left the wishes are w3 (by 1), w4 (by 1), in their words; "
            f"found {asking_words(after_leaving.wishes)}"
        )
    found += lanes_found(
        "after David left ", lanes(trip_id, [3, 4, LISBON]), flow.caused_by(types.PLAN_REQUESTED, changes[1])  # fmt: skip
    )
    return found


ACTS = {1: first_act, 2: second_act, 3: third_act, 4: fourth_act, 5: fifth_act}


# The topics' partitions: every topic is created with three, so that two replicas can share it.

PARTITIONS = 3
TOPICS_OF_EVENTS = [topic_for(t) for t in (types.TRIP_REQUESTED, types.PLAN_REQUESTED)]  # booking's, planning's


def partitions_found(counts: dict[str, int]) -> list[str]:
    """The topics of the chapter's events, each with its count of partitions."""
    found = []
    for topic in TOPICS_OF_EVENTS:
        if counts.get(topic) != PARTITIONS:
            found.append(f"{topic} has {PARTITIONS} partitions, found {counts.get(topic) or 'none'}")
    return found


# The event dashboard's history: every event of the acts published, and received by each of its
# receivers, on the dashboard started before the acts and on one started again after them.

# The types consumed by each agent, under its client name (`COMPONENT_NAME` in its Dockerfile).
# The image of the customer's scripts holds no component package, so the lists are written out.
CONSUMED = {
    # components/planner/planner/wiring.py: eda.consumes(PlanRequested)
    PLANNER: {types.PLAN_REQUESTED},
    # components/booking_agent/booking_agent/wiring.py: eda.consumes(TripRequested, ...)
    BOOKING: {
        types.TRIP_REQUESTED,
        types.TRIP_CHANGE_REQUESTED,
        types.OPTION_SELECTION_REQUESTED,
        types.PROPOSAL_REJECTION_REQUESTED,
        types.PLAN_PROPOSED,
    },
}
# The demo scripts' client names: each script is a receiver for one act, closed when it ends.
SCRIPTS = [CUSTOMER_CHANNEL, REJECTED_REQUEST]
DASHBOARD_PATIENCE = 120  # seconds for a dashboard to start and read the broker's history


def dashboard_found(entries: list[dict], events: list[WireEvent], received: Receptions, replay: bool) -> list[str]:  # fmt: skip
    """What the history misses: an event's publication; its reception by an agent consuming its
    type; a reception reported on the `log` topic; a reception by each demo script. A dashboard
    started after the acts also shows its history in time order, its steps running from 1."""
    published = {entry["event"]["id"] for entry in entries if entry["kind"] == "published"}
    shown = {(entry["receiver"], entry["causationid"]) for entry in entries if entry["kind"] == "received"}  # fmt: skip
    by_id = {event.id: event for event in events}
    found = [f"published {e.type} {e.id}" for e in by_id.values() if e.id not in published]
    wanted = [(receiver, e.id) for e in by_id.values() for receiver, consumed in CONSUMED.items() if e.type in consumed]  # fmt: skip
    wanted += [(r.receiver, r.event_id) for r in received.items if r.event_id in by_id]
    for receiver, event_id in dict.fromkeys(wanted):
        if (receiver, event_id) not in shown:
            found.append(f"{receiver} received {by_id[event_id].type} {event_id}")
    receivers = {receiver for receiver, _ in shown}
    found += [f"a reception by the demo script {script}" for script in SCRIPTS if script not in receivers]  # fmt: skip
    if replay:
        times = [datetime.fromisoformat(entry["at"]) for entry in entries]
        if times != sorted(times):
            found.append("the history is in time order")
        if sorted(entry["step"] for entry in entries) != list(range(1, len(entries) + 1)):
            found.append("the history's steps run from 1 with no gap")
    return found


# Reading the records, inside the stack.


async def read_trips(url: str) -> tuple[list[Row], dict[int, int]]:
    """The trips' rows and the count of each trip's plans, or none before the Booking agent has
    created its tables."""
    async with await psycopg.AsyncConnection.connect(url) as connection:
        exists = await connection.execute(
            "SELECT to_regclass('trips') IS NOT NULL, to_regclass('plans') IS NOT NULL"
        )
        trips_exist, plans_exist = await exists.fetchone()
        rows, plans = [], {}
        if trips_exist:
            found = await connection.execute(
                "SELECT id, state->>'status', version, request_event_id FROM trips ORDER BY id"
            )
            rows = [Row(*row) for row in await found.fetchall()]
        if plans_exist:
            found = await connection.execute(
                "SELECT (state->>'trip_id')::int, count(*) FROM plans GROUP BY 1"
            )
            plans = dict(await found.fetchall())
        return rows, plans


def read_scripted() -> Scripted | None:
    if not os.environ.get("SCRIPTED_LLM_URL"):
        return None
    return Scripted(scripted.booking_turns(), [r["model"] for r in scripted.unanswered()])


# The topics of the chapter's events: booking's, planning's, and the reports of events received.
TOPICS = [*TOPICS_OF_EVENTS, topic_for(EVENT_RECEIVED)]


def read_records() -> Records:
    history = asyncio.run(read_events(os.environ["KAFKA_BOOTSTRAP_SERVERS"], TOPICS))
    events = in_time_order(event for event in history if event.type != EVENT_RECEIVED)
    received = Receptions.of(history)
    trips, plans = asyncio.run(read_trips(os.environ["STATE_STORE_URL"]))
    audit = read_audit(os.environ["AUDIT_LOG"])
    return Records(events, received, trips, plans, audit, read_scripted())


async def read_partitions(bootstrap_servers: str, topics: list[str]) -> dict[str, int]:
    """The count of partitions of each topic given, from the broker's description of it, read
    by a reader joining no group and reading nothing else."""
    consumer = AIOKafkaConsumer(*topics, bootstrap_servers=bootstrap_servers)
    await consumer.start()
    try:
        return {topic: len(consumer.partitions_for_topic(topic) or ()) for topic in topics}
    finally:
        await consumer.stop()


def read_history() -> list[dict]:
    """The dashboard's history, or none while it is not answering yet."""
    try:
        with urllib.request.urlopen(os.environ["DASHBOARD_URL"] + "/history", timeout=10) as answer:
            return json.loads(answer.read())
    except (urllib.error.URLError, ConnectionError):
        return []


def check(act: int) -> int:
    """Read the records again until the act's findings are none, or patience runs out."""
    deadline = time.monotonic() + PATIENCE
    while True:
        found = findings(act, read_records())
        if not found or time.monotonic() > deadline:
            break
        time.sleep(EVERY)
    if found:
        print(f"Act {act} did not end as the README says:", *found, sep="\n  ", flush=True)
        return 1
    print(f"Act {act} ended as the README says.", flush=True)
    return 0


def partitions() -> int:
    counts = asyncio.run(read_partitions(os.environ["KAFKA_BOOTSTRAP_SERVERS"], TOPICS_OF_EVENTS))  # fmt: skip
    found = partitions_found(counts)
    if found:
        print("The topics are not created as the demo expects:", *found, sep="\n  ", flush=True)
        return 1
    print(f"Every topic has {PARTITIONS} partitions.", flush=True)
    return 0


def dashboard(replay: bool) -> int:
    """Read the dashboard's history again until it shows every event of the acts, published and
    received, or patience runs out. The acts' records are read once: they have ended."""
    records = read_records()
    if not records.events:
        print("No event of the acts was found on the broker.", flush=True)
        return 1
    deadline = time.monotonic() + DASHBOARD_PATIENCE
    while True:
        entries = read_history()
        found = dashboard_found(entries, records.events, records.received, replay)
        if not found or time.monotonic() > deadline:
            break
        time.sleep(EVERY)
    which = "started again after the acts" if replay else "started before the acts"
    if found:
        print(f"The dashboard {which} misses {len(found)} entries:", *found[:10], sep="\n  ", flush=True)  # fmt: skip
        return 1
    print(f"The dashboard {which} shows the {len(records.events)} events of the acts, published and received, in {len(entries)} entries.", flush=True)  # fmt: skip
    return 0


def workflow(act: int) -> int:
    """Print the act's `correlationid` and its trip's id, for the README's commands."""
    records = read_records()
    flow = workflow_of(records, records.requests()[act - 1])
    (created,) = flow.of(types.TRIP_CREATED)
    print(flow.request.correlationid, created.data["trip_id"], flush=True)
    return 0


# The scripted model's rules.


def script_model(act: int) -> int:
    """Start the act on the scripted model: its rules, and an empty record."""
    rules = scripted_rules.act_rules(act)
    scripted.script(rules)
    print(f"The scripted model holds the {len(rules)} rules of Act {act}.", flush=True)
    return 0


def pool_rule() -> int:
    """In Act 2, once the plan of the stay in Lisbon is in, add the proposal of its cheapest
    hotel with a pool, as a careful model would present it, ahead of the rules loaded."""
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        records = read_records()
        requests = records.requests()
        if len(requests) >= 2:
            flow = workflow_of(records, requests[1])
            created = flow.of(types.TRIP_CREATED)
            lane = created and render_key((created[0].data["trip_id"], LISBON))
            plans = [e for e in flow.of(types.PLAN_PROPOSED) if e.partitionkey == lane]
            if plans:
                plan = plans[0].data
                total, hotel = scripted_rules.cheapest_with_a_pool(plan)
                code = scripted_rules.code_of(LISBON, plan, hotel, total)
                # Added ahead of the rules loaded, so it answers the proposing request first.
                scripted.scripted("POST", "/rules", scripted_rules.pool_in_lisbon(*code, hotel))
                print(f"The scripted model proposes {hotel} at {total} USD in Lisbon.", flush=True)
                return 0
        time.sleep(1)
    print("Act 2's plan of the stay in Lisbon never arrived.", flush=True)
    return 1


def main(arguments: list[str]) -> int:
    acts = [str(act) for act in ACTS]
    match arguments:
        case ["script-model", act] if act in acts:
            return script_model(int(act))
        case ["pool-rule"]:
            return pool_rule()
        case ["workflow", act] if act in acts:
            return workflow(int(act))
        case ["check", act] if act in acts:
            return check(int(act))
        case ["partitions"]:
            return partitions()
        case ["dashboard"]:
            return dashboard(replay=False)
        case ["dashboard-replay"]:
            return dashboard(replay=True)
        case ["amounts"]:
            return amounts.check()
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
