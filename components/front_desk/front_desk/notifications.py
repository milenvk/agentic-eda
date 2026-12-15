"""Code's text for each of the eight facts told to the customer, with no model.

A text names a trip by its reference and a proposal by its proposal reference, copied from the
fact, and holds no id: no trip's, request's, ticket's or wish's. An item is named by its number,
so the Booking agent's own texts, told as written (a suggestion's label and summary, a reason),
read against the picks shown. A limit passed is named by what its budget covers, in the words
of `coverage.words`, from the coverage carried in the limit itself, and never from a list of
budgets: no text numbers a budget. Every time is told in UTC, as the contract states it, with
"UTC" written beside it.
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime
from functools import singledispatch

from agentic_eda.contracts import EventContract
from travel_agency.events.booking import (
    ClarificationRequested,
    ItineraryApproved,
    Pick,
    ProposalReady,
    Suggestion,
    TripActionRefused,
    TripCreated,
    TripItem,
    TripItinerary,
    TripRequestRejected,
    Wish,
)
from travel_agency.events.destination import SuggestionPackReady
from travel_agency.events.planning import JourneyFlights, Money
from travel_agency.events.support import SupportTicketResolved

from . import coverage
from .messages import CodePart

STRENGTHS = {"must": ", a must", "important": "", "nice to have": ", nice to have"}
# A limit passed, by its end: the side of the limit the option stands on, and the limit's words.
ENDS = {"at_most": ("Over", "highest"), "at_least": ("Under", "lowest")}


# The call showing a fact's text in the model's window, named for the desk sending the fact. No
# tool of the agent's has one of these names.
SENDERS = {
    TripCreated: "booking_desk_update",
    TripRequestRejected: "booking_desk_update",
    ProposalReady: "booking_desk_update",
    ClarificationRequested: "booking_desk_update",
    ItineraryApproved: "booking_desk_update",
    TripActionRefused: "booking_desk_update",
    SuggestionPackReady: "destination_desk_update",
    SupportTicketResolved: "support_desk_update",
}


def part(fact: EventContract) -> CodePart:
    """The fact's text as a part of code's in its message, shown in the model's window as the
    result of a call of its desk's update, with the fact's type as the call's argument: both
    from the fact's class, never from its words."""
    return CodePart(
        tool=SENDERS[type(fact)], arguments={"event": type(fact).__name__}, text=told(fact)
    )


@singledispatch
def told(fact: EventContract) -> str:
    """The text telling the fact to the customer."""
    raise TypeError(f"{type(fact).__name__} is not a fact told to the customer")


@told.register
def _(fact: TripCreated) -> str:
    """The trip's reference, and the wishes as the Booking agent read them: no earlier message
    showed the customer the items' numbers, so each item is told with its own words."""
    lines = [
        f"Your trip is open, under the reference {fact.trip_reference}. Its options follow "
        "once they are planned, or a question where none is found."
    ]
    if fact.wishes:
        names = {party.party: party.name for party in fact.requirements.parties}
        items = {item.item: item for item in fact.requirements.items}
        lines.append("The wishes as we read them:")
        lines += [wish_line(wish, names, items) for wish in fact.wishes]
    return "\n".join(lines)


@told.register
def _(fact: TripRequestRejected) -> str:
    return f"Your trip could not be opened: {fact.reason.rstrip('.')}."


@told.register
def _(fact: ProposalReady) -> str:
    count = len(fact.itineraries)
    lines = [
        f"Proposal {fact.proposal_reference} is ready, with {count} "
        f"option{'s' if count > 1 else ''}."
    ]
    for option in fact.itineraries:
        lines += ["", *option_lines(option)]
    if fact.suggestions:
        lines += ["", *suggestion_lines(fact.suggestions)]
    return "\n".join(lines)


@told.register
def _(fact: ClarificationRequested) -> str:
    lines = [f"A question about your trip: {fact.question}"]
    if fact.suggestions:
        lines += suggestion_lines(fact.suggestions)
    return "\n".join(lines)


@told.register
def _(fact: ItineraryApproved) -> str:
    return (
        f"Your selection is recorded: option {fact.rank} of proposal {fact.proposal_reference}. "
        "Nothing is reserved yet."
    )


@told.register
def _(fact: TripActionRefused) -> str:
    return f"Your request about the trip was refused: {fact.reason.rstrip('.')}."


@told.register
def _(fact: SuggestionPackReady) -> str:
    if not fact.themes:
        return "No destination ideas were found this time."
    lines = ["Some ideas for your trip:"]
    lines += [
        f"- {theme.title}: {theme.destination}, about {theme.estimated_budget_usd:,} USD. "
        f"{theme.highlights}"
        for theme in fact.themes
    ]
    return "\n".join(lines)


@told.register
def _(fact: SupportTicketResolved) -> str:
    return f"Support answered your request: {fact.resolution}"


# --- a new trip's wishes


def wish_line(wish: Wish, names: dict[int, str], items: dict[int, TripItem]) -> str:
    """One wish: its words as the fact holds them, its strength where it is a must or nice to
    have, the names of the parties asking it, and where it applies. A party or an item missing
    from the requirements is named by its number: a fact of another writer, never one of the
    Booking agent's."""
    asking = joined([names.get(number, f"party {number}") for number in wish.asked_by])
    if wish.applies_to.kind == "trip":
        where = "the whole trip"
    else:
        where = joined([item_words(number, items) for number in sorted(set(wish.applies_to.items))])
    return f'- "{wish.words}"{STRENGTHS[wish.strength]}, asked by {asking}, for {where}'


