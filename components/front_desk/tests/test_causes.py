"""Why a call passed nothing on (design 06, Why a call passed nothing on): one enumeration of
causes, an allowlist.

- every refusing path of every tool answers with exactly one cause of the enumeration, beside
  its sentence, and every cause of a tool is answered by a path; a list told after the
  messages answered adds what the call named and what was told after, as fields;
- the cause is set by the code path refusing, never read from a text: every cause written in
  the package is a value written there, and a sentence reworded leaves its cause;
- no answer of the package holds an `error` outside a refusal;
- a value outside the enumeration raises, and a tool never answers with a mark of the
  framework's: the tools' causes and the framework's marks are apart.
"""

import ast
import json
import pathlib

import pytest
import scripted
from conftest import ANNA, DAVID
from facts import TRIP_ID, d, option, the_picks
from front_desk import agent, causes, history, requirements
from front_desk import trips as shown
from scripted import call
from trips_read import REFERENCE, proposal, trip_read

PACKAGE = pathlib.Path(causes.__file__).parent
SAID = "Please see to my trips."
PROPOSAL = f"{REFERENCE}-1"


async def answer_of_one_call(talking, made: dict, id: str = "chat-1") -> dict:
    """One message of Anna's: the scripted model makes the call, then answers with text. The
    call's answer, as the model read it."""
    scripted.script(scripted.answers(made, last_contains=[SAID]), scripted.says("Done."))
    await talking.say(ANNA, SAID, id)
    await talking.settled()
    assert talking.broker.failed == [] and talking.broker.poisoned == []
    answered = [m for m in scripted.requests()[-1]["messages"] if m.get("role") == "tool"]
    return json.loads(answered[-1]["content"])  # the call of this turn, the last answered


# --- the trips read by a path, and the arguments of a call


def annas_trip(trips, monkeypatch) -> None:
    """Anna's trip of `facts`, its proposal 1 holding option 1 and no suggestion."""
    trips.add(ANNA, TRIP_ID, trip_read(proposals=[proposal(1, [option(1, the_picks())])]))


def davids_trip(trips, monkeypatch) -> None:
    trips.add(DAVID, TRIP_ID, trip_read(customer_id=DAVID, proposals=[proposal(1, [])]))


def timed_out(trips, monkeypatch) -> None:
    annas_trip(trips, monkeypatch)
    monkeypatch.setattr(shown, "TIMEOUT", 0.05)
    trips.delay = 0.5


def unread(trips, monkeypatch) -> None:
    annas_trip(trips, monkeypatch)
    trips.failure = shown.Unread("the store is not reachable")


def nothing(trips, monkeypatch) -> None:
    pass


def party(name: str, **more) -> dict:
    return {"name": name, "adults": 1, "children": [], **more}


def stay(*parties: str) -> dict:
    return {
        "parties": list(parties),
        "city": "LIS",
        "check_in": d(10).isoformat(),
        "check_out": d(14).isoformat(),
    }


def flights(days_before: int) -> dict:
    journey = {
        "origin": "NYC",
        "destination": "LIS",
        "departure_date": d(10).isoformat(),
        "days_before": days_before,
    }
    return {"parties": ["Anna"], "journeys": [journey]}


def opened(**arguments) -> dict:
    return call("request_trip", **{"parties": [party("Anna")], **arguments})


def change(**arguments) -> dict:
    return call("change_trip", trip=REFERENCE, reason="As asked.", **arguments)


USD = {"currency": "USD"}
AT_MOST = {"currency": "USD", "at_most": {"amount": "900", "firm": False}}

