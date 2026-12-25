"""The translation: the parties' wishes as four lists for code to run, and their reading.

The model writes the hard predicates, the soft requirements, the parties' own ordering
as order keys, and what they say does not matter. A soft requirement's importance is one of
high, normal, and low, held to them by the answer's class: an answer holding any other is
refused as a whole. Every other value is text; code parses it by the field's type and checks
every predicate and key against the schema. One not fitting is dropped and counted, never
repaired.

The price range placed on the item is not the model's to write: code writes one predicate on
the item's total for each end of it, in the translation's form, a firm end among the hard
predicates and a liking among the soft requirements, of normal importance. From there no rule
is special to it.
"""

from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel
from pydantic import Field as Described

from travel_agency.events.planning import PriceRange

from .fields import OPS, Field, Schema, parse, show

Importance = Literal["high", "normal", "low"]
DIRECTIONS = ("lower", "higher")


class PredicateText(BaseModel):
    """A test of one field, run by code on every choice."""

    level: str = Described(description='"journey" or "item", as listed for the field.')
    journey: int | None = Described(
        description=(
            "The journey tested, by its number, 1 for the first; null to test a journey field "
            "on every journey, and always null for an item field."
        )
    )
    field: str = Described(description="The name of the field tested, exactly as listed.")
    op: str = Described(description="One of == != < <= > >= in not_in, as listed for the field.")
    values: list[str] = Described(
        description=(
            "The value as text, in the form of the field's type: a day as YYYY-MM-DD, a time "
            "of day as HH:MM, a whole number or a number of minutes in digits alone, an amount in "
            "digits with at most two decimals and no currency, a code exactly as listed. One "
            "value, or one or more for in and not_in."
        )
    )
    reading: str = Described(
        description=(
            "The requirement in plain words, as read, with any threshold chosen for it: the "
            "later step reads these words."
        )
    )


class SoftText(BaseModel):
    """A requirement weighed by a later step."""

    text: str = Described(description="The requirement, short, in the parties' sense.")
    importance: Importance = Described(description="high, normal or low: how much it matters.")
    predicate: PredicateText | None = Described(
        description=(
            "The same requirement as a test of one field; null where no field expresses it, where "
            "it depends on another item, or where it is a pure wish for more or less of "
            "something, with no edge to draw."
        )
    )


class KeyText(BaseModel):
    """An ordering wish: the choices with less, or with more, of one field come first."""

    field: str = Described(description="A field's name exactly as listed; never a field of codes.")
    direction: str = Described(description='"lower" or "higher": the value preferred.')
    journey: int | None = Described(
        description=(
            "The journey ordered by, by its number, 1 for the first, or null. For a journey field, "
            "null orders by a number over every journey together (for the shortest change, by the "
            "shortest of any journey), and by a day or a time of day of the first journey alone, "
            "so an order by the days or the times of several journeys takes a key for each. Always "
            "null for an item field."
        )
    )
    reading: str = Described(description="The wish in plain words, as read.")


class Translation(BaseModel):
    """The parties' wishes as four lists for code to run."""

    hard: list[PredicateText] = Described(
        description=(
            "The firm requirements: tests every choice must pass. Code sets aside one that would "
            "leave no choice."
        )
    )
    soft: list[SoftText] = Described(description="Every other requirement of the wishes.")
    order: list[KeyText] = Described(description="The ordering wishes, most important first.")
    does_not_matter: list[str] = Described(
        description=(
            "Words of the list given in the request: what the parties say does not matter, or "
            "matters less than something they named."
        )
    )


# The reasons of a drop, as `dropped` counts them: each one written by the reading below.
# A predicate or a key not fitting the schema, or a word outside the vocabulary, is invalid.
INVALID = frozenset(
    {
        *(
            f"{where} {why}"
            for where in ("hard", "soft")
            for why in (
                "wrong_level",
                "unknown_field",
                "bad_journey",
                "unknown_op",
                "op_not_for_field",
                "bad_value",
            )
        ),
        "order unknown_field",
        "order field_of_codes",
        "order bad_direction",
        "order bad_journey",
        "does_not_matter outside_the_vocabulary",
    }
)
# An empty soft requirement (nothing written to fit or not)
NOT_INVALID = frozenset({"soft empty"})


