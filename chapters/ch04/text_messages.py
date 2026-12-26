"""Act 5, one conversation on two channels: Anna changes the trip of Act 1 by a text, and goes on
in the web chat.

The Front Desk holds one conversation with Anna, and each channel shows its own entries. The script
plays her phone and her chat at once, and prints both screens: a line of the phone begins with
`[phone]`, a line of the chat with `[chat]`, and each event of booking and each request for a plan
between them is one line beginning with `[event]`, naming the message whose workflow it belongs to. The steps:

1. A text of a number of no customer gets the webhook's fixed answer, and no event.
2. Anna texts a change of her trip, its day counted from the trip. The front desk answers by SMS.
3. With the change being planned, Anna asks a question in the chat. Its answer comes in the chat.
4. The change's proposal comes by SMS, where the change was asked for, in brief and in segments.
   Beside it the script prints the trip's proposal told in the chat in Act 1, in full. Steps 3 and
   4 run side by side, so the proposal may come before the answer: the script waits for both.
5. Anna chooses option 1 of the proposal in the chat, though it was told by SMS. The option is
   restated there in full, her yes passes it on, and the approval comes in the chat.

The phone is played at the routes of the SMS channel, as an SMS gateway and the mock handset call
them. Every message is fixed, no model of the script's own is asked, and what is waited for is read
from the events: the kind of an entry, the event told by it, and the workflow of both. Whether a
change was sent, and whether a yes is asked for, are read from the fields of the stored entry. The
act stops at the first outcome missing, saying which.
"""

import asyncio
import json
import os
import sys
import urllib.request
from collections.abc import Awaitable, Callable
from datetime import date, timedelta
from uuid import uuid4

from web_chat import ANNA, CUSTOMER_IDS, Heard, WebChat, generated_id, hang_up, indented, printed
from web_chat import said, shown, trips_of, workflow

from agentic_eda import console
from agentic_eda.broker import WireEvent
from agentic_eda.connect import event_broker
from travel_agency import event_types as types

SMS_CHANNEL = os.environ.get("SMS_CHANNEL_URL", "http://sms-channel:8000")
ANNAS_PHONE = "+14155550101"  # as seeded by the Front Desk's preparation step
UNKNOWN_PHONE = "+14155550199"  # a number of no customer

# The time limits, in seconds: a turn of the Front Desk, a change planned again and proposed, and
# the whole act.
REPLY_WITHIN = 60
PROPOSAL_WITHIN = 240
ACT_WITHIN = 480

HELLO = "Hello, can you find me a hotel in Lisbon?"
QUESTION = "A question while you look: does the agency add a fee of its own to the price of a trip?"
OPTION = 1  # the rank chosen: every proposal has a first option
YES = "Yes, please go ahead with that option."

# The two screens, by the event announcing an entry on each.
SCREENS = {types.SMS_FRONT_DESK_SENT: "[phone]", types.CHAT_FRONT_DESK_SENT: "[chat] "}
BY_SMS, IN_THE_CHAT = types.SMS_FRONT_DESK_SENT, types.CHAT_FRONT_DESK_SENT
PLACES = {BY_SMS: "on the phone", IN_THE_CHAT: "in the chat"}
# The answers of booking to a change: its proposal, a question in its place, or a refusal.
ANSWERS = (types.PROPOSAL_READY, types.CLARIFICATION_REQUESTED, types.TRIP_ACTION_REFUSED)
# The answers of booking to a choice passed on: its approval, or a refusal.
CHOICE_ANSWERS = (types.ITINERARY_APPROVED, types.TRIP_ACTION_REFUSED)

Trips = Callable[[int], Awaitable[list[dict]]]


class Phone:
    """A phone, by its number: a text sent through the SMS channel's webhook, as a gateway hands it
    over, and the phone's stored texts, as the mock handset reads them."""

    def __init__(self, number: str, address: str = SMS_CHANNEL) -> None:
        self.number, self.address = number, address

    async def text(self, words: str, message_id: str) -> dict:
        """The webhook's answer: whether the text is taken, and the reply to a number of no
        customer."""
        body = {"message_id": message_id, "from_phone": self.number, "text": words}
        return await self._asked("/webhooks/sms", json.dumps(body).encode())

    async def messages(self, last: int = 50) -> list[dict]:
        """The latest entries by SMS, each with its sender and its segments, and the front desk's
        words with the requests sent by their turn."""
        return (await self._asked(f"/phones/{self.number}/messages?last={last}"))["messages"]

    async def _asked(self, path: str, body: bytes | None = None) -> dict:
        request = urllib.request.Request(
            f"{self.address}{path}", data=body, headers={"Content-Type": "application/json"}
        )

        def answered() -> dict:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.loads(response.read())

        return await asyncio.to_thread(answered)


