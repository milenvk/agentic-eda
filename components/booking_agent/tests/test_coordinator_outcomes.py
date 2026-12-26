"""The typed state of a count of Booking's evaluation, and the thresholds read on the counts.

A count is an `Outcome`: right, wrong, not judged, awaiting a reading, or unsettled. Its truth
value and its number raise, so a reader goes through `is_right` or `is_judged`, and a count
awaiting or unsettled stands in every denominator and in no numerator. A record of the earlier
shape, its counts true, false or null, is read through one loader. The summary reads each
threshold of the evaluation on a counted run of every case, and the exit says whether each was
met (0), one was missed (6), or one could not be read (7).
"""

import coordinator_eval as evaluation
import pytest
from coordinator_cases import CASES, by_id
from judged import Outcome, all_of, is_judged, is_right

RIGHT, WRONG, NOT_JUDGED = Outcome.RIGHT, Outcome.WRONG, Outcome.NOT_JUDGED
AWAITING, UNSETTLED = Outcome.AWAITING, Outcome.UNSETTLED
LABEL = "a-model"


# --- the outcome


@pytest.mark.parametrize("outcome", list(Outcome))
def test_an_outcome_has_no_truth_value_and_no_number(outcome):
    with pytest.raises(TypeError):
        bool(outcome)
    with pytest.raises(TypeError):
        sum([outcome, outcome])
    with pytest.raises(TypeError):
        int(outcome)


def test_only_right_is_right_and_only_not_judged_is_not_judged():
    assert [is_right(each) for each in Outcome] == [each is RIGHT for each in Outcome]
    assert [is_judged(each) for each in Outcome] == [each is not NOT_JUDGED for each in Outcome]


@pytest.mark.parametrize("value", [True, False, None, "right", 1])
def test_a_value_read_from_no_loader_is_refused_by_both_readers(value):
    with pytest.raises(TypeError):
        is_right(value)
    with pytest.raises(TypeError):
        is_judged(value)


def test_a_record_of_the_earlier_shape_loads_true_false_and_null_and_a_count_left_out():
    earlier = {"first_right": True, "merge_right": False, "asked_by_right": None}
    found = evaluation.loaded(earlier)
    assert found["first_right"] is RIGHT and found["merge_right"] is WRONG
    assert found["asked_by_right"] is NOT_JUDGED and found["after_right"] is NOT_JUDGED


@pytest.mark.parametrize("value", [1, 0, "right", "yes"])
def test_a_record_of_the_earlier_shape_holding_another_value_is_refused(value):
    with pytest.raises(ValueError):
        evaluation.loaded({"first_right": value})


def test_a_record_of_the_counts_shape_loads_each_count_by_its_value():
    found = evaluation.loaded(record("base-1", 1, first_right="awaiting"))
    assert found["first_right"] is AWAITING and found["applies_to_right"] is RIGHT


def test_a_record_of_the_counts_shape_lacking_a_count_or_naming_another_value_is_refused():
    lacking = record("base-1", 1)
    del lacking["merge_right"]
    with pytest.raises(KeyError):
        evaluation.loaded(lacking)
    for value in ("maybe", True, None):
        with pytest.raises(ValueError):
            evaluation.loaded({**record("base-1", 1), "first_right": value})


def test_a_record_of_an_unknown_shape_is_refused():
    with pytest.raises(ValueError, match="shape 3"):
        evaluation.loaded({**record("base-1", 1), "counts_shape": 3})


# --- records written by hand, every case run as a whole evaluation runs it


def record(case_id: str, run: int, label: str = LABEL, **counts) -> dict:
    """A record as the summary reads it, every count right where the case judges it."""
    case = by_id(case_id)
    first = case.reopened is None and case.change is None
    alone = case.group in evaluation.READ_ALONE
    judged = RIGHT if first else NOT_JUDGED
    found = {
        "case": case_id,
        "group": case.group,
        "run": run,
        "model": label,
        "counts_shape": 2,
        "options_shape": "entries",
        "applies_to_right": judged,
        "asked_by_right": judged,
        "strength_right": judged,
        "merge_right": RIGHT if case.group == "merge" else NOT_JUDGED,
        "first_right": NOT_JUDGED if alone else RIGHT,
        "after_right": RIGHT if case.group == "after" else NOT_JUDGED,
        "planned_otherwise": None if alone else False,
        "judged": not alone,
        "ended_by": "model",
        "input_tokens": 1000,
        "seconds": 1.0,
    }
    return found | {key: Outcome(value) for key, value in counts.items()}


def whole(**changed) -> list[dict]:
    """Every run of every case, each count right; `changed` maps a case and a run to counts."""
    return [
        record(case.id, n, **changed.get(f"{case.id} {n}", {}))
        for case in CASES
        for n in range(1, case.runs + 1)
    ]


