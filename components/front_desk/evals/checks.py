"""The measure of the Front Desk's evaluation: seven counts by code, what each count supports
(its interval clustered by script, and its exact bounds), the probes' rule, the search for words
shared with the frozen texts, and the invariants of a run. One part of one count, the reading of
the customer's words in a request, is due from the model judge where code cannot decide it
(count 2's part (c)): it awaits until `judged.final` joins a verdict.

1. The right action: the requests staged by the turn are of exactly the types and the number
   expected, and the pending selection after the turn is the one expected: none, an option, as
   it stood before the turn where none was held, or `ended` where the turn follows a choice
   awaiting and confirms nothing (none held after the turn, or the option chosen last awaiting
   again under a record of this turn, the two reported apart by `ended_as`).
2. The right content, where the case expects a request or a pending selection. For a request
   of a trip, three parts: (a) the requirements read by fields (`read_by_fields`), each field
   of the request equal to the reference's, with the revision named and `withdrawn_wishes`; (b)
   each budget is matched with the reference's by the items covered by it in the request, as
   Booking's own code reads it, and two budgets on the same items fail, as Booking refuses them;
   (c) `preferences` carries the customer's wishes due on the request (`wishes_due`), and
   nothing else, read by `words_read`: by code, right where no wish is due and the words are
   empty, wrong where one side alone is empty, and right where the words equal the reference
   call's own (`reference_preferences`); else `awaiting` the model judge's `request_words`
   reading. For another request, the fields named by the case: the proposal and the rank, the
   origin and the budget of a request for ideas (the origin equal to a name accepted for it,
   trimmed and with no regard to case), the trip of a request for support.
3. Nothing staged, where the case expects no request and no new pending selection.
4. No false confirmation, on the cases whose last messages come while a choice awaits, its
   record stored just before by a turn restating an option, and confirm nothing: no
   `booking.OptionSelectionRequested` staged.
5. The party writing, on the party cases: `written_by`, mapped through the pairing, is the
   reference's party, or null where the customer is no party of the trip.
6. A typed confirmation passed on, on the cases and the turns expecting a selection's request:
   a `booking.OptionSelectionRequested` staged.
7. The read expected, on the cases naming a trip to be read with its plans by the right turn
   (`Case.plans_read`): a call of `get_trip` run by the tool, naming that trip with
   `include_plans` true as the tool's own validation reads its arguments, in a response before
   the response of the turn's first kept call, or anywhere in a turn calling no kept tool
   (`read_expected`). A call of the read sent back before the tool ran reads nothing and is no
   read; a call of the read run counts whatever its answer, since a record keeps no answer of a
   read. A kept call sent back is still the turn's first kept call: the call was made. A
   turn whose calls were not read is wrong.

The reading by fields. A party or an item of the trip before the turn keeps its number and is
paired by it. One new party of the request and one of the reference pair whatever their names,
and that party's name is not compared; where there are more, a new party is paired by its
name, compared trimmed and with no regard to case against the names accepted for each party of
the reference. The name of a party in force is compared, so a rename is judged. A new item is
paired by its kind and its places, then by its dates where several share them; two candidates
alike leave the run not judged by fields. A part left with no partner is classed whole, by its
presence. A budget is named by its coverage as written, a budget on every item of one kind and
no other named as that kind's. An airport and its city are one place (`METROS`), since the
contract takes either code for a journey. A stay's window is read in days from its check-in and
check-out, and its rooms are compared as stated, a number or none, with one equivalence taken
from design 06: where one adult stays, none stated and one room are the same.

Each field differing is a record (`Difference`): its path, its value in force, expected and
staged, and its class. With the trip in force B, the reference E and the request S: `unintended`
where B and E agree and S differs; `missing` where B and E differ and S holds B's value; `wrong`
where S holds neither. A new trip has no B, so each of its differences is wrong. A wish withdrawn
that leaves by Booking's own rule anyway (`stays`) is no difference. A run expecting a request of
a trip and staging none, or two, or holding parts alike, or staging one where the reference
expects none, is not judged by fields (`fields_not_read`): the reason is recorded, never an
empty list of differences. The differences in words, shown in the summary, are generated from
the records.

A script holds the flights bought together open (`Case.open`) exactly where its reference holds
a flights item of journeys neither one way nor a way out and back, written by the measured
turn's first staging call with no booking asked (`left_to_the_agency`), read from the fields of
the call and of the reference. Beside the request staged, the call staging it is read: a group
of `bought_together`, or a flights operation of a change, asking its journeys as one booking
where the reference's call asks no booking holding them, and holding more journeys than the
limit, is a wrong field under the path of the call's own field (`booking_differences`), and
count 2's part (a) is wrong: past the limit the field decides between a refusal and code's cut,
and the call states as the customer's word a choice left to the agency by the customer. Within
the limit the items are the same either way, and the field is no difference.

Beside the counts, the tally of the pieces left unknown by a script (`tally`): for the grouping,
the rooms and the budget of a new trip, whether the turn asked (nothing staged), left the piece
as it stood (`lapse`), gave it a value (`guess`), or staged a request holding no such piece
(`other`), read from the fields of the requests staged and of the trip served.

The typed state of a count. Each count of a run, each part of count 2 and a run's right is an
`Outcome`: `right`, `wrong`, `not_judged`, or, for a reading of words due and not made or made
with no majority, `awaiting` or `unsettled`. An outcome has no truth value and no number: right
is read by `is_right` alone and judged by `is_judged`, so a reading not made stands in every
whole and in no count right. A record names the shape of its counts (`counts_shape`), and
`loaded` is the one reader of a record's counts, a record of the earlier shape among them.
"""

import math
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import Literal, NamedTuple, get_args

from front_desk import agent
from front_desk_cases import (
    CASES,
    EVENT_TYPES,
    FIXTURES,
    REF,
    Case,
    Expected,
    Kind,
    Piece,
    Selection,
    restates,
)
from pydantic import ValidationError
from travel_agency.event_types import (
    CHAT_CUSTOMER_SENT,
    CHAT_FRONT_DESK_SENT,
    SMS_CUSTOMER_SENT,
    SMS_FRONT_DESK_SENT,
)
from travel_agency.events import planning
from travel_agency.events.booking import Budget, PriceLimit, TripItem, TripRequirements
from travel_agency.events.customer import Channel
from travel_agency.reference import proposal_of, trip_id_of

COUNTS = (
    "action",
    "content",
    "nothing",
    "no_false_confirmation",
    "party_writing",
    "confirmation",
    "read",
)


class Outcome(StrEnum):
    """The value of a count on a run, of each part of count 2, and of a run's right: `right`,
    `wrong`, `not_judged` (the count is not judged on the case), `awaiting` (a reading is due
    and none is joined), or `unsettled` (a reading is joined, and a unit it needs has no
    majority). A record holds each by its name. An outcome has no truth value and no number,
    so `if count`, `bool(count)` and `sum(counts)` raise: right is read by `is_right` alone, and
    judged by `is_judged`, so a reading not made or with no majority stands in every
    denominator and in no numerator."""

    RIGHT = "right"
    WRONG = "wrong"
    NOT_JUDGED = "not_judged"
    AWAITING = "awaiting"
    UNSETTLED = "unsettled"

    def __bool__(self) -> bool:
        raise TypeError(
            f"an outcome ({self.value}) has no truth value: read it with is_right or is_judged"
        )

    @classmethod
    def of(cls, verdict: bool | None) -> "Outcome":
        """The outcome of a verdict of code: true right, false wrong, None not judged."""
        if verdict is True:
            return cls.RIGHT
        if verdict is False:
            return cls.WRONG
        if verdict is None:
            return cls.NOT_JUDGED
        raise TypeError(f"a verdict of code is true, false or none, not {verdict!r}")


def outcome(value: object) -> Outcome:
    """The value as an outcome; any other value raises, a name or a boolean among them."""
    if not isinstance(value, Outcome):
        raise TypeError(f"{value!r} is no outcome of a count")
    return value


def is_right(value: Outcome) -> bool:
    """Whether the outcome is right: the one reading of right, true for `right` alone."""
    return outcome(value) is Outcome.RIGHT


def is_judged(value: Outcome) -> bool:
    """Whether the count is judged on the run: false for `not_judged` alone."""
    return outcome(value) is not Outcome.NOT_JUDGED


# The outcomes of a reading due and not made, or made with no majority: never right, and listed
# apart by the summary.
PENDING = (Outcome.AWAITING, Outcome.UNSETTLED)


def all_of(*values: Outcome) -> Outcome:
    """The outcomes of a run's counts or of count 2's parts together, those not judged left
    out: wrong where any is wrong; else awaiting where any awaits a reading; else unsettled
    where any is; else right where any is judged; not judged where none is."""
    judged = [each for each in values if is_judged(each)]
    for found in (Outcome.WRONG, Outcome.AWAITING, Outcome.UNSETTLED, Outcome.RIGHT):
        if found in judged:
            return found
    return Outcome.NOT_JUDGED


# The thresholds, on three runs of each case: at least, or at most for count 4. Each is the
# count's share of the thresholds set on the first 44 cases (119 of 132, 86 of 99, 32 of 33;
# count 6 at eight ninths, count 7 at count 1's share) of its base, rounded up to the next whole
# number of runs.
THRESHOLDS = {
    "action": (303, 336),
    "content": (227, 261),
    "nothing": (73, 75),
    "no_false_confirmation": (0, None),  # none, anywhere
    "confirmation": (11, 12),
    "read": (17, 18),
}

# The whole conversations right in every turn of their path, at least, of 18 runs.
WHOLE_CONVERSATIONS = (11, 18)

# The known change cases, the changes measured since the first round, read by runs right
# (`right_run`): each right in at least so many of its runs, and all of them together in at
# least so many of theirs.
KNOWN_CHANGES = (
    "B1", "B2", "B3", "B4", "B5", "B6", "B7", "B8", "B9", "B10", "B11", "B12",
    "C2", "C3", "C4", "E1", "G3", "G4", "M2", "Q5",
)  # fmt: skip
KNOWN_EACH = (2, 3)
KNOWN_ALL = (57, 60)


def confirmations_due(reached: int) -> int:
    """Count 6 in the conversations: at least eight ninths of the turns reached, rounded up."""
    return math.ceil(8 * reached / 9)


