"""The merge of a change's new words into the wishes in force, with no model: `Trip.merge` and its
checks M1 to M13, the words of the tools as the model reads them, and the party writing, kept
on each turn reading the wishes. Every expected value is written by hand. Today is 1 February
2027 on the Trip's clock; the trips travel in March 2027 (d(10) is 10 March)."""

import pytest
from agentic_eda.state import Refused
from booking_agent import trip as trip_module
from booking_agent.trip import ChangedWish, ItemAnswer, ReadWish, Trip
from conftest import ANNA, BEA, DAVID, J, P, flights, stay
from test_wishes import (
    ANNA_NONSTOP,
    FIVE,
    ITEMS,
    NONE_APPLIES,
    POOL,
    QUIET,
    TOGETHER,
    WITHOUT_ANNA,
    accepted,
    across,
    on_items,
    read,
    scoped,
)
from travel_agency.events.booking import Party
from trips import NOW, answer_all, ids, requested


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(trip_module, "now", lambda: NOW)


def stated(
    id: str,
    *applying: int,
    words: str | None = None,
    by=(ANNA, DAVID),
    strength="important",
    items=ITEMS,
) -> ChangedWish:
    """A wish in force as the model states it in `changed`: on the items named, answering for
    every item of the trip; judged across the trip where none is named. Null words keep its
    words."""
    if not applying:
        return ChangedWish(
            id=id, wish=words, asked_by=list(by), strength=strength, scope="trip", items=[]
        )
    answers = [ItemAnswer(item=n, applies=n in applying, reason="read") for n in items]
    return ChangedWish(
        id=id, wish=words, asked_by=list(by), strength=strength, scope="items", items=answers
    )


SIX = (*ITEMS, 6)
# The trip of Anna and David with a sixth item, a stay for Anna after the last flight.
WITH_A_STAY = FIVE.model_copy(update={"items": [*FIVE.items, stay(6, [P(ANNA)], 17, 19)]})
# The trip once Anna leaves the shared flight, item 3, and stays on the trip.
ANNA_LEAVES_3 = FIVE.model_copy(
    update={"items": [*FIVE.items[:2], flights(3, [P(DAVID)], J(13)), *FIVE.items[3:]]}
)
# Anna leaves item 3, and a stay for her, item 6, is added: two items new or changed.
ANNA_LEAVES_3_WITH_A_STAY = ANNA_LEAVES_3.model_copy(
    update={"items": [*ANNA_LEAVES_3.items, stay(6, [P(ANNA)], 17, 19)]}
)
AISLE_ON_3 = read("an aisle seat on the flight to Porto", 3, by=[ANNA])


def merging(*wishes: ReadWish, requirements=FIVE, words="and a pool, please", **options) -> Trip:
    """The trip read as the wishes given, then changed, the merge due."""
    trip = scoped(FIVE, *wishes)
    accepted(trip, requirements, preferences=words, **options)
    assert trip.merge_due
    return trip


def refused(trip: Trip, *call) -> str:
    """The reason of a refused merge, the Trip unchanged and still waiting for the merge."""
    before, read_before = trip.model_dump(), trip.wishes_read
    with pytest.raises(Refused) as refusal:
        trip.merge(*call)
    assert trip.model_dump() == before and trip.wishes_read == read_before
    assert trip.merge_due
    return str(refusal.value)


# --- the ids named (M1 to M4)


def test_m1_an_id_never_in_force_is_refused():
    trip = merging(QUIET, TOGETHER)
    assert refused(trip, [], [], ["w9"]) == "no wish w9 is in force"
    assert refused(trip, [], [stated("w7")], []) == "no wish w7 is in force"


def test_m2_an_id_dropped_by_the_changes_own_removal_is_refused():
    trip = merging(ANNA_NONSTOP, POOL, requirements=WITHOUT_ANNA)
    assert [w.id for w in trip.revision.wishes] == ["w2"]
    assert refused(trip, [], [], ["w1"]) == "no wish w1 is in force"
    assert (
        refused(trip, [], [stated("w1", 3, by=[DAVID], items=(2, 3, 4, 5))], [])
        == "no wish w1 is in force"
    )


