"""The Trip's list of wishes, with no model: the first reading of the request's words, a change
in code (a party removed, an item removed, wishes withdrawn by id), when the merge of new words
is due, and the suggestion leaving a wish out. Every expected value is written by hand. Today is
1 February 2027 on the Trip's clock; the trips travel in March 2027 (d(10) is 10 March)."""

import dataclasses

import pytest
from agentic_eda.state import Refused
from booking_agent import trip as trip_module
from booking_agent.pricing import fare_code
from booking_agent.requirements import suggestions
from booking_agent.trip import ItemAnswer, Proposal, ReadWish, Trip
from conftest import ANNA, BEA, DAVID, J, P, budget, d, flights, flown, limit, stay, usd
from conftest import trip as trip_of
from pydantic import ValidationError
from travel_agency.event_types import TRIP_CHANGE_REQUESTED
from travel_agency.events.booking import (
    Child,
    ItineraryApproved,
    Items,
    Party,
    Pick,
    TripActionRefused,
    TripChanged,
    TripCreated,
    TripItinerary,
    TripRequestRejected,
    TripRequirements,
    WholeTrip,
    Wish,
)
from trips import (
    NOW,
    answer_all,
    answer_with,
    change_requested,
    ids,
    judged_across,
    judged_on_item,
    requested,
    selected,
)


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(trip_module, "now", lambda: NOW)


# Anna and David: Anna's ticket (item 1), David's ticket (item 2), the flight shared by both
# (item 3), and two shared stays (items 4 and 5).
FIVE = trip_of(
    flights(1, [P(ANNA)], J(10), J(17)),
    flights(2, [P(DAVID)], J(10), J(17)),
    flights(3, [P(ANNA), P(DAVID)], J(13)),
    stay(4, [P(ANNA), P(DAVID)], 10, 13),
    stay(5, [P(ANNA), P(DAVID)], 13, 17),
)
# The trip once Anna no longer travels: her ticket gone, David alone on every other item.
WITHOUT_ANNA = trip_of(
    flights(2, [P(DAVID)], J(10), J(17)),
    flights(3, [P(DAVID)], J(13)),
    stay(4, [P(DAVID)], 10, 13),
    stay(5, [P(DAVID)], 13, 17),
)
ITEMS = (1, 2, 3, 4, 5)


def read(words: str, *applying: int, by=(ANNA, DAVID), strength="important", items=ITEMS):
    """A wish as the model reads it: on the items named, answering for every item of the trip;
    judged across the trip where none is named."""
    if not applying:
        return ReadWish(wish=words, asked_by=list(by), strength=strength, scope="trip", items=[])
    answers = [ItemAnswer(item=n, applies=n in applying, reason="read") for n in items]
    return ReadWish(wish=words, asked_by=list(by), strength=strength, scope="items", items=answers)


def on_items(id: str, words: str, items, by, strength="important") -> Wish:
    return Wish(
        id=id,
        words=words,
        asked_by=list(by),
        applies_to=Items(kind="items", items=list(items)),
        strength=strength,
    )


def across(id: str, words: str, by, strength="important") -> Wish:
    return Wish(
        id=id, words=words, asked_by=list(by), applies_to=WholeTrip(kind="trip"), strength=strength
    )


def scoped(requirements, *wishes: ReadWish, words: str = "the parties' words") -> Trip:
    """A trip opened on a request stating words, read as the wishes given."""
    trip = Trip(trip_id=1)
    assert trip.open(requested(requirements, preferences=words)) is None
    trip.scope_wishes(list(wishes))
    return trip


def accepted(trip: Trip, requirements, **options) -> None:
    """A change accepted by the Trip: its revision put in force, the merge not yet answered."""
    refusal = trip.change(change_requested(trip, requirements, **options))
    assert refusal is None, refusal


# --- the first reading


def test_the_ids_are_generated_in_the_order_of_the_call():
    trip = scoped(
        FIVE,
        read("Anna only flies nonstop", 1, 3, by=[ANNA], strength="must"),
        read("a quiet hotel", 4, 5),
        read("nothing too dear overall"),
    )
    assert trip.revision.wishes == [
        on_items("w1", "Anna only flies nonstop", [1, 3], [ANNA], "must"),
        on_items("w2", "a quiet hotel", [4, 5], [ANNA, DAVID]),
        across("w3", "nothing too dear overall", [ANNA, DAVID]),
    ]
    assert trip.wishes_read == 3


