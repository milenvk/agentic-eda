"""The pending selection: a state of the `Customer`, changed by code alone, in three transitions,
each told in a record (design 06, Confirming a Selection).

- *Set:* `propose_selection` names an option, and the turn's end stores a record of the choice
  awaiting, restating the option from the proposal's own fields (`records.choice_awaiting`).
  The `Customer`'s pending selection is that option, with the `seq` of the record.
- *Sent:* `confirm_selection` stages `booking.OptionSelectionRequested` for the selection held,
  and the turn's end stores a record of the choice sent in the same commit and clears it.
- *Ended:* a selection held ends where another choice replaces it in a turn, or where any
  customer-facing entry of a later activation follows its record (a turn's words, a fact told,
  a turn failed). Its ending is told in a record of the choice ended.

A turn holds its selection in one variable (`Pending.held`), read and written by the two tools
alone; neither tool reads the `Customer`'s pending selection. At the turn's start the variable
holds the selection loaded with the `Customer`, its record committed by an earlier activation,
or nothing. Any call of `propose_selection` takes that selection out of the variable once,
at the call's entry, whatever follows (`Pending.called`), so a `confirm_selection` after it in
the same turn sends nothing: neither the selection loaded nor the one just set, its record not
yet committed. A selection is sent only where its record was committed by an earlier activation
and every message answered by the turn was written after that record, by the one rule of
`history.written_after`: stored after it, the first one's `seq` above the record's, and sent
after it was saved, the earliest `created_at`, the time stamped by its channel, later than the
record's.

Whether the customer's message confirms is the model's reading, and its one trigger of a
selection sent. The state bounds that reading: a "yes" confirms only the choice restated to the
customer just before it.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from agentic_eda.state_view import StateView
from travel_agency.events.booking import OptionSelectionRequested, TripItinerary

from . import history, records
from .customer import Customer, PendingSelection
from .messages import Message


@dataclass
class Restated:
    """An option named by `propose_selection` in this turn, at the time of the newest message
    answered by the turn, and the id of the call naming it: the turn's end stores a
    record of the choice awaiting from it, shown in that call's answer."""

    trip_id: int
    proposal: int
    rank: int
    option: TripItinerary
    at: datetime
    call: str


@dataclass
class Held:
    """The selection loaded with the `Customer`, its record committed by an earlier activation.
    `standing` says whether the messages answered by the turn may confirm it: `sendable`; or
    `before_record`, the message stored before the record or sent before it was saved."""

    selection: PendingSelection
    standing: Literal["sendable", "before_record"]


# Why `confirm_selection` sent nothing, for its answer.
Unsent = Literal["sent_already", "proposed", "nothing_held", "before_record"]


@dataclass
class Changed:
    """One change of the selection in a turn: a selection `sent`, or `replaced` by the choice
    `by`, and the id of the call making the change, in whose answer its record is
    shown."""

    change: Literal["sent", "replaced"]
    choice: PendingSelection | Restated
    by: Restated | None
    call: str


@dataclass
class Pending:
    """The turn's one variable of the pending selection, and the changes made to it, in order.

    `held` is the selection the turn may still send or replace: the one loaded (`Held`), one
    set in this turn (`Restated`), or None. `sent` holds the selection sent in this turn, by
    its trip's id, and `changes` each selection sent or replaced, in the order of the calls,
    with the choice replacing it and the call making the change."""

    held: Held | Restated | None
    sent: dict[int, PendingSelection] = field(default_factory=dict)
    changes: list[Changed] = field(default_factory=list)

    def confirm(self, customer_id: int, call: str) -> OptionSelectionRequested | Unsent:
        """`confirm_selection`, in the call `call`: the request for the selection held, where it
        is the one loaded and sendable; otherwise why nothing is sent."""
        held = self.held
        if isinstance(held, Held) and held.standing == "sendable":
            chosen = held.selection
            self.held = None
            self.sent[chosen.trip_id] = chosen
            self.changes.append(Changed("sent", chosen, None, call))
            return OptionSelectionRequested(
                trip_id=chosen.trip_id,
                customer_id=customer_id,
                proposal=chosen.proposal,
                rank=chosen.rank,
            )
        if isinstance(held, Held):
            return held.standing
        if isinstance(held, Restated):
            return "proposed"
        return "sent_already" if self.sent else "nothing_held"

    def sent_for(self, trip_id: int | None) -> PendingSelection | None:
        """The selection of the trip sent in this turn, if any: a proposal for that trip sets
        nothing."""
        return self.sent.get(trip_id)

    def called(self) -> Held | None:
        """The entry of a call of `propose_selection`, whatever follows: the call accepted, or
        refused for any reason. The selection loaded leaves the variable here, once, and is
        returned for `propose`. A call refused leaves it ended at the turn's end by the turn's
        first entry (`turns.stage`); a selection set in this turn stays."""
        held = self.held
        if not isinstance(held, Held):
            return None
        self.held = None
        return held

    def propose(self, restated: Restated, taken: Held | None) -> None:
        """`propose_selection` accepted, with the option named in the call `restated.call`: it
        replaces the selection `taken` out of the variable at the call's entry, or else one set
        in this turn."""
        replaced = taken.selection if taken is not None else self.held
        if replaced is not None:
            self.changes.append(Changed("replaced", replaced, restated, restated.call))
        self.held = restated


