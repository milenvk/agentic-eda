"""The webhook, the entries sent to a phone, and the two routes of the mock handset, on in-memory
ports."""

import json
import logging
from pathlib import Path

import pytest
import uvicorn
from agentic_eda.broker import InvalidEventFormat
from agentic_eda.delivery import delivering
from agentic_eda.publishing import derived_id, publish_fact
from conftest import ANNA, DAVID
from sms_channel import app as served
from travel_agency.events.customer import SmsFrontDeskSent

SENT = "customer.SmsCustomerSent"
PHONE = ANNA["phone"]
TEXT = {"message_id": "m-1", "from_phone": PHONE, "text": "Make it five nights."}
UNKNOWN = "+14155550199"
REFUSED = {
    "accepted": False,
    "reply": "This number is for registered Travel Agency customers only.",
}


def id_of(phone: str, message_id: str) -> str:
    return derived_id("SmsChannel", f"{phone}:{message_id}", SENT, 0)


# --- the webhook


async def test_a_registered_numbers_text_is_published_keyed_by_its_customer(client, broker):
    answer = await client.post("/webhooks/sms", json=TEXT)

    assert (answer.status_code, answer.json()) == (200, {"accepted": True})
    (event,) = broker.published
    assert (event.type, event.source, event.partitionkey) == (SENT, "SmsChannel", "1")
    assert event.data == {"customer_id": 1, **TEXT}
    assert event.id == event.correlationid == id_of(PHONE, "m-1")
    assert event.time is not None


async def test_an_unknown_numbers_text_is_answered_and_is_no_event_and_no_row(
    client, broker, stored, caplog
):
    """The answer is the gateway's success, so it does not deliver the text again. The log names
    neither the number whole nor the words."""
    before = len(stored.customers.rows), len(stored.messages.rows)
    with caplog.at_level(logging.INFO):
        answer = await client.post("/webhooks/sms", json={**TEXT, "from_phone": UNKNOWN})

    assert (answer.status_code, answer.json()) == (200, REFUSED)
    assert broker.published == []
    assert (len(stored.customers.rows), len(stored.messages.rows)) == before
    (line,) = [r.getMessage() for r in caplog.records if r.name == "SmsChannel"]
    assert line == "a text of a number of no customer, ending in 99, is refused"


async def test_a_text_handed_over_twice_is_one_event_id_and_each_phone_has_its_own(client, broker):
    for phone in (PHONE, PHONE, DAVID["phone"]):
        await client.post("/webhooks/sms", json={**TEXT, "from_phone": phone})

    ids = [event.id for event in broker.published]
    assert ids[0] == ids[1] == id_of(PHONE, "m-1")
    assert ids[2] == id_of(DAVID["phone"], "m-1") != ids[0]


@pytest.mark.parametrize("written", ["+1 (415) 555-0101", "+1.415.555.0101", "+1 415/555-0101"])
async def test_a_number_written_with_separators_is_the_same_number(client, broker, written):
    answer = await client.post("/webhooks/sms", json={**TEXT, "from_phone": written})

    assert answer.json() == {"accepted": True}
    (event,) = broker.published
    assert (event.data["from_phone"], event.id) == (PHONE, id_of(PHONE, "m-1"))


@pytest.mark.parametrize(
    "field, value",
    [
        ("from_phone", "14155550101"),  # no country's `+`
        ("from_phone", "+1415555"),  # 7 digits
        ("from_phone", "+1415555010112345"),  # 16 digits
        ("from_phone", "+1415555010a"),
        ("from_phone", "+١٤١٥٥٥٥٠١٠١"),  # digits of another script
        ("text", ""),
        ("text", "Lisbon \x00"),
        ("text", "Lisbon \ud83d"),
        ("message_id", ""),
    ],
    ids=["no plus", "7 digits", "16 digits", "a letter", "other digits", "no words", "U+0000",
         "a surrogate", "no id"],
)  # fmt: skip
async def test_a_text_out_of_form_is_refused_naming_its_field_and_never_its_value(
    client, broker, field, value
):
    body = json.dumps({**TEXT, field: value})  # in ASCII, a lone surrogate escaped
    answer = await client.post(
        "/webhooks/sms", content=body, headers={"content-type": "application/json"}
    )

    assert answer.status_code == 422
    (error,) = answer.json()["detail"]
    assert set(error) == {"loc", "msg"} and error["loc"] == ["body", field]
    assert broker.published == []


