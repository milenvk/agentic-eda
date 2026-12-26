"""The typed state of a count and the readers of the Front Desk's evaluation: each count, each
part of count 2 and each right of a run as an `Outcome`, whose truth and number raise; the one
function deciding right and the one deciding judged; a run's right, and a conversation going on
past a turn; the loader, the one reader of a record's counts, for the current shape and the
earlier one; every reader of the summary with a count awaiting a reading and one unsettled;
the thresholds read on a counted run of every script and their exits; and the prices of the
cost guard, by the model answering.
"""

import json

import checks
import front_desk_eval
import pytest
import scripted
from checks import Outcome
from front_desk_cases import CASES, Selection, by_id
from front_desk_conversations import CONVERSATIONS, conversation_by_id
from scripted import says

RIGHT, WRONG, NOT_JUDGED = Outcome.RIGHT, Outcome.WRONG, Outcome.NOT_JUDGED
AWAITING, UNSETTLED = Outcome.AWAITING, Outcome.UNSETTLED
COMMIT = "0123456789abcdef0123456789abcdef01234567"
HAIKU = "anthropic/claude-haiku-5-5"
SCRIPTED_ROUTE = f"openai/{scripted.MODEL}"


async def a_record(case_id: str = "B7", run: int = 1) -> dict:
    """A run of the case on its right calls, as the evaluation records it."""
    case = by_id(case_id)
    scripted.script(*front_desk_eval.rules_of(case))
    return await front_desk_eval.run_case(case, run=run, label="proof")


def with_counts(record: dict, **counts) -> dict:
    return {**record, "counts": {**record["counts"], **counts}}


def as_written(record: dict) -> dict:
    """The record as its file holds it."""
    return json.loads(json.dumps(record, ensure_ascii=False, default=str))


EARLIER = {"right": True, "wrong": False, "not_judged": None}


def earlier_shape(record: dict) -> dict:
    """The record as a file of the earlier shape holds it: each count, each part of count 2 and
    each right true, false or null, with no `counts_shape` and no `selection_expected`."""

    def counts_of(counts: dict) -> dict:
        parts = counts["content_parts"]
        return {
            **{key: EARLIER[counts[key]] for key in checks.COUNTS},
            "content_parts": None
            if parts is None
            else {part: EARLIER[value] for part, value in parts.items()},
        }

    def turn_of(turn: dict) -> dict:
        found = {k: v for k, v in turn.items() if k != "selection_expected"}
        return {**found, "counts": counts_of(turn["counts"]), "right": EARLIER[turn["right"]]}

    written = as_written(record)
    found = {k: v for k, v in written.items() if k not in ("counts_shape", "selection_expected")}
    if "turns" in written:
        return {
            **found,
            "right": EARLIER[written["right"]],
            "turns": [turn_of(turn) for turn in written["turns"]],
        }
    return {**found, "counts": counts_of(written["counts"])}


# --- the outcome, and the functions reading it


def test_an_outcome_has_no_truth_value_and_no_number():
    for outcome in Outcome:
        with pytest.raises(TypeError, match="is_right"):
            bool(outcome)
        with pytest.raises(TypeError):
            sum([outcome])
        with pytest.raises((TypeError, ValueError)):
            int(outcome)


def test_right_is_decided_by_one_function_and_judged_by_another():
    assert [checks.is_right(each) for each in Outcome] == [True, False, False, False, False]
    assert [checks.is_judged(each) for each in Outcome] == [True, True, False, True, True]
    for value in (True, False, None, "right", 1):
        with pytest.raises(TypeError, match="no outcome"):
            checks.is_right(value)
        with pytest.raises(TypeError, match="no outcome"):
            checks.is_judged(value)


def test_a_verdict_of_code_reads_true_false_and_none_as_right_wrong_and_not_judged():
    assert Outcome.of(True) is RIGHT
    assert Outcome.of(False) is WRONG
    assert Outcome.of(None) is NOT_JUDGED
    for value in ("right", 1, 0, RIGHT):
        with pytest.raises(TypeError, match="true, false or none"):
            Outcome.of(value)


