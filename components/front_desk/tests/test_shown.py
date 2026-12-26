"""The record of what was sent (design 06, Records, and Asking, refusing and showing): code shows
the customer what a new trip or a change holds, after the turn's `agent` entry, from the content
of the staging tool's answer alone.

- each kind of request sent has a renderer or stands among the kinds marked alone
  (`MARKER_ONLY`), and never both; a kind marked alone answers no field the customer is told,
  and every field of every staging tool's content is either told or named as not told;
- a turn staging a new trip or a change stores one record of what was sent for each, after its
  `agent` entry, announced as every record is; its `sent` items are unchanged; a rejection,
  ideas and help store none; a suggestion taken stores one only where it reopens an approved
  trip;
- its parts are code's lines and, for each party's name, a quoted part naming the request;
- a value filled by code is marked as arranged by the agency (one room for one adult, flights cut
  at the limit, a budget's coverage following its journeys); a change reopening an approved trip
  says so; a flights item replaced says that its other journeys are planned again; words about
  wishes passed on are said to be passed on as said;
- a budget whose coverage followed its journeys is told once, never also as removed and added;
- every field the record shows tells two new trips apart, and two changes apart, a budget
  replaced in one currency and in another among them;
- over the seeded calls of `test_stated.py`, the record names every party (in a quoted part),
  item and budget of the content, and no party's name stands in a line of code's.
"""

import collections
import copy
import re
from datetime import date
from typing import get_args

import pytest
import scripted
from conftest import ANNA
from facts import REFERENCE, TRIP_ID, moved, option, suggestion, the_picks, wish
from front_desk import agent, coverage, notifications, operations, records, shown
from front_desk import requirements as composing
from front_desk.messages import Message, Part
from front_desk.sentences import ALL
from scripted import call
from test_grouping import BEFORE, FIVE, changed, five_read, on, replaced
from test_stated import changes, new_trips, reading
from test_trip_tools import replace, shown_part
from travel_agency.events.booking import Budget, Items, TripRequested
from travel_agency.events.planning import Money, PriceLimit
from travel_agency.events.customer import RequestSent
from trips_read import proposal, trip_read

TODAY = date(2027, 2, 1)
SENT = "customer.ChatFrontDeskSent"
FIRST = f"{REFERENCE}-1"


def said(name: str, **values) -> str:
    return ALL[name].of(**values).text


# --- the request kinds


def test_each_kind_of_request_has_a_renderer_or_is_marked_alone_and_never_both():
    kinds = set(get_args(RequestSent))

    assert set(shown.RENDERERS) | shown.MARKER_ONLY == kinds
    assert not set(shown.RENDERERS) & shown.MARKER_ONLY


def test_every_field_of_a_content_is_told_or_named_as_not_told_and_never_both():
    assert not shown.TOLD & set(shown.NOT_TOLD)


SUGGESTED = suggestion("Stay 3 a day later", "Item 3 a day later.", moved(1, 3))
NEW_TRIP = call(
    "request_trip",
    budgets=[],
    parties=[{"name": "Anna", "adults": 1, "children": []}],
    stays=[{"parties": ["Anna"], "city": "LIS", "check_in": "2027-03-10",
            "check_out": "2027-03-14", "rooms": None}],
)  # fmt: skip
CHANGE = call(
    "change_trip",
    trip_reference=REFERENCE,
    reason="Quiet.",
    operations=[{"add": {"wish": "A quiet room."}}],
    written_by=None,
)
EACH_KIND: dict[str, dict] = {
    "new_trip": NEW_TRIP,
    "trip_change": CHANGE,
    "suggestion_taken": call("take_suggestion", trip_reference=REFERENCE, suggestion=1),
    "proposal_rejection": call("reject_proposal", proposal_reference=FIRST, reason="Too early."),
    "ideas": call("request_inspiration", origin="Boston", preferences="Sun.", budget_usd=3000),
    "help": call("request_support", summary="A refund", details="Cancelled.",
                 trip_reference=REFERENCE),
}  # fmt: skip


