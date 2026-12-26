"""The Trip: the business state of one trip, its rules, and the operations changing it.

One class, whose fields are the trip's state and whose methods are its operations, one per
business action, each guarded by the checks keeping the trip consistent. The Trip decides, the
store writes, and the activator publishes: the class never meets the store, the broker, the
framework, or the model, so it is tested as plain Python, and its operations can be handed to
a model as tools. An operation called by the model (`scope_wishes` and `merge_wishes` on the
wishes, `present` and `request_clarification` on a proposal) raises `Refused`, which returns to the
model; an operation called on a request (`approve`, `reject`, `change`) answers every refusal of
its own with `TripActionRefused`; `open` answers a request breaking a rule with
`TripRequestRejected`; and `record_answer` ignores an answer to no awaited request, the request
named by the answer's `causationid`. `open` and
`change` return nothing when they accept: the fact of the request or of the change is composed
once its turn on the wishes, the scoping turn or the merge turn, has ended (`created`,
`changed`), while `approve`, `reject` and the operations on a proposal return their events.
Every operation is synchronous, so the calls of one model response run one after another in
their order.

Requirements are never edited. Each statement of them is a revision, with its time, the
customer's words given with it, the parties' words about their wishes said up to it, the wishes
read from those words, and the options rejected while it was in force, and the number of the
revision in force is a pointer. The Trip keeps one record per item: the plan request awaited,
with its brief, and the plan recorded, with the brief answered by it. An item is planned again
when its brief in force differs from the brief asked for, or when its plan holds a lapsed
offer, and for no other cause.

Once no answer is awaited, `combine` either plans items again, by the rule of
`request_planning`, or opens the proposing turn, which ends in one event: the model's accepted
`present` or `request_clarification`, or code's own proposal or question (`propose_unanswered`)
when the model's turn ends without one. The turn reads the clock once, in `combine`: every
check of the turn judges a lapsed offer at that reading.

A plan request leaves the Trip as an `Asked`: the request, its item, and its id. The request
names nothing of the Trip's: the item and the id are the Trip's own record of it. The id is the
request's event id on publication, given by the activation's `ids` before anything is
published, so the Trip records the request awaited under the id named by its answer. The three
operations making plan requests (`request_planning`, `combine`, `approve`) take `ids` for it.

The Trip and its brief are built strictly: a value handed under a name of no field is refused
by that name, never dropped. A stored Trip, and a stored plan, are loaded tolerantly by the
library's one reading (`eda.read_tolerantly`), so a row of a later build loads.
"""

import functools
from collections import Counter
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import astuple, dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Literal, get_args

from agentic_eda.contracts import binding_of
from agentic_eda.state import Refused
from pydantic import AwareDatetime, BaseModel, Field, PrivateAttr, computed_field
from travel_agency.events.booking import (
    ClarificationRequested,
    GivenUp,
    ItineraryApproved,
    Items,
    NamedParty,
    OptionSelectionRequested,
    Party,
    Pick,
    ProposalReady,
    ProposalRejected,
    ProposalRejectionRequested,
    Strength,
    Suggestion,
    TripActionRefused,
    TripChanged,
    TripChangeRequested,
    TripCreated,
    TripItem,
    TripItinerary,
    TripRequested,
    TripRequestRejected,
    TripRequirements,
    WholeTrip,
    Wish,
)
from travel_agency.events.planning import (
    Alternative,
    Child,
    Fare,
    PlanProposed,
    PlanRequested,
    PriceRange,
    Wanted,
)
from travel_agency.events.planning import Wish as PlanningWish  # booking holds a Wish of its own
from travel_agency.reference import trip_reference

from .catalogue import (
    BEST_VALUE,
    CAP,
    CHEAPEST,
    FASTEST,
    Catalogue,
    catalogue,
    computed,
    cut,
    earlier_choice,
    kept_alternatives,
    places_of,
)
from .checks import check, problems
from .combinations import LIMITS, Answers, Limits, Place, answered
from .pricing import (
    Priced,
    Rejected,
    Unpriced,
    choice_of,
    fare_code,
    fare_key,
    fare_offers,
    offer_ids,
    price,
)
from .requests import planning_wish
from .requirements import (
    LimitName,
    budget_on,
    covered,
    dates_or_rooms_changed,
    items_words,
    limit_passed,
    moved_limits,
    passed_and_unchanged,
    rooms,
    suggestions,
    wishes_stated_since,
)
from .timeline import can_line_up, days_of, links, links_of, planned_days

# An offer expiring this soon is treated as gone when deciding to plan again: it is *lapsed*.
LAPSE_MARGIN = timedelta(minutes=5)
LAPSED = "an offer of its plan lapsed"
EXPIRED = "an offer of the option chosen expired"
MOST_OPTIONS = 10
MOST_SUGGESTIONS = 5
# The label and the rationale of the one combination of a trip planned with one fare an item.
SOLE = (
    "The one option planned",
    "Each item was planned with a single fare, so this is the one combination of them.",
)

Status = Literal["new", "planning", "proposed", "awaiting clarification", "approved"]
# Why nothing is proposed: the contract's causes, declared there alone.
Cause = ClarificationRequested.model_fields["cause"].annotation
CAUSES = frozenset(get_args(Cause))


def by_cause(rule: Mapping[str, bool]) -> dict[str, bool]:
    """A rule given for every cause, each named once: a cause left out or unknown raises, so a
    cause added to the contract is given its rule where the rule is written."""
    left_out, unknown = CAUSES - set(rule), set(rule) - CAUSES
    if left_out or unknown:
        raise ValueError(
            f"a rule by cause leaves out {sorted(left_out)} and names {sorted(unknown)}"
        )
    return dict(rule)


# Whether code's question offers the first suggestion listed: for every cause but nothing
# further found, where every combination of code was rejected.
FIRST_SUGGESTION_OFFERED = by_cause(
    {
        "nothing found": True,
        "dates do not meet": True,
        "firm budget not met": True,
        "nothing further found": False,
    }
)


def now() -> datetime:
    """The Trip's clock: the Trip reads the time here and nowhere else. The tests set it."""
    return datetime.now(UTC)


class RejectedOption(BaseModel):
    """An option rejected by the customer while its revision was in force. A fare is known by
    its supplier offer ids, and a fare planned without a quote, holding none, by its code in
    the plan drawn on (`pricing.fare_key`)."""

    offers: list[list[str]] = Field(
        description="For each item, in the order of the items, the supplier offer ids of its fare."
    )
    codes: list[str] = Field(description="For each item, the code of its fare in its plan.")
    plans: list[str] = Field(description="For each item, the request id of the plan drawn on.")
    reason: str = Field(description="Why, in the customer's words.")
    rejected_at: AwareDatetime = Field(description="The time of the rejection's request event.")


class RequirementsRevision(BaseModel):
    """One statement of the requirements, with everything recorded about it."""

    number: int
    stated_at: AwareDatetime = Field(description="The time of the request event stating it.")
    reason: str | None = Field(
        description="The customer's words given with the change stating it. Null for the first."
    )
    requirements: TripRequirements
    said: list[str] = Field(
        description="The parties' words about their wishes stated up to this revision, in the "
        "order said: the first request's, then each change's new words, each without the spaces "
        "at its ends. Words of nothing but spaces are no words, and are not kept."
    )
    wishes: list[Wish] = Field(description="The wishes in force with this revision, in order.")
    rejected: list[RejectedOption] = Field(
        description="The options rejected while this revision was in force."
    )

    @property
    def rejections(self) -> list[tuple[datetime, str]]:
        """Every reason given with a rejection on this revision, once, with its time: a
        rejection's options hold it each."""
        return list(dict.fromkeys((each.rejected_at, each.reason) for each in self.rejected))


class Brief(BaseModel, extra="forbid"):
    """What a plan request asks for one item: everything that makes its plan right or wrong.

    What is wanted, a stay always with its rooms and a linked stay with the days usable by a
    combination lining up; the people counted over its parties; the price range of the one
    budget covering this item and no other; and the wishes judged on the item, then those
    judged across the trip, as planning's fields.
    """

    wanted: Wanted
    adults: int
    children: list[Child]
    price: PriceRange | None
    wishes: list[PlanningWish]


@dataclass(frozen=True)
class Asked:
    """A plan request made by the Trip, as it leaves an operation: the request, the number of
    its item, and its event id on publication, also held by its awaited record."""

    item: int
    request_id: str
    request: PlanRequested


class AwaitedRequest(BaseModel):
    """A plan request with its answer still awaited, by its event id on publication."""

    request_id: str
    brief: Brief


class RecordedPlan(BaseModel):
    """The plan recorded for an item, by its request, with the brief answered by it."""

    request_id: str
    brief: Brief


class ItemRecord(BaseModel):
    """What the Trip holds about one item's progress. No brief is kept apart from these two, so
    a brief asked for and then given up leaves no trace. A record stays when a later revision
    leaves its item out."""

    item: int
    awaited: AwaitedRequest | None = None
    plan: RecordedPlan | None = None


class Plan(BaseModel):
    """The Planner's answer to one request, recorded as a state of its own beside the Trip and
    never changed: the trip, the item, the brief asked for, and the alternatives, or none with
    planning's reason."""

    trip_id: int
    item: int
    request_id: str
    brief: Brief
    alternatives: list[Alternative]
    unavailable_reason: str | None
    note: str | None


class Proposal(BaseModel):
    """Options proposed for one revision. Its number is its place in the Trip's list, from 1."""

    requirements_revision: int
    proposed_at: AwareDatetime
    plans: list[str] = Field(description="The plans drawn on, by their request ids.")
    options: list[TripItinerary]
    codes: list[list[str]] = Field(
        description="For each option, the codes of its fares in the plans drawn on, by item."
    )
    suggestions: list[Suggestion]


