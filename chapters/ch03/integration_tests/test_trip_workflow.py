"""The trip workflow on the running stack: Kafka, PostgreSQL, and the components' own images."""

import asyncio
from uuid import uuid4

import pytest
from aiokafka import AIOKafkaConsumer
from conftest import PLANNER, also, audit_record, calls, cheapest_rank, script, trip_row, unanswered
from customer_channel import CUSTOMER_ID, lisbon_trip

from travel_agency import event_types
from travel_agency.events.booking import CustomerReplied
from travel_agency.reference import proposal_reference, trip_reference

pytestmark = pytest.mark.workflow


async def test_a_request_becomes_a_trip_a_proposal_and_an_approved_itinerary(open_channel):
    script(PLANNER)
    channel = await open_channel()

    requested = await channel.say(lisbon_trip(conversation_id=str(uuid4())))
    created = await channel.hear()
    ready = await channel.hear()

    trip_id = created.data["trip_id"]
    assert requested.partitionkey == str(CUSTOMER_ID)  # no trip yet: ordered within the customer
    assert created.type == event_types.TRIP_CREATED and created.partitionkey == str(trip_id)
    assert created.data["trip_reference"] == trip_reference(trip_id)
    assert ready.type == event_types.PROPOSAL_READY
    assert ready.data["proposal_reference"] == proposal_reference(trip_id, 1)

    rank = cheapest_rank(ready)
    also([calls("booking-agent", ["cheapest"], "approve", {"proposal_id": ready.data["proposal_id"], "rank": rank})])  # fmt: skip
    reply = CustomerReplied(trip_id=trip_id, customer_id=CUSTOMER_ID, proposal_id=ready.data["proposal_id"], words="The cheapest one, please.")  # fmt: skip
    await channel.say(reply, causationid=ready.id)
    approved = await channel.hear()

    assert approved.type == event_types.ITINERARY_APPROVED
    assert (approved.data["proposal_id"], approved.data["rank"]) == (ready.data["proposal_id"], rank)  # fmt: skip
    assert {event.data["customer_id"] for event in (created, ready, approved)} == {CUSTOMER_ID}
    # One commit per activation: the request, the planning request, the proposal, the reply.
    assert await trip_row("id", trip_id) == (trip_id, "approved", 4)
    assert unanswered() == []  # every question a component asked its model had a scripted answer


async def test_a_request_delivered_twice_makes_one_trip(open_channel):
    script(PLANNER)
    channel = await open_channel()

    first = await channel.say(lisbon_trip(conversation_id=str(uuid4())))
    await channel.broker.publish(
        first.type,
        first.source,
        first.data,
        id=first.id,  # the same event: a redelivery, not a second request
        attributes={"correlationid": first.correlationid, "partitionkey": first.partitionkey},
    )
    created = await channel.hear()
    ready = await channel.hear()

    assert (created.type, ready.type) == (event_types.TRIP_CREATED, event_types.PROPOSAL_READY)
    assert await channel.hears_nothing_for(5)  # no second trip, and no second proposal
    assert (await trip_row("request_event_id", first.id))[0] == created.data["trip_id"]


async def test_a_request_the_trip_refuses_is_answered_under_the_customers_key(open_channel):
    script(PLANNER)
    channel = await open_channel()
    request = lisbon_trip(conversation_id=str(uuid4()))
    request.origin_destinations.reverse()  # the way home first

    asked = await channel.say(request)
    rejected = await channel.hear()

    assert rejected.type == event_types.TRIP_REQUEST_REJECTED
    assert rejected.partitionkey == str(CUSTOMER_ID) and rejected.data["customer_id"] == CUSTOMER_ID
    assert "date order" in rejected.data["reason"]
    row = await trip_row("request_event_id", asked.id)
    assert row[1:] == ("new", 1)  # the blank row stays, so a redelivery is refused once
    await asyncio.sleep(3)
    planned = [e for e in audit_record() if e.get("correlationid") == channel.correlation_id and e["type"].startswith("planning.")]  # fmt: skip
    assert planned == []  # planning was never asked


async def test_every_topic_has_three_partitions():
    """The count the demos create every topic with, so that two replicas can share a topic."""
    consumer = AIOKafkaConsumer("booking", "planning", bootstrap_servers="kafka:9092")
    await consumer.start()  # with no group: it reads the topics' description and nothing else
    try:
        for topic in ("booking", "planning"):
            assert consumer.partitions_for_topic(topic) == {0, 1, 2}, topic
    finally:
        await consumer.stop()
