"""Unit tests for the Planner's one call of the model: its arguments, its retries, its start check."""

import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from planner import prompts
from planner.graph import FlightsBrief
from planner.prompts import ask, check_route

VARIABLES = {"request": "{}", "meanings": "", "context": "", "preferences": "nonstop only"}
ANSWER = '{"max_stops": 0, "max_price": null, "departure_dates": []}'


@pytest.fixture
def calls(monkeypatch):
    """Replace the model with one answering at once, and record every call's arguments."""
    made = []

    async def acompletion(**arguments):
        made.append(arguments)
        message = SimpleNamespace(content=ANSWER)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    monkeypatch.setattr(prompts.litellm, "acompletion", acompletion)
    for setting in ("PLANNER_MODEL", "LLM_MODEL", "PLANNER_FALLBACK_MODEL", "LLM_FALLBACK_MODEL", "LLM_TEMPERATURE"):  # fmt: skip
        monkeypatch.delenv(setting, raising=False)
    monkeypatch.setenv("LLM_MODEL", "anthropic/claude-haiku-5-5")
    return made


async def test_a_call_asks_for_a_typed_answer_and_reads_it(calls):
    brief = await ask("brief_flights", FlightsBrief, **VARIABLES)

    assert brief.max_stops == 0
    (call,) = calls
    assert call["response_format"] is FlightsBrief
    assert "nonstop only" in call["messages"][0]["content"]


async def test_a_call_carries_the_planners_own_settings_and_no_temperature_unless_one_is_set(
    calls, monkeypatch
):
    await ask("brief_flights", FlightsBrief, **VARIABLES)
    monkeypatch.setenv("LLM_TEMPERATURE", "0.2")
    await ask("order", FlightsBrief, item="", wishes="", count=0, offers="", keep=10)

    first, second = calls
    assert first["model"] == "anthropic/claude-haiku-5-5"  # LLM_MODEL, with no PLANNER_MODEL set
    assert (first["num_retries"], first["drop_params"]) == (2, True)  # LiteLLM must be told both
    assert first["max_tokens"] == prompts.OUTPUT_TOKENS["brief_flights"]
    assert second["max_tokens"] == prompts.OUTPUT_TOKENS["order"]
    assert "temperature" not in first  # Claude's current models refuse one
    assert second["temperature"] == 0.2
    assert "api_base" not in first and "fallbacks" not in first  # an address is the route's setting


async def test_the_planners_own_model_and_fallback_come_before_the_general_ones(calls, monkeypatch):
    monkeypatch.setenv("PLANNER_MODEL", "ollama_chat/qwen4:35b-a3b")
    monkeypatch.setenv("LLM_FALLBACK_MODEL", "openai/gpt-5-mini")
    await ask("brief_flights", FlightsBrief, **VARIABLES)
    monkeypatch.setenv("PLANNER_FALLBACK_MODEL", "ollama_chat/qwen3.5:9b")
    await ask("brief_flights", FlightsBrief, **VARIABLES)

    first, second = calls
    assert first["model"] == "ollama_chat/qwen4:35b-a3b"
    assert first["fallbacks"] == ["openai/gpt-5-mini"]
    assert second["fallbacks"] == ["ollama_chat/qwen3.5:9b"]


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


async def test_a_failing_call_is_tried_again_and_raises_a_plain_exception(monkeypatch):
    """On the scripted `openai/` route the client's own two retries come first, then LiteLLM's
    two, which need `tenacity`: five requests in all."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), FailingProvider)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    FailingProvider.requests = 0
    for setting in ("PLANNER_MODEL", "PLANNER_FALLBACK_MODEL", "LLM_FALLBACK_MODEL", "LLM_TEMPERATURE"):  # fmt: skip
        monkeypatch.delenv(setting, raising=False)
    monkeypatch.setenv("LLM_MODEL", "openai/planner")
    monkeypatch.setenv("OPENAI_API_BASE", f"http://127.0.0.1:{server.server_port}/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "a-placeholder")
    try:
        with pytest.raises(Exception):
            await ask("brief_flights", FlightsBrief, **VARIABLES)
    finally:
        server.shutdown()

    assert FailingProvider.requests == 5


def test_tenacity_is_installed_so_that_litellm_retries_at_all():
    import tenacity  # noqa: F401  (LiteLLM swallows its absence and retries nothing)


def test_the_planner_refuses_to_start_on_a_route_without_a_typed_answer(monkeypatch, caplog):
    monkeypatch.setenv("LLM_MODEL", "some/model")
    monkeypatch.delenv("PLANNER_MODEL", raising=False)
    monkeypatch.setattr(prompts.litellm, "get_supported_openai_params", lambda **_: ["temperature"])

    with pytest.raises(RuntimeError, match="response_format"):
        check_route()


def test_an_argument_missing_from_the_route_is_logged(monkeypatch, caplog):
    monkeypatch.setenv("LLM_MODEL", "some/model")
    monkeypatch.delenv("PLANNER_MODEL", raising=False)
    monkeypatch.setattr(prompts.litellm, "get_supported_openai_params", lambda **_: ["response_format"])

    with caplog.at_level(logging.WARNING):
        check_route()

    assert "max_tokens" in caplog.text


def test_a_provider_unknown_to_litellm_is_logged_and_the_planner_starts(monkeypatch, caplog):
    monkeypatch.setenv("LLM_MODEL", "some/model")
    monkeypatch.delenv("PLANNER_MODEL", raising=False)
    monkeypatch.setattr(prompts.litellm, "get_supported_openai_params", lambda **_: None)

    with caplog.at_level(logging.WARNING):
        check_route()

    assert "cannot tell" in caplog.text


def test_a_planner_with_no_model_set_refuses_to_start(monkeypatch):
    monkeypatch.delenv("PLANNER_MODEL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)

    with pytest.raises(RuntimeError, match="PLANNER_MODEL"):
        check_route()
