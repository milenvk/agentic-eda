"""The flights specialist's own parts: the search over a window, the schema of its fields,
the facts of its candidates for the code between the two model steps, the text shown to the
model, and the alternatives of its plan.

The general value weighs a candidate's price against its convenience, in cents, lower being
better: the total, plus for every journey the cost (COSTS) of each hour of travel, of each
stop, of a departure before 07:00 or a landing after 23:00 (a landing on a later day before
05:00 counts as after 23:00), and of each day moved from the day asked for; plus the cost of
each night more or fewer than the nights asked for, on an item of several journeys. A term
dismissed by the parties counts nothing, and so does the bad hour of a journey whose
departure time is one of their order keys. All times are UTC.

The concerns of the cut (`concerns.py`) measure a candidate one by one, with no weight, each
lower being better: the total; the travel time and the stops of every journey together; its
early or late hours; the days moved from the days asked for; the nights more or fewer than
the nights asked for, on an item of several journeys; and its flexibility, the journeys with
no free exchange in the fare conditions of their ticket. A term dismissed by the parties
leaves its concern out; the price and the flexibility are concerns always. An early or late
hour is graded: none for a takeoff from 08:00 to 20:00 or a landing from 07:00 to 22:00, and
outside those hours rising evenly to a whole one at 05:00, and at midnight for a takeoff or
at 02:00 for a landing.

The general value and the concern judge the hour differently, and a wish on a time of day
compares the minutes of the travel day, from 04:00 (`fields.py`): the general value is a
price, so a bad hour costs one fixed amount, while the cut measures each concern alone, so
its measure rises evenly and tells a takeoff at 06:30 from one at 05:00.

The axes of the plan's variety (`variety.py`), in the order of their turns: the departure
time of day of each journey, in bands of three hours of the travel day, an axis for each
journey; the airlines; the airports of each journey; and the days of the journeys together.
A near copy of a candidate flies with the same airlines on the same days, every journey
departing within an hour of the other's, at a price within 2 percent of it.
"""

import asyncio
import itertools
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from travel_agency.events.planning import (
    FareTicket,
    FlightsFare,
    JourneyFlights,
    Money,
    Offer,
    OriginDestination,
    PlanRequested,
)
from travel_agency.events.planning import Flights as FlightsOffered

from .candidates import BestFirst, Candidate, Group, Leg, Split, cents, groups, rows_of, splits
from .facts import Concern, Row, variant_codes
from .fields import (
    TRAVEL_DAY,
    Field,
    Schema,
    hhmm,
    money,
    price_line,
    terms_text,
    travel_day,
    with_weekday,
)
from .narrowing import Order
from .suppliers import AT_ONCE, Airline, FlightOffer
from .wishes import OrderKey, Predicate, Wishes

MOST_SEARCHES = 600  # the most searches of the airline for one item; above it, none is made
# The most journeys of one item; above it, no search is made. Past about twenty journeys, the
# airline's one offer for every journey takes longer than the client's timeout, which is no
# refusal, so the request would be delivered again and again.
MOST_JOURNEYS_SEARCHED = 8

# The general value's costs, in units of the currency, each by the term dismissing it
COSTS = {
    "day": 25,  # each day of a journey's move from the day asked for
    "nights": 25,  # a night more or fewer than the nights asked for
    "hour": 60,  # a journey departing or landing at a bad hour
    "stops": 40,  # a stop, beyond its added time
    "travel_time": 20,  # an hour of travel
}
VOCABULARY = tuple(COSTS)  # the terms open to dismissal, in the order shown to the model
EARLY, LATE, SMALL_HOURS_END = 7 * 60, 23 * 60, 5 * 60  # minutes of the day

# The hours of a takeoff and of a landing, in minutes of the travel day: neither early nor
# late from the first to the second, and a whole early or late hour at the third or the fourth
TAKEOFF_HOURS = (8 * 60, 20 * 60, 5 * 60, 24 * 60)  # 08:00 to 20:00; a whole one at 05:00, at 24:00
LANDING_HOURS = (7 * 60, 22 * 60, 5 * 60, 26 * 60)  # 07:00 to 22:00; a whole one at 05:00, at 02:00

