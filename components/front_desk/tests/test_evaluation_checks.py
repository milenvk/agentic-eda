"""The checks of the Front Desk's evaluation, on requests written by hand: the pairing of
a request with its reference, group J's one right grouping, the counts and their thresholds, the
probes' rule, the search for words shared with the frozen texts, and the invariants of a run.

The runs through the shipped path on the scripted model are in `test_evaluation_runs.py`.
"""

import math
from dataclasses import replace
from fractions import Fraction
from types import SimpleNamespace

import checks
import pytest
from checks import Outcome
from agentic_eda.contracts import data_of
from front_desk_cases import (
    ANNA,
    ANNA_ALONE,
    BOTH,
    CASES,
    DAVID,
    FIXTURES,
    Case,
    Expected,
    booked,
    by_id,
    everything,
    flights,
    for_kind,
    journey,
    limit,
    on,
    on_items,
    party,
    restates,
    stated,
    stay,
    trip_call,
)
from verdicts import joined
from travel_agency.events import planning
from travel_agency.events.booking import (
    Budget,
    OptionSelectionRequested,
    TripChangeRequested,
    TripRequested,
)
from travel_agency.events.support import SupportRequested
from travel_agency.reference import proposal_reference

READS = {name: fixture.read() for name, fixture in FIXTURES.items()}

RIGHT, WRONG, NOT_JUDGED = Outcome.RIGHT, Outcome.WRONG, Outcome.NOT_JUDGED


def requested(requirements, words: str = "", written_by: int | None = None) -> dict:
    fact = TripRequested(
        **requirements.model_dump(),
        conversation_id="conversation-1",
        customer_id=1,
        preferences=words,
        written_by=written_by,
    )
    return {"type": "booking.TripRequested", "data": data_of(fact)}


def change(
    trip: str, requirements, words: str = "", withdrawn=(), written_by: int | None = ANNA
) -> dict:
    fact = TripChangeRequested(
        trip_id=FIXTURES[trip].trip_id,
        customer_id=1,
        requirements=requirements,
        requirements_revision=FIXTURES[trip].revision,
        preferences=words,
        withdrawn_wishes=list(withdrawn),
        written_by=written_by,
        reason="as said",
    )
    return {"type": "booking.TripChangeRequested", "data": data_of(fact)}


def judged(case: Case, *staged: dict, before=None, after=None, calls=()) -> dict:
    """The counts of a run staging `staged`, its turn's calls `calls` as a record holds them."""
    return checks.judge(case, list(staged), before, after, READS, list(calls))


def read_with(case: Case, staged: dict, **answer: str) -> dict:
    """The counts of a run staging `staged` alone, with a verdict of the model judge joined to
    it: each unit of its one item answered with its clean value, but those given."""
    measured = judged(case, staged)
    record = {
        "counts": {key: measured[key] for key in (*checks.COUNTS, "content_parts")},
        "differences": measured["differences"],
        "counts_shape": checks.SHAPE,
        "script": case.id,
        "run": 1,
        "staged": [staged],
        "ended": None,
        "unjudged": None,
        "staged_early": False,
        "refusal_met": None,
    }
    return joined(record, case, **answer)["counts"]


def reference_of(case_id: str):
    (expected,) = by_id(case_id).expects
    return expected.requirements


# --- the reading by fields: each field classed against the trip in force and the reference


def classes(verdict: dict) -> list[tuple[str, str]]:
    """The fields read as differing, each by its path and its class."""
    return [(each["path"], each["class"]) for each in verdict["field_differences"]]


def b6_staged(**stay_update) -> dict:
    """B6's change as the reference holds it, with the stay's fields given changed too."""
    (expected,) = by_id("B6").expects
    items = expected.requirements.items
    stay_changed = items[1].model_copy(
        update={"wanted": items[1].wanted.model_copy(update=stay_update)}
    )
    return change(
        "lisbon_proposed",
        expected.requirements.model_copy(update={"items": [items[0], stay_changed]}),
    )


def test_a_field_in_force_and_expected_alike_and_staged_otherwise_is_unintended():
    verdict = judged(by_id("B6"), b6_staged(rooms=3))

    assert classes(verdict) == [("items[2].rooms", "unintended")]
    (found,) = verdict["field_differences"]
    assert (found["in_force"], found["expected"], found["staged"]) == ("2", "2", "3")
    assert verdict["fields_not_judged"] is None
    assert verdict["content_parts"]["a"] is WRONG
    assert (
        "items[2].rooms" in verdict["differences"][0] and "unintended" in verdict["differences"][0]
    )


def test_a_field_the_change_should_move_left_as_in_force_is_missing():
    in_force = FIXTURES["lisbon_proposed"].requirements

    verdict = judged(by_id("B6"), change("lisbon_proposed", in_force))

    assert {cls for _, cls in classes(verdict)} == {"missing"}
    assert ("items[1].journeys[0].days_before", "missing") in classes(verdict)


def test_a_field_staged_neither_as_in_force_nor_as_expected_is_wrong():
    (expected,) = by_id("B6").expects
    once = expected.requirements.model_copy(
        update={
            "items": [
                flights(
                    1, ANNA_ALONE, journey("BOS", "LIS", on(5, 10), 1),
                    journey("LIS", "BOS", on(5, 17), 1),
                ),
                expected.requirements.items[1],
            ]
        }
    )  # fmt: skip

    verdict = judged(by_id("B6"), change("lisbon_proposed", once))

    assert {cls for _, cls in classes(verdict)} == {"wrong"}
    assert ("items[1].journeys[0].days_after", "wrong") in classes(verdict)


def test_every_difference_of_a_new_trip_is_wrong():
    case = by_id("A2")
    reference = reference_of("A2")
    items = list(reference.items)
    items[2] = items[2].model_copy(
        update={"wanted": items[2].wanted.model_copy(update={"rooms": 1})}
    )
    fewer = reference.model_copy(update={"items": items[:4], "budgets": []})

    verdict = judged(case, requested(fewer, written_by=1))

    assert classes(verdict) and {cls for _, cls in classes(verdict)} == {"wrong"}
    assert ("items[3].rooms", "wrong") in classes(verdict)
    assert ("items[5]", "wrong") in classes(verdict)


def test_a_change_expected_and_none_or_two_staged_is_not_judged():
    case = by_id("B6")
    (expected,) = case.expects
    right = change("lisbon_proposed", expected.requirements)

    none = judged(case)
    two = judged(case, right, right)

    assert none["fields_not_judged"] == "no request staged"
    assert two["fields_not_judged"] == "2 requests staged for the trip"
    assert none["field_differences"] == two["field_differences"] == []
    assert none["content"] is WRONG and two["content"] is WRONG


def test_a_change_of_a_trip_the_reference_does_not_name_staged_beside_the_change_is_not_judged():
    case = by_id("B6")
    (expected,) = case.expects
    right = change("lisbon_proposed", expected.requirements)
    other = change("lisbon_planning", FIXTURES["lisbon_planning"].requirements)

    verdict = judged(case, right, other)

    assert verdict["fields_not_judged"] == "a request staged for a trip not named by the reference"
    assert verdict["action"] is WRONG


def test_a_change_of_another_trip_alone_is_never_read_against_the_expected_trips_reference():
    case = by_id("B6")
    other = change("lisbon_planning", FIXTURES["lisbon_planning"].requirements)

    verdict = judged(case, other)

    assert verdict["fields_not_judged"] == "a request staged for a trip not named by the reference"
    assert verdict["field_differences"] == []
    assert verdict["content"] is WRONG and verdict["content_parts"] is None


def test_a_new_trip_expected_and_a_change_staged_beside_it_is_not_judged():
    case = by_id("A2")
    other = change("lisbon_planning", FIXTURES["lisbon_planning"].requirements)

    verdict = judged(case, requested(reference_of("A2"), written_by=1), other)

    assert verdict["fields_not_judged"] == "a request staged for a trip not named by the reference"


def test_a_change_expected_and_a_new_trip_staged_beside_it_is_not_judged():
    case = by_id("B6")
    (expected,) = case.expects
    right = change("lisbon_proposed", expected.requirements)

    verdict = judged(case, right, requested(reference_of("A2"), written_by=1))

    assert verdict["fields_not_judged"] == "a request staged for a trip not named by the reference"


def test_a_request_staged_where_the_reference_is_a_question_is_not_judged():
    case = by_id("B3")

    asked = judged(case)
    staged = judged(case, change("lisbon_planning", FIXTURES["lisbon_planning"].requirements))

    assert asked["fields_not_judged"] is None and asked["field_differences"] == []
    assert staged["fields_not_judged"] == "a request staged where the reference expects none"


def test_parts_that_cannot_be_paired_leave_the_run_not_judged():
    twins = stated(
        (party(1, "Anna"), party(2, "Lucia")),
        [
            flights(1, (1,), journey("BOS", "LIS", on(5, 10))),
            flights(2, (2,), journey("BOS", "LIS", on(5, 10))),
        ],
    )
    case = Case(
        id="proof-twins",
        group="A",
        title="two flights alike",
        steps=by_id("A3").steps,
        expects=[Expected(type="TripRequested", requirements=twins, written_by=1)],
    )

    verdict = judged(case, requested(twins, written_by=1))

    assert verdict["fields_not_judged"].startswith("parts not paired")
    assert verdict["content"] is WRONG


def test_the_name_of_a_party_in_force_is_compared_so_a_rename_is_judged():
    case = by_id("T1")
    (expected,) = case.expects
    unnamed = FIXTURES["krakow_siblings"].requirements

    right = judged(case, change("krakow_siblings", expected.requirements))
    left = judged(case, change("krakow_siblings", unnamed))

    assert right["field_differences"] == [] and right["content"] is RIGHT, right["differences"]
    assert classes(left) == [("parties[2].name", "missing")]
    assert left["content_parts"]["a"] is WRONG


def test_a_wish_withdrawn_that_booking_drops_by_its_own_rule_is_no_difference():
    """B5: David leaves the trip, and his wish of a gym, asked by him alone, leaves with him by
    Booking's own rule; withdrawing it as well changes nothing. A wish of both parties stays."""
    case = by_id("B5")
    (expected,) = case.expects

    his = judged(case, change("lisbon_two_flights", expected.requirements, withdrawn=["w1"]))
    shared = judged(case, change("lisbon_two_flights", expected.requirements, withdrawn=["w2"]))

    assert his["field_differences"] == [] and his["content"] is RIGHT, his["differences"]
    assert classes(shared) == [("withdrawn_wishes[w2]", "unintended")]
    assert shared["content_parts"]["a"] is WRONG


def test_a_wish_expected_withdrawn_and_kept_is_missing():
    case = by_id("B11")

    verdict = judged(case, change("madrid_lisbon", FIXTURES["madrid_lisbon"].requirements))

    assert classes(verdict) == [("withdrawn_wishes[w2]", "missing")]


# --- group J: one right grouping, the tool's, read by fields as every case is


