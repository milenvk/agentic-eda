"""The Front Desk's handler: one coroutine, dispatching on the class of the event activating it.

- A customer's message, on the chat or by SMS, is stored, as a `customer` entry with the next
  `seq` on the channel of its event's class (`STORED_ON`), and answered by `MessageReceived`, so
  that the message is in the store before any model runs. An event whose `time` is missing or
  holds no offset is an invalid event: it fails the same way on every delivery.
- `MessageReceived` is handled by the model turn: every message of the customer stored and
  not yet answered is answered with the view of its window (`history.view`), the model's real
  history, and the turn stages its entries, each with the next `seq`: first its records of the
  pending selection (a choice sent, ended or awaiting, `selection.close`), then its calls as made in
  one `run` entry, hidden from the customer, then the model's words as an `agent` entry holding one
  `sent` item for each request staged by a staging tool, then the record of what was sent for each
  new trip and each change staged, and the one line of a suggestion taken reopening an approved
  trip (`shown.py`), followed by the requests themselves. Every entry of the turn is on the
  channel of the newest message answered, where the customer is, whatever the channels of the
  others. Each customer-facing entry is announced by an event of its own, by its channel
  (`ANNOUNCED`): `ChatFrontDeskSent` or `SmsFrontDeskSent`. At the limit of model requests,
  and where the route refuses a request of the turn as a request, the turn's one entry of its own is
  the record of the turn failed, and no `run` entry is stored. No code reads the model's words: the
  channel marks each request from its `sent` item, and code writes what a new trip or a change
  holds from the staging tool's answer. An event naming a `seq` with no stored message, or an entry
  of the Front Desk, is an unprocessable event; one naming a message stored beyond the window's
  read fails plainly, and is delivered again.
- A fact of another context is told on the channel of the Front Desk's own reply in the fact's
  workflow, the `agent` entry of the turn sending the request, found by the routing lookup, as one
  record of the fact received, written in the form of that channel, and its `*FrontDeskSent` event.
  A fact of a workflow with no such entry (a trip opened by a script) is told on no channel.

A channel with no event announcing an entry (email, until Chapter 5) raises, in a turn and in the
telling of a fact (`channel_of`).

An entry of a customer-facing kind (`messages.CUSTOMER_FACING`) ends a pending selection set by
an earlier activation, in the one function staging entries (`stage`): the record of its ending
is staged just before the entry, so no writer of an entry can leave it out.

Every entry is staged on the activation, and every event handed to its `answer`: the activator
commits the `Customer`, whose version rises by one in every activation, with the entries
created in the same transaction, and publishes after the commit. An event id held by an entry
is the id the activation gives the fact before its publishing (`Activation.ids_of`), the
activator's own rule, so it names the event published.
"""

from collections.abc import Callable
from datetime import UTC, date, datetime

from agentic_eda import eda
from agentic_eda.activator import Activation
from agentic_eda.broker import InvalidEventFormat, UnprocessableEvent
from agentic_eda.contracts import EventContract
from agentic_eda import envelope
from agentic_eda.state_view import StateView
from travel_agency.events.customer import (
    FORMS,
    Channel,
    ChatCustomerSent,
    ChatFrontDeskSent,
    MessageReceived,
    SmsCustomerSent,
    SmsFrontDeskSent,
)

from . import adapter, agent, history, notifications, records, selection, shown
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


# The channel of a customer's message, by the class of its event.
STORED_ON: dict[type[EventContract], Channel] = {
    ChatCustomerSent: "chat",
    SmsCustomerSent: "sms",
}


def on_chat(entry: Message, customer: Customer) -> ChatFrontDeskSent:
    return ChatFrontDeskSent(
        customer_id=entry.customer_id, seq=entry.seq, text=entry.content, kind=entry.kind
    )


def by_sms(entry: Message, customer: Customer) -> SmsFrontDeskSent:
    return SmsFrontDeskSent(
        customer_id=entry.customer_id,
        seq=entry.seq,
        to_phone=customer.phone,
        text=entry.content,
        kind=entry.kind,
    )


# The event announcing a customer-facing entry, by the entry's channel, built from the entry and
# its customer.
ANNOUNCED: dict[Channel, Callable[[Message, Customer], EventContract]] = {
    "chat": on_chat,
    "sms": by_sms,
}


def channel_of(row: dict) -> Channel:
    """The channel of a stored row, for the entries told where it stands: the newest message
    answered by a turn, or the reply of a fact's workflow. A channel with no event announcing an
    entry raises, before a model is asked for a reply reaching nobody."""
    channel = row["channel"]
    if channel not in ANNOUNCED:
        raise ValueError(f"no event announces an entry on the channel {channel!r}")
    return channel


