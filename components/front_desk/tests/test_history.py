"""Reading the stored entries (design 06, What a model turn answers and reads), with no framework:

- the routing lookup finds the Front Desk's own reply in a workflow;
- the window of a turn holds every message of the customer not yet answered (above the
  `Customer`'s answered mark), the eight messages of the customer before the first of them, and
  every entry between and after, under a cap on rows; it opens on a message of the customer, and
  never cuts the rows from the first unanswered message on; a window of a message not stored is
  refused, of a message stored beyond the read is a plain failure, and of an entry of the Front Desk
  is refused with its reason;
- the view yields the log in order in a plain chat shape: the customer's words as the user's,
  a `run` entry as the model's responses with its calls as made and their stored answers, a
  read's answer as a stub, a record of a choice in the answer of the call it was written from
  and nowhere else, a replaced call with a field naming the later call, a fact as its desk's
  update, a record of no call as the agency system's, and a call no route takes again as a
  stub; every id is generated from the entry's `seq` and the call's position;
- where an entry shown stands on another channel than the one shown before it, the view holds an
  update of the move, naming both channels: none in a window on one channel, none before the
  first entry and none after the last;
- a row with no `kind`, and a fact with no desk, as an earlier build stored them, raise at
  every reader: an earlier volume is started anew.
"""

import ast
import json
import pathlib
import typing

import pytest
import scripted

from agentic_eda.memory_state_store import InMemoryStateStore
from agentic_eda.memory_state_view import InMemoryStateView
from front_desk import adapter, agent, history, messages, model
from front_desk.history import Call, Response, Result, Results, Said
from front_desk.messages import Message, Part, RecordType, joined

ANNA, DAVID = 1, 2
OFFERED = frozenset(
    {"get_trip", "change_trip", "propose_selection", "confirm_selection", "request_support"}
)


def row(seq: int, kind: str | None, **fields) -> dict:
    """A stored entry of Anna's, as the table holds it."""
    default = "inbound" if kind in ("customer", None) else "outbound"
    stored = {
        "customer_id": fields.pop("customer_id", ANNA),
        "seq": seq,
        "created_at": f"2027-02-01T10:{seq % 60:02d}:00Z",
        "channel": "chat",
        "direction": fields.pop("direction", default),
        "content": fields.pop("content", f"entry {seq}"),
        "correlation_id": fields.pop("correlation_id", "flow"),
        **fields,
    }
    if kind is not None:
        stored["kind"] = kind
    return stored


def said(seq: int, text: str | None = None) -> dict:
    return row(seq, "customer", content=text or f"message {seq}")


def words(seq: int, text: str = "Noted.", sent: list | None = None) -> dict:
    return row(seq, "agent", content=text, sent=sent or [])


def record(seq: int, record_type: str, text: str, **fields) -> dict:
    return row(
        seq,
        "record",
        content=text,
        record_type=record_type,
        parts=[{"text": text, "quoted_from": None}],
        **fields,
    )


def fact(seq: int, text: str = "Proposal QFREML-2 is ready.", event: str = "ProposalReady"):
    return record(
        seq,
        "fact_received",
        text,
        event_type=f"booking.{event}",
        event_id=f"event-{seq}",
        desk="booking_desk",
    )


def call(
    name: str, arguments: str = "{}", answer=None, records=(), replaced_by=None, tool_class=None
) -> dict:
    """A call as a `run` entry stores it: its tool's class is `kept` where an answer is given,
    and `read` otherwise, unless given."""
    return {
        "name": name,
        "arguments": arguments,
        "answer": answer,
        "tool_class": tool_class or ("read" if answer is None else "kept"),
        "records": list(records),
        "replaced_by": replaced_by,
    }


def run(seq: int, *steps: dict) -> dict:
    return row(seq, "run", content="", steps=list(steps))


def step(*calls: dict, text: str | None = None) -> dict:
    return {"text": text, "calls": list(calls)}


async def stored(*rows: dict) -> InMemoryStateView:
    store = InMemoryStateStore("messages")
    for document in rows:
        id = await store.create(f"message-{len(store.rows) + 1}")
        await store.commit(id, document, 0, f"event-{id}")
    return InMemoryStateView(store)


# --- the routing lookup