def test_each_trip_counts_its_own_wishes_read_and_a_refused_call_generates_none():
    first = scoped(FIVE, read("a quiet hotel", 4, 5), read("an aisle seat", 1, by=[ANNA]))
    second = Trip(trip_id=2)
    second.open(requested(FIVE, preferences="three wishes"))
    with pytest.raises(Refused):
        second.scope_wishes([read("a pool", 9)])
    second.scope_wishes([read("a pool", 5), read("a view", 4), read("early flights", 1, 2, 3)])
    assert (first.wishes_read, second.wishes_read) == (2, 3)
    assert [w.id for w in first.revision.wishes] == ["w1", "w2"]
    assert [w.id for w in second.revision.wishes] == ["w1", "w2", "w3"]


def test_every_reason_of_a_refused_scope_is_stated_the_three_new_and_the_five_kept():
    trip = Trip(trip_id=1)
    trip.open(requested(FIVE, preferences="many wishes"))
    absent_item = read("a pool", 5)
    absent_item = absent_item.model_copy(
        update={"items": [*absent_item.items, ItemAnswer(item=6, applies=True, reason="read")]}
    )
    twice = read("a view", 4)
    twice = twice.model_copy(
        update={"items": [*twice.items, ItemAnswer(item=4, applies=False, reason="read")]}
    )
    unanswered = read("a window seat", 1, by=[ANNA]).model_copy(
        update={"items": [ItemAnswer(item=1, applies=True, reason="read")]}
    )
    with pytest.raises(Refused) as refusal:
        trip.scope_wishes(
            [
                read("an aisle seat", 1, by=[]),
                read("a late flight", 2, by=[DAVID, 3]),
                read("a quiet hotel", 4, by=[ANNA, DAVID, ANNA]),
                absent_item,
                twice,
                read("early flights", 1, 2).model_copy(update={"scope": "trip"}),
                unanswered,
                read("a lift", 9),
            ]
        )
    assert str(refusal.value) == (
        "the wish 'an aisle seat' names no party asking it: name at least one party of the trip; "
        "the wish 'a late flight' names party 3, absent from the trip: name only the parties "
        "listed; "
        "the wish 'a quiet hotel' names party 1 twice: name each party once; "
        "the wish 'a pool' answers for item 6, absent from the trip: answer for the items listed; "
        "the wish 'a view' answers twice for item 4: give one answer for each item; "
        "the wish 'early flights' is judged across the trip, so it answers for no item: empty "
        "`items`; "
        "the wish 'a window seat' does not say whether it applies to item 2: add an answer for it; "
        "the wish 'a window seat' does not say whether it applies to item 3: add an answer for it; "
        "the wish 'a window seat' does not say whether it applies to item 4: add an answer for it; "
        "the wish 'a window seat' does not say whether it applies to item 5: add an answer for it; "
        "the wish 'a lift' applies to no item: mark it as judged across the trip, by scope `trip` "
        "with `items` empty"
    )
    assert trip.scoping_due and trip.revision.wishes == [] and trip.wishes_read == 0
    trip.scope_wishes([])
    with pytest.raises(Refused) as refusal:
        trip.scope_wishes([])
    assert str(refusal.value) == "the trip is not waiting for a scope: make no further call"


def test_a_wish_read_with_blank_words_is_refused_and_no_id_is_used_up():
    trip = Trip(trip_id=1)
    trip.open(requested(FIVE, preferences="a quiet hotel"))
    for blank in ("", "  \n"):
        with pytest.raises(Refused) as refusal:
            trip.scope_wishes([read("a quiet hotel", 4, 5), read(blank, 4, 5)])
        assert str(refusal.value) == (
            "a wish read gives empty words: write what it asks, or leave the wish out"
        )
        assert trip.scoping_due and trip.revision.wishes == [] and trip.wishes_read == 0
    trip.scope_wishes([read("a quiet hotel", 4, 5)])
    assert trip.revision.wishes == [on_items("w1", "a quiet hotel", [4, 5], [ANNA, DAVID])]
    assert trip.wishes_read == 1


def test_a_scope_of_no_wish_is_accepted_and_every_brief_holds_no_wish():
    trip = scoped(FIVE, words="We are easy.")
    assert trip.revision.wishes == [] and trip.wishes_read == 0
    assert [r.request.wishes for r in trip.request_planning(ids=ids)] == [[]] * len(FIVE.items)


def test_the_fallback_reads_the_whole_text_as_one_wish_of_every_party_across_the_trip():
    words = "Anna only flies nonstop; a quiet hotel"
    trip = Trip(trip_id=1)
    trip.open(requested(FIVE, preferences=words))
    trip.scope_unanswered()
    assert trip.revision.wishes == [across("w1", words, [ANNA, DAVID])]
    assert trip.wishes_read == 1
    wishes = [each.request.wishes for each in trip.request_planning(ids=ids)]
    assert wishes == [[judged_across(words)]] * len(FIVE.items)


