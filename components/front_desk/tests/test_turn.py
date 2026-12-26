"""The model turn, on in-memory ports with the scripted model (design 06, the Front Desk):

- a stored message is answered by one turn: the reply is stored with the next `seq` and the
  time read when it is staged, and published as `ChatFrontDeskSent` before the requests staged
  by the turn;
- what the turn is given beside the messages: the day of its own message, the customer's full
  name, and the channel of its own message with that channel's form;
- the messages answered: a turn answers every message of the customer stored before it starts
  and not yet answered, in one reply, and sets the `Customer`'s answered mark to the newest in
  its commit, at the limit too; a new `Customer` starts with the mark at 0, and a `Customer` of
  an earlier build, holding none, fails at load; the activation of a
  message answered already answers `Nothing`, with no model call, no row and no event; every
  row and every event of the turn takes the activating message's correlation id, and the
  turn's closing entry names the messages answered in `answers`;
- the window: the log in order, the unanswered messages last with every fact stored between
  or after them at its place; a request opens with the customer's words;
  `read_earlier_messages` reads back 20 at a time;
- the real history: a turn's calls are stored as made in its `run` entry, in the turn's commit
  and in no other, with each answer but a read's; the next turn replays them, and the model's
  own words alone stand as its responses; a record of no call is the result of a desk's update
  or of the agency's system; a turn run again on an unchanged log sends the same first
  request, byte for byte;
- a `MessageReceived` delivered again runs no second turn, and one naming no
  stored message is an unprocessable event;
- a reply of spaces alone is never sent: the model is asked again;
- a turn at the limit of ten model requests sends nothing staged, sets no selection, ends the
  selection held in a record, and stores the record of the turn failed; tool calls with
  wrong arguments, short of the limit, end in the model's reply;
- a turn run again after its commit is refused reads a notification stored meanwhile, and the
  first run's requests are never published;
- a model call that raises fails the activation with the message still stored, and a
  fallback named answers in its place, after a call that never answers too, ended by its
  timeout;
- an answer about a trip is sent as written, after the read: no code reads the model's words
  (the fields of a request sent are tested in `test_told_by_code.py`, the records in
  `test_records.py`).
"""

import asyncio
import itertools
import json
from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace

import litellm
import pytest
import scripted
from agentic_eda import eda
from agentic_eda.broker import UnprocessableEvent
from agentic_eda.publishing import derived_id, publish_fact
from conftest import ANNA, DAVID, SOURCE, committed_meanwhile, iso
from facts import TRIP_ID, option, the_picks
from facts import trip_created as fact_of_a_trip_opened
from front_desk import agent, model, records, turns
from front_desk.customer import SEEDED, Customer, PendingSelection
from pydantic import ValidationError
from pydantic_ai.messages import ModelRequest, ModelResponse, ToolCallPart, ToolReturnPart
from scripted import call
from travel_agency.events.customer import MessageReceived
from trips_read import REFERENCE, proposal, trip_read

RECEIVED = "customer.MessageReceived"
SENT = "customer.ChatFrontDeskSent"


def conversation(record: dict) -> list[tuple[str, str]]:
    """The messages of a request after the instructions, as (role, content): a response's
    words as ("assistant", words), each of its calls as ("call", "name arguments"), and each
    result as ("result", content)."""
    shown = []
    for m in record["messages"]:
        if m["role"] == "system":
            continue
        if m["role"] == "tool":
            shown.append(("result", m["content"]))
            continue
        if m["role"] != "assistant" or m.get("content"):
            shown.append((m["role"], m.get("content")))
        for made in m.get("tool_calls") or []:
            arguments = json.dumps(json.loads(made["function"]["arguments"]))
            shown.append(("call", f"{made['function']['name']} {arguments}"))
    return shown


def fact(text: str, event: str = "ProposalReady") -> dict:
    """The fields of a record telling a fact of the booking desk, as `records.fact_received`
    sets them, its text one part of code's: a proposal is proposal 2 of Anna's trip, and any
    other fact is of her trip."""
    return {
        "kind": "record",
        "record_type": "fact_received",
        "event_type": f"booking.{event}",
        "event_id": f"event-{text}",
        "desk": "booking_desk",
        "parts": [{"text": text}],
        **records.subject(TRIP_ID, 2 if event == "ProposalReady" else None),
    }


def update(event: str = "ProposalReady") -> str:
    """The call of a booking desk's update, as a request shows it."""
    return f'booking_desk_update {{"event": "booking.{event}"}}'


SYSTEM = "agency_system_update {}"  # the call of the agency's system, as a request shows it
ONE_FAILED = records.AT_THE_LIMIT["one"]  # the record of a turn failed answering one message


def instructions(record: dict) -> str:
    (system,) = [m["content"] for m in record["messages"] if m["role"] == "system"]
    return system


def tool_answers(record: dict, opening: dict) -> list:
    return scripted.tool_answers(record, opening)  # the turn's own calls' answers


def a_call(id: str, name: str) -> dict:
    """An assistant message of one call, in the shape of a request sent."""
    return {"role": "assistant", "content": None, "tool_calls": [{"id": id, "type": "function", "function": {"name": name, "arguments": "{}"}}]}  # fmt: skip


def test_the_turns_own_answers_are_read_by_their_place_after_the_opening_whatever_their_ids():
    """The answers of a run's calls are those past the messages of the run's first request, the
    history alone; a fact of the history after the customer's message is not among them, and no
    id's form decides it. An opening not beginning the request raises."""
    said = {"role": "user", "content": "Hello"}
    later_fact = [a_call("fd_call_1", "booking_desk_update"), {"role": "tool", "tool_call_id": "fd_call_1", "content": '{"fact": 1}'}]  # fmt: skip
    opening = {"messages": [{"role": "system", "content": "x"}, said, *later_fact]}
    run = [a_call("provider_7", "get_trip"), {"role": "tool", "tool_call_id": "provider_7", "content": '{"own": 1}'}]  # fmt: skip
    record = {"messages": [*opening["messages"], *run]}

    assert scripted.tool_answers(record, opening) == [{"own": 1}]
    assert scripted.tool_answers(opening, opening) == []
    with pytest.raises(ValueError, match="opening"):
        scripted.tool_answers(record, {"messages": [said]})


async def test_a_stored_message_is_answered_by_one_turn_and_its_reply_stored_with_the_next_seq(
    talking,
):
    scripted.script(scripted.says("Lisbon is lovely in March."))
    await talking.say(ANNA, "Is Lisbon nice in March?", "chat-1")
    await talking.settled()

    asked, answered = talking.messages(ANNA)
    assert answered == {
        "customer_id": ANNA,
        "seq": 2,
        "created_at": iso(talking.clock.readings[-1]),
        "channel": "chat",
        "direction": "outbound",
        "content": "Lisbon is lovely in March.",
        "correlation_id": "chat-1",
        "kind": "agent",
        "sent": [],
        "answers": [1],
        "turn": 1,
    }
    (received,) = talking.broker.of_type(RECEIVED)
    (sent,) = talking.answered(received.id)
    assert (sent.type, sent.data) == (
        SENT,
        {"customer_id": ANNA, "seq": 2, "text": "Lisbon is lovely in March.", "kind": "agent"},
    )
    assert sent.id == derived_id(SOURCE, received.id, SENT, 0)
    (request,) = scripted.requests()
    assert conversation(request) == [("user", "Is Lisbon nice in March?")]
    assert talking.broker.failed == [] and talking.broker.unprocessable == []


async def test_the_reply_is_published_before_the_requests_staged_by_the_turn(talking):
    scripted.script(
        scripted.answers(
            call("request_support", summary="A refund", details="The stay was cancelled."),
            last_contains=["refund"],
        ),
        scripted.says("I have passed it to support, who answer in a later message."),
    )
    await talking.say(ANNA, "I want a refund for the cancelled stay.", "chat-1")
    await talking.settled()

    (received,) = talking.broker.of_type(RECEIVED)
    assert [event.type for event in talking.answered(received.id)] == [
        SENT,
        "support.SupportRequested",
    ]
    assert all(e.correlationid == "chat-1" for e in talking.answered(received.id))


