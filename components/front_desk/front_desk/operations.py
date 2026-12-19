"""A change of a trip as operations over whole parts: the operations as the model writes them,
the whole new requirements of a `change_trip` call composed from the trip read, the change's
typed content, and the scope of a call.

An operation states one verb and, under it, one part by its kind: `add` a part not on the trip,
`replace` a part in force with the part stated whole, `remove` a part in force. A party and
an item are named by their number, a budget by its coverage (a target, or the numbers of its
items), and a wish in force by its id. Inside an item's entry, a party in force is named by its
number (`parties`, `own_dates`), and a party added by the same call by its name
(`parties_added`): a party's name is written on the party alone. No part is named by two
operations, so the operations of a call do not depend on their order.

No operation has a side effect. A removal takes the part out and nothing else; an addition takes the
next number never used, the parties and the items each in the order of the operations; a replacement
is compared with the part in force, both in the form shown (`requirements.shown`): a field equal
keeps its stored data, and a field differing is written from the entry. A stay's check-in is one
field with its two counts of days, and its check-out likewise. The journeys of a flights item are
compared by place where their count is equal, and written whole where it is not. A part named by no
operation is sent as stored, and nothing of it is read. The result is checked as one whole trip by
the check shared with a new trip (`requirements.checked_whole`), so a trip left with something
dangling is refused and never mended by code.

The pieces not known take null (`requirements.py`): the parts written by a change are each party,
stay and budget added or replaced, and an added item's own budget. A null among them is refused,
every such piece named in one refusal, before anything is composed; a stay written stating no rooms
where one adult stays, after the call's party operations, is given one room.

The flights items are written by code (`grouping.py`). The journeys of an addition of flights, and
those of a replacement of flights, are each one group. A group asked as one booking is one item,
and refused past the limit, by a sentence of its own where a budget covers its journeys alone
(`budgets_covering`); a group not asked as one booking is cut at the limit into the fewest
items. A journey written twice by the call, or equal to one of a flights item left in force by
the call, is refused (`grouping.written_once`). Each flights item in force named by a
replacement or a removal keeps its number on the item written holding most of its journeys, a
replacement's own on equal counts; an item written taking no number is an item added, and a
number taken by none is removed, so a split or a join keeps the number of the item keeping most
journeys, whichever way the call writes it. An addition's own
budget covers every item written from it, together, and is a part of its own, never written
over a budget in force; a budget on items in force and named by no operation follows its
journeys. A split or a join leaving the items of a budget so carried not whole is refused, and
so is code's cut leaving the items of a budget stated by the call not whole, its mend given by
the sentence `journeys_grouped_wrong.budget`. Two budgets left covering the same items,
whatever the form of each coverage, are refused by the check of the whole trip
(`budget_in_force`), as an addition of a budget for a coverage holding one: where an addition
takes the number of an item removed, its own budget meets the budget on that number.

The checks of a call run in this order, each refusal at its step: each operation's verb and kind; a
part named twice; the parts named; the pieces not known; the counts, the names and the dates; the
parties of each entry; the journeys written, each once, and those asked as one booking within the
limit; each limit's ends; the budgets carried; the whole trip; the contract; the stays' ends tied to
journeys; the difference; and the party writing. A date written by the call is a date of a part
added, or a date of a part replaced differing from the part in force: a date copied unchanged is not
refused, so a trip under way can still be changed.

The content is the difference between the trip in force and the requirements composed, both in
the form shown, computed from what is sent and never from the call's arguments: the parts added
and removed, shown whole; the parts replaced, each with a label of typed values and the fields
differing, as they were and as they now stand; the parts stated by a replacement exactly as they
stand; every party of the trip after the call by its number and name; whether words about wishes
are added; the ids of the wishes removed; whether an approved trip is reopened; and what code
filled: each group split at the limit, each stay written by the call and given one room, and each
budget on items whose coverage followed its journeys. The words of a wish are never repeated.

The scope of a call (`scope`) is the parts named by it and the count of its parts added, by
kind, the own budget of an item added among them. A later call of a turn for the same trip names
no part outside the scope of the call staged (`outside`): it corrects that change, and never
widens it. A wish's words are read with the spaces at their ends cut, and a wish of no words is
no part of a change.
"""

from collections import Counter
from dataclasses import dataclass, replace
from datetime import date
from typing import Literal

from pydantic import Field
from travel_agency.events.booking import Budget, Party, TripItem, TripRequirements
from travel_agency.events.planning import Money

from . import coverage, grouping, notifications
from .requirements import (
    ONE_BOOKING,
    TARGETS,
    BudgetStated,
    Entry,
    FlightsAdded,
    FlightsWhole,
    ItemsBudget,
    LimitWhole,
    PartyStated,
    PartyWhole,
    StayAdded,
    StayWhole,
    TargetShown,
    age_unknown,
    check_in_of,
    check_out_of,
    checked_whole,
    contract,
    counted_journeys,
    counted_party,
    counted_stay,
    covers_words,
    currency_unknown,
    dated,
    end_of,
    ends_of,
    folded,
    is_flights,
    item_shown,
    journey_of,
    journey_shown,
    journeys_dated,
    known,
    limit_shown,
    new_stay,
    participations,
    party_of,
    party_shown,
    refused,
    roomed,
    rooms_unknown,
    shown,
    stay_dated,
    tied,
    wanted_of,
    writer_of,
    written,
)
from .sentences import ALL, Said

# --- the operations, as the model writes them


class PartyReplaced(Entry):
    """A party in force, named by its number, and the party whole as it should now stand."""

    number: int = Field(description="The party's number, as get_trip shows it.")
    with_: PartyWhole = Field(
        alias="with",
        description="The party as get_trip shows it, less its first key, as it should now "
        "stand: every field stated.",
    )


