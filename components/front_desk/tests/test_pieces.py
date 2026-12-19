"""The pieces of a call not known (design 06, Asking, refusing and showing): a stay's rooms, a
child's age, a limit's currency and a new trip's budgets each take null for "not known".

- each piece stated as null in a part written by the call is refused (`piece_unknown`), one
  refusal naming every such piece, before anything of the call is composed;
- `budgets` null is refused only where the call states no budget anywhere, since a budget on a
  stay or on a group answers the question; an empty list is the customer's word that there is
  none;
- a stay written by a call holds its rooms: the rooms stated; one room, written by code, where
  the adults staying number one, children not counted; and a refusal where more adults stay and
  the call states none, a replacement of a stay's dates alone among them;
- a change reads and writes nothing of a part named by none of its operations: a stay of several
  adults holding no rooms, named by no operation, stays exactly as it is, and so does every other
  part;
- each of the four is a required field of the tools as sent, null among its values, so a call
  leaving `budgets` out is sent back before the tool runs.

A whole call is composed with the Front Desk's own functions; a call of the tool runs in a turn.
The trip of a change is that of `trips_read`: Anna (1) and David (2), one adult each, their
flights (1), and two stays in Lisbon for both of them, holding no rooms (2 and 3).
"""

from datetime import date

import pytest
from conftest import ANNA, DAVID
from facts import d, items, kinds, requirements
from front_desk import notifications, operations, sentences
from front_desk import requirements as composing
from front_desk.requirements import Refused
from scripted import call
from test_trip_tools import REQUESTED, a_turn, calls_of, schemas, staged
from travel_agency.events.booking import Participation, TripRequirements
from trips_read import budget, limit, trip_read

TODAY = date(2027, 2, 1)
USD_900 = {"currency": "USD", "at_most": {"amount": "900", "firm": True}, "at_least": None}
NO_CURRENCY = {**USD_900, "currency": None}


# --- the arguments of a call, as a model writes them


def party(name: str, adults: int = 1, children=()) -> dict:
    return {"name": name, "adults": adults, "children": list(children), "infants_held": 0}


def stay(*parties, rooms, city: str = "LIS", check_in: int = 10, check_out: int = 14, **more):
    """A stay: its parties by name on a new trip, by number in a change; its rooms always
    stated, a number or null."""
    return {
        "parties": list(parties),
        "city": city,
        "check_in": d(check_in).isoformat(),
        "check_out": d(check_out).isoformat(),
        "rooms": rooms,
        **more,
    }


def journey(origin: str, destination: str, day: int, *parties: str) -> dict:
    return {"origin": origin, "destination": destination, "departure_date": d(day).isoformat(),
            "parties": list(parties)}  # fmt: skip


def opened(parties, stays=(), journeys=(), groups=(), budgets=()) -> composing.Opened:
    """A new trip composed as `request_trip` composes it; `budgets` None states that the words
    have not said whether there is a budget."""
    return composing.opened(
        [composing.PartyStated.model_validate(each) for each in parties],
        [composing.JourneyStated.model_validate(each) for each in journeys],
        [composing.FlightsGroup.model_validate(each) for each in groups],
        [composing.StayStated.model_validate(each) for each in stays],
        None if budgets is None else [composing.BudgetStated.model_validate(b) for b in budgets],
        None,
        TODAY,
    )


def changed(read: dict, *stated: dict) -> operations.Changed:
    named = operations.read([operations.Operation.model_validate(each) for each in stated])
    return operations.changed(operations.start(read), named, "Anna", TODAY)


def piece(kind: str, /, **values) -> sentences.Said:
    return sentences.ALL[f"piece.{kind}"].of(**values)


def a_new_stay(city: str, check_in: int, check_out: int) -> sentences.Said:
    """A stay of the call, not yet numbered, as a refusal names it: by its city and dates."""
    return sentences.ALL["listed.stay"].of(city=city, check_in=d(check_in), check_out=d(check_out))


