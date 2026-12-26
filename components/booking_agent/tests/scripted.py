"""The scripted model for the agent's tests: the simulator of the integration gates, served on a
port of this machine, reached through LiteLLM's `openai/` route as any provider is.

A test loads the rules of its model's answers, and reads back every request made by the agent,
with its size and its messages. A request answered by no rule is refused by the simulator, as by a
provider down.
"""

import json
import threading
import time
from collections.abc import Iterator, Sequence
from typing import Self

import uvicorn
from scripted_llm_sim import app as simulator

MODEL = "booking-agent"  # the name after `openai/` in the agent's model
FALLBACK = "booking-fallback"


class Server:
    """The simulator in a thread of its own, for the whole test session."""

    def __init__(self) -> None:
        self._server = uvicorn.Server(
            uvicorn.Config(simulator.app, host="127.0.0.1", port=0, log_level="warning")
        )
        self._thread = threading.Thread(target=self._server.run, daemon=True)

    def __enter__(self) -> Self:
        self._thread.start()
        while not self._server.started:
            time.sleep(0.01)
        return self

    def __exit__(self, *exc_info: object) -> None:
        self._server.should_exit = True
        self._thread.join()

    @property
    def base(self) -> str:
        (socket,) = self._server.servers[0].sockets
        return f"http://127.0.0.1:{socket.getsockname()[1]}/v1"


def script(*rules: dict) -> None:
    """Start a scenario: these rules, and an empty record."""
    simulator.replace_rules([simulator.Rule.model_validate(rule) for rule in rules])


def requests() -> list[dict]:
    """Every request answered, in order, as the simulator recorded it."""
    return [record.model_dump() for record in simulator.answered]


def unanswered() -> list[dict]:
    return [record.model_dump() for record in simulator.unanswered]


def call(name: str, **arguments) -> dict:
    return {"name": name, "arguments": arguments}


def answers(*calls: dict, model: str = MODEL, times: int = 1, **match) -> dict:
    """A rule answering with the tool calls given, in one response."""
    return {"model": model, "answer": {"tool_calls": list(calls)}, "times": times, **match}


def says(text: str, *, model: str = MODEL, times: int = 1, **match) -> dict:
    """A rule answering with text and no call."""
    return {"model": model, "answer": {"content": text}, "times": times, **match}


def scope_wishes(*wishes: dict) -> dict:
    return call("scope_wishes", wishes=list(wishes))


def wish(
    text: str | None,
    applies: dict[int, bool] | None = None,
    *,
    by: Sequence[int] = (1, 2),
    strength: str = "important",
) -> dict:
    """A wish as read, asked by the parties given: by item, whether it applies; or judged across
    the trip."""
    asked = {"wish": text, "asked_by": list(by), "strength": strength}
    if applies is None:
        return {**asked, "scope": "trip", "items": []}
    items = [{"item": n, "applies": yes, "reason": "read"} for n, yes in applies.items()]
    return {**asked, "scope": "items", "items": items}


def merge_wishes(
    added: Sequence[dict] = (), changed: Sequence[dict] = (), withdrawn: Sequence[str] = ()
) -> dict:
    return call("merge_wishes", added=list(added), changed=list(changed), withdrawn=list(withdrawn))


def restated(
    id: str,
    applies: dict[int, bool] | None = None,
    *,
    by: Sequence[int] = (1, 2),
    strength: str = "important",
    words: str | None = None,
) -> dict:
    """A wish in force as the merge states it under its id, as it now stands: null words keep
    its words."""
    return {"id": id, **wish(words, applies, by=by, strength=strength)}


def present(*options: list[str], suggestions: list[str] = ()) -> dict:
    return call(
        "present",
        options=[
            {"fares": fares, "label": f"option {n}", "rationale": "as read", "gives_up": []}
            for n, fares in enumerate(options, 1)
        ],
        suggestions=list(suggestions),
    )


def ask(question: str = "What would you like to change?", suggestions: list[str] = ()) -> dict:
    return call("request_clarification", question=question, suggestions=list(suggestions))


# The tools offered by each turn: the proposing turn is one pass, with no tool but its two ends.
TURNS = {
    ("scope_wishes",): "scope",
    ("merge_wishes",): "merge",
    ("present", "request_clarification"): "propose",
}


def by_turn(records: list[dict]) -> Iterator[str]:
    """The turn of each request, read from the tools offered in it; a request offering other
    tools is named by them."""
    for record in records:
        yield TURNS.get(tuple(sorted(record["tools"])), f"tools {record['tools']}")


def tool_answers(record: dict) -> list[dict]:
    """The tools' answers held by a request, in order, each as the model read it."""
    return [json.loads(m["content"]) for m in record["messages"] if m.get("role") == "tool"]
