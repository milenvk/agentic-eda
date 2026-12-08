"""The Planner's clients against the two running simulators, over the network.

Each component's own suite tests its side of the conversation against a stand-in. This
suite is where the two sides meet: it runs in the Planner's image, with both simulators
up, and needs no Kafka and no model.
"""

from datetime import date, timedelta

from conftest import FakeModel, flights, journey, request, stay

from agentic_eda.hydration import NoHydration
from planner import suppliers_clients
from planner.graph import build_graph
from planner.suppliers import StayQuestion
from travel_agency.events.planning import Child, OriginDestination

ARRIVE, DEPART = date(2027, 5, 10), date(2027, 5, 13)
TO_MADRID = OriginDestination(**journey("NYC", "MAD", "2027-05-10"))
IN_MADRID = StayQuestion(city="MAD", check_in=ARRIVE, check_out=DEPART, rooms=1)
A_BABY_AND_A_CHILD = [Child(age=1, own_seat=False), Child(age=7, own_seat=True)]


async def test_the_airline_answers_the_planners_search():
    offers = await suppliers_clients.airline().search(TO_MADRID, 2, [], max_stops=1)

    assert {offer.stops for offer in offers} == {0, 1}
    assert all(offer.segments[0].origin in ("JFK", "EWR") for offer in offers)
    assert all(offer.segments[-1].destination == "MAD" for offer in offers)
    assert all(offer.arrives > offer.departs and offer.price.amount > 0 for offer in offers)


async def test_a_family_pays_the_airline_by_passenger_type():
    couple = await suppliers_clients.airline().search(TO_MADRID, 2, [], max_stops=0)
    family = await suppliers_clients.airline().search(TO_MADRID, 2, A_BABY_AND_A_CHILD, 0)

    assert family[0].offer_id.endswith("2ADT1CHD1INF")
    assert couple[0].price.amount < family[0].price.amount < 2 * couple[0].price.amount


async def test_the_hotels_answer_the_planners_search():
    offers = await suppliers_clients.hotels().availability(IN_MADRID, 2, A_BABY_AND_A_CHILD)

    assert offers
    assert all(offer.city == "MAD" and offer.rooms_left >= 1 for offer in offers)
    assert all(offer.room == "family" for offer in offers)  # three guests, the baby in a cot
    assert all((offer.check_in, offer.check_out) == (ARRIVE, DEPART) for offer in offers)
    assert all(1 <= offer.stars <= 5 for offer in offers)


def graph(model: FakeModel):
    return build_graph(
        ask=model,
        airline=suppliers_clients.airline(),
        hotels=suppliers_clients.hotels(),
        hydration=NoHydration(),
    )


async def test_the_graph_plans_a_ticket_across_its_window_on_the_airlines_offers():
    one_way = flights(journey("SAO", "NBO", "2027-07-02", days_before=2, days_after=2))

    state = await graph(FakeModel()).ainvoke({"request": request(one_way)}, config={"configurable": {"thread_id": "[1,1]"}})  # fmt: skip

    plan = state["plan"]
    assert plan.alternatives and plan.unavailable_reason is None
    cheapest = next(a for a in plan.alternatives if a.basis == "cheapest")
    (out,) = cheapest.offered.flights
    assert out.segments[0].departs.date() == date(2027, 7, 2)  # on the date asked for
    assert out.segments[-1].destination == "NBO"
    assert out.offer.supplier == "Airline Reservation System"
    days = [a.offered.flights[0].segments[0].departs.date() for a in plan.alternatives]
    asked = date(2027, 7, 2)
    on_the_day = days.count(asked)
    assert days[:on_the_day] == [asked] * on_the_day  # the date asked for first
    assert set(days) == {asked + timedelta(days=n) for n in range(-2, 3)}  # then each other day


async def test_the_graph_plans_a_stay_on_the_hotels_offers():
    state = await graph(FakeModel()).ainvoke(
        {"request": request(stay("NBO", "2027-07-02", "2027-07-09"), item=2)},
        config={"configurable": {"thread_id": "[1,2]"}},
    )

    plan = state["plan"]
    assert plan.alternatives
    assert {a.offered.city for a in plan.alternatives} == {"NBO"}
    assert plan.alternatives[0].offered.offer.supplier == "Hotel Reservation System"
