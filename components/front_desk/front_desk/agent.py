"""The Front Desk's agent: a PydanticAI agent answering with text, its turn's dependencies, its
instructions, and its tools.

A turn answers the customer's message causing it. Its instructions are the prompt file,
rendered on every turn with the two values given to a turn beside the messages: the day of
the turn's own message, the date in UTC of its `created_at` with its day of the week, and the
customer's full name. No clock is read for the day, so a turn run again, or a message
delivered again, reads the same text.

The tools are thin functions. None takes or shows an id of the system: a trip is named by its
trip reference and a proposal by its proposal reference, converted here and checked against
the customer's own trips through `TripsView`. A tool asking another context for something
stages a request on the turn, under an id generated from the turn's anchoring event, and
publishes nothing itself: the turn's code hands the requests to the activation after the
reply, and the activator publishes them after the commit. A tool's mistake, such as a
reference of no trip of the customer, is returned to the model as a tool message.

A tool staging a request, or setting the pending selection, is declared `sequential`: the
calls of one response before it end first, it runs alone, and the calls after it start once it
ends, so the requests of a response are staged, and their ids generated, in the order of the
calls, and `confirm_selection` reads what an earlier `propose_selection` of the response set.

The trip tools compose a trip's requirements with the Front Desk's own code
(`requirements.py`), and pass the customer's words about wishes onto the request as said. A
turn stages at most one change request a trip: a second `change_trip` call for a trip starts
from the request staged by the first and replaces it, and any other second call for that trip
stages nothing and says what was not sent. Nor does a turn stage both a rejection and a change
request for one trip, since either brings new options: the second of the two stages nothing,
and its answer names the request staged. A `change_trip` call stating no change stages
nothing, since a change accepted on an approved trip reopens it.

A selection takes two of the customer's messages, on the pending selection held by code
(`selection.py`). The two tools read and write the turn's one variable of it alone, and never
the `Customer`'s pending selection. Any call of `propose_selection` takes the selection loaded
out of the variable at its entry, whatever follows; accepted, it sets the option chosen there,
and the turn's code stores a record of the choice awaiting, restating it.
`confirm_selection` stages `booking.OptionSelectionRequested` for the selection loaded, where the turn's own message came after its record, and takes it out of the variable,
noting its trip as sent: a later `propose_selection` for that trip in the turn sets nothing,
so the customer is not asked to confirm a choice passed on already. Their answers are
sentences, kept until the tools answer in fields. An answer passing on nothing more stands
under `passed_on_already` and not under `error`, since the prompt reads an error as nothing
passed on.

A turn makes at most ten model requests. A tool's retries are allowed up to the same number,
so the limit of requests ends a turn gone wrong, and the turn's code answers it.

No code reads the model's words: a tool takes the model's words as fields, passes them on or
quotes them as given, and decides nothing from them. Code writes no line for a request: the
turn's `agent` entry holds the fields of each request staged by a staging tool, and the channel
marks it from them.

The model reads as its own words only the model's own words. Every record in the window (a
choice awaiting or sent, a fact told, a turn failed) reaches it as the result of a call, and
each request sent as the result of its staging tool's call, told apart from the customer's
words and the model's by the entry's fields, never by its words (`conversation`).
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Literal

from agentic_eda.contracts import EventContract
from agentic_eda.publishing import derived_id
from agentic_eda.state_view import StateView
from pydantic import ValidationError
from pydantic_ai import Agent, RunContext
from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.toolsets import FunctionToolset
from pydantic_ai.usage import UsageLimits
from travel_agency.events.booking import (
    OptionSelectionRequested,
    ProposalRejectionRequested,
    Suggestion,
    TripChangeRequested,
    TripRequested,
)
from travel_agency.events.destination import InspirationRequested
from travel_agency import reference
from travel_agency.events.support import SupportRequested
from travel_agency.reference import proposal_of, trip_id_of

from . import history, model, prompts, requirements, selection, trips
from .customer import Customer
from .requirements import (
    BudgetStated,
    DatesWidened,
    FlightsStated,
    ItemMoved,
    ItemsBudget,
    PartyAdded,
    PartyStated,
    RoomsSet,
    StayStated,
)

SOURCE = "FrontDesk"  # the component generating the turn's ids
REQUESTS = 10  # the most model requests of one turn


@dataclass
class Turn:
    """What a turn's tools read and stage."""

    customer: Customer
    trips: trips.Trips
    messages: StateView  # the view of the table `messages`
    anchor: str  # the id of the event anchoring the turn's generated ids
    day: date  # the day of the turn's own message, in UTC
    sent: datetime  # the `created_at` of the turn's own message, stamped by its channel
    seq: int  # the `seq` of the turn's own message
    earliest: int  # the `seq` of the earliest message shown to the turn
    count: int  # the customer's count of messages, as loaded
    # The turn's one variable of the pending selection, read and written by the two tools.
    selection: selection.Pending = field(default_factory=lambda: selection.Pending(None))
    staged: list[EventContract] = field(default_factory=list)  # the requests, in order
    numbered: Counter = field(default_factory=Counter)  # the ids generated, by name
    changes: dict[int, "Change"] = field(default_factory=dict)  # by trip id: its change staged
    rejections: dict[int, "Rejection"] = field(default_factory=dict)  # by trip id: its rejection

    def taken(self, request: EventContract) -> bool:
        """Whether `request` is a change staged by `take_suggestion`."""
        return any(
            change.request is request and change.taken is not None
            for change in self.changes.values()
        )

    def generated(self, name: str) -> str:
        """The next id of `name` in this turn, generated from the anchoring event: a turn run
        again generates the same ids in the same order."""
        ordinal = self.numbered[name]
        self.numbered[name] += 1
        return derived_id(SOURCE, self.anchor, name, ordinal)