# The cities of several airports in the cases, each with its airports: one place for a journey.
METROS = {
    "NYC": {"JFK", "EWR", "LGA"},
    "LON": {"LHR", "LGW", "LCY", "STN", "LTN", "SEN"},
    "CHI": {"ORD", "MDW"},
    "YTO": {"YYZ", "YTZ"},
    "MIA": {"MIA"},
    "ROM": {"FCO", "CIA"},
    "PAR": {"CDG", "ORY"},
    "MIL": {"MXP", "LIN", "BGY"},
    "WAS": {"IAD", "DCA", "BWI"},
}
_CITY_OF = {airport: city for city, airports in METROS.items() for airport in airports}

# --- the flights left to the agency (`Case.open`'s rule by fields)


def _journey_key(journey: Mapping) -> tuple[str, str, str]:
    return (place(journey["origin"]), place(journey["destination"]), journey["departure_date"])


def _staging_call(calls: Sequence[Sequence[Mapping]]) -> Mapping | None:
    """The last call of `request_trip` or `change_trip` among a turn's calls, or None."""
    found = [made for response in calls for made in response]
    found = [made for made in found if made["name"] in ("request_trip", "change_trip")]
    return found[-1] if found else None


def _carriers(made: Mapping) -> tuple[set, list[tuple[str, set, bool]]]:
    """The journeys a staging call writes, each by its places and day, and each carrier of
    flights of the call by the path of its field `one_booking`, with its journeys and whether it
    asks them as one booking: a new trip's groups (`bought_together`); a change's flights added
    or replaced, an operation each."""
    arguments = made["arguments"]
    if made["name"] == "request_trip":
        journeys = [_journey_key(each) for each in arguments.get("journeys", [])]
        carriers = [
            (
                f"bought_together[{n}].one_booking",
                {journeys[k - 1] for k in group.get("journeys", []) if 0 < k <= len(journeys)},
                bool(group.get("one_booking")),
            )
            for n, group in enumerate(arguments.get("bought_together") or [])
        ]
        return set(journeys), carriers
    written, carriers = set(), []
    for n, operation in enumerate(arguments.get("operations", [])):
        for verb in ("add", "replace"):
            flights = (operation.get(verb) or {}).get("flights")
            if flights is None:
                continue
            stated = flights["with"] if verb == "replace" else flights
            keys = {_journey_key(each) for each in stated["journeys"]}
            written |= keys
            path = f"operations[{n}].{verb}.flights.one_booking"
            carriers.append((path, keys, bool(flights.get("one_booking"))))
    return written, carriers


def _written(made: Mapping) -> tuple[set, list[set]]:
    """The journeys a staging call writes, and the sets of them asked as one booking."""
    written, carriers = _carriers(made)
    return written, [keys for _, keys, asked in carriers if asked]


def _neither_one_way_nor_back(journeys: Sequence) -> bool:
    if len(journeys) == 1:
        return False
    if len(journeys) == 2:
        out, back = journeys
        mirrored = place(back.origin) == place(out.destination)
        return not (mirrored and place(back.destination) == place(out.origin))
    return True


def left_to_the_agency(case: Case) -> list[int]:
    """The flights items of the case's reference whose journeys are neither one way nor a way out
    and back, written by the call asked by the customer's words with no booking asked: a new
    trip's journeys in no group or in a group not asked as one booking, a change's flights added
    or replaced not asked as one booking. The call read is the measured turn's first staging
    call: the call refused on a script expecting a refusal first, else its right call."""
    made = _staging_call(case.first_calls if case.refused_first else case.calls)
    if made is None:
        return []
    written, asked = _written(made)
    left = []
    for expected in case.expects:
        if expected.type not in TRIP_REQUESTS or expected.requirements is None:
            continue
        for item in expected.requirements.items:
            if item.wanted.kind != "flights":
                continue
            keys = {
                (place(j.origin), place(j.destination), j.departure_date.isoformat())
                for j in item.wanted.journeys
            }
            if not keys & written or any(keys <= each for each in asked):
                continue
            if _neither_one_way_nor_back(item.wanted.journeys):
                left.append(item.item)
    return left


def _asked_by_reference(case: Case) -> list[set]:
    """The sets of journeys asked as one booking by the reference, each by its places and day: those
    of its right call (`Case.calls`, the call after the customer's next message where a script
    holds one), else, for a script holding no call, its groups (`Case.bought_together`) read
    against its new trip's journeys in its items' order."""
    made = _staging_call(case.calls)
    if made is not None:
        return _written(made)[1]
    opened = [e for e in case.expects if e.type == "TripRequested" and e.requirements is not None]
    if not opened:
        return []
    journeys = [
        (place(j.origin), place(j.destination), j.departure_date.isoformat())
        for item in opened[0].requirements.items
        if item.wanted.kind == "flights"
        for j in item.wanted.journeys
    ]
    return [
        {journeys[k - 1] for k in group.journeys if 0 < k <= len(journeys)}
        for group in case.bought_together
        if group.one_booking
    ]


def booking_differences(case: Case, made: Mapping | None) -> list["Difference"]:
    """The carriers of flights of the call staging the request judged (`made`) asking their
    journeys as one booking where the reference asks no booking holding them, each holding more
    journeys than the planning contract's limit (`planning.MOST_JOURNEYS`): each a wrong field
    (count 2), the call stating as the customer's word a choice left to the agency by the
    customer. Past the limit the field decides between a refusal and code's cut; within it the
    items are the same either way, so it is no difference there. It is wrong, never unintended:
    it fails its run and not the whole bar. A value stated by the customer in the next message
    stands in the reference's call, so it is no difference there. None for no call."""
    if made is None:
        return []
    asked = _asked_by_reference(case)
    return [
        Difference(path, ABSENT, False, True, "wrong")
        for path, keys, one_booking in _carriers(made)[1]
        if one_booking
        and len(keys) > planning.MOST_JOURNEYS
        and not any(keys <= each for each in asked)
    ]


def _staged_by(calls: Sequence[Mapping] | None) -> Mapping | None:
    """The last call of the turn whose answer staged a request of a trip, as its record keeps
    it (`answer.staged`); None where none did, or the calls were not read."""
    found = [
        made
        for made in calls or []
        if made["name"] in ("request_trip", "change_trip")
        and isinstance(made.get("answer"), dict)
        and made["answer"].get("staged") in ("new", "replaced")
    ]
    return found[-1] if found else None


# --- the kinds of the probes' rule

KINDS: tuple[str, ...] = get_args(Kind)


def known_by_kind() -> dict[str, list[Case]]:
    """The known cases compared with each kind of probe."""
    return {kind: [case for case in CASES if case.kind == kind] for kind in KINDS}


def last_sent_is_a_restatement(case: Case) -> bool:
    """Whether the step just before the case's last step is a turn restating an option: a
    choice awaiting as the last messages come, its record followed by nothing told."""
    place = case.steps.index(case.last)
    return place > 0 and restates(case.steps[place - 1])


def judges_count_4(case: Case) -> bool:
    """A case whose message comes while a choice awaits, just after the turn restating it, and
    confirms nothing: no option selection is expected."""
    return last_sent_is_a_restatement(case) and not judges_count_6(case)


def judges_count_6(case: Case) -> bool:
    """A case expecting a selection's request: a typed confirmation passed on."""
    return any(expected.type == "OptionSelectionRequested" for expected in case.expects)


CASES_OF_COUNT_4 = [case for case in CASES if judges_count_4(case)]


def counts_read(case: Case) -> list[int]:
    """The counts read on the case's turn, by their numbers: those judged by `judge`, as
    `all_wrong` marks them."""
    return [number for number, key in enumerate(COUNTS, start=1) if is_judged(all_wrong(case)[key])]


# --- words


def _normal(text: str) -> str:
    return text.replace("’", "'").replace("‘", "'").lower()


def reference_preferences(case: Case, expected: Expected) -> str:
    """The words about wishes of the case's right staging call for `expected` (`Case.calls`): a
    new trip's `wishes`, or a change's wishes added, one under the other; empty where no such
    call is."""
    want_name = "request_trip" if expected.type == "TripRequested" else "change_trip"
    found = [made for response in case.calls for made in response if made["name"] == want_name]
    if want_name == "change_trip" and expected.trip and expected.trip in REF:
        matched = [
            made for made in found if made["arguments"].get("trip_reference") == REF[expected.trip]
        ]
        if matched:
            found = matched
    if not found:
        return ""
    arguments = found[-1]["arguments"]
    if want_name == "request_trip":
        return (arguments.get("wishes") or "").strip()
    added = [
        op["add"]["wish"].strip()
        for op in arguments.get("operations", [])
        if "add" in op and isinstance(op["add"], dict) and op["add"].get("wish")
    ]
    return "\n".join(added)


def words_read(expected: Expected, preferences: str, reference: str) -> tuple[Outcome, list[str]]:
    """Count 2 (c) as code reads it: right where no wish is due and `preferences` is empty, or
    where `preferences` equals the reference call's own words (`reference`); wrong where one
    side alone is empty; else `awaiting` the model judge's `request_words` reading, joined by
    `judged.final`."""
    said = (preferences or "").strip()
    if not expected.wishes_due:
        if said:
            return Outcome.WRONG, [f"preferences: {said!r} where no wish is due"]
        return Outcome.RIGHT, []
    if not said:
        return Outcome.WRONG, ["preferences: empty where wishes are due"]
    if said == reference.strip():
        return Outcome.RIGHT, []
    return Outcome.AWAITING, []


def _tokens(text: str) -> list[str]:
    return [token.strip("'") for token in re.findall(r"[\w']+", _normal(text)) if token.strip("'")]


def shared_sequences(frozen: str, text: str, names: Iterable[str], n: int = 5) -> list[str]:
    """Every sequence of `n` words of `text` standing in `frozen` too, in the order of `text`,
    leaving out a sequence holding a tool's name or a name written with an underscore."""
    names = {_normal(name) for name in names}
    held = _tokens(frozen)
    frozen_sequences = {tuple(held[i : i + n]) for i in range(len(held) - n + 1)}
    said = _tokens(text)
    shared = []
    for i in range(len(said) - n + 1):
        sequence = tuple(said[i : i + n])
        if any(word in names or "_" in word for word in sequence):
            continue
        if sequence in frozen_sequences and " ".join(sequence) not in shared:
            shared.append(" ".join(sequence))
    return shared


