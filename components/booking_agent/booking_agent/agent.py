"""The Booking agent: an ADK custom agent, a dispatch in code around the Trip.

Every activation is a request of the customer's or an answer of planning's. The dispatch is
code: the Trip's checks; then the scoping turn on a request, or the change's steps on the
structure and the merge turn on a change, each where one is due; then the plan requests, or the
combination and the proposing turn. One activation holds at most two turns, a merge turn and a
proposing turn. Three `LlmAgent`s hold the model's part, each with operations of the Trip as its
tools: `scope` has `Trip.scope_wishes`, `merge` has `Trip.merge_wishes`, and `propose` has
`Trip.present` and `Trip.request_clarification`. Each operation's tool ends its turn when
accepted; a refusal returns to the model as the tool's result, and the model may call again in
the same turn. The model proposes in one pass: it chooses its options from the request, and the
Trip checks and sums every option presented.

Each turn runs on an ADK branch of its own, so a proposing turn never reads the events of a
turn on the wishes, and each model request holds the text built for its turn and no event's
payload: a `before_model_callback` replaces the activating event's content with that text, and
keeps the turn's earlier calls and their results, so a refusal and its reason reach the model.
A proposing turn's text is built from the turn opened by `combine`, which reads the offers once,
and a refused call changes nothing, so every request of the turn shows the same fares.

How a turn is ended. A response holding no tool call ends it at once. The dispatch stops it at
the third refused call of any tool, without an error. A turn ending with no accepted call falls
back to code's rule, and so does a model call that raises when no fallback model answers: the
scoping turn records the whole text as one wish judged across the trip; the merge turn leaves
the wishes as the change's steps left them, and records the new words, if any, as one such
wish; and the proposing turn ends in code's own proposal or question, saying that the wishes
were not weighed.

Every plan request leaves the Trip under the id given by the activation's `ids_of`, its event
id on publication, and is handed to `answer` by one function, `hand_over`, which orders each
item's planning in a lane of the trip and the item (`order_by`): the one place of Booking
composing that key, rendered by the library alone. A request's `subject` is the trip's id, the
default of every fact of an agent with a state. A plan answers the request named by its
`causationid`, and the activator loads the Trip named by its `subject`; Booking reads nothing
else of a plan's envelope, and never its key.

Nothing here knows about the broker or the store: the events consumed and produced are
declared in `wiring.py` and attached where the agent is hosted, in `app.py`, the Trip under
activation comes from the activator, and the plans are read through the view handed to the
agent.
"""

import asyncio
import logging
import os
from collections.abc import AsyncGenerator, Callable, Sequence
from typing import Any

import litellm
from agentic_eda import eda
from agentic_eda.adk import StateOperations
from google.adk.agents import BaseAgent, LlmAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event
from google.adk.models import LlmRequest, LlmResponse
from google.adk.models.lite_llm import LiteLlm
from google.adk.utils.context_utils import Aclosing
from google.genai import types
from travel_agency.events.booking import (
    ClarificationRequested,
    OptionSelectionRequested,
    ProposalReady,
    ProposalRejected,
    ProposalRejectionRequested,
    TripChangeRequested,
    TripRequested,
)
from travel_agency.events.planning import PlanProposed

from .catalogue import CAP
from .requests import merge_request, propose_request, proposing_cap, scope_request
from .requirements import items_words
from .trip import Asked, Plan, Trip

log = logging.getLogger("BookingAgent")

REFUSED_CALLS = 3  # the refused calls of any tool that end a turn
# The most model calls of a turn: one request, and one more after each refused call but the
# third, which ends the turn.
SCOPING_CALLS = REFUSED_CALLS
MERGING_CALLS = REFUSED_CALLS
PROPOSING_CALLS = REFUSED_CALLS
OUTPUT_TOKENS = 16_000  # the most tokens of an answer, reasoning included where a model reasons

# The arguments relied on by every call, checked against the route when the agent starts;
# `reasoning_effort` too, where LLM_REASONING_EFFORT is set.
RELIED_ON = ("max_tokens", "tools")


# --- the dispatch


