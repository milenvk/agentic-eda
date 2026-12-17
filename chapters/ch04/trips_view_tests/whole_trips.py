"""Whole trips, built by the Booking agent's own code and committed to its own stores.

Each trip is built through the Trip's operations, as the Booking agent's activations call
them, and committed after each activation with the plans recorded in it, as its activator
commits them: through the journal of the agent's two stores, `trips` and `plans`, in schema
`booking`. The answers of the model and of the Planner are written here, since no model and no
Planner run in this suite: a scope or a merge of the wishes, a proposal's options, and the
alternatives of each plan.

No date is written out: every date is counted from the day of the run (`Days`), since the
Trip refuses a date not after today. Every trip is Anna's (customer 1), and has two parties,
Anna (party 1, two adults) and David (party 2, one adult), and two items: flights from New
York to Lisbon and back (item 1) and a stay in Lisbon between them (item 2). Each builder
returns the Trip as committed, with the plans recorded for it.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import uuid4

import booking_agent.trip
from agentic_eda.envelope import ContextAttributes
from booking_agent.pricing import fare_code
from booking_agent.trip import Asked, ChangedWish, ItemAnswer, Option, Plan, ReadWish, Trip
from travel_agency.events.booking import (
    Budget,
    Items,
    Kinds,
    OptionSelectionRequested,
    Participation,
    Party,
    ProposalReady,
    TripChangeRequested,
    TripItem,
    TripRequested,
    TripRequestRejected,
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
    Offer,
    OriginDestination,
    PlanProposed,
    PriceLimit,
    Stay,
    StayFare,
    StayWanted,
)

CUSTOMER = 1  # Anna Morales
ANNA, DAVID = 1, 2
WORDS = "Anna needs a quiet room. We both want direct flights. David likes to walk everywhere."


@dataclass(frozen=True)
class Days:
    """The days of the trips, counted from the day of the run."""

    today: date

    def __call__(self, after: int) -> date:
        return self.today + timedelta(days=after)

    @property
    def out(self) -> date:
        """The day of the flight out, and of the stay's check-in."""
        return self(40)

    @property
    def back(self) -> date:
        """The day of the flight back, and of the stay's check-out."""
        return self(44)


@dataclass
class Built:
    """A trip as committed, with every plan recorded for it."""

    trip: Trip
    plans: list[Plan] = field(default_factory=list)


class Booking:
    """The Booking agent's two stores, through one journal, opened as its activator opens it:
    one commit of the Trip for each activation, with the plans recorded in it, in one
    transaction."""

    def __init__(self, journal) -> None:
        self._journal = journal
        self._versions: dict[int, int] = {}
        self.committed: list[dict] = []  # every Trip document committed, in order

    async def new(self) -> Trip:
        """The blank Trip of a request, under the id given to its row by the store."""
        trip_id = await self._journal.state_store.create(f"request-{uuid4()}")
        self._versions[trip_id] = 0
        return Trip(trip_id=trip_id)

    async def commit(self, built: Built, recorded: Sequence[Plan] = ()) -> None:
        trip, event = built.trip, f"activation-{uuid4()}"
        async with self._journal.transaction():
            state = trip.model_dump(mode="json")
            await self._journal.state_store.commit(
                trip.trip_id, state, self._versions[trip.trip_id], event
            )
            for position, plan in enumerate(recorded):
                plan_id = await self._journal.created_store.create(f"{event}:{position}")
                await self._journal.created_store.commit(
                    plan_id, plan.model_dump(mode="json"), 0, event
                )
        self._versions[trip.trip_id] += 1
        self.committed.append(state)
        built.plans.extend(recorded)


# --- requests and answers, as the activator hands them to the Trip


def attributes(event_type: str, **extensions: str) -> ContextAttributes:
    """An event's attributes, with the extension attributes given, such as a `causationid`."""
    return ContextAttributes(
        id=str(uuid4()),
        type=event_type,
        source="TripsViewSuite",
        time=datetime.now(UTC),
        **extensions,
    )


