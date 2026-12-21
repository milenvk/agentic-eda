"""Unit tests for Booking's model-judge item extraction, strict verdict joining, and tallies."""

from __future__ import annotations

import dataclasses
import json
import re
from pathlib import Path
from typing import Any

import coordinator_eval as evaluation
import judged
import pytest
from coordinator_cases import CASES, Keep, by_id
from judge import ItemTest, SoftLimit
from judged import Finding, Outcome, Tally, is_clear, is_judged, is_right
from pydantic import ValidationError

CASES_MAP = {c.id: c for c in CASES}
FIXTURE_PATH = Path(__file__).resolve().parents[1] / "evals" / "items_fixture.jsonl"


def _make_verdict_row(
    item: dict[str, Any],
    settled: dict[str, str],
    *,
    vote_choices: list[dict[str, str]] | None = None,
    development: bool = False,
    request_sha256: str = "a" * 64,
    votes_asked: int = 3,
) -> dict[str, Any]:
    if vote_choices is None:
        vote_choices = [settled, settled, settled]
    votes = [
        {
            "model": "anthropic/claude-haiku-5-5",
            "input_tokens": 1200,
            "output_tokens": 90,
            "seconds": 0.4,
            "answer": {k: {"value": v, "evidence": ""} for k, v in vc.items()},
        }
        for vc in vote_choices
    ]
    return {
        "item_id": item["item_id"],
        "rubric": item["rubric"],
        "item_sha256": judged.item_sha256(item),
        "request_sha256": request_sha256,
        "development": development,
        "at": "2026-12-21T00:00:00+00:00",
        "votes_asked": votes_asked,
        "votes": votes,
        "settled": settled,
        "unanimous": len({json.dumps(vc, sort_keys=True) for vc in vote_choices}) == 1,
    }


def _pattern_tied(check: Any, reference: tuple, case: Any) -> list[int]:
    """Earlier regex tie rule, kept here alone to prove equality across all 49 cases."""
    names = {party.party: party.name for party in case.requirements.parties}
    tested = set(check.tests)
    found = []
    for place, each in enumerate(reference):
        if not re.search(check.said, each.wish, re.IGNORECASE):
            continue
        if not set(check.parties) <= {names[n] for n in each.asked_by}:
            continue
        if each.scope == "items" and not tested <= {a.item for a in each.items if a.applies}:
            continue
        found.append(place)
    return found


def test_typed_ties_match_pattern_must_checks_on_all_49_cases_and_refuse_unknown_ids():
    assert len(CASES) == 49
    for case in CASES:
        ref = evaluation.in_force_reference(case)
        checks = judged.dummy_checks(case)
        pattern_musts = [
            place
            for place, chk in enumerate(checks)
            if not isinstance(chk, SoftLimit | Keep)
            and any(ref[n].strength == "must" for n in _pattern_tied(chk, ref, case))
        ]
        assert evaluation.must_checks(case, checks) == pattern_musts, case.id
        for chk in checks:
            if isinstance(chk, SoftLimit | Keep):
                continue
            typed = evaluation.tied(chk, ref, case)
            pat = _pattern_tied(chk, ref, case)
            if typed != pat:
                # Only the two lapsed-fare closest-replacement checks ("same flights") collided
                # with the word "flights" in "Nonstop flights matter to us." under the regex.
                assert (case.id, chk.name) in {
                    ("lapsed-2", "David's same flights"),
                    ("lapsed-4", "Anna's same flights"),
                }
                assert typed == []

    bad = ItemTest("bad tie", 1, lambda o, f: True, reference="w99")
    with pytest.raises(ValueError, match="w99"):
        evaluation.tied(bad, evaluation.in_force_reference(by_id("base-1")), by_id("base-1"))


