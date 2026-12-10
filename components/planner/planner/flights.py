"""The flights specialist's own parts: the search over a window, the schema of its fields,
its candidates for the code between the two model steps, the text shown to the model, and
the alternatives of its plan.

The general value weighs a candidate's price against its convenience, in cents, lower being
better: the total, plus for every journey HOUR_VALUE an hour of travel, STOP_COST a stop,
BAD_HOUR_COST a departure before 07:00 or a landing after 23:00 (a landing on a later day
before 05:00 counts as after 23:00), and DAY_COST a day moved from the day asked for; plus
NIGHT_COST a night more or fewer than the nights asked for, on an item of several journeys.
A term dismissed by the travellers counts nothing, and so does the bad hour of a journey
whose departure time is one of their order keys. All times are UTC.

The concerns of the cut (`concerns.py`) measure a candidate one by one, with no weight, each
lower being better: the total; the travel time and the stops of every journey together; its
early or late hours; the days moved from the days asked for; the nights more or fewer than
the nights asked for, on an item of several journeys; and its flexibility, the journeys with
no free exchange in the fare conditions of their ticket. A term dismissed by the travellers
leaves its concern out; the price and the flexibility are concerns always. An early or late
hour is graded: none for a takeoff from 08:00 to 20:00 or a landing from 07:00 to 22:00, and
outside those hours rising evenly to a whole one at 05:00, and at midnight for a takeoff or
at 02:00 for a landing.

The axes of the plan's variety (`variety.py`), in the order of their turns: the departure
time of day of each journey, in bands of three hours of the travel day, an axis a journey;
the airlines; the airports of each journey; and the days of the journeys together. A near
copy of a candidate flies with the same airlines on the same days, every journey departing
within an hour of the other's, at a price within 2 percent of it.
"""

import asyncio
import itertools
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from travel_agency.events.planning import Flights as FlightsOffered
from travel_agency.events.planning import JourneyFlights, Money, Offer, OriginDestination, PlanRequested, Ticket  # fmt: skip

from .candidates import Candidate, Group, Leg, Split, groups, splits
from .candidates import rows as rows_of
from .concerns import Concern
from .fields import TRAVEL_DAY, Field, Schema, hhmm, money, travel_day
from .narrowing import Order, Row, variant_codes
from .suppliers import Airline, FlightOffer
from .wishes import OrderKey, Predicate, Wishes

AT_ONCE = 8  # the most requests to the airline in flight at once
MOST_SEARCHES = 600  # the most searches of the airline for one item; above it, none is made
# The most journeys of one item; above it, no search is made. Past about twenty journeys, the
# airline's one offer for every journey takes longer than the client's timeout, which is no
# refusal, so the request would be delivered again and again.
MOST_JOURNEYS = 8
VOCABULARY = ("day", "nights", "hour", "stops", "travel_time")  # terms open to dismissal

# The general value's constants, in units of the currency
HOUR_VALUE = 20  # an hour of travel
STOP_COST = 40  # a stop, beyond its added time
BAD_HOUR_COST = 60  # a journey departing or landing at a bad hour
DAY_COST = 25  # each day of a journey's move from the day asked for
NIGHT_COST = 25  # a night more or fewer than the nights asked for
DISMISSED = {"day": "DAY_COST", "nights": "NIGHT_COST", "hour": "BAD_HOUR_COST", "stops": "STOP_COST", "travel_time": "HOUR_VALUE"}  # fmt: skip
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
    days = [window(journey) for journey in journeys]
    return [combination for combination in itertools.product(*days) if list(combination) == sorted(combination)]  # fmt: skip


def combinations_in_travel_order(journeys: list[OriginDestination]) -> int:
    """How many combinations `in_travel_order` lists, counted without listing them."""
    ways: Counter = Counter({date.min: 1})  # the day of the journey before, and the ways to it
    for journey in journeys:
        ways = Counter({day: sum(n for before, n in ways.items() if before <= day) for day in window(journey)})  # fmt: skip
    return sum(ways.values())


def searches(request: PlanRequested) -> int:
    """The searches of the airline needed by the item, counted before any is made: one a day of
    each journey's window for its one-way tickets, and one a combination of days in travel
    order for each group of several journeys bought as one ticket. The groups are those of
    the splits (every set of journeys, up to MOST_JOURNEYS_SPLIT journeys), taken from the
    smallest; the count stops once above MOST_SEARCHES, so that a window of many days is never
    listed."""
    journeys = request.wanted.journeys
    found = 0
    for group in sorted(groups(splits(len(journeys))), key=len):
        found += combinations_in_travel_order([journeys[k] for k in group])
        if found > MOST_SEARCHES:
            return found
    return found


