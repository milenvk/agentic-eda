"""A change of a trip as operations over whole parts, and a new trip (design 06, tools 6 and 7):
the entries, the form shown, the composing and its refusals, the difference answered, and the
scope of a call.

The trip is the one of `facts`: Anna (party 1) and David (party 2), the flights to Lisbon and
home (item 1), and two stays in Lisbon (items 2 and 3), read with the next numbers 4 for an
item and 3 for a party. The turn's day is 1 February 2027, before every date of the trip.

- the entries of a change and the whole twins are generated from the entries of an item; every
  class refuses an unknown key;
- every part shown and fed back differs in nothing, over generated trips;
- every operation on every kind passes, and each refusal is checked at its step, its cause set
  by its own path beside its sentence;
- a replacement is applied as its difference, and the answer is the difference;
- a new trip is checked by the same function as a change;
- the scope of a call, and what a later call names outside it.
"""

import itertools
import json
from datetime import date

import pytest
from facts import ANNA, DAVID, d, requirements
from front_desk import notifications, operations, sentences, trips
from front_desk import requirements as composing
from front_desk.operations import Operation
from front_desk.requirements import Refused
from pydantic import ValidationError
from travel_agency.events.booking import (
    Budget,
    Child,
    Everything,
    Items,
    Kinds,
    Participation,
    Party,
    TripItem,
    TripRequirements,
    WholeTrip,
    Wish,
)
from travel_agency.events.planning import FlightsWanted, OriginDestination, StayWanted
from trips_read import budget, limit, proposal, trip_read

TODAY = date(2027, 2, 1)


def said(sentence: str, **values) -> sentences.Said:
    return sentences.ALL[sentence].of(**values)


def joined(*fragments: sentences.Said) -> str:
    return notifications.joined([each.text for each in fragments])


def ops(*stated: dict) -> list[Operation]:
    return [Operation.model_validate(each) for each in stated]


def change(*stated: dict, writer: str | None = "Anna", read: dict | None = None, today=TODAY):
    begun = operations_start(read)
    return operations.changed(begun, operations.read(ops(*stated)), writer, today)


def operations_start(read: dict | None = None) -> operations.Start:
    return operations.start(read if read is not None else trip_read())


def refusal_of(call) -> tuple[str, sentences.Said]:
    with pytest.raises(Refused) as refused:
        call()
    return refused.value.cause, refused.value.said


def shown_now(read: dict | None = None) -> dict:
    return trips.shown_trip(read if read is not None else trip_read())


def with_of(part: dict) -> dict:
    """A part shown, less its first key: a whole entry of a replacement."""
    return dict(list(part.items())[1:])


def stay_entry(**more) -> dict:
    return {"parties": [1, 2], "city": "LIS", "check_in": d(20).isoformat(),
            "check_out": d(22).isoformat(), "rooms": 2, **more}  # fmt: skip


def flights_entry(**more) -> dict:
    journey = {"origin": "LIS", "destination": "OPO", "departure_date": d(20).isoformat()}
    return {"parties": [1, 2], "journeys": [journey], "one_booking": False, **more}


def usd(at_most=None, at_least=None) -> dict:
    def end(amount):
        return None if amount is None else {"amount": amount, "firm": True}

    return {"currency": "USD", "at_most": end(at_most), "at_least": end(at_least)}


def anna_alone_on(read_items: list[int]) -> TripRequirements:
    """The trip of `facts`, Anna alone on the items numbered, both parties on the others."""
    stated = requirements()
    items = [
        item.model_copy(update={"parties": [Participation(party=ANNA)]})
        if item.item in read_items
        else item
        for item in stated.items
    ]
    return stated.model_copy(update={"items": items})


# --- the entries


def test_the_entries_of_a_change_differ_from_those_of_an_item_in_the_parties_alone():
    for added, stated in [
        (composing.FlightsAdded, composing.FlightsStated),
        (composing.StayAdded, composing.StayStated),
    ]:
        changed_fields = {
            name
            for name in {*added.model_fields, *stated.model_fields}
            if name not in stated.model_fields
            or name not in added.model_fields
            or added.model_fields[name].annotation != stated.model_fields[name].annotation
        }
        expected = {"parties", "parties_added"}
        if stated is composing.StayStated:
            expected.add("own_dates")
        assert changed_fields == expected
        assert added.model_fields["parties"].annotation == list[int]
        assert added.model_fields["parties_added"].annotation == list[str]
        assert added.model_fields["parties_added"].default == []
        for name in stated.model_fields.keys() - expected:
            assert added.model_fields[name].default == stated.model_fields[name].default
            assert added.model_fields[name].description == stated.model_fields[name].description
    own = composing.StayAdded.model_fields["own_dates"].annotation
    assert own == list[composing.OwnDatesNumbered]
    assert composing.OwnDatesNumbered.model_fields["party"].annotation is int


def test_each_whole_twin_requires_every_property_but_parties_added():
    for twin in (
        composing.PartyWhole,
        composing.JourneyWhole,
        composing.FlightsWhole,
        composing.StayWhole,
        composing.LimitWhole,
    ):
        schema = twin.model_json_schema()
        properties = set(schema["properties"])
        assert set(schema["required"]) == properties - {"parties_added"}, twin
        assert "budget" not in properties and "one_booking" not in properties


def test_the_twins_of_an_item_hold_parties_added_and_no_budget():
    assert "parties_added" in composing.FlightsWhole.model_fields
    assert "parties_added" in composing.StayWhole.model_fields
    journeys = composing.FlightsWhole.model_fields["journeys"].annotation
    assert journeys == list[composing.JourneyWhole]


ENTRIES = [
    composing.Total,
    composing.Limit,
    composing.BudgetStated,
    composing.ItemsBudget,
    composing.PartyStated,
    composing.Journey,
    composing.JourneyStated,
    composing.FlightsGroup,
    composing.FlightsStated,
    composing.OwnDates,
    composing.StayStated,
    composing.OwnDatesNumbered,
    composing.FlightsAdded,
    composing.StayAdded,
    composing.PartyWhole,
    composing.JourneyWhole,
    composing.FlightsWhole,
    composing.StayWhole,
    composing.LimitWhole,
    operations.Operation,
    operations.Add,
    operations.Replace,
    operations.Remove,
    operations.PartyReplaced,
    operations.FlightsReplaced,
    operations.StayReplaced,
    operations.BudgetReplaced,
    operations.ItemsBudgetReplaced,
]


@pytest.mark.parametrize("entry", ENTRIES, ids=lambda entry: entry.__name__)
def test_every_entry_and_operation_refuses_an_unknown_key(entry):
    assert entry.model_json_schema()["additionalProperties"] is False
    with pytest.raises(ValidationError):
        entry.model_validate({"an_unknown_key": 1})


def test_a_with_leaving_out_parties_added_is_accepted_and_any_other_field_is_sent_back():
    stay = with_of(shown_now()["stays"][0])
    operations.StayReplaced.model_validate({"number": 2, "with": stay})
    for field in stay:
        less = {key: value for key, value in stay.items() if key != field}
        with pytest.raises(ValidationError):
            operations.StayReplaced.model_validate({"number": 2, "with": less})


