"""The Front Desk's own composing of a trip's structure, and of nothing else: the requirements of a
new trip, built from `request_trip`'s lists, and the whole new requirements of a change, built
from the requirements read, by `change_trip`'s literal edits, in a fixed order.

The Front Desk checks no rule of the Trip: the Booking agent answers a request breaking one
with the reason. What is refused here is a call naming something absent (a party, an item, a
number), since no request can be composed from it, a party or an item named twice on one entry,
an item named twice in one list of edits, a move of no day, a window of a negative number of
days, and a limit stating neither end; the contract refuses the rest. The tool returns either to
the model, with nothing staged. No largest window is checked here: the Booking agent answers a
window beyond its rule with the reason.

The numbers. On a new trip the parties and the items are numbered from 1, the flights first.
On a change, a new party or item takes the next number never used in the trip, read by the
tool's own read of `TripsView` and never counted from the requirements in force, since a number
given once is never given again. The model writes an item's number only for an item of the
requirements read, in every call of a turn: the dates, the rooms and the limit of an item added
by a call are stated on the item's own entry.

The fixed order of a change: the removals (each party removed, taken off every item, an item
left with no party leaving with it, and each item removed), with the budgets on items dropped
by them; the parties added; the items added, each with its own budget; then the moves, the
windows, the rooms, the budgets for a target and the budgets on items; and last, the budgets
for a kind dropped by the removals. So an item left with no party by a party removed in a call
is absent for a party added by the same call.

The budgets. A coverage is written, matched and named by the Front Desk's key (`coverage.key`).
A budget stated on an item's own entry covers that item's number, given here. An entry of a
change meets the budget in force of the same key: each end stated replaces that end, an end not
stated stays, and the budget keeps its coverage as stored; with no such budget, one is added,
its coverage written in the form of the key. A removal: a removed item leaves every budget
naming it, and a budget left covering no item of the trip leaves the requirements, named by its
coverage before the removal; a budget for a kind leaves only where no item of that kind is left
once the items added by the call are in. Two budgets left on the same items are the Booking
agent's to refuse.

The party writing is named by the model and numbered here: a party of the call, a party of the
trip as read (one removed by the same call among them), or a party added by the call.

The composed requirements are validated whole, from their plain data, so that an edit of a
party, an item or a budget in force breaking the contract returns the contract's error, naming
its place.

The typed content of a request, for the tool's answer (design 06, What a staging tool answers):
for a new trip, its parties, each item by number and its budgets; for a change, what the request
holds against the trip in force, computed here from the call's edits: the parties added and
removed, the items added and leaving, the items moved, widened or given rooms, the budgets set
and dropped, and whether an approved trip is reopened. A content holds typed values alone: a
party's name as stated, numbers, codes, dates, and a coverage in the form of its key. Every stay
of a content states its rooms, the number or null, as `get_trip` shows them, so a number not
stated reads apart from a number stated; of the fields not stated, only a window is left out.

Nothing of the Booking agent is imported: the two components share the contract and no
function.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, Field
from travel_agency.events.booking import (
    Budget,
    Covers,
    Everything,
    Items,
    Kinds,
    Participation,
    Party,
    TripItem,
    TripRequirements,
)

from . import coverage
from .causes import ToolCause, checked

# --- the entries of the tools' lists, as the model fills them


class Total(BaseModel):
    """One end of a price range."""

    amount: str = Field(
        description='A decimal number of at most two places, written as text, such as "1200.00".'
    )
    firm: bool = Field(
        default=False,
        description="True where the customer states this end plainly, as a bound not to pass; "
        "false where a hedge softens it. A limit in force given a new amount alone keeps its "
        "firmness, as get_trip shows it.",
    )


class Limit(BaseModel):
    """A price range: a currency, and a highest total, a lowest total, or both."""

    currency: str = Field(description="ISO 4217 code, such as USD.")
    at_most: Total | None = Field(default=None, description="The highest total. Null for none.")
    at_least: Total | None = Field(default=None, description="The lowest total. Null for none.")


class BudgetStated(Limit):
    """A budget for the whole trip, for the flights, or for the stays."""

    target: Literal["everything", "flights", "stays"] = Field(
        description="What the budget covers: every item, every flights item, or every stay."
    )


class ItemsBudget(Limit):
    """A budget on items of the trip."""

    items: list[int] = Field(
        description="The numbers of the items covered, as get_trip shows them. An item added by "
        "the same call has no number yet: its limit is stated on its own entry."
    )


class PartyStated(BaseModel):
    """A party: one or more people making every journey and every stay of the trip together."""

    name: str = Field(description="The party's name, such as the first name of one of them.")
    adults: int = Field(description="People of 18 or older.")
    children: list[int] = Field(
        default=[],
        description="Each child's age in years at the end of the trip, each child with a seat "
        "of its own. Empty when there is none.",
    )
    infants_held: int = Field(
        default=0,
        description="How many infants under 2 are held on an adult's lap, with no seat of "
        "their own. 0 for none.",
    )


class PartyAdded(PartyStated):
    """A party joining the trip."""

    items: list[int] = Field(
        default=[],
        description="The numbers of the items of the trip joined by the party, as get_trip "
        "shows them. For an item added by the same call, the party is named on the item's own "
        "entry.",
    )


class Journey(BaseModel):
    """One journey, with or without connections."""

    origin: str = Field(description="IATA city or airport code, such as NYC.")
    destination: str = Field(description="IATA city or airport code, such as LIS.")
    departure_date: date
    days_before: int = Field(
        default=0, description="How many days earlier the journey may depart. 0 for none."
    )
    days_after: int = Field(
        default=0, description="How many days later the journey may depart. 0 for none."
    )


class FlightsStated(BaseModel):
    """A flights item: one or more journeys in travel order, bought as one item."""

    parties: list[str] = Field(description="The names of the parties flying.")
    journeys: list[Journey] = Field(description="The journeys, in travel order.")
    budget: Limit | None = Field(
        default=None, description="The price range of this item alone. Null for none."
    )


class StayStated(BaseModel):
    """A hotel stay in one city."""

    parties: list[str] = Field(description="The names of the parties staying.")
    city: str = Field(description="IATA city code, such as LIS.")
    check_in: date
    check_out: date
    rooms: int | None = Field(
        default=None, description="The number of rooms for the stay; null states none."
    )
    budget: Limit | None = Field(
        default=None, description="The price range of this item alone. Null for none."
    )


class ItemMoved(BaseModel):
    """An item moved in time, every date of it by the same number of days."""

    item: int = Field(description="The item's number, as get_trip shows it.")
    days: int = Field(description="Days later; a negative number for days earlier.")


class DatesWidened(BaseModel):
    """An item's dates made a window: each journey may start, and a stay begin and end, so
    many days earlier or later. A stay whose check-in or check-out falls on a journey of the
    trip's flights is widened only through the flights: the flights item is named, and never
    the stay. Its other end keeps its dates."""

    item: int = Field(description="The item's number, as get_trip shows it.")
    days: int = Field(description="Days each way, at least 1.")


class RoomsSet(BaseModel):
    """A stay's number of rooms."""

    item: int = Field(description="The stay's number, as get_trip shows it.")
    rooms: int


