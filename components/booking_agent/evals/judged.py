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
    """Dynamic strict model requiring every exact unit key of `same_ask`."""
    rubric = item["rubric"]
    lists = item["lists"]
    fields: dict[str, Any] = {}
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
    """Reason a counted whole reading, or one of records of no stamp, refuses `verdict_rows`, or
    None when valid."""
    if any(bool(row.get("development")) for row in verdict_rows):
        return "development verdicts joined to a run that is not a development run."
    by_rubric: dict[str, set[str]] = {}
    for row in verdict_rows:
        rubric_name = str(row["rubric"])
        by_rubric.setdefault(rubric_name, set()).add(str(row["request_sha256"]))
        if rubric_name == "same_ask":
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


def items_of(
    record: Mapping[str, Any],
    case: Any,
    *,
    include_rule: bool = False,
) -> list[dict[str, Any]]:
    """Build the `same_ask` item due, where one is, for `record` against `case`."""
    if not include_rule and record.get("model") == "rule":
        return []
    ask_item = _build_same_ask_item(record, case)
    return [] if ask_item is None else [ask_item]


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


def unpaired_wishes_tally(runs: Iterable[Mapping[str, Any]]) -> Tally:
    """Four-way `Tally` over written wishes on `words_decide` turns stating no reference wish."""
    pairs = [
        (_run_tag(rec), Finding(raw))
        for rec in runs
        for raw in rec.get("unpaired_wish_findings", [])
    ]
    return tally_of(pairs)


def judged_tally_lines(runs: Sequence[Mapping[str, Any]]) -> list[str]:
    """Summary lines of the four-way tally read from joined verdicts; none where none is joined."""
    if not any("unpaired_wish_findings" in rec for rec in runs):
        return []
    return unpaired_wishes_tally(runs).format_lines("Written wishes stating no reference wish")


# --- Deterministic scripted proof records for `items_fixture.jsonl` (no `runs/plans.jsonl`)


async def build_fixture_records() -> list[dict[str, Any]]:
    """Run two real evaluation cases, a first reading (`owners-3`) and a merge (`merge-7`), on the
    in-process scripted model, stamping them as a development fixture run. Neither is planned."""
    import coordinator_eval as ce
    from booking_agent.trip import ChangedWish
    from coordinator_cases import by_id

    owners3 = by_id("owners-3")
    merge7 = by_id("merge-7")
    asks = merge7.change.merged[0]
    in_place = ChangedWish(
        id=asks.id,
        wish=asks.wish,
        **(asks.model_dump(exclude={"wish"})),
    )
    turns = (
        (owners3, ce.SCOPING, "scope", {"wishes": [w.model_dump() for w in owners3.reference]}),
        (
            merge7,
            ce.MERGING,
            "merge",
            {"added": [], "changed": [in_place.model_dump()], "withdrawn": []},
        ),
    )

    prompts_sha, tools_sha = ce.checksums()
    stamp = {
        "at": "2027-02-01T12:00:00+00:00",
        "seconds": 0.0,
        "model_seconds": 0.0,
        "commit": None,
        "development": True,
        "prompts_sha256": prompts_sha,
        "tools_sha256": tools_sha,
        "plans_sha256": "0" * 64,
        "proposing_cap": ce.proposing_cap(),
    }
    model_name = "fixture-scripted"

    out: list[dict[str, Any]] = []
    with ce.Scripted() as server:
        chosen_model = server.model(model_name)
        for case, contains, call_name, arguments in turns:
            rule = ce.simulator.Rule.model_validate(
                {
                    "model": model_name,
                    "contains": [contains],
                    "answer": {"tool_calls": [{"name": call_name, "arguments": arguments}]},
                }
            )
            ce.simulator.replace_rules([rule])
            record = await ce.run_case(
                case, {}, server, run=1, model=chosen_model, label="fixture"
            )
            out.append({**record, **stamp})
        ce.simulator.replace_rules([])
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
