"""The customer channel, as a script: a request for a trip, and a typed request for each answer.

Until the Front Desk arrives in chapter 4, this script writes booking's requests in booking's
published language (`booking.TripRequested`, then `booking.OptionSelectionRequested` or
`booking.TripChangeRequested`) and shows what booking publishes back. It speaks for one
customer, whose id it states on every request. The script generates the workflow's
`correlationid` and matches every event by it; the trip's id it learns from
`booking.TripCreated`, since the store assigns it, with the trip reference a customer is shown
in place of the id. It also shows the list of wishes as booking read them, from
`booking.TripCreated` and from every `booking.TripChanged`, and each `planning.PlanRequested` of
the workflow, since the wishes of each item are the point of the first act.

Run on its own, it is the demo's first act: the trip of Anna and David, five items with the
wishes of both parties and a soft budget on everything, one proposal whose options say what
they break, and a selection. The other acts import the channel and the trip from here.
"""

import asyncio
import sys
from contextlib import suppress
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from agentic_eda import console
from agentic_eda.broker import EventBroker, WireEvent
from agentic_eda.connect import event_broker
from agentic_eda.publishing import publish_fact
from travel_agency import event_types
from travel_agency.events.booking import (
    Budget,
    Everything,
    GivenUp,
    Items,
    OptionSelectionRequested,
    Participation,
    Party,
    ProposalReady,
    TripChanged,
    TripCreated,
    TripItem,
    TripItinerary,
    TripRequested,
    Wish,
)
from travel_agency.events.planning import (
    FlightsWanted,
    Money,
    OriginDestination,
    PlanRequested,
    PriceLimit,
    StayWanted,
)

SOURCE = "CustomerChannelScript"
CUSTOMER_ID = 1  # the one customer every script speaks for
ANNA, DAVID = 1, 2  # the trip's two parties, one person each
LISBON = 5  # the item of the stay in Lisbon

# The wishes of both parties, in their own words: the scoping turn decides the items of each.
WISHES = (
    "Anna: I only fly nonstop, the flight we share included. David: the cheapest fare for "
    "my own flights is fine. Both of us: a quiet hotel in Madrid, and a hotel with a pool in "
    "Lisbon."
)
EVERYTHING_AT_MOST = 4500  # USD, a liking: a soft highest total on the whole trip
# USD, a liking: the second act's highest total on the stay in Lisbon, below the price of every
# hotel there with a pool on any date, so that the customer has a reason to raise it.
# `demos.sh` checks both amounts on the simulators, on the trip of every week over two years.
LISBON_AT_MOST = 1000
# What each budget covers, which names it: a trip holds no two budgets on the same items, so a
# proposal names a limit passed by the budget's coverage, never by a number.
ON_EVERYTHING = Everything(kind="everything")
ON_LISBON = Items(kind="items", items=[LISBON])

# The trip's days are counted from today, so the acts run on any day: booking refuses a trip
# starting today or earlier, and the trip starts at least this many weeks ahead.
WEEKS_AHEAD = 21
SUNDAY = 6  # Anna's day of departure, as `date.weekday` numbers the days

# How long the channel waits, in seconds, sized from the times measured on Claude Haiku 5.5:
# a scoping turn took about 5 seconds; a plan about 12 seconds an item, the items planned at
# once; a trip's scoping and proposing turns together 21 seconds at the median, 37 at the 90th
# percentile, and 45 at the most (the run of the shipped prompts, 2026-12-12).
TRIP_WITHIN = 60  # an answer after a turn on the wishes: the scoping turn, or the merge turn
PROPOSAL_WITHIN = 180  # a proposal, after the plans and the proposing turn
ANSWER_WITHIN = 30  # an answer with no model turn: a selection, or a change
TICK = 15  # seconds between two "still waiting" lines

# The events the channel reads: booking's answers, and planning's requests and plans.
TO_THE_CUSTOMER = [
    event_types.TRIP_CREATED,
    event_types.TRIP_REQUEST_REJECTED,
    event_types.TRIP_CHANGED,
    event_types.TRIP_ACTION_REFUSED,
    event_types.PROPOSAL_READY,
    event_types.CLARIFICATION_REQUESTED,
    event_types.ITINERARY_APPROVED,
    event_types.PLAN_REQUESTED,
    event_types.PLAN_PROPOSED,
]

CITY_NAMES = {"NYC": "New York", "LON": "London", "MAD": "Madrid", "LIS": "Lisbon"}

