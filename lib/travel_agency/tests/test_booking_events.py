"""Unit tests for the booking context's contracts: their keys, and what they carry."""

import json
from datetime import date, timedelta

import pytest
from pydantic import BaseModel, ValidationError

from agentic_eda.contracts import NOT_DATA, binding_of, data_of, key_of, read_tolerantly
from travel_agency import event_types
from travel_agency.events import booking, planning
from travel_agency.events.booking import (
    Budget,
    ClarificationRequested,
    Everything,
    ItineraryApproved,
    Items,
    Kinds,
    OptionSelectionRequested,
    ProposalReady,
    ProposalRejected,
    ProposalRejectionRequested,
    TripActionRefused,
    TripChanged,
    TripChangeRequested,
    TripCreated,
    TripItinerary,
    TripRequested,
    TripRequestRejected,
    TripRequirements,
    Wish,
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


def usd(amount) -> dict:
    return {"amount": amount, "currency": "USD"}


REQUIREMENTS = {
    "parties": PARTIES,
    "items": [
        {"item": 1, "wanted": FLIGHTS, "parties": [{"party": 1}]},
        {
            "item": 2,
            "wanted": STAY,
            "parties": [{"party": 1}, {"party": 2, "from_date": "2027-05-12"}],
        },
    ],
    "budgets": [
        {"covers": {"kind": "everything"}, "at_most": {"amount": usd("3500.00"), "firm": False}},
        {
            "covers": {"kind": "kinds", "kinds": ["stay"]},
            "at_least": {"amount": usd(300), "firm": True},
            "at_most": {"amount": usd(900), "firm": False},
        },
        {"covers": {"kind": "items", "items": [1]}, "at_most": {"amount": usd(1400), "firm": True}},
    ],
}
WORDS = "quiet and walkable"  # the parties' words, stated on a request beside the requirements
SEGMENT = {
    "carrier": "WW",
    "number": "421",
    "origin": "JFK",
    "destination": "LIS",
    "departs": "2027-05-10T08:30:00Z",
    "arrives": "2027-05-10T15:40:00Z",
}
FLIGHTS_OFFERED = {"kind": "flights", "journeys": [{"journey": 1, "segments": [SEGMENT]}]}
FLIGHTS_FARE = {
    "kind": "flights",
    "tickets": [{"journeys": [1], "fare_conditions": "no refund", "offer": None}],
    "total": usd("1200.00"),
    "bases": ["best value"],
    "breaks": ["a liking for an aisle seat"],
}
ITINERARY = {
    "rank": 1,
    "label": "Best value",
    "rationale": "nonstop both ways and a quiet hotel",
    "picks": [{"item": 1, "offered": FLIGHTS_OFFERED, "fare": FLIGHTS_FARE}],
    "total": usd("1200.00"),
    "gives_up": [],
    "broken_limits": [
        {"covers": {"kind": "everything"}, "end": "at_most", "limit": usd(1000), "by": usd(200)}
    ],
}
SUGGESTION = {
    "label": "One room fewer",
    "summary": "stay 2 in one room",
    "requirements": REQUIREMENTS,
    "withdrawn_wishes": [],
}
WISH = {
    "id": "w1",
    "words": "a quiet hotel",
    "asked_by": [1, 2],
    "applies_to": {"kind": "items", "items": [2]},
    "strength": "important",
}
TRIP = {"trip_id": 42, "customer_id": 1}
READY = {"proposal": 2, "proposal_reference": "QX5V9L-2", "requirements_revision": 1}
QUESTION = {"requirements_revision": 1, "items": [1], "question": "raise it?"}

EVERY_EVENT = [
    TripRequested,
    TripRequestRejected,
    TripCreated,
    OptionSelectionRequested,
    ProposalRejectionRequested,
    TripChangeRequested,
    ProposalReady,
    ItineraryApproved,
    ProposalRejected,
    TripChanged,
    ClarificationRequested,
    TripActionRefused,
]


# The classes of booking's module holding no event: the parts of its events.
EVERY_PART = [
    booking.Child,
    booking.Party,
    booking.Participation,
    booking.TripItem,
    booking.Everything,
    booking.Kinds,
    booking.Items,
    booking.Budget,
    booking.TripRequirements,
    booking.WholeTrip,
    booking.Wish,
    booking.Pick,
    booking.BrokenLimit,
    booking.NamedParty,
    booking.GivenUp,
    booking.TripItinerary,
    booking.Suggestion,
]


def test_booking_has_exactly_the_twelve_events_of_its_catalogue():
    """A class or a booking type added under any name, or a type declared twice, fails the two
    equalities."""
    assert len(EVERY_EVENT) == 12
    for cls in EVERY_EVENT:
        assert binding_of(cls).type == f"booking.{cls.__name__}"
    declared = {
        cls
        for cls in vars(booking).values()
        if isinstance(cls, type) and cls.__module__ == booking.__name__
    }
    assert declared == set(EVERY_EVENT) | set(EVERY_PART)
    in_booking = [
        value
        for name, value in vars(event_types).items()
        if name.isupper() and isinstance(value, str) and value.partition(".")[0] == "booking"
    ]
    assert sorted(in_booking) == sorted(binding_of(cls).type for cls in EVERY_EVENT)


def test_a_request_is_keyed_by_the_customer_since_no_trip_exists_yet():
    request = TripRequested(
        conversation_id="conv-7", customer_id=1, preferences=WORDS, **REQUIREMENTS
    )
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
        (
            TripCreated,
            {
                "conversation_id": "conv-7",
                "trip_reference": "QX5V9L",
                "requirements": REQUIREMENTS,
                "requirements_revision": 1,
                "wishes": [WISH],
            },
        ),
        (OptionSelectionRequested, {"proposal": 2, "rank": 1}),
        (ProposalRejectionRequested, {"proposal": 2, "reason": "too early"}),
        (
            TripChangeRequested,
            {
                "requirements": REQUIREMENTS,
                "requirements_revision": 1,
                "preferences": "",
                "withdrawn_wishes": [],
                "reason": "a day later",
            },
        ),
        (ProposalReady, {**READY, "itineraries": [ITINERARY], "suggestions": []}),
        (
            ItineraryApproved,
            {
                "proposal": 2,
                "proposal_reference": "QX5V9L-2",
                "rank": 1,
                "requirements_revision": 1,
            },
        ),
        (ProposalRejected, {"proposal": 2, "reason": "too early"}),
        (
            TripChanged,
            {
                "requirements": REQUIREMENTS,
                "requirements_revision": 2,
                "wishes": [],
                "reason": "a day later",
            },
        ),
        (ClarificationRequested, {**QUESTION, "cause": "firm budget not met", "suggestions": []}),
        (TripActionRefused, {"reason": "another customer's trip"}),
    ],
)
def test_every_event_about_a_trip_is_keyed_by_the_trip(cls, fields):
    assert key_of(cls(**TRIP, **fields)) == "42"


