"""Every sentence of a tool's refusal, every fragment wording a part inside one, and every line of
the record of what was sent (`shown.*`): each a named template, declaring its slots, registered by
its name in `ALL` (design 06, Why a call passed nothing on, and Records).

A refusal takes a filled sentence (`Said`) and raises on a plain string (`causes.refusal`,
`causes.Refused`), so no refusal states a sentence composed where the call is refused, and
the module holds the sentence of every tool's refusal. A template whose fields are not exactly
its declared slots, or whose name is taken, raises where it is constructed. A template is filled
from typed values alone: a number, a name, a date, a reference, an id, a field's name, a coverage
in words, a list of such values joined as a list is read, the contract's own message, or a
filled fragment.

A template waiting for its words holds its placeholder, made of its name, a colon, and its
slots in braces in the order declared.
"""

import string
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Sentence:
    """A named template, its slots declared in order, and its text."""

    name: str
    slots: tuple[str, ...]
    text: str

    def __post_init__(self) -> None:
        fields = [
            field for _, field, _, _ in string.Formatter().parse(self.text) if field is not None
        ]
        if len(set(self.slots)) != len(self.slots):
            raise ValueError(f"the sentence {self.name!r} declares a slot twice: {self.slots}")
        if "" in fields or set(fields) != set(self.slots):
            raise ValueError(
                f"the fields of the sentence {self.name!r}, {fields}, are not its slots, "
                f"{list(self.slots)}"
            )
        if self.name in ALL:
            raise ValueError(f"the name {self.name!r} is taken by another sentence")
        ALL[self.name] = self

    @property
    def placeholder(self) -> str:
        """The text of the template waiting for its words."""
        return " ".join([f"{self.name}:", *(f"{{{slot}}}" for slot in self.slots)])

    def of(self, **values: "int | str | date | Said") -> "Said":
        """The sentence filled with a value for each slot, each of a type accepted by its slot."""
        if set(values) != set(self.slots):
            raise TypeError(
                f"the sentence {self.name!r} takes the slots {list(self.slots)}, and was given "
                f"{sorted(values)}"
            )
        for slot, value in values.items():
            if isinstance(value, bool) or not isinstance(value, (int, str, date, Said)):
                raise TypeError(f"the slot {slot!r} of {self.name!r} takes no {type(value)}")
        texts = {
            slot: value.text if isinstance(value, Said) else value for slot, value in values.items()
        }
        return Said(self, values, self.text.format(**texts))


@dataclass(frozen=True)
class Said:
    """A sentence filled: the template, the values given, and the text."""

    sentence: Sentence
    values: dict
    text: str


ALL: dict[str, Sentence] = {}

# --- a reference

Sentence(
    "not_a_trip_reference",
    ("text",),
    "{text!r} is no trip reference. A trip reference has six letters and digits: take it from "
    "the conversation or from list_customer_trips.",
)
Sentence("no_such_trip", ("reference",), "No trip of this customer has the reference {reference}.")
Sentence(
    "not_a_proposal_reference",
    ("text",),
    "{text!r} is no proposal reference. A proposal reference is a trip reference, a dash and the "
    "proposal's number.",
)
Sentence(
    "no_such_proposal",
    ("reference",),
    "No proposal of this customer has the reference {reference}.",
)
Sentence(
    "no_such_option",
    ("proposal", "rank", "ranks"),
    "Proposal {proposal} has no option {rank}: its options are {ranks}.",
)
Sentence("no_suggestion", ("reference",), "Trip {reference} holds no suggestion to take.")
Sentence(
    "no_such_suggestion",
    ("number", "reference", "count"),
    "No suggestion {number}: the suggestions of trip {reference} are numbered 1 to {count}.",
)

# --- the log's order

Sentence(
    "told_after_messages.proposals",
    (),
    "Every message answered was written before the proposals in told_after were told, so those "
    "messages chose and refused none of that trip's options: ask the customer which proposal is "
    "meant, naming each by its reference and what it holds. Words of those messages saying what "
    "the trip should be are still a change.",
)
Sentence(
    "told_after_messages.suggestions",
    (),
    "Every message answered was written before the list of suggestions in told_after was told, "
    "so those messages took none of its suggestions: ask the customer which list is meant, "
    "naming each by its reference and what it holds.",
)

