"""Chapter-level tests: the checks of `demos.sh`, each act against the records of a run.

An act ends as the README says when the records show it: the events on the broker, every copy
of each, the reports of the events received, the trips' rows in PostgreSQL, the audit record,
and, on the scripted model, the turns of the Booking agent asked of it. With a real model a
check holds an act to the events and the states named by the README alone, never to the
scripted answers' decisions: the wishes read, the options chosen, the items planned again.
"""

from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from change_of_mind import raised, reason
from customer_channel import ANNA, CUSTOMER_ID, DAVID, LISBON, the_trip
from demos import (
    BOOKING,
    ITEMS,
    PLANNER,
    Records,
    Row,
    Scripted,
    dashboard_found,
    findings,
    partitions_found,
)
from gate_support.readme import missing
from gate_support.records import Reception, Receptions
from rejected_request import out_of_order
from second_thoughts import david_leaves, new_words
from test_demo_scripts import (
    CHEAPEST,
    PLAN_REQUEST,
    POOL,
    QUIET,
    READ,
    RESTED,
    STAY,
    STAY_FARE,
    created_fact,
    changed_fact,
    given_up,
    on_items,
    passed,
    usd,
)

from agentic_eda.broker import WireEvent
from agentic_eda.contracts import data_of, render_key
from travel_agency import event_types
from travel_agency.events.booking import ProposalReady, TripChanged, TripCreated, TripRequested
from travel_agency.events.planning import PlanRequested
from travel_agency.reference import proposal_reference, trip_reference

START = datetime(2027, 1, 1, tzinfo=UTC)
CHANNEL = "CustomerChannelScript"
REFUSED = "journey 2 of item 1 departs before journey 1"
EARLIER_AND_LATER = ["Items 1, 2, 3, 4 and 5 a day earlier", "Items 1, 2, 3, 4 and 5 a day later"]
NO_POOL = {**STAY, "hotel": "Pátio das Andorinhas", "amenities": ["parking"]}


def option(rank: int, gives_up=(), broken=(), stay=STAY, items=ITEMS) -> dict:
    """An option picking one fare for each item given, the stay given in Lisbon, its total the
    sum of its fares."""
    picks = [{"item": item, "offered": stay, "fare": STAY_FARE} for item in items]
    return {
        "rank": rank,
        "label": f"option {rank}",
        "rationale": "as read",
        "picks": picks,
        "total": usd(sum(Decimal(STAY_FARE["total"]["amount"]) for _ in items)),
        "gives_up": list(gives_up),
        "broken_limits": list(broken),
    }


def planning_wishes(wishes: list[dict], item: int) -> list[dict]:
    """The wishes of a trip as a plan request of the item given carries them: those on the item,
    then those across the trip."""
    on_item = [w for w in wishes if w["applies_to"]["kind"] == "items" and item in w["applies_to"]["items"]]  # fmt: skip
    across = [w for w in wishes if w["applies_to"]["kind"] == "trip"]
    return [
        *({"words": w["words"], "strength": w["strength"], "judged": "item"} for w in on_item),
        *({"words": w["words"], "strength": w["strength"], "judged": "whole"} for w in across),
    ]