@dataclass(frozen=True, eq=False)
class Predicate:
    field: Field
    journey: int | None  # a journey's index, 0 for the first; None for every journey
    op: str
    value: Any  # in code's terms; a frozenset for in and not_in
    reading: str

    def holds(self, actual: Any) -> bool:
        """A field with no value passes every test: a nonstop flight has no change to test."""
        if actual is None:
            return True
        match self.op:
            case "==":
                return actual == self.value
            case "!=":
                return actual != self.value
            case "<":
                return actual < self.value
            case "<=":
                return actual <= self.value
            case ">":
                return actual > self.value
            case ">=":
                return actual >= self.value
            case "in":
                return actual in self.value
            case "not_in":
                return actual not in self.value
            case _:
                raise ValueError(f"no operator {self.op!r}: the operators are {OPS}")

    def expression(self) -> str:
        """Such as 'journey 1 departure_time >= 10:00', 'every journey stops == 0'."""
        where = ""
        if self.journey is not None:
            where = f"journey {self.journey + 1} "
        elif self.field.level == "journey":
            where = "every journey "
        if isinstance(self.value, frozenset):
            value = "[" + ", ".join(show(self.field, v) for v in sorted(self.value)) + "]"
        else:
            value = show(self.field, self.value)
        return f"{where}{self.field.name} {self.op} {value}"

    def words(self) -> str:
        return f"{self.reading or self.field.name} ({self.expression()})"


@dataclass(frozen=True, eq=False)
class Soft:
    text: str
    importance: Importance
    predicate: Predicate | None

    def words(self) -> str:
        read = f"; read as: {self.predicate.words()}" if self.predicate else ""
        return f"{self.text} ({self.importance}{read})"


@dataclass(frozen=True, eq=False)
class OrderKey:
    field: Field
    direction: str  # lower or higher
    journey: int | None  # a journey's index; None for every journey
    reading: str

    def expression(self) -> str:
        where = "" if self.journey is None else f"journey {self.journey + 1} "
        return f"{where}{self.field.name}, {self.direction} first"

    def words(self) -> str:
        return f"{self.reading or self.field.name} ({self.expression()})"


@dataclass
class Wishes:
    """The translation as read by code."""

    hard: list[Predicate] = field(default_factory=list)
    soft: list[Soft] = field(default_factory=list)
    keys: list[OrderKey] = field(default_factory=list)
    dismissed: list[str] = field(default_factory=list)  # words of the vocabulary, in order
    dropped: Counter = field(default_factory=Counter)  # what was dropped, by list and reason

    @property
    def invalid(self) -> int:
        """The predicates and order keys dropped for not fitting the schema, and the words of
        what does not matter dropped for being outside the vocabulary: the counts of `dropped`
        for a reason of INVALID. A reason of NOT_INVALID is not counted, and any other raises."""
        unknown = set(self.dropped) - INVALID - NOT_INVALID
        if unknown:
            raise ValueError(f"reasons of a drop listed nowhere: {sorted(unknown)}")
        return sum(n for why, n in self.dropped.items() if why in INVALID)

    def soft_predicates(self) -> list[Predicate]:
        return [soft.predicate for soft in self.soft if soft.predicate is not None]


# The soft requirement of each end of a price range, by the end
PRICE_ENDS = {
    "at_most": "the highest total placed on this item",
    "at_least": "the lowest total placed on this item",
}


def read(
    translation: Translation | None,
    schema: Schema,
    vocabulary: tuple[str, ...],
    price: PriceRange | None = None,
) -> Wishes:
    """The translation checked against the schema, then the price range placed on the item
    as predicates; no translation is no filter and no key of the wishes."""
    wishes = Wishes()
    if translation is not None:
        _translated(wishes, translation, schema, vocabulary)
    for end, firm, predicate in priced(price, schema):
        if firm:
            wishes.hard.append(predicate)
        else:
            wishes.soft.append(Soft(PRICE_ENDS[end], "normal", predicate))
    return wishes


