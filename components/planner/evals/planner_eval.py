"""How often the Planner's real graph puts the right answer first, on the simulators' offers
and the model named by the environment.

Each case of `planner_cases.py` is a party's words about one item, with the rule of the
right answer and a judge in code. Before any model is asked, the evaluation fixes each case's
right answers by brute force over every candidate offered by the simulators for the item:
every way of flying the journeys built from every offer of the window (one ticket or several,
covering every journey once, by every way of dividing the journeys into tickets, each journey
departing three hours or more after the one before it lands, with no filter and no price
check), or every stay of every pair of dates. The ways of flying are the evaluation's own:
its own searches through the airline's client (every group of journeys on every combination of
its days, with no budget), its own product over the ways of dividing the journeys, its own
lining-up test, and its own reading of days and times from the segments, sharing no code with the
Planner's search or its candidates, so that the judges are an oracle of their own.
A case with no right answer, or with more than `most_right` of them, is rejected at the start.

Each run plans the item with the Planner's own graph, as the Planner runs it, against both
simulators, and records: the place of the first right answer in the plan, as its alternative
and its fare (first: the first fare of the first alternative; in the first ten, and in the
plan at all: any fare of those alternatives); where a right answer was lost when it is not
first (the plan holding no alternative, with the plan's reason in a field of its own, the search,
the hard filter, the price check, the cut, the ranking's answer unusable, or the ranking's order);
the predicates and order keys dropped as invalid; the model calls, each call's input and
output tokens where its usage was read, and the seconds. Each run's record is written as
one JSON line as soon as it is made, so a stopped evaluation is continued by running it again:
a case and run already in the file is not asked again. A file holding records of the reading
before a place named its fare is refused, so that two readings are never counted together,
and so is a file holding records written before the plan's reason for holding no alternative
had a field of its own.

The dry run asks no model: a scripted perfect model writes each case's translation as a
perfect reader would, and its ranking from the right answers themselves, each found in the
rows as sent to the ranking, naming the right answer's fare or rate plan by the code listed
for it. With it every case, a gem case included, must find its right answer first; one that
does not is a fault of the Planner's code or of the case. Chapter 2's gate runs it on every
case.

The gem cases (`planner_cases.GEMS`), chosen by `--set gems`, or by `--set all` with the
others, have right answers just outside the parties' liking or away from the cheapest,
each with more rows open than ranked: a cutoff at the liking, or the best rows by one
ordering, would lose them before the ranking. Chapter 2's gate checks that their dry run
makes the cut in each and finds every right answer first. `--set cases`, the default, runs
the others alone. Each record also holds the rows open after the hard filter and the price
check, before the cut.

The labelled cases (`planner_cases.LABELLED`), chosen by `--set labelled` alone and never by
`--set all`, hold wishes with a label of strength or judged across the whole. Most of them also
ask something of the plan as a whole (`PlanRule`): a choice of each group held with no liking
marked as broken, or a choice breaking a must standing nowhere. Each record holds that count
(`plan_right`: true, false, or null for a case asking nothing of the plan), read from the
plan's alternatives, their fares and their marks, never from the model's words. No threshold
reads the set, so a counted run of it says so and exits 0.

The flexible cases (`planner_cases.FLEXIBLE`), chosen by `--set flexible` alone, are flights of
three journeys or more, each with a window. Two of the three need more searches than the budget
of the Planner's search (`planner/search_plan.py`), and their own right answers are bought on days
within it. So they measure a plan made on a search cut short, by a model told so, and never what
the budget leaves out; the third, searched whole, is their control. No threshold reads this set
either. The case `planner_cases.RESIDUE` is in no set: its
right answer is bought on days past the budget, and Chapter 2's gate checks that the Planner loses
it at the search and says so in the plan's note.

Every record names its kind of run: the commit measured (`--commit`), or that it is a
development run (`--development`), never counted; a dry run names neither. It also names the
sha256 of the Planner's prompt files and of its typed answers, each asserted equal to the
freeze (`PROMPTS_SHA256`, `ANSWERS_SHA256`) before any request, and the value of
PLANNER_RANK_ROWS. A run on a model in use naming neither, or setting a fallback model, is
refused before any request; so is a file of records of other texts, of another kind of run,
of another commit, model or value of PLANNER_RANK_ROWS, or of no stamp (a record written
before these guards). `--unstamped` reads a file of records of no stamp again, never counted.

With `--cap`, the evaluation sums the cost of the runs recorded in the file and in each file
of `--spent-in`, each call priced by its record's model and the tier of its input tokens
(`PRICES`), a call failed with no usage read at its cost at the limit; it stops before an
item when that sum and one item at the limit (`item_at_the_limit`) would pass the cap. A run
given a cap on a model of no row of `PRICES` is refused before any request. A call answered
with no usage stops the run, its record written, since its cost cannot be read. `--prices`
prints the table of prices as canonical JSON.

The thresholds (`THRESHOLDS`) are read on every case of a set, three runs a case: the right
answer first in at least 95 of the 111 runs of the 37 cases and in the plan in at least 110,
and the right answer of the six gem cases in the first ten in at least 15 of 18. `--against`
reads this run against a counted run of the same day (`AGAINST`): first place at most 3 of 111
runs lower, and the gem cases in the first ten at most 2 of 18 lower. A counted run of every
case of its set exits 6 where a threshold is missed, and 7 where one cannot be read (a case
rejected, or a run missing). A development run, a dry run and a run of a part of the cases
read no threshold and exit 0. The other exits: 2, refused before any request; 3, stopped at
the cap; 5, a call answered with no usage.

Run inside the Planner's image, with both simulators running and reached at AIRLINE_URL and
HOTEL_INVENTORY_URL:

    python evals/planner_eval.py --set all --runs 3 --commit <the commit measured> --cap 0.50
    python evals/planner_eval.py --set all --runs 3 --commit <commit> --against runs/<base>.jsonl
    python evals/planner_eval.py --runs 2 --development --cases C1-price-over-day-no-stops
    python evals/planner_eval.py --unstamped runs/<records of no stamp>.jsonl
    python evals/planner_eval.py --dry-run
    python evals/planner_eval.py --dry-run --set gems
    python evals/planner_eval.py --dry-run --set labelled
    python evals/planner_eval.py --dry-run --set flexible
    python evals/planner_eval.py --prices

A count is comparable only with another count from the same day, on the same build: a
model's reading of a borderline case drifts from day to day.
"""

import argparse
import asyncio
import contextvars
import hashlib
import itertools
import json
import math
import os
import re
import sys
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from pathlib import Path

from agentic_eda.envelope import ContextAttributes
from planner import prompts, settings, stays, suppliers_clients
from planner.facts import Row
from planner.funnel import flights_funnel, stays_funnel
from planner.graph import build_graph
from planner.ranking import RANKED_AT_MOST, Ranking, ranking_for, read_ranking
from planner.specialists import FLIGHTS, STAYS
from planner.stays import Stays
from planner.suppliers import FlightOffer, HotelOffer
from planner.wishes import Translation
from planner_cases import (
    CASES,
    FLEXIBLE,
    GEMS,
    ITEMS,
    LABELLED,
    RESIDUE,
    Case,
    Flown,
    Item,
    PlanRule,
    Way,
    candidate_ids,
    flown,
    wishes,
    stay_ids,
    total,
)
from travel_agency.event_types import PLAN_REQUESTED
from travel_agency.events.planning import OriginDestination, PlanRequested

