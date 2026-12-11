"""The row, shown to the ranking, and the facts of a specialist's candidates (its concerns
among them), both shared by the code between the two model steps.

A row is one choice of what to buy with each of its variants (each fare of one choice of
flights, each rate plan of one hotel on one pair of dates), so a row loses nothing.

A flights candidate is one way of flying the item, and a stays candidate is one stay offer.
Each specialist forms its rows itself, and supplies what else depends on its offers as
`Facts` (`flights.Flights`, `stays.Stays`).
"""

from collections.abc import Callable, Hashable
from dataclasses import dataclass
from typing import Any, Protocol

from .wishes import OrderKey, Predicate


@dataclass(eq=False)
class Row:
    """One choice of what to buy, with each of its variants, cheapest first."""

    key: Hashable
    variants: dict[str, Any]  # a variant's label, such as a fare, to its candidate
    listing: Any = None  # its place when rows are listed by day

    def choices(self) -> list:
        """The row's variants, each a candidate."""
        return list(self.variants.values())


def variant_codes(code: str, row: Row) -> dict[str, str]:
    """Each variant's code, by its label: the row's code and a letter, in the order of the
    variants as shown, such as R01a, R01b; after z, aa, ab, and so on."""
    return {label: f"{code}{_letters(n)}" for n, label in enumerate(row.variants)}


def _letters(n: int) -> str:
    found = ""
    n += 1
    while n:
        n, rest = divmod(n - 1, 26)
        found = chr(ord("a") + rest) + found
    return found


@dataclass(frozen=True)
class Concern:
    """One concern of a specialist, such as the travel time."""

    name: str  # as the plan's note names it
    measure: Callable[[Any], Any]  # a candidate's measure on it, lower being better


class OrderFacts(Protocol):
    """The facts of a candidate read by code's order (`narrowing.Order`)."""

    def key_value(self, key: OrderKey, candidate: Any) -> Any: ...

    def value(self, candidate: Any, dismissed: list[str], keys: list[OrderKey]) -> int:
        """The general value in cents, lower is better, without the terms dismissed."""
        ...

    def price(self, candidate: Any) -> int: ...


class Facts(OrderFacts, Protocol):
    """Every fact of a specialist's candidates read by the code between the two model steps:
    those of code's order, how a predicate tests a candidate, the concerns of the cut
    (`concerns.py`), the axes and the near copies of the plan's variety (`variety.py`), a
    row's line for the ranking, and the bases of the plan."""

    def passes(self, predicate: Predicate) -> Callable[[Any], bool]: ...

    def tested(self, predicate: Predicate) -> Callable[[Any], list]:
        """The values tested by a predicate on a candidate: one, or one for each journey."""
        ...

    def concerns(self, dismissed: list[str]) -> list[Concern]:
        """The specialist's own concerns of the cut, the price first, without those of the
        terms dismissed."""
        ...

    def flexibility(self, candidate: Any) -> int:
        """A candidate's measure of flexibility, lower being more flexible: a concern of the
        cut always, and one of the three measures ordering the fares of a row in the plan."""
        ...

    def repeats(self, key: OrderKey) -> str | None:
        """The name of the concern repeated by an order key, or None."""
        ...

    def variety(self, candidate: Any) -> list[set]:
        """A candidate's values on each axis of the plan's variety, the axes in the order of
        their turns."""
        ...

    def near_copy(self, candidate: Any, other: Any) -> bool:
        """Whether a candidate is so close to another that it adds no choice to a plan holding
        the other. A candidate is a near copy of itself."""
        ...

    def line(self, code: str, row: Row, marks: str) -> str:
        """A row as the ranking reads it, led by its code and ended by code's marks."""
        ...

    def bases(self, candidates: list, dismissed: list[str]) -> dict[str, Any]:
        """The bases of the plan among the candidates left, each by its name, in the order
        cheapest, fastest, best value; the best value by the general value with the terms
        dismissed at no cost and no order key. One candidate may hold several."""
        ...
