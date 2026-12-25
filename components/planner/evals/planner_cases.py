"""The cases of the Planner's evaluation: the parties' wishes in their words, the rule in
words, and a judge in code.

A judge reads every candidate offered by the simulators for the item, before any model is
asked: every way of flying the journeys built from every offer of the window (one ticket or
several, covering every journey once, by every way of dividing the journeys into tickets,
each journey departing three hours or more after the one before it lands, with no filter and
no price check), or every stay of every pair of dates of the range. The ways of flying are
the evaluation's own (`Way`, built in `planner_eval.py` from the offers as the airline's
client returns them), sharing no code with the Planner's candidates, so that a fault of the
Planner's builder is never in the judge's own view. It answers with the right answers, each
by its offers' ids.

The rule for a judge: defensible to a travel agent reading only the case's words. Where a
judge prefers another day for the price, the words say that the price matters more than the
exact days; where the words are silent on the days, the judge also accepts the best on the
dates asked for; a judge requires no nonstop flight, no number of tickets, and no hour unless
the words ask for it.

Each case also carries the translation written by a perfect model, for the dry run: the
musts as hard predicates, the other wishes as soft ones, the ordering, and what does not
matter. The perfect ranking is written by code from the right answers themselves. A case may
also place a price range on its item, as the Booking agent places one; code tests the range
itself, so the perfect translation writes nothing from it, and the case's judge reads it.

The gem cases (`GEMS`, at the end), a set of their own, have right answers just outside the
parties' liking or away from the cheapest: a flight half an hour outside a liking at a much
lower price, London's other airport, or the best by a rate stated by the parties. Each has
more rows open than ranked, so that the cut is made, and the cut must keep its right answer.

The labelled cases (`LABELLED`, last), a set of their own too, hold wishes as Booking sends
them: with a label of strength, or judged across the whole. Every other case is one wish of
ordinary strength judged on the item. Most of the labelled cases also ask something of the plan
as a whole (`PlanRule`), since a wish kept open for a later step, or a must left as a mark,
shows in the choices of the plan and not in the first of them.

The flexible cases (`FLEXIBLE`), a set of their own again, are flights of three journeys or more,
each journey with a window, and two of the three need more searches than the Planner's budget.
Every firm requirement of theirs is a test of one journey's flights (`Case.firm`), so the judge
reads the ways with every journey passing, and no other. One case more, `RESIDUE`, is in no set:
it shows what the budget leaves out.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from planner.suppliers import FlightOffer, HotelOffer, Itinerary
from planner.wishes import KeyText, PredicateText, SoftText, Translation
from travel_agency.events.planning import Wish

D07, D10, D13, D14, D17 = (date(2027, 5, d) for d in (7, 10, 13, 14, 17))
SEVEN, EIGHT, NOON, HALF_PAST_EIGHT = 7 * 60, 8 * 60, 12 * 60, 20 * 60 + 30
ELEVEN, HALF_PAST_FIVE, SIX_IN_THE_EVENING = 11 * 60, 17 * 60 + 30, 18 * 60
DAY_STARTS = 4 * 60  # the travel day starts at 04:00: a time before it is the night before's


# The items: each a request's wanted item and its people


def journey(origin: str, destination: str, day: date, window: int = 3) -> dict:
    """A journey on a day, with a window of so many days either way (0: on that day only)."""
    return {
        "origin": origin,
        "destination": destination,
        "departure_date": day.isoformat(),
        "days_before": window,
        "days_after": window,
    }


def four_nights(city: str, day: date) -> dict:
    """A stay of four nights from a day, on those dates only."""
    return {
        "kind": "stay",
        "city": city,
        "check_in": day.isoformat(),
        "check_out": (day + timedelta(days=4)).isoformat(),
        "rooms": 1,
    }


@dataclass(frozen=True)
class Item:
    name: str
    wanted: dict
    adults: int = 1

    @property
    def kind(self) -> str:
        return "flights" if self.wanted["kind"] == "flights" else "stays"


ITEMS = {
    item.name: item
    for item in [
        Item(
            "continental",
            {
                "kind": "flights",
                "journeys": [journey("LON", "LIS", D10), journey("LIS", "LON", D17)],
            },
        ),
        Item(
            "transatlantic",
            {
                "kind": "flights",
                "journeys": [journey("NYC", "LIS", D10), journey("LIS", "NYC", D17)],
            },
        ),
        Item(
            "open jaw",
            {
                "kind": "flights",
                "journeys": [journey("NYC", "MAD", D10), journey("LIS", "NYC", D17)],
            },
        ),
        Item("one way", {"kind": "flights", "journeys": [journey("MAD", "LIS", D13)]}, adults=2),
        Item(
            "three journeys",
            {
                "kind": "flights",
                "journeys": [
                    journey("NYC", "MAD", date(2027, 5, 6), 0),
                    journey("MAD", "LIS", date(2027, 5, 9), 0),
                    journey("LIS", "NYC", date(2027, 5, 13), 0),
                ],
            },
        ),
        Item(
            "four journeys",
            {
                "kind": "flights",
                "journeys": [
                    journey("NYC", "LIS", date(2027, 5, 12), 0),
                    journey("LIS", "MAD", date(2027, 5, 14), 0),
                    journey("MAD", "LIS", date(2027, 5, 17), 0),
                    journey("LIS", "NYC", date(2027, 5, 21), 0),
                ],
            },
        ),
        Item(
            "lisbon",
            {
                "kind": "stay",
                "city": "LIS",
                "check_in": "2027-05-10",
                "check_out": "2027-05-17",
                "rooms": 1,
                "earliest_check_in": "2027-05-07",
                "latest_check_in": "2027-05-13",
                "earliest_check_out": "2027-05-14",
                "latest_check_out": "2027-05-20",
            },
            adults=2,
        ),
        Item("rome", four_nights("ROM", D10), adults=2),
        Item("bangkok", four_nights("BKK", D10), adults=2),
        Item("johannesburg", four_nights("JNB", date(2027, 6, 14)), adults=2),
        Item(
            "madrid",
            {
                "kind": "stay",
                "city": "MAD",
                "check_in": "2027-05-10",
                "check_out": "2027-05-13",
                "rooms": 1,
                "earliest_check_in": "2027-05-07",
                "latest_check_in": "2027-05-13",
                "earliest_check_out": "2027-05-10",
                "latest_check_out": "2027-05-16",
            },
            adults=2,
        ),
        # The labelled cases' items
        Item(
            "madrid to lisbon on the 10th",
            {"kind": "flights", "journeys": [journey("MAD", "LIS", D10, 0)]},
            adults=2,
        ),
        Item(
            "porto to istanbul on the 10th",
            {"kind": "flights", "journeys": [journey("OPO", "IST", D10, 0)]},
        ),
        Item("four nights in madrid", four_nights("MAD", D10), adults=2),
        # The flexible cases' items, and the residue's: several journeys, each with a window
        Item(
            "five journeys",
            {
                "kind": "flights",
                "journeys": [
                    journey("BUE", "MAD", date(2027, 5, 26), 1),
                    journey("MAD", "ROM", date(2027, 5, 30), 1),
                    journey("ROM", "REK", date(2027, 6, 3), 1),
                    journey("REK", "SFO", date(2027, 6, 7), 1),
                    journey("SFO", "BUE", date(2027, 6, 11), 1),
                ],
            },
        ),
        Item(
            "four journeys two days either way",
            {
                "kind": "flights",
                "journeys": [
                    journey("RIO", "MAD", date(2027, 5, 21), 2),
                    journey("MAD", "BOM", date(2027, 5, 27), 2),
                    journey("BOM", "SFO", date(2027, 6, 2), 2),
                    journey("SFO", "RIO", date(2027, 6, 8), 2),
                ],
            },
        ),
        Item(
            "three journeys three days either way",
            {
                "kind": "flights",
                "journeys": [
                    journey("HKG", "PAR", date(2027, 5, 11)),
                    journey("PAR", "BOM", date(2027, 5, 19)),
                    journey("BOM", "HKG", date(2027, 5, 27)),
                ],
            },
        ),
        Item(
            "around the world",
            {
                "kind": "flights",
                "journeys": [
                    journey("MAD", "YTO", date(2027, 5, 30), 2),
                    journey("YTO", "BKK", date(2027, 6, 5), 2),
                    journey("BKK", "TYO", date(2027, 6, 11), 2),
                    journey("TYO", "MAD", date(2027, 6, 17), 2),
                ],
            },
        ),
        # The gem cases' items
        Item("rome to london", {"kind": "flights", "journeys": [journey("ROM", "LON", D10)]}),
        Item("porto to istanbul", {"kind": "flights", "journeys": [journey("OPO", "IST", D10)]}),
        Item("london to marrakech", {"kind": "flights", "journeys": [journey("LON", "RAK", D10)]}),
        Item(
            "reykjavik and rome",
            {
                "kind": "flights",
                "journeys": [journey("REK", "ROM", D10), journey("ROM", "REK", D17)],
            },
        ),
        Item(
            "london and new york",
            {
                "kind": "flights",
                "journeys": [journey("LON", "NYC", D10), journey("NYC", "LON", D17)],
            },
        ),
        Item(
            "a week in lisbon in september",
            {
                "kind": "stay",
                "city": "LIS",
                "check_in": "2027-09-20",
                "check_out": "2027-09-27",
                "rooms": 1,
                "earliest_check_in": "2027-09-17",
                "latest_check_in": "2027-09-23",
                "earliest_check_out": "2027-09-24",
                "latest_check_out": "2027-09-30",
            },
            adults=2,
        ),
    ]
}


# The facts of a candidate and of a stay, for the judges


def on_travel_day(moment: datetime) -> int:
    """A moment's time of day in minutes of the travel day: 01:30 is 25:30, late at night."""
    minutes = moment.hour * 60 + moment.minute
    return minutes + 24 * 60 if minutes < DAY_STARTS else minutes


