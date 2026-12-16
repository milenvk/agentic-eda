"""Why a call passed nothing on: one enumeration, `Cause`, for every refusal of the Front Desk's
tools (`ToolCause`) and for every call sent back by PydanticAI (`SentBack`), the two apart, so
the writer of each value is part of its type (design 06, Why a call passed nothing on).

A tool refusing a call answers with `refusal`: a cause of a tool, set by the code path refusing
and never read from a text, beside a sentence for the model. A call sent back by the framework
before its tool ran is stored with its mark, read by the adapter from the framework's typed
part, and no text of the framework's is kept. A value outside the tools' causes raises in a
refusal, a mark of the framework's too.
"""

from typing import Literal, get_args

# A call sent back by PydanticAI before its tool ran: its arguments broke the tool's schema, or
# it named no tool of the agent's.
SentBack = Literal["schema_refused", "unknown_tool"]

ToolCause = Literal[
    # a reference
    "not_a_trip_reference",  # a string that is no trip reference
    "not_a_proposal_reference",  # a string that is no proposal reference
    "no_such_trip",  # no trip of this customer has the reference
    "no_such_proposal",  # no proposal of this customer has the reference
    "no_such_option",  # the proposal holds no option of the rank named
    "no_suggestion",  # the trip's latest proposal or open question holds no suggestion
    "no_such_suggestion",  # no suggestion of the number named
    # the log's order
    "told_after_messages",  # a list bound by the call was told after every message answered
    # a read of `TripsView`
    "read_timed_out",  # `TripsView` did not answer in time
    "read_failed",  # `TripsView` could not read the trip
    # the call's own fields
    "no_origin",  # `request_inspiration` holds no origin
    "budget_not_above_zero",  # `request_inspiration`'s budget is not above zero
    "no_change",  # `change_trip` states no change and no words about wishes
    "contract_error",  # the request composed breaks the booking contract
    # the trip's structure, as composed by `requirements.py`
    "name_taken",  # a party's name is another party's, in the call or on the trip
    "party_named_twice",  # an item names one party twice
    "item_named_twice",  # one list of edits, or one party joining, names an item twice
    "no_such_party",  # a name of no party of the call or of the trip
    "writer_not_a_party",  # `written_by` names no party
    "no_such_item",  # a number of no item of the trip as read
    "item_absent",  # an item gone with the removals of the same change
    "count_below_zero",  # a count of infants held, or of a journey's days, below zero
    "move_of_no_days",  # an item moved by 0 days
    "window_below_one_day",  # an item's dates widened by less than one day
    "rooms_on_flights",  # rooms set on a flights item
    "no_items_named",  # a budget on items naming no item
    "limit_without_end",  # a limit stating neither end
]

# Every cause a reader meets: a tool's, or a mark of the framework's.
Cause = Literal[ToolCause, SentBack]

TOOL_CAUSES: frozenset[str] = frozenset(get_args(ToolCause))
SENT_BACK: frozenset[str] = frozenset(get_args(SentBack))
CAUSES: frozenset[str] = TOOL_CAUSES | SENT_BACK


def checked(cause: str) -> str:
    """The cause, where the tools' causes hold it; a `ValueError` otherwise, for a mark of the
    framework's too, which a tool never sets."""
    if cause not in TOOL_CAUSES:
        raise ValueError(f"{cause!r} is no cause of a tool's refusal")
    return cause


def refusal(cause: ToolCause, sentence: str) -> dict:
    """A tool's answer passing nothing on: the cause, and the sentence for the model."""
    return {"cause": checked(cause), "error": sentence}


def marked(mark: SentBack, sentence: str) -> dict:
    """A call sent back by the framework, as a later turn reads its answer: its mark, as stored,
    and code's sentence beside it. A value of no mark raises."""
    if mark not in SENT_BACK:
        raise ValueError(f"{mark!r} is no mark of a call sent back")
    return {"cause": mark, "error": sentence}
