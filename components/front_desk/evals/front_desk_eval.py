"""The Front Desk's evaluation: a script a run, through the shipped path, judged by code, and the
customer's words in a request read by the model judge's verdicts where code cannot decide them.

A run plays a script (`front_desk_cases.py`, `front_desk_conversations.py`) through the handler
as `app.py` attaches it, on the in-memory broker and stores. Each message of the customer is
published as its channel publishes it (`SENDERS`), a `customer.ChatCustomerSent` or a
`customer.SmsCustomerSent` whose `time` is the message's own, and the Front Desk stores it. A
message is on the channel named by its script, the chat where a step names none; the customer's
next message, a later message of a backlog and a conversation's turn naming none are on the
channel of the message before them. `--channel` sets one channel for every message of the run,
in place of the scripts'. A step's messages are published with no delivery
between them, so each is stored before the step's turn starts: one turn answers every message
of the step, and the activation of each later message answers nothing. Each fact of the booking
desk is published as that desk publishes it, under the correlation id of the message starting
its workflow, and the Front Desk tells it. The runner stores no row: every row of the history
is written by an activation of the Front Desk, and the stores count any row created outside one
(`rows_outside`). The Front Desk's clock reads the step's time: a turn's entries are stored at
the step's `reply_at`, and a fact told at the step's `at`. `TripsView` is a stand-in serving
each trip at the revision its history has reached (a case's trip named `served_later` at its
later revision from the measured turn's second read on): a trip told by a fact from that fact on, as
the latest fact naming it holds it, and a trip told by none from the first step. A fact is told
from its trip at that revision: a trip opened at revision 1, a proposal and a selection
recorded at the proposal's revision.

A turn before the measured one runs on the scripted model (`EARLIER`, served on a port of this
machine), answering with its step's calls and words, and must stage the requests declared by
its step and answer the messages of its step alone: a turn doing otherwise refuses the script.
The measured turn runs on the model of `FRONT_DESK_MODEL` (else `LLM_MODEL`). In a case, the
measured turn is the last. In a conversation, every turn holding a reference is measured, the
run stops at its first wrong turn, and a fact is published only where a turn staged a request
answered by it. Where a measured turn ends in the model's words having staged nothing and its
case or its turn holds the customer's next message (`if_asked`), the runner publishes it, and the
turn answering it, measured too, is judged in its place: in a conversation inside the turn, the
conversation going on. A first turn ending any other way is judged as it ended, the message
unplayed; on a script expecting a refusal first (`refused_first`), a request staged before the
customer's answer is a wrong run (`staged_early`), the fields read by the checks kept in its
record, and a run is right only where the refusal named was met (`refusal_met`), by the first
turn where the run asked first.

Before any request the runner refuses a script it cannot play, a run on a model in use naming
neither the commit measured (`--commit`) nor that it is a development run (`--development`), or
setting a fallback model, a file of records of another commit, of another kind of run, or of other
texts (a record whose three checksums are not the runner's own), or of runs set on another channel,
and a prompt file, a tool or a sentence of a tool's refusal no longer the frozen one
(`PROMPT_SHA256`, `TOOLS_SHA256` and `SENTENCES_SHA256`, asserted together). Before the first
request of a model in use, it plays every script's earlier turns on the scripted model, so a script
refused costs nothing. The commit measured is named by the person running the evaluation: the
runner, inside the image, sees no working tree, so it cannot tell whether the tree was clean.

Each run's record is one JSON line, written as soon as the run ends: the seven counts of
`checks.py`, each an outcome by its name (`checks.Outcome`: `right`, `wrong`, `not_judged`,
`awaiting` or `unsettled`), as are each part of count 2 and a conversation's right and each of its
turns', the record naming the shape of its counts (`counts_shape`, `checks.SHAPE`), the reading by
fields (`field_differences`, the fields read as differing, kept whatever the verdict, and
`fields_not_judged`: null where the run is judged by its fields, else the reason), whether a
request was staged before the customer's answer on a script expecting a refusal first
(`staged_early`), and whether that refusal was met (`refusal_met`, None on any other script), the
requests staged, each request of a trip as each call of the turn staged it (`stages`), the model's
words of the turn's `agent` entry (`reply`, empty at the limit), with the entry's channel
(`reply_channel`), their length in characters (`reply_length`) and the most characters of a reply
in the form of that channel (`reply_limit`, None for no limit), the three None where the turn
stored no words of the model, the pieces left unknown by the script (`unknown`), the messages
answered by the turn (`answered`, from the field of its closing entry), the pending selection
before and after, and the reference's after the turn (`selection_expected`), the turn's calls as
its run made them, response by response, each with its answer, its tool's class (`tool_class`) and
the number of the model request answered with it (`response`), the same calls as its `run` entry's
where it stored one (invariant 9), the notes of the plans shown by the reads of `get_trip` in each
model request of the turn, and whether the request was answered (`plans_shown`), the model requests
with their bytes and seconds, the tokens of the turn's run (`input_tokens` and `output_tokens`,
from the usage passed on by the Front Desk's model, at the limit too) and of each of its requests
(`request_tokens`), the calls refused by the contract, the calls refused by a tool, by cause and by
the name of the sentence told (`refusals`, recorded where the tool words its refusal), the causes
of the calls refused before a later call of the turn staged a request (`mended_after`), whether a
request staged holds journeys split at the limit (`split`), and the calls sent back by the
framework, each read from an enumerated field, and the names of the calls of no tool
(`unoffered_calls`), such as a desk's update shown in the window, and whether the run asked first
(`asked_first`): where it did, the record's fields are the turn answering the customer's next
message, its tokens those of both turns summed, the first turn's calls, refusals, words, with their
channel and length, and usage under `first`, and the selection before the first turn; `stopped` is
`cap` where the cap stopped the run before that message. A dry run names the measured turns
answered on their path asking first (`asked_path`). A turn whose model call raised returned no run:
its calls, its counts of calls and its tokens are recorded as not read (None), never as zero.
Beside them, the channel set for the run (`channel`, None where each message is on its script's),
the commit measured or `development: true`, the log's rows as stored, the events published, each
turn played, with the activation recorded for it and the calls of its run, and the failures of the
invariants (`checks.invariants`): a failure is a defect of code, and stops the evaluation once its
record is written. A request of the model in use answered with no usage stops it too, its record
written, since its cost cannot be read. No count reads the reply, nor its length. A turn failed,
ended at the limit of ten requests, or ended by a request refused by its route as a request (as its
run says: `failed`, `limit` or `refused`), is recorded with `ended`, every count judged on its case
wrong and its fields not read; a run the checks could not judge is recorded with `unjudged` and the
same counts. A measured step has one turn: where it failed, the activation of a later message of
its backlog is refused before its model request. A conversation's record holds each turn reached,
with its counts and the day of its newest message (`day`), and `stopped`: `wrong` at a wrong turn,
`unmeasured` at a turn with a request answered with no usage, `cap` at the cap, None at its end. A
stopped counted or development run is continued by the same command, and a run already recorded is
not run again (a conversation stopped at the cap is run again): to run one again, its line is
deleted from the records. A resumed file holding a record of other texts or of an older format is
refused, a record of the earlier shape (naming no `counts_shape`) among them. A dry run resumes
nothing: it plays every run again into a fresh file.

The summary reads each record through `checks.loaded`, the one reader of a record's counts, which
reads a record of the earlier shape too, its true, false and null as right, wrong and not judged,
and its reference's selection after the turn as not recorded, the summary naming such records in a
heading and counting them apart in the whole of the tally where the choice is to end. A count is
right by `checks.is_right` alone, and judged by `checks.is_judged`, so a count awaiting a reading
or unsettled stands in every whole and in no count right, and the summary lists its runs. The
summary reads every key of a record from its one list (`SUMMARY_KEYS`), with no default, and gives
each count its share with an error clustered by script and a 95% interval, and the counts allowing
no miss or one their exact bounds by runs and by scripts (`checks.clustered`,
`checks.exact_bounds`). The known change cases are read by runs right (`known_lines`), each case
and all of them, against their bar. A call refused by a tool is counted in the turn judged and in
the first turn of a run asking first. The thresholds read every run of the cases, and a line for
each group of the run, told by the record's `group`, gives each count judged on its runs. It
refuses records of two commits, records of runs set on two channels, or development records beside
others. The conversations' summary gives the reports read beside the counts over their turns, as
the cases' summary does over its runs. The summary ends with what the records say of the thresholds
(`thresholds`), and the command exits by it: on a counted run of every case or every conversation,
three runs of each, 0 where each threshold is met and 6 where one is missed, naming it; 7 where a
count awaits a reading, or a threshold is set on other runs than those judged, the thresholds not
read. A development run, a dry run, a run of a part of the scripts and the probes say why their
thresholds are not read, and exit 0. `--read`, given a file of records, prints its summary, a file
of the earlier shape among them, and exits as the summary says, running nothing. `--summary-of`,
given once for each file, reads count 4 across the files of the cases, the probes and the
conversations, and runs nothing. `--prices` prints the table of prices as canonical JSON, with no
model and no key. A refusal before any request exits 2, the cap 3, an invariant failed 4, and a
request answered with no usage 5.

The window recorded for a case's last turn differs from the window of the cases before they
were scripts, each difference following from the path: every opening message, and the "yes" of
B9, is answered by its turn's entries, where none stood: the words "Noted, thank you.", holding
the fields of the request passed on, and for the "yes" of B9 the record of the choice sent
before them; a restatement is a record of the choice awaiting, followed by the scripted words
of its turn, "Noted, thank you."; the earlier change of B12 and of D3 carries the
customer's whole message as its words about wishes; D3 tells its trip opened at revision 1; and
a case of two trips lists them in the order they were opened.

With `--cap`, the runner sums the cost of the runs recorded in the file and in each file of
`--spent-in`, each request's tokens at the prices of the model named by its record (`PRICES`, a
request above its price tier at the tier above; a turn failed, whose run returned no usage, at
the most one turn may cost, `at_the_limit`), and stops before a measured turn when that sum and
one turn at the limit on the model answering would pass the cap, the turn answering the
customer's next message among them. A cap on a model of no row of the prices, or a record of
one in a file read for the cap, is refused before any request. After each run it prints the sum
so far, where the model answering is priced. A file holding a run answered with no usage stops
any run resuming it before any request.

Run inside the Front Desk's image, from its folder:

    python evals/front_desk_eval.py --scripted
    python evals/front_desk_eval.py --scripted --conversations
    python evals/front_desk_eval.py --runs 3 --commit <the commit measured> --cap 1.05
    python evals/front_desk_eval.py --channel sms --commit <the commit measured> --cap 1.05 \
        --out evals/runs/sms.jsonl
    python evals/front_desk_eval.py --cases M1,M2 --runs 2 --development --cap 0.10
    python evals/front_desk_eval.py --read evals/runs/a.jsonl
    python evals/front_desk_eval.py --summary-of evals/runs/a.jsonl --summary-of evals/runs/b.jsonl
    python evals/front_desk_eval.py --prices

`--scripted` answers each measured turn with its right calls on the scripted model, with no key
and no network: a dry run of the harness, naming no commit. A script holding the customer's next
message runs on each of its paths (`paths`): with its right calls where a piece is open, and
asking first, its first turn answered by its calls before a question (`first_calls`) and the
question, the turn answering the message by the right calls. A count is comparable only with
another count of the same commit.
"""

import argparse
import asyncio
import hashlib
import json
import os
import re
import string
import sys
import threading
import time
import typing
from collections.abc import Callable, Iterator, Sequence
from contextlib import asynccontextmanager, contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path
from typing import Literal, get_args

import checks
import judged as model_judged
import litellm
import uvicorn
from agentic_eda import connect, eda
from agentic_eda.contracts import EventContract, data_of
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.memory_journal import InMemoryJournal
from agentic_eda.memory_state_view import InMemoryStateView
from agentic_eda.publishing import publish_fact
from front_desk import adapter, agent, causes, model, prepare, prompts, sentences, turns
from front_desk import app as served
from front_desk.customer import SEEDED
from front_desk_cases import (
    ANSWERED_BY,
    ASKED,
    CASES,
    CUSTOMER,
    EVENT_TYPES,
    NOTED,
    Case,
    Fixture,
    IfAsked,
    Says,
    Selection,
    Told,
    call,
    revision_reached,
)
from front_desk_conversations import ALL_FIXTURES, CONVERSATIONS, Conversation, Turn, turn_case
from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, ToolReturnPart
from scripted_llm_sim import app as simulator
from travel_agency.events.booking import (
    ItineraryApproved,
    ProposalReady,
    TripActionRefused,
    TripCreated,
)
from travel_agency.events.customer import FORMS, Channel, ChatCustomerSent, SmsCustomerSent
from travel_agency.reference import proposal_reference

RUNS = Path(__file__).with_name("runs")
SOURCE = "FrontDesk"
SCRIPTED = "front-desk"  # the scripted model of a dry run's measured turns, after `openai/`
EARLIER = "front-desk-script"  # the scripted model of the earlier turns, after `openai/`

# The freeze: the sha256 of the prompt's two files (`PROMPTS`: the prompt, and the text of a
# channel's form, each by its name), of the twelve tools as `agent.py` hands them to the model
# (name, description and parameters' JSON schema), and of the sentences of the tools' refusals
# (`sentences.ALL`: each template's name, slots and text), each in canonical JSON. The three are
# set anew at each freeze of the prompt, the tools and the sentences, and the evaluation measures
# that text alone.
PROMPT_SHA256 = "874f71ca57ea569106472ad0722d9d22d0b5473c8f25eb2d3df47219247e73ee"
TOOLS_SHA256 = "beea25c3ea5f6cf57b5b439071dcea0f2bd3f40535319393f16326c3e2a50ab1"
SENTENCES_SHA256 = "0b2376740b1b07bd657db46bc90a0e31205a5ec353ab74ab4ae7c01a76ce25f1"


@dataclass(frozen=True)
class Tier:
    """A price tier of a model, in USD a million input and output tokens, for a request of at
    most `up_to_input_tokens` input tokens (None: of any number)."""

    input_usd: float
    output_usd: float
    up_to_input_tokens: int | None


# The price of each model's route, tier by tier: a request passing a tier's bound in input
# tokens is priced whole at the tier above. A run given a cap on a model of no row, or a file of
# records read for one holding a record of such a model, is refused before any request; a local
# model takes a row of its own at zero, written by the person running it. The same table stands
# in each evaluation's runner, and `--prices` prints it as canonical JSON.
PRICES: dict[str, tuple[Tier, ...]] = {
    "anthropic/claude-haiku-5-5": (Tier(0.10, 0.50, 100_000), Tier(0.50, 2.50, None)),
    "anthropic/claude-sonnet-5-5": (Tier(2.00, 10.00, None),),
}

# One request of a turn today, the figures of the most one turn may cost: about 63,000 input and
# 1,300 output tokens, so a turn at the limit of ten requests costs about 0.07 USD on Claude
# Haiku 5.5.
REQUEST_INPUT_TOKENS, REQUEST_OUTPUT_TOKENS = 63_000, 1_300

# The name of each request's class, by its type as the broker carries it: the cases' own
# table, read the other way.
TYPES = {type: name for name, type in EVENT_TYPES.items()}

Script = Case | Conversation

(ANNA,) = [each for each in SEEDED if each.customer_id == CUSTOMER]


def typed(id: str, text: str) -> ChatCustomerSent:
    """The customer's message as the chat channel publishes it."""
    return ChatCustomerSent(customer_id=CUSTOMER, client_msg_id=id, text=text)


def texted(id: str, text: str) -> SmsCustomerSent:
    """The customer's message as the SMS channel publishes it, sent from the customer's phone."""
    return SmsCustomerSent(customer_id=CUSTOMER, message_id=id, from_phone=ANNA.phone, text=text)


# How each channel publishes a customer's message: the component publishing it, and its event,
# built from the message's id and its words. A channel of no row plays no script.
SENDERS: dict[Channel, tuple[str, Callable[[str, str], EventContract]]] = {
    "chat": ("ChatChannel", typed),
    "sms": ("SmsChannel", texted),
}


class Refused(Exception):
    """A script refused by the runner, or a text no longer the frozen one."""


