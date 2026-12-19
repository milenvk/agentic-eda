"""Which journeys make each flights item, computed by code: a deterministic rule over typed
values, with no I/O, so a call states the journeys and the tool writes the items.

A journey is read by its origin, its destination, its departure date, the set of its parties'
numbers, and its place in the call, from 1. Two journeys are equal where the first four are
equal (`Journey.same`): the numbers kept by a change and the budgets carried read this one
equality.

The groups. On a new trip, each group asked (`bought_together`) is one group, and the journeys in
no group asked made by the same set of parties are one group (`grouped`). In a change, the
journeys of one flights operation are one group: an addition's, or a replacement's, the item
stated whole. A group asked naming a place of no journey, a journey named twice, an empty group,
and a group of journeys made by two sets of parties are refused, since an item's parties make
all of it; and so is a new trip stating one journey twice (one route on one day, whatever the
parties of each), since a journey states every party making it. A change writing one journey
twice, or a journey equal to one of a flights item left in force by it, is refused too
(`written_once`): the journey is stated once, by its item's replacement.

One booking. A group asked, a flights addition and a flights replacement each say whether the
customer asked that their journeys be one booking (`Asked.one_booking`, and the operation's own
field). Journeys asked as one booking are one item: past the limit, the call is refused, since a
value stated is sent as stated or refused, never changed. Where a budget covers those journeys
alone (a group's own, an addition's own, or a budget on items naming the item replaced), the
refusal has a sentence of its own, since one budget covers no bookings of the customer's apart:
its ways out are the agency's arrangement, the budget covering the items cut together, or the
customer's split with a budget stated on each booking. A group not asked as one booking is
stated for its budget alone, or left to the agency, and is cut by code as below.

The items of a group (`packed`). A group of at most the limit, the planning contract's
`MOST_JOURNEYS` read at each call (`limit`), is one item, in travel order: by departure date, two
journeys leaving on one day in the call's order. A group of more is cut into the fewest items, at
its natural break: the stops between its journeys, each as long as the days from one departure to
the next, where the sum of the stops cut is greatest, and on equal sums the set of stops coming
first, sorted. A group ending where it starts (its last destination the code of its first origin,
as written) keeps its way out and its way back in one item: it is cut at one stop more, and the
journeys before the first cut stand with those after the last. A group ending where it starts
with no set of cuts fitting is cut as one ending elsewhere.

The numbers. On a new trip the flights items are numbered from 1 in the order of their first
journeys' departure dates, in the call's order on one day, and the stays after them. In a change
(`numbered`), each item in force named by a replacement or a removal keeps its number on the item
written holding most of its journeys, and an item written from its own replacement keeps it where
the counts are equal; an item taking no number is added, and a number taken by no item is
removed.

The budgets (`budgeted`). A budget stated on a group covers every item written from it, together.
A budget in force and named by no operation of the call is carried: it follows its journeys,
naming, after the call, the items descending from its own (the item taking a number, and the
items written from the same operation). A call splitting or joining an item under a budget
carried is refused unless it leaves that budget's items whole: no item written coming from them
is left out of it, and none named by it holds a journey of an item outside it. A budget stated by
the call (added, replaced, or an addition's own) covers the items named by it, since a value stated
is sent as stated; it is refused only where code's cut leaves its items not whole, an item cut
from one group beside an item named by it left out of it. The mend is given by the refusal's
sentence, `journeys_grouped_wrong.budget`.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from functools import cache
from math import ceil

from travel_agency.events import planning
from travel_agency.events.booking import Items

from . import coverage
from .causes import Refused, refused
from .sentences import ALL, Said


def limit() -> int:
    """The most journeys of one flights item: the planning contract's, read at each call."""
    return planning.MOST_JOURNEYS


@dataclass(frozen=True)
class Journey:
    """A journey as the grouping reads it: its route, its day, its parties, and its place in the
    call, from 1."""

    origin: str
    destination: str
    departure_date: date
    parties: frozenset[int]
    place: int

    @property
    def same(self) -> tuple:
        """Its route, its day and its set of parties, equal between two equal journeys."""
        return (self.origin, self.destination, self.departure_date, self.parties)

    @property
    def order(self) -> tuple[date, int]:
        """Its key in travel order: the day, then the place in the call."""
        return (self.departure_date, self.place)


@dataclass(frozen=True)
class Asked:
    """A group asked of a new trip: the places of its journeys in the call, from 1, whether the
    customer asked that they be one booking, and whether a budget of its own covers them."""

    places: tuple[int, ...]
    one_booking: bool
    budget: bool = False


