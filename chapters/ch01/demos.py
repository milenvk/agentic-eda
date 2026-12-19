"""The Python side of `demos.sh`: the scripted model's rule, and the check of each act.

`demos.sh` runs the README's commands, and after each act it runs `python demos.py check <act>`
in the image of the customer's script. A check reads the act's outcome from records: the events
on the broker (the `planning` topic, and the `log` topic's report of each event received) and,
in Act 3, the audit record. It never reads a component's log lines, where a reworded line would
pass for an act with no outcome.

Inside the stack:

    python demos.py script-model    loads the Planner's rule into the scripted model
    python demos.py check <act>     exits 0 once the act has ended as the README says
"""

import asyncio
import json
import os
import sys
import time
import urllib.request
from dataclasses import dataclass

from aiokafka import AIOKafkaConsumer, TopicPartition
from request_trip import SOURCE as REQUESTER
from request_trip import TRIP

from agentic_eda.broker import WireEvent
from agentic_eda.kafka_broker import decode, topic_for
from agentic_eda.reports import EVENT_RECEIVED
from travel_agency.event_types import PLAN_PROPOSED, PLAN_REQUESTED

PLANNER = "PlannerAgent"  # the Planner's client name (components/planner_minimal)
REDELIVERED_IN = 2  # Act 2 kills the Planner mid-request, so the request is delivered again
AUDITED_IN = 3  # Act 3 starts the audit consumer
PATIENCE = 30  # seconds for the last reports of an act to reach the broker
EVERY = 2  # seconds between two readings


@dataclass
class History:
    """What the broker holds: the planning events in time order, and each report of an event
    received (the data of a `log.EventReceived`: its receiver, its replica and the event)."""

    published: list[WireEvent]
    received: list[dict]

    def receptions(self, receiver: str, event_id: str) -> int:
        return sum(
            1
            for report in self.received
            if report["receiver"] == receiver and report["event"]["id"] == event_id
        )


def findings(act: int, history: History, audit: list[dict] | None) -> list[str]:
    """The README's promises for the end of the act, each one missing from the records: none
    when the act has ended as told. Each act publishes one request; the Planner receives it once,
    twice in Act 2; one plan answers it, and the customer's script receives the plan. In Act 3
    the audit record holds that round trip and nothing older."""
    requests = sorted(
        (e for e in history.published if e.type == PLAN_REQUESTED and e.source == REQUESTER),
        key=lambda event: event.time,
    )
    if len(requests) != act:
        return [f"{act} requests published by the end of Act {act}, found {len(requests)}"]
    request = requests[-1]
    found = []
    wanted = 2 if act == REDELIVERED_IN else 1
    receptions = history.receptions(PLANNER, request.id)
    if receptions != wanted:
        found.append(
            f"the Planner received the request {request.id} {wanted} time(s), found {receptions}"
        )
    plans = [
        e
        for e in history.published
        if e.type == PLAN_PROPOSED and e.source == PLANNER and e.data.get("request_id") == request.id
    ]
    if len(plans) != 1:
        found.append(f"one plan answers the request {request.id}, found {len(plans)}")
        return found
    (plan,) = plans
    if history.receptions(REQUESTER, plan.id) == 0:
        found.append(f"{REQUESTER} received the plan {plan.id} 0 time(s)")
    if act == AUDITED_IN:
        if audit is None:
            found.append("Act 3 has no audit record to read")
        else:
            wanted_ids = [request.id, plan.id]
            ids = [event["id"] for event in audit]
            if sorted(ids) != sorted(wanted_ids):
                found.append(
                    "the audit record holds the events of Act 3 alone: "
                    f"{', '.join(wanted_ids)}; found {', '.join(ids)}"
                )
    return found


def scripted_findings(requests: dict) -> list[str]:
    """A request of a component with no rule to answer it: the scripted model refused it."""
    unanswered = requests["unanswered"]
    if not unanswered:
        return []
    models = ", ".join(sorted({record["model"] for record in unanswered}))
    return [f"the scripted model answered no rule to {len(unanswered)} request(s) of: {models}"]


async def read_history(bootstrap_servers: str) -> History:
    """Every event on the `planning` and `log` topics, read from the beginning to the end the
    broker reports. The reader joins no consumer group, so it commits nothing, and a topic not
    yet created holds nothing."""
    consumer = AIOKafkaConsumer(bootstrap_servers=bootstrap_servers, enable_auto_commit=False)
    await consumer.start()
    try:
        created = await consumer.topics()
        topics = [t for t in (topic_for(PLAN_REQUESTED), topic_for(EVENT_RECEIVED)) if t in created]
        partitions = await all_partitions(consumer, topics)
        await consumer.seek_to_beginning(*partitions)
        ends = await consumer.end_offsets(partitions)
        records = []
        remaining = [partition for partition in partitions if ends[partition] > 0]
        while remaining:
            batch = await consumer.getmany(*remaining, timeout_ms=1000)
            for partition_records in batch.values():
                records.extend(partition_records)
            remaining = [p for p in remaining if await consumer.position(p) < ends[p]]
    finally:
        await consumer.stop()
    events = [decode(record) for record in records]
    return History(
        published=sorted(
            (e for e in events if e.type in (PLAN_REQUESTED, PLAN_PROPOSED)),
            key=lambda event: event.time,
        ),
        received=[e.data for e in events if e.type == EVENT_RECEIVED],
    )


