"""Booking's evaluation: the Booking agent's scoping turn and proposing turn on a model, judged
by code on plans made once by the real Planner.

Each case of `coordinator_cases.py` is a trip with the parties' words and the wishes written
as checks. The evaluation has three steps, each run in its component's own image:

1. `--write-requests` writes the plan requests of every case, with no model: the trip opened
   on the case's requirements and scoped by its reference scope, as the Trip makes its plan
   requests; for a reopened trip also the requests of the change judged (the items whose
   request changes, or every item where the offers approved lapsed).
2. The Planner's `evals/plan_requests.py` answers them once, on the simulators and a model,
   and writes the plans with the model's recorded answers.
3. The evaluation runs each case through the agent as `app.py` attaches it, with the
   activator and the ADK adapter on the in-memory broker and stores, and the model named by
   `BOOKING_MODEL` or `LLM_MODEL`. A real `booking.TripRequested` opens the trip; every plan
   request is answered with the case's recorded plan for its item, whatever the scope written
   by the model, so a run scoping otherwise is judged on the same plans (and counted). Offers
   are valid for 30 minutes, so the Trip's clock is set to the plans' own time, and
   each plan's offers are moved to the time it is handed over; no run takes the lapse path
   but those of the cases about a lapse.

A reopened trip is approved first, and changed or rejected as its case says, by the agent on
the scripted model (`scripted_llm_sim`, in this process): its turns read the reference scope
and present the earlier choice, found in the first plans by facts. Then the agent on the model
evaluated takes the request judged, and its turns are measured.

What a run records: the scope by the strict judge (the base cases), and for the proposal the
seven counts, all by code, on the sets of checks found by the judge (`judge.py`):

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
option passes each soft limit, and for each proposing turn its requests, tokens, and seconds.
Each option holds its fares by code, item by item, as the Trip recorded them, so a later
change of the checks or the counts can be applied to the records with no new run.
A case beyond the judge's limits is reported as not judged, and its first option is not
counted right.

Run inside the Booking agent's image, from its folder:

    python evals/coordinator_eval.py --write-requests
    python evals/coordinator_eval.py
    python evals/coordinator_eval.py --cases base-1,hard-22 --runs 1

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
from collections.abc import Iterator, Mapping, Sequence
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Self

import uvicorn
from agentic_eda import connect, eda
from agentic_eda.activator import Activator
from agentic_eda.activator.adapters.adk import AdkAdapter
from agentic_eda.envelope import ContextAttributes
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.memory_journal import InMemoryJournal
from agentic_eda.memory_state_view import InMemoryStateView
from agentic_eda.publishing import publish_fact
from booking_agent import agent as agent_module
from booking_agent import trip as trip_module
from booking_agent.agent import PROPOSING_CALLS, SCOPING_CALLS, build_agent, check_route
from booking_agent.pricing import fare_code, offer_ids
from booking_agent.requirements import budget_name
from booking_agent.trip import Plan, Trip
from coordinator_cases import (
    ARMS,
    CASES,
    HARDEST,
    REBUILT,
    Case,
    Change,
    Context,
    Keep,
    by_id,
    find,
)
from google.adk.models.lite_llm import LiteLlm, LiteLLMClient
from judge import Judged, NotJudged, SoftLimit, judge, met
from scripted_llm_sim import app as simulator
from travel_agency.events.booking import (
    ClarificationRequested,
    ItineraryApproved,
    OptionSelectionRequested,
    ProposalReady,
    ProposalRejected,
    ProposalRejectionRequested,
    TripActionRefused,
    TripChanged,
    TripChangeRequested,
    TripCreated,
    TripRequested,
    TripRequestRejected,
)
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


def requests_of(case: Case) -> list[dict]:
    """The plan requests of a case: those of its first planning (revision 1), and for a
    reopened trip those of the change judged (revision 2)."""
    first = _opened(case.requirements, case.reference)
    lines = [{"case": case.id, "revision": 1, "request": r} for r in first.values()]
    judged = case.reopened.judged if case.reopened else None
    if isinstance(judged, Change):
        scope = judged.scope or case.reference
        second = _opened(judged.requirements, scope)
        for item, request in second.items():
            asked = first.get(item)
            if case.reopened.lapsed or asked is None or _asking(asked) != _asking(request):
                lines.append({"case": case.id, "revision": 2, "request": request})
    return lines


def _opened(requirements, reference) -> dict[int, dict]:
    """The plan requests of a trip opened on the requirements and scoped by the reference."""
    trip = Trip(trip_id=1)
    request = _requested(requirements).model_copy(update={"attributes_": _STATED})
    refused = getattr(trip.open(request), "reason", None)
    if refused is not None:
        raise ValueError(f"the case's requirements are refused: {refused}")
    if trip.scoping_due:  # the scoping turn, answered by the reference scope
        trip.scope(list(reference))
    made = trip.request_planning()
    return {r.item: r.model_dump(mode="json", exclude={"attributes_"}) for r in made}


# The attributes of a request opened with no broker: any time before the trips.
_STATED = ContextAttributes(
    id="evaluation", type="booking.TripRequested", source="Evaluation", time=datetime.now(UTC)
)


def _asking(request: dict) -> tuple:
    return tuple(json.dumps(request[k], sort_keys=True) for k in _ASKED)


_ASKED = ("wanted", "adults", "children", "price", "preferences")


def _requested(requirements) -> TripRequested:
    return TripRequested(
        **requirements.model_dump(),
        conversation_id="evaluation",
        customer_id=CUSTOMER,
    )


# --- the recorded plans


@dataclass(frozen=True)
class Recorded:
    """A recorded plan: the Planner's answer, and when it was made."""

    plan: PlanProposed
    made_at: datetime


