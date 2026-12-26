"""An entry's text for a handset, written from the fields of its stored row by this channel's own
tables. No rule reads a text.

A handset shows the text of a message and the name of its sender, and nothing else. So a record is
its parts, one under the other, each quoted part in the form given by its fields (`QUOTED`,
`WISHES`), an ask in the channel's own words (`ASKS`), and the requests sent by a turn are one line
under the model's words, below a separator of the channel's. The sender tells the two authors of the
agency's texts apart: the front desk's words, written by the model, and a record, written by code. A
model can write a line looking like the channel's: the text of a message is all of it one string,
and no element marks code's part of it, as one does on the chat page.
"""

from collections.abc import Callable
from typing import NamedTuple

from travel_agency.conversation import Part, SentItem, parts_of, sent_of
from travel_agency.events.customer import Ask, Desk, RequestSent, Source, WishShown

# The senders of the agency's texts, one for each author.
FRONT_DESK = "Travel Agency front desk"
RECORDS = "Travel Agency records"

# The form of a quoted part, by its source: a text of a desk in quotation marks, a party's name
# after its label.
QUOTED: dict[Source, str] = {
    "booking_desk": '"{}"',
    "destination_desk": '"{}"',
    "support_desk": '"{}"',
    "request": "Name: {}",
}
# The form of a part saying something of a wish, in words and with no symbol: a symbol outside a
# phone's own alphabet shortens every segment of a real SMS.
WISHES: dict[WishShown, str] = {"not_met": "Not met: {}"}
# The words of an ask, in place of the part's own, short and with no symbol. A yes in the
# next message passes the choice on from any channel, so the words name none.
ASKS: dict[Ask, str] = {
    "confirm_choice": "Reply YES in your next message to pass this choice on to the booking desk. "
    "It is not passed on before then."
}

SEPARATOR = "--"


class Marker(NamedTuple):
    """A request sent, in the line of a turn's requests: its words, and the words joining the
    item's reference to them where the item holds one."""

    words: str
    before_reference: str = " "


MARKERS: dict[RequestSent, Marker] = {
    "new_trip": Marker("a new trip"),
    "trip_change": Marker("a change of trip"),
    "suggestion_taken": Marker("a suggestion taken for trip"),
    "proposal_rejection": Marker("a rejection of proposal"),
    "ideas": Marker("a request for ideas"),
    "help": Marker("a request for help", ", trip "),
}
DESKS: dict[Desk, str] = {
    "booking_desk": "booking desk",
    "destination_desk": "destination desk",
    "support_desk": "support desk",
}


class Rendered(NamedTuple):
    """An entry for a handset: the sender of an agency's text, None for the customer's own."""

    sender: str | None
    text: str


def _words(row: dict) -> str:
    return row["content"]


def _words_and_requests(row: dict) -> str:
    sent = sent_of(row)
    if not sent:
        return row["content"]
    return f"{row['content']}\n{SEPARATOR}\nSent: {'; '.join(map(_marker, sent))}"


def _parts(row: dict) -> str:
    return "\n".join(map(_part, parts_of(row)))


def _marker(item: SentItem) -> str:
    marker = MARKERS[item.request]
    reference = f"{marker.before_reference}{item.reference}" if item.reference else ""
    return f"{marker.words}{reference} ({DESKS[item.desk]})"


def _part(part: Part) -> str:
    if part.ask is not None:
        return ASKS[part.ask]
    if part.quoted_from is None:
        return part.text
    form = QUOTED[part.quoted_from] if part.wish is None else WISHES[part.wish]
    return form.format(part.text)


# Each kind of the Front Desk's entries shown on a phone, with its sender and the writer of its
# text, and the kinds hidden: a turn's calls. The channel imports no class of the Front Desk's, so
# the two are this channel's own table of the kinds, kept by hand: a kind in neither raises.
SHOWN: dict[str, tuple[str | None, Callable[[dict], str]]] = {
    "customer": (None, _words),
    "agent": (FRONT_DESK, _words_and_requests),
    "record": (RECORDS, _parts),
}
HIDDEN = frozenset({"run"})


def rendered(row: dict) -> Rendered | None:
    """The stored row for a handset, or None for a row of a hidden kind. A row of no kind, or of a
    kind in neither table, raises, so that a kind added later is never hidden in silence."""
    kind = row.get("kind")
    if kind in HIDDEN:
        return None
    if kind not in SHOWN:
        raise ValueError(f"no showing for an entry of kind {kind!r}")
    sender, text_of = SHOWN[kind]
    return Rendered(sender, text_of(row))
