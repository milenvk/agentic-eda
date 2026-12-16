"""The parties' concerns, and the cut keeping every choice beaten by no other.

Where more rows are open than PLANNER_RANK_ROWS, code chooses the rows shown to the ranking.
A cutoff at a liking, or the best by one ordering, loses the choice worth a trade: a flight
half an hour outside a liking at a much lower price, or the choice good on everything and
best on nothing. So the cut applies no cutoff and no ordering: it keeps every choice beaten
by no other, where a choice is beaten when another is as good on every concern and better on
one. The choices left are known as the skyline, or the Pareto front.

The concerns, each measured so that lower is better: the specialist's own, the price first
(`Facts.concerns`, without the terms dismissed by the parties); one for each soft
predicate, measured by its miss, how far a choice is from passing it; and one for each order
key of the parties not repeating a concern of the specialist.

A row is kept whole where one of its variants is beaten by no other. Where such rows number
more than the limit, the limit is filled with the row of the best choice on each concern in
turn, then with the most balanced rows. The balance of a choice is the sum of its measures,
each scaled from 0 at the best to 1 at the worst among the choices beaten by no other.
"""

import math
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

from .facts import Facts, Row
from .fields import ordinal, unknown_kind
from .wishes import OrderKey, Predicate, Wishes

MISSED = "how far each soft requirement is missed"  # the name of each soft predicate's concern
ORDERING = "the parties' own ordering"  # the name of each order key's concern


@dataclass
class Measures:
    """Every open choice measured on every concern, lower being better."""

    concerns: list[str]  # each concern's name: MISSED for a soft predicate, ORDERING for a key
    row_of: list[int]  # each choice's row, by its place among the open rows
    vectors: list[tuple]  # each choice's measures, one for each concern


def measured(rows: list[Row], wishes: Wishes, facts: Facts) -> Measures:
    """Every variant of the rows, measured on the specialist's concerns, on each soft predicate,
    and on each order key not repeating a concern of the specialist. A key's value counts as
    it is where the lower is preferred and negated where the higher is; an absent value counts
    as the best."""
    own = facts.concerns(wishes.dismissed)
    names = [concern.name for concern in own]
    keys: dict[str, OrderKey] = {}
    for key in wishes.keys:
        if facts.repeats(key) not in names:
            keys.setdefault(key.expression(), key)
    choices = [choice for row in rows for choice in row.choices()]
    columns = [[concern.measure(choice) for choice in choices] for concern in own]
    for predicate in wishes.soft_predicates():
        tested = facts.tested(predicate)
        columns.append([miss(predicate, tested(choice)) for choice in choices])
    for key in keys.values():
        sign = -1 if key.direction == "higher" else 1
        values = [ordinal(facts.key_value(key, choice)) for choice in choices]
        best = min((sign * value for value in values if value is not None), default=0)
        columns.append([best if value is None else sign * value for value in values])
    names += [MISSED] * len(wishes.soft_predicates()) + [ORDERING] * len(keys)
    places = [place for place, row in enumerate(rows) for _ in row.variants]
    return Measures(names, places, list(zip(*columns, strict=True)))


def miss(predicate: Predicate, values: list) -> float:
    """How far the values tested by a soft predicate are from passing it: 0 where every value
    passes; otherwise the steps from each failing value to the nearest value passing, in the
    field's units (a minute, a day, a cent, a whole number), summed over the values. Money is
    counted as a percentage of the predicate's value, and a code is missed or not: 1, on
    however many journeys."""
    failing = [ordinal(value) for value in values if not predicate.holds(value)]
    match predicate.field.kind:
        case "code":
            return 1 if failing else 0
        case "integer" | "minutes" | "time" | "day":
            return sum(_steps(predicate, value)[0] for value in failing)
        case "money":
            if not failing:
                return 0
            steps = [_steps(predicate, value) for value in failing]
            units = sum(units for units, _ in steps)
            against = steps[-1][1]
            return round(100 * units / abs(against), 6) if against else 100.0
        case _:
            raise unknown_kind(predicate.field)


def _steps(predicate: Predicate, actual: Any) -> tuple[int, Any]:
    """(steps, against): the steps from a failing value to the nearest value passing, and the
    value taken as the whole for a percentage of money: the predicate's value, the nearest
    value of a list (the lower of two as near), or, for a list of values to avoid, the failing
    value itself."""
    if predicate.op == "in":
        nearest = min(
            map(ordinal, predicate.value), key=lambda listed: (abs(actual - listed), listed)
        )
        return abs(actual - nearest), nearest
    if predicate.op == "not_in":
        avoided = set(map(ordinal, predicate.value))
        steps = 1
        while actual + steps in avoided and actual - steps in avoided:
            steps += 1
        return steps, actual
    wanted = ordinal(predicate.value)
    steps = {
        "==": abs(actual - wanted),
        "!=": 1,
        "<": actual - wanted + 1,
        "<=": actual - wanted,
        ">": wanted - actual + 1,
        ">=": wanted - actual,
    }
    return steps[predicate.op], wanted