@dataclass
class Change:
    """The change request staged by the turn for one trip: by `change_trip`, with the start of a
    second call of the turn, or by `take_suggestion`, with the suggestion's label."""

    request: TripChangeRequested
    then: requirements.Start | None = None  # the start of a second `change_trip` call
    taken: str | None = None  # the label of the suggestion taken


@dataclass
class Rejection:
    """The rejection staged by the turn for a proposal of one trip."""

    request: ProposalRejectionRequested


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


def instructions_for(day: date, customer: Customer) -> str:
    """The prompt file, rendered with the turn's two values."""
    today = f"{day:%A}, {day.day} {day:%B %Y}"
    return prompts.render("front_desk", today=today, customer=customer.full_name)


@front_desk.instructions
def instructions(ctx: RunContext[Turn]) -> str:
    return instructions_for(ctx.deps.day, ctx.deps.customer)


async def converse(turn: Turn, window: list[dict], seq: int) -> str | None:
    """The model's reply to message `seq` of the window, or None where the turn reached the
    limit of model requests."""
    earlier, said = conversation(window, seq)
    try:
        result = await front_desk.run(
            said,
            message_history=earlier,
            deps=turn,
            usage_limits=UsageLimits(request_limit=REQUESTS),
        )
    except UsageLimitExceeded:
        return None
    return result.output


# The marker written by code on a message of the Front Desk stored after the turn's own.
TOLD_MEANWHILE = (
    "(Told while the customer's message below was waiting; the customer had not seen it when "
    "writing.)"
)

# The name of the call showing a record of unknown writer or a turn failed in the window, and
# the marker `TOLD_MEANWHILE` before the model's words. No tool of the agent's has this name, nor
# any name of a desk's update (`UPDATES`).
AGENCY_SYSTEM = "agency_system_update"

# The call showing a record of a fact received, by the context of the fact's type.
UPDATES = {
    "booking": "booking_desk_update",
    "destination": "destination_desk_update",
    "support": "support_desk_update",
}

# The tool staging each request sent, by the `request` of its `sent` item.
STAGING = {
    "new_trip": "request_trip",
    "trip_change": "change_trip",
    "suggestion_taken": "take_suggestion",
    "proposal_rejection": "reject_proposal",
    "ideas": "request_inspiration",
    "help": "request_support",
}


def conversation(window: list[dict], seq: int) -> tuple[list, str]:
    """The window as the model reads it: the customer's messages as the user's, the Front
    Desk's entries as `shown` shows them, in order, and the turn's own message last, as the
    message to answer. An entry of the Front Desk stored after the turn's own (a fact told
    meanwhile) comes just before it, opened by `TOLD_MEANWHILE`: the last message of a request
    is the one answered, and the marker keeps the customer from being read as answering an
    entry not yet seen."""
    (own,) = [message for message in window if message["seq"] == seq]
    earlier = []
    for message in window:
        if message["seq"] == seq:
            continue
        if message["direction"] == "inbound":
            earlier.append(ModelRequest(parts=[UserPromptPart(content=message["content"])]))
        else:
            earlier += shown(message, message["seq"] > seq)
    return earlier, own["content"]


