"""Unit tests for the planning context's two contracts: a plan request and its plan."""

import json
from decimal import Decimal

import pytest
from pydantic import ValidationError

from agentic_eda.contracts import NOT_DATA, binding_of, data_of, key_of, stated
from travel_agency.event_types import PLAN_PROPOSED, PLAN_REQUESTED
from travel_agency.events import planning
from travel_agency.events.planning import (
    Alternative,
    FareTicket,
    Flights,
    FlightsFare,
    JourneyFlights,
    Money,
    Offer,
    PlanProposed,
    PlanRequested,
    PriceRange,
    Stay,
    StayFare,
    Wish,
)

FLIGHTS = {
    "kind": "flights",
    "journeys": [
        {"origin": "NYC", "destination": "LIS", "departure_date": "2026-10-01"},
        {"origin": "LIS", "destination": "NYC", "departure_date": "2026-10-04"},
    ],
}
STAY_WANTED = {"kind": "stay", "city": "LIS", "check_in": "2026-10-01", "check_out": "2026-10-04"}


def usd(amount: str, currency: str = "USD") -> dict:
    return {"amount": amount, "currency": currency}


REQUEST = {
    "wanted": FLIGHTS,
    "adults": 2,
    "children": [],
    "price": {"at_most": {"amount": usd("2900.00"), "firm": False}},
    "wishes": [
        {"words": "nonstop only", "strength": "must", "judged": "item"},
        {"words": "quiet", "strength": "important", "judged": "whole"},
    ],
}
# The names removed from this contract: each is refused where a fact is built.
REMOVED = {
    PlanRequested: ("trip_id", "item", "request_id", "preferences"),
    PlanProposed: ("trip_id", "item", "request_id"),
}
STAY = {
    "kind": "stay",
    "city": "LIS",
    "hotel": "Casa do Bairro",
    "stars": 3,
    "area": "Alfama, quiet streets near the castle",
    "amenities": [],
    "rooms": 1,
    "check_in": "2026-10-01",
    "check_out": "2026-10-04",
}
STAY_FARE = {
    "kind": "stay",
    "room": "double",
    "rate_plan": "FLEXIBLE",
    "cancellation": "free until 48 hours before arrival",
    "offer": None,
    "backup": None,
    "total": usd("610.00"),
    "bases": [],
    "breaks": [],
}
SEGMENT = {
    "carrier": "WW",
    "number": "421",
    "origin": "JFK",
    "destination": "LIS",
    "departs": "2026-10-01T08:30:00Z",
    "arrives": "2026-10-01T15:40:00Z",
}
BACK = {**SEGMENT, "number": "422", "origin": "LIS", "destination": "JFK",
        "departs": "2026-10-04T10:00:00Z", "arrives": "2026-10-04T18:10:00Z"}  # fmt: skip
THIRD = {**SEGMENT, "number": "423", "origin": "JFK", "destination": "MAD",
         "departs": "2026-10-08T10:00:00Z", "arrives": "2026-10-08T17:10:00Z"}  # fmt: skip
FOURTH = {**SEGMENT, "number": "424", "origin": "MAD", "destination": "JFK",
          "departs": "2026-10-12T10:00:00Z", "arrives": "2026-10-12T18:10:00Z"}  # fmt: skip


def flown(*segments: dict) -> dict:
    """The flights of an item, one segment a journey, numbered from 1."""
    journeys = [{"journey": n, "segments": [s]} for n, s in enumerate(segments, start=1)]
    return {"kind": "flights", "journeys": journeys}


ONE_WAY = flown(SEGMENT)


def quote(offer_id: str, amount: str = "900.00") -> dict:
    return {"supplier": "Airline", "offer_id": offer_id, "price": usd(amount), "valid_until": "2026-09-20T22:30:00Z"}  # fmt: skip


