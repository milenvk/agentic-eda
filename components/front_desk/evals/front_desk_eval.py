"""The Front Desk's evaluation: one model turn a run, through the shipped path, judged by code.

A run is the handler as `app.py` attaches it, on the in-memory broker and stores, activated by a
real `customer.ChatCustomerReceived`, on the model of `FRONT_DESK_MODEL` (else `LLM_MODEL`). The
runner stores the case's conversation before the turn in the table of messages, each message a
`Message` with its `created_at` and the parts set by its writer, writes code's texts from the
case's trips (the message telling a trip opened, a proposal, a selection recorded, a
restatement, a line of a change or a choice passed on), and sets the `Customer`'s pending
selection where a restatement is the last message sent; then it publishes the customer's last
message as the chat channel does, its `time` the message's own, and the Front Desk stores it
and answers it. The turn's day is the day of that message: no clock is set for it. `TripsView`
is a stand-in serving the case's trips as its `get_trip` returns them.

Before any request the runner refuses a case whose last message holds no `created_at`, or is no
message of the customer, and asserts the checksums of the prompt file and of the twelve tool
schemas as frozen (`PROMPT_SHA256` and `TOOLS_SHA256`): a changed word of either stops the
evaluation.

Each run's record is one JSON line, written as soon as the run ends: the five counts of
`checks.py`, the requests staged, the reply sent, the model's own words apart from code's lines
(`model_words`, the model's answer as the turn's code received it, None at the limit), the
pending selection before and after, every tool call with its answer, and the model requests,
tokens and seconds of the turn, and the names of the calls of no tool (`unoffered_calls`), such
as a desk's update shown in the window. No count reads the reply or the model's words: a claim
of an act in them, or a copy of code's line, is seen by reading `model_words`. A turn failed, or
ended at the limit of ten requests, is recorded with `ended` and every count judged on its case
wrong; a run the checks could not judge is recorded with `unjudged` and the same counts. A
stopped evaluation is continued by the same command, and a run already recorded is not run
again: to run one again, its line is deleted from the records.

With `--cap`, the runner sums the cost of the runs recorded in the file, their tokens at the
prices of Claude Haiku 5.5, and stops before a run when that sum and one turn at the limit
would pass the cap. After each run it prints the sum so far.

Run inside the Front Desk's image, from its folder:

    python evals/front_desk_eval.py --scripted
    python evals/front_desk_eval.py --runs 3 --cap 1.05
    python evals/front_desk_eval.py --cases A,B,C,G --runs 1 --label local

`--scripted` answers each case with its right calls on the scripted model, with no key and no
network: a dry run of the harness. A count is comparable only with another count from the same
day, on the same build.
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
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path
from typing import Self

import checks
import litellm
import uvicorn
from agentic_eda import connect
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.memory_journal import InMemoryJournal
from agentic_eda.memory_state_view import InMemoryStateView
from agentic_eda.publishing import publish_fact
from front_desk import agent, model, notifications, prepare, prompts, selection, turns
from front_desk import app as served
from front_desk.customer import PendingSelection
from front_desk.messages import CodePart, Message
from front_desk_cases import CASES, CUSTOMER, FIXTURES, Case, Said
from scripted_llm_sim import app as simulator
from travel_agency.events.booking import (
    ItineraryApproved,
    OptionSelectionRequested,
    ProposalReady,
    TripChangeRequested,
    TripCreated,
)
from travel_agency.events.customer import ChatCustomerSent

RUNS = Path(__file__).with_name("runs")
SOURCE = "FrontDesk"
SCRIPTED = "front-desk"  # the scripted model's name, after `openai/`

# The freeze: the sha256 of the prompt file, and of the twelve tools as `agent.py` hands them to
# the model (name, description and parameters' JSON schema), in canonical JSON. Both are set
# anew at each freeze of the prompt and the tools, and the evaluation measures that text alone.
PROMPT_SHA256 = "0a25308f9cbe2ea15116167c59079c358db732fdab5ba453fe91044fb3fd5887"
TOOLS_SHA256 = "917d225db477ebe787949a78c5a1d8581cbba3bacebdc556624540f5c74a1c22"

# The cost guard: the prices of Claude Haiku 5.5, in USD a million input and output tokens, and
# about the cost of one turn at the limit of ten requests, the most one run may add.
INPUT_USD, OUTPUT_USD = 0.10, 0.50
TURN_AT_THE_LIMIT = 0.025


class Refused(Exception):
    """A case refused by the runner, or a text no longer the frozen one."""


class Capped(Exception):
    """The evaluation stopped before a run that could pass the cap, with the records so far."""

    def __init__(self, said: str, records: list[dict]) -> None:
        super().__init__(said)
        self.records = records


def cost(record: dict) -> float:
    """A run's cost in USD, from its tokens."""
    return (record["input_tokens"] * INPUT_USD + record["output_tokens"] * OUTPUT_USD) / 1e6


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


