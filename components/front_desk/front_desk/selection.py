"""The selection of an option, in two of the customer's messages: the restatement, a record of the
choice awaiting written by code from a read of `TripsView` (`records.choice_awaiting`), and the
four conditions of the customer's next message confirming it (design 06, Confirming a
Selection).

The restatement tells the option as the proposal's record tells it, by the same function
(`notifications.option_parts`): each pick under its item's number, what each pick breaks, the
total, the wishes given up, each limit passed with its budget named by `coverage.words` from
the coverage carried in the limit itself, and how long its prices are held. So an option of an
earlier proposal is restated as that proposal stated it, whatever the budgets in force hold by
then. An expired option, its prices held until a time now passed, is restated all the same,
with its expiry: the booking desk judges the selection, and refuses it.

Whether the customer's message confirms is the model's reading. The four conditions bound that
reading to the selection restated just before:

1. the `Customer` loaded at the start of the turn held a pending selection;
2. the restatement is the last message sent by the Front Desk to the customer, or that last
   message is the restating turn's own words, stored with the next `seq` in the same commit;
3. the turn called no `propose_selection`;
4. the customer's message was sent after the restatement was saved: it was stored after the
   restatement, its `seq` above the restatement's, and its `created_at`, the time stamped by
   its channel, is later than the restatement's.
"""

from dataclasses import dataclass
from datetime import datetime

from travel_agency.events.booking import TripItinerary
from travel_agency.reference import proposal_reference

from . import notifications
from .customer import PendingSelection


@dataclass
class Restated:
    """An option restated by a turn, at the time of the turn's own message: the turn stores a
    record of the choice awaiting from it, and the pending selection is recorded with the
    record's `seq`."""

    trip_id: int
    proposal: int
    rank: int
    option: TripItinerary
    at: datetime


def chosen(read: dict, number: int, rank: int) -> TripItinerary:
    """The option of rank `rank` of proposal `number` of the trip read; a `LookupError` naming
    the ranks held where the proposal holds no such option. The proposal is one of the read."""
    (named,) = [each for each in read["proposals"] if each["proposal"] == number]
    options = {each["rank"]: each for each in named["options"]}
    if rank not in options:
        ranks = notifications.joined([str(each) for each in sorted(options)])
        raise LookupError(
            f"Proposal {named['proposal_reference']} has no option {rank}: its options are {ranks}."
        )
    return TripItinerary.model_validate(options[rank])


def refusal(
    held: PendingSelection | None,
    proposed: bool,
    last_sent: dict | None,
    sent: datetime,
    seq: int,
) -> str | None:
    """Why the customer's message confirms nothing, for the model; None where the four
    conditions hold. `held` is the pending selection of the `Customer` loaded at the start of
    the turn, `proposed` whether the turn called `propose_selection`, `last_sent` the last
    message sent by the Front Desk to the customer, as stored, and `sent` and `seq` the
    `created_at` and the `seq` of the customer's message."""
    if proposed:  # the third condition
        return (
            "propose_selection was called in this turn, so nothing was passed on: a selection "
            "is confirmed in the message after its restatement."
        )
    if held is None:  # the first condition
        return (
            "No selection awaits the customer's confirmation, so nothing was passed on. Where the "
            "customer chooses an option, call propose_selection with the proposal's reference "
            "and the option's rank: the customer confirms it in the next message."
        )
    named = f"option {held.rank} of proposal {proposal_reference(held.trip_id, held.proposal)}"
    restate = (
        f"Restate {named} with propose_selection, for the customer to confirm it in the next "
        "message."
    )
    if not restated_last(held, last_sent):  # the second condition
        return (
            f"The agency sent the customer another message after the restatement of {named}, "
            f"so the customer's message may answer that one, and nothing was passed on. {restate}"
        )
    # The fourth condition: a message stored before the restatement was written before it,
    # whatever the two clocks read.
    if seq < held.restatement_seq or sent <= datetime.fromisoformat(last_sent["created_at"]):
        return (
            f"The customer's message was sent before the restatement of {named} was saved, so "
            f"it confirms nothing, and nothing was passed on. {restate}"
        )
    return None


def restated_last(held: PendingSelection, last_sent: dict | None) -> bool:
    """Whether the last message sent is the restatement, or the restating turn's own words: an
    `agent` entry stored with the `seq` after the restatement's, in the same commit."""
    if last_sent is None:
        return False
    if last_sent["seq"] == held.restatement_seq:
        return True
    return last_sent["seq"] == held.restatement_seq + 1 and last_sent.get("kind") == "agent"