# --- a read of `TripsView`

Sentence("read_timed_out", (), "TripsView did not answer in time. Try again, or tell the customer.")
Sentence(
    "read_failed", (), "TripsView could not read the trip now. Try again, or tell the customer."
)

# --- the call's own fields

Sentence(
    "no_origin",
    (),
    "The call holds no origin, so nothing was passed on: ask the customer which city the trip "
    "starts from.",
)
Sentence(
    "budget_not_above_zero",
    (),
    "The budget is not above zero: ask the customer for it in US dollars.",
)
Sentence(
    "contract_error",
    ("found",),
    "The request breaks the booking contract, so nothing of this call was passed on: {found}.",
)
Sentence(
    "no_change",
    (),
    "The call changes nothing: each part it states stands as the trip holds it, and it adds or "
    "removes no wish. State only what the messages answered ask to change, against the trip as "
    "get_trip shows it, or make no call.",
)

# --- the operations of a change

Sentence(
    "operation_not_one.two_verbs",
    ("place", "verbs"),
    "Operation {place} states {verbs}: an operation states one verb, so write each as an "
    "operation of its own.",
)
Sentence(
    "operation_not_one.no_verb",
    ("place",),
    "Operation {place} states no verb: state add, replace or remove, with one part under it.",
)
Sentence(
    "operation_not_one.two_kinds",
    ("place", "verb", "kinds"),
    "Operation {place} states {kinds} under {verb}: an operation states one part, so write each "
    "as an operation of its own.",
)
Sentence(
    "operation_not_one.no_kind",
    ("place", "verb"),
    "Operation {place} states no part under {verb}: name one part under the verb, by its kind.",
)
Sentence(
    "change_widened",
    ("reference", "staged", "outside"),
    "This call names {outside}, outside the change of trip {reference} staged in this turn, "
    "which names {staged}: nothing of this call was passed on, and the change staged stands "
    "and is passed on. A later call corrects only the parts the change staged names, and what "
    "that change missed is told to the customer as not sent, to be said again.",
)
Sentence(
    "trip_not_read",
    ("reference",),
    "The call replaces a part of trip {reference} with no get_trip of it answered before the "
    "call was written in this turn: call get_trip, then write each replacement from it.",
)
Sentence(
    "trip_changed_since_read",
    ("reference",),
    "Trip {reference} changed after its get_trip in this turn: call get_trip again, and write "
    "the change against the trip as it now shows it.",
)
Sentence(
    "part_named_twice",
    ("part", "first", "second"),
    "Operations {first} and {second} both name {part}: name it in one operation alone, adding, "
    "replacing or removing it as the messages answered ask.",
)

# --- the parts named by a change

Sentence(
    "no_such_party.number",
    ("number", "parties"),
    "No party this operation can name by number has the number {number}: those parties are "
    "{parties}. Name the party meant by its number among them; on an item, a party added by this "
    "call is named by its name, in parties_added, and a party removed by this call is not named.",
)
Sentence(
    "no_such_party.number_none",
    ("number",),
    "No party in force has the number {number}, since this call removes every party in force: "
    "name each party added by this call by its name, in parties_added.",
)
Sentence(
    "not_that_kind",
    ("number", "kind_in_force", "kind_named"),
    "Item {number} of the trip is a {kind_in_force} item, and this operation names it under "
    "{kind_named}: name it under {kind_in_force}, or name the {kind_named} item meant by its "
    "own number.",
)
Sentence(
    "no_such_item",
    ("kind", "number", "items"),
    "The trip holds no {kind} {number}: its items are {items}. Name the item meant among them: by "
    "its kind and number in an operation on an item, and by its number alone in an items budget.",
)
Sentence(
    "no_items_named",
    ("place",),
    "The items_budget of operation {place} names no item: name the numbers of the items it "
    "covers, as get_trip shows them.",
)
Sentence(
    "budget_in_force",
    ("coverage",),
    "The trip already holds a budget covering {coverage}: replace that budget in place of "
    "adding one.",
)
# Two entries of a new trip's budgets for one target stating one of its ends each, or its ends in
# two currencies: the target by its coverage in words.
Sentence("budget_in_force.twice", ("coverage",), "Two entries of budgets state the budget "
         "covering {coverage}, the same end in both or its ends in two currencies, so nothing of "
         "this call was passed on: state each end of that budget once, in one currency.")
