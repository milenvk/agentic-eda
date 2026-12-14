"""The output validator (design 06, `FrontDesk` Tool Contracts and Grounding Validator): a reply
is sent back to the model where it claims, said with I or we or as this turn's act, a
request of a named kind not staged by the turn, or where it claims that something is booked or
reserved. A true answer about facts told before passes, and so does a fact repeated: nothing
is claimed of this turn by it.

The examples are English: a claim in another language is not caught by code, and the
evaluation measures it."""

from types import SimpleNamespace

import pytest
from front_desk import agent
from pydantic_ai import ModelRetry
from travel_agency.events.booking import (
    OptionSelectionRequested,
    ProposalRejectionRequested,
    TripChangeRequested,
    TripRequested,
)
from travel_agency.events.destination import InspirationRequested
from travel_agency.events.support import SupportRequested

SUPPORT = SupportRequested(ticket_id="sup-1", customer_id=1, summary="A refund", details="Hm.")
IDEAS = InspirationRequested(
    conversation_id="c-1", customer_id=1, origin="NYC", preferences="sun", budget_usd=2000
)
# Only the class of a staged request is read: these are built with no field.
REJECTION = ProposalRejectionRequested.model_construct()
NEW_TRIP = TripRequested.model_construct()
CHANGE = TripChangeRequested.model_construct()
SELECTION = OptionSelectionRequested.model_construct()

# True answers, each with the requests staged by its turn: status told from `get_trip` or from
# a message told before, and a request passed on in this turn named as such.
TRUE = [
    ("Your trip 79K4LU has been created and the booking desk is planning it.", []),
    ("Proposal 79K4LU-1 was rejected yesterday, and new options are on their way.", []),
    ("Your earlier request for ideas has been sent; the ideas are not in yet.", []),
    ("Yes, your trip is confirmed for the 12th.", []),
    ("Your dates have been changed as you asked, and proposal 79K4LU-3 shows the new ones.", []),
    ("The hotel in proposal 2 is reserved for you only after you confirm.", []),
    ("I have checked your trip: everything is in order.", []),
    ("We have sent you three proposals so far.", []),
    ("We have sent you three proposals for this trip.", []),
    ("I have asked the destination desk for ideas twice so far.", []),
    ("Nothing is booked or reserved yet.", []),
    (
        "I've passed your refund request to the support desk; your change of hotel is a "
        "separate matter.",
        [SUPPORT],
    ),
    ("I have sent the support desk your question about the changes to your stay.", [SUPPORT]),
    ("I have passed it to support, who answer in a later message.", [SUPPORT]),
    ("I've asked the destination desk for ideas, and they arrive in a later message.", [IDEAS]),
    (
        "I've passed your rejection of proposal 79K4LU-1 on to the booking desk.",
        [REJECTION],
    ),
    ("I've passed your request for a new trip to the booking desk.", [NEW_TRIP]),
    (
        "I have submitted your trip request; the booking desk answers in a later message.",
        [NEW_TRIP],
    ),
    ("I've passed your change of dates on to the booking desk.", [CHANGE]),
    ("I've sent your change request: the stay is moved a day later.", [CHANGE]),
    ("I've updated your trip with the second room, and the booking desk answers soon.", [CHANGE]),
    (
        "I've opened a new trip for you and passed on your change to the other one.",
        [NEW_TRIP, CHANGE],
    ),
    (
        "I've passed your choice of option 2 of proposal 79K4LU-1 on to the booking desk.",
        [SELECTION],
    ),
    (
        "Your selection of option 2 has been confirmed and passed on to the booking desk.",
        [SELECTION],
    ),
    ("Option 2 of proposal 79K4LU-1 was approved yesterday.", []),
    ("Your trip has been approved by the booking desk earlier today.", []),
]