class Capped(Exception):
    """The evaluation stopped before a turn that could pass the cap, with the records so far."""

    def __init__(self, said: str, records: list[dict]) -> None:
        super().__init__(said)
        self.records = records


class Broken(Exception):
    """An invariant failed on a run: a defect of code. The run's record is written."""


class Unmeasured(Exception):
    """A request on the model in use answered with no usage: its cost cannot be read, and is
    never taken as zero. The run's record is written."""


class Repeated(Exception):
    """A second turn of a measured step, refused before its model request: the step's one turn
    ran already, and failed."""


# The kinds of a record, each by the key naming its script: a case's run, or a conversation's.
RecordKind = Literal["case", "conversation"]


def kind_of(record: dict) -> RecordKind:
    """The kind of a record, by the one key of the two naming its script; a record holding
    neither raises, and so does one holding both."""
    held = [kind for kind in get_args(RecordKind) if kind in record]
    if not held:
        raise KeyError("a record holds neither 'case' nor 'conversation'")
    if len(held) > 1:
        raise ValueError("a record holds both 'case' and 'conversation'")
    return held[0]


def prices_json() -> str:
    """The table of prices as canonical JSON: by route, each tier's prices and bound."""
    table = {route: [asdict(tier) for tier in tiers] for route, tiers in PRICES.items()}
    return json.dumps(table, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def price_of(model_named: str | None) -> tuple[Tier, ...]:
    """The tiers of the model named; a model of no row is refused."""
    row = PRICES.get(model_named or "")
    if row is None:
        raise Refused(
            f"no row of the prices names the model {model_named!r}: a run with a cap, and each "
            "record read for one, is priced by the model answering, and a local model by a row "
            "of its own at zero, written in PRICES by the person running it"
        )
    return row


def request_cost(model_named: str | None, input_tokens: int, output_tokens: int) -> float:
    """One request's cost in USD at the prices of the model named, a request of more input
    tokens than its tier's bound priced at the tier above."""
    tier = next(
        each
        for each in price_of(model_named)
        if each.up_to_input_tokens is None or input_tokens <= each.up_to_input_tokens
    )
    return (input_tokens * tier.input_usd + output_tokens * tier.output_usd) / 1_000_000


def at_the_limit(model_named: str | None) -> float:
    """The most one turn may cost on the model named: ten requests of today's figures, kept free
    before each turn, and taken for a turn failed, whose run returned no usage."""
    return agent.REQUESTS * request_cost(model_named, REQUEST_INPUT_TOKENS, REQUEST_OUTPUT_TOKENS)


def cost(record: dict) -> float | None:
    """A run's cost in USD, at the prices of the model it names: a case's turn, or the sum of a
    conversation's turns; None where a turn's cost cannot be read."""
    match kind_of(record):
        case "conversation":
            return turns_cost(record["turns"], record["model"])
        case "case":
            return turns_cost([record], record["model"])


def turns_cost(turns: list[dict], model_named: str | None) -> float | None:
    """The cost in USD of the measured turns on the model named, summed; None where a turn's
    cost cannot be read."""
    costs = [turn_cost(turn, model_named) for turn in turns]
    return None if None in costs else sum(costs)


def turn_cost(turn: dict, model_named: str | None) -> float | None:
    """A measured turn's cost in USD on the model named, each request of its run priced by its
    own tokens (`request_tokens`): the cost guard's reading of a turn. A turn failed, whose run
    returned no usage, is taken at the most one turn may cost, never at zero, with the cost of
    the turn before the customer's next message where it answered one (`first`); a turn with a
    request answered with no usage has no cost read (None)."""
    if turn["unmeasured"]:
        return None
    if turn["input_tokens"] is None:
        first = turn.get("first")  # the first turn of a run asking first, its tokens read
        return at_the_limit(model_named) + (0.0 if first is None else turn_cost(first, model_named))
    return sum(
        request_cost(model_named, each["input_tokens"], each["output_tokens"])
        for each in turn["request_tokens"]
    )


def passes_the_cap(
    cap: float | None, spent: float, turns: list[dict], model_named: str | None = None
) -> bool:
    """Whether the measured turns so far on the model answering, with `spent` before them and
    one turn at the limit, would pass the cap; never with no cap. The model is the one named,
    or the Front Desk's model in use."""
    if cap is None:
        return False
    answering = model_named or model.model_name()
    return spent + turns_cost(turns, answering) + at_the_limit(answering) > cap


def spent_on(records: Sequence[dict], where: str) -> float:
    """The cost of the runs recorded, for the cap, each at the prices of the model it names: a
    record of a model of no row is refused, and so is one of an older format recording its
    tokens by no request, its price tier unread; a run whose cost cannot be read stops the
    evaluation before any request."""
    total = 0.0
    for record in records:
        turns = record["turns"] if kind_of(record) == "conversation" else [record]
        if any("request_tokens" not in turn for turn in turns):
            raise Refused(
                f"{where} holds {record[kind_of(record)]} run {record['run']}, of an older "
                "format, its tokens not recorded by request, so the price tier of none of its "
                "requests can be read"
            )
        each = cost(record)
        if each is None:
            raise Unmeasured(
                f"{where} holds {key_of(record)[0]} run {record['run']}, answered with no usage, "
                "so its cost cannot be read"
            )
        total += each
    return total


# --- the freeze


PROMPTS = ("front_desk", "front_desk_form")  # the prompt, and the text of a channel's form


def prompt_texts() -> dict[str, str]:
    """The files of the Front Desk's prompt at the version in use, each by its name, as
    `prompts.text` reads it. A file of that version named by no row of `PROMPTS` raises: a text
    read by the model and left out of the freeze is a text not frozen."""
    ending = f".{os.environ.get('PROMPT_VERSION', 'v1')}.md"
    held = {
        each.name.removesuffix(ending)
        for each in resources.files(prompts).iterdir()
        if each.name.endswith(ending)
    }
    if held != set(PROMPTS):
        raise Refused(f"the prompt's files are {sorted(held)}, not {sorted(PROMPTS)}")
    return {name: prompts.text(name) for name in PROMPTS}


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


def sentence_templates() -> dict[str, dict]:
    """Every sentence of the tools' refusals and every fragment wording a part, as the module of
    sentences registers them: each template's slots and text, by its name. An empty table
    raises: a freeze of no sentence is no freeze."""
    if not sentences.ALL:
        raise Refused("the module of sentences registers no sentence")
    return {
        name: {"slots": list(each.slots), "text": each.text} for name, each in sentences.ALL.items()
    }


def checksums() -> tuple[str, str, str]:
    """The sha256 of the prompt's files in use, of the tools' definitions, and of the
    sentences."""
    prompt = hashlib.sha256(canonical(prompt_texts())).hexdigest()
    tools = hashlib.sha256(canonical(tool_definitions())).hexdigest()
    said = hashlib.sha256(canonical(sentence_templates())).hexdigest()
    return prompt, tools, said


def assert_frozen() -> None:
    """Refuse to run where the prompt in use, a tool's definition or a sentence differs from
    the freeze; each checksum is compared, and the first differing named."""
    if os.environ.get("PROMPT_VERSION", "v1") != "v1":
        raise Refused(f"the prompt version {os.environ['PROMPT_VERSION']} is not the frozen v1")
    prompt, tools, said = checksums()
    if prompt != PROMPT_SHA256:
        raise Refused(f"the prompt's sha256 is {prompt}, not the frozen {PROMPT_SHA256}")
    if tools != TOOLS_SHA256:
        raise Refused(f"the tools' sha256 is {tools}, not the frozen {TOOLS_SHA256}")
    if said != SENTENCES_SHA256:
        raise Refused(f"the sentences' sha256 is {said}, not the frozen {SENTENCES_SHA256}")


def _descriptions(schema) -> list[str]:
    if isinstance(schema, dict):
        found = [schema["description"]] if isinstance(schema.get("description"), str) else []
        return found + [text for value in schema.values() for text in _descriptions(value)]
    if isinstance(schema, list):
        return [text for value in schema for text in _descriptions(value)]
    return []


# Where a slot of a sentence stands in the frozen text: a word holding an underscore, left out of
# every sequence searched (`checks.shared_sequences`), so no sequence runs across a slot. Such a
# sequence depends on the value filled, and the search does not cover it.
SLOT = "_"


def words_of(sentence) -> list[str]:
    """A sentence's words outside its slots, each run of words between two slots apart."""
    return [
        literal for literal, _, _, _ in string.Formatter().parse(sentence.text) if literal.strip()
    ]


def frozen_text() -> str:
    """The prompt's files, every description of the tools, and every sentence's words outside its
    slots, as the model reads them, a slot standing as `SLOT`."""
    sentence_templates()
    written = list(prompt_texts().values())
    for definition in tool_definitions().values():
        written += [definition["description"] or "", *_descriptions(definition["parameters"])]
    written += [f" {SLOT} ".join(words_of(each)) for each in sentences.ALL.values()]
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
    customer's words of every step and of each next message played after a turn asking first
    (`if_asked`), the words and the arguments of every scripted turn, the reason of every
    refusal told, and every text of each trip served or told, as `get_trip` returns it (its
    wishes' words, its options, its suggestions). The calls and words of a measured turn are
    the dry run's, and no real model reads them."""
    texts = [script.if_asked.text] if isinstance(script, Case) and script.if_asked else []
    for step in script.steps:
        if isinstance(step, Told):
            texts.append(step.reason)
            continue
        texts += step.texts
        if isinstance(step, Turn) and step.if_asked is not None:
            texts.append(step.if_asked.text)
        if measured_in(script, step):
            continue
        texts.append(step.words)
        texts += _free_texts(step.calls)
    for name in trips_of(script):
        texts += _free_texts(ALL_FIXTURES[name].read(include_plans=True))
    return [text for text in texts if text]


def trips_held(script: Script) -> list[str]:
    """The fixtures held by the script from its first step, by name: a case's trips, and none
    for a conversation, whose every trip is told by a fact."""
    match script:
        case Case():
            return script.trips
        case Conversation():
            return []
        case _:
            raise TypeError(f"no script of the type {type(script).__name__}")


def group_of(script: Script) -> str | None:
    """The group of a case; none for a conversation."""
    match script:
        case Case():
            return script.group
        case Conversation():
            return None
        case _:
            raise TypeError(f"no script of the type {type(script).__name__}")


def served_later(script: Script) -> str | None:
    """The fixture served from the measured turn's second read of its trip on: a case's, and
    none for a conversation."""
    match script:
        case Case():
            return script.served_later
        case Conversation():
            return None
        case _:
            raise TypeError(f"no script of the type {type(script).__name__}")


def trips_of(script: Script) -> list[str]:
    """Every fixture of the script, served or told, by its name, once each: the fixture served
    later among them."""
    told = [step.trip for step in script.steps if isinstance(step, Told)]
    later = [] if served_later(script) is None else [served_later(script)]
    return list(dict.fromkeys([*trips_held(script), *told, *later]))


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


# --- a script refused


def channels_named(script: Script) -> list[Channel]:
    """The channel of each message of the script naming one, the customer's next messages
    (`if_asked`) among them."""
    said = [step for step in script.steps if isinstance(step, Says)]
    owners = [script] if isinstance(script, Case) else [s for s in said if isinstance(s, Turn)]
    messages = [
        *[message for step in said for message in (step, *step.later)],
        *[owner.if_asked for owner in owners if owner.if_asked is not None],
    ]
    return [message.channel for message in messages if message.channel is not None]


def refused(script: Script) -> str | None:
    """Why the runner does not play the script, or None."""
    kind = "case" if isinstance(script, Case) else "conversation"
    unsent = sorted({each for each in channels_named(script) if each not in SENDERS})
    if unsent:
        return f"{kind} {script.id} names a channel with no sender: {', '.join(unsent)}"
    for name in trips_held(script):
        if name not in ALL_FIXTURES:
            return f"{kind} {script.id} names no trip fixture {name}"
    later = served_later(script)
    if later is not None:
        if later not in ALL_FIXTURES:
            return f"{kind} {script.id} serves later no trip fixture {later}"
        held = [
            ALL_FIXTURES[name]
            for name in trips_held(script)
            if ALL_FIXTURES[name].trip_id == ALL_FIXTURES[later].trip_id
        ]
        if len(held) != 1 or not ALL_FIXTURES[later].revision > held[0].revision:
            return (
                f"{kind} {script.id} serves later {later}, not one of its trips at a later revision"
            )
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
    for name in trips_held(script):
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
    return [name for name in trips_held(script) if ALL_FIXTURES[name].trip_id not in told]


# --- the trips, served by step


class TripsStandIn:
    """`TripsView`'s two reads, answered from the fixtures served: each trip at the revision its
    history has reached, as the latest fact naming it holds it, and a trip told by no fact as
    the script holds it from the first step. The trips are listed in the order they were first
    served, as `TripsView` lists them in their order of creation.

    A fixture served later (`Case.served_later`) takes its trip's place from the measured
    turn's second read of that trip on, a read by `get_trip` for the model or by `change_trip`
    for its own check: the booking desk put a new revision in force between the turn's first
    read and its next."""

    def __init__(self, names: Sequence[str], later: str | None = None) -> None:
        self.fixtures = {}
        for name in names:
            self.serve(name)
        self.later = None if later is None else ALL_FIXTURES[later]
        self.measuring = False  # set while the measured turn runs
        self.reads_of_later = 0  # the measured turn's reads of the trip served later

    def read(self, trip_id: int) -> Fixture:
        """The fixture served for the trip at this read."""
        if self.measuring and self.later is not None and self.later.trip_id == trip_id:
            self.reads_of_later += 1
            if self.reads_of_later == 2:
                self.fixtures[trip_id] = self.later
        return self.fixtures[trip_id]

    def serve(self, name: str) -> None:
        fixture = ALL_FIXTURES[name]
        self.fixtures[fixture.trip_id] = fixture

    def reads(self) -> dict[str, dict]:
        """Each fixture served, by its name, as `get_trip` returns it."""
        return {fixture.name: fixture.read() for fixture in self.fixtures.values()}

    async def get_trip(self, customer_id: int, trip_id: int, include_plans: bool = False) -> dict:
        if customer_id != CUSTOMER or trip_id not in self.fixtures:
            raise LookupError(f"customer {customer_id} has no trip {trip_id}")
        return self.read(trip_id).read(include_plans)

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


def rules_of(case: Case, asked: bool = False) -> list[dict]:
    """The scripted model's answers for the case's last turn: its right calls, then its
    answer in words; asking first, the calls before its question (`first_calls`) and the
    question, then the right calls and the answer of the turn answering the customer's next
    message."""
    first = rules(case.first_calls, ASKED, SCRIPTED) if asked else []
    return [*first, *rules(case.calls, case.answer, SCRIPTED)]


def loaded(more: list[dict]) -> None:
    """Rules added ahead of those loaded, for the scripted model's next turn."""
    simulator.add_rules([simulator.Rule.model_validate(rule) for rule in more])


# --- the model requests of a run, as sent


class Requests:
    """Every model request of a run, as the Front Desk sends it to LiteLLM: its messages, its
    bytes, its seconds, the model named, its failure, and its answer as LiteLLM returned it
    (`answered_with`), None where none was returned. The tokens are not read here: they are the
    usage of the turn's run, as the Front Desk's model passes it on."""

    def __init__(self) -> None:
        self.made: list[dict] = []
        self.into: list[dict] | None = None  # the requests of the turn running

    @contextmanager
    def recording(self) -> Iterator[None]:
        original = litellm.acompletion

        async def acompletion(**arguments):
            sent = {"messages": arguments.get("messages"), "tools": arguments.get("tools")}
            record = {
                "model": arguments.get("model"),
                "bytes": len(json.dumps(sent, default=str).encode()),
                "messages": arguments.get("messages") or [],
                "failed": None,
                "answer": None,
            }
            self.made.append(record)
            if self.into is not None:
                self.into.append(record)
            started = time.perf_counter()
            try:
                response = await original(**arguments)
            except Exception as failed:
                record["failed"] = f"{type(failed).__name__}: {failed}"[:300]
                raise
            finally:
                record["seconds"] = round(time.perf_counter() - started, 2)
            record["answer"] = answered_with(response)
            return response

        litellm.acompletion = acompletion
        try:
            yield
        finally:
            litellm.acompletion = original


def answered_with(response) -> dict:
    """What a model request was answered with, as LiteLLM returns it: whether the answer holds
    words, and each call by its name and its arguments as the raw text given, the two fields
    taken by the Front Desk's model for the call's part."""
    message = response.choices[0].message
    return {
        "text": bool(message.content and message.content.strip()),
        "calls": [
            {"name": each.function.name, "arguments": each.function.arguments}
            for each in message.tool_calls or []
        ],
    }


def _parsed(content):
    try:
        return json.loads(content)
    except (json.JSONDecodeError, TypeError):
        return content


def responses_of(ran: agent.Ran | None) -> list[dict] | None:
    """Each response of a turn's run, in order, the k-th the answer of the turn's k-th model
    request: whether it holds words, and its calls as the adapter makes the calls of a `run`
    entry, from the response and the request after it holding their answers, each with its
    name, its arguments as the raw text given, the answer kept for it, its mark where the
    framework sent it back, and its tool's class. None where the turn's model call raised, and
    its run returned nothing."""
    if ran is None:
        return None
    found = []
    for place, message in enumerate(ran.new):
        if not isinstance(message, ModelResponse):
            continue
        answers = []
        for later in ran.new[place + 1 :]:
            if isinstance(later, ModelResponse):
                break
            answers.append(later)
        steps = adapter.steps([message, *answers], agent.TOOL_CLASSES, {}, {})
        calls = [
            {key: call[key] for key in checks.CALL_FIELDS}
            for step in steps
            for call in step.model_dump(mode="json")["calls"]
        ]
        text = any(isinstance(part, TextPart) for part in message.parts)
        found.append({"text": text, "calls": calls})
    return found


def notes_shown(request: ModelRequest) -> list:
    """The note of each plan shown by a read of `get_trip` answered in the request, read from
    the tool's dictionary as the framework holds it, under `found_by_planning`: none where the
    read asked for no plan, or its call was sent back."""
    return [
        plan["note"]
        for part in request.parts
        if isinstance(part, ToolReturnPart)
        and part.tool_name == "get_trip"
        and part.outcome == "success"
        and isinstance(part.content, dict)
        for plan in part.content.get("found_by_planning") or []
    ]


def plans_shown(played: "Played") -> list[dict] | None:
    """For each model request of the turn, in order: its number from 1, the notes of the plans
    shown by every read of `get_trip` held by the request (each result of the turn so far,
    since a read of an earlier turn is not kept), and whether it was answered. None where the
    turn's model call raised, or its responses do not pair with its requests
    (`checks.invariants`, 10): nothing is read there."""
    responses = responses_of(played.ran)
    requests = [made["answer"] for made in played.made]
    if responses is None or checks.responses_unpaired(responses, requests) is not None:
        return None
    shown, held, answered = [], [], 0
    for message in played.ran.new:
        if isinstance(message, ModelRequest):
            held += notes_shown(message)
        elif answered < len(requests):
            answered += 1
            shown.append({"request": answered, "notes": list(held), "answered": True})
    for number in range(answered + 1, len(requests) + 1):
        shown.append({"request": number, "notes": list(held), "answered": False})
    return shown


def refused_by(cause: causes.ToolCause, call: dict) -> bool:
    """Whether the call's answer is a refusal of the cause given, read from its field."""
    return isinstance(call["answer"], dict) and call["answer"].get("cause") == cause


def contract_errors(calls: list[dict] | None) -> int | None:
    """The calls refused because the request composed breaks the booking contract, by the
    answer's cause; None where the turn's calls were not read."""
    if calls is None:
        return None
    return sum(refused_by("contract_error", call) for call in calls)


def refusals_of(played: Played, calls: list[dict] | None) -> dict | None:
    """The turn's calls answered with a refusal, by the answer's cause, each cause with the
    count of each sentence told, by the sentence's name recorded when the tool worded the answer
    (`Played.refused`). A refusal answered and never worded by a tool raises: its sentence
    cannot be read. None where the turn's calls were not read."""
    if calls is None:
        return None
    found: dict[str, dict[str, int]] = {}
    for call in calls:
        answer = call["answer"]
        if not isinstance(answer, dict) or "cause" not in answer:
            continue
        key = (answer["cause"], answer["error"])
        if key not in played.refused:
            raise ValueError(f"a call of {call['name']} refused with {key[0]}, worded by no tool")
        told = found.setdefault(key[0], {})
        told[played.refused[key]] = told.get(played.refused[key], 0) + 1
    return found


def staging(call: dict) -> bool:
    """Whether the call staged a request, read from its answer's field (`staged`)."""
    return isinstance(call["answer"], dict) and call["answer"].get("staged") in ("new", "replaced")


def mended_after(calls: list[dict] | None) -> list[str] | None:
    """The causes of the turn's calls refused before a later call of the turn staged a
    request, each once, read from the answers' fields (`cause`, `staged`); None where the
    turn's calls were not read."""
    if calls is None:
        return None
    staged = [n for n, call in enumerate(calls) if staging(call)]
    return sorted(
        {
            call["answer"]["cause"]
            for n, call in enumerate(calls)
            if isinstance(call["answer"], dict)
            and "cause" in call["answer"]
            and any(later > n for later in staged)
        }
    )


def split(calls: list[dict] | None) -> bool | None:
    """Whether a request staged by the turn holds journeys split at the limit, read from the
    staging answers' field (`content.split_at_limit`); None where the turn's calls were not
    read."""
    if calls is None:
        return None
    return any(staging(call) and call["answer"]["content"].get("split_at_limit") for call in calls)


def refused_by_schema(calls: list[dict] | None) -> int | None:
    """The calls sent back by the framework, their arguments not valid by the tool's schema, by
    their mark; None where the turn's calls were not read."""
    if calls is None:
        return None
    return sum(call["sent_back"] == "schema_refused" for call in calls)


# --- playing a script


@dataclass
class Played:
    """A turn played: its step, the message whose event started it, and what it did."""

    place: int
    step: Says
    seq: int
    received: str  # the id of the `customer.MessageReceived` activating the turn
    measured: bool
    held: dict | None = None  # the pending selection as the turn loaded it
    ran: agent.Ran | None = None  # the turn's run, None where its model call raised
    made: list = field(default_factory=list)  # the requests of the turn, as sent
    seconds: float = 0.0
    # Each request of a trip as the turn's call staged it, in order, before a later call of the
    # turn took its place: its type and its data.
    stages: list = field(default_factory=list)
    # Each refusal worded by a tool in the turn, the name of its sentence by the refusal's cause
    # and text, both fields of the answer: a refusal worded and never answered is never read.
    refused: dict = field(default_factory=dict)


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
        self,
        script: Script,
        run: int,
        *,
        dry: bool = False,
        branched: tuple[str, ...] = (),
        asked: tuple[str, ...] = (),
        channel: Channel | None = None,
    ) -> None:
        self.script = script
        self.channel = channel  # the channel set for every message, None for the script's
        self.latest: Channel = "chat"  # the channel of the customer's latest message published
        self.prefix = f"evaluation-{script.id}-run-{run}"
        self.dry = dry
        self.branched = branched  # the turns answered by their `awaiting_again_calls`, dry
        self.asked = asked  # the measured turns answered by their calls before a question, dry
        # The customer's next message played after a turn asking first, by its place after the
        # script's steps: the case or the conversation's turn holding it.
        self.owners: dict[int, Case | Turn] = {}
        self.broker = InMemoryBroker()
        self.journal = InMemoryJournal(SOURCE, "customers", created_table="messages")
        self.trips = TripsStandIn(untold(script), served_later(script))
        self.requests = Requests()
        self.outside = 0
        self.steps: dict[str, tuple[int, Says]] = {}  # by the message's event id
        self.facts_at: dict[str, datetime] = {}  # by the fact's event id
        self.played: dict[int, Played] = {}  # by the `seq` of the message activating each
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
            agent.Turn.stage,
            agent.refusal,
        )
        connect.event_broker, connect.journal = event_broker, opened_journal
        turns.opened.messages = InMemoryStateView(self.journal.created_store)
        turns.opened.trips = self.trips
        turns.now = self.now
        agent.converse = self.converse(agent.converse)
        agent.Turn.stage = self.staging(agent.Turn.stage)
        agent.refusal = self.refusing(agent.refusal)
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
                agent.Turn.stage,
                agent.refusal,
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

    def staging(self, original):
        """`Turn.stage`, each request of a trip recorded on the turn running as its call
        staged it (`Played.stages`), before a later call of the turn may take its place."""

        def stage(turn, request, kind, *arguments, **named):
            original(turn, request, kind, *arguments, **named)
            running = self.played.get(eda.activation().event.data["seq"])
            if running is not None and kind in typing.get_args(agent.TripRequest):
                running.stages.append({"type": request.event_type, "data": data_of(request)})

        return stage

    def refusing(self, original):
        """`agent.refusal`, each refusal worded by a tool recorded on the turn running
        (`Played.refused`): the name of its sentence, by the cause and the text of the answer
        worded."""

        def refusal(cause, said):
            answer = original(cause, said)
            running = self.played.get(eda.activation().event.data["seq"])
            if running is not None:
                running.refused[answer["cause"], answer["error"]] = said.sentence.name
            return answer

        return refusal

    def now(self) -> datetime:
        """The Front Desk's clock: the time of the step answered by the running activation."""
        event = eda.activation().event
        if event.type == checks.RECEIVED:
            return self.steps[event.correlationid][1].reply_at
        return self.facts_at[event.id]

    def converse(self, original):
        """`agent.converse`, each turn routed to its model: an earlier turn to the scripted
        model with its step's calls and words, a measured turn to the model in use (to the
        scripted model with its right calls, on a dry run). A measured step has one turn: where
        its turn failed, the activation of a later message of its backlog finds the messages
        unanswered, and its turn is refused before its model request (`Repeated`)."""

        async def conversing(turn: agent.Turn, shown: list) -> agent.Ran:
            activating = eda.activation().event
            place, step = self.steps[activating.correlationid]
            seq = activating.data["seq"]
            measured = place in self.owners or measured_in(self.script, step)
            if measured and any(each.place == place for each in self.played.values()):
                raise Repeated(
                    f"step {place + 1} of {self.script.id} has had its measured turn: the "
                    f"turn of message {seq} is refused before its model request"
                )
            played = Played(
                place=place,
                step=step,
                seq=seq,
                received=activating.id,
                measured=measured,
                held=loaded_selection(turn),
            )
            self.played[seq] = played
            self.requests.into = played.made
            self.trips.measuring = played.measured
            started = time.perf_counter()
            try:
                if played.measured and not self.dry:
                    ran = await original(turn, shown)
                else:
                    name = SCRIPTED if played.measured else EARLIER
                    calls, said = self.answers(place, step)
                    loaded(rules(calls, said, name))
                    with routed(name):
                        ran = await original(turn, shown)
            finally:
                played.seconds = time.perf_counter() - started
                self.requests.into = None
                self.trips.measuring = False
            played.ran = ran
            return ran

        return conversing

    def answers(self, place: int, step: Says) -> tuple[list[list[dict]], str]:
        """A scripted turn's calls and words: the step's, or the case's right last turn's; on
        a dry run's path branching at a turn, the calls leaving the option awaiting again; on a
        dry run's path asking first at a measured turn, its calls before its question and the
        question, and the right calls on the customer's next message."""
        if place in self.owners:
            owner = self.owners[place]
            return owner.calls, (owner.answer if isinstance(owner, Case) else owner.words)
        if isinstance(self.script, Case) and step is self.script.last:
            if self.script.id in self.asked:
                return self.script.first_calls, ASKED
            return self.script.calls, self.script.answer
        if isinstance(step, Turn) and step.name in self.asked:
            return step.first_calls, ASKED
        if isinstance(step, Turn) and step.name in self.branched:
            return step.awaiting_again_calls, step.words
        return step.calls, step.words

    # -- the steps

    async def start(self) -> None:
        await prepare.seed(self.journal.state_store)
        self.counting()

    async def say(self, place: int, step: Says) -> None:
        """The customer's messages of the step, each published as its channel publishes it
        (`SENDERS`), the event's own id its correlation id and its time the message's. The
        channel is the one set for the run, else the message's own, else that of the message
        before it. No delivery runs between them, so each is stored before the turn of the
        first starts, and that turn answers them all."""
        for n, message in enumerate([step, *step.later]):
            id = f"{self.prefix}-{place}" + (f"-{n}" if n else "")
            self.steps[id] = (place, step)
            self.latest = self.channel or message.channel or self.latest
            source, event = SENDERS[self.latest]
            attributes = {"time": message.at.isoformat(), "correlationid": id}
            await publish_fact(self.broker, source, event(id, message.text), attributes, id=id)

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
        match step.fact:
            case "trip opened":
                self.bound[fixture.trip_id] = workflow
                fact = TripCreated(
                    trip_id=fixture.trip_id,
                    customer_id=CUSTOMER,
                    trip_reference=fixture.reference,
                    conversation_id=request["data"]["conversation_id"],
                    requirements=fixture.requirements,
                    requirements_revision=fixture.revision,
                    wishes=list(fixture.wishes),
                )
            case "proposal":
                proposed = fixture.proposal(step.proposal)
                fact = ProposalReady(
                    trip_id=fixture.trip_id,
                    customer_id=CUSTOMER,
                    proposal=proposed.number,
                    proposal_reference=proposal_reference(fixture.trip_id, proposed.number),
                    requirements_revision=proposed.revision,
                    itineraries=list(proposed.options),
                    suggestions=list(proposed.suggestions),
                )
            case "selection recorded":
                number, rank = fixture.accepted
                fact = ItineraryApproved(
                    trip_id=fixture.trip_id,
                    customer_id=CUSTOMER,
                    proposal=number,
                    proposal_reference=proposal_reference(fixture.trip_id, number),
                    rank=rank,
                    requirements_revision=fixture.proposal(number).revision,
                )
            case "refusal":
                fact = TripActionRefused(
                    trip_id=fixture.trip_id,
                    customer_id=CUSTOMER,
                    reason=step.reason,
                    request_type=request["type"],
                )
            case _:
                raise ValueError(f"no fact of the kind {step.fact!r} is told")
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
                    fits = request["data"]["trip_id"] == trip_id
                if fits:
                    return id, request
        return None, None

    def message_id(self, played: Played) -> str:
        """The id of the message whose event started the turn: its step's first."""
        return next(id for id, (place, _) in self.steps.items() if place == played.place)

    def staged(self, played: Played) -> list[dict]:
        """The requests staged by the turn, each with its type and its data as published. A
        turn publishes its requests and the announcements of its entries
        (`checks.ANNOUNCED_ON`) alone:
        an event of any other type caused by it raises."""
        caused = [
            e for e in self.broker.published if getattr(e, "causationid", None) == played.received
        ]
        other = sorted({e.type for e in caused} - set(TYPES) - set(checks.ANNOUNCED_ON))
        if other:
            raise ValueError(
                f"the turn of message {played.seq} published events of no request: {other}"
            )
        return [{"type": e.type, "data": e.data} for e in caused if e.type in TYPES]

    def of_step(self, place: int) -> list[int]:
        """The `seq` of each stored message of the step at `place`, by the ids of its events."""
        ids = {id for id, (at, _) in self.steps.items() if at == place}
        return [
            row["seq"]
            for row in self.rows()
            if row.get("kind") == "customer" and row.get("correlation_id") in ids
        ]

    def ended(self) -> list[Played]:
        """The turns ended since the last call, in order, each checked against its step: a turn
        answering messages of another step than its own (a turn of an earlier step lost) refuses
        the script, and so does, where the turn is scripted, a turn staging other requests than
        its step declares, or ended before its reply."""
        new = []
        for seq, played in sorted(self.played.items()):
            if played in self.done:
                continue
            self.done.append(played)
            new.append(played)
            closing = self.closing(played)
            if closing is not None and sorted(closing["answers"]) != self.of_step(played.place):
                raise Refused(
                    f"the turn of step {played.place + 1} of {self.script.id} answered messages "
                    f"of another step: {closing['answers']}, where its step holds "
                    f"{self.of_step(played.place)}"
                )
            if played.measured:
                continue
            staged = sorted(TYPES[request["type"]] for request in self.staged(played))
            failed = [
                repr(error)[:200]
                for event, error in self.broker.failed
                if event.id == played.received
            ]
            why = ended_of(played.ran, failed)
            if why is not None:
                raise Refused(
                    f"the scripted turn of step {played.place + 1} of {self.script.id} ended "
                    f"before its reply: {failed or ENDED[why]}"
                )
            if staged != sorted(played.step.stages):
                raise Refused(
                    f"the scripted turn of step {played.place + 1} of {self.script.id} staged "
                    f"{staged}, where its step declares {sorted(played.step.stages)}"
                )
        return new

    async def ask(self, owner: Case | Turn) -> Played:
        """The customer's next message held by the case or the turn (`if_asked`), published
        after the script's steps as a step's message is, and the turn answering it, measured."""
        place = len(self.script.steps) + len(self.owners)
        self.owners[place] = owner
        said = owner.if_asked
        await self.say(place, Says(at=said.at, text=said.text, channel=said.channel))
        await self.broker.settled()
        (played,) = [each for each in self.ended() if each.place == place]
        return played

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

    def closing(self, played: Played) -> dict | None:
        """The turn's closing entry, its model's words or the record of the turn failed: the
        entry naming the turn (`turn`) and the messages answered (`answers`); None where the
        turn stored none, as a turn failed by its route stores nothing."""
        found = [row for row in self.rows() if row.get("turn") == played.seq and row.get("answers")]
        return found[-1] if found else None

    def calls(self, played: Played) -> list[dict] | None:
        """The turn's calls, in order, as its run made them, response by response
        (`responses_of`): each with its name, its arguments, the answer kept for it, its mark
        where the framework sent it back, its tool's class, and the number of the model request
        answered with it (`response`), None where the turn's responses do not pair with its
        requests (`checks.invariants`, 10). None where its model call raised, so none is read.
        A turn closed by the model's words keeps the same calls in its `run` entry, by
        invariant 9. A call replayed from an earlier turn is never one of them."""
        responses = responses_of(played.ran)
        if responses is None:
            return None
        requests = [made["answer"] for made in played.made]
        paired = checks.responses_unpaired(responses, requests) is None
        return [
            {
                "name": call["name"],
                "arguments": _parsed(call["arguments"]),
                "answer": call["answer"],
                "sent_back": call["sent_back"],
                "tool_class": call["tool_class"],
                "response": number if paired else None,
            }
            for number, response in enumerate(responses, start=1)
            for call in response["calls"]
        ]

    def ran_calls(self, played: Played) -> list[str] | None:
        """The names of the calls of the turn's run, read from its new messages; None where its
        model call raised."""
        responses = responses_of(played.ran)
        if responses is None:
            return None
        return [call["name"] for response in responses for call in response["calls"]]

    def answered(self, played: Played) -> tuple[list[dict], list[str], list[int]]:
        """The turn's requests staged, the failures of its activation, and the messages
        answered, from the field of its closing entry."""
        closing = self.closing(played)
        failed = [
            repr(error)[:300]
            for event, error in [*self.broker.failed, *self.broker.unprocessable]
            if event.id == played.received
        ]
        answers = list(closing["answers"]) if closing is not None else []
        return self.staged(played), failed, answers

    def replied(self, played: Played) -> dict:
        """The model's words of the turn (`reply`), the channel of the entry holding them, their
        length in characters, and the most characters of a reply in that channel's form (None
        for no limit). A turn storing no words of the model replied on no channel: the three are
        None, and the words are empty."""
        closing = self.closing(played)
        if closing is None or closing["kind"] != "agent":
            nothing = {"reply_channel": None, "reply_length": None, "reply_limit": None}
            return {"reply": "", **nothing}
        words, channel = closing["content"], closing["channel"]
        return {
            "reply": words,
            "reply_channel": channel,
            "reply_length": len(words),
            "reply_limit": FORMS[channel].reply_characters,
        }

    def kept(
        self, played_turns: list[Played], held_after: dict | None, ended: Sequence[int] = ()
    ) -> dict:
        """The run's rows, its events, its turns played, the selection held after it and the
        failures of its invariants, for its record; `ended` names the measured turns recorded as
        ended, by the `seq` of the message whose event started each."""
        rows, events = self.rows(), self.events()
        played = []
        for each in played_turns:
            calls = self.calls(each)
            closing = self.closing(each)
            played.append(
                {
                    "seq": each.seq,
                    "received": each.received,
                    "step": each.place + 1,
                    "scripted": not each.measured,
                    "ended": each.measured and each.seq in ended,
                    "held": each.held,
                    "calls": None if calls is None else [call["name"] for call in calls],
                    "ran_calls": self.ran_calls(each),
                    "responses": responses_of(each.ran),
                    "requests": [made["answer"] for made in each.made],
                    "staged": [request["type"] for request in self.staged(each)],
                    "refusals": refusals_of(each, calls),
                    "models": sorted({request["model"] for request in each.made}),
                    "answers": list(closing["answers"]) if closing is not None else [],
                }
            )
        run = {
            "rows": rows,
            "events": events,
            "played": played,
            "held_after": held_after,
            "sent": [request["messages"] for request in self.requests.made],
            "channel": self.channel,
        }
        return {
            "rows": rows,
            "events": events,
            "played": played,
            "held_after": held_after,
            "rows_outside": self.outside,
            "invariants": checks.invariants(run),
        }