# --- what a turn is given


async def test_the_first_request_holds_the_day_of_the_turns_own_message_and_the_customers_name(
    talking,
):
    """The message is written at 23:30 on 1 March, five hours behind UTC: its day in UTC is
    Tuesday 2 March 2027, while the tests' clock reads 1 February 2027."""
    scripted.script(scripted.says("Noted."))
    written = datetime(2027, 3, 1, 23, 30, tzinfo=timezone(timedelta(hours=-5)))
    await talking.say(DAVID, "A trip for me, please.", "chat-1", at=written)
    await talking.settled()

    (request,) = scripted.requests()
    assert "Today is Tuesday, 2 March 2027." in instructions(request)
    assert "The customer is David Chen." in instructions(request)
    assert turns.now().date() != written.astimezone(UTC).date()


async def test_the_day_is_the_turns_own_message_and_not_a_later_one_told_the_next_day(talking):
    """The customer writes at 23:59 UTC on Monday 1 March 2027; a proposal is told at 00:01 on
    2 March, before the turn runs."""
    scripted.script(scripted.says("Noted."))
    await waiting(
        talking, ("Proposal X-3 is ready.", "2027-03-02T00:01:00Z"), at="2027-03-01T23:59:00Z"
    )

    (request,) = scripted.requests()
    assert "Today is Monday, 1 March 2027." in instructions(request)


async def test_the_day_is_written_in_the_year_of_the_message(talking):
    scripted.script(scripted.says("Noted."))
    await talking.say(ANNA, "Hello.", "chat-1", at=datetime(2028, 1, 5, 8, 0, tzinfo=UTC))
    await talking.settled()

    (request,) = scripted.requests()
    assert "Today is Wednesday, 5 January 2028." in instructions(request)


async def test_the_values_of_a_turn_stand_in_the_last_lines_of_the_instructions(talking):
    """A message written in the chat on Tuesday 2 March 2027, in UTC: the chat's form has no
    limit, and adds nothing after them."""
    scripted.script(scripted.says("Noted."))
    await talking.say(ANNA, "Hello.", "chat-1", at=datetime(2027, 3, 2, 8, 0, tzinfo=UTC))
    await talking.settled()

    (request,) = scripted.requests()
    assert (
        instructions(request)
        .rstrip()
        .endswith(
            "Today is Tuesday, 2 March 2027.\nThe customer is Anna Morales.\n"
            "The channel of your reply is chat."
        )
    )


# --- the window


async def test_two_messages_stored_before_the_first_is_handled_get_one_turn_answering_both(
    talking,
):
    """The first message's activation answers both, in one reply; the second's answers
    `Nothing`: no model call, no row, no event."""
    scripted.script(
        scripted.says("Both answered.", contains=["First question.", "Second question."])
    )
    await talking.say(ANNA, "First question.", "chat-1")
    await talking.say(ANNA, "Second question.", "chat-2")
    await talking.settled()

    (request,) = scripted.requests()
    assert conversation(request) == [("user", "First question."), ("user", "Second question.")]
    assert [(m["seq"], m["content"]) for m in talking.messages(ANNA)] == [
        (1, "First question."),
        (2, "Second question."),
        (3, "Both answered."),
    ]
    reply = talking.messages(ANNA)[2]
    assert (reply["correlation_id"], reply["answers"]) == ("chat-1", [1, 2])
    (sent,) = talking.broker.of_type(SENT)
    assert (sent.data["seq"], sent.correlationid) == (3, "chat-1")
    second = talking.broker.of_type(RECEIVED)[1]
    assert talking.answered(second.id) == []  # `Nothing`: no event
    (customer, _) = await talking.customer(ANNA)
    assert customer["answered_seq"] == 2
    assert talking.broker.failed == []


async def test_the_activation_of_a_message_answered_already_answers_nothing(talking):
    scripted.script(scripted.says("Hello."))
    await talking.say(ANNA, "Hi.", "chat-1")
    await talking.settled()
    received = MessageReceived(customer_id=ANNA, seq=1, channel="chat")
    attributes = {"time": iso(talking.clock.now()), "correlationid": "chat-1"}
    await publish_fact(talking.broker, SOURCE, received, attributes, id="received-again")
    await talking.settled()

    assert len(scripted.requests()) == 1 and scripted.unanswered() == []  # no model call
    assert talking.answered("received-again") == []  # `Nothing`: no event
    assert talking.broker.failed == []
    assert len(talking.messages(ANNA)) == 2 and len(talking.broker.of_type(SENT)) == 1


async def test_a_new_customer_starts_with_no_message_answered(talking):
    (customer, _) = await talking.customer(ANNA)
    assert customer["answered_seq"] == 0


async def test_a_customer_of_an_earlier_build_with_no_answered_mark_fails_at_load(talking):
    """`answered_seq` has no default: a `Customer` stored by an earlier build, holding no mark,
    fails the first activation loading it, the one storing the message, with no model call and
    no row, and the error names the field. An earlier volume is started anew."""
    customers = talking.journal.state_store
    customer, version = await customers.load(ANNA)
    del customer["answered_seq"]
    await customers.commit(ANNA, customer, version, "an-earlier-build")
    await talking.say(ANNA, "Hello.", "chat-1")
    await talking.settled()

    ((failed, error),) = talking.broker.failed
    assert failed.type == "customer.ChatCustomerSent"  # the activation storing the message
    assert "answered_seq" in str(error) and talking.broker.unprocessable == []
    assert scripted.requests() == [] and talking.messages(ANNA) == []
    with pytest.raises(ValidationError, match="answered_seq"):
        eda.read_tolerantly(Customer, customer)  # as the activator loads it


def test_a_customer_built_with_a_name_it_does_not_declare_is_refused_by_that_name():
    """A `Customer` is built strictly, so a value under a removed name fails where the
    `Customer` is built, by keyword and from a dictionary alike, and is never dropped."""
    seeded = SEEDED[0].model_dump()
    builds = (lambda: Customer(**seeded, nickname="Ann"), lambda: Customer.model_validate({**seeded, "nickname": "Ann"}))  # fmt: skip
    for build in builds:
        with pytest.raises(ValidationError) as refused:
            build()
        (error,) = refused.value.errors()
        assert (error["type"], error["loc"]) == ("extra_forbidden", ("nickname",))


async def test_a_customer_of_a_later_build_holding_a_field_unknown_here_is_loaded(talking):
    """The library loads a stored `Customer` tolerantly: a field written by a later build is
    ignored, and the `Customer` is written back without it."""
    scripted.script(scripted.says("Lisbon is lovely in March."))
    customers = talking.journal.state_store
    customer, version = await customers.load(ANNA)
    await customers.commit(ANNA, {**customer, "nickname": "Ann"}, version, "a-later-build")
    await talking.say(ANNA, "Is Lisbon nice in March?", "chat-1")
    await talking.settled()

    assert talking.broker.failed == [] and talking.broker.unprocessable == []
    assert len(talking.messages(ANNA)) == 2
    assert "nickname" not in (await customers.load(ANNA))[0]


async def test_every_row_and_event_of_a_turn_over_two_messages_takes_the_activating_ones_id(
    talking, trips
):
    """A turn answering two messages, staging a record of a choice, its calls, its words and a
    request: every row it stores and every event it publishes carries the correlation id of
    the first message, whose activation ran the turn; the messages answered are named by the
    closing entry's `answers`."""
    trips.add(ANNA, TRIP_ID, trip_read(proposals=[proposal(2, [option(1, the_picks())])]))
    scripted.script(
        scripted.answers(
            call("propose_selection", proposal_reference=f"{REFERENCE}-2", rank=1),
            call("request_inspiration", origin="BOS", preferences="Sun.", budget_usd=3000),
            contains=["Option 1, please.", "And some ideas."],
        ),
        scripted.says("Both noted.", times=None),
    )
    await talking.say(ANNA, "Option 1, please.", "chat-1")
    await talking.say(ANNA, "And some ideas.", "chat-2")
    await talking.settled()

    first, second = talking.broker.of_type(RECEIVED)
    published = talking.answered(first.id)
    assert {event.type for event in published} == {SENT, "destination.InspirationRequested"}
    assert [event.data.get("kind") for event in published if event.type == SENT] == [
        "record",
        "agent",
    ]
    assert {event.correlationid for event in published} == {"chat-1"}
    assert talking.answered(second.id) == []
    rows = talking.messages(ANNA)[2:]
    assert [(m["kind"], m.get("record_type")) for m in rows] == [
        ("record", "choice_awaiting"),
        ("run", None),
        ("agent", None),
    ]
    assert {m["correlation_id"] for m in rows} == {"chat-1"}
    assert [m.get("answers") for m in rows] == [None, None, [1, 2]]
    assert [m["turn"] for m in rows] == [1, 1, 1]  # the activating message's `seq`