def test_the_words_are_stored_without_the_spaces_at_their_ends_where_they_enter():
    trip = Trip(trip_id=1)
    trip.open(requested(FIVE, preferences="  a quiet hotel\n"))
    assert trip.revision.said == ["a quiet hotel"]
    trip.scope_unanswered()
    accepted(trip, FIVE, preferences=" and a pool, please. \n")
    assert trip.revision.said == ["a quiet hotel", "and a pool, please."]
    assert trip.merging.words == "and a pool, please."
    trip.merge_unanswered()
    assert [w.words for w in trip.revision.wishes] == ["a quiet hotel", "and a pool, please."]
    wishes = [each.request.wishes for each in trip.request_planning(ids=ids)]
    both = [judged_across("a quiet hotel"), judged_across("and a pool, please.")]
    assert wishes == [both] * len(FIVE.items)


def test_the_fallbacks_read_the_stored_words_as_they_are():
    """The words are stripped once, where they enter the Trip (`open` and `change`), so the
    fallbacks strip nothing again: words stored with spaces at their ends keep them."""
    trip = Trip(trip_id=1)
    trip.open(requested(FIVE, preferences="a quiet hotel"))
    trip.revision.said = [" a quiet hotel "]
    trip.scope_unanswered()
    accepted(trip, FIVE, preferences="a pool")
    trip._merging = dataclasses.replace(trip.merging, words=" a pool ")
    trip.merge_unanswered()
    assert [w.words for w in trip.revision.wishes] == [" a quiet hotel ", " a pool "]


def test_the_fallbacks_list_the_parties_in_the_order_of_their_numbers():
    """The requirements may list the parties in any order; a wish's parties are always sorted."""
    reversed_parties = FIVE.model_copy(update={"parties": list(reversed(FIVE.parties))})
    trip = Trip(trip_id=1)
    assert trip.open(requested(reversed_parties, preferences="a quiet hotel")) is None
    trip.scope_unanswered()
    accepted(trip, reversed_parties, preferences="and a pool, please")
    trip.merge_unanswered()
    assert trip.revision.wishes == [
        across("w1", "a quiet hotel", [ANNA, DAVID]),
        across("w2", "and a pool, please", [ANNA, DAVID]),
    ]


def test_the_fact_of_a_request_holds_the_trips_list():
    request = requested(FIVE, preferences="a quiet hotel; nothing too dear")
    trip = Trip(trip_id=1)
    assert trip.open(request) is None
    with pytest.raises(RuntimeError, match="the scoping turn has not ended"):
        trip.created(request)
    trip.scope_wishes([read("a quiet hotel", 4, 5), read("nothing too dear")])
    created = trip.created(request)
    assert created == TripCreated(
        trip_id=1,
        customer_id=1,
        trip_reference=trip.reference,
        conversation_id="conversation-1",
        requirements=FIVE,
        requirements_revision=1,
        wishes=trip.revision.wishes,
    )
    assert [w.id for w in created.wishes] == ["w1", "w2"]
    assert trip.revision.said == ["a quiet hotel; nothing too dear"]


def test_a_request_stating_no_words_is_created_with_no_wish_and_no_scoping_turn():
    for words in ("", "   "):
        request = requested(FIVE, preferences=words)
        trip = Trip(trip_id=1)
        assert trip.open(request) is None
        assert not trip.scoping_due
        assert trip.created(request).wishes == []
        assert trip.revision.said == [] and trip.wishes_read == 0


def test_a_request_written_by_a_party_absent_from_it_is_rejected():
    trip = Trip(trip_id=1)
    rejected = trip.open(requested(FIVE, preferences="I fly nonstop", written_by=3))
    assert rejected == TripRequestRejected(
        conversation_id="conversation-1",
        customer_id=1,
        reason="the request is written by party 3, absent from the trip",
    )
    assert trip.revisions == []
    assert Trip(trip_id=1).open(requested(FIVE, preferences="I fly nonstop", written_by=2)) is None


# --- a party removed (R1 to R12), on the trip of Anna and David


ANNA_NONSTOP = read("Anna only flies nonstop", 1, 3, by=[ANNA], strength="must")
POOL = read("a hotel with a pool", 5, strength="nice to have")
DAVID_AISLE = read("David wants an aisle seat on Anna's ticket", 1, by=[DAVID])
EARLY = read("early flights", 1, 2)
TOGETHER = read("the two of us together")
ANNAS_TOTAL = read("Anna's part under 2,000 USD", by=[ANNA])