@dataclass(frozen=True)
class Edits:
    """The lists of one `change_trip` call."""

    remove_parties: list[str] = field(default_factory=list)
    remove_items: list[int] = field(default_factory=list)
    add_parties: list[PartyAdded] = field(default_factory=list)
    add_flights: list[FlightsStated] = field(default_factory=list)
    add_stays: list[StayStated] = field(default_factory=list)
    move_items: list[ItemMoved] = field(default_factory=list)
    widen_dates: list[DatesWidened] = field(default_factory=list)
    set_rooms: list[RoomsSet] = field(default_factory=list)
    set_budgets: list[BudgetStated] = field(default_factory=list)
    set_item_budgets: list[ItemsBudget] = field(default_factory=list)


# --- the start of a change, and its result


@dataclass(frozen=True)
class Start:
    """The start of a change: the requirements and their revision, of one read of
    `TripsView` or of the change staged by an earlier call of the turn, the next numbers never
    used, every party's number by its name, those read and those added, and the numbers of the
    items read: a call names no other number."""

    requirements: TripRequirements
    revision: int
    next_item: int
    next_party: int
    numbered: dict[str, int]
    approved: bool
    shown: frozenset[int]


@dataclass(frozen=True)
class Changed:
    """The whole new requirements of a change, the party writing, the items leaving with the
    removals, the change's typed content against the trip in force, and the start of a later
    call of the same turn."""

    requirements: TripRequirements
    written_by: int | None
    gone: list[TripItem]
    content: dict
    then: Start


