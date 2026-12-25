"""What a proposing turn shows, as data: every fare shown with its code, the alternatives cut
to the cap, the list of suggestions with their codes, the combinations computed by code with
their sums, and on a reopened trip the customer's earlier choice.

The catalogue is built once for the turn, before its first request, so that every request of
the turn shows the same fares though an offer lapses between them. The Trip's `present` reads
the fares shown from it and refuses a fare on offer but not shown, `present` and
`request_clarification` read the suggestions' codes from it, and the agent writes the request's
text from it.

The cut. The catalogue holds at most `cap` alternatives over all items, whatever their fares
(`BOOKING_PROPOSING_CAP`, 150 by default). When the plans hold more, every item gets an equal
share, an item with fewer alternatives than its share passes the remainder on, and an item's
list is cut from the end of the Planner's order. The alternatives of code's combinations (four,
and on a reopened trip a fifth, the closest to the earlier choice), and on a reopened trip
those of the earlier choice (where the fare of a pick is gone, the alternative still buying its
flights or its hotel), are always kept with every fare on offer: they count within their item's
share, and only where they alone pass it does the catalogue pass the cap. A fare is
shown under the code of its place in the plan (`pricing.fare_code`), so a cut leaves gaps in
the codes and changes none.
"""

import logging
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Literal

from travel_agency.events.booking import Pick, Suggestion, TripRequirements
from travel_agency.events.planning import Alternative, StayFare

from .combinations import (
    Answers,
    Choice,
    Combination,
    Place,
    Unit,
    same_offered,
    same_on_any_days,
    units,
    units_on_same_terms,
)
from .pricing import Priced, Rejected, alternative_code, fare_code, offer_ids, price

log = logging.getLogger(__name__)

CAP = 150  # the most alternatives a proposing request shows, over all items

# Code's combinations, in the order shown, each by the name of its measure: four, and on a trip
# approved earlier a fifth, the closest to the option approved.
CHEAPEST = "the cheapest"
ON_DATES_ASKED = "the cheapest on the dates asked for"
FASTEST = "the fastest"
BEST_VALUE = "the one of best-value fares"
CLOSEST = "the closest to the option approved earlier"


@dataclass(frozen=True)
class Shown:
    """One alternative shown, by its place in its item's plan, with the fares shown of it."""

    item: int
    alternative: int  # its place in the plan, from 0
    fares: tuple[int, ...]  # the places of the fares shown, from 0, in the plan's order

    @property
    def codes(self) -> tuple[str, ...]:
        return tuple(fare_code(self.item, self.alternative, fare) for fare in self.fares)


@dataclass(frozen=True)
class Listed:
    """A suggestion of the list, under its code."""

    code: str  # S1, S2, ...
    suggestion: Suggestion


# What the closest combination keeps of an item's pick approved earlier: the pick itself; its
# flights or its hotel, on other terms; its flights on other days, or its hotel on other dates or
# with another number of rooms, on the terms approved or on others, where the dates or the rooms
# asked for changed since the approval; neither; or the item had no pick. Of one journey it is the
# same, said of the journey's flight: a flight kept on its terms is no pick approved, since the
# pick is the whole ticket or tickets of the item.
Keeps = Literal[
    "the pick approved",
    "the same flight",
    "other terms",
    "other days or rooms",
    "other days or rooms, on other terms",
    "another pick",
    "another flight",
    "no earlier pick",
    "no earlier flight",
]


@dataclass(frozen=True)
class Kept:
    """What the closest combination keeps of the option approved earlier, for one item, or for one
    journey of an item where its journeys do not all keep the same."""

    item: int
    keeps: Keeps
    journey: int | None = None  # the number of that journey; None for the whole item


@dataclass(frozen=True)
class Computed:
    """A combination computed by code, shown already priced, under the name of every measure
    answered by it."""

    names: tuple[str, ...]  # of CHEAPEST, ON_DATES_ASKED, FASTEST, BEST_VALUE and CLOSEST
    priced: Priced
    # for the closest alone, in the order of the items: one per item, or one per journey of it
    kept: tuple[Kept, ...] = ()
    # for the closest alone: the items held to planning's marks, each with the ids of the wishes
    # stated on it since the approval
    held_to_marks: Mapping[int, Sequence[str]] = field(default_factory=dict)


@dataclass(frozen=True)
class EarlierPick:
    """A pick of the customer's earlier choice, in one of three states: its fare is on offer; its
    fare is gone, and an alternative on offer buys the same flights or hotel exactly; or no
    alternative on offer does."""

    pick: Pick
    place: Place | None  # of the fare on offer holding its supplier offer ids; None when gone
    alternative: int | None = None  # where that fare is gone, the place of that alternative

    @property
    def code(self) -> str | None:
        """The code of that fare, or None."""
        return None if self.place is None else fare_code(self.pick.item, *self.place)

    @property
    def alternative_code(self) -> str | None:
        """Where that fare is gone, the code of the alternative buying the same, or None."""
        if self.alternative is None:
            return None
        return alternative_code(self.pick.item, self.alternative)


