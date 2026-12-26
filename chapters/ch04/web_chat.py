"""A customer at the web chat, as the demo's five acts play one: the chat channel's routes and
socket, and the events of the customer's workflows read through the port.

A message is posted over HTTP under a `client_msg_id` generated for it in this run, holding the
customer's web account, so that no id generated here is shared by two customers, and a message of
a second run is never taken for one of the first run's delivered again. The chat channel generates
the event's id from the customer and that value, and answers with it: it is also the correlation
id of the workflow started by the message, so every fact of that workflow holds it. The entries
of the chat reach the customer on the socket, the customer's own messages among them once they
are stored, each as a frame of the stored row's fields: `{seq, kind, text}`, a record's `parts` and
an `agent` entry's `sent` items. `shown` writes an entry as the page shows it, by those fields
alone: the front desk's words or a record under a label chosen by `kind`, a record's quoted part in
the page's form (a desk's text in quotation marks, a wish not met after its mark, and a party's name
in the record of what was sent after its label), a record's ask under a label of the script's own,
where the page has a paragraph apart, and one marker for each request sent, from the page's words. A
terminal has no element, so `shown` gives the script's own text a place of its own: every line of an
entry's text is indented, and column 0 holds the script's labels and markers alone. The markers
stand there, under a label of their own, so words of the model copying a marker stand indented as
words. Of an entry's text, `shown` prints a printable character as itself and the line feed as a new
indented line, and any other character in its escaped form, so no character of the text moves the
cursor, brings a line back to column 0 or reorders a line, and none is hidden.

The scripts read the events of their workflows through the port, as Chapter 3's scripts do,
from the start of the broker's history for a new reader, and show and act on those holding the id of
a message posted in this run; Act 5 also finds among the others the trip's earlier proposal. Every
event of the run is shown as a card, and a request for a trip and
the trip opened are also shown as booking read them: the parties, the customer's own words and
who wrote them, and the list of wishes. Act 5, showing two screens, gives `Heard` a showing of its
own.
"""

import asyncio
import json
import os
import urllib.request
from collections.abc import Callable
from contextlib import asynccontextmanager, suppress
from datetime import date
from uuid import uuid4

from websockets.asyncio.client import connect

from agentic_eda import console
from agentic_eda.broker import EventBroker, WireEvent
from travel_agency import event_types as types

CHAT_CHANNEL = os.environ.get("CHAT_CHANNEL_URL", "http://chat-channel:8000")
TRIPS_VIEW = os.environ.get("TRIPS_VIEW_URL", "http://trips-view:8000")
# The two web accounts seeded by the Front Desk's preparation step, and their customers' ids.
ANNA, DAVID = "anna", "david"
CUSTOMER_IDS = {ANNA: 1, DAVID: 2}

# The events read: the customer's messages and the Front Desk's on both channels, booking's
# requests and facts, and planning's requests.
HEARD = [
    types.CHAT_CUSTOMER_SENT,
    types.SMS_CUSTOMER_SENT,
    types.MESSAGE_RECEIVED,
    types.CHAT_FRONT_DESK_SENT,
    types.SMS_FRONT_DESK_SENT,
    types.TRIP_REQUESTED,
    types.TRIP_CHANGE_REQUESTED,
    types.OPTION_SELECTION_REQUESTED,
    types.PROPOSAL_REJECTION_REQUESTED,
    types.TRIP_CREATED,
    types.TRIP_REQUEST_REJECTED,
    types.TRIP_CHANGED,
    types.TRIP_ACTION_REFUSED,
    types.PROPOSAL_READY,
    types.CLARIFICATION_REQUESTED,
    types.ITINERARY_APPROVED,
    types.PLAN_REQUESTED,
]
# The requests sent to booking for a customer's message, each written by the Front Desk's tools.
TO_BOOKING = [
    types.TRIP_REQUESTED,
    types.TRIP_CHANGE_REQUESTED,
    types.OPTION_SELECTION_REQUESTED,
    types.PROPOSAL_REJECTION_REQUESTED,
]
TICK = 30  # seconds between two "still waiting" lines