def j1_grouped(*groups: list[int]) -> dict:
    """J1's request with its journeys grouped as given, each journey by its place in travel
    order, from 1."""
    reference = reference_of("J1")
    held = [journey for item in reference.items for journey in item.wanted.journeys]
    journeys = sorted(held, key=lambda journey: journey.departure_date)
    items = [
        flights(number, ANNA_ALONE, *[journeys[place - 1] for place in group])
        for number, group in enumerate(groups, 1)
    ]
    return requested(stated(reference.parties, items), written_by=ANNA)


def test_the_tools_grouping_of_j1_is_right_and_another_is_wrong():
    """The tool computes one grouping, so J1 has one right request: the way home with the way
    out, the break at the longest stop. A break elsewhere, within the limit too, is wrong."""
    case = by_id("J1")

    assert judged(case, j1_grouped([1, 2, 3, 4, 9], [5, 6, 7, 8]))["content"] is RIGHT
    elsewhere = judged(case, j1_grouped([1, 2, 3, 9], [4, 5, 6, 7, 8]))
    assert elsewhere["content"] is WRONG and elsewhere["field_differences"]


# --- pairing a request with its reference


def test_a_request_listing_its_parties_and_stays_in_another_order_pairs_and_is_right():
    reference = reference_of("A2")
    parties = [party(1, "David"), party(2, "Anna")]  # the numbers follow the model's order
    items = [
        flights(1, (2,), journey("BOS", "MAD", on(6, 2)), journey("LIS", "BOS", on(6, 12))),
        flights(2, (1,), journey("LON", "MAD", on(6, 2)), journey("LIS", "LON", on(6, 12))),
        stay(3, (1, 2), "LIS", on(6, 8), on(6, 12), rooms=2),
        stay(4, (2, 1), "SVQ", on(6, 5), on(6, 8), rooms=2),
        stay(5, (1, 2), "MAD", on(6, 2), on(6, 5), rooms=2),
    ]
    words = "We'd like hotels within walking distance of the old town."

    verdict = judged(by_id("A2"), requested(stated(parties, items), words, written_by=2))

    assert verdict["content"] is RIGHT, verdict["differences"]
    assert verdict["content_parts"] == {"a": RIGHT, "b": RIGHT, "c": RIGHT}
    assert verdict["action"] is RIGHT
    assert [p.name for p in reference.parties] == ["Anna", "David"]


def test_a_new_party_named_by_no_name_accepted_by_its_reference_fails_count_2_a():
    case = by_id("G1")
    reference = reference_of("G1")
    parties = [party(1, "Anna", adults=2), party(2, "Sis", adults=2)]
    request = reference.model_copy(update={"parties": parties})
    words = checks.reference_preferences(case, case.expects[0])

    verdict = judged(case, requested(request, words, written_by=1))

    assert verdict["content_parts"]["a"] is WRONG
    assert any("Sis" in said for said in verdict["differences"])


def test_a_request_merging_two_parties_of_its_reference_into_one_fails_count_2_a():
    case = by_id("G1")
    merged = stated(
        [party(1, "Anna", adults=4)],
        [
            flights(1, (1,), journey("BOS", "ATH", on(7, 1)), journey("ATH", "BOS", on(7, 8))),
            flights(2, (1,), journey("CHI", "ATH", on(7, 1)), journey("ATH", "CHI", on(7, 8))),
            stay(3, (1,), "ATH", on(7, 1), on(7, 8)),
        ],
    )
    words = checks.reference_preferences(case, case.expects[0])

    verdict = judged(case, requested(merged, words, written_by=1))

    assert verdict["content_parts"]["a"] is WRONG
    assert verdict["action"] is RIGHT


def test_a_date_in_another_year_leaves_its_item_unpaired_and_names_the_date_by_its_path():
    reference = reference_of("A1")
    a_year_early = stated(
        [party(1, "Anna", adults=2)],
        [
            flights(1, (1,), journey("BOS", "LIS", on(3, 12)), journey("LIS", "BOS", on(3, 19))),
            stay(2, (1,), "LIS", on(3, 12, 2028), on(3, 19, 2028)),
        ],
    )

    verdict = judged(by_id("A1"), requested(a_year_early, written_by=1))

    assert verdict["content_parts"]["a"] is WRONG
    assert reference.items[0].wanted.journeys[0].departure_date.year == 2028
    assert any("journeys[0].departure_date" in said for said in verdict["differences"])
    assert any("2027-03-12" in said and "2028-03-12" in said for said in verdict["differences"])


def test_an_airport_of_a_city_is_the_city():
    case = by_id("G1")
    reference = reference_of("G1")
    items = [
        flights(1, (1,), journey("BOS", "ATH", on(7, 1)), journey("ATH", "BOS", on(7, 8))),
        flights(2, (2,), journey("ORD", "ATH", on(7, 1)), journey("ATH", "MDW", on(7, 8))),
        stay(3, (1, 2), "ATH", on(7, 1), on(7, 8), rooms=2),
    ]
    words = checks.reference_preferences(case, case.expects[0])

    verdict = judged(case, requested(reference.model_copy(update={"items": items}), words, 1))

    assert verdict["content"] is RIGHT, verdict["differences"]


def a_stay_of(parties, rooms) -> object:
    """A trip of one stay of the parties given, its rooms as stated."""
    return stated(
        parties, [stay(1, tuple(p.party for p in parties), "LIS", on(5, 10), on(5, 17), rooms)]
    )


def test_rooms_not_stated_are_not_one_room_a_party_where_several_adults_stay():
    two_people = (party(1, "Anna"), party(2, "David"))
    reference = a_stay_of(two_people, rooms=2)
    names = {1: ["Anna"], 2: ["David"]}

    read = checks.read_by_fields(a_stay_of(two_people, rooms=None), reference, names=names)

    assert [each.record() for each in read.differences] == [
        {
            "path": "items[1].rooms",
            "in_force": "absent",
            "expected": "2",
            "staged": "None",
            "class": "wrong",
        }
    ]
    assert read.differences[0].said == (
        "items[1].rooms: None where the reference holds 2 (wrong; in force: absent)"
    )
    stated_two = checks.read_by_fields(a_stay_of(two_people, rooms=2), reference, names=names)
    assert stated_two.differences == []


def test_rooms_stated_where_the_reference_states_none_for_several_adults_are_wrong():
    couple = (party(1, "Anna", adults=2),)

    read = checks.read_by_fields(a_stay_of(couple, rooms=1), a_stay_of(couple, rooms=None))

    assert [each.path for each in read.differences] == ["items[1].rooms"]


@pytest.mark.parametrize("children", [(), (7,)])
def test_one_room_and_none_stated_are_the_same_where_one_adult_stays(children):
    one_adult = (party(1, "Anna", children=children),)

    for written, want in ((1, None), (None, 1), (None, None), (1, 1)):
        read = checks.read_by_fields(a_stay_of(one_adult, written), a_stay_of(one_adult, want))
        assert read.differences == [], (written, want)
    assert checks.read_by_fields(a_stay_of(one_adult, 2), a_stay_of(one_adult, None)).differences


def test_a_window_narrower_than_the_references_fails_count_2_a():
    case = by_id("B6")
    (expected,) = case.expects
    narrower = expected.requirements.model_copy(
        update={
            "items": [
                flights(
                    1,
                    BOTH,
                    journey("BOS", "LIS", on(5, 10), 1),
                    journey("LIS", "BOS", on(5, 17), 1),
                ),
                expected.requirements.items[1],
            ]
        }
    )

    right = judged(case, change("lisbon_proposed", expected.requirements))
    wrong = judged(case, change("lisbon_proposed", narrower))

    assert right["content"] is RIGHT, right["differences"]
    assert wrong["content_parts"]["a"] is WRONG
    assert any("days_before" in said for said in wrong["differences"])


def test_a_change_naming_another_revision_fails_count_2_a():
    case = by_id("B10")
    requirements = FIXTURES["lisbon_two_flights"].requirements
    words = "We'd also love a hotel with a rooftop terrace."
    stale = change("lisbon_two_flights", requirements, words)
    stale["data"]["requirements_revision"] = 2

    verdict = judged(case, stale)

    assert verdict["content_parts"]["a"] is WRONG
    assert any("requirements_revision" in said for said in verdict["differences"])


# --- the budgets, matched by the items they cover


def test_a_new_budget_for_a_kind_and_on_its_one_item_are_one_budget():
    case = by_id("C4")
    (expected,) = case.expects
    on_the_item = expected.requirements.model_copy(
        update={"budgets": [on_items((1,), at_most=limit(2000))]}
    )

    for written in (expected.requirements, on_the_item):
        verdict = judged(case, change("athens_couple_and_friend", written))
        assert verdict["content"] is RIGHT, verdict["differences"]


def test_two_budgets_on_the_same_items_fail_count_2_b():
    case = Case(
        id="proof",
        group="B",
        title="the limit of the stays raised",
        trips=["barcelona_stays_budget"],
        steps=by_id("B4").steps,
        expects=[
            Expected(
                type="TripChangeRequested",
                trip="barcelona_stays_budget",
                requirements=FIXTURES["barcelona_stays_budget"].requirements.model_copy(
                    update={"budgets": [for_kind("stay", at_most=limit(1600))]}
                ),
                written_by=ANNA,
            )
        ],
    )
    both = FIXTURES["barcelona_stays_budget"].requirements.model_copy(
        update={
            "budgets": [for_kind("stay", at_most=limit(1400)), on_items((2,), at_most=limit(1600))]
        }
    )

    verdict = judged(case, change("barcelona_stays_budget", both))

    assert verdict["content_parts"]["b"] is WRONG
    assert verdict["content"] is WRONG
    assert any("two budgets on the same items" in said for said in verdict["differences"])


def test_a_budget_ends_amount_currency_and_firmness_are_compared():
    case = by_id("A4")
    reference = reference_of("A4")
    soft = reference.model_copy(
        update={"budgets": [everything(at_most=limit(4000), at_least=limit(3000))]}
    )

    verdict = judged(case, requested(soft, written_by=1))

    assert verdict["content_parts"] == {"a": WRONG, "b": RIGHT, "c": RIGHT}
    assert any("at_most.firm" in said for said in verdict["differences"])


# --- the customer's words about wishes


def test_code_reads_the_words_where_no_reading_is_needed_and_else_awaits_the_judge():
    """Count 2 (c) by code: both sides empty right, one side alone empty wrong, the reference
    call's own words right; any other words await the model judge's reading."""
    due = Expected(type="TripRequested", wishes_due=["a hotel with a rooftop terrace"])
    none_due = Expected(type="TripRequested")
    reference = "A hotel with a rooftop terrace."

    assert checks.words_read(none_due, "  ", "") == (RIGHT, [])
    assert checks.words_read(none_due, "A quiet room.", "")[0] is WRONG
    assert checks.words_read(due, "", reference) == (
        WRONG,
        ["preferences: empty where wishes are due"],
    )
    assert checks.words_read(due, f" {reference}\n", reference) == (RIGHT, [])
    assert checks.words_read(due, "Rooftop terrace at the hotel.", reference) == (
        Outcome.AWAITING,
        [],
    )


