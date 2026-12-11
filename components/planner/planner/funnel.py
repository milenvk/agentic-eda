"""The funnel: code between the two model steps for each specialist, step by step, in the
order of step 4 of the graph (`graph.py`).
"""

from collections import Counter
from dataclasses import dataclass

from travel_agency.events.planning import PlanRequested

from . import candidates, flights, stays
from .facts import Facts, Row
from .flights import Flights
from .narrowing import Narrowed, hard_filter, narrow
from .state import GroupOffers
from .stays import Stays
from .suppliers import HotelOffer
from .wishes import Predicate, Translation, Wishes, read


@dataclass
class Funnel:
    """Code's steps between the two model steps for one item, each with its result.

    The rank node is built from it, and the Planner's evaluation reads it to find the step
    losing a right answer.
    """

    wishes: Wishes
    facts: Facts  # the facts of the specialist's candidates
    passed: list | None = None  # the candidates or stays left by the hard filter
    remaining: list | None = None  # the same after the price check (for a stay, the same list)
    applied: list[Predicate] | None = None
    set_aside: list[Predicate] | None = None
    rows: list[Row] | None = None  # every row of the remaining candidates or stays, listed by day
    narrowed: Narrowed | None = None
    # flights: the candidates made by the offers, where above MOST_CANDIDATES
    before: int | None = None
    # flights: the tickets of several journeys reduced too, under the bound
    groups_reduced: bool = False
    price_check: Counter | None = None
    unavailable: str | None = None


def flights_funnel(
    request: PlanRequested, offers: list[GroupOffers], translation: Translation | None, limit: int
) -> Funnel:
    """The flights specialist's code between the two model calls, in order."""
    splits = candidates.splits(len(request.wanted.journeys))
    grouped = by_group(offers)
    schema = flights.schema(request, splits, grouped)
    wishes = read(translation, schema, flights.VOCABULARY, request.price)
    # A wish naming the number of tickets: each number of tickets keeps its cheapest, a row of
    # its own.
    named = [p.field.name for p in wishes.soft_predicates()] + [k.field.name for k in wishes.keys]
    by_tickets = "tickets" in named
    facts = Flights(request, by_tickets)
    funnel = Funnel(wishes, facts)

    # The hard filter on the offers: a predicate leaving no candidate is set aside.
    def offers_passing(grouped, predicate):
        test = facts.leg_passes(predicate)
        return {
            group: [legs for legs in bought if all(map(test, legs))]
            for group, bought in grouped.items()
        }

    def no_candidate(grouped) -> bool:
        return not any(candidates.count(split, grouped) for split in splits)

    on_journeys = [p for p in wishes.hard if p.field.level == "journey"]
    passing, applied, set_aside = hard_filter(grouped, on_journeys, offers_passing, no_candidate)
    funnel.applied, funnel.set_aside = applied, set_aside
    lines_up = (
        "No choice of flights lines up: no flight found departs "
        f"{_hours(candidates.SHORTEST_STOPOVER)} or more after the one before it lands."
    )
    if no_candidate(passing):
        funnel.unavailable = lines_up
        return funnel

    # The bound on candidates, then every candidate, each way of buying the same flights kept.
    bounded = candidates.bound(splits, passing, facts.best_first(wishes))
    funnel.before, funnel.groups_reduced = bounded.before, bounded.groups_reduced
    every = candidates.build(splits, bounded.offers)
    if not every:
        funnel.unavailable = lines_up
        return funnel

    # The hard filter on the candidates, then the price check among the candidates left: a
    # way of buying wanted as a must is never lost to a cheaper one.
    def candidates_passing(open_candidates, predicate):
        test = facts.passes(predicate)
        return [c for c in open_candidates if test(c)]

    on_item = [p for p in wishes.hard if p.field.level == "item"]
    funnel.passed, applied_too, set_aside_too = hard_filter(
        every, on_item, candidates_passing, lambda c: not c
    )
    funnel.applied += applied_too
    funnel.set_aside += set_aside_too
    built = candidates.cheaper(funnel.passed, by_tickets)
    funnel.remaining, funnel.price_check = built.candidates, built.price_check

    # The rows, the fork, and the cut.
    funnel.rows = facts.rows(funnel.remaining)
    funnel.narrowed = narrow(funnel.rows, limit, wishes, facts)
    return funnel


def stays_funnel(
    request: PlanRequested, offers: list[HotelOffer], translation: Translation | None, limit: int
) -> Funnel:
    """The stays specialist's code between the two model calls, in order."""
    facts = Stays(request, offers)
    funnel = Funnel(read(translation, facts.schema(), stays.VOCABULARY, request.price), facts)

    def passing(kept, predicate):
        test = facts.passes(predicate)
        return [offer for offer in kept if test(offer)]

    funnel.passed, funnel.applied, funnel.set_aside = hard_filter(
        offers, funnel.wishes.hard, passing, lambda kept: not kept
    )
    funnel.remaining = funnel.passed
    funnel.rows = facts.rows(funnel.remaining)
    funnel.narrowed = narrow(funnel.rows, limit, funnel.wishes, facts)
    return funnel


def by_group(offers: list[GroupOffers]) -> candidates.Offers:
    """The offers found, each as its legs, by the group of journeys covered."""
    return {
        tuple(g.group): [candidates.legs_of(offer, tuple(g.group)) for offer in g.offers]
        for g in offers
    }


def _hours(minutes: int) -> str:
    """A number of minutes, of whole hours (SHORTEST_STOPOVER), in words, such as "three hours"."""
    words = {1: "one hour", 2: "two hours", 3: "three hours", 4: "four hours"}
    return words.get(minutes // 60, f"{minutes // 60} hours")