class Refused(Exception):
    """A call naming something absent, or naming it twice, a move of no day, a window of a
    negative number of days, or a limit stating neither end: its cause, set where the call is
    refused, and what is wrong, for the model."""

    def __init__(self, cause: ToolCause, sentence: str) -> None:
        super().__init__(sentence)
        self.cause = checked(cause)


def folded(name: str) -> str:
    """A party's name as compared: its case and the spaces around it are not read."""
    return name.strip().casefold()


def start(read: dict) -> Start:
    """The start of a change, from one read of `TripsView`."""
    stated = TripRequirements.model_validate(
        {key: read[key] for key in ("parties", "items", "budgets")}
    )
    return Start(
        requirements=stated,
        revision=read["requirements_revision"],
        next_item=read["next_item"],
        next_party=read["next_party"],
        numbered={folded(party.name): party.party for party in stated.parties},
        approved=read["status"] == "approved",
        shown=frozenset(item.item for item in stated.items),
    )


# --- a new trip


def opened(
    parties: list[PartyStated],
    flights: list[FlightsStated],
    stays: list[StayStated],
    budgets: list[BudgetStated],
    writer: str | None,
) -> tuple[TripRequirements, int | None]:
    """The requirements of a new trip, and the number of the party writing."""
    numbered: dict[str, int] = {}
    stated = []
    for number, entry in enumerate(parties, 1):
        if folded(entry.name) in numbered:
            raise Refused(
                "name_taken",
                f"Two parties of the call have one name, {entry.name.strip()!r}: {ONE_NAME}",
            )
        numbered[folded(entry.name)] = number
        stated.append(party_of(number, entry))
    entries = [*flights, *stays]
    made = [item_of(number, entry, numbered) for number, entry in enumerate(entries, 1)]
    limits: list[Budget | dict] = []
    for number, entry in enumerate(entries, 1):
        if entry.budget is not None:
            limits = met(limits, Items(kind="items", items=[number]), entry.budget)
    for target in budgets:
        limits = met(limits, TARGETS[target.target], target)
    return whole(stated, made, limits), writer_of(writer, numbered)


def whole(parties: list, items: list, budgets: list) -> TripRequirements:
    """The requirements composed, validated whole from their plain data: an edit made in place
    is validated with the rest, and the contract's error names where it lies."""
    built = TripRequirements(parties=parties, items=items, budgets=budgets)
    return TripRequirements.model_validate(built.model_dump())


ONE_NAME = "give each party a name of its own, since an item names its parties by their names."


# A party and an item stated by a call are written as the contract's data and validated with
# the whole requirements, so that the contract's error names where it lies in them.


def party_of(number: int, entry: PartyStated) -> dict:
    """A party stated by a call: each child stated by its age with a seat of its own, and each
    infant held on a lap a child of age 0 with none."""
    if entry.infants_held < 0:
        raise Refused(
            "count_below_zero", f"infants_held of {entry.name.strip()!r} is a count, 0 for none."
        )
    children = [{"age": age, "own_seat": True} for age in entry.children]
    children += [{"age": 0, "own_seat": False} for _ in range(entry.infants_held)]
    return {
        "party": number,
        "name": entry.name.strip(),
        "adults": entry.adults,
        "children": children,
    }


def item_of(number: int, entry: FlightsStated | StayStated, numbered: dict[str, int]) -> dict:
    """An item stated by a call, its parties named by their names, each once."""
    named = [party_named(name, numbered) for name in entry.parties]
    for place, party in enumerate(named):
        if party in named[:place]:
            raise Refused(
                "party_named_twice",
                f"An item names the party {entry.parties[place].strip()!r} twice: name each "
                "party of an item once.",
            )
    parties = [{"party": party} for party in named]
    if isinstance(entry, FlightsStated):
        wanted = {"kind": "flights", "journeys": [journey_of(each) for each in entry.journeys]}
    else:
        wanted = entry.model_dump(include={"city", "check_in", "check_out", "rooms"})
        wanted["kind"] = "stay"
    return {"item": number, "wanted": wanted, "parties": parties}


