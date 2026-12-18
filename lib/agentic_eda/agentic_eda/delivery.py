"""Running a broker's delivery loop, beside the app hosting a component or as a whole process.

In a component hosted in a web app, a delivery loop that stopped would leave a process
that still answers its health check and consumes nothing. The loop therefore never stops
silently: when it ends for any reason other than the host's shutdown, the cause is logged
and the process ends with a failure code. An unknown failure becomes a crash, the case that
at-least-once delivery already handles, and the container's restart policy starts the
component again.

A component with a plain entry point, and no web app around it, is run by ``run``: SIGTERM,
the signal of ``docker compose stop``, cancels its main coroutine, as the web server's
shutdown cancels the loop beside an app, so the loop drains before the process leaves.
"""

import asyncio
import logging
import os
import signal
from collections.abc import AsyncIterator, Coroutine
from contextlib import asynccontextmanager, suppress
from typing import Any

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


def run(main: Coroutine[Any, Any, None]) -> None:
    """Run a plain entry point's main coroutine, as ``asyncio.run`` does, until it returns or
    SIGTERM cancels it. Cancelled by SIGTERM, it drains, and the process ends with exit code 0
    once the drain is done; a second SIGTERM leaves the drain to run. Ctrl-C is left to
    ``asyncio.run``, which cancels the coroutine too, and cuts a drain short."""
    asyncio.run(_stopped_by_sigterm(main))


async def _stopped_by_sigterm(main: Coroutine[Any, Any, None]) -> None:
    task = asyncio.create_task(main)
    terminated = False

    def terminate() -> None:
        nonlocal terminated
        if not terminated:  # a second SIGTERM leaves the drain to run
            terminated = True
            task.cancel()

    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, terminate)
    try:
        await task
    except asyncio.CancelledError:
        if not terminated or asyncio.current_task().cancelling():
            raise  # a cancellation not started by SIGTERM, Ctrl-C among them