# Booking's facts of a trip carrying the list of wishes in force, as booking read them.
WITH_THE_WISHES = {event_types.TRIP_CREATED: TripCreated, event_types.TRIP_CHANGED: TripChanged}

# The demo's own output is the show; keep client libraries to real errors.
console.quiet_client_logs()


def the_trip(
    conversation_id: str, *, lisbon_limit: bool = False, today: date | None = None
) -> TripRequested:
    """Anna, from New York, and David, from London, meet in Madrid and go on to Lisbon together,
    each flying home eight days after Anna leaves: five items, every date fixed. The second act
    adds a soft highest total on the stay in Lisbon alone."""
    start = first_day(today)
    trip = TripRequested(
        conversation_id=conversation_id,
        customer_id=CUSTOMER_ID,
        parties=[
            Party(party=ANNA, name="Anna", adults=1, children=[]),
            Party(party=DAVID, name="David", adults=1, children=[]),
        ],
        items=[
            flights(1, [ANNA], journey("NYC", "MAD", start), journey("LIS", "NYC", start, 8)),
            flights(2, [DAVID], journey("LON", "MAD", start, 1), journey("LIS", "LON", start, 8)),
            flights(3, [ANNA, DAVID], journey("MAD", "LIS", start, 4)),
            stay(4, "MAD", start, 1, 4),
            stay(LISBON, "LIS", start, 4, 8),
        ],
        budgets=[budget(ON_EVERYTHING, EVERYTHING_AT_MOST)],
        preferences=WISHES,
    )
    if lisbon_limit:
        lisbon = budget(ON_LISBON, LISBON_AT_MOST)
        trip = trip.model_copy(update={"budgets": [*trip.budgets, lisbon]})
    return trip


def first_day(today: date | None = None) -> date:
    """Anna's day of departure: the first Sunday at least `WEEKS_AHEAD` weeks from today. The
    simulated prices change with the day and with the days of the week a trip covers (a
    Saturday night lowers a return fare), so the trip keeps its days of the week."""
    earliest = (today or datetime.now(UTC).date()) + timedelta(weeks=WEEKS_AHEAD)
    return earliest + timedelta(days=(SUNDAY - earliest.weekday()) % 7)


def journey(origin: str, destination: str, start: date, days: int = 0) -> OriginDestination:
    """A journey departing the given number of days after the trip's first day."""
    on = start + timedelta(days=days)
    return OriginDestination(origin=origin, destination=destination, departure_date=on)


def flights(number: int, parties: list[int], *journeys: OriginDestination) -> TripItem:
    wanted = FlightsWanted(kind="flights", journeys=list(journeys))
    return TripItem(item=number, wanted=wanted, parties=[Participation(party=p) for p in parties])


def stay(number: int, city: str, start: date, check_in: int, check_out: int) -> TripItem:
    """A stay for both parties, its nights counted in days after the trip's first day; booking
    asks for a room for each party, as none is stated."""
    wanted = StayWanted(
        kind="stay",
        city=city,
        check_in=start + timedelta(days=check_in),
        check_out=start + timedelta(days=check_out),
    )
    return TripItem(
        item=number, wanted=wanted, parties=[Participation(party=ANNA), Participation(party=DAVID)]
    )


def budget(covers, at_most: int) -> Budget:
    """A highest total in US dollars, a liking: an option may pass it, and says by how much."""
    limit = PriceLimit(amount=Money(amount=Decimal(at_most), currency="USD"), firm=False)
    return Budget(covers=covers, at_most=limit)


def in_words(request: TripRequested) -> str:
    """The request as a customer would say it, before it becomes an event."""
    names = {party.party: party.name for party in request.parties}
    items = []
    for item in request.items:
        who = " and ".join(names[part.party] for part in item.parties)
        wanted = item.wanted
        if wanted.kind == "flights":
            legs = ", then ".join(
                f"{city(j.origin)} to {city(j.destination)} on {day_words(j.departure_date)}"
                for j in wanted.journeys
            )
            items.append(f"  {item.item}. flights for {who}: {legs}")
        else:
            items.append(
                f"  {item.item}. a stay in {city(wanted.city)} for {who}, "
                f"{day_words(wanted.check_in)} to {day_words(wanted.check_out)}"
            )
    budgets = [f"  {budget_words(request, b)}" for b in request.budgets]
    return "\n".join(
        [
            "the trip of Anna and David, five items:",
            *items,
            "Budgets:",
            *budgets,
            "Wishes:",
            f"  {request.preferences}",
        ]
    )


