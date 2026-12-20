"""The plans of Booking's evaluation, each planned once by the Planner's real graph on the
simulators' offers and the model named by the environment, and written with the model's
recorded answers, for Booking's evaluation to read.

The requests file holds one JSON line a request: the request's case, its revision, the number
of its item in the case's trip (the evaluation's own key, written by Booking's evaluation and
never read from the event), and the request as its event, a `planning.PlanRequested` with its
id, its attributes and its data, as in
`{"case": "...", "revision": 1, "item": 2, "event": {"id": "...", ..., "data": {...}}}`. A line
of the earlier shape, holding the request's data alone, is refused with the file's name: it
predates the request's ids leaving its data. Each request is planned with the Planner's own
graph, as the Planner runs it, against both simulators, with the model named by
`PLANNER_MODEL` or `LLM_MODEL`, and its plan is written as one JSON line as soon as it is
made, in the order of the requests: the case, the revision, the item and the request's event
id; the plan's own time, read just before the graph runs; the model; the plan, a
`PlanProposed`; each call of the model with its prompt, its answer, its tokens, its seconds,
and its failure where it failed; the tokens of every call together; and the graph's seconds.

Each call records whether its usage was read (`usage_read`), and each line whether its plan
was reused (`reused`). Two requests asking the same (every field of the request but `reason`)
are planned once: the later request is given the earlier one's plan, its calls, its tokens, its
seconds and its time made, under the later line's case, revision, item and event id, marked
reused, and no model is asked for it.
A request already answered in the plans file, by its case, its revision and its item, is not
planned again, so a stopped run is continued by the same command.

With `--no-model` no model is asked: every call raises, so the Planner answers by code's rule
alone, as it does when every model fails (no filter from the wishes, and code's own order of
the rows). Such a run proves only that the script works.

With `--cap`, the script sums the cost of the plans already written in the plans file, each
call at the price of the model named by its line (the Planner's evaluation's `PRICES`; a call
failed with no usage read at its cost at the limit; a plan reused, or of no model, at nothing),
and stops before a request to plan when that sum and one item at the limit (two calls) would
pass the cap. A cap on a model standing in no row of `PRICES`, or on a plans file whose calls
name no usage read, is refused before any request. A call answered with no usage stops the
script, its plan written: its cost cannot be read, and is never taken as zero. The exits are 0,
2 (refused before any request), 3 (stopped at the cap) and 5 (a call answered with no usage).

Run inside the Planner's image, with both simulators running and reached at AIRLINE_URL and
HOTEL_INVENTORY_URL:

    python evals/plan_requests.py --requests runs/plan_requests.jsonl --cap 0.30
    python evals/plan_requests.py --requests runs/plan_requests.jsonl --no-model --out /tmp/p.jsonl
"""

import argparse
import asyncio
import json
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from agentic_eda.broker import WireEvent
from agentic_eda.envelope import ContextAttributes
from planner import prompts, settings, suppliers_clients
from planner.graph import build_graph
from planner_eval import (
    Refused,
    Unmeasured,
    _calls,
    _record_usage,
    call_cost,
    item_at_the_limit,
    recording,
)
from travel_agency.events.planning import PlanProposed, PlanRequested

PLANS = Path(__file__).with_name("runs") / "plans.jsonl"  # where the plans are written by default
NO_MODEL = "no model"
NOT_ASKED = {"reason"}  # read by no planning: two requests differing by it ask the same
REFUSED, CAPPED, UNMEASURED = 2, 3, 5  # the exits beside 0


def requests_in(path: Path) -> list[tuple[str, int, int, PlanRequested]]:
    """Every request of the requests file, with its case, its revision and its item, in order,
    each read from its event as the Planner's activator reads it, its attributes beside its
    data. A line of the earlier shape stops the run, naming the file."""
    found = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            written = json.loads(line)
            if "event" not in written:
                sys.exit(
                    f"{path}: a line holds no event: the record predates the request's ids "
                    "leaving its data, so write the requests again"
                )
            event = WireEvent.model_validate(written["event"])
            attributes = ContextAttributes(**event.model_dump(exclude={"data"}))
            request = PlanRequested.model_validate({**event.data, "attributes_": attributes})
            found.append((written["case"], written["revision"], written["item"], request))
    return found


def plans_in(path: Path) -> list[dict]:
    """Every plan already written."""
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def asked(request: PlanRequested) -> str:
    """What the request asks: every field but those telling one request from another."""
    return json.dumps(request.model_dump(mode="json", exclude=NOT_ASKED), sort_keys=True)


async def no_model(name: str, answer: type, **variables) -> None:
    """An `ask` of no model: every call raises."""
    raise RuntimeError("no model is asked")


async def planned(
    request: PlanRequested, ask: Callable, limit: int, thread: str
) -> tuple[PlanProposed, list[dict], float]:
    """The request planned by the Planner's graph on the simulators: the plan, each call of
    the model as recorded, and the graph's seconds."""
    _record_usage()
    calls: list[dict] = []
    token = _calls.set(calls)
    try:
        graph = build_graph(
            ask=recording(ask),
            airline=suppliers_clients.airline(),
            hotels=suppliers_clients.hotels(),
            rank_rows=limit,
        )
        started = time.perf_counter()
        state = await graph.ainvoke(
            {"request": request}, config={"configurable": {"thread_id": thread}}
        )
        seconds = time.perf_counter() - started
    finally:
        _calls.reset(token)
    return state["plan"], calls, seconds


