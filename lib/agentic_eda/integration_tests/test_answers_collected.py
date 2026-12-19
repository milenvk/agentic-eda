"""Several answers collected on one state.

A transfer asks three checks, and their three answers arrive at once. Each answer carries the
key of its own check, so each has a lane of its own, and their activations run side by side on
one Transfer. The Transfer records every answer once, whatever the order of their commits,
and the activation recording the last of the three clears it: one TransferCleared, caused by
that answer.
"""

import pytest
from bank.desk import TRANSFERS
from bank.events import CHECKS
from conftest import (
    answer_at_once,
    cleared_of,
    notes_of,
    request_transfer,
    results_of,
    transfer_row,
    until_cleared,
)


@pytest.mark.collected
async def test_the_answers_of_a_transfer_are_collected_on_it_and_the_last_clears_it(broker):
    transfer = await request_transfer(broker)
    answers = await answer_at_once(broker, transfer)
    await until_cleared(transfer)

    state, version = await transfer_row(transfer)
    assert state["outcomes"] == dict.fromkeys(CHECKS, "passed")
    assert state["cleared"] is True
    # The request's commit, then one commit for each answer: a refused commit is not counted.
    assert version == 1 + len(CHECKS)
    for answer in answers.values():
        assert await notes_of(answer, TRANSFERS) == [str(transfer.id)], answer.data

    # The answer committed last found the three outcomes, and cleared the transfer once.
    last = (await results_of(transfer))[-1]
    (cleared,) = await cleared_of(transfer)
    assert last.request_event_id == f"{cleared.causationid}:0"
    assert cleared.subject == str(transfer.id)
    assert cleared.correlationid == transfer.correlation_id
