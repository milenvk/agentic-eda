"""The graph's state, and the values passed in it from one node to the next."""

from pydantic import BaseModel

from travel_agency.events.planning import PlanProposed, PlanRequested

from .search_plan import LeftOut
from .suppliers import FlightOffer, HotelOffer
from .wishes import Translation


class GroupOffers(BaseModel):
    """The offers found for one group of journeys, each covering every journey of the group."""

    group: list[int]  # the journeys' indexes, 0 for the first
    offers: list[FlightOffer]


class Bought(BaseModel):
    """One offer of an alternative (a ticket, or a stay), and the journeys covered by it (none
    for a stay)."""

    offer_id: str
    group: list[int]


class ShownRow(BaseModel):
    """A row as shown to the ranking: its code, and each variant open with the offers buying it."""

    code: str
    fares: dict[str, list[Bought]]


class RowFare(BaseModel):
    """A fare of a row: the offers buying it, and every liking broken by it, each by its
    reading, in the order of the likings."""

    bought: list[Bought]
    broken: list[str]


class RowFares(BaseModel):
    """A row placeable in the plan: every fare open, in the plan's order (`plan.in_order`)."""

    fares: list[RowFare]


class Shortlist(BaseModel):
    """The values passed by code from its steps to the rank node."""

    rows: list[ShownRow]  # as listed to the ranking
    request: dict[str, str | int | bool]  # the ranking request's values
    # the rows shown, in code's order, each with its code; then the rows added for variety,
    # with none
    after: list[tuple[str | None, list[Bought]]]
    # the bases on the dates asked for, in the order cheapest, fastest, best value; one fare
    # may hold several
    bases: dict[str, list[Bought]]
    # every row placeable in the plan: the rows shown, the rows added for variety, and the rows of
    # the bases
    fares: list[RowFares]

    @property
    def open(self) -> int:
        """The rows open after the hard filter, as the ranking request says."""
        return self.request["open"]


class PlannerState(BaseModel, extra="forbid"):
    """The graph's state, built strictly: a value handed under a name of no field is refused
    by that name, never dropped."""

    request: PlanRequested
    notes: list[str] = []  # sentences for the plan's note
    unavailable: str | None = None  # why the plan holds no alternative
    plan: PlanProposed | None = None
    requests: int = 0  # the requests made to the supplier
    translation: Translation | None = None  # None where the model gave no usable answer
    shortlist: Shortlist | None = None
    # the flights specialist: every offer found, by group of journeys
    offers: list[GroupOffers] = []
    # the flights specialist: how far a search cut short went; None where it was whole
    left_out: LeftOut | None = None
    stays: list[HotelOffer] = []  # the stays specialist: every offer found over the range

    @property
    def search_told(self) -> dict[str, str | bool]:
        """What both prompts are told of the search: whether it was whole or made in part, each
        the mark of the lines true only then, and where it was cut short, the most days moved
        with every ticket of several journeys searched for."""
        left_out = self.left_out
        return {
            "whole_search": left_out is None,
            "part_search": left_out is not None,
            "cut_short": "" if left_out is None else str(left_out.days_moved_covered),
        }
