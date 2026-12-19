"""The right calls of a change, for the dry run: each call of `change_trip` generated from the
requirements expected after the change, the trip in force, and the parts operated on.

A change is written once, as a `Change`: its reason, the parts operated on (`Op`, a verb, a kind
and the part), the flights items the customer asked to be one booking, the customer's new words
about wishes, the ids of the wishes withdrawn, and the party writing by its name. Every part
added or replaced is stated as the requirements expected hold it, so a script states the
requirements once, in its reference, and the dry run proves the change expected statable in the
tool's form. A flights item added or replaced states whether it was asked as one booking; a stay
where one adult stays states its rooms where the customer's words state them, and none where they
state none and it holds one, since the tools give it one room (`rooms_of`).

The form is the tool's, written here from its contract and not taken from the Front Desk: no
function of the Front Desk is used, so a form read otherwise by the Front Desk fails the dry
run. A party is named by its number, an item by its number, a budget by its target or by the
numbers of its items, and a wish in force by its id. Inside an item's entry, a party in force
is named by its number (`parties`, `own_dates`) and a party added by the same call by its name
(`parties_added`, left out where there is none). A part replaced is stated whole; an item added
holding a budget on it alone states that budget on its own entry.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Literal

from travel_agency.events.booking import Budget, Party, PriceLimit, TripItem, TripRequirements

Verb = Literal["add", "replace", "remove"]
Kind = Literal["party", "flights", "stay", "budget", "items_budget"]
Target = Literal["everything", "flights", "stays", "flights_and_stays"]


@dataclass(frozen=True)
class Op:
    """One part operated on: a party or an item by its number in the requirements expected (or
    in force, for a removal), a budget for a target by its target, a budget on items by the
    numbers of its items."""

    verb: Verb
    kind: Kind
    part: int | Target | tuple[int, ...]


def added(kind: Kind, part: int | Target | tuple[int, ...]) -> Op:
    return Op("add", kind, part)


def replaced(kind: Kind, part: int | Target | tuple[int, ...]) -> Op:
    return Op("replace", kind, part)


def removed(kind: Kind, part: int | Target | tuple[int, ...]) -> Op:
    return Op("remove", kind, part)


@dataclass(frozen=True)
class Change:
    """A change asked by the customer: its reason, the parts operated on, the flights items
    added or replaced and asked by the customer as one booking and the stays added or replaced
    whose rooms the customer's words state (each by their numbers in the requirements expected),
    the new words about wishes, the ids of the wishes withdrawn, and the party writing by its
    name (None where the change names none)."""

    reason: str
    ops: tuple[Op, ...] = ()
    one_booking: tuple[int, ...] = ()
    rooms_said: tuple[int, ...] = ()
    wishes: str | None = None
    withdrawn: tuple[str, ...] = ()
    written_by: str | None = "Anna"


# --- the values of a part, in the tool's form


def total(end: PriceLimit | None) -> dict | None:
    return None if end is None else {"amount": f"{end.amount.amount:.2f}", "firm": end.firm}


def limit_of(budget: Budget) -> dict:
    """A budget's ends, each stated, an end not held as null."""
    ends = [end for end in (budget.at_most, budget.at_least) if end is not None]
    return {
        "currency": ends[0].amount.currency,
        "at_most": total(budget.at_most),
        "at_least": total(budget.at_least),
    }


def target_of(budget: Budget) -> Target | None:
    """The target of a budget on everything or on kinds; None for a budget on items."""
    covers = budget.covers
    match covers.kind:
        case "everything":
            return "everything"
        case "kinds":
            kinds = set(covers.kinds)
            if kinds == {"flights", "stay"}:
                return "flights_and_stays"
            return "flights" if kinds == {"flights"} else "stays"
        case "items":
            return None
        case _:
            raise ValueError(f"no coverage of the kind {covers.kind!r}")