def stay_in_force(number: int) -> sentences.Said:
    return sentences.ALL["part.stay"].of(number=number)


def unknown(*pieces: sentences.Said) -> tuple[str, str]:
    """The refusal naming the pieces given, in their order: its cause and its sentence."""
    named = notifications.joined([each.text for each in pieces])
    return "piece_unknown", sentences.ALL["piece_unknown"].of(pieces=named).text


def refusal_of(compose) -> tuple[str, str]:
    with pytest.raises(Refused) as refused:
        compose()
    return refused.value.cause, refused.value.said.text


def rooms_of(stated: TripRequirements) -> dict[int, int | None]:
    return {item.item: item.wanted.rooms for item in stated.items if item.wanted.kind == "stay"}


# --- a new trip: each piece, alone and together


@pytest.mark.parametrize(
    "arguments, pieces",
    [
        ({"parties": [party("Anna", adults=2)], "stays": [stay("Anna", rooms=None)]},
         [piece("rooms", stay=a_new_stay("LIS", 10, 14))]),
        ({"parties": [party("Anna", children=[7, None])], "stays": [stay("Anna", rooms=1)]},
         [piece("child_age", name="Anna")]),
        ({"parties": [party("Anna")], "stays": [stay("Anna", rooms=1)],
          "budgets": [{"target": "everything", **NO_CURRENCY}]},
         [piece("currency")]),
        ({"parties": [party("Anna")], "stays": [stay("Anna", rooms=1, budget=NO_CURRENCY)]},
         [piece("currency")]),
        ({"parties": [party("Anna")], "journeys": [journey("NYC", "LIS", 10, "Anna")],
          "groups": [{"journeys": [1], "one_booking": False, "budget": NO_CURRENCY}]},
         [piece("currency")]),
        ({"parties": [party("Anna")], "stays": [stay("Anna", rooms=1)], "budgets": None},
         [piece("budget")]),
    ],
    ids=["rooms", "child_age", "currency of a target", "currency of a stay",
         "currency of a group", "budget"],
)  # fmt: skip
def test_each_piece_not_known_in_a_new_trip_is_refused_alone(arguments, pieces):
    assert refusal_of(lambda: opened(**arguments)) == unknown(*pieces)


def test_every_piece_not_known_in_a_new_trip_is_named_in_one_refusal():
    """A budget answers the question of a budget, its currency known or not, so a call naming
    the budget not known names no currency not known: the four pieces are refused in two calls,
    each naming three. The pieces are named parties first, then stays, then the currency, then
    the budget."""
    parties = [party("Anna", adults=2, children=[None]), party("David", children=[4, None])]
    stays = [stay("Anna", rooms=None), stay("David", rooms=None, city="OPO", check_in=14,
                                             check_out=17)]  # fmt: skip
    every = [piece("child_age", name="Anna"), piece("child_age", name="David"),
             piece("rooms", stay=a_new_stay("LIS", 10, 14))]  # fmt: skip

    no_budget = refusal_of(lambda: opened(parties, stays, budgets=None))
    no_currency = refusal_of(
        lambda: opened(parties, stays, budgets=[{"target": "everything", **NO_CURRENCY},
                                                {"target": "stays", **NO_CURRENCY}])
    )  # fmt: skip

    assert no_budget == unknown(*every, piece("budget"))
    assert no_currency == unknown(*every, piece("currency"))


def test_the_pieces_are_refused_before_anything_of_a_new_trip_is_composed():
    """Two parties of one name, and a date before today, are refused after the pieces."""
    parties = [party("Anna", children=[None]), party(" anna ")]

    before_today = {**stay("Anna", rooms=1), "check_in": date(2027, 1, 20).isoformat()}

    found = refusal_of(lambda: opened(parties, [before_today]))

    assert found == unknown(piece("child_age", name="Anna"))


# --- a new trip: the budget answered, and the rooms written


