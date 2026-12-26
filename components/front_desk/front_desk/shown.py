"""The record of what was sent (design 06, Records, and Asking, refusing and showing): what a new
trip or a change holds, written by code for the customer after the turn's `agent` entry, so the
model's reply need not restate it.

The record is written from the content of the staging tool's answer alone, as the tool staged it
with its request (`agent.Staged`), with the renderers of the Front Desk's notifications: an item
in words (`notifications.an_item`), a coverage in words (`coverage.words`), an amount
(`notifications.money`) and a day (`notifications.day`). Its parts are code's lines, each a
fragment of `sentences.py` filled from typed values, and each party's name, a quoted part naming
the request as its source, on one line (`notifications.Told`). No other text of a model or a
customer stands in it: the content holds no words about wishes and no reason, and its
`written_by`, a name as the model wrote it, is not told.

A new trip names every party, item and budget; a change names each part added, each part replaced
with each field differing as it was and as it is, each part removed, and every party of the trip
after it. Each value filled by code is marked as arranged by the agency: a stay given one room,
flights cut at the limit, and a budget's coverage following its journeys, that budget told by
this line alone and never also as removed and added. A change reopening an
approved trip says so, and so does a suggestion taken reopening one, in a record of one line; a
flights item replaced says that its other journeys are planned again; and words about wishes
passed on are said to be passed on as said. Every field shown is written whole, an amount with
its currency, so two requests differing in one field read apart.

Each kind of request sent has a renderer (`RENDERERS`), or stands among the kinds marked by the
`sent` item alone (`MARKER_ONLY`): a rejection, ideas and help, whose answers hold no field to be
told to the customer (`TOLD`). Every field of a staging tool's content is told, or named here as
not told with the reason (`NOT_TOLD`).
"""

from collections.abc import Callable
from datetime import date
from decimal import Decimal

from agentic_eda.contracts import EventContract
from travel_agency.events.booking import Items, TripChangeRequested, TripItem, TripRequested
from travel_agency.events.customer import RequestSent
from travel_agency.events.planning import Money
from travel_agency.reference import trip_reference

from . import coverage, notifications, records, requirements
from .messages import Part
from .notifications import Told
from .sentences import ALL

SOURCE = "request"  # the source of each party's name quoted by the record

# The kinds of request marked by the `sent` item alone, with no record: their answers hold no
# field told to the customer.
MARKER_ONLY: frozenset[RequestSent] = frozenset({"proposal_rejection", "ideas", "help"})

# The fields of a staging tool's content told by the record of what was sent.
TOLD = frozenset(
    {
        "parties",
        "flights",
        "stays",
        "budgets",
        "items_budgets",
        "split_at_limit",
        "rooms_filled",
        "wishes_attached",
        "added",
        "replaced",
        "removed",
        "party_names",
        "wishes_added",
        "wishes_removed",
        "reopens_approved_trip",
        "coverage_followed",
    }
)

# The fields of a staging tool's content told by no record, each with the reason.
NOT_TOLD = {
    "written_by": "a party's name as the model wrote it: each party is named from the request",
    "no_difference": "a part stated exactly as it stands, which changes nothing",
    "suggestion": "the number of the suggestion taken: its marker names the trip",
    "proposal": "the proposal rejected, named by its marker",
    "origin": "a start of a request for ideas, which has no record",
    "budget_usd": "a budget of a request for ideas, which has no record",
    "trip": "the trip of a request for help, named by its marker",
}

# The key of each kind of part, the first key of a part in the form shown.
KINDS = ("party", "flights", "stay", "budget", "items_budget")

# The whole entry of each kind of item, a part shown less its key.
WHOLE = {"flights": requirements.FlightsWhole, "stay": requirements.StayWhole}


def said(name: str, **values) -> str:
    """A fragment of the record, filled."""
    return ALL[name].of(**values).text


def record(request: EventContract, kind: RequestSent, content: dict) -> dict | None:
    """The fields of the record of what was sent for a request staged by a staging tool, from its
    content, naming the request's trip by its trip id; None where the request has no record."""
    if kind in MARKER_ONLY:
        return None
    trip_id = trip_of(request)
    written = parts(kind, content, trip_id)
    return records.request_sent(written, trip_id) if written else None


