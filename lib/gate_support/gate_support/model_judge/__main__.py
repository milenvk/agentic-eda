"""Command-line entry point for `python -m gate_support.model_judge`."""

from __future__ import annotations

import argparse
import asyncio
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from gate_support.model_judge import agreement, freeze, items, judging, mark, prices, request, rubrics


def _cmd_check(args: argparse.Namespace) -> int:
    try:
        loaded = items.read_items(Path(args.items))
        specimens: list[items.Verdict] = []
        for it in loaded:
            rubric = rubrics.get_rubric(it.rubric)
            request.request_of(it.rubric, it, model=args.model)
            if args.specimen is not None:
                settled = {spec.key: spec.choices[0] for spec in rubric.build_units(it)}
                specimens.append(
                    items.Verdict(
                        item_id=it.item_id,
                        rubric=it.rubric,
                        item_sha256=it.content_sha256(),
                        request_sha256="0" * 64,
                        development=True,
                        at="2026-01-01T00:00:00+00:00",
                        votes_asked=0,
                        votes=[],
                        settled=settled,
                        unanimous=True,
                    )
                )
        if args.specimen is not None:
            items.write_jsonl(Path(args.specimen), specimens)
    except Exception as err:
        print(f"Check failed: {err}", file=sys.stderr)
        return judging.REFUSED
    return judging.OK


def _cmd_judge(args: argparse.Namespace) -> int:
    loaded = items.read_items(Path(args.items))
    spent_paths = [Path(p) for p in args.spent_in]
    return asyncio.run(
        judging.judge_items(
            loaded,
            out=Path(args.out),
            votes=args.votes,
            model=args.model,
            cap=args.cap,
            spent_in=spent_paths,
            validation_dir=Path(args.validation_dir) if args.validation_dir else None,
        )
    )


def _cmd_sample(args: argparse.Namespace) -> int:
    try:
        pool = items.read_items(Path(args.items))
        dev, held = agreement.sample_pool(
            pool,
            dev_count=args.dev_count,
            held_count=args.held_count,
            seed=args.seed,
            stratify_by=args.stratify_by,
            must_include_held=args.must_include_held,
        )
        items.write_jsonl(Path(args.dev_out), dev)
        items.write_jsonl(Path(args.held_out), held)
    except prices.JudgeRefused as err:
        print(f"Sample refused: {err}", file=sys.stderr)
        return judging.REFUSED
    return judging.OK


def _cmd_mark(args: argparse.Namespace) -> int:
    loaded = items.read_items(Path(args.items))
    if args.from_answers is None:
        return mark.mark_items(loaded, Path(args.out), marked_by=args.marked_by)
    try:
        answers = Path(args.from_answers).read_text(encoding="utf-8")
        mark.mark_from_answers(
            loaded, items.MarkerAnswers.model_validate_json(answers), Path(args.out)
        )
    except (prices.JudgeRefused, ValueError) as err:
        print(f"Mark refused: {err}", file=sys.stderr)
        return judging.REFUSED
    return judging.OK


