"""Chapter-level tests: what the customer channel publishes in each act, and how it reads what
comes back."""

import asyncio
import re
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal

import change_of_mind
import customer_channel
import pytest
from change_of_mind import raise_by, raised, reason, rounded_up
from customer_channel import (
    ANSWER_WITHIN,
    CITY_NAMES,
    CUSTOMER_ID,
    EVERYTHING_AT_MOST,
    LISBON,
    LISBON_AT_MOST,
    ON_EVERYTHING,
    ON_LISBON,
    PROPOSAL_WITHIN,
    TRIP_WITHIN,
    WISHES,
    Conversation,
    choose,
    coverage_words,
    day_words,
    first_day,
    in_words,
    plan_request_lines,
    proposal_lines,
    selection,
    the_trip,
)
from rejected_request import out_of_order

from agentic_eda.broker import WireEvent
from travel_agency import event_types
from travel_agency.events.booking import Budget, ProposalReady, TripCreated, TripRequested
from travel_agency.events.planning import PlanRequested


class RecordingBroker:
    def __init__(self) -> None:
        self.published: list[WireEvent] = []
        self.subscribed: list[str] = []

    async def publish(self, event_type, source, data, id=None, attributes=None) -> WireEvent:
        event = WireEvent(
            id=id or f"e-{len(self.published)}",
            type=event_type,
            source=source,
            data=data,
            **attributes,
        )
        self.published.append(event)
        return event

    async def subscribe(self, event_type, handler) -> None:
        self.subscribed.append(event_type)
        self.handler = handler


class AnsweringBroker(RecordingBroker):
    """A broker answering each request of the script with the events given for its type, in
    their order, under the request's `correlationid`."""

    def __init__(self, answers: dict) -> None:
        super().__init__()
        self.answers = answers

    async def publish(self, event_type, source, data, id=None, attributes=None) -> WireEvent:
        event = await super().publish(event_type, source, data, id=id, attributes=attributes)
        for n, (answer_type, answer_data) in enumerate(self.answers.get(event_type, [])):
            answer = WireEvent(
                id=f"{event.id}-{n}",
                type=answer_type,
                source="BookingAgent",
                data=answer_data(event) if callable(answer_data) else answer_data,
                correlationid=event.correlationid,
            )
            await self.handler(answer)
        return event

    async def run(self) -> None:
        await asyncio.Event().wait()  # reads until the script hangs up


def usd(amount) -> dict:
    return {"amount": str(amount), "currency": "USD"}


STAY = {
    "kind": "stay",
    "city": "LIS",
    "hotel": "Casa do Bairro",
    "stars": 4,
    "area": "Alfama, quiet",
    "amenities": ["pool"],
    "rooms": 2,
    "check_in": "2027-05-13",
    "check_out": "2027-05-17",
}
STAY_FARE = {
    "kind": "stay",
    "room": "double",
    "rate_plan": "ADVANCE",
    "cancellation": "no refund",
    "offer": None,
    "backup": None,
    "total": usd("1451.92"),
    "bases": [],
    "breaks": [],
}


def option(rank: int, gives_up=(), broken=(), stay=STAY) -> dict:
    pick = {"item": LISBON, "offered": stay, "fare": STAY_FARE}
    return {
        "rank": rank,
        "label": f"option {rank}",
        "rationale": "as read",
        "picks": [pick],
        "total": usd("3206.44"),
        "gives_up": list(gives_up),
        "broken_limits": list(broken),
    }


def proposal(*options: dict, suggestions=()) -> ProposalReady:
    return ProposalReady.model_validate(
        {
            "trip_id": 1,
            "customer_id": CUSTOMER_ID,
            "proposal": 1,
            "proposal_reference": "4SZLCW-1",
            "requirements_revision": 1,
            "itineraries": list(options),
            "suggestions": list(suggestions),
        }
    )


