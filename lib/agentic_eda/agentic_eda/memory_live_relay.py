"""In-memory adapter for the LiveRelay, for tests and nothing else."""

import asyncio
from collections.abc import AsyncIterator


class InMemoryLiveRelay:
    """The relay inside one process, for tests."""

    def __init__(self) -> None:
        self._streams: dict[str, set[asyncio.Queue]] = {}

    async def publish(self, channel_key: str, payload: dict) -> None:
        for queue in self._streams.get(channel_key, ()):
            queue.put_nowait(payload)

    async def stream(self, channel_key: str) -> AsyncIterator[dict]:
        queue: asyncio.Queue = asyncio.Queue()
        self._streams.setdefault(channel_key, set()).add(queue)
        try:
            while True:
                yield await queue.get()
        finally:
            self._streams[channel_key].discard(queue)