class Clarification(BaseModel):
    """The open question: asked for a revision, and followed by no proposal since."""

    requirements_revision: int
    cause: Cause
    items: list[int]
    question: str
    suggestions: list[Suggestion]


class AcceptedOption(BaseModel):
    """The option accepted by the customer, by its proposal and rank, with a copy of its picks."""

    proposal: int
    rank: int
    picks: list[Pick]
    accepted_at: AwareDatetime = Field(description="The time of the selection's request event.")


class ItemAnswer(BaseModel):
    """Whether one wish applies to one item of the trip, and why."""

    item: int = Field(description="The number of the item, as the request lists it.")
    applies: bool = Field(description="True where the wish applies to this item.")
    reason: str = Field(description="Why it does or does not, in a few words.")


class ReadWish(BaseModel):
    """One wish as read from the parties' words: who asks it, how strong it is and where it
    applies."""

    wish: str = Field(description="The wish, in the parties' own words as far as possible.")
    asked_by: list[int] = Field(
        description="The numbers of the parties asking the wish, each once. At least one."
    )
    strength: Strength = Field(description="`must`, `important`, or `nice to have`.")
    scope: Literal["items", "trip"] = Field(
        description="`items` for a wish judged on each item by itself; `trip` for a wish judged "
        "only on several items together or on the whole trip."
    )
    items: list[ItemAnswer] = Field(
        description="For scope `items`: one answer for every item of the trip, each item once. For "
        "scope `trip`: an empty list."
    )


class ChangedWish(BaseModel):
    """One wish in force as it now stands, under its id. Who asks it, how strong it is and where it
    applies are stated in full, whether or not they changed."""

    id: str = Field(description="The id of a wish in force, such as w2, as the request lists it.")
    wish: str | None = Field(
        default=None,
        description="Null, which keeps the words in force, unless what the wish asks has changed: "
        "then the whole wish as it now stands, in the parties' own words as far as possible.",
    )
    asked_by: list[int] = Field(description=ReadWish.model_fields["asked_by"].description)
    strength: Strength = Field(description=ReadWish.model_fields["strength"].description)
    scope: Literal["items", "trip"] = Field(description=ReadWish.model_fields["scope"].description)
    items: list[ItemAnswer] = Field(description=ReadWish.model_fields["items"].description)


class GivenUpWish(BaseModel):
    """One wish in force not met by the option, and the parties it is not met for."""

    wish: str = Field(description="The id of a wish in force, such as w2, as the request lists it.")
    parties: list[int] = Field(
        description="The numbers of the parties asking the wish for whom the option does not meet "
        "it, each once. At least one."
    )


class Option(BaseModel):
    """One option of a proposal: a fare for every item, and what the parties read about it."""

    fares: list[str] = Field(
        description="The codes of the fares, one for every item of the trip, each as the request "
        "lists it, such as 2-03b."
    )
    label: str = Field(description="A short name of the option, for the parties to read.")
    rationale: str = Field(description="One sentence on what it trades against the others.")
    gives_up: list[GivenUpWish] = Field(
        description="Every wish in force not met by the option, one entry a wish. Empty where the "
        "option meets them all. A soft limit passed has no entry, and a downside that is no wish "
        "of the parties is told in `rationale`."
    )


@dataclass(frozen=True)
class ProposingTurn:
    """A proposing turn under way: the plans drawn on, what code found, what the turn shows,
    and the fares on offer at its one reading of the clock. Never stored, since the turn ends
    in the activation opening it."""

    plans: dict[int, Plan]  # by item
    answers: Answers | None  # None when code computed no combination for the turn
    cause: Cause | None  # why no combination is valid; None when one is, or none was computed
    items: list[int]  # the items concerned by the cause
    catalogue: Catalogue
    on_offer: dict[int, set[Place]]  # the fares on offer at the turn's one reading of the clock
    rejected: Rejected = field(default_factory=dict)  # the options rejected on these requirements


@dataclass(frozen=True)
class ScopingTurn:
    """The scoping turn due on a request: the party writing it, where the request names one.
    Never stored, since the turn ends in the activation opening the trip."""

    writer: int | None


@dataclass(frozen=True)
class MergeTurn:
    """A merge due on a change: the change's new words as the revision keeps them, or None for
    none, the items new or changed by it, and the party writing it, where the change names one.
    Never stored, since the turn ends in the activation of the change."""

    words: str | None
    items: tuple[int, ...]
    writer: int | None = None


CustomersRequest = TripChangeRequested | OptionSelectionRequested | ProposalRejectionRequested


def customers_request(*, listed: bool) -> Callable:
    """The one entry of the customer's requests about a trip: a change, a selection, a
    rejection. Another customer is refused first, so that the refusal tells nothing of the
    trip, and in the operation's own form: alone, or in a list where the operation answers with
    a list (`listed`). An answer holding no refusal clears the mark of a re-plan for lapsed
    offers, since the request is accepted."""

    def entry(operation: Callable) -> Callable:
        @functools.wraps(operation)
        def guarded(self: "Trip", request: CustomersRequest, **handed):
            if request.customer_id != self.customer_id:
                refusal = self._refused(
                    request, f"customer {request.customer_id} has no trip {self.reference}"
                )
                return [refusal] if listed else refusal
            answer = operation(self, request, **handed)
            answers = answer if listed else [answer]
            if not any(isinstance(each, TripActionRefused) for each in answers):
                self.replanned_for_lapse = False
            return answer

        return guarded

    return entry


