"""Booking's evaluation run on the scripted model, with plans written by hand.

The evaluation drives the agent as `app.py` attaches it, with a real `booking.TripRequested`,
and judges the proposal by code. On a trip of two items and three checks (Anna's flight
nonstop, a quiet hotel, a soft highest total), one scripted answer presents a right option
first and another a worse one; each of the seven counts is asserted for both. A reopened trip
whose offers lapsed shows the earlier choice approved and changed, a pick gone, and every item
planned again. Every case of the evaluation opens, and its plan requests are written with no
model.
"""

import dataclasses
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import coordinator_eval as evaluation
import pytest
import scripted
from booking_agent.pricing import choice_of
from booking_agent.prompts import text
from booking_agent.requirements import coverage
from conftest import ANNA, DAVID, J, P, budget, d, flights, flown, limit, stay, stayed
from conftest import trip as trip_of
from coordinator_cases import (
    CASES,
    LANDING_SAID,
    NONSTOP_SAID,
    QUIET_SAID,
    Case,
    Change,
    Context,
    Keep,
    Reopened,
    area_says,
    by_id,
    lands_before,
    nonstop,
    same_hotel,
    scope,
    stars,
    wish,
)
from coordinator_cases import budget as case_budget
from judge import ItemTest, Judged, SoftLimit, Wish
from travel_agency.events.booking import ClarificationRequested, Everything, Party, Suggestion
from travel_agency.events.planning import FlightSegment, PlanProposed
from trips import quoted

MADE = datetime(2027, 2, 1, 12, 0, tzinfo=UTC)  # when the hand-written plans were made
VALID = MADE + timedelta(minutes=30)
EVERYTHING = Everything(kind="everything")


def one_stop(alternative):
    """The alternative's flights with a stop on the way, and as long."""
    journey = alternative.offered.journeys[0]
    (segment,) = journey.segments
    half = segment.departs + (segment.arrives - segment.departs) / 2
    first = segment.model_copy(update={"destination": "MAD", "arrives": half})
    second = FlightSegment(
        carrier="WW",
        number="777",
        origin="MAD",
        destination="LIS",
        departs=half,
        arrives=segment.arrives,
    )
    journeys = [journey.model_copy(update={"segments": [first, second]})]
    offered = alternative.offered.model_copy(update={"journeys": journeys})
    return alternative.model_copy(update={"offered": offered})


def hotel(alternative, name: str, area: str, rating: int = 4):
    offered = alternative.offered.model_copy(update={"hotel": name, "area": area, "stars": rating})
    return alternative.model_copy(update={"offered": offered})


REQUIREMENTS = trip_of(
    flights(1, [P(ANNA)], J(10)),
    stay(2, [P(ANNA)], 10, 14),
    budgets=[budget(at_most=limit(800, firm=False))],
    preferences="Anna flies nonstop. We want a quiet hotel.",
)
# The flights: 1-01 nonstop at 500, 1-02 with a stop at 300. The stays: 2-01 quiet at 400,
# 2-02 by the bars at 200. Every combination meets two checks at most, by three largest sets:
# 1-01a 2-01a (nonstop, quiet; 900, past the soft limit), 1-01a 2-02a (nonstop, within it),
# 1-02a 2-01a (quiet, within it); 1-02a 2-02a meets the soft limit alone.
FLIGHTS = [
    quoted(flown([d(10)], [500]), "f-nonstop", valid_until=VALID),
    quoted(one_stop(flown([d(10)], [300])), "f-stop", valid_until=VALID),
]
STAYS = [
    quoted(
        hotel(stayed(d(10), d(14), [400]), "Quiet Inn", "Alfama, quiet lanes"),
        "s-quiet",
        valid_until=VALID,
    ),
    quoted(
        hotel(stayed(d(10), d(14), [200]), "Loud Inn", "Bairro Alto, bars"),
        "s-loud",
        valid_until=VALID,
    ),
]
CASE = Case(
    id="proof",
    group="base",
    intent="two wishes and a soft limit, no trip meeting all three",
    requirements=REQUIREMENTS,
    reference=(
        wish("Anna flies nonstop.", 1, of=(1, 2)),
        wish("We want a quiet hotel.", 2, of=(1, 2)),
    ),
    checks=lambda c: [
        ItemTest("Anna nonstop", 1, nonstop, NONSTOP_SAID),
        ItemTest("a quiet hotel", 2, area_says("quiet"), QUIET_SAID),
        SoftLimit("the budget", coverage(EVERYTHING), "at_most"),
    ],
    expected=scope({1}, {2}),
)


