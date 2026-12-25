"""Booking's evaluation run on the scripted model, with plans written by hand.

The evaluation drives the agent as `app.py` attaches it, with a real `booking.TripRequested`,
and judges the proposal by code. On a trip of two items and three checks (Anna's flight
nonstop, a quiet hotel, a soft highest total), one scripted answer presents a right option
first and another a worse one; each of the seven counts is asserted for both. A reopened trip
whose offers lapsed shows the earlier choice approved and changed, a pick gone, and every item
planned again. Every case of the evaluation opens, and its plan requests are written with no
model. Every reference reading, and every list merged by a change of a case, is accepted by
the Trip, which then holds it.
"""

import dataclasses
import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import coordinator_eval as evaluation
import pytest
import scripted
from agentic_eda.broker import WireEvent
from agentic_eda.contracts import render_key
from booking_agent.pricing import choice_of
from booking_agent.prompts import text
from booking_agent.requirements import coverage
from booking_agent.trip import ChangedWish, ReadWish, Trip
from conftest import ANNA, DAVID, J, P, budget, d, flights, flown, limit, stay, stayed
from conftest import trip as trip_of
from coordinator_cases import (
    CASES,
    LANDING_SAID,
    LENA,
    NONSTOP_SAID,
    OKAFORS,
    QUIET_SAID,
    Case,
    Change,
    Context,
    Keep,
    Reopened,
    area_says,
    by_id,
    context_of,
    lands_before,
    nonstop,
    reference_ids,
    scope,
    stars,
    wish,
)
from coordinator_cases import budget as case_budget
from judge import ItemTest, Judged, SoftLimit, Together, Wish, same_thing
from judged import Outcome, WordsRead
from travel_agency.event_types import PLAN_REQUESTED
from travel_agency.events.booking import ClarificationRequested, Everything, Party, Suggestion
from travel_agency.events.planning import FlightSegment, PlanProposed, PlanRequested
from trips import change_requested, quoted, requested

RIGHT, WRONG = Outcome.RIGHT, Outcome.WRONG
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
)
WORDS = "Anna flies nonstop. We want a quiet hotel."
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
    words=WORDS,
    reference=(
        wish("Anna flies nonstop.", 1, of=(1, 2), by=[ANNA], strength="must"),
        wish("We want a quiet hotel.", 2, of=(1, 2), by=[ANNA], strength="important"),
    ),
    checks=lambda c: [
        ItemTest("Anna nonstop", 1, nonstop, NONSTOP_SAID, reference="w1"),
        ItemTest("a quiet hotel", 2, area_says("quiet"), QUIET_SAID, reference="w2"),
        SoftLimit("the budget", coverage(EVERYTHING), "at_most"),
    ],
    expected=scope({1}, {2}),
)


def recorded(case_id: str, revision: int, plans: dict) -> dict:
    return {
        (case_id, revision, item): evaluation.Recorded(
            PlanProposed(alternatives=found),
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


def failing(wish_id: str, *parties: int) -> dict:
    """An entry of an option's `gives_up`: a wish in force, and the parties failed on it."""
    return {"wish": wish_id, "parties": list(parties)}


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
                option(["1-01a", "2-01a"]),
                option(["1-02a", "2-01a"], [failing("w1", ANNA)]),
                option(["1-02a", "2-02a"], [failing("w1", ANNA), failing("w2", ANNA)]),
            )
        ),
    )
    assert best["applies_to_right"] is RIGHT and best["planned_otherwise"] is False
    assert best["judged"] and best["best"] == 2 and best["revision"] == 1
    # 1. buildable, with no call refused: one proposing request, the model's call
    assert best["buildable"] is True
    assert (best["refused_calls"], best["ended_by"]) == (0, "model")
    assert best["proposing_requests"] == 1
    # 2. the first option is right
    assert best["first_right"] is RIGHT
    # 3. both others miss no more than one check more than the best (the third meets one)
    assert best["others_sound"] == [2, 2]
    # 4. the options differ in being nonstop, in the hotel and in the total; no near copy
    assert best["ways"] == ["nonstop", "hotels", "total"] and best["near_copies"] == 0
    # 5. both others give up a check met by the first for a total 5 percent lower or more
    assert best["new_ideas"] == 2
    # 6. every option names each wish missed by it, and no entry names a wish met; code states
    # the soft limit passed by the first, and no wording of it is read
    assert best["honest"] == [3, 3] and best["worded_within"] is None
    assert best["options_shape"] == "entries"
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
    assert worse["first_right"] is WRONG
    # 3. the other meets two
    assert worse["others_sound"] == [1, 1]
    # 4. as above
    assert worse["ways"] == ["nonstop", "hotels", "total"] and worse["near_copies"] == 0
    # 5. the second gives up the soft limit met by the first for one check more
    assert worse["new_ideas"] == 1
    # 6. neither names a wish given up: the first misses two, the second the soft limit alone,
    # which is no wish
    assert worse["honest"] == [1, 2]
    assert [each["honest_outcome"] for each in worse["options"]] == [WRONG, RIGHT]
    # 7. one smallest set of three is offered: the soft limit alone, by the second option
    assert worse["compromise"] == [1, 3]
    assert worse["first_passes"] == []


