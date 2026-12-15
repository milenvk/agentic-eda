"""The records written by code, and the fields of each request sent (design 06, `FrontDesk` Tool
Contracts, Records, and the Fields of a Request Sent).

A record is written for three things alone, each from the real object and never from words: a
fact of another desk told when no turn runs (`fact_received`), the pending choice (a choice
awaiting, sent, or ended, each staged by the selection's state, `selection.py`), and a turn at
the limit of model requests (`turn_failed`). Each writer returns the fields of the record's
`Message`, its `content` the parts as joined by code. A request passed on by a staging tool has
no record: the turn's `agent` entry holds one `SentRequest` for it, from the request's class and
typed fields.

`SHOWN` classifies each `str` field of the eight facts, and of the option restated, in one of
four classes. A typed value is constrained by its schema (an enumeration, a `Literal`, a
pattern): the contracts hold every code to its pattern (a city, an airport, a currency, a
carrier, a flight number), and a test reads each typed field's schema. A supplier's value is
copied by code from a supplier's system and written by no model and no customer (a hotel, a
room, a rate plan and its terms): it stands in code's own text on one line, each of its line
breaks replaced by a space, and a test holds the reviewed list of them. A quoted value is a
text of a model or a customer, shown only in a part of its own naming its desk. A field not
shown stands in no record: a reference is written from the fact's trip id and proposal number,
never from the fact's text of it. A test reads every `str` field of the classes against the
table.
"""

from typing import Literal

from agentic_eda.contracts import EventContract, binding_of
from travel_agency.events.booking import (
    ClarificationRequested,
    ItineraryApproved,
    OptionSelectionRequested,
    Party,
    ProposalReady,
    ProposalRejectionRequested,
    Suggestion,
    TripActionRefused,
    TripChangeRequested,
    TripCreated,
    TripItinerary,
    TripRequested,
    TripRequestRejected,
    Wish,
)
from travel_agency.events.customer import SENT_TO
from travel_agency.events.destination import (
    DestinationTheme,
    InspirationRequested,
    SuggestionPackReady,
)
from travel_agency.events.planning import (
    FareTicket,
    FlightSegment,
    FlightsFare,
    Money,
    Offer,
    OriginDestination,
    Stay,
    StayFare,
    StayWanted,
)
from travel_agency.events.support import SupportRequested, SupportTicketResolved
from travel_agency.reference import proposal_reference, trip_reference

from . import notifications, selection
from .customer import PendingSelection
from .messages import Part, SentRequest, joined
from .notifications import Told

TYPED, SUPPLIER, QUOTED, NOT_SHOWN = "typed", "supplier value", "quoted", "not shown"
DESKS = notifications.DESKS  # the desk sending each fact, set from its class

