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


def _written(covers) -> tuple:
    """What a budget covers, whatever the order of its kinds or items."""
    return (covers.kind, frozenset(getattr(covers, covers.kind, ())))


def _past_a_held_limit(budget, total: Decimal, passed) -> bool:
    """Whether a sum passes a soft end of its budget, but for an end standing among the limits
    passed by the option approved: on the same budget, at the same end, of the same amount."""
    for name in ("at_most", "at_least"):
        end = getattr(budget, name)
        if end is None or end.firm:
            continue
        already = any(
            _written(each.covers) == _written(budget.covers)
            and each.end == name
            and (each.limit.amount, each.limit.currency) == (end.amount.amount, end.amount.currency)
            for each in passed
        )
        beyond = total > end.amount.amount if name == "at_most" else total < end.amount.amount
        if beyond and not already:
            return True
    return False


def _things(pick) -> dict:
    """What a pick buys, but for its terms: the flights of each journey, each as its number and
    its day, by the journey's number; or its hotel on its dates and its rooms."""
    offered = pick.offered
    if offered.kind == "flights":
        return {
            j.journey: [f"{s.carrier} {s.number} {s.departs:%Y-%m-%d}" for s in j.segments]
            for j in offered.journeys
        }
    dates = f"{offered.check_in} to {offered.check_out}"
    return {"stay": (offered.city, offered.hotel, dates, offered.rooms)}


def _things_on_any_days(pick) -> dict:
    """What a pick buys, but for its terms, its days and its rooms: the numbers of the flights of
    each journey, by the journey's number, or its hotel."""
    offered = pick.offered
    if offered.kind == "flights":
        return {
            j.journey: [f"{s.carrier} {s.number}" for s in j.segments] for j in offered.journeys
        }
    return {"stay": (offered.city, offered.hotel)}


def _terms(fare) -> dict:
    """The terms of a fare: the conditions of the ticket of each journey, by the journey's number,
    or the rate plan."""
    if fare.kind == "stay":
        return {"stay": fare.rate_plan}
    return {n: ticket.fare_conditions for ticket in fare.tickets for n in ticket.journeys}


def _alike(one: dict, other: dict) -> list:
    """The journeys, or the stay, held by both and the same in both."""
    return [each for each in one if each in other and one[each] == other[each]]


def _beside(plans, earlier, combination: Listed) -> list[tuple]:
    """Each earlier pick of an item in the combination, with the alternative and the fare chosen
    for the item."""
    picks = {pick.item: pick for pick in earlier}
    return [
        (picks[item], plans[item][a], plans[item][a].fares[f])
        for item, a, f in combination.choices
        if item in picks
    ]


def moved(plans, earlier, combination: Listed) -> list[str]:
    """The kind of each item of a combination with a journey on the flights of its earlier pick,
    or a stay at its hotel, but on other days or with other rooms."""
    return [
        now.offered.kind
        for pick, now, _ in _beside(plans, earlier, combination)
        if _alike(_things_on_any_days(pick), _things_on_any_days(now))
        != _alike(_things(pick), _things(now))
    ]


def kept_in_part(plans, earlier, combination: Listed) -> int:
    """How many items of a combination keep the flights of some journeys of their earlier pick, on
    the same days, and not of all."""
    return sum(
        0 < len(_alike(_things(pick), _things(now))) < len(_things(pick))
        for pick, now, _ in _beside(plans, earlier, combination)
    )


def broken(plans, held, combination: Listed) -> int:
    """How many likings the fares of a combination break on the items named by `held`, each fare
    with the likings broken by every fare of its alternative."""
    chosen = [(plans[item][a], f) for item, a, f in combination.choices if item in held]
    return sum(len([*each.breaks, *each.fares[f].breaks]) for each, f in chosen)


def closest(
    requirements, plans, earlier, listed, passed=(), on_any_days=False, held=()
) -> Listed | None:
    """Of the valid combinations listed, the closest to the picks approved earlier, found one
    rule after the other: each rule keeps the best of those left by the rule before it. Flights are
    counted journey by journey, and terms item by item. `passed`
    holds the limits passed by the option approved, as it states them. The rule of the same on
    other days or with other rooms is read where `on_any_days` says so, and left out elsewhere.
    `held` names the items on which the likings broken are counted, before everything kept."""
    if not earlier:
        return None

    def things(combination) -> int:
        beside = _beside(plans, earlier, combination)
        return sum(len(_alike(_things(pick), _things(now))) for pick, now, _ in beside)

    def things_on_any_days(combination) -> int:
        return sum(
            len(_alike(_things_on_any_days(pick), _things_on_any_days(now)))
            for pick, now, _ in _beside(plans, earlier, combination)
        )

    def terms(combination) -> int:
        beside = _beside(plans, earlier, combination)
        return sum(_terms(pick.fare) == _terms(fare) for pick, _, fare in beside)

    left = [each for each in listed if each.past == 0]
    within = [
        each
        for each in left
        if not any(
            _past_a_held_limit(budget, total, passed)
            for budget, total in zip(requirements.budgets, each.sums)
        )
    ]
    left = within or left
    for best, measure in (
        (min, lambda c: broken(plans, held, c)),
        (max, things),
        *([(max, things_on_any_days)] if on_any_days else []),
        (max, terms),
        (min, lambda c: c.total),
        (min, lambda c: c.minutes),
        (min, lambda c: c.places),
    ):
        if left:
            value = best(measure(each) for each in left)
            left = [each for each in left if measure(each) == value]
    return left[0] if left else None


def answers(requirements, plans, earlier=(), passed=(), on_any_days=False, held=()) -> Brute:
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
        closest=closest(requirements, plans, earlier, listed, passed, on_any_days, held),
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