def calls_of(message: dict) -> tuple[list[tuple[str, dict, object]], str | None]:
    """The calls showing an entry of the Front Desk, each with its name, its arguments and its
    result, and the model's words, from the entry's fields and never from its words. A record is
    the result of one call: of `confirm_selection` for a choice sent, of `propose_selection`
    with its proposal reference and rank for a choice awaiting, of its desk's update with the
    fact's type for a fact received, and of `AGENCY_SYSTEM` otherwise. Each `sent` item of an
    `agent` entry is the result of its staging tool's call, with no arguments, before the
    model's words. An outbound entry with no `kind`, stored before the field, is a record of
    unknown writer, and never the model's words."""
    kind = message.get("kind")
    if kind == "agent":
        calls = [
            (
                STAGING[item["request"]],
                {},
                {key: item[key] for key in ("desk", "request", "reference")},
            )
            for item in message.get("sent") or []
        ]
        return calls, message["content"]
    if kind != "record":
        return [(AGENCY_SYSTEM, {}, message["content"])], None
    record_type = message["record_type"]
    if record_type == "fact_received":
        context, event = message["event_type"].split(".", 1)
        return [(UPDATES[context], {"event": event}, message["content"])], None
    if record_type == "choice_awaiting":
        arguments = {"proposal_reference": message["reference"], "rank": message["rank"]}
        return [("propose_selection", arguments, message["content"])], None
    if record_type == "choice_sent":
        return [("confirm_selection", {}, message["content"])], None
    return [(AGENCY_SYSTEM, {}, message["content"])], None


def shown(message: dict, meanwhile: bool) -> list[ModelMessage]:
    """An entry of the Front Desk as the model reads it (`calls_of`): each call in a response of
    the model's, its result in the request after it, and the model's words as its own response.
    So the model's responses hold its own words alone, and records stand apart from both the
    customer's words and the model's. An entry stored after the turn's own is opened by
    `TOLD_MEANWHILE`, in the result of its record's call, or in a result of `AGENCY_SYSTEM` of
    its own for an `agent` entry."""
    calls, words = calls_of(message)
    if meanwhile:
        if calls and isinstance(calls[0][2], str) and words is None:
            tool, arguments, text = calls[0]
            calls = [(tool, arguments, f"{TOLD_MEANWHILE}\n{text}"), *calls[1:]]
        else:
            calls = [(AGENCY_SYSTEM, {}, TOLD_MEANWHILE), *calls]
    parts, results = [], []
    for number, (called, arguments, result) in enumerate(calls, start=1):
        id = f"told-{message['seq']}-{number}"
        parts.append(ToolCallPart(tool_name=called, args=arguments, tool_call_id=id))
        results.append(ToolReturnPart(tool_name=called, content=result, tool_call_id=id))
    read: list[ModelMessage] = []
    if parts:
        read += [ModelResponse(parts=parts), ModelRequest(parts=results)]
    if words is not None:
        read.append(ModelResponse(parts=[TextPart(content=words)]))
    return read


# --- the tools: what the Front Desk answers itself

# The agency's FAQ, one entry a topic. The model chooses the topic: no code reads the model's words.
FAQ = {
    "fees": "Fees: the agency adds no fee of its own, so an option costs the total shown with it "
    "in its proposal. Asking for ideas, for options and for changes costs nothing.",
    "cancellation": "Cancellation: a proposal shows the cancellation terms of each stay. The "
    "agency adds no fee for a cancellation. A request for a refund is passed on to the support "
    "desk.",
    "baggage": "Baggage: a proposal does not show the baggage included with its flights. A "
    "question about baggage is passed on to the support desk.",
    "booking": "Booking: the agency proposes options for a trip, and the customer chooses one and "
    "confirms the choice in a second message. Each proposal shows until when its prices are "
    "held.",
}
NO_ENTRY = "The agency's FAQ holds no entry on that question."


@tools.tool_plain
async def lookup_agency_faq(
    topic: Literal["fees", "cancellation", "baggage", "booking", "none"],
) -> str:
    """Look up the entry of the agency's FAQ on one topic:

    - fees: the agency's own fees, commission and charges;
    - cancellation: cancelling a trip, and refunds;
    - baggage: baggage and luggage on the flights;
    - booking: how booking, reserving, confirming and paying work, and how long prices are held;
    - none: a question on none of these topics.

    Args:
        topic: The topic of the customer's question, or none.
    """
    return FAQ.get(topic, NO_ENTRY)


NO_ANSWER = {"error": "TripsView did not answer in time. Try again, or tell the customer."}
NOT_READ = {"error": "TripsView could not read the trip now. Try again, or tell the customer."}


def no_trip(reference: str) -> dict:
    return {"error": f"No trip of this customer has the reference {reference.strip()}."}


def no_reference(text: str) -> dict:
    return {
        "error": f"{text!r} is no trip reference. A trip reference has six letters and digits, "
        "such as ABC234: take it from the conversation or from list_customer_trips."
    }


@tools.tool
async def list_customer_trips(ctx: RunContext[Turn]) -> dict:
    """List the customer's trips, each by its trip reference and status, with its parties'
    names and its items."""
    try:
        read = await trips.read(ctx.deps.trips.list_customer_trips(ctx.deps.customer.customer_id))
    except TimeoutError:
        return NO_ANSWER
    except trips.Unread:
        return NOT_READ
    return {"trips": [trips.listed_trip(trip) for trip in read["trips"]]}


