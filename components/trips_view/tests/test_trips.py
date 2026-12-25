"""What a trip read returns, through the REST routes, from Trip documents written as the
Booking agent stores them (`documents.py`). Every expected value is written by hand or read
from the document's own parts."""

from datetime import timedelta

import pytest
from documents import (
    ANNA,
    BEA,
    DAVID,
    NOW,
    accepted,
    blank,
    clarification,
    everything,
    flights,
    flown,
    given_up,
    limit,
    on_items,
    on_kinds,
    option,
    party,
    passed,
    pick,
    plan,
    proposal,
    requirements,
    revision,
    stay,
    stayed,
    suggestion,
    trip,
    wish,
)
from pydantic import ValidationError
from travel_agency.events.planning import StayBackup
from travel_agency.reference import trip_reference
from trips_view import app as served
from trips_view import trips

LATER = NOW + timedelta(days=1)
TWO_PARTIES = [party(ANNA, adults=2), party(DAVID)]
ROUND = [flights(1, [ANNA, DAVID], 10, 14), stay(2, [ANNA, DAVID], 10, 14)]
FIRST = requirements(TWO_PARTIES, ROUND, [everything(at_most=limit(3000, firm=False))])
# The change of revision 2: the stay a night longer.
LONGER = requirements(
    TWO_PARTIES,
    [flights(1, [ANNA, DAVID], 10, 15), stay(2, [ANNA, DAVID], 10, 15)],
    [everything(at_most=limit(3000, firm=False))],
)
OUT = flown(10, 14, [900, 800], valid_until=LATER)
HOTEL = stayed(10, 14, [600], valid_until=LATER)
CHOSEN = option(1, [pick(1, OUT), pick(2, HOTEL)])
CHEAPER = option(2, [pick(1, OUT, 1), pick(2, HOTEL)])
OUT_LONGER = flown(10, 15, [950], valid_until=LATER)
HOTEL_LONGER = stayed(10, 15, [700], valid_until=LATER)
LONGER_CHOSEN = option(1, [pick(1, OUT_LONGER), pick(2, HOTEL_LONGER)])


async def read(client, trip_id: int, customer: int = ANNA, **params) -> dict:
    response = await client.get(f"/customers/{customer}/trips/{trip_id}", params=params)
    assert response.status_code == 200, response.text
    return response.json()


async def listed(client, customer: int = ANNA) -> list[dict]:
    response = await client.get(f"/customers/{customer}/trips")
    assert response.status_code == 200, response.text
    return response.json()["trips"]


def json(*values) -> list:
    return [value.model_dump(mode="json") for value in values]


def keys(found) -> set[str]:
    """Every key of a JSON value, at any depth."""
    if isinstance(found, dict):
        return set(found) | {key for value in found.values() for key in keys(value)}
    if isinstance(found, list):
        return {key for value in found for key in keys(value)}
    return set()


# --- the trip as stored, under its reference


async def test_a_trip_read_returns_the_trip_in_force_under_its_reference(stored, client):
    trip_id = await stored.trip(
        lambda n: trip(n, "proposed", [revision(1, FIRST)], proposals=[proposal(1, [CHOSEN])])
    )
    found = await read(client, trip_id)
    assert found["trip_id"] == trip_id
    assert found["trip_reference"] == trip_reference(trip_id)
    assert found["customer_id"] == ANNA
    assert found["status"] == "proposed"
    assert found["requirements_revision"] == 1
    assert found["parties"] == json(*FIRST.parties)
    assert [
        {key: item[key] for key in ("item", "wanted", "parties")} for item in found["items"]
    ] == json(*FIRST.items)
    assert found["budgets"] == json(*FIRST.budgets)
    (shown,) = found["proposals"]
    assert shown["proposal"] == 1
    assert shown["proposal_reference"] == f"{trip_reference(trip_id)}-1"
    assert shown["requirements_revision"] == 1
    assert shown["options"] == json(CHOSEN)
    assert shown["suggestions"] == []
    assert found["clarification"] is None and found["accepted"] is None