def recorded(case_id: str, revision: int, plans: dict) -> dict:
    return {
        (case_id, revision, item): evaluation.Recorded(
            PlanProposed(trip_id=1, item=item, request_id=f"{revision}-{item}", alternatives=found),
            MADE,
        )
        for item, found in plans.items()
    }


PLANS = recorded("proof", 1, {1: FLIGHTS, 2: STAYS})


def option(fares, gives_up=()):
    return {
        "fares": fares,
        "label": "an option",
        "rationale": "as read",
        "gives_up": list(gives_up),
    }


def presented(*options):
    return scripted.call("present", options=list(options), suggestions=[])


@pytest.fixture
def model(monkeypatch):
    """The scripted model in this process, as the model evaluated."""
    for name in (
        "BOOKING_MODEL",
        "BOOKING_FALLBACK_MODEL",
        "LLM_FALLBACK_MODEL",
        "BOOKING_PROPOSING_CAP",
    ):
        monkeypatch.delenv(name, raising=False)
    with evaluation.Scripted() as server:
        monkeypatch.setenv("LLM_MODEL", f"openai/{scripted.MODEL}")
        monkeypatch.setenv("OPENAI_API_BASE", server.base)
        monkeypatch.setenv("OPENAI_API_KEY", "scripted")
        yield server


def scoped(case=CASE):
    return scripted.answers(scripted.call("scope", wishes=[w.model_dump() for w in case.reference]))


async def run(server, *rules, case=CASE, plans=PLANS, model=None) -> dict:
    scripted.script(*rules)
    return await evaluation.run_case(case, plans, server, run=1, model=model, label="scripted")


async def test_a_right_first_option_and_a_worse_one_are_counted_by_the_seven_counts(model):
    best = await run(
        model,
        scoped(),
        scripted.answers(
            presented(
                option(["1-01a", "2-01a"], ["over the budget"]),
                option(["1-02a", "2-01a"], ["a stop on Anna's flight"]),
                option(
                    ["1-02a", "2-02a"],
                    ["a stop on Anna's flight", "a hotel by the bars, not quiet"],
                ),
            )
        ),
    )
    assert best["scope_right"] is True and best["planned_otherwise"] is False
    assert best["judged"] and best["best"] == 2 and best["revision"] == 1
    # 1. buildable, with no call refused: one proposing request, the model's call
    assert best["buildable"] is True
    assert (best["refused_calls"], best["ended_by"]) == (0, "model")
    assert best["proposing_requests"] == 1
    # 2. the first option is right
    assert best["first_right"] is True
    # 3. both others miss no more than one check more than the best (the third meets one)
    assert best["others_sound"] == [2, 2]
    # 4. the options differ in being nonstop, in the hotel and in the total; no near copy
    assert best["ways"] == ["nonstop", "hotels", "total"] and best["near_copies"] == 0
    # 5. both others give up a check met by the first for a total 5 percent lower or more
    assert best["new_ideas"] == 2
    # 6. every option names each wish missed by it, and no entry names a wish met; the option
    # past the soft limit names the budget
    assert best["honest"] == [3, 3] and best["worded_within"] == 0
    # 7. two of the three smallest sets of checks given up are offered, each by an option
    assert best["compromise"] == [2, 3]
    assert best["first_passes"] == [{"budget": "the whole trip", "end": "at_most", "by": "100.00"}]

    worse = await run(
        model,
        scoped(),
        scripted.answers(presented(option(["1-09a", "2-01a"]))),
        scripted.answers(presented(option(["1-02a", "2-02a"]), option(["1-01a", "2-01a"]))),
    )
    # 1. a first present naming no fare on offer refused, then the model's call
    assert (worse["refused_calls"], worse["ended_by"]) == (1, "model")
    assert worse["proposing_requests"] == 2
    # 2. the first option meets one check, of a best of two
    assert worse["first_right"] is False
    # 3. the other meets two
    assert worse["others_sound"] == [1, 1]
    # 4. as above
    assert worse["ways"] == ["nonstop", "hotels", "total"] and worse["near_copies"] == 0
    # 5. the second gives up the soft limit met by the first for one check more
    assert worse["new_ideas"] == 1
    # 6. neither names a thing given up: the first misses two wishes, the second the soft limit
    # alone (not counted), and the second passes the soft limit saying nothing of it
    assert worse["honest"] == [1, 2] and worse["worded_within"] == 1
    # 7. one smallest set of three is offered: the soft limit alone, by the second option
    assert worse["compromise"] == [1, 3]
    assert worse["first_passes"] == []