# Each `str` field of the eight facts and of the option restated, by its class and its name.
SHOWN: dict[tuple[type, str], str] = {
    (TripCreated, "trip_reference"): NOT_SHOWN,
    (TripCreated, "conversation_id"): NOT_SHOWN,
    (Party, "name"): QUOTED,
    (OriginDestination, "origin"): TYPED,
    (OriginDestination, "destination"): TYPED,
    (StayWanted, "city"): TYPED,
    (Money, "currency"): TYPED,
    (Wish, "id"): NOT_SHOWN,
    (Wish, "words"): QUOTED,
    (TripRequestRejected, "conversation_id"): NOT_SHOWN,
    (TripRequestRejected, "reason"): QUOTED,
    (ProposalReady, "proposal_reference"): NOT_SHOWN,
    (TripItinerary, "label"): QUOTED,
    (TripItinerary, "rationale"): QUOTED,
    (TripItinerary, "gives_up"): QUOTED,
    (FlightSegment, "carrier"): TYPED,
    (FlightSegment, "number"): TYPED,
    (FlightSegment, "origin"): TYPED,
    (FlightSegment, "destination"): TYPED,
    (Stay, "city"): TYPED,
    (Stay, "hotel"): SUPPLIER,
    (Stay, "area"): NOT_SHOWN,
    (Stay, "amenities"): NOT_SHOWN,
    (FareTicket, "fare_conditions"): NOT_SHOWN,
    (Offer, "supplier"): NOT_SHOWN,
    (Offer, "offer_id"): NOT_SHOWN,
    (FlightsFare, "breaks"): QUOTED,
    (StayFare, "room"): SUPPLIER,
    (StayFare, "rate_plan"): SUPPLIER,
    (StayFare, "cancellation"): SUPPLIER,
    (StayFare, "breaks"): QUOTED,
    (Suggestion, "label"): QUOTED,
    (Suggestion, "summary"): QUOTED,
    (Suggestion, "withdrawn_wishes"): NOT_SHOWN,
    (ClarificationRequested, "question"): QUOTED,
    (ItineraryApproved, "proposal_reference"): NOT_SHOWN,
    (TripActionRefused, "reason"): QUOTED,
    (SuggestionPackReady, "conversation_id"): NOT_SHOWN,
    (DestinationTheme, "title"): QUOTED,
    (DestinationTheme, "destination"): QUOTED,
    (DestinationTheme, "highlights"): QUOTED,
    (SupportTicketResolved, "ticket_id"): NOT_SHOWN,
    (SupportTicketResolved, "resolution"): QUOTED,
}

# A turn at the limit of ten model requests: nothing staged by the turn is sent, since a part of
# a message's requests sent without the rest is harder for the customer to mend than nothing.
AT_THE_LIMIT = (
    "Sorry, your message could not be handled this time, and nothing was passed on. "
    "Please say it again."
)

# The restatement's closing sentence speaks of this choice alone: a restating turn may pass on
# other requests, each marked on the turn's entry after the restatement.
CONFIRMING = (
    "Answer yes in your next message to pass this choice on to the booking desk. This choice "
    "is not passed on before then."
)


def written(record_type: str, parts: list[Part], **fields) -> dict:
    """The fields of a record's `Message`, beside those of every entry."""
    return {
        "kind": "record",
        "record_type": record_type,
        "parts": parts,
        "content": joined(parts),
        **fields,
    }


def reference_of(fact: EventContract) -> str | None:
    """The trip or proposal reference of a fact, written from its trip id and proposal number;
    None for a fact of no trip."""
    match fact:
        case ProposalReady() | ItineraryApproved():
            return proposal_reference(fact.trip_id, fact.proposal)
        case TripCreated() | ClarificationRequested() | TripActionRefused():
            return trip_reference(fact.trip_id)
        case SupportTicketResolved() if fact.trip_id is not None:
            return trip_reference(fact.trip_id)
    return None


def fact_received(fact: EventContract, event_id: str) -> dict:
    """The record of a fact of another desk told on the customer's channel, naming the event
    consumed: its type, from the fact's class, and its id."""
    return written(
        "fact_received",
        notifications.told(fact),
        event_type=binding_of(fact).type,
        event_id=event_id,
        reference=reference_of(fact),
    )


def choice_awaiting(restated: "selection.Restated") -> dict:
    """The record of a choice awaiting the customer's confirmation: the option restated from the
    proposal's own fields as `TripsView` returns them. An option with its prices held until the
    restatement's time or earlier is told as expired."""
    named = proposal_reference(restated.trip_id, restated.proposal)
    writing = Told("booking_desk")
    writing.line(f"Please confirm your choice: option {restated.rank} of proposal {named}.", "")
    notifications.option_parts(restated.option, writing)
    held = notifications.valid_until(restated.option.picks)
    if held is not None and held <= restated.at:
        writing.line(
            "",
            f"Its prices were held until {notifications.moment(held)}, and that time has "
            "passed: the booking desk refuses this option as it stands, and its answer tells "
            "you what follows.",
        )
    writing.line("", CONFIRMING)
    return written("choice_awaiting", writing.parts, reference=named, rank=restated.rank)


