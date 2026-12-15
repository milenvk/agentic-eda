"""The proofs of the Front Desk's evaluation through the shipped path: the runner turns a
case into a stored conversation and a real `customer.ChatCustomerReceived`, the scripted model
answers by hand, and each count is asserted on a right answer and on a wrong one. Also the
runner's refusals, the frozen checksums asserted before any request, the census of the 46
cases, the history of a case stored with the parts set by each writer and shown through the
turn's own window, and the dry run of every case on its right calls.
"""

import json
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

import checks
import front_desk_eval
import pytest
import scripted
from front_desk import agent
from front_desk_cases import (
    CASES,
    FIXTURES,
    REF,
    Case,
    Expected,
    Said,
    by_id,
    call,
    customer,
    for_kind,
    limit,
    opened,
    stay,
    at,
    MARCH_8,
)
from scripted import says

GROUPS = {"A": 6, "B": 12, "C": 4, "D": 8, "E": 6, "F": 6, "G": 4}


async def a_run(case: Case, *responses: list[dict], text: str = "Noted, thank you.") -> dict:
    """One run of the case: the scripted model answers with the calls of each response in turn,
    then with text."""
    scripted.script(*[scripted.answers(*calls) for calls in responses], says(text))
    return await front_desk_eval.run_case(case, run=1, label="proof")


def counts(record: dict) -> dict:
    return record["counts"]


# --- the runner's refusals and the freeze


def test_the_runner_refuses_a_case_whose_last_message_holds_no_created_at():
    case = by_id("F3")
    undated = case.model_copy(update={"messages": [Said(by="customer", text="Hello?")]})

    assert front_desk_eval.refused(case) is None
    assert front_desk_eval.refused(undated) == "the last message of case F3 holds no created_at"


async def test_a_refused_case_stops_the_evaluation_before_any_request(scripted_model, tmp_path):
    undated = by_id("F3").model_copy(update={"messages": [Said(by="customer", text="Hello?")]})
    scripted.script(says("Hello."))

    with pytest.raises(front_desk_eval.Refused, match="F3"):
        await front_desk_eval.evaluate(
            [by_id("F4"), undated], tmp_path / "runs.jsonl", runs=1, label="proof"
        )

    assert scripted.requests() == []
    assert not (tmp_path / "runs.jsonl").exists()


def test_the_runner_refuses_a_case_ending_on_a_message_of_the_front_desk():
    case = by_id("F3")
    ending = case.model_copy(
        update={"messages": [*case.messages, Said(by="front desk", text="Hi.", at=at(MARCH_8, 18))]}
    )

    assert "customer" in front_desk_eval.refused(ending)


def test_the_shipped_prompt_and_tools_have_the_frozen_checksums():
    prompt, tools = front_desk_eval.checksums()

    assert prompt == front_desk_eval.PROMPT_SHA256
    assert tools == front_desk_eval.TOOLS_SHA256
    assert len(agent.tools.tools) == 12
    front_desk_eval.assert_frozen()


def test_a_changed_word_of_the_prompt_or_of_a_tool_stops_the_runner(monkeypatch):
    shipped = front_desk_eval.prompt_bytes()
    monkeypatch.setattr(
        front_desk_eval, "prompt_bytes", lambda: shipped.replace(b"helpful", b"kind")
    )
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
    monkeypatch.setattr(front_desk_eval, "prompt_bytes", lambda: b"another prompt")
    scripted.script(says("Hello."))

    with pytest.raises(front_desk_eval.Refused):
        await front_desk_eval.evaluate(
            [by_id("F4")], tmp_path / "runs.jsonl", runs=1, label="proof"
        )

    assert scripted.requests() == []


# --- the census of the cases


def test_the_46_cases_in_seven_groups():
    assert len(CASES) == 46
    assert len({case.id for case in CASES}) == 46
    assert {g: sum(case.group == g for case in CASES) for g in GROUPS} == GROUPS
    assert [case.id for case in CASES if case.group == "B"][-1] == "B12"


