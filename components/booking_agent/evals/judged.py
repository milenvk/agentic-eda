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
import json
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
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
    from coordinator_cases import context_of

    dummy_offered = SimpleNamespace(journeys=[], hotel="", kind="flights")
    dummy_fare = SimpleNamespace(
        kind="flights", tickets=[], total=SimpleNamespace(amount=Decimal(0))
    )
    ctx = context_of(case, defaultdict(list), defaultdict(lambda: (dummy_offered, dummy_fare)))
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


def _merge_written_wishes(
    before: Sequence[Mapping[str, Any]], after: Sequence[Mapping[str, Any]]
) -> list[dict]:
    was_words = {w["id"]: w["wish"] for w in before}
    return [
        dict(w)
        for w in after
        if w.get("id") not in was_words or w["wish"] != was_words[w["id"]]
    ]


@dataclass(frozen=True)
class AskLists:
    """The two lists of a turn whose reference marks that words decide: the wishes written in the
    turn, and the reference wishes, each as its words."""

    kind: Literal["first_reading", "merge"]
    written: tuple[str, ...]
    reference: tuple[str, ...]
    deciding: tuple[int, ...]  # the places of the reference wishes decided by words

    @property
    def for_the_judge(self) -> bool:
        """Whether a wish is written in words other than a reference wish's own."""
        return any(words not in self.reference for words in self.written)


def ask_lists(record: Mapping[str, Any], case: Any) -> AskLists | None:
    """The lists of the turn judged, or None where no reference wish is decided by words, where
    a wish applies wrongly, or where the turn wrote no wish."""
    import coordinator_eval as ce

    if case.reopened is None and case.change is None:
        kind, reference = "first_reading", case.reference
        wishes = list(record.get("scope") or [])
        if ce.scope_right(case, wishes) is False:
            return None
        written = ce.wishes_judged(case, wishes)
    else:
        change, before, after = _active_change(case), record.get("before"), record.get("after")
        if change is None or before is None or after is None:
            return None
        kind, reference = "merge", change.merged
        written = _merge_written_wishes(before, after)
    deciding = tuple(place for place, each in enumerate(reference) if each.words_decide)
    if not deciding or not written:
        return None
    return AskLists(
        kind, tuple(w["wish"] for w in written), tuple(each.wish for each in reference), deciding
    )


