"""The model turn, on in-memory ports with the scripted model (design 06, the Front Desk):

- a stored message is answered by one turn: the reply is stored with the next `seq` and the
  time read when it is staged, and published as `ChatFrontDeskSent` before the requests staged
  by the turn;
- what the turn is given beside the messages: the day of its own message and the customer's
  full name;
- the window: a turn's own message is the last of its request, and no later message of the
  customer is in it; a message of the Front Desk stored after it stands before it, marked as
  told while it waited; a request opens with the customer's words, the window reaching back
  past a run of the Front Desk's messages; `read_earlier_messages` reads back 20 at a time;
- the model's own words alone stand as its responses: each of code's texts is the result of a
  call, set apart by the fields of its message and never by its words (`agent.shown`); a
  message stored before those fields is read as wholly the model's words;
- a `ChatCustomerReceived` delivered again runs no second turn, and one naming no
  stored message is a poison pill;
- a reply of spaces alone is never sent: the model is asked again;
- a turn at the limit of ten model requests sends nothing staged, keeps the pending selection
  as it stood, and replies with code's sentence; tool calls with wrong arguments, short
  of the limit, end in the model's reply;
- a turn run again after its commit is refused reads a notification stored meanwhile, and the
  first run's requests are never published;
- a model call that raises fails the activation with the message still stored, and a
  fallback named answers in its place;
- an answer about a trip is sent as written, after the read: no code reads the model's words
  (the lines written by code are tested in `test_told_by_code.py`).
"""

import json
from datetime import UTC, datetime, timedelta, timezone

import scripted
from agentic_eda.publishing import derived_id, publish_fact
from conftest import ANNA, DAVID, SOURCE, committed_meanwhile, iso
from facts import TRIP_ID, option, the_picks
from facts import trip_created as fact_of_a_trip_opened
from front_desk import agent, turns
from front_desk.customer import PendingSelection
from scripted import call
from travel_agency.events.customer import ChatCustomerReceived
from trips_read import REFERENCE, proposal, trip_read

RECEIVED = "customer.ChatCustomerReceived"
SENT = "customer.ChatFrontDeskSent"
MARKER = (
    "(Told while the customer's message below was waiting; the customer had not seen it when "
    "writing.)"
)


def marked(content: str) -> str:
    """A text of code's stored after the turn's own, as the model reads it."""
    return f"{MARKER}\n{content}"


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


def fact(text: str, event: str = "ProposalReady") -> list[dict]:
    """The parts of a message telling a fact of the booking desk, as `notifications.part` sets
    them."""
    return [{"tool": "booking_desk_update", "arguments": {"event": event}, "text": text}]


def update(event: str = "ProposalReady") -> str:
    """The call of a booking desk's update, as a request shows it."""
    return f'booking_desk_update {{"event": "{event}"}}'


SYSTEM = "agency_system_update {}"  # the call of the agency's system, as a request shows it


def instructions(record: dict) -> str:
    (system,) = [m["content"] for m in record["messages"] if m["role"] == "system"]
    return system


def tool_answers(record: dict) -> list:
    return scripted.tool_answers(record)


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
        "code_parts": [],
        "model_words": "Lisbon is lovely in March.",
    }
    (received,) = talking.broker.of_type(RECEIVED)
    (sent,) = talking.answered(received.id)
    assert (sent.type, sent.data) == (
        SENT,
        {"customer_id": ANNA, "seq": 2, "text": "Lisbon is lovely in March."},
    )
    assert sent.id == derived_id(SOURCE, received.id, SENT, 0)
    (request,) = scripted.requests()
    assert conversation(request) == [("user", "Is Lisbon nice in March?")]
    assert talking.broker.failed == [] and talking.broker.poisoned == []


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


async def test_the_two_values_stand_in_the_last_lines_of_the_instructions(talking):
    """A message written on Tuesday 2 March 2027, in UTC."""
    scripted.script(scripted.says("Noted."))
    await talking.say(ANNA, "Hello.", "chat-1", at=datetime(2027, 3, 2, 8, 0, tzinfo=UTC))
    await talking.settled()

    (request,) = scripted.requests()
    assert (
        instructions(request)
        .rstrip()
        .endswith("Today is Tuesday, 2 March 2027.\nThe customer is Anna Morales.")
    )


# --- the window