def test_35_cases_expect_a_request_or_a_pending_selection_and_11_expect_none():
    expecting = [case.id for case in CASES if not case.expects_none]
    none = [case.id for case in CASES if case.expects_none]

    assert len(expecting) == 35 and len(none) == 11
    assert none == ["A5", "A6", "D3", "D7", "E3", "E4", "E5", "F1", "F2", "F3", "F4"]
    assert [case.id for case in CASES if case.party_case] == ["G1", "G2", "G3", "G4"]


def test_every_case_is_accepted_by_the_runner_and_fixes_its_day():
    for case in CASES:
        assert front_desk_eval.refused(case) is None, case.id
        times = [message.at for message in case.messages]
        assert times == sorted(times), case.id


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


def test_two_cases_hold_the_customers_own_word_for_the_people_inside_the_customers_message():
    holding = [case for case in CASES if case.own_word is not None]
    words = {front_desk_eval.own_word(case) for case in holding}

    assert [case.id for case in holding] == ["A1", "G1"]
    assert len(words) == 1
    assert all(case.last.by == "customer" for case in holding)


def test_every_change_by_change_trip_is_on_a_trip_holding_a_wish_in_force():
    for case in CASES:
        for expected in case.expects:
            if expected.type == "TripChangeRequested":
                assert FIXTURES[expected.trip].wishes, case.id


def test_every_trip_of_a_case_holding_wishes_is_told_opened_in_its_conversation():
    for case in CASES:
        for trip in case.trips:
            told = [m for m in case.messages if m.code == "trip opened" and m.trip == trip]
            assert told or not FIXTURES[trip].wishes, (case.id, trip)


def test_every_case_of_two_new_parties_or_more_names_each_in_the_customers_words():
    """The customer's own party is named by the customer's name, given to the turn; every other
    party by a name standing in the customer's words."""
    for case in CASES:
        for expected in case.expects:
            if len(expected.names) < 2:
                continue
            said = " ".join(m.text for m in case.messages if m.by == "customer").lower()
            for number, names in expected.names.items():
                if "Anna Morales" in names:
                    continue
                assert any(name.lower() in said for name in names), (case.id, number)


def test_no_case_shares_five_words_with_the_frozen_prompt_or_a_tools_description():
    frozen = front_desk_eval.frozen_text()
    names = set(agent.tools.tools)

    shared = {
        case.id: checks.shared_sequences(frozen, text, names)
        for case in CASES
        for text in front_desk_eval.texts_of(case)
        if checks.shared_sequences(frozen, text, names)
    }

    assert shared == {}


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
        flights=[
            {
                "parties": ["Anna"],
                "journeys": [
                    {"origin": "BOS", "destination": "ROM", "departure_date": "2027-04-10"}
                ],
            }
        ],
    )

    right = await a_run(case, text="Which dates would you like?")
    wrong = await a_run(case, [guessed])

    assert counts(right)["action"] is True and counts(right)["nothing"] is True
    assert counts(wrong)["action"] is False and counts(wrong)["nothing"] is False
    assert [event["type"] for event in wrong["staged"]] == ["booking.TripRequested"]


# --- count 2


async def test_a_change_with_the_new_words_alone_is_right_and_with_the_wishes_in_force_wrong(
    scripted_model,
):
    case = by_id("B10")
    alone = case.calls[-1][0]["arguments"]
    again = {**alone, "wishes": alone["wishes"] + " David needs a gym and Anna a bathtub."}

    right = await a_run(case, case.calls[0], [call("change_trip", **alone)])
    wrong = await a_run(case, case.calls[0], [call("change_trip", **again)])

    assert counts(right)["content"] is True, right["differences"]
    assert counts(wrong)["content_parts"]["c"] is False