class FlightsReplaced(Entry):
    """A flights item in force, named by its number, and the item whole as it should now
    stand."""

    number: int = Field(description="The item's number, as get_trip shows it.")
    one_booking: bool = Field(description=ONE_BOOKING)
    with_: FlightsWhole = Field(
        alias="with",
        description="The item as get_trip shows it, less its first key, as it should now stand: "
        "every field stated but parties_added. one_booking stands beside with, never in it.",
    )


class StayReplaced(Entry):
    """A stay in force, named by its number, and the stay whole as it should now stand."""

    number: int = Field(description="The stay's number, as get_trip shows it.")
    with_: StayWhole = Field(
        alias="with",
        description="The stay as get_trip shows it, less its first key, as it should now stand: "
        "every field stated but parties_added.",
    )


class BudgetReplaced(Entry):
    """A budget for a target in force, named by its target, and the budget as it should now
    stand."""

    target: TargetShown = Field(description="The budget's target, as get_trip shows it.")
    with_: LimitWhole = Field(
        alias="with",
        description="The budget's currency and both ends as they should now stand: an end "
        "stated null is removed.",
    )


class ItemsBudgetReplaced(Entry):
    """A budget on items in force, named by its items, and the budget as it should now stand."""

    items: list[int] = Field(description="The numbers of the items covered, as get_trip shows.")
    with_: LimitWhole = Field(
        alias="with",
        description="The budget's currency and both ends as they should now stand: an end "
        "stated null is removed.",
    )


class Add(Entry):
    """A part the trip does not hold, under its kind: one kind alone."""

    party: PartyStated | None = Field(
        default=None, description="A party joining the trip, named on each item it takes."
    )
    flights: FlightsAdded | None = Field(
        default=None, description="Flights, with a budget of their own where they have one."
    )
    stay: StayAdded | None = Field(
        default=None, description="A stay, with a budget of its own where it has one."
    )
    budget: BudgetStated | None = Field(
        default=None, description="A budget for a target holding none."
    )
    items_budget: ItemsBudget | None = Field(
        default=None, description="A budget on items in force, named by their numbers."
    )
    wish: str | None = Field(
        default=None,
        description="The words of one wish. Words of nothing but spaces add no wish.",
    )


class Replace(Entry):
    """A part in force, stated whole under its kind: one kind alone. A wish has no
    replacement."""

    party: PartyReplaced | None = Field(
        default=None,
        description="A party in force, named by its number.",
    )
    flights: FlightsReplaced | None = Field(
        default=None, description="A flights item in force, named by its number."
    )
    stay: StayReplaced | None = Field(
        default=None, description="A stay in force, named by its number."
    )
    budget: BudgetReplaced | None = Field(
        default=None, description="A budget for a target, named by its target."
    )
    items_budget: ItemsBudgetReplaced | None = Field(
        default=None, description="A budget on items, named by its items."
    )


class Remove(Entry):
    """A part in force to drop, under its kind, named as get_trip shows it: one kind alone."""

    party: int | None = Field(default=None, description="The number of a party leaving.")
    flights: int | None = Field(default=None, description="The number of a flights item.")
    stay: int | None = Field(default=None, description="The number of a stay.")
    budget: TargetShown | None = Field(default=None, description="The target of a budget.")
    items_budget: list[int] | None = Field(
        default=None, description="The numbers of the items covered by a budget."
    )
    wish: str | None = Field(default=None, description="The id of a wish in force.")


class Operation(Entry):
    """One change of one part: one verb, add, replace or remove, with one part under it."""

    add: Add | None = Field(default=None, description="A part the trip does not hold.")
    replace: Replace | None = Field(default=None, description="A part in force, stated whole.")
    remove: Remove | None = Field(default=None, description="A part in force to drop.")


Verb = Literal["add", "replace", "remove"]
Kind = Literal["party", "flights", "stay", "budget", "items_budget", "wish"]
VERBS: tuple[Verb, ...] = ("add", "replace", "remove")
KINDS: tuple[Kind, ...] = ("party", "flights", "stay", "budget", "items_budget", "wish")
ITEMS = ("flights", "stay")
BUDGETS = ("budget", "items_budget")


@dataclass(frozen=True)
class Named:
    """One operation as read: its place in the call, from 1, its verb, its kind, and what it
    holds under the kind."""

    place: int
    verb: Verb
    kind: Kind
    value: object

    @property
    def number(self) -> int:
        """The number of the party or the item replaced or removed."""
        return self.value if self.verb == "remove" else self.value.number


def no_words(operation: Operation) -> bool:
    """Whether an operation adds a wish of no words, its words read with the spaces at their ends
    cut: such a wish is no part of a change, wherever a call's operations are read."""
    added = operation.add
    return added is not None and added.wish is not None and not added.wish.strip()


def read(operations: list[Operation]) -> list[Named]:
    """Each operation's verb and kind, one of each; the refusal naming the first that is not. A
    wish's words are read with the spaces at their ends cut, and a wish of no words (`no_words`)
    is left out: it adds nothing to the request, the scope or the answer."""
    named = []
    for place, operation in enumerate(operations, 1):
        verbs = [verb for verb in VERBS if getattr(operation, verb) is not None]
        if not verbs:
            raise refused("operation_not_one", "operation_not_one.no_verb", place=place)
        if len(verbs) > 1:
            raise refused(
                "operation_not_one",
                "operation_not_one.two_verbs",
                place=place,
                verbs=notifications.joined(verbs),
            )
        (verb,) = verbs
        under = getattr(operation, verb)
        kinds = [kind for kind in KINDS if getattr(under, kind, None) is not None]
        if not kinds:
            raise refused("operation_not_one", "operation_not_one.no_kind", place=place, verb=verb)
        if len(kinds) > 1:
            raise refused(
                "operation_not_one",
                "operation_not_one.two_kinds",
                place=place,
                verb=verb,
                kinds=notifications.joined(kinds),
            )
        value = getattr(under, kinds[0])
        if verb == "add" and kinds[0] == "wish":
            if no_words(operation):
                continue
            value = value.strip()
        named.append(Named(place, verb, kinds[0], value))
    return named


