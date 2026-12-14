"""The routes, the stream, and the history, on an in-memory broker.

Each test drives the app over ASGI directly, so an endless stream is read message by
message and closed by a disconnect. The last test serves the app with uvicorn on a socket.
"""

import asyncio
import base64
import hashlib
import json
import re
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import pytest
import uvicorn
from agentic_eda import reports
from agentic_eda.memory_broker import InMemoryBroker

from event_dashboard.app import create_app
from event_dashboard.reader import Settings


class Dashboard:
    """An app with its lifespan running, on an in-memory broker."""

    def __init__(self, bound=5000, heartbeat=15.0):
        self.broker = InMemoryBroker()

        @asynccontextmanager
        async def open_broker(client_name, start="beginning"):
            yield self.broker

        self.app = create_app(Settings(("planning", "booking"), bound), open_broker, heartbeat)

    async def publish(self, event_type="booking.TripRequested", source="RequestTripScript", time=None):
        attributes = None if time is None else {"time": time}
        published = await self.broker.publish(event_type, source, {"destination": "Lisbon"}, attributes=attributes)  # fmt: skip
        await asyncio.wait_for(self.broker.settled(), 5)
        return published

    async def report(self, received, receiver="BookingAgent"):
        report = reports.received(received, receiver, "booking-agent-1")
        await self.broker.publish(
            report.type,
            report.source,
            report.data,
            id=report.id,
            attributes=report.model_dump(mode="json", exclude={"id", "type", "source", "data", "specversion"}),  # fmt: skip
        )
        await asyncio.wait_for(self.broker.settled(), 5)


@pytest.fixture
async def dashboard():
    made = Dashboard()
    async with made.app.router.lifespan_context(made.app):
        yield made


def scope(path, host=b"localhost"):
    return {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},  # as uvicorn's HTTP scope
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [(b"host", host)],
        "client": ("127.0.0.1", 50000),
        "server": ("localhost", 80),
    }


async def get(app, path, host=b"localhost"):
    """A whole response: its status, its headers, and its body."""
    sent = []
    requested = False

    async def receive():
        # The request, then nothing: a client waiting for its response, as over uvicorn.
        nonlocal requested
        if not requested:
            requested = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await asyncio.Event().wait()

    async def send(message):
        sent.append(message)

    await app(scope(path, host), receive, send)
    start = sent[0]
    body = b"".join(message.get("body", b"") for message in sent[1:])
    return start["status"], dict(start["headers"]), body


class Stream:
    """An open ``GET /stream``, read one Server-Sent Events message at a time."""

    def __init__(self, app):
        self.disconnected = asyncio.Event()
        self.chunks: asyncio.Queue = asyncio.Queue()
        self.buffer = ""
        self.headers = None
        self.ended = False
        self.flowing = asyncio.Event()
        self.flowing.set()
        self.task = asyncio.create_task(app(scope("/stream"), self._receive, self._send))

    async def _receive(self):
        if not hasattr(self, "_requested"):
            self._requested = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await self.disconnected.wait()
        return {"type": "http.disconnect"}

    async def _send(self, message):
        if message["type"] == "http.response.start":
            self.headers = dict(message["headers"])
            return
        await self.flowing.wait()  # a paused reader holds the server's send, as a slow tab does
        await self.chunks.put(message)

    async def next(self, timeout=5.0):
        """The next message, as its raw text without the closing blank line, or None at the end."""
        while "\n\n" not in self.buffer:
            if self.ended:
                return None
            chunk = await asyncio.wait_for(self.chunks.get(), timeout)
            self.buffer += chunk.get("body", b"").decode()
            if not chunk.get("more_body", False):
                self.ended = True
        text, self.buffer = self.buffer.split("\n\n", 1)
        return text

    async def entry(self):
        text = await self.next()
        assert text.startswith("data: "), text
        assert "\n" not in text, "an entry is one data field"
        return json.loads(text.removeprefix("data: "))

    async def close(self):
        self.disconnected.set()
        await asyncio.wait_for(self.task, 5)


