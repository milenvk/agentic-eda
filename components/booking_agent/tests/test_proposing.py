"""The proposing turn on the Trip: `combine`, `present`, `request_clarification`, and code's
own proposal or question when the model's turn ends with no accepted call. Every cell of the
table of how a turn ends is driven by calls of the Trip's operations, and each ends in exactly
one event of the turn, with the cause filled by code. Every expected value is written by hand.
Today is 1 February 2027 on the Trip's clock; the trips travel in March 2027."""

import ast
import inspect
import re
import signal
import typing
from datetime import timedelta

import generated
import pytest
from agentic_eda import eda
from agentic_eda.state import Refused
from booking_agent import requests as requests_module
from booking_agent import trip as trip_module
from booking_agent.catalogue import BEST_VALUE, FASTEST, ON_DATES_ASKED, cut_words
from booking_agent.combinations import Limits
from booking_agent.trip import SOLE, Asked, ChangedWish, GivenUpWish, ItemAnswer, ReadWish, Trip
from conftest import ANNA, BEA, DAVID, J, P, budget, d, flights, flown, limit, stay, stayed, usd
from conftest import trip as trip_of
from pydantic import ValidationError
from test_combinations import NO_VALID
from travel_agency.events.booking import (
    BrokenLimit,
    ClarificationRequested,
    Everything,
    GivenUp,
    NamedParty,
    ProposalReady,
    ProposalRejected,
    TripRequestRejected,
)
from trips import (
    NOW,
    STATED,
    answer_with,
    answered,
    change_requested,
    given_up,
    ids,
    nothing_found,
    opened,
    option,
    planned,
    quoted,
    rejected,
    requested,
)

EVERYTHING = Everything(kind="everything")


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


# Anna flies from New York to Lisbon on the 10th and home on the 14th, staying between; the
# whole trip has a highest total of 600 as a liking.
ROUND = trip_of(
    flights(1, [P(ANNA)], J(10), J(14)),
    stay(2, [P(ANNA)], 10, 14),
    budgets=[budget(at_most=limit(600, firm=False))],
)
# The first flights are the faster and break Anna's wish for a window seat; their first fare
# holds the basis best value and breaks a liking for a free exchange. The first hotel's first
# fare holds the basis best value too.
FASTER = quoted(flown([d(10), d(14)], [300, 250], minutes=[400, 400], best=0), "f1a", "f1b")
FASTER = FASTER.model_copy(
    update={
        "breaks": ["a window seat"],
        "fares": [
            FASTER.fares[0].model_copy(update={"breaks": ["a free exchange"]}),
            FASTER.fares[1],
        ],
    }
)
SLOWER = quoted(flown([d(10), d(14)], [200], minutes=[600, 600]), "f2a")
HOTEL = quoted(stayed(d(10), d(14), [400, 350], best=0), "h1a", "h1b")
DEARER = quoted(stayed(d(10), d(14), [500]), "h2a")
PLANS = {1: [FASTER, SLOWER], 2: [HOTEL, DEARER]}
# The combinations computed by code: the cheapest 1-02a and 2-01b (550.00), also the cheapest
# on the dates asked for; the fastest 1-01b and 2-01b (600.00); the one of best-value fares
# 1-01a and 2-01a (700.00), 100.00 past the liking.

SHIFTED_EARLIER = "Every date of items 1 and 2, one day earlier."


def proposing(requirements=ROUND, plans=PLANS, **combining) -> tuple[Trip, list]:
    """A trip planned and combined, its proposing turn open."""
    trip, recorded = planned(requirements, plans)
    assert trip.combine(recorded, **combining, ids=ids) == []
    assert trip.proposing is not None and trip.status == "new"
    return trip, recorded


def presented(trip: Trip, *fares: str) -> ProposalReady:
    ready = trip.present([option(*fares)])
    assert isinstance(ready, ProposalReady)
    return ready


# --- a valid combination exists, and some item has more than one fare


def test_a_valid_combination_ends_in_the_models_proposal():
    trip, recorded = proposing()
    ready = trip.present(
        [
            option("1-02a", "2-01b", label="The cheaper flights"),
            option("1-01a", "2-01a", label="The faster flights"),
        ],
        ["S2"],
    )
    assert (ready.proposal, ready.proposal_reference, ready.requirements_revision) == (
        1,
        "4SZLCW-1",
        1,
    )
    first, second = ready.itineraries
    assert (first.rank, first.label) == (1, "The cheaper flights")
    assert [first.total, second.total] == [usd("550.00"), usd("700.00")]
    assert first.broken_limits == []
    assert second.broken_limits == [
        BrokenLimit(covers=EVERYTHING, end="at_most", limit=usd(600), by=usd("100.00"))
    ]
    flights_pick, stay_pick = second.picks
    assert (flights_pick.item, flights_pick.offered) == (1, FASTER.offered)
    assert flights_pick.fare.breaks == ["a window seat", "a free exchange"]
    assert stay_pick.fare == HOTEL.fares[0]
    assert [s.label for s in ready.suggestions] == ["Items 1 and 2 a day later"]
    assert trip.status == "proposed" and trip.proposing is None
    assert trip.proposals[0].plans == [plan.request_id for plan in recorded]


def test_a_valid_combination_ends_in_codes_proposal_when_the_turn_is_unanswered():
    trip, _ = proposing()
    ready = trip.propose_unanswered()
    assert [(i.label, [p.fare.total for p in i.picks], i.total) for i in ready.itineraries] == [
        ("The cheapest", [usd(200), usd(350)], usd("550.00")),
        ("The fastest", [usd(250), usd(350)], usd("600.00")),
        ("The one of best-value fares", [usd(300), usd(400)], usd("700.00")),
    ]
    assert ready.itineraries[0].rationale == (
        "Chosen by rule as the cheapest: the parties' wishes were not weighed."
    )
    assert [i.gives_up for i in ready.itineraries] == [[], [], []]
    assert [i.broken_limits for i in ready.itineraries][2] == [
        BrokenLimit(covers=EVERYTHING, end="at_most", limit=usd(600), by=usd("100.00"))
    ]
    assert ready.suggestions == [] and trip.status == "proposed"


