"""Prompts are configuration: versioned files, the version chosen by `PROMPT_VERSION`.

The files are in this package, beside this module, so they are installed with it. Every word
of instruction is in a file, and code passes values only. A line whose variables all render
empty is left out, so each way of listing the rows of a ranking, by day or in the parties' own
order, has a sentence of its own in the file, and a request holds the one that applies; the
blank lines around a paragraph left out become one. A line true only of some requests opens with
a mark naming a boolean of the request, such as `[?whole_search] `: the line is rendered, without
its mark, where the boolean is true, and left out where it is false.

`ask` is the Planner's one call of the model: a prompt's name and a typed answer's class in,
an instance out. The settings of the call are the Planner's own, set here.

A request's wishes are fields, and the text of them read by the Planner's two prompts is
composed by `item_wishes` from the template of the same name. The template holds five
paragraphs, in this order: the heading of the wishes judged on the item, the sentence that
none is, the heading of the wishes judged across the whole, and the two lines of a wish's
words with the label of its strength, a must and a nice to have. The text holds the first,
with the wishes numbered, or else the second; then, when there are any, the third, with those
wishes numbered. A wish of ordinary strength is its words alone, and a must or a nice to have
is written in its line.
"""

import logging
import os
from collections.abc import Sequence
from importlib import resources
from string import Formatter
from typing import TypeVar

import litellm
from pydantic import BaseModel

from travel_agency.events.planning import Wish

Answer = TypeVar("Answer", bound=BaseModel)

log = logging.getLogger("PlannerAgent")

# The most tokens in each step's answer, reasoning included where a model reasons: the
# translation is four short lists; the ranking names up to 30 rows, each with what it gives up.
OUTPUT_TOKENS = {
    "translate_flights": 8_000,
    "rank_flights": 16_000,
    "translate_stays": 8_000,
    "rank_stays": 16_000,
}

# The arguments relied on by every call, checked against the route when the Planner starts;
# `reasoning_effort` too, where LLM_REASONING_EFFORT is set.
RELIED_ON = ("response_format", "max_tokens")

MARK = "[?"  # the opening of a line's mark; the name of a boolean and "] " close it


def text(name: str) -> str:
    """The text of a prompt file, at the version in use (`v1` where none is chosen)."""
    version = os.environ.get("PROMPT_VERSION", "v1")
    return resources.files(__package__).joinpath(f"{name}.{version}.md").read_text(encoding="utf-8")


def render(name: str, **variables: object) -> str:
    """A prompt file with its variables filled, leaving out each line whose variables all render
    empty and each line marked by a boolean that is false. A variable of the file missing from
    `variables` raises, and so does one of `variables` written nowhere in the file, so a file and
    its caller cannot part. A boolean is read by the marks alone: a file may mark no line by it,
    and a mark naming no boolean raises."""
    written = text(name)
    marked = [_marked(name, line) for line in written.splitlines()]
    placed = {field for _, field, _, _ in Formatter().parse(written) if field}
    booleans = {variable for variable, value in variables.items() if isinstance(value, bool)}
    if unread := {mark for mark, _ in marked if mark is not None} - booleans:
        said = ", ".join(sorted(unread))
        raise ValueError(f"{name} marks a line by {said}, which is no boolean of the request")
    if as_words := placed & booleans:
        said = ", ".join(sorted(as_words))
        raise ValueError(f"{name} writes {said} as a word, and it is a boolean")
    if unused := set(variables) - placed - booleans:
        raise ValueError(f"written nowhere in {name}: {', '.join(sorted(unused))}")
    lines = []
    for mark, line in marked:
        if mark is not None and not variables[mark]:
            continue
        fields = [field for _, field, _, _ in Formatter().parse(line) if field]
        if fields and all(str(variables[field]) == "" for field in fields):
            continue
        if not line.strip() and lines and not lines[-1].strip():
            continue  # a paragraph left out leaves one blank line between its neighbours
        lines.append(line.format(**variables))
    return "\n".join(lines) + "\n"