@tools.tool
async def get_trip(ctx: RunContext[Turn], trip_reference: str, include_plans: bool = False) -> dict:
    """Read one trip of the customer: its status, its parties and items by number, the wishes
    in force under their ids, its budgets, its proposals by proposal reference with their
    options and suggestions, how long their prices are held, the open question, and the
    option accepted.

    Args:
        trip_reference: The trip's reference, six letters and digits.
        include_plans: Also return what planning found for each item, under
            `found_by_planning`. It may answer an earlier version of the trip, and none of it
            is an option: only a proposal's options can be chosen.
    """
    trip_id = trip_id_of(trip_reference)
    if trip_id is None:
        return no_reference(trip_reference)
    customer_id = ctx.deps.customer.customer_id
    try:
        read = await trips.read(ctx.deps.trips.get_trip(customer_id, trip_id, include_plans))
    except LookupError:
        return no_trip(trip_reference)
    except TimeoutError:
        return NO_ANSWER
    except trips.Unread:
        return NOT_READ
    return trips.shown_trip(read)


@tools.tool
async def read_earlier_messages(ctx: RunContext[Turn]) -> list[dict]:
    """Read the 20 messages of the conversation before the earliest one shown. Call it again to
    read further back; an empty list means the conversation starts there."""
    turn = ctx.deps
    found = await history.earlier(
        turn.messages, turn.customer.customer_id, turn.earliest, turn.count
    )
    if found:
        turn.earliest = found[0]["seq"]
    return [entry for message in found for entry in entries(message)]


def entries(message: dict) -> list[dict]:
    """A stored entry as `read_earlier_messages` returns it, its author set by its `kind`: the
    customer's words; the model's words from the front desk, with the desk, the request and the
    reference of each request sent; or a record from the agency's system. An outbound entry
    with no `kind`, stored before the field, is from the agency's system too."""
    if message["direction"] == "inbound":
        by = "customer"
    else:
        by = "front desk" if message.get("kind") == "agent" else "agency's system"
    read = {"seq": message["seq"], "from": by, "at": message["created_at"]}
    read["text"] = message["content"]
    sent = [
        {key: item[key] for key in ("desk", "request", "reference")}
        for item in message.get("sent") or []
    ]
    if sent:
        read["sent"] = sent
    return [read]


# --- the tools: what the Front Desk asks of others

NO_ORIGIN = (
    "The call holds no origin, so nothing was passed on: ask the customer which city the trip "
    "starts from."
)


@tools.tool(sequential=True)
async def request_inspiration(
    ctx: RunContext[Turn], preferences: str, budget_usd: int, origin: str | None = None
) -> dict:
    """Ask the destination desk for ideas for a trip, for a customer with no destination in
    mind. The ideas arrive in a later message.

    Args:
        preferences: The kind of trip wanted, in the customer's words.
        budget_usd: The customer's budget for the whole trip, in whole US dollars.
        origin: Where the trip starts, as the customer said it. Left out where the customer has
            named none.
    """
    if origin is None or not origin.strip():  # a field left out, and no word of it read
        return {"error": NO_ORIGIN}
    if budget_usd <= 0:
        return {"error": "The budget is not above zero: ask the customer for it in US dollars."}
    turn = ctx.deps
    turn.staged.append(
        InspirationRequested(
            conversation_id=turn.generated("conversation"),
            customer_id=turn.customer.customer_id,
            origin=origin.strip(),
            preferences=preferences,
            budget_usd=budget_usd,
        )
    )
    return {
        "passed_on": "The request for ideas is passed on to the destination desk. Its ideas "
        "arrive in a later message."
    }


@tools.tool(sequential=True)
async def request_support(
    ctx: RunContext[Turn], summary: str, details: str, trip_reference: str | None = None
) -> dict:
    """Ask the support desk for help beyond the agency's own tools, such as a refund or a
    complaint. Its answer arrives in a later message.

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
        try:
            await trips.read(turn.trips.get_trip(turn.customer.customer_id, trip_id))
        except LookupError:
            return no_trip(trip_reference)
        except TimeoutError:
            return NO_ANSWER
        except trips.Unread:
            return NOT_READ
    turn.staged.append(
        SupportRequested(
            ticket_id="sup-" + turn.generated("support.ticket"),
            customer_id=turn.customer.customer_id,
            trip_id=trip_id,
            summary=summary,
            details=details,
        )
    )
    return {
        "passed_on": "The request for help is passed on to the support desk. Its answer "
        "arrives in a later message."
    }


@dataclass
class Named:
    """A proposal of the customer's, named by its reference, and the read of its trip."""

    trip_id: int
    number: int  # the proposal's number within the trip
    read: dict  # the trip, as `TripsView` returns it