def test_coinciding_combinations_are_presented_once_under_every_measure():
    plans = {1: [FASTER], 2: [HOTEL, DEARER]}  # the fastest flights are the cheapest too
    trip, _ = proposing(plans=plans)
    ready = trip.propose_unanswered()
    assert [i.label for i in ready.itineraries] == [
        "The cheapest and the fastest",
        "The one of best-value fares",
    ]


# --- no combination is valid: nothing found for an item


def test_nothing_found_for_an_item_ends_in_the_models_question_with_codes_cause():
    trip, _ = proposing(plans={1: [FASTER, SLOWER], 2: []})
    asked = trip.request_clarification("Shall the dates move?", ["S1"])
    assert asked == ClarificationRequested(
        trip_id=1,
        customer_id=1,
        requirements_revision=1,
        cause="nothing found",
        items=[2],
        question="Shall the dates move?",
        suggestions=[trip.clarification.suggestions[0]],
    )
    assert asked.suggestions[0].summary == SHIFTED_EARLIER
    assert trip.status == "awaiting clarification" and trip.proposing is None


def test_nothing_found_for_an_item_ends_in_codes_question_when_the_turn_is_unanswered():
    trip, _ = proposing(plans={1: [FASTER, SLOWER], 2: []})
    asked = trip.propose_unanswered()
    assert (asked.cause, asked.items) == ("nothing found", [2])
    assert asked.question == (
        "Nothing was found for item 2: no offer on those dates. A change is suggested: "
        f"{SHIFTED_EARLIER} What would you like to change?"
    )
    assert [s.summary for s in asked.suggestions] == [SHIFTED_EARLIER]


# --- no combination is valid: the dates do not meet

LATE_HOTEL = quoted(stayed(d(11), d(14), [300]), "h3a")


def test_dates_not_meeting_end_in_the_models_question_with_codes_cause():
    trip, _ = proposing(plans={1: [FASTER, SLOWER], 2: [LATE_HOTEL]})
    asked = trip.request_clarification("Could Anna arrive a day later?")
    assert (asked.cause, asked.items, asked.suggestions) == ("dates do not meet", [1, 2], [])


def test_dates_not_meeting_end_in_codes_question_when_the_turn_is_unanswered():
    trip, _ = proposing(plans={1: [FASTER, SLOWER], 2: [LATE_HOTEL]})
    asked = trip.propose_unanswered()
    assert (asked.cause, asked.items) == ("dates do not meet", [1, 2])
    assert asked.question == (
        "No choice of dates lines up for items 1 and 2. A change is suggested: "
        f"{SHIFTED_EARLIER} What would you like to change?"
    )


def test_the_dates_name_only_each_stay_not_lining_up_with_its_flights():
    """The first stay lines up with the flights out; the second, with no arriving link,
    checks in outside its own day. Its flights home are named with it, the first stay not."""
    two_stays = trip_of(
        flights(1, [P(ANNA)], J(10), J(14)), stay(2, [P(ANNA)], 10, 12), stay(3, [P(ANNA)], 12, 14)
    )
    plans = {
        1: [FASTER, SLOWER],
        2: [quoted(stayed(d(10), d(12), [200]), "h2")],
        3: [quoted(stayed(d(13), d(14), [100]), "h3")],
    }
    trip, _ = proposing(two_stays, plans)
    asked = trip.propose_unanswered()
    assert (asked.cause, asked.items) == ("dates do not meet", [1, 3])


def test_codes_question_doubles_no_period_of_plannings_reason():
    trip, requests = opened(ROUND)
    plans = [
        trip.record_answer(answered(requests[0], FASTER, SLOWER)),
        trip.record_answer(nothing_found(requests[1], "no hotel has a room on those dates.")),
    ]
    assert trip.combine(plans, ids=ids) == []
    asked = trip.propose_unanswered()
    assert asked.question.startswith(
        "Nothing was found for item 2: no hotel has a room on those dates. A change"
    )


def test_the_dates_of_five_parties_sharing_a_stay_are_judged_within_a_second():
    """Five parties, each on flights of its own with three days either way, share a stay
    lining up with none: the items named are found within a second."""
    parties = range(1, 6)
    items = [flights(n, [P(n)], J(10, 3, 3), J(14, 3, 3)) for n in parties]
    shared = trip_of(*items, stay(6, [P(n) for n in parties], 10, 14))
    pairs = [(out, home) for out in range(7, 14) for home in range(11, 18)]
    plans = {n: [flown([d(out), d(home)], [100]) for out, home in pairs] for n in parties}
    plans[6] = [stayed(d(25), d(27), [100])]
    trip, recorded = planned(shared, plans)
    drawn = {plan.item: plan for plan in recorded}
    examined = trip._on_offer(drawn, NOW)

    def stop(*_):
        raise TimeoutError("the items were not found within a second")

    signal.signal(signal.SIGALRM, stop)
    signal.setitimer(signal.ITIMER_REAL, 1.0)
    try:
        assert trip._apart(drawn, examined) == [1, 2, 3, 4, 5, 6]
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)


# --- no combination is valid for the firm limits: the six trips of the build's tests

