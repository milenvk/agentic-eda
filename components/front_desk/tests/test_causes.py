"""Why a call passed nothing on (design 06, Why a call passed nothing on): one enumeration of
causes, an allowlist.

- every refusing path of every tool answers with exactly one cause of the enumeration, beside
  the text of a sentence of `sentences.py`, and every cause of a tool is answered by a path; a
  list told after the messages answered adds what the call named and what was told after, as
  fields;
- the cause is set by the code path refusing, never read from a text: every cause written in
  the package is a value written there, and a sentence reworded leaves its cause;
- no answer of the package holds an `error` outside a refusal;
- a value outside the enumeration raises, and a tool never answers with a mark of the
  framework's: the tools' causes and the framework's marks are apart.
"""

import ast
import json
import pathlib
import re
import string
from datetime import date

import pytest
import scripted
from conftest import ANNA, DAVID
from facts import TRIP_ID, d, items, kinds, option, the_picks
from front_desk import causes, history, requirements, sentences
from front_desk import trips as shown
from scripted import call
from trips_read import REFERENCE, budget, limit, proposal, trip_read

PACKAGE = pathlib.Path(causes.__file__).parent
SAID = "Please see to my trips."
PROPOSAL = f"{REFERENCE}-1"


async def answer_of_one_call(talking, made: dict | list, id: str = "chat-1") -> dict:
    """One message of Anna's: the scripted model makes the call, or the calls of each response
    given in turn, then answers with text. The last call's answer, as the model read it."""
    responses = [[made]] if isinstance(made, dict) else made
    rules = [scripted.answers(*responses[0], last_contains=[SAID])]
    rules += [scripted.answers(*calls) for calls in responses[1:]]
    scripted.script(*rules, scripted.says("Done."))
    await talking.say(ANNA, SAID, id)
    await talking.settled()
    assert talking.broker.failed == [] and talking.broker.unprocessable == []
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


def budgeted(*in_force):
    """Anna's trip of `facts` holding the budgets given."""

    def setup(trips, monkeypatch) -> None:
        trips.add(ANNA, TRIP_ID, trip_read(budgets=list(in_force)))

    return setup


def changed_since_read(trips, monkeypatch) -> None:
    """Anna's trip, read at revision 1 and at revision 2 at the next read."""
    reads = iter([trip_read(revision=1), trip_read(revision=2)])

    async def get_trip(customer_id, trip_id, include_plans=False):
        return next(reads)

    monkeypatch.setattr(trips, "get_trip", get_trip)


def party(name: str, **more) -> dict:
    return {"name": name, "adults": 1, "children": [], **more}


def stay(*parties: str | int, check_in: date | None = None, **more) -> dict:
    """A stay: its parties by name on a new trip, by number in a change, checking in on the
    day given, 10 March by default, in one room unless given."""
    return {
        "parties": list(parties),
        "city": "LIS",
        "check_in": (check_in or d(10)).isoformat(),
        "check_out": d(14).isoformat(),
        "rooms": 1,
        **more,
    }


def journey(days_before: int = 0) -> dict:
    """Anna's journey from New York to Lisbon on 10 March."""
    return {
        "origin": "NYC",
        "destination": "LIS",
        "departure_date": d(10).isoformat(),
        "days_before": days_before,
        "parties": ["Anna"],
    }


def opened(**arguments) -> dict:
    """A call of `request_trip` by Anna, stating no budget unless given."""
    return call("request_trip", **{"parties": [party("Anna")], "budgets": [], **arguments})


def change(*operations: dict, trip: str = REFERENCE, written_by: str | None = None) -> dict:
    return call(
        "change_trip",
        trip_reference=trip,
        reason="As asked.",
        operations=list(operations),
        written_by=written_by,
    )


def add(kind: str, value) -> dict:
    return {"add": {kind: value}}


def remove(kind: str, value) -> dict:
    return {"remove": {kind: value}}


def stay_2_with(rooms: int) -> dict:
    """Stay 2 replaced, as a read of the trip shows it, with the rooms given."""
    (shown_stay,) = [each for each in shown.shown_trip(trip_read())["stays"] if each["stay"] == 2]
    whole = {key: value for key, value in shown_stay.items() if key != "stay"}
    return {"replace": {"stay": {"number": 2, "with": {**whole, "rooms": rooms}}}}


