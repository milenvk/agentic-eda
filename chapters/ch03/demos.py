"""The Python side of `demos.sh`: the scripted model's rules, and the check of each act.

`demos.sh` runs the README's commands, and after each act it runs `python demos.py check <act>`
in the image of the customer's scripts. A check reads the act's outcome from records: the events
on the broker (the `booking` and `planning` topics, every copy of each, and the `log` topic's
report of each event received), the trips' rows in PostgreSQL, the audit record and, on the
scripted model, the Booking agent's requests to it. It never reads a component's log lines,
where a reworded line would pass for an act with no outcome.

The mode is the scripted model's address, `SCRIPTED_LLM_URL`. With it, a check holds the act to
every outcome named by the README. With none (`demos.sh --real`), a check holds the act to
the events and the states named by the README alone, never to the scripted answers' decisions:
the wishes read, the options chosen, the items planned again.

The scripted model's rules are those of the integration gate, imported from
`integration_tests/`, so the two read the same answers.

Inside the stack:

    python demos.py script-model <act>   loads the act's rules into the scripted model
    python demos.py pool-rule            in Act 2, adds the rule proposing the hotel with a pool
    python demos.py workflow <act>       prints the act's correlationid and its trip's id
    python demos.py check <act>          exits 0 once the act has ended as the README says
"""

import asyncio
import contextlib
import io
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import psycopg
from change_of_mind import raise_by, reason, with_a_pool
from gate_support.records import Receptions, in_time_order, read_audit, read_events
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
    order; the reports of the events received; the trips' rows; the audit record; and the
    scripted model's record, None with a real model."""

    events: list[WireEvent]
    received: Receptions
    trips: list[Row]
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
    found = ACTS[act](records, flow)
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
    found += selection_found(flow, ready)
    found += row_found(records.row(trip_id=trip_id), trip_id, "approved", 7)
    found += audit_found(records, flow)
    if records.scripted is not None:
        read = [as_read(wish) for wish in TripCreated.model_validate(created.data).wishes]
        if read != README_WISHES:
            found.append(f"the wishes read are {read_words(README_WISHES)}; found {read_words(read)}")
    return found


def audit_found(records: Records, flow: Workflow) -> list[str]:
    """The README counts the workflow's events in the audit record by its `correlationid`."""
    if records.audit is None:
        return ["the audit record is missing"]
    recorded = [e for e in records.audit if e.get("correlationid") == flow.request.correlationid]
    if len(recorded) == len(flow.events):
        return []
    return [f"the audit record holds the {len(flow.events)} events of the workflow, found {len(recorded)}"]  # fmt: skip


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
    if records.scripted is not None and not any(
        with_a_pool(o) and not o.broken_limits for o in second.itineraries
    ):
        found.append("the second proposal holds the hotel with a pool within the raised limit")
    found += selection_found(flow, readies[1])
    found += row_found(records.row(trip_id=trip_id), trip_id, "approved", 9)
    return found


def passes_lisbon(option) -> bool:
    return any(b.covers == ON_LISBON and b.end == "at_most" for b in option.broken_limits)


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
    if records.scripted is not None:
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


# Reading the records, inside the stack.


async def read_trips(url: str) -> list[Row]:
    """The trips' rows, or none before the Booking agent has created its table."""
    async with await psycopg.AsyncConnection.connect(url) as connection:
        exists = await connection.execute("SELECT to_regclass('trips') IS NOT NULL")
        if not (await exists.fetchone())[0]:
            return []
        found = await connection.execute(
            "SELECT id, state->>'status', version, request_event_id FROM trips ORDER BY id"
        )
        return [Row(*row) for row in await found.fetchall()]


def integration():
    """The integration gate's helpers for the scripted model, located in `integration_tests/`
    beside this script: its rules, and its reading of the model's record."""
    tests = str(Path(__file__).parent / "integration_tests")
    if tests not in sys.path:
        sys.path.insert(0, tests)
    import conftest
    import test_trip_workflow

    return conftest, test_trip_workflow


def read_scripted() -> Scripted | None:
    if not os.environ.get("SCRIPTED_LLM_URL"):
        return None
    gate, _ = integration()
    return Scripted(gate.booking_requests(), [r["model"] for r in gate.unanswered()])


# The topics of the chapter's events: booking's, planning's, and the reports of events received.
TOPICS = [topic_for(t) for t in (types.TRIP_REQUESTED, types.PLAN_REQUESTED, EVENT_RECEIVED)]


def read_records() -> Records:
    history = asyncio.run(read_events(os.environ["KAFKA_BOOTSTRAP_SERVERS"], TOPICS))
    events = in_time_order(event for event in history if event.type != EVENT_RECEIVED)
    received = Receptions.of(history)
    trips = asyncio.run(read_trips(os.environ["STATE_STORE_URL"]))
    audit = read_audit(os.environ["AUDIT_LOG"])
    return Records(events, received, trips, audit, read_scripted())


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


def workflow(act: int) -> int:
    """Print the act's `correlationid` and its trip's id, for the README's commands."""
    records = read_records()
    flow = workflow_of(records, records.requests()[act - 1])
    (created,) = flow.of(types.TRIP_CREATED)
    print(flow.request.correlationid, created.data["trip_id"], flush=True)
    return 0


# The scripted model's rules.

# In the third proposing request of Act 5, David has left: the heading of item 3 in the list of
# alternatives names Anna alone.
ANNA_ALONE_ON_ITEM_3 = "Item 3, flights for Anna:"
FLIGHTS_LATER = 15  # seconds: in Act 2 the flights are planned last, after the Lisbon hotel


def act_rules(act: int) -> list[dict]:
    """The act's rules: the integration gate's Planner and Booking agent, whose proposing turn
    presents the first fare of every item. Act 2 plans the flights last, so that `pool-rule`
    can add the proposal of the hotel with a pool from the hotel's plan. Act 5 adds the merge
    of Anna's words and the proposal of the four items left once David has left."""
    gate, _ = integration()
    rules = gate.planner() + gate.booking()
    if act == 2:
        rules = gate.flights_later(FLIGHTS_LATER) + rules
    if act == 5:
        four = gate.FIRST_FARES[:1] + gate.FIRST_FARES[2:]
        alone = gate.calls(
            "booking-agent", [gate.PROPOSING, ANNA_ALONE_ON_ITEM_3], "present", gate.present(four)
        )
        rules = [alone, *rules, *gate.merging()]
    return rules


def script_model(act: int) -> int:
    """Start the act on the scripted model: its rules, and an empty record."""
    rules = act_rules(act)
    gate, _ = integration()
    gate.script(rules)
    print(f"The scripted model holds the {len(rules)} rules of Act {act}.", flush=True)
    return 0


def pool_rule() -> int:
    """In Act 2, once the plan of the stay in Lisbon is in, add the proposal of its cheapest
    hotel with a pool, as a careful model would present it, ahead of the rules loaded."""
    gate, workflow_tests = integration()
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
                total, hotel = workflow_tests.cheapest_with_a_pool(plan)
                code = workflow_tests.code_of(LISBON, plan, hotel, total)
                gate.also(gate.pool_in_lisbon(*code, hotel))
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
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
