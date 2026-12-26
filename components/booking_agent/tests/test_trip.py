"""The Trip as plain Python: its state, its status, and the operations `open`, `scope_wishes`,
`request_planning`, `record_answer` and `change`, with their guards. The wishes read and kept
by a change are tested in `test_wishes.py`. Every expected value is
written by hand. Today is 1 February 2027 on the Trip's clock; the trips travel in March 2027
(d(10) is 10 March)."""

import ast
import inspect
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from agentic_eda import eda
from agentic_eda.envelope import ContextAttributes
from agentic_eda.state import Refused
from booking_agent import trip as trip_module
from booking_agent.pricing import fare_code
from booking_agent.trip import (
    AcceptedOption,
    AwaitedRequest,
    Brief,
    Clarification,
    ItemAnswer,
    ItemRecord,
    Plan,
    Proposal,
    ReadWish,
    RecordedPlan,
    Trip,
)
from pydantic import ValidationError
from conftest import ANNA, DAVID, J, P, budget, d, flights, limit, stay, usd
from conftest import trip as trip_of
from travel_agency.event_types import TRIP_CHANGE_REQUESTED
from travel_agency.events import booking, planning
from travel_agency.events.booking import (
    Items,
    Party,
    Pick,
    TripActionRefused,
    TripChanged,
    TripItinerary,
    TripRequirements,
    WholeTrip,
    Wish,
)
from travel_agency.events.planning import FlightsWanted, PlanRequested, PriceRange, StayWanted
from trips import (
    NOW,
    STATED,
    Ids,
    answer_all,
    answered,
    by_item,
    change_requested,
    ids,
    judged_across,
    judged_on_item,
    opened,
    quoted_stay,
    rejected,
    requested,
    selected,
)


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(trip_module, "now", lambda: NOW)


def answer(item: int, applies: bool) -> ItemAnswer:
    return ItemAnswer(item=item, applies=applies, reason="read from the words")


def for_items(wish: str, *applying: int, items: int = 3) -> ReadWish:
    """A wish of Anna's scoped item by item: it applies to the items named and to no other."""
    answers = [answer(n, n in applying) for n in range(1, items + 1)]
    return ReadWish(wish=wish, asked_by=[ANNA], strength="important", scope="items", items=answers)


def across(wish: str) -> ReadWish:
    return ReadWish(wish=wish, asked_by=[ANNA], strength="important", scope="trip", items=[])


def on_items(id: str, words: str, *items: int) -> Wish:
    """A wish of Anna's as the Trip records it, on the items named."""
    applies_to = Items(kind="items", items=list(items))
    return Wish(id=id, words=words, asked_by=[ANNA], applies_to=applies_to, strength="important")


def on_the_trip(id: str, words: str, by=(ANNA,)) -> Wish:
    """A wish as the Trip records it, judged across the trip."""
    applies_to = WholeTrip(kind="trip")
    return Wish(id=id, words=words, asked_by=list(by), applies_to=applies_to, strength="important")


def changing(trip, requirements, **options) -> TripChanged:
    """A change accepted, with no merge due: its revision put in force and its fact composed, no
    plan request made yet."""
    refusal = trip.change(change_requested(trip, requirements, **options))
    assert refusal is None, refusal
    return trip.changed()


def approved(trip: Trip, plans: list[Plan]) -> Trip:
    """The trip with a proposal of one option for the requirements in force, the option accepted:
    the state left by an approval."""
    picks = [
        Pick(
            item=plan.item, offered=plan.alternatives[0].offered, fare=plan.alternatives[0].fares[0]
        )
        for plan in plans
    ]
    option = TripItinerary(
        rank=1,
        label="the first",
        rationale="planned",
        picks=picks,
        total=usd(100 * len(picks)),
        gives_up=[],
        broken_limits=[],
    )
    trip.proposals.append(
        Proposal(
            requirements_revision=trip.requirements_revision,
            proposed_at=NOW,
            plans=[plan.request_id for plan in plans],
            options=[option],
            codes=[[fare_code(plan.item, 0, 0) for plan in plans]],
            suggestions=[],
        )
    )
    trip.accepted = AcceptedOption(proposal=1, rank=1, picks=picks, accepted_at=NOW)
    assert trip.status == "approved"
    return trip


# --- the requirements of the tests

# Anna flies from New York to Lisbon on the 10th and home on the 14th, staying between.
SOLO = trip_of(flights(1, [P(ANNA)], J(10), J(14)), stay(2, [P(ANNA)], 10, 14))

# Anna and David fly out on the 10th and home on the 14th, and share a stay between.
PAIR = trip_of(flights(1, [P(ANNA), P(DAVID)], J(10), J(14)), stay(2, [P(ANNA), P(DAVID)], 10, 14))

# Anna and David each fly on a ticket of their own and share a stay.
SHARED = trip_of(
    flights(1, [P(ANNA)], J(10), J(17)),
    flights(2, [P(DAVID)], J(10), J(17)),
    stay(3, [P(ANNA), P(DAVID)], 10, 17),
)
SHARED_WORDS = "Anna wants a window seat; a quiet hotel; nothing too dear overall"


# --- the state


def test_a_plan_request_holds_its_items_brief():
    """The stay states no rooms, so its brief has one room a party; the people are counted
    over its parties; no budget and no wish, so no price range and the sentence that no wish
    applies."""
    _, asked = opened(PAIR)
    stay_asked = by_item(asked)[2]
    assert stay_asked.request == PlanRequested(
        wanted=StayWanted(kind="stay", city="LIS", check_in=d(10), check_out=d(14), rooms=2),
        adults=2,
        children=[],
        price=None,
        wishes=[],
        reason=None,
    )


