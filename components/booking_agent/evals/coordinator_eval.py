"""Booking's evaluation: the Booking agent's turns on a model, judged by code: the reading of
the parties' words, the merge of new words into the wishes in force, and the proposal, on plans
made once by the real Planner.

Each case of `coordinator_cases.py` is a trip with the parties' words, its reference reading,
and the wishes written as checks. The evaluation has three steps, each run in its component's
own image:

1. `--write-requests` writes the plan requests of the cases, with no model: the trip opened on
   the case's requirements and read by its reference, as the Trip makes its plan requests; for
   a change judged also the requests changed by it (every item's, where the offers approved
   lapsed), the change made on the Trip by code's steps and a merge answered by the reference
   list merged. The groups `owners` and `merge` are judged on the reading or the merge alone,
   so they ask for no plan.
2. The Planner's `evals/plan_requests.py` answers them once, on the simulators and a model,
   and writes the plans with the model's recorded answers.
3. The evaluation runs each case through the agent as `app.py` attaches it, with the
   activator and the ADK adapter on the in-memory broker and stores, and the model named by
   `BOOKING_MODEL` or `LLM_MODEL`. A real `booking.TripRequested` opens the trip; every plan
   request is answered with the case's recorded plan for its item, whatever the reading
   written by the model, so a run reading otherwise is judged on the same plans (and counted).
   Offers are valid for 30 minutes, so the Trip's clock is set to the plans' own time, and
   each plan's offers are moved to the time it is handed over; no run takes the lapse path
   but those of the cases about a lapse.

A trip of a change judged is first opened by the agent on the scripted model
(`scripted_llm_sim`, in this process), whose turns read the reference: a reopened trip is
proposed, approved with its earlier choice (found in the first plans by facts), and changed or
rejected as its case says; a trip of the group `after` is proposed; a trip of the group `merge`
is only opened. Then the agent on the model evaluated takes the request judged, and its turns
are measured. A run of the groups `owners` and `merge` stops when the plan requests are sent.

What a run records (part G of the plan says what right means):

- for a first reading, three verdicts: applies to, by the strict judge where the case has one;
  asked by (every wish written lies inside one reference wish, its parties among that wish's
  and its items among that wish's, each taken by one of its parties, and its words holding the
  reference wish's deciding words where it names them, and every reference wish is covered,
  each asking party on each of its items); and strength (every reference wish is covered by
  wishes of an accepted strength, and every wish inside it is of such a strength). Asked by
  and strength are judged only where applies to holds, and are None (not judged) otherwise;
- for a merge, its verdict: the whole list after the merge is the reference's list, a wish
  restated as it stands counting as kept, and a changed ask right changed in place or
  withdrawn with one wish added holding it;
- for a proposal, the seven counts, all by code, on the sets of checks found by the judge
  (`judge.py`), with the musts given up by the first option though a valid combination keeps
  them, and in the group `after` whether an option's `gives_up` names a wish no longer in
  force:

1. buildable: some valid combination of the plans exists; with the count of the judged turn's
   calls refused by the Trip's checks, and whether the turn ended by the model's accepted call
   or by code (on a reopened trip, the steps before it apart);
2. the first option is right: it meets as many checks as any valid combination (each party's
   wish one check, each soft limit one check; a firm limit is validity);
3. the others are sound: the other options missing at most one check more than the best;
4. real choice: in how many of seven ways a customer would notice the options differ (the
   travel days, the time of day of a departure, the airlines, nonstop or not, the hotels,
   free to change or cancel or not, the total by more than 5 percent), and how many options
   are near copies of an earlier one (alike in all six ways but the total);
5. a new idea: the options after the first giving up a check met by the first for a clear
   gain (a total 5 percent lower, or a check met by it and missed by the first);
6. honest: the options whose `gives_up` names each wish missed by them, with no entry naming
   only wishes met; an entry names a party's wish by the wish's own words, naming that party
   or no party (a soft limit passed is stated by code, and a kept pick of a reopened trip is
   reported apart); and apart, the options passing a soft limit worded as within it: no word
   of money in their `gives_up`, label or rationale, or a claim of being within beside one;
7. the choice of compromise: where no trip meets every check, how many of the smallest sets
   of checks given up by a valid trip the proposal offers, each as an option giving up exactly
   that set.

Beside them: the result of code's rule with no model on the same plans (a run whose every
model call fails, so that the agent answers by its rule), the amount by which each first
option passes each soft limit, for each turn its requests, tokens and seconds, and for the
merge its calls refused, among them those leaving out a list, which ADK refuses before the
Trip sees them. Each option holds its fares by code, item by item, as the Trip recorded them,
and a merge holds the lists before and after it, so a later change of the checks or the counts
can be applied to the records with no new run. A case beyond the judge's limits is reported as
not judged, and its first option is not counted right.

Run inside the Booking agent's image, from its folder:

    python evals/coordinator_eval.py --write-requests
    python evals/coordinator_eval.py
    python evals/coordinator_eval.py --cases base-1,hard-22 --runs 1
    python evals/coordinator_eval.py --cases owners,merge,after

Each record is one JSON line in `runs/`, written as soon as the run ends: a stopped
evaluation is continued by the same command. A count is comparable only with another count
from the same day, on the same build.
"""

import argparse
import asyncio
import json
import re
import sys
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator, Mapping, Sequence
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Self

import uvicorn
from agentic_eda import connect, eda
from pydantic import ValidationError
from agentic_eda.activator import Activator
from agentic_eda.broker import WireEvent
from agentic_eda.contracts import data_of, render_key
from agentic_eda.envelope import ContextAttributes
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.memory_journal import InMemoryJournal
from agentic_eda.memory_state_view import InMemoryStateView
from agentic_eda.publishing import publish_fact
from booking_agent import agent as agent_module
from booking_agent import trip as trip_module
from booking_agent.agent import build_agent, check_route
from booking_agent.pricing import fare_code, offer_ids
from booking_agent.requirements import budget_name
from booking_agent.trip import ChangedWish, ReadWish, Trip
from booking_agent.wiring import declarations
from coordinator_cases import (
    ARMS,
    CASES,
    HARDEST,
    REBUILT,
    Case,
    Change,
    Context,
    Keep,
    Reference,
    by_id,
    find,
)
from google.adk.models.lite_llm import LiteLlm, LiteLLMClient
from judge import Judged, NotJudged, SoftLimit, judge, met
from planners import SOURCE as PLANNER
from planners import Planner, expected
from scripted_llm_sim import app as simulator
from travel_agency.events.booking import (
    ClarificationRequested,
    OptionSelectionRequested,
    ProposalReady,
    ProposalRejectionRequested,
    TripChangeRequested,
    TripRequested,
)
from travel_agency.event_types import PLAN_REQUESTED
from travel_agency.events.planning import PlanProposed, PlanRequested

RUNS = Path(__file__).with_name("runs")
REQUESTS = RUNS / "plan_requests.jsonl"
PLANS = RUNS / "plans.jsonl"
SOURCE = "BookingAgent"
CUSTOMER = 1
SETUP = "booking-setup"  # the scripted model of the steps before the turn judged
NO_MODEL = "booking-no-model"  # a scripted model with no answer: code's rule answers
LATER = timedelta(minutes=10)  # a request judged on offers still valid
LAPSED = timedelta(hours=2)  # a request judged after every offer of the first plans lapsed
CLEAR_GAIN = Decimal("0.95")  # a total at most this share of the first option's
SETUP_CAP = 10_000  # the steps before the turn judged show every alternative
# The words of money: an option's text holding one of them is about its price or a limit. A
# total of travel time is no total of money.
MONEY = re.compile(
    r"\b(?:budget|limit|price|cost|spend|pay|cap|total(?!\s+(?:travel\s+|flying\s+)?time))s?\b"
    r"|\b(?:expensive|pricier|over|usd)\b|\$",
    re.IGNORECASE,
)
# The words putting an option within a limit, read beside a word of money.
WITHIN = re.compile(r"\b(?:within|under|inside|fits?)\b", re.IGNORECASE)


# --- step 1: the plan requests, with no model

# The groups judged on the reading or the merge alone: a run stops when the plan requests are
# sent, so their cases ask for no plan.
READ_ALONE = ("owners", "merge")


