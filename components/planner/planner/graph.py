"""The Planner's graph: one item of a trip per request, planned by the specialist for its kind.

A first node reads what is wanted and routes to the flights specialist or the stays
specialist. An item too wide or too large to search (`guards.py`) is searched on no day, and
its plan has no alternative.

Both specialists run the same pipeline (`specialists.py`). Code does what is exact and
exhaustive, and the model is called at most twice for an item, whatever the number of offers
(no ranking is asked of a single row):

1. The search fetches every offer of every day: for flights, every day of the window for
   each group of journeys of every way of dividing them into tickets (a one-way ticket for
   one journey, one ticket covering several); for a stay, every pair of dates of the range.
2. The validator drops every offer no longer valid.
3. The planner node asks the model for the translation: the wishes as hard predicates, soft
   requirements, order keys, and what does not matter, against a schema of the offers' fields.
4. Code, in between (`funnel.py`). For flights: the hard filter on the offers, the bound on
   candidates, every candidate built (one ticket or several, covering every journey once),
   the hard filter on the candidates, then the price check. For a stay: the hard filter on
   the offers. Then for both: the rows, the fork on PLANNER_RANK_ROWS, and above it the cut
   (`concerns.py`).
5. The rank node asks the model to rank the rows, listed in the parties' own order where
   they gave one and by day otherwise, and code assembles the plan, one alternative a row:
   the ranked rows in the model's order, each with what the model says it gives up as its
   rationale, then the other rows shown in code's order, then the places left filled for
   variety from the other open rows (`variety.py`), less a place for each basis with its row
   not yet in the plan, then the rows of those bases. The bases are the cheapest, the
   fastest, and the best value of the flights on the dates asked for, and the cheapest and
   the best value of the stays on the dates asked for, each a mark on its fare; one fare may
   hold several. Each alternative shows up to four of its row's fares (`plan.py`), each
   marked with the likings broken by it and kept by another fare shown with it.

A price range placed on the item is listed in the item's text for both models, and code
writes a predicate on the item's total for each end of it (`wishes.py`), a firm end among the
hard predicates and a liking among the soft ones. No price, time, flight number, or hotel of
a plan is typed by a model: a rationale's words are the model's, and the facts of an
alternative are code's.
When the model gives no usable answer (its call fails, or its answer cannot be read, or its
ranking names no row usable), code writes no filter or keeps its own order, and the plan's
note says that the wishes were not weighed. The note also names each cut made by code: the
rows kept by the cut, the offers reduced under the bound on candidates, an item of more than
MOST_JOURNEYS_SPLIT journeys covered in two ways only, and the alternatives past the plan's
places or its size; and it says how the places after the rows shown were filled (`notes.py`).
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from agentic_eda.hydration import Hydration
from travel_agency.events.planning import PlanProposed, PlanRequested

from . import candidates, flights, guards, notes, plan, settings, stays, variety
from .facts import Row, variant_codes
from .funnel import Funnel
from .narrowing import Order
from .ranking import RANKED_AT_MOST, Entry, broken, listing, marks, ranking_for, read_ranking
from .specialists import FLIGHTS, STAYS, Specialist
from .state import Bought, GroupOffers, PlannerState, RowFare, RowFares, Shortlist, ShownRow
from .suppliers import Airline, HotelOffer, Hotels
from .wishes import Translation

Ask = Callable[..., Awaitable[BaseModel]]

log = logging.getLogger("PlannerAgent")

# The Planner's own classes held by the graph's state: of its own classes, the checkpointer
# restores only these, beside LangGraph's own safe types (dates, times, and decimals among them).
CHECKPOINTED = (PlanRequested, PlanProposed, Translation, Shortlist, GroupOffers, HotelOffer)


def build_graph(
    *,
    ask: Ask,
    airline: Airline,
    hotels: Hotels,
    hydration: Hydration,
    rank_rows: int | None = None,
):
    """The graph; `rank_rows` is PLANNER_RANK_ROWS, read from the environment where not given."""
    limit = settings.rank_rows() if rank_rows is None else rank_rows

    async def route(state: PlannerState) -> dict:
        # The checkpoint is kept per item, so a new request starts from a clean state: every
        # value but the request back to its default, the context and the guards' reason set.
        context = await hydration.context_for(str(state.request.trip_id))
        unavailable = guards.not_searched(state.request)
        fresh = PlannerState(request=state.request, context=context, unavailable=unavailable)
        return {name: value for name, value in fresh if name != "request"}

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

    first_steps = ["flights_search", "stays_search", "flights_rank", "stays_rank"]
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
        .add_conditional_edges("route", _first_step, first_steps)
        .add_conditional_edges(
            "flights_search", _after_search, ["flights_validator", "flights_rank"]
        )
        .add_conditional_edges(
            "flights_validator", _after_validation, ["flights_planner", "flights_rank"]
        )
        .add_edge("flights_planner", "flights_candidates")
        .add_edge("flights_candidates", "flights_rank")
        .add_edge("flights_rank", END)
        .add_conditional_edges("stays_search", _after_search, ["stays_validator", "stays_rank"])
        .add_conditional_edges(
            "stays_validator", _after_validation, ["stays_planner", "stays_rank"]
        )
        .add_edge("stays_planner", "stays_rows")
        .add_edge("stays_rows", "stays_rank")
        .add_edge("stays_rank", END)
        .compile(
            checkpointer=InMemorySaver(
                serde=JsonPlusSerializer(allowed_msgpack_modules=CHECKPOINTED)
            )
        )
    )


def _kind(state: PlannerState) -> str:
    return "flights" if state.request.wanted.kind == "flights" else "stays"


def _then(step: str) -> Callable[[PlannerState], str]:
    """The router to the specialist's next step, or, for an item with a reason for being
    unavailable, straight to the plan with no alternative and its reason: the one rule of an
    unavailable item, applied after the route, the search, and the validator."""

    def routed(state: PlannerState) -> str:
        return f"{_kind(state)}_rank" if state.unavailable else f"{_kind(state)}_{step}"

    return routed


_first_step = _then("search")  # an item not searched has its reason from the guards
_after_search = _then("validator")
_after_validation = _then("planner")


# 1, the search, and 2, the validator


async def _search_flights(airline: Airline, state: PlannerState) -> dict:
    request = state.request
    journeys = request.wanted.journeys
    try:
        found = await flights.search(airline, request, candidates.splits(len(journeys)))
    except LookupError as refused:  # the airline's own reason for refusing the question
        route = " and ".join(f"{j.origin} to {j.destination}" for j in journeys)
        return {"unavailable": f"The airline refused to search {route}: {refused}"}
    offers = [
        GroupOffers(group=list(group), offers=offered) for group, offered in found.offers.items()
    ]
    said = list(state.notes)
    if len(journeys) > candidates.MOST_JOURNEYS_SPLIT:
        said.append(notes.two_ways_only(len(journeys)))
    for k, journey in enumerate(journeys):
        if not any(k in g.group and g.offers for g in offers):
            route = f"{journey.origin} to {journey.destination}"
            on = ", ".join(str(day) for day in flights.window(journey))
            reason = f"The airline offered no flight from {route} on {on}."
            return {"unavailable": reason, "requests": found.requests, "notes": said}
    return {"offers": offers, "requests": found.requests, "notes": said}


def _validate_flights(state: PlannerState) -> dict:
    offers = [GroupOffers(group=g.group, offers=candidates.valid(g.offers)) for g in state.offers]
    for k, journey in enumerate(state.request.wanted.journeys):
        if not any(k in g.group and g.offers for g in offers):
            route = f"{journey.origin} to {journey.destination}"
            return {"unavailable": f"Every offer found from {route} has expired."}
    return {"offers": offers}


async def _search_stays(hotels: Hotels, state: PlannerState) -> dict:
    request = state.request
    wanted = request.wanted
    said = list(state.notes)
    if wanted.check_out <= wanted.check_in:
        reason = (
            f"The stay in {wanted.city} has no night: "
            f"it ends on {wanted.check_out}, not after it begins on {wanted.check_in}."
        )
        return {"unavailable": reason}
    try:
        found = await stays.search(hotels, request)
    except LookupError as refused:  # the hotels' refusal, or rooms too few by their field
        return {"unavailable": f"The hotels refused to search {wanted.city}: {refused}"}
    asked = stays.asked_rooms(wanted)
    if found.rooms != asked:
        said.append(notes.rooms_raised(found.rooms, asked))
    if not found.offers:
        starts, ends = stays.ranges(wanted)
        first, last = min([*starts, wanted.check_in]), max([*ends, wanted.check_out])
        reason = f"The hotels offered no room in {wanted.city} from {first} to {last}."
        return {"unavailable": reason, "notes": said, "requests": found.requests}
    return {"stays": found.offers, "notes": said, "requests": found.requests}


def _validate_stays(state: PlannerState) -> dict:
    now = datetime.now(UTC)
    offers = [offer for offer in state.stays if offer.valid_until > now]
    if not offers:
        return {"unavailable": f"Every offer found in {state.request.wanted.city} has expired."}
    return {"stays": offers}


# 3, the translation


async def _translate(ask: Ask, state: PlannerState, specialist: Specialist) -> dict:
    """The wishes as four lists for code, or none where the model gives no usable answer."""
    request = state.request
    variables = specialist.translation_variables(state)  # code's own work: a fault raises
    try:
        translation = await ask(
            specialist.translate,
            Translation,
            context=state.context or "nothing",
            wishes=request.preferences,
            **variables,
        )
    except Exception:
        # Every model of the chain failed (LiteLLM raises a plain Exception), or its answer
        # could not be read.
        log.exception(
            "the wishes of item %s of trip %s were not translated", request.item, request.trip_id
        )
        return {"translation": None, "notes": [*state.notes, notes.NOT_TRANSLATED]}
    return {"translation": translation}


# 4, code, in between


def _between(state: PlannerState, limit: int, specialist: Specialist) -> dict:
    """Every step of code between the two model calls, in order, and the ranking's request."""
    funnel = specialist.funnel(state, limit)
    said = list(state.notes)
    if funnel.unavailable:
        return {"unavailable": funnel.unavailable, "notes": said}
    narrowed, words = funnel.narrowed, specialist.words
    shown = _coded(narrowed.rows)

    # Code's order of the rows shown, each in its best variant.
    order = Order(narrowed.rows, funnel.wishes, funnel.facts)
    by_order = sorted(shown.items(), key=lambda coded: order.row(coded[1]))
    after = [(code, order.best(row)) for code, row in by_order]
    said += notes.code_notes(funnel, words)
    bases = funnel.facts.bases(funnel.remaining, funnel.wishes.dismissed)

    # Above the limit, the plan's places left, filled for variety from the open rows not shown,
    # less a place for each basis not yet in the plan.
    if narrowed.measures is not None:
        added, covered = _filled(funnel, [variant for _, variant in after], list(bases.values()))
        after += [(None, variant) for variant in added]
        if added:
            said.append(notes.fill_noted(words.filled, covered))

    _log_funnel(state, funnel, words, len(shown))
    bought = specialist.bought
    placeable = [*narrowed.rows, *(variant for _, variant in after), *bases.values()]
    return {
        "notes": said,
        "shortlist": Shortlist(
            rows=[_shown_row(code, row, bought) for code, row in shown.items()],
            request=_ranking_request(state, funnel, shown, specialist),
            after=[(code, bought(variant)) for code, variant in after],
            bases={basis: bought(variant) for basis, variant in bases.items()},
            fares=_row_fares(funnel, placeable, bought),
        ),
    }


