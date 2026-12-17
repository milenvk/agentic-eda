"""The three trip tools, each called by the scripted model in a turn of the running Front Desk
(design 06, Conversational Tools 6 to 8, No lost update):

- `request_trip` numbers the parties and the items from 1, the flights first, and stages one
  `booking.TripRequested` under a conversation id generated from the turn; a contract error,
  or a name of no party, is returned to the model with nothing staged;
- `change_trip` composes the whole new requirements from one read of the trip, as literal
  edits in a fixed order, a new party or item taking the next number never used; a change
  naming an absent item or party stages nothing; two calls for one trip in one turn are one
  request;
- `take_suggestion` stages the suggestion's whole requirements, its withdrawn ids, the
  revision answered by its proposal or question, and its label as the reason;
- the customer's words about wishes are passed as said, the new words alone on a change, and
  never the wishes in force; the party writing is numbered by Python;
- a turn stages at most one change request a trip, and a call not sent says what was not sent;
- a call stating no change, a move of no day, and a party named twice on one entry stage
  nothing and say what is wrong.

The budgets stated by a call are tested in `test_trip_budgets.py`.
"""

import itertools
import json
import re
import typing
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from pathlib import Path

import pytest
import scripted
from agentic_eda.publishing import derived_id
from conftest import ANNA, DAVID, SOURCE
from facts import (
    REFERENCE,
    TRIP_ID,
    d,
    everything,
    items,
    moved,
    requirements,
    suggestion,
    wish,
)
from front_desk import agent, history
from front_desk.customer import SEEDED
from pydantic import ValidationError
from scripted import call
from travel_agency.events.booking import (
    Child,
    Participation,
    Party,
    TripChangeRequested,
    TripItem,
    TripRequested,
    TripRequirements,
)
from travel_agency.events.planning import FlightsWanted, OriginDestination, StayWanted
from travel_agency.reference import trip_reference
from trips_read import budget, limit, proposal, trip_read

SAID = "Please see to my trips."
RECEIVED = "customer.ChatCustomerReceived"
REQUESTED = "booking.TripRequested"
CHANGE = "booking.TripChangeRequested"
OTHER = 4818  # another trip of Anna's
LEA = 3  # the number of a party added to the trip of `facts`


def answer_of(message: dict):
    try:
        return json.loads(message["content"])
    except json.JSONDecodeError:
        return message["content"]


async def a_turn(talking, *responses: list, said: str = SAID, id: str = "chat-1") -> list:
    """One message of Anna's: the scripted model answers with the calls of each response in
    turn, each response one model answer, then with text. Returns every tool's answer of the
    turn, in order, as the model read it."""
    rules = [scripted.answers(*responses[0], last_contains=[said])]
    rules += [scripted.answers(*calls) for calls in responses[1:]]
    scripted.script(*rules, scripted.says("Done."))
    await talking.say(ANNA, said, id)
    await talking.settled()
    assert talking.broker.failed == [] and talking.broker.poisoned == []
    records = scripted.requests()
    assert len(records) == len(responses) + 1
    return [answer_of(m) for m in records[-1]["messages"] if m.get("role") == "tool"]


def staged(talking, event_type: str) -> list[dict]:
    return [event.data for event in talking.broker.of_type(event_type)]


def received(talking) -> str:
    (event,) = talking.broker.of_type(RECEIVED)
    return event.id


def stated_of(data: dict) -> TripRequirements:
    """The requirements of a staged request, as the contract reads them."""
    if "requirements" in data:
        return TripRequirements.model_validate(data["requirements"])
    return TripRequirements.model_validate(
        {key: data[key] for key in ("parties", "items", "budgets")}
    )


# --- the arguments of the calls, as a model writes them


def party(name: str, adults: int = 1, children=(), joins=None, infants_held=None) -> dict:
    stated = {"name": name, "adults": adults, "children": list(children)}
    if infants_held is not None:
        stated["infants_held"] = infants_held
    if joins is not None:
        stated["items"] = list(joins)
    return stated


def journey(origin: str, destination: str, day: int) -> dict:
    return {"origin": origin, "destination": destination, "departure_date": d(day).isoformat()}


def flights(*names: str, journeys=None) -> dict:
    journeys = journeys or [journey("NYC", "LIS", 10), journey("LIS", "NYC", 17)]
    return {"parties": list(names), "journeys": journeys}


def stay(*names: str, city="LIS", check_in=10, check_out=14, rooms=None) -> dict:
    stated = {
        "parties": list(names),
        "city": city,
        "check_in": d(check_in).isoformat(),
        "check_out": d(check_out).isoformat(),
    }
    if rooms is not None:
        stated["rooms"] = rooms
    return stated


def change(trip: str = REFERENCE, reason: str = "As the customer asked.", **lists) -> dict:
    return call("change_trip", trip=trip, reason=reason, **lists)


# --- the requirements expected, built from the contract's classes


def both(*numbers: int) -> list[Participation]:
    return [Participation(party=n) for n in numbers or (ANNA, DAVID)]


def stay_item(number: int, check_in: int, check_out: int, parties, **wanted) -> TripItem:
    return TripItem(
        item=number,
        wanted=StayWanted(
            kind="stay", city="LIS", check_in=d(check_in), check_out=d(check_out), **wanted
        ),
        parties=parties,
    )


def flights_item(number: int, parties, out: int = 10, back: int = 17, **journey) -> TripItem:
    journeys = [
        OriginDestination(origin="NYC", destination="LIS", departure_date=d(out), **journey),
        OriginDestination(origin="LIS", destination="NYC", departure_date=d(back), **journey),
    ]
    return TripItem(
        item=number, wanted=FlightsWanted(kind="flights", journeys=journeys), parties=parties
    )


def with_items(stated: TripRequirements, *replaced: TripItem, parties=None) -> TripRequirements:
    """The requirements with the items given put in place of those of their numbers, or added."""
    by_number = {item.item: item for item in stated.items}
    by_number.update({item.item: item for item in replaced})
    update = {"items": list(by_number.values())}
    if parties is not None:
        update["parties"] = parties
    return stated.model_copy(update=update)


ANNA_PARTY = Party(party=ANNA, name="Anna", adults=1, children=[])
DAVID_PARTY = Party(party=DAVID, name="David", adults=1, children=[])


# --- request_trip


async def test_request_trip_numbers_parties_and_items_from_1_the_flights_first(talking):
    """The stays are written before the flights in the call: the flights are numbered first."""
    opened = call(
        "request_trip",
        parties=[party("Anna", adults=2, children=[7]), party("David")],
        stays=[stay("Anna", "David"), stay("Anna", check_in=14, check_out=17, rooms=2)],
        flights=[
            flights("Anna", "David"),
            flights("David", journeys=[journey("LIS", "OPO", 12)]),
        ],
    )

    (answer,) = await a_turn(talking, [opened])

    (request,) = staged(talking, REQUESTED)
    one_way = TripItem(
        item=2,
        wanted=FlightsWanted(
            kind="flights",
            journeys=[OriginDestination(origin="LIS", destination="OPO", departure_date=d(12))],
        ),
        parties=both(DAVID),
    )
    assert stated_of(request) == TripRequirements(
        parties=[
            Party(party=1, name="Anna", adults=2, children=[Child(age=7, own_seat=True)]),
            Party(party=2, name="David", adults=1, children=[]),
        ],
        items=[
            flights_item(1, both()),
            one_way,
            stay_item(3, 10, 14, both()),
            stay_item(4, 14, 17, both(ANNA), rooms=2),
        ],
        budgets=[],
    )
    assert request["customer_id"] == ANNA
    assert request["conversation_id"] == derived_id(SOURCE, received(talking), "conversation", 0)
    assert request["preferences"] == ""
    assert request.get("written_by") is None
    assert answer["staged"] == "new"


async def test_a_contract_error_returns_to_the_model_with_nothing_staged(talking):
    """Scenario 7: a party of no adult."""
    opened = call("request_trip", parties=[party("Anna", adults=0)], stays=[stay("Anna")])

    (answer,) = await a_turn(talking, [opened])

    assert "contract" in answer["error"] and "parties.0.adults" in answer["error"]
    assert "nothing was passed on" in answer["error"]
    assert staged(talking, REQUESTED) == []
    (sent,) = talking.broker.of_type("customer.ChatFrontDeskSent")
    assert sent.data["text"] == "Done."


async def test_an_item_naming_no_party_of_the_call_stages_nothing_and_says_so(talking):
    opened = call("request_trip", parties=[party("Anna")], stays=[stay("Anna", "Zoe")])

    (answer,) = await a_turn(talking, [opened])

    assert "Zoe" in answer["error"]
    assert staged(talking, REQUESTED) == []


async def test_two_parties_of_one_name_stage_nothing_and_say_so(talking):
    opened = call("request_trip", parties=[party("Anna"), party(" anna ")], stays=[stay("Anna")])

    (answer,) = await a_turn(talking, [opened])

    assert "anna" in answer["error"].lower() and "one name" in answer["error"]
    assert staged(talking, REQUESTED) == []


async def test_a_held_infant_is_a_child_of_age_0_with_no_seat_of_its_own(talking):
    """Each infant held on a lap, beside the seated children stated by their ages. Accepted by
    the Booking agent's checks."""
    opened = call(
        "request_trip",
        parties=[party("Anna", adults=2, children=[7, 0], infants_held=1)],
        stays=[stay("Anna")],
    )

    await a_turn(talking, [opened])

    (request,) = staged(talking, REQUESTED)
    (anna,) = stated_of(request).parties
    assert anna.children == [
        Child(age=7, own_seat=True),
        Child(age=0, own_seat=True),
        Child(age=0, own_seat=False),
    ]


async def test_more_held_infants_than_adults_return_the_contract_error(talking):
    opened = call("request_trip", parties=[party("Anna", infants_held=2)], stays=[stay("Anna")])

    (answer,) = await a_turn(talking, [opened])

    assert "contract" in answer["error"] and "parties.0" in answer["error"]
    assert "infant" in answer["error"]
    assert staged(talking, REQUESTED) == []


CODE = "String should match pattern '^[A-Z]{3}$'"


