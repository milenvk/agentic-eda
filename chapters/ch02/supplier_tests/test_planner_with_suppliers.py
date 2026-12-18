"""The Planner's clients against the two running simulators, over the network.

Each component's own suite tests its side of the conversation against a stand-in. This
suite is where the two sides meet: it runs in the Planner's image, with both simulators
up, and needs no Kafka and no model: a scripted model answers each step.
"""

import asyncio
import itertools
from datetime import date, timedelta
from decimal import Decimal
from string import Formatter

from conftest import (
    FakeModel,
    flights,
    holding,
    journey,
    ordering,
    predicate,
    ranked,
    request,
    stay,
    translated,
)

from planner import notes, suppliers_clients
from planner.candidates import label
from planner.graph import build_graph
from planner.suppliers import StayQuestion
from travel_agency.events.planning import Child, OriginDestination

ARRIVE, DEPART = date(2027, 5, 10), date(2027, 5, 13)
TO_MADRID = OriginDestination(**journey("NYC", "MAD", "2027-05-10"))
IN_MADRID = StayQuestion(city="MAD", check_in=ARRIVE, check_out=DEPART, rooms=1)
A_BABY_AND_A_CHILD = [Child(age=1, own_seat=False), Child(age=7, own_seat=True)]


async def test_the_airline_answers_the_planners_search():
    offers = await suppliers_clients.airline().search(TO_MADRID, 2, [])

    journeys = [offer.itineraries[0] for offer in offers]
    assert {j.stops for j in journeys} == {0, 1}
    assert all(j.segments[0].origin in ("JFK", "EWR") for j in journeys)
    assert all(j.segments[-1].destination == "MAD" for j in journeys)
    assert all(j.arrives > j.departs for j in journeys) and all(o.price.amount > 0 for o in offers)
    assert len({offer.airline for offer in offers}) >= 5  # a long-haul route, several airlines


async def test_the_airline_answers_the_planners_search_for_return_offers():
    back = OriginDestination(**journey("MAD", "NYC", "2027-05-17"))

    offers = await suppliers_clients.airline().search_return([TO_MADRID, back], 2, [])

    assert offers and all(len(offer.itineraries) == 2 for offer in offers)
    assert all(
        {s.carrier for i in offer.itineraries for s in i.segments} == {offer.airline}
        for offer in offers
    )
    assert all(offer.itineraries[1].departs > offer.itineraries[0].arrives for offer in offers)


async def test_a_family_pays_the_airline_by_passenger_type():
    couple = await suppliers_clients.airline().search(TO_MADRID, 2, [])
    family = await suppliers_clients.airline().search(TO_MADRID, 2, A_BABY_AND_A_CHILD)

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
    )


async def test_the_graph_plans_a_journey_across_its_window_on_the_airlines_offers():
    one_way = flights(journey("SAO", "NBO", "2027-07-02", days_before=2, days_after=2))

    state = await graph(FakeModel()).ainvoke(
        {"request": request(one_way)}, config={"configurable": {"thread_id": "[1,1]"}}
    )

    plan = state["plan"]
    assert plan.alternatives and plan.unavailable_reason is None
    cheapest, fare = holding(plan, "cheapest")
    (ticket,) = fare.tickets  # one journey: one one-way ticket
    (out,) = cheapest.offered.journeys
    assert ticket.journeys == [1]
    assert out.segments[0].departs.date() == date(2027, 7, 2)  # on the date asked for
    assert out.segments[-1].destination == "NBO"
    assert ticket.offer.supplier == "Airline Reservation System"
    days = {a.offered.journeys[0].segments[0].departs.date() for a in plan.alternatives}
    assert len(days) > 1 and days <= {date(2027, 7, 2) + timedelta(days=n) for n in range(-2, 3)}


async def test_the_graph_plans_a_stay_on_the_hotels_offers():
    state = await graph(FakeModel()).ainvoke(
        {"request": request(stay("NBO", "2027-07-02", "2027-07-09"))},
        config={"configurable": {"thread_id": "[1,2]"}},
    )

    plan = state["plan"]
    assert plan.alternatives
    assert {a.offered.city for a in plan.alternatives} == {"NBO"}
    assert plan.alternatives[0].fares[0].offer.supplier == "Hotel Reservation System"


# The pipeline on the airline's real offers


def journeys_of(alternative, fare=None) -> list:
    """Each journey's flights in travel order, with the ticket of a fare covering it, the
    first fare's where none is named."""
    fare = fare or alternative.fares[0]
    ticket_of = {n: ticket for ticket in fare.tickets for n in ticket.journeys}
    return [(j, ticket_of[j.journey]) for j in alternative.offered.journeys]