MOST_RIGHT_SHARE = 0.02  # a case is rejected with right answers above this share of its candidates
MOST_RIGHT_AT_LEAST = 8  # ... and above this number, so that a small item keeps a few
RUNS = Path(__file__).with_name("runs")  # where the records are written by default
# Each prompt of the Planner, by its name: its step, and the kind of the lines sent with it
PROMPTS = {
    FLIGHTS.translate: ("translate", "flights"),
    FLIGHTS.rank: ("rank", "flights"),
    STAYS.translate: ("translate", "stays"),
    STAYS.rank: ("rank", "stays"),
}

# the least time from a journey's landing to the next journey's departure
STOPOVER = timedelta(hours=3)
AT_ONCE = 8  # the most searches of the airline in flight at once
# The sets of cases open to `--set`. The labelled and the flexible cases are chosen by their own
# names alone: no threshold reads them, and `all` stays the cases read by the thresholds.
SETS = {
    "cases": CASES,
    "gems": GEMS,
    "all": CASES + GEMS,
    "labelled": LABELLED,
    "flexible": FLEXIBLE,
}
# Every case, of a set or of none
BY_ID = {case.id: case for cases in [*SETS.values(), [RESIDUE]] for case in cases}


class Step(StrEnum):
    """The step losing the right answers of a run not putting one first, in the Planner's
    order; a record holds its value, and a value naming no step is an error."""

    NO_ALTERNATIVE = "no alternative"  # the plan's reason in the record's `unavailable_reason`
    SEARCH = "search"  # every right answer has a ticket not among the offers found
    HARD_FILTER = "hard filter"
    PRICE_CHECK = "price check"
    CUT = "cut"
    RANKING_UNUSABLE = "ranking unusable"
    RANKING_ORDER = "ranking order"


def most_right(candidates: int) -> int:
    """The most right answers a case may have among its candidates."""
    return max(MOST_RIGHT_AT_LEAST, math.floor(MOST_RIGHT_SHARE * candidates))


def chosen(name: str, ids: list[str] | None = None) -> list[Case]:
    """The cases of the set named by `--set`, or of them only those with an id in `ids`; an id
    of no case of the set raises a LookupError."""
    cases = SETS[name]
    unknown = [case_id for case_id in ids or [] if case_id not in {case.id for case in cases}]
    if unknown:
        raise LookupError(f"no case named {', '.join(unknown)} in the set {name}")
    return [case for case in cases if not ids or case.id in ids]


# The guards: the freeze, the kind of a run, and the cost cap


class Refused(Exception):
    """A run refused before any request: a text no longer the frozen one, a run not saying what
    it measures, a file of records not continued by the run, or a model of no price."""


class Capped(Exception):
    """The evaluation stopped before an item that could pass the cap, with the records so far."""

    def __init__(self, said: str, records: list[dict]) -> None:
        super().__init__(said)
        self.records = records


class Unmeasured(Exception):
    """A call of the model answered with no usage: its cost cannot be read, and is never taken
    as zero. The run's record is written."""


# The freeze: the sha256 of the Planner's prompt files at the version in use (each file's text
# by its name) and of the JSON schema of each typed answer handed to the model, each in
# canonical JSON. Both are set anew at each change of a prompt or of an answer's class, and the
# evaluation measures those texts alone. PLANNER_RANK_ROWS is stamped on each record beside
# them, and not frozen: a file holds the runs of one value.
PROMPTS_SHA256 = "5b708db19869b3aacc17d5fbaae1f13613a7595bae1907c0c490c6f834245058"
ANSWERS_SHA256 = "6086b753b2f4aca52eb766664ff79e4d237f35e86041ee87ed620b6706920b32"
FROZEN = {"prompts_sha256": PROMPTS_SHA256, "answers_sha256": ANSWERS_SHA256}
CHECKSUMMED = {"prompts_sha256": "prompts", "answers_sha256": "typed answers"}
SHOWN = ("R01a", "R01b")  # two codes standing for the codes shown to a ranking, in its schema
# A record's stamp beside its counts: the commit measured or that it is a development run (a
# dry run names neither), and the checksums of the texts measured.
STAMP = ("commit", "development", *FROZEN)
COMMIT = re.compile(r"[0-9a-f]{40}")
DRY_RUN = "dry run"  # the model named by a dry run's records


def prompt_files() -> dict[str, str]:
    """The text of each prompt file of the Planner at the version in use, by its name."""
    version = os.environ.get("PROMPT_VERSION", "v1")
    folder = Path(prompts.__file__).parent
    return {path.name: path.read_text(encoding="utf-8") for path in folder.glob(f"*.{version}.md")}


def answer_schemas() -> dict[str, dict]:
    """The JSON schema of each typed answer as handed to the model: the translation's, and the
    ranking's as built for a call (`ranking_for`), on two codes standing for those shown."""
    return {
        "translation": Translation.model_json_schema(),
        "ranking": ranking_for(list(SHOWN)).model_json_schema(),
    }


def _sha256(value) -> str:
    written = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(written.encode()).hexdigest()


def checksums() -> dict[str, str]:
    """The sha256 of the prompts in use and of the typed answers, by their keys in a record."""
    return {"prompts_sha256": _sha256(prompt_files()), "answers_sha256": _sha256(answer_schemas())}


def assert_frozen() -> None:
    """Refuse to run where the prompt version, a prompt or a typed answer differs from the
    freeze, the first checksum differing named."""
    version = os.environ.get("PROMPT_VERSION", "v1")
    if version != "v1":
        raise Refused(f"the prompt version {version} is not the frozen v1")
    for key, now in checksums().items():
        if now != FROZEN[key]:
            raise Refused(f"the {CHECKSUMMED[key]}' sha256 is {now}, not the frozen {FROZEN[key]}")


def measured_as(commit: str | None, development: bool, dry: bool, fallback: str | None) -> None:
    """Refuse a run not naming its kind: a run on a model in use is counted, its
    records naming the commit measured, or is a development run, never counted; a dry run is
    neither. A run on a model in use sets no fallback model: a call falling back is answered by
    another model, and a count of the fallback's is no count of the model in use."""
    if dry:
        if commit is not None or development:
            raise Refused("a dry run names no commit and is no development run")
        return
    if fallback is not None:
        raise Refused(
            f"a run on a model in use sets no fallback model, and {fallback} is set "
            "(PLANNER_FALLBACK_MODEL or LLM_FALLBACK_MODEL)"
        )
    if commit is None and not development:
        raise Refused(
            "a run on a model in use names the commit measured (--commit) or is a development "
            "run (--development)"
        )
    if commit is not None and not COMMIT.fullmatch(commit):
        raise Refused(f"the commit measured {commit!r} is no commit id of 40 hexadecimal digits")


def stamped(record: dict) -> bool:
    """Whether a record names its kind of run and its texts; one written before the guards does
    not."""
    return all(key in record for key in STAMP)