def test_a_brief_built_with_a_name_it_does_not_declare_is_refused_by_that_name():
    """A brief is built strictly, so a value under a removed name fails where the brief is
    built, by keyword and from a dictionary alike, and is never dropped."""
    brief = opened(PAIR)[0].brief(2).model_dump()
    for build in (lambda: Brief(**brief, preferences=""), lambda: Brief.model_validate({**brief, "preferences": ""})):  # fmt: skip
        with pytest.raises(ValidationError) as refused:
            build()
        (error,) = refused.value.errors()
        assert (error["type"], error["loc"]) == ("extra_forbidden", ("preferences",))


@pytest.mark.parametrize("name, value", [("plan_requests", 0), ("status", "approved")])
def test_a_trip_built_with_a_name_it_does_not_declare_is_refused_by_that_name(name, value):
    """A Trip is built strictly and loaded tolerantly by the library: a removed field, and the
    status computed from what the Trip holds, are each refused where a Trip is built."""
    for build in (lambda: Trip(trip_id=1, **{name: value}), lambda: Trip.model_validate({"trip_id": 1, name: value})):  # fmt: skip
        with pytest.raises(ValidationError) as refused:
            build()
        (error,) = refused.value.errors()
        assert (error["type"], error["loc"]) == ("extra_forbidden", (name,))
    assert eda.read_tolerantly(Trip, {"trip_id": 1, name: value}) == Trip(trip_id=1)


# Anna's party, with a seated child and a held infant, flies alone; David's, with a child of
# his own, joins the stay from the 12th.
FAMILY = TripRequirements(
    parties=[
        Party(
            party=ANNA,
            name="Anna",
            adults=2,
            children=[{"age": 7, "own_seat": True}, {"age": 1, "own_seat": False}],
        ),
        Party(party=DAVID, name="David", adults=1, children=[{"age": 10, "own_seat": True}]),
    ],
    items=[flights(1, [P(ANNA)], J(10), J(17)), stay(2, [P(ANNA), P(DAVID, 12)], 10, 17)],
    budgets=[],
)


def seats(children) -> list[tuple[int, bool]]:
    return [(child.age, child.own_seat) for child in children]


def test_a_briefs_children_are_those_of_the_items_parties_built_as_planning_children():
    """Booking holds a party's children and builds a plan request's children from them, age by
    age and seat by seat. A party taking no part in the item gives no child, and a party with
    dates of its own in the item gives its children with the same ages."""
    trip, requests = opened(FAMILY)
    flying, staying = trip.brief(1), trip.brief(2)
    assert seats(flying.children) == [(7, True), (1, False)]
    assert seats(staying.children) == [(7, True), (1, False), (10, True)]
    for child in [*flying.children, *staying.children]:
        assert type(child) is planning.Child
    assert [by_item(requests)[n].request.children for n in (1, 2)] == [flying.children, staying.children]  # fmt: skip


def test_a_child_of_a_party_and_a_child_of_a_plan_request_hold_the_same_fields():
    """Booking builds the second from the first field by field: a field added to one class alone
    fails here and is not dropped silently."""
    assert list(booking.Child.model_fields) == list(planning.Child.model_fields)


def test_the_requests_of_one_operation_take_their_ids_from_one_call_on_the_whole_list():
    """An activation numbers its facts by their type among those answered and those handed,
    so a call for each request would give every request of one activation the same id."""
    given = Ids()
    trip, asked = opened(SOLO, given=given)
    plans = answer_all(trip, asked)
    moved = trip_of(flights(1, [P(ANNA)], J(11), J(14)), stay(2, [P(ANNA)], 11, 14))
    changing(trip, moved)
    again = trip.request_planning(plans, ids=given)
    assert [len(call) for call in given.calls] == [2, 2]
    assert [type(fact) for call in given.handed for fact in call] == [PlanRequested] * 4
    assert [(each.item, each.request_id) for each in [*asked, *again]] == list(
        zip([1, 2, 1, 2], given.given, strict=True)
    )


def test_a_request_asked_holds_its_item_and_the_id_given_and_its_record_awaits_that_id():
    given = Ids()
    trip, asked = opened(PAIR, given=given)
    assert [each.item for each in asked] == [1, 2]
    assert [each.request_id for each in asked] == given.given
    assert [trip.record(n).awaited.request_id for n in (1, 2)] == given.given


def test_each_request_is_built_once_and_handed_whole_to_the_one_call_for_its_id():
    """The requests hold no id of their own: each is built once, and the requests returned are
    those handed for their ids, in order."""
    given = Ids()
    _, asked = opened(PAIR, given=given)
    assert given.handed == [[each.request for each in asked]]
    assert all(r is h for r, h in zip([a.request for a in asked], given.handed[0], strict=True))


def test_an_operation_asking_for_no_request_asks_for_ids_once_on_nothing():
    given = Ids()
    trip, asked = opened(SOLO, given=given)
    assert trip.request_planning(answer_all(trip, asked), ids=given) == []
    assert given.calls[1:] == [[]]


def test_the_trip_is_saved_and_loaded_as_one_document():
    """The document holds the computed status for its readers; a load ignores the stored one
    and computes it again from what the document holds."""
    trip, _ = opened(SHARED, [for_items("a quiet hotel", 3)])
    document = trip.model_dump(mode="json")
    assert set(document) == {
        "schema_version",
        "trip_id",
        "customer_id",
        "status",
        "revisions",
        "requirements_revision",
        "items",
        "replanned_for_lapse",
        "wishes_read",
        "proposals",
        "clarification",
        "accepted",
    }
    assert document["schema_version"] == 1 and document["status"] == trip.status == "planning"
    document["status"] = "approved"
    loaded = eda.read_tolerantly(Trip, document)  # as the activator loads it
    assert loaded == trip and loaded.status == "planning"


