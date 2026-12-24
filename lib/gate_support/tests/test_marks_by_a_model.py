"""A held set marked by a second model: its answers made marks, the items marked by a person
where the two models differ, and the lines of the bar reading both."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from gate_support.model_judge import (
    __main__ as cli,
    agreement,
    freeze,
    items,
    judging,
    mark,
    rubrics,
)
from gate_support.model_judge.prices import JudgeRefused

AT = "2026-12-24T00:00:00+00:00"
JUDGE = "anthropic/claude-haiku-5-5"
MARKER = "anthropic/claude-fable-5-2"
VALIDATION = freeze.default_validation_dir()
HELD = items.read_items(VALIDATION / "same_ask.held.jsonl")
BUILT = items.read_items(VALIDATION / "same_ask.built.jsonl")
BUILT_MARKS = [
    m for m in items.read_marks(VALIDATION / "same_ask.marks.jsonl") if m.marked_by == "built"
]
SAME_ASK = rubrics.get_rubric("same_ask")


def invented(item: items.Item) -> dict[str, str]:
    """An invented reading: no written wish states any reference wish."""
    return {spec.key: "does_not_state" for spec in SAME_ASK.build_units(item)}


def other(values: dict[str, str]) -> dict[str, str]:
    """A reading differing from `values` in its first unit."""
    first = next(iter(values))
    return {**values, first: "states" if values[first] == "does_not_state" else "does_not_state"}


def marked(item: items.Item, values: dict[str, str], by: str = "model", **more) -> items.Mark:
    if by == "model":
        more.setdefault("marker", MARKER)
    return items.Mark(
        item_id=item.item_id,
        rubric=item.rubric,
        item_sha256=item.content_sha256(),
        marked_by=by,
        at=AT,
        values=values,
        **more,
    )


def verdict(item: items.Item, settled: dict[str, str], votes: int = 3) -> items.Verdict:
    answer = {key: {"value": value, "evidence": ""} for key, value in settled.items()}
    return items.Verdict(
        item_id=item.item_id,
        rubric=item.rubric,
        item_sha256=item.content_sha256(),
        request_sha256="f" * 64,
        development=False,
        at=AT,
        votes_asked=votes,
        votes=[
            items.Vote(model=JUDGE, input_tokens=1, output_tokens=1, answer=answer)
            for _ in range(votes)
        ],
        settled=settled,
        unanimous=True,
    )


def built_verdicts() -> list[items.Verdict]:
    values = {m.item_id: m.values for m in BUILT_MARKS}
    return [verdict(item, values[item.item_id]) for item in BUILT]


def bar(marks: list[items.Mark], held_verdicts: list[items.Verdict]) -> agreement.BarReport:
    return agreement.evaluate_bar(
        "same_ask",
        held_items=HELD,
        built_items=BUILT,
        marks=[*BUILT_MARKS, *marks],
        verdicts=[*held_verdicts, *built_verdicts()],
    )


def two_lines(report: agreement.BarReport) -> tuple[agreement.BarLine, agreement.BarLine]:
    by_name = {line.name: line for line in report.lines}
    return by_name["held scripts"], by_name["held scripts, on the second model's mark alone"]


# --- the marks


def test_a_mark_names_its_marker_exactly_where_a_model_made_it():
    item = HELD[0]
    assert marked(item, invented(item)).marker == MARKER
    with pytest.raises(ValidationError, match="marker"):
        marked(item, invented(item), marker=None)
    for by in ("hand", "builder", "built"):
        with pytest.raises(ValidationError, match="marker"):
            marked(item, invented(item), by, marker=MARKER)


def test_each_rubric_says_who_marks_its_held_set():
    assert rubrics.get_rubric("request_words").held_marked_by == "hand"
    assert SAME_ASK.held_marked_by == "model"


# --- the bar's two lines


def test_an_item_marked_by_hand_is_agreed_in_the_first_line_and_counted_in_no_other():
    first = HELD[0]
    verdicts = [verdict(item, invented(item)) for item in HELD]
    marks = [marked(item, invented(item)) for item in HELD[1:]]
    marks += [marked(first, other(invented(first))), marked(first, invented(first), "hand")]
    for order in (marks, list(reversed(marks))):
        held, alone = two_lines(bar(order, verdicts))
        assert (held.passed, held.total, held.met) == (10, 10, True)
        assert (alone.passed, alone.total, alone.met) == (9, 10, True)
        assert MARKER in alone.detail and "1 marked by hand" in alone.detail
    assert bar(marks, verdicts).met


@pytest.mark.parametrize("by_hand, met", [(2, True), (3, False)])
def test_the_second_line_needs_four_in_five_on_the_models_mark(by_hand, met):
    verdicts = [verdict(item, invented(item)) for item in HELD]
    marks = [marked(item, other(invented(item))) for item in HELD[:by_hand]]
    marks += [marked(item, invented(item), "hand") for item in HELD[:by_hand]]
    marks += [marked(item, invented(item)) for item in HELD[by_hand:]]
    report = bar(marks, verdicts)
    held, alone = two_lines(report)
    assert held.met and alone.passed == 10 - by_hand
    assert alone.met is met and report.met is met


def test_a_hand_mark_stands_against_a_later_verdict_equal_to_the_models_mark():
    first = HELD[0]
    marks = [marked(item, invented(item)) for item in HELD]
    marks.append(marked(first, other(invented(first)), "hand"))
    held, alone = two_lines(bar(marks, [verdict(item, invented(item)) for item in HELD]))
    assert (held.passed, held.met) == (9, False)
    assert alone.passed == 9


@pytest.mark.parametrize("case", ["no mark", "a builder's mark", "no verdict", "two votes", "unsettled"])
def test_an_item_with_no_mark_or_no_whole_verdict_is_not_agreed(case):
    first, rest = HELD[0], HELD[1:]
    marks = [marked(item, invented(item)) for item in rest]
    verdicts = [verdict(item, invented(item)) for item in rest]
    if case == "a builder's mark":
        marks.append(marked(first, invented(first), "builder"))
    elif case != "no mark":
        marks.append(marked(first, invented(first)))
    if case == "unsettled":
        key = next(iter(invented(first)))
        verdicts.append(verdict(first, {**invented(first), key: "unsettled"}))
    elif case != "no verdict":
        verdicts.append(verdict(first, invented(first), votes=2 if case == "two votes" else 3))
    held, alone = two_lines(bar(marks, verdicts))
    assert (held.passed, held.met) == (9, False)
    assert alone.passed == 9


def test_no_classing_on_a_mark_is_read_for_a_set_marked_by_a_model():
    first = HELD[0]
    marks = [marked(item, invented(item)) for item in HELD[1:]]
    marks.append(marked(first, other(invented(first)), adjudication="judge_right"))
    held, _ = two_lines(bar(marks, [verdict(item, invented(item)) for item in HELD]))
    assert (held.passed, held.met) == (9, False)


def test_a_models_mark_is_read_by_no_line_of_a_rubric_marked_by_hand():
    held = items.read_items(VALIDATION / "request_words.held.jsonl")
    built = items.read_items(VALIDATION / "request_words.built.jsonl")
    marks = items.read_marks(VALIDATION / "request_words.marks.jsonl")
    by_model = [
        m.model_copy(update={"marked_by": "model", "marker": MARKER}) if m.marked_by == "hand" else m
        for m in marks
    ]
    values = {m.item_id: m.values for m in marks}
    verdicts = [verdict(item, values[item.item_id]) for item in (*held, *built)]
    for given, agreed in ((marks, 12), (by_model, 0)):
        report = agreement.evaluate_bar(
            "request_words", held_items=held, built_items=built, marks=given, verdicts=verdicts
        )
        assert report.lines[0].passed == agreed
        assert len(report.lines) == 5


# --- a second model's answers made marks


def answers(*rows: dict, marker: str = MARKER) -> items.MarkerAnswers:
    return items.MarkerAnswers.model_validate({"marker": marker, "answers": list(rows)})


def answer(item: items.Item, **more) -> dict:
    row = {"item_id": item.item_id, "item_sha256": item.content_sha256()}
    return {**row, **(more or {"values": invented(item)})}


def test_answers_become_marks_and_an_item_not_answered_a_skip(tmp_path):
    out = tmp_path / "same_ask.marks.jsonl"
    rows = [answer(item) for item in HELD[1:]]
    rows.append(answer(HELD[0], cannot_answer="the speaker is not named"))
    mark.mark_from_answers(HELD, answers(*rows), out)
    saved = items.read_marks(out)
    assert {(m.marked_by, m.marker) for m in saved} == {("model", MARKER)}
    assert [m.item_id for m in saved] == [item.item_id for item in HELD[1:]]
    (skip,) = items.read_skips(items.skips_path(out))
    assert (skip.item_id, skip.reason) == (HELD[0].item_id, "the speaker is not named")
    assert items.skips_path(out).name == "same_ask.skipped.jsonl"


def test_answers_are_refused_whole_and_nothing_is_written(tmp_path):
    out = tmp_path / "same_ask.marks.jsonl"
    whole = [answer(item) for item in HELD]
    first, rest = HELD[0], whole[1:]
    values = invented(first)
    key = next(iter(values))
    refused = {
        "answered twice": [*whole, answer(first)],
        "neither answered nor skipped": rest,
        "no item of the set": [*whole, answer(first) | {"item_id": "nowhere"}],
        "checksum": [answer(first) | {"item_sha256": "0" * 64}, *rest],
        "missing": [answer(first, values={k: v for k, v in values.items() if k != key}), *rest],
        "no unit": [answer(first, values={**values, "written_99_ref_1": "states"}), *rest],
        "closed set": [answer(first, values={**values, key: "perhaps"}), *rest],
    }
    for reason, rows in refused.items():
        with pytest.raises(JudgeRefused, match=reason):
            mark.mark_from_answers(HELD, answers(*rows), out)
        assert not list(tmp_path.iterdir()), reason
    for bad in ({}, {"values": values, "cannot_answer": "both"}):
        with pytest.raises(ValidationError, match="values or cannot_answer"):
            answers({"item_id": "a", "item_sha256": "b", **bad})

    mark.mark_from_answers(HELD, answers(*whole), out)
    before = out.read_text(encoding="utf-8")
    with pytest.raises(JudgeRefused, match="already marked"):
        mark.mark_from_answers(HELD, answers(*whole), out)
    assert out.read_text(encoding="utf-8") == before


def test_answers_are_refused_for_a_rubric_marked_by_hand(tmp_path):
    held = items.read_items(VALIDATION / "request_words.held.jsonl")
    with pytest.raises(JudgeRefused, match="marked by hand"):
        mark.mark_from_answers(held, answers(), tmp_path / "request_words.marks.jsonl")


def test_the_command_reads_answers_and_the_screen_offers_no_model(tmp_path, capsys):
    out = tmp_path / "same_ask.marks.jsonl"
    given = tmp_path / "answers.json"
    given.write_text(
        json.dumps({"marker": MARKER, "answers": [answer(item) for item in HELD]}), encoding="utf-8"
    )
    held = str(VALIDATION / "same_ask.held.jsonl")
    assert cli.main(["mark", held, "--out", str(out), "--from-answers", str(given)]) == 0
    assert len(items.read_marks(out)) == 10
    assert cli.main(["mark", held, "--out", str(out), "--from-answers", str(given)]) == 2
    assert "already marked" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        cli.main(["mark", held, "--out", str(out), "--marked-by", "model"])


# --- the screen: a hand mark beside the model's, and a skip's record


def test_a_hand_mark_is_made_beside_the_models_and_both_stay(tmp_path):
    out = tmp_path / "same_ask.marks.jsonl"
    item = min(HELD, key=lambda each: len(invented(each)))
    items.append_jsonl(out, marked(item, invented(item)))
    keys = iter("1" * len(invented(item)))
    shown: list[str] = []
    mark.mark_items([item], out, read_key=lambda: next(keys), write_out=shown.append)
    assert [m.marked_by for m in items.read_marks(out)] == ["model", "hand"]
    assert MARKER not in "".join(shown)
    mark.mark_items([item], out, read_key=lambda: pytest.fail("asked again"), write_out=shown.append)


def test_a_skip_is_recorded_listed_on_quitting_and_removed_by_a_mark(tmp_path):
    out = tmp_path / "same_ask.marks.jsonl"
    pair = sorted(HELD, key=lambda each: len(invented(each)))[:2]
    keys = iter("sq")
    shown: list[str] = []
    mark.mark_items(pair, out, read_key=lambda: next(keys), write_out=shown.append)
    assert [s.item_id for s in items.read_skips(items.skips_path(out))] == [pair[0].item_id]
    assert f"Skipped, still without a mark: {pair[0].item_id}" in "".join(shown)
    keys = iter("s" + "s")
    mark.mark_items(pair, out, read_key=lambda: next(keys), write_out=shown.append)
    assert [s.item_id for s in items.read_skips(items.skips_path(out))] == [p.item_id for p in pair]
    keys = iter("1" * len(invented(pair[0])) + "q")
    mark.mark_items(pair, out, read_key=lambda: next(keys), write_out=shown.append)
    assert [s.item_id for s in items.read_skips(items.skips_path(out))] == [pair[1].item_id]


# --- validate: its refusals before any request, and what it says where the two models differ


def validation_copy(folder: Path, marks: list[items.Mark]) -> Path:
    for part in ("held", "built"):
        name = f"same_ask.{part}.jsonl"
        (folder / name).write_text((VALIDATION / name).read_text(encoding="utf-8"), encoding="utf-8")
    items.write_jsonl(folder / "same_ask.marks.jsonl", [*BUILT_MARKS, *marks])
    return folder


def validate(folder: Path, *more: str) -> int:
    return cli.main(["validate", "--rubric", "same_ask", "--validation-dir", str(folder), *more])


@pytest.fixture
def judged(monkeypatch):
    """The judging pass replaced: it writes the verdicts given, or fails where none are."""

    def answering(verdicts: list[items.Verdict] | None) -> None:
        async def judge_items(items_list, *, out, **_):
            if verdicts is None:
                pytest.fail("a request was made")
            items.write_jsonl(out, verdicts)
            return judging.OK

        monkeypatch.setattr(judging, "judge_items", judge_items)

    return answering


def test_validate_refuses_before_any_request(tmp_path, judged, capsys):
    judged(None)
    whole = [marked(item, invented(item)) for item in HELD]
    first = HELD[0]
    refused = {
        "no mark": whole[1:],
        "the judge's own model": [marked(first, invented(first), marker=JUDGE), *whole[1:]],
        "its own model": [marked(first, invented(first), marker="claude-haiku-5-5"), *whole[1:]],
        "two hand marks": [
            *whole, marked(first, invented(first), "hand"), marked(first, other(invented(first)), "hand")
        ],
    }
    for name, marks in refused.items():
        folder = tmp_path / name.replace(" ", "_").replace("'", "")
        folder.mkdir()
        assert validate(validation_copy(folder, marks), "--model", JUDGE) == judging.REFUSED, name
        assert first.item_id in capsys.readouterr().err, name


def skip_of(item_id: str, sha: str) -> items.Skip:
    return items.Skip(item_id=item_id, rubric="same_ask", item_sha256=sha, at=AT)


def test_validate_refuses_a_held_set_with_a_skip_and_no_other_skip(tmp_path, judged, capsys):
    folder = validation_copy(tmp_path, [marked(item, invented(item)) for item in HELD])
    skips = folder / "same_ask.skipped.jsonl"
    judged(None)
    items.write_jsonl(skips, [skip_of(HELD[0].item_id, HELD[0].content_sha256())])
    assert validate(folder) == judging.REFUSED
    assert HELD[0].item_id in capsys.readouterr().err
    judged([*(verdict(item, invented(item)) for item in HELD), *built_verdicts()])
    items.write_jsonl(skips, [skip_of("an item no longer held", "0" * 64)])
    assert validate(folder) == judging.OK


def test_validate_names_the_items_to_mark_by_hand_and_shows_no_answer(tmp_path, judged, capsys):
    first = HELD[0]
    marks = [marked(first, other(invented(first)))]
    marks += [marked(item, invented(item)) for item in HELD[1:]]
    folder = validation_copy(tmp_path, marks)
    judged([*(verdict(item, invented(item)) for item in HELD), *built_verdicts()])
    assert validate(folder, "--record") == judging.MISSED
    said = capsys.readouterr()
    text = said.out + said.err
    assert first.item_id in text and "The bar is not read" in text
    assert HELD[1].item_id not in text
    for word in ("states", "does_not_state", "written_", MARKER, "PASS", "FAIL"):
        assert word not in text
    assert not (folder / "validated.json").exists()
    # the items to mark stand in a file of their own, for the marking screen
    to_mark = folder / "same_ask.to_mark.jsonl"
    assert str(to_mark) in text
    assert [item.item_id for item in items.read_items(to_mark)] == [first.item_id]

    items.append_jsonl(folder / "same_ask.marks.jsonl", marked(first, invented(first), "hand"))
    assert validate(folder, "--record") == judging.OK
    lines = {
        line["name"]: line
        for line in json.loads((folder / "validated.json").read_text())["rubrics"]["same_ask"]["lines"]
    }
    assert lines["held scripts"]["passed"] == 10
    alone = lines["held scripts, on the second model's mark alone"]
    assert alone["passed"] == 9 and MARKER in alone["detail"]


def test_validate_says_when_the_verdicts_it_reads_were_made(tmp_path, judged, capsys):
    folder = validation_copy(tmp_path, [marked(item, invented(item)) for item in HELD])
    older = [verdict(item, invented(item)) for item in HELD]
    older[0] = older[0].model_copy(update={"at": "2026-01-02T03:04:05+00:00"})
    judged([*older, *built_verdicts()])
    assert validate(folder) == judging.OK
    assert f"Verdicts made from 2026-01-02T03:04:05+00:00 to {AT}." in capsys.readouterr().out


def test_a_hand_mark_against_the_judge_is_a_missed_line_and_is_not_asked_again(
    tmp_path, judged, capsys
):
    first = HELD[0]
    marks = [marked(item, invented(item)) for item in HELD]
    marks.append(marked(first, other(invented(first)), "hand"))
    judged([*(verdict(item, invented(item)) for item in HELD), *built_verdicts()])
    assert validate(validation_copy(tmp_path, marks)) == judging.MISSED
    out = capsys.readouterr().out
    assert "[MISSED] held scripts: 9/10" in out and "The bar is not read" not in out
