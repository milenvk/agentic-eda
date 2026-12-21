"""LiteLLM execution of a single vote built by `request_of`."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import litellm
from pydantic import ValidationError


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


async def ask(call_data: dict[str, Any], *, max_validation_attempts: int = 1) -> VoteResult:
    """Hand `call_data` whole to LiteLLM and validate the structured answer and usage."""
    started = time.monotonic()
    total_in = 0
    total_out = 0
    answer_cls = call_data["response_format"]
    last_err: ValidationError | None = None

    for attempt in range(1, max_validation_attempts + 1):
        response = await litellm.acompletion(**call_data)
        usage = getattr(response, "usage", None)
        input_tokens = getattr(usage, "prompt_tokens", None) if usage is not None else None
        output_tokens = getattr(usage, "completion_tokens", None) if usage is not None else None
        if usage is None or input_tokens is None or output_tokens is None:
            raise UnmeasuredVote("model response reported no token usage")
        total_in += int(input_tokens)
        total_out += int(output_tokens)

        raw_content = response.choices[0].message.content
        try:
            validated = answer_cls.model_validate_json(raw_content)
        except ValidationError as err:
            last_err = err
            if attempt == max_validation_attempts:
                raise
            continue

        elapsed = round(time.monotonic() - started, 3)
        answer_dict = (
            validated.to_unit_dict()
            if hasattr(validated, "to_unit_dict")
            else validated.model_dump()
        )
        return VoteResult(
            model=str(call_data["model"]),
            input_tokens=total_in,
            output_tokens=total_out,
            answer=answer_dict,
            seconds=elapsed,
        )

    assert last_err is not None
    raise last_err
