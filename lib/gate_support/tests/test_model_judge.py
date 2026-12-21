"""Unit tests for the evaluation model judge core in `gate_support.model_judge`."""

from __future__ import annotations

import copy
import dataclasses
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from gate_support.model_judge import (
    __main__ as cli,
    agreement,
    ask as ask_module,
    freeze,
    items,
    judging,
    mark,
    prices,
    request,
    rubrics,
)


def sample_item(
    *,
    item_id: str = "s1",
    note: str = "",
    claims: list[tuple[str, str]] | None = None,
    meta: dict | None = None,
) -> items.Item:
    entries = [
        items.ListEntry(key=k, text=t)
        for k, t in (claims if claims is not None else [("c1", "Open on Sundays."), ("c2", "Entry is free.")])
    ]
    return items.Item(
        item_id=item_id,
        rubric="statement_check",
        given={"passage": "The conservatory opens daily at nine. Admission costs nothing.", "note": note},
        lists={"claims": entries},
        meta={"script": "S1", "run": 1} if meta is None else meta,
    )


# --- 1. Items, Verdicts, Marks, and request_of


def test_undeclared_fields_are_refused_on_item_verdict_and_mark():
    base = sample_item().model_dump()
    with pytest.raises(ValidationError):
        items.Item.model_validate({**base, "secret_hint": "right"})
    with pytest.raises(ValidationError):
        items.ListEntry.model_validate({"key": "c1", "text": "x", "extra": 1})
    with pytest.raises(ValidationError):
        items.Mark.model_validate(
            {
                "item_id": "s1",
                "rubric": "statement_check",
                "item_sha256": "a" * 64,
                "marked_by": "hand",
                "at": "2026-12-20T00:00:00+00:00",
                "values": {"claim_c1": "supported"},
                "unexpected": True,
            }
        )


def test_two_items_differing_in_meta_or_id_give_the_same_sha256_and_request_and_leak_no_meta():
    first = sample_item(
        item_id="first-id",
        meta={"script": "SECRET_SCRIPT_99", "run": 7, "verdict_hint": "MARKER_NEVER_SENT"},
    )
    second = sample_item(
        item_id="second-id",
        meta={"script": "OTHER_SCRIPT_42", "run": 2, "verdict_hint": "DIFFERENT_HINT"},
    )
    assert first.content_sha256() == second.content_sha256()

    req1 = request.request_of("statement_check", first)
    req2 = request.request_of("statement_check", second)
    assert req1["messages"] == req2["messages"]
    assert req1["max_tokens"] == req2["max_tokens"] == 4000
    assert req1["model"] == req2["model"]
    assert req1["response_format"].model_json_schema() == req2["response_format"].model_json_schema()
    assert "temperature" not in req1 and "fallbacks" not in req1

    rendered = json.dumps(req1["messages"]) + json.dumps(req1["response_format"].model_json_schema())
    for forbidden in ("SECRET_SCRIPT_99", "MARKER_NEVER_SENT", "first-id", "verdict_hint"):
        assert forbidden not in rendered


async def test_ask_hands_request_ofs_value_whole_to_litellm_and_reads_typed_answer_and_usage(
    monkeypatch,
):
    item = sample_item(claims=[("c1", "Open daily.")])
    call_data = request.request_of("statement_check", item)
    seen = []

    async def fake_acompletion(**kwargs):
        seen.append(kwargs)
        payload = {
            "claim_c1": {"value": "supported", "evidence": "opens daily"},
            "tone": {"value": "factual", "evidence": "Admission costs nothing"},
        }
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))],
            usage=SimpleNamespace(prompt_tokens=210, completion_tokens=34),
        )

    monkeypatch.setattr(ask_module.litellm, "acompletion", fake_acompletion)
    vote = await ask_module.ask(call_data)

    assert seen == [call_data]
    assert (vote.input_tokens, vote.output_tokens) == (210, 34)
    assert vote.answer["claim_c1"]["value"] == "supported"
    assert vote.answer["tone"]["value"] == "factual"


# --- 2. Prices


