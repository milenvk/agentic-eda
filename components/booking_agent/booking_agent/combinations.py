"""The answers computed by code about a trip's combinations, without the model.

A combination is one fare of one alternative for each item. It is valid when its days line up
(`timeline.py`) and it passes no firm limit; soft limits do not decide validity. A sum passes a
limit when it is above a highest total or below a lowest total, and the sum of a budget is the
sum of the totals of the items covered by it.

Code never lists the full product of fares. It builds, item by item, the partial combinations
with days lining up, and drops a partial only for another with the same days at every link
still open that is no worse on the total, on travel time, on the subtotal of every firm budget
still open (in the direction of each of its firm ends: lower for a highest total, higher for a
lowest, equal where both apply), and on the amounts past the firm budgets already closed,
added up. So a partial beaten on price is kept when it is the only one extensible by a later
item. Of two partials alike in every measure, the one with the lower places in the plans
stays, so a tie gives the same combination on every run. The items are taken in an order of
code's own, each stay right after the journeys linked to it, since the work grows with the
links open at once.

From the builds it answers, and nothing more: whether a valid combination exists; the
cheapest valid combination (then the least travel time); the cheapest valid one with every
pick on the dates asked for; the fastest (least travel time, then the total); the one of each
item's best-value fare, when it is valid; on a trip approved earlier, the closest to the option
approved; and, where none is valid, the nearest: of the combinations with days lining up, the
one passing the firm limits by the least in all, then the one of the lowest total, then of the
least travel time. Every tie left falls to the lower places. These answers are no filter: the
proposing turn is shown every alternative up to its cap, whatever they are.

The closest to the option approved is the valid combination coming first by this order: it passes
no soft limit held, where one such combination exists; it carries the fewest of planning's marks
on the items held to them; it keeps the most journeys and stays exactly, on the same flights or in
the same hotel (`same_offered`); where the dates or the rooms asked for changed since the
approval, it keeps the most of them on whatever days and with whatever rooms (`same_on_any_days`);
it keeps the terms of the most items (`same_terms`), whatever flights or hotel they are on; it has
the lowest total, then the least travel time. What the parties said yes to, a flight or a hotel,
comes before its terms, and both come before a lower price.

A wish stated since the approval comes before everything approved. The caller names the items held
to marks (`held_to_marks`): those with a wish stated since the approval
(`Trip.items_held_to_marks`). A mark is an entry of `Alternative.breaks` or of `Fare.breaks`, a
liking broken as planning judged it on the item. The marks are counted and never read, over all
the items held together, so an item with every fare marked alike decides nothing and leaves the
others their say. A mark names no wish and no strength, so an older wish broken on such an item
counts as much as the one stated since. On every other item no mark counts.

Flights are counted journey by journey, whatever tickets the journeys are on, and a stay is one
with them (`Unit`). So a ticket with one flight to be replaced still keeps the other, before a
cheaper ticket replacing both. Terms are counted item by item: a ticket open to change for one of
its two flights has little of the terms approved, and does not come before a cheaper one for them.
A journey is compared with the journey of its number in the pick of its item. A journey with no
such counterpart and an item with no pick approved earlier count for none of these, and a pick of
an item no longer in the trip is passed over.

A change of the dates or of the rooms can leave no pick exactly as approved, and the flight and
the hotel are then still kept. The caller says whether there was one, by `on_any_days`, for the
whole trip: a night added to a stay moves flights with a request of their own unchanged. With no
such change, a pick sold out on its day is replaced: the same flight on another day would move
the parties for no reason of theirs.

A soft limit passed by the option approved, and unchanged since, is not held: the parties said
yes with that limit shown as passed, so it is no reason to replace a pick approved. The caller
names the limits not held. Every other soft limit is held, and a firm limit always is, whatever
is named.

The closest combination comes from builds of its own, one with the soft limits held as firm and,
where that finds nothing, one without them; with no soft limit to hold, the second is the only
one. Those builds drop a partial for another with the same days at every link still open that
comes first by the same order, with a subtotal no worse on every limit still open.

A computation of the answers stops past 200,000 partials kept by a build or past two seconds,
one deadline for all its builds. The builds of the closest come last, and past a limit it alone
is left out. Past either limit before them, the computation runs again on the alternatives of
the proposing request alone, under the same limits with a fresh deadline, and "no combination
is valid" is then true only of those; past a limit again, code computes no combination for the
turn. Every function here is plain and synchronous: the agent runs the Trip's `combine`, which
calls them, off the event loop.
"""

