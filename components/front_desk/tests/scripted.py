"""The scripted model for the Front Desk's tests: the simulator of the integration gates, served on
a port of this machine, reached through LiteLLM's `openai/` route as any provider is.

A test loads the rules of its model's answers, and reads back every request made by the
Front Desk, with its size and its messages. A request answered by no rule is refused by the
simulator, as by a provider down.
"""

import json
import threading
import time
from typing import Self

import uvicorn
from scripted_llm_sim import app as simulator

MODEL = "front-desk"  # the name after `openai/` in the Front Desk's model
FALLBACK = "front-desk-fallback"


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


def tool_answers(record: dict) -> list[dict]:
    """The answers of the turn's own tool calls held by a request, in order, each as the model
    read it: those after the turn's own message, the last of the customer's. The results before
    it show code's texts of earlier messages (`agent.shown`)."""
    messages = record["messages"]
    own = max(n for n, m in enumerate(messages) if m.get("role") == "user")
    return [json.loads(m["content"]) for m in messages[own + 1 :] if m.get("role") == "tool"]
