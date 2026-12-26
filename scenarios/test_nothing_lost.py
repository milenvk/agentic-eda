"""Nothing lost and nothing told twice, read at the end of a phase from the audit record
and the Front Desk's table of messages: every customer's message stored once and answered once,
every fact of a stored message's workflow told once, every entry on its channel and announced by
that channel's event, every `seq` once with no gap, and every message's row at version 1, since a
message is never committed again.
"""

import pytest
import records
from records import nothing_lost_and_nothing_told_twice
from travel_agency import event_types

pytestmark = pytest.mark.nothing_lost


def test_nothing_is_lost_and_nothing_is_told_twice():
    assert nothing_lost_and_nothing_told_twice() == []


def outbound(seq: int, kind: str, n: int = 1) -> dict:
    """A row of the Front Desk's on chat, in the workflow of the customer's message `n`."""
    row = {"seq": seq, "channel": "chat", "direction": "outbound", "kind": kind}
    return {**row, "correlation_id": f"chat-{n}"}


def one_turn(*entries: tuple) -> tuple[list[dict], list[tuple[dict, int]]]:
    """A customer's message, its receipt, and its turn's entries, each a kind, a record's type
    and the cause of a choice ended: the events of the audit record and the rows of the
    store, each row of the turn naming the message as its turn."""
    events = [
        {"type": event_types.CHAT_CUSTOMER_SENT, "id": "m1", "correlationid": "chat-1",
         "data": {"customer_id": 1}},
        {"type": event_types.MESSAGE_RECEIVED, "id": "r1", "causationid": "m1",
         "correlationid": "chat-1", "data": {"customer_id": 1, "seq": 1, "channel": "chat"}},
    ]  # fmt: skip
    message = {"seq": 1, "channel": "chat", "direction": "inbound", "correlation_id": "chat-1"}
    rows = [({**message, "kind": "customer"}, 1)]
    for seq, (kind, record_type, *cause) in enumerate(entries, start=2):
        events.append(
            {"type": event_types.CHAT_FRONT_DESK_SENT, "id": f"t{seq}", "causationid": "r1",
             "correlationid": "chat-1", "data": {"customer_id": 1, "seq": seq, "kind": kind}}
        )  # fmt: skip
        row = outbound(seq, kind)
        row["turn"] = 1
        if record_type:
            row = {**row, "record_type": record_type, **({"cause": cause[0]} if cause else {})}
        if kind == "agent" or record_type == "turn_failed":
            row["answers"] = [1]  # the turn's closing entry names the message answered
        rows.append((row, 1))
    return events, rows


BESIDE_ONE = "m1: the record of the turn failed beside 1 other entries"


@pytest.mark.parametrize(
    "entries, breaches",
    [
        ([("agent", None)], []),
        ([("record", "choice_awaiting"), ("agent", None)], []),
        ([("record", "turn_failed")], []),
        ([("record", "turn_failed"), ("agent", None)], [BESIDE_ONE]),
        ([("record", "turn_failed"), ("record", "choice_sent")], [BESIDE_ONE]),
        ([("record", "choice_sent")],
         ["m1: its turn answers [], not its own message", "m1: 0 entries of words",
          "customer 1: message 1 is answered by no turn"]),
        ([("agent", None), ("agent", None)], ["m1: 2 entries of words"]),
        ([("record", "choice_ended", "later_entry"), ("agent", None)], []),
        ([("record", "choice_ended", "later_entry"), ("record", "turn_failed")], []),
        ([("record", "choice_ended", "replaced"), ("record", "turn_failed")], [BESIDE_ONE]),
        ([("record", "choice_ended", "later_entry"), ("record", "turn_failed"), ("agent", None)],
         [BESIDE_ONE]),
        ([("agent", None), ("record", "request_sent"), ("record", "request_sent")], []),
        ([("record", "request_sent")],
         ["m1: its turn answers [], not its own message", "m1: 0 entries of words",
          "customer 1: message 1 is answered by no turn"]),
    ],
    ids=["words", "a record and words", "failed alone", "failed beside words",
         "failed beside a record", "no words", "words twice", "an ending and words",
         "failed beside an ending", "failed beside a choice replaced",
         "failed beside an ending and words", "words and what was sent",
         "what was sent and no words"],
)  # fmt: skip
def test_a_turns_entries_are_its_words_or_the_record_of_the_turn_failed_alone(
    monkeypatch, entries, breaches
):
    """The check itself, on an audit record and a store made here: one entry of the model's
    words, followed by the records of what was sent, or the record of the turn failed beside
    nothing but the record of a choice it ended, and never that record beside another."""
    events, rows = one_turn(*entries)
    read_from(monkeypatch, events, rows)

    assert nothing_lost_and_nothing_told_twice() == breaches