def ticket(offer_id: str | None, *journeys: int) -> dict:
    """One ticket of a fare: the numbers of the journeys covered, and one quote."""
    offer = quote(offer_id) if offer_id else None
    return {"journeys": list(journeys), "fare_conditions": "no refund", "offer": offer}


def fare(*tickets: dict, total: str = "2650.00", bases: list | None = None, breaks: list | None = None) -> dict:  # fmt: skip
    return {"kind": "flights", "tickets": list(tickets), "total": usd(total), "bases": bases or [], "breaks": breaks or []}  # fmt: skip


def alternative(offered: dict, *fares: dict, breaks: list | None = None) -> dict:
    if not fares:
        fares = (fare(ticket(None, 1)),) if offered["kind"] == "flights" else (STAY_FARE,)
    return {
        "label": "Cheapest",
        "rationale": "the lowest total of every offer found",
        "offered": offered,
        "breaks": breaks or [],
        "fares": list(fares),
    }


def plan(*alternatives: dict, **more) -> dict:
    return {"alternatives": list(alternatives), **more}


def test_each_contract_is_bound_to_its_type_and_its_order_is_stated_at_the_publish():
    assert binding_of(PlanRequested).type == PLAN_REQUESTED
    assert binding_of(PlanProposed).type == PLAN_PROPOSED
    assert binding_of(PlanRequested).order_per is stated
    assert binding_of(PlanProposed).order_per is stated


def test_no_field_of_either_event_is_its_key_so_the_key_is_handed_where_it_is_published():
    """The requester states the order of a request, and the Planner echoes it on the plan: the
    library renders the values handed, and no field of the data names them."""
    for fact in (
        PlanRequested.model_validate(REQUEST),
        PlanProposed.model_validate(plan(alternative(ONE_WAY))),
    ):
        with pytest.raises(TypeError, match=type(fact).__name__):
            key_of(fact)


@pytest.mark.parametrize(
    "cls, name",
    [(cls, name) for cls, names in REMOVED.items() for name in names],
    ids=[f"{cls.__name__}.{name}" for cls, names in REMOVED.items() for name in names],
)
def test_each_removed_name_is_refused_where_the_fact_is_built(cls, name):
    """A field removed from this contract is refused by its name, by a dictionary and by a
    keyword alike, so a writer still naming it fails where the fact is built."""
    valid = REQUEST if cls is PlanRequested else plan(alternative(ONE_WAY))
    for build in (
        lambda: cls.model_validate({**valid, name: 1}),
        lambda: cls.model_validate_json(json.dumps({**valid, name: 1})),
        lambda: cls(**valid, **{name: 1}),
    ):
        with pytest.raises(ValidationError) as refused:
            build()
        (error,) = refused.value.errors()
        assert (error["type"], error["loc"]) == ("extra_forbidden", (name,))


def test_a_nested_value_class_still_ignores_a_key_it_does_not_declare():
    """The refusal is declared on the two events alone: a nested value class keeps Pydantic's
    default, so a later removal there adds the word to that class."""
    wanted = {**FLIGHTS, "seats": "aisle"}
    request = PlanRequested.model_validate({**REQUEST, "wanted": wanted})
    assert "seats" not in data_of(request)["wanted"]


def test_what_is_wanted_is_flights_or_a_stay_told_apart_by_its_kind():
    flights = PlanRequested.model_validate(REQUEST).wanted
    stay = PlanRequested.model_validate({**REQUEST, "wanted": {**STAY_WANTED, "rooms": 2}}).wanted
    assert (flights.kind, len(flights.journeys)) == ("flights", 2)
    assert (stay.kind, stay.rooms) == ("stay", 2)
    with pytest.raises(ValidationError):
        PlanRequested.model_validate({**REQUEST, "wanted": {**FLIGHTS, "kind": "car"}})


def test_a_flights_item_has_at_least_one_journey():
    with pytest.raises(ValidationError):
        PlanRequested.model_validate({**REQUEST, "wanted": {"kind": "flights", "journeys": []}})