def trip_of(request: EventContract) -> int | None:
    """The trip of a request of a kind with a renderer, from its typed field: none for a new
    trip. A class of no such kind raises."""
    match request:
        case TripRequested():
            return None
        case TripChangeRequested():
            return request.trip_id
    raise TypeError(f"no record of what was sent tells a {type(request).__name__}")


def parts(kind: RequestSent, content: dict, trip_id: int | None = None) -> list[Part]:
    """The parts of the record of a request of `kind`, from its content; none for a kind marked
    alone, or for a request with nothing to tell."""
    if kind in MARKER_ONLY:
        return []
    writing = Told(SOURCE)
    RENDERERS[kind](content, trip_id, writing)
    return writing.parts


# --- the kinds of request with a record


def new_trip(content: dict, trip_id: int | None, writing: Told) -> None:
    """A new trip: every party, item and budget, what code filled, and the wishes passed on."""
    writing.line(said("shown.new_trip"))
    filled = set(content["rooms_filled"])
    for part in [*content["parties"], *content["flights"], *content["stays"]]:
        whole(part, filled, writing)
    for part in [*content["budgets"], *content["items_budgets"]]:
        whole(part, filled, writing)
    cut(content, writing)
    if content["wishes_attached"]:
        writing.line(said("shown.wishes_passed_on"))


def change(content: dict, trip_id: int | None, writing: Told) -> None:
    """A change of the trip: each part added, replaced and removed, what code filled, the wishes
    passed on and withdrawn, a reopening, and every party of the trip after it."""
    writing.line(said("shown.change", reference=trip_reference(trip_id)))
    filled = set(content["rooms_filled"])
    added, removed = unfollowed(content)
    if added:
        writing.line(said("shown.added"))
        for part in added:
            whole(part, filled, writing)
    if content["replaced"]:
        writing.line(said("shown.replaced"))
        for part in content["replaced"]:
            replaced(part, filled, writing)
    if removed:
        writing.line(said("shown.removed"))
        for part in removed:
            whole(part, set(), writing)
    for each in content["coverage_followed"]:
        was, now = (items_words(each[side]) for side in ("was", "now"))
        writing.line(said("shown.coverage_followed", was=was, now=now))
    cut(content, writing)
    if content["wishes_added"]:
        writing.line(said("shown.wishes_passed_on"))
    if content["wishes_removed"]:
        writing.line(said("shown.wishes_withdrawn", count=len(content["wishes_removed"])))
    reopened(content, writing)
    writing.line(said("shown.parties"))
    for party in content["party_names"]:
        writing.line(said("shown.party_named", number=party["party"])).quoted(party["name"])


def unfollowed(content: dict) -> tuple[list[dict], list[dict]]:
    """The parts added and removed by a change, less each budget whose coverage followed its
    journeys: the difference keys a budget on items by its items, so such a budget stands
    there as removed under its items before and added under its items after, and is told once,
    as following its flights."""
    was = {tuple(each["was"]) for each in content["coverage_followed"]}
    now = {tuple(each["now"]) for each in content["coverage_followed"]}
    added = [part for part in content["added"] if budget_items(part) not in now]
    removed = [part for part in content["removed"] if budget_items(part) not in was]
    return added, removed


def budget_items(part: dict) -> tuple[int, ...]:
    """The items of a budget on items shown; none for any other part."""
    return tuple(part.get("items_budget", ()))


def suggestion_taken(content: dict, trip_id: int | None, writing: Told) -> None:
    """A suggestion taken: one line where it reopens an approved trip, and none otherwise."""
    reopened(content, writing)


RENDERERS: dict[RequestSent, Callable[[dict, int | None, Told], None]] = {
    "new_trip": new_trip,
    "trip_change": change,
    "suggestion_taken": suggestion_taken,
}


def reopened(content: dict, writing: Told) -> None:
    if content["reopens_approved_trip"]:
        writing.line(said("shown.reopens"))


def cut(content: dict, writing: Told) -> None:
    """Each group of flights cut at the limit by code."""
    for each in content["split_at_limit"]:
        items = notifications.numbered(each["items"])
        writing.line(said("shown.cut_at_limit", items=items, most=each["most_journeys"]))


# --- a part whole


def kind_of(part: dict) -> str:
    """The kind of a part in the form shown, by its key."""
    for kind in KINDS:
        if kind in part:
            return kind
    raise ValueError(f"no kind of part holds the keys {sorted(part)}")


