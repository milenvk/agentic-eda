"""The ranking: the rows shown to the model, ordered by it, and its answer as code reads it.

The rows are listed in the travellers' own order where they gave one, and by day otherwise,
and a sentence written by code tells the model which. Each variant of a row (a fare of a
choice of flights, or a rate plan of a stay) has a code of its own, the row's code and a
letter (`narrowing.variant_codes`). The model orders the choices worth proposing, best first,
each named by its variant's code, with what it gives up: a choice is named by a code, never by
copied text. The answer's class is built for each call with the codes shown as the only
values a code may take, and code still checks every entry: a code never shown is dropped and
counted, a second entry for a row already named is dropped and counted, and an entry past
RANKED_AT_MOST is dropped and counted. What the model says a choice gives up is its
rationale, in the model's words, cut to GIVES_UP_AT_MOST characters.
"""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, create_model
from pydantic import Field as Described

from .narrowing import Row, variant_codes
from .wishes import OrderKey, Predicate

RANKED_AT_MOST = 30  # the entries read from the ranking, as measured
GIVES_UP_AT_MOST = 300  # the most characters kept of what the model says a choice gives up
BY_DAY = "The lines are listed by day."
DROPPED = ("unknown_code", "repeated", "past_limit")  # the reasons an entry is dropped
CODE = "The choice's code exactly as listed, such as R01b: the row's code and the letter of the fare or rate plan chosen."  # fmt: skip
GIVES_UP = "What it gives up against the choices ranked above it; empty when nothing."
ORDER = "Best first, one code a row at most."


def listing(keys: list[OrderKey]) -> str:
    """The sentence telling the model how the lines are listed: in the travellers' own order,
    key by key, or by day where they gave no order key."""
    if not keys:
        return BY_DAY
    by = ", then ".join(f"by {key.expression()}" + ("" if key.band() == "exactly" else f" (in bands of {key.band()})") for key in keys)  # fmt: skip
    fields = " or ".join(dict.fromkeys(key.field.name for key in keys))
    return (
        f"The lines are in the travellers' own order, as stated above: {by}, then by price against convenience. "  # fmt: skip
        f"You need not compare the lines' {fields}. Change the order only for what the wishes ask beyond it."  # fmt: skip
    )


def gives_up(said: str) -> str:
    """What the model says a choice gives up, as the rationale carries it: trimmed, and cut at
    a word to GIVES_UP_AT_MOST characters, the cut marked."""
    said = " ".join(said.split()).rstrip(".")
    if len(said) <= GIVES_UP_AT_MOST:
        return f"{said}."
    cut = said[: GIVES_UP_AT_MOST + 1]
    cut = cut.rsplit(" ", 1)[0] if " " in cut else cut[:GIVES_UP_AT_MOST]
    return cut.rstrip(" ,;:.") + "..."


class Ranked(BaseModel):
    """One choice put forward: a row in one of its variants, named by the variant's code."""

    code: str = Described(description=CODE)
    gives_up: str = Described(description=GIVES_UP)


class Ranking(BaseModel):
    """The choices worth proposing, best first."""

    order: list[Ranked] = Described(description=ORDER)


def ranking_for(codes: list[str]) -> type[Ranking]:
    """The answer's class for one call: a code may take only the codes shown, so that the
    schema itself tells the model which codes exist."""
    shown = Literal[tuple(codes)]  # type: ignore[valid-type]
    entry = create_model("Ranked", __base__=Ranked, code=(shown, Described(description=CODE)))
    return create_model("Ranking", __base__=Ranking, order=(list[entry], Described(description=ORDER)))  # fmt: skip


@dataclass(frozen=True)
class Entry:
    code: str  # the row's code
    fare: str  # the variant chosen, by its label: a fare of a choice of flights, or a rate plan
    candidate: Any  # the variant chosen: a flights candidate or a stay offer
    gives_up: str


def read_ranking(ranking: Ranking | None, rows: dict[str, Row]) -> tuple[list[Entry], Counter]:
    """The entries of the answer naming a variant shown, best first, one a row, and a count of
    the entries dropped, by reason (DROPPED)."""
    entries: list[Entry] = []
    dropped: Counter = Counter()
    if ranking is None:
        return entries, dropped
    shown = {variant: (code, label) for code, row in rows.items() for label, variant in variant_codes(code, row).items()}  # fmt: skip
    named: set[str] = set()
    for ranked in ranking.order:
        variant = str(ranked.code).strip()
        if variant not in shown:
            dropped["unknown_code"] += 1
            continue
        code, label = shown[variant]
        if code in named:
            dropped["repeated"] += 1
        elif len(entries) >= RANKED_AT_MOST:
            dropped["past_limit"] += 1
        else:
            named.add(code)
            entries.append(Entry(code, label, rows[code].variants[label], ranked.gives_up.strip()))
    return entries, dropped


def marks(row: Row, predicates: list[Predicate], passes: Callable[[Predicate], Callable]) -> str:
    """Code's marks on a row: each soft predicate broken by it, by its reading, naming the
    variants breaking it where some of them pass."""
    broken = []
    for predicate in predicates:
        test = passes(predicate)
        failing = [label for label, candidate in row.variants.items() if not test(candidate)]
        if not failing:
            continue
        reading = predicate.reading or predicate.expression()
        if len(failing) == len(row.variants):
            broken.append(reading)
        else:
            broken.append(f"{reading} ({', '.join(failing)} only)")
    return "breaks: " + ("; ".join(broken) if broken else "nothing")