# The plan's variety
BAND = 180  # the minutes of a band of departure times
NEAR = timedelta(hours=1)  # a near copy departs within it on every journey
NEAR_SHARE = 0.02  # a near copy's price is within this share of the lower of the two


# The search


@dataclass
class Found:
    offers: dict[Group, list[FlightOffer]]  # per group of the splits, every offer of every day
    requests: int  # the requests made to the airline


def window(journey: OriginDestination) -> list[date]:
    """Each possible day of departure: the day asked for, or each day of its window."""
    first = journey.departure_date - timedelta(days=journey.days_before or 0)
    last = journey.departure_date + timedelta(days=journey.days_after or 0)
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


def in_travel_order(journeys: list[OriginDestination]) -> list[tuple[date, ...]]:
    """Every combination of the journeys' days, each journey on or after the day before it."""
    every = itertools.product(*(window(journey) for journey in journeys))
    return [days for days in every if list(days) == sorted(days)]


def combinations_in_travel_order(journeys: list[OriginDestination]) -> int:
    """How many combinations `in_travel_order` lists, counted without listing them."""
    # The day of the journey before, and the ways to it
    ways: Counter = Counter({date.min: 1})
    for journey in journeys:
        days = window(journey)
        ways = Counter({day: sum(n for before, n in ways.items() if before <= day) for day in days})
    return sum(ways.values())


def searches(request: PlanRequested) -> int:
    """The searches of the airline needed by the item, counted before any is made: one for each
    day of each journey's window for its one-way tickets, and one for each combination of days
    in travel order for each group of several journeys bought as one ticket. The groups are those of
    the splits (every set of journeys, up to the planning contract's MOST_JOURNEYS journeys),
    taken from the smallest; the count stops once above MOST_SEARCHES, so that a window of many
    days is never listed."""
    journeys = request.wanted.journeys
    counted = 0
    for group in sorted(groups(splits(len(journeys))), key=len):
        counted += combinations_in_travel_order([journeys[k] for k in group])
        if counted > MOST_SEARCHES:
            return counted
    return counted


async def search(airline: Airline, request: PlanRequested, splits: list[Split]) -> Found:
    """Every offer of every day of the window, for each group of the splits: a group of one
    journey's one-way tickets on each of its days, and a group of several journeys' tickets
    covering exactly those journeys, in travel order, on each combination of their days in
    travel order. A group sold by no airline finds no offer. At most AT_ONCE requests are in
    flight at once. The airline's refusal raises its LookupError."""
    journeys = request.wanted.journeys
    party = (request.adults, request.children)
    at_once = asyncio.Semaphore(AT_ONCE)
    requests = 0

    async def asked(question):
        nonlocal requests
        async with at_once:
            requests += 1
            return await question

    def on(journey: OriginDestination, day: date) -> OriginDestination:
        return journey.model_copy(
            update={"departure_date": day, "days_before": None, "days_after": None}
        )

    def questions(group: Group) -> list:
        if len(group) == 1:
            journey = journeys[group[0]]
            return [asked(airline.search(on(journey, day), *party)) for day in window(journey)]
        covered = [journeys[k] for k in group]
        dated = [
            [on(journey, day) for journey, day in zip(covered, days, strict=True)]
            for days in in_travel_order(covered)
        ]
        return [asked(airline.search_return(journeys_on, *party)) for journeys_on in dated]

    every = groups(splits)
    asking = [(group, question) for group in every for question in questions(group)]
    answers = await asyncio.gather(*(question for _, question in asking), return_exceptions=True)
    failed = next((answer for answer in answers if isinstance(answer, BaseException)), None)
    if failed is not None:
        raise failed
    offers: dict[Group, list[FlightOffer]] = {group: [] for group in every}
    for (group, _), answer in zip(asking, answers, strict=True):
        offers[group] += [offer for offer in answer if len(offer.itineraries) == len(group)]
    return Found(offers=offers, requests=requests)


# The schema