def test_a_plan_request_of_more_journeys_than_booking_allows_still_validates():
    """The planning contract states no most journeys on a request: the Planner answers one of
    nine journeys by its guard."""
    journeys = [{**FLIGHTS["journeys"][n % 2], "departure_date": "2026-10-01"} for n in range(9)]
    request = PlanRequested.model_validate({**REQUEST, "wanted": {**FLIGHTS, "journeys": journeys}})
    assert len(request.wanted.journeys) == 9 > planning.MOST_JOURNEYS


def test_a_stay_may_state_no_rooms_and_a_range_of_days_at_each_end():
    wanted = {**STAY_WANTED, "earliest_check_in": "2026-09-30", "latest_check_out": "2026-10-06"}
    stay = PlanRequested.model_validate({**REQUEST, "wanted": wanted}).wanted
    assert stay.rooms is None
    assert (stay.earliest_check_in.day, stay.latest_check_in) == (30, None)  # null: the day itself
    assert (
        "rooms"
        not in data_of(PlanRequested.model_validate({**REQUEST, "wanted": wanted}))["wanted"]
    )


def test_a_stay_with_its_dates_out_of_order_is_a_valid_event():
    # Dates in order are the Trip's check, answered with TripRequestRejected.
    PlanRequested.model_validate({**REQUEST, "wanted": {**STAY_WANTED, "check_out": "2026-10-01"}})
    # A range holding the day asked for is the Trip's check, answered with TripRequestRejected.
    PlanRequested.model_validate(
        {**REQUEST, "wanted": {**STAY_WANTED, "earliest_check_in": "2026-10-02"}}
    )


def test_a_journey_may_start_earlier_or_later_and_never_a_negative_number_of_days():
    def flying(**window) -> dict:
        journey = {**FLIGHTS["journeys"][0], **window}
        return {**REQUEST, "wanted": {"kind": "flights", "journeys": [journey]}}

    exactly = PlanRequested.model_validate(flying()).wanted.journeys[0]
    assert (exactly.days_before, exactly.days_after) == (None, None)  # optional, and unset
    PlanRequested.model_validate(flying(days_before=3, days_after=1))
    # A window of at most three days is the Trip's check, answered with TripRequestRejected.
    PlanRequested.model_validate(flying(days_after=4))
    with pytest.raises(ValidationError):
        PlanRequested.model_validate(flying(days_before=-1))


def test_the_rule_on_held_infants_allows_one_infant_without_a_seat_for_each_adult():
    held, seated = planning.Child(age=1, own_seat=False), planning.Child(age=1, own_seat=True)
    planning.require_an_adult_for_each_held_infant(2, [held, held, seated])
    planning.require_an_adult_for_each_held_infant(1, [held, seated, seated])
    with pytest.raises(ValueError, match="an adult holds one infant at most"):
        planning.require_an_adult_for_each_held_infant(1, [held, held])


def test_the_rule_on_seats_gives_a_seat_of_their_own_to_every_child_of_2_or_older():
    planning.require_a_seat_for_a_child_of_2_or_older(age=1, own_seat=False)
    planning.require_a_seat_for_a_child_of_2_or_older(age=2, own_seat=True)
    with pytest.raises(ValueError, match="a child of 2 or older has a seat of their own"):
        planning.require_a_seat_for_a_child_of_2_or_older(age=2, own_seat=False)


def test_an_infant_has_a_seat_or_is_held_and_an_older_child_always_has_a_seat():
    def party(adults: int, *children: tuple[int, bool]) -> dict:
        ages = [{"age": age, "own_seat": own_seat} for age, own_seat in children]
        return {**REQUEST, "adults": adults, "children": ages}

    PlanRequested.model_validate(party(1, (0, False)))  # held
    PlanRequested.model_validate(party(1, (0, True), (1, True), (1, True)))  # all seated
    with pytest.raises(ValidationError, match="holds one infant"):
        PlanRequested.model_validate(party(1, (0, False), (1, False)))
    with pytest.raises(ValidationError, match="seat of their own"):
        PlanRequested.model_validate(party(2, (7, False)))