async def handle(request: EventContract) -> None:
    """The activation of each class consumed, each named: a customer's message on each channel
    (`STORED_ON`), the event of its storing, and each fact told (`notifications.DESKS`). Any other
    class raises."""
    if type(request) in STORED_ON:
        store(eda.activation(), request)
    elif isinstance(request, MessageReceived):
        await turn(eda.activation(), request)
    elif type(request) in notifications.DESKS:
        await tell(eda.activation(), request)
    else:
        raise TypeError(f"no handling of {type(request).__name__}")


async def turn(activation: Activation, request: MessageReceived) -> None:
    """The model turn triggered by the stored message `request.seq`, answering every message of
    the customer not yet answered, in one reply, on the channel of the newest of them.

    A message at or below the `Customer`'s answered mark was answered by an earlier turn: its
    activation answers `Nothing`, with no model call, no row and no event. Otherwise the turn reads
    its window (`history.window`): the messages above the mark, up to the newest stored when it
    runs, and the log before them. A message sent while the turn runs is stored when the turn ends,
    since the customer's events run one after another, and the next turn answers it. The turn runs
    the model on the window's view (`history.view`) with the day of the newest message answered,
    the customer's name, and the channel of that message with its form, and stages its entries, each
    taking the next `seq`, all on the channel of that message (a waiting message of another channel
    gets no entry on its own) and all with the activating event's correlation id, as the activator
    gives it to every event of the turn, the activating message's `seq` as their turn (`turn`), and
    the one time read after the turn's last model request, read again on a rerun; its closing entry,
    its words or the record of the turn failed, names the messages answered (`answers`), and it sets
    the answered mark to the newest of them, in the same commit. The selection loaded may be sent
    only where every message answered came after its record. The records of the pending selection
    come first (`selection.close`): a choice passed on names the request's id, and a choice set in
    this turn is recorded as the `Customer`'s pending selection with the `seq` of its record. Then
    the turn's calls are stored as made in its `run` entry (none for a turn with no call), each call
    naming the records written from it and the later call replacing its request, and the model's
    words as the `agent` entry, with one `sent` item for each request staged by a staging tool, in
    the order of the calls; then, in the same order, the record of what was sent for each new trip
    and change staged, and for a suggestion taken reopening an approved trip, from the staging
    tool's content (`shown.record`). At the limit of model requests, and on a request refused by the
    route as a request (`model.REFUSED_AS_A_REQUEST`), the record of the turn failed is the turn's
    one entry of its own, and nothing staged or set by the turn stands: a selection loaded ends
    there, as at any entry (`stage`). A model call raising any other error fails the activation, and
    the event is delivered again: the message is stored already. An event naming a `seq` with no
    stored message, or an entry of the Front Desk, is an unprocessable event.
    """
    customer: Customer = activation.state
    if request.seq <= customer.answered_seq:
        answered = f"message {request.seq} was answered by a turn up to {customer.answered_seq}"
        activation.answer(eda.Nothing(reason=answered))
        return
    count = customer.message_count
    try:
        window = await history.window(
            opened.messages, customer.customer_id, request.seq, count, customer.answered_seq
        )
    except LookupError as missing:
        raise UnprocessableEvent(f"{activation.event.type} {activation.event.id}: {missing}") from missing  # fmt: skip
    newest = window.unanswered[-1]
    channel = channel_of(newest)
    viewed = history.view(window.rows, frozenset(agent.tools.tools))
    held = await selection.loaded(opened.messages, customer, earliest_of(window.unanswered))
    turn_deps = agent.Turn(
        customer=customer,
        trips=opened.trips,
        messages=opened.messages,
        anchor=activation.event.id,
        day=day_of(newest),
        newest=history.Logged.of(newest),
        told=history.told_in(window.rows),
        earliest=window.rows[0]["seq"],
        count=count,
        channel=channel,
        form=FORMS[channel],
        selection=selection.Pending(held),
    )
    ran = await agent.converse(turn_deps, viewed)
    customer.answered_seq = newest["seq"]
    answers = [message["seq"] for message in window.unanswered]
    told = {"channel": channel, "direction": "outbound", "correlation_id": correlation_of(request)}
    told["turn"] = request.seq  # the activating message names the turn on each of its rows
    told["created_at"] = now()  # one reading for the turn's entries, after its last request
    if ran.failed:  # at the limit, or a request refused by the route as a request
        stage(activation, **told, **records.turn_failed(answers))
        activation.answer(*announced_all(activation))
        return
    staged = [each.request for each in turn_deps.staged]
    ids = activation.ids_of(staged)
    chosen = {
        each.request.trip_id: id for each, id in zip(turn_deps.staged, ids) if each.kind == "choice"
    }
    written: dict[str, list[int]] = {}  # by the id of a call, its records' `seq`

    def recorded(call: str, **record) -> Message:
        entry = stage(activation, **told, **record)
        written.setdefault(call, []).append(entry.seq)
        return entry

    selection.close(turn_deps.selection, customer, chosen, recorded)
    steps = adapter.steps(ran.new, agent.TOOL_CLASSES, written, turn_deps.replaced)
    if steps:
        stage(activation, **told, kind="run", content="", steps=steps)
    sent = [
        records.sent_item(each.request, each.kind, id)
        for each, id in zip(turn_deps.staged, ids)
        if each.kind != "choice"
    ]
    stage(activation, **told, kind="agent", content=ran.words, sent=sent, answers=answers)
    for each in turn_deps.staged:
        if each.kind == "choice":  # told by its record of the choice sent
            continue
        record = shown.record(each.request, each.kind, each.content)
        if record is not None:
            stage(activation, **told, **record)
    activation.answer(*announced_all(activation), *staged)


