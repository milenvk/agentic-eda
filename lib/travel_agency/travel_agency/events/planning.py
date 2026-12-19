"""The planning context's events: a request for the plan of one item, and the plan.

An item is the one thing planned for a request, chosen and reserved as one unit: flights (one or
more journeys, bought as one ticket or as several) or a hotel stay. A ticket is the unit of sale
of flights: one airline's seats on one journey or more, in one fare, at one price. Planning plans
one item per request and names nothing of its requester in its data. A request is known by its
event id, and the plan answering it names that id as its `causationid`. The requester states the
order of its requests where it publishes them (`order_per=stated`), and the Planner echoes the
request's `subject` and key on its plan unread.

Both events refuse a field they do not declare where a fact is built (`extra="forbid"`), so a
writer naming a removed field fails at that name. What stays tolerant: the activator reads an
inbound event with unknown fields ignored, and the nested value classes keep Pydantic's default.

Every code is held to its form by a pattern: a city, an airport and a currency to three capital
letters, an airline to two capital letters or digits, and a flight number to one to four digits
with an optional letter. A value in another form, such as a city's name, is refused where the
event is composed.
"""

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal, Protocol

from pydantic import AfterValidator, AwareDatetime, BaseModel, Field, model_validator

from agentic_eda.contracts import EventContract, event, stated

from ..event_types import PLAN_PROPOSED, PLAN_REQUESTED

CENT = Decimal("0.01")

PLACE = r"^[A-Z]{3}$"  # an IATA city or airport code
CURRENCY = r"^[A-Z]{3}$"  # an ISO 4217 code
CARRIER = r"^[A-Z0-9]{2}$"  # an IATA airline code
FLIGHT_NUMBER = r"^[0-9]{1,4}[A-Z]?$"  # a flight number without its carrier

# The most journeys of one flights item. Planning compares every way of buying an item of at most
# this many journeys; Booking's contract refuses an item of more; a plan request of more still
# validates, and the Planner covers it in two ways only (one ticket for every journey, or a
# one-way ticket for each), up to its own guard.
MOST_JOURNEYS = 5


def _in_cents(amount: Decimal) -> Decimal:
    if not amount.is_finite():
        raise ValueError("an amount of money is a finite number")
    try:
        cents = amount.quantize(CENT)
    except InvalidOperation:  # more digits than the decimal context holds
        raise ValueError("an amount of money is too large to be exact to the cent") from None
    if amount != cents:
        raise ValueError("an amount of money has at most two decimal places")
    return cents


class Money(BaseModel):
    """An amount of money in one currency, exact to the cent."""

    amount: Annotated[Decimal, AfterValidator(_in_cents)] = Field(
        description="A decimal number of at most two places, written as text, such as "
        '"412.30". Read from text or from a number.'
    )
    currency: str = Field(
        pattern=CURRENCY, description="ISO 4217 code, three capital letters, such as USD."
    )


class OriginDestination(BaseModel):
    """One journey the parties want to make, with or without connections."""

    origin: str = Field(
        pattern=PLACE, description="IATA city or airport code, three capital letters, such as NYC."
    )
    destination: str = Field(
        pattern=PLACE, description="IATA city or airport code, three capital letters, such as MAD."
    )
    departure_date: date
    days_before: int | None = Field(
        default=None, ge=0, description="How many days earlier the journey may start."
    )
    days_after: int | None = Field(
        default=None, ge=0, description="How many days later the journey may start."
    )


class FlightsWanted(BaseModel):
    """Flights: one or more journeys, in travel order, bought as one ticket or as several."""

    kind: Literal["flights"]
    journeys: list[OriginDestination] = Field(
        min_length=1, description="The journeys wanted, in travel order."
    )


class StayWanted(BaseModel):
    """One hotel stay in one city."""

    kind: Literal["stay"]
    city: str = Field(
        pattern=PLACE, description="IATA city code, three capital letters, such as MAD."
    )
    check_in: date
    check_out: date
    rooms: int | None = Field(
        default=None,
        ge=1,
        description="How many rooms. Null means none was stated; a plan request always states it.",
    )
    earliest_check_in: date | None = Field(
        default=None, description="The first day the stay may begin. Null means the check-in day."
    )
    latest_check_in: date | None = Field(
        default=None, description="The last day the stay may begin. Null means the check-in day."
    )
    earliest_check_out: date | None = Field(
        default=None, description="The first day the stay may end. Null means the check-out day."
    )
    latest_check_out: date | None = Field(
        default=None, description="The last day the stay may end. Null means the check-out day."
    )


