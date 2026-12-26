"""The segments of a text: a phone receives up to 160 characters in one message."""

from itertools import count

SEGMENT = 160  # the characters of one segment, its prefix among them, whatever the characters


def segments(text: str) -> list[str]:
    """The text as one segment where it fits; else split between words, each segment filled as far
    as it goes and prefixed by its number and their count (`1/3 `). A prefix takes room, and how
    much depends on the digits of the count: the split is made for a count of one digit, then of
    two, until the count fits the digits allowed for it."""
    text = text.strip()
    if len(text) <= SEGMENT:
        return [text]
    for digits in count(1):
        split = _split(text, digits)
        if len(str(len(split))) <= digits:
            return [f"{number}/{len(split)} {words}" for number, words in enumerate(split, start=1)]


def _split(text: str, digits: int) -> list[str]:
    """The words of each segment, for a count of segments of so many digits."""
    split, left = [], text
    while left:
        room = SEGMENT - len(f"{len(split) + 1}/ ") - digits
        words, left = _cut(left, room)
        split.append(words)
    return split


def _cut(text: str, room: int) -> tuple[str, str]:
    """The text up to the last space within the room, and what follows it. A word longer than the
    room is cut where the room ends."""
    if len(text) <= room:
        return text, ""
    space = next((at for at in range(room, 0, -1) if text[at].isspace()), room)
    return text[:space].rstrip(), text[space:].lstrip()