FIRM = {
    "a firm lowest total on one item, every fare of it below it": (
        [2],
        "the firm lowest total of item 2, 500.00 USD, at 480.00 USD",
        "The lowest total of item 2 lowered from 500.00 USD to 480.00 USD.",
    ),
    "a firm lowest total on several items, reached by no combination": (
        [2, 4],
        "the firm lowest total of the stays, 900.00 USD, at 870.00 USD",
        "The lowest total of the stays lowered from 900.00 USD to 870.00 USD.",
    ),
    "a firm highest total on one item, every fare of it above it": (
        [1],
        "the firm highest total of item 1, 150.00 USD, at 200.00 USD",
        "The highest total of item 1 raised from 150.00 USD to 200.00 USD.",
    ),
    "a firm highest total on several items, reached by no combination": (
        [2, 4],
        "the firm highest total of the stays, 500.00 USD, at 580.00 USD",
        "The highest total of the stays raised from 500.00 USD to 580.00 USD.",
    ),
    "two firm limits each passed by every combination, a trip's and its flights'": (
        [1, 2, 3, 4],
        (
            "the firm highest total of the whole trip, 1,200.00 USD, at 1,300.00 USD; the firm "
            "highest total of the flights, 650.00 USD, at 720.00 USD"
        ),
        (
            "The highest total of the whole trip raised from 1,200.00 USD to 1,300.00 USD; the "
            "highest total of the flights raised from 650.00 USD to 720.00 USD."
        ),
    ),
    "two firm limits each met by some combination and by none together": (
        [1, 2, 3, 4],
        (
            "the firm lowest total of the stays, 700.00 USD, at 690.00 USD; the firm highest total "
            "of the whole trip, 1,400.00 USD, at 1,410.00 USD"
        ),
        (
            "The lowest total of the stays lowered from 700.00 USD to 690.00 USD; the highest "
            "total of the whole trip raised from 1,400.00 USD to 1,410.00 USD."
        ),
    ),
}


@pytest.mark.parametrize("name", list(FIRM))
def test_no_combination_within_the_firm_limits_ends_in_codes_question_with_the_limits_moved(name):
    requirements, plans, _ = NO_VALID[name]
    items, passed, moved = FIRM[name]
    trip, _ = proposing(requirements, plans)
    asked = trip.propose_unanswered()
    assert (asked.cause, asked.items) == ("firm budget not met", items)
    assert asked.question == (
        f"No trip found keeps within every firm limit. The nearest passes {passed}. A change "
        f"is suggested: {moved} What would you like to change?"
    )
    (first,) = asked.suggestions
    assert first.summary == moved
    assert first == trip.clarification.suggestions[0]


@pytest.mark.parametrize("name", list(FIRM))
def test_no_combination_within_the_firm_limits_ends_in_the_models_question_with_codes_cause(name):
    requirements, plans, _ = NO_VALID[name]
    items, _, moved = FIRM[name]
    trip, _ = proposing(requirements, plans)
    asked = trip.request_clarification("Could the budget move?", ["S1"])
    assert (asked.cause, asked.items) == ("firm budget not met", items)
    assert [s.summary for s in asked.suggestions] == [moved]


def test_the_models_request_names_each_firm_limit_passed_by_what_its_budget_covers():
    name = "two firm limits each passed by every combination, a trip's and its flights'"
    requirements, plans, _ = NO_VALID[name]
    trip, _ = proposing(requirements, plans)
    said = " ".join(requests_module.propose_request(trip).split())
    assert (
        "passes the firm highest total of the whole trip, 1,200.00 USD, at 1,300.00 USD; the firm "
        "highest total of the flights, 650.00 USD, at 720.00 USD"
    ) in said
    assert not re.search(r"budget \d", said)  # a budget is named by what it covers


def test_a_firm_limit_never_reads_as_nothing_found():
    requirements, plans, _ = NO_VALID["a firm lowest total on one item, every fare of it below it"]
    trip, _ = proposing(requirements, plans)
    assert trip.proposing.cause == "firm budget not met"


# --- valid combinations, on requirements holding rejected options


def rejected_once() -> tuple[Trip, list]:
    """The cheapest combination proposed alone and rejected; the proposing turn open again."""
    trip, recorded = proposing()
    presented(trip, "1-02a", "2-01b")
    assert isinstance(trip.reject(rejected(trip, 1)), ProposalRejected)
    assert trip.combine(recorded, ids=ids) == [] and trip.proposing is not None
    return trip, recorded


def test_after_a_rejection_the_model_presents_no_rejected_option():
    trip, _ = rejected_once()
    with pytest.raises(
        Refused,
        match="^option 1: the parties rejected this, so choose another combination: too early$",
    ):
        trip.present([option("1-02a", "2-01b")])
    ready = presented(trip, "1-01b", "2-01b")
    assert ready.proposal == 2 and trip.status == "proposed"


def test_after_a_rejection_the_model_may_ask_and_code_fills_the_cause():
    trip, _ = rejected_once()
    asked = trip.request_clarification("Which flights would suit?")
    assert (asked.cause, asked.items, asked.suggestions) == ("nothing further found", [1, 2], [])


def test_after_a_rejection_code_presents_those_of_its_combinations_not_rejected():
    trip, _ = rejected_once()
    ready = trip.propose_unanswered()
    assert [i.label for i in ready.itineraries] == ["The fastest", "The one of best-value fares"]


def test_with_every_combination_of_code_rejected_code_asks_with_nothing_further_found():
    trip, recorded = proposing()
    trip.propose_unanswered()
    trip.reject(rejected(trip, 1))
    trip.combine(recorded, ids=ids)
    asked = trip.propose_unanswered()
    assert (asked.cause, asked.items, asked.suggestions) == ("nothing further found", [1, 2], [])
    assert asked.question == (
        "No other option was found for these requirements. What would you like to change?"
    )


def test_the_trips_causes_are_the_contracts_and_declared_there_alone():
    """Read from the syntax tree of the Trip's module: no `Literal` there names a cause."""
    tree = ast.parse(inspect.getsource(trip_module))
    declared = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Subscript)
        and ast.unparse(node.value) == "Literal"
        and "nothing found" in ast.literal_eval(node.slice)
    ]
    assert declared == []
    contract = ClarificationRequested.model_fields["cause"].annotation
    assert typing.get_args(trip_module.Cause) == typing.get_args(contract)


def test_code_offers_its_first_suggestion_for_every_cause_but_nothing_further_found():
    assert trip_module.FIRST_SUGGESTION_OFFERED == {
        "nothing found": True,
        "dates do not meet": True,
        "firm budget not met": True,
        "nothing further found": False,
    }


