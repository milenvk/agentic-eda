"""The plan of the search: the searches of the airline for one item of flights, in order, within
one budget.

The one-way tickets come first: every journey on every day of its window. Then come the tickets
of several journeys, round by round, by the days moved from the days asked for: round 0 on the
days asked for, round 1 with one journey moved by one day, and so on while the budget lasts. In a
round, the tickets of fewer journeys come first, then those of the earlier journeys, then those
of the earlier days. The days moved are the order because the rest of the pipeline counts a day
moved as a cost too, while a price decides only where the parties say so.

An item needing no more searches than the budget is searched whole. Past it, the tickets of
several journeys on the days furthest from the days asked for are left out, and the plan says how
far the search went (`LeftOut`). Every round is counted without listing its searches, so an item
of any number of days is planned at once.
"""

import itertools
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta

from pydantic import BaseModel

from travel_agency.events.planning import OriginDestination, PlanRequested

from .candidates import Group, groups, splits

MOST_SEARCHES = 600  # the budget: the most searches of the airline for one item


@dataclass(frozen=True)
class Search:
    """One search of the airline: the journeys bought as one ticket, and the day of each."""

    group: Group
    days: tuple[date, ...]


class LeftOut(BaseModel):
    """How far a search cut short went: every ticket of several journeys moved by at most
    `days_moved_covered` days in all was searched for, and not every one moved further."""

    days_moved_covered: int
    searched: int  # the searches made
    needed: int  # the searches of the whole item


@dataclass(frozen=True)
class SearchPlan:
    one_way: list[Search]
    several: list[Search]  # the tickets of several journeys within the budget
    rounds: list[int]  # by the days moved, from 0: the searches of several journeys needed

    @property
    def searches(self) -> list[Search]:
        """The searches made, in the order of the budget."""
        return [*self.one_way, *self.several]

    @property
    def left_out(self) -> LeftOut | None:
        """How far the search went where the budget cut it short; None where it is whole."""
        if len(self.several) == sum(self.rounds):
            return None
        whole = [n for n in itertools.accumulate(self.rounds) if n <= len(self.several)]
        return LeftOut(
            days_moved_covered=len(whole) - 1,
            searched=len(self.searches),
            needed=len(self.one_way) + sum(self.rounds),
        )


def window(journey: OriginDestination) -> list[date]:
    """Each possible day of departure: the day asked for, or each day of its window."""
    first = journey.departure_date - timedelta(days=journey.days_before or 0)
    last = journey.departure_date + timedelta(days=journey.days_after or 0)
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


def plan_of_search(request: PlanRequested) -> SearchPlan:
    """The searches of the item within MOST_SEARCHES, and the size of every round."""
    journeys = request.wanted.journeys
    one_way = [Search((k,), (day,)) for k, asked in enumerate(journeys) for day in window(asked)]
    tickets = [group for group in groups(splits(len(journeys))) if len(group) > 1]
    tickets.sort(key=lambda group: (len(group), group))  # the order inside a round
    covered = {group: [journeys[k] for k in group] for group in tickets}
    sizes = sum((_combinations(covered[group]) for group in tickets), Counter())
    rounds = [sizes[moved] for moved in range(max(sizes, default=-1) + 1)]
    in_order = (
        Search(group, days)
        for moved in range(len(rounds))
        for group in tickets
        for days in _days(covered[group], moved)
    )
    several = list(itertools.islice(in_order, max(0, MOST_SEARCHES - len(one_way))))
    return SearchPlan(one_way, several, rounds)


def _moved(journey: OriginDestination, day: date) -> int:
    return abs((day - journey.departure_date).days)


def _combinations(journeys: list[OriginDestination]) -> Counter:
    """How many combinations of the journeys' days in travel order move by each number of days
    in all, counted without listing them."""
    counted: Counter = Counter({(date.min, 0): 1})  # by the day before and the days moved so far
    for journey in journeys:
        grown: Counter = Counter()
        for (before, moved), ways in counted.items():
            for day in window(journey):
                if day >= before:
                    grown[day, moved + _moved(journey, day)] += ways
        counted = grown
    by_moved: Counter = Counter()
    for (_, moved), ways in counted.items():
        by_moved[moved] += ways
    return by_moved


def _days(
    journeys: list[OriginDestination], moved: int, before: date = date.min
) -> Iterator[tuple[date, ...]]:
    """Each combination of the journeys' days in travel order moving by `moved` days in all, from
    the earliest."""
    if not journeys:
        if moved == 0:
            yield ()
        return
    first, rest = journeys[0], journeys[1:]
    furthest = sum(max(journey.days_before or 0, journey.days_after or 0) for journey in rest)
    for day in window(first):
        left = moved - _moved(first, day)
        if day >= before and 0 <= left <= furthest:
            yield from ((day, *days) for days in _days(rest, left, day))