class BookingAgent(BaseAgent):
    """Dispatches on the request's class: code for the Trip's rules, a model turn where words
    are read or options chosen."""

    scope: LlmAgent
    merge: LlmAgent
    propose: LlmAgent
    plans: Any = None  # the view of the plans committed, handed over where the agent is hosted
    cap: int = CAP  # the most alternatives shown to a proposing turn

    async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
        activation = eda.activation()
        request, trip = activation.request, activation.state
        match request:
            case TripRequested():
                async for trace in self._on_trip_requested(ctx, request, trip):
                    yield trace
            case TripChangeRequested():
                async for trace in self._on_trip_change_requested(ctx, request, trip):
                    yield trace
            case PlanProposed():
                async for trace in self._on_plan_proposed(ctx, request, trip):
                    yield trace
            case OptionSelectionRequested():
                self._on_option_selection_requested(request, trip)
            case ProposalRejectionRequested():
                async for trace in self._on_proposal_rejection_requested(ctx, request, trip):
                    yield trace
            case _:
                raise TypeError(f"the dispatch answers no {type(request).__name__}")

    # One method for each class of request. A `trace` is an event of ADK's own, reporting a step
    # of a model turn, and is no domain event: the facts answered go to `hand_over`. A selection
    # leads to no model turn, so its method is a plain one.

    async def _on_trip_requested(
        self, ctx: InvocationContext, request: TripRequested, trip: Trip
    ) -> AsyncGenerator[Event, None]:
        """Open the trip, read the parties' words, and ask for a plan of every item."""
        rejected = trip.open(request)
        if rejected is not None:
            hand_over(rejected)
            return
        if trip.scoping_due:
            async for trace in self._scoping_turn(ctx, trip):
                yield trace
        hand_over(trip.created(request), *trip.request_planning(ids=eda.activation().ids_of))

    async def _on_trip_change_requested(
        self, ctx: InvocationContext, request: TripChangeRequested, trip: Trip
    ) -> AsyncGenerator[Event, None]:
        """Change the trip, merge the change into its wishes, and plan again where needed; with
        no plan asked and none awaited, propose from the plans held."""
        refused = trip.change(request)
        if refused is not None:
            hand_over(refused)
            return
        if trip.merge_due:
            async for trace in self._merge_turn(ctx, trip):
                yield trace
        hand_over(trip.changed())
        plans = await self._plans(trip)
        ids = eda.activation().ids_of
        asked = trip.request_planning(plans, reason=request.reason, ids=ids)
        hand_over(*asked)
        if asked or trip.awaiting:
            return
        hand_over(*await self._combine(trip, plans))
        if trip.proposing is not None:
            async for trace in self._proposing_turn(ctx, trip):
                yield trace

    async def _on_plan_proposed(
        self, ctx: InvocationContext, answer: PlanProposed, trip: Trip
    ) -> AsyncGenerator[Event, None]:
        """Record planning's answer for one item, and propose once no other is awaited."""
        activation = eda.activation()
        answering = getattr(answer.attributes_, "causationid", None)
        if answering is None:
            reason = f"the answer {activation.event.id} names no request: it holds no causationid"
            hand_over(eda.Nothing(reason=reason))
            return
        plan = trip.record_answer(answer)
        if plan is None:
            hand_over(eda.Nothing(reason=f"no request {answering} is awaited"))
            return
        activation.create(plan)
        if trip.awaiting:
            hand_over(eda.Nothing(reason="answers of other items are awaited"))
            return
        # The plan created is committed after the activation: the view does not hold it yet.
        hand_over(*await self._combine(trip, [*await self._plans(trip), plan]))
        if trip.proposing is not None:
            async for trace in self._proposing_turn(ctx, trip):
                yield trace

    def _on_option_selection_requested(self, request: OptionSelectionRequested, trip: Trip) -> None:
        """Approve the option selected: code's rules alone, with no model turn."""
        hand_over(*trip.approve(request, ids=eda.activation().ids_of))

    async def _on_proposal_rejection_requested(
        self, ctx: InvocationContext, request: ProposalRejectionRequested, trip: Trip
    ) -> AsyncGenerator[Event, None]:
        """Record the rejection, and propose again from the plans held."""
        outcome = trip.reject(request)
        hand_over(outcome)
        if not isinstance(outcome, ProposalRejected):
            return
        hand_over(*await self._combine(trip, await self._plans(trip)))
        if trip.proposing is not None:
            async for trace in self._proposing_turn(ctx, trip):
                yield trace

    async def _combine(
        self, trip: Trip, plans: Sequence[Plan]
    ) -> list[Asked | ProposalReady | ClarificationRequested]:
        """Combine, off the event loop, since the builds of code's answers are long: the facts
        answered by code alone, or none where a proposing turn is now open."""
        ids = eda.activation().ids_of
        return await asyncio.to_thread(trip.combine, plans, ids=ids, cap=self.cap)

    async def _scoping_turn(
        self, ctx: InvocationContext, trip: Trip
    ) -> AsyncGenerator[Event, None]:
        """The model reads the parties' words into wishes; with no accepted call, code's rule."""
        async for trace in self._turn(self.scope, ctx, lambda: not trip.scoping_due):
            yield trace
        if trip.scoping_due:
            log.info("the scoping turn ended with no accepted call: the whole text is one wish")
            trip.scope_unanswered()

    async def _merge_turn(self, ctx: InvocationContext, trip: Trip) -> AsyncGenerator[Event, None]:
        """The model merges a change into the wishes; with no accepted call, code's rule."""
        async for trace in self._turn(self.merge, ctx, lambda: not trip.merge_due):
            yield trace
        if trip.merge_due:
            log.info("the merge turn ended with no accepted call: code's rule records the words")
            if trip.merging.items:
                log.warning(
                    "the merge turn ended with no accepted call: the wishes in force are left "
                    "unplaced on %s, new or changed",
                    items_words(list(trip.merging.items)),
                )
            trip.merge_unanswered()

    async def _proposing_turn(
        self, ctx: InvocationContext, trip: Trip
    ) -> AsyncGenerator[Event, None]:
        """The model proposes options or asks a question, answered by its accepted call; with
        none, code's own proposal or question."""
        async for trace in self._turn(self.propose, ctx, lambda: trip.proposing is None):
            yield trace
        if trip.proposing is not None:
            log.info("the proposing turn ended with no accepted call: code answers by rule")
            hand_over(trip.propose_unanswered())

    async def _turn(
        self, agent: LlmAgent, ctx: InvocationContext, done: Callable[[], bool]
    ) -> AsyncGenerator[Event, None]:
        """One model turn on a branch of its own, stopped at the third refused call."""
        refused = 0
        turn = ctx.model_copy(update={"branch": agent.name})
        async with Aclosing(agent.run_async(turn)) as traces:
            async for trace in traces:
                yield trace
                refused += sum(1 for r in trace.get_function_responses() if _refused(r.response))
                if refused >= REFUSED_CALLS and not done():
                    log.info("the %s turn was stopped at its third refused call", agent.name)
                    break

    async def _plans(self, trip: Trip) -> list[Plan]:
        """The plans of this trip committed before the activation, each row read tolerantly by
        the library's one reading, as the activator loads the Trip."""
        found = await self.plans.find(trip_id=trip.trip_id)
        return [eda.read_tolerantly(Plan, document) for document in found]


