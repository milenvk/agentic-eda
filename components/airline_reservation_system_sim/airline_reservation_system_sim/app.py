"""The Airline Reservation System simulator: a REST flight supplier on the Amadeus shape.

A caller finds a city's code, searches offers, confirms an offer's price, holds seats with
an order, retrieves the order, and cancels it. A search for one journey finds one-way
offers; a search for several, posted as a body, finds return offers, each one airline's
flights in one fare for every journey at one price. The airline honours only the offers it made,
at the price it quoted, until they expire. An order is a hold: it lapses unless ticketed.
"""

import asyncio
import os
import threading
from datetime import UTC, date, datetime, timedelta
from itertools import count
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query

from supplier_world import world

from . import flights
from .flights import Party, Place
from .wire import (
    FlightOffer,
    FlightOffersSearch,
    FlightOrder,
    Location,
    Pricing,
    Reply,
    TicketingAgreement,
)

HOLD_MINUTES = int(os.environ.get("HOLD_MINUTES", "15"))
MOST_SEATS = 9
# Every answer waits this long, which is how a slow supplier is staged.
RESPONSE_DELAY_SECONDS = float(os.environ.get("RESPONSE_DELAY_SECONDS", "0"))

app = FastAPI(title="Airline Reservation System (simulator)")

offers: dict[str, FlightOffer] = {}
# FastAPI runs these endpoints in a pool of threads, so two searches may change the offers at once.
keeping = threading.Lock()
orders: dict[str, FlightOrder] = {}
order_numbers = count(1)


@app.middleware("http")
async def slow_vendor(request, call_next):
    await asyncio.sleep(RESPONSE_DELAY_SECONDS)
    return await call_next(request)


@app.get("/v1/reference-data/locations")
def find_locations(keyword: str) -> Reply[list[Location]]:
    cities = world.find_cities(keyword)
    return Reply(data=[Location(name=city.name, iata_code=city.code) for city in cities])


@app.get("/v2/shopping/flight-offers")
def search_flight_offers(
    origin: Annotated[str, Query(alias="originLocationCode")],
    destination: Annotated[str, Query(alias="destinationLocationCode")],
    on: Annotated[date, Query(alias="departureDate")],
    adults: int = 1,
    children: Annotated[int, Query(ge=0)] = 0,
    infants: Annotated[int, Query(ge=0)] = 0,
    non_stop: Annotated[bool, Query(alias="nonStop")] = False,
) -> Reply[list[FlightOffer]]:
    """Adults are 12 or older, children have a seat, and infants are held by an adult. The
    party is checked as a search posted is, and refused with the airline's reason."""
    party = _party(adults, children, infants)
    found = flights.search(_place(origin), _place(destination), on, party, non_stop)
    _keep(found)
    return Reply(data=found)


@app.post("/v2/shopping/flight-offers")
def search_journeys(body: FlightOffersSearch) -> Reply[list[FlightOffer]]:
    """One journey finds one-way offers, several journeys return offers, in travel order."""
    kinds = [traveler.traveler_type for traveler in body.travelers]
    adults = {t.id for t in body.travelers if t.traveler_type == "ADULT"}
    holding = [t.associated_adult_id for t in body.travelers if t.traveler_type == "HELD_INFANT"]
    if any(adult not in adults for adult in holding) or len(holding) != len(set(holding)):
        raise HTTPException(400, "each held infant names its adult, and an adult holds one infant at most")  # fmt: skip
    party = _party(kinds.count("ADULT"), kinds.count("CHILD"), len(holding))
    criteria = body.search_criteria
    filters = criteria.flight_filters if criteria else None
    restriction = filters.connection_restriction if filters else None
    non_stop = restriction is not None and restriction.max_number_of_connections == 0
    journeys = [
        (
            _place(journey.origin_location_code),
            _place(journey.destination_location_code),
            journey.departure_date_time_range.departure_date,
        )
        for journey in body.origin_destinations
    ]
    found = flights.search_journeys(journeys, party, non_stop)
    _keep(found)
    return Reply(data=found)


@app.post("/v1/shopping/flight-offers/pricing")
def confirm_price(body: Reply[Pricing]) -> Reply[Pricing]:
    confirmed = [_still_offered(offer.id) for offer in body.data.flight_offers]
    return Reply(data=Pricing(flight_offers=confirmed))


@app.post("/v1/booking/flight-orders", status_code=201)
def create_order(body: Reply[FlightOrder]) -> Reply[FlightOrder]:
    held = [_still_offered(offer.id) for offer in body.data.flight_offers]
    if not held:
        raise HTTPException(400, "an order holds one offer at least")
    airline = held[0].itineraries[0].segments[0].carrier_code  # the order is the airline's
    order = FlightOrder(
        id=f"{airline}{next(order_numbers):06d}",
        flight_offers=held,
        travelers=body.data.travelers,
        ticketing_agreement=TicketingAgreement(
            date_time=datetime.now(UTC) + timedelta(minutes=HOLD_MINUTES)
        ),
    )
    orders[order.id] = order
    return Reply(data=order)


@app.get("/v1/booking/flight-orders/{order_id}")
def retrieve_order(order_id: str) -> Reply[FlightOrder]:
    return Reply(data=_held(order_id))


@app.delete("/v1/booking/flight-orders/{order_id}", status_code=204)
def cancel_order(order_id: str) -> None:
    del orders[_held(order_id).id]


def _keep(found: list[FlightOffer]) -> None:
    """The offers made by a search, kept to be honoured; the offers past their expiry dropped."""
    now = datetime.now(UTC)
    with keeping:
        for offer_id in [offer_id for offer_id, offer in offers.items() if offer.expires_at <= now]:
            del offers[offer_id]
        offers.update({offer.id: offer for offer in found})


def _party(adults: int, children: int, infants: int) -> Party:
    if adults < 1:
        raise HTTPException(400, "a search has one adult at least")
    if adults + children > MOST_SEATS:
        raise HTTPException(400, f"one search seats {MOST_SEATS} travellers at most")
    if infants > adults:
        raise HTTPException(400, "an adult holds one infant at most")
    return Party(adults, children, infants)


def _place(code: str) -> Place:
    """A city code stands for every airport of the city, an airport code for itself."""
    code = code.upper()
    city = world.CITIES.get(code)
    if city is not None:
        return Place(city, city.airports)
    for city in world.CITIES.values():
        if code in city.airports:
            return Place(city, [code])
    raise HTTPException(400, f"{code} is no city code; see /v1/reference-data/locations")


def _still_offered(offer_id: str) -> FlightOffer:
    """The offer as the airline made it, whatever the caller sent back."""
    offer = offers.get(offer_id)
    if offer is None:
        raise HTTPException(400, f"the airline never made the offer {offer_id}")
    if offer.expires_at <= datetime.now(UTC):
        raise HTTPException(400, f"the offer {offer_id} has expired; search again")
    return offer


def _held(order_id: str) -> FlightOrder:
    order = orders.get(order_id)
    if order is None or order.ticketing_agreement.date_time <= datetime.now(UTC):
        orders.pop(order_id, None)  # a lapsed hold is gone, as if it had been cancelled
        raise HTTPException(404, f"no order {order_id} is held")
    return order