PLAN_REQUEST = {
    "trip_id": 7,
    "item": LISBON,
    "request_id": "7-5",
    "wanted": {"kind": "stay", "city": "LIS", "check_in": "2027-05-13", "check_out": "2027-05-17"},
    "adults": 2,
    "children": [],
    "price": {"at_most": {"amount": usd(1000), "firm": False}},
    "preferences": "The parties' wishes that apply to this item:\n  1. a hotel with a pool",
}
NO_POOL = {**STAY, "hotel": "Pátio das Andorinhas", "amenities": ["parking"]}


def passed(by: str, covers=ON_LISBON) -> dict:
    """A soft highest total passed, of the budget on the Lisbon hotel unless another is named:
    the one on the whole trip."""
    limit = usd("1000.00") if covers == ON_LISBON else usd("4500.00")
    return {"covers": covers.model_dump(), "end": "at_most", "limit": limit, "by": usd(by)}


PASSED = passed("451.92")


def test_the_trip_starts_on_the_first_sunday_twenty_one_weeks_or_more_from_today():
    assert first_day(date(2026, 12, 12)) == date(2027, 5, 9)  # a Saturday: 21 weeks and a day
    assert first_day(date(2027, 3, 3)) == date(2027, 8, 1)  # a Wednesday: 21 weeks and 4 days
    assert first_day(date(2026, 12, 13)) == date(2027, 5, 9)  # a Sunday: 21 weeks exactly
    for today in (date(2026, 12, 12), date(2027, 3, 3), date.today()):
        start = first_day(today)
        assert start.weekday() == 6 and 147 <= (start - today).days < 154


def test_the_trip_is_anna_and_davids_five_items_on_fixed_dates():
    trip = the_trip(conversation_id="conv-1", today=date(2026, 12, 12))
    assert [(p.party, p.name, p.adults, p.children) for p in trip.parties] == [
        (1, "Anna", 1, []),
        (2, "David", 1, []),
    ]
    flights = [item for item in trip.items if item.wanted.kind == "flights"]
    flown = [
        [(j.origin, j.destination, j.departure_date.day) for j in f.wanted.journeys]
        for f in flights
    ]
    assert flown == [
        [("NYC", "MAD", 9), ("LIS", "NYC", 17)],
        [("LON", "MAD", 10), ("LIS", "LON", 17)],
        [("MAD", "LIS", 13)],
    ]
    assert [[p.party for p in f.parties] for f in flights] == [[1], [2], [1, 2]]
    stays = [
        (i.item, i.wanted.city, i.wanted.check_in.day, i.wanted.check_out.day)
        for i in trip.items
        if i.wanted.kind == "stay"
    ]
    assert stays == [(4, "MAD", 10, 13), (LISBON, "LIS", 13, 17)]
    assert [item.item for item in trip.items] == [1, 2, 3, 4, 5]
    journeys = [j for f in flights for j in f.wanted.journeys]
    assert all(j.days_before is None and j.days_after is None for j in journeys)  # fixed dates
    assert the_trip(conversation_id="conv-1").items[0].wanted.journeys[0].departure_date == (
        first_day()
    )  # from today, so booking never finds a day past
    for code in [*(j.origin for j in journeys), *(j.destination for j in journeys)]:
        assert code in CITY_NAMES, code
    assert "trip_id" not in trip.model_dump()  # no trip exists yet


def test_the_first_act_holds_a_soft_budget_on_everything_and_the_wishes_of_both_parties():
    trip = the_trip(conversation_id="conv-1")
    (budget,) = trip.budgets
    assert budget.covers.kind == "everything" and budget.at_least is None
    assert (budget.at_most.amount.amount, budget.at_most.firm) == (EVERYTHING_AT_MOST, False)
    assert trip.preferences == WISHES
    assert "Anna" in WISHES and "David" in WISHES and "pool" in WISHES


