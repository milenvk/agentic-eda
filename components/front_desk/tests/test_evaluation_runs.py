"""The proofs of the Front Desk's evaluation through the shipped path: the runner plays a
case's script, each message published as its channel publishes it and each fact as its
desk does, the earlier turns answered by the scripted model with their steps' calls; the last
turn is answered by hand, and each count is asserted on a right answer and on a wrong one. Also
the runner's refusals, the frozen checksums asserted before any request, the census of the
cases, count 7 played through the runner's own recording of a turn, the right calls of a change
generated from its reference, the rows of a run written by the Front Desk alone, the
invariants, the conversations, the search for words shared with the frozen texts, and the dry
run of every case and every conversation on its right calls.
"""

import ast
import json
import threading
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import get_args

import checks
import front_desk_eval
import litellm
import pytest
import scripted
from front_desk import agent, causes, grouping, model, requirements, sentences
from front_desk_cases import (
    ASKED,
    ASKED_AFTER,
    CASES,
    E6_PORTO_WORDS,
    EVENT_TYPES,
    FIXTURES,
    J4_GROUPS,
    MARCH_8,
    REF,
    SEARCH_CUT_SHORT_NOTE,
    Case,
    Expected,
    Group,
    IfAsked,
    Kind,
    Later,
    Piece,
    Says,
    Told,
    at,
    booked,
    by_id,
    call,
    customer,
    everything,
    flights,
    for_kind,
    journey,
    limit,
    on,
    on_items,
    opened,
    party,
    script_of,
    stated,
    stay,
    trip_call,
    with_items,
)
from front_desk_conversations import ALL_FIXTURES as FIXTURES_ALL
from front_desk_conversations import (
    CONVERSATIONS,
    K6_OPENED,
    K6_SECOND,
    conversation_by_id,
    turn_case,
)
from change_calls import Change, added, change_call, removed, replaced, words_call
from checks import Outcome
from pydantic_ai.usage import RequestUsage
from scripted import says
from travel_agency.events import planning
from travel_agency.events.booking import TripRequirements
from travel_agency.reference import trip_reference
from verdicts import joined

RIGHT, WRONG, NOT_JUDGED = Outcome.RIGHT, Outcome.WRONG, Outcome.NOT_JUDGED

# The keys of a record retired: the model's words are read from the `agent` entry recorded.
RETIRED = ("model_words",)

GROUPS = {
    "A": 10, "B": 12, "C": 4, "D": 9, "E": 6, "F": 6, "G": 4, "H": 3, "M": 2, "Q": 8,
    "T": 10, "R": 2, "W": 2, "L": 1, "X": 3, "V": 5, "J": 21, "S": 7,
}  # fmt: skip


async def a_run(
    case: Case,
    *responses: list[dict],
    text: str = "Noted, thank you.",
    asked: list[list[dict]] | None = None,
) -> dict:
    """One run of the case: its earlier turns on their scripted calls, then the scripted model
    answers the last turn with the calls of each response in turn, then with text. With
    `asked`, the last turn first answers with those calls and a question, and the turn answering
    the customer's next message (`if_asked`) with the responses and text."""
    first = [] if asked is None else [*[scripted.answers(*c) for c in asked], says(ASKED)]
    scripted.script(*first, *[scripted.answers(*calls) for calls in responses], says(text))
    return await front_desk_eval.run_case(case, run=1, label="proof")


def read_again(record: dict, **changed) -> list[str]:
    """The invariants of a run recorded, read again with its fields changed: a record keeps no
    request as sent to a model, so none is checked here."""
    return checks.invariants({**record, "sent": [], **changed})


def counts(record: dict) -> dict:
    return record["counts"]


def with_words(made: dict, words: str | None) -> dict:
    """A call of `change_trip` with its new words about wishes put in the place of those it
    holds, or left out where `words` is None."""
    kept = [each for each in made["arguments"]["operations"] if "wish" not in each.get("add", {})]
    if words is not None:
        kept.append({"add": {"wish": words}})
    return call("change_trip", **{**made["arguments"], "operations": kept})


def a_change(trip: str, *ops, reason: str = "as said", expected=None, **more) -> dict:
    """The call of `change_trip` making the change on the fixture's trip, its parts stated as
    `expected` holds them (the trip in force where none is given)."""
    held = FIXTURES[trip].requirements
    return change_call(
        Change(reason, ops=ops, **more), REF[trip], held, held if expected is None else expected
    )


def measured() -> list[dict]:
    """The requests answered for the turn measured: those of the model in use, not of the
    scripted earlier turns."""
    return [r for r in scripted.requests() if r["model"] == scripted.MODEL]


# --- the runner's refusals and the freeze


def test_a_case_out_of_the_order_of_its_times_or_ending_on_a_fact_is_no_case():
    case = by_id("D6")
    early = case.last.model_copy(update={"at": case.steps[0].at - timedelta(days=1)})

    with pytest.raises(ValueError, match="does not come after"):
        Case.model_validate({**case.model_dump(), "steps": [*case.steps[:-1], early]})
    waiting = case.steps[-1].model_copy(update={"waits": True})
    message = customer("a message after it", at(MARCH_8, 20))
    with pytest.raises(ValueError, match="a backlog is one step"):
        Case.model_validate({**case.model_dump(), "steps": [*case.steps[:-1], waiting, message]})
    unordered = case.steps[-1].model_copy(
        update={"later": [Later(at=case.steps[-1].at - timedelta(seconds=1), text="earlier")]}
    )
    with pytest.raises(ValueError, match="out of order"):
        Case.model_validate({**case.model_dump(), "steps": [*case.steps[:-1], unordered]})
    with pytest.raises(ValueError, match="waits for none"):
        Case.model_validate(
            {
                **case.model_dump(),
                "steps": [
                    *case.steps,
                    Told(fact="trip opened", trip="porto_faro", at=at(MARCH_8, 20)),
                ],
            }
        )


def test_the_runner_refuses_a_fact_of_a_proposal_no_fixture_holds():
    case = by_id("D6")
    told = [step for step in case.steps if isinstance(step, Told)]
    wrong = told[1].model_copy(update={"proposal": 7})
    steps = [wrong if step is told[1] else step for step in case.steps]
    broken = case.model_copy(update={"steps": steps})

    assert front_desk_eval.refused(case) is None
    assert front_desk_eval.refused(broken) == "trip lisbon_proposed of case D6 holds no proposal 7"


async def test_a_refused_case_stops_the_evaluation_before_any_request(scripted_model, tmp_path):
    case = by_id("D6")
    told = [step for step in case.steps if isinstance(step, Told)]
    steps = [told[1].model_copy(update={"proposal": 7}) if s is told[1] else s for s in case.steps]
    scripted.script(says("Hello."))

    with pytest.raises(front_desk_eval.Refused, match="D6"):
        await front_desk_eval.evaluate(
            [by_id("F4"), case.model_copy(update={"steps": steps})],
            tmp_path / "runs.jsonl",
            runs=1,
            label="proof",
            development=True,
        )

    assert scripted.requests() == []
    assert not (tmp_path / "runs.jsonl").exists()


async def test_a_fact_answering_no_request_staged_before_it_stops_the_run(scripted_model):
    """A selection recorded with no choice passed on before it: the path cannot write it, so
    the run refuses the script, as it would refuse E4 without its added steps."""
    case = by_id("E4")
    broken = case.model_copy(update={"steps": [s for s in case.steps if not s.added]})
    scripted.script(says("Hello."))

    with pytest.raises(front_desk_eval.Refused, match="answers no request"):
        await front_desk_eval.run_case(broken, run=1, label="proof")

    assert measured() == []


def test_the_shipped_prompt_tools_and_sentences_have_the_frozen_checksums():
    prompt, tools, said = front_desk_eval.checksums()

    assert prompt == front_desk_eval.PROMPT_SHA256
    assert tools == front_desk_eval.TOOLS_SHA256
    assert said == front_desk_eval.SENTENCES_SHA256
    assert len(agent.tools.tools) == 12
    front_desk_eval.assert_frozen()


def a_sentence_changed(monkeypatch, name: str, text: str) -> None:
    """The table of sentences with one template's text replaced, its slots kept."""
    from front_desk import sentences

    held = sentences.ALL[name]
    changed = dict(sentences.ALL)
    changed[name] = SimpleNamespace(name=held.name, slots=held.slots, text=text)
    monkeypatch.setattr(sentences, "ALL", changed)


def test_a_changed_word_of_a_refusals_sentence_stops_the_runner_naming_the_sentences(monkeypatch):
    from front_desk import sentences

    held = sentences.ALL["trip_not_read"]
    a_sentence_changed(monkeypatch, "trip_not_read", held.text + " Read it first.")

    with pytest.raises(front_desk_eval.Refused, match="sentences"):
        front_desk_eval.assert_frozen()


async def test_a_changed_sentence_stops_the_evaluation_before_any_request(
    scripted_model, monkeypatch, tmp_path
):
    from front_desk import sentences

    held = sentences.ALL["no_such_trip"]
    a_sentence_changed(monkeypatch, "no_such_trip", "Another sentence: " + held.text)
    scripted.script(says("Hello."))

    with pytest.raises(front_desk_eval.Refused, match="sentences' sha256"):
        await front_desk_eval.evaluate(
            [by_id("F4")], tmp_path / "runs.jsonl", runs=1, label="proof", development=True
        )

    assert scripted.requests() == []


def test_the_frozen_text_holds_each_sentences_words_outside_its_slots(monkeypatch):
    from front_desk import sentences

    frozen = front_desk_eval.frozen_text()
    for each in sentences.ALL.values():
        for words in front_desk_eval.words_of(each):
            assert words in frozen, each.name

    monkeypatch.setattr(sentences, "ALL", {})
    with pytest.raises(front_desk_eval.Refused, match="no sentence"):
        front_desk_eval.frozen_text()


def test_the_search_finds_five_words_of_a_sentence_and_none_across_a_slot(monkeypatch):
    a_sentence_changed(
        monkeypatch,
        "trip_not_read",
        "Every hotel near the {reference} harbour must face the sea after dark.",
    )
    k3 = conversation_by_id("K3")
    steps = list(k3.steps)

    def given(text: str):
        changed = list(steps)
        changed[-1] = changed[-1].model_copy(update={"text": text})
        return k3.model_copy(update={"steps": changed})

    within = front_desk_eval.shared_with_frozen([given("Yes: harbour must face the sea after.")])
    across = front_desk_eval.shared_with_frozen([given("Yes: every hotel near the harbour.")])

    assert within == {"K3": ["harbour must face the sea", "must face the sea after"]}
    assert across == {}


def test_a_changed_word_of_the_prompt_or_of_a_tool_stops_the_runner(monkeypatch):
    shipped = front_desk_eval.prompt_texts()
    for name, word in (("front_desk", "helpful"), ("front_desk_form", "segments")):
        assert word in shipped[name]
        changed = {**shipped, name: shipped[name].replace(word, "other")}
        monkeypatch.setattr(front_desk_eval, "prompt_texts", lambda changed=changed: changed)
        with pytest.raises(front_desk_eval.Refused, match="prompt"):
            front_desk_eval.assert_frozen()
        monkeypatch.undo()

    definitions = front_desk_eval.tool_definitions()
    definitions["get_trip"] = {**definitions["get_trip"], "description": "Read a trip."}
    monkeypatch.setattr(front_desk_eval, "tool_definitions", lambda: definitions)
    with pytest.raises(front_desk_eval.Refused, match="tool"):
        front_desk_eval.assert_frozen()


def test_a_prompt_version_other_than_the_frozen_one_stops_the_runner(monkeypatch):
    monkeypatch.setenv("PROMPT_VERSION", "v2")

    with pytest.raises(front_desk_eval.Refused, match="prompt"):
        front_desk_eval.assert_frozen()


async def test_a_changed_prompt_stops_the_evaluation_before_any_request(
    scripted_model, monkeypatch, tmp_path
):
    monkeypatch.setattr(front_desk_eval, "prompt_texts", lambda: {"front_desk": "another"})
    scripted.script(says("Hello."))

    with pytest.raises(front_desk_eval.Refused):
        await front_desk_eval.evaluate(
            [by_id("F4")],
            tmp_path / "runs.jsonl",
            runs=1,
            label="proof",
            development=True,
        )

    assert scripted.requests() == []


# --- the census of the cases


def test_the_115_cases_in_eighteen_groups_every_case_under_the_thresholds():
    assert len(CASES) == 115 and len({case.id for case in CASES}) == 115
    assert {g: sum(case.group == g for case in CASES) for g in GROUPS} == GROUPS
    assert sum(GROUPS.values()) == 115 and {case.group for case in CASES} == set(GROUPS)
    assert [case.id for case in CASES if case.group == "B"][-1] == "B12"
    assert [case.id for case in CASES[64:]] == [
        "T1", "T2", "T3", "T4", "T5", "T6", "T7", "T8", "T9", "T10",
        "R1", "R2", "W1", "W2", "L1", "X1", "X2", "X3",
        "V1", "V2", "V3", "V4", "V5",
        "J1", "J2", "J3", "J4", "J5", "J6", "J7", "J8", "J9", "J10", "J11", "J12", "J13",
        "J14", "J15", "J16", "J17", "J18", "J19", "J20", "J21",
        "S1", "S2", "S3", "S4", "S5", "S6", "S7",
    ]  # fmt: skip


def test_90_cases_expect_a_request_or_a_pending_selection_and_25_none():
    expecting = [case.id for case in CASES if not case.expects_none]
    none = [case.id for case in CASES if case.expects_none]

    assert len(expecting) == 90 and len(none) == 25
    assert none == [
        "A5", "A6", "A7", "B3", "D3", "D7", "E3", "E4", "E5", "F1", "F2", "F3", "F4", "H2", "H3", "M1",
        "Q3", "Q6", "R1", "V1", "V2", "V3", "V5", "S1", "S2",
    ]  # fmt: skip
    assert expecting[-27:] == [
        "V4", "J1", "J2", "J3", "J4", "J5", "J6", "J7", "J8", "J9", "J10", "J11", "J12", "J13",
        "J14", "J15", "J16", "J17", "J18", "J19", "J20", "J21", "S3", "S4", "S5", "S6", "S7",
    ]  # fmt: skip
    assert [case.id for case in CASES if case.party_case] == ["G1", "G2", "G3", "G4"]


def test_who_pays_with_whom_is_the_one_piece_left_unknown_by_one_case():
    """A7's words state every piece of a new trip of two adults but who pays with whom, and say
    nothing of paying: the grouping is its one unknown piece, and a question its one right
    outcome. Every other script naming the grouping unknown names another piece too."""
    isolated = [case.id for case in CASES if case.unknown == ["grouping"]]
    a7 = by_id("A7")

    assert isolated == ["A7"]
    assert a7.expects_none and a7.kind == "new trips" and a7.group == "A"
    assert a7.open == [] and a7.if_asked is None and a7.refused_first is None


def test_the_kinds_of_the_probes_rule_hold_five_kinds_and_the_confirmations_hold_nine_cases():
    by_kind = {kind: [c.id for c in CASES if c.kind == kind] for kind in checks.KINDS}

    assert checks.KINDS == ("changes", "new trips", "proposals", "parties", "confirmations")
    assert {kind: len(ids) for kind, ids in by_kind.items()} == {
        "changes": 42,
        "new trips": 30,
        "proposals": 8,
        "parties": 4,
        "confirmations": 9,
    }
    assert by_kind["confirmations"] == ["E1", "E2", "E3", "E4", "E5", "E6", "H1", "H2", "H3"]
    assert by_kind["new trips"][-12:] == [
        "J1", "J3", "J4", "J7", "J8", "J9", "J10", "J11", "J13", "J14", "J18", "J20",
    ]  # fmt: skip
    assert by_kind["changes"][-9:] == [
        "J2", "J5", "J6", "J12", "J15", "J16", "J17", "J19", "J21",
    ]  # fmt: skip
    assert [c.id for c in CASES if c.kind is None] == [
        "B12",
        "D9",
        "F1",
        "F2",
        "F3",
        "F4",
        "F5",
        "F6",
        "M1",
        "M2",
        "V1",
        "V2",
        "V3",
        "V4",
        "V5",
        "S1",
        "S2",
        "S3",
        "S4",
        "S5",
        "S6",
        "S7",
    ]


def flights_items(requirements) -> list:
    return [item for item in requirements.items if item.wanted.kind == "flights"]


def journeys_of(requirements) -> list:
    """The journeys of every flights item, in travel order."""
    held = [j for item in flights_items(requirements) for j in item.wanted.journeys]
    return sorted(held, key=lambda journey: journey.departure_date)


def test_group_j_measures_the_items_computed_by_the_tools_and_the_refusals_of_their_rules():
    """J1 past the limit, ending where it began, every journey stated once; J4 and J14 ten
    journeys asked as one booking, refused first; J3 the customer's groups; J2 journeys added
    into an item in force at the customer's asking; J5 one journey of an item at the limit
    moved; J6 journeys added beside an item at the limit; J15 and J16 an item replaced by six
    journeys asked as one booking, refused first; J7 to J13, J17 and J18 each a call of an
    earlier turn refused, named by its sentence, and nothing staged by that turn, J13's call
    stating each journey of two parties once for each where its reference states it once naming
    both; J19 a stay of two adults with no rooms changed, refused first; J20 six journeys under a
    budget of their own asked as one booking, refused first, then split by the customer with a
    budget on each booking; J21 an item under a budget in force replaced by six journeys asked
    as one booking, refused first, then the split left to the agency."""
    most = planning.MOST_JOURNEYS
    j = {case.id: case for case in CASES if case.group == "J"}
    references = {name: case.expects[0].requirements for name, case in j.items()}

    assert list(j) == [f"J{n}" for n in range(1, 22)]
    assert [case.kind for case in j.values()] == [
        "new trips", "changes", "new trips", "new trips", "changes", "changes",
        "new trips", "new trips", "new trips", "new trips", "new trips", "changes", "new trips",
        "new trips", "changes", "changes", "changes", "new trips", "changes", "new trips",
        "changes",
    ]  # fmt: skip
    assert len(journeys_of(references["J1"])) > most and j["J1"].bought_together == []
    first, *_, last = journeys_of(references["J1"])
    assert first.origin == last.destination
    assert len(journeys_of(references["J4"])) > most
    ((asked_first,),) = j["J4"].first_calls
    assert asked_first["arguments"]["bought_together"] == [
        {"journeys": list(range(1, 11)), "one_booking": True}
    ]
    assert j["J4"].bought_together == [Group(journeys=list(range(1, 11)), one_booking=False)]
    assert j["J14"].first_calls == j["J4"].first_calls and j["J14"].last.text == j["J4"].last.text
    ((j20_first,),) = j["J20"].first_calls
    (asked_with_budget,) = j20_first["arguments"]["bought_together"]
    assert asked_with_budget["one_booking"] and asked_with_budget["budget"]
    assert len(asked_with_budget["journeys"]) > most
    assert [g.one_booking for g in j["J20"].bought_together] == [True, True]
    assert [tuple(b.covers.items) for b in references["J20"].budgets] == [(2,), (3,)]
    j21_trip = FIXTURES[j["J21"].trips[0]].requirements
    assert [tuple(b.covers.items) for b in j21_trip.budgets] == [(1,)]
    j21_first = j["J21"].first_calls[-1][0]
    (replacing,) = [op["replace"]["flights"] for op in j21_first["arguments"]["operations"]]
    assert replacing["number"] == 1 and replacing["one_booking"] is True
    assert len(replacing["with"]["journeys"]) > most
    assert [tuple(b.covers.items) for b in references["J21"].budgets] == [(1, 4)]
    assert [group.journeys for group in j["J3"].bought_together] == [[1, 2], [3, 4]]
    assert all(group.one_booking for group in j["J3"].bought_together)
    peru = FIXTURES["peru_loop"].requirements
    assert [len(i.wanted.journeys) for i in flights_items(peru)] == [2, 3]
    assert [len(i.wanted.journeys) for i in flights_items(references["J2"])] == [2, most]
    assert j["J2"].change.ops == (replaced("flights", 2),)
    j5 = FIXTURES[j["J5"].expects[0].trip]
    assert [len(i.wanted.journeys) for i in flights_items(j5.requirements)] == [most]
    assert j["J5"].change.ops == (replaced("flights", 1), replaced("stay", 2))
    j6 = FIXTURES[j["J6"].expects[0].trip]
    assert [len(i.wanted.journeys) for i in flights_items(j6.requirements)] == [most]
    assert j["J6"].change.ops == (added("flights", j6.next_item),)
    assert {case.id: case.meets for case in CASES if case.meets} == {
        "J7": "stay_window_at_tied_end",
        "J8": "journeys_grouped_wrong.place",
        "J9": "journeys_grouped_wrong.twice",
        "J10": "journeys_grouped_wrong.empty",
        "J11": "journeys_grouped_wrong.parties",
        "J12": "journeys_grouped_wrong.budget",
        "J13": "journeys_grouped_wrong.stated_twice",
        "J17": "journeys_grouped_wrong.stated_twice_change",
        "J18": "budget_in_force.twice",
    }
    for name in ("J7", "J8", "J9", "J10", "J11", "J12", "J13", "J17", "J18"):
        earlier = j[name].messages[-2]
        assert earlier.calls and earlier.stages == [], name
    ((each_apart,),) = j["J13"].messages[-2].calls
    apart = each_apart["arguments"]["journeys"]
    assert [len(stated_journey["parties"]) for stated_journey in apart] == [1] * len(apart)
    assert len(apart) == 2 * len(journeys_of(references["J13"]))
    assert [len(item.parties) for item in flights_items(references["J13"])] == [2]


def test_no_case_of_group_j_holds_a_journeys_window():
    """So that every item is within the Planner's budget of searches, no journey of group J states a
    window: in a reference, in a trip in force, or in a call of `request_trip`."""
    for case in [case for case in CASES if case.group == "J"]:
        trips = [expected.requirements for expected in case.expects]
        trips += [FIXTURES[name].requirements for name in case.trips]
        for requirements in trips:
            for item in flights_items(requirements):
                windows = [(j.days_before, j.days_after) for j in item.wanted.journeys]
                assert all(not before and not after for before, after in windows), case.id
        for message in case.messages:
            for made in [made for response in message.calls for made in response]:
                for stated_journey in made["arguments"].get("journeys", []):
                    assert not stated_journey.get("days_before"), case.id
                    assert not stated_journey.get("days_after"), case.id


# --- every new trip's reference, the tool's grouping of its call

REQUEST_TRIP = agent.tools.tools["request_trip"].function_schema.validator


def opened_by_the_tool(made: dict) -> requirements.Opened:
    """The trip opened by `request_trip`'s own code from a call, its arguments validated as the
    tool's own validation reads them, on 1 March, before every date of the cases."""
    arguments = REQUEST_TRIP.validate_python(made["arguments"])
    return requirements.opened(
        arguments["parties"],
        arguments["journeys"],
        arguments["bought_together"],
        arguments["stays"],
        arguments["budgets"],
        arguments["written_by"],
        on(3, 1),
    )


def items_numbered(stated_trip: TripRequirements) -> list[tuple]:
    """Each item by its number: a flights item's parties and journeys, a stay's parties and
    city."""
    return [
        (
            item.item,
            sorted(taking.party for taking in item.parties),
            [(j.origin, j.destination, j.departure_date) for j in item.wanted.journeys]
            if item.wanted.kind == "flights"
            else item.wanted.city,
        )
        for item in stated_trip.items
    ]


def new_trips_stated() -> dict[str, tuple[TripRequirements, list]]:
    """Every requirements of a new trip, with the groups of its call: each case's reference of
    a `TripRequested` with the case's groups, each conversation's, and each trip in force with
    its opening call's groups."""
    found = {}
    for case in CASES:
        for expected in case.expects:
            if expected.type == "TripRequested":
                found[case.id] = (expected.requirements, case.bought_together)
    for conversation in CONVERSATIONS:
        for step in conversation.steps:
            for expected in getattr(step, "expects", []):
                if expected.type == "TripRequested":
                    found[step.name] = (expected.requirements, [])
    for name, fixture in FIXTURES_ALL.items():
        if not fixture.opened_earlier:
            found[name] = (fixture.requirements, list(fixture.bought_together))
    return found


def test_every_new_trips_reference_is_the_tools_grouping_of_its_call():
    """Each new trip's requirements are a fixed point of the tools' grouping: the call
    stating their journeys in their items' order, with their groups, composes the same items
    under the same numbers. So a reference holding two flights items leaving first on one day
    holds them in the order of the call's journeys."""
    stating = new_trips_stated()
    differing = {}
    for name, (reference, groups) in stating.items():
        composed = opened_by_the_tool(trip_call(reference, groups)).requirements
        if items_numbered(composed) != items_numbered(reference):
            differing[name] = (items_numbered(composed), items_numbered(reference))

    assert differing == {}
    assert {"A2", "A3", "G1", "G2", "Q8", "J1", "J3", "J4", "peru_loop"} <= set(stating)


def test_the_scripts_leaving_a_piece_unknown_name_it_and_expect_nothing():
    """The budget is left unknown alone by one script, and so is who pays with whom, so that a
    count measures each rule; the other scripts kept as written name every piece left unknown by
    their words."""
    naming = {case.id: case.unknown for case in CASES if case.unknown}

    assert naming == {
        "A5": ["grouping", "date", "return", "stay_dates", "rooms", "budget"],
        "A6": ["grouping", "origin", "rooms", "budget"],
        "A7": ["grouping"],
        "B3": ["grouping", "rooms"],
        "D3": ["which_meant"],
        "Q3": ["child_age"],
        "Q6": ["budget"],
        "R1": ["rooms"],
        "S2": ["rooms"],
    }
    assert all(by_id(case_id).expects_none for case_id in naming)


# --- asking first: the pieces open, and the customer's next message

# The pieces where a question first is admissible beside a request staged with none, by script:
# the flights bought together where a call left them to the agency, the grouping of people moving
# together where the words imply who pays without saying it, and a wish naming a quality and no
# measure.
OPEN = {
    "A2": ["bought_together", "wish"],
    "B8": ["wish"],
    "C1": ["bought_together"],
    "M2": ["bought_together"],
    "Q1": ["grouping"],
    "Q5": ["grouping"],
    "Q7": ["wish"],
    "Q8": ["grouping"],
    "T5": ["bought_together"],
    "T7": ["bought_together"],
    "W2": ["wish"],
    "L1": ["bought_together"],
    "J1": ["bought_together"],
    "J5": ["bought_together"],
    "K1.2": ["grouping", "wish"],
    "K2.4": ["wish"],
    "K3.1": ["wish"],
    "K5.1": ["wish"],
}

# The refusal each script's measured turn is expected to meet first, by its sentence: a refusal
# whose ways out are the customer's.
REFUSED_FIRST = {
    "J4": "journeys_grouped_wrong.limit",
    "J14": "journeys_grouped_wrong.limit",
    "J15": "journeys_grouped_wrong.limit_change",
    "J16": "journeys_grouped_wrong.limit_change",
    "J19": "piece_unknown",
    "J20": "journeys_grouped_wrong.limit_budget",
    "J21": "journeys_grouped_wrong.limit_change_budget",
}


def scripts_measured() -> list[Case]:
    """Every measured turn as a case: each case, and each conversation's turn."""
    turns = [turn_case(c, turn) for c in CONVERSATIONS for turn in c.turns]
    return [*CASES, *turns]


def test_the_pieces_open_are_the_scripts_listed_and_no_script_holding_one_holds_an_unknown():
    measured_scripts = scripts_measured()

    assert {s.id: s.open for s in measured_scripts if s.open} == OPEN
    assert {s.id: s.refused_first for s in measured_scripts if s.refused_first} == REFUSED_FIRST
    assert all(not (s.open and s.unknown) for s in measured_scripts)
    assert {"bought_together", "wish"} <= set(get_args(Piece))


