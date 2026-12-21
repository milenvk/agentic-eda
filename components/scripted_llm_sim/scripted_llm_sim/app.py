"""The scripted LLM: a stand-in for a model provider, for the integration gates.

An integration gate runs the real components on a real broker and a real database, and it
must pass on every run, with no key and no network. A live model cannot give that, so the
gates put this simulator in the provider's place. It speaks the OpenAI chat-completions
shape, which every component reaches through LiteLLM with `LLM_MODEL=openai/<name>` and
`OPENAI_API_BASE`, and it answers from rules loaded by the test.

A rule names the component asking (the model name given to it), the tools offered or the typed
answer asked for where the turn is told by them, texts that must appear in the request,
anywhere, in its last message, or in the user's message opening a turn (with no message after
it but the calls named by the rule), and the answer: text, or the tool calls made by a model. The first rule that fits and still has answers left is used. A request no rule
fits is refused and recorded, so a test fails on the request it did not expect, and never
passes on an answer nobody wrote. The record of a request holds its size in bytes and every
message, so a test can read a component's request whole, and its length.
"""

import asyncio
import json
import time
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

app = FastAPI(title="Scripted LLM (simulator)")


class ToolCall(BaseModel):
    name: str
    arguments: dict | str = Field(
        description="The arguments: an object, sent as JSON, or a text sent as it is, as a model "
        "may write arguments that are no JSON object."
    )


class Answer(BaseModel):
    """What the model says: text, tool calls, or both."""

    content: str | None = None
    tool_calls: list[ToolCall] = []


class Rule(BaseModel):
    model: str = Field(description="The name after `openai/` in the asking component's LLM_MODEL.")
    contains: list[str] = Field(
        default=[], description="Texts that must all appear somewhere in the request's messages."
    )
    last_contains: list[str] = Field(
        default=[],
        description="Texts that must all appear in the request's last message, the question of "
        "the moment, apart from the conversation's earlier messages.",
    )
    opening: list[str] = Field(
        default=[],
        description="Texts that must all appear in the request's last message of the user, with "
        "no message after it but calls of the names in `after_opening` and their results: the "
        "first request of a turn, whatever the asking component put after the user's message.",
    )
    after_opening: list[str] = Field(
        default=[], description="The names of the calls allowed after the user's message."
    )
    tools: list[str] | None = Field(
        default=None,
        description="The names of the tools offered by the request, compared as a set. Null "
        "matches any request.",
    )
    answer_schema: str | None = Field(
        default=None,
        description="The name of the typed answer asked for by the request. Null matches any "
        "request.",
    )
    answer: Answer
    times: int | None = Field(
        default=1, description="How many requests the rule answers. Null means any number."
    )
    delay_seconds: float = Field(default=0, description="How long the answer takes: a slow model.")


class Record(BaseModel):
    """One request as the test reads it back: who asked, what they sent, and its size."""

    model: str
    last_message: str
    tools: list[str]
    answer_schema: str | None = None
    size: int = Field(description="The request's body in bytes, as it arrived.")
    messages: list[dict] = Field(description="Every message of the request, as sent.")


rules: list[Rule] = []
answered: list[Record] = []
unanswered: list[Record] = []


@app.put("/rules")
def replace_rules(new: list[Rule]) -> dict:
    """Start a scenario: these rules, and an empty record."""
    rules[:] = new
    answered.clear()
    unanswered.clear()
    return {"rules": len(rules)}


@app.post("/rules")
def add_rules(more: list[Rule]) -> dict:
    """Add rules in the middle of a scenario, ahead of the ones loaded earlier."""
    rules[:0] = more
    return {"rules": len(rules)}


@app.get("/requests")
def requests() -> dict:
    return {"answered": answered, "unanswered": unanswered}