def _coded(rows: list[Row]) -> dict[str, Row]:
    """The rows shown to the ranking, each by its code: R01 and on, of two digits or more."""
    width = max(2, len(str(len(rows))))
    return {f"R{n:0{width}d}": row for n, row in enumerate(rows, start=1)}


def _filled(funnel: Funnel, placed: list, bases: list) -> tuple[list, bool]:
    """The choices added for variety after the choices placed, from the open rows not shown,
    each in its best variant, and whether every value missing from the plan is in it: the
    plan's places, less one for each row of a basis not shown, these placed last."""
    narrowed = funnel.narrowed
    listed = {id(row) for row in narrowed.rows}
    others = [
        row for row in variety.balanced(funnel.rows, narrowed.measures) if id(row) not in listed
    ]
    order = Order(others, funnel.wishes, funnel.facts)
    row_of = {id(variant): id(row) for row in funnel.rows for variant in row.choices()}
    waiting = [basis for basis in bases if row_of[id(basis)] not in listed]
    return variety.fill(
        placed,
        [order.best(row) for row in others],
        plan.CAP,
        funnel.facts,
        then=waiting,
        row=lambda choice: row_of[id(choice)],
    )


def _row_fares(funnel: Funnel, placeable: list, bought: Callable) -> list[RowFares]:
    """Every row placeable in the plan, once, in the order of `placeable` (the rows shown, then
    the variants of the choices placed after them and of the bases): each fare with every
    liking broken by it, the fares in the plan's order (`plan.in_order`, code's order breaking
    a tie). The plan judges the likings over the fares shown in each alternative
    (`plan.py`).

    Every choice placed is a row of `funnel.rows` or one of its variants, so a failing lookup
    is a fault: a choice after the rows shown is a row's best variant; a basis of flights is a
    candidate left, the only one of its flights in its fares after the price check, so a
    variant of its row; and a basis of a stay is the first of the stays on its dates by the
    total or by the general value, which within one hotel on one pair of dates follows the
    total, so the basis is the cheapest of its own row, and the first of its rate plan there,
    never one of the offers left out of a row."""
    place = {id(variant): n for n, row in enumerate(funnel.rows) for variant in row.choices()}
    place |= {id(row): n for n, row in enumerate(funnel.rows)}
    needed = dict.fromkeys(place[id(choice)] for choice in placeable)
    rows = [funnel.rows[n] for n in needed]
    facts = funnel.facts
    order = Order(rows, funnel.wishes, facts)
    predicates = funnel.wishes.soft_predicates()
    found = []
    for row in rows:
        by_label = broken(row, predicates, facts.passes)
        fares = sorted(row.variants.items(), key=lambda fare: order.candidate(fare[1]))
        measures = [
            (len(by_label[label]), facts.price(variant), facts.flexibility(variant))
            for label, variant in fares
        ]
        found.append(
            RowFares(
                fares=[
                    RowFare(bought=bought(fares[n][1]), broken=by_label[fares[n][0]])
                    for n in plan.in_order(measures)
                ]
            )
        )
    return found


