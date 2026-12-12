"""The Trip's state written as a model or the Planner reads it.

An item's preferences text is composed by code from the template `item_wishes`, so that no
word of instruction is in code. The template holds three paragraphs, in this order: the
heading of the wishes applying to the item, the sentence that none applies, and the heading of
the wishes judged across the whole trip. The text holds the first, with the wishes numbered,
or else the second; then, when there are any, the third, with those wishes numbered.

The two requests of the Booking agent's model are written here too, each by rendering its
prompt file with values formatted by code: `scope_request` for the scoping turn, and
`propose_request` for the proposing turn, from the catalogue built for the turn by `combine`.
The proposing request names every fare by its code, `<item>-<two digits><letter>`, and the
model names fares by those codes alone.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import TYPE_CHECKING

from travel_agency.events.booking import Party, Pick, TripItem, TripRequirements
from travel_agency.events.planning import (
    Alternative,
    Fare,
    Flights,
    FlightsFare,
    JourneyFlights,
    OriginDestination,
    Stay,
    StayFare,
)

from .catalogue import CAP, Catalogue, Computed, EarlierPick, Shown, cut_words
from .pricing import BudgetSum, choice_of, fare_code, offer_ids
from .prompts import render, text
from .requirements import covering_words, items_words, money_words, moved_limits, rooms

if TYPE_CHECKING:
    from .trip import Trip


def item_preferences(applying: Sequence[str], across: Sequence[str]) -> str:
    """An item's preferences text: the wishes applying to it, in their recorded wording and
    order, then the wishes judged across the whole trip."""
    heading, none_applies, trip_wide = text("item_wishes").strip().split("\n\n")
    parts = [heading.format(applying=_numbered(applying)) if applying else none_applies]
    if across:
        parts.append(trip_wide.format(across=_numbered(across)))
    return "\n\n".join(parts)


def _numbered(wishes: Sequence[str]) -> str:
    return "\n".join(f"  {number}. {wish}" for number, wish in enumerate(wishes, 1))


def proposing_cap() -> int:
    """`BOOKING_PROPOSING_CAP`: the most alternatives shown to a proposing turn over all items, a
    whole number of at least 1, 150 where unset or empty. Anything else stops the agent at start."""
    written = os.environ.get("BOOKING_PROPOSING_CAP", "").strip()
    if not written:
        return CAP
    if not re.fullmatch(r"\d+", written) or int(written) < 1:
        raise RuntimeError(
            f"BOOKING_PROPOSING_CAP must be a whole number of at least 1, such as {CAP}; "
            f"it is {written!r}"
        )
    return int(written)


# --- the scoping request


def scope_request(requirements: TripRequirements) -> str:
    """The scoping turn's request: the parties, the items by number, and the parties'
    text. No budget is sent: a budget in a trip's description was read as a wish."""
    return render(
        "scope",
        parties=_parties(requirements),
        items="\n".join(_item_line(requirements, item, own=False) for item in requirements.items),
        text=requirements.preferences.strip(),
    )


# --- the proposing request


def propose_request(trip: Trip) -> str:
    """The proposing turn's request, from the turn opened by `combine`: the parties, the
    budgets, the items, the wishes as written and as read, what code found, the options rejected
    and the earlier choice, the suggestions, code's combinations already priced, and last the
    catalogue, the data of the decision."""
    from .trip import MOST_OPTIONS, MOST_SUGGESTIONS  # the Trip composes its briefs here

    turn, requirements, revision = trip.proposing, trip.requirements, trip.revision
    if turn is None:
        raise RuntimeError("the trip is not waiting for a proposal")
    catalogue = turn.catalogue
    alternatives = {item: plan.alternatives for item, plan in turn.plans.items()}
    return render(
        "propose",
        most_options=MOST_OPTIONS,
        most_suggestions=MOST_SUGGESTIONS,
        parties=_parties(requirements),
        budgets=_block(_budget_line(requirements, n) for n in range(len(requirements.budgets))),
        items="\n".join(_item_line(requirements, item, own=True) for item in requirements.items),
        text=requirements.preferences.strip() or "none",
        scoped=_block(_scoped_line(wish.text, wish.scope, wish.items) for wish in revision.wishes),
        cause=_cause(trip),
        unexamined=len(catalogue.shown) if turn.answers is None else "",
        rejected=_block(_rejected_lines(trip)),
        rejections=_block(f"{_when(at)}: {said}" for at, said in trip.rejections),
        earlier=_block(_earlier_lines(requirements, catalogue.earlier)),
        change=revision.reason or "",
        suggestions=_block(
            f"{listed.code}: {listed.suggestion.label}. {listed.suggestion.summary}"
            for listed in catalogue.suggestions
        ),
        computed=_block(_computed_line(requirements, each) for each in catalogue.computed),
        cut=cut_words(turn.on_offer, catalogue.shown),
        catalogue=_catalogue(requirements, catalogue, alternatives),
    )


