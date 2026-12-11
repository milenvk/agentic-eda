"""The Planner agent, in its chapter 1 form.

An agent is a loop that calls an LLM: this one consumes a request for the plan of one item
of a trip, reasons over it once, and publishes the plan. It uses no framework: outside the
model it relies on the EventBroker interface and on the planning contract's classes, which
type the model's answer.
"""

import asyncio
import logging
import os
import time

import litellm
from pydantic import BaseModel, Field, model_validator

from agentic_eda.broker import EventBroker, WireEvent
from travel_agency.event_types import PLAN_PROPOSED
from travel_agency.events.planning import Alternative, Flights, FlightsFare

SOURCE = "PlannerAgent"

# The plan keeps the shape of every later chapter: alternatives for one item of the trip,
# each covering the whole item, with one fare or more. This Planner plans the flights, and
# proposes one alternative of one fare: one ticket covering every journey.
PROMPT = """\
You plan the flights of a trip for a travel agency. Propose one ticket covering every journey
of the request below: one airline's flights in one fare at one price. Answer with a JSON
object of the form
{{"alternatives": [{{"label": "...", "rationale": "...",
"offered": {{"kind": "flights", "journeys": [...]}},
"breaks": [],
"fares": [{{"kind": "flights",
"tickets": [{{"journeys": [...], "fare_conditions": "...", "offer": null}}],
"total": {{"amount": "...", "currency": "USD"}}, "bases": [], "breaks": []}}]}}]}}
holding exactly one alternative: a short "label" for what it optimises, a short
"rationale" for your choices, the flights under "offered", its "journeys" with one entry
per journey in travel order, each
{{"journey": 1, "segments": [{{"carrier": "...", "number": "...", "origin": "...",
"destination": "...", "departs": "...", "arrives": "..."}}]}}
numbered from 1 in the order of the request's journeys, and "fares" holding exactly one
fare: "tickets" holding the one ticket, its "journeys" the number of every journey in
order, such as [1, 2, 3], and "total", your estimate of the ticket's price for all
travellers, as text such as "1840.00". A journey has one segment per flight number.
Airports and cities are IATA codes. Leave both "breaks" and "bases" empty.

{request}
"""


class FlightsAlternative(BaseModel):
    """One alternative of a flights item, of the contract's own parts."""

    label: str
    rationale: str
    offered: Flights
    breaks: list[str]
    fares: list[FlightsFare] = Field(min_length=1, max_length=1)

    @model_validator(mode="after")
    def _an_alternative_of_the_contract(self):
        Alternative.model_validate(self.model_dump())  # its fare buys every journey offered
        return self


# Passed as the call's `response_format`, the answer's class is the schema of the provider's
# structured output: the model answers with JSON of that schema and nothing around it.
class Proposal(BaseModel):
    """The plan proposed: exactly one alternative."""

    alternatives: list[FlightsAlternative] = Field(min_length=1, max_length=1)


log = logging.getLogger(SOURCE)


async def plan(broker: EventBroker, event: WireEvent) -> None:
    """Handle one PlanRequested event: reason, then answer with a plan.

    The reply carries the request event's id, which is how the requester matches
    the answer to its question.
    """
    log.info("planning trip %s ...", event.id)
    started = time.monotonic()
    response = await litellm.acompletion(
        model=os.environ.get("PLANNER_MODEL") or os.environ["LLM_MODEL"],
        messages=[{"role": "user", "content": PROMPT.format(request=event.data)}],
        response_format=Proposal,
        num_retries=2,  # LiteLLM retries a failed call only when told to, and only with tenacity
    )
    proposal = Proposal.model_validate_json(response.choices[0].message.content)
    await _hold_until_planning_time(started)
    reply = await broker.publish(
        PLAN_PROPOSED,
        SOURCE,
        {"request_id": event.id, **proposal.model_dump(mode="json")},
    )
    log.info("proposed plan %s for trip %s", reply.id, event.id)


async def _hold_until_planning_time(started: float) -> None:
    """The chapter's Planner spends 45 seconds on a request. A model that
    answers faster would end the durability demo before the reader can kill
    anything, so the reply is held until the mark. PLANNING_SECONDS in .env
    changes it; 0 removes the hold."""
    planning_seconds = float(os.environ.get("PLANNING_SECONDS", "45"))
    elapsed = time.monotonic() - started
    remaining = planning_seconds - elapsed
    if remaining > 0:
        log.info(
            "reasoning finished in %.1fs; holding the reply to simulate %.0fs latency",
            elapsed,
            planning_seconds,
        )
        await asyncio.sleep(remaining)