def priced(price: PriceRange | None, schema: Schema) -> list[tuple[str, bool, Predicate]]:
    """Each end of the price range as a predicate on the item's total, with its end and
    whether it is firm, such as "the total at most 600.00 EUR, the limit placed on this item".
    The amount is compared as it is, with no conversion of its currency."""
    if price is None:
        return []
    total = schema.fields[("item", "total")]
    found = []
    for end, op, words in (("at_most", "<=", "at most"), ("at_least", ">=", "at least")):
        limit = getattr(price, end)
        if limit is None:
            continue
        amount = limit.amount
        reading = (
            f"the total {words} {amount.amount:,.2f} {amount.currency}, "
            "the limit placed on this item"
        )
        cents = int(amount.amount * 100)
        found.append((end, limit.firm, Predicate(total, None, op, cents, reading)))
    return found


def _translated(
    wishes: Wishes, translation: Translation, schema: Schema, vocabulary: tuple[str, ...]
) -> None:
    for written in translation.hard:
        predicate = _predicate(written, schema, wishes.dropped, "hard")
        if predicate is not None:
            wishes.hard.append(predicate)
    for written in translation.soft:
        wishes_soft = _soft(written, schema, wishes.dropped)
        if wishes_soft is not None:
            wishes.soft.append(wishes_soft)
    for written in translation.order:
        key = _key(written, schema, wishes.dropped)
        if key is not None:
            wishes.keys.append(key)
    for word in translation.does_not_matter:
        word = word.strip().lower().replace(" ", "_")
        if word not in vocabulary:
            wishes.dropped["does_not_matter outside_the_vocabulary"] += 1
        elif word not in wishes.dismissed:
            wishes.dismissed.append(word)


def _predicate(
    written: PredicateText, schema: Schema, dropped: Counter, where: str
) -> Predicate | None:
    def drop(why: str) -> None:
        dropped[f"{where} {why}"] += 1

    name, level = written.field.strip(), written.level.strip()
    found = schema.fields.get((level, name))
    if found is None:
        drop("wrong_level" if schema.named(name) else "unknown_field")
        return None
    if not _journey_fits(written.journey, found, schema):
        drop("bad_journey")
        return None
    op = written.op.strip()
    if op not in OPS:
        drop("unknown_op")
        return None
    if op not in found.ops():
        drop("op_not_for_field")
        return None
    codes = schema.codes(found)
    values = [parse(found, text, codes) for text in written.values]
    if any(value is None for value in values) or not values:
        drop("bad_value")
        return None
    if op in ("in", "not_in"):
        value = frozenset(values)
    elif len(values) == 1:
        value = values[0]
    else:
        drop("bad_value")
        return None
    journey = _journey(written.journey)
    return Predicate(found, journey, op, value, written.reading.strip())


def _soft(written: SoftText, schema: Schema, dropped: Counter) -> Soft | None:
    predicate = None
    if written.predicate is not None:
        predicate = _predicate(written.predicate, schema, dropped, "soft")
    text = written.text.strip() or (predicate.reading if predicate else "")
    if not text and predicate is None:
        dropped["soft empty"] += 1
        return None
    return Soft(text, written.importance, predicate)


def _key(written: KeyText, schema: Schema, dropped: Counter) -> OrderKey | None:
    named = schema.named(written.field.strip())
    if not named:
        dropped["order unknown_field"] += 1
        return None
    found = named[0]
    if not found.of_kind().orderable:  # a field of codes
        dropped["order field_of_codes"] += 1
        return None
    direction = written.direction.strip().lower()
    if direction not in DIRECTIONS:
        dropped["order bad_direction"] += 1
        return None
    if not _journey_fits(written.journey, found, schema):
        dropped["order bad_journey"] += 1
        return None
    return OrderKey(found, direction, _journey(written.journey), written.reading.strip())


def _journey_fits(written: int | None, found: Field, schema: Schema) -> bool:
    """Whether the journey's number fits the field and the item: none (every journey) always
    fits; a number fits a journey field of an item of that many journeys or more. A stay has
    no journey, and every field of a stay is an item field."""
    if written is None:
        return True
    if found.level == "item":
        return False
    return 1 <= written <= schema.journeys


def _journey(written: int | None) -> int | None:
    """The journey's index, 0 for the first, from its number; None for every journey."""
    return None if written is None else written - 1