def test_the_second_act_adds_a_soft_highest_total_on_the_lisbon_hotel_alone():
    trip = the_trip(conversation_id="conv-1", lisbon_limit=True)
    everything, lisbon = trip.budgets
    assert everything == the_trip(conversation_id="conv-1").budgets[0]
    assert (lisbon.covers.kind, lisbon.covers.items) == ("items", [LISBON])
    assert (lisbon.at_most.amount.amount, lisbon.at_most.firm, lisbon.at_least) == (
        LISBON_AT_MOST,
        False,
        None,
    )
    assert LISBON_AT_MOST == 1000  # a fixed amount, the same on every day the act runs
    for today in (date(2026, 12, 12), date(2027, 3, 3)):
        assert the_trip("c", lisbon_limit=True, today=today).budgets[1] == lisbon
    assert trip.items == the_trip(conversation_id="conv-1").items


@pytest.mark.parametrize(
    ("amount", "hundreds"),
    [("451.92", 500), ("400.00", 400), ("400.01", 500), ("0.01", 100), ("1127.10", 1200)],
)
def test_an_amount_is_rounded_up_to_the_next_hundred(amount, hundreds):
    assert rounded_up(Decimal(amount)) == hundreds


def test_the_customer_raises_the_limit_by_what_the_option_with_a_pool_passes_it_by(capsys):
    ready = proposal(
        option(1, gives_up=["a hotel with a pool in Lisbon"], stay=NO_POOL),
        option(2, broken=[passed("130.00", covers=ON_EVERYTHING), PASSED]),
    )
    assert raise_by(ready) == 500  # 451.92 rounded up: the whole trip's entry is not the hotel's
    assert capsys.readouterr().out == ""
    assert reason(500) == "We can spend 500 more on the hotel in Lisbon: the pool matters to us."
    assert reason(1200).startswith("We can spend 1,200 more")


def test_of_several_options_with_a_pool_passing_the_limit_the_least_amount_is_raised():
    ready = proposal(option(1, broken=[passed("812.40")]), option(2, broken=[PASSED]))
    assert raise_by(ready) == 500


def test_with_no_option_with_a_pool_passing_the_limit_the_script_says_so_and_takes_the_least(
    capsys,
):
    ready = proposal(
        option(1, broken=[passed("260.00")], stay=NO_POOL),
        option(2, broken=[passed("51.92")], stay=NO_POOL),
        option(3, broken=[passed("700.00", covers=ON_EVERYTHING)]),  # a pool, past the trip's
    )
    assert raise_by(ready) == 100
    assert "No option with a hotel with a pool in Lisbon passes" in capsys.readouterr().out


def test_with_no_option_passing_the_limit_there_is_nothing_to_raise():
    ready = proposal(
        option(1, stay=NO_POOL), option(2, broken=[passed("700.00", covers=ON_EVERYTHING)])
    )
    assert raise_by(ready) is None


def test_the_change_raises_the_lisbon_limit_by_the_amount_and_changes_nothing_else():
    request = the_trip(conversation_id="conv-1", lisbon_limit=True)
    limit = request.budgets[1].at_most.amount.amount
    created = TripCreated(
        trip_id=7,
        customer_id=CUSTOMER_ID,
        trip_reference="X",
        conversation_id="conv-1",
        requirements=request,
        requirements_revision=1,
    )
    ready = proposal(option(1, broken=[PASSED])).model_copy(
        update={"trip_id": 7, "requirements_revision": 1}
    )

    change = raised(created, ready, 500)

    assert (change.trip_id, change.customer_id, change.requirements_revision) == (7, CUSTOMER_ID, 1)
    everything, lisbon = change.requirements.budgets
    assert lisbon.at_most.amount.amount == limit + 500 == 1500 and not lisbon.at_most.firm
    assert lisbon.covers == created.requirements.budgets[1].covers
    assert everything == created.requirements.budgets[0]
    before = created.requirements.model_dump(exclude={"budgets"})
    assert change.requirements.model_dump(exclude={"budgets"}) == before
    assert change.reason == reason(500)


