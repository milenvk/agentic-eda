"""The Planner's graph: one item of a trip per request, planned by the specialist for its kind.

A first node reads what is wanted and routes to the flights specialist or the stays
specialist. Each specialist is a planner node, a search, a validator, and a rank node. The
planner node turns the travellers' wishes into the limits of the search, a limit only for a
wish stated as a must. The search asks the supplier in code, on every day of a window, and
searches again without a limit that found nothing; a window of more than three days either
way is searched on no day, and its plan has no alternative. The validator checks two things
in code, never with a model: that offers are still valid, and that a journey departs after
the one before it lands. A budget placed on the item removes no offer and reorders none:
the Booking agent judges whether an alternative is over it. The rank node asks the model
which offers to put first, and code puts every other offer after them, cheapest first.

The model judges twice, in the brief and in the order. Code fetches, checks, prices, and
carries every fact, so a price or a flight time in a plan is never retyped by a model.
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field, ValidationError

from agentic_eda.contracts import data_of, meanings_of
from agentic_eda.hydration import Hydration
from travel_agency.events.planning import (
    Alternative,
    FlightItem,
    FlightsWanted,
    Money,
    Offer,
    OriginDestination,
    PlanProposed,
    PlanRequested,
    StayItem,
    StayWanted,
    Ticket,
)

from . import tickets
from .suppliers import Airline, FlightOffer, HotelOffer, Hotels, StayQuestion, TooFewRooms

CAP = 64  # the most alternatives a plan holds
LISTED = 100  # the most whole tickets shown to the order step; above it, each journey's offers
FIRST = 10  # the most offers named by the order step to put first
FIRST_PER_JOURNEY = 5  # the same, for each journey, when journeys are listed apart
WIDEST = 3  # the most days either way of a day asked for, in a window searched by the Planner
EVENT_BYTES = 524_288 - 4_096  # an event's data at most: 512 KB, less room for its envelope

Ask = Callable[..., Awaitable[BaseModel]]

log = logging.getLogger("PlannerAgent")


class FlightsBrief(BaseModel):
    """The limits of the flight search, each one written only for a wish stated as a must."""

    max_stops: int | None = Field(
        ge=0, description="The most stops a journey may have: 0 for nonstop flights only. Null means no limit."  # fmt: skip
    )
    max_price: float | None = Field(
        description="The most the whole ticket may cost, all travellers together. Null means no limit."  # fmt: skip
    )
    departure_dates: list[date | None] = Field(
        description="Per journey in travel order, the one day allowed by a must within the "
        "journey's window, or null where any day will do. Empty when no must names a day."
    )


class StayBrief(BaseModel):
    """The limits of the hotel search, each one written only for a wish stated as a must."""

    max_price: float | None = Field(
        description="The most the whole stay may cost, every room and night together. Null means no limit."  # fmt: skip
    )
    area: str | None = Field(
        description="A word required in the hotel's area, such as Alfama. Null means no limit."
    )
    check_in: date | None = Field(
        description="The one day allowed by a must for the stay to begin, within its range. Null means any."
    )
    check_out: date | None = Field(
        description="The one day allowed by a must for the stay to end, within its range. Null means any."
    )


NO_FLIGHTS_LIMIT = FlightsBrief(max_stops=None, max_price=None, departure_dates=[])
NO_STAY_LIMIT = StayBrief(max_price=None, area=None, check_in=None, check_out=None)


class Choice(BaseModel):
    """One offer to put first."""

    code: str = Field(description="The offer's code, copied exactly as listed.")
    reason: str = Field(description="One sentence on why this offer is put where it is.")


class Order(BaseModel):
    """The offers to put first, best first."""

    choices: list[Choice]


class PlannerState(BaseModel):
    request: PlanRequested
    context: str = ""
    briefed: bool = True  # false when the brief's model call failed, so no limit was written
    notes: list[str] = []  # sentences for the plan's note
    unavailable: str | None = None  # why the plan holds no alternative
    flights_brief: FlightsBrief | None = None
    stay_brief: StayBrief | None = None
    asked_days: list[date] = []  # per journey, the day of the dates asked for
    found: list[list[FlightOffer]] = []  # per journey, every offer found over its days
    asked_stay: tuple[date, date] | None = None  # the nights asked for
    stays: list[HotelOffer] = []  # every offer found over the stay's days
    price_limit: Decimal | None = None  # a must on the price, while something meets it
    plan: PlanProposed | None = None


def build_graph(*, ask: Ask, airline: Airline, hotels: Hotels, hydration: Hydration):
    async def route(state: PlannerState) -> dict:
        # The checkpoint is kept per item, so a new request starts from a clean state.
        fresh = PlannerState(request=state.request)
        fresh.context = await hydration.context_for(str(state.request.trip_id))
        fresh.unavailable = _too_wide(state.request.wanted)
        return {name: getattr(fresh, name) for name in PlannerState.model_fields if name != "request"}  # fmt: skip

    def specialist(state: PlannerState) -> str:
        kind = "flights" if state.request.wanted.kind == "flights" else "stay"
        return f"{kind}_rank" if state.unavailable else f"{kind}_planner"  # a window too wide: no search

    async def flights_planner(state: PlannerState) -> dict:
        brief, briefed = await _brief(ask, "brief_flights", FlightsBrief, NO_FLIGHTS_LIMIT, state)
        return {"flights_brief": brief, "briefed": briefed}

    async def stay_planner(state: PlannerState) -> dict:
        brief, briefed = await _brief(ask, "brief_stay", StayBrief, NO_STAY_LIMIT, state)
        return {"stay_brief": brief, "briefed": briefed}

    async def flights_search(state: PlannerState) -> dict:
        return await _search_flights(airline, state)

    async def stay_search(state: PlannerState) -> dict:
        return await _search_stays(hotels, state)

    async def flights_rank(state: PlannerState) -> dict:
        return {"plan": await _rank_flights(ask, state)}

    async def stay_rank(state: PlannerState) -> dict:
        return {"plan": await _rank_stays(ask, state)}

    return (
        StateGraph(PlannerState)
        .add_node("route", route)
        .add_node("flights_planner", flights_planner)
        .add_node("flights_search", flights_search)
        .add_node("flights_validator", _validate_flights)
        .add_node("flights_rank", flights_rank)
        .add_node("stay_planner", stay_planner)
        .add_node("stay_search", stay_search)
        .add_node("stay_validator", _validate_stays)
        .add_node("stay_rank", stay_rank)
        .add_edge(START, "route")
        .add_conditional_edges("route", specialist, ["flights_planner", "stay_planner", "flights_rank", "stay_rank"])  # fmt: skip
        .add_edge("flights_planner", "flights_search")
        .add_edge("flights_search", "flights_validator")
        .add_edge("flights_validator", "flights_rank")
        .add_edge("flights_rank", END)
        .add_edge("stay_planner", "stay_search")
        .add_edge("stay_search", "stay_validator")
        .add_edge("stay_validator", "stay_rank")
        .add_edge("stay_rank", END)
        .compile(checkpointer=InMemorySaver())
    )


# The planner nodes


async def _brief(ask: Ask, prompt: str, answer: type, no_limit, state: PlannerState):
    """The limits of the search from the wishes, or none where the model cannot be reached."""
    request = state.request
    try:
        brief = await ask(
            prompt,
            answer,
            request=json.dumps(data_of(request)),
            meanings=meanings_of(PlanRequested),
            context=state.context or "nothing",
            preferences=request.preferences,
        )
    except Exception:  # every model of the chain failed: LiteLLM raises a plain Exception
        log.exception("the brief of item %s of trip %s was written by rule", request.item, request.trip_id)  # fmt: skip
        return no_limit, False
    return brief, True


# The flights specialist


async def _search_flights(airline: Airline, state: PlannerState) -> dict:
    request, brief = state.request, state.flights_brief
    stops = 1 if brief.max_stops is None else brief.max_stops
    party = (request.adults, request.children)
    notes, found, asked_days = list(state.notes), [], []

    async def search(journey: OriginDestination, days: list[date], max_stops: int) -> list[FlightOffer]:
        offers = []
        for day in days:
            on_the_day = journey.model_copy(update={"departure_date": day, "days_before": None, "days_after": None})  # fmt: skip
            offers += [o for o in await airline.search(on_the_day, *party, max_stops) if o.stops <= max_stops]  # fmt: skip
        return offers

    for number, journey in enumerate(request.wanted.journeys):
        route = f"{journey.origin} to {journey.destination}"
        days = _window(journey)
        must = _at(brief.departure_dates, number)
        searched = [must] if must in days else days
        try:
            offers = await search(journey, searched, stops)
            if not offers and searched != days:
                notes.append(f"No flight from {route} was found on {must}, the day asked for in the wishes, so every day of the window is planned.")  # fmt: skip
                searched = days
                offers = await search(journey, searched, stops)
            if not offers and stops == 0:
                notes.append(f"No nonstop flight from {route} was found, so the plan holds flights with a stop.")  # fmt: skip
                offers = await search(journey, searched, 1)
        except LookupError as refused:  # the airline's own reason for refusing the question
            return {"unavailable": f"The airline refused to search {route}: {refused}", "notes": notes}  # fmt: skip
        if not offers:
            on = ", ".join(str(day) for day in searched)
            return {"unavailable": f"The airline offered no flight from {route} on {on}.", "notes": notes}  # fmt: skip
        found.append(offers)
        asked_days.append(searched[0] if len(searched) == 1 else journey.departure_date)
    return {"found": found, "asked_days": asked_days, "notes": notes}


async def _validate_flights(state: PlannerState) -> dict:
    if state.unavailable:
        return {}
    request, notes = state.request, list(state.notes)
    now = datetime.now(UTC)
    layers = [[offer for offer in offers if offer.valid_until > now] for offers in state.found]
    for journey, layer in zip(request.wanted.journeys, layers, strict=True):
        if not layer:
            return {"unavailable": f"Every offer found from {journey.origin} to {journey.destination} has expired."}  # fmt: skip
    search = _Search()
    cheapest = await search.first(layers)
    if cheapest is None and search.cut:
        return {"unavailable": f"{search.note()} No ticket was found before the cut.", "notes": notes}  # fmt: skip
    if cheapest is None:
        return {"unavailable": "No ticket lines up: no flight found departs after the one before it lands."}  # fmt: skip
    limit = _limit(state.flights_brief.max_price, notes)
    if limit is not None and tickets.total(cheapest) > limit:
        notes.append(f"No ticket was found for {limit} or less, the most allowed by the wishes, so dearer tickets are planned.")  # fmt: skip
        limit = None
    return {"found": layers, "price_limit": limit, "notes": notes}


async def _rank_flights(ask: Ask, state: PlannerState) -> PlanProposed:
    request = state.request
    if state.unavailable:
        return _plan(request, [], state.notes, state.unavailable)
    notes, by_model = list(state.notes), None
    layers = state.found
    search = _Search()

    def fits(ticket: tickets.Ticket) -> bool:
        return state.price_limit is None or tickets.total(ticket) <= state.price_limit

    asked = [[o for o in layer if o.departs.date() == day] for layer, day in zip(layers, state.asked_days, strict=True)]  # fmt: skip
    nonstop = [[o for o in layer if o.stops == 0] for layer in asked]
    musts = {
        "cheapest": await search.first(asked, tickets.price, fits),
        "fastest": await search.first(asked, tickets.minutes, fits),
        "best value": await search.first(nonstop, tickets.price, fits),
    }
    item = _item_text(request)
    whole = tickets.count(asked)
    chosen: dict[tuple[str, ...], str] = {}  # per ticket put first, the model's reason
    ordered: list[tickets.Ticket] = []
    if 0 < whole <= LISTED:
        listed = await search.take(asked, LISTED, tickets.price, fits)
        codes = {f"T{n:02d}": ticket for n, ticket in enumerate(listed, start=1)}
        if len(listed) > 1:
            lines = [_ticket_line(code, ticket) for code, ticket in codes.items()]
            prompt = "order" if len(listed) <= CAP else "order_cut"
            order, by_model = await _order(ask, prompt, item=item, wishes=request.preferences, count=len(listed), offers="\n".join(lines), keep=FIRST, cap=CAP)  # fmt: skip
            for choice in _named(order, codes, FIRST):
                if tickets.ids(codes[choice.code]) not in chosen:
                    chosen[tickets.ids(codes[choice.code])] = choice.reason
                    ordered.append(codes[choice.code])
        ordered += [ticket for ticket in listed if tickets.ids(ticket) not in chosen]
    elif whole > LISTED:
        codes = {f"J{j}-{n:02d}": offer for j, layer in enumerate(asked, start=1) for n, offer in enumerate(layer, start=1)}  # fmt: skip
        lines = [_journey_line(code, offer) for code, offer in codes.items()]
        order, by_model = await _order(ask, "order_journeys", item=item, wishes=request.preferences, journeys=len(asked), count=whole, offers="\n".join(lines), keep=FIRST_PER_JOURNEY)  # fmt: skip
        named: list[list[FlightOffer]] = [[] for _ in asked]
        for choice in order:
            if choice.code in codes:
                journey = int(choice.code[1:].split("-")[0]) - 1
                if codes[choice.code] not in named[journey] and len(named[journey]) < FIRST_PER_JOURNEY:
                    named[journey].append(codes[choice.code])
        if any(named):
            # For a journey with no offer named, every offer of the journey is used, cheapest first.
            built_from = [offers or layer for offers, layer in zip(named, asked, strict=True)]
            reason = BUILT_FROM_NAMED if all(named) else BUILT_FROM_NAMED_AND_CHEAPEST
            for ticket in await search.take(built_from, CAP, tickets.price, fits):
                chosen[tickets.ids(ticket)] = reason
                ordered.append(ticket)
        ordered += await search.take(asked, CAP, tickets.price, lambda t: fits(t) and tickets.ids(t) not in chosen)  # fmt: skip

    # Across a window: the cheapest ticket of each other combination of dates, cheapest first.
    on_other_days: list[tickets.Ticket] = []
    if any(len(_window(journey)) > 1 for journey in request.wanted.journeys):
        seen = {tuple(state.asked_days)}

        def another_combination(ticket: tickets.Ticket) -> bool:
            days = tuple(offer.departs.date() for offer in ticket)
            if days in seen or not fits(ticket):
                return False
            seen.add(days)
            return True

        on_other_days = await search.take(layers, CAP, tickets.price, another_combination)

    basis = {}
    for name, ticket in musts.items():
        if ticket is not None:
            basis.setdefault(tickets.ids(ticket), name)
    notes += _weighing(state.briefed, by_model, _writes_a_limit(state.flights_brief))
    if search.cut:
        notes.append(search.note())
    sequence = ordered + on_other_days
    present = {tickets.ids(ticket) for ticket in sequence}
    sequence += [t for t in musts.values() if t is not None and tickets.ids(t) not in present]
    on_the_dates = {tickets.ids(ticket) for ticket in ordered} | set(basis)
    entries, placed = [], set()
    for ticket in sequence:
        key = tickets.ids(ticket)
        if key in placed:
            continue
        placed.add(key)
        on_asked = key in on_the_dates
        alternative = _ticket_alternative(ticket, basis.get(key), chosen.get(key), on_asked)
        entries.append(_Entry(alternative, key in basis))
    return _plan(request, entries, notes)


# The stays specialist


async def _search_stays(hotels: Hotels, state: PlannerState) -> dict:
    request, brief = state.request, state.stay_brief
    wanted = request.wanted
    notes = list(state.notes)
    asked_rooms = rooms = wanted.rooms or 1
    party = (request.adults, request.children)
    ins = _days(wanted.earliest_check_in or wanted.check_in, wanted.latest_check_in or wanted.check_in)  # fmt: skip
    outs = _days(wanted.earliest_check_out or wanted.check_out, wanted.latest_check_out or wanted.check_out)  # fmt: skip
    if brief.check_in in ins or brief.check_out in outs:
        limited_in = [brief.check_in] if brief.check_in in ins else ins
        limited_out = [brief.check_out] if brief.check_out in outs else outs
    else:
        limited_in, limited_out = ins, outs

    async def search(check_in: date, check_out: date) -> list[HotelOffer]:
        nonlocal rooms
        while True:
            question = StayQuestion(city=wanted.city, check_in=check_in, check_out=check_out, rooms=rooms)
            try:
                return await hotels.availability(question, *party)
            except TooFewRooms:
                if rooms >= request.adults:
                    raise
                rooms += 1

    nights = 0  # the pairs of days searched, each of one night or more

    async def search_all(starts: list[date], ends: list[date], asked: tuple[date, date]) -> list[HotelOffer]:
        nonlocal nights
        pairs = [asked] + [(i, o) for i in starts for o in ends if o > i and (i, o) != asked]
        offers = []
        for check_in, check_out in pairs:
            if check_out > check_in:
                nights += 1
                offers += await search(check_in, check_out)
        return offers

    asked = (_one(limited_in, wanted.check_in), _one(limited_out, wanted.check_out))
    try:
        offers = await search_all(limited_in, limited_out, asked)
        if not offers and (limited_in, limited_out) != (ins, outs):
            notes.append(f"No room in {wanted.city} was found on the days asked for in the wishes, so every day of the stay's range is planned.")  # fmt: skip
            asked = (wanted.check_in, wanted.check_out)
            offers = await search_all(ins, outs, asked)
    except LookupError as refused:  # the hotels' own reason, rooms too few included
        return {"unavailable": f"The hotels refused to search {wanted.city}: {refused}", "notes": notes}  # fmt: skip
    if rooms != asked_rooms:
        notes.append(f"The stay is planned with {rooms} rooms: the hotels refused {asked_rooms} as too few for the travellers.")  # fmt: skip
    if not nights:
        return {"unavailable": f"The stay in {wanted.city} has no night: it ends on {wanted.check_out}, not after it begins on {wanted.check_in}.", "notes": notes}  # fmt: skip
    if not offers:
        first, last = min([*ins, wanted.check_in]), max([*outs, wanted.check_out])
        return {"unavailable": f"The hotels offered no room in {wanted.city} from {first} to {last}.", "notes": notes}  # fmt: skip
    return {"stays": offers, "asked_stay": asked, "notes": notes}


def _validate_stays(state: PlannerState) -> dict:
    if state.unavailable:
        return {}
    request, brief, notes = state.request, state.stay_brief, list(state.notes)
    now = datetime.now(UTC)
    offers = [offer for offer in state.stays if offer.valid_until > now]
    if not offers:
        return {"unavailable": f"Every offer found in {request.wanted.city} has expired."}
    if brief.area:
        in_area = [o for o in offers if brief.area.casefold() in f"{o.area} {o.hotel}".casefold()]
        if in_area:
            offers = in_area
        else:
            notes.append(f"No hotel was found in {brief.area}, as the wishes asked, so hotels in every area are planned.")  # fmt: skip
    limit = _limit(brief.max_price, notes)
    if limit is not None:
        within = [o for o in offers if o.total.amount <= limit]
        if within:
            offers = within
        else:
            notes.append(f"No stay was found for {limit} or less, the most allowed by the wishes, so dearer stays are planned.")  # fmt: skip
    return {"stays": offers, "notes": notes}


async def _rank_stays(ask: Ask, state: PlannerState) -> PlanProposed:
    request = state.request
    if state.unavailable:
        return _plan(request, [], state.notes, state.unavailable)
    notes, by_model = list(state.notes), None
    check_in, check_out = state.asked_stay

    def on_the_dates(offer: HotelOffer) -> bool:
        return (offer.check_in, offer.check_out) == (check_in, check_out)

    listed = sorted((o for o in state.stays if on_the_dates(o)), key=_stay_price)
    four_stars = [o for o in listed if o.stars >= 4]
    musts = {
        "cheapest": listed[0] if listed else None,
        "best value": min(four_stars, key=_stay_price) if four_stars else None,
    }
    chosen: dict[str, str] = {}
    ordered: list[HotelOffer] = []
    if len(listed) > 1:
        codes = {f"S{n:02d}": offer for n, offer in enumerate(listed, start=1)}
        lines = [_stay_line(code, offer) for code, offer in codes.items()]
        prompt = "order" if len(listed) <= CAP else "order_cut"
        order, by_model = await _order(ask, prompt, item=_item_text(request), wishes=request.preferences, count=len(listed), offers="\n".join(lines), keep=FIRST, cap=CAP)  # fmt: skip
        for choice in _named(order, codes, FIRST):
            if codes[choice.code].offer_id not in chosen:
                chosen[codes[choice.code].offer_id] = choice.reason
                ordered.append(codes[choice.code])
    ordered += [offer for offer in listed if offer.offer_id not in chosen]
    notes += _weighing(state.briefed, by_model, _writes_a_limit(state.stay_brief))

    def distance(offer: HotelOffer) -> int:
        return abs((offer.check_in - check_in).days) + abs((offer.check_out - check_out).days)

    # Across the range of days: every hotel, nearest the dates asked for first, then by price.
    on_other_days = sorted((o for o in state.stays if not on_the_dates(o)), key=lambda o: (distance(o), o.total.amount))  # fmt: skip
    basis = {}
    for name, offer in musts.items():
        if offer is not None:
            basis.setdefault(offer.offer_id, name)
    entries = []
    for offer in ordered + on_other_days:
        alternative = _stay_alternative(offer, basis.get(offer.offer_id), chosen.get(offer.offer_id), on_the_dates(offer))  # fmt: skip
        entries.append(_Entry(alternative, offer.offer_id in basis))
    return _plan(request, entries, notes)


# The order step


async def _order(ask: Ask, prompt: str, **variables) -> tuple[list[Choice], bool]:
    """The offers named by the model to put first, and true; none, and false, where it cannot be reached."""
    try:
        order = await ask(prompt, Order, **variables)
    except Exception:  # every model of the chain failed: LiteLLM raises a plain Exception
        log.exception("the order was set by price, since the model could not be reached")
        return [], False
    return order.choices, True


def _named(order: list[Choice], codes: dict, n: int) -> list[Choice]:
    """The first n choices naming a listed code, each code once: a code never listed is passed over first."""  # fmt: skip
    named: dict[str, Choice] = {}
    for choice in order:
        if choice.code in codes and choice.code not in named:
            named[choice.code] = choice
    return list(named.values())[:n]


def _weighing(briefed: bool, by_model: bool | None, limited: bool) -> list[str]:
    """The note's sentences on the two model steps, said only when one of them failed.

    `by_model` is None where the order step was not asked, with one offer or none to order.
    """
    if briefed and by_model is not False:
        return []
    if not briefed:
        said = [BRIEF_NOT_WEIGHED]
    else:
        said = [LIMITS_APPLIED if limited else NO_LIMIT_SET]
    if by_model is False:
        said.append(ORDER_NOT_WEIGHED)
    elif by_model:
        said.append(ORDER_WEIGHED)
    return said


def _writes_a_limit(brief: FlightsBrief | StayBrief) -> bool:
    values = brief.model_dump().values()
    return any(any(v is not None for v in value) if isinstance(value, list) else value is not None for value in values)  # fmt: skip


class _Search:
    """The ticket searches of one node, each run off the event loop, and whether one was cut.

    A search of many journeys over a window may take seconds; on a worker thread it leaves
    the event loop free for the activator's other lanes and the broker's heartbeats.
    `asyncio.to_thread` copies the activation's context into the thread.
    """

    def __init__(self) -> None:
        self.cut = False

    def _stopped(self) -> None:
        self.cut = True

    async def first(self, layers, cost: tickets.Cost = tickets.price, accept=lambda t: True) -> tickets.Ticket | None:  # fmt: skip
        return await asyncio.to_thread(tickets.first, layers, cost, accept, self._stopped)

    async def take(self, layers, n: int, cost: tickets.Cost, accept) -> list[tickets.Ticket]:
        def taken() -> list[tickets.Ticket]:
            return tickets.take(tickets.cheapest_first(layers, cost, accept, self._stopped), n)

        return await asyncio.to_thread(taken)

    @staticmethod
    def note() -> str:
        return f"The search for tickets was cut after {tickets.MOST_STEPS:,} steps, so tickets built from the offers found may be missing from the plan."  # fmt: skip


# Alternatives, and the plan


BRIEF_NOT_WEIGHED = "The travellers' wishes were not weighed for the search: the model could not be reached, so no limit was written."  # fmt: skip
LIMITS_APPLIED = "The search's limits were written from the wishes and applied."
NO_LIMIT_SET = "The brief, written from the wishes, set no limit on the search."
ORDER_NOT_WEIGHED = "The travellers' wishes were not weighed for the order: the model could not be reached, so the offers are ordered by price."  # fmt: skip
ORDER_WEIGHED = "The offers named by the model for the wishes are put first, and the others follow cheapest first."  # fmt: skip
BUILT_FROM_NAMED = "A ticket of the flights named first by the model for the travellers' wishes."
BUILT_FROM_NAMED_AND_CHEAPEST = "A ticket of the flights named first by the model for the travellers' wishes; on a journey with no flight named, its flights are taken cheapest first."  # fmt: skip
RATIONALE = {
    "cheapest": "The lowest total of every alternative on the dates asked for.",
    "fastest": "The least time travelling of every ticket on the dates asked for.",
    "best value": "The cheapest ticket on the dates asked for with every journey nonstop.",
    "rest": "Another offer found, after the ones put first, cheapest first.",
    "other days": "The cheapest ticket for these days of the window.",
}
STAY_RATIONALE = {
    **RATIONALE,
    "best value": "The cheapest stay of four stars or more on the dates asked for.",
    "other days": "An offer for other days of the stay's range, nearest the dates asked for first.",
}
LABEL = {"cheapest": "Cheapest", "fastest": "Fastest", "best value": "Best value"}


@dataclass
class _Entry:
    alternative: Alternative
    must: bool  # the cheapest, the fastest, or the best value on the dates asked for


def _ticket_alternative(ticket, basis: str | None, reason: str | None, on_asked: bool) -> Alternative:
    days = " and ".join(str(offer.departs.date()) for offer in ticket)
    if basis:
        label = LABEL[basis]
    elif reason:
        label = "Put first for the wishes"
    else:
        label = "Another offer" if on_asked else f"Cheapest departing {days}"
    rationale = reason or RATIONALE[basis or ("rest" if on_asked else "other days")]
    flights = [
        FlightItem(segments=offer.segments, fare_conditions=offer.fare_conditions, offer=_offer(offer, offer.price))  # fmt: skip
        for offer in ticket
    ]
    currency = ticket[0].price.currency
    return Alternative(
        basis=basis or "other",
        label=label,
        rationale=rationale,
        offered=Ticket(kind="flights", flights=flights),
        total=Money(amount=tickets.total(ticket), currency=currency),
    )


def _stay_alternative(offer: HotelOffer, basis: str | None, reason: str | None, on_asked: bool) -> Alternative:  # fmt: skip
    if basis:
        label = LABEL[basis]
    elif reason:
        label = "Put first for the wishes"
    else:
        label = "Another offer" if on_asked else f"From {offer.check_in} to {offer.check_out}"
    stay = StayItem(
        kind="stay",
        city=offer.city,
        hotel=offer.hotel,
        rooms=offer.rooms,
        room=offer.room,
        check_in=offer.check_in,
        check_out=offer.check_out,
        rate_plan=offer.rate_plan,
        cancellation=offer.cancellation,
        offer=_offer(offer, offer.total),
        backup=None,
    )
    return Alternative(
        basis=basis or "other",
        label=label,
        rationale=reason or STAY_RATIONALE[basis or ("rest" if on_asked else "other days")],
        offered=stay,
        total=offer.total,
    )


def _plan(request: PlanRequested, entries: list[_Entry], notes: list[str], unavailable: str | None = None) -> PlanProposed:  # fmt: skip
    """The plan: at most CAP alternatives, and no larger than an event.

    Past either limit, alternatives are dropped from the end of the list, and the cheapest,
    the fastest, and the best value on the dates asked for are kept wherever they stand.
    """
    note = " ".join(dict.fromkeys(notes)) or None

    def plan_of(kept: list[_Entry], reason: str | None = None) -> PlanProposed:
        return PlanProposed(
            trip_id=request.trip_id,
            item=request.item,
            request_id=request.request_id,
            alternatives=[entry.alternative for entry in kept],
            unavailable_reason=reason,
            note=note,
        )

    if unavailable or not entries:
        return plan_of([], unavailable or "Nothing was found for this item.")
    n = min(CAP, len(entries))
    if not _fits(plan_of(_kept(entries, n))):
        largest, smallest = n, 0  # the plan of `smallest` fits, the plan of `largest` does not
        while largest - smallest > 1:
            middle = (largest + smallest) // 2
            largest, smallest = (largest, middle) if _fits(plan_of(_kept(entries, middle))) else (middle, smallest)  # fmt: skip
        log.warning(
            "item %s of trip %s: %d alternatives dropped from the end, so the plan fits in an event",
            request.item, request.trip_id, n - smallest,
        )  # fmt: skip
        n = smallest
    if n == 0:
        return plan_of([], "A single alternative of this item is larger than the size an event may have.")  # fmt: skip
    return plan_of(_kept(entries, n))


def _kept(entries: list[_Entry], n: int) -> list[_Entry]:
    """The first n entries of the list, the three on the dates asked for kept first."""
    musts = [entry for entry in entries if entry.must][:n]
    others = [entry for entry in entries if not entry.must][: n - len(musts)]
    kept = {id(entry) for entry in musts + others}
    return [entry for entry in entries if id(entry) in kept]


def _fits(plan: PlanProposed) -> bool:
    return len(json.dumps(data_of(plan)).encode()) <= EVENT_BYTES


# The offers and the item, as text for the model


def _item_text(request: PlanRequested) -> str:
    """The item as the order step reads it: what is wanted, and for whom."""
    return json.dumps(
        {
            "wanted": request.wanted.model_dump(mode="json", exclude_defaults=True),
            "adults": request.adults,
            "children": [child.model_dump(mode="json") for child in request.children],
        }
    )


def _ticket_line(code: str, ticket) -> str:
    return json.dumps(
        {
            "code": code,
            "total": str(tickets.total(ticket)),
            "minutes": sum(tickets.minutes(offer) for offer in ticket),
            "journeys": [_flights(offer) for offer in ticket],
        },
        ensure_ascii=False,
    )


def _journey_line(code: str, offer: FlightOffer) -> str:
    return json.dumps({"code": code, **_flights(offer)}, ensure_ascii=False)


def _flights(offer: FlightOffer) -> dict:
    return {
        "flights": [
            f"{s.carrier}{s.number} {s.origin} {s.departs:%Y-%m-%d %H:%M} to {s.destination} {s.arrives:%Y-%m-%d %H:%M}"  # fmt: skip
            for s in offer.segments
        ],
        "stops": offer.stops,
        "minutes": tickets.minutes(offer),
        "fare": offer.fare_conditions,
        "price": str(offer.price.amount),
    }


def _stay_line(code: str, offer: HotelOffer) -> str:
    return json.dumps(
        {
            "code": code,
            "hotel": offer.hotel,
            "area": offer.area,
            "stars": offer.stars,
            "rooms": offer.rooms,
            "room": offer.room,
            "rooms_left": offer.rooms_left,
            "rate_plan": offer.rate_plan,
            "cancellation": offer.cancellation,
            "check_in": str(offer.check_in),
            "check_out": str(offer.check_out),
            "total": str(offer.total.amount),
        },
        ensure_ascii=False,
    )


# Small helpers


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


def _window(journey: OriginDestination) -> list[date]:
    """Each possible day of departure: the day asked for, or each day of its window."""
    return _days(
        journey.departure_date - timedelta(days=journey.days_before or 0),
        journey.departure_date + timedelta(days=journey.days_after or 0),
    )


def _days(first: date, last: date) -> list[date]:
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


def _one(days: list[date], asked: date) -> date:
    return days[0] if len(days) == 1 else asked


def _limit(amount: float | None, notes: list[str]) -> Decimal | None:
    """A limit written by the model as a plain number, read as an exact amount of money.

    A number too large for an amount of money, such as 1e30, is no limit, and the note says so.
    """
    if amount is None:
        return None
    try:
        return Money(amount=Decimal(repr(round(amount, 2))), currency="USD").amount
    except ValidationError:
        notes.append(f"The price limit written from the wishes, {amount}, is no amount of money, so the plan has no price limit.")  # fmt: skip
        return None


def _stay_price(offer: HotelOffer) -> Decimal:
    return offer.total.amount


def _offer(supplied, price: Money) -> Offer:
    return Offer(supplier=supplied.supplier, offer_id=supplied.offer_id, price=price, valid_until=supplied.valid_until)  # fmt: skip


def _at(items: list, number: int):
    return items[number] if number < len(items) else None
