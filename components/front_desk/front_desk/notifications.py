"""Code's text for each of the eight facts told to the customer, with no model, written as the
parts of a record (`messages.Part`).

A record's own parts are written from typed values and a supplier's values alone: references,
numbers, dates, amounts, codes held to their pattern by the contract (a city, an airport, a
currency, a carrier, a flight number), enumerated values, code's sentences, and a supplier's
hotel, room, rate plan and terms, copied by code from the supplier's system and written on one
line (`one_line`). Every text of a model or a customer shown (a wish's words, a party's name, an
option's label and rationale, the likings broken, a suggestion's label and summary, a
question, a reason, an idea, a resolution) is a part of its own, on one line, or, for a wish
not met by an option, one part with the names of the parties left without it, naming the desk
sending the fact: the desk is set here from the fact's class, never from words. A line of
code's names the desk once, above its texts (`Told.from_desk`): once in a record, and in a
proposal once in each option and once above the suggestions. A wish or a liking not met holds
its mark in a field of its part (`wish`), its words as the fact holds them. `records.SHOWN`
classifies each `str` field of the facts.

A text names a trip by its reference and a proposal by its proposal reference, written from the
fact's trip id and proposal number, and holds no id: no trip's, request's, ticket's or wish's.
An item is named by its number, so the Booking agent's own texts, quoted as written, read
against the picks shown. In a brief record (`Form.records`) each option of a proposal is told
with no rationale, no pick and no validity of its prices (`Told.detail`), and everything else is
told as in full. A limit passed is named by what its budget covers, in the words of
`coverage.words`, from the coverage carried in the limit itself, and never from a list of
budgets: no text numbers a budget. Every time is told in UTC, as the contract states it, with
"UTC" written beside it.
"""

from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from functools import singledispatch

