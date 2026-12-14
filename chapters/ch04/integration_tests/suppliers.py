"""The two simulators' public search routes, asked as the Planner asks them: the airline's REST
search, and the hotels' MCP tool called over HTTP. The simulated prices change with the calendar
date, so a walk's premise resting on a price is read here, on the days of the run, and never
from the simulated world itself.
"""

import json
import os
import urllib.parse
import urllib.request
from datetime import date
from decimal import Decimal
from itertools import count

AIRLINE = os.environ["AIRLINE_URL"]
HOTELS = os.environ["HOTEL_INVENTORY_URL"]

Journey = tuple[str, str, date]  # origin, destination, day of departure


def answer(request: urllib.request.Request) -> tuple[dict, str]:
    with urllib.request.urlopen(request, timeout=30) as response:
        return dict(response.headers), response.read().decode()


def price(offer: dict) -> Decimal:
    return Decimal(repr(offer["price"]["total"]))


class Airline:
    """The airline's REST search: one journey's one-way offers, or several journeys' return
    offers. The same search finds the same offers on every run, so a cheapest way found is kept
    for the next asking."""

    def __init__(self) -> None:
        self._found: dict[tuple, Decimal] = {}

    def one_way(self, journey: Journey, adults: int) -> list[dict]:
        origin, destination, on = journey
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

    def journeys(self, journeys: list[Journey], adults: int) -> list[dict]:
        search = {
            "currencyCode": "USD",
            "originDestinations": [
                {
                    "id": str(n),
                    "originLocationCode": origin,
                    "destinationLocationCode": destination,
                    "departureDateTimeRange": {"date": on.isoformat()},
                }
                for n, (origin, destination, on) in enumerate(journeys, 1)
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

    def ways(self, journeys: list[Journey], adults: int) -> int:
        """The ways to fly the journeys: each return offer of them all, and each set of one-way
        offers, one a journey."""
        found = 1
        for journey in journeys:
            found *= len(self.one_way(journey, adults))
        return found + (len(self.journeys(journeys, adults)) if len(journeys) > 1 else 0)

    def cheapest(self, journeys: list[Journey], adults: int) -> Decimal:
        """The cheapest way to fly the journeys: each journey's cheapest one-way fare added up,
        or the cheapest return fare of them all, whichever is less."""
        asked = (tuple(journeys), adults)
        if asked not in self._found:
            found = [sum(min(price(o) for o in self.one_way(j, adults)) for j in journeys)]
            if len(journeys) > 1:
                found += [price(o) for o in self.journeys(journeys, adults)]
            self._found[asked] = min(found)
        return self._found[asked]


class Hotels:
    """The hotels' MCP tool, called as JSON-RPC over HTTP in one session. The same search finds
    the same offers on every run, so a cheapest stay found is kept for the next asking."""

    def __init__(self) -> None:
        self.ids = count(1)
        self.session = None
        self._found: dict[tuple, Decimal] = {}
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

    def availability(
        self, city: str, check_in: date, check_out: date, rooms: int, adults: int
    ) -> list[dict]:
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

    def cheapest(self, city: str, check_in: date, check_out: date, rooms: int, adults: int):
        """The cheapest stay of any hotel with the rooms asked for."""
        asked = (city, check_in, check_out, rooms, adults)
        if asked not in self._found:
            offers = self.availability(*asked)
            self._found[asked] = min(Decimal(repr(offer["total"])) for offer in offers)
        return self._found[asked]
