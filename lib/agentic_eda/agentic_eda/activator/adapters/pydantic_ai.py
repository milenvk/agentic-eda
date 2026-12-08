"""A PydanticAI agent, run once per request.

The request reaches the agent as its user prompt, the event's data as JSON text without
its attributes. The answer is whatever the agent's tools handed to
``eda.activation().answer(...)``, or else the run's output, validated against ``produces``
like any other answer.

An agent that needs more than the request in its prompt (dependencies for its tools, the
history of a conversation, a path with no model call for some events) is attached as a
plain coroutine function that calls ``agent.run`` itself. The activator then treats it as
any function, and the activation is available inside it all the same.
"""


class PydanticAIAdapter:
    code_answers = False  # a model assembles the answer, and may drift into saying nothing

    def check(self, agent, produced: tuple[type, ...]) -> None:
        pass  # the agent's output type is its own business: the answer is checked on receipt

    async def invoke(self, agent, request, thread_id: str):
        return await agent.run(request.model_dump_json(exclude={"attributes_", "event_type"}))

    def extract_answer(self, result, produced: tuple[type, ...]):
        return result.output


adapter = PydanticAIAdapter()
