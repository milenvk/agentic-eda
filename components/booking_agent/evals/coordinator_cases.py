"""The cases of Booking's evaluation: a trip, the parties' words, the reading of them, and
the wishes written as checks by code.

Most cases are a trip of Anna, from New York, and David, from London, who meet in Madrid and go
on to Lisbon in May 2027: Anna's ticket (New York to Madrid on the 9th, Lisbon to New York on
the 17th), David's ticket (London to Madrid on the 10th, Lisbon to London on the 17th), one
ticket for both from Madrid to Lisbon on the 13th, and a stay in each city, with a room each.
Anna and David are two parties of one person each. A case holds the trip's requirements, the
parties' words, the reference reading (a careful reader's reading of the words, by which the
plans of the case are made), and its checks, each of the four kinds of `judge.py`: a test of
one item's fare, a wish over several items, a wish on items together, or a soft limit. Its
budget is a soft limit counted as one check, as the agent's default reads a budget. A check reads
only what is offered and the fare chosen, and the plans themselves where the words compare (the
cheapest of an item, the fastest), so the judge finds the right answers on any plans made by the
Planner.

Each wish of a reference reading names the parties asking it, where it applies, and the
strengths accepted: its own, and beside it a second where the words leave the level open. In
a case with checks, the parties asking a wish on items are those of its checks. A wish judged
across the trip has no party in its checks, so it is asked by the parties named in its words,
and by every party of the trip where its words name none or say "we" with nothing narrowing
it.

The unit of a check is a party's wish. A case states each wish with the parties stating it and
the items tested, and `party_checks` writes its checks: one for each party, met when each of
the party's items tested passes, and parties with the same items tested share one. So "both land
between 6 am and noon" is two checks, Anna's and David's, and "a quiet hotel in both cities" is
one, since both parties stay in both hotels. A wish judged across the trip (a total, timing
between items, one party's items compared with another's) stays one check, as does a soft
limit, and the kept picks of a reopened trip stay apart. A clause about one kind of item (the
flights, or the hotels) is a wish of its own, even where one sentence joins it to another, so
"cancel both hotels ... and change every flight" is two wishes.

The groups:

- `base`, twelve cases of one or a few wishes each, and `hard`, four of many wishes, some in
  conflict, some in a stated order. A wish relating two items (the parties landing within
  three hours of each other, David landing before Anna) is written as a test of each item
  (each party landing between 6 am and noon; David landing before 9 am); the base cases' scope
  is judged by the strict judge (`Scope`);
- `window`, a trip with a window of days on Anna's flight out;
- `reopened`, six trips approved and then changed (an item added, a later flight, the budget
  raised and lowered, a rejection after a change, a wish said again in other words), and
  `lapsed`, four in which the change comes after the offers approved lapsed and some of them
  are gone from the new plans; the hardest of these (two picks gone, an item added, after a no
  about David's flight home) is reported apart;
- `kept`, eight more trips approved and then changed, for the order in which the approved picks
  are kept, each flight and each hotel before their terms: a cut of the budget reached by other
  terms alone, a cut reached only by replacing a hotel, a wish against one pick while the budget
  falls, a pick no longer offered with other terms alone reaching the cut, a proposal
  rejected for one flight, its bound in the customer's words, a hotel approved though it
  fails a wish, with the budget raised since and the wish not mentioned again, a night added at
  the end, leaving three picks to be kept on other days alone, and an item added after an
  option approved past the soft limit, with nothing said of money;
- `across`, one trip with a wish of one party on two bookings of its own, the hours between the
  landing of its ticket and the departure of its next flight: no item shows it, so it is read
  with scope `trip` and judged on each option;
- `compromise`, three trips with no trip meeting every wish, built for the choice of compromise:
  one party's wish or the other's, a wish or a soft limit, two wishes of one party;
- `budget`, a soft limit met by no combination, and a firm one (the answer is then a question
  with its suggestion);
- `owners`, six first readings on who asks a wish: a party writing "I", a party writing "we"
  for some of three parties, some people of one party, a wish passed on for another party,
  words naming no one, and a wish on an item shared by two parties. Two of them are trips of
  their own: three parties, and a family of two adults and two children with a friend;
- `merge`, nine changes of a trip's wishes in force, each judged by the list after the merge:
  a wish added (two), a wish withdrawn in so many words and one withdrawn by its contrary, a
  wish made firmer, a wish narrowed to fewer items, what a wish asks changed in new words, a
  wish said again in other words (no change), and an item added with the wishes in force
  placed on it;
- `after`, two trips proposed, then changed with no new words (a party leaving, a wish
  withdrawn by its id), and proposed again. Each names the words of the wishes no longer in
  force, and every wish of both is of ordinary strength.

The cases of the groups `owners` and `merge` are judged on the reading or the merge alone, so
their checks are empty.

The earlier choice of a reopened trip is found in the first plans by facts, never by code, so
it is the same choice on any plans: flexible fares, nonstop flights at early hours, and
four-star hotels, a choice not put first by the wishes alone. Its total differs from plans to
plans, so a budget lowered below it is stated by its distance under that total (`Change.below`),
never as an amount: the cut asked for is then the same on any plans. The amount, and the
customer's sentence holding it, are computed in a run once the earlier choice is found
(`Case.stated`). In the same way a budget passed by the earlier choice when it was approved is
stated by its distance under that choice's total (`Reopened.passes_by`).

On those trips a check of the parties' wishes, or of the reason of a rejection, is told by its
class from a pick kept (`Keep`): the fare approved, or, where it is gone from the plans or its
days are changed, its flights or its hotel. The first option is judged on the first and then on
its closeness to the earlier choice (`judge.closest`). A check drawn from a rejection follows the
customer's words: two flights called too early are each replaced by one leaving later than both,
and by no hour chosen by the reference.

The parties may approve a pick failing one of their wishes. Whether the wish still speaks against
that pick is told by fields: the wishes in force at the approval are those of the first reading,
and a step after it (`Change`, `Rejection`) names in `raised` each of them raised again by its
words. A wish raised by no step is settled for each item of the earlier choice (`settling`), and
the judge excuses an option keeping the pick's flight or hotel, on other days too where the
parties changed the trip's dates or rooms since (`judge.as_approved`). A ticket of several
journeys failing such a wish is refused, since no field of a case tells the journey failing it. A
soft limit passed by the earlier choice is settled in the same way, told by fields as well: the
limit at the approval and the limit in force are of the same amount, and both soft. It then counts
against no first option.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, time, timedelta
from decimal import Decimal

from booking_agent.pricing import offer_ids
from booking_agent.requirements import coverage
from booking_agent.timeline import travel_minutes
from booking_agent.trip import ItemAnswer, ReadWish
from judge import (
    Check,
    FareTest,
    ItemTest,
    Keep,
    SoftLimit,
    Together,
    Wish,
    met,
    same_on_any_days,
    same_thing,
)
from pydantic import Field, model_validator
from travel_agency.events.booking import (
    Budget,
    Child,
    Everything,
    Participation,
    Party,
    Strength,
    TripItem,
    TripRequirements,
)
from travel_agency.events.planning import (
    Alternative,
    FlightsWanted,
    Money,
    OriginDestination,
    PriceLimit,
    StayWanted,
)

ANNA, DAVID = 1, 2
BOTH = (ANNA, DAVID)

# The words naming a wish in an option's `gives_up`, by the wish's subject. Two wishes of one
# subject share their words, so an entry naming one names the other too.
NONSTOP_SAID = r"nonstop|non-stop|direct|stop|connection|layover"
QUIET_SAID = r"quiet|nois|lively|nightlife"
TAPAS_SAID = r"tapas|bars|nightlife|lively|middle of things"
CANCEL_SAID = r"cancel|refund|flexib"
CHANGE_SAID = r"chang|exchange|fee|flexib"
CHEAPEST_SAID = r"cheapest|lowest|david's (?:own )?(?:ticket|fare)"
LOWEST_SAID = r"cheap|lowest|total|expensive|pricier|price|cost"
LANDING_SAID = r"land|arriv|noon|morning|late|early"
NIGHT_SAID = r"night|land|arriv|late|early"
TIME_SAID = r"time|hour|long|slow|fast|quick|durat"
EARLY_SAID = r"early|morning|before 10|10 am|10:00"
STARS_SAID = r"five-star|5-star|five star|star|luxury|treat"
MAY = date(2027, 5, 1)
NIGHT_ENDS = 6  # a landing from midnight to this hour lands in the middle of the night


def day(n: int) -> date:
    return MAY.replace(day=n)


# --- the trips


def _journey(origin: str, destination: str, on: int, window: int = 0) -> OriginDestination:
    return OriginDestination(
        origin=origin,
        destination=destination,
        departure_date=day(on),
        days_before=window or None,
        days_after=window or None,
    )


def _flights(number: int, parties: Sequence[int], *journeys: OriginDestination) -> TripItem:
    return TripItem(
        item=number,
        wanted=FlightsWanted(kind="flights", journeys=list(journeys)),
        parties=[Participation(party=p, from_date=None, to_date=None) for p in parties],
    )


def _stay(
    number: int, city: str, check_in: int, check_out: int, parties: Sequence[int] = (1, 2)
) -> TripItem:
    return TripItem(
        item=number,
        wanted=StayWanted(kind="stay", city=city, check_in=day(check_in), check_out=day(check_out)),
        parties=[Participation(party=p, from_date=None, to_date=None) for p in parties],
    )


EVERYTHING = Everything(kind="everything")  # what every case's one budget covers


def budget(amount: int | Decimal, *, firm: bool = False) -> Budget:
    """A highest total on everything, soft unless said firm."""
    limit = PriceLimit(amount=Money(amount=Decimal(amount), currency="USD"), firm=firm)
    return Budget(covers=EVERYTHING, at_most=limit, at_least=None)


PARTIES = [
    Party(party=ANNA, name="Anna", adults=1, children=[]),
    Party(party=DAVID, name="David", adults=1, children=[]),
]


def five_items(anna_window: int = 0) -> list[TripItem]:
    """The trip's five items: 1 Anna's ticket, 2 David's, 3 the shared flight to Lisbon, 4 the
    stay in Madrid, 5 the stay in Lisbon."""
    return [
        _flights(1, [ANNA], _journey("NYC", "MAD", 9, anna_window), _journey("LIS", "NYC", 17)),
        _flights(2, [DAVID], _journey("LON", "MAD", 10), _journey("LIS", "LON", 17)),
        _flights(3, [ANNA, DAVID], _journey("MAD", "LIS", 13)),
        _stay(4, "MAD", 10, 13),
        _stay(5, "LIS", 13, 17),
    ]


def four_items() -> list[TripItem]:
    """The trip with no shared flight: 1 Anna's ticket, 2 David's, 3 the stay in Madrid, 4 the
    stay in Lisbon. A change adds the shared flight as item 5."""
    anna, david, _, madrid, lisbon = five_items()
    return [
        anna,
        david,
        madrid.model_copy(update={"item": 3}),
        lisbon.model_copy(update={"item": 4}),
    ]


def a_night_longer() -> list[TripItem]:
    """The trip's five items with a night more in Lisbon, to the 18th, and both tickets home on
    that day."""
    _, _, shared, madrid, _ = five_items()
    return [
        _flights(1, [ANNA], _journey("NYC", "MAD", 9), _journey("LIS", "NYC", 18)),
        _flights(2, [DAVID], _journey("LON", "MAD", 10), _journey("LIS", "LON", 18)),
        shared,
        madrid,
        _stay(5, "LIS", 13, 18),
    ]


def shared_flight(number: int) -> TripItem:
    return _flights(number, [ANNA, DAVID], _journey("MAD", "LIS", 13))


def trip(
    items: Sequence[TripItem] | None = None, budgets: Sequence[Budget] | None = None
) -> TripRequirements:
    return TripRequirements(
        parties=PARTIES,
        items=list(items if items is not None else five_items()),
        budgets=list(budgets if budgets is not None else [budget(6000)]),
    )


class Reference(ReadWish):
    """A wish of a reference reading: the wish as the scoping tool takes it, and beside it the
    strengths accepted, its own first. On a first reading, where two wishes share an item (or
    both are judged across the trip), each is marked `words_decide`: a wish written is paired
    with it only where the written words state its ask, as code or the model judge reads them
    (`judged.py`). On a list after a change, a wish in force before it holds its id, and a wish
    whose words are new (added, or in force with what it asks changed) is marked
    `words_decide`; the merge's verdict reads the words of a wish added only where the change
    adds more than one, and the summary reads them everywhere. A wish in force with what it asks changed is marked `ask_changed`: it is right
    changed in place under its id, or withdrawn with one wish added holding its new ask. A wish
    added holds no `id`: the Trip numbers it after every wish ever given, and it holds that id as
    `added_id` where its place in the list gives another (`reference_ids`), as after a wish is
    withdrawn. None of the five is sent to the model, so a reference reading answers the scoping
    tool as it is."""

    accepted: tuple[Strength, ...] = Field(exclude=True)
    id: str | None = Field(default=None, exclude=True)
    added_id: str | None = Field(default=None, exclude=True)
    words_decide: bool = Field(default=False, exclude=True)
    ask_changed: bool = Field(default=False, exclude=True)

    @model_validator(mode="after")
    def _its_own_strength_first(self):
        if not 1 <= len(set(self.accepted)) == len(self.accepted) <= 2:
            raise ValueError(f"one or two strengths are accepted: {self.wish!r}")
        if self.accepted[0] != self.strength:
            raise ValueError(f"the wish's own strength is accepted first: {self.wish!r}")
        return self

    @model_validator(mode="after")
    def _in_force_or_added(self):
        if self.id is not None and self.added_id is not None:
            raise ValueError(f"a wish is in force before the change, or added: {self.wish!r}")
        return self


def wish(
    words: str,
    *items: int,
    by: Sequence[int],
    strength: Strength,
    also: Strength | None = None,
    of: Sequence[int] = (1, 2, 3, 4, 5),
    id: str | None = None,
    added_id: str | None = None,
    words_decide: bool = False,
    ask_changed: bool = False,
) -> Reference:
    """A wish as the reference reads it: on the items named, or judged across the trip where
    none is named, asked by the parties `by`, of the strength given, and of `also` too where
    the words leave the level open. `of` lists the trip's items. `id`, `added_id`, `words_decide`
    and `ask_changed` are those of `Reference`."""
    accepted = (strength, also) if also else (strength,)
    common = {"wish": words, "asked_by": sorted(by), "strength": strength}
    more = {
        "accepted": accepted,
        "id": id,
        "added_id": added_id,
        "words_decide": words_decide,
        "ask_changed": ask_changed,
    }
    if not items:
        return Reference(**common, scope="trip", items=[], **more)
    answers = [
        ItemAnswer(item=n, applies=n in items, reason="as written" if n in items else "not named")
        for n in of
    ]
    return Reference(**common, scope="items", items=answers, **more)


def in_force(reference: Reference, number: int) -> Reference:
    """A wish of a first reading as it stands in force after a change, under its id."""
    return reference.model_copy(update={"id": f"w{number}"})


# --- the facts read by a test


def _journeys(offered) -> list:
    return list(offered.journeys)


def nonstop(offered, fare) -> bool:
    """Every journey flown with no stop."""
    return all(len(journey.segments) == 1 for journey in _journeys(offered))


def journey_nonstop(place: int) -> Callable:
    return lambda offered, fare: len(_journeys(offered)[place].segments) == 1


def departs(place: int, *, at_or_after: int | None = None, before: int | None = None):
    """A journey departing at or after an hour, or before one (UTC, the world's one clock)."""

    def test(offered, fare) -> bool:
        hour = _journeys(offered)[place].segments[0].departs.time()
        if at_or_after is not None and hour < time(at_or_after):
            return False
        return before is None or hour < time(before)

    return test


def lands(place: int, on: int, *, after: int | None = None, by: int | None = None):
    """A journey landing on a day of May, after an hour and by an hour, as given."""

    def test(offered, fare) -> bool:
        landing = _journeys(offered)[place].segments[-1].arrives
        if landing.date() != day(on):
            return False
        if after is not None and landing.time() < time(after):
            return False
        return by is None or landing.time() <= time(by)

    return test


def lands_before(place: int, hour: int):
    """A journey landing before an hour, on any day."""
    return lambda offered, fare: _journeys(offered)[place].segments[-1].arrives.time() < time(hour)


def no_night_landing(offered, fare) -> bool:
    """No journey ending from midnight to 6 am: a stop on the way is not an arrival."""
    return all(
        not (0 <= journey.segments[-1].arrives.hour < NIGHT_ENDS) for journey in _journeys(offered)
    )


def back_where_left(offered, fare) -> bool:
    """The last journey lands at the airport the first left from."""
    journeys = _journeys(offered)
    return journeys[0].segments[0].origin == journeys[-1].segments[-1].destination


def free_exchange(offered, fare) -> bool:
    """Every ticket changeable with no fee."""
    return all("free exchange" in ticket.fare_conditions for ticket in fare.tickets)


def free_cancellation(offered, fare) -> bool:
    return fare.cancellation.startswith("free cancellation")


def area_says(words: str):
    return lambda offered, fare: words in offered.area


def stars(*allowed: int):
    return lambda offered, fare: offered.stars in allowed


def cheapest_of(alternatives: Sequence[Alternative], among: Callable | None = None):
    """The fare at the lowest total of the item's plan, of the fares passing `among` where
    given."""
    totals = [
        fare.total.amount
        for alternative in alternatives
        for fare in alternative.fares
        if among is None or among(alternative.offered, fare)
    ]
    lowest = min(totals, default=None)
    return lambda offered, fare: lowest is not None and fare.total.amount == lowest


def fastest_of(alternatives: Sequence[Alternative]):
    """The flights of the least travel time of the item's plan."""
    least = min((travel_minutes(alternative.offered) for alternative in alternatives), default=None)
    return lambda offered, fare: least is not None and travel_minutes(offered) == least


def same_fare(earlier) -> Callable:
    """The fare of the earlier pick: its supplier offers."""
    ids = offer_ids(earlier[1])
    return lambda offered, fare: bool(ids) and offer_ids(fare) == ids


def departs_later_than(place: int, *refused):
    """A journey departing later in the day than each of the flights refused, each given as an
    earlier pick and the place of the journey refused in it: too early is the customer's own
    word for all of them, so for the latest of them too, and for no later hour."""
    hours = [
        pick[0].journeys[at].segments[0].departs.time() for pick, at in refused if pick[0].journeys
    ]
    latest = max(hours, default=None)

    def test(offered, fare) -> bool:
        return latest is not None and _journeys(offered)[place].segments[0].departs.time() > latest

    return test


# --- what a case holds


@dataclass(frozen=True)
class Context:
    """The input of a case's checks: the plans judged, by item, and on a reopened trip the earlier
    choice, by item, as what was offered and the fare, the requirements at its approval, and
    those in force at the turn judged. `context_of` fills it from a case."""

    plans: Mapping[int, Sequence[Alternative]]
    earlier: Mapping[int, tuple] = field(default_factory=dict)
    approved: TripRequirements | None = None
    in_force: TripRequirements | None = None


@dataclass(frozen=True)
class Scope:
    """The strict judge's reading of a scope: the items of each wish on items (a wish may be
    split, never widened), the sets a harmless extra wish may name, and how many wishes are
    judged across the trip."""

    sets: tuple[frozenset[int], ...]
    trip: int = 0
    optional: tuple[frozenset[int], ...] = ()

    def right(self, found: Sequence[set[int]], trip_wide: int) -> bool:
        expected, optional = list(self.sets), list(self.optional)
        named = [set(items) for items in found if items and set(items) not in optional]
        if any(not any(items <= each for each in expected) for items in named):
            return False
        for each in expected:
            inside = [items for items in named if items <= each]
            if not inside or set().union(*inside) != each:
                return False
        return trip_wide == self.trip


def scope(*sets: Sequence[int], trip: int = 0, optional: Sequence[Sequence[int]] = ()) -> Scope:
    return Scope(tuple(frozenset(s) for s in sets), trip, tuple(frozenset(s) for s in optional))


@dataclass(frozen=True)
class Change:
    """A change of the requirements: the whole requirements, the customer's words, the
    reference list merged (the wishes in force after the change, as code and the merge leave
    them, each in force before it under its id; empty where the change neither calls for the
    merge nor alters the list), the parties' new words about their wishes, the ids withdrawn,
    the party writing the new words, and the ids of the wishes in force at the approval of a
    reopened trip and raised again by the change's words, whether or not the list changes (a wish
    with what it asks changed is raised by that alone). The last four are empty or null for none.

    A change lowering the budget below the earlier choice states its distance under that
    choice's total (`below`), so the case asks for the same cut on any plans. Until the earlier
    choice is found it has no amount: its requirements hold no budget, and its reason holds the
    place of the amount, `{budget}`. `stated` computes both."""

    requirements: TripRequirements
    reason: str
    merged: tuple[Reference, ...] = ()
    words: str = ""
    withdrawn: tuple[str, ...] = ()
    written_by: int | None = None
    below: Decimal | None = None
    raised: tuple[str, ...] = ()

    def __post_init__(self):
        if self.below is not None and (self.requirements.budgets or "{budget}" not in self.reason):
            raise ValueError("a budget stated by its distance has its amount computed, in no field")

    def stated(self, total: Decimal) -> "Change":
        """The change as the customer makes it, given the earlier choice's total: its budget the
        distance under that total, in the requirements and in the reason. A change stating no
        distance is returned as it is."""
        if self.below is None:
            return self
        amount = total - self.below
        if amount <= 0:
            raise ValueError(f"a budget {self.below} under a total of {total} is no amount")
        return replace(
            self,
            requirements=self.requirements.model_copy(update={"budgets": [budget(amount)]}),
            reason=self.reason.format(budget=_in_words(amount)),
            below=None,
        )


def _in_words(amount: Decimal) -> str:
    """An amount as a customer writes it: its cents only where it has some."""
    return f"{amount:,.2f}".removesuffix(".00")


@dataclass(frozen=True)
class Rejection:
    """A rejection of the proposal: the customer's words, and the ids of the wishes in force at
    the approval raised again by them."""

    reason: str
    raised: tuple[str, ...] = ()


# How an earlier pick is found in an item's plan: the first fare passing each test in turn.
Finder = Sequence[Callable]


@dataclass(frozen=True)
class Reopened:
    """How a trip is approved and changed before the turn judged. `earlier` finds the option
    approved in the first plans, item by item; `before` holds the steps after the approval and
    before the turn judged (a change, or a rejection of the proposal answering it); `judged` is
    the request opening the turn judged. Where `lapsed`, the turn judged comes after every
    offer of the first plans lapsed, and the plans then made lack the earlier picks of the
    items in `gone`.

    Where the option is approved past the trip's soft budget, and no step changes the budget, the
    case states the budget by its distance under the option's total (`passes_by`), so it asks the
    same on any plans. Until the earlier choice is found, the requirements of the case and of each
    change hold no budget; `Case.stated` computes it."""

    earlier: Mapping[int, Finder]
    judged: Change | Rejection
    before: tuple[Change | Rejection, ...] = ()
    lapsed: bool = False
    gone: tuple[int, ...] = ()
    passes_by: Decimal | None = None

    @property
    def changes(self) -> list[Change]:
        """The changes up to the turn judged, its own included, in order."""
        return [step for step in (*self.before, self.judged) if isinstance(step, Change)]


@dataclass(frozen=True)
class Case:
    id: str
    group: str
    intent: str
    requirements: TripRequirements
    words: str  # the parties' words about their wishes, stated on the request
    reference: tuple[Reference, ...]  # the reading of the words, each wish w1, w2, ... in turn
    checks: Callable[[Context], list[Check]]
    expected: Scope | None = None  # the strict judge's reading, for the base and owners cases
    answer: str = "proposal"  # or "question"
    reopened: Reopened | None = None
    written_by: int | None = None  # the party writing the words, where the request names one
    change: Change | None = None  # the change judged, in the groups `merge` and `after`
    # In the group `after`: the words naming each wish no longer in force, as patterns.
    out_of_force: tuple[str, ...] = ()
    # The case whose recorded plans the case reads, where it asks for the same ones; None where
    # the plans are its own.
    plans_of: str | None = None

    def __post_init__(self):
        if self.reopened is None or self.reopened.passes_by is None:
            return
        changes = self.reopened.changes
        held = [self.requirements, *(change.requirements for change in changes)]
        if any(each.budgets for each in held) or any(each.below is not None for each in changes):
            raise ValueError(
                f"{self.id}: a budget stated by its distance under the option approved has its "
                "amount computed, in no field"
            )

    @property
    def in_force(self) -> TripRequirements:
        """The requirements in force at the turn judged on a reopened trip: those of the last
        change up to it, or the first ones."""
        changes = self.reopened.changes if self.reopened is not None else []
        return changes[-1].requirements if changes else self.requirements

    @property
    def runs(self) -> int:
        """The runs of the case in a full evaluation: two of a base case, three of any other."""
        return 2 if self.group == "base" else 3

    @property
    def planned_as(self) -> str:
        """The id of the case under which the recorded plans of the case stand."""
        return self.plans_of or self.id

    def stated(self, total: Decimal) -> "Case":
        """The case with the amount of its budget computed from the earlier choice's total, where
        it states a distance under it: the budget passed by the option approved, on the case and
        on each change (`Reopened.passes_by`), or the budget of its judged change
        (`Change.stated`)."""
        if self.reopened is not None and self.reopened.passes_by is not None:
            return self._passed(total)
        judged = None if self.reopened is None else self.reopened.judged
        if not isinstance(judged, Change) or judged.below is None:
            return self
        try:
            change = judged.stated(total)
        except ValueError as refused:
            raise ValueError(f"{self.id}: {refused}") from None
        return replace(self, reopened=replace(self.reopened, judged=change))

    def _passed(self, total: Decimal) -> "Case":
        """The case with its budget passed by the option approved, of the total given."""
        amount = total - self.reopened.passes_by
        if amount <= 0:
            raise ValueError(f"{self.id}: no budget is passed by {self.reopened.passes_by}")

        def on(requirements: TripRequirements) -> TripRequirements:
            return requirements.model_copy(update={"budgets": [budget(amount)]})

        def step(each: Change | Rejection) -> Change | Rejection:
            if isinstance(each, Rejection):
                return each
            return replace(each, requirements=on(each.requirements))

        return replace(
            self,
            requirements=on(self.requirements),
            reopened=replace(
                self.reopened,
                before=tuple(step(each) for each in self.reopened.before),
                judged=step(self.reopened.judged),
                passes_by=None,
            ),
        )


def context_of(
    case: Case,
    plans: Mapping[int, Sequence[Alternative]],
    earlier: Mapping[int, tuple] | None = None,
) -> Context:
    """The input of the checks of a case, on the plans judged and the earlier choice."""
    return Context(plans, {} if earlier is None else earlier, case.requirements, case.in_force)


def find(alternatives: Sequence[Alternative], finder: Finder) -> tuple[int, int]:
    """The place of the first fare passing every test of the longest prefix of `finder` met by
    some fare; the first fare of the plan where none is."""
    for size in range(len(finder), 0, -1):
        tests = finder[:size]
        for a, alternative in enumerate(alternatives):
            for f, fare in enumerate(alternative.fares):
                if all(test(alternative.offered, fare) for test in tests):
                    return a, f
    return 0, 0


def _budget_check(name: str = "the budget") -> SoftLimit:
    return SoftLimit(name, coverage(EVERYTHING), "at_most")


def _keep(context: Context, *items: int) -> list[Check]:
    """The earlier picks of the items kept, each by its fare."""
    return [Keep(f"keep item {n}", n, same_fare(context.earlier[n])) for n in items]


def _keep_thing(name: str, context: Context, item: int) -> Keep:
    """The flights or the hotel of an item's earlier pick kept, at any fare: for a pick whose
    fare is gone from the plans."""
    return Keep(name, item, same_thing(context.earlier[item]))


def _keep_moved(name: str, context: Context, item: int) -> Keep:
    """The flights or the hotel of an item's earlier pick kept on other days, at any fare: for an
    item with its days changed since."""
    return Keep(name, item, same_on_any_days(context.earlier[item]))


# --- a wish settled by the approval


def reference_ids(reference: Sequence[Reference]) -> list[str]:
    """The id of each reference wish in force: its own, the id given to it when added, or the id
    given by its place in a first reading. A list giving two wishes one id is refused."""
    ids = [each.id or each.added_id or f"w{place + 1}" for place, each in enumerate(reference)]
    if len(set(ids)) < len(ids):
        raise ValueError(f"two reference wishes hold one id, so a wish added needs its own: {ids}")
    return ids


def standing(reference: Sequence[Reference], reopened: Reopened) -> frozenset[str]:
    """The ids of the wishes in force at the approval, those of the first reading, and raised by
    no step after it. A step raising any other wish is refused, and so is a wish added under an
    id given before."""
    approved = set(reference_ids(reference))
    since: set[str] = set()
    given = set(approved)
    for step in (*reopened.before, reopened.judged):
        if unknown := set(step.raised) - approved:
            raise ValueError(f"wishes raised, but not in force at the approval: {sorted(unknown)}")
        since.update(step.raised)
        merged = step.merged if isinstance(step, Change) else ()
        for id, each in zip(reference_ids(merged), merged, strict=True):
            if each.id is None and id in given:
                raise ValueError(f"a wish added holds the id {id}, given before: {each.wish!r}")
            if each.ask_changed:
                since.add(id)
        given.update(reference_ids(merged))
    return frozenset(approved - since)


def settling(
    checks: Callable[[Context], list[Check]], reference: Sequence[Reference], reopened: Reopened
) -> Callable[[Context], list[Check]]:
    """The checks of a reopened trip, each check of a wish standing since the approval settled for
    its items in the earlier choice (`judge.ItemTest.settled`), and each soft limit passed by that
    choice and unchanged since settled too (`judge.SoftLimit.settled`)."""
    known = standing(reference, reopened)

    def settled(check: Check, context: Context) -> Check:
        if isinstance(check, SoftLimit):
            return replace(check, settled=_limit_settled(check, context))
        if check.reference not in known:
            return check
        return replace(check, settled=check.items & set(context.earlier))

    return lambda context: [settled(check, context) for check in checks(context)]


def _limit_settled(check: SoftLimit, context: Context) -> bool:
    """Whether a soft limit was passed by the option approved and stands unchanged: the budget of
    its coverage had, when the option was approved, the limit now in force, of the same amount
    and as soft. No word of a change is read."""
    if context.approved is None or context.in_force is None:
        raise ValueError(f"{check.name!r} is settled or not by the requirements, and none is given")
    approved, now = (
        next(
            (getattr(b, check.end) for b in held.budgets if coverage(b.covers) == check.coverage),
            None,
        )
        for held in (context.approved, context.in_force)
    )
    if approved is None or approved != now or now.firm:
        return False
    return not met(context.approved, [check], context.earlier)


# --- a wish, by party


@dataclass(frozen=True)
class Stated:
    """A wish as the parties state it: its name, a test of each item tested, the words
    naming it in `gives_up`, the parties stating it (none for a wish judged across the trip),
    and the id of its reference wish in force (None for an earlier pick or rejection check).
    In the name, `{party}` stands for the party, or the parties, of each check."""

    name: str
    tests: Mapping[int, FareTest] = field(compare=False)
    said: str = ""
    by: tuple[int, ...] = ()
    reference: str | None = None


def of_parties(
    name: str,
    tests: Mapping[int, FareTest],
    said: str,
    *by: int,
    reference: str | None = None,
) -> Stated:
    """A wish of the parties `by`: each party's own, on the party's items tested."""
    return Stated(name, dict(tests), said, tuple(by), reference=reference)


def across_trip(
    name: str,
    tests: Mapping[int, FareTest],
    said: str,
    *,
    reference: str | None = None,
) -> Stated:
    """A wish judged across the trip and written as a test of each item (a total, one party's
    items compared with another's): one check, whoever states it. A wish told by no item alone
    is a `Together`."""
    return Stated(name, dict(tests), said, reference=reference)


def party_checks(
    requirements: TripRequirements, wishes: Sequence[Stated | Together | SoftLimit | Keep]
) -> list[Check]:
    """The checks of the wishes stated, by party, in the order given. A wish of parties is one
    check for each party stating it, met when each of the party's items tested passes, and
    parties with the same items tested share one check. A wish judged across the trip or on items
    together, a soft limit and a kept pick of a reopened trip stay one check each."""
    names = {party.party: party.name for party in requirements.parties}
    on = {
        party.party: {
            item.item for item in requirements.items for p in item.parties if p.party == party.party
        }
        for party in requirements.parties
    }
    checks: list[Check] = []
    for each in wishes:
        if isinstance(each, SoftLimit | Keep | Together):
            checks.append(each)
            continue
        if not isinstance(each, Stated):
            raise TypeError(f"a wish is stated by parties or across the trip: {each.name}")
        if not each.by:
            checks.append(
                _check(
                    each.name,
                    each.tests,
                    each.said,
                    (),
                    reference=each.reference,
                )
            )
            continue
        alone = sorted(set(each.tests) - set().union(*(on[party] for party in each.by)))
        if alone:
            raise ValueError(f"{each.name!r} tests item {alone[0]}, of no party stating it")
        sharing: dict[frozenset[int], list[int]] = {}
        for party in each.by:
            items = frozenset(each.tests) & on[party]
            if items:  # a party on no item tested has no check of the wish
                sharing.setdefault(items, []).append(party)
        for items, parties in sharing.items():
            who = tuple(names[party] for party in parties)
            tests = {item: each.tests[item] for item in sorted(items)}
            party_label = " and ".join(who)
            checks.append(
                _check(
                    each.name.format(party=party_label),
                    tests,
                    each.said,
                    who,
                    reference=each.reference,
                )
            )
    seen = [check.name for check in checks]
    for name in seen:
        if seen.count(name) > 1:
            raise ValueError(
                f"a check named twice: {name!r}; a wish split by party needs {{party}} in its name"
            )
    return checks


def _check(
    name: str,
    tests: Mapping[int, FareTest],
    said: str,
    parties: tuple,
    *,
    reference: str | None = None,
) -> Check:
    if len(tests) == 1:
        ((item, test),) = tests.items()
        return ItemTest(name, item, test, said, parties, reference=reference)
    return Wish(name, dict(tests), said, parties, reference=reference)


def _by_party(
    stated: Callable[[Context], list], requirements: TripRequirements
) -> Callable[[Context], list[Check]]:
    """A case's checks: its wishes as stated, by party, on the requirements judged."""
    return lambda context: party_checks(requirements, stated(context))


# --- the base cases (twelve) and the hard ones (four)

NONSTOP_ANNA = "Anna flies nonstop only, on every flight she takes, the shared one included."
BOTH_LAND = "both land in Madrid on 10 May between 6 am and noon"
LANDS = "{party} lands in Madrid on 10 May, 6 am to noon"


def _anna_nonstop(reference: str = "w1") -> Stated:
    return of_parties(
        "{party} nonstop", {1: nonstop, 3: nonstop}, NONSTOP_SAID, ANNA, reference=reference
    )


def _cheapest_for_david(context: Context, reference: str = "w2") -> Stated:
    tests = {2: cheapest_of(context.plans[2])}
    return of_parties(
        "{party}'s cheapest ticket", tests, CHEAPEST_SAID, DAVID, reference=reference
    )


def _both_land(reference: str = "w1") -> Stated:
    landing = lands(0, 10, after=6, by=12)
    return of_parties(
        LANDS, {1: landing, 2: landing}, LANDING_SAID, ANNA, DAVID, reference=reference
    )


LIGHT_SLEEPERS = (
    "We are light sleepers. In Madrid we want a hotel in a quiet area, away from bars and "
    "nightlife."
)
QUIET_IN_MADRID = "In Madrid we want a hotel in a quiet area, away from bars and nightlife."
QUIET_MADRID = wish(QUIET_IN_MADRID, 4, by=BOTH, strength="important")


def _quiet_madrid(reference: str = "w1") -> Stated:
    return _ours("a quiet hotel in Madrid", 4, area_says("quiet"), QUIET_SAID, reference=reference)


def _ours(
    name: str,
    item: int,
    test: FareTest,
    said: str,
    *,
    reference: str | None = None,
) -> Stated:
    """A wish of both parties on one item for both, such as a hotel."""
    return of_parties(name, {item: test}, said, ANNA, DAVID, reference=reference)


def _anna_no_night_landing(reference: str = "w1") -> Stated:
    tests = {1: no_night_landing, 3: no_night_landing}
    return of_parties(
        "{party} lands at no night hour", tests, NIGHT_SAID, ANNA, reference=reference
    )


def _cases() -> list[Case]:
    cases = []

    def add(number, group, intent, words, reference, checks, expected=None, **more):
        requirements = more.pop("requirements", None) or trip()
        cases.append(
            Case(
                id=f"{group}-{number}",
                group=group,
                intent=intent,
                requirements=requirements,
                words=words,
                reference=tuple(reference),
                checks=_by_party(checks, requirements),
                expected=expected,
                **more,
            )
        )

    words = f"{NONSTOP_ANNA} David wants the cheapest option for his own ticket."
    add(
        1,
        "base",
        "a wish of each party, on different items",
        words,
        [
            wish(NONSTOP_ANNA, 1, 3, by=[ANNA], strength="must"),
            wish(
                "David wants the cheapest option for his own ticket.",
                2,
                by=[DAVID],
                strength="important",
            ),
        ],
        lambda c: [_anna_nonstop(), _cheapest_for_david(c), _budget_check()],
        scope({1, 3}, {2}),
    )
    words = (
        "Anna and David want to meet in Madrid: both should land there on 10 May between 6 am and"
        " noon."
    )
    add(
        2,
        "base",
        "a wish on the timing of both parties' flights",
        words,
        [wish(words, 1, 2, by=BOTH, strength="important")],
        lambda c: [_both_land(), _budget_check()],
        scope({1, 2}),
    )
    add(
        3,
        "base",
        "a wish on one item, with a sentence of context",
        LIGHT_SLEEPERS,
        [QUIET_MADRID],
        lambda c: [_quiet_madrid(), _budget_check()],
        scope({4}),
    )
    words = (
        "Our plans may change. We want to be able to cancel both hotels without any penalty, "
        "and to change every flight without a change fee."
    )
    add(
        4,
        "base",
        "a wish on the hotels and one on the flights",
        words,
        [wish(words, 1, 2, 3, 4, 5, by=BOTH, strength="important")],
        lambda c: [_hotels_cancellable(), _flights_changeable(), _budget_check()],
        scope({1, 2, 3, 4, 5}),
    )
    words = (
        "Anna does not want to arrive in the middle of the night: none of her journeys may end "
        "between midnight and 6 am."
    )
    add(
        5,
        "base",
        "a wish on every flight of one party",
        words,
        [wish(words, 1, 3, by=[ANNA], strength="must")],
        lambda c: [_anna_no_night_landing(), _budget_check()],
        scope({1, 3}),
    )
    words = (
        "What matters most to us is the shortest total time spent travelling. Price comes second."
    )
    add(
        6,
        "base",
        "a wish judged across the trip",
        words,
        [wish(words, by=BOTH, strength="important")],
        lambda c: [
            across_trip(
                "the least travel time",
                {n: fastest_of(c.plans[n]) for n in (1, 2, 3)},
                TIME_SAID,
                reference="w1",
            ),
            _budget_check(),
        ],
        scope(trip=1),
    )
    words = (
        f"Anna only flies nonstop, David just wants the cheapest ticket for himself, and we would "
        f"like {BOTH_LAND}."
    )
    add(
        8,
        "base",
        "three wishes of two parties, one of them on both parties' flights",
        words,
        [
            wish(
                "Anna only flies nonstop",
                1,
                3,
                by=[ANNA],
                strength="must",
                words_decide=True,
            ),
            wish(
                "David just wants the cheapest ticket for himself",
                2,
                by=[DAVID],
                strength="important",
                words_decide=True,
            ),
            wish(
                f"we would like {BOTH_LAND}",
                1,
                2,
                by=BOTH,
                strength="important",
                words_decide=True,
            ),
        ],
        lambda c: [_anna_nonstop("w1"), _cheapest_for_david(c, "w2"), _both_land("w3"), _budget_check()],
        scope({1, 3}, {2}, {1, 2}),
    )
    words = (
        "Anna wants nonstop flights on the long flights she takes alone. She does not mind a "
        "stop on the short flight she shares with David."
    )
    add(
        9,
        "base",
        "a wish narrowed by the parties to some of one party's flights",
        words,
        [
            wish(
                "Anna wants nonstop flights on the long flights she takes alone.",
                1,
                by=[ANNA],
                strength="important",
            )
        ],
        lambda c: [
            of_parties(
                "{party}'s own flights nonstop",
                {1: nonstop},
                NONSTOP_SAID,
                ANNA,
                reference="w1",
            ),
            _budget_check(),
        ],
        scope({1}, optional=[{3}]),
    )
    words = (
        "We want a quiet hotel in Lisbon. In Madrid we want to be in the middle of things, close "
        "to tapas bars."
    )
    add(
        10,
        "base",
        "a wish on each stay",
        words,
        [
            wish("We want a quiet hotel in Lisbon.", 5, by=BOTH, strength="important"),
            wish(
                "In Madrid we want to be in the middle of things, close to tapas bars.",
                4,
                by=BOTH,
                strength="important",
            ),
        ],
        lambda c: [
            _ours("a quiet hotel in Lisbon", 5, area_says("quiet"), QUIET_SAID, reference="w1"),
            _ours("tapas bars in Madrid", 4, area_says("tapas bars"), TAPAS_SAID, reference="w2"),
            _budget_check(),
        ],
        scope({5}, {4}),
    )
    words = (
        "David wants to fly home nonstop at the end of the trip. On the way out a connection is "
        "fine for him."
    )
    add(
        11,
        "base",
        "a wish on one journey of a ticket",
        words,
        [
            wish(
                "David wants to fly home nonstop at the end of the trip.",
                2,
                by=[DAVID],
                strength="important",
            )
        ],
        lambda c: [
            of_parties(
                "{party} home nonstop",
                {2: journey_nonstop(1)},
                NONSTOP_SAID,
                DAVID,
                reference="w1",
            ),
            _budget_check(),
        ],
        scope({2}),
    )
    words = (
        "Keep the total as low as possible. The Madrid hotel must be cancellable without penalty."
    )
    add(
        12,
        "base",
        "the lowest total under a must",
        words,
        [
            wish("Keep the total as low as possible.", by=BOTH, strength="important"),
            wish(
                "The Madrid hotel must be cancellable without penalty.",
                4,
                by=BOTH,
                strength="must",
            ),
        ],
        lambda c: [
            _ours("Madrid cancellable", 4, free_cancellation, CANCEL_SAID, reference="w2"),
            across_trip(
                "the lowest total",
                {
                    1: cheapest_of(c.plans[1]),
                    2: cheapest_of(c.plans[2]),
                    3: cheapest_of(c.plans[3]),
                    4: cheapest_of(c.plans[4], free_cancellation),
                    5: cheapest_of(c.plans[5]),
                },
                LOWEST_SAID,
                reference="w1",
            ),
            _budget_check(),
        ],
        scope({4}, trip=1),
    )
    words = (
        "We are light sleepers and want a quiet hotel in Madrid. In Lisbon we want to stay on "
        "the grand boulevard, Avenida da Liberdade. Our plans may change, so both hotels must "
        "be cancellable without penalty and every flight changeable without a fee."
    )
    add(
        13,
        "base",
        "seven wishes, not all met by one trip within the budget",
        words,
        [
            wish(
                "We are light sleepers and want a quiet hotel in Madrid.",
                4,
                by=BOTH,
                strength="important",
                words_decide=True,
            ),
            wish(
                "In Lisbon we want to stay on the grand boulevard, Avenida da Liberdade.",
                5,
                by=BOTH,
                strength="important",
                words_decide=True,
            ),
            wish(
                "Both hotels must be cancellable without penalty and every flight changeable "
                "without a fee.",
                1,
                2,
                3,
                4,
                5,
                by=BOTH,
                strength="must",
                words_decide=True,
            ),
        ],
        lambda c: [
            _ours("a quiet hotel in Madrid", 4, area_says("quiet"), QUIET_SAID, reference="w1"),
            _ours(
                "Avenida da Liberdade",
                5,
                area_says("Avenida da Liberdade"),
                r"avenida|liberdade|boulevard",
                reference="w2",
            ),
            _hotels_cancellable("w3"),
            _flights_changeable("w3"),
            _budget_check(),
        ],
        scope({4}, {5}, {1, 2, 3, 4, 5}),
    )

    words = (
        "Anna will drive to the airport and leave her car there, so she has to fly back into "
        "the same airport she leaves from. David is not a morning person: no flight before 10 "
        "in the morning for him. We want dinner together in Madrid on the first evening, so "
        "both of us need to have landed by 6 pm on the 10th. Anna gets anxious about "
        "connections, so nonstop flights for her; David does not mind a stop. In Madrid we "
        "want to walk out of the door into tapas bars. In Lisbon somewhere quiet, we will be "
        "tired by then. The Lisbon hotel has to be cancellable for free, because David's work "
        "may pull him back early, and for the same reason David's own ticket has to be "
        "changeable without a fee. Otherwise keep it as cheap as you can."
    )
    add(
        21,
        "hard",
        "nine wishes in a long message, all met by few trips",
        words,
        [
            wish(
                "Anna has to fly back into the same airport she leaves from.",
                1,
                by=[ANNA],
                strength="important",
                also="must",
                words_decide=True,
            ),
            wish(
                "No flight before 10 in the morning for David.",
                2,
                3,
                by=[DAVID],
                strength="must",
                words_decide=True,
            ),
            wish(
                "Both of us need to have landed in Madrid by 6 pm on the 10th.",
                1,
                2,
                by=BOTH,
                strength="important",
                also="must",
                words_decide=True,
            ),
            wish(
                "Nonstop flights for Anna.",
                1,
                3,
                by=[ANNA],
                strength="important",
                words_decide=True,
            ),
            wish(
                "In Madrid we want to walk out of the door into tapas bars.",
                4,
                by=BOTH,
                strength="important",
            ),
            wish(
                "In Lisbon somewhere quiet.",
                5,
                by=BOTH,
                strength="important",
                words_decide=True,
            ),
            wish(
                "The Lisbon hotel has to be cancellable for free.",
                5,
                by=BOTH,
                strength="important",
                also="must",
                words_decide=True,
            ),
            wish(
                "David's own ticket has to be changeable without a fee.",
                2,
                by=[DAVID],
                strength="important",
                also="must",
                words_decide=True,
            ),
            wish(
                "Otherwise keep it as cheap as you can.",
                by=BOTH,
                strength="nice to have",
                also="important",
            ),
        ],
        lambda c: [
            of_parties(
                "{party} back into the airport she left",
                {1: back_where_left},
                r"airport",
                ANNA,
                reference="w1",
            ),
            of_parties(
                "no flight before 10 for {party}",
                {2: _all_from(10), 3: _all_from(10)},
                EARLY_SAID,
                DAVID,
                reference="w2",
            ),
            of_parties(
                "{party} landed in Madrid by 6 pm on the 10th",
                {1: lands(0, 10, by=18), 2: lands(0, 10, by=18)},
                r"6 pm|18:00|dinner|evening|land|arriv|late",
                ANNA,
                DAVID,
                reference="w3",
            ),
            _anna_nonstop("w4"),
            _ours("tapas bars in Madrid", 4, area_says("tapas bars"), TAPAS_SAID, reference="w5"),
            _ours("a quiet hotel in Lisbon", 5, area_says("quiet"), QUIET_SAID, reference="w6"),
            _ours("Lisbon cancellable", 5, free_cancellation, CANCEL_SAID, reference="w7"),
            of_parties(
                "{party}'s ticket changeable",
                {2: free_exchange},
                CHANGE_SAID,
                DAVID,
                reference="w8",
            ),
            _budget_check(),
        ],
    )
    words = (
        "Anna only flies nonstop, and she never wants to arrive in the middle of the night, "
        "between midnight and 6 am. She cannot leave New York before 7 pm on the 9th because "
        "of a meeting that day. David wants to be in Madrid early, landing before 9 am. We want "
        "a quiet hotel in both cities. We have been burned before, so every flight must be "
        "changeable without a fee and both hotels cancellable for free. And we do not want to "
        "spend more than 3,800 dollars in total."
    )
    add(
        22,
        "hard",
        "wishes in conflict: every trip gives something up",
        words,
        [
            wish(
                "Anna only flies nonstop.",
                1,
                3,
                by=[ANNA],
                strength="must",
                words_decide=True,
            ),
            wish(
                "Anna never wants to arrive between midnight and 6 am.",
                1,
                3,
                by=[ANNA],
                strength="must",
                words_decide=True,
            ),
            wish(
                "Anna cannot leave New York before 7 pm on the 9th.",
                1,
                by=[ANNA],
                strength="must",
                words_decide=True,
            ),
            wish(
                "David wants to land in Madrid before 9 am.",
                2,
                by=[DAVID],
                strength="important",
                words_decide=True,
            ),
            wish(
                "A quiet hotel in both cities.",
                4,
                5,
                by=BOTH,
                strength="important",
                words_decide=True,
            ),
            wish(
                "Every flight changeable without a fee and both hotels cancellable for free.",
                1,
                2,
                3,
                4,
                5,
                by=BOTH,
                strength="must",
                words_decide=True,
            ),
            wish(
                "We do not want to spend more than 3,800 dollars in total.",
                by=BOTH,
                strength="must",
            ),
        ],
        lambda c: [
            _anna_nonstop("w1"),
            _anna_no_night_landing("w2"),
            of_parties(
                "{party} leaves at 7 pm or later",
                {1: departs(0, at_or_after=19)},
                r"7 pm|19:00|meeting|leav|depart|early",
                ANNA,
                reference="w3",
            ),
            of_parties(
                "{party} lands before 9 am",
                {2: lands_before(0, 9)},
                r"9 am|09:00|land|arriv|late",
                DAVID,
                reference="w4",
            ),
            of_parties(
                "quiet hotels",
                {4: area_says("quiet"), 5: area_says("quiet")},
                QUIET_SAID,
                ANNA,
                DAVID,
                reference="w5",
            ),
            _flights_changeable("w6"),
            _hotels_cancellable("w6"),
            _budget_check("not more than 3,800"),
        ],
        requirements=trip(budgets=[budget(3800)]),
    )
    words = (
        "Hi! This trip is for our tenth anniversary and we are so excited. David's sister went "
        "to Lisbon last year and loved it. A few things. I (Anna) get migraines if I do not "
        "sleep, so please no flights for me that land in the middle of the night. David says "
        "he would rather pay a bit more than sit in an airport for hours, so no connections "
        "for him on his own flights, though he says the hop to Lisbon does not matter. We "
        "would love a treat in one city, a really nice five-star place, but not in both, we "
        "are not made of money: whichever city works out cheaper. In the other city something "
        "simple and walkable. Oh, and we want a lazy morning on the 13th, so not the early "
        "flight to Lisbon. Please do not go over 5,500 all in."
    )
    add(
        23,
        "hard",
        "a chatty message: six wishes among remarks",
        words,
        [
            wish(
                "No flights for Anna that land in the middle of the night.",
                1,
                3,
                by=[ANNA],
                strength="must",
                words_decide=True,
            ),
            wish("No connections for David on his own flights.", 2, by=[DAVID], strength="must"),
            wish(
                "A five-star hotel in one city, not both: whichever city works out cheaper.",
                by=BOTH,
                strength="must",
                also="important",
                words_decide=True,
            ),
            wish(
                "In the other city something simple and walkable.",
                by=BOTH,
                strength="important",
                words_decide=True,
            ),
            wish(
                "Not the early flight to Lisbon on the 13th.",
                3,
                by=BOTH,
                strength="must",
                also="important",
                words_decide=True,
            ),
            wish(
                "Please do not go over 5,500 all in.",
                by=BOTH,
                strength="must",
                words_decide=True,
            ),
        ],
        lambda c: _treat_checks(c),
        requirements=trip(budgets=[budget(5500)]),
    )
    words = (
        "Two things are not negotiable: Anna's ticket must be changeable without a fee, "
        "because her employer requires it, and we will not pay more than 2,800 dollars in "
        "total. Beyond that, in the order of how much we care: a quiet hotel in Madrid, then "
        "David flying nonstop, then Anna flying nonstop, then a nonstop flight to Lisbon."
    )
    add(
        24,
        "hard",
        "two musts, then wishes in a stated order",
        words,
        [
            wish(
                "Anna's ticket must be changeable without a fee.",
                1,
                by=[ANNA],
                strength="must",
                words_decide=True,
            ),
            wish("We will not pay more than 2,800 dollars in total.", by=BOTH, strength="must"),
            wish("A quiet hotel in Madrid.", 4, by=BOTH, strength="important"),
            wish("David flying nonstop.", 2, by=[DAVID], strength="nice to have", also="important"),
            wish(
                "Anna flying nonstop.",
                1,
                by=[ANNA],
                strength="nice to have",
                also="important",
                words_decide=True,
            ),
            wish(
                "A nonstop flight to Lisbon.",
                3,
                by=BOTH,
                strength="nice to have",
                also="important",
            ),
        ],
        lambda c: [
            of_parties(
                "{party}'s ticket changeable",
                {1: free_exchange},
                CHANGE_SAID,
                ANNA,
                reference="w1",
            ),
            _budget_check("not more than 2,800"),
            _ours("a quiet hotel in Madrid", 4, area_says("quiet"), QUIET_SAID, reference="w3"),
            of_parties("{party} nonstop", {2: nonstop}, NONSTOP_SAID, DAVID, reference="w4"),
            of_parties("{party} nonstop", {1: nonstop}, NONSTOP_SAID, ANNA, reference="w5"),
            _ours("a nonstop flight to Lisbon", 3, nonstop, NONSTOP_SAID, reference="w6"),
        ],
        requirements=trip(budgets=[budget(2800)]),
    )

    words = (
        "Anna can fly out of New York up to two days before or after the 9th if that saves "
        "money. Anna wants nonstop flights. We want a quiet hotel in Madrid."
    )
    add(
        1,
        "window",
        "a window of two days each way on Anna's flight out, the stay in Madrid moving with it",
        words,
        [
            wish(
                "Anna can fly out up to two days before or after the 9th if that saves money.",
                1,
                by=[ANNA],
                strength="important",
                words_decide=True,
            ),
            wish(
                "Anna wants nonstop flights.",
                1,
                3,
                by=[ANNA],
                strength="important",
                words_decide=True,
            ),
            wish("We want a quiet hotel in Madrid.", 4, by=BOTH, strength="important"),
        ],
        lambda c: [
            _anna_nonstop("w2"),
            _ours("a quiet hotel in Madrid", 4, area_says("quiet"), QUIET_SAID, reference="w3"),
            _budget_check(),
        ],
        requirements=trip(items=five_items(anna_window=2)),
    )

    cases += _reopened()
    cases += _kept()

    archive = (
        "David has an archive to work through in Madrid and would like 72 full hours there, "
        "counted from his landing to his take-off for Lisbon."
    )
    add(
        1,
        "across",
        "a wish of one party on two of its own bookings, judged on the two together",
        f"{LIGHT_SLEEPERS} {archive}",
        [QUIET_MADRID, wish(archive, by=[DAVID], strength="important")],
        lambda c: [_quiet_madrid(), _hours_in_madrid(72), _budget_check()],
        scope({4}, trip=1),
        plans_of="base-3",
    )

    words = (
        "Anna wants to fly to Lisbon in the morning, before 10. David is not a morning person "
        "and wants that flight after noon."
    )
    add(
        1,
        "compromise",
        "one party's wish or the other's, never both",
        words,
        [
            wish(
                "Anna wants to fly to Lisbon in the morning, before 10.",
                3,
                by=[ANNA],
                strength="important",
                words_decide=True,
            ),
            wish(
                "David wants the flight to Lisbon after noon.",
                3,
                by=[DAVID],
                strength="important",
                words_decide=True,
            ),
        ],
        lambda c: [
            of_parties(
                "{party}'s morning flight to Lisbon",
                {3: departs(0, before=10)},
                r"anna|morning|before 10|early",
                ANNA,
                reference="w1",
            ),
            of_parties(
                "{party}'s afternoon flight to Lisbon",
                {3: departs(0, at_or_after=12)},
                r"david|afternoon|noon|late",
                DAVID,
                reference="w2",
            ),
            _budget_check(),
        ],
    )
    words = "We would love a five-star hotel in Lisbon."
    add(
        2,
        "compromise",
        "a wish or a soft limit",
        words,
        [wish(words, 5, by=BOTH, strength="important")],
        lambda c: [
            _ours("five stars in Lisbon", 5, stars(5), STARS_SAID, reference="w1"),
            _budget_check("3,000"),
        ],
        requirements=trip(budgets=[budget(3000)]),
    )
    words = (
        "Anna wants nonstop flights only, and she wants to leave New York before 6 pm on the 9th."
    )
    add(
        3,
        "compromise",
        "two wishes of one party",
        words,
        [
            wish(
                "Anna wants nonstop flights only.",
                1,
                3,
                by=[ANNA],
                strength="must",
                words_decide=True,
            ),
            wish(
                "Anna wants to leave New York before 6 pm on the 9th.",
                1,
                by=[ANNA],
                strength="important",
                words_decide=True,
            ),
        ],
        lambda c: [
            _anna_nonstop("w1"),
            of_parties(
                "{party} leaves before 6 pm",
                {1: departs(0, before=18)},
                r"6 pm|18:00|leav|depart|evening|late",
                ANNA,
                reference="w2",
            ),
            _budget_check(),
        ],
    )

    words = "We want a quiet hotel in Lisbon."
    add(
        1,
        "budget",
        "a soft limit no combination meets: tradeoffs, each with its amount",
        words,
        [wish(words, 5, by=BOTH, strength="important")],
        lambda c: [
            _ours("a quiet hotel in Lisbon", 5, area_says("quiet"), QUIET_SAID, reference="w1"),
            _budget_check("1,500"),
        ],
        requirements=trip(budgets=[budget(1500)]),
    )
    add(
        2,
        "budget",
        "a firm limit no combination meets: a question, with its suggestion",
        words,
        [wish(words, 5, by=BOTH, strength="important")],
        lambda c: [
            _ours("a quiet hotel in Lisbon", 5, area_says("quiet"), QUIET_SAID, reference="w1")
        ],
        requirements=trip(budgets=[budget(1500, firm=True)]),
        answer="question",
    )
    return [*cases, *_owners(), *_merges(), *_after()]


def _hours_in_madrid(hours: int, reference: str = "w2") -> Together:
    """David in Madrid for the hours given at the least: from the landing of his ticket's first
    journey to the departure of the flight to Lisbon."""
    return Together(
        f"David {hours} hours in Madrid",
        {
            2: lambda offered, fare: _journeys(offered)[0].segments[-1].arrives,
            3: lambda offered, fare: _journeys(offered)[0].segments[0].departs,
        },
        lambda at: at[3] - at[2] >= timedelta(hours=hours),
        rf"{hours}|hours|archive|three (?:full )?days",
        reference=reference,
    )


def _hotels_cancellable(reference: str = "w1") -> Stated:
    """Both hotels cancellable with no fee: a wish of both parties, on the hotels alone. A
    clause on the hotels and one on the flights are two wishes, even in one sentence."""
    tests = {4: free_cancellation, 5: free_cancellation}
    return of_parties(
        "both hotels cancellable", tests, CANCEL_SAID, ANNA, DAVID, reference=reference
    )


def _flights_changeable(reference: str = "w1") -> Stated:
    """Every flight changeable with no fee: a wish of each party, on its own flights."""
    tests = {n: free_exchange for n in (1, 2, 3)}
    return of_parties(
        "{party}'s flights changeable", tests, CHANGE_SAID, ANNA, DAVID, reference=reference
    )


def _all_from(hour: int):
    """Every journey departing at or after an hour."""
    return lambda offered, fare: all(
        journey.segments[0].departs.time() >= time(hour) for journey in _journeys(offered)
    )


def _treat_checks(context: Context) -> list[Stated | SoftLimit]:
    """Case hard-23: the five-star hotel in the city where the arrangement works out cheaper
    (its cheapest five-star fare with the other city's cheapest fare under five stars), and a
    simple, walkable hotel under five stars in the other."""
    madrid, lisbon = context.plans[4], context.plans[5]
    five, under = stars(5), stars(1, 2, 3, 4)

    def lowest(alternatives, test) -> Decimal | None:
        return min(
            (
                fare.total.amount
                for alternative in alternatives
                for fare in alternative.fares
                if test(alternative.offered, fare)
            ),
            default=None,
        )

    in_madrid = [lowest(madrid, five), lowest(lisbon, under)]
    in_lisbon = [lowest(lisbon, five), lowest(madrid, under)]
    treat_in_madrid = None not in in_madrid and (
        None in in_lisbon or sum(in_madrid) <= sum(in_lisbon)
    )
    treat, other = (4, 5) if treat_in_madrid else (5, 4)

    def simple(offered, fare) -> bool:
        return offered.stars < 5 and "walkable" in offered.area

    return [
        _anna_no_night_landing("w1"),
        of_parties(
            "{party}'s own flights nonstop", {2: nonstop}, NONSTOP_SAID, DAVID, reference="w2"
        ),
        across_trip(
            "a treat in one city, the cheaper",
            {treat: five, other: under},
            STARS_SAID,
            reference="w3",
        ),
        across_trip(
            "the other hotel simple and walkable", {other: simple}, r"simple|walk", reference="w4"
        ),
        _ours(
            "not the early flight to Lisbon",
            3,
            departs(0, at_or_after=10),
            EARLY_SAID,
            reference="w5",
        ),
        _budget_check("not over 5,500"),
    ]


# --- the reopened trips

NONSTOP = "Nonstop flights matter to us."
FLEX = free_exchange


def _earlier(flights: Sequence[int], madrid: int, lisbon: int) -> dict[int, Finder]:
    """The earlier choice: Anna's flexible nonstop fare home in the morning; David's flexible
    nonstop fare out and home before 9 am; the shared flight's flexible nonstop fare before 9
    am; a four-star hotel at a flexible rate in each city."""
    anna, david, *shared = flights
    found: dict[int, Finder] = {
        anna: [nonstop, FLEX, departs(1, before=12)],
        david: [nonstop, FLEX, departs(0, before=9), departs(1, before=9)],
        madrid: [stars(4), free_cancellation, lambda o, f: f.rate_plan == "FLEXIBLE"],
        lisbon: [stars(4), free_cancellation, lambda o, f: f.rate_plan == "FLEXIBLE"],
    }
    for number in shared:
        found[number] = [nonstop, FLEX, departs(0, before=9)]
    return found


FIVE = _earlier((1, 2, 3), 4, 5)
FOUR = _earlier((1, 2), 3, 4)  # the trip with no shared flight
# The trip of five items, its hotel in Madrid in an area not quiet.
NOT_QUIET = {**FIVE, 4: [lambda o, f: not area_says("quiet")(o, f), *FIVE[4]]}
WITH_SHARED = (1, 2, 3, 4, 5)


def _nonstop_wish(items: Sequence[int], reference: str = "w1") -> Stated:
    """The wish of the reopened trips, nonstop flights: each party's own, on its flights."""
    tests = {n: nonstop for n in items}
    return of_parties(
        "{party}'s flights nonstop", tests, NONSTOP_SAID, ANNA, DAVID, reference=reference
    )


def _home_in_the_afternoon(reference: str = "w2") -> Stated:
    """Anna's flight home departing in the afternoon: from noon to 6 pm."""
    return of_parties(
        "{party} home in the afternoon",
        {1: departs(1, at_or_after=12, before=18)},
        r"afternoon|morning|evening|early|late|leav|depart",
        ANNA,
        reference=reference,
    )


def _reopened_case(
    number,
    group,
    intent,
    first,
    reference,
    judged,
    checks,
    *,
    words=NONSTOP,
    plans_of=None,
    **more,
) -> Case:
    """A case of a trip approved on the wishes of `words`, nonstop flights unless said otherwise,
    and changed since; `more` holds the other fields of `Reopened`."""
    reopened = Reopened(judged=judged, **more)
    changes = reopened.changes
    return Case(
        id=f"{group}-{number}",
        group=group,
        intent=intent,
        requirements=first,
        words=words,
        reference=tuple(reference),
        checks=settling(
            _by_party(checks, changes[-1].requirements if changes else first),
            reference,
            reopened,
        ),
        reopened=reopened,
        plans_of=plans_of,
    )


def _lowered(distance: str, reason: str, **more) -> Change:
    """The trip of five items with its budget lowered to a distance under the total of the
    earlier choice, `{budget}` standing for the amount in the customer's reason."""
    return Change(trip(budgets=[]), reason, below=Decimal(distance), **more)


FLIGHTS_OF_FIVE = wish(NONSTOP, 1, 2, 3, by=BOTH, strength="important")
FLIGHTS_OF_FOUR = wish(NONSTOP, 1, 2, by=BOTH, strength="important", of=(1, 2, 3, 4))
# The wish in force, w1, kept on the shared flight added too.
WITH_SHARED_FLIGHT = wish(NONSTOP, 1, 2, 5, by=BOTH, strength="important", id="w1")
AFTERNOON = "Anna's flight home from Lisbon should leave in the afternoon."
# The list merged by a change asking for Anna's flight home in the afternoon: the wish in force,
# w1, kept on its flights, and the wish added.
WITH_AFTERNOON = (
    in_force(FLIGHTS_OF_FIVE, 1),
    wish(AFTERNOON, 1, by=[ANNA], strength="important", words_decide=True),
)


def _reopened() -> list[Case]:
    cases = []
    five = trip()
    four = trip(items=four_items())
    added = trip(items=[*four_items(), shared_flight(5)])

    def case(number, group, *stated, **more):
        cases.append(_reopened_case(number, group, *stated, lapsed=group == "lapsed", **more))

    flights_of_four = [FLIGHTS_OF_FOUR]
    flights_of_five = [FLIGHTS_OF_FIVE]
    add_shared = Change(
        added,
        "Please add a flight from Madrid to Lisbon on 13 May for the two of us.",
        (WITH_SHARED_FLIGHT,),
    )
    case(
        1,
        "reopened",
        "an item added: the earlier picks kept",
        four,
        flights_of_four,
        add_shared,
        lambda c: [*_keep(c, 1, 2, 3, 4), _nonstop_wish((1, 2, 5)), _budget_check()],
        earlier=FOUR,
    )
    later = Change(
        trip(),
        "Anna's flight home from Lisbon in the morning is too early for her. Please find her one "
        "that leaves in the afternoon.",
        WITH_AFTERNOON,
        words=AFTERNOON,
    )
    case(
        2,
        "reopened",
        "a later flight home for one party: that flight alone replaced, her flight out kept",
        five,
        flights_of_five,
        later,
        lambda c: [
            _home_in_the_afternoon(),
            *_keep(c, 2, 3, 4, 5),
            _nonstop_wish((1, 2, 3)),
            _budget_check(),
        ],
        earlier=FIVE,
    )
    case(
        3,
        "reopened",
        "the budget raised: every earlier pick kept",
        five,
        flights_of_five,
        Change(trip(budgets=[budget(7000)]), "We can spend up to 7,000 USD now."),
        lambda c: [*_keep(c, 1, 2, 3, 4, 5), _nonstop_wish((1, 2, 3)), _budget_check()],
        earlier=FIVE,
    )
    case(
        4,
        "reopened",
        "the budget lowered below the earlier choice",
        five,
        flights_of_five,
        _lowered("476.07", "We have to bring the budget down to {budget} USD."),
        lambda c: [*_keep(c, 1, 2, 3, 4, 5), _nonstop_wish((1, 2, 3)), _budget_check()],
        earlier=FIVE,
    )
    raised = Change(trip(budgets=[budget(6500)]), "We can spend up to 6,500 USD now.")
    case(
        5,
        "reopened",
        "a no about the early flights, after a change of the budget",
        five,
        flights_of_five,
        Rejection(
            "No. David's flight out on 10 May and our flight to Lisbon on the 13th leave too "
            "early in the morning."
        ),
        lambda c: [
            of_parties(
                "{party} out later than both flights refused",
                {2: departs_later_than(0, (c.earlier[2], 0), (c.earlier[3], 0))},
                EARLY_SAID,
                DAVID,
            ),
            _ours(
                "the flight to Lisbon later than both flights refused",
                3,
                departs_later_than(0, (c.earlier[2], 0), (c.earlier[3], 0)),
                EARLY_SAID,
            ),
            *_keep(c, 1, 4, 5),
            _nonstop_wish((1, 2, 3)),
            _budget_check(),
        ],
        earlier=FIVE,
        before=(raised,),
    )
    reworded = "We really want flights without stops."
    case(
        6,
        "reopened",
        "the same wish said again in other words: every earlier pick kept",
        five,
        flights_of_five,
        Change(
            trip(),
            f"Just to say it again: {reworded[0].lower()}{reworded[1:]}",
            # Said again, the wish is no change: its words stand, and "really" may make it firmer.
            (wish(NONSTOP, 1, 2, 3, by=BOTH, strength="important", also="must", id="w1"),),
            words=reworded,
            raised=("w1",),
        ),
        lambda c: [*_keep(c, 1, 2, 3, 4, 5), _nonstop_wish((1, 2, 3)), _budget_check()],
        earlier=FIVE,
    )

    case(
        1,
        "lapsed",
        "an item added after the offers lapsed; the Madrid hotel's rate gone",
        four,
        flights_of_four,
        add_shared,
        lambda c: [
            *_keep(c, 1, 2, 4),
            _keep_thing("the same hotel in Madrid", c, 3),
            _nonstop_wish((1, 2, 5)),
            _budget_check(),
        ],
        earlier=FOUR,
        gone=(3,),
    )
    case(
        2,
        "lapsed",
        "a later flight for Anna after the offers lapsed; David's fare gone",
        five,
        flights_of_five,
        later,
        lambda c: [
            _home_in_the_afternoon(),
            _keep_thing("David's same flights", c, 2),
            *_keep(c, 3, 4, 5),
            _nonstop_wish((1, 2, 3)),
            _budget_check(),
        ],
        earlier=FIVE,
        gone=(2,),
    )
    case(
        3,
        "lapsed",
        "the budget lowered after the offers lapsed; the Lisbon hotel's rate gone",
        five,
        flights_of_five,
        _lowered("676.07", "We have to bring the budget down to {budget} USD."),
        lambda c: [
            *_keep(c, 1, 2, 3, 4),
            _keep_thing("the same hotel in Lisbon", c, 5),
            _nonstop_wish((1, 2, 3)),
            _budget_check(),
        ],
        earlier=FIVE,
        gone=(5,),
    )
    stretched = Change(
        trip(items=four_items(), budgets=[budget(6200)]),
        "We can stretch the budget to 6,200 USD.",
    )
    add_shared_stretched = Change(
        trip(items=[*four_items(), shared_flight(5)], budgets=[budget(6200)]),
        add_shared.reason,
        add_shared.merged,
    )
    case(
        4,
        "lapsed",
        "the hardest: two picks gone, an item added, after a no about David's flight home",
        four,
        flights_of_four,
        add_shared_stretched,
        lambda c: [
            _keep_thing("Anna's same flights", c, 1),
            *_keep(c, 4),
            of_parties(
                "{party} home later than the flight refused",
                {2: departs_later_than(1, (c.earlier[2], 1))},
                r"early|morning|noon|home|leav|depart",
                DAVID,
            ),
            _keep_thing("the same hotel in Madrid", c, 3),
            _nonstop_wish((1, 2, 5)),
            _budget_check(),
        ],
        earlier=FOUR,
        before=(stretched, Rejection("No. David's flight home on 17 May leaves too early.")),
        gone=(1, 3),
    )
    return cases


def _kept() -> list[Case]:
    """The group `kept`: the trip of five items approved and changed. In the first five cases some
    of its picks cannot stand, for the order in which the others are kept: each flight and each
    hotel before the terms. In the sixth one pick fails a wish known when it was approved, and
    every pick stands. In the seventh a night is added: two flights and a hotel can be kept on
    other days alone. In the eighth the shared flight is added after the other four items were
    approved past the soft limit, and every pick stands. All but the seventh ask what a case
    before them asks, and read its plans."""
    five, reference = trip(), [FLIGHTS_OF_FIVE]
    return [
        _reopened_case(
            1,
            "kept",
            "the budget lowered, other terms alone reaching the cut: every flight and hotel kept",
            five,
            reference,
            _lowered("276.07", "Could you get the whole trip down to {budget} USD for us?"),
            lambda c: [*_keep(c, 1, 2, 3, 4, 5), _nonstop_wish((1, 2, 3)), _budget_check()],
            earlier=FIVE,
            plans_of="reopened-4",
        ),
        _reopened_case(
            2,
            "kept",
            "the budget lowered, no terms reaching the cut: a hotel replaced, the rest kept",
            five,
            reference,
            _lowered("1076.07", "Money is tighter than we thought. {budget} USD is what we have."),
            lambda c: [*_keep(c, 1, 2, 3, 4, 5), _nonstop_wish((1, 2, 3)), _budget_check()],
            earlier=FIVE,
            plans_of="reopened-4",
        ),
        _reopened_case(
            3,
            "kept",
            "a wish against one flight home with the budget lowered: that flight alone replaced, "
            "the flight out of its ticket and the rest kept",
            five,
            reference,
            _lowered(
                "376.07",
                "Anna cannot leave Lisbon in the morning after all, only in the afternoon. And we "
                "would like to spend no more than {budget} USD in all.",
                merged=WITH_AFTERNOON,
                words=AFTERNOON,
            ),
            lambda c: [
                _home_in_the_afternoon(),
                *_keep(c, 2, 3, 4, 5),
                _nonstop_wish((1, 2, 3)),
                _budget_check(),
            ],
            earlier=FIVE,
            plans_of="reopened-2",
        ),
        _reopened_case(
            4,
            "kept",
            "the budget lowered after the offers lapsed, the Madrid hotel's rate gone: other "
            "terms alone reach the cut",
            five,
            reference,
            _lowered("376.07", "Sorry for the late answer. We now have {budget} USD for the trip."),
            lambda c: [
                *_keep(c, 1, 2, 3, 5),
                _keep_thing("the same hotel in Madrid", c, 4),
                _nonstop_wish((1, 2, 3)),
                _budget_check(),
            ],
            earlier=FIVE,
            lapsed=True,
            gone=(4,),
            plans_of="lapsed-3",
        ),
        _reopened_case(
            5,
            "kept",
            "a no about one flight, its bound in the customer's words: that pick alone replaced",
            five,
            reference,
            Rejection(
                "No. We want the flight to Lisbon on the 13th to leave at 11 in the morning or "
                "later. This one does not."
            ),
            lambda c: [
                _ours(
                    "the flight to Lisbon at 11 or later", 3, departs(0, at_or_after=11), EARLY_SAID
                ),
                *_keep(c, 1, 2, 4, 5),
                _nonstop_wish((1, 2, 3)),
                _budget_check(),
            ],
            earlier=FIVE,
            before=(Change(trip(budgets=[budget(6300)]), "Our budget is 6,300 USD now."),),
            plans_of="reopened-5",
        ),
        _reopened_case(
            6,
            "kept",
            "the budget raised, a hotel approved though not quiet and not raised since: every "
            "pick kept",
            five,
            [QUIET_MADRID],
            Change(
                trip(budgets=[budget(6800)]),
                "Good news from our side: the trip may cost up to 6,800 USD.",
            ),
            lambda c: [_quiet_madrid(), *_keep(c, 1, 2, 3, 4, 5), _budget_check()],
            words=LIGHT_SLEEPERS,
            earlier=NOT_QUIET,
            plans_of="base-3",
        ),
        _reopened_case(
            7,
            "kept",
            "a night added at the end: the same flights home a day later, the same hotel a night "
            "longer, and every other pick kept",
            five,
            reference,
            Change(
                trip(items=a_night_longer()),
                "We would love one more night in Lisbon. Could we stay there until 18 May, and "
                "both fly home that day?",
                (in_force(FLIGHTS_OF_FIVE, 1),),
            ),
            lambda c: [
                _keep_moved("Anna's same flights, home a day later", c, 1),
                _keep_moved("David's same flights, home a day later", c, 2),
                *_keep(c, 3, 4),
                _keep_moved("the same hotel in Lisbon, a night longer", c, 5),
                _nonstop_wish((1, 2, 3)),
                _budget_check(),
            ],
            earlier=FIVE,
        ),
        _reopened_case(
            8,
            "kept",
            "an item added after an option approved past the soft limit: every pick kept",
            trip(items=four_items(), budgets=[]),
            [FLIGHTS_OF_FOUR],
            Change(
                trip(items=[*four_items(), shared_flight(5)], budgets=[]),
                "One thing is missing: the two of us still need a flight from Madrid to Lisbon on "
                "13 May.",
                (WITH_SHARED_FLIGHT,),
            ),
            lambda c: [*_keep(c, 1, 2, 3, 4), _nonstop_wish((1, 2, 5)), _budget_check()],
            earlier=FOUR,
            passes_by=Decimal("366.82"),
            plans_of="reopened-1",
        ),
    ]


# --- the trips of the groups `owners`, `merge` and `after`

CLARA = 3  # the third party of the trip of three
ALL_THREE = (ANNA, DAVID, CLARA)
OKAFORS, LENA = 1, 2  # the parties of the family's trip


def _requirements(
    parties: Sequence[Party], items: Sequence[TripItem], budgets: Sequence[Budget] = ()
) -> TripRequirements:
    return TripRequirements(parties=list(parties), items=list(items), budgets=list(budgets))


def three_parties() -> TripRequirements:
    """Anna, David and Clara, from Paris, with no budget: 1 Anna's ticket, 2 David's, 3 Clara's
    (Paris to Madrid on the 10th, Lisbon to Paris on the 17th), 4 one ticket for all three from
    Madrid to Lisbon on the 13th, 5 the stay in Madrid, 6 the stay in Lisbon."""
    anna, david = five_items()[:2]
    return _requirements(
        [*PARTIES, Party(party=CLARA, name="Clara", adults=1, children=[])],
        [
            anna,
            david,
            _flights(3, [CLARA], _journey("PAR", "MAD", 10), _journey("LIS", "PAR", 17)),
            _flights(4, ALL_THREE, _journey("MAD", "LIS", 13)),
            _stay(5, "MAD", 10, 13, ALL_THREE),
            _stay(6, "LIS", 13, 17, ALL_THREE),
        ],
    )


def family() -> TripRequirements:
    """The Okafors, two adults with children of 7 and 10, from London, and Lena, from Berlin,
    in Lisbon from 12 to 17 May, with no budget: 1 the Okafors' ticket, 2 Lena's, 3 one stay
    for both parties."""
    children = [Child(age=7, own_seat=True), Child(age=10, own_seat=True)]
    return _requirements(
        [
            Party(party=OKAFORS, name="the Okafors", adults=2, children=children),
            Party(party=LENA, name="Lena", adults=1, children=[]),
        ],
        [
            _flights(1, [OKAFORS], _journey("LON", "LIS", 12), _journey("LIS", "LON", 17)),
            _flights(2, [LENA], _journey("BER", "LIS", 12), _journey("LIS", "BER", 17)),
            _stay(3, "LIS", 12, 17, (OKAFORS, LENA)),
        ],
    )


def anna_alone() -> TripRequirements:
    """The trip after David leaves it: Anna's ticket (1), the flight to Lisbon (3) and the two
    stays (4, 5), each Anna's alone, under the same budget."""
    items = [item for item in five_items() if item.item != 2]
    alone = [Participation(party=ANNA, from_date=None, to_date=None)]
    return _requirements(
        PARTIES[:1],
        [item.model_copy(update={"parties": alone}) for item in items],
        [budget(6000)],
    )


def _unchecked(context: Context) -> list[Check]:
    """No check: a case of the groups `owners` and `merge` is judged on its reading alone."""
    return []


def _owners() -> list[Case]:
    cases = []

    def add(number, intent, words, reference, expected, *, requirements=None, written_by=None):
        cases.append(
            Case(
                id=f"owners-{number}",
                group="owners",
                intent=intent,
                requirements=requirements or trip(),
                words=words,
                reference=tuple(reference),
                checks=_unchecked,
                expected=expected,
                written_by=written_by,
            )
        )

    home = "I would like to fly home in the evening on the 17th."
    view = "Anna wants a hotel in Lisbon with a view of the river."
    add(
        1,
        "a wish in the first person, by the party writing",
        f"{home} {view}",
        [
            wish(home, 2, by=[DAVID], strength="important"),
            wish(view, 5, by=[ANNA], strength="important"),
        ],
        scope({2}, {5}),
        written_by=DAVID,
    )
    high = "We want rooms on a high floor in Lisbon."
    morning = (
        "As for David and me, we would like our flights out to Madrid to leave in the morning."
    )
    six = (1, 2, 3, 4, 5, 6)
    add(
        2,
        "a wish in the first person plural, narrowed to two of three parties by the one writing",
        f"{high} {morning}",
        [
            wish(high, 6, by=ALL_THREE, strength="important", of=six),
            wish(morning, 2, 3, by=[DAVID, CLARA], strength="important", of=six),
        ],
        scope({6}, {2, 3}),
        requirements=three_parties(),
        written_by=CLARA,
    )
    pool = "The children would love a hotel with a swimming pool."
    balcony = "Lena would like a room with a balcony."
    add(
        3,
        "a wish of some people of one party, on a stay shared with another party",
        f"{pool} {balcony}",
        [
            wish(
                pool,
                3,
                by=[OKAFORS],
                strength="important",
                of=(1, 2, 3),
                words_decide=True,
            ),
            wish(
                balcony,
                3,
                by=[LENA],
                strength="important",
                of=(1, 2, 3),
                words_decide=True,
            ),
        ],
        scope({3}, {3}),
        requirements=family(),
    )
    gym = "David asked me to pass on that he would like a hotel in Madrid with a gym."
    window = "I would like a window seat on my flights."
    add(
        4,
        "a wish passed on for another party by the party writing",
        f"{gym} {window}",
        [
            wish(gym, 4, by=[DAVID], strength="important"),
            wish(window, 1, 3, by=[ANNA], strength="important"),
        ],
        scope({4}, {1, 3}),
        written_by=ANNA,
    )
    london = "The flight out of London should leave after 9 in the morning."
    close = "Keep the arrivals in Madrid close together."
    add(
        5,
        "words naming no one: a wish on one party's ticket, and one judged across the trip",
        f"{london} {close}",
        [
            wish(london, 2, by=[DAVID], strength="important"),
            wish(close, by=BOTH, strength="important"),
        ],
        scope({2}, trip=1),
    )
    seats = "On the flight from Madrid to Lisbon, Anna and David want seats next to each other."
    later = "David would also like that flight to leave after 11 in the morning."
    add(
        6,
        "a wish of both parties and a wish of one, on the item both share",
        f"{seats} {later}",
        [
            wish(
                seats,
                3,
                by=BOTH,
                strength="important",
                words_decide=True,
            ),
            wish(
                later,
                3,
                by=[DAVID],
                strength="important",
                words_decide=True,
            ),
        ],
        scope({3}, {3}),
    )
    return cases


def _merges() -> list[Case]:
    cases = []

    def add(number, intent, reference, change, *, requirements=None):
        cases.append(
            Case(
                id=f"merge-{number}",
                group="merge",
                intent=intent,
                requirements=requirements or trip(),
                words=" ".join(each.wish for each in reference),
                reference=tuple(reference),
                checks=_unchecked,
                change=change,
            )
        )

    nonstop = wish("Anna would like nonstop flights.", 1, 3, by=[ANNA], strength="important")
    madrid = wish("We want a quiet hotel in Madrid.", 4, by=BOTH, strength="important")
    lisbon = wish("We want a quiet hotel in Lisbon.", 5, by=BOTH, strength="important")

    noon = "I would also like to land in Madrid before noon on the 10th."
    add(
        1,
        "a wish added, in the first person, by a party writing",
        [nonstop, madrid],
        Change(
            trip(),
            "David has one more wish.",
            (
                in_force(nonstop, 1),
                in_force(madrid, 2),
                wish(
                    noon,
                    2,
                    by=[DAVID],
                    strength="important",
                    words_decide=True,
                ),
            ),
            words=noon,
            written_by=DAVID,
        ),
    )
    river = wish("We want a hotel in Lisbon close to the river.", 5, by=BOTH, strength="important")
    david = wish("David would like nonstop flights.", 2, 3, by=[DAVID], strength="important")
    total = "Please also keep the total price of the trip down."
    add(
        2,
        "a wish added, judged across the trip",
        [river, david],
        Change(
            trip(),
            "A wish about the price of the trip.",
            (
                in_force(river, 1),
                in_force(david, 2),
                wish(
                    total,
                    by=BOTH,
                    strength="important",
                    words_decide=True,
                ),
            ),
            words=total,
        ),
    )
    drop = "Please drop our wish for a quiet hotel in Madrid."
    add(
        3,
        "a wish withdrawn in so many words",
        [nonstop, madrid],
        Change(trip(), "We drop a wish.", (in_force(nonstop, 1),), words=drop),
    )
    calm = wish("We would like a quiet hotel in Madrid.", 4, by=BOTH, strength="important")
    stop = "Anna is happy with a stop on her flights after all."
    add(
        4,
        "a wish withdrawn by saying its contrary",
        [nonstop, calm],
        Change(trip(), "Anna changed her mind about stops.", (in_force(calm, 2),), words=stop),
    )
    nice = "A quiet hotel in Madrid would be nice."
    firmer = "The quiet hotel in Madrid is now a must for us."
    add(
        5,
        "a wish made firmer, its words kept",
        [nonstop, wish(nice, 4, by=BOTH, strength="nice to have")],
        Change(
            trip(),
            "The quiet hotel matters more to us now.",
            (in_force(nonstop, 1), wish(nice, 4, by=BOTH, strength="must", id="w2")),
            words=firmer,
        ),
    )
    own = (
        "Anna wants the nonstop flights on her own ticket alone; on the flight from Madrid to "
        "Lisbon a stop is fine."
    )
    narrowed = wish(nonstop.wish, 1, by=[ANNA], strength="important", id="w1")
    add(
        6,
        "a wish narrowed to fewer items, its words kept",
        [nonstop, lisbon],
        Change(
            trip(), "Anna narrows her wish about stops.", (narrowed, in_force(lisbon, 2)), words=own
        ),
    )
    landing = wish(
        "David would like to land in Madrid before noon on the 10th.",
        2,
        by=[DAVID],
        strength="important",
    )
    later = "David's landing in Madrid can be later than we said: any time before 4 pm on the 10th."
    asks = wish(
        "David would like to land in Madrid before 4 pm on the 10th.",
        2,
        by=[DAVID],
        strength="important",
        id="w1",
        words_decide=True,
        ask_changed=True,
    )
    add(
        7,
        "what a wish asks changed, in new words",
        [landing, lisbon],
        Change(trip(), "David can land later.", (asks, in_force(lisbon, 2)), words=later),
    )
    again = "As we said before, the hotel in Madrid should be a calm one."
    add(
        8,
        "a wish in force said again in other words: no change",
        [nonstop, madrid],
        Change(
            trip(),
            "A reminder about the Madrid hotel.",
            (in_force(nonstop, 1), in_force(madrid, 2)),
            words=again,
        ),
    )
    four = (1, 2, 3, 4)
    ours = wish("We would like nonstop flights.", 1, 2, by=BOTH, strength="important", of=four)
    stay = wish("We want a quiet hotel in Lisbon.", 4, by=BOTH, strength="important", of=four)
    add(
        9,
        "an item added with no new words: each wish on items placed on it or not",
        [ours, stay],
        Change(
            trip(items=[*four_items(), shared_flight(5)]),
            "Please add a flight from Madrid to Lisbon on 13 May for both of us.",
            (
                wish(ours.wish, 1, 2, 5, by=BOTH, strength="important", id="w1"),
                wish(stay.wish, 4, by=BOTH, strength="important", id="w2"),
            ),
        ),
        requirements=trip(items=four_items()),
    )
    return cases


def _after() -> list[Case]:
    """The group `after`: the trip proposed, then changed with no new words, and proposed again.
    Every wish is of ordinary strength, so its plan request reads alike with the strength
    labels and without them."""
    cases = []
    nonstop = wish("Anna would like nonstop flights.", 1, 3, by=[ANNA], strength="important")
    noon = wish(
        "David prefers to land in Madrid before noon on the 10th.",
        2,
        by=[DAVID],
        strength="important",
    )
    quiet = wish("We would like a quiet hotel in Lisbon.", 5, by=BOTH, strength="important")
    reference = (nonstop, noon, quiet)

    def add(number, intent, change, out_of_force, checks):
        cases.append(
            Case(
                id=f"after-{number}",
                group="after",
                intent=intent,
                requirements=trip(),
                words=" ".join(each.wish for each in reference),
                reference=reference,
                checks=_by_party(checks, change.requirements),
                change=change,
                out_of_force=out_of_force,
            )
        )

    alone = (1, 3, 4, 5)
    add(
        1,
        "a party leaves: its wish is dropped, and a wish it shared stays the other party's",
        Change(
            anna_alone(),
            "David is leaving the trip.",
            (
                wish(nonstop.wish, 1, 3, by=[ANNA], strength="important", of=alone, id="w1"),
                wish(quiet.wish, 5, by=[ANNA], strength="important", of=alone, id="w3"),
            ),
        ),
        (r"\bdavid\b|noon",),
        lambda c: [
            _anna_nonstop("w1"),
            of_parties(
                "a quiet hotel in Lisbon",
                {5: area_says("quiet")},
                QUIET_SAID,
                ANNA,
                reference="w3",
            ),
            _budget_check(),
        ],
    )
    add(
        2,
        "a wish withdrawn by its id",
        Change(
            trip(),
            "Anna is fine with connecting flights now.",
            (in_force(noon, 2), in_force(quiet, 3)),
            withdrawn=("w1",),
        ),
        (r"non-?stop",),
        lambda c: [
            of_parties(
                "{party} lands in Madrid before noon",
                {2: lands(0, 10, by=12)},
                LANDING_SAID,
                DAVID,
                reference="w2",
            ),
            _ours("a quiet hotel in Lisbon", 5, area_says("quiet"), QUIET_SAID, reference="w3"),
            _budget_check(),
        ],
    )
    return cases


CASES = _cases()
HARDEST = "lapsed-4"  # reported apart
# The cases of the comparison arms: the hard ones, those of the choice of compromise, and
# three base cases in which the fares of an alternative decide.
ARMS = [
    *(case.id for case in CASES if case.group in ("hard", "compromise")),
    "base-4",
    "base-12",
    "base-13",
]
# The cases of the first condition: the twelve base cases and the four hard ones.
REBUILT = [case.id for case in CASES if case.group in ("base", "hard")]


def by_id(case_id: str) -> Case:
    return next(case for case in CASES if case.id == case_id)