class Run:
    """The records of a run, written one act at a time as the stack writes them."""

    def __init__(self) -> None:
        self.events: list[WireEvent] = []
        self.received: list[Reception] = []
        self.trips: list[Row] = []
        self.audit: list[dict] = []
        self.turns: list[str] = []
        self.unanswered: list[str] = []
        self.wishes: dict[int, list[dict]] = {}  # each trip's wishes in force
        self.flows = 0

    def publish(self, type_: str, source: str, data: dict, flow: str, **attributes) -> WireEvent:
        event = WireEvent(
            id=attributes.pop("id", f"event-{len(self.events) + 1}"),
            type=type_,
            source=source,
            time=START + timedelta(seconds=len(self.events)),
            data=data,
            correlationid=flow,
            **{name: value for name, value in attributes.items() if value is not None},
        )
        self.events.append(event)
        self.audit.append(event.model_dump(mode="json", exclude_none=True))
        return event

    def receive(self, receiver: str, event: WireEvent) -> None:
        self.received.append(Reception(receiver, event.id, event.time))

    def records(self, scripted: bool = True) -> Records:
        model = Scripted(turns=list(self.turns), unanswered=list(self.unanswered))
        plans = Counter(int(e.subject) for e in self.events if e.type == event_types.PLAN_PROPOSED)
        return Records(
            events=list(self.events),
            received=Receptions(list(self.received)),
            trips=list(self.trips),
            plans=dict(plans),
            audit=list(self.audit),
            scripted=model if scripted else None,
        )

    # What the customer's scripts and the two agents publish.

    def request(self, trip, source: str = CHANNEL) -> WireEvent:
        self.flows += 1
        data = data_of(trip)
        return self.publish(
            event_types.TRIP_REQUESTED, source, data, f"flow-{self.flows}", partitionkey=str(CUSTOMER_ID)
        )

    def created(self, request: WireEvent, trip_id: int, wishes=READ) -> WireEvent:
        data = created_fact(TripRequested.model_validate(request.data), wishes, trip_id)
        data["trip_reference"] = trip_reference(trip_id)
        self.wishes[trip_id] = list(wishes)
        return self.by_booking(event_types.TRIP_CREATED, data, request, trip_id, key=str(trip_id))

    def by_booking(self, type_, data, cause: WireEvent, trip_id: int, key: str | None = None):
        return self.publish(
            type_,
            BOOKING,
            data,
            cause.correlationid,
            subject=str(trip_id),
            causationid=cause.id,
            partitionkey=key or str(trip_id),
        )

    def planned(self, cause: WireEvent, trip_id: int, items, at_most: int | None = None) -> None:
        """A plan request for each item, the one of the stay in Lisbon with the price range given,
        and each one's plan."""
        for item in items:
            asked = {**PLAN_REQUEST, "wishes": planning_wishes(self.wishes[trip_id], item)}
            if item != LISBON or at_most is None:
                asked["price"] = None
            else:
                asked["price"] = {"at_most": {"amount": usd(at_most), "firm": False}}
            data = data_of(PlanRequested.model_validate(asked))
            lane = render_key((trip_id, item))
            request = self.by_booking(event_types.PLAN_REQUESTED, data, cause, trip_id, key=lane)
            self.publish(
                event_types.PLAN_PROPOSED,
                PLANNER,
                {"request_id": request.id},
                cause.correlationid,
                subject=str(trip_id),
                causationid=request.id,
                partitionkey=lane,
            )

    def proposal(self, cause, trip_id, number, revision, *options, suggestions=()) -> WireEvent:
        data = {
            "trip_id": trip_id,
            "customer_id": CUSTOMER_ID,
            "proposal": number,
            "proposal_reference": proposal_reference(trip_id, number),
            "requirements_revision": revision,
            "itineraries": list(options),
            "suggestions": [
                {"label": label, "summary": "the same trip", "requirements": the_trip("c").model_dump(mode="json"), "withdrawn_wishes": []}  # fmt: skip
                for label in suggestions
            ],
        }
        return self.by_booking(event_types.PROPOSAL_READY, data, cause, trip_id)

    def approval(self, ready: WireEvent, rank: int = 1) -> WireEvent:
        trip_id, number = ready.data["trip_id"], ready.data["proposal"]
        selection = {"trip_id": trip_id, "customer_id": CUSTOMER_ID, "proposal": number, "rank": rank}
        asked = self.publish(
            event_types.OPTION_SELECTION_REQUESTED,
            CHANNEL,
            selection,
            ready.correlationid,
            partitionkey=str(trip_id),
        )
        approved = {
            **selection,
            "proposal_reference": ready.data["proposal_reference"],
            "requirements_revision": ready.data["requirements_revision"],
        }
        return self.by_booking(event_types.ITINERARY_APPROVED, approved, asked, trip_id)

    def change(self, cause: WireEvent, change) -> WireEvent:
        return self.publish(
            event_types.TRIP_CHANGE_REQUESTED,
            CHANNEL,
            data_of(change),
            cause.correlationid,
            partitionkey=str(change.trip_id),
        )

    def changed(self, change: WireEvent, fact_of_change, wishes) -> WireEvent:
        data = changed_fact(fact_of_change, wishes)
        self.wishes[fact_of_change.trip_id] = list(wishes)
        return self.by_booking(event_types.TRIP_CHANGED, data, change, fact_of_change.trip_id)


# The five acts as the README tells them, each on the scripted model.