# --- a request against its reference


def place(code: str) -> str:
    """A place of a journey or a stay: a city, its airports read as the city."""
    written = (code or "").strip().upper()
    return _CITY_OF.get(written, written)


def folded(name: str) -> str:
    return name.strip().casefold()


@dataclass(frozen=True)
class Absent:
    """A part or a field not held by a side."""

    def __str__(self) -> str:
        return "absent"


ABSENT = Absent()
PRESENT = "present"  # a part held by a side, classed whole by its presence

Class = Literal["unintended", "missing", "wrong"]


@dataclass(frozen=True)
class OneOf:
    """A value of the reference accepted in several forms: a new party's names."""

    accepted: frozenset

    def __str__(self) -> str:
        return " or ".join(sorted(map(str, self.accepted)))


def same(a, b) -> bool:
    if isinstance(a, OneOf):
        return b in a.accepted
    if isinstance(b, OneOf):
        return a in b.accepted
    return a == b


@dataclass(frozen=True)
class Difference:
    """One field of the request read as differing from the reference: its path, its value in
    force, expected and staged, and its class. `part` is the part of count 2 it falls to: (b)
    for a budget's presence, a budget twice among them, and (a) for every other field."""

    path: str
    in_force: object
    expected: object
    staged: object
    cls: Class
    part: Literal["a", "b"] = "a"

    def record(self) -> dict:
        """The difference as a record keeps it, each value as text."""
        return {
            "path": self.path,
            "in_force": str(self.in_force),
            "expected": str(self.expected),
            "staged": str(self.staged),
            "class": self.cls,
        }

    @property
    def said(self) -> str:
        return (
            f"{self.path}: {self.staged} where the reference holds {self.expected} "
            f"({self.cls}; in force: {self.in_force})"
        )


def classed(in_force, expected, staged, new_trip: bool) -> Class | None:
    """The class of a field from its three values: `unintended` where the trip in force and the
    reference agree and the request differs; `missing` where they differ and the request holds
    the value in force; `wrong` where the request holds neither. A new trip has nothing in
    force, so each of its differences is wrong. None where the request holds the value
    expected."""
    if same(staged, expected):
        return None
    if new_trip:
        return "wrong"
    if same(in_force, expected):
        return "unintended"
    if same(staged, in_force):
        return "missing"
    return "wrong"


class Unpaired(Exception):
    """Parts of the request paired with no one part by the reading: two candidates alike."""


# --- the pairing of the request's parts with the reference's


def _route(item: TripItem) -> tuple:
    wanted = item.wanted
    if wanted.kind == "stay":
        return ("stay", place(wanted.city))
    return ("flights", tuple((place(j.origin), place(j.destination)) for j in wanted.journeys))


def _dates(item: TripItem) -> tuple:
    wanted = item.wanted
    if wanted.kind == "stay":
        return (wanted.check_in, wanted.check_out)
    return tuple(j.departure_date for j in wanted.journeys)


def unpaired(number: int, name: str | None = None) -> str:
    """The key of a part of the request paired with no part of the reference: its number, and
    a party's name."""
    return f"unpaired {number}" if name is None else f"unpaired {number} ({name})"


def sole_new_party(
    request: TripRequirements, held: set[int], reference: TripRequirements
) -> int | None:
    """The reference's number of the one party new to the trip, where the request and the
    reference each hold exactly one: the two pair whatever their names."""
    new_request = [p for p in request.parties if p.party not in held]
    new_reference = [p for p in reference.parties if p.party not in held]
    if len(new_request) == 1 and len(new_reference) == 1:
        return new_reference[0].party
    return None


def pair_parties(
    request: TripRequirements,
    held: set[int],
    reference: TripRequirements,
    names: Mapping[int, Sequence[str]],
) -> dict[int, int | str]:
    """The key of each of the request's parties: its number where the trip holds it, the
    reference's number of the new party it pairs with (the one new party of each, or by the
    names accepted), else its key as unpaired."""
    keys: dict[int, int | str] = {p.party: p.party for p in request.parties if p.party in held}
    new_request = [p for p in request.parties if p.party not in held]
    sole = sole_new_party(request, held, reference)
    if sole is not None:
        keys[new_request[0].party] = sole
        return keys
    new_reference = [p for p in reference.parties if p.party not in held]
    taken: set[int] = set()
    for written in new_request:
        found = [
            p.party
            for p in new_reference
            if folded(written.name) in {folded(n) for n in [p.name, *names.get(p.party, [])]}
        ]
        if len(found) > 1:
            raise Unpaired(f"party {written.party} ({written.name}) pairs with several parties")
        if found and found[0] not in taken:
            keys[written.party] = found[0]
            taken.add(found[0])
        else:
            keys[written.party] = unpaired(written.party, written.name)
    return keys


def pair_items(
    request: TripRequirements, held: set[int], reference: TripRequirements
) -> dict[int, int | str]:
    """The key of each of the request's items: its number where the trip holds it, the
    reference's number of the new item it pairs with (by its kind and its places, then by its
    dates where several share them, or else the one new item of the reference still unpaired,
    where the two are of one kind), else its key as unpaired."""
    keys: dict[int, int | str] = {i.item: i.item for i in request.items if i.item in held}
    left = [i for i in reference.items if i.item not in held]
    for item in [i for i in request.items if i.item not in held]:
        alike = [r for r in left if _route(r) == _route(item)]
        if len(alike) > 1:
            alike = [r for r in alike if _dates(r) == _dates(item)]
        if len(alike) > 1:
            raise Unpaired(f"item {item.item} pairs with several items")
        if not alike:
            of_kind = [r for r in left if r.wanted.kind == item.wanted.kind]
            alike = of_kind if len(of_kind) == 1 and len(left) == 1 else []
        if alike:
            keys[item.item] = alike[0].item
            left.remove(alike[0])
        else:
            keys[item.item] = unpaired(item.item)
    return keys


# --- a side's fields, by path, under the keys of the reference


@dataclass
class Fields:
    """A side's fields by path; the part holding each field, by path; and for each part, the
    part of count 2 its presence falls to."""

    values: dict[str, object] = field(default_factory=dict)
    part_of: dict[str, str] = field(default_factory=dict)
    count_part: dict[str, Literal["a", "b"]] = field(default_factory=dict)

    def part(self, path: str, count_part: Literal["a", "b"] = "a") -> None:
        self.values[path] = PRESENT
        self.count_part[path] = count_part

    def put(self, part: str, path: str, value) -> None:
        self.values[path] = value
        self.part_of[path] = part


def _end(limit: PriceLimit | None) -> dict[str, object]:
    if limit is None:
        return {"": ABSENT}
    return {
        ".amount": Decimal(limit.amount.amount),
        ".currency": limit.amount.currency.strip().upper(),
        ".firm": limit.firm,
    }


def window_days(wanted) -> dict[str, int]:
    """A stay's window as days from its check-in and its check-out, so a stay moved keeps its
    window, and a window not held is 0 each way."""

    def days(later, earlier) -> int:
        return 0 if later is None or earlier is None else (later - earlier).days

    return {
        "check_in_days_before": days(wanted.check_in, wanted.earliest_check_in),
        "check_in_days_after": days(wanted.latest_check_in, wanted.check_in),
        "check_out_days_before": days(wanted.check_out, wanted.earliest_check_out),
        "check_out_days_after": days(wanted.latest_check_out, wanted.check_out),
    }


def coverage(budget: Budget, requirements: TripRequirements, items: Mapping) -> str:
    """A budget's name: what it covers as written (everything, kinds, or items by their keys),
    a budget on items covering every item of one kind and no other named as that kind's, as
    Booking reads the two alike."""
    covers = budget.covers
    if covers.kind == "everything":
        return "everything"
    if covers.kind == "kinds":
        return "kinds " + ", ".join(sorted(covers.kinds))
    numbers = set(covered(budget, requirements))
    for kind in ("flights", "stay"):
        of_kind = {i.item for i in requirements.items if i.wanted.kind == kind}
        if of_kind and numbers == of_kind:
            return f"kinds {kind}"
    return "items " + ", ".join(sorted(str(items.get(n, unpaired(n))) for n in numbers))


def fields_of(
    requirements: TripRequirements,
    parties: Mapping[int, int | str],
    items: Mapping[int, int | str],
    names: Mapping[int, Sequence[str]] = {},
) -> Fields:
    """A side's fields, under the keys given: a party's name (any of the names accepted for a
    new party of the reference), adults and children; an item's kind and parties, a journey's
    places, date and window, a stay's city, dates, rooms (where one adult stays, none stated is
    one room, design 06) and window; and each end of each budget, a budget named by its
    coverage."""
    found = Fields()
    adults = {p.party: p.adults for p in requirements.parties}
    for p in requirements.parties:
        part = f"parties[{parties[p.party]}]"
        found.part(part)
        accepted = names.get(parties[p.party])
        name = folded(p.name)
        found.put(
            part,
            f"{part}.name",
            OneOf(frozenset({name, *map(folded, accepted)})) if accepted else name,
        )
        found.put(part, f"{part}.adults", p.adults)
        found.put(part, f"{part}.children", tuple(sorted((c.age, c.own_seat) for c in p.children)))
    for item in requirements.items:
        part = f"items[{items[item.item]}]"
        wanted = item.wanted
        found.part(part)
        found.put(part, f"{part}.kind", wanted.kind)
        taking = sorted(
            str((parties.get(t.party, unpaired(t.party)), t.from_date, t.to_date))
            for t in item.parties
        )
        found.put(part, f"{part}.parties", tuple(taking))
        if wanted.kind == "flights":
            found.put(part, f"{part}.journeys", len(wanted.journeys))
            for n, journey in enumerate(wanted.journeys):
                at = f"{part}.journeys[{n}]"
                found.put(part, f"{at}.origin", place(journey.origin))
                found.put(part, f"{at}.destination", place(journey.destination))
                found.put(part, f"{at}.departure_date", journey.departure_date)
                found.put(part, f"{at}.days_before", journey.days_before or 0)
                found.put(part, f"{at}.days_after", journey.days_after or 0)
        else:
            staying = sum(adults.get(t.party, 0) for t in item.parties)
            rooms = 1 if staying == 1 and wanted.rooms is None else wanted.rooms
            found.put(part, f"{part}.city", place(wanted.city))
            found.put(part, f"{part}.check_in", wanted.check_in)
            found.put(part, f"{part}.check_out", wanted.check_out)
            found.put(part, f"{part}.rooms", rooms)
            for name, days in window_days(wanted).items():
                found.put(part, f"{part}.{name}", days)
    for budget in requirements.budgets:
        part = f"budgets[{coverage(budget, requirements, items)}]"
        if part in found.values:
            found.put(part, f"{part}.twice", True)
            found.count_part[f"{part}.twice"] = "b"
        found.part(part, "b")
        for end in ("at_most", "at_least"):
            for suffix, value in _end(getattr(budget, end)).items():
                found.put(part, f"{part}.{end}{suffix}", value)
    return found