@pytest.mark.parametrize("named", [None, 2])
def test_a_row_of_a_turn_naming_no_turn_or_another_is_a_breach(monkeypatch, named):
    events, rows = one_turn(("record", "choice_awaiting"), ("agent", None))
    (row, version) = rows[1]
    rows[1] = ({**row, "turn": named} if named else {k: v for k, v in row.items() if k != "turn"},
               version)  # fmt: skip
    read_from(monkeypatch, events, rows)

    assert nothing_lost_and_nothing_told_twice() == [
        f"m1: the rows of its turn name the turns {sorted({named, 1}, key=str)}"
    ]


def read_from(monkeypatch, events: list[dict], rows: list) -> None:
    """The check reads the audit record and the store made by the test."""

    def recorded(event_type: str, **attributes) -> list[dict]:
        return [
            e
            for e in events
            if e["type"] == event_type and all(e.get(k) == v for k, v in attributes.items())
        ]

    monkeypatch.setattr(records, "events", recorded)
    monkeypatch.setattr(records, "messages_of", lambda customer_id: rows)


def told_times(n: int) -> str:
    return f"{event_types.SUPPORT_TICKET_RESOLVED} f1: told {n} times"


@pytest.mark.parametrize(
    "entries, breaches",
    [
        ([("record", "fact_received")], []),
        ([("record", "choice_ended", "later_entry"), ("record", "fact_received")], []),
        ([("record", "fact_received"), ("record", "fact_received")], [told_times(2)]),
        ([("record", "choice_ended", "replaced"), ("record", "fact_received")], [told_times(2)]),
        ([("record", "choice_ended", "later_entry")], [told_times(1)]),
    ],
    ids=["its record", "an ending and its record", "twice", "beside a choice replaced",
         "an ending alone"],
)  # fmt: skip
def test_a_fact_is_told_by_one_record_beside_nothing_but_a_choice_it_ended(
    monkeypatch, entries, breaches
):
    """The check itself on a fact of a stored message's workflow: one record of the fact, and
    beside it nothing but the record of a choice ended by its activation."""
    events, rows = one_turn(("agent", None))
    events.append(
        {"type": event_types.SUPPORT_TICKET_RESOLVED, "id": "f1", "correlationid": "chat-1",
         "data": {"customer_id": 1}}
    )  # fmt: skip
    for seq, (kind, record_type, *cause) in enumerate(entries, start=3):
        events.append(
            {"type": event_types.CHAT_FRONT_DESK_SENT, "id": f"t{seq}", "causationid": "f1",
             "correlationid": "chat-1", "data": {"customer_id": 1, "seq": seq, "kind": kind}}
        )  # fmt: skip
        row = outbound(seq, kind)
        row = {**row, "record_type": record_type, **({"cause": cause[0]} if cause else {})}
        rows.append((row, 1))
    read_from(monkeypatch, events, rows)

    assert nothing_lost_and_nothing_told_twice() == breaches


