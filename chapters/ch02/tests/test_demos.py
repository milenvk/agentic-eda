"""Chapter-level tests: the checks of `demos.sh`, each act against the record of its events.

An act ends as the README says when the broker's record shows it. In Acts 1 and 3, each
workflow's requests share their trip as `subject` and have a `partitionkey` each; the Planner
receives each request once and answers it with one plan echoing the request's workflow, trip
and key; the customer's script receives each plan, and the audit record holds every event. In
Act 2, the malformed request carries no trip and no key, the Planner receives it once and
answers nothing, and the audit record holds it all the same. In Act 3, the Planner receives
every request before it publishes a plan, and each workflow pulled out of the audit record is
its requests and its plans alone.

With the scripted model, a check also holds what depends on its answers: every plan holds
alternatives, the model answered every request, and Act 2 called the model never. With a
real model (no record of the model's requests), those are left out.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from demos import ACTS, PLANNER, History, findings
from gate_support.readme import missing
from gate_support.records import Reception, Receptions
from request_trip import SOURCE as REQUESTER

from agentic_eda.broker import WireEvent
from agentic_eda.contracts import render_key
from travel_agency.event_types import PLAN_PROPOSED, PLAN_REQUESTED

START = datetime(2027, 1, 1, tzinfo=timezone.utc)
NO_MODEL_CALL = {"answered": [], "unanswered": []}
MODEL_CALLS = {"answered": [{"model": "planner"}], "unanswered": []}


class Record:
    """A broker's record and the audit record, written one act at a time, as the stack writes
    them."""

    def __init__(self) -> None:
        self.published: list[WireEvent] = []
        self.received: list[Reception] = []
        self.audit: list[dict] = []
        self.ticks = 0

    def at(self) -> datetime:
        self.ticks += 1
        return START + timedelta(seconds=self.ticks)

    def publish(self, type_: str, source: str, data: dict, **attributes) -> WireEvent:
        event = WireEvent(
            id=f"event-{len(self.published) + 1}",
            type=type_,
            source=source,
            time=self.at(),
            data=data,
            **{name: value for name, value in attributes.items() if value is not None},
        )
        self.published.append(event)
        self.audit.append(event.model_dump(mode="json", exclude_none=True))
        return event

    def receive(self, receiver: str, event: WireEvent) -> None:
        self.received.append(Reception(receiver, event.id, self.at()))

    def request(self, workflow: str, trip: int | None, item: int | None) -> WireEvent:
        return self.publish(
            PLAN_REQUESTED,
            REQUESTER,
            {"wanted": {"kind": "flights"}},
            correlationid=workflow,
            subject=None if trip is None else str(trip),
            partitionkey=None if item is None else render_key((trip, item)),
        )

    def plan(self, request: WireEvent, alternatives: int = 2, **echoed) -> WireEvent:
        attributes = {
            "correlationid": request.correlationid,
            "causationid": request.id,
            "subject": request.subject,
            "partitionkey": getattr(request, "partitionkey", None),
            **echoed,
        }
        data = {"alternatives": [{"label": f"choice {n}"} for n in range(alternatives)]}
        return self.publish(PLAN_PROPOSED, PLANNER, data, **attributes)

    def trip(self, workflow: str, trip: int, items: int) -> list[WireEvent]:
        """A trip's requests published back to back, each received, then each answered."""
        requests = [self.request(workflow, trip, item) for item in range(1, items + 1)]
        for request in requests:
            self.receive(PLANNER, request)
        for request in requests:
            plan = self.plan(request)
            self.receive(REQUESTER, plan)
        return requests

    def malformed(self) -> WireEvent:
        request = self.request("workflow-malformed", None, None)
        self.receive(PLANNER, request)
        return request

    def history(self) -> History:
        return History(published=list(self.published), received=Receptions(list(self.received)))


def act_one(record: Record) -> None:
    record.trip("workflow-lisbon", 1001, ACTS[1][0])


