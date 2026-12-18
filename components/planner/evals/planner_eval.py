"""How often the Planner's real graph puts the right answer first, on the simulators' offers
and the model named by the environment.

Each case of `planner_cases.py` is a party's words about one item, with the rule of the
right answer and a judge in code. Before any model is asked, the evaluation fixes each case's
right answers by brute force over every candidate offered by the simulators for the item:
every way of flying the journeys built from every offer of the window (one ticket or several,
covering every journey once, by every way of dividing the journeys into tickets, each journey
departing three hours or more after the one before it lands, with no filter and no price
check), or every stay of every pair of dates. The ways of flying are the evaluation's own:
its own searches through the airline's client, its own product over the ways of dividing the
journeys, its own lining-up test, and its own reading of days and times from the segments,
sharing no code with the Planner's candidates, so that the judges are an oracle of their own.
A case with no right answer, or with more than `most_right` of them, is rejected at the start.

Each run plans the item with the Planner's own graph, as the Planner runs it, against both
simulators, and records: the place of the first right answer in the plan, as its alternative
and its fare (first: the first fare of the first alternative; in the first ten, and in the
plan at all: any fare of those alternatives); where a right answer was lost when it is not
first (the plan holding no alternative, with the plan's reason in a field of its own, the
hard filter, the price check, the cut, the ranking's answer unusable, or the ranking's order);
the predicates and order keys dropped as invalid; how often what the model said a choice
gives up held a figure (for information only: the words are kept in the plan either way); the
model calls, their input and output tokens, and the seconds. Each run's record is written as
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

Run inside the Planner's image, with both simulators running and reached at AIRLINE_URL and
HOTEL_INVENTORY_URL:

    python evals/planner_eval.py --runs 3
    python evals/planner_eval.py --runs 3 --cases C1-price-over-day-no-stops,S1-price-four-stars
    python evals/planner_eval.py --dry-run
    python evals/planner_eval.py --dry-run --set gems

A count is comparable only with another count from the same day, on the same build: a
model's reading of a borderline case drifts from day to day.
"""

import argparse
import asyncio
import contextvars
import itertools
import json
import math
import re
import sys
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from pathlib import Path

