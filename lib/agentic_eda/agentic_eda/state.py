"""The StateStore port: where an agent's business state is kept between activations.

A state is one document per business entity, such as a trip, written by one component. The port is
four calls and nothing else: no update, because ``commit`` is the only write after creation
and it insists on the version and the cause; no delete, because nothing in the business
deletes a trip; no query, because finding states by anything but their id is the job of a
``StateView`` or a read model. The state is opaque here: a dict the activator serialises
and rebuilds, which neither the port nor an adapter reads.

The activator is the port's one caller, on behalf of the agent that declared its state with
``eda.state(...)`` and the states created with it with ``eda.created(...)``; an agent never
meets the store, any more than it meets the broker.
"""

from typing import Protocol

from .broker import PortFailure


class StaleVersion(PortFailure):
    """A commit named a version that is no longer the current one: somebody else wrote first."""


class Refused(Exception):
    """A state's operation refused: its checks failed, and the message says which, for whoever asked."""


class StateStore(Protocol):
    async def create(self, request_event_id: str) -> int:
        """Insert an empty state under the id of its cause, and return the state's id.

        The cause of a state is the event requesting it, or, for a state created with an
        aggregate, an id generated from the activation's event id and the state's place
        among the activation's staged states. The cause's id is unique on the table, so a
        redelivered request finds the state it already created instead of creating a second
        one.
        """
        ...

    async def load(self, id: int) -> tuple[dict, int] | None:
        """The state's document and its version, or None where no such state exists."""
        ...

    async def handled(self, id: int, event_id: str) -> bool:
        """Whether this event already changed this state."""
        ...

    async def commit(self, id: int, state: dict, expected_version: int, event_id: str) -> None:
        """Write the state, bump its version, and record the event as handled, in one transaction.

        Refused with ``StaleVersion`` when the state's version is no longer ``expected_version``,
        or when the event is already recorded as handled for the state: another delivery of
        the event committed first.
        """
        ...