def line_of(text: str, start: str) -> str:
    (found,) = [line for line in text.splitlines() if line.startswith(start)]
    return found


# Each count, a case reading it, and the start of the summary's line reading it, with its right
# and its runs when one run is awaiting and another unsettled.
READERS = [
    ("applies_to_right", "base-1", "Applies to right by the strict judge", "22 of 24"),
    ("asked_by_right", "base-1", "Asked by right", "22 of 24"),
    ("first_right", "base-1", "First option right in the base and hard cases", "34 of 36"),
    ("first_right", "lapsed-4", "The hardest case", "1 of 3"),
    ("first_right", "reopened-1", "First option right in the reopened and lapsed", "28 of 30"),
    ("asked_by_right", "owners-1", "The owners cases right by all three verdicts", "16 of 18"),
    ("merge_right", "merge-1", "Merges right in the group merge", "25 of 27"),
    ("after_right", "after-1", "The group after right", "4 of 6"),
]


@pytest.mark.parametrize("key, case_id, start, counted", READERS)
def test_a_count_awaiting_and_one_unsettled_are_right_in_no_line_and_listed(
    key, case_id, start, counted
):
    records = whole(**{f"{case_id} 1": {key: AWAITING}, f"{case_id} 2": {key: UNSETTLED}})
    text = evaluation.summary(records, LABEL)
    found = line_of(text, start)
    assert counted in found
    assert f"awaiting: {case_id} run 1" in found and f"unsettled: {case_id} run 2" in found


def test_strength_awaiting_and_unsettled_are_right_in_no_line():
    records = whole(**{"base-2 1": {"strength_right": AWAITING}, "base-2 2": {"strength_right": UNSETTLED}})  # fmt: skip
    found = line_of(evaluation.summary(records, LABEL), "Strength right")
    assert "22 of 24" in found and "awaiting: base-2 run 1" in found


def test_a_merge_of_another_case_awaiting_is_right_in_no_line():
    records = whole(**{"reopened-1 1": {"merge_right": AWAITING}, "reopened-1 2": {"merge_right": RIGHT}})  # fmt: skip
    found = line_of(evaluation.summary(records, LABEL), "Merges right in the other cases")
    assert "1 of 2" in found and "awaiting: reopened-1 run 1" in found


def test_the_cases_row_counts_a_run_awaiting_and_one_unsettled_right_in_neither_column():
    records = whole(**{"base-1 1": {"first_right": AWAITING, "applies_to_right": UNSETTLED}})
    records.append(record("base-1", 1, "rule", first_right=UNSETTLED))
    (row,) = [line for line in evaluation.summary(records, LABEL).splitlines() if "| base-1 |" in line]  # fmt: skip
    cells = [cell.strip() for cell in row.strip("|").split("|")]
    assert cells[2] == "1/2"  # applies to right: the unsettled run is judged, and not right
    assert cells[4] == "1/2"  # first right
    assert cells[5] == "no"  # code's rule, unsettled


def test_a_record_of_the_earlier_shape_reads_to_the_same_lines():
    """A record written before the counts were outcomes, its counts true, false and null."""
    shaped = whole(**{"base-1 1": {"first_right": WRONG}})
    earlier = []
    for each in shaped:
        old = {k: v for k, v in each.items() if k != "counts_shape"}
        for key in evaluation.COUNTS:
            old[key] = {RIGHT: True, WRONG: False, NOT_JUDGED: None}[each[key]]
        earlier.append(old)
    assert evaluation.summary(earlier, LABEL) == evaluation.summary(shaped, LABEL)


# --- the thresholds, read on a counted run of every case


def read(records: list[dict]) -> tuple[str, int]:
    return evaluation.read_out(records, LABEL, not_counted=None)


def test_every_threshold_met_exits_0_and_each_line_says_met():
    text, code = read(whole())
    assert code == 0
    for start in (
        "First option right in the base and hard cases",
        "Asked by right",
        "Strength right",
        "The owners cases right by all three verdicts",
        "Merges right in the group merge",
        "The group after right",
        "First option right in the reopened and lapsed",
    ):
        assert line_of(text, start).endswith("met.")


def wrong_in(cases: list[str], key: str, runs: int) -> dict:
    """`runs` runs wrong on `key`, run 1 of each case in turn, then run 2."""
    places = [f"{case} {n}" for n in (1, 2, 3) for case in cases if n <= by_id(case).runs]
    return {place: {key: WRONG} for place in places[:runs]}


BASE = [case.id for case in CASES if case.group == "base"]
REBUILT = [case.id for case in CASES if case.group in ("base", "hard")]
OWNERS = [case.id for case in CASES if case.group == "owners"]
MERGES = [case.id for case in CASES if case.group == "merge"]
AFTER = [case.id for case in CASES if case.group == "after"]
REOPENED = [case.id for case in CASES if case.group in ("reopened", "lapsed")]