def a_trip(**read) -> dict:
    """Anna's trip, its first proposal holding one option and one suggestion."""
    choices = proposal(1, [option(1, the_picks())], suggestions=[SUGGESTED])
    return trip_read(proposals=[choices], **read)


async def turn_of(talking, said: str, *calls: dict) -> list[dict]:
    """One message of Anna's: the scripted model makes the calls given in one response, then
    answers with words. Returns the rows stored by the turn."""
    before = len(talking.messages(ANNA))
    scripted.script(scripted.answers(*calls, last_contains=[said]), scripted.says("Noted."))
    await talking.say(ANNA, said, f"chat-{before}")
    await talking.settled()
    assert talking.broker.failed == [] and talking.broker.unprocessable == []
    return talking.messages(ANNA)[before:]


def answers_of(rows: list[dict]) -> list[dict]:
    """The answers stored with the calls of a turn's `run` entry, in order."""
    return [made["answer"] for row in rows if row["kind"] == "run"
            for step in row["steps"] for made in step["calls"]]  # fmt: skip


@pytest.mark.parametrize("kind", sorted(EACH_KIND))
async def test_each_field_of_a_staging_tools_content_is_told_or_named_as_not_told(
    talking, trips, kind
):
    """A kind marked alone answers no field told to the customer: a field told would need a
    record."""
    trips.add(ANNA, TRIP_ID, a_trip())

    (answer,) = answers_of(await turn_of(talking, "Please see to it.", EACH_KIND[kind]))

    assert answer["request"] == kind
    assert set(answer["content"]) <= shown.TOLD | set(shown.NOT_TOLD)
    if kind in shown.MARKER_ONLY:
        assert not set(answer["content"]) & shown.TOLD


# --- the record of a turn, through the activator


@pytest.mark.parametrize("kind", ["new_trip", "trip_change"])
async def test_a_new_trip_or_a_change_is_followed_by_its_record_after_the_agent_entry(
    talking, trips, kind
):
    trips.add(ANNA, TRIP_ID, a_trip())

    rows = await turn_of(talking, "Please see to it.", EACH_KIND[kind])

    assert [row["kind"] for row in rows] == ["customer", "run", "agent", "record"]
    agent_entry, record = rows[2], rows[3]
    assert [item["request"] for item in agent_entry["sent"]] == [kind]
    assert record["record_type"] == "request_sent"
    assert record["turn"] == agent_entry["turn"]
    if kind == "trip_change":
        assert (record["trip_id"], record["reference"]) == (TRIP_ID, REFERENCE)
    else:
        assert "trip_id" not in record and "reference" not in record
    assert "event_id" not in record and "event_type" not in record
    announced = talking.broker.of_type(SENT)[-1].data
    assert announced == {"customer_id": ANNA, "seq": record["seq"], "text": record["content"],
                         "kind": "record"}  # fmt: skip
    Message.model_validate(record)


@pytest.mark.parametrize("kind", ["proposal_rejection", "ideas", "help", "suggestion_taken"])
async def test_a_request_with_no_record_is_marked_alone(talking, trips, kind):
    trips.add(ANNA, TRIP_ID, a_trip())

    rows = await turn_of(talking, "Please see to it.", EACH_KIND[kind])

    assert [row["kind"] for row in rows] == ["customer", "run", "agent"]


async def test_a_suggestion_taken_reopening_an_approved_trip_is_followed_by_one_line(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, a_trip(status="approved"))

    rows = await turn_of(talking, "The first one.", EACH_KIND["suggestion_taken"])

    assert [row["kind"] for row in rows] == ["customer", "run", "agent", "record"]
    assert [part["text"] for part in rows[3]["parts"]] == [said("shown.reopens")]
    assert (rows[3]["trip_id"], rows[3]["reference"]) == (TRIP_ID, REFERENCE)


async def test_one_record_follows_each_request_of_a_turn_in_the_order_of_the_calls(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())

    rows = await turn_of(talking, "Both, please.", EACH_KIND["new_trip"], EACH_KIND["ideas"],
                         EACH_KIND["trip_change"])  # fmt: skip

    assert [row["kind"] for row in rows] == ["customer", "run", "agent", "record", "record"]
    assert [row.get("trip_id") for row in rows[3:]] == [None, TRIP_ID]


