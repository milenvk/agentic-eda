"""The Transfer desk's preparation step: `python -m bank.prepare`.

Two replicas creating one missing table at once fail one of them, so this step runs once
before either starts. It opens the desk's journal with its stores, as the activator opens
them, so that the schema, the tables `transfers` and `check_results`, and the table of the
handled events exist, and exits.
"""

import asyncio
import logging
import os

from agentic_eda import connect, console

from .desk import CHECK_RESULTS, DESK

log = logging.getLogger(__name__)


async def prepare() -> None:
    async with connect.journal(DESK, created_table=CHECK_RESULTS):
        pass
    schema = os.environ.get("STATE_STORE_SCHEMA", "public")
    tables = f"{os.environ['STATE_STORE_TABLE']}, {CHECK_RESULTS} and handled_events"
    log.info("schema %s holds the tables %s", schema, tables)


if __name__ == "__main__":
    console.configure_logging()
    asyncio.run(prepare())