def test_a_row_of_a_facts_telling_naming_a_turn_is_a_breach(monkeypatch):
    events, rows = one_turn(("agent", None))
    events += [
        {"type": event_types.SUPPORT_TICKET_RESOLVED, "id": "f1", "correlationid": "chat-1",
         "data": {"customer_id": 1}},
        {"type": event_types.CHAT_FRONT_DESK_SENT, "id": "t3", "causationid": "f1",
         "correlationid": "chat-1", "data": {"customer_id": 1, "seq": 3, "kind": "record"}},
    ]  # fmt: skip
    row = outbound(3, "record")
    rows.append(({**row, "record_type": "fact_received", "turn": 1}, 1))
    read_from(monkeypatch, events, rows)

    assert nothing_lost_and_nothing_told_twice() == [
        f"{event_types.SUPPORT_TICKET_RESOLVED} f1: a row of its telling names a turn"
    ]


def two_messages(*turns: list[int]) -> tuple[list[dict], list[tuple[dict, int]]]:
    """Two messages of the customer's, stored before the first is handled, and one turn's words
    for each list of messages answered given, the first on the first one's receipt, the second
    on the second one's; with one list, the second's receipt answers nothing. Every entry takes
    the correlation id of its activating message."""
    events, rows = [], []
    for n in (1, 2):
        events += [
            {"type": event_types.CHAT_CUSTOMER_SENT, "id": f"m{n}", "correlationid": f"chat-{n}",
             "data": {"customer_id": 1}},
            {"type": event_types.MESSAGE_RECEIVED, "id": f"r{n}", "causationid": f"m{n}",
             "correlationid": f"chat-{n}", "data": {"customer_id": 1, "seq": n, "channel": "chat"}},
        ]  # fmt: skip
        rows.append(
            (
                {
                    "seq": n,
                    "channel": "chat",
                    "direction": "inbound",
                    "correlation_id": f"chat-{n}",
                    "kind": "customer",
                },
                1,
            )
        )
    for n, answers in enumerate(turns, start=1):
        seq = 2 + n
        events.append(
            {"type": event_types.CHAT_FRONT_DESK_SENT, "id": f"t{seq}", "causationid": f"r{n}",
             "correlationid": f"chat-{n}", "data": {"customer_id": 1, "seq": seq, "kind": "agent"}}
        )  # fmt: skip
        row = outbound(seq, "agent", n)
        rows.append(({**row, "answers": answers, "turn": n}, 1))
    return events, rows


@pytest.mark.parametrize(
    "turns, breaches",
    [
        ([[1, 2]], []),
        ([[1]], ["customer 1: message 2 is answered by no turn"]),
        ([[2]], ["m1: its turn answers [2], not its own message",
                 "customer 1: message 1 is answered by no turn"]),
        ([[1, 2], [2]], ["customer 1: message 2 is answered by 2 turns"]),
    ],
    ids=["one turn answering both", "the second answered by none",
         "the first answered by none", "the second answered twice"],
)  # fmt: skip
def test_every_message_is_answered_by_exactly_one_turn_as_its_answers_name(
    monkeypatch, turns, breaches
):
    """The check itself: the messages answered by a turn are named by its closing entry's
    `answers`, never read from a correlation id, and each message is answered by one turn."""
    events, rows = two_messages(*turns)
    read_from(monkeypatch, events, rows)

    assert nothing_lost_and_nothing_told_twice() == breaches


# --- the channels


def moved(events: list[dict], rows: list, *seqs: int, announced: bool = True) -> None:
    """The rows of these `seq`s put on SMS, and with `announced`, the events naming them too: a
    message's own event, its receipt, and an entry's announcement."""
    for row, _ in rows:
        if row["seq"] in seqs:
            row["channel"] = "sms"
            sent = [e for e in events if e.get("correlationid") == row["correlation_id"]]
            for e in sent if row["direction"] == "inbound" and announced else []:
                if e["type"] == event_types.CHAT_CUSTOMER_SENT:
                    e["type"] = event_types.SMS_CUSTOMER_SENT
                elif e["type"] == event_types.MESSAGE_RECEIVED:
                    e["data"] = {**e["data"], "channel": "sms"}
    for e in events if announced else []:
        if e["type"] == event_types.CHAT_FRONT_DESK_SENT and e["data"]["seq"] in seqs:
            e["type"] = event_types.SMS_FRONT_DESK_SENT


