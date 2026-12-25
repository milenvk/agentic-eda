"""The flights specialist's candidates: every way of flying the item's journeys, built from the
offers, checked for price, bounded in number, and grouped into rows.

A ticket is the unit of sale of flights: one airline's seats on one journey or more, in one
fare, at one price (a one-way ticket, a return ticket, a multi-city ticket). A candidate is one
way of flying the whole item: one ticket or several, covering every journey once. A split is
a way of dividing the journeys into tickets, as groups of journeys: a group of one journey is
bought as a one-way ticket, and a group of several as one ticket covering them (the airline's
offer for exactly those journeys, in travel order, which need not follow each other: the
first and the fourth journey of four). The Planner tries every split of up to the planning
contract's MOST_JOURNEYS journeys, 2 for two journeys, 5 for three, 15 for four, 52 for five; past
that, the splits grow past any use, and only the two plain ways are tried: one ticket for
every journey, and a one-way ticket for each.

An offer is cut into legs, one for each journey covered. A candidate is one leg for each
journey, each journey departing SHORTEST_STOPOVER minutes or more after the one before it
lands, on one ticket or on two, bought as one offer for each group of its split. Every
candidate is built first; the price check comes after the hard filter on the candidates, so
that a way of buying wanted as a must is never lost to a cheaper one. Of two candidates of
the same flights in the same fares, the cheaper is kept, and at an equal price the one of
fewer tickets; where a wish of the parties names the number of tickets, each number of
tickets keeps its cheapest, and is a row of its own. The prices are compared: no way of
buying is assumed to be the cheaper.
"""

import bisect
import math
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import NamedTuple

from travel_agency.events.planning import MOST_JOURNEYS

from .facts import Row
from .suppliers import FlightOffer, Itinerary

Group = tuple[int, ...]  # the indexes of the journeys bought as one ticket, in travel order
Split = tuple[Group, ...]  # the groups of one way of buying, in order of their first journey
Offers = dict[Group, list[tuple["Leg", ...]]]  # per group, each offer as its legs
# One group's offers, as its legs, in the order of the best first
BestFirst = Callable[[Group, list[tuple["Leg", ...]]], list[tuple["Leg", ...]]]
# the most candidates built for one item; above it, offers are reduced first
MOST_CANDIDATES = 250_000
SHARE_STEPS = 20  # the halvings of the search for the share of offers kept under the bound
# the fewest minutes from a journey's landing to the next journey's departure
SHORTEST_STOPOVER = 180
STOPOVER = timedelta(minutes=SHORTEST_STOPOVER)


class Times(NamedTuple):
    """The takeoff and the landing of one journey."""

    departs: datetime
    arrives: datetime


# Per group, the times of its offers on every journey, each with how many offers have them
Timed = dict[Group, list[tuple[tuple[Times, ...], int]]]


@dataclass(frozen=True, eq=False, slots=True)
class Leg:
    """One journey's flights in one fare, as offered, with its facts in code's terms."""

    journey: int  # its index in the item, 0 for the first
    offer: FlightOffer
    itinerary: Itinerary
    # each flight's number and takeoff: the same flights, whoever sells them
    flights: tuple[str, ...]
    fare: str
    airline: str
    day: date
    departs: datetime
    arrives: datetime
    departure_minute: int  # the time of day of the takeoff, in minutes after midnight
    arrival_minute: int  # the time of day of the landing, in minutes after midnight
    days_later: int  # the days between the takeoff's day and the landing's
    stops: int
    minutes: int  # from the first takeoff to the last landing
    layover: int | None  # the shortest change in minutes; None for a nonstop flight
    origin: str  # the airport of the takeoff
    destination: str  # the airport of the landing