@dataclass(frozen=True)
class Item:
    """A flights item written: its journeys in travel order, the place of the group split into
    it (None where the group is one item), and the place of the group or the operation writing
    it."""

    journeys: tuple[Journey, ...]
    split_of: int | None
    written_from: int

    @property
    def places(self) -> tuple[int, ...]:
        return tuple(journey.place for journey in self.journeys)

    @property
    def leaves(self) -> tuple[date, int]:
        """Its key in travel order: that of its first journey."""
        return self.journeys[0].order


# --- the groups of a new trip


def grouped(journeys: Sequence[Journey], asked: Sequence[Asked], most: int) -> list[Item]:
    """The flights items of a new trip, in the order of their numbers. Each group asked is
    written from its place, from 1, and the groups of the journeys left from the places after.
    A group asked as one booking past the limit is refused, naming its count and the limit, by a
    sentence of its own where its budget covers it."""
    stated_once(journeys)
    by_place = {journey.place: journey for journey in journeys}
    checked(by_place, [each.places for each in asked])
    for group, each in enumerate(asked, 1):
        if each.one_booking and len(each.places) > most:
            sentence = "limit_budget" if each.budget else "limit"
            raise refused(
                "journeys_grouped_wrong",
                f"journeys_grouped_wrong.{sentence}",
                group=group,
                count=len(each.places),
                most=most,
            )
    groups = [[by_place[place] for place in each.places] for each in asked]
    taken = {place for each in asked for place in each.places}
    rest: dict[frozenset[int], list[Journey]] = {}
    for journey in journeys:
        if journey.place not in taken:
            rest.setdefault(journey.parties, []).append(journey)
    groups += rest.values()
    found = [item for n, group in enumerate(groups, 1) for item in packed(group, n, most)]
    return sorted(found, key=lambda item: item.leaves)


def stated_once(journeys: Sequence[Journey]) -> None:
    """Each journey of a new trip stated once: no two of one route and one day, whatever their
    parties, since the parties making a journey are stated on it."""
    seen: dict[tuple, int] = {}
    for journey in journeys:
        route = (journey.origin, journey.destination, journey.departure_date)
        if route in seen:
            raise refused(
                "journeys_grouped_wrong",
                "journeys_grouped_wrong.stated_twice",
                first=seen[route],
                second=journey.place,
            )
        seen[route] = journey.place


def written_once(
    written: Mapping[int, Sequence[Journey]], kept: Mapping[int, Sequence[Journey]]
) -> None:
    """Each journey written by a change, by the place of its operation (`written`), equal to no
    other written by it and to none of a flights item left in force by it (`kept`, by number):
    the first found again refused, naming where the other stands."""
    seen: dict[tuple, Said] = {}
    for number, journeys in kept.items():
        for journey in journeys:
            seen.setdefault(journey.same, ALL["part.flights"].of(number=number))
    for place, journeys in written.items():
        for journey in journeys:
            if journey.same in seen:
                raise refused(
                    "journeys_grouped_wrong",
                    "journeys_grouped_wrong.stated_twice_change",
                    origin=journey.origin,
                    destination=journey.destination,
                    date=journey.departure_date,
                    place=place,
                    other=seen[journey.same],
                )
            seen[journey.same] = ALL["listed.operation"].of(place=place)


def checked(by_place: Mapping[int, Journey], asked: Sequence[Sequence[int]]) -> None:
    """Each group asked holding journeys of the call, each once, made by one set of parties."""
    seen: dict[int, int] = {}
    for group, places in enumerate(asked, 1):
        if not places:
            raise refused("journeys_grouped_wrong", "journeys_grouped_wrong.empty", group=group)
        for place in places:
            if place not in by_place:
                raise refused(
                    "journeys_grouped_wrong",
                    "journeys_grouped_wrong.place",
                    group=group,
                    place=place,
                    count=len(by_place),
                )
            if place in seen:
                raise refused(
                    "journeys_grouped_wrong",
                    "journeys_grouped_wrong.twice",
                    place=place,
                    first=seen[place],
                    second=group,
                )
            seen[place] = group
        if len({by_place[place].parties for place in places}) > 1:
            raise refused("journeys_grouped_wrong", "journeys_grouped_wrong.parties", group=group)


# --- the items of one group


def packed(journeys: Sequence[Journey], written_from: int, most: int) -> list[Item]:
    """One group's items, each in travel order, marked as split where the group is past the
    limit."""
    group = sorted(journeys, key=lambda journey: journey.order)
    runs = cut(group, most)
    split_of = written_from if len(runs) > 1 else None
    return [Item(tuple(run), split_of, written_from) for run in runs]