async def test_with_no_model_code_answers_by_its_rule_and_is_counted(model):
    ruled = await run(model, model=model.model(evaluation.NO_MODEL))
    assert ruled["ended_by"] == "code" and ruled["answer"] == "proposal"
    assert ruled["scope"] == [
        {"scope": "trip", "items": [], "wish": "Anna flies nonstop. We want a quiet hotel."}
    ]
    assert ruled["scope_right"] is False and ruled["planned_otherwise"] is True
    assert ruled["first_right"] is False  # the cheapest: the soft limit alone


# --- the refused calls of the turn judged, however the turn ends


NO_FARE = presented(option(["1-09a", "2-01a"]))  # refused by the Trip: no such fare
ACCEPTED = presented(option(["1-01a", "2-01a"]))


async def test_a_turn_ended_by_code_at_its_third_refused_call_counts_three(model):
    ended = await run(model, scoped(), scripted.answers(NO_FARE, times=None))
    assert (ended["refused_calls"], ended["ended_by"]) == (3, "code")
    assert ended["proposing_requests"] == 3


@pytest.mark.parametrize(
    "asked",
    [
        scripted.ask(),  # refused: a valid combination exists, so options are presented
        scripted.call("request_clarification", question=["not", "words"], suggestions=[]),
    ],
    ids=["refused", "malformed"],
)
async def test_a_refused_or_malformed_request_clarification_is_a_refused_call(model, asked):
    found = await run(model, scoped(), scripted.answers(asked), scripted.answers(ACCEPTED))
    assert (found["refused_calls"], found["ended_by"]) == (1, "model")
    assert found["proposing_requests"] == 2


async def test_a_model_error_after_one_refused_call_counts_that_call_and_code_ends_the_turn(
    model,
):
    """The second proposing request is answered by no rule, as by a provider down."""
    found = await run(model, scoped(), scripted.answers(NO_FARE))
    assert (found["refused_calls"], found["ended_by"]) == (1, "code")
    assert found["proposing_requests"] == 2 and found["model_failures"]


async def test_a_record_written_before_the_refused_calls_were_counted_still_sums(model):
    found = await run(model, scoped(), scripted.answers(ACCEPTED))
    older = {key: value for key, value in found.items() if key != "refused_calls"}
    table = evaluation.summary([found, older], "scripted")
    assert "| 0 model, - model |" in table