def usd(amount) -> Money:
    return Money(amount=Decimal(str(amount)), currency="USD")


def limit(amount, firm: bool = True) -> PriceLimit:
    return PriceLimit(amount=usd(amount), firm=firm)


def stated(
    days: Days, budgets: Sequence[Budget] = (), rooms: int | None = None
) -> TripRequirements:
    """Anna's and David's requirements: the flights and the stay, with the budgets given."""
    both = [Participation(party=ANNA), Participation(party=DAVID)]
    journeys = [
        OriginDestination(origin="NYC", destination="LIS", departure_date=days.out),
        OriginDestination(origin="LIS", destination="NYC", departure_date=days.back),
    ]
    wanted = StayWanted(
        kind="stay", city="LIS", check_in=days.out, check_out=days.back, rooms=rooms
    )
    return TripRequirements(
        parties=[
            Party(party=ANNA, name="Anna", adults=2, children=[]),
            Party(party=DAVID, name="David", adults=1, children=[]),
        ],
        items=[
            TripItem(item=1, wanted=FlightsWanted(kind="flights", journeys=journeys), parties=both),
            TripItem(item=2, wanted=wanted, parties=both),
        ],
        budgets=list(budgets),
    )


def without_david(requirements: TripRequirements) -> TripRequirements:
    """The requirements with David taken off the trip and off every item."""
    items = [
        item.model_copy(update={"parties": [p for p in item.parties if p.party != DAVID]})
        for item in requirements.items
    ]
    parties = [party for party in requirements.parties if party.party != DAVID]
    return requirements.model_copy(update={"parties": parties, "items": items})


def requested(requirements: TripRequirements, words: str = "") -> TripRequested:
    return TripRequested(
        **requirements.model_dump(),
        conversation_id=f"conversation-{uuid4()}",
        customer_id=CUSTOMER,
        preferences=words,
        written_by=ANNA if words else None,
        attributes_=attributes("booking.TripRequested"),
    )


def change_requested(
    trip: Trip, requirements: TripRequirements, reason: str, words: str = ""
) -> TripChangeRequested:
    return TripChangeRequested(
        trip_id=trip.trip_id,
        customer_id=CUSTOMER,
        requirements=requirements,
        requirements_revision=trip.requirements_revision,
        preferences=words,
        withdrawn_wishes=[],
        written_by=ANNA,
        reason=reason,
        attributes_=attributes("booking.TripChangeRequested"),
    )


def selected(trip: Trip, proposal: int, rank: int = 1) -> OptionSelectionRequested:
    return OptionSelectionRequested(
        trip_id=trip.trip_id,
        customer_id=CUSTOMER,
        proposal=proposal,
        rank=rank,
        attributes_=attributes("booking.OptionSelectionRequested"),
    )


def flown(days: Days, totals: Sequence, carrier: str = "WW") -> Alternative:
    """Flights out and back at 08:00 UTC on the trip's days, one fare a total, each quoted by
    one offer valid for two days from now."""
    journeys = []
    legs = ((days.out, "JFK", "LIS"), (days.back, "LIS", "JFK"))
    for n, (day, origin, destination) in enumerate(legs, 1):
        departs = datetime.combine(day, time(8), UTC)
        segment = FlightSegment(
            carrier=carrier,
            number=str(400 + n),
            origin=origin,
            destination=destination,
            departs=departs,
            arrives=departs + timedelta(hours=7),
        )
        journeys.append(JourneyFlights(journey=n, segments=[segment]))
    fares = []
    for place, total in enumerate(totals):
        ticket = FareTicket(
            journeys=[1, 2], fare_conditions="no refund", offer=_offer(f"{carrier}{place}", total)
        )
        fares.append(
            FlightsFare(kind="flights", tickets=[ticket], total=usd(total), bases=[], breaks=[])
        )
    return Alternative(
        label=f"{carrier} flights",
        rationale="planned",
        offered=Flights(kind="flights", journeys=journeys),
        breaks=[],
        fares=fares,
    )


