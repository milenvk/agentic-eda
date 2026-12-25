"""The judge of Booking's evaluation: every set of a case's checks met by some valid combination.

A case states the parties' wishes as checks by code, each of one of four kinds, so that the
most checks met by one trip is found exactly:

- a test of one item's chosen fare (`ItemTest`), such as a quiet hotel in Madrid;
- a wish over several items (`Wish`), which holds when each named item's fare passes its test,
  such as every flight of Anna's nonstop;
- a wish on items taken together (`Together`), told by no item alone, such as the hours between
  the landing of one ticket and the departure of another: one fact is read from each item's fare,
  and the wish holds or not on the facts together;
- a soft limit (`SoftLimit`): a budget's end, met when the budget's sum keeps within it. The
  budget is known by its key (`coverage`): what it covers, however the requirements order it.

A firm limit is no check: a combination passing one is not valid, as the Trip judges it. A
test reads what is offered and the fare chosen, so the same check judges a combination of the
plans and an option of a proposal alike (`met`).

The judge builds the combinations item by item, in the order and with the lining up of dates
of the agent's own build (`combinations.py`), and keeps the set of checks met so far as one
more part of a partial's state. A check of an item still to come counts as met, so a wish over
several items holds while one of its items is still to come. A partial is dropped only for
another with the same dates at every link still open, the same facts read for every wish on items
together with an item still to come, a set of checks met holding its own, and no worse a subtotal
of every budget still open: lower where the budget has a highest total alone, higher where it has
a lowest total alone, and equal where it has both. A whole combination extending the partial
dropped meets no check missed by the same extension of the other, so the largest sets of checks
met are all kept. The judge answers with those sets: each met by a valid combination, and none
held within another.

From them, a case's right answer (an option meeting as many checks as the largest set), and
the smallest sets of checks given up by a valid trip (each the checks outside one largest set). A
build past its limits raises `NotJudged`: such a case is reported as not judged.

On a trip approved earlier and changed since, the first option is judged in two steps
(`closeness`, `closest`): first the wishes, then the nearness to the option approved. The checks
of the wishes are every check but a `Keep`, which states a pick of the earlier choice kept and
nothing asked by the parties. Among the valid combinations meeting the most of them, the right
ones keep the most units of the earlier choice exactly as approved (`things`), among those the most
on whatever days and with whatever rooms (`things_on_any_days`), and among those the terms of the
most items (`same_terms`). A unit is one journey of a flights item, or one stay (`Unit`): with the
flight home replaced, the flight out still counts as kept, so a ticket keeping it comes before a
cheaper one replacing both. A journey is compared with the journey of the same number in the same
item of the earlier choice, and one with no such counterpart counts for nothing. The terms are
counted by item, whole or not at all: a customer free to change one flight of a ticket out and home
has little of what was approved, so a ticket flexible on one of its flights counts as a ticket
flexible on neither. The second count holds the units of the first too, and is taken only where the
parties changed the dates or the rooms of the trip since the approval (`dates_or_rooms_changed`):
the hotel approved with a night added comes before another hotel. Where they changed neither, it is
0 for every combination, since a pick merely sold out is not to be moved to another day unasked. A
total is no part of the verdict. Each fact is read here from the fields of the requirements, of a
pick and of its fare, sharing no code with the agent's own answers.

The parties may have approved a pick knowing that it fails one of their wishes. The rule for such
a wish, in full: on an item whose earlier pick failed it, the wish counts as met by a combination
keeping that pick's flights or hotel (on whatever days and with whatever rooms, where the parties
changed the dates or the rooms of the trip since; exactly as approved, where not), if the wish is
settled for the item (`settled`), and counts as any wish everywhere else (`as_approved`). A wish
is settled for an item where it was in force when the pick was approved, and nothing said since
raises it again: two facts of the case, neither read from words. So:

- an option keeping the pick and one meeting the wish by another count the same on the wish, and
  the nearness to the option approved puts the first before the second;
- the excuse is the item's alone: a wish over several items is still tested on the others, and a
  wish on items together is excused only while all their picks are kept;
- a pick replaced for another reason, such as a limit, is best replaced by one meeting the wish;
- a pick kept on other terms, its fare no longer offered, is excused as before; where its flights
  or hotel are gone, no combination keeps them, and the wish counts in full;
- a pick kept through a change of the trip's dates or rooms is excused as before: without it, the
  hotel approved with a night added would come after another one meeting the wish;
- a pick is a stay or a single journey, so it is kept whole or not at all. A pick of several
  journeys failing a wish settled is refused with an error: with one of its journeys kept and
  another replaced, the excuse holds only where the journey failing the wish is kept, and no field
  of a check tells which one that is;
- a wish raised again, a wish added since, and the words of a rejection count in full.

The parties may have approved an option passing a soft limit too, the limit shown as passed. Such
a limit, unchanged since, is settled (`SoftLimit.settled`), and counts as met by every
combination in this verdict alone: every other count reads it as it stands. A limit is unchanged
where the budget in force has the same coverage and end, the same amount, and is still soft. A
limit of another amount, or one added since, counts in full, and one made firm decides whether a
combination is valid.

The first step counts every wish and every soft limit alike, so a case of a reopened trip has
plans with a valid combination meeting them all: its right first option is then the same in any
order of them. A new case must not hold two shapes, each decided by the count alone: a wish raised
or added since the approval, met only by passing a soft limit not settled; and two such limits
kept together by no valid combination.
"""

