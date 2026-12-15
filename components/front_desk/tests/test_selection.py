"""The selection of an option, in two of the customer's messages (design 06, Confirming a
Selection), each test counting the `booking.OptionSelectionRequested` events published:

- the nine cases of a selection: a selection proposed and confirmed in the customer's next
  message; both tools in one turn, `propose_selection` first; a held selection, then a turn
  proposing another and confirming; a held selection, then a turn confirming and proposing
  another; a notification told between the restatement and "yes"; a turn on another subject,
  then "yes"; a second "yes"; a "yes" delivered again; a "yes" whose event's time is not later
  than the restatement's `created_at`;
- a restating turn tells each request staged beside the restatement in a line of code's own
  before it, in the order of the calls, and the line of a change tells the tool's notes: the
  items and budgets leaving, the trip reopened, and a part not sent; `propose_selection` of the
  option just confirmed restates nothing, and no answer of a call passing on nothing more is
  an error; after a turn at the limit, a "yes" said again confirms once the selection is
  restated again; a "yes" stored before the restatement confirms nothing, whatever the two
  clocks read;
- beside them: a reference of another customer's proposal, or of no proposal, records nothing;
  "book it" with two live proposals and a question asked stages nothing; the two tools of one
  response run one after another; the restatement's `created_at` is taken again on a rerun; a
  turn at the limit of model requests sends no confirmed selection;
- the restatement: code's text from a read of `TripsView`, each pick under its item's number
  and each limit passed in the words of the proposal's notification, an expired option told
  with its expiry, and a limit of an earlier proposal told as that proposal's notification told
  it, whatever the budgets in force hold by then.
"""

from datetime import UTC, datetime, timedelta

import pytest
import scripted
from agentic_eda.publishing import derived_id
from conftest import ANNA, DAVID, SOURCE, committed_meanwhile, iso
from facts import (
    TRIP_ID,
    everything,
    flights_pick,
    items,
    kinds,
    moved,
    option,
    passed,
    requirements,
    stay_pick,
    suggestion,
    support_ticket_resolved,
    the_picks,
    varied_picks,
)
from front_desk import notifications, selection, turns
from front_desk.customer import PendingSelection
from scripted import call
from travel_agency.events.booking import (
    OptionSelectionRequested,
    ProposalReady,
    ProposalRejectionRequested,
    TripChangeRequested,
    TripRequested,
)
from travel_agency.events.destination import InspirationRequested
from travel_agency.events.support import SupportRequested
from travel_agency.reference import trip_reference
from trips_read import REFERENCE, budget, limit, proposal, trip_read

RECEIVED = "customer.ChatCustomerReceived"
SENT = "customer.ChatFrontDeskSent"
SELECTED = "booking.OptionSelectionRequested"

FIRST = f"{REFERENCE}-1"
OPTION_1 = option(1, the_picks())
OPTION_2 = option(2, varied_picks(), label="Most flexible", rationale="Free cancellation.")
MODEL_WORDS = "Here is the option again: please confirm it."  # never sent where code restates

CLOSING = (
    "Answer yes in your next message to pass this choice on to the booking desk. This choice "
    "is not passed on before then."
)

# Option 1 of the trip's first proposal, as code restates it.
RESTATED_1 = f"""\
Please confirm your choice: option 1 of proposal {FIRST}.

Option 1: Lowest price, 1,490.00 USD.
  The lowest total, with both stays near the river.
  item 1: flights for 620.00 USD: JFK 10 March 08:00 UTC to LIS 10 March 15:00 UTC, nonstop \
(WW401); LIS 17 March 08:00 UTC to JFK 17 March 15:00 UTC, nonstop (WW402)
  item 2: Hotel Alfama, 4 stars, in LIS from 10 March 2027 to 14 March 2027, 1 double room, \
FLEXIBLE (free until the day before), 480.00 USD
  item 3: Casa Baixa, 4 stars, in LIS from 14 March 2027 to 17 March 2027, 1 double room, \
FLEXIBLE (free until the day before), 390.00 USD
    does not meet: a quiet room
  Prices held until 3 February 2027 at 12:00 UTC.

{CLOSING}"""


def propose(rank: int, reference: str = FIRST) -> dict:
    return call("propose_selection", proposal_reference=reference, rank=rank)


CONFIRM = call("confirm_selection")


def a_trip(*options, **read) -> dict:
    """Anna's trip, its first proposal holding the options given (options 1 and 2 by default)."""
    return trip_read(proposals=[proposal(1, options or (OPTION_1, OPTION_2))], **read)


async def turn(
    talking, said: str, id: str, *calls: dict, at: datetime | None = None, runs: int = 1
) -> list:
    """One message of Anna's: the scripted model calls the tools given in one response, then
    answers with `MODEL_WORDS`; with no call, it answers with them at once. A turn run again
    after its commit is refused calls them again, in each of its `runs`. Returns the tools'
    answers, in order, as the model read them."""
    rules = [scripted.answers(*calls, last_contains=[said], times=runs)] if calls else []
    scripted.script(*rules, scripted.says(MODEL_WORDS, times=None))
    await talking.say(ANNA, said, id, at=at)
    await talking.settled()
    assert talking.broker.failed == [] and talking.broker.poisoned == []
    return scripted.tool_answers(scripted.requests()[-1]) if calls else []


def selections(talking) -> list:
    return talking.broker.of_type(SELECTED)


def received(id: str) -> str:
    """The id of the `ChatCustomerReceived` of the customer's message `id`."""
    return derived_id(SOURCE, id, RECEIVED, 0)


async def pending(talking) -> dict | None:
    (customer, _) = await talking.customer(ANNA)
    return customer["pending_selection"]