class Child(BaseModel):
    """One person under 18."""

    age: int = Field(ge=0, le=17, description="In years at the end of the item.")
    own_seat: bool = Field(description="False only for an infant under 2 held by an adult.")

    @model_validator(mode="after")
    def _only_an_infant_is_held(self):
        require_a_seat_for_a_child_of_2_or_older(self.age, self.own_seat)
        return self


class Seated(Protocol):
    """Anything stating whether it has a seat of its own: the one fact the rule on held infants
    reads."""

    own_seat: bool


def require_a_seat_for_a_child_of_2_or_older(age: int, own_seat: bool) -> None:
    """The rule on seats: only an infant under 2 may be held by an adult.

    Raises ``ValueError`` where a child of 2 or older has no seat of their own.
    """
    if not own_seat and age >= 2:
        raise ValueError("a child of 2 or older has a seat of their own")


def require_an_adult_for_each_held_infant(adults: int, children: Sequence[Seated]) -> None:
    """The rule on held infants: an adult holds one infant at most.

    Raises ``ValueError`` where more children are held, with no seat of their own, than there
    are adults.
    """
    held = sum(1 for child in children if not child.own_seat)
    if held > adults:
        raise ValueError("an adult holds one infant at most")


Wanted = Annotated[FlightsWanted | StayWanted, Field(discriminator="kind")]


class PriceLimit(BaseModel):
    """One end of a price range: an amount, and whether it is a must."""

    amount: Money = Field(description="For all the parties together.")
    firm: bool = Field(
        description="True for a must. False for a liking: an alternative may break it."
    )


class PriceRange(BaseModel):
    """The prices wanted for an item: a lowest total, a highest, or both, in one currency.

    Equal ends ask for an exact price. A range breaking these rules is refused, so an event
    holding one is invalid.
    """

    at_least: PriceLimit | None = Field(
        default=None, description="The lowest total wanted for the item. Null means none."
    )
    at_most: PriceLimit | None = Field(
        default=None, description="The highest total wanted for the item. Null means none."
    )

    @model_validator(mode="after")
    def _one_end_or_two_in_order(self):
        ends = [end for end in (self.at_least, self.at_most) if end is not None]
        if not ends:
            raise ValueError("a price range has at least one end")
        if len({end.amount.currency for end in ends}) > 1:
            raise ValueError("a price range is in one currency")
        if len(ends) == 2 and self.at_least.amount.amount > self.at_most.amount.amount:
            raise ValueError("a price range's lowest total is never above its highest")
        return self


class Wish(BaseModel):
    """One wish of the parties about the item, with its strength and where it is judged."""

    words: str = Field(description="The wish, in the parties' words as far as possible.")
    strength: Literal["must", "important", "nice to have"] = Field(
        description="How firm the parties are on it. `important` is the ordinary strength."
    )
    judged: Literal["item", "whole"] = Field(
        description="`item` for a wish judged on this item's alternatives. `whole` for a "
        "wish judged only across the requester's whole: no alternative of one item meets "
        "it or breaks it alone."
    )


@event(PLAN_REQUESTED, order_per=stated)
class PlanRequested(EventContract, extra="forbid"):
    """A request for the plan of one item, written by whoever asks."""

    wanted: Wanted = Field(description="The flights or the stay wanted, told apart by `kind`.")
    adults: int = Field(ge=1, description="People of 18 or older, over the item's parties.")
    children: list[Child] = Field(
        description="Every person under 18, over the item's parties. Empty when there is none."
    )
    price: PriceRange | None = Field(
        description="The price range placed on this item alone, for all its parties. Null "
        "means none."
    )
    wishes: list[Wish] = Field(
        description="The parties' wishes, in the requester's order: those judged on this "
        "item, and those judged across the whole. Empty when they state none."
    )
    reason: str | None = Field(
        default=None,
        description="For a reader of the record: why the requester asks again. Planning plans "
        "nothing from it.",
    )

    @model_validator(mode="after")
    def _every_held_infant_has_an_adult(self):
        require_an_adult_for_each_held_infant(self.adults, self.children)
        return self


class Offer(BaseModel):
    """A supplier's quote, and until when it holds."""

    supplier: str
    offer_id: str = Field(description="The supplier's own identifier for the quote.")
    price: Money = Field(description="For all the parties together.")
    valid_until: AwareDatetime = Field(
        description="With its time zone, so that expiry is compared the same way everywhere."
    )


