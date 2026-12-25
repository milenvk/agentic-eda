"""Walk 6 of design 07: a trip that does not fit, its clock never moved.

Anna and David fly from New York to Barcelona and share a stay. Anna wants a hotel on the beach
and David one in the Gothic Quarter, and no hotel is both, so the first proposal gives a wish up
in each option. Anna then makes the budget firm below every combination: nothing is planned
again, and the proposing turn asks, with the suggestion moving the limit to the nearest
combination's sum; she takes it. Her lasting "no" to the flights is sent as new words, merged
into the list, and plans the flights alone again. She chooses an option and confirms it; then
she adds a day trip to Madrid, which reopens the trip: the merge turn says of each wish on items
whether it applies to the day trip, and a proposal of the whole trip is approved again. A second
test takes the plain rejection in place of the lasting "no".

The firm limit taken with the suggestion is the sum of two items, and every combination of three
passes it, so Anna's message adding the day trip also raises the budget, as a liking, with a
margin (`walks.Walk6.RAISED`).

The flights are planned last on the first proposal: their translation is held while the test
reads the stay's plan and writes the proposing answer from it, a hotel on the beach first, then
one in the Gothic Quarter. The later answers name the nearest combination, as code states it in
the request asking the parties, and the day trip's first fare. On a real model, these answers
and the checks resting on them are passed over (`scripted_only`).
"""

import re
from dataclasses import dataclass
from decimal import Decimal

import pytest
from conftest import ANNA_ID
from chat import Chat
from records import Exchange, events, exchange, lanes, of_trip, told, trip_read, trip_row, waited
from walks import ANNA, DAVID, Walk6, beach, budget, fares, gothic_quarter, replaced

from gate_support import days
from gate_support.scripted import (
    also,
    asking,
    booking_turns,
    changed,
    flights_later,
    flights_translated,
    giving_up,
    merging,
    on_message,
    option,
    planner,
    presenting,
    proposing_requests,
    read_then_change,
    replies,
    script,
    scoping,
    scripted_only,
    unanswered,
    wish,
)
from travel_agency import event_types as types

pytestmark = pytest.mark.walks

ON_THE_BEACH = "A hotel on the beach"
IN_THE_GOTHIC_QUARTER = "A hotel in the Gothic Quarter"
NOT_TOO_EARLY = "Flights that do not depart too early"
HELD = 15  # seconds the flights wait for their translation, while the test reads the stay's plan
TAKEN = "We will take your first suggestion."
CAUSE = "keeps within every firm limit"  # in the request asking the parties, as code states it


def plans(trip_id: int, item: int) -> list[dict]:
    """The plans of an item: those in the lane of the trip and the item, compared whole."""
    (lane,) = lanes(trip_id, item)
    return [e["data"] for e in of_trip(trip_id, types.PLAN_PROPOSED) if e["partitionkey"] == lane]


def given_up(area: str) -> list[dict]:
    """The wishes given up by a hotel of this area, as `present` names them: w1, Anna's, for a
    hotel on the beach, and w2, David's, for one in the Gothic Quarter."""
    return [
        *([] if beach(area) else [giving_up("w1", ANNA)]),
        *([] if gothic_quarter(area) else [giving_up("w2", DAVID)]),
    ]


@dataclass
class Nearest:
    """The nearest combination, as code names it in the request asking the parties."""

    codes: list[str]
    total: Decimal
    given_up: list[dict]  # the wishes given up by its hotel


@dataclass
class Trip:
    """The walk's trip up to the second proposal, within the moved limit."""

    walk: Walk6
    trip_id: int
    ref: str
    opened: Exchange
    lowered: Exchange
    taken: Exchange
    nearest: Nearest | None  # read from the scripted model's record; None on a real model