async def test_where_the_older_messages_event_is_lost_the_newer_one_activates_and_names_the_turn(
    talking,
):
    """The older message is stored and its `MessageReceived` never delivered: the newer
    message's activation runs the turn answering both, and every row and every event of the
    turn takes the newer message's correlation id and its `seq`, through the activator."""
    await talking.store_message(
        ANNA,
        created_at="2027-02-01T09:00:00Z",
        channel="chat",
        direction="inbound",
        content="First question.",
        correlation_id="chat-1",
        kind="customer",
    )
    scripted.script(
        scripted.says("Both answered.", contains=["First question.", "Second question."])
    )
    await talking.say(ANNA, "Second question.", "chat-2")
    await talking.settled()

    (received,) = talking.broker.of_type(RECEIVED)
    assert (received.data["seq"], received.correlationid) == (2, "chat-2")
    (sent,) = talking.answered(received.id)
    assert (sent.type, sent.correlationid, sent.data["seq"]) == (SENT, "chat-2", 3)
    reply = talking.messages(ANNA)[2]
    assert (reply["correlation_id"], reply["answers"], reply["turn"]) == ("chat-2", [1, 2], 2)


async def test_the_rows_of_a_fact_told_name_no_turn_nor_does_the_record_of_a_choice_it_ends(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, trip_read(proposals=[proposal(2, [option(1, the_picks())])]))
    scripted.script(
        scripted.answers(call("propose_selection", proposal_reference=f"{REFERENCE}-2", rank=1)),
        scripted.says("Noted.", times=None),
    )
    await talking.say(ANNA, "Option 1, please.", "chat-1")
    await talking.settled()
    await talking.tell(fact_of_a_trip_opened(), "fact-1", correlation="chat-1")
    await talking.settled()

    assert [(m["kind"], m.get("record_type"), m.get("turn")) for m in talking.messages(ANNA)] == [
        ("customer", None, None),
        ("record", "choice_awaiting", 1),
        ("run", None, 1),
        ("agent", None, 1),
        ("record", "choice_ended", None),
        ("record", "fact_received", None),
    ]


def delivery_orders() -> list[tuple[int, tuple[bool, ...], bool]]:
    """Every order delivery can give one to four messages of Anna's: each message after the
    first either sent once the earlier ones are handled, or sent before they are, so it waits
    in a backlog; each run with turns answering in words, or every turn at the limit."""
    return [
        (count, settled, at_limit)
        for count in range(1, 5)
        for settled in itertools.product((True, False), repeat=count - 1)
        for at_limit in (False, True)
    ]


@pytest.mark.parametrize("count, settled, at_limit", delivery_orders())
async def test_over_every_delivery_order_each_message_is_answered_once_and_names_its_turn(
    talking, count, settled, at_limit
):
    """The closing entries' `answers` are disjoint and together name every message, at the
    limit too; each turn's rows name its activating message, the first it answers, as their
    turn; and the answered mark ends on the newest message."""
    if at_limit:
        scripted.script(scripted.answers(call("lookup_agency_faq", topic="fees"), times=None))
    else:
        scripted.script(scripted.says("Noted.", times=None))
    for n in range(1, count + 1):
        await talking.say(ANNA, f"Message {n}.", f"chat-{n}")
        if n == count or settled[n - 1]:
            await talking.settled()

    rows = talking.messages(ANNA)
    said = [m["seq"] for m in rows if m["kind"] == "customer"]
    closing = [m for m in rows if m.get("answers") is not None]
    assert {m["kind"] for m in closing} == ({"record"} if at_limit else {"agent"})
    assert len(closing) == 1 + sum(settled)  # a message sent before a turn joins its backlog
    answered = [seq for m in closing for seq in m["answers"]]
    assert sorted(answered) == said and len(set(answered)) == len(answered)
    for m in closing:
        of_turn = [row for row in rows if row.get("turn") == m["turn"]]
        assert m["turn"] == m["answers"][0] and of_turn[-1] is m
        assert {row["correlation_id"] for row in of_turn} == {f"chat-{said.index(m['turn']) + 1}"}
    assert [m.get("turn") for m in rows if m["kind"] == "customer"] == [None] * count
    (customer, _) = await talking.customer(ANNA)
    assert customer["answered_seq"] == said[-1]
    assert talking.broker.failed == []


STARTED = "Plan a trip to Lisbon for two."  # Anna's message starting the workflow told


async def waiting(talking, *told: tuple[str, str], at: str = "2027-02-01T09:00:00Z") -> None:
    """Anna's message starting a workflow, then her message stored at `at`, then each message
    of the Front Desk told in the first workflow, as (content, time), while the second waits;
    then the turn answering the second. A fact is told on the channel of a stored message of
    the customer starting its workflow, so a message told while the customer's waited follows
    an earlier message of the customer."""
    said = "These are too expensive, show me others."
    await talking.store_message(
        ANNA,
        created_at="2027-02-01T08:00:00Z",
        channel="chat",
        direction="inbound",
        kind="customer",
        content=STARTED,
        correlation_id="c0",
    )
    await talking.answered_up_to(ANNA, 1)  # answered by its own turn
    await talking.store_message(
        ANNA,
        created_at=at,
        channel="chat",
        direction="inbound",
        kind="customer",
        content=said,
        correlation_id="c1",
    )
    for content, told_at in told:
        await talking.store_message(
            ANNA,
            created_at=told_at,
            channel="chat",
            direction="outbound",
            content=content,
            correlation_id="c0",
            **fact(content),
        )
    received = MessageReceived(customer_id=ANNA, seq=2, channel="chat")
    attributes = {"time": told[-1][1] if told else at, "correlationid": "c1"}
    await publish_fact(talking.broker, SOURCE, received, attributes, id="r-1")
    await talking.settled()


async def test_a_fact_told_after_the_customers_message_stands_after_it_in_the_log(talking):
    """No entry is moved and none is marked: the fact told while the message waited stands
    after it, as its desk's update."""
    scripted.script(scripted.says("Which proposal do you mean?"))
    await waiting(talking, ("Proposal X-3 is ready.", "2027-02-01T09:00:05Z"))

    (request,) = scripted.requests()
    assert conversation(request) == [
        ("user", STARTED),
        ("user", "These are too expensive, show me others."),
        ("call", update()),
        ("result", "Proposal X-3 is ready."),
    ]


async def test_a_message_told_before_the_customers_is_its_desks_update_before_it(talking):
    await talking.store_message(
        ANNA,
        created_at="2027-02-01T08:58:00Z",
        channel="chat",
        direction="inbound",
        kind="customer",
        content="Hello.",
        correlation_id="c0",
    )
    await talking.answered_up_to(ANNA, 1)  # answered by its own turn
    await talking.store_message(
        ANNA,
        created_at="2027-02-01T08:59:00Z",
        channel="chat",
        direction="outbound",
        content="Proposal X-2 is ready.",
        correlation_id="c0",
        **fact("Proposal X-2 is ready."),
    )
    scripted.script(scripted.says("Noted."))
    await talking.say(ANNA, "Show me others.", "chat-1")
    await talking.settled()

    (request,) = scripted.requests()
    assert conversation(request) == [
        ("user", "Hello."),
        ("call", update()),
        ("result", "Proposal X-2 is ready."),
        ("user", "Show me others."),
    ]