def test_a_rule_by_cause_naming_too_few_causes_or_one_unknown_is_refused():
    with pytest.raises(ValueError, match="nothing further found"):
        trip_module.by_cause(
            {"nothing found": True, "dates do not meet": True, "firm budget not met": True}
        )
    with pytest.raises(ValueError, match="a new cause"):
        trip_module.by_cause({**trip_module.FIRST_SUGGESTION_OFFERED, "a new cause": True})


def test_codes_question_for_a_cause_it_does_not_name_raises():
    trip, _ = proposing()
    with pytest.raises(ValueError, match="a new cause"):
        trip._question(trip.proposing, "a new cause", [1], [])


def test_a_rejected_combination_of_codes_four_is_not_shown():
    trip, _ = rejected_once()
    shown = trip.proposing.catalogue.computed
    assert [each.names for each in shown] == [(FASTEST,), (BEST_VALUE,)]


def test_codes_four_combinations_are_shown_priced_fewer_where_two_coincide():
    trip, _ = proposing()
    shown = trip.proposing.catalogue.computed
    assert [(each.names[-1], each.priced.total) for each in shown] == [
        (ON_DATES_ASKED, usd("550.00")),
        (FASTEST, usd("600.00")),
        (BEST_VALUE, usd("700.00")),
    ]


# --- the shortcut

ONE_EACH = {1: [SLOWER], 2: [quoted(stayed(d(10), d(14), [350]), "h1b")]}


def test_one_alternative_of_one_fare_an_item_is_proposed_at_once():
    trip, recorded = planned(ROUND, ONE_EACH)
    (ready,) = trip.combine(recorded, ids=ids)
    assert isinstance(ready, ProposalReady)
    (only,) = ready.itineraries
    assert (only.label, only.rationale) == SOLE
    assert (only.total, only.broken_limits, only.gives_up) == (usd("550.00"), [], [])
    assert trip.proposing is None and trip.status == "proposed"


def test_an_items_sole_alternative_holding_two_fares_opens_the_proposing_turn():
    trip, recorded = planned(ROUND, {1: [SLOWER], 2: [HOTEL]})
    assert trip.combine(recorded, ids=ids) == [] and trip.proposing is not None


def test_a_rejected_sole_combination_ends_in_codes_question():
    trip, recorded = planned(ROUND, ONE_EACH)
    trip.combine(recorded, ids=ids)
    trip.reject(rejected(trip, 1))
    (asked,) = trip.combine(recorded, ids=ids)
    assert isinstance(asked, ClarificationRequested)
    assert (asked.cause, asked.items, asked.suggestions) == ("nothing further found", [1, 2], [])
    assert asked.question == (
        "The one combination planned was rejected, and no other option was found for these "
        "requirements. What would you like to change?"
    )


def test_a_sole_combination_not_valid_opens_the_proposing_turn():
    trip, recorded = planned(ROUND, {1: [SLOWER], 2: [LATE_HOTEL]})
    assert trip.combine(recorded, ids=ids) == []
    assert trip.proposing.cause == "dates do not meet"


# --- what present and request_clarification refuse

# The stay has a firm highest total of 450, and a third hotel opens a day late.
FIRM_STAY = ROUND.model_copy(update={"budgets": [*ROUND.budgets, budget([2], at_most=limit(450))]})
FIRM_PLANS = {1: [FASTER, SLOWER], 2: [HOTEL, DEARER, LATE_HOTEL]}


def test_present_refuses_every_bad_option_with_its_reasons_by_the_trips_own_check():
    """No record of a turn is known to the Trip: the codes are read on the plans in force."""
    trip, recorded = proposing(FIRM_STAY, FIRM_PLANS)
    presented(trip, "1-01b", "2-01b")
    trip.reject(rejected(trip, 1, "too dear"))
    trip.combine(recorded, ids=ids)
    bad = [
        option("1-09a", "2-01b"),
        option("1-02a"),
        option("1-02a", "1-01a", "2-01b"),
        option("1-02a", "2-03a"),
        option("1-02a", "2-02a"),
        option("1-01b", "2-01b"),
    ]
    with pytest.raises(Refused) as refused:
        trip.present(bad)
    reasons = [
        "option 1: 1-09a names no fare on offer",
        "option 2: item 2 is not named: add one fare for it",
        "option 3: item 1 is named more than once: keep one fare for it",
        (
            "option 4: the dates do not line up: stay 2 checks in on 2027-03-11, the first "
            "night is 2027-03-10"
        ),
        (
            "option 5: the budget on item 2 sums to 500.00 USD, 50.00 USD above its firm "
            "highest total of 450.00 USD"
        ),
        "option 6: the parties rejected this, so choose another combination: too dear",
    ]
    assert str(refused.value) == "; ".join(reasons)
    assert trip.proposing is not None and len(trip.proposals) == 1


# --- the wishes given up by an option

# Three parties on the flights and the stay of `PLANS`; w1 is asked by two of them, w2 by one,
# and w3, judged across the trip, by one.
THREE = trip_of(
    flights(1, [P(ANNA), P(DAVID), P(BEA)], J(10), J(14)),
    stay(2, [P(ANNA), P(DAVID), P(BEA)], 10, 14),
)
THREES_WISHES = [
    ReadWish(
        wish="a garden to sit in",
        asked_by=[ANNA, DAVID],
        strength="important",
        scope="items",
        items=[
            ItemAnswer(item=1, applies=False, reason="flights"),
            ItemAnswer(item=2, applies=True, reason="the hotel"),
        ],
    ),
    ReadWish(
        wish="a nonstop journey",
        asked_by=[BEA],
        strength="must",
        scope="items",
        items=[
            ItemAnswer(item=1, applies=True, reason="the flights"),
            ItemAnswer(item=2, applies=False, reason="a hotel"),
        ],
    ),
    ReadWish(
        wish="little time on the road",
        asked_by=[BEA],
        strength="nice to have",
        scope="trip",
        items=[],
    ),
]