def _marked(name: str, line: str) -> tuple[str | None, str]:
    """A line's mark, or None, and the line without it."""
    if not line.startswith(MARK):
        return None, line
    mark, closed, rest = line.removeprefix(MARK).partition("] ")
    if not closed or not mark.isidentifier():
        raise ValueError(f"{name} opens a line with a mark not closed: {line[:40]}")
    return mark, rest


def item_wishes(wishes: Sequence[Wish]) -> str:
    """A request's wishes as the two prompts read them: those judged on the item, then those
    judged across the whole, each list in the request's order, each wish with the label of its
    strength where it is a must or a nice to have."""
    heading, none_applies, across_heading, must, nice = text("item_wishes").strip().split("\n\n")
    labelled = {"must": must, "important": "{wish}", "nice to have": nice}

    def numbered(listed: Sequence[Wish]) -> str:
        lines = [labelled[wish.strength].format(wish=wish.words) for wish in listed]
        return "\n".join(f"  {number}. {line}" for number, line in enumerate(lines, 1))

    judged: dict[str, list[Wish]] = {"item": [], "whole": []}
    for wish in wishes:
        judged[wish.judged].append(wish)  # a place of judging with no list raises
    applying, across = judged["item"], judged["whole"]
    parts = [heading.format(applying=numbered(applying)) if applying else none_applies]
    if across:
        parts.append(across_heading.format(across=numbered(across)))
    return "\n\n".join(parts)


def model() -> str | None:
    """The Planner's model: `PLANNER_MODEL`, or the general `LLM_MODEL`."""
    return os.environ.get("PLANNER_MODEL") or os.environ.get("LLM_MODEL")


def fallback() -> str | None:
    """The Planner's fallback model: `PLANNER_FALLBACK_MODEL`, or the general
    `LLM_FALLBACK_MODEL`; None where neither is set."""
    return os.environ.get("PLANNER_FALLBACK_MODEL") or os.environ.get("LLM_FALLBACK_MODEL")


async def ask(name: str, answer: type[Answer], **variables: object) -> Answer:
    """One judgement from the model: a prompt in, a typed answer out.

    A call that raises is tried again twice, then sent to the fallback model where one is
    set; when every model has failed, LiteLLM raises a plain `Exception`. A route's address
    is its own environment variable (`OPENAI_API_BASE` and its kin) and never an argument
    here, because a fallback named by a string would inherit it.
    """
    settings: dict = {"num_retries": 2, "drop_params": True, "max_tokens": OUTPUT_TOKENS[name]}
    if second := fallback():
        settings["fallbacks"] = [second]
    if temperature := os.environ.get("LLM_TEMPERATURE"):
        settings["temperature"] = float(temperature)  # sent only when set: some models refuse one
    if effort := os.environ.get("LLM_REASONING_EFFORT"):
        # Sent only when set. On `ollama_chat/` LiteLLM turns it into Ollama's `think`, so
        # `none` switches off the reasoning of a local model, on by default there.
        settings["reasoning_effort"] = effort
    response = await litellm.acompletion(
        model=model(),
        messages=[{"role": "user", "content": render(name, **variables)}],
        response_format=answer,
        **settings,
    )
    return answer.model_validate_json(response.choices[0].message.content)


def check_route() -> None:
    """Log the model and its fallback, then check at start that the model's route takes every
    argument relied on by the Planner.

    `drop_params` leaves out in silence an argument not taken by a route, so a missing one
    is logged here. A route without `response_format` cannot give the Planner a typed answer,
    and the Planner does not start on it. The check is a lookup in LiteLLM's tables, not an
    observation of the provider.
    """
    named = model()
    if not named:
        raise RuntimeError("PLANNER_MODEL or LLM_MODEL must name the Planner's model")
    log.info("the model is %s; the fallback model is %s", named, fallback() or "none")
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
    relied_on = RELIED_ON + (
        ("reasoning_effort",) if os.environ.get("LLM_REASONING_EFFORT") else ()
    )
    for argument in relied_on:
        if argument not in supported:
            log.warning("the route of %s leaves out %s", named, argument)