async def test_the_routing_lookup_finds_the_front_desks_own_reply_in_the_workflow():
    """The reply alone: neither the message starting the workflow, nor the turn's calls, nor a
    fact told in it already. A workflow of a message alone holds none, and nor does another
    customer's."""
    flow = {"correlation_id": "flow-1"}
    view = await stored(
        said(1) | flow | {"channel": "sms"},
        run(2, step(call("list_trips", "{}"))) | flow,
        words(3) | flow,
        record(4, "fact_received", "Your trip is open.") | flow,
        said(5) | {"correlation_id": "flow-2"},
        said(1) | flow | {"customer_id": DAVID},
    )

    found = await history.routing(view, ANNA, "flow-1")

    assert (found["customer_id"], found["seq"], found["channel"]) == (ANNA, 3, "chat")
    assert await history.routing(view, ANNA, "flow-2") is None
    assert await history.routing(view, ANNA, "flow-9") is None
    assert await history.routing(view, DAVID, "flow-1") is None


# --- the window


def exchange(first: int) -> list[dict]:
    """A message of the customer's, a turn's calls, a record and the model's words: four rows."""
    return [
        said(first),
        record(first + 1, "choice_awaiting", "Please confirm.", reference="QFREML-3", rank=4),
        run(first + 2, step(call("propose_selection", '{"rank": 4}', {"selection": "set"}))),
        words(first + 3),
    ]


async def test_the_window_holds_the_unanswered_messages_and_the_eight_of_the_customer_before():
    rows = [each for first in range(1, 48, 4) for each in exchange(first)]  # 12 exchanges
    view = await stored(*rows, said(49), said(50))

    window = await history.window(view, ANNA, seq=49, count=50, answered=48)

    customers = [r["seq"] for r in window.rows if r["kind"] == "customer"]
    assert customers == [17, 21, 25, 29, 33, 37, 41, 45, 49, 50]
    assert [r["seq"] for r in window.rows] == list(range(17, 51))
    assert [r["seq"] for r in window.unanswered] == [49, 50]


async def test_the_window_holds_every_entry_after_the_first_unanswered_message_in_log_order():
    """The unanswered messages come last, with a fact stored between or after them at its
    place in the log."""
    view = await stored(
        said(1),
        words(2),
        said(3),
        fact(4),
        said(5),
        fact(6),
        row(1, "customer", customer_id=DAVID),
    )

    window = await history.window(view, ANNA, seq=3, count=6, answered=2)

    assert [(r["seq"], r["kind"]) for r in window.rows] == [
        (1, "customer"), (2, "agent"), (3, "customer"), (4, "record"), (5, "customer"),
        (6, "record"),
    ]  # fmt: skip
    assert [r["seq"] for r in window.unanswered] == [3, 5]


async def test_the_window_holds_the_unanswered_messages_before_the_triggering_one_too():
    """A message whose activation never ran (its event lost) is answered by a later turn."""
    view = await stored(said(1), words(2), said(3), said(4))

    window = await history.window(view, ANNA, seq=4, count=4, answered=2)

    assert [r["seq"] for r in window.unanswered] == [3, 4]


async def test_the_mark_alone_says_which_messages_are_answered_and_no_entry_told_before_them():
    """A volume starts anew: with the mark at 0 every message of the customer is unanswered,
    whatever entry stands between them, and no log is read for a mark of its own."""
    view = await stored(said(1), words(2), said(3))

    window = await history.window(view, ANNA, seq=3, count=3, answered=0)

    assert [r["seq"] for r in window.unanswered] == [1, 3]
    assert window.answered == 0


async def test_the_window_opens_on_a_message_of_the_customer_and_never_on_a_record():
    """Facts told before the customer's first message stand outside the window."""
    view = await stored(fact(1), fact(2), said(3), words(4), said(5))

    window = await history.window(view, ANNA, seq=5, count=5, answered=4)

    assert [r["seq"] for r in window.rows] == [3, 4, 5]


async def test_with_no_message_of_the_customer_before_the_unanswered_the_window_opens_on_them():
    view = await stored(fact(1), fact(2), said(3), fact(4))

    window = await history.window(view, ANNA, seq=3, count=4, answered=2)

    assert [r["seq"] for r in window.rows] == [3, 4]


async def test_over_the_cap_the_window_opens_on_a_later_message_of_the_customer():
    """Two messages of the customer's, then more facts than the cap holds, then her own: the
    window opens on her own message, and never between a message and the entries after it."""
    facts = [fact(seq) for seq in range(3, 3 + history.ROWS)]
    own = 3 + history.ROWS
    view = await stored(said(1), said(2), *facts, said(own))

    window = await history.window(view, ANNA, seq=own, count=own, answered=own - 1)

    assert [r["seq"] for r in window.rows] == [own]


