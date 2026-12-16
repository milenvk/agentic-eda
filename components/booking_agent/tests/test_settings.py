"""The Booking agent's settings of its own: its model and the arguments of every model call, the
check of the route at start, the cap of the proposing request, the limit of model calls given
where the agent is attached, and the table of the plans, named alike by the app and by its
preparation step."""

import importlib
import logging
import sys

import pytest
from agentic_eda.activator import Activator
from booking_agent import agent as agent_module
from booking_agent import prepare, wiring
from booking_agent.agent import (
    MERGING_CALLS,
    OUTPUT_TOKENS,
    PROPOSING_CALLS,
    SCOPING_CALLS,
    build_agent,
    check_route,
    model_name,
    model_settings,
)
from booking_agent.requests import proposing_cap

SETTINGS = (
    "BOOKING_MODEL",
    "LLM_MODEL",
    "BOOKING_FALLBACK_MODEL",
    "LLM_FALLBACK_MODEL",
    "LLM_TEMPERATURE",
    "LLM_REASONING_EFFORT",
    "BOOKING_PROPOSING_CAP",
)


@pytest.fixture(autouse=True)
def unset(monkeypatch):
    for name in SETTINGS:
        monkeypatch.delenv(name, raising=False)


def test_a_model_call_carries_the_agents_own_settings_and_no_temperature_unless_one_is_set(
    monkeypatch,
):
    assert model_settings() == {"num_retries": 2, "drop_params": True, "max_tokens": 16_000}
    assert OUTPUT_TOKENS == 16_000
    monkeypatch.setenv("LLM_TEMPERATURE", "0.2")
    assert model_settings()["temperature"] == 0.2
    assert "parallel_tool_calls" not in model_settings()  # the Trip's rules refuse a second call


def test_the_agents_model_holds_its_own_settings(monkeypatch):
    """The three turns share one model, built with the agent's settings and nothing more."""
    monkeypatch.setenv("LLM_MODEL", "openai/booking-agent")
    agent = build_agent()
    model = agent.propose.model
    assert agent.scope.model is model and agent.merge.model is model
    assert model.model == "openai/booking-agent"
    given = model._additional_args  # what LiteLLM is handed with every call
    assert (given["num_retries"], given["max_tokens"], given["drop_params"]) == (2, 16_000, True)
    assert "temperature" not in given and "parallel_tool_calls" not in given
    assert "fallbacks" not in given and "reasoning_effort" not in given


def test_a_reasoning_effort_is_sent_only_when_one_is_set(monkeypatch):
    assert "reasoning_effort" not in model_settings()
    monkeypatch.setenv("LLM_REASONING_EFFORT", "none")
    assert model_settings()["reasoning_effort"] == "none"


def test_the_agents_own_model_and_fallback_come_before_the_general_ones(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "openai/general")
    monkeypatch.setenv("LLM_FALLBACK_MODEL", "ollama_chat/general")
    assert (model_name(), model_settings()["fallbacks"]) == (
        "openai/general",
        ["ollama_chat/general"],
    )
    monkeypatch.setenv("BOOKING_MODEL", "anthropic/booking")
    monkeypatch.setenv("BOOKING_FALLBACK_MODEL", "ollama_chat/booking")
    assert (model_name(), model_settings()["fallbacks"]) == (
        "anthropic/booking",
        ["ollama_chat/booking"],
    )


def test_the_fallback_model_is_the_agents_own_then_the_general_one_then_none(monkeypatch):
    found = [agent_module.fallback_name()]
    monkeypatch.setenv("LLM_FALLBACK_MODEL", "general/model")
    found.append(agent_module.fallback_name())
    monkeypatch.setenv("BOOKING_FALLBACK_MODEL", "own/model")
    found.append(agent_module.fallback_name())

    assert found == [None, "general/model", "own/model"]


def test_the_calls_and_the_start_read_the_fallback_model_from_one_place(monkeypatch, caplog):
    monkeypatch.setenv("LLM_MODEL", "openai/booking-agent")
    monkeypatch.setenv("BOOKING_FALLBACK_MODEL", "openai/from-the-environment")
    monkeypatch.setattr(agent_module, "fallback_name", lambda: "openai/from-the-one-place")
    monkeypatch.setattr(agent_module.litellm, "get_supported_openai_params", lambda **_: None)
    with caplog.at_level(logging.INFO, logger="BookingAgent"):
        check_route()

    assert model_settings()["fallbacks"] == ["openai/from-the-one-place"]
    assert "the fallback model is openai/from-the-one-place" in caplog.text


def test_tenacity_is_installed_so_that_litellm_retries_at_all():
    import tenacity  # noqa: F401  (LiteLLM swallows its absence and retries nothing)


