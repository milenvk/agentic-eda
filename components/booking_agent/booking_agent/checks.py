"""The checks of a request: the rules for the requirements of a trip, read from the
requirements alone.

`open` and `change` answer requirements breaking a rule with every reason, for the customer to
read, and every suggestion listed by code is checked by the same rules before it is listed
(`check` is the `check` of `requirements.suggestions`). The rules reading the trip's history
(a first request numbered from 1; a number once given never given again) are the Trip's own.

Items that do not touch are not checked against each other: only a stay and the journeys
linked to it are lined up (`timeline.py`), and that is done on each combination, not here.
"""

from collections import Counter
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from itertools import pairwise

from travel_agency.events.booking import Budget, TripItem, TripRequirements
from travel_agency.events.planning import PriceLimit

from .requirements import MAX_WINDOW, budget_name, covered, coverage
from .timeline import DAY, Ambiguous, links, own_window, window

ENDS = (("arriving", "check-in"), ("leaving", "check-out"))


def problems(requirements: TripRequirements, *, today: date) -> list[str]:
    """Every rule broken by the requirements, each as a reason for the customer to read. Empty
    when they break none. Past a fault of numbering the other rules are not read, since they
    find the parties and items by their numbers."""
    found = list(_numbering(requirements))
    if found:
        return found
    for item in requirements.items:
        found += _flights(item, today) if item.wanted.kind == "flights" else _stay(item, today)
    found += _links(requirements)
    found += _budgets(requirements)
    return found


def check(requirements: TripRequirements, *, today: date) -> str | None:
    """None when the requirements pass every rule, otherwise the reasons, in one text."""
    found = problems(requirements, today=today)
    return "; ".join(found) if found else None


def _numbering(requirements: TripRequirements) -> Iterator[str]:
    parties = Counter(party.party for party in requirements.parties)
    items = Counter(item.item for item in requirements.items)
    yield from (f"party {n} is numbered twice" for n, times in parties.items() if times > 1)
    yield from (f"item {n} is numbered twice" for n, times in items.items() if times > 1)
    for item in requirements.items:
        named = Counter(part.party for part in item.parties)
        for party, times in named.items():
            if party not in parties:
                yield f"item {item.item} is for party {party}, absent from the trip"
            elif times > 1:
                yield f"item {item.item} names party {party} twice"


def _flights(item: TripItem, today: date) -> Iterator[str]:
    for part in item.parties:
        if part.from_date is not None or part.to_date is not None:
            yield (
                f"item {item.item} states dates of its own for party {part.party}: flights take "
                f"no dates of a party's own"
            )
    journeys = item.wanted.journeys
    for place, journey in enumerate(journeys, 1):
        named = f"journey {place} of item {item.item}"
        first, _ = window(journey)
        if first <= today:
            yield f"{named} may depart on {first}, not after today"
        if (journey.days_before or 0) > MAX_WINDOW:
            yield f"{named} may move {journey.days_before} days earlier, more than {MAX_WINDOW}"
        if (journey.days_after or 0) > MAX_WINDOW:
            yield f"{named} may move {journey.days_after} days later, more than {MAX_WINDOW}"
    for place, (earlier, later) in enumerate(pairwise(journeys), 2):
        if later.departure_date < earlier.departure_date:
            yield f"journey {place} of item {item.item} departs before journey {place - 1}"


def _stay(item: TripItem, today: date) -> Iterator[str]:
    wanted, named = item.wanted, f"stay {item.item}"
    if not wanted.check_in < wanted.check_out:
        yield (
            f"{named} checks out on {wanted.check_out}, not after it checks in on {wanted.check_in}"
        )
    first, _ = own_window(wanted, "arriving")
    if first <= today:
        yield f"{named} may check in on {first}, not after today"
    for end, said in ENDS:
        yield from _own_range(item, end, said)
    for part in item.parties:
        yield from _nights(item, part.party, part.from_date, part.to_date)


def _own_range(item: TripItem, end: str, said: str) -> Iterator[str]:
    """A stay's own range at one end: each field within three days of the day asked for, on
    its own side of it."""
    wanted = item.wanted
    asked = wanted.check_in if end == "arriving" else wanted.check_out
    field = "check_in" if end == "arriving" else "check_out"
    earliest, latest = getattr(wanted, f"earliest_{field}"), getattr(wanted, f"latest_{field}")
    if earliest is not None and not asked - MAX_WINDOW * DAY <= earliest <= asked:
        yield (
            f"stay {item.item}'s earliest {said}, {earliest}, is not within {MAX_WINDOW} days "
            f"before its {said}, {asked}"
        )
    if latest is not None and not asked <= latest <= asked + MAX_WINDOW * DAY:
        yield (
            f"stay {item.item}'s latest {said}, {latest}, is not within {MAX_WINDOW} days "
            f"after its {said}, {asked}"
        )