def stayed(days: Days, totals: Sequence) -> Alternative:
    """A hotel in Lisbon on the trip's days, one fare a total, quoted as the flights are."""
    offered = Stay(
        kind="stay",
        city="LIS",
        hotel="Hotel Alfama",
        stars=4,
        area="Alfama",
        amenities=[],
        rooms=1,
        check_in=days.out,
        check_out=days.back,
    )
    fares = [
        StayFare(
            kind="stay",
            room="double",
            rate_plan="FLEXIBLE",
            cancellation="free until the day before",
            offer=_offer(f"alfama{place}", total),
            backup=None,
            total=usd(total),
            bases=[],
            breaks=[],
        )
        for place, total in enumerate(totals)
    ]
    return Alternative(label="stay", rationale="planned", offered=offered, breaks=[], fares=fares)


def _offer(offer_id: str, total) -> Offer:
    valid_until = booking_agent.trip.now() + timedelta(days=2)
    return Offer(supplier="sim", offer_id=offer_id, price=usd(total), valid_until=valid_until)


def ids(drafts: Sequence) -> list[str]:
    """The ids of plan requests, as an activation gives them: one of its own for each."""
    return [f"plan-request-{uuid4()}" for _ in drafts]


def answered(asked: Asked, alternatives: Sequence[Alternative]) -> PlanProposed:
    """The Planner's answer to a plan request asked: the alternatives given, or none found."""
    request = asked.request
    return planned(request.trip_id, request.item, asked.request_id, alternatives)


def planned(
    trip_id: int, item: int, request_id: str, alternatives: Sequence[Alternative]
) -> PlanProposed:
    """The Planner's answer to the request of an item, named by its `causationid`."""
    return PlanProposed(
        trip_id=trip_id,
        item=item,
        request_id=request_id,
        alternatives=list(alternatives),
        unavailable_reason=None if alternatives else "no hotel has a room on those dates",
        attributes_=attributes("planning.PlanProposed", causationid=request_id),
    )


def scope_of_the_words() -> list[ReadWish]:
    """The model's reading of `WORDS`: a quiet room for Anna on the stay, a must; direct
    flights for both parties on the flights; and walking, David's, judged across the trip."""
    return [
        ReadWish(
            wish="a quiet room",
            asked_by=[ANNA],
            strength="must",
            scope="items",
            items=[
                ItemAnswer(item=1, applies=False, reason="flights have no room"),
                ItemAnswer(item=2, applies=True, reason="the hotel's room"),
            ],
        ),
        ReadWish(
            wish="direct flights",
            asked_by=[ANNA, DAVID],
            strength="important",
            scope="items",
            items=[
                ItemAnswer(item=1, applies=True, reason="the flights"),
                ItemAnswer(item=2, applies=False, reason="a stay has no flights"),
            ],
        ),
        ReadWish(
            wish="to walk everywhere",
            asked_by=[DAVID],
            strength="nice to have",
            scope="trip",
            items=[],
        ),
    ]


# --- the builders, one activation at a time


async def opened(
    booking: Booking,
    days: Days,
    budgets: Sequence[Budget] = (),
    words: str = "",
) -> tuple[Built, list[Asked]]:
    """The request's activation: the trip opened, its words scoped where it has some, and its
    items asked for."""
    trip = await booking.new()
    request = requested(stated(days, budgets), words)
    refusal = trip.open(request)
    assert refusal is None, refusal
    if trip.scoping_due:
        trip.scope(scope_of_the_words())
    trip.created(request)
    requests = trip.request_planning(ids=ids)
    built = Built(trip)
    await booking.commit(built)
    return built, requests


