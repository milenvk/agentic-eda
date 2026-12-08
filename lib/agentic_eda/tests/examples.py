"""Example events and a state for the library's own tests, so the suite needs no application.

The events are a small copy of the book's running example: a request, and the proposal
answering it. The offer is a state whose operations are a model's tools in the tests of an
activation's answer.
"""

from pydantic import BaseModel, Field

from agentic_eda.contracts import EventContract, event
from agentic_eda.state import Refused

ITINERARY_REQUESTED = "planning.ItineraryRequested"
ITINERARY_PROPOSED = "planning.ItineraryProposed"


@event(ITINERARY_REQUESTED, order_per="trip_id")
class ItineraryRequested(EventContract):
    trip_id: str
    origin: str
    adults: int = Field(ge=1)


@event(ITINERARY_PROPOSED, order_per="trip_id")
class ItineraryProposed(EventContract):
    trip_id: str
    itineraries: list[str] = Field(min_length=1, max_length=3)


REQUEST = {"trip_id": "trip-1", "origin": "NYC", "adults": 2}
PROPOSAL = {"trip_id": "trip-1", "itineraries": ["by way of Madrid", "nonstop"]}


OFFER_MADE = "booking.OfferMade"
OPTION_NOTED = "booking.OptionNoted"


@event(OFFER_MADE, order_per="customer_id")
class OfferMade(EventContract):
    customer_id: int


@event(OPTION_NOTED, order_per="trip_id")
class OptionNoted(EventContract):
    trip_id: int
    option: str


class Offer(BaseModel):
    """An offer of options: any number noted, one accepted, and wishes recorded with no event."""

    trip_id: int
    waiting: bool = True
    noted: list[str] = []

    def note(self, option: str) -> OptionNoted:
        """Note one option. Any number of options may be noted."""
        self.noted.append(option)
        return OptionNoted(trip_id=self.trip_id, option=option)

    def accept(self, option: str) -> OptionNoted:
        """Accept one option, while the offer is waiting for an answer."""
        if not self.waiting:
            raise Refused("the offer is no longer waiting for an answer")
        self.waiting = False
        self.noted.append(option)
        return OptionNoted(trip_id=self.trip_id, option=option)

    def scope(self, wish: str) -> None:
        """Record one wish on the offer. No event: the offer alone changes."""
        self.noted.append(f"wish: {wish}")