def _shown_row(code: str, row: Row, bought: Callable) -> ShownRow:
    fares = {label: bought(variant) for label, variant in row.variants.items()}
    return ShownRow(code=code, fares=fares)


def _ranking_request(
    state: PlannerState, funnel: Funnel, shown: dict[str, Row], specialist: Specialist
) -> dict:
    """The values of the ranking's prompt."""
    wishes, narrowed, facts = funnel.wishes, funnel.narrowed, funnel.facts
    predicates = wishes.soft_predicates()
    lines = []
    for code, row in shown.items():
        lines.append(facts.line(code, row, marks(row, predicates, facts.passes)))
    order = "; ".join(f"{n}. {key.words()}" for n, key in enumerate(wishes.keys, start=1))
    return {
        "keep": RANKED_AT_MOST,
        **specialist.ranking_variables(state),
        "wishes": state.request.preferences,
        "hard": "; ".join(p.words() for p in funnel.applied) or "none",
        "set_aside": "; ".join(p.words() for p in funnel.set_aside) or "none",
        "soft": "\n".join(f"- {soft.words()}" for soft in wishes.soft) or "- none stated",
        "order": order or "none stated",
        "dismissed": ", ".join(wishes.dismissed) or "none stated",
        "open": narrowed.open,
        "cut": notes.cut_told(narrowed, specialist.words.rows),
        "count": len(shown),
        "listing": listing(wishes.keys),
        "lines": "\n".join(lines),
    }


