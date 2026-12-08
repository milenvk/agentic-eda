"""The Journal: one transaction over an activation's writes to its database.

An agent's state is one row, and committing it is one statement. An agent that also creates
states beside it, such as the messages of a customer, must write all of them or none: a
state advanced without its created states, or a created state without the state, would
be a fact half recorded. The Journal is where the stores of one component meet. Each store
writes through it, and whatever is written inside ``transaction()`` is committed together
or not at all.

The Journal also records the handled-event notes of every store on it, each under a label
naming the table of the note's state, composed in one place, ``handled_label``: two stores
composing it separately could disagree, and a mismatch would read as "not handled", with
no error. A created state's note is under its own table's label, so a message with the
same id as another customer never makes the event read as handled for that customer.

This module is the port alone and names no database. The PostgreSQL adapter is in
``postgres_journal`` and the in-memory adapter, for tests, in ``memory_journal``.
"""

from typing import Protocol

from .state import StateStore


def handled_label(client_name: str, table: str) -> str:
    """The label of the handled-event notes of one table's states: ``"<client_name>:<table>"``."""
    return f"{client_name}:{table}"


class Journal(Protocol):
    client_name: str
    state_store: StateStore | None  # the component's state store, writing through this journal
    created_store: StateStore | None  # the store of the states created with it, if any

    def transaction(self):
        """An async context manager: every store call made inside it is one transaction."""
        ...

    async def handled(self, table: str, scope_id: int, event_id: str) -> bool:
        """Whether this event was already recorded against this state of this table."""
        ...

    async def record_handled(self, table: str, scope_id: int, event_id: str) -> bool:
        """Record the event against the state of this table, and answer whether the note is new.

        A note already there is left as it is, and the answer is False: a store refuses the
        commit recording it, because another delivery of the event committed first.
        """
        ...
