"""The Trip: the business state of one trip, its rules, and the operations changing it.

One class, whose fields are the trip's state and whose methods are its operations, one per
business action, each guarded by the checks keeping the trip consistent and each returning its
events. The Trip decides, the store writes, and the activator publishes: the class never meets
the store, the broker, the framework, or the model, so it is tested as plain Python, and its
operations can be handed to a model as tools. An operation called by the model (`scope`,
`present`, `request_clarification`) raises `Refused`, which returns to the model; an operation
called on a request (`approve`, `reject`, `change`) answers every refusal of its own with
`TripActionRefused`; `open` answers a request breaking a rule with `TripRequestRejected`; and
`record_answer` ignores an answer to no awaited request. Every operation is synchronous, so
the calls of one model response run one after another in their order.

Requirements are never edited. Each statement of them is a revision, with its time, the
customer's words given with it, the wishes scoped from its free text, and the options rejected
while it was in force, and the number of the revision in force is a pointer. The Trip keeps one
record per item: the plan request awaited, with its brief, and the plan recorded, with the
brief answered by it. An item is planned again when its brief in force differs from the brief
asked for, or when its plan holds a lapsed offer, and for no other cause.

Once no answer is awaited, `combine` either plans items again, by the rule of
`request_planning`, or opens the proposing turn, which ends in one event: the model's accepted
`present` or `request_clarification`, or code's own proposal or question (`propose_unanswered`)
when the model's turn ends without one. The turn reads the clock once, in `combine`: every
check of the turn judges a lapsed offer at that reading.
"""

from collections import Counter
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import astuple, dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Literal