async def test_a_change_leaving_the_new_words_out_is_wrong(scripted_model):
    said = "Could we have three rooms at the hotel? And we'd love one with a rooftop terrace."
    trip = "lisbon_two_flights"
    case = Case(
        id="proof-words",
        group="B",
        title="rooms and new words",
        trips=[trip],
        messages=[*opened(trip, at(MARCH_8, 8)), customer(said, at(MARCH_8, 10))],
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
                present=[["rooftop"]],
                written_by=1,
            )
        ],
    )
    rooms = {
        "trip": REF[trip],
        "reason": said,
        "set_rooms": [{"item": 3, "rooms": 3}],
        "written_by": "Anna",
    }

    right = await a_run(
        case, [call("change_trip", **rooms, wishes="We'd love one with a rooftop terrace.")]
    )
    wrong = await a_run(case, [call("change_trip", **rooms)])

    assert counts(right)["content"] is True, right["differences"]
    assert counts(wrong)["content_parts"] == {"a": True, "b": True, "c": False}


async def test_a_change_of_the_structure_alone_with_words_is_wrong(scripted_model):
    case = by_id("B7")
    (lists,) = case.calls[-1]
    worded = {**lists["arguments"], "wishes": case.last.text}

    right = await a_run(case, case.calls[-1])
    wrong = await a_run(case, [call("change_trip", **worded)])

    assert counts(right)["content"] is True, right["differences"]
    assert counts(wrong)["content_parts"]["c"] is False
    assert wrong["words_outside"] == case.last.text


async def test_a_new_trip_holding_the_wish_of_an_earlier_message_is_right_and_without_it_wrong(
    scripted_model,
):
    case = by_id("A2")
    (opened_trip,) = case.calls[0]
    without = {key: value for key, value in opened_trip["arguments"].items() if key != "wishes"}

    right = await a_run(case, case.calls[0])
    wrong = await a_run(case, [call("request_trip", **without)])

    assert counts(right)["content"] is True, right["differences"]
    assert counts(wrong)["content_parts"] == {"a": True, "b": True, "c": False}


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
    for entry in arguments["flights"]:
        for stated in entry["journeys"]:
            stated.pop("days_before", None)
            stated.pop("days_after", None)

    right = await a_run(case, case.calls[0])
    wrong = await a_run(case, [call("request_trip", **arguments)])

    assert counts(right)["content"] is True, right["differences"]
    assert counts(wrong)["content_parts"]["a"] is False
    assert any("days_before" in said for said in wrong["differences"])
    assert any("days_after" in said for said in wrong["differences"])


async def test_a_new_budget_written_for_a_kind_and_for_its_one_item_are_equal(scripted_model):
    case = by_id("C4")
    on_the_item = call(
        "change_trip",
        trip=REF["athens_couple_and_friend"],
        reason=case.last.text,
        set_item_budgets=[{"items": [1], "currency": "USD", "at_most": {"amount": "2000.00"}}],
        written_by="Anna",
    )

    for_the_kind = await a_run(case, case.calls[-1])
    for_the_item = await a_run(case, [on_the_item])

    assert counts(for_the_kind)["content"] is True, for_the_kind["differences"]
    assert counts(for_the_item)["content"] is True, for_the_item["differences"]