def without_anna(*wishes: ReadWish, **options) -> Trip:
    """The trip read as the wishes given, then Anna removed by a change stating no words."""
    trip = scoped(FIVE, *wishes)
    accepted(trip, WITHOUT_ANNA, **options)
    return trip


def test_r1_a_wish_asked_by_the_removed_party_alone_is_dropped_though_its_item_stays():
    trip = without_anna(ANNA_NONSTOP, POOL)
    assert [w.id for w in trip.revision.wishes] == ["w2"]
    assert 3 in [item.item for item in trip.requirements.items]


def test_r2_a_shared_wish_loses_the_party_and_keeps_its_id_its_words_its_strength():
    trip = without_anna(ANNA_NONSTOP, POOL)
    assert trip.revision.wishes == [
        on_items("w2", "a hotel with a pool", [5], [DAVID], "nice to have")
    ]


def test_r3_a_wish_on_an_item_removed_with_the_party_is_dropped_though_a_staying_party_asked_it():
    trip = without_anna(DAVID_AISLE, POOL)
    assert [w.id for w in trip.revision.wishes] == ["w2"]


def test_r4_a_wish_on_two_items_keeps_the_one_left():
    trip = without_anna(EARLY)
    assert trip.revision.wishes == [on_items("w1", "early flights", [2], [DAVID])]


def test_r5_a_trip_wide_wish_loses_the_party_and_one_of_that_party_alone_is_dropped():
    trip = without_anna(TOGETHER, ANNAS_TOTAL)
    assert trip.revision.wishes == [across("w1", "the two of us together", [DAVID])]


def test_r6_no_staying_wish_changes_its_id_and_the_next_id_was_never_used():
    trip = without_anna(ANNA_NONSTOP, POOL, EARLY, TOGETHER)
    assert [w.id for w in trip.revision.wishes] == ["w2", "w3", "w4"]
    accepted(trip, WITHOUT_ANNA, preferences="David would like a late checkout.")
    trip.merge_unanswered()
    assert [w.id for w in trip.revision.wishes] == ["w2", "w3", "w4", "w5"]
    assert [w.id for w in trip.revisions[0].wishes] == ["w1", "w2", "w3", "w4"]
    assert trip.wishes_read == 5


def test_r7_an_id_dropped_by_the_removal_may_be_withdrawn_and_one_never_in_force_is_refused():
    trip = without_anna(ANNA_NONSTOP, POOL, withdrawn=["w1"])
    assert [w.id for w in trip.revision.wishes] == ["w2"]
    before = trip.model_dump()
    refusal = trip.change(change_requested(trip, WITHOUT_ANNA, withdrawn=["w9"]))
    assert refusal == TripActionRefused(
        trip_id=1,
        customer_id=1,
        reason="no wish w9 is in force",
        request_type=TRIP_CHANGE_REQUESTED,
    )
    assert trip.model_dump() == before


def test_r8_a_removal_stating_no_words_leaves_the_merge_not_due_though_item_3_lost_a_party():
    trip = without_anna(ANNA_NONSTOP, POOL, EARLY)
    assert not trip.merge_due
    assert trip.changed().wishes == trip.revision.wishes


def test_r9_the_items_whose_people_changed_are_planned_again_and_an_item_unchanged_is_not():
    trip = scoped(FIVE, ANNA_NONSTOP, POOL, EARLY)
    plans = answer_all(trip, trip.request_planning(ids=ids))
    accepted(trip, WITHOUT_ANNA, reason="Anna no longer travels")
    again = trip.request_planning(plans, reason="Anna no longer travels", ids=ids)
    assert [(each.item, each.request.adults) for each in again] == [(3, 1), (4, 1), (5, 1)]


def test_r10_two_parties_of_three_removed_at_once_and_the_last_party_cannot_be_removed():
    three = trip_of(
        flights(1, [P(ANNA), P(DAVID), P(BEA)], J(10), J(17)),
        stay(2, [P(ANNA), P(DAVID), P(BEA)], 10, 17),
    )
    trip = scoped(
        three,
        read("a quiet hotel", 2, by=[ANNA, DAVID, BEA], items=(1, 2)),
        read("Anna and David fly nonstop", 1, by=[ANNA, DAVID], items=(1, 2)),
        read("Bea wants a pool", 2, by=[BEA], items=(1, 2)),
    )
    bea_alone = trip_of(flights(1, [P(BEA)], J(10), J(17)), stay(2, [P(BEA)], 10, 17))
    accepted(trip, bea_alone)
    assert trip.revision.wishes == [
        on_items("w1", "a quiet hotel", [2], [BEA]),
        on_items("w3", "Bea wants a pool", [2], [BEA]),
    ]
    with pytest.raises(ValidationError):  # the contract refuses requirements with no party
        TripRequirements.model_validate({**bea_alone.model_dump(), "parties": []})


