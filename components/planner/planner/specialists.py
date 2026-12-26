"""The two specialists: what differs between flights and stays around the shared pipeline.

A specialist names its two prompts, its words (`notes.py`), its funnel (`funnel.py`), the
values of each prompt, and how an alternative's offers are bought and carried by the plan. Its
candidates' facts are in `flights.py` and `stays.py`.
"""

from collections.abc import Callable
from dataclasses import dataclass

from . import candidates, flights, stays
from .candidates import Candidate
from .funnel import Funnel, by_group, flights_funnel, stays_funnel
from .notes import FLIGHTS_WORDS, STAYS_WORDS, Words
from .state import Bought, PlannerState
from .stays import Stays
from .suppliers import HotelOffer


@dataclass(frozen=True)
class Specialist:
    """What differs between the two specialists, around the shared pipeline."""

    translate: str  # the translation's prompt
    rank: str  # the ranking's prompt; its typed answer is built for each call (`ranking_for`)
    words: Words
    funnel: Callable[[PlannerState, int], Funnel]  # the state and the limit
    translation_variables: Callable[[PlannerState], dict]
    ranking_variables: Callable[[PlannerState], dict]
    bought: Callable[..., list[Bought]]  # a variant: the offers buying it
    # what is offered, and the fare buying it, from a fare's offers
    item: Callable[[PlannerState], Callable[[list[Bought]], tuple]]


# The flights specialist


def _flights_funnel(state: PlannerState, limit: int) -> Funnel:
    return flights_funnel(state.request, state.offers, state.translation, limit, state.left_out)


def _every_flight_offer(state: PlannerState) -> list:
    return [offer for g in state.offers for offer in g.offers]


def _flights_translation(state: PlannerState) -> dict:
    request = state.request
    every = _every_flight_offer(state)
    splits = candidates.splits(len(request.wanted.journeys))
    schema = flights.schema(request, splits, by_group(state.offers))
    return {
        "vocabulary": ", ".join(flights.VOCABULARY),
        "currency": every[0].price.currency,
        "item": flights.item_text(request),
        "fares": flights.fares_text(every),
        "schema": schema.text(every[0].price.currency),
        **state.search_told,
    }


def _flights_ranking(state: PlannerState) -> dict:
    every, left_out = _every_flight_offer(state), state.left_out
    return {
        "currency": every[0].price.currency,
        "item": flights.item_text(state.request),
        "fares": flights.fares_text(every),
        **state.search_told,
        # the most days moved with every ticket of several journeys searched for
        "cut_short": "" if left_out is None else str(left_out.days_moved_covered),
    }


def _candidate_bought(candidate: Candidate) -> list[Bought]:
    """A candidate's tickets, each by its offer and its group."""
    return [
        Bought(offer_id=offer.offer_id, group=list(group))
        for offer, group in zip(candidate.offers, candidate.split, strict=True)
    ]


def _flights_of(state: PlannerState) -> Callable[[list[Bought]], tuple]:
    """Each offer found by its group and its id: an id alone may name offers of two groups."""
    index = {(tuple(g.group), offer.offer_id): offer for g in state.offers for offer in g.offers}

    def flights_item(bought: list[Bought]) -> tuple:
        return flights.flights_item(
            [(index[(tuple(b.group), b.offer_id)], tuple(b.group)) for b in bought]
        )

    return flights_item


FLIGHTS = Specialist(
    translate="translate_flights",
    rank="rank_flights",
    words=FLIGHTS_WORDS,
    funnel=_flights_funnel,
    translation_variables=_flights_translation,
    ranking_variables=_flights_ranking,
    bought=_candidate_bought,
    item=_flights_of,
)


# The stays specialist


def _stays_funnel(state: PlannerState, limit: int) -> Funnel:
    return stays_funnel(state.request, state.stays, state.translation, limit)


def _stays_translation(state: PlannerState) -> dict:
    offers = state.stays
    currency = offers[0].total.currency
    return {
        "vocabulary": ", ".join(stays.VOCABULARY),
        "currency": currency,
        "item": stays.item_text(state.request, offers[0].rooms),
        "rate_plans": stays.rate_plans_text(offers),
        "schema": Stays(state.request, offers).schema().text(currency),
    }


def _stays_ranking(state: PlannerState) -> dict:
    offers = state.stays
    return {
        "currency": offers[0].total.currency,
        "item": stays.item_text(state.request, offers[0].rooms),
        "rate_plans": stays.rate_plans_text(offers),
    }


def _stay_bought(offer: HotelOffer) -> list[Bought]:
    return [Bought(offer_id=offer.offer_id, group=[])]


def _stay_of(state: PlannerState) -> Callable[[list[Bought]], tuple]:
    index = {offer.offer_id: offer for offer in state.stays}

    def stay_item(bought: list[Bought]) -> tuple:
        return stays.stay_item(index[bought[0].offer_id])

    return stay_item


STAYS = Specialist(
    translate="translate_stays",
    rank="rank_stays",
    words=STAYS_WORDS,
    funnel=_stays_funnel,
    translation_variables=_stays_translation,
    ranking_variables=_stays_ranking,
    bought=_stay_bought,
    item=_stay_of,
)
