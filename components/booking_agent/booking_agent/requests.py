"""The Trip's state written as a model or the Planner reads it.

The module composes no text for planning: a plan request carries its wishes as fields, and
`planning_wish` maps a wish of the Trip's to planning's by an exhaustive match, a wish on items
judged on the item and a wish on the trip across the whole. The Planner writes them for its own
model.

The three requests of the Booking agent's model are written here too, each by rendering its
prompt file with values formatted by code: `scope_request` for the scoping turn,
`merge_request` for the merge turn, and `propose_request` for the proposing turn, from the
catalogue built for the turn by `combine`. The first two read wishes by the same rules, which
stand once in `wish_reading.v1.md` and are one variable of both prompts.
The proposing request names every fare by its code, `<item>-<two digits><letter>`, and the
model names fares by those codes alone.
"""

from __future__ import annotations

import os
import re
from collections.abc import Collection, Mapping, Sequence
from datetime import date, datetime
from typing import TYPE_CHECKING

from travel_agency.events.booking import Budget, Party, Pick, TripItem, TripRequirements, Wish
from travel_agency.events import planning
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

from .catalogue import CAP, Catalogue, Computed, EarlierPick, Kept, Shown, cut_words
from .pricing import BudgetSum, alternative_code, choice_of, fare_code, offer_ids
from .prompts import render
from .requirements import (
    LimitName,
    budget_name,
    budget_on,
    coverage,
    items_words,
    limit_passed,
    money_words,
    moved_limits,
    rooms,
)
from .timeline import travel_minutes

if TYPE_CHECKING:
    from .trip import RequirementsRevision, Trip

# Said beside a soft limit, in its budget's line (`Trip.limits_passed_when_approved`).
PASSED_WHEN_APPROVED = "already passed by the option approved, and unchanged since"


def planning_wish(wish: Wish) -> planning.Wish:
    """A wish of the Trip's as planning reads it: its words, its strength, and where it is
    judged, on the item for a wish on items and across the whole for a wish on the trip.
    Planning declares its own strengths, so a strength of the Trip's unknown to planning is
    refused there."""
    match wish.applies_to.kind:
        case "items":
            judged = "item"
        case "trip":
            judged = "whole"
        case other:
            raise ValueError(f"a wish on {other} has no place of judging in planning")
    return planning.Wish(words=wish.words, strength=wish.strength, judged=judged)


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


def _wish_reading() -> str:
    """The rules of reading one wish (who asks it, where it applies, how strong it is), which
    stand once in a file of their own and are rendered into the scoping and merge prompts."""
    return render("wish_reading").removesuffix("\n")


# --- the scoping request


def scope_request(trip: Trip) -> str:
    """The scoping turn's request: the parties, the items by number, the party writing where
    the request names one, and the request's words. No budget is sent: a budget in a trip's
    description was read as a wish."""
    turn, requirements = trip.scoping, trip.requirements
    if turn is None:
        raise RuntimeError("the trip is not waiting for a scope")
    return render(
        "scope",
        wish_reading=_wish_reading(),
        parties=_parties(requirements),
        items="\n".join(_item_line(requirements, item) for item in requirements.items),
        writer=_writer(requirements, turn.writer),
        text=trip.revision.said[0],
    )


# --- the merge request


def merge_request(trip: Trip) -> str:
    """The merge turn's request: the parties, the items by number, the wishes in force as the
    change's steps left them, each under its id, the items new or changed, the party writing
    where it is on the trip after the change, and the change's new words, or `none`. No budget
    is sent, as in the scoping request."""
    turn, requirements = trip.merging, trip.requirements
    if turn is None:
        raise RuntimeError("the trip is not waiting for a merge")
    in_force = sorted(trip.revision.wishes, key=lambda wish: int(wish.id[1:]))
    return render(
        "merge",
        wish_reading=_wish_reading(),
        parties=_parties(requirements),
        items="\n".join(_item_line(requirements, item) for item in requirements.items),
        wishes="\n".join(_merged_line(requirements, wish) for wish in in_force) or "  none",
        changed_items=items_words(list(turn.items)) if turn.items else "",
        writer=_writer(requirements, turn.writer),
        text="none" if turn.words is None else turn.words,
    )


