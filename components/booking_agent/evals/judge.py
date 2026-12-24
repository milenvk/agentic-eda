"""The judge of Booking's evaluation: every set of a case's checks met by some valid combination.

A case states the parties' wishes as checks by code, each of one of three kinds, so that the
most checks met by one trip is found exactly:

- a test of one item's chosen fare (`ItemTest`), such as a quiet hotel in Madrid;
- a wish over several items (`Wish`), which holds when each named item's fare passes its test,
  such as every flight of Anna's nonstop;
- a soft limit (`SoftLimit`): a budget's end, met when the budget's sum keeps within it. The
  budget is known by its key (`coverage`): what it covers, however the requirements order it.

A firm limit is no check: a combination passing one is not valid, as the Trip judges it. A
test reads what is offered and the fare chosen, so the same check judges a combination of the
plans and an option of a proposal alike (`met`).

The judge builds the combinations item by item, in the order and with the lining up of dates
of the agent's own build (`combinations.py`), and keeps the set of checks met so far as one
more part of a partial's state. A check of an item still to come counts as met, so a wish over
several items holds while one of its items is still to come. A partial is dropped only for
another with the same dates at every link still open, a set of checks met holding its own, and
no worse a subtotal of every budget still open: lower where the budget has a highest total
alone, higher where it has a lowest total alone, and equal where it has both. A whole
combination extending the partial dropped meets no check missed by the same extension of the
other, so the largest sets of checks met are all kept. The judge answers with those sets:
each met by a valid combination, and none held within another.

From them, a case's right answer (an option meeting as many checks as the largest set), and
the smallest sets of checks given up by a valid trip (each the checks outside one largest set). A
build past its limits raises `NotJudged`: such a case is reported as not judged.

On a trip approved earlier and changed since, the first option is judged in two steps
(`closeness`, `closest`): first the wishes, then the nearness to the option approved. The checks
of the wishes are every check but a `Keep`, which states a pick of the earlier choice kept and
nothing asked by the parties. Among the valid combinations meeting the most of them, the right
ones keep the flights or the hotel of the most items of the earlier choice (`same_thing`), and
among those the terms of the most items (`same_terms`). A total is no part of it. Both facts are
read here from the fields of a pick and its fare, sharing no code with the agent's own answers.
"""

import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import get_args

from booking_agent.combinations import Limits, _Trip  # the agent's own build, read here
from booking_agent.requirements import Coverage, Limit, budget_on, covered, coverage
from travel_agency.events.booking import TripRequirements
from travel_agency.events.planning import Alternative, Fare

# The judge's limits: those of the agent's build, with a longer time, since no customer waits.
LIMITS = Limits(partials=200_000, seconds=60.0)

# A test's input: what is offered (the flights or the stay), and the fare chosen of it.
FareTest = Callable[[object, Fare], bool]


@dataclass(frozen=True)
class ItemTest:
    """A test of one item's chosen fare. `said` holds the words naming it in an option's
    `gives_up`, as a regular expression read with no regard to case; `parties` holds the names
    of the parties holding the wish, none for a wish judged across the trip; `reference` names
    its reference wish in force by id, or None for an earlier pick or rejection check."""

    name: str
    item: int
    test: FareTest = field(compare=False)
    said: str = ""
    parties: tuple[str, ...] = ()
    reference: str | None = None

    @property
    def tests(self) -> dict[int, FareTest]:
        return {self.item: self.test}


@dataclass(frozen=True)
class Keep(ItemTest):
    """A pick of the earlier choice kept, on a reopened trip: the fare approved, or, where that
    fare is gone, its flights or its hotel. It is reported apart from the wishes, with no words
    naming it in `gives_up`, and is no wish in the verdict of the first option (`closest`)."""


@dataclass(frozen=True)
class Wish:
    """A wish over several items: it holds when each named item's fare passes its test. `said`,
    `parties` and `reference` are as for `ItemTest`."""

    name: str
    tests: Mapping[int, FareTest] = field(compare=False)
    said: str = ""
    parties: tuple[str, ...] = ()
    reference: str | None = None