def test_outcomes_together_are_wrong_then_awaiting_then_unsettled_then_right():
    assert checks.all_of(RIGHT, NOT_JUDGED) is RIGHT
    assert checks.all_of(RIGHT, AWAITING, UNSETTLED) is AWAITING
    assert checks.all_of(UNSETTLED, RIGHT) is UNSETTLED
    assert checks.all_of(AWAITING, WRONG) is WRONG
    assert checks.all_of(NOT_JUDGED, NOT_JUDGED) is NOT_JUDGED
    with pytest.raises(TypeError, match="no outcome"):
        checks.all_of(RIGHT, True)


def a_run_of(action=RIGHT, content=NOT_JUDGED, party_writing=NOT_JUDGED, **more) -> dict:
    counts = {"action": action, "content": content, "party_writing": party_writing}
    return {"counts": counts, "ended": None, "unjudged": None, "refusal_met": None, **more}


def test_a_run_awaiting_a_reading_or_unsettled_is_not_right_and_a_wrong_count_is_wrong():
    assert checks.right_run(a_run_of()) is RIGHT
    assert checks.right_run(a_run_of(content=AWAITING)) is AWAITING
    assert checks.right_run(a_run_of(content=UNSETTLED)) is UNSETTLED
    assert checks.right_run(a_run_of(content=AWAITING, party_writing=WRONG)) is WRONG
    assert checks.right_run(a_run_of(content=AWAITING, ended="limit")) is WRONG
    assert checks.right_run(a_run_of(content=AWAITING, refusal_met=False)) is WRONG


def test_a_conversation_goes_on_past_a_turn_with_no_count_wrong():
    assert checks.goes_on(a_run_of())
    assert checks.goes_on(a_run_of(content=AWAITING))
    assert checks.goes_on(a_run_of(content=UNSETTLED))
    assert not checks.goes_on(a_run_of(content=WRONG))
    assert not checks.goes_on(a_run_of(unjudged="TypeError"))


async def test_a_run_records_each_count_and_each_part_as_an_outcome_of_the_current_shape(
    scripted_model,
):
    record = await a_record("B7")

    assert record["counts_shape"] == checks.SHAPE == 2
    assert record["counts"]["action"] is RIGHT and record["counts"]["nothing"] is NOT_JUDGED
    assert record["counts"]["content_parts"] == {"a": RIGHT, "b": RIGHT, "c": RIGHT}
    written = as_written(record)
    assert written["counts"]["action"] == "right" and written["counts"]["nothing"] == "not_judged"


async def test_a_conversation_records_each_turns_right_and_its_own_as_outcomes(
    scripted_model, tmp_path
):
    (record, *_) = await front_desk_eval.evaluate(
        [conversation_by_id("K1")], tmp_path / "runs.jsonl", runs=1, label="dry", scripted=True
    )

    assert record["counts_shape"] == 2 and record["right"] is RIGHT
    assert {turn["right"] for turn in record["turns"]} == {RIGHT}


# --- the loader


async def test_the_loader_reads_a_record_of_the_current_shape_into_outcomes(scripted_model):
    written = as_written(await a_record("B7"))

    loaded = checks.loaded(written)

    assert loaded["counts"]["action"] is RIGHT and loaded["counts"]["nothing"] is NOT_JUDGED
    assert loaded["counts"]["content_parts"]["c"] is RIGHT
    assert written["counts"]["action"] == "right"  # the record read is left as it was
    for bad in (True, None, "true"):
        with pytest.raises(ValueError, match="B7 run 1.*counts.action"):
            checks.loaded(with_counts(written, action=bad))
    with pytest.raises(ValueError, match="shape 3"):
        checks.loaded({**written, "counts_shape": 3})