def proposing_for_three(wishes=THREES_WISHES) -> Trip:
    """The three parties' trip planned and combined, its proposing turn open."""
    trip, recorded = planned(THREE, PLANS, wishes)
    assert trip.combine(recorded, ids=ids) == [] and trip.proposing is not None
    return trip


def refusal(trip: Trip, *entries) -> str:
    """The refusal of a call of one option giving up the entries: nothing is proposed."""
    with pytest.raises(Refused) as refused:
        trip.present([option("1-02a", "2-01b", gives_up=entries)])
    assert trip.proposing is not None and trip.proposals == []
    return str(refused.value)


def test_a_wish_given_up_is_copied_as_the_trip_holds_it_with_the_names_of_the_parties():
    trip = proposing_for_three()
    ready = trip.present(
        [
            option("1-02a", "2-01b", gives_up=[given_up("w1", DAVID), given_up("w3", BEA)]),
            option("1-01a", "2-01a"),
        ]
    )
    first, second = ready.itineraries
    held = {wish.id: wish for wish in trip.revision.wishes}
    assert first.gives_up == [
        GivenUp(wish=held["w1"], parties=[NamedParty(party=DAVID, name="Party 2")]),
        GivenUp(wish=held["w3"], parties=[NamedParty(party=BEA, name="Party 3")]),
    ]
    assert first.gives_up[0].wish.words == "a garden to sit in"
    assert first.gives_up[0].wish.asked_by == [ANNA, DAVID]  # every party asking it, as held
    assert second.gives_up == []  # an empty list: every wish met
    assert trip.proposals[0].options == ready.itineraries


def test_a_wish_given_up_keeps_its_words_in_the_proposal_when_the_wish_is_changed_later():
    trip = proposing_for_three()
    trip.present([option("1-02a", "2-01b", gives_up=[given_up("w3", BEA)])])
    said = change_requested(trip, trip.requirements, preferences="Even less time on the road.")
    assert trip.change(said) is None
    changed = ChangedWish(
        id="w3",
        wish="as little time on the road as can be",
        asked_by=[BEA],
        strength="must",
        scope="trip",
        items=[],
    )
    trip.merge_wishes(added=[], changed=[changed], withdrawn=[])
    ((entry,),) = [o.gives_up for o in trip.proposals[0].options]
    assert (entry.wish.words, entry.wish.strength) == ("little time on the road", "nice to have")


def test_present_refuses_a_wish_given_up_for_no_party():
    assert refusal(proposing_for_three(), given_up("w1")) == (
        "option 1: the entry for 'w1' in `gives_up` names no party: name at least one of the "
        "parties asking it"
    )


@pytest.mark.parametrize("id", ["w9", "W1", " w1", "w01", "1", "a garden to sit in", ""])
def test_present_refuses_an_id_of_no_wish_in_force_naming_those_in_force(id):
    """An id is compared exactly as the request lists it."""
    assert refusal(proposing_for_three(), given_up(id, ANNA)) == (
        f"option 1: '{id}' in `gives_up` is no wish in force: the wishes in force are w1, w2 and w3"
    )


def test_present_refuses_a_wish_withdrawn_as_no_wish_in_force():
    trip = proposing_for_three()
    trip.present([option("1-02a", "2-01b", gives_up=[given_up("w2", BEA)])])
    change = change_requested(trip, trip.requirements, withdrawn=["w2", "w3"])
    assert trip.change(change) is None
    recorded = answer_with(trip, trip.request_planning(ids=ids), PLANS)
    assert trip.combine(recorded, ids=ids) == [] and trip.proposing is not None
    with pytest.raises(Refused) as refused:
        trip.present([option("1-02a", "2-01b", gives_up=[given_up("w2", BEA)])])
    assert str(refused.value) == (
        "option 1: 'w2' in `gives_up` is no wish in force: the wish in force is w1"
    )


def test_present_refuses_a_wish_given_up_where_none_is_in_force():
    assert refusal(proposing_for_three([]), given_up("w1", ANNA)) == (
        "option 1: 'w1' in `gives_up` is no wish in force: no wish is in force, so `gives_up` "
        "is empty"
    )


def test_present_refuses_a_party_not_asking_the_wish_naming_those_asking_it():
    trip = proposing_for_three()
    assert refusal(trip, given_up("w1", ANNA, BEA)) == (
        "option 1: party 3 does not ask 'w1': the parties asking it are 1 and 2"
    )
    assert refusal(trip, given_up("w2", 7)) == (
        "option 1: party 7 does not ask 'w2': the party asking it is 3"
    )


def test_present_refuses_a_wish_named_twice_in_one_option():
    trip = proposing_for_three()
    assert refusal(trip, given_up("w1", ANNA), given_up("w1", DAVID)) == (
        "option 1: 'w1' has more than one entry in `gives_up`: give it one, naming every party "
        "it is not met for"
    )
    twice = [given_up("w1", ANNA)]  # one wish, given up by two options
    ready = trip.present(
        [option("1-02a", "2-01b", gives_up=twice), option("1-01a", "2-01a", gives_up=twice)]
    )
    assert [len(each.gives_up) for each in ready.itineraries] == [1, 1]


def test_present_refuses_a_party_named_twice_in_one_entry():
    assert refusal(proposing_for_three(), given_up("w1", ANNA, DAVID, ANNA)) == (
        "option 1: the entry for 'w1' in `gives_up` names party 1 more than once: name each "
        "party once"
    )


