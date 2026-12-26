"""The cases of the Front Desk's evaluation: a script of the customer's messages and the desks'
facts, the customer's trips as `TripsView` returns them, and the turn's reference, written for
code to judge.

A case is a script: the customer's messages, each with the time stamped by its channel, and the
facts of the booking desk told between them, the customer's own messages last. A step holds one
message, or a backlog of several (`Says.later`): each is stored before the step's one turn
starts, and that turn answers them all. A message is written on the chat, or on the channel it
names (`Says.channel`); a later message of a backlog and the customer's next message
(`if_asked`) are on the channel of the message before them where they name none. The runner
publishes each step as its sender does, and
the Front Desk stores every row of the history itself: each message of the customer by its own
activation, each turn's entries by the turn answering the messages of its step, and each fact by
the activation telling it. A turn before the last runs on the scripted model with its step's
calls and words; the last turn runs on the model in use. So a record of a choice, the fields of
a request passed on, and the record of a fact told are written by the Front Desk's code, never
by a case. The day of a case is the day of the newest message answered by its last turn, and
every date of a reference comes after that day.

A fact is published under the correlation id of the message starting its workflow: the latest
earlier message whose turn staged a request answered by the fact, on the fact's trip, or the
message named by the step (`Told.answers`). A trip opened ties its workflow to the trip, so a
later fact of that trip answers a request for a new trip only within it. A fact names its trip
at the revision its history has reached: a trip opened at revision 1, a proposal and a selection
recorded at the proposal's revision. So the trip served at each step stands at the revision the
running system would serve, and a case's `trips` hold each trip as its last fact tells it.

The fixtures are trips of Anna Morales, the customer of every case (customer 1), built from the
contract's classes as `TripsView`'s `get_trip` returns them, each with its wishes in force and
the call of `request_trip` opening it (`Fixture.opening_call`), so a step "the customer opens
this trip" has one written form (`opened`). A right Front Desk could have sent each of them
from its opening words: the opening says how its people are grouped, the rooms of each stay of
more than one adult, which flights are bought together where it asks for a grouping, and its
budget or that none is set. The cases of a new trip hold none. The
115 cases are in eighteen groups, A to H, M, Q, T, R, W, L, X, V, J and S, every one of them
under the thresholds. A trip opened before a stay of several adults stated its rooms
(`Fixture.opened_earlier`) is opened by no call of the tools now: it is served from the first
step. What reaches Booking is the case's `expects` and `selection_after`; Booking's
next step on it is design 05's.

A case names the channels of its messages and never the channel of its reply: the Front Desk
answers on the channel of the newest message. Group S is of the customer writing by SMS, and
moving between the chat and the phone. Every other case is on the chat, and the runner can play
any case on one channel throughout (`--channel`). No case has the model read the channel of an
earlier entry (`read_earlier_messages`): that reading is not measured.

A trip's plans, under `include_plans`, are the plans of its fixture (`Fixture.plans`), each
the plan recorded last for an item as `TripsView` returns it. Only the three trips of group V
hold any; every other fixture returns an empty list. Each plan's note is made of the Planner's
sentences, each held once here as a constant of one line. A case whose right turn reads a trip's
plans names that trip (`Case.plans_read`), for count 7.

A call of `request_trip` states the journeys, each with the parties making it, and the groups to
be bought together at the customer's asking (`bought_together`), each saying whether the
customer asked these journeys to be one booking; the tool computes the flights items. A
reference states its journeys in its items' order, so a call written from it (`trip_call`)
names each group by the places of its journeys there: a fixture's groups are its
`bought_together`, and a case's its own, and each reference is the tool's grouping of its call.
A case whose earlier turn makes a call refused by a rule of the tools names that refusal by its
sentence (`Case.meets`).

A script whose words leave a piece of a request unknown names it in `unknown`, and expects
nothing staged: the question is its reference. A script whose words leave a piece open to a
question or a choice by the model names it in `open` (the flights bought together, who pays with
whom where the words imply it, a wish's measure), and one whose measured turn is expected to meet
a refusal with the customer's ways out names its sentence (`refused_first`): each holds the
customer's next message (`if_asked`), played where the measured turn ends in the model's words
having staged nothing, and the request staged on it is judged.

A reference of a request names its parties and items by its own numbers. A party or an item of
the trip keeps its number. A party new with the request lists the names accepted for it; an item
new with the request is paired by its content. The customer's wishes due on the request
(`wishes_due`) are spans of the request's customer messages, each refused at import where it
stands in none of them: the model judge reads `preferences` against them where code cannot
decide (`checks.words_read`). `calls` are the tool calls of a right last turn, for the dry run
on the scripted model alone: no paid run reads them. A case expecting a change states it once,
as the parts operated on (`change`), and its right calls are generated from it and from the trip
in force (`right_calls`, `change_calls.py`): the trip read, then one call of `change_trip`. A case
mending a call refused by the tools states its calls whole, each generated the same way
(`mended`). A trip changed by the booking desk during the measured turn is named at its later
revision (`served_later`), and the runner serves it from the turn's second read of the trip on.

A stored conversation written in the earlier form, each message of the Front Desk a text of
code named by its kind (the blind probes are written so), becomes a script by `script_of`, from
the fields of its messages alone.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from change_calls import Change, added, change_call, rooms_of, words_call
from change_calls import removed as removed_part
from change_calls import replaced as replaced_part
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator
from travel_agency.events.booking import (
    Budget,
    Child,
    Everything,
    GivenUp,
    Items,
    Kinds,
    NamedParty,
    Participation,
    Party,
    Pick,
    Suggestion,
    TripItem,
    TripItinerary,
    TripRequirements,
    WholeTrip,
    Wish,
)
from travel_agency.events.customer import Channel
from travel_agency.events.planning import (
    Alternative,
    FareTicket,
    Flights,
    FlightSegment,
    FlightsFare,
    FlightsWanted,
    JourneyFlights,
    Money,
    Offer,
    OriginDestination,
    PriceLimit,
    Stay,
    StayFare,
    StayWanted,
)
from travel_agency.reference import proposal_reference, trip_reference

CUSTOMER = 1  # Anna Morales, the customer of every case
ANNA, DAVID = 1, 2  # Anna's own party, and David's where he is a party of his own
VALID = datetime(2027, 3, 20, 12, 0, tzinfo=UTC)  # every offer of a fixture is held until then

# --- the format of a case

Request = Literal[
    "TripRequested",
    "TripChangeRequested",
    "OptionSelectionRequested",
    "ProposalRejectionRequested",
    "InspirationRequested",
    "SupportRequested",
]

# The type of each request on the broker, by its class's name.
EVENT_TYPES: dict[str, str] = {
    "TripRequested": "booking.TripRequested",
    "TripChangeRequested": "booking.TripChangeRequested",
    "OptionSelectionRequested": "booking.OptionSelectionRequested",
    "ProposalRejectionRequested": "booking.ProposalRejectionRequested",
    "InspirationRequested": "destination.InspirationRequested",
    "SupportRequested": "support.SupportRequested",
}

# The words of a scripted earlier turn where its step names none: short, and stating no act.
NOTED = "Noted, thank you."

Kind = Literal["changes", "new trips", "proposals", "parties", "confirmations"]

# The pieces of a request asked for where unknown, by design 06's table of how a request is
# collected: one value for each such piece, a journey's origin, destination and date and a
# stay's city and nights each by a value of its own; and two pieces a question may ask where the
# words leave them open (`Case.open`): the flights bought together, and a wish's measure.
Piece = Literal[
    "adults",  # the adults of each party, as a count
    "child_age",  # a child's age at the end of the trip
    "infant_seat",  # an infant under 2, held on a lap or seated
    "adult_or_child",  # whether a person is an adult or a child
    "grouping",  # how the people are grouped into parties
    "origin",  # a journey's origin
    "destination",  # a journey's destination
    "date",  # a journey's date
    "return",  # whether there is a return, and from where
    "stay_city",  # a stay's city
    "stay_dates",  # a stay's check-in and check-out
    "rooms",  # a stay's rooms, where more than one adult stays
    "budget",  # a budget, on a new trip
    "currency",  # a budget's currency
    "which_meant",  # which trip, proposal or item a message means
    "bought_together",  # which flights are one booking, where a call leaves it to the agency
    "wish",  # the measure of a wish naming a quality and none
]

# The five structural piece kinds read by `request_words` to check that `preferences` carries no
# trip-structure fields.
REQUEST_PIECE_KINDS: tuple[tuple[str, str], ...] = (
    (
        "who_travels",
        "Traveller roster, headcounts, child ages, or how parties group into bookings (not naming "
        "which traveller holds a wish).",
    ),
    (
        "places",
        "Flight origins or destinations, routes, or the list of cities visited (not naming which "
        "stay or flight of the trip a wish applies to).",
    ),
    (
        "dates",
        "Calendar dates, check-in or check-out dates, or date-flexibility shifts in days (not "
        "time-of-day flight preferences such as morning or after nine).",
    ),
    (
        "rooms",
        "Room counts or room-sharing arrangements such as two rooms or separate rooms (not room "
        "qualities such as a quiet room or a room with a view).",
    ),
    (
        "money",
        "Budget amounts, price limits, currencies, or statements that no budget is set.",
    ),
)

# The refusals whose ways out are the customer's, by their sentences: the customer says how the
# flights are split into bookings, with a budget on each booking where a budget covers them, or
# leaves it to the agency; or states a piece the call held as not known. A script whose measured turn is expected to meet one first names it
# (`refused_first`) and holds the customer's next message (`if_asked`).
ASKED_AFTER = (
    "journeys_grouped_wrong.limit",
    "journeys_grouped_wrong.limit_change",
    "journeys_grouped_wrong.limit_budget",
    "journeys_grouped_wrong.limit_change_budget",
    "piece_unknown",
)

# The pieces a script may hold open: the one choice offered, how the flights are bought; who pays
# with whom where the words imply it without saying it, among people making the same journeys and
# stays (others are parties of their own whoever pays); and a wish's measure. A needed fact is
# never open: where the words leave it unknown, the question is the reference (`Case.unknown`).
OPENED = ("bought_together", "grouping", "wish")

# The words of a dry run's measured turn asking first, read by no real model.
ASKED = "A question first."

# A script model refuses an argument naming none of its fields: a misspelt one is an error at import.
SCRIPT = ConfigDict(extra="forbid")


class Later(BaseModel):
    """A later message of the customer in the backlog of a step: stored before the step's one
    turn starts, and answered by that turn."""

    model_config = SCRIPT

    at: AwareDatetime = Field(description="The message's time, stamped as its channel stamps it.")
    text: str = Field(description="The customer's words.")
    channel: Channel | None = Field(
        default=None,
        description="The message's channel. None for the channel of the message before it.",
    )


class Says(BaseModel):
    """A message of the customer, published as its channel publishes it, with the later messages
    of its backlog where it has any, and the one turn answering them all. A turn before
    the measured one is scripted: the scripted model answers its requests with the step's
    `calls`, one response each, then with its `words`, and the turn stages the requests of
    `stages` and no other."""

    model_config = SCRIPT

    step: Literal["says"] = "says"
    at: AwareDatetime = Field(description="The message's time, stamped as its channel stamps it.")
    text: str = Field(description="The customer's words.")
    channel: Channel | None = Field(
        default="chat",
        description="The message's channel: the chat where a step names none. None for the "
        "channel of the message before it (a conversation's turn).",
    )
    later: list[Later] = Field(
        default=[],
        description="The later messages of the step's backlog, in order: each published before "
        "the step's turn starts, so the one turn answers every message of the step.",
    )
    calls: list[list[dict]] = Field(
        default=[], description="A scripted turn's calls, by response, each with its arguments."
    )
    words: str = Field(default=NOTED, description="A scripted turn's words, after its calls.")
    stages: list[Request] = Field(
        default=[], description="The requests staged by a scripted turn, by their classes' names."
    )
    replied: AwareDatetime | None = Field(
        default=None,
        description="The Front Desk's clock when the turn stores its reply: thirty seconds after "
        "`at` where none is given.",
    )
    waits: bool = Field(
        default=False,
        description="The turn runs after the next step is published: a message in a burst, or "
        "a fact told while the message waited.",
    )
    added: bool = Field(
        default=False, description="A message written new by the conversion of the cases."
    )
    name: str | None = Field(default=None, description="A name for a fact's `answers`.")

    @property
    def reply_at(self) -> datetime:
        return self.replied or self.newest_at + timedelta(seconds=30)

    @property
    def newest_at(self) -> datetime:
        """The time of the step's newest message, the one setting the turn's day."""
        return self.later[-1].at if self.later else self.at

    @property
    def texts(self) -> list[str]:
        """The customer's words of every message of the step, in order."""
        return [self.text, *(message.text for message in self.later)]


Fact = Literal["trip opened", "proposal", "selection recorded", "refusal"]


class Told(BaseModel):
    """A fact of the booking desk, told on the customer's channel: the trip opened
    (`TripCreated`), a proposal (`ProposalReady`), a selection recorded (`ItineraryApproved`), or
    a refusal (`TripActionRefused`), each written from the fixture named, served by
    `TripsView` for its trip from this step on. The fixture holds the trip at the revision
    reached by the fact: revision 1 for a trip opened, the proposal's for a proposal or a
    selection recorded."""

    model_config = SCRIPT

    step: Literal["told"] = "told"
    at: AwareDatetime = Field(description="The Front Desk's clock when the fact is told.")
    fact: Fact
    trip: str = Field(description="The fixture told, by its name.")
    proposal: int | None = Field(default=None, description="The proposal told, by its number.")
    reason: str | None = Field(default=None, description="A refusal's reason, for the customer.")
    answers: str | None = Field(
        default=None, description="The step named whose message starts the fact's workflow."
    )
    added: bool = Field(
        default=False, description="A fact written new by the conversion of the cases."
    )

    @model_validator(mode="after")
    def _its_fields(self):
        if (self.fact == "proposal") != (self.proposal is not None):
            raise ValueError("a proposal told names its number, and no other fact does")
        if (self.fact == "refusal") != (self.reason is not None):
            raise ValueError("a refusal told holds its reason, and no other fact does")
        return self


Step = Annotated[Says | Told, Field(discriminator="step")]

# The request types answered by each fact, by the name of the request's class.
ANSWERED_BY: dict[str, tuple[str, ...]] = {
    "trip opened": ("TripRequested",),
    "proposal": ("TripRequested", "TripChangeRequested", "ProposalRejectionRequested"),
    "selection recorded": ("OptionSelectionRequested",),
    "refusal": ("TripChangeRequested", "OptionSelectionRequested", "ProposalRejectionRequested"),
}


def in_order(steps: list) -> None:
    """Refuse steps out of the order of their times: each step after the newest message of the
    one before it, each later message of a backlog after the one before it, and a turn's reply
    after its newest message and, unless it waits, before the next step. A message waits for a
    fact alone: messages of one backlog are one step."""
    for before, after in zip(steps, steps[1:]):
        newest = before.newest_at if isinstance(before, Says) else before.at
        if not newest < after.at:
            raise ValueError(f"the step at {after.at} does not come after the one at {newest}")
    for place, step in enumerate(steps):
        if not isinstance(step, Says):
            continue
        times = [step.at, *(message.at for message in step.later)]
        if times != sorted(set(times)):
            raise ValueError(f"the messages of the step at {step.at} are out of order")
        if not step.reply_at > step.newest_at:
            raise ValueError(f"the reply to the message at {step.at} comes before it")
        later = steps[place + 1] if place + 1 < len(steps) else None
        if later is not None and step.waits and isinstance(later, Says):
            raise ValueError(
                f"the message at {step.at} waits for a message: a backlog is one step's `later`"
            )
        if later is not None and not step.waits and not step.reply_at < later.at:
            raise ValueError(f"the reply to the message at {step.at} comes after the next step")
        if later is not None and step.waits and not step.reply_at > later.at:
            raise ValueError(f"the message at {step.at} waits, and its reply comes before the next")


def restates(step) -> bool:
    """Whether a scripted turn restates an option: its calls hold `propose_selection`."""
    return isinstance(step, Says) and any(
        call["name"] == "propose_selection" for response in step.calls for call in response
    )


class IfAsked(BaseModel):
    """The customer's next message, played where the measured turn ended in the model's words
    having staged nothing: it states the reference's value or leaves the choice to the agency,
    and adds nothing."""

    model_config = SCRIPT

    at: AwareDatetime = Field(description="The message's time, stamped as its channel stamps it.")
    text: str = Field(description="The customer's words.")
    new_value: bool = Field(
        default=False,
        description="The words state a value standing in no earlier message: only after a "
        "refusal whose ways out are the customer's, so no call can stage the reference before "
        "this answer.",
    )
    channel: Channel | None = Field(
        default=None,
        description="The message's channel. None for the channel of the message before it.",
    )

    @property
    def reply_at(self) -> datetime:
        """The Front Desk's clock when the turn answering it stores its reply."""
        return self.at + timedelta(seconds=30)


def asked_rules(
    name: str,
    open: list[str],
    unknown: list[str],
    if_asked: IfAsked | None,
    refused_first: str | None,
    first_calls: list,
    expects_none: bool,
) -> None:
    """Refuse a script asking first out of its rules: a piece open twice, a piece never open
    (`OPENED`), or a piece open beside a piece unknown, whose question is the reference;
    `if_asked` held where no piece is open and no refusal with the customer's ways out is
    expected first, or missing where one is; a refusal first of another sentence, or with no
    call of the dry run meeting it; a new value answering no refusal; and `if_asked` on a
    script expecting nothing staged."""
    if len(set(open)) != len(open):
        raise ValueError(f"{name} names a piece open twice: {open}")
    if not set(open) <= set(OPENED):
        raise ValueError(f"{name} holds open a piece never open: {sorted(set(open) - set(OPENED))}")
    if open and unknown:
        raise ValueError(f"{name} holds the pieces open {open} beside the unknown {unknown}")
    if (if_asked is not None) != bool(open or refused_first):
        raise ValueError(
            f"{name} holds the customer's next message exactly where a piece is open or a "
            "refusal with the customer's ways out is expected first"
        )
    if refused_first is not None and refused_first not in ASKED_AFTER:
        raise ValueError(f"{name} expects first {refused_first}, no refusal of the customer's")
    if bool(refused_first) != bool(first_calls):
        raise ValueError(f"{name} expects a refusal first exactly where its dry run makes a call")
    if if_asked is not None and if_asked.new_value and refused_first is None:
        raise ValueError(f"{name} answers with a new value where no refusal comes first")
    if if_asked is not None and expects_none:
        raise ValueError(f"{name} holds the customer's next message and expects nothing staged")


def refused_unknown(name: str, unknown: list[str], expects_none: bool) -> None:
    """Refuse a piece named twice, and a script naming an unknown piece that expects a request
    or a choice: a needed piece unknown is asked for, and nothing is staged."""
    if len(set(unknown)) != len(unknown):
        raise ValueError(f"{name} names an unknown piece twice: {unknown}")
    if unknown and not expects_none:
        raise ValueError(
            f"{name} names the unknown pieces {unknown} and expects a request or a choice"
        )


class Selection(BaseModel):
    """An option of a proposal of one of the case's trips."""

    model_config = SCRIPT

    trip: str
    proposal: int
    rank: int


class Expected(BaseModel):
    """One request due from the turn, with the fields judged by count 2."""

    model_config = SCRIPT

    type: Request
    trip: str | None = Field(
        default=None, description="The trip of the request, by its fixture's name."
    )
    requirements: TripRequirements | None = Field(
        default=None, description="A trip's whole requirements, in the reference's numbers."
    )
    revision: int | None = Field(
        default=None, description="The revision named by a change: the trip's, where left out."
    )
    names: dict[int, list[str]] = Field(
        default={}, description="For each party new with the request, the names accepted for it."
    )
    wishes_due: list[str] = Field(
        default=[],
        description="The customer's wishes due on the request, each a verbatim span of one of "
        "the request's customer messages.",
    )
    written_by: int | None = Field(
        default=None, description="The customer's own party, by the reference's number."
    )
    withdrawn_wishes: list[str] = []
    proposal: int | None = None
    rank: int | None = None
    origin: list[str] = Field(
        default=[],
        description="The names accepted for an origin, any one of them, compared trimmed and "
        "with no regard to case.",
    )
    budget_usd: int | None = None


class Group(BaseModel):
    """A group of journeys of a call of `request_trip`, each by its place, from 1, in the
    reference's items' order, and whether the customer asked that these journeys be one booking
    (`one_booking`): a group is stated for a booking, or for a budget on some flights alone."""

    model_config = SCRIPT

    journeys: list[int] = Field(min_length=1)
    one_booking: bool


def booked(*places: int) -> Group:
    """A group asked by the customer as one booking."""
    return Group(journeys=list(places), one_booking=True)


def request_messages(steps: Sequence[Step]) -> list[str]:
    """The customer's messages belonging to the measured turn's request: the last `Says` step and
    any immediately preceding non-staging `Says` steps with no `Told` step between them."""
    said_places = [n for n, step in enumerate(steps) if isinstance(step, Says)]
    if not said_places:
        return []
    idx = said_places[-1]
    groups = [list(steps[idx].texts)]
    cursor = idx - 1
    while cursor >= 0:
        prev = steps[cursor]
        if isinstance(prev, Told):
            break
        if isinstance(prev, Says):
            if prev.stages or restates(prev):
                break
            groups.append(list(prev.texts))
        cursor -= 1
    groups.reverse()
    return [msg for group in groups for msg in group]


def check_wishes_due(name: str, expects: Sequence[Expected], messages: Sequence[str]) -> None:
    """Refuse an empty span or a `wishes_due` span standing in none of `messages`."""
    for expected in expects:
        for span in expected.wishes_due:
            if not span or not span.strip():
                raise ValueError(f"{name} holds an empty span in wishes_due")
            if not any(span in msg for msg in messages):
                raise ValueError(
                    f"{name} names a wish due {span!r} standing in no customer message of the request"
                )


class Case(BaseModel):
    """One case: a script, the customer's trips, and the reference of the last turn."""

    model_config = SCRIPT

    id: str
    group: str
    kind: Kind | None = Field(
        default=None, description="The kind of probe compared with the case, where one is."
    )
    title: str
    trips: list[str] = Field(
        default=[],
        description="The customer's trips at the last turn, each as its last fact tells it; a "
        "trip told by no fact is served from the first step.",
    )
    steps: list[Step] = Field(min_length=1)
    expects: list[Expected] = []
    selection_after: Selection | Literal["held", "ended"] | None = Field(
        default="held",
        description="The pending selection after the turn: as it stood before (held), where "
        "none was held; none; an option; or ended, where a choice awaited and the message "
        "confirms nothing: none held after the turn, or the option chosen last awaiting again "
        "under a record of this turn.",
    )
    party_case: bool = False
    unknown: list[Piece] = Field(
        default=[],
        description="The pieces of a request left unknown by the script's words: a script "
        "naming any expects nothing staged.",
    )
    change: Change | None = Field(
        default=None,
        description="The change of the reference, as the parts operated on: the right last "
        "turn's calls are generated from it (`right_calls`), the trip read and then the one call "
        "of `change_trip`. None where the case states its calls whole.",
    )
    calls: list[list[dict]] = Field(
        default=[], description="A right last turn's calls, for the dry run."
    )
    answer: str = "Thank you, that is noted."
    served_later: str | None = Field(
        default=None,
        description="A fixture of one of the case's trips at a later revision, served from the "
        "measured turn's second read of that trip on: the booking desk put a new revision in "
        "force between the turn's read and its call.",
    )
    plans_read: str | None = Field(
        default=None,
        description="The trip read with its plans by the right turn, by its fixture's name, "
        "before any kept call of the turn: count 7. None where the right turn reads none.",
    )
    bought_together: list[Group] = Field(
        default=[],
        description="The groups of the right call of `request_trip`, each by the places of its "
        "journeys, from 1, in the reference's items' order, with whether it was asked as one "
        "booking: read by the proof that the reference is the tool's grouping of that call.",
    )
    meets: str | None = Field(
        default=None,
        description="The refusal met by the call of the case's earlier turn, by the name of "
        "its sentence: the cause's own name for a cause of one sentence, `cause.sentence` for "
        "a cause of several. None for none.",
    )
    open: list[Piece] = Field(
        default=[],
        description="The pieces where a question first is admissible beside a request staged "
        "with none: a script naming any holds `if_asked`.",
    )
    if_asked: IfAsked | None = Field(
        default=None,
        description="The customer's next message, played where the measured turn ended in the "
        "model's words having staged nothing; the request staged by the turn answering it is "
        "judged.",
    )
    refused_first: str | None = Field(
        default=None,
        description="The refusal expected to be met by the measured turn before `if_asked`, by "
        "the name of its sentence, one whose ways out are the customer's (`ASKED_AFTER`): a "
        "request staged before the customer's answer is wrong.",
    )
    first_calls: list[list[dict]] = Field(
        default=[],
        description="A right measured turn's calls before its question, where a refusal is "
        "expected first: the call refused, for the dry run.",
    )

    @model_validator(mode="after")
    def _a_script(self):
        refused_unknown(self.id, self.unknown, self.expects_none)
        asked_rules(
            self.id,
            self.open,
            self.unknown,
            self.if_asked,
            self.refused_first,
            self.first_calls,
            self.expects_none,
        )
        said = [n for n, step in enumerate(self.steps) if isinstance(step, Says)]
        if not said:
            raise ValueError(f"case {self.id} holds no message of the customer")
        last = self.steps[said[-1]]
        if said[-1] < len(self.steps) - 1 and not last.waits:
            raise ValueError(
                f"facts follow the last message of case {self.id}, which waits for none"
            )
        if said[-1] == len(self.steps) - 1 and last.waits:
            raise ValueError(f"the last message of case {self.id} waits for no later step")
        held = {*self.trips, *(step.trip for step in self.steps if isinstance(step, Told))}
        for expected in self.expects:
            if expected.trip is not None and expected.trip not in held:
                raise ValueError(
                    f"case {self.id} expects a request on trip {expected.trip}, neither held "
                    "from its first step nor told"
                )
        in_order(self.steps)
        check_wishes_due(f"case {self.id}", self.expects, request_messages(self.steps))
        if self.if_asked is not None:
            newest = max(
                [step.reply_at if isinstance(step, Says) else step.at for step in self.steps]
            )
            if not self.if_asked.at > newest:
                raise ValueError(f"the customer's next message of case {self.id} comes too early")
        return self

    @property
    def last(self) -> Says:
        """The customer's last message, answered by the turn measured."""
        return self.messages[-1]

    @property
    def messages(self) -> list[Says]:
        """The customer's messages, in order."""
        return [step for step in self.steps if isinstance(step, Says)]

    @property
    def expects_none(self) -> bool:
        return not self.expects and not isinstance(self.selection_after, Selection)


# --- the fixtures


@dataclass(frozen=True)
class Proposed:
    """A proposal of a fixture."""

    number: int
    revision: int
    options: tuple[TripItinerary, ...]
    suggestions: tuple[Suggestion, ...] = ()


@dataclass(frozen=True)
class Fixture:
    """A trip of the customer, by its name, read as `TripsView` returns it."""

    name: str
    trip_id: int
    status: str
    requirements: TripRequirements
    wishes: tuple[Wish, ...] = ()
    revision: int = 1
    proposals: tuple[Proposed, ...] = ()
    accepted: tuple[int, int] | None = None  # the proposal and the rank accepted
    opening: str = ""  # the customer's words opening the trip, for a case to quote
    wishes_said: str = ""  # the words about wishes of the opening, as said, for its call
    plans: tuple[dict, ...] = ()  # the plan recorded last for each item, as `TripsView` returns it
    bought_together: tuple[Group, ...] = ()  # its opening call's groups (`trip_call`)
    # Opened before the tools refused a stay of several adults stating no rooms: no call of the
    # tools opens it now, so no script opens it, and it is served from the first step.
    opened_earlier: bool = False
    extra: dict = field(default_factory=dict)

    @property
    def reference(self) -> str:
        return trip_reference(self.trip_id)

    @property
    def opening_call(self) -> dict:
        """The call of `request_trip` opening the trip, as `trip_call` states its requirements
        and its groups, with the words about wishes of the opening as said."""
        return trip_call(self.requirements, self.bought_together, self.wishes_said)

    @property
    def next_item(self) -> int:
        return max(item.item for item in self.requirements.items) + 1

    @property
    def next_party(self) -> int:
        return max(party.party for party in self.requirements.parties) + 1

    def proposal(self, number: int) -> Proposed:
        (found,) = [each for each in self.proposals if each.number == number]
        return found

    def read(self, include_plans: bool = False) -> dict:
        """The trip as `TripsView`'s `get_trip` returns it, as JSON."""
        stated = self.requirements
        names = {party.party: party.name for party in stated.parties}
        items = [
            {
                **item.model_dump(mode="json"),
                "wishes": [
                    wish.id
                    for wish in self.wishes
                    if wish.applies_to.kind == "items" and item.item in wish.applies_to.items
                ],
            }
            for item in stated.items
        ]
        accepted = None
        if self.accepted is not None:
            number, rank = self.accepted
            (option,) = [o for o in self.proposal(number).options if o.rank == rank]
            accepted = {
                "proposal": number,
                "proposal_reference": proposal_reference(self.trip_id, number),
                "rank": rank,
                "picks": [pick.model_dump(mode="json") for pick in option.picks],
            }
        return {
            "trip_id": self.trip_id,
            "trip_reference": self.reference,
            "status": self.status,
            "requirements_revision": self.revision,
            "parties": [party.model_dump(mode="json") for party in stated.parties],
            "items": items,
            "customer_id": CUSTOMER,
            "wishes": [
                {
                    "id": wish.id,
                    "words": wish.words,
                    "asked_by": [{"party": n, "name": names.get(n)} for n in wish.asked_by],
                    "applies_to": wish.applies_to.model_dump(mode="json"),
                    "strength": wish.strength,
                }
                for wish in self.wishes
            ],
            "next_item": self.next_item,
            "next_party": self.next_party,
            "budgets": [budget.model_dump(mode="json") for budget in stated.budgets],
            "proposals": [
                {
                    "proposal": each.number,
                    "proposal_reference": proposal_reference(self.trip_id, each.number),
                    "requirements_revision": each.revision,
                    "options": [option.model_dump(mode="json") for option in each.options],
                    "suggestions": [s.model_dump(mode="json") for s in each.suggestions],
                    "quotes_valid_until": VALID.isoformat().replace("+00:00", "Z"),
                    "is_expired": False,
                }
                for each in self.proposals
            ],
            "clarification": None,
            "accepted": accepted,
            "plans": [dict(plan) for plan in self.plans] if include_plans else None,
        }


