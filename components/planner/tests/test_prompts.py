"""Unit tests for the Planner's one call of the model: its arguments, its retries, and its
check at start."""

import logging
import threading
from importlib import resources
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from string import Formatter
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from planner import prompts
from planner.ranking import Ranking
from planner.wishes import Translation
from planner.prompts import ask, check_route, fallback

VARIABLES = {
    "vocabulary": "day",
    "currency": "USD",
    "item": "",
    "fares": "",
    "schema": "",
    "wishes": "nonstop only",
}
ANSWER = (
    '{"hard": [{"level": "offer", "journey": null, "field": "stops", "op": "==", '
    '"values": ["0"], "reading": "nonstop"}], '
    '"soft": [], "order": [], "does_not_matter": []}'
)


RANK_VARIABLES = (
    "keep",
    "currency",
    "item",
    "fares",
    "wishes",
    "hard",
    "set_aside",
    "soft",
    "order",
    "dismissed",
    "open",
    "cut",
    "count",
    "listing",
    "lines",
)


def slots(name: str) -> set[str]:
    """The slots of a prompt file, read by Python's own reader of a format string."""
    written = resources.files(prompts).joinpath(f"{name}.v1.md").read_text(encoding="utf-8")
    return {slot for _, slot, _, _ in Formatter().parse(written) if slot}


def test_the_two_translations_hold_these_slots_and_no_other():
    common = {"vocabulary", "currency", "item", "schema", "wishes"}
    assert slots("translate_flights") == common | {"fares"}
    assert slots("translate_stays") == common | {"rate_plans"}
    assert set(VARIABLES) == slots("translate_flights")  # the list rendered by these tests


@pytest.fixture
def calls(monkeypatch):
    """Replace the model with one answering at once, and record every call's arguments."""
    made = []

    async def acompletion(**arguments):
        made.append(arguments)
        message = SimpleNamespace(content=ANSWER)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    monkeypatch.setattr(prompts.litellm, "acompletion", acompletion)
    for setting in (
        "PLANNER_MODEL",
        "LLM_MODEL",
        "PLANNER_FALLBACK_MODEL",
        "LLM_FALLBACK_MODEL",
        "LLM_TEMPERATURE",
        "LLM_REASONING_EFFORT",
    ):
        monkeypatch.delenv(setting, raising=False)
    monkeypatch.setenv("LLM_MODEL", "anthropic/claude-haiku-5-5")
    return made


async def test_a_call_asks_for_a_typed_answer_and_reads_it(calls):
    translation = await ask("translate_flights", Translation, **VARIABLES)

    assert translation.hard[0].values == ["0"]
    (call,) = calls
    assert call["response_format"] is Translation
    assert call["messages"] == [
        {"role": "user", "content": prompts.render("translate_flights", **VARIABLES)}
    ]
    assert "nonstop only" in call["messages"][0]["content"]


async def test_an_answer_not_fitting_its_class_raises_after_one_call(calls, monkeypatch):
    """An importance outside high, normal, and low: the answer is refused as a whole, and the
    model is not asked again (a retry is of a call that raises, not of an answer)."""
    soft = '"soft": [{"text": "nonstop", "importance": "urgent", "predicate": null}]'
    answer = ANSWER.replace('"soft": []', soft)

    async def acompletion(**arguments):
        calls.append(arguments)
        message = SimpleNamespace(content=answer)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    monkeypatch.setattr(prompts.litellm, "acompletion", acompletion)

    with pytest.raises(ValidationError, match="importance"):
        await ask("translate_flights", Translation, **VARIABLES)
    assert len(calls) == 1


async def test_a_call_carries_the_planners_own_settings_and_no_temperature_unless_one_is_set(
    calls, monkeypatch
):
    await ask("translate_flights", Translation, **VARIABLES)
    monkeypatch.setenv("LLM_TEMPERATURE", "0.2")
    await ask("rank_flights", Ranking, **{name: "" for name in RANK_VARIABLES})

    first, second = calls
    assert first["model"] == "anthropic/claude-haiku-5-5"  # LLM_MODEL, with no PLANNER_MODEL set
    assert (first["num_retries"], first["drop_params"]) == (2, True)  # LiteLLM must be told both
    assert first["max_tokens"] == prompts.OUTPUT_TOKENS["translate_flights"] == 8_000
    assert second["max_tokens"] == prompts.OUTPUT_TOKENS["rank_flights"] == 16_000
    assert "temperature" not in first  # Claude's current models refuse one
    assert second["temperature"] == 0.2
    assert "api_base" not in first and "fallbacks" not in first  # an address is the route's setting