async def test_two_messages_stored_before_the_first_is_handled_get_one_turn_and_reply_each(
    talking,
):
    scripted.script(
        scripted.says("Answer to the first.", last_contains=["First question."]),
        scripted.says("Answer to the second.", last_contains=["Second question."]),
    )
    await talking.say(ANNA, "First question.", "chat-1")
    await talking.say(ANNA, "Second question.", "chat-2")
    await talking.settled()

    first, second = scripted.requests()
    assert conversation(first) == [("user", "First question.")]
    assert conversation(second) == [
        ("user", "First question."),
        ("call", SYSTEM),
        ("result", MARKER),
        ("assistant", "Answer to the first."),
        ("user", "Second question."),
    ]
    assert [(m["seq"], m["content"]) for m in talking.messages(ANNA)] == [
        (1, "First question."),
        (2, "Second question."),
        (3, "Answer to the first."),
        (4, "Answer to the second."),
    ]
    assert len(talking.broker.of_type(SENT)) == 2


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
        content=STARTED,
        correlation_id="c0",
    )
    await talking.store_message(
        ANNA, created_at=at, channel="chat", direction="inbound", content=said, correlation_id="c1"
    )
    for content, told_at in told:
        await talking.store_message(
            ANNA,
            created_at=told_at,
            channel="chat",
            direction="outbound",
            content=content,
            correlation_id="c0",
            code_parts=fact(content),
        )
    received = ChatCustomerReceived(customer_id=ANNA, seq=2)
    attributes = {"time": told[-1][1] if told else at, "correlationid": "c1"}
    await publish_fact(talking.broker, SOURCE, received, attributes, id="r-1")
    await talking.settled()


async def test_a_message_told_while_the_customers_waited_stands_before_it_marked_by_code(
    talking,
):
    scripted.script(scripted.says("Which proposal do you mean?"))
    await waiting(talking, ("Proposal X-3 is ready.", "2027-02-01T09:00:05Z"))

    (request,) = scripted.requests()
    assert conversation(request) == [
        ("user", STARTED),
        ("call", update()),
        ("result", marked("Proposal X-3 is ready.")),
        ("user", "These are too expensive, show me others."),
    ]


async def test_every_message_told_while_the_customers_waited_is_shown_and_marked_in_order(
    talking,
):
    scripted.script(scripted.says("Which proposal do you mean?"))
    await waiting(
        talking,
        ("Proposal X-3 is ready.", "2027-02-01T09:00:05Z"),
        ("Proposal Y-1 is ready.", "2027-02-01T09:00:07Z"),
    )

    (request,) = scripted.requests()
    assert conversation(request) == [
        ("user", STARTED),
        ("call", update()),
        ("result", marked("Proposal X-3 is ready.")),
        ("call", update()),
        ("result", marked("Proposal Y-1 is ready.")),
        ("user", "These are too expensive, show me others."),
    ]