def budget_words(request: TripRequested, budget: Budget) -> str:
    """A budget as the customer states it, named by what it covers."""
    stays = {i.item: i.wanted.city for i in request.items if i.wanted.kind == "stay"}
    what = coverage_words(budget.covers, stays)
    limit = budget.at_most
    return (
        f"at most {limit.amount.amount:,.0f} {limit.amount.currency} on {what}, {firmness(limit)}"
    )


def coverage_words(covers, stays: dict[int, str]) -> str:
    """What a budget covers, in words, which names the budget: "the whole trip", "the flights",
    "the stays", or its items, each stay by its city ("the stay in Lisbon"). `stays` holds the
    city of each stay, by the item's number."""
    if covers.kind == "everything":
        return "the whole trip"
    if covers.kind == "kinds":
        names = {"flights": "the flights", "stay": "the stays"}
        return " and ".join(names[kind] for kind in sorted(set(covers.kinds)))
    if covers.kind == "items":
        named = [
            f"the stay in {city(stays[n])}" if n in stays else f"item {n}"
            for n in sorted(set(covers.items))
        ]
        return named[0] if len(named) == 1 else ", ".join(named[:-1]) + f" and {named[-1]}"
    raise ValueError(f"a budget covering what no coverage names: {covers.kind}")


def firmness(limit: PriceLimit) -> str:
    return "a must" if limit.firm else "a liking"


def city(code: str) -> str:
    return CITY_NAMES.get(code, code)


def day_words(on: date) -> str:
    return f"{on.day} {on:%B %Y}"


def money(value: Money) -> str:
    return f"{value.amount:,.2f} {value.currency}"


class Conversation:
    """One workflow as the channel sees it: what it publishes, and what comes back for it."""

    def __init__(self, broker: EventBroker, correlation_id: str | None = None) -> None:
        self.broker = broker
        self.correlation_id = correlation_id or str(uuid4())
        self.arrived: asyncio.Queue[WireEvent] = asyncio.Queue()
        self.passed: list[WireEvent] = []  # every event heard while waiting for another

    async def listen(self) -> None:
        for event_type in TO_THE_CUSTOMER:
            await self.broker.subscribe(event_type, self._receive)

    async def _receive(self, event: WireEvent) -> None:
        if getattr(event, "correlationid", None) == self.correlation_id:
            await self.arrived.put(event)

    async def say(self, fact, caused_by: str | None = None) -> WireEvent:
        attributes = {"correlationid": self.correlation_id}
        if caused_by is not None:
            attributes["causationid"] = caused_by
        event = await publish_fact(self.broker, SOURCE, fact, attributes)
        console.show("PUBLISHED", event)
        return event

    async def hear(self, *wanted: str, within: float) -> WireEvent:
        """The next event of the workflow of a type wanted. Every other event heard on the way
        is shown, and a plan request with its wishes; booking's facts of a trip are shown with
        the list of wishes as read. Nothing wanted within the limit stops the script, saying
        what it waited for: the system goes on, and the audit record has the rest."""
        waited = 0.0
        while True:
            try:
                event = await asyncio.wait_for(
                    self.arrived.get(), timeout=min(TICK, within - waited)
                )
            except TimeoutError:
                waited += TICK
                if waited >= within:
                    console.success(
                        f"no {' or '.join(wanted)} arrived in {within:g} seconds; "
                        "the script stops here."
                    )
                    sys.exit(1)
                print("Still waiting...", flush=True)
                continue
            print(flush=True)
            console.show("RECEIVED", event)
            if event.type in WITH_THE_WISHES:
                fact = WITH_THE_WISHES[event.type].model_validate(event.data)
                print(
                    "\n".join(["  The wishes as booking read them:", *wish_lines(fact)]), flush=True
                )
            if event.type in wanted:
                return event
            self.passed.append(event)
            if event.type == event_types.PLAN_REQUESTED:
                request = PlanRequested.model_validate(event.data)
                # The lane is the event's attribute, read strictly: the data holds no lane.
                print("\n".join(plan_request_lines(request, event.partitionkey)), flush=True)


def wish_lines(fact: TripCreated | TripChanged) -> list[str]:
    """The wishes in force as booking read them, one a line: the id, the strength, the parties
    asking, the items or the whole trip, and the words."""
    names = party_names(fact.requirements.parties)
    return [f"    {wish_words(wish, names)}" for wish in fact.wishes] or ["    none"]