async def test_the_page_is_served_at_the_root(dashboard):
    status, headers, body = await get(dashboard.app, "/")

    assert status == 200
    assert headers[b"content-type"].startswith(b"text/html")
    assert b"<!DOCTYPE html>" in body


@pytest.mark.parametrize("path", ["/static/draw.js", "/static/graph.js", "/static/vendor/d3.v7.min.js"])  # fmt: skip
async def test_the_static_files_are_served(dashboard, path):
    status, headers, body = await get(dashboard.app, path)

    assert status == 200
    assert body
    # A module script loads only with a JavaScript media type.
    assert headers[b"content-type"].startswith(b"text/javascript")


@pytest.mark.parametrize(
    "path",
    [
        "/app.py",
        "/static/app.py",
        "/static/../app.py",
        "/static/%2e%2e/app.py",
        "/static/../../pyproject.toml",
        "/Dockerfile",
        "/pyproject.toml",
        "/static/../reader.py",
        "/event_dashboard/app.py",
    ],
)
async def test_no_route_serves_the_servers_own_source(dashboard, path):
    status, _, body = await get(dashboard.app, path)

    assert status == 404
    assert b"import" not in body


async def test_the_stream_opens_with_its_bound_then_sends_the_history_and_the_live_entries(dashboard):
    first = await dashboard.publish()
    await dashboard.report(first)
    stream = Stream(dashboard.app)

    assert (await stream.next()).startswith("event: bound\ndata: {")
    assert stream.headers[b"content-type"].startswith(b"text/event-stream")
    history = [await stream.entry(), await stream.entry()]
    assert [(entry["step"], entry["kind"]) for entry in history] == [(1, "published"), (2, "received")]  # fmt: skip

    later = await dashboard.publish("planning.PlanRequested", "BookingAgent")
    live = await stream.entry()
    assert (live["step"], live["event"]["id"]) == (3, later.id)
    await stream.close()


async def test_the_bound_message_carries_the_servers_current_instant_in_the_form_of_at(dashboard):
    before = datetime.now(timezone.utc)
    stream = Stream(dashboard.app)
    text = await stream.next()
    after = datetime.now(timezone.utc)

    name, data = text.split("\n")
    assert name == "event: bound"
    head = json.loads(data.removeprefix("data: "))
    assert set(head) == {"bound", "now"}
    assert head["bound"] == 5000
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z", head["now"])
    assert before <= datetime.fromisoformat(head["now"]) <= after
    await stream.close()


@pytest.mark.parametrize("made", ["after the snapshot", "before the snapshot"])
async def test_the_history_and_the_live_entries_meet_with_no_gap_and_no_repeat(dashboard, made):
    for _ in range(3):
        await dashboard.publish()
    history = dashboard.app.state.history
    snapshot_of = history.entries
    calls = []

    def entries_with_one_made_at_the_snapshot():
        # An entry made at the exact point between the subscription and the snapshot, or
        # right after the snapshot, before the stream sends anything. Its `at` is older than
        # every other entry's, so an entry made before the snapshot is first in it, and the
        # snapshot's last entry is not its greatest step.
        calls.append(1)
        if len(calls) > 1:
            return snapshot_of()
        if made == "before the snapshot":
            history.add(made_now)
            return snapshot_of()
        snapshot = snapshot_of()
        history.add(made_now)
        return snapshot

    made_now = {
        "at": "2000-01-01T00:00:00.000000Z",
        "kind": "published",
        "event": {"id": "made-at-the-snapshot"},
    }
    history.entries = entries_with_one_made_at_the_snapshot
    stream = Stream(dashboard.app)
    await stream.next()  # bound
    for _ in range(3):
        await dashboard.publish()

    steps = [(await stream.entry())["step"] for _ in range(7)]

    assert sorted(steps) == list(range(1, 8))  # each exactly once, the snapshot in time order
    assert calls == [1]
    with pytest.raises(TimeoutError):
        await stream.next(timeout=0.2)  # and nothing more
    await stream.close()


