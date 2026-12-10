"""The Planner's graph: one item of a trip per request, planned by the specialist for its kind.

A first node reads what is wanted and routes to the flights specialist or the stays
specialist. A journey's window of more than three days either way, a stay's range at either
end of more than seven days, flights of more than MOST_JOURNEYS journeys, or flights needing
more than MOST_SEARCHES searches of the airline, is searched on no day, and its plan has no
alternative.

Both specialists run the same pipeline. Code does what is exact and exhaustive, and the model
is called twice for an item, whatever the number of offers:

1. The search fetches every offer of every day: for flights, every day of the window for
   each group of journeys of every way of dividing them into tickets (a one-way ticket for
   one journey, one ticket covering several); for a stay, every pair of dates of the range.
2. The validator drops every offer no longer valid.
3. The planner node asks the model for the translation: the wishes as hard predicates, soft
   requirements, order keys, and what does not matter, against a schema of the offers' fields.
4. Code, in between. For flights: the hard filter on the offers, the bound on candidates,
   every candidate built (one ticket or several, covering every journey once), the hard
   filter on the candidates, then the price check. For a stay: the hard filter on the offers.
   Then for both: the rows, the fork on PLANNER_RANK_ROWS, and above it the cut, keeping the
   rows of every choice beaten by no other on all of the travellers' concerns at once.
5. The rank node asks the model to rank the rows, listed in the travellers' own order where
   they gave one and by day otherwise, and code assembles the plan: the ranked rows in the
   model's order, each with what the model says it gives up as its rationale, then the other
   rows shown in code's order, then the places left filled for variety from the other open
   rows (`variety.py`), with the bases (the cheapest, the fastest, and the best value of the
   flights on the dates asked for; the cheapest and the best value of the stays on the dates
   asked for).

A budget placed on the item removes no offer and reorders none: the Booking agent judges
whether an alternative is over it. No price, time, flight number, or hotel of a plan is typed
by a model: a rationale's words are the model's, and the facts of an alternative are code's.
When the model gives no usable answer (its call fails, or its answer cannot be read, or its
ranking names no row usable), code writes no filter or keeps its own order, and the plan's
note says that the wishes were not weighed. The note also names each cut made by code: the
rows kept by the cut, an item of more than MOST_JOURNEYS_SPLIT journeys covered in two ways
only, and the alternatives past the plan's places or its size; and it says how the places
after the rows shown were filled.
"""

import asyncio
import logging
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from agentic_eda.hydration import Hydration
from travel_agency.events.planning import (
    Alternative,
    FlightsWanted,
    PlanProposed,
    PlanRequested,
    StayWanted,
)

from . import candidates, flights, plan, stays, variety
from .flights import Flights
from .narrowing import Narrowed, Row, hard_filter, narrow
from .narrowing import Order as CodesOrder
from .narrowing import variant_codes
from .ranking import DROPPED, RANKED_AT_MOST, gives_up, listing, marks, ranking_for, read_ranking  # fmt: skip
from .settings import rank_rows as rank_rows_setting
from .stays import Stays
from .suppliers import Airline, FlightOffer, HotelOffer, Hotels
from .wishes import Predicate, Translation, Wishes, read

WIDEST = 3  # the most days either way of a day asked for, in a window searched by the Planner

Ask = Callable[..., Awaitable[BaseModel]]

log = logging.getLogger("PlannerAgent")


class GroupOffers(BaseModel):
    """The offers found for one group of journeys, each covering every journey of the group."""

    group: list[int]  # the journeys' indexes, 0 for the first
    offers: list[FlightOffer]


class Bought(BaseModel):
    """One offer of an alternative (a ticket, or a stay), and the journeys covered by it (none
    for a stay)."""

    offer_id: str
    group: list[int]


class ShownRow(BaseModel):
    """A row as shown to the ranking: its code, and each variant open with the offers buying it."""

    code: str
    fares: dict[str, list[Bought]]


class Shortlist(BaseModel):
    """The values passed by code from its steps to the rank node."""

    rows: list[ShownRow]  # as listed to the ranking
    request: dict[str, str | int]  # the ranking request's values
    after: list[tuple[str | None, list[Bought]]]  # the rows shown, in code's order, each with its code; then the rows added for variety, with none
    bases: dict[str, list[Bought]]  # the bases on the dates asked for


class PlannerState(BaseModel):
    request: PlanRequested
    context: str = ""
    notes: list[str] = []  # sentences for the plan's note
    unavailable: str | None = None  # why the plan holds no alternative
    plan: PlanProposed | None = None
    requests: int = 0  # the requests made to the supplier
    translation: Translation | None = None  # None where the model gave no usable answer
    shortlist: Shortlist | None = None
    offers: list[GroupOffers] = []  # the flights specialist: every offer found, by group of journeys
    stays: list[HotelOffer] = []  # the stays specialist: every offer found over the range


