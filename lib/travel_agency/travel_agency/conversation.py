"""What a channel reads of the Front Desk's, one reading for every channel: an event of the
customer context, and of a stored entry the parts of a record and the requests sent by a turn.

A channel reads the Front Desk's rows as plain values, through a `StateView`, and imports no class
of the Front Desk's. The values of a desk, a request, a source, a mark and an ask are the
customer context's (`events/customer.py`), and a value outside them raises here, so a channel's own
tables hold a row for each value read. Which kinds of entry a channel shows, and how, is the
channel's own.
"""

from agentic_eda.broker import InvalidEventFormat, WireEvent
from agentic_eda.contracts import EventContract, read_tolerantly
from pydantic import BaseModel, ValidationError, model_validator

from .events.customer import SENT_TO, Ask, Desk, RequestSent, Source, WishShown


class Part(BaseModel):
    """One part of a record's text: code's own, or a free text named by `quoted_from`, one of the
    sources of the contracts (a desk, or the request, for a party's name in the record of what
    was sent). `wish` says that the part is a wish not met, shown by a mark of the channel's.
    `ask` says what the part asks of the customer, shown in the channel's own form: its text is
    the ask's words as the Front Desk writes them."""

    text: str
    quoted_from: Source | None = None
    wish: WishShown | None = None
    ask: Ask | None = None


class SentItem(BaseModel):
    """A request sent by the turn of an `agent` entry, by its fields alone: the channel writes its
    marker from them. The request's event is not shown. The pair of `desk` and `request` is one
    set by the Front Desk (`SENT_TO`), each with its row in the channel's table of markers."""

    desk: Desk
    request: RequestSent
    reference: str | None = None

    @model_validator(mode="after")
    def set_by_the_front_desk(self) -> "SentItem":
        if SENT_TO[self.request] != self.desk:
            raise ValueError(f"the request {self.request} is sent to the {SENT_TO[self.request]}")
        return self


def parts_of(row: dict) -> list[Part]:
    """The parts of a stored record, in order. A field of a part unknown here is left out."""
    return [
        Part(
            text=part["text"],
            quoted_from=part.get("quoted_from"),
            wish=part.get("wish"),
            ask=part.get("ask"),
        )
        for part in row["parts"]
    ]


def sent_of(row: dict) -> list[SentItem]:
    """The requests sent by the turn of a stored `agent` entry, in order, none for a row holding
    no list of them."""
    return [
        SentItem(desk=item["desk"], request=item["request"], reference=item.get("reference"))
        for item in row.get("sent") or []
    ]


def read[E: EventContract](contract: type[E], event: WireEvent) -> E:
    """An event of the Front Desk, read tolerantly, so a field stated by a later build of the
    Front Desk is ignored here. An event holding no message is an invalid event."""
    try:
        return read_tolerantly(contract, event.data)
    except ValidationError as invalid:
        raise InvalidEventFormat(
            f"{event.type} {event.id} holds no message: {invalid}"
        ) from invalid
