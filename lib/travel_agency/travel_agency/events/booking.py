"""The booking context's events: a trip from the customer's request to the approved itinerary.

Whoever asks writes booking's requests (`TripRequested`, `TripChangeRequested`,
`OptionSelectionRequested`, `ProposalRejectionRequested`) in booking's language; the Booking
agent writes every other event here, as the one writer of the Trip. Every event names the
customer the trip belongs to, so a consumer never looks the customer up by the trip.

An item of flights holds at most the planning contract's `MOST_JOURNEYS` journeys. Every class
holding an item refuses one of more, where it is built and where it is read, with the error of
type `too_many_journeys` and its fields `item`, `journeys` and `most`. The limit is checked and
never stated in a schema, so no schema handed to a model changes with it.
"""

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator
from pydantic_core import PydanticCustomError

from agentic_eda.contracts import EventContract, event

from ..event_types import (
    CLARIFICATION_REQUESTED,
    ITINERARY_APPROVED,
    OPTION_SELECTION_REQUESTED,
    PROPOSAL_READY,
    PROPOSAL_REJECTED,
    PROPOSAL_REJECTION_REQUESTED,
    TRIP_ACTION_REFUSED,
    TRIP_CHANGE_REQUESTED,
    TRIP_CHANGED,
    TRIP_CREATED,
    TRIP_REQUEST_REJECTED,
    TRIP_REQUESTED,
)
from . import planning
from .planning import (
    Fare,
    Money,
    Offered,
    PriceLimit,
    Wanted,
    require_a_fare_buying_what_is_offered,
    require_a_seat_for_a_child_of_2_or_older,
    require_an_adult_for_each_held_infant,
)

TRIP_ID = Field(description="Identifies the trip across all of its events. Assigned by the store.")
CUSTOMER_ID = Field(description="The customer the trip belongs to.")
PROPOSAL = Field(description="The proposal's number within the trip, counted from 1.")
REQUIREMENTS_REVISION = Field(
    description="The number of the requirements revision in force: a pointer, not a counter."
)


class Child(BaseModel):
    """One person under 18."""

    age: int = Field(ge=0, le=17, description="In years at the end of the trip.")
    own_seat: bool = Field(description="False only for an infant under 2 held by an adult.")

    @model_validator(mode="after")
    def _only_an_infant_is_held(self):
        require_a_seat_for_a_child_of_2_or_older(self.age, self.own_seat)
        return self


class Party(BaseModel):
    """One or more people who always move together, numbered within the trip."""

    party: int = Field(ge=1, description="The party's number within the trip.")
    name: str = Field(description="A label for people to read, such as Anna.")
    adults: int = Field(ge=1, description="People of 18 or older.")
    children: list[Child] = Field(description="Every person under 18. Empty when there is none.")

    @model_validator(mode="after")
    def _every_held_infant_has_an_adult(self):
        require_an_adult_for_each_held_infant(self.adults, self.children)
        return self


class Participation(BaseModel):
    """A party's part in an item, with dates of its own where it has them."""

    party: int = Field(description="The party's number.")
    from_date: date | None = Field(
        default=None, description="Inside the item's dates. Null means the item's own first day."
    )
    to_date: date | None = Field(
        default=None, description="Inside the item's dates. Null means the item's own last day."
    )


class TripItem(BaseModel):
    """One thing booked as one unit from one supplier, numbered within the trip."""

    item: int = Field(ge=1, description="The item's number within the trip.")
    wanted: Wanted = Field(description="The flights or the stay wanted, told apart by `kind`.")
    parties: list[Participation] = Field(min_length=1, description="The parties it is for.")

    @model_validator(mode="after")
    def _at_most_the_most_journeys(self):
        most = planning.MOST_JOURNEYS  # read at each check, never bound at import
        if self.wanted.kind == "flights" and len(self.wanted.journeys) > most:
            raise PydanticCustomError(
                "too_many_journeys",
                "item {item} has {journeys} journeys, and an item of flights has at most {most}",
                {"item": self.item, "journeys": len(self.wanted.journeys), "most": most},
            )
        return self


class Everything(BaseModel):
    """A budget covering every item of the trip."""

    kind: Literal["everything"]