@dataclass(frozen=True)
class SoftLimit:
    """A soft end of a budget, the budget known by its key (`coverage`): met when its sum
    keeps within."""

    name: str
    coverage: Coverage
    end: Limit

    def __post_init__(self):
        if self.end not in get_args(Limit):
            raise ValueError(f"a budget has no end {self.end!r}")


Check = ItemTest | Wish | SoftLimit


class NotJudged(RuntimeError):
    """The judge's build passed one of its limits."""


@dataclass(frozen=True)
class Judged:
    """The largest sets of checks met by valid combinations, each by the checks' places."""

    checks: tuple[Check, ...]
    sets: set[frozenset[int]]

    @property
    def valid(self) -> bool:
        """Whether a valid combination exists."""
        return bool(self.sets)

    @property
    def best(self) -> int:
        """The most checks met by a valid combination; -1 where none is valid."""
        return max((len(found) for found in self.sets), default=-1)

    def given_up(self) -> set[frozenset[int]]:
        """The smallest sets of checks a valid trip gives up: each the checks outside one of
        the largest sets met."""
        every = frozenset(range(len(self.checks)))
        return {every - found for found in self.sets}


def largest(sets: Iterable[frozenset[int]]) -> set[frozenset[int]]:
    """The sets held within no other set given."""
    found = set(sets)
    return {one for one in found if not any(one < other for other in found)}


def met(
    requirements: TripRequirements,
    checks: Sequence[Check],
    picks: Mapping[int, tuple[object, Fare]],
) -> frozenset[int]:
    """The checks met by one whole choice: for each item, what is offered and the fare chosen."""
    found = set()
    for place, check in enumerate(checks):
        if isinstance(check, SoftLimit):
            budget = budget_on(requirements, check.coverage)
            total = sum(
                (picks[item][1].total.amount for item in covered(budget, requirements)),
                Decimal(0),
            )
            if _within(getattr(budget, check.end).amount.amount, check.end, total):
                found.add(place)
        elif all(test(*picks[item]) for item, test in check.tests.items()):
            found.add(place)
    return frozenset(found)


def _within(limit: Decimal, end: str, total: Decimal) -> bool:
    return total <= limit if end == "at_most" else total >= limit


@dataclass(frozen=True, slots=True)
class _Partial:
    met: int  # the checks met so far, as bits by their places
    subtotals: tuple[int, ...]  # each budget's sum so far, in cents
    chosen: tuple  # the agent's build's options, one per item placed, in the build's order


@dataclass(frozen=True)
class _Budget:
    """A budget as the judge reads it: its ends in cents, with their firmness, and the steps
    of the build placing its items."""

    at_most: int | None
    at_least: int | None
    firm_most: bool
    firm_least: bool
    steps: list[int]

    def open_after(self, step: int) -> bool:
        return bool(self.steps) and self.steps[0] <= step < self.steps[-1]