import logging
import time
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal

from travel_agency.events.booking import Pick, TripItem, TripRequirements
from travel_agency.events.planning import (
    Alternative,
    Fare,
    Flights,
    FlightsFare,
    Stay,
)

from .requirements import LimitName, coverage, covered, soft_limits
from .timeline import (
    Days,
    Link,
    days_of,
    links,
    links_of,
    on_dates_asked,
    problems,
    stay_problem,
    travel_minutes,
)

log = logging.getLogger(__name__)

PARTIALS = 200_000  # the most partial combinations kept by a build
SECONDS = 2.0  # the longest a computation of the answers may take
WORK_BETWEEN_READINGS = 256  # partials tried or compared between two readings of the clock
BEST_VALUE = "best value"

Place = tuple[int, int]  # an alternative's place in its plan and a fare's place in it, from 0
Unit = int | None  # what is kept or replaced on its own: a journey by its number; None for a stay


@dataclass(frozen=True)
class Limits:
    """The limits of one computation, the clock injected for the tests."""

    partials: int = PARTIALS
    seconds: float = SECONDS
    clock: Callable[[], float] = time.monotonic


LIMITS = Limits()


class TooLarge(RuntimeError):
    """A computation passed one of its limits."""


@dataclass(frozen=True)
class Choice:
    """One fare of one alternative for an item, by its places in the item's plan, from 0."""

    item: int
    alternative: int
    fare: int


@dataclass(frozen=True)
class Combination:
    """One choice for each item, with its total, its travel time and its sums."""

    choices: tuple[Choice, ...]  # one per item, in the order of the items' numbers
    total: Decimal
    minutes: int  # the travel time of its flights, from each first departure to the last landing
    sums: tuple[Decimal, ...]  # each budget's sum, in the order of the budgets
    past: Decimal  # its amounts past the firm limits, added up


@dataclass(frozen=True)
class Answers:
    """The answers computed by code about a trip's combinations."""

    cheapest: Combination | None  # None when no combination is valid
    cheapest_on_dates_asked: Combination | None
    fastest: Combination | None
    best_value: Combination | None  # absent when an item has no best-value fare
    nearest: Combination | None  # computed only when no combination is valid
    closest: Combination | None = None  # to the option approved earlier, where one is given
    in_full: bool = True  # False when computed on the alternatives of the request alone

    @property
    def valid(self) -> bool:
        """Whether a valid combination exists."""
        return self.cheapest is not None


def answer(
    requirements: TripRequirements,
    plans: Mapping[int, Sequence[Alternative]],
    *,
    among: Mapping[int, Collection[Place]] | None = None,
    earlier: Sequence[Pick] = (),
    on_any_days: bool = False,
    not_held: Collection[LimitName] = (),
    held_to_marks: Collection[int] = (),
    limits: Limits | None = LIMITS,
) -> Answers:
    """The answers for the plans, each item's alternatives in their plan's order. `among`
    names the places to choose from, by item; None means every fare of every alternative.
    `earlier` holds the picks of the option approved earlier; with none, no combination is the
    closest. For the closest, `on_any_days` says whether the same flights or hotel on other days
    or with other rooms count as kept, `not_held` names the soft limits not held, and
    `held_to_marks` the items on which planning's marks are counted. Raises `TooLarge` past a
    limit; with no limits, the builds have none."""
    trip = _Trip(requirements, plans, among, earlier, on_any_days, held_to_marks)
    deadline = _Deadline(limits)
    valid = trip.build(deadline, nearest=False, asked=False)
    on_dates = trip.build(deadline, nearest=False, asked=True)
    found = None
    if not valid:
        found = trip.least(trip.build(deadline, nearest=True, asked=False), _nearest_first)
    return Answers(
        cheapest=trip.least(valid, _cheapest_first),
        cheapest_on_dates_asked=trip.least(on_dates, _cheapest_first),
        fastest=trip.least(valid, _fastest_first),
        best_value=trip.best_value(),
        nearest=found,
        closest=_closest(trip, not_held, deadline) if earlier and valid else None,
    )