def read_plans(path: Path) -> dict[tuple[str, int, int], Recorded]:
    """The recorded plans, by case, revision and item."""
    found = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        found[(record["case"], record["revision"], record["item"])] = Recorded(
            PlanProposed.model_validate(record["plan"]), datetime.fromisoformat(record["made_at"])
        )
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
PROPOSING = "You choose the trip options"


def _scope_rule(reference) -> dict:
    wishes = [wish.model_dump() for wish in reference]
    return _answers({"name": "scope", "arguments": {"wishes": wishes}}, contains=SCOPING)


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
    """The in-memory ports of one run: a broker for each agent in turn, one journal."""

    clock: datetime
    journal: InMemoryJournal = field(
        default_factory=lambda: InMemoryJournal(SOURCE, "trips", created_table="plans")
    )
    broker: InMemoryBroker = field(default_factory=InMemoryBroker)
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
        return Trip.model_validate(state)


@contextmanager
def _ports(system: _System) -> Iterator[None]:
    """The connections of `app.py`, opened on the run's in-memory ports, and the Trip's clock."""

    @asynccontextmanager
    async def event_broker(client_name, start="now"):
        yield system.broker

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
    return Activator(
        agent,
        consumes=eda.consumes(
            TripRequested,
            TripChangeRequested,
            OptionSelectionRequested,
            ProposalRejectionRequested,
            PlanProposed,
        ),
        produces=eda.produces(
            TripCreated,
            TripRequestRejected,
            TripChanged,
            TripActionRefused,
            PlanRequested,
            ProposalReady,
            ClarificationRequested,
            ProposalRejected,
            ItineraryApproved,
            eda.Nothing,
        ),
        state=eda.state(Trip, key="trip_id", created_by=[TripRequested]),
        created=eda.created(Plan, table="plans"),
        source=SOURCE,
        adapter=AdkAdapter(max_llm_calls=SCOPING_CALLS + PROPOSING_CALLS),
    )


@dataclass
class _Planning:
    """The case's plans as handed over: the first plans, then those of the change judged."""

    case: Case
    recorded: Mapping[tuple[str, int, int], Recorded]
    revision: int = 1
    gone: dict[int, tuple] = field(default_factory=dict)
    handed: dict[int, list] = field(default_factory=dict)  # the alternatives in force, by item
    answered: set[str] = field(default_factory=set)
    asked: list[PlanRequested] = field(default_factory=list)

    def plan(self, item: int, at: datetime) -> list:
        found = self.recorded.get((self.case.id, self.revision, item))
        if found is None:
            found = self.recorded[(self.case.id, 1, item)]
        alternatives = _moved(found, at)
        if item in self.gone:
            alternatives = _without(alternatives, self.gone[item])
        return alternatives

    async def answer(self, system: _System) -> list[str]:
        """Every plan request published and not answered, answered in turn: the ids sent."""
        sent = []
        while True:
            waiting = [
                PlanRequested.model_validate(e.data)
                for e in system.broker.published
                if e.type == "planning.PlanRequested"
                and PlanRequested.model_validate(e.data).request_id not in self.answered
            ]
            if not waiting:
                return sent
            request = waiting[0]
            self.answered.add(request.request_id)
            self.asked.append(request)
            alternatives = self.plan(request.item, system.clock)
            self.handed[request.item] = alternatives
            answer = PlanProposed(
                trip_id=request.trip_id,
                item=request.item,
                request_id=request.request_id,
                alternatives=alternatives,
                unavailable_reason=None if alternatives else "nothing was found",
            )
            sent.append(await system.send(answer, system.clock))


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
    started = min(made)
    system = _System(clock=started)
    planning = _Planning(case, recorded)
    calls = Calls()
    by_code: list[bool] = []
    original = Trip.propose_unanswered

    def unanswered(self):
        by_code.append(True)
        return original(self)

    reopened = case.reopened
    earlier: dict[int, tuple] = {}
    setup_by_code = None
    seconds = time.perf_counter()
    Trip.propose_unanswered = unanswered
    try:
        with _ports(system), calls.recording():
            if reopened is None:
                judged_ids = await _opened_trip(system, planning, model, case.requirements)
            else:
                earlier = await _set_up(system, planning, scripted, case)
                setup_by_code = bool(by_code)
                by_code.clear()
                judged_ids = await _judged(system, planning, model, case, earlier)
            trip = await system.trip()
    finally:
        Trip.propose_unanswered = original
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
        ended_by_code=bool(by_code),
        setup_by_code=setup_by_code,
        seconds=seconds,
        failed=[repr(error) for _, error in system.broker.failed],
    )


