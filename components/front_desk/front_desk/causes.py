"""Why a call passed nothing on: one enumeration, `Cause`, for every refusal of the Front Desk's
tools (`ToolCause`) and for every call sent back by PydanticAI (`SentBack`), the two apart, so
the writer of each value is part of its type (design 06, Why a call passed nothing on).

A tool refusing a call answers with `refusal`: a cause of a tool, set by the code path refusing
and never read from a text, beside a sentence for the model, filled from a template of
`sentences.py`. The code composing a trip refuses by raising `Refused`, holding the two. A call
sent back by the framework before its tool ran is stored with its mark, read by the adapter from
the framework's typed part, and no text of the framework's is kept. A value outside the tools'
causes raises in a refusal, a mark of the framework's too.
"""

from typing import Literal, get_args

from .sentences import ALL, Said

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
    "no_change",  # `change_trip`'s difference is empty, and no wish is added or removed
    "contract_error",  # the request composed breaks the booking contract
    # the operations of a change
    "operation_not_one",  # an operation with no verb or two, or under its verb no kind or two
    "change_widened",  # a later call of the turn naming a part not named by the staged change
    "trip_not_read",  # a replacement with no read of the trip in an earlier model request
    "trip_changed_since_read",  # the revision read in the turn is no longer in force
    "part_named_twice",  # two operations name one part
    # the parts named by a change
    "not_that_kind",  # an item's number naming an item of the other kind
    "no_such_item",  # a number of no item in force
    "no_items_named",  # a budget on items naming no item
    # an addition of a budget for a coverage holding one, two budgets of the trip composed
    # covering the same items, whatever the form of each coverage, or two entries of a new trip
    # for one target stating one end, or two currencies
    "budget_in_force",
    "no_such_budget",  # a replacement or a removal of a budget for a coverage holding none
    "no_such_wish",  # an id of no wish in force
    # the trip's structure, as composed by `requirements.py` and `operations.py`
    "name_taken",  # two parties of one name, in the call or on the trip after the call
    "count_below_zero",  # a count of infants held, or of a journey's or a stay's days, below zero
    "date_before_today",  # a date written by the call before the turn's day
    "no_such_party",  # a party named in an entry is no party of the call or of the trip
    "party_named_twice",  # an entry names one party twice
    "limit_without_end",  # a limit stating neither end
    # a piece stated as null, as not known, in a part written by the call: a stay's rooms where
    # more than one adult stays, a child's age, a limit's currency, or a new trip's budgets where
    # the call states no budget anywhere
    "piece_unknown",
    "item_names_removed_party",  # an item not restated holds a party removed by the call
    "party_on_no_item",  # a party of the result is on no item
    "budget_names_absent_item",  # a budget on items names an item not in the result
    "budget_covers_nothing",  # a budget for a kind with no item of that kind left
    "writer_not_a_party",  # `written_by` names no party of the trip before the call or after it
    # a group asked naming no journey, a journey twice, or journeys of two sets of parties;
    # journeys asked as one booking past the limit; a new trip stating one journey twice, or a
    # change writing one twice or one of an item left in force by it; or a split or a join leaving
    # the items of a budget not whole (`grouping.py`)
    "journeys_grouped_wrong",
    "stay_window_at_tied_end",  # a stay stating a window of its own at an end tied to a journey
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


class Refused(Exception):
    """A call refused by the Front Desk's code: its cause, set where the call is refused, and
    the sentence filled for the model. A plain string raises."""

    def __init__(self, cause: ToolCause, said: Said) -> None:
        if not isinstance(said, Said):
            raise TypeError(f"a refusal takes a sentence filled, and was given {type(said)}")
        super().__init__(said.text)
        self.cause = checked(cause)
        self.said = said


def refused(cause: ToolCause, sentence: str, **values) -> Refused:
    """The refusal of a cause, its sentence named in the module of sentences and filled."""
    return Refused(cause, ALL[sentence].of(**values))


def refusal(cause: ToolCause, said: Said) -> dict:
    """A tool's answer passing nothing on: the cause, and the text of a sentence of the module
    of sentences, filled. A plain string raises, so no refusal states a sentence composed where
    the call is refused."""
    if not isinstance(said, Said):
        raise TypeError(f"a refusal takes a sentence filled, and was given {type(said)}")
    return {"cause": checked(cause), "error": said.text}


def marked(mark: SentBack, sentence: str) -> dict:
    """A call sent back by the framework, as a later turn reads its answer: its mark, as stored,
    and code's sentence beside it. A value of no mark raises."""
    if mark not in SENT_BACK:
        raise ValueError(f"{mark!r} is no mark of a call sent back")
    return {"cause": mark, "error": sentence}
