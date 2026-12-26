"""Selections and rejections on the Trip: every row of "A selection, case by case", the
rejections and their reasons, lapsed and expired offers, and a trip reopened by a change after
its approval. Every expected value is written by hand. Today is 1 February 2027 on the Trip's
clock; the trips travel in March 2027."""

import inspect
from datetime import timedelta

import pytest
from agentic_eda import eda
from agentic_eda.state import Refused
from booking_agent import trip as trip_module
from booking_agent.catalogue import CLOSEST
from booking_agent.combinations import Limits
from booking_agent.pricing import offer_ids
from booking_agent.trip import AcceptedOption, Asked, ChangedWish, ItemAnswer, ReadWish, Trip
from conftest import ANNA, J, P, breaking, budget, d, flights, flown, limit, stay, stayed
from conftest import trip as trip_of
from travel_agency.event_types import OPTION_SELECTION_REQUESTED, PROPOSAL_REJECTION_REQUESTED
from travel_agency.events.booking import (
    ItineraryApproved,
    ProposalReady,
    ProposalRejected,
    TripActionRefused,
    TripChanged,
)
from travel_agency.events.planning import FlightsWanted
from trips import (
    NOW,
    STATED,
    Ids,
    answer_with,
    change_requested,
    ids,
    judged_across,
    opened,
    option,
    planned,
    quoted,
    rejected,
    selected,
)


class Clock:
    """The Trip's clock, set by a test."""

    def __init__(self) -> None:
        self.at = NOW

    def __call__(self):
        return self.at


@pytest.fixture(autouse=True)
def clock(monkeypatch) -> Clock:
    set_to = Clock()
    monkeypatch.setattr(trip_module, "now", set_to)
    return set_to


def minutes(count: int):
    return NOW + timedelta(minutes=count)


# Anna flies from New York to Lisbon on the 10th and home on the 14th, staying between.
ROUND = trip_of(flights(1, [P(ANNA)], J(10), J(14)), stay(2, [P(ANNA)], 10, 14))
LISBON = stay(3, [P(ANNA)], 11, 12)  # a night added inside the stay, in another hotel


def plans_until(flights_until=None, stays_until=None) -> dict:
    """Two flights of two fares and one, and a hotel of two fares, their offers valid until the
    times given (a day after the clock where none is given)."""
    flights_until = flights_until or NOW + timedelta(days=1)
    stays_until = stays_until or NOW + timedelta(days=1)
    return {
        1: [
            quoted(flown([d(10), d(14)], [300, 250]), "f1a", "f1b", valid_until=flights_until),
            quoted(flown([d(10), d(14)], [200]), "f2a", valid_until=flights_until),
        ],
        2: [quoted(stayed(d(10), d(14), [400, 350]), "h1a", "h1b", valid_until=stays_until)],
    }


ADDED = {3: [quoted(stayed(d(11), d(12), [90]), "h9")]}


def proposed(plans=None, requirements=ROUND) -> tuple[Trip, list]:
    """Proposal 1, of two options: 1-02a with 2-01b (550.00), then 1-01b with 2-01b (600.00)."""
    trip, recorded = planned(requirements, plans or plans_until())
    assert trip.combine(recorded, ids=ids) == []
    trip.present([option("1-02a", "2-01b"), option("1-01b", "2-01b")])
    return trip, recorded


def approved_trip(plans=None) -> tuple[Trip, list]:
    trip, recorded = proposed(plans)
    (approval,) = trip.approve(selected(trip, 1, 1), ids=ids)
    assert isinstance(approval, ItineraryApproved) and trip.status == "approved"
    return trip, recorded


def changed(trip: Trip, requirements, **options) -> TripChanged:
    refusal = trip.change(change_requested(trip, requirements, **options))
    assert refusal is None, refusal
    return trip.changed()


def with_added(requirements):
    return requirements.model_copy(update={"items": [*requirements.items, LISBON]})


def with_budget(requirements, *budgets):
    return requirements.model_copy(update={"budgets": list(budgets)})


# --- A selection, case by case


def test_a_valid_option_of_the_current_proposal_with_nothing_awaited_is_approved():
    trip, _ = proposed()
    at = STATED + timedelta(minutes=7)  # the time of the request's event, not the Trip's clock
    (approval,) = trip.approve(selected(trip, 1, 2, at=at), ids=ids)
    assert approval == ItineraryApproved(
        trip_id=1,
        customer_id=1,
        proposal=1,
        proposal_reference="4SZLCW-1",
        rank=2,
        requirements_revision=1,
    )
    assert trip.accepted == AcceptedOption(
        proposal=1, rank=2, picks=trip.proposals[0].options[1].picks, accepted_at=at
    )
    assert trip.status == "approved"


def test_a_valid_option_of_the_current_proposal_while_requests_are_awaited_is_approved(clock):
    trip, recorded = proposed(plans_until(flights_until=minutes(10)))
    clock.at = minutes(6)  # the flights' offers have lapsed, and not expired
    trip.reject(rejected(trip, 1))
    (again,) = trip.combine(recorded, ids=ids)
    assert trip.awaiting
    (approval,) = trip.approve(selected(trip, 1, 1), ids=ids)
    assert isinstance(approval, ItineraryApproved)
    assert not trip.awaiting and trip.status == "approved"
    assert answer_with(trip, [again], plans_until()) == [None]  # a late answer publishes nothing