async def test_every_stream_receives_the_same_steps(dashboard):
    await dashboard.publish()
    one, two = Stream(dashboard.app), Stream(dashboard.app)
    await dashboard.publish()

    for stream in (one, two):
        await stream.next()
        assert [(await stream.entry())["step"] for _ in range(2)] == [1, 2]
        await stream.close()


async def test_an_idle_stream_carries_a_heartbeat():
    made = Dashboard(heartbeat=0.05)
    async with made.app.router.lifespan_context(made.app):
        stream = Stream(made.app)
        await stream.next()  # bound

        assert await stream.next() == ": heartbeat"
        await stream.close()


async def test_a_tab_too_slow_to_take_its_entries_has_its_stream_closed():
    made = Dashboard(bound=3)

    async def publish():
        await made.broker.publish("booking.TripRequested", "RequestTripScript", {})
        await asyncio.wait_for(made.broker.settled(), 5)
        for _ in range(5):
            await asyncio.sleep(0)  # the stream takes what it can

    async with made.app.router.lifespan_context(made.app):
        stream = Stream(made.app)
        assert json.loads((await stream.next()).removeprefix("event: bound\ndata: "))["bound"] == 3
        [tab] = made.app.state.tabs
        stream.flowing.clear()  # the tab takes nothing more

        await publish()  # held in the send
        assert len(tab.waiting) == 0
        for _ in range(3):
            await publish()

        # Its queue holds the bound, and its stream stays open.
        assert len(tab.waiting) == 3
        assert not tab.closed
        assert not stream.task.done()

        await publish()  # the next one closes it
        assert tab.closed
        assert made.app.state.tabs == set()
        stream.flowing.set()

        taken = []
        while (text := await stream.next()) is not None:
            taken.append(json.loads(text.removeprefix("data: "))["step"])
        await asyncio.wait_for(stream.task, 5)  # the stream is closed
        assert taken == [1]  # the entry held in the send, and nothing after it

        # A reconnection receives the history again, bounded.
        again = Stream(made.app)
        await again.next()
        assert [(await again.entry())["step"] for _ in range(3)] == [3, 4, 5]
        await again.close()


async def test_the_page_carries_its_content_security_policy(dashboard):
    status, headers, body = await get(dashboard.app, "/")
    policy = headers[b"content-security-policy"].decode()

    assert status == 200
    for directive in [
        "default-src 'self'",
        "script-src 'self'",
        "object-src 'none'",
        "base-uri 'none'",
        "frame-ancestors 'none'",
        "require-trusted-types-for 'script'",
    ]:
        assert directive in policy
    # The one inline style block is allowed by its hash, and no inline style by a keyword.
    assert "'unsafe-inline'" not in policy
    styles = re.search(rb"<style>(.*?)</style>", body, re.DOTALL).group(1)
    assert f"style-src 'self' 'sha256-{base64.b64encode(hashlib.sha256(styles).digest()).decode()}'" in policy
    assert b" style=" not in body


@pytest.mark.parametrize("host", [b"localhost", b"127.0.0.1", b"event-dashboard", b"localhost:8088"])
async def test_the_dashboards_own_hosts_are_served(dashboard, host):
    status, _, _ = await get(dashboard.app, "/history", host)

    assert status == 200


@pytest.mark.parametrize("path", ["/", "/history", "/stream", "/static/draw.js"])
async def test_another_host_is_refused(dashboard, path):
    status, _, _ = await get(dashboard.app, path, b"evil.example")

    assert status == 400


async def test_non_finite_numbers_reach_the_history_as_null(dashboard):
    published = await dashboard.broker.publish(
        "booking.TripRequested", "RequestTripScript", {"price": float("nan"), "limit": float("inf")}
    )
    await asyncio.wait_for(dashboard.broker.settled(), 5)
    await dashboard.report(published)

    status, _, body = await get(dashboard.app, "/history")

    assert status == 200
    history = json.loads(body, parse_constant=lambda name: pytest.fail(f"{name} in the JSON"))
    assert history[0]["event"]["data"] == {"price": None, "limit": None}
    assert history[1]["event"]["data"] == {"price": None, "limit": None}


