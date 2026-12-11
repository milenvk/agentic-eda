"""The plan, shared by both specialists: the rows placed by code, one alternative a row, at
most CAP of them, and no larger than an event.

Code places its rows in order (`graph.py`), each with the fare shown first and the fares of
the row holding a basis, each marked with its bases. An alternative shows FARES_AT_MOST of
its row's fares at most: the first; every other fare holding a basis; then the others in the
plan's order (`in_order`): the fares beaten by no other on the likings broken, the total and
the flexibility together, the fewest likings broken first, then the lowest total; then the
others in that same order. The likings are judged over the fares shown: a fare is marked with
those broken by it and kept by another fare shown, and the alternative with those broken by
every fare shown.

Past the size of an event, the fares holding no basis after an alternative's first go first,
from the last alternative back and from its last fare back, and the note says how many; only
when none is left are alternatives dropped from the end of the list.
"""

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass

from agentic_eda.contracts import data_of
from travel_agency.events.planning import Alternative, PlanProposed, PlanRequested

from .concerns import unbeaten
from .state import Bought, RowFares

CAP = 64  # the most choices a plan places
FARES_AT_MOST = 4  # the most fares an alternative holds
EVENT_BYTES = 524_288 - 4_096  # an event's data at most: 512 KB, less room for its envelope

log = logging.getLogger("PlannerAgent")

# A fare's offers: what is offered, and the fare buying it, marked with no basis and no liking
Item = Callable[[list[Bought]], tuple]


@dataclass(frozen=True)
class Placed:
    """One choice as code places it: its row and the fare shown first (by their places in the
    shortlist's `fares`), its label and its rationale, and the bases it marks, each fare of the
    row holding one by its place with the names of its bases."""

    row: int
    fare: int
    label: str
    rationale: str
    marks: tuple[tuple[int, tuple[str, ...]], ...] = ()


@dataclass
class Entry:
    placed: Placed
    must: bool  # its row holds the cheapest, the fastest, or the best value


def plan(
    request: PlanRequested,
    entries: list[Entry],
    notes: list[str],
    unavailable: str | None = None,
    open_rows: tuple[int, str] | None = None,
    rows: list[RowFares] | None = None,
    item: Item | None = None,
) -> PlanProposed:
    """The plan: at most CAP alternatives, and no larger than an event, each a row placed by
    code (`entries`, one a row), from the shortlist's `rows` and the specialist's `item`.

    Past CAP, rows are dropped from the end of the list; a plan of CAP alternatives with more
    rows open says so in its note. Past the size of an event, the fares holding no basis go
    first (`joined`'s `spare`), and the note says how many; only then are alternatives
    dropped from the end of the list, every spare fare gone, and the note says how many are
    left. Either way the rows holding the cheapest, the fastest, and the best value are kept
    wherever they stand. `open_rows` is the number of rows open after the hard filter, and the
    words naming them, such as (400, "choices of flights"), given with every list of rows.
    """
    said = list(notes)
    if len(entries) >= CAP and open_rows and open_rows[0] > CAP:
        open_count, named = open_rows
        said.append(
            f"The plan holds {CAP} alternatives, the most a plan holds, of {open_count:,} {named} "
            "open."
        )

    def plan_of(
        kept: list[Entry], reason: str | None = None, size_cut: bool = False, spare: int = 0
    ) -> PlanProposed:
        alternatives = joined(kept, rows, item, spare) if kept else []
        cut = []
        if size_cut:
            n = len(alternatives)
            cut.append(
                f"The plan holds {n} alternatives, the most fitting in the size of an event."
            )
        elif spare:
            was = "fare holding no basis was" if spare == 1 else "fares holding no basis were"
            cut.append(f"{spare} {was} left out, so that the plan fits in the size of an event.")
        return PlanProposed(
            trip_id=request.trip_id,
            item=request.item,
            request_id=request.request_id,
            alternatives=alternatives,
            unavailable_reason=reason,
            note=" ".join(dict.fromkeys(said + cut)) or None,
        )

    if unavailable or not entries:
        return plan_of([], unavailable or "Nothing was found for this item.")
    n = min(CAP, len(entries))
    whole = kept(entries, n)
    if fits(plan_of(whole)):
        return plan_of(whole)
    # The fares holding no basis first: a binary search on how many go, the fewest fitting.
    spare = sum(not fare.bases for a in joined(whole, rows, item) for fare in a.fares[1:])
    if fits(plan_of(whole, spare=spare)):
        enough, too_few = spare, 0
        while enough - too_few > 1:
            middle = (enough + too_few) // 2
            if fits(plan_of(whole, spare=middle)):
                enough = middle
            else:
                too_few = middle
        log.warning(
            "item %s of trip %s: %d fares dropped, so the plan fits in an event",
            request.item,
            request.trip_id,
            enough,
        )
        return plan_of(whole, spare=enough)
    # Then the choices: a binary search, the plan of `fitting` choices fits, of `too_many` not.
    fitting, too_many = 0, n
    while too_many - fitting > 1:
        middle = (fitting + too_many) // 2
        if fits(plan_of(kept(entries, middle), size_cut=True, spare=CAP * FARES_AT_MOST)):
            fitting = middle
        else:
            too_many = middle
    log.warning(
        "item %s of trip %s: %d choices dropped from the end, so the plan fits in an event",
        request.item,
        request.trip_id,
        n - fitting,
    )
    if fitting == 0:
        return plan_of(
            [], "A single alternative of this item is larger than the size an event may have."
        )
    return plan_of(kept(entries, fitting), size_cut=True, spare=CAP * FARES_AT_MOST)