def test_an_expired_option_of_the_current_proposal_plans_its_expired_items_and_no_other(clock):
    """Driven through the answers: the stay's offers have lapsed and not expired, and only
    the flights are planned again; a fresh proposal follows."""
    trip, recorded = proposed(plans_until(flights_until=minutes(10), stays_until=minutes(30)))
    clock.at = minutes(26)
    refusal, request = trip.approve(selected(trip, 1, 1), ids=ids)
    assert refusal == TripActionRefused(
        trip_id=1,
        customer_id=1,
        reason="option 1 of proposal 4SZLCW-1 holds an offer expired for item 1, now planned again",
        request_type=OPTION_SELECTION_REQUESTED,
    )
    assert (request.item, request.request.reason) == (1, "an offer of the option chosen expired")
    assert trip.requirements_revision == 1 and trip.replanned_for_lapse
    assert trip.status == "planning" and trip.accepted is None
    fresh = answer_with(trip, [request], plans_until(flights_until=minutes(90)))
    assert trip.combine([fresh[0], recorded[1]], ids=ids) == []  # the stay is not planned again
    ready = trip.propose_unanswered()
    assert isinstance(ready, ProposalReady) and ready.proposal == 2


def test_an_expired_option_of_the_current_proposal_while_requests_are_awaited_is_refused(clock):
    trip, recorded = proposed(plans_until(flights_until=minutes(10)))
    clock.at = minutes(8)
    trip.reject(rejected(trip, 1))
    (again,) = trip.combine(recorded, ids=ids)
    clock.at = minutes(12)  # expired now
    (refusal,) = trip.approve(selected(trip, 1, 2), ids=ids)
    assert refusal.reason == "option 2 of proposal 4SZLCW-1 holds an offer expired for item 1"
    assert trip.record(1).awaited.request_id == again.request_id


def test_a_valid_option_of_a_past_proposal_puts_its_requirements_back_in_force():
    """Also no window (4): right after a change, nothing further is published."""
    trip, recorded = proposed()
    changed(trip, with_added(ROUND))
    (request,) = trip.request_planning(recorded, ids=ids)
    assert request.item == 3 and trip.requirements_revision == 2
    assert trip.approve(selected(trip, 1, 1), ids=ids) == [
        ItineraryApproved(
            trip_id=1,
            customer_id=1,
            proposal=1,
            proposal_reference="4SZLCW-1",
            rank=1,
            requirements_revision=1,
        )
    ]
    assert trip.requirements == ROUND and not trip.awaiting and trip.status == "approved"
    assert answer_with(trip, [request], ADDED) == [None]


def test_a_valid_option_of_a_past_proposal_with_nothing_awaited_is_approved():
    trip, recorded = proposed()
    changed(trip, with_budget(ROUND, budget(at_most=limit(700))))
    assert trip.request_planning(recorded, ids=ids) == []
    (approval,) = trip.approve(selected(trip, 1, 2), ids=ids)
    assert approval.requirements_revision == 1 and trip.status == "approved"


def test_an_expired_option_of_a_past_proposal_is_refused_and_nothing_changes(clock):
    trip, _ = proposed(plans_until(flights_until=minutes(10)))
    changed(trip, with_budget(ROUND, budget(at_most=limit(700))))
    clock.at = minutes(11)
    assert [type(e) for e in trip.approve(selected(trip, 1, 1), ids=ids)] == [TripActionRefused]
    assert trip.requirements_revision == 2 and not trip.awaiting and trip.accepted is None


def test_an_unknown_proposal_or_rank_is_refused():
    trip, _ = proposed()
    assert trip.approve(selected(trip, 3), ids=ids)[0].reason == "trip 4SZLCW has no proposal 3"
    assert (
        trip.approve(selected(trip, 1, 5), ids=ids)[0].reason == "proposal 4SZLCW-1 has no option 5"
    )


# --- the guards


def test_a_selection_and_a_rejection_by_another_customer_are_refused_first():
    trip, _ = approved_trip()
    trip.replanned_for_lapse = True
    (refusal,) = trip.approve(selected(trip, 1, customer=2), ids=ids)
    assert refusal == TripActionRefused(
        trip_id=1,
        customer_id=2,
        reason="customer 2 has no trip 4SZLCW",
        request_type=OPTION_SELECTION_REQUESTED,
    )
    assert trip.reject(rejected(trip, 1, customer=2)).reason == "customer 2 has no trip 4SZLCW"
    assert trip.replanned_for_lapse  # a request refused by a guard clears nothing


def test_a_selection_and_a_rejection_on_an_approved_trip_are_refused():
    trip, _ = approved_trip()
    assert trip.approve(selected(trip, 1, 2), ids=ids)[0].reason == "trip 4SZLCW is approved"
    assert trip.reject(rejected(trip, 1)).reason == "trip 4SZLCW is approved"
    assert trip.accepted.rank == 1


# --- the request each refusal names


def test_every_refusal_of_a_selection_names_a_selection_as_the_request_refused(clock):
    """The five refusals of `approve`, each by its reason: the two guards, an unknown option, an
    expired option of a past proposal, and an expired option planned again."""
    of_another, _ = proposed()
    on_approved, _ = approved_trip()
    unknown, _ = proposed()
    past, _ = proposed(plans_until(flights_until=minutes(10)))
    changed(past, with_budget(ROUND, budget(at_most=limit(700))))
    current, _ = proposed(plans_until(flights_until=minutes(10), stays_until=minutes(30)))
    clock.at = minutes(26)
    refusals = [
        of_another.approve(selected(of_another, 1, customer=2), ids=ids)[0],
        on_approved.approve(selected(on_approved, 1, 2), ids=ids)[0],
        unknown.approve(selected(unknown, 1, 5), ids=ids)[0],
        past.approve(selected(past, 1, 1), ids=ids)[0],
        current.approve(selected(current, 1, 1), ids=ids)[0],
    ]
    assert [refusal.reason for refusal in refusals] == [
        "customer 2 has no trip 4SZLCW",
        "trip 4SZLCW is approved",
        "proposal 4SZLCW-1 has no option 5",
        "option 1 of proposal 4SZLCW-1 holds an offer expired for item 1",
        "option 1 of proposal 4SZLCW-1 holds an offer expired for item 1, now planned again",
    ]
    assert [refusal.request_type for refusal in refusals] == [OPTION_SELECTION_REQUESTED] * 5