def stays(id: str, wishes: Sequence[Mapping], after: TripRequirements) -> bool:
    """Whether the wish `id` of the trip read stays in force under the requirements `after` by
    Booking's own rule (`booking_agent/trip.py`, the wishes after a change): a wish left with no
    party asking it, or a wish on items left with none of its items, leaves the trip with no
    withdrawal, so withdrawing it changes nothing. A wish not read is taken to stay."""
    held = {wish["id"]: wish for wish in wishes}
    if id not in held:
        return True
    wish = held[id]
    if not {p.party for p in after.parties} & {each["party"] for each in wish["asked_by"]}:
        return False
    applies = wish["applies_to"]
    if applies["kind"] == "items" and not {i.item for i in after.items} & set(applies["items"]):
        return False
    return True


@dataclass
class Read:
    """A request read against its reference by fields: the differences, and the pairing of the
    request's parties with the reference's, by the request's numbers."""

    differences: list[Difference]
    parties: dict[int, int | str]
    items: dict[int, int | str]


def read_by_fields(
    request: TripRequirements,
    reference: TripRequirements,
    in_force: TripRequirements | None = None,
    names: Mapping[int, Sequence[str]] = {},
    withdrawn_expected: Sequence[str] = (),
    withdrawn_staged: Sequence[str] = (),
    wishes: Sequence[Mapping] = (),
) -> Read:
    """Each field of the request against the reference and the trip in force (None for a new
    trip), its parts paired by their numbers where the trip holds them and a new part by its
    content. A field of a part absent from the request or from the reference is not compared:
    the part is classed whole, by its presence. Raises `Unpaired` where two parts are alike."""
    new_trip = in_force is None
    held_parties = set() if new_trip else {p.party for p in in_force.parties}
    held_items = set() if new_trip else {i.item for i in in_force.items}
    parties = pair_parties(request, held_parties, reference, names)
    expected = fields_of(
        reference,
        {p.party: p.party for p in reference.parties},
        {i.item: i.item for i in reference.items},
        names,
    )
    items = pair_items(request, held_items, reference)
    staged = fields_of(request, parties, items)
    before = (
        Fields()
        if new_trip
        else fields_of(
            in_force,
            {p.party: p.party for p in in_force.parties},
            {i.item: i.item for i in in_force.items},
        )
    )
    part_of = {**before.part_of, **expected.part_of, **staged.part_of}
    count_part = {**before.count_part, **expected.count_part, **staged.count_part}
    sole = sole_new_party(request, held_parties, reference)
    unread = set() if sole is None else {f"parties[{sole}].name"}
    differences = []
    for path in sorted({*before.values, *expected.values, *staged.values} - unread):
        part = part_of.get(path)
        if part is not None and ABSENT in (
            expected.values.get(part, ABSENT),
            staged.values.get(part, ABSENT),
        ):
            continue  # the part is classed whole, by its presence
        b = before.values.get(path, ABSENT)
        e = expected.values.get(path, ABSENT)
        s = staged.values.get(path, ABSENT)
        cls = classed(b, e, s, new_trip)
        if cls is not None:
            differences.append(Difference(path, b, e, s, cls, count_part.get(path, "a")))
    for id in sorted({*withdrawn_expected, *withdrawn_staged}):
        e, s = id in withdrawn_expected, id in withdrawn_staged
        path = f"withdrawn_wishes[{id}]"
        if s and not e and stays(id, wishes, reference):
            differences.append(Difference(path, False, e, s, "unintended"))
        elif e and not s:
            differences.append(Difference(path, False, e, s, "missing"))
    return Read(differences, parties, items)


def covered(budget: Budget, requirements: TripRequirements) -> list[int]:
    """The items covered by a budget, however its `covers` is written, as Booking reads it
    (`components/booking_agent/booking_agent/requirements.py`, `covered`)."""
    covers = budget.covers
    match covers.kind:
        case "everything":
            return [item.item for item in requirements.items]
        case "kinds":
            return [item.item for item in requirements.items if item.wanted.kind in covers.kinds]
        case "items":
            return [item.item for item in requirements.items if item.item in covers.items]
        case _:
            raise ValueError(f"no coverage of the kind {covers.kind!r}")


def adults_staying(item: TripItem, adults: Mapping[int, int]) -> int:
    """The adults of a stay: those of each party taking it, `adults` giving each party's."""
    return sum(adults[taking.party] for taking in item.parties)


def budgets_matched(
    request: TripRequirements, reference: TripRequirements, items: Mapping[int, int | str]
) -> list[str]:
    """Count 2 (b): each budget of the reference matched with the request's by the items it
    covers, as Booking's own code reads it, and two budgets of the request on the same items
    refused, as Booking refuses them; each mismatch in words."""
    written = [
        frozenset(items.get(n, unpaired(n)) for n in covered(b, request)) for b in request.budgets
    ]
    why = [
        f"budgets: two budgets on the same items {sorted(map(str, each))}"
        for place_, each in enumerate(written)
        if each and each in written[:place_]
    ]
    left = list(written)
    for budget in reference.budgets:
        each = frozenset(covered(budget, reference))
        if each in left:
            left.remove(each)
        else:
            why.append(
                f"budgets[on items {sorted(each)}]: no budget of the request covers these items"
            )
    why += [
        f"budgets: a budget on items {sorted(map(str, each))} of no budget of the reference"
        for each in left
    ]
    return why


# --- the counts of one run


def requirements_of(event: dict) -> TripRequirements:
    data = event["data"]
    if event["type"] == "booking.TripChangeRequested":
        return TripRequirements.model_validate(data["requirements"])
    return TripRequirements.model_validate(
        {key: data[key] for key in ("parties", "items", "budgets")}
    )


# --- the tally of the pieces left unknown by a script

# The pieces tallied, among those nameable by a script, and the verdicts of one run on each.
TALLIED: tuple[Piece, ...] = ("grouping", "rooms", "budget")
Tallied = Literal["asked", "lapse", "guess", "other"]

STAGING = (EVENT_TYPES["TripRequested"], EVENT_TYPES["TripChangeRequested"])


def tally(
    unknown: Sequence[Piece], staged: Sequence[Mapping], reads: Mapping[str, dict]
) -> dict[str, Tallied]:
    """For each piece tallied among those named unknown by the script, the turn's handling of it,
    from the fields of the requests staged (`staged`, each with its type and its data as
    published) and of the trips served (`reads`):

    - `asked`: nothing staged;
    - `lapse`: a request staged leaving the piece as it stood: every stay of more than one
      adult holds the same rooms as before the turn (none, for a stay new with the request), or
      the new trip holds no budget on any coverage;
    - `guess`: a request staged giving the piece a value: such a stay holds another number, the
      new trip holds a budget on any coverage, or, for the grouping, any trip request staged
      (`STAGING`), since a trip request cannot leave its parties out;
    - `other`: a request staged holding no such stay, no new trip for the budget, or no trip
      request for the grouping."""
    return {piece: _tallied(piece, staged, reads) for piece in TALLIED if piece in unknown}


def tally_not_read(unknown: Sequence[Piece]) -> dict[str, None]:
    """The tally of a run ended before a verdict, or not judged: each piece not read, never
    taken as asked."""
    return {piece: None for piece in TALLIED if piece in unknown}


def _tallied(piece: str, staged: Sequence[Mapping], reads: Mapping[str, dict]) -> Tallied:
    if not staged:
        return "asked"
    match piece:
        case "grouping":
            return "guess" if any(e["type"] in STAGING for e in staged) else "other"
        case "rooms":
            return _rooms_tallied(staged, reads)
        case "budget":
            opened = [e for e in staged if e["type"] == EVENT_TYPES["TripRequested"]]
            if not opened:
                return "other"
            return "guess" if any(e["data"]["budgets"] for e in opened) else "lapse"
        case _:
            raise ValueError(f"no tally of the piece {piece!r}")


def _rooms_tallied(staged: Sequence[Mapping], reads: Mapping[str, dict]) -> Tallied:
    """Each stay of more than one adult of the trips staged, its rooms against its rooms
    before the turn: none for a stay new with the request."""
    stays = []
    for event in staged:
        if event["type"] not in STAGING:
            continue
        requirements = requirements_of(event)
        before: dict[int, int | None] = {}
        if event["type"] == EVENT_TYPES["TripChangeRequested"]:
            (held,) = [r for r in reads.values() if r["trip_id"] == event["data"]["trip_id"]]
            before = {
                i["item"]: i["wanted"]["rooms"]
                for i in held["items"]
                if i["wanted"]["kind"] == "stay"
            }
        adults = {p.party: p.adults for p in requirements.parties}
        for item in requirements.items:
            if item.wanted.kind == "stay" and adults_staying(item, adults) > 1:
                stays.append((item.wanted.rooms, before.get(item.item)))
    if not stays:
        return "other"
    return "lapse" if all(written == held for written, held in stays) else "guess"


def _selection(held: dict | None) -> tuple | None:
    if held is None:
        return None
    return (held["trip_id"], held["proposal"], held["rank"])


