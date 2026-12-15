"""The Front Desk's agent: a PydanticAI agent answering with text, its turn's dependencies, its
instructions, and its tools.

A turn answers every message of the customer not yet answered, in one reply, run by PydanticAI with
no user prompt on the turn's history: the view of its window (`history.view`), made PydanticAI's
messages by the adapter (`adapter.py`), the only glue to the framework. The run's new messages go
back through the adapter as the steps of the turn's `run` entry. Its instructions are the prompt
file, rendered on every turn with the two values given to a turn beside the messages: the day of the
newest message answered, the date in UTC of its `created_at` with its day of the week, and the
customer's full name. No clock is read for the day, so a turn run again, or a message delivered
again, reads the same text.

The tools are thin functions. None takes or shows an id of the system: a trip is named by its
trip reference and a proposal by its proposal reference, converted here and checked against
the customer's own trips through `TripsView`. A tool asking another context for something
stages a request on the turn, under an id generated from the turn's anchoring event, and
publishes nothing itself: the turn's code hands the requests to the activation after the
reply, and the activator publishes them after the commit. A tool's mistake, such as a
reference of no trip of the customer, is returned to the model as a tool message: its cause, a
value of one enumeration set by the code path refusing (`causes.py`), beside a sentence.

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
(`selection.py`). The two tools read and write the turn's one variable of it alone, and never the
`Customer`'s pending selection. Any call of `propose_selection` takes the selection loaded out of
the variable at its entry, whatever follows; accepted, it sets the option chosen there, and the
turn's code stores a record of the choice awaiting, restating it. `confirm_selection` stages
`booking.OptionSelectionRequested` for the selection loaded, where every message answered by the
turn came after its record, and takes it out of the variable, noting its trip as sent: a later
`propose_selection` for that trip in the turn sets nothing, so the customer is not asked to confirm
a choice passed on already. Both answer in fields: what was set, sent or left, naming each option by
its proposal reference and rank, or why nothing was sent.

A turn makes at most ten model requests. A tool's retries are allowed up to the same number,
so the limit of requests ends a turn gone wrong, and the turn's code answers it.

No code reads the model's words: a tool takes the model's words as fields, passes them on or
quotes them as given, and decides nothing from them. Code writes no line for a request: the
turn's `agent` entry holds the fields of each request staged by a staging tool, and the channel
marks it from them. A staging tool answers in fields (`answered`): the desk, the request, the
reference, the request's typed content, what this call staged, each part of the call not sent,
and what the desk answers with; never the call's reason, the customer's words about wishes, a
summary written by the model, or a suggestion's label. The model tells the customer from them.
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Literal

from agentic_eda.contracts import EventContract
from agentic_eda.publishing import derived_id
from agentic_eda.state_view import StateView
from pydantic import ValidationError
from pydantic_ai import Agent, RunContext, capture_run_messages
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
from travel_agency.events.customer import RequestSent
from travel_agency.events.support import SupportRequested
from travel_agency.reference import proposal_of, trip_id_of

from . import adapter, history, model, prompts, records, requirements, selection, trips
from .causes import refusal
from .customer import Customer, PendingSelection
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

# The tools whose answers are kept in the turn's `run` entry: the six staging tools and the two
# selection tools. A tool named nowhere, such as a read, has its answer kept nowhere, since a
# read replayed in a later turn would show a past state as the present one.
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


@dataclass
class Turn:
    """What a turn's tools read and stage."""

    customer: Customer
    trips: trips.Trips
    messages: StateView  # the view of the table `messages`
    anchor: str  # the id of the event anchoring the turn's generated ids
    day: date  # the day of the newest message answered by the turn, in UTC
    sent: datetime  # the `created_at` of the newest message answered, stamped by its channel
    earliest: int  # the `seq` of the earliest message shown to the turn
    count: int  # the customer's count of messages, as loaded
    # The turn's one variable of the pending selection, read and written by the two tools.
    selection: selection.Pending = field(default_factory=lambda: selection.Pending(None))
    staged: list["Staged"] = field(default_factory=list)  # the requests, in order
    numbered: Counter = field(default_factory=Counter)  # the ids generated, by name
    changes: dict[int, "Change"] = field(default_factory=dict)  # by trip id: its change staged
    rejections: dict[int, "Rejection"] = field(default_factory=dict)  # by trip id: its rejection
    # By the provider's id of a call, the later call of the turn replacing its request or choice.
    replaced: dict[str, str] = field(default_factory=dict)
    # The selection loaded and left at the first call of `propose_selection`, if any.
    left: PendingSelection | None = None

    def stage(self, request: EventContract, kind: "RequestSent | Literal['choice']") -> None:
        """A request staged by a tool, with its kind as the tool states it."""
        self.staged.append(Staged(request, kind))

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
    its record."""

    request: EventContract
    kind: "RequestSent | Literal['choice']"


@dataclass
class Change:
    """The change request staged by the turn for one trip: by `change_trip`, with the start of a
    second call of the turn, or by `take_suggestion`, with the suggestion's label."""

    request: TripChangeRequested
    call: str  # the provider's id of the call staging it
    content: dict  # the request's typed content, against the trip in force
    kind: RequestSent  # `trip_change`, or `suggestion_taken`
    then: requirements.Start | None = None  # the start of a second `change_trip` call