async def search(airline: Airline, request: PlanRequested, of: list[Split]) -> Found:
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
        return journey.model_copy(update={"departure_date": day, "days_before": None, "days_after": None})  # fmt: skip

    def questions(group: Group) -> list:
        if len(group) == 1:
            journey = journeys[group[0]]
            return [asked(airline.search(on(journey, day), *party)) for day in window(journey)]
        covered = [journeys[k] for k in group]
        return [
            asked(airline.search_return([on(j, day) for j, day in zip(covered, days, strict=True)], *party))  # fmt: skip
            for days in in_travel_order(covered)
        ]

    asking = {group: questions(group) for group in groups(of)}
    every = [question for asked_of in asking.values() for question in asked_of]
    answers = iter(await asyncio.gather(*every, return_exceptions=True))
    found = {group: [next(answers) for _ in asked_of] for group, asked_of in asking.items()}
    for answer in found.values():
        failed = next((a for a in answer if isinstance(a, BaseException)), None)
        if failed is not None:
            raise failed
    return Found(
        offers={
            group: [offer for answer in answers for offer in answer if len(offer.itineraries) == len(group)]  # fmt: skip
            for group, answers in found.items()
        },
        requests=requests,
    )


# The schema


def journey_fields() -> list[Field]:
    return [
        Field("journey", "day", "day", "the day the journey departs", lambda leg: leg.day),
        Field("journey", "departure_time", "time", f"the time of day the journey departs; {TRAVEL_DAY}", lambda leg: travel_day(leg.departure)),  # fmt: skip
        Field("journey", "arrival_time", "time", f"the time of day the journey lands; {TRAVEL_DAY}", lambda leg: travel_day(leg.arrival)),  # fmt: skip
        Field("journey", "arrival_days_later", "integer", "0 when the journey lands on the day it departs, 1 on the next day", lambda leg: leg.days_later),  # fmt: skip
        Field("journey", "stops", "integer", "the stops on the way", lambda leg: leg.stops),
        Field("journey", "travel_minutes", "minutes", "the minutes from the first takeoff to the last landing", lambda leg: leg.minutes),  # fmt: skip
        Field("journey", "shortest_layover_minutes", "minutes", "the shortest change between two flights of the journey; a nonstop journey has no change, and every test of this field holds for it", lambda leg: leg.layover),  # fmt: skip
        Field("journey", "airline", "code", "the airline selling the journey's ticket", lambda leg: leg.airline),  # fmt: skip
        Field("journey", "origin_airport", "code", "the airport the journey departs from", lambda leg: leg.origin),  # fmt: skip
        Field("journey", "destination_airport", "code", "the airport the journey lands at", lambda leg: leg.destination),  # fmt: skip
        Field("journey", "fare", "code", "the fare, with its terms as listed", lambda leg: leg.fare),
    ]


def item_fields(journeys: int) -> list[Field]:
    fields = [
        Field("item", "total", "money", "the price of all the tickets together, for every traveller and every journey", lambda c: c.total),  # fmt: skip
        Field("item", "total_travel_minutes", "minutes", "the travel minutes of every journey together", lambda c: sum(leg.minutes for leg in c.legs)),  # fmt: skip
    ]
    if journeys > 1:
        fields += [
            Field("item", "nights", "integer", "the nights between the first journey's day and the last journey's", lambda c: (c.legs[-1].day - c.legs[0].day).days),  # fmt: skip
            Field("item", "tickets", "integer", "how many tickets buy the journeys together, a ticket being one airline's offer in one fare for one journey or more: 1 is a single ticket covering every journey", lambda c: c.tickets),  # fmt: skip
        ]
    return fields


