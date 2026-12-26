"""The guards of Booking's evaluation: what a run measures, the freeze of its texts, the plans it
runs on, its cost cap priced at the answering model's price, and the reading of its records.

Before any request a run is refused where it does not say what it measures, sets a fallback
model, runs on prompts or tools other than the frozen ones, resumes a file of other texts,
other plans, another commit or another kind of run, holds a trip approved on a ticket of several
journeys failing a wish settled by the approval, or is given a cap with a model standing in no row
of the price table. A run stops before a run of a case that could pass its cap, and at a
request answered with no usage. A file of records of no stamp is read by `--unstamped` alone.
"""

import asyncio
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import coordinator_eval as evaluation
import pytest
import scripted
from booking_agent import prompts
from conftest import d, flown, stayed
from coordinator_cases import by_id
from google.adk.models.lite_llm import LiteLLMClient
from judged import Outcome
from test_coordinator_eval import CASE, PLANS, recorded
from test_coordinator_eval import model as scripted_model  # noqa: F401  (a fixture)
from test_coordinator_outcomes import LABEL, whole
from trips import quoted

HAIKU = "anthropic/claude-haiku-5-5"
SONNET = "anthropic/claude-sonnet-5-5"
COMMIT = "0123456789abcdef0123456789abcdef01234567"


def main(argv: list[str]) -> int:
    return asyncio.run(evaluation.main(argv))


# --- the freeze of the texts


def test_the_shipped_prompts_and_tools_are_the_frozen_ones():
    evaluation.assert_frozen()
    assert evaluation.checksums() == (evaluation.PROMPTS_SHA256, evaluation.TOOLS_SHA256)


def test_the_freeze_holds_every_prompt_file_and_the_tools_of_the_three_turns():
    files = {path.name.split(".")[0] for path in Path(prompts.__file__).parent.glob("*.md")}
    assert set(evaluation.prompt_texts()) == files
    assert files == {"scope", "merge", "propose", "wish_reading"}
    tools = evaluation.tool_definitions()
    assert {turn: [tool["name"] for tool in each] for turn, each in tools.items()} == {
        "scope": ["scope_wishes"],
        "merge": ["merge_wishes"],
        "propose": ["present", "request_clarification"],
    }


@pytest.mark.parametrize("name", evaluation.PROMPTS)
def test_a_changed_prompt_is_refused(monkeypatch, name):
    shipped = evaluation.prompt_texts()
    monkeypatch.setattr(
        evaluation, "prompt_texts", lambda: {**shipped, name: shipped[name] + "\nMore."}
    )
    with pytest.raises(evaluation.Refused, match="prompts' sha256"):
        evaluation.assert_frozen()


def test_a_changed_tool_is_refused(monkeypatch):
    shipped = evaluation.tool_definitions()
    changed = {**shipped, "scope": [{**shipped["scope"][0], "description": "Read the wishes."}]}
    monkeypatch.setattr(evaluation, "tool_definitions", lambda: changed)
    with pytest.raises(evaluation.Refused, match="tools' sha256"):
        evaluation.assert_frozen()


def test_a_prompt_version_other_than_the_frozen_one_is_refused(monkeypatch):
    monkeypatch.setenv("PROMPT_VERSION", "v2")
    with pytest.raises(evaluation.Refused, match="v2"):
        evaluation.assert_frozen()


# --- what a run measures


def test_a_run_on_a_model_names_the_commit_measured_or_says_it_is_a_development_run():
    with pytest.raises(evaluation.Refused, match="--commit.*--development"):
        evaluation.measured_as(None, False, dry=False, fallback=None)
    with pytest.raises(evaluation.Refused, match="not both"):
        evaluation.measured_as(COMMIT, True, dry=False, fallback=None)
    with pytest.raises(evaluation.Refused, match="40 hexadecimal"):
        evaluation.measured_as("abc123", False, dry=False, fallback=None)
    evaluation.measured_as(COMMIT, False, dry=False, fallback=None)
    evaluation.measured_as(None, True, dry=False, fallback=None)


def test_a_run_on_a_model_setting_a_fallback_model_is_refused():
    with pytest.raises(evaluation.Refused, match="fallback"):
        evaluation.measured_as(None, True, dry=False, fallback="anthropic/other")


def test_a_run_of_codes_rule_alone_names_no_commit_and_is_no_development_run():
    evaluation.measured_as(None, False, dry=True, fallback=None)
    for commit, development in ((COMMIT, False), (None, True)):
        with pytest.raises(evaluation.Refused, match="code's rule alone"):
            evaluation.measured_as(commit, development, dry=True, fallback=None)