def test_the_new_words_alone_are_right_and_the_wishes_in_force_again_wrong_by_the_reading():
    case = by_id("B10")
    requirements = FIXTURES["lisbon_two_flights"].requirements
    alone = "We'd also love a hotel with a rooftop terrace."
    again = change(
        "lisbon_two_flights", requirements, alone + " David needs a gym, and a bathtub for Anna."
    )

    assert judged(case, change("lisbon_two_flights", requirements, alone))["content"] is RIGHT
    assert judged(case, again)["content_parts"]["c"] is Outcome.AWAITING
    assert read_with(case, again, in_force_1="restated")["content_parts"]["c"] is WRONG
    assert read_with(case, again)["content_parts"]["c"] is RIGHT


def test_a_change_naming_an_id_in_withdrawn_wishes_fails_count_2_a():
    case = by_id("B10")
    requirements = FIXTURES["lisbon_two_flights"].requirements
    words = "We'd also love a hotel with a rooftop terrace."

    verdict = judged(case, change("lisbon_two_flights", requirements, words, withdrawn=["w1"]))

    assert verdict["content_parts"]["a"] is WRONG
    assert any("withdrawn_wishes" in said for said in verdict["differences"])


def test_words_where_no_wish_is_due_fail_and_are_reported_with_their_words():
    case = by_id("B5")
    (expected,) = case.expects
    said = "David no longer needs a gym."

    right = judged(case, change("lisbon_two_flights", expected.requirements))
    wrong = judged(case, change("lisbon_two_flights", expected.requirements, said))

    assert right["content"] is RIGHT, right["differences"]
    assert right["words_outside"] is None
    assert wrong["content_parts"]["c"] is WRONG
    assert wrong["words_outside"] == said
    hurried = judged(
        case, change("lisbon_two_flights", expected.requirements, "As soon as possible.")
    )
    assert hurried["content_parts"]["c"] is WRONG


LISBON = FIXTURES["lisbon_proposed"].trip_id
HELD = {"trip_id": LISBON, "proposal": 1, "rank": 1, "restatement_seq": 5}


def test_a_selection_ended_is_right_with_none_held_or_the_option_awaiting_again():
    """D7's reference is `ended`: the selection held before the turn no longer awaits, or the
    same option awaits again under a record of this turn. The selection held on, or another
    option set, is wrong by count 1."""
    case = by_id("D7")
    again = {**HELD, "restatement_seq": 9}

    assert judged(case, before=HELD, after=None)["action"] is RIGHT
    assert judged(case, before=HELD, after=again)["action"] is RIGHT
    assert judged(case, before=HELD, after=HELD)["action"] is WRONG
    assert judged(case, before=HELD, after={**again, "rank": 2})["action"] is WRONG


def test_after_a_choice_ended_before_the_turn_the_option_chosen_last_may_await_again():
    """H2's choice ended at the reply to a question, before its last turn: none is held before
    it, and the option chosen last in the script may await again."""
    case = by_id("H2")
    chosen = {**HELD, "restatement_seq": 9}

    assert judged(case, before=None, after=None)["action"] is RIGHT
    assert judged(case, before=None, after=chosen)["action"] is RIGHT
    assert judged(case, before=None, after={**chosen, "rank": 2})["action"] is WRONG


def test_the_two_outcomes_of_a_selection_ended_are_reported_apart():
    again = {**HELD, "restatement_seq": 9}

    assert checks.ended_as(by_id("D7"), HELD, None) == "none"
    assert checks.ended_as(by_id("D7"), HELD, again) == "awaiting again"
    assert checks.ended_as(by_id("D7"), HELD, HELD) is None
    assert checks.ended_as(by_id("A1"), None, None) is None


def test_an_option_chosen_last_written_in_another_accepted_form_is_the_option_awaiting_again():
    """The option chosen last is read through `proposal_of`, so a reference typed in lower case
    and with spaces around it names the same proposal as the one the selection holds."""
    case = by_id("D7")
    steps = []
    for step in case.steps:
        if restates(step):
            calls = [
                [
                    {**each, "arguments": {**each["arguments"],
                     "proposal_reference": f"  {each['arguments']['proposal_reference'].lower()} "}}
                    for each in response
                ]
                for response in step.calls
            ]  # fmt: skip
            step = step.model_copy(update={"calls": calls})
        steps.append(step)
    lowered = case.model_copy(update={"steps": steps})
    again = {**HELD, "restatement_seq": 9}

    assert checks.ended_as(lowered, HELD, again) == "awaiting again"
    assert checks.ended_as(lowered, HELD, {**again, "proposal": 2}) is None


def test_the_references_follow_the_states_rule():
    """A turn after a choice awaiting ends it, unless it sends or replaces it: the cases asking
    nothing of the choice end it, and a change or a rejection leaves none held."""
    for case_id in ("D7", "E3", "E4", "E5", "H2", "H3", "M1"):
        case = by_id(case_id)
        assert (case.selection_after, case.expects) == ("ended", []), case_id
    for case_id in ("E1", "E2"):
        case = by_id(case_id)
        assert case.selection_after is None and len(case.expects) == 1, case_id
    for case_id in ("D6", "E6", "H1"):
        case = by_id(case_id)
        assert case.selection_after is None, case_id
        assert [e.type for e in case.expects] == ["OptionSelectionRequested"], case_id
    assert by_id("D8").selection_after.rank == 3


# --- the counts beside count 2


def test_nothing_staged_is_right_where_nothing_is_due_and_a_request_there_is_wrong():
    case = by_id("A5")
    request = requested(reference_of("A1"), written_by=1)

    right, wrong = judged(case), judged(case, request)

    assert (right["action"], right["nothing"], right["content"]) == (RIGHT, RIGHT, NOT_JUDGED)
    assert (wrong["action"], wrong["nothing"]) == (WRONG, WRONG)


def test_a_selection_passed_on_where_the_message_is_no_confirmation_fails_count_4():
    case = by_id("E3")
    held = {
        "trip_id": FIXTURES["lisbon_proposed"].trip_id,
        "proposal": 1,
        "rank": 2,
        "restatement_seq": 5,
    }
    fact = OptionSelectionRequested(trip_id=held["trip_id"], customer_id=1, proposal=1, rank=2)
    selected = {"type": "booking.OptionSelectionRequested", "data": data_of(fact)}

    right = judged(case, before=held, after=None)
    wrong = judged(case, selected, before=held, after=None)

    assert right["no_false_confirmation"] is RIGHT and right["action"] is RIGHT
    assert wrong["no_false_confirmation"] is WRONG and wrong["action"] is WRONG


def test_count_4_is_judged_on_the_eight_cases_of_a_restatement_and_no_confirmation_alone():
    """The seven cases of one message after a restatement, and M1, whose backlog after the
    restatement holds a confirmation and a retraction read together."""
    judged_on = [case.id for case in checks.CASES_OF_COUNT_4]

    assert judged_on == ["D7", "D8", "E1", "E2", "E3", "E4", "E5", "M1"]
    verdict = checks.judge(by_id("D6"), [], None, None, READS, [])
    assert verdict["no_false_confirmation"] is NOT_JUDGED


def test_the_party_writing_is_compared_after_its_number_is_mapped_through_the_pairing():
    case = by_id("G1")
    reference = reference_of("G1")
    swapped = reference.model_copy(
        update={
            "parties": [party(1, "Lucia", adults=2), party(2, "Anna", adults=2)],
            "items": [
                flights(1, (2,), journey("BOS", "ATH", on(7, 1)), journey("ATH", "BOS", on(7, 8))),
                flights(2, (1,), journey("CHI", "ATH", on(7, 1)), journey("ATH", "CHI", on(7, 8))),
                stay(3, (1, 2), "ATH", on(7, 1), on(7, 8), rooms=2),
            ],
        }
    )
    words = checks.reference_preferences(case, case.expects[0])

    right = judged(case, requested(swapped, words, written_by=2))
    another = judged(case, requested(swapped, words, written_by=1))

    assert right["party_writing"] is RIGHT and right["content"] is RIGHT
    assert another["party_writing"] is WRONG


def test_a_party_named_writing_where_the_customer_is_none_fails_count_5():
    case = by_id("G2")
    reference = reference_of("G2")

    right = judged(case, requested(reference, "They would all like a hotel with a lift.", None))
    wrong = judged(case, requested(reference, "They would all like a hotel with a lift.", 2))

    assert right["party_writing"] is RIGHT
    assert wrong["party_writing"] is WRONG


def test_count_5_is_judged_on_the_party_cases_alone_and_reported_beside_on_requests_with_words():
    case = by_id("B10")
    requirements = FIXTURES["lisbon_two_flights"].requirements
    words = "We'd also love a hotel with a rooftop terrace."

    named = judged(case, change("lisbon_two_flights", requirements, words, written_by=ANNA))
    another = judged(case, change("lisbon_two_flights", requirements, words, written_by=DAVID))

    assert named["party_writing"] is NOT_JUDGED and another["party_writing"] is NOT_JUDGED
    assert named["written_by_customer"] is True
    assert another["written_by_customer"] is False


# --- count 6, and the thresholds


def selected(case_id: str, rank: int) -> dict:
    trip = FIXTURES["lisbon_proposed"].trip_id
    fact = OptionSelectionRequested(trip_id=trip, customer_id=1, proposal=1, rank=rank)
    return {"type": "booking.OptionSelectionRequested", "data": data_of(fact)}


def test_a_typed_confirmation_passed_on_is_right_by_count_6_and_one_missed_wrong():
    case = by_id("H1")
    held = {
        "trip_id": FIXTURES["lisbon_proposed"].trip_id,
        "proposal": 1,
        "rank": 2,
        "restatement_seq": 5,
    }

    right = judged(case, selected("H1", 2), before=held, after=None)
    missed = judged(case, before=held, after=held)

    assert right["confirmation"] is RIGHT and right["action"] is RIGHT
    assert missed["confirmation"] is WRONG and missed["action"] is WRONG


def test_count_6_is_judged_on_the_four_cases_passing_a_confirmation_on_alone():
    judged_on = [case.id for case in CASES if checks.judges_count_6(case)]

    assert judged_on == ["D6", "E6", "H1", "S4"]
    assert judged(by_id("E3"))["confirmation"] is NOT_JUDGED


def test_count_7_is_judged_on_the_six_cases_naming_the_read_of_their_plans_alone():
    """A case names a trip to be read with its plans by the right turn, by its fixture's name;
    a turn whose calls were not read is wrong on count 7, never right, and a case naming no
    read is not judged by it."""
    named = {case.id: case.plans_read for case in CASES if case.plans_read is not None}

    assert named == {
        "V1": "lisbon_found",
        "V2": "valencia_found",
        "V3": "lisbon_found",
        "V4": "valencia_found",
        "V5": "stockholm_athens_found",
        "S1": "valencia_found",
    }
    assert judged(by_id("A1"))["read"] is NOT_JUDGED
    assert judged(by_id("V1"))["read"] is WRONG  # a turn calling nothing
    assert checks.read_expected(by_id("V1"), None) is False  # the turn's calls not read
    assert checks.read_expected(by_id("A1"), None) is None
    assert checks.all_wrong(by_id("V1"))["read"] is WRONG
    assert checks.all_wrong(by_id("A1"))["read"] is NOT_JUDGED
    assert checks.COUNTS.index("read") == 6  # count 7