def test_a_proposal_is_named_by_its_number_within_the_trip_and_never_by_an_id():
    """The fields of each class naming a proposal are exactly these, so a field added under
    any name fails."""
    proposal = {"trip_id", "customer_id", "proposal"}
    naming = {
        OptionSelectionRequested: proposal | {"rank"},
        ProposalRejectionRequested: proposal | {"reason"},
        ProposalReady: proposal
        | {"proposal_reference", "requirements_revision", "itineraries", "suggestions"},
        ItineraryApproved: proposal | {"proposal_reference", "rank", "requirements_revision"},
        ProposalRejected: proposal | {"reason"},
    }
    for cls, fields in naming.items():
        assert cls.model_fields["proposal"].annotation is int, cls.__name__
        assert set(cls.model_fields) - NOT_DATA == fields, cls.__name__


def test_the_revision_in_force_is_named_requirements_revision():
    naming = [
        TripCreated,
        TripChangeRequested,
        ProposalReady,
        ItineraryApproved,
        TripChanged,
        ClarificationRequested,
    ]
    for cls in naming:
        assert cls.model_fields["requirements_revision"].is_required(), cls.__name__
        assert "revision" not in cls.model_fields, cls.__name__


def test_the_requirements_are_parties_items_and_budgets():
    assert set(TripRequirements.model_fields) == {"parties", "items", "budgets"}
    requirements = TripRequirements.model_validate(REQUIREMENTS)
    flights, stay = requirements.items
    assert (flights.wanted.kind, stay.wanted.kind) == ("flights", "stay")
    assert stay.wanted.rooms is None  # a stay may state no rooms; Booking's brief states them
    assert stay.parties[1].from_date.day == 12 and stay.parties[0].from_date is None
    covers = [budget.covers.kind for budget in requirements.budgets]
    assert covers == ["everything", "kinds", "items"]
    assert requirements.budgets[1].covers.kinds == ["stay"]
    assert requirements.budgets[2].covers.items == [1]