def test_a_revision_holds_the_request_time_its_reason_and_its_wishes():
    """`stated_at` is the `time` of the request's event, whatever the time on the Trip's clock, so
    a redelivery records the same value."""
    trip, requests = opened(SHARED, [for_items("a quiet hotel", 3)])
    answer_all(trip, requests)
    later = datetime(2027, 2, 3, 8, 15, tzinfo=UTC)
    changing(
        trip,
        SHARED.model_copy(update={"budgets": [budget(at_most=limit(4000))]}),
        at=later,
        reason="a budget after all",
    )
    first, second = trip.revisions
    assert (first.number, first.stated_at, first.reason) == (1, STATED, None)
    assert (second.number, second.stated_at, second.reason) == (2, later, "a budget after all")
    assert first.wishes == second.wishes == [on_items("w1", "a quiet hotel", 3)]
    assert first.said == second.said == ["a quiet hotel"]
    assert first.rejected == second.rejected == []
    assert trip.requirements_revision == 2


def test_an_item_record_holds_the_request_awaited_and_then_the_plan_recorded():
    trip, requests = opened(PAIR)
    brief = Brief(
        wanted=StayWanted(kind="stay", city="LIS", check_in=d(10), check_out=d(14), rooms=2),
        adults=2,
        children=[],
        price=None,
        wishes=[],
    )
    stay_asked = by_item(requests)[2]
    assert trip.record(2) == ItemRecord(
        item=2, awaited=AwaitedRequest(request_id=stay_asked.request_id, brief=brief)
    )
    plan = trip.record_answer(answered(stay_asked))
    assert plan == Plan(
        trip_id=1,
        item=2,
        request_id=stay_asked.request_id,
        brief=brief,
        alternatives=answered(stay_asked).alternatives,
        unavailable_reason=None,
        note=None,
    )
    recorded = RecordedPlan(request_id=stay_asked.request_id, brief=brief)
    assert trip.record(2) == ItemRecord(item=2, plan=recorded)


def test_every_item_in_force_is_open():
    trip, _ = opened(SHARED, [for_items("a quiet hotel", 3)])
    assert trip.open_items() == [1, 2, 3]


def test_planning_asks_the_one_function_which_items_are_open(monkeypatch):
    """Chapter 7 changes the function's answer: an item left out by it is never planned."""
    monkeypatch.setattr(Trip, "open_items", lambda self: [2])
    trip = Trip(trip_id=1)
    trip.open(requested(PAIR))
    assert [request.item for request in trip.request_planning(ids=ids)] == [2]
    assert trip.record(1) is None


# --- the status


def test_the_status_is_one_function_of_what_the_trip_holds():
    """The status follows from what the Trip holds as it changes, with no operation called."""
    trip = Trip(trip_id=1)
    assert trip.status == "new"
    trip, requests = opened(PAIR)
    assert trip.status == "planning"
    plans = answer_all(trip, requests)
    assert trip.status == "new"  # nothing awaited, no outcome yet: combining follows
    trip.clarification = Clarification(
        requirements_revision=1,
        cause="dates do not meet",
        items=[1, 2],
        question="Another day?",
        suggestions=[],
    )
    assert trip.status == "awaiting clarification"
    trip.clarification = None
    approved(trip, plans)
    trip.accepted = None
    assert trip.status == "proposed"
    picks = trip.proposals[0].options[0].picks
    trip.accepted = AcceptedOption(proposal=1, rank=1, picks=picks, accepted_at=NOW)
    assert trip.status == "approved"
    trip.clarification = Clarification(
        requirements_revision=1, cause="dates do not meet", items=[1], question="?", suggestions=[]
    )
    assert trip.status == "approved"  # approved comes first


def test_the_status_is_computed_and_never_assigned():
    assert "status" in Trip.model_computed_fields and "status" not in Trip.model_fields
    trip, _ = opened(PAIR)
    assert trip.status == "planning"


def test_the_status_left_by_each_event_of_these_operations():
    trip = Trip(trip_id=1)
    trip.open(requested(PAIR.model_copy(update={"budgets": [budget()]})))
    assert trip.status == "new"  # a request refused
    trip, requests = opened(PAIR)
    assert trip.status == "planning"  # a request accepted, its items planned
    trip.record_answer(answered(by_item(requests)[1]))
    assert trip.status == "planning"  # an answer while another is awaited
    trip.record_answer(answered(by_item(requests)[1]))
    assert trip.status == "planning"  # an answer to no awaited request changes nothing
    trip.change(change_requested(trip, PAIR, customer=2))
    assert trip.status == "planning"  # a change refused
    changing(
        trip,
        trip_of(
            flights(1, [P(ANNA), P(DAVID)], J(11), J(14)), stay(2, [P(ANNA), P(DAVID)], 11, 14)
        ),
    )
    trip.request_planning(ids=ids)
    assert trip.status == "planning"  # a change planning its items again


# --- party and item numbers


def test_a_number_of_requirements_no_longer_in_force_is_refused():
    trip, requests = opened(SOLO)
    answer_all(trip, requests)
    changing(trip, trip_of(flights(1, [P(ANNA)], J(10), J(14))))  # the stay dropped
    again = trip_of(flights(1, [P(ANNA)], J(10), J(14)), stay(2, [P(ANNA)], 10, 14))
    refused = trip.change(change_requested(trip, again))
    assert refused == TripActionRefused(
        trip_id=1,
        customer_id=1,
        reason="item 2 was given before and is no longer in force: a new item takes number 3",
        request_type=TRIP_CHANGE_REQUESTED,
    )
    assert trip.requirements_revision == 2