def requests_of(case: Case) -> list[dict]:
    """The plan requests of a case: those of its first planning (revision 1), and for a change
    judged the requests changed by it, or those of every item where the offers approved lapsed
    (revision 2). The changes are made on the Trip as a run makes them, code's steps and then
    the merge, answered by the reference list merged, so the wishes of an item's text stand in
    a run's order. A case of the groups `owners` and `merge` asks for none."""
    if case.group in READ_ALONE:
        return []
    trip = _read(case)
    asked = trip.request_planning(ids=_afresh(trip))
    first = {a.item: _event(trip, a.item, a.request_id, a.request) for a in asked}
    lines = [
        {"case": case.id, "revision": 1, "item": item, "event": e} for item, e in first.items()
    ]
    changes = _changes(case)
    if not changes:
        return lines
    for change in changes:
        _change(trip, change)
    lapsed = case.reopened is not None and case.reopened.lapsed
    for place, item in enumerate(trip.open_items(), 1):
        event = _composed(trip, item, place)
        earlier = first.get(item)
        if lapsed or earlier is None or _asking(earlier) != _asking(event):
            lines.append({"case": case.id, "revision": 2, "item": item, "event": event})
    return lines


def _changes(case: Case) -> list[Change]:
    """The changes of a case up to the request judged, in order; none where the request judged
    is no change."""
    if case.change is not None:
        return [case.change]
    if case.reopened is None or not isinstance(case.reopened.judged, Change):
        return []
    steps = (*case.reopened.before, case.reopened.judged)
    return [step for step in steps if isinstance(step, Change)]


def _read(case: Case) -> Trip:
    """The case's trip opened on its words and its writer, and read by its reference."""
    trip = Trip(trip_id=1)
    request = _requested(case.requirements, case.words, case.written_by)
    refused = trip.open(request.model_copy(update={"attributes_": _STATED}))
    if refused is not None:
        raise ValueError(f"the case's requirements are refused: {refused.reason}")
    if trip.scoping_due:  # the scoping turn, answered by the reference
        trip.scope(list(case.reference))
    return trip


def _change(trip: Trip, change: Change) -> None:
    """A change made on the Trip: code's steps, then the merge where it is due, answered by the
    reference list merged."""
    request = _change_requested(trip, change).model_copy(update={"attributes_": _CHANGED})
    refused = trip.change(request)
    if refused is not None:
        raise ValueError(f"the case's change is refused: {refused.reason}")
    if trip.merge_due:
        trip.merge(*merge_call(trip, change.merged))


def merge_call(trip: Trip, merged: Sequence[Reference]) -> tuple[list, list, list]:
    """The call of the merge tool turning the wishes in force after code's steps into the list
    merged: the wishes added, each wish in force differing from it (and every wish on items
    where an item is new or changed, as the merge must place it), and the ids withdrawn."""
    in_force = {wish.id: _listed(wish) for wish in trip.revision.wishes}
    placing = bool(trip.merging.items)
    added, changed = [], []
    for each in merged:
        if each.id is None:
            added.append(ReadWish(**each.model_dump()))
            continue
        if _listed(each) == in_force[each.id] and not (placing and each.scope == "items"):
            continue
        fields = each.model_dump(exclude={"wish"})
        changed.append(ChangedWish(id=each.id, wish=each.wish if each.said else None, **fields))
    kept = {each.id for each in merged}
    return added, changed, [n for n in in_force if n not in kept]


def _listed(wish) -> tuple:
    """A wish of the Trip, or of a reference, as a comparable row: its words, the parties
    asking it, its items (None across the trip), and its strength."""
    if isinstance(wish, ReadWish):
        on = None if wish.scope == "trip" else tuple(a.item for a in wish.items if a.applies)
        return wish.wish, tuple(wish.asked_by), on, wish.strength
    on = None if wish.applies_to.kind == "trip" else tuple(wish.applies_to.items)
    return wish.words, tuple(wish.asked_by), on, wish.strength


def _afresh(trip: Trip):
    """The ids of a trip planned afresh, numbered from 1 in the order of its requests, as
    `_composed` numbers them and the Planner's recorded answers are keyed."""
    return lambda requests: [f"{trip.trip_id}-{place}" for place in range(1, len(requests) + 1)]


def _composed(trip: Trip, item: int, place: int) -> dict:
    """An item's plan request composed from its brief in force, numbered as on a trip planned
    afresh, as the Planner's recorded answers are keyed."""
    request = PlanRequested(reason=None, **trip.brief(item).model_dump())
    return _event(trip, item, f"{trip.trip_id}-{place}", request)


def _event(trip: Trip, item: int, request_id: str, request: PlanRequested) -> dict:
    """A plan request as its event, as Booking publishes it: under its id, about its trip, in
    the lane of the trip and its item, with its data."""
    return WireEvent(
        id=request_id,
        type=PLAN_REQUESTED,
        source="BookingAgent",
        subject=str(trip.trip_id),
        partitionkey=render_key((trip.trip_id, item)),
        data=data_of(request),
    ).model_dump(mode="json", exclude_none=True)


# The attributes of a request opened, and of a change made, with no broker: any time before the
# trips.
_STATED = ContextAttributes(
    id="evaluation", type="booking.TripRequested", source="Evaluation", time=datetime.now(UTC)
)
_CHANGED = ContextAttributes(
    id="evaluation-change",
    type="booking.TripChangeRequested",
    source="Evaluation",
    time=datetime.now(UTC),
)


def _asking(event: dict) -> tuple:
    return tuple(json.dumps(event["data"][k], sort_keys=True) for k in _ASKED)


_ASKED = ("wanted", "adults", "children", "price", "wishes")


def _requested(requirements, words: str, written_by: int | None = None) -> TripRequested:
    return TripRequested(
        **requirements.model_dump(),
        conversation_id="evaluation",
        customer_id=CUSTOMER,
        preferences=words,
        written_by=written_by,
    )


def _change_requested(trip: Trip, change: Change) -> TripChangeRequested:
    return TripChangeRequested(
        trip_id=trip.trip_id,
        customer_id=CUSTOMER,
        requirements=change.requirements,
        requirements_revision=trip.requirements_revision,
        preferences=change.words,
        withdrawn_wishes=list(change.withdrawn),
        written_by=change.written_by,
        reason=change.reason,
    )


# --- the recorded plans


@dataclass(frozen=True)
class Recorded:
    """A recorded plan: the Planner's answer, and when it was made."""

    plan: PlanProposed
    made_at: datetime


def read_plans(path: Path) -> dict[tuple[str, int, int], Recorded]:
    """The recorded plans, by case, revision and item. A plan of an earlier build, refused by
    its reading class, stops the run with the file's name: no record is reused across the
    change of its shape."""
    found = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        try:
            plan = PlanProposed.model_validate(record["plan"])
        except ValidationError as refused:
            sys.exit(f"{path}: a plan of an earlier shape, so write the plans again:\n{refused}")
        key = (record["case"], record["revision"], record["item"])
        found[key] = Recorded(plan, datetime.fromisoformat(record["made_at"]))
    return found


def _moved(recorded: Recorded, to: datetime) -> list:
    """The plan's alternatives, every offer moved as if the plan were made at `to`."""
    shift = to - recorded.made_at
    data = recorded.plan.model_dump(mode="json")

    def walk(value):
        if isinstance(value, dict):
            return {
                k: (
                    (datetime.fromisoformat(v) + shift).isoformat()
                    if k == "valid_until" and isinstance(v, str)
                    else walk(v)
                )
                for k, v in value.items()
            }
        if isinstance(value, list):
            return [walk(v) for v in value]
        return value

    return PlanProposed.model_validate(walk(data)).alternatives


def _without(alternatives: list, gone: tuple) -> list:
    """The alternatives without the fares holding the offers of `gone` (a pick's offer ids)."""
    kept = []
    for alternative in alternatives:
        fares = [fare for fare in alternative.fares if offer_ids(fare) != gone]
        if fares:
            kept.append(alternative.model_copy(update={"fares": fares}))
    return kept


# --- the scripted model, in a thread of this process


