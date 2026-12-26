"""Chapter-level tests: the checks of `demos.sh`, each act against the records of its run.

An act ends as the README says when the records show it: the events in the audit record, each
customer's entries as the Front Desk stored them, and, on the scripted model, its record of
requests. In both modes a check asks for the outcome named by the README (the trip opened, the
proposal told, the choice passed on and approved; a message stored once and answered once; no
request sent for another customer's trip; a change texted and its proposal told by SMS in brief,
while the chat's own messages are answered in the chat). On the scripted model alone, it also asks
for what the scripted answers make every run show: the request's parties, items and budget, the
wishes as read, the option approved, and every request of the model answered.
"""

from datetime import date, timedelta
from pathlib import Path

import pytest
from demos import ANNA_ID, CUSTOMER, DAVID_ID, YES, Records, act_1_rules, findings
from gate_support.readme import missing
from text_messages import ANNAS_PHONE, UNKNOWN_PHONE
from web_chat import ASKS, LABELS, shown

from travel_agency import event_types as types
from travel_agency.reference import proposal_reference, trip_reference

FIRST = date(2027, 5, 16)  # the first day of the acts' trips, as `days.first_day` gives it
DAY = timedelta(days=1)
NEW_TRIP = {"desk": "booking_desk", "request": "new_trip"}
TRIP_CHANGE = {"desk": "booking_desk", "request": "trip_change"}
# The event of a customer's message, and the event announcing an entry, by the channel.
SENT_ON = {"chat": types.CHAT_CUSTOMER_SENT, "sms": types.SMS_CUSTOMER_SENT}
ANNOUNCED_ON = {"chat": types.CHAT_FRONT_DESK_SENT, "sms": types.SMS_FRONT_DESK_SENT}


# The options of a proposal: the first with a fare meeting one liking less, the second giving up a
# wish; and a suggestion beside them.
OPTIONS = [
    {
        "rank": 1,
        "label": "first",
        "rationale": "The cheapest\nof them.",
        "picks": [{"item": 1, "fare": {"breaks": ["An aisle seat"]}}],
        "gives_up": [],
    },
    {
        "rank": 2,
        "label": "second",
        "rationale": "Nearer to the river.",
        "picks": [{"item": 1, "fare": {"breaks": []}}],
        "gives_up": [
            {"wish": {"words": "A quiet room"}, "parties": [{"party": 1, "name": "Anna"}]}
        ],
    },
]
SUGGESTIONS = [{"label": "Two days later", "summary": "The same trip, for less."}]


