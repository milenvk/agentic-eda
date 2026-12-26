"""ChatChannel: the web chat between a customer's browser and the agency.

Four routes: the page; a customer's stored entries; a customer's message, posted; and the
socket, which carries a customer's messages in and the chat's stored entries out. A customer's
message becomes the event `customer.ChatCustomerSent`, keyed by the customer, under an id
generated from the customer and the page's `client_msg_id`, so a message posted twice is one
event. A message holding a character outside the allowed ones (`travel_agency.characters`) is
refused, with 422 on the route and 1007 on the socket, so no character refused by a store
reaches an event. An entry of the conversation, the customer's own or the Front Desk's, reaches
the socket in two steps: the replica receiving its event (`customer.MessageReceived`,
`customer.ChatFrontDeskSent`) signals the entry's `seq` on the relay, and every replica holding
a socket of that customer reads the stored row and sends the entry's frame. So a message sent
from one open page shows in each of the customer's others. The conversation is one across the
channels, and the chat shows its own entries alone: a message of another channel is skipped by
the event's `channel`, and the rows are read by theirs.

The frame is one shape on the socket and on the stored-messages route, built by `entry` from
the row's fields: `{seq, kind, text}`, a record's `parts` and an `agent` entry's `sent` items,
and no event type and no event id, since the chat shows no events. On the sending page's
socket a message's frame also names its `client_msg_id`, so the page finds the element shown
already; no stored row holds the id, and the socket keeps it until the frame is
sent (`serve`). A row of a hidden kind, a
turn's calls, is sent on no route, and a row of no kind or of a kind in neither table raises
(`SHOWN`, `HIDDEN`), as does a row naming a desk, a request or a source outside the customer
context's contracts. The channel reads the Front Desk's tables `customers` and `messages`
through `StateView`, as plain values, and only the fields named for it: of a customer,
`customer_id` and `web_account_id`; of a message, `customer_id`, `channel`, `seq`, `kind`,
`content`, `correlation_id`, a record's `parts`, and of each `sent` item its `desk`, `request`
and `reference`. It imports no class of the Front Desk, calls no model, and reads no trip.
"""

import asyncio
import json
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Literal, get_args

from agentic_eda import connect, console
from agentic_eda.broker import EventBroker, PoisonPill, WireEvent
from agentic_eda.contracts import EventContract, read_tolerantly
from agentic_eda.delivery import delivering
from agentic_eda.publishing import derived_id, publish_fact
from agentic_eda.state_view import StateView
from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, Response
from pydantic import AfterValidator, BaseModel, Field, ValidationError, model_validator
from starlette.websockets import WebSocketState
from travel_agency.characters import allowed_characters
from travel_agency.event_types import CHAT_CUSTOMER_SENT, CHAT_FRONT_DESK_SENT, MESSAGE_RECEIVED
from travel_agency.events.customer import (
    SENT_TO,
    Channel,
    ChatCustomerSent,
    ChatFrontDeskSent,
    Desk,
    MessageReceived,
    RequestSent,
    Source,
    WishShown,
)

from . import page
from .live_relay import LiveRelay
from .postgres_live_relay import PostgresLiveRelay

NAME = os.environ["COMPONENT_NAME"]
CUSTOMERS, MESSAGES = "customers", "messages"  # the Front Desk's tables, in its schema
CHAT: Channel = "chat"  # this channel, as named by a stored message and by its event
TYPING = {"typing": True}  # the signal of a reply being prepared, with no text
log = logging.getLogger(NAME)

console.configure_logging()


class CustomerDirectory:
    """The registered customers, read through a view of the Front Desk's table `customers`."""

    def __init__(self, view: StateView) -> None:
        self._view = view

    async def resolve_web_account(self, web_account_id: str) -> int | None:
        """The id of the customer holding this web account, or None for an unknown account."""
        found = await self._view.find(web_account_id=web_account_id, last=1)
        return found[0]["customer_id"] if found else None


class Opened:
    """The ports, opened by the app's lifespan. A test sets ports of its own."""

    broker: EventBroker | None = None
    directory: CustomerDirectory | None = None
    messages: StateView | None = None
    relay: LiveRelay | None = None