def _closest(
    trip: "_Trip", not_held: Collection[LimitName], deadline: "_Deadline"
) -> Combination | None:
    """The combination closest to the option approved earlier: of those passing no soft limit
    but the ones not held, and, where there is none, of every valid one. None past a limit of the
    computation: its builds come last, so the answers found before it stand."""
    held = [trip]
    soft = soft_limits(trip.requirements).keys() - set(not_held)
    if soft:
        held.insert(0, trip.with_soft_limits_held(soft))
    try:
        for each in held:
            found = each.build(deadline, nearest=False, asked=False, closest=True)
            if found:
                return each.least(found, _closest_first)
    except TooLarge as stopped:
        log.warning(
            "The trip is too large (%s): the combination closest to the option approved earlier "
            "is left out.",
            stopped,
        )
    return None


def nearest(
    requirements: TripRequirements,
    plans: Mapping[int, Sequence[Alternative]],
    *,
    among: Mapping[int, Collection[Place]] | None = None,
    limits: Limits | None = LIMITS,
) -> Combination | None:
    """Of the combinations with days lining up, the one passing the firm limits by the least
    in all, then of the lowest total. None when no combination's days line up."""
    trip = _Trip(requirements, plans, among)
    return trip.least(trip.build(_Deadline(limits), nearest=True, asked=False), _nearest_first)


def answered(
    requirements: TripRequirements,
    plans: Mapping[int, Sequence[Alternative]],
    *,
    among: Mapping[int, Collection[Place]] | None = None,
    earlier: Sequence[Pick] = (),
    on_any_days: bool = False,
    not_held: Collection[LimitName] = (),
    held_to_marks: Collection[int] = (),
    fallback: Callable[[], Mapping[int, Collection[Place]]],
    limits: Limits = LIMITS,
) -> Answers | None:
    """The answers on the places named by `among` (None: every fare). Past a limit, they are
    computed again on the places named by `fallback` (the alternatives of the proposing
    request), under the same limits with a fresh deadline, and the answers say so. Past a
    limit again, None: code computes no combination for the turn."""
    try:
        return answer(
            requirements,
            plans,
            among=among,
            earlier=earlier,
            on_any_days=on_any_days,
            not_held=not_held,
            held_to_marks=held_to_marks,
            limits=limits,
        )
    except TooLarge as stopped:
        log.warning(
            "The trip is too large to examine in full (%s): its combinations are computed on "
            "the alternatives of the proposing request alone.",
            stopped,
        )
    try:
        found = answer(
            requirements,
            plans,
            among=fallback(),
            earlier=earlier,
            on_any_days=on_any_days,
            not_held=not_held,
            held_to_marks=held_to_marks,
            limits=limits,
        )
    except TooLarge as stopped:
        log.warning(
            "The alternatives of the proposing request are too many to examine too (%s): "
            "code computes no combination for this turn.",
            stopped,
        )
        return None
    return replace(found, in_full=False)


def build_order(requirements: TripRequirements, found: Sequence[Link]) -> list[TripItem]:
    """The items in the order of the build: by number, each stay with links right after the
    last of the flights items linked to it."""
    by_number = sorted(requirements.items, key=lambda item: item.item)
    linked = {
        item.item: {link.flights for link in links_of(found, item.item)}
        for item in by_number
        if item.wanted.kind == "stay"
    }
    order: list[TripItem] = []
    placed: set[int] = set()

    def place(item: TripItem) -> None:
        order.append(item)
        placed.add(item.item)

    for item in by_number:
        waits = bool(linked.get(item.item)) and not linked[item.item] <= placed
        if item.item in placed or waits:
            continue
        place(item)
        for stay in by_number:
            journeys = linked.get(stay.item)
            if journeys and stay.item not in placed and journeys <= placed:
                place(stay)
    return order