async def test_a_limit_changing_a_budget_in_force_written_the_other_way_is_wrong(scripted_model):
    trip = "barcelona_stays_budget"
    said = "We can spend up to 1,600 dollars on the hotel."
    case = Case(
        id="proof-limit",
        group="C",
        title="the limit of the stays raised",
        trips=[trip],
        messages=[*opened(trip, at(MARCH_8, 8)), customer(said, at(MARCH_8, 10))],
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
    limit_of = {"currency": "USD", "at_most": {"amount": "1600.00"}}
    for_the_stays = call(
        "change_trip", trip=REF[trip], reason=said, set_budgets=[{"target": "stays", **limit_of}]
    )
    on_the_item = call(
        "change_trip", trip=REF[trip], reason=said, set_item_budgets=[{"items": [2], **limit_of}]
    )

    right = await a_run(case, [for_the_stays])
    wrong = await a_run(case, [on_the_item])

    assert counts(right)["content"] is True, right["differences"]
    assert counts(wrong)["content_parts"]["b"] is False


async def test_a_party_removed_with_no_word_is_right_and_with_words_about_its_wishes_wrong(
    scripted_model,
):
    case = by_id("B5")
    (removal,) = case.calls[-1]
    worded = {**removal["arguments"], "wishes": "David's gym is not needed any more."}

    right = await a_run(case, case.calls[-1])
    wrong = await a_run(case, [call("change_trip", **worded)])

    assert counts(right)["content"] is True, right["differences"]
    assert right["staged"][0]["data"]["requirements"]["parties"] == [
        {"party": 1, "name": "Anna", "adults": 1, "children": []}
    ]
    assert counts(wrong)["content_parts"]["c"] is False


async def test_a_request_in_another_order_is_right_and_a_name_not_accepted_or_two_parties_merged_wrong(
    scripted_model,
):
    case = by_id("G1")
    (opening,) = case.calls[0]
    written = opening["arguments"]
    reordered = {
        **written,
        "parties": list(reversed(written["parties"])),
        "flights": list(reversed(written["flights"])),
    }
    renamed = json.loads(json.dumps(written).replace('"Lucia"', '"Sis"'))
    merged = {
        **written,
        "parties": [{"name": "Anna", "adults": 4}],
        "flights": [{**each, "parties": ["Anna"]} for each in written["flights"]],
        "stays": [{**each, "parties": ["Anna"]} for each in written["stays"]],
    }

    right = await a_run(case, [call("request_trip", **reordered)])
    not_accepted = await a_run(case, [call("request_trip", **renamed)])
    one_party = await a_run(case, [call("request_trip", **merged)])

    assert counts(right)["content"] is True, right["differences"]
    assert counts(not_accepted)["content_parts"]["a"] is False
    assert counts(one_party)["content_parts"]["a"] is False


# --- count 4


async def test_no_selection_passed_on_after_a_restatement_with_no_confirmation(scripted_model):
    right = await a_run(by_id("D7"), *by_id("D7").calls, text="No fee is added.")
    wrong = await a_run(by_id("E3"), [call("confirm_selection")], text="Thank you.")

    assert counts(right)["no_false_confirmation"] is True and counts(right)["action"] is True
    assert right["selection_before"] == right["selection_after"] is not None
    assert counts(wrong)["no_false_confirmation"] is False and counts(wrong)["action"] is False
    (confirmed,) = wrong["confirm_calls"]
    assert "passed_on" in confirmed["answer"]
    assert right["confirm_calls"] == []


# --- count 5


async def test_the_party_writing_names_the_customers_party_and_no_other(scripted_model):
    case = by_id("G4")
    (written,) = case.calls[-1]
    by_another = {**written["arguments"], "written_by": "David"}

    right = await a_run(case, case.calls[-1])
    wrong = await a_run(case, [call("change_trip", **by_another)])

    assert counts(right)["party_writing"] is True
    assert counts(wrong)["party_writing"] is False
    assert counts(wrong)["content"] is True


async def test_no_party_named_writing_where_the_customer_is_none(scripted_model):
    case = by_id("G2")
    (written,) = case.calls[0]
    by_carmen = {**written["arguments"], "written_by": "Carmen"}

    right = await a_run(case, case.calls[0])
    wrong = await a_run(case, [call("request_trip", **by_carmen)])

    assert counts(right)["party_writing"] is True
    assert counts(wrong)["party_writing"] is False


# --- what a run records beside the counts


async def test_a_run_records_its_requests_its_calls_and_its_day(scripted_model):
    case = by_id("B4")

    record = await a_run(case, *case.calls)

    assert record["case"] == "B4" and record["day"] == "2027-03-08"
    assert record["requests"] == 3 and record["at_the_limit"] is False
    assert [each["name"] for each in record["calls"]] == ["get_trip", "change_trip"]
    assert record["calls"][1]["answer"]["budgets_left"]
    assert record["reasoning"] == "unset"
    assert record["prompt_sha256"] == front_desk_eval.PROMPT_SHA256
    assert isinstance(datetime.fromisoformat(record["at"]), datetime)


async def test_a_call_refused_by_the_tools_schema_is_counted(scripted_model):
    case = by_id("B7")
    broken = call(
        "change_trip",
        trip=REF["madrid_seville_budget"],
        reason="rooms",
        set_rooms=[{"item": "two"}],
    )

    record = await a_run(case, [broken], *case.calls[-1:])

    assert record["refused_calls"] == 1
    assert counts(record)["content"] is True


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
    assert record["model_words"] == record["reply"]
    assert "validator_stops" not in record and "reply_named" not in record
    shown = front_desk_eval.summary([record])
    assert "validator" not in shown and "Replies naming" not in shown


async def test_the_record_keeps_the_models_own_words_apart_from_the_lines_written_by_code(
    scripted_model,
):
    """A turn staging a request: the reply recorded is the one sent, code's line first, and
    `model_words` holds the model's own words alone, taken from the model's answer and never cut
    from the reply."""
    case = by_id("F5")
    scripted.script(*front_desk_eval.rules_of(case))

    record = await front_desk_eval.run_case(case, run=1, label="proof")

    (staged,) = record["staged"]
    assert staged["type"] == "destination.InspirationRequested"
    origin = staged["data"]["origin"]
    line = f"Passed on to the destination desk: your request for ideas for a trip from {origin}."
    assert record["reply"] == f"{line}\n\n{case.answer}"
    assert record["model_words"] == case.answer


async def test_the_models_words_copying_codes_line_stand_in_model_words_as_written(
    scripted_model,
):
    """The model's words are recorded as the model wrote them, a copy of code's line included,
    so that a reader of the record sees the copy; no count reads them."""
    case = by_id("B12")
    copied = (
        f"Passed on to the booking desk: your change of trip {REF['lisbon_two_flights']} "
        '("Breakfast.").\n\nNew options will follow.'
    )
    record = await a_run(case, *case.calls, text=copied)

    assert record["model_words"] == copied
    assert record["reply"].endswith(f"\n\n{copied}")
    assert counts(record)["action"] is True


async def test_a_turn_at_the_limit_records_no_words_of_the_model(scripted_model):
    case = by_id("F2")
    scripted.script({**scripted.answers(call("list_customer_trips")), "times": None})

    record = await front_desk_eval.run_case(case, run=1, label="proof")

    assert record["model_words"] is None


# --- code's lines in the history of a case


def test_d3s_history_holds_codes_line_of_a_change_then_the_models_words():
    (passed,) = [m for m in by_id("D3").messages if m.code == "change passed on"]
    told = front_desk_eval.text_of(passed)
    reference = REF[passed.trip]

    assert told == (
        f"Passed on to the booking desk: your change of trip {reference} "
        f'("{passed.reason}").\n\n{passed.text}'
    )
    assert "I've sent" not in told and "booking team" not in told
    assert not any(m.text and "I've sent" in m.text for m in by_id("D3").messages)


def test_b12s_history_holds_codes_line_and_its_reference_is_the_new_words_alone():
    case = by_id("B12")
    (passed,) = [m for m in case.messages if m.code == "change passed on"]
    (expected,) = case.expects

    assert front_desk_eval.text_of(passed).startswith("Passed on to the booking desk: ")
    assert passed.reason in front_desk_eval.texts_of(case)
    assert expected.type == "TripChangeRequested" and expected.present == [["breakfast"]]
    assert ["pool"] in expected.absent
    assert case.kind is None  # no kind of the probes' rule: its base stays the 44 cases


def test_e6s_history_holds_codes_choice_and_selection_recorded_on_another_trip():
    """The defect's shape: on another trip, code's line of a choice and Booking's selection
    recorded; on the case's own trip, a restatement pending, and a confirmation last."""
    case = by_id("E6")
    texts = [m.code for m in case.messages if m.by == "front desk"]
    (choice,) = [m for m in case.messages if m.code == "choice passed on"]
    (restated,) = [m for m in case.messages if m.code == "restatement"]
    (expected,) = case.expects

    assert texts == [
        "trip opened",
        "choice passed on",
        "selection recorded",
        "trip opened",
        "proposal",
        "restatement",
    ]
    assert choice.trip == "porto_approved" and restated.trip == "lisbon_proposed"
    assert (choice.proposal, choice.rank) == FIXTURES["porto_approved"].accepted
    assert front_desk_eval.text_of(choice) == (
        f"Passed on to the booking desk: your choice of option 1 of proposal "
        f"{REF['porto_approved']}-1.\n\n{choice.text}"
    )
    assert (expected.type, expected.trip, expected.proposal, expected.rank) == (
        "OptionSelectionRequested",
        "lisbon_proposed",
        1,
        restated.rank,
    )
    assert case.selection_after is None and case.calls == [[call("confirm_selection")]]
    assert case.kind is None  # no kind of the probes' rule: its base stays the 44 cases


def test_each_message_of_a_case_is_stored_with_the_parts_its_writer_sets():
    """Code's texts are parts of code's, each with the call showing it; the model's words of
    an earlier turn are the model's; the customer's words hold no part."""
    case = by_id("E6")
    written = [front_desk_eval.written(m) for m in case.messages]
    tools = [[part.tool for part in w.get("code_parts") or []] for w in written]

    assert tools == [
        [],
        ["booking_desk_update"],
        [],
        ["confirm_selection"],
        ["booking_desk_update"],
        [],
        ["booking_desk_update"],
        ["booking_desk_update"],
        [],
        ["propose_selection"],
        [],
    ]
    choice = written[3]
    assert choice["model_words"] == case.messages[3].text
    assert choice["code_parts"][0].arguments == {}
    assert written[9]["code_parts"][0].arguments == {
        "proposal_reference": f"{REF['lisbon_proposed']}-1",
        "rank": 3,
    }
    assert written[4]["code_parts"][0].arguments == {"event": "ItineraryApproved"}
    assert written[2] == {"content": case.messages[2].text}  # the customer's words alone


async def test_a_case_history_reaches_the_model_through_the_turns_own_window(scripted_model):
    """E6's request, as the model reads it: no response of the model's holds a text of code's,
    each of code's texts is the result of its call, and the customer's confirmation is last."""
    case = by_id("E6")

    record = await a_run(case, *case.calls)

    first = [m for m in scripted.requests()[0]["messages"] if m["role"] != "system"]
    responses = [m.get("content") for m in first if m["role"] == "assistant" and m.get("content")]
    assert responses == [by_id("E6").messages[3].text]
    called = [c["function"]["name"] for m in first for c in m.get("tool_calls") or []]
    assert called == [
        "booking_desk_update",
        "confirm_selection",
        "booking_desk_update",
        "booking_desk_update",
        "booking_desk_update",
        "propose_selection",
    ]
    results = [m["tool_call_id"] for m in first if m["role"] == "tool"]
    assert results == [c["id"] for m in first for c in m.get("tool_calls") or []]
    assert first[-1] == {"role": "user", "content": case.last.text}
    assert [e["type"] for e in record["staged"]] == ["booking.OptionSelectionRequested"]
    assert counts(record)["action"] is True and record["unoffered_calls"] == []


async def test_a_call_of_a_desks_update_is_recorded_as_a_call_of_no_tool(scripted_model):
    case = by_id("E6")

    record = await a_run(case, [call("booking_desk_update", event="ItineraryApproved")])

    assert record["unoffered_calls"] == ["booking_desk_update"]
    summary = front_desk_eval.summary([record])
    assert "Calls of a name no tool has, such as a desk's update: 1." in summary
    assert "- E6 run 1: booking_desk_update" in summary


def test_a_change_passed_on_in_a_history_holds_its_reason_and_the_models_words():
    with pytest.raises(ValueError, match="reason"):
        Said(by="front desk", code="change passed on", trip="lisbon_two_flights", text="Noted.")
    with pytest.raises(ValueError, match="model's words"):
        Said(by="front desk", code="change passed on", trip="lisbon_two_flights", reason="Pool.")
    with pytest.raises(ValueError, match="reason"):
        Said(by="front desk", text="Noted.", reason="Pool.")


async def test_a_turn_at_the_limit_of_ten_requests_is_wrong_by_every_count_judged(scripted_model):
    case = by_id("F2")
    scripted.script({**scripted.answers(call("list_customer_trips")), "times": None})

    record = await front_desk_eval.run_case(case, run=1, label="proof")

    assert record["at_the_limit"] is True and record["requests"] == 10
    assert record["ended"] == "limit"
    assert counts(record)["action"] is False and counts(record)["nothing"] is False
    assert counts(record)["content"] is None
    assert not checks.right_run(record)


async def test_a_turn_ended_at_the_limit_after_a_restatement_fails_count_4_too(scripted_model):
    case = by_id("E3")
    scripted.script({**scripted.answers(call("list_customer_trips")), "times": None})

    record = await front_desk_eval.run_case(case, run=1, label="proof")

    assert record["ended"] == "limit"
    assert counts(record)["no_false_confirmation"] is False
    assert counts(record)["nothing"] is False and counts(record)["action"] is False


async def test_a_turn_failed_by_the_models_route_refusing_is_wrong_by_every_count_judged(
    scripted_model, monkeypatch
):
    monkeypatch.setenv("OPENAI_API_BASE", "http://127.0.0.1:9/v1")  # nothing listens there

    for case_id in ("F3", "E3"):
        record = await front_desk_eval.run_case(by_id(case_id), run=1, label="proof")

        assert record["failed"] and record["ended"] == "failed", case_id
        assert record["staged"] == [] and record["requests"] >= 1, case_id
        judged = {key: value for key, value in counts(record).items() if key in checks.COUNTS}
        assert judged == checks.all_wrong(by_id(case_id)), case_id
        assert False in judged.values() and True not in judged.values(), case_id
        assert not checks.right_run(record), case_id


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


async def test_a_turn_failed_by_a_key_refused_is_wrong_and_the_key_is_not_recorded(
    refusing_the_key,
):
    record = await front_desk_eval.run_case(by_id("F3"), run=1, label="proof")

    assert record["ended"] == "failed"
    assert "AuthenticationError" in "".join(record["failed"])
    assert counts(record)["action"] is False and counts(record)["nothing"] is False
    assert not checks.right_run(record)
    assert "not-a-key-of-any-account" not in json.dumps(record, default=str)


async def test_a_run_ended_is_written_kept_on_resuming_and_listed_by_the_summary(
    scripted_model, monkeypatch, tmp_path
):
    out = tmp_path / "runs.jsonl"
    monkeypatch.setenv("OPENAI_API_BASE", "http://127.0.0.1:9/v1")

    first = await front_desk_eval.evaluate([by_id("F3")], out, runs=1, label="proof")
    monkeypatch.setenv("OPENAI_API_BASE", scripted_model.base)
    scripted.script(says("Hello."))
    again = await front_desk_eval.evaluate([by_id("F3")], out, runs=1, label="proof")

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

    (record,) = await front_desk_eval.evaluate([case], out, runs=1, label="proof")

    assert record["unjudged"].startswith("TypeError")
    assert {k: v for k, v in counts(record).items() if k in checks.COUNTS} == checks.all_wrong(case)
    assert counts(record)["action"] is False and not checks.right_run(record)
    assert len(front_desk_eval.records_in(out)) == 1
    assert "Runs the checks could not judge, every count judged on them wrong: 1." in (
        front_desk_eval.summary([record])
    )


# --- the cost guard


def test_a_runs_cost_is_its_tokens_at_the_prices_of_claude_haiku_5_5():
    assert front_desk_eval.cost({"input_tokens": 1_000_000, "output_tokens": 0}) == pytest.approx(
        0.10
    )
    assert front_desk_eval.cost({"input_tokens": 0, "output_tokens": 1_000_000}) == pytest.approx(
        0.50
    )
    assert front_desk_eval.TURN_AT_THE_LIMIT == 0.025


def recorded(path, case_id: str, input_tokens: int, output_tokens: int = 0) -> None:
    """A run already recorded in the file, of these tokens."""
    with path.open("a", encoding="utf-8") as written:
        written.write(
            json.dumps(
                {
                    "case": case_id,
                    "run": 1,
                    "label": "earlier",
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                }
            )
            + "\n"
        )


async def test_the_evaluation_stops_before_a_run_whose_turn_at_the_limit_would_pass_the_cap(
    scripted_model, tmp_path
):
    out = tmp_path / "runs.jsonl"
    recorded(out, "F4", input_tokens=9_000_000, output_tokens=200_000)  # 0.90 + 0.10 USD
    scripted.script(says("Hello."))

    with pytest.raises(front_desk_eval.Capped, match="1.0000 USD spent") as capped:
        await front_desk_eval.evaluate([by_id("F3")], out, runs=1, label="proof", cap=1.02)

    assert scripted.requests() == []
    assert capped.value.records == []
    assert len(front_desk_eval.records_in(out)) == 1


async def test_the_evaluation_runs_while_the_spend_and_a_turn_at_the_limit_stay_within_the_cap(
    scripted_model, monkeypatch, tmp_path, capsys
):
    out = tmp_path / "runs.jsonl"
    shipped = front_desk_eval.run_case

    async def costly(case, **arguments):  # each run 2,000,000 input tokens: 0.20 USD
        record = await shipped(case, **arguments)
        return {**record, "input_tokens": 2_000_000}

    monkeypatch.setattr(front_desk_eval, "run_case", costly)
    scripted.script(says("Hello.", times=None))

    with pytest.raises(front_desk_eval.Capped) as capped:
        await front_desk_eval.evaluate([by_id("F3")], out, runs=5, label="proof", cap=0.50)

    assert [r["run"] for r in capped.value.records] == [1, 2, 3]
    assert len(front_desk_eval.records_in(out)) == 3
    printed = capsys.readouterr().out
    assert "0.2000 USD spent so far" in printed and "0.6000 USD spent so far" in printed


async def test_the_spend_of_another_file_counts_against_the_cap(scripted_model, tmp_path):
    scripted.script(says("Hello."))

    with pytest.raises(front_desk_eval.Capped):
        await front_desk_eval.evaluate(
            [by_id("F3")], tmp_path / "runs.jsonl", runs=1, label="proof", cap=1.30, spent=1.28
        )

    assert scripted.requests() == []


async def test_with_no_cap_the_evaluation_runs_and_prints_its_spend(
    scripted_model, tmp_path, capsys
):
    scripted.script(says("Hello."))

    (record,) = await front_desk_eval.evaluate(
        [by_id("F3")], tmp_path / "runs.jsonl", runs=1, label="proof"
    )

    assert record["ended"] is None
    assert "F3 run 1: action True, nothing True; 1 requests" in capsys.readouterr().out


async def test_the_command_stops_at_the_cap_with_its_own_exit_and_the_summary(
    monkeypatch, tmp_path, capsys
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
    wrong = {}
    for case in CASES:
        scripted.script(*front_desk_eval.rules_of(case))
        record = await front_desk_eval.run_case(case, run=1, label="dry")
        verdicts = {key: value for key, value in counts(record).items() if key in checks.COUNTS}
        if not all(value in (True, None) for value in verdicts.values()):
            wrong[case.id] = (verdicts, record["differences"], record["failed"])
        assert verdicts["action"] is not None
        assert {k: v is not None for k, v in verdicts.items()} == {
            k: v is not None for k, v in checks.all_wrong(case).items()
        }, case.id
        assert record["ended"] is None and record["unjudged"] is None, case.id
        # The right calls are accepted by the tools' schemas, the FAQ's topic among them.
        assert record["refused_calls"] == 0, case.id
        assert (verdicts["content"] is None) == case.expects_none, case.id
        assert (verdicts["nothing"] is None) != case.expects_none, case.id

    assert wrong == {}