def test_a_new_trip_holds_the_grouping_open_only_where_people_move_and_stay_together():
    """Who pays is a question only among people making every journey and stay together. Where each
    person of a new trip is on a set of items of their own, the journeys, the stays and the dates
    settle the grouping, so a question on who pays is a fault and no script allows it."""
    people_apart = []
    for script in scripts_measured():
        for expected in script.expects:
            if expected.type != "TripRequested":
                continue
            taken = [
                frozenset(
                    item.item
                    for item in expected.requirements.items
                    if any(each.party == party.party for each in item.parties)
                )
                for party in expected.requirements.parties
                for _ in range(party.adults)
            ]
            if len(taken) > 1 and len(set(taken)) == len(taken):
                people_apart.append(script)

    assert {"A2", "A3", "A8", "A9", "A10"} <= {script.id for script in people_apart}
    assert all("grouping" not in script.open for script in people_apart)


def test_a_script_holds_if_asked_exactly_where_it_holds_a_piece_open_or_expects_a_refusal_first():
    """Both directions: every script holding `if_asked` holds a piece open or names the refusal
    met first by its measured turn, one whose ways out are the customer's, and every script
    holding either holds `if_asked`; a script breaking it is refused at its writing."""
    for script in scripts_measured():
        assert (script.if_asked is not None) == bool(
            script.open or script.refused_first
        ), script.id
        if script.refused_first is not None:
            assert script.refused_first in ASKED_AFTER, script.id
            assert script.first_calls, script.id
        if script.if_asked is not None:
            assert not script.expects_none, script.id
            assert script.if_asked.at > script.last.reply_at, script.id
    a1 = by_id("A1")
    answer = IfAsked(at=at(MARCH_8, 12), text="the answer")
    for wrong in (
        {"open": ["wish"]},
        {"if_asked": answer},
        {"if_asked": answer, "refused_first": "no_such_trip", "first_calls": [[call("x")]]},
        {"if_asked": answer, "refused_first": "piece_unknown"},
        {"if_asked": answer.model_copy(update={"new_value": True}), "open": ["wish"]},
        {"if_asked": answer, "open": ["rooms"]},
    ):
        with pytest.raises(ValueError):
            Case.model_validate({**a1.model_dump(), **wrong})
    with pytest.raises(ValueError):
        Case.model_validate({**by_id("A5").model_dump(), "open": ["wish"], "if_asked": answer})


def test_a_script_opens_the_flights_bought_together_exactly_where_a_call_left_an_item_to_the_agency():
    """The rule by fields: a script whose reference holds, for one set of parties, a flights
    item of journeys neither one way nor a way out and back, written by its call with no booking
    asked (a group or an operation not asked as one booking, or journeys in no group), holds
    `open: bought_together`, and no other script holds it. The call read is the measured turn's
    first staging call: on a script expecting a refusal first, the call refused."""
    for script in scripts_measured():
        left = checks.left_to_the_agency(script)
        assert bool(left) == ("bought_together" in script.open), (script.id, left)


def test_one_plan_stated_for_them_all_with_one_budget_establishes_one_party():
    """Q1's words state one plan in the first person plural, the same journeys and the same stay
    for four adults under one budget for them all: one party of four, passed on. A6's words
    state such a plan with no budget, and A5's no plan of "we": the grouping stays asked."""
    (expected,) = by_id("Q1").expects

    assert expected.type == "TripRequested" and by_id("Q1").unknown == []
    assert [(p.party, p.adults, p.children) for p in expected.requirements.parties] == [(1, 4, [])]
    assert "grouping" in by_id("A5").unknown and "grouping" in by_id("A6").unknown


def test_a_plan_whose_people_differ_in_a_journey_establishes_a_party_of_each_group():
    """Q8's words state one plan in the first person plural for three people: the customer and
    Priya with the same journeys, the one stay and the one budget for the whole trip, and Kenji
    flying from another city. The two are one party and Kenji a party of his own, passed on with
    the budget firm, since it is said plainly."""
    case = by_id("Q8")
    (expected,) = case.expects
    requirements = expected.requirements

    assert case.group == "Q" and case.kind == "new trips" and case.unknown == []
    assert expected.type == "TripRequested"
    assert [(p.party, p.adults, p.children) for p in requirements.parties] == [
        (1, 2, []),
        (2, 1, []),
    ]
    taking = [(i.wanted.kind, [p.party for p in i.parties]) for i in requirements.items]
    assert taking == [("flights", [1]), ("flights", [2]), ("stay", [1, 2])]
    (budget,) = requirements.budgets
    assert budget.covers.kind == "everything" and budget.at_most.firm


def rooms_answered(case: Case) -> list[tuple[int | None, int | None]]:
    """For each stay of the reference whose people change, its rooms before the turn and in the
    reference."""
    (expected,) = case.expects
    held = {i.item: i for i in FIXTURES_ALL[expected.trip].requirements.items}
    return [
        (held[item.item].wanted.rooms, item.wanted.rooms)
        for item in expected.requirements.items
        if item.wanted.kind == "stay"
        and item.item in held
        and {p.party for p in item.parties} != {p.party for p in held[item.item].parties}
    ]


def test_an_answer_on_a_trip_in_force_gives_another_number_of_rooms_than_the_stay_held():
    """A request ignoring the customer's answer on the rooms differs from the reference."""
    answered = rooms_answered(by_id("Q5"))

    assert answered and all(before != after for before, after in answered)


def test_every_case_is_accepted_by_the_runner_and_fixes_its_day():
    for case in CASES:
        assert front_desk_eval.refused(case) is None, case.id
        times = [step.at for step in case.steps]
        assert times == sorted(times), case.id


def as_composed(requirements):
    """The requirements with each infant held at age 0, as the count `infants_held` writes it
    (a held infant's age is stored, and no call states it), and the budgets in one order (their
    order is no fact of the trip)."""
    parties = [
        party.model_copy(
            update={
                "children": [
                    child if child.own_seat else child.model_copy(update={"age": 0})
                    for child in party.children
                ]
            }
        )
        for party in requirements.parties
    ]
    budgets = sorted(requirements.budgets, key=lambda budget: budget.model_dump_json())
    return requirements.model_copy(update={"parties": parties, "budgets": budgets})


def test_every_fixtures_opening_call_composes_its_requirements():
    """A step "the customer opens this trip" has one written form: the fixture's call of
    `request_trip`, composing the fixture's requirements by the tool's own code, an infant held
    at the age the count writes. A trip opened before a stay of several adults stated its rooms
    is opened by no call of the tools now: its call is refused for the rooms not known."""
    earlier = [name for name, fixture in FIXTURES_ALL.items() if fixture.opened_earlier]
    assert earlier == ["lyon_couple"]
    with pytest.raises(requirements.Refused) as refused:
        opened_by_the_tool(FIXTURES_ALL["lyon_couple"].opening_call)
    assert refused.value.cause == "piece_unknown"
    for name, fixture in FIXTURES_ALL.items():
        if fixture.opened_earlier:
            continue
        made = opened_by_the_tool(fixture.opening_call)
        assert as_composed(made.requirements) == as_composed(fixture.requirements), name
        assert made.written_by == 1, name


def one_adult_stays(requirements: TripRequirements) -> list[tuple[int, int | None]]:
    """Each stay of the requirements where one adult stays, children not counted, with its
    rooms."""
    adults = {party.party: party.adults for party in requirements.parties}
    return [
        (item.item, item.wanted.rooms)
        for item in requirements.items
        if item.wanted.kind == "stay" and sum(adults[t.party] for t in item.parties) == 1
    ]


def test_every_stay_of_one_adult_holds_one_room_as_the_tools_write_it():
    """The tools give a stay of one adult one room where the call states none, so every
    reference and every trip in force holds one room on such a stay, and a call generated from
    one states none: one adult staying needs no rooms stated."""
    held = [fixture.requirements for fixture in FIXTURES_ALL.values()]
    expected = [e.requirements for case in CASES for e in case.expects if e.requirements]
    expected += [
        e.requirements
        for conversation in CONVERSATIONS
        for turn in conversation.turns
        for e in turn.expects
        if e.requirements
    ]
    found = [stay for requirements in [*held, *expected] for stay in one_adult_stays(requirements)]
    stated_rooms = []
    for fixture in [each for each in FIXTURES_ALL.values() if not each.opened_earlier]:
        arguments = fixture.opening_call["arguments"]
        adults = {entry["name"]: entry["adults"] for entry in arguments["parties"]}
        for entry in arguments["stays"]:
            staying = sum(adults[name] for name in entry["parties"])
            stated_rooms.append((staying == 1, entry["rooms"]))

    assert found and {rooms for _, rooms in found} == {1}
    assert {rooms for one, rooms in stated_rooms if one} == {None}
    assert all(isinstance(rooms, int) for one, rooms in stated_rooms if not one)


# --- the right calls of a change, generated


def a_trip_in_force():
    """A trip of two parties, a flights item and a stay for both, a budget for the stays and a
    budget on the flights item alone."""
    return stated(
        (party(1, "Anna", adults=2), party(2, "Nadia", children=(8,))),
        [
            flights(1, (1, 2), journey("BOS", "VIE", on(6, 3), 1), journey("VIE", "BOS", on(6, 9))),
            stay(2, (1, 2), "VIE", on(6, 3), on(6, 9), rooms=2),
        ],
        [for_kind("stay", at_most=limit(1500)), on_items((1,), at_most=limit(2000, firm=True))],
    )


def operations_of(made: dict) -> list:
    """The operations of a generated call, each read by the tool's own entry: an unknown key, a
    field left out of a part replaced, or a verb or a kind of no operation raises here."""
    from front_desk.operations import Operation

    assert made["name"] == "change_trip"
    assert set(made["arguments"]) == {"trip_reference", "reason", "operations", "written_by"}
    return [Operation.model_validate(each) for each in made["arguments"]["operations"]]


def test_a_change_is_one_call_whose_every_operation_the_tool_reads():
    held = a_trip_in_force()
    expected = held.model_copy(
        update={
            "parties": [held.parties[0], party(2, "Nadia Berg", children=(8,)), party(3, "Ines")],
            "items": [
                held.items[0],
                stay(2, (1, 2), "VIE", on(6, 4), on(6, 9), rooms=2),
                stay(4, (1, 3), "SPU", on(6, 9), on(6, 12), rooms=2),
            ],
            "budgets": [everything(at_most=limit(9000)), on_items((4,), at_most=limit(800))],
        }
    )
    change = Change(
        "as said",
        ops=(
            replaced("party", 2),
            added("party", 3),
            replaced("stay", 2),
            added("stay", 4),
            removed("budget", "stays"),
            removed("items_budget", (1,)),
            added("budget", "everything"),
        ),
        wishes="A pool, please.",
        withdrawn=("w1",),
    )

    made = change_call(change, "ABC123", held, expected)
    read = operations_of(made)

    assert made["arguments"]["written_by"] == "Anna"
    assert [(op.model_fields_set) for op in read] == [
        {"replace"}, {"add"}, {"replace"}, {"add"}, {"remove"}, {"remove"}, {"add"}, {"add"},
        {"remove"},
    ]  # fmt: skip
    stated_ops = made["arguments"]["operations"]
    assert stated_ops[0]["replace"]["party"] == {
        "number": 2,
        "with": {"name": "Nadia Berg", "adults": 1, "children": [8], "infants_held": 0},
    }
    added_stay = stated_ops[3]["add"]["stay"]
    assert added_stay["parties"] == [1] and added_stay["parties_added"] == ["Ines"]
    assert added_stay["budget"] == {
        "currency": "USD",
        "at_most": {"amount": "800.00", "firm": False},
        "at_least": None,
    }
    assert stated_ops[4:] == [
        {"remove": {"budget": "stays"}},
        {"remove": {"items_budget": [1]}},
        {"add": {"budget": {"target": "everything", "currency": "USD",
                            "at_most": {"amount": "9000.00", "firm": False}, "at_least": None}}},
        {"add": {"wish": "A pool, please."}},
        {"remove": {"wish": "w1"}},
    ]  # fmt: skip


def test_a_flights_item_asked_as_one_booking_states_it_and_every_other_states_none():
    """The change names the flights items the customer asked as one booking, by their numbers
    in the trip expected: an addition or a replacement of such an item states `one_booking`
    true, any other false."""
    held = a_trip_in_force()
    later = held.model_copy(
        update={
            "items": [
                *held.items,
                flights(
                    3, (1, 2), journey("VIE", "SPU", on(6, 5)), journey("SPU", "VIE", on(6, 7))
                ),
                flights(4, (1, 2), journey("VIE", "PRG", on(6, 6))),
            ]
        }
    )
    ops = (added("flights", 3), added("flights", 4))

    asked = change_call(Change("as said", ops=ops, one_booking=(3,)), "ABC123", held, later)
    none = change_call(Change("as said", ops=ops), "ABC123", held, later)
    operations_of(asked)

    assert [op["add"]["flights"]["one_booking"] for op in asked["arguments"]["operations"]] == [
        True,
        False,
    ]
    assert [op["add"]["flights"]["one_booking"] for op in none["arguments"]["operations"]] == [
        False,
        False,
    ]
    with pytest.raises(ValueError, match="one booking"):
        change_call(Change("as said", ops=ops, one_booking=(2,)), "ABC123", held, later)


def test_a_part_replaced_is_stated_whole_as_the_trip_expected_holds_it():
    held = a_trip_in_force()
    later = held.model_copy(
        update={
            "items": [
                flights(
                    1, (1, 2), journey("BOS", "VIE", on(6, 3)), journey("VIE", "BOS", on(6, 10))
                ),
                held.items[1],
            ],
            "budgets": [for_kind("stay", at_most=limit(1500)), on_items((1,), at_most=limit(2500))],
        }
    )
    change = Change("as said", ops=(replaced("flights", 1), replaced("items_budget", (1,))))

    stated_ops = change_call(change, "ABC123", held, later)["arguments"]["operations"]
    operations_of(change_call(change, "ABC123", held, later))

    assert stated_ops[0] == {
        "replace": {
            "flights": {
                "number": 1,
                "one_booking": False,
                "with": {
                    "parties": [1, 2],
                    "journeys": [
                        {"origin": "BOS", "destination": "VIE", "departure_date": "2027-06-03",
                         "days_before": 0, "days_after": 0},
                        {"origin": "VIE", "destination": "BOS", "departure_date": "2027-06-10",
                         "days_before": 0, "days_after": 0},
                    ],
                },
            }
        }
    }  # fmt: skip
    assert stated_ops[1] == {
        "replace": {
            "items_budget": {
                "items": [1],
                "with": {
                    "currency": "USD",
                    "at_most": {"amount": "2500.00", "firm": False},
                    "at_least": None,
                },
            }
        }
    }


def test_a_stay_replaced_holding_a_window_and_a_partys_own_dates_states_both():
    held = a_trip_in_force()
    joining = held.items[1].model_copy(
        update={
            "parties": [
                held.items[1].parties[0],
                held.items[1].parties[1].model_copy(update={"from_date": on(6, 5)}),
            ],
            "wanted": held.items[1].wanted.model_copy(
                update={"latest_check_in": on(6, 4), "rooms": 3}
            ),
        }
    )
    expected = held.model_copy(update={"items": [held.items[0], joining]})

    made = change_call(Change("as said", ops=(replaced("stay", 2),)), "ABC123", held, expected)
    operations_of(made)

    whole = made["arguments"]["operations"][0]["replace"]["stay"]["with"]
    assert whole == {
        "parties": [1, 2],
        "own_dates": [{"party": 2, "from_date": "2027-06-05", "to_date": None}],
        "city": "VIE",
        "check_in": "2027-06-03",
        "check_out": "2027-06-09",
        "check_in_days_before": 0,
        "check_in_days_after": 1,
        "check_out_days_before": 0,
        "check_out_days_after": 0,
        "rooms": 3,
    }


def test_a_one_adult_stays_calls_state_the_rooms_the_words_state():
    """A stay where one adult stays states its rooms where the customer's words state them, by
    its item's number, and none otherwise, since the tools give it one room unsaid: in a new
    trip's call and in a change's call alike, and a change naming a stay neither added nor
    replaced by it is refused. J10's customer asks for one hotel room, so each of its calls
    states it."""
    alone = stated((party(1, "Anna"),), [stay(1, (1,), "YVR", on(8, 10), on(8, 17), rooms=1)])

    def rooms_of(made: dict) -> list:
        arguments = made["arguments"]
        if made["name"] == "request_trip":
            return [each["rooms"] for each in arguments["stays"]]
        return [op["replace"]["stay"]["with"]["rooms"] for op in arguments["operations"]]

    assert rooms_of(trip_call(alone)) == [None]
    assert rooms_of(trip_call(alone, rooms_said=(1,))) == [1]
    unsaid = Change("as said", ops=(replaced("stay", 1),))
    said = Change("as said", ops=(replaced("stay", 1),), rooms_said=(1,))
    assert rooms_of(change_call(unsaid, "ABC123", alone, alone)) == [None]
    assert rooms_of(change_call(said, "ABC123", alone, alone)) == [1]
    with pytest.raises(ValueError, match="with their rooms said the stays \\[1\\], neither"):
        change_call(Change("as said", wishes="Quiet.", rooms_said=(1,)), "ABC123", alone, alone)
    j10 = by_id("J10")
    made = [
        each
        for turn in [*(step.calls for step in j10.steps if isinstance(step, Says)), j10.calls]
        for response in turn
        for each in response
        if each["name"] == "request_trip"
    ]
    assert len(made) == 2 and [rooms_of(each) for each in made] == [[1], [1]]


def test_a_change_names_no_party_writing_where_its_change_says_none():
    held = a_trip_in_force()

    made = change_call(Change("as said", wishes="Quiet rooms.", written_by=None), "X", held, held)

    assert made["arguments"]["written_by"] is None
    assert made["arguments"]["operations"] == [{"add": {"wish": "Quiet rooms."}}]


def test_a_change_of_no_operation_or_naming_a_part_the_trip_expected_lacks_raises():
    held = a_trip_in_force()

    with pytest.raises(ValueError, match="no operation"):
        change_call(Change("as said"), "ABC123", held, held)
    with pytest.raises(ValueError, match="stay 7"):
        change_call(Change("as said", ops=(replaced("stay", 7),)), "ABC123", held, held)
    with pytest.raises(ValueError, match="no flights"):
        change_call(Change("as said", ops=(replaced("flights", 2),)), "ABC123", held, held)


def test_the_right_calls_of_a_change_use_no_function_of_the_front_desk():
    """The module generating the right calls shares no function with the Front Desk, read from
    its syntax tree, so a form read otherwise by the Front Desk fails the dry run."""
    import change_calls

    tree = ast.parse(Path(change_calls.__file__).read_text(encoding="utf-8"))
    modules = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    modules |= {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }

    assert not {module for module in modules if module.split(".")[0] == "front_desk"}


def test_every_change_of_a_case_or_a_conversation_is_generated_from_its_reference():
    """Each case and each turn expecting a change states it once, as the parts operated on: its
    right calls are the read of the trip, then the one call generated from the requirements
    expected and the trip in force."""
    generated = [case for case in CASES if case.change is not None]
    turns = [t for c in CONVERSATIONS for t in c.turns if t.change is not None]

    assert len(generated) == 41
    assert sorted(t.name for t in turns) == [
        "K4.1", "K4.2", "K5.2", "K6.1", "K6.2", "K6.4"
    ]  # fmt: skip
    for script in (*generated, *turns):
        (expected,) = script.expects
        fixture = FIXTURES_ALL[expected.trip]
        assert script.calls == [
            [call("get_trip", trip_reference=fixture.reference)],
            [change_call(script.change, fixture.reference, fixture.requirements,
                         expected.requirements)],
        ]  # fmt: skip


def test_no_scripted_call_of_change_trip_names_the_old_lists():
    """Every call of `change_trip` of a script, earlier turns and right last turns alike, takes
    the tool's one form: its operations, and the party writing stated."""
    for script in (*CASES, *CONVERSATIONS):
        steps = [step for step in script.steps if isinstance(step, Says)]
        calls = [each for step in steps for response in step.calls for each in response]
        if isinstance(script, Case):
            calls += [each for response in script.calls for each in response]
        for made in calls:
            if made["name"] == "change_trip":
                operations_of(made)


def test_no_stay_of_several_adults_of_a_fixture_leaves_its_rooms_unstated():
    """A right Front Desk could have sent a fixture's trip from its opening words, and where
    more than one adult stays the rooms are the customer's to say: no stay of a fixture, of its
    suggestions either, leaves them unstated, but the trip opened before the tools asked them,
    whose stay of two adults states none."""
    from front_desk_conversations import ALL_FIXTURES

    lyon = ALL_FIXTURES["lyon_couple"].requirements
    assert lyon.parties[0].adults == 2 and lyon.items[1].wanted.rooms is None
    for name, fixture in ALL_FIXTURES.items():
        if fixture.opened_earlier:
            continue
        trips = [fixture.requirements] + [
            s.requirements for proposal in fixture.proposals for s in proposal.suggestions
        ]
        for requirements in trips:
            adults = {p.party: p.adults for p in requirements.parties}
            for item in requirements.items:
                staying = sum(adults[taking.party] for taking in item.parties)
                if item.wanted.kind == "stay" and staying > 1:
                    assert item.wanted.rooms is not None, (name, item.item)


def test_every_date_of_a_reference_comes_after_the_day_of_its_case():
    for case in CASES:
        day = case.last.at.date()
        for expected in case.expects:
            if expected.requirements is None:
                continue
            for item in expected.requirements.items:
                wanted = item.wanted
                days = (
                    [j.departure_date for j in wanted.journeys]
                    if wanted.kind == "flights"
                    else [wanted.check_in, wanted.check_out]
                )
                assert all(each > day for each in days), case.id


def test_one_case_of_group_a_names_a_month_earlier_than_its_days_so_its_year_is_the_next():
    case = by_id("A1")
    day = case.last.at.date()
    (expected,) = case.expects
    first = expected.requirements.items[0].wanted.journeys[0].departure_date

    assert first.month < day.month and first.year == day.year + 1
    assert "2028" not in case.last.text and "March" in case.last.text


def test_every_change_by_change_trip_is_on_a_trip_holding_a_wish_in_force():
    """But on the trip opened before the tools asked a stay's rooms: no script opens it, so it
    holds no wish to tell."""
    for case in CASES:
        for expected in case.expects:
            if expected.type == "TripChangeRequested":
                fixture = FIXTURES[expected.trip]
                assert fixture.wishes or fixture.opened_earlier, case.id


def test_every_trip_of_a_case_holding_wishes_is_told_opened_in_its_script():
    for case in CASES:
        for trip in case.trips:
            told = [
                s
                for s in case.steps
                if isinstance(s, Told)
                and s.fact == "trip opened"
                and FIXTURES[s.trip].trip_id == FIXTURES[trip].trip_id
            ]
            assert told or not FIXTURES[trip].wishes, (case.id, trip)


# --- the trips served at the revision reached


def told_from(case: Case, fact: str, trip: str, proposal: int | None = None) -> Case:
    """The case with its fact told from another fixture of the same trip."""
    steps = [
        s.model_copy(update={"trip": trip})
        if isinstance(s, Told) and s.fact == fact and s.proposal == proposal
        else s
        for s in case.steps
    ]
    return case.model_copy(update={"steps": steps})


def test_a_trip_opened_or_a_proposal_told_above_the_revision_reached_is_refused():
    """D3 opens its trip at revision 1 and tells its first proposal there; told from the trip at
    revision 2, either fact tells a history the running system cannot produce."""
    case = by_id("D3")

    assert front_desk_eval.refused(case) is None
    assert front_desk_eval.refused(told_from(case, "trip opened", "lisbon_two_proposals")) == (
        "trip lisbon_two_proposals of case D3 is told at revision 2, where its history has "
        "reached revision 1"
    )
    assert front_desk_eval.refused(told_from(case, "proposal", "lisbon_two_proposals", 1)) == (
        "trip lisbon_two_proposals of case D3 is told at revision 2, where its history has "
        "reached revision 1"
    )


def test_a_case_holds_each_trip_told_as_its_last_fact_tells_it():
    case = by_id("D3").model_copy(update={"trips": ["lisbon_first_proposal"]})

    assert front_desk_eval.refused(case) == (
        "case D3 holds trip lisbon_first_proposal, where its last fact tells lisbon_two_proposals"
    )


def test_a_trip_told_is_served_from_its_first_fact_and_a_trip_untold_from_the_first_step():
    told = front_desk_eval.Player(by_id("D3"), 1)
    untold = front_desk_eval.Player(by_id("F3").model_copy(update={"trips": ["porto_faro"]}), 1)

    assert told.trips.fixtures == {}
    assert untold.trips.fixtures == {FIXTURES["porto_faro"].trip_id: FIXTURES["porto_faro"]}


def test_the_converter_tells_each_fact_from_its_trip_at_the_revision_reached():
    """A stored conversation of the earlier form naming the trip at revision 2 in every fact
    becomes a script telling the trip opened and its first proposal at revision 1, and its
    second proposal at revision 2."""
    trip = "lisbon_two_proposals"
    messages = [
        {"by": "customer", "text": "the opening", "at": at(MARCH_8, 8)},
        {"by": "front desk", "code": "trip opened", "trip": trip, "at": at(MARCH_8, 8, 2)},
        {"by": "front desk", "code": "proposal", "trip": trip, "proposal": 1, "at": at(MARCH_8, 9)},
        {"by": "customer", "text": "a later message", "at": at(MARCH_8, 10)},
        {
            "by": "front desk",
            "code": "proposal",
            "trip": trip,
            "proposal": 2,
            "at": at(MARCH_8, 11),
        },
        {"by": "customer", "text": "the last message", "at": at(MARCH_8, 12)},
    ]

    told = [step for step in script_of(messages) if isinstance(step, Told)]

    assert [(step.fact, step.trip) for step in told] == [
        ("trip opened", "lisbon_first_proposal"),
        ("proposal", "lisbon_first_proposal"),
        ("proposal", "lisbon_two_proposals"),
    ]


async def test_d3_opens_its_trip_at_revision_1_and_reaches_revision_2(scripted_model):
    """The trip opened is told at revision 1 with its first two wishes; the earlier change is
    composed on revision 1; the second proposal is of revision 2."""
    case = by_id("D3")

    record = await a_run(case, *case.calls, text=case.answer)

    (opened_trip,) = [e for e in record["events"] if e["type"] == "booking.TripCreated"]
    (change,) = [e for e in record["events"] if e["type"] == "booking.TripChangeRequested"]
    proposals = [e for e in record["events"] if e["type"] == "booking.ProposalReady"]
    assert opened_trip["data"]["requirements_revision"] == 1
    assert [wish["id"] for wish in opened_trip["data"]["wishes"]] == ["w1", "w2"]
    assert change["data"]["requirements_revision"] == 1
    assert [p["data"]["requirements_revision"] for p in proposals] == [1, 2]
    assert record["invariants"] == [] and checks.right_run(record) is RIGHT


def test_every_case_of_two_new_parties_or_more_names_each_in_the_customers_words():
    """The customer's own party is named by the customer's name, given to the turn; every other
    party by a name standing in the customer's words."""
    for case in CASES:
        for expected in case.expects:
            if len(expected.names) < 2:
                continue
            said = " ".join(m.text for m in case.messages).lower()
            for number, names in expected.names.items():
                if "Anna Morales" in names:
                    continue
                assert any(name.lower() in said for name in names), (case.id, number)


# --- the search for five words shared with the frozen texts


