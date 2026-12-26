"""The fields of a request sent (design 06, `FrontDesk` Tool Contracts, Records, and the Fields
of a Request Sent): a request passed on by a staging tool adds no line of code's to the model's
words; the turn's `agent` entry holds the model's words as received, and one `sent` item for each
request staged by a staging tool of the turn, in the order of the calls, each naming the desk,
the request, the trip or proposal reference, and the published event's type and id. A new trip
and a change are followed by the record of what was sent, after the `agent` entry
(`test_shown.py`). The selection's request has its record and no item. A turn staging nothing
holds an empty `sent`.

A staging tool answers in fields (design 06, What a staging tool answers): the desk, the
request, the reference, the request's typed content, what this call staged, each part not sent,
and what the desk answers with; never the call's reason or the customer's words about wishes,
and its request and reference are those of the `sent` item written for the same request.

No code reads the model's words: words saying that something was passed on are sent as
written, after one model request, whatever the turn staged, and beside no marker.
"""

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict

import pytest
import scripted
from conftest import ANNA
from facts import TRIP_ID, items, moved, option, suggestion, the_picks
from front_desk import agent, history, sentences
from scripted import call
from trips_read import REFERENCE, budget, limit, proposal, trip_read

SENT = "customer.ChatFrontDeskSent"
WORDS = "The answer comes in a later message."  # the model's words of every turn here
FIRST = f"{REFERENCE}-1"
SUGGESTED = suggestion("Stay 3 a day later", "Item 3 a day later.", moved(1, 3))


def a_trip(**read) -> dict:
    """Anna's trip, its first proposal holding one option and one suggestion."""
    choices = proposal(1, [option(1, the_picks())], suggestions=[SUGGESTED])
    return trip_read(proposals=[choices], **read)


async def entry_of(talking, said: str, *calls: dict, id: str = "chat-1") -> dict:
    """One message of Anna's: the scripted model calls the tools given in one response, then
    answers with `WORDS`. Returns the turn's `agent` entry, checked to be the last row stored but
    the records of what was sent after it, and announced by its own event."""
    rules = [scripted.answers(*calls, last_contains=[said])] if calls else []
    scripted.script(*rules, scripted.says(WORDS, times=None))
    await talking.say(ANNA, said, id)
    await talking.settled()
    assert talking.broker.failed == [] and talking.broker.unprocessable == []
    rows = talking.messages(ANNA)
    at = max(place for place, row in enumerate(rows) if row["kind"] == "agent")
    entry = rows[at]
    assert {row.get("record_type") for row in rows[at + 1 :]} <= {"request_sent"}
    (sent,) = [each for each in talking.broker.of_type(SENT) if each.data["seq"] == entry["seq"]]
    assert sent.data == {"customer_id": ANNA, "seq": entry["seq"], "text": entry["content"],
                         "kind": "agent"}  # fmt: skip
    return entry


SUPPORT = call("request_support", summary="A refund", details="The stay was cancelled.")
TRIP_SUPPORT = call(
    "request_support", summary="A refund", details="Cancelled.", trip_reference=REFERENCE
)
IDEAS = call("request_inspiration", origin="Boston", preferences="Sun.", budget_usd=3000)
NEW_TRIP = call(
    "request_trip",
    budgets=[],
    parties=[{"name": "Anna", "adults": 1, "children": []}],
    stays=[
        {"parties": ["Anna"], "city": "LIS", "check_in": "2027-03-10", "check_out": "2027-03-14",
         "rooms": 1}
    ],  # fmt: skip
)
REJECTION = call("reject_proposal", proposal_reference=FIRST, reason="Too early.")


def change(reason: str, *operations: dict) -> dict:
    return call(
        "change_trip",
        trip_reference=REFERENCE,
        reason=reason,
        operations=list(operations),
        written_by=None,
    )


QUIET = {"add": {"wish": "A quiet room."}}
CHANGE = change("Quiet.", QUIET)
TAKEN = call("take_suggestion", trip_reference=REFERENCE, suggestion=1)