async def test_neither_the_words_said_nor_the_count_of_wishes_read_is_returned(stored, client):
    said = revision(1, FIRST, [wish("w1", "a quiet room", [ANNA], [2])], said=["a quiet room"])
    trip_id = await stored.trip(lambda n: trip(n, "planning", [said], wishes_read=1))
    found = await read(client, trip_id)
    assert found["wishes"][0]["words"] == "a quiet room"
    assert not {"said", "wishes_read", "revisions"} & keys(found)


async def test_a_field_named_by_no_reading_class_is_ignored(stored, client):
    def later(trip_id: int) -> dict:
        document = trip(
            trip_id, "proposed", [revision(1, FIRST)], proposals=[proposal(1, [CHOSEN])]
        )
        document["reservations"] = [{"item": 1, "status": "hold"}]
        document["revisions"][0]["checked_by"] = "a later chapter"
        document["proposals"][0]["valid_for"] = "a later chapter"
        return document

    trip_id = await stored.trip(later)
    found = await read(client, trip_id)
    assert found["status"] == "proposed"
    assert not {"reservations", "checked_by", "valid_for"} & keys(found)


# --- the accepted option


async def test_the_accepted_option_is_returned_while_the_trip_is_approved(stored, client):
    trip_id = await stored.trip(
        lambda n: trip(
            n,
            "approved",
            [revision(1, FIRST)],
            proposals=[proposal(1, [CHOSEN, CHEAPER])],
            accepted=accepted(1, CHEAPER),
        )
    )
    found = await read(client, trip_id)
    assert found["accepted"] == {
        "proposal": 1,
        "proposal_reference": f"{trip_reference(trip_id)}-1",
        "rank": 2,
        "picks": json(*CHEAPER.picks),
    }


async def test_a_trip_reopened_by_a_change_returns_no_accepted_option(stored, client):
    trip_id = await stored.trip(
        lambda n: trip(
            n,
            "planning",
            [revision(1, FIRST), revision(2, LONGER, reason="a night more")],
            proposals=[proposal(1, [CHOSEN])],
            accepted=accepted(1, CHOSEN),
        )
    )
    found = await read(client, trip_id)
    assert found["requirements_revision"] == 2
    assert found["accepted"] is None


async def test_the_accepted_option_is_returned_again_once_an_option_of_a_past_proposal_is_approved(
    stored, client
):
    # Approved on revision 1, reopened by revision 2 and proposed again, then option 1 of the
    # first proposal chosen: revision 1 is back in force.
    trip_id = await stored.trip(
        lambda n: trip(
            n,
            "approved",
            [revision(1, FIRST), revision(2, LONGER, reason="a night more")],
            in_force=1,
            proposals=[proposal(1, [CHOSEN]), proposal(2, [LONGER_CHOSEN])],
            accepted=accepted(1, CHOSEN),
        )
    )
    found = await read(client, trip_id)
    assert found["requirements_revision"] == 1
    assert found["accepted"]["proposal"] == 1 and found["accepted"]["rank"] == 1
    assert [item["wanted"] for item in found["items"]] == [
        item["wanted"] for item in json(*FIRST.items)
    ]


# --- the next numbers


async def test_the_next_item_number_is_never_one_of_a_dropped_item(stored, client):
    with_third = requirements(TWO_PARTIES, [*ROUND, stay(3, [DAVID], 11, 12)])
    trip_id = await stored.trip(
        lambda n: trip(n, "planning", [revision(1, with_third), revision(2, FIRST)])
    )
    found = await read(client, trip_id)
    assert [item["item"] for item in found["items"]] == [1, 2]
    assert found["next_item"] == 4


async def test_the_next_party_number_is_never_one_of_a_dropped_party(stored, client):
    three = [*TWO_PARTIES, party(BEA)]
    with_bea = requirements(three, [flights(1, [ANNA, DAVID, BEA], 10, 14), ROUND[1]])
    trip_id = await stored.trip(
        lambda n: trip(n, "planning", [revision(1, with_bea), revision(2, FIRST)])
    )
    found = await read(client, trip_id)
    assert [each["party"] for each in found["parties"]] == [ANNA, DAVID]
    assert found["next_party"] == 4
    assert found["next_item"] == 3