def splits(journeys: int) -> list[Split]:
    """Every way of dividing the journeys into tickets: every partition of the journeys into
    groups, each group in travel order and the groups in order of their first journey. One
    ticket of every journey comes first, and every journey on a one-way ticket last. Past
    the planning contract's MOST_JOURNEYS journeys, those two ways alone."""
    if journeys > MOST_JOURNEYS:
        return [(tuple(range(journeys)),), tuple((k,) for k in range(journeys))]
    found: list[list[list[int]]] = [[]]
    for k in range(journeys):
        grown = []
        for partition in found:
            for n in range(len(partition)):
                grown.append([*partition[:n], [*partition[n], k], *partition[n + 1 :]])
            grown.append([*partition, [k]])
        found = grown
    every = [tuple(tuple(group) for group in partition) for partition in found]
    return sorted(every, key=lambda split: (len(split), split))


def groups(splits: list[Split]) -> list[Group]:
    """Every group of the splits, each once."""
    return list(dict.fromkeys(group for split in splits for group in split))


def legs_of(offer: FlightOffer, group: Group = (0,)) -> tuple[Leg, ...]:
    """The offer's legs, one for each journey of its group."""
    found = []
    for journey, itinerary in zip(group, offer.itineraries, strict=True):
        departs, arrives = itinerary.departs, itinerary.arrives
        layovers = itinerary.layovers
        found.append(
            Leg(
                journey=journey,
                offer=offer,
                itinerary=itinerary,
                flights=tuple(
                    f"{s.carrier}{s.number} {s.departs:%Y-%m-%dT%H:%M}" for s in itinerary.segments
                ),
                fare=offer.fare,
                airline=offer.airline,
                day=departs.date(),
                departs=departs,
                arrives=arrives,
                departure_minute=departs.hour * 60 + departs.minute,
                arrival_minute=arrives.hour * 60 + arrives.minute,
                days_later=(arrives.date() - departs.date()).days,
                stops=itinerary.stops,
                minutes=itinerary.minutes,
                layover=min(layovers) if layovers else None,
                origin=itinerary.segments[0].origin,
                destination=itinerary.segments[-1].destination,
            )
        )
    return tuple(found)


@dataclass(frozen=True, eq=False, slots=True)
class Candidate:
    """One way of flying the item: a leg for each journey, bought as one or more tickets."""

    legs: tuple[Leg, ...]  # one for each journey, in travel order
    offers: tuple[FlightOffer, ...]  # one for each ticket, a ticket for each group of its split
    split: Split
    total: int  # in cents, every ticket together

    @property
    def tickets(self) -> int:
        """How many tickets buy it."""
        return len(self.offers)

    @property
    def minutes(self) -> int:
        """The travel minutes of every journey together."""
        return sum(leg.minutes for leg in self.legs)

    @property
    def nights(self) -> int:
        """The nights between the first journey's day and the last journey's."""
        return (self.legs[-1].day - self.legs[0].day).days

    @property
    def flights(self) -> tuple[tuple[str, ...], ...]:
        return tuple(leg.flights for leg in self.legs)

    @property
    def fares(self) -> tuple[str, ...]:
        return tuple(leg.fare for leg in self.legs)

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(offer.offer_id for offer in self.offers)


@dataclass
class Built:
    candidates: list[Candidate]
    price_check: Counter  # per outcome, such as "cheaper: 1 ticket" or "equal: 2 tickets"


@dataclass
class Bounded:
    offers: Offers  # the offers kept
    before: int | None  # the candidates made by every offer, where above the bound; else None
    # the tickets of several journeys reduced too, after the one-way tickets
    groups_reduced: bool = False


def valid(offers: list[FlightOffer]) -> list[FlightOffer]:
    """The offers still valid now."""
    now = datetime.now(UTC)
    return [offer for offer in offers if offer.valid_until > now]


def lines_up(legs) -> bool:
    """Each journey departs SHORTEST_STOPOVER minutes or more after the one before it lands."""
    return all(
        later.departs >= earlier.arrives + STOPOVER for earlier, later in zip(legs, legs[1:])
    )


def cents(offer: FlightOffer) -> int:
    return int(offer.price.amount * 100)


def build(splits: list[Split], offers: Offers) -> list[Candidate]:
    """Every candidate of every split, one offer for each group, each way of buying the same
    flights kept: the price check comes later, by `cheaper`."""
    built = []
    for split in splits:
        for bought in _combinations(split, offers):
            tickets = tuple(legs[0].offer for legs in bought)
            every_leg = sorted(
                (leg for legs in bought for leg in legs), key=lambda leg: leg.journey
            )
            total = sum(cents(offer) for offer in tickets)
            built.append(Candidate(tuple(every_leg), tickets, split, total))
    return built


