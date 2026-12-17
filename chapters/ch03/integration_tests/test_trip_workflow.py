"""The trip workflow on the running stack: Kafka, PostgreSQL, and the components' own images.

Acts 1 to 4 of the demo, each walked on the scripted model: the trip of Anna and David to an
approved option; the same trip with a soft limit on the Lisbon hotel, raised by the customer;
a request delivered twice; and a request refused by the Trip. The fifth act is walked in
`test_second_thoughts.py`.
"""

from decimal import Decimal
from uuid import uuid4

import conftest
import pytest
from aiokafka import AIOKafkaConsumer
from change_of_mind import raise_by, raised, reason
from conftest import (
    MERGING,
    SCOPING,
    also,
    booking,
    booking_requests,
    flights_later,
    holding,
    last_heard,
    of_trip,
    planner,
    plans_of,
    pool_in_lisbon,
    recorded,
    script,
    trip_row,
    unanswered,
)
from customer_channel import CUSTOMER_ID, LISBON, LISBON_AT_MOST, ON_LISBON, selection, the_trip
from rejected_request import out_of_order

from agentic_eda.contracts import render_key
from travel_agency import event_types
from travel_agency.events.booking import ProposalReady, TripCreated
from travel_agency.events.planning import PlanRequested
from travel_agency.reference import proposal_reference, trip_reference

pytestmark = pytest.mark.workflow

OWN_WISHES = {1: "nonstop", 2: "cheapest", 3: "nonstop", 4: "quiet", 5: "pool"}  # a word of each


async def test_the_first_act_a_trip_of_five_items_planned_proposed_and_approved(open_channel):
    script(planner() + booking())
    channel = await open_channel()

    requested = await channel.say(the_trip(conversation_id=str(uuid4())))
    created = await channel.hear(event_types.TRIP_CREATED)
    ready = await channel.hear(event_types.PROPOSAL_READY)

    trip_id = created.data["trip_id"]
    assert requested.partitionkey == str(CUSTOMER_ID)  # no trip yet: ordered within the customer
    assert created.partitionkey == str(trip_id)
    assert created.data["trip_reference"] == trip_reference(trip_id)
    # One plan request an item, published together with the trip, each in the lane of its trip
    # and its item, with its own wishes.
    heard = [e for e in channel.passed if e.type == event_types.PLAN_REQUESTED]
    assert sorted(e.partitionkey for e in heard) == sorted(
        render_key((trip_id, item)) for item in OWN_WISHES
    )  # every key once: a request heard twice fails here
    asked = {e.partitionkey: PlanRequested.model_validate(e.data) for e in heard}
    for item, own in OWN_WISHES.items():
        request = asked[render_key((trip_id, item))]  # a request missing raises
        on_the_item = [wish.words for wish in request.wishes if wish.judged == "item"]
        assert any(own in words for words in on_the_item), item
        others = set(OWN_WISHES.values()) - {own}
        assert not any(word in words for words in on_the_item for word in others), item
        assert request.price is None  # the one budget covers every item, so no item's brief
    proposal = ProposalReady.model_validate(ready.data)
    assert proposal.proposal_reference == proposal_reference(trip_id, 1)
    (option,) = proposal.itineraries
    assert sorted(pick.item for pick in option.picks) == [1, 2, 3, 4, 5]
    assert option.total.amount == sum(pick.fare.total.amount for pick in option.picks)

    await channel.say(selection(proposal, 1), causationid=ready.id)
    approved = await channel.hear(event_types.ITINERARY_APPROVED, event_types.TRIP_ACTION_REFUSED)

    assert approved.type == event_types.ITINERARY_APPROVED
    assert (approved.data["proposal"], approved.data["rank"]) == (1, 1)
    assert {e.data["customer_id"] for e in (created, ready, approved)} == {CUSTOMER_ID}
    # One commit for each activation changing the trip: the request, the five answers, the
    # selection. A commit refused by the version check is not counted.
    assert await trip_row("id", trip_id) == (trip_id, "approved", 7)
    assert len(await plans_of(trip_id)) == 5
    assert booking_requests() == ["scope", "propose"]  # one scoping turn, one proposing turn
    assert unanswered() == []  # a scripted answer for every request of every component