def journey_of(journey: Journey) -> dict:
    """A journey stated by a call, its window written as the contract's: a side of no day
    holds none, as a journey stating no window."""
    for side in ("days_before", "days_after"):
        if getattr(journey, side) < 0:
            raise Refused(
                "count_below_zero",
                f"{side} of the journey {journey.origin} to {journey.destination} on "
                f"{journey.departure_date} counts days, 0 for none.",
            )
    return {
        **journey.model_dump(include={"origin", "destination", "departure_date"}),
        "days_before": journey.days_before or None,
        "days_after": journey.days_after or None,
    }


def party_named(name: str, numbered: dict[str, int]) -> int:
    number = numbered.get(folded(name))
    if number is None:
        raise Refused(
            "no_such_party",
            f"No party is named {name.strip()!r}: name each party of an item as the call's "
            "parties or get_trip name it.",
        )
    return number


def writer_of(writer: str | None, numbered: dict[str, int]) -> int | None:
    """The number of the party named as writing; None where none is named."""
    if writer is None or not writer.strip():
        return None
    number = numbered.get(folded(writer))
    if number is None:
        raise Refused(
            "writer_not_a_party",
            f"written_by names no party: {writer.strip()!r}. Name the customer's own party as the "
            "call or get_trip names it, or leave written_by out where the customer is no party "
            "of the trip.",
        )
    return number


# --- a change


def changed(start: Start, edits: Edits, writer: str | None) -> Changed:
    """The whole new requirements of a change, by the call's edits in the fixed order."""
    read, shown = start.requirements, start.shown

    # The removals, and the budgets on items dropped by them.
    leaving = {party_named(name, start_parties(read)) for name in edits.remove_parties}
    for number in edits.remove_items:
        present(number, {item.item: item for item in read.items}, shown)
    parties: list[Party | dict] = [party for party in read.parties if party.party not in leaving]
    items: dict[int, TripItem | dict] = {}
    gone: list[TripItem] = []
    for item in read.items:
        staying = [part for part in item.parties if part.party not in leaving]
        if not staying or item.item in edits.remove_items:
            gone.append(item)
        else:
            items[item.item] = item.model_copy(update={"parties": staying})
    kept, dropped = after_removal(read.budgets, gone)
    budgets: list[Budget | dict] = list(kept)

    # The parties added, each joining items in force.
    next_party, numbered = start.next_party, dict(start.numbered)
    names = {folded(party.name): party.party for party in parties}  # the parties in force
    for entry in edits.add_parties:
        if folded(entry.name) in names:
            raise Refused(
                "name_taken", f"A party named {entry.name.strip()!r} is on the trip: {ONE_NAME}"
            )
        number, next_party = next_party, next_party + 1
        names[folded(entry.name)] = numbered[folded(entry.name)] = number
        parties.append(party_of(number, entry))
        for place, joined in enumerate(entry.items):
            if joined in entry.items[:place]:
                raise Refused(
                    "item_named_twice",
                    f"The party {entry.name.strip()!r} joins item {joined} twice: name each item "
                    "once.",
                )
            item = present(joined, items, shown, joining=True)
            items[joined] = item.model_copy(
                update={"parties": [*item.parties, Participation(party=number)]}
            )

    # The items added, the flights first, each taking the next number never used, with its own
    # budget.
    next_item = start.next_item
    for entry in [*edits.add_flights, *edits.add_stays]:
        items[next_item] = item_of(next_item, entry, names)
        if entry.budget is not None:
            budgets = met(budgets, Items(kind="items", items=[next_item]), entry.budget)
        next_item += 1

    # The moves, the windows and the rooms, each of an item read and in force, named once in its
    # list.
    for name in ("move_items", "widen_dates", "set_rooms"):
        once(name, [entry.item for entry in getattr(edits, name)])
    for move in edits.move_items:
        if move.days == 0:
            raise Refused(
                "move_of_no_days",
                f"move_items for item {move.item} moves it by 0 days: state the days later, or a "
                "negative number for days earlier.",
            )
        items[move.item] = moved(present(move.item, items, shown), move.days)
    for window in edits.widen_dates:
        if window.days < 1:
            raise Refused(
                "window_below_one_day",
                f"widen_dates for item {window.item} takes days of at least 1.",
            )
        items[window.item] = widened(present(window.item, items, shown), window.days)
    for rooms in edits.set_rooms:
        item = present(rooms.item, items, shown)
        if item.wanted.kind != "stay":
            raise Refused(
                "rooms_on_flights", f"Rooms are set on a stay, and item {rooms.item} is flights."
            )
        items[rooms.item] = item.model_copy(
            update={"wanted": item.wanted.model_copy(update={"rooms": rooms.rooms})}
        )

    # The budgets for a target, then the budgets on items read and in force.
    for target in edits.set_budgets:
        budgets = met(budgets, TARGETS[target.target], target)
    for entry in edits.set_item_budgets:
        if not entry.items:
            raise Refused(
                "no_items_named",
                "An entry of set_item_budgets names no item: name the items covered by their "
                "numbers, as get_trip shows them.",
            )
        for number in entry.items:
            present(number, items, shown)
        budgets = met(budgets, Items(kind="items", items=entry.items), entry)

    # Last, a budget for a kind whose items the removals took leaves where no item of that kind
    # is left, the items added by the call among them.
    budgets, emptied = kinds_left(budgets, list(items.values()), gone)

    requirements = whole(parties, list(items.values()), budgets)
    then = Start(
        requirements, start.revision, next_item, next_party, numbered, start.approved, shown
    )
    set_keys = {coverage.key(TARGETS[target.target]) for target in edits.set_budgets}
    set_keys |= {coverage.key(Items(kind="items", items=e.items)) for e in edits.set_item_budgets}
    added_numbers = range(start.next_item, next_item)
    set_keys |= {
        coverage.key(Items(kind="items", items=[number]))
        for number, entry in zip(added_numbers, [*edits.add_flights, *edits.add_stays])
        if entry.budget is not None
    }
    names = {party.party: party.name for party in [*read.parties, *requirements.parties]}
    joining = {folded(entry.name): entry.items for entry in edits.add_parties}
    content = {
        "parties_added": [
            {**party_content(party), "items": joining[folded(party.name)]}
            for party in requirements.parties
            if party.party >= start.next_party
        ],
        "parties_removed": [party.name for party in read.parties if party.party in leaving],
        "items_added": [
            item_content(item, names) for item in requirements.items if item.item in added_numbers
        ],
        "items_leaving": [item_content(item, names) for item in gone],
        "items_moved": [{"item": move.item, "days": move.days} for move in edits.move_items],
        "dates_widened": [{"item": w.item, "days": w.days} for w in edits.widen_dates],
        "rooms_set": [{"item": rooms.item, "rooms": rooms.rooms} for rooms in edits.set_rooms],
        "budgets_set": [
            budget_content(budget)
            for budget in requirements.budgets
            if coverage.key(budget.covers) in set_keys
        ],
        "budgets_dropped": [coverage.words(covers_of(budget)) for budget in [*dropped, *emptied]],
        "reopens_approved_trip": start.approved,
    }
    return Changed(
        requirements=requirements,
        written_by=writer_of(writer, numbered),
        gone=list(gone),
        content=content,
        then=then,
    )