@dataclass(frozen=True)
class Catalogue:
    """What one proposing turn shows."""

    shown: tuple[Shown, ...]  # by item, then in the Planner's order
    suggestions: tuple[Listed, ...]
    computed: tuple[Computed, ...]
    earlier: tuple[EarlierPick, ...]  # empty unless the trip is reopened

    def suggestion(self, code: str) -> Suggestion | None:
        """The suggestion listed under a code, or None."""
        return next((listed.suggestion for listed in self.suggestions if listed.code == code), None)


def earlier_choice(
    picks: Sequence[Pick],
    plans: Mapping[int, Sequence[Alternative]],
    on_offer: Mapping[int, Collection[Place]],
) -> tuple[EarlierPick, ...]:
    """Each pick of the earlier choice with the first fare on offer, in the Planner's order,
    holding its supplier offer ids; or, with none, with the first alternative on offer buying the
    same flights or hotel, every journey or the stay (`same_offered`); or with neither."""
    found = []
    for pick in picks:
        wanted = offer_ids(pick.fare)
        places = sorted(on_offer.get(pick.item, ()))
        alternatives = plans.get(pick.item, ())
        same = (p for p in places if offer_ids(alternatives[p[0]].fares[p[1]]) == wanted)
        place, buying = next(same, None), None
        if place is None:
            buying = next((a for a, _ in places if _buys_the_same(pick, alternatives[a])), None)
        found.append(EarlierPick(pick=pick, place=place, alternative=buying))
    return tuple(found)


def _buys_the_same(pick: Pick, alternative: Alternative) -> bool:
    """Whether an alternative buys the flights of every journey of a pick and of no other, or its
    stay, exactly as approved."""
    before, now = pick.offered, alternative.offered
    return units(before) == units(now) == same_offered(before, now)


def computed(
    answers: Answers | None,
    *,
    requirements: TripRequirements,
    plans: Mapping[int, Sequence[Alternative]],
    on_offer: Mapping[int, Collection[Place]],
    rejected: Rejected,
    earlier: Sequence[Pick] = (),
    on_any_days: bool = False,
    held_to_marks: Mapping[int, Sequence[str]] | None = None,
    measures: Sequence[str] = (CHEAPEST, ON_DATES_ASKED, FASTEST, BEST_VALUE, CLOSEST),
) -> tuple[Computed, ...]:
    """Code's combinations of the measures named, in their order, each priced: one entry for
    combinations coinciding, holding every name, and none for a rejected combination. `earlier`
    holds the picks handed to the answers for the closest, which says what it keeps of them for
    each item, or for each journey of an item where they differ. `on_any_days` is the one handed
    with them: where it is false, the same flights or hotel on other days or with other rooms are
    another pick. `held_to_marks` holds the items handed with them as held to planning's marks,
    each with the ids of the wishes stated on it since the approval, and the closest holds it
    too."""
    if answers is None:
        return ()
    by_measure = {
        CHEAPEST: answers.cheapest,
        ON_DATES_ASKED: answers.cheapest_on_dates_asked,
        FASTEST: answers.fastest,
        BEST_VALUE: answers.best_value,
        CLOSEST: answers.closest,
    }
    grouped: dict[tuple, list[str]] = {}
    for name in measures:
        combination: Combination | None = by_measure[name]
        if combination is not None:
            grouped.setdefault(combination.choices, []).append(name)
    found = []
    for choices, names in grouped.items():
        codes = [fare_code(c.item, c.alternative, c.fare) for c in choices]
        priced = price(
            codes,
            requirements=requirements,
            plans=plans,
            on_offer=on_offer,
            rejected=rejected,
        )
        if isinstance(priced, Priced):
            made = Computed(names=tuple(names), priced=priced)
            if CLOSEST in names:
                kept = _kept(choices, earlier, plans, on_any_days)
                made = replace(made, kept=kept, held_to_marks=held_to_marks or {})
            found.append(made)
    return tuple(found)


def _kept(
    choices: Sequence[Choice],
    earlier: Sequence[Pick],
    plans: Mapping[int, Sequence[Alternative]],
    on_any_days: bool,
) -> tuple[Kept, ...]:
    """What a combination keeps of the picks approved earlier, item by item."""
    picks = {pick.item: pick for pick in earlier}
    found: list[Kept] = []
    for choice in choices:
        alternative = plans[choice.item][choice.alternative]
        pick = picks.get(choice.item)
        found += _kept_of(choice.item, pick, alternative, choice.fare, on_any_days)
    return tuple(found)