def test_every_refusal_of_a_rejection_names_a_rejection_as_the_request_refused(clock):
    """The five refusals of `reject`, each by its reason: the two guards, an unknown proposal, a
    past proposal, and plan requests awaited."""
    of_another, _ = proposed()
    on_approved, _ = approved_trip()
    unknown, _ = proposed()
    past, _ = proposed()
    changed(past, with_budget(ROUND, budget(at_most=limit(700))))
    planning, recorded = proposed(plans_until(flights_until=minutes(10)))
    clock.at = minutes(6)
    planning.reject(rejected(planning, 1))
    planning.combine(recorded, ids=ids)
    refusals = [
        of_another.reject(rejected(of_another, 1, customer=2)),
        on_approved.reject(rejected(on_approved, 1)),
        unknown.reject(rejected(unknown, 2)),
        past.reject(rejected(past, 1)),
        planning.reject(rejected(planning, 1)),
    ]
    assert [refusal.reason for refusal in refusals] == [
        "customer 2 has no trip 4SZLCW",
        "trip 4SZLCW is approved",
        "trip 4SZLCW has no proposal 2",
        "proposal 4SZLCW-1 answers revision 1, and revision 2 is in force",
        "trip 4SZLCW is being planned",
    ]
    assert [refusal.request_type for refusal in refusals] == [PROPOSAL_REJECTION_REQUESTED] * 5


def stored(trip: Trip) -> Trip:
    """The trip as the next activation loads it."""
    return eda.read_tolerantly(Trip, trip.model_dump(mode="json"))


def test_a_refused_selection_or_rejection_changes_nothing_the_mark_included():
    trip, _ = proposed()
    trip.replanned_for_lapse = True
    before = stored(trip)
    trip.approve(selected(trip, 9), ids=ids)  # refused for an unknown proposal, past the guards
    trip.approve(selected(trip, 1, 5), ids=ids)  # refused for an unknown rank
    trip.reject(rejected(trip, 2))  # refused for an unknown proposal
    assert stored(trip) == before and trip.replanned_for_lapse


def test_an_accepted_selection_clears_the_mark():
    trip, _ = proposed()
    trip.replanned_for_lapse = True
    (approval,) = trip.approve(selected(trip, 1), ids=ids)
    assert isinstance(approval, ItineraryApproved) and not trip.replanned_for_lapse


def test_an_accepted_rejection_clears_the_mark():
    trip, _ = proposed()
    trip.replanned_for_lapse = True
    assert isinstance(trip.reject(rejected(trip, 1)), ProposalRejected)
    assert not trip.replanned_for_lapse


def past_and_expired(clock) -> tuple[Trip, list, Asked]:
    """Proposal 1 past, its flights' offer expired, and the change's one re-plan spent on it."""
    trip, recorded = proposed(plans_until(flights_until=minutes(10)))
    clock.at = minutes(12)
    changed(trip, with_budget(ROUND, budget(at_most=limit(5000))))
    (again,) = trip.request_planning(recorded, reason="a budget", ids=ids)
    assert (again.item, again.request.reason) == (1, "an offer of its plan lapsed")
    assert trip.replanned_for_lapse
    return trip, recorded, again


def test_a_refused_selection_of_an_expired_option_of_a_past_proposal_changes_nothing(clock):
    trip, _, _ = past_and_expired(clock)
    before = stored(trip)
    (refusal,) = trip.approve(selected(trip, 1, 1), ids=ids)
    assert isinstance(refusal, TripActionRefused)
    assert stored(trip) == before


def test_one_change_is_followed_by_one_round_of_planning_for_lapsed_offers(clock):
    """A refused selection between them spends nothing and clears nothing."""
    trip, recorded, again = past_and_expired(clock)
    trip.approve(selected(trip, 1, 1), ids=ids)  # refused: past and expired
    lapsing = {1: [quoted(flown([d(10), d(14)], [300]), "f9", valid_until=minutes(14))]}
    (fresh,) = answer_with(trip, [again], lapsing)
    assert trip.combine([fresh, recorded[1]], ids=ids) == []  # the proposing turn opens


def test_the_mark_is_set_by_the_planning_for_a_lapsed_offer_never_by_a_reasons_words(clock):
    """A change giving as its reason the words of a re-plan for lapsed offers plans its
    changed item, sets no mark, and leaves the stay's later lapse its one re-plan."""
    trip, recorded = planned(ROUND, plans_until(stays_until=minutes(20)))
    assert trip.combine(recorded, ids=ids) == []
    trip.present([option("1-02a", "2-01b")])
    clock.at = minutes(10)  # nothing has lapsed
    from_boston = J(10).model_copy(update={"origin": "BOS"})  # a change of item 1 alone
    boston = ROUND.model_copy(
        update={"items": [flights(1, [P(ANNA)], from_boston, J(14)), ROUND.items[1]]}
    )
    changed(trip, boston, reason="an offer of its plan lapsed")
    (request,) = trip.request_planning(recorded, reason="an offer of its plan lapsed", ids=ids)
    assert request.item == 1 and not trip.replanned_for_lapse
    clock.at = minutes(16)  # the stay's offer, valid until minute 20, has lapsed
    (fresh,) = answer_with(trip, [request], plans_until(flights_until=minutes(600)))
    (again,) = trip.combine([fresh, recorded[1]], ids=ids)
    assert (again.item, again.request.reason) == (2, "an offer of its plan lapsed")
    assert trip.replanned_for_lapse


# --- rejections


