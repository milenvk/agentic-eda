"""The app hosting the Planner agent, with the activator attached to it."""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from agentic_eda import console, eda
from travel_agency.events.planning import PlanProposed, PlanRequested

from .agent import agent
from .prompts import check_route

console.configure_logging()


@asynccontextmanager
async def lifespan(app):
    """Check the model's route before the activator starts: with no model named, or a route
    unable to give a typed answer, the Planner does not start."""
    check_route()
    yield


app = FastAPI(title="Planner agent", lifespan=lifespan)

# Everything event-driven about this component: the events consumed and produced, and the
# attributes copied unread from each request onto its plan, attached to the app hosting it.
activator = eda.attach(
    app,
    agent,
    consumes=eda.consumes(PlanRequested),
    produces=eda.produces(PlanProposed),
    echo=eda.echo("subject", "partitionkey"),
)
