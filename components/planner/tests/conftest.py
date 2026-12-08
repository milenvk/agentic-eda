"""Fakes for the Planner's tests: a model answering on cue, and two suppliers.

No model and no simulator are involved. The fake model gives the judgement a test asks
for, so what is tested is the graph: its routing, its searches, its validator, its order,
and what the plan carries.
"""

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from agentic_eda.envelope import ContextAttributes
from planner.graph import Choice, FlightsBrief, Order, StayBrief
from planner.suppliers import FlightOffer, HotelOffer, TooFewRooms
from travel_agency.events.planning import FlightSegment, Money, PlanRequested

SOON = datetime.now(UTC) + timedelta(hours=2)
GONE = datetime.now(UTC) - timedelta(hours=1)  # the end of an offer's validity, already past
WISHES = "Wishes for this item:\n1. nonstop if we can\n\nWishes for the whole trip:\n1. quiet"


def usd(amount) -> Money:
    return Money(amount=Decimal(str(amount)), currency="USD")


def journey(origin: str, destination: str, on: str, days_before=None, days_after=None) -> dict:
    window = {"days_before": days_before, "days_after": days_after}
    return {"origin": origin, "destination": destination, "departure_date": on, **window}


def flights(*journeys: dict) -> dict:
    return {"kind": "flights", "journeys": list(journeys)}


ROUND_TRIP = flights(journey("NYC", "LIS", "2026-10-01"), journey("LIS", "NYC", "2026-10-04"))


def stay(city="LIS", check_in="2026-10-01", check_out="2026-10-04", rooms=1, **ranges) -> dict:
    return {"kind": "stay", "city": city, "check_in": check_in, "check_out": check_out, "rooms": rooms, **ranges}  # fmt: skip


def request(
    wanted: dict = ROUND_TRIP, event_id: str = "req-1", budget=None, item: int = 1, **changes
) -> PlanRequested:
    fields = {
        "trip_id": 1,
        "item": item,
        "request_id": f"1-{item}",
        "wanted": wanted,
        "adults": 2,
        "children": [],
        "budget": usd(budget) if budget is not None else None,
        "preferences": WISHES,
        "attributes_": ContextAttributes(id=event_id, type="planning.PlanRequested", source="RequestTripScript"),  # fmt: skip
    }
    return PlanRequested.model_validate({**fields, **changes})


# Each flight of a day: its name, stops, departure hour, hours in the air, and the price of its
# BASIC fare; FLEX costs 150 more. The first eight match the airline simulator's offers on a
# route and day; a test may ask for fewer, or for ten.
SLOTS = [
    ("N1", 0, 6, 7, 600), ("N2", 0, 14, 6, 640), ("C1", 1, 8, 11, 400), ("C2", 1, 16, 11, 440),
    ("N3", 0, 20, 7, 680),
]  # fmt: skip


class FakeAirline:
    """Every route is flown nonstop and with a stop, each on a BASIC and a FLEX fare."""

    def __init__(self) -> None:
        self.searches: list[tuple[str, str, date, int]] = []  # route, day, and stops allowed
        self.parties: list[tuple] = []
        self.offers_per_journey: dict[tuple[str, str], int] = {}  # per route, if not eight
        self.savings: dict[date, int] = {}  # per day, how much cheaper every flight is
        self.flies_nonstop = True
        self.flies_on: set[date] | None = None  # the only days anything flies, if set
        self.valid_until = SOON
        self.expired: set[str] = set()  # flight names with every offer already expired

    async def search(self, journey, adults, children, max_stops):
        on: date = journey.departure_date
        route = (journey.origin, journey.destination)
        self.searches.append((*route, on, max_stops))
        self.parties.append((adults, children))
        if self.flies_on is not None and on not in self.flies_on:
            return []
        offers = []
        for name, stops, hour, hours, price in SLOTS:
            for brand, extra in (("BASIC", 0), ("FLEX", 150)):
                departs = datetime(on.year, on.month, on.day, hour, tzinfo=UTC)
                segment = FlightSegment(
                    carrier="WW", number=name, origin=journey.origin, destination=journey.destination,
                    departs=departs, arrives=departs + timedelta(hours=hours),
                )  # fmt: skip
                offers.append(
                    FlightOffer(
                        offer_id=f"{name}-{journey.origin}{journey.destination}-{on:%m%d}-{brand}",
                        supplier="Airline Reservation System",
                        segments=[segment],
                        stops=stops,
                        fare_conditions="exchange for 150, no refund" if brand == "BASIC" else "free exchange",  # fmt: skip
                        price=usd(price + extra - self.savings.get(on, 0)),
                        valid_until=GONE if name in self.expired else self.valid_until,
                    )
                )
        offers = offers[: self.offers_per_journey.get(route, 8)]
        if not self.flies_nonstop:
            offers = [offer for offer in offers if offer.stops]
        return [offer for offer in offers if offer.stops == 0 or max_stops >= 1]