def test_an_operation_reads_with_by_its_key():
    party = with_of(shown_now()["parties"][0])

    replaced = Operation.model_validate({"replace": {"party": {"number": 1, "with": party}}})

    assert replaced.replace.party.with_.name == "Anna"
    assert "with" in operations.PartyReplaced.model_json_schema()["properties"]


# --- the form shown


def test_get_trip_shows_each_part_under_its_key_and_its_parties_by_number():
    wishes = [Wish(id="w1", words="Quiet.", asked_by=[DAVID],
                   applies_to=Items(kind="items", items=[2]), strength="important")]  # fmt: skip
    read = trip_read(budgets=[budget(Kinds(kind="kinds", kinds=["stay"]), at_most=limit(900, True))],
                     wishes=wishes)  # fmt: skip

    shown = shown_now(read)

    assert list(shown) == [
        "trip_reference", "status", "requirements_revision", "parties", "flights", "stays",
        "budgets", "items_budgets", "wishes", "proposals", "clarification", "accepted",
    ]  # fmt: skip
    assert shown["parties"][1] == {
        "party": 2, "name": "David", "adults": 1, "children": [], "infants_held": 0
    }  # fmt: skip
    assert shown["flights"] == [
        {"flights": 1, "parties": [1, 2], "journeys": [
            {"origin": "NYC", "destination": "LIS", "departure_date": "2027-03-10",
             "days_before": 0, "days_after": 0},
            {"origin": "LIS", "destination": "NYC", "departure_date": "2027-03-17",
             "days_before": 0, "days_after": 0}]}
    ]  # fmt: skip
    assert shown["stays"][0] == {
        "stay": 2, "parties": [1, 2], "own_dates": [], "city": "LIS",
        "check_in": "2027-03-10", "check_out": "2027-03-14",
        "check_in_days_before": 0, "check_in_days_after": 0,
        "check_out_days_before": 0, "check_out_days_after": 0, "rooms": None,
    }  # fmt: skip
    assert shown["budgets"] == [{
        "budget": "stays", "currency": "USD",
        "at_most": {"amount": "900.00", "firm": True}, "at_least": None,
    }]  # fmt: skip
    assert shown["wishes"] == [{"wish": "w1", "words": "Quiet.", "asked_by": [2],
                                "applies_to": {"kind": "items", "items": [2]},
                                "strength": "important"}]  # fmt: skip


def test_a_budget_on_items_and_on_both_kinds_are_shown_by_their_coverage():
    read = trip_read(budgets=[
        budget(Items(kind="items", items=[3, 2, 3]), at_least=limit(100)),
        budget(Kinds(kind="kinds", kinds=["stay", "flights"]), at_most=limit(2000, True)),
        budget(Everything(kind="everything"), at_most=limit(3000)),
    ])  # fmt: skip

    shown = shown_now(read)

    assert [each["budget"] for each in shown["budgets"]] == ["flights_and_stays", "everything"]
    assert shown["items_budgets"] == [{
        "items_budget": [2, 3], "currency": "USD", "at_most": None,
        "at_least": {"amount": "100.00", "firm": False},
    }]  # fmt: skip


def test_a_suggestion_is_shown_without_its_requirements():
    later = {"label": "Later", "summary": "A day later.", "requirements": requirements().model_dump(mode="json"),
             "withdrawn_wishes": ["w1"]}  # fmt: skip
    read = trip_read(proposals=[proposal(1, [])])
    read["proposals"][0]["suggestions"] = [later]
    read["clarification"] = {
        "question": "Which?",
        "requirements_revision": 1,
        "suggestions": [later],
    }

    shown = shown_now(read)

    expected = [
        {"suggestion": 1, "label": "Later", "summary": "A day later.", "withdrawn_wishes": ["w1"]}
    ]
    assert shown["proposals"][0]["suggestions"] == expected
    assert shown["clarification"]["suggestions"] == expected
    assert shown["clarification"]["question"] == "Which?"


def test_a_listed_trip_names_its_parties_by_number_and_name_and_shows_its_items():
    read = trip_read()
    listed = {key: read[key] for key in ("trip_id", "trip_reference", "status",
                                        "requirements_revision", "parties", "items")}  # fmt: skip

    shown = trips.listed_trip(listed)

    assert list(shown) == ["trip_reference", "status", "parties", "flights", "stays"]
    assert shown["parties"] == [{"party": 1, "name": "Anna"}, {"party": 2, "name": "David"}]
    assert shown["flights"] == shown_now()["flights"]
    assert shown["stays"] == shown_now()["stays"]


# --- the round trip: every part shown, fed back, differs in nothing


def generated_trips() -> list[TripRequirements]:
    """Trips over each choice below: a party holding a held infant of age 1 and a child, or
    none; journeys with a window of zero days stated, or none stated; a stay with a window of
    zero days and a party's own dates, or neither, its ends tied to no journey, beside a second
    stay; budgets with a coverage out of order, each on items of its own, or none. Each stay
    holds its rooms, since a stay written by a call holds them (`test_pieces.py`)."""
    made = []
    for infant, window, own, budgets in itertools.product([False, True], repeat=4):
        children = [Child(age=1, own_seat=False), Child(age=7, own_seat=True)] if infant else []
        parties = [Party(party=1, name="Anna", adults=1, children=children),
                   Party(party=3, name="Lea", adults=2, children=[])]  # fmt: skip
        zero = 0 if window else None
        journeys = [
            OriginDestination(origin="NYC", destination="LIS", departure_date=d(10),
                              days_before=zero, days_after=1),
            OriginDestination(origin="LIS", destination="NYC", departure_date=d(17),
                              days_before=None, days_after=zero),
        ]  # fmt: skip
        stay = StayWanted(kind="stay", city="LIS", check_in=d(12), check_out=d(15), rooms=2,
                          earliest_check_in=d(12) if own else None,
                          latest_check_out=d(16) if own else None)  # fmt: skip
        lea = Participation(party=3, from_date=d(13) if own else None, to_date=None)
        items = [
            TripItem(item=1, wanted=FlightsWanted(kind="flights", journeys=journeys),
                     parties=[Participation(party=1), Participation(party=3)]),
            TripItem(item=4, wanted=stay, parties=[Participation(party=1), lea]),
            TripItem(item=5, wanted=StayWanted(kind="stay", city="OPO", check_in=d(15),
                                               check_out=d(16), rooms=1),
                     parties=[Participation(party=1)]),
        ]  # fmt: skip
        held = []
        if budgets:
            held = [
                budget(Kinds(kind="kinds", kinds=["stay", "flights"]), at_most=limit(5000, True)),
                budget(Items(kind="items", items=[4, 1, 4]), at_least=limit("1200.5")),
                budget(Kinds(kind="kinds", kinds=["flights", "flights"]), at_most=limit(800)),
            ]
        made.append(TripRequirements(parties=parties, items=items, budgets=held))
    return made