def cut(group: list[Journey], most: int) -> list[list[Journey]]:
    """A group in travel order as the fewest runs of at most `most` journeys, cut at its natural
    break."""
    if len(group) > most:
        return natural(group, most)
    return [group]


Cuts = tuple[int, tuple[int, ...]]  # the sum of the stops cut, and the cuts in order


def natural(group: list[Journey], most: int) -> list[list[Journey]]:
    """The runs of a group past the limit. The cut c lies at the stop between the journeys c and
    c + 1, from 1."""
    n = len(group)
    count = ceil(n / most)
    stop = [0] + [(group[c].departure_date - group[c - 1].departure_date).days for c in range(1, n)]
    if group[-1].destination == group[0].origin:
        cuts = closed(stop, n, count, most)
        if cuts is not None:
            middle = [group[a:b] for a, b in zip(cuts, cuts[1:])]
            return [group[: cuts[0]] + group[cuts[-1] :], *middle]
    _, cuts = best_after(stop, n, 0, count - 1, most, lambda c: n - c <= most)
    bounds = (0, *cuts, n)
    return [group[a:b] for a, b in zip(bounds, bounds[1:])]


def better(found: Cuts, held: Cuts | None) -> bool:
    """Whether a set of cuts is taken before another: the greater sum, then the cuts coming
    first."""
    if held is None:
        return True
    return found[0] > held[0] or (found[0] == held[0] and found[1] < held[1])


def closed(stop: list[int], n: int, count: int, most: int) -> tuple[int, ...] | None:
    """The cuts of a group ending where it starts: `count` cuts, the journeys before the first
    and after the last one item; None where no set fits."""
    held: Cuts | None = None
    for first in range(1, min(most, n - 1) + 1):
        rest = best_after(stop, n, first, count - 1, most, lambda c: first + n - c <= most)
        if rest is None:
            continue
        found = (stop[first] + rest[0], (first, *rest[1]))
        if better(found, held):
            held = found
    return None if held is None else held[1]


def best_after(
    stop: list[int], n: int, start: int, count: int, most: int, last_fits: Callable[[int], bool]
) -> Cuts | None:
    """The best `count` cuts after the cut `start` (0 for the group's start), each run between
    two cuts at most `most` journeys, and the last cut fitting `last_fits`; None where none
    fits."""

    @cache
    def after(at: int, left: int) -> Cuts | None:
        if left == 0:
            return (0, ()) if last_fits(at) else None
        held: Cuts | None = None
        for c in range(at + 1, min(at + most, n - 1) + 1):
            rest = after(c, left - 1)
            if rest is not None:
                found = (stop[c] + rest[0], (c, *rest[1]))
                if better(found, held):
                    held = found
        return held

    return after(start, count)


def split_at_limit(items: Sequence[Item], numbers: Sequence[int], most: int) -> list[dict]:
    """Each group split at the limit, as an answer tells it: the numbers of its items, and the
    limit read for the call."""
    split: dict[int, list[int]] = {}
    for item, number in zip(items, numbers, strict=True):
        if item.split_of is not None:
            split.setdefault(item.split_of, []).append(number)
    return [{"items": sorted(held), "most_journeys": most} for held in split.values()]


# --- the numbers of a change


@dataclass(frozen=True)
class Numbers:
    """The number of each item written, in the order given; of each stay added, by the place of
    its operation; and the numbers of the items in force removed."""

    items: tuple[int, ...]
    stays: Mapping[int, int]
    removed: tuple[int, ...]


def numbered(
    in_force: Mapping[int, Sequence[Journey]],
    written: Sequence[Item],
    replaced: Mapping[int, int],
    next_item: int,
    stays: Sequence[int] = (),
) -> Numbers:
    """The numbers of a change. `in_force` holds the flights items named by the call's
    replacements and removals, `replaced` the place of the operation replacing each, and `stays`
    the places of the operations adding a stay.

    Each pair of a number and an item written counts the item's journeys equal to one of that
    number's. The pairs are taken greatest count first, then an item written from that number's
    own replacement, the lower number, and the item leaving first; a pair counting none is taken
    for an item of that number's own replacement alone. The items taking no number and the stays
    added are numbered from `next_item`, in the operations' order, then in travel order."""
    pairs = []
    for number, journeys in in_force.items():
        held = {journey.same for journey in journeys}
        for at, item in enumerate(written):
            count = sum(1 for journey in item.journeys if journey.same in held)
            own = replaced.get(number) == item.written_from
            if count or own:
                pairs.append((-count, not own, number, item.leaves, at))
    taken: dict[int, int] = {}
    for _, _, number, _, at in sorted(pairs):
        if at not in taken and number not in taken.values():
            taken[at] = number
    added = [(item.written_from, item.leaves, at) for at, item in enumerate(written)
             if at not in taken]  # fmt: skip
    added += [(place, (date.min, 0), None) for place in stays]
    stays_numbered = {}
    for number, (place, _, at) in enumerate(sorted(added, key=lambda each: each[:2]), next_item):
        if at is None:
            stays_numbered[place] = number
        else:
            taken[at] = number
    removed = tuple(sorted(set(in_force) - set(taken.values())))
    return Numbers(tuple(taken[at] for at in range(len(written))), stays_numbered, removed)


