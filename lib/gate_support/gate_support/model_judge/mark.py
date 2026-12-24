"""Single-key terminal marking of held or development items, blind to `meta` and verdicts."""

from __future__ import annotations

import sys
import termios
import tty
from collections import Counter
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from gate_support.model_judge import items, rubrics
from gate_support.model_judge.prices import JudgeRefused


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
    if it.rubric == "same_ask":
        refs = it.lists.get("reference_wishes", [])
        written = it.lists.get("written_wishes", [])
        lines = [
            "  WHAT THE CUSTOMERS ASKED FOR:",
            *[f"    Wish {r.key}: {r.text}" for r in refs],
            "",
            "  WHAT THE AGENT WROTE DOWN:",
            *[f"    Note {w.key}: {w.text}" for w in written],
            "",
            "  HOW TO ANSWER: compare one note with one wish.",
            "    - Different wording is fine when the request is the same.",
            "    - A changed time, limit, or place makes it a different request.",
            "    - A note stating one part of a wish of several parts matches that wish.",
            "    - Who asks, which flights or hotels, and how firm the wish is are checked by code:",
            "      a note leaving them out, or saying 'I' for a person, still matches, unless it",
            "      names a different person, item, or place.",
            "    - One note can match several wishes, or none.",
        ]
        return "\n".join(lines)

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
    if it.rubric == "same_ask":
        refs = {r.key: r.text for r in it.lists.get("reference_wishes", [])}
        written = {w.key: w.text for w in it.lists.get("written_wishes", [])}
        parts = spec.key.split("_")
        w_key, r_key = parts[1], parts[3]
        first_r_key = it.lists["reference_wishes"][0].key
        shortcuts = []
        if u_idx == 0 and len(refs) == len(written):
            shortcuts.append(
                "    Shortcut: [d] when each note matches only the wish of the same number "
                f"(1 to {len(refs)}), answer everything at once\n"
            )
        if r_key == first_r_key and len(refs) <= 9:
            shortcuts.append(
                f"    Shortcut: [m] when note {w_key} matches exactly one wish, or none, "
                "answer all its wishes at once\n"
            )
        return (
            f"\n  ({u_idx + 1}/{total_units})\n"
            f'    Note {w_key}: "{written[w_key]}"\n'
            f'    Wish {r_key}: "{refs[r_key]}"\n'
            "    Does the agent's note ask for the same thing as the customer's wish?\n"
            "    [1] No   [2] Yes\n"
            f"{''.join(shortcuts)}"
            "    (u: undo, s: skip this item as unclear, q: quit) > "
        )

    if it.rubric != "request_words":
        options = "  ".join(f"[{n}] {choice}" for n, choice in enumerate(spec.choices, start=1))
        return (
            f"  ({u_idx + 1}/{total_units}) {spec.key}: {spec.description}\n"
            f"    {options}   (u: undo, s: skip this item as unclear, q: quit) > "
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
        f"    (u: undo, s: skip this item as unclear, q: quit) > "
    )


def _printable_key(key: str) -> str:
    if key in ("\r", "\n"):
        return "Enter"
    return key


def _replace_skips(
    marks_path: Path, of: Sequence[items.Item], skips: Sequence[items.Skip]
) -> None:
    """Put `skips` in place of every skip recorded for the items `of`."""
    path = items.skips_path(marks_path)
    before = items.read_skips(path)
    named = {it.item_id for it in of}
    after = [*(skip for skip in before if skip.item_id not in named), *skips]
    if after:
        items.write_jsonl(path, after)
    elif before:
        path.unlink()


def _refusals_of_answer(it: items.Item, answer: items.MarkerAnswer) -> list[str]:
    if answer.item_sha256 != it.content_sha256():
        return [f"{it.item_id}: the checksum answered is not the item's: the set changed since"]
    if answer.values is None:
        return []
    choices = {spec.key: spec.choices for spec in rubrics.get_rubric(it.rubric).build_units(it)}
    found = [f"{it.item_id}: the unit {key} is missing" for key in choices.keys() - answer.values]
    for key, value in answer.values.items():
        if key not in choices:
            found.append(f"{it.item_id}: {key} is no unit of the item")
        elif value not in choices[key]:
            found.append(f"{it.item_id}: {value!r} is outside the closed set of {key}")
    return found