def kind_of(record: dict) -> str:
    """A stamped record's kind of run: counted, development, or dry."""
    return "counted" if record["commit"] else "development" if record["development"] else "dry"


def resumable(
    records: list[dict],
    out: Path,
    commit: str | None,
    development: bool,
    own: dict[str, str],
    model: str,
    rank_rows: int,
) -> None:
    """Refuse a file of records not continued by the run, before any request. A file holds the
    runs of one kind, one commit, one model, one value of PLANNER_RANK_ROWS and one set of
    texts: a record of no stamp, of other texts (`own`), of another model or value, of another
    kind of run, or of another commit is refused, naming the record."""
    kind = "counted" if commit else "development" if development else "dry"
    for record in records:
        named = f"its record of {record.get('case')} run {record.get('run')}"
        if not stamped(record):
            raise Refused(
                f"{out} holds records of no stamp ({named} names no commit and no checksum), "
                "read again only through --unstamped: record into another file (--out)"
            )
        changed = [
            f"the {CHECKSUMMED[key]}: {record[key]} recorded, {now} now"
            for key, now in own.items()
            if record[key] != now
        ]
        if changed:
            raise Refused(
                f"{out} holds a record of other texts, and a file is resumed by runs of its own "
                f"texts alone: {named} names another sha256 of {'; of '.join(changed)}. "
                "Record into another file (--out), or delete this one"
            )
        if record["model"] != model:
            raise Refused(f"{out} holds a record of another model: {named} names {record['model']}")
        if record["rank_rows"] != rank_rows:
            raise Refused(
                f"{out} holds a record of another PLANNER_RANK_ROWS: {named} names "
                f"{record['rank_rows']}, and this run ranks {rank_rows}"
            )
        if kind_of(record) != kind:
            raise Refused(f"{out} holds {kind_of(record)} records, never resumed by a {kind} run")
        if kind == "counted" and record["commit"] != commit:
            raise Refused(f"{out} holds records of another commit: {record['commit']}")


@dataclass(frozen=True)
class Tier:
    """A price tier of a model, in USD a million input and output tokens, for a request of at
    most `up_to_input_tokens` input tokens (None: of any number)."""

    input_usd: float
    output_usd: float
    up_to_input_tokens: int | None


# The price of each model's route, tier by tier: a request passing a tier's bound in input
# tokens is priced whole at the tier above. A run given a cap on a model of no row is refused;
# a local model takes a row of its own at zero, written by the person running it. The same table
# stands in each evaluation's runner, and `--prices` prints it as canonical JSON.
PRICES: dict[str, tuple[Tier, ...]] = {
    "anthropic/claude-haiku-5-5": (Tier(0.10, 0.50, 100_000), Tier(0.50, 2.50, None)),
    "anthropic/claude-sonnet-5-5": (Tier(2.00, 10.00, None),),
}
# About the most input tokens of one call: the most measured for an item's two calls together
# (76,531, on Claude Haiku 5.5 with 60 rows ranked), taken for each call. With each
# prompt's most output tokens (`prompts.OUTPUT_TOKENS`), it prices a call at the limit: kept free
# before each item, and taken for a call failed with no usage read.
REQUEST_INPUT_TOKENS = 80_000


