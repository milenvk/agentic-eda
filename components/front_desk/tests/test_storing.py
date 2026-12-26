"""The storing activation, on in-memory ports with the model turn left out: a customer's chat
message becomes a `Message` with the next `seq`, the event's `time` and its correlation id, and
`MessageReceived` answers it; a message delivered again is stored once and answered once;
a storing refused at its commit runs again and stores the message once, under the
next `seq` of the committed `Customer`; and a message whose event holds no time with an offset
is an invalid event, since it fails the same way on every delivery.
"""

import pytest
from agentic_eda.broker import InvalidEventFormat, WireEvent
from agentic_eda.publishing import derived_id, publish_fact
from conftest import ANNA, DAVID, SOURCE, committed_meanwhile, iso
from front_desk import app as served
from travel_agency.events.customer import ChatCustomerSent

RECEIVED = "customer.MessageReceived"


async def test_a_message_is_stored_with_the_next_seq_and_the_events_time(storing):
    await storing.say(ANNA, "Lisbon in March?", "chat-1")
    await storing.settled()

    (stored,) = storing.messages(ANNA)
    assert stored == {
        "customer_id": ANNA,
        "seq": 1,
        "created_at": iso(storing.clock.readings[0]),
        "channel": "chat",
        "direction": "inbound",
        "content": "Lisbon in March?",
        "correlation_id": "chat-1",
        "kind": "customer",
    }
    (customer, _) = await storing.customer(ANNA)
    assert customer["message_count"] == 1


async def test_the_message_is_answered_by_message_received_with_its_seq_and_its_channel(storing):
    await storing.say(ANNA, "Lisbon in March?", "chat-1")
    await storing.say(ANNA, "For two.", "chat-2")
    await storing.settled()

    first, second = (storing.answered(cause)[0] for cause in ("chat-1", "chat-2"))
    assert first.type == RECEIVED
    assert first.data == {"customer_id": ANNA, "seq": 1, "channel": "chat"}
    assert second.data == {"customer_id": ANNA, "seq": 2, "channel": "chat"}
    assert first.id == derived_id(SOURCE, "chat-1", RECEIVED, 0)
    assert (first.correlationid, first.partitionkey) == ("chat-1", str(ANNA))
    assert [m["seq"] for m in storing.messages(ANNA)] == [1, 2]


async def test_each_customer_counts_the_messages_of_their_own_conversation(storing):
    await storing.say(ANNA, "Lisbon in March?", "chat-1")
    await storing.say(DAVID, "Rome in May?", "chat-2")
    await storing.settled()

    messages = storing.messages(ANNA) + storing.messages(DAVID)
    assert [(m["customer_id"], m["seq"]) for m in messages] == [
        (ANNA, 1),
        (DAVID, 1),
    ]


async def test_a_message_delivered_again_is_stored_once_and_answered_once(storing):
    await storing.say(ANNA, "Lisbon in March?", "chat-1")
    await storing.settled()
    await storing.say(ANNA, "Lisbon in March?", "chat-1")  # the same event, delivered again
    await storing.settled()

    assert [m["content"] for m in storing.messages(ANNA)] == ["Lisbon in March?"]
    assert len(storing.broker.of_type(RECEIVED)) == 1
    assert storing.broker.failed == [] and storing.broker.unprocessable == []


async def test_three_messages_stored_in_turn_each_publish_their_own_seq(storing):
    for n in (1, 2, 3):
        await storing.say(ANNA, f"Message number {n}.", f"chat-{n}")
        await storing.settled()

    received = storing.broker.of_type(RECEIVED)
    assert [event.data["seq"] for event in received] == [1, 2, 3]
    assert [m["seq"] for m in storing.messages(ANNA)] == [1, 2, 3]


async def test_a_storing_refused_at_its_commit_runs_again_and_stores_the_message_once(
    storing, monkeypatch
):
    """A fact told on chat commits the `Customer` while the message is being stored: the
    storing's commit is refused, and its rerun stores the message after the fact's message."""

    async def told_meanwhile():
        await storing.store_message(
            ANNA,
            created_at=iso(storing.clock.now()),
            channel="chat",
            direction="outbound",
            content="Your selection is recorded.",
            correlation_id="flow-0",
        )

    refused = committed_meanwhile(monkeypatch, storing.journal, "chat-1", told_meanwhile)
    await storing.say(ANNA, "Lisbon in March?", "chat-1")
    await storing.settled()

    assert refused == ["chat-1"]
    assert [(m["seq"], m["direction"]) for m in storing.messages(ANNA)] == [
        (1, "outbound"),
        (2, "inbound"),
    ]
    (received,) = storing.broker.of_type(RECEIVED)
    assert received.data == {"customer_id": ANNA, "seq": 2, "channel": "chat"}
    assert received.id == derived_id(SOURCE, "chat-1", RECEIVED, 0)
    (customer, _) = await storing.customer(ANNA)
    assert customer["message_count"] == 2
    assert storing.broker.failed == [] and storing.broker.unprocessable == []


@pytest.mark.parametrize("time", [{"time": "2027-02-01T09:30:00"}, {}], ids=["no offset", "none"])
async def test_a_message_whose_event_holds_no_time_with_an_offset_is_an_invalid_event(
    storing, time
):
    event = WireEvent(
        id="chat-of-no-time",
        type="customer.ChatCustomerSent",
        source="ChatChannel",
        correlationid="chat-of-no-time",
        partitionkey=str(ANNA),
        data={"customer_id": ANNA, "client_msg_id": "c1", "text": "Hello."},
        **time,
    )

    with pytest.raises(InvalidEventFormat):
        await served.activator.activate(event)

    assert storing.messages(ANNA) == []
    (customer, _) = await storing.customer(ANNA)
    assert customer["message_count"] == 0


@pytest.mark.parametrize("correlation", ["chat-1", ""], ids=["named", "empty"])
async def test_a_message_and_its_answer_hold_one_correlation_id(storing, correlation):
    """The stored message and `MessageReceived` take the workflow by one rule of the
    library's, an empty correlation id included."""
    fact = ChatCustomerSent(customer_id=ANNA, client_msg_id="m-1", text="Lisbon in March?")
    attributes = {"time": storing.clock.now().isoformat(), "correlationid": correlation}
    await publish_fact(storing.broker, "ChatChannel", fact, attributes, id="chat-1")
    await storing.settled()

    (stored,) = storing.messages(ANNA)
    (received,) = storing.broker.of_type(RECEIVED)
    assert stored["correlation_id"] == received.correlationid == correlation