# --- the wishes


QUIET = wish("w1", "a quiet room", [ANNA], [2], "must")
DIRECT = wish("w2", "direct flights", [ANNA, DAVID], [1])
WALK = wish("w3", "to walk everywhere", [DAVID], None, "nice to have")
QUIET_RESTATED = wish("w1", "a quiet room at the back", [ANNA, DAVID], [2], "important")
VIEW = wish("w4", "a sea view", [DAVID], [1, 2], "nice to have")


async def test_the_wishes_are_the_list_of_the_revision_in_force_with_their_parties_names(
    stored, client
):
    trip_id = await stored.trip(
        lambda n: trip(
            n,
            "planning",
            [
                revision(1, FIRST, [QUIET, DIRECT, WALK]),
                revision(2, LONGER, [QUIET_RESTATED, VIEW]),
            ],
            wishes_read=4,
        )
    )
    found = await read(client, trip_id)
    assert found["wishes"] == [
        {
            "id": "w1",
            "words": "a quiet room at the back",
            "asked_by": [{"party": ANNA, "name": "Anna"}, {"party": DAVID, "name": "David"}],
            "applies_to": {"kind": "items", "items": [2]},
            "strength": "important",
        },
        {
            "id": "w4",
            "words": "a sea view",
            "asked_by": [{"party": DAVID, "name": "David"}],
            "applies_to": {"kind": "items", "items": [1, 2]},
            "strength": "nice to have",
        },
    ]


async def test_an_earlier_revisions_wishes_are_returned_once_its_proposals_option_is_approved(
    stored, client
):
    trip_id = await stored.trip(
        lambda n: trip(
            n,
            "approved",
            [
                revision(1, FIRST, [QUIET, DIRECT, WALK]),
                revision(2, LONGER, [QUIET_RESTATED, VIEW]),
            ],
            in_force=1,
            proposals=[proposal(1, [CHOSEN]), proposal(2, [LONGER_CHOSEN])],
            accepted=accepted(1, CHOSEN),
            wishes_read=4,
        )
    )
    found = await read(client, trip_id)
    assert [each["id"] for each in found["wishes"]] == ["w1", "w2", "w3"]
    assert found["wishes"][0]["words"] == "a quiet room"
    assert found["wishes"][2] == {
        "id": "w3",
        "words": "to walk everywhere",
        "asked_by": [{"party": DAVID, "name": "David"}],
        "applies_to": {"kind": "trip"},
        "strength": "nice to have",
    }


async def test_each_item_holds_the_ids_of_its_wishes_and_a_wish_across_the_trip_is_on_none(
    stored, client
):
    with_third = requirements(TWO_PARTIES, [*ROUND, stay(3, [DAVID], 11, 12)])
    sea = wish("w4", "a sea view", [DAVID], [3, 2])
    trip_id = await stored.trip(
        lambda n: trip(n, "planning", [revision(1, with_third, [QUIET, DIRECT, WALK, sea])])
    )
    found = await read(client, trip_id)
    assert {item["item"]: item["wishes"] for item in found["items"]} == {
        1: ["w2"],
        2: ["w1", "w4"],
        3: ["w4"],
    }
    across = [each for each in found["wishes"] if each["applies_to"] == {"kind": "trip"}]
    assert [each["id"] for each in across] == ["w3"]


async def test_a_suggestion_is_returned_with_its_withdrawn_wishes(stored, client):
    without = suggestion("Without the wish: a quiet room", FIRST, ["w1"])
    later = suggestion("Items 1 and 2 a day later", LONGER)
    trip_id = await stored.trip(
        lambda n: trip(
            n,
            "proposed",
            [revision(1, FIRST, [QUIET])],
            proposals=[proposal(1, [CHOSEN], [later, without])],
        )
    )
    found = await read(client, trip_id)
    shown = found["proposals"][0]["suggestions"]
    assert shown == json(later, without)
    assert [each["withdrawn_wishes"] for each in shown] == [[], ["w1"]]


