# Modified from GoogleCloudPlatform/eventarc-samples (eventarc-agentic-workflows/services/log_events, Apache License 2.0) for this repository.
"""The dashboard's server: the page, its static files, the stream of entries, and the history.

Started with
``uvicorn event_dashboard.app:app --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 2``.
The settings are read at start, in the app's lifespan, and a refused setting stops the
process with an error naming it.

Routes:

* ``GET /``: the page, with its Content-Security-Policy.
* ``GET /static/...``: the files of ``event_dashboard/static/`` and nothing else.
* ``GET /stream``: Server-Sent Events. A ``bound`` message first, with the history's bound
  and the server's current instant (``now``, in the form of an entry's ``at``), then the whole
  history in ``(at, step)`` order, then each new entry as it is kept, with a heartbeat comment
  every 15 seconds.
* ``GET /history``: the history as a JSON array, in ``(at, step)`` order.

A request naming a host other than ``localhost``, ``127.0.0.1`` or ``event-dashboard`` is
refused with 400.
"""

import asyncio
import base64
import hashlib
import json
import re
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from agentic_eda import connect, console
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import entries, reader

STATIC = Path(__file__).parent / "static"

# The host names accepted in a request: this machine, and the service's name in a stack.
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "event-dashboard"]

# Seconds between two heartbeat comments on an idle stream.
HEARTBEAT = 15.0


class Tab:
    """One open stream: the new entries not yet sent to it, at most ``bound`` of them.

    A tab too slow to take its entries is closed, and the browser reconnects and receives
    the history again.
    """

    def __init__(self, bound: int) -> None:
        self.bound = bound
        self.waiting: deque[dict] = deque()
        self.closed = False
        self.wake = asyncio.Event()

    def offer(self, entry: dict) -> None:
        if self.closed:
            return
        if len(self.waiting) >= self.bound:
            self.closed = True
            self.waiting.clear()
        else:
            self.waiting.append(entry)
        self.wake.set()


def message(entry: dict) -> str:
    return f"data: {json.dumps(entry)}\n\n"


def content_security_policy(page: str) -> str:
    """The page's Content-Security-Policy: a browser-side backstop to the page's text-only rule.

    Scripts load from the server alone, a string reaches no script sink without a Trusted
    Type, and nothing is framed or embedded. The page's one inline ``<style>`` block is allowed by its hash, so no other
    inline style is.
    """
    styles = re.search(r"<style>(.*?)</style>", page, re.DOTALL)
    style_hash = base64.b64encode(hashlib.sha256(styles.group(1).encode()).digest()).decode()
    return (
        f"default-src 'self'; script-src 'self'; style-src 'self' 'sha256-{style_hash}'; "
        "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
        "require-trusted-types-for 'script'"
    )


def create_app(
    settings: reader.Settings | None = None,
    open_broker: reader.OpenBroker = connect.event_broker,
    heartbeat: float = HEARTBEAT,
) -> Starlette:
    """The dashboard's app. Without ``settings``, they are read from the environment at start.

    While it runs, ``app.state.history`` holds the history and ``app.state.tabs`` the open
    streams.
    """
    tabs: set[Tab] = set()
    policy = content_security_policy((STATIC / "index.html").read_text(encoding="utf-8"))

    def fan_out(entry: dict) -> None:
        for tab in list(tabs):
            tab.offer(entry)
            if tab.closed:
                tabs.discard(tab)

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        chosen = settings or reader.read_settings()
        history = entries.History(chosen.history)
        history.listen(fan_out)
        app.state.history = history
        app.state.tabs = tabs
        handle = entries.handler(chosen.contexts, history)
        async with reader.reading(chosen, handle, open_broker):
            yield

    async def page(request: Request) -> FileResponse:
        return FileResponse(STATIC / "index.html", headers={"Content-Security-Policy": policy})

    async def stream(request: Request) -> StreamingResponse:
        return StreamingResponse(
            sent(request.app.state.history),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    async def sent(history: entries.History) -> AsyncIterator[str]:
        # The tab joins the receivers of new entries before the snapshot is taken, and skips
        # every new entry already in the snapshot, so the history and the live entries meet
        # with no gap and no repeat. The snapshot is in time order, so the newest step in it is
        # its greatest step, not the step of its last entry.
        tab = Tab(history.bound)
        tabs.add(tab)
        try:
            snapshot = history.entries()
            last = max((entry["step"] for entry in snapshot), default=0)
            head = {"bound": history.bound, "now": entries.instant(entries.utc_now())}
            yield f"event: bound\ndata: {json.dumps(head)}\n\n"
            for entry in snapshot:
                yield message(entry)
            while not tab.closed:
                if tab.waiting:
                    entry = tab.waiting.popleft()
                    if entry["step"] > last:
                        yield message(entry)
                    continue
                tab.wake.clear()
                try:
                    await asyncio.wait_for(tab.wake.wait(), heartbeat)
                except TimeoutError:
                    yield ": heartbeat\n\n"
        finally:
            tabs.discard(tab)

    async def history_route(request: Request) -> JSONResponse:
        return JSONResponse(request.app.state.history.entries())

    return Starlette(
        routes=[
            Route("/", page),
            Route("/stream", stream),
            Route("/history", history_route),
            Mount("/static", app=StaticFiles(directory=STATIC), name="static"),
        ],
        middleware=[Middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)],
        lifespan=lifespan,
    )


console.configure_logging()
app = create_app()