def _merged_line(requirements: TripRequirements, wish: Wish) -> str:
    """A wish in force as the merge turn reads it: its id, its strength, the numbers and the
    names of the parties asking it, where it applies, and its words."""
    where = wish.applies_to
    scope = "scope trip" if where.kind == "trip" else f"scope items: {items_words(where.items)}"
    asking = _asking(requirements, wish)
    return f"  {wish.id} ({wish.strength}; asked by {asking}; {scope}): {wish.words}"


def _asking(requirements: TripRequirements, wish: Wish) -> str:
    """The parties asking a wish, by the numbers the tools take and by their names."""
    names = {party.party: party.name for party in requirements.parties}
    numbers = sorted(wish.asked_by)
    said = _joined([str(number) for number in numbers])
    kind = "party" if len(numbers) == 1 else "parties"
    return f"{kind} {said}, {_joined([names[number] for number in numbers])}"


# --- the proposing request


def propose_request(trip: Trip) -> str:
    """The proposing turn's request, from the turn opened by `combine`: the parties, the
    budgets, the items, the wishes as written and as read, what code found, the options rejected
    and the earlier choice, the suggestions, code's combinations already priced, and last the
    catalogue, the data of the decision.

    Where the option approved earlier is shown, a soft limit passed by it and unchanged since is
    said to be so in its budget's line, and what the parties said is told apart by that
    approval: their words and the reasons of the rejections each carry a mark, and every reason
    given with a change since is shown. Elsewhere nothing is marked, and the reason of the
    change in force is shown alone."""
    from .trip import MOST_OPTIONS, MOST_SUGGESTIONS  # the Trip composes its briefs here

    turn, requirements, revision = trip.proposing, trip.requirements, trip.revision
    if turn is None:
        raise RuntimeError("the trip is not waiting for a proposal")
    catalogue = turn.catalogue
    alternatives = {item: plan.alternatives for item, plan in turn.plans.items()}
    approved = trip.approved_revision if catalogue.earlier else None
    passed = trip.limits_passed_when_approved if catalogue.earlier else frozenset()
    return render(
        "propose",
        most_options=MOST_OPTIONS,
        most_suggestions=MOST_SUGGESTIONS,
        parties=_parties(requirements),
        budgets=_block(_budget_line(budget, passed) for budget in requirements.budgets),
        items="\n".join(_item_line(requirements, item) for item in requirements.items),
        text=_said(revision.said, approved),
        scoped=_block(_scoped_line(requirements, wish) for wish in revision.wishes),
        cause=_cause(trip),
        unexamined=len(catalogue.shown) if turn.answers is None else "",
        rejected=_block(_rejected_lines(trip)),
        rejections=_block(_rejection_lines(trip, approved)),
        earlier=_block(_earlier_lines(requirements, catalogue.earlier)),
        change=(revision.reason or "") if approved is None else "",
        changes=_block(_changes_since(trip, approved)),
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
    fares' codes, its total, each budget's sum with its distance from each limit, and, for the
    closest to the option approved earlier, the items held to planning's marks, where there are
    any, and what it keeps for each item, or for each journey of an item where they differ."""
    found = combination.priced
    currency = found.total.currency
    parts = [f"total {money_words(found.total.amount, currency)}"]
    parts += [_budget_sum(sums) for sums in found.budgets]
    if combination.held_to_marks:
        parts.append(_held_to_marks(combination.held_to_marks))
    if combination.kept:
        kinds = {item.item: item.wanted.kind for item in requirements.items}
        kept = [_kept(each, kinds[each.item]) for each in combination.kept]
        parts.append(f"beside the option approved: {'; '.join(kept)}")
    return f"{' and '.join(combination.names)}: {' '.join(found.codes)}: {'; '.join(parts)}"


def _held_to_marks(held: Mapping[int, Sequence[str]]) -> str:
    """The items held to planning's marks in the closest combination, with the wishes stated on
    them since the approval. The marks are counted over all of these items, so they are named
    together."""
    wishes = sorted({id for ids in held.values() for id in ids}, key=lambda id: int(id[1:]))
    items = items_words(sorted(held)) + (" together" if len(held) > 1 else "")
    return (
        f"for {_joined(wishes)}, stated or changed since the approval, code counted the broken "
        f"wishes on {items}: no combination within the limits has fewer"
    )


def _kept(kept: Kept, kind: str) -> str:
    """What the closest combination keeps of one item's pick, or of one journey of it, in words."""
    of = f"item {kept.item}"
    if kept.journey is not None:
        of += f", journey {kept.journey}"
        same, moved = "the same flight", "on another day"
    elif kind == "flights":
        same, moved = "the same flights", "on other days"
    else:
        same, moved = "the same hotel", "on other days or with another number of rooms"
    match kept.keeps:
        case "the same flight":
            return f"{of}, {same} on the same terms"
        case "other terms":
            return f"{of}, {same} on other terms"
        case "other days or rooms":
            return f"{of}, {same} {moved}, on the same terms"
        case "other days or rooms, on other terms":
            return f"{of}, {same} {moved}, on other terms"
        case _:
            return f"{of}, {kept.keeps}"


def _budget_sum(sums: BudgetSum) -> str:
    """A budget's sum for a combination, the budget named by what it covers."""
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
    amount = money_words(sums.sum.amount, sums.sum.currency)
    return f"the budget on {budget_name(sums.covers)}, {amount}, {', '.join(said)}"


def _cause(trip: Trip) -> str:
    """Why no combination can be shown, from what code found: the items with nothing found and
    planning's reasons; the items whose dates do not meet; or the nearest combination with every
    firm limit passed by it. Empty where a combination can be shown. A proposing turn has no
    other cause."""
    turn, requirements = trip.proposing, trip.requirements
    if turn.cause is None:
        return ""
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
        passed = [
            limit_passed(budget_on(requirements, move.coverage), move.end, move.amount)
            for move in moved_limits(requirements, nearest.sums).moves
        ]
        return (
            f"no combination whose dates line up keeps within every firm limit; the nearest, "
            f"{codes}, passes {'; '.join(passed)}"
        )
    raise ValueError(f"a proposing turn has no cause {turn.cause!r}")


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
    """Each item in force, with the pick of the earlier choice, what of it is still on offer and
    what it was, or no pick."""
    if not earlier:
        return []
    by_item = {each.pick.item: each for each in earlier}
    lines = []
    for item in requirements.items:
        found = by_item.get(item.item)
        if found is None:
            lines.append(f"item {item.item}: no earlier pick, since the item came with a change")
            continue
        lines.append(f"item {item.item}: {_still_offered(found)}{_pick_facts(found.pick)}")
    return lines


def _still_offered(earlier: EarlierPick) -> str:
    """What of an earlier pick is still on offer, in the words before what it was: its fare, under
    its code; its flights or its hotel alone, under the code of their alternative; or neither."""
    if earlier.code is not None:
        return f"{earlier.code}, "
    flights, code = earlier.pick.offered.kind == "flights", earlier.alternative_code
    if code is not None:
        same = (
            "the same flights still are, on the same days"
            if flights
            else "the same hotel still is, on the same dates with as many rooms"
        )
        return f"its fare is no longer offered, but {same}, as {code}; it was "
    gone = (
        "its flights are no longer offered together on the same days"
        if flights
        else "its hotel is no longer offered on the same dates with as many rooms"
    )
    return f"{gone}; it was "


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
    code = alternative_code(shown.item, shown.alternative)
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
        return f"{'; '.join(journeys)}; travel time {_duration(travel_minutes(offered))}"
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
    return _joined([names[part.party] for part in item.parties])


def _item_kind(requirements: TripRequirements, item: TripItem) -> str:
    if item.wanted.kind == "flights":
        return f"flights for {_names(requirements, item)}"
    return f"a stay in {item.wanted.city} for {_names(requirements, item)}"


def _item_line(requirements: TripRequirements, item: TripItem) -> str:
    """An item by number: its kind, its route or city, its dates, and the names of its parties,
    with any party's own dates."""
    wanted = item.wanted
    if wanted.kind == "flights":
        what = "; ".join(_journey_wanted(n, j) for n, j in enumerate(wanted.journeys, 1))
    else:
        count = rooms(item)
        what = (
            f"check-in "
            f"{_day_range(wanted.check_in, wanted.earliest_check_in, wanted.latest_check_in)}"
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


def _budget_line(budget: Budget, passed: Collection[LimitName]) -> str:
    """A budget with its ends and their firmness, named by what it covers. `passed` names the
    soft limits passed by the option approved earlier and unchanged since."""
    ends = []
    for end, word in (("at_most", "highest"), ("at_least", "lowest")):
        limit = getattr(budget, end)
        if limit is not None:
            firmness = "firm" if limit.firm else "soft"
            amount = money_words(limit.amount.amount, limit.amount.currency)
            said = f"a {firmness} {word} total of {amount}"
            if (coverage(budget.covers), end) in passed:
                said += f" ({PASSED_WHEN_APPROVED})"
            ends.append(said)
    return f"the budget on {budget_name(budget.covers)}: {' and '.join(ends)}"


def _writer(requirements: TripRequirements, number: int | None) -> str:
    """The party writing, by number and name; empty where none is named, or where that party is
    not on the trip, so that the line is left out."""
    names = {party.party: party.name for party in requirements.parties}
    if number not in names:
        return ""
    return f"party {number}, {names[number]}"


def _joined(said: Sequence[str]) -> str:
    """Words joined as a list is read: "a", "a and b", "a, b and c"."""
    if len(said) == 1:
        return said[0]
    return ", ".join(said[:-1]) + f" and {said[-1]}"


def _scoped_line(requirements: TripRequirements, wish: Wish) -> str:
    """A wish in force: its id, its strength, the numbers and the names of the parties asking it,
    its words, and the items it applies to, or the whole option."""
    asking = _asking(requirements, wish)
    where = wish.applies_to
    applies = "the whole option" if where.kind == "trip" else items_words(list(where.items))
    return f"{wish.id} ({wish.strength}; asked by {asking}): {wish.words}: {applies}"


def _said(said: Sequence[str], approved: RequirementsRevision | None) -> str:
    """The parties' words about their wishes: the one text said, or each text said on a line
    of its own, numbered in the order said; `none` where none was said. Where the revision
    approved is given, each text carries its mark: a revision's texts are those of the revision
    changed, then the new ones, so those said before the approval come first, as many as the
    revision approved holds."""
    if not said:
        return "none"
    if approved is not None:
        before = len(approved.said)
        said = [f"{_mark(place >= before)}{text}" for place, text in enumerate(said)]
    if len(said) == 1:
        return said[0]
    return "\n".join(f"  {number}. {text}" for number, text in enumerate(said, 1))


def _mark(since: bool) -> str:
    """The mark of what the parties said, by the approval of the option shown."""
    return "since the approval: " if since else "before the approval: "


def _rejection_lines(trip: Trip, approved: RequirementsRevision | None) -> list[str]:
    """Every reason given with a rejection of the trip, with its time and, where the revision
    approved is given, its mark."""
    if approved is None:
        return [f"{_when(at)}: {reason}" for at, reason in trip.rejections]
    return [
        f"{_when(at)}, {_mark(trip.since_approval(revision, at))}{reason}"
        for revision in trip.revisions
        for at, reason in revision.rejections
    ]


def _changes_since(trip: Trip, approved: RequirementsRevision | None) -> list[str]:
    """Every reason given with a change since the approval, in the order said; none for a
    change giving no reason, and none where no revision approved is given."""
    if approved is None:
        return []
    since = [each for each in trip.revisions if trip.since_approval(each, each.stated_at)]
    return [each.reason for each in since if each.reason and each.reason.strip()]


def _block(lines) -> str:
    """Lines under a heading, each indented, opening with a line break; empty for none, so the
    heading's line is left out."""
    found = [f"\n  {line}" for line in lines]
    return "".join(found)