def test_a_dropped_items_number_is_not_given_again():
    trip, requests = opened(SOLO)
    answer_all(trip, requests)
    changing(trip, trip_of(flights(1, [P(ANNA)], J(10), J(14))))
    changing(trip, trip_of(flights(1, [P(ANNA)], J(10), J(14)), stay(3, [P(ANNA)], 10, 14)))
    assert [item.item for item in trip.requirements.items] == [1, 3]
    skipping = trip_of(
        flights(1, [P(ANNA)], J(10), J(14)), stay(3, [P(ANNA)], 10, 14), stay(5, [P(ANNA)], 20, 22)
    )
    assert trip.change(change_requested(trip, skipping)).reason == (
        "a new item takes the next number never used, 4, not 5"
    )


def test_a_dropped_partys_number_is_not_given_again():
    trip, requests = opened(PAIR)
    answer_all(trip, requests)
    changing(trip, SOLO)  # David no longer travels
    back = trip.change(change_requested(trip, PAIR))
    assert back.reason == (
        "party 2 was given before and is no longer in force: a new party takes number 3"
    )


# --- scoping


def test_a_scripted_scope_answer_reaches_exactly_its_items_briefs():
    """Each plan request holds the wishes scoped to its item, and the wishes judged across the
    trip, and no wish scoped to another item alone."""
    trip = Trip(trip_id=1)
    trip.open(requested(SHARED, preferences=SHARED_WORDS))
    assert trip.scoping_due
    trip.scope_wishes(
        [
            for_items("a window seat", 1),
            for_items("a quiet hotel", 3),
            across("nothing too dear overall"),
        ]
    )
    assert not trip.scoping_due
    assert trip.revision.wishes == [
        on_items("w1", "a window seat", 1),
        on_items("w2", "a quiet hotel", 3),
        on_the_trip("w3", "nothing too dear overall"),
    ]
    wishes = {each.item: each.request.wishes for each in trip.request_planning(ids=ids)}
    overall = judged_across("nothing too dear overall")
    assert wishes == {
        1: [judged_on_item("a window seat"), overall],
        2: [overall],
        3: [judged_on_item("a quiet hotel"), overall],
    }


def test_a_scope_answer_leaving_an_item_unanswered_is_refused():
    trip = Trip(trip_id=1)
    trip.open(requested(SHARED, preferences=SHARED_WORDS))
    unanswered = for_items("a window seat", 1).model_copy(
        update={"items": [answer(1, True), answer(2, False)]}
    )
    fault = "^the wish 'a window seat' does not say whether it applies to item 3: [^;]*$"
    with pytest.raises(Refused, match=fault):
        trip.scope_wishes([unanswered, for_items("a quiet hotel", 3)])
    assert trip.scoping_due and trip.revision.wishes == []


def test_every_other_refusal_of_a_scope_answer_states_its_reason():
    trip = Trip(trip_id=1)
    trip.open(requested(SHARED, preferences=SHARED_WORDS))
    absent = for_items("a pool", 3)
    absent = absent.model_copy(update={"items": [*absent.items, answer(4, True)]})
    twice = for_items("a view", 3)
    twice = twice.model_copy(update={"items": [*twice.items, answer(3, False)]})
    with pytest.raises(Refused) as refusal:
        trip.scope_wishes([absent, for_items("no stop"), twice])
    assert str(refusal.value) == (
        "the wish 'a pool' answers for item 4, absent from the trip: answer for the items listed; "
        "the wish 'no stop' applies to no item: mark it as judged across the trip, by scope "
        "`trip` with `items` empty; "
        "the wish 'a view' answers twice for item 3: give one answer for each item"
    )
    trip.scope_wishes([for_items("a quiet hotel", 3)])
    with pytest.raises(Refused, match="^the trip is not waiting for a scope: "):
        trip.scope_wishes([for_items("a quiet hotel", 3)])


def test_planning_waits_for_the_scope():
    trip = Trip(trip_id=1)
    trip.open(requested(SHARED, preferences=SHARED_WORDS))
    with pytest.raises(RuntimeError, match="the scoping turn has not ended"):
        trip.request_planning(ids=ids)


def test_the_scoping_fallback_records_the_whole_text_as_one_wish_across_the_trip():
    trip = Trip(trip_id=1)
    trip.open(requested(SHARED, preferences=SHARED_WORDS))
    trip.scope_unanswered()
    assert trip.revision.wishes == [on_the_trip("w1", SHARED_WORDS, by=(ANNA, DAVID))]
    wishes = {each.item: each.request.wishes for each in trip.request_planning(ids=ids)}
    assert wishes == {n: [judged_across(SHARED_WORDS)] for n in (1, 2, 3)}


def test_a_trip_without_free_text_is_not_scoped():
    trip = Trip(trip_id=1)
    trip.open(requested(PAIR))
    assert not trip.scoping_due
    assert trip.revision.wishes == []
    with pytest.raises(Refused, match="not waiting for a scope"):
        trip.scope_wishes([across("anything")])


def test_a_change_of_a_budget_alone_asks_no_merge_and_keeps_the_recorded_wishes():
    trip, requests = opened(SHARED, [for_items("a quiet hotel", 3), across("nothing too dear")])
    plans = answer_all(trip, requests)
    changing(trip, SHARED.model_copy(update={"budgets": [budget(at_most=limit(4000))]}))
    assert not trip.scoping_due and not trip.merge_due
    assert trip.revision.wishes == [
        on_items("w1", "a quiet hotel", 3),
        on_the_trip("w2", "nothing too dear"),
    ]
    assert trip.request_planning(plans, ids=ids) == []


