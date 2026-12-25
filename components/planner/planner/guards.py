"""The guards of the first node: an item the Planner does not search, and the reason.

A journey's window of more than WIDEST days either way, a stay's range at either end of more
than seven days (WIDEST either way of a day), or flights of more than MOST_JOURNEYS_SEARCHED
journeys, is searched on no day, and its plan has no alternative. An item within these bounds is
searched within a budget (`search_plan.py`), never refused for the number of its searches.
"""

from travel_agency.events.planning import FlightsWanted, PlanRequested, StayWanted

from . import flights, stays

WIDEST = 3  # the most days either way of a day asked for, in a window searched by the Planner


def not_searched(request: PlanRequested) -> str | None:
    """Why the Planner does not search the item, or None."""
    wanted = request.wanted
    return too_wide(wanted) or too_many_journeys(wanted)


def too_wide(wanted: FlightsWanted | StayWanted) -> str | None:
    """Why the item's window is too wide for the Planner to search, or None.

    The requester may check a window too; this guard keeps a huge window from the supplier
    searches.
    Only numbers of days are compared, so no date arithmetic is done on a huge number of days.
    """
    said = f"The Planner does not search a window of more than {WIDEST} days either way of a day"
    if wanted.kind == "flights":
        for journey in wanted.journeys:
            before, after = journey.days_before or 0, journey.days_after or 0
            if before > WIDEST or after > WIDEST:
                return (
                    f"{said}: the journey from {journey.origin} to {journey.destination} may "
                    f"depart {before} days before {journey.departure_date} and {after} days after "
                    "it."
                )
        return None
    for end, (first, last) in zip(("begin", "end"), stays.bounds(wanted), strict=True):
        if (last - first).days > 2 * WIDEST:
            return (
                f"{said}: the stay in {wanted.city} may {end} on any of {(last - first).days + 1} "
                f"days, from {first} to {last}."
            )
    return None


def too_many_journeys(wanted: FlightsWanted | StayWanted) -> str | None:
    """Why the flights have more journeys than MOST_JOURNEYS_SEARCHED, or None."""
    most = flights.MOST_JOURNEYS_SEARCHED
    if wanted.kind != "flights" or len(wanted.journeys) <= most:
        return None
    return (
        f"The Planner does not plan more than {most} journeys in one item: "
        f"this item has {len(wanted.journeys)}."
    )