# Each hotel: its name, area, stars, and the price of a night in one room on the NONREF rate;
# FLEXIBLE costs 20 a night more.
HOTELS = [
    ("Casa do Bairro", "Alfama, quiet hillside lanes", 3, 100),
    ("Grande Avenida", "Avenida, a busy boulevard", 5, 180),
    ("Pensão Central", "Baixa, the centre", 2, 70),
    ("Palácio Verde", "Lapa, leafy and calm", 4, 150),
]


class FakeHotels:
    def __init__(self) -> None:
        self.asked: list = []  # every question, in order
        self.parties: list[tuple] = []
        self.full: set[tuple[str, date]] = set()  # a hotel with no room for a stay beginning that day
        self.fewest_rooms = 1  # fewer rooms than this are refused as too few for the travellers
        self.nothing = False
        self.valid_until = SOON
        self.expired: set[str] = set()  # hotels with every offer already expired

    async def availability(self, question, adults, children):
        self.asked.append(question)
        self.parties.append((adults, children))
        if question.rooms < self.fewest_rooms:
            raise TooFewRooms(f"{adults} guests do not fit in {question.rooms} rooms")
        if self.nothing:
            return []
        nights = (question.check_out - question.check_in).days
        offers = []
        for hotel, area, stars, nightly in HOTELS:
            if (hotel, question.check_in) in self.full:
                continue
            for plan, extra in (("NONREF", 0), ("FLEXIBLE", 20)):
                offers.append(
                    HotelOffer(
                        offer_id=f"{hotel[:5]}-{question.check_in:%m%d}-{question.check_out:%m%d}-{plan}-{question.rooms}R",  # fmt: skip
                        supplier="Hotel Reservation System",
                        city=question.city, hotel=hotel, area=area, stars=stars,
                        rooms=question.rooms, room="double",
                        check_in=question.check_in, check_out=question.check_out,
                        rooms_left=3, rate_plan=plan,
                        cancellation="no refund" if plan == "NONREF" else "free until 48 hours before arrival",
                        total=usd((nightly + extra) * nights * question.rooms),
                        valid_until=GONE if hotel in self.expired else self.valid_until,
                    )
                )  # fmt: skip
        return offers


def codes_in(offers: str) -> list[str]:
    return [json.loads(line)["code"] for line in offers.splitlines() if line.startswith("{")]


class FakeModel:
    """Answers each prompt as arranged by a test, and records each prompt and its variables."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, dict]] = []
        self.flights_brief = FlightsBrief(max_stops=None, max_price=None, departure_dates=[])
        self.stay_brief = StayBrief(max_price=None, area=None, check_in=None, check_out=None)
        self.pick = lambda codes: []  # the codes to put first, from the codes listed
        self.failing: set[str] = set()  # a model call on any of these prompts raises

    async def __call__(self, name: str, answer: type, **variables):
        self.asked.append((name, variables))
        if name in self.failing:
            raise Exception("litellm.InternalServerError: every model of the chain failed")
        if name == "brief_flights":
            return self.flights_brief
        if name == "brief_stay":
            return self.stay_brief
        if name.startswith("order"):
            named = self.pick(codes_in(variables["offers"]))
            return Order(choices=[Choice(code=code, reason=f"{code} suits them") for code in named])
        raise AssertionError(f"no prompt named {name}")

    def prompts(self) -> list[str]:
        return [name for name, _ in self.asked]

    def variables(self, prompt: str) -> dict:
        return next(variables for name, variables in self.asked if name == prompt)


@pytest.fixture
def model() -> FakeModel:
    return FakeModel()


@pytest.fixture
def airline() -> FakeAirline:
    return FakeAirline()


@pytest.fixture
def hotels() -> FakeHotels:
    return FakeHotels()