@dataclass
class Rejection:
    """The rejection staged by the turn for a proposal of one trip."""

    request: ProposalRejectionRequested
    content: dict  # the request's typed content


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


@dataclass
class Ran:
    """A turn's run: the model's words, None at the limit of model requests; the run's new
    messages, for the adapter; the usage summed by PydanticAI over every request of the run;
    and whether the run reached the limit."""

    words: str | None
    new: list
    usage: RunUsage
    at_limit: bool


async def converse(turn: Turn, shown: list[history.Shown]) -> Ran:
    """The model's run on the turn's history (`history.view`), with no user prompt: the history
    ends in a request, the customer's last message or a fact stored after it. At the limit of
    model requests the run raises, and its usage and its new messages are kept all the same:
    PydanticAI adds each request's usage to the object handed to it, and the messages of a run
    are captured as they are made."""
    sent = adapter.messages(shown)
    usage = RunUsage()
    with capture_run_messages() as captured:
        try:
            result = await front_desk.run(
                None,
                message_history=sent,
                deps=turn,
                usage_limits=UsageLimits(request_limit=REQUESTS),
                usage=usage,
            )
        except UsageLimitExceeded:
            return Ran(None, captured[len(sent) :], usage, at_limit=True)
    return Ran(result.output, result.new_messages(), usage, at_limit=False)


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


NO_ANSWER = "TripsView did not answer in time. Try again, or tell the customer."
NOT_READ = "TripsView could not read the trip now. Try again, or tell the customer."


def not_answered() -> dict:
    return refusal("read_timed_out", NO_ANSWER)


def not_read() -> dict:
    return refusal("read_failed", NOT_READ)


def no_trip(reference: str) -> dict:
    return refusal(
        "no_such_trip", f"No trip of this customer has the reference {reference.strip()}."
    )


def no_reference(text: str) -> dict:
    return refusal(
        "not_a_trip_reference",
        f"{text!r} is no trip reference. A trip reference has six letters and digits, such as "
        "ABC234: take it from the conversation or from list_customer_trips.",
    )


@tools.tool
async def list_customer_trips(ctx: RunContext[Turn]) -> dict:
    """List the customer's trips, each by its trip reference and status, with its parties'
    names and its items."""
    try:
        read = await trips.read(ctx.deps.trips.list_customer_trips(ctx.deps.customer.customer_id))
    except TimeoutError:
        return not_answered()
    except trips.Unread:
        return not_read()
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
        return not_answered()
    except trips.Unread:
        return not_read()
    return trips.shown_trip(read)


@tools.tool
async def read_earlier_messages(ctx: RunContext[Turn]) -> list[dict]:
    """Return the 20 stored entries of the conversation before the earliest entry shown, oldest
    first, each with its seq, its kind, its author and its time: the customer's words, a record
    of the agency's system, the front desk's words with each request sent in their turn, or the
    front desk's calls, by name and arguments, with no results. Call it again to go further
    back; an empty list means the conversation starts there."""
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
    staged: Literal["new", "joined", "nothing"] = "new",
    not_sent: list[dict] | None = None,
) -> dict:
    """A staging tool's answer, in fields: the request's desk, kind and reference, as its `sent`
    item names them (`records.requested`), its typed content, what this call staged (`new`, a
    change `joined` to the one staged by an earlier call, or `nothing` where the turn's request
    for the trip stands), each part of the call not sent, and what the desk answers with."""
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
    rejected = turn.rejections.get(trip_id)
    if rejected is not None:
        return answered(rejected.request, rejected.content, "proposal_rejection", "nothing")
    held = turn.changes.get(trip_id)
    if held is not None:
        return answered(held.request, held.content, held.kind, "nothing")
    return None


