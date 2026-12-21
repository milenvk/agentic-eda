"""LiteLLM execution of a single vote built by `request_of`."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import litellm


class UnmeasuredVote(Exception):
    """A vote response reported no token usage; cost cannot be taken as zero."""


@dataclass(frozen=True)
class VoteResult:
    """Validated answer and token usage of one model vote."""

    model: str
    input_tokens: int
    output_tokens: int
    answer: dict[str, Any]
    seconds: float = 0.0


async def ask(call_data: dict[str, Any]) -> VoteResult:
    """Hand `call_data` whole to LiteLLM and validate the structured answer and usage."""
    started = time.monotonic()
    response = await litellm.acompletion(**call_data)
    elapsed = round(time.monotonic() - started, 3)

    usage = getattr(response, "usage", None)
    input_tokens = getattr(usage, "prompt_tokens", None) if usage is not None else None
    output_tokens = getattr(usage, "completion_tokens", None) if usage is not None else None
    if usage is None or input_tokens is None or output_tokens is None:
        raise UnmeasuredVote("model response reported no token usage")

    raw_content = response.choices[0].message.content
    answer_cls = call_data["response_format"]
    validated = answer_cls.model_validate_json(raw_content)
    return VoteResult(
        model=str(call_data["model"]),
        input_tokens=int(input_tokens),
        output_tokens=int(output_tokens),
        answer=validated.model_dump(),
        seconds=elapsed,
    )
