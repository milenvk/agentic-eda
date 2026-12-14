"""The Front Desk's two functions on what a budget covers, and nothing else.

The Front Desk's key of a coverage is the kind, with its kinds or its items sorted and each
taken once; for everything, the kind alone. A `covers` may list its kinds or items in any
order and with a repeat, so two coverages name one budget where their keys are equal, however
each is written. Every site of the Front Desk writing, matching, wording or showing a coverage
reads the key and nothing else of it.

The Booking agent keys a coverage in the same way, in its own code: the two components share
the contract and no function.
"""

from travel_agency.events.booking import Covers

Key = tuple[str, tuple]

KINDS = {"flights": "the flights", "stay": "the stays"}


def key(covers: Covers) -> Key:
    """The kind, with its kinds or its items sorted and each taken once."""
    if covers.kind == "everything":
        return ("everything", ())
    if covers.kind == "kinds":
        return ("kinds", tuple(sorted(set(covers.kinds))))
    return ("items", tuple(sorted(set(covers.items))))


def words(covers: Covers) -> str:
    """A coverage in words for the customer, written from its key alone: "the whole trip"; "the
    flights", "the stays" or "the flights and the stays"; "item 5" or "items 4 and 5". An item
    is named by its number, shown beside its pick, so two stays in one city are told apart,
    and an item with no pick shown is named all the same."""
    kind, parts = key(covers)
    if kind == "everything":
        return "the whole trip"
    if kind == "kinds":
        return " and ".join(KINDS[part] for part in parts)
    if len(parts) == 1:
        return f"item {parts[0]}"
    return "items " + ", ".join(str(n) for n in parts[:-1]) + f" and {parts[-1]}"
