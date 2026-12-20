"""Phase `around` of the gate: what happens around a turn of the Front Desk, on the running stack.

A customer's message is stored before its turn runs; a "yes" sent while an option is restated is
stored after the restating turn and confirms nothing, and its turn ends the choice in a record; a
message delivered twice is stored once, and a stored message delivered again runs no second turn; a
trip opened by a script is told to nobody; a selection naming another customer's proposal, and the
"yes" following it, send nothing; the answers of `DestinationInspirationAgent` and `SupportAdapter`
are told; a change removing the only stay removes the budget for the stays in the same call and
passes Booking's own checks; a suggestion leaving a wish out is taken; a party leaves a trip of
two, its flights removed and the stay replaced in the same call, with no model request of
Booking before its plans; and a reply reaches the socket as its row holds it.

The customers write through the chat channel's routes. The tests publish through the port only
for a delivery repeated under one id, a trip opened by a script, and the answers of
`DestinationInspirationAgent` and `SupportAdapter`, since neither component is built yet
(`port.py`). An absence of the Front Desk's is asserted once a later message of the same
customer is answered; an absence of Booking's, once the workflow's last fact is told.

On a real model, three tests rest on the scripted model from their first step and are skipped
(`on_the_scripted_model`): a request held while a row is read, a "yes" sent while a request is
held, and a suggestion named by the proposing turn. In the others, the checks of the scripted
answers and of the scripted model's record are passed over (`scripted_only`).
"""

import json
import time
from datetime import UTC, datetime

import pytest
from conftest import ANNA_ID, DAVID_ID, on_the_scripted_model
from port import generated, publish, publish_again
from records import (
    EVERY,
    answered_by_one_turn,
    audit_record,
    events,
    every_request_answered,
    exchange,
    handled,
    lanes,
    messages_of,
    of_trip,
    one,
    receipts,
    told,
    trip_read,
    waited,
    words,
)
from trips import FIRST, Lisbon, TwoToLisbon, naming, opened, stays_budget, two_options
from walks import ANNA, DAVID

from gate_support.scripted import (
    FRONT_DESK,
    REPLY,
    also,
    answered,
    booking_turns,
    on_message,
    option,
    planner,
    presenting,
    read_then_change,
    replies,
    says,
    script,
    scoping,
    scripted,
    scripted_only,
    turns_of,
    unanswered,
    wish,
)
from travel_agency import event_types as types
from travel_agency.events.customer import ChatCustomerSent
from travel_agency.events.destination import SuggestionPackReady
from travel_agency.events.support import SupportTicketResolved

pytestmark = pytest.mark.around

HELD = 5  # seconds the scripted model holds a request of the Front Desk
WELCOME = "You are welcome."
CONFIRMS_NOTHING = '"before_record"'  # confirm_selection's outcome, for a message too early
NOT_CONFIRMED = "Please read the option restated above, and answer it in a new message."
NOT_YOURS = "That reference is not one of your proposals."
NO_SELECTION = '"nothing_held"'  # confirm_selection's outcome, with no choice awaiting
NOTHING_AWAITS = "Please name an option of one of your own proposals."


def later(chat, text: str) -> None:
    """A later message of the same customer, answered: what came before it is in by then."""
    also([on_message(text, reply=WELCOME)])
    exchange(chat, text)


def stored_with(customer_id: int, correlation_id: str) -> list[dict]:
    """The customer's stored messages of one workflow."""
    return [m for m, _ in messages_of(customer_id) if m["correlation_id"] == correlation_id]


@on_the_scripted_model
def test_a_message_is_stored_while_the_model_holds_its_turns_first_request(anna):
    text = "Hello, could you tell me how choosing an option works?"
    script(replies() + [{**on_message(text, reply=REPLY), "delay_seconds": HELD}])
    posted = anna.post(text)
    waited(lambda: turns_of(text) or None, "the turn's first request")
    seen = time.monotonic()
    stored = stored_with(ANNA_ID, posted)
    # The request was recorded at most `EVERY` seconds before it was seen, and is answered
    # `HELD` seconds after it was recorded: the row was read while the request was held.
    assert time.monotonic() - seen < HELD - EVERY
    assert [(m["direction"], m["content"]) for m in stored] == [("inbound", text)]
    received = one(types.CHAT_CUSTOMER_RECEIVED, text, causationid=posted)
    assert received["data"]["seq"] == stored[0]["seq"]
    words(received, f"the words answering {text!r}")
    later(anna, "Thanks, that makes it clear.")
    assert len(turns_of(text)) == 1