@dataclass(frozen=True, slots=True)
class _Option:
    """One fare of one alternative, as a build reads it."""

    choice: Choice
    cents: int
    minutes: int
    days: Days
    asked: bool  # on the very days asked for
    best_value: bool
    same_offered: int  # its journeys, or its stay, exactly as in the pick approved earlier
    same_on_any_days: (
        int  # those the same on whatever days and with whatever rooms, where it counts
    )
    same_terms: bool  # the terms of that pick, on whatever flights or hotel
    marks: int  # the likings broken by it, on an item held to marks; 0 on any other


@dataclass(frozen=True, slots=True)
class _Partial:
    """A combination of the items placed so far."""

    total: int  # in cents
    minutes: int
    past: int  # the cents past the firm limits of the firm budgets already closed
    subtotals: tuple[int, ...]  # one per firm budget, in cents
    options: tuple[_Option, ...]  # one per item placed, in the order of the build
    same_offered: int = 0  # the journeys and stays exactly as approved earlier
    same_on_any_days: int = 0  # those the same on whatever days and with whatever rooms
    same_terms: int = 0  # the items on the terms approved earlier
    marks: int = 0  # the likings broken on the items held to marks


@dataclass(frozen=True)
class _FirmBudget:
    """A budget with a firm end, as a build reads it: its firm ends in cents, and the steps
    of the build placing its items, in order."""

    at_most: int | None
    at_least: int | None
    steps: list[int]

    def past(self, subtotal: int) -> int:
        """The cents by which a subtotal passes the budget's firm ends."""
        over = subtotal - self.at_most if self.at_most is not None else 0
        under = self.at_least - subtotal if self.at_least is not None else 0
        return max(over, 0) + max(under, 0)

    def open_after(self, step: int) -> bool:
        """Whether an item of the budget is placed by `step` and another is still to come."""
        return bool(self.steps) and self.steps[0] <= step < self.steps[-1]


@dataclass(frozen=True)
class _StayCheck:
    """A stay checked at the step placing the last of it and of its linked flights items."""

    stay: TripItem
    stay_links: tuple[Link, ...]
    steps: list[int]  # the steps placing the stay and its linked flights items


@dataclass(frozen=True)
class _Step:
    """What a build reads at one step: the firm budgets covering its item and those closing
    at it (by their slots among the firm budgets), the firm budgets still open after it, the
    stays checked at it, and the days held by the partials compared after it."""

    covering: list[int]
    covering_at_most: list[int | None]
    closing: list[int]
    one_sided: list[tuple[int, int]]  # (slot, 1 for a firm highest total, -1 for a lowest)
    two_sided: list[int]  # slots of open budgets with both ends firm: equal subtotals only
    checks: list[_StayCheck]
    held: list[tuple[int, int | None]]  # (step, journey) for a flight's day, None for a stay's
    by_number: list[int]  # the steps placed so far, in the order of their items' numbers


class _Deadline:
    """The limits of one computation: the partials kept by a build, and one deadline for all
    its builds, the clock read after every few partials tried or compared."""

    def __init__(self, limits: Limits | None) -> None:
        self.limits = limits
        self.started = limits.clock() if limits is not None else 0.0
        self.work = 0

    def check(self) -> None:
        limits = self.limits
        if limits is not None and limits.clock() - self.started > limits.seconds:
            raise TooLarge(f"more than {limits.seconds} seconds")

    def spend(self, work: int) -> None:
        self.work += work
        if self.work >= WORK_BETWEEN_READINGS:
            self.work = 0
            self.check()

    def kept(self, count: int) -> None:
        if self.limits is not None and count > self.limits.partials:
            raise TooLarge(f"more than {self.limits.partials} partial combinations kept")


def _cents(amount: Decimal) -> int:
    return int(amount * 100)


def _amount(cents: int) -> Decimal:
    return Decimal(cents).scaleb(-2)