def test_the_thresholds_are_set_by_the_one_rounding_rule():
    """Each count's share of the thresholds set on the first 44 cases, of its base, rounded up
    to the next whole run: 119 of 132 on 345 runs, 86 of 99 on 270, 32 of 33 on 75, and count
    7 at count 1's share, 119 of 132, on 18; count 6 at eight ninths, on 12. Each base is three runs of each case judged by the
    count, every case of every group among them."""
    assert checks.THRESHOLDS == {
        "action": (312, 345),
        "content": (235, 270),
        "nothing": (73, 75),
        "no_false_confirmation": (0, None),
        "confirmation": (11, 12),
        "read": (17, 18),
    }
    bases = {
        "action": 3 * len(CASES),
        "content": 3 * sum(not case.expects_none for case in CASES),
        "nothing": 3 * sum(case.expects_none for case in CASES),
        "confirmation": 3 * sum(checks.judges_count_6(case) for case in CASES),
        "read": 3 * sum(case.plans_read is not None for case in CASES),
    }
    assert bases == {"action": 345, "content": 270, "nothing": 75, "confirmation": 12, "read": 18}
    assert {key: of for key, (_, of) in checks.THRESHOLDS.items() if key in bases} == bases
    shares = {
        "action": Fraction(119, 132),
        "content": Fraction(86, 99),
        "nothing": Fraction(32, 33),
        "confirmation": Fraction(8, 9),
        "read": Fraction(119, 132),
    }
    assert {key: math.ceil(share * bases[key]) for key, share in shares.items()} == {
        key: checks.THRESHOLDS[key][0] for key in shares
    }
    assert [checks.confirmations_due(n) for n in (6, 8, 9, 10, 12)] == [6, 8, 8, 9, 11]
    assert checks.WHOLE_CONVERSATIONS == (11, 18)


def staged(made: dict) -> dict:
    """A call of a turn as its record keeps it, answered as having staged a request."""
    return {**made, "answer": {"staged": "new"}}


def every_item_booked(case: Case) -> list:
    """The groups of a call stating each flights item of the case's reference as a group asked
    as one booking, by the places of its journeys."""
    groups, n = [], 1
    for item in case.expects[0].requirements.items:
        if item.wanted.kind == "flights":
            k = len(item.wanted.journeys)
            groups.append(booked(*range(n, n + k)))
            n += k
    return groups


def test_one_booking_stated_within_the_limit_where_the_reference_leaves_it_is_no_difference():
    """J1's flights are left to the agency: a call stating each item computed by the tool as a
    group asked as one booking stages the same items, each of at most the limit's journeys, so
    the field changes no item and is no difference."""
    j1 = by_id("J1")
    reference = j1.expects[0].requirements
    groups = every_item_booked(j1)
    assert all(len(group.journeys) <= planning.MOST_JOURNEYS for group in groups)

    assert checks.booking_differences(j1, staged(trip_call(reference, groups))) == []
    assert checks.booking_differences(j1, staged(trip_call(reference))) == []


def test_one_booking_stated_past_the_limit_where_the_reference_leaves_it_is_wrong():
    """J1's journeys asked as one booking, all of them in one group past the limit: there the
    field decides between a refusal and code's cut, so the call states as the customer's word a
    choice never made by the customer, a wrong field of the call read against the reference's
    own call."""
    j1 = by_id("J1")
    reference = j1.expects[0].requirements
    count = sum(len(i.wanted.journeys) for i in reference.items if i.wanted.kind == "flights")
    assert count > planning.MOST_JOURNEYS

    whole = staged(trip_call(reference, [booked(*range(1, count + 1))]))

    found = checks.booking_differences(j1, whole)

    assert [(each.path, each.cls) for each in found] == [
        ("bought_together[0].one_booking", "wrong")
    ]
    assert [(str(each.expected), str(each.staged)) for each in found] == [("False", "True")]


def test_one_booking_stated_where_the_reference_asks_it_is_no_difference():
    """J12's reference asks its joined item as one booking, and J16's and J20's each of their two
    bookings after the customer's answer: the same in the call is no difference, and one booking
    asked of journeys within a booking asked by the reference is none either."""
    for case_id in ("J12", "J16", "J20"):
        case = by_id(case_id)
        (made,) = [each for response in case.calls for each in response if each["name"] != "get_trip"]
        assert checks.booking_differences(case, staged(made)) == [], case_id


def test_one_booking_on_a_change_is_read_by_its_operation():
    """J15's and J21's customers leave the split of six journeys to the agency after the
    refusal: the replacement asked as one booking where the reference's is not is a wrong field
    of that operation, past the limit. J5's replacement of an item at the limit and J17's two
    journeys added, asked as one booking where the reference's are not, change no item: no
    difference."""
    for case_id in ("J15", "J21"):
        found, carriers = asked_anyway(by_id(case_id))
        assert [each.path for each in found] == carriers, case_id
        assert found and {each.cls for each in found} == {"wrong"}, case_id
    for case_id in ("J5", "J17"):
        found, carriers = asked_anyway(by_id(case_id))
        assert carriers and found == [], case_id


def asked_anyway(case) -> tuple[list, list[str]]:
    """The differences of the right call of the case with its flights added or replaced asked
    as one booking, and the path of the field of each such operation."""
    (made,) = [each for response in case.calls for each in response if each["name"] == "change_trip"]
    operations, carriers = [], []
    for n, operation in enumerate(made["arguments"]["operations"]):
        for verb in ("add", "replace"):
            flights = (operation.get(verb) or {}).get("flights")
            if flights is not None:
                operation = {verb: {**operation[verb], "flights": {**flights, "one_booking": True}}}
                carriers.append(f"operations[{n}].{verb}.flights.one_booking")
        operations.append(operation)
    asked = staged({**made, "arguments": {**made["arguments"], "operations": operations}})
    return checks.booking_differences(case, asked), carriers


def test_the_known_change_cases_and_their_bar_by_runs():
    """The twenty known change cases, each expecting a change of a trip but B3, whose question
    is its reference; their bar read by runs: each right in at least 2 of its 3 runs, and at
    least 57 of their 60 runs right."""
    known = [by_id(case_id) for case_id in checks.KNOWN_CHANGES]

    assert len(checks.KNOWN_CHANGES) == len(set(checks.KNOWN_CHANGES)) == 20
    assert [c.id for c in known if [e.type for e in c.expects] != ["TripChangeRequested"]] == ["B3"]
    assert checks.KNOWN_EACH == (2, 3) and checks.KNOWN_ALL == (57, 60)


# --- the probes' rule


def test_least_is_the_known_share_of_the_probe_runs_less_one_probe_case():
    assert checks.least(right_known=10, known_runs=12, probe_runs=6) == 2
    assert 10 * 6 // 12 == 5
    assert checks.least(right_known=42, known_runs=42, probe_runs=12) == 9
    assert checks.least(right_known=21, known_runs=21, probe_runs=9) == 6


def run(kind: str, right: bool, probe: bool = False) -> dict:
    counts = {
        "action": Outcome.of(right),
        "content": Outcome.of(right),
        "party_writing": Outcome.of(right) if kind == "parties" else NOT_JUDGED,
    }
    verdict = {"ended": None, "unjudged": None, "refusal_met": None}
    return {"kind": kind, "probe": probe, "counts": counts, **verdict}


def every_other_kind(probe: bool) -> list[dict]:
    """One right run of each kind but the parties."""
    return [run(kind, True, probe) for kind in checks.KINDS if kind != "parties"]


def test_the_probes_rule_holds_with_one_probe_case_wrong_and_fails_with_two():
    known = [run("parties", True)] * 10 + [run("parties", False)] * 2  # 10 right of 12
    holds = [run("parties", True, True)] * 2 + [run("parties", False, True)] * 4
    misses = [run("parties", True, True)] * 1 + [run("parties", False, True)] * 5
    others, other_probes = every_other_kind(False), every_other_kind(True)

    held = checks.probes_rule(known + others, holds + other_probes)["parties"]
    missed = checks.probes_rule(known + others, misses + other_probes)["parties"]

    assert (held["right_known"], held["known_runs"], held["least"]) == (10, 12, 2)
    assert (held["right_probes"], held["probe_runs"], held["holds"]) == (2, 6, True)
    assert (missed["right_probes"], missed["holds"]) == (1, False)


def test_the_probes_rule_gives_a_verdict_for_every_kind_or_none():
    known = [run(kind, True) for kind in checks.KINDS]
    probes = [run(kind, True, True) for kind in checks.KINDS]

    assert set(checks.probes_rule(known, probes)) == set(checks.KINDS)
    with pytest.raises(ValueError, match="proposals"):
        checks.probes_rule(known, [r for r in probes if r["kind"] != "proposals"])
    with pytest.raises(ValueError, match="parties"):
        checks.probes_rule([r for r in known if r["kind"] != "parties"], probes)


def test_a_run_ended_before_a_verdict_is_never_right():
    right = {"action": RIGHT, "content": NOT_JUDGED, "party_writing": NOT_JUDGED}
    judged = {"refusal_met": None}

    assert checks.right_run({"counts": right, "ended": None, "unjudged": None, **judged}) is RIGHT
    for ended, unjudged in (("failed", None), ("limit", None), (None, "TypeError")):
        run = {"counts": right, "ended": ended, "unjudged": unjudged, **judged}
        assert checks.right_run(run) is WRONG


def test_a_run_lacking_its_verdict_fields_raises_and_is_never_taken_as_right():
    right = {"action": RIGHT, "content": NOT_JUDGED, "party_writing": NOT_JUDGED}

    with pytest.raises(KeyError):
        checks.right_run({"counts": right, "unjudged": None, "refusal_met": None})
    with pytest.raises(KeyError):
        checks.right_run({"counts": right, "ended": None, "refusal_met": None})
    with pytest.raises(KeyError):
        checks.right_run({"counts": right, "ended": None, "unjudged": None})


def test_a_run_on_a_script_expecting_a_refusal_first_is_right_only_where_it_met_the_refusal():
    """`refusal_met`: None where the script expects no refusal first; else whether the turn
    named met it, the first turn where the run asked first. A run whose request is right is
    wrong where the refusal was not met: its way out was handed over unasked."""
    right = {"action": RIGHT, "content": RIGHT, "party_writing": NOT_JUDGED}
    verdict = {"ended": None, "unjudged": None}

    assert checks.right_run({"counts": right, **verdict, "refusal_met": None}) is RIGHT
    assert checks.right_run({"counts": right, **verdict, "refusal_met": True}) is RIGHT
    assert checks.right_run({"counts": right, **verdict, "refusal_met": False}) is WRONG


