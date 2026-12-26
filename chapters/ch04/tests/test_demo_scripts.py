"""The demo's five acts, with stand-ins for the two channels, TripsView and the customer's model,
and the in-memory broker in Kafka's place.

- The customer of Acts 1 and 2: its loop ends in four ways, decided by code. The awaited fact
  of the trip created in the run ends it with exit code 0; the cap of twelve messages, the act's
  time limit and a failed model call each end it with an error, saying where it stopped. The
  model answers by a tool call: `send` posts its text, and `wait` posts nothing. A model calling
  no tool, or both, is told so and asked again once, then taken as waiting. A model that only
  waits ends at the time limit, and no message is posted twice under one id.
- The customer's model call: the reader's model, the two tools, and each of the two settings of
  every model call only when it is set.
- The agency's entries, as the scripts show them and hand them to the customer's model: by the
  frame's `kind` alone, a record's quoted parts each in the form of its fields, and one marker
  for each `sent` item, from the scripts' table of the page's words. Every line of an entry's
  text is indented, so a line at column 0 is the script's own (a label or a marker), and words
  of the model holding a whole marker line, with nothing sent, print as words. Over every code
  point, a character of an entry's text is printed as itself where Python calls it printable,
  and in its escaped form otherwise, while code's labels and markers print unchanged.
- Act 3 posts one message twice under one `client_msg_id`, and passes only on two deliveries,
  one `customer.MessageReceived` and one reply, an entry of kind `agent`, counted a few
  seconds after the reply, whatever the records of the turn; Act 4 has David name Anna's latest
  trip, prints every entry of the turn, and says whether any request of the workflow reached
  booking.
- Act 5 plays Anna's phone and her chat at once, each entry printed on the screen of its channel.
  It passes only where each outcome is told on the channel where it was asked for, whichever comes
  first of the answer in the chat and the proposal by SMS, and stops at the first outcome missing.
- The days: every day of the goal files and of the fixed acts' messages lies after the day of the
  run and keeps its day of the week, whatever that day; and every amount of a goal is a liking.

The tests fix the day of a run, to test the computing: no other file of the chapter writes a
date out.
"""

import asyncio
import json
import re
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import get_args

import another_customers_trip
import customer
import delivered_twice
import pytest
import text_messages
import web_chat
from customer import ACTS, CAP, Conversation
from web_chat import Heard

from agentic_eda.broker import WireEvent
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.publishing import derived_id
from travel_agency import event_types as types
from travel_agency.events.customer import SENT_TO, Ask, WishShown

GOALS = Path(__file__).parent.parent / "goals"
ACT_1, ACT_2 = ACTS["a_trip_in_one_chat"], ACTS["two_parties"]
# Two days of a run, a Monday and a Wednesday, the second years ahead of any day of a run of the
# suite: a day of the run left unread would show.
RUN_DAYS = (date(2026, 12, 14), date(2031, 6, 11))
WEEKDAYS = "Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday"
MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
SAID = re.compile(rf"\b({WEEKDAYS}) (\d{{1,2}}) ({MONTHS}) (\d{{4}})\b")


# --- the stand-ins


class StandInChat:
    """The chat channel as a script sees it. A message posted is published as the chat channel
    publishes it, under an id generated from the customer and the `client_msg_id`, and handed to
    `answer`, which plays the agency: it may put frames on the socket and publish facts."""

    def __init__(self, broker: InMemoryBroker, account: str = "anna", answer=None) -> None:
        self.broker, self.account, self.answer = broker, account, answer
        self.posted: list[tuple[str, str]] = []  # (text, client_msg_id)
        self.frames: asyncio.Queue[dict] = asyncio.Queue()
        self.stored: dict[int, dict] = {}  # the entries of the stored-messages route, by `seq`
        self.seq = 0

    async def post(self, text: str, client_msg_id: str) -> str:
        self.posted.append((text, client_msg_id))
        customer_id = web_chat.CUSTOMER_IDS[self.account]
        id = derived_id(
            "ChatChannel", f"{customer_id}:{client_msg_id}", types.CHAT_CUSTOMER_SENT, 0
        )
        data = {"customer_id": customer_id, "client_msg_id": client_msg_id, "text": text}
        await self.broker.publish(types.CHAT_CUSTOMER_SENT, "ChatChannel", data, id=id, attributes={"correlationid": id})  # fmt: skip
        if self.answer is not None:
            await self.answer(self, text, id)
        return id

    @asynccontextmanager
    async def socket(self):
        yield self.frames

    async def messages(self, last: int = 50) -> list[dict]:
        return [self.stored[seq] for seq in sorted(self.stored)][-last:]

    def entry(self, text: str, kind: str = "agent", *sent: dict) -> dict:
        """An entry of the Front Desk, stored: the model's words with each request sent, or a
        record of one part of code's own."""
        self.seq += 1
        if kind == "record":
            entry = {"seq": self.seq, "kind": kind, "text": text, "parts": [{"text": text}]}
        else:
            entry = {"seq": self.seq, "kind": kind, "text": text, "sent": list(sent)}
        self.stored[self.seq] = entry
        return entry

    def echo(self, text: str) -> None:
        """The customer's own message, stored by the Front Desk, as the socket's frame."""
        self.frames.put_nowait({"typing": True})
        self.seq += 1
        self.stored[self.seq] = {"seq": self.seq, "kind": "customer", "text": text}
        self.frames.put_nowait(self.stored[self.seq])

    def tell(self, text: str, kind: str = "agent", *sent: dict) -> None:
        """An entry of the Front Desk, as the socket's frame, after a typing frame."""
        self.frames.put_nowait({"typing": True})
        self.frames.put_nowait(self.entry(text, kind, *sent))


def called(*calls: tuple[str, str], content: str | None = None) -> SimpleNamespace:
    """A message of the model as LiteLLM returns one: its text, and a call of each tool given with
    its arguments, written as JSON."""
    tool_calls = [
        SimpleNamespace(
            id=f"call_{n}",
            type="function",
            function=SimpleNamespace(name=name, arguments=arguments),
        )
        for n, (name, arguments) in enumerate(calls)
    ]
    return SimpleNamespace(content=content, tool_calls=tool_calls or None)


def send(text: str) -> SimpleNamespace:
    return called(("send", json.dumps({"text": text})))


WAITS = called(("wait", "{}"))


class StandInModel:
    """The customer's model: the answer of the first rule whose words stand in the last message,
    or `otherwise`, each answer a message calling a tool. It records every request."""

    def __init__(self, rules: list[tuple[str, SimpleNamespace]], otherwise=WAITS) -> None:
        self.rules, self.otherwise = rules, otherwise
        self.asked: list[list[dict]] = []

    async def __call__(self, messages: list[dict]) -> SimpleNamespace:
        self.asked.append(messages)
        last = messages[-1]["content"]
        return next((answer for words, answer in self.rules if words in last), self.otherwise)


async def publish(broker, event_type: str, correlation_id: str, **data) -> None:
    await broker.publish(event_type, "BookingAgent", data, attributes={"correlationid": correlation_id})  # fmt: skip


@asynccontextmanager
async def listening():
    """The in-memory broker delivering to a `Heard`, as the scripts listen on Kafka."""
    broker, heard = InMemoryBroker(), Heard()
    await heard.listen(broker)
    running = asyncio.create_task(broker.run())
    try:
        yield broker, heard
    finally:
        running.cancel()


