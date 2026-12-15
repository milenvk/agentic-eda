"""Unit tests for the Planner's supplier clients, against stand-ins answering as each supplier does.

The suppliers' own suites test the simulators. Here the subject is the translation: a
question in the supplier's terms, and its answer in the Planner's.
"""

import asyncio
import json
from datetime import date
from decimal import Decimal

import httpx
import pytest
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.shared.exceptions import MCPError
from mcp.types import INTERNAL_ERROR, INVALID_PARAMS, INVALID_REQUEST, METHOD_NOT_FOUND

from planner import suppliers_clients
from planner.suppliers import StayQuestion, TooFewRooms
from planner.suppliers_clients import AirlineClient, HotelsClient
from travel_agency.events.planning import Child, OriginDestination

TO_LISBON = OriginDestination(origin="NYC", destination="LIS", departure_date=date(2026, 10, 1))
BACK_HOME = OriginDestination(origin="LIS", destination="NYC", departure_date=date(2026, 10, 5))
IN_LISBON = StayQuestion(
    city="LIS", check_in=date(2026, 10, 1), check_out=date(2026, 10, 4), rooms=1
)


def segment(carrier, number, origin, departs, destination, arrives) -> dict:
    return {
        "departure": {"iataCode": origin, "at": departs},
        "arrival": {"iataCode": destination, "at": arrives},
        "carrierCode": carrier,
        "number": number,
    }


FARE_RULES = [
    {"category": "EXCHANGE", "maxPenaltyAmount": 150.0, "notApplicable": False},
    {"category": "REFUND", "maxPenaltyAmount": None, "notApplicable": True},
]
ONE_STOP_OFFER = {
    "type": "flight-offer",
    "id": "WW393+WW233-20261001-BASIC-2ADT0CHD0INF",
    "itineraries": [
        {
            "segments": [
                segment("WW", "393", "EWR", "2026-10-01T11:00:00Z", "LHR", "2026-10-01T18:27:00Z"),
                segment("WW", "233", "LHR", "2026-10-01T19:57:00Z", "LIS", "2026-10-01T22:27:00Z"),
            ]
        }
    ],
    "price": {"currency": "USD", "total": 814.87},
    "brandedFare": "BASIC",
    "fareRules": FARE_RULES,
    "expiresAt": "2026-09-20T22:30:00Z",
}
RETURN_OFFER = {
    "type": "flight-offer",
    "id": "KZ41-20261001_KZ42-20261005-FLEX-2ADT0CHD0INF",
    "itineraries": [
        {
            "segments": [
                segment("KZ", "41", "JFK", "2026-10-01T20:00:00Z", "LIS", "2026-10-02T03:00:00Z")
            ]
        },
        {
            "segments": [
                segment("KZ", "42", "LIS", "2026-10-05T10:00:00Z", "JFK", "2026-10-05T18:00:00Z")
            ]
        },
    ],
    "price": {"currency": "USD", "total": 1203.1},
    "brandedFare": "FLEX",
    "fareRules": [
        {"category": "EXCHANGE", "maxPenaltyAmount": 0.0, "notApplicable": False},
        {"category": "REFUND", "maxPenaltyAmount": 100.0, "notApplicable": False},
    ],
    "expiresAt": "2026-09-20T22:30:00Z",
}


def airline_answering(asked: list[httpx.Request]) -> AirlineClient:
    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        if request.method == "POST":
            body = json.loads(request.content)
            if any(j["destinationLocationCode"] == "XXX" for j in body["originDestinations"]):
                return httpx.Response(400, json={"detail": "XXX is no city code"})
            return httpx.Response(200, json={"data": [RETURN_OFFER]})
        if request.url.params["destinationLocationCode"] == "XXX":
            return httpx.Response(400, json={"detail": "XXX is no city code"})
        return httpx.Response(200, json={"data": [ONE_STOP_OFFER]})

    client = AirlineClient("http://airline")
    stand_in = httpx.MockTransport(answer)
    client._http = httpx.AsyncClient(transport=stand_in, base_url="http://airline")
    return client


FAMILY = [
    Child(age=1, own_seat=False),  # the airline's infant
    Child(age=1, own_seat=True),  # seated, so the airline's child
    Child(age=7, own_seat=True),
    Child(age=15, own_seat=True),  # the airline's adult, from 12 on
]


async def test_the_airline_is_asked_in_its_own_terms():
    asked = []
    await airline_answering(asked).search(TO_LISBON, 2, FAMILY)

    assert dict(asked[-1].url.params) == {
        "originLocationCode": "NYC",  # the city's code, covering JFK and Newark
        "destinationLocationCode": "LIS",
        "departureDate": "2026-10-01",
        "adults": "3",
        "children": "2",
        "infants": "1",
    }  # every offer: no stop is ruled out by the question


