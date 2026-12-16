"""The Front Desk's model call (design 04, Each agent sets its own call, and The start
check): the model is a PydanticAI `Model` of its own, not the framework's test double; the
arguments of every call, with the two settings of every model call each sent only when set and
a timeout on every call; a copy of each tool schema handed to LiteLLM on every call; the
provider's token usage passed into the run's usage, and a response with none counted as not
measured; the start check, which names the model and its fallback and warns of an argument
relied on and missing from the route; the requests of a failing stand-in, counted on the
scripted model; a provider that never answers, whose call ends at the timeout and its
retries; the id of each call, generated from its place in the history; no empty assistant
message sent; and a part of a class not sent, which raises."""

import asyncio
import copy
import logging
from decimal import Decimal
from types import SimpleNamespace

import pytest
import scripted
from front_desk import model
from pydantic_ai import Agent
from pydantic_ai.messages import (
    ModelRequest,
    ModelResponse,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import Model
from pydantic_ai.models.function import FunctionModel

SETTINGS = (
    "FRONT_DESK_MODEL",
    "LLM_MODEL",
    "FRONT_DESK_FALLBACK_MODEL",
    "LLM_FALLBACK_MODEL",
    "LLM_TEMPERATURE",
    "LLM_REASONING_EFFORT",
    "LLM_TIMEOUT_SECONDS",
)


@pytest.fixture
def unset(monkeypatch):
    """Every model setting unset, and the general model named."""
    for name in SETTINGS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LLM_MODEL", "anthropic/claude-haiku-5-5")
    return monkeypatch


def answered(text: str = "Hello.", calls=(), usage=None, cost=None, model=None) -> SimpleNamespace:
    """A completion as LiteLLM returns one: text, tool calls, or both; with the provider's
    token usage, as (prompt, completion) tokens, LiteLLM's cost, and the name of the model
    answering, where given."""
    tool_calls = [
        SimpleNamespace(id=f"call-{n}", function=SimpleNamespace(name=name, arguments=args))
        for n, (name, args) in enumerate(calls)
    ]
    message = SimpleNamespace(content=text, tool_calls=tool_calls or None)
    tokens = None
    if usage is not None:
        tokens = SimpleNamespace(prompt_tokens=usage[0], completion_tokens=usage[1])
    hidden = {} if cost is None else {"response_cost": cost}
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message)], usage=tokens, _hidden_params=hidden,
        model=model,
    )  # fmt: skip


def recording(monkeypatch, *answers) -> list[dict]:
    """LiteLLM's call stood in for: each call's arguments recorded, the answers given in turn."""
    calls: list[dict] = []
    left = list(answers)

    async def acompletion(**arguments):
        calls.append(arguments)
        return left.pop(0)

    monkeypatch.setattr(model.litellm, "acompletion", acompletion)
    return calls


def a_turn() -> Agent:
    """An agent of one tool on the Front Desk's model, as small as a call allows."""
    agent = Agent(model.front_desk_model(), output_type=str, instructions="Answer.")

    @agent.tool_plain
    def look_up(question: str) -> str:
        """Look a question up."""
        return "found"

    return agent


async def test_a_call_carries_the_front_desks_own_settings_and_nothing_unset(unset):
    calls = recording(unset, answered())

    await a_turn().run("Hi")

    (call,) = calls
    settings = {k: v for k, v in call.items() if k not in ("model", "messages", "tools")}
    assert call["model"] == "anthropic/claude-haiku-5-5"
    assert settings == {
        "num_retries": 2,
        "drop_params": True,
        "max_tokens": 16_000,
        "timeout": 30.0,
    }
    for absent in ("temperature", "reasoning_effort", "fallbacks", "api_base"):
        assert absent not in call
    assert "parallel_tool_calls" not in call