# --- the budgets and the limits passed


async def test_a_budget_on_items_is_returned_with_its_items_numbers_as_stored(stored, client):
    on_both = on_items(2, 1, 2, at_most=limit(1500))
    stated = requirements(TWO_PARTIES, ROUND, [on_both, on_kinds("stay", at_most=limit(800))])
    trip_id = await stored.trip(lambda n: trip(n, "planning", [revision(1, stated)]))
    found = await read(client, trip_id)
    assert found["budgets"] == json(*stated.budgets)
    assert {"kind": "items", "items": [2, 1, 2]} in [each["covers"] for each in found["budgets"]]


def giving_up_a_quiet_hotel() -> tuple:
    """A wish of both parties, and an option giving it up for David alone."""
    quiet = wish("w1", "a quiet hotel", [ANNA, DAVID], [2], strength="must")
    entry = given_up(quiet, party(DAVID))
    return quiet, option(1, [pick(1, OUT), pick(2, HOTEL)], gives_up=[entry])


async def test_a_wish_given_up_is_returned_as_the_option_holds_it_though_withdrawn_since(
    stored, client
):
    quiet, without_quiet = giving_up_a_quiet_hotel()
    trip_id = await stored.trip(
        lambda n: trip(
            n,
            "proposed",
            [
                revision(1, FIRST, wishes=[quiet]),
                revision(2, LONGER, reason="a night longer, wherever it is"),
            ],
            proposals=[proposal(1, [without_quiet]), proposal(2, [LONGER_CHOSEN])],
        )
    )
    found = await read(client, trip_id)
    assert found["wishes"] == []
    assert found["proposals"][0]["options"][0]["gives_up"] == [
        {
            "wish": {
                "id": "w1",
                "words": "a quiet hotel",
                "asked_by": [ANNA, DAVID],
                "applies_to": {"kind": "items", "items": [2]},
                "strength": "must",
            },
            "parties": [{"party": DAVID, "name": "David"}],
        }
    ]
    assert found["proposals"][1]["options"][0]["gives_up"] == []


def test_a_stored_trip_of_the_earlier_shape_a_wish_given_up_in_words_is_refused():
    """A tightening met by a fresh start: no upcast reads the words as an entry."""
    quiet, without_quiet = giving_up_a_quiet_hotel()
    document = trip(
        1,
        "proposed",
        [revision(1, FIRST, wishes=[quiet])],
        proposals=[proposal(1, [without_quiet])],
    )
    assert trips.StoredTrip.model_validate(document)
    document["proposals"][0]["options"][0]["gives_up"] = ["a quiet hotel, for David"]
    with pytest.raises(ValidationError, match="gives_up"):
        trips.StoredTrip.model_validate(document)


async def test_a_limit_passed_is_returned_with_its_coverage_for_a_proposal_in_force(stored, client):
    stays = on_kinds("stay", at_most=limit(500, firm=False))
    stated = requirements(TWO_PARTIES, ROUND, [everything(at_most=limit(3000)), stays])
    over = option(1, [pick(1, OUT), pick(2, HOTEL)], [passed(stays, "at_most", 500, 100)])
    trip_id = await stored.trip(
        lambda n: trip(n, "proposed", [revision(1, stated)], proposals=[proposal(1, [over])])
    )
    found = await read(client, trip_id)
    (shown,) = found["proposals"][0]["options"][0]["broken_limits"]
    assert shown == {
        "covers": {"kind": "kinds", "kinds": ["stay"]},
        "end": "at_most",
        "limit": {"amount": "500.00", "currency": "USD"},
        "by": {"amount": "100.00", "currency": "USD"},
    }


