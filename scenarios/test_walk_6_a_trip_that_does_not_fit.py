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
the request asking the parties, and the day trip's first fare.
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
    BOOKING,
    PLANNER,
    PROPOSING,
    TRANSLATE_FLIGHTS,
    also,
    asking,
    booking_turns,
    changed,
    flights_later,
    holding,
    merging,
    on_message,
    option,
    planner,
    presenting,
    read_then_change,
    replies,
    script,
    scoping,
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


def given_up(area: str) -> list[str]:
    """The wishes given up by a hotel of this area."""
    return [
        *([] if beach(area) else ["Anna's wish for a hotel on the beach"]),
        *([] if gothic_quarter(area) else ["David's wish for a hotel in the Gothic Quarter"]),
    ]


@dataclass
class Trip:
    """The walk's trip up to the second proposal, within the moved limit."""

    walk: Walk6
    trip_id: int
    ref: str
    opened: Exchange
    lowered: Exchange
    taken: Exchange
    nearest: list[str]  # the nearest combination's codes, as code names them
    nearest_sum: Decimal
    given_up: list[str]  # the wishes given up by the nearest combination's hotel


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

    # The flights are held; the stay's plan is read, and the proposal written from it: a hotel
    # on the beach first, then one in the Gothic Quarter, each giving a wish up.
    waited(lambda: holding(PLANNER, TRANSLATE_FLIGHTS) or None, "the flights held")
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
    assert holding(BOOKING, PROPOSING) == [], "the proposing turn asked before its rule was loaded"
    also([presenting(*options)])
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
    (request,) = holding(BOOKING, PROPOSING, CAUSE)
    sent = "\n".join(str(m.get("content")) for m in request["messages"])
    (codes,) = re.findall(r"the nearest, ((?:\d+-\d{2}[a-z] ?)+), passes", sent)
    nearest = codes.split()
    found = [(2, stay), *((1, p) for p in plans(trip_id, 1))]
    totals = {code: total for item, p in found for code, total, _ in fares(item, p)}
    nearest_sum = sum(totals[code] for code in nearest)
    # The premise on the plans of this run: the nearest combination passes the firm budget.
    assert nearest_sum > walk.FIRM, nearest_sum
    (area,) = [areas[code] for code in nearest if code in areas]

    # The suggestion taken: the limit moved, nothing planned, and a proposal within the limit.
    also(
        [
            on_message(TAKEN, "take_suggestion", trip_reference=ref, suggestion=1),
            presenting(
                option(nearest, "The nearest", given_up(area)),
                contains=[f"{nearest_sum:,.2f} USD"],
            ),
        ]
    )
    taken = exchange(anna, TAKEN, types.PROPOSAL_READY)
    return Trip(walk, trip_id, ref, opened, lowered, taken, nearest, nearest_sum, given_up(area))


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
    briefs = {e["partitionkey"]: [w["words"] for w in e["data"]["wishes"]] for e in first_round}
    assert created["causationid"] == requested["id"]
    assert ON_THE_BEACH in briefs[stays] and IN_THE_GOTHIC_QUARTER in briefs[stays]
    assert ON_THE_BEACH not in briefs[flights] and IN_THE_GOTHIC_QUARTER not in briefs[flights]
    # The selection below reads the trip's planning: the requests of its first round are in it,
    # so an empty selection after a change is shown to be one.
    assert first_round and {e["id"] for e in first_round} <= {e["id"] for e in of_trip(trip_id, types.PLAN_REQUESTED)}  # fmt: skip
    # A wish in the `gives_up` of the first proposal's first option.
    first = trip.opened.fact(types.PROPOSAL_READY)["data"]
    assert first["proposal_reference"] == f"{ref}-1"
    assert first["itineraries"][0]["gives_up"]
    # After the lowered firm budget: no plan request, and one question naming the cause, its
    # first suggestion's highest total the nearest combination's sum.
    (lowering,) = events(types.TRIP_CHANGE_REQUESTED, correlationid=trip.lowered.posted)
    assert of_trip(trip_id, types.PLAN_REQUESTED, caused_by=lowering) == []
    (question,) = events(types.CLARIFICATION_REQUESTED, correlationid=trip.lowered.posted)
    assert question["data"]["cause"] == "firm budget not met"
    (moved,) = question["data"]["suggestions"][0]["requirements"]["budgets"]
    assert Decimal(moved["at_most"]["amount"]["amount"]) == trip.nearest_sum
    assert moved["at_most"]["firm"]
    # No plan request between the suggestion's change and the second proposal, an option of
    # which is within the moved limit.
    (taking,) = events(types.TRIP_CHANGE_REQUESTED, correlationid=trip.taken.posted)
    assert of_trip(trip_id, types.PLAN_REQUESTED, caused_by=taking) == []
    second = trip.taken.fact(types.PROPOSAL_READY)["data"]
    assert second["proposal_reference"] == f"{ref}-2"
    assert any(Decimal(o["total"]["amount"]) <= trip.nearest_sum for o in second["itineraries"])
    revisions = [e["data"]["requirements_revision"] for e in of_trip(trip_id, types.TRIP_CHANGED)]
    assert revisions[:2] == [2, 3]
    # The two changes as sent: no words and no wish withdrawn, the limit moved by the suggestion.
    for change in (lowering, taking):
        assert (change["data"]["preferences"], change["data"]["withdrawn_wishes"]) == ("", [])
    # The question with its suggestion, and the second proposal, told on chat and read through
    # the chat channel.
    stored = {m["seq"]: m["text"] for m in chat.messages(last=200) if m["kind"] == "record"}
    label = question["data"]["suggestions"][0]["label"]
    assert label in stored[told(question)["data"]["seq"]]
    assert f"{ref}-2" in stored[told(trip.taken.fact(types.PROPOSAL_READY))["data"]["seq"]]