# Each staging tool: its call, the event type published, and the item's fields.
EACH_KIND = [
    (SUPPORT, "support.SupportRequested", ("support_desk", "help", None)),
    (TRIP_SUPPORT, "support.SupportRequested", ("support_desk", "help", REFERENCE)),
    (IDEAS, "destination.InspirationRequested", ("destination_desk", "ideas", None)),
    (NEW_TRIP, "booking.TripRequested", ("booking_desk", "new_trip", None)),
    (
        REJECTION,
        "booking.ProposalRejectionRequested",
        ("booking_desk", "proposal_rejection", FIRST),
    ),  # fmt: skip
    (CHANGE, "booking.TripChangeRequested", ("booking_desk", "trip_change", REFERENCE)),
    (TAKEN, "booking.TripChangeRequested", ("booking_desk", "suggestion_taken", REFERENCE)),
]
IDS = ["support", "support of a trip", "ideas", "new trip", "rejection", "change", "taken"]


@pytest.mark.parametrize("staging, event_type, fields", EACH_KIND, ids=IDS)
async def test_each_request_staged_by_a_tool_has_one_sent_item_naming_its_published_event(
    talking, trips, staging, event_type, fields
):
    trips.add(ANNA, TRIP_ID, a_trip())

    entry = await entry_of(talking, "Please see to it.", staging)

    (published,) = talking.broker.of_type(event_type)
    assert entry["content"] == WORDS
    assert entry["sent"] == [
        {
            "desk": fields[0],
            "request": fields[1],
            "reference": fields[2],
            "event_type": published.type,
            "event_id": published.id,
        }
    ]
    recorded = ["record"] if fields[1] in ("new_trip", "trip_change") else []
    assert [row["kind"] for row in talking.messages(ANNA)] == ["customer", "run", "agent",
                                                               *recorded]  # fmt: skip


class Answered(BaseModel):
    """The fields of a staging tool's answer, and no other."""

    model_config = ConfigDict(extra="forbid")

    sent_to: Literal["booking_desk", "destination_desk", "support_desk"]
    request: Literal[
        "new_trip", "trip_change", "suggestion_taken", "proposal_rejection", "ideas", "help"
    ]
    reference: str | None
    content: dict
    staged: Literal["new", "replaced", "nothing"]
    not_sent: list[dict]
    next: Literal[
        "trip_opened_or_refused", "options_question_or_refusal", "ideas", "support_answer"
    ]


def answers_of(talking) -> list:
    """The answers stored with the turns' calls, in order."""
    runs = [row for row in talking.messages(ANNA) if row["kind"] == "run"]
    return [each["answer"] for made in runs for step in made["steps"] for each in step["calls"]]


@pytest.mark.parametrize("staging, event_type, fields", EACH_KIND, ids=IDS)
async def test_each_staging_tool_answers_in_the_fields_of_its_request_sent(
    talking, trips, staging, event_type, fields
):
    trips.add(ANNA, TRIP_ID, a_trip())

    entry = await entry_of(talking, "Please see to it.", staging)

    (answer,) = answers_of(talking)
    shown = Answered.model_validate(answer)
    (item,) = entry["sent"]
    assert (shown.sent_to, shown.request, shown.reference) == (
        item["desk"],
        item["request"],
        item["reference"],
    )
    assert (shown.staged, shown.not_sent) == ("new", [])
    assert all(not isinstance(value, str) or len(value.split()) < 4 for value in answer.values())