def act_three(record: Record) -> None:
    """Two trips: every request published and received before the first plan."""
    nairobi, sydney = ACTS[3]
    requests = [record.request("workflow-nairobi", 2001, item) for item in range(1, nairobi + 1)]
    requests += [record.request("workflow-sydney", 2002, item) for item in range(1, sydney + 1)]
    for request in requests:
        record.receive(PLANNER, request)
    for request in requests:
        record.receive(REQUESTER, record.plan(request))


def until(act: int) -> Record:
    record = Record()
    act_one(record)
    if act >= 2:
        record.malformed()
    if act >= 3:
        act_three(record)
    return record


def check(act: int, record: Record, model: dict | None = NO_MODEL_CALL) -> list[str]:
    return findings(act, record.history(), record.audit, model)


@pytest.mark.parametrize("model", [NO_MODEL_CALL, None], ids=["scripted", "real"])
@pytest.mark.parametrize("act", [1, 2, 3])
def test_each_act_ends_as_the_readme_says_when_the_records_show_it(act, model):
    assert check(act, until(act), model) == []


def test_the_acts_are_the_scripts_workflows():
    """One trip of three items, one malformed request, then two trips of two and three items."""
    assert ACTS == {1: [3], 2: [1], 3: [2, 3]}


def test_an_act_with_no_workflow_of_its_own_is_found_out():
    assert check(2, until(1)) == ["2 workflow(s) started by the end of Act 2, found 1"]


def test_a_workflow_of_another_size_is_found_out():
    record = Record()
    record.trip("workflow-lisbon", 1001, 2)
    assert check(1, record) == ["Act 1's workflows hold [3] request(s), found [2]"]


def test_requests_of_one_trip_with_two_subjects_are_found_out():
    record = Record()
    for item, trip in enumerate((1001, 1001, 1002), start=1):
        request = record.request("workflow-lisbon", trip, item)
        record.receive(PLANNER, request)
        record.receive(REQUESTER, record.plan(request))
    assert check(1, record) == [
        "the requests of workflow-lisbon share one subject, their trip: found 1001, 1002"
    ]


def test_two_requests_of_one_key_are_found_out():
    record = Record()
    for item in (1, 2, 2):
        request = record.request("workflow-lisbon", 1001, item)
        record.receive(PLANNER, request)
        record.receive(REQUESTER, record.plan(request))
    assert check(1, record) == [
        "each request of workflow-lisbon has a partitionkey of its own: found "
        "[1001,1], [1001,2], [1001,2]"
    ]


def test_a_request_received_twice_by_the_planner_is_found_out():
    record = until(1)
    record.receive(PLANNER, record.published[0])
    assert check(1, record) == ["the Planner received the request event-1 1 time(s), found 2"]


def test_a_request_with_no_plan_is_found_out():
    record = Record()
    request = record.request("workflow-lisbon", 1001, 1)
    record.receive(PLANNER, request)
    for item in (2, 3):
        other = record.request("workflow-lisbon", 1001, item)
        record.receive(PLANNER, other)
        record.receive(REQUESTER, record.plan(other))
    assert check(1, record) == ["one plan answers the request event-1, found 0"]


@pytest.mark.parametrize("attribute", ["correlationid", "subject", "partitionkey"])
def test_a_plan_echoing_another_workflow_trip_or_key_is_found_out(attribute):
    record = Record()
    request = record.request("workflow-lisbon", 1001, 1)
    record.receive(PLANNER, request)
    plan = record.plan(request, **{attribute: "elsewhere"})
    record.receive(REQUESTER, plan)
    for item in (2, 3):
        other = record.request("workflow-lisbon", 1001, item)
        record.receive(PLANNER, other)
        record.receive(REQUESTER, record.plan(other))
    assert check(1, record) == [
        f"the plan {plan.id} carries the {attribute} of its request "
        f"{getattr(request, attribute)}, found elsewhere"
    ]


def test_a_plan_never_received_by_the_customers_script_is_found_out():
    record = until(1)
    plan = record.published[3]
    record.received = [r for r in record.received if r.event_id != plan.id]
    assert check(1, record) == [f"{REQUESTER} received the plan {plan.id} 0 time(s)"]