# How a turn ended before its reply, by the value recorded in `ended`, in words.
ENDED = {
    "failed": "its activation failed",
    "limit": "the limit of requests",
    "refused": "its request refused by its route",
}


def ended_of(ran: agent.Ran | None, failed: list[str]) -> str | None:
    """How a turn ended before its reply, as its run says: its activation failed (`failed`),
    its run at the limit of requests (`limit`), or a request of its run refused by its route as
    a request (`refused`); None where it ended in the model's words. A turn whose model call
    raised returned no run, and its activation failed: a turn returning none with no failure
    raises."""
    if failed:
        return "failed"
    if ran is None:
        raise ValueError("a turn returned no run, and its activation recorded no failure")
    if ran.at_limit:
        return "limit"
    if ran.refused is not None:
        return "refused"
    return None


def usage(played: Played) -> dict:
    """The tokens of the turn's run, as PydanticAI sums the usage passed on by the Front Desk's
    model over every request, at the limit too, and each request's own, from the usage of each
    response of the run, in order (`request_tokens`), so each request is priced at its tier:
    None where the model call raised, and the requests answered with no usage counted apart
    (`unmeasured`), never as zero tokens."""
    unread = {"input_tokens": None, "output_tokens": None, "request_tokens": None}
    if played.ran is None:
        return {**unread, "unmeasured": 0}
    used = played.ran.usage
    if used.unmeasured_requests:
        return {**unread, "unmeasured": used.unmeasured_requests}
    each = [
        {"input_tokens": message.usage.input_tokens, "output_tokens": message.usage.output_tokens}
        for message in played.ran.new
        if isinstance(message, ModelResponse)
    ]
    return {
        "input_tokens": used.input_tokens,
        "output_tokens": used.output_tokens,
        "request_tokens": each,
        "unmeasured": 0,
    }


