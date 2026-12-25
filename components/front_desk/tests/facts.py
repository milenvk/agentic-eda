"""The facts told to the customer, built for the Front Desk's tests from the contract's classes.

Anna (party 1) and David (party 2) fly from New York to Lisbon on 10 March 2027 and home on
17 March (item 1), and stay in Lisbon twice: 10 to 14 March (item 2) and 14 to 17 March
(item 3). Trip 4817 is shown to people as its reference, `REFERENCE`.

`the_picks` gives each item one pick, every offer valid until `VALID`. `varied_picks` gives
the cases told otherwise: two one-way tickets, the first one's journey with a connection and
the second one's offer valid until `EARLIER`, written outside UTC; a hotel of one star; and a
stay of two rooms planned without a quote.
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta, timezone, tzinfo
from decimal import Decimal

from travel_agency.events.booking import (
    BrokenLimit,
    ClarificationRequested,
    Everything,
    GivenUp,
    ItineraryApproved,
    Items,
    Kinds,
    NamedParty,
    Participation,
    Party,
    Pick,
    ProposalReady,
    Suggestion,
    TripActionRefused,
    TripCreated,
    TripItem,
    TripItinerary,
    TripRequestRejected,
    TripRequirements,
    WholeTrip,
    Wish,
)
from travel_agency.events.destination import DestinationTheme, SuggestionPackReady
from travel_agency.events.planning import (
    FareTicket,
    Flights,
    FlightSegment,
    FlightsFare,
    FlightsWanted,
    JourneyFlights,
    Money,
    Offer,
    OriginDestination,
    Stay,
    StayFare,
    StayWanted,
)
from travel_agency.events.support import SupportTicketResolved
from travel_agency.reference import trip_reference

ANNA, DAVID = 1, 2
TRIP_ID = 4817
REFERENCE = trip_reference(TRIP_ID)
CONVERSATION = "conversation-x9q"
TICKET = "ticket-r5t"
VALID = datetime(2027, 2, 3, 12, 0, tzinfo=UTC)
EARLIER = datetime(2027, 2, 2, 14, 0, tzinfo=timezone(timedelta(hours=2)))  # 12:00 UTC


def d(day: int) -> date:
    return date(2027, 3, day)


def usd(amount) -> Money:
    return Money(amount=Decimal(str(amount)), currency="USD")


def requirements() -> TripRequirements:
    both = [Participation(party=ANNA), Participation(party=DAVID)]
    journeys = [
        OriginDestination(origin="NYC", destination="LIS", departure_date=d(10)),
        OriginDestination(origin="LIS", destination="NYC", departure_date=d(17)),
    ]
    return TripRequirements(
        parties=[
            Party(party=ANNA, name="Anna", adults=1, children=[]),
            Party(party=DAVID, name="David", adults=1, children=[]),
        ],
        items=[
            TripItem(item=1, wanted=FlightsWanted(kind="flights", journeys=journeys), parties=both),
            TripItem(
                item=2,
                wanted=StayWanted(kind="stay", city="LIS", check_in=d(10), check_out=d(14)),
                parties=both,
            ),
            TripItem(
                item=3,
                wanted=StayWanted(kind="stay", city="LIS", check_in=d(14), check_out=d(17)),
                parties=both,
            ),
        ],
        budgets=[],
    )


def wish(
    id: str,
    words: str,
    by: Sequence[int] = (ANNA,),
    items: Sequence[int] | None = None,
    strength: str = "important",
) -> Wish:
    """A wish as Booking read it: on the items given, or across the whole trip."""
    applies = WholeTrip(kind="trip") if items is None else Items(kind="items", items=list(items))
    return Wish(id=id, words=words, asked_by=list(by), applies_to=applies, strength=strength)


def trip_created(*wishes: Wish) -> TripCreated:
    return TripCreated(
        trip_id=TRIP_ID,
        customer_id=ANNA,
        trip_reference=REFERENCE,
        conversation_id=CONVERSATION,
        requirements=requirements(),
        requirements_revision=1,
        wishes=list(wishes),
    )


def trip_request_rejected(reason: str = "the stay ends before it starts") -> TripRequestRejected:
    return TripRequestRejected(conversation_id=CONVERSATION, customer_id=ANNA, reason=reason)


def segment(
    number: int, origin: str, destination: str, departs: datetime, hours: float
) -> FlightSegment:
    """A flight of carrier WW, arriving `hours` after it departs."""
    return FlightSegment(
        carrier="WW",
        number=str(number),
        origin=origin,
        destination=destination,
        departs=departs,
        arrives=departs + timedelta(hours=hours),
    )


def at(day: int, hour: int, minute: int = 0, zone: tzinfo = UTC) -> datetime:
    """A moment of March 2027 given in UTC, written in `zone`."""
    return datetime.combine(d(day), time(hour, minute), UTC).astimezone(zone)


def flights_pick(item: int = 1, total=620, breaks: Sequence[str] = (), zone: tzinfo = UTC) -> Pick:
    """The flights out on 10 March and home on 17 March, nonstop, at 08:00 UTC, on one return
    ticket. Their times are written in `zone`."""
    journeys = [
        JourneyFlights(journey=1, segments=[segment(401, "JFK", "LIS", at(10, 8, zone=zone), 7)]),
        JourneyFlights(journey=2, segments=[segment(402, "LIS", "JFK", at(17, 8, zone=zone), 7)]),
    ]
    offer = Offer(supplier="sim", offer_id="f-1", price=usd(total), valid_until=VALID)
    fare = FlightsFare(
        kind="flights",
        tickets=[FareTicket(journeys=[1, 2], fare_conditions="no refund", offer=offer)],
        total=usd(total),
        bases=[],
        breaks=list(breaks),
    )
    return Pick(item=item, offered=Flights(kind="flights", journeys=journeys), fare=fare)


def one_way_flights_pick(item: int = 1) -> Pick:
    """Two one-way tickets: out on 10 March through Madrid (WW401, then WW411), valid until
    `VALID`, and home on 17 March nonstop (WW402), valid until `EARLIER`."""
    journeys = [
        JourneyFlights(
            journey=1,
            segments=[
                segment(401, "JFK", "MAD", at(10, 8), 7),
                segment(411, "MAD", "LIS", at(10, 16), 1.5),
            ],
        ),
        JourneyFlights(journey=2, segments=[segment(402, "LIS", "JFK", at(17, 8), 7)]),
    ]
    out = Offer(supplier="sim", offer_id="f-out", price=usd(340), valid_until=VALID)
    home = Offer(supplier="sim", offer_id="f-home", price=usd(250), valid_until=EARLIER)
    fare = FlightsFare(
        kind="flights",
        tickets=[
            FareTicket(journeys=[1], fare_conditions="no refund", offer=out),
            FareTicket(journeys=[2], fare_conditions="exchange for 50", offer=home),
        ],
        total=usd(590),
        bases=[],
        breaks=[],
    )
    return Pick(item=item, offered=Flights(kind="flights", journeys=journeys), fare=fare)


def stay_pick(
    item: int,
    check_in: int,
    check_out: int,
    hotel: str,
    total,
    breaks: Sequence[str] = (),
    stars: int = 4,
    rooms: int = 1,
    quoted: bool = True,
) -> Pick:
    """A stay in Lisbon, its offer valid until `VALID`, or with no offer where it was planned
    without a quote."""
    offered = Stay(
        kind="stay",
        city="LIS",
        hotel=hotel,
        stars=stars,
        area="Alfama",
        amenities=[],
        rooms=rooms,
        check_in=d(check_in),
        check_out=d(check_out),
    )
    offer = Offer(supplier="sim", offer_id=f"h-{item}", price=usd(total), valid_until=VALID)
    if not quoted:
        offer = None
    fare = StayFare(
        kind="stay",
        room="double",
        rate_plan="FLEXIBLE",
        cancellation="free until the day before",
        offer=offer,
        backup=None,
        total=usd(total),
        bases=[],
        breaks=list(breaks),
    )
    return Pick(item=item, offered=offered, fare=fare)


def everything() -> Everything:
    return Everything(kind="everything")


def kinds(*named: str) -> Kinds:
    return Kinds(kind="kinds", kinds=list(named))


def items(*numbers: int) -> Items:
    return Items(kind="items", items=list(numbers))


def passed(covers, at, by, end: str = "at_most") -> BrokenLimit:
    return BrokenLimit(covers=covers, end=end, limit=usd(at), by=usd(by))


def given_up(asked: Wish, **parties: int) -> GivenUp:
    """A wish given up by an option, for the parties given by name with their numbers."""
    named = [NamedParty(party=number, name=name) for name, number in parties.items()]
    return GivenUp(wish=asked, parties=named)


def option(
    rank: int,
    picks: Sequence[Pick],
    broken: Sequence[BrokenLimit] = (),
    gives_up: Sequence[GivenUp] = (),
    label: str = "Lowest price",
    rationale: str = "The lowest total, with both stays near the river.",
) -> TripItinerary:
    """An option of a proposal, its total added up from its picks."""
    total = sum((each.fare.total.amount for each in picks), Decimal("0"))
    return TripItinerary(
        rank=rank,
        label=label,
        rationale=rationale,
        picks=list(picks),
        total=usd(total),
        gives_up=list(gives_up),
        broken_limits=list(broken),
    )


def moved(days: int, *numbers: int) -> TripRequirements:
    """The requirements with every date of the items numbered moved by `days`."""
    by = timedelta(days=days)
    written = requirements()
    changed = []
    for item in written.items:
        wanted = item.wanted
        if item.item in numbers and wanted.kind == "stay":
            dates = {"check_in": wanted.check_in + by, "check_out": wanted.check_out + by}
            wanted = wanted.model_copy(update=dates)
        elif item.item in numbers:
            journeys = [
                j.model_copy(update={"departure_date": j.departure_date + by})
                for j in wanted.journeys
            ]
            wanted = wanted.model_copy(update={"journeys": journeys})
        changed.append(item.model_copy(update={"wanted": wanted}))
    return written.model_copy(update={"items": changed})


def suggestion(
    label: str,
    summary: str,
    requirements: TripRequirements,
    withdrawn: Sequence[str] = (),
) -> Suggestion:
    """A suggestion, its requirements written with its change: `moved(1, 3)` for item 3 a day
    later, or the requirements in force for a wish left out."""
    return Suggestion(
        label=label,
        summary=summary,
        requirements=requirements,
        withdrawn_wishes=list(withdrawn),
    )


def the_picks() -> list[Pick]:
    """One pick for each of the three items."""
    return [
        flights_pick(),
        stay_pick(2, 10, 14, "Hotel Alfama", 480),
        stay_pick(3, 14, 17, "Casa Baixa", 390, breaks=["a quiet room"]),
    ]


def varied_picks() -> list[Pick]:
    """The picks told otherwise than `the_picks`: two one-way tickets, a hotel of one star, and
    a stay of two rooms planned without a quote, breaking two likings."""
    return [
        one_way_flights_pick(),
        stay_pick(2, 10, 14, "Residencial Rio", 300, stars=1),
        stay_pick(
            3,
            14,
            17,
            "Casa Baixa",
            390,
            rooms=2,
            quoted=False,
            breaks=["a quiet room", "a late checkout"],
        ),
    ]


def proposal_ready(
    options: Sequence[TripItinerary] = (), suggestions: Sequence[Suggestion] = ()
) -> ProposalReady:
    return ProposalReady(
        trip_id=TRIP_ID,
        customer_id=ANNA,
        proposal=1,
        proposal_reference=f"{REFERENCE}-1",
        requirements_revision=1,
        itineraries=list(options) or [option(1, the_picks())],
        suggestions=list(suggestions),
    )


def clarification_requested(suggestions: Sequence[Suggestion] = ()) -> ClarificationRequested:
    return ClarificationRequested(
        trip_id=TRIP_ID,
        customer_id=ANNA,
        requirements_revision=1,
        cause="nothing found",
        items=[3],
        question="No hotel in Lisbon has a room from 14 to 17 March. Would other dates do?",
        suggestions=list(suggestions),
    )


def itinerary_approved() -> ItineraryApproved:
    return ItineraryApproved(
        trip_id=TRIP_ID,
        customer_id=ANNA,
        proposal=1,
        proposal_reference=f"{REFERENCE}-1",
        rank=2,
        requirements_revision=1,
    )


def trip_action_refused(
    reason: str = "the offers of option 2 have expired",
    request_type: str | None = "booking.OptionSelectionRequested",
) -> TripActionRefused:
    """A refusal as Booking publishes it, naming the type of the request refused."""
    return TripActionRefused(
        trip_id=TRIP_ID, customer_id=ANNA, reason=reason, request_type=request_type
    )


def suggestion_pack_ready(found: bool = True) -> SuggestionPackReady:
    """Two destination ideas, or none where `found` is false."""
    themes = [
        DestinationTheme(
            title="Old towns by the sea",
            destination="Lisbon",
            highlights="Trams, tiled streets and the river at sunset.",
            estimated_budget_usd=2400,
        ),
        DestinationTheme(
            title="Islands",
            destination="Madeira",
            highlights="Mountain walks above the Atlantic.",
            estimated_budget_usd=3100,
        ),
    ]
    return SuggestionPackReady(
        conversation_id=CONVERSATION, customer_id=ANNA, themes=themes if found else []
    )


def support_ticket_resolved() -> SupportTicketResolved:
    return SupportTicketResolved(
        ticket_id=TICKET,
        customer_id=ANNA,
        trip_id=TRIP_ID,
        resolution="Your refund of 120.00 USD was sent today.",
    )