async def loaded(view: StateView, customer: Customer, own: dict) -> Held | None:
    """The selection loaded with the `Customer`, and whether the messages answered by the turn,
    `own` (the first one's `seq` and the earliest `created_at` among them), may confirm it: the row
    named by `restatement_seq` is a record of a choice awaiting, and every message answered was
    written after it (`history.written_after`), each stored after it and sent after it was
    saved.

    A selection naming a row that is no record of a choice awaiting raises: every selection
    stored names one, as a volume of an earlier build is started anew."""
    selection = customer.pending_selection
    if selection is None:
        return None
    found = await view.find(customer_id=customer.customer_id, seq=selection.restatement_seq)
    record = found[0] if found else None
    if (
        record is None
        or record.get("kind") != "record"
        or record.get("record_type") != "choice_awaiting"
    ):
        raise ValueError(
            f"the pending selection of customer {customer.customer_id} names row "
            f"{selection.restatement_seq}, which is no record of a choice awaiting"
        )
    after = history.written_after(history.Logged.of(own), history.Logged.of(record))
    return Held(selection, "sendable" if after else "before_record")


class NoOption(LookupError):
    """A rank of no option of a proposal: the proposal's reference, the rank named and the ranks
    held, as fields, for the tool to fill its sentence from."""

    def __init__(self, proposal: str, rank: int, ranks: list[int]) -> None:
        super().__init__(proposal, rank, ranks)
        self.proposal = proposal
        self.rank = rank
        self.ranks = ranks


def chosen(read: dict, number: int, rank: int) -> TripItinerary:
    """The option of rank `rank` of proposal `number` of the trip read; a `NoOption` naming the
    ranks held where the proposal holds no such option. The proposal is one of the read."""
    (named,) = [each for each in read["proposals"] if each["proposal"] == number]
    options = {each["rank"]: each for each in named["options"]}
    if rank not in options:
        raise NoOption(named["proposal_reference"], rank, sorted(options))
    return TripItinerary.model_validate(options[rank])


def held_over(customer: Customer, staged: list) -> bool:
    """Whether the `Customer` holds a selection set by an earlier activation, its record no entry
    of this activation: a customer-facing entry of this activation ends it."""
    held = customer.pending_selection
    return held is not None and all(
        not isinstance(entry, Message) or entry.seq != held.restatement_seq for entry in staged
    )


def ended(customer: Customer) -> dict:
    """The selection held over, ended by a later entry: cleared from the `Customer`, and the
    fields of the record of its ending (`later_entry`)."""
    held = customer.pending_selection
    customer.pending_selection = None
    return records.choice_ended(held, awaiting_seq=held.restatement_seq, by=None)


def close(
    pending: Pending,
    customer: Customer,
    ids: dict[int, str],
    stage: Callable[..., Message],
) -> None:
    """The turn's end: each selection sent or replaced in the turn, told in a record in the order
    of the calls, a choice replaced with the choice replacing it, then the record of the choice
    awaiting for a selection set in this turn and held at its end, recorded as the `Customer`'s
    pending selection with that record's `seq`. `ids` holds the id of the request sent for each
    trip, and `stage` stages one entry, given first the id of the call it was
    written from.

    A selection loaded and left untouched by the tools, or taken out of the variable by a
    proposal refused, stays on the `Customer` here: the turn's first entry ends it (`stage`)."""
    for each in pending.changes:
        choice = each.choice
        if each.change == "sent":
            customer.pending_selection = None
            sent = records.choice_sent(choice, ids[choice.trip_id], choice.restatement_seq)
            stage(each.call, **sent)
        elif isinstance(choice, PendingSelection):
            customer.pending_selection = None
            seq = choice.restatement_seq
            stage(each.call, **records.choice_ended(choice, awaiting_seq=seq, by=each.by))
        else:
            stage(each.call, **records.choice_ended(choice, awaiting_seq=None, by=each.by))
    if isinstance(pending.held, Restated):
        set_now = pending.held
        awaiting = stage(set_now.call, **records.choice_awaiting(set_now))
        customer.pending_selection = PendingSelection(
            trip_id=set_now.trip_id,
            proposal=set_now.proposal,
            rank=set_now.rank,
            restatement_seq=awaiting.seq,
        )