def test_new_words_answered_by_codes_fallback_plan_every_item_again():
    """The merge's fallback reads the new words as one wish judged across the trip, so every
    item's brief changes."""
    trip, requests = opened(SOLO, [for_items("a quiet hotel", 2, items=2)])
    plans = answer_all(trip, requests)
    refusal = trip.change(change_requested(trip, SOLO, preferences="no early flights"))
    assert refusal is None and trip.merge_due
    trip.merge_unanswered()
    first, second = trip.request_planning(plans, reason="no early flights", ids=ids)
    assert (first.item, first.request.reason, second.item) == (1, "no early flights", 2)
    assert first.request.wishes == [judged_across("no early flights")]


# --- planning: what plans an item again


def test_a_budget_on_the_kind_of_stays_in_a_trip_of_one_stay_is_that_stays_price_range():
    on_the_kind = SOLO.model_copy(
        update={"budgets": [budget("stay", at_most=limit(900, firm=False))]}
    )
    on_the_number = SOLO.model_copy(
        update={"budgets": [budget([2], at_most=limit(900, firm=False))]}
    )
    range_of_the_stay = PriceRange(at_most=limit(900, firm=False))
    for requirements in (on_the_kind, on_the_number):
        _, requests = opened(requirements)
        assert by_item(requests)[2].request.price == range_of_the_stay
        assert by_item(requests)[1].request.price is None


def test_a_stay_added_plans_the_first_without_its_range_and_one_dropped_brings_it_back():
    one_stay = SOLO.model_copy(update={"budgets": [budget("stay", at_most=limit(900, firm=False))]})
    given = Ids()
    trip, requests = opened(one_stay, given=given)
    plans = answer_all(trip, requests)
    two_stays = one_stay.model_copy(update={"items": [*one_stay.items, stay(3, [P(ANNA)], 20, 22)]})
    changing(trip, two_stays)
    added = trip.request_planning(plans, reason="a second stay", ids=given)
    assert [(r.item, r.request.price, r.request.reason) for r in added] == [
        (2, None, "a second stay"),
        (3, None, None),
    ]
    assert [r.request_id for r in added] == given.given[2:4]
    plans += answer_all(trip, added)
    changing(trip, one_stay)
    (again,) = trip.request_planning(plans, reason="no second stay", ids=given)
    assert (again.item, again.request.reason) == (2, "no second stay")
    assert again.request_id == given.given[4]
    assert again.request.price == PriceRange(at_most=limit(900, firm=False))
    # A record stays when its item is dropped.
    assert trip.record(3).plan.request_id == given.given[3]


def test_a_budget_on_a_kind_covering_two_items_is_part_of_no_brief():
    two_stays = trip_of(
        stay(1, [P(ANNA)], 10, 14),
        stay(2, [P(ANNA)], 20, 22),
        budgets=[budget("stay", at_most=limit(1200))],
    )
    trip, requests = opened(two_stays)
    assert [each.request.price for each in requests] == [None, None]
    plans = answer_all(trip, requests)
    changing(trip, two_stays.model_copy(update={"budgets": [budget("stay", at_most=limit(1500))]}))
    assert trip.request_planning(plans, ids=ids) == []


def test_a_change_of_one_items_price_range_plans_that_item_and_no_other():
    priced = SOLO.model_copy(update={"budgets": [budget([2], at_most=limit(900))]})
    trip, requests = opened(priced)
    plans = answer_all(trip, requests)
    changing(trip, SOLO.model_copy(update={"budgets": [budget([2], at_most=limit(1000))]}))
    (asked,) = trip.request_planning(plans, ids=ids)
    assert (asked.item, asked.request.price) == (2, PriceRange(at_most=limit(1000)))


def test_a_change_of_a_budget_of_several_items_plans_nothing():
    priced = SOLO.model_copy(update={"budgets": [budget(at_most=limit(3000))]})
    trip, requests = opened(priced)
    plans = answer_all(trip, requests)
    changing(trip, SOLO.model_copy(update={"budgets": [budget(at_most=limit(2500))]}))
    assert trip.request_planning(plans, ids=ids) == []
    assert not trip.awaiting


def test_a_change_that_drops_an_awaited_item_stops_awaiting_it():
    trip, requests = opened(SOLO)
    changing(trip, trip_of(flights(1, [P(ANNA)], J(10), J(14))))
    assert trip.request_planning(ids=ids) == []  # the flights keep their awaited request
    assert trip.record(1).awaited.request_id == by_item(requests)[1].request_id
    assert trip.record(2).awaited is None
    assert trip.record_answer(answered(by_item(requests)[2])) is None
    assert trip.record(2).plan is None


def test_a_change_widening_a_linked_journeys_window_plans_its_stay_again():
    trip, requests = opened(SOLO)
    plans = answer_all(trip, requests)
    changing(trip, trip_of(flights(1, [P(ANNA)], J(10, 1, 1), J(14)), stay(2, [P(ANNA)], 10, 14)))
    flights_request, stay_request = trip.request_planning(plans, ids=ids)
    assert flights_request.request.wanted == FlightsWanted(kind="flights", journeys=[J(10, 1, 1), J(14)])  # fmt: skip
    assert stay_request.request.wanted == StayWanted(
        kind="stay",
        city="LIS",
        check_in=d(10),
        check_out=d(14),
        rooms=1,
        earliest_check_in=d(9),
        latest_check_in=d(11),
    )