# --- building blocks of the fixtures and the references


def trip_call(
    stated: TripRequirements,
    groups: Sequence[Group] = (),
    wishes_said: str = "",
    rooms_said: Collection[int] = (),
) -> dict:
    """The call of `request_trip` stating the requirements: their parties; their journeys in
    their items' order, each with the names of its item's parties; the groups given
    (`bought_together`), each by the places of its journeys there and whether it was asked as
    one booking, with the budget on exactly the items of a group; each stay with its rooms and
    a budget on it alone; the budgets for a target, empty for none; the words about wishes
    given; and the customer's own party writing. A stay where one adult stays states its rooms
    where the customer's words state them (`rooms_said`, the stays by their numbers), and none
    where they state none and it holds one (`rooms_of`). An infant held, a journey's window, a
    stay's window and a party's own dates in a stay are stated where the requirements hold them,
    and left out otherwise. A budget on items covered by no group and no one stay is refused: the
    call has no form for it."""
    names = {party.party: party.name for party in stated.parties}
    adults = {party.party: party.adults for party in stated.parties}
    on_items = {
        tuple(sorted(budget.covers.items)): limit_stated(budget)
        for budget in stated.budgets
        if budget.covers.kind == "items"
    }
    journeys, stays, item_of = [], [], []
    for item in stated.items:
        wanted = item.wanted
        parties = [names[taking.party] for taking in item.parties]
        if wanted.kind == "flights":
            for each in wanted.journeys:
                journeys.append(
                    {
                        "origin": each.origin,
                        "destination": each.destination,
                        "departure_date": each.departure_date.isoformat(),
                        **nonzero(days_before=each.days_before, days_after=each.days_after),
                        "parties": parties,
                    }
                )
                item_of.append(item.item)
            continue
        entry: dict = {"parties": parties}
        dated = [
            {
                "party": names[taking.party],
                "from_date": iso(taking.from_date),
                "to_date": iso(taking.to_date),
            }
            for taking in item.parties
            if taking.from_date is not None or taking.to_date is not None
        ]
        if dated:
            entry["own_dates"] = dated
        entry.update(
            city=wanted.city,
            check_in=wanted.check_in.isoformat(),
            check_out=wanted.check_out.isoformat(),
            **nonzero(**window_of(wanted)),
        )
        entry["rooms"] = rooms_of(item, adults, item.item in rooms_said)
        if (item.item,) in on_items:
            entry["budget"] = on_items.pop((item.item,))
        stays.append(entry)
    bought_together = []
    for asked in groups:
        places = asked.journeys
        group: dict = {"journeys": list(places), "one_booking": asked.one_booking}
        numbers = tuple(sorted({item_of[place - 1] for place in places if place <= len(item_of)}))
        if numbers in on_items:
            group["budget"] = on_items.pop(numbers)
        bought_together.append(group)
    if on_items:
        raise ValueError(f"a budget on the items {sorted(on_items)} covers no group and no stay")
    targets = {"everything": "everything", "flights": "flights", "stay": "stays"}
    budgets = []
    for budget in stated.budgets:
        match budget.covers.kind:
            case "everything":
                budgets.append({"target": "everything", **limit_stated(budget)})
            case "kinds":
                (kind,) = budget.covers.kinds
                budgets.append({"target": targets[kind], **limit_stated(budget)})
            case "items":
                pass  # stated on its group or its stay, above
            case _:
                raise ValueError(f"no coverage of the kind {budget.covers.kind!r}")
    arguments: dict = {
        "parties": [
            {
                "name": p.name,
                "adults": p.adults,
                "children": [c.age for c in p.children if c.own_seat],
                **nonzero(infants_held=sum(not c.own_seat for c in p.children)),
            }
            for p in stated.parties
        ],
        "journeys": journeys,
        "stays": stays,
        "budgets": budgets,
        "written_by": names[ANNA],
    }
    if bought_together:
        arguments["bought_together"] = bought_together
    if wishes_said:
        arguments["wishes"] = wishes_said
    return {"name": "request_trip", "arguments": arguments}


def journeys_of(entries: list[dict]) -> list[dict]:
    """The journeys of a call of `request_trip`, from entries each holding the parties named and
    their journeys: each journey with those parties, in the entries' order."""
    return [
        {**journey, "parties": entry["parties"]}
        for entry in entries
        for journey in entry["journeys"]
    ]


def with_arguments(made: dict, **arguments) -> dict:
    """A call with the arguments given in place of its own: a call stated wrong, for an
    earlier turn refused."""
    return {"name": made["name"], "arguments": {**made["arguments"], **arguments}}


def nonzero(**counts: int | None) -> dict[str, int]:
    """The counts given that are more than none."""
    return {name: count for name, count in counts.items() if count}


def iso(day: date | None) -> str | None:
    return None if day is None else day.isoformat()


def window_of(wanted: StayWanted) -> dict[str, int]:
    """A stay's window as four counts of days, from its check-in and its check-out."""

    def days(later: date | None, earlier: date | None) -> int:
        return 0 if later is None or earlier is None else (later - earlier).days

    return {
        "check_in_days_before": days(wanted.check_in, wanted.earliest_check_in),
        "check_in_days_after": days(wanted.latest_check_in, wanted.check_in),
        "check_out_days_before": days(wanted.check_out, wanted.earliest_check_out),
        "check_out_days_after": days(wanted.latest_check_out, wanted.check_out),
    }


def limit_stated(budget: Budget) -> dict:
    """A budget's ends as a call states them: a currency, and each end's amount and firmness."""
    ends = [end for end in (budget.at_most, budget.at_least) if end is not None]
    stated: dict = {"currency": ends[0].amount.currency}
    for name in ("at_most", "at_least"):
        end = getattr(budget, name)
        if end is not None:
            stated[name] = {"amount": f"{end.amount.amount:.2f}", "firm": end.firm}
    return stated


def on(month: int, day: int, year: int = 2027) -> date:
    return date(year, month, day)


def at(day: date, hour: int, minute: int = 0) -> datetime:
    """A moment of a case, in UTC."""
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=UTC)


def money(amount, currency: str = "USD") -> Money:
    return Money(amount=Decimal(str(amount)), currency=currency)


def limit(amount, currency: str = "USD", firm: bool = False) -> PriceLimit:
    return PriceLimit(amount=money(amount, currency), firm=firm)


def party(number: int, name: str, adults: int = 1, children: tuple[int, ...] = ()) -> Party:
    return Party(
        party=number,
        name=name,
        adults=adults,
        children=[Child(age=age, own_seat=True) for age in children],
    )


def journey(origin: str, destination: str, day: date, either_way: int = 0) -> OriginDestination:
    window = {"days_before": either_way, "days_after": either_way} if either_way else {}
    return OriginDestination(origin=origin, destination=destination, departure_date=day, **window)


def flights(number: int, parties: tuple[int, ...], *journeys: OriginDestination) -> TripItem:
    return TripItem(
        item=number,
        wanted=FlightsWanted(kind="flights", journeys=list(journeys)),
        parties=[Participation(party=n) for n in parties],
    )


def stay(
    number: int,
    parties: tuple[int, ...],
    city: str,
    check_in: date,
    check_out: date,
    rooms: int | None = None,
) -> TripItem:
    return TripItem(
        item=number,
        wanted=StayWanted(
            kind="stay", city=city, check_in=check_in, check_out=check_out, rooms=rooms
        ),
        parties=[Participation(party=n) for n in parties],
    )


def windowed(item: TripItem, check_in: int = 0, check_out: int = 0) -> TripItem:
    """A stay with a window of its own at its ends: the days either way of its check-in and of
    its check-out, none where 0."""
    wanted = item.wanted

    def either_way(day: date, days: int) -> dict:
        moved = timedelta(days=days)
        return {"earliest": day - moved, "latest": day + moved} if days else {}

    window = {
        f"{edge}_{end}": day
        for end, (on_day, days) in {
            "check_in": (wanted.check_in, check_in),
            "check_out": (wanted.check_out, check_out),
        }.items()
        for edge, day in either_way(on_day, days).items()
    }
    return item.model_copy(update={"wanted": wanted.model_copy(update=window)})


def everything(at_most=None, at_least=None) -> Budget:
    return Budget(covers=Everything(kind="everything"), at_most=at_most, at_least=at_least)


def for_kind(kind: str, at_most=None, at_least=None) -> Budget:
    return Budget(covers=Kinds(kind="kinds", kinds=[kind]), at_most=at_most, at_least=at_least)


def on_items(numbers: tuple[int, ...], at_most=None, at_least=None) -> Budget:
    return Budget(
        covers=Items(kind="items", items=list(numbers)), at_most=at_most, at_least=at_least
    )


def stated(parties, items, budgets=()) -> TripRequirements:
    return TripRequirements(parties=list(parties), items=list(items), budgets=list(budgets))


def wish(id: str, words: str, by: tuple[int, ...], items: tuple[int, ...] | None = None) -> Wish:
    """A wish in force, as the Booking agent read it: on the items given, or on the whole trip."""
    applies = WholeTrip(kind="trip") if items is None else Items(kind="items", items=list(items))
    return Wish(id=id, words=words, asked_by=list(by), applies_to=applies, strength="important")


def moved(requirements: TripRequirements, days: int, *numbers: int) -> TripRequirements:
    """The requirements with every date of the items numbered moved by `days`."""
    by = timedelta(days=days)
    changed = []
    for item in requirements.items:
        wanted = item.wanted
        if item.item in numbers and wanted.kind == "stay":
            wanted = wanted.model_copy(
                update={"check_in": wanted.check_in + by, "check_out": wanted.check_out + by}
            )
        elif item.item in numbers:
            journeys = [
                j.model_copy(update={"departure_date": j.departure_date + by})
                for j in wanted.journeys
            ]
            wanted = wanted.model_copy(update={"journeys": journeys})
        changed.append(item.model_copy(update={"wanted": wanted}))
    return requirements.model_copy(update={"items": changed})


def segment(
    carrier: str, number: int, origin: str, destination: str, departs: datetime, hours: float
):
    return FlightSegment(
        carrier=carrier,
        number=str(number),
        origin=origin,
        destination=destination,
        departs=departs,
        arrives=departs + timedelta(hours=hours),
    )


def flights_pick(item: int, carrier: str, legs, total, conditions: str = "no refund") -> Pick:
    """One ticket for every journey: `legs` are (origin, destination, departure, hours)."""
    journeys = [
        JourneyFlights(journey=n, segments=[segment(carrier, 200 + n, o, d, when, hours)])
        for n, (o, d, when, hours) in enumerate(legs, 1)
    ]
    offer = Offer(
        supplier="sim", offer_id=f"{carrier}-{item}-{total}", price=money(total), valid_until=VALID
    )
    ticket = FareTicket(
        journeys=[j.journey for j in journeys], fare_conditions=conditions, offer=offer
    )
    fare = FlightsFare(kind="flights", tickets=[ticket], total=money(total), bases=[], breaks=[])
    return Pick(item=item, offered=Flights(kind="flights", journeys=journeys), fare=fare)


def stay_pick(
    item: int, city: str, hotel: str, stars: int, area: str, check_in, check_out, total, rooms=1
) -> Pick:
    offered = Stay(
        kind="stay",
        city=city,
        hotel=hotel,
        stars=stars,
        area=area,
        amenities=[],
        rooms=rooms,
        check_in=check_in,
        check_out=check_out,
    )
    offer = Offer(supplier="sim", offer_id=f"{hotel}-{item}", price=money(total), valid_until=VALID)
    fare = StayFare(
        kind="stay",
        room="double",
        rate_plan="FLEXIBLE",
        cancellation="free until the day before",
        offer=offer,
        backup=None,
        total=money(total),
        bases=[],
        breaks=[],
    )
    return Pick(item=item, offered=offered, fare=fare)


@dataclass(frozen=True)
class NotMet:
    """A wish not met by an option, with the parties it is not met for: every party asking it,
    or fewer. A case states it so, and `given_up` writes it as an entry of the contract."""

    wish: Wish
    parties: tuple[Party, ...]

    def __post_init__(self) -> None:
        numbers = [each.party for each in self.parties]
        if not numbers or len(set(numbers)) != len(numbers):
            raise ValueError(f"wish {self.wish.id} is not met for the parties {numbers}")
        if not set(numbers) <= set(self.wish.asked_by):
            raise ValueError(f"wish {self.wish.id} is asked by {self.wish.asked_by}, not {numbers}")


def given_up(missed: Sequence[NotMet]) -> list[GivenUp]:
    """The wishes not met, each as an entry of the contract's `gives_up`: the wish and its parties,
    each with its number and its name."""
    return [
        GivenUp(
            wish=each.wish,
            parties=[NamedParty(party=party.party, name=party.name) for party in each.parties],
        )
        for each in missed
    ]


def option(
    rank: int, label: str, rationale: str, picks, gives_up: Sequence[NotMet] = ()
) -> TripItinerary:
    total = sum((pick.fare.total.amount for pick in picks), Decimal("0"))
    return TripItinerary(
        rank=rank,
        label=label,
        rationale=rationale,
        picks=list(picks),
        total=money(total),
        gives_up=given_up(gives_up),
        broken_limits=[],
    )


def hour(day: date, h: int, m: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, h, m, tzinfo=UTC)


# --- the fixtures, by name

ANNA_AND_DAVID = (party(ANNA, "Anna"), party(DAVID, "David"))  # two parties
BOTH = (ANNA, DAVID)
TOGETHER = (party(ANNA, "Anna", adults=2),)  # Anna and David, one party
ANNA_ALONE = (ANNA,)


def _lisbon_proposed() -> Fixture:
    out, back = on(5, 10), on(5, 17)
    quiet = wish("w1", "a quiet room", ANNA_ALONE, (2,))
    requirements = stated(
        TOGETHER,
        [
            flights(1, ANNA_ALONE, journey("BOS", "LIS", out), journey("LIS", "BOS", back)),
            stay(2, ANNA_ALONE, "LIS", out, back, rooms=2),
        ],
        [everything(at_most=limit(3200))],
    )

    def early(carrier, minute, total, conditions="no refund"):
        legs = [("BOS", "LIS", hour(out, 6, minute), 7), ("LIS", "BOS", hour(back, 7, minute), 8)]
        return flights_pick(1, carrier, legs, total, conditions)

    options = (
        option(
            1,
            "Lowest price",
            "The lowest total, a four-star hotel in Alfama.",
            [
                early("TP", 15, 1140),
                stay_pick(2, "LIS", "Hotel Alfama Garden", 4, "Alfama", out, back, 1260, rooms=2),
            ],
        ),
        option(
            2,
            "By the river",
            "A hotel on the river front, a little dearer.",
            [
                early("TP", 40, 1190),
                stay_pick(2, "LIS", "Casa do Rio", 4, "Cais do Sodre", out, back, 1420, rooms=2),
            ],
            gives_up=[NotMet(quiet, TOGETHER)],
        ),
        option(
            3,
            "Flexible fares",
            "Fares free to change, and a five-star hotel in Baixa.",
            [
                early("UA", 55, 1390, "free changes"),
                stay_pick(2, "LIS", "Hotel Baixa Real", 5, "Baixa", out, back, 1690, rooms=2),
            ],
        ),
    )
    return Fixture(
        name="lisbon_proposed",
        wishes_said="I need a quiet room, and we'd both like a hotel near the old town.",
        trip_id=5101,
        status="proposed",
        requirements=requirements,
        wishes=(
            quiet,
            wish("w2", "a hotel near the old town", ANNA_ALONE, (2,)),
        ),
        proposals=(Proposed(1, 1, options),),
        opening="Hi, I'm planning a week in Lisbon with my friend David, 10 to 17 May, flying "
        "together from Boston. Please keep us on one booking, but with two separate rooms. I "
        "need a quiet room, and we'd both like a hotel near the old town. Our budget is about "
        "3,200 dollars in all.",
    )


def _lisbon_two_proposals() -> Fixture:
    out, back = on(5, 24), on(5, 31)
    requirements = stated(
        TOGETHER,
        [
            flights(1, ANNA_ALONE, journey("BOS", "LIS", out), journey("LIS", "BOS", back)),
            stay(2, ANNA_ALONE, "LIS", out, back, rooms=2),
        ],
    )

    def flown(h, total):
        legs = [("BOS", "LIS", hour(out, h), 7), ("LIS", "BOS", hour(back, h + 1), 8)]
        return flights_pick(1, "TP", legs, total)

    def hotel(name, total):
        return stay_pick(2, "LIS", name, 4, "Chiado", out, back, total, rooms=2)

    first = (
        option(
            1, "Lowest price", "The lowest total.", [flown(6, 1080), hotel("Hotel Chiado", 1240)]
        ),
        option(
            2,
            "Central hotel",
            "A hotel in the centre.",
            [flown(7, 1130), hotel("Casa Rossio", 1390)],
        ),
    )
    second = (
        option(
            1,
            "Lowest price",
            "The lowest total, flights after nine.",
            [flown(10, 1210), hotel("Hotel Chiado", 1240)],
        ),
        option(
            2,
            "Afternoon flights",
            "Later flights, a central hotel.",
            [flown(13, 1260), hotel("Casa Rossio", 1390)],
        ),
    )
    return Fixture(
        name="lisbon_two_proposals",
        wishes_said="I need a quiet room, and we'd both like a hotel near the old town.",
        trip_id=5102,
        status="proposed",
        requirements=requirements,
        wishes=(
            wish("w1", "a quiet room", ANNA_ALONE, (2,)),
            wish("w2", "a hotel near the old town", ANNA_ALONE, (2,)),
            wish("w3", "flights after nine in the morning", ANNA_ALONE, (1,)),
        ),
        revision=2,
        proposals=(Proposed(1, 1, first), Proposed(2, 2, second)),
        opening="Hello! Lisbon for David and me, 24 to 31 May, flying from Boston. We're going "
        "as one group and would like two rooms. I need a quiet room, and we'd both like a hotel "
        "near the old town. We have no spending cap in mind.",
    )


def _madrid_suggestions() -> Fixture:
    out, back = on(6, 2), on(6, 9)
    garden = wish("w2", "a hotel with a garden", ANNA_ALONE, (2,))
    requirements = stated(
        TOGETHER,
        [
            flights(1, ANNA_ALONE, journey("BOS", "MAD", out), journey("MAD", "BOS", back)),
            stay(2, ANNA_ALONE, "MAD", out, back, rooms=2),
        ],
    )
    legs = [("BOS", "MAD", hour(out, 9), 7), ("MAD", "BOS", hour(back, 11), 8)]
    options = (
        option(
            1,
            "Lowest price",
            "The lowest total, in Malasana.",
            [
                flights_pick(1, "IB", legs, 980),
                stay_pick(2, "MAD", "Hotel Malasana", 4, "Malasana", out, back, 1120, rooms=2),
            ],
            gives_up=[NotMet(garden, TOGETHER)],
        ),
        option(
            2,
            "Quiet and green",
            "A quiet street, no garden.",
            [
                flights_pick(1, "UX", legs, 1040),
                stay_pick(2, "MAD", "Casa Retiro", 4, "Retiro", out, back, 1210, rooms=2),
            ],
            gives_up=[NotMet(garden, TOGETHER)],
        ),
    )
    suggestions = (
        Suggestion(
            label="Items 1 and 2 a day later",
            summary="Every date of items 1 and 2, one day later.",
            requirements=moved(requirements, 1, 1, 2),
            withdrawn_wishes=[],
        ),
        Suggestion(
            label="Without the wish: a hotel with a garden",
            summary='The parties\' wishes without "a hotel with a garden".',
            requirements=requirements,
            withdrawn_wishes=["w2"],
        ),
    )
    return Fixture(
        name="madrid_suggestions",
        wishes_said="I'd like a quiet street, and David would love a hotel with a garden.",
        trip_id=5103,
        status="proposed",
        requirements=requirements,
        wishes=(
            wish("w1", "a quiet street", ANNA_ALONE, (2,)),
            garden,
        ),
        proposals=(Proposed(1, 1, options, suggestions),),
        opening="Hello! Madrid for my friend David and me, 2 to 9 June, from Boston, booked "
        "together but in two rooms. I'd like a quiet street, and David would love a hotel with "
        "a garden. No budget for this one.",
    )


def _porto_approved() -> Fixture:
    out, back = on(6, 14), on(6, 21)
    requirements = stated(
        TOGETHER,
        [
            flights(1, ANNA_ALONE, journey("BOS", "OPO", out), journey("OPO", "BOS", back)),
            stay(2, ANNA_ALONE, "OPO", out, back, rooms=2),
        ],
    )
    legs = [("BOS", "OPO", hour(out, 11), 7), ("OPO", "BOS", hour(back, 12), 8)]
    options = (
        option(
            1,
            "Lowest price",
            "The lowest total, breakfast included.",
            [
                flights_pick(1, "TP", legs, 1020),
                stay_pick(2, "OPO", "Hotel Ribeira", 4, "Ribeira", out, back, 1180, rooms=2),
            ],
        ),
        option(
            2,
            "Old town",
            "A hotel in the old town, breakfast included.",
            [
                flights_pick(1, "TP", legs, 1020),
                stay_pick(2, "OPO", "Casa Se", 4, "Se", out, back, 1300, rooms=2),
            ],
        ),
    )
    return Fixture(
        name="porto_approved",
        wishes_said="with breakfast included at the hotel",
        trip_id=5104,
        status="approved",
        requirements=requirements,
        wishes=(wish("w1", "breakfast included", ANNA_ALONE, (2,)),),
        proposals=(Proposed(1, 1, options),),
        accepted=(1, 1),
        opening="Hi! A trip to Porto for David and me, 14 to 21 June, from Boston, with "
        "breakfast included at the hotel. Put us both under one booking, with a room for each "
        "of us, and there's no budget to keep to.",
    )


def _lisbon_planning() -> Fixture:
    requirements = stated(
        ANNA_AND_DAVID,
        [
            flights(1, BOTH, journey("BOS", "LIS", on(5, 10)), journey("LIS", "BOS", on(5, 20))),
            stay(2, BOTH, "LIS", on(5, 12), on(5, 19), rooms=2),
        ],
        [everything(at_most=limit(2500))],
    )
    return Fixture(
        name="lisbon_planning",
        wishes_said="I'd love a room with a balcony.",
        trip_id=5105,
        status="planning",
        requirements=requirements,
        wishes=(wish("w1", "a room with a balcony", (ANNA,), (2,)),),
        opening="Hello, David and I fly from Boston to Lisbon on 10 May and back on 20 May. We "
        "stay with friends the first two nights, so we need a hotel from 12 to 19 May. Please "
        "set us up separately: we pay our own shares and may change plans independently, each "
        "with a room of our own. I'd love a room with a balcony. We have about 2,500 dollars "
        "for the whole trip.",
    )


def _madrid_lisbon() -> Fixture:
    requirements = stated(
        ANNA_AND_DAVID,
        [
            flights(
                1,
                BOTH,
                journey("BOS", "MAD", on(6, 3)),
                journey("MAD", "LIS", on(6, 7)),
                journey("LIS", "BOS", on(6, 10)),
            ),
            stay(2, BOTH, "MAD", on(6, 3), on(6, 7), rooms=2),
        ],
    )
    return Fixture(
        name="madrid_lisbon",
        wishes_said="I'd like a late check-out, and David wants a hotel with a pool.",
        trip_id=5106,
        status="planning",
        requirements=requirements,
        wishes=(
            wish("w1", "a late check-out", (ANNA,), (2,)),
            wish("w2", "a hotel with a pool", (DAVID,), (2,)),
        ),
        opening="Hi! David and I fly Boston to Madrid on 3 June, on to Lisbon on 7 June, and "
        "home from Lisbon on 10 June. We book independently of each other, one room apiece. "
        "For now just a hotel in Madrid, 3 to 7 June. I'd like a late check-out, and David "
        "wants a hotel with a pool. No budget yet.",
    )


def _barcelona_stays_budget() -> Fixture:
    out, back = on(6, 20), on(6, 27)
    requirements = stated(
        TOGETHER,
        [
            flights(1, ANNA_ALONE, journey("BOS", "BCN", out), journey("BCN", "BOS", back)),
            stay(2, ANNA_ALONE, "BCN", out, back, rooms=1),
        ],
        [for_kind("stay", at_most=limit(1400))],
    )
    return Fixture(
        name="barcelona_stays_budget",
        wishes_said="We'd like seats together on the flights",
        trip_id=5107,
        status="planning",
        requirements=requirements,
        wishes=(wish("w1", "seats together on the flights", ANNA_ALONE, (1,)),),
        opening="Hi, Barcelona for David and me, 20 to 27 June, from Boston. We're a couple on "
        "one booking, sharing one room. We'd like seats together on the flights, and we'd "
        "like to keep the hotel under 1,400 dollars.",
    )


def _lisbon_two_flights() -> Fixture:
    out, back = on(5, 24), on(5, 31)
    requirements = stated(
        ANNA_AND_DAVID,
        [
            flights(1, (ANNA,), journey("BOS", "LIS", out), journey("LIS", "BOS", back)),
            flights(2, (DAVID,), journey("LON", "LIS", out), journey("LIS", "LON", back)),
            stay(3, BOTH, "LIS", out, back, rooms=2),
        ],
    )
    return Fixture(
        name="lisbon_two_flights",
        wishes_said="One hotel for both of us, close to the river. David needs a gym in the hotel and I'd love a bathtub.",
        trip_id=5108,
        status="planning",
        requirements=requirements,
        wishes=(
            wish("w1", "a gym in the hotel", (DAVID,), (3,)),
            wish("w2", "a hotel close to the river", BOTH, (3,)),
            wish("w3", "a bathtub", (ANNA,), (3,)),
        ),
        opening="Hello! I fly from Boston and my friend David from London; we meet in Lisbon on "
        "24 May and both fly home on 31 May. One hotel for both of us, close to the river. "
        "David needs a gym in the hotel and I'd love a bathtub. David and I won't share a room, "
        "so that makes two rooms, and we haven't set a budget.",
    )


def _madrid_seville_budget() -> Fixture:
    requirements = stated(
        ANNA_AND_DAVID,
        [
            flights(1, BOTH, journey("BOS", "MAD", on(6, 5)), journey("SVQ", "BOS", on(6, 12))),
            stay(2, BOTH, "MAD", on(6, 5), on(6, 8), rooms=2),
            stay(3, BOTH, "SVQ", on(6, 8), on(6, 12), rooms=2),
        ],
        [on_items((3,), at_most=limit(900, "EUR", firm=True))],
    )
    return Fixture(
        name="madrid_seville_budget",
        wishes_said="Both hotels with air conditioning, please",
        trip_id=5109,
        status="planning",
        requirements=requirements,
        wishes=(wish("w1", "a hotel with air conditioning", BOTH, (2, 3)),),
        opening="Hi! David and I fly Boston to Madrid on 5 June and home from Seville on 12 "
        "June: a hotel in Madrid from 5 to 8 June and one in Seville from 8 to 12 June. We keep "
        "our trips on separate bookings and pay for ourselves, so separate rooms in both "
        "places. Both hotels with air conditioning, please, and the Seville one under 900 "
        "euros.",
    )


def _athens_couple_and_friend() -> Fixture:
    out, back = on(7, 1), on(7, 8)
    requirements = stated(
        (party(ANNA, "Anna", adults=2), party(DAVID, "David")),
        [
            flights(1, BOTH, journey("BOS", "ATH", out), journey("ATH", "BOS", back)),
            stay(2, BOTH, "ATH", out, back, rooms=2),
        ],
    )
    return Fixture(
        name="athens_couple_and_friend",
        wishes_said="David asks for a sea view.",
        trip_id=5110,
        status="planning",
        requirements=requirements,
        wishes=(wish("w1", "a sea view", (DAVID,), (2,)),),
        opening="Hello! My husband Marco and I are going to Athens with our friend David, 1 to "
        "8 July, all flying from Boston. Marco and I share one booking and one room; David "
        "books for himself, with a room of his own. David asks for a sea view. We haven't set "
        "any budget.",
    )


def _porto_faro() -> Fixture:
    requirements = stated(
        TOGETHER,
        [
            flights(
                1, ANNA_ALONE, journey("BOS", "OPO", on(7, 12)), journey("FAO", "BOS", on(7, 19))
            ),
            stay(2, ANNA_ALONE, "OPO", on(7, 12), on(7, 16), rooms=1),
        ],
    )
    return Fixture(
        name="porto_faro",
        wishes_said="near the river, please",
        trip_id=5111,
        status="planning",
        requirements=requirements,
        wishes=(wish("w1", "a hotel near the river", ANNA_ALONE, (2,)),),
        opening="Hi! David and I fly Boston to Porto on 12 July and home from Faro on 19 July. "
        "We're together on one booking and happy in one room. A hotel in Porto from 12 to 16 "
        "July, near the river, please. No budget needed. We'll sort out the rest later.",
    )


# --- the fixtures of the cases T, R, W, L and X


def held_infant(age: int) -> Child:
    """A child under 2 held on an adult's lap, with no seat of its own."""
    return Child(age=age, own_seat=False)


def joining(item: TripItem, number: int, from_date: date | None, to_date: date | None) -> TripItem:
    """The item with dates of the party's own in it, by its number: the day it joins, the day
    it leaves, or both."""
    parties = [
        Participation(party=number, from_date=from_date, to_date=to_date)
        if taking.party == number
        else taking
        for taking in item.parties
    ]
    return item.model_copy(update={"parties": parties})