def test_every_fault_of_one_call_is_told_together():
    """The faults of the fares and those of the wishes given up, of every option, a repeated
    option among them."""
    trip = proposing_for_three()
    with pytest.raises(Refused) as refused:
        trip.present(
            [
                option("1-09a", "2-01b", gives_up=[given_up("w8", ANNA), given_up("w2")]),
                option("1-02a", "2-01b", gives_up=[given_up("w2", ANNA, ANNA)]),
                option("1-02a", "2-01b", gives_up=[given_up("w1", BEA), given_up("w1", ANNA)]),
            ]
        )
    assert str(refused.value) == "; ".join(
        [
            "option 1: 1-09a names no fare on offer",
            "option 3 is option 2 again: present it once",
            (
                "option 1: 'w8' in `gives_up` is no wish in force: the wishes in force are w1, "
                "w2 and w3"
            ),
            (
                "option 1: the entry for 'w2' in `gives_up` names no party: name at least one of "
                "the parties asking it"
            ),
            "option 2: party 1 does not ask 'w2': the party asking it is 3",
            (
                "option 2: the entry for 'w2' in `gives_up` names party 1 more than once: name "
                "each party once"
            ),
            (
                "option 3: 'w1' has more than one entry in `gives_up`: give it one, naming every "
                "party it is not met for"
            ),
            "option 3: party 3 does not ask 'w1': the parties asking it are 1 and 2",
        ]
    )


def test_a_stored_trip_of_the_earlier_shape_a_wish_given_up_in_words_is_refused():
    """A tightening met by a fresh start: no upcast reads the words as an entry."""
    trip = proposing_for_three()
    trip.present([option("1-02a", "2-01b", gives_up=[given_up("w3", BEA)])])
    document = trip.model_dump(mode="json")
    assert eda.read_tolerantly(Trip, document).proposals == trip.proposals
    document["proposals"][0]["options"][0]["gives_up"] = ["little time on the road"]
    with pytest.raises(ValidationError, match="gives_up"):
        eda.read_tolerantly(Trip, document)


def test_no_rule_of_a_wish_given_up_is_left_to_the_tools_schema():
    """A schema's own refusal says nothing of what mends it, so the schema bounds nothing."""
    declared = GivenUpWish.model_json_schema()["properties"]
    assert declared["wish"]["type"] == "string" and declared["parties"]["type"] == "array"
    bounds = {"pattern", "minLength", "maxLength", "minItems", "maxItems", "uniqueItems", "enum"}
    assert not bounds & {*declared["wish"], *declared["parties"], *declared["parties"]["items"]}


def test_present_refuses_the_same_option_twice():
    trip, _ = proposing()
    with pytest.raises(Refused, match="^option 2 is option 1 again: present it once$"):
        trip.present([option("1-02a", "2-01b"), option("2-01b", "1-02a")])


def test_present_compares_options_by_their_fares_not_the_codes_written():
    trip, _ = proposing()
    with pytest.raises(Refused, match="^option 2 is option 1 again: present it once$"):
        trip.present([option("1-02a", "2-01b"), option("2-01b", "01-02a")])


def test_present_refuses_a_suggestions_code_absent_from_the_list():
    trip, _ = proposing()
    with pytest.raises(Refused, match="^S9 is no suggestion of the list: name only codes listed$"):
        trip.present([option("1-02a", "2-01b")], ["S1", "S9"])


def test_present_refuses_more_than_five_suggestions_and_more_than_ten_options():
    trip, _ = proposing()
    with pytest.raises(Refused, match="at most 5 suggestions are named, not 6"):
        trip.present([option("1-02a", "2-01b")], ["S1"] * 6)
    with pytest.raises(Refused, match="a proposal holds one to 10 options, not 0"):
        trip.present([])
    with pytest.raises(Refused, match="a proposal holds one to 10 options, not 11"):
        trip.present([option("1-02a", "2-01b")] * 11)


def test_a_question_names_suggestions_of_the_list_alone_and_at_most_five():
    trip, _ = proposing(plans={1: [FASTER, SLOWER], 2: []})
    with pytest.raises(Refused, match="S99 is no suggestion of the list"):
        trip.request_clarification("Shall the dates move?", ["S99"])
    with pytest.raises(Refused, match="at most 5 suggestions are named, not 6"):
        trip.request_clarification("Shall the dates move?", ["S1"] * 6)
    trip.request_clarification("Shall the dates move?", ["S1"])


def test_a_rejection_on_earlier_requirements_permits_no_question():
    """A rejection belongs to its revision: after a change, a question is refused again while a
    combination is valid."""
    trip, plans = rejected_once()
    lower = trip.requirements.model_copy(
        update={"budgets": [budget(at_most=limit(650, firm=False))]}
    )
    assert trip.change(change_requested(trip, lower)) is None
    trip.request_planning(plans, ids=ids)
    if trip.proposing is None:
        assert trip.combine(plans, ids=ids) == []
    assert trip.rejections and not trip.revision.rejected
    with pytest.raises(Refused, match="valid"):
        trip.request_clarification("Which flights would suit?")


def test_present_refuses_a_fare_whose_offer_lapsed_and_accepts_a_corrected_call(clock):
    """Lapsed at the turn's one reading of the clock, in `combine`."""
    lapsing = quoted(flown([d(10), d(14)], [200]), "f2a", valid_until=NOW + timedelta(minutes=4))
    trip, recorded = planned(ROUND, {1: [FASTER, lapsing], 2: [HOTEL, DEARER]})
    trip.replanned_for_lapse = True  # the one re-plan of this request is spent
    assert trip.combine(recorded, ids=ids) == []
    with pytest.raises(Refused, match="^option 1: 1-02a names no fare on offer$"):
        trip.present([option("1-02a", "2-01b")])
    assert presented(trip, "1-01b", "2-01b").itineraries[0].total == usd("600.00")


def lapsing_during_the_turn() -> Trip:
    """The slower flights' one fare, of the cheapest combination, valid for six minutes more:
    on offer when the turn opens."""
    slower = flown([d(10), d(14)], [200], minutes=[600, 600])
    lapsing = quoted(slower, "f2a", valid_until=NOW + timedelta(minutes=6))
    trip, _ = proposing(plans={1: [FASTER, lapsing], 2: [HOTEL, DEARER]})
    assert trip.proposing.catalogue.computed[0].priced.codes == ("1-02a", "2-01b")
    return trip


