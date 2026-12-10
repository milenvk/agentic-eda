"""The stays specialist's own parts: the search over a range of dates, the schema of its
fields, its candidates for the code between the two model steps, the text shown to the
model, and the alternatives of its plan.

A row is one hotel on one pair of dates, with each of its rate plans. The general value
weighs a stay's price against its convenience, in cents, lower being better: the price a
night times the nights asked for, so that a shorter stay is not taken for a cheaper one, plus
DAY_COST a day of the check-in's or the check-out's move from the day asked for, plus
NIGHT_COST a night more or fewer than the nights asked for, less STAR_VALUE a star of the
hotel. A term dismissed by the travellers counts nothing. The price, an order key on the
total, and the bases are the real total.

The concerns of the cut (`concerns.py`) measure a stay one by one, with no weight, each lower
being better: the total; the hotel's stars, the more the better; the days moved by the
check-in and by the check-out from the dates asked for; the nights more or fewer than the
nights asked for; and its flexibility, 0 for cancellation terms beginning "free cancellation"
and 1 for any other. A term dismissed by the travellers leaves its concern out; the price,
the stars, and the flexibility are concerns always.

The axes of the plan's variety (`variety.py`), in the order of their turns: the hotel, and the
pair of dates. A near copy of a stay is the same hotel on the same dates, so a row has none
among the other rows.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from travel_agency.events.planning import Money, Offer, PlanRequested, StayItem, StayWanted

from .concerns import Concern
from .fields import Field, Schema, money
from .flights import AT_ONCE
from .narrowing import Row, variant_codes
from .suppliers import HotelOffer, Hotels, StayQuestion, TooFewRooms
from .wishes import OrderKey, Predicate

VOCABULARY = ("day", "nights")  # terms open to dismissal
FOUR_STARS = 4  # the best value is the cheapest stay of at least this many stars

# The general value's constants, in units of the currency
DAY_COST = 25  # each day of the check-in's or the check-out's move from the day asked for
NIGHT_COST = 25  # a night more or fewer than the nights asked for
STAR_VALUE = 50  # a star of the hotel, worth this much against the price
DISMISSED = {"day": "DAY_COST", "nights": "NIGHT_COST"}


# The search


@dataclass
class Found:
    offers: list[HotelOffer]  # every offer of every pair of dates
    requests: int  # the requests made to the hotels
    rooms: int  # the rooms of every offer, the number refused as too few raised


def days(first: date, last: date) -> list[date]:
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


def pairs(wanted: StayWanted) -> list[tuple[date, date]]:
    """The pairs of dates searched, each of one night or more: the dates asked for first, then
    every pair of a day to begin and a day to end within the ranges."""
    starts = days(wanted.earliest_check_in or wanted.check_in, wanted.latest_check_in or wanted.check_in)  # fmt: skip
    ends = days(wanted.earliest_check_out or wanted.check_out, wanted.latest_check_out or wanted.check_out)  # fmt: skip
    asked = (wanted.check_in, wanted.check_out)
    found = [asked] if asked[1] > asked[0] else []
    return found + [(i, o) for i in starts for o in ends if o > i and (i, o) != asked]


async def search(hotels: Hotels, request: PlanRequested) -> Found:
    """Every offer of every pair of dates, at most AT_ONCE requests in flight at once.

    The number of rooms is settled on the first pair: where the hotels refuse it as too few
    for the travellers, the next number up is asked, never more rooms than adults. Every other
    pair is then asked with that number, so every offer found has the same rooms. A refusal
    raises the hotels' LookupError.
    """
    wanted = request.wanted
    party = (request.adults, request.children)
    every = pairs(wanted)
    rooms = wanted.rooms or 1
    at_once = asyncio.Semaphore(AT_ONCE)
    requests = 0

    async def asked(check_in: date, check_out: date) -> list[HotelOffer]:
        nonlocal requests
        async with at_once:
            requests += 1
            question = StayQuestion(city=wanted.city, check_in=check_in, check_out=check_out, rooms=rooms)  # fmt: skip
            return await hotels.availability(question, *party)

    if not every:
        return Found([], requests, rooms)
    while True:
        try:
            first = await asked(*every[0])
            break
        except TooFewRooms:
            if rooms >= request.adults:
                raise
            rooms += 1
    answers = await asyncio.gather(*(asked(*pair) for pair in every[1:]), return_exceptions=True)
    failed = next((a for a in answers if isinstance(a, BaseException)), None)
    if failed is not None:
        raise failed
    return Found(first + [offer for answer in answers for offer in answer], requests, rooms)


# The candidates, for the code between the two model steps


def cents(offer: HotelOffer) -> int:
    return int(offer.total.amount * 100)


def nights(offer: HotelOffer) -> int:
    return (offer.check_out - offer.check_in).days


class Stays:
    """The stays specialist's candidates (`narrowing.Candidates`) for one request and its offers.

    Each hotel is named by a short code, H1 and on in the order of the hotels' names, the same
    in the schema shown to the translation and on the rows shown to the ranking.
    """

    def __init__(self, request: PlanRequested, offers: list[HotelOffer]) -> None:
        wanted = request.wanted
        self.asked = (wanted.check_in, wanted.check_out)
        self.nights = (wanted.check_out - wanted.check_in).days
        self.codes = {hotel: f"H{n}" for n, hotel in enumerate(sorted({o.hotel for o in offers}), start=1)}  # fmt: skip
        self.hotels = {offer.hotel: offer for offer in offers}  # one offer of each hotel, for its facts

    def fields(self) -> list[Field]:
        labels = {self.codes[name]: f"{name}, {o.stars} stars, {o.area}" for name, o in self.hotels.items()}  # fmt: skip
        return [
            Field("item", "check_in", "day", "the day the stay begins", lambda o: o.check_in),
            Field("item", "check_out", "day", "the day the stay ends", lambda o: o.check_out),
            Field("item", "nights", "integer", "the nights of the stay", nights),
            Field("item", "hotel", "code", "the hotel, listed with its name, its stars, and its area", lambda o: self.codes[o.hotel], labels),  # fmt: skip
            Field("item", "stars", "integer", "the hotel's stars", lambda o: o.stars),
            Field("item", "room", "code", "the kind of room, every room of the stay alike", lambda o: o.room),  # fmt: skip
            Field("item", "rate_plan", "code", "the rate plan, with its cancellation terms as listed", lambda o: o.rate_plan),  # fmt: skip
            Field("item", "rooms_left", "integer", "the rooms of this kind left at the hotel on these dates", lambda o: o.rooms_left),  # fmt: skip
            Field("item", "total", "money", "the whole stay's price, every room and every night", cents),  # fmt: skip
        ]

    def schema(self, offers: list[HotelOffer]) -> Schema:
        """The fields of the item, with the values found among its offers."""
        fields = self.fields()
        return Schema(fields, journeys=0, values={(f.name, None): {f.get(o) for o in offers} for f in fields})  # fmt: skip

    def rows(self, offers: list[HotelOffer]) -> list[Row]:
        """The offers grouped by hotel and pair of dates, each rate plan a variant, cheapest
        first; the rows listed by their dates, then the hotel's code."""
        by: dict[tuple, list[HotelOffer]] = {}
        for offer in offers:
            by.setdefault((offer.hotel, offer.check_in, offer.check_out), []).append(offer)
        found = []
        for (hotel, check_in, check_out), same in by.items():
            same.sort(key=lambda o: (cents(o), o.rate_plan, o.offer_id))
            variants: dict[str, HotelOffer] = {}
            for offer in same:
                label = offer.rate_plan if offer.rate_plan not in variants else f"{offer.rate_plan} ({offer.room})"  # fmt: skip
                variants.setdefault(label, offer)
            found.append(Row((hotel, check_in, check_out), variants, (check_in, check_out, self.codes[hotel])))  # fmt: skip
        found.sort(key=lambda row: row.listing)
        return found

    def passes(self, predicate: Predicate) -> Callable[[HotelOffer], bool]:
        get, holds = predicate.field.get, predicate.holds
        return lambda offer: holds(get(offer))

    def tested(self, predicate: Predicate) -> Callable[[HotelOffer], list]:
        get = predicate.field.get
        return lambda offer: [get(offer)]

    def key_value(self, key: OrderKey, offer: HotelOffer):
        return key.field.get(offer)

    def value(self, offer: HotelOffer, dismissed: list[str], keys: list[OrderKey]) -> int:
        zero = {DISMISSED[word] for word in dismissed if word in DISMISSED}
        day = 0 if "DAY_COST" in zero else DAY_COST
        night = 0 if "NIGHT_COST" in zero else NIGHT_COST
        moved = abs((offer.check_in - self.asked[0]).days) + abs((offer.check_out - self.asked[1]).days)  # fmt: skip
        cost = day * moved + night * abs(nights(offer) - self.nights) - STAR_VALUE * offer.stars
        return round(cents(offer) * self.nights / nights(offer)) + 100 * cost

    def price(self, offer: HotelOffer) -> int:
        return cents(offer)

    def concerns(self, dismissed: list[str]) -> list[Concern]:
        check_in, check_out = self.asked
        by_term = [
            (None, Concern("price", cents)),
            (None, Concern("stars", lambda o: -o.stars)),
            ("day", Concern("dates", lambda o: abs((o.check_in - check_in).days) + abs((o.check_out - check_out).days))),  # fmt: skip
            ("nights", Concern("nights", lambda o: abs(nights(o) - self.nights))),
            (None, Concern("flexibility", lambda o: 0 if o.cancellation.lower().startswith("free cancellation") else 1)),  # fmt: skip
        ]
        return [concern for term, concern in by_term if term not in dismissed]

    def variety(self, offer: HotelOffer) -> list[set]:
        """The hotel, and the pair of dates."""
        return [{offer.hotel}, {(offer.check_in, offer.check_out)}]

    def near_copy(self, offer: HotelOffer, other: HotelOffer) -> bool:
        """The same hotel on the same dates: another rate plan of one row."""
        return (offer.hotel, offer.check_in, offer.check_out) == (other.hotel, other.check_in, other.check_out)  # fmt: skip

    def repeats(self, key: OrderKey) -> str | None:
        """The concern repeated by an order key: the lowest total, or the most stars."""
        return {("total", "lower"): "price", ("stars", "higher"): "stars"}.get((key.field.name, key.direction))  # fmt: skip