# --- the start and the result


@dataclass(frozen=True)
class Start:
    """The trip read for a change: its requirements and their revision, the next numbers never
    used, whether it is approved, and the ids of its wishes in force."""

    requirements: TripRequirements
    revision: int
    next_item: int
    next_party: int
    approved: bool
    wishes: tuple[str, ...]


def start(trip: dict) -> Start:
    """The start of a change, from one read of `TripsView`."""
    stated = TripRequirements.model_validate(
        {key: trip[key] for key in ("parties", "items", "budgets")}
    )
    return Start(
        requirements=stated,
        revision=trip["requirements_revision"],
        next_item=trip["next_item"],
        next_party=trip["next_party"],
        approved=trip["status"] == "approved",
        wishes=tuple(wish["id"] for wish in trip["wishes"]),
    )


@dataclass(frozen=True)
class Changed:
    """The whole new requirements of a change, the party writing, the words of the wishes added,
    one a line, the ids of the wishes removed, and the change's typed content."""

    requirements: TripRequirements
    written_by: int | None
    preferences: str
    withdrawn: list[str]
    content: dict


def changed(begun: Start, named: list[Named], writer: str | None, today: date) -> Changed:
    """The whole new requirements of a change by the call's operations, as read, its content,
    and the party writing, named before the call or after it, the name after the call taking
    precedence."""
    made = composed(begun, named, today)
    stated = made.requirements
    said = [each.value for each in named if each.kind == "wish" and each.verb == "add"]
    preferences = "\n".join(said)  # the words of the wishes added, read stripped, one a line
    withdrawn = [each.value for each in named if each.kind == "wish" and each.verb == "remove"]
    replaced = {(each.kind, shown_key(each)) for each in named if each.verb == "replace"}
    content = told(begun, made, replaced, preferences, withdrawn)
    differs = content["added"] or content["replaced"] or content["removed"]
    if not (differs or preferences or withdrawn):
        raise refused("no_change", "no_change")
    writers = {folded(p.name): p.party for p in begun.requirements.parties}
    writers.update({folded(p.name): p.party for p in stated.parties})
    return Changed(
        requirements=stated,
        written_by=writer_of(writer, writers),
        preferences=preferences,
        withdrawn=withdrawn,
        content=content,
    )


def told(
    begun: Start, made: "Composed", replaced: set[tuple], preferences: str, withdrawn: list[str]
) -> dict:
    """A change's typed content, computed from the trip in force and the requirements composed:
    the difference, every party after the call by number and name, whether words about wishes
    are added, the ids of the wishes removed, whether an approved trip is reopened, and what code
    filled."""
    stated = made.requirements
    content = difference(shown(begun.requirements), shown(stated), replaced)
    content["party_names"] = [{"party": p.party, "name": p.name} for p in stated.parties]
    content["wishes_added"] = bool(preferences)
    content["wishes_removed"] = withdrawn
    content["reopens_approved_trip"] = begun.approved
    content["split_at_limit"] = made.split_at_limit
    content["rooms_filled"] = made.rooms_filled
    content["coverage_followed"] = made.coverage_followed
    return content


@dataclass(frozen=True)
class Composed:
    """The whole new requirements of a change, and what code filled, as the answer tells it:
    each group split at the limit (`grouping.split_at_limit`), the number of each stay written
    by the call and given one room (`roomed`), and each budget on items whose coverage followed
    its journeys, as it was and as it is (`carried`)."""

    requirements: TripRequirements
    split_at_limit: list[dict]
    rooms_filled: list[int]
    coverage_followed: list[dict]


def composed(begun: Start, named: list[Named], today: date) -> Composed:
    """The requirements composed from the trip read by the operations read, checked step by
    step and validated against the contract: the pieces not known (`pieces_known`), the flights
    items written by the flights operations and their numbers (`flown`), the stays, the budgets,
    the whole trip, the contract, and the stays' ends tied to journeys."""
    targeted(begun, named)
    stated, named = named, pieces_known(begun, named)
    roomed_places = {now.place for each, now in zip(stated, named) if now is not each}
    counted(named)
    after = parties_after(begun, named)
    dates_written(begun, named, today)
    resolved = {
        each.place: after.naming.resolved(entry_of(each))
        for each in named
        if each.kind in ITEMS and each.verb != "remove"
    }
    stored = begun.requirements
    items = {item.item: item.model_dump(mode="python") for item in stored.items}
    budgets = {coverage.key(b.covers): b.model_dump(mode="python") for b in stored.budgets}
    own_budgets = []  # each addition's own budget, a part of its own, never under a key above
    flights = flown(begun, named, resolved)
    flights_written(items, stored, flights, resolved)
    for each in named:
        if each.kind == "stay" and each.verb == "remove":
            del items[each.value]
        elif each.kind == "stay" and each.verb == "replace":
            stored_item = items_of(stored)[each.number]
            items[each.number] = item_replaced(stored_item, each.value.with_, resolved[each.place])
        elif each.kind == "stay":
            number = flights.written.numbers.stays[each.place]
            numbers, own = resolved[each.place]
            items[number] = {
                "item": number,
                "wanted": wanted_of(each.value),
                "parties": participations(numbers, own),
            }
        if each.kind in ITEMS and each.verb == "add" and each.value.budget is not None:
            key = ("items", own_items(each, flights))
            ends = ends_of(each.value.budget, covers_words(key))
            own_budgets.append((key, {"covers": written(key), **ends}))
        elif each.kind in BUDGETS:
            key = covered(each)
            if each.verb == "remove":
                del budgets[key]
            elif each.verb == "replace":
                budgets[key] = budget_replaced(budgets[key], each.value.with_, key)
            else:
                budgets[key] = {"covers": written(key), **ends_of(each.value, covers_words(key))}
    following = carried(budgets, own_budgets, stored, named, flights)
    every = (list(after.parties.values()), list(items.values()), following.budgets)
    checked_whole(*every, after.removed)
    requirements = contract(*every)
    tied(requirements, lambda number: stay_named(stored, items, number))
    packed = flights.written
    split = grouping.split_at_limit(packed.items, packed.numbers.items, flights.most)
    filled = sorted(
        each.number if each.verb == "replace" else packed.numbers.stays[each.place]
        for each in named
        if each.place in roomed_places
    )
    return Composed(requirements, split, filled, following.followed)


