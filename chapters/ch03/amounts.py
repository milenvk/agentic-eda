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

`demos.sh` runs `python demos.py amounts` once the acts have ended, beside the running
simulators, at the addresses `AIRLINE_URL` and `HOTEL_INVENTORY_URL`.
"""

import json
import os
import urllib.parse
import urllib.request
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from itertools import count

from change_of_mind import rounded_up
from customer_channel import EVERYTHING_AT_MOST, LISBON, LISBON_AT_MOST, first_day, the_trip

from travel_agency.events.booking import TripItem, TripRequested

WEEKS = 104  # a simulated today a week, for two years


def nonstop(offer: dict) -> bool:
    return all(len(itinerary["segments"]) == 1 for itinerary in offer["itineraries"])


def quiet(offer: dict) -> bool:
    return "quiet" in offer["area"]


def pool(offer: dict) -> bool:
    return "pool" in offer["amenities"]


# Each item's wish, as the scoping turn reads the scripts' words.
WISHES = {1: nonstop, 2: lambda offer: True, 3: nonstop, 4: quiet, LISBON: pool}


def answer(request: urllib.request.Request) -> tuple[dict, str]:
    with urllib.request.urlopen(request, timeout=30) as response:
        return dict(response.headers), response.read().decode()


class Airline:
    """The airline's REST search: one journey's one-way offers, or several journeys' return
    offers."""

    def __init__(self, url: str) -> None:
        self.url = url

    def one_way(self, origin: str, destination: str, on: date, adults: int) -> list[dict]:
        query = urllib.parse.urlencode(
            {
                "originLocationCode": origin,
                "destinationLocationCode": destination,
                "departureDate": on.isoformat(),
                "adults": adults,
            }
        )
        _, body = answer(urllib.request.Request(f"{self.url}/v2/shopping/flight-offers?{query}"))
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
            f"{self.url}/v2/shopping/flight-offers",
            data=json.dumps(search).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        _, body = answer(sent)
        return json.loads(body)["data"]


class Hotels:
    """The hotels' MCP tool, called as JSON-RPC over HTTP in one session."""

    def __init__(self, url: str) -> None:
        self.url = url
        self.ids = count(1)
        self.session = None
        client = {"name": "demos", "version": "1"}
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
            self.url, data=json.dumps(message).encode(), headers=headers, method="POST"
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
        if "error" in reply:
            raise RuntimeError(f"the hotels answered {method} with {reply['error']}")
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
        if result["isError"]:
            raise RuntimeError(f"the hotels refused {question}: {result['content']}")
        return result["structuredContent"]["offers"]


def cheapest(item: TripItem, trip: TripRequested, airline, hotels) -> Decimal | None:
    """The cheapest fare of an item meeting its wish, for its parties: a journey's one-way fares
    added up, or a return fare of all its journeys, whichever is less; a stay at a room a party,
    as booking asks for it. None where no fare meets the wish."""
    adults = sum(p.adults for p in trip.parties if p.party in {i.party for i in item.parties})
    wanted, meets = item.wanted, WISHES[item.item]

    def least(offers: list[dict], price) -> Decimal | None:
        prices = [Decimal(repr(price(offer))) for offer in offers if meets(offer)]
        return min(prices, default=None)

    if wanted.kind == "stay":
        offers = hotels.availability(
            wanted.city, wanted.check_in, wanted.check_out, len(item.parties), adults
        )
        return least(offers, lambda offer: offer["total"])
    fare = lambda offer: offer["price"]["total"]  # noqa: E731
    one_ways = [
        least(airline.one_way(j.origin, j.destination, j.departure_date, adults), fare)
        for j in wanted.journeys
    ]
    found = [sum(one_ways)] if None not in one_ways else []
    if len(wanted.journeys) > 1:
        both = least(airline.journeys(wanted.journeys, adults), fare)
        found += [both] if both is not None else []
    return min(found, default=None)


def week_found(on: date, least: dict[int, Decimal | None]) -> list[str]:
    """What the trip asked for on the day given misses, from the cheapest fare of each item
    meeting its wish: none when both amounts hold."""
    day = first_day(on)
    missing = [item for item, fare in least.items() if fare is None]
    if missing:
        return [f"{day}: no fare meets the wish of item {item}" for item in missing]
    found = []
    total = sum(least.values())
    if total > EVERYTHING_AT_MOST:
        found.append(f"{day}: the cheapest wished fares add up to {total}")
    passed_by = least[LISBON] - LISBON_AT_MOST
    if passed_by <= 0:
        found.append(f"{day}: a hotel with a pool at {least[LISBON]}")
    else:
        by = rounded_up(passed_by)
        if not (by % 100 == 0 and by - 100 < passed_by <= by):
            found.append(f"{day}: {passed_by} rounded up to the next hundred is {by}")
    return found


def check() -> int:
    """Ask the simulators for the trip of every week over two years, and exit 0 when both
    amounts hold on every one."""
    airline = Airline(os.environ["AIRLINE_URL"])
    hotels = Hotels(os.environ["HOTEL_INVENTORY_URL"])
    today = datetime.now(UTC).date()
    found, margins, totals = [], [], []
    for week in range(WEEKS):
        on = today + timedelta(weeks=week)
        trip = the_trip(conversation_id="amounts", today=on)
        least = {item.item: cheapest(item, trip, airline, hotels) for item in trip.items}
        found += week_found(on, least)
        if None not in least.values():
            totals.append(sum(least.values()))
            margins.append(least[LISBON] - LISBON_AT_MOST)
    if found:
        print("The acts' amounts do not hold:", *found, sep="\n  ", flush=True)
        return 1
    print(
        f"{WEEKS} trips, {first_day(today)} to {first_day(on)}: the cheapest hotel with a pool "
        f"passes {LISBON_AT_MOST} by {min(margins)} at the least; the cheapest wished fares add "
        f"up to {max(totals)} at the most, against {EVERYTHING_AT_MOST}",
        flush=True,
    )
    return 0
