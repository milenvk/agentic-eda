"""Script-disjoint sampling, exact one-sided binomial bounds, and per-rubric validation bars."""

from __future__ import annotations

import math
import random
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from gate_support.model_judge import items, rubrics
from gate_support.model_judge.prices import JudgeRefused


def clopper_pearson_lower(k: int, n: int, alpha: float = 0.05) -> float:
    """Exact one-sided (1 - alpha) Clopper-Pearson lower bound on a binomial proportion k of n."""
    if n <= 0 or k <= 0:
        return 0.0
    if k >= n:
        return alpha ** (1.0 / n)

    low, high = 0.0, 1.0
    for _ in range(80):
        mid = (low + high) / 2.0
        upper_tail = sum(
            math.comb(n, j) * (mid**j) * ((1.0 - mid) ** (n - j)) for j in range(k, n + 1)
        )
        if upper_tail > alpha:
            high = mid
        else:
            low = mid
    return (low + high) / 2.0


def sample_pool(
    pool: Sequence[items.Item],
    *,
    dev_count: int,
    held_count: int,
    seed: int,
    stratify_by: str | None = None,
    must_include_held: Sequence[str] = (),
) -> tuple[list[items.Item], list[items.Item]]:
    """Draw disjoint development and held sets with at most one item per script."""
    by_script: dict[str, list[items.Item]] = defaultdict(list)
    by_id: dict[str, items.Item] = {}
    for it in pool:
        if "script" not in it.meta:
            raise JudgeRefused(f"item {it.item_id!r} lacks meta['script']")
        script = str(it.meta["script"])
        by_script[script].append(it)
        by_id[it.item_id] = it

    rng = random.Random(seed)
    held: list[items.Item] = []
    used_scripts: set[str] = set()

    for req_id in must_include_held:
        if req_id not in by_id:
            raise JudgeRefused(f"must_include_held item {req_id!r} stands in no row of the pool")
        chosen = by_id[req_id]
        script = str(chosen.meta["script"])
        if script in used_scripts:
            raise JudgeRefused(f"two must_include_held items share script {script!r}")
        held.append(chosen)
        used_scripts.add(script)

    if len(held) > held_count:
        raise JudgeRefused(f"must_include_held count {len(held)} exceeds held_count {held_count}")

    buckets: dict[str, list[items.Item]] = defaultdict(list)
    for script in sorted(by_script):
        if script in used_scripts:
            continue
        candidates = sorted(by_script[script], key=lambda row: row.item_id)
        picked = rng.choice(candidates)
        stratum = str(picked.meta.get(stratify_by, "")) if stratify_by else ""
        buckets[stratum].append(picked)

    stratum_keys = sorted(buckets)
    for key in stratum_keys:
        rng.shuffle(buckets[key])

    def draw_round_robin(target: int) -> list[items.Item]:
        drawn: list[items.Item] = []
        while len(drawn) < target and any(buckets[k] for k in stratum_keys):
            for key in stratum_keys:
                if buckets[key] and len(drawn) < target:
                    drawn.append(buckets[key].pop(0))
        return drawn

    dev = draw_round_robin(dev_count)
    held.extend(draw_round_robin(held_count - len(held)))
    return dev, held


@dataclass(frozen=True)
class BarLine:
    """One evaluated criterion of a rubric's validation bar."""

    name: str
    passed: int
    total: int
    met: bool
    lower_bound_95: float | None
    detail: str


@dataclass(frozen=True)
class BarReport:
    """Full validation report for one rubric on its held and built sets."""

    rubric: str
    met: bool
    held_readings: int
    lines: tuple[BarLine, ...]

    def format_text(self) -> str:
        header = f"Rubric {self.rubric}: {'PASS' if self.met else 'FAIL'}"
        if self.held_readings > 1:
            header += f" (held set read {self.held_readings} times)"
        body = [header]
        for line in self.lines:
            status = "ok" if line.met else "MISSED"
            bound = (
                f", 95% one-sided lower bound {line.lower_bound_95 * 100:.1f}%"
                if line.lower_bound_95 is not None
                else ""
            )
            body.append(f"  [{status}] {line.name}: {line.passed}/{line.total}{bound} ({line.detail})")
        return "\n".join(body)


