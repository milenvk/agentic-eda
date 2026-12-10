"""Unit tests for the booking context's contracts: their keys, and what they carry."""

import pytest
from pydantic import ValidationError

from agentic_eda.contracts import binding_of, data_of, key_of
from travel_agency import event_types
from travel_agency.events import booking
from travel_agency.events.booking import (
    ClarificationRequested,
    ItineraryApproved,
    OptionSelectionRequested,
    ProposalReady,
    ProposalRejected,
    ProposalRejectionRequested,
    TripActionRefused,
    TripChanged,
    TripChangeRequested,
    TripCreated,
    TripRequested,
    TripRequestRejected,
    TripRequirements,
)

PARTIES = [
    {"party": 1, "name": "Anna", "adults": 2, "children": []},
    {"party": 2, "name": "David", "adults": 1, "children": [{"age": 1, "own_seat": False}]},
]
FLIGHTS = {
    "kind": "flights",
    "journeys": [
        {"origin": "NYC", "destination": "LIS", "departure_date": "2027-05-10"},
        {"origin": "LIS", "destination": "NYC", "departure_date": "2027-05-17"},
    ],
}
STAY = {"kind": "stay", "city": "LIS", "check_in": "2027-05-10", "check_out": "2027-05-17"}
REQUIREMENTS = {
    "parties": PARTIES,
    "items": [
        {"item": 1, "wanted": FLIGHTS, "parties": [{"party": 1}]},
        {"item": 2, "wanted": STAY, "parties": [{"party": 1}, {"party": 2, "from_date": "2027-05-12"}]},
    ],
    "budgets": [
        {"limit": {"amount": "3500.00", "currency": "USD"}, "covers": {"kind": "everything"}},
        {"limit": {"amount": 900, "currency": "USD"}, "covers": {"kind": "kinds", "kinds": ["stay"]}},
        {"limit": {"amount": 1400, "currency": "USD"}, "covers": {"kind": "items", "items": [1]}},
    ],
    "preferences": "quiet and walkable",
}
FLIGHTS_OFFERED = {
    "kind": "flights",
    "tickets": [
        {
            "journeys": [
                {
                    "journey": 1,
                    "segments": [
                        {
                            "carrier": "WW", "number": "421", "origin": "JFK", "destination": "LIS",
                            "departs": "2027-05-10T08:30:00Z", "arrives": "2027-05-10T15:40:00Z",
                        }
                    ],
                }
            ],
            "fare_conditions": "no refund",
            "offer": None,
        }
    ],
}  # fmt: skip
ITINERARY = {
    "rank": 1,
    "label": "Best value",
    "rationale": "nonstop both ways and a quiet hotel",
    "picks": [
        {
            "item": 1,
            "alternative": {
                "basis": "best value",
                "label": "Best value",
                "rationale": "nonstop",
                "offered": FLIGHTS_OFFERED,
                "total": {"amount": "1200.00", "currency": "USD"},
            },
        }
    ],
    "total": {"amount": "1200.00", "currency": "USD"},
    "gives_up": [],
}
TRIP = {"trip_id": 42, "customer_id": 1}

EVERY_EVENT = [
    TripRequested, TripRequestRejected, TripCreated, OptionSelectionRequested,
    ProposalRejectionRequested, TripChangeRequested, ProposalReady, ItineraryApproved,
    ProposalRejected, TripChanged, ClarificationRequested, TripActionRefused,
]  # fmt: skip


def test_booking_has_the_twelve_events_of_its_catalogue_and_no_reply_in_words():
    assert len(EVERY_EVENT) == 12
    for cls in EVERY_EVENT:
        assert binding_of(cls).type == f"booking.{cls.__name__}"
    assert not hasattr(booking, "CustomerReplied")
    assert not hasattr(event_types, "CUSTOMER_REPLIED")
    assert not hasattr(event_types, "ITINERARY_REJECTED")