def to_the_moved_limit(anna) -> Trip:
    """Steps 1 to 6: the trip opened and proposed with a wish given up in each option, the firm
    budget below every combination and the question, and the suggestion taken."""
    walk = Walk6(days.first_day())
    script(
        replies()
        + [on_message(walk.request, "request_trip", **walk.request_trip)]
        + [{**flights_later(HELD)[0], "times": 1}]
        + planner()
        + [
            scoping(
                wish(ON_THE_BEACH, 2, by=[ANNA], items=2),
                wish(IN_THE_GOTHIC_QUARTER, 2, by=[DAVID], items=2),
            )
        ]
    )
    opened = exchange(anna, walk.request, types.TRIP_CREATED)
    created = opened.fact(types.TRIP_CREATED)
    trip_id, ref = created["data"]["trip_id"], created["data"]["trip_reference"]
    answer_with_a_wish_given_up(trip_id)
    opened.then(types.PROPOSAL_READY)

    # The firm budget below every combination: nothing planned, and a question with suggestions.
    also(
        [
            asking(
                "No option stays within the firm limit. Would a higher one do?", ["S1"], [CAUSE]
            ),
        ],
        ahead=read_then_change(
            walk.LOWERED,
            ref,
            reason=f"Anna lowers the budget to {walk.FIRM} USD, a firm limit",
            operations=[replaced(budget(walk.FIRM, firm=True))],
            written_by="Anna",
        ),
    )
    lowered = exchange(anna, walk.LOWERED, types.CLARIFICATION_REQUESTED)

    # The suggestion taken: the limit moved, nothing planned, and a proposal within the limit.
    nearest = answer_with_the_nearest(walk, trip_id, ref)
    taken = exchange(anna, TAKEN, types.PROPOSAL_READY)
    return Trip(walk, trip_id, ref, opened, lowered, taken, nearest)


@scripted_only
def answer_with_a_wish_given_up(trip_id: int) -> None:
    """The flights are held; the stay's plan is read, and the proposal written from it: a hotel
    on the beach first, then one in the Gothic Quarter, each giving a wish up."""
    waited(lambda: flights_translated() or None, "the flights held")
    (stay,) = waited(lambda: plans(trip_id, 2) or None, "the stay's plan")
    hotels = fares(2, stay)
    # The premise on the plans of this run: no hotel meets both wishes.
    areas = {code: alternative["offered"]["area"] for code, _, alternative in hotels}
    assert not any(beach(area) and gothic_quarter(area) for area in areas.values())
    first = [h for h in hotels if beach(areas[h[0]])] or hotels
    second = [h for h in hotels if gothic_quarter(areas[h[0]])] or hotels
    options = []
    for found, label in ((first, "On the beach"), (second, "In the Gothic Quarter")):
        code, _, _ = min(found, key=lambda h: h[1])
        if code not in [o["fares"][1] for o in options]:
            options.append(option(["1-01a", code], label, given_up(areas[code])))
    assert proposing_requests() == [], "the proposing turn asked before its rule was loaded"
    also([presenting(*options)])


@scripted_only
def answer_with_the_nearest(walk: Walk6, trip_id: int, ref: str) -> Nearest:
    """The nearest combination read from the request asking the parties, and the answers taking
    the suggestion and proposing that combination."""
    (request,) = proposing_requests(CAUSE)
    sent = "\n".join(str(m.get("content")) for m in request["messages"])
    (codes,) = re.findall(r"the nearest, ((?:\d+-\d{2}[a-z] ?)+), passes", sent)
    nearest = codes.split()
    (stay,) = plans(trip_id, 2)
    areas = {code: alternative["offered"]["area"] for code, _, alternative in fares(2, stay)}
    found = [(2, stay), *((1, p) for p in plans(trip_id, 1))]
    totals = {code: total for item, p in found for code, total, _ in fares(item, p)}
    nearest_sum = sum(totals[code] for code in nearest)
    # The premise on the plans of this run: the nearest combination passes the firm budget.
    assert nearest_sum > walk.FIRM, nearest_sum
    (area,) = [areas[code] for code in nearest if code in areas]
    also(
        [
            on_message(TAKEN, "take_suggestion", trip_reference=ref, suggestion=1),
            presenting(
                option(nearest, "The nearest", given_up(area)),
                contains=[f"{nearest_sum:,.2f} USD"],
            ),
        ]
    )
    return Nearest(nearest, nearest_sum, given_up(area))