# --- the parts: code's lines, and each party's name quoted from the request


def a_new_trip(arguments: dict) -> dict:
    """The content of the new trip composed from the arguments, as `request_trip` answers it."""
    made = composing.opened(
        [composing.PartyStated.model_validate(each) for each in arguments["parties"]],
        [composing.JourneyStated.model_validate(each) for each in arguments["journeys"]],
        [composing.FlightsGroup.model_validate(each) for each in arguments["bought_together"]],
        [composing.StayStated.model_validate(each) for each in arguments["stays"]],
        [composing.BudgetStated.model_validate(each) for each in arguments["budgets"]],
        None,
        TODAY,
    )
    return agent.new_trip_content(requested(made, arguments.get("wishes")), made)


def requested(made: composing.Opened, wishes: str | None) -> TripRequested:
    return TripRequested(
        **made.requirements.model_dump(),
        conversation_id="conversation-1",
        customer_id=ANNA,
        preferences=agent.words_of(wishes),
        written_by=made.written_by,
    )


def end(amount: str, firm: bool) -> dict:
    return {"amount": amount, "firm": firm}


BASE = {
    "parties": [
        {"name": "Anna", "adults": 2, "children": [5], "infants_held": 1},
        {"name": "David", "adults": 1, "children": []},
    ],
    "journeys": [
        {"origin": "NYC", "destination": "LIS", "departure_date": "2027-04-10",
         "parties": ["Anna", "David"]},
        {"origin": "LIS", "destination": "NYC", "departure_date": "2027-04-17",
         "parties": ["Anna", "David"]},
    ],
    "bought_together": [],
    "stays": [
        {"parties": ["Anna", "David"], "city": "LIS", "check_in": "2027-04-12",
         "check_out": "2027-04-16", "rooms": 2,
         "own_dates": [{"party": "David", "from_date": "2027-04-13", "to_date": None}]},
    ],
    "budgets": [
        {"target": "everything", "currency": "USD", "at_most": end("3000", True),
         "at_least": end("1000", False)},
    ],
}  # fmt: skip


def code_text(parts: list[Part]) -> str:
    return "\n".join(part.text for part in parts if part.quoted_from is None)


def test_a_party_s_name_is_a_quoted_part_naming_the_request_and_no_line_of_code_s():
    parts = shown.parts("new_trip", a_new_trip(BASE))

    assert [p.text for p in parts if p.quoted_from is not None] == ["Anna", "David"]
    assert {p.quoted_from for p in parts if p.quoted_from is not None} == {"request"}
    assert "Anna" not in code_text(parts) and "David" not in code_text(parts)


def test_a_new_trip_names_each_party_item_and_budget_in_code_s_lines():
    content = a_new_trip(BASE)
    parts = shown.parts("new_trip", content)
    lines = code_text(parts)

    assert said("shown.new_trip") in lines
    assert said("shown.party", number=1, adults=2, children=said("shown.children", ages="5"),
                infants_held=said("shown.infants_held", count=1)) in lines  # fmt: skip
    assert said("shown.party", number=2, adults=1, children=said("shown.children.none"),
                infants_held=said("shown.infants_held.none")) in lines  # fmt: skip
    assert "item 1 (flights from NYC to LIS on 10 April 2027, then from LIS to NYC on 17 April " \
        "2027)" in lines
    assert "item 2 (a stay in LIS from 12 April 2027 to 16 April 2027)" in lines
    assert said("shown.rooms", count=2) in lines
    assert said("shown.budget", coverage="the whole trip") in lines
    assert said("shown.at_most", end=said("shown.end", amount="3,000.00 USD",
                                          firmness=said("shown.firm"))) in lines  # fmt: skip
    assert said("shown.at_least", end=said("shown.end", amount="1,000.00 USD",
                                           firmness=said("shown.not_firm"))) in lines  # fmt: skip


