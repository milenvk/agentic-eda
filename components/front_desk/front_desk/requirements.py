"""The Front Desk's own composing of a trip's structure, and of nothing else: the entries of the
trip tools, the trip in the form shown to the model, the requirements of a new trip, and the one
check of a whole trip, shared with a change (`operations.py`).

The entries. Each entry refuses an unknown key, so a misspelt key is sent back by the framework
and never dropped in silence. A new trip names every party by its name, since the call states
them all. The entry of an item of a change is generated from the entry of a new trip
(`numbered`): it names a party in force by its number (`parties`, `own_dates`) and a party added
by the same call by its name (`parties_added`). A whole entry is generated from its entry
(`whole`), every field required but `parties_added`, which names no party in force, and no
`budget`: a replacement states its part whole, and a field left out is sent back, never read as
a default. A stay states the window of each of its ends as two counts of days, in the form of a
journey's window, converted here to the contract's range dates and back.

The form shown. A trip is shown as its parts, each holding the key of its kind with its number or
its coverage, then the fields of its whole entry: its parties, its flights items, its stays, its
budgets for a target and its budgets on items. A party's name stands on the party alone: inside
an item, a party is named by its number. A part shown, less its first key, is a valid whole
entry, and one function (`shown`) gives the form to `get_trip`, to the list of trips, to the
comparison of a replacement, and to a tool's answer. Two facts of the contract are kept as stored
and not shown: a held infant's age (the count `infants_held` writes age 0) and the order of a
coverage as another writer listed it (a coverage is shown in the form of its key,
`coverage.key`).

The Front Desk checks no rule of the Trip: the Booking agent answers a request breaking one with
the reason. What is refused here is a call naming something absent or twice, a count below zero,
a limit stating neither end, and two exceptions, each for a reason of its own. Nothing dangling:
a party on no item, an item naming a party removed, and a budget naming an item leaving or
covering nothing are refused, since code mends no request by dropping a part not named by the
call. An impossible date: a date written by the call before the turn's day is refused
(`date_before_today`), since no trip is booked for a day gone, and two typed dates tell it with
no word read; a date on that day passes, and "after today" stays the Booking agent's rule, by
its own clock. The contract refuses the rest. The tool returns each to the model, with nothing
staged. Rooms, dates out of order, a window past three days and two budgets on the same items
are the contract's and the Booking agent's.

The numbers. On a new trip the parties and the items are numbered from 1, the flights first. Two
budgets of a new trip for one target are one budget, each end stated by the later one replacing.

Nothing of the Booking agent is imported: the two components share the contract and no
function.
"""

import typing
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, create_model
from travel_agency.events.booking import (
    Budget,
    Covers,
    Everything,
    Kinds,
    Party,
    TripItem,
    TripRequirements,
)

from . import coverage
from .causes import ToolCause, checked
from .sentences import ALL, Said

# --- the entries of the tools, as the model fills them


class Entry(BaseModel):
    """An entry of a tool: an unknown key is refused."""

    model_config = ConfigDict(extra="forbid")


class Total(Entry):
    """One end of a price range."""

    amount: str = Field(
        description='A decimal number of at most two places, written as text, such as "1200.00".'
    )
    firm: bool = Field(
        description="Whether this end binds: true for a bound not to pass, false for a liking."
    )


class Limit(Entry):
    """A price range: a currency, and a highest total, a lowest total, or both."""

    currency: str = Field(description="ISO 4217 code, such as USD.")
    at_most: Total | None = Field(default=None, description="The highest total. Null for none.")
    at_least: Total | None = Field(default=None, description="The lowest total. Null for none.")


# The targets of a budget stated by `request_trip` and added by `change_trip`; a replacement and
# a removal name one more, a budget on both kinds, stated by another writer alone.
Target = Literal["everything", "flights", "stays"]
TargetShown = Literal["everything", "flights", "stays", "flights_and_stays"]


class BudgetStated(Limit):
    """A budget for the whole trip, for the flights, or for the stays."""

    target: Target = Field(
        description="What the budget covers: every item, every flights item, or every stay."
    )