from agentic_eda.state import Refused
from pydantic import AwareDatetime, BaseModel, Field, PrivateAttr
from travel_agency.events.booking import (
    ClarificationRequested,
    ItineraryApproved,
    OptionSelectionRequested,
    Party,
    Pick,
    ProposalReady,
    ProposalRejected,
    ProposalRejectionRequested,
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
)
from travel_agency.events.planning import (
    Alternative,
    Child,
    Fare,
    Offer,
    PlanProposed,
    PlanRequested,
    PriceRange,
    Wanted,
)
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
    offer_ids,
    price,
)
from .requests import item_preferences
from .requirements import (
    covered,
    covering_words,
    items_words,
    money_words,
    moved_limits,
    rooms,
    suggestions,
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
Cause = Literal[
    "nothing found", "dates do not meet", "firm budget not met", "nothing further found"
]


def now() -> datetime:
    """The Trip's clock: the Trip reads the time here and nowhere else. The tests set it."""
    return datetime.now(UTC)


class Wish(BaseModel):
    """One wish read from the parties' free text, kept on its requirements revision."""

    text: str = Field(description="The wish, in the parties' words as far as possible.")
    scope: Literal["items", "trip"] = Field(
        description="`items`: it applies to the items named; `trip`: it is judged across the "
        "whole trip."
    )
    items: list[int] = Field(description="The items it applies to. Empty for scope `trip`.")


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
    wishes: list[Wish] = Field(description="The wishes scoped from the free text, in order.")
    rejected: list[RejectedOption] = Field(
        description="The options rejected while this revision was in force."
    )


class Brief(BaseModel):
    """What a plan request asks for one item: everything that makes its plan right or wrong.

    What is wanted, a stay always with its rooms and a linked stay with the days usable by a
    combination lining up; the people counted over its parties; the price range of the one
    budget covering this item and no other; and its preferences text, composed by code.
    """

    wanted: Wanted
    adults: int
    children: list[Child]
    price: PriceRange | None
    preferences: str


class AwaitedRequest(BaseModel):
    """A plan request with its answer still awaited."""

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


class ItemAnswer(BaseModel):
    """Whether one wish applies to one item of the trip."""

    item: int = Field(description="The item's number.")
    applies: bool = Field(description="Whether the wish applies to this item.")
    reason: str = Field(description="Why, in a few words.")


class ScopedWish(BaseModel):
    """One wish of the parties, scoped item by item or judged across the whole trip."""

    wish: str = Field(description="One wish, in the parties' words as far as possible.")
    scope: Literal["items", "trip"] = Field(
        description="`items` when the wish is about some items; `trip` when it is judged only "
        "across the whole trip."
    )
    items: list[ItemAnswer] = Field(
        description="For scope `items`: one answer for every item of the trip. For scope "
        "`trip`: empty."
    )


class Option(BaseModel):
    """One option of a proposal, named by the codes of its fares."""

    fares: list[str] = Field(
        description="One fare for every item, by the code shown for it, such as 2-03b."
    )
    label: str = Field(description="A short name of the option, for the customer to read.")
    rationale: str = Field(description="What this option trades against the others.")
    gives_up: list[str] = Field(
        description="Each wish of the parties not met by this option, in a few words. Empty "
        "when it meets every wish."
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


class Trip(BaseModel):
    """One trip: its state, and its operations, each guarded by the Trip's rules."""

    schema_version: int = 1
    trip_id: int
    customer_id: int | None = Field(
        default=None, description="Null on the blank trip of a refused request."
    )
    status: Status = "new"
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
    plan_requests: int = Field(default=0, description="How many plan requests were made.")
    proposals: list[Proposal] = []
    clarification: Clarification | None = None
    accepted: AcceptedOption | None = None
    # Whether the running activation waits for the scoping turn: never stored, since the turn
    # ends in the activation opening it.
    _scoping: bool = PrivateAttr(default=False)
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
        return self._scoping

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
        found = []
        for revision in self.revisions:
            for option in revision.rejected:
                said = (option.rejected_at, option.reason)
                if said not in found:
                    found.append(said)
        return found

    def status_due(self) -> Status:
        """The status called for by what the Trip holds, in this order of precedence."""
        if self.accepted is not None:
            accepted = self.proposals[self.accepted.proposal - 1]
            if accepted.requirements_revision == self.requirements_revision:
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
        applying = [w.text for w in revision.wishes if w.scope == "items" and number in w.items]
        if item.preferences and item.preferences.strip():
            applying.append(item.preferences)
        return Brief(
            wanted=_wanted(requirements, item),
            adults=sum(party.adults for party in taking),
            children=[child for party in taking for child in party.children],
            price=_price_range(requirements, number),
            preferences=item_preferences(
                applying, [w.text for w in revision.wishes if w.scope == "trip"]
            ),
        )

    # --- the operations

    def open(self, request: TripRequested) -> TripCreated | TripRequestRejected:
        """Record a customer's request as the trip's first requirements, or say what is wrong
        with it. A refused request leaves the blank trip as it was, with no requirements."""
        if self.revisions:
            raise RuntimeError(f"trip {self.trip_id} is already open")
        fields = set(TripRequirements.model_fields)
        requirements = TripRequirements.model_validate(request.model_dump(include=fields))
        reasons = [*_numbered_from_one(requirements), *problems(requirements, today=_today())]
        if reasons:
            return TripRequestRejected(
                conversation_id=request.conversation_id,
                customer_id=request.customer_id,
                reason="; ".join(reasons),
            )
        self.customer_id = request.customer_id
        self._put_in_force(requirements, _stated_at(request), reason=None, wishes=None)
        return TripCreated(
            trip_id=self.trip_id,
            customer_id=self.customer_id,
            trip_reference=self.reference,
            conversation_id=request.conversation_id,
            requirements=requirements,
            requirements_revision=self.requirements_revision,
        )

    def scope(self, wishes: list[ScopedWish]) -> None:
        """Record the parties' wishes, read from their words. Each wish either says, for
        every item of the trip, whether it applies to that item and why, or is marked as
        judged across the whole trip; a text holding no wish is answered with none. Called
        once, before the items are planned."""
        if not self._scoping:
            raise Refused("the trip is not waiting for a scope")
        numbers = _item_numbers(self.requirements)
        reasons = [reason for wish in wishes for reason in _scope_problems(wish, numbers)]
        if reasons:
            raise Refused("; ".join(reasons))
        self.revision.wishes = [_recorded(wish) for wish in wishes]
        self._scoping = False

    def scope_unanswered(self) -> None:
        """End a scoping turn with no accepted call: the whole free text is recorded as one
        wish judged across the trip, so that every plan request and the proposing turn read
        it all."""
        if not self._scoping:
            raise RuntimeError("the trip is not waiting for a scope")
        self.revision.wishes = [Wish(text=self.requirements.preferences, scope="trip", items=[])]
        self._scoping = False

    def request_planning(
        self,
        plans: Sequence[Plan] = (),
        reason: str | None = None,
        *,
        items: Collection[int] | None = None,
    ) -> list[PlanRequested]:
        """A plan request for every open item in need of planning, in the order of the items.

        An item with a request awaited needs one when its brief in force differs from that
        request's. An item with none awaited needs one when it has no plan, when its brief in
        force differs from the brief answered by its plan, or when its plan holds a lapsed
        offer, which is planned again once for one customer request. `plans` holds the plans
        recorded, read for the lapse of their offers. The request of an item planned again for
        its brief carries `reason`, given by the calling operation; the request of an item
        planned again for a lapsed offer says so.

        `items`, given by `approve` alone, names the items to plan with `reason`, and no other:
        those of a selection refused for expired offers, the customer request's one re-plan
        for lapsed offers. The Trip's mark of that re-plan is set by the planning for a lapsed
        offer, never read from a reason's words.
        """
        return self._planning(plans, reason, items, now())

    def _planning(
        self,
        plans: Sequence[Plan],
        reason: str | None,
        items: Collection[int] | None,
        at: datetime,
    ) -> list[PlanRequested]:
        """`request_planning`, reading the lapse of an offer at the time given."""
        if self._scoping:
            raise RuntimeError("the scoping turn has not ended: record a scope first")
        by_request = {plan.request_id: plan for plan in plans}
        made, lapse = [], items is not None
        for number in self.open_items():
            brief, record = self.brief(number), self._record_of(number)
            if items is None:
                due = self._due(record, brief, by_request, at, reason)
            else:
                due = (reason or "", True) if number in items else None
            if due is None:
                continue
            said, for_lapse = due
            lapse = lapse or for_lapse
            self.plan_requests += 1
            request_id = f"{self.trip_id}-{self.plan_requests}"
            record.awaited = AwaitedRequest(request_id=request_id, brief=brief)
            made.append(
                PlanRequested(
                    trip_id=self.trip_id,
                    item=number,
                    request_id=request_id,
                    wanted=brief.wanted,
                    adults=brief.adults,
                    children=brief.children,
                    price=brief.price,
                    preferences=brief.preferences,
                    reason=said or None,
                )
            )
        self.replanned_for_lapse = self.replanned_for_lapse or lapse
        self._settle()
        return made

    def record_answer(self, answer: PlanProposed) -> Plan | None:
        """Note the Planner's answer to an awaited request as its item's plan, answering the
        brief asked for, and return the Plan to create beside the Trip. An answer to no
        awaited request is ignored: None, and the Trip is unchanged."""
        record = self.record(answer.item)
        if answer.trip_id != self.trip_id or record is None or record.awaited is None:
            return None
        if record.awaited.request_id != answer.request_id:
            return None
        brief = record.awaited.brief
        record.plan = RecordedPlan(request_id=answer.request_id, brief=brief)
        record.awaited = None
        self._settle()
        return Plan(
            trip_id=self.trip_id,
            item=answer.item,
            request_id=answer.request_id,
            brief=brief,
            alternatives=answer.alternatives,
            unavailable_reason=answer.unavailable_reason,
            note=answer.note,
        )

    def change(self, request: TripChangeRequested) -> TripChanged | TripActionRefused:
        """Put the customer's whole revised requirements in force, or refuse with the reason.

        Refused for another customer (first, so that the refusal tells nothing of the trip),
        for requirements composed from a revision not in force, and for requirements failing
        the checks of a request; a refusal changes nothing. Accepted on an approved trip, and
        the trip is then reopened. A number once given to a party or an item is never given to
        another. Requests awaited for items still in force are kept; those of dropped items are
        no longer awaited. The wishes are kept unless the free text, the parties or the items
        change, which calls for a scope. An accepted change clears the mark of a re-plan for
        lapsed offers.
        """
        if request.customer_id != self.customer_id:
            reason = f"customer {request.customer_id} has no trip {self.reference}"
            return self._refused(request, reason)
        if request.requirements_revision != self.requirements_revision:
            reason = (
                f"the change was composed from revision {request.requirements_revision}, and "
                f"revision {self.requirements_revision} is in force"
            )
            return self._refused(request, reason)
        requirements = request.requirements
        reasons = [*self._numbered_since(requirements), *problems(requirements, today=_today())]
        fixed = self._fixed_problem(requirements)
        if fixed is not None:
            reasons.append(fixed)
        if reasons:
            return self._refused(request, "; ".join(reasons))
        before = self.revision
        kept = None if _scoped_again(before.requirements, requirements) else before.wishes
        self.replanned_for_lapse = False
        in_force = {item.item for item in requirements.items}
        for record in self.items:
            if record.item not in in_force:
                record.awaited = None
        self._put_in_force(requirements, _stated_at(request), reason=request.reason, wishes=kept)
        return TripChanged(
            trip_id=self.trip_id,
            customer_id=self.customer_id,
            requirements=requirements,
            requirements_revision=self.requirements_revision,
            reason=request.reason,
        )

    def combine(
        self, plans: Sequence[Plan], *, cap: int = CAP, limits: Limits = LIMITS
    ) -> list[PlanRequested | ProposalReady | ClarificationRequested]:
        """Go on from the plans of the open items, once no answer is awaited: plan items
        again, or propose.

        First the rule of `request_planning`: an item whose brief in force differs from the
        brief answered by its plan (a new version of `item_wishes` changes every brief with no
        request), and, where the Trip has not planned again for lapsed offers since it last
        accepted a request of the customer, an item whose plan holds a lapsed offer, is
        planned again, and nothing is combined. Otherwise every plan answers its brief in
        force, and a fare with a lapsed offer is left out where its item has a fare with none,
        and used as it is where the item has no other. The clock is read once, here: the turn
        judges a lapsed offer at this reading. When every item has one alternative of one fare
        and that combination is valid: a proposal at once, or code's question when it was
        rejected. Otherwise the proposing turn opens, and the list is empty: the Trip waits
        for `present` or `request_clarification`, or for `propose_unanswered`. The builds of
        code's answers run here, so the agent runs this operation off the event loop.
        """
        if self._scoping:
            raise RuntimeError("the scoping turn has not ended: record a scope first")
        if self.awaiting:
            raise RuntimeError("an answer is awaited: the trip waits for it before combining")
        if self.status_due() == "approved":
            raise RuntimeError("the trip is approved: nothing is combined")
        at = now()
        again = self._planning(plans, None, None, at)
        if again:
            return again
        drawn = self._drawn(plans)
        offer = self._on_offer(drawn, at)
        alternatives = {item: plan.alternatives for item, plan in drawn.items()}
        sole = self._sole(drawn, offer)
        if sole is not None:
            return [sole]
        earlier = earlier_choice(self._earlier_picks(), alternatives, offer)

        def request_alone() -> dict[int, set[Place]]:
            return places_of(cut(offer, cap=cap, kept=kept_alternatives(earlier)))

        requirements = self.requirements
        found = answered(
            requirements, alternatives, among=offer, fallback=request_alone, limits=limits
        )
        examined = offer if found is None or found.in_full else request_alone()
        cause, items = self._cause(drawn, found, examined)
        rejected = self._rejected(drawn)
        listed = suggestions(
            requirements,
            wishes=[wish.text for wish in self.revision.wishes],
            nearest_sums=found.nearest.sums if cause == "firm budget not met" else None,
            check=self._suggestion_problem,
        )
        combinations = computed(
            found,
            requirements=requirements,
            plans=alternatives,
            on_offer=offer,
            rejected=rejected,
        )
        shown = catalogue(
            on_offer=offer, cap=cap, suggestions=listed, computed=combinations, earlier=earlier
        )
        self._proposing = ProposingTurn(drawn, found, cause, items, shown, offer, rejected)
        return []

    def present(self, options: list[Option], suggestions: Sequence[str] = ()) -> ProposalReady:
        """Propose options to the customer, best first, with the suggestions worth the
        customer's thought.

        Each option names one fare for every item by its code, with its label, its rationale
        and the wishes given up by it; code adds up its total and states every soft limit
        passed by it. `suggestions` names suggestions of the list by their codes (S1 and on),
        at most five. Refused, with every reason, for an option naming a code of no fare on
        offer, naming an item twice or not at all, with dates not lining up, passing a firm
        limit, or rejected by the customer, for an option naming the fares of another, for a
        code of no suggestion listed, and when the trip is not waiting for a proposal. A lapsed
        offer is judged at the turn's one reading of the clock, in `combine`.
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
                reasons.append(f"option {rank} is option {seen[fares]} again")
                continue
            seen[fares] = rank
            found = self._price(
                option.fares, turn.plans, turn.on_offer, shown=places_of(turn.catalogue.shown)
            )
            if isinstance(found, Priced):
                priced.append(found)
            else:
                reasons += [f"option {rank}: {reason}" for reason in found.reasons]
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
        """Ask the customer a question, with the suggestions worth the customer's thought.

        Permitted when no combination is valid, when code computed no combination for the turn,
        and after a rejection of the requirements in force. `suggestions` names suggestions of
        the list by their codes (S1 and on), at most five, or none. The cause is code's.
        Refused for a code of no suggestion listed, when a question is not permitted, and when
        the trip is not waiting for a proposal.
        """
        turn = self._turn()
        reasons = []
        valid = turn.answers is not None and turn.answers.valid
        if valid and not self.revision.rejected:
            reasons.append(
                "a valid combination exists and no option of these requirements was rejected, "
                "so options are presented"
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
        code's question with the cause `nothing further found`. Where none is valid, code's
        question naming the cause, with the first suggestion listed where there is one. Where
        code computed no combination for the turn, code's question with the cause `nothing
        further found` unless an item has nothing found, and saying that the trip was too
        large to examine in full. A lapsed offer is judged at the turn's one reading of the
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
        first = turn.catalogue.suggestions[:1] if cause != "nothing further found" else ()
        named = [listed.suggestion for listed in first]
        return self._asked(turn, cause, items, self._question(turn, cause, items, named), named)

    def approve(
        self, request: OptionSelectionRequested
    ) -> list[ItineraryApproved | TripActionRefused | PlanRequested]:
        """Accept an option of a proposal, current or past, or refuse with the reason.

        Refused for another customer (first), on an approved trip, for a proposal or a rank
        unknown, and for an option holding an expired offer: then, on a current proposal with
        no request awaited, the items of the option with expired offers are planned again in
        the same activation, and no other, as the request's one re-plan for lapsed offers.
        Any other refusal changes nothing. An option accepted puts its proposal's requirements
        in force, copies its picks, stops awaiting every request, and closes the open question.
        The list holds the answer first, then any plan requests.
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
            return [refusal, *self.request_planning(reason=EXPIRED, items=expired)]
        self.replanned_for_lapse = False
        self.requirements_revision = proposal.requirements_revision
        for record in self.items:
            record.awaited = None
        self.accepted = AcceptedOption(
            proposal=request.proposal, rank=option.rank, picks=list(option.picks)
        )
        self.clarification = None
        self._settle()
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
        self.replanned_for_lapse = False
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
            for item in covered(requirements.budgets[move.budget - 1], requirements)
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
        if self.accepted is None or self.status_due() == "approved":
            return []
        open_items = self.open_items()
        return [pick for pick in self.accepted.picks if pick.item in open_items]

    def _turn(self) -> ProposingTurn:
        if self._proposing is None:
            raise Refused("the trip is not waiting for a proposal")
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
                reasons.append(f"{code} is no suggestion of the list")
            else:
                named.append(suggestion)
        return named

    def _itinerary(
        self,
        rank: int,
        label: str,
        rationale: str,
        gives_up: Sequence[str],
        found: Priced,
        turn: ProposingTurn,
    ) -> TripItinerary:
        """An option of a proposal: a copy of each fare picked, the fare's `breaks` holding its
        alternative's too, with the total and the soft limits passed, both computed by code."""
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
            gives_up=list(gives_up),
            broken_limits=found.broken_limits(),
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
        self._settle()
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
        self._settle()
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
                _limit_passed(requirements, move.budget, move.end, move.amount)
                for move in moved_limits(requirements, nearest.sums).moves
            ]
            said = [
                "No trip found keeps within every firm limit.",
                f"The nearest passes {'; '.join(passed)}.",
            ]
        elif self.revision.rejected:
            said = ["No other option was found for these requirements."]
        else:
            said = ["No option was found among the alternatives examined."]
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
        """The guards of a selection and of a rejection: another customer (first, so that the
        refusal tells nothing of the trip), then an approved trip."""
        if request.customer_id != self.customer_id:
            return self._refused(
                request, f"customer {request.customer_id} has no trip {self.reference}"
            )
        if self.status_due() == "approved":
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
            and any(offer.valid_until <= at for offer in _fare_offers(pick.fare))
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
        wishes: list[Wish] | None,
    ) -> None:
        """Add a revision and put it in force. With no wishes kept, free text waits for a
        scope."""
        due = wishes is None and bool(requirements.preferences.strip())
        revision = RequirementsRevision(
            number=len(self.revisions) + 1,
            stated_at=stated_at,
            reason=reason,
            requirements=requirements,
            wishes=list(wishes or []),
            rejected=[],
        )
        self.revisions.append(revision)
        self.requirements_revision = revision.number
        self._scoping = due
        self._settle()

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
        """A refusal of a request, sent to the customer asking."""
        return TripActionRefused(
            trip_id=self.trip_id, customer_id=request.customer_id, reason=reason
        )

    def _settle(self) -> None:
        self.status = self.status_due()


