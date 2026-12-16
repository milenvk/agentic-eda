"""The CloudEvents context attributes: what an event says about itself, apart from its data.

Shared by the port, whose wire event is these attributes plus data, and by the event
contracts, which carry a copy of them beside their data. Neither module imports the other.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ContextAttributes(BaseModel, extra="allow", frozen=True):
    """What a CloudEvent says about itself: everything but the fact.

    The declared fields are the spec's context attributes. Anything else on the
    wire is an extension attribute, kept by ``extra="allow"`` and read by its own
    name (``event.correlationid`` from chapter 2). Extensions may be strings,
    integers or booleans by the spec; this system's own are strings.
    """

    specversion: Literal["1.0"] = "1.0"
    id: str
    type: str
    source: str
    time: datetime | None = None
    datacontenttype: str | None = None
    dataschema: str | None = None
    subject: str | None = None
    __pydantic_extra__: dict[str, str | int | bool] = Field(init=False)


# The extension attribute holding a producer's signed identity: a credential, so it never
# leaves the boundary. The activator, a receive report and the event dashboard leave it out
# by this name.
IDENTITY_TOKEN = "identitytoken"


def correlation_of(cause: ContextAttributes) -> str:
    """The workflow of an effect of ``cause``: the cause's ``correlationid``, or its ``id``.

    The cause's id starts a workflow where the cause carries no correlation id. One it does
    carry is kept as it is, as text, even empty.
    """
    return str(getattr(cause, "correlationid", cause.id))


def caused_by(cause: ContextAttributes) -> dict[str, str]:
    """The attributes of an effect of ``cause``: its ``correlationid`` and its ``causationid``."""
    return {"correlationid": correlation_of(cause), "causationid": cause.id}
