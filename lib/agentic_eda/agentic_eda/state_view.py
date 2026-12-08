"""The StateView port: read-only queries over the states a component has committed.

A state has one writer, and the writer's store offers no query. A component that only
reads another's states, such as a service answering "which trips has this customer?", reads
them through this port: it can never write, and it sees committed states only. A row created
for a request and not yet committed (version 0) is hidden from every reader.

The view knows no business. It filters on the version and on the values a caller asks for,
and nothing else: a rule about which committed states count belongs to the reading component.

This module is the port alone, with the checks every adapter makes before a query. The
PostgreSQL adapter is in ``postgres_state_view`` and the in-memory one in ``memory_state_view``.
"""

from typing import Protocol


class StateView(Protocol):
    async def get(self, id: int) -> dict | None:
        """The committed state with this id, or None."""
        ...

    async def find(self, *, last: int | None = None, **values) -> list[dict]:
        """The committed states whose documents hold these values, in the order they were created.

        Each value is a JSON scalar, a ``str``, an ``int``, a ``float``, or a ``bool``, held
        under its key at the top of the document, with the same JSON type: ``True`` is not
        ``1``, and ``1`` is ``1.0``. Any other value is refused with a ``TypeError``.

        With ``last``, only the newest ``last`` of them, still in the order they were created,
        so a reader asks for the end of a long list without a range.
        """
        ...


def require_a_count(last: int | None) -> None:
    if last is not None and (not isinstance(last, int) or last < 1):
        raise ValueError(f"last is a count of one or more states, not {last!r}")


def require_json_scalars(values: dict) -> None:
    """Refuse, before any query, a value with no single meaning in a JSON document."""
    for key, value in values.items():
        if not isinstance(value, (str, int, float, bool)):
            raise TypeError(f"find takes a string, a number, or a boolean for {key}, not {value!r}")


def holds(document: dict, key: str, value: str | int | float | bool) -> bool:
    """Whether the document holds the value under the key, as PostgreSQL's ``@>`` compares them."""
    return key in document and _json_type(document[key]) == _json_type(value) and document[key] == value


def _json_type(value: object) -> str:
    """A value's JSON type: a ``bool`` is no number, and an ``int`` and a ``float`` are both numbers."""
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    return type(value).__name__
