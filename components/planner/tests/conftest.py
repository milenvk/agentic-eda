"""Fakes for the Planner's tests: a model answering on cue, and two suppliers.

No model and no simulator are involved. The fake model gives the judgement a test asks
for, so what is tested is the graph: its routing, its searches, its validator, its order,
and what the plan carries.
"""

import asyncio
import importlib
import itertools
import re
import sys
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from agentic_eda import console, eda
from agentic_eda.envelope import ContextAttributes
from planner.graph import build_graph
from planner.ranking import Ranked, Ranking
from planner.suppliers import FlightOffer, HotelOffer, Itinerary, TooFewRooms
from planner.wishes import KeyText, PredicateText, SoftText, Translation
from travel_agency.events.planning import FlightSegment, Money, PlanRequested

SOON = datetime.now(UTC) + timedelta(hours=2)
GONE = datetime.now(UTC) - timedelta(hours=1)  # the end of an offer's validity, already past
WISHES = [
    {"words": "nonstop if we can", "strength": "important", "judged": "item"},
    {"words": "quiet", "strength": "important", "judged": "whole"},
]


def usd(amount) -> Money:
    return Money(amount=Decimal(str(amount)), currency="USD")


def journey(origin: str, destination: str, on: str, days_before=None, days_after=None) -> dict:
    window = {"days_before": days_before, "days_after": days_after}
    return {"origin": origin, "destination": destination, "departure_date": on, **window}


def flights(*journeys: dict) -> dict:
    return {"kind": "flights", "journeys": list(journeys)}


ROUND_TRIP = flights(journey("NYC", "LIS", "2026-10-01"), journey("LIS", "NYC", "2026-10-04"))
D1, D2, D3, D4 = date(2026, 10, 1), date(2026, 10, 4), date(2026, 10, 8), date(2026, 10, 12)
THREE = flights(
    journey("NYC", "MAD", "2026-10-01"),
    journey("MAD", "LIS", "2026-10-04"),
    journey("LIS", "NYC", "2026-10-08"),
)
EVERYTHING = ["day", "nights", "hour", "stops", "travel_time"]  # the general value is the price


def stay(city="LIS", check_in="2026-10-01", check_out="2026-10-04", rooms=1, **ranges) -> dict:
    return {
        "kind": "stay",
        "city": city,
        "check_in": check_in,
        "check_out": check_out,
        "rooms": rooms,
        **ranges,
    }


def price_range(at_most=None, at_least=None, firm: tuple[str, ...] = ()) -> dict:
    """A price range of the item: its ends in USD, each a liking unless named in `firm`."""
    ends = {"at_most": at_most, "at_least": at_least}
    return {
        end: {"amount": usd(amount), "firm": end in firm}
        for end, amount in ends.items()
        if amount is not None
    }


def request(
    wanted: dict = ROUND_TRIP, event_id: str = "req-1", price=None, **changes
) -> PlanRequested:
    fields = {
        "wanted": wanted,
        "adults": 2,
        "children": [],
        "price": price,
        "wishes": WISHES,
        "attributes_": ContextAttributes(
            id=event_id, type="planning.PlanRequested", source="RequestTripScript"
        ),
    }
    return PlanRequested.model_validate({**fields, **changes})


# Each flight of a day: its name, airline, stops, departure hour, hours from takeoff to landing,
# and the price of its BASIC fare; FLEX costs 150 more. WW is a full-service airline selling a
# return at 90 percent of its one-way prices; LC a low-cost airline selling one at their sum.
# So each day, on every route: WW flies 1N (06:00, 7h, 600), 2N (14:00, 6h, 640) and 1C (08:00,
# one stop, 11h, 400), and LC flies 1L (20:00, 7h, 450).
SLOTS = [
    ("1N", "WW", 0, 6, 7, 600),
    ("2N", "WW", 0, 14, 6, 640),
    ("1C", "WW", 1, 8, 11, 400),
    ("1L", "LC", 0, 20, 7, 450),
]
RETURN_FACTORS = {"WW": Decimal("0.9"), "LC": Decimal(1)}
FARES = {
    "BASIC": ("exchange for 150, no refund", 0),
    "FLEX": ("free exchange, refund for 100", 150),
}