async def all_partitions(consumer: AIOKafkaConsumer, topics: list[str]) -> list[TopicPartition]:
    """Every partition of the topics, assigned to the consumer. Outside a group, a consumer
    subscribed to topics is assigned all of their partitions once it has read their metadata."""
    if not topics:
        return []
    consumer.subscribe(topics)
    for _ in range(100):
        counts = [consumer.partitions_for_topic(topic) for topic in topics]
        if all(counts) and len(consumer.assignment()) == sum(len(count) for count in counts):
            return list(consumer.assignment())
        await asyncio.sleep(0.1)
    raise RuntimeError(f"the partitions of {', '.join(topics)} were not assigned in 10 seconds")


def read_audit() -> list[dict] | None:
    """The audit record, one event per whole line, or None before the consumer creates it. A
    last line with no newline is still being written, and is left for the next reading."""
    path = os.environ["AUDIT_LOG"]
    if not os.path.exists(path):
        return None
    with open(path) as record:
        *whole, _ = record.read().split("\n")
    return [json.loads(line) for line in whole]


def scripted_requests() -> dict | None:
    """The scripted model's record of requests, where the demo runs on it."""
    url = os.environ.get("SCRIPTED_LLM_URL")
    if not url:
        return None
    with urllib.request.urlopen(f"{url}/requests") as response:
        return json.load(response)


def check(act: int) -> int:
    """Read the records again until the act's findings are none, or patience runs out."""
    deadline = time.monotonic() + PATIENCE
    while True:
        history = asyncio.run(read_history(os.environ["KAFKA_BOOTSTRAP_SERVERS"]))
        found = findings(act, history, read_audit() if act == AUDITED_IN else None)
        requests = scripted_requests()
        if requests is not None:
            found += scripted_findings(requests)
        if not found or time.monotonic() > deadline:
            break
        time.sleep(EVERY)
    if found:
        print(f"Act {act} did not end as the README says:", *found, sep="\n  ", flush=True)
        return 1
    print(f"Act {act} ended as the README says.", flush=True)
    return 0


# The plan of the scripted model: one ticket for the request's three journeys, New York to
# Madrid, Madrid to Lisbon, and Lisbon back to New York.
SCRIPTED_PLAN = {
    "alternatives": [
        {
            "label": "one ticket, stopover in Madrid",
            "rationale": "One airline flies all three journeys, with three days in Madrid.",
            "offered": {
                "kind": "flights",
                "journeys": [
                    {"journey": number, "segments": [segment]}
                    for number, segment in enumerate(
                        [
                            {"carrier": "MV", "number": "6252", "origin": "JFK", "destination": "MAD",
                             "departs": "2027-01-04T22:30:00Z", "arrives": "2027-01-05T11:55:00Z"},
                            {"carrier": "MV", "number": "3104", "origin": "MAD", "destination": "LIS",
                             "departs": "2027-01-08T09:10:00Z", "arrives": "2027-01-08T09:30:00Z"},
                            {"carrier": "MV", "number": "6851", "origin": "LIS", "destination": "JFK",
                             "departs": "2027-01-11T12:40:00Z", "arrives": "2027-01-11T20:15:00Z"},
                        ],
                        start=1,
                    )
                ],
            },
            "breaks": [],
            "fares": [
                {
                    "kind": "flights",
                    "tickets": [
                        {"journeys": [1, 2, 3], "fare_conditions": "changes for a fee, no refund", "offer": None}
                    ],
                    "total": {"amount": "1840.00", "currency": "USD"},
                    "bases": [],
                    "breaks": [],
                }
            ],
        }
    ]
}  # fmt: skip


def script_model() -> int:
    """Load the rule answering every planning request of the demo with the scripted plan."""
    rules = [
        {
            "model": "planner",  # LLM_MODEL is openai/planner in compose.demos.yaml
            "contains": [TRIP["destination"]],
            "answer": {"content": json.dumps(SCRIPTED_PLAN)},
            "times": None,  # every request, Act 2's second delivery included
        }
    ]
    request = urllib.request.Request(
        f"{os.environ['SCRIPTED_LLM_URL']}/rules",
        data=json.dumps(rules).encode(),
        headers={"Content-Type": "application/json"},
        method="PUT",
    )
    with urllib.request.urlopen(request) as response:
        print(f"The scripted model holds {json.load(response)['rules']} rule(s).", flush=True)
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