def test_an_answer_for_an_item_with_its_brief_kept_by_a_change_is_recorded_beside_the_others():
    """Anna's flights move a day; her stay from the 20th, linked to no journey, is kept."""
    apart = trip_of(flights(1, [P(ANNA)], J(10), J(14)), stay(2, [P(ANNA)], 20, 22))
    trip, requests = opened(apart)
    changing(trip, trip_of(flights(1, [P(ANNA)], J(11), J(15)), stay(2, [P(ANNA)], 20, 22)))
    given = Ids()
    (moved,) = trip.request_planning(ids=given)
    assert (moved.item, moved.request_id) == (1, *given.given)
    stay_asked = by_item(requests)[2]
    assert trip.record(2).awaited.request_id == stay_asked.request_id
    plan = trip.record_answer(answered(stay_asked))
    assert plan.request_id == stay_asked.request_id
    assert trip.awaiting and trip.status == "planning"
    assert trip.record_answer(answered(by_item(requests)[1])) is None  # no longer awaited


def test_a_lapsed_offer_plans_its_item_again_once_for_one_customer_request():
    """An offer is lapsed when it has expired or expires within five minutes."""
    two_stays = trip_of(
        stay(1, [P(ANNA)], 10, 14),
        stay(2, [P(ANNA)], 20, 22),
        budgets=[budget(at_most=limit(3000))],
    )
    trip, requests = opened(two_stays)
    first = trip.record_answer(answered(requests[0], quoted_stay(NOW + timedelta(minutes=5))))
    second = trip.record_answer(answered(requests[1], quoted_stay(NOW + timedelta(minutes=6))))
    plans = [first, second]
    changing(trip, two_stays.model_copy(update={"budgets": [budget(at_most=limit(2500))]}))
    given = Ids()
    (again,) = trip.request_planning(plans, reason="a lower budget", ids=given)
    assert (again.item, again.request.reason) == (1, "an offer of its plan lapsed")
    assert given.given == [again.request_id]
    assert trip.replanned_for_lapse
    plans.append(trip.record_answer(answered(again, quoted_stay(NOW + timedelta(minutes=1)))))
    assert trip.request_planning(plans, ids=ids) == []  # the one re-plan of this request is spent
    changing(trip, two_stays)  # the customer's next request
    assert not trip.replanned_for_lapse
    assert [request.item for request in trip.request_planning(plans, ids=ids)] == [1]


# --- answers


def test_an_answer_to_no_awaited_request_is_ignored():
    """An answer names its request by its `causationid` alone."""
    trip, asked = opened(PAIR)
    before = trip.model_dump()
    stray = answered(asked[0]).model_copy(update={"attributes_": answering_none()})
    assert trip.record_answer(stray) is None
    assert trip.model_dump() == before


def answering_none():
    """The attributes of an answer naming a request never asked for."""
    return ContextAttributes(
        id="answer-9",
        type="planning.PlanProposed",
        source="PlannerAgent",
        causationid="never-asked",
    )


def test_an_answer_is_recorded_on_the_item_awaiting_the_request_named_by_its_causationid():
    """The item, the trip and the request id in the answer's data are read no more: the item
    record awaiting the request named by the answer's `causationid` takes the plan."""
    trip, asked = opened(PAIR)
    stay_asked = by_item(asked)[2]
    elsewhere = answered(stay_asked).model_copy(
        update={"trip_id": 2, "item": 1, "request_id": asked[0].request_id}
    )
    plan = trip.record_answer(elsewhere)
    assert (plan.trip_id, plan.item, plan.request_id) == (1, 2, stay_asked.request_id)
    assert trip.record(2).plan.request_id == stay_asked.request_id
    assert trip.record(1).awaited.request_id == asked[0].request_id


# --- no window between a fact and its planning


def test_a_change_of_dates_and_back_before_any_answer_plans_the_item_for_the_dates_in_force():
    asked = trip_of(flights(1, [P(ANNA)], J(10)))
    given = Ids()
    trip, (first,) = opened(asked, given=given)
    changing(trip, trip_of(flights(1, [P(ANNA)], J(11))))
    (second,) = trip.request_planning(ids=given)
    changing(trip, asked)
    (third,) = trip.request_planning(ids=given)
    assert [r.request_id for r in (first, second, third)] == given.given
    assert third.request.wanted == FlightsWanted(kind="flights", journeys=[J(10)])
    assert trip.record_answer(answered(first)) is None
    assert trip.record_answer(answered(second)) is None
    assert trip.record_answer(answered(third)).request_id == third.request_id
    assert trip.record(1).plan.brief.wanted == FlightsWanted(kind="flights", journeys=[J(10)])
    assert trip.requirements_revision == 3


def test_a_change_altering_an_item_without_changing_its_brief_keeps_its_awaited_request():
    """The stay stated no rooms, so its brief had one room a party: two. Stating two changes
    the item and not its brief."""
    given = Ids()
    trip, _ = opened(PAIR, given=given)
    stated = PAIR.model_copy(
        update={"items": [PAIR.items[0], stay(2, [P(ANNA), P(DAVID)], 10, 14, rooms=2)]}
    )
    changing(trip, stated)
    assert trip.request_planning(ids=given) == []
    assert [trip.record(n).awaited.request_id for n in (1, 2)] == given.given[:2]


# --- the guards of a change


def test_a_change_by_another_customer_is_refused_and_tells_nothing_of_the_trip():
    trip, _ = opened(PAIR)
    trip.replanned_for_lapse = True
    refused = trip.change(change_requested(trip, SOLO, customer=2))
    assert refused == TripActionRefused(
        trip_id=1,
        customer_id=2,
        reason="customer 2 has no trip 4SZLCW",
        request_type=TRIP_CHANGE_REQUESTED,
    )
    assert trip.requirements_revision == 1 and trip.replanned_for_lapse  # nothing cleared