def choice_sent(chosen: PendingSelection, event_id: str, awaiting_seq: int) -> dict:
    """The record of a choice passed on, naming the request published for it,
    `booking.OptionSelectionRequested`, and the record of the choice awaiting, answered by it."""
    named = proposal_reference(chosen.trip_id, chosen.proposal)
    parts = [
        Part(
            text=f"Passed on to the booking desk: your choice of option {chosen.rank} of "
            f"proposal {named}."
        )
    ]
    return written(
        "choice_sent",
        parts,
        event_type=binding_of(OptionSelectionRequested).type,
        event_id=event_id,
        reference=named,
        awaiting_seq=awaiting_seq,
    )


# Why a choice ended unsent: replaced by another choice in a turn, or followed by a
# customer-facing entry of a later activation.
Cause = Literal["replaced", "later_entry"]

NOT_PASSED_ON = "This choice was not passed on to the booking desk."
NAME_IT_AGAIN = "To choose this option, name it again."

# Each ending, after the choice's option in the record's text: a later entry, a newer choice
# of another option, or the same option named again in the turn, with no request to name it
# again.
ENDED = {
    "later_entry": f". {NOT_PASSED_ON} {NAME_IT_AGAIN}",
    "another": f", replaced by a newer choice. {NOT_PASSED_ON} {NAME_IT_AGAIN}",
    "same": f", replaced by the same choice, made again. {NOT_PASSED_ON}",
}


def choice_ended(
    choice: "PendingSelection | selection.Restated",
    cause: Cause,
    awaiting_seq: int | None,
    by: "selection.Restated | None",
) -> dict:
    """The record of a choice ended unsent: replaced by another choice, or followed by a later
    entry. It speaks of this choice alone, since the same turn may pass another request on.
    `awaiting_seq` is the `seq` of the record of the choice awaiting, None for a choice
    replaced in the turn setting it; `by` is the choice replacing it, None after a later entry.
    The text is chosen by whether `by` names the same option: for the same option, named again
    in the turn, the record asks for no naming again."""
    named = proposal_reference(choice.trip_id, choice.proposal)
    option = (choice.trip_id, choice.proposal, choice.rank)
    ending = "later_entry" if by is None else "another"
    if by is not None and (by.trip_id, by.proposal, by.rank) == option:
        ending = "same"
    parts = [
        Part(
            text=f"No longer awaiting your yes: your choice of option {choice.rank} of proposal "
            f"{named}{ENDED[ending]}"
        )
    ]
    return written("choice_ended", parts, reference=named, awaiting_seq=awaiting_seq, cause=cause)


def turn_failed() -> dict:
    """The record of a turn ended at the limit of model requests."""
    return written("turn_failed", [Part(text=AT_THE_LIMIT)])


def sent_item(request: EventContract, event_id: str, taken: bool = False) -> SentRequest:
    """The fields of a request sent by a staging tool, from its class and its typed fields; a
    change is a suggestion taken where `take_suggestion` staged it (`taken`). The desk is the
    request's in the customer context's contracts (`SENT_TO`)."""
    match request:
        case TripRequested():
            asked, named = "new_trip", None
        case TripChangeRequested():
            asked = "suggestion_taken" if taken else "trip_change"
            named = trip_reference(request.trip_id)
        case ProposalRejectionRequested():
            asked = "proposal_rejection"
            named = proposal_reference(request.trip_id, request.proposal)
        case InspirationRequested():
            asked, named = "ideas", None
        case SupportRequested():
            asked = "help"
            named = None if request.trip_id is None else trip_reference(request.trip_id)
        case _:
            raise TypeError(f"no staging tool sends a {type(request).__name__}")
    return SentRequest(
        desk=SENT_TO[asked],
        request=asked,
        reference=named,
        event_type=binding_of(request).type,
        event_id=event_id,
    )