async def answered_all(
    booking: Booking, built: Built, requests: Sequence[Asked], found: dict
) -> tuple[list, list[Plan]]:
    """The answers' activations: each recorded, and the last one combining. Returns what
    `combine` returned, with the plans still to commit. Where `combine` returns nothing, a
    proposing turn is due and ends the last activation: that activation is left uncommitted,
    and its plan is returned, for the caller to commit with the turn's question or proposal in
    one transaction, as the Booking agent commits them."""
    trip = built.trip
    *earlier, last = requests
    for request in earlier:
        plan = trip.record_answer(answered(request, found[request.item]))
        assert plan is not None
        await booking.commit(built, [plan])
    plan = trip.record_answer(answered(last, found[last.item]))
    assert plan is not None
    combined = trip.combine([*built.plans, plan], ids=ids)
    if not combined:
        return combined, [plan]
    await booking.commit(built, [plan])
    return combined, []


async def proposed_once(booking: Booking, days: Days, budgets: Sequence[Budget] = ()) -> Built:
    """A trip proposed by code's shortcut: each item answered with one alternative of one
    fare, flights at 900.00 USD and the stay at 600.00 USD."""
    built, requests = await opened(booking, days, budgets)
    found = {1: [flown(days, [900])], 2: [stayed(days, [600])]}
    (ready,), _ = await answered_all(booking, built, requests, found)
    assert isinstance(ready, ProposalReady)
    return built


async def planning_trip(booking: Booking, days: Days) -> Built:
    """At status `planning`: opened with no words, both plan requests awaited."""
    built, _ = await opened(booking, days)
    return built


async def proposed_trip(booking: Booking, days: Days) -> Built:
    """At status `proposed`: proposal 1, of one option, passing the soft highest total of the
    stays (500.00 USD) by 100.00 USD, and within the firm highest total of item 1 (1,000.00
    USD)."""
    budgets = [
        Budget(covers=Kinds(kind="kinds", kinds=["stay"]), at_most=limit(500, firm=False)),
        Budget(covers=Items(kind="items", items=[1]), at_most=limit(1000)),
    ]
    return await proposed_once(booking, days, budgets)


async def clarification_trip(booking: Booking, days: Days) -> Built:
    """At status `awaiting clarification`: nothing found for the stay, and code's question,
    with the first suggestion listed."""
    built, requests = await opened(booking, days)
    found = {1: [flown(days, [900]), flown(days, [950], carrier="XX")], 2: []}
    combined, pending = await answered_all(booking, built, requests, found)
    assert combined == []
    built.trip.propose_unanswered()
    await booking.commit(built, pending)
    return built


async def approved_trip(booking: Booking, days: Days) -> Built:
    """At status `approved`: option 1 of proposal 1 accepted."""
    built = await proposed_once(booking, days)
    (approval,) = built.trip.approve(selected(built.trip, 1), ids=ids)
    assert built.trip.status == "approved", approval
    await booking.commit(built)
    return built


async def reopened_trip(booking: Booking, days: Days) -> Built:
    """Reopened, at status `planning`: approved, then changed to three rooms in the stay (one
    room a party before the change), so revision 2 is in force, the stay is asked for again,
    and the accepted option of revision 1 stands no more."""
    built = await approved_trip(booking, days)
    trip = built.trip
    refusal = trip.change(change_requested(trip, stated(days, rooms=3), "three rooms, please"))
    assert refusal is None, refusal
    trip.changed()
    trip.request_planning(built.plans, "three rooms, please", ids=ids)
    await booking.commit(built)
    assert trip.status == "planning"
    return built


async def approved_again_trip(booking: Booking, days: Days) -> Built:
    """Approved again on revision 1: reopened as `reopened_trip` is, proposed again on
    revision 2 (proposal 2), and then option 1 of proposal 1 chosen, which puts revision 1
    back in force."""
    built = await reopened_trip(booking, days)
    trip = built.trip
    record = next(record for record in trip.items if record.awaited is not None)
    plan = trip.record_answer(
        planned(trip.trip_id, record.item, record.awaited.request_id, [stayed(days, [1100])])
    )
    (ready,) = trip.combine([*built.plans, plan], ids=ids)
    assert isinstance(ready, ProposalReady)
    await booking.commit(built, [plan])
    (approval,) = trip.approve(selected(trip, 1), ids=ids)
    assert trip.status == "approved" and trip.requirements_revision == 1, approval
    await booking.commit(built)
    return built