class _Trip:
    """Everything about the trip read by a build, computed once. A build holds the soft limits
    named by `soft_held` as it holds the firm ones."""

    def __init__(
        self,
        requirements: TripRequirements,
        plans: Mapping[int, Sequence[Alternative]],
        among: Mapping[int, Collection[Place]] | None,
        earlier: Sequence[Pick] = (),
        on_any_days: bool = False,
        held_to_marks: Collection[int] = (),
        *,
        soft_held: Collection[LimitName] = (),
    ) -> None:
        self.given = (requirements, plans, among, earlier, on_any_days, held_to_marks)
        self.requirements = requirements
        self.links = links(requirements)
        self.order = build_order(requirements, self.links)
        self.step_of = {item.item: step for step, item in enumerate(self.order)}
        picks = {pick.item: pick for pick in earlier}
        self.options = [
            _options(i, plans, among, picks.get(i.item), on_any_days, i.item in held_to_marks)
            for i in self.order
        ]
        # the firm budgets, by their slots, and the position of each in the requirements
        self.firm: list[_FirmBudget] = []
        self.firm_positions: list[int] = []
        for position, budget in enumerate(requirements.budgets):
            key = coverage(budget.covers)
            at_most, at_least = (
                _cents(limit.amount.amount)
                if limit is not None and (limit.firm or (key, end) in soft_held)
                else None
                for end, limit in (("at_most", budget.at_most), ("at_least", budget.at_least))
            )
            if at_most is not None or at_least is not None:
                steps = sorted(self.step_of[number] for number in covered(budget, requirements))
                self.firm.append(_FirmBudget(at_most, at_least, steps))
                self.firm_positions.append(position)
        self.uncovered = [slot for slot, budget in enumerate(self.firm) if not budget.steps]
        self.steps = [self._step(step) for step in range(len(self.order))]

    def with_soft_limits_held(self, soft: Collection[LimitName]) -> "_Trip":
        """The same trip, the soft limits named held as firm."""
        return _Trip(*self.given, soft_held=soft)

    def _step(self, step: int) -> _Step:
        """What a build reads at one step, computed once for every build."""
        covering = [slot for slot, budget in enumerate(self.firm) if step in budget.steps]
        one_sided, two_sided = [], []
        for slot, budget in enumerate(self.firm):
            if not budget.open_after(step):
                continue
            if budget.at_most is not None and budget.at_least is not None:
                two_sided.append(slot)
            else:
                one_sided.append((slot, 1 if budget.at_most is not None else -1))
        checks, held = [], set()
        for stay in self.order:
            if stay.wanted.kind != "stay":
                continue
            stay_links = links_of(self.links, stay.item)
            steps = sorted(
                {self.step_of[stay.item]} | {self.step_of[link.flights] for link in stay_links}
            )
            if steps[-1] == step:
                checks.append(_StayCheck(stay, stay_links, steps))
            if steps[0] <= step < steps[-1]:  # the stay is open after this step
                for link in stay_links:
                    if self.step_of[link.flights] <= step:
                        held.add((self.step_of[link.flights], link.journey))
                if self.step_of[stay.item] <= step:
                    held.add((self.step_of[stay.item], None))
        return _Step(
            covering=covering,
            covering_at_most=[self.firm[slot].at_most for slot in covering],
            closing=[slot for slot, budget in enumerate(self.firm) if budget.steps[-1:] == [step]],
            one_sided=one_sided,
            two_sided=two_sided,
            checks=checks,
            held=sorted(
                held, key=lambda held_day: (held_day[0], -1 if held_day[1] is None else held_day[1])
            ),
            by_number=sorted(range(step + 1), key=lambda placed: self.order[placed].item),
        )

    def options_at(self, step: int, *, nearest: bool, asked: bool) -> list[_Option]:
        """The fares a build tries at a step: on the days asked for alone where `asked`; and,
        but for the nearest, without the fares below a firm lowest total on this item alone."""
        options = self.options[step]
        if asked:
            options = [option for option in options if option.asked]
        if not nearest:
            for budget in self.firm:
                if budget.steps == [step] and budget.at_least is not None:
                    options = [option for option in options if option.cents >= budget.at_least]
        return options

    def build(
        self, deadline: _Deadline, *, nearest: bool, asked: bool, closest: bool = False
    ) -> list[_Partial]:
        """The whole combinations kept by one build: valid ones, or, for the nearest, those
        with days lining up. For the closest, partials are compared by its own order."""
        beats = self._closer if closest else self._beats
        past = sum(self.firm[slot].past(0) for slot in self.uncovered)  # budgets of no item
        if past and not nearest:
            return []
        kept = {(): [_Partial(0, 0, past, (0,) * len(self.firm), ())]}
        for step in range(len(self.order)):
            deadline.check()
            options = self.options_at(step, nearest=nearest, asked=asked)
            kept = self._extended(step, kept, options, deadline, beats, nearest=nearest)
        return [partial for partials in kept.values() for partial in partials]

    def _extended(
        self,
        step: int,
        kept: dict[tuple, list[_Partial]],
        options: list[_Option],
        deadline: _Deadline,
        beats: Callable[[_Partial, _Partial, _Step], bool],
        *,
        nearest: bool,
    ) -> dict[tuple, list[_Partial]]:
        """The partials kept after a step, by the days they hold and the subtotals of the
        budgets with both ends firm: every partial kept before it, extended by every option."""
        at = self.steps[step]
        extended: dict[tuple, list[_Partial]] = {}
        count = 0
        for partials in kept.values():
            for partial in partials:
                for option in options:
                    subtotals = partial.subtotals
                    if at.covering:
                        added = list(subtotals)
                        for slot in at.covering:
                            added[slot] += option.cents
                        subtotals = tuple(added)
                        if not nearest and any(
                            at_most is not None and subtotals[slot] > at_most
                            for slot, at_most in zip(at.covering, at.covering_at_most, strict=True)
                        ):
                            deadline.spend(1)
                            continue  # past a firm highest total, now and after
                    chosen = partial.options + (option,)
                    if any(self._apart(chosen, check) for check in at.checks):
                        deadline.spend(1)
                        continue
                    past = partial.past
                    if at.closing:
                        beyond = sum(self.firm[slot].past(subtotals[slot]) for slot in at.closing)
                        if beyond and not nearest:
                            deadline.spend(1)
                            continue  # below a firm lowest total, with no item of it to come
                        past += beyond
                    new = _Partial(
                        partial.total + option.cents,
                        partial.minutes + option.minutes,
                        past,
                        subtotals,
                        chosen,
                        partial.same_offered + option.same_offered,
                        partial.same_on_any_days + option.same_on_any_days,
                        partial.same_terms + option.same_terms,
                        partial.marks + option.marks,
                    )
                    days = tuple(
                        chosen[placed].days if journey is None else chosen[placed].days[journey]
                        for placed, journey in at.held
                    )
                    rivals = extended.setdefault(
                        days + tuple(subtotals[slot] for slot in at.two_sided), []
                    )
                    deadline.spend(1 + len(rivals))
                    count += self._keep(new, rivals, at, beats)
                    deadline.kept(count)
        return extended

    def _apart(self, chosen: tuple[_Option, ...], check: _StayCheck) -> bool:
        days = {self.order[step].item: chosen[step].days for step in check.steps}
        return stay_problem(check.stay, check.stay_links, days) is not None

    def _keep(
        self,
        new: _Partial,
        rivals: list[_Partial],
        at: _Step,
        beats: Callable[[_Partial, _Partial, _Step], bool],
    ) -> int:
        """Keeps `new` among the partials sharing its days unless one of them beats it, and
        drops those beaten by it. Returns the change in the number kept."""
        for rival in rivals:
            if beats(rival, new, at):
                return 0
        before = len(rivals)
        rivals[:] = [rival for rival in rivals if not beats(new, rival, at)]
        rivals.append(new)
        return len(rivals) - before

    def _beats(self, one: _Partial, other: _Partial, at: _Step) -> bool:
        """Whether every whole combination extending `other` is no better than the same
        extension of `one`, on every answer."""
        if one.total > other.total or one.minutes > other.minutes or one.past > other.past:
            return False
        if self._worse_on_a_limit(one, other, at):
            return False
        if one.total < other.total or one.minutes < other.minutes or one.past < other.past:
            return True
        return _placed(one, at) < _placed(other, at)

    def _closer(self, one: _Partial, other: _Partial, at: _Step) -> bool:
        """Whether every valid combination extending `other` comes after the same extension of
        `one` by the order of the closest. Each measure of the order is a sum over the items:
        the count of the marks on the items held to them, that of the journeys and stays kept
        exactly, that of those kept on whatever days and with whatever rooms, the count of the
        items on their terms, the total and the travel time. An extension shared by both adds the
        same to each measure of both, so it leaves their order as it is."""
        if self._worse_on_a_limit(one, other, at):
            return False
        first, second = _closeness(one), _closeness(other)
        if first != second:
            return first < second
        return _placed(one, at) < _placed(other, at)

    def _worse_on_a_limit(self, one: _Partial, other: _Partial, at: _Step) -> bool:
        """Whether `one` leaves less room than `other` to a limit still open."""
        for slot, direction in at.one_sided:
            if direction * one.subtotals[slot] > direction * other.subtotals[slot]:
                return True
        return False

    def least(self, partials: list[_Partial], first: Callable) -> Combination | None:
        """The whole combination coming first by `first`, or None where there is none."""
        return self.combination(min(partials, key=first).options) if partials else None

    def combination(self, options: Sequence[_Option]) -> Combination:
        """A whole combination with its sums, from one option a step."""
        by_item = {option.choice.item: option for option in options}
        sums = [
            sum(by_item[number].cents for number in covered(budget, self.requirements))
            for budget in self.requirements.budgets
        ]
        past = sum(
            budget.past(sums[position])
            for budget, position in zip(self.firm, self.firm_positions, strict=True)
        )
        return Combination(
            choices=tuple(by_item[number].choice for number in sorted(by_item)),
            total=_amount(sum(option.cents for option in options)),
            minutes=sum(option.minutes for option in options),
            sums=tuple(_amount(total) for total in sums),
            past=_amount(past),
        )

    def best_value(self) -> Combination | None:
        """The combination of each item's best-value fare, the first in its plan where several
        hold it, when it is valid."""
        options = []
        for step_options in self.options:
            found = [option for option in step_options if option.best_value]
            if not found:
                return None
            options.append(found[0])
        days = {option.choice.item: option.days for option in options}
        if problems(self.requirements, self.links, days):
            return None
        combination = self.combination(options)
        return combination if combination.past == 0 else None


