"""The fields tested by code, as shown to the translation: the schema shared by both specialists.

A field belongs to a level: a journey field is read on one journey of a candidate (its
flights in one fare), and an item field on the whole candidate (every journey and every
ticket together). A stay has no journey: every field of a stay is an item field, read on the
whole stay. Each specialist supplies its fields, each with a way to read its value; this
module gives them their types, parses a value written as text by the field's type, and shows
the schema as text for the model.

Values in code's terms: a whole number or a number of minutes is an `int`, an amount of money
is an `int` of cents, a time of day is the minutes of the travel day, a day is a `date`, and a
code is a `str`. `None` is a field with no value, such as the change of a nonstop flight.

The travel day starts at DAY_STARTS, 04:00: a time of day before it counts as after 23:59 of
the night before, so 01:30 is 25:30, and a landing at 01:30 is late at night, never early in
the morning. Every test, order, and band of a time of day compares the minutes of the travel
day; the time is shown as the clock shows it.
"""

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from travel_agency.events.planning import PriceRange

OPS = ("==", "!=", "<", "<=", ">", ">=", "in", "not_in")
EQUALITY = ("==", "!=", "in", "not_in")  # the only operators of a field of codes
DAY_STARTS = 4 * 60  # the travel day's first minute: 04:00
TRAVEL_DAY = (
    "times of day run from 04:00 to 03:59 the next morning: "
    "a landing at 01:30 is late at night, never early in the morning"
)


@dataclass(frozen=True)
class Kind:
    """A type of field: its words in the schema, its operators, and whether an order key may
    take a field of it."""

    words: str
    ops: tuple[str, ...]
    orderable: bool


# Every type of field, by its name. Each reader of a field's type names each type read by it
# and raises on any other, so a type added here is added to every reader or fails loudly.
KINDS = {
    "integer": Kind("a whole number", OPS, orderable=True),
    "minutes": Kind("a number of minutes", OPS, orderable=True),
    "money": Kind("an amount in {currency}", OPS, orderable=True),
    "time": Kind("a time of day HH:MM, UTC", OPS, orderable=True),
    "day": Kind("a day YYYY-MM-DD", OPS, orderable=True),
    "code": Kind("a code", EQUALITY, orderable=False),
}


@dataclass(frozen=True, eq=False)
class Field:
    """One field open to the predicates and the order keys."""

    level: str  # "journey" or "item"
    name: str
    kind: str  # a key of KINDS
    about: str  # what the field is, in words
    get: Callable[[Any], Any]  # its value on a leg (a journey field) or a candidate (an item field)
    labels: dict[str, str] | None = None  # a field of codes: each code's facts, listed beside it

    def __post_init__(self) -> None:
        self.of_kind()

    def of_kind(self) -> Kind:
        """The entry of the field's type in KINDS; a type missing from it raises."""
        if self.kind not in KINDS:
            raise unknown_kind(self)
        return KINDS[self.kind]

    def ops(self) -> tuple[str, ...]:
        return self.of_kind().ops


def unknown_kind(field: Field) -> ValueError:
    """The error of a reader given a field of a type named nowhere in it."""
    return ValueError(f"no rule here for the field {field.name} of the type {field.kind!r}")


class Schema:
    """The fields of one item, with the values taken by each among the item's offers.

    `values` holds, per journey field and journey index, the values found on that journey, and
    per item field (journey None) the values possible for a candidate. `journeys` is the number
    of journeys of the item: 0 for a stay, which has no journey.
    """

    def __init__(
        self, fields: list[Field], journeys: int, values: dict[tuple[str, int | None], set]
    ) -> None:
        self.fields = {(field.level, field.name): field for field in fields}
        self.journeys = journeys
        self.values = values

    def named(self, name: str) -> list[Field]:
        return [field for (_, named), field in self.fields.items() if named == name]

    def codes(self, field: Field) -> set | None:
        """Every code taken by a field of codes, on any journey; None for another field."""
        if field.kind != "code":
            return None
        return set().union(
            *(found for (name, _), found in self.values.items() if name == field.name)
        )

    def text(self, currency: str) -> str:
        lines = []
        for field in self.fields.values():
            kind = field.of_kind().words.format(currency=currency)
            ops = " ".join(field.ops())
            values = self._values_text(field)
            lines.append(
                f"- {field.name} (level {field.level}; {kind}; ops {ops}): {field.about}. Values: "
                f"{values}."
            )
        return "\n".join(lines)

    def _values_text(self, field: Field) -> str:
        if field.level == "item":  # every field of a stay, which has no journey
            return _shown(field, self.values.get((field.name, None), set()))
        per = [_shown(field, self.values.get((field.name, k), set())) for k in range(self.journeys)]
        if len(set(per)) == 1:
            return per[0]
        return "; ".join(f"journey {k}: {shown}" for k, shown in enumerate(per, start=1))