class ItemsBudget(Limit):
    """A budget on items of the trip."""

    items: list[int] = Field(
        description="The numbers of the items covered, as get_trip shows them. An item added by "
        "the same call has no number yet: its limit is stated on its own entry."
    )


class PartyStated(Entry):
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


class Journey(Entry):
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


class FlightsStated(Entry):
    """A flights item: one or more journeys in travel order, bought as one item."""

    parties: list[str] = Field(description="The names of the parties flying.")
    journeys: list[Journey] = Field(description="The journeys, in travel order.")
    budget: Limit | None = Field(
        default=None, description="The price range of this item alone. Null for none."
    )


class OwnDates(Entry):
    """A party of the stay staying on dates of its own, within the stay's."""

    party: str = Field(description="The name of a party of the stay, as named in parties.")
    from_date: date | None = Field(description="Its first date on the stay; null for check-in.")
    to_date: date | None = Field(description="Its last date on the stay; null for check-out.")


class OwnDatesNumbered(OwnDates):
    """A party in force on the stay staying on dates of its own, within the stay's."""

    party: int = Field(description="The number of a party in force on the stay, shown by get_trip.")


class StayStated(Entry):
    """A hotel stay in one city."""

    parties: list[str] = Field(description="The names of the parties staying.")
    own_dates: list[OwnDates] = Field(default=[], description="Each party on dates of its own.")
    city: str = Field(description="IATA city code, such as LIS.")
    check_in: date
    check_out: date
    check_in_days_before: int = Field(
        default=0, description="How many days earlier the check-in may be. 0 for none."
    )
    check_in_days_after: int = Field(
        default=0, description="How many days later the check-in may be. 0 for none."
    )
    check_out_days_before: int = Field(
        default=0, description="How many days earlier the check-out may be. 0 for none."
    )
    check_out_days_after: int = Field(
        default=0, description="How many days later the check-out may be. 0 for none."
    )
    rooms: int | None = Field(
        default=None, description="The number of rooms for the stay; null states none."
    )
    budget: Limit | None = Field(
        default=None, description="The price range of this item alone. Null for none."
    )


# --- the entries of a change and the whole entries, generated


def kept(info) -> object:
    """A field's declaration with its default, if it has one, and its description."""
    if info.is_required():
        return Field(description=info.description)
    return Field(default=info.default, description=info.description)


def numbered(entry: type[Entry], name: str, parties: str, parties_added: str) -> type[Entry]:
    """The entry of an item of a change, from the entry of an item of a new trip: `parties` holds
    the numbers of the parties in force, `parties_added` the names of the parties added by the
    same call, each with the description given, and `own_dates` names its party by number; every
    other field, its default and its description kept. Generated, so that no second copy of an
    entry is written by hand."""
    fields: dict = {}
    for field, info in entry.model_fields.items():
        if field == "parties":
            fields["parties"] = (list[int], Field(description=parties))
            fields["parties_added"] = (list[str], Field(default=[], description=parties_added))
        elif field == "own_dates":
            fields[field] = (list[OwnDatesNumbered], kept(info))
        else:
            fields[field] = (info.annotation, kept(info))
    return create_model(name, __base__=Entry, __doc__=entry.__doc__, **fields)


FlightsAdded = numbered(
    FlightsStated,
    "FlightsAdded",
    parties="The numbers of the parties in force flying. Parties booked apart may take one item.",
    parties_added="The names of parties added by this same call flying; empty for none.",
)
StayAdded = numbered(
    StayStated,
    "StayAdded",
    parties="The numbers of the parties in force staying. Parties booked apart may take one item.",
    parties_added="The names of parties added by this same call staying; empty for none.",
)


def twinned(annotation, twins: dict) -> object:
    """The annotation with each entry of `twins` replaced by its twin, inside a list too."""
    if annotation in twins:
        return twins[annotation]
    if typing.get_origin(annotation) is list:
        (inner,) = typing.get_args(annotation)
        if inner in twins:
            return list[twins[inner]]
    return annotation


