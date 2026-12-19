#!/usr/bin/env bash
# Runs the README's demo of chapter 1 from start to end, and checks that each act ends as the
# README says. The script types the second terminal's commands, as the README gives them, and
# prints the first terminal's stream along the way.
#
#   ./demos.sh          the Planner's model is a scripted one (compose.demos.yaml): no .env,
#                       no key, no cost, and the same outcome on every run
#   ./demos.sh --real   the model of the repository's .env (compose.yaml), as in the README
#
# The stack is a Compose project of its own (ch01-demos) with no host port, so a demo started
# by hand keeps running beside it. The audit record is written to a directory of the run's own,
# never to data/. The project is brought down at the start and at the end, without --volumes.
set -euo pipefail
cd "$(dirname "$0")"

case "${1:-}" in
    "") files=(-f compose.demos.yaml) scripted_model=http://scripted-llm:8000 ;;
    --real) files=(-f compose.yaml) scripted_model="" ;;
    *) echo "usage: $0 [--real]" >&2; exit 2 ;;
esac
compose=(docker compose -p ch01-demos "${files[@]}")
all_profiles=(--profile demo --profile audit)
PATIENCE=300  # seconds for one wait: a real model, Act 2's redelivery, a first image build

AUDIT_DIR=$(mktemp -d)
export AUDIT_DIR

finish() {
    status=$?
    if [ -n "${watching:-}" ]; then
        kill "$watching" 2> /dev/null || true
    fi
    "${compose[@]}" "${all_profiles[@]}" down --remove-orphans
    if [ "$status" -eq 0 ]; then
        rm -rf "$AUDIT_DIR"
        echo "Chapter 1's demo ran as the README says."
    else
        echo "The demo failed; its audit record is kept in $AUDIT_DIR"
    fi
    exit "$status"
}
trap finish EXIT

now() {
    date -u +%Y-%m-%dT%H:%M:%SZ
}

# Wait until a service's log holds a line, the cue named by the README; a third argument is a
# time, and only lines logged since then count.
wait_for() {
    container=$("${compose[@]}" ps -q "$1")
    for _ in $(seq 1 $((PATIENCE / 2))); do
        # grep reads the whole log: leaving at the first match would break the pipe, and
        # `pipefail` would then report the line as missing.
        if docker logs --since "${3:-0}" "$container" 2>&1 | grep "$2" > /dev/null; then
            return 0
        fi
        sleep 2
    done
    echo "$1 never logged: $2"
    return 1
}

# Wait for the customer's script to end, and require its exit code 0: the reply received.
customer_ends() {
    container=$("${compose[@]}" ps -aq demo)
    for _ in $(seq 1 $((PATIENCE / 2))); do
        if [ "$(docker inspect --format '{{.State.Running}}' "$container")" = "false" ]; then
            code=$(docker inspect --format '{{.State.ExitCode}}' "$container")
            echo "== the customer's script ended with exit code $code"
            return "$code"
        fi
        sleep 2
    done
    echo "the customer's script was still waiting for its reply after ${PATIENCE}s"
    return 1
}

# Check the act's outcome on the records: the events on the broker, and the audit record.
check() {
    echo "== the check of Act $1"
    "${compose[@]}" --profile demo run --rm --no-deps -T -e SCRIPTED_LLM_URL="$scripted_model" \
        -e REPORT_RECEIVED_EVENTS=0 -e AUDIT_LOG=/audit/audit.log -v "$AUDIT_DIR:/audit:ro" \
        demo python demos.py check "$1"
}

echo "== a stack left by an earlier run, brought down"
"${compose[@]}" "${all_profiles[@]}" down --remove-orphans

echo "== Terminal 1: start the system and watch"
"${compose[@]}" up -d --build
"${compose[@]}" --profile demo --profile audit logs -f demo planner audit-consumer &
watching=$!
if [ -n "$scripted_model" ]; then
    "${compose[@]}" --profile demo run --rm --no-deps -T --build -e SCRIPTED_LLM_URL="$scripted_model" \
        demo python demos.py script-model
fi

echo "== Act 1: the decoupled fix"
wait_for planner "PlannerAgent is subscribed and waiting for events"
"${compose[@]}" --profile demo up -d --build --force-recreate demo
customer_ends
check 1

echo "== Act 2: durability"
since=$(now)
"${compose[@]}" --profile demo up -d --build --force-recreate demo
wait_for planner "planning request" "$since"
"${compose[@]}" kill planner
"${compose[@]}" start planner
customer_ends
check 2

echo "== Act 3: a second consumer, zero publisher changes"
"${compose[@]}" --profile audit up -d --build audit-consumer
wait_for audit-consumer "AuditConsumer is subscribed and waiting for events"
"${compose[@]}" --profile demo up -d --build --force-recreate demo
customer_ends
check 3
echo "== the audit record, as \`cat data/audit.log\` shows it"
cat "$AUDIT_DIR/audit.log"
