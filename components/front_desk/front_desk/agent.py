"""The Front Desk's agent: a PydanticAI agent answering with text, its turn's dependencies, its
instructions, and its tools.

A turn answers every message of the customer not yet answered, in one reply, run by PydanticAI with
no user prompt on the turn's history: the view of its window (`history.view`), made PydanticAI's
messages by the adapter (`adapter.py`), the only glue to the framework. The run's new messages go
back through the adapter as the steps of the turn's `run` entry. Its instructions are the prompt
file, rendered on every turn with the four values given to a turn beside the messages: the day of
the newest message answered, the date in UTC of its `created_at` with its day of the week; the
customer's full name; the channel of that message, where the reply goes; and, where that channel's
form holds a limit of characters, the sentence of the form's own prompt file. No clock is read for
the day, so a turn run again, or a message delivered again, reads the same text.

The tools are thin functions. None takes or shows an id of the system: a trip is named by its
trip reference and a proposal by its proposal reference, converted here and checked against
the customer's own trips through `TripsView`. A tool asking another context for something
stages a request on the turn, under an id generated from the turn's anchoring event, and
publishes nothing itself: the turn's code hands the requests to the activation after the
reply, and the activator publishes them after the commit. A tool's mistake, such as a
reference of no trip of the customer, is returned to the model as a tool message: its cause, a
value of one enumeration set by the code path refusing (`causes.py`), beside a sentence of the
module of sentences (`sentences.py`), filled from typed values.

A tool staging a request, or setting the pending selection, is declared `sequential`: the
calls of one response before it end first, it runs alone, and the calls after it start once it
ends, so the requests of a response are staged, and their ids generated, in the order of the
calls, and `confirm_selection` reads what an earlier `propose_selection` of the response set.

The trip tools compose a trip's requirements with the Front Desk's own code
(`requirements.py`, and `operations.py` for a change), and pass the customer's words about
wishes onto the request as said. A `change_trip` call states its change as operations over
whole parts, each part in force named as `get_trip` shows it. A call replacing a part copies it
from a read, so it needs a `get_trip` of the trip in an earlier model request of the turn, and
the revision shown by that read must still be the one in force: the request is stamped with it. A
read in the same response as the call does not count, since the call was written before its
answer was seen. Each read is recorded on the turn with the model request of the read
(`RunContext.run_step`, read as adapter glue). A call replacing nothing copies nothing from a
read, and is stamped with the revision of the tool's own read.

A turn stages one request a trip, a change, a suggestion taken or a rejection, since each
brings new options. A later `change_trip` call for a trip corrects the change staged and never
widens it: it names no part outside the scope of the call staged (`operations.scope`), and,
accepted, takes that call's place whole, its own scope stored in its turn. A call refused stages
nothing, so the call mending it is a first call; a later call refused leaves the change staged
standing, and its answer names that change beside the refusal (`still_staged`). Any other later
call for that trip stages nothing, its answer naming the request staged and what was not sent.
The rule is held where a request is staged (`Turn.stage`), by one table of what each pair of
kinds does (`AFTER`), and each tool reads the same table (`Turn.claim`) to answer. A
`change_trip` call stating no change stages nothing, since a change accepted on an approved trip
reopens it.

A selection takes two of the customer's messages, on the pending selection held by code
(`selection.py`). The two tools read and write the turn's one variable of it alone, and never the
`Customer`'s pending selection. Any call of `propose_selection` takes the selection loaded out of
the variable at its entry, whatever follows; accepted, it sets the option chosen there, and the
turn's code stores a record of the choice awaiting, restating it. `confirm_selection` stages
`booking.OptionSelectionRequested` for the selection loaded, where every message answered by the
turn was written after its record, and takes it out of the variable, noting its trip as sent: a later
`propose_selection` for that trip in the turn sets nothing, so the customer is not asked to confirm
a choice passed on already. Both answer in fields: what was set, sent or left, naming each option by
its proposal reference and rank, or why nothing was sent.

A message answers only what was shown before it was written, by the one rule of
`history.written_after`: stored after the record showing it and sent after that record was
saved. A list told after every message answered by the turn, the newest of them not written
after its record, binds nothing of the messages: `propose_selection` and `reject_proposal` bind
no option of a trip with a proposal so told, whichever proposal is named by the call, in the one
lookup of a proposal for both (`named_proposal`); and `take_suggestion` binds no suggestion of a
list so told, the trip's latest proposal or its open question. Each refuses with
`told_after_messages`, from the records' fields and the newest message's place and time.

A turn makes at most ten model requests. A tool's retries are allowed up to the same number,
so the limit of requests ends a turn gone wrong, and the turn's code answers it.

No code reads the model's words: a tool takes the model's words as fields, passes them on or
quotes them as given, and decides nothing from them. The turn's `agent` entry holds the fields of
each request staged by a staging tool, and the channel marks it from them. A staging tool answers
in fields (`answered`): the desk, the request, the reference, the request's typed content, what
this call staged, each part of the call not sent, and what the desk answers with; never the
call's reason, the customer's words about wishes, a summary written by the model, or a
suggestion's label. The content names each value code filled (a stay given one room, flights cut
at the limit, a budget's coverage following its journeys), so it reads apart from a value stated.
Each staging tool stages its request with that content, and the turn's code writes from it the
record of what was sent for a new trip and a change (`shown.py`), after the model's words.
"""

import logging
import typing
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Literal, assert_never

from agentic_eda.contracts import EventContract
from agentic_eda.publishing import derived_id
from agentic_eda.state_view import StateView
from pydantic import ValidationError
from pydantic_ai import Agent, RunContext
from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.toolsets import FunctionToolset
from pydantic_ai.usage import RunUsage, UsageLimits
from travel_agency.events.booking import (
    OptionSelectionRequested,
    ProposalRejectionRequested,
    Suggestion,
    TripChangeRequested,
    TripRequested,
)
from travel_agency.events.destination import InspirationRequested
from travel_agency import reference
from travel_agency.events.customer import Channel, Form, RequestSent
from travel_agency.events.support import SupportRequested
from travel_agency.reference import proposal_of, trip_id_of

from . import adapter, history, model, notifications, prompts, records, requirements, selection
from . import sentences, trips
from . import operations as parts
from .causes import refusal
from .customer import Customer, PendingSelection
from .messages import ToolClass
from .operations import Operation
from .requirements import BudgetStated, FlightsGroup, JourneyStated, PartyStated, StayStated

log = logging.getLogger("FrontDesk")

SOURCE = "FrontDesk"  # the component generating the turn's ids
REQUESTS = 10  # the most model requests of one turn

