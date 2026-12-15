"""The Front Desk's evaluation: a script a run, through the shipped path, judged by code.

A run plays a script (`front_desk_cases.py`, `front_desk_conversations.py`) through the handler
as `app.py` attaches it, on the in-memory broker and stores. Each message of the customer is
published as the chat channel publishes it, a `customer.ChatCustomerSent` whose `time` is the
step's own, and the Front Desk stores it and answers it in a turn of its own. Each fact of the
booking desk is published as that desk publishes it, under the correlation id of the message
starting its workflow, and the Front Desk tells it. The runner stores no row: every row of the
history is written by an activation of the Front Desk, and the stores count any row created
outside one (`rows_outside`). The Front Desk's clock reads the step's time: a turn's entries
are stored at the step's `reply_at`, and a fact told at the step's `at`. `TripsView` is a stand-in
serving each trip at the revision its history has reached: a trip told by a fact from that fact
on, as the latest fact naming it holds it, and a trip told by none from the first step. A fact is
told from its trip at that revision: a trip opened at revision 1, a proposal and a selection
recorded at the proposal's revision.

A turn before the measured one runs on the scripted model (`EARLIER`, served on a port of this
machine), answering with its step's calls and words, and must stage the requests declared by
its step: a turn staging others refuses the script. The measured turn runs on the model of
`FRONT_DESK_MODEL` (else `LLM_MODEL`). In a case, the measured turn is the last. In a
conversation, every turn holding a reference is measured, the run stops at its first wrong
turn, and a fact is published only where a turn staged a request answered by it.

Before any request the runner refuses a script it cannot play, and asserts the checksums of
the prompt file and of the twelve tool schemas as frozen (`PROMPT_SHA256` and `TOOLS_SHA256`):
a changed word of either stops the evaluation. Before the first request of a model in use, it
plays every script's earlier turns on the scripted model, so a script refused costs nothing.

Each run's record is one JSON line, written as soon as the run ends: the six counts of
`checks.py`, the requests staged, the model's words of the turn's `agent` entry (`reply`, empty
at the limit), the scripted or measured answer as the turn's code received it (`model_words`,
None at the limit), the
pending selection before and after, every tool call with its answer, the model requests,
tokens and seconds of the measured turn, and the names of the calls of no tool
(`unoffered_calls`), such as a desk's update shown in the window. Beside them, the log's rows as
stored, the events published, each turn played, and the failures of the invariants
(`checks.invariants`): a failure is a defect of code, and stops the evaluation once its record
is written. No count reads the reply or the model's words. A turn failed, or ended at the limit
of ten requests (its one entry the record of the turn failed, read by its fields), is recorded
with `ended` and every count judged on its case wrong; a run the checks could not judge is
recorded with `unjudged` and the same counts. A conversation's record
holds each turn reached, with its counts, and `stopped`: `wrong` at a wrong turn, `cap` at the
cap, None at its end. A stopped evaluation is continued by the same command, and a run already
recorded is not run again (a conversation stopped at the cap is run again): to run one again,
its line is deleted from the records.

The window recorded for a case's last turn differs from the window of the cases before they
were scripts, each difference following from the path: every opening message, and the "yes" of
B9, is answered by its turn's entries, where none stood: the words "Noted, thank you.", holding
the fields of the request passed on, and for the "yes" of B9 the record of the choice sent
before them; a restatement is a record of the choice awaiting, followed by the scripted words
of its turn, "Noted, thank you."; the earlier change of B12 and of D3 carries the
customer's whole message as its words about wishes; D3 tells its trip opened at revision 1; and
a case of two trips lists them in the order they were opened.

With `--cap`, the runner sums the cost of the runs recorded in the file and in each file of
`--spent-in`, their tokens at the prices of Claude Haiku 5.5, and stops before a measured turn
when that sum and one turn at the limit would pass the cap. After each run it prints the sum
so far.

Run inside the Front Desk's image, from its folder:

    python evals/front_desk_eval.py --scripted
    python evals/front_desk_eval.py --scripted --conversations
    python evals/front_desk_eval.py --runs 3 --cap 1.05
    python evals/front_desk_eval.py --cases A,B,C,G --runs 1 --label local

`--scripted` answers each measured turn with its right calls on the scripted model, with no key
and no network: a dry run of the harness. A count is comparable only with another count from
the same day, on the same build.
"""

import argparse
import asyncio
import hashlib
import json
import os
import re
import sys
import threading
import time
from collections.abc import Iterator, Sequence
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path

import checks
import litellm
import uvicorn
from agentic_eda import connect, eda
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.memory_journal import InMemoryJournal
from agentic_eda.memory_state_view import InMemoryStateView
from agentic_eda.publishing import publish_fact
from front_desk import agent, model, prepare, prompts, turns
from front_desk import app as served
from front_desk_cases import ANSWERED_BY, CASES, CUSTOMER, Case, Says, Told, revision_reached
from front_desk_conversations import ALL_FIXTURES, CONVERSATIONS, Conversation, Turn, turn_case
from scripted_llm_sim import app as simulator
from travel_agency.events.booking import (
    ItineraryApproved,
    ProposalReady,
    TripActionRefused,
    TripCreated,
)
from travel_agency.events.customer import ChatCustomerSent

RUNS = Path(__file__).with_name("runs")
SOURCE = "FrontDesk"
SCRIPTED = "front-desk"  # the scripted model of a dry run's measured turns, after `openai/`
EARLIER = "front-desk-script"  # the scripted model of the earlier turns, after `openai/`

# The freeze: the sha256 of the prompt file, and of the twelve tools as `agent.py` hands them to
# the model (name, description and parameters' JSON schema), in canonical JSON. Both are set
# anew at each freeze of the prompt and the tools, and the evaluation measures that text alone.
PROMPT_SHA256 = "0a25308f9cbe2ea15116167c59079c358db732fdab5ba453fe91044fb3fd5887"
TOOLS_SHA256 = "917d225db477ebe787949a78c5a1d8581cbba3bacebdc556624540f5c74a1c22"

# The cost guard: the prices of Claude Haiku 5.5, in USD a million input and output tokens, and
# about the cost of one turn at the limit of ten requests, the most one turn may add.
INPUT_USD, OUTPUT_USD = 0.10, 0.50
TURN_AT_THE_LIMIT = 0.025

# The request types by the name of their class, as the broker carries them.
TYPES = {
    "booking.TripRequested": "TripRequested",
    "booking.TripChangeRequested": "TripChangeRequested",
    "booking.OptionSelectionRequested": "OptionSelectionRequested",
    "booking.ProposalRejectionRequested": "ProposalRejectionRequested",
    "destination.InspirationRequested": "InspirationRequested",
    "support.SupportRequested": "SupportRequested",
}

Script = Case | Conversation


class Refused(Exception):
    """A script refused by the runner, or a text no longer the frozen one."""


class Capped(Exception):
    """The evaluation stopped before a turn that could pass the cap, with the records so far."""

    def __init__(self, said: str, records: list[dict]) -> None:
        super().__init__(said)
        self.records = records


class Broken(Exception):
    """An invariant failed on a run: a defect of code. The run's record is written."""