def journey_fields() -> list[Field]:
    # fmt: off
    return [
        Field("journey", "day", "day", "the day the journey departs", lambda leg: leg.day),
        Field("journey", "departure_time", "time", f"the time of day the journey departs; {TRAVEL_DAY}", lambda leg: travel_day(leg.departure_minute)),
        Field("journey", "arrival_time", "time", f"the time of day the journey lands; {TRAVEL_DAY}", lambda leg: travel_day(leg.arrival_minute)),
        Field("journey", "arrival_days_later", "integer", "0 when the journey lands on the day it departs, 1 on the next day", lambda leg: leg.days_later),
        Field("journey", "stops", "integer", "the stops on the way", lambda leg: leg.stops),
        Field("journey", "travel_minutes", "minutes", "the minutes from the first takeoff to the last landing", lambda leg: leg.minutes),
        Field("journey", "shortest_layover_minutes", "minutes", "the shortest change between two flights of the journey; a nonstop journey has no change, and every test of this field holds for it", lambda leg: leg.layover),
        Field("journey", "airline", "code", "the airline selling the journey's ticket", lambda leg: leg.airline),
        Field("journey", "origin_airport", "code", "the airport the journey departs from", lambda leg: leg.origin),
        Field("journey", "destination_airport", "code", "the airport the journey lands at", lambda leg: leg.destination),
        Field("journey", "fare", "code", "the fare, with its terms as listed", lambda leg: leg.fare),
    ]
    # fmt: on


def _first(values: list) -> Any:
    return values[0]


def _summed(values: list) -> Any:
    found = [value for value in values if value is not None]
    return sum(found) if found else None


def _shortest(values: list) -> Any:
    found = [value for value in values if value is not None]
    return min(found) if found else None


# An order key's value over every journey, by the journey field's name, from the journeys'
# values in travel order: the first journey's day or time, the shortest change of all, or the
# sum of the journeys' numbers. A field of codes takes no order key.
OVER_EVERY_JOURNEY: dict[str, Callable[[list], Any]] = {
    "day": _first,
    "departure_time": _first,
    "arrival_time": _first,
    "arrival_days_later": _summed,
    "stops": _summed,
    "travel_minutes": _summed,
    "shortest_layover_minutes": _shortest,
}


def item_fields(journeys: int) -> list[Field]:
    # fmt: off
    fields = [
        Field("item", "total", "money", "the price of all the tickets together, for every person and every journey", lambda c: c.total),
        Field("item", "total_travel_minutes", "minutes", "the travel minutes of every journey together", lambda c: c.minutes),
    ]
    if journeys > 1:
        fields += [
            Field("item", "nights", "integer", "the nights between the first journey's day and the last journey's", lambda c: c.nights),
            Field("item", "tickets", "integer", "how many tickets buy the journeys together, a ticket being one airline's offer in one fare for one journey or more: 1 is a single ticket covering every journey", lambda c: c.tickets),
        ]
    # fmt: on
    return fields


def schema(
    request: PlanRequested, splits: list[Split], offers: dict[Group, list[tuple[Leg, ...]]]
) -> Schema:
    """The fields of the item, with the values found among its offers. An item field's values
    are the bounds over every split's combinations of offers, before any candidate is built;
    the values of `tickets` are the splits with an offer for every group."""
    n = len(request.wanted.journeys)
    fields = journey_fields() + item_fields(n)
    values: dict[tuple[str, int | None], set] = {}
    legs = [leg for group_offers in offers.values() for bought in group_offers for leg in bought]
    for field in journey_fields():
        for k in range(n):
            values[(field.name, k)] = {field.get(leg) for leg in legs if leg.journey == k}
    totals: set[int] = set()
    minutes: set[int] = set()
    for split in splits:
        if not all(offers.get(group) for group in split):
            continue
        prices = [sorted(cents(bought[0].offer) for bought in offers[group]) for group in split]
        times = [
            sorted(sum(leg.minutes for leg in bought) for bought in offers[group])
            for group in split
        ]
        totals |= {sum(p[0] for p in prices), sum(p[-1] for p in prices)}
        minutes |= {sum(t[0] for t in times), sum(t[-1] for t in times)}
    values[("total", None)] = {min(totals), max(totals)} if totals else set()
    values[("total_travel_minutes", None)] = {min(minutes), max(minutes)} if minutes else set()
    if n > 1:
        first, last = window(request.wanted.journeys[0]), window(request.wanted.journeys[-1])
        values[("nights", None)] = {(b - a).days for a in first for b in last if b >= a}
        values[("tickets", None)] = {
            len(split) for split in splits if all(offers.get(group) for group in split)
        }
    return Schema(fields, journeys=n, values=values)