# The tools whose answers are kept in the turn's `run` entry: the six staging tools and the two
# selection tools.
KEPT = frozenset(
    {
        "request_trip",
        "change_trip",
        "take_suggestion",
        "reject_proposal",
        "request_inspiration",
        "request_support",
        "propose_selection",
        "confirm_selection",
    }
)

# The reads: their answers are kept nowhere, since a read replayed in a later turn would show a
# past state as the present one. Every tool stands in one of the two lists, and a call of a tool
# named in neither raises where the call is stored (`adapter.steps`).
READS = frozenset({"get_trip", "list_customer_trips", "lookup_agency_faq", "read_earlier_messages"})

# The class of each tool, stored with each of its calls.
TOOL_CLASSES: dict[str, ToolClass] = {name: "kept" for name in KEPT} | {
    name: "read" for name in READS
}

# The kinds of request a turn stages for one trip, one a trip a turn.
TripRequest = Literal["trip_change", "suggestion_taken", "proposal_rejection"]

# What a later call staging a request for a trip does, by the kinds of the request staged for
# that trip earlier in the turn and of its own: a change after a change takes its place
# (`replaced`), and every other pair stages nothing (`nothing`), since either request brings
# new options.
AFTER: dict[tuple[TripRequest, TripRequest], Literal["replaced", "nothing"]] = {
    ("trip_change", "trip_change"): "replaced",
    ("trip_change", "suggestion_taken"): "nothing",
    ("trip_change", "proposal_rejection"): "nothing",
    ("suggestion_taken", "trip_change"): "nothing",
    ("suggestion_taken", "suggestion_taken"): "nothing",
    ("suggestion_taken", "proposal_rejection"): "nothing",
    ("proposal_rejection", "trip_change"): "nothing",
    ("proposal_rejection", "suggestion_taken"): "nothing",
    ("proposal_rejection", "proposal_rejection"): "nothing",
}


@dataclass
class Turn:
    """What a turn's tools read and stage."""

    customer: Customer
    trips: trips.Trips
    messages: StateView  # the view of the table `messages`
    anchor: str  # the id of the event anchoring the turn's generated ids
    day: date  # the day of the newest message answered by the turn, in UTC
    newest: history.Logged  # the newest message answered: its `seq`, and its channel's time
    told: list[history.Told]  # each proposal and question told in the turn's window, in order
    earliest: int  # the `seq` of the earliest message shown to the turn
    count: int  # the customer's count of messages, as loaded
    channel: Channel  # the channel of the newest message answered, and of the turn's entries
    form: Form  # what that channel's reader takes
    # The turn's one variable of the pending selection, read and written by the two tools.
    selection: selection.Pending = field(default_factory=lambda: selection.Pending(None))
    staged: list["Staged"] = field(default_factory=list)  # the requests, in order
    numbered: Counter = field(default_factory=Counter)  # the ids generated, by name
    # By trip id, the one request staged for the trip (`TripRequest`).
    for_trip: dict[int, "ForTrip"] = field(default_factory=dict)
    # By the id of a call, the later call of the turn replacing its request or choice.
    replaced: dict[str, str] = field(default_factory=dict)
    # The selection loaded and left at the first call of `propose_selection`, if any.
    left: PendingSelection | None = None
    reads: list["Read"] = field(default_factory=list)  # each trip shown by `get_trip`, in order

    def claim(self, trip_id: int, kind: TripRequest) -> Literal["new", "replaced", "nothing"]:
        """What a request of `kind` for the trip does in this turn: `new` where the turn staged
        none for the trip, and otherwise what `AFTER` says of the two."""
        earlier = self.for_trip.get(trip_id)
        return "new" if earlier is None else AFTER[(earlier.kind, kind)]

    def read_before(self, trip_id: int, step: int) -> "Read | None":
        """The latest read of the trip made in a model request before `step`; None for none."""
        earlier = [each for each in self.reads if each.trip_id == trip_id and each.step < step]
        return earlier[-1] if earlier else None

    def stage(
        self,
        request: EventContract,
        kind: "RequestSent | Literal['choice']",
        *,
        call: str | None = None,
        content: dict | None = None,
        scope: parts.Scope | None = None,
    ) -> None:
        """A request staged by a tool, with its kind as the tool states it. A request of a
        staging tool is staged with its content, as the tool answers it, and the selection's
        request with none. A request for a trip (`TripRequest`) is staged with the call staging
        it too, a change with its scope, and no other request with a scope. It is staged by the
        rule of one request a trip, held here alone: as the trip's first, it is added; after a
        change, a change takes its place, and the earlier change's call is replaced by its own;
        and where `AFTER` says nothing is staged, it raises."""
        if (scope is None) == (kind == "trip_change"):
            raise TypeError(f"a trip_change is staged with its scope, and a {kind} with none")
        if (content is None) != (kind == "choice"):
            raise TypeError(f"a request of a staging tool is staged with its content: {kind}")
        if kind not in typing.get_args(TripRequest):
            self.staged.append(Staged(request, kind, content))
            return
        if call is None:
            raise TypeError(f"a {kind} is staged with the call staging it")
        claimed = self.claim(request.trip_id, kind)
        if claimed == "nothing":
            earlier = self.for_trip[request.trip_id].kind
            raise ValueError(f"a {kind} for trip {request.trip_id} after its {earlier}")
        if claimed == "replaced":
            earlier = self.for_trip[request.trip_id]
            (place,) = [n for n, each in enumerate(self.staged) if each.request is earlier.request]
            self.staged[place] = Staged(request, kind, content)
            self.replaced[earlier.call] = call
        else:
            self.staged.append(Staged(request, kind, content))
        self.for_trip[request.trip_id] = ForTrip(request, kind, call, content, scope)

    def generated(self, name: str) -> str:
        """The next id of `name` in this turn, generated from the anchoring event: a turn run
        again generates the same ids in the same order."""
        ordinal = self.numbered[name]
        self.numbered[name] += 1
        return derived_id(SOURCE, self.anchor, name, ordinal)


@dataclass
class Staged:
    """A request staged by a tool, with its kind as the staging tool states it: the kind of
    the `sent` item and of the tool's answer, or `choice` for the selection's request, told by
    its record; and the content of a staging tool's answer, read by the record of what was sent
    (`shown.py`), none for the selection's request."""

    request: EventContract
    kind: "RequestSent | Literal['choice']"
    content: dict | None = None