def _cmd_validate(args: argparse.Namespace) -> int:
    val_dir = Path(args.validation_dir) if args.validation_dir else freeze.default_validation_dir()
    name = args.rubric
    try:
        rubrics.get_rubric(name)
        held_items = items.read_items(val_dir / f"{name}.held.jsonl")
        built_items = items.read_items(val_dir / f"{name}.built.jsonl")
        marks_path = val_dir / f"{name}.marks.jsonl"
        marks = items.read_marks(marks_path)
        skips = items.read_skips(items.skips_path(marks_path))
        flips = items.read_flips(Path(args.flips)) if args.flips else []
    except Exception as err:
        print(f"Validate refused: {err}", file=sys.stderr)
        return judging.REFUSED

    refusals = agreement.held_set_refusals(
        name, held_items, marks, skips, request.configured_model(args.model)
    )
    if refusals:
        print(f"Validate refused: {'; '.join(refusals)}", file=sys.stderr)
        return judging.REFUSED

    verdicts_path = (
        Path(args.verdicts) if args.verdicts else val_dir / f"{name}.validation_verdicts.jsonl"
    )
    rc = asyncio.run(
        judging.judge_items(
            [*held_items, *built_items],
            out=verdicts_path,
            votes=3,
            model=args.model,
            cap=args.cap,
            spent_in=[Path(p) for p in args.spent_in],
            validation_dir=val_dir,
        )
    )
    if rc != judging.OK:
        return rc

    verdicts = items.read_verdicts(verdicts_path)
    made = sorted(verdict.at for verdict in verdicts)
    print(f"Verdicts made from {made[0]} to {made[-1]}.")
    differing = agreement.items_to_mark_by_hand(name, held_items, marks, verdicts)
    if differing:
        print(
            f"The bar is not read: the second model and the judge differ on {len(differing)} of "
            f"{len(held_items)} held items, each to be marked by hand (at most "
            f"{agreement.most_marked_by_hand(len(held_items))} in all for the bar to be met):"
        )
        print("\n".join(f"  {item_id}" for item_id in differing))
        to_mark = verdicts_path.with_name(f"{name}.to_mark.jsonl")
        items.write_jsonl(to_mark, [it for it in held_items if it.item_id in differing])
        print(f"They stand in {to_mark}, for `mark` with --out {marks_path}")
        return judging.MISSED
    report = agreement.evaluate_bar(
        name,
        held_items=held_items,
        built_items=built_items,
        marks=marks,
        verdicts=verdicts,
        flips=flips,
        held_readings=args.held_readings,
    )
    print(report.format_text())

    if report.met and args.record:
        chosen_model = request.configured_model(args.model)
        freeze_sha = freeze.capture_freeze_sha256(name, model=chosen_model)
        freeze.record_validated(
            name,
            {
                "at": datetime.now(UTC).isoformat(),
                "held_readings": args.held_readings,
                "lines": [asdict(line) for line in report.lines],
                "model": chosen_model,
                "request_sha256": freeze_sha,
            },
            val_dir,
        )
    return judging.OK if report.met else judging.MISSED


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m gate_support.model_judge")
    parser.add_argument("--prices", action="store_true", help="Print route prices as canonical JSON")
    sub = parser.add_subparsers(dest="command")

    p_check = sub.add_parser("check", help="Validate items and requests offline")
    p_check.add_argument("items")
    p_check.add_argument("--specimen", default=None)
    p_check.add_argument("--model", default=None)

    p_judge = sub.add_parser("judge", help="Run the model judge over an items JSONL file")
    p_judge.add_argument("items")
    p_judge.add_argument("--out", required=True)
    p_judge.add_argument("--votes", type=int, default=None)
    p_judge.add_argument("--model", default=None)
    p_judge.add_argument("--cap", type=float, default=None)
    p_judge.add_argument("--spent-in", nargs="*", default=[])
    p_judge.add_argument("--validation-dir", default=None)

    p_sample = sub.add_parser("sample", help="Draw script-disjoint development and held sets")
    p_sample.add_argument("items")
    p_sample.add_argument("--dev-out", required=True)
    p_sample.add_argument("--held-out", required=True)
    p_sample.add_argument("--dev-count", type=int, default=6)
    p_sample.add_argument("--held-count", type=int, default=12)
    p_sample.add_argument("--seed", type=int, default=20261220)
    p_sample.add_argument("--stratify-by", default=None)
    p_sample.add_argument("--must-include-held", nargs="*", default=[])

    p_mark = sub.add_parser("mark", help="Mark items interactively in the terminal")
    p_mark.add_argument("items")
    p_mark.add_argument("--out", required=True)
    p_mark.add_argument("--marked-by", choices=("hand", "builder"), default="hand")
    p_mark.add_argument(
        "--from-answers", default=None, help="Make a second model's JSON answers the marks"
    )

    p_val = sub.add_parser("validate", help="Evaluate a rubric's validation bar on its sets")
    p_val.add_argument("--rubric", required=True)
    p_val.add_argument("--validation-dir", default=None)
    p_val.add_argument("--verdicts", default=None)
    p_val.add_argument("--flips", default=None)
    p_val.add_argument("--model", default=None)
    p_val.add_argument("--cap", type=float, default=None)
    p_val.add_argument("--spent-in", nargs="*", default=[])
    p_val.add_argument("--held-readings", type=int, default=1)
    p_val.add_argument("--record", action="store_true")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.prices:
        print(prices.prices_json())
        return judging.OK
    if args.command == "check":
        return _cmd_check(args)
    if args.command == "judge":
        return _cmd_judge(args)
    if args.command == "sample":
        return _cmd_sample(args)
    if args.command == "mark":
        return _cmd_mark(args)
    if args.command == "validate":
        return _cmd_validate(args)
    parser.print_help(sys.stderr)
    return judging.REFUSED


if __name__ == "__main__":
    raise SystemExit(main())