def held(rank: int, seq: int, number: int = 1) -> dict:
    return {"trip_id": TRIP_ID, "proposal": number, "rank": rank, "restatement_seq": seq}


def last_reply(talking) -> str:
    return talking.messages(ANNA)[-1]["content"]


# --- the nine cases of a selection


async def test_1_a_selection_proposed_and_confirmed_in_the_next_message_sends_one(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())
    (restated,) = await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))

    assert restated == {
        "restated": f"Option 1 of proposal {FIRST} is restated to the customer by code, as this "
        "turn's reply in place of yours. The customer confirms it in the next message, and the "
        "choice is not passed on before then. End the turn with a short reply."
    }
    restatement = talking.messages(ANNA)[1]
    assert (restatement["seq"], restatement["direction"]) == (2, "outbound")
    assert restatement["content"] == RESTATED_1
    (sent,) = talking.broker.of_type(SENT)
    assert sent.data["text"] == RESTATED_1
    assert MODEL_WORDS not in str(talking.messages(ANNA))
    assert await pending(talking) == held(1, 2)
    assert selections(talking) == []

    (answer,) = await turn(talking, "Yes, please.", "chat-2", CONFIRM)

    (selected,) = selections(talking)
    assert selected.data == {"trip_id": TRIP_ID, "customer_id": ANNA, "proposal": 1, "rank": 1}
    assert selected.id == derived_id(SOURCE, received("chat-2"), SELECTED, 0)
    assert "passed_on" in answer
    assert await pending(talking) is None


CHOSEN_1 = f"Passed on to the booking desk: your choice of option 1 of proposal {FIRST}."


async def test_the_next_window_shows_the_restatement_and_the_choice_as_results_of_their_calls(
    talking, trips
):
    """The restatement is the result of the call of `propose_selection`, and code's line of the
    choice the result of the call of `confirm_selection`, each rebuilt from the stored fields:
    no response of the model's holds either text, so the history shows the model calling
    `confirm_selection`, never writing code's line."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    await turn(talking, "Yes, please.", "chat-2", CONFIRM)
    await turn(talking, "Thanks.", "chat-3")

    restatement, chosen = talking.messages(ANNA)[1], talking.messages(ANNA)[3]
    proposed = {"tool": "propose_selection", "arguments": {"proposal_reference": FIRST, "rank": 1}}
    assert restatement["code_parts"] == [{**proposed, "text": RESTATED_1}]
    assert restatement["model_words"] is None
    assert chosen["code_parts"] == [
        {"tool": "confirm_selection", "arguments": {}, "text": CHOSEN_1}
    ]
    assert chosen["model_words"] == MODEL_WORDS
    messages = scripted.requests()[-1]["messages"][1:]  # after the instructions
    shown = [
        (m["role"], m.get("content"), [c["function"]["name"] for c in m.get("tool_calls") or []])
        for m in messages
    ]
    assert shown == [
        ("user", f"Take option 1 of {FIRST}.", []),
        ("assistant", None, ["propose_selection"]),
        ("tool", RESTATED_1, []),
        ("user", "Yes, please.", []),
        ("assistant", None, ["confirm_selection"]),
        ("tool", CHOSEN_1, []),
        ("assistant", MODEL_WORDS, []),
        ("user", "Thanks.", []),
    ]
    assert messages[1]["tool_calls"][0]["function"]["arguments"] == (
        f'{{"proposal_reference":"{FIRST}","rank":1}}'
    )
    assert [m["tool_call_id"] for m in messages if m["role"] == "tool"] == [
        c["id"] for m in messages for c in m.get("tool_calls") or []
    ]


async def test_2_both_tools_in_one_turn_propose_first_send_none(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())
    trips.delay = 0.05  # the read of propose_selection is slow: confirm_selection waits for it
    restated, refused = await turn(
        talking, f"Book option 2 of {FIRST}.", "chat-1", propose(2), CONFIRM
    )

    assert selections(talking) == []
    assert "restated" in restated
    assert refused["error"].startswith("propose_selection was called in this turn")
    assert await pending(talking) == held(2, 2)
    assert last_reply(talking).startswith(
        f"Please confirm your choice: option 2 of proposal {FIRST}."
    )


async def test_3_a_held_selection_then_one_turn_proposing_another_and_confirming_sends_none(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    _, refused = await turn(
        talking, "Rather option 2, yes, book it.", "chat-2", propose(2), CONFIRM
    )

    assert refused["error"].startswith("propose_selection was called in this turn")
    assert selections(talking) == []
    assert await pending(talking) == held(2, 4)
    assert last_reply(talking).startswith(
        f"Please confirm your choice: option 2 of proposal {FIRST}."
    )


async def test_4_a_held_selection_then_one_turn_confirming_and_proposing_another_sends_the_first(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    confirmed, restated = await turn(
        talking, "Yes, and also show me option 2 to book.", "chat-2", CONFIRM, propose(2)
    )

    (selected,) = selections(talking)
    assert (selected.data["proposal"], selected.data["rank"]) == (1, 1)
    assert "passed_on" in confirmed and "restated" in restated
    reply = talking.messages(ANNA)[-1]
    assert reply["seq"] == 4
    assert reply["content"].startswith(
        f"Passed on to the booking desk: your choice of option 1 of proposal {FIRST}.\n\n"
        f"Please confirm your choice: option 2 of proposal {FIRST}."
    )
    assert reply["content"].endswith(CLOSING)
    assert "Nothing is passed on" not in reply["content"]
    assert await pending(talking) == held(2, 4)


async def test_5_a_notification_told_between_the_restatement_and_yes_sends_none(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    await talking.tell(support_ticket_resolved(), id="fact-1", correlation="chat-1")
    await talking.settled()
    assert talking.messages(ANNA)[-1]["seq"] == 3

    (answer,) = await turn(talking, "Yes, please.", "chat-2", CONFIRM)

    assert selections(talking) == []
    assert "propose_selection" in answer["error"]
    assert await pending(talking) == held(1, 2)


async def test_6_a_turn_on_another_subject_then_yes_sends_none(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    await turn(talking, "Is breakfast included?", "chat-2")
    (answer,) = await turn(talking, "Yes, please.", "chat-3", CONFIRM)

    assert selections(talking) == []
    assert "error" in answer
    assert await pending(talking) == held(1, 2)


async def test_7_a_second_yes_sends_none(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    await turn(talking, "Yes, please.", "chat-2", CONFIRM)
    (answer,) = await turn(talking, "Yes, yes.", "chat-3", CONFIRM)

    (selected,) = selections(talking)
    assert selected.id == derived_id(SOURCE, received("chat-2"), SELECTED, 0)
    assert "error" in answer
    assert await pending(talking) is None


async def test_8_a_yes_delivered_again_sends_one_under_one_id(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    await turn(talking, "Yes, please.", "chat-2", CONFIRM)
    requests = len(scripted.requests())

    await talking.say(ANNA, "Yes, please.", "chat-2")  # the chat channel's event again
    await talking.settled()
    (again,) = talking.broker.of_type(RECEIVED)[1:]
    attributes = again.model_dump(exclude={"id", "type", "source", "data"}, exclude_none=True)
    await talking.broker.publish(  # the turn's own event again
        again.type,
        again.source,
        again.data,
        id=again.id,
        attributes={k: str(v) for k, v in attributes.items()},
    )
    await talking.settled()

    (selected,) = selections(talking)
    assert selected.id == derived_id(SOURCE, received("chat-2"), SELECTED, 0)
    assert len(scripted.requests()) == requests
    assert len(talking.messages(ANNA)) == 4


@pytest.mark.parametrize("before", [timedelta(seconds=1), timedelta(0)])
async def test_9_a_yes_whose_time_is_not_later_than_the_restatement_sends_none(
    talking, trips, before
):
    """The restatement's `created_at` is a reading of the tests' clock; the event of "yes" is
    timed by the test: a second before it, or at the same moment."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    restated_at = datetime.fromisoformat(talking.messages(ANNA)[1]["created_at"])

    (answer,) = await turn(talking, "Yes, please.", "chat-2", CONFIRM, at=restated_at - before)

    assert talking.messages(ANNA)[2]["created_at"] == iso(restated_at - before)
    assert selections(talking) == []
    assert "before" in answer["error"]
    assert await pending(talking) == held(1, 2)


