"""The requirements as code changes them: the items a budget covers, `revised`, and the list of
suggestions shown to the proposing turn.

`revised` makes one change of requirements and keeps the links between a stay and its
journeys (`timeline.py`): a shift in days moves the item and every item reachable from it
through links, and a window a day wider widens one journey's window, so that a stay linked to
it follows, or a stay's own range at an end with no link. It serves the suggestions listed by
code and nothing else. A caller sending whole requirements composes them with code of its
own, as literal edits, and may so break a link.

The list of suggestions is computed for every proposing turn, in a fixed order and at most
twelve, each with the whole requirements computed for it and checked by the rules of a
request before it is listed, and each listed only when it changes an item's brief or a limit.
A soft limit raised is never listed: an option passing it is already a tradeoff, and taking
that option plans nothing.
"""

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from travel_agency.events.booking import Budget, Suggestion, TripItem, TripRequirements
from travel_agency.events.planning import Money

from .timeline import DAY, End, closure, links, links_of, own_window, window

MAX_WINDOW = 3  # days each way from the day asked for
AT_MOST_LISTED = 12

Limit = Literal["at_most", "at_least"]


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
    """One end of a budget moved to an amount."""

    budget: int  # the budget's position in the requirements, from 1
    end: Limit
    amount: Decimal


@dataclass(frozen=True)
class MovedLimits:
    """Firm limits moved, each to the sum of one combination."""

    moves: tuple[MovedLimit, ...]


@dataclass(frozen=True)
class WithoutWish:
    """The parties' free text without one of the wishes scoped from it."""

    wishes: tuple[str, ...]  # the wishes scoped from the free text, as recorded, in order
    wish: int  # the place of the wish left out, from 0


Change = Shift | WiderJourney | WiderStayEnd | FewerRooms | MovedLimits | WithoutWish


def covered(budget: Budget, requirements: TripRequirements) -> list[int]:
    """The items covered by a budget, however its `covers` is written."""
    covers = budget.covers
    if covers.kind == "everything":
        return [item.item for item in requirements.items]
    if covers.kind == "kinds":
        return [item.item for item in requirements.items if item.wanted.kind in covers.kinds]
    return [item.item for item in requirements.items if item.item in covers.items]


def rooms(item: TripItem) -> int:
    """A stay's rooms: the number stated, or one room per party of the item."""
    return item.wanted.rooms if item.wanted.rooms is not None else len(item.parties)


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
                budget = budgets[move.budget - 1]
                limit = getattr(budget, move.end)
                amount = Money(amount=move.amount, currency=limit.amount.currency)
                at = limit.model_copy(update={"amount": amount})
                budgets[move.budget - 1] = budget.model_copy(update={move.end: at})
            return requirements.model_copy(update={"budgets": budgets})
        case WithoutWish(wishes=wishes, wish=wish):
            kept = [text for place, text in enumerate(wishes) if place != wish]
            return requirements.model_copy(update={"preferences": "; ".join(kept)})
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


def changes_a_brief_or_a_limit(before: TripRequirements, after: TripRequirements) -> bool:
    """Whether a change of requirements changes an item's brief, or a limit: the items as
    wanted, with their parties and their own wishes; the parties' free text, since taking a
    change of it means scoping again; or a budget."""
    return (
        before.items != after.items
        or before.preferences != after.preferences
        or before.budgets != after.budgets
    )


def suggestions(
    requirements: TripRequirements,
    *,
    wishes: Sequence[str],
    nearest_sums: Sequence[Decimal] | None,
    check: Callable[[TripRequirements], str | None],
) -> list[Suggestion]:
    """The list of suggestions, in its fixed order, at most twelve.

    `wishes` are the wishes scoped from the free text, as recorded, in order. `nearest_sums`
    holds each budget's sum for the nearest combination, given when no combination is valid
    for the firm limits. `check` holds the rules of a request: None when requirements pass
    them, otherwise the reason. A suggestion failing them, changing no brief and no limit, or
    equal to one listed before it is not listed.
    """
    listed: list[Suggestion] = []
    for label, summary, change in _candidates(requirements, wishes, nearest_sums):
        after = revised(requirements, change)
        if not changes_a_brief_or_a_limit(requirements, after) or check(after) is not None:
            continue
        if any(earlier.requirements == after for earlier in listed):
            continue
        listed.append(Suggestion(label=label, summary=summary, requirements=after))
        if len(listed) == AT_MOST_LISTED:
            break
    return listed


def _candidates(
    requirements: TripRequirements, wishes: Sequence[str], nearest_sums: Sequence[Decimal] | None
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
    for place, text in enumerate(wishes):
        label = f"Without the wish: {text}"
        summary = f'The parties\' wishes without "{text}".'
        yield label, summary, WithoutWish(tuple(wishes), place)


def moved_limits(requirements: TripRequirements, sums: Sequence[Decimal]) -> MovedLimits:
    """Every firm limit passed by a combination's sums, each moved to its sum: a highest total
    raised, a lowest total lowered."""
    moves = []
    for position, (budget, total) in enumerate(zip(requirements.budgets, sums, strict=True), 1):
        most, least = budget.at_most, budget.at_least
        if most is not None and most.firm and total > most.amount.amount:
            moves.append(MovedLimit(position, "at_most", total))
        if least is not None and least.firm and total < least.amount.amount:
            moves.append(MovedLimit(position, "at_least", total))
    return MovedLimits(tuple(moves))


def _limits_said(requirements: TripRequirements, moved: MovedLimits) -> tuple[str, str]:
    said = []
    for move in moved.moves:
        budget = requirements.budgets[move.budget - 1]
        limit = getattr(budget, move.end)
        currency = limit.amount.currency
        end = "highest" if move.end == "at_most" else "lowest"
        verb = "raised" if move.end == "at_most" else "lowered"
        said.append(
            (
                f"the {end} total of {covering_words(budget, requirements)}",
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


def covering_words(budget: Budget, requirements: TripRequirements) -> str:
    """What a budget covers, in words: the trip, a kind, or the items by number."""
    covers = budget.covers
    if covers.kind == "everything":
        return "the trip"
    if covers.kind == "kinds":
        names = {"flights": "the flights", "stay": "the stays"}
        return " and ".join(names[kind] for kind in sorted(covers.kinds))
    return items_words(sorted(covered(budget, requirements)))


def items_words(items: list[int]) -> str:
    """Items by number, in words: "item 2", or "items 1, 2 and 3"."""
    if len(items) == 1:
        return f"item {items[0]}"
    return "items " + ", ".join(str(n) for n in items[:-1]) + f" and {items[-1]}"


def money_words(amount: Decimal, currency: str) -> str:
    """An amount in words, to the cent, with its currency: "1,250.00 USD"."""
    return f"{amount:,.2f} {currency}"
