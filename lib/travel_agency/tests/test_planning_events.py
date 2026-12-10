"""Unit tests for the planning context's two contracts: a plan request and its plan."""

from decimal import Decimal

import pytest
from pydantic import ValidationError

from agentic_eda.contracts import binding_of, data_of, key_of
from travel_agency.event_types import PLAN_PROPOSED, PLAN_REQUESTED
from travel_agency.events.planning import (
    Alternative,
    Flights,
    JourneyFlights,
    Money,
    Offer,
    PlanProposed,
    PlanRequested,
    Ticket,
)

FLIGHTS = {
    "kind": "flights",
    "journeys": [
        {"origin": "NYC", "destination": "LIS", "departure_date": "2026-10-01"},
        {"origin": "LIS", "destination": "NYC", "departure_date": "2026-10-04"},
    ],
}
STAY_WANTED = {"kind": "stay", "city": "LIS", "check_in": "2026-10-01", "check_out": "2026-10-04"}
REQUEST = {
    "trip_id": 42,
    "item": 1,
    "request_id": "42-1",
    "wanted": FLIGHTS,
    "adults": 2,
    "children": [],
    "budget": {"amount": "2900.00", "currency": "USD"},
    "preferences": "Wishes for this item:\n1. nonstop only\n\nWishes for the whole trip:\n1. quiet",
}
STAY = {
    "kind": "stay",
    "city": "LIS",
    "hotel": "Casa do Bairro",
    "rooms": 1,
    "room": "double",
    "check_in": "2026-10-01",
    "check_out": "2026-10-04",
    "rate_plan": "FLEXIBLE",
    "cancellation": "free until 48 hours before arrival",
    "offer": None,
    "backup": None,
}
SEGMENT = {
    "carrier": "WW",
    "number": "421",
    "origin": "JFK",
    "destination": "LIS",
    "departs": "2026-10-01T08:30:00Z",
    "arrives": "2026-10-01T15:40:00Z",
}
FLIGHTS_OFFERED = {
    "kind": "flights",
    "tickets": [{"journeys": [{"journey": 1, "segments": [SEGMENT]}], "fare_conditions": "no refund", "offer": None}],  # fmt: skip
}
BACK = {**SEGMENT, "number": "422", "origin": "LIS", "destination": "JFK",
        "departs": "2026-10-04T10:00:00Z", "arrives": "2026-10-04T18:10:00Z"}  # fmt: skip


def alternative(offered: dict, basis: str = "cheapest") -> dict:
    return {
        "basis": basis,
        "label": "Cheapest",
        "rationale": "the lowest total of every offer found",
        "offered": offered,
        "total": {"amount": "2650.00", "currency": "USD"},
    }


def plan(*alternatives: dict, **more) -> dict:
    return {"trip_id": 42, "item": 1, "request_id": "42-1", "alternatives": list(alternatives), **more}


def test_each_contract_is_bound_to_its_type_and_ordered_within_one_item_of_one_trip():
    assert binding_of(PlanRequested).type == PLAN_REQUESTED
    assert binding_of(PlanProposed).type == PLAN_PROPOSED
    assert binding_of(PlanRequested).order_per == ("trip_id", "item")
    assert binding_of(PlanProposed).order_per == ("trip_id", "item")


def test_the_key_of_both_events_is_the_trip_and_the_item_together():
    """The items of one trip are planned side by side; one item's requests stay in order."""
    assert key_of(PlanRequested.model_validate(REQUEST)) == "[42,1]"
    assert key_of(PlanProposed.model_validate(plan(alternative(FLIGHTS_OFFERED)))) == "[42,1]"
    second = PlanRequested.model_validate({**REQUEST, "item": 2, "wanted": {**STAY_WANTED, "rooms": 1}})
    assert key_of(second) == "[42,2]"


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


def test_a_stay_may_state_no_rooms_and_a_range_of_days_at_each_end():
    wanted = {**STAY_WANTED, "earliest_check_in": "2026-09-30", "latest_check_out": "2026-10-06"}
    stay = PlanRequested.model_validate({**REQUEST, "wanted": wanted}).wanted
    assert stay.rooms is None
    assert (stay.earliest_check_in.day, stay.latest_check_in) == (30, None)  # null: the day itself
    assert "rooms" not in data_of(PlanRequested.model_validate({**REQUEST, "wanted": wanted}))["wanted"]


def test_a_stay_with_its_dates_out_of_order_is_a_valid_event():
    # Dates in order are the Trip's check, answered with TripRequestRejected.
    PlanRequested.model_validate({**REQUEST, "wanted": {**STAY_WANTED, "check_out": "2026-10-01"}})
    # A range holding the day asked for is the Trip's check, answered with TripRequestRejected.
    PlanRequested.model_validate({**REQUEST, "wanted": {**STAY_WANTED, "earliest_check_in": "2026-10-02"}})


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
    assert "car_class" not in PlanRequested.model_fields
    assert "reason" not in data_of(request)
    again = PlanRequested.model_validate({**REQUEST, "reason": "a day later"})
    assert data_of(again)["reason"] == "a day later"