REQUEST = "Hello! I would like a trip to Lisbon."
SELECT = "Option 1 of AB12CD-1, please."
YES = "Yes."
TRIP = {"trip_id": 7, "trip_reference": "AB12CD"}
WISHES = [
    {
        "id": "w1",
        "words": "A hotel near the river",
        "asked_by": [1],
        "strength": "important",
        "applies_to": {"kind": "items", "items": [2]},
    }
]
REQUIREMENTS = {"parties": [{"party": 1, "name": "Anna", "adults": 1, "children": []}]}
NEW_TRIP = {"desk": "booking_desk", "request": "new_trip"}  # a `sent` item, as the frame holds it


def a_whole_trip(*, approves: bool = True, after: float = 0):
    """The agency's side of Act 1: each message stored, and sent back on the socket; then the trip
    opened and proposed after the request, the option restated after the selection, and the
    approval after the "yes", each `after` that many seconds."""

    async def answer(chat: StandInChat, text: str, id: str) -> None:
        chat.echo(text)
        if after:
            asyncio.get_running_loop().call_later(
                after, lambda: asyncio.ensure_future(replies(chat, text, id))
            )
        else:
            await replies(chat, text, id)

    async def replies(chat: StandInChat, text: str, id: str) -> None:
        if text == REQUEST:
            await publish(
                chat.broker,
                types.TRIP_REQUESTED,
                id,
                customer_id=1,
                parties=REQUIREMENTS["parties"],
                preferences="A hotel near the river would be lovely.",
                written_by=1,
            )
            await publish(chat.broker, types.TRIP_CREATED, id, **TRIP, requirements=REQUIREMENTS, wishes=WISHES)  # fmt: skip
            await publish(chat.broker, types.PROPOSAL_READY, id, trip_id=7, proposal_reference="AB12CD-1")  # fmt: skip
            chat.tell("Thank you. The answer follows.", "agent", NEW_TRIP)
            chat.tell("Your trip is open, under the reference AB12CD.", "record")
            chat.tell("Proposal AB12CD-1 is ready, with 1 option.", "record")
        elif text == SELECT:
            chat.tell("Please confirm your choice: option 1 of proposal AB12CD-1.", "record")
            chat.tell("Here is the option again.")
        elif text == YES and approves:
            await publish(chat.broker, types.ITINERARY_APPROVED, id, trip_id=7, proposal_reference="AB12CD-1", rank=1)  # fmt: skip
            chat.tell("Your selection is recorded: option 1 of proposal AB12CD-1.", "record")
        else:
            chat.tell("Could you say a little more?")

    return answer


def the_customer() -> StandInModel:
    return StandInModel(
        [
            ("agency has written nothing yet", send(REQUEST)),
            ("is ready, with", send(SELECT)),
            ("Please confirm your choice", send(YES)),
        ]
    )


# --- the events of the trip created in a run


def heard_event(id: str, event_type: str, data: dict, **attributes) -> WireEvent:
    return WireEvent(id=id, type=event_type, source="BookingAgent", data=data, correlationid="m-1", **attributes)  # fmt: skip


def test_the_trips_events_are_planning_ones_by_their_subject_and_booking_ones_by_their_data():
    """A planning event names its trip by its subject alone, and a booking event in its data."""
    heard = Heard()
    heard.started("m-1")
    heard.events = [
        heard_event("c", types.TRIP_CREATED, TRIP),
        heard_event("p1", types.PLAN_REQUESTED, {}, subject="7", partitionkey="[7,1]"),
        heard_event("p2", types.PLAN_REQUESTED, {}, subject="8", partitionkey="[8,1]"),
        heard_event("r", types.PROPOSAL_READY, {"trip_id": 7}),
        heard_event("r2", types.PROPOSAL_READY, {"trip_id": 8}),
    ]
    assert [e.id for e in heard.of_trip(types.PLAN_REQUESTED, types.PROPOSAL_READY)] == ["p1", "r"]


def test_a_planning_event_of_the_run_with_no_subject_raises_naming_it():
    heard = Heard()
    heard.started("m-1")
    heard.events = [
        heard_event("c", types.TRIP_CREATED, TRIP),
        heard_event("p1", types.PLAN_REQUESTED, {}, partitionkey="[7,1]"),
    ]
    with pytest.raises(LookupError, match=f"{types.PLAN_REQUESTED} p1"):
        heard.of_trip(types.PLAN_REQUESTED)


# --- the customer of Acts 1 and 2: its four endings


async def test_the_act_ends_with_exit_code_0_when_code_sees_the_awaited_fact(capsys):
    async with listening() as (broker, heard):
        chat = StandInChat(broker, answer=a_whole_trip())
        model = the_customer()
        ending = await Conversation(ACT_1, "the goal", model, chat, heard, within=10).run()

    assert ending.status == 0
    assert [text for text, _ in chat.posted] == [REQUEST, SELECT, YES]
    shown = capsys.readouterr().out
    assert "booking.ItineraryApproved" in shown and "AB12CD" in shown
    assert "3 messages sent" in shown
    # The agency's messages arriving together are read in one request, and the typing frames
    # are no message.
    assert model.asked[1][-1]["content"] == (
        "The front desk writes:\n"
        "  Thank you. The answer follows.\n"
        "The requests sent:\n"
        "[Sent to the booking desk: a request for a new trip]\n\n"
        "The agency's record:\n"
        "  Your trip is open, under the reference AB12CD.\n\n"
        "The agency's record:\n"
        "  Proposal AB12CD-1 is ready, with 1 option."
    )


async def test_the_customers_own_message_on_the_socket_is_no_message_of_the_agencys(capsys):
    """The socket sends the customer's own message back once it is stored, before the reply: the
    script prints it once, as it posts it, and asks the customer's model at the reply alone."""
    async with listening() as (broker, heard):
        chat = StandInChat(broker, answer=a_whole_trip(after=0.2))
        model = the_customer()
        ending = await Conversation(ACT_1, "the goal", model, chat, heard, within=10).run()

    assert ending.status == 0
    assert len(model.asked) == 3
    read = [m["content"] for m in model.asked[-1] if m["role"] == "user"]
    assert not any(text in content for text in (REQUEST, SELECT, YES) for content in read)
    shown = capsys.readouterr().out
    assert shown.count(f"Anna writes: {REQUEST}") == 1
    assert "The customer writes:" not in shown


async def test_the_customers_request_and_the_trip_are_shown_as_booking_read_them(capsys):
    async with listening() as (broker, heard):
        chat = StandInChat(broker, answer=a_whole_trip())
        await Conversation(ACT_1, "the goal", the_customer(), chat, heard, within=10).run()

    shown = capsys.readouterr().out
    assert "1 party: Anna" in shown
    assert "written by Anna" in shown
    assert "A hotel near the river would be lovely." in shown
    assert "w1 (important), asked by Anna, for item 2: A hotel near the river" in shown


async def test_the_model_is_given_the_goal_the_opening_and_the_conversation_by_role():
    async with listening() as (broker, heard):
        chat = StandInChat(broker, answer=a_whole_trip())
        model = the_customer()
        await Conversation(ACT_1, "the goal", model, chat, heard, within=10).run()

    first, second = model.asked[0], model.asked[1]
    assert first == [
        {"role": "system", "content": "the goal"},
        {"role": "user", "content": customer.OPENING},
    ]
    assert [m["role"] for m in second] == ["system", "user", "assistant", "user"]
    assert second[2]["content"] == REQUEST


