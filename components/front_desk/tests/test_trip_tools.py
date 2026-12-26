"""The three trip tools, each called by the scripted model in a turn of the running Front Desk
(design 06, Conversational Tools 6 to 8, No lost update):

- `request_trip` numbers the parties and the items from 1, the flights first, and stages one
  `booking.TripRequested` under a conversation id generated from the turn; a contract error,
  or a name of no party, is returned to the model with nothing staged;
- `change_trip` composes the whole new requirements from one read of the trip by its
  operations, a new party or item taking the next number never used; a call naming a part
  absent stages nothing; a call replacing a part needs a read of the trip in an earlier model
  request of the turn, and a trip changed since that read stages nothing;
- a later `change_trip` call of the turn for the same trip corrects the change staged and takes
  its place whole; a later call naming a part outside that change stages nothing;
- `take_suggestion` stages the suggestion's whole requirements, its withdrawn ids, the
  revision answered by its proposal or question, and its label as the reason;
- the customer's words about wishes are passed as said, the new words alone on a change, and
  never the wishes in force; the party writing is numbered by Python, and every change states
  it, null for none;
- a turn stages at most one request a trip, and a call not sent says what was not sent;
- a call stating no change, and a party named twice on one entry, stage nothing and say what is
  wrong;
- a call leaving out a required field (a journey's origin, destination or day, and a stay's
  city, check-in or check-out, among them, in either tool) is sent back before the tool runs,
  with nothing staged;
- `request_trip` states its journeys, each with its parties, and a group of them where the
  customer asks; the tools compute the flights items, split a group past the limit not asked as
  one booking and say so (`split_at_limit`, naming the limit read at the call), and the tool
  definitions as sent are the same whatever the limit;
- a stay stating a window of its own at an end tied to a journey stages nothing, and an end tied
  to either of two journeys is left to the Booking agent;
- every refusal answers with its cause and the text of a sentence of `sentences.py`.

The budgets stated by a call are tested in `test_trip_budgets.py`.
"""

import copy
import itertools
import json
import re
import typing
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
import scripted
from agentic_eda.publishing import derived_id
from conftest import ANNA, DAVID, SOURCE
from facts import (
    REFERENCE,
    TRIP_ID,
    d,
    moved,
    requirements,
    suggestion,
    wish,
)
from front_desk import agent, history, model, notifications, operations, sentences
from front_desk.customer import SEEDED
from front_desk.trips import shown_trip
from pydantic import TypeAdapter, ValidationError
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
from travel_agency.events import planning
from travel_agency.events.customer import FORMS
from travel_agency.events.planning import FlightsWanted, OriginDestination, StayWanted
from travel_agency.reference import trip_reference
from trips_read import proposal, trip_read

SAID = "Please see to my trips."
RECEIVED = "customer.MessageReceived"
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
    assert talking.broker.failed == [] and talking.broker.unprocessable == []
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


def party(name: str, adults: int = 1, children=(), infants_held=None) -> dict:
    stated = {"name": name, "adults": adults, "children": list(children)}
    if infants_held is not None:
        stated["infants_held"] = infants_held
    return stated


def journey(origin: str, destination: str, day: int) -> dict:
    return {"origin": origin, "destination": destination, "departure_date": d(day).isoformat()}


def flights(*parties: str | int, journeys=None, added=None, one_booking: bool = False) -> dict:
    """A flights addition of a change: its parties by number, with the names of the parties
    added by the same change (`added`), and whether its journeys are asked as one booking."""
    journeys = journeys or [journey("NYC", "LIS", 10), journey("LIS", "NYC", 17)]
    stated = {"parties": list(parties), "journeys": journeys, "one_booking": one_booking}
    if added is not None:
        stated["parties_added"] = list(added)
    return stated


def journeys_made(*parties: str, journeys=None) -> list[dict]:
    """The journeys of a new trip, each naming the parties given: from New York to Lisbon and
    home, unless others are given."""
    journeys = journeys or [journey("NYC", "LIS", 10), journey("LIS", "NYC", 17)]
    return [{**each, "parties": list(parties)} for each in journeys]


def stay(
    *parties: str | int, city="LIS", check_in=10, check_out=14, rooms: int | None = 1, added=None
) -> dict:
    """A stay: its parties by name on a new trip, by number in a change, its rooms, one unless
    given (None states them not known), with the names of the parties added by the same change
    (`added`)."""
    stated = {
        "parties": list(parties),
        "city": city,
        "check_in": d(check_in).isoformat(),
        "check_out": d(check_out).isoformat(),
        "rooms": rooms,
    }
    if added is not None:
        stated["parties_added"] = list(added)
    return stated


def change(
    *operations: dict,
    trip: str = REFERENCE,
    reason: str = "As the customer asked.",
    written_by: str | None = None,
) -> dict:
    """A call of `change_trip`, every parameter stated."""
    return call(
        "change_trip",
        trip_reference=trip,
        reason=reason,
        operations=list(operations),
        written_by=written_by,
    )


def read_trip(trip: str = REFERENCE) -> dict:
    return call("get_trip", trip_reference=trip)


def add(kind: str, value) -> dict:
    return {"add": {kind: value}}


def remove(kind: str, value) -> dict:
    return {"remove": {kind: value}}


def replace(kind: str, number: int, whole: dict, one_booking: bool = False) -> dict:
    """A party or an item replaced by its number, stated whole; a flights item's journeys asked
    as one booking or not."""
    asked = {"one_booking": one_booking} if kind == "flights" else {}
    return {"replace": {kind: {"number": number, **asked, "with": whole}}}


def shown_part(section: str, number: int, read: dict | None = None) -> dict:
    """A part of the trip read (that of `facts` by default) as `get_trip` shows it, less its
    first key: a whole entry of a replacement."""
    shown = shown_trip(read if read is not None else trip_read())
    (part,) = [each for each in shown[section] if next(iter(each.values())) == number]
    return dict(list(part.items())[1:])


def refused(cause: str, sentence: str, **values) -> dict:
    """A tool's refusal, as the model reads it: the cause, and the sentence named, filled."""
    return {"cause": cause, "error": sentences.ALL[sentence].of(**values).text}


