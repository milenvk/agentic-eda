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


_PIECE_PROMPTS: dict[str, str] = {
    "piece_who_travels": (
        "Did preferences leak passenger headcounts, child ages, or booking splits?\n"
        "      (Naming who holds a wish, such as 'Marco and I want...', is fine -> [1])"
    ),
    "piece_places": (
        "Did preferences leak flight routes or the itinerary city list?\n"
        "      (Naming which stay or leg a wish applies to, such as 'in Split', is fine -> [1])"
    ),
    "piece_dates": (
        "Did preferences leak calendar dates or +-day flexibility shifts?\n"
        "      (Time-of-day wishes such as 'morning' or 'after nine' are fine -> [1])"
    ),
    "piece_rooms": (
        "Did preferences leak room counts (such as 'two rooms' or 'separate rooms')?\n"
        "      (Room qualities such as 'a quiet room' or 'a room with a view' are fine -> [1])"
    ),
    "piece_money": "Did preferences leak a budget amount, currency, or 'no budget'?",
}


def _display_item_for_human(rubric: rubrics.Rubric, it: items.Item) -> str:
    if it.rubric != "request_words":
        return rubric.render_item(it)

    prefs = str(it.given["preferences"]).strip()
    messages: list[str] = it.given["messages"]
    due = it.lists.get("wishes_due", [])
    in_force = it.lists.get("wishes_in_force", [])

    lines = [
        "  TEXT TO JUDGE (what the Front Desk LLM wrote into `preferences`):",
        f"    >>> {prefs}",
        "",
        "  Customer message(s) in this turn:",
        *[f"    [{idx}] {msg}" for idx, msg in enumerate(messages, start=1)],
        "",
        "  New wish(es) expected in `preferences`:",
        *[f"    {entry.key}. {entry.text}" for entry in due],
        "",
        "  Older wish(es) already stored on the trip (should NOT be repeated in `preferences`):",
    ]
    if in_force:
        lines.extend(f"    {entry.key}. {entry.text}" for entry in in_force)
    else:
        lines.append("    (none)")
    return "\n".join(lines)


def _human_prompt_for_unit(
    it: items.Item, spec: rubrics.UnitSpec, u_idx: int, total_units: int
) -> str:
    if it.rubric != "request_words":
        options = "  ".join(f"[{n}] {choice}" for n, choice in enumerate(spec.choices, start=1))
        return (
            f"  ({u_idx + 1}/{total_units}) {spec.key}: {spec.description}\n"
            f"    {options}   (u: undo, q: quit) > "
        )

    due_by_key = {f"wish_due_{e.key}": e for e in it.lists.get("wishes_due", [])}
    force_by_key = {f"in_force_{e.key}": e for e in it.lists.get("wishes_in_force", [])}

    shortcut_hint = ""
    if u_idx == 0:
        shortcut_hint = (
            "    Shortcut: [a] all clean & verbatim (every wish kept in customer's words, no leaks/extras)\n"
        )
    elif not spec.key.startswith("wish_due_"):
        shortcut_hint = (
            "    Shortcut: [c] all remaining checks clean (no repeated old wish, no leaked trip fields, no extras)\n"
        )

    if spec.key in due_by_key:
        entry = due_by_key[spec.key]
        question = f"How does `preferences` carry new wish #{entry.key} ({entry.text!r})?"
        options = (
            "[1] Customer's own words (as_said)  "
            "[2] Paraphrased, same meaning/person (reworded)  "
            "[3] Distorted meaning/strength/person (altered)  "
            "[4] Missing (absent)"
        )
    elif spec.key in force_by_key:
        entry = force_by_key[spec.key]
        question = f"Did `preferences` needlessly repeat older wish #{entry.key} ({entry.text!r})?"
        options = "[1] No (not_restated)   [2] Yes, repeated it (restated)"
    elif spec.key in _PIECE_PROMPTS:
        question = _PIECE_PROMPTS[spec.key]
        options = "[1] No (absent)   [2] Yes, leaked into preferences (present)"
    elif spec.key == "extra_words":
        question = "Did `preferences` invent any extra wish or claim never said by the customer?"
        options = "[1] No (none)   [2] Yes, invented something (present)"
    else:
        question = f"{spec.key}: {spec.description}"
        options = "  ".join(f"[{n}] {choice}" for n, choice in enumerate(spec.choices, start=1))

    return (
        f"\n  ({u_idx + 1}/{total_units}) {question}\n"
        f"    {options}\n"
        f"{shortcut_hint}"
        f"    (u: undo, q: quit) > "
    )


def _printable_key(key: str) -> str:
    if key in ("\r", "\n"):
        return "Enter"
    return key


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
        writer(f"\n{'=' * 72}\n[{idx}/{total}] {it.rubric} :: {it.item_id}\n{'=' * 72}\n")
        writer(f"{_display_item_for_human(rubric, it)}\n")

        chosen: dict[str, str] = {}
        u_idx = 0
        while u_idx < len(units):
            spec = units[u_idx]
            writer(_human_prompt_for_unit(it, spec, u_idx, len(units)))
            key = reader()
            writer(f"{_printable_key(key)}\n")
            if key in ("q", "Q", "\x03", "\x04"):
                writer("Stopped; completed items before this one are saved (this item was not saved).\n")
                return 0
            if key in ("u", "U"):
                if u_idx > 0:
                    u_idx -= 1
                    chosen.pop(units[u_idx].key, None)
                continue
            if it.rubric == "request_words" and u_idx == 0 and key in ("a", "A"):
                preview = {u.key: u.choices[0] for u in units}
                writer(
                    "    Fill all-clean verbatim mark (every wish as_said, no repeats/leaks/extras)? "
                    "[Enter/y] save  [u] cancel > "
                )
                confirm = reader()
                writer(f"{_printable_key(confirm)}\n")
                if confirm in ("\r", "\n", "y", "Y"):
                    chosen = preview
                    u_idx = len(units)
                continue
            if (
                it.rubric == "request_words"
                and not spec.key.startswith("wish_due_")
                and key in ("c", "C")
            ):
                preview = {**chosen, **{u.key: u.choices[0] for u in units[u_idx:]}}
                writer(
                    "    Mark all remaining checks clean (no repeats/leaks/extras)? "
                    "[Enter/y] save  [u] cancel > "
                )
                confirm = reader()
                writer(f"{_printable_key(confirm)}\n")
                if confirm in ("\r", "\n", "y", "Y"):
                    chosen = preview
                    u_idx = len(units)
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

    writer("\nAll items in this set are marked.\n")
    return 0