def check_the_moved_limit(trip: Trip, chat: Chat) -> None:
    """What a test checks up to the second proposal."""
    trip_id, ref = trip.trip_id, trip.ref
    created = trip.opened.fact(types.TRIP_CREATED)
    (requested,) = events(types.TRIP_REQUESTED, correlationid=trip.opened.posted)
    # Two plan requests with the trip, the stay's holding both wishes and the flights' neither.
    first_round = of_trip(trip_id, types.PLAN_REQUESTED, caused_by=requested)
    # The wishes of each request under its key, read under the keys rendered for the items.
    flights, stays = lanes(trip_id, 1, 2)
    assert sorted(e["partitionkey"] for e in first_round) == [flights, stays]  # each key once
    assert created["causationid"] == requested["id"]
    # The selection below reads the trip's planning: the requests of its first round are in it,
    # so an empty selection after a change is shown to be one.
    assert first_round and {e["id"] for e in first_round} <= {e["id"] for e in of_trip(trip_id, types.PLAN_REQUESTED)}  # fmt: skip
    first = trip.opened.fact(types.PROPOSAL_READY)["data"]
    assert first["proposal_reference"] == f"{ref}-1"
    # After the lowered firm budget: no plan request, and one question naming the cause, its
    # first suggestion's highest total the nearest combination's sum.
    (lowering,) = events(types.TRIP_CHANGE_REQUESTED, correlationid=trip.lowered.posted)
    assert of_trip(trip_id, types.PLAN_REQUESTED, caused_by=lowering) == []
    (question,) = events(types.CLARIFICATION_REQUESTED, correlationid=trip.lowered.posted)
    assert question["data"]["cause"] == "firm budget not met"
    (moved,) = question["data"]["suggestions"][0]["requirements"]["budgets"]
    limit = Decimal(moved["at_most"]["amount"]["amount"])
    assert moved["at_most"]["firm"]
    # No plan request between the suggestion's change and the second proposal, an option of
    # which is within the moved limit.
    (taking,) = events(types.TRIP_CHANGE_REQUESTED, correlationid=trip.taken.posted)
    assert of_trip(trip_id, types.PLAN_REQUESTED, caused_by=taking) == []
    second = trip.taken.fact(types.PROPOSAL_READY)["data"]
    assert second["proposal_reference"] == f"{ref}-2"
    assert any(Decimal(o["total"]["amount"]) <= limit for o in second["itineraries"])
    revisions = [e["data"]["requirements_revision"] for e in of_trip(trip_id, types.TRIP_CHANGED)]
    assert revisions[:2] == [2, 3]
    # The question with its suggestion, and the second proposal, told on chat and read through
    # the chat channel.
    stored = {m["seq"]: m["text"] for m in chat.messages(last=200) if m["kind"] == "record"}
    label = question["data"]["suggestions"][0]["label"]
    assert label in stored[told(question)["data"]["seq"]]
    assert f"{ref}-2" in stored[told(trip.taken.fact(types.PROPOSAL_READY))["data"]["seq"]]
    check_the_moved_limit_as_scripted(trip, first_round, question, (lowering, taking))


@scripted_only
def check_the_moved_limit_as_scripted(
    trip: Trip, first_round: list[dict], question: dict, changes: tuple[dict, dict]
) -> None:
    """Up to the second proposal, as the scripted answers make it: the stay's plan request holding
    both wishes and the flights' neither, a wish given up in the first proposal's first option,
    in its own words and for the party asking it, the limit moved to the nearest combination's
    sum, and the two changes sent with no words and no wish withdrawn."""
    flights, stays = lanes(trip.trip_id, 1, 2)
    briefs = {e["partitionkey"]: [w["words"] for w in e["data"]["wishes"]] for e in first_round}
    assert ON_THE_BEACH in briefs[stays] and IN_THE_GOTHIC_QUARTER in briefs[stays]
    assert ON_THE_BEACH not in briefs[flights] and IN_THE_GOTHIC_QUARTER not in briefs[flights]
    first = trip.opened.fact(types.PROPOSAL_READY)["data"]
    named = {
        entry["wish"]["words"]: [party["name"] for party in entry["parties"]]
        for entry in first["itineraries"][0]["gives_up"]
    }
    asking = {ON_THE_BEACH: ["Anna"], IN_THE_GOTHIC_QUARTER: ["David"]}
    assert named and named.items() <= asking.items()
    (moved,) = question["data"]["suggestions"][0]["requirements"]["budgets"]
    assert Decimal(moved["at_most"]["amount"]["amount"]) == trip.nearest.total
    for change in changes:
        assert (change["data"]["preferences"], change["data"]["withdrawn_wishes"]) == ("", [])