def test_a_fare_lapsing_during_the_turn_is_judged_at_the_turns_one_reading_by_present(clock):
    trip = lapsing_during_the_turn()
    clock.at = NOW + timedelta(minutes=2)  # the model's turn took two minutes: lapsed now
    assert presented(trip, "1-02a", "2-01b").itineraries[0].total == usd("550.00")


def test_a_fare_lapsing_during_the_turn_is_judged_at_the_turns_one_reading_by_the_fallback(
    clock,
):
    trip = lapsing_during_the_turn()
    clock.at = NOW + timedelta(minutes=2)
    ready = trip.propose_unanswered()
    assert isinstance(ready, ProposalReady)
    assert [i.label for i in ready.itineraries] == [
        "The cheapest",
        "The fastest",
        "The one of best-value fares",
    ]


def test_a_call_when_the_trip_waits_for_no_proposal_is_refused():
    trip, recorded = planned(ROUND, PLANS)
    with pytest.raises(
        Refused, match="^the trip is not waiting for a proposal: make no further call$"
    ):
        trip.present([option("1-02a", "2-01b")])
    trip.combine(recorded, ids=ids)
    presented(trip, "1-02a", "2-01b")
    with pytest.raises(Refused, match="^the trip is not waiting for a proposal: "):
        trip.present([option("1-01b", "2-01b")])
    with pytest.raises(Refused, match="^the trip is not waiting for a proposal: "):
        trip.request_clarification("Anything else?")
    assert len(trip.proposals) == 1 and trip.clarification is None


def test_a_question_is_refused_while_a_valid_combination_exists_and_none_was_rejected():
    trip, _ = proposing()
    with pytest.raises(Refused, match="a valid combination exists"):
        trip.request_clarification("Anything else?")
    assert trip.proposing is not None


def test_a_proposal_clears_the_open_question():
    trip, recorded = rejected_once()
    trip.request_clarification("Which flights would suit?")
    assert trip.status == "awaiting clarification"
    trip.reject(rejected(trip, 1, "still too early"))
    trip.combine(recorded, ids=ids)
    presented(trip, "1-01b", "2-01b")
    assert trip.clarification is None and trip.status == "proposed"


# --- combining


def test_combining_refuses_to_run_while_an_answer_is_awaited_or_a_scope_is_due():
    trip, _ = opened(ROUND)
    with pytest.raises(RuntimeError, match="an answer is awaited"):
        trip.combine([], ids=ids)
    texted = Trip(trip_id=2)
    texted.open(requested(ROUND, preferences="a quiet hotel"))
    with pytest.raises(RuntimeError, match="the scoping turn has not ended"):
        texted.combine([], ids=ids)


def stays_until(minutes: int, check_in: int = 10, check_out: int = 14):
    """A hotel of one fare, its offer valid until some minutes after the Trip's clock starts."""
    until = NOW + timedelta(minutes=minutes)
    return quoted(stayed(d(check_in), d(check_out), [100]), "h", valid_until=until)


def test_combining_plans_lapsed_items_again_once_then_proposes_from_the_plans_at_hand(clock):
    """Every answer returns after the others' offers lapsed."""
    two_stays = trip_of(stay(1, [P(ANNA)], 10, 14), stay(2, [P(ANNA)], 20, 22))
    trip, (first, second) = opened(two_stays)
    plans = answer_with(trip, [first], {1: [stays_until(10)]})
    clock.at = NOW + timedelta(minutes=20)  # the first answer's offer has lapsed
    plans += answer_with(trip, [second], {2: [stays_until(30, 20, 22)]})
    (again,) = trip.combine(plans, ids=ids)
    assert isinstance(again, Asked)
    assert (again.item, again.request.reason) == (1, "an offer of its plan lapsed")
    clock.at = NOW + timedelta(minutes=40)  # the second answer's offer has lapsed too
    plans += answer_with(trip, [again], {1: [stays_until(50)]})
    (ready,) = trip.combine(plans, ids=ids)
    assert isinstance(ready, ProposalReady) and trip.status == "proposed"


def test_a_fare_with_a_lapsed_offer_is_left_out_where_its_item_has_another(clock):
    lapsing = quoted(flown([d(10), d(14)], [200]), "f2a", valid_until=NOW + timedelta(minutes=4))
    trip, recorded = planned(ROUND, {1: [FASTER, lapsing], 2: [HOTEL]})
    trip.replanned_for_lapse = True  # the one re-plan of this request is spent
    assert trip.combine(recorded, ids=ids) == []
    codes = [code for shown in trip.proposing.catalogue.shown for code in shown.codes]
    assert codes == ["1-01a", "1-01b", "2-01a", "2-01b"]


def test_the_catalogue_is_cut_to_the_cap_by_equal_share():
    many = {1: [FASTER, SLOWER, SLOWER, SLOWER], 2: [HOTEL, DEARER, DEARER, DEARER]}
    trip, _ = proposing(plans=many, cap=4)
    shown = [(s.item, s.alternative) for s in trip.proposing.catalogue.shown]
    assert shown == [(1, 0), (1, 1), (2, 0), (2, 1)]


def test_present_refuses_a_fare_on_offer_but_cut_by_the_cap_as_not_shown():
    """The model is shown the fares of the catalogue alone; a code of no fare on offer keeps
    its own reason."""
    many = {1: [FASTER, SLOWER, SLOWER, SLOWER], 2: [HOTEL, DEARER, DEARER, DEARER]}
    trip, _ = proposing(plans=many, cap=4)
    with pytest.raises(Refused) as refused:
        trip.present([option("1-03a", "2-01b"), option("1-02a", "2-03a"), option("1-09a", "2-01b")])
    assert str(refused.value) == (
        "option 1: 1-03a names no fare shown; option 2: 2-03a names no fare shown; "
        "option 3: 1-09a names no fare on offer"
    )
    assert presented(trip, "1-02a", "2-01b").itineraries[0].total == usd("550.00")