def test_the_request_carries_no_car_and_a_reason_only_when_given():
    request = PlanRequested.model_validate(REQUEST)
    assert set(PlanRequested.model_fields) - NOT_DATA == {
        "wanted",
        "adults",
        "children",
        "price",
        "wishes",
        "reason",
    }  # exactly these: a field added under any name fails
    assert set(PlanProposed.model_fields) - NOT_DATA == {
        "alternatives",
        "unavailable_reason",
        "note",
    }
    assert "reason" not in data_of(request)
    again = PlanRequested.model_validate({**REQUEST, "reason": "a day later"})
    assert data_of(again)["reason"] == "a day later"
    assert "plans nothing" in PlanRequested.model_fields["reason"].description


def test_the_wishes_travel_as_fields_each_with_its_strength_and_where_it_is_judged():
    request = PlanRequested.model_validate(REQUEST)
    assert request.wishes == [
        Wish(words="nonstop only", strength="must", judged="item"),
        Wish(words="quiet", strength="important", judged="whole"),
    ]
    assert data_of(request)["wishes"][1] == {"words": "quiet", "strength": "important", "judged": "whole"}  # fmt: skip
    assert set(Wish.model_fields) == {"words", "strength", "judged"}
    for name, wrong in (("strength", "a must"), ("judged", "trip")):
        with pytest.raises(ValidationError, match=name):
            Wish.model_validate(
                {"words": "quiet", "strength": "must", "judged": "item", name: wrong}
            )
    with pytest.raises(ValidationError, match="wishes"):  # required: none is an empty list
        PlanRequested.model_validate({k: v for k, v in REQUEST.items() if k != "wishes"})
    assert PlanRequested.model_validate({**REQUEST, "wishes": []}).wishes == []


def test_the_wishes_are_described_for_this_item_and_for_the_whole_and_name_no_trip():
    described = " ".join(
        field.description
        for field in (*PlanRequested.model_fields.values(), *Wish.model_fields.values())
        if field.description
    )
    assert "this item" in described and "the whole" in described
    assert "trip" not in described.lower() and "booking" not in described.lower()


def test_a_childs_age_is_taken_at_the_end_of_the_item():
    assert planning.Child.model_fields["age"].description == "In years at the end of the item."


def test_the_request_places_a_price_range_on_the_item_and_no_budget():
    request = PlanRequested.model_validate(REQUEST)
    assert "budget" not in PlanRequested.model_fields
    at_most = request.price.at_most
    assert (at_most.amount.amount, at_most.firm, request.price.at_least) == (Decimal("2900.00"), False, None)  # fmt: skip
    none = PlanRequested.model_validate({**REQUEST, "price": None})
    # required, so there, null included
    assert none.price is None and data_of(none)["price"] is None
    with pytest.raises(ValidationError, match="price"):
        PlanRequested.model_validate(
            {key: value for key, value in REQUEST.items() if key != "price"}
        )


def test_a_price_range_has_an_end_or_two_in_one_currency_the_lower_not_above_the_higher():
    def limit(amount: str, currency: str = "USD", firm: bool = False) -> dict:
        return {"amount": usd(amount, currency), "firm": firm}

    both = PriceRange.model_validate(
        {"at_least": limit("300.00", firm=True), "at_most": limit("600.00")}
    )
    assert (both.at_least.firm, both.at_most.firm) == (True, False)  # a must, and a liking
    exact = PriceRange.model_validate({"at_least": limit("450.00"), "at_most": limit("450.00")})
    assert exact.at_least.amount == exact.at_most.amount  # equal ends ask for an exact price
    with pytest.raises(ValidationError, match="at least one end"):
        PriceRange.model_validate({})
    with pytest.raises(ValidationError, match="one currency"):
        PriceRange.model_validate({"at_least": limit("300.00", "EUR"), "at_most": limit("600.00")})
    with pytest.raises(ValidationError, match="above"):
        PriceRange.model_validate({"at_least": limit("700.00"), "at_most": limit("600.00")})
    # an event holding one is invalid
    with pytest.raises(ValidationError, match="at least one end"):
        PlanRequested.model_validate({**REQUEST, "price": {}})
    with pytest.raises(ValidationError, match="firm"):  # a limit says whether it is a must
        PriceRange.model_validate({"at_most": {"amount": usd("600.00")}})


