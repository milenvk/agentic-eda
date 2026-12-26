"""The customer of Acts 1 and 2: a model playing Anna at the web chat, with the goal of its act.

Run as `python customer.py a_trip_in_one_chat` (Act 1) or `python customer.py two_parties`
(Act 2). The act's goal file, in `goals/`, is the customer's whole prompt: who the customer is,
the new trip wanted, how to answer the agency, and the two answers. Its days are filled at each
run from `gate_support.days`, so the trip wanted lies after the day of the run on every run.

The script opens the customer's socket, then asks its model at the start and after each message
of the agency (the messages arriving together read in one request) for one of two answers, each
a call of a tool. Each entry of the agency is handed to the model as `web_chat.shown` writes it,
its kind told by the frame's field: the front desk's words, or a record of the agency, every
line of its text indented under its label; at column 0 too, the label of a record's ask, and under
the front desk's words a marker for each request sent. The two tools: `send`, with a message posted
over HTTP under a `client_msg_id` generated for it in this run, or `wait`. Code reads which tool was
called, never the answer's words. An answer calling no tool, or both, is asked again once, told that
nothing of it reached the agency, then taken as waiting, and the script says so.
The model never ends the act: code does, in one of four ways.

- The act's awaited fact, read through the port, for the trip created in this run:
  `booking.ItineraryApproved` for Act 1 and the first `booking.ProposalReady` for Act 2. The
  script ends with exit code 0.
- The cap of twelve messages: the model asks to send a thirteenth.
- The act's time limit.
- A model call failing: the act ends with the error. The script retries nothing itself.

At each of the last three the script says where it stopped, and ends with an error.

The customer's model is the reader's `LLM_MODEL`, with the provider's key and base address
read from `.env` as the agents read theirs. A temperature is sent only when `LLM_TEMPERATURE` is
set and a reasoning effort only when `LLM_REASONING_EFFORT` is, the two settings of every model
call, with `drop_params`, so a route taking neither leaves it out.
"""

import asyncio
import json
import os
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from string import Template

import litellm
from web_chat import ANNA, TICK, TYPING, Heard, WebChat, generated_id, hang_up, said, shown

from agentic_eda import console
from agentic_eda.connect import event_broker
from gate_support import days
from travel_agency import event_types as types

GOALS = Path(__file__).parent / "goals"
CAP = 12  # the most messages the customer sends in one run of an act
# The first request's one message besides the goal, before the agency has written anything.
OPENING = "The chat is open, and the agency has written nothing yet."
# The end of a second request, where the first answer called neither tool alone.
CORRECTION = (
    "A note from the chat, not from the agency: your last answer reached nobody, because it did "
    "not call exactly one of your two tools. Call `send`, with the message as its text, or `wait`."
)
NAMES = {ANNA: "Anna"}
DAY = timedelta(days=1)

# The customer's two answers, as the tools of its model call: the model calls one of them.
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "send",
            "description": "Send the customer's next message to the agency in the chat.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "description": "The message, exactly as the customer types it in the chat.",
                    }
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "wait",
            "description": "Send nothing, and wait for the agency's next message.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]

Ask = Callable[[list[dict]], Awaitable[object]]  # the model's message, as LiteLLM returns it


@dataclass(frozen=True)
class Act:
    title: str
    account: str  # the customer's web account
    awaited: str  # the fact ending the act, of the trip created in the run
    within: float  # the act's time limit, in seconds


# The time limits, sized from the times measured on Claude Haiku 5.5: a turn of the Front Desk
# about 4 seconds, a scoping turn about 5, a plan about 12 seconds an item at the median and 30
# at the most, and a trip's scoping and proposing turns together 21 seconds at the median and
# 45 at the most. A run of Act 1 is about eight turns of the Front Desk with booking's and the
# planner's part between them; Act 2 ends at the first proposal.
ACTS = {
    "a_trip_in_one_chat": Act("Act 1, a trip in one chat", ANNA, types.ITINERARY_APPROVED, 480),
    "two_parties": Act(
        "Act 2, two parties and a journey that may move a day", ANNA, types.PROPOSAL_READY, 360
    ),
}


def goal(name: str, today: date | None = None) -> str:
    """The goal file of an act, its days filled from the first day of a trip counted from the day
    of the run."""
    first = days.first_day(today)
    on = {
        "leave": first,  # Anna's day of departure from New York
        "arrive": first + DAY,  # her overnight flight lands the next day
        "back": first + 7 * DAY,
        "david_leaves": first + DAY,
        "home": first + 8 * DAY,
    }
    text = (GOALS / f"{name}.md").read_text()
    return Template(text).substitute({variable: said(day) for variable, day in on.items()})