@pytest.mark.parametrize(
    "commit, development, dry, whole_run, why",
    [
        (COMMIT, False, False, True, None),
        (None, True, False, True, "a development run"),
        (COMMIT, False, False, False, "a run of part of the cases"),
        (None, False, True, True, "a run of code's rule alone"),
    ],
)
def test_thresholds_are_read_on_a_counted_run_of_every_case_alone(
    commit, development, dry, whole_run, why
):
    assert evaluation.not_counted(commit, development, dry=dry, whole=whole_run) == why


# --- resuming a file


OWN = {
    "prompts_sha256": "p" * 64,
    "tools_sha256": "t" * 64,
    "plans_sha256": "a" * 64,
    "proposing_cap": 150,
}


def stamped(commit=None, development=True, **changed) -> dict:
    return {"case": "base-1", "run": 1, "commit": commit, "development": development, **OWN, **changed}  # fmt: skip


def test_a_file_of_records_of_no_stamp_is_refused_and_named_for_unstamped(tmp_path):
    with pytest.raises(evaluation.Refused, match="no stamp.*--unstamped"):
        evaluation.resumable([{"case": "base-1", "run": 1}], tmp_path, None, True, OWN)


@pytest.mark.parametrize(
    "key, value, named",
    [
        ("prompts_sha256", "q" * 64, "prompts"),
        ("tools_sha256", "u" * 64, "tools"),
        ("plans_sha256", "b" * 64, "plans"),
        ("proposing_cap", 40, "BOOKING_PROPOSING_CAP"),
    ],
)
def test_a_file_of_records_of_other_texts_other_plans_or_another_cap_is_refused(
    tmp_path, key, value, named
):
    with pytest.raises(evaluation.Refused, match=named):
        evaluation.resumable([stamped(**{key: value})], tmp_path, None, True, OWN)


def test_a_counted_run_resumes_the_records_of_its_own_commit_alone(tmp_path):
    evaluation.resumable([stamped(COMMIT, False)], tmp_path, COMMIT, False, OWN)
    with pytest.raises(evaluation.Refused, match="another commit"):
        evaluation.resumable([stamped("f" * 40, False)], tmp_path, COMMIT, False, OWN)
    with pytest.raises(evaluation.Refused, match="development records"):
        evaluation.resumable([stamped()], tmp_path, COMMIT, False, OWN)


def test_a_development_run_resumes_development_records_alone(tmp_path):
    evaluation.resumable([stamped()], tmp_path, None, True, OWN)
    with pytest.raises(evaluation.Refused, match="counted"):
        evaluation.resumable([stamped(COMMIT, False)], tmp_path, None, True, OWN)


def test_a_run_of_codes_rule_alone_resumes_none_of_a_model_in_use(tmp_path):
    evaluation.resumable([stamped(None, False)], tmp_path, None, False, OWN)
    with pytest.raises(evaluation.Refused, match="code's rule alone"):
        evaluation.resumable([stamped()], tmp_path, None, False, OWN)


# --- a run, its stamp and its plans


def plans_file(path, plans=PLANS):
    lines = [
        {
            "case": case,
            "revision": revision,
            "item": item,
            "made_at": found.made_at.isoformat(),
            "plan": found.plan.model_dump(mode="json"),
        }
        for (case, revision, item), found in plans.items()
    ]
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    return path


async def evaluate(plans, out, **arguments):
    return await evaluation.evaluate(
        [CASE], plans, out, runs=1, label="scripted", rule=False, **arguments
    )


@pytest.mark.usefixtures("scripted_model")
async def test_each_record_is_stamped_with_what_it_measures_and_the_plans_it_ran_on(tmp_path):
    """The model answers no request (each run begins with no rule), so code's rule answers."""
    plans = plans_file(tmp_path / "plans.jsonl")
    (found,) = await evaluate(plans, tmp_path / "runs.jsonl", development=True)
    assert (found["commit"], found["development"]) == (None, True)
    assert (found["prompts_sha256"], found["tools_sha256"]) == evaluation.checksums()
    assert found["plans_sha256"] == hashlib.sha256(plans.read_bytes()).hexdigest()
    assert found["proposing_cap"] == 150 and found["counts_shape"] == 2
    assert found["first_right"] is Outcome.WRONG and found["merge_right"] is Outcome.NOT_JUDGED
    route = f"openai/{scripted.MODEL}"
    assert found["usage"] == [used(route, None, None, failed=True)] * 2
    assert found["unmeasured"] == 0
    written = json.loads((tmp_path / "runs.jsonl").read_text())
    assert written["first_right"] == "wrong" and written["plans_sha256"] == found["plans_sha256"]