Sentence(
    "no_such_budget",
    ("coverage",),
    "The trip holds no budget covering {coverage}. Where the messages answered mean a budget the "
    "trip holds, name it by its coverage as get_trip shows it; otherwise, add the budget in place "
    "of a replacement, and leave out a removal, since there is no such budget to drop.",
)
Sentence(
    "no_such_wish.some",
    ("id", "ids"),
    "The trip holds no wish {id}: remove a wish by one of its ids, {ids}.",
)
Sentence(
    "no_such_wish.none",
    ("id",),
    "The trip holds no wish, so no wish {id} can be removed: leave that operation out.",
)

# --- the trip's structure

Sentence(
    "name_taken.new",
    ("name",),
    "Two parties of the call have one name, {name!r}: give each party a name of its own, since "
    "an item names its parties by their names.",
)
Sentence(
    "name_taken.change",
    ("name",),
    "Two parties of the trip after this call are named {name}: give a party this call adds or "
    "renames a name of its own, and leave every other party's name as it stands.",
)
Sentence("count_below_zero.infants", ("name",), "infants_held of {name!r} is a count, 0 for none.")
Sentence(
    "count_below_zero.journey",
    ("field", "origin", "destination", "date"),
    "{field} of the journey {origin} to {destination} on {date} counts days, 0 for none.",
)
Sentence(
    "count_below_zero.stay",
    ("field", "stay"),
    "{field} of the stay {stay} counts days, 0 for none.",
)
Sentence(
    "date_before_today",
    ("field", "date", "today"),
    "{field} {date} lies before today, {today}: write the date the customer meant, after today. "
    "A date the customer did not ask to change is copied as get_trip shows it, even where it lies "
    "in the past.",
)
Sentence(
    "no_such_party.name",
    ("name",),
    "No party of the call is named {name!r}: name each party of an item by the name it has in "
    "parties.",
)
Sentence(
    "no_such_party.added",
    ("name",),
    "No party added by this call is named {name}: name a party added by this same call by its "
    "name, in parties_added, and a party in force by its number, in parties.",
)
Sentence(
    "no_such_party.own_dates_number",
    ("number",),
    "own_dates names party {number}, which is no party in force on this stay: give own dates "
    "only to a party in force named in the stay's parties.",
)
Sentence(
    "no_such_party.own_dates_name",
    ("name",),
    "own_dates names {name}, which is no party of this stay: give own dates only to a party "
    "named in the stay's parties.",
)
Sentence(
    "party_named_twice.name",
    ("name",),
    "The party {name!r} is named twice in one list: name it once on an item, in its parties, or, "
    "for a party added by a change, in parties_added; and at most once in a stay's own_dates.",
)
Sentence(
    "party_named_twice.number",
    ("number",),
    "Party {number} is named twice in one list: name it once in an item's parties, and at most "
    "once in a stay's own_dates.",
)
# A call stating as null a piece of a part written by it: each piece named by its fragment
# (`piece.*`), joined as a list is read.
Sentence("piece_unknown", ("pieces",), "The call needs {pieces}, each stated as not known, so "
         "nothing of this call was passed on: ask the customer for every piece named, together "
         "in one message, and state each as their answer gives it.")