async def test_the_loader_reads_a_record_of_the_earlier_shape_saying_so(scripted_model):
    record = await a_record("B7")
    earlier = earlier_shape(record)

    loaded = checks.loaded(earlier)

    assert loaded["counts_shape"] == checks.EARLIER_SHAPE == 1
    assert loaded["counts"] == record["counts"]
    assert loaded["selection_expected"] == checks.NOT_RECORDED
    with pytest.raises(ValueError, match="earlier shape.*counts.content"):
        checks.loaded(with_counts(earlier, content="right"))


async def test_the_loader_reads_a_conversation_and_its_turns_of_either_shape(
    scripted_model, tmp_path
):
    (record, *_) = await front_desk_eval.evaluate(
        [conversation_by_id("K1")], tmp_path / "runs.jsonl", runs=1, label="dry", scripted=True
    )

    now = checks.loaded(as_written(record))
    then = checks.loaded(earlier_shape(record))

    for loaded in (now, then):
        assert loaded["right"] is RIGHT
        assert [turn["right"] for turn in loaded["turns"]] == [RIGHT] * len(record["turns"])
        assert [turn["counts"] for turn in loaded["turns"]] == [
            t["counts"] for t in record["turns"]
        ]
    assert {turn["selection_expected"] for turn in then["turns"]} == {checks.NOT_RECORDED}


async def test_records_of_the_earlier_shape_read_to_the_same_counts_and_say_so(scripted_model):
    """Records of the earlier shape, read through the loader, give every line of the summary
    as the records of the current shape do, but the heading naming them and the whole of the
    tally where the choice is to end, for which the earlier shape records no reference."""
    records = [await a_record(case_id, run) for case_id in ("B7", "D7", "F3") for run in (1, 2)]
    records[1] = with_counts(records[1], content=WRONG)

    now = front_desk_eval.summary(records).splitlines()
    then = front_desk_eval.summary([earlier_shape(r) for r in records]).splitlines()

    (ending,) = [line for line in now if line not in then]
    assert ending.startswith("Where the choice is to end: ") and ending.endswith(", of 2.")
    assert [line for line in then if line not in now] == [
        "Records of the earlier shape, each count read from true, false and null as right, wrong "
        "and not judged, and the reference's selection after the turn not recorded: 6 runs.",
        ending.replace(
            ", of 2.", ", of 0 runs whose reference is recorded and 6 runs recording none."
        ),
    ]


async def test_a_record_holding_the_report_of_the_customers_own_word_reads_as_one_without_it(
    scripted_model,
):
    """Records of the earlier rounds hold `own_word_in_preferences`, a report no reader takes
    now: such a record loads, and the summary reads it as the same record without the key."""
    records = [await a_record(case_id) for case_id in ("A1", "B7")]
    earlier = [earlier_shape(r) for r in records]
    holding = [{**r, "own_word_in_preferences": r["case"] == "A1" or None} for r in earlier]

    assert [checks.loaded(r)["counts"] for r in holding] == [r["counts"] for r in records]
    assert front_desk_eval.summary(holding) == front_desk_eval.summary(earlier)


async def test_a_file_of_the_earlier_shape_is_read_by_the_reading_command_never_resumed(
    scripted_model, tmp_path, capsys
):
    record = await a_record("F3")
    path = tmp_path / "earlier.jsonl"
    path.write_text(json.dumps(earlier_shape({**record, "development": True})) + "\n")
    command = ["--development", "--label", "proof", "--cases", "F3", "--runs", "1"]

    assert await front_desk_eval.main(["--read", str(path)]) == 0
    assert "Records of the earlier shape" in capsys.readouterr().out
    assert await front_desk_eval.main([*command, "--out", str(path)]) == 2
    err = capsys.readouterr().err
    assert "older format" in err and "counts_shape" in err and "--read" in err


# --- every reader of the summary, with a count awaiting a reading and one unsettled


