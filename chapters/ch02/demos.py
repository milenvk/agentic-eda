"""The Python side of `demos.sh`: the scripted model's rules, and the check of each act.

`demos.sh` runs the README's commands, and after each act it runs `python demos.py check <act>`
in the image of the customer's scripts. A check reads the act's outcome from records: the
events on the broker (the `planning` topic, and the `log` topic's report of each event
received), the audit record, and, with the scripted model, its record of the requests sent to
it. It never reads a component's log lines, where a reworded line would pass for an act with
no outcome.

The scripted model's rules are the Planner's rules shared by the gates (`gate_support.scripted`):
a translation naming no filter and a ranking naming no row, so code's own order
stands and each plan's note says the wishes were not weighed. With `--real` there is no scripted
model, and a check holds only the events and records named by the README, nothing of a plan's
content.

Inside the stack:

    python demos.py script-model    loads the Planner's rules, with an empty record of requests
    python demos.py check <act>     exits 0 once the act has ended as the README says
"""

import asyncio
import os
import sys
import time
from dataclasses import dataclass

from gate_support import scripted
from gate_support.records import Receptions, in_time_order, read_audit, read_events
from overlapping_requests import nairobi_trip, sydney_trip
from request_trip import SOURCE as REQUESTER
from request_trip import lisbon_trip

from agentic_eda.broker import WireEvent
from agentic_eda.kafka_broker import topic_for
from agentic_eda.reports import EVENT_RECEIVED
from travel_agency.event_types import PLAN_PROPOSED, PLAN_REQUESTED

PLANNER = "PlannerAgent"  # the Planner's client name (components/planner)
# The workflows started by each act, by their number of requests, in the order published: the
# running example's trip, the malformed request, then the two trips of Act 3.
ACTS = {
    1: [len(lisbon_trip().items)],
    2: [1],
    3: [len(nairobi_trip().items), len(sydney_trip().items)],
}
MALFORMED_IN = 2
SIDE_BY_SIDE_IN = 3  # Act 3: two trips at once, each pulled out of the audit record
ECHOED = ("correlationid", "subject", "partitionkey")  # copied by the activator to a plan
PATIENCE = 30  # seconds for the last reports of an act to reach the broker and the audit record
EVERY = 2  # seconds between two readings


@dataclass
class History:
    """What the broker holds: the planning events in time order, and each report of an event
    received."""

    published: list[WireEvent]
    received: Receptions

    def receptions(self, receiver: str, event_id: str) -> list:
        return self.received.by(receiver, event_id)

    def plans_answering(self, request: WireEvent) -> list[WireEvent]:
        return [
            e
            for e in self.published
            if e.type == PLAN_PROPOSED
            and e.source == PLANNER
            and getattr(e, "causationid", None) == request.id
        ]

    def workflows(self) -> list[list[WireEvent]]:
        """The requests of the customer's scripts, one list per `correlationid`, in the order
        of each workflow's first request."""
        flows: dict[str, list[WireEvent]] = {}
        for event in self.published:
            if event.type == PLAN_REQUESTED and event.source == REQUESTER:
                flows.setdefault(event.correlationid, []).append(event)
        return list(flows.values())


def findings(act: int, history: History, audit: list[dict] | None, model: dict | None) -> list[str]:
    """The README's promises for the end of the act, each one missing from the records: none
    when the act has ended as told. `model` is the scripted model's record of the requests sent
    to it since the act started, or None with a real model, whose answers are not checked."""
    before = sum(len(ACTS[earlier]) for earlier in ACTS if earlier < act)
    flows = history.workflows()
    if len(flows) != before + len(ACTS[act]):
        return [f"{before + len(ACTS[act])} workflow(s) started by the end of Act {act}, found {len(flows)}"]  # fmt: skip
    ours = flows[before:]
    if [len(flow) for flow in ours] != ACTS[act]:
        return [f"Act {act}'s workflows hold {ACTS[act]} request(s), found {[len(f) for f in ours]}"]  # fmt: skip
    if audit is None:
        return ["no audit record to read"]
    audited = {event["id"] for event in audit}
    found = []
    for flow in ours:
        if act == MALFORMED_IN:
            found += rejected(flow[0], history, audited, model)
        else:
            found += answered(flow, history, audited, model is not None)
    if act == SIDE_BY_SIDE_IN and not found:
        found += side_by_side(ours, history) + pulled_out(ours, history, audit)
    if model is not None and act != MALFORMED_IN:
        found += scripted_findings(model)
    return found