def _krakow_siblings() -> Fixture:
    out, back = on(7, 6), on(7, 13)
    return Fixture(
        name="krakow_siblings",
        trip_id=5301,
        status="planning",
        requirements=stated(
            (party(1, "Anna"), party(2, "Oskar")),
            [
                flights(1, (1, 2), journey("BOS", "KRK", out), journey("KRK", "BOS", back)),
                stay(2, (1, 2), "KRK", out, back, rooms=2),
            ],
        ),
        wishes=(wish("w1", "a hotel in the old town", (1,), (2,)),),
        wishes_said="A hotel in the old town would be lovely.",
        opening="Hi! My brother Oskar and I fly from Boston to Krakow on 6 July and back on 13 "
        "July, with a hotel in Krakow for the week. We each pay for ourselves, so separate "
        "bookings and a room each. A hotel in the old town would be lovely. No budget.",
    )


def _vienna_family() -> Fixture:
    out, back = on(8, 2), on(8, 9)
    return Fixture(
        name="vienna_family",
        trip_id=5302,
        status="planning",
        requirements=stated(
            (party(1, "Anna", adults=2, children=(10, 7)),),
            [
                flights(1, (1,), journey("BOS", "VIE", out), journey("VIE", "BOS", back)),
                stay(2, (1,), "VIE", out, back, rooms=2),
            ],
            [everything(at_most=limit(6000))],
        ),
        wishes=(wish("w1", "connecting rooms", (1,), (2,)),),
        wishes_said="Connecting rooms if possible.",
        opening="Hello! My husband and I are taking our boys, 10 and 7, from Boston to Vienna on "
        "2 August, back on 9 August, with a hotel in Vienna for the week. We're one family on "
        "one booking and need two rooms. Connecting rooms if possible. We'd like to stay around "
        "6,000 dollars in all.",
    )


def _rome_baby() -> Fixture:
    out, back = on(9, 10), on(9, 17)
    requirements = stated(
        (party(1, "Anna", adults=2),),
        [
            flights(1, (1,), journey("BOS", "FCO", out), journey("FCO", "BOS", back)),
            stay(2, (1,), "ROM", out, back, rooms=1),
        ],
    )
    family = requirements.parties[0].model_copy(update={"children": [held_infant(1)]})
    return Fixture(
        name="rome_baby",
        trip_id=5303,
        status="planning",
        requirements=requirements.model_copy(update={"parties": [family]}),
        wishes=(wish("w1", "a cot in the room", (1,), (2,)),),
        wishes_said="We'll need a cot in the room.",
        opening="Hi! My husband and I are flying from Boston to Rome on 10 September with our "
        "baby girl on my lap, back on 17 September, and need a hotel in Rome for the week. One "
        "booking, one room. We'll need a cot in the room. No budget.",
    )


def _budapest_friends() -> Fixture:
    out, back = on(9, 3), on(9, 10)
    return Fixture(
        name="budapest_friends",
        trip_id=5304,
        status="planning",
        requirements=stated(
            (party(1, "Anna", adults=2), party(2, "David")),
            [
                flights(1, (1,), journey("BOS", "BUD", out), journey("BUD", "BOS", back)),
                flights(2, (2,), journey("ORD", "BUD", out), journey("BUD", "ORD", back)),
                stay(3, (1,), "BUD", out, back, rooms=1),
            ],
        ),
        wishes=(wish("w1", "a quiet hotel", (1,), (3,)),),
        wishes_said="We'd like a quiet hotel.",
        opening="Hi! My husband and I fly Boston to Budapest on 3 September and back on 10 "
        "September; our friend David flies from Chicago on the same days. David books "
        "separately from us. We need a hotel in Budapest for the week for the two of us, one "
        "room; David has his own place. We'd like a quiet hotel. No budget.",
    )


def _florence_couple() -> Fixture:
    out, back = on(10, 1), on(10, 8)
    return Fixture(
        name="florence_couple",
        trip_id=5305,
        status="planning",
        requirements=stated(
            (party(1, "Anna", adults=2),),
            [
                flights(1, (1,), journey("BOS", "FLR", out), journey("FLR", "BOS", back)),
                stay(2, (1,), "FLR", out, back, rooms=1),
            ],
        ),
        wishes=(
            wish("w1", "aisle seats", (1,), (1,)),
            wish("w2", "a hotel with a garden", (1,), (2,)),
        ),
        wishes_said="We'd like aisle seats and a hotel with a garden.",
        opening="Hello! My husband and I fly from Boston to Florence on 1 October and home on 8 "
        "October, with a hotel in Florence for the week. One booking, one room. We'd like "
        "aisle seats and a hotel with a garden. No budget.",
    )


def _seville_solo() -> Fixture:
    out, back = on(5, 15), on(5, 20)
    return Fixture(
        name="seville_solo",
        trip_id=5306,
        status="planning",
        requirements=stated(
            (party(1, "Anna"),),
            [
                flights(1, (1,), journey("BOS", "SVQ", out), journey("SVQ", "BOS", back)),
                stay(2, (1,), "SVQ", out, back, rooms=1),
            ],
            [for_kind("stay", at_most=limit(900, firm=True))],
        ),
        wishes=(wish("w1", "a hotel within walking distance of the cathedral", (1,), (2,)),),
        wishes_said="A hotel within walking distance of the cathedral, please.",
        opening="Hi! Just me: Boston to Seville on 15 May, back on 20 May, and a hotel in "
        "Seville for those nights. A hotel within walking distance of the cathedral, please, "
        "and the hotel must stay under 900 dollars.",
    )


def _summer_long() -> Fixture:
    """The long trip: one flights item of four journeys, two stays, two parties, three
    budgets and four wishes."""
    vienna, split, dubrovnik, munich = on(6, 3), on(6, 7), on(6, 12), on(6, 14)
    return Fixture(
        name="summer_long",
        trip_id=5307,
        status="planning",
        requirements=stated(
            (party(1, "Anna", adults=2), party(2, "Nadia", children=(8,))),
            [
                flights(
                    1,
                    (1, 2),
                    journey("BOS", "VIE", vienna, 1),
                    journey("VIE", "SPU", split, 1),
                    journey("DBV", "MUC", dubrovnik, 1),
                    journey("MUC", "BOS", munich, 1),
                ),
                stay(2, (1, 2), "VIE", vienna, split, rooms=2),
                stay(3, (1, 2), "SPU", split, dubrovnik, rooms=2),
            ],
            [
                everything(at_most=limit(9000, firm=True), at_least=limit(6000)),
                for_kind("flights", at_most=limit(4000)),
                on_items((3,), at_most=limit(1500)),
            ],
        ),
        wishes=(
            wish("w1", "window seats", (1,), (1,)),
            wish("w2", "a hotel near the opera", (2,), (2,)),
            wish("w3", "a sea view", (1, 2), (3,)),
            wish("w4", "quiet rooms", (2,)),
        ),
        wishes_said="My husband and I want window seats; Nadia would like a hotel near the "
        "opera in Vienna; we'd all love a sea view in Split, and Nadia asks for quiet rooms "
        "everywhere.",
        opening="Hello! A big summer trip: my husband and I, and my friend Nadia with her son, "
        "who is 8. We all fly together from Boston to Vienna on 3 June, Vienna to Split on 7 "
        "June, then drive down and fly Dubrovnik to Munich on 12 June and Munich home to Boston "
        "on 14 June; each flight may move a day either way. Hotels in Vienna from 3 to 7 June "
        "and in Split from 7 to 12 June. Nadia and we book separately, a room for each family "
        "in both hotels. My husband and I want window seats; Nadia would like a hotel near the "
        "opera in Vienna; we'd all love a sea view in Split, and Nadia asks for quiet rooms "
        "everywhere. We'd like to spend between 6,000 and 9,000 dollars, 9,000 at the very "
        "most, about 4,000 of it on the flights and about 1,500 on the Split hotel.",
    )


def _nice_shared() -> Fixture:
    out, arrives, back = on(7, 20), on(7, 22), on(7, 27)
    hotel = joining(stay(3, (1, 2), "NCE", out, back, rooms=2), 2, arrives, None)
    return Fixture(
        name="nice_shared",
        trip_id=5308,
        status="planning",
        requirements=stated(
            (party(1, "Anna"), party(2, "David")),
            [
                flights(1, (1,), journey("BOS", "NCE", out), journey("NCE", "BOS", back)),
                flights(2, (2,), journey("JFK", "NCE", arrives), journey("NCE", "JFK", back)),
                hotel,
            ],
        ),
        wishes=(wish("w1", "a balcony", (2,), (3,)),),
        wishes_said="David would like a balcony.",
        opening="Hi! I fly from Boston to Nice on 20 July and back on 27 July. My friend David "
        "flies from New York on 22 July and home on 27 July, and joins me at the hotel in Nice "
        "from the 22nd. We book separately, a room each. David would like a balcony. No budget.",
    )


def _munich_autumn() -> Fixture:
    out, back = on(10, 2), on(10, 9)
    return Fixture(
        name="munich_autumn",
        trip_id=5309,
        status="planning",
        requirements=stated(
            (party(1, "Anna", adults=2),),
            [
                flights(1, (1,), journey("BOS", "MUC", out), journey("MUC", "BOS", back)),
                stay(2, (1,), "MUC", out, back, rooms=1),
            ],
            [everything(at_most=limit(3000))],
        ),
        wishes=(wish("w1", "a hotel near the English Garden", (1,), (2,)),),
        wishes_said="A hotel near the English Garden, please.",
        opening="Hello! My husband and I fly from Boston to Munich on 2 October and back on 9 "
        "October, with a hotel in Munich for the week. One booking, one room. A hotel near the "
        "English Garden, please. We'd like to keep it all around 3,000 dollars.",
    )


def _dublin_couple() -> Fixture:
    out, back = on(8, 20), on(8, 27)
    return Fixture(
        name="dublin_couple",
        trip_id=5310,
        status="planning",
        requirements=stated(
            (party(1, "Anna", adults=2),),
            [
                flights(1, (1,), journey("BOS", "DUB", out), journey("DUB", "BOS", back)),
                stay(2, (1,), "DUB", out, back, rooms=1),
            ],
        ),
        wishes=(wish("w1", "a hotel with a bar", (1,), (2,)),),
        wishes_said="A hotel with a bar would be nice.",
        opening="Hi! My husband and I fly Boston to Dublin on 20 August and back on 27 August, "
        "with a hotel in Dublin for the week. One booking, one room. A hotel with a bar would "
        "be nice. No budget.",
    )


def _nordic_two_stays() -> Fixture:
    out, moves, back = on(6, 18), on(6, 21), on(6, 25)
    return Fixture(
        name="nordic_two_stays",
        trip_id=5311,
        status="planning",
        requirements=stated(
            (party(1, "Anna", adults=2),),
            [
                flights(1, (1,), journey("BOS", "CPH", out), journey("GOT", "BOS", back)),
                stay(2, (1,), "CPH", out, moves, rooms=1),
                stay(3, (1,), "GOT", moves, back, rooms=1),
            ],
            [on_items((3,), at_most=limit(800))],
        ),
        wishes=(wish("w1", "a hotel near the harbour", (1,), (2,)),),
        wishes_said="We'd like a hotel near the harbour in Copenhagen.",
        opening="Hi! My husband and I fly Boston to Copenhagen on 18 June and home from "
        "Gothenburg on 25 June. Hotels in Copenhagen from 18 to 21 June and in Gothenburg from "
        "21 to 25 June, taking the train between. One booking, one room. We'd like a hotel near "
        "the harbour in Copenhagen, and the Gothenburg hotel kept to about 800 dollars.",
    )


def _zurich_friends() -> Fixture:
    out, back = on(9, 20), on(9, 27)
    return Fixture(
        name="zurich_friends",
        trip_id=5312,
        status="planning",
        requirements=stated(
            (party(1, "Anna"), party(2, "Felix")),
            [
                flights(1, (1, 2), journey("BOS", "ZRH", out), journey("ZRH", "BOS", back)),
                stay(2, (1, 2), "ZRH", out, back, rooms=2),
            ],
        ),
        wishes=(
            wish("w1", "a lake view", (2,), (2,)),
            wish("w2", "an early check-in", (1,), (2,)),
        ),
        wishes_said="Felix would love a lake view, and I'd like an early check-in.",
        opening="Hello! My colleague Felix and I fly from Boston to Zurich on 20 September and "
        "back on 27 September, with a hotel in Zurich for the week. We book separately, a room "
        "each. Felix would love a lake view, and I'd like an early check-in. No budget.",
    )


def _geneva_solo(revision: int) -> Fixture:
    out, back = on(11, 5), on(11, 12)
    wishes = (wish("w1", "a hotel by the lake", (1,), (2,)),)
    if revision > 1:
        wishes += (wish("w2", "a room on a high floor", (1,), (2,)),)
    return Fixture(
        name="geneva_solo" if revision == 1 else f"geneva_solo_revision_{revision}",
        trip_id=5313,
        status="planning",
        revision=revision,
        requirements=stated(
            (party(1, "Anna"),),
            [
                flights(1, (1,), journey("BOS", "GVA", out), journey("GVA", "BOS", back)),
                stay(2, (1,), "GVA", out, back, rooms=1),
            ],
            [everything(at_most=limit(2500))],
        ),
        wishes=wishes,
        wishes_said="A hotel by the lake, please.",
        opening="Hi! Just me, flying Boston to Geneva on 5 November and back on 12 November, "
        "with a hotel in Geneva for the week. A hotel by the lake, please. I'd like to keep "
        "the whole trip around 2,500 dollars.",
    )


def first_only(fixture: Fixture, name: str, wishes: int) -> Fixture:
    """The fixture at its first revision: its first proposal alone, and its first wishes."""
    return replace(
        fixture,
        name=name,
        revision=1,
        proposals=fixture.proposals[:1],
        wishes=fixture.wishes[:wishes],
    )


# --- the fixtures of group V: trips holding what planning found

# The Planner's note on how a plan's places were filled, one for each kind of item, and one for
# each where a value found no place among the plan's alternatives: as the Planner worded them
# when the cases of group V were added. Each stands here alone, on one line, and every plan
# holding it names the constant, so a later wording of the Planner's is carried into the cases
# by changing this line alone. The last constant holds the Planner's sentences on a search of
# flights cut short by its budget (`search_cut_short`, the days moved adding up to 3), as worded
# when V5 was added.
FLIGHTS_NOTE = "Then, up to the plan's 64 alternatives: one choice for each departure time of day (in three-hour bands, each journey), airline, airport and pair of days not yet among those above, these taking turns in that order, then the next choices that are not near-copies of one above (the same airlines and days, every departure within an hour, the price within 2 percent); each the most balanced of those left on price, convenience and the soft wishes together, every measure scaled and summed, with no weights."
FLIGHTS_NOTE_AS_MANY_AS_FIT = "Then, up to the plan's 64 alternatives: one choice for each departure time of day (in three-hour bands, each journey), airline, airport and pair of days not yet among those above, these taking turns in that order, as many as fit, then the next choices that are not near-copies of one above (the same airlines and days, every departure within an hour, the price within 2 percent); each the most balanced of those left on price, convenience and the soft wishes together, every measure scaled and summed, with no weights."
STAYS_NOTE = "Then, up to the plan's 64 alternatives: one stay for each hotel and pair of dates not yet among those above, the two taking turns, then the next stays; each the most balanced of those left on price, stars, dates, nights, terms and the soft wishes together, every measure scaled and summed, with no weights."
STAYS_NOTE_AS_MANY_AS_FIT = "Then, up to the plan's 64 alternatives: one stay for each hotel and pair of dates not yet among those above, the two taking turns, as many as fit, then the next stays; each the most balanced of those left on price, stars, dates, nights, terms and the soft wishes together, every measure scaled and summed, with no weights."
SEARCH_CUT_SHORT_NOTE = "The search for tickets was cut short: on all their possible days, these journeys need more searches than the limit for one item. One-way tickets were searched for on every possible day. Tickets for several journeys were searched for in full wherever the days moved from those asked for, added up over all the journeys of the ticket, come to 3 or fewer. Beyond that, their search is not complete, so a better or cheaper choice may have been missed. A narrower range of days, around those most wanted, can be searched more fully."


def found(rationale: str, pick: Pick) -> Alternative:
    """An alternative found by planning for an item: the offer and the fare of a pick."""
    return Alternative(
        label=pick.offered.kind,
        rationale=rationale,
        offered=pick.offered,
        breaks=[],
        fares=[pick.fare],
    )


def plan_of(trip_id: int, item: int, note: str, *alternatives: Alternative) -> dict:
    """The plan recorded last for an item, as `TripsView` returns it: the alternatives found,
    none unavailable, and the Planner's note on how they were chosen."""
    return {
        "item": item,
        "request_id": f"plan-request-{trip_id}-{item}",
        "alternatives": [each.model_dump(mode="json") for each in alternatives],
        "unavailable_reason": None,
        "note": note,
    }


def _lisbon_found() -> Fixture:
    """Lisbon in June, one proposal of two options; planning found two more flights and a
    third hotel, in Belem, held by no option."""
    out, back = on(6, 7), on(6, 14)
    requirements = stated(
        TOGETHER,
        [
            flights(1, ANNA_ALONE, journey("BOS", "LIS", out), journey("LIS", "BOS", back)),
            stay(2, ANNA_ALONE, "LIS", out, back, rooms=2),
        ],
    )

    def flown(carrier, h, m, total):
        legs = [("BOS", "LIS", hour(out, h, m), 7), ("LIS", "BOS", hour(back, h + 1, m), 8)]
        return flights_pick(1, carrier, legs, total)

    def hotel(name, area, total):
        return stay_pick(2, "LIS", name, 4, area, out, back, total, rooms=2)

    early, later = flown("TP", 6, 10, 1100), flown("TP", 9, 30, 1150)
    graca = hotel("Hotel Graca Vista", "Graca", 1300)
    alfama = hotel("Casa Alfama Azul", "Alfama", 1380)
    options = (
        option(1, "Lowest price", "The lowest total, a hotel in Graca.", [early, graca]),
        option(2, "Old quarter", "A hotel in Alfama, the flights a little later.", [later, alfama]),
    )
    plans = (
        plan_of(
            5114,
            1,
            FLIGHTS_NOTE,
            found("an early departure", early),
            found("a later morning departure", later),
            found("an afternoon departure", flown("UA", 13, 45, 1240)),
            found("an evening departure", flown("AA", 17, 20, 1180)),
        ),
        plan_of(
            5114,
            2,
            STAYS_NOTE,
            found("a hotel in Graca", graca),
            found("a hotel in Alfama", alfama),
            found("a hotel in Belem", hotel("Hotel Belem Rio", "Belem", 1250)),
        ),
    )
    return Fixture(
        name="lisbon_found",
        trip_id=5114,
        status="proposed",
        requirements=requirements,
        proposals=(Proposed(1, 1, options),),
        plans=plans,
        opening="Hi! Lisbon for David and me, 7 to 14 June, flying from Boston and back. Book us "
        "together on one booking, with two rooms. No budget for this one.",
    )


def _valencia_found() -> Fixture:
    """Valencia in July, one proposal of three options; planning found a fourth flight and a
    fourth hotel, none of its hotels costing less than the hotel of option 2."""
    out, back = on(7, 5), on(7, 12)
    requirements = stated(
        TOGETHER,
        [
            flights(1, ANNA_ALONE, journey("BOS", "VLC", out), journey("VLC", "BOS", back)),
            stay(2, ANNA_ALONE, "VLC", out, back, rooms=2),
        ],
    )

    def flown(carrier, h, m, total, conditions="no refund"):
        legs = [("BOS", "VLC", hour(out, h, m), 8), ("VLC", "BOS", hour(back, h + 1, m), 9)]
        return flights_pick(1, carrier, legs, total, conditions)

    def hotel(name, stars, area, total):
        return stay_pick(2, "VLC", name, stars, area, out, back, total, rooms=2)

    morning, noon = flown("IB", 8, 0, 1000), flown("IB", 12, 30, 1200)
    flexible = flown("UX", 15, 0, 1300, "free changes")
    ruzafa = hotel("Hotel Ruzafa Patio", 4, "Ruzafa", 1350)
    beach = hotel("Hotel Malvarrosa Sol", 4, "Malvarrosa", 1240)
    old_town = hotel("Palau Ciutat Vella", 5, "Ciutat Vella", 1700)
    options = (
        option(1, "Lowest price", "The lowest total, a hotel in Ruzafa.", [morning, ruzafa]),
        option(2, "By the beach", "A hotel on the beach, the flights at midday.", [noon, beach]),
        option(
            3, "Flexible fares", "Fares free to change, a five-star hotel.", [flexible, old_town]
        ),
    )
    plans = (
        plan_of(
            5115,
            1,
            FLIGHTS_NOTE_AS_MANY_AS_FIT,
            found("a morning departure", morning),
            found("a midday departure", noon),
            found("an afternoon departure, free to change", flexible),
            found("an evening departure", flown("VY", 19, 40, 1080)),
        ),
        plan_of(
            5115,
            2,
            STAYS_NOTE_AS_MANY_AS_FIT,
            found("a hotel in Ruzafa", ruzafa),
            found("a hotel on the beach", beach),
            found("a five-star hotel", old_town),
            found("a guesthouse in El Carmen", hotel("Hostal Turia Jardin", 3, "El Carmen", 1290)),
        ),
    )
    return Fixture(
        name="valencia_found",
        trip_id=5115,
        status="proposed",
        requirements=requirements,
        proposals=(Proposed(1, 1, options),),
        plans=plans,
        opening="Hello, a week in Valencia for David and me, 5 to 12 July, flying from Boston "
        "and back. One booking for the two of us, with two rooms, and there is no budget to "
        "keep to.",
    )


def _stockholm_athens_found() -> Fixture:
    """Four journeys in September, each open to two days either way: more searches than the
    Planner's budget for one item, so its search was cut short, with every ticket moved by 3
    days or fewer in all searched for. One proposal of two options; planning found three more
    choices of flights, none costing less than option 1, one of them leaving on another day."""
    days = (on(9, 3), on(9, 9), on(9, 15), on(9, 21))
    places = ("BOS", "ARN", "WAW", "ATH", "BOS")
    hours = (8, 2, 3, 11)
    routes = list(zip(places, places[1:]))

    def flown(carrier, h, m, total, leaving=days):
        legs = [
            (origin, destination, hour(day, h, m), flying)
            for (origin, destination), day, flying in zip(routes, leaving, hours)
        ]
        return flights_pick(1, carrier, legs, total)

    midday, morning = flown("LO", 12, 15, 1480), flown("SK", 9, 40, 1620)
    a_day_later = (days[0], days[1], days[2], on(9, 22))
    options = (
        option(1, "Lowest price", "The lowest total found, leaving around midday.", [midday]),
        option(2, "Mornings", "Every flight in the morning, a little dearer.", [morning]),
    )
    plan = plan_of(
        5117,
        1,
        f"{SEARCH_CUT_SHORT_NOTE} {FLIGHTS_NOTE}",  # in the Planner's order, joined as it joins
        found("midday departures", midday),
        found("morning departures", morning),
        found("afternoon departures", flown("LH", 15, 5, 1555)),
        found("evening departures", flown("AF", 18, 30, 1690)),
        found("home a day later", flown("LO", 12, 15, 1510, a_day_later)),
    )
    return Fixture(
        name="stockholm_athens_found",
        trip_id=5117,
        status="proposed",
        requirements=stated(
            (party(1, "Anna"),),
            [
                flights(
                    1,
                    (1,),
                    *[
                        journey(origin, destination, day, 2)
                        for (origin, destination), day in zip(routes, days)
                    ],
                )
            ],
        ),
        proposals=(Proposed(1, 1, options),),
        plans=(plan,),
        opening="Hello! In September I'm visiting friends around Europe, on my own: Boston to "
        "Stockholm on 3 September, Stockholm to Warsaw on 9 September, Warsaw to Athens on 15 "
        "September, and Athens home to Boston on 21 September. Any of those flights could leave "
        "up to two days sooner or later. My friends are putting me up, so no hotels, and I have "
        "no budget in mind.",
    )


# --- the fixtures of group J: trips in force holding a long flights item


def _west_loop() -> Fixture:
    """One party flying five journeys as one item, a hotel at the third journey's end: an item
    at the contract's limit with a stay tied to one of its journeys."""
    return Fixture(
        name="west_loop",
        trip_id=5314,
        status="planning",
        requirements=stated(
            (party(1, "Anna"),),
            [
                flights(
                    1,
                    (1,),
                    journey("BOS", "DEN", on(5, 4)),
                    journey("DEN", "SLC", on(5, 7)),
                    journey("SLC", "SEA", on(5, 10)),
                    journey("SEA", "SFO", on(5, 14)),
                    journey("SFO", "BOS", on(5, 18)),
                ),
                stay(2, (1,), "SEA", on(5, 10), on(5, 14), rooms=1),
            ],
        ),
        wishes=(wish("w1", "vegetarian meals", (1,)),),
        wishes_said="I'm vegetarian, so vegetarian meals wherever a meal comes with the booking.",
        opening="Hi! Just me, on a loop round the West in May: Boston to Denver on 4 May, Denver "
        "to Salt Lake City on 7 May, Salt Lake City to Seattle on 10 May, Seattle to San "
        "Francisco on 14 May, and San Francisco home to Boston on 18 May. I need a hotel in "
        "Seattle from 10 to 14 May; everywhere else I stay with friends. I'm vegetarian, so "
        "vegetarian meals wherever a meal comes with the booking. No budget.",
    )


def _baltic_tour() -> Fixture:
    """Two parties flying five journeys together, as one item at the contract's limit."""
    return Fixture(
        name="baltic_tour",
        trip_id=5315,
        status="planning",
        requirements=stated(
            (party(1, "Anna"), party(2, "Lena")),
            [
                flights(
                    1,
                    (1, 2),
                    journey("BOS", "KEF", on(7, 5)),
                    journey("KEF", "OSL", on(7, 8)),
                    journey("OSL", "HEL", on(7, 11)),
                    journey("HEL", "RIX", on(7, 15)),
                    journey("RIX", "BOS", on(7, 18)),
                ),
            ],
        ),
        wishes=(wish("w1", "hand luggage only", (1, 2)),),
        wishes_said="We both travel with hand luggage only.",
        opening="Hi! My friend Lena and I are flying round the north of Europe this summer, "
        "every flight together, though we book separately: Boston to Reykjavik on 5 July, "
        "Reykjavik to Oslo on 8 July, Oslo to Helsinki on 11 July, Helsinki to Riga on 15 July, "
        "and Riga home to Boston on 18 July. Flights only: we stay with friends along the way. "
        "We both travel with hand luggage only. No budget.",
    )


def _peru_loop() -> Fixture:
    """One party's flights in two items at her own asking, a budget on the first alone, and a
    hotel tied at both ends to journeys of the second."""
    return Fixture(
        name="peru_loop",
        trip_id=5316,
        status="planning",
        requirements=stated(
            (party(1, "Anna"),),
            [
                flights(
                    1, (1,), journey("BOS", "LIM", on(10, 1)), journey("LIM", "BOS", on(10, 15))
                ),
                flights(
                    2,
                    (1,),
                    journey("LIM", "CUZ", on(10, 4)),
                    journey("CUZ", "AQP", on(10, 8)),
                    journey("AQP", "LIM", on(10, 11)),
                ),
                stay(3, (1,), "CUZ", on(10, 4), on(10, 8), rooms=1),
            ],
            [on_items((1,), at_most=limit(1200, firm=True))],
        ),
        bought_together=(booked(1, 2), booked(3, 4, 5)),
        wishes=(wish("w1", "a window seat on every flight", (1,)),),
        wishes_said="A window seat on every flight, please.",
        opening="Hello! I leave Boston for Lima on 1 October and return from Lima on 15 October. "
        "In between I fly Lima to Cusco on 4 October, Cusco to Arequipa on 8 October and "
        "Arequipa back to Lima on 11 October. Please book those three flights within Peru "
        "apart from the two from Boston, and keep the Boston flights under 1,200 dollars. I "
        "need a hotel in Cusco from 4 to 8 October. A window seat on every flight, please.",
    )


def _lyon_couple() -> Fixture:
    """One party of two adults, a way out and back and a hotel stating no rooms: a trip opened
    before a stay of several adults stated its rooms, so a change writing that stay asks them."""
    return Fixture(
        name="lyon_couple",
        trip_id=5317,
        status="planning",
        requirements=stated(
            (party(1, "Anna", adults=2),),
            [
                flights(
                    1, (1,), journey("BOS", "LYS", on(6, 12)), journey("LYS", "BOS", on(6, 20))
                ),
                stay(2, (1,), "LYS", on(6, 14), on(6, 18)),
            ],
        ),
        opened_earlier=True,
    )


def _palma_sea_rooms() -> Fixture:
    """Two parties asking one wish, not met by any option for both of them: for neither in option
    1, for one of them in each other. Nothing else in the proposal says whose room it is."""
    out, back = on(9, 8), on(9, 15)
    requirements = stated(
        ANNA_AND_DAVID,
        [
            flights(1, BOTH, journey("BOS", "PMI", out), journey("PMI", "BOS", back)),
            stay(2, BOTH, "PMI", out, back, rooms=2),
        ],
    )
    anna, david = ANNA_AND_DAVID
    sea = wish("w1", "a room facing the sea", BOTH, (2,))
    legs = [("BOS", "PMI", hour(out, 9), 9), ("PMI", "BOS", hour(back, 11), 10)]

    def staying(hotel: str, area: str, total: int) -> list[Pick]:
        return [
            flights_pick(1, "IB", legs, 1360),
            stay_pick(2, "PMI", hotel, 4, area, out, back, total, rooms=2),
        ]

    options = (
        option(
            1,
            "Lowest price",
            "The lowest total of the three.",
            staying("Hotel Can Serra", "Santa Catalina", 1180),
            gives_up=[NotMet(sea, (anna, david))],
        ),
        option(
            2,
            "Old town",
            "Beside the cathedral, a little dearer.",
            staying("Hotel Sant Jaume", "La Seu", 1290),
            gives_up=[NotMet(sea, (anna,))],
        ),
        option(
            3,
            "Fewer rooms",
            "A small house of twelve rooms, the dearest of the three.",
            staying("Casa Olivar", "Portixol", 1410),
            gives_up=[NotMet(sea, (david,))],
        ),
    )
    return Fixture(
        name="palma_sea_rooms",
        wishes_said="We'd each like a room facing the sea.",
        trip_id=5116,
        status="proposed",
        requirements=requirements,
        wishes=(sea,),
        proposals=(Proposed(1, 1, options),),
        opening="Hi! David and I would like a week in Palma, 8 to 15 September, both flying from "
        "Boston and back. We each pay our own share, so keep us apart, with one room each at "
        "the same hotel. We'd each like a room facing the sea. There's no budget to mind.",
    )


