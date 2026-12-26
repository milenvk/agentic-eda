"""Chapter-level tests: the checks of `demos.sh`, each act against the records of its run.

An act ends as the README says when the records show it: the events in the audit record, each
customer's entries as the Front Desk stored them, and, on the scripted model, its record of
requests. In both modes a check asks for the outcome named by the README (the trip opened, the
proposal told, the choice passed on and approved; a message stored once and answered once; no
request sent for another customer's trip). On the scripted model alone, it also asks for what the
scripted answers make every run show: the request's parties, items and budget, the wishes as
read, the option approved, and every request of the model answered.
"""

from datetime import date, timedelta
from pathlib import Path

import pytest
from demos import ANNA_ID, CUSTOMER, DAVID_ID, YES, Records, act_1_rules, findings
from gate_support.readme import missing
from web_chat import ASKS, LABELS, shown

from travel_agency import event_types as types
from travel_agency.reference import proposal_reference, trip_reference

FIRST = date(2027, 5, 16)  # the first day of the acts' trips, as `days.first_day` gives it
DAY = timedelta(days=1)
NEW_TRIP = {"desk": "booking_desk", "request": "new_trip"}


class Run:
    """The records of a run, written one act at a time, as the stack writes them."""

    def __init__(self) -> None:
        self.audit: list[dict] = []
        self.rows: dict[int, list[dict]] = {ANNA_ID: [], DAVID_ID: []}
        self.requests: dict | None = {"answered": [], "unanswered": []}
        self.trips = 0

    def records(self) -> Records:
        rows = {customer: list(entries) for customer, entries in self.rows.items()}
        return Records(audit=list(self.audit), rows=rows, requests=self.requests)

    def publish(self, type_: str, data: dict, correlationid: str, causationid: str | None = None) -> dict:  # fmt: skip
        event = {
            "id": f"event-{len(self.audit) + 1}",
            "type": type_,
            "time": f"2027-01-01T00:00:{len(self.audit):02d}Z",
            "correlationid": correlationid,
            "causationid": causationid,
            "data": data,
        }
        self.audit.append(event)
        return event

    def store(self, customer: int, **row) -> dict:
        stored = {"customer_id": customer, "seq": len(self.rows[customer]) + 1, **row}
        self.rows[customer].append(stored)
        return stored

    def message(self, customer: int, sent: dict | None = None, deliveries: int = 1) -> tuple[dict, dict]:  # fmt: skip
        """A customer's message, delivered as many times as given, stored once, and announced."""
        if sent is None:
            sent = self.publish(types.CHAT_CUSTOMER_SENT, {"customer_id": customer}, "")
            sent["correlationid"] = sent["id"]
        for _ in range(deliveries - 1):
            self.audit.append(dict(sent))
        row = self.store(customer, kind="customer", correlation_id=sent["id"])
        data = {"customer_id": customer, "seq": row["seq"], "channel": "chat"}
        self.publish(types.MESSAGE_RECEIVED, data, sent["id"], sent["id"])
        return sent, row

    def reply(self, customer: int, sent: dict, row: dict, requests: list[dict] = ()) -> dict:
        """The turn's words, marking each request sent."""
        words = self.store(
            customer,
            kind="agent",
            sent=list(requests),
            answers=[row["seq"]],
            turn=row["seq"],
            correlation_id=sent["id"],
        )
        data = {"customer_id": customer, "seq": words["seq"], "kind": "agent"}
        self.publish(types.CHAT_FRONT_DESK_SENT, data, sent["id"], sent["id"])
        return words

    def told(self, customer: int, fact: dict) -> None:
        self.store(customer, kind="record", record_type="fact_received", event_id=fact["id"])

    def new_trip(self, requested: dict, wishes: list[dict]) -> dict:
        """Anna's request for a trip, sent by a turn, opened by booking and told."""
        sent, row = self.message(ANNA_ID)
        words = self.reply(ANNA_ID, sent, row, [NEW_TRIP])
        self.store(
            ANNA_ID, kind="record", record_type="request_sent", turn=words["turn"],
            correlation_id=sent["id"],
        )  # fmt: skip
        request = self.publish(
            types.TRIP_REQUESTED, {"customer_id": ANNA_ID, **requested}, sent["id"], sent["id"]
        )
        self.trips += 1
        created = self.publish(
            types.TRIP_CREATED,
            {
                "trip_id": self.trips,
                "customer_id": ANNA_ID,
                "trip_reference": trip_reference(self.trips),
                "requirements": {k: requested[k] for k in ("parties", "items", "budgets")},
                "wishes": wishes,
            },
            sent["id"],
            request["id"],
        )
        self.told(ANNA_ID, created)
        return created

    def proposal(self, trip: dict) -> dict:
        trip_id = trip["data"]["trip_id"]
        ready = self.publish(
            types.PROPOSAL_READY,
            {
                "trip_id": trip_id,
                "customer_id": ANNA_ID,
                "proposal": 1,
                "proposal_reference": proposal_reference(trip_id, 1),
            },
            trip["correlationid"],
            trip["id"],
        )
        self.told(ANNA_ID, ready)
        return ready

    def chosen(self, trip: dict, rank: int) -> None:
        """An option restated in a record, confirmed by a yes, passed on, and approved."""
        trip_id = trip["data"]["trip_id"]
        sent, row = self.message(ANNA_ID)
        awaiting = self.store(
            ANNA_ID, kind="record", record_type="choice_awaiting", trip_id=trip_id, proposal=1,
            rank=rank,
        )  # fmt: skip
        self.reply(ANNA_ID, sent, row)
        sent, row = self.message(ANNA_ID)
        selection = self.publish(
            types.OPTION_SELECTION_REQUESTED,
            {"trip_id": trip_id, "customer_id": ANNA_ID, "proposal": 1, "rank": rank},
            sent["id"],
            sent["id"],
        )
        self.store(
            ANNA_ID, kind="record", record_type="choice_sent", event_id=selection["id"],
            awaiting_seq=awaiting["seq"],
        )  # fmt: skip
        self.reply(ANNA_ID, sent, row)
        approved = self.publish(
            types.ITINERARY_APPROVED,
            {"trip_id": trip_id, "customer_id": ANNA_ID, "proposal": 1, "rank": rank},
            sent["id"],
            selection["id"],
        )
        self.told(ANNA_ID, approved)

    def ask(self, model: str, *messages: dict) -> None:
        """A request answered by the scripted model; the reader's model leaves no record."""
        if self.requests is not None:
            self.requests["answered"].append({"model": model, "messages": list(messages)})