@on_the_scripted_model
def test_a_yes_sent_while_the_option_is_restated_passes_nothing_on(anna):
    trip = Lisbon("Anna", week=1)
    script(replies() + planner())
    created = opened(anna, trip, two_options()).fact(types.TRIP_CREATED)
    trip_id, ref = created["data"]["trip_id"], created["data"]["trip_reference"]
    chosen, yes = f"Option 2 of {ref}-1, please.", "Yes, that one, please."
    also(
        [
            on_message(chosen, "propose_selection", proposal_reference=f"{ref}-1", rank=2),
            on_message(yes, "confirm_selection"),
            says(FRONT_DESK, NOT_CONFIRMED, last_contains=[CONFIRMS_NOTHING], times=None),
        ]
    )
    # The request following propose_selection's answer is held, ahead of every other rule.
    restated = ['"confirmed_by"', f"{ref}-1"]
    held = says(FRONT_DESK, REPLY, last_contains=restated, delay_seconds=HELD)
    scripted("POST", "/rules", [held])

    restating = anna.post(chosen)
    waited(
        lambda: (
            [r for r in answered(FRONT_DESK) if all(t in r["last_message"] for t in restated)]
            or None
        ),
        "the request following propose_selection's answer",
    )
    confirming = anna.post(yes)
    received = one(types.CHAT_CUSTOMER_RECEIVED, chosen, causationid=restating)
    words(received, "the words of the restating turn")
    sent = types.CHAT_FRONT_DESK_SENT
    restatement = one(sent, "the restatement", causationid=received["id"], data={"kind": "record"})
    received_yes = one(types.CHAT_CUSTOMER_RECEIVED, yes, causationid=confirming)
    answering = words(received_yes, f"the words answering {yes!r}")
    later(anna, "Thank you, that is all for the moment.")

    # The "yes" was sent while the option was restated: stored after the restatement, since a
    # customer's activations run one after another, its time earlier than the restatement's.
    # Nothing is sent, the tool's answer says why, and the turn's words end the choice, told in a
    # record just before them.
    stored = {m["seq"]: m for m, _ in messages_of(ANNA_ID)}
    said, answer = stored[received_yes["data"]["seq"]], stored[restatement["data"]["seq"]]
    assert said["seq"] > answer["seq"]
    assert datetime.fromisoformat(said["created_at"]) < datetime.fromisoformat(answer["created_at"])
    assert f"option 2 of proposal {ref}-1" in answer["content"]
    assert of_trip(trip_id, types.OPTION_SELECTION_REQUESTED) == []
    (why,) = [r for r in answered(FRONT_DESK) if CONFIRMS_NOTHING in r["last_message"]]
    assert f'"held":{{"proposal":"{ref}-1","rank":2}}' in why["last_message"]
    assert stored[answering["data"]["seq"]]["content"] == NOT_CONFIRMED
    ending = one(sent, "the choice ended", causationid=received_yes["id"], data={"kind": "record"})
    assert ending["data"]["seq"] == answering["data"]["seq"] - 1
    row = stored[ending["data"]["seq"]]
    assert (row["record_type"], row["cause"], row["awaiting_seq"]) == (
        "choice_ended",
        "later_entry",
        restatement["data"]["seq"],
    )
    assert unanswered() == []