def contract_found(answer: dict) -> str:
    """The contract's own message in a refusal for a contract error: the slot `found` of the
    sentence `contract_error`, the answer being that sentence filled with it and nothing else."""
    before, after = sentences.ALL["contract_error"].text.split("{found}")
    found = answer["error"].removeprefix(before).removesuffix(after)
    assert answer == refused("contract_error", "contract_error", found=found)
    return found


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
        budgets=[],
        parties=[party("Anna", adults=2, children=[7]), party("David")],
        stays=[stay("Anna", "David"), stay("Anna", check_in=14, check_out=17, rooms=2)],
        journeys=[
            *journeys_made("Anna", "David"),
            *journeys_made("David", journeys=[journey("LIS", "OPO", 12)]),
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
            stay_item(3, 10, 14, both(), rooms=1),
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
    opened = call(
        "request_trip", budgets=[], parties=[party("Anna", adults=0)], stays=[stay("Anna")]
    )

    (answer,) = await a_turn(talking, [opened])

    assert contract_found(answer).startswith("parties.0.adults: ")
    assert staged(talking, REQUESTED) == []
    (sent,) = talking.broker.of_type("customer.ChatFrontDeskSent")
    assert sent.data["text"] == "Done."


async def test_an_item_naming_no_party_of_the_call_stages_nothing_and_says_so(talking):
    opened = call("request_trip", budgets=[], parties=[party("Anna")], stays=[stay("Anna", "Zoe")])

    (answer,) = await a_turn(talking, [opened])

    assert "Zoe" in answer["error"]
    assert staged(talking, REQUESTED) == []


async def test_two_parties_of_one_name_stage_nothing_and_say_so(talking):
    opened = call(
        "request_trip", budgets=[], parties=[party("Anna"), party(" anna ")], stays=[stay("Anna")]
    )

    (answer,) = await a_turn(talking, [opened])

    assert "anna" in answer["error"].lower() and "one name" in answer["error"]
    assert staged(talking, REQUESTED) == []


async def test_a_held_infant_is_a_child_of_age_0_with_no_seat_of_its_own(talking):
    """Each infant held on a lap, beside the seated children stated by their ages. Accepted by
    the Booking agent's checks."""
    opened = call(
        "request_trip",
        budgets=[],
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
    opened = call(
        "request_trip", budgets=[], parties=[party("Anna", infants_held=2)], stays=[stay("Anna")]
    )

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
            {"journeys": journeys_made("Anna", journeys=[journey("New York", "LIS", 10)])},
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
    opened = call("request_trip", **{"parties": [party("Anna")], "budgets": [], **entries})

    (answer,) = await a_turn(talking, [opened])

    assert answer == refused("contract_error", "contract_error", found=f"{place}: {CODE}")
    assert staged(talking, REQUESTED) == []


async def test_a_change_adding_a_stay_in_a_city_by_its_name_returns_the_contract_error(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, trip_read())

    (answer,) = await a_turn(talking, [change(add("stay", stay(ANNA, city="Lisbon")))])

    found = contract_found(answer)
    assert found.startswith("items.") and found.endswith(f".wanted.stay.city: {CODE}")
    assert staged(talking, CHANGE) == []


async def test_a_count_of_held_infants_below_0_stages_nothing(talking):
    opened = call(
        "request_trip", budgets=[], parties=[party("Anna", infants_held=-1)], stays=[stay("Anna")]
    )

    (answer,) = await a_turn(talking, [opened])

    assert "infants_held" in answer["error"] and "Anna" in answer["error"]
    assert staged(talking, REQUESTED) == []


async def test_a_party_added_with_a_held_infant(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())

    lea = party("Lea", infants_held=1)
    await a_turn(talking, [change(add("party", lea), add("stay", stay(added=["Lea"])))])

    (request,) = staged(talking, CHANGE)
    (lea,) = [p for p in stated_of(request).parties if p.name == "Lea"]
    assert lea.children == [Child(age=0, own_seat=False)]


@pytest.mark.parametrize("tool", ["request_trip", "change_trip"])
def test_held_infants_are_a_plain_count(tool):
    held = schemas()[tool]["$defs"]["PartyStated"]["properties"]["infants_held"]
    assert (held["type"], held["default"]) == ("integer", 0)


def test_a_party_replaced_states_its_held_infants():
    whole = schemas()["change_trip"]["$defs"]["PartyWhole"]
    assert whole["properties"]["infants_held"]["type"] == "integer"
    assert "infants_held" in whole["required"]


async def test_one_message_opening_three_trips_stages_three_requests_and_conversations(talking):
    """Scenario 2: three trips opened by one message, each with a conversation id of its own."""
    cities = ("LIS", "OPO", "MAD")
    opened = [
        call("request_trip", budgets=[], parties=[party("Anna")], stays=[stay("Anna", city=city)])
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
    """The `MessageReceived` of a message delivered again."""
    opened = call("request_trip", budgets=[], parties=[party("Anna")], stays=[stay("Anna")])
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
    arguments = {"parties": [party("Anna")], "stays": [stay("Anna")], "budgets": []}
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
    arguments = {
        "parties": [party("Anna"), party("David")],
        "stays": [stay("Anna", "David")],
        "budgets": [],
    }
    if writer is not None:
        arguments["written_by"] = writer

    await a_turn(talking, [call("request_trip", **arguments)])

    (request,) = staged(talking, REQUESTED)
    assert request.get("written_by") == number


async def test_request_trip_naming_no_party_as_writing_stages_nothing(talking):
    opened = call(
        "request_trip", budgets=[], parties=[party("Anna")], stays=[stay("Anna")], written_by="Zoe"
    )

    (answer,) = await a_turn(talking, [opened])

    assert answer == refused("writer_not_a_party", "writer_not_a_party", name="Zoe")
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
        budgets=[],
        parties=[party("Anna")],
        journeys=journeys_made("Anna", journeys=[out, back]),
        stays=[stay("Anna")],
    )

    (answer,) = await a_turn(talking, [opened])

    (request,) = staged(talking, REQUESTED)
    flown = stated_of(request).items[0].wanted
    assert [(j.days_before, j.days_after) for j in flown.journeys] == [(1, 1), (None, 2)]
    assert answer["staged"] == "new"


async def test_an_added_flights_items_window_reaches_the_change_request(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())
    added = flights(ANNA, journeys=[windowed("LIS", "MAD", 14, days_before=2)])

    await a_turn(talking, [change(add("flights", added))])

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
        "request_trip",
        budgets=[],
        parties=[party("Anna")],
        journeys=journeys_made("Anna", journeys=[out]),
    )

    await a_turn(talking, [opened])

    (request,) = staged(talking, REQUESTED)
    (flown,) = stated_of(request).items[0].wanted.journeys
    assert (flown.days_before, flown.days_after) == (4, 5)


@pytest.mark.parametrize("side", ["days_before", "days_after"])
@pytest.mark.parametrize("tool", ["request_trip", "change_trip"])
async def test_a_window_below_0_stages_nothing_and_says_so(talking, trips, tool, side):
    trips.add(ANNA, TRIP_ID, trip_read())
    journeys = [windowed("LIS", "MAD", 14, **{side: -1})]
    if tool == "request_trip":
        called = call(
            "request_trip",
            budgets=[],
            parties=[party("Anna")],
            journeys=journeys_made("Anna", journeys=journeys),
        )
    else:
        called = change(add("flights", flights(ANNA, journeys=journeys)))

    (answer,) = await a_turn(talking, [called])

    refused = answer["error"]
    assert side in refused and "LIS to MAD" in refused and "0 for none" in refused
    assert answer["cause"] == "count_below_zero"
    assert staged(talking, REQUESTED) == [] and staged(talking, CHANGE) == []


@pytest.mark.parametrize("tool", ["request_trip", "change_trip"])
def test_a_journeys_window_is_two_plain_counts_of_days(tool):
    entry = "JourneyStated" if tool == "request_trip" else "Journey"
    stated = schemas()[tool]["$defs"][entry]["properties"]
    for side, way in (("days_before", "earlier"), ("days_after", "later")):
        assert (stated[side]["type"], stated[side]["default"]) == ("integer", 0)
        assert way in stated[side]["description"] and "0 for none" in stated[side]["description"]


# --- change_trip: what a call states wrong


def rooms_of_stay_2(rooms) -> dict:
    """Stay 2 replaced with the rooms given, the rest of it as the read of the trip shows it."""
    return replace("stay", 2, {**shown_part("stays", 2), "rooms": rooms})


@pytest.mark.parametrize("rooms", [0, -1])
async def test_rooms_below_one_return_the_contract_error_with_nothing_staged(talking, trips, rooms):
    """A stay replaced is validated with the whole requirements, so the turn is answered and
    nothing fails at publishing."""
    trips.add(ANNA, TRIP_ID, trip_read())

    _, answer = await a_turn(talking, [read_trip()], [change(rooms_of_stay_2(rooms))])

    assert "rooms" in contract_found(answer)
    assert staged(talking, CHANGE) == []
    (sent,) = talking.broker.of_type("customer.ChatFrontDeskSent")
    assert sent.data["text"] == "Done."


@pytest.mark.parametrize("writer", [None, "Anna"])
async def test_a_call_stating_no_change_stages_nothing_and_says_so(talking, trips, writer):
    """A change accepted on an approved trip reopens it, so a call stating no change is refused,
    a party writing alone among them."""
    trips.add(ANNA, TRIP_ID, trip_read(status="approved"))

    (answer,) = await a_turn(talking, [change(written_by=writer)])

    assert answer == refused("no_change", "no_change")
    assert staged(talking, CHANGE) == []


async def test_a_part_replaced_exactly_as_it_stands_is_no_change(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read(status="approved"))

    _, answer = await a_turn(
        talking, [read_trip()], [change(replace("party", DAVID, shown_part("parties", DAVID)))]
    )

    assert answer == refused("no_change", "no_change")
    assert staged(talking, CHANGE) == []


@pytest.mark.parametrize(
    "made,expected",
    [
        (
            change(add("stay", stay(ANNA, ANNA, check_in=17, check_out=19))),
            refused("party_named_twice", "party_named_twice.number", number=ANNA),
        ),
        (
            change(add("party", party("Lea")), add("flights", flights(added=["Lea", " lea"]))),
            refused("party_named_twice", "party_named_twice.name", name="lea"),
        ),
        (
            call("request_trip", budgets=[], parties=[party("Anna")], stays=[stay("Anna", "Anna")]),
            refused("party_named_twice", "party_named_twice.name", name="Anna"),
        ),
    ],
    ids=["a number", "a name added", "a name of a new trip"],
)
async def test_a_party_named_twice_on_one_entry_stages_nothing_and_says_so(
    talking, trips, made, expected
):
    """The Booking agent refuses an item naming a party twice."""
    trips.add(ANNA, TRIP_ID, trip_read())

    (answer,) = await a_turn(talking, [made])

    assert answer == expected
    assert staged(talking, CHANGE) == [] and staged(talking, REQUESTED) == []


# --- change_trip: the numbers


async def test_an_item_added_takes_the_next_number_never_used_and_after_it_left_the_next(
    talking, trips
):
    """On an approved trip whose item 4 left in an earlier change: the next number
    never used is read from `TripsView`, not counted from the items in force."""
    trips.add(ANNA, TRIP_ID, trip_read(status="approved", next_item=5))

    (answer,) = await a_turn(talking, [change(add("stay", stay(ANNA, check_in=17, check_out=19)))])

    (first,) = staged(talking, CHANGE)
    assert [item["item"] for item in first["requirements"]["items"]] == [1, 2, 3, 5]
    assert answer["content"]["reopens_approved_trip"] is True

    # Booking puts it in force; then the customer removes item 5, and adds a stay again.
    held = stated_of(first)
    trips.add(ANNA, TRIP_ID, trip_read(stated=held, revision=2, next_item=6))
    await a_turn(talking, [change(remove("stay", 5))], said="Not that stay.", id="chat-2")
    second = staged(talking, CHANGE)[-1]
    assert [item["item"] for item in second["requirements"]["items"]] == [1, 2, 3]

    trips.add(ANNA, TRIP_ID, trip_read(stated=stated_of(second), revision=3, next_item=6))
    await a_turn(
        talking,
        [change(add("stay", stay(ANNA, check_in=17, check_out=20)))],
        said="Another stay after all.",
        id="chat-3",
    )
    third = staged(talking, CHANGE)[-1]
    assert [item["item"] for item in third["requirements"]["items"]] == [1, 2, 3, 6]
    assert third["requirements_revision"] == 3


async def test_an_item_removed_is_shown_whole_in_the_tools_answer(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())

    (answer,) = await a_turn(talking, [change(remove("stay", 2))])

    assert answer["content"]["removed"] == [stay_shown(2, 10, 14, None, ANNA, DAVID)]


async def test_a_party_added_takes_the_next_party_number_never_used(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read(next_party=7))
    joined = {**shown_part("stays", 2), "parties_added": ["Lea"], "rooms": 2}

    _, answer = await a_turn(
        talking, [read_trip()], [change(add("party", party("Lea")), replace("stay", 2, joined))]
    )

    (request,) = staged(talking, CHANGE)
    assert [p["party"] for p in request["requirements"]["parties"]] == [ANNA, DAVID, 7]
    (item,) = [item for item in stated_of(request).items if item.item == 2]
    assert item.parties == both(ANNA, DAVID, 7)
    assert answer["content"]["party_names"] == [
        {"party": ANNA, "name": "Anna"},
        {"party": DAVID, "name": "David"},
        {"party": 7, "name": "Lea"},
    ]


def listed_items() -> str:
    """The items of the trip of `facts`, as a refusal lists them."""
    return notifications.joined(
        [
            sentences.ALL["listed.item"].of(kind=kind, number=number).text
            for kind, number in (("flights", 1), ("stay", 2), ("stay", 3))
        ]
    )


def listed_parties(*parties: tuple[str, int]) -> str:
    return notifications.joined(
        [sentences.ALL["listed.party"].of(name=name, number=n).text for name, n in parties]
    )


ABSENT = {
    "an item of no number": (
        [remove("stay", 9)],
        refused("no_such_item", "no_such_item", kind="stay", number=9, items=listed_items()),
    ),
    "an item of the other kind": (
        [remove("flights", 2)],
        refused(
            "not_that_kind", "not_that_kind", number=2, kind_in_force="stay", kind_named="flights"
        ),
    ),
    "a party of no number": (
        [remove("party", 9)],
        refused(
            "no_such_party",
            "no_such_party.number",
            number=9,
            parties=listed_parties(("Anna", ANNA), ("David", DAVID)),
        ),
    ),
    "an item naming a party of no number": (
        [add("stay", stay(9))],
        refused(
            "no_such_party",
            "no_such_party.number",
            number=9,
            parties=listed_parties(("Anna", ANNA), ("David", DAVID)),
        ),
    ),
    "an item naming a party removed by the call": (
        [remove("party", DAVID), add("stay", stay(DAVID))],
        refused(
            "no_such_party",
            "no_such_party.number",
            number=DAVID,
            parties=listed_parties(("Anna", ANNA)),
        ),
    ),
    "a name of no party added": (
        [add("stay", stay(ANNA, added=["Zoe"]))],
        refused("no_such_party", "no_such_party.added", name="Zoe"),
    ),
    "a party added under a name in force": (
        [add("party", party("david")), add("stay", stay(added=["david"]))],
        refused("name_taken", "name_taken.change", name="david"),
    ),
    "a part named twice": (
        [remove("stay", 2), remove("stay", 2)],
        refused(
            "part_named_twice",
            "part_named_twice",
            part=sentences.ALL["part.stay"].of(number=2),
            first=1,
            second=2,
        ),
    ),
}


@pytest.mark.parametrize("operations,expected", ABSENT.values(), ids=list(ABSENT))
async def test_a_change_naming_a_part_absent_stages_nothing_and_says_what(
    talking, trips, operations, expected
):
    trips.add(ANNA, TRIP_ID, trip_read())

    (answer,) = await a_turn(talking, [change(*operations)])

    assert answer == expected
    assert staged(talking, CHANGE) == []


async def test_a_change_of_a_trip_of_another_customer_stages_nothing(talking, trips):
    trips.add(DAVID, TRIP_ID, trip_read(customer_id=DAVID))

    (answer,) = await a_turn(talking, [change(remove("stay", 3))])

    assert answer == {
        "cause": "no_such_trip",
        "error": f"No trip of this customer has the reference {REFERENCE}.",
    }
    assert staged(talking, CHANGE) == []


def without(*numbers: int) -> TripRequirements:
    """The requirements of `facts` without the items numbered."""
    stated = requirements()
    return stated.model_copy(
        update={"items": [item for item in stated.items if item.item not in numbers]}
    )


async def test_a_call_replacing_nothing_holds_the_revision_of_its_own_one_read(
    talking, trips, monkeypatch
):
    """A `TripsView` answering a later revision at every read: the request holds the
    requirements and the revision of the tool's one read."""
    reads = iter([trip_read(revision=2), trip_read(revision=3)])
    calls = []

    async def get_trip(customer_id, trip_id, include_plans=False):
        calls.append(trip_id)
        return next(reads)

    monkeypatch.setattr(trips, "get_trip", get_trip)

    await a_turn(talking, [change(remove("stay", 2))])

    (request,) = staged(talking, CHANGE)
    assert calls == [TRIP_ID]
    assert request["requirements_revision"] == 2
    assert stated_of(request) == without(2)


# --- the read of the turn, for a call replacing a part (No lost update)


async def test_a_replacement_with_no_read_in_the_turn_stages_nothing_and_reads_no_trip(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, trip_read())

    (answer,) = await a_turn(talking, [change(rooms_of_stay_2(2))])

    assert answer == refused("trip_not_read", "trip_not_read", reference=REFERENCE)
    assert staged(talking, CHANGE) == []
    assert trips.calls == []


async def test_a_read_in_the_same_response_as_the_replacement_does_not_count(talking, trips):
    """The two calls of one response were written together: the replacement was written before
    the read's answer was seen."""
    trips.add(ANNA, TRIP_ID, trip_read())

    _, answer = await a_turn(talking, [read_trip(), change(rooms_of_stay_2(2))])

    assert answer == refused("trip_not_read", "trip_not_read", reference=REFERENCE)
    assert staged(talking, CHANGE) == []


async def test_a_read_of_another_trip_does_not_count(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())
    trips.add(ANNA, OTHER, trip_read(trip_id=OTHER))

    _, answer = await a_turn(
        talking, [read_trip(trip_reference(OTHER))], [change(rooms_of_stay_2(2))]
    )

    assert answer == refused("trip_not_read", "trip_not_read", reference=REFERENCE)


async def test_a_read_in_an_earlier_request_passes_and_its_revision_is_stamped(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read(revision=4))

    _, answer = await a_turn(talking, [read_trip()], [change(rooms_of_stay_2(2))])

    (request,) = staged(talking, CHANGE)
    assert request["requirements_revision"] == 4
    assert stated_of(request) == with_items(requirements(), stay_item(2, 10, 14, both(), rooms=2))
    assert answer["staged"] == "new"


async def test_an_earlier_read_counts_beside_a_read_in_the_same_response(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())

    *_, answer = await a_turn(talking, [read_trip()], [read_trip(), change(rooms_of_stay_2(2))])

    assert answer["staged"] == "new"
    assert len(staged(talking, CHANGE)) == 1


def read_in_turn(trips, monkeypatch, *revisions: int) -> None:
    """A `TripsView` answering each read with the next revision given."""
    reads = iter([trip_read(revision=revision) for revision in revisions])

    async def get_trip(customer_id, trip_id, include_plans=False):
        return next(reads)

    monkeypatch.setattr(trips, "get_trip", get_trip)


async def test_a_trip_changed_since_the_turns_read_stages_nothing(talking, trips, monkeypatch):
    """The read answered revision 1, and the call reads revision 2."""
    read_in_turn(trips, monkeypatch, 1, 2)

    _, answer = await a_turn(talking, [read_trip()], [change(rooms_of_stay_2(2))])

    assert answer == refused(
        "trip_changed_since_read", "trip_changed_since_read", reference=REFERENCE
    )
    assert staged(talking, CHANGE) == []


async def test_the_latest_earlier_read_is_the_one_compared(talking, trips, monkeypatch):
    read_in_turn(trips, monkeypatch, 1, 2, 2)

    *_, answer = await a_turn(talking, [read_trip()], [read_trip()], [change(rooms_of_stay_2(2))])

    (request,) = staged(talking, CHANGE)
    assert request["requirements_revision"] == 2
    assert answer["staged"] == "new"


# --- a later call of the turn corrects the change staged and never widens it


def calls_of(talking, name: str) -> list[dict]:
    """Every call of the tool named in Anna's stored run, in order, with its place in the run
    from 1."""
    (run,) = [row for row in talking.messages(ANNA) if row["kind"] == "run"]
    made = [each for step in run["steps"] for each in step["calls"]]
    return [{**each, "place": n} for n, each in enumerate(made, 1) if each["name"] == name]


async def test_a_later_call_stating_the_same_parts_corrected_takes_the_first_calls_place(
    talking, trips
):
    """Both calls replace stay 2: the second, corrected, is the one request staged, and the
    first call is stored as replaced by it."""
    trips.add(ANNA, TRIP_ID, trip_read())

    _, first, second = await a_turn(
        talking,
        [read_trip()],
        [change(rooms_of_stay_2(2), add("wish", "First words."))],
        [change(rooms_of_stay_2(3), add("wish", "Second words."))],
    )

    (request,) = staged(talking, CHANGE)
    assert stated_of(request) == with_items(requirements(), stay_item(2, 10, 14, both(), rooms=3))
    assert request["preferences"] == "Second words."
    assert (first["staged"], second["staged"]) == ("new", "replaced")
    earlier, later = calls_of(talking, "change_trip")
    assert (earlier["replaced_by"], later.get("replaced_by")) == (later["place"], None)


async def test_a_later_call_naming_a_part_in_force_more_stages_nothing(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())

    _, first, answer = await a_turn(
        talking,
        [read_trip()],
        [change(rooms_of_stay_2(2))],
        [change(rooms_of_stay_2(2), remove("stay", 3))],
    )

    assert answer == {
        **refused(
            "change_widened",
            "change_widened",
            reference=REFERENCE,
            staged=sentences.ALL["part.stay"].of(number=2).text,
            outside=sentences.ALL["part.stay"].of(number=3).text,
        ),
        "still_staged": {"reference": first["reference"], "content": first["content"]},
    }
    (request,) = staged(talking, CHANGE)
    assert stated_of(request) == with_items(requirements(), stay_item(2, 10, 14, both(), rooms=2))


async def test_a_later_call_adding_more_parts_of_a_kind_stages_nothing(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())
    later = stay(ANNA, check_in=17, check_out=19)

    first, answer = await a_turn(
        talking,
        [change(add("stay", later))],
        [change(add("stay", later), add("stay", stay(DAVID, check_in=17, check_out=18)))],
    )

    assert answer == {
        **refused(
            "change_widened",
            "change_widened",
            reference=REFERENCE,
            staged=sentences.ALL["added.stay.one"].of().text,
            outside=sentences.ALL["added.stay.one"].of().text,
        ),
        "still_staged": {"reference": first["reference"], "content": first["content"]},
    }
    (request,) = staged(talking, CHANGE)
    assert [item["item"] for item in request["requirements"]["items"]] == [1, 2, 3, 4]


async def test_a_later_call_naming_fewer_parts_passes_and_narrows_what_a_third_may_name(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, trip_read())

    *_, second, third = await a_turn(
        talking,
        [read_trip()],
        [change(rooms_of_stay_2(2), remove("stay", 3))],
        [change(rooms_of_stay_2(2))],
        [change(rooms_of_stay_2(2), remove("stay", 3))],
    )

    assert second["staged"] == "replaced"
    assert third["cause"] == "change_widened"
    (request,) = staged(talking, CHANGE)
    assert stated_of(request) == with_items(requirements(), stay_item(2, 10, 14, both(), rooms=2))


async def test_a_first_call_refused_stages_nothing_and_leaves_the_next_call_a_first(talking, trips):
    """The call mending a refusal is not limited by the call refused."""
    trips.add(ANNA, TRIP_ID, trip_read())

    refused_first, mended = await a_turn(
        talking, [change(remove("stay", 9))], [change(remove("stay", 3), add("wish", "Words."))]
    )

    assert refused_first["cause"] == "no_such_item"
    assert "still_staged" not in refused_first
    assert mended["staged"] == "new"
    (request,) = staged(talking, CHANGE)
    assert stated_of(request) == without(3)


async def test_a_later_call_refused_inside_the_scope_leaves_the_first_request_as_staged(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, trip_read())

    _, answer = await a_turn(
        talking,
        [change(remove("stay", 3), add("wish", "Kept words."))],
        [change(remove("stay", 3), add("wish", "Lost words."), written_by="Zoe")],
    )

    assert answer["cause"] == "writer_not_a_party"
    (request,) = staged(talking, CHANGE)
    assert request["preferences"] == "Kept words."
    assert stated_of(request) == without(3)


def a_read_timing_out_after(trips, monkeypatch, count: int) -> None:
    """A `TripsView` answering the first reads with the trip, and not in time after them."""
    reads = iter([trip_read()] * count)

    async def get_trip(customer_id, trip_id, include_plans=False):
        try:
            return next(reads)
        except StopIteration:
            raise TimeoutError from None

    monkeypatch.setattr(trips, "get_trip", get_trip)


@pytest.mark.parametrize(
    "later, cause",
    [
        (rooms_of_stay_2(0), "contract_error"),
        (rooms_of_stay_2(1), "read_timed_out"),
        (add("wish", "   "), "no_change"),
        (remove("stay", 3), "change_widened"),
    ],
)
async def test_a_later_call_refused_answers_the_change_still_staged_beside_its_refusal(
    talking, trips, monkeypatch, later, cause
):
    """The change staged by the first call stands and is passed on: the refusal of a later call
    says so, naming it as the first call's answer did."""
    a_read_timing_out_after(trips, monkeypatch, 2 if cause == "read_timed_out" else 9)

    _, first, second = await a_turn(
        talking, [read_trip()], [change(rooms_of_stay_2(2))], [change(later)]
    )

    assert second["cause"] == cause
    assert second["still_staged"] == {"reference": first["reference"], "content": first["content"]}
    (request,) = staged(talking, CHANGE)
    assert stated_of(request) == with_items(requirements(), stay_item(2, 10, 14, both(), rooms=2))


async def test_a_later_call_on_an_approved_trip_says_that_the_choice_is_made_again(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read(status="approved"))

    answers = await a_turn(talking, [change(remove("stay", 3))], [change(remove("stay", 3))])

    assert all(answer["content"]["reopens_approved_trip"] for answer in answers)


async def test_a_later_call_replaces_the_first_request_in_its_place(talking, trips):
    """The order of the turn's requests is the order of their first calls."""
    trips.add(ANNA, TRIP_ID, trip_read())
    trips.add(ANNA, OTHER, trip_read(trip_id=OTHER))

    await a_turn(
        talking,
        [change(remove("stay", 3), add("wish", "First words."))],
        [change(remove("stay", 2), trip=trip_reference(OTHER))],
        [change(remove("stay", 3), add("wish", "Words."))],
    )

    requests = staged(talking, CHANGE)
    assert [r["trip_id"] for r in requests] == [TRIP_ID, OTHER]
    assert [r["preferences"] for r in requests] == ["Words.", ""]


async def test_two_change_calls_of_one_response_for_one_trip_stage_one_request(talking, trips):
    """Two calls in one response: the calls run one after the other, the second correcting the
    first."""
    trips.add(ANNA, TRIP_ID, trip_read())

    first, second = await a_turn(
        talking,
        [
            change(remove("stay", 3), add("wish", "First words.")),
            change(remove("stay", 3), add("wish", "Second words.")),
        ],
    )

    (request,) = staged(talking, CHANGE)
    assert request["preferences"] == "Second words."
    assert (first["staged"], second["staged"]) == ("new", "replaced")


async def test_two_changes_for_two_trips_in_one_message_stage_two_requests(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())
    trips.add(ANNA, OTHER, trip_read(trip_id=OTHER))

    await a_turn(
        talking,
        [change(remove("stay", 2)), change(remove("stay", 3), trip=trip_reference(OTHER))],
    )

    requests = staged(talking, CHANGE)
    assert [r["trip_id"] for r in requests] == [TRIP_ID, OTHER]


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
    operations = [add("stay", stay(ANNA, check_in=17, check_out=19))]
    if said is not None:
        operations.append(add("wish", said))

    (answer,) = await a_turn(talking, [change(*operations)])

    (request,) = staged(talking, CHANGE)
    assert request["preferences"] == sent
    assert request["withdrawn_wishes"] == []
    assert answer["content"]["wishes_added"] is (said is not None)
    for held in IN_FORCE:
        assert held.words not in json.dumps(request)


async def test_the_words_added_are_sent_one_a_line_and_the_wishes_removed_by_their_ids(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, trip_read(wishes=IN_FORCE))

    (answer,) = await a_turn(
        talking,
        [change(add("wish", "First words."), remove("wish", "w2"), add("wish", " Second. "))],
    )

    (request,) = staged(talking, CHANGE)
    assert request["preferences"] == "First words.\nSecond."
    assert request["withdrawn_wishes"] == ["w2"]
    assert (answer["content"]["wishes_added"], answer["content"]["wishes_removed"]) == (
        True,
        ["w2"],
    )
    assert "First words." not in json.dumps(answer)


def lea_numbered_4() -> TripRequirements:
    """Anna (party 1) on every item, and Lea (party 4) beside her on stay 3: parties 2 and 3
    left in earlier changes."""
    lea = Party(party=4, name="Lea", adults=1, children=[])
    stated = requirements()
    return stated.model_copy(
        update={
            "parties": [ANNA_PARTY, lea],
            "items": [
                item.model_copy(update={"parties": both(ANNA, 4) if item.item == 3 else both(ANNA)})
                for item in stated.items
            ],
        }
    )


@pytest.mark.parametrize(
    "operations,writer,number",
    [
        ([], "Lea", 4),
        ([], "  lEA ", 4),
        ([], None, None),
        ([add("party", party("Mia")), add("stay", stay(added=["Mia"]))], "Mia", 5),
        ([remove("party", 4), remove("stay", 3)], "Lea", 4),
    ],
    ids=["a party in force", "another case", "null", "a party added", "a party removed"],
)
async def test_change_trip_numbers_the_party_writing_against_the_trip_as_read(
    talking, trips, operations, writer, number
):
    """A party of the trip by its number as `TripsView` returned it; a party added by the
    call by the number given to it; null; a party removed by the call by its earlier number,
    accepted by Booking as a party in force before the change."""
    trips.add(ANNA, TRIP_ID, trip_read(stated=lea_numbered_4(), next_party=5))

    await a_turn(talking, [change(add("wish", "Some words."), *operations, written_by=writer)])

    (request,) = staged(talking, CHANGE)
    assert request.get("written_by") == number


async def test_change_trip_naming_no_party_as_writing_stages_nothing(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())

    (answer,) = await a_turn(talking, [change(add("wish", "Some words."), written_by="Zoe")])

    assert answer == refused("writer_not_a_party", "writer_not_a_party", name="Zoe")
    assert staged(talking, CHANGE) == []


async def test_a_change_leaving_out_written_by_is_sent_back_before_the_tool_runs(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())
    made = call(
        "change_trip",
        trip_reference=REFERENCE,
        reason="As the customer asked.",
        operations=[add("wish", "Some words.")],
    )

    await a_turn(talking, [made])

    assert staged(talking, CHANGE) == []
    assert trips.calls == []
    (stored,) = calls_of(talking, "change_trip")
    assert stored["sent_back"] == "schema_refused"


# The pieces of a journey, each a required field of both trip tools.
PIECES = ("origin", "destination", "departure_date")


@pytest.mark.parametrize("piece", PIECES)
async def test_a_journey_added_by_a_change_missing_a_piece_is_sent_back_before_the_tool_runs(
    talking, trips, piece
):
    """The call is that of the flights added in `EACH_OPERATION_ALONE`, staged where whole."""
    trips.add(ANNA, TRIP_ID, trip_read())
    left_out = {key: value for key, value in journey("LIS", "OPO", 13).items() if key != piece}

    await a_turn(talking, [read_trip()], [change(add("flights", flights(ANNA, journeys=[left_out])))])

    assert staged(talking, CHANGE) == []
    (stored,) = calls_of(talking, "change_trip")
    assert stored["sent_back"] == "schema_refused"


@pytest.mark.parametrize("piece", PIECES)
async def test_a_journey_of_a_new_trip_missing_a_piece_is_sent_back_before_the_tool_runs(
    talking, piece
):
    left_out = {key: value for key, value in journey("LIS", "OPO", 13).items() if key != piece}
    opened = call(
        "request_trip",
        budgets=[],
        parties=[party("Anna")],
        journeys=journeys_made("Anna", journeys=[left_out]),
    )

    await a_turn(talking, [opened])

    assert staged(talking, REQUESTED) == []
    (stored,) = calls_of(talking, "request_trip")
    assert stored["sent_back"] == "schema_refused"


# The pieces of a stay, its city and its nights, each a required field of both trip tools.
STAY_PIECES = ("city", "check_in", "check_out")


@pytest.mark.parametrize("piece", STAY_PIECES)
async def test_a_stay_of_a_new_trip_missing_a_piece_is_sent_back_before_the_tool_runs(
    talking, piece
):
    left_out = {key: value for key, value in stay("Anna").items() if key != piece}

    await a_turn(talking, [call(
        "request_trip", budgets=[], parties=[party("Anna")], stays=[left_out])]
    )

    assert staged(talking, REQUESTED) == []
    (stored,) = calls_of(talking, "request_trip")
    assert stored["sent_back"] == "schema_refused"


@pytest.mark.parametrize("piece", STAY_PIECES)
async def test_a_stay_added_by_a_change_missing_a_piece_is_sent_back_before_the_tool_runs(
    talking, trips, piece
):
    """The call is that of the stay added in `EACH_OPERATION_ALONE`, staged where whole."""
    trips.add(ANNA, TRIP_ID, trip_read())
    whole = stay(ANNA, city="OPO", check_in=17, check_out=18)
    left_out = {key: value for key, value in whole.items() if key != piece}

    await a_turn(talking, [read_trip()], [change(add("stay", left_out))])

    assert staged(talking, CHANGE) == []
    (stored,) = calls_of(talking, "change_trip")
    assert stored["sent_back"] == "schema_refused"


def test_a_journeys_pieces_are_required_by_both_trip_tools_as_sent():
    for tool, entry in (("change_trip", "Journey"), ("request_trip", "JourneyStated")):
        assert set(PIECES) <= set(schemas()[tool]["$defs"][entry]["required"]), tool


async def test_removing_the_only_party_with_its_item_returns_the_contract_error(talking, trips):
    stated = TripRequirements(parties=[ANNA_PARTY], items=[flights_item(1, both(ANNA))], budgets=[])
    trips.add(ANNA, TRIP_ID, trip_read(stated=stated))

    (answer,) = await a_turn(talking, [change(remove("party", ANNA), remove("flights", 1))])

    assert contract_found(answer).startswith("parties: ")
    assert staged(talking, CHANGE) == []


# --- the flights items computed from the journeys


def chained(count: int, first: int = 10) -> list[dict]:
    """`count` journeys from city to city, a day apart from `first`, the last ending elsewhere
    than the first starts, and a long stop before the last."""
    cities = ["NYC", "LIS", "MAD", "BCN", "ROM", "PAR", "BER", "AMS", "VIE", "PRG", "BUD"]
    days = [first + n for n in range(count - 1)] + [first + count + 3]
    return [journey(cities[n], cities[n + 1], day) for n, day in enumerate(days)]


PAST = planning.MOST_JOURNEYS + 1  # the first count of journeys past the limit


async def test_request_trip_splits_journeys_over_the_limit_and_says_so(talking):
    every = journeys_made("Anna", journeys=chained(PAST))
    opened = call("request_trip", budgets=[], parties=[party("Anna")], journeys=every)

    (answer,) = await a_turn(talking, [opened])

    (request,) = staged(talking, REQUESTED)
    assert [len(item.wanted.journeys) for item in stated_of(request).items] == [PAST - 1, 1]
    assert answer["content"]["split_at_limit"] == [
        {"items": [1, 2], "most_journeys": planning.MOST_JOURNEYS}
    ]


@pytest.mark.parametrize("most", [3, 7])
async def test_the_answer_says_the_limit_read_at_the_call(talking, monkeypatch, most):
    """With the contract's limit patched, one journey past it is staged as two items, and the
    answer's split names the limit patched."""
    monkeypatch.setattr(planning, "MOST_JOURNEYS", most)
    every = journeys_made("Anna", journeys=chained(most + 1))
    opened = call("request_trip", budgets=[], parties=[party("Anna")], journeys=every)

    (answer,) = await a_turn(talking, [opened])

    (request,) = staged(talking, REQUESTED)
    assert [len(item.wanted.journeys) for item in stated_of(request).items] == [most, 1]
    assert answer["content"]["split_at_limit"] == [{"items": [1, 2], "most_journeys": most}]


async def test_request_trip_buys_the_journeys_together_as_the_groups_asked(talking):
    """Anna's two journeys are bought apart, as asked, and the second group is priced alone."""
    usd = {"currency": "USD", "at_most": {"amount": "400", "firm": True}}
    opened = call(
        "request_trip",
        budgets=[],
        parties=[party("Anna")],
        journeys=journeys_made("Anna"),
        bought_together=[{"journeys": [1], "one_booking": True},
                         {"journeys": [2], "one_booking": True, "budget": usd}],
    )

    (answer,) = await a_turn(talking, [opened])

    (request,) = staged(talking, REQUESTED)
    stated = stated_of(request)
    assert [len(item.wanted.journeys) for item in stated.items] == [1, 1]
    (priced,) = stated.budgets
    assert priced.covers.items == [2]
    assert answer["content"]["split_at_limit"] == []


async def test_change_trip_splits_journeys_added_over_the_limit_and_says_so(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())

    (answer,) = await a_turn(
        talking, [change(add("flights", flights(ANNA, journeys=chained(PAST, 20))))]
    )

    (request,) = staged(talking, CHANGE)
    added = stated_of(request).items[3:]
    assert [(item.item, len(item.wanted.journeys)) for item in added] == [(4, PAST - 1), (5, 1)]
    assert answer["content"]["split_at_limit"] == [
        {"items": [4, 5], "most_journeys": planning.MOST_JOURNEYS}
    ]


def capturing(monkeypatch) -> list[dict]:
    """Every call of the Front Desk's model to LiteLLM, its arguments as sent, each passed on."""
    calls: list[dict] = []
    passed_on = model.litellm.acompletion

    async def acompletion(**arguments):
        calls.append(copy.deepcopy(arguments))
        return await passed_on(**arguments)

    monkeypatch.setattr(model.litellm, "acompletion", acompletion)
    return calls


async def test_the_tool_definitions_as_sent_are_the_same_whatever_the_limit(talking, monkeypatch):
    """With the contract's limit patched to 3, then to 7, the definitions sent are byte-equal,
    and none states the limit by its digit or its word. A trip reference's six letters and digits
    hold "six" for another meaning, so the first count past the limit is not looked for."""
    calls = capturing(monkeypatch)
    scripted.script(scripted.says("Noted.", times=2))
    for most, said in ((3, "chat-1"), (7, "chat-2")):
        monkeypatch.setattr(planning, "MOST_JOURNEYS", most)
        await talking.say(ANNA, SAID, said)
        await talking.settled()

    first, *_, last = [json.dumps(each["tools"], sort_keys=True) for each in calls]
    assert first == last
    sent = json.loads(first)
    assert {tool["function"]["name"] for tool in sent} == set(agent.tools.tools)
    stating = [tool["function"]["name"] for tool in sent
               if re.search(r"\b(5|five)\b", json.dumps(tool), re.IGNORECASE)]  # fmt: skip
    assert stating == []


# --- a stay's ends tied to journeys


def windowed_stay(*parties: str | int, **window: int) -> dict:
    """A stay in Lisbon from 10 to 14 March, with the window given."""
    return {**stay(*parties), **window}


@pytest.mark.parametrize("window", [1, 0])
async def test_a_new_trip_stating_a_window_at_a_tied_end_stages_nothing(talking, window):
    """The stay's check-in is tied to the flight to Lisbon on its first night's day; a window of
    0 days states none."""
    opened = call(
        "request_trip",
        budgets=[],
        parties=[party("Anna")],
        journeys=journeys_made("Anna"),
        stays=[windowed_stay("Anna", check_in_days_before=window)],
    )

    (answer,) = await a_turn(talking, [opened])

    if window:
        assert answer == refused(
            "stay_window_at_tied_end", "stay_window_at_tied_end", stay="LIS", end="check_in"
        )
        assert staged(talking, REQUESTED) == []
    else:
        assert answer["staged"] == "new"


@pytest.mark.parametrize("window", [1, 0])
async def test_a_change_stating_a_window_at_a_tied_end_stages_nothing(talking, trips, window):
    trips.add(ANNA, TRIP_ID, trip_read())
    added = add("stay", windowed_stay(ANNA, check_in_days_after=window))

    (answer,) = await a_turn(talking, [change(added)])

    if window:
        assert answer == refused(
            "stay_window_at_tied_end", "stay_window_at_tied_end", stay="LIS", end="check_in"
        )
        assert staged(talking, CHANGE) == []
    else:
        assert answer["staged"] == "new"


async def test_a_stay_in_force_stating_a_window_at_a_tied_end_is_named_by_number(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())
    windowed = replace(
        "stay", 3, {**shown_part("stays", 3), "check_out_days_before": 1, "rooms": 2}
    )

    _, answer = await a_turn(talking, [read_trip()], [change(windowed)])

    assert answer == refused(
        "stay_window_at_tied_end", "stay_window_at_tied_end", stay=3, end="check_out"
    )
    assert staged(talking, CHANGE) == []


async def test_a_change_moving_a_journey_onto_a_windowed_end_stages_nothing(talking, trips):
    """Stay 3 may check in a day early, its check-in tied to no journey, until the flight to
    Lisbon moves to its check-in day."""
    stated = requirements()
    windowed = stated.items[2].wanted.model_copy(update={"earliest_check_in": d(13)})
    stated.items[2] = stated.items[2].model_copy(update={"wanted": windowed})
    read = trip_read(stated=stated)
    trips.add(ANNA, TRIP_ID, read)
    moved = shown_part("flights", 1, read)
    moved["journeys"][0]["departure_date"] = d(14).isoformat()

    _, answer = await a_turn(talking, [read_trip()], [change(replace("flights", 1, moved))])

    assert answer == refused(
        "stay_window_at_tied_end", "stay_window_at_tied_end", stay=3, end="check_in"
    )
    assert staged(talking, CHANGE) == []


async def test_a_stays_end_tied_to_either_of_two_journeys_is_left_to_the_booking_agent(talking):
    """Two flights of Anna's leave on the stay's check-in day: the Booking agent answers which
    is the stay's, so the Front Desk refuses nothing and raises nothing."""
    both_ways = [journey("NYC", "LIS", 10), journey("NYC", "OPO", 10)]
    opened = call(
        "request_trip",
        budgets=[],
        parties=[party("Anna")],
        journeys=journeys_made("Anna", journeys=both_ways),
        stays=[windowed_stay("Anna", check_in_days_before=1)],
    )

    (answer,) = await a_turn(talking, [opened])

    assert answer["staged"] == "new"
    (request,) = staged(talking, REQUESTED)
    assert stated_of(request).items[1].wanted.earliest_check_in == d(9)


# --- the answer of a change


async def test_a_changes_answer_holds_the_difference_and_no_key_of_the_lists(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())

    (answer,) = await a_turn(talking, [change(remove("stay", 3))])

    assert set(answer["content"]) == {
        "added",
        "replaced",
        "removed",
        "no_difference",
        "party_names",
        "wishes_added",
        "wishes_removed",
        "reopens_approved_trip",
        "split_at_limit",
        "rooms_filled",
        "coverage_followed",
    }
    assert answer["content"]["split_at_limit"] == []


# --- the content of a request: every stay states its rooms (design 06, What a staging tool
# answers), and a stay written by a call holds them: as stated, or one room for one adult


def stay_shown(number: int, check_in: int, check_out: int, rooms, *parties: int) -> dict:
    """A stay in the form shown: every field stated, the rooms null where none is."""
    return {
        "stay": number,
        "parties": list(parties),
        "own_dates": [],
        "city": "LIS",
        "check_in": d(check_in).isoformat(),
        "check_out": d(check_out).isoformat(),
        "check_in_days_before": 0,
        "check_in_days_after": 0,
        "check_out_days_before": 0,
        "check_out_days_after": 0,
        "rooms": rooms,
    }


async def test_a_new_trips_content_states_each_stays_rooms_stated_or_one_for_one_adult(talking):
    opened = call(
        "request_trip",
        budgets=[],
        parties=[party("Anna"), party("David")],
        journeys=journeys_made("Anna", "David"),
        stays=[stay("Anna", "David", rooms=2), stay("Anna", check_in=14, check_out=17, rooms=None)],
    )

    (answer,) = await a_turn(talking, [opened])

    assert answer["content"]["stays"] == [
        stay_shown(2, 10, 14, 2, ANNA, DAVID),
        stay_shown(3, 14, 17, 1, ANNA),
    ]
    (flown,) = answer["content"]["flights"]
    assert "rooms" not in flown


async def test_the_stays_added_by_a_change_state_their_rooms_stated_or_one_for_one_adult(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, trip_read())

    (answer,) = await a_turn(
        talking,
        [
            change(
                add("stay", stay(ANNA, check_in=17, check_out=19, rooms=None)),
                add("stay", stay(DAVID, check_in=17, check_out=18, rooms=2)),
            )
        ],
    )

    assert answer["content"]["added"] == [
        stay_shown(4, 17, 19, 1, ANNA),
        stay_shown(5, 17, 18, 2, DAVID),
    ]


async def test_the_stays_leaving_with_a_change_state_their_rooms_the_number_or_null(talking, trips):
    """Item 2 holds no rooms and item 3 holds two."""
    held = with_items(requirements(), stay_item(3, 14, 17, both(), rooms=2))
    trips.add(ANNA, TRIP_ID, trip_read(stated=held))

    (answer,) = await a_turn(talking, [change(remove("stay", 2), remove("stay", 3))])

    assert answer["content"]["removed"] == [
        stay_shown(2, 10, 14, None, ANNA, DAVID),
        stay_shown(3, 14, 17, 2, ANNA, DAVID),
    ]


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
        change(remove("stay", 3)),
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


EACH_OPERATION_ALONE = {
    "a party added": [add("party", party("Lea")), add("stay", stay(added=["Lea"]))],
    "a party replaced": [replace("party", ANNA, {**shown_part("parties", ANNA), "adults": 2})],
    "a party removed": [remove("party", DAVID), *(replace(kind, n, {**shown_part(section, n), "parties": [ANNA]}) for kind, section, n in (("flights", "flights", 1), ("stay", "stays", 2), ("stay", "stays", 3)))],
    "flights added": [add("flights", flights(ANNA, journeys=[journey("LIS", "OPO", 13)]))],
    "flights replaced": [replace("flights", 1, {**shown_part("flights", 1), "parties": [DAVID]})],
    "flights removed": [remove("flights", 1)],
    "a stay added": [add("stay", stay(ANNA, city="OPO", check_in=17, check_out=18))],
    "a stay replaced": [replace("stay", 3, {**shown_part("stays", 3), "check_in_days_after": 1, "rooms": 2})],
    "a stay removed": [remove("stay", 3)],
    "a budget added": [add("budget", {"target": "stays", "currency": "USD", "at_most": {"amount": "900", "firm": True}})],
    "a budget on items added": [add("items_budget", {"items": [2], "currency": "USD", "at_least": {"amount": "100", "firm": False}})],
    "a wish added": [add("wish", "A word or two.")],
    "a wish removed": [remove("wish", "w1")],
}  # fmt: skip


@pytest.mark.parametrize(
    "operations", EACH_OPERATION_ALONE.values(), ids=list(EACH_OPERATION_ALONE)
)
@pytest.mark.parametrize("writer", [None, "David"])
async def test_each_operation_stages_a_request_valid_on_the_committed_contract(
    talking, trips, operations, writer
):
    """Every verb on every kind, each after a read of the trip."""
    trips.add(ANNA, TRIP_ID, trip_read(wishes=IN_FORCE))

    _, answer = await a_turn(talking, [read_trip()], [change(*operations, written_by=writer)])

    assert answer["staged"] == "new", answer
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


def described(node, path: tuple = ()) -> list[tuple[tuple, str]]:
    """Every description in a schema, at any depth, with the path of keys leading to it."""
    if isinstance(node, dict):
        found = [(path, node["description"])] if isinstance(node.get("description"), str) else []
        return found + [
            each for key, value in node.items() for each in described(value, (*path, key))
        ]
    if isinstance(node, list):
        return [each for at, value in enumerate(node) for each in described(value, (*path, at))]
    return []


def descriptions(node) -> list[str]:
    """Every description in a schema, at any depth."""
    return [text for _, text in described(node)]


def referring(node, path: tuple = ()) -> list[tuple[tuple, str]]:
    """Every reference to a definition in a schema, at any depth, with the path leading to it."""
    if isinstance(node, dict):
        found = [(path, node["$ref"])] if isinstance(node.get("$ref"), str) else []
        return found + [
            each for key, value in node.items() for each in referring(value, (*path, key))
        ]
    if isinstance(node, list):
        return [each for at, value in enumerate(node) for each in referring(value, (*path, at))]
    return []


def property_names(node) -> list[str]:
    if isinstance(node, dict):
        names = list(node.get("properties", {})) if isinstance(node.get("properties"), dict) else []
        return names + [name for value in node.values() for name in property_names(value)]
    if isinstance(node, list):
        return [name for value in node for name in property_names(value)]
    return []


def test_only_an_operation_removing_a_wish_takes_its_id_and_no_tool_takes_a_withdrawn_id():
    """A wish taken back is removed by its id, under the verb remove of a change: no other field
    of any tool takes a wish's id, and none takes the wishes withdrawn."""
    taking_a_wish_id = [
        (name, path)
        for name, schema in schemas().items()
        for path, text in described(schema)
        if re.search(r"\bids?\b", text) and "wish" in text.lower()
    ]
    assert taking_a_wish_id == [("change_trip", ("$defs", "Remove", "properties", "wish"))]
    removing = [
        (name, path)
        for name, schema in schemas().items()
        for path, ref in referring(schema)
        if ref == "#/$defs/Remove"
    ]
    assert removing == [("change_trip", ("$defs", "Operation", "properties", "remove", "anyOf", 0))]
    for name, schema in schemas().items():
        assert "withdrawn_wishes" not in property_names(schema), name


def test_the_words_and_the_writer_of_a_new_trip_are_each_a_string_or_null_by_default():
    properties = schemas()["request_trip"]["properties"]
    for name in ("wishes", "written_by"):
        assert properties[name]["anyOf"] == [{"type": "string"}, {"type": "null"}]
        assert properties[name]["default"] is None


def test_a_change_states_its_writer_in_every_call_a_string_or_null():
    """A default would state a fact: that the customer is on no party of the trip."""
    schema = schemas()["change_trip"]
    written_by = schema["properties"]["written_by"]
    assert written_by["anyOf"] == [{"type": "string"}, {"type": "null"}]
    assert "default" not in written_by
    assert set(schema["required"]) == {"trip_reference", "reason", "operations", "written_by"}
    assert set(schema["properties"]) == set(schema["required"])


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
        talking, [taken()], [change(remove("stay", 3), add("wish", "Late dinners."))]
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
        talking, [change(remove("stay", 3), add("wish", "Late dinners."))], [taken()]
    )

    (request,) = staged(talking, CHANGE)
    assert request["preferences"] == "Late dinners." and request["withdrawn_wishes"] == []
    assert stated_of(request) == without(3)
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
        [change(remove("stay", 3), add("wish", "Words."), trip=trip_reference(OTHER))],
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

    answers = await a_turn(talking, [change(add("wish", "Flights after ten."))], [rejected()])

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
        (change(add("wish", "Flights after ten.")), [{"part": "wishes"}]),
        (change(remove("stay", 3)), [{"part": "changes"}]),
        (
            change(remove("stay", 3), remove("wish", "w1")),
            [{"part": "changes"}, {"part": "wishes"}],
        ),
        (change(add("wish", "   ")), []),
        (change(remove("stay", 3), add("wish", "")), [{"part": "changes"}]),
        (change(add("wish", " "), add("wish", "Flights after ten.")), [{"part": "wishes"}]),
        (taken(), [{"part": "suggestion", "suggestion": 1}]),
    ],
)
async def test_a_change_after_a_rejection_of_its_trip_stages_the_rejection_alone(
    talking, trips, second, not_sent
):
    """The rejection stands, the change call stages nothing, and its answer names the
    rejection staged and the part not sent, to be said again. A wish's words are read with the
    spaces at their ends cut, and a wish of no words is no part not sent."""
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
    calls = [[rejected()], [change(add("wish", "Words."), trip=trip_reference(OTHER))]]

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
        earliest=1, count=1, channel="chat", form=FORMS["chat"],
    )  # fmt: skip