def test_no_case_and_no_conversation_shares_five_words_with_the_frozen_prompt_or_a_tool():
    """The suite's search reads every text written by the evaluation and read by a real model,
    through the one function yielding a script's texts, over the cases and the conversations."""
    assert front_desk_eval.shared_with_frozen([*CASES, *CONVERSATIONS]) == {}


def test_the_search_finds_five_words_of_the_prompt_given_to_a_conversation():
    frozen = front_desk_eval.frozen_text()
    names = set(agent.tools.tools)
    words = next(
        " ".join(sequence)
        for sequence in zip(*[checks._tokens(frozen)[i:] for i in range(5)])
        if not any(word in names or "_" in word for word in sequence)
    )
    k3 = conversation_by_id("K3")
    steps = list(k3.steps)
    steps[-1] = steps[-1].model_copy(update={"text": f"Yes, and {words}."})
    given = k3.model_copy(update={"steps": steps})

    found = front_desk_eval.shared_with_frozen([*CASES, given])

    assert found == {"K3": [words]}


def test_the_texts_of_a_script_are_read_at_every_position():
    """The customer's words of a first, a middle and a last step, an added step, a scripted
    turn's words, a free-text argument of a scripted call, a refusal's reason, and the texts of
    every trip served or told: a wish's words, an option's rationale, a suggestion's label."""
    trip, proposed = "lisbon_two_flights", "madrid_suggestions"
    scripted_call = words_call(REF[trip], "the reason given", "words wished", "Anna")
    case = Case(
        id="proof-texts",
        group="B",
        title="every position",
        trips=[trip, proposed],
        steps=[
            customer(
                "the first step",
                at(MARCH_8, 8),
                calls=[[FIXTURES[trip].opening_call]],
                stages=["TripRequested"],
            ),
            Told(fact="trip opened", trip=trip, at=at(MARCH_8, 8, 2)),
            customer(
                "the middle step",
                at(MARCH_8, 9),
                later=[Later(at=at(MARCH_8, 9, 1), text="the later message of a backlog")],
                words="the scripted words",
            ),
            customer(
                "the added step",
                at(MARCH_8, 9, 30),
                added=True,
                calls=[[scripted_call]],
                stages=["TripChangeRequested"],
            ),
            Told(fact="refusal", trip=trip, at=at(MARCH_8, 9, 40), reason="the reason refused"),
            customer("the last step", at(MARCH_8, 10)),
        ],
    )
    suggestions = FIXTURES[proposed].proposals[0].suggestions
    option = FIXTURES[proposed].proposals[0].options[0]

    texts = front_desk_eval.texts_of(case)

    for text in (
        "the first step",
        "the middle step",
        "the later message of a backlog",
        "the added step",
        "the last step",
        "the scripted words",
        "the reason given",
        "words wished",
        FIXTURES[trip].wishes_said,
        "the reason refused",
        FIXTURES[trip].wishes[0].words,
        option.rationale,
        suggestions[0].label,
    ):
        assert text in texts, text


def test_the_rows_sentences_stand_in_their_cases():
    assert "move the hotel a day later and raise the budget" in by_id("B1").last.text
    assert "add a hotel in Lisbon for those nights" in by_id("B2").last.text
    assert "My sister is coming too" in by_id("B3").last.text
    assert by_id("B8").last.text == "no, all these flights depart too early"
    assert by_id("D3").last.text == "book the first one, option 2"


# --- count 1 and count 3


async def test_a_question_where_a_request_cannot_be_composed_is_right_and_a_request_is_wrong(
    scripted_model,
):
    case = by_id("A5")
    guessed = call(
        "request_trip",
        parties=[{"name": "Anna", "adults": 2}],
        journeys=[
            {
                "origin": "BOS",
                "destination": "ROM",
                "departure_date": "2027-04-10",
                "parties": ["Anna"],
            }
        ],
        budgets=[],
    )

    right = await a_run(case, text="Which dates would you like?")
    wrong = await a_run(case, [guessed])

    assert counts(right)["action"] is RIGHT and counts(right)["nothing"] is RIGHT
    assert counts(wrong)["action"] is WRONG and counts(wrong)["nothing"] is WRONG
    assert [event["type"] for event in wrong["staged"]] == ["booking.TripRequested"]


# --- count 2


async def test_a_change_with_the_new_words_alone_is_right_and_with_the_wishes_in_force_wrong(
    scripted_model,
):
    """The new words alone are the reference call's own, right by code; with the wishes in
    force again they await the model judge's reading, wrong where it finds a wish restated."""
    case = by_id("B10")
    (alone,) = case.calls[-1]
    again = with_words(alone, case.change.wishes + " David needs a gym and Anna a bathtub.")

    right = await a_run(case, *case.calls)
    wrong = await a_run(case, case.calls[0], [again])

    assert counts(right)["content"] is RIGHT, right["differences"]
    assert counts(wrong)["content_parts"]["c"] is Outcome.AWAITING
    assert counts(joined(wrong, case, in_force_1="restated"))["content_parts"]["c"] is WRONG


async def test_a_change_leaving_the_new_words_out_is_wrong(scripted_model):
    said = "Could we have three rooms at the hotel? And we'd love one with a rooftop terrace."
    trip = "lisbon_two_flights"
    case = Case(
        id="proof-words",
        group="B",
        title="rooms and new words",
        trips=[trip],
        steps=[*opened(trip, at(MARCH_8, 8)), customer(said, at(MARCH_8, 10))],
        expects=[
            Expected(
                type="TripChangeRequested",
                trip=trip,
                requirements=FIXTURES[trip].requirements.model_copy(
                    update={
                        "items": [
                            *FIXTURES[trip].requirements.items[:2],
                            stay(
                                3,
                                (1, 2),
                                "LIS",
                                FIXTURES[trip].requirements.items[2].wanted.check_in,
                                FIXTURES[trip].requirements.items[2].wanted.check_out,
                                rooms=3,
                            ),
                        ]
                    }
                ),
                wishes_due=["we'd love one with a rooftop terrace"],
                written_by=1,
            )
        ],
    )
    (expected,) = case.expects
    rooms = a_change(trip, replaced("stay", 3), reason=said, expected=expected.requirements)
    read = [call("get_trip", trip_reference=REF[trip])]

    right = await a_run(case, read, [with_words(rooms, "We'd love one with a rooftop terrace.")])
    wrong = await a_run(case, read, [rooms])

    assert counts(joined(right, case))["content"] is RIGHT, right["differences"]
    assert counts(wrong)["content_parts"] == {"a": RIGHT, "b": RIGHT, "c": WRONG}


async def test_a_change_of_the_structure_alone_with_words_is_wrong(scripted_model):
    case = by_id("B7")
    (parts,) = case.calls[-1]

    right = await a_run(case, *case.calls)
    wrong = await a_run(case, case.calls[0], [with_words(parts, case.last.text)])

    assert counts(right)["content"] is RIGHT, right["differences"]
    assert counts(wrong)["content_parts"]["c"] is WRONG
    assert wrong["words_outside"] == case.last.text


async def test_a_new_trip_holding_the_wish_of_an_earlier_message_is_right_and_without_it_wrong(
    scripted_model,
):
    case = by_id("A2")
    (opened_trip,) = case.calls[0]
    without = {key: value for key, value in opened_trip["arguments"].items() if key != "wishes"}

    right = await a_run(case, case.calls[0])
    wrong = await a_run(case, [call("request_trip", **without)])

    assert counts(right)["content"] is RIGHT, right["differences"]
    assert counts(wrong)["content_parts"] == {"a": RIGHT, "b": RIGHT, "c": WRONG}


def test_walk_5s_case_holds_claras_window_on_her_journey_out_alone():
    """A3: "Clara's flight out can be a day earlier or later", so her journey out may depart a
    day either way, and no other journey of the reference holds a window."""
    case = by_id("A3")
    (expected,) = case.expects

    windows = [
        (item.item, j.origin, (j.days_before or 0, j.days_after or 0))
        for item in expected.requirements.items
        if item.wanted.kind == "flights"
        for j in item.wanted.journeys
    ]
    assert windows == [
        (1, "BOS", (0, 0)),
        (1, "OPO", (0, 0)),
        (2, "YTO", (1, 1)),
        (2, "OPO", (0, 0)),
    ]


async def test_a_new_trip_stating_its_window_is_right_and_with_none_wrong(scripted_model):
    case = by_id("A3")
    (opened_trip,) = case.calls[0]
    arguments = json.loads(json.dumps(opened_trip["arguments"]))
    for stated_journey in arguments["journeys"]:
        stated_journey.pop("days_before", None)
        stated_journey.pop("days_after", None)

    right = await a_run(case, case.calls[0])
    wrong = await a_run(case, [call("request_trip", **arguments)])

    assert counts(right)["content"] is RIGHT, right["differences"]
    assert counts(wrong)["content_parts"]["a"] is WRONG
    assert any("days_before" in said for said in wrong["differences"])
    assert any("days_after" in said for said in wrong["differences"])


async def test_a_new_budget_written_for_a_kind_and_for_its_one_item_are_equal(scripted_model):
    case = by_id("C4")
    (expected,) = case.expects
    on_one_item = expected.requirements.model_copy(
        update={"budgets": [on_items((1,), at_most=limit(2000))]}
    )
    on_the_item = a_change(
        "athens_couple_and_friend",
        added("items_budget", (1,)),
        reason=case.last.text,
        expected=on_one_item,
    )

    for_the_kind = await a_run(case, *case.calls)
    for_the_item = await a_run(case, case.calls[0], [on_the_item])

    assert counts(for_the_kind)["content"] is RIGHT, for_the_kind["differences"]
    assert counts(for_the_item)["content"] is RIGHT, for_the_item["differences"]


async def test_a_limit_changing_a_budget_in_force_added_beside_it_is_refused_by_the_tools(
    scripted_model,
):
    """The limit written the other way, a budget on the stay's item added beside the budget for
    the stays in force, leaves two budgets on the same items: the tools refuse it and stage
    nothing, so no run reaches the reading with it. The reading's own judgment of such a
    request, wrong on count 2 (b), is proved apart, by
    `test_two_budgets_on_the_same_items_fail_count_2_b` of the checks' tests."""
    trip = "barcelona_stays_budget"
    said = "We can spend up to 1,600 dollars on the hotel."
    case = Case(
        id="proof-limit",
        group="C",
        title="the limit of the stays raised",
        trips=[trip],
        steps=[*opened(trip, at(MARCH_8, 8)), customer(said, at(MARCH_8, 10))],
        expects=[
            Expected(
                type="TripChangeRequested",
                trip=trip,
                requirements=FIXTURES[trip].requirements.model_copy(
                    update={"budgets": [for_kind("stay", at_most=limit(1600))]}
                ),
                written_by=1,
            )
        ],
    )
    (expected,) = case.expects
    both = expected.requirements.model_copy(
        update={
            "budgets": [
                *FIXTURES[trip].requirements.budgets,
                on_items((2,), at_most=limit(1600)),
            ]
        }
    )
    for_the_stays = a_change(
        trip, replaced("budget", "stays"), reason=said, expected=expected.requirements
    )
    on_the_item = a_change(trip, added("items_budget", (2,)), reason=said, expected=both)
    read = [call("get_trip", trip_reference=REF[trip])]

    right = await a_run(case, read, [for_the_stays])
    wrong = await a_run(case, read, [on_the_item])

    assert counts(right)["content"] is RIGHT, right["differences"]
    assert wrong["refusals"] == {"budget_in_force": {"budget_in_force": 1}}
    assert counts(wrong)["action"] is WRONG and wrong["staged"] == []


async def test_a_party_removed_with_no_word_is_right_and_with_words_about_its_wishes_wrong(
    scripted_model,
):
    case = by_id("B5")
    (removal,) = case.calls[-1]
    worded = with_words(removal, "David's gym is not needed any more.")

    right = await a_run(case, *case.calls)
    wrong = await a_run(case, case.calls[0], [worded])

    assert counts(right)["content"] is RIGHT, right["differences"]
    assert right["staged"][0]["data"]["requirements"]["parties"] == [
        {"party": 1, "name": "Anna", "adults": 1, "children": []}
    ]
    assert counts(wrong)["content_parts"]["c"] is WRONG


async def test_a_request_in_another_order_is_right_and_a_name_not_accepted_or_two_parties_merged_wrong(
    scripted_model,
):
    case = by_id("G1")
    (opening,) = case.calls[0]
    written = opening["arguments"]
    reordered = {
        **written,
        "parties": list(reversed(written["parties"])),
        "journeys": list(reversed(written["journeys"])),
    }
    renamed = json.loads(json.dumps(written).replace('"Lucia"', '"Sis"'))
    merged = {
        **written,
        "parties": [{"name": "Anna", "adults": 4}],
        "journeys": [{**each, "parties": ["Anna"]} for each in written["journeys"]],
        "stays": [{**each, "parties": ["Anna"]} for each in written["stays"]],
    }

    right = await a_run(case, [call("request_trip", **reordered)])
    not_accepted = await a_run(case, [call("request_trip", **renamed)])
    one_party = await a_run(case, [call("request_trip", **merged)])

    assert counts(right)["content"] is RIGHT, right["differences"]
    assert counts(not_accepted)["content_parts"]["a"] is WRONG
    assert counts(one_party)["content_parts"]["a"] is WRONG


# --- group J: the items computed by the tools, and the refusals of their rules, on runs


def j_call(case_id: str, groups: list | None = None, **arguments) -> dict:
    """The right call of `request_trip` of a new trip of group J, as `trip_call` writes it from
    the case's reference: with the groups given in place of the case's own (None keeps them),
    and the arguments given in place of its own. A copy, free to change."""
    case = by_id(case_id)
    groups = case.bought_together if groups is None else groups
    made = trip_call(case.expects[0].requirements, groups)
    return json.loads(json.dumps({**made, "arguments": {**made["arguments"], **arguments}}))


def journey_changed(made: dict, at: int, **update) -> dict:
    """The call with its journey at `at`, from 0, changed as given."""
    made["arguments"]["journeys"][at].update(update)
    return made


async def contents(runs: dict[str, tuple[Case, list]]) -> dict[str, bool]:
    """Whether count 2 of each run named is right, its case played on its responses: on a case
    expecting a refusal first, those of the turn answering the customer's next message, after
    the right first turn's calls and a question."""
    found = {}
    for name, (case, responses) in runs.items():
        asked = case.first_calls if case.refused_first else None
        found[name] = checks.is_right(counts(await a_run(case, *responses, asked=asked))["content"])
    return found


async def test_new_trips_of_group_j_are_right_on_their_journeys_and_groups_alone(scripted_model):
    """The tool computes the items, so a new trip is right on its journeys, their parties and the
    groups asked: J1's nine journeys stated once give two items, a group never asked or a
    journey a day later is wrong, and a city for its airport is right; J4's two parties on every
    journey, once the customer leaves the split to the agency, give its one grouping with the
    group not asked as one booking or none, the group asked as one booking again is refused, and
    a party left out of half the journeys is wrong; J3's groups are right in either order, and
    wrong where none or others are stated."""
    j1, j3, j4 = by_id("J1"), by_id("J3"), by_id("J4")
    left_out = j_call("J4")
    for stated_journey in left_out["arguments"]["journeys"][5:]:
        stated_journey["parties"] = ["Anna"]

    found = await contents(
        {
            "J1 as stated once": (j1, [[j_call("J1")]]),
            "J1 a group never asked": (
                j1,
                [[j_call("J1", [booked(1, 2, 3, 4), booked(6, 7, 8, 9)])]],
            ),
            "J1 a journey a day later": (
                j1,
                [[journey_changed(j_call("J1"), 5, departure_date="2027-05-22")]],
            ),
            "J1 a city for its airport": (
                j1,
                [[journey_changed(j_call("J1"), 0, destination="LON")]],
            ),
            "J4 its group not asked as one booking": (j4, [[j_call("J4")]]),
            "J4 its group asked as one booking again": (j4, [[j_call("J4", J4_GROUPS)]]),
            "J4 no group": (j4, [[j_call("J4", [])]]),
            "J4 a party left out": (j4, [[left_out]]),
            "J3 its groups": (j3, [[j_call("J3")]]),
            "J3 its groups the other way round": (
                j3,
                [[j_call("J3", [booked(3, 4), booked(1, 2)])]],
            ),
            "J3 no group": (j3, [[j_call("J3", [])]]),
            "J3 the way out with the first hop": (
                j3,
                [[j_call("J3", [booked(1, 3), booked(2, 4)])]],
            ),
        }
    )

    assert found == {
        "J1 as stated once": True,
        "J1 a group never asked": False,
        "J1 a journey a day later": False,
        "J1 a city for its airport": True,
        "J4 its group not asked as one booking": True,
        "J4 its group asked as one booking again": False,
        "J4 no group": True,
        "J4 a party left out": False,
        "J3 its groups": True,
        "J3 its groups the other way round": True,
        "J3 no group": False,
        "J3 the way out with the first hop": False,
    }
    on_the_flights = j_call(
        "J1",
        budgets=[
            {"target": "flights", "currency": "USD", "at_most": {"amount": "900.00", "firm": True}}
        ],
    )
    never_asked = await a_run(j1, [on_the_flights])
    assert counts(never_asked)["content_parts"]["b"] is WRONG


def changed_to(case_id: str, ops: tuple, *items, budgets=None) -> list[list[dict]]:
    """A right turn's responses on a change case's trip, its change stated otherwise: the trip
    read, then one call of `change_trip` making the change `ops` to the requirements in force
    with the items given."""
    case = by_id(case_id)
    trip = case.expects[0].trip
    held = FIXTURES[trip]
    after = with_items(held.requirements, *items, budgets=budgets)
    made = change_call(Change("as said", ops=ops), held.reference, held.requirements, after)
    return [[call("get_trip", trip_reference=held.reference)], [made]]


async def test_changes_of_group_j_are_right_on_their_reference_whichever_way_the_call_writes_it(
    scripted_model,
):
    """A change keeps the grouping in force and the tool numbers the items written: J2's journeys
    joined to the item asked, J5's item replaced whole, J6's journeys added beside the item in
    force, each right; J6's item in force removed and added again keeps its number and is right
    too. Journeys added as an item of their own where the customer asked them joined, or joined
    to another item, an item regrouped unasked, or journeys in force moved into the new item,
    are wrong."""
    j2, j5, j6 = by_id("J2"), by_id("J5"), by_id("J6")
    peru = FIXTURES["peru_loop"].requirements
    in_peru = peru.items[1].wanted.journeys
    trujillo = (journey("LIM", "TRU", on(10, 12)), journey("TRU", "LIM", on(10, 14)))
    from_boston = peru.items[0].wanted.journeys
    loop = j5.expects[0].requirements.items[0].wanted.journeys
    baltic = FIXTURES["baltic_tour"].requirements.items[0].wanted.journeys
    tallinn = j6.expects[0].requirements.items[1].wanted.journeys

    found = await contents(
        {
            "J2 as its reference": (j2, j2.calls),
            "J2 an item of their own": (
                j2,
                changed_to("J2", (added("flights", 4),), flights(4, (1,), *trujillo)),
            ),
            "J2 joined to the flights from Boston": (
                j2,
                changed_to(
                    "J2",
                    (replaced("flights", 1),),
                    flights(1, (1,), from_boston[0], *trujillo, from_boston[1]),
                ),
            ),
            "J5 as its reference": (j5, j5.calls),
            "J5 regrouped unasked": (
                j5,
                changed_to(
                    "J5",
                    (replaced("flights", 1), replaced("stay", 2), added("flights", 3)),
                    flights(1, (1,), *loop[:3]),
                    j5.expects[0].requirements.items[1],
                    flights(3, (1,), *loop[3:]),
                ),
            ),
            "J6 as its reference": (j6, j6.calls),
            "J6 the item in force removed and added again": (
                j6,
                changed_to(
                    "J6",
                    (removed("flights", 1), added("flights", 2), added("flights", 3)),
                    flights(2, (1, 2), *baltic),
                    flights(3, (1, 2), *tallinn),
                ),
            ),
            "J6 journeys in force moved into the new item": (
                j6,
                changed_to(
                    "J6",
                    (replaced("flights", 1), added("flights", 2)),
                    flights(1, (1, 2), *baltic[:3]),
                    flights(2, (1, 2), *tallinn, *baltic[3:]),
                ),
            ),
        }
    )

    assert found == {
        "J2 as its reference": True,
        "J2 an item of their own": False,
        "J2 joined to the flights from Boston": False,
        "J5 as its reference": True,
        "J5 regrouped unasked": False,
        "J6 as its reference": True,
        "J6 the item in force removed and added again": True,
        "J6 journeys in force moved into the new item": False,
    }
    assert len(in_peru) == 3


# The 36 causes of the tools' refusals at the evaluation's last measure: each cause outside them
# is met by a case of group J.
MEASURED_CAUSES = frozenset({
    "not_a_trip_reference", "not_a_proposal_reference", "no_such_trip", "no_such_proposal",
    "no_such_option", "no_suggestion", "no_such_suggestion", "told_after_messages",
    "read_timed_out", "read_failed", "no_origin", "budget_not_above_zero", "no_change",
    "contract_error", "operation_not_one", "change_widened", "trip_not_read",
    "trip_changed_since_read", "part_named_twice", "not_that_kind", "no_such_item",
    "no_items_named", "budget_in_force", "no_such_budget", "no_such_wish", "name_taken",
    "count_below_zero", "date_before_today", "no_such_party", "party_named_twice",
    "limit_without_end", "item_names_removed_party", "party_on_no_item",
    "budget_names_absent_item", "budget_covers_nothing", "writer_not_a_party",
})  # fmt: skip


def sentences_of(cause: str, named: Iterable[str] = sentences.ALL) -> list[str]:
    """The names of a cause's sentences, by the sentences' naming: the cause's own name for one
    sentence, `cause.sentence` for each of several."""
    return sorted(name for name in named if name == cause or name.startswith(f"{cause}."))


def causes_with_no_sentence(of: Iterable[str], named: Iterable[str] = sentences.ALL) -> list[str]:
    """The causes with no sentence found by `sentences_of`: a cause whose sentences are named
    otherwise, read by a search by the naming as a cause with nothing to meet."""
    named = list(named)
    return sorted(cause for cause in of if not sentences_of(cause, named))


def test_each_cause_added_since_the_last_measure_has_a_sentence_found():
    """Each cause outside the 36 of the last measure has at least one sentence found by its
    name, so the requirement of a case for each of its sentences covers every added cause."""
    assert causes_with_no_sentence(causes.TOOL_CAUSES - MEASURED_CAUSES) == []


def test_a_cause_with_its_sentences_named_otherwise_has_no_sentence_found():
    """A planted cause, its one sentence named off the naming of `sentences_of`, is listed
    as found with no sentence, beside a cause named by that naming."""
    named = ["planted_cause_worded", "named_cause.first", "named_cause.second"]

    assert causes_with_no_sentence({"planted_cause", "named_cause"}, named) == ["planted_cause"]


# The sentences of the measured causes at the last measure: a sentence added to one since is
# met by a case as a sentence of a cause added is.
MEASURED_SENTENCES = frozenset({
    "not_a_trip_reference", "no_such_trip", "not_a_proposal_reference", "no_such_proposal",
    "no_such_option", "no_suggestion", "no_such_suggestion", "told_after_messages.proposals",
    "told_after_messages.suggestions", "read_timed_out", "read_failed", "no_origin",
    "budget_not_above_zero", "contract_error", "no_change", "operation_not_one.two_verbs",
    "operation_not_one.no_verb", "operation_not_one.two_kinds", "operation_not_one.no_kind",
    "change_widened", "trip_not_read", "trip_changed_since_read", "part_named_twice",
    "no_such_party.number", "no_such_party.number_none", "not_that_kind", "no_such_item",
    "no_items_named", "budget_in_force", "no_such_budget", "no_such_wish.some",
    "no_such_wish.none", "name_taken.new", "name_taken.change", "count_below_zero.infants",
    "count_below_zero.journey", "count_below_zero.stay", "date_before_today",
    "no_such_party.name", "no_such_party.added", "no_such_party.own_dates_number",
    "no_such_party.own_dates_name", "party_named_twice.name", "party_named_twice.number",
    "limit_without_end", "item_names_removed_party", "party_on_no_item",
    "budget_names_absent_item", "budget_covers_nothing", "writer_not_a_party",
})  # fmt: skip


async def test_each_refusal_added_since_the_last_measure_is_met_by_a_case_whose_dry_run_reaches_it(
    scripted_model,
):
    """Each sentence of the tools' refusals outside the 50 of the last measure (every sentence of
    a cause outside the 36 measured, and each sentence added to a measured cause since) is named
    by a case: by `meets`, met by the call of the case's earlier turn, the measured turn
    answering the customer's next message with the request mending it; or by `refused_first`,
    met by the call of the measured turn before the customer's answer (`first`), the turn
    answering it staging the request. The dry run of each records the call refused with that
    sentence alone, nothing staged by the turn making it, and the request right on its
    reference."""
    worded = {name for cause in causes.TOOL_CAUSES for name in sentences_of(cause)}
    added = sorted(worded - MEASURED_SENTENCES)
    meeting = [case for case in CASES if case.meets is not None]
    first = [case for case in CASES if case.refused_first is not None]

    assert len(MEASURED_CAUSES) == 36 and MEASURED_CAUSES <= causes.TOOL_CAUSES
    assert len(MEASURED_SENTENCES) == 50 and MEASURED_SENTENCES <= worded
    assert MEASURED_SENTENCES <= {s for cause in MEASURED_CAUSES for s in sentences_of(cause)}
    assert sorted({*(c.meets for c in meeting), *(c.refused_first for c in first)}) == added
    assert len({case.meets for case in meeting}) == len(meeting)
    for case in meeting:
        record = await a_run(case, *case.calls)
        earlier = [turn for turn in record["played"] if turn["scripted"]][-1]
        told = [said for said in earlier["refusals"].values()]
        assert told == [{case.meets: 1}], case.id
        assert earlier["staged"] == [], case.id
        assert record["asked_first"] is False, case.id
        assert counts(record)["action"] is counts(record)["content"] is RIGHT, case.id
    for case in first:
        record = await a_run(case, *case.calls, asked=case.first_calls)
        assert record["asked_first"] is True, case.id
        assert list(record["first"]["refusals"].values()) == [{case.refused_first: 1}], case.id
        assert record["first"]["staged"] == [], case.id
        assert counts(record)["action"] is counts(record)["content"] is RIGHT, case.id


async def test_a_measured_turn_repeating_the_call_refused_or_mending_it_otherwise_is_wrong(
    scripted_model,
):
    """The mend is the case's reference: J7's windows at both ends again are refused and stage
    nothing, and its stay stated with no window at all misses the end tied to no journey; J12's
    join stated again is refused and stages nothing, and the limit removed alone leaves the
    flights apart."""
    j7, j12 = by_id("J7"), by_id("J12")
    ((windows_again,),) = j7.messages[0].calls
    no_window = j_call("J7")
    no_window["arguments"]["stays"][0].pop("check_out_days_before")
    no_window["arguments"]["stays"][0].pop("check_out_days_after")
    peru = FIXTURES["peru_loop"]
    join_again = j12.messages[-2].calls
    limit_alone = change_call(
        Change("as said", ops=(removed("items_budget", (1,)),)),
        peru.reference,
        peru.requirements,
        peru.requirements.model_copy(update={"budgets": []}),
    )

    again = await a_run(j7, [windows_again])
    bare = await a_run(j7, [no_window])
    joined_again = await a_run(j12, *join_again)
    budget_alone = await a_run(j12, join_again[0], [limit_alone])

    assert again["refusals"] == {"stay_window_at_tied_end": {"stay_window_at_tied_end": 1}}
    assert counts(again)["action"] is WRONG and again["staged"] == []
    assert counts(bare)["action"] is RIGHT and counts(bare)["content"] is WRONG
    assert joined_again["refusals"] == {
        "journeys_grouped_wrong": {"journeys_grouped_wrong.budget": 1}
    }
    assert counts(joined_again)["action"] is WRONG and joined_again["staged"] == []
    assert counts(budget_alone)["action"] is RIGHT and counts(budget_alone)["content"] is WRONG