def _options(
    item: TripItem,
    plans: Mapping[int, Sequence[Alternative]],
    among: Mapping[int, Collection[Place]] | None,
    earlier: Pick | None,
    on_any_days: bool,
    held_to_marks: bool,
) -> list[_Option]:
    """Every fare of the item's plan open to a build, in the plan's order."""
    found = []
    allowed = among.get(item.item, ()) if among is not None else None
    for place, alternative in enumerate(plans.get(item.item, ())):
        days = days_of(alternative.offered)
        minutes = _minutes(alternative)
        asked = on_dates_asked(item, days)
        exactly = moved_or_not = 0
        if earlier is not None:
            exactly = len(same_offered(earlier.offered, alternative.offered))
            if on_any_days:
                moved_or_not = len(same_on_any_days(earlier.offered, alternative.offered))
        for fare_place, fare in enumerate(alternative.fares):
            if allowed is not None and (place, fare_place) not in allowed:
                continue
            found.append(
                _Option(
                    choice=Choice(item.item, place, fare_place),
                    cents=_cents(fare.total.amount),
                    minutes=minutes,
                    days=days,
                    asked=asked,
                    best_value=BEST_VALUE in fare.bases,
                    same_offered=exactly,
                    same_on_any_days=moved_or_not,
                    same_terms=earlier is not None and same_terms(earlier.fare, fare),
                    marks=len(alternative.breaks) + len(fare.breaks) if held_to_marks else 0,
                )
            )
    return found