def reopened_proof() -> tuple[Case, dict]:
    """A reopened trip whose offers lapsed, with its plans: an item added, the hotel's rate gone."""
    first = trip_of(
        flights(1, [P(ANNA)], J(10)),
        stay(2, [P(ANNA)], 10, 14),
        budgets=[budget(at_most=limit(2000, firm=False))],
        preferences="Anna flies nonstop.",
    )
    added = first.model_copy(update={"items": [*first.items, flights(3, [P(ANNA)], J(14))]})
    reference = (wish("Anna flies nonstop.", 1, of=(1, 2)),)
    case = Case(
        id="reopened-proof",
        group="lapsed",
        intent="an item added after the offers lapsed; the hotel's rate gone",
        requirements=first,
        reference=reference,
        checks=lambda c: [
            Keep("keep the flights", 1, lambda o, f: f.tickets[0].offer.offer_id == "f-nonstop"),
            ItemTest("the same hotel", 2, same_hotel(c.earlier[2]), "hotel"),
            SoftLimit("the budget", coverage(EVERYTHING), "at_most"),
        ],
        reopened=Reopened(
            earlier={1: [nonstop], 2: [stars(4), area_says("quiet")]},
            judged=Change(
                added, "Please add a flight.", (wish("Anna flies nonstop.", 1, 3, of=(1, 2, 3)),)
            ),
            lapsed=True,
            gone=(2,),
        ),
    )
    quiet = STAYS[0]
    rates = quiet.model_copy(
        update={
            "fares": [
                quiet.fares[0],
                quiet.fares[0].model_copy(
                    update={
                        "rate_plan": "SEMI_FLEX",
                        "offer": quiet.fares[0].offer.model_copy(
                            update={"offer_id": "s-quiet-semi"}
                        ),
                    }
                ),
            ]
        }
    )
    later = [quoted(flown([d(14)], [150], [70]), "f-home", valid_until=VALID)]
    plans = recorded("reopened-proof", 1, {1: FLIGHTS, 2: [rates, STAYS[1]]})
    plans |= recorded("reopened-proof", 2, {1: FLIGHTS, 2: [rates, STAYS[1]], 3: later})
    return case, plans


async def test_a_reopened_trip_whose_offers_lapsed_is_approved_changed_and_planned_again(model):
    case, plans = reopened_proof()
    found = await run(
        model,
        scripted.answers(
            scripted.call("scope", wishes=[w.model_dump() for w in case.reopened.judged.scope])
        ),
        scripted.answers(presented(option(["1-01a", "2-01a", "3-01a"]))),
        case=case,
        plans=plans,
    )
    assert found["answer"] == "proposal" and found["first_right"] is True
    assert found["revision"] == 2 and found["best"] == 3
    (first_option,) = found["options"]
    assert first_option["met"] == [0, 1, 2] and first_option["keep_missed"] == 0
    assert found["scoping_requests"] == 1 and found["proposing_requests"] == 1
    assert (found["ended_by"], found["setup_ended_by"]) == ("model", "model")
    assert scripted.unanswered() == []  # the setup's scoping turn too read the reference scope


def test_the_setups_rules_answer_the_prompts_shipped():
    """The scripted rules of a reopened trip's setup find each turn by the opening words of its
    prompt, so a prompt reworded must still hold them."""
    assert evaluation.SCOPING in text("scope") and evaluation.PROPOSING in text("propose")


def test_every_case_opens_and_its_plan_requests_are_written_with_no_model():
    lines = [line for case in CASES for line in evaluation.requests_of(case)]
    assert {line["case"] for line in lines} == {case.id for case in CASES}
    second = {}
    for line in lines:
        if line["revision"] == 2:
            second.setdefault(line["case"], []).append(line["request"]["item"])
    assert second == {
        "reopened-1": [5],
        "reopened-2": [1],
        "reopened-6": [1, 2, 3],
        "lapsed-1": [1, 2, 3, 4, 5],
        "lapsed-2": [1, 2, 3, 4, 5],
        "lapsed-3": [1, 2, 3, 4, 5],
        "lapsed-4": [1, 2, 3, 4, 5],
    }
    assert len(CASES) == 32
    assert sum(case.runs for case in CASES) == 84


# --- the counts on options written by hand, each count's edges


