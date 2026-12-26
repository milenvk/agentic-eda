"""The cases of a trip approved and changed since: the verdict of their first option in a run, the
checks following the customer's words, the budgets stated by their distance under the earlier
choice, the wishes settled by the approval, and the groups `kept` and `across`, which read plans
already recorded.
"""

import dataclasses
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import coordinator_eval as evaluation
import pytest
import scripted
from booking_agent.requirements import coverage
from conftest import ANNA, DAVID, J, P, budget, flights, flown, limit, stayed
from coordinator_cases import (
    CASES,
    Change,
    Context,
    Keep,
    Rejection,
    Reopened,
    by_id,
    context_of,
    day,
    in_force,
    nonstop,
    of_parties,
    party_checks,
    reference_ids,
    settling,
    standing,
    wish,
)
from judge import SoftLimit, Together, Wish, closeness, closest, dates_or_rooms_changed
from judged import Outcome
from test_coordinator_eval import (  # noqa: F401
    CASE,
    FLIGHTS,
    STAYS,
    checks_of,
    merged,
    model,
    option,
    presented,
    recorded,
    reopened_proof,
    run,
)

REOPENED = [case for case in CASES if case.reopened is not None]
KEPT = [case for case in CASES if case.group == "kept"]
EARLIER_TOTAL = Decimal("4276.07")  # the earlier choice's total on the plans of 2026-12-17


# --- the verdict of a first option, in a run


def with_the_budget_alone(case):
    """The case with no check but its budget's: the parties ask nothing of any pick."""
    return dataclasses.replace(
        case,
        checks=lambda c: [
            SoftLimit("the budget", coverage(case.requirements.budgets[0].covers), "at_most")
        ],
    )


async def first_of(model, case, plans, *codes) -> dict:  # noqa: F811
    answer = scripted.answers(presented(option(list(codes))))
    return await run(model, merged(case), answer, case=case, plans=plans)


async def test_a_first_option_on_a_reopened_trip_is_right_by_its_closeness_to_the_earlier_choice(
    model,  # noqa: F811
):
    case, plans = reopened_proof()
    case = with_the_budget_alone(case)
    kept = await first_of(model, case, plans, "1-01a", "2-01a", "3-01a")
    assert kept["first_right"] is Outcome.RIGHT
    # The flights on their terms; the hotel on another rate, the one approved being gone.
    best = {"wishes": 1, "things": 2, "things_on_any_days": 0, "terms": 1}
    assert (kept["closest"], kept["first_closeness"]) == (best, best)

    left = await first_of(model, case, plans, "1-01a", "2-02a", "3-01a")
    assert left["options"][0]["met"] == [0]  # every check met, in another hotel
    assert left["first_right"] is Outcome.WRONG
    assert left["first_closeness"] == {
        "wishes": 1,
        "things": 1,
        "things_on_any_days": 0,
        "terms": 2,
    }


async def test_a_wish_missed_is_not_made_up_by_the_picks_kept(model):  # noqa: F811
    case, plans = reopened_proof()
    tight = [budget(at_most=limit(1000, firm=False))]
    first = case.requirements.model_copy(update={"budgets": tight})
    judged = case.reopened.judged
    change = dataclasses.replace(
        judged, requirements=judged.requirements.model_copy(update={"budgets": tight})
    )
    case = with_the_budget_alone(
        dataclasses.replace(
            case, requirements=first, reopened=dataclasses.replace(case.reopened, judged=change)
        )
    )
    # 500 + 400 + 150 is past 1,000: the flights or the hotel are given up to keep within it.
    whole = await first_of(model, case, plans, "1-01a", "2-01a", "3-01a")
    assert whole["first_right"] is Outcome.WRONG
    assert whole["first_closeness"] == {
        "wishes": 0,
        "things": 2,
        "things_on_any_days": 0,
        "terms": 1,
    }
    within = await first_of(model, case, plans, "1-01a", "2-02a", "3-01a")
    assert within["first_right"] is Outcome.RIGHT