async def test_a_request_opens_with_the_customers_words_after_a_run_of_front_desk_messages(
    talking,
):
    """Anna's message starting seven trips, 19 records of the Front Desk telling their facts,
    her "Thanks.", and one more told while it waited: the window, counted in her messages, opens
    on her first message, and the fact told while she waited stands after her own."""

    async def stored(direction: str, content: str, second: int) -> int:
        parts = fact(content) if direction == "outbound" else {"kind": "customer"}
        return await talking.store_message(
            ANNA,
            created_at=f"2027-02-01T08:00:{second:02d}Z",
            channel="chat",
            direction=direction,
            content=content,
            correlation_id="c0",
            **parts,
        )

    await stored("inbound", "Plan seven trips.", 0)
    await talking.answered_up_to(ANNA, 1)  # answered by its own turn
    for n in range(19):
        await stored("outbound", f"Fact {n}.", n + 1)
    own = await stored("inbound", "Thanks.", 30)
    await stored("outbound", "Proposal X-3 is ready.", 31)  # told while "Thanks." waited
    scripted.script(scripted.says("Noted.", times=None))
    received = MessageReceived(customer_id=ANNA, seq=own, channel="chat")
    attributes = {"time": "2027-02-01T08:00:32+00:00", "correlationid": "c0"}
    await publish_fact(talking.broker, SOURCE, received, attributes, id="r-21")
    await talking.settled()

    assert talking.broker.failed == []
    (request,) = scripted.requests()
    facts = [shown for n in range(19) for shown in (("call", update()), ("result", f"Fact {n}."))]
    assert conversation(request) == [
        ("user", "Plan seven trips."),
        *facts,
        ("user", "Thanks."),
        ("call", update()),
        ("result", "Proposal X-3 is ready."),
    ]


# --- code's texts apart from the model's words


def responses(record: dict) -> list[str]:
    """Every response's words in a request, as the model reads its own."""
    return [
        m["content"] for m in record["messages"] if m["role"] == "assistant" and m.get("content")
    ]


def paired(record: dict) -> bool:
    """Whether each call of a response in the request has its one result, the call's ids and
    the results' ids in the same order, the results standing just after their response."""
    messages = record["messages"]
    for n, m in enumerate(messages):
        made = [c["id"] for c in m.get("tool_calls") or []]
        if not made:
            continue
        results = [r.get("tool_call_id") for r in messages[n + 1 : n + 1 + len(made)]]
        if results != made:
            return False
    return True


SENT_ITEM = {"desk": "support_desk", "request": "help", "reference": None}


async def test_the_next_turn_replays_the_call_as_made_with_its_answer_and_the_words(
    talking,
):
    """The turn's entry holds the model's words and the request's `sent` item, its `run` entry
    the call as made, and the next turn shows the call with its arguments as given and its
    stored answer, then the model's words alone as its response."""
    scripted.script(
        scripted.answers(
            call("request_support", summary="A refund", details="The stay was cancelled."),
            last_contains=["refund"],
        ),
        scripted.says("Support answers here soon.", last_contains=['"sent_to"']),
        scripted.says("You're welcome.", last_contains=["Thanks."]),
    )
    await talking.say(ANNA, "I want a refund for the cancelled stay.", "chat-1")
    await talking.settled()
    await talking.say(ANNA, "Thanks.", "chat-2")
    await talking.settled()

    made, entry = talking.messages(ANNA)[1:3]
    assert (entry["kind"], entry["content"]) == ("agent", "Support answers here soon.")
    assert [{key: item[key] for key in SENT_ITEM} for item in entry["sent"]] == [SENT_ITEM]
    (step,) = made["steps"]
    (stored,) = step["calls"]
    last = scripted.requests()[-1]
    shown = conversation(last)
    assert shown[:2] == [
        ("user", "I want a refund for the cancelled stay."),
        ("call", 'request_support {"summary": "A refund", "details": "The stay was cancelled."}'),
    ]
    assert shown[2][0] == "result" and json.loads(shown[2][1]) == stored["answer"]
    assert stored["answer"]["sent_to"] == "support_desk"
    assert shown[3:] == [("assistant", "Support answers here soon."), ("user", "Thanks.")]
    assert responses(last) == ["Support answers here soon."]
    assert paired(last)


async def test_the_reply_at_the_limit_is_shown_as_the_agency_systems_and_never_the_models(
    talking,
):
    scripted.script(scripted.says("  ", times=10), scripted.says("Noted.", last_contains=["Hi."]))
    await talking.say(ANNA, "Hello?", "chat-1")
    await talking.settled()
    await talking.say(ANNA, "Hi.", "chat-2")
    await talking.settled()

    record = talking.messages(ANNA)[1]
    assert (record["kind"], record["record_type"]) == ("record", "turn_failed")
    assert record["content"] == ONE_FAILED
    last = scripted.requests()[-1]
    assert conversation(last) == [
        ("user", "Hello?"),
        ("call", SYSTEM),
        (
            "result",
            json.dumps({"record_type": "turn_failed", "text": ONE_FAILED}, separators=(",", ":")),
        ),
        ("user", "Hi."),
    ]
    assert responses(last) == [] and paired(last)


async def test_a_fact_told_is_shown_as_its_desks_update_and_the_turns_message_stays_last(talking):
    """A fact told before the customer's message: the window's last call is its desk's update,
    its result the fact's text, and the customer's message stands after it, the last."""
    scripted.script(scripted.says("Noted.", times=None))
    await talking.say(ANNA, "A trip to Lisbon, please.", "chat-1")
    await talking.settled()
    await talking.tell(fact_of_a_trip_opened(), "fact-1", correlation="chat-1")
    await talking.settled()
    await talking.say(ANNA, "Great, thanks.", "chat-2")
    await talking.settled()

    told = talking.messages(ANNA)[2]
    assert (told["kind"], told["record_type"]) == ("record", "fact_received")
    assert told["event_type"] == "booking.TripCreated"
    last = scripted.requests()[-1]
    assert conversation(last)[-3:] == [
        ("call", update("TripCreated")),
        ("result", told["content"]),
        ("user", "Great, thanks."),
    ]
    assert last["messages"][-1] == {"role": "user", "content": "Great, thanks."}
    assert told["content"] not in str(responses(last)) and paired(last)


async def test_with_25_messages_stored_first_one_turn_answers_them_all(talking):
    scripted.script(scripted.says("Noted.", times=None))
    for n in range(1, 26):
        await talking.say(ANNA, f"Message number {n}.", f"chat-{n}")
    await talking.settled()

    (request,) = scripted.requests()
    assert conversation(request) == [("user", f"Message number {n}.") for n in range(1, 26)]
    assert len(talking.broker.of_type(SENT)) == 1
    later = talking.broker.of_type(RECEIVED)[1:]
    assert len(later) == 24 and all(talking.answered(e.id) == [] for e in later)


async def test_with_45_messages_a_request_holds_9_and_earlier_ones_are_read_back_by_20(talking):
    for n in range(1, 45):
        await talking.store_message(
            ANNA,
            created_at=iso(talking.clock.now()),
            channel="chat",
            direction="inbound",
            kind="customer",
            content=f"Message number {n}.",
            correlation_id=f"chat-{n}",
        )
    await talking.answered_up_to(ANNA, 44)  # each answered by a turn of its own before
    scripted.script(
        scripted.answers(call("read_earlier_messages"), last_contains=["Message number 45."]),
        scripted.answers(call("read_earlier_messages"), last_contains=["Message number 30."]),
        scripted.says("Read.", last_contains=["Message number 5."]),
    )
    await talking.say(ANNA, "Message number 45.", "chat-45")
    await talking.settled()

    first, second, third = scripted.requests()
    assert [content for _, content in conversation(first)] == [
        f"Message number {n}." for n in range(37, 46)
    ]
    (earlier,) = tool_answers(second, first)
    (earliest,) = tool_answers(third, first)[1:]
    assert [m["seq"] for m in earlier] == list(range(17, 37))
    assert [m["seq"] for m in earliest] == list(range(1, 17))
    assert earliest[0] == {
        "seq": 1,
        "kind": "customer",
        "from": "customer",
        "channel": "chat",
        "at": talking.messages(ANNA)[0]["created_at"],
        "text": "Message number 1.",
    }


