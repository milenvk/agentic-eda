"""The app that hosts the Planner agent, with the activator attached to it."""

from fastapi import FastAPI

from agentic_eda import console, eda
from travel_agency.events.planning import PlanProposed, PlanRequested

from .agent import agent
from .prompts import check_route

console.configure_logging()
check_route()  # a model route unable to give a typed answer stops the Planner here

app = FastAPI(title="Planner agent")

# Everything event-driven about this component: the events consumed and produced by the
# agent, and the activator attached to the app hosting it.
eda.attach(
    app,
    agent,
    consumes=eda.consumes(PlanRequested),
    produces=eda.produces(PlanProposed),
)
