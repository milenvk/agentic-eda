"""The Front Desk's handler: one coroutine, dispatching on the class of the event activating it.

- A customer's chat message is stored, as a `Message` with the next `seq`, and answered by
  `ChatCustomerReceived`, so that the message is in the store before any model runs.
- `ChatCustomerReceived` is handled by the model turn: the stored message is answered with the
  window of the conversation, and the reply is stored as an outbound `Message` with the next
  `seq` and published as `ChatFrontDeskSent`, followed by the requests staged by the turn. A
  turn restating a selection replies with code's restatement, and records the pending
  selection with the restatement's `seq`.
- A fact of another context is told on the channel of the customer's message starting its
  workflow, found by the routing lookup, as one outbound `Message` and its `*FrontDeskSent`
  event. A workflow started by no stored message (a trip opened by a script) is told on no
  channel.

Every `Message` is staged on the activation, and every event handed to its `answer`: the
activator commits the `Customer`, whose version rises by one in every activation, with the
messages created in the same transaction, and publishes after the commit.
"""

import copy
from datetime import UTC, date, datetime

from agentic_eda import eda
from agentic_eda.activator import Activation
from agentic_eda.contracts import EventContract
from agentic_eda.state_view import StateView
from travel_agency.events.customer import (
    ChatCustomerReceived,
    ChatCustomerSent,
    ChatFrontDeskSent,
)

from . import agent, history, notifications
from .customer import Customer, PendingSelection
from .messages import Message
from .trips import Trips


class Opened:
    """The ports opened by the app's lifespan. A test sets ports of its own."""

    messages: StateView | None = None  # the view of the table `messages`
    trips: Trips | None = None  # the client of `TripsView`


opened = Opened()

# The reply of a turn at the limit of ten model requests, written by code: nothing staged by
# the turn is sent, since a part of a message's requests sent without the rest is harder for
# the customer to mend than nothing sent.
AT_THE_LIMIT = (
    "Sorry, your message could not be handled this time, and nothing was passed on. "
    "Please say it again."
)


def now() -> datetime:
    """The Front Desk's clock, by name, so a test can stand in for it."""
    return datetime.now(UTC)


async def handle(request: EventContract) -> None:
    activation = eda.activation()
    if isinstance(request, ChatCustomerSent):
        store(activation, request)
    elif isinstance(request, ChatCustomerReceived):
        await turn(activation, request)
    else:
        await tell(activation, request)


async def turn(activation: Activation, request: ChatCustomerReceived) -> None:
    """The model turn answering the stored message `request.seq`.

    The turn reads its window, runs the model with the day of its own message and the
    customer's name, and stages the reply, taking the next `seq` and the time read now: so the
    `created_at` of a restatement is read after the turn's last model request, and read again
    on a rerun. Where the turn restated a selection, the reply is code's restatement, and the
    pending selection is recorded with its `seq`. At the limit of model requests, code's
    sentence is the reply, nothing staged by the turn is sent, and the pending selection is put
    back as it stood before the turn. A model call that raises fails the activation, and the
    event is delivered again: the message is stored already.
    """
    customer: Customer = activation.state
    count = customer.message_count
    window = await history.window(opened.messages, customer.customer_id, request.seq, count)
    (own,) = [message for message in window if message["seq"] == request.seq]
    pending = copy.deepcopy(customer.pending_selection)
    turn_deps = agent.Turn(
        customer=customer,
        trips=opened.trips,
        messages=opened.messages,
        anchor=activation.event.id,
        day=day_of(own),
        sent=datetime.fromisoformat(own["created_at"]),
        earliest=window[0]["seq"],
        count=count,
        held=copy.deepcopy(pending),
    )
    reply = await agent.converse(turn_deps, window, request.seq)
    staged, restated = turn_deps.staged, turn_deps.restated
    if reply is None:
        reply, staged, restated = AT_THE_LIMIT, [], None
        customer.pending_selection = pending
    elif restated is not None:
        reply = restated.text
    message = stage(
        activation,
        channel="chat",
        direction="outbound",
        content=reply,
        correlation_id=own["correlation_id"],
        created_at=now(),
    )
    if restated is not None:
        customer.pending_selection = PendingSelection(
            trip_id=restated.trip_id,
            proposal=restated.proposal,
            rank=restated.rank,
            restatement_seq=message.seq,
        )
    sent = ChatFrontDeskSent(customer_id=message.customer_id, seq=message.seq, text=reply)
    activation.answer(sent, *staged)


def day_of(message: dict) -> date:
    """The day of a stored message: the date in UTC of its `created_at`."""
    return datetime.fromisoformat(message["created_at"]).astimezone(UTC).date()


def store(activation: Activation, request: ChatCustomerSent) -> None:
    """The customer's message, stored with the next `seq`, the event's `time` as stamped by the
    chat channel, and the event's correlation id; then `ChatCustomerReceived`."""
    message = stage(
        activation,
        channel="chat",
        direction="inbound",
        content=request.text,
        correlation_id=correlation_of(request),
        created_at=request.attributes_.time,
    )
    activation.answer(ChatCustomerReceived(customer_id=message.customer_id, seq=message.seq))


async def tell(activation: Activation, fact: EventContract) -> None:
    """The fact told on the channel of the customer's message starting its workflow."""
    customer: Customer = activation.state
    correlation_id = correlation_of(fact)
    started = await history.routing(opened.messages, customer.customer_id, correlation_id)
    if started is None:
        reason = f"no stored message started workflow {correlation_id}"
        activation.answer(eda.Nothing(reason=reason))
        return
    # Chapter 5 tests the lookup's channel when it stages on the channel found.
    if started["channel"] != "chat":
        activation.answer(eda.Nothing(reason=f"no {started['channel']} channel in Chapter 4"))
        return
    message = stage(
        activation,
        channel="chat",
        direction="outbound",
        content=notifications.told(fact),
        correlation_id=correlation_id,
        created_at=now(),
    )
    activation.answer(
        ChatFrontDeskSent(customer_id=message.customer_id, seq=message.seq, text=message.content)
    )


def stage(activation: Activation, **written) -> Message:
    """A new message of the customer's conversation, numbered from the `Customer`'s count, and
    staged for the commit."""
    customer: Customer = activation.state
    customer.message_count += 1
    message = Message(customer_id=customer.customer_id, seq=customer.message_count, **written)
    activation.create(message)
    return message


def correlation_of(event: EventContract) -> str:
    """The event's workflow: its correlation id, or its own id where it starts one."""
    attributes = event.attributes_
    return str(getattr(attributes, "correlationid", None) or attributes.id)
