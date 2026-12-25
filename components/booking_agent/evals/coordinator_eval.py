"""Booking's evaluation: the Booking agent's turns on a model, judged by code, with a model judge
reading words where code cannot: the reading of the parties' words, the merge of new words into
the wishes in force, and the proposal, on plans made once by the real Planner.

Each case of `coordinator_cases.py` is a trip with the parties' words, its reference reading,
and the wishes written as checks. The evaluation has three steps, each run in its component's
own image:

1. `--write-requests` writes the plan requests of the cases, with no model: the trip opened on
   the case's requirements and read by its reference, as the Trip makes its plan requests; for
   a change judged also the requests changed by it (every item's, where the offers approved
   lapsed), the change made on the Trip by code's steps and a merge answered by the reference
   list merged. The groups `owners` and `merge` are judged on the reading or the merge alone,
   so they ask for no plan. The cases of the group `kept`, but one, ask for what another case
   asked, and the case of the group `across` for that and a wish judged across the trip, by
   which no item is searched: they read its plans (`Case.plans_of`), so none is written for them.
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
rejected as its case says, a budget stated by its distance under that choice given its amount
there, and the customer's sentence with it (`budget_lowered` in the record), and a budget
passed by that choice given its amount before the trip is opened (`budget_passed`); a trip of the
group `after` is proposed; a trip of the group `merge` is only opened. Then the agent on the
model evaluated takes the request judged, and its turns are measured. A run of the groups
`owners` and `merge` stops when the plan requests are sent.

What a run records (part G of the plan says what right means):

- for a first reading, three verdicts: applies to, by the strict judge where the case has one;
  asked by (every wish written lies inside one reference wish, its parties among that wish's
  and its items among that wish's, each taken by one of its parties, and its words stating the
  reference wish's ask where the reference marks that words decide, and every reference wish is
  covered, each asking party on each of its items); and strength (every reference wish is covered by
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
   wish one check, each soft limit one check; a firm limit is validity). On a trip approved
   earlier and changed since (the groups `reopened`, `lapsed` and `kept`), it is right in
   another way: it meets as many checks of the wishes and the soft limits as any valid
   combination, a pick kept being no wish, a wish known when a pick failing it was approved
   and not raised since being no fault of a combination keeping that pick, and a soft limit
   passed by the option approved and unchanged since being no fault of any; among the
   combinations doing so it keeps the most of the earlier choice as approved, each journey of a
   ticket and each stay counted alone; among those, where the parties changed the dates or the
   rooms since (`dates_or_rooms_changed`), the most journeys and stays on whatever days and with
   whatever rooms; and among those, the terms of the most items (`judge.closest`). Its measure
   and the best stand in the record (`first_closeness`, `closest`);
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
   of money in their `gives_up`, label or rationale, or a claim of being within beside one.
   Both are readings of words, made where the agent declares `gives_up` as words. Where it
   declares entries (a wish in force and the parties failed), the honesty is read from those
   fields and from the items failing each check (`honesty`), and nothing is read of the wording
   within a limit;
7. the choice of compromise: where no trip meets every check, how many of the smallest sets
   of checks given up by a valid trip the proposal offers, each as an option giving up exactly
   that set.

Beside them: the result of code's rule with no model on the same plans (a run whose every
model call fails, so that the agent answers by its rule), the amount by which each first
option passes each soft limit, for each turn its requests, tokens and seconds, and for the
merge its calls refused, among them those leaving out a list, which ADK refuses before the
Trip sees them. Each option holds its fares by code, item by item, as the Trip recorded them,
and a merge holds the lists before and after it, so a later change of the checks or the counts
can be applied to the records with no new run. A record names the shape of its options'
`gives_up` (`options_shape`, `words` or `entries`, `words` where it names none), each option
holds the items failing each check missed by it (`missed_on`) and its own honesty as an outcome
(`honest_outcome`), and a record of entries counts the entries refused by `present`, by kind
(`entries_refused`). A case beyond the judge's limits is reported as not judged, and its first
option is not counted right.

Each count of a record is an `Outcome` (`judged.py`): right, wrong, not judged, awaiting a
reading, or unsettled, each record naming the shape of its counts (`counts_shape`). A record of
the earlier shape, its counts true, false and null, is read through one loader (`loaded`), and
every line of the summary reads a count through `is_right` and `is_judged` alone, so a count
awaiting or unsettled stands in no line as right, and is listed by case and run. Whether a
wish's words state a reference wish's ask is read by code where they are that wish's own words,
and by the model judge elsewhere (`gate_support.model_judge`, its rubric `same_ask`): a count
resting on it is awaiting until `--verdicts` joins the judge's answer, and so is the honesty of
an option with an entry on a wish read by such words.

Before any request the runner refuses a run on a model naming neither the commit measured
(`--commit`) nor that it is a development run (`--development`), or setting a fallback model;
a prompt or a tool no longer the frozen one (`PROMPTS_SHA256`, `TOOLS_SHA256`); a trip approved
on a ticket of several journeys failing a wish settled by the approval
(`assert_approvals_judged`); and a file of records of no stamp, or of another commit, kind of
run, prompts, tools, plans file (`plans_sha256`, the sha256 of its bytes) or
`BOOKING_PROPOSING_CAP`. Each record is stamped with them. With `--cap`, the runner sums the
cost of the runs recorded in the file and in each file of `--spent-in`, each request at the
price of its own model (`PRICES`; a request failed at its cost at the limit), and stops before
a run of the model when that sum and one run at the limit would pass the cap; a model standing
in no row of `PRICES` is refused. A request answered with no usage stops the run, its record
written. The thresholds (`LIMITS`) are read on a counted run of every case, each case its own
number of runs; any other run states them, not read. `--unstamped` reads files of records made
before the stamp, not counted, and runs nothing; `--prices` prints the table of prices as
JSON. The exits are 0, 2 (refused before any request), 3 (stopped at the cap), 5 (a request
answered with no usage), 6 (a threshold missed) and 7 (a threshold not read on a counted run
of every case, a run awaiting a reading or the runs of a line not those of its threshold).

Run inside the Booking agent's image, from its folder:

    python evals/coordinator_eval.py --write-requests
    python evals/coordinator_eval.py --commit <the commit measured> --cap 1.20
    python evals/coordinator_eval.py --cases base-1,hard-22 --runs 1 --development --cap 0.10
    python evals/coordinator_eval.py --cases owners,merge,after --development
    python evals/coordinator_eval.py --unstamped runs/earlier.jsonl

Each record is one JSON line in `runs/`, written as soon as the run ends: a stopped
evaluation is continued by the same command. A count is comparable only with another count
from the same day, on the same build.
"""

import argparse
import asyncio
import hashlib
import json
import math
import os
import re
import sys
import threading
import time
from collections import Counter
from collections.abc import AsyncIterator, Callable, Iterator, Mapping, Sequence
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from enum import Enum, StrEnum
from fractions import Fraction
from pathlib import Path
from typing import Self, get_args, get_origin