class Trip(BaseModel, extra="forbid"):
    """One trip: its state, and its operations, each guarded by the Trip's rules. Built strictly,
    so a name of no field is refused where a Trip is built, and loaded tolerantly by the
    library."""

    schema_version: int = 1
    trip_id: int
    customer_id: int | None = Field(
        default=None, description="Null on the blank trip of a refused request."
    )
    revisions: list[RequirementsRevision] = []
    requirements_revision: int | None = Field(
        default=None, description="The number of the revision in force: a pointer."
    )
    items: list[ItemRecord] = Field(default=[], description="One record per item, by number.")
    replanned_for_lapse: bool = Field(
        default=False,
        description="Whether the Trip has planned again for lapsed offers since it last "
        "accepted a request of the customer.",
    )
    wishes_read: int = Field(
        default=0, description="How many wishes were read: a wish's id is w and its count."
    )
    proposals: list[Proposal] = []
    clarification: Clarification | None = None
    accepted: AcceptedOption | None = None
    # The scoping turn due on the running activation's request: never stored, since the turn
    # ends in the activation opening it.
    _scoping: ScopingTurn | None = PrivateAttr(default=None)
    # The merge due on the running activation's change, never stored, for the same reason.
    _merging: MergeTurn | None = PrivateAttr(default=None)
    # The proposing turn of the running activation, never stored, for the same reason.
    _proposing: ProposingTurn | None = PrivateAttr(default=None)

    # --- what the Trip holds, read

    @property
    def reference(self) -> str:
        """The trip's id as people read it."""
        return trip_reference(self.trip_id)

    @property
    def revision(self) -> RequirementsRevision | None:
        """The requirements revision in force."""
        if self.requirements_revision is None:
            return None
        return self.revisions[self.requirements_revision - 1]

    @property
    def requirements(self) -> TripRequirements | None:
        """The requirements in force."""
        return None if self.revision is None else self.revision.requirements

    @property
    def scoping_due(self) -> bool:
        """Whether the Trip waits for the parties' free text to be scoped."""
        return self._scoping is not None

    @property
    def scoping(self) -> ScopingTurn | None:
        """The scoping turn due on a request, or None."""
        return self._scoping

    @property
    def merge_due(self) -> bool:
        """Whether the Trip waits for a change's merge of the wishes."""
        return self._merging is not None

    @property
    def merging(self) -> MergeTurn | None:
        """The merge due on a change, or None."""
        return self._merging

    @property
    def awaiting(self) -> bool:
        """Whether any plan request is awaited."""
        return any(record.awaited is not None for record in self.items)

    @property
    def proposing(self) -> ProposingTurn | None:
        """The proposing turn waiting for a proposal or a question, or None."""
        return self._proposing

    @property
    def rejections(self) -> list[tuple[datetime, str]]:
        """Every reason given with a rejection of this trip, with its time, read from the
        rejected options of all its revisions: shown to every later proposing turn."""
        return list(dict.fromkeys(said for each in self.revisions for said in each.rejections))

    @property
    def approved_revision(self) -> RequirementsRevision | None:
        """The revision answered by the option accepted last, in force or not, or None where none
        was accepted. An approval puts it in force, so the words held by it were said before
        that approval, and those added by a later change since."""
        if self.accepted is None:
            return None
        return self.revisions[self.proposals[self.accepted.proposal - 1].requirements_revision - 1]

    @property
    def limits_passed_when_approved(self) -> frozenset[LimitName]:
        """The soft limits in force passed by the option accepted last and unchanged since: the
        parties said yes to that option with these limits shown as passed. Read from the option's
        `broken_limits`; empty where no option was accepted."""
        if self.accepted is None:
            return frozenset()
        _, option = self._option(self.accepted.proposal, self.accepted.rank)
        return passed_and_unchanged(self.requirements, option.broken_limits)

    @property
    def items_held_to_marks(self) -> dict[int, tuple[str, ...]]:
        """The items on which the closest combination breaks the fewest wishes, by planning's
        marks, before it keeps what was approved: those asked about since the approval, each with
        the ids of the wishes stated on it since (`wishes_stated_since`). An item whose pick
        carried a mark when it was approved is left out: the parties said yes to it so, and no
        mark names its wish. An item added since had no pick, and is held. Empty where no option
        was accepted."""
        approved = self.approved_revision
        if approved is None:
            return {}
        marked = {pick.item for pick in self.accepted.picks if pick.fare.breaks}
        since = wishes_stated_since(approved.wishes, self.revision.wishes)
        return {item: ids for item, ids in since.items() if item not in marked}

    @property
    def dates_or_rooms_changed_since_approval(self) -> bool:
        """Whether an item of the requirements approved last and of those in force asks for other
        dates or another number of rooms. Computed from the two revisions at each reading, and
        stored nowhere; false where no option was accepted."""
        approved = self.approved_revision
        if approved is None:
            return False
        return dates_or_rooms_changed(approved.requirements, self.requirements)

    def since_approval(self, revision: RequirementsRevision, at: datetime) -> bool:
        """Whether something recorded on a revision, at the time of its request's event, was said
        since the last approval: on a revision stated after the one approved, and no earlier than
        the approval. The time tells apart the revisions left behind by the approval of a past
        proposal. On the revision approved and those before it nothing is said since, whatever
        the times, as an approved trip takes no rejection."""
        approved = self.approved_revision
        if approved is None:
            raise RuntimeError("no option of the trip was approved")
        return revision.number > approved.number and at >= self.accepted.accepted_at

    @computed_field
    @property
    def status(self) -> Status:
        """The status following from what the Trip holds, in this order of precedence. Written
        into the Trip's document with its fields; a status stored in a document is ignored when
        the document is loaded, and the status is computed again."""
        approved = self.approved_revision
        if approved is not None and approved.number == self.requirements_revision:
            return "approved"
        if self.awaiting:
            return "planning"
        clarification = self.clarification
        if (
            clarification is not None
            and clarification.requirements_revision == self.requirements_revision
        ):
            return "awaiting clarification"
        if any(p.requirements_revision == self.requirements_revision for p in self.proposals):
            return "proposed"
        return "new"

    def open_items(self) -> list[int]:
        """The items open to planning and proposing: every item in force, since an item is open
        unless it holds an active reservation, and none is reserved before chapter 7. Every rule
        asking which items to plan or combine asks this function."""
        if self.requirements is None:
            return []
        return [item.item for item in self.requirements.items]

    def record(self, item: int) -> ItemRecord | None:
        """The record of one item, or None for an item never asked for."""
        return next((record for record in self.items if record.item == item), None)

    def brief(self, number: int) -> Brief:
        """An item's brief in force."""
        requirements, revision = self.requirements, self.revision
        item = next(each for each in requirements.items if each.item == number)
        parties = {party.party: party for party in requirements.parties}
        taking = [parties[part.party] for part in item.parties]
        applying = [
            w
            for w in revision.wishes
            if w.applies_to.kind == "items" and number in w.applies_to.items
        ]
        across = [w for w in revision.wishes if w.applies_to.kind == "trip"]
        return Brief(
            wanted=_wanted(requirements, item),
            adults=sum(party.adults for party in taking),
            children=_children(taking),
            price=_price_range(requirements, number),
            wishes=[planning_wish(wish) for wish in [*applying, *across]],
        )

    # --- the operations

    def open(self, request: TripRequested) -> TripRequestRejected | None:
        """Record a customer's request as the trip's first requirements, with the parties' words
        about their wishes, or say what is wrong with it. A refused request leaves the blank trip
        as it was, with no requirements. Words stated call for the scoping turn; the fact of the
        request is composed once it has ended (`created`)."""
        if self.revisions:
            raise RuntimeError(f"trip {self.trip_id} is already open")
        fields = set(TripRequirements.model_fields)
        requirements = TripRequirements.model_validate(request.model_dump(include=fields))
        reasons = [*_numbered_from_one(requirements), *problems(requirements, today=_today())]
        writer = request.written_by
        if writer is not None and writer not in _party_numbers(requirements):
            reasons.append(f"the request is written by party {writer}, absent from the trip")
        if reasons:
            return TripRequestRejected(
                conversation_id=request.conversation_id,
                customer_id=request.customer_id,
                reason="; ".join(reasons),
            )
        self.customer_id = request.customer_id
        words = _entered(request.preferences)
        said = [] if words is None else [words]
        self._put_in_force(requirements, _stated_at(request), reason=None, said=said, wishes=[])
        self._scoping = ScopingTurn(writer=writer) if said else None
        return None

    def created(self, request: TripRequested) -> TripCreated:
        """The fact of the request, with the wishes read from its words: composed once the
        scoping turn has ended, from the request opening the trip."""
        if self._scoping is not None:
            raise RuntimeError("the scoping turn has not ended: record a scope first")
        return TripCreated(
            trip_id=self.trip_id,
            customer_id=self.customer_id,
            trip_reference=self.reference,
            conversation_id=request.conversation_id,
            requirements=self.requirements,
            requirements_revision=self.requirements_revision,
            wishes=list(self.revision.wishes),
        )

    def scope_wishes(self, wishes: list[ReadWish]) -> None:
        """Record the wishes of the parties, read from their text, before the items are planned.

        `wishes` holds every wish of the text, each with the parties asking it, its strength and
        where it applies, and is empty where the text states none. Called once, with every wish in
        the one call: an accepted call ends the turn, so a wish left for a second call is lost. A
        refused call records nothing: mend what its reasons name, and call again with every wish.
        """
        # Code generates each wish's id, in the order of the call, once every wish passes.
        if self._scoping is None:
            raise Refused("the trip is not waiting for a scope: make no further call")
        requirements = self.requirements
        numbers, parties = _item_numbers(requirements), _party_numbers(requirements)
        reasons = [reason for wish in wishes for reason in _problems(wish, parties, numbers)]
        if reasons:
            raise Refused("; ".join(reasons))
        self.revision.wishes = [self._read(wish) for wish in wishes]
        self._scoping = None

    def scope_unanswered(self) -> None:
        """End a scoping turn with no accepted call: the whole free text, as the revision keeps
        it, is recorded as one wish asked by every party, judged across the trip, of ordinary
        strength, so that every plan request and the proposing turn read it all."""
        if self._scoping is None:
            raise RuntimeError("the trip is not waiting for a scope")
        self.revision.wishes = [self._whole(self.revision.said[0])]
        self._scoping = None

    def merge_wishes(
        self, added: list[ReadWish], changed: list[ChangedWish], withdrawn: list[str]
    ) -> None:
        """Bring the list of the parties' wishes up to date, before the items are planned again.

        `added` holds each wish stated by the new words and not yet in the list; code gives it its
        id. `changed` holds each wish in force altered, or judged again on the items, under its id.
        `withdrawn` holds the ids of the wishes in force that no longer stand. A wish in force
        named in none of the three stays as it is. Called once, with the three lists whole: an
        accepted call ends the turn, so a change left for a second call is lost. A refused call
        changes nothing: mend what its reasons name, and call again with the three lists whole.
        """
        # In force means after the change's steps of code. Code generates the id of each wish
        # added, in the order of the call, once the whole call passes.
        turn = self._merging
        if turn is None:
            raise Refused("the trip is not waiting for a merge: make no further call")
        requirements, in_force = self.requirements, self.revision.wishes
        numbers, parties = _item_numbers(requirements), _party_numbers(requirements)
        restated = {wish.id for wish in changed}
        named = Counter([*(wish.id for wish in changed), *withdrawn])
        reasons = []
        for each in named:
            if each not in {wish.id for wish in in_force}:
                reasons.append(f"no wish {each} is in force: name a wish by its id in the list")
            elif each in restated and each in withdrawn:
                reasons.append(f"the wish {each} is both changed and withdrawn: name it only once")
            elif named[each] > 1:
                reasons.append(f"the wish {each} is named twice: name it once")
        reasons += [
            reason for wish in [*added, *changed] for reason in _problems(wish, parties, numbers)
        ]
        if turn.items:
            for wish in in_force:
                if wish.applies_to.kind != "items" or wish.id in restated or wish.id in withdrawn:
                    continue
                reasons.append(
                    f"the wish {wish.id} is not in `changed` saying whether it applies to "
                    f"{items_words(list(turn.items))}, new or changed: name it there with an "
                    "answer for every item of the trip, or name it in `withdrawn` if it no longer "
                    "stands"
                )
        if reasons:
            raise Refused("; ".join(reasons))
        by_id = {wish.id: wish for wish in changed}
        kept = [
            self._restated(wish, by_id[wish.id]) if wish.id in by_id else wish
            for wish in in_force
            if wish.id not in withdrawn
        ]
        self.revision.wishes = [*kept, *(self._read(wish) for wish in added)]
        self._merging = None

    def merge_unanswered(self) -> None:
        """End a merge with no accepted call: the wishes stand as the change's steps left them,
        and the change's new words, if any, are recorded as one wish asked by every party, judged
        across the trip, of ordinary strength."""
        turn = self._merging
        if turn is None:
            raise RuntimeError("the trip is not waiting for a merge")
        if turn.words is not None:
            self.revision.wishes = [*self.revision.wishes, self._whole(turn.words)]
        self._merging = None

    def request_planning(
        self,
        plans: Sequence[Plan] = (),
        reason: str | None = None,
        *,
        items: Collection[int] | None = None,
        ids: Callable[[Sequence[PlanRequested]], list[str]],
    ) -> list[Asked]:
        """A plan request for every open item in need of planning, in the order of the items,
        each asked under the id given for it by `ids`, the activation's `ids_of`.

        An item with a request awaited needs one when its brief in force differs from that
        request's. An item with none awaited needs one when it has no plan, when its brief in
        force differs from the brief answered by its plan, or when its plan holds a lapsed
        offer, which is planned again once for one customer request. `plans` holds the plans
        recorded, read for the lapse of their offers. The request of an item planned again for
        its brief carries `reason`, given by the calling operation; the request of an item
        planned again for a lapsed offer says so. `ids` is called once, on the whole list, since
        it numbers the facts of one activation in the order handed.

        `items`, given by `approve` alone, names the items to plan with `reason`, and no other:
        those of a selection refused for expired offers, the customer request's one re-plan
        for lapsed offers. The Trip's mark of that re-plan is set by the planning for a lapsed
        offer, never read from a reason's words.
        """
        return self._planning(plans, reason, items, now(), ids)

    def _planning(
        self,
        plans: Sequence[Plan],
        reason: str | None,
        items: Collection[int] | None,
        at: datetime,
        ids: Callable[[Sequence[PlanRequested]], list[str]],
    ) -> list[Asked]:
        """`request_planning`, reading the lapse of an offer at the time given.

        Each request is built once, and the whole list is handed to `ids` in one call."""
        self._no_turn_of_the_wishes_open()
        by_request = {plan.request_id: plan for plan in plans}
        due, lapse = [], items is not None
        for number in self.open_items():
            brief, record = self.brief(number), self._record_of(number)
            if items is None:
                why = self._due(record, brief, by_request, at, reason)
            else:
                why = (reason or "", True) if number in items else None
            if why is None:
                continue
            said, for_lapse = why
            lapse = lapse or for_lapse
            due.append((number, record, brief, said or None))

        requests = [
            PlanRequested(
                wanted=brief.wanted,
                adults=brief.adults,
                children=brief.children,
                price=brief.price,
                wishes=brief.wishes,
                reason=said,
            )
            for _, _, brief, said in due
        ]
        given = ids(requests)
        made = []
        for (number, record, brief, _), request, request_id in zip(due, requests, given, strict=True):  # fmt: skip
            record.awaited = AwaitedRequest(request_id=request_id, brief=brief)
            made.append(Asked(number, request_id, request))
        self.replanned_for_lapse = self.replanned_for_lapse or lapse
        return made

    def record_answer(self, answer: PlanProposed) -> Plan | None:
        """Note the Planner's answer to an awaited request as its item's plan, answering the
        brief asked for, and return the Plan to create beside the Trip. The request answered
        is the one named by the answer's `causationid`, and the item is the one awaiting it:
        nothing else of the answer's envelope or of its data names them. An answer to no
        awaited request is ignored: None, and the Trip is unchanged."""
        answering = answer.attributes_.causationid
        record = next(
            (
                record
                for record in self.items
                if record.awaited is not None and record.awaited.request_id == answering
            ),
            None,
        )
        if record is None:
            return None
        brief = record.awaited.brief
        record.plan = RecordedPlan(request_id=answering, brief=brief)
        record.awaited = None
        return Plan(
            trip_id=self.trip_id,
            item=record.item,
            request_id=answering,
            brief=brief,
            alternatives=answer.alternatives,
            unavailable_reason=answer.unavailable_reason,
            note=answer.note,
        )

    @customers_request(listed=False)
    def change(self, request: TripChangeRequested) -> TripActionRefused | None:
        """Put the customer's whole revised requirements in force, with the wishes in force as
        code leaves them, or refuse with the reason.

        Refused for another customer (first, so that the refusal tells nothing of the trip),
        for requirements composed from a revision not in force, for requirements failing the
        checks of a request, for a party writing neither on the trip before the change nor
        stated by it, and for an id withdrawn naming no wish in force; a refusal changes
        nothing. Accepted on an approved trip, and the trip is then reopened. A number once
        given to a party or an item is never given to another. Requests awaited for items still
        in force are kept; those of dropped items are no longer awaited. The new words, if any,
        are added after the words said before. Then the wishes in force, in this order: a party
        removed leaves every wish, and a wish left with no party is dropped; an item removed
        leaves every wish on items, and a wish left with no item is dropped, while a wish
        judged across the trip stays; the ids withdrawn are dropped. Where the merge is due
        (new words, or an item new or changed with a wish on items in force), the Trip waits for
        it, and the fact is composed once it has ended (`changed`). An accepted change clears the
        mark of a re-plan for lapsed offers.
        """
        if request.requirements_revision != self.requirements_revision:
            reason = (
                f"the change was composed from revision {request.requirements_revision}, and "
                f"revision {self.requirements_revision} is in force"
            )
            return self._refused(request, reason)
        requirements, before = request.requirements, self.revision
        reasons = [*self._numbered_since(requirements), *problems(requirements, today=_today())]
        fixed = self._fixed_problem(requirements)
        if fixed is not None:
            reasons.append(fixed)
        writer = request.written_by
        writing = {*_party_numbers(before.requirements), *_party_numbers(requirements)}
        if writer is not None and writer not in writing:
            reasons.append(
                f"the change is written by party {writer}, neither on the trip before it nor "
                f"stated by it"
            )
        in_force = {wish.id for wish in before.wishes}
        for named in dict.fromkeys(request.withdrawn_wishes):
            if named not in in_force:
                reasons.append(f"no wish {named} is in force")
        if reasons:
            return self._refused(request, "; ".join(reasons))
        wishes = _kept(before.wishes, before.requirements, requirements, request.withdrawn_wishes)
        numbers = set(_item_numbers(requirements))
        for record in self.items:
            if record.item not in numbers:
                record.awaited = None
        words = _entered(request.preferences)
        said = [*before.said] if words is None else [*before.said, words]
        stated_at, reason = _stated_at(request), request.reason
        self._put_in_force(requirements, stated_at, reason=reason, said=said, wishes=wishes)
        new = _new_or_changed(before.requirements, requirements)
        on_items = any(wish.applies_to.kind == "items" for wish in wishes)
        if words is not None or (new and on_items):
            self._merging = MergeTurn(words=words, items=tuple(new), writer=request.written_by)
        return None

    def changed(self) -> TripChanged:
        """The fact of a change, with the wishes in force: composed once the merge, where it was
        due, has ended."""
        self._no_turn_of_the_wishes_open()
        revision = self.revision
        return TripChanged(
            trip_id=self.trip_id,
            customer_id=self.customer_id,
            requirements=revision.requirements,
            requirements_revision=self.requirements_revision,
            wishes=list(revision.wishes),
            reason=revision.reason,
        )

    def combine(
        self,
        plans: Sequence[Plan],
        *,
        ids: Callable[[Sequence[PlanRequested]], list[str]],
        cap: int = CAP,
        limits: Limits = LIMITS,
    ) -> list[Asked | ProposalReady | ClarificationRequested]:
        """Go on from the plans of the open items, once no answer is awaited: plan items
        again, each request asked under the id given by `ids`, or propose.

        First the rule of `request_planning`: an item whose brief in force differs from the
        brief answered by its plan, and, where the Trip has not planned again for lapsed offers
        since it last accepted a request of the customer, an item whose plan holds a lapsed
        offer, is planned again, and nothing is combined. Otherwise every plan answers its brief in
        force, and a fare with a lapsed offer is left out where its item has a fare with none,
        and used as it is where the item has no other. The clock is read once, here: the turn
        judges a lapsed offer at this reading. When every item has one alternative of one fare
        and that combination is valid: a proposal at once, or code's question when it was
        rejected. Otherwise the proposing turn opens, and the list is empty: the Trip waits
        for `present` or `request_clarification`, or for `propose_unanswered`. The builds of
        code's answers run here, so the agent runs this operation off the event loop.
        """
        self._no_turn_of_the_wishes_open()
        if self.awaiting:
            raise RuntimeError("an answer is awaited: the trip waits for it before combining")
        if self.status == "approved":
            raise RuntimeError("the trip is approved: nothing is combined")
        at = now()
        again = self._planning(plans, None, None, at, ids)
        if again:
            return again
        drawn = self._drawn(plans)
        offer = self._on_offer(drawn, at)
        alternatives = {item: plan.alternatives for item, plan in drawn.items()}
        sole = self._sole(drawn, offer)
        if sole is not None:
            return [sole]
        picks = self._earlier_picks()
        earlier = earlier_choice(picks, alternatives, offer)
        # Code reads no word, so after a rejection it cannot tell which picks were spoken
        # against, and the closest combination would still hold them: none is computed.
        kept_to = [] if self.revision.rejected else picks
        not_held = self.limits_passed_when_approved if kept_to else frozenset()
        held_to_marks = self.items_held_to_marks if kept_to else {}
        on_any_days = self.dates_or_rooms_changed_since_approval

        def request_alone() -> dict[int, set[Place]]:
            return places_of(cut(offer, cap=cap, kept=kept_alternatives(earlier)))

        requirements = self.requirements
        found = answered(
            requirements,
            alternatives,
            among=offer,
            earlier=kept_to,
            on_any_days=on_any_days,
            not_held=not_held,
            held_to_marks=held_to_marks,
            fallback=request_alone,
            limits=limits,
        )
        examined = offer if found is None or found.in_full else request_alone()
        cause, items = self._cause(drawn, found, examined)
        rejected = self._rejected(drawn)
        listed = suggestions(
            requirements,
            wishes=self.revision.wishes,
            nearest_sums=found.nearest.sums if cause == "firm budget not met" else None,
            check=self._suggestion_problem,
        )
        combinations = computed(
            found,
            requirements=requirements,
            plans=alternatives,
            on_offer=offer,
            rejected=rejected,
            earlier=kept_to,
            on_any_days=on_any_days,
            held_to_marks=held_to_marks,
        )
        shown = catalogue(
            on_offer=offer, cap=cap, suggestions=listed, computed=combinations, earlier=earlier
        )
        self._proposing = ProposingTurn(drawn, found, cause, items, shown, offer, rejected)
        return []

    def present(self, options: list[Option], suggestions: Sequence[str] = ()) -> ProposalReady:
        """Propose options to the parties, with the suggestions worth their thought.

        `options` holds the options, best first. Code adds up the total of each one and states
        every soft limit passed by it, with the distance, so no text of an option gives a sum.
        `suggestions` names suggestions of the request's list by their codes, such as S1, and may be
        left out. An accepted call ends the turn. A refused call proposes nothing: mend what its
        reasons name, and call again with the whole proposal.
        """
        # A code of a fare on offer but cut by the cap is refused too, as naming no fare shown.
        # The docstring above is the tool's description sent to the model, which is shown no
        # such code, so the description leaves the case out.
        turn = self._turn()
        reasons = []
        if not 1 <= len(options) <= MOST_OPTIONS:
            reasons.append(f"a proposal holds one to {MOST_OPTIONS} options, not {len(options)}")
        priced, seen = [], {}
        for rank, option in enumerate(options, 1):
            fares = tuple(sorted(_written(code) for code in option.fares))
            if fares in seen:
                reasons.append(f"option {rank} is option {seen[fares]} again: present it once")
                continue
            seen[fares] = rank
            found = self._price(
                option.fares, turn.plans, turn.on_offer, shown=places_of(turn.catalogue.shown)
            )
            if isinstance(found, Priced):
                priced.append(found)
            else:
                reasons += [f"option {rank}: {reason}" for reason in found.reasons]
        for rank, option in enumerate(options, 1):
            faults = _given_up_problems(option.gives_up, self.revision.wishes)
            reasons += [f"option {rank}: {fault}" for fault in faults]
        named = self._suggestions(turn, suggestions, reasons)
        if reasons:
            raise Refused("; ".join(reasons))
        itineraries = [
            self._itinerary(rank, option.label, option.rationale, option.gives_up, found, turn)
            for rank, (option, found) in enumerate(zip(options, priced, strict=True), 1)
        ]
        return self._proposed(turn, itineraries, priced, named)

    def request_clarification(
        self, question: str, suggestions: Sequence[str] = ()
    ) -> ClarificationRequested:
        """Ask the parties a question in place of proposing options.

        Permitted where no combination can be shown, where code computed no combination for the
        turn, and after a rejection on the requirements in force. In any other turn options are
        presented. `question` is the question, for the parties to read. `suggestions` names
        suggestions of the request's list by their codes, such as S1, and may be left out. Code
        records the cause and the items concerned. An accepted call ends the turn. A refused call
        asks nothing: do what its reasons say.
        """
        turn = self._turn()
        reasons = []
        valid = turn.answers is not None and turn.answers.valid
        if valid and not self.revision.rejected:
            reasons.append(
                "a valid combination exists and no option of these requirements was rejected, "
                "so present options in place of a question"
            )
        named = self._suggestions(turn, suggestions, reasons)
        if reasons:
            raise Refused("; ".join(reasons))
        cause, items = turn.cause, turn.items
        if cause is None:
            cause, items = "nothing further found", self.open_items()
        return self._asked(turn, cause, items, question, named)

    def propose_unanswered(self) -> ProposalReady | ClarificationRequested:
        """End a proposing turn with no accepted call: code's own proposal or question.

        Where a combination is valid, code presents up to three of its combinations (the
        cheapest, the fastest, the one of best-value fares), each under the name of every
        measure answered by it, leaving out any rejected, with no wish given up and no
        suggestion, and with a rationale saying that they were chosen by rule; with none left,
        code's question with the cause `nothing further found`. On a reopened trip neither the
        earlier choice nor the combination closest to it is presented: the rule finding it reads
        no word of the customer, so it is offered only where a model reads them. Where none is
        valid, code's question naming the cause, with the first suggestion listed where there
        is one. Where code computed no combination for the turn, code's question with the cause
        `nothing further found` unless an item has nothing found, and saying that the trip was
        too large to examine in full. A lapsed offer is judged at the turn's one reading of the
        clock, in `combine`.
        """
        turn = self._proposing
        if turn is None:
            raise RuntimeError("the trip is not waiting for a proposal")
        if turn.answers is not None and turn.answers.valid:
            by_rule = computed(
                turn.answers,
                requirements=self.requirements,
                plans={item: plan.alternatives for item, plan in turn.plans.items()},
                on_offer=turn.on_offer,
                rejected=self._rejected(turn.plans),
                measures=(CHEAPEST, FASTEST, BEST_VALUE),
            )
            if by_rule:
                itineraries = [
                    self._itinerary(rank, *_by_rule(each.names), [], each.priced, turn)
                    for rank, each in enumerate(by_rule, 1)
                ]
                return self._proposed(turn, itineraries, [each.priced for each in by_rule], [])
        cause, items = turn.cause, turn.items
        if cause is None:
            cause, items = "nothing further found", self.open_items()
        first = turn.catalogue.suggestions[:1] if FIRST_SUGGESTION_OFFERED[cause] else ()
        named = [listed.suggestion for listed in first]
        return self._asked(turn, cause, items, self._question(turn, cause, items, named), named)

    @customers_request(listed=True)
    def approve(
        self,
        request: OptionSelectionRequested,
        *,
        ids: Callable[[Sequence[PlanRequested]], list[str]],
    ) -> list[ItineraryApproved | TripActionRefused | Asked]:
        """Accept an option of a proposal, current or past, or refuse with the reason.

        Refused for another customer (first), on an approved trip, for a proposal or a rank
        unknown, and for an option holding an expired offer: then, on a current proposal with
        no request awaited, the items of the option with expired offers are planned again in
        the same activation, and no other, as the request's one re-plan for lapsed offers.
        Any other refusal changes nothing. An option accepted puts its proposal's requirements
        in force, copies its picks, records the request's time, stops awaiting every request, and
        closes the open question.
        The list holds the answer first, then any plan requests, asked under the ids given by
        `ids`.
        """
        refusal = self._guarded(request)
        if refusal is not None:
            return [refusal]
        found = self._option(request.proposal, request.rank)
        if isinstance(found, str):
            return [self._refused(request, found)]
        proposal, option = found
        expired = self._expired(option)
        if expired:
            reason = (
                f"option {option.rank} of proposal {self._reference(request.proposal)} holds "
                f"an offer expired for {items_words(expired)}"
            )
            current = proposal.requirements_revision == self.requirements_revision
            if not current or self.awaiting:
                return [self._refused(request, reason)]
            refusal = self._refused(request, f"{reason}, now planned again")
            return [refusal, *self.request_planning(reason=EXPIRED, items=expired, ids=ids)]
        accepted_at = _stated_at(request)
        self.requirements_revision = proposal.requirements_revision
        for record in self.items:
            record.awaited = None
        self.accepted = AcceptedOption(
            proposal=request.proposal,
            rank=option.rank,
            picks=list(option.picks),
            accepted_at=accepted_at,
        )
        self.clarification = None
        return [
            ItineraryApproved(
                trip_id=self.trip_id,
                customer_id=self.customer_id,
                proposal=request.proposal,
                proposal_reference=self._reference(request.proposal),
                rank=option.rank,
                requirements_revision=self.requirements_revision,
            )
        ]

    @customers_request(listed=False)
    def reject(self, request: ProposalRejectionRequested) -> ProposalRejected | TripActionRefused:
        """Reject every option of the current proposal, or refuse with the reason.

        Refused for another customer (first), on an approved trip, for a proposal unknown or
        past, and while plan requests are awaited; a refusal changes nothing. Records the
        proposal's options as rejected on the revision in force, each fare by its offer ids,
        its code and its plan, with the customer's reason and the request's time; the same
        activation then combines.
        """
        refusal = self._guarded(request)
        if refusal is not None:
            return refusal
        if not 1 <= request.proposal <= len(self.proposals):
            return self._refused(
                request, f"trip {self.reference} has no proposal {request.proposal}"
            )
        proposal = self.proposals[request.proposal - 1]
        if proposal.requirements_revision != self.requirements_revision:
            reason = (
                f"proposal {self._reference(request.proposal)} answers revision "
                f"{proposal.requirements_revision}, and revision {self.requirements_revision} "
                f"is in force"
            )
            return self._refused(request, reason)
        if self.awaiting:
            return self._refused(request, f"trip {self.reference} is being planned")
        at = _stated_at(request)
        for option, codes in zip(proposal.options, proposal.codes, strict=True):
            picks = sorted(option.picks, key=lambda pick: pick.item)
            self.revision.rejected.append(
                RejectedOption(
                    offers=[list(offer_ids(pick.fare)) for pick in picks],
                    codes=list(codes),
                    plans=list(proposal.plans),
                    reason=request.reason,
                    rejected_at=at,
                )
            )
        return ProposalRejected(
            trip_id=self.trip_id,
            customer_id=self.customer_id,
            proposal=request.proposal,
            reason=request.reason,
        )

    # --- the proposing turn's own steps

    def _drawn(self, plans: Sequence[Plan]) -> dict[int, Plan]:
        """The plan of each open item, checking that every plan answers its item's brief in
        force, as it does once the rule of `request_planning` plans nothing."""
        by_request = {plan.request_id: plan for plan in plans}
        drawn = {}
        for item in self.open_items():
            record = self.record(item)
            if record is None or record.plan is None or record.plan.brief != self.brief(item):
                raise RuntimeError(f"item {item} has no plan answering its brief in force")
            plan = by_request.get(record.plan.request_id)
            if plan is None:
                raise LookupError(
                    f"the plan of request {record.plan.request_id} was not handed over"
                )
            drawn[item] = plan
        return drawn

    def _on_offer(self, drawn: Mapping[int, Plan], at: datetime) -> dict[int, set[Place]]:
        """The fares on offer, by open item and place: those with no lapsed offer, or every
        fare of an item with no other."""
        offer = {}
        for item in self.open_items():
            plan = drawn[item]
            every = {
                (place, fare_place)
                for place, alternative in enumerate(plan.alternatives)
                for fare_place in range(len(alternative.fares))
            }
            fresh = {
                (place, fare_place)
                for place, fare_place in every
                if not _fare_lapsed(plan.alternatives[place].fares[fare_place], at)
            }
            offer[item] = fresh or every
        return offer

    def _price(
        self,
        codes: Sequence[str],
        drawn: Mapping[int, Plan],
        offer: Mapping[int, set[Place]],
        shown: Mapping[int, set[Place]] | None = None,
    ) -> Priced | Unpriced:
        """A combination priced on the plans drawn on, by the one rule of `pricing.py`; where
        `shown` is given, a fare on offer but not shown is refused."""
        return price(
            codes,
            requirements=self.requirements,
            plans={item: plan.alternatives for item, plan in drawn.items()},
            on_offer=offer,
            rejected=self._rejected(drawn),
            shown=shown,
        )

    def _rejected(self, drawn: Mapping[int, Plan]) -> Rejected:
        """The options rejected on the requirements in force, each fare as `pricing.fare_key`
        knows it. A fare planned without a quote is known by its code in its plan alone, so an
        option holding one of a plan no longer drawn on names no fare on offer and is left
        out."""
        drawing = {plan.request_id for plan in drawn.values()}
        found = {}
        for option in self.revision.rejected:
            fares = list(zip(option.offers, option.codes, option.plans, strict=True))
            if any(not ids and plan not in drawing for ids, _, plan in fares):
                continue
            found[tuple(fare_key(ids, code) for ids, code, _ in fares)] = option.reason
        return found

    def _sole(
        self, drawn: Mapping[int, Plan], offer: Mapping[int, set[Place]]
    ) -> ProposalReady | ClarificationRequested | None:
        """The shortcut: where every item has one alternative of one fare, the proposal of that
        combination when it is valid, or code's question when it was rejected. None otherwise,
        and when that combination is not valid."""
        if any(
            len(plan.alternatives) != 1 or len(plan.alternatives[0].fares) != 1
            for plan in drawn.values()
        ):
            return None
        codes = [fare_code(item, 0, 0) for item in drawn]
        turn = ProposingTurn(dict(drawn), None, None, [], Catalogue((), (), (), ()), dict(offer))
        found = self._price(codes, drawn, offer)
        if isinstance(found, Priced):
            label, rationale = SOLE
            itinerary = self._itinerary(1, label, rationale, [], found, turn)
            return self._proposed(turn, [itinerary], [found], [])
        alternatives = {item: plan.alternatives for item, plan in drawn.items()}
        unrejected = price(
            codes,
            requirements=self.requirements,
            plans=alternatives,
            on_offer=offer,
            rejected={},
        )
        if not isinstance(unrejected, Priced):
            return None
        question = (
            "The one combination planned was rejected, and no other option was found for these "
            "requirements. What would you like to change?"
        )
        return self._asked(turn, "nothing further found", self.open_items(), question, [])

    def _cause(
        self, drawn: Mapping[int, Plan], found: Answers | None, examined: Mapping[int, set[Place]]
    ) -> tuple[Cause | None, list[int]]:
        """Why no combination is valid, and the items concerned, in the order of precedence:
        nothing found, dates do not meet, firm budget not met. None where a combination is
        valid, and where code computed none and every item has alternatives."""
        empty = [item for item, plan in drawn.items() if not plan.alternatives]
        if empty:
            return "nothing found", empty
        if found is None or found.valid:
            return None, []
        if found.nearest is None:
            return "dates do not meet", self._apart(drawn, examined)
        requirements = self.requirements
        moved = moved_limits(requirements, found.nearest.sums)
        items = {
            item
            for move in moved.moves
            for item in covered(budget_on(requirements, move.coverage), requirements)
        }
        return "firm budget not met", sorted(items)

    def _apart(self, drawn: Mapping[int, Plan], examined: Mapping[int, set[Place]]) -> list[int]:
        """The items whose dates do not meet: each stay with no choice of days lining up with
        its linked flights, with those flights; where every stay lines up alone, every stay
        and its linked flights. Each stay is judged by `timeline.can_line_up`, its work growing
        with the choices and not with their product."""
        found = links(self.requirements)
        days = {
            item: {days_of(drawn[item].alternatives[place].offered) for place, _ in places}
            for item, places in examined.items()
        }
        by_number = {item.item: item for item in self.requirements.items}
        apart, linked = set(), set()
        for number in self.open_items():
            stay = by_number[number]
            if stay.wanted.kind != "stay":
                continue
            stay_links = links_of(found, number)
            together = [number, *sorted({link.flights for link in stay_links})]
            linked.update(together)
            if not can_line_up(stay, stay_links, days):
                apart.update(together)
        return sorted(apart or linked)

    def _suggestion_problem(self, requirements: TripRequirements) -> str | None:
        """Why a suggestion may not be listed: the checks of a request, and from chapter 7 an
        item not open altered."""
        return check(requirements, today=_today()) or self._fixed_problem(requirements)

    def _fixed_problem(self, requirements: TripRequirements) -> str | None:
        """Every item in force and not open is kept as it is, with its parties: none before
        chapter 7, where an item holding an active reservation is not open."""
        if self.requirements is None:
            return None
        kept = {item.item: item for item in requirements.items}
        for item in self.requirements.items:
            if item.item in self.open_items():
                continue
            after = kept.get(item.item)
            if after != item or _parties(requirements, after) != _parties(self.requirements, item):
                return f"item {item.item} is not open to change, so it is kept as it is"
        return None

    def _earlier_picks(self) -> list[Pick]:
        """On a reopened trip, the picks of the earlier choice for the open items in force."""
        if self.accepted is None or self.status == "approved":
            return []
        open_items = self.open_items()
        return [pick for pick in self.accepted.picks if pick.item in open_items]

    def _turn(self) -> ProposingTurn:
        if self._proposing is None:
            raise Refused("the trip is not waiting for a proposal: make no further call")
        return self._proposing

    def _suggestions(
        self, turn: ProposingTurn, codes: Sequence[str], reasons: list[str]
    ) -> list[Suggestion]:
        """The suggestions named by their codes, adding a reason for each code not listed."""
        if len(codes) > MOST_SUGGESTIONS:
            reasons.append(f"at most {MOST_SUGGESTIONS} suggestions are named, not {len(codes)}")
        named = []
        for code in codes:
            suggestion = turn.catalogue.suggestion(code.strip())
            if suggestion is None:
                reasons.append(f"{code} is no suggestion of the list: name only codes listed")
            else:
                named.append(suggestion)
        return named

    def _itinerary(
        self,
        rank: int,
        label: str,
        rationale: str,
        gives_up: Sequence[GivenUpWish],
        found: Priced,
        turn: ProposingTurn,
    ) -> TripItinerary:
        """An option of a proposal: a copy of each fare picked, the fare's `breaks` holding its
        alternative's too, and of each wish given up, with the names of its parties; the total
        and the soft limits passed are computed by code."""
        picks = []
        for choice in found.choices:
            alternative = turn.plans[choice.item].alternatives[choice.alternative]
            fare = alternative.fares[choice.fare]
            breaks = [*alternative.breaks, *fare.breaks]
            picks.append(
                Pick(
                    item=choice.item,
                    offered=alternative.offered,
                    fare=fare.model_copy(update={"breaks": breaks}),
                )
            )
        return TripItinerary(
            rank=rank,
            label=label,
            rationale=rationale,
            picks=picks,
            total=found.total,
            gives_up=[self._given_up(entry) for entry in gives_up],
            broken_limits=found.broken_limits(),
        )

    def _given_up(self, entry: GivenUpWish) -> GivenUp:
        """A wish given up as the contract holds it: a copy of the wish in force, and each party
        with its name in the requirements in force."""
        wishes = {wish.id: wish for wish in self.revision.wishes}
        names = {party.party: party.name for party in self.requirements.parties}
        return GivenUp(
            wish=wishes[entry.wish].model_copy(deep=True),
            parties=[NamedParty(party=number, name=names[number]) for number in entry.parties],
        )

    def _proposed(
        self,
        turn: ProposingTurn,
        itineraries: list[TripItinerary],
        priced: Sequence[Priced],
        named: list[Suggestion],
    ) -> ProposalReady:
        """Record a proposal for the requirements in force, ending the turn: each option
        with the codes of its fares, as `priced` holds them."""
        self.proposals.append(
            Proposal(
                requirements_revision=self.requirements_revision,
                proposed_at=now(),
                plans=[turn.plans[item].request_id for item in sorted(turn.plans)],
                options=itineraries,
                codes=[list(found.codes) for found in priced],
                suggestions=named,
            )
        )
        self.clarification = None
        self._proposing = None
        number = len(self.proposals)
        return ProposalReady(
            trip_id=self.trip_id,
            customer_id=self.customer_id,
            proposal=number,
            proposal_reference=self._reference(number),
            requirements_revision=self.requirements_revision,
            itineraries=itineraries,
            suggestions=named,
        )

    def _asked(
        self,
        turn: ProposingTurn,
        cause: Cause,
        items: list[int],
        question: str,
        named: list[Suggestion],
    ) -> ClarificationRequested:
        """Record the open question for the requirements in force, ending the turn."""
        self.clarification = Clarification(
            requirements_revision=self.requirements_revision,
            cause=cause,
            items=list(items),
            question=question,
            suggestions=named,
        )
        self._proposing = None
        return ClarificationRequested(
            trip_id=self.trip_id,
            customer_id=self.customer_id,
            requirements_revision=self.requirements_revision,
            cause=cause,
            items=list(items),
            question=question,
            suggestions=named,
        )

    def _question(
        self, turn: ProposingTurn, cause: Cause, items: list[int], named: list[Suggestion]
    ) -> str:
        """Code's question: the cause in words, with the suggestion offered."""
        requirements = self.requirements
        if cause == "nothing found":
            said = [
                f"Nothing was found for item {item}: "
                f"{str(turn.plans[item].unavailable_reason).rstrip().rstrip('.')}."
                for item in items
            ]
        elif cause == "dates do not meet":
            said = [f"No choice of dates lines up for {items_words(items)}."]
        elif cause == "firm budget not met":
            nearest = turn.answers.nearest
            passed = [
                limit_passed(budget_on(requirements, move.coverage), move.end, move.amount)
                for move in moved_limits(requirements, nearest.sums).moves
            ]
            said = [
                "No trip found keeps within every firm limit.",
                f"The nearest passes {'; '.join(passed)}.",
            ]
        elif cause == "nothing further found":
            if self.revision.rejected:
                said = ["No other option was found for these requirements."]
            else:
                said = ["No option was found among the alternatives examined."]
        else:
            raise ValueError(f"code's question names no cause {cause!r}")
        if turn.answers is None or not turn.answers.in_full:
            said.insert(0, "The trip was too large to examine in full, so only part of it was.")
        if named:
            said.append(f"A change is suggested: {named[0].summary}")
        said.append("What would you like to change?")
        return " ".join(said)

    # --- selections and rejections, their own steps

    def _guarded(
        self, request: OptionSelectionRequested | ProposalRejectionRequested
    ) -> TripActionRefused | None:
        """The guard of a selection and of a rejection, after the refusal of another customer at
        their entry (`customers_request`): an approved trip."""
        if self.status == "approved":
            return self._refused(request, f"trip {self.reference} is approved")
        return None

    def _option(self, proposal: int, rank: int) -> tuple[Proposal, TripItinerary] | str:
        """A proposal's option, or why it is unknown."""
        if not 1 <= proposal <= len(self.proposals):
            return f"trip {self.reference} has no proposal {proposal}"
        found = self.proposals[proposal - 1]
        option = next((each for each in found.options if each.rank == rank), None)
        if option is None:
            return f"proposal {self._reference(proposal)} has no option {rank}"
        return found, option

    def _expired(self, option: TripItinerary) -> list[int]:
        """The items of an option holding an expired offer, its validity passed, read on the
        items open to planning alone: an item in force and not open is never read."""
        at = now()
        not_open = set(_item_numbers(self.requirements)) - set(self.open_items())
        return [
            pick.item
            for pick in option.picks
            if pick.item not in not_open
            and any(offer.valid_until <= at for offer in fare_offers(pick.fare))
        ]

    def _reference(self, proposal: int) -> str:
        """A proposal as people read it: the trip reference, a dash, and its number."""
        return f"{self.reference}-{proposal}"

    # --- the Trip's own steps

    def _put_in_force(
        self,
        requirements: TripRequirements,
        stated_at: datetime,
        *,
        reason: str | None,
        said: list[str],
        wishes: list[Wish],
    ) -> None:
        """Add a revision and put it in force."""
        revision = RequirementsRevision(
            number=len(self.revisions) + 1,
            stated_at=stated_at,
            reason=reason,
            requirements=requirements,
            said=said,
            wishes=wishes,
            rejected=[],
        )
        self.revisions.append(revision)
        self.requirements_revision = revision.number

    def _read(self, wish: ReadWish) -> Wish:
        """A wish read by the model, under the next id never used in the trip."""
        return Wish(
            id=self._next_id(),
            words=wish.wish,
            asked_by=sorted(wish.asked_by),
            applies_to=_applies_to(wish),
            strength=wish.strength,
        )

    def _restated(self, wish: Wish, stated: ChangedWish) -> Wish:
        """A wish in force as the model states it now, under its id: its words kept where the
        model gives none."""
        return Wish(
            id=wish.id,
            words=wish.words if stated.wish is None else stated.wish,
            asked_by=sorted(stated.asked_by),
            applies_to=_applies_to(stated),
            strength=stated.strength,
        )

    def _whole(self, words: str) -> Wish:
        """Words read by no model: one wish of every party, judged across the trip, of ordinary
        strength, under the next id never used in the trip."""
        return Wish(
            id=self._next_id(),
            words=words,
            asked_by=sorted(_party_numbers(self.requirements)),
            applies_to=WholeTrip(kind="trip"),
            strength="important",
        )

    def _next_id(self) -> str:
        self.wishes_read += 1
        return f"w{self.wishes_read}"

    def _no_turn_of_the_wishes_open(self) -> None:
        if self._scoping is not None:
            raise RuntimeError("the scoping turn has not ended: record a scope first")
        if self._merging is not None:
            raise RuntimeError("the merge turn has not ended: record a merge first")

    def _due(
        self,
        record: ItemRecord,
        brief: Brief,
        plans: dict[str, Plan],
        at: datetime,
        reason: str | None,
    ) -> tuple[str, bool] | None:
        """Why an item is planned now, and whether for a lapsed offer: the calling operation's
        reason for a brief changed (empty when it gives none, and for a first request), or the
        lapse of an offer. None when the item is not planned."""
        asked = record.awaited.brief if record.awaited is not None else None
        if asked is None and record.plan is not None:
            asked = record.plan.brief
        if asked is not None and asked != brief:
            return reason or "", False
        if record.awaited is not None:
            return None
        if record.plan is None:
            return "", False
        if self.replanned_for_lapse:
            return None
        plan = plans.get(record.plan.request_id)
        if plan is None:
            raise LookupError(f"the plan of request {record.plan.request_id} was not handed over")
        return (LAPSED, True) if lapsed(plan, at) else None

    def _record_of(self, item: int) -> ItemRecord:
        """The record of one item, made when the item is first asked for."""
        record = self.record(item)
        if record is None:
            record = ItemRecord(item=item)
            self.items = sorted([*self.items, record], key=lambda each: each.item)
        return record

    def _numbered_since(self, requirements: TripRequirements) -> list[str]:
        """A change keeps the numbers in force and gives a new party or item the next number
        never used in any revision of the trip."""
        reasons = []
        for kind, read in (("party", _party_numbers), ("item", _item_numbers)):
            used = {n for revision in self.revisions for n in read(revision.requirements)}
            in_force = set(read(self.requirements))
            following = max(used, default=0) + 1
            new = sorted(set(read(requirements)) - in_force)
            for n in (n for n in new if n in used):
                reasons.append(
                    f"{kind} {n} was given before and is no longer in force: a new {kind} "
                    f"takes number {following}"
                )
            fresh = [n for n in new if n not in used]
            for expected, given in zip(range(following, following + len(fresh)), fresh):
                if expected != given:
                    reasons.append(
                        f"a new {kind} takes the next number never used, {expected}, not {given}"
                    )
                    break
        return reasons

    def _refused(
        self,
        request: TripChangeRequested | OptionSelectionRequested | ProposalRejectionRequested,
        reason: str,
    ) -> TripActionRefused:
        """A refusal of a request, sent to the customer asking and naming the type of the
        request refused. The one constructor of a refusal: the type is read from the request
        itself, so no refusal names another request."""
        return TripActionRefused(
            trip_id=self.trip_id,
            customer_id=request.customer_id,
            reason=reason,
            request_type=binding_of(request).type,
        )