@pytest.mark.usefixtures("scripted_model")
async def test_a_run_on_other_plans_is_refused_before_any_request(tmp_path):
    plans = plans_file(tmp_path / "plans.jsonl")
    out = tmp_path / "runs.jsonl"
    await evaluate(plans, out, development=True)
    plans.write_text(plans.read_text() + "\n")  # the same plans, other bytes
    out.write_text(out.read_text().replace('"run": 1', '"run": 2'))  # run 1 not yet recorded
    scripted.script()
    with pytest.raises(evaluation.Refused, match="the plans"):
        await evaluate(plans, out, development=True)
    assert scripted.requests() == [] and scripted.unanswered() == []


def returning(number: str, *, stops: bool):
    """A ticket out and home, its flight home of the number given, with a stop or without."""
    found = flown([d(10), d(14)], [500])
    *before, home = found.offered.journeys
    (segment,) = home.segments
    segments = [segment.model_copy(update={"number": number})] * (2 if stops else 1)
    offered = found.offered.model_copy(
        update={"journeys": [*before, home.model_copy(update={"segments": segments})]}
    )
    return quoted(found.model_copy(update={"offered": offered}), number)


@pytest.mark.usefixtures("scripted_model")
async def test_a_wish_settled_on_a_ticket_out_and_home_failing_it_is_refused_before_any_request(
    tmp_path,
):
    """Approved with a stop on the way home though the parties fly nonstop: no field of the case
    tells the journey failing the wish, so no first option is judged on it."""
    case = by_id("reopened-3")
    first = {
        1: [returning("901", stops=True)],
        2: [returning("902", stops=False)],
        3: [quoted(flown([d(12)], [100]), "903")],
        4: [quoted(stayed(d(10), d(12), [400]), "904")],
        5: [quoted(stayed(d(12), d(14), [400]), "905")],
    }
    plans = plans_file(tmp_path / "plans.jsonl", recorded(case.id, 1, first))
    with pytest.raises(evaluation.Refused, match="reopened-3: .*item 1.*2 journeys"):
        await evaluation.evaluate(
            [CASE, case],
            plans,
            tmp_path / "runs.jsonl",
            runs=1,
            label="scripted",
            rule=False,
            development=True,
        )
    assert scripted.requests() == []


# --- prices and the cap


def test_a_request_is_priced_by_its_models_row_and_past_the_tiers_bound_at_the_tier_above():
    assert evaluation.request_cost(HAIKU, 100_000, 1_000) == pytest.approx(0.0105)
    assert evaluation.request_cost(HAIKU, 100_001, 1_000) == pytest.approx(
        (100_001 * 0.50 + 1_000 * 2.50) / 1e6
    )
    assert evaluation.request_cost(SONNET, 100_000, 1_000) == pytest.approx(0.21)


def test_a_model_standing_in_no_row_is_refused():
    with pytest.raises(evaluation.Refused, match="no price"):
        evaluation.request_cost("ollama_chat/qwen", 10, 10)
    with pytest.raises(evaluation.Refused, match="no price"):
        evaluation.run_at_the_limit("ollama_chat/qwen")


def test_a_run_at_the_limit_is_the_most_requests_of_a_run_each_at_the_limit():
    requests = 2 * evaluation.agent_module.REFUSED_CALLS
    each = evaluation.request_cost(
        HAIKU, evaluation.REQUEST_INPUT_TOKENS, evaluation.agent_module.OUTPUT_TOKENS
    )
    assert evaluation.RUN_REQUESTS == requests
    assert evaluation.run_at_the_limit(HAIKU) == pytest.approx(requests * each)
    assert evaluation.run_at_the_limit(SONNET) == pytest.approx(
        20 * evaluation.run_at_the_limit(HAIKU)
    )


def used(model: str, input_tokens: int | None, output_tokens: int | None = 0, failed=False):
    return {"model": model, "input_tokens": input_tokens, "output_tokens": output_tokens, "failed": failed}  # fmt: skip


