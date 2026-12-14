"""The Booking agent's preparation step, run as a one-shot step of a compose file runs it: the
first run creates the schema and the three tables, and a second run changes nothing.

This file runs first in the suite (pytest takes the files in the order of their names), so
that the schema dropped by its test holds no trip of another test. The Booking agent's own suite has no
database, so the test stands here.
"""

import os
import subprocess
import sys

import psycopg

SCHEMA = "booking"


def run_the_step() -> None:
    done = subprocess.run(
        [sys.executable, "-m", "booking_agent.prepare"], capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr


def schema_held() -> tuple:
    """What the schema holds: each table's columns with their types and defaults, the
    indexes, and the count of rows of each table."""
    with psycopg.connect(os.environ["STATE_STORE_URL"]) as connection:
        columns = connection.execute(
            "SELECT table_name, column_name, data_type, column_default "
            "FROM information_schema.columns WHERE table_schema = %s "
            "ORDER BY table_name, ordinal_position",
            (SCHEMA,),
        ).fetchall()
        indexes = connection.execute(
            "SELECT tablename, indexdef FROM pg_indexes WHERE schemaname = %s ORDER BY indexname",
            (SCHEMA,),
        ).fetchall()
        tables = sorted({table for table, *_ in columns})
        rows = [
            connection.execute(f'SELECT count(*) FROM "{SCHEMA}"."{table}"').fetchone()[0]
            for table in tables
        ]
    return columns, indexes, list(zip(tables, rows, strict=True))


def test_the_step_creates_the_tables_and_a_second_run_changes_nothing():
    assert os.environ["STATE_STORE_SCHEMA"] == SCHEMA
    with psycopg.connect(os.environ["STATE_STORE_URL"], autocommit=True) as connection:
        connection.execute(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE')
    assert schema_held() == ([], [], [])

    run_the_step()
    first = schema_held()
    columns, indexes, rows = first
    assert rows == [("handled_events", 0), ("plans", 0), ("trips", 0)]
    for table in ("plans", "trips"):
        assert [column for name, column, *_ in columns if name == table] == [
            "id",
            "request_event_id",
            "version",
            "state",
        ]
    assert len(indexes) == 5  # three primary keys, and the unique request id of each state

    run_the_step()
    assert schema_held() == first
