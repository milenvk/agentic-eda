"""The Booking agent's preparation step: `python -m booking_agent.prepare`.

From Chapter 4 a component owning a store has a one-shot step, run once in its own image
before any replica starts, since two processes creating one missing table at once fail one of
them. This step opens the journal's stores as the agent's activator opens them, so that the
schema, the table of the Trips, the table of the plans and the table of the handled events
exist, and exits. A second run finds them and changes nothing. Chapter 3 runs no such step:
its one Booking agent creates its tables at its first start.

The settings are the agent's own: `STATE_STORE_URL`, `STATE_STORE_SCHEMA`,
`STATE_STORE_TABLE` and `COMPONENT_NAME`.
"""

import asyncio
import logging
import os

from agentic_eda import connect, console

PLANS = "plans"  # the table of the plans, named as `wiring.py` names it

log = logging.getLogger(__name__)


async def prepare() -> None:
    async with connect.journal(os.environ["COMPONENT_NAME"], created_table=PLANS):
        pass
    schema = os.environ.get("STATE_STORE_SCHEMA", "public")
    tables = f"{os.environ['STATE_STORE_TABLE']}, {PLANS} and handled_events"
    log.info("schema %s holds the tables %s", schema, tables)


if __name__ == "__main__":
    console.configure_logging()
    asyncio.run(prepare())