SENTINEL = "Zebracorn-77"  # a word written by no code of the Front Desk
WITH_SENTINELS = [
    call("request_support", summary=f"A {SENTINEL} refund", details=f"The {SENTINEL} stay."),
    call("request_inspiration", origin="BOS", preferences=f"{SENTINEL} sun.", budget_usd=3000),
    call(
        "request_trip",
        budgets=[],
        parties=[{"name": "Anna", "adults": 1, "children": []}],
        stays=[
            {
                "parties": ["Anna"],
                "city": "LIS",
                "check_in": "2027-03-10",
                "check_out": "2027-03-14",
                "rooms": 1,
            }
        ],  # fmt: skip
        wishes=f"A {SENTINEL} view.",
    ),
    call("reject_proposal", proposal_reference=FIRST, reason=f"{SENTINEL} too early."),
    change(f"{SENTINEL} why.", {"add": {"wish": f"A {SENTINEL} room."}}),
    call("take_suggestion", trip_reference=REFERENCE, suggestion=1),
]


@pytest.mark.parametrize("staging", WITH_SENTINELS, ids=lambda made: made["name"])
async def test_no_answer_holds_the_calls_reason_or_the_customers_words(talking, trips, staging):
    """A sentinel put in a call's reason, its words about wishes, a summary or a preference
    appears in no field of the answer; a suggestion's label neither."""
    trips.add(ANNA, TRIP_ID, a_trip())

    await entry_of(talking, "Please see to it.", staging)

    (answer,) = answers_of(talking)
    Answered.model_validate(answer)
    stored = json.dumps(answer)
    assert SENTINEL not in stored
    assert SUGGESTED.label not in stored
    if staging["name"] == "request_trip":
        assert answer["content"]["wishes_attached"] is True
    if staging["name"] == "change_trip":
        assert answer["content"]["wishes_added"] is True


async def test_a_later_change_replaces_the_first_and_a_call_after_a_suggestion_sends_nothing(
    talking, trips
):
    """The later call states the same parts, corrected: it takes the first call's place."""
    trips.add(ANNA, TRIP_ID, a_trip())
    no_stay_3 = {"remove": {"stay": 3}}
    first_said = change("No later stay.", no_stay_3, {"add": {"wish": "Quiet."}})
    corrected = change("No later stay.", no_stay_3, QUIET)

    await entry_of(talking, "No later stay, and quiet.", first_said, corrected)
    first, second = answers_of(talking)
    assert (first["staged"], second["staged"]) == ("new", "replaced")
    assert [part["stay"] for part in second["content"]["removed"]] == [3]
    assert second["content"]["wishes_added"] is True

    await entry_of(talking, "The suggestion, and quiet.", TAKEN, CHANGE, id="chat-2")
    taken, after = answers_of(talking)[2:]
    assert (taken["staged"], after["staged"]) == ("new", "nothing")
    assert (after["request"], after["content"]) == ("suggestion_taken", taken["content"])
    assert after["not_sent"] == [{"part": "wishes"}]


async def test_a_change_after_a_rejection_sends_nothing_and_names_the_rejection(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())

    await entry_of(talking, "Not these, and quiet.", REJECTION, CHANGE)

    rejected, after = answers_of(talking)
    Answered.model_validate(after)
    assert (after["staged"], after["request"], after["reference"]) == (
        "nothing", "proposal_rejection", FIRST
    )  # fmt: skip
    assert after["not_sent"] == [{"part": "wishes"}]


async def test_a_rejection_after_a_change_sends_nothing_and_leaves_nothing_to_say_again(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, a_trip())

    await entry_of(talking, "Quiet, and not these.", CHANGE, REJECTION)

    changed, after = answers_of(talking)
    assert (after["staged"], after["request"], after["not_sent"]) == ("nothing", "trip_change", [])


async def test_two_requests_of_one_type_have_an_item_each_under_each_published_id(talking):
    """The id of each is its place among the events of its type answered by the activation."""
    other = call("request_support", summary="A complaint", details="The room was loud.")

    entry = await entry_of(talking, "A refund, and a complaint.", SUPPORT, IDEAS, other)

    published = talking.broker.of_type("support.SupportRequested")
    ideas = talking.broker.of_type("destination.InspirationRequested")
    assert [(item["request"], item["event_id"]) for item in entry["sent"]] == [
        ("help", published[0].id),
        ("ideas", ideas[0].id),
        ("help", published[1].id),
    ]


