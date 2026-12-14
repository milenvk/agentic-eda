"""The Front Desk's preparation step: `python -m front_desk.prepare`.

Run once in the Front Desk's own image before any replica starts. It opens the journal's
stores as the activator opens them, so that the schema `customer`, the tables `customers` and
`messages` and the table of the handled events exist, and then seeds Anna and David, in that
order, through the store's port. One process seeding in a fixed order makes the ids
deterministic: on a new database Anna is 1 and David is 2. A second run finds both rows and
writes nothing. Where either id differs, the step exits with an error, and the replicas do
not start.

A replica never seeds and never creates a table: an insert losing its conflict still consumes
a serial value, so two replicas seeding at once give David another id, and two processes
creating one missing table at once fail one of them.

The settings are the Front Desk's own: `STATE_STORE_URL`, `STATE_STORE_SCHEMA`,
`STATE_STORE_TABLE` and `COMPONENT_NAME`.
"""

import asyncio
import logging
import os
import sys

from agentic_eda import connect, console
from agentic_eda.state import StateStore

from .customer import SEEDED

MESSAGES = "messages"  # the table of the messages, named as `app.py` names it

log = logging.getLogger(__name__)


async def seed(store: StateStore) -> None:
    """Anna, then David, each created under a request id of its own and committed once."""
    for customer in SEEDED:
        request = f"seed:customer:{customer.web_account_id}"
        id = await store.create(request)
        if id != customer.customer_id:
            sys.exit(
                f"{customer.full_name} has the id {id}, not {customer.customer_id}: the table "
                f"of customers held another row first, so no replica may start"
            )
        _, version = await store.load(id)
        if version == 0:
            await store.commit(id, customer.model_dump(mode="json"), 0, request)
            log.info("seeded %s as customer %d", customer.full_name, id)
        else:
            log.info("%s is customer %d already", customer.full_name, id)


async def prepare() -> None:
    async with connect.journal(os.environ["COMPONENT_NAME"], created_table=MESSAGES) as journal:
        await seed(journal.state_store)


if __name__ == "__main__":
    console.configure_logging()
    asyncio.run(prepare())
