"""Everything an agent's module imports to join the event-driven architecture.

    from agentic_eda import eda

    consumes = eda.consumes(ItineraryRequested)
    produces = eda.produces(ItineraryProposed)
    eda.attach(app, agent, consumes=consumes, produces=produces)

An agent that owns business state declares it beside its events, and reads it from the
running activation:

    eda.attach(
        app, agent, consumes=..., produces=...,
        state=eda.state(Trip, key="trip_id", created_by=[TripRequested]),
    )

    trip = eda.activation().state

The states an activation creates with its state, each in a table of their own, are
declared beside it and staged on the running activation:

    eda.attach(
        app, agent, consumes=..., produces=...,
        state=eda.state(Trip, key="trip_id", created_by=[TripRequested]),
        created=eda.created(Plan, table="plans"),
    )

    eda.activation().create(Plan(...))
"""

from .activator import activation, attach, consumes, created, produces, publish, state
from .contracts import EventContract, Nothing, event
from .state import Refused

__all__ = [
    "EventContract",
    "Nothing",
    "Refused",
    "activation",
    "attach",
    "consumes",
    "created",
    "event",
    "produces",
    "publish",
    "state",
]