def first_act(run: Run) -> None:
    request = run.request(the_trip(conversation_id="c1"))
    run.created(request, 1)
    run.planned(request, 1, ITEMS)
    ready = run.proposal(request, 1, 1, 1, option(1))
    run.approval(ready)
    run.trips.append(Row(1, "approved", 7, request.id))
    run.turns = ["scope", "propose"]


def pool_option(rank: int = 1, broken=(passed("451.92"),)) -> dict:
    return option(rank, broken=broken)


def second_act(run: Run) -> None:
    request = run.request(the_trip(conversation_id="c2", lisbon_limit=True))
    created = run.created(request, 2)
    run.planned(request, 2, ITEMS, at_most=1000)
    first = run.proposal(request, 2, 1, 1, pool_option(), suggestions=EARLIER_AND_LATER)
    fact = TripCreated.model_validate(created.data)
    change = raised(fact, ProposalReady.model_validate(first.data), 500)
    asked = run.change(first, change)
    run.changed(asked, change, READ)
    run.planned(asked, 2, [LISBON], at_most=1500)
    second = run.proposal(asked, 2, 2, 2, pool_option(broken=()))
    run.approval(second)
    run.trips.append(Row(2, "approved", 9, request.id))
    run.turns = ["scope", "propose", "propose"]


def third_act(run: Run) -> None:
    request = run.request(the_trip(conversation_id="c3"))
    again = run.publish(
        request.type, request.source, request.data, request.correlationid, id=request.id, partitionkey=str(CUSTOMER_ID)
    )
    run.receive(BOOKING, request)
    run.receive(BOOKING, again)
    run.created(request, 3)
    run.planned(request, 3, ITEMS)
    run.proposal(request, 3, 1, 1, option(1))
    run.trips.append(Row(3, "proposed", 7, request.id))
    run.turns = ["scope", "propose"]


def fourth_act(run: Run) -> None:
    request = run.request(out_of_order(the_trip(conversation_id="c4")), source="RejectedRequestScript")
    refused = {"conversation_id": "c4", "customer_id": CUSTOMER_ID, "reason": REFUSED}
    run.publish(
        event_types.TRIP_REQUEST_REJECTED,
        BOOKING,
        refused,
        request.correlationid,
        causationid=request.id,
        partitionkey=str(CUSTOMER_ID),
    )
    run.trips.append(Row(5, "new", 1, request.id))
    run.turns = []


NONSTOP_LEFT = [CHEAPEST, QUIET, POOL]  # Anna's new words withdrew w1
ANNAS_ALONE = [on_items("w3", QUIET["words"], [4], [ANNA]), on_items("w4", POOL["words"], [LISBON], [ANNA])]  # fmt: skip


def fifth_act(run: Run, read=NONSTOP_LEFT, left=ANNAS_ALONE, replanned=(1, 3), leaving=(3, 4, 5)) -> None:  # fmt: skip
    request = run.request(the_trip(conversation_id="c5"))
    created = run.created(request, 6)
    run.planned(request, 6, ITEMS)
    first = run.proposal(request, 6, 1, 1, option(1))
    words = new_words(TripCreated.model_validate(created.data))
    asked = run.change(first, words)
    changed = run.changed(asked, words, read)
    run.planned(asked, 6, replanned)
    second = run.proposal(asked, 6, 2, 2, option(1))
    gone = david_leaves(TripChanged.model_validate(changed.data))
    asked = run.change(second, gone)
    run.changed(asked, gone, left)
    run.planned(asked, 6, leaving)
    third = run.proposal(asked, 6, 3, 3, option(1, items=[1, 3, 4, LISBON]))
    run.approval(third)
    run.trips.append(Row(6, "approved", 14, request.id))
    run.turns = ["scope", "propose", "merge", "propose", "propose"]


ACTS = [first_act, second_act, third_act, fourth_act, fifth_act]


def up_to(act: int) -> Run:
    run = Run()
    for walk in ACTS[:act]:
        walk(run)
    return run


@pytest.mark.parametrize("scripted", [True, False], ids=["scripted", "real"])
@pytest.mark.parametrize("act", [1, 2, 3, 4, 5])
def test_each_act_ends_as_the_readme_says_when_the_records_show_it(act, scripted):
    assert findings(act, up_to(act).records(scripted)) == []


def test_an_act_with_no_request_of_its_own_is_found_out():
    assert findings(2, up_to(1).records()) == ["2 trip requests by the end of Act 2, found 1"]


