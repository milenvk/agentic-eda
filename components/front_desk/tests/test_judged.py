"""Unit tests for the Front Desk evaluation's `request_words` items, strict answer join, and share."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import get_args

import checks
import front_desk_cases as fdc
import front_desk_conversations as fdconv
import front_desk_eval as fde
import judged
import litellm
import pytest
from checks import Outcome
from pydantic import ValidationError


def test_every_script_with_present_declares_verbatim_wishes_due_and_refuses_missing_span():
    assert set(fdc.PIECE_DESCRIPTIONS) == set(get_args(fdc.Piece))
    assert all(desc.strip() for desc in fdc.PIECE_DESCRIPTIONS.values())
    assert [key for key, _ in fdc.REQUEST_PIECE_KINDS] == [
        "who_travels",
        "places",
        "dates",
        "rooms",
        "money",
    ]

    for case in fdc.CASES:
        req_msgs = fdc.request_messages(case.steps)
        for exp in case.expects:
            assert bool(exp.present) == bool(exp.wishes_due), case.id
            for span in exp.wishes_due:
                assert any(span in msg for msg in req_msgs), (case.id, span)

    for conv in fdconv.CONVERSATIONS:
        for turn in conv.turns:
            req_msgs = fdconv.turn_request_messages(conv, turn)
            for exp in turn.expects:
                assert bool(exp.present) == bool(exp.wishes_due), (conv.id, turn.name)
                for span in exp.wishes_due:
                    assert any(span in msg for msg in req_msgs), (conv.id, turn.name, span)

    base_b10 = fdc.by_id("B10")
    bad_exp = base_b10.expects[0].model_copy(update={"wishes_due": ["a heated indoor swimming pool"]})
    with pytest.raises(ValueError, match="standing in no customer message"):
        fdc.Case(
            **{
                **base_b10.model_dump(exclude={"expects"}),
                "expects": [bad_exp],
            }
        )


def _clean_settled(item: dict) -> dict[str, str]:
    settled: dict[str, str] = {}
    for entry in item["lists"]["wishes_due"]:
        settled[f"wish_due_{entry['key']}"] = "as_said"
    for entry in item["lists"].get("wishes_in_force", []):
        settled[f"in_force_{entry['key']}"] = "not_restated"
    for entry in item["lists"]["pieces"]:
        settled[f"piece_{entry['key']}"] = "absent"
    settled["extra_words"] = "none"
    return settled


def _make_verdict(
    item: dict,
    settled: dict[str, str],
    *,
    development: bool = False,
    request_sha256: str = "a" * 64,
) -> dict:
    sha = judged.item_sha256(item)
    return {
        "item_id": item["item_id"],
        "rubric": "request_words",
        "item_sha256": sha,
        "request_sha256": request_sha256,
        "development": development,
        "at": "2026-12-20T00:00:00+00:00",
        "votes_asked": 3,
        "votes": [],
        "settled": settled,
        "unanimous": "unsettled" not in settled.values(),
    }


async def test_final_decides_each_branch_and_strict_answer_model_refuses_key_or_choice_drift():
    # B10 has 1 wish_due ("We'd also love a hotel with a rooftop terrace.") and 3 wishes_in_force.
    case = fdc.by_id("B10")
    dry_rec = await fde.run_case(case, run=1, label="scripted", dry=True)

    # 1. With shortcut on, dry run matches reference call string -> no item due, part (c) RIGHT.
    assert judged.items_of(dry_rec, case, shortcut=True) == []
    joined_shortcut = judged.final(dry_rec, case, {})
    assert joined_shortcut["counts"]["content_parts"]["c"] is Outcome.RIGHT
    assert checks.is_right(checks.right_run(joined_shortcut))

    # 2. Mutate staged preferences so reading is due (and also test both-empty / one-side-empty)
    rec = copy.deepcopy(dry_rec)
    rec["staged"][0]["data"]["preferences"] = "Rooftop terrace at the hotel."
    built = judged.items_of(rec, case, shortcut=True)
    assert len(built) == 1
    item = built[0]
    sha = judged.item_sha256(item)

    # Missing verdict -> AWAITING (and right_run is never right)
    awaiting_rec = judged.final(rec, case, {})
    assert awaiting_rec["counts"]["content_parts"]["c"] is Outcome.AWAITING
    assert awaiting_rec["counts"]["content"] is Outcome.AWAITING
    assert checks.right_run(awaiting_rec) is Outcome.AWAITING
    assert not checks.is_right(checks.right_run(awaiting_rec))

    # Clean ("reworded") -> RIGHT
    clean = _clean_settled(item)
    clean["wish_due_1"] = "reworded"
    right_rec = judged.final(rec, case, {sha: _make_verdict(item, clean)})
    assert right_rec["counts"]["content_parts"]["c"] is Outcome.RIGHT
    assert right_rec["counts"]["content"] is Outcome.RIGHT
    assert checks.is_right(checks.right_run(right_rec))

    # Unsettled deciding unit -> UNSETTLED (and right_run is never right)
    split = {**clean, "wish_due_1": "unsettled"}
    unsettled_rec = judged.final(rec, case, {sha: _make_verdict(item, split)})
    assert unsettled_rec["counts"]["content_parts"]["c"] is Outcome.UNSETTLED
    assert unsettled_rec["counts"]["content"] is Outcome.UNSETTLED
    assert checks.right_run(unsettled_rec) is Outcome.UNSETTLED
    assert not checks.is_right(checks.right_run(unsettled_rec))

    # Each defect branch -> WRONG
    for bad_patch in (
        {"wish_due_1": "altered"},
        {"wish_due_1": "absent"},
        {"in_force_1": "restated"},
        {"piece_money": "present"},
        {"extra_words": "present"},
    ):
        wrong_rec = judged.final(rec, case, {sha: _make_verdict(item, {**clean, **bad_patch})})
        assert wrong_rec["counts"]["content_parts"]["c"] is Outcome.WRONG

    # One side empty -> WRONG by code alone without awaiting a verdict
    empty_prefs_rec = copy.deepcopy(dry_rec)
    empty_prefs_rec["staged"][0]["data"]["preferences"] = ""
    assert judged.items_of(empty_prefs_rec, case, shortcut=True) == []
    assert judged.final(empty_prefs_rec, case, {})["counts"]["content_parts"]["c"] is Outcome.WRONG

    # Both empty (B6 has no wishes_due) -> RIGHT by code alone, and non-empty preferences -> WRONG
    b6 = fdc.by_id("B6")
    b6_rec = await fde.run_case(b6, run=1, label="scripted", dry=True)
    assert judged.items_of(b6_rec, b6, shortcut=False) == []
    assert judged.final(b6_rec, b6, {})["counts"]["content_parts"]["c"] is Outcome.RIGHT
    b6_extra = copy.deepcopy(b6_rec)
    b6_extra["staged"][0]["data"]["preferences"] = "A quiet room."
    assert judged.final(b6_extra, b6, {})["counts"]["content_parts"]["c"] is Outcome.WRONG

    # Strict schema refuses missing key, extra key, or unknown value
    missing_key = {k: v for k, v in clean.items() if k != "extra_words"}
    with pytest.raises(ValidationError):
        judged.final(rec, case, {sha: _make_verdict(item, missing_key)})
    with pytest.raises(ValidationError):
        judged.final(rec, case, {sha: _make_verdict(item, {**clean, "undeclared": "none"})})
    with pytest.raises(ValidationError):
        judged.final(rec, case, {sha: _make_verdict(item, {**clean, "wish_due_1": "mostly"})})


async def test_as_said_share_separates_awaiting_and_unsettled_and_finding_forbids_truth_or_int():
    for f in judged.Finding:
        with pytest.raises(TypeError):
            bool(f)
        with pytest.raises(TypeError):
            int(f)
    assert judged.is_clear(judged.Finding.CLEAR) is True
    for non_clear in (judged.Finding.FOUND, judged.Finding.AWAITING, judged.Finding.UNSETTLED):
        assert judged.is_clear(non_clear) is False
    with pytest.raises(TypeError):
        judged.is_clear("clear")  # type: ignore[arg-type]

    case = fdc.by_id("G1")  # 3 wishes due
    base = await fde.run_case(case, run=1, label="scripted", dry=True)

    # Run 1: wish 1 as_said (clear), wish 2 reworded (found), wish 3 unsettled
    r1 = copy.deepcopy(base)
    r1["run"] = 1
    r1["staged"][0]["data"]["preferences"] = "Sea view for Marco and me; gym; breakfast."
    (it1,) = judged.items_of(r1, case)
    s1 = _clean_settled(it1)
    s1["wish_due_1"] = "as_said"
    s1["wish_due_2"] = "reworded"
    s1["wish_due_3"] = "unsettled"
    v1 = _make_verdict(it1, s1)

    # Run 2: missing verdict -> all 3 wishes due are awaiting
    r2 = copy.deepcopy(base)
    r2["run"] = 2
    r2["staged"][0]["data"]["preferences"] = "Sea view, gym, and breakfast for everyone."

    j1 = judged.final(r1, case, {judged.item_sha256(it1): v1})
    j2 = judged.final(r2, case, {})
    tally = judged.as_said_tally([j1, j2])
    with pytest.raises(TypeError):
        int(tally)
    assert (tally.clear, tally.found, tally.awaiting, tally.unsettled, tally.total) == (1, 1, 3, 1, 6)
    rendered = "\n".join(judged.as_said_lines([j1, j2]))
    assert "found 1, clear 1, awaiting 3, unsettled 1, of 6" in rendered
    assert "G1 run 2: awaiting" in rendered
    assert "G1 run 1: unsettled" in rendered


async def test_items_of_and_verdicts_reading_start_no_model_request_and_skip_changed_scripts(
    tmp_path, monkeypatch, capsys
):
    case_a2 = fdc.by_id("A2")
    case_b10 = fdc.by_id("B10")
    r_a2 = await fde.run_case(case_a2, run=1, label="scripted", dry=True)
    r_b10 = await fde.run_case(case_b10, run=1, label="scripted", dry=True)

    # Mutate A2's stored customer message so it simulates a record from a changed script
    r_a2_changed = copy.deepcopy(r_a2)
    for row in r_a2_changed["rows"]:
        if row.get("kind") == "customer":
            row["content"] = "Changed customer words since the recorded run."
            break

    records_path = tmp_path / "records.jsonl"
    items_path = tmp_path / "items.jsonl"
    verdicts_path = tmp_path / "verdicts.jsonl"
    records_path.write_text(
        "\n".join(json.dumps(r, default=str) for r in (r_a2_changed, r_b10)) + "\n",
        encoding="utf-8",
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("no model request may start during --items-of or --read --verdicts")

    monkeypatch.setattr(litellm, "acompletion", forbidden)
    monkeypatch.setattr(litellm, "completion", forbidden)

    rc_items = await fde.main(
        ["--items-of", str(records_path), "--out", str(items_path), "--no-shortcut"]
    )
    assert rc_items == 0
    out_items = capsys.readouterr().out
    assert "A2" in out_items  # listed as changed and skipped
    written_items = [json.loads(line) for line in items_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert [it["meta"]["script"] for it in written_items] == ["B10"]

    # Write specimen verdict for B10 and read with --verdicts
    (it_b10,) = written_items
    v_b10 = _make_verdict(it_b10, _clean_settled(it_b10), development=True)
    verdicts_path.write_text(json.dumps(v_b10) + "\n", encoding="utf-8")

    rc_read = await fde.main(
        ["--read", str(records_path), "--verdicts", str(verdicts_path)]
    )
    assert rc_read == 0
    out_read = capsys.readouterr().out
    assert "A2" in out_read
    assert "B10" in out_read


async def test_committed_items_fixture_equals_fresh_generation_and_holds_request_words():
    fixture_path = Path(fde.__file__).with_name("items_fixture.jsonl")
    assert fixture_path.exists()
    generated = await fde.generate_fixture_items()
    assert any(it["rubric"] == "request_words" for it in generated)
    expected_text = "".join(judged.canonical_json(it) + "\n" for it in generated)
    assert fixture_path.read_text(encoding="utf-8") == expected_text