@pytest.mark.parametrize(
    "answering, named", [("a-fallback", "a-fallback"), (None, "anthropic/claude-haiku-5-5")]
)
async def test_a_response_names_the_model_answering_it_or_else_the_model_asked(
    unset, answering, named
):
    recording(unset, answered(model=answering))

    result = await a_turn().run("Hi")

    assert result.new_messages()[-1].model_name == named


def test_the_model_is_a_model_of_the_front_desks_own_and_not_the_frameworks_test_double():
    built = model.front_desk_model()
    assert isinstance(built, Model) and not isinstance(built, FunctionModel)


async def test_the_timeout_of_a_call_is_its_setting_where_set(unset):
    unset.setenv("LLM_TIMEOUT_SECONDS", "7.5")
    calls = recording(unset, answered())

    await a_turn().run("Hi")

    (call,) = calls
    assert call["timeout"] == 7.5


async def test_the_providers_token_usage_and_cost_reach_the_runs_usage(unset):
    """Two requests, a tool call then the reply: the run's usage is the sum of the provider's
    counts, values no estimate of the messages gives."""
    recording(
        unset,
        answered("", [("look_up", '{"question": "fees"}')], usage=(1201, 31), cost=0.0011),
        answered(usage=(1307, 13), cost=0.0013),
    )

    ran = await a_turn().run("Hi")

    used = ran.usage
    assert (used.requests, used.input_tokens, used.output_tokens) == (2, 2508, 44)
    assert used.unmeasured_requests == 0
    assert used.cost == Decimal("0.0011") + Decimal("0.0013")
    responses = [m for m in ran.new_messages() if m.kind == "response"]
    assert [(r.usage.input_tokens, r.usage.output_tokens) for r in responses] == [
        (1201, 31),
        (1307, 13),
    ]


async def test_a_response_with_no_usage_is_counted_as_not_measured_and_never_as_zero(unset):
    recording(unset, answered())

    ran = await a_turn().run("Hi")

    assert ran.usage.unmeasured_requests == 1
    assert ran.usage.cost is None


async def test_a_temperature_and_a_reasoning_effort_are_sent_as_written_when_set(unset):
    unset.setenv("LLM_TEMPERATURE", "0.3")
    unset.setenv("LLM_REASONING_EFFORT", "none")
    calls = recording(unset, answered())

    await a_turn().run("Hi")

    (call,) = calls
    assert call["temperature"] == 0.3
    assert call["reasoning_effort"] == "none"
    assert "parallel_tool_calls" not in call and "api_base" not in call


async def test_the_front_desks_own_model_and_fallback_come_before_the_general_ones(unset):
    unset.setenv("FRONT_DESK_MODEL", "openai/own")
    unset.setenv("LLM_FALLBACK_MODEL", "openai/general-fallback")
    calls = recording(unset, answered(), answered())

    await a_turn().run("Hi")
    unset.setenv("FRONT_DESK_FALLBACK_MODEL", "openai/own-fallback")
    await a_turn().run("Hi")

    assert [call["model"] for call in calls] == ["openai/own", "openai/own"]
    assert [call["fallbacks"] for call in calls] == [
        ["openai/general-fallback"],
        ["openai/own-fallback"],
    ]


async def test_litellm_is_handed_a_copy_of_each_tool_schema_on_every_call(unset):
    """LiteLLM changes the schema object on the `gemini/` route, and PydanticAI reuses it: the
    stand-in changes what it was handed, as that route does, and the next call is unchanged."""
    recording(unset, answered("", [("look_up", '{"question": "fees"}')]), answered())
    recorded = model.litellm.acompletion
    handed = []  # each call's schema, the object itself and a copy as it arrived

    async def changing(**arguments):
        schema = arguments["tools"][0]["function"]["parameters"]
        handed.append((schema, copy.deepcopy(schema)))
        reply = await recorded(**arguments)
        schema.pop("properties")
        return reply

    unset.setattr(model.litellm, "acompletion", changing)

    await a_turn().run("Hi")

    (first_object, first), (second_object, second) = handed
    assert second == first and "question" in second["properties"]
    assert first_object is not second_object