def trip_to_change(trips: list[dict]) -> dict | None:
    """Anna's latest trip fitting the text, with an option approved, as Act 1 leaves one."""
    return latest([trip for trip in trips if fits(trip) and trip["status"] == "approved"])


def fits(trip: dict) -> bool:
    """Whether the text can be said of a trip, by its fields in TripsView: a trip of one party, of
    one item of flights with a journey out and a journey home, and one stay."""
    wanted = {item["wanted"]["kind"]: item["wanted"] for item in trip["items"]}
    return (
        len(trip["parties"]) == 1
        and len(trip["items"]) == 2
        and wanted.keys() == {"flights", "stay"}
        and len(wanted["flights"]["journeys"]) > 1
    )


def latest(trips: list[dict]) -> dict | None:
    return max(trips, key=lambda trip: trip["trip_id"], default=None)


def nothing_to_change(trips: list[dict]) -> str:
    """Why the act has no trip to change, and what to do: a trip reopened by an earlier run of the
    act, and stopped before its approval, is named with its status."""
    if (trip := latest([trip for trip in trips if fits(trip)])) is None:
        return (
            "Anna has no approved trip of her own with a flight home and a hotel: run Act 1 "
            "first, then this act again."
        )
    return (
        f"Anna's trip {trip['trip_reference']} has no option approved: its status is "
        f"{trip['status']}. Approve an option of it in the chat, or run Act 1 again, then run this "
        "act again."
    )


def home_a_day_later(trip: dict) -> date:
    """The day after the trip's flight home, the last journey of its flights."""
    flights = next(item for item in trip["items"] if item["wanted"]["kind"] == "flights")
    home = date.fromisoformat(flights["wanted"]["journeys"][-1]["departure_date"])
    return home + timedelta(days=1)


def change(trip: dict) -> str:
    """Anna's text, stating the change whole, so that nothing is left to ask."""
    return (
        f"Anna here. On trip {trip['trip_reference']}, please move my flight home a day later, to "
        f"{said(home_a_day_later(trip))}, and keep the hotel until that day. All else stays as it "
        f"is."
    )


def choice(proposal_reference: str) -> str:
    return f"Option {OPTION} of proposal {proposal_reference}, please."


# --- the two screens


def on_screen(screen: str, text: str) -> None:
    """A text of a screen, every line of it beginning with the screen's name."""
    print("\n" + "\n".join(f"{screen} {line}".rstrip() for line in text.split("\n")), flush=True)


def on_the_phone(entry: dict) -> str:
    """An entry by SMS as the phone receives it: its sender, and its segments in order."""
    segments = entry["segments"]
    count = f", in {len(segments)} segments" if len(segments) > 1 else ""
    lines = [f"{printed(entry['sender'])}{count}:"]
    for segment in segments:
        lines += indented(segment)
    return "\n".join(lines)


