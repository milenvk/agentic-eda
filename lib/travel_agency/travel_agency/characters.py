"""The characters allowed in a customer's message, one rule for every channel."""

import unicodedata
from typing import Annotated

from pydantic import AfterValidator, Field

# The characters of a customer's message: those of every Unicode general category but the
# controls (Cc) and the surrogates (Cs), and of the controls the tab, the line feed and the
# carriage return. A store refuses U+0000 and a lone surrogate, and no other control belongs in
# words typed by a customer. An unassigned code point (Cn) is allowed, so an emoji newer than
# Python's Unicode tables is held.
ALLOWED_CATEGORIES = frozenset(
    {
        *("Lu", "Ll", "Lt", "Lm", "Lo"),  # letters
        *("Mn", "Mc", "Me"),  # marks
        *("Nd", "Nl", "No"),  # numbers
        *("Pc", "Pd", "Ps", "Pe", "Pi", "Pf", "Po"),  # punctuation
        *("Sm", "Sc", "Sk", "So"),  # symbols
        *("Zs", "Zl", "Zp"),  # separators
        *("Cf", "Co", "Cn"),  # format characters, private use, and unassigned code points
    }
)
ALLOWED_CONTROLS = frozenset("\t\n\r")


def allowed_characters(value: str) -> str:
    """The value, if each of its characters is allowed in a message; else a refusal naming the
    first character refused."""
    for character in value:
        category = unicodedata.category(character)
        if category not in ALLOWED_CATEGORIES and character not in ALLOWED_CONTROLS:
            raise ValueError(f"U+{ord(character):04X}, of the category {category}, is not allowed")
    return value


# A field typed by a customer or generated beside their words: filled, and of allowed characters
# alone.
Typed = Annotated[str, Field(min_length=1), AfterValidator(allowed_characters)]