def items_of(budget: Budget) -> tuple[int, ...] | None:
    """The items of a budget on items, in order; None for a budget for a target."""
    return tuple(budget.covers.items) if budget.covers.kind == "items" else None


def party_stated(party: Party) -> dict:
    """A party whole: its name, its adults, the ages of its children with a seat of their own,
    and its infants held."""
    return {
        "name": party.name,
        "adults": party.adults,
        "children": [child.age for child in party.children if child.own_seat],
        "infants_held": sum(not child.own_seat for child in party.children),
    }


def days(later: date | None, earlier: date | None) -> int:
    return 0 if later is None or earlier is None else (later - earlier).days


def item_parties(item: TripItem, names: dict[int, str], in_force: set[int]) -> dict:
    """An item's parties: those in force by number, those added by the call by name, where
    there are any."""
    stated: dict = {"parties": [t.party for t in item.parties if t.party in in_force]}
    new = [names[t.party] for t in item.parties if t.party not in in_force]
    if new:
        stated["parties_added"] = new
    return stated


def flights_stated(item: TripItem, names: dict[int, str], in_force: set[int]) -> dict:
    return {
        **item_parties(item, names, in_force),
        "journeys": [
            {
                "origin": journey.origin,
                "destination": journey.destination,
                "departure_date": journey.departure_date.isoformat(),
                "days_before": journey.days_before or 0,
                "days_after": journey.days_after or 0,
            }
            for journey in item.wanted.journeys
        ],
    }


def rooms_of(item: TripItem, adults: Mapping[int, int], said: bool) -> int | None:
    """A stay's rooms as a call states them: none where one adult stays (children not counted),
    the stay holds one room and the customer's words state no rooms (`said`), since the tools
    give such a stay one room; else its rooms."""
    staying = sum(adults[taking.party] for taking in item.parties)
    return None if staying == 1 and item.wanted.rooms == 1 and not said else item.wanted.rooms


def stay_stated(
    item: TripItem,
    names: dict[int, str],
    in_force: set[int],
    adults: dict[int, int],
    rooms_said: bool,
) -> dict:
    wanted = item.wanted
    return {
        **item_parties(item, names, in_force),
        "own_dates": [
            {
                "party": taking.party,
                "from_date": None if taking.from_date is None else taking.from_date.isoformat(),
                "to_date": None if taking.to_date is None else taking.to_date.isoformat(),
            }
            for taking in item.parties
            if taking.from_date is not None or taking.to_date is not None
        ],
        "city": wanted.city,
        "check_in": wanted.check_in.isoformat(),
        "check_out": wanted.check_out.isoformat(),
        "check_in_days_before": days(wanted.check_in, wanted.earliest_check_in),
        "check_in_days_after": days(wanted.latest_check_in, wanted.check_in),
        "check_out_days_before": days(wanted.check_out, wanted.earliest_check_out),
        "check_out_days_after": days(wanted.latest_check_out, wanted.check_out),
        "rooms": rooms_of(item, adults, rooms_said),
    }


# --- an operation


def the_party(expected: TripRequirements, number: int) -> Party:
    found = [party for party in expected.parties if party.party == number]
    if not found:
        raise ValueError(f"the trip expected holds no party {number}")
    return found[0]


def the_item(expected: TripRequirements, number: int, kind: Kind) -> TripItem:
    found = [item for item in expected.items if item.item == number]
    if not found:
        raise ValueError(f"the trip expected holds no {kind} {number}")
    if found[0].wanted.kind != kind:
        raise ValueError(f"item {number} of the trip expected is no {kind} item")
    return found[0]


def the_budget(expected: TripRequirements, op: Op) -> Budget:
    if op.kind == "budget":
        found = [budget for budget in expected.budgets if target_of(budget) == op.part]
    else:
        found = [budget for budget in expected.budgets if items_of(budget) == tuple(op.part)]
    if len(found) != 1:
        raise ValueError(f"the trip expected holds no one {op.kind} {op.part}")
    return found[0]


