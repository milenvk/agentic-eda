"""Act 3, a message delivered twice: David's question, posted twice under one `client_msg_id`.

A page posting a message again, with no answer shown, sends the same `client_msg_id`, and
the chat channel generates the event's id from the customer and that value, so both posts
publish `customer.ChatCustomerSent` under one id: a broker promising at-least-once delivery
may deliver one event twice in the same way. The Front Desk's first activation stores the
message once, and the second delivery finds the event handled: one
`customer.ChatCustomerReceived`, one turn, one reply. A reply is the front desk's words of a
turn: the `customer.ChatFrontDeskSent` of kind `agent`, one for each turn, so a record published
by the same turn (a choice awaiting, a choice ended) is no reply. The script waits a few seconds
after the reply, counts the deliveries, the messages stored and the replies of its workflow, and
passes only on two, one and one. The message is fixed, its day counted from the day of the run,
and no model of the script's own is asked.
"""

import asyncio
import sys
from datetime import date

from web_chat import DAVID, Heard, WebChat, generated_id, hang_up, said

from agentic_eda.connect import event_broker
from gate_support import days
from travel_agency import event_types as types

# How long the act waits for the reply, sized from a turn of the Front Desk on Claude Haiku 5.5:
# about 4 seconds, its longest runs about 10.
REPLY_WITHIN = 60
# A second turn of the message would publish its reply soon after the first: the seconds of
# waiting after the reply, before the count.
GRACE = 5


def message(today: date | None = None) -> str:
    """David's question, naming a day of a trip counted from the day of the run."""
    return (
        f"Hello! If I book a trip leaving on {said(days.first_day(today))}, until when could I "
        f"cancel it for free?"
    )


def replies_of(heard: Heard) -> list:
    """The replies of this run's workflows: the entries of the front desk's words, by the `kind`
    of each `customer.ChatFrontDeskSent`."""
    return [e for e in heard.of_run(types.CHAT_FRONT_DESK_SENT) if e.data.get("kind") == "agent"]


async def deliver_twice(
    chat: WebChat,
    heard: Heard,
    today: date | None = None,
    within: float = REPLY_WITHIN,
    grace: float = GRACE,
) -> bool:
    """Post the message twice under one `client_msg_id`, wait for both deliveries and the reply,
    then `grace` seconds more: True when the workflow holds two deliveries, one
    `customer.ChatCustomerReceived` and one reply; False otherwise, or when no reply comes within
    the limit."""
    text, client_msg_id = message(today), generated_id(chat.account)
    print(f"\nDavid writes, under client_msg_id {client_msg_id}: {text}", flush=True)
    first = await chat.post(text, client_msg_id)
    print("\nThe page posts the same message again, under the same client_msg_id.", flush=True)
    second = await chat.post(text, client_msg_id)
    same = "the same id" if first == second else "two ids"
    print(f"\nThe chat channel answered the two posts with {same}: {first} and {second}.", flush=True)  # fmt: skip
    heard.started(first)

    def answered():
        sent = heard.of_run(types.CHAT_CUSTOMER_SENT)
        return replies_of(heard)[0] if len(sent) >= 2 and replies_of(heard) else None

    reply = await heard.until(answered, within)
    if reply is None:
        print(f"\nThe act stops: no reply to David's message in {within:g} seconds.", flush=True)
        return False
    print(f"\nThe front desk's reply:\n  {reply.data['text']}", flush=True)
    await asyncio.sleep(grace)
    delivered = len(heard.of_run(types.CHAT_CUSTOMER_SENT))
    received = len(heard.of_run(types.CHAT_CUSTOMER_RECEIVED))
    replies = len(replies_of(heard))
    counts = (
        f"{delivered} {'delivery' if delivered == 1 else 'deliveries'} of {first}, {received} "
        f"customer.ChatCustomerReceived, and {replies} {'reply' if replies == 1 else 'replies'} "
        f"of the front desk, counted {grace:g} seconds after the reply"
    )
    if (delivered, received, replies) == (2, 1, 1):
        print(f"\n{counts}: the message is stored once and answered once.", flush=True)
        return True
    print(
        f"\n{counts}: the act expected 2 deliveries, 1 customer.ChatCustomerReceived and 1 "
        "reply of the front desk.",
        flush=True,
    )
    return False


async def main() -> int:
    async with event_broker("DeliveredTwice", start="beginning") as broker:
        heard = Heard()
        await heard.listen(broker)
        listening = asyncio.create_task(broker.run())
        done = await deliver_twice(WebChat(DAVID), heard)
        await hang_up(listening)
    return 0 if done else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