def itinerary(
    carrier: str,
    number: str,
    origin: str,
    destination: str,
    departs: datetime,
    hours: float,
    stops: int = 0,
) -> Itinerary:
    """A journey's flights: one, or two with an hour to change at HUB."""
    arrives = departs + timedelta(hours=hours)
    if not stops:
        return Itinerary(
            segments=[
                FlightSegment(
                    carrier=carrier,
                    number=number,
                    origin=origin,
                    destination=destination,
                    departs=departs,
                    arrives=arrives,
                )
            ]
        )
    change = departs + (arrives - departs) / 2
    return Itinerary(
        segments=[
            FlightSegment(
                carrier=carrier,
                number=number,
                origin=origin,
                destination="HUB",
                departs=departs,
                arrives=change - timedelta(minutes=30),
            ),
            FlightSegment(
                carrier=carrier,
                number="9" + number,
                origin="HUB",
                destination=destination,
                departs=change + timedelta(minutes=30),
                arrives=arrives,
            ),
        ]
    )


def flight_offer(
    offer_id: str, airline: str, fare: str, price, *itineraries: Itinerary, valid_until=None
) -> FlightOffer:
    return FlightOffer(
        offer_id=offer_id,
        supplier="Airline Reservation System",
        airline=airline,
        itineraries=list(itineraries),
        fare=fare,
        fare_conditions=FARES[fare][0] if fare in FARES else "no exchange",
        price=usd(price),
        valid_until=valid_until or SOON,
    )