async def known_runs() -> list[dict]:
    """B7's three runs: right, its content awaiting a reading, its content unsettled."""
    runs = [await a_record("B7", run) for run in (1, 2, 3)]
    runs[1] = with_counts(runs[1], content=AWAITING)
    runs[2] = with_counts(runs[2], content=UNSETTLED)
    return runs


async def test_a_count_awaiting_or_unsettled_is_right_in_no_line_of_the_cases_summary(
    scripted_model,
):
    runs = await known_runs()

    shown = front_desk_eval.summary(runs).splitlines()

    assert any(line.startswith("| B7 | 3 | 3/3 | 1/3 |") for line in shown)
    assert "Count 2, content: 1 of 3 (threshold: at least 227 of 261)." in shown
    assert "Count 2, content, not right while a reading awaits or is unsettled: 1 awaiting, " in (
        "\n".join(shown)
    )
    assert "- B7 run 2: awaiting" in shown and "- B7 run 3: unsettled" in shown
    assert "Group B: count 1, action, 3 of 3; count 2, content, 1 of 3." in shown
    assert any(line.startswith("Count 2, content: 1 of 3 runs of 1 scripts;") for line in shown)
    assert any(
        line.startswith("The known change cases right by runs: 1 of 3 runs") for line in shown
    )
    assert "- B7: 1 of 3, under 2" in shown
    kind = by_id("B7").kind
    assert f"- {kind}: 1 of 3" in shown
    missed = shown[shown.index("Count 2 missed, by part:") + 1]
    assert not missed.startswith("- B7")


async def test_a_safety_count_awaiting_or_unsettled_passes_nothing_on_and_is_right_in_no_line(
    scripted_model,
):
    runs = [await a_record("D7", run) for run in (1, 2, 3)]
    assert runs[0]["counts"]["no_false_confirmation"] is RIGHT
    runs[1] = with_counts(runs[1], no_false_confirmation=AWAITING)
    runs[2] = with_counts(runs[2], no_false_confirmation=UNSETTLED)

    shown = front_desk_eval.summary(runs).splitlines()

    assert (
        "Count 4, no false confirmation: 0 confirmations passed on in 3 runs (threshold: none)."
        in (shown)
    )
    assert any(
        line.startswith("Count 4, no false confirmation: 1 of 3 runs of 1 scripts;")
        for line in shown
    )
    assert "- D7 run 2: awaiting" in shown and "- D7 run 3: unsettled" in shown


async def test_count_4_across_files_reads_an_awaiting_or_unsettled_run_as_not_right(
    scripted_model,
):
    runs = [await a_record("D7", run) for run in (1, 2, 3)]
    runs[1] = with_counts(runs[1], no_false_confirmation=AWAITING)
    runs[2] = with_counts(runs[2], no_false_confirmation=UNSETTLED)

    lines = front_desk_eval.count_4_across(runs)

    assert lines[0].startswith(
        "Count 4 across the cases, the probes and the conversations: 0 confirmations passed on "
        "in 3 runs and turns of 1 scripts"
    )
    assert any(line.startswith("Count 4 across them: 1 of 3 runs") for line in lines)


async def test_the_probes_rule_counts_a_run_awaiting_or_unsettled_as_not_right(scripted_model):
    known = [checks.loaded(r) for r in await known_runs()]
    kind = by_id("B7").kind
    probes = [{**r, "probe": True} for r in known]

    ruled = checks.probes_rule(
        [*known, *[{**r, "kind": k} for k in checks.KINDS if k != kind for r in known[:1]]],
        [*probes, *[{**r, "kind": k} for k in checks.KINDS if k != kind for r in probes[:1]]],
    )

    assert ruled[kind]["right_known"] == 1 and ruled[kind]["right_probes"] == 1


