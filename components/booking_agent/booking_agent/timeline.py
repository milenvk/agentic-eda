"""Lining up the dates: the agent's functions, reading the link rule of the library.

The link rule is `travel_agency.stay_links`, shared with the Front Desk so both components read
one rule: a stay is linked to the journeys bringing its parties and taking them away, at the
dates asked for. A combination lines up when every stay checks in on the earliest first night
among its parties and checks out on the latest end of a last night, every party having a night
inside it. The checks of a request, `revised`, the planned days of a linked stay,
`combinations.py` and the check of an option all call these functions, so the dates are read one
way.

Only a stay and the journeys touching it are lined up: a party's other items are the
customer's own arrangement, and may drift apart within their windows. The time a flight lands is
not checked.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from itertools import product

from travel_agency.events.booking import TripItem, TripRequirements
from travel_agency.events.planning import Flights, OriginDestination, Stay, StayWanted
from travel_agency.stay_links import DAY, End, Link

# The agent's other modules import these two through this one.
from travel_agency.stay_links import Ambiguous, links  # noqa: F401

# The days of one choice for an item: each journey's departure day, in the item's order, or a
# stay's check-in and check-out.
Days = tuple[date, ...]


@dataclass(frozen=True)
class PlannedDays:
    """The first and last days open to a stay's check-in and check-out, as a plan request
    states them."""

    earliest_check_in: date
    latest_check_in: date
    earliest_check_out: date
    latest_check_out: date


def links_of(found: Sequence[Link], stay: int) -> tuple[Link, ...]:
    """The links of one stay."""
    return tuple(link for link in found if link.stay == stay)


def closure(found: Sequence[Link], item: int) -> set[int]:
    """The item and every item reachable from it through links."""
    reached = {item}
    waiting = [item]
    while waiting:
        number = waiting.pop()
        for link in found:
            for one, other in ((link.stay, link.flights), (link.flights, link.stay)):
                if one == number and other not in reached:
                    reached.add(other)
                    waiting.append(other)
    return reached


def days_of(offered: Flights | Stay) -> Days:
    """The days of an alternative's offer: each journey's departure day, or the stay's."""
    if offered.kind == "stay":
        return (offered.check_in, offered.check_out)
    return tuple(journey.segments[0].departs.date() for journey in offered.journeys)