def test_r11_requirements_still_naming_the_removed_party_on_an_item_are_refused():
    trip = scoped(FIVE, ANNA_NONSTOP, POOL)
    still = WITHOUT_ANNA.model_copy(
        update={"items": [*WITHOUT_ANNA.items[:1], FIVE.items[2], *WITHOUT_ANNA.items[2:]]}
    )
    before = trip.model_dump()
    refusal = trip.change(change_requested(trip, still))
    assert refusal.reason == "item 3 is for party 1, absent from the trip"
    assert trip.model_dump() == before


def proposed_on_its_first_revision(trip: Trip) -> None:
    """Every item planned, and a proposal of one option on the revision in force, the first."""
    plans = answer_all(trip, trip.request_planning(ids=ids))
    picks = [
        Pick(item=p.item, offered=p.alternatives[0].offered, fare=p.alternatives[0].fares[0])
        for p in plans
    ]
    option = TripItinerary(
        rank=1,
        label="the first",
        rationale="planned",
        picks=picks,
        total=usd(500),
        gives_up=[],
        broken_limits=[],
    )
    trip.proposals.append(
        Proposal(
            requirements_revision=1,
            proposed_at=NOW,
            plans=[p.request_id for p in plans],
            options=[option],
            codes=[[fare_code(p.item, 0, 0) for p in plans]],
            suggestions=[],
        )
    )


def test_r12_an_option_of_the_proposal_before_the_removal_puts_back_the_removed_partys_wishes():
    trip = scoped(FIVE, ANNA_NONSTOP, POOL)
    proposed_on_its_first_revision(trip)
    first = list(trip.revision.wishes)
    accepted(trip, WITHOUT_ANNA)
    (approval,) = trip.approve(selected(trip, 1), ids=ids)
    assert isinstance(approval, ItineraryApproved) and approval.requirements_revision == 1
    assert trip.revision.wishes == first
    assert [w.id for w in trip.revision.wishes] == ["w1", "w2"]
    assert trip.revision.wishes[0].asked_by == [ANNA]
    assert trip.wishes_read == 2


def test_r12_after_an_older_revision_is_approved_the_next_id_is_never_one_used_before():
    """w3 is generated on revision 2, which leaves force when the option of revision 1 is
    approved: the next wish read is w4, and w3, in force nowhere, cannot be withdrawn."""
    trip = scoped(FIVE, ANNA_NONSTOP, POOL)
    proposed_on_its_first_revision(trip)
    accepted(trip, FIVE, preferences="a late flight")
    trip.merge_unanswered()
    assert [w.id for w in trip.revision.wishes] == ["w1", "w2", "w3"]
    (approval,) = trip.approve(selected(trip, 1), ids=ids)
    assert isinstance(approval, ItineraryApproved) and trip.requirements_revision == 1
    accepted(trip, FIVE, preferences="an early flight")
    trip.merge_unanswered()
    assert [w.id for w in trip.revision.wishes] == ["w1", "w2", "w4"]
    assert trip.wishes_read == 4
    refusal = trip.change(change_requested(trip, FIVE, withdrawn=["w3"]))
    assert refusal.reason == "no wish w3 is in force"


# --- a wish withdrawn by its id


# Anna's ticket (item 1), David's (item 2), and the flight shared by both (item 3), each of one
# journey: a trip small enough for every suggestion to be listed.
THREE = trip_of(
    flights(1, [P(ANNA)], J(10)),
    flights(2, [P(DAVID)], J(10)),
    flights(3, [P(ANNA), P(DAVID)], J(13)),
)
NONSTOP = read("Anna only flies nonstop", 1, 3, by=[ANNA], items=(1, 2, 3))
NOT_TOO_DEAR = read("nothing too dear overall", items=(1, 2, 3))
FOUND = {
    1: [flown([d(10)], [300, 340], best=0), flown([d(10)], [250])],
    2: [flown([d(10)], [310, 330], best=0), flown([d(10)], [260])],
    3: [flown([d(13)], [120, 140], best=0), flown([d(13)], [90])],
}


def listed(trip: Trip):
    return suggestions(
        trip.requirements, wishes=trip.revision.wishes, nearest_sums=None, check=lambda r: None
    )