def whole(
    entry: type[Entry], name: str, twins: dict | None = None, optional: tuple[str, ...] = ()
) -> type[Entry]:
    """The twin of an entry with every field required but those `optional`, which keep their
    default, its descriptions kept and no `budget`: a part stated whole, which loses no field by
    omission. Generated, so that no second copy of an entry is written by hand."""
    fields = {
        field: (
            twinned(info.annotation, twins or {}),
            kept(info) if field in optional else Field(description=info.description),
        )
        for field, info in entry.model_fields.items()
        if field != "budget"
    }
    return create_model(name, __base__=Entry, __doc__=entry.__doc__, **fields)


PartyWhole = whole(PartyStated, "PartyWhole")
JourneyWhole = whole(Journey, "JourneyWhole")
FlightsWhole = whole(
    FlightsAdded, "FlightsWhole", {Journey: JourneyWhole}, optional=("parties_added",)
)
StayWhole = whole(StayAdded, "StayWhole", optional=("parties_added",))
LimitWhole = whole(Limit, "LimitWhole")


# --- a refusal


class Refused(Exception):
    """A call refused by the Front Desk's code: its cause, set where the call is refused, and
    the sentence filled for the model. A plain string raises."""

    def __init__(self, cause: ToolCause, said: Said) -> None:
        if not isinstance(said, Said):
            raise TypeError(f"a refusal takes a sentence filled, and was given {type(said)}")
        super().__init__(said.text)
        self.cause = checked(cause)
        self.said = said


def refused(cause: ToolCause, sentence: str, **values) -> Refused:
    """The refusal of a cause, its sentence named in the module of sentences and filled."""
    return Refused(cause, ALL[sentence].of(**values))


def folded(name: str) -> str:
    """A party's name as compared: its case and the spaces around it are not read."""
    return name.strip().casefold()


# --- the form shown

# The coverage of each target, in the form of its key. The contract's kind of a stay is `stay`.
TARGETS: dict[str, Covers] = {
    "everything": Everything(kind="everything"),
    "flights": Kinds(kind="kinds", kinds=["flights"]),
    "stays": Kinds(kind="kinds", kinds=["stay"]),
    "flights_and_stays": Kinds(kind="kinds", kinds=["flights", "stay"]),
}
TARGET_OF: dict[coverage.Key, str] = {coverage.key(c): t for t, c in TARGETS.items()}


def days(later: date | None, earlier: date | None) -> int:
    """The days between two dates of a window, 0 where the window states none."""
    return 0 if later is None or earlier is None else (later - earlier).days


def party_shown(party: Party) -> dict:
    return {
        "party": party.party,
        "name": party.name,
        "adults": party.adults,
        "children": [child.age for child in party.children if child.own_seat],
        "infants_held": sum(1 for child in party.children if not child.own_seat),
    }


def journey_shown(journey) -> dict:
    return {
        "origin": journey.origin,
        "destination": journey.destination,
        "departure_date": journey.departure_date.isoformat(),
        "days_before": journey.days_before or 0,
        "days_after": journey.days_after or 0,
    }


def iso(day: date | None) -> str | None:
    return None if day is None else day.isoformat()


def item_shown(item: TripItem) -> dict:
    """An item as shown: its kind's key with its number, its parties by number, then its
    fields."""
    wanted = item.wanted
    parties = [part.party for part in item.parties]
    if wanted.kind == "flights":
        journeys = [journey_shown(journey) for journey in wanted.journeys]
        return {"flights": item.item, "parties": parties, "journeys": journeys}
    own = [
        {"party": part.party, "from_date": iso(part.from_date), "to_date": iso(part.to_date)}
        for part in item.parties
        if part.from_date is not None or part.to_date is not None
    ]
    return {
        "stay": item.item,
        "parties": parties,
        "own_dates": own,
        "city": wanted.city,
        "check_in": wanted.check_in.isoformat(),
        "check_out": wanted.check_out.isoformat(),
        "check_in_days_before": days(wanted.check_in, wanted.earliest_check_in),
        "check_in_days_after": days(wanted.latest_check_in, wanted.check_in),
        "check_out_days_before": days(wanted.check_out, wanted.earliest_check_out),
        "check_out_days_after": days(wanted.latest_check_out, wanted.check_out),
        "rooms": wanted.rooms,
    }