def test_a_message_published_twice_under_one_id_is_stored_once(anna):
    text = "Is the agency open on Sundays?"
    script(replies() + [on_message(text, reply="The chat is open every day.")])
    sent = ChatCustomerSent(customer_id=ANNA_ID, client_msg_id=anna.new_id(), text=text)
    id = generated(ANNA_ID, types.CHAT_CUSTOMER_SENT)
    attributes = {"correlationid": id, "time": datetime.now(UTC).isoformat()}
    publish(sent, attributes, id=id, times=2)
    received = one(types.CHAT_CUSTOMER_RECEIVED, text, causationid=id)
    words(received, f"the words answering {text!r}")
    later(anna, "Good to know, thank you.")

    assert len([e for e in audit_record() if e["id"] == id]) == 2  # the record holds both
    inbound = [m["content"] for m in stored_with(ANNA_ID, id) if m["direction"] == "inbound"]
    assert inbound == [text]
    assert len(receipts(id)) == 1
    answered_by_one_turn(text)


def test_a_stored_message_delivered_again_runs_no_second_turn(anna):
    text = "Does the agency charge a fee for a change?"
    script(replies() + [on_message(text, reply="The agency adds no fee of its own.")])
    asked = exchange(anna, text)
    publish_again(asked.received)
    later(anna, "Thanks, that answers it.")

    assert len([e for e in audit_record() if e["id"] == asked.received["id"]]) == 2
    answered_by_one_turn(text)
    assert len(events(types.CHAT_FRONT_DESK_SENT, causationid=asked.received["id"])) == 1


def test_a_trip_opened_by_a_script_is_told_to_nobody(anna):
    trip = Lisbon("Anna", week=2)
    script(replies() + planner() + [presenting(option(FIRST, "first"))])
    id = generated(ANNA_ID, types.TRIP_REQUESTED)
    publish(trip.requested(ANNA_ID, generated(ANNA_ID, "conversation")), {"correlationid": id}, id)
    created = one(types.TRIP_CREATED, "the trip opened by a script", correlationid=id)
    ready = one(types.PROPOSAL_READY, "its proposal", correlationid=id)
    # Each fact is handled, its activation committed with nothing told: acknowledged as an event
    # never to be handled, it would leave no record.
    for fact in (created, ready):
        waited(lambda fact=fact: handled(ANNA_ID, fact["id"]) or None, f"{fact['type']} handled")
    later(anna, "Hello again, just checking in.")

    for fact in (created, ready):
        assert events(types.CHAT_FRONT_DESK_SENT, causationid=fact["id"]) == []
    assert stored_with(ANNA_ID, id) == []
    check_the_proposing_turn_alone_as_scripted()


@scripted_only
def check_the_proposing_turn_alone_as_scripted() -> None:
    """Booking's one model turn, the proposing one: no words, so no scoping turn."""
    assert booking_turns() == ["propose"]
    assert unanswered() == []


def test_a_selection_naming_another_customers_proposal_sends_nothing(anna, david):
    trip = Lisbon("Anna", week=3)
    script(replies() + planner())
    created = opened(anna, trip, presenting(option(FIRST, "first"))).fact(types.TRIP_CREATED)
    trip_id, ref = created["data"]["trip_id"], created["data"]["trip_reference"]
    naming_it = f"I will take option 1 of {ref}-1."
    also(
        [
            on_message(naming_it, "propose_selection", proposal_reference=f"{ref}-1", rank=1),
            says(FRONT_DESK, NOT_YOURS, last_contains=["No proposal of this customer"], times=None),
        ]
    )
    asked = exchange(david, naming_it)
    # David confirms the option named: no selection of his awaits a confirmation.
    yes = "Yes, I will take that one."
    also(
        [
            on_message(yes, "confirm_selection"),
            says(FRONT_DESK, NOTHING_AWAITS, last_contains=[NO_SELECTION], times=None),
        ]
    )
    confirmed = exchange(david, yes)
    later(david, "I see, thank you anyway.")

    assert of_trip(trip_id, types.OPTION_SELECTION_REQUESTED) == []
    for workflow in (asked, confirmed):
        assert events(types.OPTION_SELECTION_REQUESTED, correlationid=workflow.posted) == []
    check_the_refusals_as_scripted(ref, asked.reply, confirmed.reply)