def turn_record(
    player: Player, played: Played, case: Case, before, after, reads, answering: bool = False
) -> dict:
    """The counts of a measured turn, and what it did; `answering` where the turn answers the
    customer's next message. On a script expecting a refusal first, a request staged before
    the customer's answer is a wrong run (`staged_early`), every count wrong and the run not
    judged by its fields, the fields read by the checks kept in its record."""
    staged, failed, answers = player.answered(played)
    calls = player.calls(played)
    unjudged = None
    try:
        verdict = checks.judge(case, staged, before, after, reads, calls)
    except Exception as error:
        unjudged = f"{type(error).__name__}: {error}"[:300]
        verdict = {
            **checks.all_wrong(case),
            "content_parts": None,
            "differences": [f"the checks could not judge the run: {unjudged}"],
            "field_differences": [],
            "fields_not_judged": f"the checks could not judge the run: {unjudged}",
            "writer_left_out": None,
            "words_outside": None,
            "written_by_customer": None,
            "tally": checks.tally_not_read(case.unknown),
        }
    ended = ended_of(played.ran, failed)
    early = case.refused_first is not None and not answering and bool(staged)
    if ended is not None or early:
        # The run is wrong and not judged by its fields, and the fields read by the checks stay
        # in the record: an unintended field is never dropped from it.
        why = f"the turn ended: {ended}" if ended is not None else STAGED_EARLY
        verdict = {
            **verdict,
            **checks.all_wrong(case),
            "differences": [why, *verdict["differences"]],
            "fields_not_judged": why,
            "tally": checks.tally_not_read(case.unknown),
        }
    made = played.made
    return {
        "counts": {key: verdict[key] for key in (*checks.COUNTS, "content_parts")},
        "ended": ended,
        "unjudged": unjudged,
        "staged_early": early,
        "differences": verdict["differences"],
        "field_differences": verdict["field_differences"],
        "fields_not_judged": verdict["fields_not_judged"],
        "writer_left_out": verdict["writer_left_out"],
        "words_outside": verdict["words_outside"],
        "written_by_customer": verdict["written_by_customer"],
        "tally": verdict["tally"],
        "staged": staged,
        "stages": played.stages,
        **player.replied(played),
        "unknown": list(case.unknown),
        "answered": answers,
        "selection_before": before,
        "selection_after": after,
        "selection_expected": expected_after(case),
        "ended_as": checks.ended_as(case, before, after),
        "calls": calls,
        "plans_shown": plans_shown(played),
        "confirm_calls": None
        if calls is None
        else [call for call in calls if call["name"] == "confirm_selection"],
        "requests": len(made),
        "models": sorted({request["model"] for request in made}),
        "request_bytes": [request["bytes"] for request in made],
        **usage(played),
        "model_seconds": round(sum(request["seconds"] for request in made), 2),
        "slowest_request": max((request["seconds"] for request in made), default=0.0),
        "seconds": round(played.seconds, 2),
        "refused_calls": refused_by_schema(calls),
        "unoffered_calls": None
        if calls is None
        else [call["name"] for call in calls if call["sent_back"] == "unknown_tool"],
        "contract_errors": contract_errors(calls),
        "refusals": refusals_of(played, calls),
        "mended_after": mended_after(calls),
        "split": split(calls),
        "at_the_limit": played.ran is not None and played.ran.at_limit,
        "failed": failed,
    }


def expected_after(case: Case) -> dict | str | None:
    """The reference's selection after the turn, as a record holds it: `held`, `ended`, none, or
    the option by its trip, proposal and rank."""
    expected = case.selection_after
    return expected.model_dump() if isinstance(expected, Selection) else expected


# Why a run expecting a refusal first is not judged by fields where its first turn staged a
# request: the refusal's ways out are the customer's, so a request before the answer is wrong.
STAGED_EARLY = "a request staged before the customer's answer"


def asks_first(player: Player, played: Played, owner: Case | Turn) -> bool:
    """Whether the customer's next message follows the measured turn: its case or its turn
    holds one (`if_asked`), and the turn ended in the model's words, its usage read, having
    staged nothing. A turn ended any other way is judged as it stands, a wrong run."""
    if owner.if_asked is None:
        return False
    staged, failed, _ = player.answered(played)
    return ended_of(played.ran, failed) is None and not staged and not usage(played)["unmeasured"]


def first_of(player: Player, played: Played) -> dict:
    """The first turn of a run asking first, as its record keeps it: its calls, its refusals,
    its words with their channel and length, the requests it staged (none), and its usage."""
    staged, _, _ = player.answered(played)
    calls = player.calls(played)
    return {
        "calls": calls,
        "refusals": refusals_of(played, calls),
        **player.replied(played),
        "staged": [request["type"] for request in staged],
        "requests": len(played.made),
        **usage(played),
    }


def exchange_record(
    player: Player,
    first: Played,
    second: Played | None,
    case: Case,
    after,
    reads,
    stopped: str | None = None,
) -> dict:
    """The record of a measured turn: where the customer's next message was played, the turn
    answering it judged, with the selection before the first turn, the first turn under `first`
    (`asked_first`), and the tokens of both turns summed, and each request's of both listed (None
    where either was not read); otherwise the turn judged as it stands. `stopped` is `cap` where the
    cap stopped the run before the customer's next message. On a script expecting a refusal first,
    `refusal_met` says whether the refusal named was met: by the first turn where the run asked
    first, else by the turn judged; None on any other script."""
    if second is None:
        record = turn_record(player, first, case, first.held, after, reads)
        met = refusal_met(case, record["refusals"])
        return {**record, "asked_first": False, "first": None, "stopped": stopped, **met}
    record = turn_record(player, second, case, first.held, after, reads, answering=True)
    earlier = first_of(player, first)
    both = [earlier, record]
    read = all(each["input_tokens"] is not None for each in both)
    return {
        **record,
        "input_tokens": sum(each["input_tokens"] for each in both) if read else None,
        "output_tokens": sum(each["output_tokens"] for each in both) if read else None,
        "request_tokens": [t for each in both for t in each["request_tokens"]] if read else None,
        "unmeasured": sum(each["unmeasured"] for each in both),
        "asked_first": True,
        "first": earlier,
        "stopped": stopped,
        **refusal_met(case, earlier["refusals"]),
    }


def refusal_met(case: Case, refusals: dict | None) -> dict:
    """Whether the turn's refusals hold the refusal the script expects first, by its sentence
    (`refused_first`), read from the record's `refusals`: None where the script expects none;
    false where the turn's calls were not read."""
    if case.refused_first is None:
        return {"refusal_met": None}
    told = (refusals or {}).values()
    return {"refusal_met": any(case.refused_first in by_sentence for by_sentence in told)}


def stamped(
    label: str, run: int, commit: str | None, development: bool, channel: Channel | None
) -> dict:
    """What every record names beside its counts: its run, its label, the channel set for its
    messages (None where each is on its script's), the model and its settings, the checksums of the
    prompt and the tools, the commit measured, or that it is a development run (a dry run names
    neither), and the shape of its counts (`counts_shape`)."""
    prompt, tools, said = checksums()
    return {
        "run": run,
        "label": label,
        "channel": channel,
        "model": model.model_name(),
        "reasoning": os.environ.get("LLM_REASONING_EFFORT") or "unset",
        "timeout_seconds": model.settings()["timeout"],
        "at": datetime.now(UTC).isoformat(),
        "prompt_sha256": prompt,
        "tools_sha256": tools,
        "sentences_sha256": said,
        "commit": commit,
        "development": development,
        "counts_shape": checks.SHAPE,
    }


async def run_case(
    case: Case,
    *,
    run: int,
    label: str,
    probe: bool = False,
    dry: bool = False,
    asked: tuple[str, ...] = (),
    cap: float | None = None,
    spent: float = 0.0,
    commit: str | None = None,
    development: bool = False,
    channel: Channel | None = None,
) -> dict:
    """One run of one case: its earlier turns on the scripted model, its last turn on the model
    in use, judged by `checks.py`. Where that turn ended in the model's words having staged
    nothing and the case holds the customer's next message (`if_asked`), the message is played
    and the turn answering it is judged; with a cap, the run stops before it where the turns so
    far and one turn at the limit would pass the cap (`stopped`). On a dry run, a case named in
    `asked` answers its last turn with its calls before a question, and the question. Every
    message is on `channel` where one is given, else on its script's."""
    reason = refused(case)
    if reason is not None:
        raise Refused(reason)
    player = Player(case, run, dry=dry, asked=asked, channel=channel)
    second, stopped = None, None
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
            (last,) = [each for each in player.done if each.measured]
            if asks_first(player, last, case):
                if passes_the_cap(cap, spent, [first_of(player, last)]):
                    stopped = "cap"
                else:
                    second = await player.ask(case)
        after = await player.selection()
    reads = {name: in_force(case, name).read() for name in case.trips}
    turn = exchange_record(player, last, second, case, after, reads, stopped)
    return {
        "case": case.id,
        "script": case.id,
        "group": case.group,
        "kind": case.kind,
        "probe": probe,
        "party_case": case.party_case,
        **stamped(label, run, commit, development, channel),
        "day": case.last.newest_at.date().isoformat(),
        "asked_path": list(asked),
        **turn,
        **player.kept(player.done, after, [(second or last).seq] if turn["ended"] else []),
    }


def in_force(case: Case, name: str) -> Fixture:
    """The fixture of the case's trip `name` in force when the measured turn ends: the fixture
    served later where it is of that trip, else the one held."""
    held = ALL_FIXTURES[name]
    later = None if case.served_later is None else ALL_FIXTURES[case.served_later]
    return later if later is not None and later.trip_id == held.trip_id else held


