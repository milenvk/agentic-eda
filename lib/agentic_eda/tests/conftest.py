"""The library's tests run in two suites: one with no database, and one with PostgreSQL.

A test marked `postgres` needs the database named by `STATE_STORE_URL`. Without the variable
it is skipped, which is the first suite. With the variable every one of them must run: a
skipped database test in the database suite fails the run, so that such a test can never
pass by not running.
"""

import os

import pytest

HAS_A_DATABASE = "STATE_STORE_URL" in os.environ
skipped_with_a_database: list[str] = []


def pytest_collection_modifyitems(items):
    if HAS_A_DATABASE:
        return
    no_database = pytest.mark.skip(reason="no database: STATE_STORE_URL is not set")
    for item in items:
        if "postgres" in item.keywords:
            item.add_marker(no_database)


def pytest_runtest_logreport(report):
    if HAS_A_DATABASE and report.skipped and "postgres" in report.keywords:
        skipped_with_a_database.append(report.nodeid)


def pytest_sessionfinish(session):
    if skipped_with_a_database:
        print(f"\nskipped although a database is there: {skipped_with_a_database}")
        session.exitstatus = 1