def texts_of(case: Case) -> list[str]:
    """The case's own words read by the model: no text of code, but the reason of a change
    passed on, quoted by code's line."""
    return [words for message in case.messages for words in (message.text, message.reason) if words]


def own_word(case: Case) -> str:
    return checks.word_of(case)


# --- a case refused


def refused(case: Case) -> str | None:
    """Why the runner does not run the case, or None."""
    last = case.messages[-1]
    if last.by != "customer":
        return f"the last message of case {case.id} is not the customer's"
    if last.at is None:
        return f"the last message of case {case.id} holds no created_at"
    times = [message.at for message in case.messages]
    if any(at is None for at in times):
        return f"a message of case {case.id} holds no created_at"
    if times != sorted(times) or len(set(times)) != len(times):
        return f"the messages of case {case.id} are not in the order of their created_at"
    for message in case.messages:
        if message.code is None:
            continue
        if message.trip not in case.trips:
            return f"case {case.id} tells trip {message.trip}, none of its trips"
        fixture = FIXTURES[message.trip]
        numbers = [proposal.number for proposal in fixture.proposals]
        if message.proposal is not None and message.proposal not in numbers:
            return f"trip {message.trip} of case {case.id} holds no proposal {message.proposal}"
        if message.code == "selection recorded" and fixture.accepted is None:
            return f"trip {message.trip} of case {case.id} holds no option accepted"
    for trip in case.trips:
        if trip not in FIXTURES:
            return f"case {case.id} names no trip fixture {trip}"
        told = any(m.code == "trip opened" and m.trip == trip for m in case.messages)
        if FIXTURES[trip].wishes and not told:
            return (
                f"case {case.id} holds trip {trip}, with wishes, and no message telling it opened"
            )
    return None


# --- the trips, and the stored conversation


class TripsStandIn:
    """`TripsView`'s two reads, answered from the case's fixtures."""

    def __init__(self, names: Sequence[str]) -> None:
        self.fixtures = {FIXTURES[name].trip_id: FIXTURES[name] for name in names}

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


