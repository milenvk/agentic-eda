"""The Front Desk's handler: one coroutine, dispatching on the class of the event activating it.

- A customer's chat message is stored, as a `customer` entry with the next `seq`, and answered
  by `ChatCustomerReceived`, so that the message is in the store before any model runs. An event
  whose `time` is missing or holds no offset is a poison pill: it fails the same way on every
  delivery.
- `ChatCustomerReceived` is handled by the model turn: the stored message is answered with the
  window of the conversation, and the turn stages its entries, each with the next `seq` and
  each announced by its own `ChatFrontDeskSent`: first its records of the pending selection (a
  choice sent, ended or awaiting, `selection.close`), then the model's words as an `agent`
  entry holding one `sent` item for each request staged by a staging tool, followed by the
  requests themselves. At the limit of model requests, the turn's one entry of its own is the
  record of the turn failed. No code reads the model's words, and code writes no line for a
  request: the model tells it, and the channel marks it from the `sent` item. An event naming a
  `seq` with no stored message, or an entry of the Front Desk, is a poison pill; one naming a
  message stored beyond the window's read fails plainly, and is delivered again.
- A fact of another context is told on the channel of the customer's message starting its
  workflow, found by the routing lookup, as one record of the fact received and its
  `*FrontDeskSent` event. A workflow started by no stored message (a trip opened by a script)
  is told on no channel.

An entry of a customer-facing kind (`messages.CUSTOMER_FACING`) ends a pending selection set by
an earlier activation, in the one function staging entries (`stage`): the record of its ending
is staged just before the entry, so no writer of an entry can leave it out.

Every entry is staged on the activation, and every event handed to its `answer`: the activator
commits the `Customer`, whose version rises by one in every activation, with the entries
created in the same transaction, and publishes after the commit. An event id held by an entry
is computed here by the activator's own rule (`published_ids`), so it names the event
published.
"""

from collections import Counter
from datetime import UTC, date, datetime

from agentic_eda import eda
from agentic_eda.activator import Activation
from agentic_eda.broker import PoisonPill
from agentic_eda.contracts import EventContract, binding_of
from agentic_eda.publishing import derived_id
from agentic_eda.state_view import StateView
from travel_agency.events.booking import OptionSelectionRequested
from travel_agency.events.customer import (
    ChatCustomerReceived,
    ChatCustomerSent,
    ChatFrontDeskSent,
)

from . import agent, history, records, selection
from .customer import Customer
from .messages import CUSTOMER_FACING, Message
from .trips import Trips


class Opened:
    """The ports opened by the app's lifespan. A test sets ports of its own."""

    messages: StateView | None = None  # the view of the table `messages`
    trips: Trips | None = None  # the client of `TripsView`


