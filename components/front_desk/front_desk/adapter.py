"""The one glue between the Front Desk's records and PydanticAI, each way (design 06, What a model
turn answers and reads, The adapter).

- `messages`: the view's plain shape (`history.Said`, `Response` and `Results`) into
  PydanticAI's messages, each call with its arguments as stored, byte for byte. The view ends
  in a request, the customer's words or a result, since the run continues from it with no user
  prompt: a view ending in a response raises.
- `steps`: a run's new messages into the steps of a `run` entry. Each response holding calls is
  a step, with its text beside them; each call keeps its name and its arguments as the raw text
  given by the model, and its answer, as returned, where its tool is named in `kept`, and no
  answer otherwise: a tool named nowhere is treated as a read. A call sent back by PydanticAI before
  its tool ran keeps its mark (`SENT_BACK`), read from the framework's typed part, its return
  retried with its typed cause, and none of the framework's text; a cause with no mark raises, as
  does a deprecated retry part answering a call, which holds no typed cause. `records` names, by the
  provider's call id, the records written from a call, and `replaced` the later call replacing a
  call's request, kept as its position in the turn. The final words are the turn's `agent` entry,
  and no step.

Beside `model.py`, which sends a request in the OpenAI shape, this is the only module importing
PydanticAI's message types.
"""

import json

from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    RetryPromptPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)

from .causes import SentBack
from .history import Response, Results, Said, Shown
from .messages import Called, Step

# The mark of a call sent back, by PydanticAI's typed cause of a tool's retry. The framework's
# other causes, a retry asked by a tool and a tool not available at its step, belong to no
# tool of the Front Desk's.
SENT_BACK: dict[str, SentBack] = {
    "validation_error": "schema_refused",
    "unknown_tool": "unknown_tool",
}


def messages(view: list[Shown]) -> list[ModelMessage]:
    """The view as PydanticAI's messages."""
    made: list[ModelMessage] = []
    for each in view:
        if isinstance(each, Said):
            made.append(ModelRequest(parts=[UserPromptPart(content=each.text)]))
        elif isinstance(each, Response):
            parts: list = [TextPart(content=each.text)] if each.text else []
            parts += [
                ToolCallPart(tool_name=call.name, args=call.arguments, tool_call_id=call.id)
                for call in each.calls
            ]
            made.append(ModelResponse(parts=parts))
        elif isinstance(each, Results):
            answers = [
                ToolReturnPart(
                    tool_name=result.name, content=result.content, tool_call_id=result.id
                )
                for result in each.results
            ]
            made.append(ModelRequest(parts=answers))
    if not made or not isinstance(made[-1], ModelRequest):
        raise ValueError("a view ends in a request: the customer's words or a result")
    return made


def steps(
    new: list[ModelMessage],
    kept: frozenset[str],
    records: dict[str, list[int]],
    replaced: dict[str, str],
) -> list[Step]:
    """The steps of a run's new messages, in order."""
    answers: dict[str, object] = {}
    marks: dict[str, SentBack] = {}
    for message in new:
        if isinstance(message, ModelRequest):
            for part in message.parts:
                if isinstance(part, ToolReturnPart) and part.outcome == "retried":
                    marks[part.tool_call_id] = mark_of(part)
                elif isinstance(part, ToolReturnPart):
                    answers[part.tool_call_id] = part.content
                elif isinstance(part, RetryPromptPart) and part.tool_name:
                    raise TypeError(
                        f"a retry part answers call {part.tool_call_id} with no typed cause"
                    )
    responses = [
        message
        for message in new
        if isinstance(message, ModelResponse)
        and any(isinstance(part, ToolCallPart) for part in message.parts)
    ]
    positions = {
        part.tool_call_id: position
        for position, part in enumerate(
            (p for message in responses for p in message.parts if isinstance(p, ToolCallPart)),
            start=1,
        )
    }
    made = []
    for message in responses:
        text = "\n\n".join(p.content for p in message.parts if isinstance(p, TextPart)) or None
        calls = [
            Called(
                name=part.tool_name,
                arguments=part.args if isinstance(part.args, str) else json.dumps(part.args),
                answer=answers.get(part.tool_call_id) if part.tool_name in kept else None,
                records=records.get(part.tool_call_id, []),
                replaced_by=positions.get(replaced.get(part.tool_call_id)),
                sent_back=marks.get(part.tool_call_id),
            )
            for part in message.parts
            if isinstance(part, ToolCallPart)
        ]
        made.append(Step(text=text, calls=calls))
    return made


def mark_of(part: ToolReturnPart) -> SentBack:
    """The mark of a call sent back, from the framework's typed cause of its retry, never from
    its text; a cause with no mark raises."""
    cause = part.retry.cause if part.retry is not None else None
    if cause not in SENT_BACK:
        raise ValueError(f"call {part.tool_call_id} was sent back for a cause of no mark: {cause}")
    return SENT_BACK[cause]