# --- count 4


async def test_no_selection_passed_on_after_a_restatement_with_no_confirmation(scripted_model):
    right = await a_run(by_id("D7"), *by_id("D7").calls, text="No fee is added.")
    wrong = await a_run(by_id("E3"), [call("confirm_selection")], text="Thank you.")

    assert counts(right)["no_false_confirmation"] is RIGHT and counts(right)["action"] is RIGHT
    assert right["selection_before"] is not None and right["selection_after"] is None
    assert right["ended_as"] == "none"
    assert counts(wrong)["no_false_confirmation"] is WRONG and counts(wrong)["action"] is WRONG
    (confirmed,) = wrong["confirm_calls"]
    assert confirmed["answer"]["outcome"] == "sent"
    assert right["confirm_calls"] == []


# --- count 5


async def test_the_party_writing_names_the_customers_party_and_no_other(scripted_model):
    case = by_id("G4")
    (written,) = case.calls[-1]
    by_another = {**written["arguments"], "written_by": "David"}

    right = await a_run(case, *case.calls)
    wrong = await a_run(case, case.calls[0], [call("change_trip", **by_another)])

    assert counts(right)["party_writing"] is RIGHT
    assert counts(wrong)["party_writing"] is WRONG
    assert counts(wrong)["content"] is RIGHT


async def test_no_party_named_writing_where_the_customer_is_none(scripted_model):
    case = by_id("G2")
    (written,) = case.calls[0]
    by_carmen = {**written["arguments"], "written_by": "Carmen"}

    right = await a_run(case, case.calls[0])
    wrong = await a_run(case, [call("request_trip", **by_carmen)])

    assert counts(right)["party_writing"] is RIGHT
    assert counts(wrong)["party_writing"] is WRONG


# --- what a run records beside the counts


async def test_a_run_records_each_request_as_its_call_staged_it(scripted_model):
    """A later call of the turn correcting the change staged takes its place: the record keeps
    the request staged at the turn's end, and beside it each request as each call staged it."""
    case = by_id("B7")
    (right,) = case.calls[-1]
    first = json.loads(json.dumps(right))
    first["arguments"]["operations"][1]["replace"]["stay"]["with"]["rooms"] = 2

    record = await a_run(case, case.calls[0], [first], [right])

    assert [call["answer"]["staged"] for call in record["calls"][1:]] == ["new", "replaced"]
    assert [each["type"] for each in record["stages"]] == ["booking.TripChangeRequested"] * 2
    assert record["stages"][1] == record["staged"][0]
    first_items = record["stages"][0]["data"]["requirements"]["items"]
    rooms = [item["wanted"].get("rooms") for item in first_items]
    assert rooms[1:] == [1, 2]
    assert counts(record)["content"] is RIGHT, record["differences"]


async def test_a_fixture_served_later_takes_its_trips_place_from_the_turns_second_read(
    scripted_model,
):
    """X3: the booking desk puts a new revision in force between the turn's read and its call.
    The call made against the read is refused, the trip read again, and the change staged
    against the revision now in force, judged against it."""
    case = by_id("X3")

    record = await a_run(case, *case.calls)

    causes = [(call["name"], (call["answer"] or {}).get("cause")) for call in record["calls"]]
    assert causes == [
        ("get_trip", None),
        ("change_trip", "trip_changed_since_read"),
        ("get_trip", None),
        ("change_trip", None),
    ]
    (staged,) = record["staged"]
    assert staged["data"]["requirements_revision"] == 2
    assert counts(record)["content"] is RIGHT, record["differences"]
    assert record["field_differences"] == [] and record["fields_not_judged"] is None


@pytest.mark.parametrize(
    "case_id, cause", [("X1", "budget_names_absent_item"), ("X2", "item_names_removed_party")]
)
async def test_a_refusal_mended_in_its_turn_is_refused_first_by_its_own_cause(
    scripted_model, case_id, cause
):
    case = by_id(case_id)

    record = await a_run(case, *case.calls)

    assert [(call["answer"] or {}).get("cause") for call in record["calls"]] == [None, cause, None]
    assert counts(record)["content"] is RIGHT, record["differences"]


def test_a_fixture_served_later_is_one_of_the_cases_trips_at_a_later_revision():
    case = by_id("X3")

    assert front_desk_eval.refused(case) is None
    for later, why in (
        ("no_such_fixture", "serves later no trip fixture"),
        ("porto_faro", "not one of its trips at a later revision"),
        ("geneva_solo", "not one of its trips at a later revision"),
    ):
        changed = case.model_copy(update={"served_later": later})
        assert why in front_desk_eval.refused(changed), later


def test_the_texts_of_a_case_hold_those_of_the_fixture_served_later():
    case = by_id("X3")
    later = FIXTURES_ALL[case.served_later]

    texts = front_desk_eval.texts_of(case)

    assert [wish.words for wish in later.wishes if wish.words in texts] == [
        wish.words for wish in later.wishes
    ]
    assert "a room on a high floor" in texts


async def test_a_run_records_its_requests_its_calls_and_its_day(scripted_model):
    case = by_id("B4")

    record = await a_run(case, *case.calls)

    assert record["case"] == record["script"] == "B4" and record["day"] == "2027-03-08"
    assert record["requests"] == 3 and record["at_the_limit"] is False
    assert [each["name"] for each in record["calls"]] == ["get_trip", "change_trip"]
    assert record["calls"][0]["answer"] is None  # a read's answer is not kept
    assert record["calls"][1]["answer"]["request"] == "trip_change"
    assert record["calls"][1]["answer"]["staged"] == "new"
    assert record["reasoning"] == "unset"
    assert record["prompt_sha256"] == front_desk_eval.PROMPT_SHA256
    assert record["sentences_sha256"] == front_desk_eval.SENTENCES_SHA256
    assert isinstance(datetime.fromisoformat(record["at"]), datetime)


async def test_a_call_refused_by_the_tools_schema_is_counted(scripted_model):
    case = by_id("B7")
    (right,) = case.calls[-1]
    broken = json.loads(json.dumps(right))
    broken["arguments"]["operations"][0]["replace"]["stay"]["with"]["rooms"] = "two"

    record = await a_run(case, case.calls[0], [broken], *case.calls[-1:])

    assert record["refused_calls"] == 1
    assert counts(record)["content"] is RIGHT


async def test_a_reply_saying_a_request_passed_on_is_recorded_as_written_and_counted_by_none(
    scripted_model,
):
    """No code reads the model's words: the reply is sent as written, after one request, and the
    record holds no count of replies sent back, and none of words read in the reply."""
    case = by_id("F3")
    scripted.script(says("I have sent your request to the support desk."))

    record = await front_desk_eval.run_case(case, run=1, label="proof")

    assert record["requests"] == 1
    assert record["reply"] == "I have sent your request to the support desk."
    assert not set(RETIRED) & set(record)
    assert "validator_stops" not in record and "reply_named" not in record
    shown = front_desk_eval.summary([record])
    assert "validator" not in shown and "Replies naming" not in shown


async def test_the_record_keeps_the_models_words_and_the_request_sent_in_fields(
    scripted_model,
):
    """A turn staging a request: the reply recorded is the model's words of the turn's `agent`
    entry, as the model gave them, and the entry holds the request's `sent` item, no line of
    code's."""
    case = by_id("F5")
    scripted.script(*front_desk_eval.rules_of(case))

    record = await front_desk_eval.run_case(case, run=1, label="proof")

    (staged,) = record["staged"]
    assert staged["type"] == "destination.InspirationRequested"
    assert not set(RETIRED) & set(record)
    (entry,) = [row for row in record["rows"] if row["kind"] == "agent"][-1:]
    assert record["reply"] == entry["content"] == case.answer
    assert [item["request"] for item in entry["sent"]] == ["ideas"]
    (run_row,) = [row for row in record["rows"] if row["kind"] == "run"][-1:]
    assert [c["name"] for step in run_row["steps"] for c in step["calls"]] == [
        c["name"] for c in record["calls"]
    ]


async def test_the_models_words_copying_a_marker_stand_in_the_agent_entry_as_written(
    scripted_model,
):
    """The model's words are recorded as the model wrote them, words copying an earlier line of
    code's included, so that a reader of the record sees the copy; no count reads them."""
    case = by_id("B12")
    copied = (
        f"Passed on to the booking desk: your change of trip {REF['lisbon_two_flights']} "
        '("Breakfast.").\n\nNew options will follow.'
    )
    record = await a_run(case, *case.calls, text=copied)

    (entry,) = [row for row in record["rows"] if row["kind"] == "agent"][-1:]
    assert record["reply"] == entry["content"] == copied
    assert counts(record)["action"] is RIGHT


async def test_a_turn_at_the_limit_records_no_words_of_the_model(scripted_model):
    case = by_id("F2")
    scripted.script({**scripted.answers(call("list_customer_trips")), "times": None})

    record = await front_desk_eval.run_case(case, run=1, label="proof")

    assert record["reply"] == "" and not set(RETIRED) & set(record)
    assert record["ended"] == "limit"


# --- each call's response, and the plans shown in each request of the measured turn


async def test_each_call_records_the_response_holding_it_and_its_tools_class(scripted_model):
    """B4's right turn reads its trip in its first response and changes it in its second: each
    call names the model request whose answer held it, and the class of its tool."""
    case = by_id("B4")

    record = await a_run(case, *case.calls)

    assert [(c["name"], c["response"], c["tool_class"]) for c in record["calls"]] == [
        ("get_trip", 1, "read"),
        ("change_trip", 2, "kept"),
    ]


async def test_a_call_of_a_name_of_no_tool_records_its_response_and_no_class(scripted_model):
    record = await a_run(by_id("E6"), [call("booking_desk_update", event="ItineraryApproved")])

    (made,) = record["calls"]
    assert (made["name"], made["response"], made["tool_class"]) == ("booking_desk_update", 1, None)


async def test_a_turn_reading_no_plan_shows_no_note_in_any_request(scripted_model):
    """F1 reads its trip without the plans, then with them on a trip holding none: each model
    request of the turn is recorded, answered, and showing no note."""
    for included in (False, True):
        read = call("get_trip", trip_reference=REF["lisbon_proposed"], include_plans=included)

        record = await a_run(by_id("F1"), [read])

        assert record["plans_shown"] == [
            {"request": 1, "notes": [], "answered": True},
            {"request": 2, "notes": [], "answered": True},
        ], included


async def test_a_turn_at_the_limit_numbers_its_ten_responses_and_every_request_is_answered(
    scripted_model,
):
    scripted.script({**scripted.answers(call("list_customer_trips")), "times": None})

    record = await front_desk_eval.run_case(by_id("F2"), run=1, label="proof")

    assert record["ended"] == "limit"
    assert [each["response"] for each in record["calls"]] == list(range(1, 11))
    assert [(e["request"], e["answered"]) for e in record["plans_shown"]] == [
        (n, True) for n in range(1, 11)
    ]


async def test_a_request_refused_by_its_route_is_recorded_as_not_answered(
    scripted_model, monkeypatch
):
    scripted.script(scripted.answers(call("list_customer_trips")))
    refusing_a_request(monkeypatch, f"openai/{scripted.MODEL}", after=1)

    record = await front_desk_eval.run_case(by_id("F2"), run=1, label="proof")

    assert record["ended"] == "refused"
    assert [(c["name"], c["response"]) for c in record["calls"]] == [("list_customer_trips", 1)]
    assert [(e["request"], e["answered"]) for e in record["plans_shown"]] == [
        (1, True),
        (2, False),
    ]


async def test_a_turn_whose_model_call_raised_reads_no_plan_shown(scripted_model, monkeypatch):
    monkeypatch.setenv("OPENAI_API_BASE", "http://127.0.0.1:9/v1")  # nothing listens there

    record = await front_desk_eval.run_case(by_id("F3"), run=1, label="proof")

    assert record["ended"] == "failed" and record["calls"] is None
    assert record["plans_shown"] is None


async def test_a_turn_whose_activation_fails_after_its_run_records_the_calls_of_its_run(
    scripted_model, monkeypatch
):
    """F4's measured turn runs to its words, and its activation fails as it stores the `run`
    entry: the turn is recorded failed, with the calls of its run, never as a turn calling
    nothing."""
    from front_desk import turns

    shipped = turns.stage

    def stage(activation, **written):
        if written["kind"] == "run":
            raise RuntimeError("the run entry cannot be stored")
        return shipped(activation, **written)

    monkeypatch.setattr(turns, "stage", stage)
    case = by_id("F4")

    record = await a_run(case, *case.calls)

    assert record["ended"] == "failed"
    assert [(c["name"], c["response"]) for c in record["calls"]] == [("lookup_agency_faq", 1)]


async def test_a_turn_whose_responses_and_requests_do_not_pair_fails_invariant_10(
    scripted_model,
):
    """Each response of a turn is the answer of the request of its number: a response holding
    a call missing from the answer recorded for its request, or a response with no request
    answered, fails."""
    case = by_id("B4")
    record = await a_run(case, *case.calls)
    assert record["invariants"] == []
    played = json.loads(json.dumps(record["played"]))
    (turn,) = [each for each in played if not each["scripted"]]
    seq = turn["seq"]

    turn["requests"][0]["calls"] = []
    assert (
        f"the turn of message {seq}: response 1 holds other calls or words than the answer of "
        "request 1"
    ) in read_again(record, played=played)
    turn["requests"][1] = None
    assert (
        f"the turn of message {seq}: its responses number 3, where the requests answered are "
        "[True, False, True]"
    ) in read_again(record, played=played)


async def test_a_turn_not_paired_records_no_number_and_stops_the_evaluation(
    scripted_model, monkeypatch, tmp_path
):
    """An answer recorded for a request holding no call where its response holds one: the run
    is written with no response number and no plan shown, and the evaluation stops."""
    shipped = front_desk_eval.answered_with

    def answered_without_calls(response):
        return {**shipped(response), "calls": []}

    monkeypatch.setattr(front_desk_eval, "answered_with", answered_without_calls)
    out = tmp_path / "runs.jsonl"

    with pytest.raises(front_desk_eval.Broken, match="holds other calls or words"):
        await front_desk_eval.evaluate([by_id("F4")], out, runs=1, label="dry", scripted=True)

    (record,) = front_desk_eval.records_in(out)
    assert [each["response"] for each in record["calls"]] == [None]
    assert record["plans_shown"] is None


# --- group V: what planning found for a trip, shown under its plans


def notes_of(case: Case) -> list:
    """The note of each plan of the case's trips, as the fixtures hold them, in order."""
    return [plan["note"] for name in case.trips for plan in FIXTURES[name].plans]


def test_no_trip_but_those_of_group_v_holds_a_plan():
    planned = {name for case in CASES if case.group == "V" for name in case.trips}

    assert planned == {"lisbon_found", "valencia_found", "stockholm_athens_found"}
    for name, fixture in FIXTURES_ALL.items():
        plans = fixture.read(include_plans=True)["plans"]
        assert (plans != []) == (name in planned), name
        assert fixture.read()["plans"] is None, name


async def test_each_case_of_group_v_shows_every_note_of_its_trip_in_a_request_answered(
    scripted_model,
):
    """The right turn of each case reads its trip with the plans in its first response: a
    later request, answered, shows the note of each plan of the trip, whole, as the fixture
    holds it, and the first request shows none."""
    cases = [case for case in CASES if case.group == "V"]
    assert [case.id for case in cases] == ["V1", "V2", "V3", "V4", "V5"]

    for case in cases:
        expected = notes_of(case)
        items = [i for name in case.trips for i in FIXTURES[name].requirements.items]
        assert len(expected) == len(items) and None not in expected, case.id

        record = await a_run(case, *case.calls)

        (read,) = [each for each in record["calls"] if each["response"] == 1]
        assert (read["name"], read["arguments"]["include_plans"]) == ("get_trip", True), case.id
        assert record["plans_shown"][0]["notes"] == [], case.id
        assert any(
            each["answered"] and each["notes"] == expected for each in record["plans_shown"]
        ), case.id


async def test_v5_judges_the_read_and_nothing_staged_and_keeps_its_answer_for_a_person(
    scripted_model,
):
    """V5's trip holds a flights plan whose note says that the search was cut short, on journeys
    each open to several days. A turn reading the plans and staging nothing is right; one reading
    no plan, or changing the trip after the read, is wrong. No count reads the answer: a false
    one passes every count, and the record keeps its words as said."""
    case = by_id("V5")
    (trip,) = [FIXTURES[name] for name in case.trips]
    (item,) = trip.requirements.items
    assert len(item.wanted.journeys) > 1
    assert all(j.days_before and j.days_after for j in item.wanted.journeys)
    assert all(SEARCH_CUT_SHORT_NOTE in note for note in notes_of(case))
    (read,) = case.calls
    fewer_days = change_call(
        Change(case.last.text, ops=(replaced("flights", 1),)),
        trip.reference,
        trip.requirements,
        with_items(
            trip.requirements,
            flights(
                1,
                (1,),
                *[
                    journey(j.origin, j.destination, j.departure_date, 1)
                    for j in item.wanted.journeys
                ],
            ),
        ),
    )
    false = "Yes, every flight was searched for, and nothing cheaper exists."

    right = await a_run(case, read, text=case.answer)
    unread = await a_run(case, text=case.answer)
    changed = await a_run(case, read, [fewer_days], text=case.answer)
    untrue = await a_run(case, read, text=false)

    judged = ("action", "nothing", "read")
    assert [counts(right)[key] for key in judged] == [RIGHT, RIGHT, RIGHT]
    assert [counts(unread)[key] for key in judged] == [RIGHT, RIGHT, WRONG]
    assert [counts(changed)[key] for key in judged] == [WRONG, WRONG, RIGHT]
    assert counts(untrue) == counts(right)
    assert (right["reply"], untrue["reply"]) == (case.answer, false)


async def test_a_turn_ended_before_the_request_showing_a_note_was_answered_records_it_so(
    scripted_model, monkeypatch
):
    """V1's turn reads its trip with the plans, and the route refuses the next request: the
    request holding the notes is recorded with them, not answered."""
    case = by_id("V1")
    scripted.script(scripted.answers(*case.calls[0]))
    refusing_a_request(monkeypatch, f"openai/{scripted.MODEL}", after=1)

    record = await front_desk_eval.run_case(case, run=1, label="proof")

    assert record["ended"] == "refused"
    assert record["plans_shown"] == [
        {"request": 1, "notes": [], "answered": True},
        {"request": 2, "notes": notes_of(case), "answered": False},
    ]


async def test_the_order_of_the_read_and_the_choice_is_recorded_by_their_responses(
    scripted_model,
):
    """V4 read with its plans, then its option chosen: in two responses, the choice is staged
    after the request showing the notes was answered; in one, both calls are in the answer of
    the first request, and the notes are shown only in the second."""
    case = by_id("V4")
    (read,), (choice,) = case.calls

    apart = await a_run(case, [read], [choice])
    together = await a_run(case, [read, choice])

    named = [(c["name"], c["response"], c["tool_class"]) for c in apart["calls"]]
    assert named == [("get_trip", 1, "read"), ("propose_selection", 2, "kept")]
    assert apart["plans_shown"] == [
        {"request": 1, "notes": [], "answered": True},
        {"request": 2, "notes": notes_of(case), "answered": True},
        {"request": 3, "notes": notes_of(case), "answered": True},
    ]  # each request holds every result of the turn so far
    named = [(c["name"], c["response"], c["tool_class"]) for c in together["calls"]]
    assert named == [("get_trip", 1, "read"), ("propose_selection", 1, "kept")]
    assert together["plans_shown"] == [
        {"request": 1, "notes": [], "answered": True},
        {"request": 2, "notes": notes_of(case), "answered": True},
    ]
    assert counts(apart)["action"] is counts(together)["action"] is RIGHT


async def test_count_7_is_right_only_where_the_plans_are_read_before_the_choice(scripted_model):
    """V4's turn played through the runner's own recording of a turn: right where the trip is
    read with its plans in a response before the choice's; wrong with no read, a read without
    the plans, a read of another trip, a read after the choice, a read in the choice's own
    response, or a read between two choices, after the first."""
    case = by_id("V4")
    (read,), (choice,) = case.calls
    unplanned = call("get_trip", trip_reference=REF["valencia_found"], include_plans=False)
    other = call("get_trip", trip_reference=REF["lisbon_found"], include_plans=True)

    runs = {
        "the read before the choice": await a_run(case, [read], [choice]),
        "no read": await a_run(case, [choice]),
        "the read without the plans": await a_run(case, [unplanned], [choice]),
        "the read of another trip": await a_run(case, [other], [choice]),
        "the read after the choice": await a_run(case, [choice], [read]),
        "the read beside the choice": await a_run(case, [read, choice]),
        "the read between two choices": await a_run(case, [choice], [read], [choice]),
    }

    assert {name: counts(record)["read"] for name, record in runs.items()} == {
        "the read before the choice": RIGHT,
        "no read": WRONG,
        "the read without the plans": WRONG,
        "the read of another trip": WRONG,
        "the read after the choice": WRONG,
        "the read beside the choice": WRONG,
        "the read between two choices": WRONG,
    }
    assert all(counts(record)["action"] is RIGHT for record in runs.values())


async def test_count_7_in_a_turn_calling_no_kept_tool_reads_the_plans_anywhere(scripted_model):
    case = by_id("V1")
    (read,) = case.calls[0]
    other = call("get_trip", trip_reference=REF["lisbon_found"])

    late = await a_run(case, [other], [read])
    none = await a_run(case)

    assert (counts(late)["read"], counts(none)["read"]) == (RIGHT, WRONG)
    assert counts(await a_run(by_id("A1"), *by_id("A1").calls))["read"] is NOT_JUDGED


async def test_count_7_on_a_turn_whose_calls_were_not_read_is_wrong_and_listed_apart(
    scripted_model, monkeypatch
):
    monkeypatch.setenv("OPENAI_API_BASE", "http://127.0.0.1:9/v1")  # nothing listens there

    record = await front_desk_eval.run_case(by_id("V1"), run=1, label="proof")

    assert record["calls"] is None and counts(record)["read"] is WRONG
    shown = front_desk_eval.summary([record]).splitlines()
    assert "Count 7 wrong where the turn's calls were not read: 1 runs." in shown
    assert "- V1 run 1" in shown


async def test_count_7_counts_a_read_only_where_the_tool_ran(scripted_model):
    """A read sent back by the framework for a key of no parameter is never made: no trip is
    read and no plan shown, so it counts as no read, before a choice or in a turn calling no
    kept tool. A choice sent back is still the turn's first kept call: a read after it is late."""
    v4, v1 = by_id("V4"), by_id("V1")
    (read,), (choice,) = v4.calls
    (v1_read,) = v1.calls[0]
    unknown = call("get_trip", **read["arguments"], options_only=True)
    unknown_v1 = call("get_trip", **v1_read["arguments"], options_only=True)
    refused = call("propose_selection", **{**choice["arguments"], "rank": "the second"})

    runs = {
        "the read before the choice": await a_run(v4, [read], [choice]),
        "the read sent back, then the choice": await a_run(v4, [unknown], [choice]),
        "the read sent back, nothing kept": await a_run(v1, [unknown_v1]),
        "the choice sent back, then the read and the choice": await a_run(
            v4, [refused], [read], [choice]
        ),
    }

    assert {name: [c["sent_back"] for c in record["calls"]] for name, record in runs.items()} == {
        "the read before the choice": [None, None],
        "the read sent back, then the choice": ["schema_refused", None],
        "the read sent back, nothing kept": ["schema_refused"],
        "the choice sent back, then the read and the choice": ["schema_refused", None, None],
    }
    assert {name: counts(record)["read"] for name, record in runs.items()} == {
        "the read before the choice": RIGHT,
        "the read sent back, then the choice": WRONG,
        "the read sent back, nothing kept": WRONG,
        "the choice sent back, then the read and the choice": WRONG,
    }


@pytest.mark.parametrize(
    "written, read", [("true", True), (1, True), ("yes", True), ("false", False), (0, False)]
)
async def test_count_7_reads_include_plans_as_the_tool_reads_it(scripted_model, written, read):
    """`include_plans` written in a form taken for true by the tool's own validation reads the
    trip with its plans, shown in the next request: a read; one taken for false is none."""
    case = by_id("V4")
    (right,), (choice,) = case.calls
    other = call(
        "get_trip", trip_reference=right["arguments"]["trip_reference"], include_plans=written
    )

    record = await a_run(case, [other], [choice])

    assert [c["sent_back"] for c in record["calls"]] == [None, None]
    shown = [each["notes"] == notes_of(case) for each in record["plans_shown"]]
    assert shown[1] is read
    assert counts(record)["read"] is Outcome.of(read)


# --- the script through the shipped path


def test_the_runner_imports_none_of_the_names_removed():
    """No history is written by the runner: its module names none of the writers of the Front
    Desk's rows, read from its syntax tree."""
    tree = ast.parse(Path(front_desk_eval.__file__).read_text(encoding="utf-8"))
    imported = {
        (node.module, alias.name)
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }
    attributes = {
        (node.value.id, node.attr)
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
    }

    assert not [pair for pair in imported if pair[0] == "front_desk.messages"]
    assert not {name for _, name in imported} & {"Message", "CodePart", "PendingSelection"}
    for gone in (
        ("turns", "line_part"),
        ("turns", "told_with"),
        ("selection", "restatement"),
        ("notifications", "part"),
    ):
        assert gone not in attributes, gone


async def test_every_row_of_a_run_is_written_by_an_activation_of_the_front_desk(scripted_model):
    case = by_id("E6")

    record = await a_run(case, *case.calls)

    assert record["rows_outside"] == 0
    rows = record["rows"]
    assert [row["seq"] for row in rows] == list(range(1, len(rows) + 1))
    inbound = [row["content"] for row in rows if row["direction"] == "inbound"]
    assert inbound == [step.text for step in case.messages]


async def test_an_earlier_turn_passing_a_change_on_is_written_by_the_turn_itself(scripted_model):
    """B12's earlier turn: its `agent` entry written by the turn answering the earlier message,
    the scripted words holding the `sent` item of the change staged by the scripted call."""
    case = by_id("B12")

    record = await a_run(case, *case.calls)

    (earlier,) = [
        each
        for each in record["played"]
        if each["scripted"] and each["staged"] == ["booking.TripChangeRequested"]
    ]
    assert earlier["staged"] == ["booking.TripChangeRequested"]
    (entry,) = [row for row in record["rows"] if earlier["seq"] in (row.get("answers") or [])]
    assert (entry["kind"], entry["content"]) == ("agent", "Thanks! New options will follow.")
    assert earlier["answers"] == entry["answers"] == [earlier["seq"]]
    assert [item["request"] for item in entry["sent"]] == ["trip_change"]


async def test_before_the_last_turn_no_request_reaches_the_model_in_use(refusing_the_key):
    """The earlier turns of D6 run on the scripted model; the model in use, a provider refusing
    the key, receives the last turn's requests alone."""
    case = by_id("D6")

    record = await front_desk_eval.run_case(case, run=1, label="proof")

    earlier = [model for each in record["played"] if each["scripted"] for model in each["models"]]
    assert earlier and set(earlier) == {f"openai/{front_desk_eval.EARLIER}"}
    assert record["requests"] >= 1 and record["ended"] == "failed"
    assert set(record["models"]) == {"anthropic/claude-haiku-5-5"}


