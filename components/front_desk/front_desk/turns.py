"""The Front Desk's handler: one coroutine, dispatching on the class of the event activating it.

- A customer's chat message is stored, as a `customer` entry with the next `seq`, and answered
  by `ChatCustomerReceived`, so that the message is in the store before any model runs. An event
  whose `time` is missing or holds no offset is a poison pill: it fails the same way on every
  delivery.
- `ChatCustomerReceived` is handled by the model turn: the stored message is answered with the
  window of the conversation, and the turn stages its entries, each with the next `seq` and
  each announced by its own `ChatFrontDeskSent`: first its records (a choice sent, a choice
  awaiting), then the model's words as an `agent` entry holding one `sent` item for each
  request staged by a staging tool, followed by the requests themselves. A turn restating a
  selection records the pending selection with the `seq` of the record of the choice awaiting.
  At the limit of model requests, the turn's one entry is the record of the turn failed. No
  code reads the model's words, and code writes no line for a request: the model tells it, and
  the channel marks it from the `sent` item. An event naming a `seq` with no stored message, or
  an entry of the Front Desk, is a poison pill; one naming a message stored beyond the window's
  read fails plainly, and is delivered again.
- A fact of another context is told on the channel of the customer's message starting its
  workflow, found by the routing lookup, as one record of the fact received and its
  `*FrontDeskSent` event. A workflow started by no stored message (a trip opened by a script)
  is told on no channel.

Every entry is staged on the activation, and every event handed to its `answer`: the activator
commits the `Customer`, whose version rises by one in every activation, with the entries
created in the same transaction, and publishes after the commit. An event id held by an entry
is computed here by the activator's own rule (`published_ids`), so it names the event
published.
"""

import copy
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

from . import agent, history, records
from .customer import Customer, PendingSelection
from .messages import Message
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

    The turn reads its window, runs the model with the day of its own message and the
    customer's name, and stages its entries, each taking the next `seq`, and all the one time
    read after the turn's last model request, read again on a rerun. A choice passed on is told
    in a record of the choice sent, naming the request's id; a choice restated in a record of
    the choice awaiting, and the pending selection is recorded with that record's `seq`. Then
    the model's words are stored as the `agent` entry, with one `sent` item for each request
    staged by a staging tool, in the order of the calls. At the limit of model requests, the
    record of the turn failed is the turn's one entry, nothing staged by the turn is sent, and
    the pending selection is put back as it stood before the turn. A model call that raises
    fails the activation, and the event is delivered again: the message is stored already. An
    event naming a `seq` with no stored message, or an entry of the Front Desk, is a poison
    pill.
    """
    customer: Customer = activation.state
    count = customer.message_count
    try:
        window = await history.window(opened.messages, customer.customer_id, request.seq, count)
    except LookupError as missing:
        raise PoisonPill(f"{activation.event.type} {activation.event.id}: {missing}") from missing
    (own,) = [message for message in window if message["seq"] == request.seq]
    pending = copy.deepcopy(customer.pending_selection)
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
        held=copy.deepcopy(pending),
    )
    reply = await agent.converse(turn_deps, window, request.seq)
    told = {"channel": "chat", "direction": "outbound", "correlation_id": own["correlation_id"]}
    told["created_at"] = now()  # one reading for the turn's entries, after its last request
    if reply is None:
        customer.pending_selection = pending
        entry = stage(activation, **told, **records.turn_failed())
        activation.answer(announced(entry))
        return
    staged = turn_deps.staged
    ids = published_ids(activation, staged)
    entries = []
    for request_staged, id in zip(staged, ids):
        if isinstance(request_staged, OptionSelectionRequested):
            chosen = records.choice_sent(request_staged, id, pending.restatement_seq)
            entries.append(stage(activation, **told, **chosen))
    restated = turn_deps.restated
    if restated is not None:
        awaiting = stage(activation, **told, **records.choice_awaiting(restated))
        entries.append(awaiting)
        customer.pending_selection = PendingSelection(
            trip_id=restated.trip_id,
            proposal=restated.proposal,
            rank=restated.rank,
            restatement_seq=awaiting.seq,
        )
    sent = [
        records.sent_item(each, id, taken=turn_deps.taken(each))
        for each, id in zip(staged, ids)
        if not isinstance(each, OptionSelectionRequested)
    ]
    words = stage(activation, **told, kind="agent", content=reply, sent=sent)
    entries.append(words)
    activation.answer(*[announced(entry) for entry in entries], *staged)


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
    entry = stage(
        activation,
        channel="chat",
        direction="outbound",
        correlation_id=correlation_id,
        created_at=now(),
        **record,
    )
    activation.answer(announced(entry))


def stage(activation: Activation, **written) -> Message:
    """A new entry of the customer's conversation, numbered from the `Customer`'s count, and
    staged for the commit. Its `kind` is named by every caller: the class refuses an entry
    with none."""
    customer: Customer = activation.state
    customer.message_count += 1
    message = Message(customer_id=customer.customer_id, seq=customer.message_count, **written)
    activation.create(message)
    return message


def correlation_of(event: EventContract) -> str:
    """The event's workflow: its correlation id, or its own id where it starts one."""
    attributes = event.attributes_
    return str(getattr(attributes, "correlationid", None) or attributes.id)