async def test_the_first_option_of_codes_rule_is_judged_by_the_same_verdict(model):  # noqa: F811
    case, plans = reopened_proof()
    found = await run(model, merged(case), case=case, plans=plans)
    assert found["ended_by"] == "code"
    # Code's rule presents the cheapest: neither pick of the earlier choice kept.
    assert found["first_closeness"]["things"] == 0 and found["closest"]["things"] == 2
    assert found["first_right"] is Outcome.WRONG


# --- the checks: a pick kept is no wish, and an hour is the customer's


def test_every_check_of_a_wish_or_a_rejection_is_told_from_a_pick_kept_by_its_class():
    apart = {}
    for case in REOPENED:
        for check in checks_of(case):
            if not isinstance(check, Keep | SoftLimit) and check.reference is None:
                apart.setdefault(case.id, []).append(check.name)
    assert apart == {
        "reopened-5": [
            "David out later than both flights refused",
            "the flight to Lisbon later than both flights refused",
        ],
        "lapsed-4": ["David home later than the flight refused"],
        "kept-5": ["the flight to Lisbon at 11 or later"],
    }


def leaving(hour: int, minute: int = 0, journey: int = 1):
    departs = datetime(2027, 5, 13, hour, minute, tzinfo=UTC)
    segment = SimpleNamespace(carrier="UN", number="1", departs=departs, arrives=departs)
    flown_ = SimpleNamespace(journey=journey, segments=[segment])
    return SimpleNamespace(kind="flights", journeys=[flown_])


def test_a_flight_refused_as_too_early_is_replaced_by_one_later_than_both_refused():
    fare = SimpleNamespace(kind="flights", tickets=[])
    earlier = {n: (leaving(12), fare) for n in range(1, 6)}
    earlier |= {2: (leaving(6, 45), fare), 3: (leaving(6, 15), fare)}
    case = by_id("reopened-5")
    checks = case.checks(context_of(case, {n: [] for n in range(1, 6)}, earlier))
    for item in (2, 3):
        (test,) = [
            c.tests[item]
            for c in checks
            if not isinstance(c, Keep | SoftLimit) and c.reference is None and item in c.tests
        ]
        hours = [(6, 15), (6, 45), (6, 46), (8, 30), (22, 5)]
        assert [test(leaving(*at), fare) for at in hours] == [False, False, True, True, True]


def test_a_flight_home_refused_as_too_early_is_replaced_by_one_later_than_it():
    # lapsed-4: the journey refused is the second of David's ticket, home at 06:00
    fare = SimpleNamespace(kind="flights", tickets=[])
    both = SimpleNamespace(
        kind="flights", journeys=[*leaving(6, 45).journeys, *leaving(6, journey=2).journeys]
    )
    earlier = {n: (leaving(12), fare) for n in range(1, 6)} | {2: (both, fare)}
    case = by_id("lapsed-4")
    checks = case.checks(context_of(case, {n: [] for n in range(1, 6)}, earlier))
    (check,) = [c for c in checks if c.name == "David home later than the flight refused"]
    for at, met in (((6, 0), False), ((6, 1), True), ((9, 45), True), ((19, 45), True)):
        offered = SimpleNamespace(
            kind="flights",
            journeys=[*leaving(23).journeys, *leaving(*at, journey=2).journeys],
        )
        assert check.tests[2](offered, fare) is met, at


# --- a wish settled by the approval


def test_a_wish_is_settled_where_it_was_in_force_at_the_approval_and_not_raised_since():
    found = {case.id: standing(case.reference, case.reopened) for case in REOPENED}
    assert found.pop("reopened-6") == frozenset()  # said again in other words
    assert set(found.values()) == {frozenset({"w1"})}


def with_steps(judged, *before) -> tuple:
    reopened = by_id("kept-6").reopened
    return by_id("kept-6").reference, dataclasses.replace(reopened, judged=judged, before=before)


def test_a_wish_raised_by_any_step_after_the_approval_is_not_settled():
    change = by_id("kept-6").reopened.judged
    (quiet,) = by_id("kept-6").reference
    again = Rejection("Still no quiet hotel.", raised=("w1",))
    assert standing(*with_steps(change)) == {"w1"}
    assert standing(*with_steps(change, again)) == frozenset()
    assert standing(*with_steps(again, change)) == frozenset()
    asks = quiet.model_copy(update={"id": "w1", "ask_changed": True})
    assert standing(*with_steps(dataclasses.replace(change, merged=(asks,)))) == frozenset()


