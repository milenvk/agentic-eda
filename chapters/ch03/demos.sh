#!/usr/bin/env bash
# Runs the README's demo of chapter 3 from start to end, and checks that each act ends as the
# README says. The script types the second terminal's commands, as the README gives them, and
# prints the first terminal's stream along the way. Then it checks the event dashboard's history
# of the five acts, on the dashboard started before them and on one started again after them,
# and the acts' fixed amounts on the simulators, on the trip of every week over two years.
#
#   ./demos.sh          the agents' model is a scripted one (compose.demos.yaml): no .env, no
#                       key, no cost, and the same outcome on every run
#   ./demos.sh --real   the model of the repository's .env (compose.yaml), as in the README
#
# The stack is a Compose project of its own (ch03-demos) with no host port, so a demo started
# by hand keeps running beside it. The audit record is written to a directory of the run's own,
# never to data/. The project is brought down at the start and at the end, without --volumes;
# its database, the volume ch03-demos_postgres-data, is removed at the start, so every run
# starts with no trip, and at the end of a run passing its checks.
set -euo pipefail
cd "$(dirname "$0")"
unset KAFKA_NUM_PARTITIONS  # the scripted run checks the default count of partitions

case "${1:-}" in
    "") files=(-f compose.demos.yaml) scripted_model=http://scripted-llm:8000 ;;
    --real) files=(-f compose.yaml) scripted_model="" ;;
    *) echo "usage: $0 [--real]" >&2; exit 2 ;;
esac
compose=(docker compose -p ch03-demos "${files[@]}")
all_profiles=(--profile demo --profile dashboard)
database=ch03-demos_postgres-data
PATIENCE=300  # seconds for one wait: a component's start, or a first image build
ACT_PATIENCE=900  # seconds for one act's script: its own waits add up to less on any model

AUDIT_DIR=$(mktemp -d)
export AUDIT_DIR

# Remove the project's database, where an earlier run left one.
forget_the_trips() {
    if docker volume inspect "$database" > /dev/null 2>&1; then
        docker volume rm "$database"
    fi
}

finish() {
    status=$?
    if [ -n "${watching:-}" ]; then
        kill "$watching" 2> /dev/null || true
    fi
    "${compose[@]}" "${all_profiles[@]}" down --remove-orphans
    if [ "$status" -eq 0 ]; then
        forget_the_trips
        rm -rf "$AUDIT_DIR"
        echo "Chapter 3's demo ran as the README says."
    else
        echo "The demo failed; its audit record is kept in $AUDIT_DIR, and its trips in $database"
    fi
    exit "$status"
}
trap finish EXIT

# Wait until a service's log holds a line, the cue named by the README.
wait_for() {
    container=$("${compose[@]}" ps -q "$1")
    for _ in $(seq 1 $((PATIENCE / 2))); do
        # grep reads the whole log: leaving at the first match would break the pipe, and
        # `pipefail` would then report the line as missing.
        if docker logs "$container" 2>&1 | grep "$2" > /dev/null; then
            return 0
        fi
        sleep 2
    done
    echo "$1 never logged: $2"
    return 1
}

# Wait for the act's script to end, and require its exit code 0: it stops with 1 when an
# answer never arrives.
act_ends() {
    container=$("${compose[@]}" ps -aq "$1")
    for _ in $(seq 1 $((ACT_PATIENCE / 2))); do
        if [ "$(docker inspect --format '{{.State.Running}}' "$container")" = "false" ]; then
            code=$(docker inspect --format '{{.State.ExitCode}}' "$container")
            echo "== $1 ended with exit code $code"
            return "$code"
        fi
        sleep 2
    done
    echo "$1 was still running after ${ACT_PATIENCE}s"
    return 1
}

# Run demos.py in the image of the customer's scripts, beside the stack.
demos() {
    "${compose[@]}" --profile demo run --rm --no-deps -T -e SCRIPTED_LLM_URL="$scripted_model" \
        -e REPORT_RECEIVED_EVENTS=0 -e STATE_STORE_URL=postgresql://agency:agency@postgres:5432/agency \
        -e AUDIT_LOG=/audit/audit.log -v "$AUDIT_DIR:/audit:ro" \
        -e DASHBOARD_URL=http://event-dashboard:8000 \
        -e AIRLINE_URL=http://airline-reservation-system:8000 \
        -e HOTEL_INVENTORY_URL=http://hotel-reservation-system:8000/mcp \
        demo python demos.py "$@"
}