import time
from collections import Counter
from collections.abc import Callable, Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
from decimal import Decimal
from typing import Literal, get_args

from booking_agent.combinations import Limits, _Trip  # the agent's own build, read here
from booking_agent.requirements import Coverage, Limit, budget_on, covered, coverage
from travel_agency.events.booking import TripItem, TripRequirements
from travel_agency.events.planning import Alternative, Fare

# The judge's limits: those of the agent's build, with a longer time, since no customer waits.
LIMITS = Limits(partials=200_000, seconds=60.0)

# A test's input: what is offered (the flights or the stay), and the fare chosen of it.
FareTest = Callable[[object, Fare], bool]

# A fact read from the same input.
Fact = Callable[[object, Fare], Hashable]

# A part of an option approved, kept or replaced alone: a journey of a flights item, by its number,
# or an item's stay.
Unit = int | Literal["stay"]


@dataclass(frozen=True)
class ItemTest:
    """A test of one item's chosen fare. `said` holds the words naming it in an option's
    `gives_up`, as a regular expression read with no regard to case; `parties` holds the names
    of the parties holding the wish, none for a wish judged across the trip; `reference` names
    its reference wish in force by id, or None for an earlier pick or rejection check; `settled`
    holds the items with the wish settled by the approval: it was in force when the parties
    approved the item's pick, and nothing said since raises it again."""

    name: str
    item: int
    test: FareTest = field(compare=False)
    said: str = ""
    parties: tuple[str, ...] = ()
    reference: str | None = None
    settled: frozenset[int] = frozenset()

    @property
    def tests(self) -> dict[int, FareTest]:
        return {self.item: self.test}

    @property
    def items(self) -> frozenset[int]:
        return frozenset({self.item})


@dataclass(frozen=True)
class Keep(ItemTest):
    """A pick of the earlier choice kept, on a reopened trip: the fare approved, or, where that
    fare is gone or its days are changed, its flights or its hotel. It is reported apart from the
    wishes, with no words naming it in `gives_up`, and is no wish in the verdict of the first
    option (`closest`)."""


@dataclass(frozen=True)
class Wish:
    """A wish over several items: it holds when each named item's fare passes its test. `said`,
    `parties`, `reference` and `settled` are as for `ItemTest`."""

    name: str
    tests: Mapping[int, FareTest] = field(compare=False)
    said: str = ""
    parties: tuple[str, ...] = ()
    reference: str | None = None
    settled: frozenset[int] = frozenset()

    @property
    def items(self) -> frozenset[int]:
        return frozenset(self.tests)


@dataclass(frozen=True)
class Together:
    """A wish on several items taken together, told by no item alone: `facts` reads one fact of
    each item's fare, as a value to be compared, and the wish holds when `holds` is true of the
    facts, by item. The other fields are as for `ItemTest`."""

    name: str
    facts: Mapping[int, Fact] = field(compare=False)
    holds: Callable[[Mapping[int, Hashable]], bool] = field(compare=False)
    said: str = ""
    parties: tuple[str, ...] = ()
    reference: str | None = None
    settled: frozenset[int] = frozenset()

    @property
    def items(self) -> frozenset[int]:
        return frozenset(self.facts)

    def met_by(self, picks: Mapping[int, tuple[object, Fare]]) -> bool:
        return self.holds({item: fact(*picks[item]) for item, fact in self.facts.items()})


