"""The app that hosts the Planner agent, with the activator attached to it."""

from fastapi import FastAPI

from agentic_eda import console, eda

from .agent import agent
from .prompts import check_route
from .wiring import declarations

console.configure_logging()
check_route()  # a model route unable to give a typed answer stops the Planner here

app = FastAPI(title="Planner agent")

# Everything event-driven about this component, declared in `wiring.py`, and the activator
# attached to the app hosting it.
eda.attach(app, agent, **declarations())
