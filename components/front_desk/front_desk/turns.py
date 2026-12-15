"""The Front Desk's handler: one coroutine, dispatching on the class of the event activating it.

- A customer's chat message is stored, as a `Message` with the next `seq`, and answered by
  `ChatCustomerReceived`, so that the message is in the store before any model runs. An event
  whose `time` is missing or holds no offset is a poison pill: it fails the same way on every
  delivery.
- `ChatCustomerReceived` is handled by the model turn: the stored message is answered with the
  window of the conversation, and the reply is stored as an outbound `Message` with the next
  `seq` and published as `ChatFrontDeskSent`, followed by the requests staged by the turn. The
  reply opens with one line of code's own for each request staged by the turn, quoting the
  tool's own fields, then the model's words; a turn restating a selection replies with code's
  restatement in place of the model's words, and records the pending selection with the
  restatement's `seq`. The stored reply keeps code's texts and the model's words apart, in
  fields set here (`Message.code_parts` and `Message.model_words`), so the model never reads
  code's texts as its own words. No code reads the model's words: a line quotes them, and
  decides nothing from them. An event naming a `seq` with no stored message, or a message of
  the Front Desk, is a poison pill; one naming a message stored beyond the window's read fails
  plainly, and is delivered again.
- A fact of another context is told on the channel of the customer's message starting its
  workflow, found by the routing lookup, as one outbound `Message` and its `*FrontDeskSent`
  event, wholly code's text. A workflow started by no stored message (a trip opened by a
  script) is told on no channel.

Every `Message` is staged on the activation, and every event handed to its `answer`: the
activator commits the `Customer`, whose version rises by one in every activation, with the
messages created in the same transaction, and publishes after the commit.
"""

import copy
from datetime import UTC, date, datetime

from agentic_eda import eda
from agentic_eda.activator import Activation
from agentic_eda.broker import PoisonPill
from agentic_eda.contracts import EventContract
from agentic_eda.state_view import StateView
from travel_agency.events.booking import (
    OptionSelectionRequested,
    ProposalRejectionRequested,
    TripChangeRequested,
    TripRequested,
)
from travel_agency.events.customer import (
    ChatCustomerReceived,
    ChatCustomerSent,
    ChatFrontDeskSent,
)
from travel_agency.events.destination import InspirationRequested
from travel_agency.events.support import SupportRequested
from travel_agency.reference import proposal_reference, trip_reference

