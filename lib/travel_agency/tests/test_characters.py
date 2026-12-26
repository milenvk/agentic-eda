"""The characters of a customer's message, over the whole of Unicode: every general category but
the controls and the surrogates, and of the controls the tab, the line feed and the carriage
return."""

import unicodedata

import pytest
from pydantic import TypeAdapter, ValidationError

from travel_agency.characters import (
    ALLOWED_CATEGORIES,
    ALLOWED_CONTROLS,
    Typed,
    allowed_characters,
)

# The thirty general categories of the Unicode standard, and the two refused in a message.
CATEGORIES = {
    *("Lu", "Ll", "Lt", "Lm", "Lo", "Mn", "Mc", "Me", "Nd", "Nl", "No"),
    *("Pc", "Pd", "Ps", "Pe", "Pi", "Pf", "Po", "Sm", "Sc", "Sk", "So"),
    *("Zs", "Zl", "Zp", "Cc", "Cf", "Cs", "Co", "Cn"),
}
REFUSED = {"Cc", "Cs"}
CONTROLS = {"\t", "\n", "\r"}
EVERY_CHARACTER = [chr(point) for point in range(0x110000)]


def allowed(character: str) -> bool:
    return unicodedata.category(character) not in REFUSED or character in CONTROLS


def test_the_categories_allowed_are_every_one_but_the_controls_and_the_surrogates():
    assert {unicodedata.category(character) for character in EVERY_CHARACTER} == CATEGORIES
    assert ALLOWED_CATEGORIES == CATEGORIES - REFUSED
    assert ALLOWED_CONTROLS == CONTROLS


def test_a_text_of_every_character_allowed_is_returned_as_it_stands():
    every_allowed = "".join(filter(allowed, EVERY_CHARACTER))

    assert allowed_characters(every_allowed) == every_allowed


def test_the_rule_names_each_character_refused_a_surrogate_among_them():
    refused = [character for character in EVERY_CHARACTER if not allowed(character)]

    assert len(refused) == 65 - len(CONTROLS) + 2048
    for character in refused:
        with pytest.raises(ValueError, match=f"U\\+{ord(character):04X}"):
            allowed_characters(f"Lisbon {character} in May")


def test_a_field_typed_is_filled_and_holds_allowed_characters_alone():
    typed = TypeAdapter(Typed)
    assert typed.validate_python("Lisbon\nin May") == "Lisbon\nin May"
    with pytest.raises(ValidationError, match="at least 1 character"):
        typed.validate_python("")
    with pytest.raises(ValidationError, match="U\\+0000"):
        typed.validate_python("Lisbon \x00")
