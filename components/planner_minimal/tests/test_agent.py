"""Unit tests for the chapter 1 Planner: the LLM is mocked, the broker is a stub."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from agentic_eda.broker import WireEvent
from planner_minimal import agent
from travel_agency.event_types import PLAN_PROPOSED, PLAN_REQUESTED

FAKE_ALTERNATIVES = [
    {
        "basis": "other",
        "label": "best value",
        "rationale": "Nonstop to Madrid, three days there, then on to Lisbon and home.",
        "offered": {
            "kind": "flights",
            "tickets": [
                {
                    "journeys": [
                        {
                            "journey": 1,
                            "segments": [
                                {
                                    "carrier": "WW",
                                    "number": "421",
                                    "origin": "JFK",
                                    "destination": "MAD",
                                    "departs": "2027-05-10T08:30:00Z",
                                    "arrives": "2027-05-10T15:40:00Z",
                                }
                            ],
                        }
                    ],
                    "fare_conditions": "exchange for 150, no refund",
                    "offer": None,
                }
            ],
        },
        "total": {"amount": "1840.00", "currency": "USD"},
    }
]
FAKE_REPLY = json.dumps({"alternatives": FAKE_ALTERNATIVES})


@pytest.fixture
def llm(monkeypatch):
    """Replace litellm.acompletion with a deterministic fake and record the call."""
    calls = []

    async def fake_acompletion(*, model, messages, response_format=None, **settings):
        calls.append({"model": model, "messages": messages, "response_format": response_format, **settings})
        message = SimpleNamespace(content=FAKE_REPLY)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    monkeypatch.setattr(agent.litellm, "acompletion", fake_acompletion)
    monkeypatch.delenv("PLANNER_MODEL", raising=False)
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("PLANNING_SECONDS", "0")
    return calls


def plan_requested() -> WireEvent:
    return WireEvent(
        id="req-42",
        type=PLAN_REQUESTED,
        source="RequestTripScript",
        data={"kind": "flights", "destination": "Lisbon", "travelers": 2},
    )


async def test_replies_with_a_plan_carrying_the_request_id(broker, llm):
    await agent.plan(broker, plan_requested())

    (reply,) = broker.published
    assert reply.type == PLAN_PROPOSED
    assert reply.source == agent.SOURCE == "PlannerAgent"
    assert reply.data == {"request_id": "req-42", "alternatives": FAKE_ALTERNATIVES}


def test_the_plan_has_the_shape_of_every_later_chapter():
    """One alternative for one flights item, and no offers: the contract of chapter 2."""
    from travel_agency.events.planning import Alternative

    (alternative,) = [Alternative.model_validate(a) for a in FAKE_ALTERNATIVES]
    assert alternative.offered.kind == "flights"
    asked = agent.PROMPT.format(request="")
    assert "offered" in asked and '"kind": "flights"' in asked
    assert '"tickets": [' in asked and '"journeys": [' in asked and '"journey": 1' in asked  # the contract's shape
    assert "one ticket covering every journey" in asked
    assert "booking" not in asked.lower()


async def test_reasons_over_the_request_with_the_configured_model(broker, llm):
    await agent.plan(broker, plan_requested())

    (call,) = llm
    assert call["model"] == "test-model"
    assert "Lisbon" in call["messages"][0]["content"]
    assert call["response_format"] == {"type": "json_object"}
    assert call["num_retries"] == 2
    assert "temperature" not in call and "api_base" not in call


async def test_the_planners_own_model_comes_before_the_general_one(broker, llm, monkeypatch):
    monkeypatch.setenv("PLANNER_MODEL", "planner-model")

    await agent.plan(broker, plan_requested())

    assert llm[0]["model"] == "planner-model"


async def test_a_fast_model_is_held_to_the_45_second_mark(broker, llm, monkeypatch, caplog):
    import logging

    monkeypatch.setenv("PLANNING_SECONDS", "45")
    naps = []

    async def fake_sleep(seconds):
        naps.append(seconds)

    monkeypatch.setattr(agent.asyncio, "sleep", fake_sleep)
    with caplog.at_level(logging.INFO, logger=agent.SOURCE):
        await agent.plan(broker, plan_requested())

    (nap,) = naps
    assert 40 < nap <= 45  # the instant fake inference leaves nearly the full hold
    assert broker.published  # the reply still goes out, after the hold
    assert "reasoning finished in" in caplog.text  # the real inference time is reported


async def test_no_hold_when_planning_seconds_is_zero(broker, llm, monkeypatch):
    naps = []

    async def fake_sleep(seconds):
        naps.append(seconds)

    monkeypatch.setattr(agent.asyncio, "sleep", fake_sleep)
    await agent.plan(broker, plan_requested())

    assert naps == []


class FailingProvider(BaseHTTPRequestHandler):
    """A provider down: every request is answered with HTTP 500, and counted."""

    requests = 0

    def do_POST(self):
        type(self).requests += 1
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.send_response(500)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"error": {"message": "down", "type": "server_error"}}')

    def log_message(self, *args):
        pass


async def test_a_failing_call_is_tried_again_before_the_activation_fails(broker, monkeypatch):
    """On the `openai/` route the client's own two retries come first, then LiteLLM's two,
    which need `tenacity`: five requests in all."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), FailingProvider)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.delenv("PLANNER_MODEL", raising=False)
    monkeypatch.setenv("LLM_MODEL", "openai/planner")
    monkeypatch.setenv("OPENAI_API_BASE", f"http://127.0.0.1:{server.server_port}/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "a-placeholder")
    try:
        with pytest.raises(Exception):
            await agent.plan(broker, plan_requested())
    finally:
        server.shutdown()

    assert FailingProvider.requests == 5
    assert broker.published == []  # nothing is answered; the broker delivers the request again