# The frame of a reply being prepared, holding no entry: each reader of the socket drops it.
TYPING = {"typing": True}
# An entry's label, by its kind: one for each kind sent by the chat channel, which sends no entry
# of a hidden kind. An entry of any other kind raises.
LABELS = {
    "customer": "The customer writes:",
    "agent": "The front desk writes:",
    "record": "The agency's record:",
}
# The label of the markers of the front desk's words, at column 0 under the words.
SENT = "The requests sent:"
# The label of a part asking the customer for an answer, at column 0 above its words, by what the
# part asks.
ASKS = {"confirm_choice": "The agency asks for a yes to this choice:"}
# The label of a party's name quoted from the request, the mark of a wish by what its part says of
# it, and the marker of each request sent by its desk and its request (its words, and the words
# joining the item's reference), as the chat page writes them
# (components/chat_channel/chat_channel/page.py).
NAMED = "As named in the request"
WISH_MARKS = {"not_met": "\N{CROSS MARK}"}
MARKERS = {
    ("booking_desk", "new_trip"): ("Sent to the booking desk: a request for a new trip", " "),
    ("booking_desk", "trip_change"): ("Sent to the booking desk: a change of trip", " "),
    ("booking_desk", "suggestion_taken"): (
        "Sent to the booking desk: a suggestion taken for trip",
        " ",
    ),
    ("booking_desk", "proposal_rejection"): (
        "Sent to the booking desk: a rejection of proposal",
        " ",
    ),
    ("destination_desk", "ideas"): ("Sent to the destination desk: a request for ideas", " "),
    ("support_desk", "help"): ("Sent to the support desk: a request for help", ", about trip "),
}

# The demo's own output is the show; keep client libraries to real errors.
console.quiet_client_logs()


def generated_id(account: str) -> str:
    """A `client_msg_id` for a new message: the customer's web account and a value generated for
    it."""
    return f"{account}-{uuid4().hex[:12]}"


def said(day: date) -> str:
    """A day as a customer writes it: the day of the week, the day, the month and the year."""
    return f"{day:%A} {day.day} {day:%B %Y}"


class WebChat:
    """One customer at the web chat, by the web account."""

    def __init__(self, account: str, address: str = CHAT_CHANNEL) -> None:
        self.account, self.address = account, address

    async def post(self, text: str, client_msg_id: str) -> str:
        """Post a message as the chat page does; the id of the event published for it."""
        body = json.dumps({"client_msg_id": client_msg_id, "text": text}).encode()
        request = urllib.request.Request(
            f"{self.address}/customers/{self.account}/messages",
            data=body,
            method="POST",
            headers={"Content-Type": "application/json"},
        )

        def posted() -> str:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.loads(response.read())["id"]

        return await asyncio.to_thread(posted)

    async def messages(self, last: int = 50) -> list[dict]:
        """The entries of the customer's latest `last` stored rows, each in the frame's shape,
        from the chat channel's route."""
        address = f"{self.address}/customers/{self.account}/messages?last={last}"

        def read() -> list[dict]:
            with urllib.request.urlopen(address, timeout=10) as response:
                return json.loads(response.read())["messages"]

        return await asyncio.to_thread(read)

    @asynccontextmanager
    async def socket(self):
        """The customer's socket, open while the context lasts: a queue of its frames, each
        entry of the chat a frame of its fields, the customer's own among them, and the signal of
        a reply being prepared `{typing: true}`."""
        address = self.address.replace("http://", "ws://", 1)
        frames: asyncio.Queue[dict] = asyncio.Queue()
        async with connect(f"{address}/ws/chat?web_account_id={self.account}") as opened:

            async def read() -> None:
                async for frame in opened:
                    frames.put_nowait(json.loads(frame))

            reading = asyncio.create_task(read())
            try:
                yield frames
            finally:
                reading.cancel()
                with suppress(asyncio.CancelledError):
                    await reading


