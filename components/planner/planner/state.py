"""The graph's state, and the values passed in it from one node to the next."""

from pydantic import BaseModel

from travel_agency.events.planning import PlanProposed, PlanRequested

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


class Shortlist(BaseModel):
    """The values passed by code from its steps to the rank node."""

    rows: list[ShownRow]  # as listed to the ranking
    request: dict[str, str | int]  # the ranking request's values
    # the rows shown, in code's order, each with its code; then the rows added for variety,
    # with none
    after: list[tuple[str | None, list[Bought]]]
    bases: dict[str, list[Bought]]  # the bases on the dates asked for

    @property
    def open(self) -> int:
        """The rows open after the hard filter, as the ranking request says."""
        return self.request["open"]


class PlannerState(BaseModel):
    request: PlanRequested
    context: str = ""
    notes: list[str] = []  # sentences for the plan's note
    unavailable: str | None = None  # why the plan holds no alternative
    plan: PlanProposed | None = None
    requests: int = 0  # the requests made to the supplier
    translation: Translation | None = None  # None where the model gave no usable answer
    shortlist: Shortlist | None = None
    # the flights specialist: every offer found, by group of journeys
    offers: list[GroupOffers] = []
    stays: list[HotelOffer] = []  # the stays specialist: every offer found over the range