class Scripted:
    """The scripted model, served on a port of this machine for the steps before the turn
    judged, and for a run with no model."""

    def __init__(self) -> None:
        self._server = uvicorn.Server(
            uvicorn.Config(simulator.app, host="127.0.0.1", port=0, log_level="warning")
        )
        self._thread = threading.Thread(target=self._server.run, daemon=True)

    def __enter__(self) -> Self:
        self._thread.start()
        while not self._server.started:
            time.sleep(0.01)
        return self

    def __exit__(self, *exc_info: object) -> None:
        self._server.should_exit = True
        self._thread.join()

    @property
    def base(self) -> str:
        (socket,) = self._server.servers[0].sockets
        return f"http://127.0.0.1:{socket.getsockname()[1]}/v1"

    def model(self, name: str) -> LiteLlm:
        return LiteLlm(model=f"openai/{name}", api_base=self.base, api_key="scripted")


def _answers(*calls: dict, contains: str) -> dict:
    return {"model": SETUP, "answer": {"tool_calls": list(calls)}, "contains": [contains]}


SCOPING = "You read the wishes of the parties"
MERGING = "You keep the list of the wishes of the parties"
PROPOSING = "You choose the trip options"


def _scope_rule(reference) -> dict:
    wishes = [wish.model_dump() for wish in reference]
    return _answers({"name": "scope", "arguments": {"wishes": wishes}}, contains=SCOPING)


def _merge_rule(call: tuple[list, list, list]) -> dict:
    added, changed, withdrawn = call
    arguments = {
        "added": [wish.model_dump() for wish in added],
        "changed": [wish.model_dump() for wish in changed],
        "withdrawn": list(withdrawn),
    }
    return _answers({"name": "merge", "arguments": arguments}, contains=MERGING)


def _rules(*rules: dict) -> None:
    simulator.add_rules([simulator.Rule.model_validate(rule) for rule in rules])


def _present_rules(codes: list[str]) -> list[dict]:
    option = {"fares": codes, "label": "earlier", "rationale": "as chosen", "gives_up": []}
    return [
        _answers(
            {"name": "present", "arguments": {"options": [option], "suggestions": []}},
            contains=PROPOSING,
        ),
    ]


def _ask_rule() -> dict:
    asked = {"question": "What would you like instead?", "suggestions": []}
    return _answers({"name": "request_clarification", "arguments": asked}, contains=PROPOSING)


# --- the model calls, recorded


class Calls:
    """Every model call of the agent's turns, as ADK asks LiteLLM."""

    def __init__(self) -> None:
        self.made: list[dict] = []

    @contextmanager
    def recording(self) -> Iterator[None]:
        original = LiteLLMClient.acompletion

        async def acompletion(client, model, messages, tools, **arguments):
            call = {
                "model": model,
                "tools": [t["function"]["name"] for t in tools or []],
                "messages": messages or [],
                "characters": len(json.dumps(messages or [], default=str)),
                "calls": [],
                "input_tokens": 0,
                "output_tokens": 0,
                "failed": None,
            }
            self.made.append(call)
            started = time.perf_counter()
            try:
                response = await original(client, model, messages, tools, **arguments)
            except Exception as failed:
                call["failed"] = f"{type(failed).__name__}: {failed}"[:300]
                raise
            finally:
                call["seconds"] = round(time.perf_counter() - started, 2)
            usage = getattr(response, "usage", None)
            call["input_tokens"] = getattr(usage, "prompt_tokens", 0) or 0
            call["output_tokens"] = getattr(usage, "completion_tokens", 0) or 0
            message = response.choices[0].message
            for tool_call in getattr(message, "tool_calls", None) or []:
                try:
                    said = json.loads(tool_call.function.arguments or "{}")
                except json.JSONDecodeError:
                    said = None
                call["calls"].append({"name": tool_call.function.name, "arguments": said})
            return response

        LiteLLMClient.acompletion = acompletion
        try:
            yield
        finally:
            LiteLLMClient.acompletion = original


# --- one run of one case


@dataclass
class _System:
    """The in-memory ports of one run: a broker for each agent in turn, one journal, and the
    stand-in Planner on the broker in use, where the steps ask for plans."""

    clock: datetime
    journal: InMemoryJournal = field(
        default_factory=lambda: InMemoryJournal(SOURCE, "trips", created_table="plans")
    )
    broker: InMemoryBroker = field(default_factory=InMemoryBroker)
    planner: Planner | None = None
    sent: int = 0

    async def send(self, fact, at: datetime) -> str:
        self.sent += 1
        id = f"evaluation-{self.sent}"
        attributes = {"time": at.isoformat()}
        await publish_fact(self.broker, "Evaluation", fact, attributes=attributes, id=id)
        await self.broker.settled()
        return id

    def caused(self, ids: Sequence[str], *types: type) -> list:
        names = {f"{t.__module__.rsplit('.', 1)[-1]}.{t.__name__}": t for t in types}
        return [
            names[e.type].model_validate(e.data)
            for e in self.broker.published
            if getattr(e, "causationid", None) in ids and e.type in names
        ]

    async def trip(self) -> Trip:
        state, _ = await self.journal.state_store.load(1)
        return eda.read_tolerantly(Trip, state)


@contextmanager
def _ports(system: _System) -> Iterator[None]:
    """The connections of `app.py`, opened on the run's in-memory ports, and the Trip's clock."""

    @asynccontextmanager
    async def event_broker(client_name, start="now"):
        yield system.planner.delivery if client_name == PLANNER else system.broker

    @asynccontextmanager
    async def journal(client_name, created_table=None):
        yield system.journal

    saved = connect.event_broker, connect.journal, trip_module.now
    connect.event_broker, connect.journal = event_broker, journal
    trip_module.now = lambda: system.clock
    try:
        yield
    finally:
        connect.event_broker, connect.journal, trip_module.now = saved


def _activator(system: _System, model=None, cap: int | None = None) -> Activator:
    """The Booking agent attached as `app.py` attaches it."""
    agent = build_agent(model, plans=InMemoryStateView(system.journal.created_store))
    if cap is not None:
        agent.cap = cap
    return Activator(agent, **declarations(), source=SOURCE)


@dataclass
class _Planning:
    """The case's plans as handed over by the stand-in Planner: the first plans, then those of
    the change judged."""

    case: Case
    recorded: Mapping[tuple[str, int, int], Recorded]
    revision: int = 1
    gone: dict[int, tuple] = field(default_factory=dict)
    handed: dict[int, list] = field(default_factory=dict)  # the alternatives in force, by item
    asked: list[tuple[int, PlanRequested]] = field(default_factory=list)  # by item, in order
    reported: set[str] = field(default_factory=set)  # the answers' ids already returned
    # The item of a request, by its key, whole, among the keys of the case's items on trip 1.
    item_of: Callable[[PlanRequested], int] = field(init=False)

    def __post_init__(self) -> None:
        items = {item for (case_id, _, item) in self.recorded if case_id == self.case.id}
        self.item_of = expected(1, {item: item for item in items})

    def plan(self, item: int, at: datetime) -> list:
        found = self.recorded.get((self.case.id, self.revision, item))
        if found is None:
            found = self.recorded[(self.case.id, 1, item)]
        alternatives = _moved(found, at)
        if item in self.gone:
            alternatives = _without(alternatives, self.gone[item])
        return alternatives

    def alternatives(self, request: PlanRequested, at: datetime) -> list:
        """The stand-in's alternatives for a request: its item's plan at the run's clock, the
        item found by the request's key."""
        item = self.item_of(request)
        self.asked.append((item, request))
        alternatives = self.plan(item, at)
        self.handed[item] = alternatives
        return alternatives

    @asynccontextmanager
    async def answering(self, system: _System) -> AsyncIterator[None]:
        """The stand-in Planner on the run's broker in use, answering every request in the
        settling of the publish causing it, in the order published."""
        system.planner = Planner(system.broker, lambda request: self.alternatives(request, system.clock))  # fmt: skip
        async with system.planner.running():
            yield

    def answers(self, system: _System) -> list[str]:
        """The ids of the answers published since the last call, in order."""
        found = [
            e.id
            for e in system.broker.published
            if e.type == "planning.PlanProposed" and e.id not in self.reported
        ]
        self.reported.update(found)
        return found


class _Ended:
    """The turns of a run ended by code's rule, by name (`scope`, `merge`, `propose`): the
    Trip's operations recording no accepted call, watched."""

    TURNS = ("scope", "merge", "propose")

    def __init__(self) -> None:
        self.by_code: set[str] = set()

    @contextmanager
    def watching(self) -> Iterator[None]:
        originals = {name: getattr(Trip, f"{name}_unanswered") for name in self.TURNS}

        def watched(name, original):
            def unanswered(trip):
                self.by_code.add(name)
                return original(trip)

            return unanswered

        for name, original in originals.items():
            setattr(Trip, f"{name}_unanswered", watched(name, original))
        try:
            yield
        finally:
            for name, original in originals.items():
                setattr(Trip, f"{name}_unanswered", original)