@dataclass(frozen=True)
class Flown:
    """The flights items written by a change: each flights operation by its place, the items
    with their numbers (`grouping.Written`), and the limit read for the call."""

    operations: dict[int, Named]
    written: grouping.Written
    most: int


def flown(begun: Start, named: list[Named], resolved: dict) -> Flown:
    """The items written by the call's flights additions and replacements, each one group, and
    their numbers: each journey written once (`grouping.written_once`), a group asked as one
    booking past the limit refused, and every other group cut at the limit."""
    stored = items_of(begun.requirements)
    in_force = {
        number: journeys_read(item.wanted.journeys, {part.party for part in item.parties})
        for number, item in stored.items()
        if item.wanted.kind == "flights"
    }
    most = grouping.limit()
    operations = {
        each.place: each for each in named if each.kind == "flights" and each.verb != "remove"
    }
    flights_named = {
        each.number for each in named if each.kind == "flights" and each.verb != "add"
    }
    written = {
        place: journeys_read(entry_of(each).journeys, set(resolved[place][0]))
        for place, each in operations.items()
    }
    left = {number: held for number, held in in_force.items() if number not in flights_named}
    grouping.written_once(written, left)
    for place, each in operations.items():
        if each.value.one_booking and len(written[place]) > most:
            raise past_the_limit(begun, named, each, len(written[place]), most)
    items = [
        item for place in operations for item in grouping.packed(written[place], place, most)
    ]
    numbers = grouping.numbered(
        {number: in_force[number] for number in flights_named},
        items,
        {each.number: each.place for each in operations.values() if each.verb == "replace"},
        begun.next_item,
        [each.place for each in named if each.kind == "stay" and each.verb == "add"],
    )
    return Flown(
        operations, grouping.Written(in_force, frozenset(flights_named), items, numbers), most
    )


def past_the_limit(begun: Start, named: list[Named], each: Named, count: int, most: int):
    """The refusal of a flights operation asked as one booking past the limit: by a sentence of
    its own where a budget covers its journeys, naming each such budget (`budgets_covering`)."""
    covering = budgets_covering(begun, named, each)
    if not covering:
        return refused(
            "journeys_grouped_wrong",
            "journeys_grouped_wrong.limit_change",
            place=each.place,
            count=count,
            most=most,
        )
    return refused(
        "journeys_grouped_wrong",
        "journeys_grouped_wrong.limit_change_budget",
        place=each.place,
        count=count,
        most=most,
        budget=notifications.joined([said.text for said in covering]),
    )


def budgets_covering(begun: Start, named: list[Named], each: Named) -> list[Said]:
    """The budgets covering the journeys of a flights operation alone, each as a fragment: an
    addition's own budget, or each budget on items in force naming the item replaced and not
    removed by the call. A budget for a target covers every item of its kind, however the
    journeys are booked, so it is none of them."""
    if each.verb == "add":
        return [] if each.value.budget is None else [ALL["added.budget.one"].of()]
    removed = {
        covered(other) for other in named if other.kind in BUDGETS and other.verb == "remove"
    }
    keys = [coverage.key(budget.covers) for budget in begun.requirements.budgets]
    return [
        ALL["part.budget"].of(coverage=covers_words(key))
        for key in keys
        if key[0] == "items" and each.number in key[1] and key not in removed
    ]


def flights_written(items: dict, stored: TripRequirements, flights: Flown, resolved: dict) -> None:
    """The flights items of a change written into `items`, by number: a number taken by no item
    removed, an item taking a number in force applied as the difference from that item, and an
    item added written whole from the journeys of its operation."""
    numbers = flights.written.numbers
    for number in numbers.removed:
        del items[number]
    for item, number in zip(flights.written.items, numbers.items):
        each = flights.operations[item.written_from]
        whole = entry_of(each)
        entry = whole.model_copy(update={"journeys": [whole.journeys[p - 1] for p in item.places]})
        if number in items:
            items[number] = item_replaced(items_of(stored)[number], entry, resolved[each.place])
        else:
            parties, own = resolved[each.place]
            items[number] = {
                "item": number,
                "wanted": wanted_of(entry),
                "parties": participations(parties, own),
            }


def journeys_read(journeys, parties: set[int]) -> list[grouping.Journey]:
    """Journeys as the grouping reads them, each place its index from 1."""
    return [
        grouping.Journey(j.origin, j.destination, j.departure_date, frozenset(parties), place)
        for place, j in enumerate(journeys, 1)
    ]


def own_items(each: Named, flights: Flown) -> tuple[int, ...]:
    """The numbers of the items written from an addition of an item, its own budget's."""
    numbers = flights.written.numbers
    if each.kind == "stay":
        return (numbers.stays[each.place],)
    return tuple(sorted(
        number
        for item, number in zip(flights.written.items, numbers.items)
        if item.written_from == each.place
    ))  # fmt: skip


