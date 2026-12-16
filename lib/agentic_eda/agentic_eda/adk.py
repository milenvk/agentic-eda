"""The ADK face of the library: a state's operations as an ADK agent's tools.

An agent that owns business state lets the LLM act on it only through the state's own
operations. ``StateOperations`` binds the operations named at construction to the state
under activation, afresh for every LLM call, and each tool does what any caller of an
operation does: the operation's returned event is handed to the activation's ``answer``,
after whatever was handed over before it, and a refusal is the LLM's observation. The
library sets no limit on the calls of a turn: an LLM may call several tools in one
response, and each runs, accepted or refused by its operation's own rule. Every accepted
call ends the LLM's turn once the calls of that response have run, the call of an
operation returning no event included, and the activation's code goes on. Only a component
that runs ADK imports this module, so the library does not depend on ADK;
``agentic-eda[adk]`` installs it for the library's own tests.
"""

import logging
from collections.abc import Callable
from typing import Any

from google.adk.agents.readonly_context import ReadonlyContext
from google.adk.tools import BaseTool, FunctionTool, ToolContext
from google.adk.tools.base_toolset import BaseToolset
from pydantic import ValidationError, validate_call

from .activator import activation
from .contracts import EventContract
from .state import Refused

log = logging.getLogger("agentic_eda.adk")


class StateOperations(BaseToolset):
    """The named operations of the state under activation, as the LLM's tools."""

    def __init__(self, *operations: Callable[..., Any]) -> None:
        super().__init__()
        self._names = [operation.__name__ for operation in operations]

    async def get_tools(self, readonly_context: ReadonlyContext | None = None) -> list[BaseTool]:
        state = activation().state
        # ADK hands over the LLM's arguments as JSON types; Pydantic makes them the operation's.
        return [OperationTool(validate_call(getattr(state, name))) for name in self._names]


class OperationTool(FunctionTool):
    """One operation as a tool: its event is added to the activation's answer, its refusal is the LLM's observation.

    An accepted call ends the LLM's turn, whether its operation returned an event or none:
    the LLM's words after it would go unread.
    """

    async def run_async(self, *, args: dict[str, Any], tool_context: ToolContext) -> Any:
        try:
            result = await super().run_async(args=args, tool_context=tool_context)
        except (Refused, ValidationError) as error:
            log.info("the LLM's call of %s was refused: %s", self.name, error)
            return {"error": str(error)}
        if result is None:
            # An operation recording state alone: the turn ends with no event, and the
            # activation's code goes on. Without it ADK would call the LLM again.
            tool_context.actions.skip_summarization = True
            log.info("the LLM's call of %s was accepted, with no event", self.name)
            return {"result": "done"}
        if _is_adks_refusal(result):
            return result  # ADK's own answer to a malformed call stays as it is
        if not isinstance(result, EventContract):
            raise TypeError(f"{self.name} returned {type(result).__name__}: an operation returns an event or None")  # fmt: skip
        activation().answer(result)
        tool_context.actions.skip_summarization = True  # the decision is made; no more LLM calls
        log.info("the LLM decided: %s", type(result).__name__)
        return {"result": "done"}


def _is_adks_refusal(result: Any) -> bool:
    """Whether ``result`` is ADK's answer to a call it refused without running the operation.

    ADK's ``FunctionTool`` answers a call with arguments failing its own validation, or with a
    mandatory argument missing, with a dict holding one key, ``error``, and the reason as text.
    """
    return (
        isinstance(result, dict) and result.keys() == {"error"} and isinstance(result["error"], str)
    )