@dataclass(frozen=True)
class SoftLimit:
    """A soft end of a budget, the budget known by its key (`coverage`): met when its sum
    keeps within. `settled` tells a limit passed by the option approved and unchanged since: the
    parties approved the option with the limit shown as passed, so it counts against no
    combination in the verdict of the first option (`closest`), and as any limit elsewhere."""

    name: str
    coverage: Coverage
    end: Limit
    settled: bool = False

    def __post_init__(self):
        if self.end not in get_args(Limit):
            raise ValueError(f"a budget has no end {self.end!r}")


Check = ItemTest | Wish | Together | SoftLimit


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
        elif isinstance(check, Together):
            if check.met_by(picks):
                found.add(place)
        elif all(test(*picks[item]) for item, test in check.tests.items()):
            found.add(place)
    return frozenset(found)


def failing(
    check: ItemTest | Wish | Together, picks: Mapping[int, tuple[object, Fare]]
) -> frozenset[int]:
    """The items failing a check missed by a whole choice: those whose fare fails its test, and
    every item of a wish on items taken together, told by no item alone."""
    if isinstance(check, Together):
        return check.items
    return frozenset(item for item, test in check.tests.items() if not test(*picks[item]))


def _within(limit: Decimal, end: str, total: Decimal) -> bool:
    return total <= limit if end == "at_most" else total >= limit


@dataclass(frozen=True, slots=True)
class _Partial:
    met: int  # the checks met so far, as bits by their places
    subtotals: tuple[int, ...]  # each budget's sum so far, in cents
    chosen: tuple  # the agent's build's options, one per item placed, in the build's order
    facts: tuple = ()  # each fact read for a wish on items together, by the wish's place and item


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
    together = {place: check for place, check in enumerate(checks) if isinstance(check, Together)}
    last = {place: max(trip.step_of[n] for n in check.items) for place, check in together.items()}
    kept: list[_Partial] = [_Partial(start, (0,) * len(budgets), ())]
    for step, item in enumerate(trip.order):
        at = trip.steps[step]
        tested = [
            (place, check.tests[item.item])
            for place, check in enumerate(checks)
            if not isinstance(check, SoftLimit | Together) and item.item in check.tests
        ]
        read = [(place, check) for place, check in together.items() if item.item in check.items]
        whole = [place for place, _ in read if last[place] == step]
        options = []
        for option in trip.options[step]:
            choice = option.choice
            alternative = plans[choice.item][choice.alternative]
            fare = alternative.fares[choice.fare]
            failed = 0
            for place, test in tested:
                if not test(alternative.offered, fare):
                    failed |= 1 << place
            facts = tuple(
                ((place, item.item), check.facts[item.item](alternative.offered, fare))
                for place, check in read
            )
            options.append((option, failed, facts))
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
            for option, failed, read_now in options:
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
                facts = partial.facts + read_now
                for place in whole:
                    found = {n: fact for (of, n), fact in facts if of == place}
                    if not together[place].holds(found):
                        bits &= ~(1 << place)
                if whole:
                    facts = tuple(each for each in facts if each[0][0] not in whole)
                for slot in closing:
                    bits = _closed(bits, slot, subtotals[slot], budgets[slot], soft)
                    if bits is None:
                        break
                if bits is None:
                    continue
                new = _Partial(bits, tuple(subtotals), chosen, facts)
                days = tuple(
                    chosen[placed].days if journey is None else chosen[placed].days[journey]
                    for placed, journey in at.held
                )
                key = days + tuple(subtotals[slot] for slot in two_sided) + facts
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
    order: the checks of the wishes met, the journeys and stays kept exactly as approved, those kept
    on whatever days and with whatever rooms (those kept exactly among them; 0 where the parties
    changed no date and no room since), and the items keeping their terms. A ticket out and home
    counts for up to two in the second and the third, and for one at most in the last."""

    wishes: int
    things: int
    things_on_any_days: int
    terms: int


def dates_or_rooms_changed(approved: TripRequirements, in_force: TripRequirements) -> bool:
    """Whether the parties changed the dates or the rooms of the trip since the approval: an item
    of both requirements asks for a journey on another day or in another window, for a stay on
    other nights or in another range of them, for one of its parties on other nights, or for another
    number of rooms. It is a fact of the whole trip, since a night added to a stay moves flights
    whose own request stands. An item added or removed is no such change, and neither is a wish, a
    budget, or a party joining or leaving an item, unless its rooms change with it."""
    before = {item.item: item for item in approved.items}
    return any(
        _dates_and_rooms(before[item.item]) != _dates_and_rooms(item)
        or _a_party_moved(before[item.item], item)
        for item in in_force.items
        if item.item in before and before[item.item].wanted.kind == item.wanted.kind
    )


def _a_party_moved(one: TripItem, other: TripItem) -> bool:
    """Whether a party of both items, two stays, is there on other nights: its own dates, or the
    stay's where it states none."""
    if one.wanted.kind != "stay":
        return False
    before, now = (
        {
            part.party: (
                part.from_date or item.wanted.check_in,
                part.to_date or item.wanted.check_out,
            )
            for part in item.parties
        }
        for item in (one, other)
    )
    return any(before[party] != now[party] for party in before.keys() & now.keys())


