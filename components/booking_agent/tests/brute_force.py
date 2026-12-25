"""The answers of `combinations.py`, found by listing every combination of fares.

It shares the rule of the dates with the module (`timeline.py`) and nothing else: the items a
budget covers, the sums, the firm limits and the choice of each answer are computed here on
their own.
"""

import itertools
from dataclasses import dataclass
from decimal import Decimal

from booking_agent.timeline import days_of, lines_up, links, on_dates_asked, stay_problem


@dataclass(frozen=True)
class Listed:
    """One combination with days lining up."""

    choices: tuple[tuple[int, int, int], ...]  # (item, alternative, fare), by item number
    total: Decimal
    minutes: int
    sums: tuple[Decimal, ...]
    past: Decimal
    asked: bool

    @property
    def places(self) -> tuple:
        return tuple((alternative, fare) for _, alternative, fare in self.choices)


@dataclass(frozen=True)
class Brute:
    cheapest: Listed | None
    cheapest_on_dates_asked: Listed | None
    fastest: Listed | None
    best_value: Listed | None
    nearest: Listed | None
    cheapest_firm_limits_ignored: Listed | None
    closest: Listed | None


def _covers(budget, item) -> bool:
    covers = budget.covers
    if covers.kind == "everything":
        return True
    if covers.kind == "kinds":
        return item.wanted.kind in covers.kinds
    return item.item in covers.items


def _past(budget, total: Decimal) -> Decimal:
    past = Decimal(0)
    if budget.at_most is not None and budget.at_most.firm and total > budget.at_most.amount.amount:
        past += total - budget.at_most.amount.amount
    if (
        budget.at_least is not None
        and budget.at_least.firm
        and total < budget.at_least.amount.amount
    ):
        past += budget.at_least.amount.amount - total
    return past