def test_m3_an_id_both_changed_and_withdrawn_is_refused():
    trip = merging(QUIET, TOGETHER)
    reason = refused(trip, [], [stated("w2", strength="must")], ["w2"])
    assert reason == "the wish w2 is both changed and withdrawn"


def test_m4_an_id_named_twice_is_refused():
    trip = merging(QUIET, TOGETHER)
    assert refused(trip, [], [], ["w1", "w1"]) == "the wish w1 is named twice"
    twice = [stated("w2"), stated("w2", strength="must")]
    assert refused(trip, [], twice, []) == "the wish w2 is named twice"


# --- the wishes added or changed (M5 to M9), every reason stated


def test_m5_to_m9_every_reason_of_a_wish_added_or_changed_is_stated():
    trip = merging(QUIET, TOGETHER)
    absent_item = read("a pool", 5)
    absent_item = absent_item.model_copy(
        update={"items": [*absent_item.items, ItemAnswer(item=6, applies=True, reason="read")]}
    )
    twice = stated("w1", 4)
    twice = twice.model_copy(
        update={"items": [*twice.items, ItemAnswer(item=4, applies=False, reason="read")]}
    )
    reason = refused(
        trip,
        [
            read("an aisle seat", 1, by=[]),
            read("a late flight", 2, by=[DAVID, BEA]),
            read("a lift", 9),
            read("early flights", 1, 2).model_copy(update={"scope": "trip"}),
            absent_item,
        ],
        [stated("w2", by=[]), twice],
        [],
    )
    assert reason == (
        "the wish 'an aisle seat' names no party asking it; "
        "the wish 'a late flight' names party 3, absent from the trip; "
        "the wish 'a lift' applies to no item: mark it as judged across the trip; "
        "the wish 'early flights' is judged across the trip, so it answers for no item; "
        "the wish 'a pool' answers for item 6, absent from the trip; "
        "the wish w2 names no party asking it; "
        "the wish w1 answers twice for item 4"
    )


def test_m6_a_party_named_twice_on_a_wish_changed_is_refused():
    trip = merging(QUIET, TOGETHER)
    reason = refused(trip, [], [stated("w2", by=[ANNA, DAVID, ANNA])], [])
    assert reason == "the wish w2 names party 1 twice"


# --- an item new or changed (M10)


def test_m10_on_an_item_new_a_wish_on_items_not_named_in_changed_is_refused():
    trip = merging(QUIET, TOGETHER, requirements=WITH_A_STAY, words="")
    assert trip.merging.items == (6,)
    reason = refused(trip, [], [], [])
    assert reason == (
        "the wish w1 is not in `changed` saying whether it applies to item 6, new or changed"
    )
    trip.merge([], [stated("w1", 4, 5, 6, items=SIX)], [])
    assert trip.revision.wishes == [
        on_items("w1", "a quiet hotel", [4, 5, 6], [ANNA, DAVID]),
        across("w2", "the two of us together", [ANNA, DAVID]),
    ]
    assert not trip.merge_due


def test_m10_with_new_words_a_wish_on_items_not_named_in_changed_is_refused():
    trip = merging(QUIET, TOGETHER, requirements=WITH_A_STAY, words="and a pool, please")
    assert trip.merging.items == (6,)
    pool = read("a pool", 4, 5, 6, items=SIX)
    reason = refused(trip, [pool], [], [])
    assert reason == (
        "the wish w1 is not in `changed` saying whether it applies to item 6, new or changed"
    )
    trip.merge([pool], [stated("w1", 4, 5, items=SIX)], [])
    assert trip.revision.wishes == [
        on_items("w1", "a quiet hotel", [4, 5], [ANNA, DAVID]),
        across("w2", "the two of us together", [ANNA, DAVID]),
        on_items("w3", "a pool", [4, 5, 6], [ANNA, DAVID]),
    ]