async def scoped_trip(booking: Booking, days: Days) -> Built:
    """At status `planning`, with `WORDS` read by the Trip's own `scope`: w1 "a quiet room"
    (Anna's, on item 2, a must), w2 "direct flights" (both parties', on item 1), and w3 "to
    walk everywhere" (David's, judged across the trip, nice to have)."""
    built, _ = await opened(booking, days, words=WORDS)
    return built


async def party_removed_trip(booking: Booking, days: Days) -> Built:
    """`scoped_trip` after a change taking David off the trip and off every item, with no new
    words: code's steps leave w1 as it was, w2 asked by Anna alone, and drop w3, asked by
    David alone. No merge is due."""
    built = await scoped_trip(booking, days)
    trip = built.trip
    change = change_requested(trip, without_david(trip.requirements), "David cannot come")
    refusal = trip.change(change)
    assert refusal is None and not trip.merge_due, refusal
    trip.changed()
    trip.request_planning(built.plans, "David cannot come", ids=ids)
    await booking.commit(built)
    return built


async def merged_trip(booking: Booking, days: Days) -> Built:
    """`scoped_trip` after a change stating new words with the requirements kept, merged by the
    Trip's own `merge`: w1 now asked by both parties and important, w3 withdrawn, and w4 "a sea
    view" added, David's, on item 2, nice to have."""
    built = await scoped_trip(booking, days)
    trip = built.trip
    words = "David would like a sea view and a quiet room too. Forget the walking."
    refusal = trip.change(change_requested(trip, trip.requirements, "new wishes", words))
    assert refusal is None and trip.merge_due, refusal
    on_the_stay = [
        ItemAnswer(item=1, applies=False, reason="flights have no room"),
        ItemAnswer(item=2, applies=True, reason="the hotel's room"),
    ]
    trip.merge(
        added=[
            ReadWish(
                wish="a sea view",
                asked_by=[DAVID],
                strength="nice to have",
                scope="items",
                items=on_the_stay,
            )
        ],
        changed=[
            ChangedWish(
                id="w1",
                asked_by=[ANNA, DAVID],
                strength="important",
                scope="items",
                items=on_the_stay,
            )
        ],
        withdrawn=["w3"],
    )
    trip.changed()
    trip.request_planning(built.plans, "new wishes", ids=ids)
    await booking.commit(built)
    return built


async def without_wish_trip(booking: Booking, days: Days) -> Built:
    """At status `proposed`, opened with `WORDS` as `scoped_trip` is: proposal 1, presented in
    the proposing turn with the suggestion "Without the wish: direct flights", whose
    `withdrawn_wishes` is ["w2"] and whose requirements are those in force."""
    built, requests = await opened(booking, days, words=WORDS)
    found = {1: [flown(days, [900]), flown(days, [800], carrier="XX")], 2: [stayed(days, [600])]}
    combined, pending = await answered_all(booking, built, requests, found)
    trip = built.trip
    assert combined == [] and trip.proposing is not None
    (code,) = [
        listed.code
        for listed in trip.proposing.catalogue.suggestions
        if listed.suggestion.withdrawn_wishes == ["w2"]
    ]
    fares = [fare_code(1, 1, 0), fare_code(2, 0, 0)]
    trip.present(
        [
            Option(
                fares=fares,
                label="The cheaper flights",
                rationale="saves 100.00 USD",
                gives_up=["direct flights"],
            )
        ],
        [code],
    )
    await booking.commit(built, pending)
    return built


async def blank_trip(booking: Booking, days: Days) -> Built:
    """The blank Trip of a refused request: its flights would depart today, so `open` refuses
    it and the row is committed with no requirements, at status `new`."""
    trip = await booking.new()
    today = Days(days.today - timedelta(days=40))
    refusal = trip.open(requested(stated(today)))
    assert isinstance(refusal, TripRequestRejected)
    built = Built(trip)
    await booking.commit(built)
    return built