def test_an_agent_with_no_model_set_refuses_to_start():
    with pytest.raises(RuntimeError, match="BOOKING_MODEL or LLM_MODEL"):
        check_route()


def test_the_agent_logs_its_model_and_its_fallback_once_at_start_and_no_key(monkeypatch, caplog):
    monkeypatch.setenv("LLM_MODEL", "openai/booking-agent")
    monkeypatch.setenv("OPENAI_API_KEY", "the-key-itself")
    monkeypatch.setattr(agent_module.litellm, "get_supported_openai_params", lambda **_: None)

    def said() -> list[str]:
        caplog.clear()
        with caplog.at_level(logging.INFO, logger="BookingAgent"):
            check_route()
        return [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]

    assert said() == ["the model is openai/booking-agent; the fallback model is none"]
    monkeypatch.setenv("LLM_FALLBACK_MODEL", "openai/everyone")
    monkeypatch.setenv("BOOKING_FALLBACK_MODEL", "openai/booking-fallback")
    assert said() == [
        "the model is openai/booking-agent; the fallback model is openai/booking-fallback"
    ]
    assert "the-key-itself" not in caplog.text


def test_an_argument_missing_from_the_route_is_logged(monkeypatch, caplog):
    monkeypatch.setenv("LLM_MODEL", "openai/booking-agent")
    monkeypatch.setenv("LLM_REASONING_EFFORT", "none")
    monkeypatch.setattr(
        agent_module.litellm, "get_supported_openai_params", lambda **_: ["max_tokens"]
    )
    with caplog.at_level(logging.WARNING, logger="BookingAgent"):
        check_route()
    assert "leaves out tools" in caplog.text and "leaves out reasoning_effort" in caplog.text


def test_a_provider_unknown_to_litellm_is_logged_and_the_agent_starts(monkeypatch, caplog):
    monkeypatch.setenv("LLM_MODEL", "nowhere/model")
    monkeypatch.setattr(agent_module.litellm, "get_supported_openai_params", lambda **_: None)
    with caplog.at_level(logging.WARNING, logger="BookingAgent"):
        check_route()
    assert "cannot tell which arguments" in caplog.text


def test_the_cap_of_the_proposing_request_is_read_from_its_setting(monkeypatch):
    assert proposing_cap() == 150
    monkeypatch.setenv("BOOKING_PROPOSING_CAP", "80")
    assert proposing_cap() == 80
    monkeypatch.setenv("BOOKING_PROPOSING_CAP", "eighty")
    with pytest.raises(RuntimeError, match="BOOKING_PROPOSING_CAP must be a whole number"):
        proposing_cap()


def test_the_app_attaches_the_agent_with_the_most_of_a_merge_and_a_proposing_turn_as_its_limit(
    monkeypatch,
):
    monkeypatch.setenv("LLM_MODEL", "openai/booking-agent")
    monkeypatch.setenv("COMPONENT_NAME", "BookingAgent")
    sys.modules.pop("booking_agent.app", None)
    app = importlib.import_module("booking_agent.app")

    assert (SCOPING_CALLS, MERGING_CALLS, PROPOSING_CALLS) == (3, 3, 3)
    # One activation holds at most two turns: a merge turn and a proposing turn.
    assert app.activator._adapter.max_llm_calls == MERGING_CALLS + PROPOSING_CALLS == 6


def test_the_preparation_step_creates_the_table_of_the_plans_written_by_the_app(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "openai/booking-agent")
    monkeypatch.setenv("COMPONENT_NAME", "BookingAgent")
    sys.modules.pop("booking_agent.app", None)
    app = importlib.import_module("booking_agent.app")

    assert app.PLANS == prepare.PLANS


def test_the_app_attaches_the_agent_with_the_one_set_of_declarations(monkeypatch):
    """The events consumed and produced, the state, the plans created beside it and the limit
    of model calls are declared once, in `wiring`, and the app, the tests and the evaluation all
    attach the agent with them."""
    monkeypatch.setenv("LLM_MODEL", "openai/booking-agent")
    monkeypatch.setenv("COMPONENT_NAME", "BookingAgent")
    sys.modules.pop("booking_agent.app", None)
    app = importlib.import_module("booking_agent.app")
    declared = Activator(app.agent, **wiring.declarations(), source="BookingAgent")

    attached = app.activator
    assert attached._consumes == declared._consumes
    assert attached._produced == declared._produced
    assert (attached._state, attached._created) == (declared._state, declared._created)
    assert attached._adapter.max_llm_calls == declared._adapter.max_llm_calls
    assert app.PLANS == wiring.PLANS == declared._created.table