def every_part_fed_back(shown: dict) -> list[dict]:
    fed = [
        {"replace": {"party": {"number": p["party"], "with": with_of(p)}}} for p in shown["parties"]
    ]
    fed += [
        {"replace": {"flights": {"number": f["flights"], "one_booking": False, "with": with_of(f)}}}
        for f in shown["flights"]
    ]
    fed += [
        {"replace": {"stay": {"number": s["stay"], "with": with_of(s)}}} for s in shown["stays"]
    ]
    fed += [
        {"replace": {"budget": {"target": b["budget"], "with": with_of(b)}}}
        for b in shown["budgets"]
    ]
    fed += [{"replace": {"items_budget": {"items": b["items_budget"], "with": with_of(b)}}}
            for b in shown["items_budgets"]]  # fmt: skip
    return fed


@pytest.mark.parametrize("stated", generated_trips())
def test_every_part_shown_and_fed_back_is_sent_unchanged(stated):
    read = trip_read(stated=stated, next_item=6, next_party=4)
    fed = ops(*every_part_fed_back(shown_now(read)))
    begun = operations.start(read)

    composed = operations.composed(begun, operations.read(fed), TODAY).requirements

    assert composed.model_dump(mode="json") == stated.model_dump(mode="json")
    cause, _ = refusal_of(lambda: operations.changed(begun, operations.read(fed), "Anna", TODAY))
    assert cause == "no_change"


def test_a_part_fed_back_beside_a_change_is_named_as_stated_exactly_as_it_stands():
    """Stay 3 holds its rooms: a stay of two adults fed back with none is refused."""
    stated = requirements()
    stay = stated.items[2]
    roomed = stay.wanted.model_copy(update={"rooms": 2})
    stated.items[2] = stay.model_copy(update={"wanted": roomed})
    read = trip_read(stated=stated)
    shown = shown_now(read)

    made = change(
        {"replace": {"party": {"number": 2, "with": with_of(shown["parties"][1])}}},
        {"replace": {"stay": {"number": 3, "with": with_of(shown["stays"][1])}}},
        {"remove": {"stay": 2}},
        read=read,
    )

    assert made.content["no_difference"] == [{"party": 2}, {"stay": 3}]
    assert [part["stay"] for part in made.content["removed"]] == [2]


# --- every operation on every kind


def test_a_party_added_takes_the_next_number_and_joins_items_by_its_name():
    shown = shown_now()
    stay = with_of(shown["stays"][1])
    stay["parties_added"] = ["Lea"]
    stay["rooms"] = 3  # who stays changes, so the rooms are stated anew

    made = change(
        {"add": {"party": {"name": "Lea", "adults": 1}}},
        {"replace": {"stay": {"number": 3, "with": stay}}},
        {"add": {"stay": stay_entry(parties=[1], parties_added=["lea "])}},
    )

    assert [p.party for p in made.requirements.parties] == [1, 2, 3]
    items = {item.item: [p.party for p in item.parties] for item in made.requirements.items}
    assert items == {1: [1, 2], 2: [1, 2], 3: [1, 2, 3], 4: [1, 3]}
    assert made.content["added"][0] == {
        "party": 3, "name": "Lea", "adults": 1, "children": [], "infants_held": 0
    }  # fmt: skip
    assert made.content["added"][1]["stay"] == 4
    assert made.content["replaced"] == [
        {"stay": 3, "city": "LIS", "was": {"parties": [1, 2], "rooms": None},
         "now": {"parties": [1, 2, 3], "rooms": 3}}
    ]  # fmt: skip
    assert made.content["party_names"] == [
        {"party": 1, "name": "Anna"}, {"party": 2, "name": "David"}, {"party": 3, "name": "Lea"}
    ]  # fmt: skip


def test_parts_added_are_numbered_in_the_order_of_the_operations():
    made = change(
        {"add": {"stay": stay_entry()}},
        {"add": {"party": {"name": "Lea", "adults": 1}}},
        {"add": {"flights": flights_entry(parties_added=["Lea"])}},
        {"add": {"party": {"name": "Max", "adults": 1}}},
        {"add": {"stay": stay_entry(parties=[], parties_added=["Max"])}},
    )

    kinds = {item.item: item.wanted.kind for item in made.requirements.items}
    assert kinds == {1: "flights", 2: "stay", 3: "stay", 4: "stay", 5: "flights", 6: "stay"}
    assert {p.name: p.party for p in made.requirements.parties} == {
        "Anna": 1, "David": 2, "Lea": 3, "Max": 4
    }  # fmt: skip


def test_an_item_added_with_its_own_budget_covers_its_new_number():
    made = change({"add": {"flights": flights_entry(budget=usd(at_most="300"))}})

    (added,) = made.requirements.budgets
    assert added.covers == Items(kind="items", items=[4])
    assert str(added.at_most.amount.amount) == "300.00"


def test_a_party_replaced_by_its_name_alone_is_one_party_replaced_and_no_item():
    party = with_of(shown_now()["parties"][1])
    party["name"] = "Dave"

    made = change({"replace": {"party": {"number": 2, "with": party}}}, writer="David")

    assert made.content["replaced"] == [
        {"party": 2, "name": "Dave", "was": {"name": "David"}, "now": {"name": "Dave"}}
    ]
    assert made.content["added"] == [] and made.content["removed"] == []
    assert made.written_by == 2  # its earlier name, read before the call


def test_a_party_gains_people_and_keeps_a_held_infants_age_while_the_count_stands():
    stated = requirements()
    held = [Child(age=1, own_seat=False)]
    stated.parties[0] = stated.parties[0].model_copy(update={"adults": 1, "children": held})
    read = trip_read(stated=stated)
    party = with_of(shown_now(read)["parties"][0])
    party["adults"], party["children"] = 2, [9]

    made = change({"replace": {"party": {"number": 1, "with": party}}}, read=read)

    anna = made.requirements.parties[0]
    assert (anna.adults, [(c.age, c.own_seat) for c in anna.children]) == (
        2,
        [(9, True), (1, False)],
    )
    assert made.content["replaced"][0]["was"] == {"adults": 1, "children": []}
    assert made.content["replaced"][0]["now"] == {"adults": 2, "children": [9]}


def test_a_party_removed_with_its_items_restated_and_its_alone_item_removed():
    read = trip_read(stated=anna_alone_on([3]))
    shown = shown_now(read)
    flights, stay = with_of(shown["flights"][0]), with_of(shown["stays"][0])
    flights["parties"] = stay["parties"] = [2]

    made = change(
        {"remove": {"party": 1}},
        {"replace": {"flights": {"number": 1, "one_booking": False, "with": flights}}},
        {"replace": {"stay": {"number": 2, "with": stay}}},
        {"remove": {"stay": 3}},
        writer="Anna",
        read=read,
    )

    assert [p.party for p in made.requirements.parties] == [2]
    assert [item.item for item in made.requirements.items] == [1, 2]
    assert made.written_by == 1  # a party removed, by its name before the call
    assert [part.get("party") for part in made.content["removed"]] == [1, None]
    assert made.content["removed"][1]["stay"] == 3