def code_of(item: int, plan: dict, hotel: str, total: Decimal) -> tuple[str, str]:
    """The code of a hotel's alternative in the plan of the item given, and the letter of its
    fare at this total, as the proposing request names them."""
    for place, alternative in enumerate(plan["alternatives"], 1):
        if alternative["offered"]["hotel"] == hotel:
            for letter, fare in zip("abcdefgh", alternative["fares"], strict=False):
                if Decimal(fare["total"]["amount"]) == total:
                    return f"{item}-{place:02d}", letter
    raise AssertionError(f"{hotel} at {total} is not in the plan")


def cheapest_with_a_pool(plan: dict) -> tuple[Decimal, str]:
    """The cheapest fare of a hotel with a pool in a plan of the Lisbon stay, and the hotel."""
    return min(
        (Decimal(fare["total"]["amount"]), alternative["offered"]["hotel"])
        for alternative in plan["alternatives"]
        if "pool" in alternative["offered"]["amenities"]
        for fare in alternative["fares"]
    )


async def test_the_second_act_a_raised_limit_plans_the_lisbon_hotel_alone_again(open_channel):
    # The flights are planned last, so the proposing rule is written from the Lisbon hotel's plan
    # before the proposing turn asks for it.
    script(flights_later(8) + planner() + booking())
    channel = await open_channel()
    trip = the_trip(conversation_id=str(uuid4()), lisbon_limit=True)
    limit = LISBON_AT_MOST

    await channel.say(trip)
    created = await channel.hear(event_types.TRIP_CREATED)
    trip_id = created.data["trip_id"]
    in_lisbons_lane = render_key((trip_id, LISBON))  # a plan is in its request's lane
    planned = await channel.hear(event_types.PLAN_PROPOSED)
    while planned.partitionkey != in_lisbons_lane:
        planned = await channel.hear(event_types.PLAN_PROPOSED)
    # The proposing turn presents the cheapest hotel with a pool, as a careful model would.
    pool_total, pool_hotel = cheapest_with_a_pool(planned.data)
    also(pool_in_lisbon(*code_of(LISBON, planned.data, pool_hotel, pool_total), pool_hotel))
    ready = await channel.hear(event_types.PROPOSAL_READY)
    lisbon = [
        PlanRequested.model_validate(e.data)
        for e in channel.passed
        if e.type == event_types.PLAN_REQUESTED and e.partitionkey == in_lisbons_lane
    ]
    (request,) = lisbon
    # A budget covering one item alone is that item's price range.
    assert request.price.at_most.amount.amount == limit and not request.price.at_most.firm
    # The first proposal holds a tradeoff: the hotel with a pool, past the soft limit on it.
    first = ProposalReady.model_validate(ready.data)
    (option,) = first.itineraries
    (pool,) = [p for p in option.picks if p.item == LISBON]
    assert (pool.offered.hotel, pool.fare.total.amount) == (pool_hotel, pool_total)
    (broken,) = option.broken_limits  # code states the soft limit passed, with the amount
    assert (broken.covers, broken.end) == (ON_LISBON, "at_most")  # named by what it covers
    assert (broken.limit.amount, broken.by.amount) == (limit, pool_total - limit)
    # The customer raises the limit by that amount, rounded up to the next hundred.
    by = raise_by(first)
    assert by % 100 == 0 and by - 100 < broken.by.amount <= by
    assert [s.label for s in first.suggestions] == [
        "Items 1, 2, 3, 4 and 5 a day earlier",
        "Items 1, 2, 3, 4 and 5 a day later",
    ]

    channel.passed.clear()
    asked = (holding(SCOPING), holding(MERGING))  # the requests of the model before the change
    change = await channel.say(
        raised(TripCreated.model_validate(created.data), first, by), causationid=ready.id
    )
    changed = await channel.hear(event_types.TRIP_CHANGED, event_types.TRIP_ACTION_REFUSED)
    again = await channel.hear(event_types.PROPOSAL_READY)

    assert changed.type == event_types.TRIP_CHANGED and changed.data["requirements_revision"] == 2
    assert changed.data["reason"] == reason(by)
    second = ProposalReady.model_validate(again.data)
    assert (second.proposal, second.requirements_revision) == (2, 2)
    (option,) = second.itineraries  # the same hotel, now within the raised limit
    assert [p.offered.hotel for p in option.picks if p.item == LISBON] == [pool_hotel]
    assert option.broken_limits == []
    # After the change, one plan request, for the Lisbon hotel's item, then one proposal.
    after = [
        e
        for e in channel.passed
        if e.type in (event_types.PLAN_REQUESTED, event_types.PROPOSAL_READY)
    ]
    (replanned,) = [e for e in after if e.type == event_types.PLAN_REQUESTED]
    assert replanned.partitionkey == in_lisbons_lane
    assert PlanRequested.model_validate(replanned.data).price.at_most.amount.amount == limit + by
    await recorded(again)
    await recorded(last_heard(channel, event_types.PLAN_REQUESTED))
    requested = of_trip(trip_id, event_types.PLAN_REQUESTED)
    assert [e["partitionkey"] for e in requested if e["causationid"] == change.id] == [
        in_lisbons_lane
    ]
    assert len(of_trip(trip_id, event_types.PROPOSAL_READY)) == 2
    # The change asked the model to read no wish: no scoping request and no merge request.
    assert (holding(SCOPING), holding(MERGING)) == asked == (1, 0)

    await channel.say(selection(second, 1), causationid=again.id)
    approved = await channel.hear(event_types.ITINERARY_APPROVED, event_types.TRIP_ACTION_REFUSED)
    assert approved.type == event_types.ITINERARY_APPROVED
    assert approved.data["requirements_revision"] == 2
    # The request, five answers, the change, one answer, the selection.
    assert await trip_row("id", trip_id) == (trip_id, "approved", 9)
    assert booking_requests() == ["scope", "propose", "propose"]  # no turn on the wishes
    assert unanswered() == []