@pytest.mark.parametrize(
    "entries, place",
    [
        ({"stays": [stay("Anna", city="Lisbon")]}, "items.0.wanted.stay.city"),
        (
            {"flights": [flights("Anna", journeys=[journey("New York", "LIS", 10)])]},
            "items.0.wanted.flights.journeys.0.origin",
        ),
        (
            {
                "stays": [stay("Anna")],
                "budgets": [
                    {
                        "target": "everything",
                        "currency": "dollars",
                        "at_most": {"amount": "900", "firm": False},
                    }
                ],
            },
            "budgets.0.at_most.amount.currency",
        ),
    ],
    ids=["a city by its name", "an airport by its name", "a currency in words"],
)
async def test_a_wrong_code_fails_when_the_request_is_composed_and_returns_the_contract_error(
    talking, entries, place
):
    """The contract holds each code to its pattern, so a value written by the model in another
    form is refused where its tool composes the request: the tool answers with the contract's
    error in its usual words, naming the place, and stages nothing."""
    opened = call("request_trip", parties=[party("Anna")], **entries)

    (answer,) = await a_turn(talking, [opened])

    assert answer == {
        "cause": "contract_error",
        "error": "The request breaks the booking contract, so nothing was passed on: "
        f"{place}: {CODE}.",
    }
    assert staged(talking, REQUESTED) == []


async def test_a_change_adding_a_stay_in_a_city_by_its_name_returns_the_contract_error(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, trip_read())

    (answer,) = await a_turn(talking, [change(add_stays=[stay("Anna", city="Lisbon")])])

    assert answer["error"].startswith(
        "The request breaks the booking contract, so nothing was passed on: items."
    )
    assert answer["error"].endswith(f".wanted.stay.city: {CODE}.")
    assert staged(talking, CHANGE) == []


async def test_a_count_of_held_infants_below_0_stages_nothing(talking):
    opened = call("request_trip", parties=[party("Anna", infants_held=-1)], stays=[stay("Anna")])

    (answer,) = await a_turn(talking, [opened])

    assert "infants_held" in answer["error"] and "Anna" in answer["error"]
    assert staged(talking, REQUESTED) == []


async def test_a_party_added_with_a_held_infant(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())

    await a_turn(talking, [change(add_parties=[party("Lea", infants_held=1, joins=[2])])])

    (request,) = staged(talking, CHANGE)
    (lea,) = [p for p in stated_of(request).parties if p.name == "Lea"]
    assert lea.children == [Child(age=0, own_seat=False)]


@pytest.mark.parametrize(
    "tool,entry", [("request_trip", "PartyStated"), ("change_trip", "PartyAdded")]
)
def test_held_infants_are_a_plain_count(tool, entry):
    held = schemas()[tool]["$defs"][entry]["properties"]["infants_held"]
    assert (held["type"], held["default"]) == ("integer", 0)


async def test_one_message_opening_three_trips_stages_three_requests_and_conversations(talking):
    """Scenario 2: three trips opened by one message, each with a conversation id of its own."""
    cities = ("LIS", "OPO", "MAD")
    opened = [
        call("request_trip", parties=[party("Anna")], stays=[stay("Anna", city=city)])
        for city in cities
    ]

    answers = await a_turn(talking, opened)

    requests = staged(talking, REQUESTED)
    anchor = received(talking)
    assert [r["conversation_id"] for r in requests] == [
        derived_id(SOURCE, anchor, "conversation", n) for n in (0, 1, 2)
    ]
    assert [r["items"][0]["wanted"]["city"] for r in requests] == list(cities)
    assert all(answer["staged"] == "new" for answer in answers)


async def test_a_redelivered_message_sends_its_trip_request_once(talking):
    """The `ChatCustomerReceived` of a message delivered again."""
    opened = call("request_trip", parties=[party("Anna")], stays=[stay("Anna")])
    await a_turn(talking, [opened])
    (event,) = talking.broker.of_type(RECEIVED)
    attributes = event.model_dump(exclude={"id", "type", "source", "data"}, exclude_none=True)
    await talking.broker.publish(
        event.type,
        event.source,
        event.data,
        id=event.id,
        attributes={k: str(v) for k, v in attributes.items()},
    )
    await talking.settled()

    assert len(staged(talking, REQUESTED)) == 1
    assert len(scripted.requests()) == 2


# --- the wishes of a new trip and the party writing


@pytest.mark.parametrize(
    "said,sent",
    [
        (
            "  A quiet room, and no flight before nine.\n",
            "A quiet room, and no flight before nine.",
        ),
        (None, ""),
        ("   ", ""),
    ],
)
async def test_request_trip_passes_the_words_about_wishes_as_given(talking, said, sent):
    """The words as given, the spaces at their ends cut; empty where left out or blank."""
    arguments = {"parties": [party("Anna")], "stays": [stay("Anna")]}
    if said is not None:
        arguments["wishes"] = said

    await a_turn(talking, [call("request_trip", **arguments)])

    (request,) = staged(talking, REQUESTED)
    assert request["preferences"] == sent


@pytest.mark.parametrize(
    "writer,number",
    [("David", DAVID), ("  david ", DAVID), ("Anna", ANNA), (None, None)],
)
async def test_request_trip_numbers_the_party_writing_as_python_numbered_it(
    talking, writer, number
):
    """A party of the call's `parties`, named in another case or with spaces around."""
    arguments = {"parties": [party("Anna"), party("David")], "stays": [stay("Anna", "David")]}
    if writer is not None:
        arguments["written_by"] = writer

    await a_turn(talking, [call("request_trip", **arguments)])

    (request,) = staged(talking, REQUESTED)
    assert request.get("written_by") == number


async def test_request_trip_naming_no_party_as_writing_stages_nothing(talking):
    opened = call("request_trip", parties=[party("Anna")], stays=[stay("Anna")], written_by="Zoe")

    (answer,) = await a_turn(talking, [opened])

    assert "Zoe" in answer["error"] and "written_by" in answer["error"]
    assert staged(talking, REQUESTED) == []


# --- a window on a journey, stated on a new trip and on flights added


def windowed(origin: str, destination: str, day: int, **window: int) -> dict:
    """A journey as the model states it, with how many days earlier or later it may depart."""
    return {**journey(origin, destination, day), **window}


async def test_a_window_stated_at_opening_reaches_the_trip_request(talking):
    """Walk 5, step 1: a journey that may depart a day earlier or later states those days, each
    side on its own; a side of no day holds no window, as a journey stating none."""
    out = windowed("NYC", "LIS", 10, days_before=1, days_after=1)
    back = windowed("LIS", "NYC", 17, days_before=0, days_after=2)
    opened = call(
        "request_trip",
        parties=[party("Anna")],
        flights=[flights("Anna", journeys=[out, back])],
        stays=[stay("Anna")],
    )

    (answer,) = await a_turn(talking, [opened])

    (request,) = staged(talking, REQUESTED)
    flown = stated_of(request).items[0].wanted
    assert [(j.days_before, j.days_after) for j in flown.journeys] == [(1, 1), (None, 2)]
    assert answer["staged"] == "new"


async def test_an_added_flights_items_window_reaches_the_change_request(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())
    added = flights("Anna", journeys=[windowed("LIS", "MAD", 14, days_before=2)])

    await a_turn(talking, [change(add_flights=[added])])

    (request,) = staged(talking, CHANGE)
    journeys = [
        OriginDestination(origin="LIS", destination="MAD", departure_date=d(14), days_before=2)
    ]
    assert stated_of(request) == with_items(
        requirements(),
        TripItem(
            item=4, wanted=FlightsWanted(kind="flights", journeys=journeys), parties=both(ANNA)
        ),
    )


async def test_the_front_desk_checks_no_largest_window(talking):
    """The largest window is the Booking agent's rule, answered with the reason."""
    out = windowed("NYC", "LIS", 10, days_before=4, days_after=5)
    opened = call(
        "request_trip", parties=[party("Anna")], flights=[flights("Anna", journeys=[out])]
    )

    await a_turn(talking, [opened])

    (request,) = staged(talking, REQUESTED)
    (flown,) = stated_of(request).items[0].wanted.journeys
    assert (flown.days_before, flown.days_after) == (4, 5)


@pytest.mark.parametrize("side", ["days_before", "days_after"])
@pytest.mark.parametrize("tool", ["request_trip", "change_trip"])
async def test_a_window_below_0_stages_nothing_and_says_so(talking, trips, tool, side):
    trips.add(ANNA, TRIP_ID, trip_read())
    stated = flights("Anna", journeys=[windowed("LIS", "MAD", 14, **{side: -1})])
    if tool == "request_trip":
        called = call("request_trip", parties=[party("Anna")], flights=[stated])
    else:
        called = change(add_flights=[stated])

    (answer,) = await a_turn(talking, [called])

    refused = answer["error"]
    assert side in refused and "LIS to MAD" in refused and "0 for none" in refused
    assert "contract" not in refused
    assert staged(talking, REQUESTED) == [] and staged(talking, CHANGE) == []


@pytest.mark.parametrize("tool", ["request_trip", "change_trip"])
def test_a_journeys_window_is_two_plain_counts_of_days(tool):
    stated = schemas()[tool]["$defs"]["Journey"]["properties"]
    for side, way in (("days_before", "earlier"), ("days_after", "later")):
        assert (stated[side]["type"], stated[side]["default"]) == ("integer", 0)
        assert way in stated[side]["description"] and "0 for none" in stated[side]["description"]


# --- change_trip: the deltas


SHAPE_DELTAS = [
    (
        {"remove_parties": ["David"]},
        TripRequirements(
            parties=[ANNA_PARTY],
            items=[
                flights_item(1, both(ANNA)),
                stay_item(2, 10, 14, both(ANNA)),
                stay_item(3, 14, 17, both(ANNA)),
            ],
            budgets=[],
        ),
    ),
    (
        {"remove_items": [2]},
        with_items(requirements()).model_copy(
            update={"items": [flights_item(1, both()), stay_item(3, 14, 17, both())]}
        ),
    ),
    (
        {"add_parties": [party("Lea", adults=2, children=[4], joins=[1, 3])]},
        with_items(
            requirements(),
            flights_item(1, both(ANNA, DAVID, LEA)),
            stay_item(3, 14, 17, both(ANNA, DAVID, LEA)),
            parties=[
                ANNA_PARTY,
                DAVID_PARTY,
                Party(party=LEA, name="Lea", adults=2, children=[Child(age=4, own_seat=True)]),
            ],
        ),
    ),
    (
        {"add_stays": [stay("David", city="LIS", check_in=17, check_out=19)]},
        with_items(requirements(), stay_item(4, 17, 19, both(DAVID))),
    ),
    (
        {"add_flights": [flights("Anna", journeys=[journey("LIS", "MAD", 14)])]},
        with_items(
            requirements(),
            TripItem(
                item=4,
                wanted=FlightsWanted(
                    kind="flights",
                    journeys=[
                        OriginDestination(origin="LIS", destination="MAD", departure_date=d(14))
                    ],
                ),
                parties=both(ANNA),
            ),
        ),
    ),
]