def test_a_budget_has_a_highest_total_a_lowest_or_both_each_firm_or_a_liking():
    everything, stays, flights = TripRequirements.model_validate(REQUIREMENTS).budgets
    assert (everything.at_least, everything.at_most.firm) == (None, False)
    assert (stays.at_least.amount.amount, stays.at_least.firm) == (300, True)
    assert (stays.at_most.amount.amount, stays.at_most.firm) == (900, False)
    assert (flights.at_least, flights.at_most.firm) == (None, True)
    assert "limit" not in Budget.model_fields
    with pytest.raises(ValidationError):  # whether an end is firm is always stated
        Budget.model_validate({"covers": {"kind": "everything"}, "at_most": {"amount": usd(9)}})
    data = data_of(
        TripRequested(conversation_id="conv-7", customer_id=1, preferences=WORDS, **REQUIREMENTS)
    )
    assert "at_least" not in data["budgets"][0]  # an end left out is null, and none is sent


def test_a_budget_covers_one_of_three_cases_each_named_by_its_kind():
    def covering(covers: dict) -> dict:
        budget = {"covers": covers, "at_most": {"amount": usd(100), "firm": False}}
        return {**REQUIREMENTS, "budgets": [budget]}

    with pytest.raises(ValidationError):
        TripRequirements.model_validate(covering({"kind": "kinds", "kinds": []}))
    with pytest.raises(ValidationError):
        TripRequirements.model_validate(covering({"kind": "items", "items": []}))
    with pytest.raises(ValidationError):
        TripRequirements.model_validate(covering({"kind": "party", "party": 1}))  # never a party


def test_an_item_is_for_at_least_one_party():
    item = {**REQUIREMENTS["items"][0], "parties": []}
    with pytest.raises(ValidationError):
        TripRequirements.model_validate({**REQUIREMENTS, "items": [item]})


def _with_item(wanted: dict, parties=({"party": 1},)) -> dict:
    return {**REQUIREMENTS, "items": [{"item": 1, "wanted": wanted, "parties": list(parties)}]}


def _with_budgets(*budgets: dict) -> dict:
    return {**REQUIREMENTS, "budgets": list(budgets)}


EVERYTHING = {"kind": "everything"}


@pytest.mark.parametrize(
    "requirements",
    [
        _with_item({**STAY, "check_in": "2027-05-17", "check_out": "2027-05-10"}),
        _with_item({"kind": "flights", "journeys": [{**FLIGHTS["journeys"][0], "days_after": 4}]}),
        {**REQUIREMENTS, "parties": [PARTIES[0], {**PARTIES[1], "party": 1}]},
        {
            **REQUIREMENTS,
            "items": [REQUIREMENTS["items"][0], {**REQUIREMENTS["items"][1], "item": 1}],
        },
        _with_item(STAY, parties=[{"party": 3}]),
        _with_budgets({"covers": EVERYTHING}),
        _with_budgets(
            {
                "covers": EVERYTHING,
                "at_least": {"amount": usd(300), "firm": True},
                "at_most": {"amount": {"amount": 900, "currency": "EUR"}, "firm": True},
            }
        ),
        _with_budgets(
            {
                "covers": EVERYTHING,
                "at_least": {"amount": usd(901), "firm": False},
                "at_most": {"amount": usd(900), "firm": False},
            }
        ),
        _with_budgets(
            {"covers": EVERYTHING, "at_most": {"amount": usd(900), "firm": False}},
            {
                "covers": {"kind": "kinds", "kinds": ["flights", "stay"]},
                "at_most": {"amount": usd(800), "firm": True},
            },
        ),
        _with_budgets(
            {"covers": EVERYTHING, "at_most": {"amount": usd(900), "firm": False}},
            {
                "covers": {"kind": "items", "items": [2]},
                "at_least": {"amount": usd(1000), "firm": True},
            },
        ),
    ],
    ids=[
        "dates out of order",
        "a four-day window",
        "two parties with one number",
        "two items with one number",
        "an item naming a party not stated",
        "a budget with no end",
        "a budget in two currencies",
        "a lowest total above its highest",
        "two budgets covering the same items",
        "a part asked to cost more than the whole may",
    ],
)
def test_a_request_breaking_a_rule_of_the_trip_is_a_valid_event(requirements):
    """The contracts hold no rule of the Trip, so such a request reaches the Booking agent, which
    answers it with `TripRequestRejected` and the reason."""
    TripRequested.model_validate(
        {**requirements, "conversation_id": "conv-7", "customer_id": 1, "preferences": WORDS}
    )