class FakeAirline:
    """Every route is flown by WW (two nonstops and a flight with a stop) and LC (one nonstop),
    each on a BASIC and a FLEX fare, every day; several journeys are also sold as one ticket
    covering them (a return ticket, or a multi-city ticket of three journeys or more)."""

    def __init__(self) -> None:
        self.searches: list[tuple[str, str, date]] = []  # each one-way search: the route and day
        # each search for several journeys: its days
        self.return_searches: list[tuple[date, ...]] = []
        self.return_routes: list[tuple[tuple[str, str], ...]] = []  # ... and its routes
        # routes sold as one ticket by no airline
        self.unsold: set[tuple[tuple[str, str], ...]] = set()
        self.return_factor = None  # (airline, days) to the factor over the one-way prices, if set
        self.parties: list[tuple] = []
        self.slots = list(SLOTS)  # the flights of every route and day
        self.savings: dict[date, int] = {}  # per day, how much cheaper every flight is
        self.sale: dict[tuple[str, date], Decimal] = {}  # an airline's one-way offers on sale
        self.flies_on: set[date] | None = None  # the only days anything flies, if set
        self.valid_until = SOON
        self.expired: set[str] = set()  # flight names with every offer already expired
        self.refused: str | None = None  # a city code refused by the airline
        self.delay = 0.0  # seconds each answer takes
        self.in_flight = 0  # the searches being answered now
        self.most_in_flight = 0  # the most searches answered at once

    async def _answering(self) -> None:
        self.in_flight += 1
        self.most_in_flight = max(self.most_in_flight, self.in_flight)
        await asyncio.sleep(self.delay)
        self.in_flight -= 1

    def flights(self, journey) -> list[tuple]:
        """The day's flights of a journey: (name, airline, itinerary, published BASIC price)."""
        on: date = journey.departure_date
        if self.flies_on is not None and on not in self.flies_on:
            return []
        found = []
        for name, airline, stops, hour, hours, price in self.slots:
            departs = datetime(on.year, on.month, on.day, hour, tzinfo=UTC)
            flown = itinerary(
                airline, name, journey.origin, journey.destination, departs, hours, stops
            )
            found.append((name, airline, flown, Decimal(price - self.savings.get(on, 0))))
        return found

    def _valid(self, *names: str):
        return GONE if set(names) & self.expired else self.valid_until

    async def search(self, journey, adults, children):
        on: date = journey.departure_date
        self.searches.append((journey.origin, journey.destination, on))
        self.parties.append((adults, children))
        await self._answering()
        if self.refused in (journey.origin, journey.destination):
            raise LookupError(f"{self.refused} is no city code")
        offers = []
        for name, airline, flown, published in self.flights(journey):
            for fare, (_, extra) in FARES.items():
                price = ((published + extra) * self.sale.get((airline, on), Decimal(1))).quantize(
                    Decimal("0.01")
                )
                offer_id = f"{name}-{journey.origin}{journey.destination}-{on:%m%d}-{fare}"
                offers.append(
                    flight_offer(
                        offer_id, airline, fare, price, flown, valid_until=self._valid(name)
                    )
                )
        return offers

    async def search_return(self, journeys, adults, children):
        days = tuple(j.departure_date for j in journeys)
        routes = tuple((j.origin, j.destination) for j in journeys)
        self.return_searches.append(days)
        self.return_routes.append(routes)
        self.parties.append((adults, children))
        await self._answering()
        if any(self.refused in (j.origin, j.destination) for j in journeys):
            raise LookupError(f"{self.refused} is no city code")
        if routes in self.unsold:
            return []
        per_journey = [self.flights(j) for j in journeys]
        offers = []
        for airline in sorted({a for found in per_journey for _, a, _, _ in found}):
            own = [[f for f in found if f[1] == airline] for found in per_journey]
            for chosen in itertools.product(*own):
                if any(
                    later[2].departs <= earlier[2].arrives
                    for earlier, later in zip(chosen, chosen[1:])
                ):
                    continue
                for fare, (_, extra) in FARES.items():
                    published = sum(price + extra for _, _, _, price in chosen)
                    factor = (
                        self.return_factor(airline, days)
                        if self.return_factor
                        else RETURN_FACTORS[airline]
                    )
                    price = (published * factor).quantize(Decimal("0.01"))
                    flown = "_".join(
                        f"{name}-{j.departure_date:%m%d}" for (name, *_), j in zip(chosen, journeys)
                    )
                    names = [name for name, *_ in chosen]
                    offers.append(
                        flight_offer(
                            f"R-{flown}-{fare}",
                            airline,
                            fare,
                            price,
                            *(f[2] for f in chosen),
                            valid_until=self._valid(*names),
                        )
                    )
        return offers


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
        self.delay = 0.0  # seconds each answer takes
        self.in_flight = 0  # the searches being answered now
        self.most_in_flight = 0  # the most searches answered at once
        self.rooms_left = 3
        # a hotel with no room for a stay beginning that day
        self.full: set[tuple[str, date]] = set()
        # the only days a stay on the FLEXIBLE rate begins, if set
        self.flexible_from: set[date] | None = None
        self.fewest_rooms = 1  # fewer rooms than this are refused as too few for the parties
        # pairs of dates refused with a reason, as the hotels refuse a question
        self.refused: set[tuple[date, date]] = set()
        self.nothing = False
        self.valid_until = SOON
        self.expired: set[str] = set()  # hotels with every offer already expired
        self.amenities: dict[str, list[str]] = {}  # each hotel's amenities; none if not set

    async def availability(self, question, adults, children):
        self.asked.append(question)
        self.parties.append((adults, children))
        self.in_flight += 1
        self.most_in_flight = max(self.most_in_flight, self.in_flight)
        await asyncio.sleep(self.delay)
        self.in_flight -= 1
        if (question.check_in, question.check_out) in self.refused:
            raise LookupError(f"no stay from {question.check_in} to {question.check_out}")
        if question.rooms < self.fewest_rooms:
            raise TooFewRooms(f"too few rooms for the parties ({question.rooms} asked)")
        if self.nothing:
            return []
        nights = (question.check_out - question.check_in).days
        offers = []
        for hotel, area, stars, nightly in HOTELS:
            if (hotel, question.check_in) in self.full:
                continue
            for plan, extra in (("NONREF", 0), ("FLEXIBLE", 20)):
                if (
                    plan == "FLEXIBLE"
                    and self.flexible_from is not None
                    and question.check_in not in self.flexible_from
                ):
                    continue
                dates = f"{question.check_in:%m%d}-{question.check_out:%m%d}"
                offers.append(
                    HotelOffer(
                        offer_id=f"{hotel[:5]}-{dates}-{plan}-{question.rooms}R",
                        supplier="Hotel Reservation System",
                        city=question.city,
                        hotel=hotel,
                        area=area,
                        stars=stars,
                        amenities=self.amenities.get(hotel, []),
                        rooms=question.rooms,
                        room="double",
                        check_in=question.check_in,
                        check_out=question.check_out,
                        rooms_left=self.rooms_left,
                        rate_plan=plan,
                        cancellation="no refund"
                        if plan == "NONREF"
                        else "free cancellation until 48 hours before arrival",
                        free_cancellation_until=None if plan == "NONREF" else 48,
                        total=usd((nightly + extra) * nights * question.rooms),
                        valid_until=GONE if hotel in self.expired else self.valid_until,
                    )
                )
        return offers