def party(number: int, name: str) -> dict:
    return {"party": number, "name": name, "adults": 1, "children": []}


def flights(item: int, parties: list[int], *journeys: dict) -> dict:
    wanted = {"kind": "flights", "journeys": list(journeys)}
    return {"item": item, "wanted": wanted, "parties": [{"party": n} for n in parties]}


def journey(origin: str, destination: str, on: date, **window: int) -> dict:
    return {"origin": origin, "destination": destination, "departure_date": on.isoformat(), **window}


def stay(item: int, parties: list[int], check_in: date, check_out: date, rooms: int) -> dict:
    wanted = {
        "kind": "stay",
        "city": "LIS",
        "check_in": check_in.isoformat(),
        "check_out": check_out.isoformat(),
        "rooms": rooms,
    }
    return {"item": item, "wanted": wanted, "parties": [{"party": n} for n in parties]}


def budget(amount: str, firm: bool = False) -> dict:
    limit = {"amount": {"amount": amount, "currency": "USD"}, "firm": firm}
    return {"covers": {"kind": "everything"}, "at_most": limit}


def wish(id: str, words: str, asked_by: list[int], items: list[int]) -> dict:
    applies = {"kind": "items", "items": items}
    return {"id": id, "words": words, "asked_by": asked_by, "applies_to": applies, "strength": "important"}  # fmt: skip