def without_the_wish(trip: Trip):
    return [s for s in listed(trip) if s.label.startswith("Without the wish")]


def test_on_a_trip_of_two_wishes_a_suggestion_leaving_out_each_is_listed():
    trip = scoped(THREE, NONSTOP, NOT_TOO_DEAR)
    first, second = without_the_wish(trip)
    assert (first.label, first.withdrawn_wishes) == (
        "Without the wish: Anna only flies nonstop",
        ["w1"],
    )
    assert (second.label, second.withdrawn_wishes) == (
        "Without the wish: nothing too dear overall",
        ["w2"],
    )
    assert first.summary == 'The parties\' wishes without "Anna only flies nonstop".'
    assert first.requirements == second.requirements == trip.requirements
    others = [s for s in listed(trip) if not s.label.startswith("Without the wish")]
    assert others and all(s.withdrawn_wishes == [] for s in others)


def test_the_proposing_turn_lists_both_suggestions():
    trip = scoped(THREE, NONSTOP, NOT_TOO_DEAR)
    plans = answer_with(trip, trip.request_planning(ids=ids), FOUND)
    assert trip.combine(plans, ids=ids) == []
    shown = trip.proposing.catalogue.suggestions
    assert [each.suggestion.withdrawn_wishes for each in shown][-2:] == [["w1"], ["w2"]]


def test_a_wish_on_items_1_and_3_left_out_plans_items_1_and_3_and_no_other():
    trip = scoped(THREE, NONSTOP, NOT_TOO_DEAR)
    plans = answer_with(trip, trip.request_planning(ids=ids), FOUND)
    taken, _ = without_the_wish(trip)
    accepted(trip, taken.requirements, withdrawn=taken.withdrawn_wishes)
    assert not trip.merge_due
    assert [w.id for w in trip.revision.wishes] == ["w2"]
    assert [request.item for request in trip.request_planning(plans, ids=ids)] == [1, 3]


def test_a_trip_wide_wish_left_out_plans_every_open_item():
    trip = scoped(THREE, NONSTOP, NOT_TOO_DEAR)
    plans = answer_with(trip, trip.request_planning(ids=ids), FOUND)
    _, taken = without_the_wish(trip)
    accepted(trip, taken.requirements, withdrawn=taken.withdrawn_wishes)
    assert not trip.merge_due
    assert [request.item for request in trip.request_planning(plans, ids=ids)] == trip.open_items()


def test_a_change_withdrawing_an_id_not_in_force_is_refused_with_the_reason_and_changes_nothing():
    trip = scoped(THREE, NONSTOP, NOT_TOO_DEAR)
    accepted(trip, THREE, withdrawn=["w1"])
    before = trip.model_dump()
    refusal = trip.change(change_requested(trip, THREE, withdrawn=["w1", "w3"]))
    assert refusal.reason == "no wish w1 is in force; no wish w3 is in force"
    assert trip.model_dump() == before


def test_an_id_withdrawn_twice_counts_once_and_one_not_in_force_is_refused_once():
    trip = scoped(THREE, NONSTOP, NOT_TOO_DEAR)
    accepted(trip, THREE, withdrawn=["w1", "w1"])
    assert [w.id for w in trip.revision.wishes] == ["w2"]
    refusal = trip.change(change_requested(trip, THREE, withdrawn=["w9", "w9"]))
    assert refusal.reason == "no wish w9 is in force"


# --- when the merge is due (D1 to D14), on the trip of Anna and David


QUIET = read("a quiet hotel", 4, 5)


def items_of(requirements, **changed):
    """The requirements with items replaced, by number."""
    return requirements.model_copy(
        update={"items": [changed.get(f"i{item.item}", item) for item in requirements.items]}
    )


def test_d1_new_words_make_the_merge_due():
    trip = scoped(FIVE, TOGETHER)
    accepted(trip, FIVE, preferences="And a pool in Lisbon, please.")
    assert trip.merge_due and trip.merging.items == ()
    assert trip.revision.said == ["the parties' words", "And a pool in Lisbon, please."]
    with pytest.raises(RuntimeError, match="the merge turn has not ended"):
        trip.request_planning(ids=ids)
    trip.merge_unanswered()
    assert trip.revision.wishes == [
        across("w1", "the two of us together", [ANNA, DAVID]),
        across("w2", "And a pool in Lisbon, please.", [ANNA, DAVID]),
    ]


def test_d1_blank_new_words_are_no_words_and_call_for_no_merge():
    trip = scoped(FIVE, TOGETHER)
    accepted(trip, FIVE, preferences="   ")
    assert not trip.merge_due
    assert trip.revision.said == ["the parties' words"]