def kept(entries: list[Entry], n: int) -> list[Entry]:
    """The first n entries of the list, those holding a basis kept first."""
    musts = [entry for entry in entries if entry.must][:n]
    others = [entry for entry in entries if not entry.must][: n - len(musts)]
    chosen = {id(entry) for entry in musts + others}
    return [entry for entry in entries if id(entry) in chosen]


def joined(
    entries: list[Entry], rows: list[RowFares], item: Item, spare: int = 0
) -> list[Alternative]:
    """The entries joined one alternative a row, each at the place of the row's first entry:
    its first fare is that entry's, the row's other fares holding a basis follow, each marked
    with its bases, then the row's other fares in their order (`in_order`), FARES_AT_MOST
    fares at most, less the first `spare` fares holding no basis after a first fare, from the
    last alternative back and from its last fare back. The label and the rationale are the
    first entry's. Each fare is marked with the likings broken by it and kept by another fare
    shown, and the alternative with the likings broken by every fare shown."""
    by_row: dict[int, list[Placed]] = {}
    for entry in entries:
        by_row.setdefault(entry.placed.row, []).append(entry.placed)
    shown, bases = [], []
    for number, placed in by_row.items():
        marks: dict[int, list[str]] = {}
        for choice in placed:
            for fare, names in choice.marks:
                held = marks.setdefault(fare, [])
                held += [name for name in names if name not in held]
        first = placed[0].fare
        others = [n for n in range(len(rows[number].fares)) if n != first and n not in marks]
        order = [first, *(n for n in marks if n != first), *others]
        shown.append(order[:FARES_AT_MOST])
        bases.append(marks)
    dropped = set(_spares(shown, bases)[:spare])
    found = []
    for (number, placed), fares, marks in zip(by_row.items(), shown, bases, strict=True):
        row = rows[number]
        fares = [n for n in fares if (len(found), n) not in dropped]
        stated = [item(row.fares[n].bought) for n in fares]
        broken = [row.fares[n].broken for n in fares]
        every = [liking for liking in broken[0] if all(liking in b for b in broken[1:])]
        first = placed[0]
        found.append(
            Alternative(
                label=first.label,
                rationale=first.rationale,
                offered=stated[0][0],
                breaks=every,
                fares=[
                    fare.model_copy(
                        update={
                            "bases": marks.get(n, []),
                            "breaks": [liking for liking in its if liking not in every],
                        }
                    )
                    for n, (_, fare), its in zip(fares, stated, broken, strict=True)
                ],
            )
        )
    return found


def in_order(measures: list[tuple[int, int, int]]) -> list[int]:
    """The fares of a row in the plan's order, by their places in `measures`, which lists each
    fare's likings broken, total and flexibility, lower being better, in code's order: first
    the fares beaten by no other on the three together, then the others; in each part the
    fewest likings broken first, then the lowest total, then code's order."""
    front = set(unbeaten(measures))
    return sorted(range(len(measures)), key=lambda n: (n not in front, *measures[n][:2], n))


def _spares(shown: list[list[int]], bases: list[dict[int, list[str]]]) -> list[tuple[int, int]]:
    """The fares holding no basis after an alternative's first, by the alternative's place and
    the fare's number in its row, listed as they are dropped past the size of an event: from
    the last alternative back, and in each from its last fare back."""
    return [
        (a, shown[a][f])
        for a in reversed(range(len(shown)))
        for f in reversed(range(1, len(shown[a])))
        if not bases[a].get(shown[a][f])
    ]


def size(plan: PlanProposed) -> int:
    """The plan's size on the wire, in bytes."""
    return len(json.dumps(data_of(plan)).encode())


def fits(plan: PlanProposed) -> bool:
    return size(plan) <= EVENT_BYTES
