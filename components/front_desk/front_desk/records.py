"""The records written by code, and the fields of each request sent (design 06, `FrontDesk` Tool
Contracts, Records, and the Fields of a Request Sent).

A record is written for four things alone, each from the real object and never from words: a
fact of another desk told when no turn runs (`fact_received`), the pending choice (a choice
awaiting, sent, or ended, each staged by the selection's state, `selection.py`), a turn at the
limit of model requests or refused by the model's route as a request (`turn_failed`), and a new
trip or a change sent by a turn, or a suggestion taken reopening an approved trip
(`request_sent`, its parts written by `shown.py` from the staging tool's answer). Each writer
returns the fields of the record's `Message`, its `content` the parts as joined by code. A
request passed on by a staging tool is marked by the turn's `agent` entry, which holds one
`SentRequest` for it, from the request's class and typed fields.

`SHOWN` classifies each `str` field of the eight facts, of the option restated, and of the six
classes of request a turn publishes, in one of four classes. A typed value is constrained by its
schema (an enumeration, a `Literal`, a pattern): the contracts hold every code to its pattern (a
city, an airport, a currency, a carrier, a flight number), and a test reads each typed field's
schema. A supplier's value is copied by code from a supplier's system and written by no model and no
customer (a hotel, a room, a rate plan and its terms): it stands in code's own text on one line,
each of its line breaks replaced by a space, and a test holds the reviewed list of them. A quoted
value is a text of a model or a customer, shown only in a part of its own naming its source: the
desk of the fact holding it, or the request, for a party's name in the record of what was sent. A
field not shown stands in no record: a reference is written from the fact's trip id and proposal
number, never from the fact's text of it, and a record holds the two beside it (`subject`), for a
reader to take them from the fields. A test reads every `str` field of the classes against the
table.
"""

from typing import Literal

from agentic_eda.contracts import EventContract, binding_of
from travel_agency.events.booking import (
    ClarificationRequested,
    ItineraryApproved,
    NamedParty,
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
from travel_agency.events.customer import SENT_TO, Desk, Form, RequestSent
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

# Each `str` field of the eight facts, of the option restated and of the six requests, by its
# class and its name. A request's own text (its words about wishes, its reason, the matter of
# help) stands in no record: the record of what was sent shows a request's typed content and
# its parties' names alone.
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
    (NamedParty, "name"): QUOTED,  # of a wish given up, as `Wish.words` is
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
    (TripRequested, "conversation_id"): NOT_SHOWN,
    (TripRequested, "preferences"): NOT_SHOWN,
    (TripChangeRequested, "preferences"): NOT_SHOWN,
    (TripChangeRequested, "withdrawn_wishes"): NOT_SHOWN,
    (TripChangeRequested, "reason"): NOT_SHOWN,
    (ProposalRejectionRequested, "reason"): NOT_SHOWN,
    (InspirationRequested, "conversation_id"): NOT_SHOWN,
    (InspirationRequested, "origin"): NOT_SHOWN,
    (InspirationRequested, "preferences"): NOT_SHOWN,
    (SupportRequested, "ticket_id"): NOT_SHOWN,
    (SupportRequested, "summary"): NOT_SHOWN,
    (SupportRequested, "details"): NOT_SHOWN,
}

# A turn failed, at the limit of ten model requests or refused by the model's route as a request:
# nothing staged by the turn is sent, since a part of a message's requests sent without the rest
# is harder for the customer to mend than nothing.
# The text speaks of one message, or of several, as the turn answered.
AT_THE_LIMIT = {
    "one": "Sorry, your message could not be handled this time, and nothing was passed on. "
    "Please say it again.",
    "several": "Sorry, your messages could not be handled this time, and nothing was passed "
    "on. Please say them again.",
}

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


def subject(trip_id: int | None, proposal: int | None = None) -> dict:
    """The fields of a record naming its trip or its proposal: the trip's id, the proposal's
    number, and the reference written from them; none for a record of no trip."""
    if trip_id is None:
        return {}
    if proposal is None:
        return {"trip_id": trip_id, "reference": trip_reference(trip_id)}
    named = proposal_reference(trip_id, proposal)
    return {"trip_id": trip_id, "proposal": proposal, "reference": named}