async def test_the_second_act_counts_the_plan_requests_following_the_change(monkeypatch, capsys):
    """The plan request of the change may arrive before `booking.TripChanged`, since the two are
    published on different topics: the act counts it all the same, and none of the first five."""

    def created(request: WireEvent) -> dict:
        trip = TripRequested.model_validate(request.data)
        return TripCreated(
            trip_id=1,
            customer_id=CUSTOMER_ID,
            trip_reference="4SZLCW",
            conversation_id=trip.conversation_id,
            requirements=trip,
            requirements_revision=1,
        ).model_dump(mode="json")

    first = proposal(option(1, broken=[PASSED]))
    second = first.model_copy(
        update={"proposal": 2, "proposal_reference": "4SZLCW-2", "requirements_revision": 2}
    )
    planned = [
        (
            event_types.PLAN_REQUESTED,
            {**PLAN_REQUEST, "trip_id": 1, "item": n, "request_id": f"1-{n}"},
        )
        for n in range(1, 6)
    ]
    broker = AnsweringBroker(
        {
            event_types.TRIP_REQUESTED: [
                (event_types.TRIP_CREATED, created),
                *planned,
                (event_types.PROPOSAL_READY, first.model_dump(mode="json")),
            ],
            event_types.TRIP_CHANGE_REQUESTED: [
                (event_types.PLAN_REQUESTED, {**PLAN_REQUEST, "trip_id": 1, "request_id": "1-6"}),
                (event_types.TRIP_CHANGED, {"trip_id": 1}),
                (event_types.PROPOSAL_READY, second.model_dump(mode="json")),
            ],
            event_types.OPTION_SELECTION_REQUESTED: [
                (event_types.ITINERARY_APPROVED, {"proposal_reference": "4SZLCW-2"}),
            ],
        }
    )

    @asynccontextmanager
    async def connected(*_, **__):
        yield broker

    monkeypatch.setattr(change_of_mind, "event_broker", connected)

    await change_of_mind.main()

    shown = capsys.readouterr().out
    assert 'The customer writes: "We can spend 500 more on the hotel in Lisbon' in shown
    (change,) = [e for e in broker.published if e.type == event_types.TRIP_CHANGE_REQUESTED]
    lisbon = change.data["requirements"]["budgets"][1]["at_most"]["amount"]
    assert Decimal(lisbon["amount"]) == LISBON_AT_MOST + 500
    assert "1 plan request(s) after the change, for item(s) 5." in shown
    assert "option 1 of 4SZLCW-2 is approved" in shown


async def test_with_no_option_passing_the_limit_the_second_act_stops_and_changes_nothing(
    monkeypatch, capsys
):
    def created(request: WireEvent) -> dict:
        trip = TripRequested.model_validate(request.data)
        return TripCreated(
            trip_id=1,
            customer_id=CUSTOMER_ID,
            trip_reference="4SZLCW",
            conversation_id=trip.conversation_id,
            requirements=trip,
            requirements_revision=1,
        ).model_dump(mode="json")

    first = proposal(option(1, stay=NO_POOL))
    broker = AnsweringBroker(
        {
            event_types.TRIP_REQUESTED: [
                (event_types.TRIP_CREATED, created),
                (event_types.PROPOSAL_READY, first.model_dump(mode="json")),
            ],
        }
    )

    @asynccontextmanager
    async def connected(*_, **__):
        yield broker

    monkeypatch.setattr(change_of_mind, "event_broker", connected)

    await change_of_mind.main()

    assert "no option of the proposal passes the limit on the Lisbon hotel" in (
        capsys.readouterr().out
    )
    assert [e.type for e in broker.published] == [event_types.TRIP_REQUESTED]


def test_the_fourth_acts_request_has_annas_journeys_out_of_order_and_nothing_else_changed():
    good = the_trip(conversation_id="conv-1")
    bad = out_of_order(good)
    journeys = bad.items[0].wanted.journeys
    assert journeys[0].departure_date > journeys[1].departure_date  # the way home first
    assert bad.items[1:] == good.items[1:] and bad.budgets == good.budgets
    assert good.items[0].wanted.journeys[0].origin == "NYC"  # the request given is left alone


