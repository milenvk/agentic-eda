"""Running a broker's delivery loop beside the app that hosts a component.

A component is hosted in a web app, so a delivery loop that stopped would leave a process
that still answers its health check and consumes nothing. The loop therefore never stops
silently: when it ends for any reason other than the host's shutdown, the cause is logged
and the process ends with a failure code. An unknown failure becomes a crash, the case that
at-least-once delivery already handles, and the container's restart policy starts the
component again.
"""

import asyncio
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from .broker import EventBrokerConnection

log = logging.getLogger("EventBroker")


@asynccontextmanager
async def delivering(broker: EventBrokerConnection) -> AsyncIterator[None]:
    """Deliver the broker's subscribed events for as long as the block runs."""
    leaving = False

    def ended(loop: asyncio.Task) -> None:
        if leaving or loop.cancelled():
            return  # the host is shutting down: the loop was asked to stop
        log.critical(
            "the delivery loop stopped, so this process ends and is started again",
            exc_info=loop.exception(),
        )
        _end_the_process()

    loop = asyncio.create_task(broker.run())
    loop.add_done_callback(ended)
    try:
        yield
    finally:
        leaving = True
        loop.cancel()
        with suppress(asyncio.CancelledError):
            await loop


def _end_the_process() -> None:
    """Leave at once with a failure code. Nothing awaits the loop, so nothing else can."""
    logging.shutdown()  # the cause reaches the log before the process is gone
    os._exit(1)