async def test_a_call_sends_a_reasoning_effort_only_when_one_is_set(calls, monkeypatch):
    await ask("translate_flights", Translation, **VARIABLES)
    monkeypatch.setenv("LLM_REASONING_EFFORT", "none")  # a local model on Ollama: no reasoning
    await ask("rank_flights", Ranking, **{name: "" for name in RANK_VARIABLES})

    unset, set_ = calls
    assert "reasoning_effort" not in unset  # the model's own default
    assert set_["reasoning_effort"] == "none"
    assert (set_["num_retries"], set_["drop_params"], set_["max_tokens"]) == (2, True, 16_000)


async def test_the_planners_own_model_and_fallback_come_before_the_general_ones(calls, monkeypatch):
    monkeypatch.setenv("PLANNER_MODEL", "ollama_chat/qwen4:35b-a3b")
    monkeypatch.setenv("LLM_FALLBACK_MODEL", "openai/gpt-5-mini")
    await ask("translate_flights", Translation, **VARIABLES)
    monkeypatch.setenv("PLANNER_FALLBACK_MODEL", "ollama_chat/qwen3.5:9b")
    await ask("translate_flights", Translation, **VARIABLES)

    first, second = calls
    assert first["model"] == "ollama_chat/qwen4:35b-a3b"
    assert first["fallbacks"] == ["openai/gpt-5-mini"]
    assert second["fallbacks"] == ["ollama_chat/qwen3.5:9b"]