def wish_words(wish: Wish, names: dict[int, str]) -> str:
    return (
        f"{wish.id} ({wish.strength}), asked by {asking(wish, names)}, "
        f"for {applies_words(wish)}: {wish.words}"
    )


def party_names(parties: list[Party]) -> dict[int, str]:
    return {party.party: party.name for party in parties}


def asking(wish: Wish, names: dict[int, str]) -> str:
    """The names of the parties asking a wish."""
    return joined([names.get(n, f"party {n}") for n in wish.asked_by])


def applies_words(wish: Wish) -> str:
    """Where a wish applies: "the whole trip", or its items by number."""
    if wish.applies_to.kind == "trip":
        return "the whole trip"
    numbers = [str(n) for n in sorted(wish.applies_to.items)]
    return f"item{'s' if len(numbers) > 1 else ''} {joined(numbers)}"


def joined(words: list[str]) -> str:
    """Words joined as a list is read: "a", "a and b", "a, b and c"."""
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + f" and {words[-1]}"


# Where a wish of a plan request is judged, and the label after a wish's words, as the script
# shows them: its own display, from the fields.
JUDGED = {"item": "on the item", "whole": "across the whole"}
LABELS = {"must": " (a must)", "important": "", "nice to have": " (nice to have)"}


def plan_request_lines(request: PlanRequested, lane: str) -> list[str]:
    """A plan request as the script shows it: its lane, whole, as the event holds it; its price
    range; and its wishes one a line, those judged on the item first, each with where it is
    judged and its strength, since the card clips them."""
    lines = [f"  The plan request in lane {lane}:"]
    if request.price is not None:
        for name, limit in (
            ("at least", request.price.at_least),
            ("at most", request.price.at_most),
        ):
            if limit is not None:
                lines.append(f"    price range: {name} {money(limit.amount)}, {firmness(limit)}")
    for where in JUDGED:  # those judged on the item first
        lines += [
            f"    {JUDGED[where]}: {wish.words}{LABELS[wish.strength]}"
            for wish in request.wishes
            if wish.judged == where
        ]
    if not request.wishes:
        lines.append("    no wish")
    return lines


def proposal_lines(ready: ProposalReady) -> list[str]:
    """A proposal as the script shows it: each option with its total, what it breaks, and its
    picks, then the suggestions."""
    lines = [f"  Proposal {ready.proposal_reference}:"]
    for option in ready.itineraries:
        lines.append(f"  {option.rank}. {option.label}: {money(option.total)}")
        lines.append(f"       {option.rationale}")
        if breaks_nothing(option):
            lines.append("       breaks nothing")
        if option.gives_up:
            lines.append(f"       gives up: {'; '.join(map(given_up_words, option.gives_up))}")
        stays = {p.item: p.offered.city for p in option.picks if p.offered.kind == "stay"}
        for broken in option.broken_limits:
            end = "at most" if broken.end == "at_most" else "at least"
            lines.append(
                f"       passes the soft limit on {coverage_words(broken.covers, stays)}, {end} "
                f"{money(broken.limit)}, by {money(broken.by)}"
            )
        lines += [f"       {pick_words(pick)}" for pick in option.picks]
    if ready.suggestions:
        lines.append("  Suggestions:")
        lines += [f"    {s.label}: {s.summary}" for s in ready.suggestions]
    return lines


def pick_words(pick) -> str:
    """One pick in a line: the hotel or each journey's flights, the fare, and its total."""
    offered, fare = pick.offered, pick.fare
    if offered.kind == "stay":
        hotel = f"{offered.hotel} ({offered.stars} stars)"
        return f"item {pick.item}: {hotel}, {fare.rate_plan}, {money(fare.total)}"
    journeys = []
    for flown in offered.journeys:
        first, last = flown.segments[0], flown.segments[-1]
        stops = "nonstop" if len(flown.segments) == 1 else f"{len(flown.segments) - 1} stop(s)"
        journeys.append(
            f"{first.origin} {first.departs:%d %b %H:%M} to {last.destination}, {stops}"
        )
    return f"item {pick.item}: {'; '.join(journeys)}, {money(fare.total)}"


def given_up_words(given_up: GivenUp) -> str:
    """A wish not met by an option: its words, and the names of the parties left without it."""
    return f"{given_up.wish.words}, for {joined([party.name for party in given_up.parties])}"