# Every refusing path of every tool: what the path reads, the call, and its one cause. A path
# of `requirements.py` is named by the function raising.
PATHS = {
    # get_trip
    "get_trip, no reference": (nothing, call("get_trip", trip_reference="my trip"),
                               "not_a_trip_reference"),
    "get_trip, another's trip": (davids_trip, call("get_trip", trip_reference=REFERENCE),
                                 "no_such_trip"),
    "get_trip, timed out": (timed_out, call("get_trip", trip_reference=REFERENCE),
                            "read_timed_out"),
    "get_trip, unread": (unread, call("get_trip", trip_reference=REFERENCE), "read_failed"),
    # list_customer_trips
    "list, timed out": (timed_out, call("list_customer_trips"), "read_timed_out"),
    "list, unread": (unread, call("list_customer_trips"), "read_failed"),
    # request_inspiration
    "ideas, no origin": (nothing, call("request_inspiration", preferences="Sun.", budget_usd=900),
                         "no_origin"),
    "ideas, no budget": (nothing, call("request_inspiration", preferences="Sun.", budget_usd=0,
                                       origin="BOS"), "budget_not_above_zero"),
    # request_support
    "support, no reference": (nothing, call("request_support", summary="A", details="B",
                                            trip_reference="mine"), "not_a_trip_reference"),
    "support, another's trip": (davids_trip, call("request_support", summary="A", details="B",
                                                  trip_reference=REFERENCE), "no_such_trip"),
    "support, timed out": (timed_out, call("request_support", summary="A", details="B",
                                           trip_reference=REFERENCE), "read_timed_out"),
    "support, unread": (unread, call("request_support", summary="A", details="B",
                                     trip_reference=REFERENCE), "read_failed"),
    # reject_proposal
    "reject, no reference": (nothing, call("reject_proposal", proposal_reference="the first",
                                           reason="No."), "not_a_proposal_reference"),
    "reject, another's proposal": (davids_trip, call("reject_proposal", reason="No.",
                                                     proposal_reference=PROPOSAL),
                                   "no_such_proposal"),
    "reject, no such number": (annas_trip, call("reject_proposal", reason="No.",
                                                proposal_reference=f"{REFERENCE}-2"),
                               "no_such_proposal"),
    "reject, timed out": (timed_out, call("reject_proposal", proposal_reference=PROPOSAL,
                                          reason="No."), "read_timed_out"),
    "reject, unread": (unread, call("reject_proposal", proposal_reference=PROPOSAL,
                                    reason="No."), "read_failed"),
    # propose_selection
    "propose, no reference": (nothing, call("propose_selection", proposal_reference="the first",
                                            rank=1), "not_a_proposal_reference"),
    "propose, another's proposal": (davids_trip, call("propose_selection", rank=1,
                                                      proposal_reference=PROPOSAL),
                                    "no_such_proposal"),
    "propose, no such option": (annas_trip, call("propose_selection", rank=9,
                                                 proposal_reference=PROPOSAL), "no_such_option"),
    "propose, timed out": (timed_out, call("propose_selection", proposal_reference=PROPOSAL,
                                           rank=1), "read_timed_out"),
    "propose, unread": (unread, call("propose_selection", proposal_reference=PROPOSAL, rank=1),
                        "read_failed"),
    # request_trip
    "request_trip, contract": (nothing, opened(parties=[party("Anna", adults=0)],
                                               stays=[stay("Anna")]), "contract_error"),
    "request_trip, opened: two of one name": (nothing, opened(
        parties=[party("Anna"), party(" anna ")], stays=[stay("Anna")]), "name_taken"),
    "request_trip, party_of: infants below zero": (nothing, opened(
        parties=[party("Anna", infants_held=-1)], stays=[stay("Anna")]), "count_below_zero"),
    "request_trip, item_of: a party twice": (nothing, opened(stays=[stay("Anna", "anna")]),
                                             "party_named_twice"),
    "request_trip, journey_of: days below zero": (nothing, opened(flights=[flights(-1)]),
                                                  "count_below_zero"),
    "request_trip, party_named": (nothing, opened(stays=[stay("Anna", "Zoe")]), "no_such_party"),
    "request_trip, writer_of": (nothing, opened(stays=[stay("Anna")], written_by="Zoe"),
                                "writer_not_a_party"),
    "request_trip, met": (nothing, opened(stays=[stay("Anna")],
                                          budgets=[{"target": "everything", **USD}]),
                          "limit_without_end"),
    # change_trip
    "change, no reference": (nothing, call("change_trip", trip="mine", reason="x",
                                           wishes="Quiet."), "not_a_trip_reference"),
    "change, no change": (annas_trip, change(), "no_change"),
    "change, another's trip": (davids_trip, change(wishes="Quiet."), "no_such_trip"),
    "change, timed out": (timed_out, change(wishes="Quiet."), "read_timed_out"),
    "change, unread": (unread, change(wishes="Quiet."), "read_failed"),
    "change, contract": (annas_trip, change(set_rooms=[{"item": 2, "rooms": 0}]),
                         "contract_error"),
    "change, party_named": (annas_trip, change(remove_parties=["Zoe"]), "no_such_party"),
    "change, present: no item": (annas_trip, change(remove_items=[9]), "no_such_item"),
    "change, present: absent": (annas_trip, change(remove_items=[2],
                                                   move_items=[{"item": 2, "days": 1}]),
                                "item_absent"),
    "change, a party on the trip": (annas_trip, change(add_parties=[party("David", items=[2])]),
                                    "name_taken"),
    "change, a party joining twice": (annas_trip, change(add_parties=[party("Lea",
                                                                            items=[2, 2])]),
                                      "item_named_twice"),
    "change, once": (annas_trip, change(move_items=[{"item": 2, "days": 1},
                                                    {"item": 2, "days": 2}]),
                     "item_named_twice"),
    "change, a move of no day": (annas_trip, change(move_items=[{"item": 2, "days": 0}]),
                                 "move_of_no_days"),
    "change, a window below a day": (annas_trip, change(widen_dates=[{"item": 1, "days": 0}]),
                                     "window_below_one_day"),
    "change, rooms on flights": (annas_trip, change(set_rooms=[{"item": 1, "rooms": 1}]),
                                 "rooms_on_flights"),
    "change, a budget on no item": (annas_trip, change(set_item_budgets=[{"items": [],
                                                                          **AT_MOST}]),
                                    "no_items_named"),
    "change, met": (annas_trip, change(set_budgets=[{"target": "stays", **USD}]),
                    "limit_without_end"),
    "change, writer_of": (annas_trip, change(wishes="Quiet.", written_by="Zoe"),
                          "writer_not_a_party"),
    # take_suggestion
    "suggestion, no reference": (nothing, call("take_suggestion", trip_reference="mine",
                                               suggestion=1), "not_a_trip_reference"),
    "suggestion, another's trip": (davids_trip, call("take_suggestion", trip_reference=REFERENCE,
                                                     suggestion=1), "no_such_trip"),
    "suggestion, timed out": (timed_out, call("take_suggestion", trip_reference=REFERENCE,
                                              suggestion=1), "read_timed_out"),
    "suggestion, unread": (unread, call("take_suggestion", trip_reference=REFERENCE,
                                        suggestion=1), "read_failed"),
    "suggestion, none held": (annas_trip, call("take_suggestion", trip_reference=REFERENCE,
                                               suggestion=1), "no_suggestion"),
}  # fmt: skip