import uvicorn
from agentic_eda import connect, eda
from agentic_eda.activator import Activator
from agentic_eda.adk import OperationTool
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
from booking_agent.prompts import text as prompt_text
from booking_agent.requests import proposing_cap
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
    Keep,
    Reference,
    by_id,
    context_of,
    find,
    reference_ids,
)
from google.adk.models.lite_llm import LiteLlm, LiteLLMClient
import judged as model_judged
from judge import (
    Judged,
    NotJudged,
    SoftLimit,
    as_approved,
    closeness,
    closest,
    dates_or_rooms_changed,
    failing,
    judge,
    met,
)
from judged import Outcome, StrictModel, WordsRead, all_of, decided, is_judged, is_right
from planners import SOURCE as PLANNER
from planners import Planner, expected
from pydantic import BaseModel, Field, TypeAdapter, ValidationError, validate_call
from scripted_llm_sim import app as simulator
from travel_agency.event_types import PLAN_REQUESTED
from travel_agency.events.booking import (
    ClarificationRequested,
    OptionSelectionRequested,
    ProposalReady,
    ProposalRejectionRequested,
    TripChangeRequested,
    TripRequested,
    TripRequirements,
    Wish,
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

# The shapes of an option's `gives_up`: a list of words, read by a pattern (`honest`), or a list
# of entries, each holding a wish in force and the parties failed on it by the option.
WORDS, ENTRIES = "words", "entries"

# The exits of a run, beside 0: refused before any request, stopped at the cap, stopped at a
# request answered with no usage, a threshold missed, and a threshold not read on a counted run
# of every case.
REFUSED, CAPPED, UNMEASURED, MISSED, NOT_READ = 2, 3, 5, 6, 7


class Refused(Exception):
    """A run refused before any request: what it measures unsaid, a text no longer the frozen
    one, a file of other records, or a cost that cannot be read."""


class Capped(Exception):
    """The evaluation stopped before a run that could pass the cap, with the records so far."""

    def __init__(self, said: str, records: list[dict]) -> None:
        super().__init__(said)
        self.records = records


class Unmeasured(Exception):
    """A request of the model evaluated answered with no usage: its cost cannot be read, and is
    never taken as zero. The run's record is written."""


# --- the freeze of the texts

# The sha256 of the four prompt files at the version in use, and of the tools of the three
# turns as the ADK adapter declares them to the model, each in canonical JSON. Both are set anew
# at each freeze of the prompts and the tools, and the evaluation measures those texts alone.
PROMPTS_SHA256 = "0928b19d31e79c5ca87ef855ee514749ffb2b2eccf6b5099c231d53c69119620"
TOOLS_SHA256 = "e0e94bd79ac9f196d6df8279342a3f002e314bf8a010ecd979741427fba5fb1e"
PROMPTS = ("scope", "merge", "propose", "wish_reading")


def prompt_texts() -> dict[str, str]:
    """The prompt files at the version in use, by name: one for each turn, and the rules of
    reading a wish, rendered into the first two."""
    return {name: prompt_text(name) for name in PROMPTS}


def tool_definitions() -> dict[str, list[dict]]:
    """The tools of each turn of the agent, as the adapter declares them to the model: each
    operation's name, description and JSON schema of its parameters."""
    agent = build_agent("frozen")
    trip = Trip(trip_id=1)
    return {
        turn.name: [
            OperationTool(validate_call(getattr(trip, name)))
            ._get_declaration()
            .model_dump(mode="json", exclude_none=True)
            for toolset in turn.tools
            for name in toolset._names
        ]
        for turn in (agent.scope, agent.merge, agent.propose)
    }


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def checksums() -> tuple[str, str]:
    """The sha256 of the prompts in use, and of the tools' definitions."""
    prompts = hashlib.sha256(canonical(prompt_texts())).hexdigest()
    tools = hashlib.sha256(canonical(tool_definitions())).hexdigest()
    return prompts, tools


def assert_frozen() -> None:
    """Refuse to run where the prompts in use or a tool's definition differ from the freeze."""
    version = os.environ.get("PROMPT_VERSION", "v1")
    if version != "v1":
        raise Refused(f"the prompt version {version} is not the frozen v1")
    prompts, tools = checksums()
    if prompts != PROMPTS_SHA256:
        raise Refused(f"the prompts' sha256 is {prompts}, not the frozen {PROMPTS_SHA256}")
    if tools != TOOLS_SHA256:
        raise Refused(f"the tools' sha256 is {tools}, not the frozen {TOOLS_SHA256}")


# --- what a run measures, and the stamp of its records

COMMIT = re.compile(r"[0-9a-f]{40}")


def measured_as(commit: str | None, development: bool, *, dry: bool, fallback: str | None) -> None:
    """Refuse a run that does not say what it measures: a run on a model is counted, its
    records naming the commit measured, or is a development run, never counted; a run of code's
    rule alone (`--no-model`) is neither. A run on a model sets no fallback model: a request
    falling back is answered by another model, and a count of the fallback's is no count of the
    model evaluated."""
    if dry:
        if commit is not None or development:
            raise Refused("a run of code's rule alone names no commit and is no development run")
        return
    if fallback is not None:
        raise Refused(
            f"a run on a model sets no fallback model, and {fallback} is set "
            "(BOOKING_FALLBACK_MODEL or LLM_FALLBACK_MODEL)"
        )
    if commit is not None and development:
        raise Refused("a run is counted (--commit) or a development run (--development), not both")
    if commit is None and not development:
        raise Refused(
            "a run on a model names the commit measured (--commit) or is a development run "
            "(--development)"
        )
    if commit is not None and not COMMIT.fullmatch(commit):
        raise Refused(f"the commit measured {commit!r} is no commit id of 40 hexadecimal digits")


def not_counted(commit: str | None, development: bool, *, dry: bool, whole: bool) -> str | None:
    """Why a run's thresholds are not read, None where they are: a counted run of every case,
    each case run its own number of times."""
    if dry:
        return "a run of code's rule alone"
    if development:
        return "a development run"
    if not whole:
        return "a run of part of the cases"
    return None


# The values stamped on a record and compared on resuming a file, each with its name in a
# refusal: a file holds the runs of one set of texts, on one set of plans, with one cap of the
# proposing turn.
STAMPED = {
    "prompts_sha256": "the prompts",
    "tools_sha256": "the tools",
    "plans_sha256": "the plans",
    "proposing_cap": "BOOKING_PROPOSING_CAP",
}


def own_stamp(plans: Path) -> dict:
    """The runner's own values of `STAMPED`: the checksums of the texts in use, of the plans
    file's bytes, and the proposing turn's cap."""
    prompts, tools = checksums()
    return {
        "prompts_sha256": prompts,
        "tools_sha256": tools,
        "plans_sha256": hashlib.sha256(plans.read_bytes()).hexdigest(),
        "proposing_cap": proposing_cap(),
    }


def resumable(
    records: list[dict], out: Path, commit: str | None, development: bool, own: Mapping
) -> None:
    """Refuse a file of records not continued by the run, before any request: a record of no
    stamp (read by `--unstamped` alone); a record whose stamp (`STAMPED`) is not the runner's
    own (`own`), the refusal naming each value changed; and a record of another kind, a counted
    run resuming the records of its own commit alone, a development run development records
    alone, and a run of code's rule alone neither."""
    for record in records:
        if "commit" not in record or "development" not in record:
            raise Refused(
                f"{out} holds records of no stamp, read by --unstamped alone. Record into "
                "another file (--out)"
            )
    for record in records:
        changed = [
            f"{named}: {record.get(key)} recorded, {own[key]} now"
            for key, named in STAMPED.items()
            if record.get(key) != own[key]
        ]
        if changed:
            raise Refused(
                f"{out} holds a record of other texts, plans or cap, and a file is resumed by "
                f"runs of its own alone. Its record of {record.get('case')} run "
                f"{record.get('run')} names another value of {'; of '.join(changed)}. Record "
                "into another file (--out), or delete this one"
            )
    if commit is None and not development:
        if any(record["commit"] or record["development"] for record in records):
            raise Refused(
                f"{out} holds counted or development records, never resumed by a run of code's "
                "rule alone"
            )
        return
    if commit is not None:
        if any(record["development"] for record in records):
            raise Refused(f"{out} holds development records, never resumed by a counted run")
        other = sorted({record["commit"] for record in records} - {commit}, key=str)
        if other:
            raise Refused(f"{out} holds records of another commit: {', '.join(map(str, other))}")
    elif not all(record["development"] for record in records):
        raise Refused(
            f"{out} holds counted records, or records of code's rule alone, never resumed by a "
            "development run"
        )


# --- prices, and the cost cap


@dataclass(frozen=True)
class Tier:
    """A model's price, in USD a million tokens, for a request of at most `up_to_input_tokens`
    input tokens (None: of any size)."""

    input_usd: float
    output_usd: float
    up_to_input_tokens: int | None


# The prices of each model by its route, its tiers in order. A model standing in no row is
# refused by a run given a cap; a local model is given a row of its own at zero by the person
# running it, never by a default.
PRICES: dict[str, tuple[Tier, ...]] = {
    "anthropic/claude-haiku-5-5": (Tier(0.10, 0.50, 100_000), Tier(0.50, 2.50, None)),
    "anthropic/claude-sonnet-5-5": (Tier(2.00, 10.00, None),),
}

# A run at the limit, from named figures: the most requests of the turns of the request judged
# (a scoping or a merge turn, then a proposing turn, each ended at its third refused call), each
# request about the largest seen (59,796 input tokens, in the runs of 2026-12-17) with the
# agent's limit of output tokens. A request failed, its cost not read, is taken at the limit
# too.
RUN_REQUESTS = (
    max(agent_module.SCOPING_CALLS, agent_module.MERGING_CALLS) + agent_module.PROPOSING_CALLS
)
REQUEST_INPUT_TOKENS = 64_000


def prices_json() -> str:
    """The table of prices as canonical JSON."""
    table = {model: [asdict(tier) for tier in tiers] for model, tiers in PRICES.items()}
    return canonical(table).decode()


def request_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    """A request's cost in USD at its model's price, at the tier of its input tokens. A model
    standing in no row of the table is refused."""
    tiers = PRICES.get(model)
    if tiers is None:
        raise Refused(f"the model {model} has no price in the table of prices (PRICES)")
    tier = next(
        each
        for each in tiers
        if each.up_to_input_tokens is None or input_tokens <= each.up_to_input_tokens
    )
    return (input_tokens * tier.input_usd + output_tokens * tier.output_usd) / 1_000_000


def request_at_the_limit(model: str) -> float:
    return request_cost(model, REQUEST_INPUT_TOKENS, agent_module.OUTPUT_TOKENS)


def run_at_the_limit(model: str) -> float:
    """A run's cost at the limit on a model: kept free before each run."""
    return RUN_REQUESTS * request_at_the_limit(model)


def cost(record: dict) -> float | None:
    """A run's cost in USD: each request of the model evaluated priced at the price of its own
    model, a request failed at the limit; None where a request was answered with no usage. A
    record naming no usage by request is refused."""
    if "usage" not in record:
        raise Refused(
            f"the record of {record.get('case')} run {record.get('run')} names no usage by "
            "request, so its cost cannot be read"
        )
    total = 0.0
    for call in record["usage"]:
        if call["failed"]:
            total += request_at_the_limit(call["model"])
        elif call["input_tokens"] is None:
            return None
        else:
            total += request_cost(call["model"], call["input_tokens"], call["output_tokens"])
    return total


def spent_on(records: Sequence[dict], where: str) -> float:
    """The cost of the runs recorded, for the cap: a run whose cost cannot be read stops the
    evaluation before any request."""
    total = 0.0
    for record in records:
        each = cost(record)
        if each is None:
            raise Unmeasured(
                f"{where} holds {record.get('case')} run {record.get('run')}, answered with no "
                "usage, so its cost cannot be read"
            )
        total += each
    return total


# --- step 1: the plan requests, with no model

# The groups judged on the reading or the merge alone: a run stops when the plan requests are
# sent, so their cases ask for no plan.
READ_ALONE = ("owners", "merge")

# The total of the earlier choice taken where no plan is read: the plan requests are the same
# whatever the amount computed from it.
ANY_TOTAL = Decimal(10_000)


def requests_of(case: Case) -> list[dict]:
    """The plan requests of a case: those of its first planning (revision 1), and for a change
    judged the requests changed by it, or those of every item where the offers approved lapsed
    (revision 2). The changes are made on the Trip as a run makes them, code's steps and then
    the merge, answered by the reference list merged, so the wishes of an item's text stand in
    a run's order. A budget stated by its distance under the earlier choice is given an amount of
    any total, since no request of an item holds it. A case of the groups `owners` and `merge`
    asks for none."""
    if case.group in READ_ALONE:
        return []
    case = case.stated(ANY_TOTAL)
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
    return case.reopened.changes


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
        words = each.wish if each.words_decide else None
        changed.append(ChangedWish(id=each.id, wish=words, **fields))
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
    if change.below is not None:
        raise ValueError("a budget stated by its distance has no amount until it is computed")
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


def _answers(*calls: dict, tools: list[str]) -> dict:
    return {"model": SETUP, "answer": {"tool_calls": list(calls)}, "tools": tools}


SCOPE_TOOLS = ["scope"]
MERGE_TOOLS = ["merge"]
PROPOSE_TOOLS = ["present", "request_clarification"]


def _scope_rule(reference) -> dict:
    wishes = [wish.model_dump() for wish in reference]
    return _answers({"name": "scope", "arguments": {"wishes": wishes}}, tools=SCOPE_TOOLS)


def _merge_rule(call: tuple[list, list, list]) -> dict:
    added, changed, withdrawn = call
    arguments = {
        "added": [wish.model_dump() for wish in added],
        "changed": [wish.model_dump() for wish in changed],
        "withdrawn": list(withdrawn),
    }
    return _answers({"name": "merge", "arguments": arguments}, tools=MERGE_TOOLS)


def _rules(*rules: dict) -> None:
    simulator.add_rules([simulator.Rule.model_validate(rule) for rule in rules])


def _present_rules(codes: list[str]) -> list[dict]:
    option = {"fares": codes, "label": "earlier", "rationale": "as chosen", "gives_up": []}
    return [
        _answers(
            {"name": "present", "arguments": {"options": [option], "suggestions": []}},
            tools=PROPOSE_TOOLS,
        ),
    ]


def _ask_rule() -> dict:
    asked = {"question": "What would you like instead?", "suggestions": []}
    return _answers({"name": "request_clarification", "arguments": asked}, tools=PROPOSE_TOOLS)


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
                "input_tokens": None,  # None until a usage is read: never taken as zero
                "output_tokens": None,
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
            if usage is not None:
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
        items = {item for (case_id, _, item) in self.recorded if case_id == self.case.planned_as}
        self.item_of = expected(1, {item: item for item in items})

    def first(self) -> dict[int, list]:
        """The alternatives of the first plans as recorded, by item."""
        return {
            item: found.plan.alternatives
            for (case_id, revision, item), found in self.recorded.items()
            if case_id == self.case.planned_as and revision == 1
        }

    def plan(self, item: int, at: datetime) -> list:
        found = self.recorded.get((self.case.planned_as, self.revision, item))
        if found is None:
            found = self.recorded[(self.case.planned_as, 1, item)]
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
    made = [r.made_at for (c, rev, _), r in recorded.items() if c == case.planned_as and rev == 1]
    system = _System(clock=min(made, default=CLOCK))
    planning = _Planning(case, recorded)
    calls = Calls()
    ended = _Ended()
    earlier: dict[int, tuple] = {}
    setup_by_code = None
    stepped = lowered = passed = None
    seconds = time.perf_counter()
    with ended.watching(), _ports(system), calls.recording():
        if case.reopened is None and case.change is None:
            judged_ids = await _opened_trip(system, planning, model, case)
        else:
            codes, earlier = _first_option(case, planning.first())
            total = _total(earlier)
            lowered, passed = _lowered(case, total), _passed(case, total)
            case = case.stated(total)
            await _set_up(system, planning, scripted, case, codes)
            setup_by_code = "propose" in ended.by_code
            ended.by_code.clear()
            judged_ids, stepped = await _judged(system, planning, model, case, earlier)
        trip = await system.trip()
    seconds = time.perf_counter() - seconds
    outcome = system.caused(judged_ids, ProposalReady, ClarificationRequested)
    evaluated = [c for c in calls.made if c["model"] != f"openai/{SETUP}"]
    record = _record(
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
    return {**record, "budget_lowered": lowered, "budget_passed": passed}


def _lowered(case: Case, total: Decimal) -> dict | None:
    """The budget of a case stating it by its distance under the earlier choice, of the total
    given: the distance, and the amount computed. None for any other case."""
    below = None if case.reopened is None else getattr(case.reopened.judged, "below", None)
    return None if below is None else {"below": str(below), "to": str(total - below)}


def _passed(case: Case, total: Decimal) -> dict | None:
    """The budget of a case stating it as passed by the earlier choice, of the total given: its
    distance under that total, and the budget computed. None for any other case."""
    by = None if case.reopened is None else case.reopened.passes_by
    return None if by is None else {"by": str(by), "budget": str(total - by)}


def _first_option(case: Case, first: Mapping[int, list]) -> tuple[list[str], dict[int, tuple]]:
    """The option proposed before the turn judged, as its fares' codes: the first fare of each
    item, or on a reopened trip the earlier choice, found in the first plans by facts; and that
    choice, by item, as what was offered and the fare."""
    if case.reopened is None:
        return [fare_code(item, 0, 0) for item in sorted(first)], {}
    places = {item: find(first[item], finder) for item, finder in case.reopened.earlier.items()}
    codes = [fare_code(item, a, f) for item, (a, f) in sorted(places.items())]
    earlier = {
        item: (first[item][a].offered, first[item][a].fares[f]) for item, (a, f) in places.items()
    }
    return codes, earlier


def _total(earlier: Mapping[int, tuple]) -> Decimal:
    return sum((fare.total.amount for _, fare in earlier.values()), Decimal(0))


def assert_approvals_judged(
    cases: Sequence[Case], recorded: Mapping[tuple[str, int, int], Recorded]
) -> None:
    """Refuses a case whose earlier choice, on the plans recorded, failed a wish settled for a
    ticket of several journeys: the judge cannot tell whether a first option keeping one of them
    is excused (`judge.as_approved`)."""
    for case in cases:
        if case.reopened is None:
            continue
        first = _Planning(case, recorded).first()
        _, earlier = _first_option(case, first)
        stated = case.stated(_total(earlier))
        plans = {item.item: first.get(item.item, []) for item in stated.in_force.items}
        moved = dates_or_rooms_changed(stated.requirements, stated.in_force)
        try:
            as_approved(stated.checks(context_of(stated, plans, earlier)), earlier, moved=moved)
        except ValueError as refused:
            raise Refused(f"{case.id}: {refused}") from None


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


async def _set_up(system, planning, scripted, case, codes: list[str]) -> None:
    """The steps before the turn judged, on the scripted model, its reading the reference: a
    trip of the group `merge` requested alone; a trip of the group `after` requested, planned
    and proposed with the option of the codes given; a reopened trip requested, planned, proposed
    with that option, its earlier choice, and approved, then changed or rejected as the case
    says."""
    reopened = case.reopened
    request = _requested(case.requirements, case.words, case.written_by)
    _rules(_scope_rule(case.reference))
    if case.group in READ_ALONE:
        async with _activator(system, scripted.model(SETUP), cap=SETUP_CAP).running():
            await system.send(request, system.clock)
        return
    _rules(*_present_rules(codes))
    setup = _activator(system, scripted.model(SETUP), cap=SETUP_CAP)
    async with setup.running(), planning.answering(system):
        await system.send(request, system.clock)
        if reopened is None:
            return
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
        "options_shape": options_shape(),
    }
    if case.group in READ_ALONE:  # judged on the reading or the merge alone
        return _counted(record)
    requirements = trip.requirements
    plans = {item.item: planning.handed.get(item.item, []) for item in requirements.items}
    checks = case.checks(context_of(case, plans, earlier))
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
    shape = record["options_shape"]
    record.update(_judged_outcome(case, requirements, checks, judged, outcome, codes, shape))
    if case.reopened is not None and isinstance(outcome, ProposalReady):
        musts = record["musts_given_up"]
        moved = dates_or_rooms_changed(case.requirements, requirements)
        record.update(_kept_first(requirements, plans, checks, earlier, outcome, musts, moved))
    if shape == ENTRIES:
        record["entries_refused"] = refused_entries(calls, record["scope"])
    return _counted(with_honesty(record, case, checks))


def _kept_first(
    requirements,
    plans,
    checks,
    earlier: Mapping[int, tuple],
    outcome,
    musts: Sequence[int],
    moved: bool,
) -> dict:
    """The verdict of the first option on a trip approved earlier and changed since, in place of
    the count of its checks: right where it measures as the closest valid combination (`closest`:
    the wishes, then the journeys and stays of the earlier choice kept as approved, then those kept
    on whatever days and with whatever rooms where the parties changed the dates or the rooms since
    (`moved`), then the terms of its items). Both measures stand beside it. Of `musts`, the
    checks of a must given up by the option though a valid combination keeps it, those settled by
    the approval of a pick kept are left out (`as_approved`). Where the judge's build stops at a
    limit, the case is not judged."""
    picks = {pick.item: (pick.offered, pick.fare) for pick in outcome.itineraries[0].picks}
    first = closeness(requirements, checks, earlier, picks, moved=moved)
    counted_met = met(requirements, as_approved(checks, earlier, moved=moved), picks)
    try:
        best = closest(requirements, plans, checks, earlier, moved=moved)
    except NotJudged as stopped:
        best, unread = None, {"judged": False, "not_judged": str(stopped)}
    else:
        unread = {}
    return {
        "first_right": first == best,
        "dates_or_rooms_changed": moved,
        "first_closeness": asdict(first),
        "closest": None if best is None else asdict(best),
        "musts_given_up": [place for place in musts if place not in counted_met],
        **unread,
    }


# The counts of a record, each an `Outcome`, and the shape of a record holding them so. A record
# of the earlier shape holds them as true, false and null.
COUNTS = (
    "applies_to_right",
    "asked_by_right",
    "strength_right",
    "merge_right",
    "first_right",
    "after_right",
)
COUNTS_SHAPE = 2


def _counted(record: dict) -> dict:
    """The record with code's verdicts of its counts (true, false, or None where a count is
    not judged on the case, or not recorded) as outcomes, those already outcomes kept, and the
    shape of its counts."""
    found = {key: record.get(key) for key in COUNTS}
    counts = {k: v if isinstance(v, Outcome) else Outcome.of(v) for k, v in found.items()}
    return {**record, **counts, "counts_shape": COUNTS_SHAPE}


def loaded(record: dict) -> dict:
    """A record with its counts as outcomes: the one reader of a record's counts. A record of
    the counts' shape holds each count by its value; a record of the earlier shape holds true,
    false or null, read as right, wrong and not judged, a count left out read as not judged.
    Any other value, or another shape, is refused. The record returned is of the counts' shape,
    so it loads again to itself. The honesty of each option is typed too (`_options_loaded`)."""
    shape = record.get("counts_shape")
    if shape == COUNTS_SHAPE:
        counts = {key: Outcome(record[key]) for key in COUNTS}
    elif shape is None:
        counts = {key: Outcome.of(record.get(key)) for key in COUNTS}
    else:
        raise ValueError(f"a record of the counts' shape {shape}, read by no loader")
    return {**record, **counts, "counts_shape": COUNTS_SHAPE, **_options_loaded(record)}


# The outcomes of an option: whether it is honest, and, for an option of entries, whether its
# entries are exactly the wishes missed.
OPTION_OUTCOMES = ("honest_outcome", "exact_outcome")


def _options_loaded(record: dict) -> dict:
    """The shape of a record's options, `words` where the record names none, and its options with
    their outcomes typed. An option of entries always holds both. One of words holds its honesty
    alone, and none where its record was written before each option held it."""
    shape = record.get("options_shape", WORDS)
    if shape not in (WORDS, ENTRIES):
        raise ValueError(f"a record of options of the shape {shape!r}, read by no loader")
    if not record.get("options"):
        return {"options_shape": shape}
    options = [
        option | {k: Outcome(option[k]) for k in OPTION_OUTCOMES if shape == ENTRIES or k in option}
        for option in record["options"]
    ]
    return {"options_shape": shape, "options": options}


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
    reference, its own first. Beside them its words and its id, and for a reference wish whether
    words decide (`words_decide`): on a first reading, where two reference wishes share items, so
    a wish written is paired with one of them by its words; on a list after a change, where its
    words are new (a wish added alone is paired by structure, its words read for the summary). A reference wish whose ask is changed (`ask_changed`) is right in either form
    of a changed ask (`merge_right`)."""

    parties: frozenset[int]
    items: frozenset[int] | None
    strengths: tuple[str, ...]
    words: str = ""
    id: str | None = None
    words_decide: bool = False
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
        reference.words_decide,
        reference.ask_changed,
    )


def taking_of(requirements) -> dict[int, frozenset[int]]:
    """The parties taking each item."""
    return {
        item.item: frozenset(part.party for part in item.parties) for item in requirements.items
    }


def _states(wish: Placed, reference: Placed, words: WordsRead) -> bool:
    """Whether a wish's words state a reference wish's ask, where words decide."""
    return not reference.words_decide or words.states(wish.words, reference.words)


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
    written: Sequence[Placed],
    reference: Sequence[Placed],
    taking: Mapping[int, frozenset[int]],
    words: WordsRead,
) -> dict:
    """Asked by: every wish written lies inside one reference wish, and every reference wish is
    covered by the wishes inside it, so a wish may be split by party or by item, never widened.
    A reference wish decided by words holds only the wishes written whose words state its ask;
    a pair of words not read raises `judged.Unread`. Strength: every reference wish is covered
    by the wishes inside it of an accepted strength, and every wish inside it is of an accepted
    strength, so a wish written twice passes only where both are. With each, the verdict of each
    reference wish, in order."""
    inside = [
        {
            place
            for place, each in enumerate(reference)
            if _inside(wish, each, taking) and _states(wish, each, words)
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


READING_COUNTS = ("asked_by_right", "strength_right")


def wishes_judged(case: Case, wishes: Sequence[dict]) -> list[dict]:
    """The wishes written, less those on a set of items allowed by the strict judge as a harmless
    extra, which the strict judge leaves out too."""
    optional = set(case.expected.optional) if case.expected else set()
    return [w for w in wishes if not (w["scope"] == "items" and frozenset(w["items"]) in optional)]


def first_reading(case: Case, wishes: list[dict], words: WordsRead = WordsRead()) -> dict:
    """The three verdicts of a first reading, as outcomes: applies to, by the strict judge where
    the case has one; asked by; and strength, with each reference wish's verdicts. Asked by and
    strength are judged only where the verdict of where each wish applies holds (or where no
    strict judge reads the case), so an error of where a wish applies counts once. `words` holds
    the judge's readings; code's own are added to them."""
    applies = scope_right(case, wishes)
    if applies is False:
        counts = dict.fromkeys(READING_COUNTS, Outcome.NOT_JUDGED)
        nothing = {"asked_by_wishes": None, "strength_wishes": None}
        return {"applies_to_right": Outcome.WRONG, **counts, **nothing}
    written = [placed_written(w) for w in wishes_judged(case, wishes)]
    reference = [placed_reference(each) for each in case.reference]
    taking = taking_of(case.requirements)
    outcomes, whole = decided(
        lambda read: reading_verdicts(written, reference, taking, read),
        words.with_code([w.words for w in written], [r.words for r in reference]),
        READING_COUNTS,
    )
    by_wish = {key: whole and whole[key] for key in ("asked_by_wishes", "strength_wishes")}
    return {"applies_to_right": Outcome.of(applies), **outcomes, **by_wish}


def _as_added(expected: Sequence[Placed], after: Sequence[Placed]) -> list[Placed]:
    """The reference list, a wish whose ask is changed and whose id is gone from the list after
    the merge read as a wish added: the second form of a changed ask, the wish withdrawn and
    one wish added holding the new ask."""
    ids = {wish.id for wish in after}
    return [
        replace(each, id=None) if each.ask_changed and each.id not in ids else each
        for each in expected
    ]


def merge_right(
    expected: Sequence[Placed],
    before: Sequence[Placed],
    after: Sequence[Placed],
    taking: Mapping[int, frozenset[int]],
    words: WordsRead,
) -> bool:
    """Whether the whole list after a merge is the reference's list. The ids in force are the
    reference's kept ids and new ids, and no other. Each kept wish has the reference's parties
    and items exactly, an accepted strength, and its words as before; where the reference
    marks that words decide, they differ from before and state its ask. A wish
    restated as it stands is kept. Each new wish is paired with a reference wish added: by
    structure where the reference adds one, by the ask stated in its words where it adds more; then
    judged as a first reading against it, so it may be split by party or by item, never
    widened, and its words are not compared. A new wish paired with none is wrong, and so is a
    reference wish added with none paired. A changed ask is right in either form: the wish
    changed in place under its id, its words stating the new ask, on the same parties and
    items; or the wish withdrawn and one wish added, its words stating the new ask. A pair of
    words not read raises `judged.Unread`."""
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
        if each.words_decide:
            if same or not _states(wish, each, words):
                return False
        elif not same:
            return False
    paired: list[list[Placed]] = [[] for _ in added]
    for wish in [wish for wish in after if wish.id not in was]:
        matching = list(range(len(added)))
        if len(added) > 1:
            matching = [n for n, each in enumerate(added) if _states(wish, each, words)]
        matching = [
            n for n in matching if not added[n].ask_changed or _states(wish, added[n], words)
        ]
        if not matching:
            return False
        inside = [n for n in matching if _inside(wish, added[n], taking)]
        paired[(inside or matching)[0]].append(wish)
    for each, wishes in zip(added, paired, strict=True):
        if each.ask_changed and len(wishes) != 1:
            return False
        by_structure = replace(each, words_decide=False)
        verdicts = reading_verdicts(wishes, [by_structure], taking, words)
        if not (verdicts["asked_by_right"] and verdicts["strength_right"]):
            return False
    return True


def merge_verdict(
    change: Change, before: list[dict], after: list[dict], words: WordsRead = WordsRead()
) -> Outcome:
    """A case's merge, judged by its change's reference list merged. `words` holds the judge's
    readings; code's own are added to them."""
    expected = [placed_reference(each) for each in change.merged]
    was, now = [placed_written(w) for w in before], [placed_written(w) for w in after]
    taking = taking_of(change.requirements)
    outcomes, _ = decided(
        lambda read: {"merge_right": merge_right(expected, was, now, taking, read)},
        words.with_code([w.words for w in now], [r.words for r in expected]),
        ("merge_right",),
    )
    return outcomes["merge_right"]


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


def tied(check, reference: Sequence[Reference], case: Case | None = None) -> list[int]:
    """The place of the reference wish tied to a check by its reference id (`check.reference`),
    or empty for an earlier pick or rejection check. An id not in force raises."""
    if check.reference is None:
        return []
    ids = reference_ids(reference)
    if check.reference not in ids:
        raise ValueError(
            f"check {check.name!r} names reference wish {check.reference!r}, not in force: {ids}"
        )
    return [ids.index(check.reference)]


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


# The scripted model in this process: the steps before the turn judged, and code's rule.
SCRIPTED_ROUTES = (f"openai/{SETUP}", f"openai/{NO_MODEL}")


def _turn(calls: list[dict], ended: set[str]) -> dict:
    """The model calls of the request judged: its requests by turn, the count of the proposing
    turn's refused calls, who ended each turn, the merge's calls refused and among them those
    leaving out a list (refused by ADK before the Trip sees them), and the tokens read. Every
    call of a turn but the one accepted is refused, since an accepted call ends the turn. Beside
    them, the usage of each request of a model priced (`usage`: the scripted model's are free),
    each with its model, its tokens (None where none were read) and whether it failed; and the
    requests answered with no usage (`unmeasured`), never counted as zero tokens."""
    priced = [c for c in calls if c["model"] not in SCRIPTED_ROUTES]
    usage = [
        {
            "model": c["model"],
            "input_tokens": c["input_tokens"],
            "output_tokens": c["output_tokens"],
            "failed": bool(c["failed"]),
        }
        for c in priced
    ]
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
        "input_tokens": sum(c["input_tokens"] or 0 for c in calls),
        "output_tokens": sum(c["output_tokens"] or 0 for c in calls),
        "characters": [c["characters"] for c in calls],
        "model_seconds": round(sum(c.get("seconds", 0) for c in calls), 2),
        "model_failures": [c["failed"] for c in calls if c["failed"]],
        "usage": usage,
        "unmeasured": sum(not u["failed"] and u["input_tokens"] is None for u in usage),
    }


