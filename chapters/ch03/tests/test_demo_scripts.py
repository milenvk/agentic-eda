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
import second_thoughts
from change_of_mind import raise_by, raised, reason, rounded_up
from customer_channel import (
    ANNA,
    ANSWER_WITHIN,
    CITY_NAMES,
    CUSTOMER_ID,
    DAVID,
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
    wish_lines,
)
from rejected_request import out_of_order
from second_thoughts import LEAVING, NEW_WORDS, david_leaves, differences, new_words, without

from agentic_eda.broker import WireEvent
from agentic_eda.contracts import data_of, render_key
from travel_agency import event_types
from travel_agency.events.booking import (
    Budget,
    Items,
    Kinds,
    ProposalReady,
    TripChanged,
    TripChangeRequested,
    TripCreated,
    TripRequested,
    Wish,
)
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
        for n, (answer_type, answer_data, *more) in enumerate(self.answers.get(event_type, [])):
            attributes = more[0] if more else {}  # a plan request's subject and key
            answer = WireEvent(
                id=f"{event.id}-{n}",
                type=answer_type,
                source="BookingAgent",
                data=answer_data(event) if callable(answer_data) else answer_data,
                correlationid=event.correlationid,
                **attributes,
            )
            await self.handler(answer)
        return event

    async def run(self) -> None:
        await asyncio.Event().wait()  # reads until the script hangs up


class TurnByTurnBroker(AnsweringBroker):
    """A broker answering the requests of one type in turn: the first with the first list of
    events given for the type, the second with the second, and so on."""

    def __init__(self, turns: dict) -> None:
        super().__init__({})
        self.turns = {event_type: list(lists) for event_type, lists in turns.items()}

    async def publish(self, event_type, source, data, id=None, attributes=None) -> WireEvent:
        waiting = self.turns.get(event_type)
        self.answers = {event_type: waiting.pop(0)} if waiting else {}
        return await super().publish(event_type, source, data, id=id, attributes=attributes)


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


def given_up(words: str, *names: str) -> dict:
    """A wish given up by an option, as the event holds it: the wish asked by both parties, and
    the parties left without it by name, Anna (1) and David (2)."""
    asked = {"id": "w1", "words": words, "asked_by": [1, 2], "applies_to": {"kind": "trip"}}
    parties = [{"party": {"Anna": 1, "David": 2}[name], "name": name} for name in names]
    return {"wish": {**asked, "strength": "important"}, "parties": parties}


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
    "wanted": {"kind": "stay", "city": "LIS", "check_in": "2027-05-13", "check_out": "2027-05-17"},
    "adults": 2,
    "children": [],
    "price": {"at_most": {"amount": usd(1000), "firm": False}},
    "wishes": [{"words": "a hotel with a pool", "strength": "important", "judged": "item"}],
}


def plan_request(trip_id: int, item: int) -> tuple[str, dict, dict]:
    """A plan request scripted as Booking publishes it: its data built through the class, about
    its trip, and in the lane rendered by the library for the trip and the item meant."""
    data = data_of(PlanRequested.model_validate(PLAN_REQUEST))
    lane = {"subject": str(trip_id), "partitionkey": render_key((trip_id, item))}
    return event_types.PLAN_REQUESTED, data, lane


def heard_request(id: str, trip_id: int, item: int, correlation: str) -> WireEvent:
    """A scripted plan request as the channel hears it, in the workflow given."""
    event_type, data, lane = plan_request(trip_id, item)
    return WireEvent(
        id=id, type=event_type, source="BookingAgent", data=data, correlationid=correlation, **lane
    )


def lanes(trip_id: int, *items: int) -> str:
    """The lanes of a trip's plan requests for the items given, as the scripts print them."""
    return ", ".join(render_key((trip_id, item)) for item in items)


NO_POOL = {**STAY, "hotel": "Pátio das Andorinhas", "amenities": ["parking"]}