def _computed_line(requirements: TripRequirements, combination: Computed) -> str:
    """One combination computed by code, under the name of every measure answered by it: its
    fares' codes, its total, and each budget's sum with its distance from each limit."""
    found = combination.priced
    currency = found.total.currency
    parts = [f"total {money_words(found.total.amount, currency)}"]
    parts += [_budget_sum(requirements, sums) for sums in found.budgets]
    return f"{' and '.join(combination.names)}: {' '.join(found.codes)}: {'; '.join(parts)}"


def _budget_sum(requirements: TripRequirements, sums: BudgetSum) -> str:
    budget = requirements.budgets[sums.budget - 1]
    said = []
    for distance in sums.ends:
        currency = distance.limit.amount.currency
        firmness = "firm" if distance.limit.firm else "soft"
        end = "highest" if distance.end == "at_most" else "lowest"
        limit = (
            f"its {firmness} {end} total of {money_words(distance.limit.amount.amount, currency)}"
        )
        by = money_words(distance.by, currency)
        if distance.past:
            said.append(f"past {limit} by {by}")
        else:
            said.append(f"{by} {'below' if distance.end == 'at_most' else 'above'} {limit}")
    covering = covering_words(budget, requirements)
    amount = money_words(sums.sum.amount, sums.sum.currency)
    return f"budget {sums.budget} ({covering}) {amount}, {', '.join(said)}"


def _cause(trip: Trip) -> str:
    """Why no combination can be shown, from what code found: the items with nothing found and
    planning's reasons; the items whose dates do not meet; or the nearest combination with every
    firm limit passed by it. Empty where a combination can be shown."""
    turn, requirements = trip.proposing, trip.requirements
    if turn.cause == "nothing found":
        found = [
            f"nothing was found for item {item}: {turn.plans[item].unavailable_reason}"
            for item in turn.items
        ]
        return "; ".join(found)
    if turn.cause == "dates do not meet":
        days = "; ".join(_item_days(requirements, item) for item in turn.items)
        return f"no choice of dates lines up for {items_words(turn.items)} ({days})"
    if turn.cause == "firm budget not met":
        nearest = turn.answers.nearest
        codes = " ".join(fare_code(c.item, c.alternative, c.fare) for c in nearest.choices)
        passed = []
        for move in moved_limits(requirements, nearest.sums).moves:
            budget = requirements.budgets[move.budget - 1]
            limit = getattr(budget, move.end)
            currency = limit.amount.currency
            word = "highest" if move.end == "at_most" else "lowest"
            passed.append(
                f"the firm {word} total of budget {move.budget} "
                f"({covering_words(budget, requirements)}), "
                f"{money_words(limit.amount.amount, currency)}, at {money_words(move.amount, currency)}"
            )
        return (
            f"no combination whose dates line up keeps within every firm limit; the nearest, "
            f"{codes}, passes {'; '.join(passed)}"
        )
    return ""


def _rejected_lines(trip: Trip) -> list[str]:
    """Each option rejected on the requirements in force, with the customer's words: each fare by
    its code in the plans in force, where it is there, and otherwise by what it was, so that no
    code is shown naming a fare other than the one rejected."""
    turn = trip.proposing
    lines = []
    for option in trip.revision.rejected:
        picks = _rejected_picks(trip, option.plans, option.codes)
        parts, all_codes = [], True
        for ids, code, plan_id in zip(option.offers, option.codes, option.plans, strict=True):
            item = choice_of(code).item
            now = _code_now(turn.plans.get(item), item, ids, code, plan_id)
            if now is None:
                all_codes = False
                was = picks.get(item)
                said = f": {_pick_facts(was)}" if was is not None else ""
                parts.append(f"item {item}, no longer in the plans{said}")
            else:
                parts.append(now)
        fares = " ".join(parts) if all_codes else "; ".join(parts)
        lines.append(f"{fares}: {option.reason}")
    return lines


def _code_now(plan, item: int, ids: Sequence[str], code: str, plan_id: str) -> str | None:
    """The code of a rejected fare in the plan in force, found by its supplier offer ids, or by
    its code where it holds none and its plan is still the one in force; None where it is gone."""
    if plan is None:
        return None
    if not ids:
        return code if plan.request_id == plan_id else None
    for place, alternative in enumerate(plan.alternatives):
        for fare_place, fare in enumerate(alternative.fares):
            if offer_ids(fare) == tuple(ids):
                return fare_code(item, place, fare_place)
    return None