async def test_a_message_told_before_the_customers_is_not_marked(talking):
    await talking.store_message(
        ANNA,
        created_at="2027-02-01T08:58:00Z",
        channel="chat",
        direction="inbound",
        content="Hello.",
        correlation_id="c0",
    )
    await talking.store_message(
        ANNA,
        created_at="2027-02-01T08:59:00Z",
        channel="chat",
        direction="outbound",
        content="Proposal X-2 is ready.",
        correlation_id="c0",
        code_parts=fact("Proposal X-2 is ready."),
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


async def test_a_message_stored_before_its_parts_were_recorded_is_read_as_the_models_words(
    talking,
):
    """A message of the Front Desk holding neither field, as stored before they were added, is
    shown as it was then: the model's own response, marked as told while the customer's
    message waited where it was stored after it."""
    await talking.store_message(
        ANNA,
        created_at="2027-02-01T08:58:00Z",
        channel="chat",
        direction="inbound",
        content="Hello.",
        correlation_id="c0",
    )
    await talking.store_message(
        ANNA,
        created_at="2027-02-01T08:59:00Z",
        channel="chat",
        direction="outbound",
        content="Proposal X-2 is ready.",
        correlation_id="c0",
    )
    scripted.script(scripted.says("Noted."))
    await talking.say(ANNA, "Show me others.", "chat-1")
    await talking.settled()

    (request,) = scripted.requests()
    assert conversation(request) == [
        ("user", "Hello."),
        ("assistant", "Proposal X-2 is ready."),
        ("user", "Show me others."),
    ]


async def test_a_request_opens_with_the_customers_words_after_a_run_of_front_desk_messages(
    talking,
):
    """Anna's message starting seven trips, 19 messages of the Front Desk telling their facts,
    her "Thanks.", and one more told while it waited: the latest 20 up to her message hold no
    message of hers before it, so the window reaches back to her nearest earlier message."""

    async def stored(direction: str, content: str, second: int) -> int:
        parts = {"code_parts": fact(content)} if direction == "outbound" else {}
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
    for n in range(19):
        await stored("outbound", f"Fact {n}.", n + 1)
    own = await stored("inbound", "Thanks.", 30)
    await stored("outbound", "Proposal X-3 is ready.", 31)  # told while "Thanks." waited
    scripted.script(scripted.says("Noted.", times=None))
    received = ChatCustomerReceived(customer_id=ANNA, seq=own)
    attributes = {"time": "2027-02-01T08:00:32+00:00", "correlationid": "c0"}
    await publish_fact(talking.broker, SOURCE, received, attributes, id="r-21")
    await talking.settled()

    assert talking.broker.failed == []
    (request,) = scripted.requests()
    facts = [shown for n in range(19) for shown in (("call", update()), ("result", f"Fact {n}."))]
    assert conversation(request) == [
        ("user", "Plan seven trips."),
        *facts,
        ("call", update()),
        ("result", marked("Proposal X-3 is ready.")),
        ("user", "Thanks."),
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


LINE = 'Passed on to the support desk: your request for help ("A refund").'


async def test_a_reply_passing_a_request_on_is_shown_as_the_call_its_line_and_the_words(talking):
    """The reply is stored with its parts apart, and the next turn shows code's line as the
    result of the call of `request_support`, rebuilt from the request's fields, and the model's
    words alone as its response."""
    scripted.script(
        scripted.answers(
            call("request_support", summary="A refund", details="The stay was cancelled."),
            last_contains=["refund"],
        ),
        scripted.says("Support answers here soon.", last_contains=['"passed_on"']),
        scripted.says("You're welcome.", last_contains=["Thanks."]),
    )
    await talking.say(ANNA, "I want a refund for the cancelled stay.", "chat-1")
    await talking.settled()
    await talking.say(ANNA, "Thanks.", "chat-2")
    await talking.settled()

    reply = talking.messages(ANNA)[1]
    assert reply["content"] == f"{LINE}\n\nSupport answers here soon."
    arguments = {"summary": "A refund", "details": "The stay was cancelled."}
    assert reply["code_parts"] == [
        {"tool": "request_support", "arguments": arguments, "text": LINE}
    ]
    assert reply["model_words"] == "Support answers here soon."
    last = scripted.requests()[-1]
    assert conversation(last) == [
        ("user", "I want a refund for the cancelled stay."),
        ("call", f"request_support {json.dumps(arguments)}"),
        ("result", LINE),
        ("assistant", "Support answers here soon."),
        ("user", "Thanks."),
    ]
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

    reply = talking.messages(ANNA)[1]
    assert reply["code_parts"] == [
        {"tool": "agency_system_update", "arguments": {}, "text": turns.AT_THE_LIMIT}
    ]
    assert reply["model_words"] is None
    last = scripted.requests()[-1]
    assert conversation(last) == [
        ("user", "Hello?"),
        ("call", SYSTEM),
        ("result", turns.AT_THE_LIMIT),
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
    assert told["code_parts"][0]["tool"] == "booking_desk_update"
    assert told["code_parts"][0]["arguments"] == {"event": "TripCreated"}
    assert told["model_words"] is None
    last = scripted.requests()[-1]
    assert conversation(last)[-3:] == [
        ("call", update("TripCreated")),
        ("result", told["content"]),
        ("user", "Great, thanks."),
    ]
    assert last["messages"][-1] == {"role": "user", "content": "Great, thanks."}
    assert told["content"] not in str(responses(last)) and paired(last)


async def test_with_25_messages_stored_first_the_first_turn_holds_its_own_message(talking):
    scripted.script(scripted.says("Noted.", times=None))
    for n in range(1, 26):
        await talking.say(ANNA, f"Message number {n}.", f"chat-{n}")
    await talking.settled()

    requests = scripted.requests()
    assert len(requests) == 25
    assert conversation(requests[0]) == [("user", "Message number 1.")]
    assert conversation(requests[24])[-1] == ("user", "Message number 25.")
    assert len(talking.broker.of_type(SENT)) == 25


async def test_with_45_messages_a_request_holds_20_and_earlier_ones_are_read_back_by_20(talking):
    for n in range(1, 45):
        await talking.store_message(
            ANNA,
            created_at=iso(talking.clock.now()),
            channel="chat",
            direction="inbound",
            content=f"Message number {n}.",
            correlation_id=f"chat-{n}",
        )
    scripted.script(
        scripted.answers(call("read_earlier_messages"), last_contains=["Message number 45."]),
        scripted.answers(call("read_earlier_messages"), last_contains=["Message number 25."]),
        scripted.says("Read.", last_contains=["Message number 5."]),
    )
    await talking.say(ANNA, "Message number 45.", "chat-45")
    await talking.settled()

    first, second, third = scripted.requests()
    assert [content for _, content in conversation(first)] == [
        f"Message number {n}." for n in range(26, 46)
    ]
    (earlier,) = tool_answers(second)
    (earliest,) = tool_answers(third)[1:]
    assert [m["seq"] for m in earlier] == list(range(6, 26))
    assert [m["seq"] for m in earliest] == [1, 2, 3, 4, 5]
    assert earliest[0] == {
        "seq": 1,
        "from": "customer",
        "at": talking.messages(ANNA)[0]["created_at"],
        "text": "Message number 1.",
    }


# --- a redelivery


async def test_a_chat_customer_received_naming_no_stored_message_is_a_poison_pill(talking):
    """A `ChatCustomerReceived` naming a `seq` with no stored message (a database put back from
    a backup older than the topic) fails its turn the same way on every delivery."""
    scripted.script(scripted.says("Noted.", times=None))
    received = ChatCustomerReceived(customer_id=ANNA, seq=7)
    attributes = {"time": "2027-02-01T09:30:00+00:00", "correlationid": "chat-0"}
    await publish_fact(talking.broker, SOURCE, received, attributes, id="received-of-nothing")
    await talking.settled()

    ((poisoned, _),) = talking.broker.poisoned
    assert poisoned.id == "received-of-nothing"
    assert talking.broker.failed == []
    assert scripted.requests() == []
    assert talking.messages(ANNA) == []


async def test_a_chat_customer_received_naming_a_missing_message_among_stored_ones_is_poison(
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
        )
    customers = talking.journal.state_store
    customer, version = await customers.load(ANNA)
    await customers.commit(ANNA, {**customer, "message_count": 4}, version, "counted-past")
    received = ChatCustomerReceived(customer_id=ANNA, seq=3)
    attributes = {"time": "2027-02-01T09:30:00+00:00", "correlationid": "chat-0"}
    await publish_fact(talking.broker, SOURCE, received, attributes, id="received-of-a-gap")
    await talking.settled()

    assert [event.id for event, _ in talking.broker.poisoned] == ["received-of-a-gap"]
    assert talking.broker.failed == []
    assert scripted.requests() == []


async def test_a_stored_message_beyond_the_read_of_a_count_behind_fails_and_is_not_parked(
    talking,
):
    """The `Customer`'s count put 20 behind the messages stored, as a load taken before 20
    later messages were stored would read it: the window's read misses Anna's message 10, and
    the message is stored, so the activation fails, to be delivered again, and is not parked."""
    scripted.script(scripted.says("Noted.", times=None))
    for n in range(1, 31):
        await talking.store_message(
            ANNA,
            created_at=f"2027-02-01T09:00:{n:02d}Z",
            channel="chat",
            direction="inbound",
            content=f"Message {n}.",
            correlation_id="c0",
        )
    customers = talking.journal.state_store
    customer, version = await customers.load(ANNA)
    await customers.commit(ANNA, {**customer, "message_count": 10}, version, "counted-behind")
    received = ChatCustomerReceived(customer_id=ANNA, seq=10)
    attributes = {"time": "2027-02-01T09:30:00+00:00", "correlationid": "c0"}
    await publish_fact(talking.broker, SOURCE, received, attributes, id="received-behind")
    await talking.settled()

    assert talking.broker.poisoned == []
    ((failed, error),) = talking.broker.failed
    assert failed.id == "received-behind"
    assert "message 10 of customer 1 is stored" in str(error)
    assert scripted.requests() == []


async def test_a_chat_customer_received_naming_a_message_of_the_front_desk_is_poison_with_why(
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
    )
    received = ChatCustomerReceived(customer_id=ANNA, seq=1)
    attributes = {"time": "2027-02-01T09:30:00+00:00", "correlationid": "c0"}
    await publish_fact(talking.broker, SOURCE, received, attributes, id="received-of-a-reply")
    await talking.settled()

    ((poisoned, poison),) = talking.broker.poisoned
    assert poisoned.id == "received-of-a-reply"
    assert "message 1 of customer 1 is the Front Desk's" in str(poison)
    assert talking.broker.failed == []
    assert scripted.requests() == []


async def test_a_chat_customer_received_delivered_again_runs_no_second_turn(talking):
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
    assert sent.data["text"] == turns.AT_THE_LIMIT
    assert len(scripted.requests()) == 10
    assert talking.broker.failed == []


# --- the limit of ten model requests

PENDING = PendingSelection(trip_id=4817, proposal=1, rank=2, restatement_seq=1)


async def with_a_pending_selection(talking) -> None:
    """Anna's `Customer` holding a pending selection, as a restatement leaves it."""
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
    (sent,) = answered
    assert sent.type == SENT
    assert sent.data["text"] == turns.AT_THE_LIMIT
    (customer, _) = await talking.customer(ANNA)
    assert customer["pending_selection"] == PENDING.model_dump()
    assert talking.broker.failed == []


async def test_at_the_limit_with_nothing_staged_code_answers(talking):
    answered = await at_the_limit(talking, call("lookup_agency_faq", topic="baggage"))
    await assert_code_answered(talking, answered)


async def test_at_the_limit_with_a_request_staged_nothing_staged_leaves(talking):
    support = call("request_support", summary="A refund", details="Please.")
    answered = await at_the_limit(talking, support)
    await assert_code_answered(talking, answered)
    assert talking.broker.of_type("support.SupportRequested") == []


async def test_at_the_limit_with_a_selection_proposed_the_pending_selection_stays(talking, trips):
    """Each of the ten responses calls `propose_selection`, setting a new pending selection: at
    the limit, the one held before the turn stays, and no restatement is the reply."""
    trips.add(ANNA, TRIP_ID, trip_read(proposals=[proposal(2, [option(1, the_picks())])]))
    answered = await at_the_limit(
        talking, call("propose_selection", proposal_reference=f"{REFERENCE}-2", rank=1)
    )
    assert len(trips.calls) == 10  # each of the ten responses calls it; an eleventh is not asked
    await assert_code_answered(talking, answered)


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
            code_parts=fact(NOTIFICATION),
        )

    first_received = derived_id(SOURCE, "chat-1", RECEIVED, 0)
    refused = committed_meanwhile(monkeypatch, talking.journal, first_received, notification_told)
    scripted.script(
        scripted.answers(
            call("request_support", summary="Second run", details="After the proposal."),
            contains=[NOTIFICATION],
        ),
        scripted.says("Passed on.", last_contains=['"passed_on"'], times=2),
        scripted.answers(call("request_support", summary="First run", details="Before it.")),
    )
    await talking.say(ANNA, "Something is wrong with my booking.", "chat-1")
    await talking.settled()

    assert refused == [first_received]
    requests = scripted.requests()
    assert len(requests) == 4
    assert NOTIFICATION not in str(requests[0]["messages"])
    assert ("result", marked(NOTIFICATION)) in conversation(requests[2])
    assert conversation(requests[2])[-1] == ("user", "Something is wrong with my booking.")
    assert instructions(requests[0]) == instructions(requests[2])
    (ticket,) = talking.broker.of_type("support.SupportRequested")
    assert ticket.data["summary"] == "Second run"
    assert [(m["seq"], m["direction"]) for m in talking.messages(ANNA)] == [
        (1, "inbound"),
        (2, "outbound"),
        (3, "outbound"),
    ]
    (sent,) = talking.broker.of_type(SENT)
    told = 'Passed on to the support desk: your request for help ("Second run").'
    assert (sent.data["seq"], sent.data["text"]) == (3, f"{told}\n\nPassed on.")
    assert talking.broker.failed == []


# --- a model call that raises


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
    monkeypatch.setenv("FRONT_DESK_FALLBACK_MODEL", f"openai/{scripted.FALLBACK}")
    scripted.script(scripted.says("The fallback answers.", model=scripted.FALLBACK))
    await talking.say(ANNA, "Hello?", "chat-1")
    await talking.settled()

    (sent,) = talking.broker.of_type(SENT)
    assert sent.data["text"] == "The fallback answers."
    assert [r["model"] for r in scripted.requests()] == [scripted.FALLBACK]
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