def rows_in(lines: str) -> list[str]:
    """The codes of a ranking request's lines, such as R01."""
    return [line.split(" ", 1)[0] for line in lines.splitlines() if re.match(r"R\d+ ", line)]


def line_of(lines: str, code: str) -> str:
    return next(line for line in lines.splitlines() if line.startswith(code + " "))


VARIANT = re.compile(r"(\S+) (.*?) ([\d,]+\.\d\d)(?:, (?:one ticket|\d+ tickets))?")


def variants_on(line: str) -> dict[str, str]:
    """The variants open on a ranking request's line, each by its label as listed (with the
    rooms, where the rate plans differ in their rooms) to its code, in the order listed."""
    parts = line.split(" | ")
    (marks,) = [n for n, part in enumerate(parts) if part.startswith("breaks: ")]
    listed = parts[marks - 1]
    return {
        found[2]: found[1] for found in (VARIANT.fullmatch(part) for part in listed.split("; "))
    }


@dataclass(frozen=True)
class Pick:
    """A ranking's entry as a test writes it: a row's code and a variant's label."""

    code: str
    variant: str
    gives_up: str = ""


def chosen(lines: str, pick) -> Ranked:
    """The entry as the model writes it, the variant by its code: a row or a label not on the
    lines is a code never shown."""
    if isinstance(pick, Ranked):
        return pick
    line = next((line for line in lines.splitlines() if line.startswith(pick.code + " ")), None)
    shown = variants_on(line) if line else {}
    code = next(
        (
            code
            for label, code in shown.items()
            if label == pick.variant or label.startswith(pick.variant + " (")
        ),
        None,
    )
    return Ranked(code=code or f"{pick.code}-{pick.variant}", gives_up=pick.gives_up)


def predicate(
    field: str, op: str, *values: str, level: str = "journey", journey=None, reading: str = ""
) -> PredicateText:
    return PredicateText(
        level=level,
        journey=journey,
        field=field,
        op=op,
        values=list(values),
        reading=reading or f"{field} {op} {' '.join(values)}",
    )


def liking(text: str, importance: str, predicate: PredicateText | None = None) -> SoftText:
    return SoftText(text=text, importance=importance, predicate=predicate)


def ordering(field: str, direction: str = "lower", journey=None, reading: str = "") -> KeyText:
    return KeyText(field=field, direction=direction, journey=journey, reading=reading)


def translated(hard=(), soft=(), order=(), does_not_matter=()) -> Translation:
    return Translation(
        hard=list(hard), soft=list(soft), order=list(order), does_not_matter=list(does_not_matter)
    )