def test_a_party_keeps_the_rule_on_held_infants():
    held = {**PARTIES[0], "adults": 1, "children": [{"age": 1, "own_seat": False}] * 2}
    with pytest.raises(ValidationError, match="an adult holds one infant at most"):
        TripRequirements.model_validate({**REQUIREMENTS, "parties": [held]})


def test_a_child_of_a_party_has_a_seat_of_their_own_from_2():
    booking.Child(age=1, own_seat=False)
    with pytest.raises(ValidationError, match="a child of 2 or older has a seat of their own"):
        booking.Child(age=2, own_seat=False)


def test_a_child_of_a_party_is_described_as_before_the_two_classes():
    assert booking.Child.model_json_schema() == {
        "title": "Child",
        "description": "One person under 18.",
        "type": "object",
        "properties": {
            "age": {
                "title": "Age",
                "description": "In years at the end of the trip.",
                "type": "integer",
                "minimum": 0,
                "maximum": 17,
            },
            "own_seat": {
                "title": "Own Seat",
                "description": "False only for an infant under 2 held by an adult.",
                "type": "boolean",
            },
        },
        "required": ["age", "own_seat"],
    }


def test_a_party_refuses_a_child_of_a_plan_request():
    """Booking's child is a class of its own: a child of a plan request, aged at the end of an
    item, is refused in a party, since a party's children are aged at the end of the trip."""
    child = planning.Child(age=7, own_seat=True)
    with pytest.raises(ValidationError) as refused:
        booking.Party(party=1, name="Anna", adults=1, children=[child])
    assert [(e["type"], e["loc"]) for e in refused.value.errors()] == [
        ("model_type", ("children", 0))
    ]
    seated = booking.Child(age=7, own_seat=True)
    assert booking.Party(party=1, name="Anna", adults=1, children=[seated]).children == [seated]


def test_an_option_picks_one_fare_of_one_alternative_for_each_item():
    ready = ProposalReady(**TRIP, **READY, itineraries=[ITINERARY], suggestions=[])
    (itinerary,) = ready.itineraries
    (pick,) = itinerary.picks
    assert (pick.offered.kind, pick.fare.kind) == ("flights", "flights")
    assert pick.fare.breaks == ["a liking for an aisle seat"]
    assert set(type(pick).model_fields) == {"item", "offered", "fare"}  # no label of the row
    stay_fare = {
        "kind": "stay",
        "room": "double",
        "rate_plan": "FLEXIBLE",
        "cancellation": "free until the day before",
        "offer": None,
        "backup": None,
        "total": usd("1200.00"),
        "bases": [],
        "breaks": [],
    }
    with pytest.raises(ValidationError, match="kind of what is offered"):
        TripItinerary.model_validate(
            {**ITINERARY, "picks": [{**ITINERARY["picks"][0], "fare": stay_fare}]}
        )
    with pytest.raises(ValidationError):
        ProposalReady(**TRIP, **READY, itineraries=[ITINERARY] * 11, suggestions=[])