def units(offered: Flights | Stay) -> frozenset[Unit]:
    """What is kept or replaced on its own in an alternative: each journey, or the stay."""
    return frozenset(_offered(offered))


def same_offered(one: Flights | Stay, other: Flights | Stay) -> frozenset[Unit]:
    """The units alike in two alternatives: the journeys on the same flights, by the carrier, the
    number and the day of every flight in order, or the stay in the same hotel, on the same dates
    with as many rooms."""
    return _alike(_offered(one), _offered(other))


def _offered(offered: Flights | Stay) -> dict[Unit, tuple]:
    if isinstance(offered, Flights):
        return {
            journey.journey: tuple(
                (s.carrier, s.number, s.departs.date()) for s in journey.segments
            )
            for journey in offered.journeys
        }
    return {None: (offered.city, offered.hotel, offered.check_in, offered.check_out, offered.rooms)}


def same_on_any_days(one: Flights | Stay, other: Flights | Stay) -> frozenset[Unit]:
    """The units alike in two alternatives, whatever their days and their rooms: the journeys on
    the same flights, by the carrier and the number of every flight in order, or the stay in the
    same hotel of the same city. The units alike exactly (`same_offered`) are among them."""
    return _alike(_on_any_days(one), _on_any_days(other))


def _on_any_days(offered: Flights | Stay) -> dict[Unit, tuple]:
    if isinstance(offered, Flights):
        return {
            journey.journey: tuple((s.carrier, s.number) for s in journey.segments)
            for journey in offered.journeys
        }
    return {None: (offered.city, offered.hotel)}