@pytest.mark.parametrize(
    "arguments",
    [
        {"stays": [stay("Anna", rooms=1, budget=USD_900)]},
        {"stays": [stay("Anna", rooms=1)], "journeys": [journey("NYC", "LIS", 10, "Anna")],
         "groups": [{"journeys": [1], "one_booking": False, "budget": USD_900}]},
    ],
    ids=["a stay's budget", "a group's budget"],
)  # fmt: skip
def test_budgets_null_beside_a_budget_stated_elsewhere_is_accepted(arguments):
    made = opened([party("Anna")], budgets=None, **arguments)

    assert len(made.requirements.budgets) == 1


def test_budgets_empty_is_the_word_that_there_is_none():
    made = opened([party("Anna")], [stay("Anna", rooms=1)], budgets=[])

    assert made.requirements.budgets == []


@pytest.mark.parametrize(
    "parties, rooms, written",
    [
        ([party("Anna")], None, 1),
        ([party("Anna", children=[5, 9])], None, 1),
        ([party("Anna")], 2, 2),
        ([party("Anna", adults=3)], 2, 2),
    ],
    ids=["one adult", "one adult with children", "one adult, two stated", "three, two stated"],
)
def test_a_new_stays_rooms_are_those_stated_or_one_room_for_one_adult(parties, rooms, written):
    made = opened(parties, [stay("Anna", rooms=rooms)])

    assert rooms_of(made.requirements) == {1: written}


def test_a_stay_of_two_parties_of_one_adult_each_with_no_rooms_is_refused():
    """The adults staying are counted over the stay's parties."""
    found = refusal_of(
        lambda: opened([party("Anna"), party("David")], [stay("Anna", "David", rooms=None)])
    )

    assert found == unknown(piece("rooms", stay=a_new_stay("LIS", 10, 14)))


def test_two_new_stays_in_one_city_with_no_rooms_are_named_apart_by_their_dates():
    stays = [stay("Anna", rooms=None), stay("Anna", rooms=None, check_in=14, check_out=17)]

    found = refusal_of(lambda: opened([party("Anna", adults=2)], stays))

    assert found == unknown(piece("rooms", stay=a_new_stay("LIS", 10, 14)),
                            piece("rooms", stay=a_new_stay("LIS", 14, 17)))  # fmt: skip
    first, second = (a_new_stay("LIS", 10, 14).text, a_new_stay("LIS", 14, 17).text)
    assert first != second


# --- a change: the parts written by it


def one_adult_on_stay_3() -> dict:
    """The trip of `trips_read` with stay 3 Anna's alone, holding no rooms."""
    stated = requirements()
    items = [
        item.model_copy(update={"parties": [Participation(party=ANNA)]}) if item.item == 3 else item
        for item in stated.items
    ]
    return trip_read(stated=stated.model_copy(update={"items": items}))


def shown_stay(read: dict, number: int) -> dict:
    """A stay of the trip read as `get_trip` shows it, less its first key."""
    (shown,) = [each for each in composing.shown(operations.start(read).requirements)["stays"]
                if each["stay"] == number]  # fmt: skip
    return {key: value for key, value in shown.items() if key != "stay"}


def dates_moved(read: dict, number: int) -> dict:
    """The stay of the number given replaced with its dates a day later, every other field as
    shown, its rooms null among them."""
    whole = shown_stay(read, number)
    moved = {**whole, "check_in": d(11).isoformat(), "check_out": d(15).isoformat()}
    if number == 3:
        moved = {**whole, "check_in": d(15).isoformat(), "check_out": d(17).isoformat()}
    return {"replace": {"stay": {"number": number, "with": moved}}}


def test_a_replacement_of_dates_alone_writes_one_room_on_a_one_adult_stay_holding_none():
    read = one_adult_on_stay_3()

    made = changed(read, dates_moved(read, 3))

    assert rooms_of(made.requirements) == {2: None, 3: 1}