def _dates_and_rooms(item: TripItem) -> tuple:
    """The dates asked by an item, each window by its first and last day, and a stay's rooms: the
    same tuple for a value left out and for the value it stands for."""
    wanted = item.wanted
    if wanted.kind == "flights":
        return tuple(
            (j.departure_date, j.days_before or 0, j.days_after or 0) for j in wanted.journeys
        )
    return (
        wanted.check_in,
        wanted.check_out,
        wanted.earliest_check_in or wanted.check_in,
        wanted.latest_check_in or wanted.check_in,
        wanted.earliest_check_out or wanted.check_out,
        wanted.latest_check_out or wanted.check_out,
        wanted.rooms or len(item.parties),  # none stated: a room for each party
    )


def same_thing(earlier: tuple[object, Fare]) -> FareTest:
    """An earlier pick kept whole, at any fare: every journey as approved, or the stay
    (`things`)."""
    return _whole(things, earlier)


def same_on_any_days(earlier: tuple[object, Fare]) -> FareTest:
    """An earlier pick kept whole on whatever days and with whatever rooms, at any fare: every
    journey, or the stay (`things_on_any_days`)."""
    return _whole(things_on_any_days, earlier)


def same_terms(earlier: tuple[object, Fare]) -> FareTest:
    """The terms of an earlier pick, on whatever flights or hotel: for every journey the fare
    conditions of its ticket, or the stay's rate plan."""
    terms = _terms(earlier[1])
    return lambda offered, fare: _terms(fare) == terms


def _whole(read: Callable[[object, Fare], dict[Unit, Hashable]], earlier) -> FareTest:
    approved = read(*earlier)
    return lambda offered, fare: read(offered, fare) == approved


def unit_by_unit(
    read: Callable[[object, Fare], dict[Unit, Hashable]], earlier: tuple[object, Fare]
) -> dict[Unit, FareTest]:
    """For each unit of an earlier pick, a test of the same fact in the same unit of another:
    failed where the other has no such unit."""

    def same(unit: Unit, approved: Hashable) -> FareTest:
        return lambda offered, fare: read(offered, fare).get(unit) == approved

    return {unit: same(unit, approved) for unit, approved in read(*earlier).items()}


def things(offered, fare: Fare) -> dict[Unit, Hashable]:
    """The flights or the hotel of a pick, unit by unit: the carrier, the number and the day of
    every segment of each journey, or the hotel with its dates and its rooms."""
    if offered.kind == "flights":
        return {
            each.journey: tuple((s.carrier, s.number, s.departs.date()) for s in each.segments)
            for each in offered.journeys
        }
    return {"stay": (offered.hotel, offered.check_in, offered.check_out, offered.rooms)}


def things_on_any_days(offered, fare: Fare) -> dict[Unit, Hashable]:
    """The flights or the hotel of a pick, unit by unit, but for its days and its rooms: the carrier
    and the number of every segment of each journey, or the hotel and its city."""
    if offered.kind == "flights":
        return {
            each.journey: tuple((s.carrier, s.number) for s in each.segments)
            for each in offered.journeys
        }
    return {"stay": (offered.city, offered.hotel)}


def _terms(fare: Fare) -> dict[int, str] | str:
    if fare.kind == "flights":
        return {n: ticket.fare_conditions for ticket in fare.tickets for n in ticket.journeys}
    return fare.rate_plan


def closeness(
    requirements: TripRequirements,
    checks: Sequence[Check],
    earlier: Mapping[int, tuple[object, Fare]],
    picks: Mapping[int, tuple[object, Fare]],
    *,
    moved: bool,
) -> Closeness:
    """The measure of one whole choice, `earlier` and `picks` holding for each item what is
    offered and the fare. `moved` tells whether the parties changed the dates or the rooms of the
    trip since the approval (`dates_or_rooms_changed`)."""
    measured = _measured(requirements, checks, earlier, moved)
    return _closeness(measured, met(requirements, [check for _, check in measured], picks))


