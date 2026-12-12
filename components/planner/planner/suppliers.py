"""The Planner's questions to its suppliers, and the offers given in answer."""

from datetime import date, datetime
from typing import Protocol

from pydantic import BaseModel, Field

from travel_agency.events.planning import Child, FlightSegment, Money, OriginDestination

AT_ONCE = 8  # the most requests to a supplier in flight at once


class Itinerary(BaseModel):
    """One journey's flights within an offer, in travel order."""

    segments: list[FlightSegment] = Field(min_length=1)

    @property
    def departs(self) -> datetime:
        return self.segments[0].departs

    @property
    def arrives(self) -> datetime:
        return self.segments[-1].arrives

    @property
    def stops(self) -> int:
        return len(self.segments) - 1

    @property
    def layovers(self) -> list[int]:
        """The minutes between one flight's landing and the next one's takeoff."""
        return [
            int((later.departs - earlier.arrives).total_seconds() // 60)
            for earlier, later in zip(self.segments, self.segments[1:])
        ]

    @property
    def minutes(self) -> int:
        """From the first takeoff to the last landing."""
        return int((self.arrives - self.departs).total_seconds() // 60)


class FlightOffer(BaseModel):
    """One airline's priced offer in one fare, a ticket before its sale: a one-way offer covers
    one journey, and an offer of several journeys covers each of them, one itinerary a
    journey, at one price."""

    offer_id: str
    supplier: str
    airline: str  # the airline selling the offer
    itineraries: list[Itinerary] = Field(min_length=1)  # one per journey covered, in travel order
    fare: str  # the branded fare's name, such as BASIC
    fare_conditions: str  # the fare's rules in words, such as "exchange for 150, no refund"
    price: Money  # for every traveller and every journey covered together
    valid_until: datetime


class HotelOffer(BaseModel):
    """One hotel's rooms for one stay, on one rate plan."""

    offer_id: str
    supplier: str
    city: str
    hotel: str
    area: str
    stars: int
    amenities: list[str]  # the hotel's, such as "pool" or "breakfast included"
    rooms: int
    room: str
    check_in: date
    check_out: date
    rooms_left: int
    rate_plan: str
    cancellation: str  # the terms in words
    # the last hour of a free cancellation, in hours before arrival; None where there is none
    free_cancellation_until: int | None
    total: Money  # for every room and every night together
    valid_until: datetime


class StayQuestion(BaseModel):
    """One question to the hotels: a city, the nights, and the rooms."""

    city: str
    check_in: date
    check_out: date
    rooms: int = Field(ge=1)


class TooFewRooms(LookupError):
    """The hotels refused the number of rooms as too few for the travellers."""


class Airline(Protocol):
    async def search(
        self, journey: OriginDestination, adults: int, children: list[Child]
    ) -> list[FlightOffer]:
        """Every one-way offer for one journey on its departure date."""
        ...

    async def search_return(
        self, journeys: list[OriginDestination], adults: int, children: list[Child]
    ) -> list[FlightOffer]:
        """Every offer of one ticket covering several journeys, each on its departure date."""
        ...


class Hotels(Protocol):
    async def availability(
        self, stay: StayQuestion, adults: int, children: list[Child]
    ) -> list[HotelOffer]: ...