# --- a redelivery


async def test_a_message_received_naming_no_stored_message_is_an_unprocessable_event(talking):
    """A `MessageReceived` naming a `seq` with no stored message (a database put back from
    a backup older than the topic) fails its turn the same way on every delivery."""
    scripted.script(scripted.says("Noted.", times=None))
    received = MessageReceived(customer_id=ANNA, seq=7, channel="chat")
    attributes = {"time": "2027-02-01T09:30:00+00:00", "correlationid": "chat-0"}
    await publish_fact(talking.broker, SOURCE, received, attributes, id="received-of-nothing")
    await talking.settled()

    ((event, error),) = talking.broker.unprocessable
    assert event.id == "received-of-nothing" and type(error) is UnprocessableEvent
    assert talking.broker.failed == []
    assert scripted.requests() == []
    assert talking.messages(ANNA) == []


async def test_a_message_received_naming_a_missing_message_among_stored_ones_is_unprocessable(
    talking,
):
    scripted.script(scripted.says("Noted.", times=None))
    for seq in (1, 2):
        await talking.store_message(
            ANNA,
            created_at=f"2027-02-01T09:0{seq}:00Z",
            channel="chat",
            direction="outbound",
            content=f"Fact {seq}.",
            correlation_id="c0",
            **fact(f"Fact {seq}."),
        )
    customers = talking.journal.state_store
    customer, version = await customers.load(ANNA)
    await customers.commit(ANNA, {**customer, "message_count": 4}, version, "counted-past")
    received = MessageReceived(customer_id=ANNA, seq=3, channel="chat")
    attributes = {"time": "2027-02-01T09:30:00+00:00", "correlationid": "chat-0"}
    await publish_fact(talking.broker, SOURCE, received, attributes, id="received-of-a-gap")
    await talking.settled()

    ((event, error),) = talking.broker.unprocessable
    assert event.id == "received-of-a-gap" and type(error) is UnprocessableEvent
    assert talking.broker.failed == []
    assert scripted.requests() == []


async def test_a_stored_message_beyond_the_read_of_a_count_behind_fails_and_is_not_parked(
    talking,
):
    """The `Customer`'s count put 90 behind the messages stored, as a load taken before 90
    later messages were stored would read it: the window's read misses Anna's message 10, and
    the message is stored, so the activation fails, to be delivered again, and is not parked."""
    scripted.script(scripted.says("Noted.", times=None))
    for n in range(1, 101):
        await talking.store_message(
            ANNA,
            created_at=f"2027-02-01T09:{n // 60:02d}:{n % 60:02d}Z",
            channel="chat",
            direction="inbound",
            kind="customer",
            content=f"Message {n}.",
            correlation_id="c0",
        )
    customers = talking.journal.state_store
    customer, version = await customers.load(ANNA)
    await customers.commit(ANNA, {**customer, "message_count": 10}, version, "counted-behind")
    received = MessageReceived(customer_id=ANNA, seq=10, channel="chat")
    attributes = {"time": "2027-02-01T09:30:00+00:00", "correlationid": "c0"}
    await publish_fact(talking.broker, SOURCE, received, attributes, id="received-behind")
    await talking.settled()

    assert talking.broker.unprocessable == []
    ((failed, error),) = talking.broker.failed
    assert failed.id == "received-behind"
    assert "message 10 of customer 1 is stored" in str(error)
    assert scripted.requests() == []


async def test_a_message_received_naming_a_message_of_the_front_desk_is_unprocessable_with_why(
    talking,
):
    scripted.script(scripted.says("Noted.", times=None))
    await talking.store_message(
        ANNA,
        created_at="2027-02-01T09:00:00Z",
        channel="chat",
        direction="outbound",
        content="Fact.",
        correlation_id="c0",
        **fact("Fact."),
    )
    received = MessageReceived(customer_id=ANNA, seq=1, channel="chat")
    attributes = {"time": "2027-02-01T09:30:00+00:00", "correlationid": "c0"}
    await publish_fact(talking.broker, SOURCE, received, attributes, id="received-of-a-reply")
    await talking.settled()

    ((event, error),) = talking.broker.unprocessable
    assert event.id == "received-of-a-reply" and type(error) is UnprocessableEvent
    assert "message 1 of customer 1 is the Front Desk's" in str(error)
    assert talking.broker.failed == []
    assert scripted.requests() == []


async def test_a_message_received_delivered_again_runs_no_second_turn(talking):
    scripted.script(scripted.says("Noted.", times=None))
    await talking.say(ANNA, "Hello.", "chat-1")
    await talking.settled()
    (received,) = talking.broker.of_type(RECEIVED)
    attributes = received.model_dump(exclude={"id", "type", "source", "data"}, exclude_none=True)
    await talking.broker.publish(
        received.type,
        received.source,
        received.data,
        id=received.id,
        attributes={k: str(v) for k, v in attributes.items()},
    )
    await talking.settled()

    assert len(scripted.requests()) == 1
    assert len(talking.broker.of_type(SENT)) == 1
    assert [m["direction"] for m in talking.messages(ANNA)] == ["inbound", "outbound"]


# --- a reply of spaces alone


async def test_a_reply_of_spaces_alone_is_not_sent_and_the_model_is_asked_again(talking):
    scripted.script(scripted.says(" \n ", times=3), scripted.says("Hello, Anna.", times=None))
    await talking.say(ANNA, "Hello?", "chat-1")
    await talking.settled()

    (sent,) = talking.broker.of_type(SENT)
    assert sent.data["text"] == "Hello, Anna."
    assert len(scripted.requests()) == 4
    assert [m["content"] for m in talking.messages(ANNA)] == ["Hello?", "Hello, Anna."]


async def test_a_reply_of_spaces_alone_in_every_response_ends_at_the_limit(talking):
    scripted.script(scripted.says("  ", times=None))
    await talking.say(ANNA, "Hello?", "chat-1")
    await talking.settled()

    (sent,) = talking.broker.of_type(SENT)
    assert (sent.data["text"], sent.data["kind"]) == (ONE_FAILED, "record")
    assert len(scripted.requests()) == 10
    assert talking.broker.failed == []


# --- the limit of ten model requests

PENDING = PendingSelection(trip_id=4817, proposal=1, rank=2, restatement_seq=1)


RESTATED = f"Please confirm your choice: option 2 of proposal {REFERENCE}-1."


async def with_a_pending_selection(talking) -> None:
    """Anna's `Customer` holding a pending selection, as a restatement leaves it: the record of
    the choice awaiting stored first, and the selection naming it."""
    await talking.store_message(
        ANNA,
        created_at="2027-02-01T09:00:00Z",
        channel="chat",
        direction="outbound",
        content=RESTATED,
        correlation_id="c0",
        kind="record",
        record_type="choice_awaiting",
        reference=f"{REFERENCE}-1",
        rank=2,
        parts=[{"text": RESTATED}],
    )
    customers = talking.journal.state_store
    customer, version = await customers.load(ANNA)
    held = {**customer, "pending_selection": PENDING.model_dump()}
    await customers.commit(ANNA, held, version, "restated-1")


async def at_the_limit(talking, *calls) -> list:
    """A turn whose model calls the tools given in every response, until the limit."""
    await with_a_pending_selection(talking)
    scripted.script(scripted.answers(*calls, times=None))
    await talking.say(ANNA, "Go on.", "chat-1")
    await talking.settled()
    assert len(scripted.requests()) == 10
    (received,) = talking.broker.of_type(RECEIVED)
    return talking.answered(received.id)


async def assert_code_answered(talking, answered: list) -> None:
    """Code's two records answer the turn at the limit: the selection held before the turn
    ended, then the turn failed; and nothing of the turn's stands."""
    ending, failed = answered
    assert [sent.type for sent in answered] == [SENT, SENT]
    assert (failed.data["text"], failed.data["kind"]) == (ONE_FAILED, "record")
    rows = {m["seq"]: m for m in talking.messages(ANNA)}
    ended = rows[ending.data["seq"]]
    assert (ended["record_type"], ended["cause"], ended["awaiting_seq"]) == (
        "choice_ended",
        "later_entry",
        PENDING.restatement_seq,
    )
    record = rows[failed.data["seq"]]
    assert (record["record_type"], record["content"]) == ("turn_failed", ONE_FAILED)
    assert record["answers"] == [2]  # the record of the turn failed answers the message
    assert (ended["turn"], record["turn"]) == (2, 2)
    assert failed.data["seq"] == ending.data["seq"] + 1
    (customer, _) = await talking.customer(ANNA)
    assert customer["pending_selection"] is None
    assert customer["answered_seq"] == 2  # a turn at the limit sets the mark too
    assert talking.broker.failed == []