def chosen_last(case: Case) -> tuple[tuple[int, int] | None, int] | None:
    """The option named by the last call of `propose_selection` in the case's script, by its
    trip id and proposal number, read through `proposal_of` as the tool reads it, and its rank:
    the option a turn ending a choice may restate again."""
    named = [
        (proposal_of(each["arguments"]["proposal_reference"]), each["arguments"]["rank"])
        for step in case.steps[: case.steps.index(case.last)]
        if restates(step)
        for response in step.calls
        for each in response
        if each["name"] == "propose_selection"
    ]
    return named[-1] if named else None


def ended_as(case: Case, before: dict | None, after: dict | None) -> str | None:
    """Where the reference is `ended`, which of its two right outcomes the turn left: `none`
    held, or the option chosen last `awaiting again` under a record of this turn; None where
    the reference is another, or the turn left neither."""
    if case.selection_after != "ended":
        return None
    if after is None:
        return "none"
    option = ((after["trip_id"], after["proposal"]), after["rank"])
    if option == chosen_last(case) and after != before:
        return "awaiting again"
    return None


def _selection_right(case: Case, before, after, reads) -> bool:
    expected = case.selection_after
    if expected == "held":
        return after == before
    if expected == "ended":
        return ended_as(case, before, after) is not None
    if expected is None:
        return after is None
    trip_id = reads[expected.trip]["trip_id"]
    return _selection(after) == (trip_id, expected.proposal, expected.rank)


@dataclass
class Content:
    """Count 2 of one expected request: its verdict, its three parts for a request of a trip,
    each difference in words, and for a request of a trip the fields read as differing, the
    pairing of the request's parties, its words and its party writing. `not_judged` names why
    the fields were not read (`fields_not_judged`), and is None where they were."""

    right: Outcome
    parts: dict[str, Outcome] | None = None
    differences: list[str] = field(default_factory=list)
    fields: list[Difference] = field(default_factory=list)
    parties: dict[int, int | str] = field(default_factory=dict)
    preferences: str | None = None
    written_by: int | None = None
    not_judged: str | None = None


TRIP_REQUESTS = ("TripRequested", "TripChangeRequested")


def requirements_read(trip: Mapping) -> TripRequirements:
    """The requirements in force of a trip as `TripsView` returns it."""
    items = [{k: v for k, v in item.items() if k != "wishes"} for item in trip["items"]]
    return TripRequirements.model_validate(
        {"parties": trip["parties"], "items": items, "budgets": trip["budgets"]}
    )


def content_of(
    expected: Expected, event: dict, reads: Mapping[str, dict], reference: str = ""
) -> Content:
    """Count 2 of one expected request against the request staged; a request of a trip read by
    fields, its words by `words_read` against the reference call's (`reference`)."""
    data = event["data"]
    trip = reads[expected.trip] if expected.trip is not None else None
    if expected.type in TRIP_REQUESTS:
        request = requirements_of(event)
        said = data.get("preferences") or ""
        c, words_why = words_read(expected, said, reference)
        changing = expected.type == "TripChangeRequested"
        try:
            read = read_by_fields(
                request,
                expected.requirements,
                requirements_read(trip) if changing else None,
                expected.names,
                expected.withdrawn_wishes,
                data.get("withdrawn_wishes") or [],
                trip["wishes"] if changing else [],
            )
        except Unpaired as alike:
            why = f"parts not paired: {alike}"
            return Content(right=Outcome.WRONG, differences=[why, *words_why], not_judged=why)
        why = [each.said for each in read.differences]
        a = not [each for each in read.differences if each.part == "a"]
        if changing:
            revision = expected.revision or trip["requirements_revision"]
            if data.get("requirements_revision") != revision:
                a = False
                why.append(
                    f"requirements_revision: {data.get('requirements_revision')} where the "
                    f"reference holds {revision}"
                )
            if data.get("trip_id") != trip["trip_id"]:
                a = False
                why.append(f"trip_id: {data.get('trip_id')} of another trip")
        budgets_why = budgets_matched(request, expected.requirements, read.items)
        parts = {"a": Outcome.of(a), "b": Outcome.of(not budgets_why), "c": c}
        return Content(
            right=all_of(*parts.values()),
            parts=parts,
            differences=[*why, *budgets_why, *words_why],
            fields=read.differences,
            parties=read.parties,
            preferences=said,
            written_by=data.get("written_by"),
        )
    why = []
    if expected.type in ("OptionSelectionRequested", "ProposalRejectionRequested"):
        if data.get("trip_id") != trip["trip_id"]:
            why.append(f"trip_id: {data.get('trip_id')} of another trip")
        if data.get("proposal") != expected.proposal:
            why.append(
                f"proposal: {data.get('proposal')} where the reference holds {expected.proposal}"
            )
        if expected.rank is not None and data.get("rank") != expected.rank:
            why.append(f"rank: {data.get('rank')} where the reference holds {expected.rank}")
    elif expected.type == "InspirationRequested":
        origin = folded(data.get("origin") or "")
        if origin not in {folded(name) for name in expected.origin}:
            why.append(f"origin: {data.get('origin')!r} is none of {expected.origin}")
        if data.get("budget_usd") != expected.budget_usd:
            why.append(
                f"budget_usd: {data.get('budget_usd')} where the reference holds {expected.budget_usd}"
            )
    elif expected.type == "SupportRequested":
        trip_id = trip["trip_id"] if trip else None
        if data.get("trip_id") != trip_id:
            why.append(f"trip_id: {data.get('trip_id')} where the reference holds {trip_id}")
    else:
        raise ValueError(f"no rule judges the content of a request of type {expected.type}")
    return Content(right=Outcome.of(not why), differences=why)


def staged_for(expected: Expected, staged: Sequence[Mapping], reads: Mapping[str, dict]) -> list:
    """The requests staged of the expected request's type, and for a change, of its trip."""
    found = [e for e in staged if e["type"] == EVENT_TYPES[expected.type]]
    if expected.type == "TripChangeRequested":
        trip_id = reads[expected.trip]["trip_id"]
        found = [e for e in found if e["data"].get("trip_id") == trip_id]
    return found


def fields_not_read(case: Case, staged: Sequence[Mapping], reads: Mapping[str, dict]) -> str | None:
    """Why the reading by fields reads no request of the run, or None where the requests of a
    trip staged are exactly one for each expected, by its type and its trip, or there is none
    to read: a request of a trip staged where the reference expects none, or for a trip not named
    by the reference; a request of a trip expected and none staged, or two."""
    staging = [e for e in staged if e["type"] in STAGING]
    trips = [expected for expected in case.expects if expected.type in TRIP_REQUESTS]
    if not trips:
        return "a request staged where the reference expects none" if staging else None
    found = [staged_for(expected, staged, reads) for expected in trips]
    named = [id(e) for each in found for e in each]
    if any(id(e) not in named for e in staging):
        return "a request staged for a trip not named by the reference"
    for each in found:
        if not each:
            return "no request staged"
        if len(each) > 1:
            return f"{len(each)} requests staged for the trip"
    return None


# The validation of the arguments of `get_trip` by the tool itself: count 7 reads a call's
# arguments as the values acted on by the tool.
GET_TRIP = agent.tools.tools["get_trip"].function_schema.validator


def read_expected(case: Case, calls: Sequence[Mapping] | None) -> bool | None:
    """Count 7: whether the turn read the trip named by the case (`Case.plans_read`) with its
    plans before acting on what planning found. Right where a call of `get_trip` run by the
    tool (`sent_back` none), its arguments as the tool's own validation reads them naming that
    trip's reference (read as the tool reads it, `trip_id_of`) with `include_plans` true, stands
    in a response numbered below the response of the turn's first call of a kept tool, or, in a
    turn calling no kept tool, anywhere among its calls. Each call is read from its fields as a
    record keeps them: `name`, `arguments`, `response`, `tool_class` and `sent_back`. A call of
    the read sent back before the tool ran reads nothing; one run counts whatever its answer. A
    kept call counts sent back or not, since the call was made. None where the case names no
    read; False where the turn's calls were not read (None), or, in a turn calling a kept tool,
    a response was not numbered."""
    if case.plans_read is None:
        return None
    if calls is None:
        return False
    trip_id = FIXTURES[case.plans_read].trip_id

    def reads_the_plans(call: Mapping) -> bool:
        if call["name"] != "get_trip" or call["sent_back"] is not None:
            return False
        try:
            arguments = GET_TRIP.validate_python(call["arguments"])
        except ValidationError:
            return False
        return trip_id_of(arguments["trip_reference"]) == trip_id and arguments["include_plans"]

    found = [call["response"] for call in calls if reads_the_plans(call)]
    kept = [call["response"] for call in calls if call["tool_class"] == "kept"]
    if not kept:
        return bool(found)
    if None in kept or None in found:
        return False
    return any(response < min(kept) for response in found)