# The candidates, for the code between the two model steps


def bad_hour(leg: Leg) -> bool:
    return (
        leg.departure_minute < EARLY
        or leg.arrival_minute > LATE
        or (leg.days_later > 0 and leg.arrival_minute < SMALL_HOURS_END)
    )


class Flights:
    """The facts of the flights specialist's candidates (`facts.Facts`) for one request."""

    def __init__(self, request: PlanRequested, by_tickets: bool = False) -> None:
        journeys = request.wanted.journeys
        self.asked = [journey.departure_date for journey in journeys]
        self.nights = (self.asked[-1] - self.asked[0]).days
        self.journeys = len(journeys)
        self.by_tickets = by_tickets  # a wish names the number of tickets: a row for each number

    def rows(self, candidates: list[Candidate]) -> list[Row]:
        return rows_of(candidates, self.by_tickets)

    def tested(self, predicate: Predicate) -> Callable[[Candidate], list]:
        """The values tested by a predicate: the item's one, one journey's, or every journey's."""
        get, k = predicate.field.get, predicate.journey
        if predicate.field.level == "item":
            return lambda c: [get(c)]
        if k is not None:
            return lambda c: [get(c.legs[k])]
        return lambda c: [get(leg) for leg in c.legs]

    def passes(self, predicate: Predicate) -> Callable[[Candidate], bool]:
        tested, holds = self.tested(predicate), predicate.holds
        return lambda c: all(map(holds, tested(c)))

    def leg_passes(self, predicate: Predicate) -> Callable[[Leg], bool]:
        """A journey predicate on one leg; a leg of another journey passes it."""
        get, holds, k = predicate.field.get, predicate.holds, predicate.journey
        return lambda leg: (k is not None and leg.journey != k) or holds(get(leg))

    def key_value(self, key: OrderKey, candidate: Candidate):
        """A key's value: on one journey, or over every journey by the field's rule in
        OVER_EVERY_JOURNEY."""
        get = key.field.get
        if key.field.level == "item":
            return get(candidate)
        if key.journey is not None:
            return get(candidate.legs[key.journey])
        over = OVER_EVERY_JOURNEY.get(key.field.name)
        if over is None:
            raise ValueError(f"no rule over every journey for the field {key.field.name}")
        return over([get(leg) for leg in candidate.legs])

    def value(self, candidate: Candidate, dismissed: list[str], keys: list[OrderKey]) -> int:
        costs = _costs(dismissed)
        free = self._free_hours(keys)
        cost = sum(self._leg_cost(leg, costs, leg.journey in free) for leg in candidate.legs)
        if self.journeys > 1:
            cost += costs["nights"] * abs(candidate.nights - self.nights)
        return candidate.total + round(100 * cost)

    def price(self, candidate: Candidate) -> int:
        return candidate.total

    def concerns(self, dismissed: list[str]) -> list[Concern]:
        nights = self.nights
        by_term = [
            (None, Concern("price", lambda c: c.total)),
            ("travel_time", Concern("travel time", lambda c: c.minutes)),
            ("stops", Concern("stops", lambda c: sum(leg.stops for leg in c.legs))),
            ("hour", Concern("early or late hours", early_or_late)),
            ("day", Concern("days", self._days_moved)),
            ("nights", Concern("nights", lambda c: abs(c.nights - nights))),
            (None, Concern("flexibility", self.flexibility)),
        ]
        # A term dismissed leaves its concern out, and one journey has no nights.
        left_out = [*dismissed, "nights"] if self.journeys == 1 else dismissed
        return [concern for term, concern in by_term if term not in left_out]

    def flexibility(self, candidate: Candidate) -> int:
        return _not_free_to_change(candidate)

    def variety(self, candidate: Candidate) -> list[set]:
        """Each journey's band of departure times, the airlines, the airports of each journey,
        and the days."""
        legs = candidate.legs
        bands = [{travel_day(leg.departure_minute) // BAND} for leg in legs]
        origins = {(leg.journey, "from", leg.origin) for leg in legs}
        airports = origins | {(leg.journey, "to", leg.destination) for leg in legs}
        return [*bands, _airlines(candidate), airports, {tuple(leg.day for leg in legs)}]

    def near_copy(self, candidate: Candidate, other: Candidate) -> bool:
        """The same days, every journey departing within NEAR of the other's, the price within
        NEAR_SHARE, and the same airlines."""
        pairs = zip(candidate.legs, other.legs, strict=True)
        return (
            all(a.day == b.day and abs(a.departs - b.departs) <= NEAR for a, b in pairs)
            and abs(candidate.total - other.total) <= NEAR_SHARE * min(candidate.total, other.total)
            and _airlines(candidate) == _airlines(other)
        )

    def repeats(self, key: OrderKey) -> str | None:
        """The concern repeated by an order key: the lowest total, or the least travel time or
        the fewest stops of every journey together."""
        name, every_journey = key.field.name, key.journey is None
        if key.direction != "lower":
            return None
        if name == "total":
            return "price"
        if name == "total_travel_minutes" or (name == "travel_minutes" and every_journey):
            return "travel time"
        return "stops" if name == "stops" and every_journey else None

    def best_first(self, wishes: Wishes) -> BestFirst:
        """Code's order applied to one group's offers, for the bound on candidates: the keys
        applying to a one-way ticket, then the general value of the offer alone. An offer of
        several journeys is ordered by its general value alone."""

        def ordered(group: Group, offers: list[tuple[Leg, ...]]) -> list[tuple[Leg, ...]]:
            keys = [key for key in wishes.keys if len(group) == 1 and _on_one_leg(key, group[0])]
            alone = Wishes(keys=keys, dismissed=wishes.dismissed)
            rows = [Row(n, {"": bought}, n) for n, bought in enumerate(offers)]
            order = Order(rows, alone, _Offers(self))
            return [row.variants[""] for row in sorted(rows, key=order.row)]

        return ordered

    def line(self, code: str, row: Row, marks: str) -> str:
        return row_line(code, row, self.journeys, marks)

    def bases(self, candidates: list[Candidate], dismissed: list[str]) -> dict[str, Candidate]:
        """The cheapest (the lowest total), the fastest (the least time travelling, then the
        lowest total), and the best value (the first by the general value, taken with no order
        key of the parties and the terms dismissed by them at no cost, then the lowest total)
        of the candidates on the dates asked for, where there are some. One candidate may be
        several of them."""
        on = [c for c in candidates if [leg.day for leg in c.legs] == self.asked]
        if not on:
            return {}
        return {
            "cheapest": min(on, key=lambda c: (c.total, c.minutes, c.ids)),
            "fastest": min(on, key=lambda c: (c.minutes, c.total, c.ids)),
            "best value": min(on, key=lambda c: (self.value(c, dismissed, []), c.total, c.ids)),
        }

    def _days_moved(self, candidate: Candidate) -> int:
        """The days moved by every journey from the days asked for."""
        return sum(abs((leg.day - self.asked[leg.journey]).days) for leg in candidate.legs)

    def _free_hours(self, keys: list[OrderKey]) -> set[int]:
        """The journeys whose departure time is an order key: no bad hour counts for them."""
        free: set[int] = set()
        for key in keys:
            if key.field.name == "departure_time":
                free |= set(range(self.journeys)) if key.journey is None else {key.journey}
        return free

    def _leg_cost(self, leg: Leg, costs: dict[str, int], free_hour: bool) -> float:
        return (
            costs["travel_time"] * leg.minutes / 60
            + costs["stops"] * leg.stops
            + (0 if free_hour else costs["hour"] * bad_hour(leg))
            + costs["day"] * abs((leg.day - self.asked[leg.journey]).days)
        )


def _costs(dismissed: list[str]) -> dict[str, int]:
    """The general value's costs, each dismissed term's at none."""
    return {term: 0 if term in dismissed else cost for term, cost in COSTS.items()}


def early_or_late(candidate: Candidate) -> float:
    """A candidate's early or late hours, each takeoff and each landing counted from 0 to 1,
    rounded so that the same hours always measure the same."""
    hours = [
        _outside(travel_day(leg.departure_minute), TAKEOFF_HOURS)
        + _outside(travel_day(leg.arrival_minute), LANDING_HOURS)
        for leg in candidate.legs
    ]
    return round(sum(hours), 6)


def _not_free_to_change(candidate: Candidate) -> int:
    """The journeys with no free exchange in the fare conditions of their ticket."""
    return sum("free exchange" not in leg.offer.fare_conditions for leg in candidate.legs)


def _airlines(candidate: Candidate) -> set[str]:
    """The airlines of every flight of a candidate."""
    return {segment.carrier for leg in candidate.legs for segment in leg.itinerary.segments}


def _outside(minute: int, hours: tuple[int, int, int, int]) -> float:
    """How far a time of the travel day is outside the hours: 0 within them, rising evenly
    to 1 at the whole early or late hour, and no further."""
    first, last, early, late = hours
    if minute < first:
        return min(1.0, (first - minute) / (first - early))
    if minute > last:
        return min(1.0, (minute - last) / (late - last))
    return 0.0


def _on_one_leg(key: OrderKey, journey: int) -> bool:
    if key.field.level == "item":
        return key.field.name in ("total", "total_travel_minutes")
    return key.journey in (None, journey)


class _Offers:
    """One group's offers as candidates of their own, for the bound on candidates: the facts
    read by code's order (`facts.OrderFacts`)."""

    def __init__(self, flights: Flights) -> None:
        self._flights = flights

    def key_value(self, key: OrderKey, bought: tuple[Leg, ...]):
        if key.field.name == "total":
            return cents(bought[0].offer)
        if key.field.name == "total_travel_minutes":
            return sum(leg.minutes for leg in bought)
        return key.field.get(bought[0])

    def value(self, bought: tuple[Leg, ...], dismissed: list[str], keys: list[OrderKey]) -> int:
        flights = self._flights
        free = flights._free_hours(keys)
        costs = _costs(dismissed)
        cost = sum(flights._leg_cost(leg, costs, leg.journey in free) for leg in bought)
        return cents(bought[0].offer) + round(100 * cost)

    def price(self, bought: tuple[Leg, ...]) -> int:
        return cents(bought[0].offer)


# The text shown to the model


def item_text(request: PlanRequested) -> str:
    """The item as listed for the model: each journey with its days, the people, the price
    range."""
    lines = []
    for n, journey in enumerate(request.wanted.journeys, start=1):
        days = window(journey)
        if len(days) == 1:
            span = "that day only"
        else:
            span = f"any day from {with_weekday(days[0])} to {with_weekday(days[-1])}"
        route = f"{journey.origin} to {journey.destination}"
        asked = with_weekday(journey.departure_date)
        lines.append(f"journey {n}: {route}, asked for {asked}; it may depart {span}")
    adults = f"{request.adults} adult{'s' if request.adults > 1 else ''}"
    seated = {True: "a seat of their own", False: "held by an adult"}
    children = ", ".join(f"{c.age} ({seated[c.own_seat]})" for c in request.children)
    lines.append(f"people: {adults}; children by age: {children or 'none'}")
    lines.append(price_line(request.price))
    return "\n".join(lines)


def fares_text(offers: list[FlightOffer]) -> str:
    """Each fare with its terms, and the airlines selling it where its terms differ."""
    return terms_text((offer.fare, offer.fare_conditions, offer.airline) for offer in offers)


def row_line(code: str, row: Row, journeys: int, marks: str) -> str:
    """One row as the ranking reads it: its days, each journey's flights, each fare led by its
    code with its total and how many tickets buy it, then code's marks."""
    legs = next(iter(row.variants.values())).legs
    if journeys == 1:
        head = with_weekday(legs[0].day)
    elif journeys == 2:
        nights = (legs[1].day - legs[0].day).days
        head = f"{with_weekday(legs[0].day)} to {with_weekday(legs[1].day)}, {nights} nights"
    else:
        head = ", ".join(with_weekday(leg.day) for leg in legs)
    if journeys == 1:
        flown = _flown(legs[0])
    else:
        names = (
            ["out", "back"] if journeys == 2 else [f"journey {n}" for n in range(1, journeys + 1)]
        )
        flown = " | ".join(f"{name} {_flown(leg)}" for name, leg in zip(names, legs))
    codes = variant_codes(code, row)
    fares = "; ".join(
        _fare_text(codes[fare], fare, t, journeys) for fare, t in row.variants.items()
    )
    return f"{code} | {head} | {flown} | {fares} | {marks}"


def _fare_text(code: str, fare: str, candidate: Candidate, journeys: int) -> str:
    """A fare of a row: its code, its total, and, for several journeys, its tickets."""
    text = f"{code} {fare} {money(candidate.total)}"
    if journeys == 1:
        return text
    tickets = "one ticket" if candidate.tickets == 1 else f"{candidate.tickets} tickets"
    return f"{text}, {tickets}"


def _flown(leg: Leg) -> str:
    """'KZ105 LGW 13:25 > LIS 16:05, nonstop, 2h40'; a change names its airport and minutes,
    and '+1' marks a landing on a later day."""
    segments = leg.itinerary.segments
    places = [f"{segments[0].origin} {hhmm(leg.departure_minute)}"]
    for earlier, wait in zip(segments, leg.itinerary.layovers):
        places.append(f"> {earlier.destination} (change, {wait // 60}h{wait % 60:02d})")
    later = f" +{leg.days_later}" if leg.days_later else ""
    places.append(f"> {segments[-1].destination} {hhmm(leg.arrival_minute)}{later}")
    stops = "nonstop" if not leg.stops else f"{leg.stops} stop{'s' if leg.stops > 1 else ''}"
    numbers = "+".join(s.carrier + s.number for s in segments)
    return f"{numbers} {' '.join(places)}, {stops}, {leg.minutes // 60}h{leg.minutes % 60:02d}"


# The alternatives


def flights_item(bought: list[tuple[FlightOffer, Group]]) -> tuple[FlightsOffered, FlightsFare]:
    """The flights as the plan states them, and one fare buying them, from each ticket's offer
    and the journeys covered by it: every journey's flights, in travel order; and every
    ticket, in the order of its first journey, with its fare's conditions and its one offer,
    and the total of every ticket. The fare is marked with no basis and breaks nothing: its
    marks are the plan's (`plan.py`)."""
    ordered = sorted(bought, key=lambda pair: pair[1][0])
    journeys = sorted(
        (
            JourneyFlights(journey=k + 1, segments=itinerary.segments)
            for offer, group in ordered
            for k, itinerary in zip(group, offer.itineraries, strict=True)
        ),
        key=lambda flown: flown.journey,
    )
    total = sum((offer.price.amount for offer, _ in bought), Decimal(0))
    currency = bought[0][0].price.currency
    fare = FlightsFare(
        kind="flights",
        tickets=[_ticket(offer, group) for offer, group in ordered],
        total=Money(amount=total, currency=currency),
        bases=[],
        breaks=[],
    )
    return FlightsOffered(kind="flights", journeys=journeys), fare


def _ticket(offer: FlightOffer, group: Group) -> FareTicket:
    """One ticket as a fare holds it: the journeys covered, numbered from 1, its fare's
    conditions, and its offer."""
    return FareTicket(
        journeys=[k + 1 for k in group],
        fare_conditions=offer.fare_conditions,
        offer=Offer(
            supplier=offer.supplier,
            offer_id=offer.offer_id,
            price=offer.price,
            valid_until=offer.valid_until,
        ),
    )