# --- the typed content of a request


def party_content(party: Party) -> dict:
    """A party as stated: its name, its adults, its children's ages, and its infants held."""
    return {
        "name": party.name,
        "adults": party.adults,
        "children": [child.age for child in party.children if child.own_seat],
        "infants_held": sum(1 for child in party.children if not child.own_seat),
    }


# The fields of an item's content left out where not stated: a journey's window and a stay's
# window. A null window means the date itself, with no range, so leaving it out loses nothing.
# Every other field is shown, null included, since its null says that none was stated: a stay's
# rooms read as null where none is stated, and as the number where one is.
LEFT_OUT_WHERE_NOT_STATED = frozenset(
    {
        "days_before",
        "days_after",
        "earliest_check_in",
        "latest_check_in",
        "earliest_check_out",
        "latest_check_out",
    }
)


def shown_fields(fields: dict) -> dict:
    """The fields given, those of the list above dropped where null."""
    return {
        name: value
        for name, value in fields.items()
        if value is not None or name not in LEFT_OUT_WHERE_NOT_STATED
    }


def item_content(item: TripItem, names: dict[int, str]) -> dict:
    """An item by its number, its kind, its places and dates, a stay's rooms, the number or
    null, and its parties by name."""
    wanted = shown_fields(item.wanted.model_dump(mode="json"))
    if item.wanted.kind == "flights":
        wanted["journeys"] = [shown_fields(journey) for journey in wanted["journeys"]]
    return {"item": item.item, **wanted, "parties": [names[part.party] for part in item.parties]}