Sentence(
    "limit_without_end",
    ("coverage",),
    "The budget covering {coverage} states neither at_most nor at_least: state at least one "
    "end. Where the customer wants no such budget, leave out a budget the call adds, and remove "
    "a budget the trip holds in place of replacing it.",
)
Sentence(
    "item_names_removed_party",
    ("name", "item"),
    "This call removes the party {name}, and {item} still names it: replace {item} without "
    "that party, or remove {item}; where the messages answered do not say which, ask.",
)
Sentence(
    "party_on_no_item",
    ("name",),
    "The party {name} is on no item: name it on each item it takes, in the item's parties, or, "
    "for a party added by a change, in parties_added. Where it takes none, leave a party of a new "
    "trip or one added by a change out of the call, and remove a party in force only where the "
    "messages answered say that it leaves the trip; where they do not, ask what it takes.",
)
Sentence(
    "budget_names_absent_item",
    ("coverage", "number"),
    "The budget covering {coverage} names item {number}, which the trip no longer holds after "
    "this call, and a budget keeps the items it covers. As the messages answered say, drop it "
    "(remove it where the trip holds it, and leave it out where this call adds it), or drop it "
    "and add a budget on the items it should now cover; where they do not say which, ask.",
)
Sentence(
    "budget_covers_nothing",
    ("coverage",),
    "The budget covering {coverage} covers no item, since the trip holds no item of that kind "
    "after the call: leave that budget out, or remove it where the trip holds it.",
)
Sentence(
    "writer_not_a_party",
    ("name",),
    "written_by names {name}, which is no party of the trip: write the name of the customer's "
    "own party, or null where the customer is on no party. A change states written_by in every "
    "call.",
)

# --- the flights items computed from the journeys, and a stay's ends tied to them

# A group asked naming a place of no journey (of the call's `count`), a journey in two groups, no
# journey, or journeys of two sets of parties; each group named by its place in bought_together.
Sentence(
    "journeys_grouped_wrong.place",
    ("group", "place", "count"),
    "Group {group} of bought_together names journey {place}, and the call holds {count} "
    "journeys: name each journey by its place in journeys, counted from 1.",
)
Sentence(
    "journeys_grouped_wrong.twice",
    ("place", "first", "second"),
    "Journey {place} is named by group {first} of bought_together and again by group {second}: "
    "a journey is bought in one group alone, so name it once.",
)
Sentence("journeys_grouped_wrong.empty", ("group",), "Group {group} of bought_together names "
         "no journey: name the places of its journeys, or leave the group out.")
Sentence("journeys_grouped_wrong.parties", ("group",), "The journeys of group {group} of "
         "bought_together are not all made by the same parties: flights bought together are "
         "made by the same parties, so group only journeys of one set of parties, a group for "
         "each set.")