def settings() -> dict:
    """The arguments of the customer's model call besides its messages: the reader's model, and
    each of the two settings of every model call only when it is set."""
    model = os.environ.get("LLM_MODEL")
    if not model:
        sys.exit("LLM_MODEL names no model: the customer's model is the reader's, set in .env.")
    chosen = {"model": model, "drop_params": True}
    if temperature := os.environ.get("LLM_TEMPERATURE"):
        chosen["temperature"] = float(temperature)
    if effort := os.environ.get("LLM_REASONING_EFFORT"):
        chosen["reasoning_effort"] = effort
    return chosen


class Spent:
    """What the customer's model calls of a run cost: calls, tokens, and LiteLLM's price for
    them, where it knows the model's."""

    def __init__(self) -> None:
        self.calls = self.input = self.output = 0
        self.dollars: float | None = 0.0

    def add(self, response) -> None:
        self.calls += 1
        usage = getattr(response, "usage", None)
        if usage is not None:
            self.input += usage.prompt_tokens or 0
            self.output += usage.completion_tokens or 0
        try:
            price = litellm.completion_cost(completion_response=response)
        except Exception:
            price = None
        self.dollars = None if price is None or self.dollars is None else self.dollars + price

    def __str__(self) -> str:
        price = (
            f"about {self.dollars * 100:.2f} cents"
            if self.dollars is not None
            else "a price LiteLLM does not know"
        )
        return (
            f"the customer's model: {self.calls} calls, {self.input:,} input and "
            f"{self.output:,} output tokens, {price}"
        )


spent = Spent()


async def ask_model(messages: list[dict]):
    """One answer of the customer's model: its message, with the tools called."""
    response = await litellm.acompletion(messages=messages, tools=TOOLS, **settings())
    spent.add(response)
    return response.choices[0].message


@dataclass(frozen=True)
class Answer:
    text: str | None  # the message to send, or None for waiting


def answer_of(message) -> Answer | None:
    """The customer's answer, read from the one tool called: `send` with its text, or `wait`.
    An answer calling no tool, more than one, or another tool, or calling `send` with no text,
    is neither: None. The answer's own text is never read."""
    calls = getattr(message, "tool_calls", None) or []
    if len(calls) != 1:
        return None
    name, arguments = calls[0].function.name, calls[0].function.arguments
    if name == "wait":
        return Answer(None)
    if name != "send":
        return None
    try:
        text = json.loads(arguments or "{}").get("text")
    except (ValueError, AttributeError):
        return None
    return Answer(text) if isinstance(text, str) and text.strip() else None


@dataclass(frozen=True)
class Ending:
    status: int  # the script's exit code: 0 at the awaited fact, 1 otherwise