async def test_the_third_act_a_request_delivered_twice_makes_one_trip(open_channel):
    script(planner() + booking())
    channel = await open_channel()

    first = await channel.say(the_trip(conversation_id=str(uuid4())))
    await channel.broker.publish(
        first.type,
        first.source,
        first.data,
        id=first.id,  # the same event: a redelivery, not a second request
        attributes={"correlationid": first.correlationid, "partitionkey": first.partitionkey},
    )
    created = await channel.hear(event_types.TRIP_CREATED)
    await channel.hear(event_types.PROPOSAL_READY)

    assert await channel.hears_none_of(
        event_types.TRIP_CREATED, event_types.PROPOSAL_READY, seconds=5
    )
    assert (await trip_row("request_event_id", first.id))[0] == created.data["trip_id"]
    assert booking_requests() == ["scope", "propose"]  # the redelivery ran no turn


async def test_the_fourth_act_a_request_the_trip_refuses_is_answered_under_the_customers_key(
    open_channel,
):
    script(planner() + booking())
    channel = await open_channel()

    asked = await channel.say(out_of_order(the_trip(conversation_id=str(uuid4()))))
    rejected = await channel.hear(event_types.TRIP_REQUEST_REJECTED, event_types.TRIP_CREATED)

    assert rejected.type == event_types.TRIP_REQUEST_REJECTED
    assert rejected.partitionkey == str(CUSTOMER_ID) and rejected.data["customer_id"] == CUSTOMER_ID
    assert rejected.data["reason"] == "journey 2 of item 1 departs before journey 1"
    row = await trip_row("request_event_id", asked.id)
    assert row[1:] == ("new", 1)  # the blank row stays, so a redelivery is refused once
    assert await channel.hears_none_of(event_types.PLAN_REQUESTED, seconds=3)  # never planned
    assert booking_requests() == []  # no model was asked


async def test_every_topic_has_three_partitions():
    """The count the demos create every topic with, so that two replicas can share a topic."""
    consumer = AIOKafkaConsumer("booking", "planning", bootstrap_servers="kafka:9092")
    await consumer.start()  # with no group: it reads the topics' description and nothing else
    try:
        for topic in ("booking", "planning"):
            assert consumer.partitions_for_topic(topic) == {0, 1, 2}, topic
    finally:
        await consumer.stop()


def test_a_planning_event_with_no_subject_fails_the_selection_by_trip(monkeypatch):
    """A planning event names its trip by its `subject` alone, so a record holding one with no
    subject is an error naming the attribute, never an event of no trip."""
    unnamed = {"id": "r1", "type": event_types.PLAN_REQUESTED, "data": {}}
    monkeypatch.setattr(conftest, "audit_record", lambda: [unnamed])

    with pytest.raises(KeyError, match="subject"):
        conftest.of_trip(7, event_types.PLAN_REQUESTED)
