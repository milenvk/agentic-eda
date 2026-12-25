"""The words of a plan written by code: the sentences of its note, and the labels and the
rationales of its alternatives, in each specialist's words.

The note names code's steps with an effect on the item: a must set aside, the terms of the
translation dropped as invalid, a search cut short by its budget, the cut, the bound on
candidates, an item covered in two ways only, the rooms raised, the places filled for variety,
and a model's answer not usable. The plan adds its own sentences on its places, and on the fares
or the alternatives past its size (`plan.py`).
"""

from collections import Counter
from dataclasses import dataclass

from travel_agency.events.planning import MOST_JOURNEYS

from . import candidates, plan
from .funnel import Funnel
from .narrowing import Narrowed
from .ranking import gives_up
from .search_plan import LeftOut

NOT_TRANSLATED = (
    "The parties' wishes were not weighed for the filters: "
    "the model gave no usable answer, so code wrote no filter and no ordering of theirs."
)
NOT_RANKED = (
    "The parties' wishes were not weighed in the ranking: "
    "the model gave no usable answer, so the choices of flights are in code's order, "
    "the parties' own ordering first, then price against convenience."
)
STAYS_NOT_RANKED = (
    "The parties' wishes were not weighed in the ranking: "
    "the model gave no usable answer, so the stays are in code's order, "
    "the parties' own ordering first, then price against convenience."
)
RANKED_LABEL = "Put first for the wishes"
IN_CODES_ORDER = (
    "Another choice of flights, in code's order: "
    "the parties' own ordering first, then price against convenience."
)
STAYS_IN_CODES_ORDER = (
    "Another stay, in code's order: the parties' own ordering first, "
    "then price against convenience."
)
ADDED = "Added so that the plan covers more departure times, airlines, airports and days."
STAYS_ADDED = "Added so that the plan covers more hotels and dates."
# The note's sentence on the plan's variety, with {places} and {fit} left open
FILLED = (
    "Then, up to the plan's {places} alternatives: "
    "one choice for each departure time of day (in three-hour bands, each journey), airline, "
    "airport and pair of days not yet among those above, these taking turns in that order{fit}, "
    "then the next choices that are not near-copies of one above (the same airlines and days, "
    "every departure within an hour, the price within 2 percent); "
    "each the most balanced of those left on price, convenience and the soft wishes together, "
    "every measure scaled and summed, with no weights."
)
STAYS_FILLED = (
    "Then, up to the plan's {places} alternatives: "
    "one stay for each hotel and pair of dates not yet among those above, "
    "the two taking turns{fit}, then the next stays; "
    "each the most balanced of those left on price, stars, dates, nights, "
    "terms and the soft wishes together, every measure scaled and summed, with no weights."
)
RATIONALE = {
    "cheapest": "The lowest total of every alternative on the dates asked for.",
    "fastest": "The least time travelling of every choice of flights on the dates asked for.",
    "best value": (
        "The best price against convenience (travel time, stops and a bad hour, each unless "
        "dismissed by the parties) of every choice of flights on the dates asked for."
    ),
}
STAYS_RATIONALE = {
    "cheapest": "The lowest total of every stay on the dates asked for.",
    "best value": "The best price against the hotel's stars of every stay on the dates asked for.",
}
LABEL = {"cheapest": "Cheapest", "fastest": "Fastest", "best value": "Best value"}
BEST_FIRST = "the best on each of these first, then the most balanced"  # the cut, above the limit


@dataclass(frozen=True)
class Words:
    """The words of one specialist's plan."""

    one: str  # one alternative, such as "stay"
    many: str  # the candidates, as the log names them
    rows: str  # the rows, as the note names them
    another: str  # the label of an alternative neither ranked nor a basis
    in_codes_order: str  # the rationale of an alternative shown, neither ranked nor a basis
    added: str  # the rationale of an alternative added for variety, not a basis
    filled: str  # the note's sentence on the places filled for variety
    not_ranked: str
    rationale: dict[str, str]  # each basis's rationale


FLIGHTS_WORDS = Words(
    one="choice of flights",
    many="candidates",
    rows="choices of flights",
    another="Another choice of flights",
    in_codes_order=IN_CODES_ORDER,
    added=ADDED,
    filled=FILLED,
    not_ranked=NOT_RANKED,
    rationale=RATIONALE,
)

STAYS_WORDS = Words(
    one="stay",
    many="stays",
    rows="choices of a hotel and dates",
    another="Another stay",
    in_codes_order=STAYS_IN_CODES_ORDER,
    added=STAYS_ADDED,
    filled=STAYS_FILLED,
    not_ranked=STAYS_NOT_RANKED,
    rationale=STAYS_RATIONALE,
)


def two_ways_only(journeys: int) -> str:
    """The note's sentence on an item of more than the planning contract's MOST_JOURNEYS
    journeys."""
    return (
        f"The item's {journeys} journeys are covered in two ways only, "
        "one ticket for every journey or a one-way ticket for each, "
        f"since the ways of dividing more than {MOST_JOURNEYS} journeys into "
        "tickets grow past any use."
    )


def search_cut_short(left_out: LeftOut) -> str:
    """The note's sentences on a search cut short by its budget: the tickets searched for in full,
    where that search is not complete, and what may help."""
    days = left_out.days_moved_covered
    if days == 0:
        reach = "on the days asked for"
    elif days == 1:
        reach = "on the days asked for, and with one journey of the ticket moved by one day"
    else:
        reach = (
            "wherever the days moved from those asked for, added up over all the journeys of the "
            f"ticket, come to {days} or fewer"
        )
    return (
        "The search for tickets was cut short: on all their possible days, these journeys need "
        "more searches than the limit for one item. "
        "One-way tickets were searched for on every possible day. "
        f"Tickets for several journeys were searched for in full {reach}. "
        "Beyond that, their search is not complete, "
        "so a better or cheaper choice may have been missed. "
        "A narrower range of days, around those most wanted, can be searched more fully."
    )