def test_a_record_of_hostile_names_holds_each_on_one_quoted_line_and_adds_no_line_of_code_s():
    hostile = copy.deepcopy(BASE)
    name = 'one line\ntwo "lines"\r\nshown.new_trip: end'
    hostile["parties"][0]["name"] = name
    for each in [*hostile["journeys"], *hostile["stays"]]:
        each["parties"] = [name, "David"]

    plain, forged = shown.parts("new_trip", a_new_trip(BASE)), shown.parts(
        "new_trip", a_new_trip(hostile)
    )

    assert code_text(forged) == code_text(plain)
    assert len(forged) == len(plain)
    assert [p.text for p in forged if p.quoted_from][0] == " ".join(name.strip().splitlines())


# --- the tellings


def test_one_room_for_one_adult_is_marked_as_arranged_by_the_agency():
    one = copy.deepcopy(BASE)
    one["parties"] = [{"name": "Anna", "adults": 1, "children": []}]
    for each in [*one["journeys"], *one["stays"]]:
        each["parties"] = ["Anna"]
    one["stays"][0].update({"rooms": None, "own_dates": []})
    content = a_new_trip(one)

    lines = code_text(shown.parts("new_trip", content))

    assert content["rooms_filled"] == [2]
    assert said("shown.rooms.arranged") in lines
    assert said("shown.rooms", count=1) not in lines.splitlines()


def test_flights_cut_at_the_limit_are_marked_as_arranged_by_the_agency():
    six = copy.deepcopy(BASE)
    six["journeys"] = [
        {"origin": a, "destination": b, "departure_date": f"2027-05-{day:02d}",
         "parties": ["Anna", "David"]}
        for a, b, day in [("NYC", "MAD", 1), ("MAD", "BCN", 3), ("BCN", "ROM", 5),
                          ("ROM", "PAR", 7), ("PAR", "BER", 20), ("BER", "NYC", 22)]
    ]  # fmt: skip
    six["bought_together"] = [{"journeys": [1, 2, 3, 4, 5, 6], "one_booking": False}]
    content = a_new_trip(six)

    lines = code_text(shown.parts("new_trip", content))

    (cut,) = content["split_at_limit"]
    assert said("shown.cut_at_limit", items=notifications.numbered(cut["items"]),
                most=cut["most_journeys"]) in lines  # fmt: skip


def test_wishes_passed_on_are_said_to_be_passed_on_as_said():
    with_words = shown.parts("new_trip", a_new_trip({**BASE, "wishes": "A quiet room."}))
    without = shown.parts("new_trip", a_new_trip(BASE))

    assert said("shown.wishes_passed_on") in code_text(with_words)
    assert said("shown.wishes_passed_on") not in code_text(without)
    assert "quiet" not in code_text(with_words)


def test_wishes_withdrawn_are_counted_and_neither_their_words_nor_their_ids_shown():
    read = trip_read(wishes=[wish("w1", "A quiet room")])
    named = operations.read([operations.Operation.model_validate({"remove": {"wish": "w1"}})])
    content = operations.changed(operations.start(read), named, None, TODAY).content

    lines = code_text(shown.parts("trip_change", content, TRIP_ID))

    assert said("shown.wishes_withdrawn", count=1) in lines
    assert "quiet" not in lines and "w1" not in lines


def a_change(*stated: dict, read: dict | None = None) -> dict:
    return changed(read or five_read(), *stated).content


def test_a_change_names_its_trip_and_each_part_added_replaced_and_removed():
    content = a_change(replaced(1, ("NYC", "LIS", 2), ("LIS", "NYC", 29)),
                       {"remove": {"flights": 3}})  # fmt: skip

    lines = code_text(shown.parts("trip_change", content, TRIP_ID))

    assert said("shown.change", reference=REFERENCE) in lines
    assert said("shown.replaced") in lines and said("shown.removed") in lines
    route = notifications.joined([said("shown.leg", origin="NYC", destination="LIS"),
                                  said("shown.leg", origin="LIS", destination="NYC")])  # fmt: skip
    assert said("shown.replaced.flights", item=1, route=route) in lines
    assert said("shown.journey_changed", journey=2, field=said("shown.field.departure_date"),
                was="30 March 2027", now="29 March 2027") in lines  # fmt: skip
    assert "item 3 (flights from OPO to LIS on 20 March 2027)" in lines