def lapsed(plan: Plan, at: datetime) -> bool:
    """Whether a plan holds an offer expired, or expiring within five minutes, at a time."""
    return any(
        _fare_lapsed(fare, at) for alternative in plan.alternatives for fare in alternative.fares
    )


def _fare_lapsed(fare: Fare, at: datetime) -> bool:
    return any(offer.valid_until <= at + LAPSE_MARGIN for offer in fare_offers(fare))


def _parties(requirements: TripRequirements, item: TripItem | None) -> list[Party]:
    """The parties of an item, with their people."""
    if item is None:
        return []
    taking = {part.party for part in item.parties}
    return [party for party in requirements.parties if party.party in taking]


def _written(code: str) -> str:
    """A fare's code as `pricing.fare_code` writes it, so that two ways of writing one fare
    are one fare; anything not a code, as given."""
    choice = choice_of(code)
    return code.strip() if choice is None else fare_code(*astuple(choice))


def _by_rule(names: Sequence[str]) -> tuple[str, str]:
    """The label and the rationale of a combination presented by code."""
    said = " and ".join(names)
    rationale = f"Chosen by rule as {said}: the parties' wishes were not weighed."
    return said[0].upper() + said[1:], rationale


def _today() -> date:
    return now().date()


def _stated_at(request: TripRequested | CustomersRequest) -> datetime:
    """The time of the request's event, so that a redelivery records the same value. Both
    brokers always state it, so an event stating none is malformed."""
    attributes = request.attributes_
    if attributes is None or attributes.time is None:
        raise ValueError("the request event states no time")
    return attributes.time