@pytest.mark.parametrize("path", PATHS)
async def test_every_refusing_path_answers_with_exactly_one_cause_beside_its_sentence(
    talking, trips, monkeypatch, path
):
    setup, made, cause = PATHS[path]
    setup(trips, monkeypatch)

    answer = await answer_of_one_call(talking, made)

    assert answer["cause"] == cause
    assert isinstance(answer["error"], str) and answer["error"]
    assert [key for key in answer if key == "cause"] == ["cause"]
    assert set(answer) <= {"cause", "error", "left"}


async def test_a_suggestion_of_no_such_number_answers_its_own_cause(talking, trips):
    """The one path needing a suggestion held: a number above those listed."""
    from facts import moved, suggestion

    later = suggestion("Stay 3 a day later", "Item 3 a day later.", moved(1, 3))
    trips.add(ANNA, TRIP_ID, trip_read(proposals=[proposal(1, [], suggestions=[later])]))

    answer = await answer_of_one_call(
        talking, call("take_suggestion", trip_reference=REFERENCE, suggestion=2)
    )

    assert answer["cause"] == "no_such_suggestion"


@pytest.mark.parametrize(
    "made,named",
    [
        (call("propose_selection", proposal_reference=PROPOSAL, rank=1), {"proposal"}),
        (call("reject_proposal", proposal_reference=PROPOSAL, reason="No."), {"proposal"}),
        (call("take_suggestion", trip_reference=REFERENCE, suggestion=1), {"trip", "suggestion"}),
    ],
    ids=["propose", "reject", "suggestion"],
)
async def test_a_list_told_after_the_message_answers_its_own_cause_and_fields(
    talking, trips, monkeypatch, made, named
):
    """The one path needing a record stored after the message: proposal 2 of the trip, its
    latest, told while the turn runs. Beside the cause and its sentence, what the call named and
    what was told after the message, as fields."""
    from test_which_proposal import a_trip, proposal_told, told_meanwhile

    trips.add(ANNA, TRIP_ID, a_trip())

    answer = await told_meanwhile(talking, monkeypatch, made, proposal_told(TRIP_ID, 2))

    assert answer["cause"] == "told_after_messages"
    assert isinstance(answer["error"], str) and answer["error"]
    assert set(answer) == {"cause", "error", "told_after"} | named


def test_every_cause_of_a_tool_is_answered_by_a_refusing_path():
    """The table reaches every value of the enumeration but the framework's, so no value stands
    unused and no path is left out of the table unnoticed."""
    reached = {cause for _, _, cause in PATHS.values()}
    reached |= {"no_such_suggestion", "told_after_messages"}

    assert reached == causes.TOOL_CAUSES


def test_the_enumeration_is_the_tools_causes_and_the_frameworks_marks_apart():
    assert causes.CAUSES == causes.TOOL_CAUSES | causes.SENT_BACK
    assert not causes.TOOL_CAUSES & causes.SENT_BACK


def test_a_value_outside_the_enumeration_raises():
    with pytest.raises(ValueError):
        causes.refusal("no_such_thing", "A sentence.")
    with pytest.raises(ValueError):
        requirements.Refused("no_such_thing", "A sentence.")