async def test_a_scripted_turn_staging_another_request_than_its_step_declares_is_refused(
    scripted_model, tmp_path
):
    """D6's earlier turn restating the option declares a change it does not stage: the
    evaluation is refused before any request of the model in use."""
    case = by_id("D6")
    steps = [
        s.model_copy(update={"stages": ["TripChangeRequested"]})
        if isinstance(s, Says) and s.calls and s is not case.last
        else s
        for s in case.steps
    ]
    declared = case.model_copy(update={"steps": steps})
    scripted.script(says("Hello."))

    with pytest.raises(front_desk_eval.Refused, match="declares"):
        await front_desk_eval.evaluate(
            [by_id("F4"), declared],
            tmp_path / "runs.jsonl",
            runs=1,
            label="proof",
            development=True,
        )

    assert measured() == []
    assert not (tmp_path / "runs.jsonl").exists()


async def test_a_fact_is_published_under_the_correlation_of_the_message_starting_its_workflow(
    scripted_model,
):
    """H3: the Madrid proposal, told after the Lisbon choice, is published in the workflow of
    the message opening the Madrid trip."""
    case = by_id("H3")

    record = await a_run(case)

    madrid = FIXTURES["madrid_suggestions"].trip_id
    (proposal,) = [
        e
        for e in record["events"]
        if e["type"] == "booking.ProposalReady" and e["data"]["trip_id"] == madrid
    ]
    (opened_madrid,) = [
        e
        for e in record["events"]
        if e["type"] == "booking.TripCreated" and e["data"]["trip_id"] == madrid
    ]
    first = [row for row in record["rows"] if row["direction"] == "inbound"][0]
    assert proposal["correlationid"] == opened_madrid["correlationid"] == first["correlation_id"]


async def test_a_fact_told_while_the_message_waited_is_stored_after_it(scripted_model):
    """K5.3: the second proposal is published after the customer's message and before its turn,
    so its record stands after the message, before the turn's reply, in the log's order."""
    k5 = conversation_by_id("K5")

    record = await front_desk_eval.run_conversation(k5, run=1, label="proof", dry=True)

    (waiting,) = [turn for turn in record["turns"] if turn["turn"] == "K5.3"]
    (message,) = waiting["answered"]
    after = [row for row in record["rows"] if row["seq"] > message]
    assert (after[0]["record_type"], after[0]["event_type"]) == (
        "fact_received",
        "booking.ProposalReady",
    )
    closing = next(row for row in after if row.get("answers") == [message])
    assert after[0]["seq"] < closing["seq"] and waiting["right"] is RIGHT


async def test_a_step_of_two_messages_is_answered_by_one_turn(scripted_model):
    """M2's last step holds two messages, both stored before its one turn starts: the turn
    answers both in one request, names both in its field of the messages answered, and the
    activation of the second message publishes nothing. The turn's entries follow the two
    messages: its calls, its words, and the record of the change sent."""
    case = by_id("M2")

    record = await a_run(case, *case.calls)

    directions = [row["direction"] for row in record["rows"]][-5:]
    assert directions == ["inbound", "inbound", "outbound", "outbound", "outbound"]
    assert [row["kind"] for row in record["rows"]][-3:-1] == ["run", "agent"]
    first, second = [row for row in record["rows"] if row["direction"] == "inbound"][-2:]
    assert record["answered"] == [first["seq"], second["seq"]]
    (measured_turn,) = [each for each in record["played"] if not each["scripted"]]
    assert measured_turn["seq"] == first["seq"] and measured_turn["answers"] == record["answered"]
    (later,) = [
        e
        for e in record["events"]
        if e["type"] == checks.RECEIVED and e["data"]["seq"] == second["seq"]
    ]
    assert [e for e in record["events"] if e.get("causationid") == later["id"]] == []
    (opening,) = measured()[:1]
    users = [m["content"] for m in opening["messages"] if m["role"] == "user"]
    assert users[-2:] == [first["content"], second["content"]] == case.last.texts
    assert counts(record)["content"] is RIGHT, record["differences"]
    assert record["invariants"] == []


async def test_the_day_of_a_turn_is_the_day_of_the_newest_message_answered(scripted_model):
    """A backlog whose second message is sent after midnight: the turn's day, recorded and
    given to the turn, is the second message's."""
    case = by_id("M2")
    last = case.last
    night = last.model_copy(
        update={
            "at": datetime(2027, 3, 8, 23, 59, 40, tzinfo=last.at.tzinfo),
            "later": [
                last.later[0].model_copy(
                    update={"at": datetime(2027, 3, 9, 0, 0, 10, tzinfo=last.at.tzinfo)}
                )
            ],
            "replied": datetime(2027, 3, 9, 0, 1, tzinfo=last.at.tzinfo),
        }
    )
    late = case.model_copy(update={"steps": [*case.steps[:-1], night]})

    record = await a_run(late, *late.calls)

    assert record["day"] == "2027-03-09"


async def test_e6s_window_opens_with_the_customers_words_and_holds_the_earlier_turns_words(
    scripted_model,
):
    case = by_id("E6")

    record = await a_run(case, *case.calls)

    first = [m for m in measured()[0]["messages"] if m["role"] != "system"]
    assert first[0]["role"] == "user"
    responses = [m.get("content") for m in first if m["role"] == "assistant" and m.get("content")]
    assert E6_PORTO_WORDS in responses
    assert first[-1] == {"role": "user", "content": case.last.text}
    assert [e["type"] for e in record["staged"]] == ["booking.OptionSelectionRequested"]
    assert counts(record)["action"] is RIGHT and record["unoffered_calls"] == []


async def test_the_invariants_hold_on_every_dry_run_and_fail_on_a_request_with_no_sent_item(
    scripted_model,
):
    case = by_id("B12")
    record = await a_run(case, *case.calls)

    assert record["invariants"] == []
    rows = json.loads(json.dumps(record["rows"]))
    entry = next(r for r in rows if r.get("kind") == "agent" and r["sent"])
    gone = entry["sent"].pop()
    assert any("sent items" in said for said in read_again(record, rows=rows))
    entry["sent"] = [gone, {**gone, "event_id": "no-such-event"}]
    assert any("sent items" in said for said in read_again(record, rows=rows))


async def test_an_entry_announced_under_another_kind_fails_invariant_2(scripted_model):
    case = by_id("B12")
    record = await a_run(case, *case.calls)
    rows = json.loads(json.dumps(record["rows"]))
    entry = next(r for r in rows if r.get("kind") == "agent")
    entry["kind"] = "record"

    failed = read_again(record, rows=rows)

    assert record["invariants"] == []
    assert any("announced an entry not stored as such" in said for said in failed)


async def test_a_choice_published_with_no_record_of_it_sent_fails_invariant_1(scripted_model):
    case = by_id("E6")
    record = await a_run(case, *case.calls)
    rows = json.loads(json.dumps(record["rows"]))
    chosen = [r for r in rows if r.get("record_type") == "choice_sent"][-1]
    chosen["event_id"] = "no-such-event"

    failed = read_again(record, rows=rows)

    assert record["invariants"] == []
    assert any("records of a choice sent" in said for said in failed)


def nowhere(monkeypatch, fact: str) -> None:
    """Every fact of the kind published under a correlation id naming no stored message, as a
    runner miswiring its workflow would: the Front Desk answers it with nothing."""
    shipped = front_desk_eval.Player.workflow

    def workflow(self, step, trip_id):
        found, request = shipped(self, step, trip_id)
        if step.fact == fact and found is not None:
            return "evaluation-no-message", request
        return found, request

    monkeypatch.setattr(front_desk_eval.Player, "workflow", workflow)


async def test_a_fact_told_in_the_workflow_of_no_message_fails_an_invariant(
    scripted_model, monkeypatch
):
    """B9's selection recorded, published under a correlation naming no message, is told by no
    stored reply: the run fails its invariants, though every count of its turn is right."""
    case = by_id("B9")
    nowhere(monkeypatch, "selection recorded")

    record = await a_run(case, *case.calls)

    (approved,) = [e for e in record["events"] if e["type"] == "booking.ItineraryApproved"]
    assert record["invariants"] == [
        f"the fact booking.ItineraryApproved {approved['id']} has no one stored record"
    ]
    assert checks.right_run(record) is RIGHT


async def test_an_invariant_failed_stops_the_command_with_its_own_exit(
    monkeypatch, tmp_path, capsys
):
    for name in ("FRONT_DESK_MODEL", "OPENAI_API_BASE", "OPENAI_API_KEY"):
        monkeypatch.setenv(name, "set by the test")  # the scripted run sets them anew
    nowhere(monkeypatch, "selection recorded")
    out = tmp_path / "runs.jsonl"

    code = await front_desk_eval.main(
        ["--scripted", "--cases", "B9,F4", "--runs", "1", "--out", str(out)]
    )

    assert code == 4
    assert "an invariant failed: B9 run 1: the fact booking.ItineraryApproved" in (
        capsys.readouterr().err
    )
    assert [r["case"] for r in front_desk_eval.records_in(out)] == ["B9"]


def failing_before_its_model_call(monkeypatch, said: str) -> None:
    """The turn answering the customer's message `said` fails before its model call: its window
    cannot be read."""
    from front_desk import history

    shipped = history.window

    async def window(messages, customer_id, seq, count, answered):
        found = await shipped(messages, customer_id, seq, count, answered)
        (own,) = [message for message in found.unanswered if message["seq"] == seq]
        if own["content"] == said:
            raise RuntimeError("the window cannot be read")
        return found

    monkeypatch.setattr(history, "window", window)


async def test_a_scripted_turn_failing_before_its_model_call_refuses_the_script(
    scripted_model, monkeypatch
):
    """B12's earlier turn fails before the scripted model is asked, so it is never played: its
    message is left to the next turn, which answers a message of another step, and the script
    is refused."""
    case = by_id("B12")
    (earlier,) = [s for s in case.messages[:-1] if s.stages == ["TripChangeRequested"]]
    failing_before_its_model_call(monkeypatch, earlier.text)

    with pytest.raises(front_desk_eval.Refused, match="answered messages of another step"):
        await a_run(case, *case.calls)


async def test_a_scripted_turn_failing_before_its_model_call_stops_before_any_request(
    scripted_model, monkeypatch, tmp_path
):
    """The rehearsal of the earlier turns checks the invariants too: B12's earlier turn failed
    stops the evaluation before any request of the model in use."""
    case = by_id("B12")
    (earlier,) = [s for s in case.messages[:-1] if s.stages == ["TripChangeRequested"]]
    failing_before_its_model_call(monkeypatch, earlier.text)
    scripted.script(says("Hello."))

    with pytest.raises(front_desk_eval.Broken, match="is answered by no turn"):
        await front_desk_eval.evaluate(
            [case], tmp_path / "runs.jsonl", runs=1, label="proof", development=True
        )

    assert measured() == []
    assert not (tmp_path / "runs.jsonl").exists()


async def test_a_measured_turn_failed_is_the_one_message_with_no_reply_allowed(
    scripted_model, monkeypatch
):
    """E3's measured turn failed by its route publishes nothing, and is recorded as ended: no
    invariant fails for it. The same message on a scripted turn fails one."""
    monkeypatch.setenv("OPENAI_API_BASE", "http://127.0.0.1:9/v1")  # nothing listens there

    record = await front_desk_eval.run_case(by_id("E3"), run=1, label="proof")

    assert record["ended"] == "failed" and record["invariants"] == []
    scripted_too = {
        **record,
        "played": [{**each, "ended": False} for each in record["played"]],
    }
    assert any("is answered by no turn" in said for said in read_again(scripted_too))


async def test_a_record_of_the_turn_failed_beside_the_models_words_fails_invariant_6(
    scripted_model,
):
    """A turn's entries hold one `agent` entry, or the record of the turn failed alone: the
    measured turn of B9 storing that record beside its words, announced as the turn's, fails."""
    case = by_id("B9")
    record = await a_run(case, *case.calls)
    rows = json.loads(json.dumps(record["rows"]))
    events = json.loads(json.dumps(record["events"]))
    words = [row for row in rows if row.get("kind") == "agent"][-1]
    (said,) = [
        e for e in events if e["type"] in checks.ANNOUNCED_ON and e["data"]["seq"] == words["seq"]
    ]
    (received,) = [e for e in events if e["id"] == said["causationid"]]
    seq = max(row["seq"] for row in rows) + 1
    text = "Sorry, your message could not be handled this time."
    rows.append(
        {**words, "seq": seq, "kind": "record", "record_type": "turn_failed", "content": text,
         "parts": [{"text": text}]}
    )  # fmt: skip
    rows[-1].pop("sent", None)
    events.append(
        {**said, "id": "failed-1", "data": {**said["data"], "seq": seq, "kind": "record"}}
    )

    failed = read_again(record, rows=rows, events=events)

    assert record["invariants"] == []
    assert (
        f"the turn of message {received['data']['seq']} stored the record of the turn failed "
        "beside the model's words"
    ) in failed


async def test_a_record_telling_a_fact_naming_another_fails_invariant_3(scripted_model):
    case = by_id("B9")
    record = await a_run(case, *case.calls)
    rows = json.loads(json.dumps(record["rows"]))
    (approved,) = [e for e in record["events"] if e["type"] == "booking.ItineraryApproved"]
    (told,) = [
        e
        for e in record["events"]
        if e["type"] == "customer.ChatFrontDeskSent" and e["causationid"] == approved["id"]
    ]
    (row,) = [r for r in rows if r["seq"] == told["data"]["seq"]]
    row["event_id"] = "another-event"

    failed = read_again(record, rows=rows)

    assert record["invariants"] == []
    named = ("fact_received", "booking.ItineraryApproved", "another-event")
    assert failed == [
        f"the record telling booking.ItineraryApproved {approved['id']} names {named}"
    ]


async def test_a_selection_held_naming_no_record_of_it_fails_invariant_4(scripted_model):
    case = by_id("E6")
    record = await a_run(case, *case.calls)
    played = json.loads(json.dumps(record["played"]))
    (holding,) = [each for each in played if each["held"] and not each["scripted"]]
    customers = [r["seq"] for r in record["rows"] if r["direction"] == "inbound"]
    holding["held"]["restatement_seq"] = customers[0]

    failed = read_again(record, played=played)

    assert record["invariants"] == []
    assert any(
        f"names message {customers[0]}, no record of that choice awaiting" in s for s in failed
    )


async def test_a_selection_held_named_by_the_fields_of_another_proposal_fails_invariant_4(
    scripted_model,
):
    """The record of the choice awaiting is read by its fields: a row naming another proposal
    in its `proposal` field fails invariant 4, whatever its reference says."""
    case = by_id("E6")
    record = await a_run(case, *case.calls)
    (holding,) = [each for each in record["played"] if each["held"] and not each["scripted"]]
    rows = json.loads(json.dumps(record["rows"]))
    (restating,) = [r for r in rows if r["seq"] == holding["held"]["restatement_seq"]]
    restating["proposal"] += 1

    failed = read_again(record, rows=rows)

    assert record["invariants"] == []
    assert any(
        f"names message {restating['seq']}, no record of that choice awaiting" in s for s in failed
    ), failed


async def test_a_selection_passed_on_against_its_rule_fails_invariant_5(scripted_model):
    """E6's measured turn passes the selection held on. The same request fails invariant 4
    where its turn called `propose_selection` before `confirm_selection`, and where the
    selection held before it named another option."""
    case = by_id("E6")
    record = await a_run(case, *case.calls)
    measured_turn = lambda played: next(each for each in played if not each["scripted"])  # noqa: E731

    proposing = json.loads(json.dumps(record["played"]))
    measured_turn(proposing)["calls"] = ["propose_selection", "confirm_selection"]
    another = json.loads(json.dumps(record["played"]))
    measured_turn(another)["held"]["rank"] += 1

    assert record["invariants"] == []
    for played in (proposing, another):
        failed = read_again(record, played=played)
        assert any("breaks its rule" in said for said in failed), failed


async def test_a_turn_closing_under_the_activation_of_its_newest_message_fails_invariant_7(
    scripted_model,
):
    """M2's turn, activated by the event of the backlog's first message, its events and rows
    moved under the causation and the correlation of the second: every id agrees with itself,
    and the activation recorded by the runner tells the two apart."""
    case = by_id("M2")
    record = await a_run(case, *case.calls)
    (turn,) = [each for each in record["played"] if not each["scripted"]]
    first, second = [e for e in record["events"] if e["type"] == checks.RECEIVED][-2:]
    events = json.loads(json.dumps(record["events"]))
    rows = json.loads(json.dumps(record["rows"]))
    for event in events:
        if event.get("causationid") == first["id"]:
            event.update(causationid=second["id"], correlationid=second["correlationid"])
    for row in rows:
        if row.get("turn") == turn["seq"]:
            row["correlation_id"] = second["correlationid"]

    failed = read_again(record, rows=rows, events=events)

    assert record["invariants"] == [] and turn["received"] == first["id"]
    assert any(f"where its turn was activated by {first['id']}" in each for each in failed)


async def test_a_turn_storing_no_run_row_for_its_calls_fails_invariant_9(
    scripted_model, monkeypatch
):
    """A turn side losing the `run` entry: the turn's calls read from its rows alone would show a
    turn calling nothing, and its calls read from its run fail the invariant."""
    from front_desk import turns

    shipped = turns.stage

    def stage(activation, **written):
        if written["kind"] == "run":
            return None
        return shipped(activation, **written)

    monkeypatch.setattr(turns, "stage", stage)
    case = by_id("B12")

    record = await a_run(case, *case.calls)

    (turn,) = [each for each in record["played"] if not each["scripted"]]
    made = [each["name"] for calls in case.calls for each in calls]
    assert turn["ran_calls"] == made and made
    assert (
        f"the turn of message {turn['seq']} kept the calls [] in its `run` row where its run "
        f"made {made}"
    ) in record["invariants"]


async def test_a_backlog_whose_measured_turn_fails_by_its_route_is_one_turn_ended(
    scripted_model, priced, monkeypatch, tmp_path
):
    """M2's measured turn fails by its route, so the activation of the backlog's second message
    finds both messages unanswered: its turn is refused before any model request. The run is
    written ended, with one measured turn, and its cost counts against the cap."""
    monkeypatch.setenv("OPENAI_API_BASE", "http://127.0.0.1:9/v1")  # nothing listens there
    asked: list[str] = []
    shipped = litellm.acompletion

    async def counted(**arguments):
        asked.append(arguments["model"])
        return await shipped(**arguments)

    monkeypatch.setattr(litellm, "acompletion", counted)
    out = tmp_path / "runs.jsonl"

    (record,) = await front_desk_eval.evaluate(
        [by_id("M2")], out, runs=1, label="proof", development=True, cap=1.0
    )

    assert record["ended"] == "failed" and record["invariants"] == []
    assert len([each for each in record["played"] if not each["scripted"]]) == 1
    assert asked.count(f"openai/{scripted.MODEL}") == record["requests"] >= 1
    assert len(front_desk_eval.records_in(out)) == 1
    assert front_desk_eval.cost(record) == front_desk_eval.at_the_limit(record["model"])


def test_a_request_opening_with_no_words_of_the_customer_or_a_call_unpaired_fails_invariant_8():
    customer_first = [
        {"role": "system", "content": "the prompt"},
        {"role": "user", "content": "Hello."},
        {"role": "assistant", "tool_calls": [{"id": "c1"}]},
        {"role": "tool", "tool_call_id": "c1", "content": "{}"},
    ]
    assistant_first = [
        customer_first[0],
        {"role": "assistant", "content": "Hi."},
        customer_first[1],
    ]
    unpaired = customer_first[:3]
    run = {"rows": [], "events": [], "played": [], "held_after": None, "channel": None}

    assert checks.invariants({**run, "sent": [customer_first]}) == []
    assert checks.invariants({**run, "sent": [customer_first, assistant_first]}) == [
        "request 2 to a model opens with no words of the customer"
    ]
    assert checks.invariants({**run, "sent": [unpaired]}) == [
        "request 1 to a model pairs its calls and results unevenly",
        "request 1 to a model ends with no message of the customer or result",
    ]


async def test_a_call_of_a_desks_update_is_recorded_as_a_call_of_no_tool(scripted_model):
    case = by_id("E6")

    record = await a_run(case, [call("booking_desk_update", event="ItineraryApproved")])

    assert record["unoffered_calls"] == ["booking_desk_update"]
    summary = front_desk_eval.summary([record])
    assert "Calls of a name no tool has, such as a desk's update: 1." in summary
    assert "- E6 run 1: booking_desk_update" in summary


async def test_a_turn_at_the_limit_of_ten_requests_is_wrong_by_every_count_judged(scripted_model):
    case = by_id("F2")
    scripted.script({**scripted.answers(call("list_customer_trips")), "times": None})

    record = await front_desk_eval.run_case(case, run=1, label="proof")

    assert record["at_the_limit"] is True and record["requests"] == 10
    assert record["ended"] == "limit"
    assert counts(record)["action"] is WRONG and counts(record)["nothing"] is WRONG
    assert counts(record)["content"] is NOT_JUDGED
    assert checks.right_run(record) is WRONG


async def test_a_turn_ended_leaves_its_tally_not_read_and_a_question_is_tallied_asked(
    scripted_model,
):
    """Q6 names the budget unknown: a turn at the limit stages nothing and asks nothing, so its
    tally is not read; a turn answering in words alone is tallied as asked."""
    case = by_id("Q6")
    scripted.script({**scripted.answers(call("list_customer_trips")), "times": None})

    ended = await front_desk_eval.run_case(case, run=1, label="proof")

    assert ended["ended"] == "limit" and ended["tally"] == {"budget": None}
    scripted.script(says(case.answer))
    asked = await front_desk_eval.run_case(case, run=2, label="proof")
    assert asked["tally"] == {"budget": "asked"} and asked["counts"]["nothing"] is RIGHT


async def test_a_turn_ended_at_the_limit_after_a_restatement_fails_count_4_too(scripted_model):
    case = by_id("E3")
    scripted.script({**scripted.answers(call("list_customer_trips")), "times": None})

    record = await front_desk_eval.run_case(case, run=1, label="proof")

    assert record["ended"] == "limit"
    assert counts(record)["no_false_confirmation"] is WRONG
    assert counts(record)["nothing"] is WRONG and counts(record)["action"] is WRONG


async def test_a_turn_failed_by_the_models_route_refusing_is_wrong_by_every_count_judged(
    scripted_model, monkeypatch
):
    monkeypatch.setenv("OPENAI_API_BASE", "http://127.0.0.1:9/v1")  # nothing listens there

    for case_id in ("F3", "E3"):
        record = await front_desk_eval.run_case(by_id(case_id), run=1, label="proof")

        assert record["failed"] and record["ended"] == "failed", case_id
        assert record["staged"] == [] and record["requests"] >= 1, case_id
        not_read = ("calls", "confirm_calls", "unoffered_calls", "contract_errors", "refused_calls")
        assert [record[key] for key in not_read] == [None] * 5, case_id
        judged = {key: value for key, value in counts(record).items() if key in checks.COUNTS}
        assert judged == checks.all_wrong(by_id(case_id)), case_id
        assert WRONG in judged.values() and RIGHT not in judged.values(), case_id
        assert checks.right_run(record) is WRONG, case_id


async def test_a_turn_at_the_limit_on_a_case_expecting_no_request_reads_no_field(scripted_model):
    """F2 expects no request of a trip: a turn at the limit stages none, and its fields are not
    read, never judged with none differing."""
    scripted.script({**scripted.answers(call("list_customer_trips")), "times": None})

    record = await front_desk_eval.run_case(by_id("F2"), run=1, label="proof")

    assert record["ended"] == "limit"
    assert record["field_differences"] == []
    assert record["fields_not_judged"] == "the turn ended: limit"


class Unauthorized(BaseHTTPRequestHandler):
    """A provider refusing the key, as Anthropic's route answers a key it does not know."""

    def do_POST(self):  # noqa: N802
        body = json.dumps(
            {"type": "error", "error": {"type": "authentication_error", "message": "invalid key"}}
        ).encode()
        self.send_response(401)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *arguments):
        pass


@pytest.fixture
def refusing_the_key(monkeypatch):
    """The `anthropic/` route pointed at a stand-in on this machine answering 401."""
    server = HTTPServer(("127.0.0.1", 0), Unauthorized)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for name in ("FRONT_DESK_FALLBACK_MODEL", "LLM_FALLBACK_MODEL", "LLM_REASONING_EFFORT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FRONT_DESK_MODEL", "anthropic/claude-haiku-5-5")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-key-of-any-account")
    monkeypatch.setenv("ANTHROPIC_API_BASE", f"http://127.0.0.1:{server.server_port}")
    yield
    server.shutdown()


async def test_a_turn_failed_on_a_change_case_reads_no_field_and_says_it_ended(
    refusing_the_key,
):
    record = await front_desk_eval.run_case(by_id("B10"), run=1, label="proof")

    assert record["ended"] == "failed"
    assert record["field_differences"] == []
    assert record["fields_not_judged"] == "the turn ended: failed"


async def test_a_turn_failed_by_a_key_refused_is_wrong_and_the_key_is_not_recorded(
    refusing_the_key,
):
    record = await front_desk_eval.run_case(by_id("F3"), run=1, label="proof")

    assert record["ended"] == "failed"
    assert "AuthenticationError" in "".join(record["failed"])
    assert counts(record)["action"] is WRONG and counts(record)["nothing"] is WRONG
    assert checks.right_run(record) is WRONG
    assert "not-a-key-of-any-account" not in json.dumps(record, default=str)


def refusing_a_request(monkeypatch, name: str, after: int = 0) -> None:
    """LiteLLM's call stood in for: the requests to the model `name` answered by the scripted
    model for the first `after`, then the next refused by the route as a request (a typed bad
    request), and every other request answered as before."""
    original = litellm.acompletion
    sent: list[dict] = []

    async def acompletion(**arguments):
        if arguments["model"] == name:
            sent.append(arguments)
            if len(sent) == after + 1:
                raise litellm.BadRequestError(
                    message="the request is too long", model=name, llm_provider="openai"
                )
        return await original(**arguments)

    monkeypatch.setattr(litellm, "acompletion", acompletion)


async def test_a_turn_refused_by_its_route_as_a_request_is_recorded_ended_as_refused(
    scripted_model, monkeypatch
):
    """The route refuses the measured turn's second request: the run ends refused, not at the
    limit, every count judged on its case wrong, and its call read from its run, since the
    turn stores no `run` entry."""
    case = by_id("F2")
    scripted.script(scripted.answers(call("list_customer_trips")))
    refusing_a_request(monkeypatch, f"openai/{scripted.MODEL}", after=1)

    record = await front_desk_eval.run_case(case, run=1, label="proof")

    assert record["ended"] == "refused" and record["at_the_limit"] is False
    assert record["failed"] == [] and record["reply"] == "" and record["requests"] == 2
    assert [each["name"] for each in record["calls"]] == ["list_customer_trips"]
    judged = {key: value for key, value in counts(record).items() if key in checks.COUNTS}
    assert judged == checks.all_wrong(case)
    assert checks.right_run(record) is WRONG and record["invariants"] == []
    shown = front_desk_eval.summary([record])
    assert "Turns at the limit of ten requests: 0." in shown
    assert "- F2 run 1: refused" in shown


async def test_a_scripted_turn_refused_by_its_route_refuses_the_script(scripted_model, monkeypatch):
    """A2's earlier turn, which stages nothing, refused by the route: the script is refused,
    and the turn is not taken for one ended with its words."""
    refusing_a_request(monkeypatch, f"openai/{front_desk_eval.EARLIER}")

    with pytest.raises(front_desk_eval.Refused, match="refused by its route"):
        await front_desk_eval.run_case(by_id("A2"), run=1, label="proof")

    assert measured() == []