def _wanted(requirements: TripRequirements, item: TripItem) -> Wanted:
    """What a plan request asks for: a stay with its rooms and the days usable by a combination
    lining up (a range field left out where it is the day asked for); flights as wanted."""
    wanted = item.wanted
    if wanted.kind == "flights":
        return wanted
    days = planned_days(requirements, links(requirements), item.item)
    return wanted.model_copy(
        update={
            "rooms": rooms(item),
            "earliest_check_in": _unless(days.earliest_check_in, wanted.check_in),
            "latest_check_in": _unless(days.latest_check_in, wanted.check_in),
            "earliest_check_out": _unless(days.earliest_check_out, wanted.check_out),
            "latest_check_out": _unless(days.latest_check_out, wanted.check_out),
        }
    )


def _unless(day: date, asked: date) -> date | None:
    return None if day == asked else day


def _children(parties: list[Party]) -> list[Child]:
    """A plan request's children, built from the children of the item's parties, field by
    field and with the ages unchanged.

    Booking holds each child's age at the end of the trip, and planning reads it as the age at
    the end of the item. So a child with a birthday after an item's end and up to the trip's end
    is planned on that item one year older than at the item's end. For an item ending on the
    trip's last day the ages are exact, and a party with dates of its own in the item gives its
    children with the same ages.
    """
    return [
        Child(age=child.age, own_seat=child.own_seat)
        for party in parties
        for child in party.children
    ]