def test_a_flights_item_replaced_says_its_other_journeys_are_planned_again():
    content = a_change(replaced(1, ("NYC", "LIS", 2), ("LIS", "NYC", 29)))

    lines = code_text(shown.parts("trip_change", content, TRIP_ID))

    assert said("shown.planned_again", item=1) in lines


def test_a_budget_s_coverage_following_its_journeys_is_marked_as_arranged_by_the_agency():
    content = a_change(replaced(2, *BEFORE, *FIVE), read=five_read([on(2)]))

    lines = code_text(shown.parts("trip_change", content, TRIP_ID))

    assert content["coverage_followed"] == [{"was": [2], "now": [2, 4]}]
    assert said("shown.coverage_followed", was="item 2", now="items 2 and 4") in lines


def test_a_budget_s_coverage_following_its_journeys_is_told_once_never_as_removed_and_added():
    content = a_change(replaced(2, *BEFORE, *FIVE), read=five_read([on(2)]))

    lines = code_text(shown.parts("trip_change", content, TRIP_ID)).splitlines()

    assert said("shown.budget", coverage="item 2") not in lines
    assert said("shown.budget", coverage="items 2 and 4") not in lines
    assert said("shown.removed") not in lines
    assert lines.count(said("shown.coverage_followed", was="item 2", now="items 2 and 4")) == 1


def test_a_change_reopening_an_approved_trip_says_so():
    approved = five_read()
    approved["status"] = "approved"

    reopening = a_change({"remove": {"flights": 3}}, read=approved)
    not_approved = a_change({"remove": {"flights": 3}})

    told, not_told = (shown.parts("trip_change", each, TRIP_ID)
                      for each in (reopening, not_approved))  # fmt: skip

    assert said("shown.reopens") in code_text(told)
    assert said("shown.reopens") not in code_text(not_told)


def test_a_change_names_every_party_of_the_trip_quoted_from_the_request():
    parts = shown.parts("trip_change", a_change({"remove": {"flights": 3}}), TRIP_ID)

    assert [p.text for p in parts if p.quoted_from == "request"] == ["Anna", "David"]
    assert said("shown.party_named", number=1) in code_text(parts)


# --- days counted by a fragment of one or of many


def days(count: int) -> str:
    return said("shown.days.one") if count == 1 else said("shown.days.many", count=count)


def test_a_window_counts_its_days_by_the_fragment_of_one_day_or_of_many():
    windows = copy.deepcopy(BASE)
    windows["journeys"][0].update(days_before=1, days_after=0)
    windows["journeys"][1].update(days_before=2, days_after=1)
    windows["stays"][0].update(check_out_days_before=1, check_out_days_after=3)

    lines = code_text(shown.parts("new_trip", a_new_trip(windows))).splitlines()

    first, second = (
        {"origin": each["origin"], "destination": each["destination"]}
        for each in windows["journeys"][:2]
    )
    assert said("shown.journey_window", journey=1, **first, days_before=days(1),
                days_after=days(0)) in lines  # fmt: skip
    assert said("shown.journey_window", journey=2, **second, days_before=days(2),
                days_after=days(1)) in lines  # fmt: skip
    assert said("shown.check_out_window", days_before=days(1), days_after=days(3)) in lines


def test_a_journey_of_a_flights_item_replaced_whole_counts_its_days_by_one_or_many():
    journey = {"origin": "NYC", "destination": "LIS", "departure_date": "2027-03-02",
               "days_before": 1, "days_after": 3}  # fmt: skip

    assert shown.journey_words(journey) == said(
        "shown.journey", origin="NYC", destination="LIS", date="2 March 2027",
        days_before=days(1), days_after=days(3),
    )  # fmt: skip