def test_a_replacement_of_dates_alone_on_a_stay_of_several_adults_holding_none_is_refused():
    read = trip_read()

    assert refusal_of(lambda: changed(read, dates_moved(read, 2))) == unknown(
        piece("rooms", stay=stay_in_force(2))
    )


@pytest.mark.parametrize(
    "operation, pieces",
    [
        ({"add": {"party": party("Lea", children=[None])}}, [piece("child_age", name="Lea")]),
        ({"replace": {"party": {"number": ANNA, "with": party("Anna", children=[None, 3])}}},
         [piece("child_age", name="Anna")]),
        ({"add": {"stay": stay(ANNA, DAVID, rooms=None, city="OPO", check_in=14, check_out=17)}},
         [piece("rooms", stay=a_new_stay("OPO", 14, 17))]),
        ({"add": {"budget": {"target": "everything", **NO_CURRENCY}}}, [piece("currency")]),
        ({"add": {"items_budget": {"items": [2, 3], **NO_CURRENCY}}}, [piece("currency")]),
        ({"add": {"stay": stay(ANNA, rooms=1, city="OPO", check_in=14, check_out=17,
                                 budget=NO_CURRENCY)}}, [piece("currency")]),
        ({"add": {"flights": {"parties": [ANNA], "one_booking": False, "budget": NO_CURRENCY,
                              "journeys": [{"origin": "LIS", "destination": "OPO",
                                            "departure_date": d(13).isoformat()}]}}},
         [piece("currency")]),
    ],
    ids=["party added", "party replaced", "stay added", "budget added", "items budget added",
         "a stay added's own budget", "flights added's own budget"],
)  # fmt: skip
def test_each_piece_not_known_in_a_part_written_by_a_change_is_refused(operation, pieces):
    assert refusal_of(lambda: changed(trip_read(), operation)) == unknown(*pieces)


@pytest.mark.parametrize("kind, named", [("budget", {"target": "stays"}),
                                         ("items_budget", {"items": [2, 3]})])  # fmt: skip
def test_a_budget_replaced_with_its_currency_not_known_is_refused(kind, named):
    covers = kinds("stay") if kind == "budget" else items(2, 3)
    read = trip_read(budgets=[budget(covers, at_most=limit(900))])
    replaced = {"replace": {kind: {**named, "with": NO_CURRENCY}}}

    assert refusal_of(lambda: changed(read, replaced)) == unknown(piece("currency"))


def test_every_piece_not_known_in_a_change_is_named_in_one_refusal():
    """A party added with an age not known, a stay added for it and Anna with no rooms, and a
    budget added with no currency: one refusal, before a count below zero is read."""
    lea = {**party("Lea", children=[None]), "infants_held": -1}
    stated = (
        {"add": {"party": lea}},
        {"add": {"stay": stay(ANNA, rooms=None, city="OPO", check_in=14, check_out=17,
                              parties_added=["Lea"])}},
        {"add": {"budget": {"target": "everything", **NO_CURRENCY}}},
    )  # fmt: skip

    found = refusal_of(lambda: changed(trip_read(), *stated))

    assert found == unknown(piece("child_age", name="Lea"),
                            piece("rooms", stay=a_new_stay("OPO", 14, 17)),
                            piece("currency"))  # fmt: skip


def test_a_stay_added_for_one_adult_with_no_rooms_holds_one_room():
    added = {"add": {"stay": stay(ANNA, rooms=None, city="OPO", check_in=14, check_out=17)}}

    made = changed(trip_read(), added)

    assert rooms_of(made.requirements) == {2: None, 3: None, 4: 1}


def test_the_adults_of_a_stay_written_are_those_after_the_calls_party_operations():
    """Anna made two adults by the call: her stay added with no rooms is refused."""
    stated = (
        {"replace": {"party": {"number": ANNA, "with": party("Anna", adults=2)}}},
        {"add": {"stay": stay(ANNA, rooms=None, city="OPO", check_in=14, check_out=17)}},
    )

    assert refusal_of(lambda: changed(trip_read(), *stated)) == unknown(
        piece("rooms", stay=a_new_stay("OPO", 14, 17))
    )