# The trips of Acts 1 and 2 as the scripted answers make them.
ANNAS_TRIP = {
    "parties": [party(1, "Anna")],
    "items": [
        flights(1, [1], journey("NYC", "LIS", FIRST), journey("LIS", "NYC", FIRST + 7 * DAY)),
        stay(2, [1], FIRST + DAY, FIRST + 7 * DAY, rooms=1),
    ],
    "budgets": [budget("2500.00")],
    "written_by": 1,
}
ANNAS_WISHES = [wish("w1", "A hotel near the river", [1], [2])]
TWO_PARTIES_TRIP = {
    "parties": [party(1, "Anna"), party(2, "David Chen")],
    "items": [
        flights(1, [1], journey("NYC", "LIS", FIRST), journey("LIS", "NYC", FIRST + 8 * DAY)),
        flights(
            2,
            [2],
            journey("LON", "LIS", FIRST + DAY, days_before=1, days_after=1),
            journey("LIS", "LON", FIRST + 8 * DAY),
        ),
        stay(3, [1, 2], FIRST + DAY, FIRST + 8 * DAY, rooms=2),
    ],
    "budgets": [budget("8000.00")],
    "written_by": 1,
}
TWO_PARTIES_WISHES = [
    wish("w1", "An aisle seat on Anna's flights", [1], [1]),
    wish("w2", "A hotel with a view of the river", [1, 2], [3]),
]
# A trip of a live model, as Act 1's goal may give it: another budget and other wishes.
ANOTHER_READING = {**ANNAS_TRIP, "budgets": [budget("2400.00")]}
OTHER_WISHES = [wish("w1", "Near the river", [1], [2]), wish("w2", "Quiet room", [1], [2])]


def act_1(run: Run, requested: dict = ANNAS_TRIP, wishes=ANNAS_WISHES, rank: int = 2) -> dict:
    trip = run.new_trip(requested, wishes)
    run.proposal(trip)
    run.chosen(trip, rank)
    return trip


def act_2(run: Run) -> dict:
    trip = run.new_trip(TWO_PARTIES_TRIP, TWO_PARTIES_WISHES)
    run.proposal(trip)
    return trip


def act_3(run: Run) -> dict:
    sent, row = run.message(DAVID_ID, deliveries=2)
    run.reply(DAVID_ID, sent, row)
    return sent


def act_4(run: Run) -> dict:
    sent, row = run.message(DAVID_ID)
    run.reply(DAVID_ID, sent, row)
    reference = trip_reference(run.trips)
    run.ask(
        "front-desk",
        {"role": "user", "content": "Please move my trip."},
        {
            "role": "assistant",
            "tool_calls": [
                {
                    "id": "call-1",
                    "function": {"name": "get_trip", "arguments": f'{{"trip_reference": "{reference}"}}'},  # fmt: skip
                }
            ],
        },
        {
            "role": "tool",
            "tool_call_id": "call-1",
            "content": f'{{"cause": "no_such_trip", "error": "No trip has {reference}."}}',
        },
    )
    return sent


ACTS = [act_1, act_2, act_3, act_4]


def run_until(act: int, scripted: bool = True) -> Run:
    run = Run()
    if not scripted:
        run.requests = None
    for each in ACTS[:act]:
        each(run)
    return run


@pytest.mark.parametrize("scripted", [True, False], ids=["scripted", "real"])
@pytest.mark.parametrize("act", [1, 2, 3, 4])
def test_each_act_ends_as_the_readme_says_when_the_records_show_its_outcome(act, scripted):
    assert findings(act, run_until(act, scripted).records(), FIRST) == []


# --- what both modes ask: the outcome named by the README


