"""Prompts are configuration: versioned files, the version chosen by `PROMPT_VERSION`.

The files are in this package, beside this module, so they are installed with it. `ask` is
the Planner's one call of the model: a prompt's name and a typed answer's class in, an
instance out. The settings of the call are the Planner's own, set here.
"""

import logging
import os
from importlib import resources
from typing import TypeVar

import litellm
from pydantic import BaseModel

Answer = TypeVar("Answer", bound=BaseModel)

log = logging.getLogger("PlannerAgent")

# The most tokens in each step's answer, reasoning included where a model reasons: a
# brief is a few limits, and an order names up to ten offers, each with one sentence.
OUTPUT_TOKENS = {
    "brief_flights": 4_000,
    "brief_stay": 4_000,
    "order": 8_000,
    "order_cut": 8_000,
    "order_journeys": 8_000,
}

# The arguments relied on by every call, checked against the route when the Planner starts.
RELIED_ON = ("response_format", "max_tokens")


def render(name: str, **variables: object) -> str:
    version = os.environ.get("PROMPT_VERSION", "v1")
    prompt = resources.files(__package__).joinpath(f"{name}.{version}.md")
    return prompt.read_text(encoding="utf-8").format(**variables)


def model() -> str | None:
    """The Planner's model: `PLANNER_MODEL`, or the general `LLM_MODEL`."""
    return os.environ.get("PLANNER_MODEL") or os.environ.get("LLM_MODEL")


async def ask(name: str, answer: type[Answer], **variables: object) -> Answer:
    """One judgement from the model: a prompt in, a typed answer out.

    A call that raises is tried again twice, then sent to the fallback model where one is
    set; when every model has failed, LiteLLM raises a plain `Exception`. A route's address
    is its own environment variable (`OPENAI_API_BASE` and its kin) and never an argument
    here, because a fallback named by a string would inherit it.
    """
    settings: dict = {"num_retries": 2, "drop_params": True, "max_tokens": OUTPUT_TOKENS[name]}
    fallback = os.environ.get("PLANNER_FALLBACK_MODEL") or os.environ.get("LLM_FALLBACK_MODEL")
    if fallback:
        settings["fallbacks"] = [fallback]
    if temperature := os.environ.get("LLM_TEMPERATURE"):
        settings["temperature"] = float(temperature)  # sent only when set: some models refuse one
    response = await litellm.acompletion(
        model=model(),
        messages=[{"role": "user", "content": render(name, **variables)}],
        response_format=answer,
        **settings,
    )
    return answer.model_validate_json(response.choices[0].message.content)


def check_route() -> None:
    """Check at start that the model's route takes every argument relied on by the Planner.

    `drop_params` leaves out in silence an argument not taken by a route, so a missing one
    is logged here. A route without `response_format` cannot give the Planner a typed answer,
    and the Planner does not start on it. The check is a lookup in LiteLLM's tables, not an
    observation of the provider.
    """
    named = model()
    if not named:
        raise RuntimeError("PLANNER_MODEL or LLM_MODEL must name the Planner's model")
    provider = named.split("/", 1)[0] if "/" in named else None
    try:
        supported = litellm.get_supported_openai_params(model=named, custom_llm_provider=provider)
    except Exception:  # a provider unknown to LiteLLM raises on some versions
        supported = None
    if supported is None:
        log.warning("cannot tell which arguments the route of %s takes; starting anyway", named)
        return
    if "response_format" not in supported:
        raise RuntimeError(f"the route of {named} takes no response_format, so it cannot plan")
    for argument in RELIED_ON:
        if argument not in supported:
            log.warning("the route of %s leaves out %s", named, argument)
