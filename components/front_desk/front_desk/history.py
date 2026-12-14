"""Reading a customer's stored messages through the `StateView` of the table `messages`.

The routing lookup finds the customer's own message starting a workflow, so that a fact of the
workflow is told on that message's channel. The window is a turn's read: the latest 20
messages up to the turn's own, and every message of the Front Desk sent after it, such as a
fact told meanwhile; no later message of the customer, since each has a turn of its own. The
window never opens on a message of the Front Desk: the leading ones of the 20 are left out,
and where no message of the customer stands before the turn's own among the 20, the window
reaches back to the customer's nearest earlier message, with every message between, only
where that message lies within twice the window (40 messages) before the turn's own. Beyond
that, the 20 stand as they are, so the window opens on the turn's own message. A message of
the Front Desk sent after the turn's own stands before it in the request, marked by the
agent's code, so a request opens with the customer's words wherever the customer wrote within
40 messages before the turn's own message. The earlier messages are the 20 before the
earliest shown to a turn, read on the model's asking, those left out among them.
"""

from agentic_eda.state_view import StateView

WINDOW = 20  # the most messages up to a turn's own, the turn's own among them
REACH = 2 * WINDOW  # the furthest reach back to the customer's nearest earlier message


async def routing(view: StateView, customer_id: int, correlation_id: str) -> dict | None:
    """The customer's inbound message of the workflow, or None where the workflow started with
    no stored message (a trip opened by a script). The Front Desk's own messages of a workflow
    hold its correlation id too, and one of them may be a mail sent beside a chat reply, so the
    lookup reads inbound messages alone."""
    found = await view.find(
        customer_id=customer_id, correlation_id=correlation_id, direction="inbound", last=1
    )
    return found[0] if found else None


async def window(view: StateView, customer_id: int, seq: int, count: int) -> list[dict]:
    """The window of the turn answering message `seq`, by `seq`. `count` is the customer's count
    of messages, so the read reaches back past every later message to the 20 up to `seq`, and a
    backlog of later messages pushes none of them out.

    A `LookupError` where message `seq` is not stored, or is a message of the Front Desk: the
    same on every delivery. A `RuntimeError` where it is stored beyond the read, as with a
    `count` loaded before 20 later messages were stored: the event is delivered again, and its
    next delivery loads the count again."""
    read = await view.find(customer_id=customer_id, last=max(count - seq, 0) + WINDOW)
    ordered = sorted(read, key=lambda message: message["seq"])
    own = [message for message in ordered if message["seq"] == seq]
    if not own:
        own = await view.find(customer_id=customer_id, seq=seq)
        if not own:
            raise LookupError(f"no message {seq} of customer {customer_id} is stored")
        if own[0]["direction"] == "inbound":
            raise RuntimeError(
                f"message {seq} of customer {customer_id} is stored, and not among the "
                f"{len(read)} read with the count {count}: the count is behind"
            )
    if own[0]["direction"] == "outbound":
        raise LookupError(
            f"message {seq} of customer {customer_id} is the Front Desk's, and a turn answers "
            "a message of the customer's alone"
        )
    up_to = [message for message in ordered if message["seq"] <= seq][-WINDOW:]
    left_out = False
    while up_to[0]["direction"] == "outbound":  # the turn's own message is inbound
        up_to.pop(0)
        left_out = True
    if left_out and up_to[0]["seq"] == seq:
        nearest = await nearest_before(view, customer_id, seq, count)
        if nearest is not None and nearest >= seq - REACH:
            back = await view.find(customer_id=customer_id, last=count - nearest + 1)
            up_to = sorted(
                [message for message in back if nearest <= message["seq"] <= seq],
                key=lambda message: message["seq"],
            )
    after = [m for m in ordered if m["seq"] > seq and m["direction"] == "outbound"]
    return up_to + after


async def nearest_before(view: StateView, customer_id: int, seq: int, count: int) -> int | None:
    """The `seq` of the customer's nearest message before message `seq`, or None where the
    customer wrote none before it. At most `count - seq` messages of the customer follow it, so
    the read of the customer's latest ones reaches the nearest earlier one."""
    read = await view.find(customer_id=customer_id, direction="inbound", last=count - seq + 2)
    before = [message["seq"] for message in read if message["seq"] < seq]
    return max(before) if before else None


async def earlier(view: StateView, customer_id: int, before: int, count: int) -> list[dict]:
    """The 20 messages before message `before`, by `seq`. `count` is the customer's count of
    messages, so the read reaches back past every later message, as the window's does."""
    if before <= 1:
        return []
    read = await view.find(customer_id=customer_id, last=max(count - before + 1, 0) + WINDOW)
    ordered = sorted(read, key=lambda message: message["seq"])
    return [message for message in ordered if message["seq"] < before][-WINDOW:]