def limit_shown(budget: Budget) -> dict:
    """A budget's price range as a whole limit: its currency, and its two ends, each amount as
    the contract writes it."""
    ends = [end for end in (budget.at_most, budget.at_least) if end is not None]
    currency = ends[0].amount.currency if ends else None

    def end(limit) -> dict | None:
        return None if limit is None else {"amount": str(limit.amount.amount), "firm": limit.firm}

    return {"currency": currency, "at_most": end(budget.at_most), "at_least": end(budget.at_least)}


def budget_key(budget: Budget) -> tuple[str, object]:
    """A budget's key as a part: `budget` and its target, or `items_budget` and its items."""
    key = coverage.key(budget.covers)
    if key[0] == "items":
        return ("items_budget", list(key[1]))
    return ("budget", TARGET_OF[key])


def budget_shown(budget: Budget) -> dict:
    kind, named = budget_key(budget)
    return {kind: named, **limit_shown(budget)}


def shown(stated: TripRequirements) -> dict:
    """The trip's parts in the form shown, in the contract's order within each kind."""
    every = [budget_shown(budget) for budget in stated.budgets]
    return {
        "parties": [party_shown(party) for party in stated.parties],
        "flights": [item_shown(i) for i in stated.items if i.wanted.kind == "flights"],
        "stays": [item_shown(i) for i in stated.items if i.wanted.kind == "stay"],
        "budgets": [each for each in every if "budget" in each],
        "items_budgets": [each for each in every if "items_budget" in each],
    }


# --- the values of a call: counts and dates


def stay_counts(stay) -> list[tuple[str, int]]:
    return [
        (field, getattr(stay, field))
        for field in (
            "check_in_days_before",
            "check_in_days_after",
            "check_out_days_before",
            "check_out_days_after",
        )
    ]


def counted_party(party) -> None:
    """A party's count of held infants, 0 or more."""
    if party.infants_held < 0:
        raise refused("count_below_zero", "count_below_zero.infants", name=party.name.strip())


def counted_journeys(journeys) -> None:
    """Each journey's counts of days, 0 or more."""
    for journey in journeys:
        for field in ("days_before", "days_after"):
            if getattr(journey, field) < 0:
                raise refused(
                    "count_below_zero",
                    "count_below_zero.journey",
                    field=field,
                    origin=journey.origin,
                    destination=journey.destination,
                    date=journey.departure_date,
                )


def counted_stay(stay, named: int | str) -> None:
    """A stay's counts of days, 0 or more; `named` names the stay, by its number or its city."""
    for field, count in stay_counts(stay):
        if count < 0:
            raise refused("count_below_zero", "count_below_zero.stay", field=field, stay=named)


def dated(field: str, day: date | None, today: date) -> None:
    """A date written by the call, on the turn's day or later."""
    if day is not None and day < today:
        raise refused("date_before_today", "date_before_today", field=field, date=day, today=today)


def journeys_dated(journeys, today: date) -> None:
    for journey in journeys:
        dated("departure_date", journey.departure_date, today)


def stay_dated(stay, today: date) -> None:
    """A stay's two dates and its parties' own dates, each written by the call."""
    dated("check_in", stay.check_in, today)
    dated("check_out", stay.check_out, today)
    for own in stay.own_dates:
        dated("from_date", own.from_date, today)
        dated("to_date", own.to_date, today)


def is_flights(entry) -> bool:
    return "journeys" in type(entry).model_fields


# --- the contract's data of an entry


def party_of(number: int, entry, held: list[dict] | None = None) -> dict:
    """A party stated by a call: each child stated by its age with a seat of its own, and each
    infant held on a lap a child of age 0 with none, or those `held` where given."""
    children = [{"age": age, "own_seat": True} for age in entry.children]
    if held is None:
        held = [{"age": 0, "own_seat": False} for _ in range(entry.infants_held)]
    return {
        "party": number,
        "name": entry.name.strip(),
        "adults": entry.adults,
        "children": children + held,
    }