async def test_the_history_route_returns_the_entries_in_time_order(dashboard):
    first = await dashboard.publish()
    await dashboard.report(first)
    await dashboard.publish("planning.PlanProposed", "Planner")

    status, headers, body = await get(dashboard.app, "/history")

    assert status == 200
    assert headers[b"content-type"] == b"application/json"
    history = json.loads(body)
    assert [entry["step"] for entry in history] == [1, 2, 3]
    assert [entry["kind"] for entry in history] == ["published", "received", "published"]
    assert history[1]["causationid"] == first.id == history[0]["event"]["id"]


async def test_the_history_and_the_stream_come_in_time_order_and_live_entries_as_they_arrive(dashboard):  # fmt: skip
    # A replay reads each topic on its own, so entries arrive out of time order.
    await dashboard.publish("booking.TripCreated", time="2026-08-16T10:15:03+00:00")
    await dashboard.publish("booking.TripRequested", time="2026-08-16T10:15:01+00:00")
    await dashboard.publish("planning.PlanRequested", time="2026-08-16T10:15:02+00:00")

    _, _, body = await get(dashboard.app, "/history")
    history = json.loads(body)
    assert [(entry["step"], entry["at"]) for entry in history] == [
        (2, "2026-08-16T10:15:01.000000Z"),
        (3, "2026-08-16T10:15:02.000000Z"),
        (1, "2026-08-16T10:15:03.000000Z"),
    ]

    stream = Stream(dashboard.app)
    await stream.next()  # bound
    assert [(await stream.entry())["step"] for _ in range(3)] == [2, 3, 1]
    # A live entry goes out as it arrives, however old its time: the page puts it in its place.
    await dashboard.publish("booking.ProposalReady", time="2026-08-16T10:15:00+00:00")
    live = await stream.entry()
    assert (live["step"], live["at"]) == (4, "2026-08-16T10:15:00.000000Z")
    await stream.close()


async def test_an_entry_too_old_for_a_full_history_is_neither_kept_nor_sent():
    made = Dashboard(bound=2)
    async with made.app.router.lifespan_context(made.app):
        await made.publish(time="2026-08-16T10:15:02+00:00")
        await made.publish(time="2026-08-16T10:15:03+00:00")
        stream = Stream(made.app)
        await stream.next()  # bound
        assert [(await stream.entry())["step"] for _ in range(2)] == [1, 2]

        await made.publish(time="2026-08-16T10:15:01+00:00")  # older than both
        with pytest.raises(TimeoutError):
            await stream.next(timeout=0.2)
        await made.publish(time="2026-08-16T10:15:04+00:00")

        assert (await stream.entry())["step"] == 3  # no gap: the old entry took no step
        _, _, body = await get(made.app, "/history")
        assert [entry["step"] for entry in json.loads(body)] == [2, 3]
        await stream.close()


async def test_a_refused_setting_stops_the_start(monkeypatch):
    monkeypatch.delenv("DASHBOARD_CONTEXTS", raising=False)
    app = create_app()

    with pytest.raises(ValueError, match="DASHBOARD_CONTEXTS"):
        async with app.router.lifespan_context(app):
            pass


async def test_uvicorn_serves_the_page_and_the_stream_on_a_socket():
    made = Dashboard()
    config = uvicorn.Config(made.app, host="127.0.0.1", port=0, log_level="warning", timeout_graceful_shutdown=2)  # fmt: skip
    server = uvicorn.Server(config)
    serving = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]

    async def request(path):
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(f"GET {path} HTTP/1.1\r\nHost: localhost\r\n\r\n".encode())
        await writer.drain()
        return reader, writer

    reader, writer = await request("/")
    head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
    assert head.startswith(b"HTTP/1.1 200")
    writer.close()

    first = await made.publish()
    reader, writer = await request("/stream")
    received = b""
    while first.id.encode() not in received:
        received += await asyncio.wait_for(reader.read(65536), 5)
    assert b"event: bound" in received
    writer.close()

    server.should_exit = True
    await asyncio.wait_for(serving, 10)