def breaks_nothing(option: TripItinerary) -> bool:
    return not option.gives_up and not option.broken_limits


def choose(ready: ProposalReady) -> int:
    """The rank of the first option breaking nothing. A model may propose none; the script then
    says so and takes the first."""
    for option in ready.itineraries:
        if breaks_nothing(option):
            return option.rank
    print(
        "  Every option of the proposal breaks something, so the customer takes the first.",
        flush=True,
    )
    return ready.itineraries[0].rank


def selection(ready: ProposalReady, rank: int) -> OptionSelectionRequested:
    return OptionSelectionRequested(
        trip_id=ready.trip_id, customer_id=CUSTOMER_ID, proposal=ready.proposal, rank=rank
    )


async def open_trip(conversation: Conversation, request: TripRequested) -> WireEvent | None:
    """Ask for the trip; `booking.TripCreated`, or None when booking refused the request."""
    print(f"\nThe customer asks for {in_words(request)}\n", flush=True)
    await conversation.say(request)
    print("\nNothing is blocked; waiting for booking's answer...\n", flush=True)
    answer = await conversation.hear(
        event_types.TRIP_CREATED, event_types.TRIP_REQUEST_REJECTED, within=TRIP_WITHIN
    )
    if answer.type == event_types.TRIP_REQUEST_REJECTED:
        console.success(f"booking refused the request: {answer.data['reason']}.")
        return None
    console.success(
        f"the trip is {answer.data['trip_id']}, shown to the customer as "
        f"{answer.data['trip_reference']}: the store assigned the id, booking announced it."
    )
    return answer


async def proposed(conversation: Conversation) -> ProposalReady | None:
    """Wait for the next proposal, showing the plan requests and the plans on the way; None
    when booking asks a question instead."""
    print("\nWaiting for the plans and the proposal...\n", flush=True)
    event = await conversation.hear(
        event_types.PROPOSAL_READY, event_types.CLARIFICATION_REQUESTED, within=PROPOSAL_WITHIN
    )
    if event.type == event_types.CLARIFICATION_REQUESTED:
        console.success(
            f"booking asks a question ({event.data['cause']}): {event.data['question']}"
        )
        return None
    ready = ProposalReady.model_validate(event.data)
    print("\n".join(proposal_lines(ready)), flush=True)
    return ready


async def select(conversation: Conversation, ready: ProposalReady) -> WireEvent:
    """Select an option of the proposal, and wait for booking's answer."""
    rank = choose(ready)
    print(f"\nThe customer selects option {rank} of {ready.proposal_reference}.\n", flush=True)
    await conversation.say(selection(ready, rank))
    answer = await conversation.hear(
        event_types.ITINERARY_APPROVED, event_types.TRIP_ACTION_REFUSED, within=ANSWER_WITHIN
    )
    if answer.type == event_types.ITINERARY_APPROVED:
        console.success(f"option {rank} of {answer.data['proposal_reference']} is approved.")
    else:
        console.success(f"booking refused the selection: {answer.data['reason']}.")
    return answer


async def hang_up(listening: asyncio.Task) -> None:
    """Stop reading, and let the broker leave the group before the connection closes."""
    listening.cancel()
    with suppress(asyncio.CancelledError):
        await listening


def row_command(trip_id: int) -> str:
    query = f"select id, state->>'status' as status, version from trips where id = {trip_id}"
    return f'docker compose exec postgres psql -U agency -c "{query}"'


async def main() -> None:
    # Booking answers a request within seconds, before a fresh subscription has settled, so
    # the channel asks for history: it then reads what was published while it was joining.
    async with event_broker(SOURCE, start="beginning") as broker:
        conversation = Conversation(broker)
        await conversation.listen()
        listening = asyncio.create_task(broker.run())

        created = await open_trip(conversation, the_trip(conversation_id=str(uuid4())))
        ready = None if created is None else await proposed(conversation)
        if ready is not None:
            await select(conversation, ready)
            print(
                f"\nThe whole workflow, in the audit record:\n"
                f"  grep {conversation.correlation_id} data/audit.log | wc -l\n"
                f"\nThe trip, in PostgreSQL, with its version:\n"
                f"  {row_command(ready.trip_id)}\n",
                flush=True,
            )
        await hang_up(listening)


if __name__ == "__main__":
    asyncio.run(main())