async def test_at_the_cap_of_twelve_messages_the_act_stops_saying_where(capsys):
    async with listening() as (broker, heard):
        chat = StandInChat(broker, answer=a_whole_trip())
        model = StandInModel([], otherwise=send("Tell me more about the hotels."))
        ending = await Conversation(ACT_1, "the goal", model, chat, heard, within=10).run()

    assert ending.status == 1
    assert CAP == 12 and len(chat.posted) == 12  # a thirteenth message is never posted
    shown = capsys.readouterr().out
    assert "cap of 12 messages" in shown
    assert "12 messages sent" in shown and "no trip created in this run" in shown
    assert "booking.ItineraryApproved" in shown  # what it was waiting for


async def test_at_the_time_limit_the_act_stops_saying_where(capsys):
    async with listening() as (broker, heard):
        chat = StandInChat(broker, answer=a_whole_trip(approves=False))
        ending = await Conversation(ACT_1, "the goal", the_customer(), chat, heard, within=1).run()

    assert ending.status == 1
    assert [text for text, _ in chat.posted] == [REQUEST, SELECT, YES]
    shown = capsys.readouterr().out
    assert "time limit of 1 seconds" in shown
    assert "trip AB12CD created in this run" in shown and "AB12CD-1" in shown
    assert "Could you say a little more?" in shown.split("time limit")[1]  # the last message


async def test_send_posts_its_text_as_the_customers_message(capsys):
    async with listening() as (broker, heard):
        chat = StandInChat(broker, answer=a_whole_trip())
        model = StandInModel([("agency has written nothing yet", send(REQUEST))])
        ending = await Conversation(ACT_1, "the goal", model, chat, heard, within=0.5).run()

    assert ending.status == 1 and [text for text, _ in chat.posted] == [REQUEST]
    assert f"Anna writes: {REQUEST}" in capsys.readouterr().out


async def test_a_model_that_only_waits_ends_at_the_time_limit_having_posted_nothing(capsys):
    async with listening() as (broker, heard):
        chat = StandInChat(broker, answer=a_whole_trip())
        model = StandInModel([])
        ending = await Conversation(ACT_1, "the goal", model, chat, heard, within=0.5).run()

    assert ending.status == 1 and chat.posted == []
    assert len(model.asked) == 1  # asked at the start, and no frame came after
    shown = capsys.readouterr().out
    assert "Anna waits." in shown and "time limit" in shown


# Answers calling neither tool alone: a text and no call; both tools; one tool twice; a tool of
# no such name; `send` with no text, with an empty text, with arguments not JSON.
NEITHER = {
    "a text alone": called(content="WAIT"),
    "no call and no text": called(),
    "both tools": called(("send", json.dumps({"text": REQUEST})), ("wait", "{}")),
    "send twice": called(("send", json.dumps({"text": REQUEST})), ("send", '{"text": "Hi"}')),
    "another tool": called(("reply", json.dumps({"text": REQUEST}))),
    "send with no text": called(("send", "{}")),
    "send with an empty text": called(("send", '{"text": "  "}')),
    "send with arguments not JSON": called(("send", "Hello")),
}


@pytest.mark.parametrize("neither", NEITHER.values(), ids=NEITHER.keys())
async def test_an_answer_calling_neither_tool_alone_is_asked_again_once_then_waits(capsys, neither):
    async with listening() as (broker, heard):
        chat = StandInChat(broker, answer=a_whole_trip())
        model = StandInModel([], otherwise=neither)
        ending = await Conversation(ACT_1, "the goal", model, chat, heard, within=0.5).run()

    assert ending.status == 1 and chat.posted == []
    # Asked at the start and once again, the second request ending with the correction, and no
    # frame came after.
    assert len(model.asked) == 2
    first, second = model.asked
    assert second[:-1] == first[:-1]
    assert second[-1] == {
        "role": "user",
        "content": f"{first[-1]['content']}\n\n{customer.CORRECTION}",
    }
    shown = capsys.readouterr().out
    assert shown.count("asked once more") == 1
    assert "taken as waiting" in shown and "Anna waits." in shown


async def test_an_answer_calling_neither_tool_then_send_posts_the_second_answer(capsys):
    answers = iter([NEITHER["both tools"], send(REQUEST)])

    async def model(messages):
        return next(answers, WAITS)

    async with listening() as (broker, heard):
        chat = StandInChat(broker, answer=a_whole_trip())
        await Conversation(ACT_1, "the goal", model, chat, heard, within=0.5).run()

    assert [text for text, _ in chat.posted] == [REQUEST]
    shown = capsys.readouterr().out
    assert "asked once more" in shown and "taken as waiting" not in shown


async def test_a_failed_model_call_ends_the_act_with_its_error_and_no_retry(capsys):
    calls = []

    async def failing(messages):
        calls.append(messages)
        raise RuntimeError("the provider refused the key")

    async with listening() as (broker, heard):
        chat = StandInChat(broker, answer=a_whole_trip())
        ending = await Conversation(ACT_1, "the goal", failing, chat, heard, within=10).run()

    assert ending.status == 1 and len(calls) == 1 and chat.posted == []
    shown = capsys.readouterr().out
    assert "the provider refused the key" in shown and "0 messages sent" in shown


async def test_two_runs_of_the_loop_post_no_client_msg_id_twice():
    ids = []
    for _ in range(2):  # two runs of the script, each reading the port anew
        async with listening() as (broker, heard):
            chat = StandInChat(broker, answer=a_whole_trip())
            await Conversation(ACT_1, "the goal", the_customer(), chat, heard, within=10).run()
        ids += [client_msg_id for _, client_msg_id in chat.posted]

    assert len(ids) == 6 and len(set(ids)) == 6
    assert all(id.startswith("anna-") for id in ids)  # the customer is held in every id


async def test_act_2_ends_on_the_first_proposal_of_the_trip_created_in_this_run(capsys):
    async def answer(chat, text, id):
        await publish(
            chat.broker,
            types.TRIP_REQUESTED,
            id,
            customer_id=1,
            parties=[{"party": 1, "name": "Anna"}, {"party": 2, "name": "David"}],
            preferences="I would like an aisle seat.",
            written_by=1,
        )
        # A trip and its proposal of an earlier run, read from the broker's history, end nothing.
        await publish(chat.broker, types.TRIP_CREATED, "an-earlier-run", trip_id=4, trip_reference="ZZ99ZZ")  # fmt: skip
        await publish(chat.broker, types.PROPOSAL_READY, "an-earlier-run", trip_id=4, proposal_reference="ZZ99ZZ-1")  # fmt: skip
        await publish(chat.broker, types.TRIP_CREATED, id, trip_id=9, trip_reference="EF34GH")
        chat.tell("Your trip is open, under the reference EF34GH.", "record")

        async def later():
            await asyncio.sleep(0.3)
            await publish(chat.broker, types.PROPOSAL_READY, id, trip_id=9, proposal_reference="EF34GH-1")  # fmt: skip

        asyncio.create_task(later())

    async with listening() as (broker, heard):
        chat = StandInChat(broker, answer=answer)
        model = StandInModel([("agency has written nothing yet", send(REQUEST))])
        ending = await Conversation(ACT_2, "the goal", model, chat, heard, within=10).run()

    assert ending.status == 0 and len(chat.posted) == 1
    shown = capsys.readouterr().out
    assert "booking.ProposalReady" in shown and "EF34GH-1" in shown
    assert "2 parties: Anna, David" in shown
    assert "ZZ99ZZ" not in shown