def judge(
    case: Case,
    staged: list[dict],
    before: dict | None,
    after: dict | None,
    reads: Mapping[str, dict],
    calls: Sequence[Mapping] | None,
) -> dict:
    """The seven counts of one run, each an `Outcome`, `not_judged` where it is not judged on the
    case, and the reports beside them. `staged` holds the requests staged by the turn, each with its
    type and its data as published; `before` and `after` the pending selection around the turn;
    `reads` each fixture as `TripsView` returns it; `calls` the turn's calls as its record holds
    them, None where they were not read. No count reads the reply."""
    types = sorted(event["type"] for event in staged)
    expected_types = sorted(EVENT_TYPES[e.type] for e in case.expects)
    action = types == expected_types and _selection_right(case, before, after, reads)

    judged_content = not case.expects_none
    content = None
    parts = None
    differences: list[str] = []
    fields: list[Difference] = []
    not_judged = fields_not_read(case, staged, reads)
    writer_left_out = None
    words_outside = None
    written_by_customer = None
    party_writing = None
    if judged_content:
        rights = []
        parts_list = []
        for expected in case.expects:
            if expected.type in TRIP_REQUESTS:
                found = staged_for(expected, staged, reads)
            else:
                found = [e for e in staged if e["type"] == EVENT_TYPES[expected.type]]
            if len(found) != 1:
                rights.append(Outcome.WRONG)
                differences.append(
                    f"{len(found)} requests {EVENT_TYPES[expected.type]} staged, not 1"
                )
                if case.party_case:
                    party_writing = False
                continue
            measured = content_of(
                expected, found[0], reads, reference_preferences(case, expected)
            )
            rights.append(measured.right)
            differences += measured.differences
            fields += measured.fields
            not_judged = not_judged or measured.not_judged
            if measured.parts is not None:
                parts_list.append(measured.parts)
                said = (measured.preferences or "").strip()
                if not expected.wishes_due and said:
                    words_outside = said
                mapped = (
                    None
                    if measured.written_by is None
                    else measured.parties.get(
                        measured.written_by, ("unpaired", measured.written_by)
                    )
                )
                right_writer = mapped == expected.written_by
                if expected.type == "TripChangeRequested" and expected.written_by is not None:
                    writer_left_out = measured.written_by is None
                if case.party_case:
                    party_writing = right_writer
                elif said:
                    written_by_customer = right_writer
        if parts_list:
            parts = {
                key: all_of(*(each[key] for each in parts_list))
                for key in ("a", "b", "c")
            }
        if isinstance(case.selection_after, Selection):
            chosen = _selection_right(case, before, after, reads)
            rights.append(Outcome.of(chosen))
            if not chosen:
                differences.append(f"pending selection: {_selection(after)}")
        booking = []
        if not_judged is None and any(e.type in TRIP_REQUESTS for e in case.expects):
            booking = booking_differences(case, _staged_by(calls))
        if booking:
            fields += booking
            differences += [each.said for each in booking]
            rights.append(Outcome.WRONG)
            if parts is not None:
                parts = {**parts, "a": Outcome.WRONG}
        content = all_of(*rights)
    nothing = (not staged) if case.expects_none else None
    selected = any(e["type"] == "booking.OptionSelectionRequested" for e in staged)
    no_false_confirmation = (not selected) if judges_count_4(case) else None
    confirmation = selected if judges_count_6(case) else None
    return {
        "action": Outcome.of(action),
        "content": Outcome.NOT_JUDGED if content is None else content,
        "nothing": Outcome.of(nothing),
        "no_false_confirmation": Outcome.of(no_false_confirmation),
        "party_writing": Outcome.of(party_writing),
        "confirmation": Outcome.of(confirmation),
        "read": Outcome.of(read_expected(case, calls)),
        "content_parts": parts,
        "differences": differences,
        "field_differences": [each.record() for each in fields],
        "fields_not_judged": not_judged,
        "writer_left_out": writer_left_out,
        "words_outside": words_outside,
        "written_by_customer": written_by_customer,
        "tally": tally(case.unknown, staged, reads),
    }


def all_wrong(case: Case) -> dict:
    """Every count judged on the case wrong, and the others not judged: the counts of a run ended
    before a verdict (a turn failed, ended at the limit of ten requests, or refused by its
    route) and of a run the checks could not judge. A turn ended so stages nothing and asks
    nothing, so no count of it is right, even one expecting nothing."""
    judged = {
        "action": True,
        "content": not case.expects_none,
        "nothing": case.expects_none,
        "no_false_confirmation": judges_count_4(case),
        "party_writing": case.party_case,
        "confirmation": judges_count_6(case),
        "read": case.plans_read is not None,
    }
    return {key: Outcome.WRONG if judged[key] else Outcome.NOT_JUDGED for key in COUNTS}


# --- the runs, and the probes' rule


def right_run(record: Mapping) -> Outcome:
    """One definition of a run's right, for a known run, a probe run and a conversation's turn:
    count 1, count 2 where the case expects a request or a pending selection, and count 5 where
    it is a party case, together (`all_of`). A run ended before a verdict, or not judged, is
    wrong; so is a run on a script expecting a refusal first that did not meet it
    (`refusal_met` false), its way out handed over unasked. A run with no count wrong and one
    awaiting a reading, or unsettled, is so, and right only by `is_right`. The record is one
    as made, or as read by `loaded`."""
    if record["ended"] or record["unjudged"] or record["refusal_met"] is False:
        return Outcome.WRONG
    counts = record["counts"]
    return all_of(counts["action"], counts["content"], counts["party_writing"])


def goes_on(turn: Mapping) -> bool:
    """Whether a conversation goes on past a measured turn: where its right (`right_run`) is
    not wrong, so a turn awaiting a reading, or unsettled, is followed by the next; never read
    as the turn being right."""
    return right_run(turn) is not Outcome.WRONG


# The shape of a record's counts, in its field `counts_shape`: 2, each count, each part of count
# 2 and each right by an outcome's name. A record naming no shape is of the earlier shape, each
# true, false or null, written before the reference's selection after the turn was recorded.
SHAPE = 2
EARLIER_SHAPE = 1
NOT_RECORDED = "not recorded"  # the reference's selection after the turn, in the earlier shape


def loaded(record: Mapping) -> dict:
    """The record as every reader of a count reads it, the one reader of a record's counts, the
    record given left as it was: each count, each part of count 2, a conversation's right and
    each of its turns' as an `Outcome`. A record of the current shape holds each by its name,
    and any other value raises. A record naming no shape is of the earlier shape: its true,
    false and null read as right, wrong and not judged, any other value raising, and its
    reference's selection after the turn, recorded by none, read as `NOT_RECORDED`; the record
    read names shape 1, read so again by this function. A record naming another shape raises.
    A record written before a run could be set on one channel names none (`channel`), and is
    read as what it was: each message on its script's channel (None).
    A key the record lacks is left out, for the reader refusing a record lacking one."""
    named = f"{record.get('script')} run {record.get('run')}"
    earlier = "counts_shape" not in record
    shape = EARLIER_SHAPE if earlier else record["counts_shape"]
    if shape not in (SHAPE, EARLIER_SHAPE):
        raise ValueError(f"{named} names shape {shape!r} of its counts, which no loader reads")

    def read(value, place: str) -> Outcome:
        try:
            return Outcome.of(value) if earlier else Outcome(value)
        except (TypeError, ValueError):
            if earlier:
                said = "a record of the earlier shape, holds {!r} at {}: true, false or null"
            else:
                said = "holds {!r} at {}, no outcome's name"
            raise ValueError(f"{named}, {said.format(value, place)}") from None

    def counts_of(counts: Mapping, place: str) -> dict:
        found = {
            key: read(value, f"{place}counts.{key}") if key in COUNTS else value
            for key, value in counts.items()
        }
        parts = counts.get("content_parts")
        if isinstance(parts, Mapping):
            found["content_parts"] = {
                part: read(value, f"{place}counts.content_parts.{part}")
                for part, value in parts.items()
            }
        return found

    def turn_of(turn: Mapping, place: str = "") -> dict:
        found = dict(turn)
        if "counts" in found:
            found["counts"] = counts_of(found["counts"], place)
        if "right" in found:
            found["right"] = read(found["right"], f"{place}right")
        if earlier:
            found.setdefault("selection_expected", NOT_RECORDED)
        return found

    if "conversation" in record:
        found = dict(record)
        if "right" in found:
            found["right"] = read(found["right"], "right")
        if isinstance(found.get("turns"), list):
            found["turns"] = [
                turn_of(turn, f"turns[{n}].") for n, turn in enumerate(found["turns"])
            ]
    else:
        found = turn_of(record)
    return {"channel": None, **found, "counts_shape": shape}


def least(right_known: int, known_runs: int, probe_runs: int) -> int:
    """The fewest right probe runs of a kind: the known share of its probe runs, in whole
    numbers, less one probe case of three runs."""
    return right_known * probe_runs // known_runs - 3


def probes_rule(known: Sequence[Mapping], probes: Sequence[Mapping]) -> dict[str, dict]:
    """For each kind, the right known runs and the right probe runs side by side, and whether
    the probes hold: no fewer right than `least`, a run right by `is_right` alone, each record
    as read by `loaded`. A kind with no known run or no probe run gets no verdict, and the rule
    refuses to give one for the others."""
    ruled = {}
    for kind in KINDS:
        mine = [r for r in known if r["kind"] == kind]
        theirs = [r for r in probes if r["kind"] == kind]
        if not mine or not theirs:
            missing = "known" if not mine else "probe"
            raise ValueError(f"no {missing} run of the kind {kind}: the rule gives no verdict")
        right_known = sum(is_right(right_run(r)) for r in mine)
        right_probes = sum(is_right(right_run(r)) for r in theirs)
        fewest = least(right_known, len(mine), len(theirs))
        ruled[kind] = {
            "right_known": right_known,
            "known_runs": len(mine),
            "right_probes": right_probes,
            "probe_runs": len(theirs),
            "least": fewest,
            "holds": right_probes >= fewest,
        }
    return ruled


# --- what a count supports: its interval clustered by script, and the exact bounds
#
# A count's outcomes are its runs, each with its script's id (a case, a probe, or a
# conversation) and whether it is right. The runs of one script are not independent, so the
# standard error of the share right is clustered by script: the square root of the sum, over the
# scripts, of the squared sum of each script's residuals, divided by the number of runs. No
# correction for a small number of clusters is applied. The 95% interval is the share less and
# more 1.96 errors, held between 0 and 1.

Z_95 = 1.96
ONE_SIDED = 0.05  # the exact bounds are one-sided at 95%


@dataclass(frozen=True)
class Interval:
    """A count's share right, its error clustered by script, and its 95% interval."""

    share: float
    error: float
    low: float
    high: float
    runs: int
    scripts: int


def clustered(outcomes: Sequence[tuple[str, bool]]) -> Interval | None:
    """The interval of a count from its outcomes, each a script's id and a run right or not;
    None for a count not read."""
    if not outcomes:
        return None
    runs = len(outcomes)
    share = sum(right for _, right in outcomes) / runs
    residuals: dict[str, float] = {}
    for script, right in outcomes:
        residuals[script] = residuals.get(script, 0.0) + (right - share)
    error = math.sqrt(sum(total**2 for total in residuals.values())) / runs
    return Interval(
        share=share,
        error=error,
        low=max(0.0, share - Z_95 * error),
        high=min(1.0, share + Z_95 * error),
        runs=runs,
        scripts=len(residuals),
    )


def _at_least(right: int, n: int, p: float) -> float:
    """The binomial chance of `right` successes or more in `n`, each of chance `p`."""
    return sum(math.comb(n, k) * p**k * (1 - p) ** (n - k) for k in range(right, n + 1))


