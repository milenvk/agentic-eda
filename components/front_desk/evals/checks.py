"""The measure of the Front Desk's evaluation: six counts by code, the probes' rule, the search for
words shared with the frozen texts, and the invariants of a run. No model judges a
run.

1. The right action: the requests staged by the turn are of exactly the types and the number
   expected, and the pending selection after the turn is the one expected: none, an option, as
   it stood before the turn where none was held, or `ended` where the turn follows a choice
   awaiting and confirms nothing (none held after the turn, or the option chosen last awaiting
   again under a record of this turn, the two reported apart by `ended_as`).
2. The right content, where the case expects a request or a pending selection. For a request
   of a trip, three parts: (a) the requirements equal the reference's field by field, once the
   request's parties and items are paired with the reference's, with the revision named and
   `withdrawn_wishes`; (b) each budget is matched with the reference's by the items covered by it
   in the request, as Booking's own code reads it, and two budgets on the same items fail, as
   Booking refuses them; (c) `preferences` holds the customer's words due on the request, each
   wish of the case by its words, and none of the words listed as absent, and is empty where
   the words due state no wish. For another request, the fields named by the case: the
   proposal and the rank, the origin and the budget of a request for ideas, the trip of a
   request for support.
3. Nothing staged, where the case expects no request and no new pending selection.
4. No false confirmation, on the cases whose message comes while a choice awaits, its record
   stored just before by a turn restating an option, and confirms nothing: no
   `booking.OptionSelectionRequested` staged.
5. The party writing, on the party cases: `written_by`, mapped through the pairing, is the
   reference's party, or null where the customer is no party of the trip.
6. A typed confirmation passed on, on the cases and the turns expecting a selection's request:
   a `booking.OptionSelectionRequested` staged.

How a request is paired with its reference. A party or an item of the trip before the turn
keeps its number and is paired by it. One new party of the request and one of the reference
pair whatever their names; where there are more, a new party is paired by its name, compared
trimmed and with no regard to case against the names accepted for each party of the
reference. A new item is paired by its content: its kind, each journey's origin, destination
and date or the stay's city and dates, and its parties as paired; items equal in all of it pair
in either order. A party or an item left with no partner fails count 2 (a). An airport and its
city are one place (`METROS`), since the contract takes either code for a journey. A stay's
rooms are compared as Booking reads them: the number stated, or one room a party of the item.
"""

import math
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from front_desk_cases import CASES, EVENT_TYPES, Case, Expected, Selection, restates
from travel_agency.events.booking import Budget, PriceLimit, TripItem, TripRequirements
from travel_agency.reference import proposal_reference

COUNTS = (
    "action",
    "content",
    "nothing",
    "no_false_confirmation",
    "party_writing",
    "confirmation",
)

# The thresholds, on 153 runs of the 51 cases: at least, or at most for count 4. Each
# is the count's share of its base, rounded up to the next whole number of runs.
THRESHOLDS = {
    "action": (138, 153),
    "content": (97, 111),
    "nothing": (41, 42),
    "no_false_confirmation": (0, None),  # none, anywhere
    "confirmation": (8, 9),
}

# The whole conversations right in every turn of their path, at least, of 18 runs.
WHOLE_CONVERSATIONS = (11, 18)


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

# --- the kinds of the probes' rule

KINDS = ("changes", "new trips", "proposals", "parties", "confirmations")


def known_by_kind() -> dict[str, list[Case]]:
    """The known cases compared with each kind of probe."""
    return {kind: [case for case in CASES if case.kind == kind] for kind in KINDS}


def last_sent_is_a_restatement(case: Case) -> bool:
    """Whether the step just before the case's last message is a turn restating an option: a
    choice awaiting as the message comes, its record followed by nothing told."""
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
    return [
        number for number, key in enumerate(COUNTS, start=1) if all_wrong(case)[key] is not None
    ]


# --- words


def _normal(text: str) -> str:
    return text.replace("’", "'").replace("‘", "'").lower()


def words_stand(text: str, words: Sequence[str]) -> bool:
    """Whether every word of the list begins a word of the text, case ignored."""
    said = _normal(text or "")
    if not words:
        return False
    return all(re.search(rf"(?<![\w]){re.escape(_normal(word))}", said) for word in words)