def schema(request: PlanRequested, of: list[Split], offers: dict[Group, list[tuple[Leg, ...]]]) -> Schema:  # fmt: skip
    """The fields of the item, with the values found among its offers. An item field's values
    are the bounds over every split's combinations of offers, before any candidate is built;
    the values of `tickets` are the splits with an offer for every group."""
    n = len(request.wanted.journeys)
    fields = journey_fields() + item_fields(n)
    values: dict[tuple[str, int | None], set] = {}
    legs = [leg for found in offers.values() for bought in found for leg in bought]
    for field in journey_fields():
        for k in range(n):
            values[(field.name, k)] = {field.get(leg) for leg in legs if leg.journey == k}
    totals: set[int] = set()
    minutes: set[int] = set()
    for split in of:
        if not all(offers.get(group) for group in split):
            continue
        prices = [sorted(int(bought[0].offer.price.amount * 100) for bought in offers[group]) for group in split]  # fmt: skip
        times = [sorted(sum(leg.minutes for leg in bought) for bought in offers[group]) for group in split]  # fmt: skip
        totals |= {sum(p[0] for p in prices), sum(p[-1] for p in prices)}
        minutes |= {sum(t[0] for t in times), sum(t[-1] for t in times)}
    values[("total", None)] = {min(totals), max(totals)} if totals else set()
    values[("total_travel_minutes", None)] = {min(minutes), max(minutes)} if minutes else set()
    if n > 1:
        first, last = window(request.wanted.journeys[0]), window(request.wanted.journeys[-1])
        values[("nights", None)] = {(b - a).days for a in first for b in last if b >= a}
        values[("tickets", None)] = {len(split) for split in of if all(offers.get(group) for group in split)}  # fmt: skip
    return Schema(fields, journeys=n, values=values)


# The candidates, for the code between the two model steps


def bad_hour(leg: Leg) -> bool:
    return leg.departure < EARLY or leg.arrival > LATE or (leg.days_later > 0 and leg.arrival < SMALL_HOURS_END)  # fmt: skip


