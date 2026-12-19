"""A commit refused as stale, and run again, across two replicas of one component.

The Transfer desk runs as two replicas in one consumer group, and each replica reads its own
partitions of the `checks` topic. The test takes a transfer whose three checks span every
partition of the topic, so its answers reach both replicas, and answers them at once. Every
activation loads the same version of the Transfer, and the first commit refuses the others
on both replicas. A refused activation runs again on the committed Transfer.

Each result records how its answer was handled: by which replica, in how many runs, the
version loaded by its first run, and the version loaded by the run committing it. A refused
result's first version was moved by one commit, the one of the result loading that version,
and the test requires that commit to be the other replica's.
"""

import pytest
from agentic_eda.kafka_broker import topic_for
from bank.desk import TRANSFERS
from bank.events import CHECKS
from conftest import (
    answer_at_once,
    notes_of,
    partitions_of,
    request_transfer,
    results_of,
    transfer_row,
    until_cleared,
)

TRIES = 12  # transfers requested, at most, to find one whose checks span every partition


@pytest.mark.refused
async def test_a_commit_of_one_replica_refuses_the_other_s_and_its_activation_runs_again(broker):
    transfer = None
    for _ in range(TRIES):
        requested = await request_transfer(broker)
        every = await partitions_of(topic_for(next(iter(requested.requests.values())).event.type))
        if {r.partition for r in requested.requests.values()} == every:
            transfer = requested
            break
    assert transfer is not None, f"no transfer in {TRIES} had its checks on every partition"

    answers = await answer_at_once(broker, transfer)
    await until_cleared(transfer)

    results = await results_of(transfer)
    handled = [r.state for r in results]
    assert len({r.replica for r in results}) == 2, handled  # the answers reached both replicas
    committed_at = {r.loaded_version: r for r in results}
    refused = [r for r in results if r.runs > 1]
    assert refused, handled
    across = [r for r in refused if committed_at[r.first_loaded_version].replica != r.replica]
    assert across, handled  # a commit of one replica refused the other's

    # Each refused activation ran again on the committed Transfer, and nothing was lost.
    assert sorted(committed_at) == list(range(1, len(CHECKS) + 1))
    for result in refused:
        assert result.loaded_version > result.first_loaded_version
    state, version = await transfer_row(transfer)
    assert state["outcomes"] == dict.fromkeys(CHECKS, "passed") and state["cleared"] is True
    assert version == 1 + len(CHECKS)
    for answered in answers.values():
        assert await notes_of(answered, TRANSFERS) == [str(transfer.id)]