@dataclass
class ForTrip:
    """The one request staged by the turn for a trip: a change, by `change_trip` or by
    `take_suggestion`; or a rejection of a proposal."""

    request: TripChangeRequested | ProposalRejectionRequested
    kind: TripRequest
    call: str  # the id of the call staging it
    content: dict  # the request's typed content, against the trip in force
    scope: parts.Scope | None = None  # what a change's call names, for a later call to correct


@dataclass(frozen=True)
class Read:
    """A trip shown by `get_trip` in the turn: the trip, the revision shown, and the model
    request of the read (`RunContext.run_step`)."""

    trip_id: int
    revision: int
    step: int


# The turn's tools, one toolset of the agent's.
tools: FunctionToolset[Turn] = FunctionToolset(max_retries=REQUESTS)

front_desk = Agent(
    model.front_desk_model(),
    output_type=str,
    deps_type=Turn,
    retries=REQUESTS,
    toolsets=[tools],
    name="front_desk",
)


def instructions_for(day: date, customer: Customer, channel: Channel, form: Form) -> str:
    """The prompt file, rendered with the turn's four values: the form's is the text of its own file
    with the limit filled, or empty for a form with no limit."""
    today = f"{day:%A}, {day.day} {day:%B %Y}"
    limit = form.reply_characters
    limited = "" if limit is None else prompts.render("front_desk_form", reply_characters=limit)
    return prompts.render(
        "front_desk",
        today=today,
        customer=customer.full_name,
        channel=channel,
        form=limited.strip(),
    )


@front_desk.instructions
def instructions(ctx: RunContext[Turn]) -> str:
    turn = ctx.deps
    return instructions_for(turn.day, turn.customer, turn.channel, turn.form)


@dataclass
class Ran:
    """A turn's run: the model's words, None for a run ended with none; the run's new messages,
    for the adapter; the usage summed by PydanticAI over every request of the run; whether the
    run reached the limit of model requests; and the class of the route's error, where the route
    refused a request of the run as a request (`model.REFUSED_AS_A_REQUEST`). A run ends in
    words, at the limit, or refused, and in one of the three alone."""

    words: str | None
    new: list
    usage: RunUsage
    at_limit: bool
    refused: str | None = None

    def __post_init__(self) -> None:
        if self.at_limit and self.refused is not None:
            raise ValueError("a run ends at the limit or refused, never both")

    @property
    def failed(self) -> bool:
        """Whether the run ended with no words: at the limit, or refused."""
        return self.at_limit or self.refused is not None


async def converse(turn: Turn, shown: list[history.Shown]) -> Ran:
    """The model's run on the turn's history (`history.view`), with no user prompt: the history
    ends in a request, the customer's last message or a fact stored after it. At the limit of
    model requests, and on a request refused by the route as a request, the run raises, and its
    usage and its new messages are kept all the same: PydanticAI adds each request's usage to the
    object handed to it, and the run's new messages are the framework's own (`new_messages`),
    from the index it keeps, whatever it joined of the history sent. Any other error raises."""
    usage = RunUsage()
    async with front_desk.iter(
        None,
        message_history=adapter.messages(shown),
        deps=turn,
        usage_limits=UsageLimits(request_limit=REQUESTS),
        usage=usage,
    ) as run:
        try:
            async for _ in run:
                pass
        except UsageLimitExceeded:
            return Ran(None, run.new_messages(), usage, at_limit=True)
        except model.REFUSED_AS_A_REQUEST as refusal:
            refused = type(refusal).__name__
            log.warning("the route refused a request of the turn as a request: %s", refused)
            return Ran(None, run.new_messages(), usage, at_limit=False, refused=refused)
    return Ran(run.result.output, run.new_messages(), usage, at_limit=False)


# --- the tools: what the Front Desk answers itself

# The topics of the agency's FAQ, and `none` for a question on none of them.
Topic = Literal["fees", "cancellation", "baggage", "booking", "none"]

NO_ENTRY = "The agency's FAQ holds no entry on that question."

# The agency's FAQ, one entry a topic, `none` among them. The model chooses the topic: no code
# reads the model's words.
FAQ: dict[Topic, str] = {
    "fees": "Fees: the agency adds no fee of its own, so an option costs the total shown with it "
    "in its proposal. Asking for ideas, for options and for changes costs nothing.",
    "cancellation": "Cancellation: each stay has its own cancellation terms, read for a trip "
    "with `get_trip`. The agency adds no fee for a cancellation. A request for a refund is passed "
    "on to the support desk.",
    "baggage": "Baggage: a proposal does not show the baggage included with its flights. A "
    "question about baggage is passed on to the support desk.",
    "booking": "Booking: the agency proposes options for a trip, and the customer chooses one and "
    "confirms the choice in a second message. A proposal's prices are held until a stated time, "
    "read for a trip with `get_trip`.",
    "none": NO_ENTRY,
}


@tools.tool_plain
async def lookup_agency_faq(topic: Topic) -> str:
    """Look up the entry of the agency's FAQ on one topic. The agency's own terms are the FAQ's,
    never your own knowledge, so answer a question on them from the entry returned. A question
    with no entry is the support desk's: say that you cannot answer it here, and offer to ask
    support. The topics:

    - fees: the agency's own fees, commission and charges;
    - cancellation: cancelling a trip, and refunds;
    - baggage: baggage and luggage on the flights;
    - booking: how booking, reserving, confirming and paying work, and how long prices are held;
    - none: a question on none of these topics.

    Args:
        topic: The topic of the customer's question, or none.
    """
    return FAQ[topic]


def not_answered() -> dict:
    return refusal("read_timed_out", sentences.ALL["read_timed_out"].of())


def not_read() -> dict:
    return refusal("read_failed", sentences.ALL["read_failed"].of())


def no_trip(reference: str) -> dict:
    return refusal("no_such_trip", sentences.ALL["no_such_trip"].of(reference=reference.strip()))


def no_reference(text: str) -> dict:
    return refusal("not_a_trip_reference", sentences.ALL["not_a_trip_reference"].of(text=text))


@dataclass
class NotRead:
    """A read of `TripsView` not made, and the tool's answer saying so."""

    answer: dict


async def read_of(call, not_found: dict | None = None) -> dict | NotRead:
    """The read of `TripsView` awaited, or the answer of every tool where it was not made: not
    answered in time, not read now, or, for a read of one trip, no trip found (`not_found`). The
    one place of a read's refusals."""
    try:
        return await trips.read(call)
    except LookupError:
        if not_found is None:
            raise
        return NotRead(not_found)
    except TimeoutError:
        return NotRead(not_answered())
    except trips.Unread:
        return NotRead(not_read())