class Kinds(BaseModel):
    """A budget covering every item of one or more kinds."""

    kind: Literal["kinds"]
    kinds: list[Literal["flights", "stay"]] = Field(min_length=1)


class Items(BaseModel):
    """One or more items, by number: those covered by a budget, or those named as where a wish
    applies."""

    kind: Literal["items"]
    items: list[int] = Field(min_length=1)


# What a budget covers, told apart by `kind`. A budget has no number: no two budgets of a trip
# cover the same items, so its coverage names it, on the budget and wherever it is named.
Covers = Annotated[Everything | Kinds | Items, Field(discriminator="kind")]


class Budget(BaseModel):
    """A highest total, a lowest total, or both, on everything, on one or more kinds, or on one
    or more items. Never per party.

    The contract refuses none of the rules on budgets (among them at least one end, one
    currency, and the lowest total not above the highest): the Booking agent checks them and
    answers a request breaking one with the reason, so that the customer is told. Equal ends ask
    for an exact price.
    """

    covers: Covers = Field(
        description="What the budget covers, told apart by `kind`. No two budgets of a trip "
        "cover the same items, so it names the budget."
    )
    at_most: PriceLimit | None = Field(
        default=None,
        description="The highest total of the items covered, for all their parties together. "
        "Null means none.",
    )
    at_least: PriceLimit | None = Field(
        default=None,
        description="The lowest total of the items covered, for all their parties together. "
        "Null means none.",
    )


class TripRequirements(BaseModel):
    """The requirements of a trip: parties, items, budgets. The parties' words about their wishes
    are stated beside them, on a request."""

    parties: list[Party] = Field(min_length=1)
    items: list[TripItem] = Field(min_length=1)
    budgets: list[Budget] = Field(description="Empty when no budget is set.")


Strength = Literal["must", "important", "nice to have"]


class WholeTrip(BaseModel):
    """The whole trip: every item, those added later too."""

    kind: Literal["trip"]


# What a wish applies to, told apart by `kind`: the whole trip, or items by number.
AppliesTo = Annotated[WholeTrip | Items, Field(discriminator="kind")]


class Wish(BaseModel):
    """One wish of one or more parties, as the Booking agent read it from their words."""

    id: str = Field(
        pattern=r"^w[1-9][0-9]*$",
        description="Generated by Booking's code: w1, w2, and on. Never used twice in a trip.",
    )
    words: str = Field(description="The wish, in the parties' words as far as possible.")
    asked_by: list[int] = Field(min_length=1, description="The parties asking it, by number.")
    applies_to: AppliesTo = Field(
        description="Where it applies, told apart by `kind`: items by number, or the whole trip."
    )
    strength: Strength = Field(
        description="How firm the parties are on it: `must`, `important`, or `nice to have`."
    )


class Pick(BaseModel):
    """The fare picked for one item, and the flights or the stay bought by it, as planned.

    The alternative's label and rationale are not copied: they describe its first fare, and a
    pick may hold another.
    """

    item: int = Field(description="The item's number.")
    offered: Offered = Field(
        description="The flights, or the hotel on its dates, as the plan states them, told apart "
        "by `kind`."
    )
    fare: Fare = Field(
        description="The fare picked, copied from the plan, its `breaks` holding every liking "
        "broken by it: its own and those of its alternative."
    )

    @model_validator(mode="after")
    def _the_fare_buys_what_is_offered(self):
        require_a_fare_buying_what_is_offered(self.offered, self.fare)
        return self


class BrokenLimit(BaseModel):
    """A soft limit of a budget passed by an option. Computed by code, never by a model."""

    covers: Covers = Field(
        description="The budget passed, named by what it covers: its `covers`, as the "
        "requirements write it."
    )
    end: Literal["at_most", "at_least"] = Field(
        description="The end passed: the highest total, or the lowest."
    )
    limit: Money = Field(description="The limit's amount.")
    by: Money = Field(description="How far the option's sum for the budget is past the limit.")


class NamedParty(BaseModel):
    """A party by its number and its name, for a reader holding no requirements."""

    party: int = Field(description="The party's number.")
    name: str = Field(description="The party's name, as the requirements in force write it.")