# The scope of a change staged: one wish added.
SCOPE = operations.Scope(parts={}, added={"wish": 1})


def scope_of(kind: str) -> operations.Scope | None:
    return SCOPE if kind == "trip_change" else None


def test_the_table_names_what_every_pair_of_requests_for_one_trip_does():
    assert set(typing.get_args(agent.TripRequest)) == set(PER_TRIP)
    assert set(agent.AFTER) == set(itertools.product(PER_TRIP, PER_TRIP))
    replaced = {pair for pair, does in agent.AFTER.items() if does == "replaced"}
    assert replaced == {("trip_change", "trip_change")}
    assert set(agent.AFTER.values()) == {"replaced", "nothing"}


@pytest.mark.parametrize(
    "earlier, later",
    [pair for pair in itertools.product(PER_TRIP, PER_TRIP) if pair != ("trip_change",) * 2],
)
def test_staging_a_request_for_a_trip_refused_by_the_table_raises(earlier, later):
    """Whatever tool stages it: the rule is held where a request is staged."""
    turn = a_turn_of_its_own()
    turn.stage(SimpleNamespace(trip_id=7), earlier, call="c1", content={}, scope=scope_of(earlier))
    turn.stage(SimpleNamespace(trip_id=8), later, call="c2", content={}, scope=scope_of(later))

    assert turn.claim(7, later) == "nothing"
    with pytest.raises(ValueError, match="trip 7"):
        turn.stage(SimpleNamespace(trip_id=7), later, call="c3", content={}, scope=scope_of(later))
    assert len(turn.staged) == 2