@tools.tool
async def list_customer_trips(ctx: RunContext[Turn]) -> dict:
    """List the customer's trips, each with its reference, its status, its parties by number and
    name, and its flights items and stays in the form get_trip shows them, with no budget. Read
    one trip whole with get_trip."""
    read = await read_of(ctx.deps.trips.list_customer_trips(ctx.deps.customer.customer_id))
    if isinstance(read, NotRead):
        return read.answer
    return {"trips": [trips.listed_trip(trip) for trip in read["trips"]]}


@tools.tool
async def get_trip(ctx: RunContext[Turn], trip_reference: str, include_plans: bool = False) -> dict:
    """Read one of the customer's trips as it stands now, in the form an operation of
    change_trip takes: its status and its requirements_revision; each party under its number,
    with its name and its people; each flights item and each stay under its number, naming its
    parties by their numbers; each budget under what it covers; and each wish under its id, with
    the numbers of the parties asking it and where it applies. A party's name stands on the
    party alone. A part shown, less its first key, is the `with` of its replacement; a flights
    replacement states one_booking beside `with`, never in it. The answer also holds the proposals with their options, and the open question; a suggestion is shown
    by its number, its label and its summary, and is taken by its number.

    Args:
        trip_reference: The trip's reference, six letters and digits.
        include_plans: Also return what planning found for each item, under
            `found_by_planning`. It may answer an earlier version of the trip.
    """
    trip_id = trip_id_of(trip_reference)
    if trip_id is None:
        return no_reference(trip_reference)
    customer_id = ctx.deps.customer.customer_id
    read = await read_of(
        ctx.deps.trips.get_trip(customer_id, trip_id, include_plans), no_trip(trip_reference)
    )
    if isinstance(read, NotRead):
        return read.answer
    ctx.deps.reads.append(Read(trip_id, read["requirements_revision"], ctx.run_step))
    return trips.shown_trip(read)


@tools.tool
async def read_earlier_messages(ctx: RunContext[Turn]) -> list[dict]:
    """Return the 20 stored entries of the conversation before the earliest entry shown, oldest
    first, each with its seq, its kind, its author, its channel and its time: the customer's words,
    a record of the agency's system, the front desk's words with each request sent in their turn, or
    the front desk's calls, by name and arguments, with no results. Entries before the conversation
    shown are read by this tool alone, so call it when the customer refers to something said before
    them. Call it again to go further back; an empty list means the conversation starts there."""
    turn = ctx.deps
    found = await history.earlier(
        turn.messages, turn.customer.customer_id, turn.earliest, turn.count
    )
    if found:
        turn.earliest = found[0]["seq"]
    return [history.entry(row) for row in found]


# --- the tools: what the Front Desk asks of others

# What each desk answers a request with, in a later message, by the request's kind.
NEXT = {
    "new_trip": "trip_opened_or_refused",
    "trip_change": "options_question_or_refusal",
    "suggestion_taken": "options_question_or_refusal",
    "proposal_rejection": "options_question_or_refusal",
    "ideas": "ideas",
    "help": "support_answer",
}


def answered(
    request: EventContract,
    content: dict,
    kind: RequestSent,
    staged: Literal["new", "replaced", "nothing"] = "new",
    not_sent: list[dict] | None = None,
) -> dict:
    """A staging tool's answer, in fields: the request's desk, kind and reference, as its `sent`
    item names them (`records.requested`), its typed content, what this call staged (`new`, a
    change `replaced` in the place of the one staged by an earlier call, or `nothing` where the
    turn's request for the trip stands), each part of the call not sent, and what the desk
    answers with."""
    desk, asked, reference = records.requested(request, kind)
    return {
        "sent_to": desk,
        "request": asked,
        "reference": reference,
        "content": content,
        "staged": staged,
        "not_sent": not_sent or [],
        "next": NEXT[asked],
    }


def staged_for(turn: "Turn", trip_id: int) -> dict | None:
    """The answer naming the request staged in this turn for the trip, by a staging tool
    earlier, with nothing staged by this call: a turn stages one request a trip (a change, a
    suggestion taken, or a rejection). None where none is staged."""
    held = turn.for_trip.get(trip_id)
    if held is None:
        return None
    return answered(held.request, held.content, held.kind, "nothing")


@tools.tool(sequential=True)
async def request_inspiration(
    ctx: RunContext[Turn], preferences: str, budget_usd: int, origin: str | None = None
) -> dict:
    """Ask the destination desk for ideas for a trip, for a customer with no destination in
    mind: such ideas are that desk's work. The desk needs the city the trip starts from and the
    budget, and neither is guessed: ask the customer for whichever is not given. The ideas
    arrive in a later message.

    Args:
        preferences: The kind of trip wanted, in the customer's words.
        budget_usd: The customer's budget for the whole trip, in whole US dollars.
        origin: Where the trip starts, as the customer said it. Left out where the customer has
            named none.
    """
    if origin is None or not origin.strip():  # a field left out, and no word of it read
        return refusal("no_origin", sentences.ALL["no_origin"].of())
    if budget_usd <= 0:
        return refusal("budget_not_above_zero", sentences.ALL["budget_not_above_zero"].of())
    turn = ctx.deps
    request = InspirationRequested(
        conversation_id=turn.generated("conversation"),
        customer_id=turn.customer.customer_id,
        origin=origin.strip(),
        preferences=preferences,
        budget_usd=budget_usd,
    )
    content = {"origin": request.origin, "budget_usd": budget_usd}
    turn.stage(request, "ideas", content=content)
    return answered(request, content, "ideas")


@tools.tool(sequential=True)
async def request_support(
    ctx: RunContext[Turn], summary: str, details: str, trip_reference: str | None = None
) -> dict:
    """Ask the support desk for the help it alone gives: a refund, a complaint, a problem with a
    booking, or a question the agency's FAQ does not answer. Its answer arrives in a later
    message.

    Args:
        summary: The matter in one line.
        details: The matter in full, for the support desk to read.
        trip_reference: The reference of the trip concerned. Left out when none is.
    """
    turn = ctx.deps
    trip_id = None
    if trip_reference:
        trip_id = trip_id_of(trip_reference)
        if trip_id is None:
            return no_reference(trip_reference)
        read = await read_of(
            turn.trips.get_trip(turn.customer.customer_id, trip_id), no_trip(trip_reference)
        )
        if isinstance(read, NotRead):
            return read.answer
    request = SupportRequested(
        ticket_id="sup-" + turn.generated("support.ticket"),
        customer_id=turn.customer.customer_id,
        trip_id=trip_id,
        summary=summary,
        details=details,
    )
    content = {"trip": None if trip_id is None else reference.trip_reference(trip_id)}
    turn.stage(request, "help", content=content)
    return answered(request, content, "help")