async def test_9_a_yes_a_second_after_the_restatement_sends_one(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 2 of {FIRST}.", "chat-1", propose(2))
    restated_at = datetime.fromisoformat(talking.messages(ANNA)[1]["created_at"])

    await turn(talking, "Yes, please.", "chat-2", CONFIRM, at=restated_at + timedelta(seconds=1))

    (selected,) = selections(talking)
    assert selected.data == {"trip_id": TRIP_ID, "customer_id": ANNA, "proposal": 1, "rank": 2}


# --- a restating turn beside the turn's other requests, a turn at the limit, a "yes" stored first

SUPPORT = "support.SupportRequested"


async def test_a_request_staged_beside_a_restatement_is_told_in_a_line_before_it(talking, trips):
    """One message asking two things: the support request leaves, and the reply, code's
    restatement, tells it in a line of code's own before the restatement."""
    trips.add(ANNA, TRIP_ID, a_trip())
    support = call("request_support", summary="A refund", details="The fee of last month.")
    said = f"Ask support for my refund, and take option 1 of {FIRST}."
    await turn(talking, said, "chat-1", support, propose(1))

    assert len(talking.broker.of_type(SUPPORT)) == 1
    assert last_reply(talking) == (
        f'Passed on to the support desk: your request for help ("A refund").\n\n{RESTATED_1}'
    )
    assert await pending(talking) == held(1, 2)


async def test_two_requests_staged_beside_a_restatement_are_told_in_order_a_line_each(
    talking, trips
):
    """The lines stand in the order of the calls, one under the other, then a blank line, then
    the restatement."""
    trips.add(ANNA, TRIP_ID, a_trip())
    support = call("request_support", summary="A refund", details="The fee of last month.")
    ideas = call("request_inspiration", origin="Boston", preferences="Sun.", budget_usd=3000)
    said = f"Ask support for my refund, find me ideas, and take option 1 of {FIRST}."
    await turn(talking, said, "chat-1", support, ideas, propose(1))

    assert last_reply(talking) == (
        'Passed on to the support desk: your request for help ("A refund").\n'
        "Passed on to the destination desk: your request for ideas for a trip from Boston.\n\n"
        f"{RESTATED_1}"
    )


SUGGESTED = suggestion("Stay 3 a day later", "Item 3 a day later.", moved(1, 3))
REOPENS = (
    f"Trip {REFERENCE} was approved: this change reopens it, so you choose an option again once "
    "the new options are proposed."
)


async def test_the_line_of_a_change_tells_the_items_and_budgets_leaving_and_the_trip_reopened(
    talking, trips
):
    """Two `change_trip` calls for an approved trip, the first removing item 2 and with it its
    budget, then the choice of an option: the line of the change quotes the reason of each
    call, and tells what the tool's answers told, the item in the customer's days and the trip
    reopened once."""
    in_force = [budget(items(2), at_most=limit(900))]
    trips.add(ANNA, TRIP_ID, a_trip(status="approved", budgets=in_force))
    removed = call("change_trip", trip=REFERENCE, reason="No first stay.", remove_items=[2])
    worded = call("change_trip", trip=REFERENCE, reason="Quiet.", wishes="A quiet room.")
    said = f"Drop the first stay, a quiet room, and take option 1 of {FIRST}."
    first, second, _ = await turn(talking, said, "chat-1", removed, worded, propose(1))

    assert "items_left" in first and "budgets_left" in first and "approved" in second
    assert last_reply(talking) == (
        f'Passed on to the booking desk: your change of trip {REFERENCE} ("No first stay." and '
        '"Quiet."). Leaving the trip with it: item 2 (a stay in LIS from 10 March 2027 to 14 '
        "March 2027). Dropped with it: the budget on item 2, since no item covered by it is on "
        f"the trip any more. {REOPENS}\n\n{RESTATED_1}"
    )


TAKEN_LINE = (
    f'Passed on to the booking desk: your choice of suggestion "Stay 3 a day later" for trip '
    f"{REFERENCE}."
)


async def test_the_line_of_a_suggestion_taken_on_an_approved_trip_tells_the_trip_reopened(
    talking, trips
):
    choices = proposal(1, (OPTION_1, OPTION_2), suggestions=[SUGGESTED])
    trips.add(ANNA, TRIP_ID, trip_read(status="approved", proposals=[choices]))
    taken = call("take_suggestion", trip_reference=REFERENCE, suggestion=1)
    said = f"The later stay, and take option 1 of {FIRST}."
    answer, _ = await turn(talking, said, "chat-1", taken, propose(1))

    assert "approved" in answer
    assert last_reply(talking) == f"{TAKEN_LINE} {REOPENS}\n\n{RESTATED_1}"


TAKE = call("take_suggestion", trip_reference=REFERENCE, suggestion=1)
QUIET = call("change_trip", trip=REFERENCE, reason="Quiet.", wishes="A quiet room.")
LATER = call("change_trip", trip=REFERENCE, reason="Later.", wishes="Flights after ten.")
TWO_ROOMS = call(
    "change_trip", trip=REFERENCE, reason="Rooms.", set_rooms=[{"item": 2, "rooms": 2}]
)
QUIET_LINE = f'Passed on to the booking desk: your change of trip {REFERENCE} ("Quiet.").'


@pytest.mark.parametrize(
    "calls, line, not_sent",
    [
        ([TAKE, QUIET], TAKEN_LINE, 'your words "A quiet room."'),
        (
            [
                TAKE,
                call(
                    "change_trip",
                    trip=REFERENCE,
                    reason="Two rooms, quiet.",
                    set_rooms=[{"item": 2, "rooms": 2}],
                    wishes="A quiet room.",
                ),
            ],
            TAKEN_LINE,
            'your words "A quiet room." and the changes asked beside the suggestion "Stay 3 a '
            'day later"',
        ),
        # Changes asked beside the suggestion, with no words
        (
            [TAKE, TWO_ROOMS],
            TAKEN_LINE,
            'the changes asked beside the suggestion "Stay 3 a day later"',
        ),
        ([QUIET, TAKE], QUIET_LINE, "your choice of suggestion 1"),
        # The part not sent is carried by a second change of the trip
        (
            [QUIET, TAKE, LATER],
            f'Passed on to the booking desk: your change of trip {REFERENCE} ("Quiet." and '
            '"Later.").',
            "your choice of suggestion 1",
        ),
    ],
    ids=["words", "words and changes", "changes alone", "a suggestion", "a second change after"],
)
async def test_the_line_of_a_change_tells_the_part_not_sent(talking, trips, calls, line, not_sent):
    """A second call for a trip with its change staged in the turn already sends nothing, but a
    second `change_trip` after a change of `change_trip`: the line of the change tells the part
    not sent, as the tool's answer tells the model."""
    choices = proposal(1, (OPTION_1, OPTION_2), suggestions=[SUGGESTED])
    trips.add(ANNA, TRIP_ID, trip_read(proposals=[choices]))
    said = f"Change my trip, and take option 1 of {FIRST}."
    answers = await turn(talking, said, "chat-1", *calls, propose(1))

    assert sum("error" in answer for answer in answers) == 1
    assert len(talking.broker.of_type("booking.TripChangeRequested")) == 1
    assert last_reply(talking) == (
        f"{line} Not sent: {not_sent}, to be said again once the booking desk has answered."
        f"\n\n{RESTATED_1}"
    )


REJECT = call("reject_proposal", proposal_reference=FIRST, reason="Too early.")
REJECTION_LINE = (
    f'Passed on to the booking desk: your rejection of proposal {FIRST} ("Too early.").'
)
BESIDE = f"the changes asked beside the rejection of proposal {FIRST}"


@pytest.mark.parametrize(
    "calls, line",
    [
        (
            [LATER, REJECT],
            f'Passed on to the booking desk: your change of trip {REFERENCE} ("Later.").',
        ),
        (
            [REJECT, LATER],
            f'{REJECTION_LINE} Not sent: your words "Flights after ten.", to be said again once '
            "the booking desk has answered.",
        ),
        (
            [REJECT, TWO_ROOMS],
            f"{REJECTION_LINE} Not sent: {BESIDE}, to be said again once the booking desk has "
            "answered.",
        ),
        (
            [
                REJECT,
                call(
                    "change_trip",
                    trip=REFERENCE,
                    reason="Two rooms, quiet.",
                    set_rooms=[{"item": 2, "rooms": 2}],
                    wishes="A quiet room.",
                ),
            ],
            f'{REJECTION_LINE} Not sent: your words "A quiet room." and {BESIDE}, to be said '
            "again once the booking desk has answered.",
        ),
        (
            [REJECT, TAKE],
            f"{REJECTION_LINE} Not sent: your choice of suggestion 1, to be said again once the "
            "booking desk has answered.",
        ),
    ],
    ids=["a rejection after", "words after", "changes after", "both after", "a suggestion after"],
)
async def test_the_line_of_a_rejection_tells_the_part_of_a_change_not_sent(
    talking, trips, calls, line
):
    """The second of a rejection and a change of one trip stages nothing. A change refused after
    a rejection is told on the rejection's line, the part not sent to be said again; a rejection
    refused after a change needs no word, since the change brings new options."""
    choices = proposal(1, (OPTION_1, OPTION_2), suggestions=[SUGGESTED])
    trips.add(ANNA, TRIP_ID, trip_read(proposals=[choices]))
    said = f"Not these, flights after ten, and take option 1 of {FIRST}."
    _, refused, _ = await turn(talking, said, "chat-1", *calls, propose(1))

    assert "error" in refused
    assert last_reply(talking) == f"{line}\n\n{RESTATED_1}"


async def test_no_answer_of_a_confirm_then_a_propose_of_that_option_is_an_error(talking, trips):
    """The prompt reads an answer under "error" as nothing passed on: after `confirm_selection`,
    `propose_selection` of the option confirmed answers under another key, and so does a second
    `confirm_selection`."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    answers = await turn(talking, "Yes, please.", "chat-2", CONFIRM, propose(1), CONFIRM)

    assert [list(answer) for answer in answers] == [
        ["passed_on"],
        ["passed_on_already"],
        ["passed_on_already"],
    ]
    assert len(selections(talking)) == 1


async def test_a_turn_confirming_then_proposing_the_option_confirmed_restates_nothing(
    talking, trips
):
    """The model answers "yes" with `confirm_selection` and then `propose_selection` of the
    option just confirmed: the selection leaves once, nothing is restated, so no second "yes" is
    asked for, and a second "yes" sends nothing."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    confirmed, again = await turn(talking, "Yes, please.", "chat-2", CONFIRM, propose(1))

    assert "passed_on" in confirmed
    assert again == {
        "passed_on_already": f"Option 1 of proposal {FIRST} is passed on to the booking desk in "
        "this turn already, so it is not restated."
    }
    assert "error" not in again
    assert last_reply(talking) == (
        f"Passed on to the booking desk: your choice of option 1 of proposal {FIRST}.\n\n"
        f"{MODEL_WORDS}"
    )
    assert await pending(talking) is None

    (answer,) = await turn(talking, "Yes.", "chat-3", CONFIRM)

    assert "error" in answer
    (selected,) = selections(talking)
    assert selected.id == derived_id(SOURCE, received("chat-2"), SELECTED, 0)


async def test_a_turn_confirming_then_proposing_the_same_rank_of_another_proposal_restates_it(
    talking, trips
):
    """Only the option just confirmed is not restated: option 1 of another proposal is."""
    two = trip_read(proposals=[proposal(1, (OPTION_1, OPTION_2)), proposal(2, (OPTION_1,))])
    trips.add(ANNA, TRIP_ID, two)
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    second = propose(1, f"{REFERENCE}-2")
    confirmed, restated = await turn(talking, "Yes, and that of -2.", "chat-2", CONFIRM, second)

    assert "passed_on" in confirmed and "restated" in restated
    assert last_reply(talking).startswith(
        f"Passed on to the booking desk: your choice of option 1 of proposal {FIRST}.\n\n"
        f"Please confirm your choice: option 1 of proposal {REFERENCE}-2."
    )
    assert await pending(talking) == held(1, 4, number=2)


async def test_after_a_turn_at_the_limit_a_yes_said_again_confirms_once_restated_again(
    talking, trips
):
    """The turn of "yes" reaches the limit: the pending selection is kept, and code's sentence
    is then the last message sent. The "yes" said again is refused by the second condition, the
    tool's message tells the model to restate, and the "yes" answering the new restatement
    sends one selection."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    scripted.script(scripted.answers(call("lookup_agency_faq", topic="fees"), times=None))
    await talking.say(ANNA, "Yes, please.", "chat-2")
    await talking.settled()
    assert last_reply(talking) == turns.AT_THE_LIMIT
    assert await pending(talking) == held(1, 2)

    scripted.script(
        scripted.answers(CONFIRM, last_contains=["Yes, again."]),
        scripted.answers(propose(1), last_contains=["Restate option 1 of proposal"]),
        scripted.says(MODEL_WORDS, times=None),
    )
    await talking.say(ANNA, "Yes, again.", "chat-3")
    await talking.settled()

    (refused,) = scripted.tool_answers(scripted.requests()[1])
    assert refused["error"].endswith(
        f"Restate option 1 of proposal {FIRST} with propose_selection, for the customer to "
        "confirm it in the next message."
    )
    assert selections(talking) == []
    assert last_reply(talking) == RESTATED_1
    assert await pending(talking) == held(1, 6)

    await turn(talking, "Yes, please.", "chat-4", CONFIRM)

    (selected,) = selections(talking)
    assert selected.id == derived_id(SOURCE, received("chat-4"), SELECTED, 0)


async def test_a_yes_stored_before_the_restatement_confirms_nothing_whatever_the_clocks(
    talking, trips
):
    """Design 06's case of "take option 1" and "yes" stored before the first is handled, with
    the chat channel's clock 30 seconds ahead of the Front Desk's: the "yes" was sent after the
    restatement was saved by the two clocks, and was stored before it, so it confirms nothing."""
    trips.add(ANNA, TRIP_ID, a_trip())
    scripted.script(
        scripted.answers(propose(1), last_contains=["Take option 1"]),
        scripted.answers(CONFIRM, last_contains=["Yes, please."]),
        scripted.says(MODEL_WORDS, times=None),
    )
    ahead = talking.clock.now() + timedelta(seconds=30)
    await talking.say(ANNA, f"Take option 1 of {FIRST}.", "chat-1", at=ahead)
    await talking.say(ANNA, "Yes, please.", "chat-2", at=ahead + timedelta(seconds=1))
    await talking.settled()

    messages = talking.messages(ANNA)
    assert [(m["seq"], m["direction"]) for m in messages] == [
        (1, "inbound"),
        (2, "inbound"),
        (3, "outbound"),
        (4, "outbound"),
    ]
    assert messages[1]["created_at"] > messages[2]["created_at"]  # the "yes" is later by time
    (refused,) = scripted.tool_answers(scripted.requests()[-1])
    assert "before" in refused["error"]
    assert selections(talking) == []
    assert await pending(talking) == held(1, 3)


def test_a_message_stored_before_the_restatement_confirms_nothing():
    """The fourth condition's comparison of `seq`: the turn's own message stored before the
    restatement confirms nothing, whatever its time; stored after it, the times decide."""
    pending_one = PendingSelection(trip_id=TRIP_ID, proposal=1, rank=1, restatement_seq=3)
    last_sent = {"seq": 3, "created_at": "2027-02-01T09:30:00Z"}
    later = datetime(2027, 2, 1, 9, 31, tzinfo=UTC)

    assert "before" in selection.refusal(pending_one, False, last_sent, later, seq=2)
    assert selection.refusal(pending_one, False, last_sent, later, seq=4) is None


KINDS_TOLD = [
    (
        OptionSelectionRequested(trip_id=TRIP_ID, customer_id=ANNA, proposal=1, rank=2),
        f"Passed on to the booking desk: your choice of option 2 of proposal {FIRST}.",
    ),
    (
        ProposalRejectionRequested(trip_id=TRIP_ID, customer_id=ANNA, proposal=1, reason="Early."),
        f'Passed on to the booking desk: your rejection of proposal {FIRST} ("Early.").',
    ),
    (
        TripChangeRequested(
            trip_id=TRIP_ID,
            customer_id=ANNA,
            requirements=requirements(),
            requirements_revision=1,
            preferences="",
            withdrawn_wishes=[],
            reason="Two more nights.",
        ),
        f'Passed on to the booking desk: your change of trip {REFERENCE} ("Two more nights.").',
    ),
    (
        TripRequested(
            **requirements().model_dump(), conversation_id="c", customer_id=ANNA, preferences=""
        ),
        "Passed on to the booking desk: your request for a new trip.",
    ),
    (
        SupportRequested(ticket_id="t", customer_id=ANNA, summary="A refund.", details="The fee."),
        'Passed on to the support desk: your request for help ("A refund.").',
    ),
    (
        InspirationRequested(
            conversation_id="c",
            customer_id=ANNA,
            origin="Boston",
            preferences="Sun.",
            budget_usd=3000,
        ),
        "Passed on to the destination desk: your request for ideas for a trip from Boston.",
    ),
]


@pytest.mark.parametrize("request_staged, line", KINDS_TOLD)
def test_each_kind_of_request_staged_beside_a_restatement_is_told_in_its_own_words(
    request_staged, line
):
    assert turns.passed_on(request_staged) == line


def test_every_kind_of_request_produced_by_the_front_desk_has_a_line():
    """The requests declared by the app's activator, its own chat events and `Nothing` left
    out, are the kinds told by code."""
    from agentic_eda.contracts import Nothing
    from front_desk import app as served
    from travel_agency.events.customer import ChatCustomerReceived, ChatFrontDeskSent

    own = {ChatCustomerReceived, ChatFrontDeskSent, Nothing}
    requests = set(served.activator._produced) - own
    assert requests == {type(request) for request, _ in KINDS_TOLD}


# --- beside them


async def test_a_reference_of_another_customers_proposal_returns_a_tool_message_and_records_nothing(
    talking, trips
):
    davids = 5120
    trips.add(DAVID, davids, a_trip(trip_id=davids, customer_id=DAVID))
    named = f"{trip_reference(davids)}-1"
    (answer,) = await turn(talking, f"Take option 1 of {named}.", "chat-1", propose(1, named))

    assert answer == {"error": f"No proposal of this customer has the reference {named}."}
    assert await pending(talking) is None
    assert last_reply(talking) == MODEL_WORDS
    assert selections(talking) == []


@pytest.mark.parametrize(
    "named,rank,error",
    [
        (f"{REFERENCE}-3", 1, f"No proposal of this customer has the reference {REFERENCE}-3."),
        (
            f"{REFERENCE}-1",
            3,
            f"Proposal {REFERENCE}-1 has no option 3: its options are 1 and 2.",
        ),
        ("option two", 1, "'option two' is no proposal reference."),
    ],
)
async def test_a_reference_of_no_proposal_or_a_rank_of_no_option_records_nothing(
    talking, trips, named, rank, error
):
    trips.add(ANNA, TRIP_ID, a_trip())
    (answer,) = await turn(talking, "Take that one.", "chat-1", propose(rank, named))

    assert answer["error"].startswith(error)
    assert await pending(talking) is None
    assert last_reply(talking) == MODEL_WORDS


async def test_book_it_with_two_live_proposals_and_a_question_asked_stages_nothing(talking, trips):
    """Scenario 2: the scripted model reads the customer's trips and asks which one is meant."""
    other = 5120
    trips.add(ANNA, TRIP_ID, a_trip())
    trips.add(ANNA, other, a_trip(trip_id=other))
    question = f"Which one do you mean: {FIRST} or {trip_reference(other)}-1?"
    scripted.script(
        scripted.answers(call("list_customer_trips"), last_contains=["Book it."]),
        scripted.says(question),
    )
    await talking.say(ANNA, "Book it.", "chat-1")
    await talking.settled()

    assert last_reply(talking) == question
    assert await pending(talking) is None
    assert talking.answered(received("chat-1"))[1:] == []
    assert selections(talking) == []


def test_the_two_tools_run_alone_each_and_in_the_order_of_their_calls():
    """A tool declared `sequential` waits for the calls before it, runs alone,
    and the calls after it start once it ends."""
    from front_desk.agent import tools

    assert tools.tools["propose_selection"].sequential
    assert tools.tools["confirm_selection"].sequential


async def test_a_turn_calling_propose_selection_confirms_nothing_though_the_call_fails(
    talking, trips
):
    """The third condition reads the call, and not its result: a held selection is not confirmed
    by a turn whose `propose_selection` named no proposal."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    missing, refused = await turn(
        talking,
        "Yes, or option 1 of the third one.",
        "chat-2",
        propose(1, f"{REFERENCE}-3"),
        CONFIRM,
    )

    assert "error" in missing
    assert refused == {
        "error": "propose_selection was called in this turn, so nothing was passed on: a "
        "selection is confirmed in the message after its restatement."
    }
    assert selections(talking) == []
    assert await pending(talking) == held(1, 2)


async def test_the_restatements_created_at_is_taken_again_on_a_rerun(talking, trips, monkeypatch):
    trips.add(ANNA, TRIP_ID, a_trip())

    async def notification_told():
        await talking.store_message(
            ANNA,
            created_at=iso(talking.clock.now()),
            channel="chat",
            direction="outbound",
            content="Support answered your request.",
            correlation_id="flow-of-a-ticket",
        )

    refused = committed_meanwhile(
        monkeypatch, talking.journal, received("chat-1"), notification_told
    )
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1), runs=2)

    assert refused == [received("chat-1")]
    told, restatement = talking.messages(ANNA)[1:]
    assert (told["seq"], restatement["seq"]) == (2, 3)
    assert restatement["content"] == RESTATED_1
    assert restatement["created_at"] > told["created_at"]
    assert await pending(talking) == held(1, 3)

    await turn(talking, "Yes, please.", "chat-2", CONFIRM)
    assert len(selections(talking)) == 1


async def test_a_confirming_turn_run_again_sends_once_under_the_id_of_its_turn(
    talking, trips, monkeypatch
):
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))

    async def customer_committed():
        customers = talking.journal.state_store
        customer, version = await customers.load(ANNA)
        await customers.commit(ANNA, customer, version, "another-activation")

    refused = committed_meanwhile(
        monkeypatch, talking.journal, received("chat-2"), customer_committed
    )
    await turn(talking, "Yes, please.", "chat-2", CONFIRM, runs=2)

    assert refused == [received("chat-2")]
    (selected,) = selections(talking)
    assert selected.id == derived_id(SOURCE, received("chat-2"), SELECTED, 0)


async def test_a_notification_committed_during_the_confirming_turn_voids_it_on_the_rerun(
    talking, trips, monkeypatch
):
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))

    async def notification_told():
        await talking.store_message(
            ANNA,
            created_at=iso(talking.clock.now()),
            channel="chat",
            direction="outbound",
            content="Support answered your request.",
            correlation_id="flow-of-a-ticket",
        )

    refused = committed_meanwhile(
        monkeypatch, talking.journal, received("chat-2"), notification_told
    )
    await turn(talking, "Yes, please.", "chat-2", CONFIRM, runs=2)

    assert refused == [received("chat-2")]
    assert len(scripted.requests()) == 4  # two runs, each calling the tool and then replying
    assert selections(talking) == []
    assert await pending(talking) == held(1, 2)


async def test_confirm_selection_called_twice_in_one_turn_sends_one(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    confirmed, again = await turn(talking, "Yes, please.", "chat-2", CONFIRM, CONFIRM)

    assert "passed_on" in confirmed
    assert again == {
        "passed_on_already": "The selection is passed on in this turn already: nothing more was."
    }
    assert "error" not in again
    assert len(selections(talking)) == 1


async def test_a_confirming_turn_at_the_limit_sends_nothing_and_keeps_the_selection(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))
    scripted.script(scripted.answers(CONFIRM, times=None))
    await talking.say(ANNA, "Yes, please.", "chat-2")
    await talking.settled()

    assert len(scripted.requests()) == 10
    assert selections(talking) == []
    assert await pending(talking) == held(1, 2)
    assert talking.broker.failed == []


async def test_a_reply_after_a_restatement_is_not_checked_since_code_writes_it(talking, trips):
    """The model's words claim a selection recorded; code's restatement is the reply, so the
    words are never sent, and the turn asks no second reply of the model."""
    trips.add(ANNA, TRIP_ID, a_trip())
    scripted.script(
        scripted.answers(propose(1), last_contains=["Take option 1"]),
        scripted.says("I have recorded your selection of option 1.", times=None),
    )
    await talking.say(ANNA, f"Take option 1 of {FIRST}.", "chat-1")
    await talking.settled()

    assert len(scripted.requests()) == 2
    assert last_reply(talking) == RESTATED_1


async def test_a_confirmation_refused_with_nothing_held_stages_nothing_and_tells_no_line(
    talking, trips
):
    """`confirm_selection` sends nothing with no selection held: no line of code tells a
    choice, and the model's words are sent as written, read by no code."""
    trips.add(ANNA, TRIP_ID, a_trip())
    scripted.script(
        scripted.answers(CONFIRM, last_contains=["Yes, book it."]),
        scripted.says("Which option would you like?", last_contains=['"error"']),
    )
    await talking.say(ANNA, "Yes, book it.", "chat-1")
    await talking.settled()

    assert len(scripted.requests()) == 2
    assert last_reply(talking) == "Which option would you like?"
    assert selections(talking) == []


async def test_propose_selection_reads_the_trip_without_its_plans(talking, trips):
    """What planning found is never an option; the restatement reads a proposal's."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))

    assert trips.calls == [("get_trip", ANNA, TRIP_ID, False)]


# --- the restatement

AT = datetime(2027, 2, 1, 9, 30, tzinfo=UTC)


def told_lines(*options) -> list[str]:
    """The lines of the proposal's notification."""
    fact = ProposalReady(
        trip_id=TRIP_ID,
        customer_id=ANNA,
        proposal=1,
        proposal_reference=FIRST,
        requirements_revision=1,
        itineraries=list(options),
        suggestions=[],
    )
    return notifications.told(fact).splitlines()


def test_the_restatement_tells_each_pick_under_its_items_number_as_the_notification_does():
    text = selection.restatement(FIRST, OPTION_2, AT)

    option_lines = told_lines(OPTION_1, OPTION_2)[-len(notifications.option_lines(OPTION_2)) :]
    assert option_lines[0].startswith("Option 2: Most flexible")
    assert "\n".join(option_lines) in text
    for pick in OPTION_2.picks:
        assert f"  item {pick.item}: " in text


@pytest.mark.parametrize(
    "covers,words",
    [
        (everything(), "the whole trip"),
        (kinds("flights"), "the flights"),
        (kinds("stay"), "the stays"),
        (kinds("stay", "flights"), "the flights and the stays"),
        (kinds("stay", "stay"), "the stays"),
        (items(3), "item 3"),
        (items(3, 2, 3), "items 2 and 3"),
        (items(2, 3), "items 2 and 3"),
        (items(5), "item 5"),
    ],
)
def test_the_restatement_names_a_limits_budget_by_coverage_words(covers, words):
    chosen = option(1, the_picks(), broken=[passed(covers, 1400, 90)])
    text = selection.restatement(FIRST, chosen, AT)

    line = f"  Over the soft highest total of 1,400.00 USD on {words}, by 90.00 USD."
    assert line in text.splitlines()
    assert line in told_lines(chosen)


def expired(pick, until: datetime):
    """The pick with every offer valid until `until`."""
    fare = pick.fare
    if fare.kind == "flights":
        tickets = [
            t.model_copy(update={"offer": t.offer.model_copy(update={"valid_until": until})})
            for t in fare.tickets
        ]
        fare = fare.model_copy(update={"tickets": tickets})
    else:
        fare = fare.model_copy(
            update={"offer": fare.offer.model_copy(update={"valid_until": until})}
        )
    return pick.model_copy(update={"fare": fare})


def test_an_expired_option_is_restated_with_its_expiry():
    until = datetime(2027, 1, 31, 12, 0, tzinfo=UTC)
    chosen = option(1, [expired(pick, until) for pick in the_picks()])
    text = selection.restatement(FIRST, chosen, AT)

    assert "  Prices held until 31 January 2027 at 12:00 UTC." in text.splitlines()
    assert (
        "Its prices were held until 31 January 2027 at 12:00 UTC, and that time has passed: the "
        "booking desk refuses this option as it stands, and its answer tells you what follows."
    ) in text.splitlines()
    assert text.endswith(CLOSING)


def test_an_option_held_past_the_time_given_tells_no_expiry():
    text = selection.restatement(FIRST, OPTION_1, AT)

    assert "has passed" not in text
    assert text == RESTATED_1


def test_an_option_expiring_at_the_time_given_is_expired():
    until = AT
    chosen = option(1, [flights_pick(), expired(stay_pick(2, 10, 14, "Hotel Alfama", 480), until)])
    text = selection.restatement(FIRST, chosen, AT)

    assert "that time has passed" in text


async def test_an_earlier_proposals_limit_is_restated_as_its_notification_told_it(talking, trips):
    """Proposal 1 passed the limit on the stays. Then the budget for everything was changed and
    the budget on the stays left with a removal: the budgets in force hold the whole trip's
    alone, with other amounts, and a later proposal answers that revision. Option 1 of
    proposal 1 is restated with the sentence of its notification, word for word."""
    first = option(1, the_picks(), broken=[passed(kinds("stay"), 800, 70)])
    later = option(1, the_picks()[:2], label="After the change")
    read = trip_read(
        budgets=[budget(everything(), at_most=limit(5000))],
        proposals=[proposal(1, [first], revision=1), proposal(2, [later], revision=3)],
        revision=3,
    )
    trips.add(ANNA, TRIP_ID, read)
    await turn(talking, f"Take option 1 of {FIRST}.", "chat-1", propose(1))

    sentence = "  Over the soft highest total of 800.00 USD on the stays, by 70.00 USD."
    assert sentence in told_lines(first)
    restated = last_reply(talking)
    assert sentence in restated.splitlines()
    assert "5,000.00" not in restated
    assert "\n".join(notifications.option_lines(first)) in restated
