"""The Front Desk's model: a PydanticAI `Model` of its own (`FrontDeskModel`), sending each
request to `litellm.acompletion` in the OpenAI shape, the shape taken by LiteLLM for every
provider, and passing the provider's token usage, with LiteLLM's cost, into PydanticAI's usage,
so a run's `usage` sums what the provider counted. PydanticAI's `FunctionModel` is documented
for tests, and estimates a usage of its own.

The model is configuration (`FRONT_DESK_MODEL`, else `LLM_MODEL`), and so is its fallback
(`FRONT_DESK_FALLBACK_MODEL`, else `LLM_FALLBACK_MODEL`). The settings of the call are the
Front Desk's own, set here: two retries and `drop_params`, since LiteLLM applies neither
unless told; an output limit of its own; a timeout on every call (`LLM_TIMEOUT_SECONDS`, 30
seconds where unset), since LiteLLM retries and falls back only on a call that fails, so a call
that hangs past it fails, is retried and goes to the fallback; and a temperature and a reasoning
effort only when set, since both are the model's more than the agent's. No request for one tool
call at a time is sent: a second call of one response is ruled by each tool's own code. A
route's address is its own environment variable (`OPENAI_API_BASE` and its kin) and never an
argument here, because a fallback named by a string would inherit it.

Every setting is read at the call, so a test sets the environment and needs no new model.
"""

import copy
import logging
import os
from decimal import Decimal
from typing import Any

import litellm
from pydantic_ai.messages import (
    InstructionPart,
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
from pydantic_ai.models import Model, ModelRequestParameters, check_allow_model_requests
from pydantic_ai.settings import ModelSettings
from pydantic_ai.usage import RequestUsage

log = logging.getLogger("FrontDesk")

# The most tokens of one answer, reasoning included where a model reasons, as the Booking agent
# allows: a model reasoning by default spends a part of it before a tool call or a reply, and
# the limit costs nothing on an answer short of it.
OUTPUT_TOKENS = 16_000

# The seconds one model call may take, where LLM_TIMEOUT_SECONDS is unset: a Front Desk request
# takes a few seconds on the model measured, and a slow local model may need more.
TIMEOUT_SECONDS = 30.0

# The errors of a request refused by the route for the request itself, by LiteLLM's typed class:
# a bad request, a context window exceeded and a content policy among its kinds. The same request
# is refused on every attempt, so a turn so refused ends as failed and is not delivered again.
# With a fallback model set, LiteLLM raises a plain `Exception` once every model has failed, with
# no class to read, and the turn raises as on an outage.
REFUSED_AS_A_REQUEST = (litellm.BadRequestError,)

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
    chosen["timeout"] = float(os.environ.get("LLM_TIMEOUT_SECONDS") or TIMEOUT_SECONDS)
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


class FrontDeskModel(Model):
    """The Front Desk's model: each request of a run sent to `litellm.acompletion`, its answer
    made PydanticAI's response with the provider's usage and the name of the model answering."""

    # PydanticAI adds to a request a system message of its own words, explaining its notes on
    # text resembling its frames, where a history holds one. That is model-facing text: it is
    # left out, so the requests are unchanged by the move from `FunctionModel`.
    _announces_lookalike_notes = False

    @property
    def model_name(self) -> str:
        return model_name() or "front-desk"

    @property
    def system(self) -> str:
        return "litellm"

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        """One model request of a turn. A call that raises, or passes its timeout, is tried
        again twice, then sent to the fallback model where one is set; when every model has
        failed, LiteLLM raises a plain `Exception`, which fails the turn. With no fallback set, a
        request refused for the request itself raises LiteLLM's typed error
        (`REFUSED_AS_A_REQUEST`), which ends the turn as failed."""
        check_allow_model_requests()
        model_settings, model_request_parameters = self.prepare_request(
            model_settings, model_request_parameters
        )
        parts = self._get_instruction_parts(messages, model_request_parameters)
        named = model_name()
        response = await litellm.acompletion(
            model=named,
            messages=as_sent(messages, InstructionPart.join(parts) if parts else None),
            tools=[as_tool(tool) for tool in model_request_parameters.declared_function_tools]
            or None,
            **settings(),
        )
        answer = response.choices[0].message
        # Each call's id is the Front Desk's own, by its place in the history: a provider's id
        # may repeat or be missing, and every join of a call reads its id.
        made: list = [
            ToolCallPart(
                tool_name=call.function.name,
                args=call.function.arguments,
                tool_call_id=call_id(messages, n),
            )
            for n, call in enumerate(answer.tool_calls or [])
        ]
        # A reply of spaces alone is no reply: with no part, PydanticAI asks the model again.
        if answer.content and answer.content.strip():
            made.append(TextPart(content=answer.content))
        # The model answering: the fallback where it answered, as LiteLLM's answer names it.
        answering = getattr(response, "model", None) or named
        return ModelResponse(parts=made, model_name=answering, usage=usage_of(response))


def call_id(messages: list[ModelMessage], n: int) -> str:
    """The id of call `n`, from 0, of the response to a request holding `messages`: its place,
    from 1, among every call of the history and of the response, so no two calls of a run share
    one, and the view's ids (`history.call_id`) are of another form."""
    before = sum(
        isinstance(part, ToolCallPart)
        for message in messages
        if isinstance(message, ModelResponse)
        for part in message.parts
    )
    return f"fd_call_{before + n + 1}"


def usage_of(response) -> RequestUsage:
    """The provider's token usage of one answer, with LiteLLM's cost where it reports one. An
    answer with no usage is counted as a request not measured, never as one of no tokens."""
    tokens = getattr(response, "usage", None)
    if tokens is None:
        return RequestUsage(unmeasured_requests=1)
    cost = (getattr(response, "_hidden_params", None) or {}).get("response_cost")
    cached = getattr(getattr(tokens, "prompt_tokens_details", None), "cached_tokens", None)
    return RequestUsage(
        input_tokens=tokens.prompt_tokens or 0,
        output_tokens=tokens.completion_tokens or 0,
        cache_read_tokens=cached or 0,
        cost=None if cost is None else Decimal(str(cost)),
    )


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


def as_sent(messages: list[ModelMessage], instructions: str | None) -> list[dict]:
    """The turn's messages in the OpenAI shape: the instructions first, then each request's
    parts and each response's text and tool calls, in order. A response holding neither, a
    reply of spaces alone, is sent as no message, as the framework's own models send it: a route
    may refuse an assistant message with no text and no call."""
    sent = [{"role": "system", "content": instructions}] if instructions else []
    for message in messages:
        if isinstance(message, ModelRequest):
            sent.extend(_request_parts(message))
        elif isinstance(message, ModelResponse):
            said = _response(message)
            if said["content"] is not None or "tool_calls" in said:
                sent.append(said)
        else:
            raise TypeError(f"no message is sent for a {type(message).__name__}")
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
        else:
            raise TypeError(f"no message is sent for a request part {type(part).__name__}")
    return sent


def _response(response: ModelResponse) -> dict:
    for part in response.parts:
        if not isinstance(part, (ToolCallPart, TextPart)):
            raise TypeError(f"no message is sent for a response part {type(part).__name__}")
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


def front_desk_model() -> FrontDeskModel:
    return FrontDeskModel()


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