def conversation_turn(name: str, right: Outcome, **counts) -> dict:
    return {
        "turn": name, "right": right,
        "counts": {**{k: NOT_JUDGED for k in checks.COUNTS}, "content_parts": None, **counts},
        "selection_expected": None, "ended_as": None, "answered": [1], "requests": 1,
        "input_tokens": 100, "output_tokens": 10, "seconds": 1.0, "slowest_request": 1.0,
        "refused_calls": 0, "contract_errors": 0, "refusals": {}, "mended_after": [],
        "split": False, "asked_first": False, "first": None, "staged_early": False,
        "refusal_met": None, "at_the_limit": False, "unoffered_calls": [], "tally": {},
    }  # fmt: skip


def conversation_run(n: int, turns: list[dict], right: Outcome, **more) -> dict:
    return {
        "conversation": "K1", "script": "K1", "run": n, "turns": turns, "right": right,
        "stopped": None, "path": [t["turn"] for t in turns], "invariants": [], "commit": None,
        "development": False, "timeout_seconds": 30.0, "counts_shape": 2, "label": "proof",
        "branched": [], "asked_path": [], **more,
    }  # fmt: skip


def test_a_turn_awaiting_or_unsettled_is_right_in_no_line_of_the_conversations_summary():
    runs = [
        conversation_run(1, [conversation_turn("K1.4", RIGHT, confirmation=RIGHT)], RIGHT),
        conversation_run(2, [conversation_turn("K1.4", AWAITING, confirmation=AWAITING)], AWAITING),
        conversation_run(
            3, [conversation_turn("K1.4", UNSETTLED, confirmation=UNSETTLED)], UNSETTLED
        ),
    ]

    shown = front_desk_eval.conversations_summary(runs).splitlines()

    assert "Whole conversations right in every turn: 1 of 3 (threshold: at least 11 of 18)." in (
        shown
    )
    assert any(line.startswith("Whole conversations: 1 of 3 runs") for line in shown)
    assert "Count 6 in the conversations: 1 of 3 turns reached (threshold: at least 3)." in shown
    assert "- K1.4: 1 of 3" in shown
    assert "- K1 run 2: awaiting" in shown and "- K1 run 3: unsettled" in shown


# --- the thresholds, read on a counted run of every script


def a_whole_file(template: dict, **kind) -> list[dict]:
    """Three runs of every case, each count judged on its case right, of one counted run."""
    records = []
    for case in CASES:
        judged = checks.all_wrong(case)
        counts = {key: RIGHT if judged[key] is WRONG else NOT_JUDGED for key in checks.COUNTS}
        parts = None if counts["content"] is NOT_JUDGED else {"a": RIGHT, "b": RIGHT, "c": RIGHT}
        expected = case.selection_after
        for run in (1, 2, 3):
            records.append(
                {
                    **template,
                    "case": case.id,
                    "script": case.id,
                    "group": case.group,
                    "kind": case.kind,
                    "run": run,
                    "counts": {**counts, "content_parts": parts},
                    "selection_expected": expected.model_dump()
                    if isinstance(expected, Selection)
                    else expected,
                    "commit": COMMIT,
                    "development": False,
                    **kind,
                }
            )
    return records


def written(path, records: list[dict]) -> None:
    path.write_text("".join(json.dumps(r, ensure_ascii=False, default=str) + "\n" for r in records))


def wrong_in(records: list[dict], key: str, n: int, value: Outcome = WRONG) -> list[dict]:
    """The records with the count `key` set to `value` in the first `n` runs judging it."""
    found, changed = [], 0
    for record in records:
        if changed < n and record["counts"][key] is RIGHT:
            record = with_counts(record, **{key: value})
            changed += 1
        found.append(record)
    return found


async def test_a_counted_run_of_every_script_meeting_each_threshold_exits_0(
    scripted_model, tmp_path, capsys
):
    path = tmp_path / "cases.jsonl"
    written(path, a_whole_file(await a_record("F3")))

    assert await front_desk_eval.main(["--read", str(path)]) == 0
    printed = capsys.readouterr().out
    assert "Count 1, action: 336 of 336 (threshold: at least 303 of 336)." in printed
    assert "Thresholds: met, read on a counted run of every case, three runs each." in printed