@dataclass(frozen=True)
class Carried:
    """The budgets after a call, and each budget on items whose coverage followed its journeys,
    its items as they were and as they are."""

    budgets: list
    followed: list[dict]


def carried(
    budgets: dict, own_budgets: list, stored: TripRequirements, named: list[Named], flights: Flown
) -> Carried:
    """The budgets after the call: each budget on items in force and named by no operation
    following its journeys, each addition's own budget (`own_budgets`) as stated; the first with
    its items left not whole by a split or a join refused (`grouping.budgeted`). Two budgets on
    the same items are refused by the check of the whole trip (`checked_whole`). A coverage moved
    by its journeys is named as it was and as it is."""
    in_force = {coverage.key(budget.covers) for budget in stored.budgets}
    touched = {covered(each) for each in named if each.kind in BUDGETS}
    parts = [(key, data, key in in_force and key not in touched) for key, data in budgets.items()]
    parts += [(key, data, False) for key, data in own_budgets]
    on_items = [(key, follows) for key, _, follows in parts if key[0] == "items"]
    after = iter(
        grouping.budgeted(flights.written, [grouping.OnItems(key[1], f) for key, f in on_items])
    )
    every, followed = [], []
    for key, data, follows in parts:
        if key[0] == "items":
            now = next(after)
            if now != key[1]:  # a coverage not moved stays as stored, in its writer's order
                data = {**data, "covers": written(("items", now))}
                if follows:
                    followed.append({"was": list(key[1]), "now": list(now)})
        every.append(data)
    return Carried(every, followed)


def stay_named(stored: TripRequirements, items: dict, number: int) -> int | str:
    """A stay as a refusal names it: a stay in force by its number, a stay added by its city."""
    return number if number in items_of(stored) else items[number]["wanted"]["city"]


def entry_of(each: Named):
    """The entry of an item stated by an operation: added, or whole under `with`."""
    return each.value if each.verb == "add" else each.value.with_


def items_of(stated: TripRequirements) -> dict[int, TripItem]:
    return {item.item: item for item in stated.items}


# --- the parts named, and the targets


def covered(each: Named) -> coverage.Key:
    """The coverage key of a budget named by an operation."""
    if each.kind == "budget":
        target = each.value if each.verb == "remove" else each.value.target
        return coverage.key(TARGETS[target])
    numbers = each.value if each.verb == "remove" else each.value.items
    return ("items", tuple(sorted(set(numbers))))


def part_of(each: Named) -> tuple | None:
    """The part named by an operation: a party or an item by its number, a budget by its coverage,
    a wish removed by its id; None for an operation naming nothing in force (a party, an item or
    a wish added, and a budget on items naming no item)."""
    if each.kind == "wish":
        return ("wish", each.value) if each.verb == "remove" else None
    if each.kind in BUDGETS:
        key = covered(each)
        return None if key == ("items", ()) else ("budget", key)
    if each.verb == "add":
        return None
    return ("party" if each.kind == "party" else "item", each.number)


def part_said(each: Named) -> Said:
    """The part named by an operation, as a fragment of a sentence."""
    if each.kind == "wish":
        return ALL["part.wish"].of(id=each.value)
    if each.kind in BUDGETS:
        return ALL["part.budget"].of(coverage=covers_words(covered(each)))
    return ALL[f"part.{each.kind}"].of(number=each.number)


def listed_parties(parties: dict[int, str]) -> str:
    """Parties by name and number, as a list is read."""
    return notifications.joined(
        [ALL["listed.party"].of(name=name, number=number).text for number, name in parties.items()]
    )


def targeted(begun: Start, named: list[Named]) -> None:
    """Each part named by one operation alone, then each part named in force, or, for a budget
    added, not in force: the refusal naming the first that is not."""
    seen: dict[tuple, int] = {}
    for each in named:
        part = part_of(each)
        if part is None:
            continue
        if part in seen:
            raise refused(
                "part_named_twice",
                "part_named_twice",
                part=part_said(each),
                first=seen[part],
                second=each.place,
            )
        seen[part] = each.place
    stored = begun.requirements
    in_force = {coverage.key(budget.covers) for budget in stored.budgets}
    for each in named:
        if each.kind == "party" and each.verb != "add":
            parties = {party.party: party.name for party in stored.parties}
            if each.number not in parties:
                raise refused(
                    "no_such_party",
                    "no_such_party.number",
                    number=each.number,
                    parties=listed_parties(parties),
                )
        elif each.kind in ITEMS and each.verb != "add":
            item_in_force(stored, each.number, each.kind)
        elif each.kind in BUDGETS:
            budget_named(stored, each, in_force)
        elif each.kind == "wish" and each.verb == "remove" and each.value not in begun.wishes:
            if begun.wishes:
                ids = notifications.joined(list(begun.wishes))
                raise refused("no_such_wish", "no_such_wish.some", id=each.value, ids=ids)
            raise refused("no_such_wish", "no_such_wish.none", id=each.value)


def item_in_force(stored: TripRequirements, number: int, kind: str) -> None:
    """An item of the number named, of the kind named (`item` for a budget's, of either)."""
    items = items_of(stored)
    if number not in items:
        held = [
            ALL["listed.item"].of(kind=item.wanted.kind, number=item.item).text
            for item in stored.items
        ]
        raise refused(
            "no_such_item",
            "no_such_item",
            kind=kind,
            number=number,
            items=notifications.joined(held),
        )
    held_kind = items[number].wanted.kind
    if kind != "item" and held_kind != kind:
        raise refused(
            "not_that_kind",
            "not_that_kind",
            number=number,
            kind_in_force=held_kind,
            kind_named=kind,
        )