class FakeModel:
    """Answers each prompt as arranged by a test, and records each prompt and its variables.
    A translation is read through the answer's class, as `ask` reads the model's answer, so
    one arranged as the model's raw answer is refused where it does not fit."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, dict]] = []
        self.translation = translated()  # the flights specialist's translation
        self.rank = lambda lines: []  # the ranking's entries, from the ranking request's lines
        self.stays_translation = translated()  # the stays specialist's translation
        self.rank_stays = lambda lines: []  # the stays ranking's entries, from its lines
        self.failing: set[str] = set()  # a model call on any of these prompts raises
        self.answers: dict[str, type] = {}  # each prompt's typed answer, as last asked

    async def __call__(self, name: str, answer: type, **variables):
        self.asked.append((name, variables))
        self.answers[name] = answer
        if name in self.failing:
            raise Exception("litellm.InternalServerError: every model of the chain failed")
        if name == "translate_flights":
            return answer.model_validate(self.translation)
        if name == "rank_flights":
            return Ranking(
                order=[chosen(variables["lines"], pick) for pick in self.rank(variables["lines"])]
            )
        if name == "translate_stays":
            return answer.model_validate(self.stays_translation)
        if name == "rank_stays":
            return Ranking(
                order=[
                    chosen(variables["lines"], pick) for pick in self.rank_stays(variables["lines"])
                ]
            )
        raise AssertionError(f"no prompt named {name}")

    def prompts(self) -> list[str]:
        return [name for name, _ in self.asked]

    def variables(self, prompt: str) -> dict:
        return next(variables for name, variables in self.asked if name == prompt)


def ranked(code: str, fare: str = "BASIC", gives_up: str = "") -> Pick:
    return Pick(code, fare, gives_up)


def ranked_stay(code: str, rate_plan: str = "NONREF", gives_up: str = "") -> Pick:
    return Pick(code, rate_plan, gives_up)


# The graph, and the plan it gives


def graph(model, airline, hotels, rank_rows: int | None = None):
    """The Planner's graph on the fakes; `rank_rows` None reads PLANNER_RANK_ROWS, 60 where
    unset, as the Planner does."""
    return build_graph(ask=model, airline=airline, hotels=hotels, rank_rows=rank_rows)


def declarations(monkeypatch) -> dict:
    """The keyword arguments handed by `planner.app` to `eda.attach`."""
    attached = []
    attach = eda.attach

    def recorded(app, agent, **declared):
        attached.append(declared)
        return attach(app, agent, **declared)

    monkeypatch.setattr(eda, "attach", recorded)
    monkeypatch.setattr(console, "configure_logging", lambda: None)  # the tests' logging kept
    monkeypatch.setenv("COMPONENT_NAME", "PlannerAgent")
    monkeypatch.delitem(sys.modules, "planner.app", raising=False)
    importlib.import_module("planner.app")
    (declared,) = attached
    return declared


async def planned(compiled, asked: PlanRequested, thread: str = "[1,1]"):
    """The plan of one request, each item on a thread of its own."""
    state = await compiled.ainvoke(
        {"request": asked}, config={"configurable": {"thread_id": thread}}
    )
    return state["plan"]


def journeys_of(alternative) -> list:
    """Each journey's flights, in travel order, as the alternative states them for every fare."""
    return list(alternative.offered.journeys)


def numbers(alternative) -> tuple[str, ...]:
    """The first flight's number of each journey, in travel order."""
    return tuple(j.segments[0].number for j in journeys_of(alternative))


def days(alternative) -> tuple[date, ...]:
    return tuple(j.segments[0].departs.date() for j in journeys_of(alternative))


def totals(alternatives) -> list[Decimal]:
    """Each alternative's total, of its first fare."""
    return [a.fares[0].total.amount for a in alternatives]


def shape(alternative) -> list[list[int]]:
    """The journeys of each ticket of the first fare, such as [[1, 3], [2]]."""
    return [list(ticket.journeys) for ticket in alternative.fares[0].tickets]


def tickets_of(alternative) -> int:
    return len(alternative.fares[0].tickets)


def holding(plan, basis: str):
    """The alternative holding a basis, and its fare marked with it."""
    return next((a, f) for a in plan.alternatives for f in a.fares if basis in f.bases)


def bases_of(plan) -> dict[str, tuple]:
    """Each basis of the plan: the alternative holding it, and its fare."""
    return {basis: (a, f) for a in plan.alternatives for f in a.fares for basis in f.bases}


def ids_of(alternative, fare=None) -> tuple[str, ...]:
    """A fare's offers' ids, the first fare's where none is named."""
    fare = fare or alternative.fares[0]
    if fare.kind == "stay":
        return (fare.offer.offer_id,)
    return tuple(ticket.offer.offer_id for ticket in fare.tickets)


@pytest.fixture
def model() -> FakeModel:
    return FakeModel()


@pytest.fixture
def airline() -> FakeAirline:
    return FakeAirline()


@pytest.fixture
def hotels() -> FakeHotels:
    return FakeHotels()