opened = Opened()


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

    The turn reads its window and the selection loaded with the `Customer`, runs the model with
    the day of its own message and the customer's name, and stages its entries, each taking
    the next `seq`, and all the one time read after the turn's last model request, read again
    on a rerun. The records of the pending selection come first (`selection.close`): a choice
    passed on names the request's id, and a choice set in this turn is recorded as the
    `Customer`'s pending selection with the `seq` of its record. Then the model's words are
    stored as the `agent` entry, with one `sent` item for each request staged by a staging
    tool, in the order of the calls. At the limit of model requests, the record of the turn
    failed is the turn's one entry of its own, and nothing staged or set by the turn stands: a
    selection loaded ends there, as at any entry (`stage`). A model call that raises fails the
    activation, and the event is delivered again: the message is stored already. An event
    naming a `seq` with no stored message, or an entry of the Front Desk, is a poison pill.
    """
    customer: Customer = activation.state
    count = customer.message_count
    try:
        window = await history.window(opened.messages, customer.customer_id, request.seq, count)
    except LookupError as missing:
        raise PoisonPill(f"{activation.event.type} {activation.event.id}: {missing}") from missing
    (own,) = [message for message in window if message["seq"] == request.seq]
    held = await selection.loaded(opened.messages, customer, own)
    turn_deps = agent.Turn(
        customer=customer,
        trips=opened.trips,
        messages=opened.messages,
        anchor=activation.event.id,
        day=day_of(own),
        sent=datetime.fromisoformat(own["created_at"]),
        seq=request.seq,
        earliest=window[0]["seq"],
        count=count,
        selection=selection.Pending(held),
    )
    reply = await agent.converse(turn_deps, window, request.seq)
    told = {"channel": "chat", "direction": "outbound", "correlation_id": own["correlation_id"]}
    told["created_at"] = now()  # one reading for the turn's entries, after its last request
    if reply is None:
        stage(activation, **told, **records.turn_failed())
        activation.answer(*announced_all(activation))
        return
    staged = turn_deps.staged
    ids = published_ids(activation, staged)
    chosen = {
        each.trip_id: id
        for each, id in zip(staged, ids)
        if isinstance(each, OptionSelectionRequested)
    }
    selection.close(
        turn_deps.selection, customer, chosen, lambda **record: stage(activation, **told, **record)
    )
    sent = [
        records.sent_item(each, id, taken=turn_deps.taken(each))
        for each, id in zip(staged, ids)
        if not isinstance(each, OptionSelectionRequested)
    ]
    stage(activation, **told, kind="agent", content=reply, sent=sent)
    activation.answer(*announced_all(activation), *staged)


def published_ids(activation: Activation, facts: list[EventContract]) -> list[str]:
    """The id of each fact as the activator publishes it, the facts answered in this order after
    those answered already: the activator's own rule, the component's name, the activating event's
    id, the fact's type, and its place among the facts of that type answered by the
    activation."""
    counts = Counter(binding_of(fact).type for fact in activation.answered)
    ids = []
    for fact in facts:
        event_type = binding_of(fact).type
        ids.append(
            derived_id(
                activation.activator.source, activation.event.id, event_type, counts[event_type]
            )
        )
        counts[event_type] += 1
    return ids


def announced(entry: Message) -> ChatFrontDeskSent:
    """The event announcing a customer-facing entry stored on chat."""
    return ChatFrontDeskSent(
        customer_id=entry.customer_id, seq=entry.seq, text=entry.content, kind=entry.kind
    )


def announced_all(activation: Activation) -> list[ChatFrontDeskSent]:
    """The events announcing each customer-facing entry staged by the activation, in order."""
    return [
        announced(entry)
        for entry in activation.staged
        if isinstance(entry, Message) and entry.kind in CUSTOMER_FACING
    ]


def day_of(message: dict) -> date:
    """The day of a stored message: the date in UTC of its `created_at`."""
    return datetime.fromisoformat(message["created_at"]).astimezone(UTC).date()


def store(activation: Activation, request: ChatCustomerSent) -> None:
    """The customer's message, stored with the next `seq`, the event's `time` as stamped by the
    chat channel, and the event's correlation id; then `ChatCustomerReceived`. An event whose
    `time` is missing or holds no offset is a poison pill, since no message is stored without
    the moment of its sending."""
    time = request.attributes_.time
    if time is None or time.utcoffset() is None:
        event = activation.event
        raise PoisonPill(f"{event.type} {event.id} holds no time with an offset: {time}")
    message = stage(
        activation,
        channel="chat",
        direction="inbound",
        kind="customer",
        content=request.text,
        correlation_id=correlation_of(request),
        created_at=request.attributes_.time,
    )
    activation.answer(ChatCustomerReceived(customer_id=message.customer_id, seq=message.seq))


async def tell(activation: Activation, fact: EventContract) -> None:
    """The fact told on the channel of the customer's message starting its workflow, in a record
    naming the event consumed."""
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
    record = records.fact_received(fact, activation.event.id)
    stage(
        activation,
        channel="chat",
        direction="outbound",
        correlation_id=correlation_id,
        created_at=now(),
        **record,
    )
    activation.answer(*announced_all(activation))


def stage(activation: Activation, **written) -> Message:
    """A new entry of the customer's conversation, numbered from the `Customer`'s count, and
    staged for the commit. Every caller names its `kind`. An entry of a customer-facing kind
    (`CUSTOMER_FACING`) ends the pending selection set by an earlier activation: the record of
    its ending (`later_entry`) is staged first, on the entry's channel, with its time and its
    correlation id."""
    customer: Customer = activation.state
    if written["kind"] in CUSTOMER_FACING and selection.held_over(customer, activation.staged):
        heading = {key: written[key] for key in ("channel", "direction", "correlation_id")}
        stage(activation, **heading, created_at=written["created_at"], **selection.ended(customer))
    customer.message_count += 1
    message = Message(customer_id=customer.customer_id, seq=customer.message_count, **written)
    activation.create(message)
    return message


def correlation_of(event: EventContract) -> str:
    """The event's workflow: its correlation id, or its own id where it starts one."""
    attributes = event.attributes_
    return str(getattr(attributes, "correlationid", None) or attributes.id)