class Flights:
    """The flights specialist's candidates (`narrowing.Candidates`) for one request."""

    def __init__(self, request: PlanRequested, by_tickets: bool = False) -> None:
        journeys = request.wanted.journeys
        self.asked = [journey.departure_date for journey in journeys]
        self.nights = (self.asked[-1] - self.asked[0]).days
        self.journeys = len(journeys)
        self.by_tickets = by_tickets  # a wish names the number of tickets: a row a number of tickets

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
        """A key's value: on one journey, or over every journey the first journey's day or
        time, the shortest change of all, or the sum of the journeys' numbers."""
        get = key.field.get
        if key.field.level == "item":
            return get(candidate)
        if key.journey is not None:
            return get(candidate.legs[key.journey])
        if key.field.kind in ("time", "day"):
            return get(candidate.legs[0])
        found = [v for v in (get(leg) for leg in candidate.legs) if v is not None]
        if not found:
            return None
        return min(found) if key.field.name == "shortest_layover_minutes" else sum(found)

    def value(self, candidate: Candidate, dismissed: list[str], keys: list[OrderKey]) -> int:
        costs = self._costs(dismissed)
        free = self._free_hours(keys)
        cost = sum(self._leg_cost(leg, costs, leg.journey in free) for leg in candidate.legs)
        if self.journeys > 1:
            cost += costs["NIGHT_COST"] * abs((candidate.legs[-1].day - candidate.legs[0].day).days - self.nights)  # fmt: skip
        return candidate.total + round(100 * cost)

    def price(self, candidate: Candidate) -> int:
        return candidate.total

    def concerns(self, dismissed: list[str]) -> list[Concern]:
        asked, nights = self.asked, self.nights
        by_term = [
            (None, Concern("price", lambda c: c.total)),
            ("travel_time", Concern("travel time", lambda c: sum(leg.minutes for leg in c.legs))),
            ("stops", Concern("stops", lambda c: sum(leg.stops for leg in c.legs))),
            ("hour", Concern("early or late hours", early_or_late)),
            ("day", Concern("days", lambda c: sum(abs((leg.day - asked[leg.journey]).days) for leg in c.legs))),  # fmt: skip
            ("nights", Concern("nights", lambda c: abs((c.legs[-1].day - c.legs[0].day).days - nights))),  # fmt: skip
            (None, Concern("flexibility", lambda c: sum("free exchange" not in leg.offer.fare_conditions for leg in c.legs))),  # fmt: skip
        ]
        # A term dismissed leaves its concern out, and one journey has no nights.
        left_out = [*dismissed, "nights"] if self.journeys == 1 else dismissed
        return [concern for term, concern in by_term if term not in left_out]

    def variety(self, candidate: Candidate) -> list[set]:
        """Each journey's band of departure times, the airlines, the airports of each journey,
        and the days."""
        legs = candidate.legs
        bands = [{travel_day(leg.departure) // BAND} for leg in legs]
        airports = {(leg.journey, "from", leg.origin) for leg in legs} | {(leg.journey, "to", leg.destination) for leg in legs}  # fmt: skip
        return [*bands, _airlines(candidate), airports, {tuple(leg.day for leg in legs)}]

    def near_copy(self, candidate: Candidate, other: Candidate) -> bool:
        """The same days, every journey departing within NEAR of the other's, the price within
        NEAR_SHARE, and the same airlines."""
        return (
            all(a.day == b.day and abs(a.departs - b.departs) <= NEAR for a, b in zip(candidate.legs, other.legs, strict=True))  # fmt: skip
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

    def best_first(self, wishes: Wishes) -> Callable[[Group, list[tuple[Leg, ...]]], list[tuple[Leg, ...]]]:  # fmt: skip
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

    def _costs(self, dismissed: list[str]) -> dict[str, float]:
        zero = {DISMISSED[word] for word in dismissed}
        constants = {"HOUR_VALUE": HOUR_VALUE, "STOP_COST": STOP_COST, "BAD_HOUR_COST": BAD_HOUR_COST, "DAY_COST": DAY_COST, "NIGHT_COST": NIGHT_COST}  # fmt: skip
        return {name: 0 if name in zero else value for name, value in constants.items()}

    def _free_hours(self, keys: list[OrderKey]) -> set[int]:
        """The journeys whose departure time is an order key: no bad hour counts for them."""
        free: set[int] = set()
        for key in keys:
            if key.field.name == "departure_time":
                free |= set(range(self.journeys)) if key.journey is None else {key.journey}
        return free

    def _leg_cost(self, leg: Leg, costs: dict[str, float], free_hour: bool) -> float:
        return (
            costs["HOUR_VALUE"] * leg.minutes / 60
            + costs["STOP_COST"] * leg.stops
            + (0 if free_hour else costs["BAD_HOUR_COST"] * bad_hour(leg))
            + costs["DAY_COST"] * abs((leg.day - self.asked[leg.journey]).days)
        )


def early_or_late(candidate: Candidate) -> float:
    """A candidate's early or late hours, each takeoff and each landing counted from 0 to 1,
    rounded so that the same hours always measure the same."""
    return round(sum(_outside(travel_day(leg.departure), TAKEOFF_HOURS) + _outside(travel_day(leg.arrival), LANDING_HOURS) for leg in candidate.legs), 6)  # fmt: skip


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
    """One group's offers as candidates of their own, for the bound on candidates."""

    def __init__(self, flights: Flights) -> None:
        self._flights = flights

    def key_value(self, key: OrderKey, bought: tuple[Leg, ...]):
        if key.field.name == "total":
            return int(bought[0].offer.price.amount * 100)
        if key.field.name == "total_travel_minutes":
            return sum(leg.minutes for leg in bought)
        return key.field.get(bought[0])

    def value(self, bought: tuple[Leg, ...], dismissed: list[str], keys: list[OrderKey]) -> int:
        flights = self._flights
        free = flights._free_hours(keys)
        costs = flights._costs(dismissed)
        cost = sum(flights._leg_cost(leg, costs, leg.journey in free) for leg in bought)
        return int(bought[0].offer.price.amount * 100) + round(100 * cost)

    def price(self, bought: tuple[Leg, ...]) -> int:
        return int(bought[0].offer.price.amount * 100)


# The bases of the plan


def bases(candidates: list[Candidate], asked: list[date]) -> dict[str, Candidate]:
    """The cheapest, the fastest, and the best value (the cheapest with every journey nonstop)
    of the candidates on the dates asked for, where there is one."""
    on = [c for c in candidates if [leg.day for leg in c.legs] == asked]

    def minutes(t: Candidate) -> int:
        return sum(leg.minutes for leg in t.legs)

    found = {}
    if on:
        found["cheapest"] = min(on, key=lambda t: (t.total, minutes(t), t.ids))
        found["fastest"] = min(on, key=lambda t: (minutes(t), t.total, t.ids))
    nonstop = [t for t in on if all(leg.stops == 0 for leg in t.legs)]
    if nonstop:
        found["best value"] = min(nonstop, key=lambda t: (t.total, minutes(t), t.ids))
    return found


# The text shown to the model


def item_text(request: PlanRequested) -> str:
    """The item as listed for the model: each journey with its days, the travellers, the budget."""
    lines = []
    for n, journey in enumerate(request.wanted.journeys, start=1):
        days = window(journey)
        asked = journey.departure_date
        span = "that day only" if len(days) == 1 else f"any day from {_day(days[0])} to {_day(days[-1])}"  # fmt: skip
        lines.append(f"journey {n}: {journey.origin} to {journey.destination}, asked for {_day(asked)}; it may depart {span}")  # fmt: skip
    children = ", ".join(f"{c.age} ({'a seat of their own' if c.own_seat else 'held by an adult'})" for c in request.children)  # fmt: skip
    lines.append(f"travellers: {request.adults} adult{'s' if request.adults > 1 else ''}; children by age: {children or 'none'}")  # fmt: skip
    budget = request.budget
    lines.append(f"budget on this item: {f'{budget.amount:,.2f} {budget.currency}' if budget else 'none'}")  # fmt: skip
    return "\n".join(lines)


def fares_text(offers: list[FlightOffer]) -> str:
    """Each fare with its terms, and the airlines selling it where its terms differ."""
    terms: dict[str, dict[str, set[str]]] = {}
    for offer in offers:
        terms.setdefault(offer.fare, {}).setdefault(offer.fare_conditions, set()).add(offer.airline)
    lines = []
    for fare in sorted(terms):
        if len(terms[fare]) == 1:
            lines.append(f"- {fare}: {next(iter(terms[fare]))}")
        else:
            for conditions, airlines in sorted(terms[fare].items()):
                lines.append(f"- {fare} ({', '.join(sorted(airlines))}): {conditions}")
    return "\n".join(lines)


def row_line(code: str, row: Row, journeys: int, marks: str) -> str:
    """One row as the ranking reads it: its days, each journey's flights, each fare led by its
    code with its total and how many tickets buy it, then code's marks."""
    legs = next(iter(row.variants.values())).legs
    if journeys == 1:
        head = _day(legs[0].day)
    elif journeys == 2:
        head = f"{_day(legs[0].day)} to {_day(legs[1].day)}, {(legs[1].day - legs[0].day).days} nights"  # fmt: skip
    else:
        head = ", ".join(_day(leg.day) for leg in legs)
    names = ["out", "back"] if journeys == 2 else [f"journey {n}" for n in range(1, journeys + 1)]  # fmt: skip
    flown = " | ".join(f"{name} {_flown(leg)}" for name, leg in zip(names, legs)) if journeys > 1 else _flown(legs[0])  # fmt: skip
    codes = variant_codes(code, row)
    fares = "; ".join(
        f"{codes[fare]} {fare} {money(t.total)}" + ("" if journeys == 1 else f", {'one ticket' if t.tickets == 1 else f'{t.tickets} tickets'}")  # fmt: skip
        for fare, t in row.variants.items()
    )
    return f"{code} | {head} | {flown} | {fares} | {marks}"


def _flown(leg: Leg) -> str:
    """'KZ105 LGW 13:25 > LIS 16:05, nonstop, 2h40'; a change names its airport and minutes,
    and '+1' marks a landing on a later day."""
    segments = leg.itinerary.segments
    places = [f"{segments[0].origin} {hhmm(leg.departure)}"]
    for earlier, wait in zip(segments, leg.itinerary.layovers):
        places.append(f"> {earlier.destination} (change, {wait // 60}h{wait % 60:02d})")
    later = f" +{leg.days_later}" if leg.days_later else ""
    places.append(f"> {segments[-1].destination} {hhmm(leg.arrival)}{later}")
    stops = "nonstop" if not leg.stops else f"{leg.stops} stop{'s' if leg.stops > 1 else ''}"
    numbers = "+".join(s.carrier + s.number for s in segments)
    return f"{numbers} {' '.join(places)}, {stops}, {leg.minutes // 60}h{leg.minutes % 60:02d}"


def _day(day: date) -> str:
    return f"{day:%a} {day.isoformat()}"


# The alternatives


def flights_item(bought: list[tuple[FlightOffer, Group]]) -> tuple[FlightsOffered, Money]:
    """The flights as the plan carries them, from each ticket's offer and the journeys covered
    by it: every ticket, in the order of its first journey, with the flights of each of its
    journeys, its fare's conditions, and its one offer; and the total of every ticket."""
    tickets = [
        Ticket(
            journeys=[JourneyFlights(journey=k + 1, segments=itinerary.segments) for k, itinerary in zip(group, offer.itineraries, strict=True)],  # fmt: skip
            fare_conditions=offer.fare_conditions,
            offer=Offer(supplier=offer.supplier, offer_id=offer.offer_id, price=offer.price, valid_until=offer.valid_until),  # fmt: skip
        )
        for offer, group in sorted(bought, key=lambda pair: pair[1][0])
    ]
    total = sum((offer.price.amount for offer, _ in bought), Decimal(0))
    currency = bought[0][0].price.currency
    return FlightsOffered(kind="flights", tickets=tickets), Money(amount=total, currency=currency)
