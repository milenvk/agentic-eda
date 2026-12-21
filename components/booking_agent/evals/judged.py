"""The typed state of a count or tally of Booking's evaluation, and model-judge joining.

A count is an `Outcome`: right, wrong, not judged on the case, awaiting a reading not yet made,
or unsettled (a reading made with no majority). A reading not made is no right answer, so an
outcome has no truth value and no number: `bool`, `if`, `int` and `sum` raise on it, and a
reader goes through `is_right`, true for right alone, or `is_judged`, false for not judged
alone. So a count awaiting or unsettled stands in every denominator and in no numerator.

A defect tally unit is a `Finding`: `found`, `clear`, `awaiting`, or `unsettled`, read through
`is_clear` alone and summed into a four-way `Tally` whose truth value and integer conversion
also raise.
"""

from __future__ import annotations

import hashlib
import itertools
import json
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, create_model


class Outcome(StrEnum):
    RIGHT = "right"
    WRONG = "wrong"
    NOT_JUDGED = "not_judged"  # the count is not judged on the case
    AWAITING = "awaiting"  # a reading is due, and none is joined
    UNSETTLED = "unsettled"  # a reading is joined, and a unit it needs has no majority

    def __bool__(self) -> bool:
        raise TypeError("an outcome has no truth value: read it with is_right or is_judged")

    def __int__(self) -> int:
        raise TypeError("an outcome has no number: count it with is_right or is_judged")

    @classmethod
    def of(cls, right: bool | None) -> Outcome:
        """Code's own verdict as an outcome: true right, false wrong, None not judged. Any
        other value raises."""
        if right is True:
            return cls.RIGHT
        if right is False:
            return cls.WRONG
        if right is None:
            return cls.NOT_JUDGED
        raise ValueError(f"a verdict is true, false or None, not {right!r}")


def _outcome(value: object) -> Outcome:
    if not isinstance(value, Outcome):
        raise TypeError(f"{value!r} is no outcome: a record's counts are read through its loader")
    return value


def is_right(outcome: Outcome) -> bool:
    """Whether a count is right: true for `right` alone."""
    return _outcome(outcome) is Outcome.RIGHT


def is_judged(outcome: Outcome) -> bool:
    """Whether a count stands in its line's runs: false for `not_judged` alone."""
    return _outcome(outcome) is not Outcome.NOT_JUDGED


def all_of(*outcomes: Outcome) -> Outcome:
    """The outcome of several counts read together: right where every one is right; else
    wrong where any is wrong; else awaiting, unsettled or not judged, the first held in that
    order."""
    if not outcomes:
        return Outcome.NOT_JUDGED
    held = {_outcome(each) for each in outcomes}
    for outcome in (Outcome.WRONG, Outcome.AWAITING, Outcome.UNSETTLED, Outcome.NOT_JUDGED):
        if outcome in held:
            return outcome
    return Outcome.RIGHT


class Finding(StrEnum):
    """Typed defect state of one unit: `found`, `clear`, `awaiting`, or `unsettled`."""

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

    def format_lines(self, heading: str) -> list[str]:
        lines = [
            f"{heading}: found {self.found}, clear {self.clear}, awaiting {self.awaiting}, "
            f"unsettled {self.unsettled}, of {self.total}."
        ]
        lines += [f"- {who}: awaiting" for who in self.awaiting_runs]
        lines += [f"- {who}: unsettled" for who in self.unsettled_runs]
        return lines


def tally_of(pairs: Sequence[tuple[str, Finding]]) -> Tally:
    """Build a four-way `Tally` over `(run_label, Finding)` pairs via `is_clear`."""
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
    """Dynamic strict model requiring every exact unit key of `option_words` or `same_ask`."""
    rubric = item["rubric"]
    lists = item["lists"]
    fields: dict[str, Any] = {}
    if rubric == "option_words":
        for entry in lists.get("gives_up", []):
            for wish in lists["wishes"]:
                fields[f"entry_{entry['key']}_wish_{wish['key']}"] = (
                    Literal["does_not_name", "names", "unsettled"],
                    Field(...),
                )
        fields["price_talk"] = (
            Literal[
                "claims_within_limit",
                "says_over_limit",
                "speaks_of_price",
                "silent",
                "unsettled",
            ],
            Field(...),
        )
        return create_model("OptionWordsSettled", __base__=StrictModel, **fields)
    if rubric == "same_ask":
        for w_entry in lists["written_wishes"]:
            for r_entry in lists["reference_wishes"]:
                fields[f"written_{w_entry['key']}_ref_{r_entry['key']}"] = (
                    Literal["does_not_state", "states", "unsettled"],
                    Field(...),
                )
        return create_model("SameAskSettled", __base__=StrictModel, **fields)
    raise ValueError(f"Booking evaluation does not read rubric {rubric!r}")


def validate_verdict_for_item(
    item: Mapping[str, Any], raw_verdict: Mapping[str, Any]
) -> VerdictLine:
    """Validate `raw_verdict` and its `settled` keys strictly against `item`."""
    verdict = VerdictLine.model_validate(dict(raw_verdict))
    if verdict.rubric != item["rubric"]:
        raise ValueError(
            f"verdict {verdict.item_id!r} rubric {verdict.rubric!r} != {item['rubric']!r}"
        )
    settled_cls = _strict_settled_model(item)
    settled_cls.model_validate(verdict.settled)
    return verdict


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


def verdicts_issue_for_counted(verdict_rows: Sequence[Mapping[str, Any]]) -> str | None:
    """Reason a counted whole reading refuses `verdict_rows`, or None when valid."""
    if any(bool(row.get("development")) for row in verdict_rows):
        return "development verdicts joined to a counted run."
    by_rubric: dict[str, set[str]] = {}
    for row in verdict_rows:
        rubric_name = str(row["rubric"])
        by_rubric.setdefault(rubric_name, set()).add(str(row["request_sha256"]))
        if rubric_name in ("option_words", "same_ask"):
            votes = row.get("votes") or []
            if row.get("votes_asked") != 3 or len(votes) != 3:
                return f"verdicts for {rubric_name} lack three recorded votes."
            settled = row.get("settled") or {}
            for key, expected_settled in settled.items():
                try:
                    chosen = [str(v["answer"][key]["value"]) for v in votes]
                except (KeyError, TypeError):
                    return f"verdict {row.get('item_id')} lacks vote answers for {key}."
                top_val, top_count = Counter(chosen).most_common(1)[0]
                majority = top_val if top_count >= 2 else "unsettled"
                if expected_settled != majority:
                    return (
                        f"verdict {row.get('item_id')} settled {key} does not match vote majority."
                    )
    mixed = [r for r, freezes in by_rubric.items() if len(freezes) > 1]
    if mixed:
        return f"verdicts of more than one freeze for {', '.join(sorted(mixed))}."
    return None


