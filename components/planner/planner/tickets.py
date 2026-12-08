"""Whole tickets from the offers of each journey, counted and listed without listing them all.

A ticket is one offer per journey, in travel order, each journey departing after the one
before it lands. A ticket of four journeys with eight offers each has 4,096 whole tickets on
its dates, and a window multiplies that by the days of every journey, so tickets are never
listed as a product: they are counted, or taken one at a time, cheapest (or fastest) first.
"""

import heapq
import itertools
import logging
from collections.abc import Callable, Iterator
from decimal import Decimal

from .suppliers import FlightOffer

Ticket = tuple[FlightOffer, ...]
Cost = Callable[[FlightOffer], Decimal | int]

INFINITE = Decimal("Infinity")
MOST_STEPS = 2_000_000  # a search taking more steps than this stops where it is

log = logging.getLogger("PlannerAgent")


def lines_up(earlier: FlightOffer, later: FlightOffer) -> bool:
    """A journey departs after the one before it lands."""
    return later.departs > earlier.arrives


def price(offer: FlightOffer) -> Decimal:
    return offer.price.amount


def minutes(offer: FlightOffer) -> int:
    return int((offer.arrives - offer.departs).total_seconds() // 60)


def total(ticket: Ticket) -> Decimal:
    return sum((offer.price.amount for offer in ticket), Decimal(0))


def ids(ticket: Ticket) -> tuple[str, ...]:
    return tuple(offer.offer_id for offer in ticket)


def count(layers: list[list[FlightOffer]]) -> int:
    """The number of whole tickets: one offer per journey, each departing after the one before lands."""
    if not layers or not all(layers):
        return 0
    counts = [1] * len(layers[-1])
    for layer, following in zip(reversed(layers[:-1]), reversed(layers[1:]), strict=True):
        counts = [
            sum(n for later, n in zip(following, counts, strict=True) if lines_up(offer, later))
            for offer in layer
        ]
    return sum(counts)


def cheapest_first(
    layers: list[list[FlightOffer]],
    cost: Cost = price,
    accept: Callable[[Ticket], bool] = lambda t: True,
    cut: Callable[[], None] = lambda: None,
) -> Iterator[Ticket]:
    """Whole tickets in order of their cost, one at a time.

    A best-first search over the journeys, its bound exact: the cheapest way to complete a
    ticket from each offer, computed backwards. Ties are taken deepest first, so tickets of
    equal cost (a BASIC and a FLEX fare share a flight's minutes) do not open a front of
    every prefix at once. A ticket refused by `accept` is passed over. Past MOST_STEPS the
    search stops where it is, logs it, and calls `cut`.
    """
    if not layers or not all(layers):
        return
    last = len(layers) - 1
    best = [[INFINITE] * len(layer) for layer in layers]
    best[last] = [Decimal(cost(offer)) for offer in layers[last]]
    for depth in range(last - 1, -1, -1):
        for at, offer in enumerate(layers[depth]):
            onward = [
                after for later, after in zip(layers[depth + 1], best[depth + 1], strict=True)
                if lines_up(offer, later)
            ]  # fmt: skip
            best[depth][at] = Decimal(cost(offer)) + min(onward, default=INFINITE)
    order = itertools.count()
    heap = [
        (bound, -1, next(order), (at,), Decimal(cost(layers[0][at])))
        for at, bound in enumerate(best[0])
        if bound < INFINITE
    ]
    heapq.heapify(heap)
    steps = 0
    while heap:
        steps += 1
        if steps > MOST_STEPS:
            log.warning("the search for tickets stopped after %d steps", MOST_STEPS)
            cut()
            return
        _, _, _, path, so_far = heapq.heappop(heap)
        if len(path) == len(layers):
            ticket = tuple(layers[depth][at] for depth, at in enumerate(path))
            if accept(ticket):
                yield ticket
            continue
        previous = layers[len(path) - 1][path[-1]]
        for at, offer in enumerate(layers[len(path)]):
            bound = best[len(path)][at]
            if bound < INFINITE and lines_up(previous, offer):
                heapq.heappush(
                    heap, (so_far + bound, -(len(path) + 1), next(order), (*path, at), so_far + Decimal(cost(offer)))  # fmt: skip
                )


def first(layers, cost: Cost = price, accept=lambda t: True, cut=lambda: None) -> Ticket | None:
    return next(cheapest_first(layers, cost, accept, cut), None)


def take(tickets: Iterator[Ticket], n: int) -> list[Ticket]:
    return list(itertools.islice(tickets, n))