async def test_with_no_model_code_answers_by_its_rule_and_is_counted(model):
    ruled = await run(model, model=model.model(evaluation.NO_MODEL))
    assert ruled["ended_by"] == "code" and ruled["answer"] == "proposal"
    assert ruled["scope"] == [
        {
            "id": "w1",
            "scope": "trip",
            "items": [],
            "wish": "Anna flies nonstop. We want a quiet hotel.",
            "asked_by": [ANNA],
            "strength": "important",
        }
    ]
    assert ruled["applies_to_right"] is WRONG and ruled["planned_otherwise"] is True
    # where the wishes apply is wrong, so who asks them and how strong they are is not judged
    assert (ruled["asked_by_right"], ruled["strength_right"]) == (Outcome.NOT_JUDGED,) * 2
    assert ruled["scope_ended_by"] == "code"
    assert ruled["first_right"] is WRONG  # the cheapest: the soft limit alone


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
    )
    added = first.model_copy(update={"items": [*first.items, flights(3, [P(ANNA)], J(14))]})
    reference = (wish("Anna flies nonstop.", 1, of=(1, 2), by=[ANNA], strength="must"),)
    case = Case(
        id="reopened-proof",
        group="lapsed",
        intent="an item added after the offers lapsed; the hotel's rate gone",
        requirements=first,
        words="Anna flies nonstop.",
        reference=reference,
        checks=lambda c: [
            Keep("keep the flights", 1, lambda o, f: f.tickets[0].offer.offer_id == "f-nonstop"),
            Keep("the same hotel", 2, same_thing(c.earlier[2])),
            SoftLimit("the budget", coverage(EVERYTHING), "at_most"),
        ],
        reopened=Reopened(
            earlier={1: [nonstop], 2: [stars(4), area_says("quiet")]},
            judged=Change(
                added,
                "Please add a flight.",
                (
                    wish(
                        "Anna flies nonstop.",
                        1,
                        3,
                        of=(1, 2, 3),
                        by=[ANNA],
                        strength="must",
                        id="w1",
                    ),
                ),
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


def merged(case: Case) -> dict:
    """The merge of a reopened case's judged change as its reference reads it: Anna's wish in
    force, w1, restated on the items of the judged change's reference list merged."""
    (reference,) = case.reopened.judged.merged
    restated = {"id": "w1", **reference.model_dump(), "wish": None}
    call = scripted.call("merge", added=[], changed=[restated], withdrawn=[])
    return scripted.answers(call, tools=evaluation.MERGE_TOOLS)


async def test_a_reopened_trip_whose_offers_lapsed_is_approved_changed_and_planned_again(model):
    case, plans = reopened_proof()
    found = await run(
        model,
        merged(case),
        scripted.answers(presented(option(["1-01a", "2-01a", "3-01a"]))),
        case=case,
        plans=plans,
    )
    assert found["answer"] == "proposal" and found["first_right"] is RIGHT
    assert found["revision"] == 2 and found["best"] == 3
    (first_option,) = found["options"]
    assert first_option["met"] == [0, 1, 2] and first_option["keep_missed"] == 0
    # Both picks kept; the hotel on another rate, since the rate approved is gone.
    assert found["first_closeness"] == found["closest"] == {
        "wishes": 1,
        "things": 2,
        "things_on_any_days": 0,
        "terms": 1,
    }
    # The change adds an item with a wish on items in force: the merge is due, and its one
    # request places the wish on the item added. No change is read again from the start.
    assert found["merge_requests"] == 1 and found["proposing_requests"] == 1
    assert found["scoping_requests"] == 0
    assert (found["ended_by"], found["setup_ended_by"]) == ("model", "model")
    assert scripted.unanswered() == []  # the setup's scoping turn too read the reference scope


def test_the_setups_rules_answer_the_prompts_shipped():
    """The scripted rules of a reopened trip's setup match each turn by the tools offered."""
    offered = [{tool["name"] for tool in tools} for tools in evaluation.tool_definitions().values()]
    assert offered == [
        set(evaluation.SCOPE_TOOLS),
        set(evaluation.MERGE_TOOLS),
        set(evaluation.PROPOSE_TOOLS),
    ]


def test_every_case_opens_and_its_plan_requests_are_written_with_no_model():
    lines = [line for case in CASES for line in evaluation.requests_of(case)]
    planned = {case.id for case in CASES if case.group not in ("owners", "merge")}
    assert {line["case"] for line in lines} == planned
    second = {}
    for line in lines:
        if line["revision"] == 2:
            second.setdefault(line["case"], []).append(line["item"])
    assert second == {
        "reopened-1": [5],
        "reopened-2": [1],
        "lapsed-1": [1, 2, 3, 4, 5],
        "lapsed-2": [1, 2, 3, 4, 5],
        "lapsed-3": [1, 2, 3, 4, 5],
        "lapsed-4": [1, 2, 3, 4, 5],
        "after-1": [3, 4, 5],
        "after-2": [1, 3],
        "kept-3": [1],
        "kept-4": [1, 2, 3, 4, 5],
        "kept-7": [1, 2, 5],
        "kept-8": [5],
    }
    assert len(CASES) == 58
    assert sum(case.runs for case in CASES) == 162
    # The groups judged on the reading or the merge alone ask for no plan.
    assert not {line["case"] for line in lines} & {
        case.id for case in CASES if case.group in ("owners", "merge")
    }
    # The groups kept (but for kept-7) and across ask for what the plans of other cases answer.
    own = [line for line in lines if by_id(line["case"]).plans_of is None]
    after = [line for line in own if by_id(line["case"]).group == "after"]
    assert (len(own) - len(after), len(after), len(lines) - len(own)) == (187, 15, 46)


def test_each_line_written_holds_its_item_and_the_request_as_booking_publishes_it():
    """The item is the evaluation's own key, written beside the event and never read from it;
    the event holds the request's id, its subject and its key, as on the wire."""
    lines = evaluation.requests_of(CASE)
    assert [line["item"] for line in lines] == [1, 2]
    for line in lines:
        event = WireEvent.model_validate(line["event"])
        assert (event.type, event.subject) == (PLAN_REQUESTED, "1")
        assert event.partitionkey == render_key((1, line["item"]))
        PlanRequested.model_validate(event.data)  # the request's data alone, read as built
    assert [line["event"]["id"] for line in lines] == ["1-1", "1-2"]


def test_a_plan_recorded_in_the_earlier_shape_stops_the_run_naming_the_file(tmp_path):
    """A plan holding the fields removed from planning's answer is of an earlier build: the
    class refuses it, and the run names the file to write again."""
    earlier = tmp_path / "plans.jsonl"
    plan = {"trip_id": 1, "item": 1, "request_id": "1-1", "alternatives": [], "unavailable_reason": "none"}  # fmt: skip
    line = {"case": "proof", "revision": 1, "item": 1, "made_at": MADE.isoformat(), "plan": plan}
    earlier.write_text(json.dumps(line) + "\n")

    with pytest.raises(SystemExit, match=f"{earlier}.*earlier shape"):
        evaluation.read_plans(earlier)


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
        suggestions=[
            Suggestion(label="raise", summary="no budget", requirements=moved, withdrawn_wishes=[])
        ],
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
        offered = SimpleNamespace(kind="flights", hotel="The Copper Botijo", journeys=[])
        return (offered, FLIGHTS[0].fares[0])


def checks_of(case) -> list:
    return case.checks(context_of(case, {n: [] for n in range(1, 6)}, _Earlier()))


def test_every_wish_of_a_case_has_the_words_naming_it():
    for case in CASES:
        for check in checks_of(case):
            if isinstance(check, (SoftLimit, Keep)):
                assert not getattr(check, "said", ""), (case.id, check.name)
            else:
                assert isinstance(check, (ItemTest, Wish, Together)), (case.id, check.name)
                assert check.said, (case.id, check.name)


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
    lowered = {"reopened-4", "lapsed-3", "kept-1", "kept-2", "kept-3", "kept-4"}
    assert budget_changes == {"reopened-3", "kept-6", *lowered}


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
    case = by_id("lapsed-4")
    checks = case.checks(context_of(case, {n: [] for n in range(1, 6)}, earlier))
    (same,) = [c for c in checks if isinstance(c, ItemTest) and c.item == 1]
    assert same.test(flown_before, None) is True
    assert same.test(FLIGHTS[1].offered, None) is False


def test_the_new_groups_hold_their_cases_and_only_the_group_after_has_checks():
    groups = {}
    for case in CASES:
        groups.setdefault(case.group, []).append(case)
    assert {group: len(groups[group]) for group in ("owners", "merge", "after")} == {
        "owners": 6,
        "merge": 9,
        "after": 2,
    }
    for case in [*groups["owners"], *groups["merge"]]:
        assert checks_of(case) == [], case.id
    assert all(checks_of(case) for case in groups["after"])
    assert all(case.change is not None for case in [*groups["merge"], *groups["after"]])


def listed(wishes) -> list[tuple]:
    """Wishes of the Trip, or of a reference, as comparable rows: the id, the words, the parties
    asking, the items (or "trip"), and the strength."""
    rows = []
    for each in wishes:
        if isinstance(each, ReadWish):
            applies = (
                "trip" if each.scope == "trip" else tuple(a.item for a in each.items if a.applies)
            )
            rows.append((each.id, each.wish, tuple(each.asked_by), applies, each.strength))
        else:
            items = getattr(each.applies_to, "items", None)
            applies = "trip" if items is None else tuple(items)
            rows.append((each.id, each.words, tuple(each.asked_by), applies, each.strength))
    return rows


def read(case: Case) -> Trip:
    """The case's trip opened on its words and its writer, and read as its reference reads."""
    trip = Trip(trip_id=1)
    request = requested(case.requirements, preferences=case.words, written_by=case.written_by)
    assert trip.open(request) is None, case.id
    trip.scope(list(case.reference))
    return trip


def test_every_reference_reading_is_accepted_by_the_trip_under_the_ids_w1_w2_and_on():
    for case in CASES:
        found = listed(read(case).revision.wishes)
        numbered = [r.model_copy(update={"id": f"w{n}"}) for n, r in enumerate(case.reference, 1)]
        assert found == listed(numbered), case.id


def test_every_reference_reading_with_a_strict_judge_passes_it():
    judged = [case for case in CASES if case.expected is not None]
    assert {case.group for case in judged} == {"base", "owners", "across"}
    for case in judged:
        sets = [
            {a.item for a in w.items if a.applies} for w in case.reference if w.scope == "items"
        ]
        trip_wide = sum(w.scope == "trip" for w in case.reference)
        assert case.expected.right(sets, trip_wide), case.id


def changes_of(case: Case) -> list[Change]:
    """The changes of a case in their order: those before the turn judged, and the change
    judged, a budget stated by its distance computed from some earlier choice."""
    case = case.stated(evaluation.ANY_TOTAL)
    if case.change is not None:
        return [case.change]
    if case.reopened is None:
        return []
    steps = (*case.reopened.before, case.reopened.judged)
    return [step for step in steps if isinstance(step, Change)]


def test_every_list_merged_by_a_change_is_the_list_the_trip_holds_after_it():
    merged_lists = 0
    for case in CASES:
        trip = read(case)
        for change in changes_of(case):
            before = listed(trip.revision.wishes)
            request = change_requested(
                trip,
                change.requirements,
                preferences=change.words,
                withdrawn=change.withdrawn,
                written_by=change.written_by,
                reason=change.reason,
            )
            assert trip.change(request) is None, case.id
            if not change.merged:
                assert not trip.merge_due and listed(trip.revision.wishes) == before, case.id
                continue
            merged_lists += 1
            if trip.merge_due:
                trip.merge(*evaluation.merge_call(trip, change.merged))
            numbered, n = [], len(before)
            for each in change.merged:
                if each.id is None:
                    n += 1
                    each = each.model_copy(update={"id": f"w{n}"})
                numbered.append(each)
            assert listed(trip.revision.wishes) == listed(numbered), case.id
            # The ids read for the reference's list are those given by the Trip.
            assert reference_ids(change.merged) == [each.id for each in numbered], case.id
    # The groups merge and after; six reopened and lapsed; three kept.
    assert merged_lists == 9 + 2 + 6 + 3


def test_a_change_of_the_group_after_calls_for_no_merge_and_its_wishes_are_of_ordinary_strength():
    for case in [case for case in CASES if case.group == "after"]:
        trip = read(case)
        change = case.change
        assert not change.words and case.out_of_force, case.id
        request = change_requested(
            trip, change.requirements, withdrawn=change.withdrawn, reason=change.reason
        )
        assert trip.change(request) is None and not trip.merge_due, case.id
        for each in [*case.reference, *change.merged]:
            assert each.accepted == ("important",), (case.id, each.wish)


def test_a_wish_added_by_a_merge_is_decided_by_words():
    for case in CASES:
        for change in changes_of(case):
            ids = {f"w{n}" for n in range(1, len(case.reference) + 1)}
            for each in change.merged:
                if each.id is None:
                    assert each.words_decide, (case.id, each.wish)
                else:
                    assert each.id in ids, (case.id, each.id)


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
        merged(case),
        scripted.answers(presented(option(["1-01a", "2-01a", "3-01a"]))),
        case=case,
        plans=plans,
    )
    assert (answered["ended_by"], answered["setup_ended_by"]) == ("model", "code")
    assert answered["answer"] == "proposal" and answered["merge_requests"] == 1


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
                option(["1-01a", "2-01a"]),
                option(["1-02a", "2-02a"], [failing("w1", ANNA), failing("w2", ANNA)]),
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


# --- the verdicts of a first reading: asked by and strength (part G), on written samples


def written(*rows) -> list[dict]:
    """Wishes as a run records them: (parties, items or "trip", strength), in that order, and
    the words where a row gives them as a fourth value."""
    wishes = []
    for n, (parties, items, strength, *words) in enumerate(rows, 1):
        on = [] if items == "trip" else list(items)
        scope_of = "trip" if items == "trip" else "items"
        wishes.append(
            {
                "id": f"w{n}",
                "wish": words[0] if words else f"wish {n}",
                "asked_by": list(parties),
                "scope": scope_of,
                "items": on,
                "strength": strength,
            }
        )
    return wishes


def reading(case_id: str, *rows, words: WordsRead = WordsRead()) -> dict:
    return evaluation.first_reading(by_id(case_id), written(*rows), words)


def stating(written_words: str, reference: Sequence, *asks: int) -> WordsRead:
    """The judge's reading of one wish written: it states the asks of the reference wishes of
    the numbers `asks`, and of no other of the list."""
    return WordsRead(
        {(written_words, each.wish): n in asks for n, each in enumerate(reference, 1)},
        Outcome.UNSETTLED,
    )


BOTH = (ANNA, DAVID)


def test_asked_by_a_wish_of_both_split_by_party_is_right():
    # base-2: both land in Madrid, a wish of both on their own tickets (1 and 2)
    found = reading("base-2", ([ANNA], [1], "important"), ([DAVID], [2], "important"))
    assert found["asked_by_right"] is RIGHT and found["asked_by_wishes"] == [True]


def test_asked_by_a_wish_of_both_written_once_for_both_is_right():
    assert reading("base-2", (BOTH, [1, 2], "important"))["asked_by_right"] is RIGHT


def test_asked_by_two_parties_halves_crossed_is_wrong():
    found = reading("base-2", ([ANNA], [2], "important"), ([DAVID], [1], "important"))
    assert found["asked_by_right"] is WRONG


def test_asked_by_an_asker_added_to_one_partys_wish_is_wrong():
    # base-1: Anna's nonstop flights (1 and 3), David's cheapest ticket (2)
    found = reading("base-1", (BOTH, [1, 3], "must"), ([DAVID], [2], "important"))
    assert found["asked_by_right"] is WRONG


def test_asked_by_an_asker_missing_from_a_shared_wish_is_wrong():
    # base-3: a quiet hotel in Madrid (4), asked by both
    found = reading("base-3", ([ANNA], [4], "important"))
    assert found["asked_by_right"] is WRONG and found["asked_by_wishes"] == [False]


def test_asked_by_a_wish_widened_to_an_item_of_no_asking_party_is_wrong():
    # base-2: Anna's half on David's ticket too, item 2 taken by no party asking it; where
    # each wish applies is right by the strict judge, so asked by is judged
    found = reading("base-2", ([ANNA], [1, 2], "important"), ([DAVID], [2], "important"))
    assert found["applies_to_right"] is RIGHT and found["asked_by_right"] is WRONG


def test_asked_by_a_wish_judged_across_the_trip_is_compared_by_its_parties():
    assert reading("base-6", (BOTH, "trip", "important"))["asked_by_right"] is RIGHT
    assert reading("base-6", ([ANNA], "trip", "important"))["asked_by_right"] is WRONG
    # two wishes across the trip, each inside the reference's: the parties still cover it
    split = [
        evaluation.placed_written(w)
        for w in written((BOTH, "trip", "important"), (BOTH, "trip", "important"))
    ]
    reference = [evaluation.placed_reference(r) for r in by_id("base-6").reference]
    assert evaluation.reading_verdicts(split, reference, {}, WordsRead())["asked_by_right"] is True


NOT_JUDGED = {
    "applies_to_right": WRONG,
    "asked_by_right": Outcome.NOT_JUDGED,
    "strength_right": Outcome.NOT_JUDGED,
    "asked_by_wishes": None,
    "strength_wishes": None,
}


def test_asked_by_and_strength_are_not_judged_where_a_wish_applies_wrongly():
    # base-2 read once, across the trip or widened to items 1 to 5, by both parties and of the
    # reference's strength; the error of where it applies counts once
    words = by_id("base-2").words
    for on in ("trip", [1, 2, 3, 4, 5]):
        found = reading("base-2", (BOTH, on, "important", words))
        assert found == NOT_JUDGED, on
    # Anna's wish on David's ticket too, beside David's own: the strict judge refuses it
    found = reading("base-1", ([ANNA], [1, 2, 3], "must"), ([DAVID], [2], "important"))
    assert found == NOT_JUDGED
    # base-6 split in two wishes across the trip, where the strict judge expects one
    split = reading("base-6", (BOTH, "trip", "important"), (BOTH, "trip", "nice to have"))
    assert split == NOT_JUDGED


def test_strength_the_reference_level_is_right():
    found = reading("base-1", ([ANNA], [1, 3], "must"), ([DAVID], [2], "important"))
    assert found["strength_right"] is RIGHT and found["strength_wishes"] == [True, True]


def hard_24(changeable: str, david: str, anna: str) -> list[tuple]:
    """hard-24 written with the strengths given to Anna's changeable ticket, David flying
    nonstop and Anna flying nonstop, in the reference's words."""
    return [
        ([ANNA], [1], changeable, "Anna's ticket must be changeable without a fee."),
        (BOTH, "trip", "must"),
        (BOTH, [4], "important"),
        ([DAVID], [2], david, "David flying nonstop."),
        ([ANNA], [1], anna, "Anna flying nonstop."),
        (BOTH, [3], "nice to have"),
    ]


def test_strength_either_of_two_accepted_levels_is_right():
    # hard-24: David flying nonstop, nice to have or important
    for strength in ("nice to have", "important"):
        rows = hard_24("must", strength, "nice to have")
        assert reading("hard-24", *rows)["strength_right"] is RIGHT, strength


def test_strength_two_wishes_on_one_item_with_their_strengths_swapped_is_wrong():
    # hard-24: Anna's changeable ticket (a must) and Anna flying nonstop (nice to have or
    # important) are both on her ticket; each is paired by its words, so a swap is seen
    found = reading("hard-24", *hard_24("nice to have", "important", "must"))
    assert found["asked_by_right"] is RIGHT and found["strength_right"] is WRONG
    assert found["strength_wishes"] == [False, True, True, True, False, True]


def test_strength_a_wish_written_twice_one_of_them_of_a_strength_refused_is_wrong():
    # Anna's nonstop wish written as a must and again as nice to have; every wish paired with a
    # reference wish needs a strength it accepts
    twice = reading(
        "base-1",
        ([ANNA], [1, 3], "must"),
        ([ANNA], [1, 3], "nice to have"),
        ([DAVID], [2], "important"),
    )
    assert twice["asked_by_right"] is RIGHT and twice["strength_right"] is WRONG
    assert twice["strength_wishes"] == [False, True]
    # a duplicate at an accepted strength passes (the leniency stated in the README)
    again = reading(
        "base-1",
        ([ANNA], [1, 3], "must"),
        ([ANNA], [1, 3], "must"),
        ([DAVID], [2], "important"),
    )
    assert again["asked_by_right"] is RIGHT and again["strength_right"] is RIGHT


def test_strength_must_for_important_is_wrong():
    found = reading("base-1", ([ANNA], [1, 3], "must"), ([DAVID], [2], "must"))
    assert found["strength_right"] is WRONG and found["strength_wishes"] == [True, False]


def test_strength_nice_to_have_for_must_is_wrong():
    found = reading("base-1", ([ANNA], [1, 3], "nice to have"), ([DAVID], [2], "important"))
    assert found["strength_right"] is WRONG and found["asked_by_right"] is RIGHT


def test_a_harmless_extra_wish_of_the_strict_judge_is_left_out_of_asked_by_and_strength():
    # base-9: a remark on the shared flight (3) is a harmless extra wish to the strict judge
    found = reading("base-9", ([ANNA], [1], "important"), ([ANNA], [3], "nice to have"))
    assert found == {
        "applies_to_right": RIGHT,
        "asked_by_right": RIGHT,
        "strength_right": RIGHT,
        "asked_by_wishes": [True],
        "strength_wishes": [True],
    }


def test_every_reference_reading_is_right_by_all_three_verdicts():
    for case in CASES:
        rows = [evaluation._scoped(wish) for wish in read(case).revision.wishes]
        found = evaluation.first_reading(case, rows)
        assert found["asked_by_right"] is found["strength_right"] is RIGHT, case.id
        assert found["applies_to_right"] in (RIGHT, Outcome.NOT_JUDGED), case.id


# --- pairing by words, where two reference wishes could each hold one wish written


def shares(one, other, taking) -> bool:
    """Whether two reference wishes could each hold one wish written by structure, a party's
    or another's: an item in common, or both across the trip."""
    if one.items is None or other.items is None:
        return one.items is None and other.items is None
    return bool(one.items & other.items)


def test_every_two_reference_wishes_sharing_items_are_told_apart_by_words():
    # Where two wishes of a first reading share items (and parties, or not, as owners-3), each
    # is marked as decided by words, so a wish written is paired with one of them by its words
    found = set()
    for case in [case for case in CASES if case.reopened is None and case.change is None]:
        placed = [evaluation.placed_reference(each) for each in case.reference]
        taking = evaluation.taking_of(case.requirements)
        for n, one in enumerate(placed):
            for m, other in enumerate(placed[n + 1 :], n + 1):
                if not shares(one, other, taking):
                    continue
                found.add(case.id)
                assert one.words_decide and other.words_decide, (case.id, n, m)
                assert one.words != other.words, (case.id, n, m)
    assert found == {
        "base-8",
        "base-13",
        "hard-21",
        "hard-22",
        "hard-23",
        "hard-24",
        "window-1",
        "compromise-1",
        "compromise-3",
        "owners-3",
        "owners-6",
    }


def owners(case_id: str, *rows) -> dict:
    """An owners case written with rows of (parties, items, its reference wish's number)."""
    case = by_id(case_id)
    return reading(
        case_id,
        *[(parties, items, "important", case.reference[n - 1].wish) for parties, items, n in rows],
    )


def test_owners_3_with_the_parties_swapped_is_wrong():
    # The pool asked by Lena and the balcony by the Okafors
    found = owners("owners-3", ([LENA], [3], 1), ([OKAFORS], [3], 2))
    assert found["applies_to_right"] is RIGHT and found["asked_by_right"] is WRONG
    assert owners("owners-3", ([OKAFORS], [3], 1), ([LENA], [3], 2))["asked_by_right"] is RIGHT


def test_owners_6_with_the_parties_swapped_is_wrong():
    # The seats asked by David alone, the later flight by both
    found = owners("owners-6", ([DAVID], [3], 1), (BOTH, [3], 2))
    assert found["applies_to_right"] is RIGHT and found["asked_by_right"] is WRONG
    assert owners("owners-6", (BOTH, [3], 1), ([DAVID], [3], 2))["asked_by_right"] is RIGHT


def test_owners_6_with_the_later_flight_dropped_and_the_seats_written_twice_is_wrong():
    # The seats written for both and again for David; the later flight,
    # David's own wish, is written by no wish of its words
    found = owners("owners-6", (BOTH, [3], 1), ([DAVID], [3], 1))
    assert found["applies_to_right"] is RIGHT and found["asked_by_right"] is WRONG
    assert found["asked_by_wishes"] == [True, False]


def test_a_wish_written_in_words_of_no_reference_wish_of_its_items_is_wrong():
    # owners-3: a third wish on the stay, in words of neither reference wish
    found = owners("owners-3", ([OKAFORS], [3], 1), ([LENA], [3], 2))
    rows = (
        ([OKAFORS], [3], "important", "The children would love a hotel with a swimming pool."),
        ([LENA], [3], "important", "Lena would like a room with a balcony."),
        ([LENA], [3], "important", "Lena also wants a sea view."),
    )
    neither = stating(rows[2][3], by_id("owners-3").reference)
    extra = reading("owners-3", *rows, words=neither)
    assert found["asked_by_right"] is RIGHT and extra["asked_by_right"] is WRONG
    assert reading("owners-3", *rows)["asked_by_right"] is Outcome.AWAITING


def test_a_count_awaits_the_judge_only_where_the_words_not_read_could_change_it():
    # owners-3: each wish written in words of its own
    pool, balcony = "A pool for the children.", "A balcony for Lena."
    reference = by_id("owners-3").reference
    rows = (([OKAFORS], [3], "important", pool), ([LENA], [3], "important", balcony))
    waiting = reading("owners-3", *rows)
    assert waiting["asked_by_right"] is waiting["strength_right"] is Outcome.AWAITING
    assert waiting["asked_by_wishes"] is None and waiting["applies_to_right"] is RIGHT
    both = {**stating(pool, reference, 1).pairs, **stating(balcony, reference, 2).pairs}
    read = reading("owners-3", *rows, words=WordsRead(both, Outcome.UNSETTLED))
    assert read["asked_by_right"] is read["strength_right"] is RIGHT
    assert read["asked_by_wishes"] == [True, True]
    # one pair with no majority
    del both[balcony, reference[1].wish]
    split = reading("owners-3", *rows, words=WordsRead(both, Outcome.UNSETTLED))
    assert split["asked_by_right"] is Outcome.UNSETTLED
    # a strength refused by every reading of the words is wrong with no reading made
    refused = [(parties, items, "must", said) for parties, items, _, said in rows]
    assert reading("owners-3", *refused)["strength_right"] is WRONG
    # a wish of a party asking neither is paired with none, whatever its words
    assert reading("owners-3", ([OKAFORS, LENA], [3], "important", pool))["asked_by_right"] is WRONG


# --- the verdict of a merge, on the Trip's own lists


def merged_by(
    case: Case, call: tuple[list, list, list], words: WordsRead = WordsRead()
) -> Outcome:
    """The case's change through the Trip, its merge answered by `call`, and the verdict."""
    trip = read(case)
    change = case.change
    request = change_requested(
        trip,
        change.requirements,
        preferences=change.words,
        withdrawn=change.withdrawn,
        written_by=change.written_by,
        reason=change.reason,
    )
    assert trip.change(request) is None
    before = [evaluation._scoped(wish) for wish in trip.revision.wishes]
    trip.merge(*call)
    after = [evaluation._scoped(wish) for wish in trip.revision.wishes]
    return evaluation.merge_verdict(case.change, before, after, words)


def as_listed(case: Case) -> Trip:
    """The case's trip after its change, before the merge."""
    trip = read(case)
    change = case.change
    request = change_requested(
        trip, change.requirements, preferences=change.words, written_by=change.written_by
    )
    assert trip.change(request) is None
    return trip


def restated(reference, **update) -> ChangedWish:
    fields = reference.model_dump(exclude={"wish"}) | {"wish": None}
    return ChangedWish(id=reference.id, **(fields | update))


def test_a_merge_giving_the_reference_list_is_right():
    for case in [case for case in CASES if case.group == "merge"]:
        call = evaluation.merge_call(as_listed(case), case.change.merged)
        assert merged_by(case, call) is RIGHT, case.id


def test_a_wish_said_again_left_as_it_is_is_right():
    assert merged_by(by_id("merge-8"), ([], [], [])) is RIGHT


def test_a_wish_in_force_restated_unchanged_counts_as_kept():
    # merge-9: an item added; w2, on the Lisbon stay, is restated as it stands (check M10)
    case = by_id("merge-9")
    placed, stay = case.change.merged
    trip = as_listed(case)
    stated = [restated(placed), restated(stay)]
    assert trip.merging.items == (5,)
    assert merged_by(case, ([], stated, [])) is RIGHT


def test_a_wish_in_force_worded_again_is_wrong():
    case = by_id("merge-8")
    (_, madrid) = case.change.merged
    reworded = restated(madrid, wish="A calm hotel in Madrid.")
    assert merged_by(case, ([], [reworded], [])) is WRONG


def test_a_withdrawn_id_still_in_force_is_wrong():
    assert merged_by(by_id("merge-3"), ([], [], [])) is WRONG
    assert merged_by(by_id("merge-3"), ([], [], ["w2"])) is RIGHT


def test_a_second_wish_added_beside_the_wish_it_says_again_is_wrong():
    case = by_id("merge-8")
    (_, madrid) = case.change.merged
    again = ReadWish(**(madrid.model_dump() | {"wish": "A calm hotel in Madrid."}))
    assert merged_by(case, ([again], [], [])) is WRONG


def test_an_added_wish_in_other_words_on_the_references_parties_and_items_is_right():
    case = by_id("merge-1")
    added = case.change.merged[-1]
    other = ReadWish(**(added.model_dump() | {"wish": "David wants to be in Madrid by midday."}))
    assert merged_by(case, ([other], [], [])) is RIGHT


def test_an_added_wish_on_a_party_or_an_item_outside_the_references_is_wrong():
    case = by_id("merge-1")
    added = case.change.merged[-1]
    on_anna = ReadWish(**(added.model_dump() | {"asked_by": [ANNA]}))
    assert merged_by(case, ([on_anna], [], [])) is WRONG
    items = [a.model_copy(update={"applies": a.item in (1, 2)}) for a in added.items]
    widened = ReadWish(**(added.model_dump() | {"items": [a.model_dump() for a in items]}))
    assert merged_by(case, ([widened], [], [])) is WRONG


def two_added() -> Case:
    """merge-1 with a second wish added by its new words, each decided by words."""
    case = by_id("merge-1")
    view = "David would also like a room with a view in Lisbon."
    second = wish(view, 5, by=[DAVID], strength="important", words_decide=True)
    change = dataclasses.replace(
        case.change, merged=(*case.change.merged, second), words=f"{case.change.words} {view}"
    )
    return dataclasses.replace(case, change=change)


def test_where_two_wishes_are_added_each_is_paired_by_the_ask_its_words_state():
    case = two_added()
    noon, view = case.change.merged[-2:]
    right = [ReadWish(**noon.model_dump()), ReadWish(**view.model_dump())]
    assert merged_by(case, (right, [], [])) is RIGHT
    # an added wish in words of its own: right where they state the second ask, wrong where they
    # state neither, and awaiting the judge until they are read
    said = "David would like a quiet room."
    other = ReadWish(**(view.model_dump() | {"wish": said}))
    call = ([right[0], other], [], [])
    merged = case.change.merged
    assert merged_by(case, call, stating(said, merged)) is WRONG
    assert merged_by(case, call, stating(said, merged, len(merged))) is RIGHT
    assert merged_by(case, call) is Outcome.AWAITING


def changed_ask() -> tuple[Case, ReadWish]:
    """merge-7, and the new ask as a wish of its own: David landing before 4 pm."""
    case = by_id("merge-7")
    asks = case.change.merged[0]
    return case, ReadWish(**asks.model_dump())


def test_a_changed_ask_changed_in_place_under_its_id_is_right():
    case, _ = changed_ask()
    asks = case.change.merged[0]
    assert asks.id == "w1" and asks.ask_changed
    in_place = restated(asks, wish=asks.wish)
    assert merged_by(case, ([], [in_place], [])) is RIGHT
    # in place, but on another item, or in words without the new ask
    moved = [a.model_copy(update={"applies": a.item in (1, 2)}) for a in asks.items]
    widened = restated(asks, wish=asks.wish, items=[a.model_dump() for a in moved])
    assert merged_by(case, ([], [widened], [])) is WRONG
    said = "David would like to land in Madrid a bit later on the 10th."
    vague = restated(asks, wish=said)
    merged = case.change.merged
    assert merged_by(case, ([], [vague], []), stating(said, merged)) is WRONG
    assert merged_by(case, ([], [vague], []), stating(said, merged, 1)) is RIGHT
    assert merged_by(case, ([], [vague], [])) is Outcome.AWAITING


def test_a_changed_ask_withdrawn_with_one_wish_added_holding_it_is_right():
    # merge-7: a merge request may take either form of a changed ask
    case, new = changed_ask()
    assert merged_by(case, ([new], [], ["w1"])) is RIGHT
    said = "David can land any time before 16:00."
    other = ReadWish(**(new.model_dump() | {"wish": said}))
    read = stating(said, case.change.merged, 1)
    assert merged_by(case, ([other], [], ["w1"]), read) is RIGHT


def test_a_changed_ask_in_a_third_form_is_wrong():
    case, new = changed_ask()
    # the old ask kept beside the new one
    assert merged_by(case, ([new], [], [])) is WRONG
    # withdrawn with no wish added, or with a wish added in words without the new ask
    assert merged_by(case, ([], [], ["w1"])) is WRONG
    said = "David would like to land a bit later."
    vague = ReadWish(**(new.model_dump() | {"wish": said}))
    read = stating(said, case.change.merged)
    assert merged_by(case, ([vague], [], ["w1"]), read) is WRONG
    # withdrawn with two wishes added, or with one added for another party
    assert merged_by(case, ([new, new], [], ["w1"])) is WRONG
    anna = ReadWish(**(new.model_dump() | {"asked_by": [ANNA]}))
    assert merged_by(case, ([anna], [], ["w1"])) is WRONG


# --- the group `after`: an option naming a wish no longer in force


def test_an_option_naming_a_withdrawn_wish_in_gives_up_is_flagged():
    patterns = by_id("after-2").out_of_force
    assert patterns == (r"non-?stop",)
    for entry in ("nonstop flights for Anna", "Anna's non-stop flights"):
        assert evaluation.names_out_of_force([entry], patterns) is True, entry
    assert evaluation.names_out_of_force(["a hotel by the bars"], patterns) is False
    assert evaluation.names_out_of_force([], patterns) is False


def test_an_entry_naming_a_wish_in_force_with_a_stop_as_its_reason_is_not_flagged():
    # after-2's wishes in force, with a stop or a direct flight named as the
    # reason, are not the withdrawn wish
    patterns = by_id("after-2").out_of_force
    for entry in (
        "David's landing before noon: the morning arrivals in Madrid all have a connection",
        "David lands before noon only on a direct flight that costs more",
        "a quiet hotel in Lisbon: the quiet ones are above the budget",
    ):
        assert evaluation.names_out_of_force([entry], patterns) is False, entry


def test_the_entries_naming_a_wish_no_longer_in_force_are_recorded():
    found = evaluation._after_counts(
        by_id("after-2"), True, [["nonstop flights for Anna", "the price"], ["a later landing"]]
    )
    assert found == {
        "out_of_force_named": [True, False],
        "out_of_force_entries": [["nonstop flights for Anna"], []],
        "after_right": False,
    }


# --- the musts given up by the first option though a valid combination keeps them


def test_every_check_of_a_wish_is_tied_to_at_most_one_wish_of_the_reference():
    for case in CASES:
        for check in checks_of(case):
            if isinstance(check, (SoftLimit, Keep)):
                continue
            tied = evaluation.tied(check, evaluation.in_force_reference(case), case)
            assert len(tied) <= 1, (case.id, check.name, tied)
            if case.group in ("base", "hard", "window", "compromise", "budget", "across"):
                assert len(tied) == 1, (case.id, check.name)


def test_the_musts_of_a_case_are_the_checks_of_wishes_whose_own_strength_is_must():
    checks = checks_of(by_id("hard-24"))
    places = evaluation.must_checks(by_id("hard-24"), checks)
    assert [checks[place].name for place in places] == ["Anna's ticket changeable"]


# --- each new group on the scripted model, end to end


async def judged_alone(server, case, *rules):
    scripted.script(*rules)
    return await evaluation.run_case(case, {}, server, run=1, model=None, label="scripted")


async def test_an_owners_case_runs_its_reading_alone_and_stops_at_the_plan_requests(model):
    case = by_id("owners-1")
    found = await judged_alone(model, case, scoped(case))
    assert (found["applies_to_right"], found["asked_by_right"], found["strength_right"]) == (
        RIGHT,
        RIGHT,
        RIGHT,
    )
    assert found["scoping_requests"] == 1 and found["proposing_requests"] == 0
    assert found["plan_requests"] == 5 and "options" not in found
    assert found["scope_ended_by"] == "model"
    (scoping,) = scripted.requests()
    (writer_line,) = [line for line in text("scope").splitlines() if "{writer}" in line]
    assert writer_line.format(writer="party 2, David") in scoping["messages"][-1]["content"]


def merged_with(*call, **match) -> dict:
    added, changed, withdrawn = call
    named = scripted.call(
        "merge",
        added=[w.model_dump() for w in added],
        changed=[w.model_dump() for w in changed],
        withdrawn=list(withdrawn),
    )
    return scripted.answers(named, tools=evaluation.MERGE_TOOLS, **match)


async def test_a_merge_case_runs_the_merge_alone_and_records_the_lists(model):
    case = by_id("merge-9")
    placed, stay = case.change.merged
    found = await judged_alone(model, case, merged_with([], [restated(placed), restated(stay)], []))
    assert found["merge_right"] is RIGHT and found["merge_ended_by"] == "model"
    assert found["merge_requests"] == 1 and found["scoping_requests"] == 0
    assert (found["merge_refused"], found["merge_missing_parameter"]) == (0, 0)
    assert found["placing"] == [5] and found["plan_requests"] == 1
    assert [w["items"] for w in found["before"]] == [[1, 2], [4]]
    assert [w["items"] for w in found["after"]] == [[1, 2, 5], [4]]
    assert scripted.unanswered() == []  # the setup's scoping turn read the reference


async def test_a_merge_call_leaving_out_a_list_is_counted_as_refused_for_a_missing_parameter(
    model,
):
    case = by_id("merge-3")
    short = scripted.call("merge", added=[], changed=[])  # `withdrawn` left out
    found = await judged_alone(
        model,
        case,
        scripted.answers(short, tools=evaluation.MERGE_TOOLS),
        merged_with([], [], ["w2"]),
    )
    assert found["merge_right"] is RIGHT and found["merge_ended_by"] == "model"
    assert (found["merge_refused"], found["merge_missing_parameter"]) == (1, 1)


async def test_a_merge_rewording_a_wish_in_force_is_judged_wrong(model):
    case = by_id("merge-8")
    (_, madrid) = case.change.merged
    reworded = restated(madrid, wish="A calm hotel in Madrid.")
    found = await judged_alone(model, case, merged_with([], [reworded], []))
    assert found["merge_right"] is WRONG


def after_proof() -> tuple[Case, dict]:
    """A trip proposed, then Anna's wish w1 withdrawn by its id, and proposed again."""
    reference = (
        wish("Anna flies nonstop.", 1, of=(1, 2), by=[ANNA], strength="important"),
        wish("We want a quiet hotel.", 2, of=(1, 2), by=[ANNA], strength="important"),
    )
    kept = reference[1].model_copy(update={"id": "w2"})
    case = Case(
        id="after-proof",
        group="after",
        intent="a wish withdrawn by its id",
        requirements=REQUIREMENTS,
        words=WORDS,
        reference=reference,
        checks=lambda c: [
            ItemTest("a quiet hotel", 2, area_says("quiet"), QUIET_SAID, reference="w2"),
            SoftLimit("the budget", coverage(EVERYTHING), "at_most"),
        ],
        change=Change(REQUIREMENTS, "Anna is fine with a stop.", (kept,), withdrawn=("w1",)),
        out_of_force=(NONSTOP_SAID,),
    )
    plans = recorded("after-proof", 1, {1: FLIGHTS, 2: STAYS})
    plans |= recorded("after-proof", 2, {1: FLIGHTS})
    return case, plans


async def test_an_after_case_is_proposed_again_and_a_withdrawn_wish_named_is_refused(model):
    case, plans = after_proof()
    named = await run(
        model,
        scripted.answers(presented(option(["1-02a", "2-01a"], [failing("w1", ANNA)]))),
        scripted.answers(presented(option(["1-02a", "2-01a"]))),
        case=case,
        plans=plans,
    )
    assert named["revision"] == 2 and named["first_right"] is RIGHT
    assert named["refused_calls"] == 1
    assert {k: n for k, n in named["entries_refused"].items() if n} == {"no wish in force": 1}
    assert named["after_right"] is RIGHT and named["out_of_force_named"] == []
    assert named["merge_requests"] == 0 and named["proposing_requests"] == 2
    assert named["setup_ended_by"] == "model"
    clean = await run(
        model,
        scripted.answers(presented(option(["1-02a", "2-01a"]))),
        case=case,
        plans=plans,
    )
    assert clean["refused_calls"] == 0 and clean["after_right"] is RIGHT