def journeys_replaced(days_before: int) -> str:
    """The record of item 3's one journey replaced by two, the second leaving up to
    `days_before` days earlier."""
    operation = replaced(3, ("OPO", "LIS", 20), ("LIS", "OPO", 22))
    operation["replace"]["flights"]["with"]["journeys"][1]["days_before"] = days_before
    return code_text(shown.parts("trip_change", a_change(operation), TRIP_ID))


def test_a_journey_of_a_flights_item_replaced_whole_with_no_window_leaves_the_window_out():
    lines = journeys_replaced(0).splitlines()

    assert not any(days(0) in line for line in lines)
    was = said("shown.journey.no_window", origin="OPO", destination="LIS", date="20 March 2027")
    now = notifications.joined(
        [was, said("shown.journey.no_window", origin="LIS", destination="OPO",
                   date="22 March 2027")]  # fmt: skip
    )
    assert said("shown.changed", field=said("shown.field.journeys"), was=was, now=now) in lines


def test_a_journey_of_a_flights_item_replaced_whole_with_a_window_shows_it():
    lines = journeys_replaced(2).splitlines()

    was = said("shown.journey.no_window", origin="OPO", destination="LIS", date="20 March 2027")
    now = notifications.joined(
        [was, said("shown.journey", origin="LIS", destination="OPO", date="22 March 2027",
                   days_before=days(2), days_after=days(0))]  # fmt: skip
    )
    assert said("shown.changed", field=said("shown.field.journeys"), was=was, now=now) in lines


# --- every field shown tells two requests apart


def varied(change) -> dict:
    arguments = copy.deepcopy(BASE)
    change(arguments)
    return arguments


VARIED = {
    "an end's firmness": lambda a: a["budgets"][0]["at_most"].update(firm=False),
    "the highest amount": lambda a: a["budgets"][0]["at_most"].update(amount="3500"),
    "the lowest amount": lambda a: a["budgets"][0]["at_least"].update(amount="1200"),
    "the currency": lambda a: a["budgets"][0].update(currency="EUR"),
    "the coverage": lambda a: a["budgets"][0].update(target="stays"),
    "a journey's earlier days": lambda a: a["journeys"][0].update(days_before=1),
    "a journey's later days": lambda a: a["journeys"][1].update(days_after=2),
    "a journey's day": lambda a: a["journeys"][1].update(departure_date="2027-04-18"),
    "a stay's check-in": lambda a: a["stays"][0].update(check_in="2027-04-13"),
    "a stay's check-out": lambda a: a["stays"][0].update(check_out="2027-04-15"),
    "a stay's check-in earlier days": lambda a: a["stays"][0].update(check_in_days_before=1),
    "a stay's check-in later days": lambda a: a["stays"][0].update(check_in_days_after=1),
    "a stay's check-out earlier days": lambda a: a["stays"][0].update(check_out_days_before=1),
    "a stay's check-out later days": lambda a: a["stays"][0].update(check_out_days_after=1),
    "a stay's own dates": lambda a: a["stays"][0]["own_dates"][0].update(from_date="2027-04-14"),
    "a stay's own end": lambda a: a["stays"][0]["own_dates"][0].update(to_date="2027-04-15"),
    "a stay's rooms": lambda a: a["stays"][0].update(rooms=3),
    "a stay's city": lambda a: a["stays"][0].update(city="OPO"),
    "a child's age": lambda a: a["parties"][0].update(children=[6]),
    "a child more": lambda a: a["parties"][0].update(children=[5, 5]),
    "the infants held": lambda a: a["parties"][0].update(infants_held=2),
    "the adults": lambda a: a["parties"][1].update(adults=2),
}


@pytest.mark.parametrize("field", sorted(VARIED))
def test_each_field_shown_tells_two_requests_apart(field):
    base = shown.parts("new_trip", a_new_trip(BASE))
    other = shown.parts("new_trip", a_new_trip(varied(VARIED[field])))

    assert code_text(other) != code_text(base)


# --- every field shown tells two changes apart

IN_FORCE_BUDGET = {"currency": "USD", "at_most": end("900", False), "at_least": None}