@pytest.mark.parametrize("lists,expected", SHAPE_DELTAS)
async def test_each_shape_delta_reaches_a_change_request_with_the_right_requirements(
    talking, trips, lists, expected
):
    """A party removed, an item removed, a party added, and an item added of each
    kind."""
    trips.add(ANNA, TRIP_ID, trip_read(revision=3))

    (answer,) = await a_turn(talking, [change(**lists)])

    (request,) = staged(talking, CHANGE)
    assert stated_of(request) == expected
    assert (request["trip_id"], request["customer_id"]) == (TRIP_ID, ANNA)
    assert request["requirements_revision"] == 3
    assert request["reason"] == "As the customer asked."
    assert answer["staged"] == "new"


OTHER_DELTAS = [
    (
        {"move_items": [{"item": 2, "days": 1}]},
        with_items(requirements(), stay_item(2, 11, 15, both())),
    ),
    (
        {"move_items": [{"item": 1, "days": -2}]},
        with_items(requirements(), flights_item(1, both(), out=8, back=15)),
    ),
    (
        {"widen_dates": [{"item": 1, "days": 2}]},
        with_items(requirements(), flights_item(1, both(), days_before=2, days_after=2)),
    ),
    (
        {"set_rooms": [{"item": 3, "rooms": 2}]},
        with_items(requirements(), stay_item(3, 14, 17, both(), rooms=2)),
    ),
    ({"wishes": "Somewhere near the river."}, requirements()),
]


@pytest.mark.parametrize("lists,expected", OTHER_DELTAS)
async def test_a_move_a_window_rooms_and_new_words_each_change_the_item_alone_in_place(
    talking, trips, lists, expected
):
    """A move is that item alone, and a move, a window and rooms each leave the item its
    number; new words change no requirement."""
    trips.add(ANNA, TRIP_ID, trip_read())

    await a_turn(talking, [change(**lists)])

    (request,) = staged(talking, CHANGE)
    assert stated_of(request) == expected
    assert request["preferences"] == lists.get("wishes", "")


async def test_a_participation_with_dates_of_its_own_moves_with_its_item(talking, trips):
    """Both of a participation's own dates move with its item."""
    stated = with_items(
        requirements(),
        stay_item(
            2,
            10,
            14,
            [
                Participation(party=ANNA, to_date=d(13)),
                Participation(party=DAVID, from_date=d(12)),
            ],
        ),
    )
    trips.add(ANNA, TRIP_ID, trip_read(stated=stated))

    await a_turn(talking, [change(move_items=[{"item": 2, "days": 1}])])

    (request,) = staged(talking, CHANGE)
    (item,) = [item for item in stated_of(request).items if item.item == 2]
    assert item.parties == [
        Participation(party=ANNA, to_date=d(14)),
        Participation(party=DAVID, from_date=d(13)),
    ]


def apart() -> TripRequirements:
    """The trip of `facts` with stay 3 ending on the 16th: its check-in and its check-out fall
    on no journey of the flights (out on the 10th, home on the 17th), so it is linked to none."""
    return with_items(requirements(), stay_item(3, 14, 16, both()))


async def test_widening_a_stay_touching_no_flights_writes_its_window(talking, trips):
    """Accepted by the Booking agent's checks: a stay linked to no journey states a window of
    its own at both ends."""
    trips.add(ANNA, TRIP_ID, trip_read(stated=apart()))

    await a_turn(talking, [change(widen_dates=[{"item": 3, "days": 1}])])

    (request,) = staged(talking, CHANGE)
    window = {
        "earliest_check_in": d(13),
        "latest_check_in": d(15),
        "earliest_check_out": d(15),
        "latest_check_out": d(17),
    }
    assert stated_of(request) == with_items(apart(), stay_item(3, 14, 16, both(), **window))


async def test_a_window_in_force_on_a_stay_is_widened_from_its_bounds(talking, trips):
    """One bound in force, a day before the check-in: it moves out from itself, and the other
    bounds from the days asked for."""
    held = with_items(apart(), stay_item(3, 14, 16, both(), earliest_check_in=d(13)))
    trips.add(ANNA, TRIP_ID, trip_read(stated=held))

    await a_turn(talking, [change(widen_dates=[{"item": 3, "days": 1}])])

    (request,) = staged(talking, CHANGE)
    (item,) = [item for item in stated_of(request).items if item.item == 3]
    bounds = ("earliest_check_in", "latest_check_in", "earliest_check_out", "latest_check_out")
    assert [getattr(item.wanted, name) for name in bounds] == [d(12), d(15), d(15), d(17)]


async def test_a_stay_linked_to_the_flights_is_widened_through_its_flights(talking, trips):
    """Stay 2 checks in on the day of the flight out: its days at that end come from the
    flights, so the flights item is widened, each journey from the days in force, and no stay
    states a window. Accepted by the Booking agent's checks."""
    journeys = {"days_before": 1, "days_after": 0}
    held = with_items(requirements(), flights_item(1, both(), **journeys))
    trips.add(ANNA, TRIP_ID, trip_read(stated=held))

    await a_turn(talking, [change(widen_dates=[{"item": 1, "days": 2}])])

    (request,) = staged(talking, CHANGE)
    expected = with_items(requirements(), flights_item(1, both(), days_before=3, days_after=2))
    assert stated_of(request) == expected


async def test_a_move_of_a_stay_moves_its_window_with_it(talking, trips):
    window = {
        "earliest_check_in": d(13),
        "latest_check_in": d(15),
        "earliest_check_out": d(15),
        "latest_check_out": d(17),
    }
    trips.add(
        ANNA, TRIP_ID, trip_read(stated=with_items(apart(), stay_item(3, 14, 16, both(), **window)))
    )

    await a_turn(talking, [change(move_items=[{"item": 3, "days": 1}])])

    (request,) = staged(talking, CHANGE)
    (item,) = [item for item in stated_of(request).items if item.item == 3]
    later = {name: day + timedelta(days=1) for name, day in window.items()}
    assert item.wanted == StayWanted(
        kind="stay", city="LIS", check_in=d(15), check_out=d(17), **later
    )


def test_the_window_tells_the_model_that_a_linked_stay_is_widened_through_its_flights():
    """The description of a window and of `change_trip`. Such a stay is never named in
    `widen_dates`, and its other end keeps its dates."""
    linked = (
        "A stay whose check-in or check-out falls on a journey of the trip's flights is widened "
        "only through the flights"
    )
    schema = schemas()["change_trip"]
    for text in (
        schema["properties"]["widen_dates"]["description"],
        schema["$defs"]["DatesWidened"]["description"],
    ):
        said = re.sub(r"\s+", " ", text)
        assert linked in said and "never" in said and "Its other end keeps its dates." in said
        assert re.search(r"\bthere\b", said) is None


@pytest.mark.parametrize(
    "lists,named",
    [
        ({"widen_dates": [{"item": 2, "days": 0}]}, "days"),
        ({"set_rooms": [{"item": 1, "rooms": 2}]}, "item 1"),
    ],
)
async def test_a_window_of_no_day_and_rooms_on_flights_stage_nothing(talking, trips, lists, named):
    trips.add(ANNA, TRIP_ID, trip_read())

    (answer,) = await a_turn(talking, [change(**lists)])

    assert named in answer["error"]
    assert staged(talking, CHANGE) == []


@pytest.mark.parametrize("rooms", [0, -1])
async def test_rooms_below_one_return_the_contract_error_with_nothing_staged(talking, trips, rooms):
    """An item edited in place is validated with the whole requirements, so the turn is answered
    and nothing fails at publishing."""
    trips.add(ANNA, TRIP_ID, trip_read())

    (answer,) = await a_turn(talking, [change(set_rooms=[{"item": 2, "rooms": rooms}])])

    assert "contract" in answer["error"] and "rooms" in answer["error"]
    assert "nothing was passed on" in answer["error"]
    assert staged(talking, CHANGE) == []
    (sent,) = talking.broker.of_type("customer.ChatFrontDeskSent")
    assert sent.data["text"] == "Done."


@pytest.mark.parametrize(
    "lists",
    [{}, {"written_by": "Anna"}, {"wishes": "   "}],
)
async def test_a_call_stating_no_change_stages_nothing_and_says_so(talking, trips, lists):
    """A change accepted on an approved trip reopens it, so a call stating no change is refused,
    a party writing alone among them."""
    trips.add(ANNA, TRIP_ID, trip_read(status="approved"))

    (answer,) = await a_turn(talking, [change(**lists)])

    assert "no change" in answer["error"]
    assert staged(talking, CHANGE) == []
    assert [c for c in trips.calls if c[0] == "get_trip"] == []


async def test_a_move_of_no_day_stages_nothing_and_says_so(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())

    (answer,) = await a_turn(talking, [change(move_items=[{"item": 2, "days": 0}])])

    assert "item 2" in answer["error"] and "0" in answer["error"]
    assert staged(talking, CHANGE) == []


@pytest.mark.parametrize(
    "tool,named",
    [
        (change(add_stays=[stay("Anna", " anna", check_in=17, check_out=19)]), "anna"),
        (change(add_flights=[flights("David", "DAVID")]), "DAVID"),
        (change(add_parties=[party("Lea", joins=[2, 2])]), "2"),
        (
            call("request_trip", parties=[party("Anna")], stays=[stay("Anna", "Anna")]),
            "Anna",
        ),
    ],
)
async def test_a_party_named_twice_on_one_entry_stages_nothing_and_says_so(
    talking, trips, tool, named
):
    """The Booking agent refuses an item naming a party twice."""
    trips.add(ANNA, TRIP_ID, trip_read())

    (answer,) = await a_turn(talking, [tool])

    assert named in answer["error"] and "twice" in answer["error"]
    assert staged(talking, CHANGE) == [] and staged(talking, REQUESTED) == []