def test_money_is_exact_to_the_cent_and_text_on_the_wire():
    assert Money(amount=412.3, currency="USD").amount == Decimal("412.30")
    assert Money(amount="412.3", currency="USD").model_dump(mode="json") == {"amount": "412.30", "currency": "USD"}  # fmt: skip
    assert Money.model_validate_json('{"amount": 2900, "currency": "USD"}').amount == Decimal(
        "2900.00"
    )
    with pytest.raises(ValidationError, match="two decimal places"):
        Money(amount="412.301", currency="USD")
    added = (
        Money(amount="0.10", currency="USD").amount + Money(amount="0.20", currency="USD").amount
    )
    assert added == Decimal("0.30")  # a float would give 0.30000000000000004


def test_an_amount_too_large_to_be_exact_to_the_cent_is_refused_as_invalid():
    """Exact to the cent, an amount has at most 26 digits before the point (28 in all)."""
    assert Money(amount="9" * 26, currency="USD").amount == Decimal("9" * 26 + ".00")
    for amount in ("1e30", "1" + "0" * 26, 1e30):
        with pytest.raises(ValidationError, match="too large"):
            Money(amount=amount, currency="USD")
    with pytest.raises(ValidationError):  # an inbound request with such a limit never validates
        PlanRequested.model_validate(
            {**REQUEST, "price": {"at_most": {"amount": usd("1e30"), "firm": True}}}
        )


def test_an_alternative_offers_flights_or_a_stay_told_apart_by_its_kind():
    proposed = PlanProposed.model_validate(plan(alternative(ONE_WAY), alternative(STAY)))
    flights, stay = (a.offered for a in proposed.alternatives)
    assert (flights.kind, flights.journeys[0].segments[0].carrier) == ("flights", "WW")
    assert (stay.kind, stay.hotel, stay.stars, stay.amenities) == ("stay", "Casa do Bairro", 3, [])
    assert "kind" not in FareTicket.model_fields and "kind" not in JourneyFlights.model_fields


def test_the_old_shape_is_gone_from_the_contract():
    assert not hasattr(planning, "Ticket") and not hasattr(planning, "StayItem")
    assert {"basis", "total"}.isdisjoint(Alternative.model_fields)
    assert set(Alternative.model_fields) == {"label", "rationale", "offered", "breaks", "fares"}


def test_a_fare_holds_its_own_total_and_the_bases_and_likings_marked_on_it():
    marked = fare(ticket("O-1", 1), total="410.00", bases=["cheapest", "best value"], breaks=["nonstop"])  # fmt: skip
    proposed = PlanProposed.model_validate(
        plan(alternative(ONE_WAY, marked, breaks=["before noon"]))
    )
    (alt,) = proposed.alternatives
    (first,) = alt.fares
    assert (first.total.amount, first.bases, first.breaks) == (Decimal("410.00"), ["cheapest", "best value"], ["nonstop"])  # fmt: skip
    assert alt.breaks == ["before noon"]
    assert data_of(proposed)["alternatives"][0]["fares"][0]["total"] == usd("410.00")
    with pytest.raises(ValidationError):  # "other" is no basis: no basis is an empty list
        PlanProposed.model_validate(
            plan(alternative(ONE_WAY, fare(ticket(None, 1), bases=["other"])))
        )