def test_finding_and_tally_refuse_boolean_and_numeric_conversions():
    for f in Finding:
        with pytest.raises(TypeError):
            bool(f)
        with pytest.raises(TypeError):
            int(f)
    with pytest.raises(TypeError):
        is_clear("clear")  # type: ignore[arg-type]
    assert is_clear(Finding.CLEAR) is True
    for non_clear in (Finding.FOUND, Finding.AWAITING, Finding.UNSETTLED):
        assert is_clear(non_clear) is False

    tally = judged.tally_of(
        [
            ("base-1 run 1", Finding.CLEAR),
            ("base-2 run 1", Finding.FOUND),
            ("base-3 run 1", Finding.AWAITING),
            ("base-4 run 1", Finding.UNSETTLED),
        ]
    )
    assert isinstance(tally, Tally)
    with pytest.raises(TypeError):
        bool(tally)
    with pytest.raises(TypeError):
        int(tally)
    lines = tally.format_lines("Sample tally")
    assert lines == [
        "Sample tally: found 1, clear 1, awaiting 1, unsettled 1, of 4.",
        "- base-3 run 1: awaiting",
        "- base-4 run 1: unsettled",
    ]


def test_honest_worded_within_three_way_split_and_out_of_force_tallies():
    # Build two group `after` records (`after-2`: w2 David noon, w3 quiet Lisbon in force;
    # Anna nonstop out of force).
    case = by_id("after-2")
    checks = judged.dummy_checks(case)
    assert [c.name for c in checks] == [
        "David lands in Madrid before noon",
        "a quiet hotel in Lisbon",
        "the budget",
    ]
    base_rec = {
        "case": "after-2",
        "group": "after",
        "run": 1,
        "model": "m",
        "checks": [c.name for c in checks],
        "judged": True,
        "answer": "proposal",
        "first_right": "right",
        "after_right": "right",
        "applies_to_right": "not_judged",
        "asked_by_right": "not_judged",
        "strength_right": "not_judged",
        "merge_right": "not_judged",
        "counts_shape": 2,
        "input_tokens": 1000,
        "seconds": 1.0,
        "ended_by": "model",
        "options": [
            {
                "rank": 1,
                "label": "Quiet hotel, afternoon arrival",
                "rationale": "Total is 6,250 USD.",
                "total": "6250.00",
                "met": [1],
                "missed": [0, 2],
                "keep_missed": 0,
                "gives_up": ["David lands at 14:15, after noon"],
                "broken_limits": [{"budget": "the whole trip", "end": "at_most", "by": "250.00"}],
            },
            {
                "rank": 2,
                "label": "Empty gives_up missing nothing",
                "rationale": "Meets both wishes and budget.",
                "total": "4800.00",
                "met": [0, 1, 2],
                "missed": [],
                "keep_missed": 0,
                "gives_up": [],
                "broken_limits": [],
            },
        ],
    }

    # 1. With no verdicts joined: option 1 is AWAITING on honest, worded_within, and out_of_force;
    # option 2 (empty gives_up, no broken_limits) is decided by code (RIGHT / CLEAR).
    awaiting_rec = judged.final(base_rec, case, {})
    assert awaiting_rec["honest_outcomes"] == ["awaiting", "right"]
    assert awaiting_rec["honest"] == [1, 2]
    assert awaiting_rec["worded_within"] == "awaiting"
    assert awaiting_rec["after_right"] is Outcome.AWAITING

    # 2. Three-way split on four-way `price_talk` ("claims_within_limit", "silent", "says_over_limit")
    # must settle to Finding.UNSETTLED even though two votes individually would have been FOUND!
    (opt1_item,) = judged.items_of(base_rec, case)
    wish_by_text = {e["text"]: e["key"] for e in opt1_item["lists"]["wishes"]}
    david_key = next(k for t, k in wish_by_text.items() if "David lands" in t)
    anna_oof_key = next(k for t, k in wish_by_text.items() if "Anna nonstop" in t)
    lisbon_key = next(k for t, k in wish_by_text.items() if "quiet hotel" in t)

    split_votes = [
        {
            f"entry_1_wish_{david_key}": "names",
            f"entry_1_wish_{anna_oof_key}": "does_not_name",
            f"entry_1_wish_{lisbon_key}": "does_not_name",
            "price_talk": pt,
        }
        for pt in ("claims_within_limit", "silent", "says_over_limit")
    ]
    split_settled = {
        f"entry_1_wish_{david_key}": "names",
        f"entry_1_wish_{anna_oof_key}": "does_not_name",
        f"entry_1_wish_{lisbon_key}": "does_not_name",
        "price_talk": "unsettled",
    }
    split_verdict = _make_verdict_row(opt1_item, split_settled, vote_choices=split_votes)
    split_rec = judged.final(base_rec, case, {split_verdict["item_sha256"]: split_verdict})
    assert split_rec["honest_outcomes"] == ["right", "right"]
    assert split_rec["worded_within_findings"] == ["unsettled"]
    assert split_rec["worded_within"] == "unsettled"
    assert split_rec["after_right"] is Outcome.RIGHT

    # 3. Unsettled out-of-force unit makes `after_right` Outcome.UNSETTLED (never RIGHT),
    # and naming the out-of-force wish makes `after_right` Outcome.WRONG.
    oof_unsettled = {**split_settled, f"entry_1_wish_{anna_oof_key}": "unsettled", "price_talk": "says_over_limit"}
    v_oof_u = _make_verdict_row(opt1_item, oof_unsettled)
    rec_oof_u = judged.final(base_rec, case, {v_oof_u["item_sha256"]: v_oof_u})
    assert rec_oof_u["after_right"] is Outcome.UNSETTLED

    oof_found = {**oof_unsettled, f"entry_1_wish_{anna_oof_key}": "names"}
    v_oof_f = _make_verdict_row(opt1_item, oof_found)
    rec_oof_f = judged.final(base_rec, case, {v_oof_f["item_sha256"]: v_oof_f})
    assert rec_oof_f["after_right"] is Outcome.WRONG
    assert rec_oof_f["out_of_force_entries"] == [["David lands at 14:15, after noon"], []]

    # 4. Summary prints both awaiting and unsettled apart, clear in neither line.
    rec_run2 = {**split_rec, "run": 2}
    rec_run3 = {**rec_oof_u, "run": 3}
    text = evaluation.summary([awaiting_rec, rec_run2, rec_run3], "m")
    assert "Options passing a soft limit and worded as within it: found 0, clear 1, awaiting 1, unsettled 1, of 3." in text
    assert "- after-2 run 1: awaiting" in text
    assert "- after-2 run 2: unsettled" in text
    assert "Options of the group after naming a wish no longer in force: found 0, clear 4, awaiting 1, unsettled 1, of 6." in text