def test_records_of_two_models_are_summed_each_by_its_own_row():
    records = [
        {"case": "base-1", "run": 1, "usage": [used(HAIKU, 10_000, 1_000)]},
        {"case": "base-1", "run": 2, "usage": [used(SONNET, 10_000, 1_000), used(HAIKU, 0, 0)]},
    ]
    assert evaluation.spent_on(records, "a file") == pytest.approx(
        evaluation.request_cost(HAIKU, 10_000, 1_000)
        + evaluation.request_cost(SONNET, 10_000, 1_000)
    )


def test_a_request_failed_is_taken_at_the_limit():
    failed = {"case": "base-1", "run": 1, "usage": [used(HAIKU, 0, 0, failed=True)]}
    largest = evaluation.request_cost(
        HAIKU, evaluation.REQUEST_INPUT_TOKENS, evaluation.agent_module.OUTPUT_TOKENS
    )
    assert evaluation.cost(failed) == pytest.approx(largest)


def test_a_record_of_a_request_with_no_usage_has_no_cost_and_stops_the_spending_read():
    unread = {"case": "base-1", "run": 1, "usage": [used(HAIKU, None, None)]}
    assert evaluation.cost(unread) is None
    with pytest.raises(evaluation.Unmeasured, match="base-1 run 1"):
        evaluation.spent_on([unread], "a file")


def test_a_record_naming_no_usage_or_an_unpriced_model_is_refused_by_the_spending_read():
    with pytest.raises(evaluation.Refused, match="no usage"):
        evaluation.spent_on([{"case": "base-1", "run": 1}], "a file")
    with pytest.raises(evaluation.Refused, match="no price"):
        evaluation.spent_on([{"case": "base-1", "run": 1, "usage": [used("x/y", 1)]}], "a file")


def test_the_price_table_is_printed_as_canonical_json(capsys):
    assert main(["--prices"]) == 0
    printed = capsys.readouterr().out.strip()
    assert printed == evaluation.prices_json()
    assert json.loads(printed)[HAIKU] == [
        {"input_usd": 0.1, "output_usd": 0.5, "up_to_input_tokens": 100_000},
        {"input_usd": 0.5, "output_usd": 2.5, "up_to_input_tokens": None},
    ]


class Faked:
    """`run_case` replaced: each run a record of one request on the model, of the tokens given."""

    def __init__(self, monkeypatch, model: str, input_tokens: int | None = 10_000, unmeasured=0):
        self.made: list[tuple[str, int]] = []
        self.model, self.input_tokens, self.unmeasured = model, input_tokens, unmeasured
        monkeypatch.setattr(evaluation, "run_case", self.run_case)

    async def run_case(self, case, recorded, scripted_, *, run, model, label):
        self.made.append((case.id, run))
        output = None if self.input_tokens is None else 1_000
        return {
            "case": case.id,
            "group": case.group,
            "run": run,
            "model": label,
            "answer": None,
            "first_right": Outcome.WRONG,
            "ended_by": "model",
            "seconds": 0.0,
            "usage": [used(self.model, self.input_tokens, output)],
            "unmeasured": self.unmeasured,
        }


async def run_faked(tmp_path, **arguments):
    tmp_path.mkdir(exist_ok=True)
    plans = plans_file(tmp_path / "plans.jsonl")
    return await evaluation.evaluate(
        [by_id("base-1"), by_id("hard-21")],
        plans,
        tmp_path / "runs.jsonl",
        runs=2,
        label=LABEL,
        rule=False,
        development=True,
        **arguments,
    )