def build_graph(*, ask: Ask, airline: Airline, hotels: Hotels, hydration: Hydration, rank_rows: int | None = None):  # fmt: skip
    """The graph; `rank_rows` is PLANNER_RANK_ROWS, read from the environment where not given."""
    limit = rank_rows_setting() if rank_rows is None else rank_rows

    async def route(state: PlannerState) -> dict:
        # The checkpoint is kept per item, so a new request starts from a clean state.
        fresh = PlannerState(request=state.request)
        fresh.context = await hydration.context_for(str(state.request.trip_id))
        fresh.unavailable = _too_wide(state.request.wanted) or _too_many_journeys(state.request.wanted) or _too_many_searches(state.request)  # fmt: skip
        return {name: getattr(fresh, name) for name in PlannerState.model_fields if name != "request"}  # fmt: skip

    def specialist(state: PlannerState) -> str:
        kind = "flights" if state.request.wanted.kind == "flights" else "stays"
        return f"{kind}_rank" if state.unavailable else f"{kind}_search"  # a window too wide: no search

    async def flights_search(state: PlannerState) -> dict:
        return await _search_flights(airline, state)

    async def flights_planner(state: PlannerState) -> dict:
        return await _translate(ask, state, FLIGHTS)

    async def flights_candidates(state: PlannerState) -> dict:
        # Seconds of work over many candidates, off the event loop: the activator's other lanes
        # and the broker's heartbeats go on meanwhile.
        return await asyncio.to_thread(_between, state, limit, FLIGHTS)

    async def flights_rank(state: PlannerState) -> dict:
        return {"plan": await _rank(ask, state, FLIGHTS)}

    async def stays_search(state: PlannerState) -> dict:
        return await _search_stays(hotels, state)

    async def stays_planner(state: PlannerState) -> dict:
        return await _translate(ask, state, STAYS)

    async def stays_rows(state: PlannerState) -> dict:
        return await asyncio.to_thread(_between, state, limit, STAYS)

    async def stays_rank(state: PlannerState) -> dict:
        return {"plan": await _rank(ask, state, STAYS)}

    return (
        StateGraph(PlannerState)
        .add_node("route", route)
        .add_node("flights_search", flights_search)
        .add_node("flights_validator", _validate_flights)
        .add_node("flights_planner", flights_planner)
        .add_node("flights_candidates", flights_candidates)
        .add_node("flights_rank", flights_rank)
        .add_node("stays_search", stays_search)
        .add_node("stays_validator", _validate_stays)
        .add_node("stays_planner", stays_planner)
        .add_node("stays_rows", stays_rows)
        .add_node("stays_rank", stays_rank)
        .add_edge(START, "route")
        .add_conditional_edges("route", specialist, ["flights_search", "stays_search", "flights_rank", "stays_rank"])  # fmt: skip
        .add_edge("flights_search", "flights_validator")
        .add_conditional_edges("flights_validator", _found("flights_planner", "flights_rank"), ["flights_planner", "flights_rank"])  # fmt: skip
        .add_edge("flights_planner", "flights_candidates")
        .add_edge("flights_candidates", "flights_rank")
        .add_edge("flights_rank", END)
        .add_edge("stays_search", "stays_validator")
        .add_conditional_edges("stays_validator", _found("stays_planner", "stays_rank"), ["stays_planner", "stays_rank"])  # fmt: skip
        .add_edge("stays_planner", "stays_rows")
        .add_edge("stays_rows", "stays_rank")
        .add_edge("stays_rank", END)
        .compile(checkpointer=InMemorySaver())
    )


def _found(planner: str, rank: str) -> Callable[[PlannerState], str]:
    """Nothing to plan: straight to the plan with no alternative and its reason."""
    return lambda state: rank if state.unavailable else planner


# 1, the search, and 2, the validator


async def _search_flights(airline: Airline, state: PlannerState) -> dict:
    request = state.request
    journeys = request.wanted.journeys
    try:
        found = await flights.search(airline, request, candidates.splits(len(journeys)))
    except LookupError as refused:  # the airline's own reason for refusing the question
        route = " and ".join(f"{j.origin} to {j.destination}" for j in journeys)
        return {"unavailable": f"The airline refused to search {route}: {refused}"}
    offers = [GroupOffers(group=list(group), offers=found) for group, found in found.offers.items()]
    notes = list(state.notes)
    if len(journeys) > candidates.MOST_JOURNEYS_SPLIT:
        notes.append(f"The item's {len(journeys)} journeys are covered in two ways only, one ticket for every journey or a one-way ticket for each, since the ways of dividing more than {candidates.MOST_JOURNEYS_SPLIT} journeys into tickets grow past any use.")  # fmt: skip
    for k, journey in enumerate(journeys):
        if not any(k in g.group and g.offers for g in offers):
            on = ", ".join(str(day) for day in flights.window(journey))
            return {"unavailable": f"The airline offered no flight from {journey.origin} to {journey.destination} on {on}.", "requests": found.requests, "notes": notes}  # fmt: skip
    return {"offers": offers, "requests": found.requests, "notes": notes}


