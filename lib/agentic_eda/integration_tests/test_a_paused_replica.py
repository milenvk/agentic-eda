"""A replica paused past its session timeout in the middle of an activation, beside another.

Two checks of a transfer are answered and recorded, then the third, which clears the transfer.
Its receipt names the replica receiving it, and the script pauses that replica while the
activation waits before its commit. The group gives the paused replica's partitions to the
other replica, which receives the answer again, records it, and clears the transfer. Back from
its pause, the first replica finishes its activation, and the store refuses its commit, since
the Transfer's version has moved. The activation runs again on the committed Transfer, finds
the answer handled, and states nothing: two replicas handled the answer, and one result and one
TransferCleared follow from it. The replica then returns to the group and consumes again.

The refusal and the rerun ending at the handled check leave no record of their own, so the
script requires both lines in the paused replica's log; the tests require the records.
"""

import json
from pathlib import Path

import pytest
from agentic_eda.kafka_broker import topic_for
from bank.desk import CHECK_RESULTS, TRANSFERS
from bank.events import CHECK_ANSWERED, CHECKS
from conftest import (
    Transfer,
    answer,
    answer_at_once,
    cleared_of,
    notes_of,
    receipts_of,
    records_of,
    request_transfer,
    request_transfer_on_every_partition,
    results_of,
    transfer_row,
    until,
    until_cleared,
)

LEFT_FOR_THE_NEXT_PHASES = Path("/state/paused.json")
# Read by the script: the replica to pause, and the answer of the rerun awaited by the script.
PAUSED_REPLICA = Path("/state/paused_replica")
PAUSED_ANSWER = Path("/state/paused_answer")

*FIRST, LAST = CHECKS


def left() -> dict:
    return json.loads(LEFT_FOR_THE_NEXT_PHASES.read_text())


async def results_of_answer(transfer_id: int, answer_id: str) -> list:
    transfer = Transfer(transfer_id, "", {})
    return [r for r in await results_of(transfer) if r.request_event_id == f"{answer_id}:0"]


@pytest.mark.before_the_pause
async def test_the_last_answer_of_a_transfer_reaches_a_replica(broker):
    transfer = await request_transfer(broker)
    for check in FIRST:
        await answer(broker, transfer, check, "passed")

    async def first_recorded():
        found = await results_of(transfer)
        return found if len(found) == len(FIRST) else []

    await until(first_recorded, f"the results of {FIRST} of transfer {transfer.id}")
    last = await answer(broker, transfer, LAST, "passed")
    (receipt, *_) = await until(lambda: receipts_of(last), f"the receipt of the answer {last.id}")
    state = {"transfer_id": transfer.id, "answer_id": last.id, "replica": receipt["replica"]}
    LEFT_FOR_THE_NEXT_PHASES.write_text(json.dumps(state))
    PAUSED_REPLICA.write_text(receipt["replica"])
    PAUSED_ANSWER.write_text(last.id)


@pytest.mark.while_paused
async def test_the_other_replica_records_the_answer_while_the_first_is_paused():
    paused = left()
    found = await until(
        lambda: results_of_answer(paused["transfer_id"], paused["answer_id"]),
        f"the result of the answer {paused['answer_id']}",
    )
    # Recorded by the paused replica, the answer was committed before the pause.
    assert [r.replica for r in found] != [paused["replica"]], [r.state for r in found]


@pytest.mark.after_the_pause
async def test_the_paused_replica_s_activation_commits_nothing_and_states_nothing():
    paused = left()
    transfer = Transfer(paused["transfer_id"], "", {})
    (answered,) = [
        r.event
        for r in await records_of(topic_for(CHECK_ANSWERED))
        if r.event.id == paused["answer_id"]
    ]

    (result,) = await results_of_answer(transfer.id, answered.id)
    assert result.replica != paused["replica"]
    assert {r["replica"] for r in await receipts_of(answered)} == {paused["replica"], result.replica}  # fmt: skip
    assert await notes_of(answered, TRANSFERS) == [str(transfer.id)]
    assert await notes_of(answered, CHECK_RESULTS) == [str(result.id)]
    state, version = await transfer_row(transfer)
    assert state["cleared"] is True
    assert version == 1 + len(CHECKS)  # the refused commit is not counted
    assert len(await cleared_of(transfer)) == 1  # two replicas handled the answer, one cleared it


@pytest.mark.after_the_pause
async def test_the_paused_replica_consumes_again(broker):
    paused = left()
    transfer = await request_transfer_on_every_partition(broker)
    await answer_at_once(broker, transfer)
    await until_cleared(transfer)
    assert paused["replica"] in {r.replica for r in await results_of(transfer)}