def _valid_three_vote_verdict(verdict: items.Verdict | None) -> bool:
    return verdict is not None and verdict.votes_asked == 3 and len(verdict.votes) == 3


def _built_defect_caught(
    rubric: rubrics.Rubric, item: items.Item, mark: items.Mark, verdict: items.Verdict
) -> bool:
    if not _valid_three_vote_verdict(verdict):
        return False
    if "unsettled" in verdict.settled.values():
        return False
    if rubric.is_clean(item, verdict.settled):
        return False
    baseline = {spec.key: spec.choices[0] for spec in rubric.build_units(item)}
    if not rubric.is_clean(item, baseline):
        return verdict.settled == mark.values
    for key, expected_val in mark.values.items():
        actual_val = verdict.settled.get(key)
        if actual_val is None or actual_val == "unsettled":
            return False
        expected_clean = rubric.is_clean(item, {**baseline, key: expected_val})
        actual_clean = rubric.is_clean(item, {**baseline, key: actual_val})
        if not expected_clean:
            if actual_val != expected_val:
                return False
        elif not actual_clean:
            return False
    return True


def evaluate_bar(
    rubric_name: str,
    *,
    held_items: Sequence[items.Item],
    built_items: Sequence[items.Item],
    marks: Sequence[items.Mark],
    verdicts: Sequence[items.Verdict],
    flips: Sequence[items.FlipMark] = (),
    min_held: int | None = None,
    has_flips: bool | None = None,
    held_readings: int = 1,
) -> BarReport:
    """Evaluate all lines of `rubric_name`'s validation bar on its own sets alone."""
    rubric = rubrics.get_rubric(rubric_name)
    req_held = rubric.min_held if min_held is None else min_held
    check_flips = rubric.has_flips if has_flips is None else has_flips

    verdict_by_sha: dict[str, items.Verdict] = {}
    for v in verdicts:
        if v.rubric != rubric_name:
            continue
        prev = verdict_by_sha.get(v.item_sha256)
        if prev is not None and (
            prev.settled != v.settled
            or prev.votes_asked != v.votes_asked
            or prev.request_sha256 != v.request_sha256
        ):
            raise JudgeRefused(
                f"conflicting verdicts for {rubric_name!r} item_sha256 {v.item_sha256[:12]}"
            )
        verdict_by_sha[v.item_sha256] = v

    mark_by_key = {(m.item_id, m.item_sha256): m for m in marks if m.rubric == rubric_name}

    # 1. Held scripts
    held_agreed = 0
    for it in held_items:
        sha = it.content_sha256()
        mark = mark_by_key.get((it.item_id, sha))
        verdict = verdict_by_sha.get(sha)
        if mark is None or mark.marked_by != "hand" or not _valid_three_vote_verdict(verdict):
            continue
        assert verdict is not None
        if "unsettled" in verdict.settled.values():
            continue
        if mark.adjudication == "judge_wrong":
            continue
        if verdict.settled == mark.values or mark.adjudication == "judge_right":
            held_agreed += 1

    n_held = len(held_items)
    held_met = n_held >= req_held and held_agreed == n_held
    lines: list[BarLine] = [
        BarLine(
            name="held scripts",
            passed=held_agreed,
            total=n_held,
            met=held_met,
            lower_bound_95=clopper_pearson_lower(held_agreed, n_held) if n_held else 0.0,
            detail=f"need all {n_held} agreed and at least {req_held} scripts",
        )
    ]

    # 2 & 3. Built defects (30) and built with none (15)
    defect_items: list[tuple[items.Item, items.Mark]] = []
    clean_items: list[tuple[items.Item, items.Mark]] = []
    for it in built_items:
        key = (it.item_id, it.content_sha256())
        mark = mark_by_key.get(key)
        if mark is None or mark.marked_by != "built":
            raise JudgeRefused(f"built item {it.item_id!r} lacks a construction mark")
        if mark.expected_defect:
            defect_items.append((it, mark))
        else:
            clean_items.append((it, mark))

    caught = 0
    for it, mark in defect_items:
        verdict = verdict_by_sha.get(it.content_sha256())
        if verdict is not None and _built_defect_caught(rubric, it, mark, verdict):
            caught += 1
    n_defects = len(defect_items)
    defects_met = n_defects == 30 and (n_defects - caught) <= 1
    lines.append(
        BarLine(
            name="built defects",
            passed=caught,
            total=n_defects,
            met=defects_met,
            lower_bound_95=clopper_pearson_lower(caught, n_defects) if n_defects else 0.0,
            detail="need 30 items and at most 1 not caught",
        )
    )

    clean_passed = 0
    for it, mark in clean_items:
        verdict = verdict_by_sha.get(it.content_sha256())
        if _valid_three_vote_verdict(verdict) and rubric.is_clean(it, verdict.settled):  # type: ignore[union-attr]
            clean_passed += 1
    n_clean = len(clean_items)
    clean_met = n_clean == 15 and (n_clean - clean_passed) <= 1
    lines.append(
        BarLine(
            name="built with none",
            passed=clean_passed,
            total=n_clean,
            met=clean_met,
            lower_bound_95=clopper_pearson_lower(clean_passed, n_clean) if n_clean else 0.0,
            detail="need 15 items and at most 1 not passed",
        )
    )

    # 4. Flips against earlier pattern (where the rubric replaces one)
    if check_flips:
        dedup_flips: dict[tuple[str, str], items.FlipMark] = {}
        for f in flips:
            if f.rubric != rubric_name:
                continue
            fkey = (f.item_id, f.item_sha256)
            prev_f = dedup_flips.get(fkey)
            if prev_f is not None and prev_f.adjudication != f.adjudication:
                raise JudgeRefused(
                    f"conflicting flip adjudications for {f.item_id!r} ({f.item_sha256[:12]})"
                )
            dedup_flips[fkey] = f
        rubric_flips = list(dedup_flips.values())
        judge_wrong_flips = sum(1 for f in rubric_flips if f.adjudication != "judge_right")
        n_flips = len(rubric_flips)
        flips_ok = n_flips - judge_wrong_flips
        flips_met = judge_wrong_flips <= 1
        lines.append(
            BarLine(
                name="pool flips",
                passed=flips_ok,
                total=n_flips,
                met=flips_met,
                lower_bound_95=None,
                detail=f"{judge_wrong_flips} classed not judge_right (at most 1 allowed)",
            )
        )

    # 5. Three-vote unanimity across held + built
    all_eval_items = [*held_items, *built_items]
    n_all = len(all_eval_items)
    unanimous_count = 0
    for it in all_eval_items:
        verdict = verdict_by_sha.get(it.content_sha256())
        if _valid_three_vote_verdict(verdict) and verdict.unanimous:  # type: ignore[union-attr]
            unanimous_count += 1
    non_unanimous = n_all - unanimous_count
    unanimity_met = n_all > 0 and non_unanimous <= math.floor(0.10 * n_all + 1e-9)
    lines.append(
        BarLine(
            name="three-vote unanimity",
            passed=unanimous_count,
            total=n_all,
            met=unanimity_met,
            lower_bound_95=None,
            detail=f"{non_unanimous} non-unanimous of {n_all} (at most 10% allowed)",
        )
    )

    return BarReport(
        rubric=rubric_name,
        met=all(line.met for line in lines),
        held_readings=held_readings,
        lines=tuple(lines),
    )
