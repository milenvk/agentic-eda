"""The acts' fixed amounts, checked on the simulators on the trip of every week over two years.

The acts' dates are counted from today, and the simulated prices change with the dates, so a
fixed amount is checked here on the trip of each of 104 days, one a week from today: the trip
asked for by the scripts when run on that day. The prices are read from the simulators' public
answers, asked as the Planner asks them: the airline's REST search, and the hotels' MCP tool
called over HTTP.

- Act 1's budget on everything holds the cheapest fare of each item meeting its wish (an upper
  bound of the cheapest option breaking nothing: the fares' times are not checked against each
  other here).
- Act 2's limit on the Lisbon hotel is below every hotel there with a pool, so the customer
  has a reason to raise it, and the limit raised by the act's rule holds one.
"""

import json
import os
import urllib.parse
import urllib.request
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from itertools import count

import pytest
from change_of_mind import rounded_up
from customer_channel import EVERYTHING_AT_MOST, LISBON, LISBON_AT_MOST, first_day, the_trip

from travel_agency.events.booking import TripItem, TripRequested

pytestmark = pytest.mark.amounts

WEEKS = 104  # a simulated today a week, for two years
AIRLINE = os.environ["AIRLINE_URL"]
HOTELS = os.environ["HOTEL_INVENTORY_URL"]


def nonstop(offer: dict) -> bool:
    return all(len(itinerary["segments"]) == 1 for itinerary in offer["itineraries"])


def quiet(offer: dict) -> bool:
    return "quiet" in offer["area"]


def pool(offer: dict) -> bool:
    return "pool" in offer["amenities"]


# Each item's wish, as the scoping turn reads the scripts' words.
WISHES = {1: nonstop, 2: lambda offer: True, 3: nonstop, 4: quiet, LISBON: pool}


def fare(offer: dict) -> float:
    return offer["price"]["total"]


def answer(request: urllib.request.Request) -> tuple[dict, str]:
    with urllib.request.urlopen(request, timeout=30) as response:
        return dict(response.headers), response.read().decode()


class Airline:
    """The airline's REST search: one journey's one-way offers, or several journeys' return
    offers."""

    def one_way(self, origin: str, destination: str, on: date, adults: int) -> list[dict]:
        query = urllib.parse.urlencode(
            {
                "originLocationCode": origin,
                "destinationLocationCode": destination,
                "departureDate": on.isoformat(),
                "adults": adults,
            }
        )
        _, body = answer(urllib.request.Request(f"{AIRLINE}/v2/shopping/flight-offers?{query}"))
        return json.loads(body)["data"]

    def journeys(self, journeys: list, adults: int) -> list[dict]:
        search = {
            "currencyCode": "USD",
            "originDestinations": [
                {
                    "id": str(n),
                    "originLocationCode": journey.origin,
                    "destinationLocationCode": journey.destination,
                    "departureDateTimeRange": {"date": journey.departure_date.isoformat()},
                }
                for n, journey in enumerate(journeys, 1)
            ],
            "travelers": [{"id": str(n), "travelerType": "ADULT"} for n in range(1, adults + 1)],
            "sources": ["GDS"],
        }
        sent = urllib.request.Request(
            f"{AIRLINE}/v2/shopping/flight-offers",
            data=json.dumps(search).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        _, body = answer(sent)
        return json.loads(body)["data"]


class Hotels:
    """The hotels' MCP tool, called as JSON-RPC over HTTP in one session."""

    def __init__(self) -> None:
        self.ids = count(1)
        self.session = None
        client = {"name": "integration-tests", "version": "1"}
        self.call("initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo=client)
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def send(self, message: dict) -> tuple[dict, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.session:
            headers["mcp-session-id"] = self.session
        sent = urllib.request.Request(
            HOTELS, data=json.dumps(message).encode(), headers=headers, method="POST"
        )
        headers, body = answer(sent)
        self.session = self.session or headers.get("mcp-session-id")
        return headers, body

    def call(self, method: str, **params) -> dict:
        number = next(self.ids)
        _, body = self.send({"jsonrpc": "2.0", "id": number, "method": method, "params": params})
        # The answer is one JSON-RPC message, sent as JSON or as a server-sent event.
        messages = [json.loads(line[5:]) for line in body.splitlines() if line.startswith("data:")]
        (reply,) = [m for m in messages or [json.loads(body)] if m.get("id") == number]
        assert "error" not in reply, reply
        return reply["result"]

    def availability(self, city: str, check_in: date, check_out: date, rooms: int, adults: int):
        question = {
            "city": city,
            "check_in": check_in.isoformat(),
            "check_out": check_out.isoformat(),
            "rooms": rooms,
            "adults": adults,
            "child_ages": [],
        }
        result = self.call("tools/call", name="search_availability", arguments=question)
        assert not result["isError"], result["content"]
        return result["structuredContent"]["offers"]


def cheapest(item: TripItem, trip: TripRequested, airline: Airline, hotels: Hotels) -> Decimal:
    """The cheapest fare of an item meeting its wish, for its parties: a journey's one-way fares
    added up, or a return fare of all its journeys, whichever is less; a stay at a room a party,
    as booking asks for it."""
    adults = sum(p.adults for p in trip.parties if p.party in {i.party for i in item.parties})
    wanted, meets = item.wanted, WISHES[item.item]

    def least(offers: list[dict], price) -> Decimal | None:
        prices = [Decimal(repr(price(offer))) for offer in offers if meets(offer)]
        return min(prices, default=None)

    if wanted.kind == "stay":
        offers = hotels.availability(
            wanted.city, wanted.check_in, wanted.check_out, len(item.parties), adults
        )
        found = least(offers, lambda offer: offer["total"])
        assert found is not None, (item.item, wanted)
        return found
    one_ways = [
        least(airline.one_way(j.origin, j.destination, j.departure_date, adults), fare)
        for j in wanted.journeys
    ]
    found = [sum(one_ways)] if None not in one_ways else []
    if len(wanted.journeys) > 1:
        both = least(airline.journeys(wanted.journeys, adults), fare)
        found += [both] if both is not None else []
    assert found, (item.item, wanted)
    return min(found)


def test_the_acts_amounts_hold_on_the_trips_of_two_years_of_days():
    airline, hotels = Airline(), Hotels()
    today = datetime.now(UTC).date()
    missed = []
    margins, totals = [], []
    for week in range(WEEKS):
        on = today + timedelta(weeks=week)
        trip = the_trip(conversation_id="amounts", today=on)
        least = {item.item: cheapest(item, trip, airline, hotels) for item in trip.items}
        # Act 1: an option breaking nothing is within the budget on everything.
        totals.append(sum(least.values()))
        if totals[-1] > EVERYTHING_AT_MOST:
            missed.append(f"{first_day(on)}: the cheapest wished fares add up to {totals[-1]}")
        # Act 2: every hotel with a pool passes the limit, and the raised limit holds one.
        passed_by = least[LISBON] - LISBON_AT_MOST
        margins.append(passed_by)
        if passed_by <= 0:
            missed.append(f"{first_day(on)}: a hotel with a pool at {least[LISBON]}")
        by = rounded_up(passed_by)
        assert by % 100 == 0 and by - 100 < passed_by <= by, (passed_by, by)
    assert missed == []
    print(
        f"{WEEKS} trips, {first_day(today)} to {first_day(on)}: the cheapest hotel with a pool "
        f"passes {LISBON_AT_MOST} by {min(margins)} at the least; the cheapest wished fares add "
        f"up to {max(totals)} at the most, against {EVERYTHING_AT_MOST}"
    )