def _nights(item: TripItem, party: int, first: date | None, end: date | None) -> Iterator[str]:
    """A party's own dates in a stay: inside the stay's, with a night between them."""
    check_in, check_out = item.wanted.check_in, item.wanted.check_out
    if first is not None and not check_in <= first < check_out:
        yield (
            f"party {party}'s first night in stay {item.item}, {first}, is outside the stay's dates"
        )
    if end is not None and not check_in < end <= check_out:
        yield (
            f"party {party}'s last night in stay {item.item} ends on {end}, outside the stay's "
            f"dates"
        )
    if first is not None and end is not None and not first < end:
        yield f"party {party} has no night in stay {item.item}, from {first} to {end}"


def _links(requirements: TripRequirements) -> list[str]:
    """No two journeys able to be one stay's arriving one (or leaving one), and no range of a
    stay's own at an end linked to its journeys, since its days there come from them."""
    try:
        found = links(requirements)
    except Ambiguous as ambiguous:
        return [str(ambiguous)]
    reasons = []
    for item in requirements.items:
        if item.wanted.kind != "stay":
            continue
        linked = {link.end for link in found if link.stay == item.item}
        for end, said in ENDS:
            field = "check_in" if end == "arriving" else "check_out"
            stated = (getattr(item.wanted, f"{side}_{field}") for side in ("earliest", "latest"))
            if end in linked and any(day is not None for day in stated):
                reasons.append(
                    f"stay {item.item} is linked to its journeys at {said}, so it states no "
                    f"range of its own there"
                )
    return reasons


def _budgets(requirements: TripRequirements) -> list[str]:
    """The rules on budgets, each budget named by what it covers (`budget_name`): a trip holds
    no two budgets on one key (`coverage`) and no two on the same items of the trip, so that
    a name and a key each name one budget."""
    reasons = []
    numbers = {item.item for item in requirements.items}
    covering = [set(covered(budget, requirements)) for budget in requirements.budgets]
    keys = [coverage(budget.covers) for budget in requirements.budgets]
    for place, budget in enumerate(requirements.budgets):
        named = f"the budget on {budget_name(budget.covers)}"
        if budget.covers.kind == "items":
            for absent in sorted(set(budget.covers.items) - numbers):
                reasons.append(f"{named} names item {absent}, absent from the trip")
        if not covering[place]:
            reasons.append(f"{named} covers no item of the trip")
        reasons += _ends(budget)
    for first, second in _pairs(len(requirements.budgets)):
        one, other = (budget_name(requirements.budgets[n].covers) for n in (first, second))
        if keys[first] == keys[second]:
            reasons.append(f"the trip holds more than one budget on {one}")
        elif covering[first] and covering[first] == covering[second]:
            items = _numbers(sorted(covering[first]))
            reasons.append(
                f"the budget on {one} and the budget on {other} cover the same items: {items}"
            )
    for part, budget in enumerate(requirements.budgets):
        for whole, other in enumerate(requirements.budgets):
            if part != whole and covering[part] and covering[part] <= covering[whole]:
                reason = _part_above_whole(budget, other)
                if reason is not None:
                    reasons.append(reason)
    return list(dict.fromkeys(reasons))  # budgets of one key break a rule in one reason


def _ends(budget: Budget) -> list[str]:
    least, most = budget.at_least, budget.at_most
    name = budget_name(budget.covers)
    if least is None and most is None:
        return [f"the budget on {name} states neither a highest nor a lowest total"]
    reasons = [
        f"the {end} total of {name}, {_money(limit)}, is not above zero"
        for end, limit in (("lowest", least), ("highest", most))
        if limit is not None and limit.amount.amount <= 0
    ]
    if least is not None and most is not None:
        lowest, highest = least.amount.currency, most.amount.currency
        if lowest != highest:
            reasons.append(
                f"the budget on {name} states its ends in two currencies, {lowest} and {highest}"
            )
        elif least.amount.amount > most.amount.amount:
            reasons.append(
                f"the lowest total of {name}, {_money(least)}, is above its highest total, "
                f"{_money(most)}"
            )
    return reasons


def _part_above_whole(budget: Budget, other: Budget) -> str | None:
    """A part may not be asked to cost more than the whole may cost. Ends in two currencies
    are not compared."""
    least, most = budget.at_least, other.at_most
    if least is None or most is None or least.amount.currency != most.amount.currency:
        return None
    if least.amount.amount <= most.amount.amount:
        return None
    whole = budget_name(other.covers)
    return (
        f"the lowest total of {budget_name(budget.covers)}, {_money(least)}, is above the "
        f"highest total of {whole}, {_money(most)}, and the budget on {whole} covers all of its "
        f"items"
    )


def _pairs(count: int) -> Iterator[tuple[int, int]]:
    return ((first, second) for first in range(count) for second in range(first + 1, count))


def _numbers(items: list[int]) -> str:
    if len(items) == 1:
        return f"item {items[0]}"
    return "items " + ", ".join(str(n) for n in items[:-1]) + f" and {items[-1]}"


def _money(limit: PriceLimit) -> str:
    amount: Decimal = limit.amount.amount
    return f"{amount:,.2f} {limit.amount.currency}"