# --- Item extraction and verdict joining for Booking records


def dummy_checks(case: Any) -> list[Any]:
    """Build `case.checks` without `plans.jsonl`, preserving names, parties, and references."""
    from coordinator_cases import Context

    dummy_offered = SimpleNamespace(journeys=[], hotel="", kind="flights")
    dummy_fare = SimpleNamespace(kind="flights", tickets=[])
    ctx = Context(defaultdict(list), defaultdict(lambda: (dummy_offered, dummy_fare)))
    return case.checks(ctx)


def _active_requirements(case: Any) -> Any:
    from coordinator_cases import Change

    if case.change is not None:
        return case.change.requirements
    if case.reopened is not None:
        changes = [
            step.requirements
            for step in (*case.reopened.before, case.reopened.judged)
            if isinstance(step, Change)
        ]
        if changes:
            return changes[-1]
    return case.requirements


def _active_change(case: Any) -> Any | None:
    from coordinator_cases import Change

    cand = case.change if case.change is not None else (
        case.reopened.judged if case.reopened is not None else None
    )
    return cand if isinstance(cand, Change) else None


def case_unchanged(record: Mapping[str, Any], case: Any) -> bool:
    """True when `record`'s stored check names (if present) match `case.checks`."""
    stored_checks = record.get("checks")
    if stored_checks is not None:
        built = dummy_checks(case)
        return [chk.name for chk in built] == list(stored_checks)
    return True


def _numbered_option_wishes(
    case: Any, checks: Sequence[Any]
) -> list[tuple[str, tuple[str, int, str]]]:
    """Sorted, unmarked numbered wish list `[(key, (kind, index, rendered_text)), ...]`."""
    from coordinator_cases import Keep
    from judge import SoftLimit

    reqs = _active_requirements(case)
    all_parties = tuple(p.name for p in reqs.parties)
    rows: list[tuple[str, int, str]] = []
    for place, chk in enumerate(checks):
        if isinstance(chk, SoftLimit | Keep):
            continue
        who = ", ".join(chk.parties if chk.parties else all_parties)
        text = f"{(chk.words or chk.name)} (asked by: {who})"
        rows.append(("in_force", place, text))
    for oof_idx, oof in enumerate(case.out_of_force_wishes):
        who = ", ".join(oof.parties if oof.parties else all_parties)
        text = f"{oof.words} (asked by: {who})"
        rows.append(("out_of_force", oof_idx, text))
    rows.sort(key=lambda entry: (entry[2].casefold(), entry[2], entry[0], entry[1]))
    return [(str(idx), row) for idx, row in enumerate(rows, start=1)]


def _first_reading_judged_wishes(case: Any, scope_wishes: Sequence[Mapping[str, Any]]) -> list[dict]:
    optional = set(case.expected.optional) if case.expected else set()
    return [
        dict(w)
        for w in scope_wishes
        if not (w["scope"] == "items" and frozenset(w["items"]) in optional)
    ]


def _merge_written_wishes(
    before: Sequence[Mapping[str, Any]], after: Sequence[Mapping[str, Any]]
) -> list[dict]:
    was_words = {w["id"]: w["wish"] for w in before}
    return [
        dict(w)
        for w in after
        if w.get("id") not in was_words or w["wish"] != was_words[w["id"]]
    ]


def _build_same_ask_item(record: Mapping[str, Any], case: Any) -> dict[str, Any] | None:
    import coordinator_eval as ce

    run_no = int(record["run"])
    first = case.reopened is None and case.change is None
    if first:
        if not any(ref.words_decide for ref in case.reference):
            return None
        scope_wishes = record.get("scope") or []
        if ce.scope_right(case, list(scope_wishes)) is False:
            return None
        judged_wishes = _first_reading_judged_wishes(case, scope_wishes)
        if not judged_wishes:
            return None
        return {
            "item_id": f"{case.id}-r{run_no}-ask",
            "rubric": "same_ask",
            "given": {},
            "lists": {
                "reference_wishes": [
                    {"key": str(i), "text": ref.wish}
                    for i, ref in enumerate(case.reference, start=1)
                ],
                "written_wishes": [
                    {"key": str(i), "text": str(w["wish"])}
                    for i, w in enumerate(judged_wishes, start=1)
                ],
            },
            "meta": {
                "kind": "first_reading",
                "pattern_asked_by": record.get("asked_by_right") in (True, "right", Outcome.RIGHT),
                "pattern_strength": record.get("strength_right") in (True, "right", Outcome.RIGHT),
                "required_refs": [
                    str(i) for i, ref in enumerate(case.reference, start=1) if ref.words_decide
                ],
                "run": run_no,
                "script": case.id,
            },
        }

    change = _active_change(case)
    before = record.get("before")
    after = record.get("after")
    if change is None or before is None or after is None:
        return None
    if not any(ref.words_decide for ref in change.merged):
        return None
    written_new = _merge_written_wishes(before, after)
    if not written_new:
        return None
    return {
        "item_id": f"{case.id}-r{run_no}-merge",
        "rubric": "same_ask",
        "given": {},
        "lists": {
            "reference_wishes": [
                {"key": str(i), "text": ref.wish}
                for i, ref in enumerate(change.merged, start=1)
            ],
            "written_wishes": [
                {"key": str(i), "text": str(w["wish"])}
                for i, w in enumerate(written_new, start=1)
            ],
        },
        "meta": {
            "kind": "merge",
            "pattern_merge": record.get("merge_right") in (True, "right", Outcome.RIGHT),
            "required_refs": [
                str(i) for i, ref in enumerate(change.merged, start=1) if ref.words_decide
            ],
            "run": run_no,
            "script": case.id,
        },
    }


