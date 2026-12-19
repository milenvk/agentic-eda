"""A key of two fields.

A check's request and its answers declare their order by two fields, the transfer and the
check, so the key of each is the JSON array of the two values, and that text is the record's
key on Kafka. The events of one key are kept on one partition in publish order and handled
one at a time, in that order; the keys of one transfer differ by their check, so its checks
are handled side by side.

The balance check is answered twice, held and then passed, one right after the other, beside
the answers of the other two checks. The held answer is recorded first, and the passed one is
not loaded until the held one is committed; the first answers of the three keys load one
version together.
"""

import asyncio

import pytest
from agentic_eda.contracts import render_key
from agentic_eda.kafka_broker import topic_for
from bank.events import CHECKS
from conftest import answer, records_of, request_transfer, results_of, transfer_row, until_cleared

BALANCE, *OTHERS = CHECKS


@pytest.mark.two_fields
async def test_the_events_of_one_key_of_two_fields_keep_one_lane_in_publish_order(broker):
    transfer = await request_transfer(broker)
    held, *_ = await asyncio.gather(
        answer(broker, transfer, BALANCE, "held"),
        *(answer(broker, transfer, check, "passed") for check in OTHERS),
    )
    passed = await answer(broker, transfer, BALANCE, "passed")
    await until_cleared(transfer)

    # On the wire: each event's key rendered from its two fields, as the record's key.
    topic = topic_for(held.type)
    records = [r for r in await records_of(topic) if r.event.correlationid == transfer.correlation_id]  # fmt: skip
    assert len(records) == len(CHECKS) + len(CHECKS) + 1  # the requests, and four answers
    for record in records:
        key = render_key((transfer.id, record.event.data["check"]))
        assert record.key == key.encode() and record.event.partitionkey == key
    assert len({record.key for record in records}) == len(CHECKS)
    balance = [r for r in records if r.event.data["check"] == BALANCE]
    assert len({record.partition for record in balance}) == 1
    in_order = [r.event.id for r in sorted(balance, key=lambda record: record.offset)]
    assert in_order == [transfer.requests[BALANCE].event.id, held.id, passed.id]

    # In delivery: one key one at a time and in order; the keys of a transfer side by side.
    results = await results_of(transfer)
    first, second = [r for r in results if r.check == BALANCE]
    assert (first.request_event_id, second.request_event_id) == (f"{held.id}:0", f"{passed.id}:0")
    assert second.first_loaded_version > first.loaded_version
    firsts = [first] + [r for r in results if r.check != BALANCE]
    assert len({r.first_loaded_version for r in firsts}) == 1, [r.state for r in results]
    state, _ = await transfer_row(transfer)
    assert state["outcomes"][BALANCE] == "passed" and state["cleared"] is True
