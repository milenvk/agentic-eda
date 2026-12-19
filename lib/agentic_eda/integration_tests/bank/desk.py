"""The Transfer desk: it opens a transfer, asks its checks, collects their answers, and clears it.

An agent of plain code, with no model. Its state is the Transfer, created by the request and
written by the desk alone, in the table `transfers`. Each answer recorded on a Transfer is kept
as a CheckResult, a state of its own created with the Transfer in the table `check_results`.

A result also records how its answer was handled, for the integration gate: the replica, the
runs of the activation in this process, the version of the Transfer loaded by the first run,
and the one loaded by the run committing it. The first run of each answer takes
`ANSWER_HANDLING_SECONDS` before it commits, as a model call would take its time, so answers
arriving together load one version of the Transfer and meet at the store.
"""

import asyncio
import os
import socket
from collections import Counter

from agentic_eda import eda
from pydantic import BaseModel

from .events import CHECKS, CheckAnswered, CheckRequested, TransferCleared, TransferRequested

DESK = "TransferDesk"
TRANSFERS = "transfers"
CHECK_RESULTS = "check_results"

REPLICA = socket.gethostname()  # the container's own name, one per replica
HANDLING_SECONDS = float(os.environ.get("ANSWER_HANDLING_SECONDS", "0"))

# The runs of each answer's activation in this process, and the version loaded by its first run.
_runs: Counter[str] = Counter()
_first_loaded: dict[str, int] = {}


class Transfer(BaseModel):
    """A transfer from its request until every check has passed."""

    transfer_id: int
    from_account: str = ""
    to_account: str = ""
    amount: int = 0
    outcomes: dict[str, str] = {}  # the last outcome of each check answered
    cleared: bool = False


class CheckResult(BaseModel):
    """One answer recorded on a transfer, and how it was handled. Never changed once created."""

    transfer_id: int
    check: str
    outcome: str
    replica: str
    runs: int
    first_loaded_version: int
    loaded_version: int


async def desk(request: TransferRequested | CheckAnswered) -> None:
    running = eda.activation()
    transfer: Transfer = running.state
    if isinstance(request, TransferRequested):
        transfer.from_account, transfer.to_account = request.from_account, request.to_account
        transfer.amount = request.amount
        running.answer(*(_asked(transfer, check) for check in CHECKS))
        return
    await _record(transfer, request)
    waiting = [check for check in CHECKS if transfer.outcomes.get(check) != "passed"]
    if transfer.cleared or waiting:
        why = "is cleared already" if transfer.cleared else f"waits for {', '.join(waiting)}"
        running.answer(eda.Nothing(reason=f"transfer {transfer.transfer_id} {why}"))
        return
    transfer.cleared = True
    running.answer(
        TransferCleared(
            transfer_id=transfer.transfer_id,
            from_account=transfer.from_account,
            to_account=transfer.to_account,
            amount=transfer.amount,
        )
    )


def _asked(transfer: Transfer, check: str) -> CheckRequested:
    return CheckRequested(
        transfer_id=transfer.transfer_id,
        check=check,
        from_account=transfer.from_account,
        amount=transfer.amount,
    )


async def _record(transfer: Transfer, answer: CheckAnswered) -> None:
    """Record the answer on the transfer, and keep it as a result created with the transfer."""
    running = eda.activation()
    event_id = running.event.id
    _runs[event_id] += 1
    _first_loaded.setdefault(event_id, running.version)
    if _runs[event_id] == 1:
        await asyncio.sleep(HANDLING_SECONDS)
    transfer.outcomes[answer.check] = answer.outcome
    running.create(
        CheckResult(
            transfer_id=transfer.transfer_id,
            check=answer.check,
            outcome=answer.outcome,
            replica=REPLICA,
            runs=_runs[event_id],
            first_loaded_version=_first_loaded[event_id],
            loaded_version=running.version,
        )
    )


def attach(app) -> None:
    """Attach the desk to the app hosting it."""
    eda.attach(
        app,
        desk,
        consumes=eda.consumes(TransferRequested, CheckAnswered),
        produces=eda.produces(CheckRequested, TransferCleared, eda.Nothing),
        state=eda.state(Transfer, key="transfer_id", created_by=[TransferRequested]),
        created=eda.created(CheckResult, table=CHECK_RESULTS),
        source=DESK,
    )
