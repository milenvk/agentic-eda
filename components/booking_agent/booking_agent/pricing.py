"""Pricing one combination of fares: its total and each budget's sums, or every reason why it
cannot be shown.

A combination names one fare for every item by the code shown for it in the proposing request,
`<item>-<two digits><letter>`: the item's number, the alternative's place in the item's plan
from 01, and a letter for the fare's place in its alternative from a. So a code names a fare of
the plans in force by its place.

One function, `price`, judges a combination for the Trip's `present` and for code's own
combinations, so that what is shown already priced and what is presented are judged by one
rule. The fares on offer are one of its inputs: the fares of the plans in force with no lapsed
offer, lapse read once for the turn, in `combine`; for `present`, the fares shown in the turn's
request are another, since the model may name no fare cut by the cap. A combination that cannot
be shown gets every reason: a code of no fare on offer or of no fare shown, an item named twice
or not at all, dates not lining up, a firm limit passed, and a combination rejected on the
requirements in force (its fares known as `fare_key` states). Any other gets its total and, for
each budget, named by what it covers, the sum of the items covered by it and how far that sum
is within or past each limit. The answer says nothing of wishes: what a fare or an alternative
breaks is on its own line of the request, and its weight for the whole trip is for the model to
judge.
"""

import re
from collections import Counter
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from travel_agency.events.booking import BrokenLimit, Budget, Covers, TripRequirements
from travel_agency.events.planning import Alternative, Fare, Money, Offer, PriceLimit

from .combinations import Choice, Place
from .requirements import budget_name, covered, money_words
from .timeline import days_of, links, problems

LETTERS = "abcd"  # an alternative holds four fares at most
NOT_ON_OFFER = "names no fare on offer"  # the words after a code of no fare on offer
NOT_SHOWN = "names no fare shown"  # after a code of a fare on offer but cut by the cap
FARE_CODE = re.compile(r"(\d+)-(\d{2})([a-d])")

End = Literal["at_most", "at_least"]

# A fare as the rejected options know it (`fare_key`): its supplier offer ids, and for a fare
# planned without a quote, holding none, its code.
FareKey = tuple[tuple[str, ...], str | None]

# Each rejected combination, its fares item by item in the order of the items, with the
# customer's reason.
Rejected = Mapping[tuple[FareKey, ...], str]


@dataclass(frozen=True)
class Distance:
    """How far a budget's sum is within or past one of its limits."""

    end: End
    limit: PriceLimit
    past: bool
    by: Decimal  # the distance from the limit, never below zero


@dataclass(frozen=True)
class BudgetSum:
    """A budget's sum for one combination, and how far it is from each of its limits."""

    covers: Covers  # what the budget covers, which names it
    sum: Money
    ends: tuple[Distance, ...]  # the highest total first, where the budget has one


@dataclass(frozen=True)
class Priced:
    """A combination open to being shown, with its sums."""

    choices: tuple[Choice, ...]  # one per item, in the order of the items' numbers
    codes: tuple[str, ...]  # the fares' codes, in the same order
    total: Money
    budgets: tuple[BudgetSum, ...]  # in the order of the budgets

    def broken_limits(self) -> list[BrokenLimit]:
        """Every soft limit passed, with how far: the option's `broken_limits`."""
        return [
            BrokenLimit(
                covers=sums.covers,
                end=distance.end,
                limit=distance.limit.amount,
                by=Money(amount=distance.by, currency=distance.limit.amount.currency),
            )
            for sums in self.budgets
            for distance in sums.ends
            if distance.past and not distance.limit.firm
        ]


@dataclass(frozen=True)
class Unpriced:
    """A combination not open to being shown, with every reason."""

    reasons: tuple[str, ...]


def alternative_code(item: int, alternative: int) -> str:
    """The code of an alternative, from its item's number and its place from 0."""
    return f"{item}-{alternative + 1:02d}"


def fare_code(item: int, alternative: int, fare: int) -> str:
    """The code of a fare: its alternative's code and a letter for its place, from 0."""
    return f"{alternative_code(item, alternative)}{LETTERS[fare]}"


def choice_of(code: str) -> Choice | None:
    """The fare named by a code, by its places from 0, or None for a code of no such form."""
    found = FARE_CODE.fullmatch(code.strip())
    if found is None:
        return None
    item, alternative, letter = found.groups()
    return Choice(int(item), int(alternative) - 1, LETTERS.index(letter))


def fare_offers(fare: Fare) -> tuple[Offer, ...]:
    """A fare's supplier offers: one for each ticket of flights, or the stay's; none for a fare
    planned without a quote. A stay's backup is another stay, reserved only when this one
    cannot be."""
    if fare.kind == "flights":
        return tuple(ticket.offer for ticket in fare.tickets if ticket.offer is not None)
    return () if fare.offer is None else (fare.offer,)