def test_the_preferences_are_described_as_the_two_headed_lists_booking_composes():
    described = PlanRequested.model_fields["preferences"].description
    assert "this item" in described and "whole trip" in described


def test_money_is_exact_to_the_cent_and_text_on_the_wire():
    assert Money(amount=412.3, currency="USD").amount == Decimal("412.30")
    assert Money(amount="412.3", currency="USD").model_dump(mode="json") == {"amount": "412.30", "currency": "USD"}  # fmt: skip
    assert Money.model_validate_json('{"amount": 2900, "currency": "USD"}').amount == Decimal("2900.00")
    with pytest.raises(ValidationError, match="two decimal places"):
        Money(amount="412.301", currency="USD")
    added = Money(amount="0.10", currency="USD").amount + Money(amount="0.20", currency="USD").amount
    assert added == Decimal("0.30")  # a float would give 0.30000000000000004


def test_an_amount_too_large_to_be_exact_to_the_cent_is_refused_as_invalid():
    """Exact to the cent, an amount has at most 26 digits before the point (28 in all)."""
    assert Money(amount="9" * 26, currency="USD").amount == Decimal("9" * 26 + ".00")
    for amount in ("1e30", "1" + "0" * 26, 1e30):
        with pytest.raises(ValidationError, match="too large"):
            Money(amount=amount, currency="USD")
    with pytest.raises(ValidationError):  # an inbound request with such a budget never validates
        PlanRequested.model_validate({**REQUEST, "budget": {"amount": "1e30", "currency": "USD"}})


def test_an_alternative_offers_flights_or_a_stay_told_apart_by_its_kind():
    proposed = PlanProposed.model_validate(plan(alternative(FLIGHTS_OFFERED), alternative(STAY, "best value")))  # fmt: skip
    flights, stay = (a.offered for a in proposed.alternatives)
    assert (flights.kind, flights.tickets[0].journeys[0].segments[0].carrier) == ("flights", "WW")
    assert (stay.kind, stay.hotel) == ("stay", "Casa do Bairro")
    assert "kind" not in Ticket.model_fields and "kind" not in JourneyFlights.model_fields


def quote(offer_id: str, amount: str = "900.00") -> dict:
    return {"supplier": "Airline", "offer_id": offer_id, "price": {"amount": amount, "currency": "USD"}, "valid_until": "2026-09-20T22:30:00Z"}  # fmt: skip


def ticket(offer_id: str, *journeys: tuple[int, dict]) -> dict:
    """One ticket: one quote, and the flights of each journey covered."""
    covered = [{"journey": n, "segments": [segment]} for n, segment in journeys]
    return {"journeys": covered, "fare_conditions": "no refund", "offer": quote(offer_id)}


def flights_of(*tickets: dict) -> dict:
    return {"kind": "flights", "tickets": list(tickets)}


THIRD = {**SEGMENT, "number": "423", "origin": "JFK", "destination": "MAD",
         "departs": "2026-10-08T10:00:00Z", "arrives": "2026-10-08T17:10:00Z"}  # fmt: skip
FOURTH = {**SEGMENT, "number": "424", "origin": "MAD", "destination": "JFK",
          "departs": "2026-10-12T10:00:00Z", "arrives": "2026-10-12T18:10:00Z"}  # fmt: skip


def test_the_flights_of_an_alternative_are_one_ticket_or_several_each_with_its_journeys_and_one_offer():  # fmt: skip
    a_return = flights_of(ticket("R-1", (1, SEGMENT), (2, BACK)))
    two_one_ways = flights_of(ticket("O-1", (1, SEGMENT)), ticket("O-2", (2, BACK)))
    between = flights_of(ticket("R-2", (1, SEGMENT), (3, THIRD)), ticket("O-3", (2, BACK)))
    nested = flights_of(ticket("R-3", (1, SEGMENT), (4, FOURTH)), ticket("R-4", (2, BACK), (3, THIRD)))  # fmt: skip

    proposed = PlanProposed.model_validate(plan(*(alternative(f) for f in (a_return, two_one_ways, between, nested))))  # fmt: skip

    shapes = [[[j.journey for j in t.journeys] for t in a.offered.tickets] for a in proposed.alternatives]  # fmt: skip
    assert shapes == [[[1, 2]], [[1], [2]], [[1, 3], [2]], [[1, 4], [2, 3]]]
    (only,) = proposed.alternatives[0].offered.tickets
    assert only.offer.offer_id == "R-1" and only.journeys[1].segments[0].number == "422"
    assert data_of(proposed)["alternatives"][0]["total"] == {"amount": "2650.00", "currency": "USD"}
    assert set(Flights.model_fields) == {"kind", "tickets"}  # no field counts the tickets


