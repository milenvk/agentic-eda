"""Reading a customer's stored messages through the `StateView` of the table `messages`.

The routing lookup finds the customer's own message starting a workflow, so that a fact of the
workflow is told on that message's channel. The window is a turn's read: the latest 20
messages up to the turn's own, and every message of the Front Desk sent after it, such as a
fact told meanwhile; no later message of the customer, since each has a turn of its own. The
window never opens on a message of the Front Desk: the leading ones of the 20 are left out, so
a request to the model opens with the customer's words on every route. The
earlier messages are the 20 before the earliest shown to a turn, read on the model's asking,
those left out among them.
"""

from agentic_eda.state_view import StateView

WINDOW = 20  # the most messages up to a turn's own, the turn's own among them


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
    backlog of later messages pushes none of them out."""
    read = await view.find(customer_id=customer_id, last=max(count - seq, 0) + WINDOW)
    ordered = sorted(read, key=lambda message: message["seq"])
    up_to = [message for message in ordered if message["seq"] <= seq][-WINDOW:]
    while up_to[0]["direction"] == "outbound":  # the turn's own message is inbound
        up_to.pop(0)
    after = [m for m in ordered if m["seq"] > seq and m["direction"] == "outbound"]
    return up_to + after


async def earlier(view: StateView, customer_id: int, before: int, count: int) -> list[dict]:
    """The 20 messages before message `before`, by `seq`. `count` is the customer's count of
    messages, so the read reaches back past every later message, as the window's does."""
    if before <= 1:
        return []
    read = await view.find(customer_id=customer_id, last=max(count - before + 1, 0) + WINDOW)
    ordered = sorted(read, key=lambda message: message["seq"])
    return [message for message in ordered if message["seq"] < before][-WINDOW:]