async def _opened_trip(system, planning, model, requirements) -> list[str]:
    """The trip requested and planned, all on the model evaluated: the ids sent."""
    async with _activator(system, model).running():
        ids = [await system.send(_requested(requirements), system.clock)]
        ids += await planning.answer(system)
    return ids


async def _set_up(system, planning, scripted, case) -> dict[int, tuple]:
    """The steps before the turn judged, on the scripted model: the trip requested, planned,
    proposed with its earlier choice and approved, then changed or rejected as the case says.
    The earlier choice, by item, as what was offered and the fare."""
    reopened = case.reopened
    simulator.add_rules([simulator.Rule.model_validate(_scope_rule(case.reference))])
    first = {}
    for (case_id, revision, item), found in planning.recorded.items():
        if case_id == case.id and revision == 1:
            first[item] = found.plan.alternatives
    places = {item: find(first[item], finder) for item, finder in reopened.earlier.items()}
    codes = [fare_code(item, a, f) for item, (a, f) in sorted(places.items())]
    earlier = {
        item: (first[item][a].offered, first[item][a].fares[f]) for item, (a, f) in places.items()
    }
    simulator.add_rules([simulator.Rule.model_validate(r) for r in _present_rules(codes)])
    async with _activator(system, scripted.model(SETUP), cap=SETUP_CAP).running():
        await system.send(_requested(case.requirements), system.clock)
        await planning.answer(system)
        await system.send(_selected(1), system.clock)
        for step in reopened.before:
            proposals = len((await system.trip()).proposals)
            if isinstance(step, Change):
                if step.scope:
                    rule = _scope_rule(step.scope)
                    simulator.add_rules([simulator.Rule.model_validate(rule)])
                rules = _present_rules(codes)
                simulator.add_rules([simulator.Rule.model_validate(r) for r in rules])
                await system.send(await _changed(system, step), system.clock)
                await planning.answer(system)
            else:
                simulator.add_rules([simulator.Rule.model_validate(_ask_rule())])
                await system.send(_rejected(proposals, step.reason), system.clock)
    return earlier


async def _judged(system, planning, model, case, earlier) -> list[str]:
    """The request judged, on the model evaluated, on a broker of its own: the ids sent."""
    reopened = case.reopened
    system.broker = InMemoryBroker()
    system.clock += LAPSED if reopened.lapsed else LATER
    planning.revision = 2
    planning.gone = {item: offer_ids(earlier[item][1]) for item in reopened.gone}
    async with _activator(system, model).running():
        trip = await system.trip()
        if isinstance(reopened.judged, Change):
            ids = [await system.send(await _changed(system, reopened.judged), system.clock)]
        else:
            proposal = len(trip.proposals)
            ids = [await system.send(_rejected(proposal, reopened.judged.reason), system.clock)]
        ids += await planning.answer(system)
    return ids


def _selected(proposal: int) -> OptionSelectionRequested:
    return OptionSelectionRequested(trip_id=1, customer_id=CUSTOMER, proposal=proposal, rank=1)


def _rejected(proposal: int, reason: str) -> ProposalRejectionRequested:
    return ProposalRejectionRequested(
        trip_id=1, customer_id=CUSTOMER, proposal=proposal, reason=reason
    )


async def _changed(system: _System, change: Change) -> TripChangeRequested:
    trip = await system.trip()
    return TripChangeRequested(
        trip_id=1,
        customer_id=CUSTOMER,
        requirements=change.requirements,
        requirements_revision=trip.requirements_revision,
        reason=change.reason,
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
    ended_by_code: bool,
    setup_by_code: bool | None,
    seconds: float,
    failed: list[str],
) -> dict:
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
    record = {
        "case": case.id,
        "group": case.group,
        "run": run,
        "model": label,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "revision": planning.revision,
        "checks": [check.name for check in checks],
        "judged": judged is not None,
        "not_judged": note,
        "earlier": {item: _described(*pick) for item, pick in sorted(earlier.items())},
        "best": judged.best if judged else None,
        "largest": [sorted(s) for s in judged.sets] if judged else None,
        **_scope(case, trip, planning),
        **_turn(calls, ended_by_code),
        "setup_ended_by": None if setup_by_code is None else ("code" if setup_by_code else "model"),
        "seconds": round(seconds, 2),
        "failures": failed,
    }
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