def hand_over(*facts) -> None:
    """Hand facts to the running activation's `answer`, in the order given: each plan request
    asked in a call of its own, in the lane of the trip and its item, and every other fact as it
    is. The dispatch answers through this function alone, the one place of the agent handing a
    plan request over, and of composing its key."""
    activation = eda.activation()
    for fact in facts:
        if isinstance(fact, Asked):
            activation.answer(fact.request, order_by=(activation.state.trip_id, fact.item))
        else:
            activation.answer(fact)


def _refused(response: dict | None) -> bool:
    return isinstance(response, dict) and "error" in response


# --- what the model is sent


def _scoping_request(
    callback_context: CallbackContext, llm_request: LlmRequest
) -> LlmResponse | None:
    """Before every scoping request: the activating event's content becomes the built text."""
    _in_place_of_the_event(llm_request, scope_request(eda.activation().state))
    return None


def _merging_request(
    callback_context: CallbackContext, llm_request: LlmRequest
) -> LlmResponse | None:
    """Before every merge request: the activating event's content becomes the built text."""
    _in_place_of_the_event(llm_request, merge_request(eda.activation().state))
    return None


def _proposing_request(
    callback_context: CallbackContext, llm_request: LlmRequest
) -> LlmResponse | None:
    """Before every proposing request: the activating event's content becomes the built text,
    the same for every request of the turn."""
    _in_place_of_the_event(llm_request, propose_request(eda.activation().state))
    return None


def _in_place_of_the_event(llm_request: LlmRequest, built: str) -> None:
    """Replace, in the request, the content holding the activating event's JSON, as the adapter
    sends it, with the text built for the turn. A new content: the session keeps the event."""
    sent = eda.activation().request.model_dump_json(exclude={"attributes_"})
    for place, content in enumerate(llm_request.contents):
        if content.role == "user" and any(part.text == sent for part in content.parts or []):
            parts = [types.Part(text=built) if p.text == sent else p for p in content.parts]
            llm_request.contents[place] = types.Content(role="user", parts=parts)
            return
    log.warning("the request held no activating event to replace")