def reused(line: dict, case: str, revision: int, item: int, request: PlanRequested) -> dict:
    """The line of an earlier request asking the same, under another request's line."""
    request_id = request.attributes_.id
    named = {"case": case, "revision": revision, "item": item, "request_id": request_id}
    return {**line, **named, "reused": True}


def spent_on(lines: list[dict], where: str) -> float:
    """The cost of the plans written, for the cap: each call at the price of its line's model,
    a plan reused or of no model at nothing. A line naming no usage read by call is refused, and
    a call answered with no usage stops the script."""
    total = 0.0
    for line in lines:
        named = f"{where} holds the plan of {line.get('case')} revision {line.get('revision')}"
        calls = line.get("calls") or []
        if "reused" not in line or any("usage_read" not in each for each in calls):
            raise Refused(f"{named}, written with no usage read by call, so no cap prices it")
        if line["reused"] or line["model"] == NO_MODEL:
            continue
        costs = [call_cost(line["model"], each) for each in calls]
        if None in costs:
            raise Unmeasured(f"{named}, answered with no usage, so its cost cannot be read")
        total += sum(costs)
    return total


async def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="The plans of Booking's evaluation, on the simulators and a model."
    )
    parser.add_argument(
        "--requests", type=Path, required=True, help="the JSON lines file of the requests"
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=PLANS,
        help="the JSON lines file of the plans (default runs/plans.jsonl beside this script)",
    )
    parser.add_argument("--no-model", action="store_true", help="no model asked: every call fails")
    parser.add_argument(
        "--cap",
        type=float,
        help="the most USD of the plans file: no request is planned that could pass it",
    )
    arguments = parser.parse_args(argv)
    limit = settings.rank_rows()
    if arguments.no_model:
        model, ask = NO_MODEL, no_model
    else:
        prompts.check_route()
        model, ask = prompts.model(), prompts.ask
    requests = requests_in(arguments.requests)
    out = arguments.out
    out.parent.mkdir(parents=True, exist_ok=True)

    cap = None if arguments.no_model else arguments.cap  # a run of no model costs nothing
    try:
        most = 0.0 if cap is None else item_at_the_limit(model)
        spent = 0.0 if cap is None else spent_on(plans_in(out), str(out))
    except Refused as refusal:
        print(f"refused: {refusal}", file=sys.stderr)
        return REFUSED
    except Unmeasured as unmeasured:
        print(f"a call reported no usage: {unmeasured}", file=sys.stderr)
        return UNMEASURED

    asking = {(case, revision, item): asked(r) for case, revision, item, r in requests}
    by_asked: dict[str, dict] = {}
    done = set()
    for line in plans_in(out):
        key = (line["case"], line["revision"], line["item"])
        done.add(key)
        if key in asking:
            by_asked.setdefault(asking[key], line)

    counts = {"planned": 0, "reused": 0, "written before": 0}
    tokens = {"input_tokens": 0, "output_tokens": 0}
    seconds = 0.0
    with out.open("a", encoding="utf-8") as written:
        for case, revision, item, request in requests:
            named = f"{case} revision {revision} item {item}"
            if (case, revision, item) in done:
                counts["written before"] += 1
                print(f"  {named}: written before", flush=True)
                continue
            earlier = by_asked.get(asked(request))
            if earlier is not None:
                line = reused(earlier, case, revision, item, request)
                counts["reused"] += 1
                said = f"the plan of {earlier['case']} revision {earlier['revision']}, reused"
            else:
                if cap is not None and spent + most > cap:
                    print(
                        f"stopped before {named}: {spent:.4f} USD spent, and an item at the "
                        f"limit ({most:.4f} USD) would pass the cap of {cap:.4f} USD",
                        file=sys.stderr,
                    )
                    return CAPPED
                made_at = datetime.now(UTC).isoformat(timespec="seconds")
                thread = f"{case}-{revision}-{item}"
                plan, calls, took = await planned(request, ask, limit, thread)
                line = {
                    "case": case,
                    "revision": revision,
                    "item": item,
                    "request_id": request.attributes_.id,
                    "made_at": made_at,
                    "model": model,
                    "plan": plan.model_dump(mode="json"),
                    "calls": calls,
                    "input_tokens": sum(c["input_tokens"] for c in calls),
                    "output_tokens": sum(c["output_tokens"] for c in calls),
                    "seconds": round(took, 2),
                    "reused": False,
                }
                by_asked[asked(request)] = line
                counts["planned"] += 1
                for name in tokens:
                    tokens[name] += line[name]
                seconds += took
                failed = sum(1 for c in calls if c["failed"])
                said = (
                    f"{len(plan.alternatives)} alternatives, {len(calls)} calls ({failed} failed), "
                    f"{line['input_tokens']:,} tokens in, {line['output_tokens']:,} out, "
                    f"{took:.1f} s"
                )
            written.write(json.dumps(line, ensure_ascii=False) + "\n")
            written.flush()
            done.add((case, revision, item))
            print(f"  {named}: {said}", flush=True)
            if line["reused"] or arguments.no_model:
                continue
            if any(not each["usage_read"] and not each["failed"] for each in line["calls"]):
                print(f"a call reported no usage: {named}, its plan written", file=sys.stderr)
                return UNMEASURED
            if cap is not None:
                spent += sum(call_cost(model, each) for each in line["calls"])
    print(
        f"\n{model}, PLANNER_RANK_ROWS {limit}, plans in {out}\n"
        f"{len(requests)} requests: {counts['planned']} planned, {counts['reused']} reused, "
        f"{counts['written before']} written before; "
        f"{tokens['input_tokens']:,} tokens in and {tokens['output_tokens']:,} out, "
        f"{seconds:.1f} s, for the requests planned"
    )
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