def lapsed(plan: Plan, at: datetime) -> bool:
    """Whether a plan holds an offer expired, or expiring within five minutes, at a time."""
    return any(
        _fare_lapsed(fare, at) for alternative in plan.alternatives for fare in alternative.fares
    )


def _fare_lapsed(fare: Fare, at: datetime) -> bool:
    return any(offer.valid_until <= at + LAPSE_MARGIN for offer in _fare_offers(fare))


def _fare_offers(fare: Fare) -> Iterator[Offer]:
    """A fare's offers: one for each ticket of flights, or the stay's. A stay's backup is
    another stay, reserved only when this one cannot be."""
    if fare.kind == "flights":
        yield from (ticket.offer for ticket in fare.tickets if ticket.offer is not None)
    elif fare.offer is not None:
        yield fare.offer


def _parties(requirements: TripRequirements, item: TripItem | None) -> list[Party]:
    """The parties of an item, with their people."""
    if item is None:
        return []
    taking = {part.party for part in item.parties}
    return [party for party in requirements.parties if party.party in taking]


def _limit_passed(requirements: TripRequirements, position: int, end: str, amount: Decimal) -> str:
    """A firm limit passed by a combination, with the combination's sum."""
    budget = requirements.budgets[position - 1]
    limit = getattr(budget, end)
    currency = limit.amount.currency
    said = "highest" if end == "at_most" else "lowest"
    return (
        f"the firm {said} total of {covering_words(budget, requirements)}, "
        f"{money_words(limit.amount.amount, currency)}, at {money_words(amount, currency)}"
    )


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