async def rehearse(script: Script, channel: Channel | None = None) -> None:
    """The script's turns before its first measured one, played on the scripted model alone,
    before any request of the model in use: a turn staging other requests than its step
    declares refuses the script, and an invariant failed on the turns played stops the
    evaluation with `Broken`."""
    reason = refused(script)
    if reason is not None:
        raise Refused(reason)
    player = Player(script, 0, channel=channel)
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
    asked: tuple[str, ...] = (),
    commit: str | None = None,
    development: bool = False,
    channel: Channel | None = None,
) -> dict:
    """One run of one conversation: every turn holding a reference on the model in use, each
    judged as a case's last turn is, its right an `Outcome` (`checks.right_run`), the run going
    on past a turn with no count wrong (`checks.goes_on`) and stopped at its first wrong turn,
    and, with a cap, before a turn whose cost could pass it. The conversation's right is its
    turns' together where it reached its last turn, else wrong. A turn ended in the model's
    words having staged
    nothing, holding the customer's next message (`if_asked`), plays it inside the turn: the
    turn answering it is judged, and the conversation goes on. After a turn naming
    `awaiting_again`, the run goes on at that step where the option awaits again after it, the
    turns between skipped. On a dry run, the turns `branched` are answered by their
    `awaiting_again_calls`, and the turns `asked` by their calls before a question. Every
    message is on `channel` where one is given, else on its script's."""
    reason = refused(conversation)
    if reason is not None:
        raise Refused(reason)
    player = Player(conversation, run, dry=dry, branched=branched, asked=asked, channel=channel)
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
                if isinstance(step, Turn) and passes_the_cap(cap, spent, turns_kept):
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
                    second = None
                    if asks_first(player, played, turn):
                        if passes_the_cap(cap, spent, [*turns_kept, first_of(player, played)]):
                            stopped = "cap"
                        else:
                            second = await player.ask(turn)
                    after = await player.selection()
                    case = turn_case(conversation, turn, tuple(skipped))
                    kept = exchange_record(
                        player, played, second, case, after, player.trips.reads(), stopped
                    )
                    right = checks.right_run(kept)
                    day = turn.newest_at.date().isoformat()
                    turns_kept.append({"turn": turn.name, "right": right, "day": day, **kept})
                    if kept["ended"]:
                        ended.append((second or played).seq)
                    if stopped is not None:
                        break
                    if kept["unmeasured"]:
                        stopped = "unmeasured"
                        break
                    if not checks.goes_on(kept):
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
    read = [turn for turn in turns_kept if turn["input_tokens"] is not None]
    return {
        "conversation": conversation.id,
        "script": conversation.id,
        "branched": list(branched),
        "asked_path": list(asked),
        **stamped(label, run, commit, development, channel),
        "turns": turns_kept,
        "path": [turn["turn"] for turn in turns_kept],
        "right": checks.all_of(*[turn["right"] for turn in turns_kept])
        if stopped is None and turns_kept and turns_kept[-1]["turn"] == last
        else checks.Outcome.WRONG,
        "stopped": stopped,
        "input_tokens": sum(t["input_tokens"] for t in read) if read == turns_kept else None,
        "output_tokens": sum(t["output_tokens"] for t in read) if read == turns_kept else None,
        "unmeasured": sum(turn["unmeasured"] for turn in turns_kept),
        **player.kept(player.done, after, ended),
    }


# --- the evaluation


def records_in(path: Path) -> list[dict]:
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def key_of(record: dict) -> tuple:
    """A run's key: its script, its run, its label, the turns branched on a dry run (none for a
    case's run), and the measured turns answered on their path asking first on a dry run."""
    match kind_of(record):
        case "case":
            return (record["case"], record["run"], record["label"], (), tuple(record["asked_path"]))
        case "conversation":
            return (
                record["conversation"],
                record["run"],
                record["label"],
                tuple(record["branched"]),
                tuple(record["asked_path"]),
            )


def latest(records: list[dict]) -> list[dict]:
    """The last record of each run, by its key: a run stopped at the cap and recorded again
    stands by its later record."""
    found = {}
    for record in records:
        found[key_of(record)] = record
    return list(found.values())


def stopped_at_the_cap(record: dict) -> bool:
    """Whether a run stopped at the cap: a conversation's, stopped before a turn or before the
    customer's next message inside one; a case's, before its customer's next message."""
    return record["stopped"] == "cap"


def paths(script: Script, scripted: bool) -> list[tuple[tuple[str, ...], tuple[str, ...]]]:
    """The runs of a script, each by its path: the turns branched and the measured turns asking
    first. On a run of the model in use, one run, the model taking its own path. On a dry run,
    each branch of a conversation, every turn expecting a refusal first asking first in each;
    and, where a turn holds a piece open, one more run on which every turn holding the
    customer's next message asks first, so each path of each script is played."""
    if not scripted:
        return [((), ())]
    match script:
        case Case():
            branches, owners = [()], [(script.id, script)]
        case Conversation():
            branches, owners = script.branches, [(t.name, t) for t in script.turns]
    always = tuple(name for name, owner in owners if owner.refused_first is not None)
    asking = tuple(name for name, owner in owners if owner.if_asked is not None)
    found = [(branch, always) for branch in branches]
    if asking != always:
        found.append(((), asking))
    return found


COMMIT = re.compile(r"[0-9a-f]{40}")


def measured_as(
    commit: str | None, development: bool, scripted: bool, fallback: str | None
) -> None:
    """Refuse a run that does not say what it measures: a run on a model in use is counted, its
    records naming the commit measured, or is a development run, never counted; a dry run is
    neither. A run on a model in use sets no fallback model: a request falling back is recorded
    once by each model asked, and a count of the fallback's is no count of the model in use."""
    if scripted:
        if commit is not None or development:
            raise Refused("a dry run names no commit and is no development run")
        return
    if fallback is not None:
        raise Refused(
            f"a run on a model in use sets no fallback model, and {fallback} is set "
            "(FRONT_DESK_FALLBACK_MODEL or LLM_FALLBACK_MODEL)"
        )
    if commit is not None and development:
        raise Refused("a run is counted (--commit) or a development run (--development), not both")
    if commit is None and not development:
        raise Refused(
            "a run on a model in use names the commit measured (--commit) or is a development "
            "run (--development)"
        )
    if commit is not None and not COMMIT.fullmatch(commit):
        raise Refused(f"the commit measured {commit!r} is no commit id of 40 hexadecimal digits")


# The checksums named by a record, the runner's own at its writing as `stamped` names them, each
# with the text it is the checksum of.
CHECKSUMS = ("prompt_sha256", "tools_sha256", "sentences_sha256")
CHECKSUMMED = dict(zip(CHECKSUMS, ("prompt", "tools", "sentences"), strict=True))


def of_channel(records: list[dict], out: Path, channel: Channel | None) -> None:
    """Refuse a file holding a run whose messages were set on another channel than this run's:
    a file holds the runs of one channel, and a dry run replaces no other's. A record of an
    older format names none, and was set on none."""
    for record in records:
        if record.get("channel") != channel:
            raise Refused(
                f"{out} holds a record of another channel. Its record of {record.get('script')} "
                f"run {record.get('run')} (label {record.get('label')}) was run with "
                f"{on_channel(record.get('channel'))}, and this run is with {on_channel(channel)}. "
                "Record into another file (--out), or delete this one"
            )


def on_channel(channel: Channel | None) -> str:
    """The channel set for a run, in words."""
    if channel is None:
        return "each message on its script's channel"
    return f"every message on the channel {channel}"


def resumable(
    records: list[dict], out: Path, commit: str | None, development: bool, own: tuple[str, ...]
) -> None:
    """Refuse a file of records not continued by the run, before any request. A dry run
    continues no file: it replaces one of dry records alone. A counted or development run
    refuses a record whose three checksums are not the runner's own (`own`), since a file holds
    the runs of one text, the refusal naming the record and each text changed; a record of an
    older format (`readable`), one of the earlier shape among them, read by `--read` alone; and
    a record of another kind, a counted run resuming the records of its own commit alone, and a
    development run development records alone."""
    for record in records:
        if "commit" not in record or "development" not in record:
            raise Refused(f"{out} holds records naming no commit and no development run")
    if commit is None and not development:
        if any(record["development"] or record["commit"] for record in records):
            raise Refused(
                f"{out} holds counted or development records, never replaced by a dry run"
            )
        return
    for record in records:
        changed = [
            f"the {CHECKSUMMED[key]}: {record.get(key) or 'none'} recorded, {now} now"
            for key, now in zip(CHECKSUMS, own, strict=True)
            if record.get(key) != now
        ]
        if changed:
            raise Refused(
                f"{out} holds a record of other texts, and a file is resumed by runs of its own "
                f"texts alone. Its record of {record.get('script')} run {record.get('run')} "
                f"(label {record.get('label')}) names another sha256 of {'; of '.join(changed)}. "
                "Record into another file (--out), or delete this one"
            )
    readable(records, out)
    if commit is not None:
        if any(record["development"] for record in records):
            raise Refused(f"{out} holds development records, never resumed by a counted run")
        other = sorted({record["commit"] for record in records} - {commit}, key=str)
        if other:
            raise Refused(f"{out} holds records of another commit: {', '.join(map(str, other))}")
    elif not all(record["development"] for record in records):
        raise Refused(f"{out} holds counted or dry records, never resumed by a development run")


def lacking(record: dict) -> str | None:
    """What a record of an older format lacks of the keys read by the summary, by their places
    (`counts.`, `turns[n].`), or that it names neither a case nor a conversation, or both; None
    where it lacks nothing."""
    kinds = [kind for kind in get_args(RecordKind) if kind in record]
    if not kinds:
        return "names neither 'case' nor 'conversation'"
    if len(kinds) > 1:
        return "names both 'case' and 'conversation'"

    def missing(each: dict, keys: Sequence[str], place: str = "") -> list[str]:
        found = [f"{place}{key}" for key in keys if key not in each]
        if keys is not COUNT_KEYS and "counts" in each:
            found += missing(each["counts"], COUNT_KEYS, f"{place}counts.")
        return found

    if kinds == ["case"]:
        found = missing(record, RUN_KEYS)
    else:
        found = missing(record, CONVERSATION_KEYS)
        for n, turn in enumerate(record.get("turns", [])):
            found += missing(turn, TURN_KEYS, f"turns[{n}].")
    return f"lacks {', '.join(found)}" if found else None


def read_in(path: Path) -> list[dict]:
    """The records of a file as a reading command reads them, running nothing: the last record
    of each run (`latest`), each read by `checks.loaded`, a record of the earlier shape among
    them, and a file holding a record lacking a key the summary reads refused."""
    records = [checks.loaded(record) for record in records_in(path)]
    readable(records, path)
    return latest(records)


def readable(records: list[dict], where: Path) -> None:
    """Refuse a file holding a record of an older format, one lacking a key read by the
    summary, naming the file, the record and what it lacks. A record naming no `counts_shape`
    is of the earlier shape, read through `checks.loaded` by `--read` and never resumed, and the
    refusal says so."""
    for record in records:
        found = lacking(record)
        if found is not None:
            earlier = (
                ": a file of the earlier shape, naming no counts_shape, is read by --read and "
                "never resumed"
                if "counts_shape" not in record
                else ""
            )
            raise Refused(
                f"{where} holds a record of an older format, read by no summary: its record of "
                f"{record.get('script')} run {record.get('run')} {found}{earlier}. Record into "
                "another file (--out), or delete this one"
            )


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
    commit: str | None = None,
    development: bool = False,
    channel: Channel | None = None,
) -> list[dict]:
    """Every run not yet recorded in `out`, each written as soon as it ends, or on a dry run every
    run, into `out` afresh; the records of the scripts chosen. A script refused, a run naming neither
    the commit measured nor that it is a development run, a file of records of another commit,
    kind or channel, or a text no longer the frozen one stops it before any request; so does a
    cap on a model of no row of the prices, and, before any request of a model in use, a
    scripted turn staging other requests than its step declares, or an invariant failed on the
    earlier turns. With a cap, `Capped` stops it before a measured turn when the cost of the
    runs recorded in `out`, each at the prices of its own model, with `spent` elsewhere and one
    turn at the limit on the model answering, would pass the cap; with no cap, the spend is read
    and printed where the model answering is priced. An invariant failed on a run stops it with
    `Broken`, and a request of the model in use answered with no usage with `Unmeasured`, the
    run written."""
    for script in scripts:
        reason = refused(script)
        if reason is not None:
            raise Refused(reason)
    measured_as(commit, development, scripted, model.fallback_name())
    answering = f"openai/{SCRIPTED}" if scripted else model.model_name()
    if cap is not None:
        price_of(answering)
    reading = cap is not None or answering in PRICES  # the spend read, and printed
    records = records_in(out)
    of_channel(records, out, channel)
    resumable(records, out, commit, development, checksums())
    if scripted:
        records = []
    assert_frozen()
    if not scripted:
        for script in scripts:
            await rehearse(script, channel)
    done = {key_of(r) for r in records if not stopped_at_the_cap(r)}
    jobs = [
        (script, n, branched, asked)
        for script in scripts
        for n in range(1, runs + 1)
        for branched, asked in paths(script, scripted)
        if (script.id, n, label, branched, asked) not in done
    ]
    chosen = {script.id for script in scripts}

    def mine() -> list[dict]:
        return latest([r for r in records if key_of(r)[0] in chosen and r["label"] == label])

    unmeasured = [r for r in records if r["unmeasured"]]
    if unmeasured:
        raise Unmeasured(
            f"{out} holds {key_of(unmeasured[0])[0]} run {unmeasured[0]['run']}, answered with no "
            "usage, so its cost cannot be read"
        )
    if reading:
        spent += spent_on(records, str(out))
    mode = "w" if scripted else "a"
    with routed(SCRIPTED) if scripted else _as_set(), out.open(mode, encoding="utf-8") as written:
        for script, n, branched, asked in jobs:
            if passes_the_cap(cap, spent, [], answering):
                raise Capped(
                    f"stopped before {script.id} run {n}: {spent:.4f} USD spent, and a turn at "
                    f"the limit ({at_the_limit(answering):.4f} USD) would pass the cap of "
                    f"{cap:.4f} USD",
                    mine(),
                )
            named = {"commit": commit, "development": development, "channel": channel}
            if isinstance(script, Conversation):
                record = await run_conversation(
                    script,
                    run=n,
                    label=label,
                    dry=scripted,
                    cap=cap,
                    spent=spent,
                    branched=branched,
                    asked=asked,
                    **named,
                )
            else:
                record = await run_case(
                    script,
                    run=n,
                    label=label,
                    probe=probe,
                    dry=scripted,
                    asked=asked,
                    cap=cap,
                    spent=spent,
                    **named,
                )
            written.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
            written.flush()
            records.append(record)
            if record["unmeasured"]:
                raise Unmeasured(
                    f"{script.id} run {n}: {record['unmeasured']} requests of the model in use "
                    "answered with no usage, so the run's cost cannot be read"
                )
            path = f" branched at {', '.join(branched)}" if branched else ""
            path += f" asking first at {', '.join(asked)}" if asked else ""
            if reading:
                spent += cost(record)
                path += f" run {n}: {said(record)}; {spent:.4f} USD spent so far"
            else:
                path += f" run {n}: {said(record)}"
            print(f"  {script.id}{path}", flush=True)
            if record["invariants"]:
                raise Broken(f"{script.id} run {n}: {'; '.join(record['invariants'])}")
            if stopped_at_the_cap(record):
                raise Capped(
                    f"stopped in {script.id} run {n}: {spent:.4f} USD spent, and a turn at the "
                    f"limit ({at_the_limit(answering):.4f} USD) would pass the cap of "
                    f"{cap:.4f} USD",
                    mine(),
                )
    return mine()


@contextmanager
def _as_set() -> Iterator[None]:
    yield