def rooms_raised(rooms: int, asked: int) -> str:
    """The note's sentence on a stay planned with more rooms than asked for."""
    return (
        f"The stay is planned with {rooms} rooms: "
        f"the hotels refused {asked} as too few for the parties."
    )


def set_aside(one: str, must: str, of_every: bool) -> str:
    """The note's sentences on a must set aside: met by no choice left by the musts applied before
    it, if any. Where not every choice was compared, another may meet it."""
    said = (
        f"This firm requirement was set aside: {must}. "
        f"Firm requirements are applied one after another, and no {one} still open at its turn "
        "met it."
    )
    if of_every:
        return said
    return f"{said} Not every {one} was compared, so another may meet it."


def code_notes(funnel: Funnel, words: Words) -> list[str]:
    """The note's sentences on code's steps between the two model steps."""
    wishes, narrowed = funnel.wishes, funnel.narrowed
    said = [
        set_aside(words.one, p.words(), funnel.saw_every(p.field.level)) for p in funnel.set_aside
    ]
    if wishes.invalid:
        n = wishes.invalid
        said.append(
            f"{n} of the filters, orderings, and terms said not to matter, "
            "as written from the wishes, did not fit the offers' fields or the terms open to "
            f"dismissal and {'was' if n == 1 else 'were'} dropped."
        )
    if narrowed.measures is not None:
        said.append(_cut_noted(narrowed, words.rows))
    if funnel.before is not None:
        made = (
            f"The offers found make {funnel.before:,} candidates, "
            f"more than the {candidates.MOST_CANDIDATES:,} built for one item, so code kept"
        )
        if funnel.groups_reduced:
            said.append(
                f"{made} the best one-way ticket of each journey by code's order, "
                "then the best tickets of each group of journeys, as many as fit."
            )
        else:
            said.append(
                f"{made} the best one-way tickets of each journey by code's order, as many as fit."
            )
    return said


def cut_told(narrowed: Narrowed, rows: str) -> str:
    """The ranking request's `cut` value: none where every open row is listed; where the cut
    was made, still none kept by code's order, and the rows kept by the cut instead."""
    if narrowed.measures is None:
        return "none"
    kept = len(narrowed.rows)
    if kept < narrowed.unbeaten_rows:
        return (
            f"none; instead, code kept {kept} of the {narrowed.unbeaten_rows:,} {rows} "
            f"{_unbeaten_words(narrowed)}: {BEST_FIRST}"
        )
    return f"none; instead, code kept the {kept} {rows} {_unbeaten_words(narrowed)}"


def _cut_noted(narrowed: Narrowed, rows: str) -> str:
    """The note's sentence on the cut, where it was made: "for the model to rank" only where
    the rows kept are more than one, since a single row is not ranked."""
    kept = len(narrowed.rows)
    to_rank = " for the model to rank" if kept > 1 else ""
    if kept < narrowed.unbeaten_rows:
        return (
            f"Of {narrowed.open:,} {rows} open, "
            f"{narrowed.unbeaten_rows:,} were {_unbeaten_words(narrowed)}; "
            f"code kept {kept} of them{to_rank}: {BEST_FIRST}."
        )
    return (
        f"Of {narrowed.open:,} {rows} open, code kept the {kept} {_unbeaten_words(narrowed)}"
        f"{',' if to_rank else ''}{to_rank}."
    )


def _unbeaten_words(narrowed: Narrowed) -> str:
    """The words for the choices kept by the cut, with its concerns, each named once."""
    names = list(dict.fromkeys(narrowed.measures.concerns))
    return f"beaten by no other choice on {', '.join(names[:-1])} and {names[-1]} together"


def fill_noted(sentence: str, covered: bool) -> str:
    """The note's sentence on the places filled for variety, in the specialist's words: with
    "as many as fit" where a value of an axis found no place in the plan."""
    return sentence.format(places=plan.CAP, fit="" if covered else ", as many as fit")


def bases_label(bases: list[str]) -> str:
    """The label of an alternative with bases on its first fare, naming each, such as "Fastest
    and best value"."""
    words = [LABEL[bases[0]], *(LABEL[basis].lower() for basis in bases[1:])]
    if len(words) == 1:
        return words[0]
    return f"{', '.join(words[:-1])} and {words[-1]}"


def unusable(dropped: Counter) -> str:
    """The note's sentence on a ranking naming no row usable: how many of its entries were
    dropped, by the counts kept when it was read. With no entry kept, every entry dropped
    named a code not shown: a row named again and an entry past the most both follow an entry
    kept (`ranking.read_ranking`)."""
    n = dropped["unknown_code"]
    if not n:
        return "The model's ranking named no row."
    return (
        "The model's ranking named no row usable: "
        f"{n} {'entry' if n == 1 else 'entries'} of it {'was' if n == 1 else 'were'} dropped, "
        f"{n} naming a code not shown."
    )


def ranked_rationale(n: int, shown: int, said: str) -> str:
    """The model's place for the row, and what it gives up in the model's words, a figure
    included: the words are the model's, and every fact of the alternative is code's."""
    rationale = f"Ranked {n} of {shown} by the model for the parties' wishes."
    if said.strip():
        rationale += f" It gives up: {gives_up(said)}"
    return rationale