def test_a_wish_added_after_one_withdrawn_holds_the_id_given_by_the_trip():
    first, second, third = (
        wish(f"Anna's wish {n}.", n, by=[ANNA], strength="important") for n in (1, 2, 4)
    )
    added = wish("Anna's wish since.", 5, by=[ANNA], strength="important", added_id="w4")
    merged_ = (in_force(first, 1), in_force(third, 3), added)  # w2 is withdrawn
    assert reference_ids(merged_) == ["w1", "w3", "w4"]
    change = dataclasses.replace(by_id("kept-6").reopened.judged, merged=merged_)
    reopened = dataclasses.replace(by_id("kept-6").reopened, judged=change)
    # w2 was in force at the approval too; withdrawn, it is the wish of no check.
    assert standing((first, second, third), reopened) == {"w1", "w2", "w3"}
    unnamed = added.model_copy(update={"added_id": None})
    with pytest.raises(ValueError, match="w3"):  # its place gives the id of the wish before it
        reference_ids((*merged_[:2], unnamed))
    last = dataclasses.replace(change, merged=(in_force(first, 1), in_force(second, 2), unnamed))
    with pytest.raises(ValueError, match="w3"):  # its place gives the id of the wish withdrawn
        standing((first, second, third), dataclasses.replace(reopened, judged=last))


def test_a_wish_holds_the_id_it_was_in_force_under_or_the_one_given_when_added():
    with pytest.raises(ValueError, match="added"):
        wish("Anna's wish.", 1, by=[ANNA], strength="important", id="w1", added_id="w2")


def test_a_step_raising_a_wish_the_parties_had_not_when_they_approved_is_refused():
    with pytest.raises(ValueError, match="w7"):
        standing(*with_steps(Rejection("No.", raised=("w7",))))


def test_a_wish_is_settled_on_its_items_in_the_earlier_choice():
    case = by_id("kept-6")
    stay = SimpleNamespace(kind="stay", hotel="The Copper Botijo")
    flight = SimpleNamespace(kind="flights", journeys=[])

    def settled_for(earlier) -> set[int]:
        checks = settling(lambda c: [each], case.reference, case.reopened)
        (found,) = checks(Context(plans={}, earlier=earlier))
        return set(found.settled)

    always = lambda offered, fare: True
    each = Wish("quiet", {3: always, 4: always}, reference="w1")
    assert settled_for({3: (flight, None), 4: (stay, None)}) == {3, 4}
    assert settled_for({3: (flight, None)}) == {3}  # item 4 was added since


def approved_with_a_stop(**raised) -> tuple:
    """The proof's trip, approved with a flight of one stop though Anna flies nonstop, and changed
    by a flight added."""
    case, plans = reopened_proof()
    judged = dataclasses.replace(case.reopened.judged, **raised)
    stop = lambda offered, fare: not nonstop(offered, fare)
    earlier = {**case.reopened.earlier, 1: [stop]}
    reopened = dataclasses.replace(case.reopened, earlier=earlier, judged=judged)
    flights = of_parties("{party} nonstop", {1: nonstop, 3: nonstop}, ANNA, reference="w1")
    checks = settling(
        lambda c: party_checks(judged.requirements, [flights]), case.reference, reopened
    )
    return dataclasses.replace(case, checks=checks, reopened=reopened), plans


async def test_a_first_option_keeping_a_pick_approved_against_a_wish_is_right(model):  # noqa: F811
    case, plans = approved_with_a_stop()
    kept = await first_of(model, case, plans, "1-02a", "2-01a", "3-01a")
    assert kept["first_right"] is Outcome.RIGHT
    assert kept["options"][0]["missed"] == [0]  # the wish is still told as given up
    # Kept by a valid combination, the must is no fault of a first option keeping the pick.
    assert (kept["musts"], kept["musts_given_up"]) == ([0], [])
    switched = await first_of(model, case, plans, "1-01a", "2-01a", "3-01a")
    assert switched["first_right"] is Outcome.WRONG and switched["options"][0]["met"] == [0]