def test_d2_an_item_new_with_a_wish_on_items_in_force_makes_the_merge_due():
    trip = scoped(FIVE, QUIET)
    added = FIVE.model_copy(update={"items": [*FIVE.items, stay(6, [P(ANNA)], 17, 19)]})
    accepted(trip, added)
    assert trip.merge_due and trip.merging.items == (6,)


def test_d2_blank_new_words_of_a_change_due_for_an_item_are_none():
    added = FIVE.model_copy(update={"items": [*FIVE.items, stay(6, [P(ANNA)], 17, 19)]})
    for words in ("", " \n "):
        trip = scoped(FIVE, QUIET)
        accepted(trip, added, preferences=words)
        assert trip.merge_due and trip.merging.words is None
        assert trip.revision.said == ["the parties' words"]


def test_d3_an_item_new_with_no_words_and_no_wish_on_items_is_not_due_and_the_trip_wide_one_covers_it():
    trip = scoped(FIVE, TOGETHER)
    added = FIVE.model_copy(update={"items": [*FIVE.items, stay(6, [P(ANNA)], 17, 19)]})
    accepted(trip, added)
    assert not trip.merge_due
    assert trip.brief(6).wishes == [judged_across("the two of us together")]


def test_d2_d3_a_wish_on_items_gone_with_its_removed_party_calls_for_no_merge_on_a_new_item():
    """The one wish on items is Anna's alone, and Anna leaves as David gains a new stay: after
    code's steps no wish on items is in force, so the merge is not due."""
    trip = scoped(FIVE, ANNA_NONSTOP, TOGETHER)
    added = WITHOUT_ANNA.model_copy(
        update={"items": [*WITHOUT_ANNA.items, stay(6, [P(DAVID)], 17, 19)]}
    )
    accepted(trip, added)
    assert [w.id for w in trip.revision.wishes] == ["w2"]
    assert not trip.merge_due


def test_d2_d3_a_wish_on_items_withdrawn_by_the_change_calls_for_no_merge_on_a_new_item():
    """The one wish on items is withdrawn by the change adding a stay: after code's steps no
    wish on items is in force, so the merge is not due."""
    trip = scoped(FIVE, QUIET, TOGETHER)
    added = FIVE.model_copy(update={"items": [*FIVE.items, stay(6, [P(ANNA)], 17, 19)]})
    accepted(trip, added, withdrawn=["w1"])
    assert [w.id for w in trip.revision.wishes] == ["w2"]
    assert not trip.merge_due


def test_d4_a_party_removed_is_not_due():
    trip = scoped(FIVE, QUIET, ANNA_NONSTOP)
    accepted(trip, WITHOUT_ANNA)
    assert not trip.merge_due


def test_d5_an_item_removed_is_not_due():
    trip = scoped(FIVE, QUIET, ANNA_NONSTOP)
    accepted(trip, FIVE.model_copy(update={"items": FIVE.items[:4]}))
    assert not trip.merge_due
    assert trip.revision.wishes[0].applies_to.items == [4]


def test_d6_a_party_added_with_no_words_is_not_due_by_itself():
    trip = scoped(FIVE, QUIET)
    bea = Party(party=BEA, name="Party 3", adults=1, children=[])
    joined = items_of(FIVE, i5=stay(5, [P(ANNA), P(DAVID), P(BEA)], 13, 17))
    accepted(trip, joined.model_copy(update={"parties": [*FIVE.parties, bea]}))
    assert not trip.merge_due


def test_d7_a_partys_name_adults_or_children_altered_is_not_due():
    trip = scoped(FIVE, QUIET)
    anna, david = FIVE.parties
    altered = [
        anna.model_copy(update={"name": "Anna", "adults": 2}),
        david.model_copy(update={"children": [Child(age=9, own_seat=True)]}),
    ]
    accepted(trip, FIVE.model_copy(update={"parties": altered}))
    assert not trip.merge_due


def test_d8_a_staying_party_leaving_an_item_changes_that_item():
    left = items_of(FIVE, i4=stay(4, [P(ANNA)], 10, 13))
    trip = scoped(FIVE, QUIET)
    accepted(trip, left)
    assert trip.merge_due and trip.merging.items == (4,)
    trip = scoped(FIVE, TOGETHER)
    accepted(trip, left)
    assert not trip.merge_due