# Act 1: a trip of five items, proposed and selected.


def test_a_trip_planned_for_four_items_is_found_out():
    run = up_to(1)
    run.events = [e for e in run.events if e.partitionkey != render_key((1, 3))]
    run.audit = [e for e in run.audit if e.get("partitionkey") != render_key((1, 3))]
    found = findings(1, run.records(scripted=False))
    assert found == [
        "plan requests in the lanes [1,1], [1,2], [1,3], [1,4], [1,5], found [1,1], [1,2], [1,4], [1,5]",  # fmt: skip
        "the plans table holds the 5 plans of trip 1, found 4",
    ]


def test_a_trip_row_short_of_its_commits_is_found_out():
    run = up_to(1)
    run.trips = [Row(1, "proposed", 6, run.trips[0].request_event_id)]
    assert findings(1, run.records(scripted=False)) == [
        "trip 1 is approved at version 7, found proposed at version 6"
    ]


def test_an_audit_record_missing_an_event_of_the_workflow_is_found_out():
    run = up_to(1)
    run.audit.pop()
    assert findings(1, run.records(scripted=False)) == [
        "the audit record holds the 15 events of the workflow, found 14"
    ]


def test_a_selection_of_an_option_breaking_something_where_one_breaks_nothing_is_found_out():
    run = Run()
    request = run.request(the_trip(conversation_id="c1"))
    run.created(request, 1)
    run.planned(request, 1, ITEMS)
    ready = run.proposal(
        request, 1, 1, 1, option(1, gives_up=[given_up("the pool", "Anna")]), option(2)
    )
    run.approval(ready, rank=1)
    run.trips.append(Row(1, "approved", 7, request.id))
    assert findings(1, run.records(scripted=False)) == [
        "the customer selected option 1 of 4SZLCW-1, the first option breaking nothing is 2"
    ]


def test_wishes_read_otherwise_are_found_out_on_the_scripted_model_alone():
    run = Run()
    request = run.request(the_trip(conversation_id="c1"))
    run.created(request, 1, wishes=[CHEAPEST, QUIET, POOL])
    run.planned(request, 1, ITEMS)
    run.approval(run.proposal(request, 1, 1, 1, option(1)))
    run.trips.append(Row(1, "approved", 7, request.id))
    run.turns = ["scope", "propose"]
    assert findings(1, run.records(scripted=False)) == []
    assert findings(1, run.records()) == [
        "the wishes read are w1 (must, by 1, on 1 and 3), w2 (important, by 2, on 2), "
        "w3 (important, by 1 and 2, on 4), w4 (important, by 1 and 2, on 5); found "
        "w2 (important, by 2, on 2), w3 (important, by 1 and 2, on 4), w4 (important, by 1 and 2, on 5)"
    ]


def test_a_second_turn_on_the_scripted_model_and_a_request_left_unanswered_are_found_out():
    run = up_to(1)
    run.turns = ["scope", "scope", "propose"]
    run.unanswered = ["booking-agent"]
    assert findings(1, run.records()) == [
        "the Booking agent's turns are scope, propose; found scope, scope, propose",
        "the scripted model answered no rule to 1 request(s) of: booking-agent",
    ]


# Act 2: a limit passed, then raised.


def test_a_change_raising_the_limit_by_another_amount_is_found_out():
    run = up_to(2)
    (change,) = [e for e in run.events if e.type == event_types.TRIP_CHANGE_REQUESTED]
    change.data["reason"] = reason(400)
    assert "the change's reason is " in findings(2, run.records(scripted=False))[0]


def test_a_change_planning_another_item_again_is_found_out():
    run = up_to(1)
    second_act(run)
    (change,) = [e for e in run.events if e.type == event_types.TRIP_CHANGE_REQUESTED]
    run.planned(change, 2, [4])
    assert findings(2, run.records(scripted=False)) == [
        "plan requests after the change in the lanes [2,5], found [2,4], [2,5]"
    ]


def test_with_no_option_passing_the_limit_a_real_model_may_end_the_act_with_no_change():
    """The README's other end of the act: the script says so and stops."""
    run = up_to(1)
    request = run.request(the_trip(conversation_id="c2", lisbon_limit=True))
    run.created(request, 2)
    run.planned(request, 2, ITEMS, at_most=1000)
    run.proposal(request, 2, 1, 1, option(1, stay=NO_POOL))
    run.trips.append(Row(2, "proposed", 6, request.id))
    run.turns = ["scope", "propose"]
    assert findings(2, run.records(scripted=False)) == []
    assert findings(2, run.records())[0] == "the customer sent no change raising the limit"