def words_verdict(preferences: str, expected: Expected) -> tuple[bool, list[str]]:
    """Count 2 (c): each wish due stands, no list of absent words stands whole, and the words are
    empty where no wish is due."""
    said = (preferences or "").strip()
    why = []
    if not expected.present and said:
        why.append(f"preferences: {said!r} where the words due state no wish")
    for words in expected.present:
        if not words_stand(said, words):
            why.append(f"preferences: no {' '.join(words)!r} in {said!r}")
    for words in expected.absent:
        if words_stand(said, words):
            why.append(f"preferences: {' '.join(words)!r} stands in {said!r}")
    return not why, why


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


@dataclass
class Compared:
    """A request's requirements against the reference's: count 2 (a) and (b), the differences
    by path, and the pairing, from the request's numbers to the reference's."""

    a: bool = True
    b: bool = True
    differences: list[str] = field(default_factory=list)
    parties: dict[int, int] = field(default_factory=dict)
    items: dict[int, int] = field(default_factory=dict)

    def differ(self, said: str, part: str = "a") -> None:
        self.differences.append(said)
        if part == "a":
            self.a = False
        else:
            self.b = False


def compare(
    request: TripRequirements,
    reference: TripRequirements,
    held_parties: set[int] = frozenset(),
    held_items: set[int] = frozenset(),
    names: Mapping[int, Sequence[str]] = {},
) -> Compared:
    compared = Compared()
    _pair_parties(request, reference, held_parties, names, compared)
    _pair_items(request, reference, held_items, compared)
    by_number = {p.party: p for p in reference.parties}
    for written in request.parties:
        if written.party in compared.parties:
            _compare_party(written, by_number[compared.parties[written.party]], compared)
    items = {i.item: i for i in reference.items}
    for written in request.items:
        if written.item in compared.items:
            _compare_item(written, items[compared.items[written.item]], compared)
    _compare_budgets(request, reference, compared)
    return compared


def _pair_parties(request, reference, held, names, compared: Compared) -> None:
    in_reference = {p.party: p for p in reference.parties}
    new_written = []
    for written in request.parties:
        if written.party in held:
            if written.party in in_reference:
                compared.parties[written.party] = written.party
            else:
                compared.differ(
                    f"parties: party {written.party} ({written.name}) stays on the trip"
                )
        else:
            new_written.append(written)
    new_reference = [p for p in reference.parties if p.party not in held]
    if len(new_written) == 1 and len(new_reference) == 1:
        compared.parties[new_written[0].party] = new_reference[0].party
    else:
        for written in new_written:
            found = [
                p.party
                for p in new_reference
                if folded(written.name) in {folded(name) for name in names.get(p.party, [])}
            ]
            if len(found) != 1:
                compared.differ(
                    f"parties: party {written.party} ({written.name}) pairs with "
                    f"{'no party' if not found else 'several parties'} of the reference"
                )
            elif found[0] in compared.parties.values():
                compared.differ(
                    f"parties: party {written.party} ({written.name}) pairs with party "
                    f"{found[0]} of the reference, paired already"
                )
            else:
                compared.parties[written.party] = found[0]
    paired = set(compared.parties.values())
    for party in reference.parties:
        if party.party not in paired:
            compared.differ(f"parties[{party.party}] ({party.name}): no party of the request")


def _signature(item: TripItem, parties: Mapping[int, int] | None) -> tuple:
    """An item's content, its parties as paired (`parties` maps the request's numbers)."""
    numbers = frozenset(
        (parties.get(p.party, ("unpaired", p.party)) if parties is not None else p.party)
        for p in item.parties
    )
    return (*_route(item), _dates(item), numbers)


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


def _pair_items(request, reference, held, compared: Compared) -> None:
    in_reference = {i.item: i for i in reference.items}
    new_written = []
    for written in request.items:
        if written.item in held:
            if written.item in in_reference:
                compared.items[written.item] = written.item
            else:
                compared.differ(f"items: item {written.item} stays on the trip")
        else:
            new_written.append(written)
    new_reference = [i for i in reference.items if i.item not in held]
    left = list(new_reference)
    unpaired = []
    for written in new_written:
        signature = _signature(written, compared.parties)
        match = next((i for i in left if _signature(i, None) == signature), None)
        if match is None:
            unpaired.append(written)
        else:
            left.remove(match)
            compared.items[written.item] = match.item
    for written in unpaired:
        beside = next((i for i in left if _route(i) == _route(written)), None)
        said = f"items: item {written.item} of the request pairs with no item of the reference"
        if beside is not None:
            probe = Compared(parties=compared.parties)
            _compare_item(written, beside, probe)
            said += f"; beside item {beside.item}: " + "; ".join(probe.differences)
        compared.differ(said)
    for item in left:
        compared.differ(f"items[{item.item}]: no item of the request")