async def test_the_cap_counts_the_rows_and_cuts_at_a_message_of_the_customer():
    """Twelve messages of the customer's, each followed by seven facts: from the eighth message
    before her own (seq 33) the window would hold 65 rows, over the cap of 60, so it opens on
    the next message of hers (seq 41)."""
    assert history.ROWS == 60 and history.CUSTOMER_MESSAGES == 8
    rows = [said(seq) if seq % 8 == 1 else fact(seq) for seq in range(1, 97)]
    view = await stored(*rows, said(97))

    window = await history.window(view, ANNA, seq=97, count=97, answered=96)

    assert [r["seq"] for r in window.rows] == list(range(41, 98))


async def test_the_rows_from_the_first_unanswered_message_are_never_cut_by_the_cap():
    later = [fact(seq) for seq in range(3, 3 + history.ROWS + 5)]
    view = await stored(said(1), said(2), *later)

    window = await history.window(view, ANNA, seq=2, count=2 + history.ROWS + 5, answered=1)

    assert [r["seq"] for r in window.rows] == [2, *[r["seq"] for r in later]]


async def test_a_backlog_is_answered_whole_by_the_turn_of_its_first_message():
    view = await stored(*[said(seq) for seq in range(1, 26)])

    window = await history.window(view, ANNA, seq=1, count=25, answered=0)

    assert [r["seq"] for r in window.unanswered] == list(range(1, 26))


@pytest.mark.parametrize("first", ["customer", "agent"])
async def test_the_window_of_a_message_not_stored_is_refused(first):
    view = await stored(said(1) if first == "customer" else words(1), words(2))

    with pytest.raises(LookupError, match="no message 3 of customer 1 is stored"):
        await history.window(view, ANNA, seq=3, count=4, answered=2)


async def test_a_message_stored_beyond_the_read_of_a_count_behind_is_a_plain_failure():
    view = await stored(*[said(seq) for seq in range(1, 101)])

    with pytest.raises(RuntimeError, match="message 10 of customer 1 is stored") as raised:
        await history.window(view, ANNA, seq=10, count=10, answered=9)

    assert not isinstance(raised.value, LookupError)


@pytest.mark.parametrize("seq, count", [(2, 30), (10, 10)])
async def test_the_window_of_an_entry_of_the_front_desk_is_refused_with_its_reason(seq, count):
    view = await stored(*[words(n) if n in (2, 10) else said(n) for n in range(1, 100)])

    with pytest.raises(LookupError, match=f"message {seq} of customer 1 is the Front Desk's"):
        await history.window(view, ANNA, seq=seq, count=count, answered=seq - 1)


async def test_earlier_entries_are_read_back_20_at_a_time_before_the_earliest_shown():
    view = await stored(*[said(seq) for seq in range(1, 46)])

    found = await history.earlier(view, ANNA, before=26, count=45)

    assert [r["seq"] for r in found] == list(range(6, 26))
    assert await history.earlier(view, ANNA, before=1, count=45) == []


# --- the view


def test_the_customers_words_are_the_users_and_the_models_words_its_own_response():
    shown = history.view([said(1, "Hello."), words(2, "Hi."), said(3, "A trip?")], OFFERED)

    assert shown == [Said("Hello."), Response("Hi.", ()), Said("A trip?")]


def test_a_run_is_the_models_responses_with_its_calls_as_made_and_their_stored_answers():
    arguments = (
        '{"trip_reference": "QFREML",  "reason": "later",\n"operations": [{"remove": {"stay": 2}}]}'
    )
    answer = {"sent_to": "booking_desk", "request": "trip_change", "reference": "QFREML"}
    window = [
        said(1),
        run(
            2,
            step(call("get_trip", '{"trip_reference": "QFREML"}'), text="Reading it."),
            step(call("change_trip", arguments, answer), call("request_support", "{}", {"x": 1})),
        ),
        words(3),
        said(4),
    ]

    shown = history.view(window, OFFERED)

    assert shown[1:5] == [
        Response("Reading it.", (Call("fd_2_1", "get_trip", '{"trip_reference": "QFREML"}'),)),
        Results((Result("fd_2_1", "get_trip", history.NOT_KEPT),)),
        Response(
            None,
            (Call("fd_2_2", "change_trip", arguments), Call("fd_2_3", "request_support", "{}")),
        ),
        Results(
            (Result("fd_2_2", "change_trip", answer), Result("fd_2_3", "request_support", {"x": 1}))
        ),
    ]
    assert shown[5:] == [Response("Noted.", ()), Said("message 4")]


