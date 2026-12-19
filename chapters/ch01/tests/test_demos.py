"""Chapter-level tests: the checks of `demos.sh`, each act against the record of its events.

An act ends as the README says when the broker's record shows it: the request published by the
customer's script, its receptions by the Planner, the one plan answering it, and the plan's
reception by the script; in Act 3, the audit record holding that round trip and nothing older.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from demos import PLANNER, History, findings, scripted_findings
from gate_support.readme import missing
from gate_support.records import Reception, Receptions
from request_trip import SOURCE as REQUESTER

from agentic_eda.broker import WireEvent
from travel_agency.event_types import PLAN_PROPOSED, PLAN_REQUESTED

START = datetime(2027, 1, 1, tzinfo=timezone.utc)


class Record:
    """A broker's record, written one act at a time, as the stack writes it."""

    def __init__(self) -> None:
        self.published: list[WireEvent] = []
        self.received: list[Reception] = []
        self.audit: list[dict] = []

    def at(self) -> datetime:
        return START + timedelta(seconds=len(self.published) + len(self.received))

    def publish(self, type_: str, source: str, data: dict) -> WireEvent:
        event = WireEvent(
            id=f"event-{len(self.published) + 1}", type=type_, source=source, time=self.at(), data=data
        )
        self.published.append(event)
        return event

    def receive(self, receiver: str, event: WireEvent) -> None:
        self.received.append(Reception(receiver, event.id, self.at()))

    def round_trip(self, planner_receptions: int = 1) -> tuple[WireEvent, WireEvent]:
        request = self.publish(PLAN_REQUESTED, REQUESTER, {"kind": "flights"})
        for _ in range(planner_receptions):
            self.receive(PLANNER, request)
        plan = self.publish(PLAN_PROPOSED, PLANNER, {"request_id": request.id})
        self.receive(REQUESTER, plan)
        return request, plan

    def history(self) -> History:
        return History(published=list(self.published), receptions=Receptions(list(self.received)))


def three_acts() -> Record:
    record = Record()
    record.round_trip()
    record.round_trip(planner_receptions=2)
    request, plan = record.round_trip()
    record.audit = [event.model_dump(mode="json") for event in (request, plan)]
    return record


@pytest.mark.parametrize("act", [1, 2, 3])
def test_each_act_ends_as_the_readme_says_when_the_record_shows_its_round_trip(act):
    record = Record()
    record.round_trip()
    if act >= 2:
        record.round_trip(planner_receptions=2)
    if act == 3:
        request, plan = record.round_trip()
        record.audit = [event.model_dump(mode="json") for event in (request, plan)]
    assert findings(act, record.history(), record.audit if act == 3 else None) == []


def test_an_act_with_no_request_of_its_own_is_found_out():
    record = Record()
    record.round_trip()
    assert findings(2, record.history(), None) == ["2 requests published by the end of Act 2, found 1"]


def test_a_request_never_received_by_the_planner_is_found_out():
    record = Record()
    record.publish(PLAN_REQUESTED, REQUESTER, {"kind": "flights"})
    assert findings(1, record.history(), None) == [
        "the Planner received the request event-1 1 time(s), found 0",
        "one plan answers the request event-1, found 0",
    ]


def test_a_request_received_again_outside_act_two_is_found_out():
    record = Record()
    record.round_trip(planner_receptions=2)
    assert findings(1, record.history(), None) == [
        "the Planner received the request event-1 1 time(s), found 2"
    ]


def test_act_two_with_no_redelivery_after_the_kill_is_found_out():
    record = Record()
    record.round_trip()
    record.round_trip()
    assert findings(2, record.history(), None) == [
        "the Planner received the request event-3 2 time(s), found 1"
    ]


def test_a_plan_never_received_by_the_customers_script_is_found_out():
    record = Record()
    request = record.publish(PLAN_REQUESTED, REQUESTER, {"kind": "flights"})
    record.receive(PLANNER, request)
    record.publish(PLAN_PROPOSED, PLANNER, {"request_id": request.id})
    assert findings(1, record.history(), None) == [
        f"{REQUESTER} received the plan event-2 0 time(s)"
    ]


def test_two_plans_answering_one_request_are_found_out():
    record = Record()
    request, plan = record.round_trip()
    record.publish(PLAN_PROPOSED, PLANNER, {"request_id": request.id})
    assert findings(1, record.history(), None) == [
        f"one plan answers the request {request.id}, found 2"
    ]


def test_an_audit_record_holding_an_earlier_act_is_found_out():
    record = three_acts()
    first = record.published[0]
    record.audit.insert(0, first.model_dump(mode="json"))
    assert findings(3, record.history(), record.audit) == [
        "the audit record holds the events of Act 3 alone: event-5, event-6; found event-1, event-5, event-6"
    ]


def test_an_audit_record_missing_the_reply_is_found_out():
    record = three_acts()
    record.audit.pop()
    assert findings(3, record.history(), record.audit) == [
        "the audit record holds the events of Act 3 alone: event-5, event-6; found event-5"
    ]


def test_act_three_with_no_audit_record_is_found_out():
    record = three_acts()
    assert findings(3, record.history(), None) == ["Act 3 has no audit record to read"]


def test_a_request_of_the_planner_no_rule_answered_is_found_out():
    assert scripted_findings({"answered": [{}], "unanswered": []}) == []
    assert scripted_findings({"answered": [], "unanswered": [{"model": "planner"}]}) == [
        "the scripted model answered no rule to 1 request(s) of: planner"
    ]


# Every command of the README's demo is typed by `demos.sh`, apart from these, each with its reason.
ADAPTED = {
    "cat data/audit.log": "the script writes its audit record to a directory of its own, never to data/",
}


def test_the_script_types_every_command_of_the_readmes_demo():
    chapter = Path(__file__).parent.parent
    readme, script = (chapter / "README.md").read_text(), (chapter / "demos.sh").read_text()
    assert missing(readme, script, ADAPTED) == []