def a_trip_in_force(currency: str = "USD") -> dict:
    """Anna's trip of `facts`, a budget of at most 900 in `currency` on its stay 2."""
    price = PriceLimit(amount=Money(amount="900", currency=currency), firm=False)
    return trip_read(budgets=[Budget(covers=Items(kind="items", items=[2]), at_most=price)])


def base_change() -> list[dict]:
    """A change replacing a party, a flights item, a stay and a budget on items, each in one
    field or more."""
    read = a_trip_in_force()
    flights = shown_part("flights", 1, read)
    flights["journeys"][1]["departure_date"] = "2027-03-18"
    stay = {**shown_part("stays", 2, read), "rooms": 2, "check_out": "2027-03-13"}
    budget = {**IN_FORCE_BUDGET, "at_most": end("1200", False)}
    return [
        replace("party", 1, {**shown_part("parties", 1, read), "adults": 2}),
        replace("flights", 1, flights),
        replace("stay", 2, stay),
        {"replace": {"items_budget": {"items": [2], "with": budget}}},
    ]


def the_with(operations: list[dict], at: int) -> dict:
    """The part stated by the replacement at `at`, from 0."""
    (under,) = operations[at]["replace"].values()
    return under["with"]


VARIED_CHANGE = {
    "the adults": lambda o: the_with(o, 0).update(adults=3),
    "a child more": lambda o: the_with(o, 0).update(children=[4]),
    "the infants held": lambda o: the_with(o, 0).update(infants_held=1),
    "a journey's day": lambda o: the_with(o, 1)["journeys"][1].update(departure_date="2027-03-19"),
    "a journey's earlier days": lambda o: the_with(o, 1)["journeys"][1].update(days_before=1),
    "a journey's later days": lambda o: the_with(o, 1)["journeys"][1].update(days_after=2),
    "a stay's check-out": lambda o: the_with(o, 2).update(check_out="2027-03-12"),
    "a stay's check-out earlier days": lambda o: the_with(o, 2).update(check_out_days_before=1),
    "a stay's check-out later days": lambda o: the_with(o, 2).update(check_out_days_after=1),
    "a stay's rooms": lambda o: the_with(o, 2).update(rooms=3),
    "a stay's own dates": lambda o: the_with(o, 2).update(
        own_dates=[{"party": 2, "from_date": "2027-03-11", "to_date": None}]
    ),
    "the highest amount": lambda o: the_with(o, 3).update(at_most=end("1300", False)),
    "an end's firmness": lambda o: the_with(o, 3).update(at_most=end("1200", True)),
    "the lowest amount": lambda o: the_with(o, 3).update(at_least=end("100", False)),
}


def change_record(read: dict, operations: list[dict]) -> str:
    return code_text(shown.parts("trip_change", changed(read, *operations).content, TRIP_ID))


@pytest.mark.parametrize("field", sorted(VARIED_CHANGE))
def test_each_field_shown_tells_two_changes_apart(field):
    operations = base_change()
    VARIED_CHANGE[field](operations)

    assert change_record(a_trip_in_force(), operations) != change_record(
        a_trip_in_force(), base_change()
    )


def test_a_budget_replaced_in_one_currency_and_another_tells_two_changes_apart():
    """The budget in force and its replacement both in euros, against both in dollars: the
    currency is no field differing, and the record shows it all the same."""
    in_euros = base_change()
    the_with(in_euros, 3).update(currency="EUR")

    assert change_record(a_trip_in_force("EUR"), in_euros) != change_record(
        a_trip_in_force(), base_change()
    )


# --- over the seeded calls of `test_stated.py`


def quoted_names(parts: list[Part]) -> list[str]:
    return [part.text for part in parts if part.quoted_from == "request"]