def test_a_record_of_a_choice_is_shown_in_the_answer_of_its_call_and_nowhere_else():
    awaiting = record(2, "choice_awaiting", "Please confirm option 3.", reference="X-4", rank=3)
    answer = {"selection": "set", "proposal": "X-4", "rank": 3}
    arguments = '{"proposal_reference": "X-4", "rank": 3}'
    window = [
        said(1),
        awaiting,
        run(3, step(call("propose_selection", arguments, answer, records=[2]))),
        words(4),
        said(5),
    ]

    shown = history.view(window, OFFERED)

    texts = json.dumps([repr(each) for each in shown])
    assert texts.count("Please confirm option 3.") == 1
    assert shown[1].calls[0].arguments == '{"proposal_reference": "X-4", "rank": 3}'
    (results,) = [each for each in shown if isinstance(each, Results)]
    (result,) = results.results
    assert result.content == {
        **answer,
        "records": [{"record_type": "choice_awaiting", "text": "Please confirm option 3."}],
    }


def test_a_replaced_call_is_shown_with_its_answer_and_a_field_naming_the_later_call():
    first = {"sent_to": "booking_desk", "staged": "new"}
    second = {"sent_to": "booking_desk", "staged": "replaced"}
    window = [
        said(1),
        run(
            2,
            step(call("change_trip", '{"trip_reference": "A"}', first, replaced_by=2)),
            step(call("change_trip", '{"trip_reference": "A", "x": 1}', second)),
        ),
        said(3),
    ]

    shown = history.view(window, OFFERED)

    results = [r for each in shown if isinstance(each, Results) for r in each.results]
    assert results[0].content == {**first, "replaced_by": "fd_2_2"}
    assert results[1].content == second


def test_a_fact_is_its_desks_update_and_a_record_of_no_call_the_agency_systems():
    ended = record(3, "choice_ended", "No longer awaiting your yes.", cause="later_entry")
    failed = record(4, "turn_failed", "Sorry.")
    window = [said(1), fact(2), ended, failed, said(6)]

    shown = history.view(window, OFFERED)

    assert shown[1:3] == [
        Response(
            None, (Call("fd_2_1", "booking_desk_update", '{"event": "booking.ProposalReady"}'),)
        ),
        Results((Result("fd_2_1", "booking_desk_update", "Proposal QFREML-2 is ready."),)),
    ]
    system = [each.calls[0].name for each in shown[3:] if isinstance(each, Response)]
    assert system == [history.AGENCY_SYSTEM] * 2
    contents = [r.content for each in shown if isinstance(each, Results) for r in each.results]
    assert contents[1:] == [
        {"record_type": "choice_ended", "text": "No longer awaiting your yes."},
        {"record_type": "turn_failed", "text": "Sorry."},
    ]
    assert shown[-1] == Said("message 6")


def test_a_record_of_what_was_sent_is_the_agency_systems_with_each_name_under_the_requests_label():
    """The record of what was sent, written from no call and standing after the model's words,
    is the result of the agency's system, its text the parts as joined by code: each party's name
    after the label of its source, the request."""
    parts = [Part(text="shown.new_trip:"), Part(text="Anna", quoted_from="request")]
    sent = record(3, "request_sent", joined(parts), turn=1)
    sent["parts"] = [part.model_dump() for part in parts]
    window = [said(1), row(2, "agent", content="Sent.", sent=[], answers=[1], turn=1), sent]

    shown = history.view(window, OFFERED)

    assert shown[-2].calls[0].name == history.AGENCY_SYSTEM
    (result,) = shown[-1].results
    assert result.content == {
        "record_type": "request_sent",
        "text": f"shown.new_trip:\n{messages.NAME}: Anna",
    }
    assert history.entry(sent)["text"] == result.content["text"]