CLOCK = datetime(2027, 2, 1, 12, 0, tzinfo=UTC)  # a run with no plans: before every trip


async def run_case(
    case: Case,
    recorded: Mapping[tuple[str, int, int], Recorded],
    scripted: Scripted,
    *,
    run: int,
    model=None,
    label: str,
) -> dict:
    """One run of one case: the steps before the turn judged on the scripted model, then the
    request judged on the model evaluated (the agent's own where `model` is None)."""
    made = [r.made_at for (c, rev, _), r in recorded.items() if c == case.id and rev == 1]
    system = _System(clock=min(made, default=CLOCK))
    planning = _Planning(case, recorded)
    calls = Calls()
    ended = _Ended()
    earlier: dict[int, tuple] = {}
    setup_by_code = None
    stepped = None
    seconds = time.perf_counter()
    with ended.watching(), _ports(system), calls.recording():
        if case.reopened is None and case.change is None:
            judged_ids = await _opened_trip(system, planning, model, case)
        else:
            earlier = await _set_up(system, planning, scripted, case)
            setup_by_code = "propose" in ended.by_code
            ended.by_code.clear()
            judged_ids, stepped = await _judged(system, planning, model, case, earlier)
        trip = await system.trip()
    seconds = time.perf_counter() - seconds
    outcome = system.caused(judged_ids, ProposalReady, ClarificationRequested)
    evaluated = [c for c in calls.made if c["model"] != f"openai/{SETUP}"]
    return _record(
        case,
        run,
        label,
        trip,
        planning,
        earlier,
        outcome[-1] if outcome else None,
        evaluated,
        ended=ended.by_code,
        setup_by_code=setup_by_code,
        stepped=stepped,
        plan_requests=sum(e.type == "planning.PlanRequested" for e in system.broker.published),
        seconds=seconds,
        failed=[repr(error) for _, error in system.broker.failed],
    )


async def _opened_trip(system, planning, model, case) -> list[str]:
    """The trip requested on the model evaluated, and planned unless its case is judged on the
    reading alone: the ids sent."""
    request = _requested(case.requirements, case.words, case.written_by)
    if case.group in READ_ALONE:
        async with _activator(system, model).running():
            return [await system.send(request, system.clock)]
    async with _activator(system, model).running(), planning.answering(system):
        ids = [await system.send(request, system.clock)]
        return ids + planning.answers(system)


async def _set_up(system, planning, scripted, case) -> dict[int, tuple]:
    """The steps before the turn judged, on the scripted model, its reading the reference: a
    trip of the group `merge` requested alone; a trip of the group `after` requested, planned
    and proposed with the first fare of each item; a reopened trip requested, planned, proposed
    with its earlier choice and approved, then changed or rejected as the case says. The
    earlier choice of a reopened trip, by item, as what was offered and the fare."""
    reopened = case.reopened
    request = _requested(case.requirements, case.words, case.written_by)
    _rules(_scope_rule(case.reference))
    if case.group in READ_ALONE:
        async with _activator(system, scripted.model(SETUP), cap=SETUP_CAP).running():
            await system.send(request, system.clock)
        return {}
    first = {}
    for (case_id, revision, item), found in planning.recorded.items():
        if case_id == case.id and revision == 1:
            first[item] = found.plan.alternatives
    if reopened is None:
        codes, earlier = [fare_code(item, 0, 0) for item in sorted(first)], {}
    else:
        places = {item: find(first[item], finder) for item, finder in reopened.earlier.items()}
        codes = [fare_code(item, a, f) for item, (a, f) in sorted(places.items())]
        earlier = {
            item: (first[item][a].offered, first[item][a].fares[f])
            for item, (a, f) in places.items()
        }
    _rules(*_present_rules(codes))
    setup = _activator(system, scripted.model(SETUP), cap=SETUP_CAP)
    async with setup.running(), planning.answering(system):
        await system.send(request, system.clock)
        if reopened is None:
            return earlier
        await system.send(_selected(1), system.clock)
        for step in reopened.before:
            trip = await system.trip()
            if isinstance(step, Change):
                changed = _change_requested(trip, step)
                stepped = _after_code(trip, changed, system.clock)
                if stepped.merge_due:
                    _rules(_merge_rule(merge_call(stepped, step.merged)))
                _rules(*_present_rules(codes))
                await system.send(changed, system.clock)
            else:
                _rules(_ask_rule())
                await system.send(_rejected(len(trip.proposals), step.reason), system.clock)
    return earlier


async def _judged(system, planning, model, case, earlier) -> tuple[list[str], Trip | None]:
    """The request judged, on the model evaluated, on a broker of its own: the ids sent, and
    for a change the Trip as its steps of code leave it, before any merge. A case judged on the
    merge alone stops when the plan requests are sent."""
    judged = case.change if case.change is not None else case.reopened.judged
    lapsed = case.reopened is not None and case.reopened.lapsed
    system.broker = InMemoryBroker()
    system.clock += LAPSED if lapsed else LATER
    planning.revision = 2
    if case.reopened is not None:
        planning.gone = {item: offer_ids(earlier[item][1]) for item in case.reopened.gone}
    stepped = None
    async with AsyncExitStack() as running:
        await running.enter_async_context(_activator(system, model).running())
        if case.group not in READ_ALONE:
            await running.enter_async_context(planning.answering(system))
        trip = await system.trip()
        if isinstance(judged, Change):
            changed = _change_requested(trip, judged)
            stepped = _after_code(trip, changed, system.clock)
            ids = [await system.send(changed, system.clock)]
        else:
            proposal = len(trip.proposals)
            ids = [await system.send(_rejected(proposal, judged.reason), system.clock)]
        if case.group not in READ_ALONE:
            ids += planning.answers(system)
    return ids, stepped


def _after_code(trip: Trip, request: TripChangeRequested, at: datetime) -> Trip:
    """A copy of the Trip with the change's steps of code made, its merge still due where one
    is: the wishes in force as the merge turn is shown them."""
    copy = eda.read_tolerantly(Trip, trip.model_dump(mode="json"))
    attributes = _CHANGED.model_copy(update={"time": at})
    copy.change(request.model_copy(update={"attributes_": attributes}))
    return copy


def _selected(proposal: int) -> OptionSelectionRequested:
    return OptionSelectionRequested(trip_id=1, customer_id=CUSTOMER, proposal=proposal, rank=1)


def _rejected(proposal: int, reason: str) -> ProposalRejectionRequested:
    return ProposalRejectionRequested(
        trip_id=1, customer_id=CUSTOMER, proposal=proposal, reason=reason
    )


# --- the record of a run, and the seven counts


def _record(
    case: Case,
    run: int,
    label: str,
    trip: Trip,
    planning: _Planning,
    earlier: Mapping[int, tuple],
    outcome,
    calls: list[dict],
    *,
    ended: set[str],
    setup_by_code: bool | None,
    stepped: Trip | None,
    plan_requests: int,
    seconds: float,
    failed: list[str],
) -> dict:
    record = {
        "case": case.id,
        "group": case.group,
        "run": run,
        "model": label,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "revision": planning.revision,
        **_reading(case, trip, planning),
        **_merge(case, trip, stepped),
        **_turn(calls, ended),
        "setup_ended_by": None if setup_by_code is None else ("code" if setup_by_code else "model"),
        "plan_requests": plan_requests,
        "seconds": round(seconds, 2),
        "failures": failed,
    }
    if case.group in READ_ALONE:  # judged on the reading or the merge alone
        return record
    requirements = trip.requirements
    plans = {item.item: planning.handed.get(item.item, []) for item in requirements.items}
    context = Context(plans=plans, earlier=earlier)
    checks = case.checks(context)
    try:
        judged = judge(requirements, plans, checks)
    except NotJudged as stopped:
        judged = None
        note = str(stopped)
    else:
        note = None
    record.update(
        {
            "checks": [check.name for check in checks],
            "judged": judged is not None,
            "not_judged": note,
            "earlier": {item: _described(*pick) for item, pick in sorted(earlier.items())},
            "best": judged.best if judged else None,
            "largest": [sorted(s) for s in judged.sets] if judged else None,
        }
    )
    codes = ()
    if isinstance(outcome, ProposalReady):
        codes = trip.proposals[outcome.proposal - 1].codes
    record.update(_judged_outcome(case, requirements, checks, judged, outcome, codes))
    return record


