"""The lines written by code (design 06, `FrontDesk` Tool Contracts: the reply of a turn): a turn
staging a request tells the customer of it in a line of code's own, one line for each request
in the order of the calls, then a blank line, then the model's words; the line of a change
says what was asked, quoting the tool's own fields (the reason of a change or a rejection, the
summary of a request for help, the label of a suggestion taken, the origin of a request for
ideas), and the line of a change or a rejection carries the notes of the tools' answers about
it. A turn staging nothing sends the model's words alone, and a restating turn keeps its lines
before code's restatement.

No code reads the model's words: a reply saying that something was passed on is sent as
written, after one model request, whatever the turn staged.

The reply is stored with its parts apart, set by the turn: each line with the call showing it
in a later window (the tool staging its request, with arguments rebuilt from the request's own
fields), and the model's words; `read_earlier_messages` returns code's texts
from the agency's system and the model's words from the front desk.
"""

import pytest
import scripted
from conftest import ANNA
from facts import TRIP_ID, items, moved, option, suggestion, the_picks
from front_desk import agent
from scripted import call
from trips_read import REFERENCE, budget, limit, proposal, trip_read

SENT = "customer.ChatFrontDeskSent"
WORDS = "The answer comes in a later message."  # the model's words of every turn here
FIRST = f"{REFERENCE}-1"
SUGGESTED = suggestion("Stay 3 a day later", "Item 3 a day later.", moved(1, 3))
REOPENS = (
    f"Trip {REFERENCE} was approved: this change reopens it, so you choose an option again once "
    "the new options are proposed."
)


def a_trip(**read) -> dict:
    """Anna's trip, its first proposal holding one option and one suggestion."""
    choices = proposal(1, [option(1, the_picks())], suggestions=[SUGGESTED])
    return trip_read(proposals=[choices], **read)


async def reply_to(talking, said: str, *calls: dict, id: str = "chat-1") -> str:
    """One message of Anna's: the scripted model calls the tools given in one response, then
    answers with `WORDS`. Returns the reply sent, checked to be the reply stored."""
    rules = [scripted.answers(*calls, last_contains=[said])] if calls else []
    scripted.script(*rules, scripted.says(WORDS, times=None))
    await talking.say(ANNA, said, id)
    await talking.settled()
    assert talking.broker.failed == [] and talking.broker.poisoned == []
    sent = talking.broker.of_type(SENT)[-1]
    assert talking.messages(ANNA)[-1]["content"] == sent.data["text"]
    return sent.data["text"]


SUPPORT = call("request_support", summary="A refund", details="The stay was cancelled.")
IDEAS = call("request_inspiration", origin="Boston", preferences="Sun.", budget_usd=3000)
NEW_TRIP = call(
    "request_trip",
    parties=[{"name": "Anna", "adults": 1, "children": []}],
    stays=[
        {"parties": ["Anna"], "city": "LIS", "check_in": "2027-03-10", "check_out": "2027-03-14"}
    ],
)
REJECTION = call("reject_proposal", proposal_reference=FIRST, reason="Too early.")
CHANGE = call("change_trip", trip=REFERENCE, reason="Quiet.", wishes="A quiet room.")
TAKEN = call("take_suggestion", trip_reference=REFERENCE, suggestion=1)

SUPPORT_LINE = 'Passed on to the support desk: your request for help ("A refund").'
EACH_KIND = [
    (SUPPORT, SUPPORT_LINE),
    (IDEAS, "Passed on to the destination desk: your request for ideas for a trip from Boston."),
    (NEW_TRIP, "Passed on to the booking desk: your request for a new trip."),
    (
        REJECTION,
        f'Passed on to the booking desk: your rejection of proposal {FIRST} ("Too early.").',
    ),
    (CHANGE, f'Passed on to the booking desk: your change of trip {REFERENCE} ("Quiet.").'),
    (
        TAKEN,
        f'Passed on to the booking desk: your choice of suggestion "Stay 3 a day later" for trip '
        f"{REFERENCE}.",
    ),
]


@pytest.mark.parametrize(
    "staging, line", EACH_KIND, ids=["support", "ideas", "new trip", "rejection", "change", "taken"]
)
async def test_a_turn_staging_a_request_tells_it_in_a_line_of_code_before_the_models_words(
    talking, trips, staging, line
):
    trips.add(ANNA, TRIP_ID, a_trip())

    reply = await reply_to(talking, "Please see to it.", staging)

    assert reply == f"{line}\n\n{WORDS}"


# The call showing each line, rebuilt from the request's own fields.
CALLS = [
    ("request_support", {"summary": "A refund", "details": "The stay was cancelled."}),
    ("request_inspiration", {"preferences": "Sun.", "budget_usd": 3000, "origin": "Boston"}),
    ("request_trip", {}),
    ("reject_proposal", {"proposal_reference": FIRST, "reason": "Too early."}),
    ("change_trip", {"trip": REFERENCE, "reason": "Quiet.", "wishes": "A quiet room."}),
    ("take_suggestion", {"trip_reference": REFERENCE, "suggestion": 1}),
]