async def named_proposal(turn: Turn, proposal_reference: str) -> Named | dict:
    """The proposal named, looked up among the proposals of the customer's trips in
    `TripsView`; or the tool's error, for a string that is no proposal reference, a reference of
    no proposal of this customer, or a read not answered."""
    named = proposal_reference.strip()
    found = proposal_of(named)
    if found is None:
        return {
            "error": f"{proposal_reference!r} is no proposal reference. A proposal reference is "
            "a trip reference, a dash and the proposal's number, such as ABC234-2."
        }
    trip_id, number = found
    no_proposal = {"error": f"No proposal of this customer has the reference {named}."}
    try:
        read = await trips.read(turn.trips.get_trip(turn.customer.customer_id, trip_id))
    except LookupError:
        return no_proposal
    except TimeoutError:
        return NO_ANSWER
    except trips.Unread:
        return NOT_READ
    if number not in [proposal["proposal"] for proposal in read["proposals"]]:
        return no_proposal
    return Named(trip_id=trip_id, number=number, read=read)


@tools.tool(sequential=True)
async def reject_proposal(ctx: RunContext[Turn], proposal_reference: str, reason: str) -> dict:
    """Reject every option of a proposal, so that the booking desk proposes others for the same
    trip. Only for a "no" about these options alone, saying nothing of what is wanted: a "no"
    saying what the trip should be is a change_trip stating the customer's words in wishes, and
    a turn never calls both for one trip.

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
    held = turn.changes.get(found.trip_id)
    if held is not None:
        return {
            "error": f"A change request for trip {reference.trip_reference(found.trip_id)} is "
            f"staged in this turn already: {described(held)}. The change already brings new "
            f"options, so the rejection of proposal {named} was not passed on, and none is "
            "needed."
        }
    request = ProposalRejectionRequested(
        trip_id=found.trip_id,
        customer_id=turn.customer.customer_id,
        proposal=found.number,
        reason=reason,
    )
    turn.staged.append(request)
    turn.rejections[found.trip_id] = Rejection(request=request)
    return {
        "passed_on": f"The rejection of proposal {named} is passed on to the booking desk, with "
        "the reason. Its answer, other options or a question, arrives in a later message."
    }


# --- the tools: an option chosen, in two of the customer's messages


@tools.tool(sequential=True)
async def propose_selection(ctx: RunContext[Turn], proposal_reference: str, rank: int) -> dict:
    """Restate an option chosen by the customer, for the customer to confirm in the next
    message. Code writes the restatement as this turn's reply, in place of yours, and the choice
    is not passed on before the customer confirms it.

    Args:
        proposal_reference: The proposal's reference: its trip's reference, a dash, and the
            proposal's number.
        rank: The option's number in the proposal, from 1, as the proposal's message shows it.
    """
    turn = ctx.deps
    taken = turn.selection.called()  # whatever follows: accepted, or refused for any reason
    found_trip = proposal_of(proposal_reference.strip())
    sent = turn.selection.sent_for(found_trip[0] if found_trip else None)
    if sent is not None:  # its restatement would ask a second "yes"
        named = reference.proposal_reference(sent.trip_id, sent.proposal)
        return {
            "passed_on_already": f"Option {sent.rank} of proposal {named} is passed on to the "
            "booking desk in this turn already, so it is not restated."
        }
    found = await named_proposal(turn, proposal_reference)
    if isinstance(found, dict):
        return found
    try:
        option = selection.chosen(found.read, found.number, rank)
    except LookupError as missing:
        return {"error": str(missing)}
    named = reference.proposal_reference(found.trip_id, found.number)
    restated = selection.Restated(found.trip_id, found.number, rank, option, turn.sent)
    turn.selection.propose(restated, taken)
    return {
        "restated": f"Option {rank} of proposal {named} is restated to the customer by code, as "
        "this turn's reply in place of yours. The customer confirms it in the next message, "
        "and the choice is not passed on before then. End the turn with a short reply."
    }


@tools.tool(sequential=True)
async def confirm_selection(ctx: RunContext[Turn]) -> dict:
    """Pass the selection restated in the agency's last message on to the booking desk, where
    the customer's message confirms it. The tool checks that the restatement is the last
    message sent to the customer, and earlier than the customer's message; where it is not,
    nothing is passed on, and the answer says why."""
    turn = ctx.deps
    outcome = turn.selection.confirm(turn.customer.customer_id)
    if isinstance(outcome, OptionSelectionRequested):
        turn.staged.append(outcome)
        named = reference.proposal_reference(outcome.trip_id, outcome.proposal)
        return {
            "passed_on": f"The choice of option {outcome.rank} of proposal {named} is passed on "
            "to the booking desk. Its answer, the selection recorded or the reason of a refusal, "
            "arrives in a later message."
        }
    if outcome == "sent_already":
        return {
            "passed_on_already": "The selection is passed on in this turn already: nothing "
            "more was."
        }
    return {"error": unsent(outcome, turn.selection.held)}


# The answers of `confirm_selection` sending nothing, kept as sentences until the tools answer
# in fields.
NOTHING_HELD = (
    "No selection awaits the customer's confirmation, so nothing was passed on. Where the "
    "customer chooses an option, call propose_selection with the proposal's reference "
    "and the option's rank: the customer confirms it in the next message."
)
PROPOSED = (
    "propose_selection was called in this turn, so nothing was passed on: a selection "
    "is confirmed in the message after its restatement."
)


def unsent(why: selection.Unsent, held: "selection.Held | selection.Restated | None") -> str:
    """Why `confirm_selection` sent nothing, for the model. A selection loaded with no record
    of its choice awaiting, as an earlier build stored it, is told as none awaiting: it ends at
    the turn's end, and the customer names the option again."""
    if why == "proposed":
        return PROPOSED
    if why == "before_record":
        chosen = held.selection
        named = (
            f"option {chosen.rank} of proposal "
            f"{reference.proposal_reference(chosen.trip_id, chosen.proposal)}"
        )
        return (
            f"The customer's message was sent before the restatement of {named} was saved, so "
            f"it confirms nothing, and nothing was passed on. Restate {named} with "
            "propose_selection, for the customer to confirm it in the next message."
        )
    return NOTHING_HELD


