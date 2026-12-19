#!/usr/bin/env bash
# Runs the README's demo of chapter 2 from start to end, and checks that each act ends as the
# README says. The script types the second terminal's commands, as the README gives them, and
# prints the first terminal's stream along the way.
#
#   ./demos.sh          the Planner's model is a scripted one (compose.demos.yaml): no .env,
#                       no key, no cost, and the same outcome on every run
#   ./demos.sh --real   the model of the repository's .env (compose.yaml), as in the README
#
# The stack is a Compose project of its own (ch02-demos) with no host port, so a demo started
# by hand keeps running beside it. The audit record is written to a directory of the run's own,
# never to data/. The project is brought down at the start and at the end, without --volumes.
set -euo pipefail
cd "$(dirname "$0")"

case "${1:-}" in
    "") files=(-f compose.demos.yaml) scripted_model=http://scripted-llm:8000 ;;
    --real) files=(-f compose.yaml) scripted_model="" ;;
    *) echo "usage: $0 [--real]" >&2; exit 2 ;;
esac
compose=(docker compose -p ch02-demos "${files[@]}")
all_profiles=(--profile demo)
PATIENCE=600  # seconds for one wait: a real model's plans, a first image build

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
        echo "Chapter 2's demo ran as the README says."
    else
        echo "The demo failed; its audit record is kept in $AUDIT_DIR"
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

# Wait for an act's script to end, and require its exit code 0.
script_ends() {
    container=$("${compose[@]}" ps -aq "$1")
    for _ in $(seq 1 $((PATIENCE / 2))); do
        if [ "$(docker inspect --format '{{.State.Running}}' "$container")" = "false" ]; then
            code=$(docker inspect --format '{{.State.ExitCode}}' "$container")
            echo "== $1 ended with exit code $code"
            return "$code"
        fi
        sleep 2
    done
    echo "$1 was still running after ${PATIENCE}s"
    return 1
}

# Run demos.py in the image of the customer's scripts, beside the stack.
demos_py() {
    "${compose[@]}" --profile demo run --rm --no-deps -T -e SCRIPTED_LLM_URL="$scripted_model" \
        -e AUDIT_LOG=/audit/audit.log -v "$AUDIT_DIR:/audit:ro" \
        demo python demos.py "$@"
}

# With the scripted model, load its rules before an act, with an empty record of requests.
script_model() {
    if [ -n "$scripted_model" ]; then
        demos_py script-model
    fi
}

# Check the act's outcome on the records: the events on the broker, the audit record, and the
# scripted model's record of requests.
check() {
    echo "== the check of Act $1"
    demos_py check "$1"
}

echo "== a stack left by an earlier run, brought down"
"${compose[@]}" "${all_profiles[@]}" down --remove-orphans

echo "== Terminal 1: start the system and watch"
"${compose[@]}" up -d --build
"${compose[@]}" --profile demo logs -f demo demo-malformed demo-overlapping \
    planner audit-consumer &
watching=$!
"${compose[@]}" --profile demo build demo  # the image of demos.py, before its first run
wait_for planner "PlannerAgent is subscribed and waiting for events"
wait_for audit-consumer "AuditConsumer is subscribed and waiting for events"

echo "== Act 1: the same round trip, on a real agent"
script_model
"${compose[@]}" --profile demo up -d --build --force-recreate demo
script_ends demo
check 1

echo "== Act 2: a malformed request stops at the boundary"
script_model
"${compose[@]}" --profile demo up -d --build --force-recreate demo-malformed
script_ends demo-malformed
check 2

echo "== Act 3: two workflows at once, one record"
script_model
"${compose[@]}" --profile demo up -d --build --force-recreate demo-overlapping
script_ends demo-overlapping
check 3