@dataclass
class Named:
    """A proposal of the customer's, named by its reference, and the read of its trip."""

    trip_id: int
    number: int  # the proposal's number within the trip
    read: dict  # the trip, as `TripsView` returns it


def told_after(turn: Turn, trip_id: int, binds: Callable[[history.Told], bool]) -> list[str]:
    """The references of the lists of the trip told after every message answered by the turn,
    among those bound by the call (`binds`): the newest message answered was not written after the
    record of each (`history.written_after`), so the messages bind nothing of it. In the log's
    order; empty where each was told before one of them."""
    return [
        told.reference
        for told in turn.told
        if told.trip_id == trip_id
        and binds(told)
        and not history.written_after(turn.newest, told.logged)
    ]


def proposal_told_after(turn: Turn, trip_id: int, number: int) -> dict | None:
    """The tool's error where a proposal of the trip was told after every message answered by
    the turn: those messages chose from none of the trip's options, whichever proposal is named
    by the call. The answer names the proposal called and each proposal of the trip told after
    the messages, by reference. None where every proposal of the trip was told before one of
    them."""
    later = told_after(turn, trip_id, lambda told: told.proposal is not None)
    if not later:
        return None
    return {
        **refusal("told_after_messages", sentences.ALL["told_after_messages.proposals"].of()),
        "proposal": reference.proposal_reference(trip_id, number),
        "told_after": later,
    }


async def named_proposal(turn: Turn, proposal_reference: str) -> Named | dict:
    """The proposal named, looked up among the proposals of the customer's trips in
    `TripsView`; or the tool's error, for a string that is no proposal reference, a trip with a
    proposal told after every message answered (`proposal_told_after`), a reference of no
    proposal of this customer, or a read not answered."""
    named = proposal_reference.strip()
    found = proposal_of(named)
    if found is None:
        return refusal(
            "not_a_proposal_reference",
            sentences.ALL["not_a_proposal_reference"].of(text=proposal_reference),
        )
    trip_id, number = found
    later = proposal_told_after(turn, trip_id, number)
    if later is not None:
        return later
    no_proposal = refusal("no_such_proposal", sentences.ALL["no_such_proposal"].of(reference=named))
    read = await read_of(turn.trips.get_trip(turn.customer.customer_id, trip_id), no_proposal)
    if isinstance(read, NotRead):
        return read.answer
    if number not in [proposal["proposal"] for proposal in read["proposals"]]:
        return no_proposal
    return Named(trip_id=trip_id, number=number, read=read)


@tools.tool(sequential=True)
async def reject_proposal(ctx: RunContext[Turn], proposal_reference: str, reason: str) -> dict:
    """Reject every option of a proposal, so that the booking desk proposes others for the same
    trip.

    Args:
        proposal_reference: The proposal's reference: its trip's reference, a dash, and the
            proposal's number.
        reason: Why, in the customer's words.
    """
    turn = ctx.deps
    found = await named_proposal(turn, proposal_reference)
    if isinstance(found, dict):
        return found
    named = reference.proposal_reference(found.trip_id, found.number)
    if turn.claim(found.trip_id, "proposal_rejection") == "nothing":
        return staged_for(turn, found.trip_id)  # the request staged brings new options
    request = ProposalRejectionRequested(
        trip_id=found.trip_id,
        customer_id=turn.customer.customer_id,
        proposal=found.number,
        reason=reason,
    )
    content = {"proposal": named}
    turn.stage(request, "proposal_rejection", call=ctx.tool_call_id, content=content)
    return answered(request, content, "proposal_rejection")


# --- the tools: an option chosen, in two of the customer's messages


@tools.tool(sequential=True)
async def propose_selection(ctx: RunContext[Turn], proposal_reference: str, rank: int) -> dict:
    """Set the option the customer chose as the choice awaiting a yes; another option chosen
    later is a new call. It passes nothing on: the agency's system shows the customer a record
    restating the option beside your words, and the choice passes on only with the customer's
    yes to it, in a later message written after that record. An option's notes inform the
    choice and never block it, so an option trading something away is chosen like any other.
    A choice resting on what planning found for the trip is set only after get_trip with
    include_plans has answered in this turn: only that read says which option the customer's
    words pick, and an option set before it is a guess, restated to the customer as their choice.
    The answer names the option set and any choice it replaced; a refused call still ends a
    choice awaiting from an earlier turn, and names it under `left`.

    Args:
        proposal_reference: The proposal's reference: its trip's reference, a dash, and the
            proposal's number.
        rank: The option's number in its proposal, from 1, from the customer's words or as the
            booking desk's update delivering the proposal shows it.
    """
    turn = ctx.deps
    taken = turn.selection.called()  # whatever follows: accepted, or refused for any reason
    left = {}
    if taken is not None:
        turn.left = turn.left or taken.selection
        left = {"left": option_of(taken.selection)}
    found_trip = proposal_of(proposal_reference.strip())
    sent = turn.selection.sent_for(found_trip[0] if found_trip else None)
    if sent is not None:  # its restatement would ask a second "yes"
        called = {"proposal": reference.proposal_reference(*found_trip), "rank": rank}
        return {"selection": "unchanged", "called": called, "sent": option_of(sent)}
    found = await named_proposal(turn, proposal_reference)
    if isinstance(found, dict):
        return {**found, **left}
    try:
        option = selection.chosen(found.read, found.number, rank)
    except selection.NoOption as missing:  # the one lookup of the call: the proposal's option
        said = sentences.ALL["no_such_option"].of(
            proposal=missing.proposal,
            rank=missing.rank,
            ranks=notifications.joined([str(each) for each in missing.ranks]),
        )
        return {**refusal("no_such_option", said), **left}
    named = reference.proposal_reference(found.trip_id, found.number)
    restated = selection.Restated(
        found.trip_id, found.number, rank, option, turn.newest.at, call=ctx.tool_call_id
    )
    before = turn.selection.held
    turn.selection.propose(restated, taken)
    if isinstance(before, selection.Restated):
        turn.replaced[before.call] = ctx.tool_call_id
    answer = {"selection": "set", "proposal": named, "rank": rank}
    replaced = taken.selection if taken is not None else before
    if replaced is not None:
        answer["replaced"] = option_of(replaced)
    return {**answer, "confirmed_by": "a_later_message"}


