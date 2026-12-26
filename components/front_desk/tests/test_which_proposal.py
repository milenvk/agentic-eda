"""Which Proposal a Reply Names (design 06): a customer's message answers only what was shown
before it was written, by one rule (`history.written_after`): a message was written after a
record where it was stored after the record in the log's order and sent after the record was
saved, its time later than the record's. The confirmation reads the order by it, and so does
every tool binding a list told to the customer:

- `propose_selection` and `reject_proposal`: where a proposal of a trip was told after every
  message answered by a turn, neither binds an option of that trip from them, whichever proposal
  is named by the call: the call answers `told_after_messages`, with the proposal named and the
  references of the trip's proposals told after the messages, and stages nothing;
- `take_suggestion`: where the proposal or the question holding the list bound by the call was
  told after every message answered, the call answers `told_after_messages`, with the trip and
  the suggestion named and the reference of what was told after, and stages nothing;
- a record told between two messages answered binds: the newest message came after it;
- a record of another trip refuses nothing;
- the record told after is judged by the log's order and by the two clocks: one stored after the
  message refuses whatever its time, and one stored before it refuses where the message was sent
  no later than the record was saved;
- the lists told are read from the records of `booking.ProposalReady` and
  `booking.ClarificationRequested` alone, by their fields, and such a record naming no trip, or a
  proposal's naming no number, raises.
"""

from datetime import UTC, datetime, timedelta

import pytest
import scripted
from agentic_eda.contracts import binding_of
from conftest import ANNA, committed_meanwhile, iso
from facts import (
    TRIP_ID,
    clarification_requested,
    moved,
    option,
    proposal_ready,
    suggestion,
    the_picks,
)
from front_desk import history, records, sentences
from scripted import call
from travel_agency.events.booking import ClarificationRequested, ProposalReady
from travel_agency.events.customer import FORMS
from travel_agency.reference import proposal_reference, trip_reference
from trips_read import REFERENCE, proposal, trip_read

from test_selection import pending, received, selections

OTHER = 5120  # a second trip of Anna's
FIRST, SECOND = f"{REFERENCE}-1", f"{REFERENCE}-2"
SAID = f"Option 1 of {FIRST}, please."
EARLIER_WORDS = "About my trip."
WORDS = "Noted."
REJECTION = "booking.ProposalRejectionRequested"
CHANGE = "booking.TripChangeRequested"
LATER = suggestion("Stay 3 a day later", "Item 3 a day later.", moved(1, 3))

# The sentences of a list told after the messages answered.
PROPOSALS = sentences.ALL["told_after_messages.proposals"].text
SUGGESTIONS = sentences.ALL["told_after_messages.suggestions"].text

# Each tool binding a list of Anna's trip: the call, whether its answer accepted it, and its
# refusal where proposal 2 of the trip, the latest, was told after the messages.
CALLS = {
    "propose_selection": (
        call("propose_selection", proposal_reference=FIRST, rank=1),
        lambda answer: answer.get("selection") == "set",
        {"error": PROPOSALS, "proposal": FIRST},
    ),
    "reject_proposal": (
        call("reject_proposal", proposal_reference=FIRST, reason="Show me others."),
        lambda answer: answer.get("staged") == "new",
        {"error": PROPOSALS, "proposal": FIRST},
    ),
    "take_suggestion": (
        call("take_suggestion", trip_reference=REFERENCE, suggestion=1),
        lambda answer: answer.get("staged") == "new",
        {"error": SUGGESTIONS, "trip": REFERENCE, "suggestion": 1},
    ),
}
PROPOSAL_TOOLS = ["propose_selection", "reject_proposal"]


def a_trip(trip_id: int = TRIP_ID) -> dict:
    """A trip of Anna's, holding proposals 1 and 2, each with one option and one suggestion."""
    options = [option(1, the_picks())]
    held = [proposal(1, options, suggestions=[LATER]), proposal(2, options, suggestions=[LATER])]
    return trip_read(trip_id=trip_id, proposals=held)


def a_trip_asked() -> dict:
    """A trip of Anna's awaiting the answer to its open question, holding one suggestion, after
    proposal 1."""
    question = clarification_requested([LATER]).model_dump(
        mode="json", include={"requirements_revision", "cause", "items", "question", "suggestions"}
    )
    return trip_read(
        status="awaiting clarification",
        proposals=[proposal(1, [option(1, the_picks())], suggestions=[LATER])],
        clarification=question,
    )