def answered(flow: list[WireEvent], history: History, audited: set[str], scripted: bool) -> list[str]:
    """A trip's workflow: one trip, a key per request, each request received by the Planner once
    and answered by one plan echoing it, each plan received by the customer's script."""
    workflow = flow[0].correlationid
    found = []
    subjects = sorted({str(request.subject) for request in flow})
    if len(subjects) != 1 or any(request.subject is None for request in flow):
        found.append(f"the requests of {workflow} share one subject, their trip: found {', '.join(subjects)}")  # fmt: skip
    keys = sorted(str(getattr(request, "partitionkey", None)) for request in flow)
    if len(set(keys)) != len(flow) or any(not hasattr(r, "partitionkey") for r in flow):
        found.append(f"each request of {workflow} has a partitionkey of its own: found {', '.join(keys)}")  # fmt: skip
    for request in flow:
        found += received_once(request, history)
        plans = history.plans_answering(request)
        if len(plans) != 1:
            found.append(f"one plan answers the request {request.id}, found {len(plans)}")
            found += audit_holds([request.id], audited)
            continue
        (plan,) = plans
        for attribute in ECHOED:
            wanted, carried = getattr(request, attribute, None), getattr(plan, attribute, None)
            if carried != wanted:
                found.append(f"the plan {plan.id} carries the {attribute} of its request {wanted}, found {carried}")  # fmt: skip
        if not history.receptions(REQUESTER, plan.id):
            found.append(f"{REQUESTER} received the plan {plan.id} 0 time(s)")
        if scripted and not plan.data.get("alternatives"):
            found.append(f"the plan {plan.id} holds no alternative")
        found += audit_holds([request.id, plan.id], audited)
    return found


def rejected(request: WireEvent, history: History, audited: set[str], model: dict | None) -> list[str]:
    """The malformed request: no trip and no key, received by the Planner once, answered by no
    plan, recorded all the same; with the scripted model, no model call in the act."""
    found = []
    subject, key = request.subject, getattr(request, "partitionkey", None)
    if subject is not None or key is not None:
        found.append(f"the malformed request {request.id} carries no subject and no partitionkey, found {subject} and {key}")  # fmt: skip
    found += received_once(request, history)
    plans = history.plans_answering(request)
    if plans:
        found.append(f"no plan answers the malformed request {request.id}, found {len(plans)}")
    found += audit_holds([request.id], audited)
    if model is not None:
        calls = len(model["answered"]) + len(model["unanswered"])
        if calls:
            found.append(f"the model was never called in Act {MALFORMED_IN}, found {calls} call(s)")
    return found


def received_once(request: WireEvent, history: History) -> list[str]:
    receptions = len(history.receptions(PLANNER, request.id))
    if receptions == 1:
        return []
    return [f"the Planner received the request {request.id} 1 time(s), found {receptions}"]


def audit_holds(ids: list[str], audited: set[str]) -> list[str]:
    return [f"the audit record holds the event {id}, found nothing" for id in ids if id not in audited]


def side_by_side(flows: list[list[WireEvent]], history: History) -> list[str]:
    """No item waits for another: the Planner receives every request of the act before it
    publishes the first plan."""
    requests = [request for flow in flows for request in flow]
    first_plan = min((history.plans_answering(r)[0] for r in requests), key=lambda plan: plan.time)
    late = [
        request
        for request in requests
        if history.receptions(PLANNER, request.id)[0].time > first_plan.time
    ]
    if not late:
        return []
    return [
        f"the Planner received every request of Act {SIDE_BY_SIDE_IN} before its first plan: "
        f"{', '.join(r.id for r in late)} received after the plan {first_plan.id}"
    ]