# Load the act's rules into the scripted model, where the demo runs on it.
script_model() {
    if [ -n "$scripted_model" ]; then
        demos script-model "$1"
    fi
}

# Check the act's outcome on the records: the events on the broker, the trips' rows, the audit
# record, and the scripted model's record.
check() {
    echo "== the check of Act $1"
    demos check "$1"
}

echo "== a stack left by an earlier run, brought down, and its trips removed"
"${compose[@]}" "${all_profiles[@]}" down --remove-orphans
forget_the_trips

echo "== Terminal 1: start the system and watch"
"${compose[@]}" up -d --build
"${compose[@]}" --profile demo logs -f demo demo-change demo-redelivered \
    demo-rejected demo-wishes booking-agent planner audit-consumer &
watching=$!
wait_for booking-agent "BookingAgent is subscribed and waiting for events"
wait_for planner "PlannerAgent is subscribed and waiting for events"
wait_for audit-consumer "AuditConsumer is subscribed and waiting for events"
"${compose[@]}" --profile demo build demo

# compose.yaml publishes the dashboard's port on this machine, where a dashboard started by hand
# may hold it; the scripted run's dashboard has none.
if [ -n "$scripted_model" ]; then
    echo "== The event dashboard, started before the acts"
    "${compose[@]}" --profile dashboard up -d --build event-dashboard
fi

echo "== Act 1: a trip of five items, proposed and selected"
script_model 1
"${compose[@]}" --profile demo up -d --build --force-recreate demo
act_ends demo
check 1
if [ -n "$scripted_model" ]; then
    # The default count: with --real, the .env may set another.
    echo "== the topics' partitions"
    demos partitions
fi
found=$(demos workflow 1)
read -r correlationid trip_id <<< "$found"
echo "== the workflow's events in the audit record, as \`grep $correlationid data/audit.log | wc -l\` counts them"
grep "$correlationid" "$AUDIT_DIR/audit.log" | wc -l
echo "== the trip in PostgreSQL"
"${compose[@]}" exec postgres psql -U agency \
    -c "select id, state->>'status' as status, version from trips where id = $trip_id"

echo "== Act 2: a limit passed, then raised"
script_model 2
"${compose[@]}" --profile demo up -d --build --force-recreate demo-change
if [ -n "$scripted_model" ]; then
    demos pool-rule
fi
act_ends demo-change
check 2

echo "== Act 3: a request delivered twice"
script_model 3
"${compose[@]}" --profile demo up -d --build --force-recreate demo-redelivered
act_ends demo-redelivered
check 3
found=$(demos workflow 3)
read -r _ trip_id <<< "$found"
echo "== the trip in PostgreSQL"
"${compose[@]}" exec postgres psql -U agency \
    -c "select id, state->>'status' as status, version from trips where id = $trip_id"

echo "== Act 4: a request the Trip refuses"
script_model 4
"${compose[@]}" --profile demo up -d --build --force-recreate demo-rejected
act_ends demo-rejected
check 4

echo "== Act 5: second thoughts on the wishes"
script_model 5
"${compose[@]}" --profile demo up -d --build --force-recreate demo-wishes
act_ends demo-wishes
check 5

if [ -n "$scripted_model" ]; then
    echo "== The event dashboard: every event of the five acts, published and received"
    demos dashboard
    echo "== The event dashboard started again after the acts: their events replayed, in time order"
    # A new container is a new consumer, with a client name of its own: it reads the broker's
    # history again from the beginning.
    before=$("${compose[@]}" ps -q event-dashboard)
    "${compose[@]}" --profile dashboard up -d --force-recreate --no-deps event-dashboard
    after=$("${compose[@]}" ps -q event-dashboard)
    if [ "$after" = "$before" ]; then
        echo "the dashboard's container was not recreated: it is still $before"
        exit 1
    fi
    demos dashboard-replay
fi

echo "== The acts' fixed amounts, on the trip of every week over two years"
demos amounts

echo "== Shutting down"
"${compose[@]}" "${all_profiles[@]}" down