from . import agent, history, notifications
from .customer import Customer, PendingSelection
from .messages import CodePart, Message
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
    on a rerun. Each request staged by the turn is told in a line written by code, in the order
    of the calls, before the model's words; where the turn restated a selection, code's
    restatement stands in place of the model's words, and the pending selection is recorded
    with its `seq`. At the limit of model requests, code's sentence is the reply, nothing
    staged by the turn is sent, and the pending selection is put back as it stood before the
    turn. The reply is stored with its parts apart: each of code's texts with the call showing
    it in a later window (a line with the call of the tool staging its request, a restatement
    with the call of `propose_selection`, the reply at the limit with the call of the agency's
    system), and the model's words, None where code's restatement or sentence stands in their
    place. A model call that raises fails the activation, and the event is delivered again: the
    message is stored already. An event naming a `seq` with no stored message, or a message of
    the Front Desk, is a poison pill.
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
    staged, restated = turn_deps.staged, turn_deps.restated
    if reply is None:
        staged, restated = [], None
        parts, words = [CodePart(tool=agent.AGENCY_SYSTEM, text=AT_THE_LIMIT)], None
        reply = AT_THE_LIMIT
        customer.pending_selection = pending
    else:
        parts = [line_part(each, turn_deps.notes_of(each)) for each in staged]
        words = reply if restated is None else None
        if restated is not None:
            named = proposal_reference(restated.trip_id, restated.proposal)
            arguments = {"proposal_reference": named, "rank": restated.rank}
            parts.append(
                CodePart(tool="propose_selection", arguments=arguments, text=restated.text)
            )
        said = restated.text if restated is not None else reply
        reply = told_with(said, [part.text for part in parts[: len(staged)]])
    message = stage(
        activation,
        channel="chat",
        direction="outbound",
        content=reply,
        correlation_id=own["correlation_id"],
        created_at=now(),
        code_parts=parts,
        model_words=words,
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


def told_with(said: str, lines: list[str]) -> str:
    """The reply of a turn: code's lines, one under the other, then a blank line and the words
    said (the model's, or code's restatement); the words alone where no request was staged."""
    return "\n\n".join(["\n".join(lines), said]) if lines else said


def passed_on(request: EventContract, held: agent.Change | agent.Rejection | None = None) -> str:
    """The line telling the customer of a request staged by the turn, written by code: the
    model's words never tell it. The line says what was asked, quoting the tool's own fields as
    given (the reason of a change or a rejection, the summary of a request for help, the label
    of a suggestion taken, the origin of a request for ideas), and reads none of them. `held`
    holds the notes of the tools' answers about a change or a rejection, told in its line."""
    match request:
        case OptionSelectionRequested():
            named = proposal_reference(request.trip_id, request.proposal)
            told = f"the booking desk: your choice of option {request.rank} of proposal {named}"
        case ProposalRejectionRequested():
            named = proposal_reference(request.trip_id, request.proposal)
            told = f'the booking desk: your rejection of proposal {named} ("{request.reason}")'
        case TripChangeRequested():
            named = trip_reference(request.trip_id)
            taken = held.taken if isinstance(held, agent.Change) else None
            reasons = held.reasons if isinstance(held, agent.Change) else []
            if taken is not None:
                told = f'the booking desk: your choice of suggestion "{taken}" for trip {named}'
            else:
                quoted = " and ".join(f'"{reason}"' for reason in reasons or [request.reason])
                told = f"the booking desk: your change of trip {named} ({quoted})"
        case TripRequested():
            told = "the booking desk: your request for a new trip"
        case SupportRequested():
            told = f'the support desk: your request for help ("{request.summary}")'
        case InspirationRequested():
            told = f"the destination desk: your request for ideas for a trip from {request.origin}"
        case _:
            raise TypeError(f"no line tells a {type(request).__name__}")
    return " ".join([f"Passed on to {told}.", *(notes(held) if held else [])])


def line_part(request: EventContract, held: agent.Change | agent.Rejection | None) -> CodePart:
    """Code's line telling a request staged by the turn, with the call showing it in the
    model's window: the tool staging the request, and the arguments rebuilt from the request's
    own fields and the notes held, never from words. A call staging a new trip or a change is
    shown with the fields quoted by its line and the customer's words about wishes, and not
    with its lists, held by the request's requirements and not by the call."""
    match request:
        case OptionSelectionRequested():
            tool, arguments = "confirm_selection", {}
        case ProposalRejectionRequested():
            named = proposal_reference(request.trip_id, request.proposal)
            tool = "reject_proposal"
            arguments = {"proposal_reference": named, "reason": request.reason}
        case TripChangeRequested() if isinstance(held, agent.Change) and held.taken is not None:
            tool = "take_suggestion"
            named = trip_reference(request.trip_id)
            arguments = {"trip_reference": named, "suggestion": held.suggestion}
        case TripChangeRequested():
            named = trip_reference(request.trip_id)
            tool, arguments = "change_trip", {"trip": named, "reason": request.reason}
            if request.preferences:
                arguments["wishes"] = request.preferences
        case TripRequested():
            tool = "request_trip"
            arguments = {"wishes": request.preferences} if request.preferences else {}
        case SupportRequested():
            tool = "request_support"
            arguments = {"summary": request.summary, "details": request.details}
            if request.trip_id is not None:
                arguments["trip_reference"] = trip_reference(request.trip_id)
        case InspirationRequested():
            tool = "request_inspiration"
            arguments = {
                "preferences": request.preferences,
                "budget_usd": request.budget_usd,
                "origin": request.origin,
            }
        case _:
            raise TypeError(f"no tool stages a {type(request).__name__}")
    return CodePart(tool=tool, arguments=arguments, text=passed_on(request, held))


def notes(held: agent.Change | agent.Rejection) -> list[str]:
    """The notes of the tools' answers about a change, for the customer: the items leaving with
    it, worded as code's messages word them, the budgets leaving with it, and the approved trip
    reopened by it; and, for a change or a rejection, each part of a later call not sent."""
    said = []
    if isinstance(held, agent.Change):
        if held.items_left:
            left = "; ".join(notifications.an_item(item) for item in held.items_left)
            said.append(f"Leaving the trip with it: {left}.")
        said += [
            f"Dropped with it: the budget on {covered}, since no item covered by it is on the "
            "trip any more."
            for covered in held.budgets_left
        ]
        if held.reopens:
            named = trip_reference(held.request.trip_id)
            said.append(
                f"Trip {named} was approved: this change reopens it, so you choose an option "
                "again once the new options are proposed."
            )
    said += [
        f"Not sent: {part}, to be said again once the booking desk has answered."
        for part in held.not_sent
    ]
    return said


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
        code_parts=[notifications.part(fact)],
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