def test_the_history_is_the_log_in_order_the_unanswered_messages_last_with_the_facts_between():
    """No entry is moved and none is marked: a fact stored between or after the unanswered
    messages stands at its place."""
    window = [said(1, "Is it ready?"), fact(2, "Proposal X-4 is ready."), said(3, "And option 3?")]
    window.append(fact(4, "Proposal X-5 is ready."))

    shown = history.view(window, OFFERED)

    assert [type(each).__name__ for each in shown] == [
        "Said", "Response", "Results", "Said", "Response", "Results"
    ]  # fmt: skip
    assert shown[0] == Said("Is it ready?") and shown[3] == Said("And option 3?")
    assert shown[5].results[0].content == "Proposal X-5 is ready."
    assert "agency_system_update" not in repr(shown)


@pytest.mark.parametrize(
    "made, why",
    [
        (call("booking_desk_update", '{"event": "X"}', {"a": 1}), "tool_not_offered"),
        (call("get_trip", '{"trip_reference": "QFR', "not json"), "arguments_not_an_object"),
        (call("get_trip", '["QFREML"]', {"a": 1}), "arguments_not_an_object"),
    ],
)
def test_a_call_no_route_takes_again_is_shown_as_a_stub(made, why):
    shown = history.view([said(1), run(2, step(made)), said(3)], OFFERED)

    assert shown[1] == Response(
        None, (Call("fd_2_1", history.NOT_REPLAYED, json.dumps({"name": made["name"]})),)
    )
    (result,) = shown[2].results
    assert result.content == {"not_replayed": why, "answer": made["answer"] or history.NOT_KEPT}


def test_a_stub_shows_the_records_written_from_its_call_and_the_call_replacing_it():
    """A call shown as a stub keeps every field added to the answer of any call: the record
    written from it, shown there and nowhere else, and the later call replacing it."""
    awaiting = record(2, "choice_awaiting", "Please confirm option 3.", reference="X-4", rank=3)
    answer = {"selection": "set", "proposal": "X-4", "rank": 3}
    window = [
        said(1),
        awaiting,
        run(
            3,
            step(call("propose_selection", "", answer, records=[2], replaced_by=2)),
            step(call("propose_selection", '{"proposal_reference": "X-4", "rank": 1}', answer)),
        ),
        said(4),
    ]

    shown = history.view(window, OFFERED)

    (stub,) = shown[2].results
    assert stub.name == history.NOT_REPLAYED
    assert stub.content == {
        "not_replayed": "arguments_not_an_object",
        "answer": {
            **answer,
            "records": [{"record_type": "choice_awaiting", "text": "Please confirm option 3."}],
            "replaced_by": "fd_3_2",
        },
    }
    assert json.dumps([repr(each) for each in shown]).count("Please confirm option 3.") == 1


def test_a_call_is_shown_by_its_stored_class_and_never_by_the_absence_of_its_answer():
    """A read's answer is the stub inviting a new read; a kept call's is its answer. A call of
    a row naming no class, as an earlier build stored it, raises: its volume is started anew."""
    read = call("get_trip", '{"trip_reference": "QFREML"}')
    kept = call("change_trip", '{"trip_reference": "A"}', {"staged": "new"})
    unclassed = {key: value for key, value in kept.items() if key != "tool_class"}

    shown = history.view([said(1), run(2, step(read, kept)), said(3)], OFFERED)

    assert [r.content for r in shown[2].results] == [history.NOT_KEPT, {"staged": "new"}]
    with pytest.raises(KeyError, match="tool_class"):
        history.view([said(1), run(2, step(unclassed)), said(3)], OFFERED)


def test_ids_are_generated_from_the_entrys_seq_and_the_calls_position_and_are_unique():
    window = [said(1), run(2, step(call("get_trip"), call("get_trip")), step(call("get_trip")))]
    window += [fact(3), said(4), fact(5)]

    shown = history.view(window, OFFERED)

    ids = [c.id for each in shown if isinstance(each, Response) for c in each.calls]
    assert ids == ["fd_2_1", "fd_2_2", "fd_2_3", "fd_3_1", "fd_5_1"]
    answered = [r.id for each in shown if isinstance(each, Results) for r in each.results]
    assert answered == ids


# --- the channel told in the view


def by_sms(row: dict) -> dict:
    return {**row, "channel": "sms"}


def moved(seq: int, moved_from: str, moved_to: str) -> list:
    """The update of a move leading to the entry `seq`."""
    made = Call(f"fd_{seq}_0", "channel_update", "{}")
    told = {"moved_from": moved_from, "moved_to": moved_to}
    return [Response(None, (made,)), Results((Result(made.id, made.name, told),))]


