"""Everything event-driven about the Planner, declared once: the events consumed and produced,
and the attributes copied from each request to its plan.

Every plan answers one request, so the request's `subject` and key are echoed on its plan at
the component, unread: the Planner knows no requester and reads no key, the plan is ordered with
its request, and the echo's checks run before any model is asked, so a request published with
no key is a poison pill at the start. A module with no side effects, so the app attaches the
agent with these declarations, and the tests build its activator with the same ones.
"""

from agentic_eda import eda
from travel_agency.events.planning import PlanProposed, PlanRequested


def declarations() -> dict:
    """The keyword arguments of the agent's activator."""
    return {
        "consumes": eda.consumes(PlanRequested),
        "produces": eda.produces(PlanProposed),
        "echo": eda.echo("subject", "partitionkey"),
    }
