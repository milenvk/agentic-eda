"""A state's operations as an ADK agent's tools, run through ADK's own runner with a scripted LLM."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Annotated

import pytest
from examples import OFFER_MADE, OPTION_NOTED, ItineraryProposed, Offer, OfferMade, OptionNoted
from google.adk.agents import BaseAgent, LlmAgent
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event
from google.adk.models import BaseLlm, LlmRequest, LlmResponse
from google.adk.runners import InMemoryRunner
from google.genai import types
from pydantic import BaseModel, Field

from agentic_eda import connect, eda
from agentic_eda.activator import Activation, Activator, core
from agentic_eda.adk import StateOperations
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.memory_journal import InMemoryJournal
from agentic_eda.state import Refused


class Order(BaseModel):
    """A state of one operation, which accepts once and refuses after."""

    trip_id: str = "trip-1"
    approved: bool = False

    def approve(self, rank: Annotated[int, Field(ge=1, description="the chosen itinerary's number")]) -> ItineraryProposed:
        """Approve one itinerary by its number."""
        if self.approved:
            raise Refused("the order is already approved")
        self.approved = True
        return ItineraryProposed(trip_id=self.trip_id, itineraries=[f"itinerary {rank}"])


class FakeLlm(BaseLlm):
    """A scripted LLM: one answer per call, in order, the last one repeating."""

    script: list[list[types.Part]] = []
    requests: list[LlmRequest] = []
    model: str = "fake"

    async def generate_content_async(self, llm_request: LlmRequest, stream: bool = False) -> AsyncGenerator[LlmResponse, None]:
        self.requests.append(llm_request)
        parts = self.script[min(len(self.requests), len(self.script)) - 1]
        yield LlmResponse(content=types.Content(role="model", parts=parts))


def calls(name: str, **args) -> list[types.Part]:
    return [types.Part(function_call=types.FunctionCall(name=name, args=args))]


def and_(*calls_: list[types.Part]) -> list[types.Part]:
    """Several calls in one response of the LLM."""
    return [part for parts in calls_ for part in parts]


def says(text: str) -> list[types.Part]:
    return [types.Part(text=text)]


async def run(llm: FakeLlm, state: BaseModel, *operations) -> Activation:
    """One activation of an agent whose only tools are the state's operations."""
    tools = [StateOperations(*(operations or (Order.approve,)))]
    agent = LlmAgent(name="agent", model=llm, instruction="Approve.", tools=tools)
    runner = InMemoryRunner(agent=agent, app_name="test")
    await runner.session_service.create_session(app_name="test", user_id="u", session_id="s")
    activation = Activation(event=None, request=None, activator=None, state=state)
    token = core._ACTIVATION.set(activation)  # what the activator does before invoking an agent
    try:
        message = types.Content(role="user", parts=[types.Part(text="go")])
        async for _ in runner.run_async(user_id="u", session_id="s", new_message=message):
            pass
    finally:
        core._ACTIVATION.reset(token)
    return activation


def tool_result(request: LlmRequest) -> dict:
    """What the LLM was told its tool call came to."""
    parts = [part for content in request.contents for part in content.parts if part.function_response]
    return parts[-1].function_response.response


async def test_an_operation_is_the_llms_tool_under_its_own_name_and_docstring():
    llm = FakeLlm(script=[calls("approve", rank=2)], requests=[])
    await run(llm, Order())
    (declaration,) = llm.requests[0].config.tools[0].function_declarations
    assert declaration.name == "approve"
    assert declaration.description == "Approve one itinerary by its number."
    assert declaration.parameters_json_schema["properties"]["rank"]["description"] == "the chosen itinerary's number"


async def test_an_accepted_operation_answers_the_activation_and_ends_the_turn():
    llm = FakeLlm(script=[calls("approve", rank=2)], requests=[])
    activation = await run(llm, Order())
    assert activation.answered == [ItineraryProposed(trip_id="trip-1", itineraries=["itinerary 2"])]
    assert len(llm.requests) == 1  # nothing the LLM could say after the decision is read


async def test_a_refusal_is_the_llms_observation_and_the_activation_stays_unanswered():
    llm = FakeLlm(script=[calls("approve", rank=1), says("I see.")], requests=[])
    activation = await run(llm, Order(approved=True))
    assert activation.answered == []
    assert tool_result(llm.requests[1]) == {"error": "the order is already approved"}


async def test_a_malformed_call_is_refused_the_same_way():
    llm = FakeLlm(script=[calls("approve", rank=0), says("I see.")], requests=[])
    activation = await run(llm, Order())
    assert activation.answered == []
    assert "greater than or equal to 1" in tool_result(llm.requests[1])["error"]


async def test_an_operation_returning_no_event_ends_the_turn_and_answers_nothing():
    llm = FakeLlm(script=[calls("scope", wish="a window seat"), says("Anything else?")], requests=[])
    offer = Offer(trip_id=1)
    activation = await run(llm, offer, Offer.scope)
    assert activation.answered == []
    assert offer.noted == ["wish: a window seat"]
    assert len(llm.requests) == 1  # the turn ended with the call, as after any decision


async def test_two_calls_in_one_response_both_run_and_answer_in_call_order():
    llm = FakeLlm(script=[and_(calls("note", option="A"), calls("note", option="B"))], requests=[])
    offer = Offer(trip_id=1)
    activation = await run(llm, offer, Offer.note)
    assert [fact.option for fact in activation.answered] == ["A", "B"]
    assert offer.noted == ["A", "B"]
    assert len(llm.requests) == 1


