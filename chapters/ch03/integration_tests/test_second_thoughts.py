"""The fifth act on the running stack: second thoughts on the wishes, walked on the scripted model.

The trip of Anna and David to its first proposal; then Anna's new words, that a stop is fine for
her, read by the merge turn; then David leaving, with no words, handled by code alone. The
scripted merge answer withdraws Anna's wish to fly nonstop, as a careful reader reads her words.
"""

from uuid import uuid4

import pytest
from conftest import (
    FIRST_FARES,
    MERGING,
    PROPOSING,
    SCOPING,
    also,
    booking,
    booking_requests,
    calls,
    holding,
    last_heard,
    merging,
    of_trip,
    planner,
    present,
    recorded,
    script,
    unanswered,
)
from customer_channel import ANNA, DAVID, LISBON, selection, the_trip
from second_thoughts import david_leaves, new_words

from agentic_eda.contracts import render_key
from travel_agency import event_types
from travel_agency.events.booking import ProposalReady, TripChanged, TripCreated

pytestmark = pytest.mark.wishes


async def to_annas_words(open_channel):
    """The act up to the change stating Anna's new words, answered by `booking.TripChanged` and
    a second proposal: the channel, the trip's id, the change sent, the fact, and the proposal."""
    script(planner() + booking() + merging())
    channel = await open_channel()
    await channel.say(the_trip(conversation_id=str(uuid4())))
    created = await channel.hear(event_types.TRIP_CREATED)
    ready = await channel.hear(event_types.PROPOSAL_READY)
    trip_id = created.data["trip_id"]
    read = TripCreated.model_validate(created.data)
    assert [(w.id, w.asked_by, w.strength) for w in read.wishes] == [
        ("w1", [ANNA], "must"),
        ("w2", [DAVID], "important"),
        ("w3", [ANNA, DAVID], "important"),
        ("w4", [ANNA, DAVID], "important"),
    ]

    channel.passed.clear()
    change = await channel.say(new_words(read), causationid=ready.id)
    changed = await channel.hear(event_types.TRIP_CHANGED, event_types.TRIP_ACTION_REFUSED)
    assert changed.type == event_types.TRIP_CHANGED, changed.data
    again = await channel.hear(event_types.PROPOSAL_READY)
    return channel, trip_id, change, TripChanged.model_validate(changed.data), again


def items_planned(trip_id: int, change) -> list[str]:
    """The lanes of the plan requests caused by a change, in the audit record, sorted: each
    the key of its trip and its item, whole."""
    requested = of_trip(trip_id, event_types.PLAN_REQUESTED)
    return sorted(e["partitionkey"] for e in requested if e["causationid"] == change.id)


def lanes(trip_id: int, *items: int) -> list[str]:
    """The lanes of a trip's items, as the library renders them, sorted."""
    return sorted(render_key((trip_id, item)) for item in items)


async def test_new_words_plan_annas_two_flights_alone_again(open_channel):
    channel, trip_id, change, changed, again = await to_annas_words(open_channel)

    # The merge withdrew w1 by its id; every other wish stands as it was read.
    assert [(w.id, w.asked_by) for w in changed.wishes] == [
        ("w2", [DAVID]),
        ("w3", [ANNA, DAVID]),
        ("w4", [ANNA, DAVID]),
    ]
    assert changed.requirements_revision == 2
    # Only the briefs of Anna's two flights changed: items 1 and 3 are planned again, and the
    # trip holds no other plan request than the five of the request and these two.
    await recorded(again)
    await recorded(last_heard(channel, event_types.PLAN_REQUESTED))
    assert items_planned(trip_id, change) == lanes(trip_id, 1, 3)
    assert len(of_trip(trip_id, event_types.PLAN_REQUESTED)) == 5 + 2
    assert (holding(SCOPING), holding(MERGING)) == (1, 1)
    assert booking_requests() == ["scope", "propose", "merge", "propose"]
    assert unanswered() == []


async def test_a_party_leaving_asks_no_model(open_channel):
    channel, trip_id, _, changed, again = await to_annas_words(open_channel)
    turns = booking_requests()
    # The trip without David has four items: one option of the first fare of each.
    also(
        [calls("booking-agent", [PROPOSING], "present", present(FIRST_FARES[:1] + FIRST_FARES[2:]))]
    )

    channel.passed.clear()
    leaving = await channel.say(david_leaves(changed), causationid=again.id)
    answer = await channel.hear(event_types.TRIP_CHANGED, event_types.TRIP_ACTION_REFUSED)
    assert answer.type == event_types.TRIP_CHANGED, answer.data
    # Any request of the change's own activation comes before its fact: no scoping request and
    # no merge request was made for it.
    assert (holding(SCOPING), holding(MERGING)) == (1, 1)
    third = await channel.hear(event_types.PROPOSAL_READY)

    # Code took David off the list: his own wish is dropped, and the shared ones are Anna's alone.
    left = TripChanged.model_validate(answer.data)
    assert not any(DAVID in wish.asked_by for wish in left.wishes)
    assert [(w.id, w.asked_by) for w in left.wishes] == [("w3", [ANNA]), ("w4", [ANNA])]
    assert [w.words for w in left.wishes] == [w.words for w in changed.wishes[1:]]
    # The items whose people changed are planned again, and Anna's own flights are not: the
    # trip holds no other plan request than the seven before the change and these three.
    await recorded(third)
    await recorded(last_heard(channel, event_types.PLAN_REQUESTED))
    assert items_planned(trip_id, leaving) == lanes(trip_id, 3, 4, LISBON)
    assert len(of_trip(trip_id, event_types.PLAN_REQUESTED)) == 5 + 2 + 3
    # The one request after the change is the proposing turn on the new plans.
    assert booking_requests() == [*turns, "propose"]

    proposal = ProposalReady.model_validate(third.data)
    assert sorted(pick.item for pick in proposal.itineraries[0].picks) == [1, 3, 4, LISBON]
    await channel.say(selection(proposal, 1), causationid=third.id)
    approved = await channel.hear(event_types.ITINERARY_APPROVED, event_types.TRIP_ACTION_REFUSED)
    assert approved.type == event_types.ITINERARY_APPROVED
    assert approved.data["requirements_revision"] == 3
    assert unanswered() == []
