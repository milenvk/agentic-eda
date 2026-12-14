"""Reading the stored messages (design 06, What a model turn answers and reads): the routing
lookup finds the inbound message of a workflow, and the window of a turn holds the latest 20
messages up to its own, with every message of the Front Desk sent after it and no later
message of the customer, and never opens on a message of the Front Desk."""

from agentic_eda.memory_state_store import InMemoryStateStore
from agentic_eda.memory_state_view import InMemoryStateView
from front_desk import history

ANNA, DAVID = 1, 2


async def stored(*messages: tuple) -> InMemoryStateView:
    """The table of messages, each written as (customer, seq, direction, correlation id)."""
    store = InMemoryStateStore("messages")
    for customer_id, seq, direction, correlation_id in messages:
        id = await store.create(f"message-{len(store.rows) + 1}")
        document = {
            "customer_id": customer_id,
            "seq": seq,
            "created_at": f"2027-02-01T10:{seq % 60:02d}:00Z",
            "channel": "chat",
            "direction": direction,
            "content": f"message {seq}",
            "correlation_id": correlation_id,
        }
        await store.commit(id, document, 0, f"event-{id}")
    return InMemoryStateView(store)


async def test_the_routing_lookup_finds_the_inbound_message_of_the_workflow():
    view = await stored(
        (ANNA, 1, "inbound", "flow-1"),
        (DAVID, 1, "inbound", "flow-1"),
        (ANNA, 2, "outbound", "flow-1"),
        (ANNA, 3, "inbound", "flow-2"),
    )

    found = await history.routing(view, ANNA, "flow-1")

    assert (found["customer_id"], found["seq"], found["direction"]) == (ANNA, 1, "inbound")
    assert await history.routing(view, ANNA, "flow-9") is None
    assert await history.routing(view, DAVID, "flow-2") is None


async def test_the_window_holds_the_latest_20_messages_up_to_its_own():
    view = await stored(*[(ANNA, seq, "inbound", f"flow-{seq}") for seq in range(1, 46)])

    window = await history.window(view, ANNA, seq=45, count=45)

    assert [m["seq"] for m in window] == list(range(26, 46))


async def test_a_backlog_does_not_push_the_turns_own_message_out_of_the_window():
    view = await stored(*[(ANNA, seq, "inbound", f"flow-{seq}") for seq in range(1, 26)])

    window = await history.window(view, ANNA, seq=1, count=25)

    assert [m["seq"] for m in window] == [1]


async def test_the_window_holds_the_front_desks_later_messages_and_no_later_customers():
    view = await stored(
        (ANNA, 1, "inbound", "flow-1"),
        (ANNA, 2, "inbound", "flow-2"),
        (ANNA, 3, "outbound", "flow-0"),
        (ANNA, 4, "inbound", "flow-4"),
        (DAVID, 1, "inbound", "flow-d"),
    )

    window = await history.window(view, ANNA, seq=1, count=4)

    assert [(m["seq"], m["direction"]) for m in window] == [(1, "inbound"), (3, "outbound")]


async def test_the_window_never_opens_on_a_message_of_the_front_desk():
    """Of the 20 messages up to seq 45, the first two (26 and 27) are the Front Desk's: the
    window opens on the customer's message 28."""
    view = await stored(
        *[
            (ANNA, seq, "outbound" if seq in (26, 27, 30) else "inbound", "f")
            for seq in range(1, 46)
        ]
    )

    window = await history.window(view, ANNA, seq=45, count=45)

    assert [m["seq"] for m in window] == list(range(28, 46))
    assert window[0]["direction"] == "inbound"