def test_a_rejection_of_an_unknown_or_a_past_proposal_is_refused():
    trip, _ = proposed()
    assert trip.reject(rejected(trip, 2)).reason == "trip 4SZLCW has no proposal 2"
    changed(trip, with_budget(ROUND, budget(at_most=limit(700))))
    assert trip.reject(rejected(trip, 1)).reason == (
        "proposal 4SZLCW-1 answers revision 1, and revision 2 is in force"
    )
    assert trip.revisions[0].rejected == []


def test_a_rejection_while_plan_requests_are_awaited_is_refused(clock):
    trip, recorded = proposed(plans_until(flights_until=minutes(10)))
    clock.at = minutes(6)
    trip.reject(rejected(trip, 1))
    trip.combine(recorded, ids=ids)
    assert trip.reject(rejected(trip, 1)).reason == "trip 4SZLCW is being planned"


def test_a_rejection_records_every_option_with_the_reason_and_the_request_time():
    trip, recorded = proposed()
    drawn = [plan.request_id for plan in recorded]
    at = STATED + timedelta(hours=2)
    assert trip.reject(rejected(trip, 1, "these flights depart too early", at=at)) == (
        ProposalRejected(
            trip_id=1, customer_id=1, proposal=1, reason="these flights depart too early"
        )
    )
    assert [(o.offers, o.reason, o.rejected_at) for o in trip.revision.rejected] == [
        ([["f2a"], ["h1b"]], "these flights depart too early", at),
        ([["f1b"], ["h1b"]], "these flights depart too early", at),
    ]
    assert [(o.codes, o.plans) for o in trip.revision.rejected] == [
        (["1-02a", "2-01b"], drawn),
        (["1-01b", "2-01b"], drawn),
    ]
    assert trip.status == "proposed"  # until the outcome of the same activation's combining


def test_two_rejections_leave_out_the_options_of_both(clock):
    trip, recorded = planned(ROUND, plans_until())
    trip.combine(recorded, ids=ids)
    trip.present([option("1-02a", "2-01b")])
    trip.reject(rejected(trip, 1, "too early"))
    trip.combine(recorded, ids=ids)
    trip.present([option("1-01b", "2-01b")])
    trip.reject(rejected(trip, 2, "still too early"))
    trip.combine(recorded, ids=ids)
    for fares in (("1-02a", "2-01b"), ("1-01b", "2-01b")):
        with pytest.raises(Refused, match="the parties rejected this"):
            trip.present([option(*fares)])
    assert trip.present([option("1-01a", "2-01a")]).proposal == 3
    assert trip.rejections == [(STATED, "too early"), (STATED, "still too early")]


UNQUOTED = {1: [flown([d(10), d(14)], [300, 250])], 2: [stayed(d(10), d(14), [400, 350])]}


def test_a_fare_planned_without_a_quote_is_rejected_alone():
    """Fares planned without a quote hold no offer id: each is known by its code."""
    trip, recorded = planned(ROUND, UNQUOTED)
    assert trip.combine(recorded, ids=ids) == []
    trip.present([option("1-01a", "2-01a")])
    assert isinstance(trip.reject(rejected(trip, 1)), ProposalRejected)
    assert trip.combine(recorded, ids=ids) == []
    with pytest.raises(Refused, match="the parties rejected this"):
        trip.present([option("1-01a", "2-01a")])
    assert trip.present([option("1-01b", "2-01b")]).proposal == 2


def test_after_a_rejection_of_fares_planned_without_a_quote_code_proposes_the_others():
    trip, recorded = planned(ROUND, UNQUOTED)
    trip.combine(recorded, ids=ids)
    trip.present([option("1-01a", "2-01a")])
    trip.reject(rejected(trip, 1))
    trip.combine(recorded, ids=ids)
    assert isinstance(trip.propose_unanswered(), ProposalReady)


def answered_otherwise(trip: Trip) -> None:
    """Every item's recorded plan answering a brief other than the one in force, as a later
    build composing briefs otherwise leaves it: every item is planned again within the
    requirements in force."""
    for record in trip.items:
        earlier = record.plan.brief.model_copy(
            update={"wishes": [judged_across("an earlier wish")]}
        )
        record.plan = record.plan.model_copy(update={"brief": earlier})


def test_a_rejected_fare_planned_without_a_quote_is_known_in_its_own_plan_alone():
    """Every item planned again within the requirements in force: the code names a fare of
    another plan, and the rejected option names nothing on offer."""
    trip, recorded = planned(ROUND, UNQUOTED)
    trip.combine(recorded, ids=ids)
    trip.present([option("1-01a", "2-01a")])
    trip.reject(rejected(trip, 1))
    answered_otherwise(trip)
    requests = trip.combine(recorded, ids=ids)
    assert [r.item for r in requests] == [1, 2]
    assert trip.combine(answer_with(trip, requests, UNQUOTED), ids=ids) == []
    assert trip.present([option("1-01a", "2-01a")]).proposal == 2


def test_a_rejection_with_a_lapsed_offer_plans_its_item_again(clock):
    trip, recorded = proposed(plans_until(flights_until=minutes(10)))
    clock.at = minutes(8)
    assert isinstance(trip.reject(rejected(trip, 1)), ProposalRejected)
    (again,) = trip.combine(recorded, ids=ids)
    assert (again.item, again.request.reason) == (1, "an offer of its plan lapsed")
    assert trip.replanned_for_lapse and trip.status == "planning"