def test_a_trip_that_does_not_fit_from_the_wishes_to_the_day_trip_approved(anna):
    trip = to_the_moved_limit(anna)
    walk, trip_id, ref = trip.walk, trip.trip_id, trip.ref

    # The lasting "no": new words, merged into the list and applied to the flights alone.
    no = f"No, the flights of {ref}-2 depart too early."
    also(
        [
            on_message(
                no,
                "change_trip",
                trip_reference=ref,
                reason="Anna finds the flights depart too early",
                operations=[{"add": {"wish": no}}],
                written_by="Anna",
            ),
            merging(no, added=[wish(NOT_TOO_EARLY, 1, by=[ANNA, DAVID], items=2)]),
            presenting(
                option(trip.nearest, "The nearest", trip.given_up),
                contains=[NOT_TOO_EARLY],
            ),
        ]
    )
    lasting = exchange(anna, no, types.PROPOSAL_READY)
    (flights_before, flights_after) = plans(trip_id, 1)
    # The premise on the plans of this run: the flights planned again hold the same fares under
    # the same codes, so the nearest combination stays within the firm limit.
    before, after = (
        [(code, total) for code, total, _ in fares(1, p)] for p in (flights_before, flights_after)
    )
    assert after == before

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
    restated = [
        changed("w1", 2, by=[ANNA], items=3),
        changed("w2", 2, by=[DAVID], items=3),
        changed("w3", 1, 3, by=[ANNA, DAVID], items=3),
    ]
    also(
        [
            merging("BCN to MAD", restated=restated),
            {**flights_later(5, NOT_TOO_EARLY)[0], "times": 1},
            presenting(
                option([*trip.nearest, "3-01a"], "As approved, with the day trip", trip.given_up),
                contains=["BCN to MAD"],
            ),
        ],
        ahead=read_then_change(
            walk.added,
            ref,
            reason="Anna adds a day trip to Madrid for both, and raises the budget",
            operations=[{"add": {"flights": walk.day_trip_flights}}, replaced(budget(walk.RAISED))],
            written_by="Anna",
        ),
    )
    added = exchange(anna, walk.added)
    day_trip = (TRANSLATE_FLIGHTS, NOT_TOO_EARLY, "MAD")
    waited(lambda: holding(PLANNER, *day_trip) or None, "the day trip's flights held")
    planning = trip_read(ANNA_ID, trip_id)["status"]
    added.then(types.PROPOSAL_READY)
    proposed = trip_read(ANNA_ID, trip_id)["status"]
    # The premise on the plans of this run: the proposal with the day trip within the raised
    # budget.
    (whole,) = added.fact(types.PROPOSAL_READY)["data"]["itineraries"]
    assert Decimal(whole["total"]["amount"]) <= walk.RAISED, whole["total"]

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
    said = saying["data"]
    assert (said["preferences"], said["withdrawn_wishes"], said["written_by"]) == (no, [], ANNA)
    assert of_trip(trip_id, types.PROPOSAL_REJECTED) == []
    (replanned,) = of_trip(trip_id, types.PLAN_REQUESTED, caused_by=saying)
    assert [replanned["partitionkey"]] == lanes(trip_id, 1)
    assert NOT_TOO_EARLY in [w["words"] for w in replanned["data"]["wishes"]]
    assert lasting.fact(types.PROPOSAL_READY)["data"]["proposal_reference"] == f"{ref}-3"
    approved = first_approval.fact(types.ITINERARY_APPROVED)["data"]
    assert (approved["proposal"], approved["requirements_revision"]) == (3, 4)
    (adding,) = events(types.TRIP_CHANGE_REQUESTED, correlationid=added.posted)
    assert adding["data"]["requirements_revision"] == 4
    assert (adding["data"]["preferences"], adding["data"]["withdrawn_wishes"]) == ("", [])
    after = of_trip(trip_id, types.PLAN_REQUESTED, caused_by=adding)
    assert [e["partitionkey"] for e in after] == lanes(trip_id, 3)
    assert (planning, proposed) == ("planning", "proposed")
    assert added.fact(types.PROPOSAL_READY)["data"]["proposal_reference"] == f"{ref}-4"
    approved = second_approval.fact(types.ITINERARY_APPROVED)["data"]
    assert (approved["proposal"], approved["requirements_revision"]) == (4, 5)
    assert len(of_trip(trip_id, types.ITINERARY_APPROVED)) == 2
    # The lists of wishes as read, from the audit record.
    created = trip.opened.fact(types.TRIP_CREATED)["data"]
    assert [(w["id"], w["words"], w["asked_by"]) for w in created["wishes"]] == [
        ("w1", ON_THE_BEACH, [ANNA]),
        ("w2", IN_THE_GOTHIC_QUARTER, [DAVID]),
    ]
    lists = {
        e["data"]["requirements_revision"]: e["data"]["wishes"]
        for e in of_trip(trip_id, types.TRIP_CHANGED)
    }
    assert sorted(lists) == [2, 3, 4, 5]
    assert [w["id"] for w in lists[3]] == ["w1", "w2"]
    assert [(w["id"], w["words"]) for w in lists[4]][-1] == ("w3", NOT_TOO_EARLY)
    on_items = {w["id"]: w["applies_to"]["items"] for w in lists[5]}
    assert on_items == {"w1": [2], "w2": [2], "w3": [1, 3]}
    # Booking's model turns, one request a turn: no turn for the budgets, nor the selections.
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
    # The reason stored with the second proposal's options, among the rejected options of
    # revision 3.
    _, _, state = trip_row(trip_id)
    third = state["revisions"][2]  # the revisions in order, from revision 1
    assert [(r["codes"], r["reason"]) for r in third["rejected"]] == [(trip.nearest, reason)]
    assert booking_turns() == ["scope", "propose", "propose", "propose", "propose"]
    assert unanswered() == []