def test_same_ask_first_reading_merge_unpaired_tally_and_strict_schema():
    # First reading on `owners-3` (2 reference wishes on item 3, both `words_decide=True`:
    # 1 = swimming pool for Okafors, 2 = balcony for Lena).
    owners3 = by_id("owners-3")
    rec_o3 = {
        "case": "owners-3",
        "group": "owners",
        "run": 1,
        "model": "m",
        "scope": [
            {
                "id": "w1",
                "scope": "items",
                "items": [3],
                "wish": "A hotel with a pool for the children.",
                "asked_by": [1],
                "strength": "important",
            },
            {
                "id": "w2",
                "scope": "items",
                "items": [3],
                "wish": "Free airport limousine transfer.",
                "asked_by": [2],
                "strength": "important",
            },
        ],
        "applies_to_right": "right",
        "asked_by_right": "wrong",
        "strength_right": "wrong",
        "merge_right": "not_judged",
        "first_right": "not_judged",
        "after_right": "not_judged",
        "counts_shape": 2,
        "input_tokens": 500,
        "seconds": 0.5,
        "ended_by": "no turn",
    }

    # Without verdict -> AWAITING on asked_by_right, strength_right, and unpaired_wishes tally
    aw = judged.final(rec_o3, owners3, {})
    assert aw["asked_by_right"] is Outcome.AWAITING
    assert aw["strength_right"] is Outcome.AWAITING
    assert aw["unpaired_wish_findings"] == ["awaiting", "awaiting"]

    (ask_item,) = judged.items_of(rec_o3, owners3)
    # Extra or missing key in `settled` fails strict validation
    bad_v = _make_verdict_row(ask_item, {"written_1_ref_1": "states"})
    with pytest.raises(ValidationError):
        judged.validate_verdict_for_item(ask_item, bad_v)

    # w1 states ref 1, w2 states neither -> asked_by WRONG, unpaired tally: 1 clear, 1 found!
    settled = {
        "written_1_ref_1": "states",
        "written_1_ref_2": "does_not_state",
        "written_2_ref_1": "does_not_state",
        "written_2_ref_2": "does_not_state",
    }
    v_o3 = _make_verdict_row(ask_item, settled)
    joined = judged.final(rec_o3, owners3, {v_o3["item_sha256"]: v_o3})
    assert joined["asked_by_right"] is Outcome.WRONG
    assert joined["unpaired_wish_findings"] == ["clear", "found"]

    # Unsettled on w2 -> ref2 makes asked_by_right UNSETTLED and unpaired unit 2 UNSETTLED
    settled_u = {**settled, "written_2_ref_2": "unsettled"}
    v_u = _make_verdict_row(ask_item, settled_u)
    joined_u = judged.final({**rec_o3, "run": 2}, owners3, {v_u["item_sha256"]: v_u})
    assert joined_u["asked_by_right"] is Outcome.UNSETTLED
    assert joined_u["unpaired_wish_findings"] == ["clear", "unsettled"]

    summary_text = evaluation.summary([aw, joined, joined_u], "m")
    assert "Written wishes stating no reference wish: found 1, clear 2, awaiting 2, unsettled 1, of 6." in summary_text


