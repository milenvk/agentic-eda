"""The airlines' schedules and fares, generated from the world for any date.

Nothing is stored: a search rolls dice seeded by the airline, the route, and the date, so
the same search finds the same flights at the same prices on every run. All times are UTC,
the world's one clock.

A route's kind is decided by its length. A long-haul route is flown by five or more
full-service airlines: the airlines with a hub at either end fly it nonstop (eastbound
overnight, westbound by day), and the others connect through a hub of their own. A
continental route is flown at civilised hours by the full-service airlines with a hub at
either end and by one or two more, each of these also selling a connection through its hub,
and at the worse hours by low-cost airlines: early departures and late landings, with at
most one mid-day flight each.

Each airline has its own price level on each day, so the cheapest airline changes from day
to day, and a flight departing early or late costs less than the same airline's mid-day
flight. A return, one airline's flights in one fare for every journey, is priced by the
airline: a full-service airline sells it below the sum of its one-way prices, lowest with a
Saturday night away, and a low-cost airline at exactly that sum. Now and then a full-service
airline puts a route on sale for one-way offers alone, and its two one-way offers then cost
less than its return.
"""

from datetime import UTC, date, datetime, timedelta
from itertools import pairwise, product
from typing import NamedTuple

from supplier_world import world
from supplier_world.world import Airline, City

from .wire import Endpoint, FareRule, FlightOffer, Itinerary, Price, Segment

LONG_HAUL_KM = 4_500  # a route of this length or more is long-haul, a shorter one continental

# Who flies a route
LONG_HAUL_FEWEST, LONG_HAUL_MOST = 5, 6  # airlines on a long-haul route, where the world has them
# A connection's distance over the direct one, at most, unless needed for the fewest airlines
FAIR_DETOUR = 1.6
CONTINENTAL_CONNECTING = (1, 2)  # full-service airlines off the route, flying it and connecting too
CONTINENTAL_LOW_COST = 3  # the most low-cost airlines on a continental route
CONNECTING_ONLY = 3  # airlines on a continental route with no nonstop, each connecting

# When: departures (or a late flight's landing) as minutes after midnight, moved on each day
# by one of SHIFTS
SHIFTS = (-15, 0, 15)
OVERNIGHT = (1110, 1185, 1260, 1335, 1395)  # 18:30 to 23:15, a long-haul eastbound nonstop
BY_DAY = (510, 600, 690, 780, 855, 930)  # 08:30 to 15:30, a long-haul westbound nonstop
EVENING_CONNECTION = (1020, 1110, 1200, 1290)  # 17:00 to 21:30, eastbound through a hub
MORNING_CONNECTION = (435, 510, 600, 705)  # 07:15 to 11:45, westbound through a hub
CIVILISED = (450, 525, 615, 720, 810, 915, 1020, 1110, 1185)  # 07:30 to 19:45, full-service
CONTINENTAL_CONNECTION = (480, 570, 660)  # 08:00 to 11:00
EARLY = (360, 375, 390)  # 06:00 to 06:30, so a departure falls between 05:45 and 06:45
LATE_LANDING = (1395, 1410)  # 23:15 and 23:30, so a landing falls after 23:00
MIDDAY = (690, 735, 780, 870)  # 11:30 to 14:30
LAYOVERS = (50, 55, 75, 90, 110, 135, 160)  # minutes at the hub: two tight, the rest longer
SHORTEST_LAYOVER = min(LAYOVERS)

# How long
CRUISE_KMH = 800
TAXI_MINUTES = 30
WIND = 0.07  # the jet stream shortens an eastbound flight and lengthens a westbound one