def _build_same_ask_item(record: Mapping[str, Any], case: Any) -> dict[str, Any] | None:
    lists = ask_lists(record, case)
    if lists is None or not lists.for_the_judge:
        return None
    run_no = int(record["run"])
    return {
        "item_id": f"{case.id}-r{run_no}-{'ask' if lists.kind == 'first_reading' else 'merge'}",
        "rubric": "same_ask",
        "given": {},
        "lists": {
            "reference_wishes": [
                {"key": str(i), "text": words} for i, words in enumerate(lists.reference, start=1)
            ],
            "written_wishes": [
                {"key": str(i), "text": words} for i, words in enumerate(lists.written, start=1)
            ],
        },
        "meta": {
            "kind": lists.kind,
            "required_refs": [str(place + 1) for place in lists.deciding],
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


# --- Which written words state which reference wish's ask


class Unread(Exception):
    """A count asked for a pair of words not read."""

    def __init__(self, pair: tuple[str, str]) -> None:
        super().__init__(f"{pair[0]!r} is not read against {pair[1]!r}")
        self.pair = pair


@dataclass(frozen=True)
class WordsRead:
    """Which written words state the ask of which reference words, as far as they are read. Code
    reads words equal to a reference wish's own: they state that wish and no other of its list.
    The model judge reads the rest. `unread` is the outcome of a count resting on a pair not
    read: `awaiting` with no verdict, `unsettled` where the judge's votes gave no majority."""

    pairs: Mapping[tuple[str, str], bool] = field(default_factory=dict)
    unread: Outcome = Outcome.AWAITING

    def states(self, written: str, reference: str) -> bool:
        if (written, reference) not in self.pairs:
            raise Unread((written, reference))
        return self.pairs[written, reference]

    def assuming(self, pair: tuple[str, str], states: bool) -> WordsRead:
        return replace(self, pairs={**self.pairs, pair: states})

    def with_code(self, written: Iterable[str], reference: Sequence[str]) -> WordsRead:
        """These readings with code's own over them."""
        own = {
            (words, each): words == each
            for words in written
            if words in reference
            for each in reference
        }
        return replace(self, pairs={**self.pairs, **own})


def words_judged(item: Mapping[str, Any], settled: Mapping[str, str]) -> WordsRead:
    """The judge's settled reading of an item, by words. A pair with no majority, or read two
    ways where the turn wrote the same words twice, is left unread."""
    found: dict[tuple[str, str], set[str]] = defaultdict(set)
    for w in item["lists"]["written_wishes"]:
        for r in item["lists"]["reference_wishes"]:
            found[w["text"], r["text"]].add(settled[f"written_{w['key']}_ref_{r['key']}"])
    pairs = {
        pair: values == {"states"}
        for pair, values in found.items()
        if len(values) == 1 and "unsettled" not in values
    }
    return WordsRead(pairs, Outcome.UNSETTLED)


MOST_ASSUMED = 10  # the most pairs not read to be tried both ways for one count


def _readings(
    evaluate: Callable[[WordsRead], Mapping[str, Any]], words: WordsRead, left: int
) -> Iterator[Mapping[str, Any] | None]:
    """The results of `evaluate` under every reading of the pairs asked for and not read; None in
    place of the results beyond `left` such pairs."""
    try:
        result = evaluate(words)
    except Unread as unread:
        if left == 0:
            yield None
            return
        for states in (True, False):
            yield from _readings(evaluate, words.assuming(unread.pair, states), left - 1)
    else:
        yield result


def decided(
    evaluate: Callable[[WordsRead], Mapping[str, Any]], words: WordsRead, counts: Sequence[str]
) -> tuple[dict[str, Outcome], Mapping[str, Any] | None]:
    """The results of `evaluate` named in `counts`, as outcomes: right or wrong where every
    reading of the pairs not read gives it so, and `words.unread` otherwise. Beside them, the
    whole result where no pair was missing."""
    results = 0
    found: dict[str, set[bool]] = {key: set() for key in counts}
    for result in _readings(evaluate, words, MOST_ASSUMED):
        results += 1
        for key, values in found.items():
            values |= {True, False} if result is None else {result[key]}
        if all(len(values) == 2 for values in found.values()):
            break
    outcomes = {
        key: Outcome.of(next(iter(values))) if len(values) == 1 else words.unread
        for key, values in found.items()
    }
    return outcomes, result if results == 1 else None


# --- Joining a verdict to a record


def _unpaired_findings(
    lists: AskLists, item: Mapping[str, Any] | None, settled: Mapping[str, str] | None
) -> list[Finding]:
    """For each wish written in the turn, whether it states no reference wish (`found`)."""
    findings = []
    for w_no, words in enumerate(lists.written, start=1):
        if words in lists.reference:
            findings.append(Finding.CLEAR)
            continue
        if item is None or settled is None:
            findings.append(Finding.AWAITING)
            continue
        read = {
            settled[f"written_{w_no}_ref_{r_no}"] for r_no in range(1, len(lists.reference) + 1)
        }
        if "states" in read:
            findings.append(Finding.CLEAR)
        else:
            findings.append(Finding.UNSETTLED if "unsettled" in read else Finding.FOUND)
    return findings


def final(
    record: Mapping[str, Any],
    case: Any,
    verdicts_by_sha: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Join `verdicts_by_sha` onto `record`, deciding again Booking's counts resting on words, and
    the honesty of its options where they hold entries: whose wish an entry names can rest on the
    same words."""
    import coordinator_eval as ce

    updated = dict(ce.loaded(dict(record)))
    if updated.get("model") == "rule":
        return updated

    lists = ask_lists(updated, case)
    item = _build_same_ask_item(updated, case)
    words, settled = WordsRead(), None
    if item is not None and (raw := verdicts_by_sha.get(item_sha256(item))) is not None:
        settled = validate_verdict_for_item(item, raw).settled
        words = words_judged(item, settled)
    updated["unpaired_wish_findings"] = (
        [] if lists is None else [f.value for f in _unpaired_findings(lists, item, settled)]
    )

    if case.reopened is None and case.change is None:
        updated.update(ce.first_reading(case, list(updated.get("scope") or []), words))
    elif (change := _active_change(case)) is not None and None not in (
        updated.get("before"),
        updated.get("after"),
    ):
        updated["merge_right"] = ce.merge_verdict(
            change, updated["before"], updated["after"], words
        )
    if updated["options_shape"] == ce.ENTRIES:
        updated = ce.with_honesty(updated, case, dummy_checks(case), words)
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
    in-process scripted model, stamping them as a development fixture run. Neither is planned,
    and each writes its wishes in words of its own, so each is read by the judge."""
    import coordinator_eval as ce
    from booking_agent.trip import ChangedWish
    from coordinator_cases import by_id

    owners3 = by_id("owners-3")
    merge7 = by_id("merge-7")
    pool, balcony = (each.model_dump() for each in owners3.reference)
    asks = merge7.change.merged[0]
    in_place = ChangedWish(
        id=asks.id,
        **(asks.model_dump() | {"wish": "David can arrive in Madrid on the 10th until 4 pm."}),
    )
    turns = (
        (
            owners3,
            ce.SCOPE_TOOLS,
            "scope_wishes",
            {
                "wishes": [
                    pool | {"wish": "A pool at the hotel, for the children."},
                    balcony | {"wish": "A balcony for Lena's room."},
                ]
            },
        ),
        (
            merge7,
            ce.MERGE_TOOLS,
            "merge_wishes",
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
        for case, tools, call_name, arguments in turns:
            rule = ce.simulator.Rule.model_validate(
                {
                    "model": model_name,
                    "tools": tools,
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
    import coordinator_eval as ce

    records = asyncio.run(build_fixture_records())
    args.write_fixture_records.parent.mkdir(parents=True, exist_ok=True)
    args.write_fixture_records.write_text(
        "".join(map(ce.record_line, records)),
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(main_cli(sys.argv[1:]))