def mark_from_answers(
    items_list: Sequence[items.Item], given: items.MarkerAnswers, out_path: Path
) -> None:
    """Make a second model's answers the marks of `items_list`, and an item it could not answer a
    skip. Anything wrong refuses the whole file, with nothing written."""
    by_hand = {it.rubric for it in items_list if rubrics.get_rubric(it.rubric).held_marked_by == "hand"}
    if by_hand:
        raise JudgeRefused(f"the held set of {', '.join(sorted(by_hand))} is marked by hand")
    by_id = {it.item_id: it for it in items_list}
    marked = {
        (m.item_id, m.item_sha256) for m in items.read_marks(out_path) if m.marked_by == "model"
    }
    answered = Counter(answer.item_id for answer in given.answers)
    refusals = [f"{each}: answered twice" for each, times in answered.items() if times > 1]
    refusals += [f"{each}: no item of the set" for each in answered if each not in by_id]
    refusals += [
        f"{each}: neither answered nor skipped" for each in by_id if each not in answered
    ]
    refusals += [
        f"{it.item_id}: already marked by a model"
        for it in items_list
        if (it.item_id, it.content_sha256()) in marked
    ]
    for answer in given.answers:
        if answer.item_id in by_id:
            refusals += _refusals_of_answer(by_id[answer.item_id], answer)
    if refusals:
        raise JudgeRefused("; ".join(refusals))

    at = datetime.now(UTC).isoformat()
    skips = []
    for answer in given.answers:
        it = by_id[answer.item_id]
        about = {
            "item_id": it.item_id, "rubric": it.rubric, "item_sha256": answer.item_sha256, "at": at
        }
        if answer.values is None:
            skips.append(items.Skip(**about, reason=answer.cannot_answer))
        else:
            mark = items.Mark(**about, marked_by="model", marker=given.marker, values=answer.values)
            items.append_jsonl(out_path, mark)
    _replace_skips(out_path, items_list, skips)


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
    done = {(m.item_id, m.item_sha256) for m in existing if m.marked_by == marked_by}
    total = len(items_list)
    skipped: list[str] = []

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
                if skipped:
                    writer(f"Skipped, still without a mark: {', '.join(skipped)}\n")
                return 0
            if key in ("s", "S"):
                skipped.append(it.item_id)
                break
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
            if (
                it.rubric == "same_ask"
                and u_idx == 0
                and len(it.lists["written_wishes"]) == len(it.lists["reference_wishes"])
                and key in ("d", "D")
            ):
                w_list = it.lists["written_wishes"]
                r_list = it.lists["reference_wishes"]
                writer(
                    f"    Match each note only with the wish of the same number, 1 to {len(r_list)}? "
                    "[Enter/y] save  [u] cancel > "
                )
                confirm = reader()
                writer(f"{_printable_key(confirm)}\n")
                if confirm in ("\r", "\n", "y", "Y"):
                    chosen = {
                        f"written_{w_e.key}_ref_{r_e.key}": (
                            "states" if w_i == r_i else "does_not_state"
                        )
                        for w_i, w_e in enumerate(w_list)
                        for r_i, r_e in enumerate(r_list)
                    }
                    u_idx = len(units)
                continue
            if (
                it.rubric == "same_ask"
                and spec.key.endswith(f"_ref_{it.lists['reference_wishes'][0].key}")
                and len(it.lists["reference_wishes"]) <= 9
                and key in ("m", "M")
            ):
                w_key = spec.key.split("_")[1]
                r_list = it.lists["reference_wishes"]
                writer(
                    f"    Which one wish does note {w_key} match? "
                    f"[1..{len(r_list)}, 0=none, u=cancel] > "
                )
                pick_key = reader()
                writer(f"{_printable_key(pick_key)}\n")
                if pick_key.isdigit() and 0 <= int(pick_key) <= len(r_list):
                    picked_idx = int(pick_key)
                    for offset, r_entry in enumerate(r_list):
                        chosen[f"written_{w_key}_ref_{r_entry.key}"] = (
                            "states" if (offset + 1) == picked_idx else "does_not_state"
                        )
                    u_idx += len(r_list)
                continue
            if key.isdigit():
                pick = int(key)
                if 1 <= pick <= len(spec.choices):
                    chosen[spec.key] = spec.choices[pick - 1]
                    u_idx += 1
                    continue
            writer("    Press a listed number, u to undo, s to skip, or q to quit.\n")

        if u_idx < len(units):
            skip = items.Skip(
                item_id=it.item_id,
                rubric=it.rubric,
                item_sha256=sha,
                at=datetime.now(UTC).isoformat(),
            )
            _replace_skips(out_path, [it], [skip])
            writer(f"  Skipped {it.item_id}; no mark was saved for it.\n")
            continue

        record = items.Mark(
            item_id=it.item_id,
            rubric=it.rubric,
            item_sha256=sha,
            marked_by=marked_by,
            at=datetime.now(UTC).isoformat(),
            values=chosen,
        )
        items.append_jsonl(out_path, record)
        _replace_skips(out_path, [it], [])
        done.add((it.item_id, sha))
        writer(f"  Saved mark for {it.item_id}.\n")

    if skipped:
        writer(f"\nSkipped, still without a mark: {', '.join(skipped)}\n")
    else:
        writer("\nAll items in this set are marked.\n")
    return 0