def cheaper(candidates: list[Candidate], by_tickets: bool = False) -> Built:
    """The price check: of two candidates of the same flights in the same fares, the cheaper
    kept, and at an equal price the one of fewer tickets. `by_tickets`, where a wish names the
    number of tickets: of the same flights in the same fares on the same number of tickets."""
    kept: dict[tuple, Candidate] = {}
    checked: Counter = Counter()
    for candidate in candidates:
        same = (candidate.flights, candidate.fares, candidate.tickets if by_tickets else None)
        other = kept.get(same)
        if other is None:
            kept[same] = candidate
            continue
        winner = min(other, candidate, key=lambda c: (c.total, c.tickets))
        outcome = "equal" if other.total == candidate.total else "cheaper"
        checked[f"{outcome}: {winner.tickets} ticket{'s' if winner.tickets > 1 else ''}"] += 1
        kept[same] = winner
    return Built(list(kept.values()), checked)


def timed(offers: Offers) -> Timed:
    """The offers as the count reads them: each group's offers lining up within themselves, by
    their first takeoff, those of the same times on every journey together with their number."""
    return {
        group: list(
            Counter(
                tuple(Times(leg.departs, leg.arrives) for leg in legs)
                for legs in _layer(offers, group)
            ).items()
        )
        for group in offers
    }


def count(split: Split, offers: Timed, most: int | None = None) -> int:
    """The candidates of one split lining up, counted without building them. With `most`, the
    count stops once above it, and the number returned is above `most` and no longer exact.

    The journeys are taken in travel order, each departing SHORTEST_STOPOVER minutes or more
    after the landing before it. The ways to fly the journeys left depend only on the
    journeys left of the tickets already bought and on the first departure open to the next
    ticket, so they are counted once for each pair of the two. A way begun has at least one
    candidate for each way to finish it, so a count of the ways to finish above `most` puts the
    whole count above it.
    """
    layers = [offers.get(group, []) for group in split]
    if not all(layers):
        return 0
    departures = [[times[0].departs for times, _ in layer] for layer in layers]
    owner = {k: g for g, group in enumerate(split) for k in group}
    counted: dict[tuple, int] = {}

    def ways(k: int, ready: datetime, bought: tuple[tuple[Times, ...], ...]) -> int:
        """The ways to fly journey `k` and those after it, departing from `ready` on; `bought`,
        for each group, the times of the journeys left on its ticket."""
        if k == len(owner):
            return 1
        g = owner[k]
        if bought[g]:
            (departs, arrives), *left = bought[g]
            if departs < ready:
                return 0
            return ways(k + 1, arrives + STOPOVER, (*bought[:g], tuple(left), *bought[g + 1 :]))
        start = bisect.bisect_left(departures[g], ready)
        if (k, start, bought) not in counted:
            found = 0
            for n in range(start, len(layers[g])):
                (first, *left), alike = layers[g][n]
                after = (*bought[:g], tuple(left), *bought[g + 1 :])
                found += alike * ways(k + 1, first.arrives + STOPOVER, after)
                if most is not None and found > most:
                    return found
            counted[k, start, bought] = found
        return counted[k, start, bought]

    return ways(0, departures[owner[0]][0], ((),) * len(split))