def whole(part: dict, filled: set[int], writing: Told) -> None:
    """A part as it stands: a party, an item, or a budget; `filled` the stays given one room."""
    kind = kind_of(part)
    if kind == "party":
        party(part, writing)
    elif kind in WHOLE:
        item(part, kind, filled, writing)
    else:
        budget(part, writing)


def party(part: dict, writing: Told) -> None:
    children = children_words(part["children"])
    infants = infants_words(part["infants_held"])
    number, adults = part["party"], part["adults"]
    line = said("shown.party", number=number, adults=adults, children=children,
                infants_held=infants)  # fmt: skip
    writing.line(line).quoted(part["name"])


def item(part: dict, kind: str, filled: set[int], writing: Told) -> None:
    """An item in words, its parties by number, then each window, and a stay's rooms and its
    parties' own dates."""
    words = notifications.an_item(trip_item(part, kind))
    writing.line(said("shown.item", item=words, parties=parties_words(part["parties"])))
    if kind == "flights":
        for place, journey in enumerate(part["journeys"], 1):
            before, after = journey["days_before"], journey["days_after"]
            if before or after:
                writing.line(said("shown.journey_window", journey=place,
                                  origin=journey["origin"], destination=journey["destination"],
                                  days_before=days_words(before),
                                  days_after=days_words(after)))  # fmt: skip
        return
    filled_here = part["stay"] in filled
    writing.line(said("shown.rooms.arranged") if filled_here else rooms_words(part["rooms"]))
    for end in ("check_in", "check_out"):
        before, after = part[f"{end}_days_before"], part[f"{end}_days_after"]
        if before or after:
            writing.line(said(f"shown.{end}_window", days_before=days_words(before),
                              days_after=days_words(after)))  # fmt: skip
    for own in part["own_dates"]:
        writing.line(own_words(own))


def trip_item(part: dict, kind: str) -> TripItem:
    """An item of the contract from a part shown: a part shown, less its key, is a whole entry."""
    entry = WHOLE[kind].model_validate({key: value for key, value in part.items() if key != kind})
    own = {each.party: (each.from_date, each.to_date) for each in getattr(entry, "own_dates", [])}
    return TripItem.model_validate(
        {
            "item": part[kind],
            "wanted": requirements.wanted_of(entry),
            "parties": requirements.participations(entry.parties, own),
        }
    )


def budget(part: dict, writing: Told) -> None:
    """A budget: what it covers, and each end it states with its firmness."""
    writing.line(said("shown.budget", coverage=coverage_words(part)))
    for end in ("at_most", "at_least"):
        if part[end] is not None:
            writing.line(said(f"shown.{end}", end=end_words(part[end], part["currency"])))


def coverage_words(part: dict) -> str:
    """What a budget shown covers, in words: a target, or items by their numbers."""
    if "budget" in part:
        return coverage.words(requirements.TARGETS[part["budget"]])
    return items_words(part["items_budget"])


def items_words(numbers: list[int]) -> str:
    return coverage.words(Items(kind="items", items=list(numbers)))


# --- a part replaced


def replaced(part: dict, filled: set[int], writing: Told) -> None:
    """A part replaced: its key and label, each field differing as it was and as it is, a
    flights item's journeys planned again, and a stay given one room."""
    kind = kind_of(part)
    was, now = part["was"], part["now"]
    if kind == "party":
        writing.line(said("shown.replaced.party", number=part["party"])).quoted(part["name"])
    elif kind == "flights":
        legs = [said("shown.leg", origin=o, destination=d) for o, d in part["route"]]
        route = notifications.joined(legs)
        writing.line(said("shown.replaced.flights", item=part["flights"], route=route))
    elif kind == "stay":
        writing.line(said("shown.replaced.stay", item=part["stay"], city=part["city"]))
    else:
        writing.line(said("shown.replaced.budget", coverage=coverage_words(part)))
    for field in now:
        if field == "name":
            writing.line(said("shown.name_was")).quoted(was["name"])
        elif field == "journeys" and "journey" in was["journeys"][0]:
            journeys_changed(was["journeys"], now["journeys"], writing)
        else:
            before = value_words(field, was[field], was.get("currency", part.get("currency")))
            after = value_words(field, now[field], now.get("currency", part.get("currency")))
            field_words = said(f"shown.field.{field}")
            writing.line(said("shown.changed", field=field_words, was=before, now=after))
    if kind == "flights":
        writing.line(said("shown.planned_again", item=part["flights"]))
    if kind == "stay" and part["stay"] in filled:
        writing.line(said("shown.rooms.arranged"))