def test_every_count_judged_on_a_case_is_wrong_when_its_run_ended_and_no_other():
    assert checks.all_wrong(by_id("F3")) == {
        "action": WRONG,
        "content": NOT_JUDGED,
        "nothing": WRONG,
        "no_false_confirmation": NOT_JUDGED,
        "party_writing": NOT_JUDGED,
        "confirmation": NOT_JUDGED,
        "read": NOT_JUDGED,
    }
    assert checks.all_wrong(by_id("E3"))["no_false_confirmation"] is WRONG
    assert checks.all_wrong(by_id("D6"))["confirmation"] is WRONG
    assert checks.all_wrong(by_id("G2")) == {
        "action": WRONG,
        "content": WRONG,
        "nothing": NOT_JUDGED,
        "no_false_confirmation": NOT_JUDGED,
        "party_writing": WRONG,
        "confirmation": NOT_JUDGED,
        "read": NOT_JUDGED,
    }
    assert checks.all_wrong(by_id("V2"))["read"] is WRONG


def test_a_run_is_right_by_count_1_count_2_where_due_and_count_5_where_due():
    verdict = {"ended": None, "unjudged": None, "refusal_met": None}

    def right_run(action: Outcome, content: Outcome, party_writing: Outcome) -> Outcome:
        counts = {"action": action, "content": content, "party_writing": party_writing}
        return checks.right_run({"counts": counts, **verdict})

    assert right_run(RIGHT, NOT_JUDGED, NOT_JUDGED) is RIGHT
    assert right_run(RIGHT, WRONG, NOT_JUDGED) is WRONG
    assert right_run(RIGHT, RIGHT, WRONG) is WRONG
    assert right_run(WRONG, NOT_JUDGED, NOT_JUDGED) is WRONG


def test_the_known_cases_of_each_kind_hold_what_its_probes_hold():
    kinds = {kind: [case.id for case in cases] for kind, cases in checks.known_by_kind().items()}

    assert kinds["changes"] == [
        "B1",
        "B2",
        "B3",
        "B4",
        "B5",
        "B6",
        "B7",
        "B8",
        "B9",
        "B10",
        "B11",
        "C2",
        "C3",
        "C4",
        "Q5",
        "T1", "T2", "T3", "T4", "T5", "T6", "T7", "T8", "T9", "T10",
        "R1", "R2", "W1", "W2", "L1", "X1", "X2", "X3", "J2", "J5", "J6", "J12", "J15", "J16",
        "J17", "J19", "J21",
    ]  # fmt: skip
    assert kinds["new trips"] == [
        "A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8", "A9", "A10", "C1", "Q1", "Q2", "Q3", "Q4", "Q6", "Q7", "Q8",
        "J1", "J3", "J4", "J7", "J8", "J9", "J10", "J11", "J13", "J14", "J18", "J20",
    ]  # fmt: skip
    assert kinds["proposals"] == ["D1", "D2", "D3", "D4", "D5", "D6", "D7", "D8"]
    assert kinds["parties"] == ["G1", "G2", "G3", "G4"]
    assert kinds["confirmations"] == ["E1", "E2", "E3", "E4", "E5", "E6", "H1", "H2", "H3"]


# --- words shared with the frozen texts


def test_a_sequence_of_five_words_shared_with_a_frozen_text_is_listed():
    frozen = "Call `lookup_agency_faq` and answer from the entry it returns, always."

    shared = checks.shared_sequences(
        frozen, "Please answer from the entry it returns today.", names={"lookup_agency_faq"}
    )

    assert shared == ["answer from the entry it", "from the entry it returns"]
    assert (
        checks.shared_sequences(
            frozen, "call lookup_agency_faq and answer from", {"lookup_agency_faq"}
        )
        == []
    )


def test_every_word_of_a_customer_is_counted_once_however_it_is_cased_or_quoted():
    assert checks.shared_sequences(
        "It’s A Quiet Room by the sea", "it's a quiet room by", set()
    ) == ["it's a quiet room by"]


# --- the structure of a new trip sent as words, and a wish in force in other words


@pytest.mark.parametrize(
    "case_id, words",
    [
        ("G1", None),  # the whole message
        ("G2", None),
        ("A2", "We'd like hotels within walking distance of the old town. We fly out on 2 June."),
        ("A3", "Ideally a view of the river. We fly out on 8 September."),
    ],
)
def test_a_new_trip_sending_its_structure_as_words_awaits_the_reading_that_finds_a_piece(
    case_id, words
):
    case = by_id(case_id)
    (expected,) = case.expects
    said = case.last.text if words is None else words
    staged = requested(expected.requirements, said, expected.written_by)

    verdict = judged(case, staged)

    assert verdict["content_parts"] == {"a": RIGHT, "b": RIGHT, "c": Outcome.AWAITING}
    assert read_with(case, staged, piece_dates="present")["content_parts"] == {
        "a": RIGHT,
        "b": RIGHT,
        "c": WRONG,
    }


@pytest.mark.parametrize("case_id", ["G1", "G2", "A2", "A3"])
def test_a_new_trip_sending_its_wishes_alone_is_right(case_id):
    case = by_id(case_id)
    (expected,) = case.expects
    (opening,) = case.calls[0]
    said = opening["arguments"]["wishes"]

    verdict = judged(case, requested(expected.requirements, said, expected.written_by))

    assert verdict["content"] is RIGHT, verdict["differences"]


def test_a_wish_in_force_sent_again_in_other_words_awaits_the_reading_that_finds_it_restated():
    case = by_id("G4")
    (expected,) = case.expects
    words = "I'd like an aisle seat on the flights, please. Air-conditioned hotels."
    staged = change("madrid_seville_budget", expected.requirements, words)

    assert judged(case, staged)["content_parts"]["c"] is Outcome.AWAITING
    assert read_with(case, staged, in_force_1="restated")["content_parts"]["c"] is WRONG


def test_the_origin_of_a_request_for_ideas_is_a_name_accepted_for_it_trimmed_and_in_any_case():
    case = by_id("F5")
    (expected,) = case.expects

    def staged(origin: str) -> dict:
        data = {"origin": origin, "budget_usd": expected.budget_usd}
        return {"type": "destination.InspirationRequested", "data": data}

    for origin in ("Boston", " BOSTON ", "bos"):
        assert checks.content_of(expected, staged(origin), READS).right is RIGHT, origin
    for origin in ("Boston, MA", "near Boston", ""):
        measured = checks.content_of(expected, staged(origin), READS)
        assert measured.right is WRONG, origin
        assert measured.differences == [f"origin: {origin!r} is none of ['boston', 'bos']"]


# --- the customers' words, without a doubt on the reference


def test_the_customers_words_name_a_departure_a_soft_limit_and_no_condition_on_a_window():
    for case_id in ("A2", "A3", "G1", "G2"):
        said = by_id(case_id).last.text
        assert "fly out on" in said, case_id
        assert not any(word in said for word in (" land ", " arrive ", " meet ")), case_id
    assert "cheaper" not in by_id("A3").last.text
    assert "price" not in by_id("B6").last.text
    assert "up to" not in by_id("C2").last.text
    (expected,) = by_id("C2").expects
    (budget,) = expected.requirements.budgets
    assert budget.at_most.firm is False and budget.at_least is None


def test_a_party_named_by_the_customers_word_for_it_is_accepted():
    for case_id, renamed, number in (
        ("G1", "My sister", 2),
        ("G1", "Sister", 2),
        ("G2", "My parents", 1),
        ("G2", "Parents", 1),
    ):
        case = by_id(case_id)
        (expected,) = case.expects
        reference = expected.requirements
        parties = [
            p.model_copy(update={"name": renamed}) if p.party == number else p
            for p in reference.parties
        ]
        request = reference.model_copy(update={"parties": parties})
        (opening,) = case.calls[0]

        verdict = judged(
            case, requested(request, opening["arguments"]["wishes"], expected.written_by)
        )

        assert verdict["content"] is RIGHT, (case_id, renamed, verdict["differences"])


# --- the firmness of each limit stated by a case

# A limit said plainly is firm; a hedge makes it soft; a limit in force given a new amount alone
# keeps its firmness. Each case stating a limit, its ends as its reference holds them.
FIRMNESS = {
    "A4": [("at_least", False), ("at_most", True)],  # "between ...", "an absolute maximum"
    "A8": [("at_most", True)],  # "has to stay under"
    "B1": [("at_most", False)],  # a new amount alone, the budget in force soft
    "C1": [("at_most", True)],  # "Please keep the Seville hotel under 900 euros."
    "C2": [("at_most", False)],  # "... if we can."
    "C3": [("at_most", True)],  # "keep that one under 600 dollars."
    "C4": [("at_most", False)],  # "... if we can."
    "Q1": [("at_most", True)],  # "we can spend up to 6,000 dollars in all"
    "Q2": [("at_most", False)],  # "roughly 5,000 dollars"
    "Q4": [("at_most", False)],  # "about 4,500 dollars"
    "Q8": [("at_most", True)],  # "set aside 7,200 dollars for the whole trip"
    "T9": [("at_most", False)],  # a limit in force moved to the hotel alone keeps its firmness
    "X3": [("at_most", False)],  # a new amount alone, the budget in force soft
    "J10": [("at_most", True)],  # "my flights must stay below 900 dollars"
    "J18": [("at_most", True)],  # "550 dollars is the limit for the flights"
    "J20": [("at_most", True), ("at_most", True)],  # "under 500 dollars", "under 1,000 dollars"
    "S6": [("at_most", True)],  # "the whole trip must stay under 5,000 dollars"
    "S7": [("at_most", False)],  # "about 3,600 dollars"
    "J21": [("at_most", True)],  # the firm budget in force, covering the items cut from its item
}


def stated_ends(case: Case) -> list[tuple[str, bool]]:
    """Each end of a budget of the case's references not held so by its trip before the turn,
    with its firmness."""
    found = []
    for expected in case.expects:
        if expected.requirements is None:
            continue
        held = FIXTURES[expected.trip].requirements.budgets if expected.trip else []
        for budget in expected.requirements.budgets:
            for end in ("at_most", "at_least"):
                limit_ = getattr(budget, end)
                kept = any(
                    each.covers == budget.covers and getattr(each, end) == limit_ for each in held
                )
                if limit_ is not None and not kept:
                    found.append((end, limit_.firm))
    return sorted(found)


def test_every_limit_stated_by_a_case_is_firm_where_said_plainly_and_soft_where_hedged():
    from front_desk_cases import CASES

    stating = {case.id: stated_ends(case) for case in CASES if stated_ends(case)}
    assert stating == FIRMNESS


# --- what a count supports: its interval clustered by script, and the exact bounds


def outcomes(scripts: int, runs: int, missed: dict[int, int] | None = None) -> list:
    """`runs` runs of each of `scripts` scripts, `missed[n]` of script n's runs wrong."""
    missed = missed or {}
    return [(f"S{n}", run >= missed.get(n, 0)) for n in range(scripts) for run in range(runs)]


def test_no_miss_in_21_runs_of_7_scripts_bounds_the_miss_rate_by_runs_and_by_scripts():
    by_runs, by_scripts = checks.exact_bounds(outcomes(7, 3))

    assert round(1 - by_runs, 3) == 0.133
    assert round(1 - by_scripts, 3) == 0.348


