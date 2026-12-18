"""The delivery loop beside an app: it never stops silently. A plain entry point: SIGTERM drains.

A loop that ends for any reason but the host's shutdown ends the process, so the container's
restart policy starts the component again. The served app's test runs a real server process to
its end, and the plain entry point's tests run a real process and signal it.
"""

import asyncio
import logging
import signal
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


APP = """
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
"""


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


PLAIN_ENTRY_POINT = """
import asyncio

from agentic_eda import delivery


async def main():
    try:
        print("waiting", flush=True)
        await asyncio.Event().wait()
    finally:
{drain}


delivery.run(main())
"""
DRAINS = PLAIN_ENTRY_POINT.format(drain='        print("drained", flush=True)')
DRAINS_SLOWLY = PLAIN_ENTRY_POINT.format(
    drain="""\
        print("draining", flush=True)
        await asyncio.sleep(2)
        print("drained", flush=True)"""
)
FAILS_TO_DRAIN = PLAIN_ENTRY_POINT.format(drain='        raise RuntimeError("the commit failed")')


def signalled(script: str, *signums: int) -> subprocess.CompletedProcess:
    """Run the script in a process of its own and send it each signal in turn, each once the
    process has printed its next line. The result holds the process's whole output."""
    process = subprocess.Popen(
        [sys.executable, "-c", script], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    printed = ""
    for signum in signums:
        line = process.stdout.readline()
        assert line, process.stderr.read()
        printed += line
        process.send_signal(signum)
    out, err = process.communicate(timeout=30)
    return subprocess.CompletedProcess(process.args, process.returncode, printed + out, err)


def test_sigterm_cancels_a_plain_entry_points_main_which_drains_and_exits_with_0():
    """SIGTERM is the signal of `docker compose stop`: the main coroutine is cancelled, as
    uvicorn's shutdown cancels a served app's loop, and a stop is no failure."""
    ended = signalled(DRAINS, signal.SIGTERM)

    assert ended.returncode == 0, ended.stderr
    assert ended.stdout == "waiting\ndrained\n"


def test_sigint_is_left_to_asyncio_run_which_cancels_the_main_too_and_ends_interrupted():
    ended = signalled(DRAINS, signal.SIGINT)

    assert ended.returncode == -signal.SIGINT
    assert ended.stdout == "waiting\ndrained\n"
    assert "KeyboardInterrupt" in ended.stderr


def test_a_second_sigterm_leaves_the_drain_to_finish():
    ended = signalled(DRAINS_SLOWLY, signal.SIGTERM, signal.SIGTERM)

    assert ended.returncode == 0, ended.stderr
    assert ended.stdout == "waiting\ndraining\ndrained\n"


def test_ctrl_c_during_the_drain_cuts_it_short_and_ends_interrupted_not_with_0():
    ended = signalled(DRAINS_SLOWLY, signal.SIGTERM, signal.SIGINT)

    assert ended.returncode == -signal.SIGINT
    assert ended.stdout == "waiting\ndraining\n"
    assert "KeyboardInterrupt" in ended.stderr


def test_a_drain_that_fails_after_sigterm_ends_with_a_failure_code():
    ended = signalled(FAILS_TO_DRAIN, signal.SIGTERM)

    assert ended.returncode == 1
    assert "RuntimeError: the commit failed" in ended.stderr
