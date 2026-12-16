"""The characters of a message against PostgreSQL's `jsonb`, the type of a stored state: each character allowed in a message is held, and U+0000 and a lone surrogate are not."""

import os

import psycopg
import pytest
from psycopg.types.json import Jsonb
from test_app import EVERY_CHARACTER, allowed

pytestmark = pytest.mark.postgres


async def stored(value: str) -> str:
    """The value as PostgreSQL's `jsonb` holds it, read back."""
    async with await psycopg.AsyncConnection.connect(os.environ["STATE_STORE_URL"]) as database:
        found = await database.execute("SELECT %s::jsonb", (Jsonb({"text": value}),))
        (document,) = await found.fetchone()
    return document["text"]


async def test_every_character_allowed_in_a_message_is_held_by_jsonb():
    every_allowed = "".join(filter(allowed, EVERY_CHARACTER))

    assert await stored(every_allowed) == every_allowed


@pytest.mark.parametrize("character", ["\x00", "\ud83d", "\udc68"], ids=["U+0000", "a high surrogate", "a low surrogate"])  # fmt: skip
async def test_jsonb_refuses_u0000_and_a_lone_surrogate(character):
    with pytest.raises(psycopg.errors.DataError):
        await stored(f"Lisbon {character} in May")