def unbeaten(points: list[tuple]) -> list[int]:
    """The places of the points beaten by no other. A point is beaten by another as low on
    every coordinate and lower on one, so identical points never beat one another.

    The points are sorted, the coordinate of most values first, so that every point beating
    another stands before it and before the points identical to it. For each other coordinate
    and each of its values, a whole number holds as its bits the points at most that value. A
    point is beaten where a point before its identical ones is among the points at most its
    value on every other coordinate: one AND for each coordinate, in place of a comparison of every
    pair of points.

    The cost is memory: each whole number holds a bit for each point, and one whole number is
    kept for each value of each coordinate but the first, so the memory grows with the number
    of points times the number of values of a coordinate.

    A coordinate never falling as another rises, and equal where the other is equal, is left
    out of the sort and of the whole numbers, the other being kept. The same points are found:
    a point as low as another on the coordinate kept is as low on the coordinate left out, and
    a point lower on the coordinate left out is lower on the coordinate kept."""
    distinct = [len(set(column)) for column in zip(*points)]
    varying = [j for j, values in enumerate(distinct) if values > 1]
    varying.sort(key=lambda j: -distinct[j])
    kept: list[int] = []  # the coordinates following none before them
    for j in varying:
        if not any(_follows(points, j, other) for other in kept):
            kept.append(j)
    if not kept:
        return list(range(len(points)))
    vectors = [tuple(point[j] for j in kept) for point in points]
    ordered = sorted((vector, place) for place, vector in enumerate(vectors))
    at_most = [_at_most([vector[k] for vector, _ in ordered]) for k in range(1, len(kept))]
    found, first = [], 0  # `first`: where the points identical to the one read begin
    for at, (vector, place) in enumerate(ordered):
        if at and vector != ordered[at - 1][0]:
            first = at
        beating = (1 << first) - 1  # every point before the identical ones
        for k, points_at_most in enumerate(at_most, start=1):
            if not beating:
                break
            beating &= points_at_most[vector[k]]
        if not beating:
            found.append(place)
    return found


def _follows(points: list[tuple], j: int, other: int) -> bool:
    """Whether coordinate `j` of the points never falls as coordinate `other` rises, and is
    equal where `other` is equal."""
    beside: dict[Any, Any] = {}  # for each value of `other`, the value of `j` beside it
    for point in points:
        if beside.setdefault(point[other], point[j]) != point[j]:
            return False
    return all(low <= high for low, high in pairwise(beside[value] for value in sorted(beside)))


def _at_most(values: list) -> dict[Any, int]:
    """For each value, the places of the values at most it, as the bits of a whole number."""
    places: dict[Any, list[int]] = {}
    for place, value in enumerate(values):
        places.setdefault(value, []).append(place)
    bits, found = bytearray((len(values) + 7) // 8), {}
    for value in sorted(places):
        for place in places[value]:
            bits[place >> 3] |= 1 << (place & 7)
        found[value] = int.from_bytes(bits, "little")
    return found


def balances(vectors: list[tuple]) -> list[float]:
    """Each choice's balance among the choices given: the sum of its measures, each scaled
    from 0 at the best to 1 at the worst among them. A measure the same for every choice
    counts nothing."""
    ranges = [(min(column), max(column)) for column in zip(*vectors)]
    spans = [(j, low, high - low) for j, (low, high) in enumerate(ranges) if high > low]
    return [sum((vector[j] - low) / span for j, low, span in spans) for vector in vectors]


def cut(measures: Measures, limit: int) -> tuple[list[int], int]:
    """The rows kept, by their places among the open rows, and the number of rows holding a
    choice beaten by no other. At most `limit` such rows are all kept. Of more, first the row
    of the best choice on each concern in turn, a tie falling to the lower price (the first
    concern), then to the better balance, then to the row listed first; then the rows in
    order of their balance, a row's balance being that of its most balanced choice; until
    `limit` rows are kept."""
    vectors, row_of = measures.vectors, measures.row_of
    front = unbeaten(vectors)
    holding = sorted({row_of[n] for n in front})
    if len(holding) <= limit:
        return holding, len(holding)
    balance = dict(zip(front, balances([vectors[n] for n in front]), strict=True))

    def best_on(j: int) -> int:
        """The row of the best choice on concern `j`."""
        return row_of[
            min(front, key=lambda n: (vectors[n][j], vectors[n][0], balance[n], row_of[n], n))
        ]

    best = [best_on(j) for j in range(len(measures.concerns))]
    of_row: dict[int, float] = {}
    for n in front:
        of_row[row_of[n]] = min(of_row.get(row_of[n], math.inf), balance[n])
    balanced = sorted(of_row, key=lambda row: (of_row[row], row))
    return list(dict.fromkeys(best + balanced))[:limit], len(holding)
