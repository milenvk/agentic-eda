"""An ADK agent, taken as constructed, run through ADK's own Runner.

One Runner per agent object, on an in-memory session service of its own, since ADK's host
app exposes none of its own. The session is the activation's key, so one trip's activations
accumulate in one session as its trace; the typed request travels as the user message, and
an agent's answer is the facts handed to ``eda.activation().answer(...)`` by its code and
by its operations' tools, in the order handed over, or, where none was handed over, the
text of its final response, parsed against ``produces`` by the activator.

The library sets no limit of model calls, since the calls needed by an activation depend on
the agent, unknown here: with none given, ADK's own default stands. An agent with a most of its
own gives it where it is attached, ``attach(..., adapter=AdkAdapter(max_llm_calls=...))``,
and an activation passing it fails, so the event is delivered again with nothing committed.
"""

from google.adk.agents.run_config import RunConfig
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

USER = "activator"


class AdkAdapter:
    # An LLM may be on the path to the answer, so no answer is a failure unless declared.
    code_answers = False

    def __init__(self, max_llm_calls: int | None = None) -> None:
        self.max_llm_calls = max_llm_calls  # None: ADK's own default
        self._runners: dict[int, Runner] = {}

    def check(self, agent, produced: tuple[type, ...]) -> None:
        pass  # an ADK agent declares no answer type the activator could compare

    async def invoke(self, agent, request, thread_id: str):
        runner = self._runner_for(agent)
        sessions = runner.session_service
        if await sessions.get_session(app_name=runner.app_name, user_id=USER, session_id=thread_id) is None:
            await sessions.create_session(app_name=runner.app_name, user_id=USER, session_id=thread_id)
        message = types.Content(
            role="user", parts=[types.Part(text=request.model_dump_json(exclude={"attributes_"}))]
        )
        final_text = None
        async for event in runner.run_async(
            user_id=USER,
            session_id=thread_id,
            new_message=message,
            run_config=self._run_config(),
        ):
            if event.is_final_response() and event.content and event.content.parts:
                final_text = event.content.parts[0].text or final_text
        return final_text

    def extract_answer(self, result, produced: tuple[type, ...]):
        return result

    def _run_config(self) -> RunConfig:
        if self.max_llm_calls is None:
            return RunConfig()
        return RunConfig(max_llm_calls=self.max_llm_calls)

    def _runner_for(self, agent) -> Runner:
        if id(agent) not in self._runners:
            self._runners[id(agent)] = Runner(
                app_name=agent.name, agent=agent, session_service=InMemorySessionService()
            )
        return self._runners[id(agent)]


adapter = AdkAdapter()