def test_tenacity_is_installed_so_that_litellm_retries_at_all():
    import tenacity  # noqa: F401  (LiteLLM retries nothing without it, and says it did)


def test_the_front_desk_with_no_model_named_refuses_to_start(unset):
    unset.delenv("LLM_MODEL")
    with pytest.raises(RuntimeError, match="FRONT_DESK_MODEL or LLM_MODEL"):
        model.check_route()


def test_the_start_check_logs_the_model_and_its_fallback_and_no_key(unset, caplog):
    unset.setattr(model.litellm, "get_supported_openai_params", lambda **_: None)
    unset.setenv("ANTHROPIC_API_KEY", "the-key-itself")
    with caplog.at_level(logging.INFO, logger="FrontDesk"):
        model.check_route()
        unset.setenv("FRONT_DESK_FALLBACK_MODEL", "openai/own-fallback")
        model.check_route()

    infos = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert infos == [
        "the model is anthropic/claude-haiku-5-5; the fallback model is none",
        "the model is anthropic/claude-haiku-5-5; the fallback model is openai/own-fallback",
    ]
    assert "the-key-itself" not in caplog.text


def test_the_start_check_warns_of_reasoning_effort_only_when_its_variable_is_set(unset, caplog):
    """A route listing `max_tokens` and `tools` and not `reasoning_effort`."""
    listed = ["max_tokens", "tools"]
    unset.setattr(model.litellm, "get_supported_openai_params", lambda **_: listed)

    with caplog.at_level(logging.WARNING, logger="FrontDesk"):
        model.check_route()
    assert "reasoning_effort" not in caplog.text

    unset.setenv("LLM_REASONING_EFFORT", "low")
    with caplog.at_level(logging.WARNING, logger="FrontDesk"):
        model.check_route()
    assert "the route of anthropic/claude-haiku-5-5 leaves out reasoning_effort" in caplog.text


def test_the_start_check_warns_of_an_argument_relied_on_and_missing(unset, caplog):
    unset.setattr(model.litellm, "get_supported_openai_params", lambda **_: ["max_tokens"])
    with caplog.at_level(logging.WARNING, logger="FrontDesk"):
        model.check_route()
    assert "leaves out tools" in caplog.text


def test_a_provider_unknown_to_litellm_is_logged_and_the_front_desk_starts(unset, caplog):
    unset.setattr(model.litellm, "get_supported_openai_params", lambda **_: None)
    with caplog.at_level(logging.WARNING, logger="FrontDesk"):
        model.check_route()
    assert "cannot tell which arguments" in caplog.text


async def test_a_failing_stand_in_on_the_scripted_route_receives_five_requests(scripted_model):
    """No rule answers, so the scripted model refuses each request as a provider down: the
    OpenAI client's two retries come first, then LiteLLM's, five requests in all."""
    with pytest.raises(Exception):  # noqa: B017  (every model failed: LiteLLM raises a plain one)
        await a_turn().run("Hi")

    assert len(scripted.unanswered()) == 5
    assert scripted.requests() == []


async def test_a_call_to_a_provider_that_never_answers_ends_at_its_timeout_and_its_retries(
    unset, silent
):
    """The provider accepts each request and never answers: each attempt ends at the timeout,
    the call is tried again twice, and then it raises, as a failed call does."""
    unset.setenv("ANTHROPIC_API_BASE", silent.base)
    unset.setenv("ANTHROPIC_API_KEY", "silent")
    unset.setenv("LLM_TIMEOUT_SECONDS", "0.5")

    with pytest.raises(Exception) as raised:  # noqa: B017  (LiteLLM raises a plain one)
        await asyncio.wait_for(a_turn().run("Hi"), timeout=60)

    assert not isinstance(raised.value, TimeoutError)  # the call ended, not the test's wait
    assert silent.requests == 3