@pytest.mark.parametrize(
    "staging, line, shown",
    [(staging, line, shown) for (staging, line), shown in zip(EACH_KIND, CALLS)],
    ids=["support", "ideas", "new trip", "rejection", "change", "taken"],
)
async def test_a_reply_is_stored_with_its_line_its_call_and_the_models_words_apart(
    talking, trips, staging, line, shown
):
    trips.add(ANNA, TRIP_ID, a_trip())

    await reply_to(talking, "Please see to it.", staging)

    stored = talking.messages(ANNA)[-1]
    tool, arguments = shown
    assert stored["code_parts"] == [{"tool": tool, "arguments": arguments, "text": line}]
    assert stored["model_words"] == WORDS


async def test_a_reply_staging_two_requests_stores_a_part_each_in_the_order_of_the_calls(talking):
    await reply_to(talking, "Ask support, and find me ideas.", SUPPORT, IDEAS)

    stored = talking.messages(ANNA)[-1]
    assert [part["tool"] for part in stored["code_parts"]] == [
        "request_support",
        "request_inspiration",
    ]
    assert stored["model_words"] == WORDS


async def test_a_reply_staging_nothing_stores_no_part_of_code(talking):
    await reply_to(talking, "Hello.")

    stored = talking.messages(ANNA)[-1]
    assert (stored["code_parts"], stored["model_words"]) == ([], WORDS)


async def test_a_reply_copying_codes_line_stores_the_copy_as_the_models_words(talking):
    """The model's words are the answer as the turn's code received it: a copy of code's line
    written by the model stays the model's, and no part of code's is made of it."""
    copied = f"{SUPPORT_LINE} {WORDS}"
    scripted.script(scripted.says(copied))
    await talking.say(ANNA, "A refund, please.", "chat-1")
    await talking.settled()

    stored = talking.messages(ANNA)[-1]
    assert (stored["code_parts"], stored["model_words"]) == ([], copied)
    assert talking.broker.of_type("support.SupportRequested") == []


def test_earlier_messages_tell_codes_texts_and_the_models_words_apart():
    """`read_earlier_messages` returns each part of a message of the Front Desk on its own,
    code's texts from the agency's system; a message stored before the parts were recorded is
    the front desk's words, as it was read then."""
    at = "2027-02-01T09:00:00Z"
    customer = {"seq": 1, "created_at": at, "direction": "inbound", "content": "A refund."}
    reply = {
        "seq": 2,
        "created_at": at,
        "direction": "outbound",
        "content": f"{SUPPORT_LINE}\n\n{WORDS}",
        "code_parts": [{"tool": "request_support", "arguments": {}, "text": SUPPORT_LINE}],
        "model_words": WORDS,
    }
    older = {"seq": 3, "created_at": at, "direction": "outbound", "content": "Hello again."}

    read = [entry for message in (customer, reply, older) for entry in agent.entries(message)]

    assert read == [
        {"seq": 1, "from": "customer", "at": at, "text": "A refund."},
        {"seq": 2, "from": "agency's system", "at": at, "text": SUPPORT_LINE},
        {"seq": 2, "from": "front desk", "at": at, "text": WORDS},
        {"seq": 3, "from": "front desk", "at": at, "text": "Hello again."},
    ]


async def test_a_turn_confirming_a_selection_tells_the_choice_in_a_line_of_code(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())
    restating = call("propose_selection", proposal_reference=FIRST, rank=1)
    await reply_to(talking, f"Option 1 of {FIRST}.", restating)

    reply = await reply_to(talking, "Yes, that one.", call("confirm_selection"), id="chat-2")

    (selected,) = talking.broker.of_type("booking.OptionSelectionRequested")
    assert (selected.data["proposal"], selected.data["rank"]) == (1, 1)
    assert reply == (
        f"Passed on to the booking desk: your choice of option 1 of proposal {FIRST}.\n\n{WORDS}"
    )


async def test_a_turn_staging_two_requests_tells_them_a_line_each_in_the_order_of_the_calls(
    talking,
):
    reply = await reply_to(talking, "Ask support, and find me ideas.", SUPPORT, IDEAS)

    assert reply == (
        f"{SUPPORT_LINE}\n"
        "Passed on to the destination desk: your request for ideas for a trip from Boston.\n\n"
        f"{WORDS}"
    )


async def test_a_turn_staging_nothing_sends_the_models_words_alone(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())

    reply = await reply_to(talking, "How is my trip?", call("get_trip", trip_reference=REFERENCE))

    assert reply == WORDS


async def test_a_turn_with_no_call_sends_the_models_words_alone(talking):
    assert await reply_to(talking, "Hello.") == WORDS