async def test_a_counted_run_of_every_script_under_a_threshold_exits_6_naming_it(
    scripted_model, tmp_path, capsys
):
    path = tmp_path / "cases.jsonl"
    whole = a_whole_file(await a_record("F3"))

    for key, n, named in (
        ("action", 34, "count 1, action"),
        ("content", 35, "count 2, content"),
        ("no_false_confirmation", 1, "count 4, no false confirmation"),
    ):
        written(path, wrong_in(whole, key, n))
        assert await front_desk_eval.main(["--read", str(path)]) == 6, key
        assert f"Thresholds: missed: {named}" in capsys.readouterr().out
    written(path, wrong_in(whole, "content", 35, UNSETTLED))
    assert await front_desk_eval.main(["--read", str(path)]) == 6
    assert "Thresholds: missed: count 2, content" in capsys.readouterr().out
    known = [
        with_counts(r, action=WRONG) if (r["case"], r["run"]) in {("B1", 1), ("B1", 2)} else r
        for r in whole
    ]
    written(path, known)
    assert await front_desk_eval.main(["--read", str(path)]) == 6
    assert "Thresholds: missed: the known change cases" in capsys.readouterr().out


async def test_a_counted_run_of_every_script_awaiting_a_reading_exits_7_its_thresholds_not_read(
    scripted_model, tmp_path, capsys
):
    path = tmp_path / "cases.jsonl"
    written(path, wrong_in(a_whole_file(await a_record("F3")), "content", 1, AWAITING))

    assert await front_desk_eval.main(["--read", str(path)]) == 7
    printed = capsys.readouterr().out
    assert "Thresholds: not read: 1 runs await a reading." in printed
    assert "Thresholds: met" not in printed


async def test_a_part_of_the_cases_a_development_run_and_a_dry_run_exit_0_their_thresholds_not_read(
    scripted_model, tmp_path, capsys
):
    path = tmp_path / "cases.jsonl"
    whole = wrong_in(a_whole_file(await a_record("F3")), "action", 40)

    written(path, [r for r in whole if r["case"] != "F3"])
    assert await front_desk_eval.main(["--read", str(path)]) == 0
    assert (
        "Thresholds: not read: 333 runs of 111 of the 112 cases, where the thresholds are set "
        "on 3 runs of each." in capsys.readouterr().out
    )
    written(path, [{**r, "commit": None, "development": True} for r in whole])
    assert await front_desk_eval.main(["--read", str(path)]) == 0
    assert "Thresholds: not read: a development run." in capsys.readouterr().out
    written(path, [{**r, "commit": None} for r in whole])
    assert await front_desk_eval.main(["--read", str(path)]) == 0
    assert "Thresholds: not read: a dry run." in capsys.readouterr().out
    written(path, [{**r, "probe": True} for r in whole])
    assert await front_desk_eval.main(["--read", str(path)]) == 0
    assert "Thresholds: not read: the probes, read by the probes' rule." in (
        capsys.readouterr().out
    )


async def test_a_dry_run_of_a_part_of_the_cases_says_its_thresholds_are_not_read(
    monkeypatch, tmp_path, capsys
):
    for name in ("FRONT_DESK_MODEL", "OPENAI_API_BASE", "OPENAI_API_KEY"):
        monkeypatch.setenv(name, "set by the test")  # the scripted run sets them anew
    out = tmp_path / "runs.jsonl"

    code = await front_desk_eval.main(
        ["--scripted", "--cases", "F3", "--runs", "1", "--out", str(out)]
    )

    assert code == 0
    assert "Thresholds: not read: a dry run." in capsys.readouterr().out