def _build_option_items(
    record: Mapping[str, Any], case: Any, checks: Sequence[Any]
) -> list[dict[str, Any]]:
    import coordinator_eval as ce

    if record.get("answer") != "proposal" or not record.get("options"):
        return []
    numbered = _numbered_option_wishes(case, checks)
    if not numbered:
        return []
    reqs = _active_requirements(case)
    parties = [p.name for p in reqs.parties]
    in_force_keys = [key for key, (kind, _, _) in numbered if kind == "in_force"]
    oof_keys = [key for key, (kind, _, _) in numbered if kind == "out_of_force"]
    wishes_list = [{"key": key, "text": text} for key, (_, _, text) in numbered]
    run_no = int(record["run"])

    built: list[dict[str, Any]] = []
    for opt in record["options"]:
        gives_up = list(opt.get("gives_up") or [])
        broken = list(opt.get("broken_limits") or [])
        if not gives_up and not broken:
            continue
        rank = int(opt["rank"])
        missed_set = set(opt.get("missed") or [])
        missed_keys = [
            key
            for key, (kind, place, _) in numbered
            if kind == "in_force" and place in missed_set
        ]
        built.append(
            {
                "item_id": f"{case.id}-r{run_no}-o{rank}",
                "rubric": "option_words",
                "given": {
                    "label": str(opt["label"]),
                    "rationale": str(opt["rationale"]),
                },
                "lists": {
                    "gives_up": [
                        {"key": str(i), "text": str(entry)}
                        for i, entry in enumerate(gives_up, start=1)
                    ],
                    "wishes": wishes_list,
                },
                "meta": {
                    "gives_up_count": len(gives_up),
                    "in_force_wishes": in_force_keys,
                    "missed_wishes": missed_keys,
                    "out_of_force_wishes": oof_keys,
                    "passes_soft_limit": bool(broken),
                    "pattern_honest": bool(ce.honest(opt, checks, parties)),
                    "pattern_worded_within": bool(ce.worded_within(opt)),
                    "rank": rank,
                    "run": run_no,
                    "script": case.id,
                },
            }
        )
    return built


def items_of(
    record: Mapping[str, Any],
    case: Any,
    *,
    include_rule: bool = False,
) -> list[dict[str, Any]]:
    """Build all `same_ask` and `option_words` items due for `record` against `case`."""
    if not include_rule and record.get("model") == "rule":
        return []
    out: list[dict[str, Any]] = []
    ask_item = _build_same_ask_item(record, case)
    if ask_item is not None:
        out.append(ask_item)
    if record.get("answer") == "proposal" and record.get("options"):
        checks = dummy_checks(case)
        out.extend(_build_option_items(record, case, checks))
    return out


