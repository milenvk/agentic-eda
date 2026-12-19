"""The link rule: a stay's ends linked to the journeys bringing its parties and taking them away.

At the dates asked for, a party's first night in a stay is linked to the party's journey
departing on that day, or else to one departing on the day before (an overnight flight), and
the end of its last night to the party's journey departing on that day. Two journeys able to be
one end's journey are `Ambiguous`. Linking reads dates alone, so a day trip flown on a stay's
first night's own day is taken for its arriving journey before an overnight flight of the day
before. Where an end is linked, its days come from the journey, so the stay states no range of
its own there: `own_range_at_linked_end` finds each stay breaking this.

Two components read this one rule: the Booking agent, lining up a stay's dates with its
journeys and checking a request, and the Front Desk, checking a trip before sending it.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from travel_agency.events.booking import Participation, TripItem, TripRequirements

DAY = timedelta(days=1)

End = Literal["arriving", "leaving"]


@dataclass(frozen=True)
class Link:
    """One party's stay linked to one journey of a flights item, at one end of the stay."""

    stay: int
    party: int
    end: End
    flights: int
    journey: int  # the journey's place in its flights item, from 0
    offset: int  # arriving: 0 for a departure on the first night's day, 1 for the day before


@dataclass(frozen=True)
class OwnRange:
    """A stay stating a range of its own days at an end linked to its journeys."""

    stay: int
    end: End


class Ambiguous(ValueError):
    """Two journeys of one party could both be the arriving one of a stay, or the leaving one.
    The checks of a request refuse it with this reason."""


def first_night(stay: TripItem, part: Participation) -> date:
    """A party's first night in a stay, at the dates asked for."""
    return part.from_date if part.from_date is not None else stay.wanted.check_in


def last_night_end(stay: TripItem, part: Participation) -> date:
    """The day a party's last night in a stay ends, at the dates asked for, as `check_out`."""
    return part.to_date if part.to_date is not None else stay.wanted.check_out


def links(requirements: TripRequirements) -> tuple[Link, ...]:
    """Every link of the requirements. Raises `Ambiguous` where two journeys could be one."""
    flights = [item for item in requirements.items if item.wanted.kind == "flights"]
    found: list[Link] = []
    for stay in requirements.items:
        if stay.wanted.kind != "stay":
            continue
        for part in stay.parties:
            journeys = [
                (item.item, place, journey)
                for item in flights
                if part.party in {taking.party for taking in item.parties}
                for place, journey in enumerate(item.wanted.journeys)
            ]
            first = first_night(stay, part)
            for offset in (0, 1):  # a journey departing on the first night's day comes first
                candidates = [c for c in journeys if c[2].departure_date + offset * DAY == first]
                if candidates:
                    _one(candidates, part.party, stay.item, "arriving")
                    item, place, _ = candidates[0]
                    found.append(Link(stay.item, part.party, "arriving", item, place, offset))
                    break
            last = last_night_end(stay, part)
            candidates = [c for c in journeys if c[2].departure_date == last]
            if candidates:
                _one(candidates, part.party, stay.item, "leaving")
                item, place, _ = candidates[0]
                found.append(Link(stay.item, part.party, "leaving", item, place, 0))
    return tuple(found)


def _one(candidates: list, party: int, stay: int, end: End) -> None:
    if len(candidates) > 1:
        named = ", ".join(f"journey {place + 1} of item {item}" for item, place, _ in candidates)
        raise Ambiguous(f"party {party}: {named} could each be the {end} one of stay {stay}")


def own_range_at_linked_end(
    requirements: TripRequirements, found: Sequence[Link]
) -> tuple[OwnRange, ...]:
    """Each stay and end linked by `found` where the stay states a range of its own, in the
    order of the items, the check-in before the check-out. Empty when there is none."""
    ranged = []
    for item in requirements.items:
        if item.wanted.kind != "stay":
            continue
        wanted = item.wanted
        stated: dict[End, tuple[date | None, date | None]] = {
            "arriving": (wanted.earliest_check_in, wanted.latest_check_in),
            "leaving": (wanted.earliest_check_out, wanted.latest_check_out),
        }
        linked = {link.end for link in found if link.stay == item.item}
        for end, days in stated.items():
            if end in linked and any(day is not None for day in days):
                ranged.append(OwnRange(item.item, end))
    return tuple(ranged)