def same_flights(alternative, fare=None) -> tuple:
    """A fare's flights and fare conditions: what two ways of buying the same flights share."""
    return tuple(
        (tuple((s.carrier, s.number, s.departs) for s in j.segments), ticket.fare_conditions)
        for j, ticket in journeys_of(alternative, fare)
    )


def shape(fare) -> list[list[int]]:
    """The journeys of each ticket of a fare, such as [[1, 3], [2]]."""
    return [list(ticket.journeys) for ticket in fare.tickets]


def flown(alternative, ticket) -> list:
    """The flights of each journey of a ticket."""
    return [alternative.offered.journeys[n - 1] for n in ticket.journeys]


async def every_way(
    out: list[date], back: list[date], origin="LON", destination="LIS"
) -> list[tuple]:
    """By brute force over the airline's answers: every way of flying a round trip, as (total,
    tickets, offers), each return ticket as sold and each pair of one-way tickets lining up."""
    airline = suppliers_clients.airline()

    def on(a, b, day) -> OriginDestination:
        return OriginDestination(origin=a, destination=b, departure_date=day)

    outs = sum(
        await asyncio.gather(*(airline.search(on(origin, destination, d), 1, []) for d in out)), []
    )
    backs = sum(
        await asyncio.gather(*(airline.search(on(destination, origin, d), 1, []) for d in back)), []
    )
    pairs = [(a, b) for a in out for b in back if b >= a]
    returns = sum(
        await asyncio.gather(
            *(
                airline.search_return(
                    [on(origin, destination, a), on(destination, origin, b)], 1, []
                )
                for a, b in pairs
            )
        ),
        [],
    )
    found = [(r.price.amount, 1, (r,)) for r in returns]
    found += [
        (o.price.amount + b.price.amount, 2, (o, b))
        for o in outs
        for b in backs
        if b.itineraries[0].departs > o.itineraries[0].arrives
    ]
    return found


def legs(offers: tuple) -> list:
    return [i for offer in offers for i in offer.itineraries]


async def planned(model: FakeModel, wanted, thread="[1,1]"):
    state = await graph(model).ainvoke(
        {"request": request(wanted, adults=1)}, config={"configurable": {"thread_id": thread}}
    )
    return state["plan"]


async def test_a_flexible_round_trips_best_ticket_by_a_stated_wish_is_ranked_and_first_in_the_plan():
    """'Nonstop only; the cheaper the better, the day matters little', translated perfectly."""
    window = flights(
        journey("LON", "LIS", "2027-05-06", 2, 2), journey("LIS", "LON", "2027-05-10", 2, 2)
    )
    days_out = [date(2027, 5, 4) + timedelta(days=n) for n in range(5)]
    days_back = [date(2027, 5, 8) + timedelta(days=n) for n in range(5)]
    ways = await every_way(days_out, days_back)
    nonstop = [t for t in ways if all(i.stops == 0 for i in legs(t[2]))]
    total, tickets, offers = min(nonstop, key=lambda t: (t[0], t[1]))
    out, back = legs(offers)
    fare = label(tuple(offer.fare for offer in offers for _ in offer.itineraries))
    model = FakeModel()
    model.translation = translated(
        hard=[predicate("stops", "==", "0", reading="nonstop only")],
        order=[ordering("total", reading="the cheaper the better")],
        does_not_matter=["day"],
    )
    shown = []

    def rank(lines: str):
        shown.append(lines)
        row = next(
            line
            for line in lines.splitlines()
            if f"out {out.segments[0].carrier}{out.segments[0].number} " in line
            and f"back {back.segments[0].carrier}{back.segments[0].number} " in line
            and f"{out.departs.date()} to " in line
            and f"to {back.departs:%a} {back.departs.date()}" in line
        )
        return [ranked(row.split(" ")[0], fare)]

    model.rank = rank

    plan = await planned(model, window)

    listed = len(shown[0].splitlines())
    # more rows open than ranked: the cut
    assert 1 < listed < 60 and " open, code kept the " in plan.note
    first = plan.alternatives[0]
    assert first.fares[0].total.amount == total and len(first.fares[0].tickets) == tickets
    assert [j.segments[0].departs for j, _ in journeys_of(first)] == [out.departs, back.departs]
    assert first.rationale.startswith(f"Ranked 1 of {listed}")


