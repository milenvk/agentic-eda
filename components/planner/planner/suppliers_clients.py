"""The Planner's clients for its two suppliers, each reached over the supplier's own protocol.

A client translates: it asks in the supplier's terms and answers in the Planner's, so the
graph never sees a supplier's field names. Every answer refusing the question (an HTTP answer
of 400 to 499 from the airline; a tool's error, or an MCP error of the question, from the
hotels) is the supplier's refusal, a LookupError carrying its reason, and the plan of the item
has no alternative; any other failure raises as it is. The hotels answer rooms too few for the
parties by the field `too_few_rooms`, read as `TooFewRooms`: no client reads a supplier's words
to decide.
"""

import os
from decimal import Decimal

import httpx
from mcp import Client as McpClient
from mcp.shared.exceptions import MCPError
from mcp.types import INVALID_PARAMS, INVALID_REQUEST, METHOD_NOT_FOUND

from travel_agency.events.planning import Child, FlightSegment, Money, OriginDestination

from .suppliers import (
    Airline,
    FlightOffer,
    HotelOffer,
    Hotels,
    Itinerary,
    StayQuestion,
    TooFewRooms,
)

# an MCP error of the question asked
QUESTION_ERRORS = (INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS)
AIRLINE = "Airline Reservation System"
HOTELS = "Hotel Reservation System"


class AirlineClient:
    """The airline's REST API, on the Amadeus self-service shape."""

    def __init__(self, url: str) -> None:
        self._http = httpx.AsyncClient(base_url=url, timeout=30)

    async def search(
        self, journey: OriginDestination, adults: int, children: list[Child]
    ) -> list[FlightOffer]:
        adult, child, infant = _passengers(adults, children)
        found = await self._answer(
            self._http.get(
                "/v2/shopping/flight-offers",
                params={
                    "originLocationCode": journey.origin,
                    "destinationLocationCode": journey.destination,
                    "departureDate": journey.departure_date.isoformat(),
                    "adults": adult,
                    "children": child,
                    "infants": infant,
                },
            )
        )
        return [_flight_offer(offer) for offer in found]

    async def search_return(
        self, journeys: list[OriginDestination], adults: int, children: list[Child]
    ) -> list[FlightOffer]:
        adult, child, infant = _passengers(adults, children)
        travelers = [{"id": str(n), "travelerType": "ADULT"} for n in range(1, adult + 1)]
        travelers += [{"id": str(adult + n), "travelerType": "CHILD"} for n in range(1, child + 1)]
        travelers += [
            {
                "id": str(adult + child + n),
                "travelerType": "HELD_INFANT",
                "associatedAdultId": str(n),
            }
            for n in range(1, infant + 1)
        ]
        body = {
            "currencyCode": "USD",
            "originDestinations": [
                {
                    "id": str(n),
                    "originLocationCode": journey.origin,
                    "destinationLocationCode": journey.destination,
                    "departureDateTimeRange": {"date": journey.departure_date.isoformat()},
                }
                for n, journey in enumerate(journeys, start=1)
            ],
            "travelers": travelers,
            "sources": ["GDS"],
        }
        found = await self._answer(self._http.post("/v2/shopping/flight-offers", json=body))
        return [_flight_offer(offer) for offer in found]

    @staticmethod
    async def _answer(sent) -> list[dict]:
        response = await sent
        if 400 <= response.status_code < 500:
            raise LookupError(_reason(response))  # the airline's refusal, for its own reason
        response.raise_for_status()
        return response.json()["data"]


def _reason(response: httpx.Response) -> str:
    """The airline's reason for refusing: its `detail`, each check failed by a field, or the
    answer's text."""
    try:
        detail = response.json().get("detail")
    except ValueError:
        detail = None
    if isinstance(detail, str) and detail:
        return detail
    if isinstance(detail, list) and detail:
        return "; ".join(
            f"{_field(check)}{check.get('msg', check)}" if isinstance(check, dict) else str(check)
            for check in detail
        )
    return response.text.strip() or f"the airline answered {response.status_code}"


def _field(check: dict) -> str:
    """The field named by a check failed, such as `adults: `; nothing where none is named."""
    place = [str(part) for part in check.get("loc", []) if part not in ("query", "body")]
    return f"{'.'.join(place)}: " if place else ""


def _passengers(adults: int, children: list[Child]) -> tuple[int, int, int]:
    """The airline's adults, children, and infants: an airline's adult is 12 or older, its
    child has a seat, and its infant is held."""
    seated = [child for child in children if child.own_seat]
    return (
        adults + sum(1 for child in seated if child.age >= 12),
        sum(1 for child in seated if child.age < 12),
        len(children) - len(seated),
    )