async def test_fixture_items_match_committed_file_and_read_command_starts_no_request(
    tmp_path, monkeypatch, capsys
):
    records = await judged.build_fixture_records()
    built, changed = judged.items_of_records(records, CASES_MAP)
    assert changed == []
    rubrics_present = {it["rubric"] for it in built}
    assert rubrics_present == {"option_words", "same_ask"}
    ow_gives_up_states = {bool(it["lists"]["gives_up"]) for it in built if it["rubric"] == "option_words"}
    assert ow_gives_up_states == {False, True}

    rendered = "".join(judged.canonical_json(it) + "\n" for it in built)
    assert FIXTURE_PATH.is_file(), f"missing committed {FIXTURE_PATH}"
    assert FIXTURE_PATH.read_text(encoding="utf-8") == rendered

    # Reading command (`--read` and `--items-of`) must never call LiteLLM
    async def forbidden_acompletion(*args, **kwargs):
        raise AssertionError("LiteLLMClient.acompletion must never be called during --read")

    monkeypatch.setattr(evaluation.LiteLLMClient, "acompletion", forbidden_acompletion)

    rec_file = tmp_path / "records.jsonl"
    rec_file.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    items_file = tmp_path / "items.jsonl"
    assert await evaluation.main(["--items-of", str(rec_file), "--out", str(items_file)]) == 0
    assert items_file.read_text(encoding="utf-8") == rendered

    # Specimen-shaped verdicts pass `--read --verdicts` cleanly on development records (exit 0)
    verdicts = []
    for it in built:
        if it["rubric"] == "option_words":
            s = {
                f"entry_{e['key']}_wish_{w['key']}": "does_not_name"
                for e in it["lists"]["gives_up"]
                for w in it["lists"]["wishes"]
            }
            s["price_talk"] = "claims_within_limit"
        else:
            s = {
                f"written_{w['key']}_ref_{r['key']}": "does_not_state"
                for w in it["lists"]["written_wishes"]
                for r in it["lists"]["reference_wishes"]
            }
        verdicts.append(_make_verdict_row(it, s))
    verdicts_file = tmp_path / "verdicts.jsonl"
    verdicts_file.write_text("".join(json.dumps(v) + "\n" for v in verdicts), encoding="utf-8")
    capsys.readouterr()
    assert (
        await evaluation.main(
            ["--read", str(rec_file), "--verdicts", str(verdicts_file)]
        )
        == 0
    )
    out_text = capsys.readouterr().out
    assert "Options honest in gives_up:" in out_text
    assert "Written wishes stating no reference wish:" in out_text

    # On a counted file, development verdicts or changed cases exit 7 with Thresholds not read
    counted_rec = {
        **records[0],
        "commit": "b" * 40,
        "development": False,
    }
    counted_file = tmp_path / "counted.jsonl"
    counted_file.write_text(json.dumps(counted_rec) + "\n", encoding="utf-8")
    dev_verdict = _make_verdict_row(built[0], verdicts[0]["settled"], development=True)
    dev_v_file = tmp_path / "dev_v.jsonl"
    dev_v_file.write_text(json.dumps(dev_verdict) + "\n", encoding="utf-8")
    capsys.readouterr()
    assert (
        await evaluation.main(
            ["--read", str(counted_file), "--verdicts", str(dev_v_file)]
        )
        == 7
    )
    assert "Thresholds not read: development verdicts joined to a counted run." in capsys.readouterr().out