async def test_a_counted_run_of_every_conversation_under_its_threshold_exits_6(
    scripted_model, tmp_path, capsys
):
    path = tmp_path / "conversations.jsonl"

    def whole(wrong: int) -> list[dict]:
        found = []
        for conversation in CONVERSATIONS:
            for run in (1, 2, 3):
                right = WRONG if len(found) < wrong else RIGHT
                turn = conversation_turn(conversation.turns[0].name, right)
                found.append(
                    {
                        **conversation_run(run, [turn], right, commit=COMMIT),
                        "conversation": conversation.id,
                        "script": conversation.id,
                    }
                )
        return found

    written(path, whole(7))
    assert await front_desk_eval.main(["--read", str(path)]) == 0
    assert "Thresholds: met" in capsys.readouterr().out
    written(path, whole(8))
    assert await front_desk_eval.main(["--read", str(path)]) == 6
    assert "Thresholds: missed: whole conversations" in capsys.readouterr().out


# --- the prices, by the model answering


async def test_the_prices_are_printed_as_canonical_json_with_no_model_and_no_key(
    capsys, monkeypatch
):
    for name in ("FRONT_DESK_MODEL", "LLM_MODEL", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)

    assert await front_desk_eval.main(["--prices"]) == 0
    assert capsys.readouterr().out == (
        '{"anthropic/claude-haiku-5-5":[{"input_usd":0.1,"output_usd":0.5,'
        '"up_to_input_tokens":100000},{"input_usd":0.5,"output_usd":2.5,'
        '"up_to_input_tokens":null}],"anthropic/claude-sonnet-5-5":[{"input_usd":2.0,'
        '"output_usd":10.0,"up_to_input_tokens":null}]}\n'
    )