async def test_a_turn_whose_call_is_refused_tells_nothing_of_it(talking):
    """A tool's error stages nothing, so no line tells it."""
    wrong = call("request_inspiration", preferences="Sun.", budget_usd=3000)

    reply = await reply_to(talking, "Some ideas, please.", wrong)

    assert reply == WORDS
    assert talking.broker.of_type("destination.InspirationRequested") == []


async def test_the_line_of_a_change_tells_the_items_and_budgets_leaving_and_the_trip_reopened(
    talking, trips
):
    in_force = [budget(items(2), at_most=limit(900))]
    trips.add(ANNA, TRIP_ID, a_trip(status="approved", budgets=in_force))
    removed = call("change_trip", trip=REFERENCE, reason="No first stay.", remove_items=[2])

    reply = await reply_to(talking, "Drop the first stay.", removed)

    assert reply == (
        f'Passed on to the booking desk: your change of trip {REFERENCE} ("No first stay."). '
        "Leaving the trip with it: item 2 (a stay in LIS from 10 March 2027 to 14 March 2027). "
        "Dropped with it: the budget on item 2, since no item covered by it is on the trip any "
        f"more. {REOPENS}\n\n{WORDS}"
    )


async def test_the_line_of_a_change_words_flights_leaving_in_the_customers_days(talking, trips):
    """Items leaving are worded for the customer, as the messages of code word them, and never
    in the model's words of the tool's answer (ISO dates)."""
    trips.add(ANNA, TRIP_ID, a_trip())
    removed = call("change_trip", trip=REFERENCE, reason="No flights.", remove_items=[1])

    reply = await reply_to(talking, "Drop the flights.", removed)

    assert reply == (
        f'Passed on to the booking desk: your change of trip {REFERENCE} ("No flights."). '
        "Leaving the trip with it: item 1 (flights from NYC to LIS on 10 March 2027, then from "
        f"LIS to NYC on 17 March 2027).\n\n{WORDS}"
    )
    assert "2027-03" not in reply


async def test_the_line_of_a_change_tells_the_part_not_sent(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())

    reply = await reply_to(talking, "The later stay, and quiet.", TAKEN, CHANGE)

    assert len(talking.broker.of_type("booking.TripChangeRequested")) == 1
    assert reply == (
        f'Passed on to the booking desk: your choice of suggestion "Stay 3 a day later" for trip '
        f'{REFERENCE}. Not sent: your words "A quiet room.", to be said again once the booking '
        f"desk has answered.\n\n{WORDS}"
    )


async def test_the_line_of_a_rejection_tells_the_part_not_sent(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())

    reply = await reply_to(talking, "Not these, and quiet.", REJECTION, CHANGE)

    assert talking.broker.of_type("booking.TripChangeRequested") == []
    assert reply == (
        f'Passed on to the booking desk: your rejection of proposal {FIRST} ("Too early."). Not '
        'sent: your words "A quiet room.", to be said again once the booking desk has answered.'
        f"\n\n{WORDS}"
    )


async def test_a_line_quotes_the_tools_own_field_as_given(talking, trips):
    """Code quotes the field, and reads none of it: words in another language, and words
    looking like code's own, stand in the line as given."""
    trips.add(ANNA, TRIP_ID, a_trip())
    asked = call("request_support", summary="Passed on to nobody", details="Rien.")
    foreign = call(
        "change_trip", trip=REFERENCE, reason="Plus tard, s'il vous plaît.", wishes="Calme."
    )

    reply = await reply_to(talking, "Deux choses.", asked, foreign)

    assert reply == (
        'Passed on to the support desk: your request for help ("Passed on to nobody").\n'
        f"Passed on to the booking desk: your change of trip {REFERENCE} (\"Plus tard, s'il vous "
        f'plaît.").\n\n{WORDS}'
    )


async def test_a_restating_turn_keeps_its_lines_before_codes_restatement(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())
    restating = call("propose_selection", proposal_reference=FIRST, rank=1)

    reply = await reply_to(talking, "Ask support, and option 1.", SUPPORT, restating)

    told, restated = reply.split("\n\n", 1)
    assert told == SUPPORT_LINE
    assert restated.startswith(f"Please confirm your choice: option 1 of proposal {FIRST}.")
    assert WORDS not in reply


# --- no code reads the model's words

SAYING = [
    "I have opened a support ticket for you.",
    "Your new trip has been booked and your hotel is reserved.",
    "I've passed your rejection of proposal 79K4LU-1 on to the booking desk.",
]


@pytest.mark.parametrize("words", SAYING)
async def test_a_reply_saying_something_was_passed_on_is_sent_as_written_in_one_request(
    talking, words
):
    scripted.script(scripted.says(words))
    await talking.say(ANNA, "Can I get a refund?", "chat-1")
    await talking.settled()

    assert len(scripted.requests()) == 1
    (sent,) = talking.broker.of_type(SENT)
    assert sent.data["text"] == words


def test_the_agent_holds_no_output_validator():
    assert not hasattr(agent, "grounded") and not hasattr(agent, "unbacked")
    assert agent.front_desk._output_validators == []