# What it costs
BASE_FARE, FARE_PER_KM = 50, 0.09  # an adult's BASIC fare, before the airline's level
CHILD_FARE, INFANT_FARE = 0.75, 0.1  # of an adult's fare; the infant is held and has no seat
ONE_STOP_DISCOUNT = 0.7  # a stop is the cheaper way to fly
LEVEL = (0.80, 1.20)  # an airline's price level on a day, drawn between these
EARLY_BEFORE, EARLY_FACTOR = 420, 0.85  # a departure before 07:00
LATE_AFTER, LATE_FACTOR = 1230, 0.92  # a departure after 20:30
# A full-service return's price over its one-way prices: on weekdays, and with a Saturday night
RETURN_FACTORS = {
    "continental": (0.88, 0.80),
    "long-haul": (0.70, 0.62),
}
SALE_FACTORS = {"continental": 0.65, "long-haul": 0.55}  # a one-way price on sale
# A sale's period, its run of days, and its chance in a period, for one airline on one route
SALE_PERIOD_DAYS, SALE_DAYS, SALE_CHANCE = 28, 10, 0.12
OFFER_MINUTES = 30

# Per branded fare: its markup, then what a change and a refund are charged.
BRANDED_FARES = {
    "BASIC": (
        1.0,
        [
            FareRule(category="EXCHANGE", max_penalty_amount=150),
            FareRule(category="REFUND", not_applicable=True),
        ],
    ),
    "FLEX": (
        1.35,
        [
            FareRule(category="EXCHANGE", max_penalty_amount=0),
            FareRule(category="REFUND", max_penalty_amount=100),
        ],
    ),
}


class Place(NamedTuple):
    """Where a journey starts or ends: a city, and the airports of it the traveller accepts."""

    city: City
    airports: list[str]  # every airport of the city, or the one that was asked for


class Party(NamedTuple):
    """Adults are 12 or older, children have a seat, and infants are held by an adult."""

    adults: int
    children: int
    infants: int

    @property
    def code(self) -> str:
        return f"{self.adults}ADT{self.children}CHD{self.infants}INF"  # the passenger type codes

    @property
    def fares(self) -> float:
        """How many adult fares the party pays."""
        return self.adults + CHILD_FARE * self.children + INFANT_FARE * self.infants


class Service(NamedTuple):
    """One of an airline's daily journeys on a route, as its timetable says."""

    airline: Airline
    slot: int  # its place among the airline's journeys on the route, in its flight numbers
    departs: int  # minutes after midnight, before the day's shift
    hub: City | None  # where it connects, or None for a nonstop
    layover: int  # minutes at the hub


class Flight(NamedTuple):
    """One airline's journey on one day: one flight, or two with a connection."""

    airline: Airline
    segments: list[Segment]
    adult_fare: float  # an adult's published BASIC fare
    sale: float  # the one-way sale's factor on the day, 1 when there is none

    @property
    def flown(self) -> str:
        return "+".join(segment.carrier_code + segment.number for segment in self.segments)

    @property
    def named(self) -> str:
        """The flight in an offer's id: its numbers, its route, and its day, such as
        GG981-BKKSFO-20270510. An airline numbers its flights per route, so one number may fly
        several routes, and the route keeps their offers apart."""
        first, last = self.segments[0], self.segments[-1]
        return f"{self.flown}-{first.departure.iata_code}{last.arrival.iata_code}-{first.departure.at:%Y%m%d}"


def search(origin: Place, destination: Place, on: date, party: Party, non_stop: bool) -> list[FlightOffer]:  # fmt: skip
    """The day's one-way offers: every airline's flights on the route, under each branded fare."""
    expires_at = datetime.now(UTC) + timedelta(minutes=OFFER_MINUTES)
    return [
        FlightOffer(
            id=f"{flight.named}-{brand}-{party.code}",
            itineraries=[Itinerary(segments=flight.segments)],
            price=Price(currency=world.CURRENCY, total=_price(flight, brand, party, flight.sale)),
            branded_fare=brand,
            fare_rules=rules,
            expires_at=expires_at,
        )
        for flight in flights_on(origin, destination, on, non_stop)
        for brand, (_, rules) in BRANDED_FARES.items()
    ]


