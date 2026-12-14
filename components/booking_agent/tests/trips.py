"""Builders for the Trip's tests: requests and answers as events, with the attributes given
by an activator, and the trip at each step. Today is 1 February 2027 on the Trip's
clock, and the trips of `conftest` travel in March 2027."""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta

from agentic_eda.envelope import ContextAttributes
from booking_agent.trip import Option, Plan, ReadWish, Trip
from conftest import fare_of_stay, stayed, usd
from travel_agency.events.booking import (
    OptionSelectionRequested,
    ProposalRejectionRequested,
    TripChangeRequested,
    TripRequested,
    TripRequirements,
)
from travel_agency.events.planning import (
    Alternative,
    Offer,
    PlanProposed,
    PlanRequested,
)

CUSTOMER = 1
STATED = datetime(2027, 2, 1, 9, 30, tzinfo=UTC)  # the time of a request, as its event states it
NOW = datetime(2027, 2, 1, 12, 0, tzinfo=UTC)  # the Trip's clock in the tests
LATER = NOW + timedelta(days=1)  # an offer's validity, well after the Trip's clock


def attributes(event_type: str, id: str, at: datetime = STATED) -> ContextAttributes:
    return ContextAttributes(id=id, type=event_type, source="Script", time=at)


def requested(
    requirements: TripRequirements,
    *,
    preferences: str = "",
    written_by: int | None = None,
    customer: int = CUSTOMER,
    at: datetime = STATED,
    id: str = "request-1",
) -> TripRequested:
    """A customer's request for a trip, with the parties' words, as the activator hands it over."""
    return TripRequested(
        **requirements.model_dump(),
        conversation_id="conversation-1",
        customer_id=customer,
        preferences=preferences,
        written_by=written_by,
        attributes_=attributes("booking.TripRequested", id, at),
    )


def change_requested(
    trip: Trip,
    requirements: TripRequirements,
    *,
    revision: int | None = None,
    preferences: str = "",
    withdrawn: Sequence[str] = (),
    written_by: int | None = None,
    reason: str = "a change",
    customer: int = CUSTOMER,
    at: datetime = STATED,
    id: str = "change",
) -> TripChangeRequested:
    """A request to change the trip, composed from the revision in force unless told: no new
    words and no wish withdrawn unless told."""
    return TripChangeRequested(
        trip_id=trip.trip_id,
        customer_id=customer,
        requirements=requirements,
        requirements_revision=trip.requirements_revision if revision is None else revision,
        preferences=preferences,
        withdrawn_wishes=list(withdrawn),
        written_by=written_by,
        reason=reason,
        attributes_=attributes("booking.TripChangeRequested", id, at),
    )


def answered(request: PlanRequested, *alternatives: Alternative) -> PlanProposed:
    """The Planner's answer to a plan request, with an alternative of a stay when none is given."""
    if not alternatives:
        alternatives = (stayed(STATED.date(), STATED.date() + timedelta(days=1), [100]),)
    return PlanProposed(
        trip_id=request.trip_id,
        item=request.item,
        request_id=request.request_id,
        alternatives=list(alternatives),
    )


def quoted_stay(valid_until: datetime) -> Alternative:
    """An alternative of a stay with one fare, its offer valid until the time given."""
    offer = Offer(supplier="hotels", offer_id="h-1", price=usd(100), valid_until=valid_until)
    alternative = stayed(STATED.date(), STATED.date() + timedelta(days=1), [100])
    fare = fare_of_stay(100).model_copy(update={"offer": offer})
    return alternative.model_copy(update={"fares": [fare]})


def opened(
    requirements: TripRequirements, wishes: Sequence[ReadWish] | None = None, trip_id: int = 1
) -> tuple[Trip, list[PlanRequested]]:
    """A trip opened on a request and planned: the request states the words of the wishes given,
    in one text, and the scoping turn, where the words call for one, answers with those wishes."""
    words = "; ".join(wish.wish for wish in wishes or [])
    trip = Trip(trip_id=trip_id)
    trip.open(requested(requirements, preferences=words))
    if trip.scoping_due:
        trip.scope(list(wishes or []))
    return trip, trip.request_planning()


def answer_all(trip: Trip, requests: Sequence[PlanRequested]) -> list[Plan]:
    """Every request answered and recorded: the plans recorded, in the order of the requests."""
    return [trip.record_answer(answered(request)) for request in requests]


def by_item(requests: Sequence[PlanRequested]) -> dict[int, PlanRequested]:
    return {request.item: request for request in requests}


def quoted(alternative: Alternative, *ids: str, valid_until: datetime = LATER) -> Alternative:
    """The alternative with an offer for each fare, by the ids given in the order of the fares:
    a fare of flights holds one ticket, quoted by its offer."""
    fares = []
    for fare, offer_id in zip(alternative.fares, ids, strict=True):
        offer = Offer(supplier="sim", offer_id=offer_id, price=fare.total, valid_until=valid_until)
        if fare.kind == "flights":
            tickets = [ticket.model_copy(update={"offer": offer}) for ticket in fare.tickets]
            fares.append(fare.model_copy(update={"tickets": tickets}))
        else:
            fares.append(fare.model_copy(update={"offer": offer}))
    return alternative.model_copy(update={"fares": fares})


def nothing_found(request: PlanRequested, reason: str) -> PlanProposed:
    """The Planner's answer of no alternative, with its reason."""
    return PlanProposed(
        trip_id=request.trip_id,
        item=request.item,
        request_id=request.request_id,
        alternatives=[],
        unavailable_reason=reason,
    )


def answer_with(
    trip: Trip,
    requests: Sequence[PlanRequested],
    alternatives: Mapping[int, Sequence[Alternative]],
) -> list[Plan]:
    """Every request answered with its item's alternatives, or with none found where the item
    has none; the plans recorded, in the order of the requests."""
    plans = []
    for request in requests:
        found = alternatives[request.item]
        if found:
            plans.append(trip.record_answer(answered(request, *found)))
        else:
            plans.append(trip.record_answer(nothing_found(request, "no offer on those dates")))
    return plans


def planned(
    requirements: TripRequirements,
    alternatives: Mapping[int, Sequence[Alternative]],
    wishes: Sequence[ReadWish] | None = None,
) -> tuple[Trip, list[Plan]]:
    """A trip opened, and every item's request answered with its alternatives."""
    trip, requests = opened(requirements, wishes)
    return trip, answer_with(trip, requests, alternatives)


def option(*fares: str, label: str = "an option", gives_up: Sequence[str] = ()) -> Option:
    """An option of `present`, named by its fares' codes."""
    return Option(fares=list(fares), label=label, rationale="as asked", gives_up=list(gives_up))


def selected(
    trip: Trip, proposal: int, rank: int = 1, *, customer: int = CUSTOMER
) -> OptionSelectionRequested:
    return OptionSelectionRequested(
        trip_id=trip.trip_id,
        customer_id=customer,
        proposal=proposal,
        rank=rank,
        attributes_=attributes("booking.OptionSelectionRequested", "selection"),
    )


def rejected(
    trip: Trip,
    proposal: int,
    reason: str = "too early",
    *,
    customer: int = CUSTOMER,
    at: datetime = STATED,
) -> ProposalRejectionRequested:
    return ProposalRejectionRequested(
        trip_id=trip.trip_id,
        customer_id=customer,
        proposal=proposal,
        reason=reason,
        attributes_=attributes("booking.ProposalRejectionRequested", "rejection", at),
    )