def _validate_flights(state: PlannerState) -> dict:
    if state.unavailable:
        return {}
    offers = [GroupOffers(group=g.group, offers=candidates.valid(g.offers)) for g in state.offers]
    for k, journey in enumerate(state.request.wanted.journeys):
        if not any(k in g.group and g.offers for g in offers):
            return {"unavailable": f"Every offer found from {journey.origin} to {journey.destination} has expired."}  # fmt: skip
    return {"offers": offers}


async def _search_stays(hotels: Hotels, state: PlannerState) -> dict:
    request = state.request
    wanted = request.wanted
    notes = list(state.notes)
    if wanted.check_out <= wanted.check_in or not stays.pairs(wanted):
        return {"unavailable": f"The stay in {wanted.city} has no night: it ends on {wanted.check_out}, not after it begins on {wanted.check_in}."}  # fmt: skip
    try:
        found = await stays.search(hotels, request)
    except LookupError as refused:  # the hotels' own reason, rooms too few included
        return {"unavailable": f"The hotels refused to search {wanted.city}: {refused}"}
    asked_rooms = wanted.rooms or 1
    if found.rooms != asked_rooms:
        notes.append(f"The stay is planned with {found.rooms} rooms: the hotels refused {asked_rooms} as too few for the travellers.")  # fmt: skip
    if not found.offers:
        starts = stays.days(wanted.earliest_check_in or wanted.check_in, wanted.latest_check_in or wanted.check_in)  # fmt: skip
        ends = stays.days(wanted.earliest_check_out or wanted.check_out, wanted.latest_check_out or wanted.check_out)  # fmt: skip
        first, last = min([*starts, wanted.check_in]), max([*ends, wanted.check_out])
        return {"unavailable": f"The hotels offered no room in {wanted.city} from {first} to {last}.", "notes": notes, "requests": found.requests}  # fmt: skip
    return {"stays": found.offers, "notes": notes, "requests": found.requests}


def _validate_stays(state: PlannerState) -> dict:
    if state.unavailable:
        return {}
    now = datetime.now(UTC)
    offers = [offer for offer in state.stays if offer.valid_until > now]
    if not offers:
        return {"unavailable": f"Every offer found in {state.request.wanted.city} has expired."}
    return {"stays": offers}


# 3, the translation


async def _translate(ask: Ask, state: PlannerState, specialist: "Specialist") -> dict:
    """The wishes as four lists for code, or none where the model gives no usable answer."""
    request = state.request
    try:
        translation = await ask(
            specialist.translate,
            Translation,
            context=state.context or "nothing",
            wishes=request.preferences,
            **specialist.translation_variables(state),
        )
    except Exception:  # every model of the chain failed (LiteLLM raises a plain Exception), or its answer could not be read
        log.exception("the wishes of item %s of trip %s were not translated", request.item, request.trip_id)  # fmt: skip
        return {"translation": None, "notes": [*state.notes, NOT_TRANSLATED]}
    return {"translation": translation}


def _flights_translation(state: PlannerState) -> dict:
    request = state.request
    every = [offer for g in state.offers for offer in g.offers]
    of = candidates.splits(len(request.wanted.journeys))
    return {
        "vocabulary": ", ".join(flights.VOCABULARY),
        "currency": every[0].price.currency,
        "item": flights.item_text(request),
        "fares": flights.fares_text(every),
        "schema": flights.schema(request, of, _by_group(state.offers)).text(every[0].price.currency),
    }


def _stays_translation(state: PlannerState) -> dict:
    offers = state.stays
    currency = offers[0].total.currency
    return {
        "vocabulary": ", ".join(stays.VOCABULARY),
        "currency": currency,
        "item": stays.item_text(state.request, offers[0].rooms),
        "rate_plans": stays.rate_plans_text(offers),
        "schema": Stays(state.request, offers).schema(offers).text(currency),
    }


# 4, code, in between


@dataclass
class Funnel:
    """What code did between the two model steps for one item, step by step.

    The rank node is built from it, and the Planner's evaluation reads it to find the step
    losing a right answer.
    """

    wishes: Wishes
    candidates: Any  # the specialist's candidates (`narrowing.Candidates`)
    passed: list = None  # the candidates or stays left by the hard filter
    remaining: list = None  # the same after the price check (for a stay, the same list)
    applied: list[Predicate] = None
    set_aside: list[Predicate] = None
    rows: list[Row] = None  # every row of the remaining candidates or stays, listed by day
    narrowed: Narrowed = None
    before: int | None = None  # flights: the candidates made by the offers, where above MOST_CANDIDATES
    groups_reduced: bool = False  # flights: the tickets of several journeys reduced too, under the bound
    price_check: Counter | None = None
    unavailable: str | None = None