# Each threshold: its line, its cases and its count, and the most runs wrong allowed.
LIMITS = [
    ("First option right in the base and hard cases", REBUILT, "first_right", 2),
    ("Asked by right", BASE, "asked_by_right", 4),
    ("Strength right", BASE, "strength_right", 4),
    ("The owners cases right by all three verdicts", OWNERS, "strength_right", 3),
    ("Merges right in the group merge", MERGES, "merge_right", 5),
    ("The group after right", AFTER, "after_right", 1),
    ("First option right in the reopened and lapsed", REOPENED, "first_right", 7),
]


@pytest.mark.parametrize("start, cases, key, allowed", LIMITS)
def test_each_threshold_is_met_at_its_limit_and_missed_one_run_past_it(start, cases, key, allowed):
    text, code = read(whole(**wrong_in(cases, key, allowed)))
    assert (code, line_of(text, start).endswith("met.")) == (0, True)
    text, code = read(whole(**wrong_in(cases, key, allowed + 1)))
    assert code == 6
    assert line_of(text, start).endswith("missed.")


def test_five_in_six_is_read_on_the_base_runs_judged_alone():
    """Six base runs whose wishes apply wrongly are not judged on who asks: 18 judged, of which
    15 right is five in six."""
    applies = {f"{case} 1": {"applies_to_right": WRONG, "asked_by_right": NOT_JUDGED, "strength_right": NOT_JUDGED} for case in BASE[:6]}  # fmt: skip
    wrong = {f"{case} 2": {"asked_by_right": WRONG} for case in BASE[:3]}
    text, code = read(whole(**applies, **wrong))
    assert "15 of 18" in line_of(text, "Asked by right") and code == 0
    wrong = {f"{case} 2": {"asked_by_right": WRONG} for case in BASE[:4]}
    text, code = read(whole(**applies, **wrong))
    assert code == 6


def test_a_count_awaiting_in_a_counted_run_reads_no_threshold_and_exits_7():
    """The run awaiting would leave the line met whatever its reading: still not read."""
    text, code = read(whole(**{"base-1 1": {"first_right": AWAITING}}))
    assert code == 7
    found = line_of(text, "First option right in the base and hard cases")
    assert "not read" in found and not found.endswith("met.")


def test_a_count_unsettled_is_not_right_and_its_threshold_is_read():
    text, code = read(whole(**{f"{case} 1": {"first_right": UNSETTLED} for case in REBUILT[:3]}))
    assert code == 6
    assert line_of(text, "First option right in the base and hard cases").endswith("missed.")


def test_a_line_of_other_runs_than_its_threshold_names_is_not_read_and_exits_7():
    records = [r for r in whole() if (r["case"], r["run"]) != ("merge-1", 3)]
    text, code = read(records)
    assert code == 7
    assert "not read: 26 runs" in line_of(text, "Merges right in the group merge")


def test_a_run_not_counted_reads_no_threshold_says_why_and_exits_0():
    records = whole(**wrong_in(REBUILT, "first_right", 10))
    text, code = evaluation.read_out(records, LABEL, not_counted="a development run")
    assert code == 0
    assert "Thresholds not read: a development run." in text
    found = line_of(text, "First option right in the base and hard cases")
    assert "at least 34 of 36" in found and not found.endswith(("met.", "missed."))


def test_awaiting_precedes_unsettled_in_all_of_and_zero_judged_base_runs_are_not_read():
    assert all_of() is NOT_JUDGED
    assert all_of(RIGHT, UNSETTLED, AWAITING) is AWAITING

    # An owners run holding both UNSETTLED and AWAITING must keep AWAITING visible and exit 7
    owners_awaiting = whole(
        **{"owners-1 1": {"applies_to_right": UNSETTLED, "asked_by_right": AWAITING}}
    )
    text_oa, code_oa = read(owners_awaiting)
    assert code_oa == 7
    assert "not read" in line_of(text_oa, "The owners cases right by all three verdicts")

    # All base runs failing applies_to_right -> 0 of 0 judged on asked_by/strength -> NOT_READ (7)
    all_base_wrong = {
        f"{case} {run}": {
            "applies_to_right": WRONG,
            "asked_by_right": NOT_JUDGED,
            "strength_right": NOT_JUDGED,
        }
        for case in BASE
        for run in (1, 2, 3)
    }
    text_zero, code_zero = read(whole(**all_base_wrong))
    assert code_zero == 7
    assert "not read: 0 runs judged" in line_of(text_zero, "Asked by right")
    assert "not read: 0 runs judged" in line_of(text_zero, "Strength right")
