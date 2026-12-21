"""Pure request builder for the model judge: renders one item into the full LiteLLM call dict."""

from __future__ import annotations

import os
from importlib import resources
from typing import Any

from gate_support.model_judge import rubrics
from gate_support.model_judge.items import Item
from gate_support.model_judge.prices import JudgeRefused

DEFAULT_JUDGE_MODEL = "anthropic/claude-haiku-5-5"


def configured_model(model: str | None = None) -> str:
    """Model route for a pass: explicit override, else `JUDGE_MODEL`, else Claude Haiku 5.5."""
    chosen = (model or os.environ.get("JUDGE_MODEL") or DEFAULT_JUDGE_MODEL).strip()
    return chosen


def prompt_text(name: str, version: str = "v1") -> str:
    """Fixed prompt text of rubric `name` at `version`."""
    target = resources.files("gate_support.model_judge").joinpath("prompts", f"{name}.{version}.md")
    return target.read_text(encoding="utf-8")


def request_of(rubric_name: str, item: Item, *, model: str | None = None) -> dict[str, Any]:
    """Build the whole LiteLLM call dict from `item.given` and `item.lists` alone."""
    if item.rubric != rubric_name:
        raise JudgeRefused(
            f"item {item.item_id!r} names rubric {item.rubric!r}, not {rubric_name!r}"
        )
    rubric = rubrics.get_rubric(rubric_name)
    instructions = prompt_text(rubric.name, rubric.version).strip()
    rendered_item = rubric.render_item(item).strip()
    answer_model = rubric.build_answer_model(item)
    return {
        "model": configured_model(model),
        "messages": [{"role": "user", "content": f"{instructions}\n\n{rendered_item}"}],
        "response_format": answer_model,
        "max_tokens": rubric.max_tokens,
        **rubric.extra_call_args,
    }