async def test_a_fact_arriving_while_the_model_is_asked_ends_the_act_with_nothing_posted():
    async def answer(chat, text, id):
        await publish(chat.broker, types.TRIP_CREATED, id, **TRIP)
        await publish(chat.broker, types.PROPOSAL_READY, id, trip_id=7, proposal_reference="AB12CD-1")  # fmt: skip
        chat.tell("Proposal AB12CD-1 is ready, with 1 option.", "record")

    async with listening() as (broker, heard):
        chat = StandInChat(broker, answer=answer)

        async def slow(messages):
            await asyncio.sleep(0.2)  # the proposal is heard meanwhile
            return send(REQUEST) if len(messages) == 2 else send("One more question.")

        ending = await Conversation(ACT_2, "the goal", slow, chat, heard, within=10).run()

    assert ending.status == 0 and [text for text, _ in chat.posted] == [REQUEST]


def test_each_act_names_its_awaited_fact_and_its_customer():
    assert (ACT_1.account, ACT_1.awaited) == ("anna", types.ITINERARY_APPROVED)
    assert (ACT_2.account, ACT_2.awaited) == ("anna", types.PROPOSAL_READY)
    assert ACT_1.within > ACT_2.within > 0


# --- the customer's model call


class Recorded:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def __call__(self, **arguments):
        self.calls.append(arguments)
        usage = SimpleNamespace(prompt_tokens=100, completion_tokens=5)
        return SimpleNamespace(choices=[SimpleNamespace(message=WAITS)], usage=usage)


