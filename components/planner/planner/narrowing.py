"""The code between the two model steps, shared by both specialists: rows, the fork, the cut,
and code's order.

A row is one choice of what to buy with each of its variants (each fare of one choice of
flights, each rate plan of one hotel on one pair of dates), so a row loses nothing. At most
`limit` rows (PLANNER_RANK_ROWS) all go to the ranking. Of more, the cut keeps the rows
holding a choice beaten by no other on all of the travellers' concerns at once, and at most
`limit` of them (`concerns.py`). No soft predicate is applied as a filter, and no single
ordering removes a row.

Code's order: the travellers' own keys, most important first, each compared in bands so that
a near tie falls to the next key; then the general value of price and convenience, without
the terms dismissed by the travellers; then the price. A row's place is its best variant's.

The rows go to the ranking in code's order where the travellers gave an order key or more, so
that the model never compares the values of the keys itself, and listed by day otherwise.

The specialist forms its rows itself, and supplies what else depends on its offers, as a
`Candidates`: how a predicate tests a candidate, a key's value on a candidate, the general
value, the price, its concerns, and the axes and the near copies of the plan's variety
(`variety.py`). A flights candidate is one way of flying the item; a stays candidate is one
stay offer.
"""

import math
from collections.abc import Callable, Hashable
from dataclasses import dataclass
from typing import Any, Protocol

from .concerns import Concern, Measures, cut, measured
from .fields import ordinal
from .wishes import MINUTES_BAND, MONEY_BAND, TIME_BAND, OrderKey, Predicate, Wishes


@dataclass(eq=False)
class Row:
    """One choice of what to buy, with each of its variants, cheapest first."""

    key: Hashable
    variants: dict[str, Any]  # a variant's label, such as a fare, to its candidate
    listing: Any = None  # its place when rows are listed by day

    def candidates(self) -> list:
        return list(self.variants.values())


def variant_codes(code: str, row: Row) -> dict[str, str]:
    """Each variant's code, by its label: the row's code and a letter, in the order the
    variants are shown, such as R01a, R01b; after z, aa, ab, and so on."""
    return {label: f"{code}{_letters(n)}" for n, label in enumerate(row.variants)}


def _letters(n: int) -> str:
    found = ""
    n += 1
    while n:
        n, rest = divmod(n - 1, 26)
        found = chr(ord("a") + rest) + found
    return found


class Candidates(Protocol):
    def passes(self, predicate: Predicate) -> Callable[[Any], bool]: ...

    def tested(self, predicate: Predicate) -> Callable[[Any], list]:
        """The values tested by a predicate on a candidate: one, or one a journey."""
        ...

    def key_value(self, key: OrderKey, candidate: Any) -> Any: ...

    def value(self, candidate: Any, dismissed: list[str], keys: list[OrderKey]) -> int:
        """The general value in cents, lower is better, without the terms dismissed."""
        ...

    def price(self, candidate: Any) -> int: ...

    def concerns(self, dismissed: list[str]) -> list[Concern]:
        """The specialist's own concerns of the cut, the price first, without those of the
        terms dismissed."""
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


@dataclass
class Narrowed:
    rows: list[Row]  # to the ranking, in code's order where there is a key, else listed by day
    open: int  # the rows open after the hard filter
    measures: Measures | None = None  # where the cut was made: every open choice on every concern
    unbeaten_rows: int = 0  # where the cut was made: the open rows holding a choice beaten by no other


def narrow(rows: list[Row], limit: int, wishes: Wishes, candidates: Candidates) -> Narrowed:
    """At most `limit` rows for the ranking: every row, or of more, the rows kept by the cut."""
    if len(rows) <= limit:
        return Narrowed(listed(rows, wishes, candidates), len(rows))
    measures = measured(rows, wishes, candidates)
    kept, unbeaten_rows = cut(measures, limit)
    return Narrowed(listed([rows[place] for place in kept], wishes, candidates), len(rows), measures, unbeaten_rows)  # fmt: skip


def listed(rows: list[Row], wishes: Wishes, candidates: Candidates) -> list[Row]:
    """The rows as the ranking reads them: in code's order where the travellers gave an order
    key or more, the bands counted from the best value among these rows, and by day otherwise."""
    if wishes.keys:
        return sorted(rows, key=Order(rows, wishes, candidates).row)
    return sorted(rows, key=lambda row: row.listing)


class Order:
    """Code's order of some rows: the bands of each key counted from the best value among them."""

    def __init__(self, rows: list[Row], wishes: Wishes, candidates: Candidates) -> None:
        self._keys = wishes.keys
        self._dismissed = wishes.dismissed
        self._candidates = candidates
        self._best = []
        every = [c for row in rows for c in row.candidates()]
        for key in self._keys:
            found = [ordinal(v) for v in (candidates.key_value(key, c) for c in every) if v is not None]  # fmt: skip
            self._best.append((min if key.direction == "lower" else max)(found) if found else None)  # fmt: skip
        self._known: dict[int, tuple] = {}

    def candidate(self, candidate: Any) -> tuple:
        known = self._known.get(id(candidate))
        if known is None:
            c = self._candidates
            bands = tuple(band(key, c.key_value(key, candidate), best) for key, best in zip(self._keys, self._best, strict=True))  # fmt: skip
            known = (*bands, c.value(candidate, self._dismissed, self._keys), c.price(candidate))
            self._known[id(candidate)] = known
        return known

    def best(self, row: Row) -> Any:
        """The row's best variant by this order."""
        return min(row.candidates(), key=self.candidate)

    def row(self, row: Row) -> tuple:
        return (self.candidate(self.best(row)), row.listing)


def band(key: OrderKey, value: Any, best: Any) -> int:
    """The band of a value counted from the best value; an absent value counts as the best."""
    if value is None or best is None:
        return 0
    value, best = ordinal(value), ordinal(best)
    if key.field.kind == "money":
        high, low = (value, best) if key.direction == "lower" else (best, value)
        if low <= 0:
            return 0 if high == low else 1
        return max(0, int(math.floor(math.log(high / low) / math.log(MONEY_BAND) + 1e-9)))
    distance = value - best if key.direction == "lower" else best - value
    match key.field.kind:
        case "minutes":
            return distance // MINUTES_BAND
        case "time":
            return distance // TIME_BAND
    return distance


def hard_filter(items, predicates: list[Predicate], keep: Callable, empty: Callable[[Any], bool]):
    """(items, applied, set_aside): each predicate in the order written, applied by `keep`;
    one leaving nothing, by `empty`, is set aside and the items stay as they were."""
    applied, set_aside = [], []
    for predicate in predicates:
        kept = keep(items, predicate)
        if empty(kept):
            set_aside.append(predicate)
        else:
            items = kept
            applied.append(predicate)
    return items, applied, set_aside