@pytest.mark.parametrize("phone", ["+12345678", "+123456789012345"], ids=["8", "15"])
async def test_a_number_of_8_and_of_15_digits_is_taken(client, stored, broker, phone):
    await stored.customer({"customer_id": 3, "phone": phone, "full_name": "Eva"})
    answer = await client.post("/webhooks/sms", json={**TEXT, "from_phone": phone})
    assert answer.json() == {"accepted": True}


# --- an entry sent to a phone


async def told(broker, seq: int, kind: str = "record") -> None:
    """The Front Desk's event of an entry stored for Anna, its text as joined by the Front
    Desk."""
    fact = SmsFrontDeskSent(customer_id=1, seq=seq, to_phone=PHONE, text="joined", kind=kind)
    await publish_fact(broker, "FrontDesk", fact, {"correlationid": "flow-1"}, id=f"told-{seq}")
    await broker.settled()


def lines(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == "SmsChannel"]


@pytest.fixture
async def subscribed(opened, broker, caplog):
    """The channel's handler on the broker, delivering, and its log kept."""
    caplog.set_level(logging.INFO)
    await served.subscribe(broker)
    async with delivering(broker):
        yield


async def test_an_entry_is_sent_rendered_from_its_row_each_segment_a_line_of_the_log(
    subscribed, broker, stored, caplog
):
    parts = [
        {"text": "A question about your trip:", "quoted_from": None},
        {"text": " ".join(["Would other dates do?"] * 7), "quoted_from": "booking_desk"},
    ]
    await stored.message(5, "record", "joined", parts=parts)
    await told(broker, 5)

    assert broker.failed == [] and broker.unprocessable == []
    first, second = lines(caplog)
    start = f"sent to {PHONE} from 'Travel Agency records': "
    assert first.startswith(f"{start}'1/2 A question about your trip:\\n\"Would other dates do?")
    assert second.startswith(f"{start}'2/2 ") and second.endswith("do?\"'")


async def test_an_entry_of_the_front_desks_words_comes_from_its_own_sender(
    subscribed, broker, stored, caplog
):
    await stored.message(6, "agent", "Noted.", sent=[])
    await told(broker, 6, kind="agent")

    assert lines(caplog) == [f"sent to {PHONE} from 'Travel Agency front desk': 'Noted.'"]


async def test_an_entry_with_no_row_by_sms_fails_and_one_with_its_row_is_sent(
    subscribed, broker, stored, caplog
):
    """Another channel's entry under the same `seq` is no entry of this one."""
    await stored.message(7, "agent", "On the chat.", sent=[], channel="chat")
    await told(broker, 7, kind="agent")

    ((failed, _),) = broker.failed
    assert failed.id == "told-7"
    assert [line for line in lines(caplog) if line.startswith("sent")] == []

    await stored.message(8, "agent", "By SMS.", sent=[])
    await told(broker, 8, kind="agent")
    assert [line for line in lines(caplog) if line.startswith("sent")] == [
        f"sent to {PHONE} from 'Travel Agency front desk': 'By SMS.'"
    ]


async def test_an_event_holding_no_message_is_an_invalid_event(subscribed, broker):
    data = {"customer_id": 1}
    await broker.publish("customer.SmsFrontDeskSent", "FrontDesk", data, id="told-9")
    await broker.settled()

    ((event, error),) = broker.unprocessable
    assert event.id == "told-9" and isinstance(error, InvalidEventFormat)


# --- the stored entries, and the mock handset