NO_ORIGIN = (
    "The call holds no origin, so nothing was passed on: ask the customer which city the trip "
    "starts from."
)
NO_BUDGET = "The budget is not above zero: ask the customer for it in US dollars."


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
        return refusal("no_origin", NO_ORIGIN)
    if budget_usd <= 0:
        return refusal("budget_not_above_zero", NO_BUDGET)
    turn = ctx.deps
    request = InspirationRequested(
        conversation_id=turn.generated("conversation"),
        customer_id=turn.customer.customer_id,
        origin=origin.strip(),
        preferences=preferences,
        budget_usd=budget_usd,
    )
    turn.stage(request, "ideas")
    return answered(request, {"origin": request.origin, "budget_usd": budget_usd}, "ideas")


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
            return not_answered()
        except trips.Unread:
            return not_read()
    request = SupportRequested(
        ticket_id="sup-" + turn.generated("support.ticket"),
        customer_id=turn.customer.customer_id,
        trip_id=trip_id,
        summary=summary,
        details=details,
    )
    turn.stage(request, "help")
    trip = None if trip_id is None else reference.trip_reference(trip_id)
    return answered(request, {"trip": trip}, "help")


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
        return refusal(
            "not_a_proposal_reference",
            f"{proposal_reference!r} is no proposal reference. A proposal reference is a trip "
            "reference, a dash and the proposal's number, such as ABC234-2.",
        )
    trip_id, number = found
    no_proposal = refusal(
        "no_such_proposal", f"No proposal of this customer has the reference {named}."
    )
    try:
        read = await trips.read(turn.trips.get_trip(turn.customer.customer_id, trip_id))
    except LookupError:
        return no_proposal
    except TimeoutError:
        return not_answered()
    except trips.Unread:
        return not_read()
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
    if found.trip_id in turn.changes:  # the change brings new options: nothing to say again
        return staged_for(turn, found.trip_id)
    request = ProposalRejectionRequested(
        trip_id=found.trip_id,
        customer_id=turn.customer.customer_id,
        proposal=found.number,
        reason=reason,
    )
    turn.stage(request, "proposal_rejection")
    rejection = Rejection(request=request, content={"proposal": named})
    turn.rejections[found.trip_id] = rejection
    return answered(request, rejection.content, "proposal_rejection")


# --- the tools: an option chosen, in two of the customer's messages


@tools.tool(sequential=True)
async def propose_selection(ctx: RunContext[Turn], proposal_reference: str, rank: int) -> dict:
    """Set the option the customer chose as the choice awaiting a yes. It passes nothing on:
    the agency's system shows the customer a record restating the option beside your words, and
    only a later message of the customer, written after that record, can confirm it. The answer
    names the option set and any choice it replaced; a refused call still ends a choice
    awaiting from an earlier turn, and names it under `left`.

    Args:
        proposal_reference: The proposal's reference: its trip's reference, a dash, and the
            proposal's number.
        rank: The option's number in its proposal, from 1, as the record delivering the
            proposal shows it.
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
    except LookupError as missing:  # the one lookup of the call: the proposal's option
        return {**refusal("no_such_option", str(missing)), **left}
    named = reference.proposal_reference(found.trip_id, found.number)
    restated = selection.Restated(
        found.trip_id, found.number, rank, option, turn.sent, call=ctx.tool_call_id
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
    """Send the choice awaiting a yes on to the booking desk, when the messages you answer
    confirm it. Code holds the choice, never read from the conversation: it is sent only where
    an earlier turn set it and every message you answer came after its record, and never after
    a call of propose_selection in the same turn. Otherwise nothing is sent, and the answer's
    `outcome` says why."""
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
    if outcome == "sent_already":
        (sent,) = turn.selection.sent.values()
        return {"outcome": "sent_already", "sent": option_of(sent)}
    if outcome == "before_record":
        return {"outcome": "before_record", "held": option_of(held.selection)}
    if outcome == "proposed" or turn.left is not None:
        awaiting = option_of(held) if isinstance(held, selection.Restated) else None
        left = None if turn.left is None else option_of(turn.left)
        return {"outcome": "proposed_in_this_turn", "left": left, "awaiting": awaiting}
    return {"outcome": "nothing_held"}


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
    return refusal(
        "contract_error",
        f"The request breaks the booking contract, so nothing was passed on: {found}.",
    )


def words_of(wishes: str | None) -> str:
    """The customer's words about wishes, as given, with the spaces at their ends cut."""
    return (wishes or "").strip()