def written(message: Said) -> dict:
    """A message's text and parts, as its writer in the Front Desk sets them: the customer's
    words; the model's words of an earlier turn; a reply passing a request on, code's line of it
    (`turns.line_part`) then the model's words of that turn; or a text of code, written from the
    trip named as `turns` writes it (a fact told, by `notifications.part`, or a restatement, with
    the call of `propose_selection`)."""
    if message.by == "customer":
        return {"content": message.text}
    if message.code is None:
        return {"content": message.text, "model_words": message.text}
    fixture = FIXTURES[message.trip]
    reference = fixture.reference
    if message.code in ("change passed on", "choice passed on"):
        if message.code == "change passed on":
            request = TripChangeRequested(
                trip_id=fixture.trip_id,
                customer_id=CUSTOMER,
                requirements=fixture.requirements,
                requirements_revision=fixture.revision,
                preferences="",
                withdrawn_wishes=[],
                reason=message.reason,
            )
        else:
            request = OptionSelectionRequested(
                trip_id=fixture.trip_id,
                customer_id=CUSTOMER,
                proposal=message.proposal,
                rank=message.rank,
            )
        line = turns.line_part(request, None)
        content = turns.told_with(message.text, [line.text])
        return {"content": content, "code_parts": [line], "model_words": message.text}
    if message.code == "restatement":
        option = selection.chosen(fixture.read(), message.proposal, message.rank)
        named = f"{reference}-{message.proposal}"
        text = selection.restatement(named, option, message.at)
        arguments = {"proposal_reference": named, "rank": message.rank}
        part = CodePart(tool="propose_selection", arguments=arguments, text=text)
        return {"content": text, "code_parts": [part]}
    if message.code == "trip opened":
        fact = TripCreated(
            trip_id=fixture.trip_id,
            customer_id=CUSTOMER,
            trip_reference=reference,
            conversation_id=f"evaluation-{fixture.name}",
            requirements=fixture.requirements,
            requirements_revision=fixture.revision,
            wishes=list(fixture.wishes),
        )
    elif message.code == "proposal":
        proposed = fixture.proposal(message.proposal)
        fact = ProposalReady(
            trip_id=fixture.trip_id,
            customer_id=CUSTOMER,
            proposal=proposed.number,
            proposal_reference=f"{reference}-{proposed.number}",
            requirements_revision=proposed.revision,
            itineraries=list(proposed.options),
            suggestions=list(proposed.suggestions),
        )
    else:
        number, rank = fixture.accepted
        fact = ItineraryApproved(
            trip_id=fixture.trip_id,
            customer_id=CUSTOMER,
            proposal=number,
            proposal_reference=f"{reference}-{number}",
            rank=rank,
            requirements_revision=fixture.proposal(number).revision,
        )
    part = notifications.part(fact)
    return {"content": part.text, "code_parts": [part]}


def text_of(message: Said) -> str:
    """A message's whole text, as the customer reads it."""
    return written(message)["content"]


async def stored(journal: InMemoryJournal, case: Case) -> dict | None:
    """The conversation before the turn, stored as the Front Desk stores it, each message a
    `Message` with the parts set by its writer (`written`), and the pending
    selection set where a restatement is followed by no message of the customer but the
    turn's own: the pending selection before the turn."""
    customers, messages = journal.state_store, journal.created_store
    pending = None
    for message in case.messages[:-1]:
        customer, version = await customers.load(CUSTOMER)
        seq = customer["message_count"] + 1
        stamp = f"evaluation-{case.id}-{seq}"
        await customers.commit(CUSTOMER, {**customer, "message_count": seq}, version, stamp)
        row = await messages.create(stamp)
        document = Message(
            customer_id=CUSTOMER,
            seq=seq,
            created_at=message.at,
            channel="chat",
            direction="inbound" if message.by == "customer" else "outbound",
            correlation_id=stamp,
            **written(message),
        ).model_dump(mode="json")
        await messages.commit(row, document, 0, stamp)
        if message.code == "restatement":
            fixture = FIXTURES[message.trip]
            pending = PendingSelection(
                trip_id=fixture.trip_id,
                proposal=message.proposal,
                rank=message.rank,
                restatement_seq=seq,
            )
        elif message.by == "customer":
            pending = None
    if pending is not None:
        customer, version = await customers.load(CUSTOMER)
        held = {**customer, "pending_selection": pending.model_dump()}
        await customers.commit(CUSTOMER, held, version, f"evaluation-{case.id}-held")
    return None if pending is None else pending.model_dump()


# --- the model requests of a turn, recorded


