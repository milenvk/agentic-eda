"""The chat page's script, run in V8 (`mini-racer`) on a stand-in for the browser (`dom.js`).

The script is the one served: the text between the page's `<script>` tags, with its tables of
markers and marks filled in. It runs whole, so it opens a socket on the stand-in, and a frame
reaches it through that socket's `onmessage`, as in a browser. The test stands in for the
server and the clock: it opens and closes the socket, answers each fetch, lets time pass, and
types in the page's box.
"""

import json
from pathlib import Path

from chat_channel import page
from py_mini_racer import MiniRacer

DOM = (Path(__file__).parent / "dom.js").read_text()
SCRIPT = page.PAGE.split("<script>")[1].split("</script>")[0]


class Page:
    """The page of Anna's account, open in the stand-in."""

    def __init__(self) -> None:
        self._v8 = MiniRacer()
        self._v8.eval(DOM)
        self._v8.eval(SCRIPT)

    def receive(self, frame: dict) -> None:
        """A frame arriving on the page's socket."""
        self._v8.eval(f"arrive({json.dumps(json.dumps(frame))})")

    def logged(self) -> list[list[str]]:
        """The lines written to the console by the page, each as its method and its text."""
        return json.loads(self._v8.eval("JSON.stringify(logged)"))

    def opened(self) -> None:
        """The page's latest socket opens."""
        self._v8.eval("opened()")

    def closed(self) -> None:
        """The page's latest socket closes, by the server or by the page's own `close`."""
        self._v8.eval("closed()")

    def answered(self, status: int, body: dict | None = None) -> None:
        """The oldest fetch not yet answered gets an answer of this status and body."""
        self._v8.eval(f"answered({status}, {json.dumps(body)})")

    def unreachable(self) -> None:
        """The oldest fetch not yet answered gets no answer: the server cannot be reached."""
        self._v8.eval("unreachable()")

    def waited(self, milliseconds: int) -> None:
        """The time passes: every timer due within it runs."""
        self._v8.eval(f"waited({milliseconds})")

    def typed(self, text: str) -> None:
        """A message typed in the page's box and sent with the form."""
        self._v8.eval(f"typed({json.dumps(text)})")

    def connection(self) -> dict:
        """Each socket's address, state and frames sent; the URLs fetched; the delays of the
        timers waiting; whether the line of a reply on its way is visible; the status line; and
        the text in the box."""
        return json.loads(self._v8.eval("connection()"))

    def entries(self) -> list[dict]:
        """The page's list, each element as its tag, class, own text, data attributes and
        children."""
        return json.loads(self._v8.eval("entriesShown()"))


def element(tag: str, class_name: str, text: str = "", *children: dict, **data: str) -> dict:
    """An element as `Page.entries` gives it."""
    return {"tag": tag, "class": class_name, "text": text, "data": data, "children": list(children)}
