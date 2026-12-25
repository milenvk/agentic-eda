"""Stored documents for TripsView's tests, written as the Booking agent stores them: a Trip as
JSON, with the fields never read by TripsView (the words said, the count of wishes read, the
item records, the rejected options), and a plan as JSON. They are written here by hand from
the contract's classes, since TripsView imports no class of the Booking agent; the suite
`tests-trips-view-on-booking` of Chapter 4 reads documents written by the Booking agent's own
code.

The trips are in March 2027 (`d(10)` is 10 March), and TripsView's clock in the tests is
`NOW`, on 1 February 2027.
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from travel_agency.events.booking import (
    Budget,
    BrokenLimit,
    Everything,
    GivenUp,
    Items,
    Kinds,
    NamedParty,
    Participation,
    Party,
    Pick,
    Suggestion,
    TripItem,
    TripItinerary,
    TripRequirements,
    WholeTrip,
    Wish,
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
    Offer,
    OriginDestination,
    PriceLimit,
    Stay,
    StayFare,
    StayWanted,
)

NOW = datetime(2027, 2, 1, 12, 0, tzinfo=UTC)  # TripsView's clock in the tests
STATED = datetime(2027, 2, 1, 9, 30, tzinfo=UTC)  # the time of every request stated
ANNA, DAVID, BEA = 1, 2, 3
NAMES = {ANNA: "Anna", DAVID: "David", BEA: "Bea"}


def d(day: int) -> date:
    return date(2027, 3, 1) + timedelta(days=day - 1)


def usd(amount) -> Money:
    return Money(amount=Decimal(str(amount)), currency="USD")


def limit(amount, firm: bool = True) -> PriceLimit:
    return PriceLimit(amount=usd(amount), firm=firm)


def party(number: int, adults: int = 1) -> Party:
    return Party(party=number, name=NAMES[number], adults=adults, children=[])


def flights(item: int, parties: Sequence[int], out: int, back: int) -> TripItem:
    """Flights from New York to Lisbon on a day of March, and back on another."""
    journeys = [
        OriginDestination(origin="NYC", destination="LIS", departure_date=d(out)),
        OriginDestination(origin="LIS", destination="NYC", departure_date=d(back)),
    ]
    return TripItem(
        item=item,
        wanted=FlightsWanted(kind="flights", journeys=journeys),
        parties=[Participation(party=n) for n in parties],
    )


def stay(item: int, parties: Sequence[int], check_in: int, check_out: int) -> TripItem:
    """A stay in Lisbon, from a day of March to another."""
    wanted = StayWanted(kind="stay", city="LIS", check_in=d(check_in), check_out=d(check_out))
    return TripItem(item=item, wanted=wanted, parties=[Participation(party=n) for n in parties])


def everything(at_most=None, at_least=None) -> Budget:
    return Budget(covers=Everything(kind="everything"), at_most=at_most, at_least=at_least)


def on_kinds(*kinds: str, at_most=None, at_least=None) -> Budget:
    return Budget(covers=Kinds(kind="kinds", kinds=list(kinds)), at_most=at_most, at_least=at_least)


def on_items(*items: int, at_most=None, at_least=None) -> Budget:
    return Budget(covers=Items(kind="items", items=list(items)), at_most=at_most, at_least=at_least)


def requirements(
    parties: Sequence[Party], items: Sequence[TripItem], budgets: Sequence[Budget] = ()
) -> TripRequirements:
    return TripRequirements(parties=list(parties), items=list(items), budgets=list(budgets))


def wish(
    id: str,
    words: str,
    asked_by: Sequence[int],
    items: Sequence[int] | None = None,
    strength: str = "important",
) -> Wish:
    """A wish as Booking reads it: on the items given, or judged across the trip without them."""
    applies_to = WholeTrip(kind="trip") if items is None else Items(kind="items", items=list(items))
    return Wish(
        id=id, words=words, asked_by=list(asked_by), applies_to=applies_to, strength=strength
    )


def revision(
    number: int,
    stated: TripRequirements,
    wishes: Sequence[Wish] = (),
    said: Sequence[str] = (),
    reason: str | None = None,
) -> dict:
    """A requirements revision as Booking stores it, with its words said and no option
    rejected."""
    return {
        "number": number,
        "stated_at": STATED.isoformat(),
        "reason": reason,
        "requirements": stated.model_dump(mode="json"),
        "said": list(said),
        "wishes": [each.model_dump(mode="json") for each in wishes],
        "rejected": [],
    }


def offer(offer_id: str, total, valid_until: datetime) -> Offer:
    return Offer(supplier="sim", offer_id=offer_id, price=usd(total), valid_until=valid_until)


def flown(
    out: int, back: int, totals: Sequence, valid_until: datetime | None = None
) -> Alternative:
    """An alternative of flights out and back at 08:00 UTC, one fare a total, each fare quoted
    by one offer valid until the time given, or planned without a quote where none is given."""
    journeys = []
    for n, (day, origin, destination) in enumerate(((out, "JFK", "LIS"), (back, "LIS", "JFK")), 1):
        departs = datetime.combine(d(day), time(8), UTC)
        segment = FlightSegment(
            carrier="WW",
            number=str(400 + n),
            origin=origin,
            destination=destination,
            departs=departs,
            arrives=departs + timedelta(hours=7),
        )
        journeys.append(JourneyFlights(journey=n, segments=[segment]))
    fares = []
    for place, total in enumerate(totals):
        quoted = None if valid_until is None else offer(f"f{out}{place}", total, valid_until)
        ticket = FareTicket(journeys=[1, 2], fare_conditions="no refund", offer=quoted)
        fares.append(
            FlightsFare(kind="flights", tickets=[ticket], total=usd(total), bases=[], breaks=[])
        )
    return Alternative(
        label="flights",
        rationale="planned",
        offered=Flights(kind="flights", journeys=journeys),
        breaks=[],
        fares=fares,
    )


def stayed(
    check_in: int, check_out: int, totals: Sequence, valid_until: datetime | None = None
) -> Alternative:
    """An alternative of a hotel in Lisbon on its dates, one fare a total, each fare quoted as
    the flights are."""
    offered = Stay(
        kind="stay",
        city="LIS",
        hotel="Hotel Alfama",
        stars=4,
        area="Alfama",
        amenities=[],
        rooms=1,
        check_in=d(check_in),
        check_out=d(check_out),
    )
    fares = []
    for place, total in enumerate(totals):
        quoted = None if valid_until is None else offer(f"h{check_in}{place}", total, valid_until)
        fares.append(
            StayFare(
                kind="stay",
                room="double",
                rate_plan="FLEXIBLE",
                cancellation="free until the day before",
                offer=quoted,
                backup=None,
                total=usd(total),
                bases=[],
                breaks=[],
            )
        )
    return Alternative(label="stay", rationale="planned", offered=offered, breaks=[], fares=fares)


def pick(item: int, alternative: Alternative, fare: int = 0) -> Pick:
    return Pick(item=item, offered=alternative.offered, fare=alternative.fares[fare])


def given_up(asked: Wish, *parties: Party) -> GivenUp:
    """A wish given up by an option, for the parties given."""
    named = [NamedParty(party=each.party, name=each.name) for each in parties]
    return GivenUp(wish=asked, parties=named)


def option(
    rank: int,
    picks: Sequence[Pick],
    broken: Sequence[BrokenLimit] = (),
    gives_up: Sequence[GivenUp] = (),
) -> TripItinerary:
    """An option of a proposal, its total added up from its picks."""
    total = sum((each.fare.total.amount for each in picks), Decimal("0"))
    return TripItinerary(
        rank=rank,
        label=f"option {rank}",
        rationale="as asked",
        picks=list(picks),
        total=usd(total),
        gives_up=list(gives_up),
        broken_limits=list(broken),
    )


def passed(covers: Budget, end: str, at, by) -> BrokenLimit:
    """A soft limit passed, carrying the coverage of the budget given as it is written."""
    return BrokenLimit(covers=covers.covers, end=end, limit=usd(at), by=usd(by))


def suggestion(label: str, stated: TripRequirements, withdrawn: Sequence[str] = ()) -> Suggestion:
    return Suggestion(
        label=label, summary=f"{label}.", requirements=stated, withdrawn_wishes=list(withdrawn)
    )


def proposal(
    requirements_revision: int,
    options: Sequence[TripItinerary],
    suggestions: Sequence[Suggestion] = (),
) -> dict:
    """A proposal as Booking stores it, with the plans drawn on and the codes of its fares."""
    return {
        "requirements_revision": requirements_revision,
        "proposed_at": STATED.isoformat(),
        "plans": ["1-1", "1-2"],
        "options": [each.model_dump(mode="json") for each in options],
        "codes": [[f"{p.item}-01a" for p in each.picks] for each in options],
        "suggestions": [each.model_dump(mode="json") for each in suggestions],
    }


def clarification(
    requirements_revision: int,
    items: Sequence[int],
    question: str,
    suggestions: Sequence[Suggestion] = (),
) -> dict:
    return {
        "requirements_revision": requirements_revision,
        "cause": "nothing found",
        "items": list(items),
        "question": question,
        "suggestions": [each.model_dump(mode="json") for each in suggestions],
    }


def accepted(proposal_number: int, chosen: TripItinerary) -> dict:
    return {
        "proposal": proposal_number,
        "rank": chosen.rank,
        "picks": [each.model_dump(mode="json") for each in chosen.picks],
        "accepted_at": STATED.isoformat(),
    }


def trip(
    trip_id: int,
    status: str,
    revisions: Sequence[dict],
    *,
    in_force: int | None = None,
    customer_id: int | None = ANNA,
    proposals: Sequence[dict] = (),
    clarification: dict | None = None,
    accepted: dict | None = None,
    wishes_read: int = 0,
) -> dict:
    """A Trip as Booking stores it: the revision in force is the last unless told."""
    if in_force is None and revisions:
        in_force = len(revisions)
    numbers = sorted({item["item"] for each in revisions for item in each["requirements"]["items"]})
    return {
        "schema_version": 1,
        "trip_id": trip_id,
        "customer_id": customer_id,
        "status": status,
        "revisions": list(revisions),
        "requirements_revision": in_force,
        "items": [{"item": n, "awaited": None, "plan": None} for n in numbers],
        "replanned_for_lapse": False,
        "wishes_read": wishes_read,
        "proposals": list(proposals),
        "clarification": clarification,
        "accepted": accepted,
    }


def blank(trip_id: int) -> dict:
    """The blank Trip of a refused request, committed with no requirements."""
    return trip(trip_id, "new", [], customer_id=None)


def plan(trip_id: int, item: int, request_id: str, *alternatives: Alternative) -> dict:
    """A plan as Booking stores it beside the Trip: the brief asked for (not read by
    TripsView), and the alternatives found."""
    return {
        "trip_id": trip_id,
        "item": item,
        "request_id": request_id,
        "brief": {"wanted": {}, "adults": 1, "children": [], "price": None, "wishes": []},
        "alternatives": [each.model_dump(mode="json") for each in alternatives],
        "unavailable_reason": None,
        "note": None,
    }