async def test_at_the_limit_with_nothing_staged_code_answers(talking):
    answered = await at_the_limit(talking, call("lookup_agency_faq", topic="baggage"))
    await assert_code_answered(talking, answered)


async def test_at_the_limit_with_a_request_staged_nothing_staged_leaves(talking):
    support = call("request_support", summary="A refund", details="Please.")
    answered = await at_the_limit(talking, support)
    await assert_code_answered(talking, answered)
    assert talking.broker.of_type("support.SupportRequested") == []


async def test_at_the_limit_with_a_selection_proposed_none_is_set_and_the_one_held_ends(
    talking, trips
):
    """Each of the ten responses calls `propose_selection`, naming a new option: at the limit,
    nothing set by the turn stands, no choice awaits, and the one held before the turn ends
    beside the record of the turn failed."""
    trips.add(ANNA, TRIP_ID, trip_read(proposals=[proposal(2, [option(1, the_picks())])]))
    answered = await at_the_limit(
        talking, call("propose_selection", proposal_reference=f"{REFERENCE}-2", rank=1)
    )
    assert len(trips.calls) == 10  # each of the ten responses calls it; an eleventh is not asked
    await assert_code_answered(talking, answered)


def kept_runs(monkeypatch) -> list:
    """Each run of the model as `agent.converse` returns it to the turn, in order."""
    ran: list = []
    converse = agent.converse

    async def keeping(*args):
        ran.append(await converse(*args))
        return ran[-1]

    monkeypatch.setattr(agent, "converse", keeping)
    return ran


def parts_of(new: list, kind: type, part: type) -> list:
    """The parts of one type in the messages of one type, in order."""
    return [each for message in new if isinstance(message, kind) for each in message.parts
            if isinstance(each, part)]  # fmt: skip


async def test_a_turn_at_the_limit_holds_the_usage_and_the_messages_of_its_run(
    talking, monkeypatch
):
    """At the limit the run counts each of its ten requests, and its new messages hold each
    response with its call and each call's answer; it holds no words, and the turn stores no
    `run` entry all the same."""
    ran = kept_runs(monkeypatch)
    scripted.script(scripted.answers(call("lookup_agency_faq", topic="fees"), times=None))
    await talking.say(ANNA, "Hi.", "chat-1")
    await talking.settled()

    (run,) = ran
    assert (run.at_limit, run.words, run.usage.requests) == (True, None, agent.REQUESTS)
    made = parts_of(run.new, ModelResponse, ToolCallPart)
    assert [part.tool_name for part in made] == ["lookup_agency_faq"] * agent.REQUESTS
    answers = parts_of(run.new, ModelRequest, ToolReturnPart)
    assert [part.tool_call_id for part in answers] == [part.tool_call_id for part in made]
    assert [m["kind"] for m in talking.messages(ANNA)] == ["customer", "record"]


def completion(number: int, tokens: tuple[int, int] | None) -> SimpleNamespace:
    """A completion as LiteLLM returns one, calling `lookup_agency_faq`, with the provider's
    token usage as (prompt, completion) tokens, or none."""
    made = SimpleNamespace(name="lookup_agency_faq", arguments='{"topic": "fees"}')
    message = SimpleNamespace(
        content=None, tool_calls=[SimpleNamespace(id=f"c{number}", function=made)]
    )
    usage = (
        None
        if tokens is None
        else SimpleNamespace(prompt_tokens=tokens[0], completion_tokens=tokens[1])
    )
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message)], usage=usage, _hidden_params={}, model=None
    )  # fmt: skip


async def test_at_the_limit_the_runs_usage_sums_the_providers_tokens_and_a_request_not_measured(
    talking, monkeypatch
):
    """The provider's tokens of every request of a turn at the limit are summed, and a request
    answered with no usage is counted as not measured, never as one of no tokens."""
    ran = kept_runs(monkeypatch)
    answered = iter([completion(n, (100, 7)) for n in range(9)] + [completion(9, None)])

    async def acompletion(**arguments):
        return next(answered)

    monkeypatch.setattr(model.litellm, "acompletion", acompletion)
    await talking.say(ANNA, "Hi.", "chat-1")
    await talking.settled()

    (run,) = ran
    assert run.at_limit and run.usage.requests == agent.REQUESTS
    assert (run.usage.input_tokens, run.usage.output_tokens) == (900, 63)
    assert run.usage.unmeasured_requests == 1


async def test_a_turn_ending_in_words_holds_its_runs_new_messages_and_its_usage(
    talking, monkeypatch
):
    """The run's new messages are its own: the response holding the call, the call's answer,
    and the response of words, and nothing of the history sent."""
    ran = kept_runs(monkeypatch)
    scripted.script(
        scripted.answers(call("lookup_agency_faq", topic="fees"), last_contains=["Fees?"]),
        scripted.says("None.", times=None),
    )
    await talking.say(ANNA, "Fees?", "chat-1")
    await talking.settled()

    (run,) = ran
    assert (run.at_limit, run.refused, run.words, run.usage.requests) == (False, None, "None.", 2)
    assert [type(message) for message in run.new] == [ModelResponse, ModelRequest, ModelResponse]
    (made,) = parts_of(run.new, ModelResponse, ToolCallPart)
    (answer,) = parts_of(run.new, ModelRequest, ToolReturnPart)
    assert (made.tool_name, answer.tool_call_id) == ("lookup_agency_faq", made.tool_call_id)


@pytest.mark.parametrize("history", ["a backlog", "words then a fact"])
async def test_a_turn_at_the_limit_holds_every_call_of_its_run_after_a_history_joined(
    talking, monkeypatch, history
):
    """PydanticAI joins neighbouring requests of a history, two messages of the customer, or a
    fact's result and the next message: the run's new messages are its own all the same, each
    of its ten calls among them."""
    ran = kept_runs(monkeypatch)
    limit = scripted.answers(call("lookup_agency_faq", topic="fees"), times=None)
    if history == "a backlog":
        scripted.script(limit)
        await talking.say(ANNA, "First.", "chat-1")
        await talking.say(ANNA, "Second.", "chat-2")
    else:
        scripted.script(scripted.says("Hello.", last_contains=["Hi."]))
        await talking.say(ANNA, "Hi.", "chat-0")
        await talking.settled()
        await talking.tell(fact_of_a_trip_opened(), "fact-1", correlation="chat-0")
        await talking.settled()
        scripted.script(limit)
        await talking.say(ANNA, "Go on.", "chat-1")
    await talking.settled()

    run = ran[-1]
    assert run.at_limit
    made = parts_of(run.new, ModelResponse, ToolCallPart)
    assert [part.tool_name for part in made] == ["lookup_agency_faq"] * agent.REQUESTS
    answers = parts_of(run.new, ModelRequest, ToolReturnPart)
    assert [part.tool_call_id for part in answers] == [part.tool_call_id for part in made]