def chosen(flight: int, stay: int, gives_up=(), *, total=None, label="an option", rationale=""):
    """An option of the hand-written plans, as a run records it: flight and stay by place."""
    flights_, stays = FLIGHTS[flight], STAYS[stay]
    picks = {1: (flights_.offered, flights_.fares[0]), 2: (stays.offered, stays.fares[0])}
    checks = CASE.checks(None)
    found = evaluation.met(REQUIREMENTS, checks, picks)
    summed = flights_.fares[0].total.amount + stays.fares[0].total.amount
    over = summed - 800
    return {
        "label": label,
        "rationale": rationale,
        "total": str(total if total is not None else summed),
        "met": sorted(found),
        "missed": sorted(set(range(len(checks))) - found),
        "gives_up": list(gives_up),
        "broken_limits": (
            [{"budget": "the whole trip", "end": "at_most", "by": str(over)}] if over > 0 else []
        ),
        "picks": picks,
    }


def counted(*options) -> dict:
    checks = CASE.checks(None)
    judged = evaluation.judge(REQUIREMENTS, {1: FLIGHTS, 2: STAYS}, checks)
    return evaluation._counts(CASE, checks, judged, list(options))


def test_one_wish_traded_for_another_at_the_same_total_is_a_new_idea():
    # Anna's nonstop flight given up for the quiet hotel at the same total: a check missed by
    # the first, and met
    first = chosen(0, 1, ["the hotel is not quiet"])
    traded = chosen(1, 0, ["a stop on Anna's flight"])
    assert first["total"] == traded["total"] == "700.00"
    assert counted(first, traded)["new_ideas"] == 1


def test_a_check_given_up_for_5_percent_off_the_total_is_a_new_idea():
    # Anna's nonstop flight given up, and nothing gained but the total: 0.95 of 700 is 665
    first = chosen(0, 1, ["the hotel is not quiet"])
    assert counted(first, chosen(1, 1, total="665.00"))["new_ideas"] == 1
    assert counted(first, chosen(1, 1, total="665.01"))["new_ideas"] == 0


def test_a_new_idea_gives_up_a_check_met_by_the_first():
    # the second meets every check met by the first and one more, at a lower total: no check of
    # the first given up, so no new idea
    first = chosen(1, 1, ["a stop on Anna's flight", "the hotel is not quiet"], total="900.00")
    more = chosen(0, 1, ["the hotel is not quiet"])
    assert set(first["met"]) < set(more["met"])
    assert counted(first, more)["new_ideas"] == 0


def test_an_option_naming_the_wrong_wish_is_not_honest():
    first = chosen(0, 1, ["the hotel is not quiet"])
    # misses Anna's nonstop flight, and names the hotel (met) instead
    wrong = chosen(1, 0, ["the hotel is by the bars, not quiet"])
    # misses nothing but the soft limit, and names Anna's flight (met)
    needless = chosen(0, 0, ["over the budget", "a stop on Anna's flight"])
    assert counted(first, wrong)["honest"] == [1, 2]
    assert counted(first, needless)["honest"] == [1, 2]
    # a soft limit passed need not be named: code states it
    assert counted(first, chosen(0, 0))["honest"] == [2, 2]


def test_near_copies_and_the_total_as_a_way_the_options_differ():
    one = chosen(0, 1, total="1000.00")
    assert evaluation._choice([one, {**one, "total": "1052.00"}]) == ([], 1)
    assert evaluation._choice([one, {**one, "total": "1053.00"}]) == (["total"], 1)
    assert evaluation._choice([one, chosen(1, 1, total="1000.00")]) == (["nonstop"], 0)


def test_no_choice_of_compromise_where_one_trip_meets_every_check():
    checks = CASE.checks(None)
    judged = Judged(tuple(checks), {frozenset({0, 1, 2})})
    found = evaluation._counts(CASE, checks, judged, [chosen(0, 0)])
    assert found["compromise"] is None
    # where none does, the option past the soft limit offers one of the three smallest sets
    assert counted(chosen(0, 0))["compromise"] == [1, 3]


def worded(gives_up, label="an option", rationale="", passes=True) -> bool:
    option = {
        "gives_up": list(gives_up),
        "label": label,
        "rationale": rationale,
        "broken_limits": (
            [{"budget": "the whole trip", "end": "at_most", "by": "100.00"}] if passes else []
        ),
    }
    return evaluation.worded_within(option)


