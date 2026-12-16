"""The stays specialist's own parts: the search over a range of dates, the schema of its
fields, the facts of its candidates for the code between the two model steps, the text shown
to the model, and the alternatives of its plan.

A row is one hotel on one pair of dates, with each of its rate plans. The general value
weighs a stay's price against its convenience, in cents, lower being better: the price of a
night times the nights asked for, so that a shorter stay is not taken for a cheaper one, plus
the cost (COSTS) of each day of the check-in's or the check-out's move from the day asked
for and of each night more or fewer than the nights asked for, less STAR_VALUE for each star
of the hotel. A term dismissed by the parties counts nothing. The price, an order key on
the total, and the cheapest are the real total; the best value is the first by the general
value on the dates asked for, then the real total.

The concerns of the cut (`concerns.py`) measure a stay one by one, with no weight, each lower
being better: the total; the hotel's stars, the more the better; the days moved by the
check-in and by the check-out from the dates asked for; the nights more or fewer than the
nights asked for; and its flexibility, the last hour of its free cancellation in hours before
arrival, as stated by the hotels beside the terms in words, fewer being more flexible, and
NO_FREE_CANCELLATION hours for a rate plan with none. A term dismissed by the parties
leaves its concern out; the price, the stars, and the flexibility are concerns always.

Each amenity of AMENITIES is a field of its own, a code of yes or no, whether or not a hotel
of the item has it, and so is any other amenity found among the item's offers: a wish for a
pool is a predicate like any other, and a must for an amenity absent from every hotel of the
item is set aside with its note, never dropped as an unknown field.

The axes of the plan's variety (`variety.py`), in the order of their turns: the hotel, and the
pair of dates. A near copy of a stay is the same hotel on the same dates, so a row has none
among the other rows.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from travel_agency.events.planning import Money, Offer, PlanRequested, Stay, StayFare, StayWanted

from .facts import Concern, Row, variant_codes
from .fields import Field, Schema, money, price_line, terms_text, with_weekday
from .suppliers import AT_ONCE, HotelOffer, Hotels, StayQuestion, TooFewRooms
from .wishes import OrderKey, Predicate

# The general value's costs, in units of the currency, each by the term dismissing it
COSTS = {
    "day": 25,  # each day of the check-in's or the check-out's move from the day asked for
    "nights": 25,  # a night more or fewer than the nights asked for
}
VOCABULARY = tuple(COSTS)  # the terms open to dismissal, in the order shown to the model
STAR_VALUE = 50  # a star of the hotel, worth this much against the price
# the flexibility of a rate plan with no free cancellation, in hours: more than any notice
NO_FREE_CANCELLATION = 365 * 24
# Each amenity's field in words; an amenity not listed is named as the hotels name it
AMENITIES = {
    "pool": "whether the hotel has a swimming pool",
    "gym": "whether the hotel has a gym",
    "spa": "whether the hotel has a spa",
    "breakfast included": "whether breakfast is included in the price",
    "laundry": "whether the hotel has a laundry service",
    "airport shuttle": "whether the hotel runs a shuttle to the airport",
    "parking": "whether the hotel has parking",
    "restaurant": "whether the hotel has a restaurant",
}


# The search


@dataclass
class Found:
    offers: list[HotelOffer]  # every offer of every pair of dates
    requests: int  # the requests made to the hotels
    rooms: int  # the rooms of every offer, the number refused as too few raised


def days(first: date, last: date) -> list[date]:
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


def bounds(wanted: StayWanted) -> tuple[tuple[date, date], tuple[date, date]]:
    """The first and the last day to begin the stay, and the first and the last day to end it:
    the day asked for, where the parties gave no range."""
    begin = (wanted.earliest_check_in or wanted.check_in, wanted.latest_check_in or wanted.check_in)
    end = (
        wanted.earliest_check_out or wanted.check_out,
        wanted.latest_check_out or wanted.check_out,
    )
    return begin, end


def ranges(wanted: StayWanted) -> tuple[list[date], list[date]]:
    """Every day to begin the stay, and every day to end it."""
    begin, end = bounds(wanted)
    return days(*begin), days(*end)


def pairs(wanted: StayWanted) -> list[tuple[date, date]]:
    """The pairs of dates searched, each of one night or more: the dates asked for first (the
    graph searches no stay with no night), then every pair of a day to begin and a day to end
    within the ranges."""
    starts, ends = ranges(wanted)
    asked = (wanted.check_in, wanted.check_out)
    return [asked] + [(i, o) for i in starts for o in ends if o > i and (i, o) != asked]


def asked_rooms(wanted: StayWanted) -> int:
    """The rooms asked for: a stay stating none asks for one."""
    return wanted.rooms or 1


async def search(hotels: Hotels, request: PlanRequested) -> Found:
    """Every offer of every pair of dates, at most AT_ONCE requests in flight at once.

    The number of rooms is settled on the first pair: where the hotels refuse it as too few
    for the parties, the next number up is asked, never more rooms than adults. Every other
    pair is then asked with that number, so every offer found has the same rooms. A refusal
    raises the hotels' LookupError. The stay asked for is of one night or more: the graph
    searches no stay with no night.
    """
    wanted = request.wanted
    party = (request.adults, request.children)
    every = pairs(wanted)
    rooms = asked_rooms(wanted)
    at_once = asyncio.Semaphore(AT_ONCE)
    requests = 0

    async def asked(check_in: date, check_out: date) -> list[HotelOffer]:
        nonlocal requests
        async with at_once:
            requests += 1
            question = StayQuestion(
                city=wanted.city, check_in=check_in, check_out=check_out, rooms=rooms
            )
            return await hotels.availability(question, *party)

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
    """The facts of the stays specialist's candidates (`facts.Facts`) for one request and its
    offers.

    Each hotel is named by a short code, H1 and on in the order of the hotels' names, the same
    in the schema shown to the translation and on the rows shown to the ranking.
    """

    def __init__(self, request: PlanRequested, offers: list[HotelOffer]) -> None:
        wanted = request.wanted
        self.asked = (wanted.check_in, wanted.check_out)
        self.nights = (wanted.check_out - wanted.check_in).days
        self.offers = offers
        hotels = sorted({offer.hotel for offer in offers})
        self.codes = {hotel: f"H{n}" for n, hotel in enumerate(hotels, start=1)}
        # one offer of each hotel, for its facts
        self.hotels = {offer.hotel: offer for offer in offers}

    def fields(self) -> list[Field]:
        labels = {
            self.codes[name]: f"{name}, {o.stars} stars, {o.area}"
            for name, o in self.hotels.items()
        }
        # fmt: off
        return [
            Field("item", "check_in", "day", "the day the stay begins", lambda o: o.check_in),
            Field("item", "check_out", "day", "the day the stay ends", lambda o: o.check_out),
            Field("item", "nights", "integer", "the nights of the stay", nights),
            Field("item", "hotel", "code", "the hotel, listed with its name, its stars, and its area", lambda o: self.codes[o.hotel], labels),
            Field("item", "stars", "integer", "the hotel's stars", lambda o: o.stars),
            *self._amenities(),
            Field("item", "room", "code", "the kind of room, every room of the stay alike", lambda o: o.room),
            Field("item", "rate_plan", "code", "the rate plan, with its cancellation terms as listed", lambda o: o.rate_plan),
            Field("item", "rooms_left", "integer", "the rooms of this kind left at the hotel on these dates", lambda o: o.rooms_left),
            Field("item", "total", "money", "the whole stay's price, every room and every night", cents),
        ]
        # fmt: on

    def _amenities(self) -> list[Field]:
        """A field for each amenity of AMENITIES, yes or no, in that order, then for any other
        found among the offers, by its name."""
        found = {amenity for offer in self.offers for amenity in offer.amenities}
        known = list(AMENITIES)
        return [
            Field(
                "item",
                amenity.replace(" ", "_"),
                "code",
                AMENITIES.get(amenity, f"whether the hotel has {amenity}"),
                lambda o, amenity=amenity: "yes" if amenity in o.amenities else "no",
            )
            for amenity in known + sorted(found - set(known))
        ]

    def schema(self) -> Schema:
        """The fields of the item, with the values found among its offers; an amenity's field
        takes both yes and no, whatever the offers hold."""
        fields = self.fields()
        values = {(f.name, None): {f.get(o) for o in self.offers} for f in fields}
        values |= {(f.name, None): {"yes", "no"} for f in self._amenities()}
        return Schema(fields, journeys=0, values=values)

    def rows(self, offers: list[HotelOffer]) -> list[Row]:
        """The offers grouped by hotel and pair of dates, each rate plan a variant, cheapest
        first; the rows listed by their dates, then the hotel's code."""
        by: dict[tuple, list[HotelOffer]] = {}
        for offer in offers:
            by.setdefault(_hotel_and_dates(offer), []).append(offer)
        found = []
        for (hotel, check_in, check_out), same in by.items():
            same.sort(key=lambda o: (cents(o), o.rate_plan, o.offer_id))
            variants: dict[str, HotelOffer] = {}
            for offer in same:
                label = offer.rate_plan
                if label in variants:  # the rate plan again, for another kind of room
                    label = f"{offer.rate_plan} ({offer.room})"
                variants.setdefault(label, offer)
            found.append(
                Row(
                    (hotel, check_in, check_out), variants, (check_in, check_out, self.codes[hotel])
                )
            )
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
        """The general value; no order key changes it (`keys` is the protocol's)."""
        costs = {term: 0 if term in dismissed else cost for term, cost in COSTS.items()}
        moved, more_or_fewer = self._moved(offer), abs(nights(offer) - self.nights)
        cost = costs["day"] * moved + costs["nights"] * more_or_fewer - STAR_VALUE * offer.stars
        return round(cents(offer) * self.nights / nights(offer)) + 100 * cost

    def price(self, offer: HotelOffer) -> int:
        return cents(offer)

    def concerns(self, dismissed: list[str]) -> list[Concern]:
        by_term = [
            (None, Concern("price", cents)),
            (None, Concern("stars", lambda o: -o.stars)),
            ("day", Concern("dates", self._moved)),
            ("nights", Concern("nights", lambda o: abs(nights(o) - self.nights))),
            (None, Concern("flexibility", self.flexibility)),
        ]
        return [concern for term, concern in by_term if term not in dismissed]

    def flexibility(self, offer: HotelOffer) -> int:
        """The last hour of the free cancellation, in hours before arrival, fewer being more
        flexible; NO_FREE_CANCELLATION where there is none."""
        hours = offer.free_cancellation_until
        return NO_FREE_CANCELLATION if hours is None else hours

    def variety(self, offer: HotelOffer) -> list[set]:
        """The hotel, and the pair of dates."""
        return [{offer.hotel}, {(offer.check_in, offer.check_out)}]

    def near_copy(self, offer: HotelOffer, other: HotelOffer) -> bool:
        """The same hotel on the same dates: another rate plan of one row."""
        return _hotel_and_dates(offer) == _hotel_and_dates(other)

    def repeats(self, key: OrderKey) -> str | None:
        """The concern repeated by an order key: the lowest total, or the most stars."""
        repeated = {("total", "lower"): "price", ("stars", "higher"): "stars"}
        return repeated.get((key.field.name, key.direction))

    def line(self, code: str, row: Row, marks: str) -> str:
        return row_line(code, row, self.codes[row.key[0]], marks)

    def bases(self, offers: list[HotelOffer], dismissed: list[str]) -> dict[str, HotelOffer]:
        """The cheapest (the lowest total), and the best value (the first by the general value,
        the price against the hotel's stars, with the terms dismissed by the parties at no
        cost, then the lowest total) of the stays on the dates asked for, where there are
        some. One stay may be both."""
        on = [o for o in offers if (o.check_in, o.check_out) == self.asked]
        if not on:
            return {}
        return {
            "cheapest": min(on, key=lambda o: (cents(o), o.offer_id)),
            "best value": min(
                on, key=lambda o: (self.value(o, dismissed, []), cents(o), o.offer_id)
            ),
        }

    def _moved(self, offer: HotelOffer) -> int:
        """The days moved by the check-in and by the check-out from the dates asked for."""
        check_in, check_out = self.asked
        return abs((offer.check_in - check_in).days) + abs((offer.check_out - check_out).days)