def bound(splits: list[Split], offers: Offers, best_first: BestFirst) -> Bounded:
    """The offers, reduced where the candidates of every split together would number more than
    MOST_CANDIDATES: first the one-way tickets of each journey, to the best by `best_first`,
    as many kept as fit; and where one each still makes too many, then the tickets of each
    group of several journeys, the same way. Only the groups of a split of several groups are
    reduced: a split of one group makes one candidate for each offer."""

    def fits(some: Timed) -> bool:
        """Whether every split together makes no more than the most, counted no further."""
        made = 0
        for split in splits:
            made += count(split, some, MOST_CANDIDATES - made)
            if made > MOST_CANDIDATES:
                return False
        return True

    every = timed(offers)
    before = sum(count(split, every) for split in splits)
    if before <= MOST_CANDIDATES:
        return Bounded(offers, None)
    reducible = groups([split for split in splits if len(split) > 1])
    ordered = {group: best_first(group, offers.get(group, [])) for group in reducible}
    one_way = [group for group in reducible if len(group) == 1]
    several = [group for group in reducible if len(group) > 1]

    def best(among: list[Group], share: float) -> Offers:
        return {g: ordered[g][: max(1, math.ceil(share * len(ordered[g])))] for g in among}

    def as_many_as_fit(among: list[Group], others: Timed) -> Offers:
        low, high = 0.0, 1.0  # the share kept: `low` fits, `high` does not
        for _ in range(SHARE_STEPS):
            middle = (low + high) / 2
            if fits({**others, **timed(best(among, middle))}):
                low = middle
            else:
                high = middle
        return best(among, low)

    fewest = best(one_way, 0.0)
    with_fewest = {**every, **timed(fewest)}
    if fits(with_fewest):
        return Bounded({**offers, **as_many_as_fit(one_way, every)}, before)
    kept = {**offers, **fewest, **as_many_as_fit(several, with_fewest)}
    return Bounded(kept, before, groups_reduced=True)


def _combinations(split: Split, offers: Offers):
    """Every choice of one offer for each group lining up, as the offers' legs in the split's
    order."""
    ordered = sorted(split)
    layers = [_layer(offers, group) for group in ordered]
    if not all(layers):
        return
    departures = [[legs[0].departs for legs in layer] for layer in layers]
    at: dict[int, Leg] = {}

    def fits(legs: tuple[Leg, ...]) -> bool:
        for leg in legs:
            before, after = at.get(leg.journey - 1), at.get(leg.journey + 1)
            if before is not None and leg.departs < before.arrives + STOPOVER:
                return False
            if after is not None and after.departs < leg.arrives + STOPOVER:
                return False
        return True

    def extend(depth: int, chosen: tuple):
        if depth == len(layers):
            yield tuple(chosen[ordered.index(group)] for group in split)
            return
        first = ordered[depth][0]
        start = 0
        if first - 1 in at:
            start = bisect.bisect_left(departures[depth], at[first - 1].arrives + STOPOVER)
        for legs in layers[depth][start:]:
            if not fits(legs):
                continue
            for leg in legs:
                at[leg.journey] = leg
            yield from extend(depth + 1, (*chosen, legs))
            for leg in legs:
                del at[leg.journey]

    yield from extend(0, ())


def _layer(offers: Offers, group: Group) -> list[tuple[Leg, ...]]:
    """A group's offers lining up within themselves, by their first takeoff."""
    return sorted(
        (legs for legs in offers.get(group, []) if lines_up(legs)), key=lambda legs: legs[0].departs
    )


def label(fares: tuple[str, ...]) -> str:
    """A variant's name: one fare for every journey, or each journey's fare."""
    if len(set(fares)) == 1:
        return fares[0]
    if len(fares) == 2:
        return f"{fares[0]} out, {fares[1]} back"
    return ", ".join(f"journey {n} {fare}" for n, fare in enumerate(fares, start=1))


def rows_of(candidates: list[Candidate], by_tickets: bool = False) -> list[Row]:
    """The candidates grouped by their flights, each fare open a variant, cheapest first; the
    rows listed by day. `by_tickets`, where a wish names the number of tickets: the same
    flights on another number of tickets are another row."""
    by: dict[tuple, list[Candidate]] = {}
    for candidate in candidates:
        by.setdefault((candidate.flights, candidate.tickets if by_tickets else None), []).append(
            candidate
        )
    found = []
    for key, same in by.items():
        same.sort(key=lambda c: (c.total, c.fares))
        legs = same[0].legs
        listing = tuple((leg.day, leg.departs, leg.flights) for leg in legs) + (key[1] or 0,)
        found.append(Row(key, {label(c.fares): c for c in same}, listing))
    found.sort(key=lambda row: row.listing)
    return found