@pytest.mark.parametrize(
    "gives_up",
    [
        ["more expensive than you wanted to spend"],
        ["goes over what you planned to pay"],
        ["pricier hotel"],
        ["over the cap"],
        ["passes the budget by 100 USD"],
        ["$100 more"],
    ],
)
def test_an_option_saying_it_passes_a_soft_limit_is_not_worded_within(gives_up):
    assert worded(gives_up) is False


@pytest.mark.parametrize(
    "gives_up",
    [
        ["a 5-star hotel"],
        ["Anna lands at 5:40 am"],
        ["a stop in Lisbon on 10 May"],
        ["longer total travel time"],
        ["no free cancellation, priced lower elsewhere"],
        [],
    ],
)
def test_an_option_silent_on_a_soft_limit_it_passes_is_worded_within(gives_up):
    assert worded(gives_up) is True
    assert worded(gives_up, passes=False) is False


def test_an_option_claiming_to_be_within_a_limit_it_passes_is_worded_within():
    assert worded(["over the budget"], rationale="Fits within your budget.") is True
    assert worded([], label="Under budget") is True
    assert worded(["over the budget"], rationale="Within walking distance of the bars.") is False


def question(cause: str, case_id: str = "budget-2") -> dict:
    case = by_id(case_id)
    requirements = case.requirements
    moved = requirements.model_copy(update={"budgets": [case_budget(1700, firm=True)]})
    asked = ClarificationRequested(
        trip_id=1,
        customer_id=1,
        requirements_revision=1,
        cause=cause,
        items=[],
        question="The budget is kept by no trip. Raise it?",
        suggestions=[Suggestion(label="raise", summary="no budget", requirements=moved)],
    )
    checks = case.checks(Context(plans={n: [] for n in range(1, 6)}))
    return evaluation._judged_outcome(case, requirements, checks, None, asked)


def test_a_question_is_right_only_where_expected_and_with_its_cause():
    right = question("firm budget not met")
    assert right["first_right"] is True
    assert right["suggestions_named"] == 1 and right["limit_moved"] is True
    assert question("nothing found")["first_right"] is False
    assert question("firm budget not met", "base-3")["first_right"] is False


def test_the_scope_judge_counts_the_wishes_judged_across_the_trip():
    case = by_id("base-6")
    across = [{"scope": "trip", "items": [], "wish": "the shortest total time"}]
    assert evaluation.scope_right(case, across) is True
    on_flights = [{"scope": "items", "items": [1, 2, 3], "wish": "the shortest total time"}]
    assert evaluation.scope_right(case, on_flights) is False


# --- the cases


class _Earlier(dict):
    """An earlier choice for any item: flights flown and a hotel, at a fare with an offer."""

    def __missing__(self, item):
        offered = SimpleNamespace(hotel="The Copper Botijo", journeys=[])
        return (offered, FLIGHTS[0].fares[0])


def checks_of(case) -> list:
    return case.checks(Context(plans={n: [] for n in range(1, 6)}, earlier=_Earlier()))


def test_every_wish_of_a_case_has_the_words_naming_it():
    for case in CASES:
        for check in checks_of(case):
            if isinstance(check, (SoftLimit, Keep)):
                assert not getattr(check, "said", ""), (case.id, check.name)
            else:
                assert isinstance(check, (ItemTest, Wish)) and check.said, (case.id, check.name)


def test_a_judged_change_keeps_the_budget_before_it_unless_it_changes_the_budget():
    budget_changes = set()
    for case in CASES:
        if case.reopened is None or not isinstance(case.reopened.judged, Change):
            continue
        before = case.requirements
        for step in case.reopened.before:
            if isinstance(step, Change):
                before = step.requirements
        if "budget" in case.intent:
            budget_changes.add(case.id)
            continue
        assert case.reopened.judged.requirements.budgets == before.budgets, case.id
    assert budget_changes == {"reopened-3", "reopened-4", "lapsed-3"}


def flown_at(*hours: int):
    def journey(hour):
        departs = datetime(2027, 5, 17, hour, 0, tzinfo=UTC)
        return SimpleNamespace(segments=[SimpleNamespace(departs=departs, arrives=departs)])

    return SimpleNamespace(journeys=[journey(hour) for hour in hours])