@tools.tool(sequential=True)
async def confirm_selection(ctx: RunContext[Turn]) -> dict:
    """Send the choice awaiting a yes on to the booking desk when the messages you answer, read
    together, confirm it: only their yes to that choice does. A yes to anything else (a question
    answered, a statement acknowledged, another matter agreed) confirms nothing, and neither
    does a decision put off: answer such a message as what it is. Code holds the choice, never
    read from the conversation: it is sent only where an earlier turn set it and every message
    you answer came after its record, and never after a call of propose_selection in the same
    turn. Otherwise nothing is sent, and the answer's `outcome` says why, naming the next step
    where one is yours: on `before_record`, a message you answer was written before the record
    was saved, so call propose_selection for the option `held`, to be confirmed in a later
    message; on `nothing_held`, no choice awaits, so ask the customer which option is meant."""
    turn = ctx.deps
    outcome = turn.selection.confirm(turn.customer.customer_id, ctx.tool_call_id)
    if isinstance(outcome, OptionSelectionRequested):
        turn.stage(outcome, "choice")
        named = reference.proposal_reference(outcome.trip_id, outcome.proposal)
        return {
            "outcome": "sent",
            "sent_to": "booking_desk",
            "proposal": named,
            "rank": outcome.rank,
            "next": "selection_recorded_or_refused",
        }
    held = turn.selection.held
    match outcome:
        case "sent_already":
            (sent,) = turn.selection.sent.values()
            return {"outcome": "sent_already", "sent": option_of(sent)}
        case "before_record":
            return {"outcome": "before_record", "held": option_of(held.selection)}
        case "proposed":
            return proposed_in_this_turn(turn)
        case "nothing_held" if turn.left is not None:  # a choice left by this turn's call
            return proposed_in_this_turn(turn)
        case "nothing_held":
            return {"outcome": "nothing_held"}
        case _:
            assert_never(outcome)


def proposed_in_this_turn(turn: Turn) -> dict:
    """The answer of a confirmation after a call of `propose_selection` in the same turn: the
    choice it left, and the choice it set, awaiting a later message."""
    held = turn.selection.held
    awaiting = option_of(held) if isinstance(held, selection.Restated) else None
    left = None if turn.left is None else option_of(turn.left)
    return {"outcome": "proposed_in_this_turn", "left": left, "awaiting": awaiting}


def option_of(chosen: "PendingSelection | selection.Restated") -> dict:
    """An option, as the selection tools' answers name it."""
    return {
        "proposal": reference.proposal_reference(chosen.trip_id, chosen.proposal),
        "rank": chosen.rank,
    }


# --- the tools: a trip opened, changed, or a suggestion taken


def contract_error(error: ValidationError) -> dict:
    """The contract's error, for the model to mend the call."""
    found = "; ".join(
        f"{'.'.join(str(part) for part in each['loc'])}: {each['msg']}" for each in error.errors()
    )
    return refusal("contract_error", sentences.ALL["contract_error"].of(found=found))


def words_of(wishes: str | None) -> str:
    """The customer's words about wishes, as given, with the spaces at their ends cut."""
    return (wishes or "").strip()


@tools.tool(sequential=True)
async def request_trip(
    ctx: RunContext[Turn],
    parties: list[PartyStated],
    journeys: list[JourneyStated] = [],
    bought_together: list[FlightsGroup] = [],
    stays: list[StayStated] = [],
    *,
    budgets: list[BudgetStated] | None,
    wishes: str | None = None,
    written_by: str | None = None,
) -> dict:
    """Open a new trip, stated whole in one call, so that the booking desk opens it once. The desk
    plans the trip from these pieces alone, so each is known before the trip is passed on: who
    comes (the adults, each child's age at the end of the trip, and whether an infant under 2
    is held on a lap or has a seat); where several adults make every journey and stay together,
    who pays with whom, which makes them one party or several, and which is known only where the
    words said so far settle it by the rules of parties; each journey's origin, destination and
    date, and whether the people come back, and from where; each stay's city, check-in,
    check-out and rooms; and a budget,
    or the customer's word that there is none, which is an answer, the call then stating no
    budget. A stay's rooms, a child's age, a currency, or whether there is a budget, where not
    known, is stated as null, never guessed: the call is then refused, naming every such piece,
    and passes nothing on. Who pays with whom takes no null, so a call would guess it and no
    refusal would name it: where it is needed and not known, ask it together with every other piece not
    known. The tool numbers the parties and the items; the booking desk's answer, the trip
    opened or the reason of a refusal, arrives in a later message. The answer names what the
    tool filled: each group it cut into bookings at the agency's limit (`split_at_limit`), and
    each stay it gave one room, since one adult stays (`rooms_filled`). The agency's system
    shows the customer the trip as sent, under your reply, so the reply need not restate it.

    Args:
        parties: Every party of the trip, with its name, its adults, its children's ages and
            its infants held on a lap.
        journeys: Each flight asked of the agency, with the names of the parties making it: a
            journey made by several parties, booked apart or together, is stated once, naming
            each, so that they share it. The tool groups the journeys into flights items and
            numbers them. Empty for none.
        bought_together: Which flights are bought together is the customer's where their words
            say it, and the tool groups the rest: state a group only where the words say which
            flights are bought together or apart, or price some flights alone. A group asked
            as one booking (one_booking true) is one item, and the call is refused where it
            holds more journeys than one booking takes; any other group is cut into items by
            the tool. Flights
            asked to be bought separately are each a group of their own. A group's budget
            covers every item written from it, together. An item's parties make every journey
            of it, so a group holds the journeys of one set of parties alone: flights of one
            party are never bought with flights shared with another party. Where the words ask
            for that, tell the customer that it cannot be done, and never state a shared
            journey again for one party to group it. Empty otherwise.
        stays: Each stay, with the names of its parties, the city, the check-in and check-out
            dates, the number of rooms for the stay (null where not known; where one adult
            stays, the tool gives the stay one room), and optionally the price range of that
            item alone. Only an end tied to no journey takes a window
            of its own, where the customer's words give one. Empty for none.
        budgets: Each budget for the whole trip, for the flights or for the stays; a budget
            naming no object covers the whole trip (`everything`). Null where the words have
            not said whether there is a budget, a budget on a group or a stay answering that
            too; empty for the customer's word that there is none. A budget on every flight of the
            trip is the flights' budget, stated here once; a budget on some flights alone is
            stated on their group in bought_together, and one on a stay alone on that stay. The
            same flights never carry both a flights' budget and a group's.
        wishes: The customer's words about wishes, every wish of the conversation, as said,
            with no format, no rewording and nothing else: the booking desk reads the
            customer's own words, so a rewording would lose or add a wish. In a change, each
            wish goes in an operation adding a wish, as said. Words on the trip's structure
            (who comes, dates, rooms, budgets) are no wish: they go in fields of their own,
            which the desks act on. Left out where the customer states none.
        written_by: The name of the customer's own party. Left out where the customer is no
            party of the trip.
    """
    turn = ctx.deps
    try:
        made = requirements.opened(
            parties, journeys, bought_together, stays, budgets, written_by, turn.day
        )
    except requirements.Refused as refused:
        return refusal(refused.cause, refused.said)
    except ValidationError as error:
        return contract_error(error)
    stated, writer = made.requirements, made.written_by
    request = TripRequested(
        **stated.model_dump(),
        conversation_id=turn.generated("conversation"),
        customer_id=turn.customer.customer_id,
        preferences=words_of(wishes),
        written_by=writer,
    )
    content = new_trip_content(request, made)
    turn.stage(request, "new_trip", content=content)
    return answered(request, content, "new_trip")