def a_turn_between_facts(channel: str) -> list[dict]:
    """A window of every kind of entry on one channel: two turns, the second one's choice shown in
    its call, and a fact between them."""
    rows = [
        said(1),
        run(2, step(call("get_trip"), text="Reading it.")),
        words(3),
        fact(4),
        said(5),
        record(6, "choice_awaiting", "Please confirm.", reference="QFREML-2", rank=3),
        run(7, step(call("propose_selection", answer={"selection": "set"}, records=[6]))),
        words(8),
        said(9),
    ]
    return [{**each, "channel": channel} for each in rows]


VIEW_ON_ONE_CHANNEL = [
    Said("message 1"),
    Response("Reading it.", (Call("fd_2_1", "get_trip", "{}"),)),
    Results((Result("fd_2_1", "get_trip", history.NOT_KEPT),)),
    Response("Noted.", ()),
    Response(None, (Call("fd_4_1", "booking_desk_update", '{"event": "booking.ProposalReady"}'),)),
    Results((Result("fd_4_1", "booking_desk_update", "Proposal QFREML-2 is ready."),)),
    Said("message 5"),
    Response(None, (Call("fd_7_1", "propose_selection", "{}"),)),
    Results(
        (
            Result(
                "fd_7_1",
                "propose_selection",
                {
                    "selection": "set",
                    "records": [{"record_type": "choice_awaiting", "text": "Please confirm."}],
                },
            ),
        )
    ),
    Response("Noted.", ()),
    Said("message 9"),
]


@pytest.mark.parametrize("channel", ["chat", "sms"])
def test_a_window_on_one_channel_holds_no_update_of_a_move(channel):
    """Its view is the log alone, whichever the channel: the channel stands in the prompt."""
    assert history.view(a_turn_between_facts(channel), OFFERED) == VIEW_ON_ONE_CHANNEL


def test_a_move_stands_before_the_entry_it_leads_to_and_names_both_channels():
    window = [said(1), words(2), by_sms(said(3)), by_sms(words(4)), said(5)]

    assert history.view(window, OFFERED) == [
        Said("message 1"),
        Response("Noted.", ()),
        *moved(3, "chat", "sms"),
        Said("message 3"),
        Response("Noted.", ()),
        *moved(5, "sms", "chat"),
        Said("message 5"),
    ]


VIEW_OF_FACT_2 = [
    Response(None, (Call("fd_2_1", "booking_desk_update", '{"event": "booking.ProposalReady"}'),)),
    Results((Result("fd_2_1", "booking_desk_update", "Proposal QFREML-2 is ready."),)),
]


def test_a_fact_told_on_the_chat_between_two_texts_stands_between_two_moves():
    shown = history.view([by_sms(said(1)), fact(2), by_sms(said(3))], OFFERED)

    assert shown == [
        Said("message 1"),
        *moved(2, "sms", "chat"),
        *VIEW_OF_FACT_2,
        *moved(3, "chat", "sms"),
        Said("message 3"),
    ]


def test_two_messages_waiting_on_two_channels_stand_on_the_two_sides_of_the_move():
    shown = history.view([said(1), by_sms(said(2))], OFFERED)

    assert shown == [Said("message 1"), *moved(2, "chat", "sms"), Said("message 2")]


def test_a_move_led_to_by_a_record_shown_in_its_call_stands_before_the_call():
    """The record of a choice stands in the log before its turn's calls, and is shown in their
    answer alone: the update stands before the first entry shown, never beside a hidden one."""
    window = [
        said(1),
        by_sms(record(2, "choice_awaiting", "Please confirm.", reference="QFREML-2", rank=3)),
        by_sms(run(3, step(call("propose_selection", answer={"selection": "set"}, records=[2])))),
        by_sms(said(4)),
    ]

    shown = history.view(window, OFFERED)

    assert shown[1:3] == moved(3, "chat", "sms")
    assert shown[3].calls[0].name == "propose_selection"
    assert [c.name for each in shown if isinstance(each, Response) for c in each.calls].count(
        "channel_update"
    ) == 1


MIXED = [
    said(1),
    by_sms(said(2)),
    by_sms(run(3, step(call("get_trip"), call("get_trip")), step(call("get_trip")))),
    by_sms(words(4)),
    fact(5),
    by_sms(fact(6)),
    said(7),
    by_sms(fact(8)),
]


