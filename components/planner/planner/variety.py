"""The plan's places after the rows shown to the ranking, filled for variety.

The Booking agent composes a whole trip from the plans of its items, so a plan shows choice:
a flight at 14:00 beside one at 10:00, another airline, another airport, another pair of
days. The rows next in a single ordering are near copies of its best. So once the rows shown
to the ranking hold the plan's first places, code fills the places left from the other open
rows in two steps, with no weights.

Coverage comes first. Each specialist names its axes of variety and a choice's values on each
(`Facts.variety`; the axes of flights are in `flights.py`, and those of a stay in
`stays.py`). A value found in no choice of the plan is missing, and the most
balanced row holding it is the row added for it. The axes take turns in the specialist's
order: at the turn of an axis, the row of its next missing value is added, its values taken
in the order of their rows' balance, and a value added meanwhile by the row of another axis
is skipped. The turns go round until no value is missing or no place is left.

Then come the next best: the other rows, the most balanced first, each skipped where it is a
near copy of a choice of the plan (`Facts.near_copy`).

The fill leaves free a place for each row of a basis not yet in the plan, placed after it, so
a basis never takes the place of a row added; a row of a basis added by the fill takes its
own place. Whether a value is left out is decided with those rows placed.

The balance of a row is that of its most balanced variant: the sum of the variant's measures
on the travellers' concerns (`concerns.py`), each scaled from 0 at the best to 1 at the worst
among every open choice. A row is added in its best variant by code's order.
"""

import math
from collections import deque
from collections.abc import Callable, Hashable, Sequence
from typing import Any

from .concerns import Measures, balances
from .facts import Facts, Row


def balanced(rows: list[Row], measures: Measures) -> list[Row]:
    """The open rows, the most balanced first, a tie falling to the row listed first."""
    of_row = [math.inf] * len(rows)
    for place, balance in zip(measures.row_of, balances(measures.vectors), strict=True):
        of_row[place] = min(of_row[place], balance)
    return [rows[place] for place in sorted(range(len(rows)), key=of_row.__getitem__)]


def fill(
    placed: list,
    others: list,
    places: int,
    facts: Facts,
    then: Sequence = (),
    row: Callable[[Any], Hashable] = id,
) -> tuple[list, bool]:
    """The choices added to a plan of `places` places after the choices placed, in order, and
    whether every value missing from the plan is in it once the choices of `then` are placed
    after them. `others`: the open rows not in the plan, each in its variant for the plan, the
    most balanced row first. `then`: the choices placed after the fill (the bases not yet in the
    plan), each row of theirs taking one place: the fill leaves those places free, and a row of
    theirs added by the fill takes its own. `row`: a choice's row. The fill stops at the first
    choice with no place left."""

    def values(choice: Any) -> set[tuple[int, Hashable]]:
        return {(axis, value) for axis, held in enumerate(facts.variety(choice)) for value in held}

    plan = list(placed)
    present = set().union(*map(values, plan))
    waiting = {row(choice) for choice in then}

    def room(choice: Any) -> bool:
        return row(choice) in waiting or len(plan) + len(waiting) < places

    def add(choice: Any) -> None:
        plan.append(choice)
        present.update(values(choice))
        waiting.discard(row(choice))

    # Coverage: each missing value with the most balanced row holding it, a queue for each axis.
    missing: dict[tuple[int, Hashable], Any] = {}
    for choice in others:
        for value in values(choice) - present:
            missing.setdefault(value, choice)
    queues: dict[int, deque] = {}
    for value, choice in missing.items():
        queues.setdefault(value[0], deque()).append((value, choice))
    turns = [queues[axis] for axis in sorted(queues)]
    full = False
    while not full and any(turns):
        for queue in turns:
            while queue and queue[0][0] in present:
                queue.popleft()
            if queue:
                if not room(queue[0][1]):
                    full = True
                    break
                add(queue.popleft()[1])

    # The next best: a row added by the coverage is skipped as a near copy of itself.
    for choice in [] if full else others:
        if any(facts.near_copy(choice, other) for other in plan):
            continue
        if not room(choice):
            break
        add(choice)
    covered = present.union(*map(values, then)).issuperset(missing)
    return plan[len(placed) :], covered