async def test_a_second_call_in_one_response_is_refused_by_the_states_own_rule():
    llm = FakeLlm(script=[and_(calls("accept", option="A"), calls("accept", option="B"))], requests=[])
    offer = Offer(trip_id=1)
    activation = await run(llm, offer, Offer.accept)
    assert [fact.option for fact in activation.answered] == ["A"]  # the second added nothing
    assert offer == Offer(trip_id=1, waiting=False, noted=["A"])  # as the first call left it
    assert len(llm.requests) == 1  # the turn ended after the calls of that response had run


# --- through the activator: an activation's code with the LLM's turns between its steps


class Steps(BaseAgent):
    """An activation's code, with the turns of LLMs between its steps.

    A step is ``"code:<option>"``, code noting an option on the offer and answering with
    its event, or ``"turn:<n>"``, a turn of the LLM numbered ``n``.
    """

    turns: list[LlmAgent]
    steps: list[str]

    async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
        activation = eda.activation()
        for step in self.steps:
            kind, _, value = step.partition(":")
            if kind == "code":
                activation.answer(activation.state.note(value))
                continue
            async for event in self.turns[int(value)].run_async(ctx):
                yield event


def steps(*steps: str, scripts: list[FakeLlm]) -> Steps:
    operations = StateOperations(Offer.note, Offer.accept, Offer.scope)
    turns = [LlmAgent(name=f"turn_{n}", model=llm, instruction="Decide.", tools=[operations]) for n, llm in enumerate(scripts)]  # fmt: skip
    return Steps(name="steps", turns=turns, steps=list(steps), sub_agents=turns)


@pytest.fixture
def system(monkeypatch) -> tuple[InMemoryBroker, InMemoryJournal]:
    broker, journal = InMemoryBroker(), InMemoryJournal("Offering", "offers")

    @asynccontextmanager
    async def fake_event_broker(client_name, start="now"):
        yield broker

    @asynccontextmanager
    async def fake_journal(client_name, created_table=None):
        yield journal

    monkeypatch.setattr(connect, "event_broker", fake_event_broker)
    monkeypatch.setattr(connect, "journal", fake_journal)
    return broker, journal


async def activate(system, agent: Steps) -> tuple[list[str], list[int]]:
    """One offer made and handled: the options published, in order, and the offer's version at each publish."""
    broker, journal = system
    versions, publishing = [], broker.publish

    async def publish(event_type, *args, **kwargs):
        if event_type == OPTION_NOTED:
            versions.append((await journal.state_store.load(1))[1])
        return await publishing(event_type, *args, **kwargs)

    broker.publish = publish
    activator = Activator(
        agent,
        consumes=eda.consumes(OfferMade),
        produces=eda.produces(OptionNoted),
        state=eda.state(Offer, key="trip_id", created_by=[OfferMade]),
        source="Offering",
    )
    async with activator.running():
        await broker.publish(OFFER_MADE, "Script", {"customer_id": 7})
        await broker.settled()
    assert broker.failed == []
    return [event.data["option"] for event in broker.of_type(OPTION_NOTED)], versions


async def test_codes_two_events_and_then_a_tools_one_are_published_in_that_order(system):
    llm = FakeLlm(script=[calls("note", option="by the tool")], requests=[])
    published, versions = await activate(system, steps("code:first", "code:second", "turn:0", scripts=[llm]))  # fmt: skip
    assert published == ["first", "second", "by the tool"]
    assert versions == [1, 1, 1]  # one commit, before every publish


async def test_code_a_tool_and_code_again_answer_in_the_order_handed_over_after_one_commit(system):
    llm = FakeLlm(script=[calls("accept", option="by the tool")], requests=[])
    published, versions = await activate(system, steps("code:before", "turn:0", "code:after", scripts=[llm]))  # fmt: skip
    assert published == ["before", "by the tool", "after"]
    assert versions == [1, 1, 1]
    (offer, version) = await system[1].state_store.load(1)
    assert (offer["noted"], offer["waiting"], version) == (["before", "by the tool", "after"], False, 1)


async def test_an_operation_with_no_event_ends_its_turn_and_a_later_turns_tool_answers_last(system):  # fmt: skip
    scoping = FakeLlm(script=[calls("scope", wish="a window seat"), says("Anything else?")], requests=[])  # fmt: skip
    proposing = FakeLlm(script=[calls("accept", option="by the tool")], requests=[])
    published, _ = await activate(system, steps("turn:0", "code:by code", "turn:1", scripts=[scoping, proposing]))  # fmt: skip
    assert len(scoping.requests) == 1  # the scoping turn ended with its call, and the code went on
    assert published == ["by code", "by the tool"]
    offer, _ = await system[1].state_store.load(1)
    assert offer["noted"] == ["wish: a window seat", "by code", "by the tool"]


async def test_two_calls_in_one_response_through_the_activator(system):
    llm = FakeLlm(script=[and_(calls("accept", option="A"), calls("accept", option="B"))], requests=[])  # fmt: skip
    published, _ = await activate(system, steps("turn:0", scripts=[llm]))
    assert published == ["A"]
    offer, _ = await system[1].state_store.load(1)
    assert (offer["noted"], offer["waiting"]) == (["A"], False)
