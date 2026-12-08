"""The Planner's questions to its suppliers, and the offers given in answer."""

from datetime import date, datetime
from typing import Protocol

from pydantic import BaseModel, Field

from travel_agency.events.planning import Child, FlightSegment, Money, OriginDestination


class FlightOffer(BaseModel):
    """One journey on the flights serving it, at one fare."""

    offer_id: str
    supplier: str
    segments: list[FlightSegment]  # in travel order
    stops: int
    fare_conditions: str
    price: Money  # for every traveller together
    valid_until: datetime

    @property
    def departs(self) -> datetime:
        return self.segments[0].departs

    @property
    def arrives(self) -> datetime:
        return self.segments[-1].arrives


class HotelOffer(BaseModel):
    """One hotel's rooms for one stay, on one rate plan."""

    offer_id: str
    supplier: str
    city: str
    hotel: str
    area: str
    stars: int
    rooms: int
    room: str
    check_in: date
    check_out: date
    rooms_left: int
    rate_plan: str
    cancellation: str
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
        self, journey: OriginDestination, adults: int, children: list[Child], max_stops: int
    ) -> list[FlightOffer]: ...


class Hotels(Protocol):
    async def availability(
        self, stay: StayQuestion, adults: int, children: list[Child]
    ) -> list[HotelOffer]: ...