def flights_funnel(request: PlanRequested, offers: list[GroupOffers], translation: Translation | None, limit: int) -> Funnel:  # fmt: skip
    """The flights specialist's code between the two model calls, in order."""
    journeys = len(request.wanted.journeys)
    of = candidates.splits(journeys)
    found = _by_group(offers)
    wishes = read(translation, flights.schema(request, of, found), flights.VOCABULARY)
    # A wish naming the number of tickets: each number of tickets keeps its cheapest, a row of its own.
    by_tickets = any(p.field.name == "tickets" for p in wishes.soft_predicates()) or any(k.field.name == "tickets" for k in wishes.keys)  # fmt: skip
    specialist = Flights(request, by_tickets)
    funnel = Funnel(wishes, specialist)

    # The hard filter on the offers: a predicate leaving no candidate is set aside.
    def offers_passing(offers, predicate):
        test = specialist.leg_passes(predicate)
        return {group: [legs for legs in bought if all(map(test, legs))] for group, bought in offers.items()}  # fmt: skip

    def no_candidate(offers) -> bool:
        return not any(candidates.count(split, offers) for split in of)

    on_journeys = [p for p in wishes.hard if p.field.level == "journey"]
    found, applied, set_aside = hard_filter(found, on_journeys, offers_passing, no_candidate)
    funnel.applied, funnel.set_aside = applied, set_aside
    lines_up = f"No choice of flights lines up: no flight found departs {_hours(candidates.SHORTEST_STOPOVER)} or more after the one before it lands."  # fmt: skip
    if no_candidate(found):
        funnel.unavailable = lines_up
        return funnel

    # The bound on candidates, then every candidate, each way of buying the same flights kept.
    bounded = candidates.bound(of, found, specialist.best_first(wishes))
    found, funnel.before, funnel.groups_reduced = bounded.offers, bounded.before, bounded.groups_reduced  # fmt: skip
    every = candidates.build(of, found)
    if not every:
        funnel.unavailable = lines_up
        return funnel

    # The hard filter on the candidates, then the price check among the candidates left: a
    # way of buying wanted as a must is never lost to a cheaper one.
    def candidates_passing(open_candidates, predicate):
        test = specialist.passes(predicate)
        return [c for c in open_candidates if test(c)]

    on_item = [p for p in wishes.hard if p.field.level == "item"]
    funnel.passed, applied_too, set_aside_too = hard_filter(every, on_item, candidates_passing, lambda c: not c)  # fmt: skip
    funnel.applied += applied_too
    funnel.set_aside += set_aside_too
    built = candidates.cheaper(funnel.passed, by_tickets)
    funnel.remaining, funnel.price_check = built.candidates, built.price_check

    # The rows, the fork, and the cut.
    funnel.rows = specialist.rows(funnel.remaining)
    funnel.narrowed = narrow(funnel.rows, limit, wishes, specialist)
    return funnel


def stays_funnel(request: PlanRequested, offers: list[HotelOffer], translation: Translation | None, limit: int) -> Funnel:  # fmt: skip
    """The stays specialist's code between the two model calls, in order."""
    specialist = Stays(request, offers)
    funnel = Funnel(read(translation, specialist.schema(offers), stays.VOCABULARY), specialist)

    def passing(found, predicate):
        test = specialist.passes(predicate)
        return [offer for offer in found if test(offer)]

    funnel.passed, funnel.applied, funnel.set_aside = hard_filter(offers, funnel.wishes.hard, passing, lambda kept: not kept)  # fmt: skip
    funnel.remaining = funnel.passed
    funnel.rows = specialist.rows(funnel.remaining)
    funnel.narrowed = narrow(funnel.rows, limit, funnel.wishes, specialist)
    return funnel