def pulled_out(flows: list[list[WireEvent]], history: History, audit: list[dict]) -> list[str]:
    """Each workflow read out of the audit record by its `correlationid`, as the README's `grep`
    reads it, is its requests and the plans answering them, and nothing else."""
    found = []
    for flow in flows:
        workflow = flow[0].correlationid
        own = {e.id for r in flow for e in [r, *history.plans_answering(r)]}
        others = sorted(e["id"] for e in audit if e.get("correlationid") == workflow and e["id"] not in own)  # fmt: skip
        if others:
            found.append(f"the audit record's events of {workflow} are its requests and plans alone: found {len(others)} other(s), {', '.join(others)}")  # fmt: skip
    return found


def scripted_findings(requests: dict) -> list[str]:
    """A request of a component with no rule to answer it: the scripted model refused it."""
    unanswered = requests["unanswered"]
    if not unanswered:
        return []
    models = ", ".join(sorted({record["model"] for record in unanswered}))
    return [f"the scripted model answered no rule to {len(unanswered)} request(s) of: {models}"]


def workflow_lines(act: int, history: History, audit: list[dict]) -> list[str]:
    """What the README's `grep` of each of the act's workflows returns, one line a workflow."""
    before = sum(len(ACTS[earlier]) for earlier in ACTS if earlier < act)
    lines = []
    for flow in history.workflows()[before:]:
        workflow = flow[0].correlationid
        events = [e for e in audit if e.get("correlationid") == workflow]
        types = [e["type"].rpartition(".")[2] for e in events]
        lines.append(
            f"  grep {workflow} data/audit.log: {len(events)} events, "
            f"{types.count('PlanRequested')} requests and {types.count('PlanProposed')} plans"
        )
    return lines


async def read_history(bootstrap_servers: str) -> History:
    """Every event on the `planning` and `log` topics, as the broker holds them now."""
    events = await read_events(
        bootstrap_servers, [topic_for(PLAN_REQUESTED), topic_for(EVENT_RECEIVED)]
    )
    return History(
        published=in_time_order(e for e in events if e.type in (PLAN_REQUESTED, PLAN_PROPOSED)),
        received=Receptions.of(events),
    )


def model_record() -> dict | None:
    """The scripted model's record of requests, where the demo runs on it; None with `--real`."""
    if not os.environ.get("SCRIPTED_LLM_URL"):
        return None
    return scripted.record()


def check(act: int) -> int:
    """Read the records again until the act's findings are none, or patience runs out."""
    deadline = time.monotonic() + PATIENCE
    while True:
        history = asyncio.run(read_history(os.environ["KAFKA_BOOTSTRAP_SERVERS"]))
        audit = read_audit(os.environ["AUDIT_LOG"])
        found = findings(act, history, audit, model_record())
        if not found or time.monotonic() > deadline:
            break
        time.sleep(EVERY)
    if found:
        print(f"Act {act} did not end as the README says:", *found, sep="\n  ", flush=True)
        return 1
    print(f"Act {act} ended as the README says.", flush=True)
    if act == SIDE_BY_SIDE_IN:
        print("The workflows of the act, pulled out of the audit record:", flush=True)
        print(*workflow_lines(act, history, audit), sep="\n", flush=True)
    return 0


def script_model() -> int:
    """Load the Planner's rules, each answering any number of requests, and empty the record of
    requests: a check of the act to come reads that act's requests alone."""
    scripted.script(scripted.planner())
    print("The scripted model holds the Planner's rules.", flush=True)
    return 0


def main(arguments: list[str]) -> int:
    match arguments:
        case ["script-model"]:
            return script_model()
        case ["check", act] if act in ("1", "2", "3"):
            return check(int(act))
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