def generated_turn(seed: int, cap: int) -> Trip | None:
    """A generated trip planned and combined at the cap, its proposing turn open; None where
    the Trip refuses the requirements or no turn opens."""
    requirements, plans = generated.case(seed, windows=seed % 2 == 0)
    trip = Trip(trip_id=1)
    if isinstance(trip.open(requested(requirements)), TripRequestRejected):
        return None
    recorded = answer_with(trip, trip.request_planning(ids=ids), plans)
    if trip.combine(recorded, cap=cap, ids=ids) != [] or trip.proposing is None:
        return None
    return trip


@pytest.mark.parametrize("seed", range(60))
def test_codes_own_combinations_are_always_shown_and_presented_whatever_the_cap(seed):
    """On generated trips, at caps from one alternative: every combination computed by code is
    among the fares shown, and `present` accepts it."""
    for cap in (1, 2, 5):
        trip = generated_turn(seed, cap)
        if trip is None:
            continue
        catalogue = trip.proposing.catalogue
        shown = {code for each in catalogue.shown for code in each.codes}
        for combination in catalogue.computed:
            assert set(combination.priced.codes) <= shown
            ready = generated_turn(seed, cap).present([option(*combination.priced.codes)])
            assert ready.itineraries[0].total == combination.priced.total


def test_the_generated_trips_hold_combinations_of_code_cut_by_the_cap():
    """The test above checks something: some of its trips are cut and have combinations."""
    checked = 0
    for seed in range(60):
        trip = generated_turn(seed, cap=1)
        if trip is not None:
            turn = trip.proposing
            cut = cut_words(turn.on_offer, turn.catalogue.shown)
            checked += bool(turn.catalogue.computed and cut)
    assert checked >= 20


def test_past_the_builds_limit_the_turn_is_combined_on_the_alternatives_of_the_request():
    readings = iter([0.0, 5.0])  # the first computation stops; the clock then stands at 5.0
    limits = Limits(clock=lambda: next(readings, 5.0))
    trip, _ = proposing(limits=limits)
    assert trip.proposing.answers.in_full is False
    assert trip.proposing.answers.cheapest is not None


def test_when_code_computes_no_combination_the_model_may_still_present():
    limits = Limits(partials=0)
    trip, _ = proposing(limits=limits)
    assert trip.proposing.answers is None and trip.proposing.catalogue.computed == ()
    assert presented(trip, "1-02a", "2-01b").itineraries[0].total == usd("550.00")


def test_when_code_computes_no_combination_the_model_may_ask_and_code_fills_the_cause():
    trip, _ = proposing(limits=Limits(partials=0))
    asked = trip.request_clarification("Which flights would suit?")
    assert (asked.cause, asked.items, asked.suggestions) == ("nothing further found", [1, 2], [])
    empty, _ = proposing(plans={1: [FASTER, SLOWER], 2: []}, limits=Limits(partials=0))
    asked = empty.request_clarification("Shall the dates move?")
    assert (asked.cause, asked.items) == ("nothing found", [2])


def test_past_the_builds_limit_codes_question_says_the_trip_was_too_large():
    """Computed on the alternatives of the request alone, and none of them valid."""
    readings = iter([0.0, 5.0])  # the first computation stops; the clock then stands at 5.0
    limits = Limits(clock=lambda: next(readings, 5.0))
    trip, _ = proposing(plans={1: [FASTER, SLOWER], 2: [LATE_HOTEL]}, limits=limits)
    assert trip.proposing.answers.in_full is False
    asked = trip.propose_unanswered()
    assert (asked.cause, asked.items) == ("dates do not meet", [1, 2])
    assert asked.question == (
        "The trip was too large to examine in full, so only part of it was. No choice of dates "
        f"lines up for items 1 and 2. A change is suggested: {SHIFTED_EARLIER} What would you "
        "like to change?"
    )


def test_when_code_computes_no_combination_and_the_turn_is_unanswered_code_asks():
    trip, _ = proposing(limits=Limits(partials=0))
    asked = trip.propose_unanswered()
    assert (asked.cause, asked.items, asked.suggestions) == ("nothing further found", [1, 2], [])
    assert asked.question == (
        "The trip was too large to examine in full, so only part of it was. No option was "
        "found among the alternatives examined. What would you like to change?"
    )


def test_the_trip_stored_holds_no_proposing_turn():
    trip, _ = proposing()
    loaded = eda.read_tolerantly(Trip, trip.model_dump())
    assert loaded.proposing is None
    with pytest.raises(Refused, match="not waiting for a proposal"):
        loaded.present([option("1-02a", "2-01b")])


def test_proposed_at_is_read_through_the_clock(clock):
    trip, _ = proposing()
    clock.at = NOW + timedelta(hours=1)
    presented(trip, "1-02a", "2-01b")
    assert trip.proposals[0].proposed_at == NOW + timedelta(hours=1)


def test_a_proposals_number_is_its_position_and_its_reference_is_computed():
    trip, recorded = proposing()
    presented(trip, "1-02a", "2-01b")
    trip.reject(rejected(trip, 1))
    trip.combine(recorded, ids=ids)
    ready = presented(trip, "1-01b", "2-01b")
    assert (ready.proposal, ready.proposal_reference) == (2, "4SZLCW-2")
    stored = trip.model_dump()["proposals"][1]
    assert set(stored) == {
        "requirements_revision",
        "proposed_at",
        "plans",
        "options",
        "codes",
        "suggestions",
    }
    assert stored["codes"] == [["1-01b", "2-01b"]]


def test_rejections_hold_each_reason_once_with_its_time():
    trip, _ = proposing()
    trip.propose_unanswered()  # three options, rejected together with one reason
    trip.reject(rejected(trip, 1, "too early"))
    assert trip.rejections == [(STATED, "too early")]
    assert len(trip.revision.rejected) == 3