def test_m10_on_two_items_new_or_changed_the_refusal_names_the_wish_left_out_and_both_items():
    trip = merging(QUIET, ANNA_NONSTOP, requirements=ANNA_LEAVES_3_WITH_A_STAY, words="")
    assert trip.merging.items == (3, 6)
    reason = refused(trip, [], [stated("w1", 4, 5, items=SIX)], [])
    assert reason == (
        "the wish w2 is not in `changed` saying whether it applies to items 3 and 6, new or changed"
    )
    nonstop = stated("w2", 1, by=[ANNA], strength="must", items=SIX)
    trip.merge([], [stated("w1", 4, 5, items=SIX), nonstop], [])
    assert trip.revision.wishes[1] == on_items("w2", "Anna only flies nonstop", [1], [ANNA], "must")


def test_m10_a_wish_on_items_withdrawn_and_absent_from_changed_is_accepted():
    trip = merging(QUIET, TOGETHER, requirements=WITH_A_STAY, words="no quiet hotel after all")
    trip.merge([], [], ["w1"])
    assert trip.revision.wishes == [across("w2", "the two of us together", [ANNA, DAVID])]


def test_m10_a_trip_wide_wish_need_not_be_named_on_an_item_new():
    trip = merging(QUIET, TOGETHER, requirements=WITH_A_STAY, words="")
    trip.merge([], [stated("w1", 4, 5, items=SIX)], [])
    assert trip.revision.wishes[1] == across("w2", "the two of us together", [ANNA, DAVID])


# --- a wish changed to apply to no item, as when its party leaves its only item (D8)


def test_a_wish_changed_to_apply_to_no_item_is_told_to_be_withdrawn_and_a_first_reading_is_not():
    trip = merging(AISLE_ON_3, QUIET, requirements=ANNA_LEAVES_3, words="")
    nowhere = stated("w1", by=[ANNA]).model_copy(
        update={
            "scope": "items",
            "items": [ItemAnswer(item=n, applies=False, reason="read") for n in ITEMS],
        }
    )
    reason = refused(trip, [read("a lift", 9)], [nowhere, stated("w2", 4, 5)], [])
    assert reason == (
        "the wish 'a lift' applies to no item: mark it as judged across the trip; "
        "the wish w1 applies to no item: name it in `withdrawn` if it applies nowhere now, "
        "or mark it as judged across the trip"
    )


def test_d8_a_wish_on_the_item_its_party_left_alone_is_withdrawn_and_the_item_planned_without_it():
    """Anna leaves the shared flight, item 3, and stays on the trip; her wish applied there
    alone. The merge withdrawing it is accepted, and item 3 alone is planned again, with no
    wish."""
    trip = scoped(FIVE, AISLE_ON_3, QUIET)
    plans = answer_all(trip, trip.request_planning(ids=ids))
    accepted(trip, ANNA_LEAVES_3)
    assert trip.merging.items == (3,) and trip.merging.words is None
    trip.merge([], [stated("w2", 4, 5)], ["w1"])
    assert trip.revision.wishes == [on_items("w2", "a quiet hotel", [4, 5], [ANNA, DAVID])]
    assert trip.wishes_read == 2
    (again,) = trip.request_planning(plans, ids=ids)
    assert again.item == 3 and again.request.preferences == NONE_APPLIES


# --- words given blank, refused with a reason and no id used up


def test_a_wish_changed_with_blank_words_is_refused_and_null_words_keep_them():
    trip = merging(QUIET, TOGETHER, words="the hotel matters most")
    for blank in ("", "  \n"):
        reason = refused(trip, [], [stated("w1", 4, 5, words=blank, strength="must")], [])
        assert reason == "the wish w1 gives empty words: leave `wish` null to keep its words"
    trip.merge([], [stated("w1", 4, 5, strength="must")], [])
    assert trip.revision.wishes[0] == on_items("w1", "a quiet hotel", [4, 5], [ANNA, DAVID], "must")


