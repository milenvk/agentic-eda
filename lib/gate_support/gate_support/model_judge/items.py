"""Typed records of the model judge: items, votes, verdicts, marks, canonical JSON, and sha256."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    """A Pydantic record refusing every undeclared field."""

    model_config = ConfigDict(extra="forbid")


def canonical_json(value: Any) -> str:
    """Canonical JSON string with sorted keys and compact separators."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_of(value: Any) -> str:
    """Hex sha256 of `value` encoded as canonical JSON."""
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


class ListEntry(StrictModel):
    """One member of an item's numbered or keyed list."""

    key: str
    text: str
    label: str | None = None


class Item(StrictModel):
    """One text for the model judge: `given` and `lists` are shown, `meta` is never shown."""

    item_id: str
    rubric: str
    given: dict[str, Any]
    lists: dict[str, list[ListEntry]] = Field(default_factory=dict)
    meta: dict[str, Any] = Field(default_factory=dict)

    def content_payload(self) -> dict[str, Any]:
        """The part of the item shown to the model judge, independent of `item_id` and `meta`."""
        return {
            "rubric": self.rubric,
            "given": self.given,
            "lists": {
                name: [entry.model_dump(exclude_none=True) for entry in entries]
                for name, entries in self.lists.items()
            },
        }

    def content_sha256(self) -> str:
        """Content digest joining an item to its verdict and mark."""
        return sha256_of(self.content_payload())


class Vote(StrictModel):
    """One model response for an item: answering model, token usage, elapsed time, and answer."""

    model: str
    input_tokens: int
    output_tokens: int
    seconds: float = 0.0
    answer: dict[str, Any]


class Verdict(StrictModel):
    """The settled reading of one item across its votes, stamped with the rubric's freeze."""

    item_id: str
    rubric: str
    item_sha256: str
    request_sha256: str
    development: bool
    at: str
    votes_asked: int
    votes: list[Vote]
    settled: dict[str, str]
    unanimous: bool


class Mark(StrictModel):
    """A reading of one item in the rubric's own unit keys, made by a person (`hand`), a builder,
    the construction of a built item (`built`), or a second model named by `marker`."""

    item_id: str
    rubric: str
    item_sha256: str
    marked_by: Literal["hand", "builder", "built", "model"]
    marker: str | None = None
    at: str
    values: dict[str, str]
    expected_defect: bool | None = None
    operator: str | None = None
    adjudication: Literal["judge_wrong", "mark_wrong", "rule_unclear", "judge_right"] | None = None

    @model_validator(mode="after")
    def _marker_names_a_model_alone(self) -> Mark:
        if (self.marked_by == "model") != bool(self.marker):
            raise ValueError("marker names the model of a mark made by one, and of no other mark")
        return self


class Skip(StrictModel):
    """An item found unreadable by whoever marks it: it holds no mark until one is made."""

    item_id: str
    rubric: str
    item_sha256: str
    at: str
    reason: str | None = None


class MarkerAnswer(StrictModel):
    """A second model's reading of one item: every unit's value, or why it cannot be read."""

    item_id: str
    item_sha256: str
    values: dict[str, str] | None = None
    cannot_answer: str | None = None

    @model_validator(mode="after")
    def _one_of_the_two(self) -> MarkerAnswer:
        if (self.values is None) == (self.cannot_answer is None):
            raise ValueError(f"item {self.item_id!r} holds one of values or cannot_answer")
        return self


class MarkerAnswers(StrictModel):
    """A second model's answers to a held set, with the model's id."""

    marker: str = Field(min_length=1)
    answers: list[MarkerAnswer]


class FlipMark(StrictModel):
    """A hand classification of a disagreement between an earlier pattern and the model judge."""

    item_id: str
    rubric: str
    item_sha256: str
    at: str
    adjudication: Literal["judge_right", "judge_wrong", "rule_unclear"]
    note: str | None = None


def _dump_line(row: BaseModel | dict[str, Any]) -> str:
    payload = row.model_dump(exclude_none=True) if isinstance(row, BaseModel) else row
    return canonical_json(payload)


def write_jsonl(path: Path, rows: Iterable[BaseModel | dict[str, Any]]) -> None:
    """Write `rows` as one canonical JSON object per line."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [_dump_line(row) for row in rows]
    path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")


def append_jsonl(path: Path, row: BaseModel | dict[str, Any]) -> None:
    """Append one canonical JSON line to `path`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"{_dump_line(row)}\n")


def _read_lines(path: Path) -> list[str]:
    if not path.exists():
        return []
    return [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def read_items(path: Path) -> list[Item]:
    """Read and validate every `Item` in `path`."""
    return [Item.model_validate_json(line) for line in _read_lines(path)]


def read_verdicts(path: Path) -> list[Verdict]:
    """Read and validate every `Verdict` in `path`."""
    return [Verdict.model_validate_json(line) for line in _read_lines(path)]


def read_marks(path: Path) -> list[Mark]:
    """Read and validate every `Mark` in `path`."""
    return [Mark.model_validate_json(line) for line in _read_lines(path)]


def skips_path(marks_path: Path) -> Path:
    """The file of skips beside a file of marks: `R.marks.jsonl` gives `R.skipped.jsonl`."""
    return marks_path.with_name(f"{marks_path.stem.removesuffix('.marks')}.skipped.jsonl")


def read_skips(path: Path) -> list[Skip]:
    """Read and validate every `Skip` in `path`."""
    return [Skip.model_validate_json(line) for line in _read_lines(path)]


def read_flips(path: Path) -> list[FlipMark]:
    """Read and validate every `FlipMark` in `path`."""
    return [FlipMark.model_validate_json(line) for line in _read_lines(path)]