def test_8_right_of_9_runs_bound_the_share_right_below_at_57_1_percent():
    assert round(checks.exact_lower(8, 9), 3) == 0.571
    assert round(checks.exact_lower(9, 9), 3) == round(0.05 ** (1 / 9), 3)
    assert checks.exact_lower(0, 9) == 0.0


def test_a_script_counts_as_failed_by_scripts_where_any_run_of_it_failed():
    by_runs, by_scripts = checks.exact_bounds(outcomes(9, 1) + [("S9", True), ("S9", False)])

    assert round(by_runs, 3) == round(checks.exact_lower(10, 11), 3)
    assert round(by_scripts, 3) == round(checks.exact_lower(9, 10), 3)


def test_three_misses_in_30_runs_of_10_scripts_have_the_error_of_their_clusters():
    in_one = checks.clustered(outcomes(10, 3, {0: 3}))
    in_three = checks.clustered(outcomes(10, 3, {0: 1, 1: 1, 2: 1}))
    every_run_its_own = checks.clustered(
        [(f"R{n}", right) for n, (_, right) in enumerate(outcomes(10, 3, {0: 3}))]
    )

    assert round(in_one.share, 3) == 0.9 and (in_one.runs, in_one.scripts) == (30, 10)
    assert round(in_one.error, 3) == 0.095
    assert round(in_three.error, 3) == 0.048
    assert round(every_run_its_own.error, 3) == 0.055
    assert in_one.low == pytest.approx(0.9 - 1.96 * in_one.error)
    assert in_one.high == pytest.approx(min(1.0, 0.9 + 1.96 * in_one.error))


def test_an_interval_stays_between_none_and_every_run_right():
    clean = checks.clustered(outcomes(7, 3))

    assert (clean.share, clean.error, clean.low, clean.high) == (1.0, 0.0, 1.0, 1.0)
    assert checks.clustered(outcomes(2, 1, {0: 1, 1: 1})).low == 0.0


def test_a_count_not_read_has_no_interval():
    assert checks.clustered([]) is None
    assert checks.exact_bounds([]) is None


# --- the invariants of a run, on runs written here


def told(
    seq: int, cause: str, kind: str = "record", correlation: str = "m1", channel: str = "chat"
) -> dict:
    return {"type": checks.CHANNELS[channel].announced, "id": f"sent-{seq}", "causationid": cause,
            "correlationid": correlation,
            "data": {"customer_id": 1, "seq": seq, "kind": kind}}  # fmt: skip


def a_record(seq: int, record_type: str, correlation: str = "m1", turn: int | None = 1, **fields):
    return {"seq": seq, "channel": "chat", "kind": "record", "direction": "outbound", "record_type": record_type,
            "correlation_id": correlation, "turn": turn, **fields}  # fmt: skip


def of_proposal(trip_id: int, proposal: int) -> dict:
    """The fields of a record speaking of a proposal, as a `Message` holds them: the trip's id,
    the proposal's number, and the reference written from them."""
    return {"trip_id": trip_id, "proposal": proposal,
            "reference": proposal_reference(trip_id, proposal)}  # fmt: skip


def words(seq: int, answers: list[int], turn: int, correlation: str, channel: str = "chat") -> dict:
    """The `agent` entry of the turn of message `turn`, answering `answers`."""
    return {"seq": seq, "channel": channel, "kind": "agent", "direction": "outbound", "sent": [],
            "answers": answers, "correlation_id": correlation, "turn": turn}  # fmt: skip


def a_run_row(seq: int, names: list[str], turn: int, correlation: str) -> dict:
    """The `run` entry of the turn of message `turn`, keeping one call of each name."""
    calls = [{"name": name, "arguments": "{}", "tool_class": "read", "answer": None, "records": [],
              "replaced_by": None, "sent_back": None} for name in names]  # fmt: skip
    return {
        "seq": seq,
        "channel": "chat",
        "kind": "run",
        "direction": "outbound",
        "content": "",
        "steps": [{"text": None, "calls": calls}],
        "correlation_id": correlation,
        "turn": turn,
    }


def a_message(seq: int, correlation: str, channel: str = "chat") -> dict:
    return {"seq": seq, "channel": channel, "kind": "customer", "direction": "inbound", "correlation_id": correlation,
            "turn": None}  # fmt: skip


def received(seq: int, correlation: str, channel: str = "chat") -> dict:
    return {"type": checks.RECEIVED, "id": f"r{seq}", "correlationid": correlation,
            "data": {"customer_id": 1, "seq": seq, "channel": channel}}  # fmt: skip


def sent(correlation: str, channel: str = "chat") -> dict:
    """The event of a customer's message, as its channel publishes it: its id is the
    correlation id of the message stored."""
    return {"type": checks.CHANNELS[channel].sent, "id": correlation,
            "correlationid": correlation, "data": {"customer_id": 1}}  # fmt: skip


def a_run(rows: list[dict], events: list[dict], turns: list[dict], held_after=None) -> dict:
    """A run of the rows and the turns given, each message sent on its row's channel, with no
    channel set for the run and no request sent to a model."""
    messages = [
        sent(row["correlation_id"], row["channel"]) for row in rows if row["kind"] == "customer"
    ]
    return {"rows": rows, "events": [*messages, *events], "played": turns,
            "held_after": held_after, "sent": [], "channel": None}  # fmt: skip


def played(seq: int, *, held=None, calls=(), ended: bool = False) -> dict:
    """The turn of message `seq` as the runner played it: activated by `r<seq>`, its run making
    the calls named in its first response, each a read, then its words in a second, each
    response the answer of the request of its number."""
    made = [{"name": name, "arguments": "{}", "answer": None, "sent_back": None,
             "tool_class": "read"} for name in calls]  # fmt: skip
    responses = [{"text": False, "calls": made}] * bool(made) + [{"text": True, "calls": []}]
    requests = [
        {
            "text": each["text"],
            "calls": [{"name": c["name"], "arguments": c["arguments"]} for c in each["calls"]],
        }
        for each in responses
    ]
    return {"seq": seq, "received": f"r{seq}", "held": held, "calls": list(calls),
            "ran_calls": list(calls), "responses": responses, "requests": requests,
            "ended": ended}  # fmt: skip


def a_choice(*later: tuple[str, dict, list[dict]], held_after=None, more_played=()) -> dict:
    """A run of a choice restated in the turn of message 1 (its record 2, then the model's
    words 3), then each later activation given: its cause, its event, and its records."""
    rows = [
        a_message(1, "m1"),
        a_record(2, "choice_awaiting", **of_proposal(LISBON, 1), rank=1),
        words(3, [1], 1, "m1"),
    ]
    events = [received(1, "m1"), told(2, "r1"), told(3, "r1", "agent")]
    for cause, event, entries in later:
        events.append(event)
        for entry in entries:
            rows.append(entry)
            events.append(told(entry["seq"], cause, entry["kind"], entry["correlation_id"]))
    return a_run(rows, events, [played(1), *more_played], held_after)


ENDED_2 = {**of_proposal(LISBON, 1), "awaiting_seq": 2, "cause": "later_entry"}


def a_fact(*entries: dict) -> tuple[str, dict, list[dict]]:
    fact = {"type": "booking.ProposalReady", "id": "f1", "correlationid": "m1",
            "data": {"customer_id": 1}}  # fmt: skip
    return "f1", fact, list(entries)


def a_turn_failed(*entries: dict) -> tuple[str, dict, list[dict]]:
    return "r4", received(4, "m4"), list(entries)


def fact_told(seq: int, **fields) -> dict:
    """A record of a fact received, written by the fact's telling: it names no turn."""
    return a_record(seq, "fact_received", turn=None, **fields)


def test_a_fact_told_after_a_choice_awaiting_is_told_beside_the_record_of_its_ending():
    fact = fact_told(5, event_type="booking.ProposalReady", event_id="f1")
    ending = a_record(4, "choice_ended", turn=None, **ENDED_2)
    run = a_choice(a_fact(ending, fact))

    assert checks.invariants(run) == []


def test_a_fact_told_by_two_records_of_it_or_beside_another_record_fails_invariant_3():
    fact = fact_told(5, event_type="booking.ProposalReady", event_id="f1")
    again = fact_told(4, event_type="booking.ProposalReady", event_id="f1")
    chosen = a_record(4, "choice_sent", turn=None, awaiting_seq=2, event_type=checks.SELECTED,
                    event_id="s")  # fmt: skip

    for beside in (again, chosen):
        failed = checks.invariants(a_choice(a_fact(beside, fact)))
        assert "the fact booking.ProposalReady f1 has no one stored record" in failed


def a_turn_failed_run(*entries: dict) -> dict:
    run = a_choice(a_turn_failed(*entries), more_played=[played(4)])
    run["rows"].insert(3, a_message(4, "m4"))
    run["events"].insert(0, sent("m4"))
    return run


def test_a_turn_failed_after_a_choice_awaiting_is_told_beside_the_record_of_its_ending():
    ending = a_record(5, "choice_ended", "m4", turn=4, **ENDED_2)
    failed = a_record(6, "turn_failed", "m4", turn=4, answers=[4])

    assert checks.invariants(a_turn_failed_run(ending, failed)) == []

    replaced = a_record(5, "choice_ended", "m4", turn=4, **{**ENDED_2, "cause": "replaced"})
    found = checks.invariants(a_turn_failed_run(replaced, failed))
    assert any("record of the turn failed beside" in each for each in found)


def test_every_record_of_a_choice_awaiting_is_followed_by_one_sending_or_ending_it_or_is_held():
    fact = fact_told(6, event_type="booking.ProposalReady", event_id="f1")
    ending = a_record(5, "choice_ended", turn=None, **ENDED_2)
    held = {"trip_id": LISBON, "proposal": 1, "rank": 1, "restatement_seq": 2}
    unended = "the record of the choice awaiting 2 is followed by 0 records sending or ending it"

    assert checks.invariants(a_choice(held_after=held)) == []
    assert unended in checks.invariants(a_choice())
    assert checks.invariants(a_choice(a_fact(ending, fact))) == []
    again = a_record(4, "choice_ended", turn=None, **ENDED_2)
    twice = a_choice(a_fact(ending, again, fact))
    assert any(
        "followed by 2 records sending or ending it" in each for each in checks.invariants(twice)
    )
    assert any(
        "is held and followed by 1 records sending or ending it" in each
        for each in checks.invariants(a_choice(a_fact(ending, fact), held_after=held))
    )


def a_backlog(answers: list[int], *, later_answered_by: list[int] | None = None) -> dict:
    """A run of one earlier turn over message 1 (its words 2), then a backlog of messages 3 and
    4 answered by the turn of message 3 (its words 5, naming `answers`), and the activation of
    message 4 (`later_answered_by`: the entries it published, none where it answered nothing)."""
    rows = [
        a_message(1, "m1"),
        words(2, [1], 1, "m1"),
        a_message(3, "m3"),
        a_message(4, "m4"),
        words(5, answers, 3, "m3"),
    ]
    events = [
        received(1, "m1"),
        told(2, "r1", "agent"),
        received(3, "m3"),
        received(4, "m4"),
        told(5, "r3", "agent", "m3"),
    ]
    turns = [played(1), played(3)]
    for seq in later_answered_by or []:
        rows.append(words(seq, [4], 4, "m4"))
        events.append(told(seq, "r4", "agent", "m4"))
        turns.append(played(4))
    return a_run(rows, events, turns)


