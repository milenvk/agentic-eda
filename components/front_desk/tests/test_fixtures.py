"""The fixtures handed on to the tests of the turn: the scripted model answers on its port, with
nothing asked of it here; the stand-in for `TripsView` reads a customer's own trips alone, and
lists them as `TripsView` lists them; one clock is read by the Front Desk and by a customer's
message; and a suggestion's requirements carry its change."""

import json
import urllib.request
from datetime import datetime

import pytest
import scripted
from conftest import ANNA
from facts import itinerary_approved, moved, requirements, suggestion
from front_desk import turns
from trips_stand_in import TripNotFound

LISTED = {"trip_id", "trip_reference", "status", "requirements_revision", "parties", "items"}


def test_the_scripted_model_is_served_on_a_port_of_this_machine_and_asked_nothing(
    scripted_model,
):
    base = scripted_model.base.removesuffix("/v1")
    with urllib.request.urlopen(f"{base}/requests", timeout=5) as answer:
        record = json.load(answer)

    assert record == {"answered": [], "unanswered": []}
    assert scripted.requests() == []


async def test_the_stand_in_for_trips_view_reads_a_customers_own_trips_alone(trips):
    trips.add(1, 7, {"trip_reference": "K7M2QX", "status": "planning"})
    trips.add(2, 8, {"trip_reference": "QF5EL2", "status": "proposed"})

    assert await trips.get_trip(1, 7) == {"trip_reference": "K7M2QX", "status": "planning"}
    with pytest.raises(TripNotFound, match="customer 1 has no trip 8"):
        await trips.get_trip(1, 8)
    assert await trips.list_customer_trips(2) == {
        "trips": [{"trip_reference": "QF5EL2", "status": "proposed"}]
    }
    assert trips.calls == [
        ("get_trip", 1, 7, False),
        ("get_trip", 1, 8, False),
        ("list_customer_trips", 2),
    ]


async def test_the_stand_in_lists_a_trip_with_the_keys_of_trips_views_list_alone(trips):
    read = {key: [] for key in LISTED | {"wishes", "budgets", "proposals"}}
    trip = {**read, "trip_id": 7, "customer_id": 1, "next_item": 4}
    trips.add(1, 7, trip)

    (listed,) = (await trips.list_customer_trips(1))["trips"]

    assert set(listed) == LISTED
    assert await trips.get_trip(1, 7) == trip


async def test_one_clock_is_read_by_the_front_desk_and_by_a_customers_message(desk):
    """Each reading is later than the one before: a message is answered after it is said, a fact
    is told after that reply, and a message said after the fact is later than its telling."""
    await desk.say(ANNA, "A trip to Lisbon, please.", "chat-1")
    await desk.settled()
    await desk.tell(itinerary_approved(), "fact-1", correlation="chat-1")
    await desk.settled()
    await desk.say(ANNA, "Thank you.", "chat-2")
    await desk.settled()

    times = [datetime.fromisoformat(m["created_at"]) for m in desk.messages(ANNA)]
    assert len(times) == 5  # said, replied, told, said again, replied
    assert times == sorted(set(times))
    assert turns.now() < turns.now()


def test_a_suggestions_requirements_carry_its_change():
    later = suggestion("Items 2 and 3 a day later", "Every date, one day later.", moved(1, 2, 3))
    flights, *stays = later.requirements.items

    assert flights == requirements().items[0]
    assert [(s.wanted.check_in.day, s.wanted.check_out.day) for s in stays] == [(11, 15), (15, 18)]
    (earlier, *_) = moved(-1, 1).items
    assert [j.departure_date.day for j in earlier.wanted.journeys] == [9, 16]