def journey_of(journey) -> dict:
    """A journey stated by a call, its window written as the contract's: a side of no day holds
    none, as a journey stating no window."""
    return {
        "origin": journey.origin,
        "destination": journey.destination,
        "departure_date": journey.departure_date,
        "days_before": journey.days_before or None,
        "days_after": journey.days_after or None,
    }


def check_in_of(stay) -> dict:
    """A stay's check-in with its window, as the contract's three dates."""
    before, after = stay.check_in_days_before, stay.check_in_days_after
    return {
        "check_in": stay.check_in,
        "earliest_check_in": stay.check_in - timedelta(days=before) if before else None,
        "latest_check_in": stay.check_in + timedelta(days=after) if after else None,
    }


def check_out_of(stay) -> dict:
    """A stay's check-out with its window, as the contract's three dates."""
    before, after = stay.check_out_days_before, stay.check_out_days_after
    return {
        "check_out": stay.check_out,
        "earliest_check_out": stay.check_out - timedelta(days=before) if before else None,
        "latest_check_out": stay.check_out + timedelta(days=after) if after else None,
    }


def wanted_of(entry) -> dict:
    """The `wanted` data of an item stated whole by a call, as the contract's."""
    if is_flights(entry):
        return {"kind": "flights", "journeys": [journey_of(each) for each in entry.journeys]}
    return {
        "kind": "stay",
        "city": entry.city,
        **check_in_of(entry),
        **check_out_of(entry),
        "rooms": entry.rooms,
    }


def participations(numbers: list[int], own: dict[int, tuple]) -> list[dict]:
    """An item's parties, each with its own dates as stated (`own`, by number), every other
    party's none."""
    return [
        {"party": number, "from_date": own.get(number, (None, None))[0],
         "to_date": own.get(number, (None, None))[1]}
        for number in numbers
    ]  # fmt: skip


def ends_of(stated, words: str) -> dict:
    """A limit's two ends as the contract's, each null where not stated; a limit stating neither
    end is refused, `words` naming its coverage."""
    if stated.at_most is None and stated.at_least is None:
        raise refused("limit_without_end", "limit_without_end", coverage=words)
    return {end: end_of(getattr(stated, end), stated.currency) for end in ("at_most", "at_least")}


def end_of(total: Total | None, currency: str) -> dict | None:
    if total is None:
        return None
    return {"amount": {"amount": total.amount, "currency": currency}, "firm": total.firm}


def written(key: coverage.Key) -> dict:
    """A coverage in the form of its key, as the contract's data."""
    kind, parts = key
    if kind == "everything":
        return {"kind": "everything"}
    if kind in ("kinds", "items"):
        return {"kind": kind, kind: list(parts)}
    raise coverage.unnamed(kind)


COVERS = TypeAdapter(Covers)


def covers_words(key: coverage.Key) -> str:
    """A coverage in words, from its key."""
    return coverage.words(COVERS.validate_python(written(key)))


# --- the whole trip


def contract(parties: list, items: list, budgets: list) -> TripRequirements:
    """The requirements composed, validated whole from their plain data: the contract's error
    names where it lies."""
    return TripRequirements.model_validate({"parties": parties, "items": items, "budgets": budgets})


def part_named(item: dict) -> Said:
    """An item of the trip as a fragment of a sentence."""
    return ALL[f"part.{item['wanted']['kind']}"].of(number=item["item"])