def search_journeys(journeys: list[tuple[Place, Place, date]], party: Party, non_stop: bool) -> list[FlightOffer]:  # fmt: skip
    """One journey's one-way offers, or several journeys' return offers.

    A return offer is one airline's flights in one fare for every journey, each journey
    departing after the one before it lands, at one price set by the airline.
    """
    if len(journeys) == 1:
        return search(*journeys[0], party, non_stop)
    expires_at = datetime.now(UTC) + timedelta(minutes=OFFER_MINUTES)
    per_journey = [flights_on(origin, destination, on, non_stop) for origin, destination, on in journeys]  # fmt: skip
    long_haul = any(_long_haul(origin.city, destination.city) for origin, destination, _ in journeys)  # fmt: skip
    flying_all = set.intersection(*({f.airline.code for f in found} for found in per_journey))
    offers = []
    for code in sorted(flying_all):
        own = [[f for f in found if f.airline.code == code] for found in per_journey]
        for chosen in product(*own):
            if any(later.segments[0].departure.at <= earlier.segments[-1].arrival.at for earlier, later in pairwise(chosen)):  # fmt: skip
                continue
            flown = "_".join(f.named for f in chosen)
            for brand, (_, rules) in BRANDED_FARES.items():
                offers.append(
                    FlightOffer(
                        id=f"{flown}-{brand}-{party.code}",
                        itineraries=[Itinerary(segments=f.segments) for f in chosen],
                        price=Price(currency=world.CURRENCY, total=_return(chosen, brand, party, long_haul)),  # fmt: skip
                        branded_fare=brand,
                        fare_rules=rules,
                        expires_at=expires_at,
                    )
                )
    return offers


def on_sale(airline: Airline, a: City, b: City, on: date) -> bool:
    """Whether the airline sells its one-way offers on the route, either way, at a sale price.

    The days are cut into periods; in some of them a full-service airline puts the route on
    sale for a run of days, the same in both directions.
    """
    match airline.kind:
        case "low-cost":
            return False
        case "full-service":
            pass
        case kind:
            raise ValueError(f"an airline of an unknown kind: {kind}")
    period, day = divmod(on.toordinal(), SALE_PERIOD_DAYS)
    roll = world.dice("sale", airline.code, *sorted((a.code, b.code)), period)
    if roll.random() >= SALE_CHANCE:
        return False
    first = roll.randrange(SALE_PERIOD_DAYS - SALE_DAYS + 1)
    return first <= day < first + SALE_DAYS


def flights_on(origin: Place, destination: Place, on: date, non_stop: bool) -> list[Flight]:
    """Every airline's journeys on the route on the day, from the airports accepted."""
    a, b = origin.city, destination.city
    adult_fare = BASE_FARE + FARE_PER_KM * world.distance_km(a, b)
    sale = SALE_FACTORS["long-haul" if _long_haul(a, b) else "continental"]
    found = []
    for service in timetable(a, b):
        if non_stop and service.hub is not None:
            continue
        flight = _flight(service, a, b, on)
        if flight[0].departure.iata_code not in origin.airports:
            continue
        if flight[-1].arrival.iata_code not in destination.airports:
            continue
        level = world.dice("level", service.airline.code, a.code, b.code, on).uniform(*LEVEL)
        fare = adult_fare * level * _hour_factor(flight[0].departure.at)
        if service.hub is not None:
            fare *= ONE_STOP_DISCOUNT
        found.append(Flight(service.airline, flight, fare, sale if on_sale(service.airline, a, b, on) else 1.0))  # fmt: skip
    return sorted(found, key=lambda f: (f.segments[0].departure.at, f.airline.code, f.flown))


def timetable(a: City, b: City) -> list[Service]:
    """The route's daily journeys, the same on every day but for a small shift."""
    if a.code == b.code:
        return []
    roll = world.dice("timetable", a.code, b.code)
    return _long_haul_timetable(roll, a, b) if _long_haul(a, b) else _continental_timetable(roll, a, b)  # fmt: skip