def test_a_plan_of_no_alternative_is_found_out_with_the_scripted_model_alone():
    record = Record()
    request = record.request("workflow-lisbon", 1001, 1)
    record.receive(PLANNER, request)
    plan = record.plan(request, alternatives=0)
    record.receive(REQUESTER, plan)
    for item in (2, 3):
        other = record.request("workflow-lisbon", 1001, item)
        record.receive(PLANNER, other)
        record.receive(REQUESTER, record.plan(other))
    assert check(1, record) == [f"the plan {plan.id} holds no alternative"]
    assert check(1, record, model=None) == []  # a plan's content is the real model's


def test_an_event_missing_from_the_audit_record_is_found_out():
    record = until(1)
    record.audit.pop()
    assert check(1, record) == ["the audit record holds the event event-6, found nothing"]


def test_no_audit_record_at_all_is_found_out():
    record = until(1)
    assert findings(1, record.history(), None, NO_MODEL_CALL) == ["no audit record to read"]


def test_a_request_unanswered_by_the_scripted_model_is_found_out():
    unanswered = {"answered": [], "unanswered": [{"model": "planner"}]}
    assert check(1, until(1), unanswered) == [
        "the scripted model answered no rule to 1 request(s) of: planner"
    ]


def test_a_malformed_request_carrying_a_trip_and_a_key_is_found_out():
    record = until(1)
    request = record.request("workflow-malformed", 1003, 1)
    record.receive(PLANNER, request)
    assert check(2, record) == [
        f"the malformed request {request.id} carries no subject and no partitionkey, "
        "found 1003 and [1003,1]"
    ]


def test_a_malformed_request_never_received_by_the_planner_is_found_out():
    record = until(1)
    request = record.request("workflow-malformed", None, None)
    assert check(2, record) == [f"the Planner received the request {request.id} 1 time(s), found 0"]


def test_a_plan_answering_the_malformed_request_is_found_out():
    record = until(2)
    request = record.published[-1]
    record.plan(request)
    assert check(2, record) == [f"no plan answers the malformed request {request.id}, found 1"]


def test_a_model_called_in_act_two_is_found_out_with_the_scripted_model_alone():
    record = until(2)
    assert check(2, record, MODEL_CALLS) == ["the model was never called in Act 2, found 1 call(s)"]
    assert check(2, record, None) == []  # a real model's calls are not recorded


def test_a_malformed_request_missing_from_the_audit_record_is_found_out():
    record = until(2)
    request = record.published[-1]
    record.audit.pop()
    assert check(2, record) == [f"the audit record holds the event {request.id}, found nothing"]


def test_a_plan_published_before_the_last_request_was_received_is_found_out():
    record = until(2)
    nairobi = [record.request("workflow-nairobi", 2001, item) for item in (1, 2)]
    for request in nairobi:
        record.receive(PLANNER, request)
    first_plan = record.plan(nairobi[0])
    sydney = [record.request("workflow-sydney", 2002, item) for item in (1, 2, 3)]
    for request in sydney:
        record.receive(PLANNER, request)
    record.receive(REQUESTER, first_plan)
    for request in [nairobi[1], *sydney]:
        record.receive(REQUESTER, record.plan(request))
    assert check(3, record) == [
        "the Planner received every request of Act 3 before its first plan: "
        f"{', '.join(r.id for r in sydney)} received after the plan {first_plan.id}"
    ]


def test_a_workflow_pulled_out_of_the_audit_record_with_another_event_is_found_out():
    record = until(3)
    stray = dict(record.audit[0], id="event-stray", correlationid="workflow-sydney")
    record.audit.append(stray)
    assert check(3, record) == [
        "the audit record's events of workflow-sydney are its requests and plans alone: "
        "found 1 other(s), event-stray"
    ]


def test_the_script_types_every_command_of_the_readmes_demo():
    chapter = Path(__file__).parent.parent
    readme, script = (chapter / "README.md").read_text(), (chapter / "demos.sh").read_text()
    assert missing(readme, script, {}) == []