def subject_of(fact: EventContract) -> dict:
    """The fields naming the trip or the proposal of a fact, from its trip id and proposal
    number; none for a fact of no trip, each named. A class named nowhere here raises, so a fact
    added later names its trip or is named as of none."""
    match fact:
        case ProposalReady() | ItineraryApproved():
            return subject(fact.trip_id, fact.proposal)
        case TripCreated() | ClarificationRequested() | TripActionRefused():
            return subject(fact.trip_id)
        case SupportTicketResolved():  # of a trip, or of none
            return subject(fact.trip_id)
        case TripRequestRejected() | SuggestionPackReady():
            return {}  # a fact of no trip
    raise TypeError(f"no reference is named for a {type(fact).__name__}")


def fact_received(fact: EventContract, event_id: str, form: Form) -> dict:
    """The record of a fact of another desk told on the channel of the Front Desk's reply in the
    fact's workflow, in that channel's form, naming the event consumed: its type, from the fact's
    class, and its id. The other records take no form: what the customer confirms or corrects is
    written in full on every channel."""
    return written(
        "fact_received",
        notifications.told(fact, form),
        event_type=binding_of(fact).type,
        event_id=event_id,
        desk=DESKS[type(fact)],
        **subject_of(fact),
    )


def choice_awaiting(restated: "selection.Restated") -> dict:
    """The record of a choice awaiting the customer's confirmation: the option restated from the
    proposal's own fields as `TripsView` returns them. An option with its prices held until the
    restatement's time or earlier is told as expired. The option stands in full on every channel,
    since the customer commits to every pick and date of it, and the ask is the record's last
    part."""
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
    writing.line("").ask(CONFIRMING, "confirm_choice")
    of = subject(restated.trip_id, restated.proposal)
    return written("choice_awaiting", writing.parts, rank=restated.rank, **of)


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
        awaiting_seq=awaiting_seq,
        **subject(chosen.trip_id, chosen.proposal),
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
    awaiting_seq: int | None,
    by: "selection.Restated | None",
) -> dict:
    """The record of a choice ended unsent: replaced by another choice, or followed by a later
    entry. It speaks of this choice alone, since the same turn may pass another request on.
    `awaiting_seq` is the `seq` of the record of the choice awaiting, None for a choice
    replaced in the turn setting it; `by` is the choice replacing it, None after a later entry.
    Its cause and its text are both read from `by`, so the field cannot tell one ending and the
    text another: for the same option, named again in the turn, the record asks for no naming
    again."""
    cause: Cause = "later_entry" if by is None else "replaced"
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
    of = subject(choice.trip_id, choice.proposal)
    return written("choice_ended", parts, awaiting_seq=awaiting_seq, cause=cause, **of)


def request_sent(parts: list[Part], trip_id: int | None) -> dict:
    """The record of what was sent: a new trip, a change, or a suggestion taken reopening an
    approved trip, its parts written by `shown` from the staging tool's answer, naming its trip
    by the request's trip id, and none for a new trip. No event: the `sent` item of the turn's
    `agent` entry names it."""
    return written("request_sent", parts, **subject(trip_id))


def turn_failed(answers: list[int]) -> dict:
    """The record of a turn ended at the limit of model requests, or by a request refused by the
    model's route as a request, naming the `seq` of each message of the customer answered by it,
    its text chosen by their number."""
    text = AT_THE_LIMIT["one" if len(answers) == 1 else "several"]
    return written("turn_failed", [Part(text=text)], answers=answers)


def sent_item(request: EventContract, kind: RequestSent, event_id: str) -> SentRequest:
    """The fields of a request sent by a staging tool: its kind, as the tool staged it, the desk
    of that kind in the customer context's contracts (`SENT_TO`), and its reference, from the
    request's typed fields."""
    desk, asked, named = requested(request, kind)
    return SentRequest(
        desk=desk,
        request=asked,
        reference=named,
        event_type=binding_of(request).type,
        event_id=event_id,
    )


def requested(request: EventContract, kind: RequestSent) -> tuple[Desk, RequestSent, str | None]:
    """The desk, the kind and the reference of a request staged by a staging tool, read by the
    `sent` item and by the tool's answer alike. The reference is read from the request's typed
    fields; a class sent by no staging tool raises."""
    match request:
        case TripRequested() | InspirationRequested():
            named = None
        case TripChangeRequested():
            named = trip_reference(request.trip_id)
        case ProposalRejectionRequested():
            named = proposal_reference(request.trip_id, request.proposal)
        case SupportRequested():
            named = None if request.trip_id is None else trip_reference(request.trip_id)
        case _:
            raise TypeError(f"no staging tool sends a {type(request).__name__}")
    return SENT_TO[kind], kind, named