class Run:
    """The records of a run, written one act at a time, as the stack writes them."""

    options = OPTIONS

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

    def store(self, customer: int, channel: str = "chat", **row) -> dict:
        seq = len(self.rows[customer]) + 1
        stored = {"customer_id": customer, "seq": seq, "channel": channel, **row}
        self.rows[customer].append(stored)
        return stored

    def message(self, customer: int, sent: dict | None = None, deliveries: int = 1, channel: str = "chat") -> tuple[dict, dict]:  # fmt: skip
        """A customer's message, delivered as many times as given, stored once, and announced."""
        if sent is None:
            data = {"customer_id": customer} | ({"from_phone": ANNAS_PHONE} if channel == "sms" else {})  # fmt: skip
            sent = self.publish(SENT_ON[channel], data, "")
            sent["correlationid"] = sent["id"]
        for _ in range(deliveries - 1):
            self.audit.append(dict(sent))
        row = self.store(customer, channel, kind="customer", correlation_id=sent["id"])
        data = {"customer_id": customer, "seq": row["seq"], "channel": channel}
        self.publish(types.MESSAGE_RECEIVED, data, sent["id"], sent["id"])
        return sent, row

    def reply(self, customer: int, sent: dict, row: dict, requests: list[dict] = ()) -> dict:
        """The turn's words on the channel of the message, marking each request sent."""
        words = self.store(
            customer,
            row["channel"],
            kind="agent",
            sent=list(requests),
            answers=[row["seq"]],
            turn=row["seq"],
            correlation_id=sent["id"],
        )
        data = {"customer_id": customer, "seq": words["seq"], "kind": "agent"}
        self.publish(ANNOUNCED_ON[row["channel"]], data, sent["id"], sent["id"])
        return words

    def told(self, customer: int, fact: dict, channel: str = "chat", parts: list = ()) -> dict:
        return self.store(
            customer,
            channel,
            kind="record",
            record_type="fact_received",
            event_id=fact["id"],
            correlation_id=fact["correlationid"],
            parts=list(parts),
        )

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
                "requirements_revision": 1,
                "wishes": wishes,
            },
            sent["id"],
            request["id"],
        )
        self.told(ANNA_ID, created)
        return created

    def proposal(self, trip: dict, number: int = 1, workflow: str | None = None, channel: str = "chat") -> dict:  # fmt: skip
        """A proposal of the trip, told in the form of its channel: each option's label and the
        wishes given up, and in the chat alone its rationale and the likings not met by a fare."""
        trip_id = trip["data"]["trip_id"]
        desk = {"quoted_from": "booking_desk"}
        ready = self.publish(
            types.PROPOSAL_READY,
            {
                "trip_id": trip_id,
                "customer_id": ANNA_ID,
                "proposal": number,
                "proposal_reference": proposal_reference(trip_id, number),
                "itineraries": self.options,
                "suggestions": SUGGESTIONS,
            },
            workflow or trip["correlationid"],
            trip["id"],
        )
        parts = [{"text": f"Proposal {proposal_reference(trip_id, number)} is ready."}]
        for option in self.options:
            parts.append({"text": option["label"], **desk})
            if channel == "chat":
                rationale = option["rationale"].replace("\n", " ")  # a quoted part holds one line
                parts.append({"text": rationale, **desk})
                for pick in option["picks"]:
                    parts.append({"text": f"  - item {pick['item']}"})
                    parts += [{"text": each, "wish": "not_met", **desk} for each in pick["fare"]["breaks"]]  # fmt: skip
            for given_up in option["gives_up"]:
                parts.append({"text": f"{given_up['wish']['words']} (for Anna)", "wish": "not_met", **desk})  # fmt: skip
        for each in SUGGESTIONS:
            parts += [{"text": each["label"], **desk}, {"text": each["summary"], **desk}]
        self.told(ANNA_ID, ready, channel, parts)
        return ready

    def chosen(self, trip: dict, rank: int, proposal: int = 1) -> None:
        """An option restated in a record, confirmed by a yes, passed on, and approved."""
        trip_id = trip["data"]["trip_id"]
        sent, row = self.message(ANNA_ID)
        awaiting = self.store(
            ANNA_ID, kind="record", record_type="choice_awaiting", trip_id=trip_id,
            proposal=proposal, rank=rank, turn=row["seq"],
        )  # fmt: skip
        self.reply(ANNA_ID, sent, row)
        sent, row = self.message(ANNA_ID)
        selection = self.publish(
            types.OPTION_SELECTION_REQUESTED,
            {"trip_id": trip_id, "customer_id": ANNA_ID, "proposal": proposal, "rank": rank},
            sent["id"],
            sent["id"],
        )
        self.store(
            ANNA_ID, kind="record", record_type="choice_sent", event_id=selection["id"],
            awaiting_seq=awaiting["seq"], turn=row["seq"],
        )  # fmt: skip
        self.reply(ANNA_ID, sent, row)
        approved = self.publish(
            types.ITINERARY_APPROVED,
            {"trip_id": trip_id, "customer_id": ANNA_ID, "proposal": proposal, "rank": rank},
            sent["id"],
            selection["id"],
        )
        self.told(ANNA_ID, approved)

    def change_texted(self, trip: dict, requested: dict, revision: int = 1) -> dict:
        """A change of the trip sent by a text, from the requirements of a revision, and its reply
        by SMS."""
        sent, row = self.message(ANNA_ID, channel="sms")
        self.reply(ANNA_ID, sent, row, [TRIP_CHANGE])
        trip_id = trip["data"]["trip_id"]
        data = {"trip_id": trip_id, "customer_id": ANNA_ID, "requirements": requested, "requirements_revision": revision}  # fmt: skip
        self.publish(types.TRIP_CHANGE_REQUESTED, data, sent["id"], sent["id"])
        return sent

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


HOME = FIRST + 8 * DAY  # a day later than in Act 1
CHANGED_TRIP = {
    "parties": ANNAS_TRIP["parties"],
    "items": [
        flights(1, [1], journey("NYC", "LIS", FIRST), journey("LIS", "NYC", HOME)),
        stay(2, [1], FIRST + DAY, HOME, rooms=1),
    ],
    "budgets": ANNAS_TRIP["budgets"],
}


def act_5(run: Run, crossed: bool = False, told_on: str = "sms", form: str = "sms", rank: int = 1, number: int = 2, change: dict = CHANGED_TRIP, revision: int = 1) -> dict:  # fmt: skip
    """The change texted, then a question in the chat and the change's proposal by SMS, in either
    order, then the choice in the chat."""
    trip = next(e for e in run.audit if e["type"] == types.TRIP_CREATED)
    text = run.change_texted(trip, change, revision)

    def proposed() -> None:
        run.proposal(trip, number, text["id"], form)
        run.rows[ANNA_ID][-1]["channel"] = told_on

    if crossed:
        proposed()
    sent, row = run.message(ANNA_ID)
    run.reply(ANNA_ID, sent, row)
    if not crossed:
        proposed()
    run.chosen(trip, rank, proposal=number)
    return text