def test_a_wish_added_with_blank_words_is_refused_and_no_id_is_used_up():
    trip = merging(QUIET, TOGETHER, words="and a pool, please")
    for blank in ("", " \t "):
        reason = refused(trip, [read(blank, 4, 5)], [], [])
        assert reason == "an added wish gives empty words"
    trip.merge([read("a pool", 4, 5)], [], [])
    assert trip.revision.wishes[-1] == on_items("w3", "a pool", [4, 5], [ANNA, DAVID])
    assert trip.wishes_read == 3


# --- what a merge keeps (M11 to M13)


def test_m11_a_changed_wish_with_null_words_keeps_its_words_and_an_unnamed_wish_is_unchanged():
    quiet = read("  A quiet hotel,  please ", 4, 5)
    trip = merging(quiet, ANNA_NONSTOP, TOGETHER, words="Anna would rather fly nonstop")
    unnamed = trip.revision.wishes[1:]
    trip.merge([], [stated("w1", 4, by=[DAVID], strength="nice to have")], [])
    assert trip.revision.wishes[0] == on_items(
        "w1", "  A quiet hotel,  please ", [4], [DAVID], "nice to have"
    )
    assert trip.revision.wishes[1:] == unnamed


def test_m11_a_changed_wish_with_words_takes_them_and_keeps_its_id():
    trip = merging(QUIET, TOGETHER, words="the hotel should have a garden, not just be quiet")
    trip.merge([], [stated("w1", 4, 5, words="a quiet hotel with a garden")], [])
    assert trip.revision.wishes[0] == on_items(
        "w1", "a quiet hotel with a garden", [4, 5], [ANNA, DAVID]
    )
    assert trip.wishes_read == 2


def test_m12_a_call_of_three_empty_lists_is_accepted_where_no_item_is_new_or_changed():
    trip = merging(QUIET, TOGETHER, words="We are looking forward to it.")
    before = list(trip.revision.wishes)
    assert trip.merging.items == ()
    trip.merge([], [], [])
    assert trip.revision.wishes == before and trip.wishes_read == 2
    assert not trip.merge_due
    assert trip.changed().wishes == before


def test_m13_a_changed_wish_stated_exactly_as_it_stands_with_null_words_changes_nothing():
    trip = merging(ANNA_NONSTOP, QUIET, TOGETHER, words="Anna still only flies nonstop.")
    before = trip.model_dump()["revisions"]
    as_it_stands = [
        stated("w1", 3, 1, by=[ANNA], strength="must"),
        stated("w2", 5, 4, by=[DAVID, ANNA]),
        stated("w3", by=[DAVID, ANNA]),
    ]
    trip.merge([], as_it_stands, [])
    assert trip.model_dump()["revisions"] == before


def test_m13_the_fallbacks_wish_restated_as_it_stands_changes_nothing_whatever_the_partys_order():
    reversed_parties = FIVE.model_copy(update={"parties": list(reversed(FIVE.parties))})
    trip = Trip(trip_id=1)
    assert trip.open(requested(reversed_parties, preferences="a quiet hotel")) is None
    trip.scope_unanswered()
    accepted(trip, reversed_parties, preferences="nothing new")
    before = trip.model_dump()["revisions"]
    trip.merge([], [stated("w1", by=[ANNA, DAVID])], [])
    assert trip.model_dump()["revisions"] == before


# --- the merge, accepted


def test_the_wishes_added_take_the_next_ids_in_the_order_of_the_call_after_the_kept_ones():
    trip = merging(QUIET, ANNA_NONSTOP, TOGETHER, words="a pool; and David flies early")
    with pytest.raises(Refused):
        trip.merge([read("a pool", 9)], [], [])
    trip.merge(
        [read("a pool", 4, 5, strength="nice to have"), read("David flies early", 2, by=[DAVID])],
        [],
        ["w2"],
    )
    assert trip.revision.wishes == [
        on_items("w1", "a quiet hotel", [4, 5], [ANNA, DAVID]),
        across("w3", "the two of us together", [ANNA, DAVID]),
        on_items("w4", "a pool", [4, 5], [ANNA, DAVID], "nice to have"),
        on_items("w5", "David flies early", [2], [DAVID]),
    ]
    assert trip.wishes_read == 5
    assert trip.changed().wishes == trip.revision.wishes