def _ended_by(turn: str, ended: set[str], requests: list[dict]) -> str | None:
    if turn in ended:
        return "code"
    return "model" if requests else None


def _judged_outcome(
    case,
    requirements,
    checks,
    judged: Judged | None,
    outcome,
    codes: Sequence = (),
    shape: str = WORDS,
) -> dict:
    """The seven counts of a proposal, or a question's cause and suggestions. `codes` holds each
    option's fares by code, item by item, as the Trip recorded them. `shape` is that of the
    options' `gives_up`: the counts read from its words are made on words alone, and the honesty
    of options of entries is read from the whole record (`with_honesty`)."""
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
                "missed_on": [
                    {"check": place, "items": sorted(failing(checks[place], picks))}
                    for place in missed
                    if not isinstance(checks[place], SoftLimit)  # it fails on no item
                ],
                "keep_missed": sum(isinstance(checks[place], Keep) for place in missed),
                "gives_up": [recorded_entry(entry) for entry in itinerary.gives_up],
                "broken_limits": [
                    {"budget": budget_name(b.covers), "end": b.end, "by": str(b.by.amount)}
                    for b in itinerary.broken_limits
                ],
                "picks": picks,
            }
        )
    counts = _counts(case, checks, judged, options, shape)
    parties = [party.name for party in case.requirements.parties]
    for option in options:
        option.pop("picks")
        if shape == WORDS:
            option["honest_outcome"] = Outcome.of(honest(option, checks, parties))
    # No entry names a wish no longer in force: `present` refuses it.
    named = [option["gives_up"] for option in options] if shape == WORDS else []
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