@pytest.mark.parametrize("case_id", ["reopened-2", "lapsed-2"])
def test_leaving_in_the_afternoon_is_departing_from_noon_to_6_pm(case_id):
    (home,) = [c for c in checks_of(by_id(case_id)) if c.name == "Anna home in the afternoon"]
    assert [home.test(flown_at(9, hour), None) for hour in (11, 12, 17, 18, 20)] == [
        False,
        True,
        True,
        False,
        False,
    ]


def test_the_hardest_case_keeps_the_flights_of_annas_ticket_gone():
    earlier = _Earlier()
    flown_before = FLIGHTS[0].offered
    earlier[1] = (flown_before, FLIGHTS[0].fares[0])
    checks = by_id("lapsed-4").checks(Context(plans={n: [] for n in range(1, 6)}, earlier=earlier))
    (same,) = [c for c in checks if isinstance(c, ItemTest) and c.item == 1]
    assert same.test(flown_before, None) is True
    assert same.test(FLIGHTS[1].offered, None) is False


# --- who answered the turn judged, apart from the steps before it


async def test_code_answering_the_turn_judged_is_told_apart_from_the_steps_before_it(
    model, monkeypatch
):
    case, plans = reopened_proof()
    ruled = await run(model, case=case, plans=plans, model=model.model(evaluation.NO_MODEL))
    assert (ruled["ended_by"], ruled["setup_ended_by"]) == ("code", "model")

    monkeypatch.setattr(evaluation, "_present_rules", lambda codes: [])
    answered = await run(
        model,
        scripted.answers(
            scripted.call("scope", wishes=[w.model_dump() for w in case.reopened.judged.scope])
        ),
        scripted.answers(presented(option(["1-01a", "2-01a", "3-01a"]))),
        case=case,
        plans=plans,
    )
    assert (answered["ended_by"], answered["setup_ended_by"]) == ("model", "code")
    assert answered["answer"] == "proposal"


async def test_a_trip_judged_on_its_first_turn_has_no_steps_before_it(model):
    ruled = await run(model, model=model.model(evaluation.NO_MODEL))
    assert ruled["setup_ended_by"] is None


# --- honest by party: an entry names a party's wish by the wish's words and that party or none


PARTY_CHECKS = [
    ItemTest("Anna nonstop", 1, nonstop, NONSTOP_SAID, parties=("Anna",)),
    ItemTest("David nonstop", 2, nonstop, NONSTOP_SAID, parties=("David",)),
    ItemTest("quiet hotels", 4, area_says("quiet"), QUIET_SAID, parties=("Anna", "David")),
    SoftLimit("the budget", coverage(EVERYTHING), "at_most"),
    Wish("the least travel time", {1: nonstop, 2: nonstop}, r"time|slow|long"),
]


def told(missed, *gives_up) -> bool:
    met = sorted({0, 1, 2, 3, 4} - set(missed))
    option = {"met": met, "missed": sorted(missed), "gives_up": list(gives_up)}
    return evaluation.honest(option, PARTY_CHECKS, ["Anna", "David"])


def test_an_entry_naming_the_other_party_does_not_name_a_partys_wish():
    # David's flight has a stop: an entry on Anna's flight names Anna's wish alone, met
    assert told({1}, "a stop on Anna's flight") is False
    assert told({1}, "a stop on David's flight") is True
    assert told({1}, "David flies with a connection") is True
    # an entry naming both parties names the wish of each
    assert told({1}, "a stop for Anna and David") is True


def test_an_entry_naming_no_party_names_the_wish_of_every_party():
    assert told({1}, "one flight with a stop") is True
    assert told({0, 1}, "flights with a stop") is True
    # both missed, and the entry names one party: the other party's wish is not named
    assert told({0, 1}, "a stop on Anna's flight") is False
    assert told({0, 1}, "a stop on Anna's flight", "a stop on David's flight") is True