def budget_content(budget: Budget) -> dict:
    """A budget as stated, its coverage in the form of its key."""
    return {
        **budget.model_dump(mode="json"),
        "covers": coverage.content(coverage.key(budget.covers)),
    }


def opened_content(stated: TripRequirements) -> dict:
    """A new trip's content: its parties, each item by number, and its budgets."""
    names = {party.party: party.name for party in stated.parties}
    return {
        "parties": [party_content(party) for party in stated.parties],
        "items": [item_content(item, names) for item in stated.items],
        "budgets": [budget_content(budget) for budget in stated.budgets],
    }


def joined(first: dict, second: dict) -> dict:
    """The content of one change request built by two calls of a turn: each list of the first
    and then of the second, a budget set by both the second's alone, and an approved trip
    reopened by either."""
    merged = {key: [*first[key], *second[key]] for key in first if isinstance(first[key], list)}
    later = {json_key(budget["covers"]) for budget in second["budgets_set"]}
    merged["budgets_set"] = [
        budget for budget in first["budgets_set"] if json_key(budget["covers"]) not in later
    ] + second["budgets_set"]
    merged["reopens_approved_trip"] = (
        first["reopens_approved_trip"] or second["reopens_approved_trip"]
    )
    return merged


def json_key(covers: dict) -> tuple:
    return tuple(sorted((key, str(value)) for key, value in covers.items()))


def once(name: str, numbers: list[int]) -> None:
    """Each item named once in one list of edits: an item named twice would be edited twice."""
    for place, number in enumerate(numbers):
        if number in numbers[:place]:
            raise Refused(
                "item_named_twice",
                f"{name} names item {number} twice: name each item once in a list.",
            )


def start_parties(read: TripRequirements) -> dict[str, int]:
    return {folded(party.name): party.party for party in read.parties}


def no_item(number: int) -> str:
    return (
        f"No item {number} is on the trip: name an item by its number as get_trip shows it. The "
        "dates, the rooms and the limit of an item added by this call are stated on its own entry."
    )


def present(
    number: int, items: dict[int, TripItem | dict], shown: frozenset[int], joining: bool = False
) -> TripItem:
    """The item of that number, read and in force at this point of the order, or what is
    wrong."""
    if number not in shown:
        raise Refused("no_such_item", no_item(number))
    if number in items:
        return items[number]
    absent = (
        f"Item {number} is absent: it leaves the trip with the removals of this change, which "
        "come before every addition and every other change."
    )
    if joining:
        absent += (
            " To put a new party on an item in place of another, add the new party to the item "
            "in one call, then remove the other party in a second call."
        )
    raise Refused("item_absent", absent)


# --- the budgets

# The coverage written for each target of the budgets' list, in the form of its key. The
# contract's kind of a stay is `stay`.
TARGETS: dict[str, Covers] = {
    "everything": Everything(kind="everything"),
    "flights": Kinds(kind="kinds", kinds=["flights"]),
    "stays": Kinds(kind="kinds", kinds=["stay"]),
}


def covers_of(budget: Budget | dict) -> Covers:
    return budget["covers"] if isinstance(budget, dict) else budget.covers


def met(budgets: list[Budget | dict], covers: Covers, stated: Limit) -> list[Budget | dict]:
    """The budgets after one entry. The budget of the entry's key takes each end stated, and
    keeps the other end and its coverage as stored; with no budget of that key, one is added,
    its coverage written in the form of the key. An entry stating neither end changes nothing,
    and is refused. The ends are validated with the whole requirements."""
    ends = {
        end: {"amount": {"amount": total.amount, "currency": stated.currency}, "firm": total.firm}
        for end, total in (("at_most", stated.at_most), ("at_least", stated.at_least))
        if total is not None
    }
    if not ends:
        raise Refused(
            "limit_without_end",
            f"The limit on {coverage.words(covers)} states neither end: state its highest total "
            "(at_most), its lowest total (at_least), or both. An end not stated stays as it is.",
        )
    key = coverage.key(covers)
    after, found = [], False
    for budget in budgets:
        if coverage.key(covers_of(budget)) == key:
            budget, found = {**dict(budget), **ends}, True
        after.append(budget)
    if not found:
        after.append({"covers": written(covers), **ends})
    return after


