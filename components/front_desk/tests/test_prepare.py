"""The preparation step: Anna and David seeded in that order through the store's port, Anna as 1
and David as 2; a second run writes nothing; and an id other than the one expected stops the
step with an error, so that no replica starts. On PostgreSQL, the step is run as a compose file
runs it."""

import copy
import os
import subprocess
import sys
from uuid import uuid4

import pytest
from agentic_eda import eda
from agentic_eda.memory_state_store import InMemoryStateStore
from agentic_eda.postgres_journal import PostgresJournal
from agentic_eda.postgres_state_store import PostgresStateStore
from front_desk import prepare
from front_desk.customer import Customer


async def test_anna_is_seeded_as_1_and_david_as_2():
    store = InMemoryStateStore("customers")
    await prepare.seed(store)

    anna, david = [eda.read_tolerantly(Customer, (await store.load(n))[0]) for n in (1, 2)]
    assert (anna.customer_id, anna.full_name, anna.web_account_id) == (1, "Anna Morales", "anna")
    assert (david.customer_id, david.full_name, david.web_account_id) == (2, "David Chen", "david")
    assert (anna.email, anna.phone) == ("anna.morales@example.com", "+14155550101")
    assert (david.email, david.phone) == ("david.chen@example.com", "+14155550102")
    assert (anna.message_count, anna.pending_selection, anna.preferences) == (0, None, [])
    assert [(await store.load(n))[1] for n in (1, 2)] == [1, 1]


async def test_a_second_run_writes_nothing():
    store = InMemoryStateStore("customers")
    await prepare.seed(store)
    first = copy.deepcopy(store.rows)

    await prepare.seed(store)

    assert store.rows == first


async def test_an_id_other_than_the_one_expected_stops_the_step_with_an_error():
    store = InMemoryStateStore("customers")
    await store.create("someone-else")  # a row consuming the first id

    with pytest.raises(SystemExit) as stopped:
        await prepare.seed(store)

    assert stopped.value.code not in (0, None)
    document, version = await store.load(2)
    assert (document, version) == ({}, 0)  # Anna's row, never committed under another id


def run_the_step(schema: str) -> subprocess.CompletedProcess:
    environment = {**os.environ, "STATE_STORE_SCHEMA": schema, "STATE_STORE_TABLE": "customers"}
    return subprocess.run(
        [sys.executable, "-m", "front_desk.prepare"],
        capture_output=True,
        text=True,
        env=environment,
    )


async def rows(schema: str) -> list[tuple[int, int, dict]]:
    url = os.environ["STATE_STORE_URL"]
    async with PostgresStateStore(url, "customers", "Reader", schema=schema) as store:
        found = []
        for id in (1, 2, 3):
            loaded = await store.load(id)
            if loaded is not None:
                found.append((id, loaded[1], loaded[0]))
        return found


@pytest.mark.postgres
async def test_on_postgres_the_step_seeds_once_and_a_second_run_writes_nothing():
    schema = f"s_{uuid4().hex[:8]}"

    first = run_the_step(schema)
    assert first.returncode == 0, first.stderr
    seeded = await rows(schema)
    assert [(id, version, document["full_name"]) for id, version, document in seeded] == [
        (1, 1, "Anna Morales"),
        (2, 1, "David Chen"),
    ]

    second = run_the_step(schema)
    assert second.returncode == 0, second.stderr
    assert await rows(schema) == seeded


@pytest.mark.postgres
async def test_on_postgres_an_id_other_than_the_one_expected_exits_with_an_error():
    schema = f"s_{uuid4().hex[:8]}"
    url = os.environ["STATE_STORE_URL"]
    async with PostgresJournal(url, client_name="FrontDesk", schema=schema) as journal:
        async with PostgresStateStore(table="customers", journal=journal) as store:
            await store.create("someone-else")  # a row consuming the first id

    stopped = run_the_step(schema)

    assert stopped.returncode != 0
    assert "Anna Morales" in stopped.stderr