from agentic_eda.contracts import EventContract
from travel_agency.event_types import (
    OPTION_SELECTION_REQUESTED,
    PROPOSAL_REJECTION_REQUESTED,
    TRIP_CHANGE_REQUESTED,
)
from travel_agency.events.booking import (
    ClarificationRequested,
    GivenUp,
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
from travel_agency.events.customer import Ask, Form, WishShown
from travel_agency.events.destination import SuggestionPackReady
from travel_agency.events.planning import JourneyFlights, Money
from travel_agency.events.support import SupportTicketResolved
from travel_agency.reference import proposal_reference, trip_reference

from . import coverage
from .messages import Desk, Part, Source

STRENGTHS = {"must": ", a must", "important": "", "nice to have": ", nice to have"}
# A limit passed, by its end: the side of the limit the option stands on, and the limit's words.
ENDS = {"at_most": ("Over", "highest"), "at_least": ("Under", "lowest")}

# The desk sending each fact, set from its class: the source of each free text quoted from it.
DESKS: dict[type, Desk] = {
    TripCreated: "booking_desk",
    TripRequestRejected: "booking_desk",
    ProposalReady: "booking_desk",
    ClarificationRequested: "booking_desk",
    ItineraryApproved: "booking_desk",
    TripActionRefused: "booking_desk",
    SuggestionPackReady: "destination_desk",
    SupportTicketResolved: "support_desk",
}

# Code's line naming the desk of the texts below it.
FROM: dict[Desk, str] = {
    "booking_desk": "From the booking desk:",
    "destination_desk": "From the destination desk:",
    "support_desk": "From the support desk:",
}

# The request refused, in a refusal's record, by the refusal's `request_type`: none for a
# refusal published before the field.
REFUSED = {
    OPTION_SELECTION_REQUESTED: "choice of an option for trip",
    PROPOSAL_REJECTION_REQUESTED: "rejection of a proposal of trip",
    TRIP_CHANGE_REQUESTED: "change of trip",
    None: "request about trip",
}


class Told:
    """A record's text, built in order: code's lines, joined into one part where they follow
    each other, and each free text quoted from `desk` as a part of its own, on one line. The
    record of what was sent quotes its parties' names from the request (`shown.py`). A record is
    written in full unless `brief` is given: what the customer confirms or corrects (a choice
    restated, a request sent) is written in full on every channel."""

    def __init__(self, desk: Source, brief: bool = False) -> None:
        self.desk = desk
        self.brief = brief
        self.parts: list[Part] = []

    def line(self, *lines: str) -> "Told":
        for each in lines:
            if self.parts and self.parts[-1].quoted_from is None and self.parts[-1].ask is None:
                self.parts[-1] = Part(text=f"{self.parts[-1].text}\n{each}")
            else:
                self.parts.append(Part(text=each))
        return self

    def from_desk(self) -> "Told":
        """Code's line naming the desk, once above the desk's texts."""
        return self.line(FROM[self.desk])

    def quoted(self, *texts: str, wish: WishShown | None = None) -> "Told":
        """Each text of the desk's, on one line, as a part of its own; with `wish`, the words of
        a wish not met."""
        for text in texts:
            self.parts.append(Part(text=one_line(text), quoted_from=self.desk, wish=wish))
        return self

    def ask(self, text: str, ask: Ask) -> "Told":
        """Code's words asking the customer for an answer, a part of its own joined to no line, so
        a channel finds the ask by its field and may word it in its own form."""
        self.parts.append(Part(text=text, ask=ask))
        return self

    def detail[T](self, write: Callable[[T, "Told"], None], of: T) -> "Told":
        """What a brief record leaves out, written by `write` in a full record alone."""
        if not self.brief:
            write(of, self)
        return self


def one_line(text: str) -> str:
    """A text on one line: each of its line breaks, of any kind, replaced by a space."""
    return " ".join(text.splitlines())


def told(fact: EventContract, form: Form) -> list[Part]:
    """The parts of the record telling the fact to the customer, in the form of the channel telling
    it."""
    if type(fact) not in DESKS:
        raise TypeError(f"{type(fact).__name__} is not a fact told to the customer")
    writing = Told(DESKS[type(fact)], brief=form.records == "brief")
    tell(fact, writing)
    return writing.parts


@singledispatch
def tell(fact: EventContract, writing: Told) -> None:
    raise TypeError(f"{type(fact).__name__} is not a fact told to the customer")


@tell.register
def _(fact: TripCreated, writing: Told) -> None:
    """The trip's reference, and the wishes as the Booking agent read them: no earlier message
    showed the customer the items' numbers, so each item is told with its dates and its city or
    airports."""
    writing.line(
        f"Your trip is open, under the reference {trip_reference(fact.trip_id)}. Its options "
        "follow once they are planned, or a question where none is found."
    )
    if fact.wishes:
        names = {party.party: party.name for party in fact.requirements.parties}
        items = {item.item: item for item in fact.requirements.items}
        writing.line("The wishes as we read them:").from_desk()
        for wish in fact.wishes:
            wish_parts(wish, names, items, writing)


@tell.register
def _(fact: TripRequestRejected, writing: Told) -> None:
    writing.line("Your trip could not be opened:").from_desk().quoted(fact.reason)


@tell.register
def _(fact: ProposalReady, writing: Told) -> None:
    count = len(fact.itineraries)
    writing.line(
        f"Proposal {proposal_reference(fact.trip_id, fact.proposal)} is ready, with {count} "
        f"option{'s' if count > 1 else ''}."
    )
    for option in fact.itineraries:
        writing.line("")
        option_parts(option, writing)
    if fact.suggestions:
        writing.line("").from_desk()
        suggestion_parts(fact.suggestions, writing)


@tell.register
def _(fact: ClarificationRequested, writing: Told) -> None:
    writing.line("A question about your trip:").from_desk().quoted(fact.question)
    if fact.suggestions:
        suggestion_parts(fact.suggestions, writing)


@tell.register
def _(fact: ItineraryApproved, writing: Told) -> None:
    named = proposal_reference(fact.trip_id, fact.proposal)
    writing.line(
        f"Your selection is recorded: option {fact.rank} of proposal {named}. "
        "Nothing is reserved yet."
    )


@tell.register
def _(fact: TripActionRefused, writing: Told) -> None:
    """The trip by its reference and the request refused, by the refusal's own fields."""
    refused = REFUSED[fact.request_type]
    writing.line(f"Your {refused} {trip_reference(fact.trip_id)} was refused:")
    writing.from_desk().quoted(fact.reason)


@tell.register
def _(fact: SuggestionPackReady, writing: Told) -> None:
    if not fact.themes:
        writing.line("No destination ideas were found this time.")
        return
    writing.line("Some ideas for your trip:").from_desk()
    for theme in fact.themes:
        writing.line(f"- An idea, about {theme.estimated_budget_usd:,} USD:")
        writing.quoted(theme.title, theme.destination, theme.highlights)


@tell.register
def _(fact: SupportTicketResolved, writing: Told) -> None:
    writing.line("Support answered your request:").from_desk().quoted(fact.resolution)


# --- a new trip's wishes


def wish_parts(
    wish: Wish, names: dict[int, str], items: dict[int, TripItem], writing: Told
) -> None:
    """One wish: its strength where it is a must or nice to have, where it applies, its words as
    the fact holds them, and the names of the parties asking it. An item or a party missing from
    the requirements is named by its number alone: a fact of another writer, never one of the
    Booking agent's."""
    if wish.applies_to.kind == "trip":
        where = "the whole trip"
    else:
        where = joined([item_words(number, items) for number in sorted(set(wish.applies_to.items))])
    writing.line(f"- A wish{STRENGTHS[wish.strength]}, for {where}:").quoted(wish.words)
    writing.line("  asked by:")
    for number in wish.asked_by:
        if number in names:
            writing.quoted(names[number])
        else:
            writing.line(f"  party {number}")


def item_words(number: int, items: dict[int, TripItem]) -> str:
    """An item by its number and, where the requirements hold it, its dates and codes."""
    item = items.get(number)
    return f"item {number}" if item is None else an_item(item)


def an_item(item: TripItem) -> str:
    """An item for the customer, from its typed values: "item 2 (a stay in LIS from 10 March
    2027 to 14 March 2027)", or "item 1 (flights from NYC to LIS on 10 March 2027, then from LIS
    to NYC on 17 March 2027)"."""
    wanted = item.wanted
    if wanted.kind == "stay":
        said = f"a stay in {wanted.city} from {day(wanted.check_in)} to {day(wanted.check_out)}"
    else:
        said = "flights " + ", then ".join(
            f"from {j.origin} to {j.destination} on {day(j.departure_date)}"
            for j in wanted.journeys
        )
    return f"item {item.item} ({said})"


# --- a proposal's options, and the suggestions of a proposal or a question


def option_parts(option: TripItinerary, writing: Told) -> None:
    """An option: its total, then, under one line naming the desk, its label and its rationale,
    its picks, the wishes given up, every soft limit passed, and the validity of its offers. In
    brief, the rationale, the picks and the validity are left out."""
    writing.line(f"Option {option.rank}: {money(option.total)}.")
    writing.from_desk().quoted(option.label)
    writing.detail(rationale_parts, option.rationale).detail(pick_parts, option.picks)
    given_up_parts(option.gives_up, writing)
    for broken in option.broken_limits:
        side, end = ENDS[broken.end]
        writing.line(
            f"  {side} the soft {end} total of {money(broken.limit)} on "
            f"{coverage.words(broken.covers)}, by {money(broken.by)}."
        )
    writing.detail(validity_parts, option.picks)


def rationale_parts(rationale: str, writing: Told) -> None:
    writing.quoted(rationale)


def pick_parts(picks: Sequence[Pick], writing: Told) -> None:
    """Each pick under its item's number, with the likings not met by its fare."""
    for pick in picks:
        writing.line(f"  - {pick_words(pick)}")
        if pick.fare.breaks:
            writing.line(f"  item {pick.item} does not meet:")
            writing.quoted(*pick.fare.breaks, wish="not_met")


def validity_parts(picks: Sequence[Pick], writing: Told) -> None:
    """The earliest end of validity of the picks' offers, naming the items quoted where an item
    has no quote; nothing where none is quoted."""
    held = valid_until(picks)
    if held is not None:
        quoted = [pick.item for pick in picks if valid_until([pick]) is not None]
        whose = "" if len(quoted) == len(picks) else f" of {numbered(quoted)}"
        writing.line(f"  Prices{whose} held until {moment(held)}.")


def given_up_parts(entries: Sequence[GivenUp], writing: Told) -> None:
    """The wishes not met by an option, each one part of the desk's: the wish's words, and in
    brackets the name (never the number) of every party left without it, all from the entry's
    own fields."""
    if entries:
        writing.line("  Wishes not met by this option:")
    for entry in entries:
        names = joined([party.name for party in entry.parties])
        writing.quoted(f"{entry.wish.words} (for {names})", wish="not_met")


def pick_words(pick: Pick) -> str:
    """One pick under its item's number, in code's line: the hotel on its dates, with its room,
    rate plan and terms, each a supplier's value on one line; or each journey's flights."""
    offered, fare = pick.offered, pick.fare
    if offered.kind == "stay":
        room = one_line(fare.room)
        rooms = f"{offered.rooms} {room} room{'s' if offered.rooms > 1 else ''}"
        stars = f"{offered.stars} star{'s' if offered.stars != 1 else ''}"
        return (
            f"item {pick.item}: {one_line(offered.hotel)}, {stars}, in {offered.city} from "
            f"{day(offered.check_in)} to {day(offered.check_out)}, {rooms}, "
            f"{one_line(fare.rate_plan)} ({one_line(fare.cancellation)}), {money(fare.total)}"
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


def suggestion_parts(suggestions: Sequence[Suggestion], writing: Told) -> None:
    """The suggestions by their number in the list, each with the label and the summary as the
    Booking agent wrote them."""
    writing.line("Suggestions:")
    for n, each in enumerate(suggestions, 1):
        writing.line(f"{n}.").quoted(each.label, each.summary)


# --- words of amounts, days and times


def money(value: Money) -> str:
    """An amount with its currency: "1,490.00 USD"."""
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
