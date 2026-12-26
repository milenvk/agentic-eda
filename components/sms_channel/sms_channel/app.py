"""SmsChannel: the texts between a customer's phone and the agency.

Three routes: the webhook, called by an SMS gateway for each text sent to the agency's number; a
phone's stored texts; and the mock handset, a page showing them. A text of a registered phone
becomes the event `customer.SmsCustomerSent`, keyed by the customer, under an id generated from the
phone and the gateway's `message_id`, so a text handed over twice is one event. A text of an
unknown phone is answered by the webhook alone, with no event and no row, and one out of form (a
number not of the E.164 form, a character outside `travel_agency.characters`) is refused with 422.

An entry of the Front Desk's by SMS is sent when its event arrives (`customer.SmsFrontDeskSent`):
the channel reads the stored row by its `seq`, writes its text from the row's fields
(`rendering.py`), splits it (`segments.py`), and sends each segment to the phone named by the
event. No gateway stands behind this channel, so a line of its log for each segment is the send. An
event delivered twice is sent twice.

The conversation is one across the channels, and a phone shows its own texts alone: the rows are
read by their channel, on every request, and nothing is kept in memory. The channel reads the Front
Desk's tables `customers` and `messages` through `StateView`, as plain values, and only the fields
named for it: of a customer, `customer_id` and `phone`; of a message, `customer_id`, `channel`,
`seq`, `kind`, `content`, a record's `parts`, and of each `sent` item its `desk`, `request` and
`reference`. It imports no class of the Front Desk, calls no model, and reads no trip.
"""

import logging
import os
import re
from contextlib import asynccontextmanager
from typing import Annotated

from agentic_eda import connect, console
from agentic_eda.broker import EventBroker, WireEvent
from agentic_eda.delivery import delivering
from agentic_eda.publishing import derived_id, publish_fact
from agentic_eda.state_view import StateView
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import AfterValidator, BaseModel
from travel_agency.characters import Typed
from travel_agency.conversation import SentItem, read, sent_of
from travel_agency.event_types import SMS_CUSTOMER_SENT, SMS_FRONT_DESK_SENT
from travel_agency.events.customer import Channel, SmsCustomerSent, SmsFrontDeskSent

from . import page
from .rendering import rendered
from .segments import segments

NAME = os.environ["COMPONENT_NAME"]
CUSTOMERS, MESSAGES = "customers", "messages"  # the Front Desk's tables, in its schema
SMS: Channel = "sms"  # this channel, as named by a stored message
log = logging.getLogger(NAME)

console.configure_logging()

SEPARATORS = str.maketrans("", "", " -./()")  # written between the digits of a number by people
E164 = re.compile(r"\+[0-9]{8,15}")


def e164(phone: str) -> str:
    """A phone number in the E.164 form, a `+` and 8 to 15 digits, its separators removed."""
    number = phone.translate(SEPARATORS)
    if not E164.fullmatch(number):
        raise ValueError("a phone number is a + and 8 to 15 digits")
    return number


Phone = Annotated[str, AfterValidator(e164)]


class CustomerDirectory:
    """The registered customers, read through a view of the Front Desk's table `customers`."""

    def __init__(self, view: StateView) -> None:
        self._view = view

    async def resolve_phone(self, phone: str) -> int | None:
        """The id of the customer holding this phone number, or None for an unknown one."""
        found = await self._view.find(phone=phone, last=1)
        return found[0]["customer_id"] if found else None


class Opened:
    """The ports, opened by the app's lifespan. A test sets ports of its own."""

    broker: EventBroker | None = None
    directory: CustomerDirectory | None = None
    messages: StateView | None = None


opened = Opened()


class Texted(BaseModel):
    """A text handed over by the gateway."""

    message_id: Typed
    from_phone: Phone
    text: Typed


class Answer(BaseModel):
    """The webhook's answer: whether the text is taken, and where it is not, the words for the
    sender."""

    accepted: bool
    reply: str | None = None


NOT_REGISTERED = "This number is for registered Travel Agency customers only."


class Entry(BaseModel):
    """An entry of the conversation by SMS: the customer's text whole, as the gateway hands it
    over, or a text of the agency's, under its sender, in the segments sent. The front desk's words
    hold each request sent by their turn as fields too, an empty list where none was."""

    seq: int
    kind: str
    sender: str | None = None
    segments: list[str]
    sent: list[SentItem] | None = None