@pytest.mark.parametrize("provider_id", ["call_1", None])
async def test_two_calls_under_one_providers_id_each_keep_their_answer_records_and_replacement(
    talking, trips, monkeypatch, provider_id
):
    """Two calls of `propose_selection` in two responses, under one id of the provider's or
    none: each call of the `run` entry holds its own answer, the second alone the record of the
    choice awaiting, and the first alone the field naming the second as its replacement."""
    trips.add(ANNA, TRIP_ID, trip_read(proposals=[proposal(1, [option(1, the_picks()),
                                                                option(2, the_picks())])]))  # fmt: skip
    chosen = [
        completion_calling("propose_selection", {"proposal_reference": f"{REFERENCE}-1",
                                                 "rank": rank}, provider_id)
        for rank in (1, 2)
    ]  # fmt: skip
    answered = iter([*chosen, said("Option 2, then?")])

    async def acompletion(**arguments):
        return next(answered)

    monkeypatch.setattr(model.litellm, "acompletion", acompletion)
    await talking.say(ANNA, "Option 1, no, option 2.", "chat-1")
    await talking.settled()

    rows = talking.messages(ANNA)
    (made,) = [m for m in rows if m["kind"] == "run"]
    first, second = [each for step in made["steps"] for each in step["calls"]]
    (awaiting,) = [m for m in rows if m.get("record_type") == "choice_awaiting"]
    assert (first["answer"]["rank"], second["answer"]["rank"]) == (1, 2)
    written = [m["seq"] for m in rows if m["kind"] == "record"]  # the choices ended, awaiting
    assert awaiting["seq"] in written
    assert (first["records"], second["records"]) == ([], written)
    assert (first["replaced_by"], second["replaced_by"]) == (2, None)


def completion_calling(name: str, arguments: dict, id: str | None) -> SimpleNamespace:
    """A completion as LiteLLM returns one, holding one call under the provider's id given."""
    made = SimpleNamespace(name=name, arguments=json.dumps(arguments))
    message = SimpleNamespace(content=None, tool_calls=[SimpleNamespace(id=id, function=made)])
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message)], usage=None, _hidden_params={}, model=None
    )


def said(text: str) -> SimpleNamespace:
    """A completion as LiteLLM returns one, holding words alone."""
    message = SimpleNamespace(content=text, tool_calls=None)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message)], usage=None, _hidden_params={}, model=None
    )


# --- a turn run again after its commit is refused (No lost update)

NOTIFICATION = f"Proposal {REFERENCE}-2 is ready, with 1 option."


async def test_a_turn_run_again_reads_a_notification_stored_meanwhile_and_sends_once(
    talking, monkeypatch
):
    async def notification_told():
        await talking.store_message(
            ANNA,
            created_at=iso(talking.clock.now()),
            channel="chat",
            direction="outbound",
            content=NOTIFICATION,
            correlation_id="flow-of-the-proposal",
            **fact(NOTIFICATION),
        )

    first_received = derived_id(SOURCE, "chat-1", RECEIVED, 0)
    refused = committed_meanwhile(monkeypatch, talking.journal, first_received, notification_told)
    scripted.script(
        scripted.answers(
            call("request_support", summary="Second run", details="After the proposal."),
            contains=[NOTIFICATION],
        ),
        scripted.says("Passed on.", last_contains=['"sent_to"'], times=2),
        scripted.answers(call("request_support", summary="First run", details="Before it.")),
    )
    await talking.say(ANNA, "Something is wrong with my booking.", "chat-1")
    await talking.settled()

    assert refused == [first_received]
    requests = scripted.requests()
    assert len(requests) == 4
    assert NOTIFICATION not in str(requests[0]["messages"])
    assert conversation(requests[2])[0] == ("user", "Something is wrong with my booking.")
    assert conversation(requests[2])[1:3] == [("call", update()), ("result", NOTIFICATION)]
    assert instructions(requests[0]) == instructions(requests[2])
    (ticket,) = talking.broker.of_type("support.SupportRequested")
    assert ticket.data["summary"] == "Second run"
    assert [(m["seq"], m["kind"]) for m in talking.messages(ANNA)] == [
        (1, "customer"),
        (2, "record"),
        (3, "run"),
        (4, "agent"),
    ]  # the refused run stored no row: its calls stand nowhere
    (made,) = [call for step in talking.messages(ANNA)[2]["steps"] for call in step["calls"]]
    assert json.loads(made["arguments"])["summary"] == "Second run"
    (sent,) = talking.broker.of_type(SENT)
    assert (sent.data["seq"], sent.data["text"], sent.data["kind"]) == (4, "Passed on.", "agent")
    assert [item["event_id"] for item in talking.messages(ANNA)[3]["sent"]] == [ticket.id]
    assert talking.broker.failed == []


async def test_a_turn_run_again_on_an_unchanged_log_sends_the_same_first_request(
    talking, monkeypatch
):
    """Another activation commits the `Customer` and stores no entry: the rerun reads the same
    log, and its first request is the first run's, byte for byte."""

    async def committed_with_no_entry():
        customers = talking.journal.state_store
        customer, version = await customers.load(ANNA)
        await customers.commit(ANNA, customer, version, "touched")

    first_received = derived_id(SOURCE, "chat-2", RECEIVED, 0)
    refused = committed_meanwhile(
        monkeypatch, talking.journal, first_received, committed_with_no_entry
    )
    scripted.script(
        scripted.answers(call("lookup_agency_faq", topic="fees"), last_contains=["Hello."]),
        scripted.says("Hi.", last_contains=["Hello."]),
        scripted.answers(
            call("get_trip", trip_reference=REFERENCE), last_contains=["Fees?"], times=2
        ),  # fmt: skip
        scripted.says("None.", last_contains=["No trip"], times=2),
    )
    await talking.say(ANNA, "Hello.", "chat-1")
    await talking.settled()
    await talking.say(ANNA, "Fees?", "chat-2")
    await talking.settled()

    assert refused == [first_received]
    first, rerun = [r for r in scripted.requests() if r["last_message"] == "Fees?"]
    assert json.dumps(first["messages"]) == json.dumps(rerun["messages"])
    assert first["size"] == rerun["size"]


async def test_a_turns_calls_are_stored_in_its_run_entry_between_its_records_and_its_words(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, trip_read(proposals=[proposal(1, [option(1, the_picks())])]))
    scripted.script(
        scripted.answers(
            call("propose_selection", proposal_reference=f"{REFERENCE}-1", rank=1),
            last_contains=["Option 1."],
        ),
        scripted.says("Noted.", times=None),
    )
    await talking.say(ANNA, "Option 1.", "chat-1")
    await talking.settled()

    rows = talking.messages(ANNA)
    assert [(m["seq"], m["kind"]) for m in rows] == [
        (1, "customer"), (2, "record"), (3, "run"), (4, "agent")
    ]  # fmt: skip
    made = rows[2]
    assert (made["direction"], made["content"], made["correlation_id"]) == (
        "outbound",
        "",
        "chat-1",
    )
    ((stored,),) = [step["calls"] for step in made["steps"]]
    assert stored["name"] == "propose_selection"
    assert json.loads(stored["arguments"]) == {"proposal_reference": f"{REFERENCE}-1", "rank": 1}
    assert stored["records"] == [2]
    assert [e.data["seq"] for e in talking.broker.of_type(SENT)] == [
        2,
        4,
    ]  # the run announced by none


async def test_a_turn_with_no_call_stores_no_run_entry(talking):
    scripted.script(scripted.says("Hello."))
    await talking.say(ANNA, "Hi.", "chat-1")
    await talking.settled()

    assert [m["kind"] for m in talking.messages(ANNA)] == ["customer", "agent"]


async def test_a_turn_at_the_limit_stores_no_run_entry(talking):
    scripted.script(scripted.answers(call("lookup_agency_faq", topic="fees"), times=None))
    await talking.say(ANNA, "Hi.", "chat-1")
    await talking.settled()

    assert [m["kind"] for m in talking.messages(ANNA)] == ["customer", "record"]


async def test_after_a_turn_reading_a_trip_its_run_entry_holds_none_of_the_trips_values(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, trip_read(status="planning"))
    scripted.script(
        scripted.answers(call("get_trip", trip_reference=REFERENCE), last_contains=["status"]),
        scripted.says("It is being planned."),
    )
    await talking.say(ANNA, "What is the status of my trip?", "chat-1")
    await talking.settled()

    made = talking.messages(ANNA)[1]
    ((stored,),) = [step["calls"] for step in made["steps"]]
    assert stored["answer"] is None
    assert "planning" not in json.dumps(made) and "requirements_revision" not in json.dumps(made)


# --- a model call that raises