def same_terms(one: Fare, other: Fare) -> bool:
    """Whether two fares are on the same terms: the same journeys, each with the same fare
    conditions on its ticket, whatever tickets the journeys are on, or a stay's same rate plan."""
    return _terms(one) == _terms(other)


def units_on_same_terms(one: Fare, other: Fare) -> frozenset[Unit]:
    """The units on the same terms in two fares, each taken alone."""
    return _alike(_terms(one), _terms(other))


def _terms(fare: Fare) -> dict[Unit, str]:
    if isinstance(fare, FlightsFare):
        return {n: ticket.fare_conditions for ticket in fare.tickets for n in ticket.journeys}
    return {None: fare.rate_plan}


def _alike(one: Mapping[Unit, object], other: Mapping[Unit, object]) -> frozenset[Unit]:
    """The units held by both and the same in both."""
    return frozenset(unit for unit in one.keys() & other.keys() if one[unit] == other[unit])


def _minutes(alternative: Alternative) -> int:
    if alternative.offered.kind != "flights":
        return 0
    return travel_minutes(alternative.offered)


def _placed(partial: _Partial, at: _Step) -> tuple:
    """The places of a partial's choices, in the order of their items' numbers."""
    chosen = (partial.options[placed].choice for placed in at.by_number)
    return tuple((choice.alternative, choice.fare) for choice in chosen)


def _places(partial: _Partial) -> tuple:
    """The places of a whole combination's choices, in the order of the items' numbers."""
    chosen = sorted(partial.options, key=lambda option: option.choice.item)
    return tuple((option.choice.alternative, option.choice.fare) for option in chosen)


def _cheapest_first(partial: _Partial) -> tuple:
    return (partial.total, partial.minutes, _places(partial))


def _fastest_first(partial: _Partial) -> tuple:
    return (partial.minutes, partial.total, _places(partial))


def _nearest_first(partial: _Partial) -> tuple:
    return (partial.past, partial.total, partial.minutes, _places(partial))


def _closeness(partial: _Partial) -> tuple:
    return (
        partial.marks,
        -partial.same_offered,
        -partial.same_on_any_days,
        -partial.same_terms,
        partial.total,
        partial.minutes,
    )


def _closest_first(partial: _Partial) -> tuple:
    return (*_closeness(partial), _places(partial))