class GivenUp(BaseModel):
    """A wish not met by an option, and the parties left without it. Both are copied by code:
    the wish as in force when the option was proposed, and each party's name."""

    wish: Wish = Field(description="The wish not met, as it was in force.")
    parties: list[NamedParty] = Field(
        min_length=1, description="The parties left without it, among those asking it."
    )


class TripItinerary(BaseModel):
    """One option of a proposal: one fare of one alternative for each item, and its total."""

    rank: int = Field(ge=1, description="Position in the proposal. 1 is the recommended one.")
    label: str
    rationale: str = Field(description="What this option trades against the others.")
    picks: list[Pick] = Field(min_length=1, description="One per item of the requirements.")
    total: Money = Field(description="The totals of the picked fares, added up by code.")
    gives_up: list[GivenUp] = Field(
        description="Each wish not met by this option, with the parties left without it. "
        "Empty when it meets every wish."
    )
    broken_limits: list[BrokenLimit] = Field(
        description="Every soft limit passed by this option, computed by code. Empty when it "
        "passes none."
    )


class Suggestion(BaseModel):
    """A change of requirements offered to the customer, computed by code. Taking it is a change
    like any other: the items with a brief changed by it are planned again."""

    label: str
    summary: str
    requirements: TripRequirements = Field(
        description="The whole requirements with the change made, computed by code."
    )
    withdrawn_wishes: list[str] = Field(
        description="The id of the wish left out, beside the requirements in force, for a "
        "suggestion leaving a wish out. Empty for every suggestion but a wish left out."
    )


@event(TRIP_REQUESTED, order_per="customer_id")
class TripRequested(TripRequirements, EventContract):
    """A customer's request for a trip, written by whoever heard it. No trip exists yet."""

    conversation_id: str = Field(
        description="The requester's id for this request, repeated on the answer to it."
    )
    customer_id: int = Field(
        description="The customer asking. The key, since there is no trip: one customer's "
        "requests are handled in order."
    )
    preferences: str = Field(
        description="The parties' wishes as free text, in their own words. No format is asked. "
        "Empty for none."
    )
    written_by: int | None = Field(
        default=None,
        description="The number of the party writing. Null when the request does not say.",
    )


@event(TRIP_REQUEST_REJECTED, order_per="customer_id")
class TripRequestRejected(EventContract):
    """The request failed booking's checks; no trip was created."""

    conversation_id: str
    customer_id: int = Field(description="The customer who asked. The key, as on the request.")
    reason: str = Field(description="What is missing or wrong, for the customer to read.")


@event(TRIP_CREATED, order_per="trip_id")
class TripCreated(EventContract):
    """The request passed booking's checks and is now a trip, under the store's id."""

    trip_id: int = TRIP_ID
    customer_id: int = CUSTOMER_ID
    trip_reference: str = Field(
        description="The trip's id in the notation shown to people, such as 4SZLCW."
    )
    conversation_id: str
    requirements: TripRequirements = Field(description="The accepted requirements.")
    requirements_revision: int = REQUIREMENTS_REVISION
    wishes: list[Wish] = Field(
        description="The wishes read from the request's words. Empty when the parties stated none."
    )


@event(OPTION_SELECTION_REQUESTED, order_per="trip_id")
class OptionSelectionRequested(EventContract):
    """A request to accept one option of a proposal, written by whoever asks."""

    trip_id: int = TRIP_ID
    customer_id: int = Field(description="The customer asking.")
    proposal: int = PROPOSAL
    rank: int = Field(ge=1, description="The chosen option's rank in the proposal.")


@event(PROPOSAL_REJECTION_REQUESTED, order_per="trip_id")
class ProposalRejectionRequested(EventContract):
    """A request to reject every option of a proposal, written by whoever asks."""

    trip_id: int = TRIP_ID
    customer_id: int = Field(description="The customer asking.")
    proposal: int = PROPOSAL
    reason: str = Field(description="Why, in the customer's words.")