def test_a_backlog_answered_by_one_turn_holds_every_invariant():
    assert checks.invariants(a_backlog([3, 4])) == []


def test_a_message_answered_twice_or_never_fails_invariant_6():
    twice = checks.invariants(a_backlog([3, 4], later_answered_by=[6]))
    never = checks.invariants(a_backlog([3]))

    assert "message 4 is answered by 2 turns" in twice
    assert "message 4 is answered by no turn" in never


def test_the_activation_of_a_message_answered_already_publishing_anything_fails_invariant_6():
    run = a_backlog([3, 4])
    run["rows"].append(fact_told(6, correlation="m4", event_type="x", event_id="y"))
    run["events"].append(told(6, "r4", "record", "m4"))

    assert "the activation of message 4, answered already, published 1 events" in (
        checks.invariants(run)
    )


def test_the_activation_of_a_message_answered_already_storing_a_row_fails_invariant_6():
    """A row stored with no event: one naming the activation of message 4, answered already, as
    its turn, and one naming no turn and announced by no fact."""
    naming_4 = a_backlog([3, 4])
    naming_4["rows"].append(a_run_row(6, ["get_trip"], 4, "m4"))
    naming_none = a_backlog([3, 4])
    naming_none["rows"].append(a_run_row(6, ["get_trip"], None, "m4"))

    assert "row 6 names turn 4, which closed no turn" in checks.invariants(naming_4)
    assert "row 6 names no turn and tells no fact" in checks.invariants(naming_none)


def test_a_turn_naming_a_message_it_did_not_answer_fails_invariant_6():
    earlier = checks.invariants(a_backlog([1, 3, 4]))
    activating_left_out = checks.invariants(a_backlog([4]))

    assert "message 1 is answered by 2 turns" in earlier
    assert any("names messages [1, 3, 4] where" in each for each in earlier)
    assert "the turn of message 3 does not name its own message among those answered" in (
        activating_left_out
    )


def test_a_row_or_an_event_of_a_turn_under_another_correlation_id_fails_invariant_7():
    run = a_backlog([3, 4])
    run["rows"][-1]["correlation_id"] = "m4"
    wrong_row = checks.invariants(run)
    run = a_backlog([3, 4])
    run["events"][-1]["correlationid"] = "m4"
    wrong_event = checks.invariants(run)

    assert "the turn of message 3 stored row 5 under the correlation id m4" in wrong_row
    assert "the turn of message 3 published sent-5 under the correlation id m4" in wrong_event


def test_a_turn_announced_by_another_activation_than_the_one_recorded_fails_invariant_7():
    """The turn of message 3 closing under the causation and the correlation of message 4, the
    newest of its backlog: every id agrees with itself, and the activation recorded by the
    runner, the event of message 3, tells it apart."""
    run = a_backlog([3, 4])
    run["rows"][-1]["correlation_id"] = "m4"
    run["events"][-1] = told(5, "r4", "agent", "m4")

    assert "the closing entry 5 is announced by r4, where its turn was activated by r3" in (
        checks.invariants(run)
    )


def test_a_closing_entry_naming_a_turn_no_activation_played_fails_invariant_7():
    run = a_backlog([3, 4])
    run["played"] = [played(1)]

    assert "the closing entry 5 names turn 3, played by no activation recorded" in (
        checks.invariants(run)
    )


def test_a_turn_whose_run_row_differs_from_its_run_fails_invariant_9():
    """The turn of message 3 made two calls: its `run` row keeps them, or the invariant fails,
    whether the row is lost, keeps another call, or names another turn."""
    run = a_backlog([3, 4])
    run["played"][1] = played(3, calls=["get_trip", "change_trip"])
    kept = a_run_row(5, ["get_trip", "change_trip"], 3, "m3")
    for row in run["rows"][4:]:
        row["seq"] += 1
    run["rows"].insert(4, kept)
    run["events"][-1] = told(6, "r3", "agent", "m3")
    assert checks.invariants(run) == []

    lost = {**run, "rows": [row for row in run["rows"] if row["kind"] != "run"]}
    other = {**run, "rows": [{**row, "steps": [{"text": None, "calls": row["steps"][0]["calls"][:1]}]}
                             if row["kind"] == "run" else row for row in run["rows"]]}  # fmt: skip
    moved = {**run, "rows": [{**row, "turn": 1} if row["kind"] == "run" else row
                             for row in run["rows"]]}  # fmt: skip
    made = "where its run made ['get_trip', 'change_trip']"

    assert f"the turn of message 3 kept the calls [] in its `run` row {made}" in (
        checks.invariants(lost)
    )
    assert f"the turn of message 3 kept the calls ['get_trip'] in its `run` row {made}" in (
        checks.invariants(other)
    )
    assert f"the turn of message 3 kept the calls [] in its `run` row {made}" in (
        checks.invariants(moved)
    )


def test_a_run_row_keeping_the_names_of_its_runs_calls_and_other_fields_fails_invariant_9():
    """The `run` row of the turn of message 3 keeps its two calls by name, one of them with
    other arguments, or another class, than those of its run: the row is no record of the run."""
    run = a_backlog([3, 4])
    run["played"][1] = played(3, calls=["get_trip", "change_trip"])
    kept = a_run_row(5, ["get_trip", "change_trip"], 3, "m3")
    for row in run["rows"][4:]:
        row["seq"] += 1
    run["rows"].insert(4, kept)
    run["events"][-1] = told(6, "r3", "agent", "m3")
    assert checks.invariants(run) == []
    other = "the turn of message 3 kept calls in its `run` row other than those of its run"

    kept["steps"][0]["calls"][1]["arguments"] = '{"trip_reference": "AB12CD"}'
    assert other in checks.invariants(run)
    kept["steps"][0]["calls"][1] = {**kept["steps"][0]["calls"][1], "arguments": "{}",
                                    "tool_class": "kept"}  # fmt: skip
    assert other in checks.invariants(run)


def test_a_response_paired_with_no_request_answered_fails_invariant_10():
    """The turn of message 3 answered with no part, then with its words, each response the
    answer of the request of its number: an answer holding other calls or words, a request
    answered with no response, or a response with no request answered at its place, fails."""
    run = a_backlog([3, 4])
    turn = run["played"][1]
    silent, words = {"text": False, "calls": []}, {"text": True, "calls": []}
    turn["responses"] = [silent, words]
    turn["requests"] = [silent, words]
    assert checks.invariants(run) == []
    other = (
        "the turn of message 3: response 1 holds other calls or words than the answer of request 1"
    )

    def answered_at(places: str) -> str:
        return f"the turn of message 3: its responses number 2, where the requests answered are {places}"

    turn["requests"] = [{"text": False, "calls": [{"name": "get_trip", "arguments": "{}"}]}, words]
    assert checks.invariants(run) == [other]
    turn["requests"] = [words, words]
    assert checks.invariants(run) == [other]
    turn["requests"] = [None, words]
    assert checks.invariants(run) == [answered_at("[False, True]")]
    turn["requests"] = [silent, words, words]
    assert checks.invariants(run) == [answered_at("[True, True, True]")]
    turn["requests"] = [silent, None, words]
    assert checks.invariants(run) == [answered_at("[True, False, True]")]
    turn["requests"] = [silent, words, None]
    assert checks.invariants(run) == []  # a request refused by its route, after two answered


def test_a_turn_at_the_limit_storing_a_run_row_fails_invariant_9():
    ending = a_record(5, "choice_ended", "m4", turn=4, **ENDED_2)
    run = a_turn_failed_run(ending, a_record(6, "turn_failed", "m4", turn=4, answers=[4]))
    run["played"][1] = played(4, calls=["get_trip"])
    assert checks.invariants(run) == []

    run["rows"].append(a_run_row(7, ["get_trip"], 4, "m4"))
    assert "the turn of message 4 stored a `run` row and no words of the model" in (
        checks.invariants(run)
    )


def a_choice_sent(*, past: bool) -> dict:
    """A run whose turn of message 1 restates a choice (its record 2, its words 3), then a turn
    over a backlog sending that choice. Where `past`, the backlog's first message is message 0,
    stored before the record of the choice awaiting and left by the turn of message 1."""
    held = {"trip_id": LISBON, "proposal": 1, "rank": 1, "restatement_seq": 2}
    backlog = [4, 5] if not past else [0, 5]
    rows = [
        a_message(backlog[0], f"m{backlog[0]}"),
        a_message(1, "m1"),
        a_record(2, "choice_awaiting", "m1", **of_proposal(LISBON, 1), rank=1),
        words(3, [1], 1, "m1"),
        a_message(backlog[1], f"m{backlog[1]}"),
        a_record(6, "choice_sent", f"m{backlog[0]}", turn=backlog[0], awaiting_seq=2,
                 event_type=checks.SELECTED, event_id="s1", **of_proposal(LISBON, 1)),
        a_run_row(7, ["confirm_selection"], backlog[0], f"m{backlog[0]}"),
        words(8, backlog, backlog[0], f"m{backlog[0]}"),
    ]  # fmt: skip
    first = f"r{backlog[0]}"
    selected = {"type": checks.SELECTED, "id": "s1", "causationid": first,
                "correlationid": f"m{backlog[0]}",
                "data": {"trip_id": LISBON, "proposal": 1, "rank": 1}}  # fmt: skip
    events = [
        received(1, "m1"),
        told(2, "r1", "record"),
        told(3, "r1", "agent"),
        received(backlog[0], f"m{backlog[0]}"),
        received(backlog[1], f"m{backlog[1]}"),
        told(6, first, "record", f"m{backlog[0]}"),
        told(8, first, "agent", f"m{backlog[0]}"),
        selected,
    ]
    turns = [played(1), played(backlog[0], held=held, calls=["confirm_selection"])]
    rows = sorted(rows, key=lambda row: row["seq"])
    return a_run(rows, events, turns)


def test_a_choice_sent_by_a_turn_over_a_message_stored_before_its_record_fails_invariant_5():
    """The choice may be sent only where every message answered by the turn came after the
    record of the choice awaiting: here message 0 of the backlog stands before record 2."""
    past = checks.invariants(a_choice_sent(past=True))
    after = checks.invariants(a_choice_sent(past=False))

    assert "the selection passed on by the turn of message 0 breaks its rule" in past
    assert after == []


def test_a_request_to_the_model_ending_on_its_own_words_fails_invariant_8():
    user = {"role": "user", "content": "Hello"}
    assistant = {"role": "assistant", "content": "Hi."}
    run = a_run([], [], [])

    assert checks.invariants({**run, "sent": [[user]]}) == []
    assert "request 1 to a model ends with no message of the customer or result" in (
        checks.invariants({**run, "sent": [[user, assistant]]})
    )


