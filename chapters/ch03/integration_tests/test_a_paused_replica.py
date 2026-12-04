"""A replica that stalls past its session timeout and comes back, beside a second replica.

The script pauses the replica that is reading a customer's reply, with its model call in
flight. The group gives the paused replica's partitions to the other replica, which receives
the reply again, reads it, and commits the trip. Back from its pause, the first replica
finishes its own reading, and the store refuses its commit, since the trip's version has
moved. The activator runs the activation again, finds the reply handled, and states nothing:
two replicas read the reply and one approval is published. The replica then returns to the
group and consumes again, which the script checks in its log.
"""

import json
from pathlib import Path
from uuid import uuid4

import pytest
from conftest import PLANNER, also, audit_record, calls, cheapest_rank, script, trip_row
from customer_channel import CUSTOMER_ID, lisbon_trip

from travel_agency import event_types
from travel_agency.events.booking import CustomerReplied

LEFT_FOR_THE_NEXT_PHASE = Path("/state/paused_replica.json")
MODEL_SECONDS = 8  # the reply's model call outlasts the moment of the pause


@pytest.mark.before_the_pause
async def test_a_reply_is_being_read_when_the_replica_is_paused(open_channel):
    script(PLANNER)
    channel = await open_channel()
    await channel.say(lisbon_trip(conversation_id=str(uuid4())))
    created, ready = await channel.hear(), await channel.hear()
    approval = {"proposal_id": ready.data["proposal_id"], "rank": cheapest_rank(ready)}
    # Both replicas read the reply, one after the other, so the rule answers any number of times.
    also([calls("booking-agent", ["cheapest"], "approve", approval, delay_seconds=MODEL_SECONDS, times=None)])  # fmt: skip

    reply = CustomerReplied(trip_id=created.data["trip_id"], customer_id=CUSTOMER_ID, proposal_id=ready.data["proposal_id"], words="The cheapest one, please.")  # fmt: skip
    await channel.say(reply, causationid=ready.id)

    LEFT_FOR_THE_NEXT_PHASE.write_text(
        json.dumps({"correlation_id": channel.correlation_id, "trip_id": created.data["trip_id"]})
    )


@pytest.mark.after_the_pause
async def test_the_replica_finishes_the_reply_once_and_goes_on_consuming(open_channel):
    left = json.loads(LEFT_FOR_THE_NEXT_PHASE.read_text())
    paused = await open_channel(left["correlation_id"])

    heard = [await paused.hear() for _ in range(3)]  # the trip, the proposal, the approval
    assert heard[-1].type == event_types.ITINERARY_APPROVED
    # One commit per activation that changed the trip, and none for the refused one.
    assert await trip_row("id", left["trip_id"]) == (left["trip_id"], "approved", 4)

    # A new trip, up to its proposal: its booking and planning events reach both replicas.
    script(PLANNER)
    channel = await open_channel()
    await channel.say(lisbon_trip(conversation_id=str(uuid4())))
    created, ready = await channel.hear(), await channel.hear()
    assert (created.type, ready.type) == (event_types.TRIP_CREATED, event_types.PROPOSAL_READY)

    # Two replicas read the reply and one approval was stated: the paused replica's commit
    # was refused, and its second run ended at the handled check.
    approvals = [e for e in audit_record() if e["type"] == event_types.ITINERARY_APPROVED and e["data"]["trip_id"] == left["trip_id"]]  # fmt: skip
    assert len(approvals) == 1