def journeys_changed(was: list[dict], now: list[dict], writing: Told) -> None:
    """The journeys of an item of the same count differing, by their place, field by field."""
    for old, new in zip(was, now, strict=True):
        for field in new:
            if field == "journey":
                continue
            before, after = value_words(field, old[field]), value_words(field, new[field])
            line = said("shown.journey_changed", journey=new["journey"],
                        field=said(f"shown.field.{field}"), was=before, now=after)  # fmt: skip
            writing.line(line)


# --- the values in words

COUNTS = (
    "adults",
    "check_in_days_before",
    "check_in_days_after",
    "check_out_days_before",
    "check_out_days_after",
    "days_before",
    "days_after",
)
CODES = ("city", "currency", "origin", "destination")
DAYS = ("check_in", "check_out", "departure_date")


def value_words(field: str, value, currency: str | None = None) -> str:
    """A field's value in words, by the field's name in the form shown; an end's amount with
    its currency where the part replaced names it. A field named nowhere raises."""
    if field in COUNTS:
        return str(value)
    if field in CODES:
        return value
    if field in DAYS:
        return notifications.day(date.fromisoformat(value))
    match field:
        case "children":
            return children_words(value)
        case "infants_held":
            return infants_words(value)
        case "parties":
            return parties_words(value)
        case "journeys":
            return notifications.joined([journey_words(each) for each in value])
        case "own_dates":
            if not value:
                return said("shown.own_dates.none")
            return notifications.joined([own_words(each) for each in value])
        case "rooms":
            return said("shown.rooms.none") if value is None else str(value)
        case "at_most" | "at_least":
            return said("shown.end.none") if value is None else end_words(value, currency)
    raise ValueError(f"no words for the field {field!r}")


def children_words(ages: list[int]) -> str:
    if not ages:
        return said("shown.children.none")
    return said("shown.children", ages=notifications.joined([str(age) for age in ages]))


def infants_words(count: int) -> str:
    return said("shown.infants_held", count=count) if count else said("shown.infants_held.none")


def parties_words(numbers: list[int]) -> str:
    return notifications.joined([said("part.party", number=number) for number in numbers])


def rooms_words(rooms: int | None) -> str:
    return said("shown.rooms.none") if rooms is None else said("shown.rooms", count=rooms)


def journey_words(journey: dict) -> str:
    """A journey written whole: its window, by its two counts of days, left out where both are
    zero."""
    where = {
        "origin": journey["origin"],
        "destination": journey["destination"],
        "date": notifications.day(date.fromisoformat(journey["departure_date"])),
    }
    before, after = journey["days_before"], journey["days_after"]
    if not (before or after):
        return said("shown.journey.no_window", **where)
    return said("shown.journey", **where, days_before=days_words(before),
                days_after=days_words(after))  # fmt: skip


def days_words(count: int) -> str:
    """A count of days, by the fragment of one day or of any other count."""
    return said("shown.days.one") if count == 1 else said("shown.days.many", count=count)


def own_words(own: dict) -> str:
    """A party's own dates on a stay: each date, or the stay's own end where it states none."""
    start = own["from_date"]
    end = own["to_date"]
    return said(
        "shown.own_dates",
        party=own["party"],
        from_date=said("shown.at_check_in") if start is None else day_words(start),
        to_date=said("shown.at_check_out") if end is None else day_words(end),
    )


def day_words(value: str) -> str:
    return notifications.day(date.fromisoformat(value))


def end_words(end: dict, currency: str | None) -> str:
    """An end of a budget: its amount to the cent, with its currency where known, and whether
    it binds."""
    firmness = said("shown.firm") if end["firm"] else said("shown.not_firm")
    return said("shown.end", amount=amount_words(end["amount"], currency), firmness=firmness)


def amount_words(amount: str, currency: str | None) -> str:
    if currency is None:
        return f"{Decimal(amount):,.2f}"
    return notifications.money(Money(amount=Decimal(amount), currency=currency))