def test_a_pick_holds_a_fare_covering_every_journey_of_its_flights_and_no_other():
    """The rule on an alternative's fares holds for the fare picked: of the kind offered, its
    tickets covering every journey of the flights, no fewer and no more."""
    back = {**SEGMENT, "number": "422", "origin": "LIS", "destination": "JFK",
            "departs": "2027-05-17T08:30:00Z", "arrives": "2027-05-17T19:40:00Z"}  # fmt: skip
    two = {"kind": "flights", "journeys": [*FLIGHTS_OFFERED["journeys"], {"journey": 2, "segments": [back]}]}  # fmt: skip
    a_return = {**FLIGHTS_FARE, "tickets": [{**FLIGHTS_FARE["tickets"][0], "journeys": [1, 2]}]}
    assert booking.Pick.model_validate({"item": 1, "offered": two, "fare": a_return}).item == 1
    with pytest.raises(ValidationError, match="journey 2 is covered by no ticket"):
        booking.Pick.model_validate({"item": 1, "offered": two, "fare": FLIGHTS_FARE})
    with pytest.raises(ValidationError, match=r"cover the journeys \[1\], never \[1, 2\]"):
        booking.Pick.model_validate({"item": 1, "offered": FLIGHTS_OFFERED, "fare": a_return})
    uncovered = {**ITINERARY, "picks": [{"item": 1, "offered": two, "fare": FLIGHTS_FARE}]}
    with pytest.raises(ValidationError, match="journey 2 is covered by no ticket"):
        ProposalReady(**TRIP, **READY, itineraries=[uncovered], suggestions=[])


def test_an_option_names_each_wish_given_up_as_the_wish_and_the_parties_it_fails():
    """The wish as it was in force, and each party with its name: a reader of the fact alone
    needs no requirements."""
    given_up = {"wish": WISH, "parties": [{"party": 2, "name": "David"}]}
    option = TripItinerary.model_validate({**ITINERARY, "gives_up": [given_up]})
    (entry,) = option.gives_up
    assert entry.wish == Wish.model_validate(WISH)
    assert [(each.party, each.name) for each in entry.parties] == [(2, "David")]
    assert option.model_dump(mode="json")["gives_up"] == [given_up]


@pytest.mark.parametrize(
    "entry",
    [
        "a quiet hotel",  # words, the field's earlier shape
        {"wish": "w1", "parties": [{"party": 2, "name": "David"}]},  # an id with no wish
        {"wish": WISH, "parties": [2]},  # a number with no name
        {"wish": WISH, "parties": []},  # a wish given up for nobody
        {"wish": WISH},
    ],
)
def test_an_entry_of_another_shape_is_refused(entry):
    with pytest.raises(ValidationError, match="gives_up"):
        TripItinerary.model_validate({**ITINERARY, "gives_up": [entry]})


def test_an_option_states_what_it_gives_up_and_every_soft_limit_it_passes():
    ready = ProposalReady(**TRIP, **READY, itineraries=[ITINERARY], suggestions=[])
    (broken,) = ready.itineraries[0].broken_limits
    assert (broken.covers, broken.end, broken.limit.amount, broken.by.amount) == (
        Everything(kind="everything"),
        "at_most",
        1000,
        200,
    )
    option = data_of(ready)["itineraries"][0]
    assert option["gives_up"] == []  # required, so always there
    without = {key: value for key, value in ITINERARY.items() if key != "broken_limits"}
    with pytest.raises(ValidationError):  # required: code always states it, empty or not
        TripItinerary.model_validate(without)
    with pytest.raises(ValidationError):
        TripItinerary.model_validate(
            {**ITINERARY, "broken_limits": [{**ITINERARY["broken_limits"][0], "end": "limit"}]}
        )
    passed = ITINERARY["broken_limits"][0]
    for covers in ({"kind": "stay"}, {"kind": "items", "items": []}, {"kind": "kinds"}):
        with pytest.raises(ValidationError):  # a budget is named by what it covers, as written
            TripItinerary.model_validate(
                {**ITINERARY, "broken_limits": [{**passed, "covers": covers}]}
            )
    numbered = {key: value for key, value in passed.items() if key != "covers"}
    with pytest.raises(ValidationError):  # never by a number
        TripItinerary.model_validate({**ITINERARY, "broken_limits": [{**numbered, "budget": 1}]})