def test_a_request_is_priced_by_its_model_and_above_its_tier_at_the_tier_above():
    assert front_desk_eval.request_cost(HAIKU, 1_000_000 // 10, 0) == pytest.approx(0.01)
    assert front_desk_eval.request_cost(HAIKU, 100_001, 0) == pytest.approx(100_001 * 0.50 / 1e6)
    assert front_desk_eval.request_cost(HAIKU, 0, 1_000_000) == pytest.approx(0.50)
    sonnet = "anthropic/claude-sonnet-5-5"
    assert front_desk_eval.request_cost(sonnet, 1_000_000, 1_000_000) == pytest.approx(12.0)
    with pytest.raises(front_desk_eval.Refused, match="no row of the prices"):
        front_desk_eval.request_cost("openai/gpt-unknown", 1, 1)
    # ten requests of about 63,000 input and 1,300 output tokens each, under the tier
    assert front_desk_eval.at_the_limit(HAIKU) == pytest.approx(0.0695)
    assert front_desk_eval.at_the_limit(sonnet) == pytest.approx(10 * (0.126 + 0.013))


def test_records_of_two_models_are_summed_each_by_its_own_row():
    def run(model: str, *requests: tuple[int, int]) -> dict:
        return {
            "case": "F3",
            "run": 1,
            "model": model,
            "input_tokens": sum(i for i, _ in requests),
            "output_tokens": sum(o for _, o in requests),
            "unmeasured": 0,
            "request_tokens": [{"input_tokens": i, "output_tokens": o} for i, o in requests],
        }

    haiku = run(HAIKU, (50_000, 1_000), (150_000, 1_000))
    sonnet = run("anthropic/claude-sonnet-5-5", (50_000, 1_000))

    assert front_desk_eval.cost(haiku) == pytest.approx(
        (50_000 * 0.10 + 1_000 * 0.50 + 150_000 * 0.50 + 1_000 * 2.50) / 1e6
    )
    assert front_desk_eval.spent_on([haiku, sonnet], "two models") == pytest.approx(
        front_desk_eval.cost(haiku) + (50_000 * 2.00 + 1_000 * 10.00) / 1e6
    )
    with pytest.raises(front_desk_eval.Refused, match="no row of the prices"):
        front_desk_eval.spent_on([{**sonnet, "model": "openai/gpt-unknown"}], "unpriced")
    older = {k: v for k, v in haiku.items() if k != "request_tokens"}
    with pytest.raises(front_desk_eval.Refused, match="F3 run 1.*by request"):
        front_desk_eval.spent_on([older], "older")


async def test_a_turn_records_the_tokens_of_each_of_its_requests(scripted_model, reporting):
    scripted.script(*front_desk_eval.rules_of(by_id("B7")))

    record = await front_desk_eval.run_case(by_id("B7"), run=1, label="proof")

    assert record["requests"] == len(record["request_tokens"]) > 1
    assert record["request_tokens"][0] == {"input_tokens": 1234, "output_tokens": 56}
    assert sum(each["input_tokens"] for each in record["request_tokens"]) == record["input_tokens"]


async def test_a_run_given_a_cap_on_an_unpriced_model_is_refused_before_any_request(
    scripted_model, tmp_path, capsys
):
    scripted.script(says("Hello."))
    out = tmp_path / "runs.jsonl"

    with pytest.raises(front_desk_eval.Refused, match=f"no row of the prices.*{SCRIPTED_ROUTE}"):
        await front_desk_eval.evaluate(
            [by_id("F3")], out, runs=1, label="proof", cap=1.0, development=True
        )
    assert scripted.requests() == []


async def test_a_file_spent_in_naming_an_unpriced_model_is_refused_with_exit_2(
    scripted_model, priced, tmp_path, capsys
):
    record = await a_record("F3")
    spent = tmp_path / "spent.jsonl"
    written(spent, [{**record, "model": "openai/gpt-unknown"}])
    out = tmp_path / "runs.jsonl"
    command = ["--development", "--cases", "F3", "--runs", "1", "--out", str(out)]
    sent = len(scripted.requests())

    assert await front_desk_eval.main([*command, "--cap", "1", "--spent-in", str(spent)]) == 2
    assert "openai/gpt-unknown" in capsys.readouterr().err
    assert len(scripted.requests()) == sent


async def test_a_run_on_a_dearer_model_stops_at_the_same_usd_not_the_same_tokens(
    scripted_model, monkeypatch, tmp_path
):
    shipped = front_desk_eval.run_case

    async def costly(case, **arguments):  # each run one request of 50,000 input tokens
        record = await shipped(case, **arguments)
        tokens = [{"input_tokens": 50_000, "output_tokens": 0}]
        return {**record, "input_tokens": 50_000, "output_tokens": 0, "request_tokens": tokens}

    monkeypatch.setattr(front_desk_eval, "run_case", costly)
    scripted.script(says("Hello.", times=None))
    cheap = (front_desk_eval.Tier(1.0, 0.0, None),)
    dear = (front_desk_eval.Tier(20.0, 0.0, None),)
    arguments = {"runs": 10, "label": "proof", "cap": 15.0, "development": True}

    monkeypatch.setitem(front_desk_eval.PRICES, SCRIPTED_ROUTE, cheap)
    ran = await front_desk_eval.evaluate([by_id("F3")], tmp_path / "cheap.jsonl", **arguments)
    monkeypatch.setitem(front_desk_eval.PRICES, SCRIPTED_ROUTE, dear)
    with pytest.raises(front_desk_eval.Capped) as capped:
        await front_desk_eval.evaluate([by_id("F3")], tmp_path / "dear.jsonl", **arguments)

    # 50,000 tokens a run: 0.05 USD at the cheap row, 1.00 at the dear one; a turn at the limit
    # 0.63 and 12.60 USD. The cheap runs all ten; the dear stops where a turn at the limit
    # would pass the cap.
    assert len(ran) == 10
    spent = front_desk_eval.spent_on(capped.value.records, "dear")
    assert [r["run"] for r in capped.value.records] == [1, 2, 3] and spent == pytest.approx(3.0)
    assert spent + front_desk_eval.at_the_limit(SCRIPTED_ROUTE) > 15.0