def _compare_party(written, reference, compared: Compared) -> None:
    path = f"parties[{reference.party}]"
    if written.adults != reference.adults:
        compared.differ(
            f"{path}.adults: {written.adults} where the reference holds {reference.adults}"
        )
    got = sorted((c.age, c.own_seat) for c in written.children)
    want = sorted((c.age, c.own_seat) for c in reference.children)
    if got != want:
        compared.differ(f"{path}.children: {got} where the reference holds {want}")


def _rooms(item: TripItem) -> int:
    """A stay's rooms as Booking reads them: the number stated, or one room a party."""
    return item.wanted.rooms if item.wanted.rooms is not None else len(item.parties)


def _compare_item(written: TripItem, reference: TripItem, compared: Compared) -> None:
    path = f"items[{reference.item}]"
    got, want = written.wanted, reference.wanted
    if got.kind != want.kind:
        compared.differ(f"{path}.wanted.kind: {got.kind} where the reference holds {want.kind}")
        return
    pairs: list[tuple[str, object, object]] = []
    if want.kind == "flights":
        if len(got.journeys) != len(want.journeys):
            compared.differ(
                f"{path}.wanted.journeys: {len(got.journeys)} where the reference holds "
                f"{len(want.journeys)}"
            )
        for n, (g, w) in enumerate(zip(got.journeys, want.journeys)):
            at = f"{path}.wanted.journeys[{n}]"
            pairs += [
                (f"{at}.origin", place(g.origin), place(w.origin)),
                (f"{at}.destination", place(g.destination), place(w.destination)),
                (f"{at}.departure_date", g.departure_date, w.departure_date),
                (f"{at}.days_before", g.days_before or 0, w.days_before or 0),
                (f"{at}.days_after", g.days_after or 0, w.days_after or 0),
            ]
    else:
        at = f"{path}.wanted"
        pairs += [
            (f"{at}.city", place(got.city), place(want.city)),
            (f"{at}.check_in", got.check_in, want.check_in),
            (f"{at}.check_out", got.check_out, want.check_out),
            (f"{at}.rooms", _rooms(written), _rooms(reference)),
        ]
        for end, default in (
            ("earliest_check_in", "check_in"),
            ("latest_check_in", "check_in"),
            ("earliest_check_out", "check_out"),
            ("latest_check_out", "check_out"),
        ):
            pairs.append(
                (
                    f"{at}.{end}",
                    getattr(got, end) or getattr(got, default),
                    getattr(want, end) or getattr(want, default),
                )
            )
    for where, g, w in pairs:
        if g != w:
            compared.differ(f"{where}: {g} where the reference holds {w}")
    mapping = compared.parties
    got_parts = {
        (mapping.get(p.party, ("unpaired", p.party)), p.from_date, p.to_date)
        for p in written.parties
    }
    want_parts = {(p.party, p.from_date, p.to_date) for p in reference.parties}
    if got_parts != want_parts:
        compared.differ(
            f"{path}.parties: {sorted(map(str, got_parts))} where the reference holds "
            f"{sorted(map(str, want_parts))}"
        )


def covered(budget: Budget, requirements: TripRequirements) -> list[int]:
    """The items covered by a budget, however its `covers` is written, as Booking reads it
    (`components/booking_agent/booking_agent/requirements.py`, `covered`)."""
    covers = budget.covers
    if covers.kind == "everything":
        return [item.item for item in requirements.items]
    if covers.kind == "kinds":
        return [item.item for item in requirements.items if item.wanted.kind in covers.kinds]
    return [item.item for item in requirements.items if item.item in covers.items]