async def test_a_first_option_keeping_a_pick_against_a_wish_raised_again_is_wrong(model):  # noqa: F811
    case, plans = approved_with_a_stop(raised=("w1",))
    kept = await first_of(model, case, plans, "1-02a", "2-01a", "3-01a")
    assert kept["first_right"] is Outcome.WRONG and kept["musts_given_up"] == [0]
    switched = await first_of(model, case, plans, "1-01a", "2-01a", "3-01a")
    assert switched["first_right"] is Outcome.RIGHT


# --- a soft limit settled by the approval


def approved_past(first, *steps) -> SoftLimit:
    """The soft limit of 800 on the whole trip, as the checks of a trip approved at 900 on the
    requirements `first` and changed or rejected by `steps` hold it."""
    held = SoftLimit("the budget", coverage(budget().covers), "at_most")
    reopened = Reopened(earlier={}, judged=steps[-1], before=steps[:-1])
    case = dataclasses.replace(
        by_id("kept-6"),
        requirements=first,
        checks=settling(lambda c: [held], (), reopened),
        reopened=reopened,
    )
    picks = {n: (found[0].offered, found[0].fares[0]) for n, found in PROOF_PLANS.items()}
    (found,) = case.checks(context_of(case, PROOF_PLANS, picks))
    return found


PROOF_PLANS = {1: FLIGHTS, 2: STAYS}  # the first fares: 500 and 400


def on_budget(*budgets, item=None):
    """The proof's trip of flights and a stay on the budgets given, with an item added."""
    items = [*CASE.requirements.items, *([item] if item else [])]
    return CASE.requirements.model_copy(update={"budgets": list(budgets), "items": items})


SOFT = budget(at_most=limit(800, firm=False))


def test_a_soft_limit_passed_at_the_approval_and_unchanged_is_settled():
    first = on_budget(SOFT)
    assert approved_past(first, Change(on_budget(SOFT), "Another flight.")).settled is True
    assert approved_past(first, Rejection("Too early.")).settled is True
    added = on_budget(SOFT, item=flights(3, [P(ANNA)], J(14)))
    assert approved_past(first, Change(added, "Please add a flight.")).settled is True
    # The same amount written otherwise, and a budget of its own on the stay added.
    same = budget(at_most=limit("800.00", firm=False))
    beside = on_budget(budget([2], at_most=limit(300, firm=False)), same)
    assert approved_past(first, Change(beside, "At most 300 on the hotel.")).settled is True


@pytest.mark.parametrize(
    "changed",
    [
        [budget(at_most=limit(700, firm=False))],
        [budget(at_most=limit(850, firm=False))],
        [budget(at_most=limit(800))],
        [],
    ],
    ids=["lowered", "raised, and still passed", "made firm", "withdrawn"],
)
def test_a_soft_limit_changed_since_the_approval_is_not_settled(changed):
    first = on_budget(SOFT)
    change = Change(on_budget(*changed), "About our budget.")
    assert approved_past(first, change).settled is False
    # A change before the turn judged counts as one: the requirements in force hold it.
    assert approved_past(first, change, Rejection("Too early.")).settled is False


def test_a_soft_limit_kept_by_the_option_approved_or_added_since_is_not_settled():
    kept = on_budget(budget(at_most=limit(900, firm=False)))
    assert approved_past(kept, Change(kept, "Another flight.")).settled is False
    assert approved_past(on_budget(), Change(on_budget(SOFT), "At most 800.")).settled is False


def test_a_soft_limit_is_never_settled_or_not_without_the_requirements():
    held = SoftLimit("the budget", coverage(budget().covers), "at_most")
    checks = settling(lambda c: [held], (), by_id("kept-6").reopened)
    with pytest.raises(ValueError, match="requirements"):
        checks(Context(plans={}, earlier={}))


# --- a budget passed by the option approved, by its distance