# --- the ids of calls, the messages sent, and the parts read


def calling(*calls: tuple[str, str, str | None]) -> SimpleNamespace:
    """A completion as LiteLLM returns one, holding the calls given, each by its name, its
    arguments and the provider's id, which may repeat or be missing."""
    tool_calls = [
        SimpleNamespace(id=id, function=SimpleNamespace(name=name, arguments=args))
        for name, args, id in calls
    ]
    message = SimpleNamespace(content=None, tool_calls=tool_calls)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message)], usage=None, _hidden_params={}, model=None
    )


@pytest.mark.parametrize("provider_id", ["call_1", None])
async def test_each_call_takes_an_id_of_its_place_in_the_history_and_never_the_providers(
    unset, provider_id
):
    """Three calls in two responses, all under one id of the provider's or none: each call of
    the run takes an id generated from its place among the calls of the request's history, so
    no two share one, and the request sent back names each by it."""
    calls = recording(
        unset,
        calling(("look_up", '{"question": "a"}', provider_id)),
        calling(
            ("look_up", '{"question": "b"}', provider_id),
            ("look_up", '{"question": "c"}', provider_id),
        ),
        answered("Found."),
    )

    ran = await a_turn().run("Hi")

    made = [p for m in ran.new_messages() if m.kind == "response" for p in m.parts
            if p.part_kind == "tool-call"]  # fmt: skip
    assert [p.tool_call_id for p in made] == ["fd_call_1", "fd_call_2", "fd_call_3"]
    returned = [p.tool_call_id for m in ran.new_messages() if m.kind == "request"
                for p in m.parts if p.part_kind == "tool-return"]  # fmt: skip
    assert returned == ["fd_call_1", "fd_call_2", "fd_call_3"]
    last = calls[-1]["messages"]
    assert [c["id"] for m in last for c in m.get("tool_calls") or []] == returned
    assert [m["tool_call_id"] for m in last if m["role"] == "tool"] == returned


def test_a_calls_id_counts_the_calls_of_the_history_before_it():
    history = [
        ModelRequest(parts=[UserPromptPart(content="Hi")]),
        ModelResponse(parts=[ToolCallPart("look_up", "{}", tool_call_id="fd_2_1"),
                             ToolCallPart("look_up", "{}", tool_call_id="fd_2_2")]),
        ModelRequest(parts=[ToolReturnPart("look_up", "x", tool_call_id="fd_2_1"),
                            ToolReturnPart("look_up", "x", tool_call_id="fd_2_2")]),
    ]  # fmt: skip

    assert [model.call_id(history, n) for n in range(2)] == ["fd_call_3", "fd_call_4"]


async def test_after_a_reply_of_spaces_alone_no_empty_assistant_message_is_sent(unset):
    """A response holding nothing is sent as no message: the framework's own models send none,
    and a route may refuse an assistant message holding no text and no call."""
    calls = recording(unset, answered("   "), answered("Hello."))

    await a_turn().run("Hi")

    assert len(calls) == 2
    assert all(
        m.get("content") is not None or m.get("tool_calls")
        for m in calls[1]["messages"]
        if m["role"] == "assistant"
    )
    assert [m["role"] for m in calls[1]["messages"]] == ["system", "user", "user"]


@pytest.mark.parametrize("where", ["request", "response"])
def test_a_part_of_a_class_not_sent_raises(where):
    """The parts sent are named: a part of any other class raises, so a change of the
    framework's parts is loud and never a part left out of the request."""
    odd = SimpleNamespace(part_kind="odd")
    message = ModelRequest(parts=[odd]) if where == "request" else ModelResponse(parts=[odd])

    with pytest.raises(TypeError, match="SimpleNamespace"):
        model.as_sent([ModelRequest(parts=[UserPromptPart(content="Hi")]), message], None)
