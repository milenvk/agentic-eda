"""The Front Desk's model: a PydanticAI `FunctionModel` whose function sends each request to
`litellm.acompletion` in the OpenAI shape, the shape taken by LiteLLM for every provider.

The model is configuration (`FRONT_DESK_MODEL`, else `LLM_MODEL`), and so is its fallback
(`FRONT_DESK_FALLBACK_MODEL`, else `LLM_FALLBACK_MODEL`). The settings of the call are the
Front Desk's own, set here: two retries and `drop_params`, since LiteLLM applies neither
unless told; an output limit of its own; and a temperature and a reasoning effort only when
set, since both are the model's more than the agent's. No request for one tool call at a time
is sent: a second call of one response is ruled by each tool's own code. A route's address is
its own environment variable (`OPENAI_API_BASE` and its kin) and never an argument here,
because a fallback named by a string would inherit it.

Every setting is read at the call, so a test sets the environment and needs no new model.
"""

import copy
import logging
import os
from typing import Any

import litellm
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    RetryPromptPart,
    SystemPromptPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

log = logging.getLogger("FrontDesk")

# The most tokens of one answer, reasoning included where a model reasons, as the Booking agent
# allows: a model reasoning by default spends a part of it before a tool call or a reply, and
# the limit costs nothing on an answer short of it.
OUTPUT_TOKENS = 16_000

# The arguments relied on by every call, checked against the route when the Front Desk starts;
# `reasoning_effort` too, where LLM_REASONING_EFFORT is set.
RELIED_ON = ("max_tokens", "tools")


def model_name() -> str | None:
    """The Front Desk's model: `FRONT_DESK_MODEL`, or the general `LLM_MODEL`."""
    return os.environ.get("FRONT_DESK_MODEL") or os.environ.get("LLM_MODEL")


def fallback_name() -> str | None:
    return os.environ.get("FRONT_DESK_FALLBACK_MODEL") or os.environ.get("LLM_FALLBACK_MODEL")


def settings() -> dict[str, Any]:
    """The settings of every model call, the Front Desk's own."""
    chosen: dict[str, Any] = {"num_retries": 2, "drop_params": True, "max_tokens": OUTPUT_TOKENS}
    if fallback := fallback_name():
        chosen["fallbacks"] = [fallback]
    if temperature := os.environ.get("LLM_TEMPERATURE"):
        chosen["temperature"] = float(temperature)  # sent only when set: some models refuse one
    if effort := os.environ.get("LLM_REASONING_EFFORT"):
        # Sent only when set. On `ollama_chat/` LiteLLM turns it into Ollama's `think`, so
        # `none` switches off the reasoning of a local model, billed as output and on by
        # default there.
        chosen["reasoning_effort"] = effort
    return chosen


async def complete(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    """One model request of a turn. A call that raises is tried again twice, then sent to the
    fallback model where one is set; when every model has failed, LiteLLM raises a plain
    `Exception`, which fails the turn."""
    named = model_name()
    response = await litellm.acompletion(
        model=named,
        messages=as_sent(messages, info),
        tools=[as_tool(tool) for tool in info.function_tools] or None,
        **settings(),
    )
    answer = response.choices[0].message
    parts: list = [
        ToolCallPart(
            tool_name=call.function.name, args=call.function.arguments, tool_call_id=call.id
        )
        for call in answer.tool_calls or []
    ]
    # A reply of spaces alone is no reply: with no part, PydanticAI asks the model again.
    if answer.content and answer.content.strip():
        parts.append(TextPart(content=answer.content))
    return ModelResponse(parts=parts, model_name=named)


def as_tool(tool) -> dict:
    """A tool as LiteLLM takes it, with a copy of its schema: LiteLLM changes the schema object
    on the `gemini/` route, and PydanticAI hands the same object to every call."""
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": copy.deepcopy(tool.parameters_json_schema),
        },
    }


def as_sent(messages: list[ModelMessage], info: AgentInfo) -> list[dict]:
    """The turn's messages in the OpenAI shape: the instructions first, then each request's
    parts and each response's text and tool calls, in order."""
    sent = [{"role": "system", "content": info.instructions}] if info.instructions else []
    for message in messages:
        if isinstance(message, ModelRequest):
            sent.extend(_request_parts(message))
        elif isinstance(message, ModelResponse):
            sent.append(_response(message))
    return sent


def _request_parts(request: ModelRequest) -> list[dict]:
    sent = []
    for part in request.parts:
        if isinstance(part, SystemPromptPart):
            sent.append({"role": "system", "content": part.content})
        elif isinstance(part, UserPromptPart):
            sent.append({"role": "user", "content": part.content})
        elif isinstance(part, ToolReturnPart):
            content = part.model_response_str()
            sent.append({"role": "tool", "tool_call_id": part.tool_call_id, "content": content})
        elif isinstance(part, RetryPromptPart) and part.tool_name:
            content = part.model_response()
            sent.append({"role": "tool", "tool_call_id": part.tool_call_id, "content": content})
        elif isinstance(part, RetryPromptPart):
            sent.append({"role": "user", "content": part.model_response()})
    return sent


def _response(response: ModelResponse) -> dict:
    calls = [
        {
            "id": part.tool_call_id,
            "type": "function",
            "function": {"name": part.tool_name, "arguments": part.args_as_json_str()},
        }
        for part in response.parts
        if isinstance(part, ToolCallPart)
    ]
    # PydanticAI joins messages of the Front Desk told one after another into one response:
    # each stays a paragraph of its own.
    text = "\n\n".join(part.content for part in response.parts if isinstance(part, TextPart))
    sent: dict = {"role": "assistant", "content": text or None}
    if calls:
        sent["tool_calls"] = calls
    return sent


def front_desk_model() -> FunctionModel:
    return FunctionModel(complete, model_name="front-desk")


def check_route() -> None:
    """Log the model and its fallback, then check at start that the model's route takes every
    argument relied on by the Front Desk.

    `drop_params` leaves out in silence an argument not taken by a route, so a missing one is
    logged here. The check is a lookup in LiteLLM's tables, not an observation of the provider.
    """
    named = model_name()
    if not named:
        raise RuntimeError("FRONT_DESK_MODEL or LLM_MODEL must name the Front Desk's model")
    log.info("the model is %s; the fallback model is %s", named, fallback_name() or "none")
    provider = named.split("/", 1)[0] if "/" in named else None
    try:
        supported = litellm.get_supported_openai_params(model=named, custom_llm_provider=provider)
    except Exception:  # noqa: BLE001  (a provider unknown to LiteLLM raises on some versions)
        supported = None
    if supported is None:
        log.warning("cannot tell which arguments the route of %s takes; starting anyway", named)
        return
    relied_on = RELIED_ON + (
        ("reasoning_effort",) if os.environ.get("LLM_REASONING_EFFORT") else ()
    )
    for argument in relied_on:
        if argument not in supported:
            log.warning("the route of %s leaves out %s", named, argument)