class Conversation:
    """One run of an act: the customer's messages and the agency's, until code ends it."""

    def __init__(
        self,
        act: Act,
        goal: str,
        ask: Ask,
        chat: WebChat,
        heard: Heard,
        *,
        cap: int = CAP,
        within: float | None = None,
    ) -> None:
        self.act, self.goal, self.ask, self.chat, self.heard = act, goal, ask, chat, heard
        self.cap = cap
        self.within = act.within if within is None else within
        self.who = NAMES.get(act.account, act.account)
        self.said: list[tuple[str, str]] = []  # (role, text): the customer's and the agency's
        self.sent = 0
        self.began = 0.0

    async def run(self) -> Ending:
        loop = asyncio.get_running_loop()
        self.began = loop.time()
        print(
            f"\n{self.act.title}: {self.who} at the web chat. The act ends on "
            f"{self.act.awaited} of the trip created in this run, within {self.cap} messages "
            f"and {self.within:g} seconds.",
            flush=True,
        )
        try:
            async with asyncio.timeout(self.within) as limit:
                ending = await self._converse()
        except TimeoutError:
            if not limit.expired():
                raise
            ending = self._stops(f"at its time limit of {self.within:g} seconds")
        print(f"\n  {self._done()}", flush=True)
        return ending

    def messages(self, correction: str | None = None) -> list[dict]:
        """The model's request: the goal, the opening, and the conversation so far, the
        customer's messages as the model's own and the agency's run together between them, then
        the correction of an answer that called neither tool alone, where there is one."""
        sent = [{"role": "system", "content": self.goal}, {"role": "user", "content": OPENING}]
        correcting = [("user", correction)] if correction else []
        for role, text in self.said + correcting:
            if role == "user" and sent[-1]["role"] == "user":
                sent[-1] = {"role": "user", "content": f"{sent[-1]['content']}\n\n{text}"}
            else:
                sent.append({"role": role, "content": text})
        return sent

    async def _converse(self) -> Ending:
        async with self.chat.socket() as frames:
            while True:
                if self._awaited() is not None:
                    return self._ends()
                try:
                    answer = await self._answer()
                except Exception as error:
                    return self._stops(f"on a failed model call: {error!r}")
                if self._awaited() is not None:
                    return self._ends()  # code ends the act, whatever the model said
                if answer.text is None:
                    print(f"\n{self.who} waits.", flush=True)
                elif self.sent == self.cap:
                    return self._stops(
                        f"at its cap of {self.cap} messages: the customer's model asked to send "
                        f"one more"
                    )
                else:
                    await self._post(answer.text)
                if not await self._agency_writes(frames):
                    return self._ends()

    async def _answer(self) -> Answer:
        """The model's answer. Where it calls neither tool alone, the model is told so and asked
        once more, and a second such answer is taken as waiting."""
        answer = answer_of(await self.ask(self.messages()))
        if answer is not None:
            return answer
        print(
            "\nThe customer's model gave no single call of send or wait: asked once more.",
            flush=True,
        )
        answer = answer_of(await self.ask(self.messages(CORRECTION)))
        if answer is not None:
            return answer
        print("Again no single call of send or wait: taken as waiting.", flush=True)
        return Answer(None)

    async def _post(self, text: str) -> None:
        print(f"\n{self.who} writes: {text}", flush=True)
        id = await self.chat.post(text, generated_id(self.act.account))
        self.heard.started(id)
        self.sent += 1
        self.said.append(("assistant", text))

    async def _agency_writes(self, frames: asyncio.Queue) -> bool:
        """Wait for the agency's next message, and take every other one arrived with it: True;
        or for the awaited fact: False."""
        while self._awaited() is None:
            getting = asyncio.ensure_future(frames.get())
            hearing = asyncio.ensure_future(self.heard.news())
            done, pending = await asyncio.wait(
                {getting, hearing}, timeout=TICK, return_when=asyncio.FIRST_COMPLETED
            )
            for waiting in pending:
                waiting.cancel()
            if not done:
                print("Still waiting...", flush=True)
            if getting not in done:
                continue
            arrived = [getting.result()]
            while not frames.empty():
                arrived.append(frames.get_nowait())
            # The typing frame holds no entry, and the customer's own message, sent back once
            # stored, is no message of the agency's: it is printed as it is posted (`_post`).
            told = [
                shown(frame) for frame in arrived if frame != TYPING and frame["kind"] != "customer"
            ]
            if not told:
                continue
            for text in told:
                print(f"\n{text}", flush=True)
                self.said.append(("user", text))
            return True
        return False

    def _awaited(self):
        found = self.heard.of_trip(self.act.awaited)
        return found[0] if found else None

    def _ends(self) -> Ending:
        fact = self._awaited()
        named = fact.data.get("proposal_reference") or self.heard.trip().data["trip_reference"]
        print(flush=True)
        console.success(f"{fact.type} arrived for {named}: the act ends here, decided by code.")
        return Ending(0)

    def _stops(self, how: str) -> Ending:
        print(f"\nThe act stops {how}. Where it stopped:", flush=True)
        trip = self.heard.trip()
        if trip is None:
            print("  no trip created in this run;", flush=True)
        else:
            proposals = [e.data["proposal_reference"] for e in self.heard.of_trip(types.PROPOSAL_READY)]  # fmt: skip
            told = ", ".join(proposals) if proposals else "none"
            print(f"  trip {trip.data['trip_reference']} created in this run, proposals {told};", flush=True)  # fmt: skip
        print(f"  waiting for {self.act.awaited} of the trip created in this run;", flush=True)
        agency = [text for role, text in self.said if role == "user"]
        if agency:
            print(f"  the agency's last message:\n{indented(agency[-1], 4)}", flush=True)
        return Ending(1)

    def _done(self) -> str:
        seconds = asyncio.get_running_loop().time() - self.began
        plans = len(self.heard.of_trip(types.PLAN_REQUESTED))
        proposals = len(self.heard.of_trip(types.PROPOSAL_READY))
        return (
            f"{counted(self.sent, 'message')} sent in {seconds:.0f} seconds; for the trip of this "
            f"run, {counted(plans, 'plan request')} and {counted(proposals, 'proposal')}."
        )


def counted(number: int, thing: str) -> str:
    return f"{number} {thing}{'' if number == 1 else 's'}"


def indented(text: str, by: int = 2) -> str:
    return "\n".join(f"{' ' * by}{line}" for line in text.splitlines())


async def main(name: str) -> int:
    act = ACTS[name]
    text = goal(name)
    model = settings()["model"]  # a model with no name stops the act before it starts
    print(f"the customer's model is {model}", flush=True)
    # A new reader of the broker asks for its history, so it reads what was published while it
    # was joining; a reader of an earlier run resumes where it stopped.
    async with event_broker(f"Customer-{name}", start="beginning") as broker:
        heard = Heard()
        await heard.listen(broker)
        listening = asyncio.create_task(broker.run())
        ending = await Conversation(act, text, ask_model, WebChat(act.account), heard).run()
        await hang_up(listening)
    print(f"  {spent}.", flush=True)
    return ending.status


if __name__ == "__main__":
    named = sys.argv[1] if len(sys.argv) > 1 else ""
    if named not in ACTS:
        sys.exit(f"Name an act: {' or '.join(ACTS)}.")
    sys.exit(asyncio.run(main(named)))