def test_a_flights_item_with_one_journey_changed_shows_that_journey_alone():
    flights = with_of(shown_now()["flights"][0])
    flights["journeys"][1]["departure_date"] = d(18).isoformat()
    flights["journeys"][1]["days_after"] = 1

    made = change({"replace": {"flights": {"number": 1, "one_booking": False, "with": flights}}})

    assert made.content["replaced"] == [{
        "flights": 1, "route": [["NYC", "LIS"], ["LIS", "NYC"]],
        "was": {"journeys": [{"journey": 2, "departure_date": "2027-03-17", "days_after": 0}]},
        "now": {"journeys": [{"journey": 2, "departure_date": "2027-03-18", "days_after": 1}]},
    }]  # fmt: skip
    (first, second) = made.requirements.items[0].wanted.journeys
    assert first == requirements().items[0].wanted.journeys[0]
    assert (second.departure_date, second.days_before, second.days_after) == (d(18), None, 1)


def test_a_flights_item_with_another_count_of_journeys_shows_both_lists_whole():
    flights = with_of(shown_now()["flights"][0])
    was = list(flights["journeys"])
    flights["journeys"] = was[:1]

    made = change({"replace": {"flights": {"number": 1, "one_booking": False, "with": flights}}})

    (replaced,) = made.content["replaced"]
    assert replaced["was"] == {"journeys": was} and replaced["now"] == {"journeys": was[:1]}
    assert replaced["route"] == [["NYC", "LIS"]]


def test_a_stay_replaced_writes_its_windows_rooms_and_city_from_the_entry():
    """The flights leave on other days than the stay's ends, so neither end is tied to one."""
    stated = requirements()
    flights = stated.items[0].wanted
    apart = [flights.journeys[0].model_copy(update={"departure_date": d(8)}),
             flights.journeys[1].model_copy(update={"departure_date": d(20)})]  # fmt: skip
    stated.items[0] = stated.items[0].model_copy(
        update={"wanted": flights.model_copy(update={"journeys": apart})}
    )
    read = trip_read(stated=stated)
    stay = with_of(shown_now(read)["stays"][0])
    stay.update(check_in_days_after=1, check_out_days_before=2, rooms=1, city="OPO")

    made = change({"replace": {"stay": {"number": 2, "with": stay}}}, read=read)

    wanted = made.requirements.items[1].wanted
    assert (wanted.earliest_check_in, wanted.latest_check_in) == (None, d(11))
    assert (wanted.earliest_check_out, wanted.latest_check_out) == (d(12), None)
    assert (wanted.rooms, wanted.city) == (1, "OPO")
    assert made.content["replaced"][0]["city"] == "OPO"
    assert made.content["replaced"][0]["was"] == {
        "city": "LIS", "check_in_days_after": 0, "check_out_days_before": 0, "rooms": None
    }  # fmt: skip


def test_a_stays_own_dates_name_a_party_in_force_by_number_and_are_kept_while_equal():
    stated = requirements()
    dated = [Participation(party=1), Participation(party=2, from_date=d(11))]
    stated.items[1] = stated.items[1].model_copy(update={"parties": dated})
    read = trip_read(stated=stated)
    stay = with_of(shown_now(read)["stays"][0])
    assert stay["own_dates"] == [{"party": 2, "from_date": "2027-03-11", "to_date": None}]
    stay["rooms"] = 2

    kept = change({"replace": {"stay": {"number": 2, "with": stay}}}, read=read)
    stay["own_dates"] = [{"party": 1, "from_date": None, "to_date": d(12).isoformat()}]
    moved = change({"replace": {"stay": {"number": 2, "with": stay}}}, read=read)

    assert kept.requirements.items[1].parties == dated
    assert moved.requirements.items[1].parties == [
        Participation(party=1, to_date=d(12)), Participation(party=2)
    ]  # fmt: skip


def test_a_budget_added_replaced_and_removed_by_its_coverage():
    read = trip_read(budgets=[
        budget(Kinds(kind="kinds", kinds=["stay", "flights"]), at_most=limit(5000, True)),
        budget(Items(kind="items", items=[3, 2]), at_most=limit(900, True)),
    ])  # fmt: skip

    made = change(
        {"add": {"budget": {"target": "flights", **usd(at_most="1200")}}},
        {"replace": {"budget": {"target": "flights_and_stays", "with": usd(at_most="4500.00")}}},
        {"remove": {"items_budget": [2, 3]}},
        {"add": {"items_budget": {"items": [3, 1, 3], **usd(at_least="100")}}},
        read=read,
    )

    covers = [
        (b.covers, b.at_most and str(b.at_most.amount.amount)) for b in made.requirements.budgets
    ]
    assert covers == [
        (Kinds(kind="kinds", kinds=["stay", "flights"]), "4500.00"),
        (Kinds(kind="kinds", kinds=["flights"]), "1200.00"),
        (Items(kind="items", items=[1, 3]), None),
    ]  # fmt: skip
    assert made.content["replaced"] == [{
        "budget": "flights_and_stays",
        "currency": "USD",
        "was": {"at_most": {"amount": "5000.00", "firm": True}},
        "now": {"at_most": {"amount": "4500.00", "firm": True}},
    }]  # fmt: skip
    assert [part.get("items_budget") for part in made.content["removed"]] == [[2, 3]]


def test_a_budget_on_items_replaced_a_budget_for_a_target_removed_and_flights_removed():
    read = trip_read(budgets=[
        budget(Items(kind="items", items=[3, 2]), at_most=limit(900, True)),
        budget(Kinds(kind="kinds", kinds=["flights"]), at_most=limit(700, True)),
    ])  # fmt: skip

    made = change(
        {"replace": {"items_budget": {"items": [2, 3], "with": usd(at_least="200")}}},
        {"remove": {"budget": "flights"}},
        {"remove": {"flights": 1}},
        read=read,
    )

    (left,) = made.requirements.budgets
    assert left.covers == Items(kind="items", items=[3, 2])  # its coverage as stored
    assert (left.at_most, str(left.at_least.amount.amount)) == (None, "200.00")
    assert [item.item for item in made.requirements.items] == [2, 3]
    assert [next(iter(part)) for part in made.content["removed"]] == ["flights", "budget"]


def test_an_amount_written_with_no_places_equals_the_amount_shown():
    read = trip_read(budgets=[budget(Everything(kind="everything"), at_most=limit(900, True))])
    stated = {"replace": {"budget": {"target": "everything", "with": usd(at_most="900")}}}
    more = {"add": {"wish": "Near the sea."}}

    made = change(stated, more, read=read)

    assert made.content["no_difference"] == [{"budget": "everything"}]
    assert made.requirements.budgets == read_budgets(read)


def read_budgets(read: dict) -> list[Budget]:
    return [Budget.model_validate(each) for each in read["budgets"]]


def test_a_wish_added_and_one_removed_reach_the_request_and_the_answer():
    read = trip_read(wishes=[Wish(id="w1", words="Quiet.", asked_by=[ANNA],
                                  applies_to=WholeTrip(kind="trip"), strength="nice to have")])  # fmt: skip

    made = change(
        {"add": {"wish": " A sea view. "}},
        {"remove": {"wish": "w1"}},
        {"add": {"wish": "A late check-out."}},
        read=read,
    )

    assert made.preferences == "A sea view.\nA late check-out."
    assert made.withdrawn == ["w1"]
    assert made.requirements == requirements()
    assert made.content == {
        "added": [], "replaced": [], "removed": [], "no_difference": [],
        "party_names": [{"party": 1, "name": "Anna"}, {"party": 2, "name": "David"}],
        "wishes_added": True, "wishes_removed": ["w1"], "reopens_approved_trip": False,
        "split_at_limit": [], "rooms_filled": [], "coverage_followed": [],
    }  # fmt: skip
    assert "A sea view" not in json.dumps(made.content)