def earliest_of(messages: list[dict]) -> dict:
    """The messages answered as one, for the selection's comparison: the `seq` of the first,
    and the earliest `created_at` among them, so a selection held is sent only where every one
    of them came after its record."""
    earliest = min(messages, key=lambda message: datetime.fromisoformat(message["created_at"]))
    return {"seq": messages[0]["seq"], "created_at": earliest["created_at"]}


def announced_all(activation: Activation) -> list[EventContract]:
    """The events announcing each customer-facing entry staged by the activation, in order, each
    by its entry's channel."""
    return [
        ANNOUNCED[entry.channel](entry, activation.state)
        for entry in activation.staged
        if isinstance(entry, Message) and entry.kind in CUSTOMER_FACING
    ]


def day_of(message: dict) -> date:
    """The day of a stored message: the date in UTC of its `created_at`."""
    return datetime.fromisoformat(message["created_at"]).astimezone(UTC).date()


def store(activation: Activation, request: EventContract) -> None:
    """The customer's message, stored with the next `seq` on the channel of its event's class,
    the event's `time` as stamped by that channel, and the event's correlation id; then
    `MessageReceived`, naming the channel. An event whose `time` is missing or holds no offset
    is an invalid event, since no message is stored without the moment of its sending."""
    time = request.attributes_.time
    if time is None or time.utcoffset() is None:
        event = activation.event
        raise InvalidEventFormat(f"{event.type} {event.id} holds no time with an offset: {time}")
    message = stage(
        activation,
        turn=None,
        channel=STORED_ON[type(request)],
        direction="inbound",
        kind="customer",
        content=request.text,
        correlation_id=correlation_of(request),
        created_at=request.attributes_.time,
    )
    activation.answer(
        MessageReceived(customer_id=message.customer_id, seq=message.seq, channel=message.channel)
    )


async def tell(activation: Activation, fact: EventContract) -> None:
    """The fact told on the channel of the Front Desk's reply in its workflow, in that channel's
    form (`FORMS`) and in a record naming the event consumed: the outcome of a request is told where
    the customer was told that the request was sent. A workflow with no reply is told on no
    channel."""
    customer: Customer = activation.state
    correlation_id = correlation_of(fact)
    replied = await history.routing(opened.messages, customer.customer_id, correlation_id)
    if replied is None:
        reason = f"no reply of the Front Desk stands in workflow {correlation_id}"
        activation.answer(eda.Nothing(reason=reason))
        return
    channel = channel_of(replied)
    record = records.fact_received(fact, activation.event.id, FORMS[channel])
    stage(
        activation,
        turn=None,
        channel=channel,
        direction="outbound",
        correlation_id=correlation_id,
        created_at=now(),
        **record,
    )
    activation.answer(*announced_all(activation))


def stage(activation: Activation, *, turn: int | None, **written) -> Message:
    """A new entry of the customer's conversation, numbered from the `Customer`'s count, and
    staged for the commit. Every caller names its `kind`, and the turn writing it (`turn`, the
    `seq` of the turn's activating message), None where no turn writes it. An entry of a
    customer-facing kind (`CUSTOMER_FACING`) ends the pending selection set by an earlier
    activation: the record of its ending (`later_entry`) is staged first, on the entry's
    channel, with its time, its correlation id and its turn."""
    customer: Customer = activation.state
    if written["kind"] in CUSTOMER_FACING and selection.held_over(customer, activation.staged):
        heading = {key: written[key] for key in ("channel", "direction", "correlation_id")}
        ended = selection.ended(customer)
        stage(activation, turn=turn, **heading, created_at=written["created_at"], **ended)
    customer.message_count += 1
    message = Message(
        customer_id=customer.customer_id, seq=customer.message_count, turn=turn, **written
    )
    activation.create(message)
    return message


def correlation_of(event: EventContract) -> str:
    """The event's workflow, by the library's one rule (`envelope.correlation_of`), the rule of
    every event the activator publishes in answer to it."""
    return envelope.correlation_of(event.attributes_)