def test_every_id_of_a_view_with_moves_is_unique_and_no_id_of_a_run_and_stable_on_a_rerun():
    """A run numbers its own calls by their place after the history's (`model.call_id`)."""
    shown = history.view(MIXED, OFFERED)

    ids = [c.id for each in shown if isinstance(each, Response) for c in each.calls]
    assert sum(id.endswith("_0") for id in ids) == 5
    sent = adapter.messages(shown)
    of_the_run = [model.call_id(sent, n) for n in range(3)]
    assert len({*ids, *of_the_run}) == len(ids) + len(of_the_run)
    assert not [id for id in ids if id.startswith("fd_call_")]
    answered = [r.id for each in shown if isinstance(each, Results) for r in each.results]
    assert answered == ids
    assert history.view([dict(each) for each in MIXED], OFFERED) == shown


@pytest.mark.parametrize("length", range(1, len(MIXED) + 1))
def test_a_view_opens_on_the_customers_words_and_ends_on_its_last_entry_whatever_the_moves(length):
    """No update stands first or last, so the framework's messages take each view: it ends in a
    request wherever a view of the same window with no move does."""
    window = MIXED[:length]
    shown = history.view(window, OFFERED)
    on_one = history.view([{**each, "channel": "chat"} for each in window], OFFERED)

    assert shown[0] == Said("message 1") and shown[-1] == on_one[-1]
    assert [each for each in shown if each in on_one] == on_one
    if isinstance(shown[-1], Response):
        with pytest.raises(ValueError, match="ends in a request"):
            adapter.messages(shown)
    else:
        assert len(adapter.messages(shown)) == len(shown)


def test_the_entry_of_each_kind_as_read_back():
    sent = [{"desk": "booking_desk", "request": "new_trip", "reference": None, "event_type": "e",
             "event_id": "i"}]  # fmt: skip
    made = run(4, step(call("get_trip", '{"trip_reference": "QFREML"}', None)))

    assert history.entry(said(1, "Hi.")) == {
        "seq": 1, "kind": "customer", "from": "customer", "channel": "chat",
        "at": said(1)["created_at"], "text": "Hi.",
    }  # fmt: skip
    assert history.entry(by_sms(said(1)))["channel"] == "sms"
    assert history.entry(words(2, "Ok.", sent))["sent"] == [
        {"desk": "booking_desk", "request": "new_trip", "reference": None}
    ]
    assert history.entry(fact(3))["from"] == "agency's system"
    assert history.entry(made)["calls"] == [
        {"name": "get_trip", "arguments": '{"trip_reference": "QFREML"}'}
    ]
    assert "text" not in history.entry(made) and history.entry(made)["channel"] == "chat"


def test_an_entry_read_as_neither_text_nor_calls_raises_when_read_back(monkeypatch):
    """The entries read back name the placements read as text; any other raises."""
    placed = {**messages.PLACEMENTS, "note": messages.Placement(True, "pictures", "nobody")}
    monkeypatch.setattr(messages, "PLACEMENTS", placed)

    with pytest.raises(ValueError, match="pictures"):
        history.entry(row(2, "note", direction="outbound"))


def test_the_view_and_the_window_import_no_framework():
    source = pathlib.Path(history.__file__).read_text()
    imported = {
        node.module if isinstance(node, ast.ImportFrom) else alias.name
        for node in ast.walk(ast.parse(source))
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    }
    assert not any((name or "").startswith(("pydantic_ai", "litellm")) for name in imported)


# --- one table of kinds, read by every reader

ROW_OF = {
    "customer": said(2, "Hello."),
    "agent": words(2, "Hi."),
    "record": record(2, "turn_failed", "Sorry."),
    "run": run(2, step(call("get_trip", '{"trip_reference": "QFREML"}', None))),
}

# What the view shows for each placement of `read_as`, by the type of its first item.
SHOWN_AS = {"user": Said, "words": Response, "record": Response, "calls": Response}


@pytest.mark.parametrize("kind", list(messages.PLACEMENTS))
def test_every_reader_places_an_entry_by_its_kinds_placement(kind):
    """The window, the view and the entries read back follow `messages.PLACEMENTS` for every
    kind of the class, `run` among them."""
    placement = messages.PLACEMENTS[kind]
    entry = ROW_OF[kind]

    shown = history.view([said(1), entry, said(3)], OFFERED)[1:-1]
    assert type(shown[0]) is SHOWN_AS[placement.read_as]
    if placement.read_as == "words":
        assert shown == [Response(entry["content"], ())]
    if placement.read_as == "record":
        assert [c.name for c in shown[0].calls] == [history.AGENCY_SYSTEM]
    if placement.read_as == "calls":
        assert [c.name for c in shown[0].calls] == ["get_trip"]
    assert history.entry(entry)["from"] == placement.author
    assert history.said(entry) == (placement.read_as == "user")