@pytest.mark.parametrize("mark", sorted(causes.SENT_BACK))
def test_a_tool_never_answers_with_a_mark_of_the_framework(mark):
    """A mark is set by the adapter alone, from the framework's typed part: a tool refusing a
    call with one would be counted as a call sent back by the framework."""
    with pytest.raises(ValueError):
        causes.refusal(mark, "A sentence.")
    with pytest.raises(ValueError):
        requirements.Refused(mark, "A sentence.")


# --- the cause is set by the path, never read from a text


def calls_named(names: set[str]) -> list[tuple[str, ast.Call]]:
    """Every call of the package to one of the functions named, with its module."""
    found = []
    for path in sorted(PACKAGE.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
                if name in names:
                    found.append((path.name, node))
    return found


def test_every_cause_written_in_the_package_is_a_value_written_at_its_path():
    """A refusal and a `Refused` take their cause as a value written where the path refuses,
    or, for a `Refused` caught, as its own cause: never one computed from a text. A call sent
    back is replayed from the mark stored in its field, and by no refusal."""
    made = calls_named({"refusal", "Refused"})
    assert len(made) > 25
    for module, node in made:
        cause = node.args[0]
        if isinstance(cause, ast.Constant):
            assert cause.value in causes.TOOL_CAUSES, (module, cause.value)
        else:
            assert isinstance(cause, ast.Attribute) and cause.attr == "cause", (
                module,
                ast.unparse(node),
            )


def test_no_answer_of_the_package_holds_an_error_outside_a_refusal():
    """A dict written with the key `error` is a refusal's alone, so no refusing path answers
    with a sentence and no cause."""
    for path in sorted(PACKAGE.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Dict):
                keys = [k.value for k in node.keys if isinstance(k, ast.Constant)]
                if "error" in keys:
                    assert path.name == "causes.py", (path.name, ast.unparse(node))


async def test_a_sentence_reworded_leaves_its_cause(talking, trips, monkeypatch):
    """The sentences of a refusal of the tool's own and of one of `requirements.py` reworded:
    each cause stays as the path sets it."""
    annas_trip(trips, monkeypatch)
    monkeypatch.setattr(agent, "NO_CHANGE", "Reworded.")
    monkeypatch.setattr(requirements, "no_item", lambda number: "Reworded too.")

    answer = await answer_of_one_call(talking, change())
    assert answer == {"cause": "no_change", "error": "Reworded."}

    answer = await answer_of_one_call(talking, change(remove_items=[9]), id="chat-2")
    assert answer == {"cause": "no_such_item", "error": "Reworded too."}


# --- a call sent back by the framework


async def test_a_call_sent_back_by_the_framework_is_stored_with_its_mark_and_no_text(talking):
    """A call refused by its tool's schema and a call of an unknown name, in a real turn: each
    is stored with its mark, read from the framework's typed part, and no answer; the
    framework's text, read by the model in the turn, is stored nowhere."""
    scripted.script(
        scripted.answers(
            call("lookup_agency_faq", topic="umbrellas"),
            call("no_such_tool", x=1),
            last_contains=[SAID],
        ),
        scripted.says("Done."),
    )
    await talking.say(ANNA, SAID, "chat-1")
    await talking.settled()
    assert talking.broker.failed == [] and talking.broker.poisoned == []
    told = [m for m in scripted.requests()[-1]["messages"] if m.get("role") == "tool"]

    (run,) = [row for row in talking.messages(ANNA) if row["kind"] == "run"]
    (step,) = run["steps"]
    assert [(made["name"], made.get("sent_back")) for made in step["calls"]] == [
        ("lookup_agency_faq", "schema_refused"),
        ("no_such_tool", "unknown_tool"),
    ]
    assert all(made.get("answer") is None for made in step["calls"])
    stored = json.dumps(talking.messages(ANNA))
    for each in told:  # the framework's text, as the model read it in the turn
        assert "umbrellas" in each["content"] or "no_such_tool" in each["content"]
    assert stored.count("umbrellas") == 1  # in the call's arguments, as made
    assert "Unknown tool" not in stored and "Available tools" not in stored


async def test_a_call_sent_back_is_replayed_with_its_cause_beside_codes_sentence(talking):
    """The next turn reads the call sent back with its mark as a refusal's cause, beside a
    sentence of code's own."""
    scripted.script(
        scripted.answers(call("lookup_agency_faq", topic="umbrellas"), last_contains=[SAID]),
        scripted.says("Done."),
    )
    await talking.say(ANNA, SAID, "chat-1")
    await talking.settled()
    scripted.script(scripted.says("Again.", last_contains=["And now?"]))
    await talking.say(ANNA, "And now?", "chat-2")
    await talking.settled()

    (replayed,) = [m for m in scripted.requests()[-1]["messages"] if m.get("role") == "tool"]
    answer = json.loads(replayed["content"])
    assert answer == {"cause": "schema_refused", "error": history.SENT_BACK["schema_refused"]}