def _stated_at(
    request: TripRequested | TripChangeRequested | ProposalRejectionRequested,
) -> datetime:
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


def _said(numbers: list[int]) -> str:
    if len(numbers) == 1:
        return str(numbers[0])
    return ", ".join(str(n) for n in numbers[:-1]) + f" and {numbers[-1]}"


def _scope_problems(wish: ScopedWish, numbers: list[int]) -> Iterator[str]:
    said = f"the wish '{wish.wish}'"
    answered = Counter(answer.item for answer in wish.items)
    for item in sorted(set(answered) - set(numbers)):
        yield f"{said} answers for item {item}, absent from the trip"
    for item in numbers:
        if answered[item] > 1:
            yield f"{said} answers twice for item {item}"
    if wish.scope == "trip":
        if wish.items:
            yield f"{said} is judged across the trip, so it answers for no item"
        return
    for item in numbers:
        if not answered[item]:
            yield f"{said} does not say whether it applies to item {item}"
    if not any(answer.applies and answer.item in numbers for answer in wish.items):
        yield f"{said} applies to no item: mark it as judged across the trip"


def _recorded(wish: ScopedWish) -> Wish:
    if wish.scope == "trip":
        return Wish(text=wish.wish, scope="trip", items=[])
    items = sorted(answer.item for answer in wish.items if answer.applies)
    return Wish(text=wish.wish, scope="items", items=items)


def _scoped_again(before: TripRequirements, after: TripRequirements) -> bool:
    """Whether a change calls for the free text to be scoped again: the text, the parties, or
    the items changed (their kinds, routes, cities or parties). Dates, windows, rooms and
    budgets alone keep the recorded wishes."""
    return (
        before.preferences != after.preferences
        or before.parties != after.parties
        or _scoped_shape(before) != _scoped_shape(after)
    )


def _scoped_shape(requirements: TripRequirements) -> dict[int, tuple]:
    shape = {}
    for item in requirements.items:
        wanted = item.wanted
        if wanted.kind == "flights":
            place = tuple((journey.origin, journey.destination) for journey in wanted.journeys)
        else:
            place = wanted.city
        shape[item.item] = (wanted.kind, place, sorted(part.party for part in item.parties))
    return shape