def test_a_change_staged_after_a_change_of_its_trip_takes_its_place():
    turn = a_turn_of_its_own()
    support, first, second = (
        SimpleNamespace(trip_id=None),
        SimpleNamespace(trip_id=7),
        SimpleNamespace(trip_id=7),
    )
    narrower = operations.Scope(parts={}, added={})
    turn.stage(support, "help", content={"trip": None})
    turn.stage(first, "trip_change", call="c1", content={"a": 1}, scope=SCOPE)
    assert turn.claim(7, "trip_change") == "replaced"

    turn.stage(second, "trip_change", call="c2", content={"a": 2}, scope=narrower)

    assert [each.request for each in turn.staged] == [support, second]
    assert [each.content for each in turn.staged] == [{"trip": None}, {"a": 2}]
    assert turn.replaced == {"c1": "c2"}
    assert (turn.for_trip[7].content, turn.for_trip[7].scope) == ({"a": 2}, narrower)


@pytest.mark.parametrize("kind", ["new_trip", "ideas", "help", "choice"])
def test_a_staging_tool_s_request_is_staged_with_its_content_and_the_selection_s_with_none(kind):
    """The record of what was sent is written from the content a staging tool staged."""
    turn = a_turn_of_its_own()
    wrong = {} if kind == "choice" else None

    with pytest.raises(TypeError):
        turn.stage(SimpleNamespace(trip_id=None), kind, content=wrong)

    assert turn.staged == []