class FlightSegment(BaseModel):
    """One flight under one flight number, its times in UTC."""

    carrier: str = Field(
        pattern=CARRIER,
        description="IATA airline code, two capital letters or digits, such as WW.",
    )
    number: str = Field(
        pattern=FLIGHT_NUMBER,
        description="The flight number without the carrier, one to four digits and an optional "
        "letter, such as 421.",
    )
    origin: str = Field(
        pattern=PLACE, description="IATA airport code, three capital letters, such as JFK."
    )
    destination: str = Field(
        pattern=PLACE, description="IATA airport code, three capital letters, such as MAD."
    )
    departs: datetime
    arrives: datetime


class JourneyFlights(BaseModel):
    """The flights of one journey of the item, as a ticket covers it."""

    journey: int = Field(
        ge=1,
        description="The number of the item's journey covered, 1 for the first, in the order of "
        "the journeys wanted.",
    )
    segments: list[FlightSegment] = Field(
        min_length=1,
        description="One per flight number, in travel order. More than one means a connection.",
    )


Basis = Literal["cheapest", "fastest", "best value"]


class FareTicket(BaseModel):
    """One ticket of a fare: one airline's seats on one journey or more, at one price."""

    journeys: list[Annotated[int, Field(ge=1)]] = Field(
        min_length=1,
        description="The numbers of the item's journeys covered by the ticket, in travel "
        "order: one for a one-way ticket, two for a return ticket, three or more for a "
        "multi-city ticket. The journeys of a ticket need not follow each other in the item: "
        "a return ticket may cover the first and the last journey, with another ticket "
        "between them.",
    )
    fare_conditions: str = Field(
        description="The fare's rules in words, such as 'exchange for 150, no refund'."
    )
    offer: Offer | None = Field(
        description="The ticket's one quote, for every journey it covers and every person. "
        "Null when the ticket was planned without a quote."
    )

    @model_validator(mode="after")
    def _its_journeys_in_travel_order(self):
        numbers = self.journeys
        if any(later <= earlier for earlier, later in zip(numbers, numbers[1:])):
            raise ValueError(f"a ticket's journeys are in travel order, never {numbers}")
        return self


class FlightsFare(BaseModel):
    """One way to buy the flights of an alternative: one ticket or several, at one total."""

    kind: Literal["flights"]
    tickets: list[FareTicket] = Field(
        min_length=1,
        description="One or more tickets, in the order of their first journeys, together "
        "covering every journey of the item exactly once: one return ticket for a round trip, "
        "or two one-way tickets, or a return ticket with a one-way ticket between its two "
        "journeys. Each ticket has an offer of its own: two tickets never share one.",
    )
    total: Money = Field(
        description="The price of all the fare's tickets together, for all the parties."
    )
    bases: list[Basis] = Field(
        description="Set by the Planner's code: the bases true of this fare, of the cheapest, "
        "the fastest, and the best value on the dates asked for. Empty when none is."
    )
    breaks: list[str] = Field(
        description="The parties' likings broken by this fare and kept by another fare of "
        "its alternative, each in the words of its reading. Empty when there is none."
    )

    @model_validator(mode="after")
    def _every_journey_once(self):
        covered = [number for ticket in self.tickets for number in ticket.journeys]
        for number in range(1, max(covered) + 1):
            times = covered.count(number)
            if times == 0:
                raise ValueError(f"journey {number} is covered by no ticket")
            if times > 1:
                raise ValueError(f"journey {number} is covered twice")
        firsts = [ticket.journeys[0] for ticket in self.tickets]
        if firsts != sorted(firsts):
            raise ValueError(
                f"the tickets are in the order of their first journeys, never {firsts}"
            )
        quoted = [ticket.offer.offer_id for ticket in self.tickets if ticket.offer is not None]
        if len(quoted) != len(set(quoted)):
            raise ValueError("one offer is one ticket: two tickets never share an offer")
        return self


class StayFare(BaseModel):
    """One way to book the hotel of an alternative on its dates: a room and a rate plan."""

    kind: Literal["stay"]
    room: str = Field(description="The type of each room, such as double.")
    rate_plan: str = Field(description="The supplier's name for the rate, such as FLEXIBLE.")
    cancellation: str = Field(description="The rate plan's cancellation terms in words.")
    offer: Offer | None = Field(description="Null when the stay was planned without a quote.")
    backup: "StayBackup | None" = Field(
        description="The stay to reserve when this one cannot be. Null means none."
    )
    total: Money = Field(description="The price of the whole stay, for all the parties.")
    bases: list[Basis] = Field(
        description="Set by the Planner's code: the bases true of this fare, of the cheapest "
        "and the best value on the dates asked for. Empty when none is."
    )
    breaks: list[str] = Field(
        description="The parties' likings broken by this fare and kept by another fare of "
        "its alternative, each in the words of its reading. Empty when there is none."
    )