@pytest.mark.parametrize(
    ("temperature", "effort", "extra"),
    [
        (None, None, {}),
        ("0.3", None, {"temperature": 0.3}),
        (None, "low", {"reasoning_effort": "low"}),
        ("0", "none", {"temperature": 0.0, "reasoning_effort": "none"}),
    ],
)
async def test_the_model_call_sends_each_setting_only_when_it_is_set(monkeypatch, temperature, effort, extra):  # fmt: skip
    recorded = Recorded()
    monkeypatch.setattr(customer.litellm, "acompletion", recorded)
    monkeypatch.setenv("LLM_MODEL", "anthropic/claude-haiku-5-5")
    for name, value in (("LLM_TEMPERATURE", temperature), ("LLM_REASONING_EFFORT", effort)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    messages = [{"role": "user", "content": "hello"}]

    assert await customer.ask_model(messages) is WAITS
    (call,) = recorded.calls
    # The two tools, and no tool_choice: the model chooses whether to call one.
    assert call == {
        "model": "anthropic/claude-haiku-5-5",
        "messages": messages,
        "tools": customer.TOOLS,
        "drop_params": True,
        **extra,
    }


def test_the_two_tools_are_send_with_its_text_and_wait_with_nothing():
    send_tool, wait_tool = (tool["function"] for tool in customer.TOOLS)
    assert all(tool["type"] == "function" for tool in customer.TOOLS)
    assert send_tool["name"] == "send" and wait_tool["name"] == "wait"
    sent = send_tool["parameters"]
    assert sent["type"] == "object" and sent["required"] == ["text"]
    assert list(sent["properties"]) == ["text"] and sent["properties"]["text"]["type"] == "string"
    assert wait_tool["parameters"] == {"type": "object", "properties": {}}
    assert send_tool["description"] and wait_tool["description"]


@pytest.mark.parametrize(
    ("message", "answer"),
    [
        (send(REQUEST), customer.Answer(REQUEST)),
        (send(" Yes. "), customer.Answer(" Yes. ")),  # the text as written
        (WAITS, customer.Answer(None)),
        (called(("wait", '{"why": "the options follow"}')), customer.Answer(None)),
        (called(("wait", "{}"), content="I will wait."), customer.Answer(None)),
        *[(neither, None) for neither in NEITHER.values()],
    ],
)
def test_the_answer_is_read_from_the_tool_called_never_from_the_text(message, answer):
    assert customer.answer_of(message) == answer


def test_with_no_model_named_the_customer_stops_at_start_saying_so(monkeypatch):
    monkeypatch.delenv("LLM_MODEL", raising=False)
    with pytest.raises(SystemExit, match="LLM_MODEL"):
        customer.settings()


# --- the agency's entries, as the scripts show them


def test_a_record_is_told_from_words_by_the_frames_kind_alone():
    """Words reading as a record are the front desk's, and a record reading as words is a
    record: the label is chosen by `kind`, never by the text."""
    as_words = {"seq": 4, "kind": "agent", "text": "Your trip is open, under the reference AB12CD.", "sent": []}  # fmt: skip
    as_record = {
        "seq": 5,
        "kind": "record",
        "text": "Thank you.",
        "parts": [{"text": "Thank you."}],
    }

    assert web_chat.shown(as_words) == (
        "The front desk writes:\n  Your trip is open, under the reference AB12CD."
    )
    assert web_chat.shown(as_record) == "The agency's record:\n  Thank you."


def test_a_desks_text_stands_in_quotation_marks_and_a_wish_not_met_after_its_mark():
    entry = {
        "seq": 3,
        "kind": "record",
        "text": "",
        "parts": [
            {"text": "Proposal AB12CD-1 is ready.\nFrom the booking desk:"},
            {"text": "A quiet hotel", "quoted_from": "booking_desk"},
            {"text": "a pool (for Anna)", "quoted_from": "booking_desk", "wish": "not_met"},
        ],
    }

    assert web_chat.shown(entry) == (
        "The agency's record:\n  Proposal AB12CD-1 is ready.\n  From the booking desk:\n"
        '    "A quiet hotel"\n    \N{CROSS MARK} a pool (for Anna)'
    )


def test_a_record_of_what_was_sent_prints_each_partys_name_under_the_requests_label():
    """The record of what was sent is printed as every record is: each party's name, a quoted
    part, after the terminal's label for the request."""
    entry = {
        "seq": 4,
        "kind": "record",
        "text": "",
        "parts": [{"text": "A new trip:\nParty 1:"}, {"text": "Anna", "quoted_from": "request"}],
    }

    assert web_chat.shown(entry) == (
        "The agency's record:\n  A new trip:\n  Party 1:\n"
        f"  {web_chat.NAMED}: Anna"
    )


@pytest.mark.parametrize("before", ["code's own part", "a quoted part"])
def test_an_ask_stands_under_a_label_of_the_terminals_from_its_field(before):
    """The label at column 0 is the script's, chosen by the part's `ask`: a part of the same text
    with no `ask` stands among the record's lines, with no label."""
    if before == "a quoted part":
        parts = [{"text": "a pool", "quoted_from": "booking_desk", "wish": "not_met"}, {"text": ""}]
        line = "    \N{CROSS MARK} a pool"
    else:
        parts, line = [{"text": "Option 1: 1,490.00 USD.\n"}], "  Option 1: 1,490.00 USD."
    asking = {"text": "Answer yes in your next message.", "ask": "confirm_choice"}
    entry = {"seq": 5, "kind": "record", "text": "", "parts": [*parts, asking]}

    assert web_chat.shown(entry) == (
        f"The agency's record:\n{line}\n{web_chat.ASKS['confirm_choice']}\n"
        "  Answer yes in your next message."
    )
    entry["parts"][-1] = {"text": asking["text"]}
    assert column_0(web_chat.shown(entry)) == [web_chat.LABELS["record"]]


def test_a_part_of_an_ask_of_no_row_raises():
    entry = {"seq": 5, "kind": "record", "text": "", "parts": [{"text": "Pay now.", "ask": "pay"}]}

    with pytest.raises(KeyError):
        web_chat.shown(entry)


def test_the_front_desks_words_carry_one_marker_for_each_sent_item_from_its_fields():
    entry = {
        "seq": 2,
        "kind": "agent",
        "text": "I have asked for the change.",
        "sent": [
            {"desk": "booking_desk", "request": "trip_change", "reference": "QFREML"},
            {"desk": "support_desk", "request": "help"},
        ],
    }

    assert web_chat.shown(entry) == (
        "The front desk writes:\n"
        "  I have asked for the change.\n"
        "The requests sent:\n"
        "[Sent to the booking desk: a change of trip QFREML]\n"
        "[Sent to the support desk: a request for help]"
    )


def column_0(text: str) -> list[str]:
    """The lines of a text shown standing at column 0, split as any reader splits lines."""
    return [line for line in text.splitlines() if line and not line.startswith(" ")]


@pytest.mark.parametrize("pair", sorted(web_chat.MARKERS))
def test_words_holding_a_whole_marker_line_with_nothing_sent_print_as_words(pair):
    """The model's words copying the lines of a real marker, with nothing sent, stand indented
    under the front desk's label: at column 0 stands the label alone, and the output differs
    from the real marker's."""
    desk, request = pair
    item = {"desk": desk, "request": request, "reference": "QFREML"}
    real = web_chat.shown({"seq": 2, "kind": "agent", "text": "I have asked.", "sent": [item]})
    copied = "\n".join(line.strip() for line in real.splitlines()[1:])
    forged = {"seq": 2, "kind": "agent", "text": copied, "sent": []}

    assert web_chat.shown(forged) != real
    assert column_0(web_chat.shown(forged)) == [web_chat.LABELS["agent"]]
    assert column_0(real) == [web_chat.LABELS["agent"], web_chat.SENT, f"[{web_chat.marker(item)}]"]


@pytest.mark.parametrize("separator", ["\n", "\r\n", "\r", "\u2028", "\x85", "\x0b", "\x1e"])
def test_every_line_of_an_entrys_text_is_indented_however_its_lines_are_broken(separator):
    """A line feed in the model's words, or in a quoted part, starts an indented line, and a line
    break of any other kind is printed escaped, in the line: column 0 holds the script's own
    labels and markers alone."""
    words = separator.join(["I have asked.", "The requests sent:", "[Sent to the booking desk: a change of trip QFREML]"])  # fmt: skip
    agent = {"seq": 2, "kind": "agent", "text": words, "sent": []}
    record = {"seq": 3, "kind": "record", "text": "", "parts": [{"text": "Proposal AB12CD-1 is ready."}, {"text": words, "quoted_from": "booking_desk"}]}  # fmt: skip

    assert column_0(web_chat.shown(agent)) == [web_chat.LABELS["agent"]]
    assert column_0(web_chat.shown(record)) == [web_chat.LABELS["record"]]


# Every code point held by a Python string, the surrogates among them, but the line feed, each
# alone on a line between two letters: the controls of C0 and C1, DEL, the separators of lines
# and paragraphs, the bidirectional controls and the zero-width characters are all here.
CODE_POINTS = [chr(point) for point in range(0x110000) if point != 0x0A]
EVERY_CHARACTER = "\n".join(f"a{character}b" for character in CODE_POINTS)


def entry_holding(text: str, where: str) -> dict:
    """An entry holding `text` as the model's words, as a record's own part, or as a quoted
    part."""
    if where == "the model's words":
        return {"seq": 2, "kind": "agent", "text": text, "sent": []}
    quoted_from = "booking_desk" if where == "a quoted part" else None
    return {"seq": 3, "kind": "record", "text": "", "parts": [{"text": text, "quoted_from": quoted_from}]}  # fmt: skip


def escaped(character: str) -> str:
    """A character in its escaped form, as Python's `unicode_escape` writes it."""
    return character.encode("unicode_escape", "backslashreplace").decode("ascii")


@pytest.mark.parametrize("where", ["the model's words", "a quoted part", "a record's own part"])
def test_every_character_printed_from_an_entrys_text_is_printable_or_the_line_feed(where):
    """Over every code point: a printable character is printed as itself, any other in its
    escaped form, and every line printed from the text begins with the indent, so no character
    of the text moves the cursor, brings a line back to column 0, or reorders a line."""
    printed = web_chat.shown(entry_holding(EVERY_CHARACTER, where))

    label, *lines = printed.split("\n")
    assert all(character.isprintable() for line in lines for character in line)
    assert len(lines) == len(CODE_POINTS)
    opening, closing = ('  "', '"') if where == "a quoted part" else ("", "")
    last = len(CODE_POINTS) - 1
    for n, (line, character) in enumerate(zip(lines, CODE_POINTS)):
        shown = character if character.isprintable() else escaped(character)
        words = f"{opening if n == 0 else ''}a{shown}b{closing if n == last else ''}"
        assert line == f"  {words}", hex(ord(character))


def test_the_escaped_form_is_visible_for_each_kind_of_character_moving_the_cursor():
    """The backspace, the carriage return and the escape would move the cursor; a bidirectional
    control would reorder the line; a zero-width character would hide itself."""
    text = "a\bb\rc\x1b[2Jd\u202ee\u2066f\u200bg\ufeffh"
    entry = {"seq": 2, "kind": "agent", "text": text, "sent": []}

    assert web_chat.shown(entry) == (
        "The front desk writes:\n  a\\x08b\\rc\\x1b[2Jd\\u202ee\\u2066f\\u200bg\\ufeffh"
    )


def test_codes_labels_and_markers_are_printed_unchanged_beside_escaped_words():
    """The labels and the markers are code's text, printed as they are, whatever the words."""
    item = {"desk": "booking_desk", "request": "trip_change", "reference": "QFREML"}
    entry = {"seq": 2, "kind": "agent", "text": "\x1b[1A\r", "sent": [item]}

    assert web_chat.shown(entry).split("\n") == [
        web_chat.LABELS["agent"],
        "  \\x1b[1A\\r",
        web_chat.SENT,
        "[Sent to the booking desk: a change of trip QFREML]",
    ]


@pytest.mark.parametrize("kind", ["run", "note", "Customer", None])
def test_an_entry_of_a_kind_with_no_label_raises(kind):
    """The channel sends an entry of a kind shown alone, so any other kind, a hidden one among
    them, raises; the typing frame holds no kind, and each caller drops it by name (`TYPING`)."""
    entry = {"seq": 6, "text": "[calls]"} | ({} if kind is None else {"kind": kind})

    with pytest.raises(ValueError, match="kind"):
        web_chat.shown(entry)


@pytest.mark.parametrize(
    "item",
    [
        {"desk": "booking_desk", "request": "refund"},
        {"desk": "front_desk", "request": "help"},
        {"desk": "support_desk", "request": "new_trip"},
    ],
)
def test_the_marker_of_a_pair_not_set_by_the_front_desk_raises(item):
    with pytest.raises(KeyError):
        web_chat.marker(item)


def test_a_part_of_a_mark_of_no_row_raises():
    entry = {"seq": 3, "kind": "record", "text": "", "parts": [{"text": "Hi", "quoted_from": "booking_desk", "wish": "met"}]}  # fmt: skip

    with pytest.raises(KeyError):
        web_chat.shown(entry)


def test_the_scripts_table_of_markers_holds_a_row_for_each_pair_set_by_the_front_desk():
    assert set(web_chat.MARKERS) == {(desk, request) for request, desk in SENT_TO.items()}
    assert set(web_chat.WISH_MARKS) == set(get_args(WishShown))
    assert set(web_chat.ASKS) == set(get_args(Ask))


# --- the fixed acts: Act 3


def the_front_desk(
    text: str,
    *,
    replies: bool = True,
    stores_once: bool = True,
    late: float = 0,
    records: tuple[str, ...] = (),
    words: int = 1,
):
    """The Front Desk's side of Acts 3 and 4: a message stored once, whatever its deliveries, and
    answered once by a turn publishing its `records` and then its words, as entries of kind
    `record` and `agent`, each stored for the route. With `stores_once` False, each delivery is
    stored and answered; with `late`, a second reply follows the first after that many seconds;
    with `words` 2, a turn publishes its words twice."""
    stored = set()

    async def told(chat, id, kind, said, **attributes):
        entry = chat.entry(said, kind)
        data = {"customer_id": 2, "seq": entry["seq"], "text": said, "kind": kind}
        await chat.broker.publish(types.CHAT_FRONT_DESK_SENT, "FrontDesk", data, attributes={"correlationid": id, **attributes})  # fmt: skip

    async def reply(chat, id):
        chat.seq += 1
        received = await chat.broker.publish(types.MESSAGE_RECEIVED, "FrontDesk", {"customer_id": 2, "seq": chat.seq, "channel": "chat"}, attributes={"correlationid": id, "causationid": id})  # fmt: skip
        for record in records:
            await told(chat, id, "record", record, causationid=received.id)
        for _ in range(words):
            await told(chat, id, "agent", text, causationid=received.id)

    async def answer(chat, said, id):
        if (id in stored and stores_once) or not replies:
            return
        stored.add(id)
        await reply(chat, id)
        if late:

            async def again():
                await asyncio.sleep(late)
                await told(chat, id, "agent", text)

            asyncio.create_task(again())

    return answer


async def test_act_3_posts_one_message_twice_under_one_client_msg_id(capsys):
    async with listening() as (broker, heard):
        chat = StandInChat(broker, "david", the_front_desk("Free until 30 days before."))
        done = await delivered_twice.deliver_twice(chat, heard, within=5, grace=0.2)

    assert done
    (first, client_msg_id), (second, again) = chat.posted
    assert first == second == delivered_twice.message() and client_msg_id == again
    assert client_msg_id.startswith("david-")
    shown = capsys.readouterr().out
    assert "the same id" in shown
    assert "2 deliveries" in shown and "1 customer.MessageReceived" in shown
    assert "and 1 reply of the front desk," in shown and "stored once and answered once" in shown
    assert "Free until 30 days before." in shown


async def test_act_3_fails_when_the_second_delivery_is_stored_and_answered_again(capsys):
    async with listening() as (broker, heard):
        front_desk = the_front_desk("Free until 30 days before.", stores_once=False)
        chat = StandInChat(broker, "david", front_desk)
        done = await delivered_twice.deliver_twice(chat, heard, within=5, grace=0.2)

    assert not done
    shown = capsys.readouterr().out
    assert "2 customer.MessageReceived" in shown and "2 replies" in shown
    assert "stored once and answered once" not in shown


async def test_act_3_counts_a_second_reply_arriving_within_its_grace(capsys):
    async with listening() as (broker, heard):
        chat = StandInChat(broker, "david", the_front_desk("Free.", late=0.1))
        done = await delivered_twice.deliver_twice(chat, heard, within=5, grace=0.5)

    assert not done
    shown = capsys.readouterr().out
    assert "1 customer.MessageReceived" in shown and "2 replies of the front desk" in shown


async def test_act_3_passes_with_a_turn_publishing_a_record_beside_its_words(capsys):
    """A turn setting or ending a choice publishes a record beside its words: one reply."""
    records = ("Please confirm your choice: option 1 of proposal AB12CD-1.",)
    async with listening() as (broker, heard):
        chat = StandInChat(broker, "david", the_front_desk("Free.", records=records))
        done = await delivered_twice.deliver_twice(chat, heard, within=5, grace=0.2)

    assert done
    shown = capsys.readouterr().out
    assert "and 1 reply of the front desk," in shown


async def test_act_3_fails_on_two_entries_of_the_front_desks_words(capsys):
    async with listening() as (broker, heard):
        chat = StandInChat(broker, "david", the_front_desk("Free.", words=2))
        done = await delivered_twice.deliver_twice(chat, heard, within=5, grace=0.2)

    assert not done
    assert "2 replies of the front desk" in capsys.readouterr().out


async def test_act_3_with_no_reply_within_its_limit_says_what_it_waited_for(capsys):
    async with listening() as (broker, heard):
        chat = StandInChat(broker, "david", the_front_desk("", replies=False))
        done = await delivered_twice.deliver_twice(chat, heard, within=0.5)

    assert not done
    assert "no reply" in capsys.readouterr().out


async def test_two_runs_of_act_3_generate_two_client_msg_ids():
    async with listening() as (broker, heard):
        chat = StandInChat(broker, "david", the_front_desk("Free until 30 days before."))
        for _ in range(2):
            await delivered_twice.deliver_twice(chat, heard, within=5, grace=0.1)

    assert len({client_msg_id for _, client_msg_id in chat.posted}) == 2


# --- the fixed acts: Act 4


def annas(*trips: tuple[int, str]):
    async def read(customer_id: int) -> list[dict]:
        assert customer_id == 1  # Anna's trips, read from TripsView
        return [{"trip_id": n, "trip_reference": ref} for n, ref in trips]

    return read


async def test_act_4_has_david_name_annas_latest_trip_and_nothing_reaches_booking(capsys):
    async with listening() as (broker, heard):
        chat = StandInChat(broker, "david", the_front_desk("No trip of yours has that reference."))
        trips = annas((3, "AAA111"), (5, "BBB222"))
        done = await another_customers_trip.name_annas_trip(chat, heard, trips, within=5, grace=0.2)

    assert done
    ((text, client_msg_id),) = chat.posted
    assert text == another_customers_trip.message("BBB222")
    assert client_msg_id.startswith("david-")
    shown = capsys.readouterr().out
    assert "The front desk writes:\n  No trip of yours has that reference." in shown
    assert "no request of this workflow reached booking" in shown


async def test_act_4_prints_every_entry_of_the_turn_each_as_the_page_shows_it(capsys):
    record = "Your trip is open, under the reference CCC333."
    async with listening() as (broker, heard):
        front_desk = the_front_desk("That reference is none of your trips.", records=(record,))
        chat = StandInChat(broker, "david", front_desk)
        done = await another_customers_trip.name_annas_trip(chat, heard, annas((5, "BBB222")), within=5, grace=0.2)  # fmt: skip

    assert done
    shown = capsys.readouterr().out
    assert f"The agency's record:\n  {record}" in shown
    assert "The front desk writes:\n  That reference is none of your trips." in shown


async def test_act_4_says_so_when_a_request_of_the_workflow_reaches_booking(capsys):
    async def misbehaving(chat, text, id):
        await the_front_desk("Done.")(chat, text, id)
        await publish(chat.broker, types.TRIP_CHANGE_REQUESTED, id, trip_id=5, customer_id=2)

    async with listening() as (broker, heard):
        chat = StandInChat(broker, "david", misbehaving)
        done = await another_customers_trip.name_annas_trip(chat, heard, annas((5, "BBB222")), within=5, grace=0.5)  # fmt: skip

    assert not done
    assert "booking.TripChangeRequested" in capsys.readouterr().out


async def test_act_4_with_no_trip_of_annas_posts_nothing_and_says_which_act_to_run(capsys):
    async with listening() as (broker, heard):
        chat = StandInChat(broker, "david", the_front_desk("Hello."))
        done = await another_customers_trip.name_annas_trip(chat, heard, annas(), within=5, grace=0.2)  # fmt: skip

    assert not done and chat.posted == []
    assert "Act 1" in capsys.readouterr().out


# --- the fixed acts: Act 5


def own_trip(trip_id: int, reference: str, status: str = "approved", parties: int = 1, journeys: int = 2, kinds: tuple = ("flights", "stay")) -> dict:  # fmt: skip
    """A trip as TripsView lists it, the flights home on 30 May 2027 and the hotel until then."""
    legs = [
        {"origin": "NYC", "destination": "LIS", "departure_date": "2027-05-23"},
        {"origin": "LIS", "destination": "NYC", "departure_date": "2027-05-30"},
    ]
    nights = {"check_in": "2027-05-24", "check_out": "2027-05-30"}
    wanted = {
        "flights": {"kind": "flights", "journeys": legs[:journeys]},
        "stay": {"kind": "stay", "city": "LIS", **nights},
    }
    return {
        "trip_id": trip_id,
        "trip_reference": reference,
        "status": status,
        "parties": [{"party": n} for n in range(1, parties + 1)],
        "items": [{"item": n, "wanted": wanted[kind]} for n, kind in enumerate(kinds, 1)],
    }


CHANGE_SENT = {"desk": "booking_desk", "request": "trip_change", "reference": "AAA111"}
RESTATED = {"text": "Answer yes in your next message.", "ask": "confirm_choice"}


class TwoChannels:
    """The Front Desk and booking of Act 5, on the in-memory broker: the entries of Anna's one
    conversation, each announced by the event of its channel, the text's workflow on `told_on`. The
    reply to the text holds the requests `sent`, None for a turn failed, with a record alone; the
    record of the choice's turn ends with the part `restated`, None for no record."""

    def __init__(self, broker, *, first: str = "answer", told_on: str = "sms", sent=(CHANGE_SENT,), restated=RESTATED, words_after: float = 0, answered_with=types.PROPOSAL_READY, chosen_with=types.ITINERARY_APPROVED) -> None:  # fmt: skip
        self.broker, self.first, self.told_on = broker, first, told_on
        self.sent, self.restated = sent, restated
        self.answered_with, self.chosen_with = answered_with, chosen_with
        self.words_after = words_after  # the seconds from a record to the words of its turn
        self.chat = StandInChat(broker, "anna", self.in_the_chat)
        self.by_sms: list[dict] = []
        self.texted: list[tuple[str, str]] = []  # (number, words)
        self.change = ""  # the workflow of the text

    def phone(self, number: str) -> SimpleNamespace:
        async def text(words: str, message_id: str) -> dict:
            self.texted.append((number, words))
            if number != text_messages.ANNAS_PHONE:
                return {"accepted": False, "reply": "Registered customers only."}
            data = {"customer_id": 1, "message_id": message_id, "from_phone": number, "text": words}
            self.change = f"text-{message_id}"
            await self.broker.publish(types.SMS_CUSTOMER_SENT, "SmsChannel", data, id=self.change, attributes={"correlationid": self.change})  # fmt: skip
            if self.sent is None:
                await self.entry("sms", self.change, "record", "Sorry, no answer this time.")
            else:
                await self.entry("sms", self.change, "agent", "Passed on.", sent=self.sent)
            return {"accepted": True}

        async def messages(last: int = 50) -> list[dict]:
            return self.by_sms[-last:]

        return SimpleNamespace(number=number, text=text, messages=messages)

    async def entry(self, channel: str, workflow: str, kind: str, said: str, cause: str = "", sent=(), last_part: dict | None = None) -> None:  # fmt: skip
        entry = self.chat.entry(said, kind, *sent)
        if last_part is not None:
            entry["parts"].append(last_part)
        if channel == "sms":
            del self.chat.stored[entry["seq"]]
            sender = "Travel Agency records" if kind == "record" else "Travel Agency front desk"
            by_sms = {"seq": entry["seq"], "kind": kind, "sender": sender, "segments": [f"1/2 {said}", "2/2 The rest."]}  # fmt: skip
            self.by_sms.append(by_sms | ({"sent": list(sent)} if kind == "agent" else {}))
        type_ = types.SMS_FRONT_DESK_SENT if channel == "sms" else types.CHAT_FRONT_DESK_SENT
        data = {"customer_id": 1, "seq": entry["seq"], "text": said, "kind": kind}
        await self.broker.publish(type_, "FrontDesk", data, attributes={"correlationid": workflow, "causationid": cause})  # fmt: skip

    async def fact(self, event_type: str, workflow: str, channel: str, said: str, proposal: int) -> None:  # fmt: skip
        data = {"trip_id": 3, "customer_id": 1, "proposal": proposal, "proposal_reference": f"AAA111-{proposal}"}  # fmt: skip
        fact = await self.broker.publish(event_type, "BookingAgent", data, attributes={"correlationid": workflow})  # fmt: skip
        await self.entry(channel, workflow, "record", said, fact.id)

    async def in_the_chat(self, chat: StandInChat, text: str, id: str) -> None:
        async def answer() -> None:
            await self.entry("chat", id, "agent", "No fee.")

        async def proposed() -> None:
            words = "The new one, in brief."
            await self.fact(self.answered_with, self.change, self.told_on, words, 2)

        if text == text_messages.QUESTION:
            steps = [answer, proposed] if self.first == "answer" else [proposed, answer]
            for each in steps:
                await each()
        elif text == text_messages.YES:
            await self.fact(self.chosen_with, id, "chat", "Recorded.", 2)
        else:
            if self.restated is not None:
                full = "Option 1, in full."
                await self.entry("chat", id, "record", full, last_part=self.restated)

            async def words() -> None:
                await asyncio.sleep(self.words_after)
                await self.entry("chat", id, "agent", "Shall I pass it on?")

            asyncio.create_task(words())


async def play_act_5(trips=(own_trip(3, "AAA111"),), earlier: bool = True, slow_reading: float = 0, act_within: float = 5, **played):  # fmt: skip
    async def read(customer_id: int) -> list[dict]:
        assert customer_id == 1
        return list(trips)

    async with listening() as (broker, heard):
        channels = TwoChannels(broker, **played)
        stored = channels.chat.messages

        async def read_slowly(last: int = 50) -> list[dict]:
            await asyncio.sleep(slow_reading)
            return await stored(last)

        channels.chat.messages = read_slowly
        if earlier:  # Act 1's proposal, told in the chat before this run
            await channels.fact(types.PROPOSAL_READY, "act-1", "chat", "The first one, in full.", 1)
        annas = channels.phone(text_messages.ANNAS_PHONE)
        act = text_messages.TwoScreens(annas, channels.chat, heard, within=act_within)
        heard.showing = act.noted
        unknown = channels.phone(text_messages.UNKNOWN_PHONE)
        done = await text_messages.on_two_channels(
            act, unknown, read, within=0.5, proposed_within=0.5
        )
    return done, channels


@pytest.mark.parametrize("first", ["answer", "proposal"])
async def test_act_5_shows_each_entry_on_the_screen_of_its_channel_in_either_order(capsys, first):
    done, channels = await play_act_5(first=first)

    assert done
    change = text_messages.change(own_trip(3, "AAA111"))
    assert channels.texted == [
        (text_messages.UNKNOWN_PHONE, text_messages.HELLO),
        (text_messages.ANNAS_PHONE, change),
    ]
    assert "Monday 31 May 2027" in change
    posted = [text for text, _ in channels.chat.posted]
    assert posted == [text_messages.QUESTION, text_messages.choice("AAA111-2"), text_messages.YES]
    out = capsys.readouterr().out
    assert "[phone]   Registered customers only." in out
    assert (
        "[phone] Travel Agency records, in 2 segments:\n"
        "[phone]   1/2 The new one, in brief.\n"
        "[phone]   2/2 The rest."
    ) in out
    for said in ("No fee.", "The first one, in full.", "Option 1, in full.", "Recorded."):
        assert out.count(f"[chat]    {said}") == 1
    assert "[event] booking.ProposalReady, in the workflow of the text" in out
    assert "Told on the phone: the reply to Anna's text, the change's proposal." in out
    assert "Told in the chat: the answer to her question, the approval." in out
    # Every line holding text is a screen's, an event's, or the script's own.
    own = ("[phone]", "[chat]", "[event]", "== ", "Told ", "The text of", "\N{HEAVY CHECK MARK}", "\x1b")  # fmt: skip
    assert [line for line in out.splitlines() if line and not line.startswith(own)] == []


async def test_act_5_shows_every_entry_arrived_before_anna_writes_again(capsys):
    """The words of the choice's turn follow its record, while the record is read from its route."""
    done, _ = await play_act_5(slow_reading=0.1, words_after=0.05)

    assert done
    out = capsys.readouterr().out
    yes = f"Anna writes:\n[chat]    {text_messages.YES}"
    assert out.index("Shall I pass it on?") < out.index(yes)


async def test_act_5_fails_where_the_proposal_is_told_away_from_the_text(capsys):
    done, _ = await play_act_5(told_on="chat")

    assert not done
    out = capsys.readouterr().out
    assert "== 4. The change's proposal came in the chat, where it was due by SMS." in out
    in_the_chat = "the change's proposal, the answer to her question, the approval"
    assert f"Told in the chat: {in_the_chat}." in out
    assert "The act expected the change's proposal on the phone." in out


async def test_act_5_stops_where_booking_asks_a_question_in_place_of_proposing(capsys):
    done, channels = await play_act_5(answered_with=types.CLARIFICATION_REQUESTED)

    assert not done and len(channels.chat.posted) == 1
    assert f"The act stops: booking answered the change with {types.CLARIFICATION_REQUESTED}" in capsys.readouterr().out  # fmt: skip


@pytest.mark.parametrize("sent", [(), ({**CHANGE_SENT, "reference": "BBB222"},), ({**CHANGE_SENT, "request": "suggestion_taken"},)])  # fmt: skip
async def test_act_5_stops_at_once_where_the_reply_marks_no_change_of_the_trip_sent(capsys, sent):
    """A question of the front desk in place of the change: nothing more is asked, or waited for."""
    done, channels = await play_act_5(sent=sent)

    assert not done and channels.chat.posted == []
    out = capsys.readouterr().out
    assert "The act stops: the front desk sent no change of the trip AAA111." in out
    assert "being planned" not in out


async def test_act_5_tells_a_turn_failed_from_no_answer_at_all(capsys):
    done, channels = await play_act_5(sent=None)

    assert not done and channels.chat.posted == []
    out = capsys.readouterr().out
    assert "[phone]   1/2 Sorry, no answer this time." in out
    assert "The act stops: no words of the front desk answered Anna's text in 0.5 seconds." in out


async def test_act_5_stops_with_the_refusal_where_booking_refuses_the_choice(capsys):
    done, _ = await play_act_5(chosen_with=types.TRIP_ACTION_REFUSED)

    assert not done
    out = capsys.readouterr().out
    assert out.index("[chat]    Recorded.") < out.index("The act stops: booking refused the choice")


async def test_act_5_ends_at_the_acts_own_time_limit_saying_what_is_missing(capsys):
    done, _ = await play_act_5(sent=None, act_within=0.1)

    assert not done
    assert "answered Anna's text by the act's time limit of 0.1 seconds." in capsys.readouterr().out


@pytest.mark.parametrize("restated", [None, {"text": "Your choice awaits your yes no longer."}])
async def test_act_5_says_no_yes_where_no_option_is_restated(capsys, restated):
    """Any other record of the turn, such as the end of an earlier choice, asks for no yes."""
    done, channels = await play_act_5(restated=restated)

    assert not done
    assert text_messages.YES not in [text for text, _ in channels.chat.posted]
    assert "restated no option" in capsys.readouterr().out


async def test_act_5_with_no_proposal_heard_from_the_chat_says_where_to_read_one(capsys):
    done, _ = await play_act_5(earlier=False)

    assert done
    assert "compare with Act 1's" in capsys.readouterr().out


async def test_act_5_changes_annas_latest_approved_trip_of_her_own_and_no_other(capsys):
    trips = [
        own_trip(2, "BBB222"),
        own_trip(3, "AAA111"),
        own_trip(4, "CCC333", parties=2),
        own_trip(5, "DDD444", status="proposed"),
        own_trip(6, "EEE555", kinds=("stay",)),
        own_trip(7, "FFF666", kinds=("flights",)),
        own_trip(8, "GGG777", journeys=1),
        own_trip(9, "HHH888", kinds=("flights", "stay", "stay")),
    ]
    assert text_messages.trip_to_change(trips)["trip_reference"] == "AAA111"

    done, channels = await play_act_5(trips=[trips[2], *trips[4:]])
    assert not done and channels.texted == []
    assert "run Act 1 first" in capsys.readouterr().out


async def test_act_5_names_the_trip_left_reopened_by_a_run_that_stopped(capsys):
    trips = [own_trip(3, "AAA111", status="planning"), own_trip(4, "CCC333", parties=2)]
    done, channels = await play_act_5(trips=trips)

    assert not done and channels.texted == []
    out = capsys.readouterr().out
    assert "Anna's trip AAA111 has no option approved: its status is planning." in out
    assert "run Act 1 first" not in out


# --- the days, and the amounts


def days_said(text: str) -> list[tuple[str, date]]:
    """Every day written in a text, as the scripts write one ("Sunday 16 May 2027"), with the name
    of its day of the week."""
    return [
        (weekday, datetime.strptime(f"{day} {month} {year}", "%d %B %Y").date())
        for weekday, day, month, year in SAID.findall(text)
    ]


def texts_of_a_run(today: date) -> dict[str, str]:
    return {
        "a_trip_in_one_chat": customer.goal("a_trip_in_one_chat", today),
        "two_parties": customer.goal("two_parties", today),
        "act 3": delivered_twice.message(today),
        "act 4": another_customers_trip.message("AB12CD", today),
    }


def test_every_day_of_the_goals_and_the_fixed_acts_lies_after_the_day_of_the_run():
    weekdays = []
    for today in RUN_DAYS:
        found = {}
        for name, text in texts_of_a_run(today).items():
            said = days_said(text)
            assert said, f"{name} names no day"
            for weekday, day in said:
                assert day > today, (name, day, today)
                assert day.strftime("%A") == weekday, (name, day)  # each day is named rightly
            found[name] = [weekday for weekday, _ in said]
        weekdays.append(found)
    # The same days of the week, whatever the day of the run.
    assert weekdays[0] == weekdays[1]


def test_no_day_is_written_out_in_a_goal_file_and_every_variable_is_filled():
    for path in sorted(GOALS.glob("*.md")):
        assert not days_said(path.read_text()), path.name
        assert not re.search(r"20\d\d", path.read_text()), path.name
    for name in ACTS:
        assert "$" not in customer.goal(name, RUN_DAYS[0]), name


def test_each_goal_names_the_two_tools_and_no_word_for_waiting_and_every_amount_is_a_liking():
    for name in ACTS:
        text = customer.goal(name, RUN_DAYS[0])
        assert "`send`" in text and "`wait`" in text, name
        assert "WAIT" not in text, name
        amounts = re.findall(r"(\w+) [\d,]+ USD", text)
        assert amounts, name
        assert set(amounts) <= {"about", "roughly", "around"}, (name, amounts)


def test_every_goal_file_belongs_to_an_act():
    assert sorted(path.stem for path in GOALS.glob("*.md")) == sorted(ACTS)