def _price_range(requirements: TripRequirements, item: int) -> PriceRange | None:
    """The ends of the one budget covering this item and no other, however it is written."""
    for budget in requirements.budgets:
        if covered(budget, requirements) == [item]:
            return PriceRange(at_least=budget.at_least, at_most=budget.at_most)
    return None


def _numbered_from_one(requirements: TripRequirements) -> Iterator[str]:
    """A first request numbers its parties and its items from 1. A number given twice is
    reported by the checks of a request alone."""
    for kind, numbers in (
        ("parties", _party_numbers(requirements)),
        ("items", _item_numbers(requirements)),
    ):
        if len(set(numbers)) < len(numbers):
            continue
        if sorted(numbers) != list(range(1, len(numbers) + 1)):
            yield f"the {kind} are numbered from 1 with no gap, not {_said(sorted(numbers))}"


def _party_numbers(requirements: TripRequirements) -> list[int]:
    return [party.party for party in requirements.parties]


def _item_numbers(requirements: TripRequirements) -> list[int]:
    return [item.item for item in requirements.items]


def _said(numbers: Sequence[int | str]) -> str:
    if len(numbers) == 1:
        return str(numbers[0])
    return ", ".join(str(n) for n in numbers[:-1]) + f" and {numbers[-1]}"


