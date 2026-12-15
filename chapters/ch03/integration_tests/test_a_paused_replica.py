"""A replica that stalls past its session timeout and comes back, beside a second replica.

The second act's change plans the Lisbon hotel again, and the replica receiving its plan runs
the proposing turn. The script pauses that replica with its model call in flight. The group
gives the paused replica's partitions to the other replica, which receives the plan again,
runs the proposing turn, and commits the trip. Back from its pause, the first replica finishes
its own turn, and the store refuses its commit, since the trip's version has moved. The
activator runs the activation again, finds the plan handled, and states nothing: two replicas
ran the turn and one proposal is published. The replica then returns to the group and
consumes again, which the script checks in its log.
"""

import json
from pathlib import Path
from uuid import uuid4

import pytest
from change_of_mind import raised
from conftest import (
    FIRST_FARES,
    PROPOSING,
    also,
    booking,
    booking_requests,
    calls,
    of_trip,
    planner,
    present,
    recorded,
    script,
    trip_row,
)
from customer_channel import the_trip

from travel_agency import event_types
from travel_agency.events.booking import ProposalReady, TripCreated

LEFT_FOR_THE_NEXT_PHASE = Path("/state/paused_replica.json")
MODEL_SECONDS = 10  # the proposing turn's model call outlasts the moment of the pause


@pytest.mark.before_the_change
async def test_the_trip_of_the_second_act_is_proposed_on_two_replicas(open_channel):
    script(planner() + booking())
    channel = await open_channel()
    await channel.say(the_trip(conversation_id=str(uuid4()), lisbon_limit=True))
    created = await channel.hear(event_types.TRIP_CREATED)
    ready = await channel.hear(event_types.PROPOSAL_READY)
    left = {
        "correlation_id": channel.correlation_id,
        "created": created.data,
        "ready": ready.data,
        "ready_id": ready.id,
    }
    LEFT_FOR_THE_NEXT_PHASE.write_text(json.dumps(left))


@pytest.mark.before_the_pause
async def test_the_change_is_sent_and_its_proposing_turn_is_slow(open_channel):
    left = json.loads(LEFT_FOR_THE_NEXT_PHASE.read_text())
    channel = await open_channel(left["correlation_id"])
    # Both replicas run the turn, one after the other, so the rule answers any number of times.
    slow = calls(
        "booking-agent",
        [PROPOSING],
        "present",
        present(FIRST_FARES),
        times=None,
        delay_seconds=MODEL_SECONDS,
    )
    also([slow])
    created, ready = (
        TripCreated.model_validate(left["created"]),
        ProposalReady.model_validate(left["ready"]),
    )
    # Any raise plans the Lisbon hotel again: this proposal is every item's first fare, so the
    # amount is not read from it.
    await channel.say(raised(created, ready, 100), causationid=left["ready_id"])
    changed = await channel.hear(event_types.TRIP_CHANGED, event_types.TRIP_ACTION_REFUSED)
    assert changed.type == event_types.TRIP_CHANGED  # the Lisbon hotel is being planned again


@pytest.mark.after_the_pause
async def test_the_replica_finishes_the_turn_once_and_goes_on_consuming(open_channel):
    left = json.loads(LEFT_FOR_THE_NEXT_PHASE.read_text())
    trip_id = left["created"]["trip_id"]
    # The trip's scoping and proposing turns, then the change's proposing turn twice: the paused
    # replica's request, sent before its pause, and the other replica's, after the group gave
    # it the plan. A turn ended before the pause would leave one request here.
    assert booking_requests() == ["scope", "propose", "propose", "propose"]
    paused = await open_channel(left["correlation_id"])

    second = await paused.hear(event_types.PROPOSAL_READY)
    while second.data["proposal"] == 1:  # the channel reads the workflow from its beginning
        second = await paused.hear(event_types.PROPOSAL_READY)
    assert second.data["requirements_revision"] == 2
    # One commit for each activation that changed the trip, and none for the refused one: the
    # request, five answers, the change, and the Lisbon hotel's answer.
    assert await trip_row("id", trip_id) == (trip_id, "proposed", 8)

    # A new trip, up to its proposal: its booking and planning events reach both replicas.
    script(planner() + booking())
    channel = await open_channel()
    await channel.say(the_trip(conversation_id=str(uuid4())))
    await channel.hear(event_types.TRIP_CREATED)
    await channel.hear(event_types.PROPOSAL_READY)

    # Two replicas ran the turn and one proposal was stated: the paused replica's commit was
    # refused, and its second run ended at the handled check.
    await recorded(second)
    assert [e["data"]["proposal"] for e in of_trip(trip_id, event_types.PROPOSAL_READY)] == [1, 2]
