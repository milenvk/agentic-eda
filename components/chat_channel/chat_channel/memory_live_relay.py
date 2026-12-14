"""In-memory adapter for the LiveRelay, for tests and nothing else."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager


class InMemoryLiveRelay:
    """The relay inside one process, for tests."""

    def __init__(self) -> None:
        self._streams: dict[str, set[asyncio.Queue]] = {}

    async def publish(self, channel_key: str, payload: dict) -> None:
        for queue in self._streams.get(channel_key, ()):
            queue.put_nowait(payload)

    @asynccontextmanager
    async def stream(self, channel_key: str) -> AsyncIterator[AsyncIterator[dict]]:
        queue: asyncio.Queue = asyncio.Queue()
        self._streams.setdefault(channel_key, set()).add(queue)
        try:
            yield signals(queue)
        finally:
            self._streams[channel_key].discard(queue)


async def signals(queue: asyncio.Queue) -> AsyncIterator[dict]:
    while True:
        yield await queue.get()