def test_an_alternative_holds_one_to_four_fares_of_the_kind_of_what_it_offers():
    four = [fare(ticket(f"O-{n}", 1), total=f"{400 + n}.00") for n in range(4)]
    assert len(PlanProposed.model_validate(plan(alternative(ONE_WAY, *four))).alternatives[0].fares) == 4  # fmt: skip
    with pytest.raises(ValidationError, match="at most 4"):
        PlanProposed.model_validate(plan(alternative(ONE_WAY, *four, fare(ticket("O-9", 1)))))
    with pytest.raises(ValidationError, match="at least 1"):
        PlanProposed.model_validate(plan({**alternative(ONE_WAY), "fares": []}))
    with pytest.raises(ValidationError, match="of the kind"):
        PlanProposed.model_validate(plan(alternative(ONE_WAY, STAY_FARE)))
    with pytest.raises(ValidationError, match="of the kind"):
        PlanProposed.model_validate(plan(alternative(STAY, fare(ticket(None, 1)))))


def test_the_flights_are_stated_once_every_journey_in_order_and_each_fare_buys_them():
    a_return = fare(ticket("R-1", 1, 2))
    two_one_ways = fare(ticket("O-1", 1), ticket("O-2", 2), total="2710.00")
    proposed = PlanProposed.model_validate(plan(alternative(flown(SEGMENT, BACK), a_return, two_one_ways)))  # fmt: skip
    (alt,) = proposed.alternatives
    assert [j.journey for j in alt.offered.journeys] == [1, 2]
    assert alt.offered.journeys[1].segments[0].number == "422"
    assert [[t.journeys for t in f.tickets] for f in alt.fares] == [[[1, 2]], [[1], [2]]]
    assert set(Flights.model_fields) == {"kind", "journeys"}  # no field counts the tickets
    with pytest.raises(ValidationError, match="journeys 1 and on"):
        PlanProposed.model_validate(plan(alternative({"kind": "flights", "journeys": [{"journey": 2, "segments": [BACK]}]})))  # fmt: skip
    with pytest.raises(ValidationError, match="journey 2 is covered by no ticket"):
        PlanProposed.model_validate(plan(alternative(flown(SEGMENT, BACK), fare(ticket("O-1", 1)))))
    with pytest.raises(ValidationError, match=r"cover the journeys \[1\], never \[1, 2\]"):
        PlanProposed.model_validate(plan(alternative(ONE_WAY, fare(ticket("R-1", 1, 2)))))


def test_the_rule_on_a_fare_and_what_is_offered_holds_its_kind_and_every_journey_offered():
    """One rule, checked by an alternative for each of its fares and by a pick for its fare."""
    rule = planning.require_a_fare_buying_what_is_offered
    two = Flights.model_validate(flown(SEGMENT, BACK))
    a_return = FlightsFare.model_validate(fare(ticket("R-1", 1, 2)))
    rule(two, a_return)
    rule(Stay.model_validate(STAY), StayFare.model_validate(STAY_FARE))
    with pytest.raises(ValueError, match="of the kind of what is offered, flights"):
        rule(two, StayFare.model_validate(STAY_FARE))
    with pytest.raises(ValueError, match="of the kind of what is offered, stay"):
        rule(Stay.model_validate(STAY), a_return)
    with pytest.raises(ValueError, match="journey 2 is covered by no ticket"):
        rule(two, FlightsFare.model_validate(fare(ticket("O-1", 1))))
    with pytest.raises(ValueError, match=r"cover the journeys \[1\], never \[1, 2\]"):
        rule(Flights.model_validate(ONE_WAY), a_return)


