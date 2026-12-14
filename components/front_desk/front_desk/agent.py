"""The Front Desk's agent: a PydanticAI agent answering with text, its turn's dependencies, its
instructions, its tools, and the output validator.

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

A selection takes two of the customer's messages (`selection.py`). `propose_selection` makes
the turn's reply code's restatement of the option, in place of the model's words, and the
turn's code records the pending selection with the reply's `seq`. `confirm_selection` stages
`booking.OptionSelectionRequested` for the selection held at the start of the turn, under the
four conditions, and clears it. `propose_selection` of the option just confirmed in the same
turn restates nothing, so the customer is not asked to confirm a choice passed on already. Its
answer, and that of a second `confirm_selection`, stands under `passed_on_already` and not
under `error`, since the prompt reads an error as nothing passed on. A restating turn tells
each other request staged by it in a line written by code, and the line of a change carries
the notes of the tools' answers about it.

A turn makes at most ten model requests. Tool and output retries are allowed up to the same
number, so the limit of requests ends a turn gone wrong, and the turn's code answers it.

The output validator sends back a reply claiming, said with I or we or as this turn's act, a
request of a named kind not staged by the turn, or claiming something booked or reserved. It
reads English words: a claim in another language is not caught by code, and the evaluation
measures it. The model's words of a turn restating a selection are never sent, and are not
checked.
"""

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime

from agentic_eda.contracts import EventContract
from agentic_eda.publishing import derived_id
from agentic_eda.state_view import StateView
from pydantic import ValidationError
from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, UserPromptPart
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
    held: PendingSelection | None = None  # the pending selection, as loaded
    staged: list[EventContract] = field(default_factory=list)  # the requests, in order
    numbered: Counter = field(default_factory=Counter)  # the ids generated, by name
    changes: dict[int, "Change"] = field(default_factory=dict)  # by trip id: its change staged
    proposed: bool = False  # whether the turn called `propose_selection`
    restated: selection.Restated | None = None  # the option restated as the turn's reply
    confirmed: bool = False  # whether the turn staged the selection held

    def change_of(self, request: EventContract) -> "Change | None":
        """The change staged as `request`, or None for a request of another kind."""
        found = [change for change in self.changes.values() if change.request is request]
        return found[0] if found else None

    def rejection_of(self, trip_id: int) -> ProposalRejectionRequested | None:
        """The rejection staged by the turn for a proposal of the trip, or None."""
        found = [
            request
            for request in self.staged
            if isinstance(request, ProposalRejectionRequested) and request.trip_id == trip_id
        ]
        return found[0] if found else None

    def generated(self, name: str) -> str:
        """The next id of `name` in this turn, generated from the anchoring event: a turn run
        again generates the same ids in the same order."""
        ordinal = self.numbered[name]
        self.numbered[name] += 1
        return derived_id(SOURCE, self.anchor, name, ordinal)


@dataclass
class Change:
    """The change request staged by the turn for one trip: by `change_trip`, with the start of a
    second call of the turn, or by `take_suggestion`, with the suggestion's label. It holds the
    notes of the tools' answers too, for the line telling the change in a restating turn: the
    items and the budgets leaving with it, the approved trip reopened by it, and each part of a
    later call for the trip not sent."""

    request: TripChangeRequested
    then: requirements.Start | None = None  # the start of a second `change_trip` call
    taken: str | None = None  # the label of the suggestion taken
    items_left: list[str] = field(default_factory=list)  # each in the words of `items_left`
    budgets_left: list[str] = field(default_factory=list)  # each budget's coverage, in words
    reopens: bool = False  # whether the trip was approved
    not_sent: list[str] = field(default_factory=list)  # each part not sent, for the customer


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