def _kept_of(
    item: int, pick: Pick | None, alternative: Alternative, fare_place: int, on_any_days: bool
) -> list[Kept]:
    """What one item keeps of its pick: said once where each of its journeys keeps the same and
    the pick had those journeys, and by journey elsewhere."""
    if pick is None:
        return [Kept(item, "no earlier pick")]
    offered, fare = alternative.offered, alternative.fares[fare_place]
    if pick.offered.kind != offered.kind:
        return [Kept(item, "another pick")]
    exactly = same_offered(pick.offered, offered)
    kept = exactly | same_on_any_days(pick.offered, offered) if on_any_days else exactly
    on_terms = units_on_same_terms(pick.fare, fare)
    # A room of another type is no pick approved, though its rate plan is the same.
    if isinstance(fare, StayFare) and fare.room != pick.fare.room:
        on_terms = frozenset()

    def keeps(unit: Unit) -> Keeps:
        if unit not in kept:
            return "another pick"
        if unit in exactly:
            return "the pick approved" if unit in on_terms else "other terms"
        return "other days or rooms" if unit in on_terms else "other days or rooms, on other terms"

    before, now = units(pick.offered), units(offered)
    said = {unit: keeps(unit) for unit in now}
    if before == now and len(set(said.values())) == 1:
        return [Kept(item, next(iter(said.values())))]
    return [
        Kept(item, _of_a_flight(said[n]) if n in before else "no earlier flight", journey=n)
        for n in sorted(now)
    ]


def _of_a_flight(keeps: Keeps) -> Keeps:
    """What is kept of a pick, said of the flight of one journey."""
    match keeps:
        case "the pick approved":
            return "the same flight"
        case "another pick":
            return "another flight"
        case _:
            return keeps


def shares(counts: Mapping[int, int], cap: int) -> dict[int, int]:
    """Each item's share of the cap: equal, an item with fewer alternatives than its share
    passing the remainder on, and a remainder left at the end going to the lowest numbers."""
    left, room, share = dict(counts), cap, {}
    while left:
        each = room // len(left)
        small = {item: count for item, count in left.items() if count <= each}
        if not small:
            break
        for item, count in small.items():
            share[item] = count
            room -= count
            del left[item]
    if left:
        each, extra = divmod(room, len(left))
        for place, item in enumerate(sorted(left)):
            share[item] = each + (1 if place < extra else 0)
    return share


def cut(
    on_offer: Mapping[int, Collection[Place]],
    *,
    cap: int,
    kept: Mapping[int, Collection[int]],
) -> tuple[Shown, ...]:
    """The alternatives shown, each with its fares on offer: an item's kept alternatives, and
    then the others in the Planner's order up to its share."""
    fares: dict[int, dict[int, list[int]]] = {}
    for item, places in on_offer.items():
        for alternative, fare in sorted(places):
            fares.setdefault(item, {}).setdefault(alternative, []).append(fare)
    share = shares({item: len(alternatives) for item, alternatives in fares.items()}, cap)
    shown = []
    for item in sorted(fares):
        always = [a for a in fares[item] if a in set(kept.get(item, ()))]
        others = [a for a in fares[item] if a not in always]
        taken = set(always) | set(others[: max(share[item] - len(always), 0)])
        shown += [Shown(item, a, tuple(fares[item][a])) for a in sorted(taken)]
    return tuple(shown)


def kept_alternatives(
    earlier: Sequence[EarlierPick], combinations: Sequence[Computed] = ()
) -> dict[int, set[int]]:
    """The alternatives always kept, by item: those of the earlier choice still offered, on its
    fare or on others alone, and those of the combinations computed by code."""
    kept: dict[int, set[int]] = {}
    for pick in earlier:
        alternative = pick.alternative if pick.place is None else pick.place[0]
        if alternative is not None:
            kept.setdefault(pick.pick.item, set()).add(alternative)
    for combination in combinations:
        for choice in combination.priced.choices:
            kept.setdefault(choice.item, set()).add(choice.alternative)
    return kept


def places_of(shown: Sequence[Shown]) -> dict[int, set[Place]]:
    """The fares of a cut, by item."""
    found: dict[int, set[Place]] = {}
    for each in shown:
        found.setdefault(each.item, set()).update((each.alternative, f) for f in each.fares)
    return found


def catalogue(
    *,
    on_offer: Mapping[int, Collection[Place]],
    cap: int,
    suggestions: Sequence[Suggestion],
    computed: Sequence[Computed],
    earlier: Sequence[EarlierPick],
) -> Catalogue:
    """The catalogue of a turn, from the fares on offer and what code computed."""
    kept = kept_alternatives(earlier, computed)
    shown = cut(on_offer, cap=cap, kept=kept)
    counts = cut_words(on_offer, shown)
    if counts:
        log.info("the proposing request is cut to %d alternatives: %s", cap, counts)
    return Catalogue(
        shown=shown,
        suggestions=tuple(Listed(f"S{n}", s) for n, s in enumerate(suggestions, 1)),
        computed=tuple(computed),
        earlier=tuple(earlier),
    )


def cut_words(on_offer: Mapping[int, Collection[Place]], shown: Sequence[Shown]) -> str:
    """Each item cut, with how many of its alternatives on offer are shown, such as "item 1, 40
    of 64 shown"; empty when the cap cut nothing."""
    said = []
    for item in sorted(on_offer):
        offered = len({alternative for alternative, _ in on_offer[item]})
        kept = sum(1 for each in shown if each.item == item)
        if kept < offered:
            said.append(f"item {item}, {kept} of {offered} shown")
    return "; ".join(said)