def test_the_tickets_of_a_fare_may_cover_journeys_apart_one_ticket_between_the_two_of_another():
    between = fare(ticket("R-2", 1, 3), ticket("O-3", 2))
    nested = fare(ticket("R-3", 1, 4), ticket("R-4", 2, 3))
    offered = flown(SEGMENT, BACK, THIRD, FOURTH)
    four = PlanProposed.model_validate(plan(alternative(offered, nested)))
    assert [t.journeys for t in four.alternatives[0].fares[0].tickets] == [[1, 4], [2, 3]]
    three = PlanProposed.model_validate(plan(alternative(flown(SEGMENT, BACK, THIRD), between)))
    assert [t.journeys for t in three.alternatives[0].fares[0].tickets] == [[1, 3], [2]]


@pytest.mark.parametrize(
    "tickets, why",
    [
        ([ticket("O-1", 1), ticket("O-3", 3)], "journey 2 is covered by no ticket"),
        ([ticket("R-1", 1, 2), ticket("O-2", 2)], "journey 2 is covered twice"),
        ([ticket("R-1", 2, 1)], "in travel order"),
        ([ticket("O-0", 0), ticket("O-1", 1)], "greater than or equal to 1"),
        ([ticket("O-2", 2), ticket("O-1", 1)], "in the order of their first journeys"),
        ([ticket("R-2", 2, 3), ticket("O-1", 1)], "in the order of their first journeys"),
        ([ticket("SAME", 1), ticket("SAME", 2)], "one offer is one ticket"),
    ],
    ids=[
        "a journey missing",
        "a journey covered twice",
        "out of order inside a ticket",
        "counted from 0",
        "tickets out of order",
        "a return after its one-way ticket",
        "two tickets of one offer",
    ],
)
def test_the_tickets_of_a_fare_cover_every_journey_from_one_exactly_once_and_rise_inside_a_ticket(tickets, why):  # fmt: skip
    with pytest.raises(ValidationError, match=why):
        FlightsFare.model_validate(fare(*tickets))


def test_tickets_planned_without_a_quote_share_no_offer_and_are_valid():
    proposed = PlanProposed.model_validate(plan(alternative(flown(SEGMENT, BACK), fare(ticket(None, 1), ticket(None, 2)))))  # fmt: skip

    assert [t.offer for t in proposed.alternatives[0].fares[0].tickets] == [None, None]


def test_a_fare_with_no_ticket_and_a_ticket_with_no_journey_are_invalid():
    with pytest.raises(ValidationError):
        FlightsFare.model_validate(fare())
    with pytest.raises(ValidationError):
        FlightsFare.model_validate(fare({"journeys": [], "fare_conditions": "x", "offer": None}))


def test_the_tickets_are_described_for_a_reader_and_a_model_in_the_glossarys_words():
    described = " ".join(
        field.description
        for model in (Flights, FlightsFare, FareTicket, JourneyFlights)
        for field in model.model_fields.values()
        if field.description
    )
    assert "one-way" in described and "return" in described and "journey" in described
    assert "booking" not in described.lower()
    assert "tickets" in FlightsFare.model_fields["total"].description


def test_a_plan_holds_at_most_64_alternatives():
    PlanProposed.model_validate(plan(*[alternative(ONE_WAY)] * 64))
    with pytest.raises(ValidationError):
        PlanProposed.model_validate(plan(*[alternative(ONE_WAY)] * 65))


def test_a_plan_with_no_alternative_says_why_and_a_plan_with_some_does_not():
    empty = PlanProposed.model_validate(plan(unavailable_reason="the airline flies nowhere near"))
    assert empty.alternatives == []
    with pytest.raises(ValidationError, match="unavailable_reason"):
        PlanProposed.model_validate(plan())
    with pytest.raises(ValidationError, match="unavailable_reason"):
        PlanProposed.model_validate(plan(alternative(ONE_WAY), unavailable_reason="none"))


def test_a_note_is_left_out_of_the_wire_when_there_is_none():
    assert "note" not in data_of(PlanProposed.model_validate(plan(alternative(ONE_WAY))))
    noted = PlanProposed.model_validate(
        plan(alternative(ONE_WAY), note="No nonstop flight was found.")
    )
    assert data_of(noted)["note"] == "No nonstop flight was found."