def test_a_real_model_passing_the_limit_with_no_change_sent_is_found_out():
    run = up_to(1)
    request = run.request(the_trip(conversation_id="c2", lisbon_limit=True))
    run.created(request, 2)
    run.planned(request, 2, ITEMS, at_most=1000)
    run.proposal(request, 2, 1, 1, pool_option())
    assert findings(2, run.records(scripted=False))[0] == "the customer sent no change raising the limit"


def test_on_the_scripted_model_the_first_proposal_holds_the_hotel_with_a_pool_past_the_limit():
    run = up_to(1)
    second_act(run)
    (first,) = [e for e in run.events if e.type == event_types.PROPOSAL_READY and e.data["trip_id"] == 2 and e.data["proposal"] == 1]  # fmt: skip
    first.data["suggestions"] = []
    assert findings(2, run.records(scripted=False)) == []
    assert findings(2, run.records()) == [
        f"the first proposal's suggestions are {', '.join(EARLIER_AND_LATER)}; found none"
    ]


# Act 3: a request delivered twice.


def test_a_request_delivered_once_is_found_out():
    run = up_to(3)
    run.received.pop()
    request = [e for e in run.events if e.type == event_types.TRIP_REQUESTED][2]
    assert findings(3, run.records(scripted=False)) == [
        f"the Booking agent received the request {request.id} 2 time(s), found 1"
    ]


def test_a_second_trip_for_a_redelivery_is_found_out():
    run = up_to(3)
    (request,) = [e for e in run.events if e.type == event_types.TRIP_REQUESTED][2:3]
    run.created(request, 4)
    assert findings(3, run.records(scripted=False))[0] == (
        f"one {event_types.TRIP_CREATED} in the workflow, found 2"
    )


# Act 4: a request the Trip refuses.


def test_a_refused_request_with_a_trip_opened_is_found_out():
    run = up_to(4)
    request = [e for e in run.events if e.type == event_types.TRIP_REQUESTED][-1]
    run.created(request, 5)
    run.trips[-1] = Row(5, "proposed", 1, request.id)
    assert findings(4, run.records(scripted=False)) == [
        f"no {event_types.TRIP_CREATED} in the workflow, found 1",
        "the refused request's row is new at version 1, found proposed at version 1",
    ]


def test_a_refusal_asking_a_model_is_found_out_on_the_scripted_model():
    run = up_to(4)
    run.turns = ["scope"]
    assert findings(4, run.records(scripted=False)) == []
    assert findings(4, run.records()) == ["the Booking agent's turns are none; found scope"]


# Act 5: second thoughts on the wishes.


def test_a_merge_reading_the_words_otherwise_is_found_out_on_the_scripted_model_alone():
    run = up_to(4)
    nice = on_items("w1", READ[0]["words"], [1, 3], [ANNA], "nice to have")
    fifth_act(run, read=[nice, CHEAPEST, QUIET, POOL])
    found = findings(5, run.records())
    assert findings(5, run.records(scripted=False)) == []
    assert found == [
        "after Anna's words the wishes are w2 (by 2), w3 (by 1 and 2), w4 (by 1 and 2); "
        "found w1 (by 1), w2 (by 2), w3 (by 1 and 2), w4 (by 1 and 2)"
    ]


def test_a_wish_still_asked_by_david_after_he_left_is_found_out():
    run = up_to(4)
    fifth_act(run, left=[CHEAPEST, *ANNAS_ALONE])
    assert findings(5, run.records(scripted=False)) == [
        "after David left, a wish is still asked by him: w2"
    ]


def test_items_planned_again_otherwise_after_david_left_are_found_out_on_the_scripted_model():
    run = up_to(4)
    fifth_act(run, leaving=(1, 3, 4, 5))
    assert findings(5, run.records(scripted=False)) == []
    assert findings(5, run.records()) == [
        "plan requests after David left in the lanes [6,3], [6,4], [6,5], found [6,1], [6,3], [6,4], [6,5]"  # fmt: skip
    ]