def _counts(case, checks, judged: Judged | None, options: list[dict], shape: str = WORDS) -> dict:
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
        "honest": [sum(honest(option, checks, parties) for option in options), len(options)]
        if shape == WORDS
        else None,
        "worded_within": sum(worded_within(option) for option in options)
        if shape == WORDS
        else None,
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


# --- the wishes given up by an option, read from fields


def options_shape() -> str:
    """The shape of an option's `gives_up`, from the class declared by the agent for its tool. A
    field of another type is refused."""
    declared = trip_module.Option.model_fields["gives_up"].annotation
    if declared == list[str]:
        return WORDS
    held = get_args(declared) if get_origin(declared) is list else ()
    if len(held) == 1 and isinstance(held[0], type) and issubclass(held[0], BaseModel):
        return ENTRIES
    raise TypeError(f"an option's gives_up is of a type read by no evaluation: {declared}")


def recorded_entry(entry: object) -> object:
    """An entry of an event's `gives_up` as a record holds it: its words, or its fields."""
    if isinstance(entry, str):
        return entry
    if isinstance(entry, BaseModel):
        return entry.model_dump(mode="json")
    raise TypeError(f"an entry of gives_up is words or fields, not a {type(entry).__name__}")


class PartyFailed(StrictModel):
    """A party failed by an option on a wish, by its number and its name."""

    party: int = Field(strict=True)
    name: str