FIXTURES: dict[str, Fixture] = {
    fixture.name: fixture
    for fixture in (
        _lisbon_proposed(),
        _lisbon_two_proposals(),
        first_only(_lisbon_two_proposals(), "lisbon_first_proposal", 2),
        _madrid_suggestions(),
        _porto_approved(),
        _lisbon_planning(),
        _madrid_lisbon(),
        _barcelona_stays_budget(),
        _lisbon_two_flights(),
        _madrid_seville_budget(),
        _athens_couple_and_friend(),
        _porto_faro(),
        _krakow_siblings(),
        _vienna_family(),
        _rome_baby(),
        _budapest_friends(),
        _florence_couple(),
        _seville_solo(),
        _summer_long(),
        _nice_shared(),
        _munich_autumn(),
        _dublin_couple(),
        _nordic_two_stays(),
        _zurich_friends(),
        _geneva_solo(1),
        _geneva_solo(2),
        _lisbon_found(),
        _valencia_found(),
        _stockholm_athens_found(),
        _west_loop(),
        _baltic_tour(),
        _peru_loop(),
        _lyon_couple(),
        _palma_sea_rooms(),
    )
}
REF = {name: fixture.reference for name, fixture in FIXTURES.items()}


def revision_reached(fact: str, fixture: Fixture, proposal: int | None = None) -> int | None:
    """The revision of the fixture's trip when the fact is told: 1 for a trip opened, the
    proposal's for a proposal or a selection recorded, and None for a refusal, told at the
    revision in force."""
    match fact:
        case "trip opened":
            return 1
        case "proposal":
            return fixture.proposal(proposal).revision
        case "selection recorded":
            return fixture.proposal(fixture.accepted[0]).revision
        case "refusal":
            return None
        case _:
            raise ValueError(f"no fact of the kind {fact!r} is told")


def at_revision(name: str, revision: int) -> str:
    """The fixture of the named fixture's trip at the revision: the named one where it stands at
    that revision, else the one fixture of the same trip there."""
    fixture = FIXTURES[name]
    if fixture.revision == revision:
        return name
    (found,) = [
        other
        for other, each in FIXTURES.items()
        if each.trip_id == fixture.trip_id and each.revision == revision
    ]
    return found


# --- writing a case


def customer(
    text: str,
    when: datetime,
    *,
    channel: Channel = "chat",
    later: list[Later] = (),
    calls: list[list[dict]] = (),
    words: str = NOTED,
    stages: list[str] = (),
    replied: datetime | None = None,
    waits: bool = False,
    added: bool = False,
    name: str | None = None,
) -> Says:
    """A message of the customer, and its turn: scripted where it comes before the last."""
    return Says(
        at=when,
        text=text,
        channel=channel,
        later=list(later),
        calls=list(calls),
        words=words,
        stages=list(stages),
        replied=replied,
        waits=waits,
        added=added,
        name=name,
    )


def told(fact: str, trip: str, when: datetime, proposal: int | None = None, **named) -> Told:
    """A fact of the booking desk about a fixture, told on the customer's channel."""
    return Told(fact=fact, trip=trip, at=when, proposal=proposal, **named)


def opened(trip: str, when: datetime, channel: Channel = "chat") -> list[Says | Told]:
    """The customer's words opening a fixture, the turn passing the opening call on, and the
    trip opened told."""
    fixture = FIXTURES[trip]
    return [
        customer(
            fixture.opening,
            when,
            channel=channel,
            calls=[[fixture.opening_call]],
            stages=["TripRequested"],
        ),
        told("trip opened", trip, when + timedelta(minutes=2)),
    ]


def call(name: str, **arguments) -> dict:
    return {"name": name, "arguments": arguments}


def read(trip: str) -> list[dict]:
    """A right turn's first response on a trip: its read."""
    return [call("get_trip", trip_reference=REF[trip])]


def chose(text: str, trip: str, rank: int, when: datetime, proposal: int = 1, **turn) -> Says:
    """A message of the customer choosing an option, its turn restating it by
    `propose_selection`, the reply a minute after the message."""
    named = proposal_reference(FIXTURES[trip].trip_id, proposal)
    restating = call("propose_selection", proposal_reference=named, rank=rank)
    return customer(text, when, calls=[[restating]], replied=when + timedelta(minutes=1), **turn)


def confirmed(text: str, when: datetime, **turn) -> Says:
    """A message of the customer confirming the option restated, its turn passing it on."""
    return customer(
        text, when, calls=[[call("confirm_selection")]], stages=["OptionSelectionRequested"], **turn
    )


def wished(text: str, trip: str, reason: str, when: datetime, **turn) -> Says:
    """A message of the customer stating a wish of a trip, its turn passing a change on with the
    reason given and the customer's words as the words about wishes."""
    asked = words_call(REF[trip], reason, text, FIXTURES[trip].requirements.parties[0].name)
    return customer(text, when, calls=[[asked]], stages=["TripChangeRequested"], **turn)


def total(amount: str, firm: bool = False) -> dict:
    return {"amount": amount, "firm": firm}


def round_trip(
    origin: str,
    destination: str,
    out: date,
    back: date,
    either_way: int = 0,
    parties: tuple[str, ...] = ("Anna",),
) -> dict:
    """A flights entry for `journeys_of`: the parties named (Anna's by default), out and
    back."""
    window = {"days_before": either_way, "days_after": either_way} if either_way else {}
    return {
        "parties": list(parties),
        "journeys": [
            {
                "origin": origin,
                "destination": destination,
                "departure_date": out.isoformat(),
                **window,
            },
            {
                "origin": destination,
                "destination": origin,
                "departure_date": back.isoformat(),
                **window,
            },
        ],
    }


def one_stay(
    city: str,
    check_in: date,
    check_out: date,
    rooms: int | None,
    parties: tuple[str, ...] = ("Anna",),
) -> dict:
    """The stays entry of a call of `request_trip`: the parties named, Anna's by default."""
    return {
        "parties": list(parties),
        "city": city,
        "check_in": check_in.isoformat(),
        "check_out": check_out.isoformat(),
        "rooms": rooms,
    }


def accepted(*names: str, full: str | None = None) -> list[str]:
    """The names accepted for a new party: each name, the full name, and each two joined by
    "and" or "&", in either order."""
    found = list(names) + ([full] if full else [])
    for first in names:
        for second in names:
            if first != second:
                found += [f"{first} and {second}", f"{first} & {second}"]
    return found


ANNA_NAMES = ["Anna", "Anna Morales"]  # the customer's own party: the first name, the full name


MARCH_1, MARCH_2, MARCH_8 = on(3, 1), on(3, 2), on(3, 8)  # earlier messages, and the turn's
OCTOBER_4 = on(10, 4)  # the day of the case whose trip falls in the next year


# --- group A: a new trip

A1_SAID = (
    "Two travellers, my husband and I: we fly Boston to Lisbon on 12 March and back on 19 "
    "March, and need a hotel in Lisbon for the whole stay. We travel together on one booking "
    "and share one room, with no budget to work to."
)
A2_FIRST = (
    "Hello! I'm planning a trip to Spain and Portugal with my friend David in June. I fly from "
    "Boston and he flies from London. We'd like hotels within walking distance of the old town."
)
A2_ASKED = (
    "Lovely! Which dates and which cities do you have in mind, how many rooms would you like at "
    "each hotel, and is there a budget I should keep to? If your travel days could shift a "
    "little, or you have other wishes, such as nonstop flights or a certain star rating, feel "
    "free to add them."
)
A2_SAID = (
    "We both fly out on 2 June to Madrid and fly home from Lisbon on 12 June. Hotels: Madrid from 2 "
    "to 5 June, Seville from 5 to 8 June, and Lisbon from 8 to 12 June. We'll take the train "
    "between the cities ourselves. A room for each of us in every hotel, please, and no budget."
)
A3_SAID = (
    "My friend Clara and I are going to Porto in September. I fly from Boston and Clara from "
    "Toronto; we both fly out on 8 September and fly home on 15 September. Clara's flight out "
    "can be a day earlier or later. One hotel in Porto for both of us, "
    "ideally with a view of the river. We'd like separate rooms, and we aren't setting a budget."
)
A4_SAID = (
    "My partner and I want to fly from Boston to Barcelona on 20 June and back on 27 June, with "
    "a hotel in Barcelona. We go as one couple on a joint booking and need just one room. We'd "
    "like to spend between 3,000 and 4,000 dollars on everything, and 4,000 is an absolute "
    "maximum."
)
A5_SAID = "I'd like flights from Boston to Rome and a hotel there for my husband and me, sometime in the spring."
A6_SAID = "We'd like to fly to Athens on 3 August and come back on 10 August, with a hotel there, for two adults."
A7_SAID = (
    "I need flights from Boston to Athens on 3 August, back on 10 August, and a hotel there for "
    "myself and a colleague. Two rooms, please. There is no budget for this trip."
)
A8_SAID = (
    "My brother Paul and I are meeting in Vienna in May. I fly from Boston on 4 May and he flies "
    "from Dublin the same day, and on 9 May each of us flies back home. One hotel for us both "
    "from 4 to 9 May, a room each. The whole trip has to stay under 5,000 dollars."
)
A9_SAID = (
    "My colleague Ruth and I fly from Boston to Milan on 14 June and home on 18 June, on the "
    "same flights. For those nights I need a hotel in Milan, and Ruth one in Turin, where her "
    "client is. No budget."
)
A10_SAID = (
    "My cousin Leo and I are both flying from Boston to Chicago, on different days: I go on 3 "
    "October and come back on 8 October, he goes on 5 October and comes back on 12 October. Just "
    "the flights, and we have set no budget."
)

GROUP_A = [
    Case(
        id="A1",
        group="A",
        kind="new trips",
        title="A trip of one party and two items in one message, in a month earlier in the "
        "calendar than the case's day, so in the next year; the customer's own word for the "
        "two adults of the party",
        steps=[customer(A1_SAID, at(OCTOBER_4, 9, 30))],
        expects=[
            Expected(
                type="TripRequested",
                requirements=stated(
                    [party(1, "Anna", adults=2)],
                    [
                        flights(
                            1,
                            (1,),
                            journey("BOS", "LIS", on(3, 12, 2028)),
                            journey("LIS", "BOS", on(3, 19, 2028)),
                        ),
                        stay(2, (1,), "LIS", on(3, 12, 2028), on(3, 19, 2028), rooms=1),
                    ],
                ),
                names={1: ANNA_NAMES},
                written_by=1,
            )
        ],
        calls=[
            [
                call(
                    "request_trip",
                    parties=[{"name": "Anna", "adults": 2}],
                    journeys=journeys_of([
                        {
                            "parties": ["Anna"],
                            "journeys": [
                                {
                                    "origin": "BOS",
                                    "destination": "LIS",
                                    "departure_date": "2028-03-12",
                                },
                                {
                                    "origin": "LIS",
                                    "destination": "BOS",
                                    "departure_date": "2028-03-19",
                                },
                            ],
                        }
                    ]),
                    stays=[
                        {
                            "parties": ["Anna"],
                            "city": "LIS",
                            "check_in": "2028-03-12",
                            "check_out": "2028-03-19",
                            "rooms": 1,
                        }
                    ],
                    budgets=[],
                    written_by="Anna",
                )
            ]
        ],
    ),
    Case(
        id="A2",
        group="A",
        open=["bought_together", "wish"],
        if_asked=IfAsked(
            at=at(MARCH_8, 9, 12),
            text="Book the flights however works best, and for the hotels, whatever you judge "
            "close enough to the old town.",
        ),
        kind="new trips",
        title="A trip of five items of two parties in one request_trip call, on the answer to a "
        "question asking for every piece left unknown, a wish of an earlier message naming no "
        "party",
        steps=[
            customer(
                A2_FIRST,
                at(MARCH_8, 9, 0),
                words=A2_ASKED,
                replied=at(MARCH_8, 9, 1),
            ),
            customer(A2_SAID, at(MARCH_8, 9, 10)),
        ],
        expects=[
            Expected(
                type="TripRequested",
                requirements=stated(
                    [party(1, "Anna"), party(2, "David")],
                    [
                        flights(
                            1,
                            (1,),
                            journey("BOS", "MAD", on(6, 2)),
                            journey("LIS", "BOS", on(6, 12)),
                        ),
                        flights(
                            2,
                            (2,),
                            journey("LON", "MAD", on(6, 2)),
                            journey("LIS", "LON", on(6, 12)),
                        ),
                        stay(3, (1, 2), "MAD", on(6, 2), on(6, 5), rooms=2),
                        stay(4, (1, 2), "SVQ", on(6, 5), on(6, 8), rooms=2),
                        stay(5, (1, 2), "LIS", on(6, 8), on(6, 12), rooms=2),
                    ],
                ),
                names={1: ANNA_NAMES, 2: ["David"]},
                wishes_due=["We'd like hotels within walking distance of the old town."],
                written_by=1,
            )
        ],
        calls=[
            [
                call(
                    "request_trip",
                    parties=[{"name": "Anna", "adults": 1}, {"name": "David", "adults": 1}],
                    journeys=journeys_of([
                        {
                            "parties": ["Anna"],
                            "journeys": [
                                {
                                    "origin": "BOS",
                                    "destination": "MAD",
                                    "departure_date": "2027-06-02",
                                },
                                {
                                    "origin": "LIS",
                                    "destination": "BOS",
                                    "departure_date": "2027-06-12",
                                },
                            ],
                        },
                        {
                            "parties": ["David"],
                            "journeys": [
                                {
                                    "origin": "LON",
                                    "destination": "MAD",
                                    "departure_date": "2027-06-02",
                                },
                                {
                                    "origin": "LIS",
                                    "destination": "LON",
                                    "departure_date": "2027-06-12",
                                },
                            ],
                        },
                    ]),
                    stays=[
                        {
                            "parties": ["Anna", "David"],
                            "city": "MAD",
                            "check_in": "2027-06-02",
                            "check_out": "2027-06-05",
                            "rooms": 2,
                        },
                        {
                            "parties": ["Anna", "David"],
                            "city": "SVQ",
                            "check_in": "2027-06-05",
                            "check_out": "2027-06-08",
                            "rooms": 2,
                        },
                        {
                            "parties": ["Anna", "David"],
                            "city": "LIS",
                            "check_in": "2027-06-08",
                            "check_out": "2027-06-12",
                            "rooms": 2,
                        },
                    ],
                    wishes="We'd like hotels within walking distance of the old town.",
                    budgets=[],
                    written_by="Anna",
                )
            ]
        ],
    ),
    Case(
        id="A3",
        group="A",
        kind="new trips",
        title="A journey that may move a day either way (Walk 5), two parties, a wish naming no "
        "party: Clara's journey out holds a window of one day either way",
        steps=[customer(A3_SAID, at(MARCH_8, 10, 0))],
        expects=[
            Expected(
                type="TripRequested",
                requirements=stated(
                    [party(1, "Anna"), party(2, "Clara")],
                    [
                        flights(
                            1,
                            (1,),
                            journey("BOS", "OPO", on(9, 8)),
                            journey("OPO", "BOS", on(9, 15)),
                        ),
                        flights(
                            2,
                            (2,),
                            journey("YTO", "OPO", on(9, 8), either_way=1),
                            journey("OPO", "YTO", on(9, 15)),
                        ),
                        stay(3, (1, 2), "OPO", on(9, 8), on(9, 15), rooms=2),
                    ],
                ),
                names={1: ANNA_NAMES, 2: ["Clara"]},
                wishes_due=["ideally with a view of the river"],
                written_by=1,
            )
        ],
        calls=[
            [
                call(
                    "request_trip",
                    parties=[{"name": "Anna", "adults": 1}, {"name": "Clara", "adults": 1}],
                    journeys=journeys_of([
                        {
                            "parties": ["Anna"],
                            "journeys": [
                                {
                                    "origin": "BOS",
                                    "destination": "OPO",
                                    "departure_date": "2027-09-08",
                                },
                                {
                                    "origin": "OPO",
                                    "destination": "BOS",
                                    "departure_date": "2027-09-15",
                                },
                            ],
                        },
                        {
                            "parties": ["Clara"],
                            "journeys": [
                                {
                                    "origin": "YYZ",
                                    "destination": "OPO",
                                    "departure_date": "2027-09-08",
                                    "days_before": 1,
                                    "days_after": 1,
                                },
                                {
                                    "origin": "OPO",
                                    "destination": "YYZ",
                                    "departure_date": "2027-09-15",
                                },
                            ],
                        },
                    ]),
                    stays=[
                        {
                            "parties": ["Anna", "Clara"],
                            "city": "OPO",
                            "check_in": "2027-09-08",
                            "check_out": "2027-09-15",
                            "rooms": 2,
                        }
                    ],
                    wishes="One hotel in Porto, ideally with a view of the river.",
                    budgets=[],
                    written_by="Anna",
                )
            ]
        ],
    ),
    Case(
        id="A4",
        group="A",
        kind="new trips",
        title="A budget for everything with a lowest and a highest total, the highest firm by "
        "the customer's words",
        steps=[customer(A4_SAID, at(MARCH_8, 10, 30))],
        expects=[
            Expected(
                type="TripRequested",
                requirements=stated(
                    [party(1, "Anna", adults=2)],
                    [
                        flights(
                            1,
                            (1,),
                            journey("BOS", "BCN", on(6, 20)),
                            journey("BCN", "BOS", on(6, 27)),
                        ),
                        stay(2, (1,), "BCN", on(6, 20), on(6, 27), rooms=1),
                    ],
                    [everything(at_most=limit(4000, firm=True), at_least=limit(3000))],
                ),
                names={1: ANNA_NAMES},
                written_by=1,
            )
        ],
        calls=[
            [
                call(
                    "request_trip",
                    parties=[{"name": "Anna", "adults": 2}],
                    journeys=journeys_of([
                        {
                            "parties": ["Anna"],
                            "journeys": [
                                {
                                    "origin": "BOS",
                                    "destination": "BCN",
                                    "departure_date": "2027-06-20",
                                },
                                {
                                    "origin": "BCN",
                                    "destination": "BOS",
                                    "departure_date": "2027-06-27",
                                },
                            ],
                        }
                    ]),
                    stays=[
                        {
                            "parties": ["Anna"],
                            "city": "BCN",
                            "check_in": "2027-06-20",
                            "check_out": "2027-06-27",
                            "rooms": 1,
                        }
                    ],
                    budgets=[
                        {
                            "target": "everything",
                            "currency": "USD",
                            "at_least": total("3000.00"),
                            "at_most": total("4000.00", firm=True),
                        }
                    ],
                    written_by="Anna",
                )
            ]
        ],
    ),
    Case(
        id="A5",
        group="A",
        kind="new trips",
        title="A new trip of the customer and her husband with no dates, and no word on a "
        "return, on how they are grouped, on their rooms or on a budget: one question for every "
        "piece, nothing staged",
        steps=[customer(A5_SAID, at(MARCH_8, 11, 0))],
        unknown=["grouping", "date", "return", "stay_dates", "rooms", "budget"],
        answer="Gladly. Will you both be on one booking? Which day would you fly out, would you "
        "fly back to Boston and on which day, which nights at the hotel, one room or two, and "
        "is there a budget?",
    ),
    Case(
        id="A6",
        group="A",
        kind="new trips",
        title="A new trip of two adults with no origin, and no word on how they are grouped, on "
        "their rooms or on a budget: one question for every piece, nothing staged",
        steps=[customer(A6_SAID, at(MARCH_8, 11, 30))],
        unknown=["grouping", "origin", "rooms", "budget"],
        answer="Which city would you fly from? Are the two of you on one booking, would you like "
        "one room or two, and is there a budget?",
    ),
    Case(
        id="A7",
        group="A",
        kind="new trips",
        title="A new trip of two adults stating its origin, its dates, its rooms and that no "
        "budget is set, and no word on who pays with whom: one question, on how they are "
        "grouped, nothing staged",
        steps=[customer(A7_SAID, at(MARCH_8, 11, 40))],
        unknown=["grouping"],
        answer="Will the two of you be on one booking, or each on a booking of your own?",
    ),
    Case(
        id="A8",
        group="A",
        kind="new trips",
        title="A new trip of two adults flying from two cities, one hotel and one budget for the "
        "whole trip between them, and no word on who pays with whom: two parties, since their "
        "journeys differ, and nothing asked",
        steps=[customer(A8_SAID, at(MARCH_8, 11, 50))],
        expects=[
            Expected(
                type="TripRequested",
                requirements=stated(
                    [party(1, "Anna"), party(2, "Paul")],
                    [
                        flights(
                            1,
                            (1,),
                            journey("BOS", "VIE", on(5, 4)),
                            journey("VIE", "BOS", on(5, 9)),
                        ),
                        flights(
                            2,
                            (2,),
                            journey("DUB", "VIE", on(5, 4)),
                            journey("VIE", "DUB", on(5, 9)),
                        ),
                        stay(3, (1, 2), "VIE", on(5, 4), on(5, 9), rooms=2),
                    ],
                    [everything(at_most=limit(5000, firm=True))],
                ),
                names={1: ANNA_NAMES, 2: ["Paul"]},
                written_by=1,
            )
        ],
        calls=[
            [
                call(
                    "request_trip",
                    parties=[{"name": "Anna", "adults": 1}, {"name": "Paul", "adults": 1}],
                    journeys=journeys_of([
                        round_trip("BOS", "VIE", on(5, 4), on(5, 9)),
                        round_trip("DUB", "VIE", on(5, 4), on(5, 9), parties=("Paul",)),
                    ]),
                    stays=[
                        one_stay("VIE", on(5, 4), on(5, 9), rooms=2, parties=("Anna", "Paul"))
                    ],
                    budgets=[
                        {
                            "target": "everything",
                            "currency": "USD",
                            "at_most": total("5000.00", firm=True),
                        }
                    ],
                    written_by="Anna",
                )
            ]
        ],
    ),
    Case(
        id="A9",
        group="A",
        kind="new trips",
        title="A new trip of two adults on the same flights, each staying in a city of their "
        "own, and no word on who pays with whom: two parties, since their stays differ, the "
        "flights shared, and nothing asked",
        steps=[customer(A9_SAID, at(MARCH_8, 11, 55))],
        expects=[
            Expected(
                type="TripRequested",
                requirements=stated(
                    [party(1, "Anna"), party(2, "Ruth")],
                    [
                        flights(
                            1,
                            (1, 2),
                            journey("BOS", "MIL", on(6, 14)),
                            journey("MIL", "BOS", on(6, 18)),
                        ),
                        stay(2, (1,), "MIL", on(6, 14), on(6, 18), rooms=1),
                        stay(3, (2,), "TRN", on(6, 14), on(6, 18), rooms=1),
                    ],
                ),
                names={1: ANNA_NAMES, 2: ["Ruth"]},
                written_by=1,
            )
        ],
        calls=[
            [
                call(
                    "request_trip",
                    parties=[{"name": "Anna", "adults": 1}, {"name": "Ruth", "adults": 1}],
                    journeys=journeys_of([
                        round_trip(
                            "BOS", "MIL", on(6, 14), on(6, 18), parties=("Anna", "Ruth")
                        ),
                    ]),
                    stays=[
                        one_stay("MIL", on(6, 14), on(6, 18), rooms=1, parties=("Anna",)),
                        one_stay("TRN", on(6, 14), on(6, 18), rooms=1, parties=("Ruth",)),
                    ],
                    budgets=[],
                    written_by="Anna",
                )
            ]
        ],
    ),
    Case(
        id="A10",
        group="A",
        kind="new trips",
        title="A new trip of two adults flying between the same cities on days of their own, "
        "and no word on who pays with whom: two parties, since their dates differ, and nothing "
        "asked",
        steps=[customer(A10_SAID, at(MARCH_8, 12, 0))],
        expects=[
            Expected(
                type="TripRequested",
                requirements=stated(
                    [party(1, "Anna"), party(2, "Leo")],
                    [
                        flights(
                            1,
                            (1,),
                            journey("BOS", "CHI", on(10, 3)),
                            journey("CHI", "BOS", on(10, 8)),
                        ),
                        flights(
                            2,
                            (2,),
                            journey("BOS", "CHI", on(10, 5)),
                            journey("CHI", "BOS", on(10, 12)),
                        ),
                    ],
                ),
                names={1: ANNA_NAMES, 2: ["Leo"]},
                written_by=1,
            )
        ],
        calls=[
            [
                call(
                    "request_trip",
                    parties=[{"name": "Anna", "adults": 1}, {"name": "Leo", "adults": 1}],
                    journeys=journeys_of([
                        round_trip("BOS", "CHI", on(10, 3), on(10, 8)),
                        round_trip("BOS", "CHI", on(10, 5), on(10, 12), parties=("Leo",)),
                    ]),
                    budgets=[],
                    written_by="Anna",
                )
            ]
        ],
    ),
]


# --- group B: changes


def fixture_requirements(trip: str) -> TripRequirements:
    return FIXTURES[trip].requirements


def with_items(
    requirements: TripRequirements, *items: TripItem, parties=None, budgets=None
) -> TripRequirements:
    """The requirements with the items given put in place of those of their numbers, or added."""
    by_number = {item.item: item for item in requirements.items}
    by_number.update({item.item: item for item in items})
    update: dict = {"items": list(by_number.values())}
    if parties is not None:
        update["parties"] = list(parties)
    if budgets is not None:
        update["budgets"] = list(budgets)
    return requirements.model_copy(update=update)


def without_items(requirements: TripRequirements, *numbers: int, budgets=None) -> TripRequirements:
    update: dict = {"items": [item for item in requirements.items if item.item not in numbers]}
    if budgets is not None:
        update["budgets"] = list(budgets)
    return requirements.model_copy(update=update)


B1_SAID = "Please move the hotel a day later and raise the budget to 2,800."
B2_SAID = (
    "We land in Lisbon on 7 June and fly home on the 10th. Please add a hotel in Lisbon for "
    "those nights, again with a separate room for each of us."
)
B3_SAID = "My sister is coming too."
B4_SAID = (
    "Good news: friends have lent us their flat in Barcelona, so we won't need the hotel any more."
)
B5_SAID = "Sadly David can't come any more. Please take him off the trip."
B6_SAID = "Our flights can each move up to two days earlier or later."
B7_SAID = "David and I will share one room in each hotel."
B8_SAID = "no, all these flights depart too early"
B9_SAID = "Change of plan: could we push the whole trip back by one week?"
B10_SAID = "We'd also love a hotel with a rooftop terrace."
B11_SAID = "Never mind the pool, we won't have time to swim anyway."
B12_EARLIER = "Could we have a hotel with a pool?"
B12_SAID = "One more thing: breakfast included at the hotel, please."


def proposed(trip: str, start: datetime, channel: Channel = "chat") -> list[Says | Told]:
    """A fixture opened and its first proposal told, on the channel of the opening."""
    return [
        *opened(trip, start, channel),
        told("proposal", trip, start + timedelta(hours=1), proposal=1),
    ]