def new_trip_content(request: TripRequested, made: requirements.Opened) -> dict:
    """A new trip's typed content, computed from the request staged as a change's is: the trip
    in the form shown, what code filled (each group split at the limit, each stay given one
    room), whether words about wishes were attached, and the name of the party writing."""
    content = requirements.shown(request)
    content["split_at_limit"] = made.split_at_limit
    content["rooms_filled"] = made.rooms_filled
    content["wishes_attached"] = bool(request.preferences)
    names = {party.party: party.name for party in request.parties}
    content["written_by"] = None if request.written_by is None else names[request.written_by]
    return content


@tools.tool(sequential=True)
async def change_trip(
    ctx: RunContext[Turn],
    trip_reference: str,
    reason: str,
    operations: list[Operation],
    written_by: str | None,
) -> dict:
    """Pass a change of one trip in force on to the booking desk, as operations over whole
    parts. A part in force is named as get_trip shows it: a party or an item by its number, a
    budget by what it covers. The tool orders the journeys of each flights addition and each
    flights replacement by date. Those asked as one booking (one_booking true) are one item, and
    the call is refused where they hold more journeys than one booking takes; the others are cut
    into items by the tool, which numbers the items it writes. Journeys asked to be bought
    separately are each an operation of their own. A journey written twice by the call, or equal
    to one of an item the call leaves in force, is refused. A piece not known (a stay's rooms, a
    child's age, a currency) is stated as null, never guessed: the call is then refused, naming
    every such piece; a stay added or replaced with rooms null where one adult stays is given
    one room. A budget on items in force follows their journeys. A split or a join passes where the same
    call leaves every budget's items whole, so one call may remove a budget on items and join
    or split the flights items under it, where the messages answered ask for the regrouping
    over that budget; where they do not say whether the budget goes or the flights stay apart,
    ask. A budget removed so is told to the customer as removed, to be stated again on the item
    it should cover. The answer holds the difference between the trip in force and what the
    booking desk receives (`added`, `replaced` with `was` and `now`, `removed`,
    `no_difference`), `party_names`, every party of the trip by number and name, and what the
    tool filled: each group cut into bookings at the agency's limit (`split_at_limit`), each
    stay given one room (`rooms_filled`), and each budget on items whose coverage followed its
    journeys (`coverage_followed`). The agency's system shows the customer the change as sent,
    under your reply, so the reply need not restate it.

    Every part changing for one trip goes in one call, and changes of two trips are two calls:
    a later call for the same trip in the turn corrects the first and never adds to it. It
    takes the first call's place, to correct the parts that call names, and is refused where it
    names another part or adds more parts of a kind, an added item's own budget counting as a
    budget added. A refused call passes nothing of its own on; where the turn's earlier call
    for the trip stands, the refusal holds that change under `still_staged`: it stands and is
    passed on, so tell it as passed on, never that nothing was sent.

    Args:
        trip_reference: The trip's reference, six letters and digits.
        reason: The change asked for, in the customer's words.
        operations: The operations, each of one verb and one part, no part named by two of
            them: add a part the trip does not hold, replace a part it holds, stated whole, or
            remove a part the customer drops, a budget among them. A replacement states its
            part whole, so every field not asked to change is copied from this turn's get_trip,
            a budget's end with its firmness, and a date in the past too, so that a trip under
            way can still be changed; an earlier change_trip call shows parts as they stood
            then, so nothing is copied from it. A part's number carries its wishes and budgets,
            so a party or an item altered is replaced, never removed and added; a part of
            another kind in its place, or a budget moving to another coverage, is another part,
            removed and added. A party gains or loses people by its replacement, stated as they
            should stand; items name parties by number, so renaming a party or changing its
            people restates no item. A wish taken back whole is removed, and a wish changed or
            taken back in part is new words, added. A flights item
            is bought as one: the agency compares its ways of buying, one ticket for all of its
            journeys or a ticket each, and two items never share a ticket. So a change to one
            of its journeys replaces the item, stated whole, and each of its journeys is planned
            again. Flights in force
            keep their options unless the customer asks to buy new journeys with them: journeys
            added are an addition of their own, and join an item in force only where the
            customer asks, by that item's replacement. The journeys added for the same parties
            go in one addition, so that they can be sold on one ticket at one price, and a
            journey made by other parties goes in an addition of theirs, since an item's parties
            make every journey of it. A stay's ends are tied, for each of its parties, to
            journeys of that party: its start to one leaving on the day of the
            party's first night or on the day before (an overnight flight), its end to one
            leaving on the day the party's last night ends. A journey whose date moves takes
            each end tied to it, by that stay's replacement in the same call, unless the words
            say otherwise; a journey's window widening or narrowing moves no stay, so the call
            names no stay for it.
        written_by: The name of the customer's own party, as named before this call or after
            it, so that the booking desk records which party wrote the change; null only where
            the customer is on no party of the trip. Stated in every call.
    """
    trip_id = trip_id_of(trip_reference)
    if trip_id is None:
        return no_reference(trip_reference)
    turn = ctx.deps
    claimed = turn.claim(trip_id, "trip_change")
    if claimed == "nothing":
        answer = staged_for(turn, trip_id)
        said = [each for each in operations if not parts.no_words(each)]
        wishes = [each for each in said if wish_of(each)]
        answer["not_sent"] = [{"part": "changes"}] * (len(wishes) < len(said))
        answer["not_sent"] += [{"part": "wishes"}] * bool(wishes)
        return answer
    answer = await change_staged(
        ctx, trip_id, trip_reference, claimed, reason, operations, written_by
    )
    if claimed == "replaced" and "cause" in answer:  # refused, the first call's change standing
        answer["still_staged"] = still_staged(turn, trip_id)
    return answer