def test_a_rejections_reason_outlasts_a_change_on_a_trip_never_approved():
    """The reason is shown to the next proposing turn, and no rejected option is held on the
    new revision."""
    trip, recorded = proposed()
    trip.reject(rejected(trip, 1, "these flights depart too early"))
    trip.combine(recorded, ids=ids)
    trip.present([option("1-01a", "2-01a")])
    changed(trip, with_budget(ROUND, budget(at_most=limit(700))))
    assert trip.request_planning(recorded, ids=ids) == []
    assert trip.combine(recorded, ids=ids) == []
    assert trip.rejections == [(STATED, "these flights depart too early")]
    assert trip.revision.rejected == []
    assert trip.present([option("1-02a", "2-01b")]).proposal == 3  # rejected on revision 1


# --- no window between a fact and its planning: the halves needing a proposal


def test_a_change_of_dates_and_back_before_any_answer_proposes_on_the_plan_in_force():
    asked = trip_of(flights(1, [P(ANNA)], J(10)))
    trip, (first,) = opened(asked)
    changed(trip, trip_of(flights(1, [P(ANNA)], J(11))))
    (second,) = trip.request_planning(ids=ids)
    changed(trip, asked)
    (third,) = trip.request_planning(ids=ids)
    one = {1: [quoted(flown([d(10)], [120]), "f10")]}
    assert answer_with(trip, [first, second], one) == [None, None]
    plans = answer_with(trip, [third], one)
    (ready,) = trip.combine(plans, ids=ids)
    assert trip.proposals[0].plans == [third.request_id]
    assert ready.itineraries[0].picks[0].offered == one[1][0].offered
    assert trip.requirements.items[0].wanted == FlightsWanted(kind="flights", journeys=[J(10)])


def test_a_selection_of_an_option_of_a_rejected_proposal_is_approved_and_publishes_nothing_more():
    trip, recorded = proposed()
    trip.reject(rejected(trip, 1))
    trip.combine(recorded, ids=ids)
    trip.present([option("1-01a", "2-01a")])
    events = trip.approve(selected(trip, 1, 1), ids=ids)
    assert [type(e) for e in events] == [ItineraryApproved]
    assert trip.accepted.proposal == 1 and trip.status == "approved"


# --- a trip reopened by a change after its approval


def test_an_item_added_on_an_approved_trip_is_planned_proposed_and_chosen_again():
    trip, recorded = approved_trip()
    changed(trip, with_added(ROUND))
    requests = trip.request_planning(recorded, ids=ids)
    assert [r.item for r in requests] == [3] and trip.status == "planning"
    plans = [*recorded, *answer_with(trip, requests, ADDED)]
    assert trip.combine(plans, ids=ids) == [] and trip.status == "new"
    trip.present([option("1-02a", "2-01b", "3-01a")])
    assert trip.status == "proposed"
    (approval,) = trip.approve(selected(trip, 2), ids=ids)
    assert approval.requirements_revision == 2 and trip.status == "approved"


def test_an_item_added_after_the_accepted_offers_lapsed_plans_them_too_and_proposes(clock):
    """No stall."""
    trip, recorded = approved_trip(plans_until(minutes(10), minutes(10)))
    clock.at = minutes(20)
    changed(trip, with_added(ROUND))
    requests = trip.request_planning(recorded, ids=ids)
    assert [(r.item, r.request.reason) for r in requests] == [
        (1, "an offer of its plan lapsed"),
        (2, "an offer of its plan lapsed"),
        (3, None),
    ]
    plans = answer_with(trip, requests, {**plans_until(minutes(90), minutes(90)), **ADDED})
    assert trip.combine(plans, ids=ids) == []
    assert trip.propose_unanswered().proposal == 2 and trip.status == "proposed"


def test_after_a_change_the_earlier_accepted_option_may_be_chosen_again():
    trip, recorded = approved_trip()
    changed(trip, with_added(ROUND))
    plans = [*recorded, *answer_with(trip, trip.request_planning(recorded, ids=ids), ADDED)]
    trip.combine(plans, ids=ids)
    trip.present([option("1-01b", "2-01b", "3-01a")])
    (approval,) = trip.approve(selected(trip, 1, 1), ids=ids)
    assert approval.requirements_revision == 1
    assert trip.requirements == ROUND and trip.status == "approved"


def test_the_proposing_turn_after_a_change_names_the_earlier_choice():
    """An item added since has no line."""
    trip, recorded = approved_trip()
    changed(trip, with_added(ROUND))
    plans = [*recorded, *answer_with(trip, trip.request_planning(recorded, ids=ids), ADDED)]
    trip.combine(plans, ids=ids)
    earlier = trip.proposing.catalogue.earlier
    assert [(e.pick.item, e.code) for e in earlier] == [(1, "1-02a"), (2, "2-01b")]
    assert [e.pick for e in earlier] == trip.accepted.picks


def test_the_earlier_choice_names_no_code_absent_from_the_catalogue_when_its_offer_lapsed(clock):
    """The hotel of the earlier pick lapsed, and the one re-plan is spent."""
    trip, recorded = approved_trip(plans_until(stays_until=minutes(10)))
    clock.at = minutes(20)
    changed(trip, with_budget(ROUND, budget(at_most=limit(900))))
    (again,) = trip.request_planning(recorded, ids=ids)
    assert again.item == 2
    still = quoted(stayed(d(10), d(14), [400, 350]), "h1a", "h1b", valid_until=minutes(10))
    fresh = quoted(stayed(d(10), d(14), [380]), "h5", valid_until=minutes(90))
    plans = [recorded[0], *answer_with(trip, [again], {2: [still, fresh]})]
    assert trip.combine(plans, ids=ids) == []
    catalogue = trip.proposing.catalogue
    shown = {code for each in catalogue.shown for code in each.codes}
    assert [(e.pick.item, e.code) for e in catalogue.earlier] == [(1, "1-02a"), (2, None)]
    assert {e.code for e in catalogue.earlier if e.code} <= shown
    assert "2-01b" not in shown