class Flights(BaseModel):
    """The flights of a whole item, stated once for every fare of its alternative."""

    kind: Literal["flights"]
    journeys: list[JourneyFlights] = Field(
        min_length=1,
        description="Every journey of the item, in order, numbered from 1, each with its flights.",
    )

    @model_validator(mode="after")
    def _every_journey_in_order(self):
        numbers = [covered.journey for covered in self.journeys]
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(f"the flights state journeys 1 and on in order, never {numbers}")
        return self


class Stay(BaseModel):
    """One hotel on one pair of dates, stated once for every fare of its alternative."""

    kind: Literal["stay"]
    city: str = Field(
        pattern=PLACE, description="IATA city code, three capital letters, such as MAD."
    )
    hotel: str
    stars: int = Field(description="The hotel's stars, as the supplier states them.")
    area: str = Field(description="The hotel's area in words, as the supplier states it.")
    amenities: list[str] = Field(description="The hotel's amenities. Empty when none is stated.")
    rooms: int = Field(ge=1, description="How many rooms the offer's price is for.")
    check_in: date
    check_out: date


class StayBackup(BaseModel):
    """The stay to reserve when a fare's stay cannot be: another hotel or dates, in one fare."""

    offered: Stay
    fare: StayFare


StayFare.model_rebuild()

Offered = Annotated[Flights | Stay, Field(discriminator="kind")]
Fare = Annotated[FlightsFare | StayFare, Field(discriminator="kind")]


def require_a_fare_buying_what_is_offered(
    offered: Flights | Stay, fare: FlightsFare | StayFare
) -> None:
    """The rule on a fare and what is offered, for an alternative's fares and a pick's fare.

    Raises ``ValueError`` where the fare is of another kind than what is offered, or where a
    flights fare's tickets leave a journey of the flights uncovered or cover one not offered.
    """
    if fare.kind != offered.kind:
        raise ValueError(f"a fare is of the kind of what is offered, {offered.kind}")
    if offered.kind != "flights":
        return
    wanted = list(range(1, len(offered.journeys) + 1))
    covered = sorted(n for ticket in fare.tickets for n in ticket.journeys)
    missing = [n for n in wanted if n not in covered]
    if missing:
        raise ValueError(f"journey {missing[0]} is covered by no ticket")
    if covered != wanted:
        raise ValueError(f"a fare's tickets cover the journeys {wanted}, never {covered}")


class Alternative(BaseModel):
    """One way to provide the whole item: its flights, or its hotel on its dates, with every
    fare open to buy it."""

    label: str = Field(description="A short name of the alternative, about its first fare.")
    rationale: str = Field(
        description="Why this alternative is in the plan, in one sentence, about its first fare."
    )
    offered: Offered = Field(description="The flights or the stay offered, told apart by `kind`.")
    breaks: list[str] = Field(
        description="The parties' likings broken by every fare of the alternative, each in "
        "the words of its reading. Empty when there is none."
    )
    fares: list[Fare] = Field(
        min_length=1,
        max_length=4,
        description="The ways to buy what is offered, each of its kind, at most four: first "
        "the fare giving the alternative its place in the plan, then the others in the "
        "Planner's order.",
    )

    @model_validator(mode="after")
    def _every_fare_buys_what_is_offered(self):
        for fare in self.fares:
            require_a_fare_buying_what_is_offered(self.offered, fare)
        return self


@event(PLAN_PROPOSED, order_per=stated)
class PlanProposed(EventContract, extra="forbid"):
    """Planning's answer to one request: the alternatives for one item, in the Planner's order."""

    alternatives: list[Alternative] = Field(
        max_length=64,
        description="In the Planner's order of preference. Empty only with an unavailable_reason.",
    )
    unavailable_reason: str | None = Field(
        default=None, description="Why the plan holds no alternative. Null when it holds some."
    )
    note: str | None = Field(
        default=None,
        description="A must of the wishes that could not be met, or any other fact of note "
        "about the plan. Null when there is nothing to say.",
    )

    @model_validator(mode="after")
    def _an_empty_plan_says_why(self):
        if not self.alternatives and not self.unavailable_reason:
            raise ValueError("a plan with no alternative states its unavailable_reason")
        if self.alternatives and self.unavailable_reason:
            raise ValueError("a plan with alternatives states no unavailable_reason")
        return self