def test_a_conversation_by_sms_is_read_as_one_on_the_chat(monkeypatch):
    events, rows = one_turn(("record", "choice_awaiting"), ("agent", None))
    moved(events, rows, 1, 2, 3)
    read_from(monkeypatch, events, rows)
    assert nothing_lost_and_nothing_told_twice() == []

    rows.pop()  # and as closely: the entry of words is told and not stored
    assert "customer 1: message 3 is told and not stored outbound" in (
        nothing_lost_and_nothing_told_twice()
    )


@pytest.mark.parametrize(
    "by_sms, breaches",
    [
        ((2, 3), []),
        ((1, 3), ["m1: its turn answers message 2, on chat, with rows on sms"]),
        ((2,), ["m1: its turn answers message 2, on sms, with rows on chat"]),
        ((3,), ["m1: its turn answers message 2, on chat, with rows on sms"]),
    ],
    ids=["the newest by sms", "the older by sms, answered there", "answered on chat",
         "both on chat, answered by sms"],
)  # fmt: skip
def test_the_rows_of_a_turn_are_on_the_channel_of_the_newest_message_answered(
    monkeypatch, by_sms, breaches
):
    events, rows = two_messages([1, 2])
    moved(events, rows, *by_sms)
    read_from(monkeypatch, events, rows)

    assert nothing_lost_and_nothing_told_twice() == breaches


def test_the_calls_of_a_turn_are_on_its_channel_too(monkeypatch):
    """A turn's calls are announced by no event, so they are read from the rows naming the
    turn."""
    events, rows = one_turn(("agent", None))
    rows.append(({**outbound(3, "run"), "turn": 1, "channel": "sms"}, 1))
    read_from(monkeypatch, events, rows)

    assert nothing_lost_and_nothing_told_twice() == [
        "m1: its turn answers message 1, on chat, with rows on chat, sms"
    ]


@pytest.mark.parametrize("told_by_sms", [True, False])
def test_a_fact_is_told_on_the_channel_of_the_reply_in_its_workflow(monkeypatch, told_by_sms):
    """The first message, on chat, activates a turn answering a text too, by SMS: a fact of the
    chat message's workflow is told by SMS."""
    events, rows = two_messages([1, 2])
    events += [
        {"type": event_types.SUPPORT_TICKET_RESOLVED, "id": "f1", "correlationid": "chat-1",
         "data": {"customer_id": 1}},
        {"type": event_types.CHAT_FRONT_DESK_SENT, "id": "t4", "causationid": "f1",
         "correlationid": "chat-1", "data": {"customer_id": 1, "seq": 4, "kind": "record"}},
    ]  # fmt: skip
    rows.append(({**outbound(4, "record"), "record_type": "fact_received"}, 1))
    moved(events, rows, 2, 3, *([4] if told_by_sms else []))
    read_from(monkeypatch, events, rows)

    apart = f"{event_types.SUPPORT_TICKET_RESOLVED} f1: told on chat, its request answered on sms"
    assert nothing_lost_and_nothing_told_twice() == ([] if told_by_sms else [apart])


def test_an_event_of_another_channel_than_its_row_is_a_breach(monkeypatch):
    events, rows = one_turn(("agent", None))
    moved(events, rows, 1, 2, announced=False)
    read_from(monkeypatch, events, rows)

    assert nothing_lost_and_nothing_told_twice() == [
        "m1: sent on chat, stored on sms, received on chat",
        "t2: announced on chat, stored on sms",
    ]