async def test_a_phones_messages_are_its_customers_entries_by_sms_alone_by_seq(client, stored):
    await stored.message(1, "customer", "A long text. " * 20, channel="sms")
    await stored.message(4, "agent", "Noted. " * 30, sent=[])
    await stored.message(3, "record", "joined", parts=[{"text": "Your trip is open."}])
    await stored.message(5, "customer", "On the chat.", channel="chat")
    await stored.message(6, "agent", "Read on the chat.", channel="chat", sent=[])
    await stored.message(1, "customer", "David's.", customer_id=2)

    answer = await client.get(f"/phones/{PHONE}/messages")

    assert answer.status_code == 200
    said, record, words = answer.json()["messages"]
    assert said == {"seq": 1, "kind": "customer", "segments": ["A long text. " * 20]}
    assert record == {
        "seq": 3,
        "kind": "record",
        "sender": "Travel Agency records",
        "segments": ["Your trip is open."],
    }
    assert (words["seq"], words["sender"]) == (4, "Travel Agency front desk")
    assert [segment[:4] for segment in words["segments"]] == ["1/2 ", "2/2 "]


async def test_the_front_desks_words_hold_each_request_sent_by_the_turn_as_fields(client, stored):
    """The fields behind the line of requests, so a reader of the route reads no text for them. A
    turn sending nothing says so by an empty list; a record and a customer's text have no list."""
    change = {"desk": "booking_desk", "request": "trip_change", "reference": "4SZLCW"}
    await stored.message(1, "customer", "A day later, please.")
    await stored.message(2, "agent", "Noted.", sent=[{**change, "event_id": "event-1"}])
    await stored.message(3, "record", "joined", parts=[{"text": "The change, as sent."}])
    await stored.message(4, "agent", "Which day?", sent=[])

    answer = await client.get(f"/phones/{PHONE}/messages")

    said, sending, record, asking = answer.json()["messages"]
    assert (sending["sent"], asking["sent"]) == ([change], [])
    assert "sent" not in said and "sent" not in record


async def test_a_turns_calls_are_shown_on_no_route_and_sent_to_no_phone(
    client, subscribed, broker, stored, caplog
):
    """The row's own kind hides it, though an event announced it."""
    await stored.message(2, "run", "", steps=[{"text": None, "calls": []}])
    await told(broker, 2)

    assert broker.failed == []
    assert lines(caplog) == []
    assert (await client.get(f"/phones/{PHONE}/messages")).json() == {"messages": []}

    await stored.message(3, "agent", "Noted.", sent=[])
    await told(broker, 3, kind="agent")
    assert len(lines(caplog)) == 1
    assert len((await client.get(f"/phones/{PHONE}/messages")).json()["messages"]) == 1


async def test_the_latest_rows_are_read_and_a_hidden_one_counts_among_them(client, stored):
    await stored.message(1, "customer", "First.")
    await stored.message(2, "run", "", steps=[])
    await stored.message(3, "agent", "Noted.", sent=[])

    async def seqs(last: int) -> list[int]:
        answer = await client.get(f"/phones/{PHONE}/messages", params={"last": last})
        return [each["seq"] for each in answer.json()["messages"]]

    assert (await seqs(3), await seqs(2)) == ([1, 3], [3])


async def test_the_messages_of_a_number_of_no_customer_or_out_of_form_are_refused(client):
    assert (await client.get(f"/phones/{UNKNOWN}/messages")).status_code == 404
    assert (await client.get("/phones/anna/messages")).status_code == 422


async def test_the_feed_is_one_page_for_every_phone(client):
    answer = await client.get("/feed", params={"phone": PHONE})
    assert answer.status_code == 200
    assert answer.headers["content-type"].startswith("text/html")
    assert PHONE not in answer.text.split("<script>")[0]


def test_the_server_logs_no_line_for_a_request():
    """The image's own command, read by uvicorn: the address of a request holds a phone number."""
    (command,) = [
        json.loads(line.removeprefix("CMD "))
        for line in (Path(__file__).parents[1] / "Dockerfile").read_text().splitlines()
        if line.startswith("CMD ")
    ]
    assert command[0] == "uvicorn"
    settings = uvicorn.main.make_context("uvicorn", command[1:]).params
    assert settings["access_log"] is False