def judge(
    requirements: TripRequirements,
    plans: Mapping[int, Sequence[Alternative]],
    checks: Sequence[Check],
    *,
    limits: Limits | None = LIMITS,
) -> Judged:
    """The largest sets of checks met by valid combinations of the plans. Raises `NotJudged`
    past a limit; with no limits, the build has none."""
    trip = _Trip(requirements, plans, None)
    clock = limits.clock if limits is not None else time.monotonic
    started = clock()
    budgets = [_budget(budget, trip, requirements) for budget in requirements.budgets]
    keys = [coverage(budget.covers) for budget in requirements.budgets]
    soft = {
        place: (keys.index(check.coverage), check.end)
        for place, check in enumerate(checks)
        if isinstance(check, SoftLimit)
    }
    start = (1 << len(checks)) - 1  # every check met while nothing is placed
    for slot, budget in enumerate(budgets):  # a budget covering no item sums to nothing
        if not budget.steps:
            start = _closed(start, slot, 0, budget, soft)
            if start is None:
                return Judged(tuple(checks), set())
    kept: list[_Partial] = [_Partial(start, (0,) * len(budgets), ())]
    for step, item in enumerate(trip.order):
        at = trip.steps[step]
        tested = [
            (place, check.tests[item.item])
            for place, check in enumerate(checks)
            if not isinstance(check, SoftLimit) and item.item in check.tests
        ]
        options = []
        for option in trip.options[step]:
            choice = option.choice
            alternative = plans[choice.item][choice.alternative]
            fare = alternative.fares[choice.fare]
            failed = 0
            for place, test in tested:
                if not test(alternative.offered, fare):
                    failed |= 1 << place
            options.append((option, failed))
        covering = [slot for slot, budget in enumerate(budgets) if step in budget.steps]
        closing = [slot for slot in covering if budgets[slot].steps[-1] == step]
        one_sided, two_sided = [], []
        for slot, budget in enumerate(budgets):
            if budget.open_after(step):
                if budget.at_most is not None and budget.at_least is not None:
                    two_sided.append(slot)
                elif budget.at_most is not None:
                    one_sided.append((slot, 1))
                elif budget.at_least is not None:
                    one_sided.append((slot, -1))
        grouped: dict[tuple, list[_Partial]] = {}
        count = 0
        for partial in kept:
            for option, failed in options:
                subtotals = list(partial.subtotals)
                beyond = False
                for slot in covering:
                    subtotals[slot] += option.cents
                    budget = budgets[slot]
                    if budget.firm_most and subtotals[slot] > budget.at_most:
                        beyond = True  # past a firm highest total, now and after
                if beyond:
                    continue
                chosen = partial.chosen + (option,)
                if any(trip._apart(chosen, check) for check in at.checks):
                    continue
                bits = partial.met & ~failed
                for slot in closing:
                    bits = _closed(bits, slot, subtotals[slot], budgets[slot], soft)
                    if bits is None:
                        break
                if bits is None:
                    continue
                new = _Partial(bits, tuple(subtotals), chosen)
                days = tuple(
                    chosen[placed].days if journey is None else chosen[placed].days[journey]
                    for placed, journey in at.held
                )
                key = days + tuple(subtotals[slot] for slot in two_sided)
                rivals = grouped.setdefault(key, [])
                count += _keep(new, rivals, one_sided)
                if limits is not None:
                    if count > limits.partials:
                        raise NotJudged(f"more than {limits.partials} partial combinations kept")
                    if clock() - started > limits.seconds:
                        raise NotJudged(f"more than {limits.seconds} seconds")
        kept = [partial for rivals in grouped.values() for partial in rivals]
    return Judged(tuple(checks), largest(_as_set(partial.met) for partial in kept))


# --- a first option on a reopened trip: the wishes, then the earlier choice kept


@dataclass(frozen=True, order=True)
class Closeness:
    """The measure of one combination against the earlier choice, compared field by field in this
    order: the checks of the wishes met, the items keeping their flights or their hotel, and the
    items keeping their terms."""

    wishes: int
    things: int
    terms: int


def same_thing(earlier: tuple[object, Fare]) -> FareTest:
    """The flights or the hotel of an earlier pick, at any fare: the same flight numbers on the
    same days for every journey, or the same hotel on the same dates with the same rooms."""
    thing = _thing(earlier[0])
    return lambda offered, fare: _thing(offered) == thing


def same_terms(earlier: tuple[object, Fare]) -> FareTest:
    """The terms of an earlier pick, on whatever flights or hotel: for each journey the fare
    conditions of its ticket, or the stay's rate plan."""
    terms = _terms(earlier[1])
    return lambda offered, fare: _terms(fare) == terms


def _thing(offered) -> tuple:
    if offered.kind == "flights":
        return tuple(
            tuple((s.carrier, s.number, s.departs.date()) for s in journey.segments)
            for journey in offered.journeys
        )
    return offered.hotel, offered.check_in, offered.check_out, offered.rooms


def _terms(fare: Fare) -> dict[int, str] | str:
    if fare.kind == "flights":
        return {n: ticket.fare_conditions for ticket in fare.tickets for n in ticket.journeys}
    return fare.rate_plan


def closeness(
    requirements: TripRequirements,
    checks: Sequence[Check],
    earlier: Mapping[int, tuple[object, Fare]],
    picks: Mapping[int, tuple[object, Fare]],
) -> Closeness:
    """The measure of one whole choice, `earlier` and `picks` holding for each item what is
    offered and the fare."""
    measured = _measured(requirements, checks, earlier)
    return _closeness(measured, met(requirements, [check for _, check in measured], picks))