def test_d9_an_items_kind_route_or_city_altered_changes_that_item():
    trip = scoped(FIVE, QUIET)
    porto = stay(5, [P(ANNA), P(DAVID)], 13, 17)
    porto = porto.model_copy(update={"wanted": porto.wanted.model_copy(update={"city": "OPO"})})
    home = J(17).model_copy(update={"destination": "BOS"})
    rerouted = flights(2, [P(DAVID)], J(10), home)
    accepted(trip, items_of(FIVE, i2=rerouted, i5=porto))
    assert trip.merge_due and trip.merging.items == (2, 5)


def test_d10_dates_windows_rooms_and_a_partys_own_dates_are_not_due():
    trip = scoped(FIVE, QUIET)
    moved = items_of(
        FIVE,
        i1=flights(1, [P(ANNA)], J(10, 1, 1), J(17)),
        i4=stay(4, [P(ANNA, 11), P(DAVID)], 10, 13, rooms=1),
    )
    accepted(trip, moved)
    assert not trip.merge_due


def test_d11_budgets_are_not_due():
    trip = scoped(FIVE, QUIET)
    accepted(trip, FIVE.model_copy(update={"budgets": [budget(at_most=limit(5000))]}))
    assert not trip.merge_due


def test_d12_ids_withdrawn_are_not_due():
    trip = scoped(FIVE, QUIET, TOGETHER)
    accepted(trip, FIVE, withdrawn=["w2"])
    assert not trip.merge_due
    assert [w.id for w in trip.revision.wishes] == ["w1"]


def test_d13_a_writer_stated_with_no_words_is_not_due():
    trip = scoped(FIVE, QUIET)
    accepted(trip, FIVE, written_by=DAVID)
    assert not trip.merge_due


def test_d14_a_writer_added_or_removed_by_the_change_is_accepted_and_any_other_is_refused():
    bea = Party(party=BEA, name="Bea", adults=1, children=[])
    with_bea = items_of(FIVE, i5=stay(5, [P(ANNA), P(DAVID), P(BEA)], 13, 17))
    with_bea = with_bea.model_copy(update={"parties": [*FIVE.parties, bea]})
    trip = scoped(FIVE, QUIET)
    accepted(trip, with_bea, written_by=BEA, preferences="I would like a pool.")
    assert trip.merge_due
    trip = scoped(FIVE, QUIET)
    accepted(trip, WITHOUT_ANNA, written_by=ANNA, preferences="I cannot come after all.")
    assert trip.merge_due
    trip = scoped(FIVE, QUIET)
    before = trip.model_dump()
    refusal = trip.change(change_requested(trip, FIVE, written_by=BEA, preferences="a pool"))
    assert refusal == TripActionRefused(
        trip_id=1,
        customer_id=1,
        reason="the change is written by party 3, neither on the trip before it nor stated by it",
        request_type=TRIP_CHANGE_REQUESTED,
    )
    assert trip.model_dump() == before


# --- the fact of a change


def test_the_fact_of_a_change_holds_the_list_in_force_after_code_and_the_merge():
    trip = scoped(FIVE, ANNA_NONSTOP, POOL)
    accepted(trip, WITHOUT_ANNA, reason="Anna no longer travels", preferences="a late flight")
    with pytest.raises(RuntimeError, match="the merge turn has not ended"):
        trip.changed()
    trip.merge_unanswered()
    assert trip.changed() == TripChanged(
        trip_id=1,
        customer_id=1,
        requirements=WITHOUT_ANNA,
        requirements_revision=2,
        wishes=[
            on_items("w2", "a hotel with a pool", [5], [DAVID], "nice to have"),
            across("w3", "a late flight", [DAVID]),
        ],
        reason="Anna no longer travels",
    )


def test_the_merges_fallback_with_no_new_words_leaves_the_wishes_as_code_left_them():
    trip = scoped(FIVE, QUIET, ANNA_NONSTOP)
    added = FIVE.model_copy(update={"items": [*FIVE.items, stay(6, [P(ANNA)], 17, 19)]})
    accepted(trip, added)
    before = list(trip.revision.wishes)
    trip.merge_unanswered()
    assert trip.revision.wishes == before and trip.wishes_read == 2
    assert not trip.merge_due
    with pytest.raises(RuntimeError, match="not waiting for a merge"):
        trip.merge_unanswered()


def test_each_items_brief_holds_the_words_of_the_wishes_applying_to_it():
    trip = scoped(FIVE, ANNA_NONSTOP, QUIET, TOGETHER)
    wishes = {each.item: each.request.wishes for each in trip.request_planning(ids=ids)}
    together = judged_across("the two of us together")
    assert wishes[1] == [judged_on_item("Anna only flies nonstop", "must"), together]
    assert wishes[2] == [together]
    assert wishes[4] == [judged_on_item("a quiet hotel"), together]