async def test_a_request_is_keyed_by_the_customer_and_labelled_with_the_workflow():
    broker = RecordingBroker()
    conversation = Conversation(broker)
    request = await conversation.say(the_trip(conversation_id="conv-1"))

    assert request.type == event_types.TRIP_REQUESTED
    assert request.partitionkey == str(CUSTOMER_ID)  # no trip yet: the customer is the subject
    assert request.correlationid == conversation.correlation_id
    assert TripRequested.model_validate(request.data).conversation_id == "conv-1"


async def test_a_selection_names_the_proposal_and_the_rank_and_is_keyed_by_the_trip():
    broker = RecordingBroker()
    conversation = Conversation(broker)
    chosen = selection(proposal(option(1), option(2)).model_copy(update={"trip_id": 7}), rank=2)
    sent = await conversation.say(chosen, caused_by="r-1")

    assert sent.type == event_types.OPTION_SELECTION_REQUESTED and sent.partitionkey == "7"
    assert (chosen.trip_id, chosen.customer_id, chosen.proposal, chosen.rank) == (
        7,
        CUSTOMER_ID,
        1,
        2,
    )
    assert sent.causationid == "r-1"


async def test_the_channel_hears_booking_and_planning_for_its_own_workflow_only():
    broker = RecordingBroker()
    conversation = Conversation(broker)
    await conversation.listen()
    assert {
        event_types.TRIP_CREATED,
        event_types.PROPOSAL_READY,
        event_types.PLAN_REQUESTED,
    } <= set(broker.subscribed)
    written = {
        event_types.TRIP_REQUESTED,
        event_types.OPTION_SELECTION_REQUESTED,
        event_types.TRIP_CHANGE_REQUESTED,
    }
    assert not written & set(broker.subscribed)  # its own words, not booking's

    def created(correlation: str) -> WireEvent:
        return WireEvent(
            id="c",
            type=event_types.TRIP_CREATED,
            source="BookingAgent",
            data={"trip_id": 1},
            correlationid=correlation,
        )

    await broker.handler(created("another-workflow"))
    await broker.handler(created(conversation.correlation_id))
    heard = await conversation.hear(event_types.TRIP_CREATED, within=1)
    assert heard.correlationid == conversation.correlation_id
    assert conversation.arrived.empty()


async def test_hearing_shows_the_events_on_the_way_and_returns_the_one_waited_for(capsys):
    broker = RecordingBroker()
    conversation = Conversation(broker)
    await conversation.listen()
    planned = WireEvent(
        id="p",
        type=event_types.PLAN_REQUESTED,
        source="BookingAgent",
        data=PLAN_REQUEST,
        correlationid=conversation.correlation_id,
    )
    ready = WireEvent(
        id="r",
        type=event_types.PROPOSAL_READY,
        source="BookingAgent",
        data={},
        correlationid=conversation.correlation_id,
    )
    await broker.handler(planned)
    await broker.handler(ready)

    heard = await conversation.hear(event_types.PROPOSAL_READY, within=1)

    assert heard.id == "r" and conversation.passed == [planned]
    shown = capsys.readouterr().out
    assert shown.count("RECEIVED") == 2 and "    1. a hotel with a pool" in shown


async def test_hearing_nothing_within_the_limit_says_what_was_awaited_and_stops(
    monkeypatch, capsys
):
    monkeypatch.setattr(customer_channel, "TICK", 0.01)
    conversation = Conversation(RecordingBroker())
    with pytest.raises(SystemExit) as stopped:
        await conversation.hear(event_types.PROPOSAL_READY, within=0.03)
    assert stopped.value.code == 1
    assert "booking.ProposalReady" in capsys.readouterr().out


def test_the_wait_limits_follow_the_measured_times():
    # A scoping turn took about 5 s; a plan about 12 s an item, items planned at once; a trip's
    # scoping and proposing turns together 21 s at the median and 37 s at the 90th percentile.
    assert ANSWER_WITHIN < TRIP_WITHIN < PROPOSAL_WITHIN
    assert TRIP_WITHIN >= 5 * 6 and PROPOSAL_WITHIN >= 3 * (12 + 37) and ANSWER_WITHIN >= 10