@event(TRIP_CHANGE_REQUESTED, order_per="trip_id")
class TripChangeRequested(EventContract):
    """A request to change what the parties want, written by whoever asks."""

    trip_id: int = TRIP_ID
    customer_id: int = Field(description="The customer asking.")
    requirements: TripRequirements = Field(description="The whole revised requirements.")
    requirements_revision: int = Field(
        description="The requirements revision read when these requirements were composed."
    )
    preferences: str = Field(
        description="The parties' new words about their wishes, as said, never the whole text "
        "again. Empty for none."
    )
    withdrawn_wishes: list[str] = Field(
        description="The ids of wishes in force to withdraw, dropped by code. Empty for none."
    )
    written_by: int | None = Field(
        default=None,
        description="The number of the party writing: a party in force before the change or "
        "stated by it. Null when the request does not say.",
    )
    reason: str = Field(description="What changed and why, in the customer's words.")


@event(PROPOSAL_READY, order_per="trip_id")
class ProposalReady(EventContract):
    """Options for the customer to choose from, at the list prices of their offers."""

    trip_id: int = TRIP_ID
    customer_id: int = CUSTOMER_ID
    proposal: int = PROPOSAL
    proposal_reference: str = Field(
        description="The proposal as shown to people: the trip reference, a dash, and the "
        "proposal's number within the trip, such as 4SZLCW-2."
    )
    requirements_revision: int = Field(
        description="The requirements revision answered by this proposal."
    )
    itineraries: list[TripItinerary] = Field(min_length=1, max_length=10, description="Best first.")
    suggestions: list[Suggestion] = Field(
        max_length=5,
        description="The changes of requirements named with the proposal, each with its "
        "requirements. Empty when none is named.",
    )


@event(ITINERARY_APPROVED, order_per="trip_id")
class ItineraryApproved(EventContract):
    """The customer accepted one option of a proposal."""

    trip_id: int = TRIP_ID
    customer_id: int = CUSTOMER_ID
    proposal: int = PROPOSAL
    proposal_reference: str = Field(
        description="The proposal as shown to people, such as 4SZLCW-2."
    )
    rank: int = Field(ge=1, description="The chosen option's rank in the proposal.")
    requirements_revision: int = Field(
        description="The requirements revision now in force: choosing a past proposal puts "
        "its requirements back in force."
    )


@event(PROPOSAL_REJECTED, order_per="trip_id")
class ProposalRejected(EventContract):
    """The customer wants none of a proposal's options."""

    trip_id: int = TRIP_ID
    customer_id: int = CUSTOMER_ID
    proposal: int = PROPOSAL
    reason: str = Field(description="Why, in the customer's words.")


@event(TRIP_CHANGED, order_per="trip_id")
class TripChanged(EventContract):
    """The customer's change is in force."""

    trip_id: int = TRIP_ID
    customer_id: int = CUSTOMER_ID
    requirements: TripRequirements = Field(description="The requirements as they now stand.")
    requirements_revision: int = REQUIREMENTS_REVISION
    wishes: list[Wish] = Field(
        description="The wishes in force after the change. Empty when none is in force."
    )
    reason: str = Field(description="What changed and why, in the customer's words.")


@event(CLARIFICATION_REQUESTED, order_per="trip_id")
class ClarificationRequested(EventContract):
    """Nothing can be proposed as the requirements stand; a question goes to the customer."""

    trip_id: int = TRIP_ID
    customer_id: int = CUSTOMER_ID
    requirements_revision: int = REQUIREMENTS_REVISION
    cause: Literal[
        "nothing found", "dates do not meet", "firm budget not met", "nothing further found"
    ] = Field(description="Why nothing is proposed, found by code.")
    items: list[int] = Field(description="The items concerned, by number.")
    question: str = Field(description="What booking needs to know, for the customer to read.")
    suggestions: list[Suggestion] = Field(
        max_length=5,
        description="The changes of requirements offered, each with its requirements. Empty "
        "when none is offered.",
    )


# The type of each of the three requests about a trip, as a refusal names it.
RequestType = Literal[
    OPTION_SELECTION_REQUESTED, PROPOSAL_REJECTION_REQUESTED, TRIP_CHANGE_REQUESTED
]


@event(TRIP_ACTION_REFUSED, order_per="trip_id")
class TripActionRefused(EventContract):
    """The Trip refused a request about it."""

    trip_id: int = TRIP_ID
    customer_id: int = Field(description="The customer who asked.")
    reason: str = Field(description="Why, for the customer to read.")
    request_type: RequestType | None = Field(
        default=None,
        description="The type of the request refused. Null on a refusal published before the "
        "field was added.",
    )