def test_every_kind_of_the_class_has_a_placement_and_an_unknown_kind_raises():
    kinds = set(typing.get_args(Message.model_fields["kind"].annotation))
    assert kinds == messages.PLACEMENTS.keys() == ROW_OF.keys()
    with pytest.raises(ValueError, match="no placement"):
        history.view([said(1), row(2, "note", direction="outbound"), said(3)], OFFERED)


def test_every_record_type_has_its_showing_and_an_unknown_type_raises():
    assert set(history.RECORDS_SHOWN) == set(typing.get_args(RecordType))
    assert set(history.RECORDS_SHOWN.values()) == {"desk_update", "system_or_its_call"}
    with pytest.raises(KeyError):
        history.view([said(1), record(2, "choice_doubted", "Hm."), said(3)], OFFERED)


def test_a_record_of_an_unknown_type_named_by_a_call_raises_too():
    """The type of every record is looked up, shown in a call or not."""
    doubted = record(3, "choice_doubted", "Hm.")
    made = run(2, step(call("propose_selection", answer={"selection": "set"}, records=[3])))

    with pytest.raises(KeyError):
        history.view([said(1), made, doubted, said(4)], OFFERED)


def test_a_fact_named_by_a_call_raises():
    """A fact is written from no call: one named by a call's records is a broken log."""
    made = run(2, step(call("propose_selection", answer={"selection": "set"}, records=[3])))

    with pytest.raises(ValueError, match="no call"):
        history.view([said(1), made, fact(3), said(4)], OFFERED)


def test_the_views_own_names_are_one_list_apart_from_every_tool():
    assert set(history.VIEWS_OWN) == {
        history.AGENCY_SYSTEM, history.CHANNEL, history.NOT_REPLAYED, *history.UPDATES.values()
    }  # fmt: skip
    assert not set(history.VIEWS_OWN) & set(agent.tools.tools)


def test_the_scripted_model_takes_every_call_which_may_stand_after_the_customers_message():
    """Each name of the view's own but the stub of the model's own call, which stands in a turn's
    entry, stored before the messages waiting: a name missing from the list would make a rule fit
    a turn or not by the order of a fact and a message."""
    assert set(scripted.LOG_CALLS) == set(history.VIEWS_OWN) - {history.NOT_REPLAYED}


@pytest.mark.parametrize("direction", ["inbound", "outbound"])
def test_a_row_with_no_kind_raises_at_every_reader(direction):
    """A row stored before `kind` is read by no reader, as an earlier volume is started anew:
    the view, the reading of the customer's words and the entries read back each raise."""
    older = row(2, None, direction=direction, content="Old words.")

    with pytest.raises(ValueError, match="no placement"):
        history.view([said(1), older, said(3)], OFFERED)
    with pytest.raises(ValueError, match="no placement"):
        history.said(older)
    with pytest.raises(ValueError, match="no placement"):
        history.entry(older)


def test_a_fact_is_shown_by_its_records_desk_and_a_fact_with_no_desk_raises():
    support = record(
        2, "fact_received", "Refunded.", event_type="support.SupportTicketResolved",
        event_id="e-2", desk="support_desk",
    )  # fmt: skip
    older = fact(3)
    del older["desk"]

    shown = history.view([said(1), support, said(4)], OFFERED)

    assert [each.calls[0].name for each in shown if isinstance(each, Response)] == [
        "support_desk_update"
    ]
    with pytest.raises(KeyError):
        history.view([said(1), older, said(4)], OFFERED)


def test_a_record_of_a_choice_named_by_no_call_is_the_agency_systems():
    """A record of a choice stored by an earlier build, with no `run` entry naming it."""
    awaiting = record(2, "choice_awaiting", "Please confirm.", reference="QFREML-2", rank=3)

    shown = history.view([said(1), awaiting, said(3)], OFFERED)

    assert shown[1].calls[0].name == history.AGENCY_SYSTEM
    assert shown[2].results[0].content == {
        "record_type": "choice_awaiting",
        "text": "Please confirm.",
    }