def written(covers: Covers) -> Covers:
    """A coverage in the form of its key: the kind, with its kinds or items sorted and each
    taken once."""
    kind, parts = coverage.key(covers)
    if kind == "everything":
        return Everything(kind="everything")
    if kind == "kinds":
        return Kinds(kind="kinds", kinds=list(parts))
    if kind == "items":
        return Items(kind="items", items=list(parts))
    raise coverage.unnamed(kind)


def after_removal(budgets: list[Budget], gone: list[TripItem]) -> tuple[list[Budget], list[Budget]]:
    """The budgets after the removal of the items gone, and the budgets on items dropped: a
    removed item leaves every budget naming it, and a budget on the removed items alone leaves.
    A budget for a kind is read last (`kinds_left`), once the items added are in."""
    removed = {item.item for item in gone}
    staying, dropped = [], []
    for budget in budgets:
        covers = budget.covers
        if covers.kind in ("everything", "kinds"):
            staying.append(budget)
            continue
        if covers.kind != "items":
            raise coverage.unnamed(covers.kind)
        left = [n for n in covers.items if n not in removed]
        if not left:
            dropped.append(budget)
        elif len(left) < len(covers.items):
            staying.append(budget.model_copy(update={"covers": Items(kind="items", items=left)}))
        else:
            staying.append(budget)
    return staying, dropped


def kind_of(item: TripItem | dict) -> str:
    return item["wanted"]["kind"] if isinstance(item, dict) else item.wanted.kind


def kinds_left(
    budgets: list[Budget | dict], kept: list[TripItem | dict], gone: list[TripItem]
) -> tuple[list[Budget | dict], list[Budget | dict]]:
    """The budgets after a removal took the last items of a kind, and the budgets dropped: a
    budget for kinds leaves where it covered an item gone and covers no item kept, the items
    added by the call among those kept."""
    kinds = {kind_of(item) for item in kept}
    taken = {item.wanted.kind for item in gone}
    staying, dropped = [], []
    for budget in budgets:
        covers = covers_of(budget)
        if covers.kind in ("everything", "items"):
            staying.append(budget)
            continue
        if covers.kind != "kinds":
            raise coverage.unnamed(covers.kind)
        emptied = not kinds.intersection(covers.kinds) and taken.intersection(covers.kinds)
        (dropped if emptied else staying).append(budget)
    return staying, dropped


def moved(item: TripItem, days: int) -> TripItem:
    """Every date of the item and its parties' own dates, so many days later."""
    shift = timedelta(days=days)

    def later(day: date | None) -> date | None:
        return None if day is None else day + shift

    parties = [
        part.model_copy(update={"from_date": later(part.from_date), "to_date": later(part.to_date)})
        for part in item.parties
    ]
    wanted = item.wanted
    if wanted.kind == "flights":
        journeys = [
            journey.model_copy(update={"departure_date": later(journey.departure_date)})
            for journey in wanted.journeys
        ]
        dates = {"journeys": journeys}
    else:
        names = ("check_in", "check_out", "earliest_check_in", "latest_check_in")
        names += ("earliest_check_out", "latest_check_out")
        dates = {name: later(getattr(wanted, name)) for name in names}
    return item.model_copy(update={"wanted": wanted.model_copy(update=dates), "parties": parties})


def widened(item: TripItem, days: int) -> TripItem:
    """The item's window so many days wider each way: each journey may start, and the stay
    begin and end, that much earlier or later than before."""
    wanted = item.wanted
    if wanted.kind == "flights":
        journeys = [
            journey.model_copy(
                update={
                    "days_before": (journey.days_before or 0) + days,
                    "days_after": (journey.days_after or 0) + days,
                }
            )
            for journey in wanted.journeys
        ]
        return item.model_copy(update={"wanted": wanted.model_copy(update={"journeys": journeys})})
    shift = timedelta(days=days)
    window = {
        "earliest_check_in": (wanted.earliest_check_in or wanted.check_in) - shift,
        "latest_check_in": (wanted.latest_check_in or wanted.check_in) + shift,
        "earliest_check_out": (wanted.earliest_check_out or wanted.check_out) - shift,
        "latest_check_out": (wanted.latest_check_out or wanted.check_out) + shift,
    }
    return item.model_copy(update={"wanted": wanted.model_copy(update=window)})