def _between(state: PlannerState, limit: int, specialist: "Specialist") -> dict:
    """Every step of code between the two model calls, in order, and the ranking's request."""
    request = state.request
    funnel = specialist.funnel(state, limit)
    notes = list(state.notes)
    if funnel.unavailable:
        return {"unavailable": funnel.unavailable, "notes": notes}
    wishes, narrowed, specialist_candidates = funnel.wishes, funnel.narrowed, funnel.candidates

    width = max(2, len(str(len(narrowed.rows))))
    shown = {f"R{n:0{width}d}": row for n, row in enumerate(narrowed.rows, start=1)}
    predicates = wishes.soft_predicates()
    lines = [specialist.line(state, specialist_candidates, code, row, marks(row, predicates, specialist_candidates.passes)) for code, row in shown.items()]  # fmt: skip

    # Code's order of the rows shown, each in its best variant.
    in_shown = CodesOrder(narrowed.rows, wishes, specialist_candidates)
    after = [(code, in_shown.best(row)) for code, row in sorted(shown.items(), key=lambda kv: in_shown.row(kv[1]))]  # fmt: skip
    notes += _code_notes(wishes, funnel, specialist.words)

    # Above the limit, the plan's places left, filled for variety from the open rows not shown.
    if narrowed.measures is not None:
        listed = {id(row) for row in narrowed.rows}
        others = [row for row in variety.balanced(funnel.rows, narrowed.measures) if id(row) not in listed]  # fmt: skip
        in_others = CodesOrder(others, wishes, specialist_candidates)
        added, covered = variety.fill([v for _, v in after], [in_others.best(row) for row in others], plan.CAP, specialist_candidates)  # fmt: skip
        after += [(None, v) for v in added]
        if added:
            notes.append(_fill_noted(specialist.words.filled, covered))

    log.info(
        "item %s of trip %s: %d requests, %d %s after the hard filter (price check %s), %d rows, %d ranked",  # fmt: skip
        request.item, request.trip_id, state.requests, len(funnel.passed), specialist.words.many, dict(funnel.price_check or {}), len(funnel.rows), len(shown),  # fmt: skip
    )
    bought = specialist.bought
    return {
        "notes": notes,
        "shortlist": Shortlist(
            rows=[ShownRow(code=code, fares={label: bought(v) for label, v in row.variants.items()}) for code, row in shown.items()],  # fmt: skip
            request={
                "keep": RANKED_AT_MOST,
                **specialist.ranking_variables(state),
                "wishes": request.preferences,
                "hard": "; ".join(p.words() for p in funnel.applied) or "none",
                "set_aside": "; ".join(p.words() for p in funnel.set_aside) or "none",
                "soft": "\n".join(f"- {soft.words()}" for soft in wishes.soft) or "- none stated",
                "applied": "none",  # no soft predicate is applied as a filter
                "order": "; ".join(f"{n}. {key.words()}" for n, key in enumerate(wishes.keys, start=1)) or "none stated",  # fmt: skip
                "dismissed": ", ".join(wishes.dismissed) or "none stated",
                "open": narrowed.open,
                "cut": _cut_told(narrowed, specialist.words.rows),
                "count": len(shown),
                "listing": listing(wishes.keys),
                "lines": "\n".join(lines),
            },
            after=[(code, bought(v)) for code, v in after],
            bases={basis: bought(v) for basis, v in specialist.bases(funnel.remaining, specialist_candidates.asked).items()},  # fmt: skip
        ),
    }


BEST_FIRST = "the best on each of these first, then the most balanced"  # the cut, above the limit


def _unbeaten_words(narrowed: Narrowed) -> str:
    """The words for the choices kept by the cut, with its concerns, each named once."""
    names = list(dict.fromkeys(narrowed.measures.concerns))
    return f"beaten by no other choice on {', '.join(names[:-1])} and {names[-1]} together"


def _cut_told(narrowed: Narrowed, rows: str) -> str:
    """The ranking request's `cut` value: none where every open row is listed; where the cut
    was made, still none kept by code's order, and the rows kept by the cut instead."""
    if narrowed.measures is None:
        return "none"
    kept = len(narrowed.rows)
    if kept < narrowed.unbeaten_rows:
        return f"none; instead, code kept {kept} of the {narrowed.unbeaten_rows:,} {rows} {_unbeaten_words(narrowed)}: {BEST_FIRST}"  # fmt: skip
    return f"none; instead, code kept the {kept} {rows} {_unbeaten_words(narrowed)}"


def _cut_noted(narrowed: Narrowed, rows: str) -> str:
    """The note's sentence on the cut, where it was made."""
    kept = len(narrowed.rows)
    if kept < narrowed.unbeaten_rows:
        return f"Of {narrowed.open:,} {rows} open, {narrowed.unbeaten_rows:,} were {_unbeaten_words(narrowed)}; code kept {kept} of them for the model to rank: {BEST_FIRST}."  # fmt: skip
    return f"Of {narrowed.open:,} {rows} open, code kept the {kept} {_unbeaten_words(narrowed)}, for the model to rank."  # fmt: skip


def _fill_noted(sentence: str, covered: bool) -> str:
    """The note's sentence on the places filled for variety, in the specialist's words: with
    "as many as fit" where a value of an axis found no place in the plan."""
    return sentence.format(places=plan.CAP, fit="" if covered else ", as many as fit")