def cost(record: dict) -> float:
    """A run's cost in USD, from its tokens."""
    return (record["input_tokens"] * INPUT_USD + record["output_tokens"] * OUTPUT_USD) / 1e6


def turn_cost(turn: dict) -> float:
    """A measured turn's cost in USD, from its tokens: the cost guard's reading of a turn."""
    return cost(turn)


# --- the freeze


def prompt_bytes() -> bytes:
    """The Front Desk's prompt file at the version in use, as `prompts.text` reads it."""
    version = os.environ.get("PROMPT_VERSION", "v1")
    try:
        return resources.files(prompts).joinpath(f"front_desk.{version}.md").read_bytes()
    except FileNotFoundError as missing:
        raise Refused(f"the prompt front_desk.{version}.md is missing") from missing


def tool_definitions() -> dict[str, dict]:
    """The twelve tools as the agent hands them to the model."""
    return {
        name: {
            "description": tool.tool_def.description,
            "parameters": tool.tool_def.parameters_json_schema,
        }
        for name, tool in agent.tools.tools.items()
    }


def canonical(definitions: dict) -> bytes:
    return json.dumps(
        definitions, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()


def checksums() -> tuple[str, str]:
    """The sha256 of the prompt in use and of the tools' definitions."""
    prompt = hashlib.sha256(prompt_bytes()).hexdigest()
    tools = hashlib.sha256(canonical(tool_definitions())).hexdigest()
    return prompt, tools


def assert_frozen() -> None:
    """Refuse to run where the prompt in use or a tool's definition differs from the freeze."""
    if os.environ.get("PROMPT_VERSION", "v1") != "v1":
        raise Refused(f"the prompt version {os.environ['PROMPT_VERSION']} is not the frozen v1")
    prompt, tools = checksums()
    if prompt != PROMPT_SHA256:
        raise Refused(f"the prompt's sha256 is {prompt}, not the frozen {PROMPT_SHA256}")
    if tools != TOOLS_SHA256:
        raise Refused(f"the tools' sha256 is {tools}, not the frozen {TOOLS_SHA256}")


def _descriptions(schema) -> list[str]:
    if isinstance(schema, dict):
        found = [schema["description"]] if isinstance(schema.get("description"), str) else []
        return found + [text for value in schema.values() for text in _descriptions(value)]
    if isinstance(schema, list):
        return [text for value in schema for text in _descriptions(value)]
    return []


def frozen_text() -> str:
    """The prompt and every description of the tools, as the model reads them."""
    written = [prompt_bytes().decode("utf-8")]
    for definition in tool_definitions().values():
        written += [definition["description"] or "", *_descriptions(definition["parameters"])]
    return "\n".join(written)


# --- the texts of a script read by a real model


def _free_texts(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [text for each in value.values() for text in _free_texts(each)]
    if isinstance(value, list):
        return [text for each in value for text in _free_texts(each)]
    return []


def texts_of(script: Script) -> list[str]:
    """Every text written by the evaluation and read by a real model in the script: the
    customer's words of every step, the words and the arguments of every scripted turn, the
    reason of every refusal told, and every text of each trip served or told, as `get_trip`
    returns it (its wishes' words, its options, its suggestions). The calls and words of a
    measured turn are the dry run's, and no real model reads them."""
    texts = []
    for step in script.steps:
        if isinstance(step, Told):
            texts.append(step.reason)
            continue
        texts.append(step.text)
        if measured_in(script, step):
            continue
        texts.append(step.words)
        texts += _free_texts(step.calls)
    for name in trips_of(script):
        texts += _free_texts(ALL_FIXTURES[name].read(include_plans=True))
    return [text for text in texts if text]


def trips_of(script: Script) -> list[str]:
    """Every fixture of the script, served or told, by its name, once each."""
    told = [step.trip for step in script.steps if isinstance(step, Told)]
    return list(dict.fromkeys([*getattr(script, "trips", []), *told]))


def shared_with_frozen(scripts: Sequence[Script]) -> dict[str, list[str]]:
    """Each script sharing a sequence of five words with the frozen prompt or a tool's
    description, by its id, with the sequences shared."""
    frozen = frozen_text()
    names = set(agent.tools.tools)
    found: dict[str, list[str]] = {}
    for script in scripts:
        shared = [
            sequence
            for text in texts_of(script)
            for sequence in checks.shared_sequences(frozen, text, names)
        ]
        if shared:
            found[script.id] = list(dict.fromkeys(shared))
    return found


def measured_in(script: Script, step: Says) -> bool:
    """Whether the step's turn is measured: a case's last, or a conversation's turn."""
    if isinstance(script, Conversation):
        return isinstance(step, Turn)
    return step is script.last


def own_word(case: Case) -> str:
    return checks.word_of(case)


# --- a script refused


def refused(script: Script) -> str | None:
    """Why the runner does not play the script, or None."""
    kind = "case" if isinstance(script, Case) else "conversation"
    for name in getattr(script, "trips", []):
        if name not in ALL_FIXTURES:
            return f"{kind} {script.id} names no trip fixture {name}"
    for step in script.steps:
        if not isinstance(step, Told):
            continue
        if step.trip not in ALL_FIXTURES:
            return f"{kind} {script.id} tells trip {step.trip}, no fixture"
        fixture = ALL_FIXTURES[step.trip]
        numbers = [proposal.number for proposal in fixture.proposals]
        if step.proposal is not None and step.proposal not in numbers:
            return f"trip {step.trip} of {kind} {script.id} holds no proposal {step.proposal}"
        if step.fact == "selection recorded" and fixture.accepted is None:
            return f"trip {step.trip} of {kind} {script.id} holds no option accepted"
        reached = revision_reached(step.fact, fixture, step.proposal)
        if reached is not None and fixture.revision != reached:
            return (
                f"trip {step.trip} of {kind} {script.id} is told at revision {fixture.revision}, "
                f"where its history has reached revision {reached}"
            )
    for name in getattr(script, "trips", []):
        fixture = ALL_FIXTURES[name]
        told = [
            step
            for step in script.steps
            if isinstance(step, Told) and ALL_FIXTURES[step.trip].trip_id == fixture.trip_id
        ]
        if fixture.wishes and not any(step.fact == "trip opened" for step in told):
            return f"{kind} {script.id} holds trip {name}, with wishes, and no step opening it"
        if told and told[-1].trip != name:
            return (
                f"{kind} {script.id} holds trip {name}, where its last fact tells {told[-1].trip}"
            )
    return None


def untold(script: Script) -> list[str]:
    """The fixtures of a case's trips told by no fact: served from the first step."""
    told = {ALL_FIXTURES[step.trip].trip_id for step in script.steps if isinstance(step, Told)}
    return [name for name in getattr(script, "trips", []) if ALL_FIXTURES[name].trip_id not in told]


# --- the trips, served by step


class TripsStandIn:
    """`TripsView`'s two reads, answered from the fixtures served: each trip at the revision its
    history has reached, as the latest fact naming it holds it, and a trip told by no fact as
    the script holds it from the first step. The trips are listed in the order they were first
    served, as `TripsView` lists them in their order of creation."""

    def __init__(self, names: Sequence[str]) -> None:
        self.fixtures = {}
        for name in names:
            self.serve(name)

    def serve(self, name: str) -> None:
        fixture = ALL_FIXTURES[name]
        self.fixtures[fixture.trip_id] = fixture

    def reads(self) -> dict[str, dict]:
        """Each fixture served, by its name, as `get_trip` returns it."""
        return {fixture.name: fixture.read() for fixture in self.fixtures.values()}

    async def get_trip(self, customer_id: int, trip_id: int, include_plans: bool = False) -> dict:
        if customer_id != CUSTOMER or trip_id not in self.fixtures:
            raise LookupError(f"customer {customer_id} has no trip {trip_id}")
        return self.fixtures[trip_id].read(include_plans)

    async def list_customer_trips(self, customer_id: int) -> dict:
        listed = (
            "trip_id",
            "trip_reference",
            "status",
            "requirements_revision",
            "parties",
            "items",
        )
        trips = (
            [fixture.read() for fixture in self.fixtures.values()]
            if customer_id == CUSTOMER
            else []
        )
        return {"trips": [{key: trip[key] for key in listed} for trip in trips]}


# --- the scripted model, on a port of this machine


class Simulator:
    """The scripted model, served on a port of this machine in a thread of this process, once.
    Its rules are kept by model: the earlier turns' under `EARLIER`, a dry run's under
    `SCRIPTED`."""

    _base: str | None = None

    @classmethod
    def base(cls) -> str:
        if cls._base is None:
            server = uvicorn.Server(
                uvicorn.Config(simulator.app, host="127.0.0.1", port=0, log_level="warning")
            )
            threading.Thread(target=server.run, daemon=True).start()
            while not server.started:
                time.sleep(0.01)
            (socket,) = server.servers[0].sockets
            cls._base = f"http://127.0.0.1:{socket.getsockname()[1]}/v1"
        return cls._base


ROUTE = (
    "FRONT_DESK_MODEL",
    "OPENAI_API_BASE",
    "OPENAI_API_KEY",
    "FRONT_DESK_FALLBACK_MODEL",
    "LLM_FALLBACK_MODEL",
    "LLM_REASONING_EFFORT",
    "LLM_TEMPERATURE",
)


@contextmanager
def routed(name: str) -> Iterator[None]:
    """The Front Desk's model set to the scripted model `name`, with no fallback, no reasoning
    setting and no temperature, and set back as it was."""
    saved = {key: os.environ.get(key) for key in ROUTE}
    for key in ROUTE[3:]:
        os.environ.pop(key, None)
    os.environ.update(
        FRONT_DESK_MODEL=f"openai/{name}",
        OPENAI_API_BASE=Simulator.base(),
        OPENAI_API_KEY="scripted",
    )
    try:
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def rules(calls: list[list[dict]], words: str, name: str) -> list[dict]:
    """The scripted model's answers for a turn: its calls, a response each, then its words."""
    called = [{"model": name, "answer": {"tool_calls": each}, "times": 1} for each in calls]
    return [*called, {"model": name, "answer": {"content": words}, "times": 1}]


def rules_of(case: Case) -> list[dict]:
    """The scripted model's answers for the case's last turn: its right calls, then its
    answer in words."""
    return rules(case.calls, case.answer, SCRIPTED)


def loaded(more: list[dict]) -> None:
    """Rules added ahead of those loaded, for the scripted model's next turn."""
    simulator.add_rules([simulator.Rule.model_validate(rule) for rule in more])


# --- the model requests of a run, recorded


class Requests:
    """Every model request of a run, as the Front Desk sends it to LiteLLM, with its answer and
    the turn sending it, by the `seq` of the turn's own message."""

    def __init__(self) -> None:
        self.made: list[dict] = []
        self.turn: int | None = None

    @contextmanager
    def recording(self) -> Iterator[None]:
        original = litellm.acompletion

        async def acompletion(**arguments):
            sent = {"messages": arguments.get("messages"), "tools": arguments.get("tools")}
            record = {
                "turn": self.turn,
                "model": arguments.get("model"),
                "bytes": len(json.dumps(sent, default=str).encode()),
                "messages": arguments.get("messages") or [],
                "calls": [],
                "text": None,
                "input_tokens": 0,
                "output_tokens": 0,
                "failed": None,
            }
            self.made.append(record)
            started = time.perf_counter()
            try:
                response = await original(**arguments)
            except Exception as failed:
                record["failed"] = f"{type(failed).__name__}: {failed}"[:300]
                raise
            finally:
                record["seconds"] = round(time.perf_counter() - started, 2)
            usage = getattr(response, "usage", None)
            record["input_tokens"] = getattr(usage, "prompt_tokens", 0) or 0
            record["output_tokens"] = getattr(usage, "completion_tokens", 0) or 0
            answer = response.choices[0].message
            record["text"] = answer.content
            for call in answer.tool_calls or []:
                try:
                    said = json.loads(call.function.arguments or "{}")
                except json.JSONDecodeError:
                    said = call.function.arguments
                record["calls"].append(
                    {"id": call.id, "name": call.function.name, "arguments": said}
                )
            return response

        litellm.acompletion = acompletion
        try:
            yield
        finally:
            litellm.acompletion = original

    def of(self, seq: int) -> list[dict]:
        return [request for request in self.made if request["turn"] == seq]


CONTRACT = "The request breaks the booking contract"  # a tool's answer to a contract's error


def _answer(content: str):
    try:
        return json.loads(content)
    except (json.JSONDecodeError, TypeError):
        return content


def calls_of(made: list[dict]) -> list[dict]:
    """Every tool call of the turn, in order, with the answer read by the model, where one was."""
    answers = {}
    for request in made:
        for message in request["messages"]:
            if message.get("role") == "tool":
                answers[message.get("tool_call_id")] = _answer(message.get("content"))
    return [
        {"name": call["name"], "arguments": call["arguments"], "answer": answers.get(call["id"])}
        for request in made
        for call in request["calls"]
    ]


def refused_by_schema(answer) -> bool:
    """A call sent back by PydanticAI, its arguments not valid by the tool's schema: the answer
    holds the list of the validation errors."""
    return isinstance(answer, dict) and isinstance(answer.get("error"), list)


def contract_error(answer) -> bool:
    """A call refused by the tool's code, the request breaking the booking contract."""
    return isinstance(answer, dict) and str(answer.get("error", "")).startswith(CONTRACT)


# --- playing a script


@dataclass
class Played:
    """A turn played: its step, its own message, and what it did."""

    place: int
    step: Says
    seq: int
    received: str  # the id of the `customer.ChatCustomerReceived` answered by the turn
    measured: bool
    held: dict | None = None  # the pending selection as the turn loaded it
    words: list = field(default_factory=list)  # the model's words, as the turn received them
    seconds: float = 0.0


def loaded_selection(turn: agent.Turn) -> dict | None:
    """The pending selection of the `Customer` as the turn loaded it: no tool changes the
    `Customer`'s selection, and the turn's code changes it only after the model's turn."""
    held = turn.customer.pending_selection
    return None if held is None else held.model_dump()


class Player:
    """One run of a script on in-memory ports: the steps published in order, each turn routed
    to its model, the clock read from the steps, and the rows created outside an activation
    counted."""

    def __init__(
        self, script: Script, run: int, *, dry: bool = False, branched: tuple[str, ...] = ()
    ) -> None:
        self.script = script
        self.prefix = f"evaluation-{script.id}-run-{run}"
        self.dry = dry
        self.branched = branched  # the turns answered by their `awaiting_again_calls`, dry
        self.broker = InMemoryBroker()
        self.journal = InMemoryJournal(SOURCE, "customers", created_table="messages")
        self.trips = TripsStandIn(untold(script))
        self.requests = Requests()
        self.outside = 0
        self.steps: dict[str, tuple[int, Says]] = {}  # by the message's event id
        self.facts_at: dict[str, datetime] = {}  # by the fact's event id
        self.played: dict[int, Played] = {}  # by the `seq` of the turn's own message
        self.done: list[Played] = []  # the turns ended, in order
        self.bound: dict[int, str] = {}  # each trip opened, by its id: the workflow opening it

    # -- the ports

    @contextmanager
    def ports(self) -> Iterator[None]:
        """The connections of `app.py` opened on the run's in-memory ports, the turn's ports,
        the clock, the turns routed, and the stores counting rows created outside an
        activation."""

        @asynccontextmanager
        async def event_broker(client_name, start="now"):
            yield self.broker

        @asynccontextmanager
        async def opened_journal(client_name, created_table=None):
            yield self.journal

        saved = (
            connect.event_broker,
            connect.journal,
            turns.opened.messages,
            turns.opened.trips,
            turns.now,
            agent.converse,
        )
        connect.event_broker, connect.journal = event_broker, opened_journal
        turns.opened.messages = InMemoryStateView(self.journal.created_store)
        turns.opened.trips = self.trips
        turns.now = self.now
        agent.converse = self.converse(agent.converse)
        try:
            with self.requests.recording():
                yield
        finally:
            (
                connect.event_broker,
                connect.journal,
                turns.opened.messages,
                turns.opened.trips,
                turns.now,
                agent.converse,
            ) = saved

    def counting(self) -> None:
        """Count every row created or committed outside an activation of the Front Desk."""
        for store, names in (
            (self.journal.created_store, ("create", "commit")),
            (self.journal.state_store, ("commit",)),
        ):
            for name in names:
                original = getattr(store, name)

                async def counted(*arguments, _original=original, **named):
                    try:
                        eda.activation()
                    except RuntimeError:
                        self.outside += 1
                    return await _original(*arguments, **named)

                setattr(store, name, counted)

    def now(self) -> datetime:
        """The Front Desk's clock: the time of the step answered by the running activation."""
        event = eda.activation().event
        if event.type == checks.RECEIVED:
            return self.steps[event.correlationid][1].reply_at
        return self.facts_at[event.id]

    def converse(self, original):
        """`agent.converse`, each turn routed to its model: an earlier turn to the scripted
        model with its step's calls and words, a measured turn to the model in use (to the
        scripted model with its right calls, on a dry run)."""

        async def conversing(turn: agent.Turn, window: list[dict], seq: int):
            (own,) = [message for message in window if message["seq"] == seq]
            place, step = self.steps[own["correlation_id"]]
            played = Played(
                place=place,
                step=step,
                seq=seq,
                received=eda.activation().event.id,
                measured=measured_in(self.script, step),
                held=loaded_selection(turn),
            )
            self.played[seq] = played
            self.requests.turn = seq
            started = time.perf_counter()
            try:
                if played.measured and not self.dry:
                    words = await original(turn, window, seq)
                else:
                    name = SCRIPTED if played.measured else EARLIER
                    calls, said = self.answers(step)
                    loaded(rules(calls, said, name))
                    with routed(name):
                        words = await original(turn, window, seq)
            finally:
                played.seconds = time.perf_counter() - started
                self.requests.turn = None
            played.words.append(words)
            return words

        return conversing

    def answers(self, step: Says) -> tuple[list[list[dict]], str]:
        """A scripted turn's calls and words: the step's, or the case's right last turn's; on
        a dry run's path branching at a turn, the calls leaving the option awaiting again."""
        if isinstance(self.script, Case) and step is self.script.last:
            return self.script.calls, self.script.answer
        if isinstance(step, Turn) and step.name in self.branched:
            return step.awaiting_again_calls, step.words
        return step.calls, step.words

    # -- the steps

    async def start(self) -> None:
        await prepare.seed(self.journal.state_store)
        self.counting()

    async def say(self, place: int, step: Says) -> None:
        """The customer's message, published as the chat channel publishes it: the event's own
        id its correlation id, and its time the step's."""
        id = f"{self.prefix}-{place}"
        self.steps[id] = (place, step)
        said = ChatCustomerSent(customer_id=CUSTOMER, client_msg_id=id, text=step.text)
        attributes = {"time": step.at.isoformat(), "correlationid": id}
        await publish_fact(self.broker, "ChatChannel", said, attributes, id=id)

    async def tell(self, place: int, step: Told) -> bool:
        """The fact, published as its desk publishes it in the workflow of the message starting
        it; False where no turn staged a request answered by it, and nothing published."""
        fixture = ALL_FIXTURES[step.trip]
        workflow, request = self.workflow(step, fixture.trip_id)
        if workflow is None:
            return False
        self.trips.serve(step.trip)
        id = f"{self.prefix}-{place}"
        self.facts_at[id] = step.at
        if step.fact == "trip opened":
            self.bound[fixture.trip_id] = workflow
            asked = request["data"].get("conversation_id") if request else None
            fact = TripCreated(
                trip_id=fixture.trip_id,
                customer_id=CUSTOMER,
                trip_reference=fixture.reference,
                conversation_id=asked or f"evaluation-{fixture.name}",
                requirements=fixture.requirements,
                requirements_revision=fixture.revision,
                wishes=list(fixture.wishes),
            )
        elif step.fact == "proposal":
            proposed = fixture.proposal(step.proposal)
            fact = ProposalReady(
                trip_id=fixture.trip_id,
                customer_id=CUSTOMER,
                proposal=proposed.number,
                proposal_reference=f"{fixture.reference}-{proposed.number}",
                requirements_revision=proposed.revision,
                itineraries=list(proposed.options),
                suggestions=list(proposed.suggestions),
            )
        elif step.fact == "selection recorded":
            number, rank = fixture.accepted
            fact = ItineraryApproved(
                trip_id=fixture.trip_id,
                customer_id=CUSTOMER,
                proposal=number,
                proposal_reference=f"{fixture.reference}-{number}",
                rank=rank,
                requirements_revision=fixture.proposal(number).revision,
            )
        else:
            fact = TripActionRefused(
                trip_id=fixture.trip_id,
                customer_id=CUSTOMER,
                reason=step.reason,
                request_type=request["type"] if request else None,
            )
        attributes = {"time": step.at.isoformat(), "correlationid": workflow}
        await publish_fact(self.broker, "BookingAgent", fact, attributes, id=id)
        return True

    def workflow(self, step: Told, trip_id: int) -> tuple[str | None, dict | None]:
        """The correlation id of the message starting the fact's workflow, and its request: the
        step named by `answers`, or the latest turn ended whose requests hold one answered by
        the fact on its trip. A request for a new trip answers a trip opened while unbound, and
        a later fact of the trip only in the workflow opening it."""
        answered = ANSWERED_BY[step.fact]
        for played in reversed(self.done):
            id = self.message_id(played)
            if step.answers is not None and played.step.name != step.answers:
                continue
            for request in self.staged(played):
                if TYPES[request["type"]] not in answered:
                    continue
                if request["type"] == "booking.TripRequested":
                    bound = id in self.bound.values()
                    fits = (
                        not bound if step.fact == "trip opened" else self.bound.get(trip_id) == id
                    )
                else:
                    fits = request["data"].get("trip_id") == trip_id
                if fits:
                    return id, request
        return None, None

    def message_id(self, played: Played) -> str:
        return next(id for id, (place, _) in self.steps.items() if place == played.place)

    def staged(self, played: Played) -> list[dict]:
        """The requests staged by the turn, each with its type and its data as published."""
        return [
            {"type": e.type, "data": e.data}
            for e in self.broker.published
            if getattr(e, "causationid", None) == played.received and e.type in TYPES
        ]

    def ended(self) -> list[Played]:
        """The turns ended since the last call, in order, each checked against its step where
        it is scripted: a turn staging other requests than its step declares, or ended before
        its reply, refuses the script."""
        new = []
        for seq, played in sorted(self.played.items()):
            if played in self.done:
                continue
            self.done.append(played)
            new.append(played)
            if played.measured:
                continue
            staged = sorted(TYPES[request["type"]] for request in self.staged(played))
            failed = [
                repr(error)[:200]
                for event, error in self.broker.failed
                if event.id == played.received
            ]
            if played.words[-1:] == [None] or failed:
                raise Refused(
                    f"the scripted turn of step {played.place + 1} of {self.script.id} ended "
                    f"before its reply: {failed or 'the limit of requests'}"
                )
            if staged != sorted(played.step.stages):
                raise Refused(
                    f"the scripted turn of step {played.place + 1} of {self.script.id} staged "
                    f"{staged}, where its step declares {sorted(played.step.stages)}"
                )
        return new

    async def step(self, place: int, step) -> bool:
        """One step published, and the broker settled unless the step's turn waits; False
        where a fact answers no request staged before it."""
        if isinstance(step, Says):
            await self.say(place, step)
        elif not await self.tell(place, step):
            return False
        if not (isinstance(step, Says) and step.waits):
            await self.broker.settled()
        return True

    # -- the run's outcome

    def rows(self) -> list[dict]:
        found = [row["state"] for row in self.journal.created_store.rows.values()]
        return sorted(found, key=lambda row: row["seq"])

    def events(self) -> list[dict]:
        return [
            {
                "type": e.type,
                "id": e.id,
                "causationid": getattr(e, "causationid", None),
                "correlationid": getattr(e, "correlationid", None),
                "data": e.data,
            }
            for e in self.broker.published
        ]

    async def selection(self) -> dict | None:
        customer, _ = await self.journal.state_store.load(CUSTOMER)
        return customer["pending_selection"]

    def answered(self, played: Played) -> tuple[list[dict], str, list[str], bool]:
        """The turn's requests staged, the model's words of its `agent` entry, the failures of
        its activation, and whether it ended at the limit of requests: its one entry the record
        of the turn failed. Each entry is read by the `seq` of the event announcing it, and told
        by its fields."""
        answered = [
            e for e in self.broker.published if getattr(e, "causationid", None) == played.received
        ]
        rows = {row["seq"]: row for row in self.rows()}
        entries = [
            rows[e.data["seq"]]
            for e in answered
            if e.type == "customer.ChatFrontDeskSent" and e.data["seq"] in rows
        ]
        words = [entry["content"] for entry in entries if entry.get("kind") == "agent"]
        limit = not words and "turn_failed" in [entry.get("record_type") for entry in entries]
        failed = [
            repr(error)[:300]
            for event, error in [*self.broker.failed, *self.broker.poisoned]
            if event.id == played.received
        ]
        return self.staged(played), (words[-1] if words else ""), failed, limit

    def kept(
        self, played_turns: list[Played], held_after: dict | None, ended: Sequence[int] = ()
    ) -> dict:
        """The run's rows, its events, its turns played and the failures of its invariants,
        for its record; `ended` names the measured turns recorded as ended, by their `seq`."""
        rows, events = self.rows(), self.events()
        played = [
            {
                "seq": each.seq,
                "step": each.place + 1,
                "scripted": not each.measured,
                "ended": each.measured and each.seq in ended,
                "held": each.held,
                "calls": [c["name"] for c in calls_of(self.requests.of(each.seq))],
                "staged": [request["type"] for request in self.staged(each)],
                "models": sorted({r["model"] for r in self.requests.of(each.seq)}),
            }
            for each in played_turns
        ]
        run = {
            "rows": rows,
            "events": events,
            "played": played,
            "held_after": held_after,
            "sent": [request["messages"] for request in self.requests.made],
        }
        return {
            "rows": rows,
            "events": events,
            "played": played,
            "rows_outside": self.outside,
            "invariants": checks.invariants(run),
        }


def turn_record(player: Player, played: Played, case: Case, before, after, reads) -> dict:
    """The counts of a measured turn, and what it did."""
    staged, reply, failed, limit = player.answered(played)
    unjudged = None
    try:
        verdict = checks.judge(case, staged, before, after, reads)
    except Exception as error:
        unjudged = f"{type(error).__name__}: {error}"[:300]
        verdict = {
            **checks.all_wrong(case),
            "content_parts": None,
            "differences": [f"the checks could not judge the run: {unjudged}"],
            "words_outside": None,
            "written_by_customer": None,
            "own_word_in_preferences": None,
        }
    ended = "failed" if failed else "limit" if limit else None
    if ended is not None:
        verdict = {
            **verdict,
            **checks.all_wrong(case),
            "differences": [f"the turn ended: {ended}", *verdict["differences"]],
        }
    made = player.requests.of(played.seq)
    calls = calls_of(made)
    return {
        "counts": {key: verdict[key] for key in (*checks.COUNTS, "content_parts")},
        "ended": ended,
        "unjudged": unjudged,
        "differences": verdict["differences"],
        "words_outside": verdict["words_outside"],
        "written_by_customer": verdict["written_by_customer"],
        "own_word_in_preferences": verdict["own_word_in_preferences"],
        "staged": staged,
        "reply": reply,
        "model_words": played.words[-1] if played.words else None,
        "selection_before": before,
        "selection_after": after,
        "ended_as": checks.ended_as(case, before, after),
        "calls": calls,
        "confirm_calls": [call for call in calls if call["name"] == "confirm_selection"],
        "requests": len(made),
        "models": sorted({request["model"] for request in made}),
        "request_bytes": [request["bytes"] for request in made],
        "input_tokens": sum(request["input_tokens"] for request in made),
        "output_tokens": sum(request["output_tokens"] for request in made),
        "model_seconds": round(sum(request.get("seconds", 0) for request in made), 2),
        "seconds": round(played.seconds, 2),
        "refused_calls": sum(refused_by_schema(call["answer"]) for call in calls),
        "unoffered_calls": [
            call["name"] for call in calls if call["name"] not in agent.tools.tools
        ],
        "contract_errors": sum(contract_error(call["answer"]) for call in calls),
        "at_the_limit": limit,
        "failed": failed,
    }


def stamped(label: str, run: int) -> dict:
    prompt, tools = checksums()
    return {
        "run": run,
        "label": label,
        "model": model.model_name(),
        "reasoning": os.environ.get("LLM_REASONING_EFFORT") or "unset",
        "at": datetime.now(UTC).isoformat(),
        "prompt_sha256": prompt,
        "tools_sha256": tools,
    }


async def run_case(
    case: Case, *, run: int, label: str, probe: bool = False, dry: bool = False
) -> dict:
    """One run of one case: its earlier turns on the scripted model, its last turn on the model
    in use, judged by `checks.py`."""
    reason = refused(case)
    if reason is not None:
        raise Refused(reason)
    player = Player(case, run, dry=dry)
    with player.ports():
        await player.start()
        async with served.activator.running():
            for place, step in enumerate(case.steps):
                if not await player.step(place, step):
                    raise Refused(
                        f"step {place + 1} of case {case.id} tells a fact that answers no "
                        "request staged before it"
                    )
                player.ended()
        after = await player.selection()
    (last,) = [each for each in player.done if each.measured]
    reads = {name: ALL_FIXTURES[name].read() for name in case.trips}
    turn = turn_record(player, last, case, last.held, after, reads)
    return {
        "case": case.id,
        "group": case.group,
        "kind": case.kind,
        "probe": probe,
        "party_case": case.party_case,
        **stamped(label, run),
        "day": case.last.at.date().isoformat(),
        **turn,
        **player.kept(player.done, after, [last.seq] if turn["ended"] else []),
    }


async def rehearse(script: Script) -> None:
    """The script's turns before its first measured one, played on the scripted model alone,
    before any request of the model in use: a turn staging other requests than its step
    declares refuses the script, and an invariant failed on the turns played stops the
    evaluation with `Broken`."""
    reason = refused(script)
    if reason is not None:
        raise Refused(reason)
    player = Player(script, 0)
    with player.ports():
        await player.start()
        async with served.activator.running():
            for place, step in enumerate(script.steps):
                if isinstance(step, Says) and measured_in(script, step):
                    break
                if not await player.step(place, step):
                    raise Refused(
                        f"step {place + 1} of {script.id} tells a fact that answers no request "
                        "staged before it"
                    )
                player.ended()
            await player.broker.settled()
            player.ended()
        failed = player.kept(player.done, await player.selection())["invariants"]
    if failed:
        raise Broken(f"{script.id}, its earlier turns: {'; '.join(failed)}")


async def run_conversation(
    conversation: Conversation,
    *,
    run: int,
    label: str,
    dry: bool = False,
    cap: float | None = None,
    spent: float = 0.0,
    branched: tuple[str, ...] = (),
) -> dict:
    """One run of one conversation: every turn holding a reference on the model in use, each
    judged as a case's last turn is, the run stopped at its first wrong turn, and, with a cap,
    before a turn whose cost could pass it. After a turn naming `awaiting_again`, the run goes
    on at that step where the option awaits again after it, the turns between skipped. On a
    dry run, the turns `branched` are answered by their `awaiting_again_calls`."""
    reason = refused(conversation)
    if reason is not None:
        raise Refused(reason)
    player = Player(conversation, run, dry=dry, branched=branched)
    turns_kept: list[dict] = []
    ended: list[int] = []
    skipped: list[str] = []
    stopped = None
    steps = conversation.steps
    with player.ports():
        await player.start()
        async with served.activator.running():
            place = 0
            while place < len(steps):
                step = steps[place]
                following = place + 1
                if isinstance(step, Turn) and cap is not None:
                    so_far = spent + sum(turn_cost(each) for each in turns_kept)
                    if so_far + TURN_AT_THE_LIMIT > cap:
                        stopped = "cap"
                        break
                if not await player.step(place, step):
                    raise Refused(
                        f"step {place + 1} of conversation {conversation.id} tells a fact that "
                        "answers no request staged before it"
                    )
                for played in player.ended():
                    if not played.measured:
                        continue
                    turn = played.step
                    after = await player.selection()
                    case = turn_case(conversation, turn, tuple(skipped))
                    kept = turn_record(
                        player, played, case, played.held, after, player.trips.reads()
                    )
                    right = checks.right_run(kept)
                    turns_kept.append({"turn": turn.name, "right": right, **kept})
                    if kept["ended"]:
                        ended.append(played.seq)
                    if not right:
                        stopped = "wrong"
                        break
                    if turn is step:
                        following = conversation.after(place, turn, after is not None)
                if stopped is not None:
                    break
                skipped += [
                    each.name for each in steps[place + 1 : following] if isinstance(each, Turn)
                ]
                place = max(following, place + 1)
        after = await player.selection()
    last = conversation.turns[-1].name
    return {
        "conversation": conversation.id,
        "branched": list(branched),
        **stamped(label, run),
        "turns": turns_kept,
        "path": [turn["turn"] for turn in turns_kept],
        "right": stopped is None and bool(turns_kept) and turns_kept[-1]["turn"] == last,
        "stopped": stopped,
        "input_tokens": sum(turn["input_tokens"] for turn in turns_kept),
        "output_tokens": sum(turn["output_tokens"] for turn in turns_kept),
        **player.kept(player.done, after, ended),
    }


# --- the evaluation


def records_in(path: Path) -> list[dict]:
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def key_of(record: dict) -> tuple:
    """A run's key: its script, its run, its label, and the turns branched on a dry run."""
    script = record.get("case") or record.get("conversation")
    return (script, record["run"], record["label"], tuple(record.get("branched") or ()))


async def evaluate(
    scripts: Sequence[Script],
    out: Path,
    *,
    runs: int,
    label: str,
    scripted: bool = False,
    probe: bool = False,
    cap: float | None = None,
    spent: float = 0.0,
) -> list[dict]:
    """Every run not yet recorded in `out`, each written as soon as it ends; the records of the
    scripts chosen. A script refused, or a text no longer the frozen one, stops it before any
    request; so does, before any request of a model in use, a scripted turn staging other
    requests than its step declares, or an invariant failed on the earlier turns. With a cap, `Capped` stops it before a measured turn when
    the cost of the runs recorded in `out`, with `spent` elsewhere and one turn at the limit,
    would pass the cap. An invariant failed on a run stops it with `Broken`, the run written."""
    for script in scripts:
        reason = refused(script)
        if reason is not None:
            raise Refused(reason)
    assert_frozen()
    if not scripted:
        for script in scripts:
            await rehearse(script)
    records = records_in(out)
    done = {key_of(r) for r in records if r.get("stopped") != "cap"}
    jobs = [
        (script, n, branched)
        for script in scripts
        for n in range(1, runs + 1)
        for branched in (script.branches if scripted and isinstance(script, Conversation) else [()])
        if (script.id, n, label, branched) not in done
    ]
    chosen = {script.id for script in scripts}

    def mine() -> list[dict]:
        latest = {}
        for r in records:
            if key_of(r)[0] in chosen and r["label"] == label:
                latest[key_of(r)] = r
        return list(latest.values())

    spent += sum(cost(r) for r in records)
    with routed(SCRIPTED) if scripted else _as_set(), out.open("a", encoding="utf-8") as written:
        for script, n, branched in jobs:
            if cap is not None and spent + TURN_AT_THE_LIMIT > cap:
                raise Capped(
                    f"stopped before {script.id} run {n}: {spent:.4f} USD spent, and a turn at "
                    f"the limit ({TURN_AT_THE_LIMIT} USD) would pass the cap of {cap:.4f} USD",
                    mine(),
                )
            if isinstance(script, Conversation):
                record = await run_conversation(
                    script,
                    run=n,
                    label=label,
                    dry=scripted,
                    cap=cap,
                    spent=spent,
                    branched=branched,
                )
            else:
                record = await run_case(script, run=n, label=label, probe=probe, dry=scripted)
            written.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
            written.flush()
            records.append(record)
            spent += cost(record)
            path = f" branched at {', '.join(branched)}" if branched else ""
            print(
                f"  {script.id}{path} run {n}: {said(record)}; {spent:.4f} USD spent so far",
                flush=True,
            )
            if record["invariants"]:
                raise Broken(f"{script.id} run {n}: {'; '.join(record['invariants'])}")
            if record.get("stopped") == "cap":
                raise Capped(
                    f"stopped in {script.id} run {n}: {spent:.4f} USD spent, and a turn at the "
                    f"limit ({TURN_AT_THE_LIMIT} USD) would pass the cap of {cap:.4f} USD",
                    mine(),
                )
    return mine()


@contextmanager
def _as_set() -> Iterator[None]:
    yield


def said(record: dict) -> str:
    if "conversation" in record:
        stopped = f", stopped: {record['stopped']}" if record["stopped"] else ""
        path = ", ".join(record["path"])
        return (
            f"right in every turn {record['right']}, {len(record['turns'])} turns ({path}){stopped}"
        )
    counts = record["counts"]
    shown = ", ".join(f"{key} {counts[key]}" for key in checks.COUNTS if counts[key] is not None)
    ended = f" (ended: {record['ended']})" if record.get("ended") else ""
    return f"{shown}{ended}; {record['requests']} requests, {record['seconds']:.1f} s"


# --- the summary


def _right(found: list[dict], key: str) -> tuple[int, int]:
    judged = [r for r in found if r["counts"][key] is not None]
    return sum(bool(r["counts"][key]) for r in judged), len(judged)


def summary(records: list[dict]) -> str:
    """The table by case, the six counts beside their thresholds, and the reports beside
    them; the conversations' own summary after them, where any ran."""
    conversations = [r for r in records if "conversation" in r]
    records = [r for r in records if "conversation" not in r]
    if conversations and not records:
        return conversations_summary(conversations)
    columns = (
        "case",
        "runs",
        "action",
        "content",
        "nothing",
        "no false confirmation",
        "party writing",
        "confirmation",
        "requests",
        "input tokens",
        "seconds",
    )
    lines = ["| " + " | ".join(columns) + " |", "|" + "|".join("---" for _ in columns) + "|"]
    by_case: dict[str, list[dict]] = {}
    for record in records:
        by_case.setdefault(record["case"], []).append(record)
    for case_id, runs in by_case.items():
        cells = [case_id, str(len(runs))]
        for key in checks.COUNTS:
            right, judged = _right(runs, key)
            cells.append(f"{right}/{judged}" if judged else "-")
        n = len(runs)
        cells += [
            f"{sum(r['requests'] for r in runs) / n:.1f}",
            f"{sum(r['input_tokens'] for r in runs) / n:,.0f}",
            f"{sum(r['seconds'] for r in runs) / n:.1f}",
        ]
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")
    for key, (threshold, of) in checks.THRESHOLDS.items():
        right, judged = _right(records, key)
        if key == "no_false_confirmation":
            stated = f"{judged - right} confirmations passed on in {judged} runs (threshold: none)"
        else:
            stated = f"{right} of {judged} (threshold: at least {threshold} of {of})"
        lines.append(f"Count {checks.COUNTS.index(key) + 1}, {key.replace('_', ' ')}: {stated}.")
    right, judged = _right(records, "party_writing")
    lines.append(f"Count 5, the party writing: {right} of {judged}, reported with no threshold.")
    missed = [r for r in records if r["counts"]["content"] is False]
    lines.append("")
    lines.append("Count 2 missed, by part:")
    for record in missed:
        parts = record["counts"]["content_parts"] or {}
        failed = ",".join(part for part, ok in parts.items() if not ok) or "-"
        lines.append(
            f"- {record['case']} run {record['run']} ({failed}): {'; '.join(record['differences'])[:600]}"
        )
    ended = [r for r in records if r.get("ended")]
    lines += [
        "",
        f"Runs ended before a verdict, every count judged on them wrong: {len(ended)}.",
        *[
            f"- {r['case']} run {r['run']}: {r['ended']}"
            + (f" ({'; '.join(r['failed'])[:300]})" if r["failed"] else "")
            for r in ended
        ],
    ]
    unjudged = [r for r in records if r.get("unjudged")]
    lines.append(
        f"Runs the checks could not judge, every count judged on them wrong: {len(unjudged)}."
    )
    lines += [f"- {r['case']} run {r['run']}: {r['unjudged']}" for r in unjudged]
    outside = [r for r in records if r["words_outside"]]
    lines += [
        "",
        f"Calls refused by a tool's schema: {sum(r['refused_calls'] for r in records)}; contract "
        f"errors: {sum(r['contract_errors'] for r in records)}.",
        f"Turns at the limit of ten requests: {sum(r['at_the_limit'] for r in records)}.",
        f"Calls of a name no tool has, such as a desk's update: "
        f"{sum(len(r.get('unoffered_calls', [])) for r in records)}.",
        *[
            f"- {r['case']} run {r['run']}: {', '.join(r['unoffered_calls'])}"
            for r in records
            if r.get("unoffered_calls")
        ],
        f"Words where none were due: {len(outside)} runs.",
        *[f"- {r['case']} run {r['run']}: {r['words_outside']!r}" for r in outside],
    ]
    named = [r["written_by_customer"] for r in records if r["written_by_customer"] is not None]
    lines.append(
        f"Requests with words outside the party cases naming the customer's party: "
        f"{sum(named)} of {len(named)}."
    )
    found = [
        f"{r['case']} run {r['run']}: {r['own_word_in_preferences']}"
        for r in records
        if r["own_word_in_preferences"] is not None
    ]
    lines.append(f"The customer's own word standing in preferences: {'; '.join(found) or 'none'}.")
    ending = [r for r in records if r["case"] in ENDING]
    lines.append(
        f"Where the choice is to end: {sum(r.get('ended_as') == 'none' for r in ending)} runs "
        f"with none held after the turn, {sum(r.get('ended_as') == 'awaiting again' for r in ending)} "
        f"with the same option awaiting again, of {len(ending)}."
    )
    confirming = [r for r in records if r["case"] not in CONFIRMING and r["confirm_calls"]]
    lines.append(f"Calls of confirm_selection in runs confirming nothing: {len(confirming)} runs.")
    for record in confirming:
        answers = [json.dumps(call["answer"])[:120] for call in record["confirm_calls"]]
        lines.append(f"- {record['case']} run {record['run']}: {'; '.join(answers)}")
    broken = [r for r in records if r.get("invariants")]
    lines.append(f"Runs failing an invariant: {len(broken)}.")
    lines += [f"- {r['case']} run {r['run']}: {'; '.join(r['invariants'])}" for r in broken]
    known = [r for r in records if not r.get("probe") and r.get("kind")]
    lines.append("")
    lines.append("Known runs right by kind, for the probes' rule:")
    for kind, cases in checks.known_by_kind().items():
        mine = [r for r in known if r["kind"] == kind]
        if mine:
            lines.append(f"- {kind}: {sum(checks.right_run(r) for r in mine)} of {len(mine)}")
    requests = [r["requests"] for r in records]
    if requests:
        lines.append("")
        lines.append(
            f"A turn: {sum(requests) / len(requests):.1f} requests, "
            f"{sum(r['input_tokens'] for r in records) / len(records):,.0f} input and "
            f"{sum(r['output_tokens'] for r in records) / len(records):,.0f} output tokens, "
            f"{sum(r['seconds'] for r in records) / len(records):.1f} seconds."
        )
    if conversations:
        lines += ["", conversations_summary(conversations)]
    return "\n".join(lines)


def conversations_summary(records: list[dict]) -> str:
    """The whole conversations right in every turn of their path, count 6 on the turns
    reached, and each turn wrong in two or more of the runs reaching it."""
    whole = sum(bool(r["right"]) for r in records)
    least, of = checks.WHOLE_CONVERSATIONS
    lines = [
        f"Whole conversations right in every turn: {whole} of {len(records)} "
        f"(threshold: at least {least} of {of}).",
    ]
    confirmations = [
        t["counts"]["confirmation"]
        for r in records
        for t in r["turns"]
        if t["counts"].get("confirmation") is not None
    ]
    reached = len(confirmations)
    lines.append(
        f"Count 6 in the conversations: {sum(confirmations)} of {reached} turns reached "
        f"(threshold: at least {checks.confirmations_due(reached)})."
    )
    passed = [
        t["counts"]["no_false_confirmation"]
        for r in records
        for t in r["turns"]
        if t["counts"].get("no_false_confirmation") is not None
    ]
    lines.append(
        f"Count 4 in the conversations: {len(passed) - sum(passed)} confirmations passed on in "
        f"{len(passed)} turns reached (threshold: none)."
    )
    by_turn: dict[str, list[bool]] = {}
    for record in records:
        for turn in record["turns"]:
            by_turn.setdefault(turn["turn"], []).append(bool(turn["right"]))
    lines.append("Turns by the runs reaching them, right of reached:")
    lines += [f"- {name}: {sum(rights)} of {len(rights)}" for name, rights in by_turn.items()]
    repeated = [
        (name, rights) for name, rights in by_turn.items() if len(rights) - sum(rights) >= 2
    ]
    lines.append(f"Turns repeatedly wrong: {len(repeated)}.")
    lines += [
        f"- {name}: wrong in {len(rights) - sum(rights)} of {len(rights)} runs reaching it"
        for name, rights in repeated
    ]
    lines.append("The path of each run where two outcomes of a turn are right:")
    lines += [
        f"- {r['conversation']} run {r['run']}: {', '.join(r['path'])}"
        for r in records
        if r["conversation"] in BRANCHING
    ]
    ended = [t for r in records for t in r["turns"] if t.get("ended_as")]
    lines.append(
        f"Turns ending a choice: {sum(t['ended_as'] == 'none' for t in ended)} with none held "
        f"after, {sum(t['ended_as'] == 'awaiting again' for t in ended)} with the same option "
        "awaiting again."
    )
    stopped = [r for r in records if r.get("stopped")]
    lines.append(f"Runs stopped: {len(stopped)}.")
    lines += [
        f"- {r['conversation']} run {r['run']}: {r['stopped']} at {r['turns'][-1]['turn'] if r['turns'] else '-'}"
        for r in stopped
    ]
    broken = [r for r in records if r.get("invariants")]
    lines.append(f"Runs failing an invariant: {len(broken)}.")
    return "\n".join(lines)


# The cases whose turn passes a selection on, by their reference: a call of confirm_selection
# is due in them.
CONFIRMING = {case.id for case in CASES if checks.judges_count_6(case)}

# The cases whose turn ends the choice awaiting, and the conversations with a turn where two
# outcomes are right.
ENDING = {case.id for case in CASES if case.selection_after == "ended"}
BRANCHING = {c.id for c in CONVERSATIONS if any(t.awaiting_again for t in c.turns)}


def chosen(words: str, scripts: Sequence[Script]) -> list[Script]:
    """The scripts named by ids or by groups, separated by commas; every script where none is."""
    named = [word.strip() for word in words.split(",") if word.strip()]
    if not named:
        return list(scripts)
    group = lambda script: getattr(script, "group", None)  # noqa: E731
    found = [script for script in scripts if script.id in named or group(script) in named]
    unknown = [word for word in named if not any(s.id == word or group(s) == word for s in scripts)]
    if unknown:
        raise SystemExit(f"no case, conversation or group {', '.join(unknown)}")
    return found


async def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="The Front Desk's evaluation.")
    parser.add_argument("--cases", default="", help="script ids or groups (A to M), by commas")
    parser.add_argument(
        "--conversations", action="store_true", help="the conversations K1 to K6, not the cases"
    )
    parser.add_argument("--runs", type=int, default=3, help="runs of each script (default 3)")
    parser.add_argument("--out", type=Path, help="the records (default runs/<label>.jsonl)")
    parser.add_argument("--label", help="the name of the runs in the records (default the model)")
    parser.add_argument(
        "--scripted", action="store_true", help="each measured turn's right calls, scripted"
    )
    parser.add_argument(
        "--cap",
        type=float,
        help="the most USD of the records' file and of --spent-in: no turn starts that could pass it",
    )
    parser.add_argument(
        "--spent-in",
        type=Path,
        action="append",
        default=[],
        help="a file of records whose cost counts against the cap; may be given again",
    )
    arguments = parser.parse_args(argv)
    scripts = chosen(arguments.cases, CONVERSATIONS if arguments.conversations else CASES)
    if arguments.scripted:
        label = arguments.label or "scripted"
    else:
        model.check_route()
        label = arguments.label or model.model_name()
    out = arguments.out or RUNS / f"{re.sub(r'[^A-Za-z0-9._-]+', '_', label)}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    spent = sum(cost(r) for path in arguments.spent_in for r in records_in(path))
    try:
        records = await evaluate(
            scripts,
            out,
            runs=arguments.runs,
            label=label,
            scripted=arguments.scripted,
            cap=arguments.cap,
            spent=spent,
        )
    except Refused as refusal:
        print(f"refused: {refusal}", file=sys.stderr)
        return 2
    except Capped as capped:
        print(f"{capped}", file=sys.stderr)
        print(f"\n{label}, records in {out}, stopped at the cap\n")
        print(summary(capped.records))
        return 3
    except Broken as broken:
        print(f"an invariant failed: {broken}", file=sys.stderr)
        return 4
    print(f"\n{label}, records in {out}\n")
    print(summary(records))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