async def test_a_flight_offer_is_answered_in_the_planners_terms():
    (offer,) = await airline_answering([]).search(TO_LISBON, 2, [])

    (journey,) = offer.itineraries
    first, onward = journey.segments
    assert (first.carrier, first.number, onward.number) == ("WW", "393", "233")
    assert (first.origin, first.destination, onward.destination) == ("EWR", "LHR", "LIS")
    assert (journey.stops, journey.layovers, journey.minutes) == (1, [90], 687)
    assert journey.departs.isoformat() == "2026-10-01T11:00:00+00:00"  # the first takeoff
    assert journey.arrives.isoformat() == "2026-10-01T22:27:00+00:00"  # the last landing
    assert (offer.airline, offer.fare) == ("WW", "BASIC")
    assert offer.fare_conditions == "exchange for 150, no refund"
    assert (offer.price.amount, offer.price.currency) == (Decimal("814.87"), "USD")  # exact
    assert offer.offer_id == ONE_STOP_OFFER["id"]  # the supplier's offer, as made


async def test_return_offers_are_asked_for_every_journey_at_once_in_the_airlines_terms():
    asked = []
    (offer,) = await airline_answering(asked).search_return([TO_LISBON, BACK_HOME], 2, FAMILY)

    sent = json.loads(asked[-1].content)
    assert (asked[-1].method, asked[-1].url.path) == ("POST", "/v2/shopping/flight-offers")
    assert [
        (
            j["id"],
            j["originLocationCode"],
            j["destinationLocationCode"],
            j["departureDateTimeRange"]["date"],
        )
        for j in sent["originDestinations"]
    ] == [("1", "NYC", "LIS", "2026-10-01"), ("2", "LIS", "NYC", "2026-10-05")]
    kinds = [t["travelerType"] for t in sent["travelers"]]
    assert sorted(kinds) == ["ADULT", "ADULT", "ADULT", "CHILD", "CHILD", "HELD_INFANT"]
    infant = next(t for t in sent["travelers"] if t["travelerType"] == "HELD_INFANT")
    assert infant["associatedAdultId"] in {
        t["id"] for t in sent["travelers"] if t["travelerType"] == "ADULT"
    }
    assert "searchCriteria" not in sent  # every offer: no stop is ruled out by the question

    out, back = offer.itineraries  # one offer, one itinerary a journey, one price, one fare
    assert (out.segments[0].number, back.segments[0].number) == ("41", "42")
    assert (offer.airline, offer.fare, offer.price.amount) == ("KZ", "FLEX", Decimal("1203.10"))
    assert offer.fare_conditions == "free exchange, refund for 100"


async def test_the_airlines_refusal_is_an_error_carrying_its_reason():
    nowhere = TO_LISBON.model_copy(update={"destination": "XXX"})
    with pytest.raises(LookupError, match="XXX is no city code"):
        await airline_answering([]).search(nowhere, 2, [])
    with pytest.raises(LookupError, match="XXX is no city code"):
        await airline_answering([]).search_return([nowhere, BACK_HOME], 2, [])


def airline_refusing(status: int, **body) -> AirlineClient:
    client = AirlineClient("http://airline")
    client._http = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(status, **body)),
        base_url="http://airline",
    )
    return client


@pytest.mark.parametrize(
    "status, body, reason",
    [
        (
            422,
            {
                "json": {
                    "detail": [
                        {
                            "loc": ["query", "adults"],
                            "msg": "Input should be less than or equal to 9",
                        }
                    ]
                }
            },
            "adults: Input should be less than or equal to 9",
        ),
        (404, {"text": "Not Found"}, "Not Found"),
        (409, {"json": {"detail": "the search is busy"}}, "the search is busy"),
        (400, {}, "the airline answered 400"),
    ],
    ids=["a check of its fields", "a path it does not know", "another refusal", "no reason given"],
)
async def test_every_4xx_answer_of_the_airline_is_its_refusal_with_its_reason(status, body, reason):
    for asking in (
        lambda c: c.search(TO_LISBON, 10, []),
        lambda c: c.search_return([TO_LISBON, BACK_HOME], 10, []),
    ):
        with pytest.raises(LookupError) as refused:
            await asking(airline_refusing(status, **body))
        assert str(refused.value) == reason


async def test_a_5xx_answer_of_the_airline_is_no_refusal():
    with pytest.raises(httpx.HTTPStatusError):
        await airline_refusing(503, text="down").search(TO_LISBON, 2, [])