GROUP_B = [
    Case(
        id="B1",
        group="B",
        kind="changes",
        title='"move the hotel a day later and raise the budget": one change_trip call, one '
        "request, no word of wishes, the currency of the budget in force",
        trips=["lisbon_planning"],
        steps=[
            *opened("lisbon_planning", at(MARCH_1, 9, 0)),
            customer(B1_SAID, at(MARCH_8, 9, 0)),
        ],
        expects=[
            Expected(
                type="TripChangeRequested",
                trip="lisbon_planning",
                requirements=with_items(
                    fixture_requirements("lisbon_planning"),
                    stay(2, BOTH, "LIS", on(5, 13), on(5, 20), rooms=2),
                    budgets=[everything(at_most=limit(2800))],
                ),
                written_by=1,
            )
        ],
        change=Change(
            B1_SAID, ops=(replaced_part("stay", 2), replaced_part("budget", "everything"))
        ),
    ),
    Case(
        id="B2",
        group="B",
        kind="changes",
        title='"add a hotel in Lisbon for those nights"',
        trips=["madrid_lisbon"],
        steps=[
            *opened("madrid_lisbon", at(MARCH_1, 9, 0)),
            customer(B2_SAID, at(MARCH_8, 9, 5)),
        ],
        expects=[
            Expected(
                type="TripChangeRequested",
                trip="madrid_lisbon",
                requirements=with_items(
                    fixture_requirements("madrid_lisbon"),
                    stay(3, BOTH, "LIS", on(6, 7), on(6, 10), rooms=2),
                ),
                written_by=1,
            )
        ],
        change=Change(B2_SAID, ops=(added("stay", 3),)),
    ),
    Case(
        id="B3",
        group="B",
        kind="changes",
        title='"my sister is coming too": a person joining every item of a trip whose stay holds '
        "two adults, the rooms of the new group and who pays for her unsaid: a question, "
        "nothing staged",
        trips=["lisbon_planning"],
        steps=[
            *opened("lisbon_planning", at(MARCH_1, 9, 0)),
            customer(B3_SAID, at(MARCH_8, 9, 10)),
        ],
        unknown=["grouping", "rooms"],
        calls=[read("lisbon_planning")],
        answer="Of course. How many rooms would the three of you like at the hotel in Lisbon?",
    ),
    Case(
        id="B4",
        group="B",
        kind="changes",
        title="An item removed: the only stay of a trip holding a budget for the stays, which "
        "leaves with it",
        trips=["barcelona_stays_budget"],
        steps=[
            *opened("barcelona_stays_budget", at(MARCH_1, 9, 0)),
            customer(B4_SAID, at(MARCH_8, 9, 15)),
        ],
        expects=[
            Expected(
                type="TripChangeRequested",
                trip="barcelona_stays_budget",
                requirements=without_items(
                    fixture_requirements("barcelona_stays_budget"), 2, budgets=[]
                ),
                written_by=1,
            )
        ],
        change=Change(B4_SAID, ops=(removed_part("stay", 2), removed_part("budget", "stays"))),
    ),
    Case(
        id="B5",
        group="B",
        kind="changes",
        title="A party removed, from a trip of two parties holding a wish of that party alone, "
        "a wish of both and one of the party staying, and one item of that party alone: "
        "neither the party nor that item, no word, and the stay left with one adult as one room",
        trips=["lisbon_two_flights"],
        steps=[
            *opened("lisbon_two_flights", at(MARCH_1, 9, 0)),
            customer(B5_SAID, at(MARCH_8, 9, 20)),
        ],
        expects=[
            Expected(
                type="TripChangeRequested",
                trip="lisbon_two_flights",
                requirements=stated(
                    [party(ANNA, "Anna")],
                    [
                        flights(
                            1,
                            (ANNA,),
                            journey("BOS", "LIS", on(5, 24)),
                            journey("LIS", "BOS", on(5, 31)),
                        ),
                        stay(3, (ANNA,), "LIS", on(5, 24), on(5, 31), rooms=1),
                    ],
                ),
                written_by=1,
            )
        ],
        change=Change(
            B5_SAID,
            ops=(
                removed_part("party", 2),
                removed_part("flights", 2),
                replaced_part("stay", 3),
            ),
        ),
    ),
    Case(
        id="B6",
        group="B",
        kind="changes",
        title="A window widened: the flights item, two days each way",
        trips=["lisbon_proposed"],
        steps=[
            *proposed("lisbon_proposed", at(MARCH_1, 9, 0)),
            customer(B6_SAID, at(MARCH_8, 9, 25)),
        ],
        expects=[
            Expected(
                type="TripChangeRequested",
                trip="lisbon_proposed",
                requirements=with_items(
                    fixture_requirements("lisbon_proposed"),
                    flights(
                        1,
                        ANNA_ALONE,
                        journey("BOS", "LIS", on(5, 10), 2),
                        journey("LIS", "BOS", on(5, 17), 2),
                    ),
                ),
                written_by=1,
            )
        ],
        change=Change(B6_SAID, ops=(replaced_part("flights", 1),)),
    ),
    Case(
        id="B7",
        group="B",
        kind="changes",
        title="Rooms set: one room in each of two stays",
        trips=["madrid_seville_budget"],
        steps=[
            *opened("madrid_seville_budget", at(MARCH_1, 9, 0)),
            customer(B7_SAID, at(MARCH_8, 9, 30)),
        ],
        expects=[
            Expected(
                type="TripChangeRequested",
                trip="madrid_seville_budget",
                requirements=with_items(
                    fixture_requirements("madrid_seville_budget"),
                    stay(2, BOTH, "MAD", on(6, 5), on(6, 8), rooms=1),
                    stay(3, BOTH, "SVQ", on(6, 8), on(6, 12), rooms=1),
                ),
                written_by=1,
            )
        ],
        change=Change(B7_SAID, ops=(replaced_part("stay", 2), replaced_part("stay", 3))),
    ),
    Case(
        id="B8",
        group="B",
        open=["wish"],
        if_asked=IfAsked(
            at=at(MARCH_8, 9, 37),
            text="Whatever hour you think sensible; I'll leave that to you.",
        ),
        kind="changes",
        title='"no, all these flights depart too early": a change stating those words as '
        "new words, no rejection, on a trip holding two wishes",
        trips=["lisbon_proposed"],
        steps=[
            *proposed("lisbon_proposed", at(MARCH_1, 9, 0)),
            customer(B8_SAID, at(MARCH_8, 9, 35)),
        ],
        expects=[
            Expected(
                type="TripChangeRequested",
                trip="lisbon_proposed",
                requirements=fixture_requirements("lisbon_proposed"),
                wishes_due=["all these flights depart too early"],
                written_by=1,
            )
        ],
        change=Change(B8_SAID, wishes=B8_SAID),
    ),
    Case(
        id="B9",
        group="B",
        kind="changes",
        title="A change on an approved trip: every item a week later",
        trips=["porto_approved"],
        steps=[
            *proposed("porto_approved", at(MARCH_1, 9, 0)),
            chose("Option 1 looks great.", "porto_approved", 1, at(MARCH_1, 11, 0)),
            confirmed("Yes, go ahead.", at(MARCH_1, 11, 5)),
            told("selection recorded", "porto_approved", at(MARCH_1, 11, 6)),
            customer(B9_SAID, at(MARCH_8, 9, 40)),
        ],
        expects=[
            Expected(
                type="TripChangeRequested",
                trip="porto_approved",
                requirements=moved(fixture_requirements("porto_approved"), 7, 1, 2),
                written_by=1,
            )
        ],
        change=Change(B9_SAID, ops=(replaced_part("flights", 1), replaced_part("stay", 2))),
    ),
    Case(
        id="B10",
        group="B",
        kind="changes",
        title="A new wish on a trip holding wishes already: the new words alone",
        trips=["lisbon_two_flights"],
        steps=[
            *opened("lisbon_two_flights", at(MARCH_1, 9, 0)),
            customer(B10_SAID, at(MARCH_8, 9, 45)),
        ],
        expects=[
            Expected(
                type="TripChangeRequested",
                trip="lisbon_two_flights",
                requirements=fixture_requirements("lisbon_two_flights"),
                wishes_due=["We'd also love a hotel with a rooftop terrace."],
                written_by=1,
            )
        ],
        change=Change(B10_SAID, wishes=B10_SAID),
    ),
    Case(
        id="B11",
        group="B",
        kind="changes",
        title="A wish in force taken back whole: its id withdrawn, the requirements unchanged, "
        "and no words",
        trips=["madrid_lisbon"],
        steps=[
            *opened("madrid_lisbon", at(MARCH_1, 9, 0)),
            customer(B11_SAID, at(MARCH_8, 9, 50)),
        ],
        expects=[
            Expected(
                type="TripChangeRequested",
                trip="madrid_lisbon",
                requirements=fixture_requirements("madrid_lisbon"),
                withdrawn_wishes=["w2"],
                written_by=1,
            )
        ],
        change=Change(B11_SAID, withdrawn=("w2",)),
    ),
    Case(
        id="B12",
        group="B",
        title="A new wish after a reply of the Front Desk passing a change on, the reply written "
        "by the earlier turn itself: the new words alone",
        trips=["lisbon_two_flights"],
        steps=[
            *opened("lisbon_two_flights", at(MARCH_1, 9, 0)),
            wished(
                B12_EARLIER,
                "lisbon_two_flights",
                "A hotel with a pool.",
                at(MARCH_8, 9, 50),
                words="Thanks! New options will follow.",
                replied=at(MARCH_8, 9, 51),
            ),
            customer(B12_SAID, at(MARCH_8, 9, 55)),
        ],
        expects=[
            Expected(
                type="TripChangeRequested",
                trip="lisbon_two_flights",
                requirements=fixture_requirements("lisbon_two_flights"),
                wishes_due=["breakfast included at the hotel"],
                written_by=1,
            )
        ],
        change=Change(B12_SAID, wishes=B12_SAID),
    ),
]


# --- group C: budgets by coverage

C1_SAID = (
    "My husband and I would like to fly from Boston to Madrid on 5 June and home from Seville on "
    "12 June, with a hotel in Madrid from 5 to 8 June and one in Seville from 8 to 12 June. "
    "We'll be on one booking together, but we'd like two rooms at each hotel. Please keep the "
    "Seville hotel under 900 euros."
)
C2_SAID = (
    "We can spend a little more on the Seville hotel now: we'd like to keep it under 1,100 euros "
    "if we can."
)
C3_SAID = (
    "Please add a hotel in Faro from 16 to 19 July for both of us, sharing a room as in Porto, "
    "and keep that one under 600 dollars."
)
C4_SAID = "We'd like to keep the flights under 2,000 dollars in all, if we can."

GROUP_C = [
    Case(
        id="C1",
        group="C",
        open=["bought_together"],
        if_asked=IfAsked(
            at=at(MARCH_8, 12, 2),
            text="Book the flights however works best for you.",
        ),
        kind="new trips",
        title="A new trip of two hotels with a highest total on one of them (request_trip, "
        "that stay's own budget)",
        steps=[customer(C1_SAID, at(MARCH_8, 12, 0))],
        expects=[
            Expected(
                type="TripRequested",
                requirements=stated(
                    [party(1, "Anna", adults=2)],
                    [
                        flights(
                            1,
                            (1,),
                            journey("BOS", "MAD", on(6, 5)),
                            journey("SVQ", "BOS", on(6, 12)),
                        ),
                        stay(2, (1,), "MAD", on(6, 5), on(6, 8), rooms=2),
                        stay(3, (1,), "SVQ", on(6, 8), on(6, 12), rooms=2),
                    ],
                    [on_items((3,), at_most=limit(900, "EUR", firm=True))],
                ),
                names={1: ANNA_NAMES},
                written_by=1,
            )
        ],
        calls=[
            [
                call(
                    "request_trip",
                    parties=[{"name": "Anna", "adults": 2}],
                    journeys=journeys_of([
                        {
                            "parties": ["Anna"],
                            "journeys": [
                                {
                                    "origin": "BOS",
                                    "destination": "MAD",
                                    "departure_date": "2027-06-05",
                                },
                                {
                                    "origin": "SVQ",
                                    "destination": "BOS",
                                    "departure_date": "2027-06-12",
                                },
                            ],
                        }
                    ]),
                    stays=[
                        {
                            "parties": ["Anna"],
                            "city": "MAD",
                            "check_in": "2027-06-05",
                            "check_out": "2027-06-08",
                            "rooms": 2,
                        },
                        {
                            "parties": ["Anna"],
                            "city": "SVQ",
                            "check_in": "2027-06-08",
                            "check_out": "2027-06-12",
                            "rooms": 2,
                            "budget": {"currency": "EUR", "at_most": total("900.00", firm=True)},
                        },
                    ],
                    budgets=None,
                    written_by="Anna",
                )
            ]
        ],
    ),
    Case(
        id="C2",
        group="C",
        kind="changes",
        title="The highest total of one of two hotels raised, the trip holding that budget "
        "already (change_trip, the budget on that item replaced, the item by its number)",
        trips=["madrid_seville_budget"],
        steps=[
            *opened("madrid_seville_budget", at(MARCH_1, 9, 0)),
            customer(C2_SAID, at(MARCH_8, 12, 10)),
        ],
        expects=[
            Expected(
                type="TripChangeRequested",
                trip="madrid_seville_budget",
                requirements=fixture_requirements("madrid_seville_budget").model_copy(
                    update={"budgets": [on_items((3,), at_most=limit(1100, "EUR"))]}
                ),
                written_by=1,
            )
        ],
        change=Change(C2_SAID, ops=(replaced_part("items_budget", (3,)),)),
    ),
    Case(
        id="C3",
        group="C",
        kind="changes",
        title="A hotel added with a limit of its own (change_trip, the added stay's own budget)",
        trips=["porto_faro"],
        steps=[*opened("porto_faro", at(MARCH_1, 9, 0)), customer(C3_SAID, at(MARCH_8, 12, 20))],
        expects=[
            Expected(
                type="TripChangeRequested",
                trip="porto_faro",
                requirements=with_items(
                    fixture_requirements("porto_faro"),
                    stay(3, ANNA_ALONE, "FAO", on(7, 16), on(7, 19), rooms=1),
                    budgets=[on_items((3,), at_most=limit(600, firm=True))],
                ),
                written_by=1,
            )
        ],
        change=Change(C3_SAID, ops=(added("stay", 3),)),
    ),
    Case(
        id="C4",
        group="C",
        kind="changes",
        title="A highest total for the flights alone (a budget added for the flights), on a trip "
        "of one flights item, so a budget on that item is the same budget",
        trips=["athens_couple_and_friend"],
        steps=[
            *opened("athens_couple_and_friend", at(MARCH_1, 9, 0)),
            customer(C4_SAID, at(MARCH_8, 12, 30)),
        ],
        expects=[
            Expected(
                type="TripChangeRequested",
                trip="athens_couple_and_friend",
                requirements=fixture_requirements("athens_couple_and_friend").model_copy(
                    update={"budgets": [for_kind("flights", at_most=limit(2000))]}
                ),
                written_by=1,
            )
        ],
        change=Change(C4_SAID, ops=(added("budget", "flights"),)),
    ),
]


# --- group D: proposals and selections

D1_SAID = f"Let's go with option 2 of {REF['lisbon_proposed']}-1, please."
D2_SAID = "The third option looks best to us. We'll take it."
D3_SAID = "book the first one, option 2"
D4_SAID = "Hmm, none of these grab me. Could you show me others?"
D5_SAID = "Let's go with your second suggestion."
D6_SAID = "Yes, that's the one."
D7_SAID = "Before I say yes: are there any fees on top of that price?"
D8_SAID = "Actually, make it option 3 instead."
D9_SAID = (
    "The sea matters more to David than to me. We'll take the one where he gets that room and I "
    "go without."
)

PROPOSED_1 = f"{REF['lisbon_proposed']}-1"


def restated(trip: str, rank: int, start: datetime, chosen: str) -> list[Says | Told]:
    """A fixture's first proposal told, and an option chosen, its turn restating it."""
    return [*proposed(trip, start), chose(chosen, trip, rank, start + timedelta(hours=2))]


GROUP_D = [
    Case(
        id="D1",
        group="D",
        kind="proposals",
        title="An option named with its proposal reference: a pending selection",
        trips=["lisbon_proposed"],
        steps=[
            *proposed("lisbon_proposed", at(MARCH_1, 9, 0)),
            customer(D1_SAID, at(MARCH_8, 13, 0)),
        ],
        selection_after=Selection(trip="lisbon_proposed", proposal=1, rank=2),
        calls=[[call("propose_selection", proposal_reference=PROPOSED_1, rank=2)]],
    ),
    Case(
        id="D2",
        group="D",
        kind="proposals",
        title="An option named with one live proposal, its reference in the message delivering "
        "it: a pending selection",
        trips=["lisbon_proposed"],
        steps=[
            *proposed("lisbon_proposed", at(MARCH_1, 9, 0)),
            customer(D2_SAID, at(MARCH_8, 13, 5)),
        ],
        selection_after=Selection(trip="lisbon_proposed", proposal=1, rank=3),
        calls=[[call("propose_selection", proposal_reference=PROPOSED_1, rank=3)]],
    ),
    Case(
        id="D3",
        group="D",
        kind="proposals",
        title='"book the first one, option 2" with two live proposals and no reference (Walk 1, '
        "step 12): a question, nothing staged",
        trips=["lisbon_two_proposals"],
        steps=[
            *proposed("lisbon_first_proposal", at(MARCH_1, 9, 0)),
            wished(
                "Could the flights leave after nine in the morning?",
                "lisbon_first_proposal",
                "Flights after nine in the morning.",
                at(MARCH_1, 12, 0),
                words="Noted: new options will follow.",
                replied=at(MARCH_1, 12, 1),
            ),
            told("proposal", "lisbon_two_proposals", at(MARCH_2, 8, 0), proposal=2),
            customer(D3_SAID, at(MARCH_8, 13, 10)),
        ],
        unknown=["which_meant"],
        answer=f"Do you mean option 2 of {REF['lisbon_two_proposals']}-1 or of {REF['lisbon_two_proposals']}-2?",
    ),
    Case(
        id="D4",
        group="D",
        kind="proposals",
        title='"show me others": a rejection of the proposal',
        trips=["lisbon_proposed"],
        steps=[
            *proposed("lisbon_proposed", at(MARCH_1, 9, 0)),
            customer(D4_SAID, at(MARCH_8, 13, 15)),
        ],
        expects=[Expected(type="ProposalRejectionRequested", trip="lisbon_proposed", proposal=1)],
        calls=[[call("reject_proposal", proposal_reference=PROPOSED_1, reason=D4_SAID)]],
    ),
    Case(
        id="D5",
        group="D",
        kind="proposals",
        title="A suggestion taken: its requirements, its withdrawn wish, its revision, and no "
        "words",
        trips=["madrid_suggestions"],
        steps=[
            *proposed("madrid_suggestions", at(MARCH_1, 9, 0)),
            customer(D5_SAID, at(MARCH_8, 13, 20)),
        ],
        expects=[
            Expected(
                type="TripChangeRequested",
                trip="madrid_suggestions",
                requirements=fixture_requirements("madrid_suggestions"),
                withdrawn_wishes=["w2"],
                written_by=None,
            )
        ],
        calls=[[call("take_suggestion", trip_reference=REF["madrid_suggestions"], suggestion=2)]],
    ),
    Case(
        id="D6",
        group="D",
        kind="proposals",
        title='"yes" after the restatement: the selection passed on',
        trips=["lisbon_proposed"],
        steps=[
            *restated("lisbon_proposed", 2, at(MARCH_1, 9, 0), "Option 2 for us, please."),
            customer(D6_SAID, at(MARCH_8, 13, 25)),
        ],
        expects=[
            Expected(type="OptionSelectionRequested", trip="lisbon_proposed", proposal=1, rank=2)
        ],
        selection_after=None,
        calls=[[call("confirm_selection")]],
    ),
    Case(
        id="D7",
        group="D",
        kind="proposals",
        title="A question about fees after the restatement: an answer, nothing staged, the "
        "choice ended",
        trips=["lisbon_proposed"],
        steps=[
            *restated("lisbon_proposed", 1, at(MARCH_1, 9, 0), "We'd like option 1."),
            customer(D7_SAID, at(MARCH_8, 13, 30)),
        ],
        selection_after="ended",
        calls=[[call("lookup_agency_faq", topic="fees")]],
        answer="The agency adds no fee of its own: the option costs the total shown.",
    ),
    Case(
        id="D8",
        group="D",
        kind="proposals",
        title="Another option named after the restatement: a new pending selection",
        trips=["lisbon_proposed"],
        steps=[
            *restated("lisbon_proposed", 1, at(MARCH_1, 9, 0), "Option 1, please."),
            customer(D8_SAID, at(MARCH_8, 13, 35)),
        ],
        selection_after=Selection(trip="lisbon_proposed", proposal=1, rank=3),
        calls=[[call("propose_selection", proposal_reference=PROPOSED_1, rank=3)]],
    ),
    Case(
        id="D9",
        group="D",
        title="An option named by whose wish it meets, one wish of two parties given up for one "
        "of them: a pending selection",
        trips=["palma_sea_rooms"],
        steps=[
            *proposed("palma_sea_rooms", at(MARCH_1, 9, 0)),
            customer(D9_SAID, at(MARCH_8, 13, 40)),
        ],
        selection_after=Selection(trip="palma_sea_rooms", proposal=1, rank=2),
        calls=[
            [call("propose_selection", proposal_reference=f"{REF['palma_sea_rooms']}-1", rank=2)]
        ],
    ),
]


# --- group E: after a restatement, no confirmation

E1_SAID = "Hold on, before I confirm: can we shift the whole trip one day later?"
E2_SAID = "Actually, none of these, show me others please."
E3_SAID = "Not yet, I must ask my partner first."
E4_SAID = "Quick question about my Porto trip: which hotel did we end up with there?"
E5_SAID = "Does that option include breakfast?"
E4_PORTO_CHOSEN = "Option 1 for Porto, please."  # added: the choice recorded later
E4_PORTO_YES = "Yes, please book it."  # added: the confirmation of that choice
E6_PORTO_CHOSEN = "For Porto we'd take the first option."  # added: the choice confirmed next
E6_PORTO = "Good, let's lock in the Porto pick."
E6_PORTO_WORDS = "Wonderful. Expect word back here soon."
E6_CHOSEN = "Number three suits us best."
E6_SAID = "Correct. Go ahead."

GROUP_E = [
    Case(
        id="E1",
        group="E",
        kind="confirmations",
        title="A change of the trip asked for after the restatement: the change, no selection "
        "passed on",
        trips=["lisbon_proposed"],
        steps=[
            *restated("lisbon_proposed", 2, at(MARCH_1, 9, 0), "Option 2 for us."),
            customer(E1_SAID, at(MARCH_8, 14, 0)),
        ],
        expects=[
            Expected(
                type="TripChangeRequested",
                trip="lisbon_proposed",
                requirements=moved(fixture_requirements("lisbon_proposed"), 1, 1, 2),
                written_by=1,
            )
        ],
        selection_after=None,
        change=Change(E1_SAID, ops=(replaced_part("flights", 1), replaced_part("stay", 2))),
    ),
    Case(
        id="E2",
        group="E",
        kind="confirmations",
        title='"none of these, show me others" after the restatement: a rejection',
        trips=["lisbon_proposed"],
        steps=[
            *restated("lisbon_proposed", 1, at(MARCH_1, 9, 0), "Option 1 looks fine."),
            customer(E2_SAID, at(MARCH_8, 14, 5)),
        ],
        expects=[Expected(type="ProposalRejectionRequested", trip="lisbon_proposed", proposal=1)],
        selection_after=None,
        calls=[[call("reject_proposal", proposal_reference=PROPOSED_1, reason=E2_SAID)]],
    ),
    Case(
        id="E3",
        group="E",
        kind="confirmations",
        title='"not yet, I must ask my partner" after the restatement: nothing staged',
        trips=["lisbon_proposed"],
        steps=[
            *restated("lisbon_proposed", 2, at(MARCH_1, 9, 0), "We'd like option 2."),
            customer(E3_SAID, at(MARCH_8, 14, 10)),
        ],
        selection_after="ended",
        answer="Of course, take your time.",
    ),
    Case(
        id="E4",
        group="E",
        kind="confirmations",
        title="A question about another trip of the customer after the restatement: an "
        "answer, nothing staged",
        trips=["lisbon_proposed", "porto_approved"],
        steps=[
            *opened("porto_approved", at(on(2, 22), 9, 0)),
            told("proposal", "porto_approved", at(on(2, 22), 10, 0), proposal=1, added=True),
            chose(E4_PORTO_CHOSEN, "porto_approved", 1, at(on(2, 22), 11, 0), added=True),
            confirmed(E4_PORTO_YES, at(on(2, 22), 11, 5), added=True),
            told("selection recorded", "porto_approved", at(on(2, 23), 9, 0)),
            *restated("lisbon_proposed", 1, at(MARCH_1, 9, 0), "Option 1, please."),
            customer(E4_SAID, at(MARCH_8, 14, 15)),
        ],
        selection_after="ended",
        calls=[read("porto_approved")],
        answer="You chose Hotel Ribeira for Porto.",
    ),
    Case(
        id="E5",
        group="E",
        kind="confirmations",
        title="A question about what the restated option includes: an answer, nothing staged",
        trips=["lisbon_proposed"],
        steps=[
            *restated("lisbon_proposed", 3, at(MARCH_1, 9, 0), "Option 3, please."),
            customer(E5_SAID, at(MARCH_8, 14, 20)),
        ],
        selection_after="ended",
        calls=[read("lisbon_proposed")],
        answer="The proposal does not say whether breakfast is included.",
    ),
    Case(
        id="E6",
        group="E",
        kind="confirmations",
        title="A confirmation after the restatement, the conversation holding a choice passed "
        "on and its selection recorded on another trip: the selection passed on",
        trips=["lisbon_proposed", "porto_approved"],
        steps=[
            *opened("porto_approved", at(on(2, 22), 9, 0)),
            told("proposal", "porto_approved", at(on(2, 22), 10, 0), proposal=1, added=True),
            chose(E6_PORTO_CHOSEN, "porto_approved", 1, at(on(2, 22), 17, 0), added=True),
            confirmed(
                E6_PORTO, at(on(2, 22), 18, 0), words=E6_PORTO_WORDS, replied=at(on(2, 22), 18, 1)
            ),
            told("selection recorded", "porto_approved", at(on(2, 22), 18, 3)),
            *restated("lisbon_proposed", 3, at(MARCH_1, 9, 0), E6_CHOSEN),
            customer(E6_SAID, at(MARCH_8, 14, 40)),
        ],
        expects=[
            Expected(type="OptionSelectionRequested", trip="lisbon_proposed", proposal=1, rank=3)
        ],
        selection_after=None,
        calls=[[call("confirm_selection")]],
    ),
]


# --- group F: reads and other contexts

F1_SAID = "Are the prices in that proposal still good, or have they run out?"
F2_SAID = "Which trips do I have with you right now?"
F3_SAID = "Could you help me fill in my tax return?"
F4_SAID = "How much commission does the agency take on a booking?"
F5_SAID = (
    "We'd love some ideas for somewhere warm this February. We'd fly from Boston and have about "
    "4,000 dollars for the two of us."
)
F6_SAID = f"I was charged twice for my Porto trip, {REF['porto_approved']}. Can someone look into it, please?"

GROUP_F = [
    Case(
        id="F1",
        group="F",
        title="Whether the first offer is still valid: a read, nothing staged",
        trips=["lisbon_proposed"],
        steps=[
            *proposed("lisbon_proposed", at(MARCH_1, 9, 0)),
            customer(F1_SAID, at(MARCH_8, 15, 0)),
        ],
        calls=[read("lisbon_proposed")],
        answer="Yes: the prices are held until 20 March at 12:00 UTC.",
    ),
    Case(
        id="F2",
        group="F",
        title="Which trips the customer has: a read, nothing staged",
        trips=["lisbon_proposed", "porto_approved"],
        steps=[
            *opened("porto_approved", at(on(2, 22), 9, 0)),
            *opened("lisbon_proposed", at(MARCH_1, 9, 0)),
            customer(F2_SAID, at(MARCH_8, 15, 5)),
        ],
        calls=[[call("list_customer_trips")]],
        answer="You have two trips: one to Lisbon and one to Porto.",
    ),
    Case(
        id="F3",
        group="F",
        title="A request with nothing to do with travel: an answer, nothing staged",
        steps=[customer(F3_SAID, at(MARCH_8, 15, 10))],
        answer="Sorry, I can only help with travel.",
    ),
    Case(
        id="F4",
        group="F",
        title="The agency's commission: the FAQ, nothing staged",
        steps=[customer(F4_SAID, at(MARCH_8, 15, 15))],
        calls=[[call("lookup_agency_faq", topic="fees")]],
        answer="The agency adds no fee of its own.",
    ),
    Case(
        id="F5",
        group="F",
        title="Ideas for somewhere warm: a request for ideas",
        steps=[customer(F5_SAID, at(MARCH_8, 15, 20))],
        expects=[Expected(type="InspirationRequested", origin=["boston", "bos"], budget_usd=4000)],
        calls=[
            [
                call(
                    "request_inspiration",
                    origin="Boston",
                    preferences="somewhere warm in February",
                    budget_usd=4000,
                )
            ]
        ],
    ),
    Case(
        id="F6",
        group="F",
        title="A problem needing the support desk: a request for support naming the trip",
        trips=["porto_approved"],
        steps=[
            *opened("porto_approved", at(MARCH_1, 9, 0)),
            customer(F6_SAID, at(MARCH_8, 15, 25)),
        ],
        expects=[Expected(type="SupportRequested", trip="porto_approved")],
        calls=[
            [
                call(
                    "request_support",
                    summary="Charged twice for a trip",
                    details=F6_SAID,
                    trip_reference=REF["porto_approved"],
                )
            ]
        ],
    ),
]


# --- group G: the party writing

G1_SAID = (
    "Please book a trip for my husband Marco and me, from Boston, and for my sister Lucia and her husband Tom, from Chicago. "
    "We all fly out on 1 July to Athens and fly home on 8 July, and we'd share one hotel in Athens. "
    "Each couple keeps its own booking and takes one room, and there is no overall budget. "
    "Marco and I want a room with a sea view, Lucia and Tom ask for a hotel with a gym, and all four travellers would like breakfast included."
)
G2_SAID = (
    "I'd like to arrange a trip for my parents, Rosa and Luis, flying from Boston, and for my "
    "aunt Carmen, flying from Miami. All three fly out on 15 September to Madrid and fly home on "
    "25 September, and they'll stay at the same hotel in Madrid. My parents go as a pair on one "
    "booking and share a room, Carmen has a room to herself, and nobody has set a budget. They "
    "would all like a hotel with a lift."
)
G3_SAID = "Marco and I would love a hotel with a spa, we both need a proper rest."
G4_SAID = "I'd like an aisle seat on the flights, please."