@scripted_only
def check_the_refusals_as_scripted(ref: str, *replies_told: dict) -> None:
    """The tools' answers on the scripted model's record name the proposal as not David's and no
    choice awaiting, and David's replies are the model's scripted words, not a restatement."""
    (why,) = [
        r for r in answered(FRONT_DESK) if "No proposal of this customer" in r["last_message"]
    ]
    assert f"{ref}-1" in why["last_message"]
    assert len([r for r in answered(FRONT_DESK) if NO_SELECTION in r["last_message"]]) == 1
    stored = {m["seq"]: m["content"] for m, _ in messages_of(DAVID_ID)}
    assert [stored[each["data"]["seq"]] for each in replies_told] == [NOT_YOURS, NOTHING_AWAITS]
    assert unanswered() == []


def test_an_inspiration_and_a_support_request_are_answered_and_told(david):
    ideas = "Any ideas for a week by the sea from Boston, for about 3000 USD?"
    trouble = "I need a refund for a hotel night I could not use."
    script(
        replies()
        + [
            on_message(
                ideas,
                "request_inspiration",
                origin="Boston",
                preferences="a week by the sea",
                budget_usd=3000,
            ),
            on_message(
                trouble,
                "request_support",
                summary="A refund for an unused hotel night",
                details=trouble,
            ),
        ]
    )
    asked = exchange(david, ideas)
    request = one(types.INSPIRATION_REQUESTED, "the request for ideas", correlationid=asked.posted)
    pack = SuggestionPackReady(
        conversation_id=request["data"]["conversation_id"],
        customer_id=DAVID_ID,
        themes=[
            {
                "title": "Sea and sand",
                "destination": "Cape Cod",
                "highlights": "Long beaches within a short drive.",
                "estimated_budget_usd": 2400,
            }
        ],
    )
    answer = {"correlationid": asked.posted, "causationid": request["id"]}
    publish(pack, answer, generated(DAVID_ID, types.SUGGESTION_PACK_READY))
    ideas_told = asked.then(types.SUGGESTION_PACK_READY).fact(types.SUGGESTION_PACK_READY)

    helped = exchange(david, trouble)
    ticket = one(types.SUPPORT_REQUESTED, "the request for help", correlationid=helped.posted)
    resolution = "The night is refunded to your card within five days."
    resolved = SupportTicketResolved(
        ticket_id=ticket["data"]["ticket_id"], customer_id=DAVID_ID, resolution=resolution
    )
    answer = {"correlationid": helped.posted, "causationid": ticket["id"]}
    publish(resolved, answer, generated(DAVID_ID, types.SUPPORT_TICKET_RESOLVED))
    support_told = helped.then(types.SUPPORT_TICKET_RESOLVED).fact(types.SUPPORT_TICKET_RESOLVED)

    # All four read from the audit record, so `destination` and `support` are among its contexts.
    assert {e["type"].split(".")[0] for e in (request, ideas_told, ticket, support_told)} == {
        "destination",
        "support",
    }
    assert ideas_told["data"]["conversation_id"] == request["data"]["conversation_id"]
    stored = {m["seq"]: m["content"] for m, _ in messages_of(DAVID_ID)}
    assert "Cape Cod" in stored[told(ideas_told)["data"]["seq"]]
    assert resolution in stored[told(support_told)["data"]["seq"]]
    later(david, "Thank you for both answers.")
    every_request_answered()