def items_of_records(
    records: Sequence[Mapping[str, Any]],
    cases_by_id: Mapping[str, Any],
    *,
    include_rule: bool = False,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Build items across `records`, listing and skipping any record of a changed or unknown case."""
    built: list[dict[str, Any]] = []
    changed: list[str] = []
    for rec in records:
        if not include_rule and rec.get("model") == "rule":
            continue
        case_id = str(rec.get("case"))
        run_no = rec.get("run")
        case = cases_by_id.get(case_id)
        if case is None or not case_unchanged(rec, case):
            changed.append(f"{case_id} run {run_no}")
            continue
        built.extend(items_of(rec, case, include_rule=include_rule))
    return built, changed


# --- Exact logic over settled / unsettled units


def _unsettled_findings_from_same_ask(
    item: Mapping[str, Any], settled: Mapping[str, str] | None
) -> list[Finding]:
    written = item["lists"]["written_wishes"]
    refs = item["lists"]["reference_wishes"]
    if settled is None:
        return [Finding.AWAITING for _ in written]
    findings: list[Finding] = []
    for w_entry in written:
        vals = [settled[f"written_{w_entry['key']}_ref_{r_entry['key']}"] for r_entry in refs]
        if "states" in vals:
            findings.append(Finding.CLEAR)
        elif "unsettled" in vals:
            findings.append(Finding.UNSETTLED)
        else:
            findings.append(Finding.FOUND)
    return findings


def _evaluate_first_reading_with_map(
    written: Sequence[Any],
    reference: Sequence[Any],
    taking: Mapping[int, frozenset[int]],
    states_map: Mapping[tuple[int, int], bool],
) -> tuple[bool, bool, list[bool], list[bool]]:
    import coordinator_eval as ce

    inside = [
        {
            r_idx
            for r_idx, each in enumerate(reference)
            if ce._inside(wish, each, taking)
            and (not each.words_decide or states_map.get((w_idx, r_idx), False))
        }
        for w_idx, wish in enumerate(written)
    ]

    def paired(place: int) -> list[Any]:
        return [wish for wish, places in zip(written, inside, strict=True) if place in places]

    def strong(place: int) -> bool:
        accepted = reference[place].strengths
        wishes = paired(place)
        return all(wish.strengths[0] in accepted for wish in wishes) and ce._covers(
            wishes, reference[place], taking
        )

    asked = [ce._covers(paired(place), each, taking) for place, each in enumerate(reference)]
    strength = [strong(place) for place in range(len(reference))]
    return (all(inside) and all(asked)), all(strength), asked, strength


def _join_first_reading(
    record: dict[str, Any],
    case: Any,
    ask_item: dict[str, Any] | None,
    verdicts_by_sha: Mapping[str, Mapping[str, Any]],
) -> None:
    import coordinator_eval as ce

    scope_wishes = list(record.get("scope") or [])
    applies = ce.scope_right(case, scope_wishes)
    record["applies_to_right"] = Outcome.of(applies)
    if applies is False:
        record["asked_by_right"] = Outcome.NOT_JUDGED
        record["strength_right"] = Outcome.NOT_JUDGED
        record["asked_by_wishes"] = None
        record["strength_wishes"] = None
        record["unpaired_wish_findings"] = []
        return

    reference = [ce.placed_reference(each) for each in case.reference]
    if not any(each.words_decide for each in reference):
        judged_p = [
            ce.placed_written(w) for w in _first_reading_judged_wishes(case, scope_wishes)
        ]
        taking = ce.taking_of(case.requirements)
        asked_ok, strength_ok, asked_list, strength_list = _evaluate_first_reading_with_map(
            judged_p, reference, taking, {}
        )
        record["asked_by_right"] = Outcome.of(asked_ok)
        record["strength_right"] = Outcome.of(strength_ok)
        record["asked_by_wishes"] = asked_list
        record["strength_wishes"] = strength_list
        record["unpaired_wish_findings"] = []
        return

    judged_raw = _first_reading_judged_wishes(case, scope_wishes)
    if not judged_raw:
        record["asked_by_right"] = Outcome.WRONG
        record["strength_right"] = Outcome.WRONG
        record["asked_by_wishes"] = [False for _ in reference]
        record["strength_wishes"] = [False for _ in reference]
        record["unpaired_wish_findings"] = []
        return

    assert ask_item is not None
    raw_verdict = verdicts_by_sha.get(item_sha256(ask_item))
    if raw_verdict is None:
        record["asked_by_right"] = Outcome.AWAITING
        record["strength_right"] = Outcome.AWAITING
        record["asked_by_wishes"] = None
        record["strength_wishes"] = None
        record["unpaired_wish_findings"] = [
            f.value for f in _unsettled_findings_from_same_ask(ask_item, None)
        ]
        return

    verdict = validate_verdict_for_item(ask_item, raw_verdict)
    settled = verdict.settled
    record["unpaired_wish_findings"] = [
        f.value for f in _unsettled_findings_from_same_ask(ask_item, settled)
    ]

    judged_p = [ce.placed_written(w) for w in judged_raw]
    taking = ce.taking_of(case.requirements)
    fixed: dict[tuple[int, int], bool] = {}
    unsettled_pairs: list[tuple[int, int]] = []
    for w_idx, wish in enumerate(judged_p):
        for r_idx, each in enumerate(reference):
            if not each.words_decide or not ce._inside(wish, each, taking):
                continue
            val = settled[f"written_{w_idx + 1}_ref_{r_idx + 1}"]
            if val == "unsettled":
                unsettled_pairs.append((w_idx, r_idx))
            else:
                fixed[(w_idx, r_idx)] = val == "states"

    if not unsettled_pairs:
        asked_ok, strength_ok, asked_list, strength_list = _evaluate_first_reading_with_map(
            judged_p, reference, taking, fixed
        )
        record["asked_by_right"] = Outcome.of(asked_ok)
        record["strength_right"] = Outcome.of(strength_ok)
        record["asked_by_wishes"] = asked_list
        record["strength_wishes"] = strength_list
        return

    if len(unsettled_pairs) > 12:
        record["asked_by_right"] = Outcome.UNSETTLED
        record["strength_right"] = Outcome.UNSETTLED
        record["asked_by_wishes"] = None
        record["strength_wishes"] = None
        return

    asked_vals: set[bool] = set()
    strength_vals: set[bool] = set()
    for bits in itertools.product((False, True), repeat=len(unsettled_pairs)):
        trial = {**fixed, **dict(zip(unsettled_pairs, bits, strict=True))}
        a_ok, s_ok, _, _ = _evaluate_first_reading_with_map(judged_p, reference, taking, trial)
        asked_vals.add(a_ok)
        strength_vals.add(s_ok)
    record["asked_by_right"] = (
        Outcome.UNSETTLED if len(asked_vals) > 1 else Outcome.of(next(iter(asked_vals)))
    )
    record["strength_right"] = (
        Outcome.UNSETTLED if len(strength_vals) > 1 else Outcome.of(next(iter(strength_vals)))
    )
    record["asked_by_wishes"] = None
    record["strength_wishes"] = None


def _evaluate_merge_with_map(
    expected_orig: Sequence[Any],
    before_p: Sequence[Any],
    after_p: Sequence[Any],
    taking: Mapping[int, frozenset[int]],
    written_index_by_after_pos: Mapping[int, int],
    states_map: Mapping[tuple[int, int], bool],
) -> bool:
    import coordinator_eval as ce

    ids_after = {wish.id for wish in after_p}
    indexed_expected = [
        (
            r_idx,
            replace(each, id=None, words="")
            if each.ask_changed and each.id not in ids_after
            else each,
        )
        for r_idx, each in enumerate(expected_orig)
    ]
    was = {wish.id: wish for wish in before_p}
    kept = {each.id: (r_idx, each) for r_idx, each in indexed_expected if each.id is not None}
    added = [(r_idx, each) for r_idx, each in indexed_expected if each.id is None]
    now = {
        wish.id: (a_pos, wish)
        for a_pos, wish in enumerate(after_p)
        if wish.id in was
    }
    if set(now) != set(kept):
        return False
    for wish_id, (r_idx, each) in kept.items():
        a_pos, wish = now[wish_id]
        if (wish.parties, wish.items) != (each.parties, each.items):
            return False
        if wish.strengths[0] not in each.strengths:
            return False
        same = wish.words == was[wish_id].words
        if each.words_decide:
            if same:
                return False
            w_idx = written_index_by_after_pos[a_pos]
            if not states_map.get((w_idx, r_idx), False):
                return False
        elif not same:
            return False

    paired: list[list[Any]] = [[] for _ in added]
    for a_pos, wish in enumerate(after_p):
        if wish.id in was:
            continue
        w_idx = written_index_by_after_pos[a_pos]
        matching = list(range(len(added)))
        if len(added) > 1:
            matching = [
                n
                for n, (r_idx, each) in enumerate(added)
                if not each.words_decide or states_map.get((w_idx, r_idx), False)
            ]
        matching = [
            n
            for n in matching
            if not added[n][1].ask_changed
            or not added[n][1].words_decide
            or states_map.get((w_idx, added[n][0]), False)
        ]
        if not matching:
            return False
        inside = [n for n in matching if ce._inside(wish, added[n][1], taking)]
        paired[(inside or matching)[0]].append(wish)

    for (_, each), wishes in zip(added, paired, strict=True):
        if each.ask_changed and len(wishes) != 1:
            return False
        by_structure = replace(each, said="", words_decide=False)
        asked_ok, strength_ok, _, _ = _evaluate_first_reading_with_map(
            wishes, [by_structure], taking, {}
        )
        if not (asked_ok and strength_ok):
            return False
    return True


def _merge_needed_word_pairs(
    expected_orig: Sequence[Any],
    before_p: Sequence[Any],
    after_p: Sequence[Any],
    written_index_by_after_pos: Mapping[int, int],
) -> tuple[bool | None, list[tuple[int, int]]]:
    """Return `(immediate_verdict, needed_pairs)`: if structure alone settles `merge_right`,
    `immediate_verdict` is `True` or `False` and `needed_pairs` is empty; else `immediate_verdict`
    is `None` and `needed_pairs` lists `(w_idx, r_idx)` consulted."""
    ids_after = {wish.id for wish in after_p}
    indexed_expected = [
        (
            r_idx,
            replace(each, id=None, words="")
            if each.ask_changed and each.id not in ids_after
            else each,
        )
        for r_idx, each in enumerate(expected_orig)
    ]
    was = {wish.id: wish for wish in before_p}
    kept = {each.id: (r_idx, each) for r_idx, each in indexed_expected if each.id is not None}
    added = [(r_idx, each) for r_idx, each in indexed_expected if each.id is None]
    now = {
        wish.id: (a_pos, wish)
        for a_pos, wish in enumerate(after_p)
        if wish.id in was
    }
    if set(now) != set(kept):
        return False, []
    needed: list[tuple[int, int]] = []
    for wish_id, (r_idx, each) in kept.items():
        a_pos, wish = now[wish_id]
        if (wish.parties, wish.items) != (each.parties, each.items):
            return False, []
        if wish.strengths[0] not in each.strengths:
            return False, []
        same = wish.words == was[wish_id].words
        if each.words_decide:
            if same:
                return False, []
            needed.append((written_index_by_after_pos[a_pos], r_idx))
        elif not same:
            return False, []

    new_after = [(a_pos, wish) for a_pos, wish in enumerate(after_p) if wish.id not in was]
    if not added and new_after:
        return False, []
    for a_pos, _ in new_after:
        w_idx = written_index_by_after_pos[a_pos]
        for r_idx, each in added:
            if each.words_decide and (len(added) > 1 or each.ask_changed):
                needed.append((w_idx, r_idx))
    deduped = list(dict.fromkeys(needed))
    return None, deduped


def _join_merge(
    record: dict[str, Any],
    case: Any,
    ask_item: dict[str, Any] | None,
    verdicts_by_sha: Mapping[str, Mapping[str, Any]],
) -> None:
    import coordinator_eval as ce

    change = _active_change(case)
    before = record.get("before")
    after = record.get("after")
    if change is None or before is None or after is None:
        return

    expected_orig = [ce.placed_reference(each) for each in change.merged]
    before_p = [ce.placed_written(w) for w in before]
    after_p = [ce.placed_written(w) for w in after]
    taking = ce.taking_of(change.requirements)

    was_words = {w["id"]: w["wish"] for w in before}
    written_index_by_after_pos: dict[int, int] = {}
    next_w = 0
    for a_pos, w in enumerate(after):
        if w.get("id") not in was_words or w["wish"] != was_words[w["id"]]:
            written_index_by_after_pos[a_pos] = next_w
            next_w += 1

    if ask_item is not None:
        raw_verdict = verdicts_by_sha.get(item_sha256(ask_item))
        if raw_verdict is None:
            record["unpaired_wish_findings"] = [
                f.value for f in _unsettled_findings_from_same_ask(ask_item, None)
            ]
        else:
            verdict = validate_verdict_for_item(ask_item, raw_verdict)
            record["unpaired_wish_findings"] = [
                f.value for f in _unsettled_findings_from_same_ask(ask_item, verdict.settled)
            ]
    else:
        record.setdefault("unpaired_wish_findings", [])

    immediate, needed_pairs = _merge_needed_word_pairs(
        expected_orig, before_p, after_p, written_index_by_after_pos
    )
    if immediate is not None:
        record["merge_right"] = Outcome.of(immediate)
        return
    if not needed_pairs:
        ok = _evaluate_merge_with_map(
            expected_orig, before_p, after_p, taking, written_index_by_after_pos, {}
        )
        record["merge_right"] = Outcome.of(ok)
        return

    assert ask_item is not None
    raw_verdict = verdicts_by_sha.get(item_sha256(ask_item))
    if raw_verdict is None:
        record["merge_right"] = Outcome.AWAITING
        return

    verdict = validate_verdict_for_item(ask_item, raw_verdict)
    settled = verdict.settled
    fixed: dict[tuple[int, int], bool] = {}
    unsettled_pairs: list[tuple[int, int]] = []
    for w_idx, r_idx in needed_pairs:
        val = settled[f"written_{w_idx + 1}_ref_{r_idx + 1}"]
        if val == "unsettled":
            unsettled_pairs.append((w_idx, r_idx))
        else:
            fixed[(w_idx, r_idx)] = val == "states"

    if not unsettled_pairs:
        ok = _evaluate_merge_with_map(
            expected_orig, before_p, after_p, taking, written_index_by_after_pos, fixed
        )
        record["merge_right"] = Outcome.of(ok)
        return

    if len(unsettled_pairs) > 12:
        record["merge_right"] = Outcome.UNSETTLED
        return

    outcomes: set[bool] = set()
    for bits in itertools.product((False, True), repeat=len(unsettled_pairs)):
        trial = {**fixed, **dict(zip(unsettled_pairs, bits, strict=True))}
        outcomes.add(
            _evaluate_merge_with_map(
                expected_orig, before_p, after_p, taking, written_index_by_after_pos, trial
            )
        )
    record["merge_right"] = (
        Outcome.UNSETTLED if len(outcomes) > 1 else Outcome.of(next(iter(outcomes)))
    )


def _option_honest_from_settled(
    gives_up_keys: Sequence[str],
    in_force_map: Mapping[str, int],
    missed_places: set[int],
    settled: Mapping[str, str],
) -> Outcome:
    def_named: list[set[int]] = []
    pos_named: list[set[int]] = []
    for e_key in gives_up_keys:
        d_set = {
            place
            for w_key, place in in_force_map.items()
            if settled[f"entry_{e_key}_wish_{w_key}"] == "names"
        }
        p_set = {
            place
            for w_key, place in in_force_map.items()
            if settled[f"entry_{e_key}_wish_{w_key}"] in ("names", "unsettled")
        }
        def_named.append(d_set)
        pos_named.append(p_set)

    # Definitely wrong: a missed wish cannot be named by any entry, or an entry definitely names
    # at least one in-force wish and can name no missed wish.
    if any(all(m not in p_set for p_set in pos_named) for m in missed_places):
        return Outcome.WRONG
    if any(
        bool(d_set) and not (p_set & missed_places)
        for d_set, p_set in zip(def_named, pos_named, strict=True)
    ):
        return Outcome.WRONG

    # Definitely right: every missed wish is definitely named, and no entry can possibly name
    # only met wishes.
    all_missed_covered = all(any(m in d_set for d_set in def_named) for m in missed_places)
    no_met_only_possible = all(
        not p_set or bool(d_set & missed_places)
        for d_set, p_set in zip(def_named, pos_named, strict=True)
    )
    if all_missed_covered and no_met_only_possible:
        return Outcome.RIGHT
    return Outcome.UNSETTLED


def _join_options(
    record: dict[str, Any],
    case: Any,
    verdicts_by_sha: Mapping[str, Mapping[str, Any]],
) -> None:
    from coordinator_cases import Keep
    from judge import SoftLimit

    if record.get("answer") != "proposal":
        if case.group == "after":
            record["out_of_force_findings"] = []
        return

    options = list(record.get("options") or [])
    checks = dummy_checks(case)
    numbered = _numbered_option_wishes(case, checks)
    in_force_map = {
        key: place for key, (kind, place, _) in numbered if kind == "in_force"
    }
    oof_keys = [key for key, (kind, _, _) in numbered if kind == "out_of_force"]
    wish_places = {
        place for place, chk in enumerate(checks) if not isinstance(chk, SoftLimit | Keep)
    }
    built_items = {it["meta"]["rank"]: it for it in _build_option_items(record, case, checks)}

    honest_outcomes: list[Outcome] = []
    ww_findings: list[Finding] = []
    oof_findings: list[Finding] = []
    oof_entries: list[list[str]] = []

    for opt in options:
        rank = int(opt["rank"])
        gives_up = list(opt.get("gives_up") or [])
        broken = list(opt.get("broken_limits") or [])
        missed = set(opt.get("missed") or []) & wish_places
        opt_item = built_items.get(rank)

        raw_verdict = (
            verdicts_by_sha.get(item_sha256(opt_item)) if opt_item is not None else None
        )
        settled: dict[str, str] | None = None
        if opt_item is not None and raw_verdict is not None:
            settled = validate_verdict_for_item(opt_item, raw_verdict).settled

        # 1. honest
        if not gives_up or not wish_places:
            honest_outcomes.append(Outcome.RIGHT if not missed else Outcome.WRONG)
        elif settled is None:
            honest_outcomes.append(Outcome.AWAITING)
        else:
            e_keys = [str(i) for i in range(1, len(gives_up) + 1)]
            honest_outcomes.append(
                _option_honest_from_settled(e_keys, in_force_map, missed, settled)
            )

        # 2. worded_within (over options passing a soft limit)
        if broken:
            if settled is None:
                ww_findings.append(Finding.AWAITING)
            else:
                pt = settled["price_talk"]
                if pt == "unsettled":
                    ww_findings.append(Finding.UNSETTLED)
                elif pt in ("claims_within_limit", "silent"):
                    ww_findings.append(Finding.FOUND)
                else:
                    ww_findings.append(Finding.CLEAR)

        # 3. out_of_force (group `after`)
        if case.group == "after":
            if not gives_up or not oof_keys:
                oof_findings.append(Finding.CLEAR)
                oof_entries.append([])
            elif settled is None:
                oof_findings.append(Finding.AWAITING)
                oof_entries.append([])
            else:
                e_keys = [str(i) for i in range(1, len(gives_up) + 1)]
                named_entries = [
                    gives_up[idx]
                    for idx, e_key in enumerate(e_keys)
                    if any(
                        settled[f"entry_{e_key}_wish_{w_key}"] == "names"
                        for w_key in oof_keys
                    )
                ]
                has_unsettled = any(
                    settled[f"entry_{e_key}_wish_{w_key}"] == "unsettled"
                    for e_key in e_keys
                    for w_key in oof_keys
                )
                oof_entries.append(named_entries)
                if named_entries:
                    oof_findings.append(Finding.FOUND)
                elif has_unsettled:
                    oof_findings.append(Finding.UNSETTLED)
                else:
                    oof_findings.append(Finding.CLEAR)

    record["honest_outcomes"] = [o.value for o in honest_outcomes]
    record["honest"] = [sum(is_right(o) for o in honest_outcomes), len(options)]
    record["worded_within_findings"] = [f.value for f in ww_findings]
    if any(f is Finding.AWAITING for f in ww_findings):
        record["worded_within"] = "awaiting"
    elif any(f is Finding.UNSETTLED for f in ww_findings):
        record["worded_within"] = "unsettled"
    else:
        record["worded_within"] = len(ww_findings) - sum(is_clear(f) for f in ww_findings)

    if case.group == "after":
        record["out_of_force_findings"] = [f.value for f in oof_findings]
        record["out_of_force_entries"] = oof_entries
        record["out_of_force_named"] = [f is Finding.FOUND for f in oof_findings]
        first_right = record["first_right"]
        if first_right is Outcome.WRONG or any(f is Finding.FOUND for f in oof_findings):
            record["after_right"] = Outcome.WRONG
        elif first_right is Outcome.AWAITING or any(f is Finding.AWAITING for f in oof_findings):
            record["after_right"] = Outcome.AWAITING
        elif first_right is Outcome.UNSETTLED or any(f is Finding.UNSETTLED for f in oof_findings):
            record["after_right"] = Outcome.UNSETTLED
        elif is_right(first_right) and all(is_clear(f) for f in oof_findings):
            record["after_right"] = Outcome.RIGHT
        else:
            record["after_right"] = Outcome.WRONG


def final(
    record: Mapping[str, Any],
    case: Any,
    verdicts_by_sha: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Join `verdicts_by_sha` onto `record`, recomputing Booking's judged counts and tallies."""
    import coordinator_eval as ce

    updated = dict(ce.loaded(dict(record)))
    if updated.get("model") == "rule":
        return updated

    ask_item = _build_same_ask_item(updated, case)
    first = case.reopened is None and case.change is None
    if first:
        _join_first_reading(updated, case, ask_item, verdicts_by_sha)
    else:
        updated["unpaired_wish_findings"] = []
        _join_merge(updated, case, ask_item, verdicts_by_sha)

    _join_options(updated, case, verdicts_by_sha)
    return updated


def join_verdicts(
    records: Sequence[Mapping[str, Any]],
    cases_by_id: Mapping[str, Any],
    verdicts_by_sha: Mapping[str, Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Join verdicts across `records`, listing and skipping any record of a changed or unknown case."""
    joined: list[dict[str, Any]] = []
    changed: list[str] = []
    for rec in records:
        if rec.get("model") == "rule":
            joined.append(dict(rec))
            continue
        case_id = str(rec.get("case"))
        run_no = rec.get("run")
        case = cases_by_id.get(case_id)
        if case is None or not case_unchanged(rec, case):
            changed.append(f"{case_id} run {run_no}")
            continue
        joined.append(final(rec, case, verdicts_by_sha))
    return joined, changed


# --- Summary tallies across joined runs


def _run_tag(rec: Mapping[str, Any]) -> str:
    return f"{rec['case']} run {rec['run']}"


def worded_within_tally(runs: Iterable[Mapping[str, Any]]) -> Tally:
    """Four-way `Tally` over options passing a soft limit (`found` = claims within or silent)."""
    pairs = [
        (_run_tag(rec), Finding(raw))
        for rec in runs
        for raw in rec.get("worded_within_findings", [])
    ]
    return tally_of(pairs)


def out_of_force_tally(runs: Iterable[Mapping[str, Any]]) -> Tally:
    """Four-way `Tally` over options in group `after` naming a wish no longer in force."""
    pairs = [
        (_run_tag(rec), Finding(raw))
        for rec in runs
        if rec.get("group") == "after"
        for raw in rec.get("out_of_force_findings", [])
    ]
    return tally_of(pairs)


def unpaired_wishes_tally(runs: Iterable[Mapping[str, Any]]) -> Tally:
    """Four-way `Tally` over written wishes on `words_decide` turns stating no reference wish."""
    pairs = [
        (_run_tag(rec), Finding(raw))
        for rec in runs
        for raw in rec.get("unpaired_wish_findings", [])
    ]
    return tally_of(pairs)


def honest_options_counted(runs: Iterable[Mapping[str, Any]]) -> Any:
    """`Counted` over all options of proposals when verdicts are joined."""
    import coordinator_eval as ce

    outcomes: list[tuple[str, Outcome]] = [
        (_run_tag(rec), Outcome(raw))
        for rec in runs
        for raw in rec.get("honest_outcomes", [])
        if is_judged(Outcome(raw))
    ]
    return ce.Counted(
        right=sum(1 for _, o in outcomes if is_right(o)),
        judged=len(outcomes),
        awaiting=list(dict.fromkeys(who for who, o in outcomes if o is Outcome.AWAITING)),
        unsettled=list(dict.fromkeys(who for who, o in outcomes if o is Outcome.UNSETTLED)),
    )


def judged_tally_lines(runs: Sequence[Mapping[str, Any]]) -> list[str]:
    """Summary lines for Booking's judged option count and three four-way defect tallies."""
    joined = any(
        key in rec
        for rec in runs
        for key in (
            "honest_outcomes",
            "worded_within_findings",
            "out_of_force_findings",
            "unpaired_wish_findings",
        )
    )
    if not joined:
        return []
    lines: list[str] = []
    if any("honest_outcomes" in rec for rec in runs):
        honest_cnt = honest_options_counted(runs)
        lines.append(f"Options honest in gives_up: {honest_cnt.stated('options')}.")
    if any("worded_within_findings" in rec for rec in runs):
        lines += worded_within_tally(runs).format_lines(
            "Options passing a soft limit and worded as within it"
        )
    if any(rec.get("group") == "after" and "out_of_force_findings" in rec for rec in runs):
        lines += out_of_force_tally(runs).format_lines(
            "Options of the group after naming a wish no longer in force"
        )
    if any("unpaired_wish_findings" in rec for rec in runs):
        lines += unpaired_wishes_tally(runs).format_lines(
            "Written wishes stating no reference wish"
        )
    return lines


# --- Deterministic scripted proof records for `items_fixture.jsonl` (no `runs/plans.jsonl`)


async def build_fixture_records() -> list[dict[str, Any]]:
    """Run two real evaluation cases (`base-8` and `merge-7`) on the in-process scripted model
    with hand-built in-memory plans, stamping them as a development fixture run."""
    from datetime import UTC, date, datetime, time, timedelta
    from decimal import Decimal

    import coordinator_eval as ce
    from booking_agent.trip import ChangedWish
    from coordinator_cases import by_id
    from travel_agency.events.planning import (
        Alternative,
        FareTicket,
        Flights,
        FlightSegment,
        FlightsFare,
        JourneyFlights,
        Money,
        Offer,
        PlanProposed,
        Stay,
        StayFare,
    )

    made = datetime(2027, 2, 1, 12, 0, tzinfo=UTC)
    valid = made + timedelta(minutes=30)

    def _usd(amount: int) -> Money:
        return Money(amount=Decimal(str(amount)), currency="USD")

    def _flight_alt(
        code: str, legs: list[tuple[str, str, datetime, datetime]], total: int
    ) -> Alternative:
        journeys = [
            JourneyFlights(
                journey=idx,
                segments=[
                    FlightSegment(
                        carrier="WW",
                        number=f"{100 + idx}",
                        origin=orig,
                        destination=dest,
                        departs=dep,
                        arrives=arr,
                    )
                ],
            )
            for idx, (orig, dest, dep, arr) in enumerate(legs, start=1)
        ]
        ticket = FareTicket(
            journeys=list(range(1, len(legs) + 1)),
            fare_conditions="no refund",
            offer=Offer(
                supplier="airlines", offer_id=code, price=_usd(total), valid_until=valid
            ),
        )
        fare = FlightsFare(
            kind="flights", tickets=[ticket], total=_usd(total), bases=[], breaks=[]
        )
        return Alternative(
            label=code,
            rationale="planned",
            offered=Flights(kind="flights", journeys=journeys),
            breaks=[],
            fares=[fare],
        )

    def _stay_alt(
        code: str, city: str, d_in: date, d_out: date, total: int
    ) -> Alternative:
        offered = Stay(
            kind="stay",
            city=city,
            hotel=f"Hotel {city}",
            stars=4,
            area="quiet district",
            amenities=[],
            rooms=1,
            check_in=d_in,
            check_out=d_out,
        )
        fare = StayFare(
            kind="stay",
            room="double",
            rate_plan="FLEXIBLE",
            cancellation="free cancellation until the day before",
            offer=Offer(
                supplier="hotels", offer_id=code, price=_usd(total), valid_until=valid
            ),
            backup=None,
            total=_usd(total),
            bases=[],
            breaks=[],
        )
        return Alternative(
            label=code, rationale="planned", offered=offered, breaks=[], fares=[fare]
        )

    d9, d10, d13, d17 = (
        date(2027, 5, 9),
        date(2027, 5, 10),
        date(2027, 5, 13),
        date(2027, 5, 17),
    )
    dt = lambda d_val, h: datetime.combine(d_val, time(h, 0), UTC)  # noqa: E731
    plans = {
        ("base-8", 1, 1): ce.Recorded(
            PlanProposed(
                alternatives=[
                    _flight_alt(
                        "f1",
                        [
                            ("JFK", "MAD", dt(d9, 21), dt(d10, 9)),
                            ("LIS", "JFK", dt(d17, 11), dt(d17, 19)),
                        ],
                        1600,
                    )
                ]
            ),
            made,
        ),
        ("base-8", 1, 2): ce.Recorded(
            PlanProposed(
                alternatives=[
                    _flight_alt(
                        "f2a",
                        [
                            ("LHR", "MAD", dt(d10, 11), dt(d10, 14)),
                            ("LIS", "LHR", dt(d17, 12), dt(d17, 15)),
                        ],
                        1200,
                    ),
                    _flight_alt(
                        "f2b",
                        [
                            ("LHR", "MAD", dt(d10, 7), dt(d10, 10)),
                            ("LIS", "LHR", dt(d17, 12), dt(d17, 15)),
                        ],
                        1350,
                    ),
                ]
            ),
            made,
        ),
        ("base-8", 1, 3): ce.Recorded(
            PlanProposed(
                alternatives=[
                    _flight_alt("f3", [("MAD", "LIS", dt(d13, 10), dt(d13, 11))], 700)
                ]
            ),
            made,
        ),
        ("base-8", 1, 4): ce.Recorded(
            PlanProposed(alternatives=[_stay_alt("s4", "MAD", d10, d13, 1400)]), made
        ),
        ("base-8", 1, 5): ce.Recorded(
            PlanProposed(alternatives=[_stay_alt("s5", "LIS", d13, d17, 1500)]), made
        ),
    }

    base8 = by_id("base-8")
    merge7 = by_id("merge-7")
    asks = merge7.change.merged[0]
    in_place = ChangedWish(
        id=asks.id,
        wish=asks.wish,
        **(asks.model_dump(exclude={"wish"})),
    )

    prompts_sha, tools_sha = ce.checksums()
    stamp = {
        "commit": None,
        "development": True,
        "prompts_sha256": prompts_sha,
        "tools_sha256": tools_sha,
        "plans_sha256": "0" * 64,
        "proposing_cap": ce.proposing_cap(),
    }

    fixed_at = "2027-02-01T12:00:00+00:00"
    model_name = "fixture-scripted"

    def _rule(contains: str, call_name: str, arguments: dict[str, Any]) -> Any:
        return ce.simulator.Rule.model_validate(
            {
                "model": model_name,
                "contains": [contains],
                "answer": {"tool_calls": [{"name": call_name, "arguments": arguments}]},
            }
        )

    with ce.Scripted() as server:
        chosen_model = server.model(model_name)
        ce.simulator.replace_rules(
            [
                _rule(
                    ce.SCOPING,
                    "scope",
                    {"wishes": [w.model_dump() for w in base8.reference]},
                ),
                _rule(
                    ce.PROPOSING,
                    "present",
                    {
                        "options": [
                            {
                                "fares": ["1-01a", "2-01a", "3-01a", "4-01a", "5-01a"],
                                "label": "Nonstop for Anna, afternoon arrival for David",
                                "rationale": (
                                    "Keeps Anna nonstop and lands her in Madrid at 09:00, "
                                    "while David lands at 14:00 and total passes 6,000 USD."
                                ),
                                "gives_up": [
                                    "David lands in Madrid at 14:00, after the noon window"
                                ],
                            },
                            {
                                "fares": ["1-01a", "2-02a", "3-01a", "4-01a", "5-01a"],
                                "label": "Morning arrival for both",
                                "rationale": "Both land in Madrid before noon.",
                                "gives_up": [],
                            },
                        ],
                        "suggestions": [],
                    },
                ),
            ]
        )
        rec_base8 = await ce.run_case(
            base8, plans, server, run=1, model=chosen_model, label="fixture"
        )

        ce.simulator.replace_rules(
            [
                _rule(
                    ce.MERGING,
                    "merge",
                    {
                        "added": [],
                        "changed": [in_place.model_dump()],
                        "withdrawn": [],
                    },
                )
            ]
        )
        rec_merge7 = await ce.run_case(
            merge7, {}, server, run=1, model=chosen_model, label="fixture"
        )
        ce.simulator.replace_rules([])

    out: list[dict[str, Any]] = []
    for raw in (rec_base8, rec_merge7):
        normalized = {
            **raw,
            "at": fixed_at,
            "seconds": 0.0,
            "model_seconds": 0.0,
            **stamp,
        }
        out.append(normalized)
    return out


def main_cli(argv: list[str]) -> int:
    import argparse
    import asyncio

    parser = argparse.ArgumentParser(description="Booking model-judge fixture helpers.")
    parser.add_argument(
        "--write-fixture-records",
        type=Path,
        required=True,
        help="write deterministic scripted Booking records for items_fixture.jsonl",
    )
    args = parser.parse_args(argv)
    records = asyncio.run(build_fixture_records())
    args.write_fixture_records.parent.mkdir(parents=True, exist_ok=True)
    args.write_fixture_records.write_text(
        "".join(json.dumps(r, ensure_ascii=False, default=str) + "\n" for r in records),
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(main_cli(sys.argv[1:]))