opened = Opened()


def channel(customer_id: int) -> str:
    """The relay's channel of one customer's sockets."""
    return f"chat:{customer_id}"


Typed = Annotated[str, Field(min_length=1), AfterValidator(allowed_characters)]


class Sent(BaseModel):
    """A customer's message from the page, posted or sent as a frame on the socket: both fields
    filled, and each holding allowed characters alone."""

    client_msg_id: Typed
    text: Typed


class Posted(BaseModel):
    """The id of the event published for a posted message, which is also its correlation id."""

    id: str


class Part(BaseModel):
    """One part of a record's text: code's own, or a free text named by `quoted_from`, one of the
    sources of the contracts (a desk, or the request, for a party's name in the record of what
    was sent). `wish` says that the part is a wish not met, shown by the page's mark."""

    text: str
    quoted_from: Source | None = None
    wish: WishShown | None = None


class SentItem(BaseModel):
    """A request sent by the turn of an `agent` entry, by its fields alone: the page writes its
    marker from them. The request's event is not shown. The pair of `desk` and `request` is one
    set by the Front Desk (`SENT_TO`), each with its row in the page's table of markers."""

    desk: Desk
    request: RequestSent
    reference: str | None = None

    @model_validator(mode="after")
    def set_by_the_front_desk(self) -> "SentItem":
        if SENT_TO[self.request] != self.desk:
            raise ValueError(f"the request {self.request} is sent to the {SENT_TO[self.request]}")
        return self


# The kinds of the Front Desk's entries, as the channel shows them: each shown kind has its own
# element on the page, and a turn's calls are hidden from the customer. The channel imports no
# class of the Front Desk's, so this is a second copy of its table of kinds (`PLACEMENTS`, in
# `front_desk/messages.py`), kept by hand: a kind in neither list raises.
Shown = Literal["customer", "agent", "record"]
SHOWN = frozenset(get_args(Shown))
HIDDEN = frozenset({"run"})


class Entry(BaseModel):
    """An entry of the conversation, as the page reads it: the frame of the socket, and an item
    of the stored-messages route. `client_msg_id` is the page's own id of a customer's message,
    named on the sending page's socket and nowhere else."""

    seq: int
    kind: Shown
    text: str
    client_msg_id: str | None = None
    parts: list[Part] | None = None
    sent: list[SentItem] | None = None


class Messages(BaseModel):
    messages: list[Entry]


def entry(row: dict) -> Entry | None:
    """The entry of a stored row, from its fields; None for a row of a hidden kind. A row of no
    kind, or of a kind in neither table, raises: an earlier volume is started anew, and a kind
    added later is never hidden in silence. A desk, a request or a source outside the contracts
    raises too (`SentItem`, `Part`), so the page's tables hold a row for each value of a frame."""
    kind = row.get("kind")
    if kind in HIDDEN:
        return None
    if kind not in SHOWN:
        raise ValueError(f"no showing for an entry of kind {kind!r}")
    if kind == "customer":
        return Entry(seq=row["seq"], kind=kind, text=row["content"])
    if kind == "agent":
        sent = [
            SentItem(desk=item["desk"], request=item["request"], reference=item.get("reference"))
            for item in row.get("sent") or []
        ]
        return Entry(seq=row["seq"], kind=kind, text=row["content"], sent=sent)
    if kind == "record":
        parts = [
            Part(text=p["text"], quoted_from=p.get("quoted_from"), wish=p.get("wish"))
            for p in row["parts"]
        ]
        return Entry(seq=row["seq"], kind=kind, text=row["content"], parts=parts)
    raise ValueError(f"no entry is built for a shown kind {kind!r}")


def frame_of(shown: Entry) -> dict:
    """The entry as JSON, a field left out where it is None."""
    return shown.model_dump(exclude_none=True)


def id_of(customer_id: int, sent: Sent) -> str:
    """The id of a message's event, generated from the customer and `client_msg_id`, so the same
    `client_msg_id` of two customers gives two ids, and a message posted twice gives one."""
    return derived_id(NAME, f"{customer_id}:{sent.client_msg_id}", CHAT_CUSTOMER_SENT, 0)