@pytest.mark.parametrize(
    "lists",
    [
        {"move_items": [{"item": 2, "days": 1}, {"item": 2, "days": 1}]},
        {"widen_dates": [{"item": 2, "days": 1}, {"item": 2, "days": 2}]},
        {"set_rooms": [{"item": 2, "rooms": 2}, {"item": 2, "rooms": 2}]},
    ],
)
async def test_an_item_named_twice_in_one_list_stages_nothing_and_says_so(talking, trips, lists):
    """Two moves of one item would move it twice."""
    trips.add(ANNA, TRIP_ID, trip_read())

    (answer,) = await a_turn(talking, [change(**lists)])

    (name,) = lists
    assert name in answer["error"] and "item 2 twice" in answer["error"]
    assert staged(talking, CHANGE) == []


async def test_one_item_moved_and_widened_in_one_call_is_named_once_in_each_list(talking, trips):
    """An item named once in each of two lists is no item named twice."""
    trips.add(ANNA, TRIP_ID, trip_read(stated=apart()))

    await a_turn(
        talking,
        [change(move_items=[{"item": 3, "days": -1}], widen_dates=[{"item": 3, "days": 1}])],
    )

    (request,) = staged(talking, CHANGE)
    (item,) = [item for item in stated_of(request).items if item.item == 3]
    assert (item.wanted.check_in, item.wanted.earliest_check_in) == (d(13), d(12))


# --- change_trip: the numbers and the fixed order


async def test_an_item_added_takes_the_next_number_never_used_and_after_it_left_the_next(
    talking, trips
):
    """On an approved trip whose item 4 left in an earlier change: the next number
    never used is read from `TripsView`, not counted from the items in force."""
    trips.add(ANNA, TRIP_ID, trip_read(status="approved", next_item=5))

    (answer,) = await a_turn(talking, [change(add_stays=[stay("Anna", check_in=17, check_out=19)])])

    (first,) = staged(talking, CHANGE)
    assert [item["item"] for item in first["requirements"]["items"]] == [1, 2, 3, 5]
    assert answer["content"]["reopens_approved_trip"] is True

    # Booking puts it in force; then the customer removes item 5, and adds a stay again.
    held = stated_of(first)
    trips.add(ANNA, TRIP_ID, trip_read(stated=held, revision=2, next_item=6))
    await a_turn(talking, [change(remove_items=[5])], said="Not that stay.", id="chat-2")
    second = staged(talking, CHANGE)[-1]
    assert [item["item"] for item in second["requirements"]["items"]] == [1, 2, 3]

    trips.add(ANNA, TRIP_ID, trip_read(stated=stated_of(second), revision=3, next_item=6))
    await a_turn(
        talking,
        [change(add_stays=[stay("Anna", check_in=17, check_out=20)])],
        said="Another stay after all.",
        id="chat-3",
    )
    third = staged(talking, CHANGE)[-1]
    assert [item["item"] for item in third["requirements"]["items"]] == [1, 2, 3, 6]
    assert third["requirements_revision"] == 3


async def test_an_item_removed_is_named_in_the_tools_result(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())

    (answer,) = await a_turn(talking, [change(remove_items=[2])])

    (left,) = answer["content"]["items_leaving"]
    assert (left["item"], left["kind"], left["city"]) == (2, "stay", "LIS")


async def test_a_party_added_takes_the_next_party_number_never_used(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read(next_party=7))

    await a_turn(talking, [change(add_parties=[party("Lea", joins=[2])])])

    (request,) = staged(talking, CHANGE)
    assert [p["party"] for p in request["requirements"]["parties"]] == [ANNA, DAVID, 7]
    (item,) = [item for item in stated_of(request).items if item.item == 2]
    assert item.parties == both(ANNA, DAVID, 7)


async def test_a_removal_and_an_addition_in_one_call_apply_in_the_fixed_order(talking, trips):
    """The removal first, then the parties added, then the items added: the new party joins an
    item in force, and the new stay names it and takes the next number never used."""
    trips.add(ANNA, TRIP_ID, trip_read())
    lists = {
        "remove_items": [2],
        "add_parties": [party("Lea", joins=[3])],
        "add_stays": [stay("Lea", "Anna", check_in=17, check_out=19)],
    }

    await a_turn(talking, [change(**lists)])

    (request,) = staged(talking, CHANGE)
    stated = stated_of(request)
    assert [item.item for item in stated.items] == [1, 3, 4]
    assert stated.items[1].parties == both(ANNA, DAVID, LEA)
    assert stated.items[2].parties == both(LEA, ANNA)


def david_alone_on_item_3() -> TripRequirements:
    return with_items(requirements(), stay_item(3, 14, 17, both(DAVID)))


async def test_a_party_replaced_on_its_only_item_in_one_call_stages_nothing_and_says_why(
    talking, trips
):
    """Item 3 leaves with David before Lea joins it."""
    trips.add(ANNA, TRIP_ID, trip_read(stated=david_alone_on_item_3()))
    lists = {"remove_parties": ["David"], "add_parties": [party("Lea", joins=[3])]}

    (answer,) = await a_turn(talking, [change(**lists)])

    assert "item 3" in answer["error"].lower() and "absent" in answer["error"]
    assert staged(talking, CHANGE) == []


async def test_a_party_added_in_one_call_and_the_other_removed_in_a_second_works(talking, trips):
    """The way given by the description: the second call starts from the first."""
    trips.add(ANNA, TRIP_ID, trip_read(stated=david_alone_on_item_3()))

    answers = await a_turn(
        talking,
        [change(add_parties=[party("Lea", joins=[3])])],
        [change(remove_parties=["David"])],
    )

    assert [answer["staged"] for answer in answers] == ["new", "joined"]
    (request,) = staged(talking, CHANGE)
    stated = stated_of(request)
    assert [p.name for p in stated.parties] == ["Anna", "Lea"]
    assert [(item.item, item.parties) for item in stated.items] == [
        (1, both(ANNA)),
        (2, both(ANNA)),
        (3, both(LEA)),
    ]


ABSENT = [
    ({"remove_items": [9]}, "9"),
    ({"move_items": [{"item": 9, "days": 1}]}, "9"),
    ({"widen_dates": [{"item": 9, "days": 1}]}, "9"),
    ({"set_rooms": [{"item": 9, "rooms": 2}]}, "9"),
    ({"move_items": [{"item": 4, "days": 1}], "add_stays": [stay("Anna")]}, "4"),
    ({"remove_items": [2], "set_rooms": [{"item": 2, "rooms": 2}]}, "2"),
    ({"remove_parties": ["Zoe"]}, "Zoe"),
    ({"add_parties": [party("Lea", joins=[9])]}, "9"),
    ({"add_stays": [stay("Anna", "Zoe")]}, "Zoe"),
    ({"add_parties": [party("david", joins=[2])]}, "david"),
    ({"add_parties": [party("DAVID", joins=[2])]}, "DAVID"),
    (
        {"remove_parties": ["David"], "add_stays": [stay("David", check_in=17, check_out=19)]},
        "David",
    ),
]


@pytest.mark.parametrize("lists,named", ABSENT)
async def test_a_change_naming_an_absent_item_or_party_stages_nothing_and_says_what(
    talking, trips, lists, named
):
    """A number of no item read, the number due to an item added by the call, an item
    removed by the call, a name of no party, a party added under a name in force in any case,
    and an item added naming a party removed by the same call."""
    trips.add(ANNA, TRIP_ID, trip_read())

    (answer,) = await a_turn(talking, [change(**lists)])

    assert named in answer["error"]
    assert staged(talking, CHANGE) == []


async def test_a_change_of_a_trip_of_another_customer_stages_nothing(talking, trips):
    trips.add(DAVID, TRIP_ID, trip_read(customer_id=DAVID))

    (answer,) = await a_turn(talking, [change(set_rooms=[{"item": 2, "rooms": 2}])])

    assert answer == {
        "cause": "no_such_trip",
        "error": f"No trip of this customer has the reference {REFERENCE}.",
    }
    assert staged(talking, CHANGE) == []


async def test_the_request_holds_the_revision_read_and_both_come_from_one_read(
    talking, trips, monkeypatch
):
    """A `TripsView` answering a later revision at every read: the request holds the
    requirements and the revision of one read."""
    reads = iter(
        [
            trip_read(revision=2),
            trip_read(stated=david_alone_on_item_3(), revision=3),
        ]
    )
    calls = []

    async def get_trip(customer_id, trip_id, include_plans=False):
        calls.append(trip_id)
        return next(reads)

    monkeypatch.setattr(trips, "get_trip", get_trip)

    await a_turn(talking, [change(set_rooms=[{"item": 2, "rooms": 2}])])

    (request,) = staged(talking, CHANGE)
    assert calls == [TRIP_ID]
    assert request["requirements_revision"] == 2
    assert stated_of(request) == with_items(requirements(), stay_item(2, 10, 14, both(), rooms=2))


# --- one request a trip a turn (No lost update)


async def test_two_change_calls_of_one_turn_for_one_trip_stage_one_request(talking, trips):
    """Two calls in two responses: the second call starts from the first's
    requirements, its numbers and its words, and reads the trip no more."""
    trips.add(ANNA, TRIP_ID, trip_read(revision=2))

    await a_turn(
        talking,
        [
            change(
                move_items=[{"item": 2, "days": 1}],
                add_stays=[stay("Anna", check_in=17, check_out=19)],
                wishes="First words.",
            )
        ],
        [
            change(
                set_rooms=[{"item": 3, "rooms": 2}],
                add_stays=[stay("David", check_in=17, check_out=18)],
                wishes="Second words.",
            )
        ],
    )

    (request,) = staged(talking, CHANGE)
    assert stated_of(request) == with_items(
        requirements(),
        stay_item(2, 11, 15, both()),
        stay_item(3, 14, 17, both(), rooms=2),
        stay_item(4, 17, 19, both(ANNA)),
        stay_item(5, 17, 18, both(DAVID)),
    )
    assert request["requirements_revision"] == 2
    assert request["preferences"] == "First words.\nSecond words."
    assert [c for c in trips.calls if c[0] == "get_trip"] == [("get_trip", ANNA, TRIP_ID, False)]


async def test_the_second_call_of_a_turn_joins_its_reason_to_the_first(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())

    await a_turn(
        talking,
        [change(reason="The first stay a day later.", move_items=[{"item": 2, "days": 1}])],
        [change(reason="Two rooms in the second.", set_rooms=[{"item": 3, "rooms": 2}])],
    )

    (request,) = staged(talking, CHANGE)
    assert request["reason"] == "The first stay a day later.\nTwo rooms in the second."