def checked_whole(
    parties: list[dict], items: list[dict], budgets: list[dict], removed: dict[int, str]
) -> None:
    """The one check of a whole trip, for a new trip and for a change, in this order: no item
    naming a party removed by the call (`removed`, by number, with the names), each party on an
    item, each budget on items naming items of the trip, and each budget for a kind covering an
    item of the trip. The first found is refused."""
    for item in items:
        for part in item["parties"]:
            if part["party"] in removed:
                raise refused(
                    "item_names_removed_party",
                    "item_names_removed_party",
                    name=removed[part["party"]],
                    item=part_named(item),
                )
    on_items = {part["party"] for item in items for part in item["parties"]}
    for party in parties:
        if party["party"] not in on_items:
            raise refused("party_on_no_item", "party_on_no_item", name=party["name"])
    kinds = {item["item"]: item["wanted"]["kind"] for item in items}
    for budget in budgets:
        # The coverage alone: the contract validates the whole budget, naming where it fails.
        key = coverage.key(COVERS.validate_python(budget["covers"]))
        kind, parts = key
        absent = [n for n in parts if n not in kinds] if kind == "items" else []
        if absent:
            raise refused(
                "budget_names_absent_item",
                "budget_names_absent_item",
                coverage=covers_words(key),
                number=absent[0],
            )
        if kind == "kinds" and not set(parts) & set(kinds.values()):
            raise refused(
                "budget_covers_nothing", "budget_covers_nothing", coverage=covers_words(key)
            )


def writer_of(writer: str | None, numbered: dict[str, int]) -> int | None:
    """The number of the party named as writing, by its name folded; None for none."""
    if writer is None or not writer.strip():
        return None
    number = numbered.get(folded(writer))
    if number is None:
        raise refused("writer_not_a_party", "writer_not_a_party", name=writer.strip())
    return number


# --- a new trip


def opened(
    parties: list[PartyStated],
    flights: list[FlightsStated],
    stays: list[StayStated],
    budgets: list[BudgetStated],
    writer: str | None,
    today: date,
) -> tuple[TripRequirements, int | None]:
    """The requirements of a new trip, and the number of the party writing, checked in this
    order: the names, the counts, the dates, the parties of each item, the limits, the whole
    trip, the contract, and the party writing."""
    numbered: dict[str, int] = {}
    for number, entry in enumerate(parties, 1):
        if folded(entry.name) in numbered:
            raise refused("name_taken", "name_taken.new", name=entry.name.strip())
        numbered[folded(entry.name)] = number
    for entry in parties:
        counted_party(entry)
    for entry in flights:
        counted_journeys(entry.journeys)
    for entry in stays:
        counted_stay(entry, entry.city)
    for entry in flights:
        journeys_dated(entry.journeys, today)
    for entry in stays:
        stay_dated(entry, today)
    entries = [*flights, *stays]
    items = [
        {"item": number, "wanted": wanted_of(entry), "parties": item_parties(entry, numbered)}
        for number, entry in enumerate(entries, 1)
    ]
    limits: dict[coverage.Key, dict] = {}
    for number, entry in enumerate(entries, 1):
        if entry.budget is not None:
            key = ("items", (number,))
            limits[key] = {"covers": written(key), **ends_of(entry.budget, covers_words(key))}
    for target in budgets:
        key = coverage.key(TARGETS[target.target])
        ends = ends_of(target, covers_words(key))
        if key in limits:
            limits[key].update({end: value for end, value in ends.items() if value is not None})
        else:
            limits[key] = {"covers": written(key), **ends}
    stated = [party_of(number, entry) for number, entry in enumerate(parties, 1)]
    checked_whole(stated, items, list(limits.values()), {})
    return contract(stated, items, list(limits.values())), writer_of(writer, numbered)


def item_parties(entry, numbered: dict[str, int]) -> list[dict]:
    """An item of a new trip's parties, named by their names, each once, with a stay's own
    dates, each of a party of the stay, named once."""
    numbers = []
    for name in entry.parties:
        number = numbered.get(folded(name))
        if number is None:
            raise refused("no_such_party", "no_such_party.name", name=name.strip())
        if number in numbers:
            raise refused("party_named_twice", "party_named_twice.name", name=name.strip())
        numbers.append(number)
    own = {}
    for each in getattr(entry, "own_dates", []):
        number = numbered.get(folded(each.party))
        if number is None or number not in numbers:
            raise refused("no_such_party", "no_such_party.own_dates_name", name=each.party.strip())
        if number in own:
            raise refused("party_named_twice", "party_named_twice.name", name=each.party.strip())
        own[number] = (each.from_date, each.to_date)
    return participations(numbers, own)