def test_a_plan_request_is_shown_with_its_item_its_wishes_and_its_price_range():
    request = PlanRequested.model_validate(PLAN_REQUEST)
    shown = "\n".join(plan_request_lines(request))
    assert "item 5" in shown and "  1. a hotel with a pool" in shown
    assert "at most 1,000.00 USD, a liking" in shown


def test_the_options_are_shown_with_what_each_breaks_and_the_suggestions():
    suggestion = {
        "label": "Every date a day earlier",
        "summary": "Every item a day earlier.",
        "requirements": the_trip(conversation_id="c").model_dump(
            include={"parties", "items", "budgets", "preferences"}
        ),
    }
    ready = proposal(
        option(1),
        option(2, gives_up=["the pool in Lisbon"]),
        option(3, broken=[PASSED]),
        suggestions=[suggestion],
    )
    shown = "\n".join(proposal_lines(ready))

    assert "Proposal 4SZLCW-1" in shown and "1. option 1: 3,206.44 USD" in shown
    assert "breaks nothing" in shown
    assert "gives up: the pool in Lisbon" in shown
    assert "passes the soft limit on the stay in Lisbon, at most 1,000.00 USD, by 451.92 USD" in (
        shown
    )
    trip_wide = proposal(option(1, broken=[passed("9.00", ON_EVERYTHING)]))
    trip_wide = "\n".join(proposal_lines(trip_wide))
    assert "passes the soft limit on the whole trip, at most 4,500.00 USD, by 9.00 USD" in trip_wide
    assert "item 5: Casa do Bairro (4 stars), ADVANCE, 1,451.92 USD" in shown
    assert "Every date a day earlier: Every item a day earlier." in shown


def test_the_channel_chooses_the_first_option_breaking_nothing(capsys):
    ready = proposal(option(1, gives_up=["a quiet hotel"]), option(2), option(3))
    assert choose(ready) == 2


def test_with_no_option_breaking_nothing_the_channel_says_so_and_takes_the_first(capsys):
    ready = proposal(option(1, gives_up=["a quiet hotel"]), option(2, broken=[PASSED]))
    assert choose(ready) == 1
    assert "Every option of the proposal breaks something" in capsys.readouterr().out


def test_the_request_in_words_names_the_parties_the_items_and_the_budgets():
    trip = the_trip(conversation_id="c", lisbon_limit=True, today=date(2026, 12, 12))
    words = in_words(trip)
    assert "Anna" in words and "David" in words
    assert "New York to Madrid on 9 May 2027" in words and "a stay in Lisbon" in words
    assert f"New York to Madrid on {day_words(first_day())}" in in_words(the_trip("c"))
    # Named by what each covers, as the proposals name them: "passes the soft limit on the stay
    # in Lisbon".
    assert "  at most 4,500 USD on the whole trip, a liking" in words
    assert "  at most 1,000 USD on the stay in Lisbon, a liking" in words
    assert not re.search(r"budget \d", words)
    assert LISBON_AT_MOST < EVERYTHING_AT_MOST


def test_a_budget_is_named_by_what_it_covers_with_a_stay_named_by_its_city():
    """A trip holds no two budgets on the same items, so what a budget covers names it."""
    stays = {LISBON: "LIS", 3: "MAD"}
    assert coverage_words(ON_EVERYTHING, stays) == "the whole trip"
    assert coverage_words(ON_LISBON, stays) == "the stay in Lisbon"
    both = ON_LISBON.model_copy(update={"items": [3, LISBON, 1]})
    assert coverage_words(both, stays) == "item 1, the stay in Madrid and the stay in Lisbon"
    kinds = {"kind": "kinds", "kinds": ["stay", "flights"]}
    assert coverage_words(Budget(covers=kinds).covers, stays) == "the flights and the stays"
