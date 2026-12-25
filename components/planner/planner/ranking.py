"""The ranking: the rows shown to the model, ordered by it, and its answer as code reads it.

The rows are listed in the parties' own order where they gave one, and by day otherwise,
and a line of the prompt file tells the model which, filled by `listing`. Each variant of a
row (a fare of a choice of flights, or a rate plan of a stay) has a code of its own, the row's
code and a letter (`facts.variant_codes`). The model orders the choices worth proposing, best
first, each named by its variant's code, with what it gives up: a choice is named by a code,
never by copied text.

The answer's class is built for each call with the codes shown as the only values a code may
take, so an answer holding one code never shown does not fit it: the whole answer is refused,
its other entries with it, and the rows stay in code's order. In an answer fitting its class, a
second entry for a row already named is dropped and counted, and so is an entry past
RANKED_AT_MOST. `read_ranking` drops and counts a code never shown too, for a ranking read
through the base class, `Ranking`, whose codes are any text. What the model says a choice gives
up is its rationale, in the model's words, cut to GIVES_UP_AT_MOST characters.
"""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, create_model
from pydantic import Field as Described

from .facts import Row, variant_codes
from .narrowing import band_width
from .wishes import OrderKey, Predicate, Soft

RANKED_AT_MOST = 30  # the entries read from the ranking, as measured
GIVES_UP_AT_MOST = 300  # the most characters kept of what the model says a choice gives up
CODE = (
    "The choice's code exactly as listed, such as R01b: "
    "the row's code and the letter of the fare or rate plan chosen."
)
GIVES_UP = (
    "What it gives up against the choices ranked above it, in words, in one short sentence; "
    "empty when nothing."
)
ORDER = "The choices worth proposing. Best first, one code a row at most."
# The label opening the second part of a row's marks (`marks`), named in both prompts' legends.
LOW_MARKS_LABEL = "not met but of low importance: "


def listing(keys: list[OrderKey]) -> dict[str, str]:
    """The values telling the model how the lines are listed, each for a variable of the two
    ranking prompts: `own_order`, the parties' order key by key, each key with its band, and
    `compared`, the fields already compared by it; or `listed_by`, the day, where they gave no
    order key. Those of the other way are empty, so the prompt's line on it is left out."""
    if not keys:
        return {"listed_by": "day", "own_order": "", "compared": ""}
    own_order = ", then ".join(
        f"by {key.expression()}"
        + ("" if band_width(key) is None else f" (in bands of {band_width(key)})")
        for key in keys
    )
    compared = " or ".join(dict.fromkeys(key.field.name for key in keys))
    return {"listed_by": "", "own_order": own_order, "compared": compared}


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
    return create_model(
        "Ranking", __base__=Ranking, order=(list[entry], Described(description=ORDER))
    )


@dataclass(frozen=True)
class Entry:
    code: str  # the row's code
    candidate: Any  # the variant chosen: a flights candidate or a stay offer
    gives_up: str


def read_ranking(ranking: Ranking | None, rows: dict[str, Row]) -> tuple[list[Entry], Counter]:
    """The entries of the answer naming a variant shown, best first, one for each row at most,
    and a count of the entries dropped, by reason: "unknown_code", "repeated", or "past_limit"."""
    entries: list[Entry] = []
    dropped: Counter = Counter()
    if ranking is None:
        return entries, dropped
    shown = {
        variant: (code, label)
        for code, row in rows.items()
        for label, variant in variant_codes(code, row).items()
    }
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
            entries.append(Entry(code, rows[code].variants[label], ranked.gives_up.strip()))
    return entries, dropped


def failing(
    row: Row, predicates: list[Predicate], passes: Callable[[Predicate], Callable]
) -> list[tuple[str, list[str]]]:
    """Each soft predicate broken by some variant of a row, by its reading, with the labels of
    the variants breaking it."""
    found = []
    for predicate in predicates:
        test = passes(predicate)
        labels = [label for label, candidate in row.variants.items() if not test(candidate)]
        if labels:
            found.append((predicate.reading or predicate.expression(), labels))
    return found


def marks(row: Row, soft: list[Soft], passes: Callable[[Predicate], Callable]) -> str:
    """Code's marks on a row, in two parts, so that a requirement of low importance never reads
    like a weightier one: `breaks:` and the requirements of high or normal importance broken by
    the row, or `nothing`; then, only where the row misses one, LOW_MARKS_LABEL and those of low
    importance. Each is named by its reading, with the variants breaking it where some of them
    pass."""
    others = _missed(row, [one for one in soft if one.importance != "low"], passes)
    low = _missed(row, [one for one in soft if one.importance == "low"], passes)
    return f"breaks: {others or 'nothing'}" + (f" | {LOW_MARKS_LABEL}{low}" if low else "")


def _missed(row: Row, soft: list[Soft], passes: Callable[[Predicate], Callable]) -> str:
    """The requirements broken by a row as one part of its marks; empty where it breaks none."""
    predicates = [one.predicate for one in soft if one.predicate is not None]
    return "; ".join(
        reading if len(labels) == len(row.variants) else f"{reading} ({', '.join(labels)} only)"
        for reading, labels in failing(row, predicates, passes)
    )


def broken(
    row: Row, predicates: list[Predicate], passes: Callable[[Predicate], Callable]
) -> dict[str, list[str]]:
    """Every liking broken by each variant of a row, by the variant's label, each by its
    reading, in the order of the likings: the test of the marks, on every variant of the row."""
    found: dict[str, list[str]] = {label: [] for label in row.variants}
    for reading, labels in failing(row, predicates, passes):
        for label in labels:
            found[label].append(reading)
    return found