@pytest.mark.parametrize("words", ["", "   "])
def test_a_wish_of_no_words_adds_no_wish(words):
    """A wish's words are read with the spaces at their ends cut, and a wish of no words is no
    part of the change: alone it is no change, and beside a change it adds no words."""
    assert refusal_of(lambda: change({"add": {"wish": words}})) == ("no_change", said("no_change"))

    made = change({"remove": {"stay": 3}}, {"add": {"wish": words}})

    assert made.preferences == ""
    assert made.content["wishes_added"] is False


def test_an_approved_trip_changed_is_reopened():
    made = change({"add": {"wish": "Near the sea."}}, read=trip_read(status="approved"))

    assert made.content["reopens_approved_trip"] is True


def test_written_by_reads_names_before_the_call_and_after_it_and_null():
    party = {"name": "Lea", "adults": 1}
    stay = stay_entry(parties=[], parties_added=["Lea"])

    assert change({"add": {"wish": "Quiet."}}, writer=None).written_by is None
    assert change({"add": {"party": party}}, {"add": {"stay": stay}}, writer="lea").written_by == 3
    assert change({"add": {"wish": "Quiet."}}, writer=" david ").written_by == 2


# --- the refusals, each at its step


def test_an_operation_states_one_verb_and_one_kind():
    two_verbs = {"add": {"wish": "Quiet."}, "remove": {"wish": "w1"}}
    two_kinds = {"remove": {"stay": 2, "party": 1}}

    assert refusal_of(lambda: change({"add": {"wish": "x"}}, two_verbs)) == (
        "operation_not_one", said("operation_not_one.two_verbs", place=2, verbs="add and remove")
    )  # fmt: skip
    assert refusal_of(lambda: change({})) == (
        "operation_not_one", said("operation_not_one.no_verb", place=1)
    )  # fmt: skip
    assert refusal_of(lambda: change(two_kinds)) == (
        "operation_not_one",
        said("operation_not_one.two_kinds", place=1, verb="remove", kinds="party and stay"),
    )
    assert refusal_of(lambda: change({"replace": {}})) == (
        "operation_not_one", said("operation_not_one.no_kind", place=1, verb="replace")
    )  # fmt: skip


def test_a_part_named_by_two_operations_is_refused():
    stay = with_of(shown_now()["stays"][0])

    assert refusal_of(lambda: change(
        {"replace": {"stay": {"number": 2, "with": stay}}}, {"add": {"wish": "x"}},
        {"remove": {"stay": 2}},
    )) == ("part_named_twice", said("part_named_twice", part=said("part.stay", number=2),
                                    first=1, second=3))  # fmt: skip
    cause, refused = refusal_of(lambda: change(
        {"add": {"budget": {"target": "stays", **usd(at_most="9")}}},
        {"remove": {"budget": "stays"}},
    ))  # fmt: skip
    assert (cause, refused.values["part"]) == (
        "part_named_twice", said("part.budget", coverage="the stays")
    )  # fmt: skip
    cause, _ = refusal_of(lambda: change({"remove": {"party": 1}}, {"remove": {"party": 1}}))
    assert cause == "part_named_twice"


def test_a_part_named_twice_comes_before_a_target_absent():
    cause, _ = refusal_of(lambda: change({"remove": {"stay": 9}}, {"remove": {"stay": 9}}))

    assert cause == "part_named_twice"


def test_a_number_of_no_party_in_force_is_refused_naming_the_parties():
    parties = joined(said("listed.party", name="Anna", number=1),
                     said("listed.party", name="David", number=2))  # fmt: skip

    assert refusal_of(lambda: change({"remove": {"party": 7}})) == (
        "no_such_party", said("no_such_party.number", number=7, parties=parties)
    )  # fmt: skip


def test_an_item_of_the_other_kind_or_of_no_number_is_refused():
    items = joined(said("listed.item", kind="flights", number=1),
                   said("listed.item", kind="stay", number=2),
                   said("listed.item", kind="stay", number=3))  # fmt: skip

    assert refusal_of(lambda: change({"remove": {"stay": 1}})) == (
        "not_that_kind",
        said("not_that_kind", number=1, kind_in_force="flights", kind_named="stay"),
    )
    assert refusal_of(lambda: change({"remove": {"flights": 9}})) == (
        "no_such_item", said("no_such_item", kind="flights", number=9, items=items)
    )  # fmt: skip
    assert refusal_of(lambda: change({"remove": {"items_budget": [2, 9]}})) == (
        "no_such_item", said("no_such_item", kind="item", number=9, items=items)
    )  # fmt: skip


def test_a_budget_on_no_item_or_of_a_coverage_held_or_not_held_is_refused():
    read = trip_read(budgets=[budget(Kinds(kind="kinds", kinds=["flights"]), at_most=limit(9))])

    assert refusal_of(lambda: change({"remove": {"items_budget": []}}, read=read)) == (
        "no_items_named", said("no_items_named", place=1)
    )  # fmt: skip
    assert refusal_of(lambda: change(
        {"add": {"budget": {"target": "flights", **usd(at_most="5")}}}, read=read
    )) == ("budget_in_force", said("budget_in_force", coverage="the flights"))  # fmt: skip
    assert refusal_of(lambda: change({"remove": {"items_budget": [3, 2]}}, read=read)) == (
        "no_such_budget", said("no_such_budget", coverage="items 2 and 3")
    )  # fmt: skip
    assert refusal_of(lambda: change(
        {"replace": {"budget": {"target": "flights_and_stays", "with": usd(at_most="5")}}},
        read=read,
    )) == ("no_such_budget", said("no_such_budget", coverage="the flights and the stays"))  # fmt: skip


def test_a_wish_of_no_id_in_force_is_refused():
    read = trip_read(wishes=[Wish(id="w1", words="Quiet.", asked_by=[ANNA],
                                  applies_to=WholeTrip(kind="trip"), strength="important")])  # fmt: skip

    assert refusal_of(lambda: change({"remove": {"wish": "w7"}}, read=read)) == (
        "no_such_wish", said("no_such_wish.some", id="w7", ids="w1")
    )  # fmt: skip
    assert refusal_of(lambda: change({"remove": {"wish": "w7"}})) == (
        "no_such_wish", said("no_such_wish.none", id="w7")
    )  # fmt: skip


def test_a_count_below_zero_is_refused():
    party = with_of(shown_now()["parties"][0]) | {"infants_held": -1}
    journey = {"origin": "LIS", "destination": "OPO", "departure_date": d(20).isoformat(),
               "days_before": -1}  # fmt: skip
    stay = with_of(shown_now()["stays"][0]) | {"check_out_days_after": -2, "rooms": 2}

    assert refusal_of(lambda: change({"replace": {"party": {"number": 1, "with": party}}})) == (
        "count_below_zero", said("count_below_zero.infants", name="Anna")
    )  # fmt: skip
    assert refusal_of(lambda: change({"add": {"flights": flights_entry(journeys=[journey])}})) == (
        "count_below_zero",
        said("count_below_zero.journey", field="days_before", origin="LIS", destination="OPO",
             date=d(20)),
    )  # fmt: skip
    assert refusal_of(lambda: change({"replace": {"stay": {"number": 2, "with": stay}}})) == (
        "count_below_zero", said("count_below_zero.stay", field="check_out_days_after", stay=2)
    )  # fmt: skip
    added = stay_entry(check_in_days_before=-1)
    assert refusal_of(lambda: change({"add": {"stay": added}})) == (
        "count_below_zero", said("count_below_zero.stay", field="check_in_days_before", stay="LIS")
    )  # fmt: skip