# --- the tools: a trip opened, changed, or a suggestion taken


def contract_error(error: ValidationError) -> dict:
    """The contract's error, for the model to mend the call."""
    found = "; ".join(
        f"{'.'.join(str(part) for part in each['loc'])}: {each['msg']}" for each in error.errors()
    )
    return {"error": f"The request breaks the booking contract, so nothing was passed on: {found}."}


def words_of(wishes: str | None) -> str:
    """The customer's words about wishes, as given, with the spaces at their ends cut."""
    return (wishes or "").strip()


APPROVED = (
    "The trip was approved: this change reopens it, so the customer chooses an option again "
    "once the new options are proposed."
)

NO_CHANGE = (
    "The call states no change, so nothing was passed on: state each change asked in the "
    "customer's message in its list, or the customer's new words about wishes in wishes."
)


@tools.tool(sequential=True)
async def request_trip(
    ctx: RunContext[Turn],
    parties: list[PartyStated],
    flights: list[FlightsStated] = [],
    stays: list[StayStated] = [],
    budgets: list[BudgetStated] = [],
    wishes: str | None = None,
    written_by: str | None = None,
) -> dict:
    """Open a new trip, stated whole in one call, once the conversation holds who comes, and
    each journey and each stay with its places and dates. The tool numbers the parties and the
    items; the booking desk's answer, the trip opened or the reason of a refusal, arrives in a
    later message.

    Args:
        parties: Every party of the trip. People who always move together are one party, with
            its name, its adults, its children's ages and its infants held on a lap.
        flights: Each flights item, with the names of its parties, its journeys in travel
            order, and optionally the price range of that item alone. Empty for none.
        stays: Each stay, with the names of its parties, the city, the check-in and check-out
            dates, optionally the rooms, and optionally the price range of that item alone.
            Empty for none.
        budgets: Each budget for the whole trip, for the flights or for the stays. Empty for
            none. A limit over several items of a new trip is stated on each item's own entry,
            or for their kind, or in a later change, once the items have numbers.
        wishes: The customer's words about wishes, every wish of the conversation, as said,
            with no format and nothing else. Left out where the customer states none.
        written_by: The name of the customer's own party. Left out where the customer is no
            party of the trip.
    """
    turn = ctx.deps
    try:
        stated, writer = requirements.opened(parties, flights, stays, budgets, written_by)
    except requirements.Refused as refused:
        return {"error": str(refused)}
    except ValidationError as error:
        return contract_error(error)
    turn.staged.append(
        TripRequested(
            **stated.model_dump(),
            conversation_id=turn.generated("conversation"),
            customer_id=turn.customer.customer_id,
            preferences=words_of(wishes),
            written_by=writer,
        )
    )
    return {
        "passed_on": "The request for a new trip is passed on to the booking desk. The trip "
        "opened, with its reference, or the reason of a refusal, arrives in a later message."
    }