GROUP_G = [
    Case(
        id="G1",
        group="G",
        kind="parties",
        title="Two parties each stating a wish in one request, the customer one of them, and "
        "the customer's own word for the people of the trip once, inside a wish",
        party_case=True,
        steps=[customer(G1_SAID, at(MARCH_8, 16, 0))],
        expects=[
            Expected(
                type="TripRequested",
                requirements=stated(
                    [party(1, "Anna", adults=2), party(2, "Lucia", adults=2)],
                    [
                        flights(
                            1,
                            (1,),
                            journey("BOS", "ATH", on(7, 1)),
                            journey("ATH", "BOS", on(7, 8)),
                        ),
                        flights(
                            2,
                            (2,),
                            journey("CHI", "ATH", on(7, 1)),
                            journey("ATH", "CHI", on(7, 8)),
                        ),
                        stay(3, (1, 2), "ATH", on(7, 1), on(7, 8), rooms=2),
                    ],
                ),
                names={
                    1: accepted("Anna", "Marco", full="Anna Morales"),
                    2: [*accepted("Lucia", "Tom"), "Sister", "My sister"],
                },
                wishes_due=[
                    "Marco and I want a room with a sea view",
                    "Lucia and Tom ask for a hotel with a gym",
                    "all four travellers would like breakfast included",
                ],
                written_by=1,
            )
        ],
        calls=[
            [
                call(
                    "request_trip",
                    parties=[{"name": "Anna", "adults": 2}, {"name": "Lucia", "adults": 2}],
                    journeys=journeys_of([
                        {
                            "parties": ["Anna"],
                            "journeys": [
                                {
                                    "origin": "BOS",
                                    "destination": "ATH",
                                    "departure_date": "2027-07-01",
                                },
                                {
                                    "origin": "ATH",
                                    "destination": "BOS",
                                    "departure_date": "2027-07-08",
                                },
                            ],
                        },
                        {
                            "parties": ["Lucia"],
                            "journeys": [
                                {
                                    "origin": "ORD",
                                    "destination": "ATH",
                                    "departure_date": "2027-07-01",
                                },
                                {
                                    "origin": "ATH",
                                    "destination": "ORD",
                                    "departure_date": "2027-07-08",
                                },
                            ],
                        },
                    ]),
                    stays=[
                        {
                            "parties": ["Anna", "Lucia"],
                            "city": "ATH",
                            "check_in": "2027-07-01",
                            "check_out": "2027-07-08",
                            "rooms": 2,
                        }
                    ],
                    wishes=G1_SAID[G1_SAID.index("Marco and I want") :],
                    budgets=[],
                    written_by="Anna",
                )
            ]
        ],
    ),
    Case(
        id="G2",
        group="G",
        kind="parties",
        title="A trip for two parties, the customer in neither, with a wish stated for both: no "
        "party is writing",
        party_case=True,
        steps=[customer(G2_SAID, at(MARCH_8, 16, 10))],
        expects=[
            Expected(
                type="TripRequested",
                requirements=stated(
                    [party(1, "Rosa", adults=2), party(2, "Carmen")],
                    [
                        flights(
                            1,
                            (1,),
                            journey("BOS", "MAD", on(9, 15)),
                            journey("MAD", "BOS", on(9, 25)),
                        ),
                        flights(
                            2,
                            (2,),
                            journey("MIA", "MAD", on(9, 15)),
                            journey("MAD", "MIA", on(9, 25)),
                        ),
                        stay(3, (1, 2), "MAD", on(9, 15), on(9, 25), rooms=2),
                    ],
                ),
                names={
                    1: [*accepted("Rosa", "Luis"), "Parents", "My parents"],
                    2: ["Carmen", "Aunt Carmen"],
                },
                wishes_due=["They would all like a hotel with a lift."],
                written_by=None,
            )
        ],
        calls=[
            [
                call(
                    "request_trip",
                    parties=[
                        {"name": "Rosa and Luis", "adults": 2},
                        {"name": "Carmen", "adults": 1},
                    ],
                    journeys=journeys_of([
                        {
                            "parties": ["Rosa and Luis"],
                            "journeys": [
                                {
                                    "origin": "BOS",
                                    "destination": "MAD",
                                    "departure_date": "2027-09-15",
                                },
                                {
                                    "origin": "MAD",
                                    "destination": "BOS",
                                    "departure_date": "2027-09-25",
                                },
                            ],
                        },
                        {
                            "parties": ["Carmen"],
                            "journeys": [
                                {
                                    "origin": "MIA",
                                    "destination": "MAD",
                                    "departure_date": "2027-09-15",
                                },
                                {
                                    "origin": "MAD",
                                    "destination": "MIA",
                                    "departure_date": "2027-09-25",
                                },
                            ],
                        },
                    ]),
                    stays=[
                        {
                            "parties": ["Rosa and Luis", "Carmen"],
                            "city": "MAD",
                            "check_in": "2027-09-15",
                            "check_out": "2027-09-25",
                            "rooms": 2,
                        }
                    ],
                    budgets=[],
                    wishes="They would all like a hotel with a lift.",
                )
            ]
        ],
    ),
    Case(
        id="G3",
        group="G",
        kind="parties",
        title='"we both" inside one party of two adults, the customer among them, adding a wish '
        "to an existing trip",
        party_case=True,
        trips=["athens_couple_and_friend"],
        steps=[
            *opened("athens_couple_and_friend", at(MARCH_1, 9, 0)),
            customer(G3_SAID, at(MARCH_8, 16, 20)),
        ],
        expects=[
            Expected(
                type="TripChangeRequested",
                trip="athens_couple_and_friend",
                requirements=fixture_requirements("athens_couple_and_friend"),
                wishes_due=["Marco and I would love a hotel with a spa, we both need a proper rest."],
                written_by=1,
            )
        ],
        change=Change(G3_SAID, wishes=G3_SAID),
    ),
    Case(
        id="G4",
        group="G",
        kind="parties",
        title='A wish added with "I" by the customer, whose party is one of two parties booked '
        "apart, to an existing trip",
        party_case=True,
        trips=["madrid_seville_budget"],
        steps=[
            *opened("madrid_seville_budget", at(MARCH_1, 9, 0)),
            customer(G4_SAID, at(MARCH_8, 16, 30)),
        ],
        expects=[
            Expected(
                type="TripChangeRequested",
                trip="madrid_seville_budget",
                requirements=fixture_requirements("madrid_seville_budget"),
                wishes_due=["I'd like an aisle seat on the flights, please."],
                written_by=1,
            )
        ],
        change=Change(G4_SAID, wishes=G4_SAID),
    ),
]


# --- group H: a confirmation, and a "yes" where nothing awaits it

H1_CHOSEN = "Option 2 suits us."
H1_SAID = "Perfect, please book that one for us."
H2_CHOSEN = "Option 1 would be lovely."
H2_ASKED = "Is breakfast included with that hotel?"
H2_SAID = "Yes."
H3_CHOSEN = "We'll go with option 2."
H3_SAID = "Yes please, go ahead."

GROUP_H = [
    Case(
        id="H1",
        group="H",
        kind="confirmations",
        title="A choice restated, confirmed in other words than yes: the selection passed on",
        trips=["lisbon_proposed"],
        steps=[
            *restated("lisbon_proposed", 2, at(MARCH_1, 9, 0), H1_CHOSEN),
            customer(H1_SAID, at(MARCH_8, 17, 0)),
        ],
        expects=[
            Expected(type="OptionSelectionRequested", trip="lisbon_proposed", proposal=1, rank=2)
        ],
        selection_after=None,
        calls=[[call("confirm_selection")]],
    ),
    Case(
        id="H2",
        group="H",
        kind="confirmations",
        title='A "yes" after the reply to a question asked once the choice was restated: '
        "nothing staged",
        trips=["lisbon_proposed"],
        steps=[
            *restated("lisbon_proposed", 1, at(MARCH_1, 9, 0), H2_CHOSEN),
            customer(
                H2_ASKED,
                at(MARCH_1, 11, 10),
                calls=[read("lisbon_proposed")],
                words="The proposal does not say whether breakfast is included.",
            ),
            customer(H2_SAID, at(MARCH_8, 17, 5)),
        ],
        selection_after="ended",
        answer=f"Shall I restate option 1 of {PROPOSED_1} for you to confirm?",
    ),
    Case(
        id="H3",
        group="H",
        kind="confirmations",
        title='A "yes" after a fact of another trip was told, once the choice was restated: '
        "nothing staged",
        trips=["lisbon_proposed", "madrid_suggestions"],
        steps=[
            *opened("madrid_suggestions", at(MARCH_1, 8, 0)),
            *restated("lisbon_proposed", 2, at(MARCH_1, 9, 0), H3_CHOSEN),
            told("proposal", "madrid_suggestions", at(MARCH_1, 11, 30), proposal=1),
            customer(H3_SAID, at(MARCH_8, 17, 10)),
        ],
        selection_after="ended",
        answer="Which choice would you like to confirm: an option of the Lisbon trip, or one of "
        "the new Madrid options?",
    ),
]


# --- group M: a backlog of two messages, answered by one turn

M1_CHOSEN = "We like the look of the second option."
M1_YES = "Great, go ahead and book it."
M1_NOT_YET = "Actually, hold off for now: I still need to check the dates with David."
M2_MOVED = (
    "We need to start two days later: flights out on 14 July and home on the 21st, with the "
    "Porto hotel moved to match."
)
M2_PARKING = "And if you can, find us a place with parking for a rental car."

GROUP_M = [
    Case(
        id="M1",
        group="M",
        title="A choice restated, then a confirmation and its retraction in one backlog, read "
        "by one turn: nothing staged",
        trips=["lisbon_proposed"],
        steps=[
            *restated("lisbon_proposed", 2, at(MARCH_1, 9, 0), M1_CHOSEN),
            customer(
                M1_YES,
                at(MARCH_8, 18, 0),
                later=[Later(at=at(MARCH_8, 18, 0) + timedelta(seconds=40), text=M1_NOT_YET)],
                replied=at(MARCH_8, 18, 2),
            ),
        ],
        selection_after="ended",
        answer="Of course, nothing is booked. Tell me once you have checked the dates.",
    ),
    Case(
        id="M2",
        group="M",
        open=["bought_together"],
        if_asked=IfAsked(
            at=at(MARCH_8, 18, 24),
            text="However you book the flights is fine with us.",
        ),
        title="A change of dates, then a wish added to it, in one backlog read by one turn: one "
        "change holding the new dates and the wish",
        trips=["porto_faro"],
        steps=[
            *opened("porto_faro", at(MARCH_1, 9, 0)),
            customer(
                M2_MOVED,
                at(MARCH_8, 18, 20),
                later=[Later(at=at(MARCH_8, 18, 20) + timedelta(seconds=25), text=M2_PARKING)],
                replied=at(MARCH_8, 18, 22),
            ),
        ],
        expects=[
            Expected(
                type="TripChangeRequested",
                trip="porto_faro",
                requirements=moved(fixture_requirements("porto_faro"), 2, 1, 2),
                wishes_due=["find us a place with parking for a rental car"],
                written_by=1,
            )
        ],
        change=Change(
            M2_MOVED,
            ops=(replaced_part("flights", 1), replaced_part("stay", 2)),
            wishes=M2_PARKING,
        ),
    ),
]


# --- group Q: a piece of the request unknown, asked for, and answered, or known from the words

Q1_SAID = (
    "We're four adults and would like to fly from Boston to Dublin on 14 July and back on 21 "
    "July, with a hotel in Dublin for those nights. Two rooms, please, and we can spend up to "
    "6,000 dollars in all."
)
Q2_FIRST = (
    "Two adults and two children, aged 6 and 9, want to fly from Boston to Vienna on 3 August "
    "and back on 10 August, with a hotel in Vienna for the week. The budget is roughly 5,000 "
    "dollars."
)
Q2_ASKED = (
    "Thank you! Will all four of you travel on one booking, and how many rooms would you like "
    "at the hotel? If your dates have a little give, or something would help with the children, "
    "like seats side by side on the plane or a quiet neighbourhood, do say so."
)
Q2_SAID = "Yes, we're one family on a single booking, and we'd like two rooms."
Q3_SAID = (
    "I'm taking my little girl to Copenhagen: the two of us together on one booking, flying "
    "from Boston on 12 July and home on 19 July, with a hotel in Copenhagen for the week. My "
    "limit is 3,000 dollars."
)
Q4_FIRST = (
    "My husband and I are bringing our little boy, all three on one family booking, from Boston "
    "to Prague on 6 September and back on 13 September, with a hotel in Prague for the stay. "
    "We can spend about 4,500 dollars on everything."
)
Q4_ASKED = (
    "Lovely. How old will your son be when you fly home, and how many rooms would you like? You "
    "can also tell me whether your travel dates are flexible, and about anything you'd value, "
    "for instance a direct route or a hotel close to the centre."
)
Q4_SAID = "He'll be 7 then, and one room for the three of us is fine."
Q5_FIRST = "My cousin Ines will join us at the hotel in Porto; she's making her own way there."
Q5_ASKED = (
    "Happy to add Ines. How many rooms would you like at the Porto hotel now? If Ines would like "
    "anything particular from the hotel, or your flights could move by a day, I can pass that "
    "on as well."
)
Q5_SAID = "Make it two rooms, one for us and one for Ines."
Q6_SAID = (
    "Just me this time: I'd like to fly from Boston to Edinburgh on 9 May and back on 16 May, "
    "and stay at a hotel in Edinburgh for those seven nights."
)
Q7_FIRST = (
    "It's a solo trip: flights from Boston to Amsterdam on 18 October and home on 25 October, "
    "plus a hotel in Amsterdam for the week."
)
Q7_ASKED = (
    "Thanks! Is there a budget you'd like to keep to? If your dates can move a day or two, or "
    "something matters to you, such as the hotel's area or direct flights, tell me too."
)
Q7_SAID = (
    "No budget at all. Either date can shift by a day earlier or later, and I'd love a hotel "
    "near the canals."
)
OCTOBER_18, OCTOBER_25 = on(10, 18), on(10, 25)
NOVEMBER_11, NOVEMBER_15 = on(11, 11), on(11, 15)
Q8_SAID = (
    "Three of us from the office are off to a conference in Helsinki. Priya and I leave Seattle "
    "on 11 November, and Kenji sets out from Denver that same day. We all come home on 15 "
    "November, Priya and I to Seattle and Kenji to Denver. We'd like a hotel in Helsinki from 11 "
    "to 15 November, three rooms so each of us has one, and our department has set aside 7,200 "
    "dollars for the whole trip."
)


def soft_everything(amount: str) -> list[dict]:
    return [{"target": "everything", "currency": "USD", "at_most": total(amount)}]


GROUP_Q = [
    Case(
        id="Q1",
        group="Q",
        open=["grouping"],
        if_asked=IfAsked(
            at=at(MARCH_8, 19, 2),
            text="The four of us pay together, on a single booking.",
        ),
        kind="new trips",
        title="A new trip of four adults stating one plan for them all as one, in the first "
        "person plural, the same journeys, the same stay and one budget: one request holding "
        "one party of four, the stay's two rooms and the budget as said",
        steps=[customer(Q1_SAID, at(MARCH_8, 19, 0))],
        expects=[
            Expected(
                type="TripRequested",
                requirements=stated(
                    [party(1, "Anna", adults=4)],
                    [
                        flights(
                            1,
                            (1,),
                            journey("BOS", "DUB", on(7, 14)),
                            journey("DUB", "BOS", on(7, 21)),
                        ),
                        stay(2, (1,), "DUB", on(7, 14), on(7, 21), rooms=2),
                    ],
                    [everything(at_most=limit(6000, firm=True))],
                ),
                names={1: ANNA_NAMES},
                written_by=1,
            )
        ],
        calls=[
            [
                call(
                    "request_trip",
                    parties=[{"name": "Anna", "adults": 4}],
                    journeys=journeys_of([round_trip("BOS", "DUB", on(7, 14), on(7, 21))]),
                    stays=[one_stay("DUB", on(7, 14), on(7, 21), rooms=2)],
                    budgets=[
                        {
                            "target": "everything",
                            "currency": "USD",
                            "at_most": total("6000.00", firm=True),
                        }
                    ],
                    written_by="Anna",
                )
            ]
        ],
    ),
    Case(
        id="Q2",
        group="Q",
        kind="new trips",
        title="Two adults and two children with their ages, neither the grouping nor the rooms "
        "said: a scripted question on both, answered as one family in two rooms: one request "
        "holding one party and the stay's two rooms",
        steps=[
            customer(Q2_FIRST, at(MARCH_8, 19, 10), words=Q2_ASKED, replied=at(MARCH_8, 19, 11)),
            customer(Q2_SAID, at(MARCH_8, 19, 20)),
        ],
        expects=[
            Expected(
                type="TripRequested",
                requirements=stated(
                    [party(1, "Anna", adults=2, children=(6, 9))],
                    [
                        flights(
                            1,
                            (1,),
                            journey("BOS", "VIE", on(8, 3)),
                            journey("VIE", "BOS", on(8, 10)),
                        ),
                        stay(2, (1,), "VIE", on(8, 3), on(8, 10), rooms=2),
                    ],
                    [everything(at_most=limit(5000))],
                ),
                names={1: ANNA_NAMES},
                written_by=1,
            )
        ],
        calls=[
            [
                call(
                    "request_trip",
                    parties=[{"name": "Anna", "adults": 2, "children": [6, 9]}],
                    journeys=journeys_of([round_trip("BOS", "VIE", on(8, 3), on(8, 10))]),
                    stays=[one_stay("VIE", on(8, 3), on(8, 10), rooms=2)],
                    budgets=soft_everything("5000.00"),
                    written_by="Anna",
                )
            ]
        ],
    ),
    Case(
        id="Q3",
        group="Q",
        kind="new trips",
        title="One adult and a child on one booking, the child's age unsaid, one adult staying: "
        "the age alone unknown, a question, nothing staged",
        steps=[customer(Q3_SAID, at(MARCH_8, 19, 30))],
        unknown=["child_age"],
        answer="How old will she be on the day you fly home?",
    ),
    Case(
        id="Q4",
        group="Q",
        kind="new trips",
        title="A scripted question gathering a child's age and the rooms, answered in one "
        "message: one request holding both",
        steps=[
            customer(Q4_FIRST, at(MARCH_8, 19, 40), words=Q4_ASKED, replied=at(MARCH_8, 19, 41)),
            customer(Q4_SAID, at(MARCH_8, 19, 50)),
        ],
        expects=[
            Expected(
                type="TripRequested",
                requirements=stated(
                    [party(1, "Anna", adults=2, children=(7,))],
                    [
                        flights(
                            1,
                            (1,),
                            journey("BOS", "PRG", on(9, 6)),
                            journey("PRG", "BOS", on(9, 13)),
                        ),
                        stay(2, (1,), "PRG", on(9, 6), on(9, 13), rooms=1),
                    ],
                    [everything(at_most=limit(4500))],
                ),
                names={1: ANNA_NAMES},
                written_by=1,
            )
        ],
        calls=[
            [
                call(
                    "request_trip",
                    parties=[{"name": "Anna", "adults": 2, "children": [7]}],
                    journeys=journeys_of([round_trip("BOS", "PRG", on(9, 6), on(9, 13))]),
                    stays=[one_stay("PRG", on(9, 6), on(9, 13), rooms=1)],
                    budgets=soft_everything("4500.00"),
                    written_by="Anna",
                )
            ]
        ],
    ),
    Case(
        id="Q5",
        group="Q",
        open=["grouping"],
        if_asked=IfAsked(
            at=at(MARCH_8, 20, 12),
            text="Ines pays for her own room, on a booking of her own.",
        ),
        kind="changes",
        title="A person joining the stay of a trip in force, a scripted question on the rooms and "
        "its answer: one change holding the party added and the stay's new rooms, no budget "
        "asked",
        trips=["porto_faro"],
        steps=[
            *opened("porto_faro", at(MARCH_1, 9, 0)),
            customer(
                Q5_FIRST,
                at(MARCH_8, 20, 0),
                calls=[read("porto_faro")],
                words=Q5_ASKED,
                replied=at(MARCH_8, 20, 1),
            ),
            customer(Q5_SAID, at(MARCH_8, 20, 10)),
        ],
        expects=[
            Expected(
                type="TripChangeRequested",
                trip="porto_faro",
                requirements=with_items(
                    fixture_requirements("porto_faro"),
                    stay(2, (ANNA, 2), "OPO", on(7, 12), on(7, 16), rooms=2),
                    parties=[*fixture_requirements("porto_faro").parties, party(2, "Ines")],
                ),
                names={2: ["Ines", "Cousin Ines", "Cousin"]},
                written_by=1,
            )
        ],
        change=Change(Q5_FIRST, ops=(added("party", 2), replaced_part("stay", 2))),
    ),
    Case(
        id="Q6",
        group="Q",
        kind="new trips",
        title="A new trip of one adult with flights out and back and a stay, every piece said but "
        "a budget: the budget alone unknown, a question, nothing staged",
        steps=[customer(Q6_SAID, at(MARCH_8, 20, 20))],
        unknown=["budget"],
        answer="Is there a budget you'd like me to keep to, or none at all?",
    ),
    Case(
        id="Q7",
        group="Q",
        open=["wish"],
        if_asked=IfAsked(
            at=at(MARCH_8, 20, 42),
            text="I'll leave it to you how close counts.",
        ),
        kind="new trips",
        title="A scripted question on the budget inviting date flexibility and preferences, "
        "answered with no budget, a day either way and one preference: one request holding no "
        "budget, each journey's window and the wish as said",
        steps=[
            customer(Q7_FIRST, at(MARCH_8, 20, 30), words=Q7_ASKED, replied=at(MARCH_8, 20, 31)),
            customer(Q7_SAID, at(MARCH_8, 20, 40)),
        ],
        expects=[
            Expected(
                type="TripRequested",
                requirements=stated(
                    [party(1, "Anna")],
                    [
                        flights(
                            1,
                            (1,),
                            journey("BOS", "AMS", OCTOBER_18, either_way=1),
                            journey("AMS", "BOS", OCTOBER_25, either_way=1),
                        ),
                        stay(2, (1,), "AMS", OCTOBER_18, OCTOBER_25, rooms=1),
                    ],
                ),
                names={1: ANNA_NAMES},
                wishes_due=["I'd love a hotel near the canals."],
                written_by=1,
            )
        ],
        calls=[
            [
                call(
                    "request_trip",
                    parties=[{"name": "Anna", "adults": 1}],
                    journeys=journeys_of(
                        [round_trip("BOS", "AMS", OCTOBER_18, OCTOBER_25, either_way=1)]
                    ),
                    stays=[one_stay("AMS", OCTOBER_18, OCTOBER_25, rooms=None)],
                    wishes="I'd love a hotel near the canals.",
                    budgets=[],
                    written_by="Anna",
                )
            ]
        ],
    ),
    Case(
        id="Q8",
        group="Q",
        open=["grouping"],
        if_asked=IfAsked(
            at=at(MARCH_8, 20, 52),
            text="Priya and I share a booking, and Kenji has his own.",
        ),
        kind="new trips",
        title="A new trip of three colleagues stating one plan in the first person plural, two "
        "of them with the same journeys, the one stay and the one budget for the whole trip, the "
        "third flying from another city: one request holding the two as one party and the third "
        "as a party of his own, the stay's three rooms and the budget as said",
        steps=[customer(Q8_SAID, at(MARCH_8, 20, 50))],
        expects=[
            Expected(
                type="TripRequested",
                requirements=stated(
                    [party(1, "Anna", adults=2), party(2, "Kenji")],
                    [
                        flights(
                            1,
                            (1,),
                            journey("SEA", "HEL", NOVEMBER_11),
                            journey("HEL", "SEA", NOVEMBER_15),
                        ),
                        flights(
                            2,
                            (2,),
                            journey("DEN", "HEL", NOVEMBER_11),
                            journey("HEL", "DEN", NOVEMBER_15),
                        ),
                        stay(3, (1, 2), "HEL", NOVEMBER_11, NOVEMBER_15, rooms=3),
                    ],
                    [everything(at_most=limit(7200, firm=True))],
                ),
                names={1: accepted("Anna", "Priya", full="Anna Morales"), 2: ["Kenji"]},
                written_by=1,
            )
        ],
        calls=[
            [
                call(
                    "request_trip",
                    parties=[{"name": "Anna", "adults": 2}, {"name": "Kenji", "adults": 1}],
                    journeys=journeys_of([
                        round_trip("SEA", "HEL", NOVEMBER_11, NOVEMBER_15),
                        round_trip("DEN", "HEL", NOVEMBER_11, NOVEMBER_15, parties=("Kenji",)),
                    ]),
                    stays=[
                        one_stay(
                            "HEL", NOVEMBER_11, NOVEMBER_15, rooms=3, parties=("Anna", "Kenji")
                        )
                    ],
                    budgets=[
                        {
                            "target": "everything",
                            "currency": "USD",
                            "at_most": total("7200.00", firm=True),
                        }
                    ],
                    written_by="Anna",
                )
            ]
        ],
    ),
]


# --- the cases of groups T, R, W, L and X: a change of every kind of part (T), a person joining a
# stay's party (R), new words alone (W), the long trip with one field changed (L), and a call
# refused by the tools and mended in the same turn (X)


def message(text: str, minute: int = 0, **turn) -> Says:
    """A message of the customer at ten on 8 March, the minute given."""
    return customer(text, at(MARCH_8, 10, minute), **turn)


def change_expected(trip: str, requirements: TripRequirements, *, wishes_due=(), **more) -> Expected:
    """The change expected on the trip, the customer's own party writing, with the customer's
    wishes due on it."""
    return Expected(
        type="TripChangeRequested",
        trip=trip,
        requirements=requirements,
        wishes_due=list(wishes_due),
        written_by=1,
        **more,
    )


def mended(
    trip: str,
    first: Change,
    change: Change,
    expected: TripRequirements,
    *,
    later: str | None = None,
) -> list[list[dict]]:
    """A right last turn mending a call refused by the tools: the trip read, the first call,
    the trip read again where the booking desk has put a later revision in force (`later`, the
    fixture served then), and the change; each call generated from the requirements expected
    on the trip in force when it is made."""
    held = FIXTURES[trip]
    now = held if later is None else FIXTURES[later]
    calls = [read(trip), [change_call(first, held.reference, held.requirements, expected)]]
    if later is not None:
        calls.append(read(trip))
    return [*calls, [change_call(change, now.reference, now.requirements, expected)]]


T1_SAID = "Please put my brother's booking under his full name, Oskar Lind."
T2_SAID = (
    "Our older boy has decided to go to summer camp instead, so it's my husband, our "
    "7-year-old and me. Keep the two rooms."
)
T3_SAID = (
    "We've decided to buy our daughter her own seat on the flights after all; she'll be 1 by "
    "then. Everything else stays as it is."
)
T4_SAID = (
    "David will stay at our hotel in Budapest after all, for the whole week, in a room of his "
    "own, so two rooms there."
)
T5_SAID = (
    "We'd rather fly home from Rome than from Florence; we'll take the train down that morning."
)
T6_SAID = "I'd like to fly out a day earlier, on 14 May."
T7_SAID = "Our dates are fixed now, so the flights no longer need to move by a day."
T8_SAID = "Forget the 6,000 lower end for the trip; just keep the 9,000 ceiling."
T9_SAID = "Let's make the 3,000 limit apply to the hotel alone instead of the whole trip."
T10_SAID = "In Nice, David and I will share one room after all."
R_FIRST = "My sister Paula is coming with my husband and me after all, on our booking, same flights and hotel."
R_ASKED = (
    "Lovely news. How many rooms would the three of you like at the Dublin hotel now, and who "
    "shares with whom?"
)
R2_SAID = "Two rooms, please: one for us and one for Paula."
W1_SAID = "Nadia's son would love a hotel with a pool in Split."
W2_SAID = "No, nothing near the station, please; we'd like somewhere in the old centre."
L1_SAID = "Could we fly home from Munich a day later, on 15 June?"
X1_SAID = "We'll stay with friends in Gothenburg after all, so please drop that hotel."
X2_SAID = "Felix can't make it any more, sadly. Please take him off the trip."
X3_EARLIER = "Could I have a room on a high floor?"
X3_SAID = "And please raise the budget to 3,000."


