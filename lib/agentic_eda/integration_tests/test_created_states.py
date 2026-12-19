"""States created with the aggregate.

The Transfer desk keeps each answer it records as a CheckResult, a state of its own in the
table `check_results`, created with the Transfer in the transaction committing the Transfer:
both, or neither. The three answers of a transfer arrive at once and their activations load
one version, so the store refuses every commit but the first, and each refused run had staged
a result of its own. None of those is in the table: each answer has one result, created by
the commit recording it, under an id generated from the answer's id.

A redelivery creates nothing twice. The answer is put on its topic a second time, byte for
byte, and a later answer of the same check follows it in its lane; once the later one is
recorded, the second delivery has been handled, and it changed nothing.
"""

import pytest
from agentic_eda.kafka_broker import topic_for
from bank.desk import CHECK_RESULTS, TRANSFERS
from bank.events import CHECKS
from conftest import (
    answer,
    answer_at_once,
    cleared_of,
    deliver_again,
    notes_of,
    receipts_of,
    records_of,
    request_transfer,
    results_of,
    transfer_row,
    until,
    until_cleared,
)


@pytest.mark.created
async def test_each_recorded_answer_creates_one_result_in_the_commit_recording_it(broker):
    transfer = await request_transfer(broker)
    answers = await answer_at_once(broker, transfer)
    await until_cleared(transfer)

    results = await results_of(transfer)
    assert sorted(result.check for result in results) == sorted(CHECKS)
    by_check = {result.check: result for result in results}
    for check, answered in answers.items():
        result = by_check[check]
        assert result.request_event_id == f"{answered.id}:0"  # generated from the answer's id
        assert result.version == 1  # created and committed once, and never changed
        # One transaction, two notes: the Transfer's and the result's, each under its table.
        assert await notes_of(answered, TRANSFERS) == [str(transfer.id)]
        assert await notes_of(answered, CHECK_RESULTS) == [str(result.id)]

    # Runs refused at the commit staged results too, and created none of them.
    assert sum(result.runs for result in results) > len(results), [r.state for r in results]


@pytest.mark.created
async def test_an_answer_delivered_twice_creates_nothing_twice(broker):
    transfer = await request_transfer(broker)
    answers = await answer_at_once(broker, transfer)
    await until_cleared(transfer)
    _, version = await transfer_row(transfer)

    twice = answers[CHECKS[0]]
    (record,) = [r for r in await records_of(topic_for(twice.type)) if r.event.id == twice.id]
    await deliver_again(record)
    later = await answer(broker, transfer, CHECKS[0], "passed")

    async def later_recorded():
        return [r for r in await results_of(transfer) if r.request_event_id == f"{later.id}:0"]

    async def both_receipts():
        found = await receipts_of(twice)
        return found if len(found) >= 2 else []

    await until(later_recorded, f"the result of the later answer {later.id}")
    assert len(await until(both_receipts, f"two receipts of the answer {twice.id}")) == 2
    assert [r.request_event_id for r in await results_of(transfer)].count(f"{twice.id}:0") == 1
    assert await notes_of(twice, TRANSFERS) == [str(transfer.id)]
    assert len(await notes_of(twice, CHECK_RESULTS)) == 1
    assert (await transfer_row(transfer))[1] == version + 1  # the later answer's commit alone
    assert len(await cleared_of(transfer)) == 1  # a cleared transfer clears once