def proposal_told(trip_id: int, number: int) -> ProposalReady:
    return proposal_ready().model_copy(
        update={
            "trip_id": trip_id,
            "proposal": number,
            "proposal_reference": proposal_reference(trip_id, number),
        }
    )


def question_told(trip_id: int = TRIP_ID) -> ClarificationRequested:
    return clarification_requested([LATER]).model_copy(update={"trip_id": trip_id})


async def told(talking, fact, at=None) -> int:
    """The record of the fact, written by the Front Desk's writer of records and stored straight
    into the log at the next `seq`, its time `at` or the clock's next reading. Returns its
    `seq`."""
    id = f"fact-{fact.trip_id}-{getattr(fact, 'proposal', 0)}"
    written = records.fact_received(fact, id, FORMS["chat"])
    written["parts"] = [part.model_dump() for part in written["parts"]]
    return await talking.store_message(
        ANNA,
        created_at=iso(at or talking.clock.now()),
        channel="chat",
        direction="outbound",
        correlation_id=f"flow-of-trip-{fact.trip_id}",
        **written,
    )


async def said_earlier(talking) -> int:
    """A message of Anna's stored and not yet answered: the next turn answers it with the one
    said after it."""
    return await talking.store_message(
        ANNA,
        created_at=iso(talking.clock.now()),
        channel="chat",
        direction="inbound",
        content=EARLIER_WORDS,
        correlation_id="chat-0",
        kind="customer",
    )


async def answer_of(talking, made: dict, runs: int = 1, at=None) -> dict:
    """Anna's message `SAID`, sent at `at` or the clock's next reading: the scripted model makes
    the call on the turn's opening request, in each of its `runs`, then answers with words. The
    call's answer in the last run, as the model read it."""
    scripted.script(
        scripted.answers(made, **scripted.opening(SAID), times=runs),
        scripted.says(WORDS, times=None),
    )
    await talking.say(ANNA, SAID, "chat-1", at=at)
    await talking.settled()
    assert talking.broker.failed == [] and talking.broker.unprocessable == []
    requested = scripted.requests()
    (answer,) = scripted.tool_answers(requested[-1], requested[-2])
    return answer


async def told_meanwhile(talking, monkeypatch, made: dict, *facts, at=None) -> dict:
    """Anna's message, and while its turn runs, each fact of `facts` told, each record's time
    `at` or the clock's: the turn's commit is refused, and its rerun reads the records stored
    after the message. The call's answer in the rerun."""

    async def facts_told():
        for fact in facts:
            await told(talking, fact, at=at)

    refused = committed_meanwhile(monkeypatch, talking.journal, received("chat-1"), facts_told)
    answer = await answer_of(talking, made, runs=2)
    assert refused == [received("chat-1")]
    return answer


async def nothing_staged(talking) -> bool:
    """No choice awaits, and no selection, no rejection and no change was published."""
    rejections, changes = talking.broker.of_type(REJECTION), talking.broker.of_type(CHANGE)
    nothing = selections(talking) == [] and rejections == [] and changes == []
    return await pending(talking) is None and nothing


def refused_by(tool: str, *told_after: str) -> dict:
    """The answer of the tool's call refused, naming the references told after the messages."""
    _, _, fields = CALLS[tool]
    return {"cause": "told_after_messages", **fields, "told_after": list(told_after)}


@pytest.mark.parametrize("tool", CALLS)
async def test_a_call_binding_a_list_of_a_trip_with_a_proposal_told_after_the_message_is_refused(
    talking, trips, monkeypatch, tool
):
    """Proposal 2 of the trip, its latest, is told while the turn runs: the message named
    proposal 1, or a suggestion of the latest proposal, and chose from none of the trip's
    options and suggestions."""
    trips.add(ANNA, TRIP_ID, a_trip())
    made, _, _ = CALLS[tool]

    answer = await told_meanwhile(talking, monkeypatch, made, proposal_told(TRIP_ID, 2))

    assert answer == refused_by(tool, SECOND)
    assert await nothing_staged(talking)