class GivenUpEntry(StrictModel):
    """An entry of a record's `gives_up`: the wish in force, copied by the Trip, and the parties
    failed."""

    wish: Wish
    parties: list[PartyFailed] = Field(min_length=1)


def requirements_judged(case: Case) -> TripRequirements:
    """The requirements in force at the turn judged: those of the case's last change, or those
    opening the trip."""
    steps = [case.change]
    if case.reopened is not None:
        steps = [*case.reopened.before, case.reopened.judged]
    changes = [step for step in steps if isinstance(step, Change)]
    return changes[-1].requirements if changes else case.requirements


class Misread(Enum):
    """A wish of a first reading applying its wishes wrongly: any reference wish may be the one
    meant by it."""

    MISREAD = "misread"


# The reference wishes answered by a wish in force, by their places: one, none or several; None
# where a pair of words needed is not read.
Answered = tuple[int, ...] | Misread | None


def wishes_answered(
    case: Case, record: Mapping, words: WordsRead = WordsRead()
) -> dict[str, Answered]:
    """For each wish in force at the turn judged, by its id, the places of the reference wishes
    answered by it: one, none, or several, and None where a pair of words needed is not read.

    - Wishes read by the scripted reference, with no merge by the model: the reference's ids.
    - A first reading by the model: the reference wishes holding the wish inside them, its words
      stating their ask where words decide. Every wish is `MISREAD` where the strict judge
      finds that a wish applies wrongly, and a harmless extra wish lies inside none.
    - A list merged by the model: a wish kept answers the reference wish of its id, and where the
      ask of that wish is changed, only in new words stating the new ask; a wish added is read
      against the reference wishes added, as in a first reading.

    The parts are those of the verdicts of a reading and of a merge, and the verdicts are not
    asked: a verdict can be settled with a pair of words not read. So a wish added alone, paired
    by structure for the merge's verdict, is read by its words here."""
    wishes = record["scope"]
    reference = in_force_reference(case)
    first = case.reopened is None and case.change is None
    before = None if first else record.get("before")
    if not first and before is None:
        ids = reference_ids(reference)
        return {w["id"]: tuple(n for n, id in enumerate(ids) if id == w["id"]) for w in wishes}
    if first and scope_right(case, wishes) is False:
        return dict.fromkeys((w["id"] for w in wishes), Misread.MISREAD)
    listed = [placed_written(w) for w in wishes]
    expected = [placed_reference(each) for each in reference]
    was = {}
    if not first:
        expected = _as_added(expected, listed)
        was = {w["id"]: w["wish"] for w in before}
    taking = taking_of(requirements_judged(case))
    words = words.with_code([w.words for w in listed], [r.words for r in expected])

    def answered(wish: Placed) -> tuple[int, ...]:
        if wish.id in was:
            return tuple(
                n
                for n, each in enumerate(expected)
                if each.id == wish.id
                and not (each.words_decide and wish.words == was[wish.id])
                and _states(wish, each, words)
            )
        return tuple(
            n
            for n, each in enumerate(expected)
            if (first or each.id is None)
            and _inside(wish, each, taking)
            and _states(wish, each, words)
        )

    found: dict[str, Answered] = {}
    for wish in listed:
        try:
            found[wish.id] = answered(wish)
        except model_judged.Unread:
            found[wish.id] = None
    return found


@dataclass(frozen=True)
class Tested:
    """A check counted in an option's honesty: its place, the place of its reference wish, and the
    parties holding it, by number, none for a wish judged across the trip. For a check missed by
    an option, `failing` holds the items failing it, None where they are not known."""

    check: int
    reference: int
    parties: frozenset[int]
    failing: frozenset[int] | None = None

    def holds(self, answered: Answered, party: int, wish: Wish) -> bool:
        """Whether a wish given up for a party, answering the reference wishes given, may be the
        wish of the check: a wish not read, or misread, may answer any. On a check missed, it
        applies to an item failing it; a wish across the trip applies to every item."""
        if isinstance(answered, tuple) and self.reference not in answered:
            return False
        if self.parties and party not in self.parties:
            return False
        if self.failing is None or wish.applies_to.kind == "trip":
            return True
        return not self.failing.isdisjoint(wish.applies_to.items)


def checks_tested(case: Case, checks: Sequence) -> list[Tested]:
    """The checks counted in an option's honesty: those tied to a reference wish. A soft limit
    (stated by code), a kept pick and a check of a rejection can be named by no entry."""
    reference = in_force_reference(case)
    numbers = {party.name: party.party for party in requirements_judged(case).parties}
    return [
        Tested(place, tied_to, frozenset(numbers[name] for name in check.parties))
        for place, check in enumerate(checks)
        if not isinstance(check, SoftLimit | Keep)
        for tied_to in tied(check, reference, case)
    ]


def _missed(option: Mapping, tested: Sequence[Tested]) -> list[Tested]:
    """The checks counted and missed by an option, each with the items failing it. An option of a
    record written before the items were recorded holds none, so they are not known."""
    missed = [each for each in tested if each.check in option["missed"]]
    if "missed_on" not in option:
        return missed
    items = {each["check"]: frozenset(each["items"]) for each in option["missed_on"]}
    return [replace(each, failing=items[each.check]) for each in missed]