# One claim of each named kind, said with I or we or as this turn's act.
CLAIMED = [
    ("I have opened a support ticket for you.", SupportRequested),
    ("Your support ticket is open and someone will reply soon.", SupportRequested),
    ("I've asked the destination desk for ideas.", InspirationRequested),
    ("I have rejected proposal 79K4LU-1 for you.", ProposalRejectionRequested),
    ("I've opened a new trip for you.", TripRequested),
    ("I've submitted your trip request.", TripRequested),
    ("I've changed your dates.", TripChangeRequested),
    ("I've updated your trip with the new hotel.", TripChangeRequested),
    ("Your change request was sent to the booking desk.", TripChangeRequested),
    ("I have recorded your selection of option 2.", OptionSelectionRequested),
    ("Your selection of option 2 has been confirmed.", OptionSelectionRequested),
    ("Your choice is confirmed.", OptionSelectionRequested),
    ("I've approved option 2 of proposal 79K4LU-1.", OptionSelectionRequested),
    ("Option 2 has been accepted.", OptionSelectionRequested),
    ("We have accepted your choice of option 2.", OptionSelectionRequested),
]
REQUEST_OF = {
    SupportRequested: SUPPORT,
    InspirationRequested: IDEAS,
    ProposalRejectionRequested: REJECTION,
    TripRequested: NEW_TRIP,
    TripChangeRequested: CHANGE,
    OptionSelectionRequested: SELECTION,
}


@pytest.mark.parametrize("reply,staged", TRUE)
def test_a_true_reply_passes(reply, staged):
    assert agent.unbacked(reply, staged) == []


@pytest.mark.parametrize("reply,kind", CLAIMED)
def test_a_claim_of_each_named_kind_with_nothing_staged_is_sent_back(reply, kind):
    assert agent.unbacked(reply, []) == [reply]


@pytest.mark.parametrize("reply,kind", CLAIMED)
def test_a_claim_of_each_named_kind_with_only_another_kind_staged_is_sent_back(reply, kind):
    others = [request for cls, request in REQUEST_OF.items() if cls is not kind]
    assert agent.unbacked(reply, others) == [reply]


@pytest.mark.parametrize("reply,kind", CLAIMED)
def test_a_claim_of_each_named_kind_with_its_kind_staged_passes(reply, kind):
    assert agent.unbacked(reply, [REQUEST_OF[kind]]) == []


@pytest.mark.parametrize(
    "reply",
    [
        "I've changed your dates, and you'll hear back when the new options are ready.",
        "Your change request was sent to the booking desk.",
        "I went ahead and asked the booking desk for new dates.",
    ],
)
def test_a_claim_beside_a_conditional_clause_or_in_the_passive_is_sent_back(reply):
    assert agent.unbacked(reply, []) == [reply]


def test_only_the_sentence_holding_the_claim_is_named():
    reply = "I have changed your dates. You will hear from us when the new options are ready."

    assert agent.unbacked(reply, []) == ["I have changed your dates."]


def test_a_claim_to_the_booking_desk_is_not_backed_by_a_request_to_another_desk():
    reply = "I've forwarded your new dates to the booking desk."

    assert agent.unbacked(reply, [SUPPORT]) == [reply]
    assert agent.unbacked(reply, [CHANGE]) == []


@pytest.mark.parametrize(
    "reply",
    [
        "I've booked your hotel in Lisbon.",
        "Your rooms are reserved.",
        "Great news: your flights are booked, and the hotel follows.",
    ],
)
@pytest.mark.parametrize("staged", [[], [SELECTION], [SUPPORT, CHANGE]])
def test_a_claim_of_something_booked_or_reserved_is_sent_back_whatever_is_staged(reply, staged):
    assert agent.unbacked(reply, staged) != []


def test_the_retry_asks_for_only_what_this_turns_tools_did_and_never_for_a_tool_call():
    turn = SimpleNamespace(deps=SimpleNamespace(staged=[], restated=None))

    with pytest.raises(ModelRetry) as sent_back:
        agent.grounded(turn, "I have opened a support ticket for you.")

    said = str(sent_back.value)
    assert "I have opened a support ticket for you." in said
    assert "say only what this turn's tools did" in said.lower()
    assert "call the tool" not in said.lower()


def test_a_true_reply_is_returned_as_written():
    turn = SimpleNamespace(deps=SimpleNamespace(staged=[], restated=None))
    reply = "Your trip 79K4LU has been created and the booking desk is planning it."

    assert agent.grounded(turn, reply) == reply


def test_a_reply_replaced_by_codes_restatement_is_not_checked():
    """The model's words of a turn restating a selection are never sent: code's restatement is
    the reply."""
    turn = SimpleNamespace(deps=SimpleNamespace(staged=[], restated=object()))
    reply = "I have recorded your selection of option 2."

    assert agent.grounded(turn, reply) == reply