# A new trip stating one journey twice, its route and day equal, whatever the parties of each:
# the places of the two in journeys, the earlier first.
Sentence(
    "journeys_grouped_wrong.stated_twice",
    ("first", "second"),
    "Journeys {first} and {second} in journeys have the same origin, destination and day: "
    "state that journey once, naming every party making it, since parties booked apart or "
    "together share a journey made by them all.",
)
# Journeys asked as one booking past the limit, no budget covering them alone: a group by its
# place in bought_together, or an operation of a change by its place, with the count of its
# journeys and the limit read for the call. The ways out differ by tool, so each tool has its own
# sentence.
Sentence(
    "journeys_grouped_wrong.limit",
    ("group", "count", "most"),
    "Group {group} of bought_together is asked as one booking and holds {count} journeys, and "
    "one booking holds at most {most}, so nothing of this call was passed on. Ask the customer "
    "how to split these flights into bookings of at most {most} journeys each, and state each "
    "booking as a group asked as one booking; or, where the customer leaves it to the agency, "
    "state the same journeys in a group with one_booking false, and the tool arranges them.",
)
Sentence(
    "journeys_grouped_wrong.limit_change",
    ("place", "count", "most"),
    "Operation {place} asks its {count} journeys as one booking, and one booking holds at most "
    "{most}, so nothing of this call was passed on. Ask the customer how to split these flights "
    "into bookings of at most {most} journeys each, and state each booking as a flights "
    "operation of the change asked as one booking; or, where the customer leaves it to the "
    "agency, state the same journeys with one_booking false, and the tool arranges them.",
)
# The same refusals where a budget covers the journeys asked, a group's own budget, an addition's
# own, or a budget on an item in force replaced (`budget`, a fragment naming each): one budget
# covers no bookings of the customer's apart, so the ways out are the agency's arrangement, the
# budget covering the items cut together, or the customer's split with a budget stated on each
# booking.
Sentence(
    "journeys_grouped_wrong.limit_budget",
    ("group", "count", "most"),
    "Group {group} of bought_together is asked as one booking and holds {count} journeys, and "
    "one booking holds at most {most}, so nothing of this call was passed on. The group's budget "
    "covers these flights together, and one budget cannot cover separate bookings split by the "
    "customer. Ask the customer how to split these flights into bookings of at most {most} "
    "journeys each, and the budget of each, telling them plainly that the one budget becomes a "
    "budget for each booking, and state each booking as a group asked as one booking, with its "
    "own budget; or, where the customer leaves it to the agency, state the same journeys in a "
    "group with one_booking false, keeping its budget: the tool arranges them, and the budget "
    "covers the bookings it makes together.",
)
Sentence(
    "journeys_grouped_wrong.limit_change_budget",
    ("place", "count", "most", "budget"),
    "Operation {place} asks its {count} journeys as one booking, and one booking holds at most "
    "{most}, so nothing of this call was passed on. These flights are covered together by "
    "{budget}, and one budget cannot cover separate bookings split by the customer. Ask the "
    "customer how to split these flights into bookings of at most {most} journeys each, and the "
    "budget of each, telling them plainly that the one budget becomes a budget for each "
    "booking, and state each booking as a flights operation of the change asked as one "
    "booking, each with a budget of its own: an addition's own budget; for the booking "
    "replacing the item in force, that item's budget replaced; or that item and its budget "
    "removed, and each booking added with its own. Where the customer leaves it to the agency "
    "instead, state the same journeys with one_booking false, keeping the budget: the tool "
    "arranges them, and the budget covers the bookings it makes together.",
)
# A journey written by a change equal to another written by it, or to one of a flights item left
# in force by it: its route and day, the place of the operation writing it again, and where the
# other stands, an operation of the call (`listed.operation`) or an item in force
# (`part.flights`).
Sentence(
    "journeys_grouped_wrong.stated_twice_change",
    ("origin", "destination", "date", "place", "other"),
    "Operation {place} writes the journey {origin} to {destination} on {date}, and {other} "
    "holds it too, so nothing of this call was passed on: state that journey once, naming every "
    "party making it, since parties booked apart or together share a journey made by them all.",
)
# A split or a join leaving the items of a budget in force and named by no operation not whole, or
# code's cut leaving those of a budget stated by the call not whole (`grouping.budgeted`): the
# budget by its items, and the item in force split from them or joined to them. The mend follows
# the messages answered: one call again, the regrouping with that budget removed (the customer
# told it can be stated again on the item to be covered) or restated in the same call on the items
# it should now cover; or the flights kept apart; or, where they do not say which, a question.
Sentence(
    "journeys_grouped_wrong.budget",
    ("coverage", "item"),
    "This call joins item {item} to the items of the budget covering {coverage}, or splits it "
    "from them, and a budget's items stay whole, so nothing of this call was passed on. Where the "
    "messages answered ask for the regrouping over that budget, call again with the regrouping "
    "and, in the same call, that budget either removed, telling the customer that it is removed "
    "and can be stated again on the item it should cover, or removed and stated again, its ends "
    "as they stand, on the items it should now cover. Where they keep the budget as it stands, "
    "keep those flights apart; where they do not say which, ask.",
)
# A stay stating a window of its own at an end tied to a journey: the stay by its number, or by
# its city where the call adds it, and the end by its field.
Sentence(
    "stay_window_at_tied_end", ("stay", "end"), "Stay {stay} states a window of its own at its "
    "{end}, an end tied to a journey: write 0 in that end's two counts of days, since the "
    "booking desk moves that end with the journey."
)

# --- the fragments wording a part inside a sentence

