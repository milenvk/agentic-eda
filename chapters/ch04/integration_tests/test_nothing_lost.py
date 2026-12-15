"""Nothing lost and nothing told twice, read at the end of a phase from the audit record
and the Front Desk's table of messages: every customer's message stored once and answered once,
every fact of a stored message's workflow told once, every `seq` once with no gap, and every
message's row at version 1, since a message is never committed again.
"""

import pytest
import records
from records import nothing_lost_and_nothing_told_twice
from travel_agency import event_types

pytestmark = pytest.mark.nothing_lost


def test_nothing_is_lost_and_nothing_is_told_twice():
    assert nothing_lost_and_nothing_told_twice() == []


def one_turn(*entries: tuple) -> tuple[list[dict], list[tuple[dict, int]]]:
    """A customer's message, its receipt, and its turn's entries, each a kind, a record's type
    and the cause of a choice ended: the events of the audit record and the rows of the
    store."""
    events = [
        {"type": event_types.CHAT_CUSTOMER_SENT, "id": "m1", "correlationid": "chat-1",
         "data": {"customer_id": 1}},
        {"type": event_types.CHAT_CUSTOMER_RECEIVED, "id": "r1", "causationid": "m1",
         "correlationid": "chat-1", "data": {"customer_id": 1, "seq": 1}},
    ]  # fmt: skip
    rows = [({"seq": 1, "direction": "inbound", "correlation_id": "chat-1", "kind": "customer"}, 1)]
    for seq, (kind, record_type, *cause) in enumerate(entries, start=2):
        events.append(
            {"type": event_types.CHAT_FRONT_DESK_SENT, "id": f"t{seq}", "causationid": "r1",
             "correlationid": "chat-1", "data": {"customer_id": 1, "seq": seq, "kind": kind}}
        )  # fmt: skip
        row = {"seq": seq, "direction": "outbound", "correlation_id": "chat-1", "kind": kind}
        if record_type:
            row = {**row, "record_type": record_type, **({"cause": cause[0]} if cause else {})}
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
        ([("record", "choice_sent")], ["m1: 0 entries of words"]),
        ([("agent", None), ("agent", None)], ["m1: 2 entries of words"]),
        ([("record", "choice_ended", "later_entry"), ("agent", None)], []),
        ([("record", "choice_ended", "later_entry"), ("record", "turn_failed")], []),
        ([("record", "choice_ended", "replaced"), ("record", "turn_failed")], [BESIDE_ONE]),
        ([("record", "choice_ended", "later_entry"), ("record", "turn_failed"), ("agent", None)],
         [BESIDE_ONE]),
    ],
    ids=["words", "a record and words", "failed alone", "failed beside words",
         "failed beside a record", "no words", "words twice", "an ending and words",
         "failed beside an ending", "failed beside a choice replaced",
         "failed beside an ending and words"],
)  # fmt: skip
def test_a_turns_entries_are_its_words_or_the_record_of_the_turn_failed_alone(
    monkeypatch, entries, breaches
):
    """The check itself, on an audit record and a store made here: one entry of the model's
    words, or the record of the turn failed beside nothing but the record of a choice it ended,
    and never that record beside another."""
    events, rows = one_turn(*entries)
    read_from(monkeypatch, events, rows)

    assert nothing_lost_and_nothing_told_twice() == breaches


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
        row = {"seq": seq, "direction": "outbound", "correlation_id": "chat-1", "kind": kind}
        row = {**row, "record_type": record_type, **({"cause": cause[0]} if cause else {})}
        rows.append((row, 1))
    read_from(monkeypatch, events, rows)

    assert nothing_lost_and_nothing_told_twice() == breaches