def conversation(window: list[dict], seq: int) -> tuple[list, str]:
    """The window as the model reads it: the customer's messages as the user's, the Front
    Desk's as the model's own, in order, and the turn's own message last, as the message to
    answer. A message of the Front Desk stored after the turn's own (a fact told meanwhile)
    comes just before it, opened by `TOLD_MEANWHILE`: the last message of a request is the one
    answered, and a request ending with the model's own words would be read on some routes as
    a reply to continue, while the marker keeps the customer from being read as answering a
    message not yet seen."""
    (own,) = [message for message in window if message["seq"] == seq]
    others = [message for message in window if message["seq"] != seq]
    earlier = [
        ModelRequest(parts=[UserPromptPart(content=m["content"])])
        if m["direction"] == "inbound"
        else ModelResponse(parts=[TextPart(content=told(m, seq))])
        for m in others
    ]
    return earlier, own["content"]


def told(message: dict, seq: int) -> str:
    """A message of the Front Desk as the model reads it: marked where it was stored after
    message `seq`."""
    if message["seq"] > seq:
        return f"{TOLD_MEANWHILE}\n{message['content']}"
    return message["content"]


# --- the tools: what the Front Desk answers itself

FAQ = (
    (
        ("commission", "fee", "charge", "service cost"),
        "Fees: the agency adds no fee of its own, so an option costs the total shown with it "
        "in its proposal. Asking for ideas, for options and for changes costs nothing.",
    ),
    (
        ("cancel", "refund"),
        "Cancellation: a proposal shows the cancellation terms of each stay. The agency adds no "
        "fee for a cancellation. A request for a refund is passed on to the support desk.",
    ),
    (
        ("baggage", "luggage", "bag", "suitcase"),
        "Baggage: a proposal does not show the baggage included with its flights. A question "
        "about baggage is passed on to the support desk.",
    ),
    (
        ("book", "reserv", "pay", "deposit", "confirm"),
        "Booking: the agency proposes options for a trip, and the customer chooses one and "
        "confirms the choice in a second message. Each proposal shows until when its prices "
        "are held.",
    ),
)


@tools.tool_plain
async def lookup_agency_faq(question: str) -> str:
    """Look up the agency's FAQ: its fees, cancellations, baggage, and how booking works.

    Args:
        question: The customer's question, in the customer's words.
    """
    asked = question.lower()
    for keywords, entry in FAQ:
        if any(re.search(rf"\b{keyword}", asked) for keyword in keywords):
            return entry
    return "The agency's FAQ holds no entry on that question."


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
    return [
        {
            "seq": message["seq"],
            "from": "customer" if message["direction"] == "inbound" else "front desk",
            "at": message["created_at"],
            "text": message["content"],
        }
        for message in found
    ]


# --- the tools: what the Front Desk asks of others

PLACEHOLDERS = {"", "unknown", "n/a", "na", "none", "tbd", "?", "origin", "city", "somewhere"}