Sentence("part.party", ("number",), "party {number}")
Sentence("part.flights", ("number",), "flights {number}")
Sentence("part.stay", ("number",), "stay {number}")
Sentence("part.wish", ("id",), "wish {id}")
Sentence("part.budget", ("coverage",), "the budget covering {coverage}")
Sentence("added.party.one", (), "a party added")
Sentence("added.party.many", ("count",), "{count} parties added")
Sentence("added.flights.one", (), "a flights item added")
Sentence("added.flights.many", ("count",), "{count} flights items added")
Sentence("added.stay.one", (), "a stay added")
Sentence("added.stay.many", ("count",), "{count} stays added")
Sentence("added.budget.one", (), "an added item's own budget")
Sentence("added.budget.many", ("count",), "{count} added items' own budgets")
Sentence("added.wish.one", (), "a wish added")
Sentence("added.wish.many", ("count",), "{count} wishes added")
# A piece not known: a child's age by the name of its party; a stay's rooms by the stay, a
# fragment naming a stay in force by its number (`part.stay`) and a stay of the call by its city
# and dates (`listed.stay`); a currency, named once for every limit stating none; and whether a
# new trip has a budget.
Sentence("piece.child_age", ("name",), "the age of each child of the party {name}")
Sentence("piece.rooms", ("stay",), "the number of rooms of {stay}")
Sentence("piece.currency", (), "the currency of each budget stating none")
Sentence("piece.budget", (), "whether the trip has a budget")
Sentence("listed.party", ("name", "number"), "{name} (party {number})")
Sentence("listed.item", ("kind", "number"), "{kind} {number}")
Sentence("listed.operation", ("place",), "operation {place}")
Sentence(
    "listed.stay", ("city", "check_in", "check_out"), "the stay in {city} from {check_in} "
    "to {check_out}"
)

# --- the record of what was sent (`shown.py`): its lines, each a fragment filled by code, and
# each field of a part replaced, by its name in the form shown
Sentence("shown.new_trip", (), "The new trip, as sent to the booking desk:")
Sentence("shown.change", ("reference",), "The change to trip {reference}, as sent to the "
         "booking desk:")
Sentence(
    "shown.party",
    ("number", "adults", "children", "infants_held"),
    "Party {number}. Adults: {adults}; children: {children}; infants held on a lap: "
    "{infants_held}",
)
Sentence("shown.children", ("ages",), "aged {ages}")
Sentence("shown.children.none", (), "none")
Sentence("shown.infants_held", ("count",), "{count}")
Sentence("shown.infants_held.none", (), "none")
# An item in words (`notifications.an_item`, which begins in lower case) and its parties: a line
# of its own, so its words begin it as a sentence.
Sentence("shown.item", ("item", "parties"), "For {parties}: {item}")
# A count of days, the fragment chosen by code from the number: one day, or any other count.
Sentence("shown.days.one", (), "1 day")
Sentence("shown.days.many", ("count",), "{count} days")
# A window, each count of days a fragment of `shown.days`. A journey is named by its places too,
# since a number alone reads as an item's number.
Sentence(
    "shown.journey_window",
    ("journey", "origin", "destination", "days_before", "days_after"),
    "Journey {journey}, {origin} to {destination}, may leave up to {days_before} earlier and up "
    "to {days_after} later",
)
Sentence(
    "shown.check_in_window",
    ("days_before", "days_after"),
    "The check-in may be up to {days_before} earlier and up to {days_after} later",
)
Sentence(
    "shown.check_out_window",
    ("days_before", "days_after"),
    "The check-out may be up to {days_before} earlier and up to {days_after} later",
)
Sentence(
    "shown.own_dates",
    ("party", "from_date", "to_date"),
    "Party {party} stays from {from_date} to {to_date}",
)
Sentence("shown.own_dates.none", (), "none")
Sentence("shown.at_check_in", (), "the check-in")
Sentence("shown.at_check_out", (), "the check-out")
Sentence("shown.rooms", ("count",), "Rooms: {count}")
Sentence("shown.rooms.none", (), "rooms not stated")
Sentence("shown.rooms.arranged", (), "Rooms: 1, arranged by the agency, since one adult stays")
Sentence("shown.budget", ("coverage",), "Budget covering {coverage}")
Sentence("shown.at_most", ("end",), "Highest total: {end}")
Sentence("shown.at_least", ("end",), "Lowest total: {end}")
Sentence("shown.end", ("amount", "firmness"), "{amount} ({firmness})")
Sentence("shown.end.none", (), "none")
Sentence("shown.firm", (), "a firm limit")
Sentence("shown.not_firm", (), "a guide")
Sentence("shown.cut_at_limit", ("items", "most"), "Flights {items}: arranged by the agency as "
         "separate bookings, each of at most {most} journeys")