def closest(
    requirements: TripRequirements,
    plans: Mapping[int, Sequence[Alternative]],
    checks: Sequence[Check],
    earlier: Mapping[int, tuple[object, Fare]],
    *,
    limits: Limits | None = LIMITS,
) -> Closeness | None:
    """The measure of the right first options: the greatest of any valid combination, None where
    none is valid. An option is right when its own measure (`closeness`) equals it. Raises
    `NotJudged` past a limit.

    The largest sets of checks met are enough to find it, since a set holding another measures no
    less in any of the three counts."""
    measured = _measured(requirements, checks, earlier)
    judged = judge(requirements, plans, [check for _, check in measured], limits=limits)
    return max((_closeness(measured, found) for found in judged.sets), default=None)


def _measured(
    requirements: TripRequirements,
    checks: Sequence[Check],
    earlier: Mapping[int, tuple[object, Fare]],
) -> list[tuple[str, Check]]:
    """The checks counted, each beside the field of `Closeness` counting it: those of the
    wishes, and for each item of the earlier choice still in the trip its thing and its terms."""
    kept = sorted({item.item for item in requirements.items} & set(earlier))
    return [
        *(("wishes", check) for check in checks if not isinstance(check, Keep)),
        *(("things", ItemTest(f"thing {n}", n, same_thing(earlier[n]))) for n in kept),
        *(("terms", ItemTest(f"terms {n}", n, same_terms(earlier[n]))) for n in kept),
    ]


def _closeness(measured: Sequence[tuple[str, Check]], found: frozenset[int]) -> Closeness:
    counts = Counter(measured[place][0] for place in found)
    return Closeness(counts["wishes"], counts["things"], counts["terms"])


def _budget(budget, trip: _Trip, requirements: TripRequirements) -> _Budget:
    def cents(limit) -> int | None:
        return None if limit is None else int(limit.amount.amount * 100)

    return _Budget(
        at_most=cents(budget.at_most),
        at_least=cents(budget.at_least),
        firm_most=budget.at_most is not None and budget.at_most.firm,
        firm_least=budget.at_least is not None and budget.at_least.firm,
        steps=sorted(trip.step_of[number] for number in covered(budget, requirements)),
    )


def _closed(
    bits: int, slot: int, subtotal: int, budget: _Budget, soft: Mapping[int, tuple[int, str]]
) -> int | None:
    """The checks met once a budget's sum is whole: None where it passes a firm end, and
    otherwise without each soft end of it passed. `soft` holds each soft limit's budget, by its
    slot among the budgets, and its end, under the check's place."""
    if budget.firm_least and subtotal < budget.at_least:
        return None
    if budget.firm_most and subtotal > budget.at_most:
        return None
    for place, (of, end) in soft.items():
        if of != slot:
            continue
        limit = budget.at_most if end == "at_most" else budget.at_least
        passed = subtotal > limit if end == "at_most" else subtotal < limit
        if passed:
            bits &= ~(1 << place)
    return bits


def _keep(new: _Partial, rivals: list[_Partial], one_sided: list[tuple[int, int]]) -> int:
    """Keeps `new` among the partials sharing its key unless one of them beats it, and drops
    those beaten by it. Returns the change in the number kept."""
    for rival in rivals:
        if _beats(rival, new, one_sided):
            return 0
    before = len(rivals)
    rivals[:] = [rival for rival in rivals if not _beats(new, rival, one_sided)]
    rivals.append(new)
    return len(rivals) - before


def _beats(one: _Partial, other: _Partial, one_sided: list[tuple[int, int]]) -> bool:
    """Whether every whole combination extending `other` meets no check missed by the
    same extension of `one`. Of two partials alike, the one kept first stays."""
    if other.met & ~one.met:
        return False
    return all(
        direction * one.subtotals[slot] <= direction * other.subtotals[slot]
        for slot, direction in one_sided
    )


def _as_set(bits: int) -> frozenset[int]:
    return frozenset(place for place in range(bits.bit_length()) if bits >> place & 1)