def test_two_parties_of_one_name_after_the_call_are_refused():
    renamed = with_of(shown_now()["parties"][1]) | {"name": "anna"}

    assert refusal_of(lambda: change({"add": {"party": {"name": " DAVID", "adults": 1}}})) == (
        "name_taken", said("name_taken.change", name="DAVID")
    )  # fmt: skip
    cause, _ = refusal_of(lambda: change({"replace": {"party": {"number": 2, "with": renamed}}}))
    assert cause == "name_taken"
    swapped = change(
        {"remove": {"party": 2}},
        {"add": {"party": {"name": "David", "adults": 2}}},
        {"replace": {"flights": {"number": 1, "one_booking": False,
                                 "with": with_of(shown_now()["flights"][0])
                                 | {"parties": [1], "parties_added": ["David"]}}}},
        {"replace": {"stay": {"number": 2, "with": with_of(shown_now()["stays"][0])
                              | {"parties": [1]}}}},
        {"replace": {"stay": {"number": 3, "with": with_of(shown_now()["stays"][1])
                              | {"parties": [1]}}}},
    )  # fmt: skip
    assert [(p.party, p.name) for p in swapped.requirements.parties] == [(1, "Anna"), (3, "David")]


def test_a_count_below_zero_comes_before_a_name_taken():
    party = {"name": "David", "adults": 1, "infants_held": -1}

    cause, _ = refusal_of(lambda: change({"add": {"party": party}}))

    assert cause == "count_below_zero"


# The date refusal: a date written by the call before the turn's day.
LATER = date(2027, 3, 12)


def test_a_date_of_a_part_added_before_the_day_is_refused():
    assert refusal_of(lambda: change({"add": {"stay": stay_entry()}}, today=d(21))) == (
        "date_before_today", said("date_before_today", field="check_in", date=d(20), today=d(21))
    )  # fmt: skip
    assert refusal_of(lambda: change({"add": {"flights": flights_entry()}}, today=d(21))) == (
        "date_before_today",
        said("date_before_today", field="departure_date", date=d(20), today=d(21)),
    )


def test_a_date_of_a_replacement_differing_from_the_part_in_force_before_the_day_is_refused():
    stay = with_of(shown_now()["stays"][0]) | {"check_out": d(11).isoformat(), "rooms": 2}

    assert refusal_of(lambda: change({"replace": {"stay": {"number": 2, "with": stay}}},
                                     today=LATER)) == (
        "date_before_today", said("date_before_today", field="check_out", date=d(11), today=LATER)
    )  # fmt: skip


def test_a_date_copied_from_the_part_in_force_is_accepted_on_a_trip_under_way():
    stay = with_of(shown_now()["stays"][0]) | {"rooms": 2}
    flights = with_of(shown_now()["flights"][0])
    flights["journeys"][1]["days_before"] = 1

    made = change(
        {"replace": {"stay": {"number": 2, "with": stay}}},
        {"replace": {"flights": {"number": 1, "one_booking": False, "with": flights}}},
        today=LATER,
    )

    assert made.requirements.items[1].wanted.rooms == 2


def test_a_journey_added_on_a_date_of_a_journey_in_force_before_the_day_is_refused():
    """The journeys of another count are compared as dates counted: a date in force is copied
    once for each journey in force on it, and a journey more on that date writes it."""
    flights = with_of(shown_now()["flights"][0])
    flights["journeys"].append({**flights["journeys"][0], "origin": "LIS", "destination": "OPO"})

    replacing = {"replace": {"flights": {"number": 1, "one_booking": False, "with": flights}}}
    assert refusal_of(lambda: change(replacing, today=LATER)) == (
        "date_before_today",
        said("date_before_today", field="departure_date", date=d(10), today=LATER),
    )  # fmt: skip


def test_a_date_on_the_turns_day_itself_is_accepted():
    made = change({"add": {"stay": stay_entry()}}, today=d(20))

    assert made.requirements.items[-1].wanted.check_in == d(20)


def test_a_partys_own_date_before_the_day_is_refused():
    stay = with_of(shown_now()["stays"][0]) | {
        "own_dates": [{"party": 2, "from_date": d(11).isoformat(), "to_date": None}], "rooms": 2
    }

    assert refusal_of(lambda: change({"replace": {"stay": {"number": 2, "with": stay}}},
                                     today=LATER)) == (
        "date_before_today", said("date_before_today", field="from_date", date=d(11), today=LATER)
    )  # fmt: skip


def test_a_date_before_the_day_comes_after_a_count_below_zero():
    added = stay_entry(check_in_days_before=-1)

    cause, _ = refusal_of(lambda: change({"add": {"stay": added}}, today=d(21)))

    assert cause == "count_below_zero"


def test_an_entrys_parties_name_parties_in_force_by_number_and_added_by_name():
    adding = {"add": {"party": {"name": "Lea", "adults": 1}}}
    after = joined(said("listed.party", name="Anna", number=1),
                   said("listed.party", name="David", number=2))  # fmt: skip

    assert refusal_of(lambda: change(adding, {"add": {"stay": stay_entry(parties=[3])}})) == (
        "no_such_party", said("no_such_party.number", number=3, parties=after)
    )  # fmt: skip
    assert refusal_of(lambda: change({"add": {"stay": stay_entry(parties_added=["Anna"])}})) == (
        "no_such_party", said("no_such_party.added", name="Anna")
    )  # fmt: skip
    assert refusal_of(lambda: change({"add": {"stay": stay_entry(parties=[1, 2, 1])}})) == (
        "party_named_twice", said("party_named_twice.number", number=1)
    )  # fmt: skip
    twice = stay_entry(parties=[], parties_added=["Lea", "lea"])
    assert refusal_of(lambda: change(adding, {"add": {"stay": twice}})) == (
        "party_named_twice", said("party_named_twice.name", name="lea")
    )  # fmt: skip


def test_a_number_of_a_party_removed_by_the_call_is_no_party_after_it():
    parties = joined(said("listed.party", name="David", number=2))
    stay = with_of(shown_now()["stays"][0])

    assert refusal_of(lambda: change(
        {"remove": {"party": 1}}, {"replace": {"stay": {"number": 2, "with": stay}}}
    )) == ("no_such_party", said("no_such_party.number", number=1, parties=parties))  # fmt: skip