# --- the budgets carried


@dataclass(frozen=True)
class OnItems:
    """A budget on items: the numbers named by it before the call, in force or as stated by the
    call, and whether the call carries it (in force, neither replaced nor removed by the call)."""

    items: tuple[int, ...]
    carried: bool


@dataclass(frozen=True)
class Written:
    """What the budgets of a change read: every flights item in force, by number, with its
    journeys; the numbers named by the call's flights replacements and removals; the items
    written; and their numbers."""

    in_force: Mapping[int, Sequence[Journey]]
    named: frozenset[int]
    items: Sequence[Item]
    numbers: Numbers

    def holds(self, at: int, number: int) -> bool:
        """Whether the item written at `at` holds a journey of the item in force `number`."""
        held = {journey.same for journey in self.in_force[number]}
        return any(journey.same in held for journey in self.items[at].journeys)

    def taker(self, number: int) -> int | None:
        """Where the item written taking a number in force stands; None for none."""
        return next((at for at, n in enumerate(self.numbers.items) if n == number), None)

    def comes_from(self, at: int, number: int) -> bool:
        """Whether an item written comes from an item in force: holding a journey of it, or
        written from the operation of the item taking its number."""
        taker = self.taker(number)
        source = None if taker is None else self.items[taker].written_from
        return self.items[at].written_from == source or (
            number in self.in_force and self.holds(at, number)
        )

    def descending(self, number: int) -> list[int]:
        """The numbers after the call of the items descending from a number in force: the item
        taking it and those written beside it, none where its journeys joined another item, and
        the number itself where the call writes nothing from it."""
        if number not in self.named:
            return [number]
        taker = self.taker(number)
        if taker is not None:
            source = self.items[taker].written_from
            return [n for n, item in zip(self.numbers.items, self.items)
                    if item.written_from == source]  # fmt: skip
        joined = any(self.comes_from(at, number) for at in range(len(self.items)))
        return [] if joined else [number]

    def cut_from(self, at: int, number: int) -> bool:
        """Whether an item written stands beside the item taking a number, both cut by code from
        one group."""
        taker = self.taker(number)
        return taker is not None and self.items[at].written_from == self.items[taker].written_from

    def whole(self, before: tuple[int, ...], after: tuple[int, ...]) -> None:
        """A budget carried, its items left whole by the call: no item written coming from them
        holds a journey of an item in force outside them, and each is named by the budget
        after."""
        coming = [(at, number) for at in range(len(self.items)) for number in before
                  if self.comes_from(at, number)]  # fmt: skip
        for at, _ in coming:
            for other in self.in_force:
                if other not in before and self.holds(at, other):
                    raise split_or_joined(before, other)
        for at, number in coming:
            if self.numbers.items[at] not in after:
                raise split_or_joined(before, number)

    def uncut(self, items: tuple[int, ...]) -> None:
        """A budget stated by the call, its items left whole by code's cut: each item cut from
        one group beside an item named by it is named by it too."""
        for number in items:
            for at in range(len(self.items)):
                if self.cut_from(at, number) and self.numbers.items[at] not in items:
                    raise split_or_joined(items, number)


def budgeted(written: Written, budgets: Sequence[OnItems]) -> list[tuple[int, ...]]:
    """The numbers named by each budget on items after the call, in the order given: a budget
    carried names the items descending from its own, and any other names those stated. A
    budget carried is refused where the call leaves its items not whole by a split or a join,
    and a budget stated where code's cut does; the first refused names its items."""
    after = []
    for each in budgets:
        if each.carried:
            now = tuple(sorted({n for number in each.items for n in written.descending(number)}))
            written.whole(each.items, now)
        else:
            now = each.items
            written.uncut(now)
        after.append(now)
    return after


def split_or_joined(items: tuple[int, ...], item: int) -> Refused:
    """The refusal of a split or a join across a budget's items, naming them and the item in
    force split from them or joined to them."""
    words = coverage.words(Items(kind="items", items=list(items)))
    return refused(
        "journeys_grouped_wrong", "journeys_grouped_wrong.budget", coverage=words, item=item
    )