@pytest.mark.parametrize("kind", PER_TRIP)
def test_a_change_is_staged_with_its_scope_and_no_other_request_is(kind):
    """The scope of a change bounds a later call of the turn."""
    turn = a_turn_of_its_own()
    wrong = None if kind == "trip_change" else SCOPE

    with pytest.raises(TypeError):
        turn.stage(SimpleNamespace(trip_id=7), kind, call="c1", content={}, scope=wrong)

    assert turn.staged == [] and turn.for_trip == {}


# --- the largest calls


def test_the_largest_trip_calls_stay_far_below_the_output_limit():
    """A call opening a trip of four parties, eight journeys bought in two groups of four, each
    journey with a window and each group with a limit, and four stays, each with a limit, with
    long words; and a change stating every kind of operation, many of them. Each call is
    validated as its tool's parameters, then measured at the worst figure of design 04, 0.478
    tokens a character."""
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
        "journeys": journeys_made(*names, journeys=many_journeys) * 2,
        "bought_together": [
            {"journeys": [1, 2, 3, 4], "one_booking": True, "budget": limit_stated},
            {"journeys": [5, 6, 7, 8], "one_booking": True, "budget": limit_stated},
        ],
        "stays": [{**stay(*names, rooms=3), "budget": limit_stated} for _ in range(4)],
        "budgets": [{"target": t, **limit_stated} for t in ("everything", "flights", "stays")],
        "wishes": long_words,
        "written_by": "Anna",
    }
    whole_stay = {key: value for key, value in opening["stays"][0].items() if key != "budget"}
    whole_stay |= {
        "own_dates": [],
        "check_in_days_before": 1,
        "check_in_days_after": 1,
        "check_out_days_before": 1,
        "check_out_days_after": 1,
    }
    whole_flights = {"parties": [1, 2, 3, 4], "journeys": many_journeys}
    flights_added = {**flights(1, 2, journeys=many_journeys, added=names), "budget": limit_stated}
    changing = {
        "trip_reference": REFERENCE,
        "reason": long_words,
        "operations": [
            *(add("party", party(n, adults=2, children=[4, 9])) for n in names),
            *(add("flights", flights_added) for _ in range(2)),
            *(add("stay", {**each, "parties": [1, 2], "parties_added": names})
              for each in opening["stays"]),
            *(replace("flights", n, whole_flights) for n in range(1, 3)),
            *(replace("stay", n, {**whole_stay, "parties": [1, 2, 3, 4]}) for n in range(3, 7)),
            *(add("budget", each) for each in opening["budgets"]),
            *({"replace": {"items_budget": {"items": [n, n + 1], "with": limit_stated}}}
              for n in range(1, 6)),
            add("wish", long_words),
        ],
        "written_by": "Anna",
    }  # fmt: skip
    for tool, arguments in ((agent.request_trip, opening), (agent.change_trip, changing)):
        validated(tool, arguments)
        size = len(json.dumps(arguments))
        assert size * 0.478 < model.OUTPUT_TOKENS / 2, size


def validated(tool, arguments: dict) -> None:
    """Each argument of a call validated as the tool's parameter of its name, so a call of an
    earlier shape fails here and is never measured."""
    parameters = typing.get_type_hints(tool)
    assert set(arguments) <= set(parameters) - {"ctx", "return"}, sorted(arguments)
    for name, value in arguments.items():
        TypeAdapter(parameters[name]).validate_python(value)