def offer_ids(fare: Fare) -> tuple[str, ...]:
    """The supplier offer ids of a fare, which name it across plans."""
    return tuple(offer.offer_id for offer in fare_offers(fare))


def fare_key(ids: Sequence[str], code: str) -> FareKey:
    """A fare as the rejected options know it: by its supplier offer ids, which stay the same
    when its item is planned again; and a fare planned without a quote, holding none, by its
    code, the place of the fare in its plan. Never by an empty set of ids, shared by every
    fare planned without a quote."""
    return (tuple(ids), None) if ids else ((), code)


def price(
    codes: Sequence[str],
    *,
    requirements: TripRequirements,
    plans: Mapping[int, Sequence[Alternative]],
    on_offer: Mapping[int, Collection[Place]],
    rejected: Rejected,
    shown: Mapping[int, Collection[Place]] | None = None,
) -> Priced | Unpriced:
    """One combination priced, or every reason why it cannot be shown. Past a code of no fare
    among `on_offer`, or of a fare on offer but not among `shown` where `shown` is given, or an
    item named twice or not at all, nothing more is read, since the combination is not
    whole."""
    reasons = []
    chosen: dict[int, list[Choice]] = {}
    for code in codes:
        choice = choice_of(code)
        if choice is not None:
            chosen.setdefault(choice.item, []).append(choice)
        place = None if choice is None else (choice.alternative, choice.fare)
        if choice is None or place not in on_offer.get(choice.item, ()):
            reasons.append(f"{code} {NOT_ON_OFFER}")
        elif shown is not None and place not in shown.get(choice.item, ()):
            reasons.append(f"{code} {NOT_SHOWN}")
    named = Counter({item: len(choices) for item, choices in chosen.items()})
    for item in sorted(item.item for item in requirements.items):
        if not named[item]:
            reasons.append(f"item {item} is not named: add one fare for it")
        elif named[item] > 1:
            reasons.append(f"item {item} is named more than once: keep one fare for it")
    if reasons:
        return Unpriced(tuple(reasons))
    choices = tuple(chosen[item][0] for item in sorted(chosen))
    fares = {c.item: plans[c.item][c.alternative].fares[c.fare] for c in choices}
    days = {c.item: days_of(plans[c.item][c.alternative].offered) for c in choices}
    lining_up = problems(requirements, links(requirements), days)
    reasons += [f"the dates do not line up: {why}" for why in lining_up]
    sums = tuple(_sums(requirements, fares))
    for budget, sums_of in zip(requirements.budgets, sums, strict=True):
        for distance in sums_of.ends:
            if distance.past and distance.limit.firm:
                reasons.append(_firm_passed(budget, sums_of, distance))
    codes = tuple(fare_code(c.item, c.alternative, c.fare) for c in choices)
    keys = tuple(
        fare_key(offer_ids(fares[c.item]), code) for c, code in zip(choices, codes, strict=True)
    )
    reason = rejected.get(keys)
    if reason is not None:
        reasons.append(f"the parties rejected this, so choose another combination: {reason}")
    if reasons:
        return Unpriced(tuple(reasons))
    total = sum(fare.total.amount for fare in fares.values())
    currency = next(iter(fares.values())).total.currency
    return Priced(
        choices=choices,
        codes=codes,
        total=Money(amount=total, currency=currency),
        budgets=sums,
    )


def _sums(requirements: TripRequirements, fares: Mapping[int, Fare]) -> Iterator[BudgetSum]:
    """Each budget's sum, in the order of the budgets, a budget in the currency of its ends."""
    for budget in requirements.budgets:
        amounts = (fares[item].total.amount for item in covered(budget, requirements))
        total = sum(amounts, Decimal(0))
        limit = budget.at_most or budget.at_least
        ends = []
        if budget.at_most is not None:
            over = total - budget.at_most.amount.amount
            ends.append(Distance("at_most", budget.at_most, over > 0, abs(over)))
        if budget.at_least is not None:
            under = budget.at_least.amount.amount - total
            ends.append(Distance("at_least", budget.at_least, under > 0, abs(under)))
        currency = limit.amount.currency
        yield BudgetSum(budget.covers, Money(amount=total, currency=currency), tuple(ends))


def _firm_passed(budget: Budget, sums: BudgetSum, distance: Distance) -> str:
    """A firm limit passed: the budget by what it covers, the limit, the sum, and the
    difference."""
    currency = distance.limit.amount.currency
    end, side = ("highest", "above") if distance.end == "at_most" else ("lowest", "below")
    return (
        f"the budget on {budget_name(budget.covers)} sums to "
        f"{money_words(sums.sum.amount, currency)}, {money_words(distance.by, currency)} {side} "
        f"its firm {end} total of {money_words(distance.limit.amount.amount, currency)}"
    )
