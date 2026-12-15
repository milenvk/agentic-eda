"""A browser's WebSocket on the app, driven through ASGI in the test's own event loop, so the
socket, the relay and the broker share one loop."""

import asyncio
import json
from urllib.parse import urlencode

from chat_channel import app as served


class Socket:
    """A browser's WebSocket on the app, driven through ASGI in the test's own event loop."""

    def __init__(self, web_account_id: str) -> None:
        self._query = urlencode({"web_account_id": web_account_id})
        self._to_app: asyncio.Queue = asyncio.Queue()
        self._from_app: asyncio.Queue = asyncio.Queue()
        self._serving: asyncio.Task | None = None

    async def __aenter__(self) -> "Socket":
        scope = {
            "type": "websocket",
            "asgi": {"version": "3.0"},
            "scheme": "ws",
            "path": "/ws/chat",
            "raw_path": b"/ws/chat",
            "root_path": "",
            "query_string": self._query.encode(),
            "headers": [],
            "subprotocols": [],
            "client": ("browser", 50000),
            "server": ("chat-channel", 8000),
        }
        self._to_app.put_nowait({"type": "websocket.connect"})
        self._serving = asyncio.create_task(served.app(scope, self._to_app.get, self._from_app.put))
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        self._to_app.put_nowait({"type": "websocket.disconnect", "code": 1000})
        await asyncio.wait_for(self._serving, timeout=5)

    async def received(self) -> dict:
        """The next ASGI message from the app: the accept, a frame, or the close."""
        return await asyncio.wait_for(self._from_app.get(), timeout=5)

    async def frame(self) -> dict:
        message = await self.received()
        assert message["type"] == "websocket.send", message
        return json.loads(message["text"])

    async def closed(self) -> dict:
        """The close message, after any frame sent before it."""
        while (message := await self.received())["type"] != "websocket.close":
            pass
        return message

    def send(self, value: dict) -> None:
        self.send_text(json.dumps(value))

    def send_text(self, text: str) -> None:
        self._to_app.put_nowait({"type": "websocket.receive", "text": text})

    def nothing_more(self) -> bool:
        return self._from_app.empty()


async def settle() -> None:
    """Let every task of the loop run until each one waits."""
    for _ in range(20):
        await asyncio.sleep(0)


async def frames_of(relay, *seqs: int) -> list[dict]:
    """The frames reaching Anna's socket for the `seq`s signalled on the relay, in that order."""
    async with Socket("anna") as socket:
        assert (await socket.received())["type"] == "websocket.accept"
        for seq in seqs:
            await relay.publish("chat:1", {"seq": seq})
        await settle()
        frames = []
        while not socket.nothing_more():
            frames.append(await socket.frame())
    return frames