async def test_a_second_call_adds_a_party_after_the_first_and_names_it_as_writing(talking, trips):
    """The second call starts from the first's next party number and its parties' names."""
    trips.add(ANNA, TRIP_ID, trip_read(next_party=5))

    await a_turn(
        talking,
        [change(add_parties=[party("Lea", joins=[2])])],
        [
            change(
                add_parties=[party("Mia", joins=[3])], wishes="Lea likes a view.", written_by="Lea"
            )
        ],
    )

    (request,) = staged(talking, CHANGE)
    stated = stated_of(request)
    assert [(p.party, p.name) for p in stated.parties] == [
        (ANNA, "Anna"),
        (DAVID, "David"),
        (5, "Lea"),
        (6, "Mia"),
    ]
    assert request["written_by"] == 5


async def test_a_second_call_on_an_approved_trip_says_that_the_choice_is_made_again(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read(status="approved"))

    answers = await a_turn(
        talking,
        [change(set_rooms=[{"item": 2, "rooms": 2}])],
        [change(set_rooms=[{"item": 3, "rooms": 2}])],
    )

    assert all(answer["content"]["reopens_approved_trip"] for answer in answers)


async def test_a_second_call_replaces_the_first_request_in_its_place(talking, trips):
    """The order of the turn's requests is the order of their first calls."""
    trips.add(ANNA, TRIP_ID, trip_read())
    trips.add(ANNA, OTHER, trip_read(trip_id=OTHER))

    await a_turn(
        talking,
        [change(set_rooms=[{"item": 2, "rooms": 2}])],
        [change(trip=trip_reference(OTHER), set_rooms=[{"item": 2, "rooms": 3}])],
        [change(set_rooms=[{"item": 3, "rooms": 2}])],
    )

    requests = staged(talking, CHANGE)
    assert [r["trip_id"] for r in requests] == [TRIP_ID, OTHER]
    (first,) = [stated_of(r) for r in requests if r["trip_id"] == TRIP_ID]
    assert first == with_items(
        requirements(), stay_item(2, 10, 14, both(), rooms=2), stay_item(3, 14, 17, both(), rooms=2)
    )


async def test_a_second_call_names_no_item_added_by_the_first(talking, trips):
    """An item added in the turn is not shown by `get_trip`, so a later call of the turn cannot
    name it by number."""
    trips.add(ANNA, TRIP_ID, trip_read())

    answers = await a_turn(
        talking,
        [change(add_stays=[stay("Anna", check_in=17, check_out=19)])],
        [change(set_rooms=[{"item": 4, "rooms": 2}])],
    )

    assert "No item 4" in answers[1]["error"]
    (request,) = staged(talking, CHANGE)
    assert stated_of(request) == with_items(requirements(), stay_item(4, 17, 19, both(ANNA)))


async def test_a_second_call_names_no_item_removed_by_the_first(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())

    answers = await a_turn(
        talking,
        [change(remove_items=[2])],
        [change(remove_items=[2])],
    )

    assert "item 2" in answers[1]["error"].lower() and "absent" in answers[1]["error"]
    (request,) = staged(talking, CHANGE)
    assert [item.item for item in stated_of(request).items] == [1, 3]


async def test_two_change_calls_of_one_response_for_one_trip_stage_one_request(talking, trips):
    """Two calls in one response: the calls run one after the other."""
    trips.add(ANNA, TRIP_ID, trip_read())

    await a_turn(
        talking,
        [
            change(move_items=[{"item": 2, "days": 1}]),
            change(set_rooms=[{"item": 2, "rooms": 3}]),
        ],
    )

    (request,) = staged(talking, CHANGE)
    assert stated_of(request) == with_items(requirements(), stay_item(2, 11, 15, both(), rooms=3))


async def test_two_changes_for_two_trips_in_one_message_stage_two_requests(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())
    trips.add(ANNA, OTHER, trip_read(trip_id=OTHER))

    await a_turn(
        talking,
        [
            change(set_rooms=[{"item": 2, "rooms": 2}]),
            change(trip=trip_reference(OTHER), remove_items=[3]),
        ],
    )

    requests = staged(talking, CHANGE)
    assert [r["trip_id"] for r in requests] == [TRIP_ID, OTHER]


async def test_a_second_call_naming_an_absent_item_leaves_the_first_request_as_staged(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, trip_read())

    answers = await a_turn(
        talking,
        [change(set_rooms=[{"item": 2, "rooms": 2}], wishes="Kept words.")],
        [change(remove_items=[9], wishes="Lost words.")],
    )

    assert "9" in answers[1]["error"]
    (request,) = staged(talking, CHANGE)
    assert request["preferences"] == "Kept words."
    assert stated_of(request) == with_items(requirements(), stay_item(2, 10, 14, both(), rooms=2))


# --- the wishes of a change, the party writing, and a party removed

IN_FORCE = [
    wish("w1", "a quiet room", by=[ANNA], items=[2]),
    wish("w2", "a view of the river", by=[ANNA, DAVID]),
    wish("w3", "a late check-out", by=[DAVID], items=[3]),
]


@pytest.mark.parametrize(
    "said,sent", [("  An early dinner each day. ", "An early dinner each day."), (None, "")]
)
async def test_change_trip_sends_the_new_words_alone_and_never_the_wishes_in_force(
    talking, trips, said, sent
):
    """A trip holding three wishes in force."""
    trips.add(ANNA, TRIP_ID, trip_read(wishes=IN_FORCE))
    lists = {"set_rooms": [{"item": 2, "rooms": 2}]}
    if said is not None:
        lists["wishes"] = said

    await a_turn(talking, [change(**lists)])

    (request,) = staged(talking, CHANGE)
    assert request["preferences"] == sent
    assert request["withdrawn_wishes"] == []
    for held in IN_FORCE:
        assert held.words not in json.dumps(request)


def lea_numbered_4() -> TripRequirements:
    """Anna (party 1) and Lea (party 4), on every item: parties 2 and 3 left in earlier changes."""
    lea = Party(party=4, name="Lea", adults=1, children=[])
    stated = requirements()
    parties = both(ANNA, 4)
    return stated.model_copy(
        update={
            "parties": [ANNA_PARTY, lea],
            "items": [item.model_copy(update={"parties": parties}) for item in stated.items],
        }
    )


@pytest.mark.parametrize(
    "lists,number",
    [
        ({"written_by": "Lea"}, 4),
        ({"written_by": "  lEA "}, 4),
        ({}, None),
        ({"add_parties": [party("Mia", joins=[2])], "written_by": "Mia"}, 5),
        ({"remove_parties": ["Lea"], "written_by": "Lea"}, 4),
    ],
)
async def test_change_trip_numbers_the_party_writing_against_the_trip_as_read(
    talking, trips, lists, number
):
    """A party of the trip by its number as `TripsView` returned it; a party added by the
    call by the number given to it; left out, null; a party removed by the call by its earlier
    number, accepted by Booking as a party in force before the change."""
    trips.add(ANNA, TRIP_ID, trip_read(stated=lea_numbered_4(), next_party=5))

    await a_turn(talking, [change(wishes="Some words.", **lists)])

    (request,) = staged(talking, CHANGE)
    assert request.get("written_by") == number


async def test_change_trip_naming_no_party_as_writing_stages_nothing(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())

    (answer,) = await a_turn(talking, [change(wishes="Some words.", written_by="Zoe")])

    assert "Zoe" in answer["error"] and "written_by" in answer["error"]
    assert staged(talking, CHANGE) == []


def two_parties_three_items() -> TripRequirements:
    """A trip of two parties: the flights shared (item 1), a stay of David's alone (item 2)
    under a budget of its own, and a stay of Anna's alone (item 3); and a budget for
    everything."""
    return TripRequirements(
        parties=[ANNA_PARTY, DAVID_PARTY],
        items=[
            flights_item(1, both()),
            stay_item(2, 10, 14, both(DAVID)),
            stay_item(3, 14, 17, both(ANNA)),
        ],
        budgets=[
            budget(items(2), at_most=limit(900)),
            budget(everything(), at_most=limit(3000)),
        ],
    )


DAVIDS_WORDS = [
    wish("w1", "a quiet room", by=[DAVID], items=[2]),
    wish("w2", "a view of the river", by=[ANNA, DAVID]),
    wish("w3", "a late check-out", by=[ANNA], items=[3]),
]


@pytest.mark.parametrize("said,sent", [(None, ""), ("Anna wants a bath.", "Anna wants a bath.")])
async def test_a_party_removed_leaves_its_items_and_their_budgets_and_sends_no_word(
    talking, trips, said, sent
):
    """A party removed, with no words given and with words given in the same call."""
    trips.add(ANNA, TRIP_ID, trip_read(stated=two_parties_three_items(), wishes=DAVIDS_WORDS))
    lists = {"remove_parties": ["David"]}
    if said is not None:
        lists["wishes"] = said

    (answer,) = await a_turn(talking, [change(**lists)])

    (request,) = staged(talking, CHANGE)
    assert stated_of(request) == TripRequirements(
        parties=[ANNA_PARTY],
        items=[flights_item(1, both(ANNA)), stay_item(3, 14, 17, both(ANNA))],
        budgets=[budget(everything(), at_most=limit(3000))],
    )
    assert request["preferences"] == sent
    assert request["withdrawn_wishes"] == []
    (left,) = answer["content"]["items_leaving"]
    assert (left["item"], left["city"]) == (2, "LIS")
    assert answer["content"]["budgets_dropped"] == ["item 2"]
    told = json.dumps(answer) + json.dumps(request)
    for held in DAVIDS_WORDS:
        assert held.id not in re.findall(r"\bw\d+\b", told)
        assert held.words not in told


@pytest.mark.parametrize(
    "stated,removed",
    [
        (
            TripRequirements(
                parties=[ANNA_PARTY],
                items=[flights_item(1, both(ANNA))],
                budgets=[],
            ),
            "Anna",
        ),
        (
            TripRequirements(
                parties=[ANNA_PARTY, DAVID_PARTY],
                items=[flights_item(1, both(DAVID)), stay_item(2, 10, 14, both(DAVID))],
                budgets=[],
            ),
            "David",
        ),
    ],
)
async def test_removing_the_only_party_or_every_item_returns_the_contract_error(
    talking, trips, stated, removed
):
    trips.add(ANNA, TRIP_ID, trip_read(stated=stated))

    (answer,) = await a_turn(talking, [change(remove_parties=[removed])])

    assert "contract" in answer["error"] and "nothing was passed on" in answer["error"]
    assert staged(talking, CHANGE) == []