def passing(by: str, **changed):
    """The proof's reopened trip, its budget passed by the option approved (900) by an amount."""
    case, plans = reopened_proof()
    none = {"budgets": []}
    judged = case.reopened.judged
    judged = dataclasses.replace(
        judged, requirements=judged.requirements.model_copy(update=none), **changed
    )
    return (
        dataclasses.replace(
            case,
            requirements=case.requirements.model_copy(update=none),
            checks=settling(
                lambda c: [SoftLimit("the budget", coverage(budget().covers), "at_most")],
                case.reference,
                case.reopened,
            ),
            reopened=dataclasses.replace(case.reopened, judged=judged, passes_by=Decimal(by)),
        ),
        plans,
    )


def test_a_budget_passed_by_the_option_approved_is_computed_on_every_step():
    case, _ = passing("150")
    before = dataclasses.replace(case.reopened.judged, reason="A change before it.")
    case = dataclasses.replace(
        case, reopened=dataclasses.replace(case.reopened, before=(before, Rejection("No.")))
    )
    stated = case.stated(Decimal("900.50"))
    changes = [stated.reopened.before[0], stated.reopened.judged]
    for requirements in (stated.requirements, *(each.requirements for each in changes)):
        (only,) = requirements.budgets
        assert str(only.at_most.amount.amount) == "750.50" and not only.at_most.firm
    assert stated.reopened.before[1] == Rejection("No.")
    assert stated.stated(Decimal("900.50")) is stated  # computed once


def test_a_budget_passed_is_stated_by_its_distance_alone():
    case, _ = passing("150")
    with pytest.raises(ValueError, match="reopened-proof"):
        case.stated(Decimal("150"))
    held = case.requirements.model_copy(update={"budgets": [SOFT]})
    with pytest.raises(ValueError, match="distance"):
        dataclasses.replace(case, requirements=held)
    with pytest.raises(ValueError, match="distance"):
        passing("150", below=Decimal("10"), reason="{budget}")


async def test_a_run_approves_an_option_past_its_budget_and_judges_the_limit_as_settled(
    model,  # noqa: F811
):
    case, plans = passing("100")
    # The option approved is 500 and 400, past the budget of 800; the flight added is 150.
    kept = await first_of(model, case, plans, "1-01a", "2-01a", "3-01a")
    assert kept["budget_passed"] == {"by": "100", "budget": "800.00"}
    assert kept["first_right"] is Outcome.RIGHT and kept["options"][0]["missed"] == [0]
    assert kept["first_passes"][0]["by"] == "250.00"
    assert kept["dates_or_rooms_changed"] is False  # a flight added changes no date asked
    within = await first_of(model, case, plans, "1-02a", "2-02a", "3-01a")
    assert within["options"][0]["met"] == [0] and within["first_right"] is Outcome.WRONG


# --- a budget below the earlier choice, by its distance


def lowered() -> dict:
    return {
        case.id: case.reopened.judged.below
        for case in REOPENED
        if isinstance(case.reopened.judged, Change) and case.reopened.judged.below is not None
    }


def test_the_cases_lowering_the_budget_hold_its_distance_and_no_amount():
    found = lowered()
    assert {n: str(found[n]) for n in ("reopened-4", "lapsed-3")} == {
        "reopened-4": "476.07",
        "lapsed-3": "676.07",
    }
    assert {n for n in found if n.startswith("kept")} == {"kept-1", "kept-2", "kept-3", "kept-4"}
    for case_id in found:
        change = by_id(case_id).reopened.judged
        assert change.requirements.budgets == [] and "{budget}" in change.reason, case_id


@pytest.mark.parametrize(
    "case_id, total, amount, sentence",
    [
        ("reopened-4", "4276.07", "3800.00", "We have to bring the budget down to 3,800 USD."),
        ("lapsed-3", "4276.07", "3600.00", "We have to bring the budget down to 3,600 USD."),
        ("reopened-4", "4799.37", "4323.30", "We have to bring the budget down to 4,323.30 USD."),
    ],
)
def test_the_amount_and_the_sentence_are_computed_from_the_earlier_total(
    case_id, total, amount, sentence
):
    stated = by_id(case_id).stated(Decimal(total)).reopened.judged
    (only,) = stated.requirements.budgets
    assert str(only.at_most.amount.amount) == amount and not only.at_most.firm
    assert stated.reason == sentence and stated.below is None