def test_the_only_stay_removed_with_the_budget_for_the_stays(anna):
    trip = Lisbon("Anna", week=4, budgets=(stays_budget(3000),))
    script(replies() + planner())
    opening = opened(anna, trip, presenting(option(FIRST, "first")))
    created = opening.fact(types.TRIP_CREATED)
    trip_id, ref = created["data"]["trip_id"], created["data"]["trip_reference"]
    (kept,) = created["data"]["requirements"]["budgets"]
    assert kept["covers"] == {"kind": "kinds", "kinds": ["stay"]}
    removing = f"Please take the hotel off {ref}: I will stay with friends."
    # A budget for the stays with no stay left would cover nothing, so the call removes it too.
    also(
        [
            on_message(
                removing,
                "change_trip",
                trip_reference=ref,
                reason="Anna stays with friends",
                operations=[{"remove": {"stay": 2}}, {"remove": {"budget": "stays"}}],
                written_by="Anna",
            ),
            presenting(option(["1-01a"], "the flights")),
        ]
    )
    removed = exchange(anna, removing, types.PROPOSAL_READY)

    (change,) = events(types.TRIP_CHANGE_REQUESTED, correlationid=removed.posted)
    sent = change["data"]["requirements"]
    assert ([i["item"] for i in sent["items"]], sent["budgets"]) == ([1], [])
    (changed,) = of_trip(trip_id, types.TRIP_CHANGED)
    assert changed["causationid"] == change["id"]
    assert changed["data"]["requirements"]["budgets"] == []
    # A refusal would answer the change in place of the fact, and the proposal following it is
    # told by now.
    assert of_trip(trip_id, types.TRIP_ACTION_REFUSED) == []
    assert trip_read(ANNA_ID, trip_id)["budgets"] == []
    check_the_parts_removed_as_scripted()


@scripted_only
def check_the_parts_removed_as_scripted() -> None:
    """The tool's answer on the scripted model's record names the stay and the budget among the
    parts removed, each part shown first by the key of its kind."""
    staged = [r["last_message"] for r in answered(FRONT_DESK) if '"sent_to"' in r["last_message"]]
    (passed,) = [a for a in map(json.loads, staged) if a["request"] == "trip_change"]
    named = [next(iter(part.items())) for part in passed["content"]["removed"]]
    assert named == [("stay", 2), ("budget", "stays")]
    assert unanswered() == []


RIVER, MORNING = "A hotel near the river", "A morning flight out"


@on_the_scripted_model
def test_a_suggestion_leaving_a_wish_out_is_taken(anna):
    words = "A hotel near the river would be lovely, and a morning flight out."
    trip = Lisbon("Anna", week=5, wishes=words)
    script(replies() + planner())
    opening = opened(
        anna,
        trip,
        scoping(wish(RIVER, 2, by=[ANNA], items=2), wish(MORNING, 1, by=[ANNA], items=2)),
        *naming(option(FIRST, "first"), suggestion=f"Without the wish: {RIVER}"),
    )
    created = opening.fact(types.TRIP_CREATED)
    trip_id, ref = created["data"]["trip_id"], created["data"]["trip_reference"]
    (suggested,) = opening.fact(types.PROPOSAL_READY)["data"]["suggestions"]
    assert suggested["label"] == f"Without the wish: {RIVER}"
    assert suggested["withdrawn_wishes"] == ["w1"]
    taking = "We can do without the hotel near the river, please take that suggestion."
    also(
        [
            on_message(taking, "take_suggestion", trip_reference=ref, suggestion=1),
            presenting(option(FIRST, "first again")),
        ]
    )
    turns = booking_turns()
    taken = exchange(anna, taking, types.PROPOSAL_READY)

    (change,) = events(types.TRIP_CHANGE_REQUESTED, correlationid=taken.posted)
    assert change["data"]["requirements"] == suggested["requirements"]
    assert (change["data"]["preferences"], change["data"]["withdrawn_wishes"]) == ("", ["w1"])
    (changed,) = of_trip(trip_id, types.TRIP_CHANGED)
    assert changed["causationid"] == change["id"]
    assert [(w["id"], w["words"]) for w in changed["data"]["wishes"]] == [("w2", MORNING)]
    # No scoping and no merge request after the change: the one request is the proposing turn.
    assert booking_turns() == [*turns, "propose"]
    replanned = of_trip(trip_id, types.PLAN_REQUESTED, caused_by=change)
    assert [e["partitionkey"] for e in replanned] == lanes(
        trip_id, 2
    )  # the items of the wish left out
    assert unanswered() == []


AISLE, VIEW = "An aisle seat for David", "A hotel with a view of the river"


def rooms_of(requirements: dict) -> dict[int, int | None]:
    """Each item's rooms by its number, None where it states none."""
    return {item["item"]: item["wanted"].get("rooms") for item in requirements["items"]}


