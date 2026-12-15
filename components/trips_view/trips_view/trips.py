"""The Trip's stored document as TripsView reads it, and the trip as a read returns it.

The Booking agent owns the Trip and its stored document; TripsView imports no class of the
Booking agent. It reads the document with reading classes of its own, each naming only the
fields read, so a field named by none of them is ignored. The values inside them (requirements,
wishes, options, suggestions, plans' alternatives) are the contract's classes of
`travel_agency`, the classes carried by Booking's events. The suite `tests-trips-view-on-booking` of
Chapter 4 proves the reading classes against documents committed by the Booking agent's own
code, so a change of the document in Booking fails that suite.

Everything returned by a read is derived here from the stored document and nothing else. A read
view rewrites nothing: a budget's coverage and a limit's are returned as stored, a limit passed
keeps the coverage written by its own proposal's revision whatever the budgets in force hold
by then, and no budget is given a number.

A question's cause is read as text, as the status is, so a cause added by Booking reads through.
"""

from datetime import UTC, datetime
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from travel_agency.events.booking import (
    AppliesTo,
    Budget,
    Party,
    Participation,
    Pick,
    Strength,
    Suggestion,
    TripItinerary,
    TripRequirements,
    Wish,
)
from travel_agency.events.planning import Alternative, Fare, Offer, Wanted
from travel_agency.reference import trip_reference

BLANK = "new"  # the status of the blank Trip of a refused request, holding no requirements


def now() -> datetime:
    """TripsView's clock: an offer's validity is judged at this time. The tests set it."""
    return datetime.now(UTC)


# --- the reading classes: the stored document, the fields read and no other


class Reading(BaseModel):
    """A part of a stored document: a field not named here is ignored."""

    model_config = ConfigDict(extra="ignore")


class StoredRevision(Reading):
    number: int
    requirements: TripRequirements
    wishes: list[Wish]


class StoredProposal(Reading):
    requirements_revision: int
    options: list[TripItinerary]
    suggestions: list[Suggestion]


class StoredClarification(Reading):
    requirements_revision: int
    cause: str
    items: list[int]
    question: str
    suggestions: list[Suggestion]


class StoredAcceptance(Reading):
    proposal: int
    rank: int
    picks: list[Pick]


class StoredTrip(Reading):
    """A row of the table `trips`."""

    trip_id: int
    customer_id: int | None
    status: str
    revisions: list[StoredRevision]
    requirements_revision: int | None
    proposals: list[StoredProposal]
    clarification: StoredClarification | None
    accepted: StoredAcceptance | None

    @property
    def blank(self) -> bool:
        """The blank Trip of a refused request: left out of every list, and not found by id."""
        return self.status == BLANK

    @property
    def in_force(self) -> StoredRevision:
        """The requirements revision in force, found by its number."""
        return next(each for each in self.revisions if each.number == self.requirements_revision)


class StoredPlan(Reading):
    """A row of the table `plans`: one answer of the Planner, recorded for one item."""

    trip_id: int
    item: int
    request_id: str
    alternatives: list[Alternative]
    unavailable_reason: str | None
    note: str | None


# --- what a read returns


class AskingParty(BaseModel):
    party: int = Field(description="The party's number.")
    name: str | None = Field(description="The party's name. Null for a number of no party.")


class WishRead(BaseModel):
    """A wish in force, with the names of the parties asking it beside their numbers."""

    id: str
    words: str
    asked_by: list[AskingParty]
    applies_to: AppliesTo = Field(description="Items by number, or the whole trip.")
    strength: Strength


class ItemRead(BaseModel):
    """An item in force, with the ids of the wishes on items naming it."""

    item: int
    wanted: Wanted
    parties: list[Participation]
    wishes: list[str] = Field(
        description="The ids of the wishes on items naming this item. A wish judged across "
        "the trip is named on no item."
    )


class ProposalRead(BaseModel):
    proposal: int = Field(description="The proposal's number within the trip, from 1.")
    proposal_reference: str
    requirements_revision: int
    options: list[TripItinerary]
    suggestions: list[Suggestion]
    quotes_valid_until: AwareDatetime | None = Field(
        description="The earliest validity among the offers of its options. Null when no "
        "option holds an offer."
    )
    is_expired: bool = Field(description="Whether that validity has passed.")


class ClarificationRead(BaseModel):
    requirements_revision: int
    cause: str
    items: list[int]
    question: str
    suggestions: list[Suggestion]


class AcceptedRead(BaseModel):
    proposal: int
    proposal_reference: str
    rank: int
    picks: list[Pick]


class PlanRead(BaseModel):
    """The plan recorded for an item in force, with every alternative found."""

    item: int
    request_id: str
    alternatives: list[Alternative]
    unavailable_reason: str | None
    note: str | None


class TripListed(BaseModel):
    """A trip of a customer's list."""

    trip_id: int
    trip_reference: str
    status: str
    requirements_revision: int
    parties: list[Party]
    items: list[ItemRead]


class TripList(BaseModel):
    trips: list[TripListed]


class TripRead(TripListed):
    """One trip as the Trip holds it, under its reference."""

    customer_id: int
    wishes: list[WishRead] = Field(description="The wishes in force, in order.")
    next_item: int = Field(description="The next number never used for an item of the trip.")
    next_party: int = Field(description="The next number never used for a party of the trip.")
    budgets: list[Budget]
    proposals: list[ProposalRead]
    clarification: ClarificationRead | None = Field(
        description="The open question, while the trip awaits an answer to it."
    )
    accepted: AcceptedRead | None = Field(
        description="The accepted option, while its proposal names the revision in force."
    )
    plans: list[PlanRead] | None = Field(description="Null unless the plans are asked for.")


