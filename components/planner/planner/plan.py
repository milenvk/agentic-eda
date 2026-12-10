"""The plan, shared by both specialists: at most CAP alternatives, and no larger than an event."""

import json
import logging
from dataclasses import dataclass

from agentic_eda.contracts import data_of
from travel_agency.events.planning import Alternative, PlanProposed, PlanRequested

CAP = 64  # the most alternatives a plan holds
EVENT_BYTES = 524_288 - 4_096  # an event's data at most: 512 KB, less room for its envelope

log = logging.getLogger("PlannerAgent")


@dataclass
class Entry:
    alternative: Alternative
    must: bool  # the cheapest, the fastest, or the best value on the dates asked for


def plan(request: PlanRequested, entries: list[Entry], notes: list[str], unavailable: str | None = None, open_rows: tuple[int, str] | None = None) -> PlanProposed:  # fmt: skip
    """The plan: at most CAP alternatives, and no larger than an event.

    Past either limit, alternatives are dropped from the end of the list, and the cheapest,
    the fastest, and the best value on the dates asked for are kept wherever they stand; the
    note says so. `open_rows` is the number of rows open after the hard filter, and the words
    naming them, such as (400, "choices of flights").
    """
    said = list(notes)
    if len(entries) > CAP:
        rows, named = open_rows or (len(entries), "alternatives")
        said.append(f"The plan holds {CAP} alternatives, the most a plan holds, of {max(rows, len(entries)):,} {named} open.")  # fmt: skip

    def plan_of(kept: list[Entry], reason: str | None = None, size_cut: bool = False) -> PlanProposed:  # fmt: skip
        cut = [f"The plan holds {len(kept)} alternatives, the most fitting in the size of an event."] if size_cut else []  # fmt: skip
        return PlanProposed(
            trip_id=request.trip_id,
            item=request.item,
            request_id=request.request_id,
            alternatives=[entry.alternative for entry in kept],
            unavailable_reason=reason,
            note=" ".join(dict.fromkeys(said + cut)) or None,
        )

    if unavailable or not entries:
        return plan_of([], unavailable or "Nothing was found for this item.")
    n = min(CAP, len(entries))
    if fits(plan_of(kept(entries, n))):
        return plan_of(kept(entries, n))
    largest, smallest = n, 0  # the plan of `smallest` fits, the plan of `largest` does not
    while largest - smallest > 1:
        middle = (largest + smallest) // 2
        largest, smallest = (largest, middle) if fits(plan_of(kept(entries, middle), size_cut=True)) else (middle, smallest)  # fmt: skip
    log.warning(
        "item %s of trip %s: %d alternatives dropped from the end, so the plan fits in an event",
        request.item, request.trip_id, n - smallest,
    )  # fmt: skip
    if smallest == 0:
        return plan_of([], "A single alternative of this item is larger than the size an event may have.")  # fmt: skip
    return plan_of(kept(entries, smallest), size_cut=True)


def kept(entries: list[Entry], n: int) -> list[Entry]:
    """The first n entries of the list, the three on the dates asked for kept first."""
    musts = [entry for entry in entries if entry.must][:n]
    others = [entry for entry in entries if not entry.must][: n - len(musts)]
    chosen = {id(entry) for entry in musts + others}
    return [entry for entry in entries if id(entry) in chosen]


def fits(plan: PlanProposed) -> bool:
    return len(json.dumps(data_of(plan)).encode()) <= EVENT_BYTES