def test_a_limit_passed_names_its_budget_by_what_the_budget_covers():
    stays = {"kind": "kinds", "kinds": ["stay"]}
    items = {"kind": "items", "items": [2, 3]}
    for covers, model in (
        (stays, Kinds(kind="kinds", kinds=["stay"])),
        (items, Items(kind="items", items=[2, 3])),
    ):
        option = TripItinerary.model_validate(
            {**ITINERARY, "broken_limits": [{**ITINERARY["broken_limits"][0], "covers": covers}]}
        )
        assert option.broken_limits[0].covers == model
        assert option.model_dump(mode="json")["broken_limits"][0]["covers"] == covers


def test_a_proposal_names_at_most_five_suggestions_each_with_its_requirements():
    ready = ProposalReady(**TRIP, **READY, itineraries=[ITINERARY], suggestions=[SUGGESTION])
    assert ready.suggestions[0].requirements.items[1].wanted.city == "LIS"
    assert (
        data_of(ProposalReady(**TRIP, **READY, itineraries=[ITINERARY], suggestions=[]))[
            "suggestions"
        ]
        == []
    )
    with pytest.raises(ValidationError):
        ProposalReady(**TRIP, **READY, itineraries=[ITINERARY], suggestions=[SUGGESTION] * 6)
    with pytest.raises(ValidationError):  # required: no default but null in a contract
        ProposalReady(**TRIP, **READY, itineraries=[ITINERARY])


def test_a_question_names_its_cause_and_offers_suggestions_with_their_requirements():
    question = ClarificationRequested(
        **TRIP, **QUESTION, cause="nothing found", suggestions=[SUGGESTION]
    )
    assert question.suggestions[0].requirements.items[1].wanted.city == "LIS"
    assert "options" not in ClarificationRequested.model_fields
    causes = ["nothing found", "dates do not meet", "firm budget not met", "nothing further found"]
    for cause in causes:
        ClarificationRequested(**TRIP, **QUESTION, cause=cause, suggestions=[])
    for cause in ("over a budget", "bad weather"):
        with pytest.raises(ValidationError):
            ClarificationRequested(**TRIP, **QUESTION, cause=cause, suggestions=[])
    with pytest.raises(ValidationError):
        ClarificationRequested(**TRIP, **QUESTION, cause=causes[0], suggestions=[SUGGESTION] * 6)


def test_a_change_of_requirements_is_a_suggestion_and_no_trade_off():
    assert not hasattr(booking, "TradeoffOption")
    assert set(booking.Suggestion.model_fields) == {
        "label",
        "summary",
        "requirements",
        "withdrawn_wishes",
    }


# --- the parties' words and the wishes read from them


def _classes_of_the_module() -> list[type[BaseModel]]:
    return [
        cls
        for cls in vars(booking).values()
        if isinstance(cls, type)
        and issubclass(cls, BaseModel)
        and cls.__module__ == booking.__name__
    ]


def test_only_the_two_requests_hold_free_text():
    holding = {
        cls.__name__ for cls in _classes_of_the_module() if "preferences" in cls.model_fields
    }
    assert holding == {"TripRequested", "TripChangeRequested"}


def test_every_new_field_is_required_or_null():
    """Importing the module passed `@event`, which refuses any default but null; the fields of
    the wishes are stated on every event, and the party writing alone defaults to null."""
    required = [
        (TripChangeRequested, "preferences"),
        (TripChangeRequested, "withdrawn_wishes"),
        (booking.Suggestion, "withdrawn_wishes"),
        (TripCreated, "wishes"),
        (TripChanged, "wishes"),
        (TripRequested, "preferences"),
        *((Wish, name) for name in Wish.model_fields),
        (TripItinerary, "gives_up"),
        *((booking.GivenUp, name) for name in booking.GivenUp.model_fields),
        *((booking.NamedParty, name) for name in booking.NamedParty.model_fields),
    ]
    for cls, name in required:
        assert cls.model_fields[name].is_required(), (cls.__name__, name)
    optional = [(TripRequested, "written_by"), (TripChangeRequested, "written_by")]
    optional.append((TripActionRefused, "request_type"))
    for cls, name in optional:
        field = cls.model_fields[name]
        assert not field.is_required() and field.default is None and field.default_factory is None