def named_in_code(parts: list[Part], names: list[str]) -> list[str]:
    """The names standing as a whole word in a line of code's."""
    lines = code_text(parts)
    return [name for name in names if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", lines)]


def budget_words(budget: dict) -> str:
    if "budget" in budget:
        return coverage.words(composing.TARGETS[budget["budget"]])
    return coverage.words(Items(kind="items", items=budget["items_budget"]))


def test_a_seeded_new_trip_s_record_names_every_party_item_and_budget():
    recorded, reached = 0, collections.Counter()
    for seed, arguments, made in new_trips():
        if reading(made) != "accepted":
            continue
        content = agent.new_trip_content(requested(made, arguments["wishes"]), made)
        parts = shown.parts("new_trip", content)
        names = [party["name"] for party in content["parties"]]
        lines = code_text(parts)
        assert quoted_names(parts) == names, seed
        assert named_in_code(parts, names) == [], seed
        for item in made.requirements.items:
            assert notifications.an_item(item) in lines, (seed, item.item)
        for budget in [*content["budgets"], *content["items_budgets"]]:
            assert said("shown.budget", coverage=budget_words(budget)) in lines, seed
        if arguments["wishes"] and arguments["wishes"].strip():
            assert arguments["wishes"].strip() not in "\n".join(p.text for p in parts), seed
        assert arranged(lines, content) == len(content["rooms_filled"]), seed
        reached.update(filled=bool(content["rooms_filled"]), cut=bool(content["split_at_limit"]))
        recorded += 1
    assert recorded >= 1000
    assert reached["filled"] and reached["cut"], reached


def arranged(lines: str, content: dict) -> int:
    """The count of stays marked as given one room by the agency, after each group of flights
    cut at the limit is found marked as so cut."""
    for cut in content["split_at_limit"]:
        items = notifications.numbered(cut["items"])
        assert said("shown.cut_at_limit", items=items, most=cut["most_journeys"]) in lines
    return lines.split("\n").count(said("shown.rooms.arranged"))


def parts_of_kind(part: dict) -> str:
    return next(key for key in shown.KINDS if key in part)


def test_a_seeded_change_s_record_names_every_party_and_each_part_it_holds():
    recorded, reached = 0, collections.Counter()
    for seed, before, stated, made in changes():
        if reading(made) != "accepted":
            continue
        content = made.content
        parts = shown.parts("trip_change", content, TRIP_ID)
        names = [party["name"] for party in content["party_names"]]
        lines = code_text(parts)
        assert names == quoted_names(parts)[-len(names):], seed
        every = names + [p.name for p in before.parties]
        assert named_in_code(parts, every) == [], seed
        followed = {tuple(each[side]) for each in content["coverage_followed"]
                    for side in ("was", "now")}  # fmt: skip
        for part in [*content["added"], *content["removed"]]:
            kind = parts_of_kind(part)
            if kind in ("flights", "stay"):
                assert f"item {part[kind]} (" in lines, (seed, part)
            elif kind == "items_budget" and tuple(part[kind]) in followed:
                told = said("shown.budget", coverage=budget_words(part))
                assert told not in lines.splitlines(), (seed, part)
            elif kind != "party":
                assert said("shown.budget", coverage=budget_words(part)) in lines, (seed, part)
        for part in content["replaced"]:
            if parts_of_kind(part) == "party":
                assert part["name"] in quoted_names(parts), (seed, part)
        shown_stays = {part["stay"] for part in [*content["added"], *content["replaced"]]
                       if "stay" in part}  # fmt: skip
        filled = [number for number in content["rooms_filled"] if number in shown_stays]
        assert arranged(lines, content) == len(filled), seed
        for each in content["coverage_followed"]:
            was, now = shown.items_words(each["was"]), shown.items_words(each["now"])
            assert said("shown.coverage_followed", was=was, now=now) in lines, seed
        reached.update(filled=bool(filled), cut=bool(content["split_at_limit"]))
        recorded += 1
    assert recorded >= 1000
    assert reached["filled"] and reached["cut"], reached


# --- the writer


def test_the_record_is_written_by_records_from_its_parts_and_its_trip():
    parts = [Part(text="a line")]

    assert records.request_sent(parts, TRIP_ID) == {
        "kind": "record", "record_type": "request_sent", "parts": parts, "content": "a line",
        "trip_id": TRIP_ID, "reference": REFERENCE,
    }  # fmt: skip
    assert "trip_id" not in records.request_sent(parts, None)