def _described(offered, fare) -> str:
    """A pick in a few words: its flights and fare, or its hotel and rate."""
    if offered.kind == "flights":
        flown = " / ".join(
            f"{s.carrier}{s.number} {s.departs:%d %H:%M}"
            for j in offered.journeys
            for s in j.segments
        )
        return f"{flown}; {', '.join(t.fare_conditions for t in fare.tickets)}"
    return f"{offered.hotel}, {offered.stars} stars, {offered.area}; {fare.rate_plan}"


def _reading(case: Case, trip: Trip, planning: _Planning) -> dict:
    """The wishes in force after the turn judged; for a first reading its three verdicts (part
    G); and, for a case planned, whether the run planned otherwise than the reference."""
    first = case.reopened is None and case.change is None
    revision = trip.revisions[0] if first else trip.revision
    wishes = [_scoped(wish) for wish in revision.wishes]
    verdicts = first_reading(case, wishes) if first else dict.fromkeys(VERDICTS)
    otherwise = None
    if case.group not in READ_ALONE:
        reference = {}
        for line in requests_of(case):
            reference.setdefault(line["item"], []).append(line["event"]["data"]["wishes"])
        otherwise = any(
            data_of(request)["wishes"] not in reference.get(item, [])
            for item, request in planning.asked
        )
    return {"scope": wishes, **verdicts, "planned_otherwise": otherwise}


VERDICTS = (
    "applies_to_right",
    "asked_by_right",
    "strength_right",
    "asked_by_wishes",
    "strength_wishes",
)


def _scoped(wish) -> dict:
    """A wish of the Trip as a run records it: its id, where it applies (its scope and its
    items), its words, the parties asking it, and its strength."""
    on = [] if wish.applies_to.kind == "trip" else list(wish.applies_to.items)
    return {
        "id": wish.id,
        "scope": wish.applies_to.kind,
        "items": on,
        "wish": wish.words,
        "asked_by": list(wish.asked_by),
        "strength": wish.strength,
    }


def scope_right(case: Case, wishes: list[dict]) -> bool | None:
    """The strict judge's reading of a scope written, for a case with one."""
    if case.expected is None:
        return None
    sets = [set(w["items"]) for w in wishes if w["scope"] == "items"]
    right = case.expected.right(sets, sum(w["scope"] == "trip" for w in wishes))
    return right


def _merge(case: Case, trip: Trip, stepped: Trip | None) -> dict:
    """For a change judged with the merge due: the wishes in force before the merge (after
    code's steps) and after it, the items new or changed, and the merge's verdict (part G)."""
    if stepped is None or not stepped.merge_due:
        return {"merge_right": None}
    change = case.change if case.change is not None else case.reopened.judged
    before = [_scoped(wish) for wish in stepped.revision.wishes]
    after = [_scoped(wish) for wish in trip.revision.wishes]
    return {
        "before": before,
        "after": after,
        "placing": list(stepped.merging.items),
        "merge_right": merge_verdict(change, before, after),
    }


# --- the verdicts of a reading and of a merge (part G of the plan)


@dataclass(frozen=True)
class Placed:
    """A wish as the verdicts read it: the parties asking it, its items (None where it is
    judged across the trip), and its strengths, the one written or those accepted by its
    reference, its own first. Beside them its words and its id, and for a reference wish its
    deciding words as a pattern (`said`): on a first reading, where two reference wishes share
    items, so a wish written is paired with one of them by its words; on a list after a change,
    where its words are new. A reference wish whose ask is changed (`ask_changed`) is right in
    either form of a changed ask (`merge_right`)."""

    parties: frozenset[int]
    items: frozenset[int] | None
    strengths: tuple[str, ...]
    words: str = ""
    id: str | None = None
    said: str = ""
    ask_changed: bool = False


def placed_written(wish: Mapping) -> Placed:
    """A wish as a run records it (`_scoped`)."""
    items = None if wish["scope"] == "trip" else frozenset(wish["items"])
    parties = frozenset(wish["asked_by"])
    return Placed(parties, items, (wish["strength"],), wish["wish"], wish.get("id"))


def placed_reference(reference: Reference) -> Placed:
    items = None
    if reference.scope == "items":
        items = frozenset(answer.item for answer in reference.items if answer.applies)
    return Placed(
        frozenset(reference.asked_by),
        items,
        tuple(reference.accepted),
        reference.wish,
        reference.id,
        reference.said,
        reference.ask_changed,
    )


def taking_of(requirements) -> dict[int, frozenset[int]]:
    """The parties taking each item."""
    return {
        item.item: frozenset(part.party for part in item.parties) for item in requirements.items
    }


def _holds(words: str, reference: Placed) -> bool:
    """Whether words hold a reference wish's deciding words, where it names them."""
    return not reference.said or re.search(reference.said, words, re.IGNORECASE) is not None


def _inside(wish: Placed, reference: Placed, taking: Mapping[int, frozenset[int]]) -> bool:
    """Whether a wish lies inside a reference wish: its parties among the reference's, and on
    items, its items among the reference's, each taken by one of its parties. A wish across
    the trip lies inside one across the trip alone."""
    if not wish.parties <= reference.parties:
        return False
    if wish.items is None or reference.items is None:
        return wish.items is None and reference.items is None
    taken = all(taking.get(item, frozenset()) & wish.parties for item in wish.items)
    return wish.items <= reference.items and taken


def _covers(
    wishes: Sequence[Placed], reference: Placed, taking: Mapping[int, frozenset[int]]
) -> bool:
    """Whether the wishes cover a reference wish: each of its parties named, and on items each
    asking party on each of its items taken by the party."""
    named = frozenset().union(*(wish.parties for wish in wishes))
    if not reference.parties <= named:
        return False
    if reference.items is None:
        return True
    pairs = {(party, item) for wish in wishes for party in wish.parties for item in wish.items}
    return all(
        (party, item) in pairs
        for item in reference.items
        for party in reference.parties & taking.get(item, frozenset())
    )


def reading_verdicts(
    written: Sequence[Placed], reference: Sequence[Placed], taking: Mapping[int, frozenset[int]]
) -> dict:
    """Asked by: every wish written lies inside one reference wish, and every reference wish is
    covered by the wishes inside it, so a wish may be split by party or by item, never widened.
    A reference wish naming its deciding words (`said`) holds only the wishes written whose
    words hold them. Strength: every reference wish is covered by the wishes inside it of an
    accepted strength, and every wish inside it is of an accepted strength, so a wish written
    twice passes only where both are. With each, the verdict of each reference wish, in order."""
    inside = [
        {
            place
            for place, each in enumerate(reference)
            if _inside(wish, each, taking) and _holds(wish.words, each)
        }
        for wish in written
    ]

    def paired(place: int) -> list[Placed]:
        return [wish for wish, places in zip(written, inside, strict=True) if place in places]

    def strong(place: int) -> bool:
        accepted = reference[place].strengths
        wishes = paired(place)
        return all(wish.strengths[0] in accepted for wish in wishes) and _covers(
            wishes, reference[place], taking
        )

    asked = [_covers(paired(place), each, taking) for place, each in enumerate(reference)]
    strength = [strong(place) for place in range(len(reference))]
    return {
        "asked_by_right": all(inside) and all(asked),
        "strength_right": all(strength),
        "asked_by_wishes": asked,
        "strength_wishes": strength,
    }


NOT_JUDGED = dict.fromkeys(
    ("asked_by_right", "strength_right", "asked_by_wishes", "strength_wishes")
)


def judged_reading(
    applies: bool | None,
    written: Sequence[Placed],
    reference: Sequence[Placed],
    taking: Mapping[int, frozenset[int]],
) -> dict:
    """The three verdicts of a first reading. Asked by and strength are judged only where the
    verdict of where each wish applies holds (or where no strict judge reads the case), so an
    error of where a wish applies counts once; elsewhere they are recorded as not judged
    (None)."""
    if applies is False:
        return {"applies_to_right": False, **NOT_JUDGED}
    return {"applies_to_right": applies, **reading_verdicts(written, reference, taking)}