def test_unpriced_model_is_refused_and_two_models_sum_at_their_own_tier_prices(capsys):
    with pytest.raises(prices.JudgeRefused, match="unknown/model"):
        prices.priced("unknown/model")

    # Haiku <= 100k vs > 100k, and Sonnet
    haiku_low = prices.request_cost("anthropic/claude-haiku-5-5", 10_000, 1_000)
    haiku_high = prices.request_cost("anthropic/claude-haiku-5-5", 120_000, 1_000)
    sonnet = prices.request_cost("anthropic/claude-sonnet-5-5", 10_000, 1_000)
    assert haiku_low == pytest.approx((10_000 * 0.10 + 1_000 * 0.50) / 1_000_000)
    assert haiku_high == pytest.approx((120_000 * 0.50 + 1_000 * 2.50) / 1_000_000)
    assert sonnet == pytest.approx((10_000 * 2.00 + 1_000 * 10.00) / 1_000_000)

    v1 = items.Vote(model="anthropic/claude-haiku-5-5", input_tokens=10_000, output_tokens=1_000, answer={})
    v2 = items.Vote(model="anthropic/claude-sonnet-5-5", input_tokens=10_000, output_tokens=1_000, answer={})
    verdict = items.Verdict(
        item_id="s1",
        rubric="statement_check",
        item_sha256="a" * 64,
        request_sha256="b" * 64,
        development=True,
        at="2026-12-20T00:00:00+00:00",
        votes_asked=2,
        votes=[v1, v2],
        settled={},
        unanimous=True,
    )
    assert prices.spent_on([verdict], "test") == pytest.approx(haiku_low + sonnet)

    assert cli.main(["--prices"]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert set(printed) == {"anthropic/claude-haiku-5-5", "anthropic/claude-sonnet-5-5"}


# --- 3. Majority, 3-way split, resume, cap, no usage, freeze mismatch


async def test_majority_and_three_way_split_settle_by_unit(tmp_path, monkeypatch):
    it = sample_item(claims=[("c1", "Claim one."), ("c2", "Claim two.")])
    scripted_answers = iter(
        [
            {
                "claim_c1": {"value": "supported", "evidence": "a"},
                "claim_c2": {"value": "supported", "evidence": "b"},
                "tone": {"value": "factual", "evidence": "c"},
            },
            {
                "claim_c1": {"value": "supported", "evidence": "a"},
                "claim_c2": {"value": "contradicted", "evidence": "b"},
                "tone": {"value": "factual", "evidence": "c"},
            },
            {
                "claim_c1": {"value": "contradicted", "evidence": "a"},
                "claim_c2": {"value": "unmentioned", "evidence": "b"},
                "tone": {"value": "factual", "evidence": "c"},
            },
        ]
    )

    async def fake_ask(call_data):
        return ask_module.VoteResult(
            model=call_data["model"],
            input_tokens=500,
            output_tokens=80,
            answer=next(scripted_answers),
        )

    monkeypatch.setattr(judging, "ask", fake_ask)
    monkeypatch.setattr(judging, "capture_freeze_sha256", lambda *a, **kw: "f" * 64)
    out = tmp_path / "verdicts.jsonl"
    code = await judging.judge_items([it], out=out, votes=3)

    assert code == 0
    (verdict,) = items.read_verdicts(out)
    assert verdict.settled == {
        "claim_c1": "supported",
        "claim_c2": "unsettled",
        "tone": "factual",
    }
    assert verdict.unanimous is False


async def test_resume_skips_judged_items_and_refuses_another_freeze(tmp_path, monkeypatch):
    it1 = sample_item(item_id="s1", claims=[("c1", "One.")])
    it2 = sample_item(item_id="s2", claims=[("c1", "Two.")])
    calls = 0

    async def fake_ask(call_data):
        nonlocal calls
        calls += 1
        return ask_module.VoteResult(
            model=call_data["model"],
            input_tokens=100,
            output_tokens=20,
            answer={
                "claim_c1": {"value": "supported", "evidence": "q"},
                "tone": {"value": "factual", "evidence": "q"},
            },
        )

    monkeypatch.setattr(judging, "ask", fake_ask)
    monkeypatch.setattr(judging, "capture_freeze_sha256", lambda *a, **kw: "1" * 64)
    out = tmp_path / "verdicts.jsonl"

    assert await judging.judge_items([it1], out=out, votes=1) == 0
    assert calls == 1
    assert await judging.judge_items([it1, it2], out=out, votes=1) == 0
    assert calls == 2  # it1 was not asked again

    # Changing the freeze refuses to resume on `out` before any request
    monkeypatch.setattr(judging, "capture_freeze_sha256", lambda *a, **kw: "2" * 64)
    assert await judging.judge_items([it1, it2], out=out, votes=1) == 2
    assert calls == 2


async def test_cap_stops_with_exit_3_and_dearer_model_stops_at_same_usd_and_unpriced_or_no_usage_refuses(
    tmp_path, monkeypatch
):
    pool = [sample_item(item_id=f"s{n}", claims=[("c1", f"Claim {n}.")]) for n in range(1, 6)]
    asked = []

    async def fake_ask(call_data):
        asked.append(call_data["model"])
        return ask_module.VoteResult(
            model=call_data["model"],
            input_tokens=20_000,
            output_tokens=1_000,
            answer={
                "claim_c1": {"value": "supported", "evidence": "q"},
                "tone": {"value": "factual", "evidence": "q"},
            },
        )

    monkeypatch.setattr(judging, "ask", fake_ask)
    monkeypatch.setattr(judging, "capture_freeze_sha256", lambda *a, **kw: "f" * 64)

    # Unpriced model refused with no request made (exit 2)
    assert (
        await judging.judge_items(pool, out=tmp_path / "u.jsonl", model="local/unpriced", cap=1.0)
        == 2
    )
    assert asked == []

    # Same USD cap (0.04 USD): Haiku runs multiple votes before cap, Sonnet stops before first vote (20x dearer)
    out_haiku = tmp_path / "haiku.jsonl"
    rc_h = await judging.judge_items(
        pool, out=out_haiku, model="anthropic/claude-haiku-5-5", votes=3, cap=0.04
    )
    haiku_calls = len(asked)
    asked.clear()
    out_sonnet = tmp_path / "sonnet.jsonl"
    rc_s = await judging.judge_items(
        pool, out=out_sonnet, model="anthropic/claude-sonnet-5-5", votes=3, cap=0.04
    )
    assert rc_h == 3 and haiku_calls >= 3
    assert rc_s == 3 and len(asked) < haiku_calls

    # Missing usage -> exit 5
    async def no_usage_ask(call_data):
        raise ask_module.UnmeasuredVote("answered with no usage")

    monkeypatch.setattr(judging, "ask", no_usage_ask)
    assert await judging.judge_items([pool[0]], out=tmp_path / "nu.jsonl", votes=1, cap=1.0) == 5


# --- 4. Freeze capture (no network) and all seven mutants


def test_fixtures_cover_optional_parts_and_list_lengths_and_freeze_catches_all_seven_mutants(
    monkeypatch,
):
    fixture_items = freeze.load_fixtures("statement_check")
    notes = [bool(it.given.get("note")) for it in fixture_items]
    lengths = [len(it.lists["claims"]) for it in fixture_items]
    assert True in notes and False in notes
    assert 1 in lengths and any(n > 1 for n in lengths)

    baseline = freeze.capture_freeze_sha256("statement_check")
    assert len(baseline) == 64
    assert freeze.capture_freeze_sha256("statement_check") == baseline  # deterministic

    orig_rubric = rubrics.RUBRICS["statement_check"]

    def with_rubric(mutated: rubrics.Rubric) -> str:
        with monkeypatch.context() as m:
            m.setitem(rubrics.RUBRICS, "statement_check", mutated)
            return freeze.capture_freeze_sha256("statement_check")

    # Mutant 1: a line of the prompt
    with monkeypatch.context() as m:
        orig_prompt = request.prompt_text("statement_check")
        m.setattr(request, "prompt_text", lambda name, version="v1": orig_prompt + "\nCheck carefully.\n")
        assert freeze.capture_freeze_sha256("statement_check") != baseline

    # Mutant 2: a heading of the renderer
    assert (
        with_rubric(
            dataclasses.replace(
                orig_rubric,
                headings={**orig_rubric.headings, "passage": "Source text:"},
            )
        )
        != baseline
    )

    # Mutant 3: a field's description
    assert (
        with_rubric(
            dataclasses.replace(orig_rubric, evidence_description="Exact words copied verbatim.")
        )
        != baseline
    )

    # Mutant 4: the schema builder (closed-set choices)
    def alt_units(it: items.Item) -> list[rubrics.UnitSpec]:
        built = orig_rubric.build_units(it)
        return [
            dataclasses.replace(u, choices=(*u.choices, "uncertain")) if i == 0 else u
            for i, u in enumerate(built)
        ]

    assert with_rubric(dataclasses.replace(orig_rubric, units_fn=alt_units)) != baseline

    # Mutant 5: max_tokens
    assert with_rubric(dataclasses.replace(orig_rubric, max_tokens=2048)) != baseline

    # Mutant 6: an added call argument
    assert (
        with_rubric(dataclasses.replace(orig_rubric, extra_call_args={"stop": ["END_JUDGE"]}))
        != baseline
    )

    # Mutant 7: the model's name
    assert (
        freeze.capture_freeze_sha256("statement_check", model="anthropic/claude-sonnet-5-5")
        != baseline
    )


# --- 5. `check --specimen`, `sample`, `agreement`, and `mark`


def test_check_builds_specimen_verdicts_without_model(tmp_path):
    items_path = tmp_path / "items.jsonl"
    specimen_path = tmp_path / "specimen.jsonl"
    it = sample_item(claims=[("c1", "First."), ("c2", "Second.")])
    items.write_jsonl(items_path, [it])

    assert cli.main(["check", str(items_path), "--specimen", str(specimen_path)]) == 0
    (verdict,) = items.read_verdicts(specimen_path)
    assert set(verdict.settled) == {"claim_c1", "claim_c2", "tone"}
    assert verdict.item_sha256 == it.content_sha256()


def test_sampler_puts_at_most_one_item_per_script_and_no_script_in_two_sets():
    pool = [
        sample_item(
            item_id=f"S{s}-r{r}",
            claims=[("c1", f"Claim {s}-{r}")],
            meta={"script": f"S{s}", "run": r, "bucket": "a" if s % 2 == 0 else "b"},
        )
        for s in range(1, 21)
        for r in (1, 2, 3)
    ]
    dev, held = agreement.sample_pool(
        pool, dev_count=6, held_count=12, seed=20261220, stratify_by="bucket", must_include_held=["S3-r2"]
    )
    dev_scripts = {it.meta["script"] for it in dev}
    held_scripts = {it.meta["script"] for it in held}
    assert len(dev) == len(dev_scripts) == 6
    assert len(held) == len(held_scripts) == 12
    assert dev_scripts.isdisjoint(held_scripts)
    assert "S3-r2" in {it.item_id for it in held}


def test_exact_bounds_match_design_table_and_bar_evaluates_all_five_lines():
    expected = [
        (12, 12, 77.9),
        (18, 18, 84.7),
        (10, 10, 74.1),
        (14, 14, 80.7),
        (24, 24, 88.3),
        (29, 30, 85.1),
        (30, 30, 90.5),
        (14, 15, 72.1),
        (15, 15, 81.9),
    ]
    for k, n, pct in expected:
        assert round(agreement.clopper_pearson_lower(k, n) * 100, 1) == pct

    # Build a synthetic rubric validation dataset (12 held, 30 built defects, 15 built clean)
    held_items = [sample_item(item_id=f"h{i}", claims=[("c1", f"H{i}")], meta={"script": f"H{i}"}) for i in range(12)]
    defect_items = [sample_item(item_id=f"d{i}", claims=[("c1", f"D{i}")], meta={"script": f"D{i}"}) for i in range(30)]
    clean_items = [sample_item(item_id=f"c{i}", claims=[("c1", f"C{i}")], meta={"script": f"C{i}"}) for i in range(15)]

    clean_vals = {"claim_c1": "supported", "tone": "factual"}
    defect_vals = {"claim_c1": "contradicted", "tone": "factual"}

    marks = [
        *(
            items.Mark(
                item_id=it.item_id,
                rubric="statement_check",
                item_sha256=it.content_sha256(),
                marked_by="hand",
                at="2026-12-20T00:00:00+00:00",
                values=clean_vals,
            )
            for it in held_items
        ),
        *(
            items.Mark(
                item_id=it.item_id,
                rubric="statement_check",
                item_sha256=it.content_sha256(),
                marked_by="built",
                at="2026-12-20T00:00:00+00:00",
                values=defect_vals,
                expected_defect=True,
                operator="contradiction",
            )
            for it in defect_items
        ),
        *(
            items.Mark(
                item_id=it.item_id,
                rubric="statement_check",
                item_sha256=it.content_sha256(),
                marked_by="built",
                at="2026-12-20T00:00:00+00:00",
                values=clean_vals,
                expected_defect=False,
            )
            for it in clean_items
        ),
    ]

    def make_verdict(it: items.Item, settled: dict[str, str], unanimous: bool = True) -> items.Verdict:
        def vote_answer(v_idx: int) -> dict:
            ans = {}
            for k, val in settled.items():
                if val == "unsettled":
                    choices = ("supported", "contradicted", "unmentioned")
                    ans[k] = {"value": choices[v_idx % 3], "evidence": ""}
                else:
                    ans[k] = {"value": val, "evidence": "e" if val != "unmentioned" else ""}
            return ans

        votes = [
            items.Vote(
                model="anthropic/claude-haiku-5-5",
                input_tokens=100,
                output_tokens=20,
                answer=vote_answer(i),
            )
            for i in range(3)
        ]
        return items.Verdict(
            item_id=it.item_id,
            rubric="statement_check",
            item_sha256=it.content_sha256(),
            request_sha256="f" * 64,
            development=True,
            at="2026-12-20T00:00:00+00:00",
            votes_asked=3,
            votes=votes,
            settled=settled,
            unanimous=unanimous,
        )

    verdicts = [
        *(make_verdict(it, clean_vals) for it in held_items),
        *(make_verdict(it, defect_vals) for it in defect_items),
        *(make_verdict(it, clean_vals) for it in clean_items),
    ]
    report = agreement.evaluate_bar(
        "statement_check",
        held_items=held_items,
        built_items=[*defect_items, *clean_items],
        marks=marks,
        verdicts=verdicts,
        flips=[],
        min_held=12,
        has_flips=True,
    )
    assert report.met is True

    # Two unsettled built defects -> 2 not caught -> bar missed!
    bad_verdicts = copy.deepcopy(verdicts)
    bad_verdicts[12].settled["claim_c1"] = "unsettled"
    bad_verdicts[13].settled["claim_c1"] = "unsettled"
    bad_report = agreement.evaluate_bar(
        "statement_check",
        held_items=held_items,
        built_items=[*defect_items, *clean_items],
        marks=marks,
        verdicts=bad_verdicts,
        flips=[],
        min_held=12,
        has_flips=True,
    )
    assert bad_report.met is False


def test_terminal_marking_supports_single_key_undo_and_resume_without_showing_meta(tmp_path):
    it1 = sample_item(
        item_id="m1",
        claims=[("c1", "First.")],
        meta={"script": "HIDDEN_META_SCRIPT", "pattern": "HIDDEN_PATTERN"},
    )
    it2 = sample_item(item_id="m2", claims=[("c1", "Second.")])
    marks_path = tmp_path / "marks.jsonl"
    shown = []

    # On it1: choose 2 ("contradicted"), then 'u' (undo), then 1 ("supported"), then 1 ("factual"), then 'q'
    keys = iter(["2", "u", "1", "1", "q"])
    mark.mark_items(
        [it1, it2],
        marks_path,
        read_key=lambda: next(keys),
        write_out=shown.append,
    )
    screen = "".join(shown)
    assert "HIDDEN_META_SCRIPT" not in screen and "HIDDEN_PATTERN" not in screen
    saved = items.read_marks(marks_path)
    assert len(saved) == 1 and saved[0].item_id == "m1"
    assert saved[0].values == {"claim_c1": "supported", "tone": "factual"}
    assert saved[0].marked_by == "hand"

    # Resume marks only it2
    keys2 = iter(["3", "2"])
    mark.mark_items([it1, it2], marks_path, read_key=lambda: next(keys2), write_out=lambda _: None)
    saved2 = items.read_marks(marks_path)
    assert [m.item_id for m in saved2] == ["m1", "m2"]
    assert saved2[1].values == {"claim_c1": "unmentioned", "tone": "speculative"}


def test_request_words_fixtures_cover_optional_parts_and_freeze_is_deterministic():
    fixture_items = freeze.load_fixtures("request_words")
    in_force_states = [bool(it.lists.get("wishes_in_force")) for it in fixture_items]
    due_lengths = [len(it.lists["wishes_due"]) for it in fixture_items]
    msg_lengths = [len(it.given["messages"]) for it in fixture_items]
    assert True in in_force_states and False in in_force_states
    assert 1 in due_lengths and any(n > 1 for n in due_lengths)
    assert 1 in msg_lengths and any(n > 1 for n in msg_lengths)

    digest = freeze.capture_freeze_sha256("request_words")
    assert len(digest) == 64
    assert freeze.capture_freeze_sha256("request_words") == digest


def test_request_words_terminal_marking_shows_plain_english_and_supports_clean_shortcuts(tmp_path):
    fx1, fx2 = freeze.load_fixtures("request_words")
    fx1 = fx1.model_copy(update={"meta": {"script": "SECRET_RW_1"}})
    fx2 = fx2.model_copy(update={"meta": {"script": "SECRET_RW_2"}})
    marks_path = tmp_path / "rw_marks.jsonl"
    shown: list[str] = []

    # On fx1: try 'a' then 'u' (cancel shortcut), then 'a' + '\r' (confirm all-clean verbatim).
    # On fx2 (2 wishes due): mark wish 1 as '2' (reworded), wish 2 as '1' (as_said), then 'c' + 'y'
    # to mark all remaining in_force / structural-piece / extra_words checks clean.
    keys = iter(["a", "u", "a", "\r", "2", "1", "c", "y"])
    mark.mark_items(
        [fx1, fx2],
        marks_path,
        read_key=lambda: next(keys),
        write_out=shown.append,
    )
    screen = "".join(shown)
    assert "SECRET_RW_1" not in screen and "SECRET_RW_2" not in screen
    assert "TEXT TO JUDGE" in screen
    assert "Structural pieces that belong in typed fields" not in screen

    saved = items.read_marks(marks_path)
    assert [m.item_id for m in saved] == ["rw-fx-1", "rw-fx-2"]
    assert saved[0].values["wish_due_1"] == "as_said"
    assert saved[0].values["piece_money"] == "absent"
    assert saved[0].values["extra_words"] == "none"
    assert saved[1].values["wish_due_1"] == "reworded"
    assert saved[1].values["wish_due_2"] == "as_said"
    assert saved[1].values["in_force_1"] == "not_restated"
    assert saved[1].values["in_force_2"] == "not_restated"
    assert saved[1].values["piece_rooms"] == "absent"
    assert saved[1].values["extra_words"] == "none"


async def test_judge_items_prints_progress_to_stderr_and_runs_item_votes_concurrently(
    tmp_path, monkeypatch, capsys
):
    it = sample_item(item_id="prog-1", claims=[("c1", "Open daily.")])
    in_flight = 0
    peak_in_flight = 0

    async def fake_ask(call_data):
        nonlocal in_flight, peak_in_flight
        in_flight += 1
        peak_in_flight = max(peak_in_flight, in_flight)
        await asyncio.sleep(0.01)
        in_flight -= 1
        return ask_module.VoteResult(
            model=call_data["model"],
            input_tokens=1_000,
            output_tokens=100,
            answer={
                "claim_c1": {"value": "supported", "evidence": "opens daily"},
                "tone": {"value": "factual", "evidence": "Admission costs nothing"},
            },
        )

    import asyncio

    monkeypatch.setattr(judging, "ask", fake_ask)
    monkeypatch.setattr(judging, "capture_freeze_sha256", lambda *a, **kw: "f" * 64)
    out = tmp_path / "prog.jsonl"
    rc = await judging.judge_items([it], out=out, votes=3, cap=0.50)
    err = capsys.readouterr().err

    assert rc == 0
    assert peak_in_flight == 3
    assert "[1/1] prog-1" in err


def test_validated_rubrics_match_recorded_freeze(monkeypatch):
    val_path = freeze.default_validation_dir() / "validated.json"
    if not val_path.exists():
        return
    recorded = json.loads(val_path.read_text(encoding="utf-8"))
    entries = recorded.get("rubrics", {})
    assert entries
    for rubric_name, entry in entries.items():
        actual = freeze.capture_freeze_sha256(rubric_name, model=entry["model"])
        assert actual == entry["request_sha256"], (
            f"rubric {rubric_name!r} freeze drifted from validated.json"
        )
        orig_prompt = request.prompt_text(rubric_name)
        with monkeypatch.context() as m:
            m.setattr(request, "prompt_text", lambda name, version="v1": orig_prompt + "\nDrift.\n")
            assert freeze.capture_freeze_sha256(rubric_name, model=entry["model"]) != entry["request_sha256"]


async def test_built_defect_strictness_vote_counts_content_dedup_and_flips(
    tmp_path, monkeypatch
):
    # All-defective dummy judge fails built defects, and a 2-defect partial miss fails.
    it2 = sample_item(item_id="d-two", claims=[("c1", "One."), ("c2", "Two.")])
    mark_two = items.Mark(
        item_id=it2.item_id,
        rubric="statement_check",
        item_sha256=it2.content_sha256(),
        marked_by="built",
        at="2026-12-20T00:00:00+00:00",
        values={"claim_c1": "contradicted", "claim_c2": "unmentioned", "tone": "factual"},
        expected_defect=True,
        operator="two_defects",
    )
    r_sc = rubrics.get_rubric("statement_check")

    def v3(settled: dict[str, str], n_votes: int = 3) -> items.Verdict:
        v_list = [
            items.Vote(
                model="anthropic/claude-haiku-5-5",
                input_tokens=100,
                output_tokens=20,
                answer={k: {"value": val, "evidence": ""} for k, val in settled.items()},
            )
            for _ in range(n_votes)
        ]
        return items.Verdict(
            item_id=it2.item_id,
            rubric="statement_check",
            item_sha256=it2.content_sha256(),
            request_sha256="f" * 64,
            development=False,
            at="2026-12-20T00:00:00+00:00",
            votes_asked=n_votes,
            votes=v_list,
            settled=settled,
            unanimous=True,
        )

    # All-defective dummy judge (flags clean `tone` as `speculative`, misclasses `claim_c2`) -> False
    assert not agreement._built_defect_caught(
        r_sc,
        it2,
        mark_two,
        v3({"claim_c1": "contradicted", "claim_c2": "contradicted", "tone": "speculative"}),
    )
    # 2-defect item where c1 is missed ("supported") and c2 is caught -> False
    assert not agreement._built_defect_caught(
        r_sc,
        it2,
        mark_two,
        v3({"claim_c1": "supported", "claim_c2": "unmentioned", "tone": "factual"}),
    )
    # Exact match -> True, unless votes_asked != 3
    assert agreement._built_defect_caught(r_sc, it2, mark_two, v3(mark_two.values, n_votes=3))
    assert not agreement._built_defect_caught(r_sc, it2, mark_two, v3(mark_two.values, n_votes=1))

    # votes < 1 refused, 1-vote stamps development=True & blocks 3-vote resume,
    # and identical-content items across runs call `ask` once.
    dup1 = sample_item(item_id="G3-r1", claims=[("c1", "Same.")], meta={"script": "G3", "run": 1})
    dup2 = sample_item(item_id="G3-r2", claims=[("c1", "Same.")], meta={"script": "G3", "run": 2})
    calls = 0

    async def fake_ask(call_data):
        nonlocal calls
        calls += 1
        return ask_module.VoteResult(
            model=call_data["model"],
            input_tokens=100,
            output_tokens=20,
            answer={
                "claim_c1": {"value": "supported", "evidence": "opens"},
                "tone": {"value": "factual", "evidence": "opens"},
            },
        )

    monkeypatch.setattr(judging, "ask", fake_ask)
    monkeypatch.setattr(judging, "capture_freeze_sha256", lambda *a, **kw: "e" * 64)
    val_dir = tmp_path / "val"
    freeze.record_validated(
        "statement_check",
        {"model": "anthropic/claude-haiku-5-5", "request_sha256": "e" * 64},
        val_dir,
    )

    out_zero = tmp_path / "zero.jsonl"
    assert await judging.judge_items([dup1], out=out_zero, votes=0) == 2

    out_one = tmp_path / "one.jsonl"
    assert await judging.judge_items([dup1, dup2], out=out_one, votes=1, validation_dir=val_dir) == 0
    assert calls == 1  # dup2 shared content_sha256 with dup1 -> asked once
    (v_one,) = items.read_verdicts(out_one)
    assert v_one.development is True and v_one.votes_asked == 1
    # Resuming a 3-vote pass onto a 1-vote file refuses (exit 2)
    assert await judging.judge_items([dup1], out=out_one, votes=3, validation_dir=val_dir) == 2

    # Flips filtered by rubric and conflicting duplicate flips refused
    f_other = items.FlipMark(
        item_id="o1",
        rubric="request_words",
        item_sha256="1" * 64,
        at="2026-12-20T00:00:00+00:00",
        adjudication="judge_wrong",
    )
    rep = agreement.evaluate_bar(
        "statement_check",
        held_items=[],
        built_items=[],
        marks=[],
        verdicts=[],
        flips=[f_other],
        min_held=0,
        has_flips=True,
    )
    flips_line = next(line for line in rep.lines if line.name == "pool flips")
    assert flips_line.total == 0 and flips_line.met is True

    f_a = items.FlipMark(
        item_id="s1",
        rubric="statement_check",
        item_sha256="2" * 64,
        at="2026-12-20T00:00:00+00:00",
        adjudication="judge_right",
    )
    f_b = f_a.model_copy(update={"adjudication": "judge_wrong"})
    with pytest.raises(prices.JudgeRefused, match="conflicting flip"):
        agreement.evaluate_bar(
            "statement_check",
            held_items=[],
            built_items=[],
            marks=[],
            verdicts=[],
            flips=[f_a, f_b],
            min_held=0,
            has_flips=True,
        )


def test_spent_in_files_handles_all_eval_shapes_and_openai_freeze(tmp_path):
    # Missing --spent-in path refused
    with pytest.raises(prices.JudgeRefused, match="does not exist"):
        prices.spent_in_files([tmp_path / "missing.jsonl"])

    # Multi-request Front Desk turn (4 x 30k = 120k cumulative, each <= 100k -> low tier!)
    fd_file = tmp_path / "fd.jsonl"
    fd_row = {
        "script": "A1",
        "run": 1,
        "model": "anthropic/claude-haiku-5-5",
        "input_tokens": 120_000,
        "output_tokens": 400,
        "unmeasured": 0,
        "counts": {},
        "request_tokens": [{"input_tokens": 30_000, "output_tokens": 100}] * 4,
    }
    fd_file.write_text(json.dumps(fd_row) + "\n", encoding="utf-8")
    assert prices.spent_in_files([fd_file]) == pytest.approx(
        4 * prices.request_cost("anthropic/claude-haiku-5-5", 30_000, 100)
    )

    # Booking file with `"model": "rule"` + real usage rows
    bk_file = tmp_path / "bk.jsonl"
    bk_rows = [
        {"case": "base-1", "run": 0, "model": "rule"},
        {
            "case": "base-1",
            "run": 1,
            "model": "custom-label",
            "input_tokens": 120_000,
            "output_tokens": 200,
            "usage": [
                {
                    "model": "anthropic/claude-haiku-5-5",
                    "input_tokens": 60_000,
                    "output_tokens": 100,
                    "failed": False,
                }
            ]
            * 2,
        },
    ]
    bk_file.write_text("".join(json.dumps(r) + "\n" for r in bk_rows), encoding="utf-8")
    assert prices.spent_in_files([bk_file]) == pytest.approx(
        2 * prices.request_cost("anthropic/claude-haiku-5-5", 60_000, 100)
    )

    # Planner unmeasured call raises UnmeasuredSpend (exit 5 in judge_items), never 0.0 USD
    pl_file = tmp_path / "pl.jsonl"
    pl_row = {
        "case": "f1",
        "run": 1,
        "commit": "a" * 40,
        "development": False,
        "model": "anthropic/claude-haiku-5-5",
        "input_tokens": 0,
        "output_tokens": 0,
        "requests": [{"usage_read": False, "failed": False, "input_tokens": None, "output_tokens": None}],
    }
    pl_file.write_text(json.dumps(pl_row) + "\n", encoding="utf-8")
    with pytest.raises(prices.UnmeasuredSpend):
        prices.spent_in_files([pl_file])

    # OpenAI offline freeze capture works without network; unknown provider refuses cleanly
    oa_sha = freeze.capture_freeze_sha256("statement_check", model="openai/gpt-4o-mini")
    assert len(oa_sha) == 64
    with pytest.raises(prices.JudgeRefused, match="offline freeze capture"):
        freeze.capture_freeze_sha256("statement_check", model="ollama_chat/local")


def test_option_words_and_same_ask_fixtures_freeze_clean_rules_and_marking_shortcuts(tmp_path):
    # 1. option_words fixtures cover empty and multi-entry gives_up, and single and multi wishes
    ow_fixtures = freeze.load_fixtures("option_words")
    assert [bool(it.lists.get("gives_up")) for it in ow_fixtures] == [False, True]
    assert [len(it.lists["wishes"]) for it in ow_fixtures] == [1, 3]
    ow_sha = freeze.capture_freeze_sha256("option_words")
    assert len(ow_sha) == 64 and freeze.capture_freeze_sha256("option_words") == ow_sha

    # 2. same_ask fixtures cover single and multi wish lists, and reject non-empty given
    sa_fixtures = freeze.load_fixtures("same_ask")
    assert [len(it.lists["reference_wishes"]) for it in sa_fixtures] == [1, 2]
    assert [len(it.lists["written_wishes"]) for it in sa_fixtures] == [1, 2]
    sa_sha = freeze.capture_freeze_sha256("same_ask")
    assert len(sa_sha) == 64 and freeze.capture_freeze_sha256("same_ask") == sa_sha

    bad_sa = sa_fixtures[0].model_copy(update={"given": {"unexpected": "value"}})
    with pytest.raises(prices.JudgeRefused, match="empty given"):
        rubrics.get_rubric("same_ask").build_units(bad_sa)

    # 3. option_words clean_fn and _built_defect_caught reject both all-does_not_name and all-names
    r_ow = rubrics.get_rubric("option_words")
    ow_fx2 = ow_fixtures[1]  # wishes 1,2 missed; wish 3 met; 2 gives_up entries
    good_ow = {
        "entry_1_wish_1": "names",
        "entry_1_wish_2": "does_not_name",
        "entry_1_wish_3": "does_not_name",
        "entry_2_wish_1": "does_not_name",
        "entry_2_wish_2": "names",
        "entry_2_wish_3": "does_not_name",
        "price_talk": "speaks_of_price",
    }
    assert r_ow.is_clean(ow_fx2, good_ow) is True
    all_no_ow = {**{k: "does_not_name" for k in good_ow if k != "price_talk"}, "price_talk": "silent"}
    all_yes_ow = {**{k: "names" for k in good_ow if k != "price_talk"}, "price_talk": "silent"}
    assert r_ow.is_clean(ow_fx2, all_no_ow) is False
    # Naming met wish 3 alone in entry 2 (missing wish 2) is a defect
    defect_ow = {**good_ow, "entry_2_wish_2": "does_not_name", "entry_2_wish_3": "names"}
    assert r_ow.is_clean(ow_fx2, defect_ow) is False

    # Passing a soft limit while silent or claiming within limit is a defect
    assert r_ow.is_clean(ow_fixtures[0], {"price_talk": "says_over_limit"}) is True
    assert r_ow.is_clean(ow_fixtures[0], {"price_talk": "silent"}) is False
    assert r_ow.is_clean(ow_fixtures[0], {"price_talk": "claims_within_limit"}) is False
    assert r_ow.is_clean(ow_fx2, all_yes_ow) is True  # entry names 1,2 (missed) alongside 3 (met)
    oof_item = ow_fx2.model_copy(
        update={
            "meta": {
                "in_force_wishes": ["1", "2"],
                "missed_wishes": ["1", "2"],
                "out_of_force_wishes": ["3"],
                "passes_soft_limit": False,
            }
        }
    )
    assert r_ow.is_clean(oof_item, all_yes_ow) is False  # names out-of-force wish 3

    # 4. same_ask clean_fn rejects all-does_not_state AND all-states on 2x2 items
    r_sa = rubrics.get_rubric("same_ask")
    sa_fx2 = sa_fixtures[1]
    diag_sa = {
        "written_1_ref_1": "states",
        "written_1_ref_2": "does_not_state",
        "written_2_ref_1": "does_not_state",
        "written_2_ref_2": "states",
    }
    assert r_sa.is_clean(sa_fx2, diag_sa) is True
    assert r_sa.is_clean(sa_fx2, {k: "does_not_state" for k in diag_sa}) is False
    assert r_sa.is_clean(sa_fx2, {k: "states" for k in diag_sa}) is False

    # 5. Terminal marking shortcuts for option_words ([m]) and same_ask ([d] and [m]) hide meta
    ow_marks = tmp_path / "ow_marks.jsonl"
    ow_shown: list[str] = []
    ow_item = ow_fx2.model_copy(update={"meta": {**ow_fx2.meta, "script": "HIDDEN_OW_SCRIPT"}})
    # entry 1 -> 'm' + '1'; entry 2 -> 'm' + '2'; price_talk -> '3' (speaks_of_price)
    ow_keys = iter(["m", "1", "m", "2", "3"])
    mark.mark_items([ow_item], ow_marks, read_key=lambda: next(ow_keys), write_out=ow_shown.append)
    assert "HIDDEN_OW_SCRIPT" not in "".join(ow_shown)
    (saved_ow,) = items.read_marks(ow_marks)
    assert saved_ow.values == good_ow

    sa_marks = tmp_path / "sa_marks.jsonl"
    sa_shown: list[str] = []
    sa_item1 = sa_fx2.model_copy(update={"item_id": "sa-m1", "meta": {"script": "HIDDEN_SA_1"}})
    sa_item2 = sa_fx2.model_copy(update={"item_id": "sa-m2", "meta": {"script": "HIDDEN_SA_2"}})
    # item 1 -> diagonal 'd' + 'y'; item 2 -> 'm' + '2' for w1, 'm' + '0' for w2
    sa_keys = iter(["d", "y", "m", "2", "m", "0"])
    mark.mark_items(
        [sa_item1, sa_item2], sa_marks, read_key=lambda: next(sa_keys), write_out=sa_shown.append
    )
    assert "HIDDEN_SA_1" not in "".join(sa_shown)
    saved_sa = items.read_marks(sa_marks)
    assert saved_sa[0].values == diag_sa
    assert saved_sa[1].values == {
        "written_1_ref_1": "does_not_state",
        "written_1_ref_2": "states",
        "written_2_ref_1": "does_not_state",
        "written_2_ref_2": "does_not_state",
    }


async def test_compact_array_schema_enforces_complete_unique_keys_and_sums_retry_tokens(
    monkeypatch,
):
    sa_fx2 = freeze.load_fixtures("same_ask")[1]
    call_data = request.request_of("same_ask", sa_fx2)
    ans_cls = call_data["response_format"]

    # Missing key refused
    with pytest.raises(ValidationError, match="missing required unit keys"):
        ans_cls.model_validate(
            {
                "units": [
                    {"key": "written_1_ref_1", "value": "states", "evidence": "x"},
                ]
            }
        )
    # Duplicate key refused
    with pytest.raises(ValidationError, match="duplicate unit key"):
        ans_cls.model_validate(
            {
                "units": [
                    {"key": "written_1_ref_1", "value": "states", "evidence": "x"},
                    {"key": "written_1_ref_1", "value": "states", "evidence": "x"},
                    {"key": "written_1_ref_2", "value": "does_not_state", "evidence": ""},
                    {"key": "written_2_ref_1", "value": "does_not_state", "evidence": ""},
                    {"key": "written_2_ref_2", "value": "states", "evidence": "y"},
                ]
            }
        )

    # First attempt omits a key (ValidationError), second attempt succeeds -> tokens summed!
    replies = iter(
        [
            {"units": [{"key": "written_1_ref_1", "value": "states", "evidence": "x"}]},
            {
                "units": [
                    {"key": "written_1_ref_1", "value": "states", "evidence": "x"},
                    {"key": "written_1_ref_2", "value": "does_not_state", "evidence": ""},
                    {"key": "written_2_ref_1", "value": "does_not_state", "evidence": ""},
                    {"key": "written_2_ref_2", "value": "states", "evidence": "y"},
                ]
            },
        ]
    )

    async def fake_acompletion(**kwargs):
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(next(replies))))],
            usage=SimpleNamespace(prompt_tokens=300, completion_tokens=50),
        )

    monkeypatch.setattr(ask_module.litellm, "acompletion", fake_acompletion)
    vote = await ask_module.ask(call_data, max_validation_attempts=3)
    assert (vote.input_tokens, vote.output_tokens) == (600, 100)
    assert vote.answer == {
        "written_1_ref_1": {"value": "states", "evidence": "x"},
        "written_1_ref_2": {"value": "does_not_state", "evidence": ""},
        "written_2_ref_1": {"value": "does_not_state", "evidence": ""},
        "written_2_ref_2": {"value": "states", "evidence": "y"},
    }

    # And when cap only affords 1 limit_cost, judge_items bounds max_validation_attempts to 1
    limit_one = prices.vote_at_the_limit(request.DEFAULT_JUDGE_MODEL, rubrics.SAME_ASK.max_tokens)
    calls = 0

    async def always_bad_acompletion(**kwargs):
        nonlocal calls
        calls += 1
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content=json.dumps(
                            {"units": [{"key": "written_1_ref_1", "value": "states", "evidence": "x"}]}
                        )
                    )
                )
            ],
            usage=SimpleNamespace(prompt_tokens=300, completion_tokens=50),
        )

    monkeypatch.setattr(ask_module.litellm, "acompletion", always_bad_acompletion)
    monkeypatch.setattr(judging, "capture_freeze_sha256", lambda *a, **kw: "f" * 64)
    with pytest.raises(ValidationError):
        await judging.judge_items(
            [sa_fx2],
            out=Path("/tmp/unused_compact_cap.jsonl"),
            votes=1,
            model=request.DEFAULT_JUDGE_MODEL,
            cap=limit_one * 1.2,
        )
    assert calls == 1


