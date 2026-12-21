"""The typed state of a count of Booking's evaluation.

A count is an `Outcome`: right, wrong, not judged on the case, awaiting a reading not yet made,
or unsettled (a reading made with no majority). A reading not made is no right answer, so an
outcome has no truth value and no number: `bool`, `if`, `int` and `sum` raise on it, and a
reader goes through `is_right`, true for right alone, or `is_judged`, false for not judged
alone. So a count awaiting or unsettled stands in every denominator and in no numerator.
"""

from enum import StrEnum


class Outcome(StrEnum):
    RIGHT = "right"
    WRONG = "wrong"
    NOT_JUDGED = "not_judged"  # the count is not judged on the case
    AWAITING = "awaiting"  # a reading is due, and none is joined
    UNSETTLED = "unsettled"  # a reading is joined, and a unit it needs has no majority

    def __bool__(self) -> bool:
        raise TypeError("an outcome has no truth value: read it with is_right or is_judged")

    def __int__(self) -> int:
        raise TypeError("an outcome has no number: count it with is_right or is_judged")

    @classmethod
    def of(cls, right: bool | None) -> "Outcome":
        """Code's own verdict as an outcome: true right, false wrong, None not judged. Any
        other value raises."""
        if right is True:
            return cls.RIGHT
        if right is False:
            return cls.WRONG
        if right is None:
            return cls.NOT_JUDGED
        raise ValueError(f"a verdict is true, false or None, not {right!r}")


def _outcome(value: object) -> Outcome:
    if not isinstance(value, Outcome):
        raise TypeError(f"{value!r} is no outcome: a record's counts are read through its loader")
    return value


def is_right(outcome: Outcome) -> bool:
    """Whether a count is right: true for `right` alone."""
    return _outcome(outcome) is Outcome.RIGHT


def is_judged(outcome: Outcome) -> bool:
    """Whether a count stands in its line's runs: false for `not_judged` alone."""
    return _outcome(outcome) is not Outcome.NOT_JUDGED


def all_of(*outcomes: Outcome) -> Outcome:
    """The outcome of several counts read together: right where every one is right; else
    wrong where any is wrong; else awaiting, unsettled or not judged, the first held in that
    order."""
    if not outcomes:
        return Outcome.NOT_JUDGED
    held = {_outcome(each) for each in outcomes}
    for outcome in (Outcome.WRONG, Outcome.AWAITING, Outcome.UNSETTLED, Outcome.NOT_JUDGED):
        if outcome in held:
            return outcome
    return Outcome.RIGHT
