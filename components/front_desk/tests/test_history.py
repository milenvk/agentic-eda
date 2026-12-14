"""Reading the stored messages (design 06, What a model turn answers and reads): the routing
lookup finds the inbound message of a workflow, and the window of a turn holds the latest 20
messages up to its own, with every message of the Front Desk sent after it and no later
message of the customer, and never opens on a message of the Front Desk: where none of the
customer's stands before the turn's own among the 20, it reaches back to the nearest earlier
one, only where that one lies within twice the window before the turn's own. A window of a
message not stored is refused; a window of a message stored beyond the read is a plain
failure, and a window of a message of the Front Desk is refused with its reason."""

import pytest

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


async def test_with_no_message_of_the_customer_among_the_20_the_window_reaches_back_to_one():
    """Anna's message 1, then 30 messages of the Front Desk, her message 32, and one more of
    the Front Desk's: the window opens on message 1."""
    view = await stored(
        *[(ANNA, seq, "inbound" if seq in (1, 32) else "outbound", "f") for seq in range(1, 34)]
    )

    window = await history.window(view, ANNA, seq=32, count=33)

    assert [m["seq"] for m in window] == list(range(1, 34))
    assert window[0]["direction"] == "inbound"


async def test_the_window_reaches_back_past_later_messages_of_the_customer_too():
    """A backlog: messages 41 to 45 of Anna's wait behind message 40, the turn's own."""
    view = await stored(
        *[
            (ANNA, seq, "inbound" if seq in (3, 4, *range(40, 46)) else "outbound", "f")
            for seq in range(1, 46)
        ]
    )

    window = await history.window(view, ANNA, seq=40, count=45)

    assert [m["seq"] for m in window] == list(range(4, 41))


async def test_with_no_message_of_the_customer_before_its_own_the_window_opens_on_it():
    view = await stored(
        *[(ANNA, seq, "inbound" if seq == 4 else "outbound", "f") for seq in range(1, 6)]
    )

    window = await history.window(view, ANNA, seq=4, count=5)

    assert [m["seq"] for m in window] == [4, 5]


@pytest.mark.parametrize("first", ["inbound", "outbound"])
async def test_the_window_of_a_message_not_stored_is_refused(first):
    view = await stored((ANNA, 1, first, "f"), (ANNA, 2, "outbound", "f"))

    with pytest.raises(LookupError, match="no message 3 of customer 1 is stored"):
        await history.window(view, ANNA, seq=3, count=4)


@pytest.mark.parametrize("run", [19, 39])
async def test_the_window_reaches_back_within_twice_the_window(run):
    """Anna's message 1, a run of the Front Desk's messages, her own: her message 1 lies within
    40 messages before her own, so the window reaches back to it."""
    own = run + 2
    view = await stored(
        *[
            (ANNA, seq, "inbound" if seq in (1, own) else "outbound", "f")
            for seq in range(1, own + 1)
        ]
    )

    window = await history.window(view, ANNA, seq=own, count=own)

    assert [m["seq"] for m in window] == list(range(1, own + 1))


@pytest.mark.parametrize("run", [40, 50])
async def test_beyond_twice_the_window_the_window_does_not_reach_back(run):
    """Her message 1 lies more than 40 messages before her own: the 20 stand as they are, the
    leading messages of the Front Desk left out, and the earlier ones are read on asking."""
    own = run + 2
    view = await stored(
        *[
            (ANNA, seq, "inbound" if seq in (1, own) else "outbound", "f")
            for seq in range(1, own + 2)
        ]
    )

    window = await history.window(view, ANNA, seq=own, count=own + 1)

    assert [m["seq"] for m in window] == [own, own + 1]


async def test_the_window_reaches_back_to_the_nearest_of_two_earlier_messages_of_the_customer():
    """Anna's messages 1 and 2, 19 of the Front Desk, her message 22, and one told while it
    waited: the window reaches back to her message 2, the nearer."""
    view = await stored(
        *[(ANNA, seq, "inbound" if seq in (1, 2, 22) else "outbound", "f") for seq in range(1, 24)]
    )

    window = await history.window(view, ANNA, seq=22, count=23)

    assert [m["seq"] for m in window] == list(range(2, 24))


async def test_a_message_stored_beyond_the_read_of_a_count_behind_is_a_plain_failure():
    """The count loaded 20 behind the messages stored: the read misses message 10, and the
    message is stored, so the window fails with no `LookupError`, and the event is delivered
    again."""
    view = await stored(*[(ANNA, seq, "inbound", "f") for seq in range(1, 31)])

    with pytest.raises(RuntimeError, match="message 10 of customer 1 is stored") as raised:
        await history.window(view, ANNA, seq=10, count=10)

    assert not isinstance(raised.value, LookupError)


@pytest.mark.parametrize("seq, count", [(2, 30), (10, 10)])
async def test_the_window_of_a_message_of_the_front_desk_is_refused_with_its_reason(seq, count):
    """Message 2 in the read, and message 10 stored beyond the read of a count behind."""
    view = await stored(
        *[(ANNA, n, "outbound" if n in (2, 10) else "inbound", "f") for n in range(1, 31)]
    )

    with pytest.raises(LookupError, match=f"message {seq} of customer 1 is the Front Desk's"):
        await history.window(view, ANNA, seq=seq, count=count)