def flights_1_split() -> list[list[dict]]:
    """A read of the trip, then flights 1 split by the call: its way out replaced alone, and its
    way back added as an item of its own."""
    (shown_flights,) = shown.shown_trip(trip_read())["flights"]
    out, back = shown_flights["journeys"]
    kept = {"parties": shown_flights["parties"], "journeys": [out]}
    return [
        [call("get_trip", trip_reference=REFERENCE)],
        [change({"replace": {"flights": {"number": 1, "one_booking": False, "with": kept}}},
                add("flights", {"parties": shown_flights["parties"], "journeys": [back],
                                "one_booking": False}))],
    ]  # fmt: skip


def flights_1_again() -> dict:
    """The journeys of flights 1 added again, for its own parties, by a change leaving flights 1
    in force."""
    (shown_flights,) = shown.shown_trip(trip_read())["flights"]
    again = {"parties": shown_flights["parties"], "journeys": shown_flights["journeys"],
             "one_booking": False}  # fmt: skip
    return change(add("flights", again))


def six_journeys(**more) -> list[dict]:
    """Six journeys of Anna's, from 1 April, a day apart, by city codes."""
    codes = ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF", "GGG"]
    return [{"origin": codes[n], "destination": codes[n + 1],
             "departure_date": date(2027, 4, 1 + n).isoformat(), **more}
            for n in range(6)]  # fmt: skip

USD = {"currency": "USD"}
AT_MOST = {"currency": "USD", "at_most": {"amount": "900", "firm": False}}
BEFORE = date(2027, 1, 20)  # a day before the turn's