async def test_every_published_request_has_an_item_and_every_item_its_published_event(
    talking, trips
):
    """Both ways, over a turn staging a request of every desk."""
    trips.add(ANNA, TRIP_ID, a_trip())

    entry = await entry_of(talking, "Three things.", SUPPORT, IDEAS, CHANGE)

    (received,) = talking.broker.of_type("customer.MessageReceived")
    requests = [e for e in talking.answered(received.id) if e.type != SENT]
    assert sorted((e.type, e.id) for e in requests) == sorted(
        (item["event_type"], item["event_id"]) for item in entry["sent"]
    )


async def test_a_turn_staging_nothing_holds_an_empty_sent(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())

    entry = await entry_of(talking, "How is my trip?", call("get_trip", trip_reference=REFERENCE))

    assert (entry["content"], entry["sent"]) == (WORDS, [])


async def test_a_turn_with_no_call_holds_an_empty_sent(talking):
    entry = await entry_of(talking, "Hello.")

    assert (entry["content"], entry["sent"]) == (WORDS, [])


async def test_a_turn_whose_call_is_refused_holds_no_item_for_it(talking):
    """A tool's error stages nothing, so no item marks it."""
    wrong = call("request_inspiration", preferences="Sun.", budget_usd=3000)

    entry = await entry_of(talking, "Some ideas, please.", wrong)

    assert entry["sent"] == []
    assert talking.broker.of_type("destination.InspirationRequested") == []


async def test_a_second_call_not_sent_leaves_one_item(talking, trips):
    """A change after a suggestion taken stages nothing: one request, one item."""
    trips.add(ANNA, TRIP_ID, a_trip())

    entry = await entry_of(talking, "The later stay, and quiet.", TAKEN, CHANGE)

    (published,) = talking.broker.of_type("booking.TripChangeRequested")
    assert [(item["request"], item["event_id"]) for item in entry["sent"]] == [
        ("suggestion_taken", published.id)
    ]


async def test_a_change_of_an_approved_trip_has_its_item_and_its_record_says_it_reopens(
    talking, trips
):
    in_force = [budget(items(2), at_most=limit(900))]
    trips.add(ANNA, TRIP_ID, a_trip(status="approved", budgets=in_force))
    removed = change("No first stay.", {"remove": {"stay": 2}}, {"remove": {"items_budget": [2]}})

    entry = await entry_of(talking, "Drop the first stay.", removed)

    assert entry["content"] == WORDS
    assert [item["request"] for item in entry["sent"]] == ["trip_change"]
    (answer,) = answers_of(talking)
    content = answer["content"]
    assert content["reopens_approved_trip"] is True
    stay_2, its_budget = content["removed"]
    assert (stay_2["stay"], its_budget["items_budget"]) == (2, [2])
    record = talking.messages(ANNA)[-1]
    assert record["record_type"] == "request_sent"
    assert sentences.ALL["shown.reopens"].of().text in record["content"].split("\n")


async def test_the_selections_request_has_its_record_and_no_item(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())
    restating = call("propose_selection", proposal_reference=FIRST, rank=1)
    await entry_of(talking, f"Option 1 of {FIRST}.", restating)

    entry = await entry_of(talking, "Yes, and a refund.", call("confirm_selection"), SUPPORT,
                           id="chat-2")  # fmt: skip

    (selected,) = talking.broker.of_type("booking.OptionSelectionRequested")
    assert [item["request"] for item in entry["sent"]] == ["help"]
    (record,) = [m for m in talking.messages(ANNA) if m.get("record_type") == "choice_sent"]
    assert record["event_id"] == selected.id


