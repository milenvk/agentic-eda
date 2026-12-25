"""Builders shared by the Booking agent's tests: requirements, and plans of alternatives with
their fares. March 2027 throughout: d(10) is 10 March."""

from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from travel_agency.events.booking import (
    Budget,
    Everything,
    Items,
    Kinds,
    Participation,
    Party,
    TripItem,
    TripRequirements,
)
from travel_agency.events.planning import (
    Alternative,
    FareTicket,
    Flights,
    FlightSegment,
    FlightsFare,
    FlightsWanted,
    JourneyFlights,
    Money,
    OriginDestination,
    PriceLimit,
    Stay,
    StayFare,
    StayWanted,
)

ANNA, DAVID, BEA, CARL = 1, 2, 3, 4


def d(day: int) -> date:
    return date(2027, 3, 1) + timedelta(days=day - 1)


def P(party: int, f: int | None = None, t: int | None = None) -> Participation:
    """A party's part in an item, with its own first night and end of last night."""
    return Participation(party=party, from_date=d(f) if f else None, to_date=d(t) if t else None)


def J(day: int, before: int = 0, after: int = 0) -> OriginDestination:
    """A journey departing on a day of March, with a window of days each way."""
    return OriginDestination(
        origin="NYC",
        destination="LIS",
        departure_date=d(day),
        days_before=before,
        days_after=after,
    )


def flights(item: int, parties: Sequence[Participation], *journeys: OriginDestination) -> TripItem:
    return TripItem(
        item=item,
        wanted=FlightsWanted(kind="flights", journeys=list(journeys)),
        parties=list(parties),
    )


def stay(
    item: int,
    parties: Sequence[Participation],
    check_in: int,
    check_out: int,
    rooms: int | None = None,
    **ranges: int,
) -> TripItem:
    """A stay in Lisbon; `ranges` names its own range fields by day of March."""
    wanted = StayWanted(
        kind="stay",
        city="LIS",
        check_in=d(check_in),
        check_out=d(check_out),
        rooms=rooms,
        **{name: d(day) for name, day in ranges.items()},
    )
    return TripItem(item=item, wanted=wanted, parties=list(parties))


def trip(*items: TripItem, budgets: Sequence[Budget] = ()) -> TripRequirements:
    numbers = sorted({part.party for item in items for part in item.parties})
    return TripRequirements(
        parties=[Party(party=n, name=f"Party {n}", adults=1, children=[]) for n in numbers],
        items=list(items),
        budgets=list(budgets),
    )


def usd(amount) -> Money:
    return Money(amount=Decimal(str(amount)), currency="USD")


def limit(amount, firm: bool = True) -> PriceLimit:
    return PriceLimit(amount=usd(amount), firm=firm)


def budget(covers: str | Sequence[int] = "everything", *, at_most=None, at_least=None) -> Budget:
    """A budget on everything, on a kind ("flights", "stay", "flights and stay"), or on items;
    each end a `limit`."""
    if not isinstance(covers, str):
        on = Items(kind="items", items=list(covers))
    elif covers == "everything":
        on = Everything(kind="everything")
    else:
        on = Kinds(kind="kinds", kinds=covers.split(" and "))
    return Budget(covers=on, at_most=at_most, at_least=at_least)


def fare_of_flights(journeys: int, total, best_value: bool = False) -> FlightsFare:
    ticket = FareTicket(
        journeys=list(range(1, journeys + 1)), fare_conditions="no refund", offer=None
    )
    return FlightsFare(
        kind="flights",
        tickets=[ticket],
        total=usd(total),
        bases=["best value"] if best_value else [],
        breaks=[],
    )


def fare_of_stay(total, best_value: bool = False) -> StayFare:
    return StayFare(
        kind="stay",
        room="double",
        rate_plan="FLEXIBLE",
        cancellation="free until the day before",
        offer=None,
        backup=None,
        total=usd(total),
        bases=["best value"] if best_value else [],
        breaks=[],
    )


def flown(
    days: Sequence[date], fares: Sequence, minutes: Sequence[int] | None = None, best: int = -1
) -> Alternative:
    """An alternative of flights departing at 08:00 UTC on each day, one fare a total; the fare
    at place `best` holds the basis best value."""
    minutes = minutes or [60] * len(days)
    journeys = []
    for n, (day, length) in enumerate(zip(days, minutes, strict=True), 1):
        departs = datetime.combine(day, time(8), UTC)
        segment = FlightSegment(
            carrier="WW",
            number=str(400 + n),
            origin="JFK",
            destination="LIS",
            departs=departs,
            arrives=departs + timedelta(minutes=length),
        )
        journeys.append(JourneyFlights(journey=n, segments=[segment]))
    return Alternative(
        label="flights",
        rationale="planned",
        offered=Flights(kind="flights", journeys=journeys),
        breaks=[],
        fares=[fare_of_flights(len(days), total, n == best) for n, total in enumerate(fares)],
    )


def stayed(check_in: date, check_out: date, fares: Sequence, best: int = -1) -> Alternative:
    """An alternative of a hotel in Lisbon on its dates, one fare a total."""
    offered = Stay(
        kind="stay",
        city="LIS",
        hotel="Hotel Alfama",
        stars=4,
        area="Alfama",
        amenities=[],
        rooms=1,
        check_in=check_in,
        check_out=check_out,
    )
    return Alternative(
        label="stay",
        rationale="planned",
        offered=offered,
        breaks=[],
        fares=[fare_of_stay(total, n == best) for n, total in enumerate(fares)],
    )


def breaking(alternative: Alternative, *likings: str, fare: int | None = None) -> Alternative:
    """The alternative with the likings given broken by every fare of it, or by the fare at the
    place named alone."""
    if fare is None:
        return alternative.model_copy(update={"breaks": list(likings)})
    fares = list(alternative.fares)
    fares[fare] = fares[fare].model_copy(update={"breaks": list(likings)})
    return alternative.model_copy(update={"fares": fares})


def fl(*days: int) -> tuple[date, ...]:
    """The days of a choice of flights: each journey's departure day."""
    return tuple(d(day) for day in days)


def st(check_in: int, check_out: int) -> tuple[date, date]:
    """The days of a choice of a stay."""
    return (d(check_in), d(check_out))