async def change_staged(
    ctx: RunContext[Turn],
    trip_id: int,
    trip_reference: str,
    claimed: Literal["new", "replaced"],
    reason: str,
    operations: list[Operation],
    written_by: str | None,
) -> dict:
    """A change of the trip staged by a call, first or later in the turn, and its answer; or the
    refusal staging nothing, the answer of every check after the claim. The trip is named by its
    id and by its reference as the call gave it."""
    turn = ctx.deps
    try:
        named = parts.read(operations)
    except requirements.Refused as refused:
        return refusal(refused.cause, refused.said)
    scope = parts.scope(named)
    if claimed == "replaced":
        widened = widened_by(turn.for_trip[trip_id].scope, scope, trip_id)
        if widened is not None:
            return widened
    replaces = any(each.verb == "replace" for each in named)
    seen = turn.read_before(trip_id, ctx.run_step)
    if replaces and seen is None:
        named_trip = reference.trip_reference(trip_id)
        return refusal("trip_not_read", sentences.ALL["trip_not_read"].of(reference=named_trip))
    read = await read_of(
        turn.trips.get_trip(turn.customer.customer_id, trip_id), no_trip(trip_reference)
    )
    if isinstance(read, NotRead):
        return read.answer
    begun = parts.start(read)
    if replaces and seen.revision != begun.revision:
        named_trip = reference.trip_reference(trip_id)
        said = sentences.ALL["trip_changed_since_read"].of(reference=named_trip)
        return refusal("trip_changed_since_read", said)
    try:
        made = parts.changed(begun, named, written_by, turn.day)
        request = TripChangeRequested(
            trip_id=trip_id,
            customer_id=turn.customer.customer_id,
            requirements=made.requirements,
            requirements_revision=begun.revision,
            preferences=made.preferences,
            withdrawn_wishes=made.withdrawn,
            written_by=made.written_by,
            reason=reason,
        )
    except requirements.Refused as refused:
        return refusal(refused.cause, refused.said)
    except ValidationError as error:
        return contract_error(error)
    turn.stage(request, "trip_change", call=ctx.tool_call_id, content=made.content, scope=scope)
    return answered(request, made.content, "trip_change", claimed)


def still_staged(turn: Turn, trip_id: int) -> dict:
    """The change staged for the trip by an earlier call of the turn, as `staged_for` names it:
    its reference and its content. A later call refused leaves it standing, to be passed on."""
    held = staged_for(turn, trip_id)
    return {"reference": held["reference"], "content": held["content"]}


def widened_by(staged: parts.Scope, later: parts.Scope, trip_id: int) -> dict | None:
    """The refusal of a later call of the turn naming a part outside the scope of the change
    staged for the trip; None where it names none."""
    beyond = parts.outside(later, staged)
    if not beyond:
        return None
    said = sentences.ALL["change_widened"].of(
        reference=reference.trip_reference(trip_id),
        staged=notifications.joined([each.text for each in parts.parts_named(staged)]),
        outside=notifications.joined([each.text for each in beyond]),
    )
    return refusal("change_widened", said)


def wish_of(operation: Operation) -> bool:
    """Whether an operation adds or removes a wish."""
    return any(verb is not None and verb.wish is not None
               for verb in (operation.add, operation.remove))  # fmt: skip


def suggestions_told_after(turn: Turn, trip_id: int, read: dict, suggestion: int) -> dict | None:
    """The error of `take_suggestion` where the list bound by the call was told after every
    message answered by the turn: the trip's open question, which is its latest question, or
    else its latest proposal. Those messages took none of its suggestions. The answer names the
    trip and the suggestion called and the list told after the messages, by its record's
    reference. None where it was told before one of them, or the trip holds no list."""
    if read["clarification"] is None and not read["proposals"]:
        return None
    # The number of the proposal bound, or None for the question, whose record numbers none.
    bound = None if read["clarification"] is not None else read["proposals"][-1]["proposal"]
    later = told_after(turn, trip_id, lambda told: told.proposal == bound)
    if not later:
        return None
    return {
        **refusal("told_after_messages", sentences.ALL["told_after_messages.suggestions"].of()),
        "trip": reference.trip_reference(trip_id),
        "suggestion": suggestion,
        "told_after": later,
    }


@tools.tool(sequential=True)
async def take_suggestion(ctx: RunContext[Turn], trip_reference: str, suggestion: int) -> dict:
    """Take one suggestion of the trip's latest proposal, or of its open question, where the
    customer takes it as it was offered: a change of the trip of its own. The booking desk plans
    the items changed by it again, and its answer arrives in a later message.

    Args:
        trip_reference: The trip's reference, six letters and digits.
        suggestion: The suggestion's number in the list of the latest proposal or of the open
            question, from 1, as get_trip and the agency's messages show it.
    """
    trip_id = trip_id_of(trip_reference)
    if trip_id is None:
        return no_reference(trip_reference)
    turn = ctx.deps
    if turn.claim(trip_id, "suggestion_taken") == "nothing":
        answer = staged_for(turn, trip_id)
        answer["not_sent"] = [{"part": "suggestion", "suggestion": suggestion}]
        return answer
    read = await read_of(
        turn.trips.get_trip(turn.customer.customer_id, trip_id), no_trip(trip_reference)
    )
    if isinstance(read, NotRead):
        return read.answer
    later = suggestions_told_after(turn, trip_id, read, suggestion)
    if later is not None:
        return later
    offering = read["clarification"] or (read["proposals"][-1] if read["proposals"] else None)
    listed = offering["suggestions"] if offering else []
    if not listed:
        named = reference.trip_reference(trip_id)
        return refusal("no_suggestion", sentences.ALL["no_suggestion"].of(reference=named))
    if not 1 <= suggestion <= len(listed):
        return refusal(
            "no_such_suggestion",
            sentences.ALL["no_such_suggestion"].of(
                number=suggestion, reference=reference.trip_reference(trip_id), count=len(listed)
            ),
        )
    chosen = Suggestion.model_validate(listed[suggestion - 1])
    request = TripChangeRequested(
        trip_id=trip_id,
        customer_id=turn.customer.customer_id,
        requirements=chosen.requirements,
        requirements_revision=offering["requirements_revision"],
        preferences="",
        withdrawn_wishes=chosen.withdrawn_wishes,
        written_by=None,
        reason=chosen.label,
    )
    content = {"suggestion": suggestion, "reopens_approved_trip": read["status"] == "approved"}
    turn.stage(request, "suggestion_taken", call=ctx.tool_call_id, content=content)
    return answered(request, content, "suggestion_taken")