def _code_notes(wishes: Wishes, funnel: Funnel, words: "Words") -> list[str]:
    """The note's sentences on what code did."""
    narrowed = funnel.narrowed
    said = [f"No {words.one} met this must of the wishes, so it was set aside: {p.words()}." for p in funnel.set_aside]  # fmt: skip
    if wishes.invalid:
        n = wishes.invalid
        said.append(f"{n} of the filters, orderings, and terms said not to matter, as written from the wishes, did not fit the offers' fields or the terms open to dismissal and {'was' if n == 1 else 'were'} dropped.")  # fmt: skip
    if narrowed.measures is not None:
        said.append(_cut_noted(narrowed, words.rows))
    if funnel.before is not None:
        made = f"The offers found make {funnel.before:,} candidates, more than the {candidates.MOST_CANDIDATES:,} built for one item, so code kept"  # fmt: skip
        if funnel.groups_reduced:
            said.append(f"{made} the best one-way ticket of each journey by code's order, then the best tickets of each group of journeys, as many as fit.")  # fmt: skip
        else:
            said.append(f"{made} the best one-way tickets of each journey by code's order, as many as fit.")  # fmt: skip
    return said


# 5, the ranking, and the plan


async def _rank(ask: Ask, state: PlannerState, specialist: "Specialist") -> PlanProposed:
    request, words = state.request, specialist.words
    if state.unavailable:
        return plan.plan(request, [], state.notes, state.unavailable)
    notes, shortlist = list(state.notes), state.shortlist
    rows = {row.code: Row(row.code, {fare: bought for fare, bought in row.fares.items()}) for row in shortlist.rows}  # fmt: skip
    ranking = None
    if len(rows) > 1:
        try:
            codes = [variant for row in rows.values() for variant in variant_codes(row.key, row).values()]  # fmt: skip
            ranking = await ask(specialist.rank, ranking_for(codes), **shortlist.request)
        except Exception:  # every model of the chain failed (LiteLLM raises a plain Exception), or its answer could not be read
            log.exception("the rows of item %s of trip %s were not ranked", request.item, request.trip_id)  # fmt: skip
            notes.append(words.not_ranked)
    entries, dropped = read_ranking(ranking, rows)
    if dropped:
        log.warning("item %s of trip %s: entries of the ranking dropped: %s", request.item, request.trip_id, dict(dropped))  # fmt: skip
    if ranking is not None and not entries:  # the model answered, and named no row usable
        notes += [words.not_ranked, _unusable(dropped)]

    item = specialist.item(state)
    basis: dict[tuple[str, ...], str] = {}
    for name, bought in shortlist.bases.items():  # one alternative may be the cheapest and the fastest
        basis.setdefault(_ids(bought), name)
    placed: list[plan.Entry] = []
    seen: set[tuple[str, ...]] = set()

    def add(bought: list[Bought], label: str, rationale: str) -> None:
        ids = _ids(bought)
        if ids in seen:
            return
        seen.add(ids)
        offered, total = item(bought)
        name = basis.get(ids)
        alternative = Alternative(
            basis=name or "other",
            label=LABEL[name] if name else label,
            rationale=rationale if label == RANKED_LABEL or not name else words.rationale[name],
            offered=offered,
            total=total,
        )
        placed.append(plan.Entry(alternative, name is not None))

    for n, entry in enumerate(entries, start=1):
        add(entry.candidate, RANKED_LABEL, _ranked_rationale(n, len(rows), entry.gives_up))
    named = {entry.code for entry in entries}
    for code, bought in shortlist.after:
        if code is None or code not in named:
            add(bought, words.another, words.in_codes_order)
    for bought in shortlist.bases.values():
        add(bought, words.another, words.in_codes_order)
    return plan.plan(request, placed, notes, open_rows=(shortlist.request["open"], words.rows))


REASONS = {
    "unknown_code": "naming a code not shown",
    "repeated": "naming a row already named",
    "past_limit": f"past the first {RANKED_AT_MOST}",
}


def _unusable(dropped: Counter) -> str:
    """The note's sentence on a ranking naming no row usable: how many of its entries were
    dropped, and why, by the counts kept when it was read."""
    n = sum(dropped[reason] for reason in DROPPED)
    if not n:
        return "The model's ranking named no row."
    why = [f"{dropped[reason]} {REASONS[reason]}" for reason in DROPPED if dropped[reason]]
    listed = why[0] if len(why) == 1 else f"{', '.join(why[:-1])} and {why[-1]}"
    return f"The model's ranking named no row usable: {n} {'entry' if n == 1 else 'entries'} of it {'was' if n == 1 else 'were'} dropped, {listed}."  # fmt: skip


def _ranked_rationale(n: int, shown: int, said: str) -> str:
    """The model's place for the row, and what it gives up in the model's words, a figure
    included: the words are the model's, and every fact of the alternative is code's."""
    rationale = f"Ranked {n} of {shown} by the model for the travellers' wishes."
    if said.strip():
        rationale += f" It gives up: {gives_up(said)}"
    return rationale