def _rejected_picks(trip: Trip, plans: Sequence[str], codes: Sequence[str]) -> dict[int, Pick]:
    """The picks of a rejected option, by item, from the proposal holding it."""
    for proposal in trip.proposals:
        if proposal.plans == list(plans) and list(codes) in proposal.codes:
            option = proposal.options[proposal.codes.index(list(codes))]
            return {pick.item: pick for pick in option.picks}
    return {}


def _earlier_lines(requirements: TripRequirements, earlier: Sequence[EarlierPick]) -> list[str]:
    """Each item in force, with the pick of the earlier choice and what it was, or no pick."""
    if not earlier:
        return []
    by_item = {each.pick.item: each for each in earlier}
    lines = []
    for item in requirements.items:
        found = by_item.get(item.item)
        if found is None:
            lines.append(f"item {item.item}: no earlier pick, since the item came with a change")
            continue
        was = _pick_facts(found.pick)
        if found.code is None:
            lines.append(f"item {item.item}: no longer offered; it was {was}")
        else:
            lines.append(f"item {item.item}: {found.code}, {was}")
    return lines


def _pick_facts(pick: Pick) -> str:
    return f"{_offered(pick.offered)}; {_fare_terms(pick.fare)}"


def _catalogue(
    requirements: TripRequirements,
    catalogue: Catalogue,
    alternatives: Mapping[int, Sequence[Alternative]],
) -> str:
    """Every item's alternatives shown, in planning's order, each with its shared facts once and
    then one line a fare."""
    by_item: dict[int, list[Shown]] = {}
    for shown in catalogue.shown:
        by_item.setdefault(shown.item, []).append(shown)
    lines = []
    for item in requirements.items:
        lines.append(f"Item {item.item}, {_item_kind(requirements, item)}:")
        shown_here = by_item.get(item.item, [])
        if not shown_here:
            lines.append("  no alternative")
        for shown in shown_here:
            alternative = alternatives[item.item][shown.alternative]
            lines.append(f"  {_alternative_line(shown, alternative)}")
            for fare in shown.fares:
                code = fare_code(item.item, shown.alternative, fare)
                lines.append(f"    {code}: {_fare_line(alternative.fares[fare])}")
    return "\n".join(lines)


def _alternative_line(shown: Shown, alternative: Alternative) -> str:
    code = f"{shown.item}-{shown.alternative + 1:02d}"
    said = [
        _offered(alternative.offered),
        f"Planning's reason: {alternative.rationale.rstrip('.')}",
    ]
    if alternative.breaks:
        said.append(f"Every fare of it breaks: {'; '.join(alternative.breaks)}")
    return f"{code}: {'. '.join(said)}."


def _fare_line(fare: Fare) -> str:
    said = [_fare_terms(fare), f"Total {money_words(fare.total.amount, fare.total.currency)}"]
    if fare.bases:
        said.append(f"Bases: {', '.join(fare.bases)}")
    if fare.breaks:
        said.append(f"Breaks: {'; '.join(fare.breaks)}")
    return f"{'. '.join(said)}."


def _fare_terms(fare: Fare) -> str:
    if isinstance(fare, FlightsFare):
        tickets = [
            f"journeys {', '.join(str(n) for n in ticket.journeys)} on one ticket, "
            f"{ticket.fare_conditions}"
            if len(ticket.journeys) > 1
            else f"journey {ticket.journeys[0]} on one ticket, {ticket.fare_conditions}"
            for ticket in fare.tickets
        ]
        return "; ".join(tickets)
    assert isinstance(fare, StayFare)
    return f"{fare.room} room, rate {fare.rate_plan}, {fare.cancellation}"


def _offered(offered: Flights | Stay) -> str:
    if isinstance(offered, Flights):
        journeys = [_journey_flown(journey) for journey in offered.journeys]
        return f"{'; '.join(journeys)}; travel time {_duration(_minutes(offered))}"
    amenities = ", ".join(offered.amenities) or "none stated"
    rooms_said = f"{offered.rooms} room{'s' if offered.rooms > 1 else ''}"
    return (
        f"{offered.hotel}, {offered.stars} stars, {offered.area}, amenities: {amenities}; "
        f"check-in {offered.check_in}, check-out {offered.check_out}, {rooms_said}"
    )


def _journey_flown(journey: JourneyFlights) -> str:
    first = journey.segments[0]
    flights = ", ".join(
        f"{s.carrier}{s.number} {s.origin} {_time(s.departs, first.departs.date())} to "
        f"{s.destination} {_time(s.arrives, first.departs.date())}"
        for s in journey.segments
    )
    stops = len(journey.segments) - 1
    via = ", ".join(s.destination for s in journey.segments[:-1])
    said = "nonstop" if stops == 0 else f"{stops} stop{'s' if stops > 1 else ''} at {via}"
    return f"journey {journey.journey} on {first.departs.date()}: {flights}, {said}"