@pytest.mark.parametrize(
    "stated",
    [
        ({"add": {"wish": "Near the sea."}},),
        ({"replace": {"party": {"number": DAVID, "with": party("David", adults=2)}}},),
        ({"remove": {"flights": 1}}, {"add": {"flights": {
            "parties": [ANNA, DAVID], "one_booking": False, "journeys": [
                {"origin": "NYC", "destination": "LIS", "departure_date": d(10).isoformat()}]}}}),
    ],
    ids=["a wish", "a party's people", "the flights"],
)  # fmt: skip
def test_a_change_naming_no_stay_leaves_its_stays_with_no_rooms_and_every_other_part_as_stored(
    stated,
):
    """Stays 2 and 3 hold two adults and no rooms: named by no operation, they are not read."""
    read = trip_read()
    before = operations.start(read).requirements

    made = changed(read, *stated).requirements

    named = {DAVID} if "replace" in stated[0] else set()
    for party_now, party_before in zip(made.parties, before.parties):
        if party_now.party not in named:
            assert party_now.model_dump_json() == party_before.model_dump_json()
    flights_named = {1} if "remove" in stated[0] else set()
    held = {item.item: item for item in made.items}
    for item in before.items:
        if item.item not in flights_named:
            assert held[item.item].model_dump_json() == item.model_dump_json()
    assert made.budgets == before.budgets


# --- the tools: the fields as sent, and a call refused


def nullable(schema: dict) -> bool:
    return {"type": "null"} in schema.get("anyOf", [])


def test_each_piece_is_a_required_field_taking_null_in_both_tools():
    opening, changing = schemas()["request_trip"], schemas()["change_trip"]
    defs, changes = opening["$defs"], changing["$defs"]

    assert "budgets" in opening["required"] and nullable(opening["properties"]["budgets"])
    for entries, names in ((defs, ("StayStated",)), (changes, ("StayAdded", "StayWhole"))):
        for name in names:
            assert "rooms" in entries[name]["required"], name
            assert nullable(entries[name]["properties"]["rooms"]), name
    for entries, name in ((defs, "Limit"), (changes, "LimitWhole"), (changes, "BudgetStated"),
                          (changes, "ItemsBudget")):  # fmt: skip
        assert "currency" in entries[name]["required"], name
        assert nullable(entries[name]["properties"]["currency"]), name
    for entries, name in ((defs, "PartyStated"), (changes, "PartyWhole")):
        assert nullable(entries[name]["properties"]["children"]["items"]), name


async def test_request_trip_with_budgets_null_and_no_budget_stated_stages_nothing(talking):
    opening = call("request_trip", parties=[party("Anna")], stays=[stay("Anna", rooms=1)],
                   budgets=None)  # fmt: skip

    (answer,) = await a_turn(talking, [opening])

    cause, text = unknown(piece("budget"))
    assert answer == {"cause": cause, "error": text}
    assert staged(talking, REQUESTED) == []


async def test_request_trip_leaving_budgets_out_is_sent_back_before_the_tool_runs(talking):
    await a_turn(talking, [call("request_trip", parties=[party("Anna")],
                                stays=[stay("Anna", rooms=1)])])  # fmt: skip

    assert staged(talking, REQUESTED) == []
    (stored,) = calls_of(talking, "request_trip")
    assert stored["sent_back"] == "schema_refused"


async def test_request_trip_with_a_one_adult_stay_of_no_rooms_stages_one_room(talking):
    opening = call("request_trip", parties=[party("Anna")], stays=[stay("Anna", rooms=None)],
                   budgets=[])  # fmt: skip

    await a_turn(talking, [opening])

    (request,) = staged(talking, REQUESTED)
    assert [item["wanted"]["rooms"] for item in request["items"]] == [1]
    assert request["budgets"] == []
