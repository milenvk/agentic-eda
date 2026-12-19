"""The Front Desk's own composing of a trip's structure, and of nothing else: the entries of the
trip tools, the trip in the form shown to the model, the requirements of a new trip, and the one
check of a whole trip, shared with a change (`operations.py`).

The entries. Each entry refuses an unknown key, so a misspelt key is sent back by the framework
and never dropped in silence. A new trip names every party by its name, since the call states
them all. It states its journeys, each with its parties, and a group of them only where the
customer asks (`FlightsGroup`): its flights items are computed from them (`grouping.py`). A
group, a flights addition and a flights replacement each state whether the customer asked that
their journeys be one booking (`one_booking`, one field and one description on the three). The
entry of an item of a change is generated from the entry of an item, `FlightsStated` or
`StayStated` (`numbered`): it names a party in force by its number (`parties`, `own_dates`) and a
party added by the same call by its name (`parties_added`). A whole entry is generated from its
entry (`whole`), every field required but `parties_added`, which names no party in force, and
none of the fields standing beside the part, never in it (`ASKED_BESIDE`: an item's own budget
and `one_booking`): a replacement states its part whole, and a field left out is sent
back, never read as a default. A stay states the window of each of its ends as two counts of
days, in the form of a journey's window, converted here to the contract's range dates and
back.

The form shown. A trip is shown as its parts, each holding the key of its kind with its number or
its coverage, then the fields of its whole entry: its parties, its flights items, its stays, its
budgets for a target and its budgets on items. A party's name stands on the party alone: inside
an item, a party is named by its number. A part shown, less its first key, is a valid whole
entry, and one function (`shown`) gives the form to `get_trip`, to the list of trips, to the
comparison of a replacement, and to a tool's answer. Two facts of the contract are kept as stored
and not shown: a held infant's age (the count `infants_held` writes age 0) and the order of a
coverage as another writer listed it (a coverage is shown in the form of its key,
`coverage.key`).

The Front Desk checks two rules of the Trip. The link rule of a stay's ends: at an end tied to
a journey, a stay states no window of its own, since the booking desk moves that end with the
journey (`stay_window_at_tied_end`, `tied`). And no two budgets on the same items: each budget is
read as the set of items it covers, whatever the form of its coverage, so a budget on an item and
a budget for its kind holding that item alone are two budgets on one item (`budget_in_force`,
`checked_whole`). Two journeys able to be one end's journey are not refused here: the Booking
agent answers them, and a request breaking any other rule of the Trip, with the reason. What is
refused here is a call naming something absent or twice, a count below zero, a limit stating
neither end, a new trip stating one journey twice, a change writing one journey twice or one of
a flights item left in force by it, a group asked of no journey or of two sets of parties,
journeys asked as one booking past the limit, and a split or a join leaving a budget's items not
whole (`grouping.py`), and two exceptions, each for a reason of its own. Nothing dangling: a
party on no item, an item naming a party removed, and a budget naming an item leaving or
covering nothing are refused, since code mends no request by
dropping a part not named by the call. An impossible date: a date written by the call before the
turn's day is refused (`date_before_today`), since no trip is booked for a day gone, and two
typed dates tell it with no word read; a date on that day passes, and "after today" stays the
Booking agent's rule, by its own clock. The contract refuses the rest. The tool returns each to
the model, with nothing staged. Rooms below one, dates out of order and a window past three days
are the contract's and the Booking agent's.

The pieces not known. A stay's rooms, a child's age, a limit's currency and a new trip's `budgets`
each take null for "not known", and none has a default: `budgets` empty is the word that there is
none. Before anything of a call is composed, the nulls of the parts written by it are collected and
refused once (`piece_unknown`), naming each piece: rooms where more than one adult stays, children
not counted; and `budgets` null only where the call states no budget anywhere, since a budget on a
stay or a group answers the question. A stay written stating no rooms where one adult stays is given
one room (`roomed`), and the tool's answer names it (`rooms_filled`), so the record of what was sent
marks it as arranged by the agency.

The numbers. On a new trip the parties are numbered from 1, the flights items from 1 in the
order computed (`grouping.py`), and the stays after them in the call's order. A group's budget
covers every item written from the group, together. Two entries of a new trip's budgets for one
target are one budget where they state its two ends apart, in one currency; two stating one end,
or two currencies, are refused (`budget_in_force.twice`), since a value stated is never written
over.

Nothing of the Booking agent is imported: the two components share the contract, and the link
rule through the library (`travel_agency.stay_links`).
"""