class Messages(BaseModel):
    messages: list[Entry]


def entry(row: dict) -> Entry | None:
    """The entry of a stored row; None for a row of a hidden kind."""
    shown = rendered(row)
    if shown is None:
        return None
    split = segments(shown.text) if shown.sender else [shown.text]
    sent = sent_of(row) if row["kind"] == "agent" else None
    return Entry(seq=row["seq"], kind=row["kind"], sender=shown.sender, segments=split, sent=sent)


async def front_desk_sent(event: WireEvent) -> None:
    """An entry of the Front Desk is stored by SMS, and sent to the customer's phone, each segment
    in order. An event is published after its row is committed, so a missing row is a fault: the
    handler raises, and the event is delivered again."""
    told = read(SmsFrontDeskSent, event)
    rows = await opened.messages.find(customer_id=told.customer_id, channel=SMS, seq=told.seq)
    if not rows:
        raise LookupError(f"no entry {told.seq} of customer {told.customer_id} is stored by SMS")
    shown = entry(rows[0])
    if shown is None:
        return
    for segment in shown.segments:
        log.info("sent to %s from %r: %r", told.to_phone, shown.sender, segment)


async def subscribe(broker: EventBroker) -> None:
    await broker.subscribe(SMS_FRONT_DESK_SENT, front_desk_sent)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Open the ports while the app runs: the two views, and the broker, delivering the Front
    Desk's event. A view creates nothing: the Front Desk's preparation step creates the tables."""
    async with (
        connect.state_view(NAME, table=CUSTOMERS) as customers,
        connect.state_view(NAME, table=MESSAGES) as messages,
        connect.event_broker(NAME) as broker,
    ):
        opened.directory, opened.messages = CustomerDirectory(customers), messages
        opened.broker = broker
        await subscribe(broker)
        async with delivering(broker):
            yield


app = FastAPI(title="SmsChannel", lifespan=lifespan)


@app.exception_handler(RequestValidationError)
async def refused(request: Request, invalid: RequestValidationError) -> Response:
    """A request refused: 422, with each error's place and its reason, and never the value, which
    may be a phone number, or hold a lone surrogate, with no UTF-8 form."""
    errors = [{"loc": error["loc"], "msg": error["msg"]} for error in invalid.errors()]
    return JSONResponse({"detail": errors}, status_code=422)


@app.post("/webhooks/sms", response_model_exclude_none=True)
async def receive(texted: Texted) -> Answer:
    """A text sent to the agency's number. The correlation id is the event's id: the stored
    message and every fact of its workflow hold it. An unknown number gets the gateway's 200 too,
    so the gateway does not hand the text over again; its line in the log names the last two
    digits alone, since the number is no customer's."""
    customer_id = await opened.directory.resolve_phone(texted.from_phone)
    if customer_id is None:
        ending = texted.from_phone[-2:]
        log.info("a text of a number of no customer, ending in %s, is refused", ending)
        return Answer(accepted=False, reply=NOT_REGISTERED)
    id = derived_id(NAME, f"{texted.from_phone}:{texted.message_id}", SMS_CUSTOMER_SENT, 0)
    message = SmsCustomerSent(customer_id=customer_id, **texted.model_dump())
    await publish_fact(opened.broker, NAME, message, {"correlationid": id}, id=id)
    return Answer(accepted=True)


@app.get("/phones/{phone}/messages", response_model_exclude_none=True)
async def read_messages(phone: Phone, last: int = Query(50, ge=1)) -> Messages:
    """The entries of the customer's latest `last` stored rows by SMS, ordered by `seq`; a row of a
    hidden kind is left out."""
    customer_id = await opened.directory.resolve_phone(phone)
    if customer_id is None:
        raise HTTPException(status_code=404, detail="no customer holds this phone number")
    found = await opened.messages.find(customer_id=customer_id, channel=SMS, last=last)
    shown = [each for each in map(entry, found) if each is not None]
    return Messages(messages=sorted(shown, key=lambda each: each.seq))


@app.get("/feed", response_class=HTMLResponse)
async def feed() -> str:
    """The mock handset. The page reads its phone number from its own address."""
    return page.PAGE
