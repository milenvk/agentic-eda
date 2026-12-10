"""The Planner agent, in its chapter 1 form.

An agent is a loop that calls an LLM: this one consumes a request for the plan of one item
of a trip, reasons over it once, and publishes the plan. It uses no framework, and outside
the model its one dependency is the EventBroker interface.
"""

import asyncio
import json
import logging
import os
import time

import litellm

from agentic_eda.broker import EventBroker, WireEvent
from travel_agency.event_types import PLAN_PROPOSED

SOURCE = "PlannerAgent"

# The plan keeps the shape of every later chapter: alternatives for one item of the trip,
# each covering the whole item. This Planner plans the flights, and proposes one ticket
# covering every journey.
PROMPT = """\
You plan the flights of a trip for a travel agency. Propose one ticket covering every journey
of the request below: one airline's flights in one fare at one price. Answer with a JSON
object of the form
{{"alternatives": [{{"basis": "other", "label": "...", "rationale": "...",
"offered": {{"kind": "flights", "tickets": [{{"journeys": [...], "fare_conditions": "...",
"offer": null}}]}},
"total": {{"amount": "...", "currency": "USD"}}}}]}}
holding exactly one alternative: a short "label" for what it optimises, a short
"rationale" for your choices, "tickets" holding the one ticket, its "journeys" with one entry
per journey in travel order, each
{{"journey": 1, "segments": [{{"carrier": "...", "number": "...", "origin": "...",
"destination": "...", "departs": "...", "arrives": "..."}}]}}
numbered from 1 in the order of the request's journeys, and "total", your estimate of the
ticket's price for all travellers, as text such as "1840.00". A journey has one segment per
flight number. Airports and cities are IATA codes.

{request}
"""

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
        response_format={"type": "json_object"},
        num_retries=2,  # LiteLLM retries a failed call only when told to, and only with tenacity
    )
    proposal = json.loads(response.choices[0].message.content)
    await _hold_until_planning_time(started)
    reply = await broker.publish(
        PLAN_PROPOSED,
        SOURCE,
        {"request_id": event.id, "alternatives": proposal["alternatives"]},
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
