"""A PydanticAI agent attached directly: its run's output, or what its tools handed over."""

import json
from contextlib import asynccontextmanager

import pytest
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from agentic_eda import connect, eda
from agentic_eda.activator import Activator, NoAnswer
from agentic_eda.activator.adapters import adapter_for
from agentic_eda.memory_broker import InMemoryBroker

REVIEW_POSTED = "shop.ReviewPosted"
REVIEW_TRIAGED = "shop.ReviewTriaged"


@eda.event(REVIEW_POSTED)
class ReviewPosted(eda.EventContract):
    text: str


@eda.event(REVIEW_TRIAGED)
class ReviewTriaged(eda.EventContract):
    urgent: bool


@pytest.fixture
def broker(monkeypatch) -> InMemoryBroker:
    broker = InMemoryBroker()

    @asynccontextmanager
    async def fake_event_broker(client_name, start="now"):
        yield broker

    monkeypatch.setattr(connect, "event_broker", fake_event_broker)
    return broker


def says(text: str) -> FunctionModel:
    return FunctionModel(lambda messages, info: ModelResponse(parts=[TextPart(content=text)]))


async def triage(agent, broker) -> None:
    activator = Activator(
        agent, consumes=eda.consumes(ReviewPosted), produces=eda.produces(ReviewTriaged), source="ReviewTriage"
    )  # fmt: skip
    async with activator.running():
        await broker.publish(REVIEW_POSTED, "Shop", {"text": "It arrived broken."})
        await broker.settled()


def test_a_pydantic_ai_agent_is_matched_by_its_framework():
    assert adapter_for(Agent(says("{}"))).__class__.__name__ == "PydanticAIAdapter"


async def test_the_runs_output_is_the_answer_validated_against_what_the_agent_produces(broker):
    await triage(Agent(says(json.dumps({"urgent": True})), output_type=str), broker)

    (triaged,) = broker.of_type(REVIEW_TRIAGED)
    assert triaged.data == {"urgent": True} and broker.failed == []


async def test_the_request_reaches_the_model_as_its_data_without_the_envelope(broker):
    prompts = []

    def model(messages, info):
        prompts.append(messages[-1].parts[-1].content)
        return ModelResponse(parts=[TextPart(content=json.dumps({"urgent": False}))])

    await triage(Agent(FunctionModel(model), output_type=str), broker)

    assert json.loads(prompts[0]) == {"text": "It arrived broken."}


async def test_a_tool_hands_the_answer_to_the_activation(broker):
    def model(messages, info):
        if len(messages) == 1:
            return ModelResponse(parts=[ToolCallPart(tool_name="mark", args={"urgent": True})])
        return ModelResponse(parts=[TextPart(content="Marked.")])

    agent = Agent(FunctionModel(model), output_type=str)

    @agent.tool_plain
    def mark(urgent: bool) -> str:
        """Mark the review."""
        eda.activation().answer(ReviewTriaged(urgent=urgent))
        return "marked"

    await triage(agent, broker)

    assert broker.of_type(REVIEW_TRIAGED)[0].data == {"urgent": True}


async def test_a_model_that_answers_in_prose_fails_the_activation(broker):
    await triage(Agent(says("It looks urgent to me."), output_type=str), broker)

    ((_, error),) = broker.failed
    assert "not JSON" in str(error) and not isinstance(error, NoAnswer)


async def test_each_call_of_a_tool_hands_its_own_keywords_with_its_facts(broker):
    def model(messages, info):
        calls = sum(1 for message in messages if message.kind == "response")
        if calls < 2:
            subject = ("first", "second")[calls]
            return ModelResponse(parts=[ToolCallPart(tool_name="mark", args={"urgent": calls == 0, "about": subject})])  # fmt: skip
        return ModelResponse(parts=[TextPart(content="Marked twice.")])

    agent = Agent(FunctionModel(model), output_type=str)

    @agent.tool_plain
    def mark(urgent: bool, about: str) -> str:
        """Mark the review, saying what it is about."""
        eda.activation().answer(ReviewTriaged(urgent=urgent), subject=about)
        return "marked"

    await triage(agent, broker)

    triaged = broker.of_type(REVIEW_TRIAGED)
    assert [(event.data["urgent"], event.subject) for event in triaged] == [(True, "first"), (False, "second")]  # fmt: skip