@pytest.mark.parametrize(
    "tickets, why",
    [
        ([ticket("O-1", (1, SEGMENT)), ticket("O-3", (3, THIRD))], "journey 2 is covered by no ticket"),
        ([ticket("R-1", (1, SEGMENT), (2, BACK)), ticket("O-2", (2, BACK))], "journey 2 is covered twice"),  # fmt: skip
        ([ticket("R-1", (2, BACK), (1, SEGMENT))], "in travel order"),
        ([ticket("O-0", (0, SEGMENT)), ticket("O-1", (1, BACK))], "greater than or equal to 1"),
        ([ticket("O-2", (2, BACK)), ticket("O-1", (1, SEGMENT))], "in the order of their first journeys"),  # fmt: skip
        ([ticket("R-2", (2, BACK), (3, THIRD)), ticket("O-1", (1, SEGMENT))], "in the order of their first journeys"),  # fmt: skip
        ([ticket("SAME", (1, SEGMENT)), ticket("SAME", (2, BACK))], "one offer is one ticket"),
    ],
    ids=["a journey missing", "a journey covered twice", "out of order inside a ticket", "counted from 0", "tickets out of order", "a return after its one-way ticket", "two tickets of one offer"],  # fmt: skip
)
def test_the_tickets_cover_every_journey_from_one_exactly_once_and_rise_inside_a_ticket(tickets, why):
    with pytest.raises(ValidationError, match=why):
        PlanProposed.model_validate(plan(alternative(flights_of(*tickets))))


def test_tickets_planned_without_a_quote_share_no_offer_and_are_valid():
    unquoted = {"journeys": [{"journey": 2, "segments": [BACK]}], "fare_conditions": "no refund", "offer": None}  # fmt: skip
    first = {**unquoted, "journeys": [{"journey": 1, "segments": [SEGMENT]}]}

    proposed = PlanProposed.model_validate(plan(alternative(flights_of(first, unquoted))))

    assert [t.offer for t in proposed.alternatives[0].offered.tickets] == [None, None]


def test_an_alternative_with_no_ticket_is_invalid():
    with pytest.raises(ValidationError):
        PlanProposed.model_validate(plan(alternative(flights_of())))
    with pytest.raises(ValidationError):
        PlanProposed.model_validate(plan(alternative({"kind": "flights", "tickets": [{"journeys": [], "fare_conditions": "x", "offer": None}]})))  # fmt: skip


def test_the_tickets_are_described_for_a_reader_and_a_model_in_the_glossarys_words():
    described = " ".join(
        field.description
        for model in (Flights, Ticket, JourneyFlights)
        for field in model.model_fields.values()
        if field.description
    )
    assert "one-way" in described and "return" in described and "journey" in described
    assert "booking" not in described.lower()
    assert "tickets" in Alternative.model_fields["total"].description


def test_a_plan_holds_at_most_64_alternatives():
    PlanProposed.model_validate(plan(*[alternative(FLIGHTS_OFFERED)] * 64))
    with pytest.raises(ValidationError):
        PlanProposed.model_validate(plan(*[alternative(FLIGHTS_OFFERED)] * 65))


def test_a_plan_with_no_alternative_says_why_and_a_plan_with_some_does_not():
    empty = PlanProposed.model_validate(plan(unavailable_reason="the airline flies nowhere near"))
    assert empty.alternatives == []
    with pytest.raises(ValidationError, match="unavailable_reason"):
        PlanProposed.model_validate(plan())
    with pytest.raises(ValidationError, match="unavailable_reason"):
        PlanProposed.model_validate(plan(alternative(FLIGHTS_OFFERED), unavailable_reason="none"))


def test_a_note_is_left_out_of_the_wire_when_there_is_none():
    assert "note" not in data_of(PlanProposed.model_validate(plan(alternative(FLIGHTS_OFFERED))))
    noted = PlanProposed.model_validate(plan(alternative(FLIGHTS_OFFERED), note="No nonstop flight was found."))
    assert data_of(noted)["note"] == "No nonstop flight was found."


def test_a_stay_may_have_a_backup_and_the_backup_one_of_its_own():
    second = {**STAY, "hotel": "Grand Avenida"}
    first = {**STAY, "hotel": "Pensão Central", "backup": second}
    proposed = PlanProposed.model_validate(plan(alternative({**STAY, "backup": first})))
    assert proposed.alternatives[0].offered.backup.backup.hotel == "Grand Avenida"


def test_an_offer_is_valid_until_a_moment_with_its_time_zone():
    """Expiry is compared against the clock in UTC, and a time without a zone has no place on it."""
    quoted = {"supplier": "WW", "offer_id": "o-1", "price": {"amount": 900, "currency": "USD"}}
    assert Offer(**quoted, valid_until="2027-05-01T12:00:00Z").valid_until.utcoffset() is not None
    with pytest.raises(ValidationError, match="timezone"):
        Offer(**quoted, valid_until="2027-05-01T12:00:00")