async def test_a_restating_turn_marks_its_requests_on_the_entry_after_the_record(talking, trips):
    trips.add(ANNA, TRIP_ID, a_trip())
    restating = call("propose_selection", proposal_reference=FIRST, rank=1)

    entry = await entry_of(talking, "Ask support, and option 1.", SUPPORT, restating)

    record, made = talking.messages(ANNA)[-3:-1]
    assert (record["record_type"], made["kind"]) == ("choice_awaiting", "run")
    assert record["content"].startswith(
        f"Please confirm your choice: option 1 of proposal {FIRST}."
    )
    assert (entry["content"], [item["request"] for item in entry["sent"]]) == (WORDS, ["help"])


def test_earlier_messages_tell_each_entry_by_its_kind_and_its_author():
    """`read_earlier_messages` returns a record from the agency's system and the model's words
    from the front desk with the fields of each request sent, each with its kind and its channel."""
    at = "2027-02-01T09:00:00Z"
    item = {
        "desk": "support_desk",
        "request": "help",
        "reference": None,
        "event_type": "support.SupportRequested",
        "event_id": "e-1",
    }
    customer = {
        "seq": 1,
        "created_at": at,
        "channel": "chat",
        "direction": "inbound",
        "content": "A refund.",
        "kind": "customer",
    }
    words = {
        "seq": 2,
        "created_at": at,
        "channel": "chat",
        "direction": "outbound",
        "content": WORDS,
        "kind": "agent",
        "sent": [item],
    }
    record = {
        "seq": 3,
        "created_at": at,
        "channel": "sms",
        "direction": "outbound",
        "content": "Proposal ready.",
        "kind": "record",
        "record_type": "fact_received",
    }
    asked = {
        "seq": 4,
        "created_at": at,
        "channel": "sms",
        "direction": "inbound",
        "content": "And now?",
        "kind": "customer",
    }

    read = [
        entry for message in (customer, words, record, asked) for entry in [history.entry(message)]
    ]

    assert read == [
        {
            "seq": 1,
            "kind": "customer",
            "from": "customer",
            "channel": "chat",
            "at": at,
            "text": "A refund.",
        },
        {
            "seq": 2,
            "kind": "agent",
            "from": "front desk",
            "channel": "chat",
            "at": at,
            "text": WORDS,
            "sent": [{"desk": "support_desk", "request": "help", "reference": None}],
        },  # fmt: skip
        {
            "seq": 3,
            "kind": "record",
            "from": "agency's system",
            "channel": "sms",
            "at": at,
            "text": "Proposal ready.",
        },  # fmt: skip
        {
            "seq": 4,
            "kind": "customer",
            "from": "customer",
            "channel": "sms",
            "at": at,
            "text": "And now?",
        },
    ]


# --- no code reads the model's words

SAYING = [
    "I have opened a support ticket for you.",
    "Your new trip has been booked and your hotel is reserved.",
    "I've passed your rejection of proposal 79K4LU-1 on to the booking desk.",
    'Passed on to the support desk: your request for help ("A refund").',
]


@pytest.mark.parametrize("words", SAYING)
async def test_words_saying_something_was_passed_on_are_sent_as_written_beside_no_item(
    talking, words
):
    scripted.script(scripted.says(words))
    await talking.say(ANNA, "Can I get a refund?", "chat-1")
    await talking.settled()

    assert len(scripted.requests()) == 1
    (sent,) = talking.broker.of_type(SENT)
    assert (sent.data["text"], sent.data["kind"]) == (words, "agent")
    entry = talking.messages(ANNA)[-1]
    assert (entry["content"], entry["sent"]) == (words, [])
    assert talking.broker.of_type("support.SupportRequested") == []


def test_the_agent_holds_no_output_validator():
    assert not hasattr(agent, "grounded") and not hasattr(agent, "unbacked")
    assert agent.front_desk._output_validators == []


def test_the_turn_writes_no_line_for_a_request():
    """Code's lines for requests are gone: no function of the turn writes one."""
    from front_desk import turns

    for gone in ("passed_on", "line_part", "notes", "told_with"):
        assert not hasattr(turns, gone), gone