# Every refusing path of every tool: what the path reads, the call, or the calls of each
# response in turn, and its one cause.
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
    "request_trip, two of one name": (nothing, opened(
        parties=[party("Anna"), party(" anna ")], stays=[stay("Anna")]), "name_taken"),
    "request_trip, infants below zero": (nothing, opened(
        parties=[party("Anna", infants_held=-1)], stays=[stay("Anna")]), "count_below_zero"),
    "request_trip, a party twice": (nothing, opened(stays=[stay("Anna", "anna")]),
                                             "party_named_twice"),
    "request_trip, days below zero": (nothing, opened(journeys=[journey(-1)]),
                                                  "count_below_zero"),
    "request_trip, no party of the name": (nothing, opened(stays=[stay("Anna", "Zoe")]), "no_such_party"),
    "request_trip, a group of no journey": (nothing, opened(
        journeys=[journey()], bought_together=[{"journeys": [2], "one_booking": False}]),
                                            "journeys_grouped_wrong"),
    "request_trip, one booking past the limit": (nothing, opened(
        journeys=six_journeys(parties=["Anna"]),
        bought_together=[{"journeys": [1, 2, 3, 4, 5, 6], "one_booking": True}]),
                                                 "journeys_grouped_wrong"),
    "request_trip, one end of a target twice": (nothing, opened(
        stays=[stay("Anna")], budgets=[{"target": "stays", **AT_MOST}] * 2), "budget_in_force"),
    "request_trip, a window at a tied end": (nothing, opened(
        journeys=[journey()], stays=[stay("Anna", check_in_days_before=1)]),
                                             "stay_window_at_tied_end"),
    "request_trip, a writer of no party": (nothing, opened(stays=[stay("Anna")], written_by="Zoe"),
                                "writer_not_a_party"),
    "request_trip, a limit with no end": (nothing, opened(stays=[stay("Anna")],
                                          budgets=[{"target": "everything", **USD}]),
                          "limit_without_end"),
    "request_trip, a date before today": (nothing, opened(stays=[stay("Anna", check_in=BEFORE)]),
                                          "date_before_today"),
    "request_trip, a party on no item": (nothing, opened(parties=[party("Anna"), party("David")],
                                                         stays=[stay("Anna")]), "party_on_no_item"),
    "request_trip, a budget covering nothing": (nothing, opened(
        stays=[stay("Anna")], budgets=[{"target": "flights", **AT_MOST}]), "budget_covers_nothing"),
    "request_trip, a piece not known": (nothing, opened(stays=[stay("Anna")], budgets=None),
                                        "piece_unknown"),
    # change_trip
    "change, no reference": (nothing, change(add("wish", "Quiet."), trip="mine"),
                             "not_a_trip_reference"),
    "change, no verb": (annas_trip, change({}), "operation_not_one"),
    "change, a later call naming more": (annas_trip, [[change(remove("stay", 3))],
                                                   [change(remove("stay", 3), remove("stay", 2))]],
                                      "change_widened"),
    "change, no read": (annas_trip, change(stay_2_with(rooms=2)), "trip_not_read"),
    "change, another's trip": (davids_trip, change(add("wish", "Quiet.")), "no_such_trip"),
    "change, timed out": (timed_out, change(add("wish", "Quiet.")), "read_timed_out"),
    "change, unread": (unread, change(add("wish", "Quiet.")), "read_failed"),
    "change, changed since read": (changed_since_read, [
        [call("get_trip", trip_reference=REFERENCE)], [change(stay_2_with(rooms=2))]],
                                   "trip_changed_since_read"),
    "change, a part twice": (annas_trip, change(remove("stay", 2), remove("stay", 2)),
                             "part_named_twice"),
    "change, no party": (annas_trip, change(remove("party", 9)), "no_such_party"),
    "change, another kind": (annas_trip, change(remove("flights", 2)), "not_that_kind"),
    "change, no item": (annas_trip, change(remove("stay", 9)), "no_such_item"),
    "change, a budget on no item": (annas_trip, change(add("items_budget", {"items": [],
                                                                            **AT_MOST})),
                                    "no_items_named"),
    "change, a budget held": (budgeted(budget(kinds("stay"), at_most=limit(900))),
                              change(add("budget", {"target": "stays", **AT_MOST})),
                              "budget_in_force"),
    "change, no budget": (annas_trip, change(remove("budget", "flights")), "no_such_budget"),
    "change, no wish": (annas_trip, change(remove("wish", "w9")), "no_such_wish"),
    "change, infants below zero": (annas_trip, change(add("party", party("Lea", infants_held=-1))),
                                   "count_below_zero"),
    "change, a party on the trip": (annas_trip, change(add("party", party("david")),
                                                       add("stay", stay(parties_added=["david"]))),
                                    "name_taken"),
    "change, a date before today": (annas_trip, change(add("stay", stay(1, check_in=BEFORE))),
                                    "date_before_today"),
    "change, a party twice": (annas_trip, change(add("stay", stay(1, 1))), "party_named_twice"),
    "change, a limit with no end": (annas_trip, change(add("budget", {"target": "stays", **USD})),
                    "limit_without_end"),
    "change, a piece not known": (annas_trip, change(add("budget", {
        "target": "stays", **AT_MOST, "currency": None})), "piece_unknown"),
    "change, a party removed on an item": (annas_trip, change(remove("party", 2)),
                                           "item_names_removed_party"),
    "change, a party on no item": (annas_trip, change(add("party", party("Lea"))),
                                   "party_on_no_item"),
    "change, a budget naming an item gone": (budgeted(budget(items(2, 3), at_most=limit(900))),
                                             change(remove("stay", 2)),
                                             "budget_names_absent_item"),
    "change, a budget covering nothing": (budgeted(budget(kinds("flights"), at_most=limit(900))),
                                          change(remove("flights", 1)), "budget_covers_nothing"),
    "change, contract": (annas_trip, change(add("stay", stay(1, rooms=0))), "contract_error"),
    "change, a split under a budget": (budgeted(budget(items(1), at_most=limit(900))),
                                       flights_1_split(), "journeys_grouped_wrong"),
    "change, one booking past the limit": (annas_trip, change(add("flights", {
        "parties": [1], "journeys": six_journeys(days_before=0, days_after=0),
        "one_booking": True})), "journeys_grouped_wrong"),
    "change, a journey stated twice": (annas_trip, flights_1_again(), "journeys_grouped_wrong"),
    "change, a window at a tied end": (annas_trip, change(add("stay", stay(
        1, check_in_days_before=1))), "stay_window_at_tied_end"),
    "change, no change": (annas_trip, change(), "no_change"),
    "change, a writer of no party": (annas_trip, change(add("wish", "Quiet."), written_by="Zoe"),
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


def filled_text(sentence: sentences.Sentence) -> re.Pattern:
    """The text of a sentence filled, each slot standing for any value."""
    held = string.Formatter().parse(sentence.text)
    pattern = "".join(re.escape(literal) + ("" if field is None else ".+?")
                      for literal, field, _, _ in held)  # fmt: skip
    return re.compile(pattern + r"\Z", re.DOTALL)


FILLED_TEXTS = [filled_text(each) for each in sentences.ALL.values()]


@pytest.mark.parametrize("path", PATHS)
async def test_every_refusing_path_answers_with_exactly_one_cause_beside_its_sentence(
    talking, trips, monkeypatch, path
):
    setup, made, cause = PATHS[path]
    setup(trips, monkeypatch)

    answer = await answer_of_one_call(talking, made)

    assert answer["cause"] == cause
    assert isinstance(answer["error"], str) and answer["error"]
    assert any(text.match(answer["error"]) for text in FILLED_TEXTS), answer["error"]
    assert [key for key in answer if key == "cause"] == ["cause"]
    assert set(answer) <= {"cause", "error", "left", "still_staged"}
    # A later call of a change refused names the change still staged; no other refusal does.
    assert ("still_staged" in answer) is (path == "change, a later call naming more")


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


def test_the_causes_of_a_change_by_operations_stand_among_the_tools_causes():
    """The count holds every earlier cause of a change absent, as the table of paths reaching
    every cause does."""
    added = {"trip_not_read", "trip_changed_since_read", "operation_not_one", "part_named_twice",
             "not_that_kind", "no_such_budget", "budget_in_force", "no_such_wish",
             "item_names_removed_party", "party_on_no_item", "budget_names_absent_item",
             "budget_covers_nothing", "change_widened", "date_before_today"}  # fmt: skip

    assert added <= causes.TOOL_CAUSES
    assert len(causes.TOOL_CAUSES) == 39


FILLED = sentences.ALL["no_change"].of()


def test_a_value_outside_the_enumeration_raises():
    with pytest.raises(ValueError):
        causes.refusal("no_such_thing", FILLED)
    with pytest.raises(ValueError):
        requirements.Refused("no_such_thing", FILLED)


@pytest.mark.parametrize("mark", sorted(causes.SENT_BACK))
def test_a_tool_never_answers_with_a_mark_of_the_framework(mark):
    """A mark is set by the adapter alone, from the framework's typed part: a tool refusing a
    call with one would be counted as a call sent back by the framework."""
    with pytest.raises(ValueError):
        causes.refusal(mark, FILLED)
    with pytest.raises(ValueError):
        requirements.Refused(mark, FILLED)


# --- the cause is set by the path, never read from a text


def calls_named(names: set[str]) -> list[tuple[str, str | None, ast.Call]]:
    """Every call of the package to one of the functions named, with its module and the
    function holding it."""
    found = []
    for path in sorted(PACKAGE.glob("*.py")):
        tree = ast.parse(path.read_text())
        holder = {
            id(inner): outer.name
            for outer in ast.walk(tree)
            if isinstance(outer, ast.FunctionDef | ast.AsyncFunctionDef)
            for inner in ast.walk(outer)
        }
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
                if name in names:
                    found.append((path.name, holder.get(id(node)), node))
    return found


def test_every_cause_written_in_the_package_is_a_value_written_at_its_path():
    """A refusal, a `Refused` and the `refused` building one take their cause as a value
    written where the path refuses, or, for a `Refused` caught, as its own cause: never one
    computed from a text. `refused` passes on the cause given to it, and nothing else does. A
    call sent back is replayed from the mark stored in its field, and by no refusal."""
    made = calls_named({"refusal", "Refused", "refused"})
    assert len([node for _, _, node in made if ast.unparse(node.func) == "refused"]) > 30
    for module, function, node in made:
        cause = node.args[0]
        if isinstance(cause, ast.Constant):
            assert cause.value in causes.TOOL_CAUSES, (module, cause.value)
        elif isinstance(cause, ast.Name):
            assert (module, function, cause.id) == ("causes.py", "refused", "cause")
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
    """The sentences of a refusal of the tool's own and of one of `operations.py` reworded:
    each cause stays as the path sets it."""
    annas_trip(trips, monkeypatch)
    for name in ("trip_not_read", "no_such_item"):
        monkeypatch.delitem(sentences.ALL, name)
    sentences.Sentence("trip_not_read", ("reference",), "Reworded: {reference}.")
    sentences.Sentence("no_such_item", ("kind", "number", "items"), "{kind} {number}, {items}?")

    answer = await answer_of_one_call(talking, change(stay_2_with(rooms=2)))
    assert answer == {"cause": "trip_not_read", "error": f"Reworded: {REFERENCE}."}

    answer = await answer_of_one_call(talking, change(remove("stay", 9)), id="chat-2")
    assert answer["cause"] == "no_such_item" and answer["error"].startswith("stay 9, ")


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
    assert talking.broker.failed == [] and talking.broker.unprocessable == []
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