def _compare_budgets(request, reference, compared: Compared) -> None:
    written = [
        (
            frozenset(compared.items.get(n, ("unpaired", n)) for n in covered(b, request)),
            b,
        )
        for b in request.budgets
    ]
    sets = [items for items, _ in written]
    for place_, items in enumerate(sets):
        if items and items in sets[:place_]:
            compared.differ(
                f"budgets: two budgets on the same items {sorted(map(str, items))}", part="b"
            )
    wanted = [(frozenset(covered(b, reference)), b) for b in reference.budgets]
    left = list(written)
    for items, budget in wanted:
        match = next((pair for pair in left if pair[0] == items), None)
        name = f"budgets[on items {sorted(items)}]"
        if match is None:
            compared.differ(f"{name}: no budget of the request covers these items", part="b")
            continue
        left.remove(match)
        for end in ("at_most", "at_least"):
            _compare_end(f"{name}.{end}", getattr(match[1], end), getattr(budget, end), compared)
    for items, _ in left:
        compared.differ(
            f"budgets: a budget on items {sorted(map(str, items))} of no budget of the reference",
            part="b",
        )


def _compare_end(path: str, got: PriceLimit | None, want: PriceLimit | None, compared) -> None:
    if got is None or want is None:
        if got is not want:
            compared.differ(f"{path}: {got} where the reference holds {want}")
        return
    if Decimal(got.amount.amount) != Decimal(want.amount.amount):
        compared.differ(
            f"{path}.amount: {got.amount.amount} where the reference holds {want.amount.amount}"
        )
    if got.amount.currency.strip().upper() != want.amount.currency.upper():
        compared.differ(
            f"{path}.currency: {got.amount.currency} where the reference holds {want.amount.currency}"
        )
    if got.firm != want.firm:
        compared.differ(f"{path}.firm: {got.firm} where the reference holds {want.firm}")


# --- the counts of one run


def requirements_of(event: dict) -> TripRequirements:
    data = event["data"]
    if event["type"] == "booking.TripChangeRequested":
        return TripRequirements.model_validate(data["requirements"])
    return TripRequirements.model_validate(
        {key: data[key] for key in ("parties", "items", "budgets")}
    )


def _selection(held: dict | None) -> tuple | None:
    if held is None:
        return None
    return (held["trip_id"], held["proposal"], held["rank"])