def test_a_request_with_no_writer_has_the_keys_of_06aff02():
    request = TripRequested(
        conversation_id="conv-7", customer_id=1, preferences=WORDS, **REQUIREMENTS
    )
    assert set(data_of(request)) == {
        "parties",
        "items",
        "budgets",
        "preferences",
        "conversation_id",
        "customer_id",
    }
    assert data_of(request.model_copy(update={"written_by": 2}))["written_by"] == 2


REQUESTS_ABOUT_A_TRIP = [
    event_types.OPTION_SELECTION_REQUESTED,
    event_types.PROPOSAL_REJECTION_REQUESTED,
    event_types.TRIP_CHANGE_REQUESTED,
]


@pytest.mark.parametrize("request_type", REQUESTS_ABOUT_A_TRIP)
def test_a_refusal_names_the_type_of_the_request_refused(request_type):
    refusal = TripActionRefused(**TRIP, reason="trip QX5V9L is approved", request_type=request_type)
    assert data_of(refusal) == {
        **TRIP,
        "reason": "trip QX5V9L is approved",
        "request_type": request_type,
    }


@pytest.mark.parametrize(
    "request_type",
    [event_types.TRIP_REQUESTED, event_types.TRIP_CHANGED, "TripChangeRequested", "change"],
)
def test_a_refusal_names_only_one_of_the_three_requests_about_a_trip(request_type):
    with pytest.raises(ValidationError):
        TripActionRefused(**TRIP, reason="refused", request_type=request_type)


def test_a_refusal_published_before_the_type_still_validates():
    """The data of a refusal as published at 26d699b, with no `request_type`."""
    before = {"trip_id": 42, "customer_id": 1, "reason": "trip QX5V9L is approved"}
    refusal = TripActionRefused.model_validate(before)
    assert refusal.request_type is None
    assert data_of(refusal) == before


def test_a_wish_names_its_id_its_words_its_parties_where_it_applies_and_its_strength():
    wish = Wish.model_validate(WISH)
    assert (wish.id, wish.asked_by, wish.applies_to.items) == ("w1", [1, 2], [2])
    across = Wish.model_validate({**WISH, "id": "w12", "applies_to": {"kind": "trip"}})
    assert across.applies_to.kind == "trip"
    for strength in ("must", "important", "nice to have"):
        Wish.model_validate({**WISH, "strength": strength})


@pytest.mark.parametrize(
    "changed",
    [
        {"asked_by": []},
        {"id": "1"},
        {"id": "w0"},
        {"id": "wish-1"},
        {"id": "w01"},
        {"applies_to": {"kind": "items", "items": []}},
        {"applies_to": {"kind": "everything"}},
        {"strength": "firm"},
    ],
    ids=[
        "no party",
        "an id with no w",
        "an id numbered 0",
        "an id of another form",
        "an id with a leading zero",
        "items holding no item",
        "a budget's coverage",
        "a strength of no level",
    ],
)
def test_a_wish_breaking_its_shape_is_invalid(changed):
    with pytest.raises(ValidationError):
        Wish.model_validate({**WISH, **changed})


# --- the most journeys of a flights item


def _flights_of(count: int) -> dict:
    """Flights of `count` journeys between New York and Lisbon, one a day from 2027-05-10."""
    first = date(2027, 5, 10)
    return {
        "kind": "flights",
        "journeys": [
            {
                "origin": ("NYC", "LIS")[n % 2],
                "destination": ("LIS", "NYC")[n % 2],
                "departure_date": str(first + timedelta(days=n)),
            }
            for n in range(count)
        ],
    }


def _flights_item(count: int) -> dict:
    """Item 2, flights of `count` journeys: its number is not its place in the list."""
    return {"item": 2, "wanted": _flights_of(count), "parties": [{"party": 1}]}


def _requirements_with_flights_of(count: int) -> dict:
    stay = {**REQUIREMENTS["items"][1], "item": 1}
    return {**REQUIREMENTS, "items": [stay, _flights_item(count)]}


def _suggestion(requirements: dict) -> dict:
    return {**SUGGESTION, "requirements": requirements}