def _scope(case: Case, trip: Trip, planning: _Planning) -> dict:
    """The scope written in the turn judged, by the strict judge where the case has one, and
    whether the run planned otherwise than the reference scope."""
    revision = trip.revisions[0] if case.reopened is None else trip.revision
    wishes = [{"scope": w.scope, "items": list(w.items), "wish": w.text} for w in revision.wishes]
    right = scope_right(case, wishes)
    reference = {}
    for line in requests_of(case):
        reference.setdefault(line["request"]["item"], []).append(line["request"]["preferences"])
    otherwise = any(
        request.preferences not in reference.get(request.item, []) for request in planning.asked
    )
    return {"scope": wishes, "scope_right": right, "planned_otherwise": otherwise}


def scope_right(case: Case, wishes: list[dict]) -> bool | None:
    """The strict judge's reading of a scope written, for a case with one."""
    if case.expected is None:
        return None
    sets = [set(w["items"]) for w in wishes if w["scope"] == "items"]
    right = case.expected.right(sets, sum(w["scope"] == "trip" for w in wishes))
    return right


def _turn(calls: list[dict], ended_by_code: bool) -> dict:
    """The model calls of the request judged: its requests by turn, the count of the proposing
    turn's refused calls, and the tokens. Every call of the turn but the one accepted is
    refused, since an accepted call ends the turn."""
    proposing = [c for c in calls if "present" in c["tools"]]
    ended_by = "code" if ended_by_code else ("model" if proposing else "no turn")
    made = sum(len(call["calls"]) for call in proposing)
    return {
        "requests": len(calls),
        "scoping_requests": sum(c["tools"] == ["scope"] for c in calls),
        "proposing_requests": len(proposing),
        "refused_calls": made - (ended_by == "model"),
        "ended_by": ended_by,
        "input_tokens": sum(c["input_tokens"] for c in calls),
        "output_tokens": sum(c["output_tokens"] for c in calls),
        "characters": [c["characters"] for c in calls],
        "model_seconds": round(sum(c.get("seconds", 0) for c in calls), 2),
        "model_failures": [c["failed"] for c in calls if c["failed"]],
    }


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
        }
    if outcome is None:
        return {"answer": None, "buildable": bool(judged and judged.valid), "first_right": False}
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
    return {"answer": "proposal", "options": options, **counts}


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
    "scope right",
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
    rebuilt = [r for r in runs if r["case"] in REBUILT]
    hardest = [r for r in runs if r["case"] == HARDEST]
    lines += [
        "",
        (
            f"Scope right by the strict judge: {sum(bool(r['scope_right']) for r in base)} of "
            f"{len(base)} base runs."
        ),
        (
            f"First option right: {sum(r['first_right'] for r in rebuilt)} of {len(rebuilt)} "
            f"runs of the rebuilt cases."
        ),
        (
            f"The hardest case ({HARDEST}): first option right in "
            f"{sum(r['first_right'] for r in hardest)} of {len(hardest)}."
        ),
        (
            f"Runs planned otherwise than the reference scope: "
            f"{sum(r['planned_otherwise'] for r in runs)} of {len(runs)}."
        ),
        f"Not judged: {sorted({r['case'] for r in runs if not r['judged']}) or 'none'}.",
    ]
    return "\n".join(lines)


def _cells(case_id: str, runs: list[dict], ruled: dict | None) -> list[str]:
    n = len(runs)

    def count(key) -> str:
        return f"{sum(bool(r.get(key)) for r in runs)}/{n}"

    def pairs(key) -> str:
        found = [r.get(key) for r in runs if r.get(key)]
        return ", ".join(f"{a}/{b}" for a, b in found) or "-"

    scoped = [r["scope_right"] for r in runs if r["scope_right"] is not None]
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
        "four hard ones, 'arms' for the cases of the comparison arms",
    )
    parser.add_argument("--runs", type=int, help="runs a case (default: each case's own)")
    parser.add_argument("--out", type=Path, help="the records (default runs/<model>.jsonl)")
    parser.add_argument("--label", help="the name of the runs in the records (default the model)")
    parser.add_argument(
        "--no-model", action="store_true", help="code's rule alone, once a case: no model asked"
    )
    arguments = parser.parse_args(argv)
    wanted = [word.strip() for word in arguments.cases.split(",") if word.strip()]
    if wanted == ["arms"]:
        wanted = ARMS
    elif wanted == ["rebuilt"]:
        wanted = REBUILT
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