def test_an_earlier_pick_past_its_items_share_is_still_shown():
    many = plans_until()
    many[2] = [quoted(stayed(d(10), d(14), [300 + n]), f"h{n}") for n in range(4)] + [
        quoted(stayed(d(10), d(14), [999]), "h-chosen")
    ]
    trip, recorded = planned(ROUND, many)
    trip.combine(recorded, ids=ids)
    trip.present([option("1-02a", "2-05a")])
    trip.approve(selected(trip, 1), ids=ids)
    changed(trip, with_budget(ROUND, budget(at_most=limit(2000))))
    trip.request_planning(recorded, ids=ids)
    trip.combine(recorded, cap=4, ids=ids)
    catalogue = trip.proposing.catalogue
    assert [s.codes for s in catalogue.shown if s.item == 2] == [("2-01a",), ("2-05a",)]
    assert catalogue.earlier[1].code == "2-05a"


def test_code_holds_no_proposal_to_the_closest_combination_and_its_fallback_leaves_it_out():
    """On a reopened trip `present` accepts an option further from the one approved, and
    a turn ended unanswered presents what it presents on a trip never approved."""
    liking = with_budget(ROUND, budget(at_most=limit(2000, firm=False)))
    plans = plans_until()
    cheaper = plans[1][1].offered  # the second flights, under a number of their own
    segments = [j.segments[0].model_copy(update={"number": "777"}) for j in cheaper.journeys]
    journeys = [
        j.model_copy(update={"segments": [s]})
        for j, s in zip(cheaper.journeys, segments, strict=True)
    ]
    other = cheaper.model_copy(update={"journeys": journeys})
    plans[1][1] = plans[1][1].model_copy(update={"offered": other})

    def reopened() -> Trip:
        trip, recorded = planned(ROUND, plans)
        trip.combine(recorded, ids=ids)
        trip.present([option("1-01a", "2-01a")])
        trip.approve(selected(trip, 1), ids=ids)
        changed(trip, liking)
        trip.request_planning(recorded, ids=ids)
        assert trip.combine(recorded, ids=ids) == []
        return trip

    trip = reopened()
    assert [c.names for c in trip.proposing.catalogue.computed if c.kept] == [(CLOSEST,)]
    never, recorded = planned(liking, plans)
    never.combine(recorded, ids=ids)
    presented, expected = trip.propose_unanswered(), never.propose_unanswered()
    assert presented.itineraries == expected.itineraries
    assert [i.label for i in presented.itineraries] == ["The cheapest and the fastest"]
    ready = reopened().present([option("1-02a", "2-01b")])
    assert isinstance(ready, ProposalReady)


# --- the items asked about since the approval


def for_items(words: str, *applying: int, items=(1, 2)) -> ReadWish:
    """A wish of Anna's applying to the items named, of the items of the trip."""
    answers = [ItemAnswer(item=n, applies=n in applying, reason="read") for n in items]
    return ReadWish(wish=words, asked_by=[ANNA], strength="important", scope="items", items=answers)


def elsewhere(alternative):
    """The alternative with other flights on the same days, or with another hotel."""
    offered = alternative.offered
    if offered.kind == "stay":
        changed = {"hotel": "Hotel Chiado"}
    else:
        segments = [j.segments[0].model_copy(update={"number": "777"}) for j in offered.journeys]
        changed = {
            "journeys": [
                j.model_copy(update={"segments": [s]})
                for j, s in zip(offered.journeys, segments, strict=True)
            ]
        }
    return alternative.model_copy(update={"offered": offered.model_copy(update=changed)})


LATE = "a flight home after noon"
FLIGHTS = quoted(flown([d(10), d(14)], [300]), "f1")
OTHER_FLIGHTS = quoted(elsewhere(flown([d(10), d(14)], [200])), "f2")
HOTEL = quoted(stayed(d(10), d(14), [400]), "h1")
OTHER_HOTEL = quoted(elsewhere(stayed(d(10), d(14), [350])), "h2")
FIRST = {1: [FLIGHTS, OTHER_FLIGHTS], 2: [HOTEL, OTHER_HOTEL]}  # approved: 1-01a and 2-01a


def asked_since(first: dict, again: dict, *wishes: ReadWish) -> tuple[Trip, list]:
    """A trip approved on 1-01a and 2-01a of the first plans, then changed by the wishes given,
    with the items asked about planned again; its proposing turn open, and its plans."""
    trip, recorded = planned(ROUND, first)
    assert trip.combine(recorded, ids=ids) == []
    trip.present([option("1-01a", "2-01a")])
    trip.approve(selected(trip, 1), ids=ids)
    words = "; ".join(wish.wish for wish in wishes)
    assert trip.change(change_requested(trip, ROUND, preferences=words)) is None
    trip.merge_wishes(added=list(wishes), changed=[], withdrawn=[])
    plans = [*recorded, *answer_with(trip, trip.request_planning(recorded, ids=ids), again)]
    assert trip.combine(plans, ids=ids) == []
    return trip, plans


def closest_of(trip: Trip):
    """The combination closest to the option approved, as the turn shows it, or None."""
    return next((c for c in trip.proposing.catalogue.computed if CLOSEST in c.names), None)


def test_an_item_asked_about_since_the_approval_is_held_to_the_marks_of_its_new_plan():
    """The flights approved break the wish stated since; nothing was said of the hotel."""
    again = {1: [breaking(FLIGHTS, LATE), OTHER_FLIGHTS]}
    trip, _ = asked_since(FIRST, again, for_items(LATE, 1))
    assert trip.items_held_to_marks == {1: ("w1",)}
    assert closest_of(trip).priced.codes == ("1-02a", "2-01a")
    assert closest_of(trip).held_to_marks == {1: ("w1",)}