def shown(entry: dict) -> str:
    """An entry of the chat, as the page shows it, chosen by its fields alone: its label by
    `kind`; a record's parts, each quoted one in its form (`part_text`), and an ask, a paragraph
    apart on the page, under the script's label for its field; the front desk's words, then, under a
    label of their own, one marker for each request sent. Every line of the entry's text is
    indented, and every character of it is printed as `printed` prints it, so column 0 holds the
    labels and the markers alone, and nothing of the text moves the cursor. An entry of a kind of no
    label, or a part of a mark or an ask of no row, raises."""
    kind = entry.get("kind")
    if kind not in LABELS:
        raise ValueError(f"no label for an entry of kind {kind!r}")
    lines = [LABELS[kind]]
    if kind == "record":
        for part in entry["parts"]:
            if part.get("ask") is not None:
                lines.append(ASKS[part["ask"]])
            lines += indented(part_text(part))
    else:
        lines += indented(entry["text"])
    if kind == "agent" and (sent := entry.get("sent")):
        lines += [SENT, *(f"[{marker(item)}]" for item in sent)]
    return "\n".join(lines)


def indented(text: str) -> list[str]:
    """The lines of an entry's text as the terminal prints them, each one indented."""
    return [f"  {printed(line)}" for line in lines_of(text)]


def part_text(part: dict) -> str:
    """A record's part: code's own text as it stands, a party's name after its label, a wish not
    met after its mark, and any other text of a desk in quotation marks."""
    if part.get("quoted_from") is None:
        return part["text"]
    if part["quoted_from"] == "request":
        return f"{NAMED}: {part['text']}"
    if part.get("wish") is not None:
        return f"  {WISH_MARKS[part['wish']]} {part['text']}"
    return f'  "{part["text"]}"'


def lines_of(text: str) -> list[str]:
    """The lines of a text, broken at each line feed alone; a final line feed ends the last line
    and starts none."""
    lines = text.split("\n")
    return lines[:-1] if lines[-1] == "" else lines


def printed(line: str) -> str:
    """A line of an entry's text as the terminal prints it: each printable character, as
    Python names one, as itself, and any other in its escaped form (`\\x1b`, `\\u202e`),
    visible and moving nothing. The allowed set is named by its members, never by the classes
    refused, so a character of a class named nowhere, such as a format character, is escaped
    too."""
    return "".join(character if character.isprintable() else ascii(character)[1:-1] for character in line)  # fmt: skip


def marker(item: dict) -> str:
    """The marker of a request sent, from its desk, its request and its reference. A pair not
    set by the Front Desk raises."""
    words, joining = MARKERS[(item["desk"], item["request"])]
    return f"{words}{joining}{item['reference']}" if item.get("reference") else words


async def trips_of(customer_id: int) -> list[dict]:
    """A customer's trips, as TripsView lists them: each with its id and its reference."""

    def read() -> list[dict]:
        address = f"{TRIPS_VIEW}/customers/{customer_id}/trips"
        with urllib.request.urlopen(address, timeout=10) as response:
            return json.loads(response.read())["trips"]

    return await asyncio.to_thread(read)