class TwoScreens:
    """One run of the act: Anna's phone and her chat, and the entries shown so far on each."""

    def __init__(self, phone: Phone, chat: WebChat, heard: Heard, within: float = ACT_WITHIN) -> None:  # fmt: skip
        self.phone, self.chat, self.heard = phone, chat, heard
        self.within = within  # the act's time limit, in seconds, counted from here
        self.ends = asyncio.get_running_loop().time() + within
        self.named: dict[str, str] = {}  # each message of the run, by the id of its event
        self.seen: set[str] = set()  # the ids of the events announcing the entries shown

    def noted(self, event: WireEvent) -> None:
        """An event of booking or a request for a plan as one line: its card stands in the lines of the
        components publishing and receiving it, and an entry's event is shown on its screen."""
        if event.type.partition(".")[0] != "customer":
            print(f"\n[event] {event.type}, in the workflow of {self.named[workflow(event)]}", flush=True)  # fmt: skip

    async def texts(self, words: str, named: str) -> str:
        """A text of Anna's, and the workflow started by it, known by the event holding the
        gateway's id of the text."""
        message_id = uuid4().hex[:12]
        on_screen("[phone]", f"Anna texts:\n  {words}")
        answer = await self.phone.text(words, message_id)
        if not answer["accepted"]:
            raise Stopped(f"the text of {self.phone.number} was refused: {answer.get('reply')}")
        sent = await self.heard.until(lambda: self.texted(message_id), REPLY_WITHIN)
        if sent is None:
            raise Stopped(f"no {types.SMS_CUSTOMER_SENT} was heard for Anna's text")
        return self.started(sent.id, named)

    def texted(self, message_id: str) -> WireEvent | None:
        """The event of a text, by the gateway's id of it."""
        found = (
            e
            for e in self.heard.events
            if e.type == types.SMS_CUSTOMER_SENT and e.data["message_id"] == message_id
        )
        return next(found, None)

    async def writes(self, words: str, named: str) -> str:
        """A message of Anna's in the chat, and the workflow started by it."""
        on_screen("[chat] ", f"Anna writes:\n  {words}")
        return self.started(await self.chat.post(words, generated_id(self.chat.account)), named)

    def started(self, id: str, named: str) -> str:
        self.named[id] = named
        self.heard.started(id)
        return id

    def replied(self, workflow_id: str) -> WireEvent | None:
        """The front desk's words answering a message: the entry of kind `agent` of its workflow, on
        either channel."""
        found = (e for e in self.announced(workflow_id) if e.data["kind"] == "agent")
        return next(found, None)

    def told(self, fact: WireEvent) -> WireEvent | None:
        """The entry telling a fact, on either channel: its event is caused by the fact."""
        found = (e for e in self.heard.of_run(*SCREENS) if cause(e) == fact.id)
        return next(found, None)

    def announced(self, workflow_id: str) -> list[WireEvent]:
        return [e for e in self.heard.of_run(*SCREENS) if workflow(e) == workflow_id]

    def fact(self, workflow_id: str, *wanted: str) -> WireEvent | None:
        """The first event of the types wanted in a message's workflow."""
        return next((e for e in self.heard.of_run(*wanted) if workflow(e) == workflow_id), None)

    async def until(self, found: Callable[[], WireEvent | None], within: float, missing: str) -> WireEvent:  # fmt: skip
        """Wait for an event, showing each entry on its screen as it is announced. The act stops
        where the time limit of the wait, or of the act, passes first."""
        loop = asyncio.get_running_loop()
        deadline = min(loop.time() + within, self.ends)
        while True:
            left = deadline - loop.time()
            await self.heard.until(lambda: self.unseen() or found(), left)
            while announced := self.unseen():  # others may be announced while one is read
                await self.show(announced)
            if (event := found()) is not None:
                return event
            if left <= 0:
                if deadline == self.ends:
                    raise Stopped(f"{missing} by the act's time limit of {self.within:g} seconds")
                raise Stopped(f"{missing} in {within:g} seconds")

    def unseen(self) -> list[WireEvent]:
        return [e for e in self.heard.of_run(*SCREENS) if e.id not in self.seen]

    async def show(self, announced: list[WireEvent]) -> None:
        """Each entry announced, read by its `seq` from its channel's own route."""
        for event in announced:
            self.seen.add(event.id)
            on_screen(SCREENS[event.type], await self.entry(event))

    async def entry(self, event: WireEvent) -> str:
        """An entry as its channel shows it: in segments by SMS, as on the page in the chat."""
        stored = await self.stored(event)
        return on_the_phone(stored) if event.type == BY_SMS else shown(stored)

    async def stored(self, event: WireEvent) -> dict:
        """The fields of an entry announced, from its channel's own route."""
        channel = self.phone if event.type == BY_SMS else self.chat
        entries = await channel.messages(last=200)
        found = next((each for each in entries if each["seq"] == event.data["seq"]), None)
        if found is None:
            raise Stopped(f"the entry {event.data['seq']} stands in no route of its channel")
        return found

    async def sent_a_change(self, reply: WireEvent, trip_reference: str) -> bool:
        """Whether the turn of the front desk's words sent a change of the trip."""
        return any(
            (each["request"], each.get("reference")) == ("trip_change", trip_reference)
            for each in (await self.stored(reply)).get("sent") or []
        )

    async def asked_for_a_yes(self, workflow_id: str) -> bool:
        """Whether a record of the workflow asks for a yes to the option restated in it. The end of
        an earlier choice is a record too, and asks for none."""
        for event in self.announced(workflow_id):
            for part in (await self.stored(event)).get("parts") or []:
                if part.get("ask") == "confirm_choice":
                    return True
        return False


def cause(event: WireEvent) -> str | None:
    """The id of the event answered by an activation publishing this one, where it holds one."""
    return getattr(event, "causationid", None)


class Stopped(Exception):
    """An outcome of the act is missing: what is missing."""


def told_in_the_chat(heard: Heard, trip_id: int) -> WireEvent | None:
    """The entry of the chat telling the trip's latest proposal told there, among the events heard,
    those of Act 1 included: the event caused by a proposal of the trip. None in a later run of the
    act, whose reader resumes where the earlier one stopped."""
    proposals = {
        e.id
        for e in heard.events
        if e.type == types.PROPOSAL_READY and e.data["trip_id"] == trip_id
    }
    told = [e for e in heard.events if e.type == IN_THE_CHAT and cause(e) in proposals]
    return max(told, key=lambda e: e.data["seq"], default=None)


def step(text: str) -> None:
    print(f"\n== {text}", flush=True)


# --- the act