def _minutes(alternative) -> int:
    if alternative.offered.kind != "flights":
        return 0
    return sum(
        int((j.segments[-1].arrives - j.segments[0].departs).total_seconds() // 60)
        for j in alternative.offered.journeys
    )


def listing(requirements, plans) -> list[Listed]:
    """Every combination with days lining up, valid or not."""
    found = links(requirements)
    items = sorted(requirements.items, key=lambda item: item.item)
    alternatives = [list(enumerate(plans.get(item.item, ()))) for item in items]
    listed = []
    for picked in itertools.product(*alternatives):
        days = {item.item: days_of(alt.offered) for item, (_, alt) in zip(items, picked)}
        if not lines_up(requirements, found, days):
            continue
        asked = all(on_dates_asked(item, days[item.item]) for item in items)
        minutes = sum(_minutes(alt) for _, alt in picked)
        fares = [list(enumerate(alt.fares)) for _, alt in picked]
        for chosen in itertools.product(*fares):
            totals = {item.item: fare.total.amount for item, (_, fare) in zip(items, chosen)}
            sums = tuple(
                sum((totals[item.item] for item in items if _covers(budget, item)), Decimal(0))
                for budget in requirements.budgets
            )
            past = sum(
                (_past(budget, total) for budget, total in zip(requirements.budgets, sums)),
                Decimal(0),
            )
            choices = tuple(
                (item.item, a, f) for item, (a, _), (f, _) in zip(items, picked, chosen)
            )
            listed.append(Listed(choices, sum(totals.values()), minutes, sums, past, asked))
    return listed


def _past_any(budget, total: Decimal) -> bool:
    """Whether a sum passes an end of its budget, soft or firm."""
    most, least = budget.at_most, budget.at_least
    return bool(most and total > most.amount.amount) or bool(least and total < least.amount.amount)


def _flown_as(offered) -> dict[int, list[str]]:
    """The flights of each journey, each as its number and its day."""
    return {
        journey.journey: [f"{s.carrier} {s.number} {s.departs:%Y-%m-%d}" for s in journey.segments]
        for journey in offered.journeys
    }


def _thing(pick) -> tuple:
    """What a pick buys, but for its terms: its flights, or its hotel on its dates and its
    rooms."""
    offered = pick.offered
    if offered.kind == "flights":
        return ("flights", _flown_as(offered))
    dates = f"{offered.check_in} to {offered.check_out}"
    return ("stay", offered.city, offered.hotel, dates, offered.rooms)


def _terms(fare) -> tuple:
    """The terms of a fare: the conditions of every journey's ticket, or the rate plan."""
    if fare.kind == "stay":
        return ("stay", fare.rate_plan)
    pairs = [(n, ticket.fare_conditions) for ticket in fare.tickets for n in ticket.journeys]
    return ("flights", sorted(pairs))


def closest(requirements, plans, earlier, listed) -> Listed | None:
    """Of the valid combinations listed, the closest to the picks approved earlier, found one
    rule after the other: each rule keeps the best of those left by the rule before it."""
    if not earlier:
        return None
    picks = {pick.item: pick for pick in earlier}

    def count(combination, same) -> int:
        kept = 0
        for item, a, f in combination.choices:
            alternative = plans[item][a]
            if item in picks and same(picks[item], alternative, alternative.fares[f]):
                kept += 1
        return kept

    def things(combination) -> int:
        return count(combination, lambda pick, found, fare: _thing(pick) == _thing(found))

    def terms(combination) -> int:
        return count(combination, lambda pick, found, fare: _terms(pick.fare) == _terms(fare))

    left = [each for each in listed if each.past == 0]
    within = [
        each
        for each in left
        if not any(_past_any(b, total) for b, total in zip(requirements.budgets, each.sums))
    ]
    left = within or left
    for best, measure in (
        (max, things),
        (max, terms),
        (min, lambda c: c.total),
        (min, lambda c: c.minutes),
        (min, lambda c: c.places),
    ):
        if left:
            value = best(measure(each) for each in left)
            left = [each for each in left if measure(each) == value]
    return left[0] if left else None


def answers(requirements, plans, earlier=()) -> Brute:
    listed = listing(requirements, plans)
    valid = [each for each in listed if each.past == 0]

    def least(among, key):
        return min(among, key=key) if among else None

    best = []
    for item in sorted(requirements.items, key=lambda item: item.item):
        places = [
            (item.item, a, f)
            for a, alternative in enumerate(plans.get(item.item, ()))
            for f, fare in enumerate(alternative.fares)
            if "best value" in fare.bases
        ]
        best.append(places[0] if places else None)
    best_value = None
    if None not in best:
        best_value = next((each for each in valid if each.choices == tuple(best)), None)
    return Brute(
        cheapest=least(valid, lambda c: (c.total, c.minutes, c.places)),
        cheapest_on_dates_asked=least(
            [c for c in valid if c.asked], lambda c: (c.total, c.minutes, c.places)
        ),
        fastest=least(valid, lambda c: (c.minutes, c.total, c.places)),
        best_value=best_value,
        nearest=least(listed, lambda c: (c.past, c.total, c.minutes, c.places)),
        cheapest_firm_limits_ignored=least(listed, lambda c: (c.total, c.minutes, c.places)),
        closest=closest(requirements, plans, earlier, listed),
    )


def same(found, listed: Listed | None) -> bool:
    """Whether a combination of the module is the one listed, with the same sums."""
    if found is None or listed is None:
        return found is None and listed is None
    choices = tuple((c.item, c.alternative, c.fare) for c in found.choices)
    return (choices, found.total, found.minutes, found.sums, found.past) == (
        listed.choices,
        listed.total,
        listed.minutes,
        listed.sums,
        listed.past,
    )


def stay_lines_up(stay, stay_links, choices) -> bool:
    """Whether some choice of days lines a stay up with its linked flights, found by trying
    every choice: one for the stay and one for each flights item linked to it."""
    together = [stay.item, *sorted({link.flights for link in stay_links})]
    return any(
        stay_problem(stay, stay_links, dict(zip(together, choice, strict=True))) is None
        for choice in itertools.product(*(sorted(choices.get(item, ())) for item in together))
    )