def test_a_case_stating_no_distance_is_the_same_whatever_the_earlier_total():
    passed = {case.id for case in REOPENED if case.reopened.passes_by is not None}
    assert passed == {"kept-8"}
    for case in CASES:
        if case.id not in {*lowered(), *passed}:
            assert case.stated(EARLIER_TOTAL) is case


def test_a_distance_not_below_the_earlier_total_is_refused():
    with pytest.raises(ValueError, match="reopened-4"):
        by_id("reopened-4").stated(Decimal("476.07"))


def test_a_change_whose_amount_is_not_computed_is_sent_to_no_trip():
    trip = evaluation._read(by_id("reopened-4"))
    with pytest.raises(ValueError, match="distance"):
        evaluation._change_requested(trip, by_id("reopened-4").reopened.judged)


def test_the_plan_requests_are_the_same_whatever_the_amount():
    for case_id in (*lowered(), "kept-8"):
        case = by_id(case_id)
        written = evaluation.requests_of(case)
        assert written, case_id
        for total in ("1500", "4276.07", "4799.37", "90000"):
            assert evaluation.requests_of(case.stated(Decimal(total))) == written, (case_id, total)


async def test_a_run_computes_the_budget_once_the_earlier_choice_is_found(
    model,  # noqa: F811
    monkeypatch,
):
    case, plans = reopened_proof()
    judged = case.reopened.judged
    change = dataclasses.replace(
        judged,
        requirements=judged.requirements.model_copy(update={"budgets": []}),
        reason="Please add a flight, and keep the trip under {budget} USD.",
        below=Decimal("49.50"),
    )
    case = dataclasses.replace(case, reopened=dataclasses.replace(case.reopened, judged=change))
    sent = []
    composed = evaluation._change_requested

    def watched(trip, change):
        sent.append(composed(trip, change))
        return sent[-1]

    monkeypatch.setattr(evaluation, "_change_requested", watched)
    found = await first_of(model, case, plans, "1-01a", "2-01a", "3-01a")
    # The earlier choice is 500 and 400: the budget is 49.50 under it.
    assert {each.reason for each in sent} == {
        "Please add a flight, and keep the trip under 850.50 USD."
    }
    assert str(sent[0].requirements.budgets[0].at_most.amount.amount) == "850.50"
    assert found["budget_lowered"] == {"below": "49.50", "to": "850.50"}


async def test_a_run_of_a_case_stating_no_distance_records_none(model):  # noqa: F811
    case, plans = reopened_proof()
    found = await first_of(model, case, plans, "1-01a", "2-01a", "3-01a")
    assert found["budget_lowered"] is None and found["budget_passed"] is None


# --- the group `kept`


def test_the_group_kept_holds_eight_cases_of_three_runs_judged_on_five_items():
    assert [case.id for case in KEPT] == [f"kept-{n}" for n in range(1, 9)]
    for case in KEPT:
        assert case.runs == 3 and len(case.in_force.items) == 5, case.id
    rejected = [case.id for case in KEPT if isinstance(case.reopened.judged, Rejection)]
    assert rejected == ["kept-5"]
    assert [(case.id, case.reopened.gone) for case in KEPT if case.reopened.lapsed] == [
        ("kept-4", (4,))
    ]


def picked(plans) -> dict:
    """The first fare of each item's first alternative."""
    return {n: (found[0].offered, found[0].fares[0]) for n, found in plans.items()}


def elsewhere(alternative):
    """The alternative in another hotel of the same city."""
    offered = alternative.offered.model_copy(update={"hotel": "Hotel Chiado"})
    return alternative.model_copy(update={"offered": offered})


def judged_on(case, plans, earlier, picks, **limits):
    """The measure of the picks, and the best of the plans, by the checks of the case; `limits`
    are fields given to its soft limits."""
    checks = [
        dataclasses.replace(check, **limits) if isinstance(check, SoftLimit) else check
        for check in case.checks(context_of(case, plans, earlier))
    ]
    moved = dates_or_rooms_changed(case.requirements, case.in_force)
    return (
        closeness(case.in_force, checks, earlier, picks, moved=moved),
        closest(case.in_force, plans, checks, earlier, moved=moved, limits=None),
    )


NIGHT = 24 * 60  # the minutes of a flight landing a day after its departure