def test_an_item_with_its_pick_marked_when_approved_is_not_held():
    """The hotel was approved with a liking broken by its fare, and the flights with none."""
    first = {**FIRST, 2: [breaking(HOTEL, "a pool", fare=0), OTHER_HOTEL]}
    trip, _ = asked_since(first, first, for_items("quiet", 1, 2))
    assert trip.items_held_to_marks == {1: ("w1",)}
    assert closest_of(trip).priced.codes == ("1-01a", "2-01a")


def test_an_item_added_since_is_held_for_a_wish_of_the_approval_applied_to_it():
    """It had no pick, so nothing marked was approved on it."""
    trip, recorded = planned(ROUND, FIRST, wishes=[for_items("quiet", 2)])
    trip.combine(recorded, ids=ids)
    trip.present([option("1-01a", "2-01a")])
    trip.approve(selected(trip, 1), ids=ids)
    assert trip.change(change_requested(trip, with_added(ROUND))) is None
    quiet = for_items("quiet", 2, 3, items=(1, 2, 3)).model_dump() | {"id": "w1", "wish": None}
    trip.merge_wishes(added=[], changed=[ChangedWish(**quiet)], withdrawn=[])
    loud = breaking(quoted(stayed(d(11), d(12), [90]), "h8"), "quiet")
    added = {3: [loud, quoted(stayed(d(11), d(12), [120]), "h9")]}
    plans = [*recorded, *answer_with(trip, trip.request_planning(recorded, ids=ids), added)]
    assert trip.combine(plans, ids=ids) == []
    assert trip.items_held_to_marks == {3: ("w1",)}
    assert closest_of(trip).priced.codes == ("1-01a", "2-01a", "3-02a")


def test_no_item_is_held_after_a_rejection_or_an_approval_or_with_no_option_approved():
    again = {1: [breaking(FLIGHTS, LATE), OTHER_FLIGHTS]}
    trip, plans = asked_since(FIRST, again, for_items(LATE, 1))
    trip.present([option("1-02a", "2-02a")])
    trip.reject(rejected(trip, 2, "too dear"))
    assert trip.combine(plans, ids=ids) == []
    assert closest_of(trip) is None
    assert not any(c.held_to_marks for c in trip.proposing.catalogue.computed)
    trip.present([option("1-02a", "2-01a")])
    trip.approve(selected(trip, 3), ids=ids)
    assert trip.items_held_to_marks == {}
    changed(trip, with_budget(ROUND, budget(at_most=limit(2000))))
    assert trip.items_held_to_marks == {}  # the wish was stated before the last approval
    never, recorded = planned(ROUND, FIRST, wishes=[for_items(LATE, 1)])
    never.combine(recorded, ids=ids)
    assert never.items_held_to_marks == {}


def reopened_past_its_share(cap: int) -> Trip:
    """The earlier choice holds the fifth hotel, past the item's share at any cap below 150."""
    many = plans_until()
    many[2] = [quoted(stayed(d(10), d(14), [300 + n]), f"h{n}") for n in range(4)] + [
        quoted(stayed(d(10), d(14), [999]), "h-chosen")
    ]
    trip, recorded = planned(ROUND, many)
    trip.combine(recorded, ids=ids)
    trip.present([option("1-02a", "2-05a")])
    trip.approve(selected(trip, 1), ids=ids)
    changed(trip, with_budget(ROUND, budget(at_most=limit(2000))))
    trip.request_planning(recorded, ids=ids)
    assert trip.combine(recorded, cap=cap, ids=ids) == []
    return trip


@pytest.mark.parametrize("cap", [1, 2, 4])
def test_the_earlier_choice_and_codes_combinations_are_shown_and_presented_at_any_cap(cap):
    """Kept past the cap, so `present` refuses none of them as a fare not shown."""
    catalogue = reopened_past_its_share(cap).proposing.catalogue
    shown = {code for each in catalogue.shown for code in each.codes}
    earlier = tuple(each.code for each in catalogue.earlier)
    combinations = [each.priced.codes for each in catalogue.computed]
    assert earlier == ("1-02a", "2-05a") and combinations
    for codes in [earlier, *combinations]:
        assert set(codes) <= shown
        ready = reopened_past_its_share(cap).present([option(*codes)])
        assert isinstance(ready, ProposalReady)


def test_a_reopened_trip_past_the_builds_limit_shows_the_earlier_pick_under_its_code():
    """Past the limit the request is cut by equal share, keeping the earlier choice."""
    many = plans_until()
    many[2] = [quoted(stayed(d(10), d(14), [300 + n]), f"h{n}") for n in range(5)]
    trip, recorded = planned(ROUND, many)
    trip.combine(recorded, ids=ids)
    trip.present([option("1-02a", "2-05a")])
    trip.approve(selected(trip, 1), ids=ids)
    changed(trip, with_budget(ROUND, budget(at_most=limit(2000))))
    readings = iter([0.0, 5.0])
    trip.combine(recorded, cap=4, limits=Limits(clock=lambda: next(readings, 5.0)), ids=ids)
    turn = trip.proposing
    assert turn.answers.in_full is False
    assert [s.codes for s in turn.catalogue.shown if s.item == 2] == [("2-01a",), ("2-05a",)]
    assert turn.catalogue.earlier[1].code == "2-05a"


def test_a_budget_placed_on_an_item_chosen_back_and_placed_again_plans_that_item():
    """No activation raises."""
    trip, recorded = approved_trip()
    on_stay = with_budget(ROUND, budget([2], at_most=limit(380)))
    changed(trip, on_stay)
    (first,) = trip.request_planning(recorded, ids=ids)
    assert first.item == 2
    trip.approve(selected(trip, 1), ids=ids)
    assert trip.status == "approved" and not trip.awaiting
    changed(trip, on_stay)
    (second,) = trip.request_planning(recorded, ids=ids)
    assert second.item == 2 and second.request.price is not None
    plans = [recorded[0], *answer_with(trip, [second], plans_until())]
    assert trip.combine(plans, ids=ids) == []
    assert isinstance(trip.propose_unanswered(), ProposalReady)