async def send(customer_id: int, sent: Sent) -> str:
    """Signal the typing indicator to the customer's sockets, then publish the message.

    A lost signal is no fault of the message: a failed signal is logged, and the message is
    published all the same. The correlation id is the event's id (`id_of`): the stored message
    and every fact of its workflow hold it.
    """
    try:
        await opened.relay.publish(channel(customer_id), TYPING)
    except Exception:
        log.warning("the typing signal of customer %s is lost", customer_id, exc_info=True)
    id = id_of(customer_id, sent)
    message = ChatCustomerSent(customer_id=customer_id, client_msg_id=sent.client_msg_id, text=sent.text)  # fmt: skip
    await publish_fact(opened.broker, NAME, message, {"correlationid": id}, id=id)
    return id


def read[E: EventContract](contract: type[E], event: WireEvent) -> E:
    """An event of the Front Desk, read tolerantly, so a field stated by a later build of the
    Front Desk is ignored here."""
    try:
        return read_tolerantly(contract, event.data)
    except ValidationError as invalid:
        raise PoisonPill(f"{event.type} {event.id} holds no message: {invalid}") from invalid


async def signal_stored(stored: MessageReceived | ChatFrontDeskSent) -> None:
    """Signal the `seq` of a stored entry, and never its text, to the customer's sockets on every
    replica."""
    await opened.relay.publish(channel(stored.customer_id), {"seq": stored.seq})


async def message_received(event: WireEvent) -> None:
    """A customer's message is stored: signalled if it is the chat's, by the event's field."""
    received = read(MessageReceived, event)
    if received.channel == CHAT:
        await signal_stored(received)


async def front_desk_sent(event: WireEvent) -> None:
    """An entry of the Front Desk is stored on the chat, and signalled."""
    await signal_stored(read(ChatFrontDeskSent, event))


async def subscribe(broker: EventBroker) -> None:
    await broker.subscribe(MESSAGE_RECEIVED, message_received)
    await broker.subscribe(CHAT_FRONT_DESK_SENT, front_desk_sent)


async def forward(
    socket: WebSocket, customer_id: int, signals: AsyncIterator[dict], posted: dict[str, str]
) -> None:
    """Send the relay's signals for this customer down the socket: the typing indicator as it
    is, and for a `seq`, the frame of the chat's stored entry, if its kind is shown. The frame of
    a message sent on this socket names its `client_msg_id`, taken from `posted` by the row's
    correlation id, the id of the message's event. The entries of its turn hold that correlation
    id too, so the `customer` entry alone is looked up."""
    async for signal in signals:
        if "seq" not in signal:
            await socket.send_json(signal)
            continue
        for row in await opened.messages.find(
            customer_id=customer_id, channel=CHAT, seq=signal["seq"]
        ):
            if (shown := entry(row)) is None:
                continue
            if shown.kind == "customer":
                shown.client_msg_id = posted.pop(row["correlation_id"], None)
            await socket.send_json(frame_of(shown))


async def receive(socket: WebSocket, customer_id: int, posted: dict[str, str]) -> None:
    """Publish each frame from the browser until the browser leaves. A frame other than
    `{client_msg_id, text}`, both of them filled, is refused: the socket is closed with 1007.
    The message is noted in `posted` before it is published, since its stored entry may be
    signalled before the publish returns."""
    async for frame in socket.iter_text():
        try:
            sent = Sent.model_validate_json(frame)
        except ValidationError as invalid:
            log.warning("a frame of customer %s is refused: %s", customer_id, invalid)
            await socket.close(code=status.WS_1007_INVALID_FRAME_PAYLOAD_DATA)
            return
        posted[id_of(customer_id, sent)] = sent.client_msg_id
        await send(customer_id, sent)