ACTS = [act_1, act_2, act_3, act_4, act_5]


def run_until(act: int, scripted: bool = True) -> Run:
    run = Run()
    if not scripted:
        run.requests = None
    for each in ACTS[:act]:
        each(run)
    return run


@pytest.mark.parametrize("scripted", [True, False], ids=["scripted", "real"])
@pytest.mark.parametrize("act", [1, 2, 3, 4, 5])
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
        f"{types.PROPOSAL_READY} {ready['id']} of trip 2 is told in no record on the channel chat"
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


@pytest.mark.parametrize("scripted", [True, False], ids=["scripted", "real"])
def test_act_five_ends_as_the_readme_says_where_the_proposal_comes_before_the_chats_reply(scripted):
    run = run_until(4, scripted)
    act_5(run, crossed=True)
    assert findings(5, run.records(), FIRST) == []


def test_a_text_of_a_number_of_no_customer_published_is_found_out():
    run = run_until(5)
    run.publish(types.SMS_CUSTOMER_SENT, {"customer_id": 0, "from_phone": UNKNOWN_PHONE}, "w")
    assert findings(5, run.records(), FIRST) == [
        "the audit record holds 2 texts, where Anna's one text is due and a number of no customer "
        "leaves none"
    ]


def test_a_text_sending_no_change_is_found_out():
    run = run_until(4)
    sent, row = run.message(ANNA_ID, channel="sms")
    run.reply(ANNA_ID, sent, row)
    assert findings(5, run.records(), FIRST) == [
        f"Anna's text sent no {types.TRIP_CHANGE_REQUESTED} for trip 1"
    ]


def test_a_change_with_no_proposal_is_found_out():
    run = run_until(4)
    text = run.change_texted(next(iter(run.records().trips(ANNA_ID))), CHANGED_TRIP)
    assert findings(5, run.records(), FIRST) == [
        f"the change of trip 1 sent by the text {text['id']} has no {types.PROPOSAL_READY}"
    ]


def test_a_proposal_told_away_from_the_reply_of_its_workflow_is_found_out():
    run = run_until(4)
    act_5(run, told_on="chat")
    found = findings(5, run.records(), FIRST)
    ready = [e for e in run.audit if e["type"] == types.PROPOSAL_READY][-1]
    told = next(r for r in run.rows[ANNA_ID] if r.get("event_id") == ready["id"])
    assert found == [
        f"entry {told['seq']} tells a fact on the channel chat, where the reply of its workflow "
        "stands on the channel sms",
        f"{types.PROPOSAL_READY} {ready['id']} of trip 1 is told in no record on the channel sms",
    ]


def texted_proposal(run: Run) -> dict:
    """The record telling Act 5's proposal."""
    ready = [e for e in run.audit if e["type"] == types.PROPOSAL_READY][-1]
    return next(row for row in run.rows[ANNA_ID] if row.get("event_id") == ready["id"])


def test_a_proposal_told_in_full_by_sms_is_found_out():
    run = run_until(4)
    act_5(run, form="chat")
    ready = texted_proposal(run)["event_id"]
    assert findings(5, run.records(), FIRST) == [
        f"the record of {types.PROPOSAL_READY} {ready} on the channel sms quotes ['first', 'The "
        "cheapest of them.', 'a wish not_met', 'second', 'Nearer to the river.', 'a wish not_met', "
        "'Two days later', 'The same trip, for less.'], where a brief record quotes ['first', "
        "'second', 'a wish not_met', 'Two days later', 'The same trip, for less.']"
    ]


def test_a_brief_record_holding_the_likings_of_a_pick_is_found_out():
    run = run_until(5)
    parts = texted_proposal(run)["parts"]
    parts.insert(2, {"text": "An aisle seat", "quoted_from": "booking_desk", "wish": "not_met"})
    (found,) = findings(5, run.records(), FIRST)
    assert "quotes ['first', 'a wish not_met', 'second'," in found


def test_a_proposal_told_in_brief_in_the_chat_is_found_out():
    run = run_until(5)
    first = next(row for row in run.rows[ANNA_ID] if row.get("parts"))
    del first["parts"][2]  # the first option's rationale
    (found,) = findings(5, run.records(), FIRST)
    assert "on the channel chat quotes ['first', 'a wish not_met'," in found