def test_a_number_where_every_party_in_force_is_removed_is_refused_naming_none():
    """Every party in force removed by the call, and one added: a number of an entry names no
    party, and no party in force is left to list."""
    removing = [{"remove": {"party": 1}}, {"remove": {"party": 2}}]
    adding = {"add": {"party": {"name": "Lea", "adults": 1}}}
    entry = stay_entry(parties=[1], parties_added=["Lea"])

    assert refusal_of(lambda: change(*removing, adding, {"add": {"stay": entry}}, writer=None)) == (
        "no_such_party", said("no_such_party.number_none", number=1)
    )  # fmt: skip


def test_own_dates_name_a_party_in_force_on_the_stay():
    read = trip_read(stated=anna_alone_on([2]))
    stay = with_of(shown_now(read)["stays"][0])
    stay["own_dates"] = [{"party": 2, "from_date": d(11).isoformat(), "to_date": None}]

    assert refusal_of(lambda: change({"replace": {"stay": {"number": 2, "with": stay}}},
                                     read=read)) == (
        "no_such_party", said("no_such_party.own_dates_number", number=2)
    )  # fmt: skip


def test_own_dates_naming_one_party_twice_are_refused():
    stay = with_of(shown_now()["stays"][0]) | {"rooms": 2}
    stay["own_dates"] = [
        {"party": 2, "from_date": d(11).isoformat(), "to_date": None},
        {"party": 2, "from_date": d(12).isoformat(), "to_date": None},
    ]

    assert refusal_of(lambda: change({"replace": {"stay": {"number": 2, "with": stay}}})) == (
        "party_named_twice", said("party_named_twice.number", number=2)
    )  # fmt: skip


def test_a_limit_with_neither_end_is_refused():
    read = trip_read(budgets=[budget(Everything(kind="everything"), at_most=limit(9))])

    assert refusal_of(lambda: change(
        {"replace": {"budget": {"target": "everything", "with": usd()}}}, read=read
    )) == ("limit_without_end", said("limit_without_end", coverage="the whole trip"))  # fmt: skip
    assert refusal_of(lambda: change({"add": {"stay": stay_entry(budget=usd())}})) == (
        "limit_without_end", said("limit_without_end", coverage="item 4")
    )  # fmt: skip


def test_the_parties_of_an_entry_come_before_a_limit_with_no_end():
    cause, _ = refusal_of(lambda: change(
        {"add": {"budget": {"target": "stays", **usd()}}},
        {"add": {"stay": stay_entry(parties=[9])}},
    ))  # fmt: skip

    assert cause == "no_such_party"


def test_an_amount_of_three_places_returns_the_contracts_error():
    read = trip_read(budgets=[budget(Everything(kind="everything"), at_most=limit(9))])

    with pytest.raises(ValidationError):
        change({"replace": {"budget": {"target": "everything", "with": usd(at_most="9.001")}}},
               read=read)  # fmt: skip
    with pytest.raises(ValidationError):
        change({"add": {"stay": stay_entry(city="Lisbon")}})


def test_an_item_not_restated_naming_a_party_removed_is_refused():
    assert refusal_of(lambda: change({"remove": {"party": 2}})) == (
        "item_names_removed_party",
        said("item_names_removed_party", name="David", item=said("part.flights", number=1)),
    )


def test_a_party_on_no_item_is_refused():
    assert refusal_of(lambda: change({"add": {"party": {"name": "Lea", "adults": 1}}})) == (
        "party_on_no_item", said("party_on_no_item", name="Lea")
    )  # fmt: skip


def test_a_budget_naming_an_item_leaving_or_covering_nothing_is_refused():
    on_items = trip_read(budgets=[budget(Items(kind="items", items=[2, 3]), at_most=limit(9))])
    on_stays = trip_read(budgets=[budget(Kinds(kind="kinds", kinds=["stay"]), at_most=limit(9))])

    assert refusal_of(lambda: change({"remove": {"stay": 3}}, read=on_items)) == (
        "budget_names_absent_item",
        said("budget_names_absent_item", coverage="items 2 and 3", number=3),
    )
    assert refusal_of(lambda: change({"remove": {"stay": 2}}, {"remove": {"stay": 3}},
                                     read=on_stays)) == (
        "budget_covers_nothing", said("budget_covers_nothing", coverage="the stays")
    )  # fmt: skip
    kept = change({"remove": {"stay": 3}}, {"remove": {"items_budget": [2, 3]}}, read=on_items)
    assert kept.requirements.budgets == []


def test_a_change_stating_nothing_new_is_refused():
    assert refusal_of(lambda: change()) == ("no_change", said("no_change"))
    party = with_of(shown_now()["parties"][0])
    cause, _ = refusal_of(lambda: change({"replace": {"party": {"number": 1, "with": party}}}))
    assert cause == "no_change"


def test_a_writer_of_no_party_before_or_after_the_call_is_refused_last():
    assert refusal_of(lambda: change({"add": {"wish": "x"}}, writer="Zoe")) == (
        "writer_not_a_party", said("writer_not_a_party", name="Zoe")
    )  # fmt: skip
    assert refusal_of(lambda: change(writer="Zoe"))[0] == "no_change"


# --- a new trip, checked by the same function


def opened(parties=None, journeys=(), stays=(), budgets=(), writer=None, today=TODAY):
    """A new trip composed, and the number of the party writing."""
    made = composing.opened(
        [composing.PartyStated.model_validate(p) for p in parties or [{"name": "Anna", "adults": 1}]],
        [composing.JourneyStated.model_validate(j) for j in journeys],
        [],
        [composing.StayStated.model_validate(s) for s in stays],
        [composing.BudgetStated.model_validate(b) for b in budgets],
        writer,
        today,
    )  # fmt: skip
    return made.requirements, made.written_by


def new_stay(**more) -> dict:
    return {"parties": ["Anna"], "city": "LIS", "check_in": d(10).isoformat(),
            "check_out": d(14).isoformat(), "rooms": 1, **more}  # fmt: skip


def test_a_new_stay_states_its_windows_and_own_dates_by_name():
    parties = [{"name": "Anna", "adults": 1}, {"name": "Lea", "adults": 1}]
    stay = new_stay(parties=["Anna", "Lea"], check_in_days_after=1, check_out_days_before=1,
                    own_dates=[{"party": "lea", "from_date": d(12).isoformat(), "to_date": None}])  # fmt: skip

    stated, writer = opened(parties, stays=[stay], writer="Lea")

    (item,) = stated.items
    assert (item.wanted.latest_check_in, item.wanted.earliest_check_out) == (d(11), d(13))
    assert item.parties == [Participation(party=1), Participation(party=2, from_date=d(12))]
    assert writer == 2