def _long_haul_timetable(roll, a: City, b: City) -> list[Service]:
    full_service = [x for x in world.AIRLINES.values() if x.kind == "full-service"]
    at_ends = [x for x in full_service if x.hub in (a.code, b.code)]
    nonstop = at_ends if world.nonstop(a, b) else []
    detours = _through_hubs(a, b, [x for x in full_service if x not in at_ends])
    fair = sum(1 for detour, _ in detours if detour <= FAIR_DETOUR)
    taken = max(fair, LONG_HAUL_FEWEST - len(nonstop))
    connecting = [x for _, x in detours[: min(taken, LONG_HAUL_MOST - len(nonstop))]]
    east = _eastbound(a, b)
    services = []
    for airline in nonstop:
        times = roll.sample(OVERNIGHT if east else BY_DAY, roll.choice((1, 2, 3)))
        services += [Service(airline, slot, t, None, 0) for slot, t in enumerate(sorted(times), 1)]
    for airline in connecting:
        times = roll.sample(EVENING_CONNECTION if east else MORNING_CONNECTION, roll.choice((1, 2, 2)))  # fmt: skip
        hub = world.CITIES[airline.hub]
        services += [Service(airline, slot, t, hub, roll.choice(LAYOVERS)) for slot, t in enumerate(sorted(times), 1)]  # fmt: skip
    return services


def _continental_timetable(roll, a: City, b: City) -> list[Service]:
    continents = {a.continent, b.continent}
    full_service = [x for x in world.AIRLINES.values() if x.kind == "full-service" and x.continent in continents]  # fmt: skip
    if not world.nonstop(a, b):
        # No airline flies it nonstop, so full-service airlines connect through their hubs.
        everyone = [x for x in world.AIRLINES.values() if x.kind == "full-service"]
        services = []
        for _, airline in _through_hubs(a, b, everyone)[:CONNECTING_ONLY]:
            times = roll.sample(CONTINENTAL_CONNECTION, roll.choice((1, 2)))
            hub = world.CITIES[airline.hub]
            services += [Service(airline, slot, t, hub, roll.choice(LAYOVERS)) for slot, t in enumerate(sorted(times), 1)]  # fmt: skip
        return services
    at_ends = [x for x in full_service if x.hub in (a.code, b.code)]
    detours = _through_hubs(a, b, [x for x in full_service if x not in at_ends])
    off_route = [x for detour, x in detours if detour <= FAIR_DETOUR]
    also_connecting = off_route[: roll.choice(CONTINENTAL_CONNECTING)]
    services = []
    for airline in at_ends + also_connecting:
        times = sorted(roll.sample(CIVILISED, roll.choice((2, 3))))
        services += [Service(airline, slot, t, None, 0) for slot, t in enumerate(times, 1)]
        if airline in also_connecting:
            hub = world.CITIES[airline.hub]
            services.append(Service(airline, len(times) + 1, roll.choice(CONTINENTAL_CONNECTION), hub, roll.choice(LAYOVERS)))  # fmt: skip
    low_cost = [x for x in world.AIRLINES.values() if x.kind == "low-cost" and x.continent in continents]  # fmt: skip
    for airline in roll.sample(low_cost, min(CONTINENTAL_LOW_COST, len(low_cost))):
        late = roll.choice(LATE_LANDING) - _minutes(a, b)
        times = [roll.choice(EARLY), late] + ([roll.choice(MIDDAY)] if roll.random() < 0.5 else [])
        services += [Service(airline, slot, t, None, 0) for slot, t in enumerate(times, 1)]
    return services


def _through_hubs(a: City, b: City, airlines: list[Airline]) -> list[tuple[float, Airline]]:
    """The airlines able to connect a to b through their hub, the shortest detour first."""
    direct = world.distance_km(a, b)
    found = []
    for airline in airlines:
        hub = world.CITIES[airline.hub]
        if hub.code not in (a.code, b.code) and world.nonstop(a, hub) and world.nonstop(hub, b):
            detour = (world.distance_km(a, hub) + world.distance_km(hub, b)) / direct
            found.append((detour, airline))
    return sorted(found, key=lambda found: (found[0], found[1].code))