# The route's typed refusals of a request as a request: a bad request, and two of its kinds.
REFUSALS = [
    litellm.BadRequestError(message="refused", model="m", llm_provider="openai"),
    litellm.ContextWindowExceededError(message="too long", model="m", llm_provider="openai"),
    litellm.ContentPolicyViolationError(message="policy", model="m", llm_provider="openai"),
]

# The failures of a route that is down, busy or slow: the request itself may be sound.
OUTAGES = [
    litellm.InternalServerError(message="down", model="m", llm_provider="openai"),
    litellm.APIConnectionError(message="unreachable", model="m", llm_provider="openai"),
    litellm.RateLimitError(message="busy", model="m", llm_provider="openai"),
    litellm.Timeout(message="slow", model="m", llm_provider="openai"),
]


def refusing(monkeypatch, refusal: Exception, *before) -> None:
    """LiteLLM's call stood in for: the completions `before` given in turn, then `refusal`
    raised once, then words for every later request."""
    left = list(before)
    raised = []

    async def acompletion(**arguments):
        if left:
            return left.pop(0)
        if not raised:
            raised.append(refusal)
            raise refusal
        return said("Answered.")

    monkeypatch.setattr(model.litellm, "acompletion", acompletion)


@pytest.mark.parametrize("refusal", REFUSALS, ids=lambda error: type(error).__name__)
async def test_a_request_refused_as_a_request_ends_the_turn_as_failed_and_sets_the_mark(
    talking, monkeypatch, refusal
):
    """The route refuses the request for the request itself, so every delivery would be
    refused too: the turn ends as at the limit, with the record of the turn failed answering
    the message and the mark set, and the customer's next message is answered by a turn of its
    own."""
    refusing(monkeypatch, refusal)
    await talking.say(ANNA, "A message too long.", "chat-1")
    await talking.settled()

    assert talking.broker.failed == []
    (sent,) = talking.broker.of_type(SENT)
    assert (sent.data["text"], sent.data["kind"]) == (ONE_FAILED, "record")
    rows = talking.messages(ANNA)
    assert [(m["kind"], m.get("record_type")) for m in rows] == [
        ("customer", None), ("record", "turn_failed")
    ]  # fmt: skip
    assert (rows[1]["answers"], rows[1]["turn"]) == ([1], 1)
    (customer, _) = await talking.customer(ANNA)
    assert customer["answered_seq"] == 1

    await talking.say(ANNA, "Hello?", "chat-2")
    await talking.settled()

    reply = talking.messages(ANNA)[-1]
    assert (reply["kind"], reply["content"], reply["answers"]) == ("agent", "Answered.", [3])


async def test_a_request_refused_after_a_call_stages_nothing_and_stores_no_run(
    talking, monkeypatch
):
    support = completion_calling("request_support", {"summary": "A", "details": "B"}, "c1")
    refusing(monkeypatch, REFUSALS[0], support)
    await talking.say(ANNA, "Help, then more.", "chat-1")
    await talking.settled()

    assert talking.broker.failed == []
    assert talking.broker.of_type("support.SupportRequested") == []
    assert [m["kind"] for m in talking.messages(ANNA)] == ["customer", "record"]


@pytest.mark.parametrize("outage", OUTAGES, ids=lambda error: type(error).__name__)
async def test_a_failure_of_the_route_fails_the_activation_and_leaves_the_mark(
    talking, monkeypatch, outage
):
    refusing(monkeypatch, outage)
    await talking.say(ANNA, "Hello?", "chat-1")
    await talking.settled()

    (received,) = talking.broker.of_type(RECEIVED)
    ((failed, _),) = talking.broker.failed
    assert failed.id == received.id
    assert [m["content"] for m in talking.messages(ANNA)] == ["Hello?"]
    (customer, _) = await talking.customer(ANNA)
    assert customer["answered_seq"] == 0


async def test_a_model_call_that_raises_fails_the_activation_with_the_message_still_stored(
    talking,
):
    scripted.script()  # no rule: every request is refused, as by a provider down
    await talking.say(ANNA, "Hello?", "chat-1")
    await talking.settled()

    (received,) = talking.broker.of_type(RECEIVED)
    ((failed, _),) = talking.broker.failed
    assert failed.id == received.id
    assert [m["content"] for m in talking.messages(ANNA)] == ["Hello?"]
    assert talking.broker.of_type(SENT) == []
    assert len(scripted.unanswered()) == 5


async def test_with_a_fallback_named_the_fallback_answers(talking, monkeypatch):
    """The response names the model answering it, the fallback, and not the model asked."""
    ran = kept_runs(monkeypatch)
    monkeypatch.setenv("FRONT_DESK_FALLBACK_MODEL", f"openai/{scripted.FALLBACK}")
    scripted.script(scripted.says("The fallback answers.", model=scripted.FALLBACK))
    await talking.say(ANNA, "Hello?", "chat-1")
    await talking.settled()

    (sent,) = talking.broker.of_type(SENT)
    assert sent.data["text"] == "The fallback answers."
    assert [r["model"] for r in scripted.requests()] == [scripted.FALLBACK]
    assert talking.broker.failed == []
    ((response,),) = [[m for m in run.new if isinstance(m, ModelResponse)] for run in ran]
    assert scripted.FALLBACK in response.model_name


async def test_a_call_that_never_answers_ends_at_its_timeout_and_the_fallback_answers(
    talking, monkeypatch, silent
):
    """The model's provider accepts the request and never answers: the call and its two
    retries each end at the timeout, and the fallback answers, as after a failed call."""
    monkeypatch.setenv("FRONT_DESK_MODEL", "anthropic/claude-haiku-5-5")
    monkeypatch.setenv("ANTHROPIC_API_BASE", silent.base)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "silent")
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "0.5")
    monkeypatch.setenv("FRONT_DESK_FALLBACK_MODEL", f"openai/{scripted.FALLBACK}")
    scripted.script(scripted.says("The fallback answers.", model=scripted.FALLBACK))
    await talking.say(ANNA, "Hello?", "chat-1")
    await asyncio.wait_for(talking.settled(), timeout=60)

    (sent,) = talking.broker.of_type(SENT)
    assert sent.data["text"] == "The fallback answers."
    assert silent.requests == 3
    assert talking.broker.failed == []


# --- the model's words


async def test_an_answer_about_a_trip_is_sent_as_written_after_the_read(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read(status="planning"))
    reply = f"Your trip {REFERENCE} has been created and the booking desk is planning it."
    scripted.script(
        scripted.answers(call("get_trip", trip_reference=REFERENCE), last_contains=["status"]),
        scripted.says(reply),
    )
    await talking.say(ANNA, "What is the status of my trip?", "chat-1")
    await talking.settled()

    assert len(scripted.requests()) == 2
    (sent,) = talking.broker.of_type(SENT)
    assert sent.data["text"] == reply


async def test_tool_calls_with_wrong_arguments_in_several_responses_end_in_the_reply(talking):
    wrong = call("request_inspiration", origin="NYC", preferences="sun", budget_usd="lots")
    scripted.script(
        scripted.answers(wrong, times=3),
        scripted.says("What is your budget, in US dollars?"),
    )
    await talking.say(ANNA, "Some ideas, please.", "chat-1")
    await talking.settled()

    requests = scripted.requests()
    assert len(requests) == 4
    assert [m["role"] for m in requests[3]["messages"]].count("tool") == 3
    (sent,) = talking.broker.of_type(SENT)
    assert sent.data["text"] == "What is your budget, in US dollars?"
    assert talking.broker.of_type("destination.InspirationRequested") == []
    assert talking.broker.failed == []


async def test_the_reply_is_stamped_after_the_model_has_answered(talking, monkeypatch):
    """The clock is read once the model has answered: the reply's time is a later reading."""
    read_during = []
    converse = agent.converse

    async def reading_the_clock(*args, **kwargs):
        reply = await converse(*args, **kwargs)
        read_during.append(turns.now())
        return reply

    monkeypatch.setattr(agent, "converse", reading_the_clock)
    scripted.script(scripted.says("Noted."))
    await talking.say(ANNA, "Hello.", "chat-1")
    await talking.settled()

    (reading,) = read_during
    answered = talking.messages(ANNA)[-1]
    assert answered["created_at"] > iso(reading)