def test_a_change_of_davids_leaving_keeping_him_on_an_item_is_found_out():
    run = up_to(4)
    fifth_act(run)
    leaving = [e for e in run.events if e.type == event_types.TRIP_CHANGE_REQUESTED][-1]
    leaving.data["requirements"]["items"][1]["parties"].append({"party": DAVID})
    assert findings(5, run.records(scripted=False)) == [
        "after David left, the requirements are Anna's alone on items 1, 3, 4 and 5"
    ]


def test_an_act_with_a_change_refused_is_found_out():
    run = up_to(4)
    fifth_act(run)
    run.events = [e for e in run.events if not (e.type == event_types.TRIP_CHANGED and e.data["requirements_revision"] == 3)]  # fmt: skip
    assert findings(5, run.records(scripted=False)) == [
        f"2 {event_types.TRIP_CHANGE_REQUESTED} and 2 {event_types.TRIP_CHANGED} in the workflow, found 2 and 1"  # fmt: skip
    ]


# Act 1: what code computes, on any model.


def lane_of(run: Run, trip_id: int, item: int) -> WireEvent:
    (asked,) = [
        e for e in run.events
        if e.type == event_types.PLAN_REQUESTED and e.partitionkey == render_key((trip_id, item))
    ]
    return asked


def test_a_wish_across_the_trip_goes_to_every_plan_request_after_the_wishes_on_the_item():
    run = Run()
    request = run.request(the_trip(conversation_id="c1"))
    run.created(request, 1, wishes=[*READ, RESTED])
    run.planned(request, 1, ITEMS)
    run.approval(run.proposal(request, 1, 1, 1, option(1)))
    run.trips.append(Row(1, "approved", 7, request.id))
    assert findings(1, run.records(scripted=False)) == []


def test_a_plan_request_carrying_the_wishes_of_another_item_is_found_out():
    run = up_to(1)
    lane_of(run, 1, 2).data["wishes"] = planning_wishes(READ, 4)
    assert findings(1, run.records(scripted=False)) == [
        "the plan request in [1,2] carries the trip's wishes on item 2, then those across the trip"
    ]


def test_an_event_of_the_workflow_naming_another_customer_is_found_out():
    run = up_to(1)
    (ready,) = [e for e in run.events if e.type == event_types.PROPOSAL_READY]
    ready.data["customer_id"] = 2
    assert findings(1, run.records(scripted=False)) == [
        f"every fact of the trip names the customer {CUSTOMER_ID}, found 1, 2"
    ]


def test_an_option_missing_an_item_or_off_its_total_is_found_out():
    run = Run()
    request = run.request(the_trip(conversation_id="c1"))
    run.created(request, 1)
    run.planned(request, 1, ITEMS)
    short = option(1, items=[1, 2, 3, 4])
    off = {**option(2), "total": usd("1.00")}
    run.approval(run.proposal(request, 1, 1, 1, short, off))
    run.trips.append(Row(1, "approved", 7, request.id))
    assert findings(1, run.records(scripted=False)) == [
        "option 1 picks one fare for each of items 1, 2, 3, 4 and 5, found 1, 2, 3 and 4",
        "option 2's total is the sum of its fares, 7259.60 USD, found 1.00",
    ]


def test_a_trip_with_a_plan_left_unstored_is_found_out():
    run = up_to(1)
    records = run.records(scripted=False)
    records.plans[1] = 4
    assert findings(1, records) == ["the plans table holds the 5 plans of trip 1, found 4"]


def test_an_audit_record_missing_an_event_of_a_later_act_is_found_out():
    run = up_to(3)
    (created,) = [e for e in run.events if e.type == event_types.TRIP_CREATED and e.data["trip_id"] == 3]  # fmt: skip
    run.audit = [e for e in run.audit if e["id"] != created.id]
    assert findings(3, run.records(scripted=False)) == [
        f"the audit record holds every event of the workflow, missing {created.id}"
    ]


# Act 2: what code computes, on any model.


def test_a_limit_passed_by_another_amount_than_the_hotel_passes_it_is_found_out():
    run = up_to(1)
    second_act(run)
    first = [e for e in run.events if e.type == event_types.PROPOSAL_READY][1]
    first.data["itineraries"][0]["broken_limits"] = [passed("400.00")]
    found = findings(2, run.records(scripted=False))
    assert found[0] == (
        "option 1 of the first proposal passes the limit on the stay in Lisbon, 1000 USD, "
        "by its hotel's total less the limit, 451.92 USD, found 400.00 USD"
    )