def _by_group(offers: list[GroupOffers]) -> candidates.Offers:
    return {tuple(g.group): [candidates.legs_of(offer, tuple(g.group)) for offer in g.offers] for g in offers}  # fmt: skip


def _candidate_bought(candidate: candidates.Candidate) -> list[Bought]:
    return [Bought(offer_id=offer.offer_id, group=list(group)) for offer, group in zip(candidate.offers, candidate.split, strict=True)]  # fmt: skip


def _stay_bought(offer: HotelOffer) -> list[Bought]:
    return [Bought(offer_id=offer.offer_id, group=[])]


def _ids(bought: list[Bought]) -> tuple[tuple[tuple[int, ...], str], ...]:
    """An alternative by its offers, each by its group and its id."""
    return tuple((tuple(b.group), b.offer_id) for b in bought)


def _flights_of(state: PlannerState):
    """Each offer found by its group and its id: an id alone may name offers of two groups."""
    index = {(tuple(g.group), offer.offer_id): offer for g in state.offers for offer in g.offers}
    return lambda bought: flights.flights_item([(index[(tuple(b.group), b.offer_id)], tuple(b.group)) for b in bought])  # fmt: skip


def _stay_of(state: PlannerState):
    index = {offer.offer_id: offer for offer in state.stays}
    return lambda bought: stays.stay_item(index[bought[0].offer_id])


# The words of each specialist's plan, and the specialists


NOT_TRANSLATED = "The travellers' wishes were not weighed for the filters: the model gave no usable answer, so code wrote no filter and no ordering of theirs."  # fmt: skip
NOT_RANKED = "The travellers' wishes were not weighed in the ranking: the model gave no usable answer, so the choices of flights are in code's order, the travellers' own ordering first, then price against convenience."  # fmt: skip
STAYS_NOT_RANKED = "The travellers' wishes were not weighed in the ranking: the model gave no usable answer, so the stays are in code's order, the travellers' own ordering first, then price against convenience."  # fmt: skip
RANKED_LABEL = "Put first for the wishes"
IN_CODES_ORDER = "Another choice of flights, in code's order: the travellers' own ordering first, then price against convenience."  # fmt: skip
STAYS_IN_CODES_ORDER = "Another stay, in code's order: the travellers' own ordering first, then price against convenience."  # fmt: skip
# The note's sentence on the plan's variety, with {places} and {fit} left open
FILLED = "Then, for Booking, up to the plan's {places} alternatives: one choice for each departure time of day (in three-hour bands, each journey), airline, airport and pair of days not yet among those above, these taking turns in that order{fit}, then the next choices that are not near-copies of one above (the same airlines and days, every departure within an hour, the price within 2 percent); each the most balanced of those left on price, convenience and the soft wishes together, every measure scaled and summed, with no weights."  # fmt: skip
STAYS_FILLED = "Then, for Booking, up to the plan's {places} alternatives: one stay for each hotel and pair of dates not yet among those above, the two taking turns{fit}, then the next stays; each the most balanced of those left on price, stars, dates, nights, terms and the soft wishes together, every measure scaled and summed, with no weights."  # fmt: skip
RATIONALE = {
    "cheapest": "The lowest total of every alternative on the dates asked for.",
    "fastest": "The least time travelling of every choice of flights on the dates asked for.",
    "best value": "The cheapest flights on the dates asked for with every journey nonstop.",
}
STAYS_RATIONALE = {
    "cheapest": "The lowest total of every stay on the dates asked for.",
    "best value": "The cheapest stay of four stars or more on the dates asked for.",
}
LABEL = {"cheapest": "Cheapest", "fastest": "Fastest", "best value": "Best value"}


@dataclass(frozen=True)
class Words:
    one: str  # one alternative, such as "stay"
    many: str  # the candidates, as the log names them
    rows: str  # the rows, as the note names them
    another: str  # the label of an alternative neither ranked nor a basis
    in_codes_order: str
    filled: str  # the note's sentence on the places filled for variety
    not_ranked: str
    rationale: dict[str, str]


@dataclass(frozen=True)
class Specialist:
    """What differs between the two specialists, around the shared pipeline."""

    translate: str  # the translation's prompt
    rank: str  # the ranking's prompt; its typed answer is built for each call (`ranking_for`)
    words: Words
    translation_variables: Callable[[PlannerState], dict]
    funnel: Callable[[PlannerState, int], Funnel]
    line: Callable[[PlannerState, Any, str, Row, str], str]  # the state, the candidates, a code, a row, its marks
    ranking_variables: Callable[[PlannerState], dict]
    bases: Callable[[list, Any], dict]  # the candidates or stays left, and the dates asked for
    bought: Callable[[Any], list[Bought]]
    item: Callable[[PlannerState], Callable[[list[Bought]], tuple]]