def test_every_refusal_of_a_change_names_a_change_as_the_request_refused():
    """The three refusals of `change`, each by its reason: another customer, another revision,
    and the checks."""
    trip, requests = opened(PAIR)
    answer_all(trip, requests)
    refusals = [
        trip.change(change_requested(trip, PAIR, customer=2)),
        trip.change(change_requested(trip, PAIR, revision=9)),
        trip.change(change_requested(trip, PAIR.model_copy(update={"budgets": [budget()]}))),
    ]
    assert [refusal.reason for refusal in refusals] == [
        "customer 2 has no trip 4SZLCW",
        "the change was composed from revision 9, and revision 1 is in force",
        "the budget on the whole trip states neither a highest nor a lowest total",
    ]
    assert [refusal.request_type for refusal in refusals] == [TRIP_CHANGE_REQUESTED] * 3


def built_refusals(node: ast.AST) -> list[ast.Call]:
    """Every call building a `TripActionRefused` under the node: the class called, or one of
    its methods (such as `model_validate` or `model_construct`)."""
    calls = []
    for call in ast.walk(node):
        if isinstance(call, ast.Call):
            callee = call.func
            while isinstance(callee, ast.Attribute):
                callee = callee.value
            if isinstance(callee, ast.Name) and callee.id == "TripActionRefused":
                calls.append(call)
    return calls


def test_a_refusal_is_built_in_the_one_constructor_alone():
    """Read from the syntax tree of every module of the package: `TripActionRefused` is built
    once, in the Trip's `_refused`, and the type of the request refused is read there from the
    request itself, so no refusal names another request."""
    package = Path(trip_module.__file__).parent
    built = {
        module.name: len(built_refusals(ast.parse(module.read_text())))
        for module in sorted(package.glob("*.py"))
    }
    assert {name: count for name, count in built.items() if count} == {"trip.py": 1}
    (constructor,) = [
        node
        for node in ast.walk(ast.parse(inspect.getsource(trip_module)))
        if isinstance(node, ast.FunctionDef) and node.name == "_refused"
    ]
    assert len(built_refusals(constructor)) == 1


def test_the_customers_requests_are_guarded_and_clear_the_mark_in_one_entry():
    """Read from the syntax tree of the Trip's module: the refusal of another customer and the
    clearing of the mark of a re-plan for lapsed offers are each written once, in the one entry
    of a change, a selection and a rejection, and not in each of the three."""
    tree = ast.parse(inspect.getsource(trip_module))
    guards = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Compare)
        and ast.unparse(node) == "request.customer_id != self.customer_id"
    ]
    cleared = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign) and ast.unparse(node) == "self.replanned_for_lapse = False"
    ]
    assert (len(guards), len(cleared)) == (1, 1)


def test_each_request_about_a_trip_is_refused_under_its_own_type():
    trip, _ = opened(PAIR)
    refusals = [
        trip._refused(change_requested(trip, PAIR), "refused"),
        trip._refused(selected(trip, 1), "refused"),
        trip._refused(rejected(trip, 1), "refused"),
    ]
    assert [refusal.request_type for refusal in refusals] == [
        "booking.TripChangeRequested",
        "booking.OptionSelectionRequested",
        "booking.ProposalRejectionRequested",
    ]


def test_another_customer_is_refused_first_on_an_approved_trip():
    trip, requests = opened(PAIR)
    plans = answer_all(trip, requests)
    approved(trip, plans)
    refused = trip.change(change_requested(trip, SOLO, customer=2, revision=9))
    assert refused.reason == "customer 2 has no trip 4SZLCW"


def test_a_change_composed_from_another_revision_is_refused_with_the_revision_in_force():
    trip, requests = opened(PAIR)
    answer_all(trip, requests)
    changing(trip, PAIR.model_copy(update={"budgets": [budget(at_most=limit(3000))]}))
    stale = trip.change(change_requested(trip, PAIR, revision=1))
    assert stale.reason == "the change was composed from revision 1, and revision 2 is in force"
    assert trip.requirements_revision == 2


def test_a_change_failing_a_check_of_open_is_refused_with_its_reason():
    trip, _ = opened(PAIR)
    trip.replanned_for_lapse = True
    refused = trip.change(change_requested(trip, PAIR.model_copy(update={"budgets": [budget()]})))
    assert refused.reason == (
        "the budget on the whole trip states neither a highest nor a lowest total"
    )
    assert trip.replanned_for_lapse  # a refused change clears nothing


def test_an_accepted_change_is_answered_with_the_requirements_in_force():
    trip, _ = opened(PAIR)
    trip.replanned_for_lapse = True
    changed = changing(trip, SOLO, reason="David stays home")
    assert changed == TripChanged(
        trip_id=1,
        customer_id=1,
        requirements=SOLO,
        requirements_revision=2,
        wishes=[],
        reason="David stays home",
    )
    assert not trip.replanned_for_lapse


def test_a_change_adding_an_item_on_an_approved_trip_reopens_it_and_plans_the_item():
    trip, requests = opened(SOLO)
    plans = answer_all(trip, requests)
    approved(trip, plans)
    added = SOLO.model_copy(update={"items": [*SOLO.items, stay(3, [P(ANNA)], 20, 22)]})
    changing(trip, added)
    (request,) = trip.request_planning(plans, ids=ids)
    assert request.item == 3
    assert trip.status == "planning"
    assert trip.accepted.proposal == 1  # the earlier choice is kept