def test_a_new_trip_is_refused_in_the_order_of_its_checks():
    two = [{"name": "Anna", "adults": 1}, {"name": "anna", "adults": 1, "infants_held": -1}]
    assert refusal_of(lambda: opened(two, stays=[new_stay()])) == (
        "name_taken", said("name_taken.new", name="anna")
    )  # fmt: skip
    held = [{"name": "Anna", "adults": 1, "infants_held": -1}]
    assert refusal_of(lambda: opened(held, stays=[new_stay(check_in=d(1).isoformat())])) == (
        "count_below_zero", said("count_below_zero.infants", name="Anna")
    )  # fmt: skip
    assert refusal_of(lambda: opened(stays=[new_stay(check_out_days_after=-1)])) == (
        "count_below_zero", said("count_below_zero.stay", field="check_out_days_after", stay="LIS")
    )  # fmt: skip
    assert refusal_of(lambda: opened(stays=[new_stay(parties=["Zoe"])], today=d(11))) == (
        "date_before_today", said("date_before_today", field="check_in", date=d(10), today=d(11))
    )  # fmt: skip
    assert refusal_of(lambda: opened(stays=[new_stay(parties=["Zoe"])])) == (
        "no_such_party", said("no_such_party.name", name="Zoe")
    )  # fmt: skip
    assert refusal_of(lambda: opened(stays=[new_stay(parties=["Anna", "anna "])])) == (
        "party_named_twice", said("party_named_twice.name", name="anna")
    )  # fmt: skip
    dated = new_stay(own_dates=[{"party": "Zoe", "from_date": None, "to_date": None}])
    assert refusal_of(lambda: opened(stays=[dated])) == (
        "no_such_party", said("no_such_party.own_dates_name", name="Zoe")
    )  # fmt: skip
    twice = new_stay(own_dates=[{"party": "Anna", "from_date": None, "to_date": None},
                                {"party": "anna ", "from_date": None, "to_date": None}])  # fmt: skip
    assert refusal_of(lambda: opened(stays=[twice])) == (
        "party_named_twice", said("party_named_twice.name", name="anna")
    )  # fmt: skip
    assert refusal_of(lambda: opened(stays=[new_stay()], budgets=[
        {"target": "everything", "currency": "USD"}])) == (
        "limit_without_end", said("limit_without_end", coverage="the whole trip")
    )  # fmt: skip
    parties = [{"name": "Anna", "adults": 1}, {"name": "Lea", "adults": 1}]
    assert refusal_of(lambda: opened(parties, stays=[new_stay()])) == (
        "party_on_no_item", said("party_on_no_item", name="Lea")
    )  # fmt: skip
    flights_budget = {"target": "flights", **usd(at_most="9")}
    assert refusal_of(lambda: opened(stays=[new_stay()], budgets=[flights_budget])) == (
        "budget_covers_nothing", said("budget_covers_nothing", coverage="the flights")
    )  # fmt: skip
    with pytest.raises(ValidationError):
        opened(stays=[new_stay(city="Lisbon")], writer="Zoe")
    assert refusal_of(lambda: opened(stays=[new_stay()], writer="Zoe")) == (
        "writer_not_a_party", said("writer_not_a_party", name="Zoe")
    )  # fmt: skip


def test_a_new_trips_dates_on_the_day_are_accepted_and_each_date_before_it_refused():
    journey = {"origin": "NYC", "destination": "LIS", "departure_date": d(10).isoformat(),
               "parties": ["Anna"]}  # fmt: skip
    own = new_stay(own_dates=[{"party": "Anna", "from_date": d(11).isoformat(), "to_date": None}])

    opened(journeys=[journey], stays=[new_stay()], today=d(10))
    assert refusal_of(lambda: opened(journeys=[journey], today=d(11)))[1] == said(
        "date_before_today", field="departure_date", date=d(10), today=d(11)
    )
    assert refusal_of(lambda: opened(stays=[own], today=d(11)))[1].values["field"] == "check_in"
    late = new_stay(check_in=d(12).isoformat(), own_dates=own["own_dates"])
    assert refusal_of(lambda: opened(stays=[late], today=d(12)))[1] == said(
        "date_before_today", field="from_date", date=d(11), today=d(12)
    )


def test_a_new_trips_budgets_on_one_target_merge_end_by_end():
    budgets = [
        {"target": "stays", **usd(at_most="900")},
        {"target": "stays", **usd(at_least="100")},
    ]

    stated, _ = opened(stays=[new_stay()], budgets=budgets)

    (merged,) = stated.budgets
    assert (str(merged.at_most.amount.amount), str(merged.at_least.amount.amount)) == (
        "900.00",
        "100.00",
    )


def test_a_new_trip_is_shown_in_the_form_of_get_trip():
    stated, _ = opened(stays=[new_stay(budget=usd(at_most="500"))])

    shown = composing.shown(stated)

    assert list(shown) == ["parties", "flights", "stays", "budgets", "items_budgets"]
    assert shown["stays"][0]["stay"] == 1 and shown["stays"][0]["parties"] == [1]
    assert shown["items_budgets"][0]["items_budget"] == [1]


# --- the scope of a call, and a later call


def scope_of(*stated: dict) -> operations.Scope:
    return operations_scope(ops(*stated))


def operations_scope(made: list[Operation]) -> operations.Scope:
    return operations.scope(operations.read(made))


def test_a_later_call_naming_the_same_parts_is_inside_the_scope():
    staged = scope_of({"remove": {"stay": 2}}, {"add": {"wish": "Quiet."}})
    later = scope_of({"remove": {"stay": 2}}, {"add": {"wish": "Quiet, high up."}})

    assert operations.outside(later, staged) == []


def test_a_later_call_naming_fewer_parts_is_inside_and_narrows_the_scope():
    staged = scope_of({"remove": {"stay": 2}}, {"remove": {"stay": 3}})
    fewer = scope_of({"remove": {"stay": 2}})

    assert operations.outside(fewer, staged) == []
    assert operations.outside(scope_of({"remove": {"stay": 3}}), fewer) == [
        said("part.stay", number=3)
    ]


def test_a_later_call_naming_a_part_more_or_adding_more_of_a_kind_is_outside():
    staged = scope_of({"remove": {"stay": 2}}, {"add": {"party": {"name": "Lea", "adults": 1}}})
    later = scope_of(
        {"remove": {"stay": 2}},
        {"remove": {"wish": "w1"}},
        {"add": {"budget": {"target": "stays", **usd(at_most="9")}}},
        {"add": {"party": {"name": "Lea", "adults": 1}}},
        {"add": {"party": {"name": "Max", "adults": 1}}},
        {"add": {"party": {"name": "Ola", "adults": 1}}},
        {"add": {"wish": "Quiet."}},
    )

    assert operations.outside(later, staged) == [
        said("part.wish", id="w1"),
        said("part.budget", coverage="the stays"),
        said("added.party.many", count=2),
        said("added.wish.one"),
    ]
    assert operations.parts_named(staged) == [said("part.stay", number=2), said("added.party.one")]


def test_the_own_budget_of_an_item_added_is_a_part_added():
    """A budget stated on an item added names nothing in force, and is counted as a budget
    added: a later call stating it where the staged call did not is outside."""
    staged = scope_of({"add": {"stay": stay_entry()}})
    later = scope_of({"add": {"stay": stay_entry(budget=usd(at_most="300"))}})

    assert operations.outside(later, staged) == [said("added.budget.one")]
    assert operations.outside(staged, later) == []
    assert operations.parts_named(later) == [said("added.stay.one"), said("added.budget.one")]


@pytest.mark.parametrize("words", ["", "  "])
def test_a_wish_of_no_words_is_no_part_added(words):
    staged = scope_of({"remove": {"stay": 2}}, {"add": {"wish": words}})
    later = scope_of({"remove": {"stay": 2}}, {"add": {"wish": "Quiet."}})

    assert staged.added == {}
    assert operations.outside(later, staged) == [said("added.wish.one")]