def _flights_ranking(state: PlannerState) -> dict:
    every = [offer for g in state.offers for offer in g.offers]
    return {"currency": every[0].price.currency, "item": flights.item_text(state.request), "fares": flights.fares_text(every)}  # fmt: skip


def _stays_ranking(state: PlannerState) -> dict:
    offers = state.stays
    return {"currency": offers[0].total.currency, "item": stays.item_text(state.request, offers[0].rooms), "rate_plans": stays.rate_plans_text(offers)}  # fmt: skip


FLIGHTS = Specialist(
    translate="translate_flights",
    rank="rank_flights",
    words=Words("choice of flights", "candidates", "choices of flights", "Another choice of flights", IN_CODES_ORDER, FILLED, NOT_RANKED, RATIONALE),  # fmt: skip
    translation_variables=_flights_translation,
    funnel=lambda state, limit: flights_funnel(state.request, state.offers, state.translation, limit),  # fmt: skip
    line=lambda state, candidates, code, row, marked: flights.row_line(code, row, candidates.journeys, marked),  # fmt: skip
    ranking_variables=_flights_ranking,
    bases=flights.bases,
    bought=_candidate_bought,
    item=_flights_of,
)

STAYS = Specialist(
    translate="translate_stays",
    rank="rank_stays",
    words=Words("stay", "stays", "choices of a hotel and dates", "Another stay", STAYS_IN_CODES_ORDER, STAYS_FILLED, STAYS_NOT_RANKED, STAYS_RATIONALE),  # fmt: skip
    translation_variables=_stays_translation,
    funnel=lambda state, limit: stays_funnel(state.request, state.stays, state.translation, limit),  # fmt: skip
    line=lambda state, candidates, code, row, marked: stays.row_line(code, row, candidates.codes[row.key[0]], marked),  # fmt: skip
    ranking_variables=_stays_ranking,
    bases=stays.bases,
    bought=_stay_bought,
    item=_stay_of,
)


# Small helpers


def _hours(minutes: int) -> str:
    """A number of minutes in whole hours, in words, such as "three hours"."""
    words = {1: "one hour", 2: "two hours", 3: "three hours", 4: "four hours"}
    return words.get(minutes // 60, f"{minutes // 60} hours") if minutes % 60 == 0 else f"{minutes} minutes"  # fmt: skip


def _too_many_journeys(wanted: FlightsWanted | StayWanted) -> str | None:
    """Why the flights have more journeys than MOST_JOURNEYS, or None."""
    if wanted.kind != "flights" or len(wanted.journeys) <= flights.MOST_JOURNEYS:
        return None
    return f"The Planner does not plan more than {flights.MOST_JOURNEYS} journeys in one item: this item has {len(wanted.journeys)}."  # fmt: skip


def _too_many_searches(request: PlanRequested) -> str | None:
    """Why the flights need more searches of the airline than MOST_SEARCHES, or None.

    The searches are counted before any is made, and the count stops once above the most."""
    wanted = request.wanted
    if wanted.kind != "flights" or flights.searches(request) <= flights.MOST_SEARCHES:
        return None
    routes = [f"{j.origin} to {j.destination}" for j in wanted.journeys]
    listed = routes[0] if len(routes) == 1 else f"{', '.join(routes[:-1])}{',' if len(routes) > 2 else ''} and {routes[-1]}"  # fmt: skip
    return f"The Planner does not search more than {flights.MOST_SEARCHES} times for one item: the journeys {listed} need more than {flights.MOST_SEARCHES} searches of the airline, one for each journey and for each group of journeys sold as one ticket, on each day or combination of days of their windows."  # fmt: skip


def _too_wide(wanted: FlightsWanted | StayWanted) -> str | None:
    """Why the item's window is too wide for the Planner to search, or None.

    The Trip checks a window too; this guard keeps a huge window from the supplier searches.
    Only numbers of days are compared, so no date arithmetic is done on a huge number of days.
    """
    said = f"The Planner does not search a window of more than {WIDEST} days either way of a day"
    if wanted.kind == "flights":
        for journey in wanted.journeys:
            before, after = journey.days_before or 0, journey.days_after or 0
            if before > WIDEST or after > WIDEST:
                return f"{said}: the journey from {journey.origin} to {journey.destination} may depart {before} days before {journey.departure_date} and {after} days after it."  # fmt: skip
        return None
    ends = [
        ("begin", wanted.earliest_check_in or wanted.check_in, wanted.latest_check_in or wanted.check_in),  # fmt: skip
        ("end", wanted.earliest_check_out or wanted.check_out, wanted.latest_check_out or wanted.check_out),  # fmt: skip
    ]
    for end, first, last in ends:
        if (last - first).days > 2 * WIDEST:
            return f"{said}: the stay in {wanted.city} may {end} on any of {(last - first).days + 1} days, from {first} to {last}."  # fmt: skip
    return None