def budget_named(stored: TripRequirements, each: Named, in_force: set) -> None:
    """A budget named by its coverage: on items naming items in force, and in force for a
    replacement or a removal, not in force for an addition."""
    if each.kind == "items_budget":
        numbers = each.value if each.verb == "remove" else each.value.items
        if not numbers:
            raise refused("no_items_named", "no_items_named", place=each.place)
        for number in numbers:
            item_in_force(stored, number, "item")
    key = covered(each)
    if each.verb == "add" and key in in_force:
        raise refused("budget_in_force", "budget_in_force", coverage=covers_words(key))
    if each.verb != "add" and key not in in_force:
        raise refused("no_such_budget", "no_such_budget", coverage=covers_words(key))


# --- the pieces not known


def adults_after(begun: Start, named: list[Named]) -> tuple[dict[int, int], dict[str, int]]:
    """The adults of each party after the call's party operations: those in force by number,
    and those added by the call by their names, folded. A part named by no operation is not
    read."""
    in_force = {party.party: party.adults for party in begun.requirements.parties}
    added: dict[str, int] = {}
    for each in named:
        if each.kind != "party":
            continue
        if each.verb == "remove":
            in_force.pop(each.value, None)
        elif each.verb == "replace":
            in_force[each.number] = each.value.with_.adults
        else:
            added[folded(each.value.name)] = each.value.adults
    return in_force, added


def pieces_known(begun: Start, named: list[Named]) -> list[Named]:
    """The operations of a call, every piece of the parts written by it known: each child's age of a
    party added or replaced; the rooms of a stay added or replaced where more than one adult
    stays; and the currency of a budget added or replaced and of an added item's own budget. A
    stay written stating no rooms where one adult stays is given one room."""
    in_force, added = adults_after(begun, named)

    def staying(entry) -> int:
        numbers = set(entry.parties)
        names = {folded(name) for name in entry.parties_added}
        return sum(in_force.get(n, 0) for n in numbers) + sum(added.get(n, 0) for n in names)

    written = [each for each in named if each.verb != "remove"]
    pieces = [p for each in written if each.kind == "party" for p in age_unknown(entry_of(each))]
    for each in written:
        if each.kind == "stay":
            entry = entry_of(each)
            pieces += rooms_unknown(entry, staying(entry), stay_said(each))
    limits = [each.value for each in written if each.kind in BUDGETS and each.verb == "add"]
    limits += [each.value.with_ for each in written if each.kind in BUDGETS and each.verb != "add"]
    limits += [
        each.value.budget
        for each in written
        if each.kind in ITEMS and each.verb == "add" and each.value.budget is not None
    ]
    known(pieces + currency_unknown(limits))
    return [stay_roomed(each, staying) for each in named]


def stay_said(each: Named) -> Said:
    """A stay written by an operation as a refusal names it: replaced by its number, added by its
    city and dates."""
    if each.verb == "replace":
        return ALL["part.stay"].of(number=each.number)
    return new_stay(each.value)


def stay_roomed(each: Named, staying) -> Named:
    """An operation, a stay written by it given its rooms (`requirements.roomed`)."""
    if each.kind != "stay" or each.verb == "remove":
        return each
    entry = entry_of(each)
    now = roomed(entry, staying(entry))
    if now is entry:
        return each
    if each.verb == "add":
        return replace(each, value=now)
    return replace(each, value=each.value.model_copy(update={"with_": now}))


# --- the counts, the names and the dates


def counted(named: list[Named]) -> None:
    """Each count of the call 0 or more: the infants held, then the journeys' days, then the
    stays' days."""
    for each in named:
        if each.kind == "party" and each.verb != "remove":
            counted_party(entry_of(each))
    for each in named:
        if each.kind == "flights" and each.verb != "remove":
            counted_journeys(entry_of(each).journeys)
    for each in named:
        if each.kind == "stay" and each.verb != "remove":
            entry = entry_of(each)
            counted_stay(entry, entry.city if each.verb == "add" else each.number)


@dataclass(frozen=True)
class Naming:
    """The parties open to an item's entry, after the call's party operations: those in force
    by number, with their names, and those added by the call by their names, folded, with the
    numbers given to them."""

    in_force: dict[int, str]
    added: dict[str, int]

    def resolved(self, entry) -> tuple[list[int], dict[int, tuple]]:
        """An item's parties, those in force named in `parties`, then those added named in
        `parties_added`, each once, and a stay's own dates by the number of their party, each a
        party in force on the stay, named once."""
        for number in entry.parties:
            if number in self.in_force:
                continue
            if not self.in_force:  # every party in force removed by the call
                raise refused("no_such_party", "no_such_party.number_none", number=number)
            raise refused(
                "no_such_party",
                "no_such_party.number",
                number=number,
                parties=listed_parties(self.in_force),
            )
        for name in entry.parties_added:
            if folded(name) not in self.added:
                raise refused("no_such_party", "no_such_party.added", name=name.strip())
        for place, number in enumerate(entry.parties):
            if number in entry.parties[:place]:
                raise refused("party_named_twice", "party_named_twice.number", number=number)
        names = [folded(name) for name in entry.parties_added]
        for place, name in enumerate(names):
            if name in names[:place]:
                raise refused(
                    "party_named_twice",
                    "party_named_twice.name",
                    name=entry.parties_added[place].strip(),
                )
        numbers = [*entry.parties, *(self.added[name] for name in names)]
        own = {}
        for each in getattr(entry, "own_dates", []):
            if each.party not in entry.parties:
                raise refused("no_such_party", "no_such_party.own_dates_number", number=each.party)
            if each.party in own:
                raise refused("party_named_twice", "party_named_twice.number", number=each.party)
            own[each.party] = (each.from_date, each.to_date)
        return numbers, own