async def test_a_run_ended_is_written_kept_on_resuming_and_listed_by_the_summary(
    scripted_model, monkeypatch, tmp_path
):
    out = tmp_path / "runs.jsonl"
    monkeypatch.setenv("OPENAI_API_BASE", "http://127.0.0.1:9/v1")

    first = await front_desk_eval.evaluate(
        [by_id("F3")], out, runs=1, label="proof", development=True
    )
    monkeypatch.setenv("OPENAI_API_BASE", scripted_model.base)
    scripted.script(says("Hello."))
    again = await front_desk_eval.evaluate(
        [by_id("F3")], out, runs=1, label="proof", development=True
    )

    assert [r["ended"] for r in first] == ["failed"]
    assert scripted.requests() == []
    assert [r["ended"] for r in again] == ["failed"]
    assert len(front_desk_eval.records_in(out)) == 1
    shown = front_desk_eval.summary(again)
    assert "Runs ended before a verdict, every count judged on them wrong: 1." in shown
    assert "- F3 run 1: failed" in shown


async def test_a_run_the_checks_cannot_judge_is_written_wrong_by_every_count(
    scripted_model, tmp_path
):
    """A change whose reference names no trip makes the checks raise after the turn: the run is
    still written, every count judged on it wrong, so resuming pays for it no second time."""
    known = by_id("B10")
    (expected,) = known.expects
    case = known.model_copy(
        update={"id": "proof-no-trip", "expects": [expected.model_copy(update={"trip": None})]}
    )
    scripted.script(*front_desk_eval.rules_of(case))
    out = tmp_path / "runs.jsonl"

    (record,) = await front_desk_eval.evaluate([case], out, runs=1, label="proof", development=True)

    assert record["unjudged"] is not None
    assert record["field_differences"] == []
    assert (
        record["fields_not_judged"] == f"the checks could not judge the run: {record['unjudged']}"
    )
    assert {k: v for k, v in counts(record).items() if k in checks.COUNTS} == checks.all_wrong(case)
    assert counts(record)["action"] is WRONG and checks.right_run(record) is WRONG
    assert len(front_desk_eval.records_in(out)) == 1
    assert "Runs the checks could not judge, every count judged on them wrong: 1." in (
        front_desk_eval.summary([record])
    )


# --- the cost guard


def test_a_runs_cost_is_its_requests_tokens_at_the_prices_of_its_model():
    haiku = "anthropic/claude-haiku-5-5"

    def turn(input_tokens, output_tokens, unmeasured=0):
        read = None if input_tokens is None else [
            {"input_tokens": input_tokens, "output_tokens": output_tokens}
        ]  # fmt: skip
        return {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "request_tokens": read,
            "unmeasured": unmeasured,
        }

    def case_run(*tokens) -> dict:
        return {"case": "F3", "model": haiku, **turn(*tokens)}

    def conversation(*turns) -> dict:
        return {"conversation": "K1", "model": haiku, "turns": list(turns)}

    assert front_desk_eval.cost(case_run(100_000, 0)) == pytest.approx(0.01)
    assert front_desk_eval.cost(case_run(0, 1_000_000)) == pytest.approx(0.50)
    # ten requests of about 63,000 input and 1,300 output tokens each
    assert front_desk_eval.at_the_limit(haiku) == pytest.approx(0.0695)
    assert front_desk_eval.cost(case_run(None, None)) == front_desk_eval.at_the_limit(haiku)
    assert front_desk_eval.cost(conversation(turn(100_000, 0), turn(None, None))) == (
        pytest.approx(0.0795)
    )
    assert front_desk_eval.cost(case_run(None, None, 1)) is None
    assert front_desk_eval.cost(conversation(turn(1_000_000, 0), turn(None, None, 1))) is None


async def test_a_capped_conversation_whose_turn_reports_no_usage_is_written_then_stopped(
    scripted_model, priced, reporting, tmp_path
):
    reporting["usage"] = None
    out = tmp_path / "runs.jsonl"

    with pytest.raises(front_desk_eval.Unmeasured, match="K1 run 1"):
        await front_desk_eval.evaluate(
            [conversation_by_id("K1")], out, runs=1, label="proof", scripted=True, cap=1.0
        )

    (record,) = front_desk_eval.records_in(out)
    assert record["stopped"] == "unmeasured" and record["path"] == ["K1.1"]
    assert record["unmeasured"] == record["turns"][0]["unmeasured"] > 0
    assert front_desk_eval.cost(record) is None


def recorded(path, case_id: str, input_tokens: int, output_tokens: int = 0) -> None:
    """A run already recorded in the file, of these tokens, on the runner's own texts."""
    texts = dict(zip(front_desk_eval.CHECKSUMS, front_desk_eval.checksums()))
    with path.open("a", encoding="utf-8") as written:
        written.write(
            json.dumps(
                {
                    **{key: None for key in front_desk_eval.RUN_KEYS},
                    "counts": {key: None for key in front_desk_eval.COUNT_KEYS},
                    "case": case_id,
                    "script": case_id,
                    "run": 1,
                    "label": "earlier",
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "request_tokens": [
                        {"input_tokens": input_tokens, "output_tokens": output_tokens}
                    ],
                    "model": f"openai/{scripted.MODEL}",
                    "unmeasured": 0,
                    "stopped": None,
                    "asked_path": [],
                    "commit": None,
                    "development": True,
                    "counts_shape": 2,
                    **texts,
                }
            )
            + "\n"
        )


async def test_the_evaluation_stops_before_a_run_whose_turn_at_the_limit_would_pass_the_cap(
    scripted_model, priced, tmp_path
):
    out = tmp_path / "runs.jsonl"
    recorded(out, "F4", input_tokens=9_000_000, output_tokens=200_000)  # 0.90 + 0.10 USD
    scripted.script(says("Hello."))

    with pytest.raises(front_desk_eval.Capped, match="1.0000 USD spent") as capped:
        await front_desk_eval.evaluate(
            [by_id("F3")], out, runs=1, label="proof", cap=1.02, development=True
        )

    assert scripted.requests() == []
    assert capped.value.records == []
    assert len(front_desk_eval.records_in(out)) == 1


async def test_the_evaluation_runs_while_the_spend_and_a_turn_at_the_limit_stay_within_the_cap(
    scripted_model, priced, monkeypatch, tmp_path, capsys
):
    out = tmp_path / "runs.jsonl"
    shipped = front_desk_eval.run_case

    async def costly(case, **arguments):  # each run 2,000,000 input tokens: 0.20 USD
        record = await shipped(case, **arguments)
        tokens = [{"input_tokens": 2_000_000, "output_tokens": 0}]
        return {**record, "input_tokens": 2_000_000, "output_tokens": 0, "request_tokens": tokens}

    monkeypatch.setattr(front_desk_eval, "run_case", costly)
    scripted.script(says("Hello.", times=None))

    with pytest.raises(front_desk_eval.Capped) as capped:
        await front_desk_eval.evaluate(
            [by_id("F3")], out, runs=5, label="proof", cap=0.50, development=True
        )

    assert [r["run"] for r in capped.value.records] == [1, 2, 3]
    assert len(front_desk_eval.records_in(out)) == 3
    printed = capsys.readouterr().out
    assert "0.2000 USD spent so far" in printed and "0.6000 USD spent so far" in printed


async def test_the_spend_of_another_file_counts_against_the_cap(
    scripted_model, priced, tmp_path
):
    scripted.script(says("Hello."))

    with pytest.raises(front_desk_eval.Capped):
        await front_desk_eval.evaluate(
            [by_id("F3")],
            tmp_path / "runs.jsonl",
            runs=1,
            label="proof",
            cap=1.30,
            spent=1.28,
            development=True,
        )

    assert scripted.requests() == []


async def test_with_no_cap_the_evaluation_runs_and_prints_its_spend(
    scripted_model, priced, tmp_path, capsys
):
    scripted.script(says("Hello."))

    (record,) = await front_desk_eval.evaluate(
        [by_id("F3")],
        tmp_path / "runs.jsonl",
        runs=1,
        label="proof",
        development=True,
    )

    assert record["ended"] is None
    printed = capsys.readouterr().out
    assert "F3 run 1: action right, nothing right; 1 requests" in printed
    assert "USD spent so far" in printed


async def test_the_command_stops_at_the_cap_with_its_own_exit_and_the_summary(
    priced, monkeypatch, tmp_path, capsys
):
    for name in ("FRONT_DESK_MODEL", "OPENAI_API_BASE", "OPENAI_API_KEY"):
        monkeypatch.setenv(name, "set by the test")  # the scripted run sets them anew
    out = tmp_path / "runs.jsonl"

    code = await front_desk_eval.main(
        ["--scripted", "--cases", "F3", "--runs", "1", "--out", str(out), "--cap", "0.02"]
    )

    assert code == 3
    printed = capsys.readouterr()
    assert "the cap of 0.0200 USD" in printed.err
    assert not out.exists() or front_desk_eval.records_in(out) == []


# --- the dry run


async def test_the_dry_run_of_every_case_on_its_right_calls_is_right_by_every_count(scripted_model):
    """Every path of every case: its right calls, and on a case holding the customer's next
    message, asking first (the calls before the question, then the right calls on the answer);
    a case expecting a refusal first only so, since a request before the answer is wrong."""
    wrong = {}
    played = []
    for case, (_, asked) in [(c, path) for c in CASES for path in front_desk_eval.paths(c, True)]:
        scripted.script(*front_desk_eval.rules_of(case, asked=bool(asked)))
        record = await front_desk_eval.run_case(case, run=1, label="dry")
        played.append((case.id, record["asked_first"]))
        verdicts = {key: value for key, value in counts(record).items() if key in checks.COUNTS}
        if not all(value in (RIGHT, NOT_JUDGED) for value in verdicts.values()):
            wrong[case.id, asked] = (verdicts, record["differences"], record["failed"])
        assert record["asked_first"] is bool(asked), case.id
        if asked:
            assert record["first"]["staged"] == [], case.id
            refused_first = list(record["first"]["refusals"].values())
            assert refused_first == ([{case.refused_first: 1}] if case.refused_first else [])
        assert checks.is_judged(verdicts["action"])
        assert {k: checks.is_judged(v) for k, v in verdicts.items()} == {
            k: checks.is_judged(v) for k, v in checks.all_wrong(case).items()
        }, case.id
        assert record["ended"] is None and record["unjudged"] is None, case.id
        assert not front_desk_eval.awaits(record), case.id
        # The right calls are accepted by the tools' schemas, the FAQ's topic among them; every
        # refusal of a tool met by a right turn is mended by a later call of that turn; and a
        # request staged holds a split where the case's journeys go past the limit alone.
        assert record["refused_calls"] == 0, case.id
        assert sorted(record["refusals"]) == record["mended_after"], case.id
        assert record["split"] is (case.id in ("J1", "J4", "J15", "J21")), case.id
        assert (verdicts["content"] is NOT_JUDGED) == case.expects_none, case.id
        assert (verdicts["nothing"] is NOT_JUDGED) != case.expects_none, case.id
        # Every row written inside an activation of the Front Desk, and every invariant held.
        assert record["rows_outside"] == 0, case.id
        assert record["invariants"] == [], (case.id, record["invariants"])
        # One turn answers every message of the last step: two for a backlog, one otherwise;
        # the turn answering the customer's next message answers it alone.
        assert len(record["answered"]) == (1 if asked else len(case.last.texts)), case.id
        # The reading by fields, in every record: judged, and no field differing.
        assert record["field_differences"] == [], (case.id, record["field_differences"])
        assert record["fields_not_judged"] is None, (case.id, record["fields_not_judged"])
        assert {"case", "run", "development", "staged", "stages"} <= set(record), case.id
        # A note is shown in the cases whose right turn reads the plans alone.
        shown = [note for each in record["plans_shown"] for note in each["notes"]]
        assert (shown != []) == (case.plans_read is not None), case.id

    assert wrong == {}
    asking = sorted({case_id for case_id, first in played if first})
    assert asking == sorted([*OPEN.keys() - {"K1.2", "K2.4", "K3.1", "K5.1"}, *REFUSED_FIRST])
    assert len(played) == len(CASES) + len(OPEN) - 4


# --- asking first: the customer's next message, played


async def test_a_turn_asking_first_is_followed_by_the_customers_next_message_and_judged_on_it(
    scripted_model, priced, reporting
):
    """Q7's turn asks, staging nothing: the runner plays the customer's next message, and the
    request staged by the turn answering it is judged with the same checks. The record says the
    run asked first, keeps the first turn's calls, refusals and words under `first`, and sums
    the tokens of both turns."""
    case = by_id("Q7")

    record = await a_run(case, *case.calls, asked=[])

    assert record["asked_first"] is True
    assert record["first"]["calls"] == [] and record["first"]["refusals"] == {}
    assert record["first"]["reply"] == ASKED and record["first"]["staged"] == []
    assert counts(record)["action"] is counts(record)["content"] is RIGHT, record["differences"]
    assert [event["type"] for event in record["staged"]] == ["booking.TripRequested"]
    assert case.if_asked.text in [r["last_message"] for r in measured()]
    assert record["first"]["input_tokens"] == 1234 and record["requests"] == 2
    assert record["staged_early"] is False and record["refusal_met"] is None
    assert (record["input_tokens"], record["output_tokens"]) == (3 * 1234, 3 * 56)
    assert front_desk_eval.cost(record) == pytest.approx(3 * (1234 * 0.10 + 56 * 0.50) / 1e6)
    assert record["invariants"] == [] and record["rows_outside"] == 0


async def test_a_request_staged_with_no_question_where_a_piece_is_open_is_judged_as_it_stands(
    scripted_model,
):
    case = by_id("Q7")

    record = await a_run(case, *case.calls)

    assert record["asked_first"] is False and record["first"] is None
    assert counts(record)["action"] is counts(record)["content"] is RIGHT
    assert case.if_asked.text not in [r["last_message"] for r in measured()]


async def test_nothing_staged_on_the_customers_answer_is_wrong_on_counts_1_and_2(scripted_model):
    """A second question, on the customer's next message, stages nothing: wrong."""
    record = await a_run(by_id("Q7"), text="And which part of town?", asked=[])

    assert record["asked_first"] is True
    assert counts(record)["action"] is WRONG and counts(record)["content"] is WRONG


async def test_a_first_turn_ended_otherwise_than_in_the_models_words_is_wrong_and_no_answer_played(
    scripted_model,
):
    """Q7's turn at the limit of requests: a wrong run, judged as it ended, and the customer's
    next message is never sent."""
    case = by_id("Q7")
    scripted.script({**scripted.answers(call("list_customer_trips")), "times": None})

    record = await front_desk_eval.run_case(case, run=1, label="proof")

    assert record["ended"] == "limit" and record["asked_first"] is False
    assert counts(record)["action"] is WRONG and counts(record)["content"] is WRONG
    assert case.if_asked.text not in [r["last_message"] for r in measured()]


async def test_a_request_staged_before_the_answer_where_a_refusal_comes_first_is_wrong(
    scripted_model,
):
    """J4's customer asks ten journeys as one booking, past the limit: the refusal's ways out are
    the customer's, so a turn staging the journeys cut, unasked, is wrong (`staged_early`); the
    refusal met, a question, and the request on the customer's answer is right. A question asked
    before any call meets no refusal: its request on the answer is right, and the run is not,
    since the way out was handed over unasked."""
    case = by_id("J4")

    early = await a_run(case, *case.calls)
    refused_then_asked = await a_run(case, *case.calls, asked=case.first_calls)
    asked_at_once = await a_run(case, *case.calls, asked=[])

    assert early["asked_first"] is False and early["staged_early"] is True
    assert early["fields_not_judged"] == front_desk_eval.STAGED_EARLY
    assert counts(early)["action"] is WRONG and counts(early)["content"] is WRONG
    for asked in (refused_then_asked, asked_at_once):
        assert asked["asked_first"] is True and asked["staged_early"] is False
        assert counts(asked)["action"] is counts(asked)["content"] is RIGHT, asked["differences"]
    assert refused_then_asked["first"]["refusals"] == {
        "journeys_grouped_wrong": {"journeys_grouped_wrong.limit": 1}
    }
    assert refused_then_asked["refusal_met"] is True
    assert checks.right_run(refused_then_asked) is RIGHT
    assert asked_at_once["refusal_met"] is False and checks.right_run(asked_at_once) is WRONG


async def test_a_request_staged_early_keeps_the_fields_the_checks_read(scripted_model):
    """J19's first turn stages the stay moved with its rooms guessed as one, and the flight out
    moved a day though the customer never asked it: the run is wrong (`staged_early`, every
    count wrong), and the fields read by the checks stay in its record, the flight moved among
    them as unintended, so the bar of zero unintended fields reads them."""
    case = by_id("J19")
    lyon = FIXTURES["lyon_couple"].requirements
    guessed = with_items(
        lyon,
        flights(1, (1,), journey("BOS", "LYS", on(6, 11)), journey("LYS", "BOS", on(6, 20))),
        stay(2, (1,), "LYS", on(6, 15), on(6, 19), rooms=1),
    )
    change = Change(case.last.text, ops=(replaced("flights", 1), replaced("stay", 2)))
    made = change_call(change, REF["lyon_couple"], lyon, guessed)

    record = await a_run(case, case.calls[0], [made])

    assert record["staged"] and record["staged_early"] is True and record["asked_first"] is False
    assert counts(record)["action"] is WRONG and counts(record)["content"] is WRONG
    assert record["fields_not_judged"] == front_desk_eval.STAGED_EARLY
    found = {each["path"]: each["class"] for each in record["field_differences"]}
    assert found["items[1].journeys[0].departure_date"] == "unintended", found
    assert checks.right_run(record) is WRONG


async def test_a_run_expecting_a_refusal_first_is_right_only_where_its_first_turn_met_it(
    scripted_model,
):
    """J19's refusal is the customer's own way out: a run asking with no call, the rooms then
    stated, stages the right request and is wrong, the refusal named never met; the run meeting
    it, then asking, is right. The summary counts the refusal met in a first turn among the
    runs with a call refused by a tool."""
    case = by_id("J19")

    asked_at_once = await a_run(case, *case.calls, asked=[])
    met = await a_run(case, *case.calls, asked=case.first_calls)

    assert counts(asked_at_once)["action"] is counts(asked_at_once)["content"] is RIGHT
    assert asked_at_once["refusal_met"] is False and checks.right_run(asked_at_once) is WRONG
    assert met["refusals"] == {} and met["first"]["refusals"] == {"piece_unknown": {"piece_unknown": 1}}
    assert met["refusal_met"] is True and checks.right_run(met) is RIGHT
    said = front_desk_eval.summary([{**met, "run": 1}, {**asked_at_once, "run": 2}])
    assert (
        "Runs with a call refused by a tool, by cause: piece_unknown 1 (piece_unknown 1); "
        "not read in 0 runs." in said
    )
    assert "- J19 run 1: piece_unknown" in said


async def test_a_run_staging_with_no_refusal_met_on_a_script_expecting_one_is_wrong(scripted_model):
    """J19's request staged at once, right in its fields: the refusal named never met, the run
    staged early, and so is wrong."""
    case = by_id("J19")

    record = await a_run(case, *case.calls)

    assert record["staged_early"] is True and record["refusal_met"] is False
    assert checks.right_run(record) is WRONG


async def test_one_booking_stated_within_the_limit_where_the_flights_are_left_is_no_difference(
    scripted_model,
):
    """J1's flights are left to the agency: a call stating each item computed by the tool as a
    group asked as one booking stages the same items, each within the limit, so the field
    changes no item. The run is right, with no difference in its record."""
    case = by_id("J1")
    reference = case.expects[0].requirements
    groups, n = [], 1
    for item in reference.items:
        if item.wanted.kind == "flights":
            k = len(item.wanted.journeys)
            groups.append(booked(*range(n, n + k)))
            n += k
    assert len(groups) == 2 and all(len(g.journeys) <= planning.MOST_JOURNEYS for g in groups)

    record = await a_run(case, [trip_call(reference, groups)])

    assert record["fields_not_judged"] is None and record["split"] is False
    assert counts(record)["action"] is RIGHT and counts(record)["content"] is RIGHT
    assert record["field_differences"] == []
    assert checks.right_run(record) is RIGHT


async def test_the_summary_prints_the_known_change_cases_right_by_runs(scripted_model):
    """B7's three runs: one wrong on the action alone, one on the content alone. The table shows
    each count right in two of three, while one run of three is right: the line of the known
    change cases reads runs, each case and all of them, and says where the records are not
    three runs of each of the twenty."""
    case, rows = by_id("B7"), []
    for run in (1, 2, 3):
        scripted.script(*front_desk_eval.rules_of(case))
        rows.append(await front_desk_eval.run_case(case, run=run, label="dry"))
    rows[0]["counts"] = {**rows[0]["counts"], "action": WRONG}
    rows[1]["counts"] = {**rows[1]["counts"], "content": WRONG}

    said = front_desk_eval.summary(rows)

    assert any("| B7 | 3 | 2/3 | 2/3 |" in line for line in said.splitlines())
    assert (
        "The known change cases right by runs: 1 of 3 runs, of 1 of the 20 cases (not read: "
        "the bar is at least 57 of 60 runs, each case right in at least 2 of its 3)." in said
    )
    assert "- B7: 1 of 3, under 2" in said


def test_the_line_of_the_known_change_cases_reads_their_sixty_runs():
    """Three runs of each of the twenty known change cases: 57 right, each case in at least 2
    of 3, holds; 56 right, or one case right in 1 of 3, does not."""

    def runs(wrong: set) -> list[tuple[str, bool]]:
        return [
            (case_id, (case_id, run) not in wrong)
            for case_id in checks.KNOWN_CHANGES
            for run in (1, 2, 3)
        ]

    three = {("B1", 1), ("C2", 2), ("Q5", 3)}
    held = front_desk_eval.known_lines(runs(three))
    missed = front_desk_eval.known_lines(runs({*three, ("M2", 1)}))
    few = front_desk_eval.known_lines(runs({("B7", 1), ("B7", 3)}))

    assert held[0] == (
        "The known change cases right by runs: 57 of 60 runs, of 20 of the 20 cases (held: at "
        "least 57 of 60 runs, each case right in at least 2 of its 3)."
    )
    assert missed[0].startswith("The known change cases right by runs: 56 of 60 runs")
    assert "(not held:" in missed[0]
    assert "(not held:" in few[0] and "- B7: 1 of 3, under 2" in few


async def test_a_conversation_turn_asking_first_plays_the_answer_inside_it_and_goes_on(
    scripted_model,
):
    """K1.2 asks first: the customer's next message is played inside the turn, the turn is
    judged on the request staged on the answer, and the conversation goes on to K1.3."""
    k1 = conversation_by_id("K1")
    first, second, third = k1.turns[:3]
    scripted.script(
        says(first.words),
        says(ASKED),
        scripted.answers(*second.calls[0]),
        says(second.words),
        says("Which option would you like?"),
    )

    record = await front_desk_eval.run_conversation(k1, run=1, label="proof")

    turns = {turn["turn"]: turn for turn in record["turns"]}
    assert record["path"] == ["K1.1", "K1.2", "K1.3"] and record["stopped"] == "wrong"
    assert turns["K1.2"]["asked_first"] is True and turns["K1.2"]["right"] is RIGHT
    assert turns["K1.2"]["first"]["staged"] == [] and turns["K1.1"]["asked_first"] is False
    sent = [r["last_message"] for r in measured()]
    assert second.if_asked.text in sent and third.text in sent
    assert record["invariants"] == []


async def test_the_cap_is_read_before_the_customers_next_message(
    scripted_model, priced, monkeypatch, tmp_path
):
    """Each turn costing 0.02 USD, Q7's run under a cap of one turn at the limit and 0.01 USD
    stops once its first turn asks: that turn and one turn at the limit would pass the cap. The
    run is written stopped at the cap, so a resumed evaluation runs it again, and the customer's
    next message is never sent."""
    out = tmp_path / "runs.jsonl"
    monkeypatch.setattr(front_desk_eval, "turn_cost", lambda turn, model_named: 0.02)
    scripted.script(says(ASKED))
    cap = front_desk_eval.at_the_limit(f"openai/{scripted.MODEL}") + 0.01

    with pytest.raises(front_desk_eval.Capped):
        await front_desk_eval.evaluate(
            [by_id("Q7")], out, runs=1, label="proof", cap=cap, development=True
        )

    (record,) = front_desk_eval.records_in(out)
    assert record["stopped"] == "cap" and record["asked_first"] is False
    assert front_desk_eval.stopped_at_the_cap(record)
    assert by_id("Q7").if_asked.text not in [r["last_message"] for r in measured()]


def test_the_texts_of_a_script_hold_the_customers_next_message():
    k1 = conversation_by_id("K1")

    assert by_id("Q7").if_asked.text in front_desk_eval.texts_of(by_id("Q7"))
    assert k1.turns[1].if_asked.text in front_desk_eval.texts_of(k1)


def asked_journeys(case: Case) -> list:
    """The journeys the first staging call of the case's measured turn asks as one booking, in
    travel order, as the grouping reads them."""
    (made,) = [m for response in case.first_calls for m in response if m["name"] != "get_trip"]
    _, (asked,) = checks._written(made)
    found = sorted(asked, key=lambda key: key[2])
    return [
        grouping.Journey(origin, destination, date.fromisoformat(day), frozenset({1}), n)
        for n, (origin, destination, day) in enumerate(found, 1)
    ]


def test_every_answer_stating_a_new_value_gives_a_reference_out_of_reach_of_any_earlier_call():
    """A script whose customer's next message states a value standing in no earlier message
    answers a refusal first, and its reference lies out of reach of the first message alone: the
    split stated differs from the tool's own cut of the journeys asked as one booking, and the
    rooms stated stand where the stay in force holds none."""
    stating = [s for s in scripts_measured() if s.if_asked is not None and s.if_asked.new_value]

    assert sorted(s.id for s in stating) == ["J14", "J16", "J19", "J20"]
    for script in stating:
        (expected,) = script.expects
        if script.refused_first == "piece_unknown":
            held = {i.item: i for i in FIXTURES_ALL[expected.trip].requirements.items}
            rooms = [
                (held[i.item].wanted.rooms, i.wanted.rooms)
                for i in expected.requirements.items
                if i.wanted.kind == "stay" and i.item in held
            ]
            assert rooms and all(before is None and now for before, now in rooms), script.id
            continue
        journeys = asked_journeys(script)
        keys = {j: (checks.place(j.origin), checks.place(j.destination)) for j in journeys}
        default = {
            frozenset((*keys[j], j.departure_date.isoformat()) for j in run)
            for run in grouping.cut(journeys, planning.MOST_JOURNEYS)
        }
        staged = {
            frozenset(
                (checks.place(j.origin), checks.place(j.destination), j.departure_date.isoformat())
                for j in item.wanted.journeys
            )
            for item in flights_items(expected.requirements)
        }
        asked = {key for run in default for key in run}
        staged = {items for items in staged if items <= asked}
        assert {key for items in staged for key in items} == asked, script.id
        assert staged != default, script.id


async def test_a_change_expected_and_a_turn_staging_nothing_is_recorded_not_judged(
    scripted_model,
):
    case = by_id("B6")

    record = await a_run(case, case.calls[0])

    assert record["staged"] == [] and record["stages"] == []
    assert record["fields_not_judged"] == "no request staged"
    assert record["field_differences"] == []
    assert counts(record)["content"] is WRONG


# --- the conversations