def closest(
    requirements: TripRequirements,
    plans: Mapping[int, Sequence[Alternative]],
    checks: Sequence[Check],
    earlier: Mapping[int, tuple[object, Fare]],
    *,
    moved: bool,
    limits: Limits | None = LIMITS,
) -> Closeness | None:
    """The measure of the right first options: the greatest of any valid combination, None where
    none is valid. An option is right when its own measure (`closeness`) equals it. `moved` is as
    for `closeness`. Raises `NotJudged` past a limit.

    The largest sets of checks met are enough to find it. Each of the four counts is the number met
    of checks of its own, so a set holding another measures no less in any of them. For the journeys
    and stays kept this rests on one check for each unit: a single check of a whole ticket
    would tell a combination keeping one of its journeys from one keeping neither in no set."""
    measured = _measured(requirements, checks, earlier, moved)
    judged = judge(requirements, plans, [check for _, check in measured], limits=limits)
    return max((_closeness(measured, found) for found in judged.sets), default=None)


def as_approved(
    checks: Sequence[Check], earlier: Mapping[int, tuple[object, Fare]], *, moved: bool
) -> list[Check]:
    """The checks, each in its place: a wish settled for an item whose earlier pick failed it
    counts as met by the flights or the hotel of that pick, on whatever days where `moved` (as for
    `closeness`), and a soft limit settled by every combination. Raises `ValueError` for a wish
    settled for an item whose pick of several journeys failed it."""
    return [_as_approved(check, earlier, moved) for check in checks]


def _as_approved(check: Check, earlier: Mapping[int, tuple[object, Fare]], moved: bool) -> Check:
    if not check.settled:
        return check
    if isinstance(check, SoftLimit):
        return Wish(check.name, {})  # a wish testing no item is met by every combination
    if isinstance(check, Together):
        failed = check.items if check.settled == check.items and not check.met_by(earlier) else ()
    else:
        failed = [n for n in check.settled if not check.tests[n](*earlier[n])]
    for n in failed:
        if (journeys := len(things(*earlier[n]))) > 1:
            raise ValueError(
                f"{check.name!r} is settled for item {n}, whose earlier pick failed it on a ticket "
                f"of {journeys} journeys, and no field tells which of them the wish speaks of"
            )
    same = same_on_any_days if moved else same_thing
    kept = {n: same(earlier[n]) for n in failed}
    if not kept:
        return check
    if isinstance(check, Together):

        def fact(n: int) -> Fact:
            return lambda offered, fare: (check.facts[n](offered, fare), kept[n](offered, fare))

        def holds(facts: Mapping[int, Hashable]) -> bool:
            return all(same for _, same in facts.values()) or check.holds(
                {n: value for n, (value, _) in facts.items()}
            )

        return replace(check, facts={n: fact(n) for n in check.items}, holds=holds)

    def either(test: FareTest, same: FareTest) -> FareTest:
        return lambda offered, fare: test(offered, fare) or same(offered, fare)

    tests = {n: either(test, kept[n]) if n in kept else test for n, test in check.tests.items()}
    return Wish(check.name, tests)


def _measured(
    requirements: TripRequirements,
    checks: Sequence[Check],
    earlier: Mapping[int, tuple[object, Fare]],
    moved: bool,
) -> list[tuple[str, Check]]:
    """The checks counted, each beside the field of `Closeness` counting it: those of the
    wishes, as the approval leaves them; for each journey and each stay of the earlier choice, in
    an item still in the trip, one on its flights or hotel, and one on the same on whatever days
    where `moved`; and for each such item one on its terms."""
    kept = sorted({item.item for item in requirements.items} & set(earlier))
    wishes = [check for check in checks if not isinstance(check, Keep)]
    on_any_days = [("things_on_any_days", things_on_any_days)] if moved else []
    counted = [("things", things), *on_any_days]
    return [
        *(("wishes", check) for check in as_approved(wishes, earlier, moved=moved)),
        *(
            (count, ItemTest(f"{count}: item {n}, {unit}", n, test))
            for count, read in counted
            for n in kept
            for unit, test in unit_by_unit(read, earlier[n]).items()
        ),
        *(("terms", ItemTest(f"terms: item {n}", n, same_terms(earlier[n]))) for n in kept),
    ]


def _closeness(measured: Sequence[tuple[str, Check]], found: frozenset[int]) -> Closeness:
    counts = Counter(measured[place][0] for place in found)
    return Closeness(**{each.name: counts[each.name] for each in fields(Closeness)})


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