import typing
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, create_model
from travel_agency import stay_links
from travel_agency.events.booking import (
    Budget,
    Covers,
    Everything,
    Kinds,
    Party,
    TripItem,
    TripRequirements,
)

from . import coverage, grouping, notifications
from .causes import Refused, refused  # noqa: F401 (the tools catch `requirements.Refused`)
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
        description="Whether this end binds: true for a bound not to pass, false for a liking. "
        "An amount stated as the most to spend is a bound not to pass, so "
        "a highest total is true, a bare amount included, unless a hedge softens it: "
        "any word making the bound a hope, an approximation, or conditional on whether it "
        "can be met makes it false. An end in force given a new amount keeps its firmness "
        "only where the new words say nothing of how strict it is: a hedge in them makes it "
        "false. A lowest total is false, since a good option is rarely refused for costing "
        "less, and true only where the words say that what it covers must cost at least "
        "that much."
    )


class Limit(Entry):
    """A price range: a currency, and a highest total, a lowest total, or both."""

    currency: str | None = Field(
        description="An ISO 4217 code, such as USD. A currency the customer did not name is "
        "that of the trip's budgets in force, where they hold one currency; otherwise it is not "
        "known, and null."
    )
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
    """A party of the trip, by its name and its people."""

    name: str = Field(description="The party's name, such as the first name of one of them.")
    adults: int = Field(description="People of 18 or older.")
    children: list[int | None] = Field(
        default=[],
        description="Each child's age in years at the end of the trip, each child with a seat "
        "of its own; null for a child whose age is not known. Empty for none.",
    )
    infants_held: int = Field(
        default=0,
        description="How many infants under 2 are held on an adult's lap, with no seat of "
        "their own. 0 for none.",
    )


class Journey(Entry):
    """One journey, with or without connections."""

    origin: str = Field(description="Where it leaves: IATA city or airport code, such as NYC.")
    destination: str = Field(description="Where it lands: IATA city or airport code, such as LIS.")
    departure_date: date
    days_before: int = Field(
        default=0, description="How many days earlier the journey may depart. 0 for none."
    )
    days_after: int = Field(
        default=0, description="How many days later the journey may depart. 0 for none."
    )


class JourneyStated(Journey):
    """A flight asked of the agency, with the parties making it."""

    parties: list[str] = Field(description="The names of the parties making this journey, as "
                               "named in parties.")


# The description of `one_booking`, one field of one meaning on a group of `bought_together`, a
# flights addition and a flights replacement.
ONE_BOOKING = (
    "Whether the customer asked that these journeys be bought on one booking: true only where "
    "their words ask for it; false where they did not say, or left it to the agency, which "
    "then arranges them."
)


class FlightsGroup(Entry):
    """Flights bought together, as the customer's words group them."""

    journeys: list[int] = Field(description="The places of its journeys in journeys, from 1.")
    one_booking: bool = Field(description=ONE_BOOKING)
    budget: Limit | None = Field(default=None, description="The price range of exactly these "
                                 "flights, all together. Null for none.")