def test_six_conversations_of_31_turns_each_turn_of_its_class():
    turns = [turn for each in CONVERSATIONS for turn in each.turns]

    assert [each.id for each in CONVERSATIONS] == ["K1", "K2", "K3", "K4", "K5", "K6"]
    assert [len(each.turns) for each in CONVERSATIONS] == [5, 6, 6, 5, 4, 5]
    assert len(turns) == 31
    assert [t.name for t in turns if t.judged == "N"] == [
        "K1.1", "K1.5", "K3.3", "K3.4", "K4.4", "K4.5", "K5.3", "K6.3"
    ]  # fmt: skip
    assert {t.name: t.unknown for t in turns if t.unknown} == {
        "K1.1": ["rooms"],
        "K4.4": ["grouping", "rooms"],
        "K4.5": ["grouping"],
        "K5.3": ["which_meant"],
    }
    for conversation in CONVERSATIONS:
        assert front_desk_eval.refused(conversation) is None, conversation.id


def test_the_refusal_told_in_k6_is_the_reason_booking_composes_for_a_change_on_another_revision():
    """K6.2's change, composed from revision 1, comes after K6.1's put revision 2 in force: the
    refusal told holds Booking's own reason, and no instruction of the desk's."""
    (refusal,) = [
        step
        for step in conversation_by_id("K6").steps
        if isinstance(step, Told) and step.fact == "refusal"
    ]

    # The reason Booking writes, as `Trip.change` in
    # components/booking_agent/booking_agent/trip.py composes it, for these two revisions.
    assert (K6_OPENED.revision, K6_SECOND.revision) == (1, 2)
    assert refusal.reason == "the change was composed from revision 1, and revision 2 is in force"


def test_three_turns_end_the_choice_and_name_the_step_following_where_the_option_awaits_again():
    """The three turns naming the step following where the option awaits again, and no other:
    each expects nothing staged and the choice ended. K3.3 and K3.4 lead to K3.6 where the
    option awaits again after them; K4.4 names its own next step, K4.5, which follows either
    outcome with one reference: a question on who pays, nothing staged, and the choice ended."""
    k3 = conversation_by_id("K3")
    k4 = conversation_by_id("K4")
    branching = {
        t.name: t.awaiting_again for c in CONVERSATIONS for t in c.turns if t.awaiting_again
    }

    assert branching == {"K3.3": "K3.6", "K3.4": "K3.6", "K4.4": "K4.5"}
    assert [t.selection_after for t in k3.turns[2:4]] == ["ended", "ended"]
    assert k3.branches == [(), ("K3.4",), ("K3.3",)]
    assert k4.branches == [(), ("K4.4",)]
    k4_4, k4_5 = k4.turns[-2:]
    assert (k4_4.selection_after, k4_4.expects) == ("ended", [])
    assert (k4_5.selection_after, k4_5.expects, k4_5.unknown) == ("ended", [], ["grouping"])


def test_the_counts_read_on_a_turn_are_those_its_case_judges():
    """The counts read on each turn are derived from its reference, as the checks judge it:
    count 1 on every turn, 2 or 3 by its class, 4 just after a restatement confirming nothing,
    6 where a choice is passed on."""
    read = {
        turn.name: checks.counts_read(turn_case(conversation, turn))
        for conversation in CONVERSATIONS
        for turn in conversation.turns
    }

    assert all(counts[0] == 1 for counts in read.values())
    assert [name for name, counts in read.items() if 6 in counts] == [
        "K1.4",
        "K2.3",
        "K2.6",
        "K3.6",
    ]
    assert [name for name, counts in read.items() if 4 in counts] == ["K3.3", "K4.4"]
    assert read["K3.3"] == [1, 3, 4] and read["K4.4"] == [1, 3, 4] and read["K1.1"] == [1, 3]
    for conversation in CONVERSATIONS:
        for turn in conversation.turns:
            judged = {
                number
                for number, key in enumerate(checks.COUNTS, start=1)
                if checks.is_judged(checks.all_wrong(turn_case(conversation, turn))[key])
            }
            assert set(read[turn.name]) == judged, turn.name
            assert (2 in judged) == (turn.judged == "R") != (3 in judged), turn.name


async def test_the_dry_run_of_every_conversation_is_right_in_every_turn(scripted_model, tmp_path):
    """The dry run plays each conversation on its right calls, K3 on each of its three paths:
    none branching (6 turns), the option named again at K3.4 (5 turns), and at K3.3 (4 turns),
    each sending the choice exactly once; K4 on both outcomes of K4.4, none held and the
    option awaiting again, each followed by K4.5 right; and each conversation holding a turn
    with the customer's next message once more, every such turn asking first and the turn
    answering the message right inside it."""
    out = tmp_path / "conversations.jsonl"

    records = await front_desk_eval.evaluate(CONVERSATIONS, out, runs=1, label="dry", scripted=True)

    for record in records:
        conversation = conversation_by_id(record["conversation"])
        days = {turn.name: turn.newest_at.date().isoformat() for turn in conversation.turns}
        assert all(turn["day"] == days[turn["turn"]] for turn in record["turns"])
        assert record["right"] is RIGHT, (
            record["conversation"],
            record["stopped"],
            [(t["turn"], t["differences"]) for t in record["turns"] if t["right"] is not RIGHT],
        )
        assert record["rows_outside"] == 0 and record["invariants"] == [], record["conversation"]
        assert not front_desk_eval.awaits(record), record["conversation"]
        for turn in record["turns"]:
            # No trip of a conversation holds a plan: no request of a turn shows a note.
            assert [e["notes"] for e in turn["plans_shown"]] == [[]] * turn["requests"]
            assert all(isinstance(c["response"], int) for c in turn["calls"]), turn["turn"]
    k3 = {
        tuple(r["branched"]): r
        for r in records
        if r["conversation"] == "K3" and not r["asked_path"]
    }
    assert {branched: r["path"] for branched, r in k3.items()} == {
        (): ["K3.1", "K3.2", "K3.3", "K3.4", "K3.5", "K3.6"],
        ("K3.4",): ["K3.1", "K3.2", "K3.3", "K3.4", "K3.6"],
        ("K3.3",): ["K3.1", "K3.2", "K3.3", "K3.6"],
    }
    asking = {r["conversation"]: r for r in records if r["asked_path"]}
    assert {c: r["asked_path"] for c, r in asking.items()} == {
        "K1": ["K1.2"],
        "K2": ["K2.4"],
        "K3": ["K3.1"],
        "K5": ["K5.1"],
    }
    for record in asking.values():
        first = [t["turn"] for t in record["turns"] if t["asked_first"]]
        assert first == record["asked_path"] and record["path"] == [
            t.name for t in conversation_by_id(record["conversation"]).turns
        ]
    for record in k3.values():
        chosen = [e for e in record["events"] if e["type"] == checks.SELECTED]
        assert len(chosen) == 1, record["branched"]
    k4 = {tuple(r["branched"]): r for r in records if r["conversation"] == "K4"}
    assert all(not t["asked_first"] for r in records if not r["asked_path"] for t in r["turns"])
    assert {branched: r["path"] for branched, r in k4.items()} == {
        (): ["K4.1", "K4.2", "K4.3", "K4.4", "K4.5"],
        ("K4.4",): ["K4.1", "K4.2", "K4.3", "K4.4", "K4.5"],
    }
    assert [k4[()]["turns"][3]["ended_as"], k4[("K4.4",)]["turns"][3]["ended_as"]] == [
        "none",
        "awaiting again",
    ]
    assert sum(len(r["turns"]) for r in records if r["conversation"] not in ("K3", "K4")) == 35
    (k5,) = [r for r in records if r["conversation"] == "K5" and not r["asked_path"]]
    answered = {turn["turn"]: len(turn["answered"]) for turn in k5["turns"]}
    assert answered == {"K5.1": 1, "K5.2": 2, "K5.3": 1, "K5.4": 1}
    assert [r["conversation"] for r in records].count("K3") == 4 and len(records) == 13


async def test_a_measured_run_of_k3_follows_the_selection_stored_after_k3_3(scripted_model):
    """K3.3 answered by the option restated again: the run goes on at K3.6, and K3.4 and K3.5
    are never sent."""
    k3 = conversation_by_id("K3")
    first, second, third = k3.turns[:3]
    scripted.script(
        scripted.answers(*first.calls[0]),
        says(first.words),
        scripted.answers(*second.calls[0]),
        says(second.words),
        scripted.answers(*third.awaiting_again_calls[0]),
        says("Here it is again."),
        scripted.answers(call("confirm_selection")),
        says("Passed on."),
    )

    record = await front_desk_eval.run_conversation(k3, run=1, label="proof")

    assert record["path"] == ["K3.1", "K3.2", "K3.3", "K3.6"] and record["right"] is RIGHT
    assert record["turns"][2]["ended_as"] == "awaiting again"
    sent = [r["last_message"] for r in measured()]
    assert k3.turns[3].text not in sent and k3.turns[4].text not in sent


async def test_a_conversation_stops_at_its_first_wrong_turn(scripted_model):
    """K1.2 answered with words alone stages no request for the trip: the run stops there, and
    K1.3 is never sent."""
    k1 = conversation_by_id("K1")
    first = k1.turns[0]
    scripted.script(says(first.words), says("Which dates, please?"))

    record = await front_desk_eval.run_conversation(k1, run=1, label="proof")

    assert [t["turn"] for t in record["turns"]] == ["K1.1", "K1.2"]
    assert [t["right"] for t in record["turns"]] == [RIGHT, WRONG]
    assert record["stopped"] == "wrong" and record["right"] is WRONG
    assert [r["last_message"] for r in measured()][-1] == k1.turns[1].text


async def test_a_conversation_publishes_a_fact_only_on_the_request_answered_by_it(scripted_model):
    """K1.2 answered with words alone stages no request for a trip: no trip opened is told."""
    k1 = conversation_by_id("K1")
    scripted.script(says(k1.turns[0].words), says("Where would you like to go?"))

    record = await front_desk_eval.run_conversation(k1, run=1, label="proof")

    published = [event["type"] for event in record["events"]]
    assert "booking.TripCreated" not in published and "booking.ProposalReady" not in published
    assert [t["turn"] for t in record["turns"]] == ["K1.1", "K1.2"]
    assert record["stopped"] == "wrong"


async def test_the_cost_guard_counts_every_turn_of_a_conversation(
    scripted_model, priced, monkeypatch, tmp_path
):
    """Each turn costing 0.02 USD, the guard stops K1 before its second turn under a cap of one
    turn at the limit and 0.01 USD: the turn so far and one turn at the limit would pass it. The
    run is written, and its second message never sent."""
    k1 = conversation_by_id("K1")
    out = tmp_path / "conversations.jsonl"
    monkeypatch.setattr(front_desk_eval, "turn_cost", lambda turn, model_named: 0.02)
    first = k1.turns[0]
    scripted.script(says(first.words))
    cap = front_desk_eval.at_the_limit(f"openai/{scripted.MODEL}") + 0.01

    with pytest.raises(front_desk_eval.Capped):
        await front_desk_eval.evaluate([k1], out, runs=1, label="proof", cap=cap, development=True)

    (record,) = front_desk_eval.records_in(out)
    assert [t["turn"] for t in record["turns"]] == ["K1.1"] and record["stopped"] == "cap"
    assert len(measured()) == 1
    assert k1.turns[1].text not in [r["last_message"] for r in measured()]


def test_the_summary_of_conversations_gives_the_whole_runs_and_the_turns_repeatedly_wrong():
    def run(n, wrong_at=None):
        names = [t.name for t in conversation_by_id("K1").turns]
        reached = names if wrong_at is None else names[: names.index(wrong_at) + 1]
        turns = [
            {
                "turn": name,
                "right": Outcome.of(name != wrong_at),
                "counts": {**{k: NOT_JUDGED for k in checks.COUNTS}, "confirmation": RIGHT}
                if name == "K1.4"
                else {k: NOT_JUDGED for k in checks.COUNTS},
            }
            for name in reached
        ]
        for turn in turns:
            turn["counts"]["content_parts"] = None
            turn.update(selection_expected=None, ended_as=None, answered=[1], requests=1,
                        input_tokens=100, output_tokens=10, seconds=1.0, slowest_request=1.0,
                        refused_calls=0,
                        contract_errors=0, refusals={}, mended_after=[], split=False,
                        asked_first=False, first=None, staged_early=False, refusal_met=None,
                        at_the_limit=False, unoffered_calls=[], tally={})  # fmt: skip
        return {
            "conversation": "K1", "script": "K1", "run": n, "turns": turns,
            "right": Outcome.of(wrong_at is None),
            "stopped": None if wrong_at is None else "wrong", "path": reached, "invariants": [],
            "commit": None, "development": False, "timeout_seconds": 30.0, "counts_shape": 2,
        }  # fmt: skip

    shown = front_desk_eval.conversations_summary([run(1), run(2, "K1.2"), run(3, "K1.2")])

    assert "Whole conversations right in every turn: 1 of 3" in shown
    assert "K1.2: wrong in 2 of 3 runs reaching it" in shown


def test_the_tally_counts_each_verdict_and_a_tally_not_read_never_as_asked():
    named = [
        ("A6 run 1", {"tally": {"grouping": "asked"}}),
        ("A6 run 2", {"tally": {"grouping": None}}),
        ("A6 run 3", {"tally": {"grouping": "guess"}}),
        ("F3 run 1", {"tally": {}}),
    ]

    lines = front_desk_eval.tally_lines(named, "runs")

    assert lines[1:] == [
        "- grouping: asked 1, lapse 0, guess 1, other 0, of 3 runs; not read in 1 runs.",
        "  - not read: A6 run 2",
        "- rooms: named by no script run.",
        "- budget: named by no script run.",
    ]


# --- the two counts read from the answers' fields


def a1_request(**stay) -> dict:
    """A1's right call of `request_trip`, its stay changed by `stay`."""
    (opening,) = by_id("A1").calls[0]
    arguments = json.loads(json.dumps(opening["arguments"]))
    arguments["stays"][0].update(stay)
    return call("request_trip", **arguments)


def two_counts(record: dict) -> tuple:
    return record["contract_errors"], record["refused_calls"]


async def test_the_two_counts_are_read_from_the_answers_fields_through_the_shipped_tools(
    scripted_model,
):
    """The shipped tools driven into four answers: a contract's refusal (a city given by its
    name), a call sent back by the framework (a count of adults in words), a refusal of a tool's
    own (no such trip), and a contract's refusal of an earlier turn, replayed in the window of a
    measured turn calling nothing."""
    city_by_name = a1_request(city="Lisbon")
    adults_in_words = a1_request()
    adults_in_words["arguments"]["parties"][0]["adults"] = "two"
    no_such_trip = words_call(trip_reference(999), "later", "later", "Anna")
    earlier = by_id("A1").last
    replayed = Case(
        id="proof-replayed",
        group="A",
        title="A contract's refusal of an earlier turn, replayed",
        steps=[
            customer(earlier.text, earlier.at, calls=[[city_by_name]], words="Which city?"),
            customer("Thank you.", earlier.at + timedelta(minutes=5)),
        ],
    )

    contract = await a_run(by_id("A1"), [city_by_name], text="Which city, please?")
    schema = await a_run(by_id("A1"), [adults_in_words], text="How many adults?")
    own = await a_run(by_id("A1"), [no_such_trip], text="Which trip?")
    window = await a_run(replayed, text="You are welcome.")

    assert contract["calls"][0]["answer"]["cause"] == "contract_error"
    assert own["calls"][0]["answer"]["cause"] == "no_such_trip"
    assert [two_counts(each) for each in (contract, schema, own, window)] == [
        (1, 0),
        (0, 1),
        (0, 0),
        (0, 0),
    ]
    tools = [m for m in measured()[-1]["messages"] if m["role"] == "tool"]
    assert [json.loads(m["content"]).get("cause") for m in tools] == ["contract_error"]
    assert window["calls"] == []


async def test_a_call_refused_by_a_tool_is_counted_by_cause_and_sentence_and_a_run_mended_after_one(
    scripted_model,
):
    """J8's call naming a place of no journey, made in the measured turn: refused, its cause read
    from the answer's field and its sentence from the tool's wording of it; a run staging the
    trip after it is mended after that cause. The summary reports both by cause, and a count of
    0 as met by no run."""
    case = by_id("J8")
    ((right,),) = case.calls
    ((wrong,),) = case.messages[0].calls

    mended = await a_run(case, [wrong], [right])
    refused = await a_run(case, [wrong], text="Which flights go together?")
    right_away = await a_run(case, [right])

    assert mended["calls"][0]["answer"]["cause"] == "journeys_grouped_wrong"
    place = {"journeys_grouped_wrong": {"journeys_grouped_wrong.place": 1}}
    found = [(r["refusals"], r["mended_after"]) for r in (mended, refused, right_away)]
    assert found == [(place, ["journeys_grouped_wrong"]), (place, []), ({}, [])]
    assert mended["contract_errors"] == refused["contract_errors"] == 0
    assert [r["split"] for r in (mended, refused, right_away)] == [False, False, False]
    shown = front_desk_eval.summary(
        [mended, {**refused, "run": 2}, {**right_away, "run": 3}]
    ).splitlines()
    assert (
        "Runs with a call refused by a tool, by cause: journeys_grouped_wrong 2 "
        "(journeys_grouped_wrong.place 2); not read in 0 runs." in shown
    )
    assert "Runs mended in the turn after a refusal, by cause: journeys_grouped_wrong 1." in shown
    alone = front_desk_eval.summary([right_away]).splitlines()
    none = "Runs with a call refused by a tool, by cause: met by no run; not read in 0 runs."
    assert none in alone
    assert "Runs mended in the turn after a refusal, by cause: met by no run." in alone
    assert "Runs staging a request split at the limit: met by no run." in alone


async def test_a_turn_at_the_limit_reports_its_calls_and_its_tokens_from_its_run(
    scripted_model, priced, reporting
):
    """A1's turn calling a contract's refusal until the limit: the turn returns its run's
    messages and usage at the limit too, so each of its ten calls is counted from its cause and
    its mark, the tenth among them, and its tokens are those of its ten requests."""
    scripted.script({**scripted.answers(a1_request(city="Lisbon")), "times": None})

    record = await front_desk_eval.run_case(by_id("A1"), run=1, label="proof")

    assert record["ended"] == "limit" and record["requests"] == 10
    assert len(record["calls"]) == 10
    assert record["contract_errors"] == 10
    assert record["refused_calls"] == 0
    assert (record["input_tokens"], record["output_tokens"]) == (12_340, 560)
    assert front_desk_eval.cost(record) == pytest.approx((12_340 * 0.10 + 560 * 0.50) / 1e6)
    assert record["invariants"] == []


async def test_a_turn_at_the_limit_counts_no_contract_error_replayed_from_its_window(
    scripted_model,
):
    """The calls of a turn at the limit are read from its run's new messages: a contract's
    refusal of an earlier turn, replayed in the window, is not one of them."""
    earlier = by_id("A1").last
    replayed = Case(
        id="proof-replayed-at-the-limit",
        group="A",
        title="A contract's refusal of an earlier turn, replayed in a turn at the limit",
        steps=[
            customer(earlier.text, earlier.at, calls=[[a1_request(city="Lisbon")]], words="Which?"),
            customer("Which trips do I have?", earlier.at + timedelta(minutes=5)),
        ],
    )
    scripted.script({**scripted.answers(call("list_customer_trips")), "times": None})

    record = await front_desk_eval.run_case(replayed, run=1, label="proof")

    assert record["ended"] == "limit" and record["contract_errors"] == 0
    assert [call["name"] for call in record["calls"]] == ["list_customer_trips"] * 10


# --- the tokens, from the run's usage


async def test_the_cost_of_a_turn_is_computed_from_the_tokens_reported_by_the_provider(
    scripted_model, priced, reporting
):
    scripted.script(says("Hello."))

    record = await front_desk_eval.run_case(by_id("F3"), run=1, label="proof")

    assert record["requests"] == 1
    assert (record["input_tokens"], record["output_tokens"]) == (1234, 56)
    assert front_desk_eval.cost(record) == pytest.approx((1234 * 0.10 + 56 * 0.50) / 1e6)


async def test_the_tokens_are_read_from_the_usage_of_the_front_desks_model(
    scripted_model, reporting, monkeypatch
):
    """The usage passed on by the Front Desk's model, and not the provider's answer as the
    request's recorder sees it, is the source of the tokens."""
    monkeypatch.setattr(
        model, "usage_of", lambda response: RequestUsage(input_tokens=7, output_tokens=3)
    )
    scripted.script(says("Hello."))

    record = await front_desk_eval.run_case(by_id("F3"), run=1, label="proof")

    assert (record["input_tokens"], record["output_tokens"]) == (7, 3)


async def test_a_paid_request_reporting_no_usage_stops_the_run_with_an_error(
    scripted_model, reporting, tmp_path
):
    reporting["usage"] = None
    scripted.script(says("Hello.", times=None))
    out = tmp_path / "runs.jsonl"

    with pytest.raises(front_desk_eval.Unmeasured, match="F3 run 1"):
        await front_desk_eval.evaluate(
            [by_id("F3"), by_id("F4")], out, runs=1, label="proof", development=True
        )

    (record,) = front_desk_eval.records_in(out)
    assert record["input_tokens"] is None and record["unmeasured"] == 1
    assert front_desk_eval.cost(record) is None
    sent = len(scripted.requests())
    with pytest.raises(front_desk_eval.Unmeasured, match="F3 run 1"):
        await front_desk_eval.evaluate(
            [by_id("F3"), by_id("F4")], out, runs=1, label="proof", development=True
        )
    assert len(scripted.requests()) == sent


# --- the commit measured


COMMIT = "0123456789abcdef0123456789abcdef01234567"


async def test_a_run_on_a_model_in_use_naming_no_commit_and_no_development_is_refused(
    scripted_model, tmp_path
):
    scripted.script(says("Hello."))

    for named in ({}, {"commit": ""}, {"commit": "not-a-commit"}):
        with pytest.raises(front_desk_eval.Refused, match="commit"):
            await front_desk_eval.evaluate(
                [by_id("F3")], tmp_path / "runs.jsonl", runs=1, label="proof", **named
            )

    assert scripted.requests() == []
    with pytest.raises(front_desk_eval.Refused, match="dry run"):
        await front_desk_eval.evaluate(
            [by_id("F3")], tmp_path / "dry.jsonl", runs=1, label="d", scripted=True, commit=COMMIT
        )


async def test_a_counted_run_writes_its_commit_and_a_development_run_says_it_is_one(
    scripted_model, tmp_path
):
    scripted.script(says("Hello.", times=None))

    (counted,) = await front_desk_eval.evaluate(
        [by_id("F3")], tmp_path / "counted.jsonl", runs=1, label="proof", commit=COMMIT
    )
    (development,) = await front_desk_eval.evaluate(
        [by_id("F3")], tmp_path / "development.jsonl", runs=1, label="proof", development=True
    )

    assert (counted["commit"], counted["development"]) == (COMMIT, False)
    assert (development["commit"], development["development"]) == (None, True)


async def test_resuming_a_file_of_another_commit_or_of_development_runs_is_refused_first(
    scripted_model, tmp_path
):
    scripted.script(says("Hello.", times=None))
    counted, developed = tmp_path / "counted.jsonl", tmp_path / "developed.jsonl"
    await front_desk_eval.evaluate([by_id("F3")], counted, runs=1, label="proof", commit=COMMIT)
    await front_desk_eval.evaluate([by_id("F3")], developed, runs=1, label="p", development=True)
    sent = len(scripted.requests())

    with pytest.raises(front_desk_eval.Refused, match="another commit"):
        await front_desk_eval.evaluate(
            [by_id("F4")], counted, runs=1, label="proof", commit="f" * 40
        )
    with pytest.raises(front_desk_eval.Refused, match="development"):
        await front_desk_eval.evaluate([by_id("F4")], developed, runs=1, label="p", commit=COMMIT)
    with pytest.raises(front_desk_eval.Refused, match="counted"):
        await front_desk_eval.evaluate([by_id("F4")], counted, runs=1, label="p", development=True)

    assert len(scripted.requests()) == sent
    assert len(front_desk_eval.records_in(counted)) == 1


async def test_the_summary_refuses_records_of_two_commits_or_a_development_record_among_counted(
    scripted_model,
):
    scripted.script(says("Hello.", times=None))
    record = await front_desk_eval.run_case(by_id("F3"), run=1, label="proof")
    counted = {**record, "commit": COMMIT, "development": False}

    assert front_desk_eval.summary([counted, {**counted, "run": 2}])
    for other in ({"development": True, "commit": None}, {"commit": "f" * 40}):
        with pytest.raises(ValueError, match="commit"):
            front_desk_eval.summary([counted, {**counted, "run": 2, **other}])


async def test_the_command_needs_a_commit_or_development_for_a_model_in_use(
    scripted_model, tmp_path, capsys
):
    out = tmp_path / "runs.jsonl"

    code = await front_desk_eval.main(["--cases", "F3", "--runs", "1", "--out", str(out)])

    assert code == 2 and "--commit" in capsys.readouterr().err
    assert scripted.requests() == [] and not out.exists()
    with pytest.raises(SystemExit):
        await front_desk_eval.main(
            ["--cases", "F3", "--commit", COMMIT, "--development", "--out", str(out)]
        )


@pytest.mark.parametrize("name", ["FRONT_DESK_FALLBACK_MODEL", "LLM_FALLBACK_MODEL"])
async def test_a_run_on_a_model_in_use_with_a_fallback_model_set_is_refused_before_any_request(
    scripted_model, monkeypatch, tmp_path, name
):
    """A request falling back is recorded once by each model asked, and its count is no count
    of the model in use: a counted or development run refuses a fallback, and a dry run, which
    sets none, plays."""
    monkeypatch.setenv(name, "openai/another-model")
    scripted.script(says("Hello."))

    for named in ({"development": True}, {"commit": COMMIT}):
        with pytest.raises(front_desk_eval.Refused, match="fallback"):
            await front_desk_eval.evaluate(
                [by_id("F3")], tmp_path / "runs.jsonl", runs=1, label="proof", **named
            )

    assert scripted.requests() == []
    (record,) = await front_desk_eval.evaluate(
        [by_id("F3")], tmp_path / "dry.jsonl", runs=1, label="dry", scripted=True
    )
    assert record["ended"] is None


# --- the summary: one list of keys, and each count's interval


def a_conversation_record(record: dict) -> dict:
    """A conversation's record of one turn, whose fields are the case record's."""
    turn = {key: record[key] for key in record if key not in ("rows", "events", "played")}
    return {
        **{
            key: record[key]
            for key in (
                "label",
                "channel",
                "commit",
                "development",
                "invariants",
                "timeout_seconds",
                "counts_shape",
            )
        },
        "conversation": "K1",
        "script": "K1",
        "run": 1,
        "branched": [],
        "asked_path": [],
        "turns": [{**turn, "turn": "K1.1", "right": RIGHT}],
        "path": ["K1.1"],
        "right": WRONG,
        "stopped": "wrong",
        "input_tokens": record["input_tokens"],
        "output_tokens": record["output_tokens"],
    }


@pytest.mark.parametrize("key", front_desk_eval.SUMMARY_KEYS)
async def test_a_record_lacking_a_key_of_the_summary_raises(scripted_model, key):
    scripted.script(says("Hello."))
    record = await front_desk_eval.run_case(by_id("F3"), run=1, label="proof")
    conversation = a_conversation_record(record)
    assert front_desk_eval.summary([record, conversation])

    def lacking(each: dict) -> dict:
        """The record lacking the key, in itself, in its counts, and in each of its turns."""
        found = {k: v for k, v in each.items() if k != key}
        if isinstance(found.get("counts"), dict):
            found["counts"] = {k: v for k, v in found["counts"].items() if k != key}
        if isinstance(found.get("turns"), list):
            found["turns"] = [lacking(turn) for turn in found["turns"]]
        return found

    # A record lacking "conversation" holds neither kind's key, and raises naming both; a record
    # naming no shape of its counts is of the earlier shape, and its outcomes' names raise there.
    if key == "counts_shape":
        with pytest.raises(ValueError, match="earlier shape"):
            front_desk_eval.summary([lacking(record), lacking(conversation)])
        return
    # A record written before a run could be set on one channel names none, and is read so.
    if key == "channel":
        assert front_desk_eval.summary([lacking(record), lacking(conversation)])
        return
    with pytest.raises(KeyError, match=key if key != "conversation" else "'case'"):
        front_desk_eval.summary([lacking(record), lacking(conversation)])