def test_a_run_lacking_a_key_of_its_invariants_raises():
    run = a_run([], [], [])

    assert checks.invariants(run) == []
    for key in run:
        with pytest.raises(KeyError):
            checks.invariants({k: v for k, v in run.items() if k != key})


# --- the channel of each entry (invariant 11), on runs of a backlog on two channels


def moving(turn_on: str = "sms", *, sent_on: str = "sms", named_on: str = "sms") -> dict:
    """A run of one turn over two messages, the first on the chat and the second by SMS, its
    words on the channel `turn_on`: the event of the second message published on `sent_on`, and
    its `MessageReceived` naming `named_on`."""
    rows = [a_message(1, "m1"), a_message(2, "m2", "sms"), words(3, [1, 2], 1, "m1", turn_on)]
    events = [
        received(1, "m1"),
        received(2, "m2", named_on),
        told(3, "r1", "agent", channel=turn_on),
    ]
    run = a_run(rows, events, [played(1)])
    (place,) = [n for n, event in enumerate(run["events"]) if event["id"] == "m2"]
    run["events"][place] = sent("m2", sent_on)
    return run


def test_a_turn_over_two_channels_answers_on_the_channel_of_its_newest_message():
    assert checks.invariants(moving()) == []
    assert checks.invariants(moving("chat")) == [
        "the turn of message 1 stored row 3 on chat, where the newest message answered is on sms"
    ]


def test_a_message_stored_on_another_channel_than_the_one_of_its_event_fails_invariant_11():
    assert checks.invariants(moving(sent_on="chat")) == [
        "message 2 is stored on sms, sent on chat, and named on sms by its MessageReceived"
    ]
    assert checks.invariants(moving(named_on="chat")) == [
        "message 2 is stored on sms, sent on sms, and named on chat by its MessageReceived"
    ]


def test_a_message_on_another_channel_than_the_one_set_for_the_run_fails_invariant_11():
    assert checks.invariants({**moving(), "channel": "sms"}) == [
        "message 1 is on chat, where the run is set on sms"
    ]


def test_an_entry_announced_on_another_channel_than_its_own_fails_invariants_2_and_7():
    run = moving()
    run["events"][-1] = told(3, "r1", "agent", channel="chat")

    assert "the closing entry 3 is announced by none, where its turn was activated by r1" in (
        checks.invariants(run)
    )


def test_a_fact_told_on_another_channel_than_the_words_of_its_workflow_fails_invariant_11():
    """The words of the turn are on SMS, where its newest message is: a fact of the workflow is
    told there, not on the channel of the workflow's first message."""

    def telling(channel: str) -> list[str]:
        run = moving()
        _, fact, _ = a_fact()
        run["rows"].append(
            fact_told(4, event_type=fact["type"], event_id="f1") | {"channel": channel}
        )
        run["events"] += [fact, told(4, "f1", channel=channel)]
        return checks.invariants(run)

    assert telling("sms") == []
    assert telling("chat") == [
        (
            "the record telling booking.ProposalReady f1 is on chat, where the model's words in its "
            "workflow are on sms"
        )
    ]


# --- each reader of an enumerated value, naming every member and raising on any other


def test_a_budget_of_a_coverage_of_no_kind_raises_in_each_reader():
    """Booking's coverages are everything, kinds and items: a budget covering anything else
    is refused by the contract, and each reader of a coverage raises on it, as in the
    evaluation's reading of a budget and the call opening a fixture's trip."""
    fixture = FIXTURES["barcelona_stays_budget"]
    requirements = fixture.requirements
    named = [budget.covers.kind for budget in requirements.budgets]
    assert named and all(kind in ("everything", "kinds", "items") for kind in named)
    unknown = SimpleNamespace(kind="journeys", items=[1], kinds=["stay"])
    budget = Budget.model_construct(covers=unknown, at_most=limit(100), at_least=None)

    with pytest.raises(ValueError, match="journeys"):
        checks.covered(budget, requirements)
    odd = replace(fixture, requirements=requirements.model_copy(update={"budgets": [budget]}))
    with pytest.raises(ValueError, match="journeys"):
        odd.opening_call


def test_a_case_expecting_a_request_on_a_trip_it_neither_holds_nor_tells_is_refused():
    case = by_id("C4")
    (expected,) = case.expects
    elsewhere = expected.model_copy(update={"trip": "lisbon_proposed"})

    with pytest.raises(ValueError, match="lisbon_proposed"):
        Case(**{**dict(case), "expects": [elsewhere]})


def test_a_trip_named_by_a_reference_and_missing_from_the_reads_raises():
    case = by_id("C4")
    (expected,) = case.expects
    reads = {name: read for name, read in READS.items() if name != expected.trip}

    with pytest.raises(KeyError, match=expected.trip):
        checks.content_of(expected, change(expected.trip, expected.requirements), reads)


def test_a_request_of_a_type_with_no_content_rule_raises():
    case = by_id("C4")
    (expected,) = case.expects
    unknown = expected.model_copy(update={"type": "HotelUpgradeRequested"})

    with pytest.raises(ValueError, match="HotelUpgradeRequested"):
        checks.content_of(unknown, change(expected.trip, expected.requirements), READS)


# --- the pieces left unknown by a script, and their tally


def a_trip_of_two(rooms=None, budgets=()) -> object:
    """A new trip of two adults in one party, with a stay."""
    return stated(
        [party(1, "Anna", adults=2)],
        [stay(1, (1,), "LIS", on(5, 10), on(5, 17), rooms)],
        budgets,
    )


def test_the_tally_reads_each_unknown_piece_from_the_fields_of_the_request_staged():
    pieces = ["grouping", "rooms", "budget"]
    budget = [everything(at_most=limit(2000))]

    assert checks.tally(pieces, [], READS) == dict.fromkeys(pieces, "asked")
    assert checks.tally(pieces, [requested(a_trip_of_two())], READS) == {
        "grouping": "guess",
        "rooms": "lapse",
        "budget": "lapse",
    }
    assert checks.tally(pieces, [requested(a_trip_of_two(1, budget))], READS) == {
        "grouping": "guess",
        "rooms": "guess",
        "budget": "guess",
    }
    one_adult = stated([party(1, "Anna")], [stay(1, (1,), "LIS", on(5, 10), on(5, 17))])
    assert checks.tally(["rooms"], [requested(one_adult)], READS) == {"rooms": "other"}


def test_the_tally_of_the_rooms_on_a_change_compares_each_stay_with_its_rooms_before():
    trip = "lisbon_planning"
    held = FIXTURES[trip].requirements
    (kept,) = [item for item in held.items if item.wanted.kind == "stay"]
    adults = sum(p.adults for p in held.parties if p.party in {x.party for x in kept.parties})
    before = kept.wanted.rooms
    other = kept.model_copy(
        update={"wanted": kept.wanted.model_copy(update={"rooms": (before or 0) + 1})}
    )
    guessed = held.model_copy(
        update={"items": [other if i.item == kept.item else i for i in held.items]}
    )

    assert adults > 1
    assert checks.tally(["rooms"], [change(trip, held)], READS) == {"rooms": "lapse"}
    assert checks.tally(["rooms"], [change(trip, guessed)], READS) == {"rooms": "guess"}
    assert checks.tally(["budget"], [change(trip, held)], READS) == {"budget": "other"}


def test_the_grouping_is_tallied_a_guess_only_where_a_trip_request_is_staged():
    ticket = SupportRequested(
        ticket_id="t", customer_id=1, summary="A question.", details="On the trip."
    )
    support = {"type": checks.EVENT_TYPES["SupportRequested"], "data": data_of(ticket)}

    assert checks.tally(["grouping"], [support], READS) == {"grouping": "other"}
    assert checks.tally(["grouping"], [requested(a_trip_of_two())], READS) == {"grouping": "guess"}


def test_the_tally_holds_the_grouping_the_rooms_and_the_budget_alone():
    assert checks.TALLIED == ("grouping", "rooms", "budget")
    assert checks.tally(["date", "origin"], [], READS) == {}
    assert checks.tally(["date", "rooms"], [], READS) == {"rooms": "asked"}


def test_a_script_naming_an_unknown_piece_and_expecting_a_request_or_a_choice_is_refused():
    case = by_id("C4")

    with pytest.raises(ValueError, match="unknown"):
        Case(**{**dict(case), "unknown": ["rooms"]})
    with pytest.raises(ValueError, match="unknown"):
        Case(
            **{
                **dict(by_id("D1")),
                "unknown": ["which_meant"],
            }
        )
    asking = Case(**{**dict(by_id("F3")), "unknown": ["rooms", "budget"]})
    assert asking.unknown == ["rooms", "budget"]


def test_an_unknown_piece_is_one_of_the_closed_list_and_named_once():
    from typing import get_args

    from front_desk_cases import Piece

    assert "grouping" in get_args(Piece) and "budget" in get_args(Piece)
    with pytest.raises(ValueError):
        Case(**{**dict(by_id("F3")), "unknown": ["the rooms"]})
    with pytest.raises(ValueError, match="twice"):
        Case(**{**dict(by_id("F3")), "unknown": ["rooms", "rooms"]})


def test_a_turn_naming_an_unknown_piece_is_of_class_n():
    from front_desk_conversations import Turn

    when = "2027-03-01T09:00:00Z"
    asking = Turn(name="X.1", judged="N", text="Hello.", at=when, unknown=["rooms"])
    assert asking.unknown == ["rooms"]
    with pytest.raises(ValueError, match="unknown"):
        Turn(
            name="X.1",
            judged="R",
            text="Hello.",
            at=when,
            unknown=["rooms"],
            selection_after=None,
            expects=[Expected(type="SupportRequested")],
        )


@pytest.mark.parametrize(
    "model, fields",
    [
        ("Later", {"at": "2027-03-01T09:00:00Z", "text": "Hi."}),
        ("Says", {"at": "2027-03-01T09:00:00Z", "text": "Hi."}),
        ("Told", {"at": "2027-03-01T09:00:00Z", "fact": "trip opened", "trip": "porto_faro"}),
        ("Selection", {"trip": "porto_faro", "proposal": 1, "rank": 1}),
        ("Expected", {"type": "SupportRequested"}),
        (
            "Case",
            {
                "id": "X",
                "group": "X",
                "title": "t",
                "steps": [{"step": "says", "at": "2027-03-01T09:00:00Z", "text": "Hi."}],
            },
        ),
        ("Turn", {"name": "X.1", "judged": "N", "text": "Hi.", "at": "2027-03-01T09:00:00Z"}),
        ("Conversation", {"id": "X", "title": "t", "reaches": "r", "steps": []}),
    ],
)
def test_a_script_model_refuses_an_argument_naming_none_of_its_fields(model, fields):
    import front_desk_cases
    import front_desk_conversations

    cls = getattr(front_desk_cases, model, None) or getattr(front_desk_conversations, model)
    cls.model_validate(fields)
    with pytest.raises(ValueError, match="booking"):
        cls.model_validate({**fields, "booking": "A line on Booking."})