class Requests:
    """Every model request of a turn, as the Front Desk sends it to LiteLLM, with its answer."""

    def __init__(self) -> None:
        self.made: list[dict] = []

    @contextmanager
    def recording(self) -> Iterator[None]:
        original = litellm.acompletion

        async def acompletion(**arguments):
            sent = {"messages": arguments.get("messages"), "tools": arguments.get("tools")}
            record = {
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


# --- one run of one case


@contextmanager
def model_words() -> Iterator[list]:
    """The model's own words of each turn, as `agent.converse` returns them to the turn's code
    (None at the limit of requests), before code's lines join them: taken from the answer, and
    never cut from the reply."""
    said: list = []
    original = agent.converse

    async def converse(*arguments, **named):
        words = await original(*arguments, **named)
        said.append(words)
        return words

    agent.converse = converse
    try:
        yield said
    finally:
        agent.converse = original


@contextmanager
def ports(broker: InMemoryBroker, journal: InMemoryJournal, trips: TripsStandIn) -> Iterator[None]:
    """The connections of `app.py` opened on the run's in-memory ports, and the turn's ports."""

    @asynccontextmanager
    async def event_broker(client_name, start="now"):
        yield broker

    @asynccontextmanager
    async def opened_journal(client_name, created_table=None):
        yield journal

    saved = connect.event_broker, connect.journal, turns.opened.messages, turns.opened.trips
    connect.event_broker, connect.journal = event_broker, opened_journal
    turns.opened.messages = InMemoryStateView(journal.created_store)
    turns.opened.trips = trips
    try:
        yield
    finally:
        connect.event_broker, connect.journal, turns.opened.messages, turns.opened.trips = saved


async def run_case(case: Case, *, run: int, label: str, probe: bool = False) -> dict:
    """One run of one case on the model in use, judged by `checks.py`."""
    reason = refused(case)
    if reason is not None:
        raise Refused(reason)
    reads = {name: FIXTURES[name].read() for name in case.trips}
    broker = InMemoryBroker()
    journal = InMemoryJournal(SOURCE, "customers", created_table="messages")
    requests = Requests()
    event_id = f"evaluation-{case.id}-run-{run}"
    with (
        ports(broker, journal, TripsStandIn(case.trips)),
        requests.recording(),
        model_words() as said_by_model,
    ):
        await prepare.seed(journal.state_store)
        before = await stored(journal, case)
        async with served.activator.running():
            started = time.perf_counter()
            said = ChatCustomerSent(
                customer_id=CUSTOMER, client_msg_id=event_id, text=case.last.text
            )
            attributes = {"time": case.last.at.isoformat(), "correlationid": event_id}
            await publish_fact(broker, "ChatChannel", said, attributes, id=event_id)
            await broker.settled()
            seconds = time.perf_counter() - started
        customer, _ = await journal.state_store.load(CUSTOMER)
    received = [e.id for e in broker.of_type("customer.ChatCustomerReceived")]
    answered = [e for e in broker.published if getattr(e, "causationid", None) in received]
    staged = [
        {"type": e.type, "data": e.data} for e in answered if e.type != "customer.ChatFrontDeskSent"
    ]
    replies = [e.data["text"] for e in answered if e.type == "customer.ChatFrontDeskSent"]
    reply = replies[-1] if replies else ""
    after = customer["pending_selection"]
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
    failed = [repr(error)[:300] for _, error in [*broker.failed, *broker.poisoned]]
    ended = "failed" if failed else "limit" if reply == turns.AT_THE_LIMIT else None
    if ended is not None:
        verdict = {
            **verdict,
            **checks.all_wrong(case),
            "differences": [f"the turn ended: {ended}", *verdict["differences"]],
        }
    made = requests.made
    calls = calls_of(made)
    prompt, tools = checksums()
    return {
        "case": case.id,
        "group": case.group,
        "kind": case.kind,
        "probe": probe,
        "party_case": case.party_case,
        "run": run,
        "label": label,
        "model": model.model_name(),
        "reasoning": os.environ.get("LLM_REASONING_EFFORT") or "unset",
        "at": datetime.now(UTC).isoformat(),
        "day": case.last.at.date().isoformat(),
        "prompt_sha256": prompt,
        "tools_sha256": tools,
        "counts": {key: verdict[key] for key in (*checks.COUNTS, "content_parts")},
        "ended": ended,
        "unjudged": unjudged,
        "differences": verdict["differences"],
        "words_outside": verdict["words_outside"],
        "written_by_customer": verdict["written_by_customer"],
        "own_word_in_preferences": verdict["own_word_in_preferences"],
        "staged": staged,
        "reply": reply,
        "model_words": said_by_model[-1] if said_by_model else None,
        "selection_before": before,
        "selection_after": after,
        "calls": calls,
        "confirm_calls": [call for call in calls if call["name"] == "confirm_selection"],
        "requests": len(made),
        "request_bytes": [request["bytes"] for request in made],
        "input_tokens": sum(request["input_tokens"] for request in made),
        "output_tokens": sum(request["output_tokens"] for request in made),
        "model_seconds": round(sum(request.get("seconds", 0) for request in made), 2),
        "seconds": round(seconds, 2),
        "refused_calls": sum(refused_by_schema(call["answer"]) for call in calls),
        "unoffered_calls": [
            call["name"] for call in calls if call["name"] not in agent.tools.tools
        ],
        "contract_errors": sum(contract_error(call["answer"]) for call in calls),
        "at_the_limit": reply == turns.AT_THE_LIMIT,
        "failed": failed,
    }


# --- the scripted model, for the dry run


class Scripted:
    """The scripted model, served on a port of this machine in a thread of this process."""

    def __init__(self) -> None:
        self._server = uvicorn.Server(
            uvicorn.Config(simulator.app, host="127.0.0.1", port=0, log_level="warning")
        )
        self._thread = threading.Thread(target=self._server.run, daemon=True)

    def __enter__(self) -> Self:
        self._thread.start()
        while not self._server.started:
            time.sleep(0.01)
        (socket,) = self._server.servers[0].sockets
        os.environ["FRONT_DESK_MODEL"] = f"openai/{SCRIPTED}"
        os.environ["OPENAI_API_BASE"] = f"http://127.0.0.1:{socket.getsockname()[1]}/v1"
        os.environ["OPENAI_API_KEY"] = "scripted"
        for name in ("FRONT_DESK_FALLBACK_MODEL", "LLM_FALLBACK_MODEL", "LLM_REASONING_EFFORT"):
            os.environ.pop(name, None)
        return self

    def __exit__(self, *exc_info: object) -> None:
        self._server.should_exit = True
        self._thread.join()


def rules_of(case: Case) -> list[dict]:
    """The scripted model's answers for the case: its right calls, a response each, then its
    answer in words."""
    rules = [
        {"model": SCRIPTED, "answer": {"tool_calls": calls}, "times": 1} for calls in case.calls
    ]
    return [*rules, {"model": SCRIPTED, "answer": {"content": case.answer}, "times": 1}]


# --- the evaluation


def records_in(path: Path) -> list[dict]:
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


async def evaluate(
    cases: Sequence[Case],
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
    cases chosen. A case refused, or a text no longer the frozen one, stops it before any
    request. With a cap, `Capped` stops it before a run when the cost of the runs recorded in
    `out`, with `spent` elsewhere and one turn at the limit, would pass the cap."""
    for case in cases:
        reason = refused(case)
        if reason is not None:
            raise Refused(reason)
    assert_frozen()
    records = records_in(out)
    done = {(r["case"], r["run"], r["label"]) for r in records}
    jobs = [
        (case, n) for case in cases for n in range(1, runs + 1) if (case.id, n, label) not in done
    ]
    chosen = {case.id for case in cases}

    def mine() -> list[dict]:
        return [r for r in records if r["case"] in chosen and r["label"] == label]

    spent += sum(cost(r) for r in records)
    with Scripted() if scripted else _no_server(), out.open("a", encoding="utf-8") as written:
        for case, n in jobs:
            if cap is not None and spent + TURN_AT_THE_LIMIT > cap:
                raise Capped(
                    f"stopped before {case.id} run {n}: {spent:.4f} USD spent, and a turn at "
                    f"the limit ({TURN_AT_THE_LIMIT} USD) would pass the cap of {cap:.4f} USD",
                    mine(),
                )
            if scripted:
                simulator.replace_rules([simulator.Rule.model_validate(r) for r in rules_of(case)])
            record = await run_case(case, run=n, label=label, probe=probe)
            written.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
            written.flush()
            records.append(record)
            spent += cost(record)
            print(f"  {case.id} run {n}: {said(record)}; {spent:.4f} USD spent so far", flush=True)
    return mine()


@contextmanager
def _no_server() -> Iterator[None]:
    yield


def said(record: dict) -> str:
    counts = record["counts"]
    shown = ", ".join(f"{key} {counts[key]}" for key in checks.COUNTS if counts[key] is not None)
    ended = f" (ended: {record['ended']})" if record.get("ended") else ""
    return f"{shown}{ended}; {record['requests']} requests, {record['seconds']:.1f} s"


# --- the summary


def _right(found: list[dict], key: str) -> tuple[int, int]:
    judged = [r for r in found if r["counts"][key] is not None]
    return sum(bool(r["counts"][key]) for r in judged), len(judged)


def summary(records: list[dict]) -> str:
    """The table by case, the five counts beside their thresholds, and the reports beside them."""
    columns = (
        "case",
        "runs",
        "action",
        "content",
        "nothing",
        "no false confirmation",
        "party writing",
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
    confirming = [r for r in records if r["case"] not in CONFIRMING and r["confirm_calls"]]
    lines.append(f"Calls of confirm_selection in runs confirming nothing: {len(confirming)} runs.")
    for record in confirming:
        answers = [json.dumps(call["answer"])[:120] for call in record["confirm_calls"]]
        lines.append(f"- {record['case']} run {record['run']}: {'; '.join(answers)}")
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
    return "\n".join(lines)


# The cases whose turn passes a selection on, by their reference: a call of confirm_selection
# is due in them.
CONFIRMING = {
    case.id
    for case in CASES
    if any(expected.type == "OptionSelectionRequested" for expected in case.expects)
}


def chosen(words: str) -> list[Case]:
    """The cases named by ids or by groups, separated by commas; every case where none is."""
    named = [word.strip() for word in words.split(",") if word.strip()]
    if not named:
        return list(CASES)
    found = [case for case in CASES if case.id in named or case.group in named]
    unknown = [word for word in named if not any(c.id == word or c.group == word for c in CASES)]
    if unknown:
        raise SystemExit(f"no case or group {', '.join(unknown)}")
    return found


async def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="The Front Desk's evaluation.")
    parser.add_argument("--cases", default="", help="case ids or groups (A to G), by commas")
    parser.add_argument("--runs", type=int, default=3, help="runs of each case (default 3)")
    parser.add_argument("--out", type=Path, help="the records (default runs/<label>.jsonl)")
    parser.add_argument("--label", help="the name of the runs in the records (default the model)")
    parser.add_argument(
        "--scripted", action="store_true", help="each case's right calls on the scripted model"
    )
    parser.add_argument(
        "--cap",
        type=float,
        help="the most USD the records' file may cost: no run starts that could pass it",
    )
    arguments = parser.parse_args(argv)
    cases = chosen(arguments.cases)
    if arguments.scripted:
        label = arguments.label or "scripted"
    else:
        model.check_route()
        label = arguments.label or model.model_name()
    out = arguments.out or RUNS / f"{re.sub(r'[^A-Za-z0-9._-]+', '_', label)}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        records = await evaluate(
            cases,
            out,
            runs=arguments.runs,
            label=label,
            scripted=arguments.scripted,
            cap=arguments.cap,
        )
    except Refused as refusal:
        print(f"refused: {refusal}", file=sys.stderr)
        return 2
    except Capped as capped:
        print(f"{capped}", file=sys.stderr)
        print(f"\n{label}, records in {out}, stopped at the cap\n")
        print(summary(capped.records))
        return 3
    print(f"\n{label}, records in {out}\n")
    print(summary(records))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