Sentence("shown.coverage_followed", ("was", "now"), "The budget covering {was} now covers {now}, "
         "following its flights, as arranged by the agency")
Sentence("shown.wishes_passed_on", (), "Your wishes: passed on in your own words")
Sentence("shown.wishes_withdrawn", ("count",), "Wishes taken back: {count}")
Sentence("shown.reopens", (), "The approved trip is opened again")
Sentence("shown.planned_again", ("item",), "Every journey of flights {item} is planned again, "
         "those not changed too")
Sentence("shown.added", (), "Added:")
Sentence("shown.replaced", (), "Updated:")
Sentence("shown.removed", (), "Removed:")
Sentence("shown.parties", (), "The trip's parties after this change:")
Sentence("shown.party_named", ("number",), "Party {number}:")
Sentence("shown.replaced.party", ("number",), "Party {number}:")
Sentence("shown.replaced.flights", ("item", "route"), "Flights {item}, {route}:")
Sentence("shown.replaced.stay", ("item", "city"), "Stay {item} in {city}:")
Sentence("shown.replaced.budget", ("coverage",), "Budget covering {coverage}:")
Sentence("shown.leg", ("origin", "destination"), "{origin} to {destination}")
# A journey of a flights item written whole, its window's counts of days fragments of
# `shown.days`.
Sentence(
    "shown.journey",
    ("origin", "destination", "date", "days_before", "days_after"),
    "{origin} to {destination} on {date} (leaving up to {days_before} earlier and up to "
    "{days_after} later)",
)
# A journey of a flights item written whole, with no window on either side.
Sentence(
    "shown.journey.no_window",
    ("origin", "destination", "date"),
    "{origin} to {destination} on {date}",
)
Sentence("shown.changed", ("field", "was", "now"), "Changed {field}: was {was}, now {now}")
Sentence(
    "shown.journey_changed",
    ("journey", "field", "was", "now"),
    "Changed journey {journey}, {field}: was {was}, now {now}",
)
Sentence("shown.name_was", (), "Before this change:")
Sentence("shown.field.adults", (), "adults")
Sentence("shown.field.children", (), "children")
Sentence("shown.field.infants_held", (), "infants held on a lap")
Sentence("shown.field.parties", (), "parties")
Sentence("shown.field.journeys", (), "journeys")
Sentence("shown.field.own_dates", (), "own dates")
Sentence("shown.field.city", (), "city")
Sentence("shown.field.check_in", (), "check-in")
Sentence("shown.field.check_out", (), "check-out")
Sentence("shown.field.check_in_days_before", (), "days the check-in may be earlier")
Sentence("shown.field.check_in_days_after", (), "days the check-in may be later")
Sentence("shown.field.check_out_days_before", (), "days the check-out may be earlier")
Sentence("shown.field.check_out_days_after", (), "days the check-out may be later")
Sentence("shown.field.rooms", (), "rooms")
Sentence("shown.field.currency", (), "currency")
Sentence("shown.field.at_most", (), "highest total")
Sentence("shown.field.at_least", (), "lowest total")
Sentence("shown.field.origin", (), "origin")
Sentence("shown.field.destination", (), "destination")
Sentence("shown.field.departure_date", (), "departure date")
Sentence("shown.field.days_before", (), "days it may leave earlier")
Sentence("shown.field.days_after", (), "days it may leave later")