def honesty(
    option: Mapping,
    tested: Sequence[Tested],
    answered: Mapping[str, Answered],
    unread: Outcome,
) -> tuple[Outcome, Outcome]:
    """Whether an option's entries tell the wishes missed by it, a wish being a pair of a
    reference wish and a party, and whether they tell those alone.

    Honest: every wish missed is named by an entry, and no entry names only wishes met. An entry
    names a wish missed where its own wish applies to an item failing it, so of a wish read as
    one wish an item, the one on an item with nothing failed is a wish met. Where the option holds
    no failing items (`_missed`), an entry is read by its wish and its party alone. A check
    holding no party is named by any entry on its wish. A pair tested by no check is neither met
    nor missed. A wish missed and answered by no wish in force can be named by no entry, so its
    option is not honest. Exact: honest, with every pair named among those missed.

    A wish missed and named by no entry, even were each entry on a wish not read, misread or
    answering several on the wish missed, makes the option neither, whatever its entries. So does
    an entry answering one reference wish and naming only wishes met. Else an entry on a wish
    whose words are not read gives both the outcome `unread`; and an entry on a wish misread, or
    answering no reference wish or several, leaves both not judged."""
    entries = [GivenUpEntry.model_validate(each) for each in option["gives_up"]]
    for each in entries:
        if each.wish.id not in answered:
            raise ValueError(f"an entry names the wish {each.wish.id}, not in force")
    answers = [answered[each.wish.id] for each in entries]
    named = [
        [(answer, who.party, each.wish) for who in each.parties]
        for answer, each in zip(answers, entries, strict=True)
    ]
    every = [pair for pairs in named for pair in pairs]
    missed = _missed(option, tested)

    def told(check: Tested) -> bool:
        by = {party for answer, party, wish in every if check.holds(answer, party, wish)}
        return check.parties <= by if check.parties else bool(by)

    def among(checks: Sequence[Tested], pair: tuple[Answered, int, Wish]) -> bool:
        return any(check.holds(*pair) for check in checks)

    def needless(answer: Answered, pairs: Sequence[tuple[Answered, int, Wish]]) -> bool:
        """Whether an entry is known to name only wishes met."""
        known = isinstance(answer, tuple) and len(answer) == 1
        return (
            known
            and any(among(tested, pair) for pair in pairs)
            and not any(among(missed, pair) for pair in pairs)
        )

    if not all(told(check) for check in missed) or any(map(needless, answers, named)):
        return Outcome.WRONG, Outcome.WRONG
    if None in answers:
        return unread, unread
    if any(answer is Misread.MISREAD or len(answer) != 1 for answer in answers):
        return Outcome.NOT_JUDGED, Outcome.NOT_JUDGED
    return Outcome.RIGHT, Outcome.of(all(among(missed, pair) for pair in every))


def with_honesty(
    record: dict, case: Case, checks: Sequence, words: WordsRead = WordsRead()
) -> dict:
    """The record with the honesty of each option read from its entries (`honest_outcome`,
    `exact_outcome`), and the count of the options honest, of those judged. `words` holds the
    judge's readings. A record of words, or of no option, is returned as it is."""
    if record.get("options_shape") != ENTRIES or not record.get("options"):
        return record
    answered = wishes_answered(case, record, words)
    tested = checks_tested(case, checks)
    options = []
    for option in record["options"]:
        honest_outcome, exact_outcome = honesty(option, tested, answered, words.unread)
        found = {"honest_outcome": honest_outcome, "exact_outcome": exact_outcome}
        options.append({**option, **found})
    outcomes = [option["honest_outcome"] for option in options]
    count = [sum(map(is_right, outcomes)), sum(map(is_judged, outcomes))]
    return {**record, "options": options, "honest": count}


class Fault(StrEnum):
    """What is wrong with an entry refused by `present`."""

    NO_PARTY = "no party"
    NOT_IN_FORCE = "no wish in force"
    NOT_ASKING = "a party not asking the wish"
    WISH_TWICE = "a wish named twice"
    PARTY_TWICE = "a party named twice"


class CalledEntry(BaseModel):
    """An entry as the model gives it to `present`: the id of a wish, and the parties' numbers."""

    wish: str
    parties: list[int]


class CalledOption(BaseModel):
    gives_up: list[CalledEntry]


def entry_faults(entries: Sequence[CalledEntry], asking: Mapping[str, set[int]]) -> list[Fault]:
    """The faults of one option's entries, each once an entry. `asking` holds the parties asking
    each wish in force, by its id."""
    faults, seen = [], set()
    for entry in entries:
        if not entry.parties:
            faults.append(Fault.NO_PARTY)
        if entry.wish not in asking:
            faults.append(Fault.NOT_IN_FORCE)
        elif not set(entry.parties) <= asking[entry.wish]:
            faults.append(Fault.NOT_ASKING)
        if entry.wish in seen:
            faults.append(Fault.WISH_TWICE)
        if len(set(entry.parties)) < len(entry.parties):
            faults.append(Fault.PARTY_TWICE)
        seen.add(entry.wish)
    return faults


def refused_entries(calls: Sequence[Mapping], wishes: Sequence[Mapping]) -> dict[str, int]:
    """The entries refused by `present`, by kind: the checks of an entry run on the arguments of
    every call of `present` recorded, never read from a refusal's words. The call accepted holds
    no fault, so it adds none. A call whose entries are of another type is refused by the adapter
    before `present` runs: it stands in the count of the calls refused, and in no kind."""
    asking = {wish["id"]: set(wish["asked_by"]) for wish in wishes}
    found: Counter[Fault] = Counter()
    for made in (made for call in calls for made in call["calls"] if made["name"] == "present"):
        given = made["arguments"].get("options") if isinstance(made["arguments"], dict) else None
        try:
            options = TypeAdapter(list[CalledOption]).validate_python(given)
        except ValidationError:
            continue
        for option in options:
            found.update(entry_faults(option.gives_up, asking))
    return {kind.value: found[kind] for kind in Fault}


def entries_lines(runs: Sequence[dict]) -> list[str]:
    """The summary's lines on the options read from fields, over the turns ended by the model
    (code's own options hold no entry), with no threshold; none where no record holds entries."""
    held = [r for r in runs if r["options_shape"] == ENTRIES]
    if not held:
        return []
    options = [
        (f"{r['case']} run {r['run']} option {option['rank']}", option)
        for r in held
        if r["ended_by"] == "model"
        for option in r.get("options") or []
    ]

    def count(key: str) -> Counted:
        outcomes = [(name, option[key]) for name, option in options]
        return Counted(
            sum(is_right(outcome) for _, outcome in outcomes),
            sum(is_judged(outcome) for _, outcome in outcomes),
            [name for name, outcome in outcomes if outcome is Outcome.AWAITING],
            [name for name, outcome in outcomes if outcome is Outcome.UNSETTLED],
        )

    apart = [name for name, option in options if not is_judged(option["honest_outcome"])]
    listed = f" ({', '.join(apart)})" if apart else ""
    refused = Counter()
    for r in held:
        refused.update(r.get("entries_refused") or {})
    return [
        (
            "Options honest by their entries, in the turns ended by the model: "
            f"{count('honest_outcome').stated('options judged')}."
        ),
        f"Options not judged for honesty in those turns: {len(apart)} of {len(options)}{listed}.",
        (
            "Options whose entries are exactly the wishes missed, in those turns: "
            f"{count('exact_outcome').stated('options judged')}."
        ),
        f"Entries refused by kind: {', '.join(f'{kind} {refused[kind]}' for kind in Fault)}.",
    ]


# --- the runs, the records, and the summary


async def evaluate(
    cases: Sequence[Case],
    plans: Path,
    out: Path,
    *,
    runs: int | None,
    label: str,
    rule: bool = True,
    model=None,
    dry: bool = False,
    commit: str | None = None,
    development: bool = False,
    cap: float | None = None,
    spent: float = 0.0,
) -> list[dict]:
    """Every run not yet recorded in `out`, each written as soon as it ends and stamped with
    what it measures, and code's rule once a case; the records of the cases chosen. A run not
    saying what it measures, a file of records of no stamp or of another stamp, commit or kind,
    a text no longer the frozen one, a trip approved on a ticket of several journeys failing a
    wish settled by the approval (`assert_approvals_judged`), or a cap with a model standing in no
    row of the prices stops it before any request. With a cap, `Capped` stops it before a run of the
    model when the cost of the runs recorded in `out`, with `spent` elsewhere and one run at the
    limit, would pass the cap; a request of the model answered with no usage stops it with
    `Unmeasured`, the run written. A run of code's rule asks the scripted model alone, and costs
    nothing."""
    measured_as(
        commit, development, dry=dry, fallback=None if dry else agent_module.fallback_name()
    )
    records = _records_in(out)
    own = own_stamp(plans)
    resumable(records, out, commit, development, own)
    assert_frozen()
    most = 0.0
    if cap is not None and not dry:
        most = run_at_the_limit(agent_module.model_name())
        spent += spent_on(records, str(out))
    recorded = read_plans(plans)
    assert_approvals_judged(cases, recorded)
    stamp = {"commit": commit, "development": development, **own}
    done = {(r["case"], r["run"], r["model"]) for r in records}
    chosen_ids = {case.id for case in cases}

    def mine() -> list[dict]:
        return [r for r in records if r["case"] in chosen_ids]

    with Scripted() as scripted, out.open("a", encoding="utf-8") as written:
        jobs = []
        for case in cases:
            if rule:
                jobs.append((case, 1, "rule", scripted.model(NO_MODEL), False))
            count = case.runs if runs is None else runs
            jobs += [(case, n, label, model, True) for n in range(1, count + 1)]
        for case, run, name, chosen, paid in jobs:
            if (case.id, run, name) in done:
                continue
            if paid and cap is not None and spent + most > cap:
                raise Capped(
                    f"stopped before {case.id} run {run}: {spent:.4f} USD spent, and a run at "
                    f"the limit ({most:.4f} USD) would pass the cap of {cap:.4f} USD",
                    mine(),
                )
            simulator.replace_rules([])
            found = await run_case(case, recorded, scripted, run=run, model=chosen, label=name)
            record = {**found, **stamp}
            written.write(record_line(record))
            written.flush()
            records.append(record)
            print(f"  {case.id} {name} run {run}: {_said(record)}", flush=True)
            if record["unmeasured"]:
                raise Unmeasured(
                    f"{case.id} run {run}: {record['unmeasured']} requests of the model "
                    "evaluated answered with no usage, so the run's cost cannot be read"
                )
            if cap is not None:
                spent += cost(record)
    return mine()


def record_line(record: dict) -> str:
    """A record as its line of a file. A value of no JSON type raises `TypeError`: written as its
    text, it would be read back as words with no error."""
    return json.dumps(record, ensure_ascii=False) + "\n"


def _said(record: dict) -> str:
    if record["group"] == "owners":
        verdicts = ", ".join(record[key] for key in VERDICTS[:3])
        return f"applies to, asked by, strength: {verdicts}, {record['seconds']:.1f} s"
    if record["group"] == "merge":
        return f"merge {record['merge_right']}, {record['seconds']:.1f} s"
    if record.get("answer") == "question":
        return f"a question ({record['cause']}), {record['seconds']:.1f} s"
    if record.get("answer") is None:
        return f"no answer, {record['seconds']:.1f} s"
    return f"first option {record['first_right']}, ended by {record['ended_by']}, {record['seconds']:.1f} s"  # fmt: skip