class HotelsClient:
    """The hotels' inventory, a tool on the supplier's MCP server."""

    def __init__(self, url: str) -> None:
        self._url = url

    async def availability(
        self, stay: StayQuestion, adults: int, children: list[Child]
    ) -> list[HotelOffer]:
        question = {
            "city": stay.city,
            "check_in": stay.check_in.isoformat(),
            "check_out": stay.check_out.isoformat(),
            "rooms": stay.rooms,
            "adults": adults,
            "child_ages": [child.age for child in children],
        }
        try:
            async with McpClient(self._url) as client:
                result = await client.call_tool("search_availability", question)
        except MCPError as failed:
            if failed.code in QUESTION_ERRORS:
                raise LookupError(failed.message) from failed  # the hotels refused the question
            raise
        if result.is_error:
            raise LookupError(result.content[0].text)
        answer = result.structured_content
        if answer["too_few_rooms"]:  # the field is read, and no words of the hotels
            raise TooFewRooms(f"too few rooms for the parties ({stay.rooms} asked)")
        return [_hotel_offer(stay.city, offer) for offer in answer["offers"]]


def _flight_offer(offer: dict) -> FlightOffer:
    itineraries = [
        Itinerary(
            segments=[
                FlightSegment(
                    carrier=segment["carrierCode"],
                    number=segment["number"],
                    origin=segment["departure"]["iataCode"],
                    destination=segment["arrival"]["iataCode"],
                    departs=segment["departure"]["at"],
                    arrives=segment["arrival"]["at"],
                )
                for segment in itinerary["segments"]
            ]
        )
        for itinerary in offer["itineraries"]
    ]
    return FlightOffer(
        offer_id=offer["id"],
        supplier=AIRLINE,
        airline=itineraries[0].segments[0].carrier,  # the shape names no seller: the first carrier
        itineraries=itineraries,
        fare=offer["brandedFare"],
        fare_conditions=", ".join(_in_words(rule) for rule in offer["fareRules"]),
        price=_money(offer["price"]["total"], offer["price"]["currency"]),
        valid_until=offer["expiresAt"],
    )


def _money(amount: float, currency: str) -> Money:
    """A supplier's price, given as a number, read once into an exact amount from its shortest
    decimal text: 814.87 is 814.87, and never 814.8699999999999."""
    return Money(amount=Decimal(repr(amount)), currency=currency)


def _in_words(rule: dict) -> str:
    """A fare rule as a customer would read it: `exchange for 150`, `no refund`."""
    action = rule["category"].lower()
    if rule["notApplicable"]:
        return f"no {action}"
    penalty = rule["maxPenaltyAmount"]
    return f"{action} for {penalty:,.0f}" if penalty else f"free {action}"


def _hotel_offer(city: str, offer: dict) -> HotelOffer:
    return HotelOffer(
        offer_id=offer["offer_id"],
        supplier=HOTELS,
        city=city,
        hotel=offer["hotel"],
        area=offer["area"],
        stars=offer["stars"],
        amenities=offer["amenities"],
        rooms=offer["rooms"],
        room=offer["room"],
        check_in=offer["check_in"],
        check_out=offer["check_out"],
        rooms_left=offer["rooms_left"],
        rate_plan=offer["rate_plan"],
        cancellation=offer["cancellation"],
        free_cancellation_until=offer["free_cancellation_until"],
        total=_money(offer["total"], offer["currency"]),
        valid_until=offer["expires_at"],
    )


class _NotConnected:
    """Stands where a client will be until its supplier's address is configured."""

    def __init__(self, setting: str) -> None:
        self._setting = setting

    def _refuse(self):
        raise RuntimeError(f"{self._setting} is not set, so this supplier cannot be reached")

    async def search(
        self, journey: OriginDestination, adults: int, children: list[Child]
    ) -> list[FlightOffer]:
        self._refuse()

    async def search_return(
        self, journeys: list[OriginDestination], adults: int, children: list[Child]
    ) -> list[FlightOffer]:
        self._refuse()

    async def availability(
        self, stay: StayQuestion, adults: int, children: list[Child]
    ) -> list[HotelOffer]:
        self._refuse()


def airline() -> Airline:
    """The Airline Reservation System, at `AIRLINE_URL`."""
    url = os.environ.get("AIRLINE_URL")
    return AirlineClient(url) if url else _NotConnected("AIRLINE_URL")


def hotels() -> Hotels:
    """The Hotel Reservation System's inventory, an MCP server at `HOTEL_INVENTORY_URL`."""
    url = os.environ.get("HOTEL_INVENTORY_URL")
    return HotelsClient(url) if url else _NotConnected("HOTEL_INVENTORY_URL")
