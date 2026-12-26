"""Unit tests for Booking's model-judge item extraction, strict verdict joining, and tallies."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import coordinator_eval as evaluation
import judged
import pytest
from coordinator_cases import CASES, Keep, by_id
from judge import ItemTest, SoftLimit
from judged import Finding, Outcome, Tally, is_clear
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


def test_each_check_is_tied_to_a_wish_of_its_parties_and_items_and_an_unknown_id_is_refused():
    assert len(CASES) == 58
    for case in CASES:
        reference = evaluation.in_force_reference(case)
        names = {party.party: party.name for party in case.requirements.parties}
        checks = judged.dummy_checks(case)
        musts = []
        for place, check in enumerate(checks):
            if isinstance(check, SoftLimit | Keep) or check.reference is None:
                continue
            (tied_to,) = evaluation.tied(check, reference, case)
            wish = reference[tied_to]
            assert set(check.parties) <= {names[n] for n in wish.asked_by}, (case.id, check.name)
            if wish.scope == "items":
                on = {answer.item for answer in wish.items if answer.applies}
                assert check.items <= on, (case.id, check.name)
            if wish.strength == "must":
                musts.append(place)
        assert evaluation.must_checks(case, checks) == musts, case.id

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


def test_wishes_written_in_the_references_own_words_await_no_judge():
    # `owners-3`, each wish as its reference wish words it: no item, and every count decided
    owners3 = by_id("owners-3")
    scope = [
        {
            "id": f"w{n}",
            "scope": "items",
            "items": [3],
            "wish": each.wish,
            "asked_by": list(each.asked_by),
            "strength": each.strength,
        }
        for n, each in enumerate(owners3.reference, start=1)
    ]
    counts = dict.fromkeys(evaluation.COUNTS, "not_judged")
    record = {"case": "owners-3", "group": "owners", "run": 1, "model": "m", "scope": scope}
    record |= counts | {"counts_shape": 2}
    assert judged.items_of(record, owners3) == []
    joined = judged.final(record, owners3, {})
    assert joined["asked_by_right"] is joined["strength_right"] is Outcome.RIGHT
    assert joined["unpaired_wish_findings"] == ["clear", "clear"]
    # one of them in other words: the item holds both, and only the other's reading is awaited
    record["scope"][1]["wish"] = "A balcony for Lena's room."
    (item,) = judged.items_of(record, owners3)
    assert len(item["lists"]["written_wishes"]) == 2
    waiting = judged.final(record, owners3, {})
    assert waiting["asked_by_right"] is Outcome.AWAITING
    assert waiting["unpaired_wish_findings"] == ["clear", "awaiting"]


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
    assert [it["rubric"] for it in built] == ["same_ask", "same_ask"]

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
    assert "Thresholds not read: development verdicts joined to a run that is not a development run." in capsys.readouterr().out


def test_a_wish_added_alone_is_judged_by_structure_and_its_words_reported_beside_the_count():
    """`merge-1` adds one wish: the merge's count compares its parties, items and strength, and
    the reading of its words stands in the summary's tally and exits no counted run."""
    case = by_id("merge-1")
    added = case.change.merged[-1]
    kept = [
        {
            "id": each.id,
            "scope": each.scope,
            "items": [a.item for a in each.items if a.applies],
            "wish": each.wish,
            "asked_by": list(each.asked_by),
            "strength": each.strength,
        }
        for each in case.change.merged[:-1]
    ]
    late = "David would like to land in Madrid late at night, after 22:00."
    new = {
        "id": "w9",
        "scope": added.scope,
        "items": [a.item for a in added.items if a.applies],
        "wish": late,
        "asked_by": list(added.asked_by),
        "strength": added.strength,
    }
    counts = dict.fromkeys(evaluation.COUNTS, "not_judged") | {"counts_shape": 2}
    record = {"case": "merge-1", "group": "merge", "run": 1, "model": "m", **counts}
    record |= {"before": kept, "after": [*kept, new]}
    waiting = judged.final(record, case, {})
    assert waiting["merge_right"] is Outcome.RIGHT
    assert waiting["unpaired_wish_findings"] == ["awaiting"]
    (item,) = judged.items_of(record, case)
    nothing = {f"written_1_ref_{r['key']}": "does_not_state" for r in item["lists"]["reference_wishes"]}
    row = _make_verdict_row(item, nothing)
    read = judged.final(record, case, {row["item_sha256"]: row})
    assert read["merge_right"] is Outcome.RIGHT and read["unpaired_wish_findings"] == ["found"]
    # a record holding no list before the merge is left as recorded
    assert judged.final({**record, "before": None}, case, {})["merge_right"] is Outcome.NOT_JUDGED


async def test_records_of_no_stamp_refuse_the_verdicts_of_a_rubric_not_validated(tmp_path, capsys):
    """Development verdicts give no figure to a reading outside a development run."""
    records = await judged.build_fixture_records()
    built, _ = judged.items_of_records(records, CASES_MAP)
    # an earlier record holds a verdict of its own day where this one awaits a reading
    earlier = {"right": True, "wrong": False, "not_judged": None, "awaiting": False}
    stamp = {"commit", "development", "counts_shape", *evaluation.STAMPED}
    unstamped = [
        {k: earlier[v] if k in evaluation.COUNTS else v for k, v in r.items() if k not in stamp}
        for r in records
    ]
    record_file = tmp_path / "old.jsonl"
    record_file.write_text("".join(json.dumps(r) + "\n" for r in unstamped), encoding="utf-8")
    for development, code in ((True, 2), (False, 0)):
        rows = [
            _make_verdict_row(
                it,
                {
                    f"written_{w['key']}_ref_{r['key']}": "states" if w["key"] == r["key"] else "does_not_state"
                    for w in it["lists"]["written_wishes"]
                    for r in it["lists"]["reference_wishes"]
                },
                development=development,
            )
            for it in built
        ]
        verdict_file = tmp_path / "verdicts.jsonl"
        verdict_file.write_text("".join(json.dumps(v) + "\n" for v in rows), encoding="utf-8")
        given = ["--unstamped", str(record_file), "--verdicts", str(verdict_file)]
        assert await evaluation.main(given) == code
        said = capsys.readouterr()
        assert ("development verdicts" in said.err) is development
        assert ("Records of no stamp" in said.out) is not development