class Heard:
    """The events read through the port, and among them those of this run's workflows: each event
    holding, as its correlation id, the id of a message posted in this run. Each of those is
    handed to `showing`, a card where the script names no other."""

    def __init__(self) -> None:
        self.showing: Callable[[WireEvent], None] = show
        self.events: list[WireEvent] = []
        self.workflows: list[str] = []
        self._news = asyncio.Event()

    async def listen(self, broker: EventBroker) -> None:
        for event_type in HEARD:
            await broker.subscribe(event_type, self._receive)

    async def _receive(self, event: WireEvent) -> None:
        self.events.append(event)
        if workflow(event) in self.workflows:
            self.showing(event)
        self._news.set()

    def started(self, id: str) -> None:
        """A workflow of this run: the message posted under this event id. Its events heard
        already are shown now."""
        self.workflows.append(id)
        for event in self.events:
            if workflow(event) == id:
                self.showing(event)
        self._news.set()

    def of_run(self, *wanted: str) -> list[WireEvent]:
        """The events of this run's workflows, of the types wanted, in the order heard."""
        return [e for e in self.events if workflow(e) in self.workflows and e.type in wanted]

    def trip(self) -> WireEvent | None:
        """The trip created in this run: the first `booking.TripCreated` of its workflows."""
        created = self.of_run(types.TRIP_CREATED)
        return created[0] if created else None

    def of_trip(self, *wanted: str) -> list[WireEvent]:
        """The events of the types wanted about the trip created in this run."""
        trip = self.trip()
        if trip is None:
            return []
        return [e for e in self.of_run(*wanted) if about(e, trip.data["trip_id"])]

    async def news(self) -> None:
        """Return once an event is heard, or a workflow started, after the last call."""
        await self._news.wait()
        self._news.clear()

    async def until[T](self, found: Callable[[], T | None], within: float) -> T | None:
        """The first value other than None returned by `found`, read again whenever an event is
        heard; None once `within` seconds have passed. A line is printed every `TICK` seconds
        of waiting."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + within
        tick = loop.time() + TICK
        while (value := found()) is None:
            left = deadline - loop.time()
            if left <= 0:
                return None
            try:
                await asyncio.wait_for(self.news(), timeout=min(left, tick - loop.time()))
            except TimeoutError:
                if loop.time() >= tick:
                    print("Still waiting...", flush=True)
                    tick += TICK
        return value


# The types naming their trip by their `subject`: a subject is its publisher's, and Booking is
# the one requester of planning here, so the subject of a planning event is a trip's id.
PLANNING = {types.PLAN_REQUESTED, types.PLAN_PROPOSED}


def about(event: WireEvent, trip_id: int) -> bool:
    """Whether an event is about the trip: a planning event by its `subject`, a booking event by
    the trip's id in its data, each read strictly. A planning event with no subject raises."""
    if event.type in PLANNING:
        if event.subject is None:
            raise LookupError(f"{event.type} {event.id} names no trip: it holds no subject")
        return event.subject == str(trip_id)
    return event.data["trip_id"] == trip_id


def workflow(event: WireEvent) -> str | None:
    """The workflow of an event: its correlation id, where it holds one."""
    return getattr(event, "correlationid", None)


def show(event: WireEvent) -> None:
    """An event of this run, as a card; a request for a trip and a trip opened also as booking
    read them."""
    print(flush=True)
    console.show("RECEIVED", event)
    lines = []
    if event.type == types.TRIP_REQUESTED:
        lines = request_lines(event.data)
    elif event.type == types.TRIP_CREATED:
        lines = wish_lines(event.data)
    if lines:
        print("\n".join(lines), flush=True)


def request_lines(request: dict) -> list[str]:
    """The parties of a request for a trip, the customer's words, and who wrote them."""
    names = {party["party"]: party["name"] for party in request.get("parties", [])}
    count = len(names)
    writer = names.get(request.get("written_by"), "no party")
    return [
        f"  The request holds {count} {'party' if count == 1 else 'parties'}: "
        f"{', '.join(names.values())}.",
        f"  The customer's words, written by {writer}: {request.get('preferences') or '(none)'}",
    ]


def wish_lines(created: dict) -> list[str]:
    """The wishes of a trip opened, as booking read them, one a line: the id, the strength, the
    parties asking, the items or the whole trip, and the words."""
    parties = created.get("requirements", {}).get("parties", [])
    names = {party["party"]: party["name"] for party in parties}
    lines = ["  The wishes as booking read them:"]
    for wish in created.get("wishes", []):
        asking = joined([names.get(n, f"party {n}") for n in wish["asked_by"]])
        applies = wish["applies_to"]
        if applies["kind"] == "trip":
            where = "the whole trip"
        else:
            numbers = [str(n) for n in sorted(applies["items"])]
            where = f"item{'s' if len(numbers) > 1 else ''} {joined(numbers)}"
        lines.append(f"    {wish['id']} ({wish['strength']}), asked by {asking}, for {where}: {wish['words']}")  # fmt: skip
    return lines if len(lines) > 1 else [*lines, "    none"]


def joined(words: list[str]) -> str:
    """Words joined as a list is read: "a", "a and b", "a, b and c"."""
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + f" and {words[-1]}"


async def hang_up(listening: asyncio.Task) -> None:
    """Stop reading, and let the broker leave the group before the connection closes."""
    listening.cancel()
    with suppress(asyncio.CancelledError):
        await listening