def passed(by: str, covers=ON_LISBON) -> dict:
    """A soft highest total passed, of the budget on the Lisbon hotel unless another is named:
    the one on the whole trip."""
    limit = usd("1000.00") if covers == ON_LISBON else usd("4500.00")
    return {"covers": covers.model_dump(), "end": "at_most", "limit": limit, "by": usd(by)}


PASSED = passed("451.92")


def on_items(id: str, words: str, items: list[int], by: list[int], strength="important") -> dict:
    applies = {"kind": "items", "items": items}
    return {"id": id, "words": words, "asked_by": by, "applies_to": applies, "strength": strength}


def across(id: str, words: str, by: list[int], strength="important") -> dict:
    applies = {"kind": "trip"}
    return {"id": id, "words": words, "asked_by": by, "applies_to": applies, "strength": strength}


# The first act's wishes as a careful reader reads them, and one judged across the trip.
NONSTOP = on_items(
    "w1", "Anna: I only fly nonstop, the flight we share included.", [1, 3], [ANNA], "must"
)
CHEAPEST = on_items("w2", "David: the cheapest fare for my own flights is fine.", [2], [DAVID])
QUIET = on_items("w3", "a quiet hotel in Madrid", [4], [ANNA, DAVID])
POOL = on_items("w4", "a hotel with a pool in Lisbon", [LISBON], [ANNA, DAVID])
RESTED = across("w5", "arriving rested", [ANNA, DAVID], "nice to have")
READ = [NONSTOP, CHEAPEST, QUIET, POOL]


def created_fact(request: TripRequested, wishes=READ, trip_id: int = 1) -> dict:
    """Booking's `booking.TripCreated` for a request, with the wishes given as read."""
    return TripCreated(
        trip_id=trip_id,
        customer_id=CUSTOMER_ID,
        trip_reference="4SZLCW",
        conversation_id=request.conversation_id,
        requirements=request,
        requirements_revision=1,
        wishes=wishes,
    ).model_dump(mode="json")