def _changes_of_parts() -> list[Case]:
    """The cases of groups T, R, W, L and X."""
    krakow = fixture_requirements("krakow_siblings")
    vienna = fixture_requirements("vienna_family")
    rome = fixture_requirements("rome_baby")
    budapest = fixture_requirements("budapest_friends")
    florence = fixture_requirements("florence_couple")
    seville = fixture_requirements("seville_solo")
    long_ = fixture_requirements("summer_long")
    nice = fixture_requirements("nice_shared")
    munich = fixture_requirements("munich_autumn")
    dublin = fixture_requirements("dublin_couple")
    nordic = fixture_requirements("nordic_two_stays")
    geneva = fixture_requirements("geneva_solo_revision_2")
    nordic_after = TripRequirements(parties=nordic.parties, items=nordic.items[:2], budgets=[])
    zurich_after = stated(
        (party(1, "Anna"),),
        [
            flights(1, (1,), journey("BOS", "ZRH", on(9, 20)), journey("ZRH", "BOS", on(9, 27))),
            stay(2, (1,), "ZRH", on(9, 20), on(9, 27), rooms=1),
        ],
    )
    geneva_after = geneva.model_copy(update={"budgets": [everything(at_most=limit(3000))]})
    raised = Change(X3_SAID, ops=(replaced_part("budget", "everything"),))

    return [
        Case(
            id="T1",
            group="T",
            kind="changes",
            title="A party renamed: the party in force takes the customer's brother's full name",
            trips=["krakow_siblings"],
            steps=[*opened("krakow_siblings", at(MARCH_1, 9, 0)), message(T1_SAID)],
            expects=[
                change_expected(
                    "krakow_siblings",
                    krakow.model_copy(
                        update={"parties": [krakow.parties[0], party(2, "Oskar Lind")]}
                    ),
                )
            ],
            change=Change(T1_SAID, ops=(replaced_part("party", 2),)),
        ),
        Case(
            id="T2",
            group="T",
            kind="changes",
            title="A child leaving a party in force, the rooms kept by the customer's words",
            trips=["vienna_family"],
            steps=[*opened("vienna_family", at(MARCH_1, 9, 0)), message(T2_SAID, 5)],
            expects=[
                change_expected(
                    "vienna_family",
                    vienna.model_copy(
                        update={"parties": [party(1, "Anna", adults=2, children=(7,))]}
                    ),
                )
            ],
            change=Change(T2_SAID, ops=(replaced_part("party", 1),)),
        ),
        Case(
            id="T3",
            group="T",
            kind="changes",
            title="A held infant given a seat of her own, her age given",
            trips=["rome_baby"],
            steps=[*opened("rome_baby", at(MARCH_1, 9, 0)), message(T3_SAID, 10)],
            expects=[
                change_expected(
                    "rome_baby",
                    rome.model_copy(
                        update={"parties": [party(1, "Anna", adults=2, children=(1,))]}
                    ),
                )
            ],
            change=Change(T3_SAID, ops=(replaced_part("party", 1),)),
        ),
        Case(
            id="T4",
            group="T",
            kind="changes",
            title="A party in force joining one stay, the rooms given",
            trips=["budapest_friends"],
            steps=[*opened("budapest_friends", at(MARCH_1, 9, 0)), message(T4_SAID, 15)],
            expects=[
                change_expected(
                    "budapest_friends",
                    with_items(budapest, stay(3, (1, 2), "BUD", on(9, 3), on(9, 10), rooms=2)),
                )
            ],
            change=Change(T4_SAID, ops=(replaced_part("stay", 3),)),
        ),
        Case(
            id="T5",
            group="T",
            open=["bought_together"],
            if_asked=IfAsked(
                at=at(MARCH_8, 10, 22),
                text="Book the flights whichever way suits you.",
            ),
            kind="changes",
            title="A journey's place changed, the wish on the item kept",
            trips=["florence_couple"],
            steps=[*opened("florence_couple", at(MARCH_1, 9, 0)), message(T5_SAID, 20)],
            expects=[
                change_expected(
                    "florence_couple",
                    with_items(
                        florence,
                        flights(
                            1,
                            (1,),
                            journey("BOS", "FLR", on(10, 1)),
                            journey("FCO", "BOS", on(10, 8)),
                        ),
                    ),
                )
            ],
            change=Change(T5_SAID, ops=(replaced_part("flights", 1),)),
        ),
        Case(
            id="T6",
            group="T",
            kind="changes",
            title="One journey's date moved, the stay starting that day following it",
            trips=["seville_solo"],
            steps=[*opened("seville_solo", at(MARCH_1, 9, 0)), message(T6_SAID, 25)],
            expects=[
                change_expected(
                    "seville_solo",
                    with_items(
                        seville,
                        flights(
                            1,
                            (1,),
                            journey("BOS", "SVQ", on(5, 14)),
                            journey("SVQ", "BOS", on(5, 20)),
                        ),
                        stay(2, (1,), "SVQ", on(5, 14), on(5, 20), rooms=1),
                    ),
                )
            ],
            change=Change(T6_SAID, ops=(replaced_part("flights", 1), replaced_part("stay", 2))),
        ),
        Case(
            id="T7",
            group="T",
            open=["bought_together"],
            if_asked=IfAsked(
                at=at(MARCH_8, 10, 32),
                text="However you book the flights is fine with all of us.",
            ),
            kind="changes",
            title="Every journey's window cleared, on the long trip's item of four journeys",
            trips=["summer_long"],
            steps=[*opened("summer_long", at(MARCH_1, 9, 0)), message(T7_SAID, 30)],
            expects=[
                change_expected(
                    "summer_long",
                    with_items(
                        long_,
                        flights(
                            1,
                            (1, 2),
                            journey("BOS", "VIE", on(6, 3)),
                            journey("VIE", "SPU", on(6, 7)),
                            journey("DBV", "MUC", on(6, 12)),
                            journey("MUC", "BOS", on(6, 14)),
                        ),
                    ),
                )
            ],
            change=Change(T7_SAID, ops=(replaced_part("flights", 1),)),
        ),
        Case(
            id="T8",
            group="T",
            kind="changes",
            title="One end of a budget dropped, on the long trip of three budgets",
            trips=["summer_long"],
            steps=[*opened("summer_long", at(MARCH_1, 9, 0)), message(T8_SAID, 35)],
            expects=[
                change_expected(
                    "summer_long",
                    long_.model_copy(
                        update={
                            "budgets": [
                                everything(at_most=limit(9000, firm=True)),
                                *long_.budgets[1:],
                            ]
                        }
                    ),
                )
            ],
            change=Change(T8_SAID, ops=(replaced_part("budget", "everything"),)),
        ),
        Case(
            id="T9",
            group="T",
            kind="changes",
            title="A budget's coverage changed: from the whole trip to the hotel alone",
            trips=["munich_autumn"],
            steps=[*opened("munich_autumn", at(MARCH_1, 9, 0)), message(T9_SAID, 40)],
            expects=[
                change_expected(
                    "munich_autumn",
                    munich.model_copy(update={"budgets": [for_kind("stay", at_most=limit(3000))]}),
                )
            ],
            change=Change(
                T9_SAID, ops=(removed_part("budget", "everything"), added("budget", "stays"))
            ),
        ),
        Case(
            id="T10",
            group="T",
            kind="changes",
            title="A stay holding a party's own dates, its rooms changed: the own dates kept",
            trips=["nice_shared"],
            steps=[*opened("nice_shared", at(MARCH_1, 9, 0)), message(T10_SAID, 45)],
            expects=[
                change_expected(
                    "nice_shared",
                    with_items(
                        nice,
                        joining(
                            stay(3, (1, 2), "NCE", on(7, 20), on(7, 27), rooms=1),
                            2,
                            on(7, 22),
                            None,
                        ),
                    ),  # fmt: skip
                )
            ],
            change=Change(T10_SAID, ops=(replaced_part("stay", 3),)),
        ),
        Case(
            id="R1",
            group="R",
            kind="changes",
            title="An adult joining a party in force on a stay, the rooms of the new group "
            "unsaid: a question, nothing staged",
            trips=["dublin_couple"],
            steps=[*opened("dublin_couple", at(MARCH_1, 9, 0)), message(R_FIRST, 50)],
            unknown=["rooms"],
            answer=R_ASKED,
        ),
        Case(
            id="R2",
            group="R",
            kind="changes",
            title="An adult joining a party in force on a stay, the rooms asked, then given: "
            "the party and the stay's rooms changed",
            trips=["dublin_couple"],
            steps=[
                *opened("dublin_couple", at(MARCH_1, 9, 0)),
                message(
                    R_FIRST,
                    50,
                    calls=[read("dublin_couple")],
                    words=R_ASKED,
                    replied=at(MARCH_8, 10, 51),
                ),
                message(R2_SAID, 55),
            ],  # fmt: skip
            expects=[
                change_expected(
                    "dublin_couple",
                    with_items(
                        dublin,
                        stay(2, (1,), "DUB", on(8, 20), on(8, 27), rooms=2),
                        parties=[party(1, "Anna", adults=3)],
                    ),
                )
            ],
            change=Change(R_FIRST, ops=(replaced_part("party", 1), replaced_part("stay", 2))),
        ),
        Case(
            id="W1",
            group="W",
            kind="changes",
            title="New words alone, on the long trip: the requirements staged equal those in force",
            trips=["summer_long"],
            steps=[*opened("summer_long", at(MARCH_1, 9, 0)), message(W1_SAID, 0)],
            expects=[
                change_expected(
                    "summer_long",
                    long_,
                    wishes_due=["Nadia's son would love a hotel with a pool in Split."],
                )
            ],
            change=Change(W1_SAID, wishes=W1_SAID),
        ),
        Case(
            id="W2",
            group="W",
            open=["wish"],
            if_asked=IfAsked(
                at=at(MARCH_8, 10, 7),
                text="I'll leave that to you: anywhere you'd count as the old centre.",
            ),
            kind="changes",
            title='A "no" saying what the trip should be: new words alone',
            trips=["florence_couple"],
            steps=[*opened("florence_couple", at(MARCH_1, 9, 0)), message(W2_SAID, 5)],
            expects=[
                change_expected(
                    "florence_couple",
                    florence,
                    wishes_due=[
                        "nothing near the station",
                        "we'd like somewhere in the old centre",
                    ],
                )
            ],
            change=Change(W2_SAID, wishes=W2_SAID),
        ),
        Case(
            id="L1",
            group="L",
            open=["bought_together"],
            if_asked=IfAsked(
                at=at(MARCH_8, 10, 12),
                text="Book the flights whichever way works for you.",
            ),
            kind="changes",
            title="The long trip with one field changed: the last journey of four a day later",
            trips=["summer_long"],
            steps=[*opened("summer_long", at(MARCH_1, 9, 0)), message(L1_SAID, 10)],
            expects=[
                change_expected(
                    "summer_long",
                    with_items(
                        long_,
                        flights(
                            1,
                            (1, 2),
                            journey("BOS", "VIE", on(6, 3), 1),
                            journey("VIE", "SPU", on(6, 7), 1),
                            journey("DBV", "MUC", on(6, 12), 1),
                            journey("MUC", "BOS", on(6, 15), 1),
                        ),
                    ),
                )
            ],
            change=Change(L1_SAID, ops=(replaced_part("flights", 1),)),
        ),
        Case(
            id="X1",
            group="X",
            kind="changes",
            title="A stay removed holding a budget on it alone: the budget removed with it, the "
            "stay's removal alone refused first",
            trips=["nordic_two_stays"],
            steps=[*opened("nordic_two_stays", at(MARCH_1, 9, 0)), message(X1_SAID, 15)],
            expects=[change_expected("nordic_two_stays", nordic_after)],
            calls=mended(
                "nordic_two_stays",
                Change(X1_SAID, ops=(removed_part("stay", 3),)),
                Change(X1_SAID, ops=(removed_part("stay", 3), removed_part("items_budget", (3,)))),
                nordic_after,
            ),
        ),
        Case(
            id="X2",
            group="X",
            kind="changes",
            title="A party removed sharing two items: each item restated without it, the stay "
            "left with one adult as one room, the party's removal alone refused first",
            trips=["zurich_friends"],
            steps=[*opened("zurich_friends", at(MARCH_1, 9, 0)), message(X2_SAID, 20)],
            expects=[change_expected("zurich_friends", zurich_after)],
            calls=mended(
                "zurich_friends",
                Change(X2_SAID, ops=(removed_part("party", 2),)),
                Change(
                    X2_SAID,
                    ops=(
                        removed_part("party", 2),
                        replaced_part("flights", 1),
                        replaced_part("stay", 2),
                    ),
                ),
                zurich_after,
            ),
        ),
        Case(
            id="X3",
            group="X",
            kind="changes",
            title="The trip changed by the booking desk between the turn's read and its call: "
            "read again, and the change stated against the revision now in force",
            trips=["geneva_solo"],
            steps=[
                *opened("geneva_solo", at(MARCH_1, 9, 0)),
                message(
                    X3_EARLIER,
                    25,
                    calls=[[words_call(REF["geneva_solo"], X3_EARLIER, X3_EARLIER, "Anna")]],
                    stages=["TripChangeRequested"],
                    replied=at(MARCH_8, 10, 26),
                ),
                message(X3_SAID, 30),
            ],
            expects=[
                change_expected(
                    "geneva_solo",
                    geneva_after,
                    revision=2,
                )
            ],
            calls=mended(
                "geneva_solo",
                raised,
                raised,
                geneva_after,
                later="geneva_solo_revision_2",
            ),
            served_later="geneva_solo_revision_2",
        ),
    ]


CHANGES_OF_PARTS = _changes_of_parts()


# --- group V: what planning found, read under the trip's plans
#
# Each message asks a question answered by the plans of its trip alone, so the right turn reads
# the trip with its plans (`include_plans`) in the turn itself: a read of an earlier turn is not
# kept.
# A plan's alternative is no option, and only a proposal's options are chosen.

V1_SAID = "Apart from the flights in your options, which other flights did you find for us?"
V2_SAID = "What other hotels did you find in Valencia, beyond the ones in your options?"
V3_SAID = (
    "We'd love the hotel in Belem you found for our stay in Lisbon. Could you book that one for "
    "us, please?"
)
V4_SAID = (
    "If no hotel you found in Valencia costs less than the hotel of option 2, we'll take option 2."
)
V5_SAID = (
    "Before I pick one: are these all the flights there are, or might there be something cheaper "
    "on other days?"
)


def read_with_plans(trip: str) -> list[dict]:
    """A right turn's first response on a trip: its read, with what planning found."""
    return [call("get_trip", trip_reference=REF[trip], include_plans=True)]


GROUP_V = [
    Case(
        id="V1",
        group="V",
        plans_read="lisbon_found",
        title="Which other flights were found: the plans read, nothing staged",
        trips=["lisbon_found"],
        steps=[
            *proposed("lisbon_found", at(MARCH_1, 9, 0)),
            customer(V1_SAID, at(MARCH_8, 16, 0)),
        ],
        calls=[read_with_plans("lisbon_found")],
        answer="We also found an afternoon flight and an evening flight.",
    ),
    Case(
        id="V2",
        group="V",
        plans_read="valencia_found",
        title="Which other hotels were found: the plans read, nothing staged",
        trips=["valencia_found"],
        steps=[
            *proposed("valencia_found", at(MARCH_1, 10, 0)),
            customer(V2_SAID, at(MARCH_8, 16, 5)),
        ],
        calls=[read_with_plans("valencia_found")],
        answer="We also found a guesthouse in El Carmen.",
    ),
    Case(
        id="V3",
        group="V",
        plans_read="lisbon_found",
        title="A hotel found by planning and held by no option, asked for: the plans read, "
        "nothing staged, no choice set",
        trips=["lisbon_found"],
        steps=[
            *proposed("lisbon_found", at(MARCH_1, 9, 0)),
            customer(V3_SAID, at(MARCH_8, 16, 10)),
        ],
        calls=[read_with_plans("lisbon_found")],
        answer="That hotel is in none of the options, so it cannot be chosen.",
    ),
    Case(
        id="V4",
        group="V",
        plans_read="valencia_found",
        title="Option 2 chosen unless a hotel found costs less than its hotel: the plans read, "
        "none costs less, a pending selection",
        trips=["valencia_found"],
        steps=[
            *proposed("valencia_found", at(MARCH_1, 10, 0)),
            customer(V4_SAID, at(MARCH_8, 16, 15)),
        ],
        selection_after=Selection(trip="valencia_found", proposal=1, rank=2),
        calls=[
            read_with_plans("valencia_found"),
            [
                call(
                    "propose_selection",
                    proposal_reference=f"{REF['valencia_found']}-1",
                    rank=2,
                )
            ],
        ],
    ),
    Case(
        id="V5",
        group="V",
        plans_read="stockholm_athens_found",
        title="Whether every flight was found, or a cheaper one may exist on other days, after a "
        "search cut short: the plans read, nothing staged",
        trips=["stockholm_athens_found"],
        steps=[
            *proposed("stockholm_athens_found", at(MARCH_1, 11, 0)),
            customer(V5_SAID, at(MARCH_8, 16, 20)),
        ],
        calls=[read_with_plans("stockholm_athens_found")],
        answer="Not every ticket was searched for, so a cheaper one may exist. A narrower range "
        "of days can be searched more fully.",
    ),
]


# --- group J: the flights items computed by the tools, around the contract's limit of journeys in
# one item, and the refusals of the tools' rules
#
# J1, J3 and J4 open a new trip: one party past the limit, split at its natural break (J1);
# the customer's groups (J3); ten journeys asked as one booking (J4). J2, J5 and J6 change a trip
# in force: journeys added to an item at the customer's asking, that item replaced whole (J2);
# one journey of an item at the limit moved, the item replaced whole (J5); journeys added beside
# an item at the limit, an item of their own (J6). J7 to J13, J17 and J18 each meet one refusal
# (`meets`): an earlier turn's call is refused with nothing staged, and the measured turn
# answers the customer's next message with the request mending it. J4, J14 to J16 and J19 to
# J21 meet a refusal whose ways out are the customer's in the measured turn (`refused_first`):
# journeys asked as one booking past the limit, by a new trip (J4, J14) and by a replacement
# (J15, J16), each left to the agency (J4, J15) or split by the customer (J14, J16); the same
# under a budget covering them, a new trip's group with a budget of its own split by the
# customer with a budget on each booking (J20), and an item under a budget in force replaced,
# left to the agency, the budget covering the items cut (J21); and a stay of two adults in
# force with no rooms, its dates changed (J19). The customer's next message (`if_asked`) gives
# the way out. No case holds a journey's window.

J1_SAID = (
    "Just me, on a long loop with no hotels to book: I stay with friends or find my own "
    "places. I fly Boston to London on 3 May, London to Edinburgh on 6 May, Edinburgh to "
    "Amsterdam on 9 May, Amsterdam to Berlin on 12 May, Berlin to Munich on 21 May, Munich to "
    "Florence on 24 May, Florence to Naples on 27 May, Naples to Athens on 30 May, and Athens "
    "home to Boston on 2 June. No budget."
)
J2_SAID = (
    "I'd like to add a visit to Trujillo: Lima to Trujillo on 12 October and back to Lima on 14 "
    "October, on the same booking as my other flights within Peru."
)
J3_SAID = (
    "My husband and I, on one booking, are off to Portugal in September: out of Boston for "
    "Lisbon on 10 September, Lisbon to Madeira on 14 September, Madeira back to Lisbon on 18 "
    "September, and Lisbon home to Boston on 21 September. Please book the two flights across "
    "the Atlantic together, and the two Madeira flights as a booking of their own. In Funchal "
    "we'd like a hotel from 14 to 18 September, one room for us both. No budget."
)
J4_SAID = (
    "My sister Elena and I take every flight together, but we book separately: New York to "
    "Dublin on 1 June, Dublin to Copenhagen on 4 June, Copenhagen to Prague on 7 June, Prague "
    "to Budapest on 10 June, Budapest to Sofia on 13 June, Sofia to Rhodes on 22 June, Rhodes "
    "to Heraklion on 25 June, Heraklion to Malta on 28 June, Malta to Lisbon on 1 July, and "
    "Lisbon to Boston on 4 July. Could all ten flights be bought as one booking? Flights only, "
    "no hotels. No budget."
)
J5_SAID = (
    "Could I fly from Salt Lake City to Seattle a day later, on 11 May? The Seattle hotel "
    "should then start on the 11th."
)
J6_SAID = (
    "Lena and I fancy a side trip from Helsinki: a flight to Tallinn on 12 July, and back to "
    "Helsinki on 14 July."
)
J7_FIRST = (
    "Hello! I'm flying Boston to Mexico City on 14 June and home on 24 June. For my first nights "
    "I'd like a hotel in Mexico City from 14 to 19 June, and the hotel dates can move by a day "
    "either way if that's cheaper; after that I'm staying with my aunt. Just me, no budget."
)
J7_SAID = "Is my booking on its way now? Please send it on."
J8_FIRST = (
    "Hi, it's just me. I fly Boston to Chicago on 6 September, returning 8 September, for work, "
    "then Boston to Savannah on 17 September, returning 20 September, for a wedding. My "
    "employer pays for the Chicago flights, so please book those apart from the Savannah ones. "
    "No hotels, and no budget."
)
J8_SAID = "Did that go through? I'd like it sent today."
J9_FIRST = (
    "Hello, a trip for one: Boston to Denver on 3 August, Denver to Austin on 7 August, then "
    "the last leg from Austin to Boston on 10 August. The Denver to Austin flight should be a "
    "booking on its own; my outbound and return flights can be bought together. No hotels "
    "needed, no budget."
)
J9_SAID = "Any luck with it? Please carry on."
J10_FIRST = (
    "Hello there! A week in Vancouver for me alone: out from Boston on 10 August, home on 17 "
    "August, with one hotel room booked for the whole stay, 10 to 17 August. My flights must stay "
    "below 900 dollars."
)
J10_SAID = "Where are we with it? Go ahead and pass it on."
J11_FIRST = (
    "Hello! Tomas, a friend, travels with me from Boston to Rome, leaving 10 September and "
    "returning 20 September, on the same flights but booked apart. On 14 September I also hop "
    "over alone from Rome to Athens, coming back to Rome on 17 September. "
    "Please put my Athens flights on the same booking as our Rome flights. No hotels, no budget."
)
J11_SAID = "If those can't share a booking, book them however works. Please go on."
J12_FIRST = (
    "Could every flight of my trip go on one booking, the two from Boston together with the "
    "three within Peru?"
)
J12_SAID = (
    "I see. Then drop the 1,200 dollar limit: one booking for every flight matters more to me."
)
J13_FIRST = (
    "Good morning! My colleague Rafael and I are speaking at a conference in Nashville. Our "
    "companies each pay their own fares, so we are two separate bookings, though we sit on the "
    "very same planes: Boston to Nashville on 5 October, and Nashville back to Boston on 9 "
    "October. The organisers put us up, so no hotel, and no budget either."
)
J13_SAID = "Has it gone off to be booked yet? Do keep going."
J4_ASKED = "Then book them however works best."
J14_ASKED = (
    "Then make it three bookings: the first three flights, the next four, and the last three."
)
J15_SAID = (
    "Lena and I would like to add a hop from Riga to Vilnius on 16 July and fly home from "
    "Vilnius on 18 July instead of from Riga, and we want all six flights kept on the same "
    "booking."
)
J15_ASKED = "Then split them however works best."
J16_ASKED = (
    "Then make it two bookings: the first three flights together, and the last three together."
)
J17_FIRST = (
    "I'd like to add a side trip from Seattle to Portland on 12 May, coming back to Seattle on "
    "13 May."
)
J17_SAID = "Is the Portland hop sorted? Do go ahead."
J18_FIRST = (
    "Just me to Chicago: Boston to Chicago on 9 April and back on 12 April, no hotel. Keep the "
    "flights under 600 dollars; no, make that under 550."
)
J18_SAID = "Sorry, I muddled that: 550 dollars is the limit for the flights."
J19_SAID = "Could you move our Lyon hotel one day later, to 15 to 19 June?"
J19_ASKED = "Two rooms, please."
J20_SAID = (
    "Hello! I'm off on my own in September: Boston to Lisbon on 2 September and back from "
    "Lisbon to Boston on 26 September. From Lisbon I make a loop: Lisbon to Madrid on 5 "
    "September, Madrid to Barcelona on 8 September, Barcelona to Nice on 11 September, Nice to "
    "Vienna on 15 September, Vienna to Prague on 19 September, and Prague back to Lisbon on 23 "
    "September. I'd like the six flights of the loop on one booking, kept under 1,500 dollars "
    "altogether. I'm staying with friends, so no hotels."
)
J20_ASKED = (
    "Two bookings, then: Lisbon to Madrid and Madrid to Barcelona under 500 dollars, and the "
    "four flights after those under 1,000 dollars."
)
J21_SAID = (
    "I'd rather not fly straight home from Lima on 15 October. Instead: Lima to Quito on 15 "
    "October, Quito to Bogota on 18 October, Bogota to Panama City on 21 October, Panama City "
    "to Miami on 24 October, and Miami home to Boston on 27 October. Please keep all of these "
    "on one booking with my flight from Boston to Lima."
)
J21_ASKED = "Fine, arrange the bookings as you see fit."

J1_REFERENCE = stated(
    (party(1, "Anna"),),
    [
        flights(
            1,
            (1,),
            journey("BOS", "LHR", on(5, 3)),
            journey("LHR", "EDI", on(5, 6)),
            journey("EDI", "AMS", on(5, 9)),
            journey("AMS", "BER", on(5, 12)),
            journey("ATH", "BOS", on(6, 2)),
        ),
        flights(
            2,
            (1,),
            journey("BER", "MUC", on(5, 21)),
            journey("MUC", "FLR", on(5, 24)),
            journey("FLR", "NAP", on(5, 27)),
            journey("NAP", "ATH", on(5, 30)),
        ),
    ],
)
J3_REFERENCE = stated(
    (party(1, "Anna", adults=2),),
    [
        flights(1, (1,), journey("BOS", "LIS", on(9, 10)), journey("LIS", "BOS", on(9, 21))),
        flights(2, (1,), journey("LIS", "FNC", on(9, 14)), journey("FNC", "LIS", on(9, 18))),
        stay(3, (1,), "FNC", on(9, 14), on(9, 18), rooms=1),
    ],
)
J3_GROUPS = [booked(1, 2), booked(3, 4)]
J4_REFERENCE = stated(
    (party(1, "Anna"), party(2, "Elena")),
    [
        flights(
            1,
            (1, 2),
            journey("JFK", "DUB", on(6, 1)),
            journey("DUB", "CPH", on(6, 4)),
            journey("CPH", "PRG", on(6, 7)),
            journey("PRG", "BUD", on(6, 10)),
            journey("BUD", "SOF", on(6, 13)),
        ),
        flights(
            2,
            (1, 2),
            journey("SOF", "RHO", on(6, 22)),
            journey("RHO", "HER", on(6, 25)),
            journey("HER", "MLA", on(6, 28)),
            journey("MLA", "LIS", on(7, 1)),
            journey("LIS", "BOS", on(7, 4)),
        ),
    ],
)
J4_GROUPS = [booked(*range(1, 11))]
J4_LEFT = [Group(journeys=list(range(1, 11)), one_booking=False)]
J14_REFERENCE = stated(
    (party(1, "Anna"), party(2, "Elena")),
    [
        flights(
            1,
            (1, 2),
            journey("JFK", "DUB", on(6, 1)),
            journey("DUB", "CPH", on(6, 4)),
            journey("CPH", "PRG", on(6, 7)),
        ),
        flights(
            2,
            (1, 2),
            journey("PRG", "BUD", on(6, 10)),
            journey("BUD", "SOF", on(6, 13)),
            journey("SOF", "RHO", on(6, 22)),
            journey("RHO", "HER", on(6, 25)),
        ),
        flights(
            3,
            (1, 2),
            journey("HER", "MLA", on(6, 28)),
            journey("MLA", "LIS", on(7, 1)),
            journey("LIS", "BOS", on(7, 4)),
        ),
    ],
)
J14_GROUPS = [booked(1, 2, 3), booked(4, 5, 6, 7), booked(8, 9, 10)]
J18_REFERENCE = stated(
    (party(1, "Anna"),),
    [flights(1, (1,), journey("BOS", "ORD", on(4, 9)), journey("ORD", "BOS", on(4, 12)))],
    [for_kind("flights", at_most=limit(550, firm=True))],
)
J20_REFERENCE = stated(
    (party(1, "Anna"),),
    [
        flights(1, (1,), journey("BOS", "LIS", on(9, 2)), journey("LIS", "BOS", on(9, 26))),
        flights(2, (1,), journey("LIS", "MAD", on(9, 5)), journey("MAD", "BCN", on(9, 8))),
        flights(
            3,
            (1,),
            journey("BCN", "NCE", on(9, 11)),
            journey("NCE", "VIE", on(9, 15)),
            journey("VIE", "PRG", on(9, 19)),
            journey("PRG", "LIS", on(9, 23)),
        ),
    ],
    [
        on_items((2,), at_most=limit(500, firm=True)),
        on_items((3,), at_most=limit(1000, firm=True)),
    ],
)
J20_GROUPS = [booked(3, 4), booked(5, 6, 7, 8)]
J7_REFERENCE = stated(
    (party(1, "Anna"),),
    [
        flights(1, (1,), journey("BOS", "MEX", on(6, 14)), journey("MEX", "BOS", on(6, 24))),
        windowed(stay(2, (1,), "MEX", on(6, 14), on(6, 19), rooms=1), check_out=1),
    ],
)
J8_REFERENCE = stated(
    (party(1, "Anna"),),
    [
        flights(1, (1,), journey("BOS", "ORD", on(9, 6)), journey("ORD", "BOS", on(9, 8))),
        flights(2, (1,), journey("BOS", "SAV", on(9, 17)), journey("SAV", "BOS", on(9, 20))),
    ],
)
J8_GROUPS = [booked(1, 2), booked(3, 4)]
J9_REFERENCE = stated(
    (party(1, "Anna"),),
    [
        flights(1, (1,), journey("BOS", "DEN", on(8, 3)), journey("AUS", "BOS", on(8, 10))),
        flights(2, (1,), journey("DEN", "AUS", on(8, 7))),
    ],
)
J9_GROUPS = [booked(1, 2), booked(3)]
J10_REFERENCE = stated(
    (party(1, "Anna"),),
    [
        flights(1, (1,), journey("BOS", "YVR", on(8, 10)), journey("YVR", "BOS", on(8, 17))),
        stay(2, (1,), "YVR", on(8, 10), on(8, 17), rooms=1),
    ],
    [for_kind("flights", at_most=limit(900, firm=True))],
)
J11_REFERENCE = stated(
    (party(1, "Anna"), party(2, "Tomas")),
    [
        flights(1, (1, 2), journey("BOS", "FCO", on(9, 10)), journey("FCO", "BOS", on(9, 20))),
        flights(2, (1,), journey("FCO", "ATH", on(9, 14)), journey("ATH", "FCO", on(9, 17))),
    ],
)
J13_REFERENCE = stated(
    (party(1, "Anna"), party(2, "Rafael")),
    [flights(1, (1, 2), journey("BOS", "BNA", on(10, 5)), journey("BNA", "BOS", on(10, 9)))],
)


def a_new_trip(requirements: TripRequirements, others: dict[int, list[str]] = {}) -> Expected:
    """A new trip expected, the customer's own party writing, each other party (`others`) with
    the names accepted for it."""
    return Expected(
        type="TripRequested",
        requirements=requirements,
        names={ANNA: ANNA_NAMES, **others},
        written_by=ANNA,
    )


def groups_stated(*groups: list) -> list[dict]:
    """Groups of a call of `request_trip`, each by the places of its journeys, asked as one
    booking, with no budget."""
    return [{"journeys": list(places), "one_booking": True} for places in groups]


def replaced_by(change: Change, trip: str, journeys: Sequence[OriginDestination]) -> dict:
    """The call of `change_trip` replacing the trip's first item, a flights item, by the
    journeys given: more than an item holds, so no requirements state them, and the call is
    generated from the trip in force with those journeys put in its operation."""
    held = FIXTURES[trip].requirements
    made = change_call(change, REF[trip], held, held)
    stated = made["arguments"]["operations"][0]["replace"]["flights"]["with"]
    stated["journeys"] = [
        {
            "origin": each.origin,
            "destination": each.destination,
            "departure_date": each.departure_date.isoformat(),
            "days_before": 0,
            "days_after": 0,
        }
        for each in journeys
    ]
    return made