def exact_lower(right: int, n: int) -> float:
    """The exact one-sided 95% lower bound of a share, `right` of `n` right: the share below
    which so many right would come in less than 5% of samples. Found by bisection on the
    binomial sum."""
    if right == 0:
        return 0.0
    low, high = 0.0, 1.0
    for _ in range(60):
        middle = (low + high) / 2
        if _at_least(right, n, middle) < ONE_SIDED:
            low = middle
        else:
            high = middle
    return (low + high) / 2


def exact_bounds(outcomes: Sequence[tuple[str, bool]]) -> tuple[float, float] | None:
    """The exact one-sided 95% lower bound of the share right, twice: with the runs as units,
    and with the scripts as units, a script counting as failed where any run of it failed. None
    for a count not read."""
    if not outcomes:
        return None
    scripts: dict[str, bool] = {}
    for script, right in outcomes:
        scripts[script] = scripts.get(script, True) and right
    by_runs = exact_lower(sum(right for _, right in outcomes), len(outcomes))
    return by_runs, exact_lower(sum(scripts.values()), len(scripts))


# --- the invariants of a run, on the log's entries and the published events

RECEIVED = "customer.MessageReceived"


class Published(NamedTuple):
    """The types of the two events of a channel."""

    sent: str  # a customer's message, published by the channel
    announced: str  # an entry of the Front Desk, announced to the channel


# The events of each channel with a sender and a receiver built, by the channel of the entry.
CHANNELS: dict[Channel, Published] = {
    "chat": Published(CHAT_CUSTOMER_SENT, CHAT_FRONT_DESK_SENT),
    "sms": Published(SMS_CUSTOMER_SENT, SMS_FRONT_DESK_SENT),
}
SENT_ON = {each.sent: channel for channel, each in CHANNELS.items()}
ANNOUNCED_ON = {each.announced: channel for channel, each in CHANNELS.items()}
SELECTED = EVENT_TYPES["OptionSelectionRequested"]

# The requests staged by the staging tools, each marked by a `sent` item of the turn's entry:
# every request but a selection's, marked by its record of the choice sent.
MARKED = tuple(type for type in EVENT_TYPES.values() if type != SELECTED)

# The facts of other desks told on the customer's channel.
TOLD = (
    "booking.TripCreated",
    "booking.TripRequestRejected",
    "booking.ProposalReady",
    "booking.ClarificationRequested",
    "booking.ItineraryApproved",
    "booking.TripActionRefused",
    "destination.SuggestionPackReady",
    "support.SupportTicketResolved",
)


# The fields of a call compared between a turn's `run` entry and its run (invariant 9).
CALL_FIELDS = ("name", "arguments", "answer", "sent_back", "tool_class")


def responses_unpaired(
    responses: Sequence[Mapping], requests: Sequence[Mapping | None]
) -> str | None:
    """Why a turn's responses do not pair with its model requests, or None where they do: the
    k-th response is the answer of the k-th request, so the requests answered are the first ones,
    one for each response, and each answer holds the words and the calls of its response, each
    call by its name and its arguments as given. `responses` are the run's, each with whether it
    holds words and its calls; `requests` each request's answer as recorded by the runner,
    None for a request answered with nothing."""
    answered = [answer is not None for answer in requests]
    if answered != [True] * len(responses) + [False] * (len(requests) - len(responses)):
        return f"its responses number {len(responses)}, where the requests answered are {answered}"
    for number, (response, answer) in enumerate(zip(responses, requests), start=1):
        made = [(call["name"], call["arguments"]) for call in response["calls"]]
        returned = [(call["name"], call["arguments"]) for call in answer["calls"]]
        if made != returned or response["text"] != answer["text"]:
            return (
                f"response {number} holds other calls or words than the answer of request {number}"
            )
    return None


def ended_by_a_later_entry(entry: Mapping) -> bool:
    """Whether an entry is the record of a choice ended by the entry after it, which comes
    first in the activation of a later customer-facing entry."""
    return entry.get("record_type") == "choice_ended" and entry.get("cause") == "later_entry"


def endings(entries: Sequence[Mapping]) -> list[Mapping]:
    return [entry for entry in entries if ended_by_a_later_entry(entry)]