def test_a_change_and_a_change_back_on_an_approved_trip_end_proposed():
    trip, recorded = approved_trip()
    changed(trip, with_budget(ROUND, budget(at_most=limit(900))))
    changed(trip, ROUND)
    assert trip.request_planning(recorded, ids=ids) == []
    assert trip.combine(recorded, ids=ids) == []
    trip.propose_unanswered()
    assert trip.status == "proposed" and trip.accepted.proposal == 1


def test_a_rejection_after_a_reopen_proposes_again_with_the_earlier_picks_and_the_rejected():
    trip, recorded = approved_trip()
    accepted = trip.accepted
    changed(trip, with_budget(ROUND, budget(at_most=limit(900))))
    trip.combine(recorded, ids=ids)
    trip.present([option("1-01b", "2-01b")])
    assert isinstance(trip.reject(rejected(trip, 2, "the flights are too dear")), ProposalRejected)
    assert trip.combine(recorded, ids=ids) == []
    assert [(e.pick.item, e.code) for e in trip.proposing.catalogue.earlier] == [
        (1, "1-02a"),
        (2, "2-01b"),
    ]
    assert [o.offers for o in trip.revision.rejected] == [[["f1b"], ["h1b"]]]
    assert trip.status == "proposed" and trip.accepted == accepted
    ready = trip.propose_unanswered()
    assert ready.proposal == 3 and trip.status == "proposed"
    offered = [[offer_ids(pick.fare) for pick in o.picks] for o in ready.itineraries]
    assert offered and [("f1b",), ("h1b",)] not in offered


def test_an_approval_closes_the_open_question():
    trip, recorded = proposed()
    trip.reject(rejected(trip, 1))
    trip.combine(recorded, ids=ids)
    trip.request_clarification("Which flights would suit?")
    assert trip.clarification is not None and trip.status == "awaiting clarification"
    (approval,) = trip.approve(selected(trip, 1, 2), ids=ids)
    assert isinstance(approval, ItineraryApproved)
    assert trip.clarification is None and trip.status == "approved"


# --- the seams


def test_every_reader_of_the_open_items_asks_the_one_function(monkeypatch):
    """Planning, combining with the fares on offer, the catalogue and the list of suggestions,
    the shortcut, the expiry check of approve, and the check of change: a seam for the reserved
    items of a later chapter. The check of present and code's proposal and question read the
    fares on offer of their turn, found by combining."""
    asked = []
    answering = Trip.open_items

    def counted(trip):
        asked.append(True)
        return answering(trip)

    monkeypatch.setattr(Trip, "open_items", counted)

    def asks(call) -> bool:
        asked.clear()
        call()
        return bool(asked)

    trip, recorded = planned(ROUND, plans_until())
    assert asks(lambda: trip.combine(recorded, ids=ids))
    assert asks(lambda: trip._suggestion_problem(ROUND))
    assert set(trip.proposing.on_offer) == {1, 2}
    trip.present([option("1-02a", "2-01b")])
    assert asks(lambda: trip.approve(selected(trip, 1), ids=ids))
    assert asks(lambda: trip.change(change_requested(trip, with_added(ROUND))))
    assert asks(lambda: trip.request_planning(recorded, ids=ids))
    sole, plans = planned(
        ROUND, {1: [flown([d(10), d(14)], [200])], 2: [stayed(d(10), d(14), [350])]}
    )
    assert asks(lambda: sole.combine(plans, ids=ids))
    empty, plans = planned(ROUND, {**plans_until(), 2: []})
    assert asks(lambda: empty.combine(plans, ids=ids))


def test_every_operation_is_synchronous():
    """The calls of one model response run one after another, in their order."""
    operations = [
        "open",
        "scope_wishes",
        "scope_unanswered",
        "created",
        "changed",
        "merge_wishes",
        "merge_unanswered",
        "request_planning",
        "record_answer",
        "change",
        "combine",
        "present",
        "request_clarification",
        "propose_unanswered",
        "approve",
        "reject",
    ]
    for name in operations:
        assert callable(getattr(Trip, name))
        assert not inspect.iscoroutinefunction(getattr(Trip, name)), name
    assert not any(inspect.iscoroutinefunction(member) for _, member in inspect.getmembers(Trip))


# --- the ids of the requests made by `combine` and by `approve`


def test_a_combine_planning_again_takes_its_ids_from_one_call(clock):
    trip, recorded = proposed(plans_until(flights_until=minutes(10)))
    clock.at = minutes(6)  # the flights' offers have lapsed
    trip.reject(rejected(trip, 1))
    given = Ids()
    (again,) = trip.combine(recorded, ids=given)
    assert given.calls == [[again.request_id]]
    assert (again.item, given.handed) == (1, [[again.request]])
    assert trip.record(1).awaited.request_id == again.request_id


def test_an_approval_planning_again_takes_its_ids_from_one_call(clock):
    trip, _ = proposed(plans_until(flights_until=minutes(10), stays_until=minutes(30)))
    clock.at = minutes(26)
    given = Ids()
    _, again = trip.approve(selected(trip, 1, 1), ids=given)
    assert given.calls == [[again.request_id]]
    assert (again.item, given.handed) == (1, [[again.request]])
    assert trip.record(1).awaited.request_id == again.request_id


def test_an_approval_asking_for_no_request_takes_no_id(clock):
    trip, _ = proposed()
    given = Ids()
    (approval,) = trip.approve(selected(trip, 1, 1), ids=given)
    assert isinstance(approval, ItineraryApproved) and given.calls == []
