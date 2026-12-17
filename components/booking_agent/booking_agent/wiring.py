"""Everything event-driven about the Booking agent, declared once: the events consumed and
produced, the agent's state with where each event names it, the plans created beside it, and
the limit of model calls.

A module with no side effects, so the app attaches the agent with these declarations, and the
tests and the evaluation build its activator with the same ones on their in-memory ports.
"""

from agentic_eda import eda
from agentic_eda.activator.adapters.adk import AdkAdapter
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

from .agent import MERGING_CALLS, PROPOSING_CALLS
from .trip import Plan, Trip

PLANS = "plans"  # the table of the plans, states created with the Trip


def declarations() -> dict:
    """The keyword arguments of the agent's activator, with an adapter of its own for each.
    The limit of model calls is the agent's own: the most of a merge turn and a proposing turn,
    added up, the most one activation holds."""
    return {
        "consumes": eda.consumes(
            TripRequested,
            TripChangeRequested,
            OptionSelectionRequested,
            ProposalRejectionRequested,
            PlanProposed,
        ),
        "produces": eda.produces(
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
        # A plan names its trip in its `subject`, as Booking's request stated it.
        "state": eda.state(
            Trip,
            key="trip_id",
            key_for={PlanProposed: eda.attribute("subject")},
            created_by=[TripRequested],
        ),
        "created": eda.created(Plan, table=PLANS),
        "adapter": AdkAdapter(max_llm_calls=MERGING_CALLS + PROPOSING_CALLS),
    }