from agentic_eda.envelope import ContextAttributes
from planner import prompts, settings, stays, suppliers_clients
from planner.facts import Row
from planner.funnel import flights_funnel, stays_funnel
from planner.graph import build_graph
from planner.ranking import RANKED_AT_MOST, Ranking, read_ranking
from planner.specialists import FLIGHTS, STAYS
from planner.stays import Stays
from planner.suppliers import FlightOffer, HotelOffer
from planner.wishes import Translation
from planner_cases import (
    CASES,
    GEMS,
    ITEMS,
    Case,
    Flown,
    Item,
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
SETS = {"cases": CASES, "gems": GEMS, "all": CASES + GEMS}  # the sets of cases open to `--set`


class Step(StrEnum):
    """The step losing the right answers of a run not putting one first, in the Planner's
    order; a record holds its value, and a value naming no step is an error."""

    NO_ALTERNATIVE = "no alternative"  # the plan's reason in the record's `unavailable_reason`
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


# The right answers, fixed by code before any model is asked


@dataclass
class Fixed:
    right: set[tuple[str, ...]]  # each right answer by its offers' ids
    candidates: int  # every candidate of the item
    signatures: list["Signature"]  # the right answers as a ranking's row shows them, cheapest first
    codes: dict[str, str]  # a stay's hotels by name: their codes in the schema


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


def ways(journeys: int, offers: dict[tuple[int, ...], list[FlightOffer]]) -> list[Way]:
    """Every way of flying the journeys: for every way of dividing them into groups, every
    choice of one offer a group, each journey three hours or more after the one before."""
    read = {
        group: [
            tuple(flown(k, offer, itinerary) for k, itinerary in zip(group, offer.itineraries))
            for offer in found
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


async def candidates(item: Item, request: PlanRequested) -> list:
    """Every candidate of the item as offered by the simulators, with no filter, no bound, and
    no price check: the ways of flying, the evaluation's own, or every stay of the range."""
    if item.kind == "flights":
        journeys = len(request.wanted.journeys)
        groups = list(dict.fromkeys(group for split in partitions(journeys) for group in split))
        return ways(journeys, await offers_of(request, groups))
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
    found: dict[str, list] = {}
    fixed, rejected = {}, {}
    for case in cases:
        item = ITEMS[case.item]
        request = request_of(case)
        if case.item not in found:
            found[case.item] = await candidates(item, request)
        every = found[case.item]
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
        codes = Stays(request, every).codes if item.kind == "stays" else {}
        fixed[case.id] = Fixed(
            {ids_of(c) for c in right},
            len(every),
            [signature(item, c, codes) for c in right],
            codes,
        )
    return fixed, rejected


# The model's calls, recorded


_calls: contextvars.ContextVar[list | None] = contextvars.ContextVar("calls", default=None)


def _record_usage() -> None:
    """Wraps the Planner's one call of LiteLLM, so that each answer's tokens are recorded."""
    litellm = prompts.litellm
    if getattr(litellm.acompletion, "recorded", False):
        return
    original = litellm.acompletion

    async def acompletion(**arguments):
        response = await original(**arguments)
        calls = _calls.get()
        usage = getattr(response, "usage", None)
        if calls is not None and calls and usage is not None:
            calls[-1]["input_tokens"] = getattr(usage, "prompt_tokens", 0) or 0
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


def funnel_of(case: Case, state: dict, limit: int):
    """Code's steps between the two model calls, run again on the run's own offers and
    translation (they are deterministic); None where no offer was found."""
    if not (state.get("offers") or state.get("stays")):
        return None
    if ITEMS[case.item].kind == "flights":
        return flights_funnel(state["request"], state["offers"], state.get("translation"), limit)
    return stays_funnel(state["request"], state["stays"], state.get("translation"), limit)


def lost_at(funnel, state: dict, right: set, calls: list[dict]) -> Step:
    """The step losing the right answers, for a run not putting one first."""
    if state["plan"].unavailable_reason or funnel is None:
        return Step.NO_ALTERNATIVE

    def holds(found) -> bool:
        return any(ids_of(c) in right for c in found)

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
    case: Case, fixed: Fixed, ask: Callable, limit: int, run: int, model: str
) -> dict:
    """One run of one case: the Planner's graph on the simulators, and its record."""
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
        "lost_at": None if place == (1, 1) else lost_at(funnel, state, fixed.right, calls),
        "unavailable_reason": plan.unavailable_reason,
        "rows_open": funnel.narrowed.open if funnel and funnel.narrowed else 0,  # before the cut
        "rows_shown": len(shortlist.rows) if shortlist else 0,
        "dropped": dict(wishes.dropped) if wishes else {},
        "invalid": wishes.invalid if wishes else 0,
        "gives_up_said": len([s for s in said if s]),
        "gives_up_with_a_figure": len([s for s in said if s and re.search(r"\d", s)]),
        "calls": len(calls),
        "failed_calls": sum(1 for c in calls if c["failed"]),
        "input_tokens": sum(c["input_tokens"] for c in calls),
        "output_tokens": sum(c["output_tokens"] for c in calls),
        "model_seconds": round(sum(c.get("seconds", 0) for c in calls), 2),
        "seconds": round(seconds, 2),
        "note": plan.note,
        "translation": translation.model_dump(mode="json") if translation else None,
        "ranking": [c["answer"] for c in ranked],
        "failures": [c["failed"] for c in calls if c["failed"]],
    }


# The runs, the record, and the summary


async def dry_run(cases: list[Case], limit: int | None = None) -> list[dict]:
    """Every case once, with the scripted perfect model; no network but the simulators."""
    limit = limit or settings.rank_rows()
    fixed, rejected = await fix(cases)
    if rejected:
        raise RuntimeError(f"cases rejected: {rejected}")
    return [
        await run_case(
            case, fixed[case.id], PerfectModel(case, fixed[case.id]), limit, 1, "dry run"
        )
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
        raise SystemExit(
            f"{path} holds records written before a right answer's place named its fare, "
            "counted another way: name another file with --out"
        )
    if any("unavailable_reason" not in record for record in records):
        raise SystemExit(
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
    "lost at",
    "invalid",
    "words with a figure",
    "calls",
    "input tokens",
    "output tokens",
    "seconds",
)


def summary(records: list[dict]) -> str:
    """A table: per case, the runs with the right answer first, in the first ten, and in the
    plan; where it was lost; and the means of the calls, the tokens, and the seconds."""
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

    lost = Counter(Step(r["lost_at"]) for r in runs if r["lost_at"])
    said = sum(r["gives_up_said"] for r in runs)
    with_a_figure = sum(r["gives_up_with_a_figure"] for r in runs)
    return [
        name,
        str(n),
        share("first"),
        share("in_first_ten"),
        share("in_plan"),
        ", ".join(f"{k} {v}" for k, v in sorted(lost.items())) or "-",
        str(sum(r["invalid"] for r in runs)),
        f"{with_a_figure} of {said}",
        f"{mean('calls'):.1f}",
        f"{mean('input_tokens'):,.0f}",
        f"{mean('output_tokens'):,.0f}",
        f"{mean('seconds'):.1f}",
    ]


def _table_row(cells) -> str:
    return "| " + " | ".join(cells) + " |"


def _case(case_id: str) -> Case:
    return next(case for case in SETS["all"] if case.id == case_id)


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
        help="the set of cases: the cases (default), the gem cases, or all of them",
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
    arguments = parser.parse_args(argv)
    wanted = [word.strip() for word in arguments.cases.split(",") if word.strip()]
    try:
        cases = chosen(arguments.chosen_set, wanted)
    except LookupError as unknown:
        parser.error(str(unknown))
    limit = settings.rank_rows()
    if arguments.dry_run:
        model = "dry run"
    else:
        prompts.check_route()
        model = prompts.model()
    out = arguments.out or records_file(model)
    out.parent.mkdir(parents=True, exist_ok=True)

    print(
        f"Fixing the right answers of {len(cases)} cases on the simulators' offers ...", flush=True
    )
    fixed, rejected = await fix(cases)
    for case_id, why in rejected.items():
        print(f"  rejected {case_id}: {why}", flush=True)
    records = [r for r in records_in(out) if r["case"] in fixed]
    done = {(r["case"], r["run"]) for r in records}
    with out.open("a", encoding="utf-8") as written:
        for run in range(1, arguments.runs + 1):
            for case in cases:
                if case.id not in fixed or (case.id, run) in done:
                    continue
                ask = PerfectModel(case, fixed[case.id]) if arguments.dry_run else prompts.ask
                record = await run_case(case, fixed[case.id], ask, limit, run, model)
                written.write(json.dumps(record, ensure_ascii=False) + "\n")
                written.flush()
                records.append(record)
                where = "first"
                if not record["first"]:
                    where = f"place {record['place']}, fare {record['fare']}"
                    where += f", lost at {record['lost_at']}"
                    if record["unavailable_reason"]:
                        where += f": {record['unavailable_reason']}"
                print(f"  {case.id} run {run}: {where} ({record['seconds']:.1f} s)", flush=True)
    print(f"\n{model}, PLANNER_RANK_ROWS {limit}, records in {out}\n")
    print(summary([r for r in records if r["case"] in {c.id for c in cases}]))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