@app.post("/v1/chat/completions")
async def chat_completions(request: Request) -> dict:
    raw = await request.body()
    body = json.loads(raw)
    if body.get("stream"):
        raise HTTPException(400, "the scripted LLM does not stream")
    model, messages = body.get("model", ""), body.get("messages", [])
    record = Record(
        model=model,
        last_message=_text(messages[-1]) if messages else "",
        tools=[tool["function"]["name"] for tool in body.get("tools") or []],
        answer_schema=_answer_schema(body),
        size=len(raw),
        messages=messages,
    )
    said = "\n".join(_text(message) for message in messages)
    last = record.last_message
    rule = next((rule for rule in rules if _fits(rule, record, said, last)), None)
    if rule is None:
        unanswered.append(record)
        raise HTTPException(500, f"no rule answers this request from {model}: {record.last_message[:200]!r}")  # fmt: skip
    if rule.times is not None:
        rule.times -= 1
    answered.append(record)
    await asyncio.sleep(rule.delay_seconds)
    return _completion(model, rule.answer)


def _answer_schema(body: dict) -> str | None:
    """The name of the typed answer asked for by the request, from `json_schema.name` or the
    schema's `title`, or None where the request holds neither."""
    response_format = body.get("response_format")
    if not isinstance(response_format, dict):
        return None
    json_schema = response_format.get("json_schema")
    if not isinstance(json_schema, dict):
        return None
    if name := json_schema.get("name"):
        return str(name)
    schema = json_schema.get("schema")
    if isinstance(schema, dict) and (title := schema.get("title")):
        return str(title)
    return None


def _fits(rule: Rule, record: Record, said: str, last: str) -> bool:
    left = rule.times is None or rule.times > 0
    tools_fit = rule.tools is None or set(record.tools) == set(rule.tools)
    schema_fits = rule.answer_schema is None or (
        record.answer_schema is not None and record.answer_schema == rule.answer_schema
    )
    everywhere = all(text in said for text in rule.contains)
    at_the_end = all(text in last for text in rule.last_contains)
    opening = not rule.opening or _opens(rule, record.messages)
    return (
        left
        and rule.model == record.model
        and tools_fit
        and schema_fits
        and everywhere
        and at_the_end
        and opening
    )


def _opens(rule: Rule, messages: list[dict]) -> bool:
    """Whether the request opens a turn on the user's message holding the rule's texts: after
    that message, only calls of the names allowed, and their results. A message of any other
    role after it fits no opening."""
    users = [n for n, message in enumerate(messages) if message.get("role") == "user"]
    if not users or not all(text in _text(messages[users[-1]]) for text in rule.opening):
        return False
    for message in messages[users[-1] + 1 :]:
        role = message.get("role")
        if role == "assistant":
            names = [call["function"]["name"] for call in message.get("tool_calls") or []]
            if message.get("content") or not names:
                return False
            if any(name not in rule.after_opening for name in names):
                return False
        elif role != "tool":
            return False
    return True


def _text(message: dict) -> str:
    """Everything a message says: its content, and the arguments of the tool calls it makes."""
    content = message.get("content") or ""
    if isinstance(content, list):  # content in parts, as some clients send it
        content = "\n".join(part.get("text", "") for part in content if isinstance(part, dict))
    calls = "\n".join(call["function"]["arguments"] for call in message.get("tool_calls") or [])
    return f"{content}\n{calls}" if calls else content


def as_sent(arguments: dict | str) -> str:
    return arguments if isinstance(arguments, str) else json.dumps(arguments)


def _completion(model: str, answer: Answer) -> dict:
    message: dict = {"role": "assistant", "content": answer.content}
    if answer.tool_calls:
        message["tool_calls"] = [
            {
                "id": f"call_{uuid4().hex[:12]}",
                "type": "function",
                "function": {"name": call.name, "arguments": as_sent(call.arguments)},
            }
            for call in answer.tool_calls
        ]
    return {
        "id": f"chatcmpl-{uuid4().hex[:12]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": message,
                "finish_reason": "tool_calls" if answer.tool_calls else "stop",
            }
        ],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }
