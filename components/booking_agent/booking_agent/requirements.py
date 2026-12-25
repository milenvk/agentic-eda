"""The requirements as code changes them: the items a budget covers, `revised`, and the list of
suggestions shown to the proposing turn.

`revised` makes one change of requirements and keeps the links between a stay and its
journeys (`timeline.py`): a shift in days moves the item and every item reachable from it
through links, and a window a day wider widens one journey's window, so that a stay linked to
it follows, or a stay's own range at an end with no link. It serves the suggestions listed by
code and nothing else. A caller sending whole requirements composes them with code of its
own, each part as the call states it, and may so break a link.

The list of suggestions is computed for every proposing turn, in a fixed order and at most
twelve, each with the whole requirements computed for it and checked by the rules of a
request before it is listed, and each listed only when it changes an item's brief or a limit.
A soft limit raised is never listed: an option passing it is already a tradeoff, and taking
that option plans nothing.

A budget has no number. No two budgets of a trip cover the same items (`checks.py`), so what a
budget covers names it. One key serves as a budget's identity (`coverage`): its kind, with its
kinds or items sorted and each taken once, however `covers` writes them. `budget_name` writes
the name from the key in the party language, `budget_on` finds a budget by the key, and the
rule of one budget on any set of items compares keys as well as the items covered.
"""

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from travel_agency.events.booking import (
    BrokenLimit,
    Budget,
    Covers,
    Suggestion,
    TripItem,
    TripRequirements,
    Wish,
)
from travel_agency.events.planning import Money

from .timeline import DAY, End, closure, links, links_of, own_window, window

MAX_WINDOW = 3  # days each way from the day asked for
AT_MOST_LISTED = 12

Limit = Literal["at_most", "at_least"]

# A budget's key: its kind, with its kinds or items sorted and each taken once, as
# ("items", (4, 5)) for a budget written on items 5, 4 and 4. A tuple, so it hashes.
Coverage = tuple[Literal["everything", "kinds", "items"], tuple[str | int, ...]]

LimitName = tuple[Coverage, Limit]  # one end of one budget, the budget by its key


@dataclass(frozen=True)
class Shift:
    """Every date of an item and of the items linked to it, moved by a number of days."""

    item: int
    days: int


@dataclass(frozen=True)
class WiderJourney:
    """One journey's window a day wider each way, never past three days."""

    item: int
    journey: int  # the journey's place in its item, from 0


@dataclass(frozen=True)
class WiderStayEnd:
    """A stay's own range at one end with no link, a day wider each way, never past three."""

    item: int
    end: End


@dataclass(frozen=True)
class FewerRooms:
    """One room fewer in a stay."""

    item: int


@dataclass(frozen=True)
class MovedLimit:
    """One end of a budget moved to an amount, the budget known by its key (`coverage`)."""

    coverage: Coverage
    end: Limit
    amount: Decimal


@dataclass(frozen=True)
class MovedLimits:
    """Firm limits moved, each to the sum of one combination."""

    moves: tuple[MovedLimit, ...]


@dataclass(frozen=True)
class WithoutWish:
    """One wish in force withdrawn by its id: the requirements stay as they are."""

    wish: str  # the wish's id


Change = Shift | WiderJourney | WiderStayEnd | FewerRooms | MovedLimits | WithoutWish


def covered(budget: Budget, requirements: TripRequirements) -> list[int]:
    """The items covered by a budget, however its `covers` is written."""
    covers = budget.covers
    match covers.kind:
        case "everything":
            return [item.item for item in requirements.items]
        case "kinds":
            return [item.item for item in requirements.items if item.wanted.kind in covers.kinds]
        case "items":
            return [item.item for item in requirements.items if item.item in covers.items]
        case _:
            raise ValueError(f"a budget covers no {covers.kind!r}")


def rooms(item: TripItem) -> int:
    """A stay's rooms: the number stated, or one room per party of the item."""
    return item.wanted.rooms if item.wanted.rooms is not None else len(item.parties)


def dates_or_rooms_changed(before: TripRequirements, after: TripRequirements) -> bool:
    """Whether an item held by both requirements asks for other dates, or for another number of
    rooms. An item added or removed is no such change, and neither is a wish, a budget, or a
    party joining or leaving, but where the rooms change with it: a stay stating no rooms has one
    for each of its parties."""
    now = {item.item: item for item in after.items}
    return any(_moved(item, now[item.item]) for item in before.items if item.item in now)


def _moved(one: TripItem, other: TripItem) -> bool:
    """Whether two items of one number ask for other dates, or for another number of rooms: the
    day and the window of each journey; or a stay's days, its own ranges, its rooms, and the
    nights stated for a party held by both. An item of another kind is another item."""
    if one.wanted.kind != other.wanted.kind:
        return False
    if _days_asked(one) != _days_asked(other):
        return True
    if one.wanted.kind == "flights":
        return False
    nights, others = _own_nights(one), _own_nights(other)
    own = any(nights[party] != others[party] for party in nights.keys() & others.keys())
    return own or rooms(one) != rooms(other)


def _days_asked(item: TripItem) -> tuple:
    """The days asked for by an item, each with its range."""
    wanted = item.wanted
    if wanted.kind == "flights":
        return tuple((journey.departure_date, window(journey)) for journey in wanted.journeys)
    return (
        (wanted.check_in, own_window(wanted, "arriving")),
        (wanted.check_out, own_window(wanted, "leaving")),
    )


def _own_nights(stay: TripItem) -> dict[int, tuple[date, date]]:
    """The first night and the end of the last night of each party of a stay, the stay's own
    where the party states none."""
    asked = stay.wanted
    return {
        part.party: (part.from_date or asked.check_in, part.to_date or asked.check_out)
        for part in stay.parties
    }


def revised(requirements: TripRequirements, change: Change) -> TripRequirements:
    """The requirements with one change made."""
    match change:
        case Shift(item=item, days=days):
            moved = closure(links(requirements), item)
            return _items(requirements, {n: lambda it: _shifted(it, days) for n in moved})
        case WiderJourney(item=item, journey=journey):
            return _items(requirements, {item: lambda it: _wider_journey(it, journey)})
        case WiderStayEnd(item=item, end=end):
            return _items(requirements, {item: lambda it: _wider_end(it, end)})
        case FewerRooms(item=item):
            return _items(requirements, {item: lambda it: _wanted(it, rooms=rooms(it) - 1)})
        case MovedLimits(moves=moves):
            budgets = list(requirements.budgets)
            for move in moves:
                place = budgets.index(budget_on(requirements, move.coverage))
                budget = budgets[place]
                limit = getattr(budget, move.end)
                amount = Money(amount=move.amount, currency=limit.amount.currency)
                at = limit.model_copy(update={"amount": amount})
                budgets[place] = budget.model_copy(update={move.end: at})
            return requirements.model_copy(update={"budgets": budgets})
        case WithoutWish():
            return requirements
    raise TypeError(f"no such change: {change!r}")


def _items(requirements: TripRequirements, changing: dict) -> TripRequirements:
    items = [changing[it.item](it) if it.item in changing else it for it in requirements.items]
    return requirements.model_copy(update={"items": items})


def _wanted(item: TripItem, **fields) -> TripItem:
    return item.model_copy(update={"wanted": item.wanted.model_copy(update=fields)})


def _plus(day: date | None, days: int) -> date | None:
    return None if day is None else day + days * DAY


def _shifted(item: TripItem, days: int) -> TripItem:
    parties = [
        part.model_copy(
            update={"from_date": _plus(part.from_date, days), "to_date": _plus(part.to_date, days)}
        )
        for part in item.parties
    ]
    wanted = item.wanted
    if wanted.kind == "flights":
        journeys = [
            journey.model_copy(update={"departure_date": _plus(journey.departure_date, days)})
            for journey in wanted.journeys
        ]
        fields = {"journeys": journeys}
    else:
        names = ("check_in", "check_out", "earliest_check_in", "latest_check_in")
        names += ("earliest_check_out", "latest_check_out")
        fields = {name: _plus(getattr(wanted, name), days) for name in names}
    return item.model_copy(update={"wanted": wanted.model_copy(update=fields), "parties": parties})


def _wider_journey(item: TripItem, place: int) -> TripItem:
    journeys = list(item.wanted.journeys)
    journey = journeys[place]
    journeys[place] = journey.model_copy(
        update={
            "days_before": min(MAX_WINDOW, (journey.days_before or 0) + 1),
            "days_after": min(MAX_WINDOW, (journey.days_after or 0) + 1),
        }
    )
    return _wanted(item, journeys=journeys)


def _wider_end(item: TripItem, end: End) -> TripItem:
    wanted = item.wanted
    low, high = own_window(wanted, end)
    asked = wanted.check_in if end == "arriving" else wanted.check_out
    low = max(asked - MAX_WINDOW * DAY, low - DAY)
    high = min(asked + MAX_WINDOW * DAY, high + DAY)
    if end == "arriving":
        return _wanted(item, earliest_check_in=low, latest_check_in=high)
    return _wanted(item, earliest_check_out=low, latest_check_out=high)


def changes_a_brief_or_a_limit(
    before: TripRequirements, after: TripRequirements, withdrawn: Sequence[str] = ()
) -> bool:
    """Whether a change of requirements changes an item's brief, or a limit: the items as
    wanted, with their parties; a wish withdrawn, since its items lose it (every item, for a
    wish judged across the trip); or a budget."""
    return bool(withdrawn) or before.items != after.items or before.budgets != after.budgets


def suggestions(
    requirements: TripRequirements,
    *,
    wishes: Sequence[Wish],
    nearest_sums: Sequence[Decimal] | None,
    check: Callable[[TripRequirements], str | None],
) -> list[Suggestion]:
    """The list of suggestions, in its fixed order, at most twelve.

    `wishes` are the wishes in force, in order. `nearest_sums` holds each budget's sum for the
    nearest combination, given when no combination is valid for the firm limits. `check` holds
    the rules of a request: None when requirements pass them, otherwise the reason. Every
    suggestion states its ids withdrawn: the one id of the wish left out, and none for any
    other. A suggestion failing the rules, changing no brief and no limit, or equal to one
    listed before it in its requirements and its ids withdrawn is not listed.
    """
    listed: list[Suggestion] = []
    for label, summary, change in _candidates(requirements, wishes, nearest_sums):
        after = revised(requirements, change)
        withdrawn = [change.wish] if isinstance(change, WithoutWish) else []
        if not changes_a_brief_or_a_limit(requirements, after, withdrawn):
            continue
        if check(after) is not None:
            continue
        if any(
            earlier.requirements == after and earlier.withdrawn_wishes == withdrawn
            for earlier in listed
        ):
            continue
        listed.append(
            Suggestion(label=label, summary=summary, requirements=after, withdrawn_wishes=withdrawn)
        )
        if len(listed) == AT_MOST_LISTED:
            break
    return listed


def _candidates(
    requirements: TripRequirements, wishes: Sequence[Wish], nearest_sums: Sequence[Decimal] | None
) -> Iterator[tuple[str, str, Change]]:
    if nearest_sums is not None:
        moved = moved_limits(requirements, nearest_sums)
        if moved.moves:
            yield *_limits_said(requirements, moved), moved
    for item in requirements.items:
        if item.wanted.kind == "stay" and rooms(item) > 1:
            fewer = rooms(item) - 1
            label = f"One room fewer in stay {item.item}"
            summary = (
                f"Stay {item.item} in {fewer} room{'s' if fewer > 1 else ''}, not {fewer + 1}."
            )
            yield label, summary, FewerRooms(item.item)
    found = links(requirements)
    for item in requirements.items:
        together = items_words(sorted(closure(found, item.item)))
        for days, word in ((-1, "earlier"), (1, "later")):
            label = f"{together.capitalize()} a day {word}"
            summary = f"Every date of {together}, one day {word}."
            yield label, summary, Shift(item.item, days)
    for item in requirements.items:
        if item.wanted.kind == "flights":
            for place, journey in enumerate(item.wanted.journeys):
                named = f"journey {place + 1} of item {item.item}"
                first, last = window(_wider_journey(item, place).wanted.journeys[place])
                label = f"A day more either way for {named}"
                summary = f"{named.capitalize()} may depart from {first} to {last}."
                yield label, summary, WiderJourney(item.item, place)
        else:
            ends = {link.end for link in links_of(found, item.item)}
            for end, verb in (("arriving", "check in"), ("leaving", "check out")):
                if end in ends:
                    continue
                first, last = own_window(_wider_end(item, end).wanted, end)
                label = f"A day more either way to {verb} at stay {item.item}"
                summary = f"Stay {item.item} may {verb} from {first} to {last}."
                yield label, summary, WiderStayEnd(item.item, end)
    for wish in wishes:
        label = f"Without the wish: {wish.words}"
        summary = f'The parties\' wishes without "{wish.words}".'
        yield label, summary, WithoutWish(wish.id)


def moved_limits(requirements: TripRequirements, sums: Sequence[Decimal]) -> MovedLimits:
    """Every firm limit passed by a combination's sums, each moved to its sum: a highest total
    raised, a lowest total lowered."""
    moves = []
    for budget, total in zip(requirements.budgets, sums, strict=True):
        most, least = budget.at_most, budget.at_least
        if most is not None and most.firm and total > most.amount.amount:
            moves.append(MovedLimit(coverage(budget.covers), "at_most", total))
        if least is not None and least.firm and total < least.amount.amount:
            moves.append(MovedLimit(coverage(budget.covers), "at_least", total))
    return MovedLimits(tuple(moves))


def soft_limits(requirements: TripRequirements) -> dict[LimitName, Money]:
    """Every soft limit in force, by its name, with its amount."""
    return {
        (coverage(budget.covers), end): limit.amount
        for budget in requirements.budgets
        for end, limit in (("at_most", budget.at_most), ("at_least", budget.at_least))
        if limit is not None and not limit.firm
    }


def passed_and_unchanged(
    requirements: TripRequirements, passed: Sequence[BrokenLimit]
) -> frozenset[LimitName]:
    """The soft limits in force standing as they were when an option passed them: `passed` holds
    that option's `broken_limits`. The same end of the same budget, of the same amount and still
    soft, is unchanged, and an item added to the trip since changes no budget; another amount, or
    a limit made firm, is a changed budget."""
    in_force = soft_limits(requirements)
    named = {(coverage(each.covers), each.end): each.limit for each in passed}
    return frozenset(name for name, amount in named.items() if in_force.get(name) == amount)


def wishes_stated_since(
    approved: Sequence[Wish], in_force: Sequence[Wish]
) -> dict[int, tuple[str, ...]]:
    """The items asked about since an approval, each with the ids of the wishes stated on it
    since, from the wishes of the revision approved and those in force. A wish in force is stated
    since on an item where no wish of its id, with the same words and the same strength, applied
    to that item when the option was approved: it is new, changed, or applied to one more item.
    This compares two stored records under one id, their words as one value, and reads no meaning
    in the words. A wish on the whole trip and a wish withdrawn name no item, and who asks a wish
    does not count."""
    before = {
        (wish.id, wish.words, wish.strength, item) for wish in approved for item in _applied(wish)
    }
    since: dict[int, list[str]] = {}
    for wish in in_force:
        for item in _applied(wish):
            if (wish.id, wish.words, wish.strength, item) not in before:
                since.setdefault(item, []).append(wish.id)
    return {item: tuple(ids) for item, ids in sorted(since.items())}


def _applied(wish: Wish) -> list[int]:
    """The items a wish applies to, by number: none for a wish on the whole trip."""
    return wish.applies_to.items if wish.applies_to.kind == "items" else []


def _limits_said(requirements: TripRequirements, moved: MovedLimits) -> tuple[str, str]:
    said = []
    for move in moved.moves:
        budget = budget_on(requirements, move.coverage)
        limit = getattr(budget, move.end)
        currency = limit.amount.currency
        end = "highest" if move.end == "at_most" else "lowest"
        verb = "raised" if move.end == "at_most" else "lowered"
        said.append(
            (
                f"the {end} total of {budget_name(budget.covers)}",
                verb,
                money_words(limit.amount.amount, currency),
                money_words(move.amount, currency),
            )
        )
    if len(said) == 1:
        ((limit, verb, _, now),) = said
        action = "Raise" if verb == "raised" else "Lower"
        label = f"{action} {limit} to {now}"
    else:
        label = f"Move {len(said)} firm limits to the sums of the nearest trip"
    summary = "; ".join(f"{limit} {verb} from {was} to {now}" for limit, verb, was, now in said)
    return label, summary[0].upper() + summary[1:] + "."


def coverage(covers: Covers) -> Coverage:
    """A budget's key: its kind, with its kinds or items sorted and each taken once. The key
    reads no item of the trip, so a budget on the stays and a budget on the items of the stays
    have two keys; the rule of one budget on any set of items refuses a trip holding both."""
    match covers.kind:
        case "everything":
            return ("everything", ())
        case "kinds":
            return ("kinds", tuple(sorted(set(covers.kinds))))
        case "items":
            return ("items", tuple(sorted(set(covers.items))))
        case _:
            raise ValueError(f"a budget covers no {covers.kind!r}")


def budget_name(covers: Covers) -> str:
    """A budget's name: its key (`coverage`) in words. "the whole trip"; "the flights", "the
    stays", or "the flights and the stays"; or its items, "item 5" or "items 4 and 5", those
    absent from the trip too, since a reason may name a budget naming one. No two keys have one
    name, and a trip holds no two budgets on the same items, so the name names one budget."""
    return _named(coverage(covers))


def _named(key: Coverage) -> str:
    kind, parts = key
    match kind:
        case "everything":
            return "the whole trip"
        case "kinds":
            names = {"flights": "the flights", "stay": "the stays"}
            return " and ".join(names[part] for part in parts)
        case "items":
            return items_words(list(parts))
        case _:
            raise ValueError(f"a budget covers no {kind!r}")


def budget_on(requirements: TripRequirements, key: Coverage) -> Budget:
    """The budget of the requirements whose coverage has the key given, however its `covers`
    orders or repeats its kinds or items. Raises `ValueError` where no budget has the key."""
    for budget in requirements.budgets:
        if coverage(budget.covers) == key:
            return budget
    raise ValueError(f"no budget on {_named(key)}")


def limit_passed(budget: Budget, end: Limit, amount: Decimal) -> str:
    """A firm limit passed by a combination, named by its budget, with the combination's sum:
    "the firm highest total of the stays, 500.00 USD, at 580.00 USD"."""
    limit = getattr(budget, end)
    currency = limit.amount.currency
    said = "highest" if end == "at_most" else "lowest"
    return (
        f"the firm {said} total of {budget_name(budget.covers)}, "
        f"{money_words(limit.amount.amount, currency)}, at {money_words(amount, currency)}"
    )


def items_words(items: list[int]) -> str:
    """Items by number, in words: "item 2", or "items 1, 2 and 3"."""
    if len(items) == 1:
        return f"item {items[0]}"
    return "items " + ", ".join(str(n) for n in items[:-1]) + f" and {items[-1]}"


def money_words(amount: Decimal, currency: str) -> str:
    """An amount in words, to the cent, with its currency: "1,250.00 USD"."""
    return f"{amount:,.2f} {currency}"