def _named(wish: ReadWish | ChangedWish) -> str:
    """A wish as a refusal names it: a wish in force by its id, a wish read by its words."""
    return f"the wish {wish.id}" if isinstance(wish, ChangedWish) else f"the wish '{wish.wish}'"


def _applies_to(wish: ReadWish | ChangedWish) -> WholeTrip | Items:
    """Where a wish stated by the model applies: the whole trip, or the items it applies to."""
    if wish.scope == "trip":
        return WholeTrip(kind="trip")
    return Items(kind="items", items=sorted(answer.item for answer in wish.items if answer.applies))


def _problems(
    wish: ReadWish | ChangedWish, parties: list[int], numbers: list[int]
) -> Iterator[str]:
    """Every reason to refuse a wish read or changed by the model: its words, its parties, and
    where it applies. Each is a reason of the refusal, never a check of the contract, so a wish
    refused uses up no id."""
    yield from _words_problems(wish)
    yield from _asking_problems(wish, parties)
    yield from _scope_problems(wish, numbers)


def _words_problems(wish: ReadWish | ChangedWish) -> Iterator[str]:
    if isinstance(wish, ChangedWish):
        if wish.wish is not None and not wish.wish.strip():
            yield f"the wish {wish.id} gives empty words: leave `wish` null to keep its words"
    elif not wish.wish.strip():
        yield "a wish read gives empty words: write what it asks, or leave the wish out"


