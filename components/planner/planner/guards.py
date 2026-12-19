"""The guards of the first node: an item the Planner does not search, and the reason.

A journey's window of more than WIDEST days either way, a stay's range at either end of more
than seven days (WIDEST either way of a day), flights of more than MOST_JOURNEYS_SEARCHED
journeys, or flights needing more than MOST_SEARCHES searches of the airline, is searched on no
day, and its plan has no alternative.
"""

from travel_agency.events.planning import FlightsWanted, PlanRequested, StayWanted

from . import flights, stays

WIDEST = 3  # the most days either way of a day asked for, in a window searched by the Planner


def not_searched(request: PlanRequested) -> str | None:
    """Why the Planner does not search the item, or None."""
    wanted = request.wanted
    return too_wide(wanted) or too_many_journeys(wanted) or too_many_searches(request)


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


def too_many_searches(request: PlanRequested) -> str | None:
    """Why the flights need more searches of the airline than MOST_SEARCHES, or None.

    The searches are counted before any is made, and the count stops once above the most."""
    wanted = request.wanted
    if wanted.kind != "flights" or flights.searches(request) <= flights.MOST_SEARCHES:
        return None
    # Four journeys or more: within windows of WIDEST days either way, three need 511 at most.
    routes = [f"{j.origin} to {j.destination}" for j in wanted.journeys]
    listed = f"{', '.join(routes[:-1])}, and {routes[-1]}"
    return (
        f"The Planner does not search more than {flights.MOST_SEARCHES} times for one item: "
        f"the journeys {listed} need more than {flights.MOST_SEARCHES} searches of the airline, "
        "one for each journey and for each group of journeys sold as one ticket, "
        "on each day or combination of days of their windows."
    )
