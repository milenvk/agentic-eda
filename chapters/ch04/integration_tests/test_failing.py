"""Phase `failing` of the gate: a model answering nothing, then a rule answering.

No rule answers the Front Desk's turn for Anna's message, so the scripted model refuses every
request of it, as a provider down; with no fallback named, the turn fails and the event is
delivered again. The message stays stored once, and once a rule answers, the turn runs to its
reply, once. The phase runs last of the gate: while the turn fails, the Front Desk handles
nothing else.
"""

import pytest
from conftest import ANNA_ID
from records import events, exchange, messages_of, one, receipts, waited
from scripted import also, on_message, replies, script, turns_of, unanswered

from travel_agency import event_types as types

pytestmark = pytest.mark.failing

# The requests of one delivery of the turn: the OpenAI client's two retries come first, then
# LiteLLM's, five requests in all, as the Front Desk's own suite counts them.
DELIVERY = 5
TEXT = "Could you remind me how the agency's fees work?"
ANSWER = "The agency adds no fee of its own to an option's total."


def test_a_turn_failing_on_the_model_keeps_the_message_and_is_answered_once_a_rule_answers(anna):
    script(replies())
    posted = anna.post(TEXT)
    received = one(types.CHAT_CUSTOMER_RECEIVED, TEXT, causationid=posted)
    # More refused requests than one delivery makes: the event was delivered again.
    waited(
        lambda: len(turns_of(TEXT, among="unanswered")) > DELIVERY or None,
        "the turn's first request refused more times than one delivery makes",
    )
    stored = [m for m, _ in messages_of(ANNA_ID) if m["correlation_id"] == posted]
    assert [(m["direction"], m["content"]) for m in stored] == [("inbound", TEXT)]

    also([on_message(TEXT, reply=ANSWER)])
    one(types.CHAT_FRONT_DESK_SENT, f"the reply to {TEXT!r}", causationid=received["id"])
    also([on_message("Thank you for the answer.", reply="You are welcome.")])
    exchange(anna, "Thank you for the answer.")

    assert len(receipts(posted)) == 1
    assert len(events(types.CHAT_FRONT_DESK_SENT, causationid=received["id"])) == 1
    assert len(turns_of(TEXT)) == 1  # answered once
    stored = [m for m, _ in messages_of(ANNA_ID) if m["correlation_id"] == posted]
    assert [(m["direction"], m["content"]) for m in stored] == [
        ("inbound", TEXT),
        ("outbound", ANSWER),
    ]
    refused = unanswered()
    assert refused and all(r["last_message"] == TEXT for r in refused)