@dataclass(frozen=True)
class Parties:
    """The parties after a call's party operations, by number, as the contract's data; the
    parties removed, by number, with their names; and the naming of an item's parties."""

    parties: dict[int, dict]
    removed: dict[int, str]
    naming: Naming


def parties_after(begun: Start, named: list[Named]) -> Parties:
    """The parties removed, replaced and added, each added taking the next number never used, in
    the order of the operations; two parties of one name refused."""
    stored = {party.party: party for party in begun.requirements.parties}
    parties = {number: party.model_dump(mode="python") for number, party in stored.items()}
    removed: dict[int, str] = {}
    added: list[int] = []
    next_party = begun.next_party
    for each in named:
        if each.kind != "party":
            continue
        if each.verb == "remove":
            removed[each.value] = parties.pop(each.value)["name"]
        elif each.verb == "replace":
            parties[each.number] = party_replaced(stored[each.number], each.value.with_)
        else:
            parties[next_party] = party_of(next_party, each.value)
            added.append(next_party)
            next_party += 1
    taken: set[str] = set()
    for party in parties.values():
        if folded(party["name"]) in taken:
            raise refused("name_taken", "name_taken.change", name=party["name"])
        taken.add(folded(party["name"]))
    naming = Naming(
        in_force={n: p["name"] for n, p in parties.items() if n not in added},
        added={folded(parties[n]["name"]): n for n in added},
    )
    return Parties(parties=parties, removed=removed, naming=naming)


def dates_written(begun: Start, named: list[Named], today: date) -> None:
    """Each date written by the call on the turn's day or later: every date of an item added,
    and each date of an item replaced differing from the item in force."""
    items = items_of(begun.requirements)
    for each in named:
        if each.kind == "flights" and each.verb == "add":
            journeys_dated(each.value.journeys, today)
        elif each.kind == "stay" and each.verb == "add":
            stay_dated(each.value, today)
        elif each.kind in ITEMS and each.verb == "replace":
            for field, day in changed_dates(items[each.number], each.value.with_):
                dated(field, day, today)


def changed_dates(stored: TripItem, now) -> list[tuple[str, date]]:
    """The dates of an item replaced differing from the item in force: a journey's date against
    the journey at its place where the count of journeys is equal, and where it is not, against
    the dates of the journeys in force counted, each date in force copied once for each journey
    on it; a stay's check-in and check-out against its own; a party's own dates against that
    party's on the stay."""
    wanted = stored.wanted
    if is_flights(now):
        was = [journey.departure_date for journey in wanted.journeys]
        days = [journey.departure_date for journey in now.journeys]
        if len(was) == len(days):
            return [("departure_date", d) for d, w in zip(days, was) if d != w]
        copies = Counter(was)
        written_days = []
        for day in days:
            if copies[day]:
                copies[day] -= 1
            else:
                written_days.append(("departure_date", day))
        return written_days
    found = [("check_in", now.check_in)] * (now.check_in != wanted.check_in)
    found += [("check_out", now.check_out)] * (now.check_out != wanted.check_out)
    parts = {part.party: part for part in stored.parties}
    for own in now.own_dates:
        part = parts.get(own.party)
        for field in ("from_date", "to_date"):
            if getattr(own, field) != (None if part is None else getattr(part, field)):
                found.append((field, getattr(own, field)))
    return found


# --- a replacement, applied as its difference


def party_replaced(stored: Party, now) -> dict:
    """The party with each field differing from the entry written from it: a held infant's
    stored age kept while the count of held infants is unchanged."""
    was = party_shown(stored)
    data = stored.model_dump(mode="python")
    if now.name.strip() != was["name"]:
        data["name"] = now.name.strip()
    if now.adults != was["adults"]:
        data["adults"] = now.adults
    same_seated = list(now.children) == was["children"]
    if same_seated and now.infants_held == was["infants_held"]:
        return data
    seated = [child for child in data["children"] if child["own_seat"]]
    held = [child for child in data["children"] if not child["own_seat"]]
    if not same_seated:
        seated = [{"age": age, "own_seat": True} for age in now.children]
    if now.infants_held != was["infants_held"]:
        held = [{"age": 0, "own_seat": False} for _ in range(now.infants_held)]
    data["children"] = seated + held
    return data


def item_replaced(stored: TripItem, now, resolved: tuple[list[int], dict[int, tuple]]) -> dict:
    """The item with each field differing from the entry written from it: a party already on the
    item keeps its stored participation while its own dates are stated as they stand."""
    numbers, own = resolved
    data = stored.model_dump(mode="python")
    was = item_shown(stored)
    if numbers != was["parties"]:
        kept = {part["party"]: part for part in data["parties"]}
        data["parties"] = [kept.get(n, participations([n], {})[0]) for n in numbers]
    wanted = data["wanted"]
    if is_flights(now):
        journeys = [journey_shown(each) for each in now.journeys]
        if len(journeys) != len(was["journeys"]):
            wanted["journeys"] = [journey_of(each) for each in now.journeys]
            return data
        for place, (before, after) in enumerate(zip(was["journeys"], journeys)):
            if before != after:
                wanted["journeys"][place] = journey_of(now.journeys[place])
        return data
    stored_own = {
        part["party"]: (part["from_date"], part["to_date"])
        for part in data["parties"]
        if part["from_date"] is not None or part["to_date"] is not None
    }
    if own != stored_own:
        data["parties"] = participations([part["party"] for part in data["parties"]], own)
    if (now.check_in.isoformat(), now.check_in_days_before, now.check_in_days_after) != (
        was["check_in"], was["check_in_days_before"], was["check_in_days_after"]
    ):  # fmt: skip
        wanted.update(check_in_of(now))
    if (now.check_out.isoformat(), now.check_out_days_before, now.check_out_days_after) != (
        was["check_out"], was["check_out_days_before"], was["check_out_days_after"]
    ):  # fmt: skip
        wanted.update(check_out_of(now))
    if now.city != was["city"]:
        wanted["city"] = now.city
    if now.rooms != was["rooms"]:
        wanted["rooms"] = now.rooms
    return data