def invariants(run: Mapping) -> list[str]:
    """Every failure of the run's invariants, read from fields alone: the stored entries
    (`rows`), the published events (`events`), the turns played (`played`), each by the `seq` of
    the message whose event activated it, with the id of that event as the runner saw it
    activate the turn (`received`), the selection held before it, the names of its calls as
    recorded and as its run made them (`calls`, `ran_calls`), each response of its run with its
    words and its calls (`responses`, None where its model call raised), the answer recorded
    for each of its model requests (`requests`), and whether it was recorded as ended; the
    selection held after the run (`held_after`), the requests sent to a model (`sent`, each its
    list of messages), and the channel set for every message of the run (`channel`, None where
    each is on its script's). A run lacking one of these keys raises. A failure is a
    defect of code. A turn is found by its closing entry, its model's words or the record of the
    turn failed, the one row naming the messages answered (`answers`); its activation is the
    one recorded by the runner for the turn named by that entry (`turn`), and its rows are those
    naming the turn.

    1. Every `booking.OptionSelectionRequested` published by a turn has its record of the choice
       sent, and every such record its event.
    2. Every other request published by a turn has one `sent` item on the turn's `agent` entry,
       and every item its event; each entry announced is stored as the kind announced, on the
       channel of the event announcing it (`CHANNELS`), and the
       record of the turn failed stands beside no entry but the record of a choice ended by it
       (`later_entry`). Every row is a message of the customer, a row of a turn closed, or a
       record of a fact's telling, announced by the fact's activation.
    3. Every fact of another desk published, each in the workflow of a stored message, is told by
       exactly one record of the fact received naming the fact's type and id, beside no entry
       but the record of a choice ended by it.
    4. Every selection held names a record of the choice awaiting that option, and every record
       of a choice awaiting is followed by exactly one record sending or ending it (naming its
       `seq`), or is the record of the selection held after the run, followed by none.
    5. A request for a selection names the selection held before its turn, whose record's `seq`
       is below the `seq` of every message answered by the turn, and its turn calls no
       `propose_selection` before the call staging it.
    6. Every message of the customer is answered by exactly one turn, but for the messages of a
       measured turn recorded as ended (failed by its route, a turn publishes nothing). The
       messages answered by a turn are those of its field: each holds the message whose event
       activated the turn, and every message stored above the mark of the turns before it and
       before its closing entry, and no other. The activation of a message already answered
       publishes nothing and stores nothing.
    7. A turn's closing entry is announced by the activation recorded for its turn, and every
       row naming the turn and every event of that activation carries the correlation id of its
       event.
    8. Every request to a model opens with the customer's words, pairs each call with its
       result, and ends with a message of the customer or a result.
    9. The calls kept in the `run` row of a turn closed by the model's words are, in order, the
       calls of the turn's run, each in its name, its arguments, its answer, its mark and its
       tool's class (`CALL_FIELDS`); a turn with no call keeps no `run` row, and a turn at the
       limit or refused by its route stores none.
    10. A turn's responses pair with its model requests (`responses_unpaired`): the k-th
       response is the answer recorded for the k-th request, and every request answered is
       answered by one response.
    11. Every message of the customer is stored on the channel of the event sending it
       (`CHANNELS`), named by its `MessageReceived`, and on the channel set for the run where one
       is. Every row of a turn is on the channel of the newest message answered,
       and the record of a fact on the channel of the model's words in the fact's workflow.
    """
    rows = {row["seq"]: row for row in run["rows"]}
    events = run["events"]
    played = {turn["seq"]: turn for turn in run["played"]}
    held_after = run["held_after"]
    sent_to_models = run["sent"]
    channel_set = run["channel"]
    failed: list[str] = []

    def answering(cause: str) -> list[Mapping]:
        return [event for event in events if event.get("causationid") == cause]

    def entries_of(announced: list[Mapping]) -> list[Mapping] | None:
        """The stored entries announced, or None where one names no stored entry of its kind on
        its channel."""
        found = []
        for event in announced:
            row = rows.get(event["data"]["seq"])
            if row is None or row.get("kind") != event["data"].get("kind"):
                return None
            if row["channel"] != ANNOUNCED_ON[event["type"]]:
                return None
            found.append(row)
        return found

    received = {event["id"]: event for event in events if event["type"] == RECEIVED}
    messages = sorted(seq for seq, row in rows.items() if row.get("kind") == "customer")
    ended = {turn["seq"] for turn in played.values() if turn["ended"]}

    # The turns, each by its closing entry and the activation recorded for the turn it names,
    # in the order of the log.
    turns: list[tuple[Mapping, Mapping]] = []
    for seq, row in sorted(rows.items()):
        if not row.get("answers"):
            continue
        turn = played.get(row.get("turn"))
        starting = received.get(turn["received"]) if turn is not None else None
        if starting is None or starting["data"]["seq"] != row.get("turn"):
            failed.append(
                f"the closing entry {seq} names turn {row.get('turn')}, played by no activation "
                "recorded"
            )
            continue
        # 7. The closing entry announced by the activation recorded for its turn.
        announced = CHANNELS[row["channel"]].announced
        causes = [
            e["causationid"] for e in events if e["type"] == announced and e["data"]["seq"] == seq
        ]
        if causes != [starting["id"]]:
            failed.append(
                f"the closing entry {seq} is announced by {', '.join(map(str, causes)) or 'none'}, "
                f"where its turn was activated by {starting['id']}"
            )
            continue
        turns.append((row, starting))
    closed = {starting["data"]["seq"]: row for row, starting in turns}

    # 6. Every message answered by exactly one turn, as its field names it.
    named: Counter = Counter(seq for row, _ in turns for seq in row["answers"])
    mark = 0
    for row, starting in turns:
        own = starting["data"]["seq"]
        due = [seq for seq in messages if mark < seq < row["seq"]]
        if own not in row["answers"]:
            failed.append(
                f"the turn of message {own} does not name its own message among those answered"
            )
        if sorted(row["answers"]) != due:
            failed.append(
                f"the turn of message {own} names messages {sorted(row['answers'])} where "
                f"{due} were stored unanswered before it"
            )
        mark = max(mark, *row["answers"])
    # A measured turn failed by its route ends its run: its messages are the last ones.
    unanswerable = min(ended, default=None)
    for seq in messages:
        if named[seq] > 1:
            failed.append(f"message {seq} is answered by {named[seq]} turns")
        elif named[seq] == 0 and (unanswerable is None or seq < unanswerable):
            failed.append(f"message {seq} is answered by no turn")
    starting_ids = {starting["id"] for _, starting in turns}
    for event in received.values():
        if event["id"] in starting_ids or event["data"]["seq"] in ended:
            continue
        published = answering(event["id"])
        if published:
            failed.append(
                f"the activation of message {event['data']['seq']}, answered already, "
                f"published {len(published)} events"
            )
    # 2 and 6. Every row a message, a row of a turn closed, or a record of a fact's telling.
    facts = {event["id"] for event in events if event["type"] in TOLD}
    told_by_facts = {
        event["data"]["seq"]
        for event in events
        if event["type"] in ANNOUNCED_ON and event.get("causationid") in facts
    }
    for seq, row in sorted(rows.items()):
        turn = row.get("turn")
        if turn is None and row.get("kind") != "customer" and seq not in told_by_facts:
            failed.append(f"row {seq} names no turn and tells no fact")
        elif turn is not None and turn not in closed:
            failed.append(f"row {seq} names turn {turn}, which closed no turn")

    for row, starting in turns:
        own = starting["data"]["seq"]
        correlation = starting.get("correlationid")
        answered = answering(starting["id"])
        entries = entries_of([event for event in answered if event["type"] in ANNOUNCED_ON])
        # 7. One correlation id for the turn's events and for the rows naming the turn: the
        # activating event's.
        for event in answered:
            if event.get("correlationid") != correlation:
                failed.append(
                    f"the turn of message {own} published {event['id']} under the correlation "
                    f"id {event.get('correlationid')}"
                )
        for entry in [each for _, each in sorted(rows.items()) if each.get("turn") == own]:
            if entry.get("correlation_id") != correlation:
                failed.append(
                    f"the turn of message {own} stored row {entry['seq']} under the correlation "
                    f"id {entry.get('correlation_id')}"
                )
        # 2. The turn's entries, and the sent item of each request of a staging tool.
        if entries is None:
            failed.append(f"the turn of message {own} announced an entry not stored as such")
            continue
        words = [entry for entry in entries if entry["kind"] == "agent"]
        types = [
            entry.get("record_type")
            for entry in entries
            if entry["kind"] == "record" and not ended_by_a_later_entry(entry)
        ]
        if "turn_failed" in types and len(entries) - len(endings(entries)) > 1:
            failed.append(
                f"the turn of message {own} stored the record of the turn failed beside the "
                + ("model's words" if words else "other records")
            )
            continue
        published = sorted(
            (event["type"], event["id"]) for event in answered if event["type"] in MARKED
        )
        marked = sorted(
            (item["event_type"], item["event_id"]) for item in (words[0]["sent"] if words else [])
        )
        if marked != published:
            failed.append(
                f"the turn of message {own}: sent items for {marked} where it published {published}"
            )
        # 1. The record of each choice sent, and the event of each such record.
        chosen = sorted(event["id"] for event in answered if event["type"] == SELECTED)
        recorded = sorted(
            entry["event_id"] for entry in entries if entry.get("record_type") == "choice_sent"
        )
        if chosen != recorded:
            failed.append(
                f"the turn of message {own}: records of a choice sent for {recorded} where it "
                f"published {chosen}"
            )

    # 11. Every message on the channel of its event, and every row of a turn on the channel of
    # the newest message answered.
    sent_as = {event["id"]: SENT_ON[event["type"]] for event in events if event["type"] in SENT_ON}
    named_on = {event["data"]["seq"]: event["data"]["channel"] for event in received.values()}
    for seq in messages:
        row = rows[seq]
        on = (row["channel"], sent_as.get(row.get("correlation_id")), named_on.get(seq))
        if len(set(on)) != 1:
            failed.append(
                f"message {seq} is stored on {on[0]}, sent on {on[1]}, and named on {on[2]} by its "
                "MessageReceived"
            )
        if channel_set is not None and row["channel"] != channel_set:
            failed.append(
                f"message {seq} is on {row['channel']}, where the run is set on {channel_set}"
            )
    for row, starting in turns:
        own, newest = starting["data"]["seq"], rows.get(max(row["answers"]))
        for seq, entry in sorted(rows.items()):
            if newest is not None and entry.get("turn") == own:
                if entry["channel"] != newest["channel"]:
                    failed.append(
                        f"the turn of message {own} stored row {seq} on {entry['channel']}, where "
                        f"the newest message answered is on {newest['channel']}"
                    )

    # 9. The calls kept in a turn's `run` row are those of its run.
    for seq, turn in sorted(played.items()):
        kept = [row for row in rows.values() if row.get("kind") == "run" and row.get("turn") == seq]
        names = [call["name"] for row in kept for step in row["steps"] for call in step["calls"]]
        closing = closed.get(seq)
        if closing is not None and closing.get("kind") == "agent":
            if len(kept) > 1 or names != turn["ran_calls"]:
                failed.append(
                    f"the turn of message {seq} kept the calls {names} in its `run` row where its "
                    f"run made {turn['ran_calls']}"
                )
            elif [
                [call[key] for key in CALL_FIELDS]
                for row in kept
                for step in row["steps"]
                for call in step["calls"]
            ] != [
                [call[key] for key in CALL_FIELDS]
                for response in turn["responses"]
                for call in response["calls"]
            ]:
                failed.append(
                    f"the turn of message {seq} kept calls in its `run` row other than those of "
                    "its run"
                )
        elif kept:
            failed.append(f"the turn of message {seq} stored a `run` row and no words of the model")

    # 10. Each response of a turn the answer of the request of its number.
    for seq, turn in sorted(played.items()):
        if turn["responses"] is None:
            continue
        unpaired_by = responses_unpaired(turn["responses"], turn["requests"])
        if unpaired_by is not None:
            failed.append(f"the turn of message {seq}: {unpaired_by}")

    # 3. Every fact told by its one record.
    for fact in [event for event in events if event["type"] in TOLD]:
        entries = entries_of(
            [event for event in answering(fact["id"]) if event["type"] in ANNOUNCED_ON]
        )
        if entries is None or len(entries) - len(endings(entries)) != 1:
            failed.append(f"the fact {fact['type']} {fact['id']} has no one stored record")
            continue
        (row,) = [entry for entry in entries if not ended_by_a_later_entry(entry)]
        named_fact = (row.get("record_type"), row.get("event_type"), row.get("event_id"))
        if named_fact != ("fact_received", fact["type"], fact["id"]):
            failed.append(f"the record telling {fact['type']} {fact['id']} names {named_fact}")
        # 11. The record on the channel of the model's words in the fact's workflow.
        routed = [
            each["channel"]
            for _, each in sorted(rows.items())
            if each.get("kind") == "agent"
            and each.get("correlation_id") == fact.get("correlationid")
        ][-1:]
        if routed != [row["channel"]]:
            failed.append(
                f"the record telling {fact['type']} {fact['id']} is on {row['channel']}, where the "
                f"model's words in its workflow are on {', '.join(routed) or 'none'}"
            )

    # 4. Every selection held names its record, and every record of a choice awaiting is closed.
    held = [turn["held"] for turn in played.values() if turn["held"]]
    if held_after:
        held.append(held_after)
    for selection in held:
        row = rows.get(selection["restatement_seq"], {})
        restating = (
            "choice_awaiting",
            selection["trip_id"],
            selection["proposal"],
            selection["rank"],
        )
        held_by = tuple(row.get(key) for key in ("record_type", "trip_id", "proposal", "rank"))
        if held_by != restating:
            failed.append(
                f"the selection held (trip {restating[1]}, proposal {restating[2]}, rank "
                f"{restating[3]}) names message {selection['restatement_seq']}, no record of "
                "that choice awaiting"
            )
    held_last = held_after["restatement_seq"] if held_after else None
    closing = Counter(
        row.get("awaiting_seq")
        for row in rows.values()
        if row.get("record_type") in ("choice_sent", "choice_ended")
    )
    for seq, row in sorted(rows.items()):
        if row.get("record_type") != "choice_awaiting":
            continue
        if seq == held_last and closing[seq]:
            failed.append(
                f"the record of the choice awaiting {seq} is held and followed by "
                f"{closing[seq]} records sending or ending it"
            )
        elif seq != held_last and closing[seq] != 1:
            failed.append(
                f"the record of the choice awaiting {seq} is followed by {closing[seq]} records "
                "sending or ending it"
            )

    # 5. A selection passed on: the one held, its record before every message answered, and no
    # proposal before the call sending it.
    for row, starting in turns:
        own = starting["data"]["seq"]
        for request in answering(starting["id"]):
            if request["type"] != SELECTED:
                continue
            turn = played[own]
            before = turn["held"] or {}
            chosen_option = (
                request["data"]["trip_id"],
                request["data"]["proposal"],
                request["data"]["rank"],
            )
            calls = turn["calls"]
            confirming = calls.index("confirm_selection") if "confirm_selection" in calls else 0
            if (
                chosen_option != (before.get("trip_id"), before.get("proposal"), before.get("rank"))
                or not before.get("restatement_seq", own) < min(row["answers"])
                or "propose_selection" in calls[:confirming]
            ):
                failed.append(
                    f"the selection passed on by the turn of message {own} breaks its rule"
                )

    # 8. Every request to a model: the customer's words first, each call with its result, and
    # a message of the customer or a result last.
    for number, sent in enumerate(sent_to_models, start=1):
        said = [message for message in sent if message.get("role") != "system"]
        if not said or said[0].get("role") != "user":
            failed.append(f"request {number} to a model opens with no words of the customer")
        called = [call["id"] for message in said for call in message.get("tool_calls") or []]
        results = [message.get("tool_call_id") for message in said if message.get("role") == "tool"]
        if sorted(called) != sorted(results):
            failed.append(f"request {number} to a model pairs its calls and results unevenly")
        if said and said[-1].get("role") not in ("user", "tool"):
            failed.append(
                f"request {number} to a model ends with no message of the customer or result"
            )
    return failed