# --- two calls of one turn and the words


@pytest.mark.parametrize(
    "first,second,sent,number",
    [
        ({"wishes": "First words."}, {}, "First words.", None),
        (
            {"wishes": "First words."},
            {"wishes": "Second words."},
            "First words.\nSecond words.",
            None,
        ),
        ({"written_by": "Anna"}, {"written_by": "David"}, "", DAVID),
        ({"written_by": "Anna"}, {}, "", ANNA),
        ({"wishes": "Same words."}, {"wishes": "Same words."}, "Same words.\nSame words.", None),
    ],
)
async def test_the_second_call_of_a_turn_carries_the_first_calls_words_and_writer(
    talking, trips, first, second, sent, number
):
    """The words of both calls, the first's first; the second's writer where it names
    one, else the first's. Words said again are sent twice, as written: the Front Desk compares
    no words, and the Booking agent's merge reads a wish said again as no change."""
    trips.add(ANNA, TRIP_ID, trip_read())

    await a_turn(
        talking,
        [change(set_rooms=[{"item": 2, "rooms": 2}], **first)],
        [change(set_rooms=[{"item": 3, "rooms": 2}], **second)],
    )

    (request,) = staged(talking, CHANGE)
    assert request["preferences"] == sent
    assert request.get("written_by") == number


# --- the content of a request: every stay states its rooms (design 06, What a staging tool
# answers)


def stay_content(number: int, check_in: int, check_out: int, rooms, *names: str) -> dict:
    """A stay of a request's content: every field stated, the rooms null where none is, and the
    window left out where none is."""
    return {
        "item": number,
        "kind": "stay",
        "city": "LIS",
        "check_in": d(check_in).isoformat(),
        "check_out": d(check_out).isoformat(),
        "rooms": rooms,
        "parties": list(names),
    }


async def test_a_new_trips_content_states_each_stays_rooms_the_number_or_null(talking):
    opened = call(
        "request_trip",
        parties=[party("Anna"), party("David")],
        flights=[flights("Anna", "David")],
        stays=[stay("Anna", "David"), stay("Anna", check_in=14, check_out=17, rooms=2)],
    )

    (answer,) = await a_turn(talking, [opened])

    flown, first, second = answer["content"]["items"]
    assert first == stay_content(2, 10, 14, None, "Anna", "David")
    assert second == stay_content(3, 14, 17, 2, "Anna")
    assert "rooms" not in flown


async def test_the_stays_added_by_a_change_state_their_rooms_the_number_or_null(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())

    (answer,) = await a_turn(
        talking,
        [
            change(
                add_stays=[
                    stay("Anna", check_in=17, check_out=19),
                    stay("David", check_in=17, check_out=18, rooms=1),
                ]
            )
        ],
    )

    assert answer["content"]["items_added"] == [
        stay_content(4, 17, 19, None, "Anna"),
        stay_content(5, 17, 18, 1, "David"),
    ]


async def test_the_stays_leaving_with_a_change_state_their_rooms_the_number_or_null(talking, trips):
    """Item 2 holds no rooms and item 3 holds two."""
    held = with_items(requirements(), stay_item(3, 14, 17, both(), rooms=2))
    trips.add(ANNA, TRIP_ID, trip_read(stated=held))

    (answer,) = await a_turn(talking, [change(remove_items=[2, 3])])

    assert answer["content"]["items_leaving"] == [
        stay_content(2, 10, 14, None, "Anna", "David"),
        stay_content(3, 14, 17, 2, "Anna", "David"),
    ]


async def test_the_content_joined_from_two_calls_of_a_turn_states_every_stays_rooms(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())

    _, answer = await a_turn(
        talking,
        [change(remove_items=[2], add_stays=[stay("Anna", check_in=17, check_out=19)])],
        [change(add_stays=[stay("David", check_in=17, check_out=18, rooms=3)])],
    )

    assert answer["staged"] == "joined"
    assert answer["content"]["items_leaving"] == [stay_content(2, 10, 14, None, "Anna", "David")]
    assert answer["content"]["items_added"] == [
        stay_content(4, 17, 19, None, "Anna"),
        stay_content(5, 17, 18, 3, "David"),
    ]


# The fields of an item's content stated even where null: a stay's rooms. Every other field
# that may be null is in the module's list of those left out where not stated.
STATED_WHEN_NULL = {"rooms"}


def may_be_null(model: type) -> set[str]:
    return {
        name
        for name, field in model.model_fields.items()
        if type(None) in typing.get_args(field.annotation)
    }


def test_every_field_of_a_stay_or_a_journey_that_may_be_null_is_stated_or_left_out_by_name():
    """A field added to the contract fails here until it is classed: stated, null included, or
    named in the list of those left out where not stated."""
    from front_desk import requirements as composing

    nullable = may_be_null(StayWanted) | may_be_null(OriginDestination)

    assert nullable == STATED_WHEN_NULL | composing.LEFT_OUT_WHERE_NOT_STATED
    assert not STATED_WHEN_NULL & composing.LEFT_OUT_WHERE_NOT_STATED


def test_a_field_left_out_where_not_stated_is_shown_where_stated():
    """A stay's window and a journey's window, stated, are in the content; the rooms are there
    either way."""
    from front_desk import requirements as composing

    windowed_stay = stay_item(2, 10, 14, both(ANNA), earliest_check_in=d(9), latest_check_out=d(15))
    flown = flights_item(1, both(ANNA), days_before=1)

    shown = composing.item_content(windowed_stay, {ANNA: "Anna"})
    journeys = composing.item_content(flown, {ANNA: "Anna"})["journeys"]

    assert shown == {
        **stay_content(2, 10, 14, None, "Anna"),
        "earliest_check_in": d(9).isoformat(),
        "latest_check_out": d(15).isoformat(),
    }
    assert [journey.get("days_before") for journey in journeys] == [1, 1]
    assert all("days_after" not in journey for journey in journeys)


# --- take_suggestion

LATER = suggestion("Stay 3 a day later", "Item 3 a day later.", moved(1, 3))
WITHOUT = suggestion("Without the wish", "Leave the quiet room out.", requirements(), ["w1"])
FEWER = suggestion("One room fewer", "One room in stay 2.", moved(-1, 2))


async def test_take_suggestion_stages_the_suggestion_of_the_latest_proposal_whole(talking, trips):
    """Proposal 1 answered revision 1, proposal 2 answers revision 2: suggestion 2 of
    proposal 2 is taken, its label the reason."""
    trips.add(
        ANNA,
        TRIP_ID,
        trip_read(
            revision=2,
            proposals=[
                proposal(1, [], revision=1, suggestions=[FEWER]),
                proposal(2, [], revision=2, suggestions=[FEWER, LATER]),
            ],
        ),
    )

    (answer,) = await a_turn(
        talking, [call("take_suggestion", trip_reference=REFERENCE, suggestion=2)]
    )

    (request,) = staged(talking, CHANGE)
    assert stated_of(request) == LATER.requirements
    assert request["requirements_revision"] == 2
    assert request["reason"] == "Stay 3 a day later"
    assert request["preferences"] == "" and request["withdrawn_wishes"] == []
    assert request.get("written_by") is None
    assert answer["content"] == {"suggestion": 2, "reopens_approved_trip": False}
    assert "Stay 3 a day later" not in str(answer)


async def test_a_suggestion_of_a_proposal_answering_an_earlier_revision_states_that_revision(
    talking, trips
):
    """The trip changed since its proposal: the request states the revision answered by the
    proposal, so the booking desk refuses it as composed from an outdated trip (No lost
    update)."""
    trips.add(
        ANNA,
        TRIP_ID,
        trip_read(status="planning", revision=3, proposals=[proposal(1, [], 2, [LATER])]),
    )

    await a_turn(talking, [call("take_suggestion", trip_reference=REFERENCE, suggestion=1)])

    (request,) = staged(talking, CHANGE)
    assert request["requirements_revision"] == 2


async def test_take_suggestion_takes_the_open_questions_suggestion(talking, trips):
    question = {
        "requirements_revision": 2,
        "cause": "nothing found",
        "items": [3],
        "question": "May stay 3 move?",
        "suggestions": [LATER.model_dump(mode="json")],
    }
    trips.add(
        ANNA,
        TRIP_ID,
        trip_read(
            status="awaiting clarification",
            revision=2,
            proposals=[proposal(1, [], revision=1, suggestions=[FEWER])],
            clarification=question,
        ),
    )

    await a_turn(talking, [call("take_suggestion", trip_reference=REFERENCE, suggestion=1)])

    (request,) = staged(talking, CHANGE)
    assert stated_of(request) == LATER.requirements
    assert request["requirements_revision"] == 2
    assert request["reason"] == "Stay 3 a day later"


@pytest.mark.parametrize("taken,withdrawn,revision", [(WITHOUT, ["w1"], 1), (LATER, [], 1)])
async def test_take_suggestion_passes_the_suggestions_withdrawn_ids_through(
    talking, trips, taken, withdrawn, revision
):
    """A "Without the wish" suggestion, its requirements those in force, and a
    suggestion moving a date."""
    trips.add(
        ANNA,
        TRIP_ID,
        trip_read(wishes=IN_FORCE, proposals=[proposal(1, [], suggestions=[taken])]),
    )

    await a_turn(talking, [call("take_suggestion", trip_reference=REFERENCE, suggestion=1)])

    (request,) = staged(talking, CHANGE)
    assert stated_of(request) == taken.requirements
    assert request["withdrawn_wishes"] == withdrawn
    assert request["preferences"] == ""
    assert request.get("written_by") is None
    assert request["reason"] == taken.label
    assert request["requirements_revision"] == revision


@pytest.mark.parametrize("number", [0, 3])
async def test_a_suggestion_number_outside_the_list_returns_a_tool_message(talking, trips, number):
    trips.add(ANNA, TRIP_ID, trip_read(proposals=[proposal(1, [], suggestions=[FEWER, LATER])]))

    (answer,) = await a_turn(
        talking, [call("take_suggestion", trip_reference=REFERENCE, suggestion=number)]
    )

    assert str(number) in answer["error"] and "1 to 2" in answer["error"]
    assert staged(talking, CHANGE) == []


async def test_a_trip_with_no_suggestion_returns_a_tool_message(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read(status="planning"))

    (answer,) = await a_turn(
        talking, [call("take_suggestion", trip_reference=REFERENCE, suggestion=1)]
    )

    assert "no suggestion" in answer["error"]
    assert staged(talking, CHANGE) == []