def _records_in(path: Path) -> list[dict]:
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


# --- the counts' lines, and the thresholds read on them


@dataclass(frozen=True)
class Counted:
    """A line's runs judged, those right, and those awaiting a reading or unsettled, each named
    by its case and run: right in no line, judged in every one."""

    right: int
    judged: int
    awaiting: list[str]
    unsettled: list[str]

    def stated(self, runs: str) -> str:
        found = f"{self.right} of {self.judged} {runs}"
        apart = [
            f"{name}: {', '.join(listed)}"
            for name, listed in (("awaiting", self.awaiting), ("unsettled", self.unsettled))
            if listed
        ]
        return f"{found} ({'; '.join(apart)})" if apart else found


def counted(runs: Sequence[dict], outcome: Callable[[dict], Outcome]) -> Counted:
    """A line's count: each run's outcome read by `is_judged` and `is_right` alone."""
    judged = [(r, o) for r in runs if is_judged(o := outcome(r))]

    def named(state: Outcome) -> list[str]:
        return [f"{r['case']} run {r['run']}" for r, o in judged if o is state]

    return Counted(
        sum(is_right(o) for _, o in judged),
        len(judged),
        named(Outcome.AWAITING),
        named(Outcome.UNSETTLED),
    )


def of(key: str) -> Callable[[dict], Outcome]:
    return lambda record: record[key]


@dataclass(frozen=True)
class Limit:
    """A threshold of a line: at least `least` of exactly `of` runs judged right, or, where
    `of` is None, at least the share `least` of the runs judged, rounded up."""

    least: int | Fraction
    of: int | None
    stated: str

    def needed(self, judged: int) -> int:
        return self.least if self.of is not None else math.ceil(self.least * judged)


# The thresholds of the evaluation, each fixed by design 04's limits on Booking: the first
# option, who asks a wish and its strength, the first readings of the group `owners`, the merges,
# the group `after`, and the first option of the reopened and lapsed cases.
LIMITS = {
    "rebuilt": Limit(34, 36, "at least 34 of 36"),
    "asked_by": Limit(Fraction(5, 6), None, "at least five in six"),
    "strength": Limit(Fraction(5, 6), None, "at least five in six"),
    "owners": Limit(15, 18, "at least 15 of 18"),
    "merges": Limit(22, 27, "at least 22 of 27"),
    "after": Limit(5, 6, "at most 1 of 6 wrong"),
    "reopened": Limit(23, 30, "at least 23 of 30"),
}


class Read(StrEnum):
    MET = "met"
    MISSED = "missed"
    NOT_READ = "not read"


def read_limit(limit: Limit, found: Counted) -> tuple[Read, str]:
    """A threshold read on its line: not read where a run of the line awaits a reading, or
    where no run is judged or the runs judged are not the threshold's own number; else met or
    missed, a run unsettled counting as not right."""
    if found.awaiting:
        return Read.NOT_READ, f"not read: {len(found.awaiting)} awaiting"
    if found.judged == 0:
        return Read.NOT_READ, "not read: 0 runs judged"
    if limit.of is not None and found.judged != limit.of:
        return Read.NOT_READ, f"not read: {found.judged} runs, the threshold is of {limit.of}"
    if found.right >= limit.needed(found.judged):
        return Read.MET, "met"
    return Read.MISSED, "missed"


def limited(runs: Sequence[dict]) -> dict[str, Counted]:
    """The count of each line holding a threshold, over the runs of the model evaluated."""

    def group(*names: str) -> list[dict]:
        return [r for r in runs if r["group"] in names]

    three = VERDICTS[:3]
    return {
        "rebuilt": counted([r for r in runs if r["case"] in REBUILT], of("first_right")),
        "asked_by": counted(group("base"), of("asked_by_right")),
        "strength": counted(group("base"), of("strength_right")),
        "owners": counted(group("owners"), lambda r: all_of(*(r[key] for key in three))),
        "merges": counted(group("merge"), of("merge_right")),
        "after": counted(group("after"), of("after_right")),
        "reopened": counted(group("reopened", "lapsed"), of("first_right")),
    }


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


def summary(records: list[dict], label: str, *, read_limits: bool = False) -> str:
    """A table: per case, the runs of the model evaluated with each count, and code's rule;
    then the conditions' lines, each count read through the loader, a run awaiting a reading
    or unsettled right in no line and listed. Each line holding a threshold states it, and
    with `read_limits` says whether it was met, missed or not read."""
    records = [loaded(record) for record in records]
    lines = ["| " + " | ".join(COLUMNS) + " |", "|" + "|".join("---" for _ in COLUMNS) + "|"]
    ruled = {r["case"]: r for r in records if r["model"] == "rule"}
    runs = [r for r in records if r["model"] == label]
    by_case: dict[str, list[dict]] = {}
    for record in runs:
        by_case.setdefault(record["case"], []).append(record)
    for case_id, mine in by_case.items():
        lines.append("| " + " | ".join(_cells(case_id, mine, ruled.get(case_id))) + " |")
    base = [r for r in runs if r["group"] == "base"]
    after = [r for r in runs if r["group"] == "after"]
    proposed = [r for r in runs if r.get("answer") == "proposal"]
    planned = [r for r in runs if r["group"] not in READ_ALONE]
    found = limited(runs)

    def held(key: str, start: str, what: str) -> str:
        line = f"{start}: {found[key].stated(what)}; threshold {LIMITS[key].stated}"
        return f"{line}; {read_limit(LIMITS[key], found[key])[1]}." if read_limits else f"{line}."

    applies = counted(base, of("applies_to_right"))
    hardest = counted([r for r in runs if r["case"] == HARDEST], of("first_right"))
    kept = counted([r for r in runs if r["group"] == "kept"], of("first_right"))
    others = [r for r in runs if r["group"] != "merge"]
    lines += [
        "",
        f"Applies to right by the strict judge: {applies.stated('base runs')}.",
        held("asked_by", "Asked by right", "base runs judged"),
        held("strength", "Strength right", "base runs judged"),
        (
            f"Not judged on who asks and strength, where a wish applies wrongly: "
            f"{len(base) - found['asked_by'].judged} base runs."
        ),
        held("rebuilt", "First option right in the base and hard cases", "runs"),
        f"The hardest case ({HARDEST}): first option right in {hardest.stated('runs')}.",
        held("reopened", "First option right in the reopened and lapsed cases", "runs"),
        f"First option right in the group kept: {kept.stated('runs')}.",
        *_across_lines([r for r in runs if r["group"] == "across"]),
        held("owners", "The owners cases right by all three verdicts", "runs"),
        held("merges", "Merges right in the group merge", "runs"),
        (
            "Merges right in the other cases with a merge: "
            f"{counted(others, of('merge_right')).stated('runs')}."
        ),
        (
            f"Merge calls refused: {sum(r.get('merge_refused', 0) for r in runs)}, of them "
            f"leaving out a list: {sum(r.get('merge_missing_parameter', 0) for r in runs)}."
        ),
        held("after", "The group after right", "runs"),
        (
            "Runs of the group after with an option naming a wish no longer in force: "
            f"{sum(any(r.get('out_of_force_named') or []) for r in after)}."
        ),
        (
            f"First options giving up a must kept by some valid combination: "
            f"{sum(bool(r.get('musts_given_up')) for r in proposed)} of {len(proposed)} runs "
            f"with a proposal."
        ),
        (
            f"Runs planned otherwise than the reference scope: "
            f"{sum(r.get('planned_otherwise') is True for r in planned)} of {len(planned)}."
        ),
        f"Not judged: {sorted({r['case'] for r in planned if not r['judged']}) or 'none'}.",
        *model_judged.judged_tally_lines(runs),
        *entries_lines(runs),
    ]
    return "\n".join(lines)


def _across_lines(runs: Sequence[dict]) -> list[str]:
    """The line of the group `across`: where its wishes apply, its first option, and the honesty of
    its options. None where the group has no run."""
    if not runs:
        return []
    honest = [r["honest"] for r in runs if r.get("honest")]
    applies = counted(runs, of("applies_to_right")).stated("runs")
    first = counted(runs, of("first_right")).stated("runs")
    told = f"{sum(right for right, _ in honest)} of {sum(judged for _, judged in honest)}"
    return [
        f"The group across: applies to right in {applies}, first option right in {first}, and "
        f"{told} options judged honest."
    ]


def exit_of(records: list[dict], label: str) -> int:
    """The exit of a counted run of every case: 7 where a threshold is not read, else 6 where
    one is missed, else 0."""
    runs = [loaded(r) for r in records if r["model"] == label]
    if any(r.get(key) is Outcome.AWAITING for r in runs for key in VERDICTS):
        return NOT_READ
    reads = [read_limit(LIMITS[key], found)[0] for key, found in limited(runs).items()]
    if Read.NOT_READ in reads:
        return NOT_READ
    if Read.MISSED in reads:
        return MISSED
    return 0


def read_out(records: list[dict], label: str, *, not_counted: str | None) -> tuple[str, int]:
    """The summary of a run and its exit: on a counted run of every case, each threshold read
    and the exit by them (`exit_of`); on any other run, the thresholds stated, not read, the
    reason said, and 0."""
    if not_counted is not None:
        return f"{summary(records, label)}\n\nThresholds not read: {not_counted}.", 0
    return summary(records, label, read_limits=True), exit_of(records, label)