def test_act_one_with_no_approval_is_found_out():
    run = Run()
    trip = run.new_trip(ANNAS_TRIP, ANNAS_WISHES)
    run.proposal(trip)
    assert findings(1, run.records(), FIRST) == [
        "no option of trip 1 was passed on: 0 booking.OptionSelectionRequested",
        "trip 1 has 0 booking.ItineraryApproved, where the act ends on one",
    ]


def test_an_act_with_no_trip_of_its_own_is_found_out():
    run = run_until(1)
    assert findings(2, run.records(), FIRST) == ["Anna holds 1 trip(s) by the end of Act 2, where 2 are due"]  # fmt: skip


def test_a_new_trip_with_no_marker_under_the_turns_words_is_found_out():
    run = run_until(1)
    (words,) = [row for row in run.rows[ANNA_ID] if row.get("sent")]
    words["sent"] = []
    assert findings(1, run.records(), FIRST) == [
        "no entry of the front desk's words marks the new trip of trip 1 as sent to the booking desk"
    ]


def test_a_new_trip_with_no_record_of_what_was_sent_is_found_out():
    run = run_until(1)
    run.rows[ANNA_ID] = [r for r in run.rows[ANNA_ID] if r.get("record_type") != "request_sent"]
    assert findings(1, run.records(), FIRST) == [
        "the turn sending trip 1 stored no record of what was sent"
    ]


def test_a_fact_never_told_on_the_chat_is_found_out():
    run = run_until(2)
    ready = [e for e in run.audit if e["type"] == types.PROPOSAL_READY][-1]
    run.rows[ANNA_ID] = [r for r in run.rows[ANNA_ID] if r.get("event_id") != ready["id"]]
    assert findings(2, run.records(), FIRST) == [
        f"{types.PROPOSAL_READY} {ready['id']} of trip 2 is told in no record of the chat"
    ]


def test_a_choice_passed_on_with_no_record_of_the_choice_awaiting_is_found_out():
    run = run_until(1)
    run.rows[ANNA_ID] = [r for r in run.rows[ANNA_ID] if r.get("record_type") != "choice_awaiting"]
    assert findings(1, run.records(), FIRST) == [
        "the choice passed on for trip 1 follows no record of the option restated"
    ]


def test_a_message_delivered_once_in_act_three_is_found_out():
    run = run_until(2)
    sent, row = run.message(DAVID_ID)
    run.reply(DAVID_ID, sent, row)
    assert findings(3, run.records(), FIRST) == [
        f"the audit record holds David's message {sent['id']} 1 time(s), where it is delivered twice"
    ]


def test_a_message_stored_twice_and_answered_twice_is_found_out():
    run = run_until(2)
    sent, row = run.message(DAVID_ID, deliveries=2)
    run.reply(DAVID_ID, sent, row)
    run.message(DAVID_ID, sent=sent)
    run.reply(DAVID_ID, sent, row)
    assert findings(3, run.records(), FIRST) == [
        f"David's message {sent['id']} was stored 2 time(s), where it is stored once",
        f"David's message {sent['id']} has 2 customer.MessageReceived, where it has one",
        f"David's message {sent['id']} has 2 replies of the front desk, where it has one",
    ]


def test_a_request_sent_for_annas_trip_in_act_four_is_found_out():
    run = run_until(3)
    sent = act_4(run)
    run.publish(types.TRIP_CHANGE_REQUESTED, {"trip_id": 2}, sent["id"], sent["id"])
    (words,) = [r for r in run.rows[DAVID_ID] if r.get("correlation_id") == sent["id"] and r["kind"] == "agent"]  # fmt: skip
    words["sent"] = [{"desk": "booking_desk", "request": "trip_change", "reference": trip_reference(2)}]  # fmt: skip
    assert findings(4, run.records(), FIRST) == [
        f"a request of David's workflow {sent['id']} reached booking: {types.TRIP_CHANGE_REQUESTED}",
        "the front desk's words answering David mark a request sent",
    ]