def item_words(number: int, items: dict[int, TripItem]) -> str:
    """An item by its number and its words, written from the requirements: a stay by its city
    and its dates, flights by each journey's origin, destination and date."""
    item = items.get(number)
    if item is None:
        return f"item {number}"
    return an_item(item)


def an_item(item: TripItem) -> str:
    """An item for the customer: "item 2 (a stay in LIS from 10 March 2027 to 14 March 2027)",
    or "item 1 (flights from NYC to LIS on 10 March 2027, then from LIS to NYC on 17 March
    2027)"."""
    number = item.item
    wanted = item.wanted
    if wanted.kind == "stay":
        said = f"a stay in {wanted.city} from {day(wanted.check_in)} to {day(wanted.check_out)}"
    else:
        said = "flights " + ", then ".join(
            f"from {j.origin} to {j.destination} on {day(j.departure_date)}"
            for j in wanted.journeys
        )
    return f"item {number} ({said})"


# --- a proposal's options, and the suggestions of a proposal or a question


def option_lines(option: TripItinerary) -> list[str]:
    """An option: its label and total, its rationale, each pick under its item's number with
    the likings not met by its fare, the wishes not met, every soft limit passed, and the
    validity of its offers, naming the items quoted where an item has no quote."""
    lines = [
        f"Option {option.rank}: {option.label}, {money(option.total)}.",
        f"  {option.rationale}",
    ]
    for pick in option.picks:
        lines.append(f"  {pick_words(pick)}")
        if pick.fare.breaks:
            lines.append(f"    does not meet: {'; '.join(pick.fare.breaks)}")
    if option.gives_up:
        lines.append(f"  Wishes not met: {'; '.join(option.gives_up)}.")
    for broken in option.broken_limits:
        side, end = ENDS[broken.end]
        lines.append(
            f"  {side} the soft {end} total of {money(broken.limit)} on "
            f"{coverage.words(broken.covers)}, by {money(broken.by)}."
        )
    held = valid_until(option.picks)
    if held is not None:
        quoted = [pick.item for pick in option.picks if valid_until([pick]) is not None]
        whose = "" if len(quoted) == len(option.picks) else f" of {numbered(quoted)}"
        lines.append(f"  Prices{whose} held until {moment(held)}.")
    return lines


def pick_words(pick: Pick) -> str:
    """One pick under its item's number: the hotel on its dates, or each journey's flights."""
    offered, fare = pick.offered, pick.fare
    if offered.kind == "stay":
        rooms = f"{offered.rooms} {fare.room} room{'s' if offered.rooms > 1 else ''}"
        stars = f"{offered.stars} star{'s' if offered.stars != 1 else ''}"
        return (
            f"item {pick.item}: {offered.hotel}, {stars}, in {offered.city} from "
            f"{day(offered.check_in)} to {day(offered.check_out)}, {rooms}, {fare.rate_plan} "
            f"({fare.cancellation}), {money(fare.total)}"
        )
    journeys = "; ".join(journey_words(journey) for journey in offered.journeys)
    return f"item {pick.item}: flights for {money(fare.total)}: {journeys}"


def journey_words(journey: JourneyFlights) -> str:
    first, last = journey.segments[0], journey.segments[-1]
    stops = len(journey.segments) - 1
    how = "nonstop" if stops == 0 else f"{stops} stop{'s' if stops > 1 else ''}"
    flights = ", ".join(f"{segment.carrier}{segment.number}" for segment in journey.segments)
    return (
        f"{first.origin} {clock(first.departs)} to {last.destination} {clock(last.arrives)}, "
        f"{how} ({flights})"
    )


def valid_until(picks: Sequence[Pick]) -> datetime | None:
    """The earliest end of validity among the offers of the picks, or None where none is
    quoted."""
    ends = []
    for pick in picks:
        fare = pick.fare
        if fare.kind == "flights":
            offers = [ticket.offer for ticket in fare.tickets]
        else:
            offers = [fare.offer]
        ends += [offer.valid_until for offer in offers if offer is not None]
    return min(ends, default=None)


def suggestion_lines(suggestions: Sequence[Suggestion]) -> list[str]:
    """The suggestions by their number in the list, each with the label and the summary as the
    Booking agent wrote them."""
    lines = ["Suggestions:"]
    lines += [f"{n}. {each.label}: {each.summary}" for n, each in enumerate(suggestions, 1)]
    return lines


# --- words of amounts, days and times


def money(value: Money) -> str:
    return f"{value.amount:,.2f} {value.currency}"


def day(on: date) -> str:
    return f"{on.day} {on:%B %Y}"


def clock(at: datetime) -> str:
    """A flight's time in UTC: "10 March 08:00 UTC". A time with no zone is in UTC already."""
    at = at.astimezone(UTC) if at.tzinfo else at
    return f"{at.day} {at:%B %H:%M} UTC"


def moment(at: datetime) -> str:
    """A moment in UTC: "3 February 2027 at 12:00 UTC"."""
    at = at.astimezone(UTC)
    return f"{at.day} {at:%B %Y} at {at:%H:%M} UTC"


def numbered(items: list[int]) -> str:
    """Items by their numbers: "item 1", "items 1 and 2"."""
    return f"item {items[0]}" if len(items) == 1 else "items " + joined([str(n) for n in items])


def joined(words: list[str]) -> str:
    """Words joined as a list is read: "a", "a and b", "a, b and c"."""
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + f" and {words[-1]}"