def _scope_problems(wish: ReadWish | ChangedWish, numbers: list[int]) -> Iterator[str]:
    said = _named(wish)
    answered = Counter(answer.item for answer in wish.items)
    for item in sorted(set(answered) - set(numbers)):
        yield f"{said} answers for item {item}, absent from the trip: answer for the items listed"
    for item in numbers:
        if answered[item] > 1:
            yield f"{said} answers twice for item {item}: give one answer for each item"
    if wish.scope == "trip":
        if wish.items:
            yield f"{said} is judged across the trip, so it answers for no item: empty `items`"
        return
    for item in numbers:
        if not answered[item]:
            yield f"{said} does not say whether it applies to item {item}: add an answer for it"
    if not any(answer.applies and answer.item in numbers for answer in wish.items):
        if isinstance(wish, ChangedWish):
            yield (
                f"{said} applies to no item: name it in `withdrawn` if it applies nowhere now, "
                "or mark it as judged across the trip: scope `trip`, with `items` empty"
            )
        else:
            yield (
                f"{said} applies to no item: mark it as judged across the trip, by scope `trip` "
                "with `items` empty"
            )


def _asking_problems(wish: ReadWish | ChangedWish, parties: list[int]) -> Iterator[str]:
    said = _named(wish)
    if not wish.asked_by:
        yield f"{said} names no party asking it: name at least one party of the trip"
    named = Counter(wish.asked_by)
    for party in sorted(named):
        if party not in parties:
            yield f"{said} names party {party}, absent from the trip: name only the parties listed"
        elif named[party] > 1:
            yield f"{said} names party {party} twice: name each party once"


def _given_up_problems(entries: Sequence[GivenUpWish], in_force: Sequence[Wish]) -> Iterator[str]:
    """Every reason to refuse the wishes given up by one option: an id of no wish in force, a
    wish of more than one entry, and in an entry no party, a party not asking the wish, or a
    party named again. An id is compared as written. Whether a wish named is truly not met is
    the model's judgment: no code reads a wish's words."""
    asking = {wish.id: sorted(wish.asked_by) for wish in in_force}
    if not asking:
        held = "no wish is in force, so `gives_up` is empty"
    elif len(asking) == 1:
        held = f"the wish in force is {next(iter(asking))}"
    else:
        held = f"the wishes in force are {_said(list(asking))}"
    for wish, times in Counter(entry.wish for entry in entries).items():
        if wish not in asking:
            yield f"'{wish}' in `gives_up` is no wish in force: {held}"
        if times > 1:
            yield (
                f"'{wish}' has more than one entry in `gives_up`: give it one, naming every party "
                "it is not met for"
            )
    for entry in entries:
        said = f"the entry for '{entry.wish}' in `gives_up`"
        if not entry.parties:
            yield f"{said} names no party: name at least one of the parties asking it"
        for party, times in Counter(entry.parties).items():
            if entry.wish in asking and party not in asking[entry.wish]:
                by = asking[entry.wish]
                those = "party asking it is" if len(by) == 1 else "parties asking it are"
                yield f"party {party} does not ask '{entry.wish}': the {those} {_said(by)}"
            if times > 1:
                yield f"{said} names party {party} more than once: name each party once"


def _entered(text: str) -> str | None:
    """The parties' words of a request or a change as the Trip keeps them, the one place of the
    rule: the text without the spaces at its ends, or None for a text of nothing but spaces."""
    return text.strip() or None


def _kept(
    wishes: list[Wish],
    before: TripRequirements,
    after: TripRequirements,
    withdrawn: Sequence[str],
) -> list[Wish]:
    """The wishes in force after a change's steps of code: a party removed leaves every wish,
    and a wish left with no party is dropped; an item removed leaves every wish on items, and a
    wish left with no item is dropped, while a wish judged across the trip stays; the ids
    withdrawn are dropped. A wish kept keeps its id, its words and its strength."""
    parties, items = set(_party_numbers(after)), set(_item_numbers(after))
    kept = []
    for wish in wishes:
        if wish.id in withdrawn:
            continue
        asking = [party for party in wish.asked_by if party in parties]
        if not asking:
            continue
        update: dict = {"asked_by": asking}
        if wish.applies_to.kind == "items":
            left = [item for item in wish.applies_to.items if item in items]
            if not left:
                continue
            update["applies_to"] = Items(kind="items", items=left)
        kept.append(wish.model_copy(update=update))
    return kept


def _new_or_changed(before: TripRequirements, after: TripRequirements) -> list[int]:
    """The items of a change that are new, or changed: of another kind, route or city, or
    joined or left by a party on the trip before and after the change. An item that only lost
    a party removed, or only gained a party added, is not changed."""
    staying = set(_party_numbers(before)) & set(_party_numbers(after))
    was = {item.item: item for item in before.items}
    found = []
    for item in after.items:
        earlier = was.get(item.item)
        if earlier is None:
            found.append(item.item)
            continue
        taking = {part.party for part in item.parties} & staying
        took = {part.party for part in earlier.parties} & staying
        if _place(earlier) != _place(item) or taking != took:
            found.append(item.item)
    return found


def _place(item: TripItem) -> tuple:
    """An item's kind, with its route or its city."""
    wanted = item.wanted
    if wanted.kind == "flights":
        return wanted.kind, tuple((j.origin, j.destination) for j in wanted.journeys)
    return wanted.kind, wanted.city
