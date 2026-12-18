"""Five answers of one trip delivered at once: the version check settles them.

The script pauses the Booking agent once the trip is created, and the Planner answers the
five plan requests meanwhile. Back from its pause, the agent receives the five answers
together, one lane each, and their activations load the same version of the trip. Each records
its own answer and commits; the store refuses every commit but the first, since the trip's
version has moved, and the activator runs each refused activation again on the committed
trip. Every answer is recorded once, and the activation finding the last one combines: one
proposal, from one proposing turn.
"""

import json
from pathlib import Path
from uuid import uuid4

import pytest
from conftest import (
    PATIENCE,
    audit_record,
    booking,
    booking_requests,
    of_trip,
    planner,
    plans_of,
    recorded,
    script,
    trip_row,
    unanswered,
)
from agentic_eda.contracts import render_key
from customer_channel import the_trip
from travel_agency import event_types

LEFT_FOR_THE_NEXT_PHASE = Path("/state/five_answers.json")
TRANSLATION_SECONDS = 10  # the Planner's answers come after the script has paused the agent


@pytest.mark.five_requested
async def test_the_trip_is_created_and_its_five_plans_are_asked_for(open_channel):
    script(planner(translation_seconds=TRANSLATION_SECONDS) + booking())
    channel = await open_channel()
    await channel.say(the_trip(conversation_id=str(uuid4())))
    created = await channel.hear(event_types.TRIP_CREATED)
    left = {"correlation_id": channel.correlation_id, "trip_id": created.data["trip_id"]}
    LEFT_FOR_THE_NEXT_PHASE.write_text(json.dumps(left))


@pytest.mark.five_answered
async def test_the_planner_answers_the_five_while_the_agent_is_paused(open_channel):
    left = json.loads(LEFT_FOR_THE_NEXT_PHASE.read_text())
    channel = await open_channel(left["correlation_id"])
    for _ in range(5):
        answer = await channel.hear(event_types.PLAN_PROPOSED, patience=PATIENCE)
    await recorded(answer)
    answered = of_trip(left["trip_id"], event_types.PLAN_PROPOSED)
    assert len(answered) == 5
    # one answer in each item's lane, as each request was
    lanes = sorted(render_key((left["trip_id"], item)) for item in range(1, 6))
    assert sorted(e["partitionkey"] for e in answered) == lanes
    assert await plans_of(left["trip_id"]) == []  # nothing recorded yet: the agent is paused


@pytest.mark.five_settled
async def test_every_answer_is_recorded_and_exactly_one_proposal_follows(open_channel):
    left = json.loads(LEFT_FOR_THE_NEXT_PHASE.read_text())
    trip_id = left["trip_id"]
    channel = await open_channel(left["correlation_id"])
    ready = await channel.hear(event_types.PROPOSAL_READY)

    assert await channel.hears_none_of(
        event_types.PROPOSAL_READY, event_types.CLARIFICATION_REQUESTED, seconds=5
    )
    await recorded(ready)
    assert len(of_trip(trip_id, event_types.PROPOSAL_READY)) == 1
    assert sorted(plan["item"] for plan in await plans_of(trip_id)) == [1, 2, 3, 4, 5]
    # One commit for the request and one for each answer: a refused commit is not counted.
    assert await trip_row("id", trip_id) == (trip_id, "proposed", 6)
    assert booking_requests() == ["scope", "propose"]  # one proposing turn, not one an answer
    assert unanswered() == []
    nothing = [
        e
        for e in audit_record()
        if e.get("correlationid") == left["correlation_id"]
        and e["type"] == event_types.CLARIFICATION_REQUESTED
    ]
    assert nothing == []