def parse(field: Field, text: str, codes: set | None = None) -> Any:
    """A value written as text, in code's terms by the field's type; None when it is not of
    that type. A code must be one of `codes` (the field's own, by `Schema.codes`), written
    exactly as listed."""
    text = str(text).strip()
    match field.kind:
        case "integer" | "minutes":
            return int(text) if re.fullmatch(r"\d+", text) else None
        case "money":
            return _cents(text)
        case "time":
            found = re.fullmatch(r"(\d{1,2}):(\d{2})", text)
            if not found:
                return None
            minutes = int(found[1]) * 60 + int(found[2])
            return travel_day(minutes) if int(found[2]) < 60 and minutes <= 1440 else None
        case "day":
            try:
                return (
                    date.fromisoformat(text) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text) else None
                )
            except ValueError:
                return None
        case "code":
            return text if text in codes else None
        case _:
            raise unknown_kind(field)


def show(field: Field, value: Any) -> str:
    """A value in code's terms, in the notation of the model's text."""
    match field.kind:
        case "time":
            return hhmm(value)
        case "money":
            return money(value)
        case "day":
            return value.isoformat()
        case "integer" | "minutes" | "code":
            return str(value)
        case _:
            raise unknown_kind(field)


def travel_day(minutes: int) -> int:
    """A time of day, as minutes after midnight, in the minutes of the travel day: a time
    before DAY_STARTS counts as after 23:59 of the night before."""
    return minutes + 1440 if minutes < DAY_STARTS else minutes


def ordinal(value: Any) -> Any:
    """A value as a number: a day by its number among the days, any other value as it is."""
    return value.toordinal() if isinstance(value, date) else value


def hhmm(minutes: int) -> str:
    """A time of day as the clock shows it, whether counted from midnight or on the travel day."""
    return "%02d:%02d" % divmod(minutes % 1440, 60)


def money(cents: int) -> str:
    return f"{Decimal(cents) / 100:,.2f}"


# The notation shared by both specialists' text for the model


def with_weekday(day: date) -> str:
    """A day led by its weekday, such as "Thu 2026-10-01"."""
    return f"{day:%a} {day.isoformat()}"


def price_line(price: PriceRange | None) -> str:
    """The price range placed on the item, as the item's text lists it: its highest total,
    then its lowest, each a liking or firm, such as "budget on this item: at most 600.00 EUR
    (a liking), at least 300.00 EUR (firm)", and "none" where no range is placed."""
    if price is None:
        return "budget on this item: none"
    ends = [("at most", price.at_most), ("at least", price.at_least)]
    said = [
        f"{words} {limit.amount.amount:,.2f} {limit.amount.currency} "
        f"({'firm' if limit.firm else 'a liking'})"
        for words, limit in ends
        if limit is not None
    ]
    return f"budget on this item: {', '.join(said)}"


def terms_text(offered: Iterable[tuple[str, str, str]]) -> str:
    """Each name with its terms, and the sellers offering it where its terms differ: from each
    offer's name, terms, and seller, such as a fare, its conditions, and the airline."""
    terms: dict[str, dict[str, set[str]]] = {}
    for name, conditions, seller in offered:
        terms.setdefault(name, {}).setdefault(conditions, set()).add(seller)
    lines = []
    for name in sorted(terms):
        if len(terms[name]) == 1:
            lines.append(f"- {name}: {next(iter(terms[name]))}")
        else:
            for conditions, sellers in sorted(terms[name].items()):
                lines.append(f"- {name} ({', '.join(sorted(sellers))}): {conditions}")
    return "\n".join(lines)


def _cents(text: str) -> int | None:
    """An amount in cents; None where the text is no amount. Every text matching the pattern
    (digits, commas between thousands, at most two decimals) is read by `Decimal`."""
    if not re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d{1,2})?|\d+(\.\d{1,2})?", text):
        return None
    return int(Decimal(text.replace(",", "")) * 100)


def _shown(field: Field, values: set) -> str:
    found = sorted(value for value in values if value is not None)
    if not found:
        return "none"
    match field.kind:
        case "day":
            return ", ".join(f"{day.isoformat()} ({day:%a})" for day in found)
        case "time" | "money" | "minutes":
            return f"{show(field, found[0])} to {show(field, found[-1])}"
        case "integer":
            return ", ".join(map(str, found)) if len(found) <= 6 else f"{found[0]} to {found[-1]}"
        case "code" if field.labels:  # a label for every code, both from the same offers
            return "; ".join(f"{code} ({field.labels[code]})" for code in found)
        case "code":
            return ", ".join(found)
        case _:
            raise unknown_kind(field)