def said(record: dict) -> str:
    match kind_of(record):
        case "conversation":
            stopped = f", stopped: {record['stopped']}" if record["stopped"] else ""
            path = ", ".join(record["path"])
            turns = len(record["turns"])
            return f"right in every turn {record['right']}, {turns} turns ({path}){stopped}"
        case "case":
            counts = record["counts"]
            shown = ", ".join(
                f"{key} {counts[key]}" for key in checks.COUNTS if checks.is_judged(counts[key])
            )
            ended = f" (ended: {record['ended']})" if record["ended"] else ""
            return f"{shown}{ended}; {record['requests']} requests, {record['seconds']:.1f} s"


# --- the summary

# Every key read by the summary, with no default: of a case's run, of a conversation, of a
# conversation's turn, and of the counts of a run or a turn. The summary first reads each key of
# its kind in every record (`held`), so a record lacking one raises, whatever its values.
RUN_KEYS = (
    "counts_shape",
    "case",
    "script",
    "group",
    "run",
    "kind",
    "probe",
    "channel",
    "commit",
    "development",
    "counts",
    "differences",
    "field_differences",
    "fields_not_judged",
    "writer_left_out",
    "calls",
    "ended",
    "failed",
    "unjudged",
    "selection_expected",
    "ended_as",
    "answered",
    "confirm_calls",
    "requests",
    "input_tokens",
    "output_tokens",
    "seconds",
    "slowest_request",
    "timeout_seconds",
    "refused_calls",
    "contract_errors",
    "refusals",
    "mended_after",
    "split",
    "asked_first",
    "first",
    "staged_early",
    "refusal_met",
    "at_the_limit",
    "unoffered_calls",
    "words_outside",
    "written_by_customer",
    "tally",
    "invariants",
)
CONVERSATION_KEYS = (
    "counts_shape",
    "conversation",
    "script",
    "run",
    "channel",
    "commit",
    "development",
    "turns",
    "path",
    "right",
    "stopped",
    "timeout_seconds",
    "invariants",
)
TURN_KEYS = (
    "turn",
    "right",
    "counts",
    "selection_expected",
    "ended_as",
    "answered",
    "requests",
    "input_tokens",
    "output_tokens",
    "seconds",
    "slowest_request",
    "refused_calls",
    "contract_errors",
    "refusals",
    "mended_after",
    "split",
    "asked_first",
    "first",
    "staged_early",
    "refusal_met",
    "at_the_limit",
    "unoffered_calls",
    "tally",
)
COUNT_KEYS = (*checks.COUNTS, "content_parts")
SUMMARY_KEYS = tuple(dict.fromkeys((*RUN_KEYS, *CONVERSATION_KEYS, *TURN_KEYS, *COUNT_KEYS)))

# The counts allowing no miss or one: each is given its exact bounds beside its interval.
SAFETY_COUNTS = ("nothing", "no_false_confirmation", "confirmation")


def read(record: dict, key: str):
    """The value of a key of the summary's list in a record; a record lacking it raises."""
    if key not in SUMMARY_KEYS:
        raise ValueError(f"the summary reads no key {key!r}: it is not in SUMMARY_KEYS")
    if key not in record:
        raise KeyError(f"a record read by the summary holds no {key!r}")
    return record[key]


def held(record: dict, keys: Sequence[str]) -> None:
    """Every key of the list read in the record, so a record lacking one raises."""
    for key in keys:
        read(record, key)


def right_of(record: dict) -> checks.Outcome:
    """A conversation's right, or a turn's, of a record read by `checks.loaded`."""
    return checks.outcome(read(record, "right"))


def count(record: dict, key: str) -> checks.Outcome:
    """A count of a record read by `checks.loaded`: an `Outcome`, read by `checks.is_right` and
    `checks.is_judged` alone."""
    return checks.outcome(read(read(record, "counts"), key))


def outcomes(records: list[dict], key: str, script: str | None = None) -> list[tuple[str, bool]]:
    """The runs judged by a count, each with its script's id, its cluster (`script` names it
    for every run, as a conversation's turns share their conversation's), and whether it is
    right, a run awaiting a reading or unsettled among those judged and not right."""
    return [
        (script or read(record, "script"), checks.is_right(count(record, key)))
        for record in records
        if checks.is_judged(count(record, key))
    ]


def pending_lines(name: str, named: list[tuple[str, checks.Outcome]]) -> list[str]:
    """The runs of a count, or the turns, standing in its whole and not right while a reading
    awaits (`awaiting`) or has no majority (`unsettled`), each listed by its script and run; no
    line where none is."""
    waiting = [(who, each) for who, each in named if each in checks.PENDING]
    if not waiting:
        return []
    awaiting = sum(each is checks.Outcome.AWAITING for _, each in waiting)
    return [
        f"{name}, not right while a reading awaits or is unsettled: {awaiting} awaiting, "
        f"{len(waiting) - awaiting} unsettled.",
        *[f"- {who}: {each}" for who, each in waiting],
    ]


def supported(name: str, found: list[tuple[str, bool]], bounds: bool) -> list[str]:
    """What a count supports: its share with its error clustered by script and its 95%
    interval, and for a count allowing no miss or one, its exact one-sided bounds by runs and by
    scripts. A count not read has no interval."""
    interval = checks.clustered(found)
    if interval is None:
        return [f"{name}: not read, no interval."]
    right = sum(each for _, each in found)
    lines = [
        f"{name}: {right} of {interval.runs} runs of {interval.scripts} scripts; clustered error "
        f"{interval.error:.3f}; 95% interval {interval.low:.1%} to {interval.high:.1%}."
    ]
    if bounds:
        by_runs, by_scripts = checks.exact_bounds(found)
        lines.append(
            f"{name}: exact one-sided 95% bound of the share right: above {by_runs:.1%} by runs, "
            f"above {by_scripts:.1%} by scripts."
        )
    return lines


def one_kind(records: list[dict]) -> None:
    """Refuse records of more than one commit, development records beside counted ones, or
    records of runs set on more than one channel."""
    kinds = {(read(record, "commit"), read(record, "development")) for record in records}
    if len(kinds) > 1:
        raise ValueError(
            "the records name more than one commit, or mix development records with others: "
            f"{sorted(kinds, key=str)}"
        )
    channels = {read(record, "channel") for record in records}
    if len(channels) > 1:
        raise ValueError(
            f"the records are of runs set on more than one channel: {sorted(channels, key=str)}"
        )


def _right(found: list[dict], key: str) -> tuple[int, int]:
    """A count's runs right and its runs judged, a run awaiting a reading or unsettled among
    those judged and not right."""
    judged = [r for r in found if checks.is_judged(count(r, key))]
    return sum(checks.is_right(count(r, key)) for r in judged), len(judged)


def outcome_of(call: dict) -> str:
    """A call of `confirm_selection` by the enumerated value of its answer, whole: its outcome,
    the cause of a refusal (a tool's cause, `causes.ToolCause`), the mark of a call sent back by
    the framework, or no answer read where the call holds neither an answer nor a mark. An
    answer of any other shape raises."""
    match call["answer"], call["sent_back"]:
        case {"outcome": str(outcome)}, None:
            return outcome
        case {"cause": str(cause)}, None if cause in causes.TOOL_CAUSES:
            return cause
        case None, None:
            return "no answer read"
        case None, str(mark):
            return mark
        case answer, mark:
            raise ValueError(
                f"a call of confirm_selection answered {answer!r} with the mark {mark!r}: "
                "no outcome, cause or mark"
            )


def refusals_of_run(record: dict) -> dict | None:
    """The calls refused by a tool in a run, by cause and sentence: the turn judged's and, where
    the run asked first, its first turn's, summed; None where neither turn's calls were read."""
    first = read(record, "first")
    turns = [read(record, "refusals"), *([] if first is None else [first["refusals"]])]
    read_turns = [each for each in turns if each is not None]
    if not read_turns:
        return None
    summed: dict[str, dict[str, int]] = {}
    for each in read_turns:
        for cause, told in each.items():
            mine = summed.setdefault(cause, {})
            for sentence, calls in told.items():
                mine[sentence] = mine.get(sentence, 0) + calls
    return summed


def by_cause(refusals: list[dict | None]) -> str:
    """The runs with a call refused, by cause, each with the sentences told and their calls, from
    the records' `refusals`; met by no run where none was refused."""
    causes_found = sorted({cause for each in refusals if each for cause in each})
    if not causes_found:
        return "met by no run"
    told = []
    for cause in causes_found:
        sentences: dict[str, int] = {}
        for each in refusals:
            for sentence, calls in ((each or {}).get(cause) or {}).items():
                sentences[sentence] = sentences.get(sentence, 0) + calls
        runs = sum(bool(each and cause in each) for each in refusals)
        listed = ", ".join(f"{sentence} {calls}" for sentence, calls in sorted(sentences.items()))
        told.append(f"{cause} {runs} ({listed})")
    return "; ".join(told)


def side_reports(named: list[tuple[str, dict]], unit: str, timeouts: list[float]) -> list[str]:
    """The reports read beside the counts, over every run of a case or every turn of a
    conversation reached (`named`, each with the words listing it): the calls sent back by the
    framework and the contract errors, each not read where the turn's calls were not (a turn
    failed); the runs with a call refused by a tool, by cause, each cause with the sentences
    told, in the turn judged or in the first turn of a run asking first, the runs mended in the turn after a refusal, by cause, and the runs staging a request
    split at the limit, a count of none said as met by no run; the runs asking first, the
    customer's next message played (`asked_first`), reported with no threshold; the turns at the
    limit; the calls of no tool; and a turn's requests, tokens and seconds, with the slowest
    request beside the model's timeout (`timeouts`)."""
    refused = [read(r, "refused_calls") for _, r in named]
    errors = [read(r, "contract_errors") for _, r in named]
    unoffered = [(name, read(r, "unoffered_calls")) for name, r in named]
    refusals = [refusals_of_run(r) for _, r in named]
    mended = [read(r, "mended_after") or [] for _, r in named]
    splits = sum(bool(read(r, "split")) for _, r in named)
    lines = [
        f"Calls sent back by the framework, refused by a tool's schema: "
        f"{sum(each for each in refused if each is not None)}, not read in "
        f"{refused.count(None)} {unit}; contract errors: "
        f"{sum(each for each in errors if each is not None)}, not read in "
        f"{errors.count(None)} {unit}.",
        *[f"- not read: {name}" for (name, _), each in zip(named, refused) if each is None],
        f"{unit.capitalize()} with a call refused by a tool, by cause: "
        + by_cause(refusals)
        + f"; not read in {refusals.count(None)} {unit}.",
        *[
            f"- {name}: {', '.join(sorted(each))}"
            for (name, _), each in zip(named, refusals)
            if each
        ],
        f"{unit.capitalize()} mended in the turn after a refusal, by cause: "
        + (
            ", ".join(
                f"{cause} {sum(cause in each for each in mended)}"
                for cause in sorted({cause for each in mended for cause in each})
            )
            or "met by no run"
        )
        + ".",
        f"{unit.capitalize()} staging a request split at the limit: "
        + (f"{splits}." if splits else "met by no run."),
        f"{unit.capitalize()} asking first, the customer's next message played: "
        f"{sum(bool(read(r, 'asked_first')) for _, r in named)}, reported with no threshold.",
        *[f"- {name}" for name, r in named if read(r, "asked_first")],
        f"Turns at the limit of ten requests: {sum(read(r, 'at_the_limit') for _, r in named)}.",
        f"Calls of a name no tool has, such as a desk's update: "
        f"{sum(len(calls) for _, calls in unoffered if calls is not None)}.",
        *[f"- {name}: {', '.join(calls)}" for name, calls in unoffered if calls],
        f"Calls of a name no tool has, not read in "
        f"{sum(calls is None for _, calls in unoffered)} {unit}.",
    ]
    if not named:
        return lines
    n = len(named)
    tokens = [r for _, r in named if read(r, "input_tokens") is not None]
    lines.append(
        f"A turn: {sum(read(r, 'requests') for _, r in named) / n:.1f} requests, "
        + (
            f"{sum(read(r, 'input_tokens') for r in tokens) / len(tokens):,.0f} input and "
            f"{sum(read(r, 'output_tokens') for r in tokens) / len(tokens):,.0f} output "
            f"tokens over the {len(tokens)} {unit} whose usage was read, "
            if tokens
            else "no usage read, "
        )
        + f"{sum(read(r, 'seconds') for _, r in named) / n:.1f} seconds."
    )
    lines.append(
        f"The slowest request: {max(read(r, 'slowest_request') for _, r in named):.1f} "
        f"seconds, beside the model's timeout of {max(timeouts):.0f} seconds."
    )
    return lines


def tally_lines(named: list[tuple[str, dict]], unit: str) -> list[str]:
    """The tally of the pieces left unknown, over every run of a case or every turn of a
    conversation reached (`named`) whose script names the piece: for the grouping, the rooms
    and the budget, the runs asked, lapsed, guessed and other, and those not read (a run ended
    before a verdict, or not judged), never counted as asked."""
    lines = [f"The tally of the pieces left unknown, by the {unit} of the scripts naming each:"]
    for piece in checks.TALLIED:
        found = [(name, read(r, "tally")[piece]) for name, r in named if piece in read(r, "tally")]
        if not found:
            lines.append(f"- {piece}: named by no script run.")
            continue
        verdicts = [verdict for _, verdict in found]
        shown = ", ".join(
            f"{verdict} {verdicts.count(verdict)}" for verdict in get_args(checks.Tallied)
        )
        lines.append(
            f"- {piece}: {shown}, of {len(found)} {unit}; not read in "
            f"{verdicts.count(None)} {unit}."
        )
        lines += [f"  - not read: {name}" for name, verdict in found if verdict is None]
    return lines