@tools.tool(sequential=True)
async def change_trip(
    ctx: RunContext[Turn],
    trip: str,
    reason: str,
    remove_parties: list[str] = [],
    remove_items: list[int] = [],
    add_parties: list[PartyAdded] = [],
    add_flights: list[FlightsStated] = [],
    add_stays: list[StayStated] = [],
    move_items: list[ItemMoved] = [],
    widen_dates: list[DatesWidened] = [],
    set_rooms: list[RoomsSet] = [],
    set_budgets: list[BudgetStated] = [],
    set_item_budgets: list[ItemsBudget] = [],
    wishes: str | None = None,
    written_by: str | None = None,
) -> dict:
    """Change a trip: every change asked in the customer's message, in one call, each kind in
    its own list, the other lists left empty. A "no" to a proposal's options saying what the
    trip should be is a change, stating the customer's words in wishes, never beside a
    reject_proposal for the trip: the change already brings new options. The tool applies them to the trip in force, in a
    fixed order: the removals (a party removed leaves every item, and an item left with no
    party leaves with it), the parties added, the items added, then the moves, the windows,
    the rooms and the budgets. An item keeps its number, and with it its wishes, when it is
    moved, widened or given rooms. So for a party replaced on its only item in one call (the
    first removed, the new one added to that item), the item is absent when the new one joins
    it, and nothing is sent: add the new party to the item in one call, then remove the other
    party in a second call of the same turn, which starts from the first. A second call for
    the same trip in one turn adds to the change staged by the first, and the booking desk
    receives one change request. Its answer arrives in a later message.

    Args:
        trip: The trip's reference, six letters and digits.
        reason: What changes and why, in the customer's words.
        remove_parties: The names of the parties leaving the trip.
        remove_items: The numbers of the items removed, as get_trip shows them.
        add_parties: Each party joining the trip, with its name, its adults, its children's
            ages, its infants held on a lap, and the numbers of the items of the trip joined by
            it.
        add_flights: Each flights item added, shaped as in request_trip, its own price range
            included. The tool gives it its number.
        add_stays: Each stay added, shaped as in request_trip, its own price range included.
            The tool gives it its number.
        move_items: Each item moved by a number of days, every date of it.
        widen_dates: Each item with its dates widened by a number of days each way. A stay
            whose check-in or check-out falls on a journey of the trip's flights is widened
            only through the flights: widen the flights item, and never name the stay here.
            Its other end keeps its dates.
        set_rooms: Each stay and its number of rooms.
        set_budgets: Each budget for the whole trip, for the flights or for the stays: the
            ends stated replace those of the budget in force for that target, and the others
            stay.
        set_item_budgets: Each budget on items of the trip, named by their numbers as get_trip
            shows them: the ends stated replace those of the budget in force on those items,
            and the others stay. The limit of an item added by this call is stated on its own
            entry.
        wishes: The customer's new words about wishes in this message, as said, never the
            wishes in force. Left out where the message states none.
        written_by: The name of the customer's own party. Left out where the customer is no
            party of the trip.
    """
    trip_id = trip_id_of(trip)
    if trip_id is None:
        return no_reference(trip)
    turn = ctx.deps
    said = words_of(wishes)
    edits = requirements.Edits(
        remove_parties=remove_parties,
        remove_items=remove_items,
        add_parties=add_parties,
        add_flights=add_flights,
        add_stays=add_stays,
        move_items=move_items,
        widen_dates=widen_dates,
        set_rooms=set_rooms,
        set_budgets=set_budgets,
        set_item_budgets=set_item_budgets,
    )
    if not said and not any(vars(edits).values()):
        return {"error": NO_CHANGE}
    rejected = turn.rejections.get(trip_id)
    if rejected is not None:
        not_sent = f'the words "{said}" and the changes of this call' if said else "its changes"
        return after_rejection(rejected.request, not_sent)
    held = turn.changes.get(trip_id)
    if held is not None and held.taken is not None:
        not_sent = f'the words "{said}" and the changes of this call' if said else "its changes"
        return one_request(trip_id, described(held), not_sent)
    if held is not None:
        start = held.then
    else:
        try:
            read = await trips.read(turn.trips.get_trip(turn.customer.customer_id, trip_id))
        except LookupError:
            return no_trip(trip)
        except TimeoutError:
            return NO_ANSWER
        except trips.Unread:
            return NOT_READ
        start = requirements.start(read)
    try:
        composed = requirements.changed(start, edits, written_by)
        writer = composed.written_by
        if held is not None:
            said = "\n".join(words for words in (held.request.preferences, said) if words)
            if writer is None:
                writer = held.request.written_by
        request = TripChangeRequested(
            trip_id=trip_id,
            customer_id=turn.customer.customer_id,
            requirements=composed.requirements,
            requirements_revision=start.revision,
            preferences=said,
            withdrawn_wishes=[],
            written_by=writer,
            reason=reason if held is None else f"{held.request.reason}\n{reason}",
        )
    except requirements.Refused as refused:
        return {"error": str(refused)}
    except ValidationError as error:
        return contract_error(error)
    if held is not None:
        (place,) = [n for n, staged in enumerate(turn.staged) if staged is held.request]
        turn.staged[place] = request
    else:
        turn.staged.append(request)
    turn.changes[trip_id] = Change(request=request, then=composed.then)
    answer = {
        "passed_on": f"The change of trip {reference.trip_reference(trip_id)} is passed on to the "
        "booking desk. Its answer, new options or a question, arrives in a later message."
    }
    if composed.items_left:
        answer["items_left"] = composed.items_left
    if composed.budgets_left:
        answer["budgets_left"] = [
            f"the budget on {covered}: no item covered by it is on the trip any more"
            for covered in composed.budgets_left
        ]
    if start.approved:
        answer["approved"] = APPROVED
    return answer