def named(op: Op) -> dict:
    """How an operation names its part: a party or an item by its number, a budget for a target
    by its target, a budget on items by the numbers of its items."""
    match op.kind:
        case "party" | "flights" | "stay":
            return {"number": op.part}
        case "budget":
            return {"target": op.part}
        case "items_budget":
            return {"items": list(op.part)}
        case _:
            raise ValueError(f"no part of the kind {op.kind!r}")


def operation(
    op: Op,
    in_force: TripRequirements,
    expected: TripRequirements,
    one_booking: bool,
    rooms_said: bool,
) -> dict:
    """One operation, its part stated as the requirements expected hold it, a flights item with
    whether it was asked as one booking, a stay with its rooms where the words state them."""
    if op.verb == "remove":
        (part,) = named(op).values()
        return {"remove": {op.kind: part}}
    names = {party.party: party.name for party in expected.parties}
    adults = {party.party: party.adults for party in expected.parties}
    held = {party.party for party in in_force.parties}
    match op.kind:
        case "party":
            stated = party_stated(the_party(expected, op.part))
        case "flights":
            stated = flights_stated(the_item(expected, op.part, "flights"), names, held)
        case "stay":
            item = the_item(expected, op.part, "stay")
            stated = stay_stated(item, names, held, adults, rooms_said)
        case "budget" | "items_budget":
            stated = limit_of(the_budget(expected, op))
        case _:
            raise ValueError(f"no part of the kind {op.kind!r}")
    asked = {"one_booking": one_booking} if op.kind == "flights" else {}
    if op.verb == "replace":
        return {"replace": {op.kind: {**named(op), **asked, "with": stated}}}
    stated.update(asked)
    if op.kind in ("flights", "stay"):
        own = [budget for budget in expected.budgets if items_of(budget) == (op.part,)]
        if own:
            stated["budget"] = limit_of(own[0])
    elif op.kind in ("budget", "items_budget"):
        stated = {**named(op), **stated}
    return {"add": {op.kind: stated}}


def change_call(
    change: Change, reference: str, in_force: TripRequirements, expected: TripRequirements
) -> dict:
    """The call of `change_trip` making the change on the trip `reference`, from its
    requirements in force to those expected: each part operated on, then the new words about
    wishes, then each wish withdrawn by its id. A flights item named as asked as one booking,
    or a stay named with its rooms said, neither added nor replaced by the change, is refused."""
    for kind, named_items, as_what in (
        ("flights", change.one_booking, "as one booking the flights items"),
        ("stay", change.rooms_said, "with their rooms said the stays"),
    ):
        written = {op.part for op in change.ops if op.kind == kind and op.verb != "remove"}
        if not set(named_items) <= written:
            raise ValueError(
                f"the change {change.reason!r} names {as_what} "
                f"{sorted(set(named_items) - written)}, neither added nor replaced by it"
            )
    operations = [
        operation(
            op, in_force, expected, op.part in change.one_booking, op.part in change.rooms_said
        )
        for op in change.ops
    ]
    if change.wishes:
        operations.append({"add": {"wish": change.wishes}})
    operations += [{"remove": {"wish": id}} for id in change.withdrawn]
    if not operations:
        raise ValueError(f"the change {change.reason!r} holds no operation")
    return called(reference, change.reason, operations, change.written_by)


def words_call(reference: str, reason: str, words: str, written_by: str | None) -> dict:
    """A change of the customer's new words about wishes alone, on the trip `reference`: an
    earlier turn's call, on a trip that no script reads."""
    return called(reference, reason, [{"add": {"wish": words}}], written_by)


def called(reference: str, reason: str, operations: list[dict], written_by: str | None) -> dict:
    arguments = {
        "trip_reference": reference,
        "reason": reason,
        "operations": operations,
        "written_by": written_by,
    }
    return {"name": "change_trip", "arguments": arguments}
