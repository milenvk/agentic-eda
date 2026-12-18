"""The entry point in a real process: `docker compose stop` sends SIGTERM, and the broker drains.

The configured broker is replaced by a fake one before the module runs, so no Kafka is needed.
"""

import signal
import subprocess
import sys

ENTRY_POINT = """
import asyncio
import runpy
from contextlib import asynccontextmanager

from agentic_eda import connect


class Broker:
    async def subscribe(self, event_type, handler):
        pass

    async def run(self):
        try:
            print("waiting", flush=True)
            await asyncio.Event().wait()
        finally:
            print("drained", flush=True)


@asynccontextmanager
async def fake_event_broker(client_name, start="now"):
    yield Broker()


connect.event_broker = fake_event_broker
runpy.run_module("planner_minimal", run_name="__main__")
"""


def test_sigterm_drains_the_broker_and_the_process_exits_with_0():
    process = subprocess.Popen(
        [sys.executable, "-c", ENTRY_POINT],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert process.stdout.readline() == "waiting\n", process.stderr.read()
    process.send_signal(signal.SIGTERM)
    out, err = process.communicate(timeout=30)

    assert process.returncode == 0, err
    assert out == "drained\n"