@pytest.mark.parametrize("scripted", [True, False], ids=["scripted", "real"])
def test_a_rationale_repeating_a_label_leaves_a_brief_record_brief(scripted):
    run = run_until(4, scripted)
    first, second = OPTIONS
    run.options = [{**first, "rationale": "first"}, {**second, "rationale": "first"}]
    act_5(run)
    assert findings(5, run.records(), FIRST) == []


# The messages of Act 5 are fixed, so both modes ask for what they state.


@pytest.mark.parametrize("scripted", [True, False], ids=["scripted", "real"])
def test_an_option_approved_and_never_chosen_by_the_script_is_found_out(scripted):
    run = run_until(4, scripted)
    act_5(run, rank=2)
    assert findings(5, run.records(), FIRST) == [
        "option 2 of proposal 2 of trip 1 is approved, where the act's script chooses option 1"
    ]


def test_a_change_holding_the_old_dates_is_found_out_on_a_live_model():
    run = run_until(4, scripted=False)
    act_5(run, change=ANNAS_TRIP)
    due, old = HOME.isoformat(), (HOME - DAY).isoformat()
    assert findings(5, run.records(), FIRST) == [
        f"the change of trip 1 flies home on ['{old}'], where Anna's text asks for {due}",
        f"the change of trip 1 keeps the hotel until ['{old}'], where Anna's text asks for {due}",
    ]


def test_the_dates_are_counted_from_the_requirements_changed_by_the_text():
    """A live model's Act 1 may change the trip before its approval: the text moves those dates."""
    run = run_until(4, scripted=False)
    created = next(iter(run.records().trips(ANNA_ID)))
    changed = {"trip_id": 1, "requirements": CHANGED_TRIP, "requirements_revision": 2}
    run.publish(types.TRIP_CHANGED, changed, created["correlationid"])
    out, back = CHANGED_TRIP["items"]
    later = HOME + DAY
    moved = [
        flights(1, [1], out["wanted"]["journeys"][0], journey("LIS", "NYC", later)),
        {**back, "wanted": {**back["wanted"], "check_out": later.isoformat()}},
    ]
    act_5(run, change={**CHANGED_TRIP, "items": moved}, revision=2)
    assert findings(5, run.records(), FIRST) == []


@pytest.mark.parametrize("scripted", [True, False], ids=["scripted", "real"])
def test_the_proposal_of_the_change_is_known_by_its_workflow_and_not_by_its_number(scripted):
    run = run_until(4, scripted)
    act_5(run, number=3)
    assert findings(5, run.records(), FIRST) == []


def test_a_reply_away_from_the_newest_message_answered_is_found_out():
    run = run_until(5)
    text = next(r for r in run.rows[ANNA_ID] if r["channel"] == "sms" and r["kind"] == "customer")
    question = next(r for r in run.rows[ANNA_ID] if r["seq"] > text["seq"] and r["kind"] == "customer")  # fmt: skip
    words = next(r for r in run.rows[ANNA_ID] if r.get("answers") == [question["seq"]])
    words["channel"] = "sms"
    assert findings(5, run.records(), FIRST) == [
        f"the turn {question['seq']} wrote on sms, where the newest message answered, "
        f"{question['seq']}, was written on chat",
        f"no words of the front desk on the channel chat answer message {question['seq']}",
    ]


def test_act_five_with_no_message_in_the_chat_is_found_out():
    run = run_until(4)
    trip = next(iter(run.records().trips(ANNA_ID)))
    text = run.change_texted(trip, CHANGED_TRIP)
    run.proposal(trip, 2, text["id"], "sms")
    assert findings(5, run.records(), FIRST) == [
        "Anna wrote nothing in the chat after her text",
        f"proposal 2 of trip 1 has 0 {types.OPTION_SELECTION_REQUESTED}, where the act passes on one",  # fmt: skip
        f"proposal 2 of trip 1 has 0 {types.ITINERARY_APPROVED}, where the act ends on one",
    ]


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


def test_another_party_or_item_of_act_fives_change_on_the_scripted_model_is_found_out():
    run = run_until(4)
    out, back = CHANGED_TRIP["items"]
    another_city = {**back, "wanted": {**back["wanted"], "city": "OPO"}}
    act_5(run, change={**CHANGED_TRIP, "parties": [party(1, "Ann")], "items": [out, another_city]})
    found = findings(5, run.records(), FIRST)
    assert found[0] == (
        "the change of trip 1 holds parties ['Ann'], where the scripted model sends ['Anna']"
    )
    assert found[1].startswith("the change of trip 1 holds items [(1, 'flights', [1], ")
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