def travel_minutes(offered: Flights) -> int:
    """The travel time of flights, in whole minutes: each journey's first departure to its last
    arrival, added up. The time shown to the model, and the measure of the fastest."""
    return sum(
        int((j.segments[-1].arrives - j.segments[0].departs).total_seconds() // 60)
        for j in offered.journeys
    )


def on_dates_asked(item: TripItem, days: Days) -> bool:
    """Whether a choice for the item is on the very days asked for."""
    if item.wanted.kind == "flights":
        return days == tuple(journey.departure_date for journey in item.wanted.journeys)
    return days == (item.wanted.check_in, item.wanted.check_out)


def nights(
    stay: TripItem, party: int, stay_links: Sequence[Link], days: Mapping[int, Days]
) -> tuple[date | None, date | None]:
    """A party's first night and the end of its last night in a combination: from the picked
    journey where the party is linked, from its own dates where it states them, and nothing
    otherwise (the party is there whenever the stay is)."""
    part = next(taking for taking in stay.parties if taking.party == party)
    arriving = _link(stay_links, party, "arriving")
    if arriving is not None:
        first = days[arriving.flights][arriving.journey] + arriving.offset * DAY
    else:
        first = part.from_date
    leaving = _link(stay_links, party, "leaving")
    last = days[leaving.flights][leaving.journey] if leaving is not None else part.to_date
    return first, last


def _link(stay_links: Sequence[Link], party: int, end: End) -> Link | None:
    return next((k for k in stay_links if k.party == party and k.end == end), None)


def own_window(wanted: StayWanted, end: End) -> tuple[date, date]:
    """A stay's own range of days at one end: its range fields, or the day asked for."""
    if end == "arriving":
        asked = wanted.check_in
        return (wanted.earliest_check_in or asked, wanted.latest_check_in or asked)
    asked = wanted.check_out
    return (wanted.earliest_check_out or asked, wanted.latest_check_out or asked)


def stay_problem(
    stay: TripItem, stay_links: Sequence[Link], days: Mapping[int, Days]
) -> str | None:
    """Why a stay's picked days do not line up with the journeys picked, or None when they do.

    `days` holds the stay's days and those of every flights item linked to it.
    """
    check_in, check_out = days[stay.item]
    found = [(p.party, *nights(stay, p.party, stay_links, days)) for p in stay.parties]
    firsts = [first for _, first, _ in found if first is not None]
    lasts = [last for _, _, last in found if last is not None]
    if firsts:
        if check_in != min(firsts):
            return f"stay {stay.item} checks in on {check_in}, the first night is {min(firsts)}"
    else:
        earliest, latest = own_window(stay.wanted, "arriving")
        if not earliest <= check_in <= latest:
            return f"stay {stay.item} checks in on {check_in}, outside {earliest} to {latest}"
    if lasts:
        if check_out != max(lasts):
            return f"stay {stay.item} checks out on {check_out}, the last night ends {max(lasts)}"
    else:
        earliest, latest = own_window(stay.wanted, "leaving")
        if not earliest <= check_out <= latest:
            return f"stay {stay.item} checks out on {check_out}, outside {earliest} to {latest}"
    for party, first, last in found:
        if first is not None:
            if last is not None and not first < last:
                return f"stay {stay.item}: party {party} has no night, from {first} to {last}"
            if not first < check_out:
                return f"stay {stay.item}: party {party} arrives on {first}, not before check-out"
        if last is not None and not last > check_in:
            return f"stay {stay.item}: party {party} leaves on {last}, not after check-in"
    return None


def can_line_up(
    stay: TripItem, stay_links: Sequence[Link], choices: Mapping[int, Collection[Days]]
) -> bool:
    """Whether some choice of days, one for the stay and one for each flights item linked to
    it, from `choices`, lines the stay up: the answer of `stay_problem` tried on every such
    choice, found without trying them all.

    For each choice of the stay's days, the rule of `stay_problem` falls apart by party: every
    first night is on or after the check-in and before the check-out, every last night ends
    after the check-in and on or before the check-out, a party's first night comes before the
    end of its last, and some first night is on the check-in and some last night ends on the
    check-out, where any party has one. Only the last two join the parties, and only through
    whether each is met. So the linked flights items are taken in groups, two items in one
    group where a party arrives on one and leaves on the other, each group's choices are tried
    on their own, noting which of the two each choice meets, and the groups are then joined on
    those notes alone. The work grows with the stay's choices times each group's, not with
    the product of every item's.
    """
    check_ins = own_window(stay.wanted, "arriving")
    check_outs = own_window(stay.wanted, "leaving")
    groups = _groups(stay, stay_links)
    firsts = any(
        _link(stay_links, p.party, "arriving") is not None or p.from_date is not None
        for p in stay.parties
    )
    lasts = any(
        _link(stay_links, p.party, "leaving") is not None or p.to_date is not None
        for p in stay.parties
    )
    for check_in, check_out in sorted(choices.get(stay.item, ())):
        if not firsts and not check_ins[0] <= check_in <= check_ins[1]:
            continue
        if not lasts and not check_outs[0] <= check_out <= check_outs[1]:
            continue
        met = {(False, False)}  # (a first night on the check-in, a last night ending on check-out)
        for items, parties in groups:
            found = set()
            for picked in product(*(sorted(choices.get(item, ())) for item in items)):
                days = {stay.item: (check_in, check_out), **dict(zip(items, picked, strict=True))}
                found.add(_meets(stay, parties, stay_links, days))
            found.discard(None)
            met = {(a or c, b or d) for a, b in met for c, d in found}
        if any((a or not firsts) and (b or not lasts) for a, b in met):
            return True
    return False


def _groups(
    stay: TripItem, stay_links: Sequence[Link]
) -> list[tuple[tuple[int, ...], tuple[int, ...]]]:
    """The stay's parties in groups, each with its flights items: two parties in one group
    where they are linked to one flights item, and a party's two flights items in one group.
    The parties with no link make one group of no item."""
    group_of = {
        p.party: {link.flights for link in stay_links if link.party == p.party}
        for p in stay.parties
    }
    groups: list[tuple[set[int], set[int]]] = []
    for party, items in group_of.items():
        joined = [g for g in groups if items & g[0] or (not items and not g[0])]
        merged = (set(items), {party})
        for g in joined:
            merged[0].update(g[0])
            merged[1].update(g[1])
            groups.remove(g)
        groups.append(merged)
    return [(tuple(sorted(items)), tuple(sorted(parties))) for items, parties in groups]


def _meets(
    stay: TripItem, parties: Sequence[int], stay_links: Sequence[Link], days: Mapping[int, Days]
) -> tuple[bool, bool] | None:
    """For the parties of one group on one choice of days: None when a party breaks the rule
    of `stay_problem` on its own; otherwise whether a first night is on the check-in, and
    whether a last night ends on the check-out."""
    check_in, check_out = days[stay.item]
    on_check_in = on_check_out = False
    for party in parties:
        first, last = nights(stay, party, stay_links, days)
        if first is not None:
            if not check_in <= first < check_out or (last is not None and not first < last):
                return None
            on_check_in = on_check_in or first == check_in
        if last is not None:
            if not check_in < last <= check_out:
                return None
            on_check_out = on_check_out or last == check_out
    return on_check_in, on_check_out


def problems(
    requirements: TripRequirements, found: Sequence[Link], days: Mapping[int, Days]
) -> list[str]:
    """Every reason a whole combination's days do not line up. Empty when they do."""
    reasons = []
    for item in requirements.items:
        if item.wanted.kind == "stay":
            reason = stay_problem(item, links_of(found, item.item), days)
            if reason is not None:
                reasons.append(reason)
    return reasons


def lines_up(
    requirements: TripRequirements, found: Sequence[Link], days: Mapping[int, Days]
) -> bool:
    """Whether a whole combination's days line up."""
    return not problems(requirements, found, days)


def window(journey: OriginDestination) -> tuple[date, date]:
    """The first and the last day a journey may depart on."""
    before = journey.days_before or 0
    after = journey.days_after or 0
    return journey.departure_date - before * DAY, journey.departure_date + after * DAY


def planned_days(requirements: TripRequirements, found: Sequence[Link], stay: int) -> PlannedDays:
    """The planned days of a stay: exactly those usable by a combination lining up.

    At each end, the earliest first night (or the latest end of a last night) among the stay's
    parties ranges over the windows of their linked journeys; where no party has a day at an
    end, the stay's own range holds there.
    """
    item = next(each for each in requirements.items if each.item == stay)
    by_number = {each.item: each for each in requirements.items}
    stay_links = links_of(found, stay)
    arriving: list[tuple[date, date]] = []
    leaving: list[tuple[date, date]] = []
    for part in item.parties:
        link = _link(stay_links, part.party, "arriving")
        if link is not None:
            first, last = window(by_number[link.flights].wanted.journeys[link.journey])
            arriving.append((first + link.offset * DAY, last + link.offset * DAY))
        elif part.from_date is not None:
            arriving.append((part.from_date, part.from_date))
        link = _link(stay_links, part.party, "leaving")
        if link is not None:
            leaving.append(window(by_number[link.flights].wanted.journeys[link.journey]))
        elif part.to_date is not None:
            leaving.append((part.to_date, part.to_date))
    if arriving:  # the earliest first night runs from the least low to the least high
        check_in = (min(low for low, _ in arriving), min(high for _, high in arriving))
    else:
        check_in = own_window(item.wanted, "arriving")
    if leaving:  # the latest end of a last night runs from the greatest low to the greatest high
        check_out = (max(low for low, _ in leaving), max(high for _, high in leaving))
    else:
        check_out = own_window(item.wanted, "leaving")
    return PlannedDays(*check_in, *check_out)