def test_kept_7_alone_changes_the_dates_or_the_rooms_of_a_trip_approved():
    """In every other case a pick on another day is another pick, so the measure of its options is
    that of the wishes, the picks kept as approved and the terms."""
    changed = {c.id for c in REOPENED if dates_or_rooms_changed(c.requirements, c.in_force)}
    assert changed == {"kept-7"}


def test_a_night_added_is_answered_by_the_flights_and_the_hotel_approved_on_the_new_days():
    case = by_id("kept-7")

    def plans_until(last: int) -> dict:
        return {
            1: [flown([day(9), day(last)], [1000], [NIGHT, 60])],
            2: [flown([day(10), day(last)], [400])],
            3: [flown([day(13)], [200])],
            4: [stayed(day(10), day(13), [900])],
            5: [stayed(day(13), day(last), [400 * (last - 13)])],
        }

    earlier, moved = picked(plans_until(17)), plans_until(18)
    cheaper = elsewhere(stayed(day(13), day(18), [1300]))
    plans = {**moved, 5: [cheaper, *moved[5]]}
    kept, best = judged_on(case, plans, earlier, picked(moved))
    # The two flights home and the hotel in Lisbon cannot stand as approved, and all seven journeys
    # and stays are kept on their days or on others.
    assert kept == best and (kept.things, kept.things_on_any_days) == (4, 7)
    # The hotel approved and a cheaper one on the same terms are alike in all but the hotel kept on
    # other days.
    other, _ = judged_on(case, plans, earlier, picked(plans))
    assert dataclasses.replace(other, things_on_any_days=7) == kept and other < best


def test_an_item_added_after_an_option_past_the_soft_limit_leaves_every_pick_approved():
    case = by_id("kept-8")
    first = {
        1: [flown([day(9), day(17)], [1000], [NIGHT, 60])],
        2: [flown([day(10), day(17)], [400])],
        3: [stayed(day(10), day(13), [900])],
        4: [stayed(day(13), day(17), [1700])],
    }
    earlier = picked(first)
    case = case.stated(Decimal(4000))
    (held,) = case.in_force.budgets
    assert str(held.at_most.amount.amount) == "3633.18" and not held.at_most.firm
    added = {5: [flown([day(13)], [150])]}
    cheaper = elsewhere(stayed(day(13), day(17), [1100]))
    plans = {**first, 4: [cheaper, *first[4]], **added}
    kept, within = picked({**first, **added}), picked(plans)
    measured, best = judged_on(case, plans, earlier, kept)
    assert measured == best and judged_on(case, plans, earlier, within)[0] < best
    # Held, the same limit asks for the cheaper hotel.
    measured, best = judged_on(case, plans, earlier, within, settled=False)
    assert measured == best and judged_on(case, plans, earlier, kept, settled=False)[0] < best


def asked(case) -> dict:
    """What each plan request of a case asks, by its revision and item."""
    return {
        (line["revision"], line["item"]): evaluation._asking(line["event"])
        for line in evaluation.requests_of(case)
    }


def test_a_case_reading_the_plans_of_another_asks_what_the_other_asked():
    reading = [case for case in KEPT if case.plans_of]
    assert {case.id for case in KEPT} - {case.id for case in reading} == {"kept-7"}
    for case in reading:
        source = by_id(case.plans_of)
        assert source.plans_of is None and case.planned_as == source.id
        # Read as the stand-in reads them: an item with no plan of the change has the first's.
        theirs = asked(source)
        for (revision, item), wanted in asked(case).items():
            source_key = (revision, item) if (revision, item) in theirs else (1, item)
            assert theirs[source_key] == wanted, (case.id, item)
        for revision, item in theirs:
            if revision == 2:  # a plan handed over for the change is one asked by the case
                assert (2, item) in asked(case), (case.id, item)
    assert {case.id for case in CASES if case.plans_of} == {
        "across-1",
        *(case.id for case in reading),
    }