# Every class holding an item, each with the data of one instance around the requirements given:
# the item itself, the requirements, the five classes holding requirements, and the two facts
# holding a suggestion.
HOLDING_AN_ITEM = {
    booking.TripItem: lambda requirements: requirements["items"][1],
    TripRequirements: lambda requirements: requirements,
    TripRequested: lambda requirements: {
        **requirements,
        "conversation_id": "conv-7",
        "customer_id": 1,
        "preferences": WORDS,
    },
    TripChangeRequested: lambda requirements: {
        **TRIP,
        "requirements": requirements,
        "requirements_revision": 1,
        "preferences": "",
        "withdrawn_wishes": [],
        "reason": "a day later",
    },
    TripCreated: lambda requirements: {
        **TRIP,
        "conversation_id": "conv-7",
        "trip_reference": "QX5V9L",
        "requirements": requirements,
        "requirements_revision": 1,
        "wishes": [],
    },
    TripChanged: lambda requirements: {
        **TRIP,
        "requirements": requirements,
        "requirements_revision": 2,
        "wishes": [],
        "reason": "a day later",
    },
    booking.Suggestion: _suggestion,
    ProposalReady: lambda requirements: {
        **TRIP,
        **READY,
        "itineraries": [ITINERARY],
        "suggestions": [_suggestion(requirements)],
    },
    ClarificationRequested: lambda requirements: {
        **TRIP,
        **QUESTION,
        "cause": "nothing found",
        "suggestions": [_suggestion(requirements)],
    },
}


def test_a_flights_item_of_more_than_the_most_journeys_is_refused_by_a_typed_error():
    """The refusal is read by its fields: its type, and the item, its journeys and the most."""
    with pytest.raises(ValidationError) as refused:
        booking.TripItem.model_validate(_flights_item(6))
    (error,) = refused.value.errors()
    assert error["type"] == "too_many_journeys"
    assert error["ctx"] == {"item": 2, "journeys": 6, "most": 5}


@pytest.mark.parametrize("cls", HOLDING_AN_ITEM, ids=lambda cls: cls.__name__)
def test_a_flights_item_of_the_most_journeys_validates_in_every_class_holding_an_item(cls):
    assert planning.MOST_JOURNEYS == 5
    cls.model_validate(HOLDING_AN_ITEM[cls](_requirements_with_flights_of(5)))


@pytest.mark.parametrize("cls", HOLDING_AN_ITEM, ids=lambda cls: cls.__name__)
def test_a_flights_item_of_more_than_the_most_journeys_is_refused_in_every_class_holding_one(cls):
    """A builder and a reader alike: the refusal is the item's, so every holder inherits it."""
    with pytest.raises(ValidationError) as refused:
        cls.model_validate(HOLDING_AN_ITEM[cls](_requirements_with_flights_of(6)))
    assert [(error["type"], error["ctx"]) for error in refused.value.errors()] == [
        ("too_many_journeys", {"item": 2, "journeys": 6, "most": 5})
    ]


def test_a_request_of_more_than_the_most_journeys_is_refused_where_it_is_read():
    """An inbound request is read tolerantly, unknown fields ignored, and still refused."""
    data = HOLDING_AN_ITEM[TripRequested](_requirements_with_flights_of(6))
    with pytest.raises(ValidationError) as refused:
        read_tolerantly(TripRequested, {**data, "a_field_of_a_later_build": 1})
    assert [error["type"] for error in refused.value.errors()] == ["too_many_journeys"]


def test_a_stay_has_no_journeys_and_is_never_refused_for_them(monkeypatch):
    monkeypatch.setattr(planning, "MOST_JOURNEYS", 0)
    TripRequirements.model_validate(_with_item(STAY))


def test_the_most_journeys_is_read_from_the_planning_contract_where_an_item_is_validated(
    monkeypatch,
):
    monkeypatch.setattr(planning, "MOST_JOURNEYS", 6)
    booking.TripItem.model_validate(_flights_item(6))
    with pytest.raises(ValidationError) as refused:
        booking.TripItem.model_validate(_flights_item(7))
    assert [error["ctx"] for error in refused.value.errors()] == [
        {"item": 2, "journeys": 7, "most": 6}
    ]


@pytest.mark.parametrize("cls", [TripRequested, TripChangeRequested])
def test_the_schema_of_a_request_states_no_most_journeys(cls):
    """The limit is checked, never described: no schema handed to a model changes."""
    assert "maxItems" not in json.dumps(cls.model_json_schema())