def _log_funnel(state: PlannerState, funnel: Funnel, words: notes.Words, shown: int) -> None:
    request = state.request
    log.info(
        (
            "item %s of trip %s: %d requests, %d %s after the hard filter (price check %s), "
            "%d rows, "
            "%d ranked"
        ),
        request.item,
        request.trip_id,
        state.requests,
        len(funnel.passed),
        words.many,
        dict(funnel.price_check or {}),
        len(funnel.rows),
        shown,
    )


# 5, the ranking, and the plan


async def _rank(ask: Ask, state: PlannerState, specialist: Specialist) -> PlanProposed:
    request, words = state.request, specialist.words
    if state.unavailable:
        return plan.plan(request, [], state.notes, state.unavailable)
    said, shortlist = list(state.notes), state.shortlist
    rows = {row.code: Row(row.code, dict(row.fares)) for row in shortlist.rows}
    ranking = None
    if len(rows) > 1:
        # code's own work: a fault raises
        codes = [
            variant for row in rows.values() for variant in variant_codes(row.key, row).values()
        ]
        try:
            ranking = await ask(specialist.rank, ranking_for(codes), **shortlist.request)
        except Exception:
            # Every model of the chain failed (LiteLLM raises a plain Exception), or its answer
            # could not be read.
            log.exception(
                "the rows of item %s of trip %s were not ranked", request.item, request.trip_id
            )
            said.append(words.not_ranked)
    entries, dropped = read_ranking(ranking, rows)
    if dropped:
        log.warning(
            "item %s of trip %s: entries of the ranking dropped: %s",
            request.item,
            request.trip_id,
            dict(dropped),
        )
    if ranking is not None and not entries:  # the model answered, and named no row usable
        said += [words.not_ranked, notes.unusable(dropped)]
    placed = _assembled(entries, shortlist, words, len(rows))
    return plan.plan(
        request,
        placed,
        said,
        open_rows=(shortlist.open, words.rows),
        rows=shortlist.fares,
        item=specialist.item(state),
    )