NO_CHANGE = (
    "The call states no change, so nothing was passed on: state each change of the trip asked "
    "in the messages you answer in its list, or the customer's new words about wishes in "
    "wishes."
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
        return refusal(refused.cause, str(refused))
    except ValidationError as error:
        return contract_error(error)
    request = TripRequested(
        **stated.model_dump(),
        conversation_id=turn.generated("conversation"),
        customer_id=turn.customer.customer_id,
        preferences=words_of(wishes),
        written_by=writer,
    )
    turn.stage(request, "new_trip")
    content = requirements.opened_content(stated)
    content["wishes_attached"] = bool(request.preferences)
    content["written_by"] = None if writer is None else stated.parties[writer - 1].name
    return answered(request, content, "new_trip")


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
    """Change a trip: every change of the trip asked in the messages you answer, in one call,
    each kind in its own list, the other lists left empty. A "no" to a proposal's options
    saying what the trip should be is a change, stating the customer's words in wishes, never
    beside a reject_proposal for the trip: the change already brings new options. The tool
    applies them to the trip in force, in a fixed order: the removals (a party removed leaves
    every item, and an item left with no party leaves with it), the parties added, the items
    added, then the moves, the windows, the rooms and the budgets. An item keeps its number, and
    with it its wishes, when it is moved, widened or given rooms. So for a party replaced on its
    only item in one call (the first removed, the new one added to that item), the item is
    absent when the new one joins it, and nothing is sent: add the new party to the item in one
    call, then remove the other party in a second call of the same turn, which starts from the
    first. A second call for the same trip in one turn adds to the change staged by the first,
    and the booking desk receives one change request. Its answer arrives in a later message.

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
        wishes: The customer's new words about wishes in the messages you answer, as said,
            never the wishes in force. Left out where those messages state none.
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
        return refusal("no_change", NO_CHANGE)
    held = turn.changes.get(trip_id)
    if trip_id in turn.rejections or (held is not None and held.kind == "suggestion_taken"):
        answer = staged_for(turn, trip_id)
        answer["not_sent"] = [{"part": "changes"}] * any(vars(edits).values())
        answer["not_sent"] += [{"part": "wishes"}] * bool(said)
        return answer
    if held is not None:
        start = held.then
    else:
        try:
            read = await trips.read(turn.trips.get_trip(turn.customer.customer_id, trip_id))
        except LookupError:
            return no_trip(trip)
        except TimeoutError:
            return not_answered()
        except trips.Unread:
            return not_read()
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
        return refusal(refused.cause, str(refused))
    except ValidationError as error:
        return contract_error(error)
    content = {**composed.content, "wishes_attached": bool(request.preferences)}
    if held is not None:
        (place,) = [n for n, staged in enumerate(turn.staged) if staged.request is held.request]
        turn.staged[place] = Staged(request, "trip_change")
        turn.replaced[held.call] = ctx.tool_call_id
        content = {
            **requirements.joined(held.content, composed.content),
            "wishes_attached": bool(request.preferences),
        }
    else:
        turn.stage(request, "trip_change")
    turn.changes[trip_id] = Change(
        request=request,
        call=ctx.tool_call_id,
        content=content,
        kind="trip_change",
        then=composed.then,
    )
    return answered(request, content, "trip_change", "new" if held is None else "joined")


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
    answer = staged_for(turn, trip_id)
    if answer is not None:
        answer["not_sent"] = [{"part": "suggestion", "suggestion": suggestion}]
        return answer
    try:
        read = await trips.read(turn.trips.get_trip(turn.customer.customer_id, trip_id))
    except LookupError:
        return no_trip(trip_reference)
    except TimeoutError:
        return not_answered()
    except trips.Unread:
        return not_read()
    offering = read["clarification"] or (read["proposals"][-1] if read["proposals"] else None)
    listed = offering["suggestions"] if offering else []
    if not listed:
        return refusal(
            "no_suggestion",
            f"Trip {reference.trip_reference(trip_id)} holds no suggestion to take.",
        )
    if not 1 <= suggestion <= len(listed):
        return refusal(
            "no_such_suggestion",
            f"No suggestion {suggestion}: the suggestions of trip "
            f"{reference.trip_reference(trip_id)} are numbered 1 to {len(listed)}.",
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
    turn.stage(request, "suggestion_taken")
    content = {"suggestion": suggestion, "reopens_approved_trip": read["status"] == "approved"}
    turn.changes[trip_id] = Change(
        request=request, call=ctx.tool_call_id, content=content, kind="suggestion_taken"
    )
    return answered(request, content, "suggestion_taken")