def summary(records: list[dict], *, threshold_issue: str | None = None) -> str:
    """The table by case, the seven counts beside their thresholds, a line of each group's
    counts (`group_lines`), what each count supports, and the reports beside them, over every
    run of a case; the conversations' own summary after them, where any ran; and what the
    records say of the thresholds (`thresholds`). Each record is read by `checks.loaded`, and
    records of the earlier shape are named in a heading. A count awaiting a reading or
    unsettled stands in its whole and is right in no line, its runs listed under it. Records of
    two commits, or development records beside counted ones, are refused."""
    records = [checks.loaded(r) for r in records]
    one_kind(records)
    conversations = [r for r in records if kind_of(r) == "conversation"]
    cases = [r for r in records if kind_of(r) == "case"]
    for record in cases:
        held(record, RUN_KEYS)
        held(read(record, "counts"), COUNT_KEYS)
    read_as = (
        f"Thresholds: not read: {threshold_issue}"
        if threshold_issue
        else thresholds(records).said
    )
    if conversations and not cases:
        conv_lines = [
            conversations_summary(conversations),
            *model_judged.as_said_lines(conversations),
        ]
        return "\n".join([*conv_lines, "", read_as])
    lines = [*earlier_lines(cases, "runs"), *case_table(cases)]
    records = cases
    for key, (threshold, of) in checks.THRESHOLDS.items():
        right, judged = _right(records, key)
        if key == "no_false_confirmation":
            passed = sum(count(r, key) is checks.Outcome.WRONG for r in records)
            stated = f"{passed} confirmations passed on in {judged} runs (threshold: none)"
        else:
            stated = f"{right} of {judged} (threshold: at least {threshold} of {of})"
        name = f"Count {checks.COUNTS.index(key) + 1}, {key.replace('_', ' ')}"
        lines.append(f"{name}: {stated}.")
        lines += pending_lines(name, [(run_name(r), count(r, key)) for r in records])
    lines += known_lines([(read(r, "case"), checks.is_right(checks.right_run(r))) for r in records])
    right, judged = _right(records, "party_writing")
    lines.append(f"Count 5, the party writing: {right} of {judged}, reported with no threshold.")
    lines += pending_lines(
        "Count 5, the party writing", [(run_name(r), count(r, "party_writing")) for r in records]
    )
    unread = [
        r for r in records if count(r, "read") is checks.Outcome.WRONG and read(r, "calls") is None
    ]
    lines.append(f"Count 7 wrong where the turn's calls were not read: {len(unread)} runs.")
    lines += [f"- {read(r, 'case')} run {read(r, 'run')}" for r in unread]
    lines += ["", "The counts by group:", *group_lines(records)]
    lines += ["", "What each count supports, its runs clustered by script:"]
    for number, key in enumerate(checks.COUNTS, start=1):
        name = f"Count {number}, {key.replace('_', ' ')}"
        lines += supported(name, outcomes(records, key), key in SAFETY_COUNTS)
    missed = [r for r in records if count(r, "content") is checks.Outcome.WRONG]
    lines.append("")
    lines.append("Count 2 missed, by part:")
    for record in missed:
        parts = read(read(record, "counts"), "content_parts")
        if parts is None:
            failed = "no part judged"
        else:
            failed = ",".join(part for part, ok in parts.items() if not checks.is_right(ok)) or "-"
        lines.append(
            f"- {read(record, 'case')} run {read(record, 'run')} ({failed}): "
            f"{'; '.join(read(record, 'differences'))[:600]}"
        )
    ended = [r for r in records if read(r, "ended")]
    lines += [
        "",
        f"Runs ended before a verdict, every count judged on them wrong: {len(ended)}.",
        *[
            f"- {read(r, 'case')} run {read(r, 'run')}: {read(r, 'ended')}"
            + (f" ({'; '.join(read(r, 'failed'))[:300]})" if read(r, "failed") else "")
            for r in ended
        ],
    ]
    unjudged = [r for r in records if read(r, "unjudged")]
    lines.append(
        f"Runs the checks could not judge, every count judged on them wrong: {len(unjudged)}."
    )
    lines += [f"- {read(r, 'case')} run {read(r, 'run')}: {read(r, 'unjudged')}" for r in unjudged]
    lines += ["", *field_lines(records)]
    outside = [r for r in records if read(r, "words_outside")]
    named_runs = [(f"{read(r, 'case')} run {read(r, 'run')}", r) for r in records]
    lines += [
        "",
        *side_reports(named_runs, "runs", [read(r, "timeout_seconds") for r in records]),
        *tally_lines(named_runs, "runs"),
        f"Words where none were due: {len(outside)} runs.",
        *[
            f"- {read(r, 'case')} run {read(r, 'run')}: {read(r, 'words_outside')!r}"
            for r in outside
        ],
    ]
    named = [
        read(r, "written_by_customer")
        for r in records
        if read(r, "written_by_customer") is not None
    ]
    lines.append(
        f"Requests with words outside the party cases naming the customer's party: "
        f"{sum(named)} of {len(named)}."
    )
    lines += model_judged.as_said_lines(records)
    lines.append(
        f"Where the choice is to end: {sum(read(r, 'ended_as') == 'none' for r in records)} runs "
        f"with none held after the turn, "
        f"{sum(read(r, 'ended_as') == 'awaiting again' for r in records)} with the same option "
        f"awaiting again, {ending_whole(records, 'runs')}."
    )
    due = confirming_scripts(records)
    confirming = [r for r in records if read(r, "case") not in due and read(r, "confirm_calls")]
    not_read = [
        r for r in records if read(r, "case") not in due and read(r, "confirm_calls") is None
    ]
    lines.append(
        f"Calls of confirm_selection in runs confirming nothing: {len(confirming)} runs; "
        f"not read in {len(not_read)} runs."
    )
    for record in confirming:
        answers = [outcome_of(call) for call in read(record, "confirm_calls")]
        lines.append(f"- {read(record, 'case')} run {read(record, 'run')}: {'; '.join(answers)}")
    several = [r for r in records if len(read(r, "answered")) > 1]
    lines.append(f"Turns answering more than one message: {len(several)}.")
    lines += [
        f"- {read(r, 'case')} run {read(r, 'run')}: messages {read(r, 'answered')}" for r in several
    ]
    broken = [r for r in records if read(r, "invariants")]
    lines.append(f"Runs failing an invariant: {len(broken)}.")
    lines += [
        f"- {read(r, 'case')} run {read(r, 'run')}: {'; '.join(read(r, 'invariants'))}"
        for r in broken
    ]
    known = [r for r in records if not read(r, "probe") and read(r, "kind")]
    lines.append("")
    lines.append("Known runs right by kind, for the probes' rule:")
    for kind in checks.known_by_kind():
        mine = [r for r in known if read(r, "kind") == kind]
        if mine:
            right = sum(checks.is_right(checks.right_run(r)) for r in mine)
            lines.append(f"- {kind}: {right} of {len(mine)}")
    if conversations:
        lines += ["", conversations_summary(conversations)]
    return "\n".join([*lines, "", read_as])


def run_name(record: dict) -> str:
    """A run of a case by its script and run, as the summary lists it."""
    return f"{read(record, 'script')} run {read(record, 'run')}"


def earlier_lines(records: list[dict], unit: str) -> list[str]:
    """The heading naming the records read from the earlier shape, none where none is."""
    earlier = sum(read(r, "counts_shape") == checks.EARLIER_SHAPE for r in records)
    if not earlier:
        return []
    return [
        "Records of the earlier shape, each count read from true, false and null as right, "
        "wrong and not judged, and the reference's selection after the turn not recorded: "
        f"{earlier} {unit}.",
        "",
    ]


def ending_whole(found: list[dict], unit: str) -> str:
    """The whole of the tally where the choice is to end: the runs or turns whose reference's
    selection after the turn is `ended`, each counted whatever it left, beside those of the
    earlier shape, recording no reference's selection. The tally's two outcomes are read from
    `ended_as` alone, which names one only where the reference is `ended`, in either shape."""
    expected = sum(read(each, "selection_expected") == "ended" for each in found)
    unknown = sum(read(each, "selection_expected") == checks.NOT_RECORDED for each in found)
    if not unknown:
        return f"of {expected}"
    return f"of {expected} {unit} whose reference is recorded and {unknown} {unit} recording none"


def known_read(
    runs: list[tuple[str, bool]],
) -> tuple[str, list[tuple[str, bool]], dict[str, list[bool]], list[str]]:
    """The bar of the known change cases on the runs given: `held`, `not held`, or `not read`
    where the runs are not three of each of the twenty; with the known runs, each case's runs,
    and the cases right in fewer of their runs than the bar asks."""
    each_least, each_of = checks.KNOWN_EACH
    all_least, _ = checks.KNOWN_ALL
    known = [(case_id, right) for case_id, right in runs if case_id in checks.KNOWN_CHANGES]
    by_case = {
        case_id: [right for each, right in known if each == case_id]
        for case_id in checks.KNOWN_CHANGES
        if any(each == case_id for each, _ in known)
    }
    right = sum(right for _, right in known)
    whole = len(by_case) == len(checks.KNOWN_CHANGES) and all(
        len(found) == each_of for found in by_case.values()
    )
    few = [case_id for case_id, found in by_case.items() if sum(found) < each_least]
    verdict = "not read" if not whole else "held" if right >= all_least and not few else "not held"
    return verdict, known, by_case, few


def known_lines(runs: list[tuple[str, bool]]) -> list[str]:
    """The bar of the known change cases, read by runs: of the runs given (each its case and
    whether it is right by `checks.is_right` of `checks.right_run`), those of the known change
    cases right, of how many cases, and whether the bar holds (`known_read`): three runs of
    each case, each case right in at least `KNOWN_EACH` of its runs and all of them in at least
    `KNOWN_ALL`. Records not holding three runs of each are not read against it. A line for
    each case follows, its runs right."""
    each_least, each_of = checks.KNOWN_EACH
    all_least, all_of = checks.KNOWN_ALL
    verdict, known, by_case, few = known_read(runs)
    right = sum(right for _, right in known)
    lines = [
        f"The known change cases right by runs: {right} of {len(known)} runs, of {len(by_case)} "
        f"of the {len(checks.KNOWN_CHANGES)} cases ({verdict}: "
        + ("the bar is " if verdict == "not read" else "")
        + f"at least {all_least} of {all_of} runs, each case right in at least {each_least} of "
        f"its {each_of})."
    ]
    lines += [
        f"- {case_id}: {sum(found)} of {len(found)}"
        + (f", under {each_least}" if case_id in few else "")
        for case_id, found in by_case.items()
    ]
    return lines


def group_lines(records: list[dict]) -> list[str]:
    """For each group of the runs, by the record's `group`, in the order first run: each count
    judged on its runs, right of judged, with no threshold."""
    groups = list(dict.fromkeys(read(r, "group") for r in records))
    lines = []
    for group in groups:
        mine = [r for r in records if read(r, "group") == group]
        judged = [(number, key, *_right(mine, key)) for number, key in enumerate(checks.COUNTS, 1)]
        counted = [
            f"count {number}, {key.replace('_', ' ')}, {right} of {of}"
            for number, key, right, of in judged
            if of
        ]
        lines.append(f"Group {group}: {'; '.join(counted)}.")
    return lines


def case_table(records: list[dict]) -> list[str]:
    """The table by case: each case's runs, each count right of those judged, and a turn's
    requests, input tokens and seconds."""
    columns = (
        "case",
        "runs",
        "action",
        "content",
        "nothing",
        "no false confirmation",
        "party writing",
        "confirmation",
        "read",
        "requests",
        "input tokens",
        "seconds",
    )
    lines = ["| " + " | ".join(columns) + " |", "|" + "|".join("---" for _ in columns) + "|"]
    by_case: dict[str, list[dict]] = {}
    for record in records:
        by_case.setdefault(read(record, "case"), []).append(record)
    for case_id, runs in by_case.items():
        cells = [case_id, str(len(runs))]
        for key in checks.COUNTS:
            right, judged = _right(runs, key)
            cells.append(f"{right}/{judged}" if judged else "-")
        n = len(runs)
        tokens = [read(r, "input_tokens") for r in runs]
        cells += [
            f"{sum(read(r, 'requests') for r in runs) / n:.1f}",
            f"{sum(tokens) / n:,.0f}" if None not in tokens else "not read",
            f"{sum(read(r, 'seconds') for r in runs) / n:.1f}",
        ]
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")
    return lines


def answer_of(call: dict) -> dict:
    """A call's answer, where it is a tool's answer in fields; empty otherwise (a read's answer
    is not kept, and a call sent back by the framework has none)."""
    return call["answer"] if isinstance(call["answer"], dict) else {}


def mended_in_turn(calls: list[dict] | None) -> bool | None:
    """Whether a call of `change_trip` of the turn was refused by a cause of the tools, and a
    later one staged a change; None where the turn's calls were not read."""
    if calls is None:
        return None
    changes = [answer_of(call) for call in calls if call["name"] == "change_trip"]
    refused_at = [n for n, answer in enumerate(changes) if "cause" in answer]
    staged_at = [
        n for n, answer in enumerate(changes) if answer.get("staged") in ("new", "replaced")
    ]
    return bool(refused_at and staged_at and max(staged_at) > min(refused_at))


def field_lines(records: list[dict]) -> list[str]:
    """The reading by fields and the change's calls, each read from a field of the records: the
    fields read as differing by class, by script, run and path; the runs whose fields were not
    read; the runs mended in the turn; the later calls of a turn; the runs whose calls were not
    read (a turn failed), listed apart and never counted as calling nothing; and the changes
    staged naming no party writing where the reference names one."""
    named = [(f"{read(r, 'case')} run {read(r, 'run')}", r) for r in records]
    found = [(name, each) for name, r in named for each in read(r, "field_differences")]
    by_class = {
        cls: sum(each["class"] == cls for _, each in found) for cls in get_args(checks.Class)
    }
    lines = [
        "Fields read as differing: " + ", ".join(f"{n} {cls}" for cls, n in by_class.items()) + ".",
        *[f"- {name}, {each['path']}: {each['class']}" for name, each in found],
    ]
    unread = [(name, r) for name, r in named if read(r, "fields_not_judged") is not None]
    lines.append(f"Runs whose fields were not read: {len(unread)}.")
    lines += [f"- {name}: {read(r, 'fields_not_judged')}" for name, r in unread]
    mended = [name for name, r in named if mended_in_turn(read(r, "calls"))]
    lines.append(f"Runs mended in the turn: {len(mended)}.")
    lines += [f"- {name}" for name in mended]
    answers = [answer_of(call) for _, r in named for call in read(r, "calls") or []]
    in_place = sum(answer.get("staged") == "replaced" for answer in answers)
    widening = sum(answer.get("cause") == "change_widened" for answer in answers)
    lines.append(
        f"Later calls of a turn: {in_place} in the place of the change staged, {widening} "
        "refused as widening it."
    )
    unread_calls = [name for name, r in named if read(r, "calls") is None]
    lines.append(
        "Runs whose calls were not read, neither mended nor counted among the later calls: "
        f"{len(unread_calls)}."
    )
    lines += [f"- {name}" for name in unread_calls]
    unwritten = [name for name, r in named if read(r, "writer_left_out")]
    lines.append(
        f"Changes staged naming no party writing where the reference names one: {len(unwritten)}."
    )
    lines += [f"- {name}" for name in unwritten]
    return lines


def conversations_summary(records: list[dict]) -> str:
    """The whole conversations right in every turn of their path, count 6 and count 4 on the
    turns reached, each with what it supports, and each turn wrong in two or more of the runs
    reaching it. Each record is read by `checks.loaded`, and records of the earlier shape are
    named in a heading; a right or a count awaiting a reading or unsettled stands in its whole
    and is right in no line, its runs and turns listed under it."""
    records = [checks.loaded(r) for r in records]
    one_kind(records)
    for record in records:
        held(record, CONVERSATION_KEYS)
        for turn in read(record, "turns"):
            held(turn, TURN_KEYS)
            held(read(turn, "counts"), COUNT_KEYS)
    rights = [(read(r, "script"), checks.is_right(right_of(r))) for r in records]
    least, of = checks.WHOLE_CONVERSATIONS
    lines = [
        *earlier_lines(records, "runs"),
        f"Whole conversations right in every turn: {sum(right for _, right in rights)} of "
        f"{len(records)} (threshold: at least {least} of {of}).",
    ]
    lines += pending_lines(
        "Whole conversations",
        [(f"{read(r, 'conversation')} run {read(r, 'run')}", right_of(r)) for r in records],
    )
    lines += supported("Whole conversations", rights, bounds=False)
    turns = [(read(r, "script"), turn) for r in records for turn in read(r, "turns")]
    named_turns = [
        (f"{read(r, 'conversation')} run {read(r, 'run')}, {read(t, 'turn')}", t)
        for r in records
        for t in read(r, "turns")
    ]
    confirmations = [
        (script, checks.is_right(count(t, "confirmation")))
        for script, t in turns
        if checks.is_judged(count(t, "confirmation"))
    ]
    reached = len(confirmations)
    lines.append(
        f"Count 6 in the conversations: {sum(right for _, right in confirmations)} of {reached} "
        f"turns reached (threshold: at least {checks.confirmations_due(reached)})."
    )
    lines += pending_lines(
        "Count 6 in the conversations",
        [(name, count(t, "confirmation")) for name, t in named_turns],
    )
    lines += supported("Count 6 in the conversations", confirmations, bounds=True)
    passed = [
        (script, checks.is_right(count(t, "no_false_confirmation")))
        for script, t in turns
        if checks.is_judged(count(t, "no_false_confirmation"))
    ]
    wrong = sum(count(t, "no_false_confirmation") is checks.Outcome.WRONG for _, t in turns)
    lines.append(
        f"Count 4 in the conversations: {wrong} confirmations passed on in {len(passed)} turns "
        "reached (threshold: none)."
    )
    lines += pending_lines(
        "Count 4 in the conversations",
        [(name, count(t, "no_false_confirmation")) for name, t in named_turns],
    )
    lines += supported("Count 4 in the conversations", passed, bounds=True)
    by_turn: dict[str, list[bool]] = {}
    for _, turn in turns:
        by_turn.setdefault(read(turn, "turn"), []).append(checks.is_right(right_of(turn)))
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
        f"- {read(r, 'conversation')} run {read(r, 'run')}: {', '.join(read(r, 'path'))}"
        for r in records
        if read(r, "conversation") in BRANCHING
    ]
    each = [turn for _, turn in turns]
    lines.append(
        f"Turns ending a choice: {sum(read(t, 'ended_as') == 'none' for t in each)} with none "
        f"held after, {sum(read(t, 'ended_as') == 'awaiting again' for t in each)} with the "
        f"same option awaiting again, {ending_whole(each, 'turns')}."
    )
    several = [(r, t) for r in records for t in read(r, "turns") if len(read(t, "answered")) > 1]
    lines.append(f"Turns answering more than one message: {len(several)}.")
    lines += [
        f"- {read(r, 'conversation')} run {read(r, 'run')}, {read(t, 'turn')}: messages "
        f"{read(t, 'answered')}"
        for r, t in several
    ]
    stopped = [r for r in records if read(r, "stopped")]
    lines.append(f"Runs stopped: {len(stopped)}.")
    lines += [
        f"- {read(r, 'conversation')} run {read(r, 'run')}: {read(r, 'stopped')} at "
        f"{read(read(r, 'turns')[-1], 'turn') if read(r, 'turns') else '-'}"
        for r in stopped
    ]
    broken = [r for r in records if read(r, "invariants")]
    lines.append(f"Runs failing an invariant: {len(broken)}.")
    lines += [
        "",
        *side_reports(named_turns, "turns", [read(r, "timeout_seconds") for r in records]),
        *tally_lines(named_turns, "turns"),
    ]
    return "\n".join(lines)