def changed_fact(change: TripChangeRequested, wishes=READ) -> dict:
    """Booking's `booking.TripChanged` for a change, with the wishes given as now in force."""
    return TripChanged(
        trip_id=change.trip_id,
        customer_id=CUSTOMER_ID,
        requirements=change.requirements,
        requirements_revision=change.requirements_revision + 1,
        wishes=wishes,
        reason=change.reason,
    ).model_dump(mode="json")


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
        option(1, gives_up=[given_up("a hotel with a pool in Lisbon", "Anna")], stay=NO_POOL),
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
        wishes=[],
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
        return created_fact(TripRequested.model_validate(request.data))

    def changed(request: WireEvent) -> dict:
        return changed_fact(TripChangeRequested.model_validate(request.data))

    first = proposal(option(1, broken=[PASSED]))
    second = first.model_copy(
        update={"proposal": 2, "proposal_reference": "4SZLCW-2", "requirements_revision": 2}
    )
    planned = [plan_request(1, n) for n in range(1, 6)]
    broker = AnsweringBroker(
        {
            event_types.TRIP_REQUESTED: [
                (event_types.TRIP_CREATED, created),
                *planned,
                (event_types.PROPOSAL_READY, first.model_dump(mode="json")),
            ],
            event_types.TRIP_CHANGE_REQUESTED: [
                plan_request(1, LISBON),
                (event_types.TRIP_CHANGED, changed),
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
    assert f"1 plan request(s) after the change, in lane(s) {lanes(1, LISBON)}." in shown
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
            wishes=[],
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
            data=created_fact(the_trip(conversation_id="conv-1")),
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
    planned = heard_request("p", 7, LISBON, conversation.correlation_id)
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
    assert shown.count("RECEIVED") == 2 and "    on the item: a hotel with a pool" in shown
    assert f"The plan request in lane {render_key((7, LISBON))}:" in shown  # from the wire


async def test_hearing_a_plan_request_with_no_lane_raises():
    """Booking cannot publish one: the lane is read strictly, from the event heard."""
    broker = RecordingBroker()
    conversation = Conversation(broker)
    await conversation.listen()
    event_type, data, _ = plan_request(7, LISBON)
    keyless = WireEvent(
        id="p",
        type=event_type,
        source="BookingAgent",
        data=data,
        correlationid=conversation.correlation_id,
    )
    await broker.handler(keyless)

    with pytest.raises(AttributeError, match="partitionkey"):
        await conversation.hear(event_types.PROPOSAL_READY, within=1)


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


def test_a_plan_request_is_shown_in_its_lane_with_its_wishes_and_its_price_range():
    request = PlanRequested.model_validate(
        {
            **PLAN_REQUEST,
            "wishes": [
                {"words": "together", "strength": "nice to have", "judged": "whole"},
                {"words": "a hotel with a pool", "strength": "must", "judged": "item"},
            ],
        }
    )
    shown = plan_request_lines(request, render_key((7, LISBON)))
    assert shown == [
        f"  The plan request in lane {render_key((7, LISBON))}:",
        "    price range: at most 1,000.00 USD, a liking",
        "    on the item: a hotel with a pool (a must)",
        "    across the whole: together (nice to have)",
    ]
    bare = PlanRequested.model_validate({**PLAN_REQUEST, "price": None, "wishes": []})
    assert plan_request_lines(bare, "a lane") == [
        "  The plan request in lane a lane:",
        "    no wish",
    ]


def test_the_options_are_shown_with_what_each_breaks_and_the_suggestions():
    suggestion = {
        "label": "Every date a day earlier",
        "summary": "Every item a day earlier.",
        "requirements": the_trip(conversation_id="c").model_dump(
            include={"parties", "items", "budgets"}
        ),
        "withdrawn_wishes": [],
    }
    ready = proposal(
        option(1),
        option(2, gives_up=[given_up("A hotel with a pool in Lisbon.", "Anna", "David")]),
        option(4, gives_up=[given_up("a pool", "David"), given_up("nonstop flights", "Anna")]),
        option(3, broken=[PASSED]),
        suggestions=[suggestion],
    )
    shown = "\n".join(proposal_lines(ready))

    assert "Proposal 4SZLCW-1" in shown and "1. option 1: 3,206.44 USD" in shown
    assert "breaks nothing" in shown
    assert '       gives up: "A hotel with a pool in Lisbon.", for Anna and David\n' in shown
    assert '       gives up: "a pool", for David; "nonstop flights", for Anna\n' in shown
    assert not re.search(r"party \d", shown)
    assert "passes the soft limit on the stay in Lisbon, at most 1,000.00 USD, by 451.92 USD" in (
        shown
    )
    trip_wide = proposal(option(1, broken=[passed("9.00", ON_EVERYTHING)]))
    trip_wide = "\n".join(proposal_lines(trip_wide))
    assert "passes the soft limit on the whole trip, at most 4,500.00 USD, by 9.00 USD" in trip_wide
    assert "item 5: Casa do Bairro (4 stars), ADVANCE, 1,451.92 USD" in shown
    assert "Every date a day earlier: Every item a day earlier." in shown


def test_the_channel_chooses_the_first_option_breaking_nothing(capsys):
    ready = proposal(option(1, gives_up=[given_up("a quiet hotel", "David")]), option(2), option(3))
    assert choose(ready) == 2


def test_with_no_option_breaking_nothing_the_channel_says_so_and_takes_the_first(capsys):
    ready = proposal(
        option(1, gives_up=[given_up("a quiet hotel", "David")]), option(2, broken=[PASSED])
    )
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


def test_a_coverage_of_a_kind_neither_named_nor_known_is_refused():
    # Built past its validation: a budget covers everything, kinds, or items alone.
    unknown = Items.model_construct(kind="routes", items=[1])
    with pytest.raises(ValueError, match="routes"):
        coverage_words(unknown, {})


# --- the wishes as booking read them


def test_the_wishes_as_read_are_shown_one_a_line_with_how_strong_who_asks_and_where():
    fact = TripCreated.model_validate(
        created_fact(the_trip(conversation_id="c"), wishes=[*READ, RESTED])
    )
    assert wish_lines(fact) == [
        "    w1 (must), asked by Anna, for items 1 and 3: "
        "Anna: I only fly nonstop, the flight we share included.",
        "    w2 (important), asked by David, for item 2: "
        "David: the cheapest fare for my own flights is fine.",
        "    w3 (important), asked by Anna and David, for item 4: a quiet hotel in Madrid",
        "    w4 (important), asked by Anna and David, for item 5: a hotel with a pool in Lisbon",
        "    w5 (nice to have), asked by Anna and David, for the whole trip: arriving rested",
    ]
    nothing = TripCreated.model_validate(created_fact(the_trip(conversation_id="c"), wishes=[]))
    assert wish_lines(nothing) == ["    none"]


@pytest.mark.parametrize("fact_type", [event_types.TRIP_CREATED, event_types.TRIP_CHANGED])
async def test_hearing_a_fact_of_the_trip_shows_the_wishes_as_read(fact_type, capsys):
    broker = RecordingBroker()
    conversation = Conversation(broker)
    await conversation.listen()
    request = the_trip(conversation_id="c")
    data = created_fact(request)
    if fact_type == event_types.TRIP_CHANGED:
        data = changed_fact(new_words(TripCreated.model_validate(data)))
    fact = WireEvent(
        id="f",
        type=fact_type,
        source="BookingAgent",
        data=data,
        correlationid=conversation.correlation_id,
    )
    await broker.handler(fact)

    await conversation.hear(fact_type, within=1)

    shown = capsys.readouterr().out
    assert (
        "  The wishes as booking read them:\n    w1 (must), asked by Anna, for items 1 and 3"
        in (shown)
    )
    assert "    w4 (important), asked by Anna and David, for item 5" in shown


# --- the fifth act: second thoughts on the wishes


def created_trip(today: date | None = None) -> TripCreated:
    return TripCreated.model_validate(
        created_fact(the_trip(conversation_id="c", today=today), trip_id=7)
    )


def test_annas_new_words_are_the_whole_change_written_by_her():
    created = created_trip()

    change = new_words(created)

    assert (change.trip_id, change.customer_id, change.requirements_revision) == (7, CUSTOMER_ID, 1)
    assert change.requirements == created.requirements  # the structure as it stands
    assert (change.preferences, change.withdrawn_wishes, change.written_by) == (
        NEW_WORDS,
        [],
        ANNA,
    )
    assert "stop" in NEW_WORDS and "Anna" not in NEW_WORDS  # her own words: the field says who
    assert change.reason == NEW_WORDS
    assert TripChangeRequested.model_validate(change.model_dump(mode="json")) == change


def test_when_david_leaves_his_flights_go_and_the_items_he_shared_are_annas_alone():
    created = created_trip(today=date(2026, 12, 12))
    changed = TripChanged.model_validate(changed_fact(new_words(created), wishes=READ[1:]))

    change = david_leaves(changed)

    assert (change.trip_id, change.requirements_revision) == (7, 2)  # the revision read
    after = change.requirements
    assert [(p.party, p.name) for p in after.parties] == [(ANNA, "Anna")]
    assert [item.item for item in after.items] == [1, 3, 4, LISBON]  # numbers kept
    assert all([p.party for p in item.parties] == [ANNA] for item in after.items)
    before = {item.item: item for item in changed.requirements.items}
    for item in after.items:  # the same journeys and nights, on the same dates
        assert item.wanted == before[item.item].wanted
    assert after.budgets == changed.requirements.budgets
    assert (change.preferences, change.withdrawn_wishes, change.written_by) == ("", [], None)
    assert change.reason == LEAVING
    assert TripChangeRequested.model_validate(change.model_dump(mode="json")) == change


def test_a_budget_on_items_keeps_the_items_left_and_one_on_none_of_them_is_dropped():
    trip = the_trip(conversation_id="c", lisbon_limit=True)
    on_two = Budget(covers=Items(kind="items", items=[2]), at_most=trip.budgets[1].at_most)
    on_two_and_five = Budget(
        covers=Items(kind="items", items=[2, LISBON]), at_most=trip.budgets[1].at_most
    )
    requirements = trip.model_copy(update={"budgets": [*trip.budgets, on_two]})

    left = without(requirements, DAVID)

    assert left.budgets == trip.budgets  # the budget on David's flights alone is gone
    shared = trip.model_copy(update={"budgets": [on_two_and_five]})
    (kept,) = without(shared, DAVID).budgets
    assert kept.covers.items == [LISBON]


def test_a_budget_on_kinds_is_kept_while_an_item_of_its_kinds_is_left_and_dropped_after():
    trip = the_trip(conversation_id="c")
    at_most = trip.budgets[0].at_most
    on_flights = Budget(covers=Kinds(kind="kinds", kinds=["flights"]), at_most=at_most)
    on_stays = Budget(covers=Kinds(kind="kinds", kinds=["stay"]), at_most=at_most)
    # Anna's flights stay: the budget on flights is kept.
    whole = trip.model_copy(update={"budgets": [on_flights, on_stays]})
    assert without(whole, DAVID).budgets == [on_flights, on_stays]
    # David's own flights and a shared stay: his leaving takes the last flights.
    davids = [item for item in trip.items if item.item in (2, 4)]
    his = trip.model_copy(update={"items": davids, "budgets": [on_flights, on_stays]})
    assert without(his, DAVID).budgets == [on_stays]


def test_a_budget_on_a_coverage_neither_named_nor_known_is_refused_when_a_party_leaves():
    trip = the_trip(conversation_id="c")
    unknown = Items.model_construct(kind="routes", items=[1])
    odd = trip.budgets[0].model_copy(update={"covers": unknown})
    with pytest.raises(ValueError, match="routes"):
        without(trip.model_copy(update={"budgets": [odd]}), DAVID)


def wishes(*read: dict) -> list[Wish]:
    return [Wish.model_validate(wish) for wish in read]


NAMES = {ANNA: "Anna", DAVID: "David"}


def test_what_a_change_did_to_the_list_is_shown_wish_by_wish_by_id():
    before = wishes(NONSTOP, CHEAPEST, QUIET, POOL)
    weaker = {**NONSTOP, "strength": "nice to have"}
    annas = {**QUIET, "asked_by": [ANNA]}
    worded = {**POOL, "words": "a pool, or a beach nearby", "applies_to": {"kind": "trip"}}
    after = wishes(weaker, annas, worded, RESTED)

    assert differences(before, after, NAMES) == [
        "    w1 is now nice to have",
        "    w2 is no longer in force",
        "    w3 is now asked by Anna",
        '    w4 is now for the whole trip, worded "a pool, or a beach nearby"',
        "    w5 is new",
    ]
    assert differences(before, before, NAMES) == ["    The list is unchanged."]


async def test_the_plan_requests_after_a_change_are_counted_by_lane_in_order(capsys):
    """Each plan request is in the lane of its trip and its item, so the requests of one change
    may arrive in any order: the count names their lanes in order all the same."""
    broker = RecordingBroker()
    conversation = Conversation(broker)
    await conversation.listen()
    for item in (5, 3, 4):
        await broker.handler(heard_request(f"p{item}", 1, item, conversation.correlation_id))
    await broker.handler(
        WireEvent(
            id="r",
            type=event_types.PROPOSAL_READY,
            source="BookingAgent",
            data=proposal(option(1)).model_dump(mode="json"),
            correlationid=conversation.correlation_id,
        )
    )

    await second_thoughts.replanned(conversation)

    assert (
        f"3 plan request(s) after the change, in lane(s) {lanes(1, 3, 4, 5)}."
        in capsys.readouterr().out
    )


async def test_with_no_plan_request_after_a_change_the_count_says_none(capsys):
    broker = RecordingBroker()
    conversation = Conversation(broker)
    await conversation.listen()
    ready = WireEvent(
        id="r",
        type=event_types.PROPOSAL_READY,
        source="BookingAgent",
        data=proposal(option(1)).model_dump(mode="json"),
        correlationid=conversation.correlation_id,
    )
    await broker.handler(ready)

    await second_thoughts.replanned(conversation)

    assert "0 plan request(s) after the change, in lane(s) none." in capsys.readouterr().out


async def test_the_fifth_act_sends_annas_words_then_davids_leaving_and_shows_what_each_did(
    monkeypatch, capsys
):
    """Anna's words withdraw her wish to fly nonstop and plan her two flights again; David's
    leaving drops his own wish, takes his name off the shared ones, and plans again the three
    items whose people changed."""

    def created(request: WireEvent) -> dict:
        return created_fact(TripRequested.model_validate(request.data))

    def changed_by(after: list[dict]):
        def changed(request: WireEvent) -> dict:
            return changed_fact(TripChangeRequested.model_validate(request.data), wishes=after)

        return changed

    def planned(*items: int) -> list:
        return [plan_request(1, n) for n in items]

    first = proposal(option(1))
    later = [
        first.model_copy(
            update={"proposal": n, "proposal_reference": f"4SZLCW-{n}", "requirements_revision": n}
        )
        for n in (2, 3)
    ]
    annas = [{**wish, "asked_by": [ANNA]} for wish in (QUIET, POOL)]
    broker = TurnByTurnBroker(
        {
            event_types.TRIP_REQUESTED: [
                [
                    (event_types.TRIP_CREATED, created),
                    *planned(1, 2, 3, 4, 5),
                    (event_types.PROPOSAL_READY, first.model_dump(mode="json")),
                ]
            ],
            event_types.TRIP_CHANGE_REQUESTED: [
                [
                    *planned(1, 3),
                    (event_types.TRIP_CHANGED, changed_by([CHEAPEST, QUIET, POOL])),
                    (event_types.PROPOSAL_READY, later[0].model_dump(mode="json")),
                ],
                [
                    (event_types.TRIP_CHANGED, changed_by(annas)),
                    *planned(3, 4, 5),
                    (event_types.PROPOSAL_READY, later[1].model_dump(mode="json")),
                ],
            ],
            event_types.OPTION_SELECTION_REQUESTED: [
                [(event_types.ITINERARY_APPROVED, {"proposal_reference": "4SZLCW-3"})]
            ],
        }
    )

    @asynccontextmanager
    async def connected(*_, **__):
        yield broker

    monkeypatch.setattr(second_thoughts, "event_broker", connected)

    await second_thoughts.main()

    shown = capsys.readouterr().out
    words, leaving = [
        TripChangeRequested.model_validate(e.data)
        for e in broker.published
        if e.type == event_types.TRIP_CHANGE_REQUESTED
    ]
    assert (words.preferences, words.written_by, words.requirements_revision) == (
        NEW_WORDS,
        ANNA,
        1,
    )
    assert [p.party for p in leaving.requirements.parties] == [ANNA]
    assert (leaving.preferences, leaving.requirements_revision) == ("", 2)
    assert f'Anna writes: "{NEW_WORDS}"' in shown
    assert shown.count("The wishes in force before the change:") == 2
    assert "    w1 is no longer in force" in shown
    assert f"2 plan request(s) after the change, in lane(s) {lanes(1, 1, 3)}." in shown
    assert (
        "    w2 is no longer in force\n    w3 is now asked by Anna\n    w4 is now asked by Anna"
        in (shown)
    )
    assert "No model was asked" in shown
    assert f"3 plan request(s) after the change, in lane(s) {lanes(1, 3, 4, 5)}." in shown
    assert "option 1 of 4SZLCW-3 is approved" in shown