def lines_of(path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


async def test_the_cap_stops_before_a_run_that_could_pass_it(monkeypatch, tmp_path):
    monkeypatch.setenv("LLM_MODEL", HAIKU)
    faked = Faked(monkeypatch, HAIKU)
    run_cost = evaluation.request_cost(HAIKU, 10_000, 1_000)
    cap = evaluation.run_at_the_limit(HAIKU) + 2.5 * run_cost
    with pytest.raises(evaluation.Capped) as capped:
        await run_faked(tmp_path, cap=cap)
    assert faked.made == [("base-1", 1), ("base-1", 2), ("hard-21", 1)]
    assert len(capped.value.records) == 3 and len(lines_of(tmp_path / "runs.jsonl")) == 3


async def test_the_cap_counts_the_spending_of_other_files_and_stops_at_the_same_usd_on_a_dearer_model(
    monkeypatch, tmp_path
):
    """On a model twenty times dearer the cap that let three runs start lets none."""
    monkeypatch.setenv("LLM_MODEL", SONNET)
    faked = Faked(monkeypatch, SONNET)
    cap = evaluation.run_at_the_limit(HAIKU) + 2.5 * evaluation.request_cost(HAIKU, 10_000, 1_000)
    with pytest.raises(evaluation.Capped):
        await run_faked(tmp_path, cap=cap)
    assert faked.made == []
    monkeypatch.setenv("LLM_MODEL", HAIKU)
    faked = Faked(monkeypatch, HAIKU)
    with pytest.raises(evaluation.Capped):
        await run_faked(tmp_path / "spent", cap=cap, spent=cap)
    assert faked.made == []


async def test_a_cap_given_with_a_model_standing_in_no_row_is_refused_with_no_request(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("LLM_MODEL", "ollama_chat/qwen")
    faked = Faked(monkeypatch, "ollama_chat/qwen")
    with pytest.raises(evaluation.Refused, match="no price"):
        await run_faked(tmp_path, cap=1.0)
    assert faked.made == []
    await run_faked(tmp_path)  # with no cap, no price is needed
    assert len(faked.made) == 4


async def test_a_request_answered_with_no_usage_stops_the_run_its_record_written(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("LLM_MODEL", HAIKU)
    faked = Faked(monkeypatch, HAIKU, input_tokens=None, unmeasured=1)
    with pytest.raises(evaluation.Unmeasured, match="base-1 run 1"):
        await run_faked(tmp_path, cap=1.0)
    assert faked.made == [("base-1", 1)] and len(lines_of(tmp_path / "runs.jsonl")) == 1


async def test_a_response_with_no_usage_is_counted_apart_never_as_zero_tokens(monkeypatch):
    async def no_usage(client, model, messages, tools, **arguments):
        message = SimpleNamespace(tool_calls=None)
        return SimpleNamespace(usage=None, choices=[SimpleNamespace(message=message)])

    monkeypatch.setattr(LiteLLMClient, "acompletion", no_usage)
    calls = evaluation.Calls()
    with calls.recording():
        await LiteLLMClient.acompletion(None, HAIKU, [], [])
    assert calls.made[0]["input_tokens"] is None
    turn = evaluation._turn(calls.made, set())
    assert turn["unmeasured"] == 1 and turn["usage"] == [used(HAIKU, None, None)]


def test_the_calls_of_the_scripted_model_are_neither_priced_nor_counted_unmeasured():
    scripted_call = {
        "model": f"openai/{evaluation.NO_MODEL}",
        "tools": [],
        "calls": [],
        "input_tokens": None,
        "output_tokens": None,
        "failed": "refused",
        "characters": 0,
    }
    turn = evaluation._turn([scripted_call], {"propose"})
    assert (turn["usage"], turn["unmeasured"]) == ([], 0)


# --- records of no stamp


def unstamped_file(path, records) -> str:
    lines = []
    for each in records:
        old = {k: v for k, v in each.items() if k != "counts_shape"}
        for key in evaluation.COUNTS:
            old[key] = {"right": True, "wrong": False, "not_judged": None}[old[key]]
        lines.append(json.dumps(old))
    path.write_text("\n".join(lines) + "\n")
    return str(path)


def test_records_of_no_stamp_are_read_by_unstamped_alone_not_counted(tmp_path, capsys):
    path = unstamped_file(tmp_path / "old.jsonl", whole())
    assert main(["--unstamped", path]) == 0
    printed = capsys.readouterr().out
    assert printed.lstrip().startswith("Records of no stamp, read again, not counted")
    assert "First option right in the base and hard cases: 36 of 36 runs" in printed
    assert "at least 34 of 36; met." in printed


def test_records_of_no_stamp_missing_a_threshold_still_exit_0(tmp_path, capsys):
    records = whole(**{f"reopened-{n} 1": {"first_right": Outcome.WRONG} for n in range(1, 7)})
    records = [
        r | ({"first_right": Outcome.WRONG} if r["case"].startswith("lapsed") else {})
        for r in records
    ]
    path = unstamped_file(tmp_path / "old.jsonl", records)
    assert main(["--unstamped", path]) == 0
    assert "missed." in capsys.readouterr().out


def test_a_stamped_record_given_to_unstamped_is_refused(tmp_path, capsys):
    path = tmp_path / "mixed.jsonl"
    unstamped_file(path, whole()[:2])
    path.write_text(path.read_text() + json.dumps(stamped()) + "\n")
    assert main(["--unstamped", str(path)]) == 2
    assert "stamp" in capsys.readouterr().err