def _flight(service: Service, a: City, b: City, on: date) -> list[Segment]:
    """The service's segments on the day."""
    airline = service.airline
    shift = world.dice("shift", airline.code, a.code, b.code, service.slot, on).choice(SHIFTS)
    departs = datetime(on.year, on.month, on.day, tzinfo=UTC) + timedelta(minutes=service.departs + shift)  # fmt: skip
    pick = world.dice("airports", airline.code, a.code, b.code, service.slot)
    start, end = pick.choice(a.airports), pick.choice(b.airports)
    if service.hub is None:
        route = world.dice("route", airline.code, a.code, b.code).randint(10, 99)
        number = f"{route}{service.slot}"
        return [_segment(airline, number, start, end, departs, _minutes(a, b))]
    hub, transfer = service.hub, service.hub.airports[0]  # a connection never changes airports
    first = _segment(airline, _leg_number(airline, a, hub, b, service.slot), start, transfer, departs, _minutes(a, hub))  # fmt: skip
    onward_departs = first.arrival.at + timedelta(minutes=service.layover)
    onward = _segment(airline, _leg_number(airline, hub, b, a, service.slot), transfer, end, onward_departs, _minutes(hub, b))  # fmt: skip
    return [first, onward]


def _leg_number(airline: Airline, x: City, y: City, other_end: City, slot: int) -> str:
    """A connecting leg's flight number, four digits, kept from day to day."""
    leg = world.dice("leg", airline.code, x.code, y.code, other_end.code).randint(100, 999)
    return f"{leg}{slot}"


def _segment(airline: Airline, number: str, start: str, end: str, departs: datetime, minutes: int) -> Segment:  # fmt: skip
    return Segment(
        departure=Endpoint(iata_code=start, at=departs),
        arrival=Endpoint(iata_code=end, at=departs + timedelta(minutes=minutes)),
        carrier_code=airline.code,
        number=number,
    )


def _minutes(a: City, b: City) -> int:
    wind = 1 - WIND if _eastbound(a, b) else 1 + WIND
    return round(TAXI_MINUTES + world.distance_km(a, b) / CRUISE_KMH * 60 * wind)


def _eastbound(a: City, b: City) -> bool:
    """Whether the shorter way round from a to b heads east."""
    return (b.longitude - a.longitude + 540) % 360 - 180 > 0


def _long_haul(a: City, b: City) -> bool:
    return world.distance_km(a, b) >= LONG_HAUL_KM


def _hour_factor(departs: datetime) -> float:
    minute = departs.hour * 60 + departs.minute
    if minute < EARLY_BEFORE:
        return EARLY_FACTOR
    return LATE_FACTOR if minute > LATE_AFTER else 1.0


def _price(flight: Flight, brand: str, party: Party, sale: float = 1.0) -> float:
    markup, _ = BRANDED_FARES[brand]
    return round(flight.adult_fare * sale * markup * party.fares, 2)


def _return(chosen: tuple[Flight, ...], brand: str, party: Party, long_haul: bool) -> float:
    """A return's one price: from the published one-way prices, never from a sale's."""
    published = sum(_price(flight, brand, party) for flight in chosen)
    match chosen[0].airline.kind:
        case "low-cost":
            return round(published, 2)
        case "full-service":
            weekday, saturday = RETURN_FACTORS["long-haul" if long_haul else "continental"]
            return round(published * (saturday if _saturday_night(chosen) else weekday), 2)
        case kind:
            raise ValueError(f"an airline of an unknown kind: {kind}")


def _saturday_night(chosen: tuple[Flight, ...]) -> bool:
    """Whether a Saturday night falls between the first journey's day and the last's."""
    first = chosen[0].segments[0].departure.at.date()
    last = chosen[-1].segments[0].departure.at.date()
    return any((first + timedelta(days=n)).weekday() == 5 for n in range((last - first).days))