def test_a_change_and_a_change_back_on_an_approved_trip_leave_it_reopened():
    """Approved names the revision in force by number, never by equal content."""
    priced = SOLO.model_copy(update={"budgets": [budget(at_most=limit(3000))]})
    trip, requests = opened(priced)
    plans = answer_all(trip, requests)
    approved(trip, plans)
    changing(trip, SOLO.model_copy(update={"budgets": [budget(at_most=limit(2500))]}))
    assert trip.request_planning(plans, ids=ids) == []
    changing(trip, priced)
    assert trip.request_planning(plans, ids=ids) == []
    assert trip.requirements == priced and trip.requirements_revision == 3
    assert trip.status != "approved"


def test_a_change_on_a_trip_never_opened_is_refused():
    """The blank row of a rejected request belongs to no customer."""
    trip = Trip(trip_id=1)
    trip.open(requested(PAIR.model_copy(update={"budgets": [budget()]})))
    refused = trip.change(change_requested(trip, PAIR, revision=1))
    assert refused == TripActionRefused(
        trip_id=1,
        customer_id=1,
        reason="customer 1 has no trip 4SZLCW",
        request_type=TRIP_CHANGE_REQUESTED,
    )


# --- what calls for a merge


# Anna and David fly out on the 10th and home on the 14th and share a stay between; the hotel is
# to be quiet.
QUIET = [for_items("a quiet hotel", 2, items=2)]


def lisbon_stay(**fields):
    """Item 2 of the trip with fields of what is wanted changed."""
    item = PAIR.items[1]
    return item.model_copy(update={"wanted": item.wanted.model_copy(update=fields)})


MERGED = {
    "an item added": PAIR.model_copy(update={"items": [*PAIR.items, stay(3, [P(ANNA)], 20, 22)]}),
    "a stay's city changed": PAIR.model_copy(
        update={"items": [PAIR.items[0], lisbon_stay(city="OPO")]}
    ),
    "an item's parties changed": PAIR.model_copy(
        update={"items": [PAIR.items[0], stay(2, [P(ANNA)], 10, 14)]}
    ),
}

KEPT = {
    "a date shift": PAIR.model_copy(
        update={
            "items": [
                flights(1, [P(ANNA), P(DAVID)], J(11), J(15)),
                stay(2, [P(ANNA), P(DAVID)], 11, 15),
            ]
        }
    ),
    "a wider window": PAIR.model_copy(
        update={"items": [flights(1, [P(ANNA), P(DAVID)], J(10, 1, 1), J(14)), PAIR.items[1]]}
    ),
    "rooms stated": PAIR.model_copy(update={"items": [PAIR.items[0], lisbon_stay(rooms=2)]}),
    "a party's adults changed": PAIR.model_copy(
        update={"parties": [PAIR.parties[0], PAIR.parties[1].model_copy(update={"adults": 2})]}
    ),
}


@pytest.mark.parametrize("requirements", MERGED.values(), ids=MERGED.keys())
def test_an_item_new_or_changed_with_a_wish_on_items_in_force_calls_for_the_merge(requirements):
    trip, _ = opened(PAIR, QUIET)
    assert trip.change(change_requested(trip, requirements)) is None
    assert trip.merge_due
    assert trip.revision.wishes == [on_items("w1", "a quiet hotel", 2)]


@pytest.mark.parametrize("requirements", KEPT.values(), ids=KEPT.keys())
def test_a_change_of_dates_windows_rooms_or_people_keeps_the_recorded_wishes(requirements):
    trip, _ = opened(PAIR, QUIET)
    changing(trip, requirements)
    assert not trip.merge_due
    assert trip.revision.wishes == [on_items("w1", "a quiet hotel", 2)]


def test_a_scope_of_no_wish_is_accepted_and_no_wish_applies_to_any_item():
    """The model may find that the free text holds no wish."""
    trip = Trip(trip_id=1)
    trip.open(requested(PAIR, preferences="a quiet hotel"))
    trip.scope_wishes([])
    assert not trip.scoping_due and trip.revision.wishes == []
    assert [each.request.wishes for each in trip.request_planning(ids=ids)] == [[], []]


def test_a_wish_judged_across_the_trip_with_item_answers_is_refused():
    trip = Trip(trip_id=1)
    trip.open(requested(PAIR, preferences="a quiet hotel"))
    fault = "^the wish 'a quiet hotel' is judged across the trip, so it answers for no item: [^;]*$"
    with pytest.raises(Refused, match=fault):
        trip.scope_wishes([across("a quiet hotel").model_copy(update={"items": [answer(2, True)]})])
    assert trip.scoping_due


def test_a_request_event_stating_no_time_is_refused_as_malformed():
    """`stated_at` is the request event's time, and both brokers always state one."""
    untimed = requested(PAIR)
    untimed = untimed.model_copy(
        update={"attributes_": untimed.attributes_.model_copy(update={"time": None})}
    )
    with pytest.raises(ValueError, match="the request event states no time"):
        Trip(trip_id=1).open(untimed)
    trip, _ = opened(PAIR)
    change = change_requested(trip, SOLO).model_copy(update={"attributes_": None})
    with pytest.raises(ValueError, match="the request event states no time"):
        trip.change(change)


def test_a_budget_on_everything_in_a_trip_of_one_item_is_that_items_price_range():
    alone = trip_of(stay(1, [P(ANNA)], 10, 14), budgets=[budget(at_most=limit(900))])
    _, (asked,) = opened(alone)
    assert asked.request.price == PriceRange(at_most=limit(900))


def test_an_answer_to_a_request_of_another_trip_is_ignored():
    """A subject naming this trip by chance matches none of its awaited requests."""
    trip, asked = opened(PAIR)
    _, (of_another, _) = opened(PAIR, trip_id=2)
    before = trip.model_dump()
    assert trip.record_answer(answered(of_another)) is None
    assert trip.model_dump() == before
