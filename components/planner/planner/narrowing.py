"""The code between the two model steps, shared by both specialists: the fork, code's order,
and the hard filter.

At most `limit` rows (PLANNER_RANK_ROWS) all go to the ranking; of more, the cut chooses them
(`concerns.py`). No soft predicate is applied as a filter, and no single ordering removes a
row. The rows, and the facts of their candidates, are the specialist's (`facts.py`).

Code's order: the parties' own keys, most important first, each compared in bands so that
a near tie falls to the next key; then the general value of price and convenience (each
specialist's own, in `flights.py` and `stays.py`), without the terms dismissed by the
parties; then the price. A row's place is its best variant's.

The rows go to the ranking in code's order where the parties gave an order key or more, so
that the model never compares the values of the keys itself, and listed by day otherwise.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .concerns import Measures, cut, measured
from .facts import Facts, OrderFacts, Row
from .fields import ordinal, unknown_kind
from .wishes import OrderKey, Predicate, Wishes

MONEY_BAND = 1.02  # money compared in bands of 2 percent
MINUTES_BAND = 10  # a number of minutes, in bands of 10
TIME_BAND = 15  # a time of day, in bands of 15 minutes


@dataclass
class Narrowed:
    rows: list[Row]  # to the ranking, in code's order where there is a key, else listed by day
    open: int  # the rows open after the hard filter
    measures: Measures | None = None  # where the cut was made: every open choice on every concern
    # where the cut was made: the open rows holding a choice beaten by no other
    unbeaten_rows: int = 0


def narrow(rows: list[Row], limit: int, wishes: Wishes, facts: Facts) -> Narrowed:
    """At most `limit` rows for the ranking: every row, or of more, the rows kept by the cut."""
    if len(rows) <= limit:
        return Narrowed(listed(rows, wishes, facts), len(rows))
    measures = measured(rows, wishes, facts)
    kept, unbeaten_rows = cut(measures, limit)
    shown = listed([rows[place] for place in kept], wishes, facts)
    return Narrowed(shown, len(rows), measures, unbeaten_rows)


def listed(rows: list[Row], wishes: Wishes, facts: OrderFacts) -> list[Row]:
    """The rows as the ranking reads them: in code's order where the parties gave an order
    key or more, the bands counted from the best value among these rows, and by day otherwise."""
    if wishes.keys:
        return sorted(rows, key=Order(rows, wishes, facts).row)
    return sorted(rows, key=lambda row: row.listing)


class Order:
    """Code's order of some rows: the bands of each key counted from the best value among them."""

    def __init__(self, rows: list[Row], wishes: Wishes, facts: OrderFacts) -> None:
        self._keys = wishes.keys
        self._dismissed = wishes.dismissed
        self._facts = facts
        self._best = []
        every = [c for row in rows for c in row.choices()]
        for key in self._keys:
            values = [facts.key_value(key, c) for c in every]
            found = [ordinal(v) for v in values if v is not None]
            best = min if key.direction == "lower" else max
            self._best.append(best(found) if found else None)
        self._known: dict[int, tuple] = {}

    def candidate(self, candidate: Any) -> tuple:
        known = self._known.get(id(candidate))
        if known is None:
            c = self._facts
            keys_and_best = zip(self._keys, self._best, strict=True)
            bands = tuple(
                band(key, c.key_value(key, candidate), best) for key, best in keys_and_best
            )
            known = (*bands, c.value(candidate, self._dismissed, self._keys), c.price(candidate))
            self._known[id(candidate)] = known
        return known

    def best(self, row: Row) -> Any:
        """The row's best variant by this order."""
        return min(row.choices(), key=self.candidate)

    def row(self, row: Row) -> tuple:
        return (self.candidate(self.best(row)), row.listing)


def band(key: OrderKey, value: Any, best: Any) -> int:
    """The band of a value counted from the best value; an absent value counts as the best."""
    if value is None or best is None:
        return 0
    value, best = ordinal(value), ordinal(best)
    distance = value - best if key.direction == "lower" else best - value
    match key.field.kind:
        case "money":
            high, low = (value, best) if key.direction == "lower" else (best, value)
            if low <= 0:
                return 0 if high == low else 1
            return max(0, int(math.floor(math.log(high / low) / math.log(MONEY_BAND) + 1e-9)))
        case "minutes":
            return distance // MINUTES_BAND
        case "time":
            return distance // TIME_BAND
        case "integer" | "day":
            return distance
        case _:  # a field of codes takes no order key
            raise unknown_kind(key.field)


def band_width(key: OrderKey) -> str | None:
    """The width of a key's bands in words; None where two values tie only when equal."""
    match key.field.kind:
        case "money":
            return f"{round(100 * (MONEY_BAND - 1))} percent"
        case "minutes":
            return f"{MINUTES_BAND} minutes"
        case "time":
            return f"{TIME_BAND} minutes"
        case "integer" | "day":
            return None
        case _:  # a field of codes takes no order key
            raise unknown_kind(key.field)


def band_words(key: OrderKey) -> str:
    """How near two values of a key must be to count as a tie, in words."""
    width = band_width(key)
    return "exactly" if width is None else width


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