def test_a_change_answered_with_other_words_is_found_out():
    run = up_to(2)
    (changed,) = [e for e in run.events if e.type == event_types.TRIP_CHANGED]
    changed.data["reason"] = "another reason"
    assert findings(2, run.records(scripted=False)) == [
        f"{event_types.TRIP_CHANGED} states the change's reason {reason(500)!r}, found 'another reason'"
    ]


def test_a_second_proposal_with_another_hotel_with_a_pool_is_found_out_on_the_scripted_model():
    run = up_to(1)
    second_act(run)
    second = [e for e in run.events if e.type == event_types.PROPOSAL_READY][2]
    other = {**STAY, "hotel": "Casa da Fonte"}
    second.data["itineraries"] = [option(1, stay=other)]
    assert findings(2, run.records(scripted=False)) == []
    assert findings(2, run.records()) == [
        "the second proposal holds Casa do Bairro within the raised limit, found Casa da Fonte"
    ]


# Act 5: what code computes, on any model.


def test_a_fifth_act_planning_four_items_at_first_is_found_out():
    run = up_to(4)
    fifth_act(run)
    lane = render_key((6, 2))
    first = [e for e in run.events if e.type == event_types.PLAN_REQUESTED and e.partitionkey == lane][0]  # fmt: skip
    run.events.remove(first)
    assert findings(5, run.records(scripted=False)) == [
        "plan requests in the lanes [6,1], [6,2], [6,3], [6,4], [6,5], found [6,1], [6,3], [6,4], [6,5]"
    ]


def test_a_plan_request_of_no_change_of_the_act_is_found_out():
    run = up_to(4)
    fifth_act(run)
    (approved,) = [e for e in run.events if e.type == event_types.ITINERARY_APPROVED and e.data["trip_id"] == 6]  # fmt: skip
    run.planned(approved, 6, [2])
    assert findings(5, run.records(scripted=False)) == [
        "every plan request follows the request or one of the two changes, found 1 other"
    ]


def test_a_third_proposal_still_holding_davids_flights_is_found_out():
    run = up_to(4)
    fifth_act(run)
    third = [e for e in run.events if e.type == event_types.PROPOSAL_READY][-1]
    third.data["itineraries"] = [option(1)]
    assert findings(5, run.records(scripted=False)) == [
        "option 1 of the third proposal picks items 1, 3, 4 and 5, found 1, 2, 3, 4 and 5"
    ]


def test_a_proposal_at_another_revision_is_found_out():
    run = up_to(4)
    fifth_act(run)
    third = [e for e in run.events if e.type == event_types.PROPOSAL_READY][-1]
    third.data["requirements_revision"] = 2
    found = findings(5, run.records(scripted=False))
    assert found[0] == "the proposals are 1, 2 and 3 at revisions 1, 2 and 3, found 1, 2 and 3 at 1, 2 and 2"


def test_wishes_read_otherwise_in_the_fifth_act_are_found_out_on_the_scripted_model_alone():
    run = up_to(4)
    fifth_act(run)
    (created,) = [e for e in run.events if e.type == event_types.TRIP_CREATED and e.data["trip_id"] == 6]  # fmt: skip
    created.data["wishes"][0]["strength"] = "important"
    assert findings(5, run.records(scripted=False)) == []
    assert findings(5, run.records())[0].startswith("the wishes read are w1 (must, by 1, on 1 and 3)")


# The topics' partitions, the count every topic is created with.


def test_topics_of_three_partitions_each_pass_and_others_are_found_out():
    assert partitions_found({"booking": 3, "planning": 3}) == []
    assert partitions_found({"booking": 1}) == [
        "booking has 3 partitions, found 1",
        "planning has 3 partitions, found none",
    ]


# The event dashboard's history: every event published and received, on the dashboard started
# before the acts and on one started again after them.

SCRIPTS_RECEIVING = {event_types.TRIP_CREATED: "CustomerChannelScript", event_types.TRIP_REQUEST_REJECTED: "RejectedRequestScript"}  # fmt: skip
CONSUMED = {
    "PlannerAgent": {event_types.PLAN_REQUESTED},
    "BookingAgent": {
        event_types.TRIP_REQUESTED,
        event_types.TRIP_CHANGE_REQUESTED,
        event_types.OPTION_SELECTION_REQUESTED,
        event_types.PLAN_PROPOSED,
    },
}