@pytest.mark.parametrize("tool", PROPOSAL_TOOLS)
async def test_a_call_naming_a_proposal_itself_told_after_the_message_is_refused(
    talking, trips, monkeypatch, tool
):
    """The proposal named is the one told after the message: the reference is no word of the
    customer's message, which was written before it."""
    trips.add(ANNA, TRIP_ID, a_trip())
    made, _, _ = CALLS[tool]
    made = {**made, "arguments": {**made["arguments"], "proposal_reference": SECOND}}

    answer = await told_meanwhile(talking, monkeypatch, made, proposal_told(TRIP_ID, 2))

    assert (answer["cause"], answer["proposal"], answer["told_after"]) == (
        "told_after_messages",
        SECOND,
        [SECOND],
    )
    assert await nothing_staged(talking)


async def test_a_suggestion_of_an_open_question_told_after_the_message_is_refused(
    talking, trips, monkeypatch
):
    """The question holding the list bound is named by its trip's reference, as its record
    names it."""
    trips.add(ANNA, TRIP_ID, a_trip_asked())
    made, _, _ = CALLS["take_suggestion"]

    answer = await told_meanwhile(talking, monkeypatch, made, question_told())

    assert answer == refused_by("take_suggestion", REFERENCE)
    assert await nothing_staged(talking)


async def test_a_suggestion_of_an_open_question_told_before_the_message_is_taken(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip_asked())
    await told(talking, proposal_told(TRIP_ID, 1))
    await told(talking, question_told())
    made, accepted, _ = CALLS["take_suggestion"]

    answer = await answer_of(talking, made)

    assert accepted(answer), answer


@pytest.mark.parametrize("tool", CALLS)
async def test_a_call_is_accepted_where_every_list_was_told_before_the_message(
    talking, trips, tool
):
    trips.add(ANNA, TRIP_ID, a_trip())
    await told(talking, proposal_told(TRIP_ID, 1))
    await told(talking, proposal_told(TRIP_ID, 2))
    made, accepted, _ = CALLS[tool]

    answer = await answer_of(talking, made)

    assert accepted(answer), answer


@pytest.mark.parametrize("tool", CALLS)
async def test_a_call_is_accepted_where_a_proposal_was_told_between_two_messages_answered(
    talking, trips, tool
):
    """Two messages answered by one turn, proposal 2 told between them: the newest message was
    written after it, so the messages answered may bind it."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await told(talking, proposal_told(TRIP_ID, 1))
    earlier = await said_earlier(talking)
    await told(talking, proposal_told(TRIP_ID, 2))
    made, accepted, _ = CALLS[tool]

    answer = await answer_of(talking, made)

    assert accepted(answer), answer
    assert talking.messages(ANNA)[-1]["answers"] == [earlier, earlier + 2]


@pytest.mark.parametrize("tool", CALLS)
async def test_a_proposal_of_another_trip_told_after_the_message_refuses_nothing(
    talking, trips, monkeypatch, tool
):
    trips.add(ANNA, TRIP_ID, a_trip())
    trips.add(ANNA, OTHER, a_trip(OTHER))
    await told(talking, proposal_told(TRIP_ID, 1))
    await told(talking, proposal_told(TRIP_ID, 2))
    made, accepted, _ = CALLS[tool]

    answer = await told_meanwhile(talking, monkeypatch, made, proposal_told(OTHER, 2))

    assert accepted(answer), answer


@pytest.mark.parametrize("tool", CALLS)
async def test_a_proposal_stored_after_the_message_refuses_whatever_its_time(
    talking, trips, monkeypatch, tool
):
    """The record's time an hour before the message's: a message stored before the record was
    written before it, whatever the two clocks read."""
    trips.add(ANNA, TRIP_ID, a_trip())
    made, _, _ = CALLS[tool]
    earlier = talking.clock.now() - timedelta(hours=1)

    answer = await told_meanwhile(talking, monkeypatch, made, proposal_told(TRIP_ID, 2), at=earlier)

    assert answer == refused_by(tool, SECOND)
    assert await nothing_staged(talking)


@pytest.mark.parametrize("tool", CALLS)
async def test_a_proposal_saved_after_the_message_was_sent_refuses_though_stored_before_it(
    talking, trips, tool
):
    """The record stored before the message, its time an hour after the message's: the message
    was sent before the record was saved, so it was written before the customer could see the
    proposal, as the confirmation reads a "yes". An earlier message, answered already, opens
    the turn's window before the records."""
    trips.add(ANNA, TRIP_ID, a_trip())
    await talking.answered_up_to(ANNA, await said_earlier(talking))
    sent = talking.clock.now()
    await told(talking, proposal_told(TRIP_ID, 1), at=sent - timedelta(hours=1))
    await told(talking, proposal_told(TRIP_ID, 2), at=sent + timedelta(hours=1))
    made, _, _ = CALLS[tool]

    answer = await answer_of(talking, made, at=sent)

    assert answer == refused_by(tool, SECOND)
    assert await nothing_staged(talking)


