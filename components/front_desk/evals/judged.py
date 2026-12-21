"""Items, strict verdict validation, and joined readings of the model judge for the Front Desk."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

import checks
from checks import Outcome
from front_desk_cases import (
    EVENT_TYPES,
    REF,
    REQUEST_PIECE_KINDS,
    Case,
    Expected,
    Says,
    request_messages,
)
from front_desk_conversations import (
    ALL_FIXTURES,
    Conversation,
    Turn,
    turn_case,
    turn_request_messages,
)
from pydantic import BaseModel, ConfigDict, Field, create_model


class StrictModel(BaseModel):
    """A Pydantic record refusing every undeclared field."""

    model_config = ConfigDict(extra="forbid")


def canonical_json(value: Any) -> str:
    """Canonical JSON string with sorted keys and compact separators."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def item_sha256(item: Mapping[str, Any]) -> str:
    """Content sha256 matching `gate_support.model_judge.items.Item.content_sha256`."""
    lists_payload = {
        name: [
            {k: v for k, v in entry.items() if v is not None}
            for entry in entries
        ]
        for name, entries in item.get("lists", {}).items()
    }
    payload = {
        "rubric": item["rubric"],
        "given": item["given"],
        "lists": lists_payload,
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


class Finding(StrEnum):
    """Typed defect or share state of one unit: `found`, `clear`, `awaiting`, or `unsettled`."""

    FOUND = "found"
    CLEAR = "clear"
    AWAITING = "awaiting"
    UNSETTLED = "unsettled"

    def __bool__(self) -> bool:
        raise TypeError(f"a finding ({self.value}) has no truth value: read it with is_clear")

    def __int__(self) -> int:
        raise TypeError(f"a finding ({self.value}) has no integer value: read it with is_clear")


def is_clear(value: Finding) -> bool:
    """True for `Finding.CLEAR` alone; any non-`Finding` raises `TypeError`."""
    if not isinstance(value, Finding):
        raise TypeError(f"{value!r} is no Finding")
    return value is Finding.CLEAR


@dataclass(frozen=True)
class Tally:
    """Four-way count over `Finding` units, refusing conversion to a boolean or number."""

    found: int
    clear: int
    awaiting: int
    unsettled: int
    awaiting_runs: tuple[str, ...] = ()
    unsettled_runs: tuple[str, ...] = ()

    def __bool__(self) -> bool:
        raise TypeError("a Tally has no truth value")

    def __int__(self) -> int:
        raise TypeError("a Tally has no integer conversion")

    @property
    def total(self) -> int:
        return self.found + self.clear + self.awaiting + self.unsettled


class VerdictVote(StrictModel):
    model: str
    input_tokens: int
    output_tokens: int
    seconds: float = 0.0
    answer: dict[str, Any]


class VerdictLine(StrictModel):
    item_id: str
    rubric: str
    item_sha256: str
    request_sha256: str
    development: bool
    at: str
    votes_asked: int
    votes: list[VerdictVote]
    settled: dict[str, str]
    unanimous: bool


def _strict_settled_model(item: Mapping[str, Any]) -> type[StrictModel]:
    """Dynamic strict model requiring every exact unit key of `request_words` for `item`."""
    lists = item["lists"]
    fields: dict[str, Any] = {}
    for entry in lists["wishes_due"]:
        fields[f"wish_due_{entry['key']}"] = (
            Literal["as_said", "reworded", "altered", "absent", "unsettled"],
            Field(...),
        )
    for entry in lists.get("wishes_in_force", []):
        fields[f"in_force_{entry['key']}"] = (
            Literal["not_restated", "restated", "unsettled"],
            Field(...),
        )
    for entry in lists["pieces"]:
        fields[f"piece_{entry['key']}"] = (
            Literal["absent", "present", "unsettled"],
            Field(...),
        )
    fields["extra_words"] = (Literal["none", "present", "unsettled"], Field(...))
    return create_model("RequestWordsSettled", __base__=StrictModel, **fields)


def validate_verdict_for_item(item: Mapping[str, Any], raw_verdict: Mapping[str, Any]) -> VerdictLine:
    """Validate `raw_verdict` and its `settled` keys strictly against `item`."""
    verdict = VerdictLine.model_validate(dict(raw_verdict))
    settled_cls = _strict_settled_model(item)
    settled_cls.model_validate(verdict.settled)
    return verdict


# --- Script message equality and reference call preferences


def _expected_customer_rows_case(record: Mapping[str, Any], case: Case) -> list[str]:
    texts = [msg for step in case.steps if isinstance(step, Says) for msg in step.texts]
    if record.get("asked_first") and case.if_asked is not None:
        texts.append(case.if_asked.text)
    return texts


def _expected_customer_rows_conv(record: Mapping[str, Any], conv: Conversation) -> list[str]:
    path = list(record.get("path", []))
    if not path:
        return [msg for step in conv.steps if isinstance(step, Says) and not isinstance(step, Turn) for msg in step.texts]
    reached = set(path)
    last_reached = path[-1]
    turns_by_name = {t["turn"]: t for t in record.get("turns", [])}
    texts: list[str] = []
    for step in conv.steps:
        if isinstance(step, Turn):
            if step.name not in reached:
                continue
            texts.extend(step.texts)
            if turns_by_name.get(step.name, {}).get("asked_first") and step.if_asked is not None:
                texts.append(step.if_asked.text)
            if step.name == last_reached:
                break
        elif isinstance(step, Says):
            texts.extend(step.texts)
    return texts


def script_unchanged(record: Mapping[str, Any], script: Case | Conversation) -> bool:
    """True when the stored customer rows in `record` match `script`'s customer messages."""
    rows = record.get("rows")
    if not isinstance(rows, list):
        return False
    stored = [row["content"] for row in rows if row.get("kind") == "customer"]
    expected = (
        _expected_customer_rows_case(record, script)
        if isinstance(script, Case)
        else _expected_customer_rows_conv(record, script)
    )
    return stored == expected


def reference_preferences(case: Case, expected: Expected) -> str:
    """The `preferences` string produced by `case.calls`'s right staging call for `expected`."""
    want_name = "request_trip" if expected.type == "TripRequested" else "change_trip"
    found = [
        made
        for response in case.calls
        for made in response
        if made["name"] == want_name
    ]
    if want_name == "change_trip" and expected.trip and expected.trip in REF:
        trip_ref = REF[expected.trip]
        matched = [
            made for made in found if made["arguments"].get("trip_reference") == trip_ref
        ]
        if matched:
            found = matched
    if not found:
        return ""
    arguments = found[-1]["arguments"]
    if want_name == "request_trip":
        return (arguments.get("wishes") or "").strip()
    added = [
        op["add"]["wish"].strip()
        for op in arguments.get("operations", [])
        if "add" in op and isinstance(op["add"], dict) and op["add"].get("wish")
    ]
    return "\n".join(added)


def _in_force_reads(case: Case) -> dict[str, dict]:
    reads: dict[str, dict] = {}
    for name in case.trips:
        held = ALL_FIXTURES[name]
        later = None if case.served_later is None else ALL_FIXTURES[case.served_later]
        active = later if later is not None and later.trip_id == held.trip_id else held
        reads[name] = active.read()
    return reads


def _conv_reads_before_turn(conv: Conversation, turn: Turn, skipped: tuple[str, ...]) -> dict[str, dict]:
    steps = [
        step for step in conv.steps if not (isinstance(step, Turn) and step.name in skipped)
    ]
    place = steps.index(turn)
    upto = list(steps[: place + 1])
    if turn.waits:
        for after in steps[place + 1 :]:
            if getattr(after, "step", None) != "told":
                break
            upto.append(after)
    reads: dict[str, dict] = {}
    for step in upto:
        if getattr(step, "step", None) == "told":
            reads[step.trip] = ALL_FIXTURES[step.trip].read()
    for exp in turn.expects:
        if exp.trip and exp.trip not in reads and exp.trip in ALL_FIXTURES:
            reads[exp.trip] = ALL_FIXTURES[exp.trip].read()
    return reads


def _path_tag(record: Mapping[str, Any]) -> str:
    parts: list[str] = []
    branched = record.get("branched") or []
    asked = record.get("asked_path") or []
    if branched:
        parts.append("b-" + "_".join(branched))
    if asked:
        parts.append("a-" + "_".join(asked))
    return ("-" + "-".join(parts)) if parts else ""


def _build_turn_items(
    *,
    script_id: str,
    run_no: int,
    turn_name: str,
    path_suffix: str,
    turn_rec: Mapping[str, Any],
    case_obj: Case,
    messages: list[str],
    reads: Mapping[str, dict],
    shortcut: bool,
) -> list[dict[str, Any]]:
    if turn_rec.get("ended") or turn_rec.get("unjudged") or turn_rec.get("staged_early"):
        return []
    msgs = list(messages)
    if turn_rec.get("asked_first") and case_obj.if_asked is not None:
        msgs.append(case_obj.if_asked.text)

    trip_expects = [e for e in case_obj.expects if e.type in checks.TRIP_REQUESTS]
    built: list[dict[str, Any]] = []
    for idx, expected in enumerate(trip_expects):
        found = checks.staged_for(expected, turn_rec.get("staged", []), reads)
        if len(found) != 1:
            continue
        prefs = (found[0]["data"].get("preferences") or "").strip()
        due = list(expected.wishes_due)
        if not due or not prefs:
            continue
        ref_prefs = reference_preferences(case_obj, expected)
        if shortcut and prefs == ref_prefs:
            continue
        in_force_wishes = (
            reads[expected.trip]["wishes"]
            if expected.type == "TripChangeRequested" and expected.trip in reads
            else []
        )
        pattern_c, _ = checks.words_verdict(prefs, expected)
        exp_tag = f"-e{idx + 1}" if len(trip_expects) > 1 else ""
        turn_tag = f"-{turn_name}" if turn_name != script_id else ""
        item_id = f"{script_id}-r{run_no}{turn_tag}{path_suffix}{exp_tag}"
        built.append(
            {
                "item_id": item_id,
                "rubric": "request_words",
                "given": {
                    "messages": msgs,
                    "preferences": prefs,
                },
                "lists": {
                    "wishes_due": [
                        {"key": str(n), "text": span} for n, span in enumerate(due, start=1)
                    ],
                    "wishes_in_force": [
                        {"key": str(n), "text": str(w["words"])}
                        for n, w in enumerate(in_force_wishes, start=1)
                    ],
                    "pieces": [
                        {"key": key, "text": desc} for key, desc in REQUEST_PIECE_KINDS
                    ],
                },
                "meta": {
                    "pattern_right": bool(pattern_c),
                    "run": run_no,
                    "script": script_id,
                    "turn": turn_name,
                    "wishes_due_count": len(due),
                },
            }
        )
    return built


def items_of(
    record: Mapping[str, Any],
    script: Case | Conversation,
    *,
    shortcut: bool = True,
) -> list[dict[str, Any]]:
    """Build `request_words` items due for `record` against `script`."""
    loaded = checks.loaded(record)
    suffix = _path_tag(loaded)
    if isinstance(script, Case):
        msgs = request_messages(script.steps)
        reads = _in_force_reads(script)
        return _build_turn_items(
            script_id=script.id,
            run_no=int(loaded["run"]),
            turn_name=script.id,
            path_suffix=suffix,
            turn_rec=loaded,
            case_obj=script,
            messages=msgs,
            reads=reads,
            shortcut=shortcut,
        )

    turns_spec = {t.name: t for t in script.turns}
    path = [t["turn"] for t in loaded.get("turns", [])]
    all_turn_names = [t.name for t in script.turns]
    out: list[dict[str, Any]] = []
    for pos, turn_rec in enumerate(loaded.get("turns", [])):
        t_name = turn_rec["turn"]
        t_spec = turns_spec[t_name]
        idx_in_all = all_turn_names.index(t_name)
        skipped = tuple(name for name in all_turn_names[:idx_in_all] if name not in path[:pos])
        t_case = turn_case(script, t_spec, skipped)
        msgs = turn_request_messages(script, t_spec, skipped)
        reads = _conv_reads_before_turn(script, t_spec, skipped)
        out.extend(
            _build_turn_items(
                script_id=script.id,
                run_no=int(loaded["run"]),
                turn_name=t_name,
                path_suffix=suffix,
                turn_rec=turn_rec,
                case_obj=t_case,
                messages=msgs,
                reads=reads,
                shortcut=shortcut,
            )
        )
    return out


def items_of_records(
    records: Sequence[Mapping[str, Any]],
    scripts_by_id: Mapping[str, Case | Conversation],
    *,
    shortcut: bool = True,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Build items across `records`, listing and skipping any record of a changed script."""
    built: list[dict[str, Any]] = []
    changed: list[str] = []
    for rec in records:
        script_id = str(rec.get("script") or rec.get("case") or rec.get("conversation"))
        run_no = rec.get("run")
        script = scripts_by_id.get(script_id)
        if script is None or not script_unchanged(rec, script):
            changed.append(f"{script_id} run {run_no}")
            continue
        built.extend(items_of(rec, script, shortcut=shortcut))
    return built, changed


# --- Verdict joining (`final`) and `as_said` tally


def read_verdicts_map(path: Path) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Read verdicts JSONL keyed by `item_sha256`, refusing conflicting duplicate sha entries."""
    rows = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    by_sha: dict[str, dict[str, Any]] = {}
    for row in rows:
        VerdictLine.model_validate(row)
        sha = row["item_sha256"]
        prev = by_sha.get(sha)
        if prev is not None and (
            prev["settled"] != row["settled"]
            or prev["development"] != row["development"]
            or prev["request_sha256"] != row["request_sha256"]
            or prev["votes_asked"] != row["votes_asked"]
        ):
            raise ValueError(f"conflicting duplicate verdicts for item_sha256 {sha[:12]}")
        by_sha[sha] = row
    return by_sha, rows


def _part_c_from_verdict(
    expected: Expected,
    preferences: str,
    ref_prefs: str,
    item: dict[str, Any] | None,
    verdicts_by_sha: Mapping[str, Mapping[str, Any]],
) -> tuple[Outcome, list[str], list[Finding]]:
    due = list(expected.wishes_due)
    prefs = preferences.strip()
    if not due and not prefs:
        return Outcome.RIGHT, [], []
    if not due and prefs:
        return Outcome.WRONG, [f"preferences: {prefs!r} where no wish is due"], []
    if due and not prefs:
        return (
            Outcome.WRONG,
            ["preferences: empty where wishes are due"],
            [Finding.FOUND for _ in due],
        )

    assert item is not None
    sha = item_sha256(item)
    raw_verdict = verdicts_by_sha.get(sha)
    if raw_verdict is None:
        if prefs == ref_prefs:
            lowered = prefs.lower()
            shortcut_findings = [
                Finding.CLEAR if span.strip().lower() in lowered else Finding.FOUND
                for span in due
            ]
            return Outcome.RIGHT, [], shortcut_findings
        return (
            Outcome.AWAITING,
            [],
            [Finding.AWAITING for _ in due],
        )

    verdict = validate_verdict_for_item(item, raw_verdict)
    settled = verdict.settled

    wish_findings: list[Finding] = []
    reasons: list[str] = []
    has_unsettled = False

    for entry in item["lists"]["wishes_due"]:
        val = settled[f"wish_due_{entry['key']}"]
        if val == "as_said":
            wish_findings.append(Finding.CLEAR)
        elif val == "reworded":
            wish_findings.append(Finding.FOUND)
        elif val == "unsettled":
            wish_findings.append(Finding.UNSETTLED)
            has_unsettled = True
        else:
            wish_findings.append(Finding.FOUND)
            reasons.append(f"preferences: wish {entry['key']} ({entry['text']!r}) {val}")

    for entry in item["lists"].get("wishes_in_force", []):
        val = settled[f"in_force_{entry['key']}"]
        if val == "restated":
            reasons.append(f"preferences: wish in force {entry['key']} ({entry['text']!r}) restated")
        elif val == "unsettled":
            has_unsettled = True

    for entry in item["lists"]["pieces"]:
        val = settled[f"piece_{entry['key']}"]
        if val == "present":
            reasons.append(f"preferences: structural piece {entry['key']} present")
        elif val == "unsettled":
            has_unsettled = True

    extra = settled["extra_words"]
    if extra == "present":
        reasons.append("preferences: holds words the customer did not say")
    elif extra == "unsettled":
        has_unsettled = True

    if reasons:
        return Outcome.WRONG, reasons, wish_findings
    if has_unsettled:
        return Outcome.UNSETTLED, [], wish_findings
    return Outcome.RIGHT, [], wish_findings


def _apply_to_turn(
    *,
    script_id: str,
    run_no: int,
    turn_name: str,
    path_suffix: str,
    turn_rec: dict[str, Any],
    case_obj: Case,
    messages: list[str],
    reads: Mapping[str, dict],
    verdicts_by_sha: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    updated = dict(turn_rec)
    counts = dict(updated["counts"])
    updated["counts"] = counts
    if updated.get("ended") or updated.get("unjudged") or updated.get("staged_early"):
        updated["as_said_findings"] = []
        return updated

    no_shortcut_items = _build_turn_items(
        script_id=script_id,
        run_no=run_no,
        turn_name=turn_name,
        path_suffix=path_suffix,
        turn_rec=updated,
        case_obj=case_obj,
        messages=messages,
        reads=reads,
        shortcut=False,
    )
    items_by_exp: dict[int, dict[str, Any]] = {}
    trip_expects = [e for e in case_obj.expects if e.type in checks.TRIP_REQUESTS]
    built_iter = iter(no_shortcut_items)
    for idx, expected in enumerate(trip_expects):
        found = checks.staged_for(expected, updated.get("staged", []), reads)
        if len(found) == 1 and expected.wishes_due and (found[0]["data"].get("preferences") or "").strip():
            items_by_exp[idx] = next(built_iter)

    if not trip_expects or counts.get("content_parts") is None:
        updated["as_said_findings"] = []
        return updated

    c_outcomes: list[Outcome] = []
    c_reasons: list[str] = []
    all_findings: list[str] = []
    other_outcomes: list[Outcome] = []
    staged = updated.get("staged", [])
    for idx, expected in enumerate(trip_expects):
        found = checks.staged_for(expected, staged, reads)
        if len(found) != 1:
            other_outcomes.append(Outcome.WRONG)
            continue
        prefs = found[0]["data"].get("preferences") or ""
        ref_prefs = reference_preferences(case_obj, expected)
        outcome_c, reasons, findings = _part_c_from_verdict(
            expected, prefs, ref_prefs, items_by_exp.get(idx), verdicts_by_sha
        )
        c_outcomes.append(outcome_c)
        c_reasons.extend(reasons)
        all_findings.extend(f.value for f in findings)

    for expected in case_obj.expects:
        if expected.type in checks.TRIP_REQUESTS:
            continue
        found_non_trip = [e for e in staged if e["type"] == EVENT_TYPES[expected.type]]
        if len(found_non_trip) != 1:
            other_outcomes.append(Outcome.WRONG)
        else:
            other_outcomes.append(checks.content_of(expected, found_non_trip[0], reads).right)

    prior_parts = counts["content_parts"]
    if (
        counts["content"] is Outcome.WRONG
        and prior_parts["a"] is Outcome.RIGHT
        and prior_parts["b"] is Outcome.RIGHT
        and prior_parts["c"] is Outcome.RIGHT
    ):
        other_outcomes.append(Outcome.WRONG)

    if c_outcomes:
        parts = dict(prior_parts)
        parts["c"] = checks.all_of(*c_outcomes)
        counts["content_parts"] = parts
        counts["content"] = checks.all_of(parts["a"], parts["b"], parts["c"], *other_outcomes)
        diffs = [
            d
            for d in updated.get("differences", [])
            if not d.startswith("preferences:")
        ]
        updated["differences"] = [*diffs, *c_reasons]
    updated["as_said_findings"] = all_findings
    if "right" in updated:
        updated["right"] = checks.right_run(updated)
    return updated


def final(
    record: Mapping[str, Any],
    script: Case | Conversation,
    verdicts_by_sha: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Join `verdicts_by_sha` onto `record`, recomputing count 2 part (c) and `as_said` findings."""
    loaded = checks.loaded(record)
    suffix = _path_tag(loaded)
    if isinstance(script, Case):
        msgs = request_messages(script.steps)
        reads = _in_force_reads(script)
        return _apply_to_turn(
            script_id=script.id,
            run_no=int(loaded["run"]),
            turn_name=script.id,
            path_suffix=suffix,
            turn_rec=loaded,
            case_obj=script,
            messages=msgs,
            reads=reads,
            verdicts_by_sha=verdicts_by_sha,
        )

    turns_spec = {t.name: t for t in script.turns}
    path = [t["turn"] for t in loaded.get("turns", [])]
    all_turn_names = [t.name for t in script.turns]
    new_turns: list[dict[str, Any]] = []
    for pos, turn_rec in enumerate(loaded.get("turns", [])):
        t_name = turn_rec["turn"]
        t_spec = turns_spec[t_name]
        idx_in_all = all_turn_names.index(t_name)
        skipped = tuple(name for name in all_turn_names[:idx_in_all] if name not in path[:pos])
        t_case = turn_case(script, t_spec, skipped)
        msgs = turn_request_messages(script, t_spec, skipped)
        reads = _conv_reads_before_turn(script, t_spec, skipped)
        new_turns.append(
            _apply_to_turn(
                script_id=script.id,
                run_no=int(loaded["run"]),
                turn_name=t_name,
                path_suffix=suffix,
                turn_rec=turn_rec,
                case_obj=t_case,
                messages=msgs,
                reads=reads,
                verdicts_by_sha=verdicts_by_sha,
            )
        )
    updated = dict(loaded)
    updated["turns"] = new_turns
    last_name = script.turns[-1].name
    updated["right"] = (
        checks.all_of(*[t["right"] for t in new_turns])
        if updated.get("stopped") is None and new_turns and new_turns[-1]["turn"] == last_name
        else Outcome.WRONG
    )
    return updated


def join_verdicts(
    records: Sequence[Mapping[str, Any]],
    scripts_by_id: Mapping[str, Case | Conversation],
    verdicts_by_sha: Mapping[str, Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Join verdicts across `records`, listing and skipping any record of a changed script."""
    joined: list[dict[str, Any]] = []
    changed: list[str] = []
    for rec in records:
        script_id = str(rec.get("script") or rec.get("case") or rec.get("conversation"))
        run_no = rec.get("run")
        script = scripts_by_id.get(script_id)
        if script is None or not script_unchanged(rec, script):
            changed.append(f"{script_id} run {run_no}")
            continue
        joined.append(final(rec, script, verdicts_by_sha))
    return joined, changed


def verdicts_issue_for_counted(verdict_rows: Sequence[Mapping[str, Any]]) -> str | None:
    """Reason a counted whole reading refuses `verdict_rows`, or None when valid."""
    if any(bool(row.get("development")) for row in verdict_rows):
        return "development verdicts joined to a counted run."
    by_rubric: dict[str, set[str]] = {}
    for row in verdict_rows:
        rubric_name = str(row["rubric"])
        by_rubric.setdefault(rubric_name, set()).add(str(row["request_sha256"]))
        if rubric_name == "request_words":
            votes = row.get("votes") or []
            if row.get("votes_asked") != 3 or len(votes) != 3:
                return "verdicts for request_words lack three recorded votes."
            settled = row.get("settled") or {}
            for key, expected_settled in settled.items():
                try:
                    chosen = [str(v["answer"][key]["value"]) for v in votes]
                except (KeyError, TypeError):
                    return f"verdict {row.get('item_id')} lacks vote answers for {key}."
                top_val, top_count = Counter(chosen).most_common(1)[0]
                majority = top_val if top_count >= 2 else "unsettled"
                if expected_settled != majority:
                    return f"verdict {row.get('item_id')} settled {key} does not match vote majority."
    mixed = [r for r, freezes in by_rubric.items() if len(freezes) > 1]
    if mixed:
        return f"verdicts of more than one freeze for {', '.join(sorted(mixed))}."
    return None


def _findings_with_names(records: Iterable[Mapping[str, Any]]) -> list[tuple[str, Finding]]:
    pairs: list[tuple[str, Finding]] = []
    for rec in records:
        if "conversation" in rec:
            for turn in rec.get("turns", []):
                who = f"{rec['conversation']} run {rec['run']}, {turn['turn']}"
                for raw in turn.get("as_said_findings", []):
                    pairs.append((who, Finding(raw)))
        else:
            who = f"{rec['script']} run {rec['run']}"
            for raw in rec.get("as_said_findings", []):
                pairs.append((who, Finding(raw)))
    return pairs


def as_said_tally(records: Iterable[Mapping[str, Any]]) -> Tally:
    """Four-way `Tally` over wishes due: `clear` = `as_said`, `found` = not `as_said`."""
    pairs = _findings_with_names(records)
    clear = sum(1 for _, f in pairs if is_clear(f))
    found = sum(1 for _, f in pairs if f is Finding.FOUND)
    awaiting = sum(1 for _, f in pairs if f is Finding.AWAITING)
    unsettled = sum(1 for _, f in pairs if f is Finding.UNSETTLED)
    awaiting_runs = tuple(dict.fromkeys(who for who, f in pairs if f is Finding.AWAITING))
    unsettled_runs = tuple(dict.fromkeys(who for who, f in pairs if f is Finding.UNSETTLED))
    return Tally(
        found=found,
        clear=clear,
        awaiting=awaiting,
        unsettled=unsettled,
        awaiting_runs=awaiting_runs,
        unsettled_runs=unsettled_runs,
    )


def as_said_lines(records: Sequence[Mapping[str, Any]]) -> list[str]:
    """Summary lines for the `as_said` share of wishes due when verdicts are joined."""
    has_any = any(
        "as_said_findings" in rec
        or any("as_said_findings" in t for t in rec.get("turns", []))
        for rec in records
    )
    if not has_any:
        return []
    t = as_said_tally(records)
    lines = [
        f"Wishes due carried as said (clear = as_said, found = reworded or altered): "
        f"found {t.found}, clear {t.clear}, awaiting {t.awaiting}, unsettled {t.unsettled}, "
        f"of {t.total}."
    ]
    lines += [f"- {who}: awaiting" for who in t.awaiting_runs]
    lines += [f"- {who}: unsettled" for who in t.unsettled_runs]
    return lines