def _hotel_and_dates(offer: HotelOffer) -> tuple:
    return (offer.hotel, offer.check_in, offer.check_out)


# The text shown to the model


def item_text(request: PlanRequested, rooms: int) -> str:
    """The item as listed for the model: the city, the dates and their ranges, the rooms, the
    people, the price range."""
    wanted = request.wanted
    starts, ends = ranges(wanted)
    asked = (wanted.check_out - wanted.check_in).days
    dates = f"{with_weekday(wanted.check_in)} to {with_weekday(wanted.check_out)}"
    lines = [
        f"stay in {wanted.city}: asked from {dates}, {asked} night{'s' if asked != 1 else ''}",
        f"it may begin {_span(starts)}, and end {_span(ends)}",
        f"rooms: {rooms}",
    ]
    adults = f"{request.adults} adult{'s' if request.adults > 1 else ''}"
    children = ", ".join(str(c.age) for c in request.children)
    lines.append(f"people: {adults}; children by age: {children or 'none'}")
    lines.append(price_line(request.price))
    return "\n".join(lines)


def _span(days: list[date]) -> str:
    if len(days) <= 1:
        return "that day only"
    return f"any day from {with_weekday(days[0])} to {with_weekday(days[-1])}"


def rate_plans_text(offers: list[HotelOffer]) -> str:
    """Each rate plan with its cancellation terms, and the hotels offering it where its terms
    differ."""
    return terms_text((offer.rate_plan, offer.cancellation, offer.hotel) for offer in offers)