@pytest.mark.parametrize(
    "taken",
    [
        change(set_rooms=[{"item": 2, "rooms": 2}]),
        call("take_suggestion", trip_reference=REFERENCE, suggestion=1),
    ],
)
async def test_a_change_of_an_approved_trip_says_that_the_choice_is_made_again(
    talking, trips, taken
):
    trips.add(
        ANNA,
        TRIP_ID,
        trip_read(status="approved", proposals=[proposal(1, [], suggestions=[LATER])]),
    )

    (answer,) = await a_turn(talking, [taken])

    assert answer["content"]["reopens_approved_trip"] is True


# --- every change request on the committed contract


def test_the_committed_change_request_requires_both_the_words_and_the_withdrawn_ids():
    """So the staging code states both, each empty for none."""
    whole = {
        "trip_id": TRIP_ID,
        "customer_id": ANNA,
        "requirements": requirements().model_dump(mode="json"),
        "requirements_revision": 1,
        "preferences": "",
        "withdrawn_wishes": [],
        "reason": "A reason.",
    }
    TripChangeRequested.model_validate(whole)
    for required in ("preferences", "withdrawn_wishes"):
        with pytest.raises(ValidationError, match=required):
            TripChangeRequested.model_validate({k: v for k, v in whole.items() if k != required})


EACH_LIST_ALONE = [
    {"remove_parties": ["David"]},
    {"remove_items": [3]},
    {"add_parties": [party("Lea", joins=[2])]},
    {"add_flights": [flights("Anna", journeys=[journey("LIS", "OPO", 13)])]},
    {"add_stays": [stay("Anna", city="OPO", check_in=17, check_out=18)]},
    {"move_items": [{"item": 3, "days": 1}]},
    {"widen_dates": [{"item": 1, "days": 1}]},
    {"set_rooms": [{"item": 2, "rooms": 2}]},
    {
        "set_budgets": [
            {"target": "stays", "currency": "USD", "at_most": {"amount": "900", "firm": True}}
        ]
    },
    {
        "set_item_budgets": [
            {"items": [2], "currency": "USD", "at_least": {"amount": "100", "firm": False}}
        ]
    },
    {"wishes": "A word or two."},
    {"wishes": "A word or two.", "written_by": "David"},
]


@pytest.mark.parametrize("lists", EACH_LIST_ALONE)
async def test_each_list_alone_stages_a_request_valid_on_the_committed_contract(
    talking, trips, lists
):
    """Every kind of change, each list of `change_trip` alone."""
    trips.add(ANNA, TRIP_ID, trip_read())

    await a_turn(talking, [change(**lists)])

    (request,) = staged(talking, CHANGE)
    assert "preferences" in request and "withdrawn_wishes" in request
    TripChangeRequested.model_validate(request)


async def test_a_suggestion_taken_stages_a_request_valid_on_the_committed_contract(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read(proposals=[proposal(1, [], suggestions=[WITHOUT])]))

    await a_turn(talking, [call("take_suggestion", trip_reference=REFERENCE, suggestion=1)])

    (request,) = staged(talking, CHANGE)
    assert "preferences" in request and "withdrawn_wishes" in request
    TripChangeRequested.model_validate(request)


def test_a_new_trip_request_states_the_words_on_the_committed_contract():
    with pytest.raises(ValidationError, match="preferences"):
        TripRequested.model_validate(
            {
                **requirements().model_dump(mode="json"),
                "conversation_id": "c-1",
                "customer_id": ANNA,
            }
        )


# --- the schemas


def schemas() -> dict[str, dict]:
    return {name: tool.tool_def.parameters_json_schema for name, tool in agent.tools.tools.items()}


def descriptions(node) -> list[str]:
    """Every description in a schema, at any depth."""
    if isinstance(node, dict):
        found = [node["description"]] if isinstance(node.get("description"), str) else []
        return found + [text for value in node.values() for text in descriptions(value)]
    if isinstance(node, list):
        return [text for value in node for text in descriptions(value)]
    return []


def property_names(node) -> list[str]:
    if isinstance(node, dict):
        names = list(node.get("properties", {})) if isinstance(node.get("properties"), dict) else []
        return names + [name for value in node.values() for name in property_names(value)]
    if isinstance(node, list):
        return [name for value in node for name in property_names(value)]
    return []


def test_no_tool_takes_a_withdrawn_id_or_a_wish_id():
    for name, schema in schemas().items():
        assert "withdrawn_wishes" not in property_names(schema), name
        for text in descriptions(schema):
            assert not (re.search(r"\bids?\b", text) and "wish" in text.lower()), (name, text)


@pytest.mark.parametrize("tool", ["request_trip", "change_trip"])
def test_the_words_and_the_writer_are_each_a_string_or_null(tool):
    properties = schemas()[tool]["properties"]
    for name in ("wishes", "written_by"):
        assert properties[name]["anyOf"] == [{"type": "string"}, {"type": "null"}]
        assert properties[name]["default"] is None


def test_the_lists_of_change_trip_are_empty_by_default_and_none_chooses_the_others():
    properties = schemas()["change_trip"]["properties"]
    lists = [
        "remove_parties",
        "remove_items",
        "add_parties",
        "add_flights",
        "add_stays",
        "move_items",
        "widen_dates",
        "set_rooms",
        "set_budgets",
        "set_item_budgets",
    ]
    assert list(properties) == ["trip", "reason", *lists, "wishes", "written_by"]
    for name in lists:
        assert properties[name]["type"] == "array" and properties[name]["default"] == []


def test_no_tool_takes_an_id_of_the_system():
    """The ids are code's, never the model's."""
    for name, schema in schemas().items():
        named = set(property_names(schema))
        assert not named & {"customer_id", "trip_id", "conversation_id", "ticket_id", "seq"}, name


def test_no_tool_schema_holds_a_union_but_a_value_or_null():
    def unions(node) -> list:
        if isinstance(node, dict):
            here = []
            for key in ("anyOf", "oneOf"):
                if key in node:
                    kinds = node[key]
                    if not (len(kinds) == 2 and {"type": "null"} in kinds):
                        here.append(kinds)
            return here + [u for value in node.values() for u in unions(value)]
        if isinstance(node, list):
            return [u for value in node for u in unions(value)]
        return []

    for name, schema in schemas().items():
        assert unions(schema) == [], name


def test_the_tool_descriptions_hold_no_other_word_for_a_party_and_number_no_budget():
    """The old words of the concept "party", and a budget named by a number."""
    for name, tool in agent.tools.tools.items():
        texts = [
            tool.tool_def.description or "",
            *descriptions(tool.tool_def.parameters_json_schema),
        ]
        for text in texts:
            assert not re.search(r"travell?er|\bpersons?\b", text, re.IGNORECASE), (name, text)
            assert not re.search(r"budget [0-9]|budget's\sposition", text, re.IGNORECASE)


def test_change_trips_description_gives_the_way_to_replace_a_party_on_its_only_item():
    described = agent.tools.tools["change_trip"].tool_def.description
    text = re.sub(r"\s+", " ", described)
    assert "a party replaced on its only item in one call" in text
    assert (
        "then remove the other party in a second call of the same turn, which starts from " in text
    )


# Each description tells a "no" saying what the trip should be from a rejection.
A_LASTING_NO = {
    "reject_proposal": 'Only for a "no" about these options alone, saying nothing of what is '
    'wanted: a "no" saying what the trip should be is a change_trip stating the customer\'s '
    "words in wishes, and a turn never calls both for one trip.",
    "change_trip": 'A "no" to a proposal\'s options saying what the trip should be is a change, '
    "stating the customer's words in wishes, never beside a reject_proposal for the trip: the "
    "change already brings new options.",
}


@pytest.mark.parametrize("name, sentence", A_LASTING_NO.items())
def test_the_descriptions_of_the_two_tools_tell_a_lasting_no_from_a_rejection(name, sentence):
    described = re.sub(r"\s+", " ", agent.tools.tools[name].tool_def.description)
    assert sentence in described
    assert "a wish meant to last is new words for the trip" not in described


SOURCE_OF = Path(agent.__file__).parent / "requirements.py"


def test_requirements_holds_no_word_of_wishes_and_imports_nothing_of_the_booking_agent():
    """The requirements module holds no word of wishes and no import of the Booking agent."""
    text = SOURCE_OF.read_text()
    assert re.search(r"wish|preferences", text) is None
    assert "booking_agent" not in text


# --- one change request a trip a turn, beside take_suggestion


def taken(number: int = 1, reference: str = REFERENCE) -> dict:
    return call("take_suggestion", trip_reference=reference, suggestion=number)


async def test_a_change_after_a_suggestion_taken_stages_nothing_and_names_what_was_not_sent(
    talking, trips
):
    trips.add(
        ANNA,
        TRIP_ID,
        trip_read(wishes=IN_FORCE, proposals=[proposal(1, [], suggestions=[WITHOUT])]),
    )

    answers = await a_turn(
        talking, [taken()], [change(set_rooms=[{"item": 2, "rooms": 2}], wishes="Late dinners.")]
    )

    (request,) = staged(talking, CHANGE)
    assert stated_of(request) == WITHOUT.requirements
    assert request["withdrawn_wishes"] == ["w1"] and request["reason"] == "Without the wish"
    assert request["preferences"] == ""
    refused = answers[1]
    assert (refused["staged"], refused["request"]) == ("nothing", "suggestion_taken")
    assert refused["not_sent"] == [{"part": "changes"}, {"part": "wishes"}]
    assert "Without the wish" not in str(refused) and "Late dinners." not in str(refused)


async def test_a_suggestion_taken_after_a_change_stages_nothing_and_names_what_was_not_sent(
    talking, trips
):
    trips.add(
        ANNA,
        TRIP_ID,
        trip_read(wishes=IN_FORCE, proposals=[proposal(1, [], suggestions=[WITHOUT])]),
    )

    answers = await a_turn(
        talking, [change(set_rooms=[{"item": 2, "rooms": 2}], wishes="Late dinners.")], [taken()]
    )

    (request,) = staged(talking, CHANGE)
    assert request["preferences"] == "Late dinners." and request["withdrawn_wishes"] == []
    assert stated_of(request) == with_items(requirements(), stay_item(2, 10, 14, both(), rooms=2))
    refused = answers[1]
    assert (refused["staged"], refused["request"]) == ("nothing", "trip_change")
    assert refused["not_sent"] == [{"part": "suggestion", "suggestion": 1}]
    assert "Late dinners." not in str(refused)