def _assembled(
    entries: list[Entry], shortlist: Shortlist, words: notes.Words, shown: int
) -> list[plan.Entry]:
    """The plan's rows, in order, each once: the ranked rows in the model's order, each in the
    fare named by the ranking; then the rows of `shortlist.after` not ranked (the rows shown,
    in code's order, then the rows added for variety), each in the first of its fares in the
    plan's order (`plan.in_order`); then the row of each basis not yet in the plan, in that
    basis's fare. Every fare holding a basis is marked with it. An alternative with a basis on
    its first fare takes the label naming its bases, and their rationales but for the model's
    rationale of a ranked row."""
    named = {entry.code for entry in entries}
    fare_of = {
        _ids(fare.bought): (r, n)
        for r, row in enumerate(shortlist.fares)
        for n, fare in enumerate(row.fares)
    }
    marks: dict[int, dict[int, list[str]]] = {}  # each row's fares holding a basis
    for name, bought in shortlist.bases.items():
        r, n = fare_of[_ids(bought)]
        marks.setdefault(r, {}).setdefault(n, []).append(name)
    # each row placed: its first fare, its words where that fare holds no basis, and whether
    # its rationale is the model's
    rows: dict[int, tuple[int, str, str, bool]] = {}
    for n, entry in enumerate(entries, start=1):
        r, fare = fare_of[_ids(entry.candidate)]
        said = notes.ranked_rationale(n, shown, entry.gives_up)
        rows[r] = (fare, notes.RANKED_LABEL, said, True)
    for code, bought in shortlist.after:
        if code is None or code not in named:
            reason = words.in_codes_order if code is not None else words.added
            rows.setdefault(fare_of[_ids(bought)][0], (0, words.another, reason, False))
    for bought in shortlist.bases.values():
        r, fare = fare_of[_ids(bought)]
        rows.setdefault(r, (fare, words.another, words.in_codes_order, False))
    placed: list[plan.Entry] = []
    for r, (first, label, rationale, by_model) in rows.items():
        bases = marks.get(r, {}).get(first, [])
        if bases:
            label = notes.bases_label(bases)
            rationale = rationale if by_model else " ".join(words.rationale[b] for b in bases)
        held = tuple((n, tuple(names)) for n, names in marks.get(r, {}).items())
        placed.append(plan.Entry(plan.Placed(r, first, label, rationale, held), bool(held)))
    return placed


def _ids(bought: list[Bought]) -> tuple[tuple[tuple[int, ...], str], ...]:
    """An alternative by its offers, each by its group and its id."""
    return tuple((tuple(b.group), b.offer_id) for b in bought)