# The bases of the plan


def bases(offers: list[HotelOffer], asked: tuple[date, date]) -> dict[str, HotelOffer]:
    """The cheapest, and the best value (the cheapest of at least FOUR_STARS stars), of the
    stays on the dates asked for, where there is one."""
    on = [o for o in offers if (o.check_in, o.check_out) == asked]
    found = {}
    if on:
        found["cheapest"] = min(on, key=lambda o: (cents(o), o.offer_id))
    starred = [o for o in on if o.stars >= FOUR_STARS]
    if starred:
        found["best value"] = min(starred, key=lambda o: (cents(o), o.offer_id))
    return found


# The text shown to the model


def item_text(request: PlanRequested, rooms: int) -> str:
    """The item as listed for the model: the city, the dates and their ranges, the rooms, the
    travellers, the budget."""
    wanted = request.wanted
    starts = days(wanted.earliest_check_in or wanted.check_in, wanted.latest_check_in or wanted.check_in)  # fmt: skip
    ends = days(wanted.earliest_check_out or wanted.check_out, wanted.latest_check_out or wanted.check_out)  # fmt: skip
    begin = "that day only" if len(starts) <= 1 else f"any day from {_day(starts[0])} to {_day(starts[-1])}"  # fmt: skip
    end = "that day only" if len(ends) <= 1 else f"any day from {_day(ends[0])} to {_day(ends[-1])}"  # fmt: skip
    asked = (wanted.check_out - wanted.check_in).days
    lines = [
        f"stay in {wanted.city}: asked from {_day(wanted.check_in)} to {_day(wanted.check_out)}, {asked} night{'s' if asked != 1 else ''}",  # fmt: skip
        f"it may begin {begin}, and end {end}",
        f"rooms: {rooms}",
    ]
    children = ", ".join(str(c.age) for c in request.children)
    lines.append(f"travellers: {request.adults} adult{'s' if request.adults > 1 else ''}; children by age: {children or 'none'}")  # fmt: skip
    budget = request.budget
    lines.append(f"budget on this item: {f'{budget.amount:,.2f} {budget.currency}' if budget else 'none'}")  # fmt: skip
    return "\n".join(lines)