def row_line(code: str, row: Row, hotel_code: str, marks: str) -> str:
    """One row as the ranking reads it: its dates and nights, the hotel with its stars, its
    area, and its amenities where it has some, the rooms and the rooms left, each rate plan led
    by its code with its total, then code's marks."""
    first = next(iter(row.variants.values()))
    head = (
        f"{with_weekday(first.check_in)} to {with_weekday(first.check_out)}, "
        f"{nights(first)} night{'s' if nights(first) != 1 else ''}"
    )
    amenities = f"; amenities: {', '.join(first.amenities)}" if first.amenities else ""
    hotel = f"{hotel_code} {first.hotel} ({first.stars} stars; {first.area}{amenities})"
    rooms = {(o.rooms, o.room, o.rooms_left) for o in row.variants.values()}
    codes = variant_codes(code, row)
    if len(rooms) == 1:
        rooms_text = _rooms(first)
        totals = "; ".join(
            f"{codes[plan]} {plan} {money(cents(o))}" for plan, o in row.variants.items()
        )
    else:  # the rate plans differ in their rooms: each says its own
        rooms_text = "rooms by rate plan"
        totals = "; ".join(
            f"{codes[plan]} {plan} ({_rooms(o)}) {money(cents(o))}"
            for plan, o in row.variants.items()
        )
    return f"{code} | {head} | {hotel} | {rooms_text} | {totals} | {marks}"