async def refused_text(unknown: Phone) -> str:
    """Step 1: a text of a number of no customer, answered at the webhook. Returns the text's id."""
    step(f"1. A text of a number of no customer, {unknown.number}")
    message_id = uuid4().hex[:12]
    on_screen("[phone]", f"{unknown.number} texts:\n  {HELLO}")
    answer = await unknown.text(HELLO, message_id)
    if answer["accepted"]:
        raise Stopped(f"the text of {unknown.number} was taken, where it is refused")
    on_screen("[phone]", f"The SMS channel answers:\n  {answer['reply']}")
    return message_id


async def on_two_channels(
    act: TwoScreens,
    unknown: Phone,
    trips: Trips = trips_of,
    within: float = REPLY_WITHIN,
    proposed_within: float = PROPOSAL_WITHIN,
) -> bool:
    """The five steps: True once each outcome is told on the channel where it was asked for."""
    annas = await trips(CUSTOMER_IDS[ANNA])
    trip = trip_to_change(annas)
    if trip is None:
        print(f"\n{nothing_to_change(annas)}", flush=True)
        return False
    try:
        refused = await refused_text(unknown)

        step(f"2. Anna texts a change of her trip {trip['trip_reference']}")
        text = await act.texts(change(trip), "the text")
        reply = await act.until(
            lambda: act.replied(text), within, "no words of the front desk answered Anna's text"
        )
        if not await act.sent_a_change(reply, trip["trip_reference"]):
            raise Stopped(f"the front desk sent no change of the trip {trip['trip_reference']}")

        step("3. With the change being planned, Anna asks a question in the chat")
        question = await act.writes(QUESTION, "the question in the chat")
        answer = await act.until(
            lambda: act.replied(question),
            within,
            "no words of the front desk answered Anna's question",
        )
        fact = await act.until(
            lambda: act.fact(text, *ANSWERS), proposed_within, "no answer of booking to the change"
        )
        told = await act.until(lambda: act.told(fact), within, f"no entry telling {fact.type}")
        if fact.type != types.PROPOSAL_READY:
            raise Stopped(f"booking answered the change with {fact.type}, and proposed nothing")
        reference = fact.data["proposal_reference"]

        came = "by SMS, in brief" if told.type == BY_SMS else "in the chat, where it was due by SMS"
        step(f"4. The change's proposal came {came}. The earlier one, as told in the chat, in full")
        earlier = told_in_the_chat(act.heard, trip["trip_id"])
        if earlier is None:
            print("\nThis run heard no proposal of the trip told in the chat: compare with Act 1's, above.", flush=True)  # fmt: skip
        else:
            on_screen("[chat] ", await act.entry(earlier))

        step(f"5. Anna chooses option {OPTION} of {reference} in the chat")
        chosen = await act.writes(choice(reference), "the choice in the chat")
        await act.until(
            lambda: act.replied(chosen), within, "no words of the front desk answered Anna's choice"
        )
        if not await act.asked_for_a_yes(chosen):
            raise Stopped("the front desk restated no option, so a yes would answer nothing")
        yes = await act.writes(YES, "the yes in the chat")
        approved = await act.until(
            lambda: act.fact(yes, *CHOICE_ANSWERS), within, "no answer of booking to the choice"
        )
        approval = await act.until(
            lambda: act.told(approved), within, f"no entry telling {approved.type}"
        )
        if approved.type != types.ITINERARY_APPROVED:
            raise Stopped(f"booking refused the choice with {approved.type}")
    except Stopped as stopped:
        print(f"\nThe act stops: {stopped}.", flush=True)
        return False

    where = [
        ("the reply to Anna's text", reply, BY_SMS),
        ("the change's proposal", told, BY_SMS),
        ("the answer to her question", answer, IN_THE_CHAT),
        ("the approval", approval, IN_THE_CHAT),
    ]
    print(flush=True)
    for channel, place in PLACES.items():
        told_there = [named for named, event, _ in where if event.type == channel]
        if told_there:
            print(f"Told {place}: {', '.join(told_there)}.", flush=True)
    away = [(named, due) for named, event, due in where if event.type != due]
    for named, due in away:
        print(f"The act expected {named} {PLACES[due]}.", flush=True)
    if act.texted(refused) is not None:
        print(f"The text of {unknown.number} became an event, where it leaves none.", flush=True)
        return False
    print(f"The text of {unknown.number} left no event.", flush=True)
    if away:
        return False
    console.success("One conversation on two channels: each outcome came where it was asked for.")
    return True


async def main() -> int:
    async with event_broker("TextMessages", start="beginning") as broker:
        heard = Heard()
        act = TwoScreens(Phone(ANNAS_PHONE), WebChat(ANNA), heard)
        heard.showing = act.noted
        await heard.listen(broker)
        listening = asyncio.create_task(broker.run())
        done = await on_two_channels(act, Phone(UNKNOWN_PHONE))
        await hang_up(listening)
    return 0 if done else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