def test_a_trip_that_does_not_fit_from_the_wishes_to_the_day_trip_approved(anna):
    trip = to_the_moved_limit(anna)
    walk, trip_id, ref = trip.walk, trip.trip_id, trip.ref

    # The lasting "no": new words, merged into the list and applied to the flights alone.
    no = f"No, the flights of {ref}-2 depart too early."
    answer_the_lasting_no(trip, no)
    lasting = exchange(anna, no, types.PROPOSAL_READY)
    check_the_flights_planned_again_as_scripted(trip_id)

    # The choice of an option of the third proposal, restated, then confirmed.
    chosen, yes = f"{ref}-3, option 1, please.", "Yes, please go ahead with that option."
    also(
        [
            on_message(chosen, "propose_selection", proposal_reference=f"{ref}-3", rank=1),
            on_message(yes, "confirm_selection"),
        ]
    )
    exchange(anna, chosen)
    first_approval = exchange(anna, yes, types.ITINERARY_APPROVED)

    # The day trip added: the merge says of each wish on items whether it applies to it, and the
    # trip is planned again for it alone, then proposed whole.
    answer_the_day_trip(trip)
    added = exchange(anna, walk.added)
    planning = the_status_while_the_day_trip_is_held(trip_id)
    added.then(types.PROPOSAL_READY)
    proposed = trip_read(ANNA_ID, trip_id)["status"]

    chosen, yes = f"{ref}-4, option 1, please.", "Yes, that one, thank you."
    also(
        [
            on_message(chosen, "propose_selection", proposal_reference=f"{ref}-4", rank=1),
            on_message(yes, "confirm_selection"),
        ]
    )
    exchange(anna, chosen)
    second_approval = exchange(anna, yes, types.ITINERARY_APPROVED)

    # What a test checks.
    check_the_moved_limit(trip, anna)
    (saying,) = events(types.TRIP_CHANGE_REQUESTED, correlationid=lasting.posted)
    assert of_trip(trip_id, types.PROPOSAL_REJECTED) == []
    assert lasting.fact(types.PROPOSAL_READY)["data"]["proposal_reference"] == f"{ref}-3"
    approved = first_approval.fact(types.ITINERARY_APPROVED)["data"]
    assert (approved["proposal"], approved["requirements_revision"]) == (3, 4)
    (adding,) = events(types.TRIP_CHANGE_REQUESTED, correlationid=added.posted)
    assert adding["data"]["requirements_revision"] == 4
    assert proposed == "proposed"
    assert added.fact(types.PROPOSAL_READY)["data"]["proposal_reference"] == f"{ref}-4"
    approved = second_approval.fact(types.ITINERARY_APPROVED)["data"]
    assert (approved["proposal"], approved["requirements_revision"]) == (4, 5)
    assert len(of_trip(trip_id, types.ITINERARY_APPROVED)) == 2
    lists = {
        e["data"]["requirements_revision"]: e["data"]["wishes"]
        for e in of_trip(trip_id, types.TRIP_CHANGED)
    }
    assert sorted(lists) == [2, 3, 4, 5]
    check_the_day_trip_as_scripted(trip, no, saying, adding, added, planning, lists)


@scripted_only
def answer_the_lasting_no(trip: Trip, no: str) -> None:
    """The lasting "no" sent as new words, merged into the list as a wish on the flights alone,
    and the nearest combination proposed again."""
    also(
        [
            on_message(
                no,
                "change_trip",
                trip_reference=trip.ref,
                reason="Anna finds the flights depart too early",
                operations=[{"add": {"wish": no}}],
                written_by="Anna",
            ),
            merging(no, added=[wish(NOT_TOO_EARLY, 1, by=[ANNA, DAVID], items=2)]),
            presenting(
                option(trip.nearest.codes, "The nearest", trip.nearest.given_up),
                contains=[NOT_TOO_EARLY],
            ),
        ]
    )


@scripted_only
def check_the_flights_planned_again_as_scripted(trip_id: int) -> None:
    """The premise on the plans of this run: the flights planned again hold the same fares under
    the same codes, so the nearest combination stays within the firm limit."""
    (flights_before, flights_after) = plans(trip_id, 1)
    before, after = (
        [(code, total) for code, total, _ in fares(1, p)] for p in (flights_before, flights_after)
    )
    assert after == before


@scripted_only
def answer_the_day_trip(trip: Trip) -> None:
    """The day trip added in a change read from the trip, the merge restating each wish on
    items, the day trip's flights held, and the trip as approved proposed with the day trip."""
    walk = trip.walk
    restated = [
        changed("w1", 2, by=[ANNA], items=3),
        changed("w2", 2, by=[DAVID], items=3),
        changed("w3", 1, 3, by=[ANNA, DAVID], items=3),
    ]
    approved_again = option(
        [*trip.nearest.codes, "3-01a"], "As approved, with the day trip", trip.nearest.given_up
    )
    also(
        [
            merging("BCN to MAD", restated=restated),
            {**flights_later(5, NOT_TOO_EARLY)[0], "times": 1},
            presenting(approved_again, contains=["BCN to MAD"]),
        ],
        ahead=read_then_change(
            walk.added,
            trip.ref,
            reason="Anna adds a day trip to Madrid for both, and raises the budget",
            operations=[{"add": {"flights": walk.day_trip_flights}}, replaced(budget(walk.RAISED))],
            written_by="Anna",
        ),
    )