def rate_plans_text(offers: list[HotelOffer]) -> str:
    """Each rate plan with its cancellation terms, and the hotels offering it where its terms differ."""  # fmt: skip
    terms: dict[str, dict[str, set[str]]] = {}
    for offer in offers:
        terms.setdefault(offer.rate_plan, {}).setdefault(offer.cancellation, set()).add(offer.hotel)  # fmt: skip
    lines = []
    for plan in sorted(terms):
        if len(terms[plan]) == 1:
            lines.append(f"- {plan}: {next(iter(terms[plan]))}")
        else:
            for cancellation, hotels in sorted(terms[plan].items()):
                lines.append(f"- {plan} ({', '.join(sorted(hotels))}): {cancellation}")
    return "\n".join(lines)


def row_line(code: str, row: Row, hotel_code: str, marks: str) -> str:
    """One row as the ranking reads it: its dates and nights, the hotel with its stars and
    area, the rooms and the rooms left, each rate plan led by its code with its total, then
    code's marks."""
    first = next(iter(row.variants.values()))
    head = f"{_day(first.check_in)} to {_day(first.check_out)}, {nights(first)} night{'s' if nights(first) != 1 else ''}"  # fmt: skip
    hotel = f"{hotel_code} {first.hotel} ({first.stars} stars; {first.area})"
    rooms = {(o.rooms, o.room, o.rooms_left) for o in row.variants.values()}
    codes = variant_codes(code, row)
    if len(rooms) == 1:
        rooms_text = _rooms(first)
        totals = "; ".join(f"{codes[plan]} {plan} {money(cents(o))}" for plan, o in row.variants.items())  # fmt: skip
    else:  # the rate plans differ in their rooms: each says its own
        rooms_text = "rooms by rate plan"
        totals = "; ".join(f"{codes[plan]} {plan} ({_rooms(o)}) {money(cents(o))}" for plan, o in row.variants.items())  # fmt: skip
    return f"{code} | {head} | {hotel} | {rooms_text} | {totals} | {marks}"


def _rooms(offer: HotelOffer) -> str:
    return f"{offer.rooms} {offer.room} room{'s' if offer.rooms > 1 else ''}, {offer.rooms_left} left"  # fmt: skip


def _day(day: date) -> str:
    return f"{day:%a} {day.isoformat()}"


# The alternatives


def stay_item(offer: HotelOffer) -> tuple[StayItem, Money]:
    """A stay as the plan carries it, and its total."""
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
        offer=Offer(supplier=offer.supplier, offer_id=offer.offer_id, price=offer.total, valid_until=offer.valid_until),  # fmt: skip
        backup=None,
    )
    return stay, Money(amount=Decimal(offer.total.amount), currency=offer.total.currency)