def one_request(trip_id: int, staged: str, not_sent: str) -> dict:
    """The answer of a call for a trip whose change request is staged in this turn already."""
    return {
        "error": f"A change request for trip {reference.trip_reference(trip_id)} is staged in "
        f"this turn already: {staged}. Nothing of this call was passed on: not sent are "
        f"{not_sent}. The line written by code for the change tells the customer which part "
        "was not sent, to be said again once the booking desk has answered."
    }


def after_rejection(rejected: ProposalRejectionRequested, not_sent: str) -> dict:
    """The answer of a change call for a trip whose proposal's rejection is staged in this turn
    already: the rejection brings new options, and a turn stages no change beside it."""
    named = reference.proposal_reference(rejected.trip_id, rejected.proposal)
    return {
        "error": f"The rejection of proposal {named} is staged in this turn already, with the "
        f'reason "{rejected.reason}". The rejection already brings new options for trip '
        f"{reference.trip_reference(rejected.trip_id)}, and a turn stages no change of a trip "
        f"beside a rejection of its proposal. Nothing of this call was passed on: not sent are "
        f"{not_sent}. The line written by code for the rejection tells the customer which part "
        "was not sent, to be said again once the booking desk has answered."
    }


def described(held: Change) -> str:
    """The change request staged for a trip, in words for a tool message."""
    if held.taken is not None:
        return f'the suggestion "{held.taken}" taken'
    staged = f'the change "{held.request.reason}"'
    if held.request.preferences:
        staged += f', with the words "{held.request.preferences}"'
    return staged


@tools.tool(sequential=True)
async def take_suggestion(ctx: RunContext[Turn], trip_reference: str, suggestion: int) -> dict:
    """Take one suggestion of the trip's latest proposal, or of its open question, as the
    customer's change of the trip. The booking desk plans the items changed by it again, and
    its answer arrives in a later message.

    Args:
        trip_reference: The trip's reference, six letters and digits.
        suggestion: The suggestion's number in the list of the latest proposal or of the open
            question, from 1, as get_trip and the agency's messages show it.
    """
    trip_id = trip_id_of(trip_reference)
    if trip_id is None:
        return no_reference(trip_reference)
    turn = ctx.deps
    rejected = turn.rejections.get(trip_id)
    if rejected is not None:
        return after_rejection(rejected.request, f"suggestion {suggestion} of the list")
    held = turn.changes.get(trip_id)
    if held is not None:
        return one_request(trip_id, described(held), f"suggestion {suggestion} of the list")
    try:
        read = await trips.read(turn.trips.get_trip(turn.customer.customer_id, trip_id))
    except LookupError:
        return no_trip(trip_reference)
    except TimeoutError:
        return NO_ANSWER
    except trips.Unread:
        return NOT_READ
    answered = read["clarification"] or (read["proposals"][-1] if read["proposals"] else None)
    listed = answered["suggestions"] if answered else []
    if not listed:
        return {"error": f"Trip {reference.trip_reference(trip_id)} holds no suggestion to take."}
    if not 1 <= suggestion <= len(listed):
        return {
            "error": f"No suggestion {suggestion}: the suggestions of trip "
            f"{reference.trip_reference(trip_id)} are numbered 1 to {len(listed)}."
        }
    chosen = Suggestion.model_validate(listed[suggestion - 1])
    request = TripChangeRequested(
        trip_id=trip_id,
        customer_id=turn.customer.customer_id,
        requirements=chosen.requirements,
        requirements_revision=answered["requirements_revision"],
        preferences="",
        withdrawn_wishes=chosen.withdrawn_wishes,
        written_by=None,
        reason=chosen.label,
    )
    turn.staged.append(request)
    approved = read["status"] == "approved"
    turn.changes[trip_id] = Change(request=request, taken=chosen.label)
    answer = {
        "passed_on": f'The suggestion "{chosen.label}" of trip '
        f"{reference.trip_reference(trip_id)} is passed on to the booking desk. Its answer, "
        "new options or a question, arrives in a later message."
    }
    if approved:
        answer["approved"] = APPROVED
    return answer