@scripted_only
def the_status_while_the_day_trip_is_held(trip_id: int) -> str:
    """The trip's status read from TripsView while the day trip's flights are held."""
    waited(
        lambda: flights_translated(NOT_TOO_EARLY, "MAD") or None,
        "the day trip's flights held",
    )
    return trip_read(ANNA_ID, trip_id)["status"]


@scripted_only
def check_the_day_trip_as_scripted(
    trip: Trip,
    no: str,
    saying: dict,
    adding: dict,
    added: Exchange,
    planning: str,
    lists: dict[int, list[dict]],
) -> None:
    """From the lasting "no" to the day trip, as the scripted answers make it: the changes as
    sent, the flights alone planned again for the "no" and the day trip alone for its change, the
    trip planning while the day trip's flights are held, the proposal with the day trip within
    the raised budget, the lists of wishes as read, and Booking's model turns, one request a turn:
    no turn for the budgets, nor the selections."""
    trip_id = trip.trip_id
    said = saying["data"]
    assert (said["preferences"], said["withdrawn_wishes"], said["written_by"]) == (no, [], ANNA)
    (replanned,) = of_trip(trip_id, types.PLAN_REQUESTED, caused_by=saying)
    assert [replanned["partitionkey"]] == lanes(trip_id, 1)
    assert NOT_TOO_EARLY in [w["words"] for w in replanned["data"]["wishes"]]
    assert (adding["data"]["preferences"], adding["data"]["withdrawn_wishes"]) == ("", [])
    after = of_trip(trip_id, types.PLAN_REQUESTED, caused_by=adding)
    assert [e["partitionkey"] for e in after] == lanes(trip_id, 3)
    assert planning == "planning"
    # The premise on the plans of this run: the proposal with the day trip within the raised
    # budget.
    (whole,) = added.fact(types.PROPOSAL_READY)["data"]["itineraries"]
    assert Decimal(whole["total"]["amount"]) <= trip.walk.RAISED, whole["total"]
    created = trip.opened.fact(types.TRIP_CREATED)["data"]
    assert [(w["id"], w["words"], w["asked_by"]) for w in created["wishes"]] == [
        ("w1", ON_THE_BEACH, [ANNA]),
        ("w2", IN_THE_GOTHIC_QUARTER, [DAVID]),
    ]
    assert [w["id"] for w in lists[3]] == ["w1", "w2"]
    assert [(w["id"], w["words"]) for w in lists[4]][-1] == ("w3", NOT_TOO_EARLY)
    on_items = {w["id"]: w["applies_to"]["items"] for w in lists[5]}
    assert on_items == {"w1": [2], "w2": [2], "w3": [1, 3]}
    assert booking_turns() == [
        "scope",
        "propose",
        "propose",
        "propose",
        "merge",
        "propose",
        "merge",
        "propose",
    ]
    assert unanswered() == []


def test_a_plain_rejection_in_place_of_the_lasting_no(anna):
    trip = to_the_moved_limit(anna)
    trip_id, ref = trip.trip_id, trip.ref
    reason = "we do not like these options"
    rejecting = f"No, we do not like the options of {ref}-2."
    also(
        [
            on_message(rejecting, "reject_proposal", proposal_reference=f"{ref}-2", reason=reason),
            asking("Nothing else stays within the limit. Would a higher one do?", [], [reason]),
        ]
    )
    rejected = exchange(anna, rejecting, types.CLARIFICATION_REQUESTED)

    check_the_moved_limit(trip, anna)
    (rejection,) = of_trip(trip_id, types.PROPOSAL_REJECTED)
    assert rejection["correlationid"] == rejected.posted
    # Nothing planned again since the trip opened: a plan request of the rejection would be
    # answered before the proposing turn asks, so none can still be in flight once it is told.
    planned = [e["partitionkey"] for e in of_trip(trip_id, types.PLAN_REQUESTED)]
    assert sorted(planned) == lanes(trip_id, 1, 2)  # two items' requests, in any order of arrival
    check_the_rejection_as_scripted(trip, reason)


@scripted_only
def check_the_rejection_as_scripted(trip: Trip, reason: str) -> None:
    """The reason stored with the second proposal's options, among the rejected options of
    revision 3, and Booking's model turns, one request a turn."""
    _, _, state = trip_row(trip.trip_id)
    third = state["revisions"][2]  # the revisions in order, from revision 1
    assert [(r["codes"], r["reason"]) for r in third["rejected"]] == [(trip.nearest.codes, reason)]
    assert booking_turns() == ["scope", "propose", "propose", "propose", "propose"]
    assert unanswered() == []