def hotels_answering() -> HotelsClient:
    supplier = MCPServer("a stand-in for the hotels")

    @supplier.tool()
    def search_availability(
        city: str, check_in: date, check_out: date, rooms: int, adults: int, child_ages: list[int]
    ) -> dict[str, list[dict] | bool]:
        if city == "XXX":
            raise ToolError("no single city is called XXX")
        if city == "CROWDED":  # an error worded as too few rooms is still an error
            raise ToolError("5 guests do not fit in 1 rooms")
        guests = adults + len(child_ages)
        if guests > rooms * 4:
            return {"offers": [], "too_few_rooms": True}
        offer = {
            "offer_id": f"LIS1-20261001-3N-FLEXIBLE-{rooms}R{guests}G",
            "hotel": "Pátio das Andorinhas",
            "area": "Alfama, quiet hillside lanes",
            "stars": 3,
            "amenities": ["breakfast included", "laundry"],
            "check_in": check_in.isoformat(),
            "check_out": check_out.isoformat(),
            "rooms_left": 1,
            "rooms": rooms,
            "room": "family" if guests > 2 else "double",
            "rate_plan": "FLEXIBLE",
            "cancellation": "free cancellation until 48 hours before arrival",
            "free_cancellation_until": 48,
            "total": 397.36 * rooms,
            "currency": "USD",
            "expires_at": "2026-09-20T22:30:00Z",
        }
        return {"offers": [offer], "too_few_rooms": False}

    return HotelsClient(supplier)  # an MCP client connects to a server object as to a URL


async def test_a_room_offer_is_answered_in_the_planners_terms():
    (offer,) = await hotels_answering().availability(IN_LISBON, 2, [Child(age=7, own_seat=True)])

    assert (offer.city, offer.hotel, offer.rooms_left) == ("LIS", "Pátio das Andorinhas", 1)
    assert (offer.rooms, offer.room, offer.rate_plan) == (1, "family", "FLEXIBLE")
    assert offer.offer_id.endswith("1R3G")  # the rooms and the guests, as they were asked for
    assert (offer.check_in, offer.check_out) == (date(2026, 10, 1), date(2026, 10, 4))
    assert (offer.total.amount, offer.total.currency) == (Decimal("397.36"), "USD")
    assert offer.supplier == "Hotel Reservation System"
    assert offer.stars == 3  # carried through, since wishes ask for it
    assert offer.amenities == ["breakfast included", "laundry"]
    assert (offer.cancellation, offer.free_cancellation_until) == (
        "free cancellation until 48 hours before arrival",
        48,
    )


async def test_too_few_rooms_for_the_parties_is_a_refusal_of_its_own():
    """The hotels answer too few rooms by a field: the client reads the field, and no words."""
    with pytest.raises(TooFewRooms, match=r"too few rooms for the parties \(1 asked\)"):
        await hotels_answering().availability(IN_LISBON, 5, [])


async def test_an_error_of_the_hotels_worded_as_too_few_rooms_is_a_plain_refusal():
    crowded = IN_LISBON.model_copy(update={"city": "CROWDED"})
    with pytest.raises(LookupError, match="do not fit") as refused:
        await hotels_answering().availability(crowded, 5, [])
    assert not isinstance(refused.value, TooFewRooms)


async def test_the_hotels_refusal_is_an_error_carrying_their_reason():
    nowhere = IN_LISBON.model_copy(update={"city": "XXX"})
    with pytest.raises(LookupError, match="XXX"):
        await hotels_answering().availability(nowhere, 2, [])


@pytest.mark.parametrize("code", [INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS])
async def test_an_mcp_error_of_the_question_is_the_hotels_refusal_with_its_reason(
    code, monkeypatch
):
    class Refusing:
        def __init__(self, url):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def call_tool(self, name, arguments):
            raise MCPError(code, "the question is not one the hotels take")

    monkeypatch.setattr(suppliers_clients, "McpClient", Refusing)

    with pytest.raises(LookupError, match="the question is not one the hotels take"):
        await HotelsClient("http://hotels/mcp").availability(IN_LISBON, 2, [])


async def test_an_mcp_error_of_the_hotels_own_is_no_refusal(monkeypatch):
    class Failing:
        def __init__(self, url):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def call_tool(self, name, arguments):
            raise MCPError(INTERNAL_ERROR, "Server returned an error response")

    monkeypatch.setattr(suppliers_clients, "McpClient", Failing)

    with pytest.raises(MCPError):
        await HotelsClient("http://hotels/mcp").availability(IN_LISBON, 2, [])


def test_each_client_is_chosen_by_its_setting(monkeypatch):
    monkeypatch.setenv("AIRLINE_URL", "http://airline:8000")
    monkeypatch.setenv("HOTEL_INVENTORY_URL", "http://hotels:8000/mcp")

    assert isinstance(suppliers_clients.airline(), AirlineClient)
    assert isinstance(suppliers_clients.hotels(), HotelsClient)


@pytest.mark.parametrize("setting", ["AIRLINE_URL", "HOTEL_INVENTORY_URL"])
def test_a_supplier_that_is_not_configured_says_which_setting_is_missing(setting, monkeypatch):
    monkeypatch.delenv(setting, raising=False)
    client = suppliers_clients.airline() if setting == "AIRLINE_URL" else suppliers_clients.hotels()
    with pytest.raises(RuntimeError, match=setting):
        asyncio.run(
            client.search(TO_LISBON, 1, [])
            if setting == "AIRLINE_URL"
            else client.availability(IN_LISBON, 1, [])
        )
    if setting == "AIRLINE_URL":
        with pytest.raises(RuntimeError, match=setting):
            asyncio.run(client.search_return([TO_LISBON, BACK_HOME], 1, []))
