"""A customer at the web chat: the chat channel's HTTP routes, and its socket.

A message is posted under a `client_msg_id` holding the customer's web account, so that no id
generated here is shared by two customers; the chat channel generates the event's id from the
customer and that value. The entries are read back through the chat channel, which reads the
rows written by the Front Desk as plain values, and sends each as a frame of their fields:
`{seq, kind, text}`, a record's `parts` and an `agent` entry's `sent` items, with no event.
"""

import json
import os
import urllib.request
from contextlib import contextmanager
from uuid import uuid4

from websockets.sync.client import connect

CHAT_CHANNEL = os.environ["CHAT_CHANNEL_URL"]


class Chat:
    """One customer's web chat, by the web account."""

    def __init__(self, web_account_id: str) -> None:
        self.account = web_account_id

    def _route(self, method: str, path: str, body=None) -> tuple[int, dict]:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(
            f"{CHAT_CHANNEL}/customers/{self.account}{path}",
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read())

    def post(self, text: str, client_msg_id: str | None = None) -> str:
        """Post a message as the page does; the id of the event published, also the correlation
        id of the workflow started by it."""
        sent = {"client_msg_id": client_msg_id or self.new_id(), "text": text}
        status, posted = self._route("POST", "/messages", sent)
        assert status == 202, (status, posted)
        return posted["id"]

    def new_id(self) -> str:
        return f"{self.account}-{uuid4().hex[:12]}"

    def messages(self, last: int = 50) -> list[dict]:
        """The entries of the customer's latest stored rows, ordered by `seq`, each in the
        frame's shape."""
        _, read = self._route("GET", f"/messages?last={last}")
        return read["messages"]

    @contextmanager
    def socket(self):
        """The customer's socket, open while the context lasts: the frames of the entries out,
        and `{client_msg_id, text}` in."""
        address = CHAT_CHANNEL.replace("http://", "ws://", 1)
        with connect(f"{address}/ws/chat?web_account_id={self.account}") as opened:
            yield Socket(self, opened)


class Socket:
    def __init__(self, chat: Chat, connection) -> None:
        self._chat, self._connection = chat, connection

    def send(self, text: str, client_msg_id: str | None = None) -> str:
        """Send a message as a frame; the frame's `client_msg_id`."""
        sent = client_msg_id or self._chat.new_id()
        self._connection.send(json.dumps({"client_msg_id": sent, "text": text}))
        return sent

    def frame(self, seconds: float) -> dict:
        """The next frame, waited for at most the seconds given; `TimeoutError` past them."""
        return json.loads(self._connection.recv(timeout=seconds))
