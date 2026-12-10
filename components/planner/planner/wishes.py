"""The translation: the travellers' wishes as four lists for code to run, and their reading.

The model writes the hard predicates, the soft requirements, the travellers' own ordering
as order keys, and what they say does not matter. Every value is text; code parses it by the
field's type and checks every predicate and key against the schema. One not fitting is
dropped and counted, never repaired.
"""

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel
from pydantic import Field as Described

from .fields import OPS, Field, Schema, parse, show

IMPORTANCE = ("high", "normal", "low")
DIRECTIONS = ("lower", "higher")
MONEY_BAND = 1.02  # money compared in bands of 2 percent
MINUTES_BAND = 10  # a number of minutes, in bands of 10
TIME_BAND = 15  # a time of day, in bands of 15 minutes


class PredicateText(BaseModel):
    """A test of one field, as written by the model."""

    level: str = Described(description='"journey" or "item", as the schema places the field.')
    journey: int | None = Described(
        description="The journey's number, 1 for the first, for a journey field tested on one "
        "journey; null for every journey, and always null for an item field."
    )
    field: str = Described(description="A field's name exactly as in the schema.")
    op: str = Described(description="One of == != < <= > >= in not_in.")
    values: list[str] = Described(
        description="The value as text, of the field's type: one value, or one or more for in "
        "and not_in."
    )
    reading: str = Described(description="The requirement in plain words, as read.")


class SoftText(BaseModel):
    """A requirement weighed later, as written by the model."""

    text: str = Described(description="The requirement, short, in the travellers' sense.")
    importance: str = Described(description="high, normal, or low.")
    predicate: PredicateText | None = Described(
        description="The requirement as a test of one field. Null when no field expresses it."
    )


class KeyText(BaseModel):
    """One of the travellers' ordering wishes, as written by the model."""

    field: str = Described(description="A field's name exactly as in the schema; never a code.")
    direction: str = Described(description='"lower" or "higher": the value preferred.')
    journey: int | None = Described(
        description="The journey's number, 1 for the first, for a journey field on one journey; "
        "null for every journey, and always null for an item field."
    )
    reading: str = Described(description="The wish in plain words, as read.")


class Translation(BaseModel):
    """The wishes as four lists for code to run."""

    hard: list[PredicateText] = Described(description="Tests every alternative must pass.")
    soft: list[SoftText] = Described(description="Every other requirement of the wishes.")
    order: list[KeyText] = Described(description="The ordering wishes, most important first.")
    does_not_matter: list[str] = Described(
        description="Words of the vocabulary given: what the travellers say does not matter."
    )


@dataclass(frozen=True, eq=False)
class Predicate:
    field: Field
    journey: int | None  # a journey's index, 0 for the first; None for every journey
    op: str
    value: Any  # in code's terms; a frozenset for in and not_in
    reading: str
    journeys: int = 1  # the item's journeys; 0 for a stay, which has no journey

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
        return actual not in self.value

    def expression(self) -> str:
        """Such as 'journey 1 departure_time >= 10:00', 'every journey stops == 0'."""
        where = ""
        if self.journey is not None:
            where = f"journey {self.journey + 1} "
        elif self.field.level == "journey" and self.journeys:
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
    importance: str  # high, normal, or low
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

    def band(self) -> str:
        """How near two values must be to count as a tie, in words."""
        match self.field.kind:
            case "money":
                return "2 percent"
            case "minutes":
                return f"{MINUTES_BAND} minutes"
            case "time":
                return f"{TIME_BAND} minutes"
        return "exactly"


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
        what does not matter dropped for being outside the vocabulary."""
        reasons = ("hard ", "soft ", "order ", "does_not_matter ")
        kept = ("soft unknown_importance", "soft empty")
        return sum(n for why, n in self.dropped.items() if why.startswith(reasons) and why not in kept)  # fmt: skip

    def soft_predicates(self) -> list[Predicate]:
        return [soft.predicate for soft in self.soft if soft.predicate is not None]


def read(translation: Translation | None, schema: Schema, vocabulary: tuple[str, ...]) -> Wishes:
    """The translation checked against the schema; no translation is no filter and no key."""
    wishes = Wishes()
    if translation is None:
        return wishes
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
    return wishes


def _predicate(written: PredicateText, schema: Schema, dropped: Counter, where: str) -> Predicate | None:  # fmt: skip
    def drop(why: str) -> None:
        dropped[f"{where} {why}"] += 1

    name, level = written.field.strip(), written.level.strip()
    found = schema.fields.get((level, name))
    if found is None:
        drop("wrong_level" if schema.named(name) else "unknown_field")
        return None
    journey = _journey(written.journey, found, schema)
    if journey is False:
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
    return Predicate(found, journey, op, value, written.reading.strip(), schema.journeys)


def _soft(written: SoftText, schema: Schema, dropped: Counter) -> Soft | None:
    importance = written.importance.strip().lower()
    predicate = None
    if written.predicate is not None:
        predicate = _predicate(written.predicate, schema, dropped, "soft")
    text = written.text.strip() or (predicate.reading if predicate else "")
    if not text and predicate is None:
        dropped["soft empty"] += 1
        return None
    if importance not in IMPORTANCE:
        dropped["soft unknown_importance"] += 1
        importance = "normal"
    return Soft(text, importance, predicate)


def _key(written: KeyText, schema: Schema, dropped: Counter) -> OrderKey | None:
    named = schema.named(written.field.strip())
    if not named:
        dropped["order unknown_field"] += 1
        return None
    found = named[0]
    if found.kind == "code":
        dropped["order field_of_codes"] += 1
        return None
    direction = written.direction.strip().lower()
    if direction not in DIRECTIONS:
        dropped["order bad_direction"] += 1
        return None
    journey = _journey(written.journey, found, schema)
    if journey is False:
        dropped["order bad_journey"] += 1
        return None
    return OrderKey(found, direction, journey, written.reading.strip())


def _journey(written: int | None, found: Field, schema: Schema) -> int | None | bool:
    """The journey's index, None for every journey, or False when the journey does not fit."""
    if written is None:
        return None
    if found.level == "item" or schema.journeys == 0:
        return False
    if not 1 <= written <= schema.journeys:
        return False
    return written - 1