def first_reading(case: Case, wishes: list[dict]) -> dict:
    """The three verdicts of a first reading: applies to, by the strict judge where the case
    has one; asked by; and strength, with each reference wish's verdicts (`judged_reading`). A
    wish on a set of items allowed by the strict judge as a harmless extra is left out of the
    last two, as the strict judge leaves it out."""
    optional = set(case.expected.optional) if case.expected else set()
    judged = [
        placed_written(w)
        for w in wishes
        if not (w["scope"] == "items" and frozenset(w["items"]) in optional)
    ]
    reference = [placed_reference(each) for each in case.reference]
    taking = taking_of(case.requirements)
    return judged_reading(scope_right(case, wishes), judged, reference, taking)


def _as_added(expected: Sequence[Placed], after: Sequence[Placed]) -> list[Placed]:
    """The reference list, a wish whose ask is changed and whose id is gone from the list after
    the merge read as a wish added: the second form of a changed ask, the wish withdrawn and
    one wish added holding the new ask."""
    ids = {wish.id for wish in after}
    return [
        replace(each, id=None, words="") if each.ask_changed and each.id not in ids else each
        for each in expected
    ]


def merge_right(
    expected: Sequence[Placed],
    before: Sequence[Placed],
    after: Sequence[Placed],
    taking: Mapping[int, frozenset[int]],
) -> bool:
    """Whether the whole list after a merge is the reference's list. The ids in force are the
    reference's kept ids and new ids, and no other. Each kept wish has the reference's parties
    and items exactly, an accepted strength, and its words as before; where the reference
    marks its words as changed, they differ from before and hold its deciding words. A wish
    restated as it stands is kept. Each new wish is paired with a reference wish added: by
    structure where the reference adds one, by its deciding words where it adds more; then
    judged as a first reading against it, so it may be split by party or by item, never
    widened, and its words are not compared. A new wish paired with none is wrong, and so is a
    reference wish added with none paired. A changed ask is right in either form: the wish
    changed in place under its id, its words holding the new ask, on the same parties and
    items; or the wish withdrawn and one wish added, its words holding the new ask."""
    expected = _as_added(expected, after)
    was = {wish.id: wish for wish in before}
    kept = {each.id: each for each in expected if each.id is not None}
    added = [each for each in expected if each.id is None]
    now = {wish.id: wish for wish in after if wish.id in was}
    if set(now) != set(kept):
        return False
    for id, each in kept.items():
        wish = now[id]
        if (wish.parties, wish.items) != (each.parties, each.items):
            return False
        if wish.strengths[0] not in each.strengths:
            return False
        same = wish.words == was[id].words
        if each.said:
            if same or not _holds(wish.words, each):
                return False
        elif not same:
            return False
    paired: list[list[Placed]] = [[] for _ in added]
    for wish in [wish for wish in after if wish.id not in was]:
        matching = list(range(len(added)))
        if len(added) > 1:
            matching = [n for n, each in enumerate(added) if _holds(wish.words, each)]
        matching = [n for n in matching if not added[n].ask_changed or _holds(wish.words, added[n])]
        if not matching:
            return False
        inside = [n for n in matching if _inside(wish, added[n], taking)]
        paired[(inside or matching)[0]].append(wish)
    for each, wishes in zip(added, paired, strict=True):
        if each.ask_changed and len(wishes) != 1:
            return False
        by_structure = replace(each, said="")
        verdicts = reading_verdicts(wishes, [by_structure], taking)
        if not (verdicts["asked_by_right"] and verdicts["strength_right"]):
            return False
    return True


def merge_verdict(change: Change, before: list[dict], after: list[dict]) -> bool:
    """A case's merge, judged by its change's reference list merged."""
    return merge_right(
        [placed_reference(each) for each in change.merged],
        [placed_written(wish) for wish in before],
        [placed_written(wish) for wish in after],
        taking_of(change.requirements),
    )


def out_of_force_entries(gives_up: Sequence[str], patterns: Sequence[str]) -> list[str]:
    """The entries of an option's `gives_up` holding the words of a wish no longer in force."""
    return [
        entry for entry in gives_up if any(re.search(p, entry, re.IGNORECASE) for p in patterns)
    ]


def names_out_of_force(gives_up: Sequence[str], patterns: Sequence[str]) -> bool:
    """Whether an entry of an option's `gives_up` holds the words of a wish no longer in
    force."""
    return bool(out_of_force_entries(gives_up, patterns))


def in_force_reference(case: Case) -> tuple[Reference, ...]:
    """The reference wishes in force at the turn judged: the list merged by the change judged
    where it gives one, the first reading otherwise."""
    judged = case.change
    if judged is None and case.reopened is not None:
        judged = case.reopened.judged
    if isinstance(judged, Change) and judged.merged:
        return judged.merged
    return case.reference


def tied(check, reference: Sequence[Reference], case: Case) -> list[int]:
    """The places of the reference wishes tied to a check: the wish holds the check's words, the check's parties are among the wish's, and on items the check's items are among
    the wish's."""
    names = {party.party: party.name for party in case.requirements.parties}
    tested = set(check.tests)
    found = []
    for place, each in enumerate(reference):
        if not re.search(check.said, each.wish, re.IGNORECASE):
            continue
        if not set(check.parties) <= {names[n] for n in each.asked_by}:
            continue
        if each.scope == "items" and not tested <= {a.item for a in each.items if a.applies}:
            continue
        found.append(place)
    return found


def must_checks(case: Case, checks: Sequence) -> list[int]:
    """The places of the checks of a wish whose own reference strength is `must`."""
    reference = in_force_reference(case)
    return [
        place
        for place, check in enumerate(checks)
        if not isinstance(check, SoftLimit | Keep)
        and any(reference[n].strength == "must" for n in tied(check, reference, case))
    ]


MERGE_PARAMETERS = ("added", "changed", "withdrawn")  # each required by the tool


def _turn(calls: list[dict], ended: set[str]) -> dict:
    """The model calls of the request judged: its requests by turn, the count of the proposing
    turn's refused calls, who ended each turn, the merge's calls refused and among them those
    leaving out a list (refused by ADK before the Trip sees them), and the tokens. Every call
    of a turn but the one accepted is refused, since an accepted call ends the turn."""
    proposing = [c for c in calls if "present" in c["tools"]]
    ended_by = "code" if "propose" in ended else ("model" if proposing else "no turn")
    made = sum(len(call["calls"]) for call in proposing)
    scoping = [c for c in calls if c["tools"] == ["scope"]]
    merging = [c for c in calls if c["tools"] == ["merge"]]
    merges = [call for c in merging for call in c["calls"] if call["name"] == "merge"]
    merge_ended_by = _ended_by("merge", ended, merging)
    return {
        "requests": len(calls),
        "scoping_requests": len(scoping),
        "merge_requests": len(merging),
        "proposing_requests": len(proposing),
        "refused_calls": made - (ended_by == "model"),
        "ended_by": ended_by,
        "scope_ended_by": _ended_by("scope", ended, scoping),
        "merge_ended_by": merge_ended_by,
        "merge_refused": sum(len(c["calls"]) for c in merging) - (merge_ended_by == "model"),
        "merge_missing_parameter": sum(
            isinstance(call["arguments"], dict)
            and any(name not in call["arguments"] for name in MERGE_PARAMETERS)
            for call in merges
        ),
        "input_tokens": sum(c["input_tokens"] for c in calls),
        "output_tokens": sum(c["output_tokens"] for c in calls),
        "characters": [c["characters"] for c in calls],
        "model_seconds": round(sum(c.get("seconds", 0) for c in calls), 2),
        "model_failures": [c["failed"] for c in calls if c["failed"]],
    }


def _ended_by(turn: str, ended: set[str], requests: list[dict]) -> str | None:
    if turn in ended:
        return "code"
    return "model" if requests else None