async def test_a_limit_passed_keeps_its_coverage_after_its_budget_changed_and_the_other_left(
    stored, client
):
    # Revision 1: a budget for everything and one on items 2 and 1, written 2, 1, 2; option 1
    # passes both. Revision 2 raises the budget for everything and leaves the other out.
    whole = everything(at_most=limit(1400, firm=False))
    pair = on_items(2, 1, 2, at_most=limit(1300, firm=False))
    first = requirements(TWO_PARTIES, ROUND, [whole, pair])
    raised = requirements(TWO_PARTIES, LONGER.items, [everything(at_most=limit(2500))])
    over = option(
        1,
        [pick(1, OUT), pick(2, HOTEL)],
        [passed(whole, "at_most", 1400, 100), passed(pair, "at_most", 1300, 200)],
    )
    trip_id = await stored.trip(
        lambda n: trip(
            n,
            "proposed",
            [revision(1, first), revision(2, raised, reason="more for the whole trip")],
            proposals=[proposal(1, [over]), proposal(2, [LONGER_CHOSEN])],
        )
    )
    found = await read(client, trip_id)
    assert found["budgets"] == json(*raised.budgets)
    earlier = found["proposals"][0]
    assert earlier["requirements_revision"] == 1
    assert earlier["options"][0]["broken_limits"] == [
        {
            "covers": {"kind": "everything"},
            "end": "at_most",
            "limit": {"amount": "1400.00", "currency": "USD"},
            "by": {"amount": "100.00", "currency": "USD"},
        },
        {
            "covers": {"kind": "items", "items": [2, 1, 2]},
            "end": "at_most",
            "limit": {"amount": "1300.00", "currency": "USD"},
            "by": {"amount": "200.00", "currency": "USD"},
        },
    ]
    assert found["proposals"][1]["options"][0]["broken_limits"] == []


# --- which trips are read


async def test_the_blank_trip_is_in_no_list_and_not_found_by_id(stored, client):
    trip_id = await stored.trip(blank)
    kept = await stored.trip(lambda n: trip(n, "planning", [revision(1, FIRST)]))
    assert [each["trip_id"] for each in await listed(client)] == [kept]
    response = await client.get(f"/customers/{ANNA}/trips/{trip_id}")
    assert response.status_code == 404


async def test_a_trip_at_status_new_is_left_out_whatever_customer_it_names(stored, client):
    def named(trip_id: int) -> dict:
        return blank(trip_id) | {"customer_id": ANNA}

    trip_id = await stored.trip(named)
    assert await listed(client) == []
    assert (await client.get(f"/customers/{ANNA}/trips/{trip_id}")).status_code == 404


async def test_the_list_and_the_read_by_id_show_a_trip_through_one_rule(
    stored, client, monkeypatch
):
    trip_id = await stored.trip(lambda n: trip(n, "planning", [revision(1, FIRST)]))
    assert [each["trip_id"] for each in await listed(client)] == [trip_id]
    # The rule hiding a trip from its customer, changed in its one place, holds for both reads.
    monkeypatch.setattr(served, "shown", lambda customer_id, document: None)
    assert await listed(client) == []
    assert (await client.get(f"/customers/{ANNA}/trips/{trip_id}")).status_code == 404


async def test_another_customers_trip_is_in_no_list_and_not_found(stored, client):
    davids = await stored.trip(
        lambda n: trip(n, "planning", [revision(1, FIRST)], customer_id=DAVID)
    )
    annas = await stored.trip(lambda n: trip(n, "planning", [revision(1, FIRST)]))
    assert [each["trip_id"] for each in await listed(client, ANNA)] == [annas]
    assert [each["trip_id"] for each in await listed(client, DAVID)] == [davids]
    assert (await client.get(f"/customers/{ANNA}/trips/{davids}")).status_code == 404
    assert (await client.get(f"/customers/{ANNA}/trips/{davids + 9}")).status_code == 404


async def test_a_customers_list_holds_each_trip_with_its_reference_and_status(stored, client):
    first = await stored.trip(lambda n: trip(n, "planning", [revision(1, FIRST, [QUIET])]))
    second = await stored.trip(
        lambda n: trip(
            n,
            "approved",
            [revision(1, FIRST)],
            proposals=[proposal(1, [CHOSEN])],
            accepted=accepted(1, CHOSEN),
        )
    )
    found = await listed(client)
    assert [(each["trip_id"], each["trip_reference"], each["status"]) for each in found] == [
        (first, trip_reference(first), "planning"),
        (second, trip_reference(second), "approved"),
    ]
    assert found[0]["requirements_revision"] == 1
    assert found[0]["parties"] == json(*FIRST.parties)
    assert [(item["item"], item["wishes"]) for item in found[0]["items"]] == [(1, []), (2, ["w1"])]