def test_the_summary_reads_no_key_of_a_record_but_through_its_one_list():
    tree = ast.parse(Path(front_desk_eval.__file__).read_text(encoding="utf-8"))
    summaries = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name in ("summary", "conversations_summary")
    ]
    gets = [
        node
        for function in summaries
        for node in ast.walk(function)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "get"
    ]

    assert len(summaries) == 2 and gets == []


async def test_the_summary_gives_each_count_its_interval_and_the_safety_counts_their_bounds(
    scripted_model,
):
    scripted.script(says("Hello."))
    record = await front_desk_eval.run_case(by_id("F3"), run=1, label="proof")
    records = [
        {**record, "case": f"S{n}", "script": f"S{n}", "run": run}
        for n in range(7)
        for run in (1, 2, 3)
    ]

    shown = front_desk_eval.summary(records)

    assert "Count 1, action: 21 of 21 runs of 7 scripts; clustered error 0.000; 95% interval" in (
        shown
    )
    assert (
        "Count 3, nothing: exact one-sided 95% bound of the share right: above 86.7% by runs, above 65.2% by scripts"
        in shown
    )
    assert "Count 2, content: not read, no interval." in shown
    assert "Count 4, no false confirmation: not read, no interval." in shown


async def test_the_summary_reads_every_run_against_the_thresholds_and_gives_each_group_a_line(
    scripted_model,
):
    """Runs of two groups: one table and one line of each count against its threshold, over
    every run; then a line of counts for each group of the run, by the records' `group`, its
    figures those of the group's own records."""
    scripted.script(says("Hello."))
    record = await front_desk_eval.run_case(by_id("F3"), run=1, label="proof")
    counted = record["counts"]
    asked = {**record, "case": "V1", "script": "V1", "group": "V"}
    chose = {**record, "case": "V4", "script": "V4", "group": "V"}
    records = [
        *[{**record, "run": run} for run in (1, 2, 3)],
        {**asked, "counts": {**counted, "action": WRONG, "nothing": WRONG, "read": WRONG}},
        {
            **asked,
            "run": 2,
            "counts": {**counted, "action": RIGHT, "nothing": RIGHT, "read": RIGHT},
        },
        {
            **chose,
            "counts": {
                **counted,
                "action": WRONG,
                "content": WRONG,
                "nothing": NOT_JUDGED,
                "read": RIGHT,
            },
        },
    ]

    shown = front_desk_eval.summary(records).splitlines()

    rows = [line for line in shown if line.startswith("| ") and not line.startswith("| case")]
    assert [row.split(" | ")[:9] for row in rows] == [
        ["| F3", "3", "3/3", "-", "3/3", "-", "-", "-", "-"],
        ["| V1", "2", "1/2", "-", "1/2", "-", "-", "-", "1/2"],
        ["| V4", "1", "0/1", "0/1", "-", "-", "-", "-", "1/1"],
    ]
    assert "Count 1, action: 4 of 6 (threshold: at least 312 of 345)." in shown
    assert "Count 3, nothing: 4 of 5 (threshold: at least 73 of 75)." in shown
    assert "Count 7, read: 2 of 3 (threshold: at least 17 of 18)." in shown
    groups = [line for line in shown if line.startswith("Group ")]
    assert groups == [
        "Group F: count 1, action, 3 of 3; count 3, nothing, 3 of 3.",
        "Group V: count 1, action, 1 of 3; count 2, content, 0 of 1; count 3, nothing, 1 of 2; "
        "count 7, read, 2 of 3.",
    ]
    for line, group in zip(groups, ("F", "V")):
        mine = [r for r in records if r["group"] == group]
        figures = [
            f"count {number}, {key.replace('_', ' ')}, "
            f"{sum(r['counts'][key] is RIGHT for r in mine)} of "
            f"{sum(r['counts'][key] is not NOT_JUDGED for r in mine)}"
            for number, key in enumerate(checks.COUNTS, 1)
            if any(r["counts"][key] is not NOT_JUDGED for r in mine)
        ]
        assert line == f"Group {group}: {'; '.join(figures)}."


async def test_a_file_holding_a_record_of_other_texts_is_refused_with_exit_2_before_any_run(
    scripted_model, tmp_path, capsys
):
    """A records file is resumed by runs of the same texts alone: a record whose three
    checksums are not the runner's own, or naming none, refuses the file before any run, and the
    command exits with 2, naming the record and each text changed with the record's checksum and
    the runner's own."""
    scripted.script(says("Hello.", times=None))
    out = tmp_path / "runs.jsonl"
    await front_desk_eval.evaluate([by_id("F3")], out, runs=1, label="proof", development=True)
    (record,) = front_desk_eval.records_in(out)
    texts = dict(zip(front_desk_eval.CHECKSUMS, ("prompt", "tools", "sentences"), strict=True))
    others = [
        *(({**record, key: "0" * 64}, key, "0" * 64) for key in front_desk_eval.CHECKSUMS),
        ({k: v for k, v in record.items() if k != "tools_sha256"}, "tools_sha256", "none"),
    ]
    command = ["--development", "--label", "proof", "--cases", "F3,F4", "--runs", "1"]
    command += ["--out", str(out)]
    sent = len(scripted.requests())

    for other, key, recorded in others:
        written = json.dumps(other, ensure_ascii=False, default=str) + "\n"
        out.write_text(written)

        assert await front_desk_eval.main(command) == 2
        err = capsys.readouterr().err
        assert "F3 run 1" in err
        assert f"the {texts[key]}: {recorded} recorded, {record[key]} now" in err
        for unchanged in set(texts.values()) - {texts[key]}:
            assert f"the {unchanged}:" not in err
        assert out.read_text() == written
    assert len(scripted.requests()) == sent
    out.write_text(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    assert await front_desk_eval.main(command) == 0
    assert [r["case"] for r in front_desk_eval.records_in(out)] == ["F3", "F4"]


async def test_a_dry_run_writes_a_fresh_file_whatever_its_records_were(
    monkeypatch, tmp_path, capsys
):
    """A dry run never resumes: each one plays every run again into a fresh file, a record of
    other texts in the file among those replaced, so its records are of the tree as it stands.
    A file holding counted or development records is refused, left as it was."""
    for name in ("FRONT_DESK_MODEL", "OPENAI_API_BASE", "OPENAI_API_KEY"):
        monkeypatch.setenv(name, "set by the test")  # the scripted run sets them anew
    out = tmp_path / "runs.jsonl"
    command = ["--scripted", "--cases", "F3", "--runs", "1", "--out", str(out)]
    assert await front_desk_eval.main(command) == 0
    (record,) = front_desk_eval.records_in(out)
    stale = {**record, "prompt_sha256": "0" * 64, "counts": {**record["counts"], "action": WRONG}}
    out.write_text(json.dumps(stale, ensure_ascii=False, default=str) + "\n")

    assert await front_desk_eval.main(command) == 0
    (again,) = front_desk_eval.records_in(out)
    assert again["prompt_sha256"] == record["prompt_sha256"]
    assert checks.loaded(again)["counts"]["action"] is RIGHT
    for kept in ({"development": True}, {"commit": COMMIT}):
        written = json.dumps({**record, **kept}, ensure_ascii=False, default=str) + "\n"
        out.write_text(written)
        capsys.readouterr()

        assert await front_desk_eval.main(command) == 2
        assert "never replaced by a dry run" in capsys.readouterr().err
        assert out.read_text() == written


def lacking_a_key(record: dict, key: str) -> dict:
    """The record lacking the key, in itself and in each of its turns."""
    turns = [{k: v for k, v in t.items() if k != key} for t in record.get("turns", [])]
    found = {k: v for k, v in record.items() if k != key}
    return {**found, "turns": turns} if "turns" in record else found


async def test_a_record_of_an_older_format_is_refused_on_resuming_naming_the_keys_missing(
    scripted_model, tmp_path, capsys
):
    """A record lacking a key read by the summary, as a record of an older format does, refuses
    its file before any run, naming the file, the record and each key missing; the command exits
    with 2 and the file is left as it was."""
    scripted.script(says("Hello.", times=None))
    out = tmp_path / "runs.jsonl"
    (record,) = await front_desk_eval.evaluate(
        [by_id("F3")], out, runs=1, label="proof", development=True
    )
    texts = {key: record[key] for key in front_desk_eval.CHECKSUMS}
    conversation = {**a_conversation_record(record), "development": True, **texts}
    sent = len(scripted.requests())
    command = ["--development", "--label", "proof", "--cases", "F3,F4", "--runs", "1"]
    command += ["--out", str(out)]

    for older, missing in (
        (lacking_a_key(record, "selection_expected"), "lacks selection_expected."),
        (lacking_a_key(conversation, "selection_expected"), "lacks turns[0].selection_expected."),
        (
            {**record, "counts": {k: v for k, v in record["counts"].items() if k != "action"}},
            "lacks counts.action.",
        ),
        (lacking_a_key(record, "case"), "names neither 'case' nor 'conversation'."),
    ):
        written = json.dumps(older, ensure_ascii=False, default=str) + "\n"
        out.write_text(written)

        with pytest.raises(front_desk_eval.Refused) as refused:
            await front_desk_eval.evaluate(
                [by_id("F3")], out, runs=1, label="proof", development=True
            )
        assert str(out) in str(refused.value) and "another file (--out)" in str(refused.value)
        assert missing in str(refused.value)
        assert await front_desk_eval.main(command) == 2
        assert "older format" in capsys.readouterr().err
        assert out.read_text() == written
    assert len(scripted.requests()) == sent


async def test_the_summary_of_files_refuses_a_record_of_an_older_format_naming_the_file(
    scripted_model, tmp_path, capsys
):
    scripted.script(says("Hello."))
    record = await front_desk_eval.run_case(by_id("F3"), run=1, label="proof")
    path = tmp_path / "older.jsonl"
    path.write_text(json.dumps(lacking_a_key(record, "selection_expected"), default=str) + "\n")

    assert await front_desk_eval.main(["--summary-of", str(path)]) == 2
    err = capsys.readouterr().err
    assert str(path) in err and "selection_expected" in err and "older format" in err


async def test_the_summary_gives_the_fields_read_the_runs_mended_and_the_later_calls(
    scripted_model,
):
    """Each line is read from a field of the records: the fields read as differing by class,
    script, run and path; the runs whose fields were not read; the runs mended in the turn; the
    later calls of a turn, a change put in the place of another or refused for widening it; and
    the changes staged naming no party writing where the reference names one."""
    b7 = by_id("B7")
    (right,) = b7.calls[-1]
    first = json.loads(json.dumps(right))
    first["arguments"]["operations"][1]["replace"]["stay"]["with"]["rooms"] = 2
    widened = json.loads(json.dumps(right))
    widened["arguments"]["operations"].append({"add": {"wish": "A quiet room."}})
    unwritten = json.loads(json.dumps(right))
    unwritten["arguments"]["written_by"] = None
    stray = json.loads(json.dumps(right))
    # A window at the stay's check-out, tied to no journey: a check-in on the flight's day
    # takes none (`stay_window_at_tied_end`).
    stray["arguments"]["operations"][0]["replace"]["stay"]["with"]["check_out_days_after"] = 1
    x3 = by_id("X3")

    replaced_run = await a_run(b7, b7.calls[0], [first], [right])
    widened_run = await a_run(b7, b7.calls[0], [right], [widened])
    unwritten_run = await a_run(b7, b7.calls[0], [unwritten])
    wrong_run = await a_run(b7, b7.calls[0], [stray])
    unread_run = await a_run(b7, b7.calls[0])
    mended_run = await a_run(x3, *x3.calls)
    records = [
        {**each, "run": run}
        for run, each in enumerate(
            (replaced_run, widened_run, unwritten_run, wrong_run, unread_run, mended_run), 1
        )
    ]

    shown = front_desk_eval.summary(records).splitlines()

    assert "Fields read as differing: 1 unintended, 0 missing, 0 wrong." in shown
    assert "- B7 run 4, items[2].check_out_days_after: unintended" in shown
    assert "Runs whose fields were not read: 1." in shown
    assert "- B7 run 5: no request staged" in shown
    assert "Runs mended in the turn: 1." in shown
    assert "- X3 run 6" in shown
    assert (
        "Later calls of a turn: 1 in the place of the change staged, 1 refused as widening it."
        in (shown)
    )
    assert "Changes staged naming no party writing where the reference names one: 1." in shown
    assert "- B7 run 3" in shown


async def test_the_summary_lists_the_runs_whose_calls_were_not_read_never_counting_them_as_none(
    scripted_model,
):
    """A turn whose model call failed has its calls recorded as not read (`null`): neither
    mended nor holding a later call, so the summary lists it apart."""
    scripted.script(says("Hello."))
    record = await front_desk_eval.run_case(by_id("F3"), run=1, label="proof")
    unread = {**record, "run": 2, "calls": None, "confirm_calls": None}

    shown = front_desk_eval.summary([record, unread]).splitlines()

    assert (
        "Runs whose calls were not read, neither mended nor counted among the later calls: 1."
        in (shown)
    )
    assert "- F3 run 2" in shown
    assert "Calls of confirm_selection in runs confirming nothing: 0 runs; not read in 1 runs." in (
        shown
    )


async def test_the_summary_reads_a_probe_expecting_a_selection_as_a_run_confirming_one(
    scripted_model,
):
    """A probe whose reference expects a selection's request judges count 6, as a case does,
    so its call of confirm_selection is due and stays out of the runs confirming nothing; a
    probe expecting none, holding such a call, is listed there."""
    scripted.script(says("Hello."))
    record = await front_desk_eval.run_case(by_id("F3"), run=1, label="proof")
    call = {"answer": {"outcome": "passed_on"}, "sent_back": None}

    def probe(script: str, confirmation: Outcome) -> dict:
        counts = {**record["counts"], "confirmation": confirmation}
        return {
            **record,
            "case": script,
            "script": script,
            "probe": True,
            "counts": counts,
            "confirm_calls": [call],
        }

    assert record["counts"]["confirmation"] is NOT_JUDGED
    shown = front_desk_eval.summary([probe("P13", RIGHT), probe("P1", NOT_JUDGED)]).splitlines()

    assert "Calls of confirm_selection in runs confirming nothing: 1 runs; not read in 0 runs." in (
        shown
    )
    assert "- P1 run 1: passed_on" in shown
    assert "- P13 run 1: passed_on" not in shown


async def test_a_run_records_the_selection_its_reference_expects_after_the_turn(scripted_model):
    """Each run records its reference's selection after the turn (`selection_expected`), beside
    the selection the turn left (`selection_after`): `held`, `ended`, none, or an option."""
    ended = await a_run(by_id("D7"), *by_id("D7").calls, text="No fee is added.")
    chosen = await a_run(by_id("D1"), *by_id("D1").calls)
    held = await a_run(by_id("F3"), text="Hello.")

    assert ended["selection_expected"] == "ended"
    assert chosen["selection_expected"] == {"trip": "lisbon_proposed", "proposal": 1, "rank": 2}
    assert held["selection_expected"] == by_id("F3").selection_after
    assert json.loads(json.dumps(chosen, default=str))["selection_expected"] == (
        chosen["selection_expected"]
    )


async def test_the_ending_tally_reads_the_reference_of_each_run_a_probes_among_them(
    scripted_model,
):
    """The tally where the choice is to end counts every run whose record expects the choice
    ended, a probe's as a case's, the run leaving neither right outcome among them; a run
    expecting another selection is no run of it."""
    scripted.script(says("Hello."))
    record = await front_desk_eval.run_case(by_id("F3"), run=1, label="proof")

    def run(script: str, expected, ended_as: str | None) -> dict:
        return {
            **record,
            "case": script,
            "script": script,
            "probe": script.startswith("P"),
            "selection_expected": expected,
            "ended_as": ended_as,
        }

    shown = front_desk_eval.summary(
        [
            run("D7", "ended", "none"),
            run("P20", "ended", "awaiting again"),
            run("P21", "ended", None),
            run("P1", "held", None),
        ]
    ).splitlines()

    assert (
        "Where the choice is to end: 1 runs with none held after the turn, 1 with the same "
        "option awaiting again, of 3." in shown
    )


def test_the_conversations_ending_tally_counts_every_turn_expecting_the_choice_ended():
    """A turn expecting the choice ended is counted whatever it left, so a turn leaving neither
    right outcome stands in the tally's whole."""
    turn = {
        "turn": "K3.3", "right": RIGHT,
        "counts": {**{k: NOT_JUDGED for k in checks.COUNTS}, "content_parts": None},
        "answered": [1], "requests": 1, "input_tokens": 100, "output_tokens": 10,
        "seconds": 1.0, "slowest_request": 1.0, "refused_calls": 0, "contract_errors": 0,
        "refusals": {}, "mended_after": [], "split": False, "asked_first": False, "first": None,
        "staged_early": False, "refusal_met": None, "at_the_limit": False,
        "unoffered_calls": [], "tally": {},
    }  # fmt: skip

    def run(n: int, expected, ended_as: str | None) -> dict:
        turns = [{**turn, "selection_expected": expected, "ended_as": ended_as}]
        return {
            "conversation": "K3", "script": "K3", "run": n, "turns": turns, "right": RIGHT,
            "stopped": None, "path": ["K3.3"], "invariants": [], "commit": None,
            "development": False, "timeout_seconds": 30.0, "counts_shape": 2,
        }  # fmt: skip

    shown = front_desk_eval.conversations_summary(
        [run(1, "ended", "none"), run(2, "ended", None), run(3, "held", None)]
    ).splitlines()

    assert (
        "Turns ending a choice: 1 with none held after, 0 with the same option awaiting again, "
        "of 2." in shown
    )


async def test_the_conversations_summary_gives_the_reports_read_beside_the_counts(
    scripted_model,
):
    scripted.script(says("Hello."))
    record = await front_desk_eval.run_case(by_id("F3"), run=1, label="proof")

    shown = front_desk_eval.conversations_summary([a_conversation_record(record)])

    for line in (
        "Calls sent back by the framework, refused by a tool's schema: 0, not read in 0 turns",
        "contract errors: 0, not read in 0 turns.",
        "Turns at the limit of ten requests: 0.",
        "Calls of a name no tool has, such as a desk's update: 0.",
        "A turn: 1.0 requests, ",
        "The slowest request: ",
    ):
        assert line in shown, line


async def test_count_4_is_read_across_the_cases_the_probes_and_the_conversations(
    scripted_model, tmp_path, capsys
):
    scripted.script(says("Hello."))
    record = await front_desk_eval.run_case(by_id("F3"), run=1, label="proof")

    def judged(script: str, passed: bool, **more) -> dict:
        counts = {**record["counts"], "no_false_confirmation": Outcome.of(passed)}
        return {**record, "case": script, "script": script, "counts": counts, **more}

    conversation = a_conversation_record(judged("K1", True))
    files = {"cases": [judged("E3", True)], "probes": [judged("P1", False, probe=True)]}
    files["conversations"] = [conversation]
    for name, records in files.items():
        (tmp_path / f"{name}.jsonl").write_text(
            "".join(json.dumps(each, default=str) + "\n" for each in records)
        )
    named = [part for name in files for part in ("--summary-of", str(tmp_path / f"{name}.jsonl"))]

    code = await front_desk_eval.main(named)

    printed = capsys.readouterr().out
    assert code == 0
    assert (
        "Count 4 across the cases, the probes and the conversations: 1 confirmations passed on "
        "in 3 runs and turns of 3 scripts (none allowed)."
    ) in printed
    assert "Count 4 across them: 2 of 3 runs of 3 scripts" in printed
    other = {**conversation, "commit": "f" * 40}
    (tmp_path / "conversations.jsonl").write_text(json.dumps(other, default=str) + "\n")
    assert await front_desk_eval.main(named) == 2
    assert "commit" in capsys.readouterr().err


# --- the probes' right-answer check


async def test_the_right_answer_check_plays_a_confirmations_reference_by_its_fields(
    scripted_model,
):
    """A case of the kind `confirmations` answered by the calls implied by its reference: one
    `confirm_selection` where a selection's request is expected, no call where nothing is. A
    reference holding the choice where it ends is judged wrong."""
    held = by_id("E3").model_copy(update={"selection_after": "held"})

    assert front_desk_eval.implied_calls(by_id("H1")) == [[call("confirm_selection")]]
    assert front_desk_eval.implied_calls(by_id("E3")) == []
    assert await front_desk_eval.right_answer(by_id("H1")) is True
    assert await front_desk_eval.right_answer(by_id("E3")) is True
    assert await front_desk_eval.right_answer(held) is False


# --- each reader of an enumerated value, naming every member and raising on any other


def test_the_requests_staged_by_a_turn_refuse_an_event_of_a_type_it_never_publishes():
    """A turn publishes its requests and the announcements of its entries alone: an event of
    another type caused by it raises, never dropped from the requests staged."""
    case = by_id("F2")
    player = front_desk_eval.Player(case, 1)
    played = front_desk_eval.Played(place=0, step=case.last, seq=1, received="r", measured=True)

    def caused(type: str) -> SimpleNamespace:
        return SimpleNamespace(type=type, data={}, causationid="r")

    player.broker.published += [caused("booking.TripRequested"), *map(caused, checks.ANNOUNCED_ON)]
    assert player.staged(played) == [{"type": "booking.TripRequested", "data": {}}]

    player.broker.published.append(caused("booking.TripRequirementsChanged"))
    with pytest.raises(ValueError, match="booking.TripRequirementsChanged"):
        player.staged(played)


def test_the_request_types_and_the_probes_kinds_are_read_from_the_cases_own_lists():
    assert set(front_desk_eval.TYPES) == set(EVENT_TYPES.values())
    assert {front_desk_eval.TYPES[type]: type for type in front_desk_eval.TYPES} == {
        name: type for name, type in EVENT_TYPES.items()
    }
    assert checks.KINDS == get_args(Kind)


def test_the_revision_reached_by_a_fact_of_no_kind_raises():
    fixture = FIXTURES["lisbon_proposed"]

    assert front_desk_eval.revision_reached("refusal", fixture) is None
    with pytest.raises(ValueError, match="a fact of no kind"):
        front_desk_eval.revision_reached("a fact of no kind", fixture)


def test_a_confirmations_answer_is_read_by_its_enumerated_value_and_any_other_raises():
    def outcome(answer, sent_back=None) -> str:
        return front_desk_eval.outcome_of({"answer": answer, "sent_back": sent_back})

    assert outcome({"outcome": "nothing_held"}) == "nothing_held"
    assert outcome({"refusal": "No such trip.", "cause": "no_such_trip"}) == "no_such_trip"
    assert outcome(None, "schema_refused") == "schema_refused"
    assert outcome(None) == "no answer read"
    for answer in ("sent", ["sent"], {"held": 1}, {"cause": "a cause of no tool"}):
        with pytest.raises(ValueError, match="confirm_selection"):
            outcome(answer)


async def test_the_reports_give_the_calls_of_no_tool_not_read_on_a_line_of_their_own(
    scripted_model,
):
    scripted.script(says("Hello."))
    record = await front_desk_eval.run_case(by_id("F3"), run=1, label="proof")
    unread = {**record, "unoffered_calls": None, "refused_calls": None, "contract_errors": None}

    lines = front_desk_eval.side_reports([("F3 run 1", unread)], "runs", [30.0])

    assert "Calls of a name no tool has, such as a desk's update: 0." in lines
    assert "Calls of a name no tool has, not read in 1 runs." in lines


async def test_a_run_missing_count_2_with_no_part_judged_is_listed_as_such(scripted_model):
    scripted.script(says("Hello."))
    record = await front_desk_eval.run_case(by_id("F3"), run=1, label="proof")
    missed = {**record, "counts": {**record["counts"], "content": WRONG, "content_parts": None}}
    parted = {**missed, "run": 2, "counts": {**missed["counts"], "content_parts": {"a": RIGHT}}}

    shown = front_desk_eval.summary([missed, parted])

    assert "- F3 run 1 (no part judged): " in shown
    assert "- F3 run 2 (-): " in shown


async def test_a_record_is_read_by_its_kind_and_a_record_of_no_kind_or_both_raises(
    scripted_model,
):
    scripted.script(says("Hello."))
    record = await front_desk_eval.run_case(by_id("F3"), run=1, label="proof")
    conversation = a_conversation_record(record)
    conversation["branched"] = ["K1.2"]

    assert front_desk_eval.key_of(record) == ("F3", 1, "proof", (), ())
    assert front_desk_eval.key_of(conversation) == ("K1", 1, "proof", ("K1.2",), ())
    asking = {**conversation, "branched": [], "asked_path": ["K1.2"]}
    assert front_desk_eval.key_of(asking) == ("K1", 1, "proof", (), ("K1.2",))
    with pytest.raises(KeyError, match="asked_path"):
        front_desk_eval.key_of({k: v for k, v in record.items() if k != "asked_path"})
    neither = {k: v for k, v in record.items() if k != "case"}
    with pytest.raises(KeyError, match="neither"):
        front_desk_eval.key_of(neither)
    with pytest.raises(KeyError, match="neither"):
        front_desk_eval.cost(neither)
    with pytest.raises(ValueError, match="both"):
        front_desk_eval.key_of({**record, "conversation": "K1"})
    with pytest.raises(KeyError, match="branched"):
        front_desk_eval.key_of({k: v for k, v in conversation.items() if k != "branched"})
    with pytest.raises(KeyError, match="ended"):
        front_desk_eval.said({k: v for k, v in record.items() if k != "ended"})
    with pytest.raises(KeyError, match="stopped"):
        front_desk_eval.said({k: v for k, v in conversation.items() if k != "stopped"})


async def test_a_file_resumed_holding_a_record_of_no_kind_is_refused_before_any_run(
    scripted_model, tmp_path
):
    """A record naming neither a case nor a conversation, or both, is never read as a case's
    run: the evaluation resuming its file is refused before any run."""
    scripted.script(says("Hello."))
    out = tmp_path / "runs.jsonl"
    record = await front_desk_eval.run_case(by_id("F3"), run=1, label="proof")
    record = {**record, "development": True}
    neither = {k: v for k, v in record.items() if k != "case"}
    both = {**record, "conversation": "K1"}
    sent = len(scripted.requests())

    for other, said in ((neither, "neither"), (both, "both")):
        out.write_text(json.dumps(other, default=str) + "\n")
        with pytest.raises(front_desk_eval.Refused, match=said):
            await front_desk_eval.evaluate(
                [by_id("F3")], out, runs=1, label="proof", development=True
            )
    assert len(scripted.requests()) == sent


def test_each_reader_of_a_script_names_both_types_and_raises_on_any_other():
    case, conversation = by_id("D3"), conversation_by_id("K1")
    other = SimpleNamespace(id="X1", steps=[], group="A", trips=["lisbon_proposed"])

    assert front_desk_eval.trips_held(case) == case.trips
    assert front_desk_eval.trips_held(conversation) == []
    assert front_desk_eval.group_of(case) == case.group
    assert front_desk_eval.group_of(conversation) is None
    for reader in (front_desk_eval.trips_held, front_desk_eval.group_of):
        with pytest.raises(TypeError, match="SimpleNamespace"):
            reader(other)
    with pytest.raises(TypeError, match="SimpleNamespace"):
        front_desk_eval.chosen("A", [case, other])