# --- the one rule, and the lists told read from the records' fields

SAVED = datetime(2027, 2, 1, 9, 30, tzinfo=UTC)


@pytest.mark.parametrize(
    "seq,at,after",
    [
        (5, SAVED + timedelta(seconds=1), True),  # stored after, sent after it was saved
        (5, SAVED, False),  # stored after, sent as it was saved
        (5, SAVED - timedelta(seconds=1), False),  # stored after, sent before it was saved
        (3, SAVED + timedelta(hours=1), False),  # stored before, whatever its time
        (3, SAVED - timedelta(hours=1), False),
    ],
)
def test_a_message_was_written_after_a_record_stored_before_it_and_saved_before_it_was_sent(
    seq, at, after
):
    record = history.Logged(seq=4, at=SAVED)

    assert history.written_after(history.Logged(seq=seq, at=at), record) is after


def a_row(seq: int, **fields) -> dict:
    return {
        "seq": seq,
        "created_at": iso(SAVED + timedelta(seconds=seq)),
        "kind": "record",
        "record_type": "fact_received",
        **fields,
    }


PROPOSAL_READY = {"event_type": "booking.ProposalReady", "desk": "booking_desk"}
QUESTION = {"event_type": "booking.ClarificationRequested", "desk": "booking_desk"}


def test_the_lists_told_are_read_from_the_records_of_a_proposal_or_a_question_by_their_fields():
    """A record of another fact naming a proposal, and the customer's words naming one, tell no
    list: the record's type is read from its field, and its trip and proposal from their own."""
    rows = [
        {"seq": 1, "kind": "customer", "content": f"About {FIRST}."},
        a_row(2, **PROPOSAL_READY, trip_id=TRIP_ID, proposal=1, reference=FIRST),
        a_row(3, event_type="booking.ItineraryApproved", trip_id=TRIP_ID, proposal=1),
        a_row(4, **PROPOSAL_READY, trip_id=OTHER, proposal=3),
        a_row(5, **QUESTION, trip_id=TRIP_ID, reference=REFERENCE),
    ]

    assert history.told_in(rows) == [
        history.Told(history.Logged(2, SAVED + timedelta(seconds=2)), TRIP_ID, 1),
        history.Told(history.Logged(4, SAVED + timedelta(seconds=4)), OTHER, 3),
        history.Told(history.Logged(5, SAVED + timedelta(seconds=5)), TRIP_ID, None),
    ]
    assert PROPOSAL_READY["event_type"] == binding_of(ProposalReady).type
    assert QUESTION["event_type"] == binding_of(ClarificationRequested).type
    assert history.Told(history.Logged(2, SAVED), TRIP_ID, 1).reference == FIRST
    assert history.Told(history.Logged(5, SAVED), TRIP_ID, None).reference == trip_reference(
        TRIP_ID
    )


@pytest.mark.parametrize(
    "row",
    [
        a_row(2, **PROPOSAL_READY, reference=FIRST),
        a_row(2, **PROPOSAL_READY, trip_id=TRIP_ID, reference=REFERENCE),
        a_row(2, **QUESTION, reference=REFERENCE),
    ],
    ids=["a proposal naming no trip", "a proposal naming no number", "a question naming no trip"],
)
def test_a_record_of_a_list_told_naming_no_trip_or_no_proposal_raises(row):
    """A miss is loud: a record of `booking.ProposalReady` or `booking.ClarificationRequested`
    with no trip, or a proposal's with no number, as a build before the fields stored it, would
    tell no list, read as none told."""
    with pytest.raises(ValueError, match="row 2"):
        history.told_in([row])