class FlightsStated(Entry):
    """Flights bought together: journeys made by the parties named."""

    parties: list[str] = Field(description="The names of the parties flying, each making "
                               "every journey of the item.")
    journeys: list[Journey] = Field(description="The journeys of this operation, in any order: "
                                    "the tool orders them by date and writes them as items.")
    one_booking: bool = Field(description=ONE_BOOKING)
    budget: Limit | None = Field(
        default=None, description="The price range of these flights, all together. Null for none."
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
        description="The number of rooms for the stay; null where it is not known. Where one "
        "adult stays, with or without children, a null gives the stay one room."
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
    """The entry of an item of a change, from the entry of an item (`FlightsStated`,
    `StayStated`): `parties` holds the numbers of the parties in force, `parties_added` the names
    of the parties added by the same call, each with the description given, and `own_dates` names
    its party by number; every other field, its default and its description kept. Generated, so
    that no second copy of an entry is written by hand."""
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
    parties="The numbers of the parties in force flying, each making every journey of the item.",
    parties_added="The names of parties added by this same call flying, each making every "
    "journey of the item; empty for none.",
)
StayAdded = numbered(
    StayStated,
    "StayAdded",
    parties="The numbers of the parties in force staying.",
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


# The fields of an entry standing beside its part, never fields of the part as it stands: an
# item's own budget, and whether its journeys are asked as one booking.
ASKED_BESIDE = ("budget", "one_booking")


def whole(
    entry: type[Entry], name: str, twins: dict | None = None, optional: tuple[str, ...] = ()
) -> type[Entry]:
    """The twin of an entry with every field required but those `optional`, which keep their
    default, its descriptions kept and none of `ASKED_BESIDE`: a part stated whole, which loses
    no field by omission. Generated, so that no second copy of an entry is written by hand."""
    fields = {
        field: (
            twinned(info.annotation, twins or {}),
            kept(info) if field in optional else Field(description=info.description),
        )
        for field, info in entry.model_fields.items()
        if field not in ASKED_BESIDE
    }
    return create_model(name, __base__=Entry, __doc__=entry.__doc__, **fields)


PartyWhole = whole(PartyStated, "PartyWhole")
JourneyWhole = whole(Journey, "JourneyWhole")
FlightsWhole = whole(
    FlightsAdded, "FlightsWhole", {Journey: JourneyWhole}, optional=("parties_added",)
)
StayWhole = whole(StayAdded, "StayWhole", optional=("parties_added",))
LimitWhole = whole(Limit, "LimitWhole")


# --- a name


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


# --- the pieces of a call not known


def age_unknown(party) -> list[Said]:
    """A party written by the call holding a child's age not known, named once by its name."""
    return [ALL["piece.child_age"].of(name=party.name.strip())] if None in party.children else []


def rooms_unknown(stay, adults: int, named: Said) -> list[Said]:
    """A stay written by the call stating no rooms where more than one adult stays; `named`
    names the stay, in force by its number, of the call by its city and dates (`new_stay`)."""
    return [ALL["piece.rooms"].of(stay=named)] if stay.rooms is None and adults > 1 else []


def new_stay(stay) -> Said:
    """A stay of the call, not yet numbered, as a refusal names it: by its city and dates, so two
    stays in one city read apart."""
    return ALL["listed.stay"].of(city=stay.city, check_in=stay.check_in, check_out=stay.check_out)


def currency_unknown(limits: Sequence[Limit]) -> list[Said]:
    """The currency, named once, where a limit written by the call states none."""
    return [ALL["piece.currency"].of()] if any(each.currency is None for each in limits) else []


def known(pieces: list[Said]) -> None:
    """No piece of the call not known: the pieces found, refused in one refusal naming each."""
    if pieces:
        named = notifications.joined([each.text for each in pieces])
        raise refused("piece_unknown", "piece_unknown", pieces=named)


def roomed(stay, adults: int):
    """A stay written by the call with its rooms: as stated, or one room where one adult stays,
    children not counted."""
    if stay.rooms is None and adults == 1:
        return stay.model_copy(update={"rooms": 1})
    return stay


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


# The field of each end of a stay, as the link rule names it.
ENDS = {"arriving": "check_in", "leaving": "check_out"}


def tied(stated: TripRequirements, named: Callable[[int], int | str]) -> None:
    """Each stay stating no window of its own at an end tied to a journey, by the link rule
    shared with the Booking agent (`stay_links`); `named` names a stay by its number. Where two
    journeys could each be one end's journey, nothing is refused: the Booking agent answers it."""
    try:
        found = stay_links.links(stated)
    except stay_links.Ambiguous:
        return
    for each in stay_links.own_range_at_linked_end(stated, found):
        raise refused(
            "stay_window_at_tied_end",
            "stay_window_at_tied_end",
            stay=named(each.stay),
            end=ENDS[each.end],
        )


def part_named(item: dict) -> Said:
    """An item of the trip as a fragment of a sentence."""
    return ALL[f"part.{item['wanted']['kind']}"].of(number=item["item"])


def checked_whole(
    parties: list[dict], items: list[dict], budgets: list[dict], removed: dict[int, str]
) -> None:
    """The one check of a whole trip, for a new trip and for a change, in this order: no item
    naming a party removed by the call (`removed`, by number, with the names), each party on an
    item, each budget on items naming items of the trip, each budget for a kind covering an
    item of the trip, and no two budgets covering the same items, each read as the set of items
    it covers whatever the form of its coverage (the earlier named). The first found is
    refused."""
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
    # The coverage alone: the contract validates the whole budget, naming where it fails.
    keys = [coverage.key(COVERS.validate_python(budget["covers"])) for budget in budgets]
    for key in keys:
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
    held: dict[frozenset[int], coverage.Key] = {}
    for key in keys:
        covered = items_covered(key, kinds)
        if covered in held:
            raise refused(
                "budget_in_force", "budget_in_force", coverage=covers_words(held[covered])
            )
        held[covered] = key


def items_covered(key: coverage.Key, kinds: dict[int, str]) -> frozenset[int]:
    """The numbers of the items covered by a budget of the coverage `key`, `kinds` holding the
    kind of each item of the trip by its number."""
    kind, parts = key
    if kind == "everything":
        return frozenset(kinds)
    if kind == "kinds":
        return frozenset(n for n, each in kinds.items() if each in parts)
    return frozenset(parts)


def writer_of(writer: str | None, numbered: dict[str, int]) -> int | None:
    """The number of the party named as writing, by its name folded; None for none."""
    if writer is None or not writer.strip():
        return None
    number = numbered.get(folded(writer))
    if number is None:
        raise refused("writer_not_a_party", "writer_not_a_party", name=writer.strip())
    return number


# --- a new trip


@dataclass(frozen=True)
class Opened:
    """A new trip composed: its requirements, the number of the party writing, each group split
    at the limit, as the answer tells it (`grouping.split_at_limit`), and the number of each stay
    given one room by code (`roomed`)."""

    requirements: TripRequirements
    written_by: int | None
    split_at_limit: list[dict]
    rooms_filled: list[int]


def opened(
    parties: list[PartyStated],
    journeys: list[JourneyStated],
    groups: list[FlightsGroup],
    stays: list[StayStated],
    budgets: list[BudgetStated] | None,
    writer: str | None,
    today: date,
) -> Opened:
    """A new trip, checked in this order: the pieces not known, the names, the counts, the
    dates, the parties of each journey and stay, the groups asked, the limits, the whole trip,
    the contract, the stays' ends tied to journeys, and the party writing. `budgets` is None
    where the words have not said whether there is a budget, and empty for none."""
    stated_stays = stays
    stays, budgets = opened_known(parties, groups, stays, budgets)
    numbered: dict[str, int] = {}
    for number, entry in enumerate(parties, 1):
        if folded(entry.name) in numbered:
            raise refused("name_taken", "name_taken.new", name=entry.name.strip())
        numbered[folded(entry.name)] = number
    for entry in parties:
        counted_party(entry)
    counted_journeys(journeys)
    for entry in stays:
        counted_stay(entry, entry.city)
    journeys_dated(journeys, today)
    for entry in stays:
        stay_dated(entry, today)
    flown = [
        grouping.Journey(
            entry.origin,
            entry.destination,
            entry.departure_date,
            frozenset(part["party"] for part in item_parties(entry, numbered)),
            place,
        )
        for place, entry in enumerate(journeys, 1)
    ]
    staying = [item_parties(entry, numbered) for entry in stays]
    most = grouping.limit()
    asked = [
        grouping.Asked(tuple(group.journeys), group.one_booking, group.budget is not None)
        for group in groups
    ]
    flights = grouping.grouped(flown, asked, most)
    items = [flights_item(number, item, journeys) for number, item in enumerate(flights, 1)]
    first_stay = len(flights) + 1
    items += [
        {"item": first_stay + at, "wanted": wanted_of(entry), "parties": staying[at]}
        for at, entry in enumerate(stays)
    ]
    limits: dict[coverage.Key, dict] = {}
    for place, group in enumerate(groups, 1):
        if group.budget is not None:
            numbers = tuple(n for n, item in enumerate(flights, 1) if item.written_from == place)
            key = ("items", numbers)
            limits[key] = {"covers": written(key), **ends_of(group.budget, covers_words(key))}
    for number, entry in enumerate(stays, first_stay):
        if entry.budget is not None:
            key = ("items", (number,))
            limits[key] = {"covers": written(key), **ends_of(entry.budget, covers_words(key))}
    for target in budgets:
        key = coverage.key(TARGETS[target.target])
        ends = ends_of(target, covers_words(key))
        if key in limits:
            limits[key].update(apart(limits[key], ends, key))
        else:
            limits[key] = {"covers": written(key), **ends}
    stated = [party_of(number, entry) for number, entry in enumerate(parties, 1)]
    checked_whole(stated, items, list(limits.values()), {})
    requirements = contract(stated, items, list(limits.values()))
    cities = {number: entry.city for number, entry in enumerate(stays, first_stay)}
    tied(requirements, cities.__getitem__)
    split = grouping.split_at_limit(flights, range(1, first_stay), most)
    filled = [
        number
        for number, (entry, now) in enumerate(zip(stated_stays, stays), first_stay)
        if now is not entry
    ]
    return Opened(requirements, writer_of(writer, numbered), split, filled)


def opened_known(
    parties: list[PartyStated],
    groups: list[FlightsGroup],
    stays: list[StayStated],
    budgets: list[BudgetStated] | None,
) -> tuple[list[StayStated], list[BudgetStated]]:
    """The stays and the budgets of a new trip, every piece of it known: each child's age, the
    rooms of each stay where more than one adult stays, the currency of each limit, and whether
    there is a budget, which a budget on a stay or a group answers too. A stay of one adult
    stating no rooms is given one room."""
    adults = {folded(entry.name): entry.adults for entry in parties}

    def staying(entry: StayStated) -> int:
        return sum(adults.get(name, 0) for name in {folded(name) for name in entry.parties})

    own = [each.budget for each in [*groups, *stays] if each.budget is not None]
    pieces = [piece for entry in parties for piece in age_unknown(entry)]
    pieces += [
        piece for each in stays for piece in rooms_unknown(each, staying(each), new_stay(each))
    ]
    pieces += currency_unknown([*own, *(budgets or [])])
    if budgets is None and not own:
        pieces.append(ALL["piece.budget"].of())
    known(pieces)
    return [roomed(each, staying(each)) for each in stays], budgets or []


def apart(held: dict, ends: dict, key: coverage.Key) -> dict:
    """The ends of a second entry for one target, stated apart from those of the first, in its
    currency: an end stated by both, or two currencies, refused, since a value stated is never
    written over and a budget holds one currency."""
    stated = {end: value for end, value in ends.items() if value is not None}
    both = [held[end] for end in ("at_most", "at_least") if held[end] is not None]
    currencies = {value["amount"]["currency"] for value in [*both, *stated.values()]}
    if any(held[end] is not None for end in stated) or len(currencies) > 1:
        raise refused("budget_in_force", "budget_in_force.twice", coverage=covers_words(key))
    return stated


def flights_item(number: int, item: grouping.Item, journeys: Sequence[Journey]) -> dict:
    """A flights item computed for a new trip, its journeys as the call states them."""
    return {
        "item": number,
        "wanted": {
            "kind": "flights",
            "journeys": [journey_of(journeys[place - 1]) for place in item.places],
        },
        "parties": participations(sorted(item.journeys[0].parties), {}),
    }


def item_parties(entry, numbered: dict[str, int]) -> list[dict]:
    """The parties of a new trip's journey or stay, named by their names, each once, with a
    stay's own dates, each of a party of the stay, named once."""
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
