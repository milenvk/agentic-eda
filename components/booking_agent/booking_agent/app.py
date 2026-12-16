"""The app that hosts the Booking agent: ADK's own, with the activator attached to it."""

import os
from contextlib import asynccontextmanager
from pathlib import Path

from agentic_eda import connect, console, eda
from google.adk.cli.fast_api import get_fast_api_app

from .agent import build_agent, check_route
from .wiring import PLANS, declarations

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

# The activator attached to the app hosting the agent, with everything event-driven about this
# component as `wiring` declares it.
activator = eda.attach(app, agent, **declarations())