@tools.tool(sequential=True)
async def request_inspiration(
    ctx: RunContext[Turn], origin: str, preferences: str, budget_usd: int
) -> dict:
    """Ask the destination desk for ideas for a trip, for a customer with no destination in
    mind. The ideas arrive in a later message.

    Args:
        origin: Where the trip starts, as the customer said it.
        preferences: The kind of trip wanted, in the customer's words.
        budget_usd: The customer's budget for the whole trip, in whole US dollars.
    """
    if origin.strip().lower() in PLACEHOLDERS:
        return {"error": f"{origin!r} is no origin: ask the customer where the trip starts."}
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
    turn.staged.append(
        ProposalRejectionRequested(
            trip_id=found.trip_id,
            customer_id=turn.customer.customer_id,
            proposal=found.number,
            reason=reason,
        )
    )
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
    held = turn.held
    # The option just confirmed is not restated: its restatement would ask a second "yes".
    just_confirmed = turn.confirmed and proposal_of(proposal_reference) == (
        held.trip_id,
        held.proposal,
    )
    if just_confirmed and rank == held.rank:
        named = reference.proposal_reference(held.trip_id, held.proposal)
        return {
            "passed_on_already": f"Option {rank} of proposal {named} is passed on to the "
            "booking desk in this turn already, so it is not restated."
        }
    turn.proposed = True
    found = await named_proposal(turn, proposal_reference)
    if isinstance(found, dict):
        return found
    try:
        option = selection.chosen(found.read, found.number, rank)
    except LookupError as missing:
        return {"error": str(missing)}
    named = reference.proposal_reference(found.trip_id, found.number)
    text = selection.restatement(named, option, turn.sent)
    turn.restated = selection.Restated(found.trip_id, found.number, rank, text)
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
    held = turn.held
    if turn.confirmed:
        return {
            "passed_on_already": "The selection is passed on in this turn already: nothing "
            "more was."
        }
    last_sent = None
    if held is not None and not turn.proposed:
        found = await turn.messages.find(
            customer_id=turn.customer.customer_id, direction="outbound", last=1
        )
        last_sent = found[0] if found else None
    refused = selection.refusal(held, turn.proposed, last_sent, turn.sent, turn.seq)
    if refused is not None:
        return {"error": refused}
    turn.staged.append(
        OptionSelectionRequested(
            trip_id=held.trip_id,
            customer_id=turn.customer.customer_id,
            proposal=held.proposal,
            rank=held.rank,
        )
    )
    turn.customer.pending_selection = None
    turn.confirmed = True
    named = reference.proposal_reference(held.trip_id, held.proposal)
    return {
        "passed_on": f"The choice of option {held.rank} of proposal {named} is passed on to the "
        "booking desk. Its answer, the selection recorded or the reason of a refusal, arrives "
        "in a later message."
    }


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
    rejected = turn.rejection_of(trip_id)
    if rejected is not None:
        not_sent = f'the words "{said}" and the changes of this call' if said else "its changes"
        return after_rejection(rejected, not_sent)
    held = turn.changes.get(trip_id)
    if held is not None and held.taken is not None:
        not_sent = f'the words "{said}" and the changes of this call' if said else "its changes"
        told = [f'your words "{said}"'] if said else []
        if any(vars(edits).values()):
            told.append(f'the changes asked beside the suggestion "{held.taken}"')
        held.not_sent.append(" and ".join(told))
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
    change = Change(request=request, then=composed.then, reopens=start.approved)
    if held is not None:
        change.items_left = [*held.items_left]
        change.budgets_left = [*held.budgets_left]
        change.not_sent = [*held.not_sent]
    change.items_left += composed.items_left
    change.budgets_left += composed.budgets_left
    turn.changes[trip_id] = change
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
        f"{not_sent}. Tell the customer which part was not sent, to be said again once the "
        "booking desk has answered."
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
        f"{not_sent}. Tell the customer which part was not sent, to be said again once the "
        "booking desk has answered."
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
    rejected = turn.rejection_of(trip_id)
    if rejected is not None:
        return after_rejection(rejected, f"suggestion {suggestion} of the list")
    held = turn.changes.get(trip_id)
    if held is not None:
        held.not_sent.append(f"your choice of suggestion {suggestion}")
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
    turn.changes[trip_id] = Change(request=request, taken=chosen.label, reopens=approved)
    answer = {
        "passed_on": f'The suggestion "{chosen.label}" of trip '
        f"{reference.trip_reference(trip_id)} is passed on to the booking desk. Its answer, "
        "new options or a question, arrives in a later message."
    }
    if approved:
        answer["approved"] = APPROVED
    return answer


# --- the output validator

# Each kind of request claimable as passed on, with the words naming it in a claim.
NAMED = (
    (SupportRequested, r"\bsupport\b|\btickets?\b"),
    (InspirationRequested, r"\bideas?\b|\binspiration\b|\bdestination desk\b"),
    (ProposalRejectionRequested, r"\breject"),
    (TripRequested, r"\bnew trip\b|\btrip request\b|\b(opened|created|started) (a |your )?trip\b"),
    (
        TripChangeRequested,
        r"\b(changed|updated|modified|moved)\b|\bchange request\b|\brequest to change\b"
        r"|\byour (new )?dates\b",
    ),
    (OptionSelectionRequested, r"\bselect|\bchoice\b|\bchose|\bapprov|\baccept"),
)
# A claim naming the booking desk is backed by a request of any of the booking desk's kinds.
BOOKING_DESK = r"\bbooking desk\b"
BOOKING = (TripRequested, TripChangeRequested, ProposalRejectionRequested, OptionSelectionRequested)