def test_a_stay_fare_may_have_a_backup_and_the_backup_one_of_its_own():
    second = {"offered": {**STAY, "hotel": "Grand Avenida"}, "fare": STAY_FARE}
    first = {
        "offered": {**STAY, "hotel": "Pensão Central"},
        "fare": {**STAY_FARE, "backup": second},
    }
    proposed = PlanProposed.model_validate(plan(alternative(STAY, {**STAY_FARE, "backup": first})))
    backup = proposed.alternatives[0].fares[0].backup
    assert (backup.offered.hotel, backup.fare.backup.offered.hotel) == ("Pensão Central", "Grand Avenida")  # fmt: skip
    assert isinstance(backup.fare, StayFare) and isinstance(backup.offered, Stay)


def test_an_offer_is_valid_until_a_moment_with_its_time_zone():
    """Expiry is compared against the clock in UTC, and a time without a zone has no place on it."""
    quoted = {"supplier": "WW", "offer_id": "o-1", "price": {"amount": 900, "currency": "USD"}}
    assert Offer(**quoted, valid_until="2027-05-01T12:00:00Z").valid_until.utcoffset() is not None
    with pytest.raises(ValidationError, match="timezone"):
        Offer(**quoted, valid_until="2027-05-01T12:00:00")


# Each code of the shared contracts, held by its pattern: a value of the right form, and values
# refused (a name, a code in small letters, a code with a space or a line break).
CODES = [
    (planning.OriginDestination, "origin", "NYC", ["New York", "nyc", "NY", "NYC\nLIS"]),
    (planning.OriginDestination, "destination", "LIS", ["Lisbon", "lis", "LISB", " LIS"]),
    (planning.StayWanted, "city", "LIS", ["Lisbon", "lis", "LI S", "LIS\n"]),
    (planning.Money, "currency", "USD", ["dollars", "usd", "US$", "USD\nEUR"]),
    (planning.FlightSegment, "origin", "JFK", ["New York JFK", "jfk", "JF"]),
    (planning.FlightSegment, "destination", "LIS", ["Lisbon", "lis", "LISX"]),
    (planning.FlightSegment, "carrier", "WW", ["W", "ww", "WWW", "TAP Air"]),
    (planning.FlightSegment, "number", "421", ["WW421", "421x", "12345", "", "42 1"]),
    (planning.Stay, "city", "LIS", ["Lisbon", "lis", "LIS city"]),
]

PLACES = {
    planning.OriginDestination: {
        "origin": "NYC",
        "destination": "LIS",
        "departure_date": "2026-10-01",
    },
    planning.StayWanted: STAY_WANTED,
    planning.Money: usd("10.00"),
    planning.FlightSegment: SEGMENT,
    planning.Stay: STAY,
}


@pytest.mark.parametrize(
    "cls, name, right, wrong", CODES, ids=[f"{c.__name__}.{n}" for c, n, _, _ in CODES]
)
def test_each_code_of_the_contracts_is_held_to_its_form(cls, name, right, wrong):
    """A code is a format, never words: the contract takes the code and refuses a name or any
    other form, so a wrong code fails where the request or the plan is composed."""
    assert getattr(cls.model_validate({**PLACES[cls], name: right}), name) == right
    for each in wrong:
        with pytest.raises(ValidationError, match="should match pattern"):
            cls.model_validate({**PLACES[cls], name: each})


@pytest.mark.parametrize(
    "cls, name", [(c, n) for c, n, _, _ in CODES], ids=[f"{c.__name__}.{n}" for c, n, _, _ in CODES]
)
def test_each_code_states_its_pattern_in_the_schema(cls, name):
    """The pattern stands in the class's JSON schema, for every reader of the contract."""
    assert "pattern" in cls.model_json_schema()["properties"][name]