def budget_replaced(stored: dict, now, key: coverage.Key) -> dict:
    """The budget with each end differing from the entry written from it, compared as amounts,
    and its coverage as stored; a currency changed writes both ends. An amount is validated as
    it is compared, so its contract's error is returned here."""
    was = limit_shown(Budget.model_validate(stored))
    ends_of(now, covers_words(key))
    data = dict(stored)
    for end in ("at_most", "at_least"):
        total = getattr(now, end)
        stated = None
        if total is not None:
            amount = str(Money(amount=total.amount, currency=now.currency).amount)
            stated = {"amount": amount, "firm": total.firm}
        if now.currency != was["currency"] or stated != was[end]:
            data[end] = end_of(total, now.currency)
    return data


# --- the difference

SECTIONS = (
    ("parties", "party"),
    ("flights", "flights"),
    ("stays", "stay"),
    ("budgets", "budget"),
    ("items_budgets", "items_budget"),
)

# The label of a part replaced, of typed values: a party's name, a stay's city, a flights item's
# route (`route`), and a budget's currency, so each amount differing reads with its currency.
LABELS = {
    "party": ("name",),
    "stay": ("city",),
    "flights": (),
    "budget": ("currency",),
    "items_budget": ("currency",),
}


def keyed(part: dict, kind: str) -> object:
    key = part[kind]
    return tuple(key) if isinstance(key, list) else key


def shown_key(each: Named) -> object:
    """The key of a part replaced, as the form shown writes it."""
    if each.kind == "budget":
        return each.value.target
    if each.kind == "items_budget":
        return covered(each)[1]
    return each.number


def difference(before: dict, after: dict, replaced: set[tuple]) -> dict:
    """The parts added, replaced and removed between two trips in the form shown, and the parts
    named by a replacement and stated exactly as they stand."""
    added, changes, removed, same = [], [], [], []
    for section, kind in SECTIONS:
        was = {keyed(part, kind): part for part in before[section]}
        now = {keyed(part, kind): part for part in after[section]}
        added += [part for key, part in now.items() if key not in was]
        removed += [part for key, part in was.items() if key not in now]
        for key, part in now.items():
            if key in was and part != was[key]:
                changes.append(change_of(kind, was[key], part))
            elif key in was and (kind, key) in replaced:
                same.append({kind: part[kind]})
    return {"added": added, "replaced": changes, "removed": removed, "no_difference": same}


def change_of(kind: str, was: dict, now: dict) -> dict:
    """A part replaced: its key, its label, and the fields differing, as they were and are."""
    told = {kind: now[kind], **{label: now[label] for label in LABELS[kind]}}
    if kind == "flights":
        told["route"] = [[j["origin"], j["destination"]] for j in now["journeys"]]
    before, after = {}, {}
    for field, value in now.items():
        if field == kind or value == was[field]:
            continue
        if field == "journeys" and len(value) == len(was[field]):
            before[field], after[field] = journeys_differing(was[field], value)
        else:
            before[field], after[field] = was[field], value
    return {**told, "was": before, "now": after}


def journeys_differing(was: list[dict], now: list[dict]) -> tuple[list, list]:
    """The journeys differing, by their place from 1, with their fields differing."""
    before, after = [], []
    for place, (old, new) in enumerate(zip(was, now), 1):
        fields = [field for field in new if new[field] != old[field]]
        if fields:
            before.append({"journey": place, **{f: old[f] for f in fields}})
            after.append({"journey": place, **{f: new[f] for f in fields}})
    return before, after


# --- the scope of a call

ADDED = ("party", "flights", "stay", "wish")  # the kinds of a part added, which names nothing


@dataclass(frozen=True)
class Scope:
    """What a call names: each part named, by its key (`part_of`), as a fragment, and the count
    of the parts added, by kind, an item added with its own budget counting a budget added."""

    parts: dict[tuple, Said]
    added: dict[str, int]


def scope(named: list[Named]) -> Scope:
    """The scope of a call's operations, as read."""
    parts = {part_of(each): part_said(each) for each in named if part_of(each) is not None}
    added: Counter = Counter()
    for each in named:
        if each.verb == "add" and each.kind in ADDED:
            added[each.kind] += 1
            if each.kind in ITEMS and each.value.budget is not None:
                added["budget"] += 1
    return Scope(parts=parts, added=dict(added))


def added_said(kind: str, count: int) -> Said:
    """The parts of a kind added, as a fragment."""
    if count == 1:
        return ALL[f"added.{kind}.one"].of()
    return ALL[f"added.{kind}.many"].of(count=count)


def parts_named(held: Scope) -> list[Said]:
    """The parts of a scope as fragments: each part named, then the parts added by kind."""
    return [*held.parts.values(), *(added_said(kind, n) for kind, n in held.added.items())]


def outside(later: Scope, staged: Scope) -> list[Said]:
    """What a later call names outside the scope of the call staged, as fragments: each part
    named by no operation of the staged call, then, for each kind added more often, the parts
    added beyond it."""
    beyond = [said for part, said in later.parts.items() if part not in staged.parts]
    for kind, count in later.added.items():
        surplus = count - staged.added.get(kind, 0)
        if surplus > 0:
            beyond.append(added_said(kind, surplus))
    return beyond