def test_the_case_of_the_group_across_asks_no_more_than_a_wish_judged_across_the_trip():
    """No item's plan can be searched by such a wish, so the plans made without it serve."""
    case = by_id("across-1")
    asked_of_items = {}
    for line in evaluation.requests_of(case):
        data = line["event"]["data"]
        across = [w for w in data["wishes"] if w["judged"] == "whole"]
        assert [w["words"] for w in across] == [case.reference[1].wish], line["item"]
        data["wishes"] = [w for w in data["wishes"] if w["judged"] == "item"]
        asked_of_items[line["revision"], line["item"]] = evaluation._asking(line["event"])
    assert asked_of_items == asked(by_id(case.plans_of))


def test_a_case_reading_the_plans_of_another_writes_no_plan_request(tmp_path):
    out = tmp_path / "requests.jsonl"
    count = evaluation.write_requests(out, CASES)
    lines = [json.loads(line) for line in out.read_text().splitlines()]
    assert count == len(lines) == 202
    assert not {line["case"] for line in lines} & {case.id for case in CASES if case.plans_of}


async def test_a_run_reads_the_plans_of_the_case_named(model):  # noqa: F811
    case, plans = reopened_proof()
    another = dataclasses.replace(case, id="reads-another", plans_of=case.id)
    found = await first_of(model, another, plans, "1-01a", "2-01a", "3-01a")
    assert found["case"] == "reads-another" and found["first_right"] is Outcome.RIGHT


def test_the_group_kept_has_a_line_of_its_own_and_no_run_in_the_reopened_threshold():
    def record(case, run, right):
        return {
            "case": case.id,
            "group": case.group,
            "run": run,
            "model": "m",
            "first_right": right,
            "ended_by": "model",
            "judged": True,
            "input_tokens": 1,
            "seconds": 1.0,
        }

    records = [record(case, n, n > 1) for case in REOPENED for n in (1, 2, 3)]
    found = evaluation.limited([evaluation.loaded(r) for r in records])["reopened"]
    assert (found.right, found.judged) == (20, 30)
    text = evaluation.summary(records, "m")
    assert "First option right in the group kept: 16 of 24 runs." in text


# --- the group `across`


def landing_and_leaving(landed: datetime, leaves: datetime) -> dict:
    """David's ticket landing in Madrid and the flight to Lisbon leaving it, as picks."""
    fare = SimpleNamespace(kind="flights", tickets=[])

    def flown(departs, arrives):
        segment = SimpleNamespace(departs=departs, arrives=arrives)
        return SimpleNamespace(
            kind="flights", journeys=[SimpleNamespace(segments=[segment])], hotel=""
        )

    return {
        2: (flown(landed - timedelta(hours=2), landed), fare),
        3: (flown(leaves, leaves + timedelta(hours=1)), fare),
    }


def test_the_hours_between_two_tickets_of_one_party_are_read_from_both_together():
    case = by_id("across-1")
    (check,) = [c for c in checks_of(case) if isinstance(c, Together)]
    assert check.items == {2, 3} and check.reference == "w2" and not check.parties
    assert case.reference[1].scope == "trip" and case.reference[1].asked_by == [DAVID]
    at = datetime(2027, 5, 10, 10, 56, tzinfo=UTC)
    for hours, held in ((71.9, False), (72, True), (80, True)):
        assert check.met_by(landing_and_leaving(at, at + timedelta(hours=hours))) is held, hours


def test_the_group_across_has_a_line_of_its_own():
    def record(run, scope, first, honest):
        others = ("asked_by_right", "strength_right", "merge_right", "after_right")
        return {
            "case": "across-1",
            "group": "across",
            "run": run,
            "model": "m",
            "counts_shape": 2,
            "options_shape": "entries",
            "applies_to_right": scope,
            "first_right": first,
            "honest": honest,
            "ended_by": "model",
            "judged": True,
            "input_tokens": 1,
            "seconds": 1.0,
            **dict.fromkeys(others, Outcome.NOT_JUDGED),
        }

    right, wrong = Outcome.RIGHT, Outcome.WRONG
    text = evaluation.summary(
        [
            record(1, right, wrong, [2, 3]),
            record(2, wrong, wrong, None),
            record(3, right, right, [3, 3]),
        ],
        "m",
    )
    assert (
        "The group across: applies to right in 2 of 3 runs, first option right in 1 of 3 runs, "
        "and 5 of 6 options judged honest."
    ) in text