def prices_json() -> str:
    """The table of prices as canonical JSON: by route, each tier's prices and bound."""
    table = {route: [asdict(tier) for tier in tiers] for route, tiers in PRICES.items()}
    return json.dumps(table, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def priced(model: str) -> tuple[Tier, ...]:
    """The model's tiers; a model of no row is refused."""
    if model not in PRICES:
        raise Refused(
            f"the model {model} stands in no row of the prices (PRICES), so no cap prices it"
        )
    return PRICES[model]


def request_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    """One request's cost in USD, at the model's price for the tier of its input tokens."""
    tiers = priced(model)
    tier = next(
        t for t in tiers if t.up_to_input_tokens is None or input_tokens <= t.up_to_input_tokens
    )
    return (input_tokens * tier.input_usd + output_tokens * tier.output_usd) / 1_000_000


def call_at_the_limit(model: str, prompt: str) -> float:
    """A call's cost at the limit, on the model: its prompt's most output tokens."""
    return request_cost(model, REQUEST_INPUT_TOKENS, prompts.OUTPUT_TOKENS[prompt])


def item_at_the_limit(model: str) -> float:
    """An item's cost at the limit, on the model: its kind's two calls, each at the limit."""
    by_kind: dict[str, list[str]] = {}
    for name, (_, kind) in PROMPTS.items():
        by_kind.setdefault(kind, []).append(name)
    return max(sum(call_at_the_limit(model, name) for name in names) for names in by_kind.values())


def call_cost(model: str, call: dict) -> float | None:
    """A recorded call's cost: by its tokens where its usage was read, at the limit where it
    failed with none read; None where it was answered with no usage."""
    if call["usage_read"]:
        return request_cost(model, call["input_tokens"], call["output_tokens"])
    if call["failed"]:
        return call_at_the_limit(model, call["prompt"])
    return None


def spent_on(records: list[dict], where: str) -> float:
    """The cost of the runs recorded, each call at its record's model's price: a record of no
    stamp, or of a model of no price, is refused, and a run whose cost cannot be read stops the
    evaluation before any request."""
    total = 0.0
    for record in records:
        named = f"{where} holds {record.get('case')} run {record.get('run')}"
        if not stamped(record):
            raise Refused(f"{named}, of no stamp, with no usage recorded by call")
        costs = [call_cost(record["model"], call) for call in record["requests"]]
        if None in costs:
            raise Unmeasured(f"{named}, answered with no usage, so its cost cannot be read")
        total += sum(costs)
    return total


# The thresholds, ruled: each read on every case of its set, three runs a case
RUNS_COUNTED = 3


@dataclass(frozen=True)
class Threshold:
    name: str
    key: str  # the record's count
    cases: str  # the set of the runs read
    at_least: int

    @property
    def of(self) -> int:
        return len(SETS[self.cases]) * RUNS_COUNTED


@dataclass(frozen=True)
class Against:
    """A count of a run read against the same count of a baseline's run of the same day."""

    name: str
    key: str
    cases: str
    at_most_lower: int

    @property
    def of(self) -> int:
        return len(SETS[self.cases]) * RUNS_COUNTED


THRESHOLDS = (
    Threshold("the right answer first", "first", "cases", 95),
    Threshold("the right answer in the plan", "in_plan", "cases", 110),
    Threshold("the gem cases' right answer in the first ten", "in_first_ten", "gems", 15),
)
AGAINST = (
    Against("the right answer first", "first", "cases", 3),
    Against("the gem cases' right answer in the first ten", "in_first_ten", "gems", 2),
)


@dataclass(frozen=True)
class Line:
    """A threshold read: met, missed, or not read (None) where the runs are not whole."""

    key: str
    right: int
    runs: int
    of: int
    met: bool | None
    said: str


def _runs_of(records: list[dict], cases: str) -> tuple[list[dict], bool]:
    """The runs of the set's cases, and whether they are every case's three runs."""
    ids = {case.id for case in SETS[cases]}
    runs = [r for r in records if r["case"] in ids]
    wanted = sorted((i, n) for i in ids for n in range(1, RUNS_COUNTED + 1))
    return runs, sorted((r["case"], r["run"]) for r in runs) == wanted


def _applies(cases: str, chosen_set: str) -> bool:
    return {c.id for c in SETS[cases]} <= {c.id for c in SETS[chosen_set]}


def _read(met: bool | None) -> str:
    return "not read: not every case's three runs" if met is None else "met" if met else "missed"


def threshold_lines(records: list[dict], chosen_set: str) -> list[Line]:
    """Each threshold of a set within the set chosen, read on its runs. A count is a boolean of
    the record, decided by code when the run ends, so none is pending."""
    lines = []
    for t in (t for t in THRESHOLDS if _applies(t.cases, chosen_set)):
        runs, whole = _runs_of(records, t.cases)
        right = sum(r[t.key] for r in runs)
        met = right >= t.at_least if whole else None
        said = f"{t.name}: {right} of {len(runs)}, at least {t.at_least}: {_read(met)}"
        lines.append(Line(t.key, right, len(runs), t.of, met, said))
    return lines


def against_lines(records: list[dict], baseline: list[dict], where: Path, chosen_set: str) -> list[Line]:  # fmt: skip
    """Each count of AGAINST, read against the baseline's: at most so many runs lower."""
    lines = []
    for a in (a for a in AGAINST if _applies(a.cases, chosen_set)):
        (runs, whole), (base, base_whole) = _runs_of(records, a.cases), _runs_of(baseline, a.cases)
        right, base_right = sum(r[a.key] for r in runs), sum(r[a.key] for r in base)
        lower = base_right - right
        met = lower <= a.at_most_lower if whole and base_whole else None
        said = (
            f"{a.name}: {right} of {len(runs)} against {base_right} of {len(base)} in {where}: "
            f"{lower} lower, at most {a.at_most_lower}: {_read(met)}"
        )
        lines.append(Line(a.key, right, len(runs), a.of, met, said))
    return lines


def baseline_in(path: Path) -> list[dict]:
    """The records of a baseline: a counted run, every record stamped."""
    records = records_in(path)
    if not all(stamped(r) for r in records):
        raise Refused(f"{path} holds records of no stamp, never a baseline: --unstamped reads them")
    if any(kind_of(r) != "counted" for r in records):
        raise Refused(f"{path} holds records of no counted run, never a baseline")
    return records


def verdict(lines: list[Line], not_counted: str | None, chosen_set: str) -> tuple[int, str]:
    """The exit code and its sentence: 0 where a run is not counted, where no threshold reads
    the set or where every threshold is met, 7 where one is not read, and 6 where one is
    missed."""
    if not_counted is not None:
        return 0, f"thresholds not read: {not_counted}"
    if not lines:
        return 0, f"no threshold reads the set {chosen_set}"
    if any(line.met is None for line in lines):
        return 7, "thresholds not read: the runs of a set are not every case's three runs"
    if not all(line.met for line in lines):
        return 6, "a threshold missed"
    return 0, "every threshold met"


# The right answers, fixed by code before any model is asked


@dataclass
class Fixed:
    right: set[tuple[str, ...]]  # each right answer by its offers' ids
    candidates: int  # every candidate of the item
    signatures: list["Signature"]  # the right answers as a ranking's row shows them, cheapest first
    codes: dict[str, str]  # a stay's hotels by name: their codes in the schema
    # What the case asks of the plan as a whole (`PlanRule`), each choice by its offers' ids: a
    # choice of each group held, and none of `never`. Both empty: the case asks nothing of it.
    holds: tuple[frozenset[tuple[str, ...]], ...] = ()
    never: frozenset[tuple[str, ...]] = frozenset()
    # Flights: each right answer's tickets, each by its journeys and their days, for a reading of
    # what the Planner's search covers
    tickets: dict[tuple[str, ...], set[tuple[tuple[int, ...], tuple[date, ...]]]] = field(
        default_factory=dict
    )


@dataclass(frozen=True)
class Signature:
    """A right answer as a ranking's row shows it: its row, its variant's label, its total in
    cents, and its tickets (None for a stay, or for flights of one journey). Each choice of a
    line sent to the ranking is read as one too (`read_line`)."""

    row: tuple[str, ...]
    label: str
    cents: int
    tickets: int | None


def request_of(case: Case) -> PlanRequested:
    """The case's plan request, as the Planner's activator hands it: its event id is the
    case's id."""
    item = ITEMS[case.item]
    return PlanRequested(
        wanted=item.wanted,
        adults=item.adults,
        children=[],
        price=case.price,
        wishes=wishes(case.wishes),
        attributes_=ContextAttributes(id=case.id, type=PLAN_REQUESTED, source="PlannerEvaluation"),
    )


# The ways of flying, the evaluation's own


def window(journey: OriginDestination) -> list[date]:
    first = journey.departure_date - timedelta(days=journey.days_before or 0)
    return [
        first + timedelta(days=n)
        for n in range((journey.days_before or 0) + (journey.days_after or 0) + 1)
    ]


def partitions(journeys: int) -> list[tuple[tuple[int, ...], ...]]:
    """Every way of dividing the journeys into groups, each group in travel order and the
    groups in order of their first journey."""
    found: list[tuple[tuple[int, ...], ...]] = [()]
    for k in range(journeys):
        found = [
            grown
            for split in found
            for grown in [
                *(split[:g] + (split[g] + (k,),) + split[g + 1 :] for g in range(len(split))),
                split + ((k,),),
            ]
        ]
    return found


async def offers_of(
    request: PlanRequested, groups: list[tuple[int, ...]]
) -> dict[tuple[int, ...], list[FlightOffer]]:
    """Every offer of each group still valid, as the airline's client returns it: a journey's
    one-way offers on each day of its window, and a group's offers covering exactly its
    journeys on each combination of their days in travel order."""
    airline = suppliers_clients.airline()
    journeys = request.wanted.journeys
    party = (request.adults, request.children)
    at_once = asyncio.Semaphore(AT_ONCE)

    def on(journey: OriginDestination, day: date) -> OriginDestination:
        return OriginDestination(
            origin=journey.origin, destination=journey.destination, departure_date=day
        )

    async def asked(question):
        async with at_once:
            return await question

    def questions(group: tuple[int, ...]) -> list:
        if len(group) == 1:
            return [
                airline.search(on(journeys[group[0]], day), *party)
                for day in window(journeys[group[0]])
            ]
        days = [
            c
            for c in itertools.product(*(window(journeys[k]) for k in group))
            if list(c) == sorted(c)
        ]
        return [
            airline.search_return([on(journeys[k], day) for k, day in zip(group, c)], *party)
            for c in days
        ]

    answers = await asyncio.gather(
        *(asyncio.gather(*(asked(q) for q in questions(group))) for group in groups)
    )
    now = datetime.now(UTC)
    return {
        group: [
            o
            for found in answer
            for o in found
            if len(o.itineraries) == len(group) and o.valid_until > now
        ]
        for group, answer in zip(groups, answers)
    }


def apart(earlier: Flown, later: Flown) -> bool:
    """The later journey departs three hours or more after the earlier lands."""
    return later.departs - earlier.arrives >= STOPOVER


def ways(
    journeys: int,
    offers: dict[tuple[int, ...], list[FlightOffer]],
    firm: Callable[[Flown], bool] | None = None,
) -> list[Way]:
    """Every way of flying the journeys: for every way of dividing them into groups, every
    choice of one offer a group, each journey three hours or more after the one before. With
    `firm`, every way with each of its journeys passing it: an offer with a journey not passing
    is left out before the offers are combined."""
    read = {
        group: [
            legs
            for offer in found
            for legs in [
                tuple(flown(k, offer, itinerary) for k, itinerary in zip(group, offer.itineraries))
            ]
            if firm is None or all(map(firm, legs))
        ]
        for group, found in offers.items()
    }
    found: list[Way] = []
    for split in partitions(journeys):

        def choose(g: int, taken: dict[int, Flown], bought: tuple):
            if g == len(split):
                legs = tuple(taken[k] for k in range(journeys))
                found.append(
                    Way(
                        legs,
                        tuple(o for o in bought),
                        split,
                        sum(int(o.price.amount * 100) for o in bought),
                    )
                )
                return
            for legs in read.get(split[g], []):
                placed = dict(taken)
                fits = True
                for leg in legs:
                    before, after = placed.get(leg.journey - 1), placed.get(leg.journey + 1)
                    if (before and not apart(before, leg)) or (after and not apart(leg, after)):
                        fits = False
                        break
                    placed[leg.journey] = leg
                if fits:
                    choose(g + 1, placed, (*bought, legs[0].offer))

        choose(0, {}, ())
    return found


async def candidates(
    item: Item, request: PlanRequested, firm: Callable[[Flown], bool] | None = None
) -> list:
    """Every candidate of the item as offered by the simulators, with no budget of searches, no
    bound, no price check, and no filter but a case's test of one journey's flights (`Case.firm`):
    the ways of flying, the evaluation's own, or every stay of the range."""
    if item.kind == "flights":
        journeys = len(request.wanted.journeys)
        groups = list(dict.fromkeys(group for split in partitions(journeys) for group in split))
        return ways(journeys, await offers_of(request, groups), firm)
    found = await stays.search(suppliers_clients.hotels(), request)
    now = datetime.now(UTC)
    return [offer for offer in found.offers if offer.valid_until > now]


def ids_of(candidate) -> tuple[str, ...]:
    """A way of flying (the judges' or the Planner's own candidate) or a stay, by its offers'
    ids."""
    return stay_ids(candidate) if isinstance(candidate, HotelOffer) else candidate_ids(candidate)


def label(fares: tuple[str, ...]) -> str:
    """A variant's name as a ranking's line shows it: one fare for every journey, or each
    journey's fare."""
    if len(set(fares)) == 1:
        return fares[0]
    if len(fares) == 2:
        return f"{fares[0]} out, {fares[1]} back"
    return ", ".join(f"journey {n} {fare}" for n, fare in enumerate(fares, start=1))


def signature(item: Item, candidate, codes: dict[str, str]) -> Signature:
    """A right answer as a ranking's row shows it: for flights, each journey's day, flight
    numbers, airport, and time of takeoff; for a stay, its dates and its hotel's code."""
    if isinstance(candidate, Way):
        row = tuple(
            (
                f"{leg.day.isoformat()} "
                f"{'+'.join(s.carrier + s.number for s in leg.itinerary.segments)} "
                f"{leg.itinerary.segments[0].origin} {leg.departs:%H:%M}"
            )
            for leg in candidate.legs
        )
        tickets = candidate.tickets if len(candidate.legs) > 1 else None
        return Signature(
            row, label(tuple(leg.fare for leg in candidate.legs)), candidate.total, tickets
        )
    row = (candidate.check_in.isoformat(), candidate.check_out.isoformat(), codes[candidate.hotel])
    return Signature(row, candidate.rate_plan, total(candidate), None)


async def fix(cases: list[Case]) -> tuple[dict[str, Fixed], dict[str, str]]:
    """Each case's right answers, and the cases rejected with the reason."""
    found: dict[tuple[str, Callable | None], list] = {}  # by the item and the case's `firm`
    fixed, rejected = {}, {}
    for case in cases:
        item = ITEMS[case.item]
        request = request_of(case)
        read = (case.item, case.firm)
        if read not in found:
            found[read] = await candidates(item, request, case.firm)
        every = found[read]
        asked = (
            (request.wanted.check_in, request.wanted.check_out)
            if item.kind == "stays"
            else tuple(j.departure_date for j in request.wanted.journeys)
        )
        right = sorted(case.judge(every, asked, case.price), key=lambda c: (total(c), ids_of(c)))
        if not right:
            rejected[case.id] = "no right answer among the candidates"
            continue
        if len(right) > most_right(len(every)):
            rejected[case.id] = (
                f"{len(right)} right answers of {len(every)} candidates, "
                f"more than {most_right(len(every))}"
            )
            continue
        rule = PlanRule() if case.plan_rule is None else case.plan_rule(every)
        if not all(rule.holds) or rule.never == []:
            rejected[case.id] = "a choice asked of the plan is not among the candidates"
            continue
        codes = Stays(request, every).codes if item.kind == "stays" else {}
        fixed[case.id] = Fixed(
            {ids_of(c) for c in right},
            len(every),
            [signature(item, c, codes) for c in right],
            codes,
            tuple(frozenset(map(ids_of, group)) for group in rule.holds),
            frozenset(map(ids_of, rule.never or [])),
            {ids_of(c): tickets_of(c) for c in right} if item.kind == "flights" else {},
        )
    return fixed, rejected


def tickets_of(way: Way) -> set[tuple[tuple[int, ...], tuple[date, ...]]]:
    """A way's tickets, each by its journeys and the day of each."""
    return {(group, tuple(way.legs[k].day for k in group)) for group in way.split}


# The model's calls, recorded


_calls: contextvars.ContextVar[list | None] = contextvars.ContextVar("calls", default=None)


def _record_usage() -> None:
    """Wraps the Planner's one call of LiteLLM, so that each answer's tokens are recorded, and
    whether its usage was read: an answer with no usage, or with no input token, has none read,
    and its tokens are never taken as zero."""
    litellm = prompts.litellm
    if getattr(litellm.acompletion, "recorded", False):
        return
    original = litellm.acompletion

    async def acompletion(**arguments):
        response = await original(**arguments)
        calls = _calls.get()
        usage = getattr(response, "usage", None)
        input_tokens = getattr(usage, "prompt_tokens", 0) or 0
        if calls:
            calls[-1]["usage_read"] = input_tokens > 0
            if input_tokens > 0:
                calls[-1]["input_tokens"] = input_tokens
                calls[-1]["output_tokens"] = getattr(usage, "completion_tokens", 0) or 0
        return response

    acompletion.recorded = True
    litellm.acompletion = acompletion


def recording(ask: Callable) -> Callable:
    """The Planner's `ask`, each call recorded with its answer, its seconds, and its tokens."""

    async def recorded(name: str, answer: type, **variables):
        calls = _calls.get()
        call = {
            "prompt": name,
            "input_tokens": 0,
            "output_tokens": 0,
            "usage_read": False,
            "answer": None,
            "failed": None,
        }
        calls.append(call)
        started = time.perf_counter()
        try:
            result = await ask(name, answer, **variables)
        except Exception as failed:
            call["failed"] = f"{type(failed).__name__}: {failed}"[:500]
            raise
        finally:
            call["seconds"] = round(time.perf_counter() - started, 2)
        call["answer"] = result.model_dump(mode="json")
        return result

    return recorded


# The dry run's model, and its reading of the lines sent to the ranking


DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
# a journey's flight numbers, airport, and time of takeoff
FLOWN = re.compile(r"(?:out |back |journey \d+ )?(\S+) (\S+) (\d\d:\d\d) > .*")
# a choice's code, label, total, and tickets
CHOICE = re.compile(
    r"(\S+) (.+?)(?: \(\d+ .+? rooms?, \d+ left\))? ([\d,]+\.\d\d)(?:, (one ticket|\d+ tickets))?"
)


def _parts(pattern: re.Pattern, text: str) -> tuple:
    found = pattern.fullmatch(text)
    if found is None:
        raise ValueError(f"not read: {text!r}")
    return found.groups()


def read_line(kind: str, line: str) -> list[tuple[str, Signature]]:
    """One line of a ranking request, as the Planner writes it (`row_line` in
    `planner/flights.py` and `planner/stays.py`): each choice's code, with the choice as a
    signature. Only the parts of a signature are read, and one of them not found raises.
    `kind` is flights or stays."""
    parts = line.split(" | ")
    days = DAY.findall(parts[1])
    match kind:
        case "flights":
            row = tuple(
                f"{day} {' '.join(_parts(FLOWN, flown))}"
                for day, flown in zip(days, parts[2 : 2 + len(days)], strict=True)
            )
            choices = parts[2 + len(days)]
        case "stays":
            row, choices = (*days, parts[2].split(" ")[0]), parts[4]
        case _:
            raise ValueError(f"no lines of the kind {kind!r}")
    found = []
    for text in choices.split("; "):
        code, label, total, tickets = _parts(CHOICE, text)
        bought = (
            None
            if tickets is None
            else 1
            if tickets == "one ticket"
            else int(tickets.split(" ")[0])
        )
        found.append(
            (code, Signature(row, label, int(total.replace(",", "").replace(".", "")), bought))
        )
    return found


class PerfectModel:
    """The dry run's model: each case's perfect translation, and a ranking putting first the
    cheapest right answer shown, by the code of its variant, whatever the order of the rows,
    each row read from its line as the model reads it (`read_line`)."""

    def __init__(self, case: Case, fixed: Fixed) -> None:
        self.case, self.fixed = case, fixed

    async def __call__(self, name: str, answer: type, **variables):
        step, kind = PROMPTS[name]
        match step:
            case "translate":
                return self.case.perfect(self.fixed.codes)
            case "rank":
                return self._ranked(answer, kind, variables["lines"])
            case _:
                raise ValueError(f"no step {step!r}")

    def _ranked(self, answer: type, kind: str, lines: str):
        shown = [choice for line in lines.splitlines() for choice in read_line(kind, line)]
        for wanted in self.fixed.signatures:
            for code, choice in shown:
                # A stay's rate plan open for a second kind of room is named with the room after it.
                named = choice.label == wanted.label or choice.label.startswith(wanted.label + " (")
                if named and (choice.row, choice.cents, choice.tickets) == (
                    wanted.row,
                    wanted.cents,
                    wanted.tickets,
                ):
                    return answer.model_validate({"order": [{"code": code, "gives_up": ""}]})
        return answer(order=[])


# One run of one case


def _fare_ids(fare) -> tuple[str, ...]:
    """A fare by its offers' ids: a stay's, or each ticket's, in the fare's order of the
    tickets (by their first journeys), as `candidate_ids` gives them."""
    if fare.kind == "stay":
        return (fare.offer.offer_id,)
    return tuple(ticket.offer.offer_id for ticket in fare.tickets)


def place_of(plan, right: set) -> tuple[int, int] | None:
    """The place of the first right answer in the plan: its alternative and its fare, each
    counted from 1, in the plan's order; None where no fare of the plan is a right answer."""
    for n, alternative in enumerate(plan.alternatives, start=1):
        for k, fare in enumerate(alternative.fares, start=1):
            if _fare_ids(fare) in right:
                return n, k
    return None


def counted(place: tuple[int, int] | None) -> dict:
    """A run's counts from the place of its right answer: first, the first fare of the first
    alternative; in the first ten and in the plan, any fare of those alternatives."""
    alternative, fare = place or (None, None)
    return {
        "place": alternative,
        "fare": fare,
        "first": place == (1, 1),
        "in_first_ten": alternative is not None and alternative <= 10,
        "in_plan": place is not None,
    }


def plan_right(plan, fixed: Fixed) -> bool | None:
    """Whether the plan as a whole holds what the case asks of it: a fare of each group with no
    liking marked as broken, by the fare or by its alternative, and no fare of a choice kept
    out. None where the case asks nothing of it; an empty plan is wrong."""
    if not (fixed.holds or fixed.never):
        return None
    fares = [
        (_fare_ids(fare), bool(alternative.breaks or fare.breaks))
        for alternative in plan.alternatives
        for fare in alternative.fares
    ]
    unmarked = {ids for ids, marked in fares if not marked}
    held = all(group & unmarked for group in fixed.holds)
    return bool(fares) and held and not any(ids in fixed.never for ids, _ in fares)


def funnel_of(case: Case, state: dict, limit: int):
    """Code's steps between the two model calls, run again on the run's own offers and
    translation (they are deterministic); None where no offer was found."""
    if not (state.get("offers") or state.get("stays")):
        return None
    if ITEMS[case.item].kind == "flights":
        translation, left_out = state.get("translation"), state.get("left_out")
        return flights_funnel(state["request"], state["offers"], translation, limit, left_out)
    return stays_funnel(state["request"], state["stays"], state.get("translation"), limit)


def lost_at(funnel, state: dict, right: set, calls: list[dict]) -> Step:
    """The step losing the right answers, for a run not putting one first."""
    if state["plan"].unavailable_reason or funnel is None:
        return Step.NO_ALTERNATIVE

    def holds(found) -> bool:
        return any(ids_of(c) in right for c in found)

    # the search of a stay covers its whole range; of flights, no more than its budget
    if state.get("offers"):
        found = {offer.offer_id for group in state["offers"] for offer in group.offers}
        if not any(found.issuperset(ids) for ids in right):
            return Step.SEARCH
    if not holds(funnel.passed):
        return Step.HARD_FILTER
    if not holds(funnel.remaining):
        return Step.PRICE_CHECK
    if not holds(choice for row in funnel.narrowed.rows for choice in row.choices()):
        return Step.CUT
    ranking = next((c for c in calls if PROMPTS[c["prompt"]][0] == "rank"), None)
    if ranking is not None:
        shown = {row.code: Row(row.code, row.fares) for row in state["shortlist"].rows}
        answer = None if ranking["answer"] is None else Ranking.model_validate(ranking["answer"])
        entries, _ = read_ranking(answer, shown)
        if not entries:
            return Step.RANKING_UNUSABLE
    return Step.RANKING_ORDER


async def run_case(
    case: Case, fixed: Fixed, ask: Callable, limit: int, run: int, model: str, measured=False
) -> dict:
    """One run of one case: the Planner's graph on the simulators, and its record. On a model
    in use (`measured`), the calls answered with no usage are counted (`unmeasured`); a scripted
    model reports none, and the count is None."""
    _record_usage()
    calls: list[dict] = []
    token = _calls.set(calls)
    try:
        graph = build_graph(
            ask=recording(ask),
            airline=suppliers_clients.airline(),
            hotels=suppliers_clients.hotels(),
            rank_rows=limit,
        )
        started = time.perf_counter()
        state = await graph.ainvoke(
            {"request": request_of(case)},
            config={"configurable": {"thread_id": f"{case.id}-{run}"}},
        )
        seconds = time.perf_counter() - started
    finally:
        _calls.reset(token)
    plan = state["plan"]
    place = place_of(plan, fixed.right)
    translation: Translation | None = state.get("translation")
    shortlist = state.get("shortlist")
    ranked = [c for c in calls if PROMPTS[c["prompt"]][0] == "rank" and c["answer"]]
    said = [
        entry.get("gives_up", "") for c in ranked for entry in c["answer"]["order"][:RANKED_AT_MOST]
    ]
    funnel = funnel_of(case, state, limit)
    wishes = funnel.wishes if funnel else None
    return {
        "case": case.id,
        "run": run,
        "model": model,
        "rank_rows": limit,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "right_answers": len(fixed.right),
        "candidates": fixed.candidates,
        **counted(place),
        "plan_right": plan_right(plan, fixed),
        "lost_at": None if place == (1, 1) else lost_at(funnel, state, fixed.right, calls),
        "unavailable_reason": plan.unavailable_reason,
        "rows_open": funnel.narrowed.open if funnel and funnel.narrowed else 0,  # before the cut
        "rows_shown": len(shortlist.rows) if shortlist else 0,
        "dropped": dict(wishes.dropped) if wishes else {},
        "invalid": wishes.invalid if wishes else 0,
        "gives_up_said": len([s for s in said if s]),
        "calls": len(calls),
        "failed_calls": sum(1 for c in calls if c["failed"]),
        "input_tokens": sum(c["input_tokens"] for c in calls),
        "output_tokens": sum(c["output_tokens"] for c in calls),
        "requests": [requested(c) for c in calls],
        "unmeasured": (
            sum(1 for c in calls if not c["usage_read"] and not c["failed"]) if measured else None
        ),
        "model_seconds": round(sum(c.get("seconds", 0) for c in calls), 2),
        "seconds": round(seconds, 2),
        "note": plan.note,
        "translation": translation.model_dump(mode="json") if translation else None,
        "ranking": [c["answer"] for c in ranked],
        "failures": [c["failed"] for c in calls if c["failed"]],
    }


def requested(call: dict) -> dict:
    """A call as its record holds it: its prompt, whether it failed, and its tokens where its
    usage was read (None where not)."""
    read = call["usage_read"]
    return {
        "prompt": call["prompt"],
        "failed": call["failed"] is not None,
        "usage_read": read,
        "input_tokens": call["input_tokens"] if read else None,
        "output_tokens": call["output_tokens"] if read else None,
    }


# The runs, the record, and the summary


async def dry_run(cases: list[Case], limit: int | None = None) -> list[dict]:
    """Every case once, with the scripted perfect model; no network but the simulators."""
    limit = limit or settings.rank_rows()
    fixed, rejected = await fix(cases)
    if rejected:
        raise RuntimeError(f"cases rejected: {rejected}")
    return [
        await run_case(case, fixed[case.id], PerfectModel(case, fixed[case.id]), limit, 1, DRY_RUN)
        for case in cases
    ]


def records_file(model: str) -> Path:
    """The default file of the records, named by the model."""
    return RUNS / f"{re.sub(r'[^A-Za-z0-9._-]+', '_', model)}.jsonl"


def records_in(path: Path) -> list[dict]:
    """Every record already written; a file holding a record with no `fare`, written before a
    right answer's place named its fare, or with no `unavailable_reason`, written before the
    plan's reason for holding no alternative had a field of its own, is refused."""
    if not path.exists():
        return []
    records = [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    if any("fare" not in record for record in records):
        raise Refused(
            f"{path} holds records written before a right answer's place named its fare, "
            "counted another way: name another file with --out"
        )
    if any("unavailable_reason" not in record for record in records):
        raise Refused(
            f"{path} holds a record with no unavailable_reason: the record predates the plan's "
            "reason for holding no alternative having a field of its own, apart from the step "
            "losing the right answers, so name another file with --out"
        )
    return records


COLUMNS = (
    "case",
    "runs",
    "first",
    "first ten",
    "in plan",
    "plan right",
    "lost at",
    "invalid",
    "calls",
    "input tokens",
    "output tokens",
    "seconds",
)


def summary(records: list[dict]) -> str:
    """A table: per case, the runs with the right answer first, in the first ten, and in the
    plan; the runs with the plan as a whole right, of those of a case asking something of it;
    where the right answer was lost; and the means of the calls, the tokens, and the seconds."""
    lines = [_table_row(COLUMNS), "|" + "|".join("---" for _ in COLUMNS) + "|"]
    by_case: dict[str, list[dict]] = {}
    for record in records:
        by_case.setdefault(record["case"], []).append(record)
    flights_runs = [r for r in records if ITEMS[_case(r["case"]).item].kind == "flights"]
    stays_runs = [r for r in records if ITEMS[_case(r["case"]).item].kind == "stays"]
    groups = [
        *by_case.items(),
        ("all flights", flights_runs),
        ("all stays", stays_runs),
        ("all", records),
    ]
    for name, runs in groups:
        if runs:
            lines.append(_table_row(_summary_cells(name, runs)))
    return "\n".join(lines)


def _summary_cells(name: str, runs: list[dict]) -> list[str]:
    """One line of the summary: a case's runs, or a group of cases' runs."""
    n = len(runs)

    def share(key: str) -> str:
        return f"{sum(r[key] for r in runs)}/{n}"

    def mean(key: str) -> float:
        return sum(r[key] for r in runs) / n

    asked = [r["plan_right"] for r in runs if _case(r["case"]).plan_rule is not None]
    lost = Counter(Step(r["lost_at"]) for r in runs if r["lost_at"])
    return [
        name,
        str(n),
        share("first"),
        share("in_first_ten"),
        share("in_plan"),
        f"{sum(asked)}/{len(asked)}" if asked else "-",
        ", ".join(f"{k} {v}" for k, v in sorted(lost.items())) or "-",
        str(sum(r["invalid"] for r in runs)),
        f"{mean('calls'):.1f}",
        f"{mean('input_tokens'):,.0f}",
        f"{mean('output_tokens'):,.0f}",
        f"{mean('seconds'):.1f}",
    ]


def _table_row(cells) -> str:
    return "| " + " | ".join(cells) + " |"


def _case(case_id: str) -> Case:
    return BY_ID[case_id]


async def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="The Planner's evaluation on the simulators and a model."
    )
    parser.add_argument("--runs", type=int, default=1, help="runs a case (default 1)")
    parser.add_argument(
        "--set",
        dest="chosen_set",
        choices=tuple(SETS),
        default="cases",
        help="the set of cases: the cases (default), the gem cases, both of them (all), the "
        "labelled cases, or the flexible cases",
    )
    parser.add_argument(
        "--cases",
        default="",
        help="the ids of the cases to run, separated by commas (default every case of the set)",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="a scripted perfect model, no model asked"
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="the JSON lines file of the records (default runs/<model>.jsonl beside this script)",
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
        help="the most USD of the records' file and of --spent-in: no item starts that could pass it",
    )
    parser.add_argument(
        "--spent-in",
        type=Path,
        action="append",
        default=[],
        help="a file of records whose cost counts against the cap; may be given again",
    )
    parser.add_argument(
        "--against",
        type=Path,
        help="a counted run of the same day: its counts read against this run's (AGAINST)",
    )
    parser.add_argument(
        "--unstamped",
        type=Path,
        help="a file of records of no stamp, read again and not counted; runs nothing",
    )
    parser.add_argument(
        "--prices", action="store_true", help="print the table of prices as canonical JSON"
    )
    arguments = parser.parse_args(argv)
    if arguments.prices:
        print(prices_json())
        return 0
    wanted = [word.strip() for word in arguments.cases.split(",") if word.strip()]
    try:
        cases = chosen(arguments.chosen_set, wanted)
    except LookupError as unknown:
        parser.error(str(unknown))
    try:
        if arguments.unstamped is not None:
            return read_unstamped(arguments.unstamped, cases, arguments.chosen_set)
        return await evaluate(arguments, cases, part=bool(wanted))
    except Refused as refusal:
        print(f"refused: {refusal}", file=sys.stderr)
        return 2
    except Capped as capped:
        print(f"{capped}", file=sys.stderr)
        print("\nstopped at the cap\n")
        print(summary(capped.records))
        return 3
    except Unmeasured as unmeasured:
        print(f"a call reported no usage: {unmeasured}", file=sys.stderr)
        return 5


def read_unstamped(path: Path, cases: list[Case], chosen_set: str) -> int:
    """The records of no stamp of a file, written before the guards, read again and never
    counted: their summary and the thresholds beside it, and exit 0."""
    records = records_in(path)
    if any(stamped(r) for r in records):
        raise Refused(f"{path} holds stamped records: --unstamped reads records of no stamp alone")
    ids = {case.id for case in cases}
    records = [r for r in records if r["case"] in ids]
    print(f"Records of no stamp, read again, not counted: {path}\n")
    print(summary(records))
    print("\n" + "\n".join(line.said for line in threshold_lines(records, chosen_set)))
    return 0


async def evaluate(arguments: argparse.Namespace, cases: list[Case], part: bool) -> int:
    """Every run not yet recorded in the file, each written as soon as it ends; then the
    summary, the thresholds, and the exit code. A text no longer the frozen one, a run not
    naming its kind, a file of records not continued by the run, a baseline not
    counted, or a model of no price given a cap stops it before any request."""
    dry, cap = arguments.dry_run, arguments.cap
    limit = settings.rank_rows()
    if dry:
        model = DRY_RUN
    else:
        prompts.check_route()
        model = prompts.model()
    measured_as(arguments.commit, arguments.development, dry, None if dry else prompts.fallback())
    if dry and cap is not None:
        raise Refused("a dry run asks no model, so it takes no cap")
    if arguments.spent_in and cap is None:
        raise Refused("--spent-in counts against a cap: give --cap")
    assert_frozen()
    own = checksums()
    out = arguments.out or records_file(model)
    earlier = records_in(out)
    resumable(earlier, out, arguments.commit, arguments.development, own, model, limit)
    baseline = None if arguments.against is None else baseline_in(arguments.against)
    spent = 0.0
    if cap is not None:
        priced(model)
        spent = spent_on(earlier, str(out))
        for path in arguments.spent_in:
            if not path.is_file():
                raise Refused(f"--spent-in file {path} does not exist")
        spent += sum(spent_on(records_in(path), str(path)) for path in arguments.spent_in)
    out.parent.mkdir(parents=True, exist_ok=True)

    print(
        f"Fixing the right answers of {len(cases)} cases on the simulators' offers ...", flush=True
    )
    fixed, rejected = await fix(cases)
    for case_id, why in rejected.items():
        print(f"  rejected {case_id}: {why}", flush=True)
    ids = {case.id for case in cases}
    records = [r for r in earlier if r["case"] in fixed]
    done = {(r["case"], r["run"]) for r in records}
    stamp = {"commit": arguments.commit, "development": arguments.development, **own}
    with out.open("a", encoding="utf-8") as written:
        for run in range(1, arguments.runs + 1):
            for case in cases:
                if case.id not in fixed or (case.id, run) in done:
                    continue
                if cap is not None and spent + item_at_the_limit(model) > cap:
                    raise Capped(
                        f"stopped before {case.id} run {run}: {spent:.4f} USD spent, and an item "
                        f"at the limit ({item_at_the_limit(model):.4f} USD) would pass the cap "
                        f"of {cap:.4f} USD",
                        [r for r in records if r["case"] in ids],
                    )
                ask = PerfectModel(case, fixed[case.id]) if dry else prompts.ask
                record = {
                    **await run_case(case, fixed[case.id], ask, limit, run, model, not dry),
                    **stamp,
                }
                written.write(json.dumps(record, ensure_ascii=False) + "\n")
                written.flush()
                records.append(record)
                if record["unmeasured"]:
                    raise Unmeasured(
                        f"{case.id} run {run}: {record['unmeasured']} calls of the model answered "
                        "with no usage, so the run's cost cannot be read"
                    )
                print(f"  {case.id} run {run}: {where_put(record)}", flush=True)
                if cap is not None:
                    spent += spent_on([record], str(out))
                    print(f"    {spent:.4f} USD spent so far", flush=True)
    records = [r for r in records if r["case"] in ids]
    print(f"\n{model}, PLANNER_RANK_ROWS {limit}, records in {out}\n")
    print(summary(records))
    lines = threshold_lines(records, arguments.chosen_set)
    if baseline is not None:
        lines += against_lines(records, baseline, arguments.against, arguments.chosen_set)
    not_counted = (
        "a dry run"
        if dry
        else "a development run"
        if arguments.development
        else "a part of the cases"
        if part
        else None
    )
    code, sentence = verdict(lines, not_counted, arguments.chosen_set)
    print("\n" + "\n".join([*(line.said for line in lines), sentence]))
    return code


def where_put(record: dict) -> str:
    """Where a run put its right answer, and whether the plan as a whole is wrong, as printed
    when it ends."""
    whole = ", the plan as a whole wrong" if record["plan_right"] is False else ""
    if record["first"]:
        return f"first{whole} ({record['seconds']:.1f} s)"
    where = f"place {record['place']}, fare {record['fare']}, lost at {record['lost_at']}"
    if record["unavailable_reason"]:
        where += f": {record['unavailable_reason']}"
    return f"{where}{whole} ({record['seconds']:.1f} s)"


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