async def test_two_suggestions_taken_for_one_trip_stage_the_first_alone(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read(proposals=[proposal(1, [], suggestions=[WITHOUT, LATER])]))

    answers = await a_turn(talking, [taken(1)], [taken(2)])

    (request,) = staged(talking, CHANGE)
    assert request["reason"] == "Without the wish"
    assert answers[1]["staged"] == "nothing"
    assert answers[1]["not_sent"] == [{"part": "suggestion", "suggestion": 2}]


async def test_a_suggestion_and_a_change_for_two_trips_stage_two_requests(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read(proposals=[proposal(1, [], suggestions=[WITHOUT])]))
    trips.add(ANNA, OTHER, trip_read(trip_id=OTHER))

    await a_turn(
        talking,
        [taken()],
        [change(trip=trip_reference(OTHER), set_rooms=[{"item": 2, "rooms": 2}], wishes="Words.")],
    )

    requests = staged(talking, CHANGE)
    assert [(r["trip_id"], r["preferences"]) for r in requests] == [
        (TRIP_ID, ""),
        (OTHER, "Words."),
    ]


# --- no rejection beside a change of one trip in one turn: either brings new options

REJECTION = "booking.ProposalRejectionRequested"


def rejected(reference: str = REFERENCE) -> dict:
    return call("reject_proposal", proposal_reference=f"{reference}-1", reason="Too early.")


def proposed(trip_id: int = TRIP_ID) -> dict:
    """The trip of `facts` with its first proposal, offering one suggestion."""
    return trip_read(
        trip_id=trip_id, wishes=IN_FORCE, proposals=[proposal(1, [], suggestions=[WITHOUT])]
    )


async def test_a_rejection_after_a_change_of_its_trip_stages_the_change_alone(talking, trips):
    trips.add(ANNA, TRIP_ID, proposed())

    answers = await a_turn(talking, [change(wishes="Flights after ten.")], [rejected()])

    (request,) = staged(talking, CHANGE)
    assert request["preferences"] == "Flights after ten."
    assert staged(talking, REJECTION) == []
    refused = answers[1]
    assert (refused["staged"], refused["request"], refused["not_sent"]) == (
        "nothing",
        "trip_change",
        [],
    )
    assert "Flights after ten." not in str(refused)


async def test_a_rejection_after_a_suggestion_taken_for_its_trip_stages_the_suggestion_alone(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, proposed())

    answers = await a_turn(talking, [taken()], [rejected()])

    (request,) = staged(talking, CHANGE)
    assert request["reason"] == "Without the wish"
    assert staged(talking, REJECTION) == []
    refused = answers[1]
    assert (refused["staged"], refused["request"], refused["not_sent"]) == (
        "nothing",
        "suggestion_taken",
        [],
    )


@pytest.mark.parametrize(
    "second, not_sent",
    [
        (change(wishes="Flights after ten."), [{"part": "wishes"}]),
        (change(set_rooms=[{"item": 2, "rooms": 2}]), [{"part": "changes"}]),
        (taken(), [{"part": "suggestion", "suggestion": 1}]),
    ],
)
async def test_a_change_after_a_rejection_of_its_trip_stages_the_rejection_alone(
    talking, trips, second, not_sent
):
    """The rejection stands, the change call stages nothing, and its answer names the
    rejection staged and the part not sent, to be said again."""
    trips.add(ANNA, TRIP_ID, proposed())

    answers = await a_turn(talking, [rejected()], [second])

    (rejection,) = staged(talking, REJECTION)
    assert (rejection["trip_id"], rejection["proposal"]) == (TRIP_ID, 1)
    assert staged(talking, CHANGE) == []
    refused = answers[1]
    assert (refused["staged"], refused["request"], refused["reference"]) == (
        "nothing",
        "proposal_rejection",
        f"{REFERENCE}-1",
    )
    assert refused["not_sent"] == not_sent
    assert "Too early." not in str(refused)


@pytest.mark.parametrize("rejection_first", [True, False])
async def test_a_rejection_and_a_change_of_two_trips_stage_both(talking, trips, rejection_first):
    trips.add(ANNA, TRIP_ID, proposed())
    trips.add(ANNA, OTHER, trip_read(trip_id=OTHER))
    calls = [[rejected()], [change(trip=trip_reference(OTHER), wishes="Words.")]]

    answers = await a_turn(talking, *(calls if rejection_first else calls[::-1]))

    assert [r["trip_id"] for r in staged(talking, REJECTION)] == [TRIP_ID]
    assert [r["trip_id"] for r in staged(talking, CHANGE)] == [OTHER]
    assert all(answer["staged"] == "new" for answer in answers)


async def test_a_second_rejection_of_a_trip_stages_the_first_alone(talking, trips):
    """A turn stages one request a trip: a rejection of another proposal of the same trip
    stages nothing, and its answer names the rejection staged."""
    trips.add(ANNA, TRIP_ID, trip_read(proposals=[proposal(1, []), proposal(2, [])]))
    second = call("reject_proposal", proposal_reference=f"{REFERENCE}-2", reason="Too late.")

    answers = await a_turn(talking, [rejected()], [second])

    (rejection,) = staged(talking, REJECTION)
    assert (rejection["proposal"], rejection["reason"]) == (1, "Too early.")
    refused = answers[1]
    assert (refused["staged"], refused["request"], refused["reference"], refused["not_sent"]) == (
        "nothing", "proposal_rejection", f"{REFERENCE}-1", []
    )  # fmt: skip


# --- the rule of one request a trip, held where a request is staged

PER_TRIP = ("trip_change", "suggestion_taken", "proposal_rejection")


def a_turn_of_its_own() -> agent.Turn:
    """A turn's dependencies, with nothing read: the rule reads the requests staged alone."""
    return agent.Turn(
        customer=SEEDED[0], trips=None, messages=None, anchor="event-1",
        day=date(2027, 2, 1), newest=history.Logged(1, datetime(2027, 2, 1, tzinfo=UTC)), told=[],
        earliest=1, count=1,
    )  # fmt: skip


def test_the_table_names_what_every_pair_of_requests_for_one_trip_does():
    assert set(typing.get_args(agent.TripRequest)) == set(PER_TRIP)
    assert set(agent.AFTER) == set(itertools.product(PER_TRIP, PER_TRIP))
    joined = {pair for pair, does in agent.AFTER.items() if does == "joined"}
    assert joined == {("trip_change", "trip_change")}
    assert set(agent.AFTER.values()) == {"joined", "nothing"}


@pytest.mark.parametrize(
    "earlier, later",
    [pair for pair in itertools.product(PER_TRIP, PER_TRIP) if pair != ("trip_change",) * 2],
)
def test_staging_a_request_for_a_trip_refused_by_the_table_raises(earlier, later):
    """Whatever tool stages it: the rule is held where a request is staged."""
    turn = a_turn_of_its_own()
    turn.stage(SimpleNamespace(trip_id=7), earlier, call="c1", content={})
    turn.stage(SimpleNamespace(trip_id=8), later, call="c2", content={})  # another trip

    assert turn.claim(7, later) == "nothing"
    with pytest.raises(ValueError, match="trip 7"):
        turn.stage(SimpleNamespace(trip_id=7), later, call="c3", content={})
    assert len(turn.staged) == 2


def test_a_change_staged_after_a_change_of_its_trip_takes_its_place():
    turn = a_turn_of_its_own()
    support, first, second = (
        SimpleNamespace(trip_id=None),
        SimpleNamespace(trip_id=7),
        SimpleNamespace(trip_id=7),
    )
    turn.stage(support, "help")
    turn.stage(first, "trip_change", call="c1", content={"a": 1})
    assert turn.claim(7, "trip_change") == "joined"

    turn.stage(second, "trip_change", call="c2", content={"a": 2})

    assert [each.request for each in turn.staged] == [support, second]
    assert turn.replaced == {"c1": "c2"}
    assert turn.for_trip[7].content == {"a": 2}


# --- the largest calls


def test_the_largest_trip_calls_stay_far_below_the_output_limit():
    """A call opening a trip of four parties, two flights items of four journeys, each with a
    window, and four stays, each with a limit, with long words; and a change filling every
    list. Measured at the worst figure of design 04, 0.478 tokens a character."""
    from front_desk import model

    names = ["Anna", "David", "Lea", "Mia"]
    long_words = "A quiet room away from the lifts, and breakfast served early. " * 10
    limit_stated = {
        "currency": "USD",
        "at_least": {"amount": "1200.00", "firm": False},
        "at_most": {"amount": "2400.00", "firm": True},
    }
    window = {"days_before": 3, "days_after": 3}
    many_journeys = [windowed("NYC", "LIS", 10, **window), windowed("LIS", "OPO", 12, **window)]
    many_journeys += [windowed("OPO", "MAD", 14, **window), windowed("MAD", "NYC", 17, **window)]
    opening = {
        "parties": [party(n, adults=2, children=[4, 9]) for n in names],
        "flights": [
            {**flights(*names, journeys=many_journeys), "budget": limit_stated} for _ in range(2)
        ],
        "stays": [{**stay(*names, rooms=3), "budget": limit_stated} for _ in range(4)],
        "budgets": [{"target": t, **limit_stated} for t in ("everything", "flights", "stays")],
        "wishes": long_words,
        "written_by": "Anna",
    }
    changing = {
        "trip": REFERENCE,
        "reason": long_words,
        "remove_parties": names[:2],
        "remove_items": [1, 2, 3],
        "add_parties": [party(n, adults=2, children=[4, 9], joins=[4, 5]) for n in names],
        "add_flights": opening["flights"],
        "add_stays": opening["stays"],
        "move_items": [{"item": n, "days": 2} for n in range(4, 9)],
        "widen_dates": [{"item": n, "days": 1} for n in range(4, 9)],
        "set_rooms": [{"item": n, "rooms": 2} for n in range(4, 9)],
        "set_budgets": opening["budgets"],
        "set_item_budgets": [{"items": [4, 5, 6], **limit_stated} for _ in range(3)],
        "wishes": long_words,
        "written_by": "Anna",
    }
    for arguments in (opening, changing):
        size = len(json.dumps(arguments))
        assert size * 0.478 < model.OUTPUT_TOKENS / 2, size
