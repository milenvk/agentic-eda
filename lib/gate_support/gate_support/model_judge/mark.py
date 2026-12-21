"""Single-key terminal marking of held or development items, blind to `meta` and verdicts."""

from __future__ import annotations

import sys
import termios
import tty
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from gate_support.model_judge import items, rubrics


def _default_read_key() -> str:
    if not sys.stdin.isatty():
        line = sys.stdin.readline()
        return line.strip()[:1] if line else "q"
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        return sys.stdin.read(1)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def _default_write_out(text: str) -> None:
    sys.stdout.write(text)
    sys.stdout.flush()


def mark_items(
    items_list: Sequence[items.Item],
    out_path: Path,
    *,
    marked_by: Literal["hand", "builder"] = "hand",
    read_key: Callable[[], str] | None = None,
    write_out: Callable[[str], None] | None = None,
) -> int:
    """Interactively mark `items_list` one unit at a time with single-key input, undo, and resume."""
    reader = _default_read_key if read_key is None else read_key
    writer = _default_write_out if write_out is None else write_out

    existing = items.read_marks(out_path)
    done = {(m.item_id, m.item_sha256) for m in existing}
    total = len(items_list)

    for idx, it in enumerate(items_list, start=1):
        sha = it.content_sha256()
        if (it.item_id, sha) in done:
            continue
        rubric = rubrics.get_rubric(it.rubric)
        units = rubric.build_units(it)
        writer(f"\n=== [{idx}/{total}] {it.rubric} :: {it.item_id} ===\n")
        writer(f"{rubric.render_item(it)}\n\n")

        chosen: dict[str, str] = {}
        u_idx = 0
        while u_idx < len(units):
            spec = units[u_idx]
            options = "  ".join(f"[{n}] {choice}" for n, choice in enumerate(spec.choices, start=1))
            writer(
                f"  ({u_idx + 1}/{len(units)}) {spec.key}: {spec.description}\n"
                f"    {options}   (u: undo, q: quit) > "
            )
            key = reader()
            writer(f"{key}\n")
            if key in ("q", "Q", "\x03", "\x04"):
                writer("Stopped; marks completed so far are saved.\n")
                return 0
            if key in ("u", "U"):
                if u_idx > 0:
                    u_idx -= 1
                    chosen.pop(units[u_idx].key, None)
                continue
            if key.isdigit():
                pick = int(key)
                if 1 <= pick <= len(spec.choices):
                    chosen[spec.key] = spec.choices[pick - 1]
                    u_idx += 1
                    continue
            writer("    Press a listed number, u to undo, or q to quit.\n")

        record = items.Mark(
            item_id=it.item_id,
            rubric=it.rubric,
            item_sha256=sha,
            marked_by=marked_by,
            at=datetime.now(UTC).isoformat(),
            values=chosen,
        )
        items.append_jsonl(out_path, record)
        done.add((it.item_id, sha))
        writer(f"  Saved mark for {it.item_id}.\n")

    return 0
