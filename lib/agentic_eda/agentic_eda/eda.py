"""Everything an agent's module imports to join the event-driven architecture.

    from agentic_eda import eda

    consumes = eda.consumes(PlanRequested)
    produces = eda.produces(PlanProposed)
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

An event naming its state elsewhere than in a field of the key's name locates it in
``key_for``, by a field or an attribute:

    state=eda.state(Trip, key="trip_id", key_for={PlanProposed: eda.attribute("subject")},
                    created_by=[TripRequested])

Every fact of an activation with a state is published with that state's id as its
``subject``. A class whose order is chosen by its publisher declares ``order_per=eda.stated``,
and the values are handed with the fact; an agent answering for that publisher copies the
``subject`` and the key from each cause:

    eda.activation().answer(request, order_by=(trip_id, item))
    eda.attach(app, agent, ..., echo=eda.echo("subject", "partitionkey"))

A record written elsewhere is read tolerantly, a field unknown to its class ignored, and
each component's suite checks with ``eda.keeping_undeclared`` that no class read by the
component nests a class keeping undeclared fields, fields dropped by that reading.
"""

from .activator import (
    activation,
    attach,
    attribute,
    consumes,
    created,
    field,
    produces,
    publish,
    state,
)
from .contracts import (
    EventContract,
    Nothing,
    classes_reached,
    event,
    keeping_undeclared,
    read_tolerantly,
    stated,
)
from .publishing import echo
from .state import Refused

__all__ = [
    "EventContract",
    "Nothing",
    "Refused",
    "activation",
    "attach",
    "attribute",
    "classes_reached",
    "consumes",
    "created",
    "echo",
    "event",
    "field",
    "keeping_undeclared",
    "produces",
    "publish",
    "read_tolerantly",
    "state",
    "stated",
]