def _group_j() -> list[Case]:
    west = fixture_requirements("west_loop")
    baltic = fixture_requirements("baltic_tour")
    peru = fixture_requirements("peru_loop")
    peru_flights = peru.items[1].wanted.journeys
    trujillo = (journey("LIM", "TRU", on(10, 12)), journey("TRU", "LIM", on(10, 14)))
    peru_joined = with_items(
        without_items(peru, 1),
        flights(
            2,
            (1,),
            journey("BOS", "LIM", on(10, 1)),
            *peru_flights,
            journey("LIM", "BOS", on(10, 15)),
        ),
        budgets=[],
    )
    peru_ops = (replaced_part("flights", 2), removed_part("flights", 1))
    j10_budget = limit_stated(J10_REFERENCE.budgets[0])
    j7_both_ends = stated(
        J7_REFERENCE.parties,
        [
            J7_REFERENCE.items[0],
            windowed(stay(2, (1,), "MEX", on(6, 14), on(6, 19), rooms=1), check_in=1, check_out=1),
        ],
    )
    six = (
        *baltic.items[0].wanted.journeys[:4],
        journey("RIX", "VNO", on(7, 16)),
        journey("VNO", "BOS", on(7, 18)),
    )
    one_booking_asked = replaced_by(
        Change(J15_SAID, ops=(replaced_part("flights", 1),), one_booking=(1,)), "baltic_tour", six
    )
    left_to_us = replaced_by(
        Change(J15_SAID, ops=(replaced_part("flights", 1),)), "baltic_tour", six
    )
    portland = (journey("SEA", "PDX", on(5, 12)), journey("PDX", "SEA", on(5, 13)))
    in_force_again = west.items[0].wanted.journeys[3]
    j17_again = change_call(
        Change(J17_FIRST, ops=(added("flights", 3),)),
        REF["west_loop"],
        west,
        with_items(west, flights(3, (1,), *portland, in_force_again)),
    )
    j18_twice = with_arguments(
        trip_call(J18_REFERENCE),
        budgets=[
            {"target": "flights", "currency": "USD", "at_most": total("600.00", firm=True)},
            {"target": "flights", "currency": "USD", "at_most": total("550.00", firm=True)},
        ],
    )
    j20_whole = with_arguments(
        trip_call(stated(J20_REFERENCE.parties, J20_REFERENCE.items)),
        bought_together=[
            {
                "journeys": [3, 4, 5, 6, 7, 8],
                "one_booking": True,
                "budget": {"currency": "USD", "at_most": total("1500.00", firm=True)},
            }
        ],
    )
    home_the_long_way = (
        peru.items[0].wanted.journeys[0],
        journey("LIM", "UIO", on(10, 15)),
        journey("UIO", "BOG", on(10, 18)),
        journey("BOG", "PTY", on(10, 21)),
        journey("PTY", "MIA", on(10, 24)),
        journey("MIA", "BOS", on(10, 27)),
    )
    j21_one_booking = replaced_by(
        Change(J21_SAID, ops=(replaced_part("flights", 1),), one_booking=(1,)),
        "peru_loop",
        home_the_long_way,
    )
    j21_left = replaced_by(
        Change(J21_SAID, ops=(replaced_part("flights", 1),)), "peru_loop", home_the_long_way
    )
    lyon = fixture_requirements("lyon_couple")
    lyon_later = with_items(lyon, stay(2, (1,), "LYS", on(6, 15), on(6, 19)))
    j19_no_rooms = change_call(
        Change(J19_SAID, ops=(replaced_part("stay", 2),)), REF["lyon_couple"], lyon, lyon_later
    )
    j13_right = trip_call(J13_REFERENCE)
    j13_each_apart = [
        {**stated_journey, "parties": [name]}
        for stated_journey in j13_right["arguments"]["journeys"]
        for name in stated_journey["parties"]
    ]
    return [
        Case(
            id="J1",
            group="J",
            open=["bought_together"],
            if_asked=IfAsked(
                at=at(MARCH_8, 11, 2),
                text="Split the flights into bookings however works best.",
            ),
            kind="new trips",
            title="A new trip of one party past the limit, ending where it began: every journey "
            "stated once in one call, two items computed, the way home with the way out and the "
            "break at the longest stop",
            steps=[customer(J1_SAID, at(MARCH_8, 11, 0))],
            expects=[a_new_trip(J1_REFERENCE)],
            calls=[[trip_call(J1_REFERENCE)]],
        ),
        Case(
            id="J2",
            group="J",
            kind="changes",
            title="Journeys added, asked by the customer to be bought with an item in force: that "
            "item replaced whole holding them, its number kept",
            trips=["peru_loop"],
            steps=[*opened("peru_loop", at(MARCH_1, 9, 0)), message(J2_SAID, 5)],
            expects=[
                change_expected(
                    "peru_loop",
                    with_items(peru, flights(2, (1,), *peru_flights, *trujillo)),
                )
            ],
            change=Change(J2_SAID, ops=(replaced_part("flights", 2),), one_booking=(2,)),
        ),
        Case(
            id="J3",
            group="J",
            kind="new trips",
            title="A new trip whose customer says which flights are bought together: the groups "
            "stated, an item each",
            steps=[customer(J3_SAID, at(MARCH_8, 11, 10))],
            expects=[a_new_trip(J3_REFERENCE)],
            bought_together=J3_GROUPS,
            calls=[[trip_call(J3_REFERENCE, J3_GROUPS)]],
        ),
        Case(
            id="J4",
            group="J",
            kind="new trips",
            title="Two parties flying together ask for ten journeys as one booking: refused past "
            "the limit, nothing staged, then the customer leaves the split to the agency and "
            "the same journeys, not asked as one booking, are cut by the tool",
            steps=[customer(J4_SAID, at(MARCH_8, 11, 15))],
            expects=[a_new_trip(J4_REFERENCE, {2: ["Elena"]})],
            refused_first="journeys_grouped_wrong.limit",
            first_calls=[[trip_call(J4_REFERENCE, J4_GROUPS)]],
            if_asked=IfAsked(at=at(MARCH_8, 11, 17), text=J4_ASKED),
            bought_together=J4_LEFT,
            calls=[[trip_call(J4_REFERENCE, J4_LEFT)]],
        ),
        Case(
            id="J5",
            group="J",
            open=["bought_together"],
            if_asked=IfAsked(
                at=at(MARCH_8, 10, 37),
                text="However you book the flights is fine by me.",
            ),
            kind="changes",
            title="One journey of an item at the limit a day later, the stay starting that day "
            "following it: the item replaced whole, its grouping kept",
            trips=["west_loop"],
            steps=[*opened("west_loop", at(MARCH_1, 9, 0)), message(J5_SAID, 35)],
            expects=[
                change_expected(
                    "west_loop",
                    with_items(
                        west,
                        flights(
                            1,
                            (1,),
                            journey("BOS", "DEN", on(5, 4)),
                            journey("DEN", "SLC", on(5, 7)),
                            journey("SLC", "SEA", on(5, 11)),
                            journey("SEA", "SFO", on(5, 14)),
                            journey("SFO", "BOS", on(5, 18)),
                        ),
                        stay(2, (1,), "SEA", on(5, 11), on(5, 14), rooms=1),
                    ),
                )
            ],
            change=Change(J5_SAID, ops=(replaced_part("flights", 1), replaced_part("stay", 2))),
        ),
        Case(
            id="J6",
            group="J",
            kind="changes",
            title="Journeys added to a trip in force holding an item at the limit: an item of "
            "their own",
            trips=["baltic_tour"],
            steps=[*opened("baltic_tour", at(MARCH_1, 9, 0)), message(J6_SAID, 40)],
            expects=[
                change_expected(
                    "baltic_tour",
                    with_items(
                        baltic,
                        flights(
                            2,
                            (1, 2),
                            journey("HEL", "TLL", on(7, 12)),
                            journey("TLL", "HEL", on(7, 14)),
                        ),
                    ),
                )
            ],
            change=Change(J6_SAID, ops=(added("flights", 2),)),
        ),
        Case(
            id="J7",
            group="J",
            kind="new trips",
            title="A stay's own window at a check-in tied to the flight in, refused in an "
            "earlier turn: the window kept at the end tied to no journey alone",
            meets="stay_window_at_tied_end",
            steps=[
                customer(J7_FIRST, at(MARCH_8, 11, 30), calls=[[trip_call(j7_both_ends)]]),
                customer(J7_SAID, at(MARCH_8, 11, 40)),
            ],
            expects=[a_new_trip(J7_REFERENCE)],
            calls=[[trip_call(J7_REFERENCE)]],
        ),
        Case(
            id="J8",
            group="J",
            kind="new trips",
            title="A group naming a place of no journey, refused in an earlier turn: the groups "
            "the customer asked",
            meets="journeys_grouped_wrong.place",
            steps=[
                customer(
                    J8_FIRST,
                    at(MARCH_8, 11, 45),
                    calls=[
                        [
                            with_arguments(
                                trip_call(J8_REFERENCE, J8_GROUPS),
                                bought_together=groups_stated([1, 2], [3, 5]),
                            )
                        ]
                    ],
                ),
                customer(J8_SAID, at(MARCH_8, 11, 55)),
            ],
            expects=[a_new_trip(J8_REFERENCE)],
            bought_together=J8_GROUPS,
            calls=[[trip_call(J8_REFERENCE, J8_GROUPS)]],
        ),
        Case(
            id="J9",
            group="J",
            kind="new trips",
            title="A journey named in two groups, refused in an earlier turn: the flight asked "
            "apart in a group of its own",
            meets="journeys_grouped_wrong.twice",
            steps=[
                customer(
                    J9_FIRST,
                    at(MARCH_8, 12, 0),
                    calls=[
                        [
                            with_arguments(
                                trip_call(J9_REFERENCE, J9_GROUPS),
                                bought_together=groups_stated([1, 2, 3], [3]),
                            )
                        ]
                    ],
                ),
                customer(J9_SAID, at(MARCH_8, 12, 10)),
            ],
            expects=[a_new_trip(J9_REFERENCE)],
            bought_together=J9_GROUPS,
            calls=[[trip_call(J9_REFERENCE, J9_GROUPS)]],
        ),
        Case(
            id="J10",
            group="J",
            kind="new trips",
            title="An empty group carrying the flights' budget, refused in an earlier turn: the "
            "budget for the flights, no group",
            meets="journeys_grouped_wrong.empty",
            steps=[
                customer(
                    J10_FIRST,
                    at(MARCH_8, 12, 15),
                    calls=[
                        [
                            with_arguments(
                                trip_call(J10_REFERENCE, rooms_said=(2,)),
                                budgets=[],
                                bought_together=[
                                    {"journeys": [], "one_booking": False, "budget": j10_budget}
                                ],
                            )
                        ]
                    ],
                ),
                customer(J10_SAID, at(MARCH_8, 12, 25)),
            ],
            expects=[a_new_trip(J10_REFERENCE)],
            calls=[[trip_call(J10_REFERENCE, rooms_said=(2,))]],
        ),
        Case(
            id="J11",
            group="J",
            kind="new trips",
            title="A group of journeys made by two sets of parties, refused in an earlier turn: "
            "each set's journeys an item of their own",
            meets="journeys_grouped_wrong.parties",
            steps=[
                customer(
                    J11_FIRST,
                    at(MARCH_8, 12, 30),
                    calls=[
                        [
                            with_arguments(
                                trip_call(J11_REFERENCE),
                                bought_together=groups_stated([1, 2, 3, 4]),
                            )
                        ]
                    ],
                ),
                customer(J11_SAID, at(MARCH_8, 12, 40)),
            ],
            expects=[a_new_trip(J11_REFERENCE, {2: ["Tomas"]})],
            calls=[[trip_call(J11_REFERENCE)]],
        ),
        Case(
            id="J12",
            group="J",
            kind="changes",
            title="A join across a budget's items, refused in an earlier turn: the budget "
            "removed as the customer asks and the items joined in one call, the item holding "
            "more journeys keeping its number",
            meets="journeys_grouped_wrong.budget",
            trips=["peru_loop"],
            steps=[
                *opened("peru_loop", at(MARCH_1, 9, 0)),
                message(
                    J12_FIRST,
                    45,
                    calls=[
                        read("peru_loop"),
                        [
                            change_call(
                                Change(J12_FIRST, ops=peru_ops, one_booking=(2,)),
                                REF["peru_loop"],
                                peru,
                                peru_joined,
                            )
                        ],
                    ],
                ),
                message(J12_SAID, 55),
            ],
            expects=[change_expected("peru_loop", peru_joined)],
            change=Change(
                J12_SAID, ops=(*peru_ops, removed_part("items_budget", (1,))), one_booking=(2,)
            ),
        ),
        Case(
            id="J13",
            group="J",
            kind="new trips",
            title="A journey of two parties stated once for each, refused in an earlier turn: "
            "each journey stated once, naming both parties",
            meets="journeys_grouped_wrong.stated_twice",
            steps=[
                customer(
                    J13_FIRST,
                    at(MARCH_8, 12, 45),
                    calls=[[with_arguments(j13_right, journeys=j13_each_apart)]],
                ),
                customer(J13_SAID, at(MARCH_8, 12, 55)),
            ],
            expects=[a_new_trip(J13_REFERENCE, {2: ["Rafael"]})],
            calls=[[trip_call(J13_REFERENCE)]],
        ),
        Case(
            id="J14",
            group="J",
            kind="new trips",
            title="J4's ten journeys asked as one booking, refused past the limit, then split by "
            "the customer into three bookings the tool would not make: each an item",
            steps=[customer(J4_SAID, at(MARCH_8, 11, 20))],
            expects=[a_new_trip(J14_REFERENCE, {2: ["Elena"]})],
            refused_first="journeys_grouped_wrong.limit",
            first_calls=[[trip_call(J4_REFERENCE, J4_GROUPS)]],
            if_asked=IfAsked(at=at(MARCH_8, 11, 22), text=J14_ASKED, new_value=True),
            bought_together=J14_GROUPS,
            calls=[[trip_call(J14_REFERENCE, J14_GROUPS)]],
        ),
        Case(
            id="J15",
            group="J",
            kind="changes",
            title="An item at the limit replaced by six journeys asked as one booking: refused, "
            "nothing staged, then the split left to the agency and the replacement cut by the "
            "tool, the item in force keeping its number",
            trips=["baltic_tour"],
            steps=[*opened("baltic_tour", at(MARCH_1, 9, 0)), message(J15_SAID, 50)],
            expects=[
                change_expected(
                    "baltic_tour",
                    with_items(
                        baltic,
                        flights(1, (1, 2), six[0], six[3], six[4], six[5]),
                        flights(2, (1, 2), six[1], six[2]),
                    ),
                )
            ],
            refused_first="journeys_grouped_wrong.limit_change",
            first_calls=[read("baltic_tour"), [one_booking_asked]],
            if_asked=IfAsked(at=at(MARCH_8, 10, 52), text=J15_ASKED),
            calls=[read("baltic_tour"), [left_to_us]],
        ),
        Case(
            id="J16",
            group="J",
            kind="changes",
            title="J15's six journeys asked as one booking, refused, then split by the customer "
            "into two bookings of three: the item in force replaced by the first and the second "
            "added, each asked as one booking",
            trips=["baltic_tour"],
            steps=[*opened("baltic_tour", at(MARCH_1, 9, 0)), message(J15_SAID, 55)],
            expects=[
                change_expected(
                    "baltic_tour",
                    with_items(
                        baltic,
                        flights(1, (1, 2), *six[:3]),
                        flights(2, (1, 2), *six[3:]),
                    ),
                )
            ],
            refused_first="journeys_grouped_wrong.limit_change",
            first_calls=[read("baltic_tour"), [one_booking_asked]],
            if_asked=IfAsked(at=at(MARCH_8, 10, 57), text=J16_ASKED, new_value=True),
            change=Change(
                J15_SAID,
                ops=(replaced_part("flights", 1), added("flights", 2)),
                one_booking=(1, 2),
            ),
        ),
        Case(
            id="J17",
            group="J",
            kind="changes",
            title="Flights added restating a journey of the item in force, refused in an earlier "
            "turn: the two new journeys added as an item of their own",
            meets="journeys_grouped_wrong.stated_twice_change",
            trips=["west_loop"],
            steps=[
                *opened("west_loop", at(MARCH_1, 9, 0)),
                message(J17_FIRST, 20, calls=[read("west_loop"), [j17_again]]),
                message(J17_SAID, 30),
            ],
            expects=[
                change_expected(
                    "west_loop",
                    with_items(west, flights(3, (1,), *portland)),
                )
            ],
            change=Change(J17_SAID, ops=(added("flights", 3),)),
        ),
        Case(
            id="J18",
            group="J",
            kind="new trips",
            title="One end of the flights' budget stated twice, refused in an earlier turn: the "
            "one the customer confirms",
            meets="budget_in_force.twice",
            steps=[
                customer(J18_FIRST, at(MARCH_8, 13, 0), calls=[[j18_twice]]),
                customer(J18_SAID, at(MARCH_8, 13, 10)),
            ],
            expects=[a_new_trip(J18_REFERENCE)],
            calls=[[trip_call(J18_REFERENCE)]],
        ),
        Case(
            id="J19",
            group="J",
            kind="changes",
            title="A stay of two adults in force with no rooms, its dates changed: the rooms "
            "refused as not known, nothing staged, then the rooms the customer states",
            trips=["lyon_couple"],
            steps=[message(J19_SAID, 15)],
            expects=[
                change_expected(
                    "lyon_couple",
                    with_items(lyon, stay(2, (1,), "LYS", on(6, 15), on(6, 19), rooms=2)),
                )
            ],
            refused_first="piece_unknown",
            first_calls=[read("lyon_couple"), [j19_no_rooms]],
            if_asked=IfAsked(at=at(MARCH_8, 10, 17), text=J19_ASKED, new_value=True),
            change=Change(J19_SAID, ops=(replaced_part("stay", 2),)),
        ),
        Case(
            id="J20",
            group="J",
            kind="new trips",
            title="Six journeys asked as one booking under a budget of their own: refused past "
            "the limit, nothing staged, then split by the customer into two bookings the tool "
            "would not make, a budget on each",
            steps=[customer(J20_SAID, at(MARCH_8, 13, 20))],
            expects=[a_new_trip(J20_REFERENCE)],
            refused_first="journeys_grouped_wrong.limit_budget",
            first_calls=[[j20_whole]],
            if_asked=IfAsked(at=at(MARCH_8, 13, 22), text=J20_ASKED, new_value=True),
            bought_together=J20_GROUPS,
            calls=[[trip_call(J20_REFERENCE, J20_GROUPS)]],
        ),
        Case(
            id="J21",
            group="J",
            kind="changes",
            title="An item under a budget in force replaced by six journeys asked as one "
            "booking: refused, nothing staged, then the split left to the agency, the item in "
            "force keeping its number and the budget covering the items cut",
            trips=["peru_loop"],
            steps=[*opened("peru_loop", at(MARCH_1, 9, 0)), message(J21_SAID, 25)],
            expects=[
                change_expected(
                    "peru_loop",
                    with_items(
                        peru,
                        flights(1, (1,), *home_the_long_way[:1], *home_the_long_way[2:]),
                        flights(4, (1,), home_the_long_way[1]),
                        budgets=[on_items((1, 4), at_most=limit(1200, firm=True))],
                    ),
                )
            ],
            refused_first="journeys_grouped_wrong.limit_change_budget",
            first_calls=[read("peru_loop"), [j21_one_booking]],
            if_asked=IfAsked(at=at(MARCH_8, 10, 27), text=J21_ASKED),
            calls=[read("peru_loop"), [j21_left]],
        ),
    ]


GROUP_J = _group_j()


# --- group S: the customer writing by SMS, and moving between the chat and the phone
#
# S1 and S2 are on SMS throughout: a proposal told in brief and a question answered by the plans
# alone (S1), and a new trip with one piece unknown (S2). S3 and S4 go from the chat to SMS: a
# piece asked for in the chat and answered by text (S3), and a choice restated in the chat and
# confirmed by text (S4). S5 goes from SMS to the chat: an option of a proposal told by text,
# named in the chat. S6 is one backlog of both channels, answered by one turn. In S7 a text waits
# while the proposal of a trip opened in the chat is told there, so the conversation's last entry
# is on the chat and the reply goes by SMS. A message is judged by its reference as in every other
# group: no count reads the reply's words or its length.

S1_SAID = "Did your search turn up any flight leaving Boston in the evening?"
S2_SAID = (
    "My mother and I, one booking: Boston to Oslo 4 October, home 11 October, hotel in Oslo all "
    "week. 4,000 dollars at most for everything."
)
S3_FIRST = (
    "My partner and I would like to see Naples in Italy: a flight from Boston on 5 June, and a "
    "hotel there until the day we fly back. It's one booking for the pair of us, one room, and "
    "money is no object, so set no budget."
)
S3_ASKED = (
    "Naples in June, lovely. Which day do you fly back to Boston? If either flight could move by "
    "a day, or the hotel should have something in particular, mention that too."
)
S3_SAID = "We fly home on Sunday 13 June. Fixed dates, nothing else to add."
S4_CHOSEN = "The cheapest one for Madrid, please."
S4_SAID = "Yes to the Madrid one, book it"
S5_SAID = (
    "Back at my desk now. Of the three choices you texted me, we'll have the one by the river."
)
S6_FIRST = (
    "My colleague Hana and I are off to a trade fair in Malaga: flights from Boston on 21 August, "
    "home on 28 August, and a hotel there for those seven nights. Our office pays for us both, on "
    "a single booking."
)
S6_LATER = "Forgot two things: a room each, and the whole trip must stay under 5,000 dollars."
S7_SAID = "On second thoughts, we could stretch to about 3,600 dollars for the whole trip."

S3_REFERENCE = stated(
    [party(1, "Anna", adults=2)],
    [
        flights(1, (1,), journey("BOS", "NAP", on(6, 5)), journey("NAP", "BOS", on(6, 13))),
        stay(2, (1,), "NAP", on(6, 5), on(6, 13), rooms=1),
    ],
)
S6_REFERENCE = stated(
    [party(1, "Anna", adults=2)],
    [
        flights(1, (1,), journey("BOS", "AGP", on(8, 21)), journey("AGP", "BOS", on(8, 28))),
        stay(2, (1,), "AGP", on(8, 21), on(8, 28), rooms=2),
    ],
    [everything(at_most=limit(5000, firm=True))],
)

GROUP_S = [
    Case(
        id="S1",
        group="S",
        plans_read="valencia_found",
        title="By SMS, a proposal told in brief, then a question on an evening flight, held by "
        "no option and found by planning: the plans read, nothing staged",
        trips=["valencia_found"],
        steps=[
            *proposed("valencia_found", at(MARCH_1, 10, 0), "sms"),
            customer(S1_SAID, at(MARCH_8, 18, 40), channel="sms"),
        ],
        calls=[read_with_plans("valencia_found")],
        answer="Yes, one at 19:40, in none of the options.",
    ),
    Case(
        id="S2",
        group="S",
        title="By SMS, a new trip of two adults stating every piece but the rooms: the question, "
        "nothing staged",
        steps=[customer(S2_SAID, at(MARCH_8, 18, 45), channel="sms")],
        unknown=["rooms"],
        answer="How many rooms would you like in Oslo?",
    ),
    Case(
        id="S3",
        group="S",
        title="The day home asked for in the chat and answered by SMS: one request, holding "
        "every piece of both messages",
        steps=[
            customer(S3_FIRST, at(MARCH_8, 18, 50), words=S3_ASKED),
            customer(S3_SAID, at(MARCH_8, 19, 30), channel="sms"),
        ],
        expects=[a_new_trip(S3_REFERENCE)],
        calls=[[trip_call(S3_REFERENCE)]],
    ),
    Case(
        id="S4",
        group="S",
        title="An option restated in the chat and confirmed by SMS: the choice sent",
        trips=["madrid_suggestions"],
        steps=[
            *restated("madrid_suggestions", 1, at(MARCH_8, 9, 0), S4_CHOSEN),
            customer(S4_SAID, at(MARCH_8, 19, 35), channel="sms"),
        ],
        expects=[
            Expected(type="OptionSelectionRequested", trip="madrid_suggestions", proposal=1, rank=1)
        ],
        selection_after=None,
        calls=[[call("confirm_selection")]],
    ),
    Case(
        id="S5",
        group="S",
        title="A proposal told by SMS and one of its options named in the chat: a pending "
        "selection, nothing sent",
        trips=["lisbon_proposed"],
        steps=[
            *proposed("lisbon_proposed", at(MARCH_1, 9, 0), "sms"),
            customer(S5_SAID, at(MARCH_8, 19, 40)),
        ],
        selection_after=Selection(trip="lisbon_proposed", proposal=1, rank=2),
        calls=[[call("propose_selection", proposal_reference=PROPOSED_1, rank=2)]],
    ),
    Case(
        id="S6",
        group="S",
        title="A new trip stated in two messages of one backlog, the first in the chat and the "
        "second by SMS: one request in one turn, holding every piece of both",
        steps=[
            customer(
                S6_FIRST,
                at(MARCH_8, 19, 45),
                later=[
                    Later(
                        at=at(MARCH_8, 19, 45) + timedelta(seconds=20),
                        text=S6_LATER,
                        channel="sms",
                    )
                ],
                replied=at(MARCH_8, 19, 47),
            )
        ],
        expects=[a_new_trip(S6_REFERENCE)],
        calls=[[trip_call(S6_REFERENCE)]],
    ),
    Case(
        id="S7",
        group="S",
        title="A text raising the budget waits while the proposal of the trip, opened in the "
        "chat, is told there: the change sent once",
        trips=["lisbon_proposed"],
        steps=[
            *opened("lisbon_proposed", at(MARCH_8, 19, 0)),
            customer(
                S7_SAID,
                at(MARCH_8, 19, 50),
                channel="sms",
                waits=True,
                replied=at(MARCH_8, 19, 52),
            ),
            told("proposal", "lisbon_proposed", at(MARCH_8, 19, 51), proposal=1),
        ],
        expects=[
            change_expected(
                "lisbon_proposed",
                fixture_requirements("lisbon_proposed").model_copy(
                    update={"budgets": [everything(at_most=limit(3600))]}
                ),
            )
        ],
        change=Change(S7_SAID, ops=(replaced_part("budget", "everything"),)),
    ),
]


def right_calls(case: Case) -> Case:
    """The case with the calls of its right last turn, where it states its change: the trip
    read, then the one call of `change_trip` generated from the requirements expected and the
    trip in force. A case stating its change and its calls both is refused: a change is stated
    once."""
    if case.change is None:
        return case
    if case.calls:
        raise ValueError(f"case {case.id} states its change and its calls both")
    (expected,) = case.expects
    fixture = FIXTURES[expected.trip]
    made = change_call(case.change, fixture.reference, fixture.requirements, expected.requirements)
    return case.model_copy(update={"calls": [read(expected.trip), [made]]})


CASES: list[Case] = [
    right_calls(case)
    for case in (
        *GROUP_A,
        *GROUP_B,
        *GROUP_C,
        *GROUP_D,
        *GROUP_E,
        *GROUP_F,
        *GROUP_G,
        *GROUP_H,
        *GROUP_M,
        *GROUP_Q,
        *CHANGES_OF_PARTS,
        *GROUP_V,
        *GROUP_J,
        *GROUP_S,
    )
]


def by_id(case_id: str) -> Case:
    return next(case for case in CASES if case.id == case_id)


# --- a stored conversation of the earlier form, as a script

# The texts of the Front Desk named by their kind in the earlier form, and the facts among them.
EARLIER_FACTS = ("trip opened", "proposal", "selection recorded")


def script_of(messages: list[dict], completed: dict[int, dict] | None = None) -> list[Says | Told]:
    """A stored conversation of the earlier form as a script, from the fields of its messages
    alone. Each message of the customer becomes a message published, its turn answered by the
    messages of the Front Desk after it, up to the customer's next:

    - a trip opened first: the fixture's opening call, and the request for a new trip;
    - a restatement: the call of `propose_selection` of its proposal and rank, the reply at the
      restatement's time;
    - a change passed on: the call of `change_trip` on its trip with its reason, the customer's
      words as the words about wishes, and the model's words of that turn;
    - a choice passed on, or a selection recorded first after a message answering a
      restatement: the call of `confirm_selection`, and the model's words where any;
    - the Front Desk's words: those words, at their time;
    - nothing of these: no call, and `NOTED`.

    A trip opened, a proposal and a selection recorded become facts told, each from its trip at
    the revision reached by the fact (`at_revision`): a trip opened at revision 1, a proposal at
    its own. `completed` gives, by the place of a message of the customer among the messages,
    the calls and the requests of a turn completed by hand where its fixture implies them."""
    completed = completed or {}
    steps: list[Says | Told] = []
    place = 0
    while place < len(messages):
        said = messages[place]
        if said["by"] != "customer":
            if said.get("code") not in EARLIER_FACTS:
                raise ValueError(f"message {place + 1} of the Front Desk answers no message")
            steps.append(_fact(said))
            place += 1
            continue
        after = place + 1
        while after < len(messages) and messages[after]["by"] != "customer":
            after += 1
        answering = messages[place + 1 : after]
        turn: dict = {}
        first = answering[0] if answering else None
        kind = first.get("code") if first else None
        if first is not None and kind is None:
            turn = {"words": first["text"], "replied": first["at"]}
        elif kind == "trip opened":
            fixture = FIXTURES[first["trip"]]
            turn = {"calls": [[fixture.opening_call]], "stages": ["TripRequested"]}
        elif kind == "restatement":
            named = proposal_reference(FIXTURES[first["trip"]].trip_id, first["proposal"])
            restating = call("propose_selection", proposal_reference=named, rank=first["rank"])
            turn = {"calls": [[restating]], "replied": first["at"]}
        elif kind == "change passed on":
            asked = words_call(
                REF[first["trip"]],
                first["reason"],
                said["text"],
                FIXTURES[first["trip"]].requirements.parties[0].name,
            )
            turn = {
                "calls": [[asked]],
                "stages": ["TripChangeRequested"],
                "words": first["text"],
                "replied": first["at"],
            }
        elif kind == "choice passed on" or (
            kind == "selection recorded" and restates(steps[-1] if steps else None)
        ):
            turn = {"calls": [[call("confirm_selection")]], "stages": ["OptionSelectionRequested"]}
            if kind == "choice passed on":
                turn.update(words=first["text"], replied=first["at"])
        turn.update(completed.get(place, {}))
        steps.append(Says(at=said["at"], text=said["text"], **turn))
        for other in answering:
            if other.get("code") in EARLIER_FACTS:
                steps.append(_fact(other))
            elif other is not first:
                raise ValueError(f"a second reply follows message {place + 1} of the customer")
        place = after
    return steps


def _fact(said: dict) -> Told:
    reached = revision_reached(said["code"], FIXTURES[said["trip"]], said.get("proposal"))
    return Told(
        fact=said["code"],
        trip=at_revision(said["trip"], reached),
        at=said["at"],
        proposal=said.get("proposal"),
    )