def test_a_request_is_keyed_by_the_customer_since_no_trip_exists_yet():
    request = TripRequested(conversation_id="conv-7", customer_id=1, **REQUIREMENTS)
    assert binding_of(request).type == event_types.TRIP_REQUESTED
    assert key_of(request) == "1"  # one customer's requests are handled in order
    assert "trip_id" not in TripRequested.model_fields


def test_a_rejected_request_is_keyed_as_the_request_was():
    rejected = TripRequestRejected(conversation_id="conv-7", customer_id=1, reason="no dates")
    assert key_of(rejected) == "1"


def test_every_booking_event_names_the_customer():
    """A consumer never looks the customer up by the trip: the event says who it is about."""
    for cls in EVERY_EVENT:
        assert cls.model_fields["customer_id"].is_required(), cls.__name__


def test_the_references_are_data_on_the_events_that_introduce_them():
    """A consumer reads the reference from the event and needs no function for it."""
    assert TripCreated.model_fields["trip_reference"].is_required()
    assert ProposalReady.model_fields["proposal_reference"].is_required()
    assert ItineraryApproved.model_fields["proposal_reference"].is_required()


@pytest.mark.parametrize(
    "cls, fields",
    [
        (TripCreated, {"conversation_id": "conv-7", "trip_reference": "QX5V9L", "requirements": REQUIREMENTS, "requirements_revision": 1}),  # fmt: skip
        (OptionSelectionRequested, {"proposal": 2, "rank": 1}),
        (ProposalRejectionRequested, {"proposal": 2, "reason": "too early"}),
        (TripChangeRequested, {"requirements": REQUIREMENTS, "requirements_revision": 1, "reason": "a day later"}),  # fmt: skip
        (ProposalReady, {"proposal": 2, "proposal_reference": "QX5V9L-2", "requirements_revision": 1, "itineraries": [ITINERARY]}),  # fmt: skip
        (ItineraryApproved, {"proposal": 2, "proposal_reference": "QX5V9L-2", "rank": 1, "requirements_revision": 1}),  # fmt: skip
        (ProposalRejected, {"proposal": 2, "reason": "too early"}),
        (TripChanged, {"requirements": REQUIREMENTS, "requirements_revision": 2, "reason": "a day later"}),  # fmt: skip
        (ClarificationRequested, {"requirements_revision": 1, "cause": "over a budget", "items": [1], "question": "raise it?", "options": []}),  # fmt: skip
        (TripActionRefused, {"reason": "another customer's trip"}),
    ],
)
def test_every_event_about_a_trip_is_keyed_by_the_trip(cls, fields):
    assert key_of(cls(**TRIP, **fields)) == "42"


def test_a_proposal_is_named_by_its_number_within_the_trip_and_never_by_an_id():
    for cls in (OptionSelectionRequested, ProposalRejectionRequested, ProposalReady, ItineraryApproved, ProposalRejected):  # fmt: skip
        assert cls.model_fields["proposal"].annotation is int, cls.__name__
        assert "proposal_id" not in cls.model_fields, cls.__name__


def test_the_revision_in_force_is_named_requirements_revision():
    for cls in (TripCreated, TripChangeRequested, ProposalReady, ItineraryApproved, TripChanged, ClarificationRequested):  # fmt: skip
        assert cls.model_fields["requirements_revision"].is_required(), cls.__name__
        assert "revision" not in cls.model_fields, cls.__name__


def test_the_requirements_are_parties_items_budgets_and_the_travellers_words():
    requirements = TripRequirements.model_validate(REQUIREMENTS)
    flights, stay = requirements.items
    assert (flights.wanted.kind, stay.wanted.kind) == ("flights", "stay")
    assert stay.wanted.rooms is None  # a stay may state no rooms; Booking's brief states them
    assert stay.parties[1].from_date.day == 12 and stay.parties[0].from_date is None
    assert [budget.covers.kind for budget in requirements.budgets] == ["everything", "kinds", "items"]
    assert requirements.budgets[1].covers.kinds == ["stay"]
    assert requirements.budgets[2].covers.items == [1]