# A clause claiming an act: said with I or we, or a request said to be passed on.
ACTS = (
    r"(sent|passed|forwarded|submitted|opened|raised|filed|created|logged|placed|requested|"
    r"asked|rejected|changed|updated|modified|moved|booked|reserved|confirmed|selected|"
    r"recorded|started|put|approved|accepted)"
)
FIRST_PERSON = (
    rf"\b(i|we)('ve|'d| have| had)?( just| now| also)?( gone| went)?( ahead and)? {ACTS}\b"
)
PASSED_ON = (
    r"\b(request|ticket|rejection|selection|choice|change|option)s?\b.*\b(has|have|is|are|was|"
    r"were) (now |just )?(been )?(sent|passed|forwarded|submitted|opened|open|raised|filed|"
    r"logged|placed|recorded|confirmed|approved|accepted)\b"
)
# Where a sentence is cut into clauses ("went ahead and asked" is one).
CLAUSES = r"[;:]|,\s+|\s+(?:but|while)\s+|(?<!ahead)\s+and\s+"
# A clause negated, conditional or still to come claims nothing done.
NOT_A_CLAIM = (
    r"\b(not|no|nothing|never|cannot|can't|won't|don't|didn't|haven't|hasn't|isn't|aren't|"
    r"wasn't|once|until|if|when|whenever|after|unless|shall|should|would|could|will|can|may|"
    r"might)\b"
)
# A clause telling a fact of before this turn, which may be repeated.
TOLD_BEFORE = r"\b(earlier|yesterday|already|previously|before|ago|so far|last (time|week))\b"
# No request of Chapter 4 books or reserves on receipt; "fully booked" tells of a hotel.
BOOKED = r"\b(?<!fully )(booked|reserved)\b"


def unbacked(reply: str, staged: list[EventContract]) -> list[str]:
    """The sentences of a reply claiming, said with I or we or as this turn's act, a request
    of a named kind with no request of that kind staged by the turn, or claiming that
    something is booked or reserved.

    The check reads English words, one clause at a time. A clause negated or conditional
    claims nothing, and neither does a question. A clause telling a fact of before this turn
    ("earlier", "yesterday") may repeat it, and a status told of the trip itself ("your trip
    has been created") claims no act of this turn. A claim in another language is not caught
    by code: the evaluation measures it."""
    kinds = {type(request) for request in staged}
    claims = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", reply):
        said = sentence.lower().strip()
        if not said or said.endswith("?"):
            continue
        for clause in re.split(CLAUSES, said):
            if re.search(NOT_A_CLAIM, clause):
                continue
            if re.search(BOOKED, clause) or unbacked_act(clause, kinds):
                claims.append(sentence.strip())
                break
    return claims


def unbacked_act(clause: str, kinds: set[type]) -> bool:
    """Whether the clause claims an act of this turn passing on a request not staged."""
    if not (re.search(FIRST_PERSON, clause) or re.search(PASSED_ON, clause)):
        return False
    if re.search(TOLD_BEFORE, clause):
        return False
    named = {cls for cls, words in NAMED if re.search(words, clause)}
    if re.search(BOOKING_DESK, clause) and not kinds.intersection(BOOKING):
        return True
    return not named <= kinds


@front_desk.output_validator
def grounded(ctx: RunContext[Turn], reply: str) -> str:
    """Send back a reply claiming a request passed on in this turn with nothing staged for it,
    or claiming something booked or reserved. A claim in another language than English is not
    caught here, and the evaluation measures it. A turn restating a selection sends code's
    restatement and not the model's words, so its words are not checked."""
    if ctx.deps.restated is not None:
        return reply
    claims = unbacked(reply, ctx.deps.staged)
    if claims:
        raise ModelRetry(
            "Your reply says that a request was passed on in this turn, or that something is "
            f"booked or reserved, and no tool of this turn did it: {' '.join(claims)} Say only "
            "what this turn's tools did; a fact told earlier in the conversation may be "
            "repeated. A request passed on is only received: nothing is booked or reserved by it."
        )
    return reply