class TripAnswer(BaseModel):
    """The answer of the MCP tool `get_trip`: `{"found": false}` for a trip not held by the
    customer (absent, blank, or another customer's, alike), and `{"found": true, "trip": ...}`
    otherwise: a structured result in place of an error, so that no caller reads words."""

    found: bool = Field(description="Whether the customer holds the trip.")
    trip: TripRead | None = Field(
        default=None,
        exclude_if=lambda trip: trip is None,
        description="The trip, where the customer holds it; left out otherwise.",
    )


# --- the reads


def stored(document: dict) -> StoredTrip:
    return StoredTrip.model_validate(document)


def listed(trip: StoredTrip) -> TripListed:
    """A trip as a customer's list shows it."""
    revision = trip.in_force
    return TripListed(
        trip_id=trip.trip_id,
        trip_reference=trip_reference(trip.trip_id),
        status=trip.status,
        requirements_revision=revision.number,
        parties=revision.requirements.parties,
        items=_items(revision),
    )


def trip_read(trip: StoredTrip, plans: list[dict] | None, at: datetime) -> TripRead:
    """One trip, with the offers' validity judged at the time given; with its plans where
    `plans` holds the rows of the table `plans` for the trip, in their order of creation."""
    revision = trip.in_force
    reference = trip_reference(trip.trip_id)
    names = {party.party: party.name for party in revision.requirements.parties}
    return TripRead(
        **listed(trip).model_dump(),
        customer_id=trip.customer_id,
        wishes=[
            WishRead(
                id=wish.id,
                words=wish.words,
                asked_by=[AskingParty(party=n, name=names.get(n)) for n in wish.asked_by],
                applies_to=wish.applies_to,
                strength=wish.strength,
            )
            for wish in revision.wishes
        ],
        next_item=_next(trip, lambda stated: [item.item for item in stated.items]),
        next_party=_next(trip, lambda stated: [party.party for party in stated.parties]),
        budgets=revision.requirements.budgets,
        proposals=[
            _proposal(number, proposal, reference, at)
            for number, proposal in enumerate(trip.proposals, 1)
        ],
        clarification=_open_question(trip),
        accepted=_accepted(trip, reference),
        plans=None if plans is None else _plans(revision, plans),
    )


def _items(revision: StoredRevision) -> list[ItemRead]:
    return [
        ItemRead(
            item=item.item,
            wanted=item.wanted,
            parties=item.parties,
            wishes=[
                wish.id
                for wish in revision.wishes
                if wish.applies_to.kind == "items" and item.item in wish.applies_to.items
            ],
        )
        for item in revision.requirements.items
    ]


def _next(trip: StoredTrip, numbers) -> int:
    """The number after the highest given in any revision: a number once given is never
    given again, though its party or item has left."""
    used = [n for revision in trip.revisions for n in numbers(revision.requirements)]
    return max(used, default=0) + 1


def _proposal(number: int, proposal: StoredProposal, reference: str, at: datetime) -> ProposalRead:
    valid_until = min(
        (
            offer.valid_until
            for option in proposal.options
            for pick in option.picks
            for offer in _offers(pick.fare)
        ),
        default=None,
    )
    return ProposalRead(
        proposal=number,
        proposal_reference=f"{reference}-{number}",
        requirements_revision=proposal.requirements_revision,
        options=proposal.options,
        suggestions=proposal.suggestions,
        quotes_valid_until=valid_until,
        is_expired=valid_until is not None and valid_until <= at,
    )


def _offers(fare: Fare) -> list[Offer]:
    """A fare's offers: one for each ticket of flights, or the stay's. A stay's backup is
    another stay, reserved only when this one cannot be, so its offer is not counted."""
    if fare.kind == "flights":
        return [ticket.offer for ticket in fare.tickets if ticket.offer is not None]
    return [] if fare.offer is None else [fare.offer]


def _open_question(trip: StoredTrip) -> ClarificationRead | None:
    """The question asked for the revision in force, while the trip awaits its answer."""
    question = trip.clarification
    if question is None or trip.status != "awaiting clarification":
        return None
    return ClarificationRead(**question.model_dump())


def _accepted(trip: StoredTrip, reference: str) -> AcceptedRead | None:
    """The accepted option while its proposal names the revision in force, by number, and at
    no other time: a trip reopened by a change returns none."""
    chosen = trip.accepted
    if chosen is None:
        return None
    proposal = trip.proposals[chosen.proposal - 1]
    if proposal.requirements_revision != trip.requirements_revision:
        return None
    return AcceptedRead(
        proposal=chosen.proposal,
        proposal_reference=f"{reference}-{chosen.proposal}",
        rank=chosen.rank,
        picks=chosen.picks,
    )


def _plans(revision: StoredRevision, rows: list[dict]) -> list[PlanRead]:
    """For each item in force, in the order of the items, the plan recorded last for it."""
    latest: dict[int, StoredPlan] = {}
    for row in rows:
        plan = StoredPlan.model_validate(row)
        latest[plan.item] = plan
    return [
        PlanRead(**latest[item.item].model_dump(exclude={"trip_id"}))
        for item in revision.requirements.items
        if item.item in latest
    ]