# --- the validity of a proposal's offers


async def test_a_proposal_with_no_offer_has_no_validity_and_never_expires(
    stored, client, monkeypatch
):
    unquoted = option(1, [pick(1, flown(10, 14, [900])), pick(2, stayed(10, 14, [600]))])
    trip_id = await stored.trip(
        lambda n: trip(n, "proposed", [revision(1, FIRST)], proposals=[proposal(1, [unquoted])])
    )
    monkeypatch.setattr(trips, "now", lambda: NOW + timedelta(days=3650))
    shown = (await read(client, trip_id))["proposals"][0]
    assert shown["quotes_valid_until"] is None
    assert shown["is_expired"] is False


async def test_an_expired_offer_marks_its_proposal(stored, client):
    soon = NOW - timedelta(minutes=1)
    lapsed = option(1, [pick(1, flown(10, 14, [900], valid_until=LATER)), pick(2, HOTEL)])
    gone = option(2, [pick(1, OUT), pick(2, stayed(10, 14, [500], valid_until=soon))])
    trip_id = await stored.trip(
        lambda n: trip(
            n,
            "proposed",
            [revision(1, FIRST), revision(2, LONGER)],
            proposals=[proposal(1, [lapsed, gone]), proposal(2, [LONGER_CHOSEN])],
        )
    )
    first, second = (await read(client, trip_id))["proposals"]
    assert first["quotes_valid_until"] == soon.isoformat().replace("+00:00", "Z")
    assert first["is_expired"] is True
    assert second["quotes_valid_until"] == LATER.isoformat().replace("+00:00", "Z")
    assert second["is_expired"] is False


async def test_an_offer_valid_until_now_marks_its_proposal_expired(stored, client):
    # Booking's own boundary: an offer whose validity is now has expired.
    at_now = option(1, [pick(1, flown(10, 14, [900], valid_until=NOW)), pick(2, HOTEL)])
    trip_id = await stored.trip(
        lambda n: trip(n, "proposed", [revision(1, FIRST)], proposals=[proposal(1, [at_now])])
    )
    shown = (await read(client, trip_id))["proposals"][0]
    assert shown["quotes_valid_until"] == NOW.isoformat().replace("+00:00", "Z")
    assert shown["is_expired"] is True


async def test_a_stays_backup_offer_leaves_the_proposals_validity_unchanged(stored, client):
    # The backup is reserved only when the stay cannot be: its offer, expired here, is not
    # counted.
    other = stayed(11, 14, [550], valid_until=NOW - timedelta(minutes=1))
    backup = StayBackup(offered=other.offered, fare=other.fares[0])
    fare = HOTEL.fares[0].model_copy(update={"backup": backup})
    backed = option(1, [pick(1, OUT), pick(2, HOTEL.model_copy(update={"fares": [fare]}))])
    trip_id = await stored.trip(
        lambda n: trip(n, "proposed", [revision(1, FIRST)], proposals=[proposal(1, [backed])])
    )
    shown = (await read(client, trip_id))["proposals"][0]
    assert shown["options"][0]["picks"][1]["fare"]["backup"] is not None
    assert shown["quotes_valid_until"] == LATER.isoformat().replace("+00:00", "Z")
    assert shown["is_expired"] is False


# --- the open clarification


async def test_the_open_clarification_is_returned_with_its_suggestions(stored, client):
    earlier = suggestion("Items 1 and 2 a day earlier", FIRST)
    asked = clarification(1, [2], "Nothing was found for item 2. Shall the dates move?", [earlier])
    trip_id = await stored.trip(
        lambda n: trip(n, "awaiting clarification", [revision(1, FIRST)], clarification=asked)
    )
    found = await read(client, trip_id)
    assert found["clarification"] == {
        "requirements_revision": 1,
        "cause": "nothing found",
        "items": [2],
        "question": "Nothing was found for item 2. Shall the dates move?",
        "suggestions": json(earlier),
    }


