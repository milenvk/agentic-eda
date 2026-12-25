"""Phase `stale` of the gate: two changes of one trip composed from one revision.

The gate's shell stops `booking-agent` once Anna's trip is proposed, so the requirements revision
read by the Front Desk from `TripsView` stays the same for both of her changes, and starts it
again once both are sent. The first change is accepted, as `booking.TripChanged`; the second,
composed from a revision no longer in force, is refused with `booking.TripActionRefused` naming
the revision in force, and Anna is told. The requirements in force hold the first change and
nothing of the second (the first case of "No lost update", design 06). On a real model, the
check of the scripted model's record is passed over (`scripted_only`).
"""

import json
from decimal import Decimal
from pathlib import Path

import pytest
from conftest import ANNA_ID
from records import every_request_answered, exchange, messages_of, of_trip, one, told, trip_read
from trips import FIRST, Lisbon, opened
from walks import budget, replaced

from gate_support.scripted import (
    also,
    on_message,
    option,
    planner,
    presenting,
    read_then_change,
    replies,
    script,
)
from travel_agency import event_types as types
from travel_agency.reference import trip_reference

LEFT_FOR_THE_NEXT_PHASE = Path("/state/stale.json")
OPENED, FIRST_CHANGE, SECOND_CHANGE = 5000, 4000, 3500  # the budgets for everything, in USD


def left() -> dict:
    return json.loads(LEFT_FOR_THE_NEXT_PHASE.read_text())


def lowered(ref: str, amount: int) -> str:
    return f"Please lower the budget of {ref} to about {amount} USD in all."


@pytest.mark.stale_opened
def test_annas_trip_is_proposed_before_booking_stops(anna):
    trip = Lisbon("Anna", week=8, budgets=(budget(OPENED),))
    script(replies() + planner())
    created = opened(anna, trip, presenting(option(FIRST, "first"))).fact(types.TRIP_CREATED)
    trip = {"trip_id": created["data"]["trip_id"], "ref": created["data"]["trip_reference"]}
    LEFT_FOR_THE_NEXT_PHASE.write_text(json.dumps(trip))


@pytest.mark.stale_sent
def test_two_changes_are_composed_from_one_revision_while_booking_is_stopped(anna):
    trip = left()
    ref = trip["ref"]
    # Each turn reads the trip, then replaces its budget: both reads show revision 1.
    script(
        [
            rule
            for amount in (FIRST_CHANGE, SECOND_CHANGE)
            for rule in read_then_change(
                lowered(ref, amount),
                ref,
                reason=f"Anna lowers the budget to about {amount} USD",
                operations=[replaced(budget(amount))],
                written_by="Anna",
            )
        ]
        + replies()
        + [presenting(option(FIRST, "first, within the lowered budget"))]
    )
    sent = [exchange(anna, lowered(ref, n)).posted for n in (FIRST_CHANGE, SECOND_CHANGE)]
    changes = [
        one(types.TRIP_CHANGE_REQUESTED, f"the change of message {n}", correlationid=posted)
        for n, posted in enumerate(sent, 1)
    ]
    # Both composed from the revision in force when the trip was proposed.
    assert [c["data"]["requirements_revision"] for c in changes] == [1, 1]
    LEFT_FOR_THE_NEXT_PHASE.write_text(json.dumps({**trip, "changes": [c["id"] for c in changes]}))


@pytest.mark.stale_settled
def test_the_second_change_is_refused_and_anna_is_told(anna):
    trip = left()
    trip_id, (first, second) = trip["trip_id"], trip["changes"]
    changed = one(types.TRIP_CHANGED, "the first change", causationid=first)
    told(one(types.PROPOSAL_READY, "the proposal of the first change", causationid=first))
    refused = one(types.TRIP_ACTION_REFUSED, "the second change", causationid=second)
    telling = told(refused)
    also([on_message("Thank you, I see the budget now.", reply="You are welcome.")])
    exchange(anna, "Thank you, I see the budget now.")

    assert len(of_trip(trip_id, types.TRIP_CHANGED)) == 1
    assert len(of_trip(trip_id, types.TRIP_ACTION_REFUSED)) == 1
    assert changed["data"]["requirements_revision"] == 2
    reason = refused["data"]["reason"]
    assert "revision 1" in reason and "revision 2 is in force" in reason
    assert refused["data"]["request_type"] == types.TRIP_CHANGE_REQUESTED
    stored = {m["seq"]: m for m, _ in messages_of(ANNA_ID)}
    record = stored[telling["data"]["seq"]]
    assert (record["record_type"], record["event_id"]) == ("fact_received", refused["id"])
    # The record names the trip by its reference and the request refused, from the refusal's
    # fields, and quotes the reason as a part of the booking desk's.
    ref = trip_reference(trip_id)
    assert record["reference"] == ref
    assert [(p["text"], p.get("quoted_from")) for p in record["parts"]] == [
        (f"Your change of trip {ref} was refused:\nFrom the booking desk:", None),
        (reason, "booking_desk"),
    ]
    # The requirements in force hold the first change and nothing of the second.
    read = trip_read(ANNA_ID, trip_id)
    assert read["requirements_revision"] == 2
    (in_force,) = read["budgets"]
    assert Decimal(in_force["at_most"]["amount"]["amount"]) == FIRST_CHANGE
    every_request_answered()
