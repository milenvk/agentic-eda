"""The delivery loop beside an app: it never stops silently.

A loop that ends for any reason but the host's shutdown ends the process, so the container's
restart policy starts the component again. The last test runs a real server process to its end.
"""

import asyncio
import logging
import subprocess
import sys
from contextlib import asynccontextmanager

import pytest

from agentic_eda import connect, delivery, eda
from agentic_eda.activator import Activator

REVIEW_POSTED = "shop.ReviewPosted"


@eda.event(REVIEW_POSTED)
class ReviewPosted(eda.EventContract):
    text: str


class Broker:
    """A broker whose delivery loop does whatever the test says."""

    def __init__(self, loop) -> None:
        self._loop = loop

    async def publish(self, event_type, source, data, id=None, attributes=None):
        raise AssertionError("nothing is published here")

    async def subscribe(self, event_type, handler) -> None:
        pass

    async def run(self) -> None:
        await self._loop()


@pytest.fixture
def ended(monkeypatch) -> list[str]:
    """Each call of the function that ends the process, recorded in place of the exit."""
    calls: list[str] = []
    monkeypatch.setattr(delivery, "_end_the_process", lambda: calls.append("ended"))
    return calls


async def fails() -> None:
    raise ConnectionError("the broker is gone")


async def returns() -> None:
    return


async def waits() -> None:
    await asyncio.Event().wait()


async def test_a_loop_that_fails_ends_the_process_with_its_cause_logged(ended, caplog):
    with caplog.at_level(logging.CRITICAL, logger="EventBroker"):
        with pytest.raises(ConnectionError):  # leaving the block still awaits the loop
            async with delivery.delivering(Broker(fails)):
                await asyncio.sleep(0.01)

    assert ended == ["ended"]
    assert "the delivery loop stopped" in caplog.text and "the broker is gone" in caplog.text


async def test_a_loop_that_returns_without_being_asked_ends_the_process_too(ended):
    async with delivery.delivering(Broker(returns)):
        await asyncio.sleep(0.01)

    assert ended == ["ended"]


async def test_a_shutdown_stops_the_loop_and_ends_nothing(ended):
    async with delivery.delivering(Broker(waits)):
        await asyncio.sleep(0.01)
    await asyncio.sleep(0)  # the done-callback has run by now

    assert ended == []


async def test_an_activators_loop_is_run_under_the_same_rule(ended, monkeypatch):
    @asynccontextmanager
    async def fake_event_broker(client_name, start="now"):
        yield Broker(fails)

    monkeypatch.setattr(connect, "event_broker", fake_event_broker)

    async def triage(review):
        return None

    activator = Activator(
        triage, consumes=eda.consumes(ReviewPosted), produces=eda.produces(), source="ReviewTriage"
    )
    with pytest.raises(ConnectionError):
        async with activator.running():
            await asyncio.sleep(0.01)

    assert ended == ["ended"]


APP = '''
import asyncio
from contextlib import asynccontextmanager

from starlette.applications import Starlette

from agentic_eda import connect, eda


@eda.event("shop.ReviewPosted")
class ReviewPosted(eda.EventContract):
    text: str


class Broker:
    async def publish(self, event_type, source, data, id=None, attributes=None): ...
    async def subscribe(self, event_type, handler): ...
    async def run(self):
        await asyncio.sleep(0.5)
        raise ConnectionError("the broker is gone")


@asynccontextmanager
async def fake_event_broker(client_name, start="now"):
    yield Broker()


connect.event_broker = fake_event_broker


async def triage(review):
    return None


app = Starlette()
eda.attach(app, triage, consumes=eda.consumes(ReviewPosted), produces=eda.produces(), source="ReviewTriage")
'''


def test_a_served_app_whose_loop_stops_exits_with_a_failure_code(tmp_path):
    """The whole path in a real process: the server would otherwise keep serving, consuming nothing."""
    (tmp_path / "dying_app.py").write_text(APP)
    served = subprocess.run(
        [sys.executable, "-m", "uvicorn", "dying_app:app", "--host", "127.0.0.1", "--port", "8765"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert served.returncode == 1
    assert "the delivery loop stopped" in served.stderr and "the broker is gone" in served.stderr