def departure_bands(alternatives) -> set[tuple[int, int]]:
    """Each journey's departure times of day, in bands of three hours of the travel day, which
    starts at 04:00."""
    departures = [
        (j.journey, j.segments[0].departs) for a in alternatives for j, _ in journeys_of(a)
    ]
    return {
        (journey, ((at.hour * 60 + at.minute - 240) % 1440 + 240) // 180)
        for journey, at in departures
    }


def pairs_of_days(alternatives) -> set[tuple[date, ...]]:
    return {tuple(j.segments[0].departs.date() for j, _ in journeys_of(a)) for a in alternatives}


async def test_the_plan_of_a_wide_window_shows_more_times_of_day_and_pairs_of_days_than_the_rows_ranked():
    """A round trip with a window of two days either way and no wish: thousands of rows are
    open, and the rows shown to the ranking hold the plan's first places. The places left go
    to choice for the Booking agent: the plan holds every pair of days of the window."""
    window = flights(
        journey("LON", "LIS", "2027-05-06", 2, 2), journey("LIS", "LON", "2027-05-10", 2, 2)
    )
    model = FakeModel()
    shown = []
    model.rank = lambda lines: shown.append(lines) or []

    plan = await planned(model, window)

    listed = len(shown[0].splitlines())
    ranked_rows = plan.alternatives[:listed]
    assert 1 < listed < 60 and len(plan.alternatives) == 64
    assert len(departure_bands(plan.alternatives)) > len(departure_bands(ranked_rows))
    assert len(pairs_of_days(plan.alternatives)) > len(pairs_of_days(ranked_rows))
    assert len(pairs_of_days(plan.alternatives)) == 25
    # the sentence's fixed opening, read from the Planner's own constant, then its places
    opening = next(Formatter().parse(notes.FILLED))[0]
    assert f"{opening}64 alternatives: one choice for each departure time of day" in plan.note


async def test_two_one_way_tickets_of_two_airlines_cheaper_than_every_return_ticket_win():
    """On these days LON to LIS is cheapest as NV out and BX back: 236.47, below every return."""
    wanted = flights(journey("LON", "LIS", "2027-05-03"), journey("LIS", "LON", "2027-05-07"))
    ways = await every_way([date(2027, 5, 3)], [date(2027, 5, 7)])
    cheapest_return = min(t[0] for t in ways if t[1] == 1)

    plan = await planned(FakeModel(), wanted)

    cheapest, fare = holding(plan, "cheapest")
    out, back = fare.tickets
    assert shape(fare) == [[1], [2]] and out.offer.offer_id != back.offer.offer_id
    # two airlines
    out_flown, back_flown = cheapest.offered.journeys
    assert out_flown.segments[0].carrier != back_flown.segments[0].carrier
    assert fare.total.amount == out.offer.price.amount + back.offer.price.amount < cheapest_return
    assert fare.total.amount == min(t[0] for t in ways)


async def test_a_return_ticket_cheaper_than_its_own_one_way_tickets_appears_once_as_a_single_ticket():
    wanted = flights(journey("LON", "LIS", "2027-05-03"), journey("LIS", "LON", "2027-05-07"))
    ways = await every_way([date(2027, 5, 3)], [date(2027, 5, 7)])
    one_ways = {
        tuple((s.carrier, s.number, s.departs) for s in legs(t[2])[0].segments)
        + (t[2][0].fare,): t[2][0]
        for t in ways
        if t[1] == 2
    }
    one_ways |= {
        tuple((s.carrier, s.number, s.departs) for s in legs(t[2])[1].segments)
        + (t[2][1].fare,): t[2][1]
        for t in ways
        if t[1] == 2
    }

    plan = await planned(FakeModel(), wanted)

    fares = [(a, f) for a in plan.alternatives for f in a.fares]
    returns = [(a, f) for a, f in fares if len(f.tickets) == 1]
    assert returns
    for alternative, one in returns:
        (ticket,) = one.tickets  # one offer, both journeys
        fare = ticket.offer.offer_id.split("-")[-2]
        parts = [
            one_ways[tuple((s.carrier, s.number, s.departs) for s in j.segments) + (fare,)]
            for j in flown(alternative, ticket)
        ]
        assert one.total.amount <= sum(p.price.amount for p in parts)  # cheaper, or equal
    assert len({same_flights(a, f) for a, f in fares}) == len(fares)  # each once


async def test_on_a_sale_day_the_two_one_way_tickets_win_over_the_return_ticket():
    """BX sells LON to LIS on sale from 7 to 16 May 2027, its one-way tickets below its return."""
    wanted = flights(journey("LON", "LIS", "2027-05-10"), journey("LIS", "LON", "2027-05-13"))
    ways = await every_way([date(2027, 5, 10)], [date(2027, 5, 13)])
    bx_returns = [t for t in ways if t[1] == 1 and t[2][0].airline == "BX"]
    bx_pairs = {
        (legs(t[2])[0].departs, legs(t[2])[1].departs, t[2][0].fare): t[0]
        for t in ways
        if t[1] == 2 and {o.airline for o in t[2]} == {"BX"} and t[2][0].fare == t[2][1].fare
    }
    assert all(
        bx_pairs[(legs(r[2])[0].departs, legs(r[2])[1].departs, r[2][0].fare)] < r[0]
        for r in bx_returns
    )
    model = FakeModel()
    model.translation = translated(hard=[predicate("airline", "==", "BX")])

    plan = await planned(model, wanted)

    fares = [f for a in plan.alternatives for f in a.fares]
    assert plan.alternatives and {len(f.tickets) for f in fares} == {2}
    assert all(f.total.amount == sum(t.offer.price.amount for t in f.tickets) for f in fares)
    assert Decimal(0) < min(f.total.amount for f in fares)


# Three and four journeys: every way of dividing them into tickets, on the airline's offers


def lining_up(*choices) -> bool:
    flown = [i for offer in choices for i in offer.itineraries]
    return all(b.departs > a.arrives for a, b in zip(flown, flown[1:]))


async def test_three_journeys_are_cheapest_as_a_return_ticket_with_a_one_way_ticket_between_its_journeys():
    """New York to Madrid on 6 May 2027, Madrid to Lisbon on the 9th, Lisbon home on the 13th:
    WW's return ticket from New York to Madrid and home from Lisbon, with NV's one-way ticket
    from Madrid to Lisbon between its journeys, below every ticket of all three journeys and
    every three one-way tickets."""
    days = [date(2027, 5, 6), date(2027, 5, 9), date(2027, 5, 13)]
    routes = [("NYC", "MAD"), ("MAD", "LIS"), ("LIS", "NYC")]
    asked = [
        OriginDestination(origin=a, destination=b, departure_date=d)
        for (a, b), d in zip(routes, days)
    ]
    airline = suppliers_clients.airline()
    single = await airline.search_return(asked, 1, [])
    one_ways = await asyncio.gather(*(airline.search(j, 1, []) for j in asked))
    three_one_ways = min(
        sum(o.price.amount for o in c) for c in itertools.product(*one_ways) if lining_up(*c)
    )

    plan = await planned(
        FakeModel(), flights(*[journey(a, b, str(d)) for (a, b), d in zip(routes, days)])
    )

    cheapest, fare = holding(plan, "cheapest")
    assert shape(fare) == [[1, 3], [2]]
    around, between = fare.tickets
    assert (
        flown(cheapest, around)[0].segments[0].carrier == "WW"
        and flown(cheapest, between)[0].segments[0].carrier == "NV"
    )
    assert (
        fare.total.amount
        == around.offer.price.amount + between.offer.price.amount
        == Decimal("495.60")
    )
    assert (
        fare.total.amount < min(o.price.amount for o in single)
        and fare.total.amount < three_one_ways
    )


async def test_four_journeys_are_planned_with_two_return_tickets_one_inside_the_other():
    """New York to Lisbon on 12 May 2027 and home on the 21st, with Lisbon to Madrid and back
    (the 14th and the 17th) inside: WW's return ticket around LP's, 589.34. The offers make
    more candidates than the bound, so the one-way tickets are reduced first: the nested
    returns hold none and stay."""
    days = [date(2027, 5, 12), date(2027, 5, 14), date(2027, 5, 17), date(2027, 5, 21)]
    routes = [("NYC", "LIS"), ("LIS", "MAD"), ("MAD", "LIS"), ("LIS", "NYC")]
    wanted = flights(*[journey(a, b, str(d)) for (a, b), d in zip(routes, days)])
    model = FakeModel()
    model.translation = translated(order=[ordering("total", reading="the cheaper the better")])

    plan = await planned(model, wanted)

    cheapest, fare = holding(plan, "cheapest")
    assert shape(fare) == [[1, 4], [2, 3]]
    outer, inner = fare.tickets
    assert (
        flown(cheapest, outer)[0].segments[0].carrier == "WW"
        and flown(cheapest, inner)[0].segments[0].carrier == "LP"
    )
    assert fare.total.amount == Decimal("589.34")
    assert "more than the 250,000 built for one item" in plan.note