def test_the_fallback_model_is_the_planners_own_then_the_general_one_then_none(monkeypatch):
    for name in ("PLANNER_FALLBACK_MODEL", "LLM_FALLBACK_MODEL"):
        monkeypatch.delenv(name, raising=False)
    found = [fallback()]
    monkeypatch.setenv("LLM_FALLBACK_MODEL", "general/model")
    found.append(fallback())
    monkeypatch.setenv("PLANNER_FALLBACK_MODEL", "own/model")
    found.append(fallback())

    assert found == [None, "general/model", "own/model"]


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
    for setting in (
        "PLANNER_MODEL",
        "PLANNER_FALLBACK_MODEL",
        "LLM_FALLBACK_MODEL",
        "LLM_TEMPERATURE",
    ):
        monkeypatch.delenv(setting, raising=False)
    monkeypatch.setenv("LLM_MODEL", "openai/planner")
    monkeypatch.setenv("OPENAI_API_BASE", f"http://127.0.0.1:{server.server_port}/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "a-placeholder")
    try:
        with pytest.raises(Exception):
            await ask("translate_flights", Translation, **VARIABLES)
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


def test_the_planner_logs_its_model_and_its_fallback_once_at_start_and_no_key(monkeypatch, caplog):
    monkeypatch.setenv("LLM_MODEL", "some/model")
    monkeypatch.setenv("OPENAI_API_KEY", "the-key-itself")
    for name in ("PLANNER_MODEL", "PLANNER_FALLBACK_MODEL", "LLM_FALLBACK_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(prompts.litellm, "get_supported_openai_params", lambda **_: None)

    def said() -> list[str]:
        caplog.clear()
        with caplog.at_level(logging.INFO, logger="PlannerAgent"):
            check_route()
        return [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]

    assert said() == ["the model is some/model; the fallback model is none"]
    monkeypatch.setenv("LLM_FALLBACK_MODEL", "other/model")
    assert said() == ["the model is some/model; the fallback model is other/model"]
    monkeypatch.setenv("PLANNER_FALLBACK_MODEL", "own/model")
    assert said() == ["the model is some/model; the fallback model is own/model"]
    assert "the-key-itself" not in caplog.text


def test_an_argument_missing_from_the_route_is_logged(monkeypatch, caplog):
    monkeypatch.setenv("LLM_MODEL", "some/model")
    monkeypatch.delenv("PLANNER_MODEL", raising=False)
    monkeypatch.setattr(
        prompts.litellm, "get_supported_openai_params", lambda **_: ["response_format"]
    )

    with caplog.at_level(logging.WARNING):
        check_route()

    assert "max_tokens" in caplog.text


def test_the_start_check_relies_on_a_reasoning_effort_only_when_one_is_set(monkeypatch, caplog):
    monkeypatch.setenv("LLM_MODEL", "some/model")
    monkeypatch.delenv("PLANNER_MODEL", raising=False)
    monkeypatch.delenv("LLM_REASONING_EFFORT", raising=False)
    monkeypatch.setattr(
        prompts.litellm,
        "get_supported_openai_params",
        lambda **_: ["response_format", "max_tokens"],
    )

    with caplog.at_level(logging.WARNING):
        check_route()
    assert "reasoning_effort" not in caplog.text

    monkeypatch.setenv("LLM_REASONING_EFFORT", "none")
    with caplog.at_level(logging.WARNING):
        check_route()
    assert "leaves out reasoning_effort" in caplog.text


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


# The prompts' own words, read from the files


def prompt(name: str) -> str:
    return resources.files(prompts.__name__).joinpath(f"{name}.v1.md").read_text(encoding="utf-8")


def test_the_stays_translation_names_the_nights_only_where_the_length_of_the_stay_is_said_not_to_matter():
    text = prompt("translate_stays")

    assert (
        "nights: the LENGTH of the stay, written ONLY where the parties say that the number of "
        "nights does not matter or matters less"
    ) in text
    assert (
        'A fixed number of nights on free days ("five nights, '
        'any five in the range") is not nights: the nights are a predicate (nights == 5), '
        "and the days are free (day)."
    ) in text
    assert (
        '- "Five nights, any five in the range; as cheap as it gets." -> hard: '
        'nights == 5, reading "five nights". order: total, lower, reading "as cheap as it gets". '
        "does_not_matter: day."
    ) in text
    assert "Five examples:" in text


@pytest.mark.parametrize(
    "name, sentence",
    [
        (
            "rank_flights",
            (
                '- Unless the parties say that the days do not matter ("day" among what they '
                "say "
                "does not matter, below), the days asked for are the better days where nothing in "
                "the "
                "wishes speaks for other days. Where they say so, "
                "a choice on other days is as good as one on the days asked for."
            ),
        ),
        (
            "rank_stays",
            (
                '- Unless the parties say that the dates do not matter ("day" among what they '
                "say "
                "does not matter, below), the dates asked for are the better dates where nothing "
                "in "
                "the wishes speaks for other dates. Where they say so, "
                "a stay on other dates is as good as one on the dates asked for."
            ),
        ),
    ],
)
def test_each_ranking_prefers_the_days_asked_for_only_where_the_parties_have_not_dismissed_them(
    name, sentence
):
    text = prompt(name)

    assert sentence in text
    assert (
        "the days asked for are the better days." not in text
        and "the dates asked for are the better dates." not in text
    )
    assert "\n{listing}\n" in text  # how the lines are listed, in a sentence filled by code


@pytest.mark.parametrize(
    "name, chosen",
    [
        ("rank_flights", "the fare you choose for it"),
        ("rank_stays", "the rate plan you choose for it"),
    ],
)
def test_each_ranking_asks_for_a_choice_by_its_code_never_by_copied_text(name, chosen):
    text = prompt(name)

    assert (
        f"{chosen}, named by its code exactly as listed, such as `R01b` (one code a row at most),"
        in text
    )
    assert "Answer with the codes exactly as listed." in text
    assert (
        "written exactly as listed" not in text
        and "fares exactly as listed" not in text
        and "rate plans exactly as listed" not in text
    )


def test_no_prompt_names_a_constant_of_the_one_trip_measured_first():
    """The first measurements ran on one trip of five items and one budget; a prompt read for
    any item of any trip names neither that budget nor that trip's every choice."""
    for name in ("translate_flights", "rank_flights", "translate_stays", "rank_stays"):
        said = resources.files(prompts).joinpath(f"{name}.v1.md").read_text().lower()
        assert "the trip's budget" not in said and "every such choice" not in said
