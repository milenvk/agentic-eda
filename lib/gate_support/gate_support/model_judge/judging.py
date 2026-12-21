"""Multi-vote judging pass: unit-by-unit majority, resume, cost cap, freeze check, and exit codes."""

from __future__ import annotations

import asyncio
import sys
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from gate_support.model_judge import ask as ask_module, freeze, items, prices, request, rubrics
from gate_support.model_judge.ask import UnmeasuredVote, ask
from gate_support.model_judge.freeze import capture_freeze_sha256

OK = 0
REFUSED = 2
CAPPED = 3
UNMEASURED = 5
MISSED = 6


def settle_votes(
    unit_specs: Sequence[rubrics.UnitSpec], votes: Sequence[items.Vote]
) -> tuple[dict[str, str], bool]:
    """Settle each unit by strict majority across `votes`; ties or 3-way splits give `unsettled`."""
    if not votes:
        raise ValueError("settle_votes requires at least one vote")
    needed = len(votes) // 2 + 1
    settled: dict[str, str] = {}
    unanimous = True
    for spec in unit_specs:
        chosen = [str(vote.answer[spec.key]["value"]) for vote in votes]
        counts = Counter(chosen)
        top_value, top_count = counts.most_common(1)[0]
        settled[spec.key] = top_value if top_count >= needed else "unsettled"
        if len(counts) > 1:
            unanimous = False
    return settled, unanimous


async def judge_items(
    items_list: Sequence[items.Item],
    *,
    out: Path,
    votes: int | None = None,
    model: str | None = None,
    cap: float | None = None,
    spent_in: Sequence[Path] = (),
    validation_dir: Path | None = None,
) -> int:
    """Run the model judge over `items_list`, writing each `Verdict` to `out` as it finishes."""
    chosen_model = request.configured_model(model)
    spent = 0.0
    if cap is not None:
        try:
            prices.priced(chosen_model)
            spent += prices.spent_in_files(spent_in)
        except prices.JudgeRefused as err:
            print(f"Refused: {err}", file=sys.stderr)
            return REFUSED

    try:
        rubric_names = {it.rubric for it in items_list}
        for name in rubric_names:
            rubrics.get_rubric(name)
        freezes = {name: capture_freeze_sha256(name, model=chosen_model) for name in rubric_names}
    except prices.JudgeRefused as err:
        print(f"Refused: {err}", file=sys.stderr)
        return REFUSED

    existing = items.read_verdicts(out) if out.exists() else []
    for prev in existing:
        expected_freeze = freezes.get(prev.rubric)
        if expected_freeze is None:
            try:
                expected_freeze = capture_freeze_sha256(prev.rubric, model=chosen_model)
            except prices.JudgeRefused as err:
                print(f"Refused: {err}", file=sys.stderr)
                return REFUSED
            freezes[prev.rubric] = expected_freeze
        if prev.request_sha256 != expected_freeze:
            print(
                f"Refused: {out} holds verdicts under freeze {prev.request_sha256[:12]}, "
                f"not current {expected_freeze[:12]}",
                file=sys.stderr,
            )
            return REFUSED

    if cap is not None and existing and all(p.resolve() != out.resolve() for p in spent_in if p.exists()):
        try:
            spent += prices.spent_on(existing, str(out))
        except prices.JudgeRefused as err:
            print(f"Refused: {err}", file=sys.stderr)
            return REFUSED

    is_dev = {}
    for name, freeze_sha in freezes.items():
        entry = freeze.validated_entry(name, validation_dir)
        is_dev[name] = entry is None or entry.get("request_sha256") != freeze_sha

    done = {(prev.item_id, prev.item_sha256) for prev in existing}
    total = len(items_list)
    completed = sum(1 for it in items_list if (it.item_id, it.content_sha256()) in done)
    if completed and completed < total:
        print(f"Resuming: {completed}/{total} items already judged", file=sys.stderr, flush=True)

    for it in items_list:
        sha = it.content_sha256()
        if (it.item_id, sha) in done:
            continue
        rubric = rubrics.get_rubric(it.rubric)
        n_votes = rubric.default_votes if votes is None else votes
        call_data = request.request_of(it.rubric, it, model=chosen_model)
        collected: list[items.Vote] = []
        limit_cost = prices.vote_at_the_limit(chosen_model, rubric.max_tokens) if cap is not None else 0.0

        if cap is None or spent + n_votes * limit_cost <= cap:
            try:
                results = await asyncio.gather(*(ask(call_data) for _ in range(n_votes)))
            except UnmeasuredVote as err:
                print(f"Unmeasured vote: {err}", file=sys.stderr)
                return UNMEASURED
            for res in results:
                if cap is not None:
                    spent += prices.request_cost(res.model, res.input_tokens, res.output_tokens)
                collected.append(
                    items.Vote(
                        model=res.model,
                        input_tokens=res.input_tokens,
                        output_tokens=res.output_tokens,
                        seconds=res.seconds,
                        answer=res.answer,
                    )
                )
        else:
            for _ in range(n_votes):
                if spent + limit_cost > cap:
                    print(
                        f"Stopped before cap ({spent:.4f} + {limit_cost:.4f} > {cap:.4f} USD)",
                        file=sys.stderr,
                    )
                    return CAPPED
                try:
                    res = await ask(call_data)
                except UnmeasuredVote as err:
                    print(f"Unmeasured vote: {err}", file=sys.stderr)
                    return UNMEASURED
                spent += prices.request_cost(res.model, res.input_tokens, res.output_tokens)
                collected.append(
                    items.Vote(
                        model=res.model,
                        input_tokens=res.input_tokens,
                        output_tokens=res.output_tokens,
                        seconds=res.seconds,
                        answer=res.answer,
                    )
                )

        unit_specs = rubric.build_units(it)
        settled, unanimous = settle_votes(unit_specs, collected)
        verdict = items.Verdict(
            item_id=it.item_id,
            rubric=it.rubric,
            item_sha256=sha,
            request_sha256=freezes[it.rubric],
            development=is_dev[it.rubric],
            at=datetime.now(UTC).isoformat(),
            votes_asked=n_votes,
            votes=collected,
            settled=settled,
            unanimous=unanimous,
        )
        items.append_jsonl(out, verdict)
        done.add((it.item_id, sha))
        completed += 1
        cost_note = f" ({spent:.4f} USD)" if cap is not None else ""
        print(f"[{completed}/{total}] {it.item_id}{cost_note}", file=sys.stderr, flush=True)

    return OK
