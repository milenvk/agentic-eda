"""The app that hosts the Booking agent: ADK's own, with the activator attached to it."""

import os
from contextlib import asynccontextmanager
from pathlib import Path

from agentic_eda import connect, console, eda
from agentic_eda.activator.adapters.adk import AdkAdapter
from google.adk.cli.fast_api import get_fast_api_app
from travel_agency.events.booking import (
    ClarificationRequested,
    ItineraryApproved,
    OptionSelectionRequested,
    ProposalReady,
    ProposalRejected,
    ProposalRejectionRequested,
    TripActionRefused,
    TripChanged,
    TripChangeRequested,
    TripCreated,
    TripRequested,
    TripRequestRejected,
)
from travel_agency.events.planning import PlanProposed, PlanRequested

from .agent import MERGING_CALLS, PROPOSING_CALLS, build_agent, check_route
from .trip import Plan, Trip

PLANS = "plans"  # the table of the plans, states created with the Trip

console.configure_logging()
check_route()  # a route missing an argument relied on is logged here

agent = build_agent()


@asynccontextmanager
async def plans_view(app):
    """The view of the committed plans, open while the app runs. It creates nothing: the
    activator's journal creates the tables at the agent's first start."""
    async with connect.state_view(os.environ["COMPONENT_NAME"], table=PLANS) as view:
        agent.plans = view
        yield


# ADK's own app, as its documentation serves an agent; the activator runs in its lifespan.
app = get_fast_api_app(agents_dir=str(Path(__file__).parent), web=False, lifespan=plans_view)

# Everything event-driven about this component: the events consumed and produced, the agent's
# state with the plans created beside it, and the activator attached to the app hosting it.
# The limit of model calls is the agent's own: the most of a merge turn and a proposing turn,
# added up, the most one activation holds.
activator = eda.attach(
    app,
    agent,
    consumes=eda.consumes(
        TripRequested,
        TripChangeRequested,
        OptionSelectionRequested,
        ProposalRejectionRequested,
        PlanProposed,
    ),
    produces=eda.produces(
        TripCreated,
        TripRequestRejected,
        TripChanged,
        TripActionRefused,
        PlanRequested,
        ProposalReady,
        ClarificationRequested,
        ProposalRejected,
        ItineraryApproved,
        eda.Nothing,  # an answer awaited no more, or one while others are awaited
    ),
    state=eda.state(Trip, key="trip_id", created_by=[TripRequested]),
    created=eda.created(Plan, table=PLANS),
    adapter=AdkAdapter(max_llm_calls=MERGING_CALLS + PROPOSING_CALLS),
)