async def test_a_question_of_an_earlier_revision_is_not_returned(stored, client):
    asked = clarification(1, [2], "Shall the dates move?")
    trip_id = await stored.trip(
        lambda n: trip(
            n,
            "planning",
            [revision(1, FIRST), revision(2, LONGER, reason="a night more")],
            clarification=asked,
        )
    )
    assert (await read(client, trip_id))["clarification"] is None


async def test_a_question_of_the_revision_in_force_is_not_returned_once_the_trip_is_planning(
    stored, client
):
    # Booking keeps the question stored when the customer selects an option holding an expired
    # offer: the items are planned again, and the trip is at status `planning`.
    asked = clarification(1, [2], "Shall the dates move?")
    trip_id = await stored.trip(
        lambda n: trip(
            n,
            "planning",
            [revision(1, FIRST)],
            proposals=[proposal(1, [CHOSEN])],
            clarification=asked,
        )
    )
    assert (await read(client, trip_id))["clarification"] is None


async def test_a_cause_unknown_to_trips_view_is_returned_as_stored(stored, client):
    asked = clarification(1, [2], "Shall the dates move?") | {"cause": "a cause of a later chapter"}
    trip_id = await stored.trip(
        lambda n: trip(n, "awaiting clarification", [revision(1, FIRST)], clarification=asked)
    )
    assert (await read(client, trip_id))["clarification"]["cause"] == "a cause of a later chapter"


# --- the plans


async def test_the_plans_hold_every_alternative_of_each_item_and_a_read_without_them_none(
    stored, client
):
    trip_id = await stored.trip(
        lambda n: trip(n, "proposed", [revision(1, FIRST)], proposals=[proposal(1, [CHOSEN])])
    )
    other = await stored.trip(lambda n: trip(n, "planning", [revision(1, FIRST)]))
    older = flown(10, 14, [990], valid_until=LATER)
    second_hotel = stayed(10, 14, [650, 610], valid_until=LATER)
    await stored.plan(plan(trip_id, 1, f"{trip_id}-1", older))
    await stored.plan(plan(trip_id, 2, f"{trip_id}-2", HOTEL, second_hotel))
    await stored.plan(plan(other, 1, f"{other}-1", older))
    await stored.plan(plan(trip_id, 1, f"{trip_id}-3", OUT, OUT_LONGER))

    assert (await read(client, trip_id))["plans"] is None
    assert (await read(client, trip_id, include_plans="false"))["plans"] is None
    found = (await read(client, trip_id, include_plans="true"))["plans"]
    assert [(each["item"], each["request_id"]) for each in found] == [
        (1, f"{trip_id}-3"),
        (2, f"{trip_id}-2"),
    ]
    assert found[0]["alternatives"] == json(OUT, OUT_LONGER)
    assert found[1]["alternatives"] == json(HOTEL, second_hotel)
    assert found[0]["unavailable_reason"] is None


async def test_a_plan_of_an_item_no_longer_in_force_is_not_returned(stored, client):
    with_third = requirements(TWO_PARTIES, [*ROUND, stay(3, [DAVID], 11, 12)])
    trip_id = await stored.trip(
        lambda n: trip(n, "planning", [revision(1, with_third), revision(2, FIRST)])
    )
    await stored.plan(plan(trip_id, 1, f"{trip_id}-1", OUT))
    await stored.plan(plan(trip_id, 2, f"{trip_id}-2", HOTEL))
    await stored.plan(plan(trip_id, 3, f"{trip_id}-3", stayed(11, 12, [300], valid_until=LATER)))
    found = (await read(client, trip_id, include_plans="true"))["plans"]
    assert [(each["item"], each["request_id"]) for each in found] == [
        (1, f"{trip_id}-1"),
        (2, f"{trip_id}-2"),
    ]