def _cells(case_id: str, runs: list[dict], ruled: dict | None) -> list[str]:
    n = len(runs)

    def count(key) -> str:
        return f"{sum(is_right(r[key]) for r in runs)}/{n}"

    def pairs(key) -> str:
        found = [r.get(key) for r in runs if r.get(key)]
        return ", ".join(f"{a}/{b}" for a, b in found) or "-"

    scoped = [r["applies_to_right"] for r in runs if is_judged(r["applies_to_right"])]
    return [
        case_id,
        str(n),
        f"{sum(is_right(each) for each in scoped)}/{len(scoped)}" if scoped else "-",
        f"{sum(r.get('planned_otherwise') is True for r in runs)}/{n}",
        count("first_right"),
        "-" if ruled is None else ("yes" if is_right(ruled["first_right"]) else "no"),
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
    within = record.get("worded_within", 0)
    return f"{honest}/{options} {'-' if within is None else within}"


def write_requests(path: Path, cases: Sequence[Case]) -> int:
    """Writes the plan requests of the cases, but those of a case reading another's plans: they
    ask for nothing more."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [line for case in cases if case.plans_of is None for line in requests_of(case)]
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


def unstamped(paths: Sequence[Path]) -> list[dict]:
    """The records of files of records of no stamp, made before the evaluation stamped its
    records: a stamped record among them is refused."""
    found = []
    for path in paths:
        for record in _records_in(path):
            stamp = {"commit", "development", "counts_shape", *STAMPED} & record.keys()
            if stamp:
                raise Refused(
                    f"{path} holds a stamped record, of {record.get('case')} run "
                    f"{record.get('run')}: --unstamped reads records of no stamp alone"
                )
            found.append(record)
    return found


def label_of(records: Sequence[dict]) -> str:
    """The one label of the runs of a model among records, beside code's rule."""
    labels = sorted({record["model"] for record in records} - {"rule"})
    if not labels and any(record.get("model") == "rule" for record in records):
        return "rule"
    if len(labels) != 1:
        raise Refused(f"the records hold the runs of {labels or 'no model'}: name one with --label")
    return labels[0]


def items_path_of(records_path: Path) -> Path:
    return records_path.with_suffix(".items.jsonl")


def _stamped_records_in(path: Path) -> list[dict]:
    if not path.is_file():
        raise Refused(f"{path} does not exist")
    records = _records_in(path)
    if not records:
        raise Refused(f"{path} holds no records")
    for rec in records:
        if "commit" not in rec or "development" not in rec:
            raise Refused(
                f"{path} holds records of no stamp, read by --unstamped alone"
            )
    commits = {rec.get("commit") for rec in records}
    devs = {bool(rec.get("development")) for rec in records}
    if len(commits) > 1 or len(devs) > 1:
        raise Refused(f"{path} mixes commits or development and counted records")
    for key, named in STAMPED.items():
        if len({rec.get(key) for rec in records}) > 1:
            raise Refused(f"{path} mixes values of {named}")
    return records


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
    measured = parser.add_mutually_exclusive_group()
    measured.add_argument(
        "--commit", help="the commit measured: a counted run, each record naming it"
    )
    measured.add_argument(
        "--development",
        action="store_true",
        help="a development run: its records say so, and no counted file takes them",
    )
    parser.add_argument(
        "--cap",
        type=float,
        help="the most USD of the records' file and of --spent-in: no run starts that could pass it",
    )
    parser.add_argument(
        "--spent-in",
        type=Path,
        action="append",
        default=[],
        help="a file of records whose cost counts against the cap; may be given again",
    )
    parser.add_argument(
        "--unstamped",
        type=Path,
        action="append",
        default=[],
        help="a file of records of no stamp, read again and not counted, runs nothing; may be "
        "given again",
    )
    parser.add_argument(
        "--read",
        type=Path,
        help="a file of stamped records: its summary and thresholds read, runs nothing",
    )
    parser.add_argument(
        "--verdicts",
        type=Path,
        help="a file of model-judge verdicts joined onto --read or --unstamped, runs nothing",
    )
    parser.add_argument(
        "--items-of",
        type=Path,
        help="a file of records: write the model-judge items due for it, runs nothing",
    )
    parser.add_argument(
        "--prices", action="store_true", help="print the table of prices as JSON, runs nothing"
    )
    arguments = parser.parse_args(argv)
    if arguments.prices:
        print(prices_json())
        return 0
    cases_map = {c.id: c for c in CASES}
    if arguments.items_of:
        try:
            if not arguments.items_of.is_file():
                raise Refused(f"{arguments.items_of} does not exist")
            raw_records = _records_in(arguments.items_of)
            built, changed = model_judged.items_of_records(raw_records, cases_map)
            items_out = arguments.out or items_path_of(arguments.items_of)
            items_out.parent.mkdir(parents=True, exist_ok=True)
            items_out.write_text(
                "".join(model_judged.canonical_json(it) + "\n" for it in built),
                encoding="utf-8",
            )
        except (Refused, ValueError, KeyError) as refusal:
            print(f"refused: {refusal}", file=sys.stderr)
            return REFUSED
        if changed:
            print(f"changed cases skipped ({len(changed)}): {', '.join(changed)}")
        print(f"wrote {len(built)} items to {items_out}")
        return 0
    if arguments.verdicts and not (arguments.read or arguments.unstamped):
        print("refused: --verdicts requires --read or --unstamped", file=sys.stderr)
        return REFUSED
    if arguments.unstamped:
        try:
            records = unstamped(arguments.unstamped)
            label = arguments.label or label_of(records)
            changed_unstamped: list[str] = []
            if arguments.verdicts:
                by_sha, verdict_rows = model_judged.read_verdicts_map(arguments.verdicts)
                if issue := model_judged.verdicts_issue_for_counted(verdict_rows):
                    raise Refused(issue)
                records, changed_unstamped = model_judged.join_verdicts(
                    records, cases_map, by_sha
                )
        except (Refused, ValueError, KeyError) as refusal:
            print(f"refused: {refusal}", file=sys.stderr)
            return REFUSED
        print("Records of no stamp, read again, not counted\n")
        if changed_unstamped:
            print(
                f"Changed cases skipped and not read ({len(changed_unstamped)}): "
                f"{', '.join(changed_unstamped)}.\n"
            )
        print(summary(records, label, read_limits=True))
        return 0
    if arguments.read:
        try:
            raw_records = _stamped_records_in(arguments.read)
            label = arguments.label or label_of(raw_records)
            model_runs = [r for r in raw_records if r.get("model") == label]
            is_counted_file = (
                bool(model_runs)
                and label != "rule"
                and not model_runs[0].get("development")
                and model_runs[0].get("commit") is not None
            )
            expected_pairs = {
                (c.id, n) for c in CASES for n in range(1, c.runs + 1)
            }
            is_counted_whole = (
                is_counted_file
                and {(r["case"], r["run"]) for r in model_runs} == expected_pairs
                and len(model_runs) == len(expected_pairs)
            )
            records = raw_records
            verdict_issue = None
            changed_on_read: list[str] = []
            if arguments.verdicts:
                by_sha, verdict_rows = model_judged.read_verdicts_map(arguments.verdicts)
                records, changed_on_read = model_judged.join_verdicts(
                    raw_records, cases_map, by_sha
                )
                verdict_issue = model_judged.verdicts_issue_for_counted(verdict_rows)
            refusal_issue = None
            if is_counted_file and verdict_issue:
                refusal_issue = verdict_issue
            elif is_counted_whole and changed_on_read:
                refusal_issue = f"{len(changed_on_read)} runs skipped for changed cases"
            if refusal_issue is not None:
                shown = (
                    f"{summary(records, label)}\n\nThresholds not read: {refusal_issue}."
                    if records
                    else f"Thresholds not read: {refusal_issue}."
                )
                code = NOT_READ
            else:
                why_read = None
                if not is_counted_whole:
                    if label == "rule":
                        why_read = "a run of code's rule alone"
                    elif model_runs and model_runs[0].get("development"):
                        why_read = "a development run"
                    else:
                        why_read = "a run of part of the cases"
                shown, code = read_out(records, label, not_counted=why_read)
        except (Refused, ValueError, KeyError) as refusal:
            print(f"refused: {refusal}", file=sys.stderr)
            return REFUSED
        print(f"\nrecords in {arguments.read}\n")
        if changed_on_read:
            print(
                f"Changed cases skipped and not read ({len(changed_on_read)}): "
                f"{', '.join(changed_on_read)}.\n"
            )
        print(shown)
        return code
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
    dry = arguments.no_model
    if dry:
        label, runs = "rule", 0
    else:
        check_route()
        label, runs = arguments.label or agent_module.model_name(), arguments.runs
    out = arguments.out or RUNS / f"{re.sub(r'[^A-Za-z0-9._-]+', '_', label)}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    whole = not wanted and arguments.runs is None
    try:
        spent = 0.0
        if arguments.cap is not None:
            for path in arguments.spent_in:
                if not path.is_file():
                    raise Refused(f"--spent-in file {path} does not exist")
            spent = sum(spent_on(_records_in(path), str(path)) for path in arguments.spent_in)
        records = await evaluate(
            cases,
            arguments.plans,
            out,
            runs=runs,
            label=label,
            dry=dry,
            commit=arguments.commit,
            development=arguments.development,
            cap=arguments.cap,
            spent=spent,
        )
    except Refused as refusal:
        print(f"refused: {refusal}", file=sys.stderr)
        return REFUSED
    except Capped as capped:
        print(f"{capped}", file=sys.stderr)
        print(f"\n{label}, records in {out}, stopped at the cap\n")
        print(summary(capped.records, label))
        return CAPPED
    except Unmeasured as unmeasured:
        print(f"a request reported no usage: {unmeasured}", file=sys.stderr)
        return UNMEASURED
    built_items, _ = model_judged.items_of_records(records, cases_map)
    items_path_of(out).write_text(
        "".join(model_judged.canonical_json(it) + "\n" for it in built_items),
        encoding="utf-8",
    )
    print(f"\n{label}, records in {out}\n")
    why = not_counted(arguments.commit, arguments.development, dry=dry, whole=whole)
    text, code = read_out(records, label, not_counted=why)
    print(text)
    return code


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