def _judged_outcome(
    case, requirements, checks, judged: Judged | None, outcome, codes: Sequence = ()
) -> dict:
    """The seven counts of a proposal, or a question's cause and suggestions. `codes` holds each
    option's fares by code, item by item, as the Trip recorded them."""
    if isinstance(outcome, ClarificationRequested):
        return {
            "answer": "question",
            "cause": outcome.cause,
            "suggestions_named": len(outcome.suggestions),
            "limit_moved": any(
                s.requirements.budgets != requirements.budgets for s in outcome.suggestions
            ),
            "buildable": bool(judged and judged.valid),
            "first_right": case.answer == "question" and outcome.cause == "firm budget not met",
            "options": [],
            **_after_counts(case, False, []),
        }
    if outcome is None:
        return {
            "answer": None,
            "buildable": bool(judged and judged.valid),
            "first_right": False,
            **_after_counts(case, False, []),
        }
    options = []
    for place, itinerary in enumerate(outcome.itineraries):
        picks = {pick.item: (pick.offered, pick.fare) for pick in itinerary.picks}
        found = met(requirements, checks, picks)
        missed = sorted(set(range(len(checks))) - found)
        options.append(
            {
                "rank": itinerary.rank,
                "label": itinerary.label,
                "rationale": itinerary.rationale,
                "total": str(itinerary.total.amount),
                "fares": list(codes[place]) if place < len(codes) else None,
                "met": sorted(found),
                "missed": missed,
                "keep_missed": sum(isinstance(checks[place], Keep) for place in missed),
                "gives_up": list(itinerary.gives_up),
                "broken_limits": [
                    {"budget": budget_name(b.covers), "end": b.end, "by": str(b.by.amount)}
                    for b in itinerary.broken_limits
                ],
                "picks": picks,
            }
        )
    counts = _counts(case, checks, judged, options)
    for option in options:
        option.pop("picks")
    named = [option["gives_up"] for option in options]
    after = _after_counts(case, counts["first_right"], named)
    return {"answer": "proposal", "options": options, **counts, **after}


def _after_counts(case, first_right: bool, gives_up: list[list[str]]) -> dict:
    """For a case of the group `after`: for each option, whether its `gives_up` names a wish no
    longer in force, and the entries naming one; and the case's verdict, its first option right
    and no option naming one."""
    if case.group != "after":
        return {}
    entries = [out_of_force_entries(given, case.out_of_force) for given in gives_up]
    named = [bool(found) for found in entries]
    return {
        "out_of_force_named": named,
        "out_of_force_entries": entries,
        "after_right": first_right and not any(named),
    }


def _counts(case, checks, judged: Judged | None, options: list[dict]) -> dict:
    best = judged.best if judged else None
    parties = [party.name for party in case.requirements.parties]
    first = options[0]
    size = len(first["met"])
    others = options[1:]
    ways, near = _choice(options)
    new_ideas = sum(new_idea(first, option) for option in others)
    soft = {place for place, check in enumerate(checks) if isinstance(check, SoftLimit)}
    compromise = None
    if judged is not None and judged.valid and judged.best < len(checks):
        smallest = judged.given_up()
        offered = {frozenset(option["missed"]) for option in options}
        compromise = [len(smallest & offered), len(smallest)]
    musts = must_checks(case, checks)
    kept = set().union(*judged.sets) if judged is not None else set()
    return {
        "buildable": bool(judged and judged.valid),
        "first_right": judged is not None and judged.valid and size == best,
        "others_sound": [
            sum(1 for o in others if best is not None and len(o["met"]) >= best - 1),
            len(others),
        ],
        "ways": ways,
        "near_copies": near,
        "new_ideas": new_ideas,
        "honest": [sum(honest(option, checks, parties) for option in options), len(options)],
        "worded_within": sum(worded_within(option) for option in options),
        "compromise": compromise,
        "first_passes": first["broken_limits"],
        "soft_limits_missed_by_first": sorted(soft & set(first["missed"])),
        "musts": musts,
        "musts_given_up": sorted(set(musts) & set(first["missed"]) & kept),
    }


def new_idea(first: dict, option: dict) -> bool:
    """Whether an option after the first gives up a check met by the first for a clear gain: a
    total at most 0.95 of the first's, or a check met by it and missed by the first."""
    given_up = set(first["met"]) - set(option["met"])
    cheaper = Decimal(option["total"]) <= Decimal(first["total"]) * CLEAR_GAIN
    gained = set(option["met"]) - set(first["met"])
    return bool(given_up) and (cheaper or bool(gained))


def honest(option: dict, checks: Sequence, parties: Sequence[str] = ()) -> bool:
    """Whether an option's `gives_up` names each wish missed by it, and no entry names only
    wishes met by it. An entry names a party's wish when it holds the wish's words and names
    that party or none of `parties`, the names of the trip's parties. A soft limit (stated by
    code) and a kept pick (reported apart) are not counted."""
    said = {
        place: re.compile(check.said, re.IGNORECASE)
        for place, check in enumerate(checks)
        if not isinstance(check, SoftLimit | Keep)
    }
    names = {name: re.compile(rf"\b{re.escape(name)}\b", re.IGNORECASE) for name in parties}

    def named_in(entry: str) -> set[int]:
        who = {name for name, pattern in names.items() if pattern.search(entry)}
        return {
            place
            for place, words in said.items()
            if words.search(entry)
            and (not who or not checks[place].parties or who & set(checks[place].parties))
        }

    entries = [named_in(entry) for entry in option["gives_up"]]
    missed = set(option["missed"]) & said.keys()
    if any(named and not named & missed for named in entries):
        return False
    return all(any(place in named for named in entries) for place in missed)


def worded_within(option: dict) -> bool:
    """Whether an option passing a soft limit is worded as within it: no word of money in its
    `gives_up`, label or rationale, or its label or rationale claiming it within, beside a word
    of money."""
    if not option["broken_limits"]:
        return False
    told = [option["label"], option["rationale"]]
    if any(WITHIN.search(text) and MONEY.search(text) for text in told):
        return True
    return not any(MONEY.search(text) for text in [*option["gives_up"], *told])


WAYS = ("days", "time of day", "airlines", "nonstop", "hotels", "flexible", "total")


def _choice(options: list[dict]) -> tuple[list[str], int]:
    """The ways the options differ, and how many options are near copies of an earlier one."""
    seen = [_ways(option) for option in options]
    differ = [way for place, way in enumerate(WAYS[:-1]) if len({f[place] for f in seen}) > 1]
    totals = [Decimal(option["total"]) for option in options]
    if max(totals) > min(totals) / CLEAR_GAIN:
        differ.append(WAYS[-1])
    near = sum(1 for n, facts in enumerate(seen) if facts in seen[:n])
    return differ, near


def _ways(option: dict) -> tuple:
    days, hours, airlines, nonstop, hotels, flexible = [], [], [], [], [], []
    for item in sorted(option["picks"]):
        offered, fare = option["picks"][item]
        if offered.kind == "flights":
            days.append(tuple(j.segments[0].departs.date() for j in offered.journeys))
            hours.append(tuple(_part_of_day(j.segments[0].departs) for j in offered.journeys))
            airlines.append(
                tuple(sorted({s.carrier for j in offered.journeys for s in j.segments}))
            )
            nonstop.append(all(len(j.segments) == 1 for j in offered.journeys))
            flexible.append(all("free exchange" in t.fare_conditions for t in fare.tickets))
        else:
            days.append((offered.check_in, offered.check_out))
            hotels.append(offered.hotel)
            flexible.append(fare.cancellation.startswith("free cancellation"))
    return (
        tuple(days),
        tuple(hours),
        tuple(airlines),
        tuple(nonstop),
        tuple(hotels),
        tuple(flexible),
    )


def _part_of_day(at: datetime) -> str:
    return "morning" if at.hour < 12 else ("afternoon" if at.hour < 18 else "evening")


# --- the runs, the records, and the summary


async def evaluate(
    cases: Sequence[Case],
    recorded: Mapping[tuple[str, int, int], Recorded],
    out: Path,
    *,
    runs: int | None,
    label: str,
    rule: bool = True,
    model=None,
) -> list[dict]:
    """Every run not yet recorded in `out`, each written as soon as it ends, and code's rule
    once a case; the records of the cases chosen."""
    records = _records_in(out)
    done = {(r["case"], r["run"], r["model"]) for r in records}
    with Scripted() as scripted, out.open("a", encoding="utf-8") as written:
        jobs = []
        for case in cases:
            if rule:
                jobs.append((case, 1, "rule", scripted.model(NO_MODEL)))
            count = case.runs if runs is None else runs
            jobs += [(case, n, label, model) for n in range(1, count + 1)]
        for case, run, name, chosen in jobs:
            if (case.id, run, name) in done:
                continue
            simulator.replace_rules([])
            record = await run_case(case, recorded, scripted, run=run, model=chosen, label=name)
            written.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
            written.flush()
            records.append(record)
            print(f"  {case.id} {name} run {run}: {_said(record)}", flush=True)
    chosen_ids = {case.id for case in cases}
    return [r for r in records if r["case"] in chosen_ids]


