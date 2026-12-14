"""Trips as `TripsView`'s `get_trip` returns them, built for the Front Desk's tests from the
contract's classes and the trip of `facts`: Anna and David, the flights to Lisbon and home
(item 1), and two stays in Lisbon (items 2 and 3), trip 4817 under its own reference,
`REFERENCE`, converted back to the id by the tools, as the facts of `facts` carry it.

A read holds every key of `TripsView`'s `TripRead`, ids among them, as JSON: the Front Desk's
shaping is tested against what `TripsView` sends, and not against a shape of its own.
"""

from collections.abc import Sequence

from facts import ANNA, REFERENCE, TRIP_ID, requirements
from travel_agency.events.booking import (
    Budget,
    Suggestion,
    TripItinerary,
    TripRequirements,
    Wish,
)
from travel_agency.events.planning import Money, PriceLimit
from travel_agency.reference import trip_reference


def limit(amount, firm: bool = False) -> PriceLimit:
    return PriceLimit(amount=Money(amount=str(amount), currency="USD"), firm=firm)


def budget(covers, at_most=None, at_least=None) -> Budget:
    return Budget(covers=covers, at_most=at_most, at_least=at_least)


def proposal(
    number: int,
    options: Sequence[TripItinerary],
    revision: int = 1,
    suggestions: Sequence[Suggestion] = (),
) -> dict:
    return {
        "proposal": number,
        "proposal_reference": f"{REFERENCE}-{number}",
        "requirements_revision": revision,
        "options": [each.model_dump(mode="json") for each in options],
        "suggestions": [each.model_dump(mode="json") for each in suggestions],
        "quotes_valid_until": "2027-02-03T12:00:00Z",
        "is_expired": False,
    }


def plan(item: int, alternatives: Sequence[dict] = ()) -> dict:
    return {
        "item": item,
        "request_id": f"{TRIP_ID}-{item}-7",
        "alternatives": list(alternatives),
        "unavailable_reason": None,
        "note": None,
    }


def trip_read(
    *,
    status: str = "proposed",
    budgets: Sequence[Budget] = (),
    wishes: Sequence[Wish] = (),
    proposals: Sequence[dict] = (),
    plans: Sequence[dict] | None = None,
    clarification: dict | None = None,
    trip_id: int = TRIP_ID,
    customer_id: int = ANNA,
    stated: TripRequirements | None = None,
    revision: int = 1,
    next_item: int = 4,
    next_party: int = 3,
) -> dict:
    """A trip read, its requirements in force those of `facts` with the budgets given, or those
    stated (their own budgets kept), at the revision given, with the next numbers never used
    as given."""
    if stated is None:
        stated = requirements().model_copy(update={"budgets": list(budgets)})
    names = {party.party: party.name for party in stated.parties}
    items = [
        {
            **item.model_dump(mode="json"),
            "wishes": [
                wish.id
                for wish in wishes
                if wish.applies_to.kind == "items" and item.item in wish.applies_to.items
            ],
        }
        for item in stated.items
    ]
    return {
        "trip_id": trip_id,
        "trip_reference": trip_reference(trip_id),
        "status": status,
        "requirements_revision": revision,
        "parties": [party.model_dump(mode="json") for party in stated.parties],
        "items": items,
        "customer_id": customer_id,
        "wishes": [
            {
                "id": wish.id,
                "words": wish.words,
                "asked_by": [{"party": n, "name": names.get(n)} for n in wish.asked_by],
                "applies_to": wish.applies_to.model_dump(mode="json"),
                "strength": wish.strength,
            }
            for wish in wishes
        ],
        "next_item": next_item,
        "next_party": next_party,
        "budgets": [each.model_dump(mode="json") for each in stated.budgets],
        "proposals": list(proposals),
        "clarification": clarification,
        "accepted": None,
        "plans": None if plans is None else list(plans),
    }