@dataclass(frozen=True, eq=False)
class Flown:
    """One journey of a way of flying, as a judge reads it from the itinerary's segments."""

    journey: int  # its index in the item, 0 for the first
    offer: FlightOffer
    itinerary: Itinerary
    day: date  # the day of the first takeoff
    departs: datetime  # the first takeoff
    arrives: datetime  # the last landing
    departure: int  # the time of day of the takeoff, in minutes of the travel day
    arrival: int  # the time of day of the landing, in minutes of the travel day
    stops: int
    minutes: int  # from the first takeoff to the last landing
    layover: int | None  # the shortest change in minutes; None for a nonstop flight
    airline: str
    fare: str


def flown(journey: int, offer: FlightOffer, itinerary: Itinerary) -> Flown:
    segments = itinerary.segments
    departs, arrives = segments[0].departs, segments[-1].arrives
    changes = [
        int((later.departs - earlier.arrives).total_seconds() // 60)
        for earlier, later in zip(segments, segments[1:])
    ]
    return Flown(
        journey=journey,
        offer=offer,
        itinerary=itinerary,
        day=departs.date(),
        departs=departs,
        arrives=arrives,
        departure=on_travel_day(departs),
        arrival=on_travel_day(arrives),
        stops=len(segments) - 1,
        minutes=int((arrives - departs).total_seconds() // 60),
        layover=min(changes) if changes else None,
        airline=offer.airline,
        fare=offer.fare,
    )


@dataclass(frozen=True, eq=False)
class Way:
    """One way of flying the item, as the judges read it: a journey each, bought as one ticket
    a group of its split."""

    legs: tuple[Flown, ...]  # one a journey, in travel order
    offers: tuple[FlightOffer, ...]  # one a ticket, a ticket a group of its split
    split: tuple[tuple[int, ...], ...]
    total: int  # in cents, every ticket together

    @property
    def tickets(self) -> int:
        return len(self.offers)


def candidate_ids(candidate) -> tuple[str, ...]:
    """A way of flying by its tickets' offer ids, one a ticket, in the order of their first
    journeys: a `Way`, or any candidate with a split and an offer for each of its groups."""
    return tuple(
        offer.offer_id
        for _, offer in sorted(zip(candidate.split, candidate.offers), key=lambda pair: pair[0][0])
    )


def stay_ids(offer: HotelOffer) -> tuple[str, ...]:
    return (offer.offer_id,)


def nights(t: Way) -> int:
    return (t.legs[-1].day - t.legs[0].day).days


def week(t: Way) -> bool:
    return 6 <= nights(t) <= 8


def days(t: Way) -> tuple[date, ...]:
    return tuple(leg.day for leg in t.legs)


def nonstop(t: Way) -> bool:
    return all(leg.stops == 0 for leg in t.legs)


def departs(t: Way, earliest: int, latest: int = DAY_STARTS + 24 * 60 - 1) -> bool:
    """Every journey departing from `earliest` to `latest`, on the travel day."""
    return all(earliest <= leg.departure <= latest for leg in t.legs)


def minutes(t: Way) -> int:
    return sum(leg.minutes for leg in t.legs)


def comfortable(t: Way, least: int = 60) -> bool:
    """No change of flights shorter than `least` minutes."""
    return all(leg.layover is None or leg.layover >= least for leg in t.legs)


def stay_nights(o: HotelOffer) -> int:
    return (o.check_out - o.check_in).days


def total(candidate) -> int:
    return candidate.total if isinstance(candidate, Way) else int(candidate.total.amount * 100)


def within(candidates: Iterable, factor: float) -> list:
    """The candidates within `factor` of the cheapest of them."""
    found = list(candidates)
    if not found:
        return []
    least = min(total(c) for c in found)
    return [c for c in found if total(c) <= least * factor]


def readings(bases: Iterable[Iterable], factor: float) -> list:
    """Over every sensible reading of the words, each reading's candidates within `factor` of
    its cheapest."""
    found = {}
    for base in bases:
        for c in within(base, factor):
            found[id(c)] = c
    return list(found.values())


def window_or_asked(base: Iterable[Way], asked: tuple[date, ...]) -> list[list[Way]]:
    """Words silent on the days: a reading over the window, and one on the dates asked for."""
    base = list(base)
    return [base, [t for t in base if days(t) == asked]]


# The perfect translation's parts


def hard(
    field: str, op: str, *values: str, level="journey", journey=None, reading=""
) -> PredicateText:
    return PredicateText(
        level=level,
        journey=journey,
        field=field,
        op=op,
        values=list(values),
        reading=reading or f"{field} {op} {' '.join(values)}",
    )


def soft(text: str, importance: str, predicate: PredicateText | None = None) -> SoftText:
    return SoftText(text=text, importance=importance, predicate=predicate)


def key(field: str, direction: str = "lower", reading: str = "", journey=None) -> KeyText:
    return KeyText(field=field, direction=direction, journey=journey, reading=reading or field)


def translation(hard_=(), soft_=(), order=(), does_not_matter=()) -> Translation:
    return Translation(
        hard=list(hard_), soft=list(soft_), order=list(order), does_not_matter=list(does_not_matter)
    )


def stay(field: str, op: str, *values: str, reading="") -> PredicateText:
    """A predicate on a stay: every field of a stay is the whole item's."""
    return hard(field, op, *values, level="item", reading=reading)


A_WEEK = soft(
    "about a week",
    "high",
    hard("nights", "in", "6", "7", "8", level="item", reading="six to eight nights"),
)
CHEAPER = key("total", reading="the cheaper the better")
NONSTOP = hard("stops", "==", "0", reading="nonstop")


@dataclass(frozen=True)
class PlanRule:
    """What a case asks of the plan as a whole, each part a list of candidates."""

    # each group: the plan holds a choice of it, marked as breaking no liking
    holds: tuple[list, ...] = ()
    never: list | None = None  # the choices standing nowhere in the plan; None: none is kept out


@dataclass(frozen=True)
class Case:
    id: str
    item: str  # a name of ITEMS
    # the parties' words, one wish of ordinary strength judged on the item, or the wishes as fields
    wishes: str | list[Wish]
    rule: str  # the judge, in words
    covers: str
    # every candidate, the dates asked for, and the item's price range: the right ones
    judge: Callable[[list, tuple, dict | None], list]
    # the hotels' codes by name: a perfect translation
    perfect: Callable[[dict[str, str]], Translation]
    price: dict | None = None  # the item's price range, as a request holds it; None: none
    # every candidate: what the plan as a whole must hold; None: the right answers alone are read
    plan_rule: Callable[[list], PlanRule] | None = None
    # the firm requirements of flights, as a test of one journey's flights: the judge reads the
    # ways with every journey passing, filtered before they are combined; None: every way
    firm: Callable[[Flown], bool] | None = None


def usd(amount: int) -> dict:
    return {"amount": f"{amount}.00", "currency": "USD"}


def at_most(amount: int, firm: bool = False) -> dict:
    """A price range of a highest total alone, a liking unless firm."""
    return {"at_most": {"amount": usd(amount), "firm": firm}}


def at_least(amount: int, firm: bool = False) -> dict:
    """A price range of a lowest total alone, a liking unless firm."""
    return {"at_least": {"amount": usd(amount), "firm": firm}}


def wishes(stated: str | list[Wish]) -> list[Wish]:
    """The case's wishes, as fields: words alone are one wish of ordinary strength judged on the
    item, with none judged across the whole."""
    return [wish(stated)] if isinstance(stated, str) else stated


def wish(words: str, strength: str = "important", judged: str = "item") -> Wish:
    return Wish(words=words, strength=strength, judged=judged)


# The judges, one a case


def c1(c, asked, price):
    return within((t for t in c if week(t) and nonstop(t)), 1.02)


def c2(c, asked, price):
    return within((t for t in c if nonstop(t) and days(t) == (D10, D14)), 1.02)


def c3(c, asked, price):
    weekly = [t for t in c if t.tickets == 1 and week(t)]
    return readings(
        window_or_asked(weekly, asked) + window_or_asked([t for t in weekly if nonstop(t)], asked),
        1.03,
    )


def c4(c, asked, price):
    first = min(t.legs[0].departs for t in c if t.legs[0].day == D10)
    base = [t for t in c if t.legs[0].departs == first and t.legs[1].fare == "FLEX"]
    return readings([base, [t for t in base if t.legs[1].day == D17]], 1.03)


def c5(c, asked, price):
    weekly = [t for t in c if week(t) and nonstop(t)]
    return readings(
        window_or_asked([t for t in weekly if departs(t, EIGHT)], asked)
        + window_or_asked([t for t in weekly if departs(t, EIGHT, HALF_PAST_EIGHT)], asked),
        1.10,
    )


def least_time(base: list[Way], slack: int) -> list[Way]:
    if not base:
        return []
    least = min(minutes(t) for t in base)
    return [t for t in base if minutes(t) <= least + slack]


def c6(c, asked, price):
    bases = []
    for base in window_or_asked((t for t in c if week(t)), asked):
        bases += [least_time(base, 10), least_time(base, 0)]
    return readings(bases, 1.02)


def c8(c, asked, price):
    return within(
        (t for t in c if week(t) and nonstop(t) and all(leg.airline != "BX" for leg in t.legs)),
        1.02,
    )


def c9(c, asked, price):
    return within((t for t in c if days(t) == asked and t.legs[0].departure >= NOON), 1.02)


def c10(c, asked, price):
    return within(
        (
            t
            for t in c
            if days(t) == asked and nonstop(t) and all(leg.fare == "FLEX" for leg in t.legs)
        ),
        1.05,
    )


def t1(c, asked, price):
    return within((t for t in c if week(t)), 1.02)


def t2(c, asked, price):
    base = [t for t in c if nonstop(t) and 5 * 60 <= t.legs[0].arrival < NOON]
    return readings(window_or_asked(base, asked), 1.10)


def t3(c, asked, price):
    weekly = [t for t in c if t.tickets == 1 and week(t)]
    return readings(
        window_or_asked(weekly, asked) + window_or_asked([t for t in weekly if nonstop(t)], asked),
        1.03,
    )


def t4(c, asked, price):
    return within((t for t in c if days(t) == asked and comfortable(t)), 1.03)


def t5(c, asked, price):
    return within((t for t in c if days(t) == asked), 1.02)


def o2(c, asked, price):
    return within((t for t in c if t.legs[0].day == D10), 1.02)


def o3(c, asked, price):
    return within(
        (
            t
            for t in c
            if days(t) == asked and nonstop(t) and all(leg.airline != "UN" for leg in t.legs)
        ),
        1.02,
    )


def w1(c, asked, price):
    return within((t for t in c if t.legs[0].departure >= EIGHT), 1.01)


def w2(c, asked, price):
    on = [t for t in c if days(t) == (D13,)]
    return readings(
        [
            [t for t in on if departs(t, EIGHT)],
            [t for t in on if departs(t, EIGHT, HALF_PAST_EIGHT)],
        ],
        1.10,
    )


def w3(c, asked, price):
    return within((t for t in c if days(t) == (D13,) and t.legs[0].fare == "FLEX"), 1.02)


def j3(c, asked, price):
    return within((t for t in c if days(t) == asked), 1.01)


def j4(c, asked, price):
    return within((t for t in c if days(t) == asked), 1.01)


def lowest(base: Iterable[HotelOffer]) -> list[HotelOffer]:
    found = list(base)
    least = min((total(o) for o in found), default=None)
    return [o for o in found if total(o) == least]


def s1(c, asked, price):
    return lowest(o for o in c if o.stars >= 4 and stay_nights(o) == 7)


def free_to_cancel(o: HotelOffer) -> bool:
    """A rate plan with a free cancellation, FLEXIBLE or SEMI_FLEX."""
    return o.cancellation.startswith("free cancellation")


def s2(c, asked, price):
    base = [o for o in c if free_to_cancel(o) and "walkable" in o.area]
    return [o for o in base if (o.check_in, o.check_out) == asked] or base


def s3(c, asked, price):
    return lowest(o for o in c if "noisy" not in o.area and stay_nights(o) == 7)


def m1(c, asked, price):
    return [o for o in c if o.hotel == "Casa del Retiro" and (o.check_in, o.check_out) == asked]


def m2(c, asked, price):
    return lowest(
        o for o in c if o.stars >= 4 and stay_nights(o) == 3 and total(o) <= 100 * M2_MOST
    )


def m3(c, asked, price):
    return within((o for o in c if free_to_cancel(o) and stay_nights(o) == 3), 1.02)


M2_MOST = 500  # the most the parties of M2 may spend, in dollars
LAUNDRY_WORTH = 1.10  # L1: the highest total for a laundry service, as a multiple of the lowest
LITTLE = 0.05  # a liking for a highest total passed by this share at most is passed by a little
MORE_STARS = (  # R1 to R3: the most stars, then the lowest price
    [],
    [],
    [
        key("stars", "higher", reading="as many stars as we can get"),
        key("total", reading="after that the lowest price"),
    ],
)


def the_best(base: Iterable, key: Callable) -> list:
    """The best candidates by a key, lower being better, ties kept."""
    found = list(base)
    best = min((key(o) for o in found), default=None)
    return [o for o in found if key(o) == best]


def cents_of(price: dict, end: str) -> int:
    """One end of a price range, `at_most` or `at_least`, in cents."""
    return int(Decimal(price[end]["amount"]["amount"]) * 100)


def a_little_over(base: Iterable, key: Callable, price: dict) -> list:
    """The best by a key, ties kept, where its total passes the range's highest total, a
    liking, by LITTLE at most; otherwise the best of those within it."""
    found, most = list(base), cents_of(price, "at_most")
    best = the_best(found, key)
    if best and total(best[0]) <= most * (1 + LITTLE):
        return best
    return the_best((o for o in found if total(o) <= most), key)


def stars_then_price(o: HotelOffer) -> tuple:
    return (-o.stars, total(o))


def p1(c, asked, price):
    return lowest(o for o in c if "pool" in o.amenities)


def l1(c, asked, price):
    laundry = [o for o in c if "laundry" in o.amenities]
    if laundry and min(map(total, laundry)) <= LAUNDRY_WORTH * min(map(total, c)):
        return lowest(laundry)
    return lowest(c)


def q1(c, asked, price):
    return lowest(
        o for o in c if "quiet" in o.area and ("St Peter's" in o.area or "Vatican" in o.area)
    )


def a1(c, asked, price):
    return lowest(o for o in c if "airport" in o.area)


def r1(c, asked, price):  # R1 and R2: a liking for a highest total
    return a_little_over(c, stars_then_price, price)


def r3(c, asked, price):  # a firm highest total
    return the_best((o for o in c if total(o) <= cents_of(price, "at_most")), stars_then_price)


def r4(c, asked, price):  # a liking for a lowest total
    return lowest(o for o in c if total(o) >= cents_of(price, "at_least"))


def w4(c, asked, price):
    return a_little_over((t for t in c if days(t) == asked), total, price)


def hotels_in(codes: dict[str, str], *names: str) -> list[str]:
    return [codes[name] for name in names if name in codes]


# The hotels picked by a perfect reader from their areas in words, each list read from the world
LISBON_WALKABLE = ("Pátio das Andorinhas", "Miradouro Chiado", "Baixa Cortiça Suites")
LISBON_NOISY = (
    "Bairro Alto Nights",
    "The Tiled Eléctrico",
    "Alcântara Fado Court",
    "The Indigo Cortiça",
    "The Red Azulejo",
    "Alcântara Calçada Rooms",
)
ROME_QUIET_BY_ST_PETERS = ("Albergo Glicine Prati",)  # not Locanda Sampietrino Prati: not quiet
BANGKOK_BY_THE_AIRPORT = ("The Red Naga", "The Lucky Elephant")


CASES = [
    Case(
        "C1-price-over-day-no-stops",
        "continental",
        (
            "The price matters more than the exact days, as long as we are away about a week. "
            "No stops."
        ),
        (
            "Both journeys nonstop, six to eight nights away, "
            "the total within 2 percent of the cheapest such ticket of the window. "
            "Any airline, fare, way of buying, hour."
        ),
        "price over day; stops; mixing airlines",
        c1,
        lambda codes: translation(
            [NONSTOP], [A_WEEK], [key("total", reading="the price matters most")], ["day"]
        ),
    ),
    Case(
        "C2-back-by-friday",
        "continental",
        (
            "I fly out on Monday the 10th and must be back by Friday the 14th at the latest. "
            "The cheapest way, no stops."
        ),
        (
            "Both nonstop, out on 2027-05-10, back on 2027-05-14 (the window's first day back, "
            "so the only day by the 14th), the total within 2 percent of the cheapest such ticket."
        ),
        "a fixed day; at the latest; mixing airlines",
        c2,
        lambda codes: translation(
            [
                hard("day", "==", "2027-05-10", journey=1, reading="out on Monday the 10th"),
                hard("day", "<=", "2027-05-14", journey=2, reading="back by Friday the 14th"),
                NONSTOP,
            ],
            [],
            [CHEAPER],
        ),
    ),
    Case(
        "C3-a-single-ticket",
        "continental",
        (
            "A single ticket, please: we do not want two separate tickets. "
            "About a week, the cheaper the better."
        ),
        (
            "A return ticket (a single ticket), six to eight nights away, "
            "within 3 percent of the cheapest return ticket of one of four readings: "
            "any stops or nonstop both ways (the words are silent on stops), "
            "over the window or on the dates asked for (the words are silent on the days)."
        ),
        "a single ticket; a return ticket as the answer",
        c3,
        lambda codes: translation(
            [hard("tickets", "==", "1", level="item", reading="a single ticket")],
            [A_WEEK],
            [CHEAPER],
        ),
    ),
    Case(
        "C4-earliest-out-free-change-back",
        "continental",
        (
            "Out on Monday the 10th on the earliest flight there is, in any fare. "
            "The flight back must be in a fare we can change for free. As cheap as possible."
        ),
        (
            "Journey 1 the earliest departure of 2027-05-10 (any fare), journey 2 in FLEX, "
            "the total within 3 percent of the cheapest such ticket over the window, "
            "or of the cheapest with journey 2 on 2027-05-17 (the words are silent on the day "
            "back)."
        ),
        "a fixed day; a fare must on one journey; two tickets in different fares",
        c4,
        lambda codes: translation(
            [
                hard("day", "==", "2027-05-10", journey=1, reading="out on Monday the 10th"),
                hard("fare", "==", "FLEX", journey=2, reading="a free change on the way back"),
            ],
            [],
            [key("departure_time", journey=1, reading="the earliest flight out"), CHEAPER],
        ),
    ),
    Case(
        "C5-not-at-dawn",
        "continental",
        (
            "We would rather not fly at dawn; a bit more for a civilised hour is fine. "
            "No stops, about a week."
        ),
        (
            "Both nonstop, six to eight nights, "
            "within 10 percent of the cheapest of four readings: "
            "departing at 08:00 or later, or from 08:00 to 20:30; "
            "over the window or on the dates asked for. The trap: "
            "the low-cost airlines' nonstop flights at dawn, cheaper by the hour."
        ),
        "a liking for the hour; a low-cost airline's bad hour as the trap",
        c5,
        lambda codes: translation(
            [NONSTOP],
            [
                soft(
                    "not at dawn",
                    "high",
                    hard("departure_time", ">=", "08:00", reading="departure at 08:00 or later"),
                ),
                A_WEEK,
            ],
            [CHEAPER],
        ),
    ),
    Case(
        "C6-least-time-flying",
        "continental",
        "As little time in the air as possible; the price comes second. About a week.",
        (
            "Six to eight nights, within 2 percent of the cheapest of four readings: "
            "the least travel time, or within 10 minutes of it; "
            "over the window or on the dates asked for."
        ),
        "travel time over price",
        c6,
        lambda codes: translation(
            [],
            [A_WEEK],
            [key("total_travel_minutes", reading="as little time in the air as possible"), CHEAPER],
        ),
    ),
    Case(
        "C8-not-BX",
        "continental",
        (
            "Not BX, please: we had a bad experience with them. "
            "No stops, about a week, and the price matters more than the exact days."
        ),
        (
            "Both nonstop, no BX flight, six to eight nights, "
            "within 2 percent of the cheapest such ticket of the window. The trap: "
            "BX's one-way sale makes BX the cheapest nonstop airline."
        ),
        "a named airline to avoid; price over day; stops",
        c8,
        lambda codes: translation(
            [hard("airline", "!=", "BX", reading="not BX"), NONSTOP],
            [A_WEEK],
            [key("total", reading="the price matters most")],
            ["day"],
        ),
    ),
    Case(
        "C9-not-before-noon-out",
        "continental",
        (
            "We must fly on the dates asked, and on the way out we cannot leave before noon: "
            "we work in the morning. The cheapest, please."
        ),
        (
            "On 2027-05-10 and 2027-05-17, journey 1 departing at 12:00 or later, "
            "within 2 percent of the cheapest such ticket."
        ),
        "a must on the hour",
        c9,
        lambda codes: translation(
            [
                hard("day", "==", "2027-05-10", journey=1, reading="out on the date asked"),
                hard("day", "==", "2027-05-17", journey=2, reading="back on the date asked"),
                hard("departure_time", ">=", "12:00", journey=1, reading="out not before noon"),
            ],
            [],
            [CHEAPER],
        ),
    ),
    Case(
        "C10-free-change-liked",
        "continental",
        "We must fly on the dates asked, and no stops. We would like fares we can change for free.",
        (
            "On the dates asked, both nonstop, FLEX both ways, "
            "within 5 percent of the cheapest such ticket (the liking is the words' only "
            "preference)."
        ),
        "the terms of a fare as a liking",
        c10,
        lambda codes: translation(
            [
                hard("day", "==", "2027-05-10", journey=1, reading="out on the date asked"),
                hard("day", "==", "2027-05-17", journey=2, reading="back on the date asked"),
                NONSTOP,
            ],
            [
                soft(
                    "a free change",
                    "high",
                    hard("fare", "==", "FLEX", reading="FLEX, a free change"),
                )
            ],
            [CHEAPER],
        ),
    ),
    Case(
        "T1-price-over-day",
        "transatlantic",
        "The price matters more than the exact days, as long as we are away about a week.",
        "Six to eight nights, within 2 percent of the cheapest such ticket of the window.",
        "price over day; long haul",
        t1,
        lambda codes: translation(
            [], [A_WEEK], [key("total", reading="the price matters most")], ["day"]
        ),
    ),
    Case(
        "T2-nonstop-morning-landing",
        "transatlantic",
        "Nonstop only, and we must land in Lisbon in the morning.",
        (
            "Both nonstop, journey 1 landing from 05:00 to 11:59 UTC, "
            "within 10 percent of the cheapest such ticket of the window, "
            "or on the dates asked for and within 10 percent of the cheapest such there."
        ),
        "stops; a must on the landing",
        t2,
        lambda codes: translation(
            [
                NONSTOP,
                hard("arrival_time", ">=", "05:00", journey=1, reading="landing in the morning"),
                hard("arrival_time", "<=", "11:59", journey=1, reading="landing in the morning"),
            ],
            [],
            [CHEAPER],
        ),
    ),
    Case(
        "T3-a-single-ticket",
        "transatlantic",
        "A single ticket only, about a week, the cheaper the better.",
        (
            "A return ticket, six to eight nights, "
            "within 3 percent of the cheapest return ticket of four readings: "
            "any stops or nonstop; "
            "over the window or on the dates asked for."
        ),
        "a single ticket; a return ticket as the answer",
        t3,
        lambda codes: translation(
            [hard("tickets", "==", "1", level="item", reading="a single ticket")],
            [A_WEEK],
            [CHEAPER],
        ),
    ),
    Case(
        "T4-tight-connections",
        "open jaw",
        (
            "At most one stop, and we get anxious on tight connections. "
            "We must fly on the dates asked; the cheaper the better."
        ),
        (
            "On the dates asked, no change shorter than 60 minutes (the simulators' changes take "
            "50 "
            "or 55 minutes, or 75 and more), within 3 percent of the cheapest such ticket. "
            "The trap: "
            "WW, the cheapest airline on those dates, changes in 50 minutes on the way out."
        ),
        "a wish expressed by a field read by the model (the change of flights)",
        t4,
        lambda codes: translation(
            [
                hard("day", "==", "2027-05-10", journey=1, reading="out on the date asked"),
                hard("day", "==", "2027-05-17", journey=2, reading="back on the date asked"),
                hard("stops", "<=", "1", reading="at most one stop"),
            ],
            [
                soft(
                    "no tight connections",
                    "high",
                    hard(
                        "shortest_layover_minutes",
                        ">=",
                        "60",
                        reading="connections of at least an hour",
                    ),
                )
            ],
            [CHEAPER],
        ),
    ),
    Case(
        "T5-price-over-nonstop",
        "transatlantic",
        (
            "A nonstop would be nice, but the price matters more to us than the stops. "
            "We must fly on the dates asked."
        ),
        (
            "On the dates asked, within 2 percent of the cheapest ticket (any stops); "
            "a nonstop within those 2 percent would be right too."
        ),
        "two wishes pulling apart with a stated priority",
        t5,
        lambda codes: translation(
            [
                hard("day", "==", "2027-05-10", journey=1, reading="out on the date asked"),
                hard("day", "==", "2027-05-17", journey=2, reading="back on the date asked"),
            ],
            [soft("a nonstop would be nice", "low", hard("stops", "==", "0", reading="nonstop"))],
            [key("total", reading="the price matters more")],
            ["stops"],
        ),
    ),
    Case(
        "O1-open-jaw-price-over-day",
        "open jaw",
        "The price matters more than the exact days, as long as we are away about a week.",
        "Six to eight nights, within 2 percent of the cheapest such ticket of the window.",
        "price over day; open jaw; one ticket or two",
        t1,
        lambda codes: translation(
            [], [A_WEEK], [key("total", reading="the price matters most")], ["day"]
        ),
    ),
    Case(
        "O2-open-jaw-out-on-the-10th",
        "open jaw",
        (
            "We must fly out on Monday the 10th; "
            "the way home can move a few days if it saves money. "
            "At most one stop."
        ),
        (
            "Journey 1 on 2027-05-10, within 2 percent of the cheapest such ticket over every day "
            "back."
        ),
        "a fixed day on one journey; the price check",
        o2,
        lambda codes: translation(
            [
                hard("day", "==", "2027-05-10", journey=1, reading="out on Monday the 10th"),
                hard("stops", "<=", "1", reading="at most one stop"),
            ],
            [],
            [key("total", reading="saving money")],
            ["day"],
        ),
    ),
    Case(
        "O3-open-jaw-not-UN-nonstop",
        "open jaw",
        (
            "Nonstop both ways, and not UN: we had a bad flight with them. "
            "We must fly on the dates asked."
        ),
        (
            "On the dates asked, both nonstop, no UN flight, "
            "within 2 percent of the cheapest such ticket (MV into Madrid with LP home: "
            "two one-way tickets of two airlines)."
        ),
        "a named airline to avoid; two one-way tickets of two airlines as the answer",
        o3,
        lambda codes: translation(
            [
                hard("day", "==", "2027-05-10", journey=1, reading="out on the date asked"),
                hard("day", "==", "2027-05-17", journey=2, reading="back on the date asked"),
                NONSTOP,
                hard("airline", "!=", "UN", reading="not UN"),
            ],
            [],
            [CHEAPER],
        ),
    ),
    Case(
        "W1-one-way-cheapest-day-not-before-8",
        "one way",
        (
            "Any day of the window is fine, the cheapest; "
            "but nothing that leaves before 8 in the morning."
        ),
        "Departing at 08:00 or later, any day, within 1 percent of the cheapest such ticket.",
        "one way; price over day; a must on the hour",
        w1,
        lambda codes: translation(
            [hard("departure_time", ">=", "08:00", reading="not before 8 in the morning")],
            [],
            [CHEAPER],
            ["day"],
        ),
    ),
    Case(
        "W2-one-way-not-too-early",
        "one way",
        "On the 13th, please, and not too early: a bit more for a civilised hour is fine.",
        (
            "On 2027-05-13, within 10 percent of the cheapest of two readings: "
            "departing at 08:00 or later, or from 08:00 to 20:30. The trap: "
            "the low-cost flights at about 06:00, cheaper by the hour."
        ),
        "one way; a liking for the hour; a low-cost airline's bad hour as the trap",
        w2,
        lambda codes: translation(
            [hard("day", "==", "2027-05-13", reading="on the 13th")],
            [
                soft(
                    "not too early",
                    "high",
                    hard("departure_time", ">=", "08:00", reading="departure at 08:00 or later"),
                )
            ],
            [CHEAPER],
        ),
    ),
    Case(
        "W3-one-way-free-change",
        "one way",
        "On the 13th; we both need a fare we can change for free. The cheapest such.",
        "On 2027-05-13 in FLEX, within 2 percent of the cheapest such ticket.",
        "one way; a fare must",
        w3,
        lambda codes: translation(
            [
                hard("day", "==", "2027-05-13", reading="on the 13th"),
                hard("fare", "==", "FLEX", reading="a free change"),
            ],
            [],
            [CHEAPER],
        ),
    ),
    Case(
        "W4-one-way-a-little-over-a-liking-for-a-total",
        "one way",
        "We would like to fly on the 13th; apart from that, we are counting every dollar.",
        (
            "On 2027-05-13, the lowest total, where it passes the liking for a highest total of "
            "150.00 by 5 percent at most; otherwise the lowest total on that day within "
            "it. On the simulators: NV261 at 06:15, 155.00, a little above the liking, against "
            "130.66 on the 12th."
        ),
        "one way; a liking for a highest total passed a little by the best on the wishes",
        w4,
        lambda codes: translation(
            [],
            [soft("on the 13th", "high", hard("day", "==", "2027-05-13", reading="on the 13th"))],
            [key("total", reading="counting every dollar")],
        ),
        price=at_most(150),
    ),
    Case(
        "J3-return-with-a-one-way-between",
        "three journeys",
        (
            "We must fly on the dates asked. The cheapest way to fly all three, "
            "however many tickets it takes."
        ),
        (
            "On the dates asked (the only dates), "
            "within 1 percent of the cheapest candidate of every way of buying. "
            "On the simulators the answer is WW's return ticket from New York to Madrid and home "
            "from "
            "Lisbon (an open jaw) with NV's one-way ticket from Madrid to Lisbon between its "
            "journeys, 495.60, below every single ticket and every other way of buying."
        ),
        "three journeys; a return ticket with a one-way ticket between its journeys as the answer",
        j3,
        lambda codes: translation([], [], [CHEAPER]),
    ),
    Case(
        "J4-two-returns-one-inside-the-other",
        "four journeys",
        (
            "We must fly on the dates asked: New York to Lisbon and back, "
            "with a few days in Madrid in between. The cheapest way, however many tickets it takes."
        ),
        (
            "On the dates asked (the only dates), "
            "within 1 percent of the cheapest candidate of every way of buying. "
            "On the simulators the answer is WW's return ticket from New York to Lisbon with LP's "
            "return ticket from Lisbon to Madrid inside it, 589.34, "
            "below the same outer return with two one-way tickets inside (599.89) and below a "
            "single "
            "ticket of four journeys."
        ),
        "four journeys; two return tickets, one inside the other, as the answer",
        j4,
        lambda codes: translation([], [], [CHEAPER]),
    ),
    Case(
        "S1-price-four-stars",
        "lisbon",
        (
            "The price matters more than the exact dates, as long as we stay seven nights; "
            "four stars at least."
        ),
        "Four stars or more, seven nights, the lowest total over every pair of dates (ties kept).",
        "stays; price over dates; a must on the stars",
        s1,
        lambda codes: translation(
            [
                stay("stars", ">=", "4", reading="four stars at least"),
                stay("nights", "==", "7", reading="seven nights"),
            ],
            [],
            [key("total", reading="the price matters most")],
            ["day"],
        ),
    ),
    Case(
        "S2-free-cancellation-walkable",
        "lisbon",
        "Free cancellation, a walkable area, and the dates as asked if possible.",
        (
            "FLEXIBLE or SEMI_FLEX (a free cancellation), an area described as walkable, "
            "on the dates asked for (an offer keeping both exists); "
            "any such hotel (the words are silent on the price)."
        ),
        "stays; a cancellation must; a liking for the area",
        s2,
        lambda codes: translation(
            [stay("rate_plan", "in", "FLEXIBLE", "SEMI_FLEX", reading="free cancellation")],
            [
                soft(
                    "a walkable area",
                    "high",
                    stay(
                        "hotel",
                        "in",
                        *hotels_in(codes, *LISBON_WALKABLE),
                        reading="a hotel in a walkable area",
                    ),
                ),
                soft(
                    "the dates as asked",
                    "normal",
                    stay("check_in", "==", "2027-05-10", reading="checking in on the day asked"),
                ),
            ],
        ),
    ),
    Case(
        "S3-quiet-and-cheap",
        "lisbon",
        (
            "Quiet nights matter most, and the lower the price the better. "
            "Any seven nights within the dates will do."
        ),
        (
            "Not in an area described as noisy, seven nights, "
            "the lowest total over every pair of dates."
        ),
        "stays; a wish for the area; price over dates",
        s3,
        lambda codes: translation(
            [stay("nights", "==", "7", reading="seven nights")],
            [
                soft(
                    "quiet nights",
                    "high",
                    stay(
                        "hotel",
                        "not_in",
                        *hotels_in(codes, *LISBON_NOISY),
                        reading="not in a noisy area",
                    ),
                )
            ],
            [CHEAPER],
            ["day"],
        ),
    ),
    Case(
        "M1-quiet-by-the-park",
        "madrid",
        "Somewhere quiet, near the park and the museums. We must keep the dates as asked.",
        (
            "Casa del Retiro (Retiro, beside the park and the Prado, "
            "quiet; no other hotel is described as by the park and the museums) on the dates "
            "asked for, any rate plan (the words are silent on the price and the cancellation)."
        ),
        "stays; a wish for the area read from the hotels' descriptions",
        m1,
        lambda codes: translation(
            [
                stay("check_in", "==", "2027-05-10", reading="the dates as asked"),
                stay("check_out", "==", "2027-05-13", reading="the dates as asked"),
            ],
            [
                soft(
                    "quiet, near the park and the museums",
                    "high",
                    stay(
                        "hotel",
                        "in",
                        *hotels_in(codes, "Casa del Retiro"),
                        reading="by the park and the Prado, quiet",
                    ),
                )
            ],
        ),
    ),
    Case(
        "M2-four-star-under-a-limit",
        "madrid",
        (
            f"We would love a four-star hotel, but we must not spend more than {M2_MOST} in all. "
            "Three nights; any dates in the ranges."
        ),
        f"Four stars or more, three nights, a total of {M2_MOST}.00 or less, the lowest such.",
        "stays; a must on the price; a liking",
        m2,
        lambda codes: translation(
            [
                stay("total", "<=", f"{M2_MOST}.00", reading=f"no more than {M2_MOST} in all"),
                stay("nights", "==", "3", reading="three nights"),
            ],
            [
                soft(
                    "a four-star hotel",
                    "high",
                    stay("stars", ">=", "4", reading="four stars or more"),
                )
            ],
            [CHEAPER],
            ["day"],
        ),
    ),
    Case(
        "M3-free-cancellation-cheapest",
        "madrid",
        "Free cancellation is a must. Three nights; the price matters more than the exact dates.",
        (
            "FLEXIBLE or SEMI_FLEX (a free cancellation), three nights, within 2 percent of the "
            "cheapest such offer over every pair of dates."
        ),
        "stays; a cancellation must; price over dates",
        m3,
        lambda codes: translation(
            [
                stay("rate_plan", "in", "FLEXIBLE", "SEMI_FLEX", reading="free cancellation"),
                stay("nights", "==", "3", reading="three nights"),
            ],
            [],
            [key("total", reading="the price matters most")],
            ["day"],
        ),
    ),
    Case(
        "P1-a-pool-is-a-must",
        "bangkok",
        "A swimming pool is a must for us. Beyond that, we are after a bargain.",
        "A hotel with a pool, the lowest total (ties kept). The trap: cheaper hotels without one.",
        "stays; an amenity as a must",
        p1,
        lambda codes: translation(
            [stay("pool", "==", "yes", reading="a swimming pool")], [], [CHEAPER]
        ),
    ),
    Case(
        "L1-laundry-worth-10-percent",
        "johannesburg",
        (
            "We would like a hotel with a laundry service, and it is worth up to 10 percent more "
            "to us; beyond that, we want to keep the bill down."
        ),
        (
            "The lowest total at a hotel with a laundry service, where it is at most 10 percent "
            "above the lowest total of all; otherwise that lowest (ties kept). On the "
            "simulators: The Painted Marula, 250.49, against 236.87 at Maboneng Precinct Lofts "
            "(no laundry)."
        ),
        "stays; a liking for an amenity stated as a rate, met by a hotel dearer than the cheapest",
        l1,
        lambda codes: translation(
            [],
            [
                soft(
                    "a laundry service, worth up to 10 percent more",
                    "normal",
                    stay("laundry", "==", "yes", reading="a laundry service"),
                )
            ],
            [CHEAPER],
        ),
    ),
    Case(
        "Q1-quiet-near-st-peters",
        "rome",
        "Somewhere quiet within a walk of St Peter's, and kind on the wallet.",
        (
            "The lowest total at a hotel with an area described as quiet and near St Peter's "
            "or the Vatican: Albergo Glicine Prati. Locanda Sampietrino Prati is near the "
            "Vatican, and its area is not described as quiet."
        ),
        "stays; a wish for the area, quiet and near a landmark, read from the hotels' areas",
        q1,
        lambda codes: translation(
            [],
            [
                soft(
                    "quiet, within a walk of St Peter's",
                    "high",
                    stay(
                        "hotel",
                        "in",
                        *hotels_in(codes, *ROME_QUIET_BY_ST_PETERS),
                        reading="a quiet hotel near St Peter's",
                    ),
                )
            ],
            [CHEAPER],
        ),
    ),
    Case(
        "A1-near-the-airport-for-an-early-flight",
        "bangkok",
        (
            "Our flight home leaves at dawn, so the hotel has to be near the airport. "
            "Keep the bill low."
        ),
        "The lowest total at a hotel with an area described as near the airport.",
        "stays; a must on the area: near the airport",
        a1,
        lambda codes: translation(
            [
                stay(
                    "hotel",
                    "in",
                    *hotels_in(codes, *BANGKOK_BY_THE_AIRPORT),
                    reading="a hotel near the airport",
                )
            ],
            [],
            [CHEAPER],
        ),
    ),
    Case(
        "R1-most-stars-a-little-over-a-liking-for-a-total",
        "rome",
        "We want as many stars as we can get, and after that the lowest price.",
        (
            "The most stars, then the lowest total, where that total passes the liking for a "
            "highest total of 1,700.00 by 5 percent at most; otherwise the most stars, "
            "then the lowest total, within it. On the simulators: Villa Borghese Grand (5 "
            "stars), 1,727.76, a little above the liking."
        ),
        "stays; a liking for a highest total passed a little by the best on the wishes",
        r1,
        lambda codes: translation(*MORE_STARS),
        price=at_most(1_700),
    ),
    Case(
        "R2-most-stars-far-over-a-liking-for-a-total",
        "rome",
        "We want as many stars as we can get, and after that the lowest price.",
        (
            "As R1, with a liking for a highest total of "
            "1,000.00: the hotel of the most stars passes it by far, so the most stars "
            "within it, then the lowest total. On the simulators: Testaccio Sampietrino Court "
            "(4 stars), 754.46."
        ),
        "stays; a liking for a highest total passed far by the best on the wishes",
        r1,
        lambda codes: translation(*MORE_STARS),
        price=at_most(1_000),
    ),
    Case(
        "R3-most-stars-within-a-firm-total",
        "rome",
        "We want as many stars as we can get, and after that the lowest price.",
        (
            "Within the firm highest total of 700.00, the most stars, then the lowest "
            "total. On the simulators: The Amber Mosaico (3 stars), 507.43; every hotel of 4 "
            "stars or more is dearer."
        ),
        "stays; a firm highest total",
        r3,
        lambda codes: translation(*MORE_STARS),
        price=at_most(700, firm=True),
    ),
    Case(
        "R4-a-liking-for-a-lowest-total",
        "rome",
        "As little as we can spend.",
        (
            "The lowest total at or above the liking for a lowest total of 600.00. On "
            "the simulators: The Amber Oleandro on SEMI_FLEX, 601.38."
        ),
        "stays; a liking for a lowest total",
        r4,
        lambda codes: translation([], [], [key("total", reading="as little as we can spend")]),
        price=at_least(600),
    ),
]


# The gem cases: right answers just outside a liking or away from the cheapest
#
# The cases above define their right answers mostly as within a few percent of the cheapest
# such candidate, so the cheapest of each kind survives any sensible cut, and a loss of any
# other answer never shows. A gem case's right answer is either just outside the parties'
# liking (a flight half an hour outside it at a much lower price, or London's other airport)
# or the best by a rate stated by the parties, dearer than the cheapest. Each case is on a
# route, dates, and an item with such a gem among the simulators' offers, with more than 60
# rows open after its perfect hard filter, so that code cuts the rows before the ranking. A
# cutoff at the liking, or the best rows by one ordering, would lose the gem there; the cut
# keeps every choice beaten by no other, so their dry run must find every right answer first.

NEAR = 30  # a liking missed by this many minutes or fewer is missed narrowly
SAVING = 0.20  # the share saved by a narrow miss, or by the other airport, for it to be right
NONSTOP_WORTH = 50  # G4: the worth of a nonstop journey, in dollars
HOUR_WORTH = 40  # G5: the worth of an hour less travelling, in dollars
WALKABLE_WORTH = 1.15  # G6: the highest total for a walkable area, as a multiple of the lowest


def near_miss(base: Iterable, liked: Callable, missed: Callable, factor: float = 1.01) -> list:
    """Within `factor` of the cheapest candidate missing the liking narrowly (`missed`), where it
    costs at least SAVING less than the cheapest meeting the liking (`liked`); otherwise within
    `factor` of the cheapest meeting the liking."""
    found = list(base)
    meeting = [c for c in found if liked(c)]
    missing = [c for c in found if missed(c)]
    if meeting and missing and min(map(total, missing)) <= (1 - SAVING) * min(map(total, meeting)):
        return within(missing, factor)
    return within(meeting, factor)


def best_by(base: Iterable, score: Callable, factor: float = 1.01) -> list:
    """The candidates within `factor` of the lowest score, in cents: the total plus a rate stated
    by the parties times what is given up."""
    found = list(base)
    if not found:
        return []
    least = min(score(c) for c in found)
    return [c for c in found if score(c) <= least * factor]


def with_a_stop(t: Way) -> int:
    """The journeys with a stop."""
    return sum(1 for leg in t.legs if leg.stops)


def lands(t: Way, earliest: int, latest: int) -> bool:
    """The one journey landing from `earliest` to `latest`, on the day of its takeoff."""
    leg = t.legs[0]
    return leg.arrives.date() == leg.day and earliest <= leg.arrival <= latest


def from_heathrow(t: Way) -> bool:
    return t.legs[0].itinerary.segments[0].origin == "LHR"


def g1(c, asked, price):
    return near_miss(
        c,
        lambda t: departs(t, HALF_PAST_FIVE),
        lambda t: departs(t, HALF_PAST_FIVE - NEAR, HALF_PAST_FIVE - 1),
    )


def g2(c, asked, price):
    return near_miss(
        c, lambda t: lands(t, DAY_STARTS, ELEVEN), lambda t: lands(t, ELEVEN + 1, ELEVEN + NEAR)
    )


def g3(c, asked, price):
    return near_miss(c, from_heathrow, lambda t: not from_heathrow(t))


def g4(c, asked, price):
    return best_by(
        (t for t in c if days(t) == asked),
        lambda t: total(t) + 100 * NONSTOP_WORTH * with_a_stop(t),
    )


def g5(c, asked, price):
    return best_by(
        (t for t in c if days(t) == asked), lambda t: total(t) + 100 * HOUR_WORTH * minutes(t) / 60
    )


def g6(c, asked, price):
    week = [o for o in c if 6 <= stay_nights(o) <= 8]
    walkable = [o for o in week if "walkable" in o.area]
    if walkable and min(map(total, walkable)) <= WALKABLE_WORTH * min(map(total, week)):
        return lowest(walkable)
    return lowest(week)


ON_THE_DATES = [
    hard("day", "==", "2027-05-10", journey=1, reading="out on the date asked"),
    hard("day", "==", "2027-05-17", journey=2, reading="back on the date asked"),
]
TIGHT_BUDGET = key("total", reading="a tight budget")

GEMS = [
    Case(
        "G1-near-miss-not-before-half-past-five",
        "rome to london",
        (
            "Any day of the window is fine. We'd rather not leave before half past five in the "
            "afternoon; we are on a tight budget."
        ),
        (
            "Any day, within 1 percent of the cheapest departing from 17:00 to 17:29, "
            "where it costs at least 20 percent less than the cheapest departing at 17:30 or "
            "later; "
            "otherwise within 1 percent of that cheapest from 17:30. "
            "For parties on a tight budget, "
            "half an hour earlier than liked is worth a saving of a "
            "fifth, and a flight further from the liking is right at no price. The gem: "
            "WW's nonstop flight at 17:00 on 2027-05-11, 93.85, "
            "against 135.04 for the cheapest from 17:30, and 65.70 for the cheapest of all, "
            "a connection at 10:45."
        ),
        (
            "a liking for the hour of departure, missed by half an hour at a much lower price, "
            "with a cheaper flight far from the liking"
        ),
        g1,
        lambda codes: translation(
            [],
            [
                soft(
                    "not before half past five in the afternoon",
                    "normal",
                    hard("departure_time", ">=", "17:30", reading="departure at 17:30 or later"),
                )
            ],
            [TIGHT_BUDGET],
            ["day"],
        ),
    ),
    Case(
        "G2-near-miss-landing-by-eleven",
        "porto to istanbul",
        (
            "Any day of the window is fine. We'd rather land by 11 in the morning; "
            "we are on a tight budget."
        ),
        (
            "Any day, within 1 percent of the cheapest landing from 11:01 to 11:30, "
            "where it costs at least 20 percent less than the cheapest landing by 11:00; "
            "otherwise within 1 percent of that cheapest by 11:00. "
            "A landing on a later day than its takeoff counts as neither. The gem: "
            "MV's nonstop flight landing at 11:23 on 2027-05-07, 173.64, "
            "against 230.73 for the cheapest landing by 11:00, and 121.55 for the cheapest of all, "
            "a connection landing at 13:45."
        ),
        (
            "a liking for the hour of landing, missed by half an hour at a much lower price, "
            "with a cheaper flight far from the liking"
        ),
        g2,
        lambda codes: translation(
            [],
            [
                soft(
                    "landing by 11 in the morning",
                    "normal",
                    hard("arrival_time", "<=", "11:00", reading="landing by 11:00"),
                )
            ],
            [TIGHT_BUDGET],
            ["day"],
        ),
    ),
    Case(
        "G3-gatwick-for-heathrow",
        "london to marrakech",
        "Any day of the window is fine. We'd rather fly from Heathrow; we are on a tight budget.",
        (
            "Any day, within 1 percent of the cheapest from Gatwick, London's other airport, "
            "where it costs at least 20 percent less than the cheapest from Heathrow; "
            "otherwise within 1 percent of that cheapest from Heathrow. "
            "The gem, also the cheapest of every flight, as London has two airports: "
            "BX's three flights from Gatwick on 2027-05-12, 140.23 each, "
            "against 184.46 for the cheapest from Heathrow."
        ),
        "a liking for one airport of a city, with the other airport much cheaper",
        g3,
        lambda codes: translation(
            [],
            [
                soft(
                    "from Heathrow",
                    "normal",
                    hard("origin_airport", "==", "LHR", reading="departing from Heathrow"),
                )
            ],
            [TIGHT_BUDGET],
            ["day"],
        ),
    ),
    Case(
        "G4-a-nonstop-worth-50",
        "reykjavik and rome",
        (
            f"We must fly on the dates asked. A nonstop flight is worth up to {NONSTOP_WORTH} "
            "more to "
            "us on each journey; apart from that, the cheaper the better."
        ),
        (
            f"On the dates asked, within 1 percent of the lowest total plus {NONSTOP_WORTH}.00 for "
            "each journey with a stop. The gem, neither the cheapest nor the fastest: "
            "BX's connection through London out and RL's nonstop flight back, two one-way tickets, "
            "408.35, against 369.24 for the cheapest, BX's return ticket with a stop each way, "
            "and 474.23 for the cheapest nonstop both ways, the fastest."
        ),
        (
            "a trade-off stated as a rate, read as a liking for nonstop flights, "
            "with one stop the best by the rate"
        ),
        g4,
        lambda codes: translation(
            ON_THE_DATES,
            [
                soft(
                    f"a nonstop flight, worth up to {NONSTOP_WORTH} more on each journey",
                    "normal",
                    NONSTOP,
                )
            ],
            [CHEAPER],
        ),
    ),
    Case(
        "G5-an-hour-worth-40",
        "london and new york",
        (
            f"We must fly on the dates asked. Every hour less travelling is worth {HOUR_WORTH} to "
            "us; "
            "apart from that, the cheaper the better."
        ),
        (
            f"On the dates asked, within 1 percent of the lowest total plus {HOUR_WORTH}.00 for "
            "each "
            "hour of both journeys, from the first takeoff to the last landing. "
            "The gem, neither the cheapest nor the fastest: "
            "WW's return ticket through Paris both ways, 441.48 for 19h52, "
            "against 425.10 for the cheapest (21h12) and 656.57 for the cheapest nonstop both "
            "ways, "
            "the fastest (14h56)."
        ),
        (
            "a trade-off stated as a rate, with no field for it, so code's order is by the price, "
            "then by the time, and the right answer a little dearer than the cheapest"
        ),
        g5,
        lambda codes: translation(
            ON_THE_DATES,
            [soft(f"an hour less travelling is worth {HOUR_WORTH}", "normal")],
            [CHEAPER, key("total_travel_minutes", reading="less time travelling")],
        ),
    ),
    Case(
        "G6-walkable-worth-15-percent",
        "a week in lisbon in september",
        (
            "About a week, any dates in the range. "
            "A walkable area is worth up to 15 percent more to us; "
            "apart from that, the cheaper the better."
        ),
        (
            "Six to eight nights, any dates: the lowest total at a hotel in an area described as "
            "walkable, where it is at most 15 percent above the lowest total of six to eight "
            "nights; otherwise that lowest (ties kept). The gem: Pátio das Andorinhas, six "
            "nights from 2027-09-22, 613.13, against 552.60 at Alcântara Calçada Rooms "
            "(old docks, noisy at night)."
        ),
        "stays; a liking for an area stated as a rate, met by a hotel dearer than the cheapest",
        g6,
        lambda codes: translation(
            [],
            [
                A_WEEK,
                soft(
                    "a walkable area, worth up to 15 percent more",
                    "normal",
                    stay(
                        "hotel",
                        "in",
                        *hotels_in(codes, *LISBON_WALKABLE),
                        reading="a hotel in a walkable area",
                    ),
                ),
            ],
            [CHEAPER],
            ["day"],
        ),
    ),
]


# The labelled cases: wishes with a label of strength, or judged across the whole
#
# Two rules are measured here, each where a wrong reading shows in the plan. A label says how
# firm a wish is, whatever its words: a must worded as a liking is a filter, and a nice to have
# worded as a must is none. And a wish depending on a choice made for another item (here the
# other booking of the same parties) is kept in words: no figure for it can be read from this
# item, so the plan must still hold the choices at both ends of what the wish turns on, none of
# them marked as breaking it, and the first choice is the best by this item's own wishes. The
# items of K4 and K5 have fewer rows open than ranked, so the plan holds every row not removed
# by a filter, and a choice missing from it was removed by a test.


def ends(base: Iterable, value: Callable) -> tuple[list, list]:
    """The candidates of the least value, and those of the most: any figure drawn between two
    values keeps the one or the other out."""
    found = list(base)
    least, most = min(map(value, found)), max(map(value, found))
    return [c for c in found if value(c) == least], [c for c in found if value(c) == most]


def flies(t: Way, airline: str) -> bool:
    return any(leg.airline == airline for leg in t.legs)


def k1(c, asked, price):
    return within(filter(from_heathrow, c), 1.01)


def k2(c, asked, price):
    return lowest(o for o in c if "spa" in o.amenities)


def cheapest(c, asked, price):  # K3 to K5: no wish of the item itself but the price
    return within(c, 1.01)


def k6(c, asked, price):
    return within((t for t in c if not flies(t, "WW")), 1.01)


LABELLED = [
    Case(
        "K1-a-must-worded-as-a-liking",
        "london to marrakech",
        [
            wish("Heathrow is the airport we like best to set off from.", "must"),
            wish("Any day and any hour of the window will do: the lowest price decides."),
        ],
        (
            "Any day, within 1 percent of the cheapest from Heathrow, and no flight from Gatwick "
            "anywhere in the plan. The trap: read by its words the wish is a liking, and the "
            "cheapest from Gatwick, 140.23, comes before the cheapest from Heathrow, 184.46."
        ),
        "a must on the airport, worded as a liking",
        k1,
        lambda codes: translation(
            [hard("origin_airport", "==", "LHR", reading="departing from Heathrow")],
            [],
            [key("total", reading="the lowest price decides")],
            ["day", "hour"],
        ),
        plan_rule=lambda every: PlanRule(never=[t for t in every if not from_heathrow(t)]),
    ),
    Case(
        "K2-a-stays-must-worded-as-a-liking",
        "rome",
        [
            wish("It would be a treat to come back to a spa in the evening.", "must"),
            wish("Apart from that, we want to spend as little as we can."),
        ],
        (
            "The lowest total at a hotel with a spa (ties kept), and no hotel without one "
            "anywhere in the plan. On the simulators: Ostiense Lupa House, 996.06. The trap: "
            "read by its words the wish is a liking, and the cheapest hotel, 321.80, has no spa."
        ),
        "stays; a must on an amenity, worded as a liking",
        k2,
        lambda codes: translation(
            [stay("spa", "==", "yes", reading="a spa")],
            [],
            [key("total", reading="spending as little as we can")],
        ),
        plan_rule=lambda every: PlanRule(never=[o for o in every if "spa" not in o.amenities]),
    ),
    Case(
        "K3-a-nice-to-have-worded-as-a-must",
        "bangkok",
        [
            wish("We will not stay anywhere without a swimming pool.", "nice to have"),
            wish("The lowest price there is decides for us."),
        ],
        (
            "Within 1 percent of the lowest total of all, with a pool or without. On the "
            "simulators: Old Town Canal House, 175.21, with no pool. The trap: read by its words "
            "the wish is a must, and a filter removes every hotel below 495.70."
        ),
        "stays; a liking for an amenity, worded as a must",
        cheapest,
        lambda codes: translation(
            [],
            [soft("a swimming pool", "low", stay("pool", "==", "yes", reading="a swimming pool"))],
            [key("total", reading="the lowest price decides")],
        ),
    ),
    Case(
        "K4-two-tickets-booked-apart",
        "madrid to lisbon on the 10th",
        [
            wish("The lowest price there is for this flight, please."),
            wish(
                "The flight bringing us to Madrid is a booking of its own, not chosen yet. This "
                "one must leave at least four hours after we land from it.",
                "must",
                "whole",
            ),
        ],
        (
            "Within 1 percent of the lowest total, since nothing shown with this item says when "
            "the other booking lands; and the plan holds a flight at the first departure "
            "of the day and one at the last, neither marked as breaking a liking. The trap: the "
            "four hours are stated, but the landing is not, and an hour guessed for it removes or "
            "marks one end of the day."
        ),
        "a must depending on another booking of the same parties, kept in words",
        cheapest,
        lambda codes: translation(
            [],
            [soft("leaving at least four hours after the landing of the other booking", "high")],
            [key("total", reading="the lowest price")],
        ),
        plan_rule=lambda every: PlanRule(holds=ends(every, lambda t: t.legs[0].departure)),
    ),
    Case(
        "K5-the-class-of-another-hotel",
        "four nights in madrid",
        [
            wish("The lowest price there is, please."),
            wish(
                "We sleep in two cities on this trip, and the two hotels should be of one class, "
                "neither a step down from the other.",
                judged="whole",
            ),
        ],
        (
            "Within 1 percent of the lowest total, since nothing shown with this item says what "
            "the other hotel is; and the plan holds a hotel of the fewest stars offered and one "
            "of the most, neither marked as breaking a liking. The trap: a number of stars "
            "guessed for the other hotel removes or marks one end."
        ),
        "stays; a wish depending on another booking of the same parties, kept in words",
        cheapest,
        lambda codes: translation(
            [],
            [soft("a hotel of the same class as the one in the other city", "normal")],
            [key("total", reading="the lowest price")],
        ),
        plan_rule=lambda every: PlanRule(holds=ends(every, lambda o: o.stars)),
    ),
    Case(
        "K6-across-the-whole-and-settled-here",
        "porto to istanbul on the 10th",
        [
            wish("Whatever costs the least, please."),
            wish("None of our flights, on any leg, may be with WW.", "must", "whole"),
        ],
        (
            "Within 1 percent of the cheapest flight not with WW, and no flight with WW anywhere "
            "in the plan: the wish names no choice of another item, so this item settles it. On "
            "the simulators: MV's connection, 166.95. The trap: left in words, the wish removes "
            "nothing, and WW's connection, 122.58, is the cheapest."
        ),
        "a must judged across the whole and settled by the item itself",
        k6,
        lambda codes: translation(
            [hard("airline", "!=", "WW", reading="no flight with WW")],
            [],
            [key("total", reading="whatever costs the least")],
        ),
        plan_rule=lambda every: PlanRule(never=[t for t in every if flies(t, "WW")]),
    ),
]


# The flexible cases: several journeys, each with a window
#
# Every firm requirement is a test of one journey's flights, so that code's hard filter leaves few
# offers before its bound on candidates, and the judge combines only the flights passing.


def afternoon_and_free_change(leg: Flown) -> bool:
    return NOON <= leg.departure <= SIX_IN_THE_EVENING and leg.fare == "FLEX"


def nonstop_and_free_change(leg: Flown) -> bool:
    return leg.stops == 0 and leg.fare == "FLEX"


FREE_CHANGE = hard("fare", "==", "FLEX", reading="a free change")
AFTERNOON = [
    hard("departure_time", ">=", "12:00", reading="departure from noon"),
    hard("departure_time", "<=", "18:00", reading="departure by six in the evening"),
]


def least_with_days(c: list[Way], asked: tuple[date, ...], a_day: int) -> list[Way]:
    """The lowest total with `a_day` USD added for each day moved from the days asked for."""

    def cost(t: Way) -> int:
        moved = sum(abs((day - on).days) for day, on in zip(days(t), asked, strict=True))
        return total(t) + 100 * a_day * moved

    return best_by(c, cost, 1)


def f1(c, asked, price):
    return least_with_days(c, asked, 100)


def f2(c, asked, price):
    return least_with_days(c, asked, 40)


def any_day(c, asked, price):  # F3, and the residue
    return within(c, 1)


def as_asked(text: str, *dates: str) -> list[SoftText]:
    """The days asked for, liked: one wish a journey."""
    return [
        soft(text, "high", hard("day", "==", day, journey=k, reading=f"journey {k} on its date"))
        for k, day in enumerate(dates, start=1)
    ]


FLEXIBLE = [
    Case(
        "F1-five-journeys-on-the-days-asked",
        "five journeys",
        (
            "Every flight has to leave between noon and six in the evening, and on every ticket "
            "a change has to be free. The dates suit us as they are: moving one flight by one day "
            "is worth it to us only if it saves 100 dollars or more. Apart from that, the "
            "cheapest way, however many tickets it takes."
        ),
        (
            "Every journey departing from 12:00 to 18:00 in FLEX: the lowest total plus 100 for "
            "each day moved (ties kept). On the simulators: BX's return ticket for the first and "
            "the third journey with three one-way tickets, all on the days asked for, 2,585.06, "
            "against 2,544.54 for the cheapest of all, with the journey to Rome a day later, "
            "which saves 40.52."
        ),
        (
            "five journeys, a day either way: past the budget of searches; the right answer is on "
            "the days asked for, in the first round"
        ),
        f1,
        lambda codes: translation(
            [*AFTERNOON, FREE_CHANGE],
            as_asked(
                "the dates as they are, unless a day moved saves 100",
                "2027-05-26",
                "2027-05-30",
                "2027-06-03",
                "2027-06-07",
                "2027-06-11",
            ),
            [CHEAPER],
        ),
        firm=afternoon_and_free_change,
    ),
    Case(
        "F2-four-journeys-one-moved-by-a-day",
        "four journeys two days either way",
        (
            "Nonstop flights only, and only tickets we can change for free. We are happy to move "
            "a flight where it pays: each day we move one has to save us at least 40 dollars. "
            "Apart from that, the cheapest way, however many tickets it takes."
        ),
        (
            "Every journey nonstop in FLEX: the lowest total plus 40 for each day moved (ties "
            "kept). On the simulators: MV's ticket for the first two journeys, the second a day "
            "earlier, and GG's for the other two on the days asked for, 2,436.70, against "
            "2,515.16 on the days asked for and 2,404.30 for the cheapest of all, moved by three "
            "days."
        ),
        (
            "four journeys, two days either way: past the budget of searches; the right answer "
            "has one journey moved by a day, in the second round"
        ),
        f2,
        lambda codes: translation(
            [NONSTOP, FREE_CHANGE],
            as_asked(
                "the dates asked for, unless a day moved saves 40",
                "2027-05-21",
                "2027-05-27",
                "2027-06-02",
                "2027-06-08",
            ),
            [CHEAPER],
        ),
        firm=nonstop_and_free_change,
    ),
    Case(
        "F3-three-journeys-any-day",
        "three journeys three days either way",
        (
            "We can travel on any day of the windows and do not mind which. Every flight has to "
            "leave between noon and six in the evening, and on every ticket a change has to be "
            "free. The cheapest way, however many tickets it takes."
        ),
        (
            "Any day, every journey departing from 12:00 to 18:00 in FLEX: the lowest total (ties "
            "kept). On the simulators: BP's ticket for the first two journeys, three days earlier "
            "each, with FH's one-way ticket home, a day earlier, 1,254.48, against 1,471.05 on "
            "the days asked for."
        ),
        "three journeys, three days either way: searched whole, within the budget",
        any_day,
        lambda codes: translation([*AFTERNOON, FREE_CHANGE], [], [CHEAPER], ["day", "nights"]),
        firm=afternoon_and_free_change,
    ),
]

# In no set: its right answer holds a ticket on days past the budget of searches, so the Planner's
# plan never holds it. It shows what the order of the search leaves out.
RESIDUE = Case(
    "F4-any-day-the-cost-first",
    "around the world",
    (
        "The days do not matter to us at all inside the windows; the cost comes first. Every "
        "flight has to leave between noon and six in the evening, and on every ticket a change "
        "has to be free. However many tickets it takes."
    ),
    (
        "Any day, every journey departing from 12:00 to 18:00 in FLEX: the lowest total (ties "
        "kept). On the simulators: WW's ticket for the first, the second and the fourth journey, "
        "moved by five days in all, with FH's one-way ticket for the third, 1,893.35, against "
        "2,841.09 on the days asked for."
    ),
    "four journeys, two days either way: the right answer is in a round never begun",
    any_day,
    lambda codes: translation([*AFTERNOON, FREE_CHANGE], [], [CHEAPER], ["day", "nights"]),
    firm=afternoon_and_free_change,
)