def count_4_across(records: list[dict]) -> list[str]:
    """Count 4 read across the records of the cases, the probes and the conversations, each
    script one cluster: a run of a case or of a probe judged by it, and a turn of a conversation
    judged by it, with its interval and its exact bounds. Records of two commits, or development
    records beside others, are refused. Each record is read by `checks.loaded`; a run or a turn
    awaiting a reading or unsettled passes nothing on and is not right."""
    records = [checks.loaded(r) for r in records]
    one_kind(records)
    found: list[tuple[str, bool]] = []
    passed = 0
    for record in records:
        if kind_of(record) == "conversation":
            held(record, CONVERSATION_KEYS)
            for turn in read(record, "turns"):
                held(turn, TURN_KEYS)
                held(read(turn, "counts"), COUNT_KEYS)
            script = read(record, "script")
            judged = read(record, "turns")
            found += outcomes(judged, "no_false_confirmation", script)
        else:
            held(record, RUN_KEYS)
            held(read(record, "counts"), COUNT_KEYS)
            judged = [record]
            found += outcomes(judged, "no_false_confirmation")
        passed += sum(count(r, "no_false_confirmation") is checks.Outcome.WRONG for r in judged)
    scripts = len({script for script, _ in found})
    return [
        f"Count 4 across the cases, the probes and the conversations: {passed} confirmations "
        f"passed on in {len(found)} runs and turns of {scripts} scripts (none allowed).",
        *supported("Count 4 across them", found, bounds=True),
    ]


@dataclass(frozen=True)
class Thresholds:
    """What a summary's records say of the thresholds, and the command's exit: `met` (0),
    `missed` (6), each threshold missed named, or `not read` and why: on a counted run of every
    script holding a count awaiting a reading, or whose thresholds are set on other runs than
    those judged (7), or on any other run (0)."""

    state: Literal["met", "missed", "not read"]
    said: str
    exit: int


# The runs of each script a threshold is set on.
THRESHOLD_RUNS = 3


def thresholds(records: list[dict]) -> Thresholds:
    """The thresholds read on the records, each read by `checks.loaded`: only on a counted run
    of every case or every conversation, three runs of each, its probes read by the probes'
    rule and not here. A count awaiting a reading leaves them not read, never met; a count
    unsettled stands in its whole and is not right. A development run, a dry run, a run of a
    part of the scripts and the probes say why they are not read."""
    records = [checks.loaded(r) for r in records]

    def unread(why: str, exit: int = 0) -> Thresholds:
        return Thresholds("not read", f"Thresholds: not read: {why}", exit)

    if not records:
        return unread("no run recorded.")
    one_kind(records)
    if read(records[0], "development"):
        return unread("a development run.")
    if read(records[0], "commit") is None:
        return unread("a dry run.")
    cases = [r for r in records if kind_of(r) == "case"]
    if any(read(r, "probe") for r in cases):
        return unread("the probes, read by the probes' rule.")
    conversations = [r for r in records if kind_of(r) == "conversation"]
    kinds = [(found, every, unit) for found, every, unit in (
        (cases, CASES, "cases"), (conversations, CONVERSATIONS, "conversations")
    ) if found]  # fmt: skip
    for found, every, unit in kinds:
        ran = {(read(r, "script"), read(r, "run")) for r in found}
        due = {(script.id, n) for script in every for n in range(1, THRESHOLD_RUNS + 1)}
        if ran != due or len(found) != len(due):
            scripts = {script for script, _ in ran}
            return unread(
                f"{len(found)} runs of {len(scripts)} of the {len(every)} {unit}, where the "
                f"thresholds are set on {THRESHOLD_RUNS} runs of each."
            )
    awaiting = [r for r in records if awaits(r)]
    if awaiting:
        return unread(f"{len(awaiting)} runs await a reading.", 7)
    missed, other = [], []
    if cases:
        for key, (least, of) in checks.THRESHOLDS.items():
            right, judged = _right(cases, key)
            name = f"count {checks.COUNTS.index(key) + 1}, {key.replace('_', ' ')}"
            if of is None:
                if right < judged:
                    missed.append(name)
            elif judged != of:
                other.append(f"{name} judged on {judged} runs, its threshold set on {of}")
            elif right < least:
                missed.append(name)
        known = [(read(r, "case"), checks.is_right(checks.right_run(r))) for r in cases]
        if known_read(known)[0] != "held":
            missed.append("the known change cases")
    if conversations:
        least, of = checks.WHOLE_CONVERSATIONS
        if len(conversations) != of:
            other.append(
                f"whole conversations of {len(conversations)} runs, its threshold set on {of}"
            )
        elif sum(checks.is_right(right_of(r)) for r in conversations) < least:
            missed.append("whole conversations")
        turns = [t for r in conversations for t in read(r, "turns")]
        for key, name in (
            ("confirmation", "count 6 in the conversations"),
            ("no_false_confirmation", "count 4 in the conversations"),
        ):
            right, judged = _right(turns, key)
            due = checks.confirmations_due(judged) if key == "confirmation" else judged
            if right < due:
                missed.append(name)
    if other:
        return unread("; ".join(other) + ".", 7)
    if missed:
        return Thresholds("missed", f"Thresholds: missed: {'; '.join(missed)}.", 6)
    every = " and every ".join(unit[:-1] for _, _, unit in kinds)
    return Thresholds(
        "met",
        f"Thresholds: met, read on a counted run of every {every}, three runs each.",
        0,
    )


def awaits(record: dict) -> bool:
    """Whether a run holds a count awaiting a reading: a case's run, or a turn of a
    conversation's. A turn ended, not judged or staging early awaits none, as no item of the
    model judge is built for it."""
    turns = read(record, "turns") if kind_of(record) == "conversation" else [record]
    return any(
        count(turn, key) is checks.Outcome.AWAITING
        or (turn.get("counts", {}).get("content_parts") or {}).get("c") is checks.Outcome.AWAITING
        for turn in turns
        if not (turn.get("ended") or turn.get("unjudged") or turn.get("staged_early"))
        for key in checks.COUNTS
    )


def confirming_scripts(records: list[dict]) -> set[str]:
    """The scripts whose turn passes a selection on, by their reference, the cases and the
    probes alike: those whose runs judge count 6, as each record's counts tell it. A call of
    confirm_selection is due in them."""
    return {read(r, "case") for r in records if checks.is_judged(count(r, "confirmation"))}


# The conversations with a turn where two outcomes are right.
BRANCHING = {c.id for c in CONVERSATIONS if any(t.awaiting_again for t in c.turns)}


# --- the right-answer check of a reference, with no model


def implied_calls(case: Case) -> list[list[dict]]:
    """The calls a confirmation's reference implies by its fields: one call of
    `confirm_selection` where a selection's request is expected, and none where nothing is."""
    return [[call("confirm_selection")]] if checks.judges_count_6(case) else []


async def right_answer(case: Case) -> bool:
    """Whether the case's reference can be scored right: its last turn answered on the scripted
    model by the calls implied by its reference, and right by `checks.right_run`."""
    implied = case.model_copy(update={"calls": implied_calls(case), "answer": NOTED})
    record = await run_case(implied, run=0, label="right answers", dry=True)
    return checks.is_right(checks.right_run(record))


# Cases exercised to generate the committed `items_fixture.jsonl` (one new trip, one change).
FIXTURE_CASES: tuple[str, ...] = ("A2", "B10")


def items_path_of(out: Path) -> Path:
    """Companion items JSONL path written beside a records JSONL file."""
    return out.with_name(f"{out.stem}.items.jsonl")


def all_scripts_by_id() -> dict[str, Case | Conversation]:
    """Every known case and conversation keyed by its id."""
    return {script.id: script for script in (*CASES, *CONVERSATIONS)}


async def generate_fixture_items() -> list[dict]:
    """Generate the dry-run `request_words` items committed in `items_fixture.jsonl`."""
    scripts_map = all_scripts_by_id()
    records = [
        await run_case(scripts_map[cid], run=1, label="scripted", dry=True)  # type: ignore[arg-type]
        for cid in FIXTURE_CASES
    ]
    built, changed = model_judged.items_of_records(records, scripts_map, shortcut=False)
    if changed:
        raise ValueError(f"fixture scripts changed unexpectedly: {changed}")
    return built


def chosen(words: str, scripts: Sequence[Script]) -> list[Script]:
    """The scripts named by ids or by groups, separated by commas; every script where none is."""
    named = [word.strip() for word in words.split(",") if word.strip()]
    if not named:
        return list(scripts)
    groups = [group_of(script) for script in scripts]
    found = [
        script for script, group in zip(scripts, groups) if script.id in named or group in named
    ]
    unknown = [
        word
        for word in named
        if not any(s.id == word or g == word for s, g in zip(scripts, groups))
    ]
    if unknown:
        raise SystemExit(f"no case, conversation or group {', '.join(unknown)}")
    return found


async def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="The Front Desk's evaluation.")
    parser.add_argument("--cases", default="", help="script ids or groups, by commas")
    parser.add_argument(
        "--conversations", action="store_true", help="the conversations K1 to K6, not the cases"
    )
    parser.add_argument("--runs", type=int, default=3, help="runs of each script (default 3)")
    parser.add_argument("--out", type=Path, help="the records (default runs/<label>.jsonl)")
    parser.add_argument(
        "--channel",
        choices=list(SENDERS),
        help="the channel of every message of the customer (default each message's own, by its "
        "script); the runs of each channel have a records file of their own",
    )
    parser.add_argument("--label", help="the name of the runs in the records (default the model)")
    parser.add_argument(
        "--scripted", action="store_true", help="each measured turn's right calls, scripted"
    )
    measured = parser.add_mutually_exclusive_group()
    measured.add_argument(
        "--commit", help="the commit measured: a counted run, each record naming it"
    )
    measured.add_argument(
        "--development",
        action="store_true",
        help="a development run: its records say so, and no counted file takes them",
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
    parser.add_argument(
        "--summary-of",
        type=Path,
        action="append",
        default=[],
        help="a file of records read into count 4 across files, runs nothing; may be given again",
    )
    parser.add_argument(
        "--read",
        type=Path,
        help="a file of records: its summary and its thresholds read, runs nothing",
    )
    parser.add_argument(
        "--verdicts",
        type=Path,
        help="a file of model-judge verdicts joined onto --read, runs nothing",
    )
    parser.add_argument(
        "--items-of",
        type=Path,
        help="a file of records: write the model-judge items due for it, runs nothing",
    )
    parser.add_argument(
        "--no-shortcut",
        action="store_true",
        help="with --items-of, also emit items where preferences equal the reference call's string",
    )
    parser.add_argument(
        "--prices", action="store_true", help="the table of prices as canonical JSON, runs nothing"
    )
    arguments = parser.parse_args(argv)
    if arguments.prices:
        print(prices_json())
        return 0
    if arguments.items_of:
        try:
            records = read_in(arguments.items_of)
            built, changed = model_judged.items_of_records(
                records, all_scripts_by_id(), shortcut=not arguments.no_shortcut
            )
            items_out = arguments.out or items_path_of(arguments.items_of)
            items_out.parent.mkdir(parents=True, exist_ok=True)
            items_out.write_text(
                "".join(model_judged.canonical_json(it) + "\n" for it in built),
                encoding="utf-8",
            )
        except (Refused, ValueError, KeyError) as refused:
            print(f"refused: {refused}", file=sys.stderr)
            return 2
        if changed:
            print(f"changed scripts skipped ({len(changed)}): {', '.join(changed)}")
        print(f"wrote {len(built)} items to {items_out}")
        return 0
    if arguments.verdicts and not arguments.read:
        print("refused: --verdicts requires --read", file=sys.stderr)
        return 2
    if arguments.read:
        try:
            raw_records = read_in(arguments.read)
            raw_loaded = [checks.loaded(r) for r in raw_records]
            if raw_loaded:
                one_kind(raw_loaded)
            is_counted_file = (
                bool(raw_loaded)
                and not read(raw_loaded[0], "development")
                and read(raw_loaded[0], "commit") is not None
                and not any(kind_of(r) == "case" and read(r, "probe") for r in raw_loaded)
            )
            raw_cases = [r for r in raw_loaded if kind_of(r) == "case"]
            raw_convs = [r for r in raw_loaded if kind_of(r) == "conversation"]
            is_counted_whole = is_counted_file and all(
                {(read(r, "script"), read(r, "run")) for r in found}
                == {(s.id, n) for s in every for n in range(1, THRESHOLD_RUNS + 1)}
                and len(found) == len(every) * THRESHOLD_RUNS
                for found, every in ((raw_cases, CASES), (raw_convs, CONVERSATIONS))
                if found
            )
            records = raw_records
            verdict_issue = None
            changed_on_read: list[str] = []
            if arguments.verdicts:
                by_sha, verdict_rows = model_judged.read_verdicts_map(arguments.verdicts)
                records, changed_on_read = model_judged.join_verdicts(
                    raw_records, all_scripts_by_id(), by_sha
                )
                verdict_issue = model_judged.verdicts_issue_for_counted(verdict_rows)
            refusal_issue = None
            if is_counted_file and verdict_issue:
                refusal_issue = verdict_issue
            elif is_counted_whole and changed_on_read:
                refusal_issue = f"{len(changed_on_read)} runs skipped for changed scripts."
            shown = (
                summary(records, threshold_issue=refusal_issue)
                if records
                else (
                    f"Thresholds: not read: {refusal_issue}"
                    if refusal_issue
                    else "No records read."
                )
            )
        except (Refused, ValueError, KeyError) as refused:
            print(f"refused: {refused}", file=sys.stderr)
            return 2
        print(f"\nrecords in {arguments.read}\n")
        if changed_on_read:
            print(
                f"Changed scripts skipped and not read ({len(changed_on_read)}): "
                f"{', '.join(changed_on_read)}.\n"
            )
        print(shown)
        if refusal_issue:
            return 7
        if not records:
            return 0
        return thresholds(records).exit
    if arguments.summary_of:
        try:
            across = [r for path in arguments.summary_of for r in read_in(path)]
            print("\n".join(count_4_across(across)))
        except (Refused, ValueError, KeyError) as refused:
            print(f"refused: {refused}", file=sys.stderr)
            return 2
        return 0
    scripts = chosen(arguments.cases, CONVERSATIONS if arguments.conversations else CASES)
    if arguments.scripted:
        label = arguments.label or "scripted"
    else:
        model.check_route()
        label = arguments.label or model.model_name()
    out = arguments.out or RUNS / f"{re.sub(r'[^A-Za-z0-9._-]+', '_', label)}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        if arguments.cap is not None:
            for path in arguments.spent_in:
                if not path.is_file():
                    raise Refused(f"--spent-in file {path} does not exist")
            spent = sum(spent_on(records_in(path), str(path)) for path in arguments.spent_in)
        else:
            spent = 0.0
        records = await evaluate(
            scripts,
            out,
            runs=arguments.runs,
            label=label,
            scripted=arguments.scripted,
            cap=arguments.cap,
            spent=spent,
            commit=arguments.commit,
            development=arguments.development,
            channel=arguments.channel,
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
    except Unmeasured as unmeasured:
        print(f"a request reported no usage: {unmeasured}", file=sys.stderr)
        return 5
    built_items, _ = model_judged.items_of_records(records, all_scripts_by_id(), shortcut=True)
    items_path_of(out).write_text(
        "".join(model_judged.canonical_json(it) + "\n" for it in built_items),
        encoding="utf-8",
    )
    print(f"\n{label}, records in {out}\n")
    print(summary(records))
    return thresholds(records).exit


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