def test_a_party_leaving_a_trip_of_two_asks_no_model_of_booking_before_its_plans(anna):
    trip = TwoToLisbon(
        week=6,
        wishes="David would like an aisle seat, we both want a hotel with a view of the river, "
        "and I would like a morning flight out.",
    )
    script(replies() + planner())
    opening = opened(
        anna,
        trip,
        scoping(
            wish(AISLE, 2, by=[DAVID], items=3),
            wish(VIEW, 3, by=[ANNA, DAVID], items=3),
            wish(MORNING, 1, by=[ANNA], items=3),
        ),
        presenting(option(["1-01a", "2-01a", "3-01a"], "first")),
    )
    created = opening.fact(types.TRIP_CREATED)
    trip_id, ref = created["data"]["trip_id"], created["data"]["trip_reference"]
    leaving = f"David cannot come after all, please take him off {ref}."
    # David's flights are removed with him, and the stay is replaced with Anna alone in one room:
    # the stay is stated whole, so the turn reads the trip first.
    also(
        [presenting(option(["1-01a", "3-01a"], "Anna alone"))],
        ahead=read_then_change(
            leaving,
            ref,
            reason="David cannot come",
            operations=[
                {"remove": {"party": DAVID}},
                {"remove": {"flights": 2}},
                {"replace": {"stay": {"number": 3, "with": trip.stay([ANNA], rooms=1)}}},
            ],
            written_by="Anna",
        ),
    )
    turns = booking_turns_so_far()
    left = exchange(anna, leaving, types.PROPOSAL_READY)

    (change,) = events(types.TRIP_CHANGE_REQUESTED, correlationid=left.posted)
    # The stay held a room each, and left with Anna alone it holds one.
    assert rooms_of(created["data"]["requirements"]) == {1: None, 2: None, 3: 2}
    assert rooms_of(change["data"]["requirements"]) == {1: None, 3: 1}
    (changed,) = of_trip(trip_id, types.TRIP_CHANGED)
    assert changed["causationid"] == change["id"]
    assert of_trip(trip_id, types.TRIP_ACTION_REFUSED) == []  # the proposal is told by now
    check_the_party_left_as_scripted(trip_id, change, changed, turns)


@scripted_only
def booking_turns_so_far() -> list[str]:
    """Booking's model turns on the scripted model's record so far."""
    return booking_turns()


@scripted_only
def check_the_party_left_as_scripted(
    trip_id: int, change: dict, changed: dict, turns: list[str]
) -> None:
    """The change as the scripted answers make it, with no words and no wish withdrawn; code took
    David off the scripted list of wishes, his own wish dropped and the shared one Anna's alone;
    and no model request of Booking before its plan requests: the one request after the change
    is the proposing turn, on the plans of the stay planned again."""
    assert (change["data"]["preferences"], change["data"]["withdrawn_wishes"]) == ("", [])
    assert [(w["id"], w["asked_by"]) for w in changed["data"]["wishes"]] == [
        ("w2", [ANNA]),
        ("w3", [ANNA]),
    ]
    assert booking_turns() == [*turns, "propose"]
    replanned = of_trip(trip_id, types.PLAN_REQUESTED, caused_by=change)
    assert [e["partitionkey"] for e in replanned] == lanes(trip_id, 3)
    assert unanswered() == []


def test_a_reply_reaches_the_socket_as_its_row_holds_it(david):
    text = "Hello, is this chat connected?"
    script(replies() + [on_message(text, reply="Yes, this chat is connected.")])
    with david.socket() as socket:
        said = exchange(david, text)
        seq = said.reply["data"]["seq"]
        frames = {}
        while seq not in frames:
            frame = socket.frame(seconds=30)
            if "seq" in frame:
                frames[frame["seq"]] = frame["text"]
    (row,) = [m for m, _ in messages_of(DAVID_ID) if m["seq"] == seq]
    assert row["direction"] == "outbound"
    assert frames[seq] == row["content"]
    check_the_words_as_scripted(row)


@scripted_only
def check_the_words_as_scripted(row: dict) -> None:
    """The reply's row holds the scripted words."""
    assert row["content"] == "Yes, this chat is connected."