async def serve(socket: WebSocket, customer_id: int, signals: AsyncIterator[dict]) -> None:
    """Run both halves of an open socket until either one ends, then stop the other. The two
    share `posted`, the `client_msg_id` of each message sent on this socket and not yet sent back
    as a frame, by its event's id.

    The receiving half ends on its own when the browser leaves or a frame is refused, and the
    socket is closed by then. Any other end, of either half, is a fault: the socket is closed
    with 1011, and the page loads the stored messages again and reconnects.
    """
    posted: dict[str, str] = {}
    forwarding = asyncio.create_task(forward(socket, customer_id, signals, posted))
    receiving = asyncio.create_task(receive(socket, customer_id, posted))
    try:
        await asyncio.wait((forwarding, receiving), return_when=asyncio.FIRST_COMPLETED)
    finally:
        forwarding.cancel()
        receiving.cancel()
        await asyncio.gather(forwarding, receiving, return_exceptions=True)
    if receiving.done() and not receiving.cancelled() and receiving.exception() is None:
        return
    for half in (forwarding, receiving):
        if not half.cancelled():
            log.error("the socket of customer %s ends", customer_id, exc_info=half.exception())
    if socket.application_state == WebSocketState.CONNECTED:
        await socket.close(code=status.WS_1011_INTERNAL_ERROR)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Open the ports while the app runs: the two views, the relay on the database named by
    `STATE_STORE_URL`, and the broker, delivering the Front Desk's two events. A view creates
    nothing: the Front Desk's preparation step creates the tables."""
    async with (
        connect.state_view(NAME, table=CUSTOMERS) as customers,
        connect.state_view(NAME, table=MESSAGES) as messages,
        PostgresLiveRelay(os.environ["STATE_STORE_URL"]) as relay,
        connect.event_broker(NAME) as broker,
    ):
        opened.directory, opened.messages = CustomerDirectory(customers), messages
        opened.relay, opened.broker = relay, broker
        await subscribe(broker)
        async with delivering(broker):
            yield


app = FastAPI(title="ChatChannel", lifespan=lifespan)


@app.exception_handler(RequestValidationError)
async def refused(request: Request, invalid: RequestValidationError) -> Response:
    """A request refused: 422, with its errors written in ASCII alone, since an error echoes the
    input, and a lone surrogate in it has no UTF-8 form."""
    errors = json.dumps({"detail": jsonable_encoder(invalid.errors())}, ensure_ascii=True)
    return Response(errors, status_code=422, media_type="application/json")


async def customer_of(web_account_id: str) -> int:
    customer_id = await opened.directory.resolve_web_account(web_account_id)
    if customer_id is None:
        raise HTTPException(status_code=404, detail=f"no customer holds the web account {web_account_id}")  # fmt: skip
    return customer_id


@app.get("/", response_class=HTMLResponse)
async def chat_page() -> str:
    return page.PAGE


@app.get("/customers/{web_account_id}/messages", response_model_exclude_none=True)
async def read_messages(web_account_id: str, last: int = Query(50, ge=1)) -> Messages:
    """The entries of the customer's latest `last` stored rows of the chat, ordered by `seq`, each
    in the frame's shape; a row of a hidden kind is left out (`entry`)."""
    customer_id = await customer_of(web_account_id)
    found = await opened.messages.find(customer_id=customer_id, channel=CHAT, last=last)
    shown = [e for e in map(entry, found) if e is not None]
    return Messages(messages=sorted(shown, key=lambda each: each.seq))


@app.post("/customers/{web_account_id}/messages", status_code=202)
async def post_message(web_account_id: str, sent: Sent) -> Posted:
    return Posted(id=await send(await customer_of(web_account_id), sent))


@app.websocket("/ws/chat")
async def chat(socket: WebSocket, web_account_id: str) -> None:
    """The customer's messages in, as frames `{client_msg_id, text}`, and the chat's stored
    entries out, each as its frame (`entry`). An unknown account's socket is closed unopened, with
    1008. The socket is subscribed to the relay before it is accepted, so a signal published
    once the browser sees the socket open reaches it."""
    customer_id = await opened.directory.resolve_web_account(web_account_id)
    if customer_id is None:
        await socket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    async with opened.relay.stream(channel(customer_id)) as signals:
        await socket.accept()
        await serve(socket, customer_id, signals)