def _minutes(offered: Flights) -> int:
    return sum(
        int((j.segments[-1].arrives - j.segments[0].departs).total_seconds() // 60)
        for j in offered.journeys
    )


def _time(at: datetime, day: date) -> str:
    """A time of day, with its date when it is not the journey's day of departure."""
    return f"{at:%H:%M}" if at.date() == day else f"{at:%Y-%m-%d %H:%M}"


def _duration(minutes: int) -> str:
    hours, left = divmod(minutes, 60)
    return f"{hours} h {left:02d} min"


def _when(at: datetime) -> str:
    return f"{at:%Y-%m-%d %H:%M} UTC"


# --- the requirements, written alike in both requests


def _parties(requirements: TripRequirements) -> str:
    return "\n".join(f"  {_party(party)}" for party in requirements.parties)


def _party(party: Party) -> str:
    said = f"{party.adults} adult{'s' if party.adults > 1 else ''}"
    if party.children:
        ages = ", ".join(str(child.age) for child in party.children)
        said += f" and {len(party.children)} child{'ren' if len(party.children) > 1 else ''} "
        said += f"aged {ages}"
    return f"party {party.party}, {party.name}: {said}"


def _names(requirements: TripRequirements, item: TripItem) -> str:
    names = {party.party: party.name for party in requirements.parties}
    taking = [names[part.party] for part in item.parties]
    return taking[0] if len(taking) == 1 else ", ".join(taking[:-1]) + f" and {taking[-1]}"


def _item_kind(requirements: TripRequirements, item: TripItem) -> str:
    if item.wanted.kind == "flights":
        return f"flights for {_names(requirements, item)}"
    return f"a stay in {item.wanted.city} for {_names(requirements, item)}"


def _item_line(requirements: TripRequirements, item: TripItem, *, own: bool) -> str:
    """An item by number: its kind, its route or city, its dates, and the names of its parties,
    with any party's own dates; with `own`, also the item's own wishes."""
    wanted = item.wanted
    if wanted.kind == "flights":
        what = "; ".join(_journey_wanted(n, j) for n, j in enumerate(wanted.journeys, 1))
    else:
        count = rooms(item)
        what = (
            f"check-in {_day_range(wanted.check_in, wanted.earliest_check_in, wanted.latest_check_in)}"
            f", check-out "
            f"{_day_range(wanted.check_out, wanted.earliest_check_out, wanted.latest_check_out)}, "
            f"{count} room{'s' if count > 1 else ''}"
        )
    line = f"  {item.item}. {_item_kind(requirements, item)}: {what}"
    names = {party.party: party.name for party in requirements.parties}
    for part in item.parties:
        if part.from_date or part.to_date:
            line += (
                f"; {names[part.party]} from {part.from_date or 'the first day'} "
                f"to {part.to_date or 'the last day'}"
            )
    if own and item.preferences and item.preferences.strip():
        line += f"; their wishes for this item alone: {item.preferences.strip()}"
    return line


def _journey_wanted(number: int, journey: OriginDestination) -> str:
    said = (
        f"journey {number}, {journey.origin} to {journey.destination} on {journey.departure_date}"
    )
    before, after = journey.days_before or 0, journey.days_after or 0
    if before or after:
        said += f" (or up to {before} day{'s' if before != 1 else ''} before"
        said += f" and {after} day{'s' if after != 1 else ''} after)"
    return said


def _day_range(asked: date, earliest: date | None, latest: date | None) -> str:
    if earliest is None and latest is None:
        return str(asked)
    return f"{asked} (any day from {earliest or asked} to {latest or asked})"


def _item_days(requirements: TripRequirements, number: int) -> str:
    item = next(each for each in requirements.items if each.item == number)
    wanted = item.wanted
    if wanted.kind == "flights":
        days = ", ".join(str(journey.departure_date) for journey in wanted.journeys)
        return f"item {number} departs {days}"
    return f"item {number} from {wanted.check_in} to {wanted.check_out}"


def _budget_line(requirements: TripRequirements, place: int) -> str:
    budget = requirements.budgets[place]
    ends = []
    for end, word in (("at_most", "highest"), ("at_least", "lowest")):
        limit = getattr(budget, end)
        if limit is not None:
            firmness = "firm" if limit.firm else "soft"
            amount = money_words(limit.amount.amount, limit.amount.currency)
            ends.append(f"a {firmness} {word} total of {amount}")
    return f"budget {place + 1}, on {covering_words(budget, requirements)}: {' and '.join(ends)}"


def _scoped_line(wish: str, scope: str, items: Sequence[int]) -> str:
    applies = "the whole option" if scope == "trip" else items_words(list(items))
    return f"{wish}: {applies}"


def _block(lines) -> str:
    """Lines under a heading, each indented, opening with a line break; empty for none, so the
    heading's line is left out."""
    found = [f"\n  {line}" for line in lines]
    return "".join(found)