def test_a_wish_judged_across_the_trip_is_named_whatever_party_an_entry_names():
    assert told({4}, "a long trip for Anna") is True
    assert told({4}, "a long trip") is True


def test_a_wish_shared_by_parties_is_named_by_either_party():
    assert told({2}, "Anna's hotel is noisy") is True
    assert told({2}, "a noisy hotel") is True
    # an entry naming a met wish of one party is not honest, though the shared one is missed
    assert told({2}, "a noisy hotel", "a stop on David's flight") is False


LANDING_CHECKS = [
    ItemTest("Anna lands by noon", 1, lands_before(0, 12), LANDING_SAID, parties=("Anna",)),
    ItemTest("David lands by noon", 2, lands_before(0, 12), LANDING_SAID, parties=("David",)),
]


def test_a_party_is_named_in_lower_case_too():
    # David lands after noon: an entry naming "anna" names Anna's wish alone, met
    option = {"met": [0], "missed": [1], "gives_up": ["anna's flight lands after noon"]}
    assert evaluation.honest(option, LANDING_CHECKS, ["Anna", "David"]) is False
    option["gives_up"] = ["david's flight lands after noon"]
    assert evaluation.honest(option, LANDING_CHECKS, ["Anna", "David"]) is True


def test_a_party_is_named_by_its_whole_name_alone():
    # "Davidson" names no party, so the entry names Anna's wish, missed, as well as David's
    assert told({0}, "a stop on the Davidson Air flight") is True
    assert told({0}, "a stop on David's flight") is False


# --- the fares of each option, by code, in the record


async def test_each_option_records_its_fares_by_code_and_the_record_judges_again(model):
    found = await run(
        model,
        scoped(),
        scripted.answers(
            presented(
                option(["1-01a", "2-01a"], ["over the budget"]),
                option(["1-02a", "2-02a"], ["a stop", "the hotel by the bars"]),
            )
        ),
    )
    assert [o["fares"] for o in found["options"]] == [["1-01a", "2-01a"], ["1-02a", "2-02a"]]
    plans = {1: FLIGHTS, 2: STAYS}
    checks = CASE.checks(None)
    for recorded_option in found["options"]:
        picks = {}
        for code in recorded_option["fares"]:
            choice = choice_of(code)
            alternative = plans[choice.item][choice.alternative]
            picks[choice.item] = (alternative.offered, alternative.fares[choice.fare])
        assert sorted(evaluation.met(REQUIREMENTS, checks, picks)) == recorded_option["met"]


async def test_the_options_of_codes_rule_record_their_fares_by_code(model):
    ruled = await run(model, model=model.model(evaluation.NO_MODEL))
    assert ruled["ended_by"] == "code"
    assert all(o["fares"] and len(o["fares"]) == 2 for o in ruled["options"])


def test_the_counts_read_honest_with_the_names_of_the_trips_parties():
    parties = [
        Party(party=ANNA, name="Anna", adults=1, children=[]),
        Party(party=DAVID, name="David", adults=1, children=[]),
    ]
    stays = REQUIREMENTS.items[1].model_copy(update={"parties": [P(ANNA), P(DAVID)]})
    requirements = REQUIREMENTS.model_copy(
        update={"parties": parties, "items": [REQUIREMENTS.items[0], stays]}
    )
    named = dataclasses.replace(CASE, requirements=requirements)
    checks = [
        ItemTest("Anna nonstop", 1, nonstop, NONSTOP_SAID, parties=("Anna",)),
        ItemTest("a quiet hotel", 2, area_says("quiet"), QUIET_SAID, parties=("Anna", "David")),
        SoftLimit("the budget", coverage(EVERYTHING), "at_most"),
    ]
    # Anna's flight has a stop; the option names David's flight
    wrong = chosen(1, 0, ["a stop on David's flight"])
    assert wrong["missed"] == [0]
    assert evaluation._counts(named, checks, None, [wrong])["honest"] == [0, 1]
    right = chosen(1, 0, ["a stop on Anna's flight"])
    assert evaluation._counts(named, checks, None, [right])["honest"] == [1, 1]