def _model_failed(
    callback_context: CallbackContext, llm_request: LlmRequest, error: Exception
) -> LlmResponse:
    """A model call that raised after its retries and its fallback model: the turn ends with no
    call, and the dispatch answers by its rule."""
    log.warning("the model call of %s failed: %r", callback_context.agent_name, error)
    return LlmResponse(content=types.Content(role="model", parts=[types.Part(text="")]))


# --- the model, and the agent built on it


def model_name() -> str | None:
    """The Booking agent's model: `BOOKING_MODEL`, or the general `LLM_MODEL`."""
    return os.environ.get("BOOKING_MODEL") or os.environ.get("LLM_MODEL")


def fallback_name() -> str | None:
    """The Booking agent's fallback model: `BOOKING_FALLBACK_MODEL`, or the general
    `LLM_FALLBACK_MODEL`; None where neither is set."""
    return os.environ.get("BOOKING_FALLBACK_MODEL") or os.environ.get("LLM_FALLBACK_MODEL")


def model_settings() -> dict[str, Any]:
    """The settings of every model call, the Booking agent's own.

    Two retries and `drop_params`, which LiteLLM must be told; the output limit of the turns'
    measurements; the fallback model where one is set (`BOOKING_FALLBACK_MODEL`, or the general
    `LLM_FALLBACK_MODEL`); a temperature and a reasoning effort only when set, since both are
    the model's more than the agent's. No request for one tool call at a time: the Trip's own
    rules refuse a second proposal or question. A route's address is its own environment
    variable and never an argument here, because a fallback named by a string would inherit it.
    """
    settings: dict[str, Any] = {
        "num_retries": 2,
        "drop_params": True,
        "max_tokens": OUTPUT_TOKENS,
    }
    fallback = fallback_name()
    if fallback:
        settings["fallbacks"] = [fallback]
    if temperature := os.environ.get("LLM_TEMPERATURE"):
        settings["temperature"] = float(temperature)
    if effort := os.environ.get("LLM_REASONING_EFFORT"):
        # On `ollama_chat/` LiteLLM turns it into Ollama's `think`, so `none` switches off the
        # reasoning of a local model, on by default there.
        settings["reasoning_effort"] = effort
    return settings


def check_route() -> None:
    """Log the model and its fallback, then check at start that the model's route takes every
    argument relied on by the agent.

    `drop_params` leaves out in silence an argument not taken by a route, so a missing one is
    logged here. The check is a lookup in LiteLLM's tables, not an observation of the provider.
    """
    named = model_name()
    if not named:
        raise RuntimeError("BOOKING_MODEL or LLM_MODEL must name the Booking agent's model")
    fallback = fallback_name()
    log.info("the model is %s; the fallback model is %s", named, fallback or "none")
    provider = named.split("/", 1)[0] if "/" in named else None
    try:
        supported = litellm.get_supported_openai_params(model=named, custom_llm_provider=provider)
    except Exception:  # noqa: BLE001  (a provider unknown to LiteLLM raises on some versions)
        supported = None
    if supported is None:
        log.warning("cannot tell which arguments the route of %s takes; starting anyway", named)
        return
    relied_on = RELIED_ON + (
        ("reasoning_effort",) if os.environ.get("LLM_REASONING_EFFORT") else ()
    )
    for argument in relied_on:
        if argument not in supported:
            log.warning("the route of %s leaves out %s", named, argument)


def build_agent(model=None, *, plans=None) -> BookingAgent:
    """The Booking agent on its model, by default the one named by the settings, with the view
    of its plans where the agent is hosted."""
    if model is None:
        model = LiteLlm(model=model_name(), **model_settings())
    turns = {
        "include_contents": "none",  # the session is the trace, never sent: the Trip is the state
        "disallow_transfer_to_parent": True,
        "disallow_transfer_to_peers": True,
        "on_model_error_callback": _model_failed,
    }
    scope = LlmAgent(
        name="scope",
        model=model,
        tools=[StateOperations(Trip.scope_wishes)],
        before_model_callback=_scoping_request,
        **turns,
    )
    merge = LlmAgent(
        name="merge",
        model=model,
        tools=[StateOperations(Trip.merge_wishes)],
        before_model_callback=_merging_request,
        **turns,
    )
    propose = LlmAgent(
        name="propose",
        model=model,
        tools=[StateOperations(Trip.present, Trip.request_clarification)],
        before_model_callback=_proposing_request,
        **turns,
    )
    return BookingAgent(
        name="booking_agent",
        scope=scope,
        merge=merge,
        propose=propose,
        plans=plans,
        cap=proposing_cap(),
        sub_agents=[scope, merge, propose],
    )