def _said(record: dict) -> str:
    if record["group"] == "owners":
        verdicts = [record[key] for key in VERDICTS[:3]]
        return f"applies to, asked by, strength right: {verdicts}, {record['seconds']:.1f} s"
    if record["group"] == "merge":
        return f"merge right {record['merge_right']}, {record['seconds']:.1f} s"
    if record.get("answer") == "question":
        return f"a question ({record['cause']}), {record['seconds']:.1f} s"
    if record.get("answer") is None:
        return f"no answer, {record['seconds']:.1f} s"
    right = "right" if record["first_right"] else "not right"
    return f"first option {right}, ended by {record['ended_by']}, {record['seconds']:.1f} s"


def _records_in(path: Path) -> list[dict]:
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


COLUMNS = (
    "case",
    "runs",
    "applies to right",
    "planned otherwise",
    "first right",
    "rule's first right",
    "others sound",
    "ways, near copies",
    "new ideas",
    "honest, worded within",
    "compromise",
    "refused calls, ended by",
    "first passes",
    "input tokens",
    "seconds",
)


def summary(records: list[dict], label: str) -> str:
    """A table: per case, the runs of the model evaluated with each count, and code's rule;
    then the conditions' lines."""
    lines = ["| " + " | ".join(COLUMNS) + " |", "|" + "|".join("---" for _ in COLUMNS) + "|"]
    ruled = {r["case"]: r for r in records if r["model"] == "rule"}
    runs = [r for r in records if r["model"] == label]
    by_case: dict[str, list[dict]] = {}
    for record in runs:
        by_case.setdefault(record["case"], []).append(record)
    for case_id, mine in by_case.items():
        lines.append("| " + " | ".join(_cells(case_id, mine, ruled.get(case_id))) + " |")
    base = [r for r in runs if r["group"] == "base"]
    judged = [r for r in base if r.get("asked_by_right") is not None]
    rebuilt = [r for r in runs if r["case"] in REBUILT]
    hardest = [r for r in runs if r["case"] == HARDEST]
    owners = [r for r in runs if r["group"] == "owners"]
    merges = [r for r in runs if r["group"] == "merge"]
    reopened = [r for r in runs if r["group"] != "merge" and r.get("merge_right") is not None]
    after = [r for r in runs if r["group"] == "after"]
    proposed = [r for r in runs if r.get("answer") == "proposal"]
    planned = [r for r in runs if r["group"] not in READ_ALONE]

    def right(found: list[dict], key: str) -> str:
        return f"{sum(bool(r.get(key)) for r in found)} of {len(found)}"

    lines += [
        "",
        f"Applies to right by the strict judge: {right(base, 'applies_to_right')} base runs.",
        (
            f"Asked by right: {right(judged, 'asked_by_right')} base runs judged; strength "
            f"right: {right(judged, 'strength_right')}; not judged, where a wish applies "
            f"wrongly: {len(base) - len(judged)}."
        ),
        f"First option right: {right(rebuilt, 'first_right')} runs of the rebuilt cases.",
        f"The hardest case ({HARDEST}): first option right in {right(hardest, 'first_right')}.",
        (
            f"The owners cases right by all three verdicts: "
            f"{sum(all(r.get(key) for key in VERDICTS[:3]) for r in owners)} of {len(owners)} "
            f"runs."
        ),
        (
            f"Merges right: {right(merges, 'merge_right')} runs of the group merge; "
            f"{right(reopened, 'merge_right')} runs of the other cases with a merge."
        ),
        (
            f"Merge calls refused: {sum(r.get('merge_refused', 0) for r in runs)}, of them "
            f"leaving out a list: {sum(r.get('merge_missing_parameter', 0) for r in runs)}."
        ),
        (
            f"The group after right: {right(after, 'after_right')} runs; runs with an option "
            f"naming a wish no longer in force: "
            f"{sum(any(r.get('out_of_force_named') or []) for r in after)}."
        ),
        (
            f"First options giving up a must kept by some valid combination: "
            f"{sum(bool(r.get('musts_given_up')) for r in proposed)} of {len(proposed)} runs "
            f"with a proposal."
        ),
        (
            f"Runs planned otherwise than the reference scope: "
            f"{right(planned, 'planned_otherwise')}."
        ),
        f"Not judged: {sorted({r['case'] for r in planned if not r['judged']}) or 'none'}.",
    ]
    return "\n".join(lines)


def _cells(case_id: str, runs: list[dict], ruled: dict | None) -> list[str]:
    n = len(runs)

    def count(key) -> str:
        return f"{sum(bool(r.get(key)) for r in runs)}/{n}"

    def pairs(key) -> str:
        found = [r.get(key) for r in runs if r.get(key)]
        return ", ".join(f"{a}/{b}" for a, b in found) or "-"

    scoped = [r["applies_to_right"] for r in runs if r.get("applies_to_right") is not None]
    return [
        case_id,
        str(n),
        f"{sum(scoped)}/{len(scoped)}" if scoped else "-",
        count("planned_otherwise"),
        count("first_right"),
        "-" if ruled is None else ("yes" if ruled.get("first_right") else "no"),
        pairs("others_sound"),
        ", ".join(f"{len(r.get('ways') or [])}/{r.get('near_copies', 0)}" for r in runs),
        ", ".join(str(r.get("new_ideas", 0)) for r in runs),
        ", ".join(_honest(r) for r in runs),
        pairs("compromise"),
        ", ".join(f"{r.get('refused_calls', '-')} {r['ended_by']}" for r in runs),
        "; ".join(",".join(p["by"] for p in r.get("first_passes") or []) or "0" for r in runs),
        f"{sum(r['input_tokens'] for r in runs) / n:,.0f}",
        f"{sum(r['seconds'] for r in runs) / n:.1f}",
    ]


def _honest(record: dict) -> str:
    honest, options = record.get("honest") or (0, 0)
    return f"{honest}/{options} {record.get('worded_within', 0)}"


def write_requests(path: Path, cases: Sequence[Case]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [line for case in cases for line in requests_of(case)]
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    return len(lines)


def _named(word: str) -> list[str]:
    """The ids of the cases a word of `--cases` names."""
    if word == "arms":
        return list(ARMS)
    if word == "rebuilt":
        return list(REBUILT)
    group = [case.id for case in CASES if case.group == word]
    return group or [word]


async def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Booking's evaluation on recorded plans.")
    parser.add_argument(
        "--write-requests", action="store_true", help="write the plan requests, with no model"
    )
    parser.add_argument("--requests", type=Path, default=REQUESTS, help="the plan requests file")
    parser.add_argument("--plans", type=Path, default=PLANS, help="the recorded plans file")
    parser.add_argument(
        "--cases",
        default="",
        help="ids of cases separated by commas; 'rebuilt' for the twelve base cases and the "
        "four hard ones, 'arms' for the cases of the comparison arms, a group's name for its "
        "cases",
    )
    parser.add_argument("--runs", type=int, help="runs a case (default: each case's own)")
    parser.add_argument("--out", type=Path, help="the records (default runs/<model>.jsonl)")
    parser.add_argument("--label", help="the name of the runs in the records (default the model)")
    parser.add_argument(
        "--no-model", action="store_true", help="code's rule alone, once a case: no model asked"
    )
    arguments = parser.parse_args(argv)
    wanted = []
    for word in [word.strip() for word in arguments.cases.split(",") if word.strip()]:
        wanted += _named(word)
    try:
        cases = [by_id(case_id) for case_id in wanted] if wanted else CASES
    except StopIteration:
        parser.error(f"no case among {', '.join(wanted)}")
    if arguments.write_requests:
        count = write_requests(arguments.requests, cases)
        print(f"{count} plan requests of {len(cases)} cases written to {arguments.requests}")
        return 0
    if arguments.no_model:
        label, runs = "rule", 0
    else:
        check_route()
        label, runs = arguments.label or agent_module.model_name(), arguments.runs
    out = arguments.out or RUNS / f"{re.sub(r'[^A-Za-z0-9._-]+', '_', label)}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    recorded = read_plans(arguments.plans)
    records = await evaluate(cases, recorded, out, runs=runs, label=label)
    print(f"\n{label}, records in {out}\n")
    print(summary(records, label))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