def test_a_trip_opened_for_david_is_found_out():
    run = run_until(4)
    run.publish(types.TRIP_CREATED, {"trip_id": 3, "customer_id": DAVID_ID}, "w", "w")
    assert findings(4, run.records(), FIRST) == ["David holds 1 trip(s), where he holds none"]


# --- what the scripted model alone asks: what its answers make every run show


def test_a_live_models_reading_passes_in_the_real_mode_and_is_found_out_on_the_scripted_model():
    real = Run()
    real.requests = None
    act_1(real, ANOTHER_READING, OTHER_WISHES, rank=1)
    assert findings(1, real.records(), FIRST) == []

    scripted = Run()
    act_1(scripted, ANOTHER_READING, OTHER_WISHES, rank=1)
    assert findings(1, scripted.records(), FIRST) == [
        "the request of trip 1 holds budgets [('everything', '2400.00', 'USD', False)], where "
        "the scripted model sends [('everything', '2500.00', 'USD', False)]",
        "trip 1's wishes as read are [('w1', [1], 'Near the river', [2]), ('w2', [1], 'Quiet "
        "room', [2])], where the scripted model reads [('w1', [1], 'A hotel near the river', [2])]",
        "the option approved is (1, 1), where the scripted customer chooses (1, 2)",
    ]


def test_another_party_or_item_on_the_scripted_model_is_found_out():
    run = Run()
    requested = {**TWO_PARTIES_TRIP, "parties": [party(1, "Anna"), party(2, "David")]}
    requested["items"] = [*TWO_PARTIES_TRIP["items"][:1], *TWO_PARTIES_TRIP["items"][2:]]
    act_1(run)
    trip = run.new_trip(requested, TWO_PARTIES_WISHES)
    run.proposal(trip)
    found = findings(2, run.records(), FIRST)
    assert found[0] == (
        "the request of trip 2 holds parties ['Anna', 'David'], where the scripted model sends "
        "['Anna', 'David Chen']"
    )
    assert found[1].startswith("the request of trip 2 holds items [(1, 'flights', [1], ")
    assert len(found) == 2


def test_a_request_of_the_scripted_model_left_unanswered_is_found_out():
    run = run_until(3)
    run.requests["unanswered"].append({"model": "front-desk"})
    assert findings(3, run.records(), FIRST) == [
        "the scripted model answered no rule to 1 request(s) of: front-desk"
    ]


def test_act_four_with_no_reference_refused_by_the_tool_is_found_out():
    run = run_until(4)
    run.requests["answered"].clear()
    assert findings(4, run.records(), FIRST) == [
        f"the front desk never read {trip_reference(2)} for David and was told no trip of his holds it"  # fmt: skip
    ]


def test_the_script_types_every_command_of_the_readmes_demo():
    chapter = Path(__file__).parent.parent
    readme, script = (chapter / "README.md").read_text(), (chapter / "demos.sh").read_text()
    assert missing(readme, script, {}) == []


def test_the_scripted_customer_says_yes_to_an_ask_and_never_to_the_words_of_one():
    """The rule of the yes reads the terminal's labels: the ask's, written from the part's field,
    and the front desk's, whose words follow the record. A record of the same text with no `ask`
    fits no yes."""
    (yes,) = [
        rule
        for rule in act_1_rules(FIRST)
        if rule["model"] == CUSTOMER
        and rule["answer"]["tool_calls"][0]["arguments"] == {"text": YES}
    ]
    assert yes["last_contains"] == [ASKS["confirm_choice"], LABELS["agent"]]

    said = shown({"seq": 6, "kind": "agent", "text": "Shall I pass it on?", "sent": []})
    part = {"text": "Answer yes in your next message to pass this choice on."}
    for ask, fits in ({"ask": "confirm_choice"}, True), ({}, False):
        record = shown({"seq": 5, "kind": "record", "text": "", "parts": [{**part, **ask}]})
        last = f"{record}\n\n{said}"
        assert all(text in last for text in yes["last_contains"]) is fits