def test_a_budget_covers_one_of_three_cases_each_named_by_its_kind():
    def covering(covers: dict) -> dict:
        budget = {"limit": {"amount": 100, "currency": "USD"}, "covers": covers}
        return {**REQUIREMENTS, "budgets": [budget]}

    with pytest.raises(ValidationError):
        TripRequirements.model_validate(covering({"kind": "kinds", "kinds": []}))
    with pytest.raises(ValidationError):
        TripRequirements.model_validate(covering({"kind": "items", "items": []}))
    with pytest.raises(ValidationError):
        TripRequirements.model_validate(covering({"kind": "party", "party": 1}))  # never a party


def test_an_item_is_for_at_least_one_party():
    with pytest.raises(ValidationError):
        TripRequirements.model_validate({**REQUIREMENTS, "items": [{**REQUIREMENTS["items"][0], "parties": []}]})  # fmt: skip


def _with_item(wanted: dict, parties=({"party": 1},)) -> dict:
    return {**REQUIREMENTS, "items": [{"item": 1, "wanted": wanted, "parties": list(parties)}]}


@pytest.mark.parametrize(
    "requirements",
    [
        # Dates in order are the Trip's check, answered with TripRequestRejected.
        _with_item({**STAY, "check_in": "2027-05-17", "check_out": "2027-05-10"}),
        # A window of at most three days is the Trip's check, answered with TripRequestRejected.
        _with_item({"kind": "flights", "journeys": [{**FLIGHTS["journeys"][0], "days_after": 4}]}),
        # The parties' numbering is the Trip's check, answered with TripRequestRejected.
        {**REQUIREMENTS, "parties": [PARTIES[0], {**PARTIES[1], "party": 1}]},
        # The items' numbering is the Trip's check, answered with TripRequestRejected.
        {**REQUIREMENTS, "items": [REQUIREMENTS["items"][0], {**REQUIREMENTS["items"][1], "item": 1}]},
        # An item naming only stated parties is the Trip's check, answered with TripRequestRejected.
        _with_item(STAY, parties=[{"party": 3}]),
    ],
    ids=["dates out of order", "a four-day window", "two parties with one number", "two items with one number", "an item naming a party not stated"],  # fmt: skip
)
def test_a_request_breaking_a_rule_of_the_trip_is_a_valid_event(requirements):
    """The contracts hold no rule of the Trip, so such a request reaches the Booking agent."""
    TripRequested.model_validate({**requirements, "conversation_id": "conv-7", "customer_id": 1})


def test_a_party_keeps_the_rule_on_held_infants():
    with pytest.raises(ValidationError, match="one infant at most"):
        TripRequirements.model_validate(
            {**REQUIREMENTS, "parties": [{**PARTIES[0], "adults": 1, "children": [{"age": 1, "own_seat": False}] * 2}]}  # fmt: skip
        )


def test_an_itinerary_picks_one_alternative_per_item_and_states_what_it_gives_up():
    ready = ProposalReady(**TRIP, proposal=2, proposal_reference="QX5V9L-2", requirements_revision=1, itineraries=[ITINERARY])  # fmt: skip
    (itinerary,) = ready.itineraries
    assert itinerary.picks[0].alternative.offered.kind == "flights"
    assert data_of(ready)["itineraries"][0]["gives_up"] == []  # required, so always there
    with pytest.raises(ValidationError):
        ProposalReady(**TRIP, proposal=2, proposal_reference="QX5V9L-2", requirements_revision=1, itineraries=[ITINERARY] * 11)  # fmt: skip


def test_a_question_names_its_cause_and_offers_trade_offs_with_their_requirements():
    option = {"label": "Raise the budget", "summary": "to 3,700", "requirements": REQUIREMENTS}
    question = ClarificationRequested(
        **TRIP, requirements_revision=1, cause="nothing found", items=[2], question="?", options=[option]
    )
    assert question.options[0].requirements.items[1].wanted.city == "LIS"
    with pytest.raises(ValidationError):
        ClarificationRequested(**TRIP, requirements_revision=1, cause="bad weather", items=[], question="?", options=[])  # fmt: skip