def test_a_merge_is_refused_when_the_trip_is_not_waiting_for_one():
    trip = scoped(FIVE, QUIET)
    with pytest.raises(Refused) as refusal:
        trip.merge([], [], [])
    assert str(refusal.value) == "the trip is not waiting for a merge"


def test_an_item_is_planned_again_when_a_wishs_strength_alone_changes():
    trip = scoped(FIVE, QUIET, TOGETHER)
    plans = answer_all(trip, trip.request_planning(ids=ids))
    accepted(trip, FIVE, preferences="The quiet hotel matters most to us.")
    trip.merge([], [stated("w1", 4, 5, strength="must")], [])
    again = trip.request_planning(plans, ids=ids)
    assert [request.item for request in again] == [4, 5]
    assert again[0].request.preferences.startswith(
        "The parties' wishes that apply to this item:\n  1. a quiet hotel (a must)\n"
    )


# --- the words of the tools, as the model reads them


def words(text: str) -> str:
    return " ".join(text.split())


def test_the_tools_words_say_who_asks_a_wish_and_how_strong_it_is():
    assert words(Trip.scope.__doc__) == (
        "Record the parties' wishes, read from their words. Each wish says who asks it and how "
        "strong it is, and either says, for every item of the trip, whether it applies to that "
        "item and why, or is marked as judged across the whole trip; a text holding no wish is "
        "answered with none. Called once, before the items are planned."
    )
    assert words(Trip.merge.__doc__) == (
        "Bring the parties' wishes up to date with their new words: wishes added, wishes in "
        "force changed under their ids, and the ids of wishes withdrawn. A wish in force named "
        "in none of the three stays as it is. Called once, before the items are planned again."
    )
    changed, read_ = ChangedWish.model_fields, ReadWish.model_fields
    assert changed["id"].description == "The id of a wish in force, such as w2."
    assert changed["wish"].description == (
        "New words for the wish, where what it asks has changed. Null keeps its words."
    )
    for field in ("asked_by", "strength", "scope", "items"):
        assert changed[field].description == read_[field].description
    assert read_["asked_by"].description == (
        "The numbers of the parties asking the wish. At least one."
    )
    assert read_["strength"].description == "`must`, `important`, or `nice to have`."


def test_the_words_of_a_changed_wish_are_not_required_and_null_by_default():
    assert ChangedWish.model_fields["wish"].is_required() is False
    assert "wish" not in ChangedWish.model_json_schema()["required"]
    unworded = ChangedWish(id="w1", asked_by=[ANNA], strength="must", scope="trip", items=[])
    assert unworded.wish is None


# --- the party writing, kept on each turn reading the wishes


def test_the_scoping_turn_keeps_the_party_writing_the_request():
    trip = Trip(trip_id=1)
    trip.open(requested(FIVE, preferences="I only fly nonstop", written_by=DAVID))
    assert trip.scoping.writer == DAVID
    unsigned = Trip(trip_id=2)
    unsigned.open(requested(FIVE, preferences="a quiet hotel"))
    assert unsigned.scoping.writer is None


def test_the_merge_turn_keeps_the_party_writing_the_change_one_added_by_it_included():
    bea = Party(party=BEA, name="Bea", adults=1, children=[])
    with_bea = FIVE.model_copy(
        update={
            "parties": [*FIVE.parties, bea],
            "items": [*FIVE.items, stay(6, [P(BEA)], 17, 19)],
        }
    )
    trip = merging(QUIET, requirements=with_bea, words="I would like a pool.", written_by=BEA)
    assert trip.merging.writer == BEA
    trip = merging(QUIET, words="a pool")
    assert trip.merging.writer is None
