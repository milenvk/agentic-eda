"""The cost cap of the plans of Booking's evaluation (`plan_requests.py`), with the Planner's
graph replaced by a stand-in returning each plan's calls as recorded.

Each call is priced at the price of the model named by its plan's line (`PRICES`), a call
failed with no usage read at its cost at the limit. Before each request planned, the script
stops when the plans written and one item at the limit would pass the cap (exit 3); a plan
reused asks no model and costs nothing. A cap given on a model of no row of `PRICES`, or on a
plans file whose calls name no usage read, is refused before any request (exit 2), and a call
answered with no usage stops the script, its plan written (exit 5).
"""

import json
from types import SimpleNamespace

import plan_requests
import planner_eval
import pytest
from agentic_eda.broker import WireEvent
from agentic_eda.contracts import data_of
from planner_cases import CASES
from travel_agency.event_types import PLAN_REQUESTED

HAIKU = "anthropic/claude-haiku-5-5"


def requests_file(path, *cases):
    """One request a case, its item 1, each asking what its case asks."""
    lines = []
    for one in cases:
        request = planner_eval.request_of(one)
        event = WireEvent(id=one.id, type=PLAN_REQUESTED, source="Test", data=data_of(request))
        lines.append(
            {
                "case": one.id,
                "revision": 1,
                "item": 1,
                "event": event.model_dump(mode="json", exclude_none=True),
            }
        )
    path.write_text("".join(json.dumps(line) + "\n" for line in lines))
    return path


def call(input_tokens=10_000, output_tokens=1_000, *, read=True, failed=None):
    return {
        "prompt": "translate_flights",
        "input_tokens": input_tokens if read else 0,
        "output_tokens": output_tokens if read else 0,
        "usage_read": read,
        "answer": None,
        "failed": failed,
        "seconds": 0.1,
    }


class StandIn:
    """`planned` replaced: each request planned with the calls given, in turn."""

    def __init__(self, monkeypatch, *calls: list[dict]):
        self.calls = list(calls)
        self.planned: list[str] = []
        monkeypatch.setattr(plan_requests, "planned", self.plan)
        monkeypatch.setattr(plan_requests.prompts, "check_route", lambda: None)
        monkeypatch.setenv("PLANNER_MODEL", HAIKU)

    async def plan(self, request, ask, limit, thread):
        self.planned.append(thread)
        plan = SimpleNamespace(alternatives=[], model_dump=lambda mode: {"alternatives": []})
        return plan, self.calls.pop(0), 0.5


def lines_of(path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def run(*argv) -> int:
    import asyncio

    return asyncio.run(plan_requests.main([str(each) for each in argv]))


def test_a_cap_on_a_model_of_no_price_is_refused_before_any_request(monkeypatch, tmp_path):
    stand_in = StandIn(monkeypatch, [call()])
    monkeypatch.setenv("PLANNER_MODEL", "ollama_chat/qwen")
    requests = requests_file(tmp_path / "requests.jsonl", CASES[0])
    assert run("--requests", requests, "--out", tmp_path / "plans.jsonl", "--cap", 1) == 2
    assert stand_in.planned == []


def test_the_cap_stops_before_an_item_that_could_pass_it(monkeypatch, tmp_path):
    each = [call(), call()]
    stand_in = StandIn(monkeypatch, each, each, each)
    one = 2 * planner_eval.request_cost(HAIKU, 10_000, 1_000)
    cap = planner_eval.item_at_the_limit(HAIKU) + 1.5 * one
    requests = requests_file(tmp_path / "requests.jsonl", *CASES[:3])
    out = tmp_path / "plans.jsonl"
    assert run("--requests", requests, "--out", out, "--cap", cap) == 3
    assert len(stand_in.planned) == 2 and len(lines_of(out)) == 2
    assert [line["reused"] for line in lines_of(out)] == [False, False]


def test_a_plan_reused_costs_nothing_and_asks_no_model(monkeypatch, tmp_path):
    stand_in = StandIn(monkeypatch, [call(), call()])
    requests = requests_file(tmp_path / "requests.jsonl", CASES[0], CASES[0])
    lines = [json.loads(line) for line in requests.read_text().splitlines()]
    lines[1]["revision"] = 2  # the same request, under another line
    requests.write_text("".join(json.dumps(line) + "\n" for line in lines))
    out = tmp_path / "plans.jsonl"
    assert run("--requests", requests, "--out", out) == 0
    assert len(stand_in.planned) == 1
    assert [line["reused"] for line in lines_of(out)] == [False, True]
    spent = plan_requests.spent_on(lines_of(out), str(out))
    assert spent == pytest.approx(2 * planner_eval.request_cost(HAIKU, 10_000, 1_000))


def test_a_call_answered_with_no_usage_stops_the_script_its_plan_written(monkeypatch, tmp_path):
    StandIn(monkeypatch, [call(), call(read=False)], [call(), call()])
    requests = requests_file(tmp_path / "requests.jsonl", *CASES[:2])
    out = tmp_path / "plans.jsonl"
    assert run("--requests", requests, "--out", out, "--cap", 1) == 5
    assert len(lines_of(out)) == 1


def test_a_call_failed_with_no_usage_read_is_taken_at_the_limit(monkeypatch, tmp_path):
    line = {"case": "a", "revision": 1, "item": 1, "model": HAIKU, "reused": False}
    line["calls"] = [call(read=False, failed="RuntimeError: down")]
    expected = planner_eval.call_at_the_limit(HAIKU, "translate_flights")
    assert plan_requests.spent_on([line], "a file") == pytest.approx(expected)


def test_a_plans_file_naming_no_usage_by_call_is_refused_under_a_cap(monkeypatch, tmp_path):
    stand_in = StandIn(monkeypatch, [call(), call()])
    out = tmp_path / "plans.jsonl"
    earlier = {"case": "z", "revision": 1, "item": 1, "model": HAIKU, "calls": [{"input_tokens": 5}]}  # fmt: skip
    out.write_text(json.dumps(earlier) + "\n")
    requests = requests_file(tmp_path / "requests.jsonl", CASES[0])
    assert run("--requests", requests, "--out", out, "--cap", 1) == 2
    assert stand_in.planned == []


def test_a_run_of_no_model_costs_nothing_under_a_cap(monkeypatch, tmp_path):
    no = [call(read=False, failed="RuntimeError: no model is asked")] * 2
    stand_in = StandIn(monkeypatch, no, no)
    requests = requests_file(tmp_path / "requests.jsonl", *CASES[:2])
    out = tmp_path / "plans.jsonl"
    assert run("--requests", requests, "--out", out, "--no-model", "--cap", 0) == 0
    assert len(stand_in.planned) == 2
    assert plan_requests.spent_on(lines_of(out), str(out)) == 0