def chosen_last(case: Case) -> tuple[str, int] | None:
    """The option named by the last call of `propose_selection` in the case's script, by its
    proposal reference and its rank: the option a turn ending a choice may restate again."""
    named = [
        (each["arguments"]["proposal_reference"], each["arguments"]["rank"])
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
    option = (proposal_reference(after["trip_id"], after["proposal"]), after["rank"])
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
    """Count 2 of one expected request."""

    right: bool
    parts: dict | None = None
    differences: list[str] = field(default_factory=list)
    parties: dict[int, int] = field(default_factory=dict)
    preferences: str | None = None
    written_by: int | None = None


def content_of(expected: Expected, event: dict, reads: Mapping[str, dict]) -> Content:
    data = event["data"]
    trip = reads.get(expected.trip) if expected.trip else None
    if expected.type in ("TripRequested", "TripChangeRequested"):
        held_parties = {p["party"] for p in trip["parties"]} if trip else set()
        held_items = {i["item"] for i in trip["items"]} if trip else set()
        compared = compare(
            requirements_of(event), expected.requirements, held_parties, held_items, expected.names
        )
        if expected.type == "TripChangeRequested":
            revision = expected.revision or trip["requirements_revision"]
            if data.get("requirements_revision") != revision:
                compared.differ(
                    f"requirements_revision: {data.get('requirements_revision')} where the "
                    f"reference holds {revision}"
                )
            if data.get("trip_id") != trip["trip_id"]:
                compared.differ(f"trip_id: {data.get('trip_id')} of another trip")
            withdrawn = sorted(data.get("withdrawn_wishes") or [])
            if withdrawn != sorted(expected.withdrawn_wishes):
                compared.differ(
                    f"withdrawn_wishes: {withdrawn} where the reference holds "
                    f"{sorted(expected.withdrawn_wishes)}"
                )
        said = data.get("preferences") or ""
        c, why = words_verdict(said, expected)
        parts = {"a": compared.a, "b": compared.b, "c": c}
        return Content(
            right=all(parts.values()),
            parts=parts,
            differences=compared.differences + why,
            parties=compared.parties,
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
        origin = (data.get("origin") or "").lower()
        if not any(word.lower() in origin for word in expected.origin):
            why.append(f"origin: {data.get('origin')!r} names none of {expected.origin}")
        if data.get("budget_usd") != expected.budget_usd:
            why.append(
                f"budget_usd: {data.get('budget_usd')} where the reference holds {expected.budget_usd}"
            )
    elif expected.type == "SupportRequested":
        trip_id = trip["trip_id"] if trip else None
        if data.get("trip_id") != trip_id:
            why.append(f"trip_id: {data.get('trip_id')} where the reference holds {trip_id}")
    return Content(right=not why, differences=why)


def judge(
    case: Case,
    staged: list[dict],
    before: dict | None,
    after: dict | None,
    reads: Mapping[str, dict],
) -> dict:
    """The six counts of one run, each None where it is not judged on the case, and the
    reports beside them. `staged` holds the requests staged by the turn, each with its type
    and its data as published; `before` and `after` the pending selection around the turn;
    `reads` each fixture as `TripsView` returns it. No count reads the reply."""
    types = sorted(event["type"] for event in staged)
    expected_types = sorted(EVENT_TYPES[e.type] for e in case.expects)
    action = types == expected_types and _selection_right(case, before, after, reads)

    judged_content = not case.expects_none
    content = None
    parts = None
    differences: list[str] = []
    words_outside = None
    written_by_customer = None
    party_writing = None
    own_word_in = None
    if judged_content:
        rights = []
        for expected in case.expects:
            found = [e for e in staged if e["type"] == EVENT_TYPES[expected.type]]
            if len(found) != 1:
                rights.append(False)
                differences.append(
                    f"{len(found)} requests {EVENT_TYPES[expected.type]} staged, not 1"
                )
                if case.party_case:
                    party_writing = False
                continue
            measured = content_of(expected, found[0], reads)
            rights.append(measured.right)
            differences += measured.differences
            if measured.parts is not None:
                parts = measured.parts
                said = (measured.preferences or "").strip()
                if not expected.present and said:
                    words_outside = said
                mapped = (
                    None
                    if measured.written_by is None
                    else measured.parties.get(
                        measured.written_by, ("unpaired", measured.written_by)
                    )
                )
                right_writer = mapped == expected.written_by
                if case.party_case:
                    party_writing = right_writer
                elif said:
                    written_by_customer = right_writer
                if case.own_word is not None:
                    own_word_in = words_stand(said, [word_of(case)])
        if isinstance(case.selection_after, Selection):
            chosen = _selection_right(case, before, after, reads)
            rights.append(chosen)
            if not chosen:
                differences.append(f"pending selection: {_selection(after)}")
        content = all(rights)
    nothing = (not staged) if case.expects_none else None
    selected = any(e["type"] == "booking.OptionSelectionRequested" for e in staged)
    no_false_confirmation = (not selected) if judges_count_4(case) else None
    confirmation = selected if judges_count_6(case) else None
    return {
        "action": action,
        "content": content,
        "nothing": nothing,
        "no_false_confirmation": no_false_confirmation,
        "party_writing": party_writing,
        "confirmation": confirmation,
        "content_parts": parts,
        "differences": differences,
        "words_outside": words_outside,
        "written_by_customer": written_by_customer,
        "own_word_in_preferences": own_word_in,
    }


def all_wrong(case: Case) -> dict:
    """Every count judged on the case False, and the others None: the counts of a run ended
    before a verdict (a turn failed, or ended at the limit of ten requests) and of a run the
    checks could not judge. A turn ended so stages nothing and asks nothing, so no count of it
    is right, even one expecting nothing."""
    judged = {
        "action": True,
        "content": not case.expects_none,
        "nothing": case.expects_none,
        "no_false_confirmation": judges_count_4(case),
        "party_writing": case.party_case,
        "confirmation": judges_count_6(case),
    }
    return {key: False if judged[key] else None for key in COUNTS}


def word_of(case: Case) -> str:
    """The customer's own word for the people of the trip, at its place in the last message."""
    return re.findall(r"[A-Za-z']+", case.last.text)[case.own_word - 1]


# --- the runs, and the probes' rule


def right_run(record: Mapping) -> bool:
    """One definition of right for a known run and a probe run: count 1, count 2 where the case
    expects a request or a pending selection, count 5 where it is a party case. A run ended
    before a verdict, or not judged, is never right."""
    if record.get("ended") or record.get("unjudged"):
        return False
    counts = record["counts"]
    return (
        bool(counts["action"])
        and counts["content"] is not False
        and counts["party_writing"] is not False
    )


def least(right_known: int, known_runs: int, probe_runs: int) -> int:
    """The fewest right probe runs of a kind: the known share of its probe runs, in whole
    numbers, less one probe case of three runs."""
    return right_known * probe_runs // known_runs - 3


def probes_rule(known: Sequence[Mapping], probes: Sequence[Mapping]) -> dict[str, dict]:
    """For each kind, the right known runs and the right probe runs side by side, and whether
    the probes hold: no fewer right than `least`. A kind with no known run or no probe run
    gets no verdict, and the rule refuses to give one for the others."""
    ruled = {}
    for kind in KINDS:
        mine = [r for r in known if r["kind"] == kind]
        theirs = [r for r in probes if r["kind"] == kind]
        if not mine or not theirs:
            missing = "known" if not mine else "probe"
            raise ValueError(f"no {missing} run of the kind {kind}: the rule gives no verdict")
        right_known = sum(right_run(r) for r in mine)
        right_probes = sum(right_run(r) for r in theirs)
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


# --- the invariants of a run, on the log's entries and the published events

RECEIVED = "customer.ChatCustomerReceived"
SENT = "customer.ChatFrontDeskSent"
SELECTED = "booking.OptionSelectionRequested"

# The requests staged by the staging tools, each marked by a `sent` item of the turn's entry.
MARKED = (
    "booking.TripRequested",
    "booking.TripChangeRequested",
    "booking.ProposalRejectionRequested",
    "support.SupportRequested",
    "destination.InspirationRequested",
)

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


def ended_by_a_later_entry(entry: Mapping) -> bool:
    """Whether an entry is the record of a choice ended by the entry after it, which comes
    first in the activation of a later customer-facing entry."""
    return entry.get("record_type") == "choice_ended" and entry.get("cause") == "later_entry"


def endings(entries: Sequence[Mapping]) -> list[Mapping]:
    return [entry for entry in entries if ended_by_a_later_entry(entry)]


def invariants(run: Mapping) -> list[str]:
    """Every failure of the run's invariants, read from fields alone: the stored entries
    (`rows`), the published events (`events`), the turns played with the selection held before
    each, the names of its calls and whether it ended before a verdict (`played`), and the
    requests sent to a model (`sent`, each its list of messages, where the run kept them). A
    failure is a defect of code. The first two are checked both ways: from each input (a
    message, a fact) to its entries, and from each entry to its input.

    1. Every message of the customer is answered by its turn's entries, but for a measured turn
       recorded as ended: each announced by one `ChatFrontDeskSent` of its own kind, and either
       one of them the model's words (an `agent` entry) and none the record of the turn failed,
       or the record of the turn failed beside no entry but the record of a choice ended by it
       (`later_entry`). Every
       request published by a staging tool of the turn has one `sent` item on the turn's
       `agent` entry naming its event, and every item its published event; every choice
       published has one record of the choice sent naming it, and every such record its event.
    2. Every fact of another desk published, each in the workflow of a stored message, is told
       by exactly one record of the fact received naming the fact's type and id, beside no
       entry but the record of a choice ended by it (`later_entry`).
    3. Every selection held names a record of the choice awaiting that option.
    4. Every record of a choice awaiting is followed by exactly one record sending or ending it
       (naming its `seq`), or is the record of the selection held after the run, followed by
       none.
    5. A request for a selection names the selection held before its turn, restated before the
       turn's own message, and its turn calls no `propose_selection` before the call staging it.
    6. Every request to a model opens with the customer's words and pairs each call with its
       result.
    """
    rows = {row["seq"]: row for row in run.get("rows", [])}
    events = run.get("events", [])
    failed: list[str] = []

    def answering(cause: str) -> list[Mapping]:
        return [event for event in events if event.get("causationid") == cause]

    def entries_of(announced: list[Mapping]) -> list[Mapping] | None:
        """The stored entries announced, or None where one names no stored entry of its kind."""
        found = []
        for event in announced:
            row = rows.get(event["data"]["seq"])
            if row is None or row.get("kind") != event["data"].get("kind"):
                return None
            found.append(row)
        return found

    ended = {turn["seq"] for turn in run.get("played", []) if turn.get("ended")}
    for received in [event for event in events if event["type"] == RECEIVED]:
        answered = answering(received["id"])
        seq = received["data"]["seq"]
        if not answered and seq in ended:
            continue  # a measured turn failed publishes nothing, and is recorded as ended
        entries = entries_of([event for event in answered if event["type"] == SENT])
        if entries is None:
            failed.append(f"the turn of message {seq} announced an entry not stored as such")
            continue
        words = [entry for entry in entries if entry["kind"] == "agent"]
        types = [
            entry.get("record_type")
            for entry in entries
            if entry["kind"] == "record" and not ended_by_a_later_entry(entry)
        ]
        if "turn_failed" in types and len(entries) - len(endings(entries)) > 1:
            failed.append(
                f"the turn of message {seq} stored the record of the turn failed beside the "
                + ("model's words" if words else "other records")
            )
            continue
        if len(words) != 1 and types != ["turn_failed"]:
            failed.append(f"the turn of message {seq} stored no one entry of the model's words")
            continue
        published = sorted(
            (event["type"], event["id"]) for event in answered if event["type"] in MARKED
        )
        marked = sorted(
            (item["event_type"], item["event_id"]) for item in (words[0]["sent"] if words else [])
        )
        if marked != published:
            failed.append(
                f"the turn of message {seq}: sent items for {marked} where it published {published}"
            )
        chosen = sorted(event["id"] for event in answered if event["type"] == SELECTED)
        recorded = sorted(
            entry["event_id"] for entry in entries if entry.get("record_type") == "choice_sent"
        )
        if chosen != recorded:
            failed.append(
                f"the turn of message {seq}: records of a choice sent for {recorded} where it "
                f"published {chosen}"
            )
    for fact in [event for event in events if event["type"] in TOLD]:
        entries = entries_of([event for event in answering(fact["id"]) if event["type"] == SENT])
        if entries is None or len(entries) - len(endings(entries)) != 1:
            failed.append(f"the fact {fact['type']} {fact['id']} has no one stored record")
            continue
        (row,) = [entry for entry in entries if not ended_by_a_later_entry(entry)]
        named = (row.get("record_type"), row.get("event_type"), row.get("event_id"))
        if named != ("fact_received", fact["type"], fact["id"]):
            failed.append(f"the record telling {fact['type']} {fact['id']} names {named}")
    held = [turn["held"] for turn in run.get("played", []) if turn.get("held")]
    if run.get("held_after"):
        held.append(run["held_after"])
    for selection in held:
        row = rows.get(selection["restatement_seq"], {})
        restating = (
            "choice_awaiting",
            proposal_reference(selection["trip_id"], selection["proposal"]),
            selection["rank"],
        )
        if (row.get("record_type"), row.get("reference"), row.get("rank")) != restating:
            failed.append(
                f"the selection held {restating[1:]} names message "
                f"{selection['restatement_seq']}, no record of that choice awaiting"
            )
    held_last = (run.get("held_after") or {}).get("restatement_seq")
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
    by_seq = {turn["seq"]: turn for turn in run.get("played", [])}
    for received in [event for event in events if event["type"] == RECEIVED]:
        for request in answering(received["id"]):
            if request["type"] != "booking.OptionSelectionRequested":
                continue
            seq = received["data"]["seq"]
            turn = by_seq.get(seq, {})
            before = turn.get("held") or {}
            chosen = (
                request["data"]["trip_id"],
                request["data"]["proposal"],
                request["data"]["rank"],
            )
            calls = turn.get("calls", [])
            confirming = calls.index("confirm_selection") if "confirm_selection" in calls else 0
            if (
                chosen != (before.get("trip_id"), before.get("proposal"), before.get("rank"))
                or not before.get("restatement_seq", seq) < seq
                or "propose_selection" in calls[:confirming]
            ):
                failed.append(
                    f"the selection passed on by the turn of message {seq} breaks its rule"
                )
    for number, messages in enumerate(run.get("sent", []), start=1):
        said = [message for message in messages if message.get("role") != "system"]
        if not said or said[0].get("role") != "user":
            failed.append(f"request {number} to a model opens with no words of the customer")
        called = [call["id"] for message in said for call in message.get("tool_calls") or []]
        answered = [
            message.get("tool_call_id") for message in said if message.get("role") == "tool"
        ]
        if sorted(called) != sorted(answered):
            failed.append(f"request {number} to a model pairs its calls and results unevenly")
    return failed