def _rooms(offer: HotelOffer) -> str:
    return (
        f"{offer.rooms} {offer.room} room{'s' if offer.rooms > 1 else ''}, {offer.rooms_left} left"
    )


# The alternatives


def stay_item(offer: HotelOffer) -> tuple[Stay, StayFare]:
    """The stay as the plan states it, with the hotel's amenities, and the one fare of the
    offer: its room, its rate plan, its terms, its offer, and its total. The fare is marked
    with no basis and breaks nothing: its marks are the plan's (`plan.py`)."""
    stay = Stay(
        kind="stay",
        city=offer.city,
        hotel=offer.hotel,
        stars=offer.stars,
        area=offer.area,
        amenities=offer.amenities,
        rooms=offer.rooms,
        check_in=offer.check_in,
        check_out=offer.check_out,
    )
    fare = StayFare(
        kind="stay",
        room=offer.room,
        rate_plan=offer.rate_plan,
        cancellation=offer.cancellation,
        offer=Offer(
            supplier=offer.supplier,
            offer_id=offer.offer_id,
            price=offer.total,
            valid_until=offer.valid_until,
        ),
        backup=None,
        total=Money(amount=Decimal(offer.total.amount), currency=offer.total.currency),
        bases=[],
        breaks=[],
    )
    return stay, fare