def history_of(run: Run) -> list[dict]:
    """The dashboard's history of a run: each event published, each one received by an agent
    consuming its type, by the scripts, and each reception the run reports, in time order."""
    entries = [{"kind": "published", "at": e.time.isoformat(), "event": {"id": e.id}} for e in run.events]  # fmt: skip
    receptions = [(r.receiver, r.event_id, r.time) for r in run.received]
    for event in run.events:
        later = event.time + timedelta(milliseconds=500)
        receptions += [(receiver, event.id, later) for receiver, types in CONSUMED.items() if event.type in types]  # fmt: skip
        if event.type in SCRIPTS_RECEIVING:
            receptions.append((SCRIPTS_RECEIVING[event.type], event.id, later))
    entries += [
        {"kind": "received", "at": at.isoformat(), "receiver": receiver, "causationid": event_id}
        for receiver, event_id, at in receptions
    ]
    entries.sort(key=lambda entry: entry["at"])
    return [{**entry, "step": step} for step, entry in enumerate(entries, 1)]


@pytest.mark.parametrize("replay", [False, True], ids=["started before", "started after"])
def test_a_history_holding_every_event_published_and_received_passes(replay):
    run = up_to(5)
    assert dashboard_found(history_of(run), run.events, Receptions(run.received), replay) == []


def test_an_event_missing_from_the_history_is_found_out():
    run = up_to(5)
    entries = history_of(run)
    gone = run.events[0].id
    entries = [e for e in entries if e.get("event", {}).get("id") != gone]
    found = dashboard_found(entries, run.events, Receptions(run.received), replay=False)
    assert found == [f"published {event_types.TRIP_REQUESTED} {gone}"]


def test_a_reception_by_an_agent_missing_from_the_history_is_found_out():
    run = up_to(5)
    plan = next(e for e in run.events if e.type == event_types.PLAN_REQUESTED)
    entries = [e for e in history_of(run) if (e.get("receiver"), e.get("causationid")) != ("PlannerAgent", plan.id)]  # fmt: skip
    found = dashboard_found(entries, run.events, Receptions(run.received), replay=False)
    assert found == [f"PlannerAgent received {event_types.PLAN_REQUESTED} {plan.id}"]


def test_a_reception_reported_on_the_log_and_missing_from_the_history_is_found_out():
    run = up_to(5)
    reported = Receptions([*run.received, Reception("AuditConsumer", run.events[0].id, START)])
    found = dashboard_found(history_of(run), run.events, reported, replay=False)
    assert found == [f"AuditConsumer received {event_types.TRIP_REQUESTED} {run.events[0].id}"]


def test_a_history_with_no_reception_by_a_demo_script_is_found_out():
    run = up_to(5)
    entries = [e for e in history_of(run) if e.get("receiver") != "RejectedRequestScript"]
    found = dashboard_found(entries, run.events, Receptions(run.received), replay=False)
    assert found == ["a reception by the demo script RejectedRequestScript"]


def test_a_replayed_history_out_of_time_order_or_with_a_gap_in_its_steps_is_found_out():
    run = up_to(5)
    received = Receptions(run.received)
    shuffled = history_of(run)
    shuffled[0], shuffled[1] = shuffled[1], shuffled[0]
    gap = history_of(run)
    gap[-1]["step"] += 1
    assert dashboard_found(shuffled, run.events, received, replay=False) == []
    assert dashboard_found(gap, run.events, received, replay=False) == []
    assert dashboard_found(shuffled, run.events, received, replay=True) == ["the history is in time order"]  # fmt: skip
    assert dashboard_found(gap, run.events, received, replay=True) == [
        "the history's steps run from 1 with no gap"
    ]


# Every command of the README's demo is typed by `demos.sh`, apart from these, each with its reason.
ADAPTED = {
    "grep <correlationid> data/audit.log | wc -l": "the script reads its own audit directory, "
    "with the correlation id read from the records",
    "docker compose exec postgres psql -U agency -c \"select id, state->>'status' as status, "
    "version from trips where id = <trip_id>\"": "the script fills in the trip's id, read from "
    "the records",
}


def test_the_script_types_every_command_of_the_readmes_demo():
    chapter = Path(__file__).parent.parent
    readme, script = (chapter / "README.md").read_text(), (chapter / "demos.sh").read_text()
    assert missing(readme, script, ADAPTED) == []
