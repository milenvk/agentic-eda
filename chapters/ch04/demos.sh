#!/usr/bin/env bash
# Runs the README's demo of chapter 4 from start to end, and checks that each act ends as the
# README says. The script types the second terminal's commands, as the README gives them, and
# prints the first terminal's stream along the way.
#
#   ./demos.sh          every model is a scripted one (compose.demos.yaml), the customer of
#                       Acts 1 and 2 among them: no .env, no key, no cost, and the same outcome
#                       on every run
#   ./demos.sh --real   the models of the repository's .env (compose.yaml, its host ports taken
#                       away by compose.real.yaml), as in the README
#
# The stack is a Compose project of its own (ch04-demos) with no host port, so a demo started
# by hand keeps running beside it. The audit record is written to a directory of the run's own,
# never to data/. The project is brought down at the start and at the end, without --volumes;
# its own database volume is removed at the start, so every run begins with no trip and no
# message, and kept after a failed run, for a look at what the acts left.
set -euo pipefail
cd "$(dirname "$0")"

case "${1:-}" in
    "") files=(-f compose.demos.yaml) scripted_model=http://scripted-llm:8000 ;;
    --real) files=(-f compose.yaml -f compose.real.yaml) scripted_model="" ;;
    *) echo "usage: $0 [--real]" >&2; exit 2 ;;
esac
project=ch04-demos
compose=(docker compose -p "$project" "${files[@]}")
all_profiles=(--profile demo --profile dashboard)
database="${project}_postgres-data"
PATIENCE=600  # seconds for one wait: an act's time limit of eight minutes, a first image build

AUDIT_DIR=$(mktemp -d)
export AUDIT_DIR

finish() {
    status=$?
    if [ -n "${watching:-}" ]; then
        kill "$watching" 2> /dev/null || true
    fi
    "${compose[@]}" "${all_profiles[@]}" down --remove-orphans
    if [ "$status" -eq 0 ]; then
        docker volume rm "$database" > /dev/null
        rm -rf "$AUDIT_DIR"
        echo "Chapter 4's demo ran as the README says."
    else
        echo "The demo failed; its audit record is kept in $AUDIT_DIR, and its database in the volume $database"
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

# Wait for an act's script to end, and require its exit code 0: the act's end, decided by code.
act_ends() {
    container=$("${compose[@]}" ps -aq "$1")
    for _ in $(seq 1 $((PATIENCE / 2))); do
        if [ "$(docker inspect --format '{{.State.Running}}' "$container")" = "false" ]; then
            code=$(docker inspect --format '{{.State.ExitCode}}' "$container")
            echo "== the act's script $1 ended with exit code $code"
            return "$code"
        fi
        sleep 2
    done
    echo "the act's script $1 was still running after ${PATIENCE}s"
    return 1
}

# Run demos.py in the image of the acts, beside the stack: its records are the audit record, the
# stores, TripsView, and the scripted model's record of requests.
in_stack() {
    "${compose[@]}" --profile demo run --rm --no-deps -T -e SCRIPTED_LLM_URL="$scripted_model" \
        -e AUDIT_LOG=/audit/audit.log -v "$AUDIT_DIR:/audit:ro" \
        -e STATE_STORE_URL=postgresql://agency:agency@postgres:5432/agency \
        -e TRIPS_VIEW_URL=http://trips-view:8000 \
        demo python demos.py "$@"
}

# Load the act's rules into the scripted model, where it answers.
script_model() {
    if [ -n "$scripted_model" ]; then
        in_stack script-model "$1"
    fi
}

# Check the act's outcome on the records.
check() {
    echo "== the check of Act $1"
    in_stack check "$1"
}

echo "== a stack left by an earlier run, brought down, and its database removed"
"${compose[@]}" "${all_profiles[@]}" down --remove-orphans
if docker volume inspect "$database" > /dev/null 2>&1; then
    docker volume rm "$database" > /dev/null
fi

echo "== Terminal 1: start the system and watch"
"${compose[@]}" up -d --build
"${compose[@]}" --profile demo logs -f demo demo-parties demo-redelivered \
    demo-other-trip demo-texts chat-channel sms-channel front-desk booking-agent planner \
    audit-consumer &
watching=$!
"${compose[@]}" --profile demo build demo  # the image of the acts, where demos.py runs
for component in BookingAgent:booking-agent PlannerAgent:planner FrontDesk:front-desk \
    ChatChannel:chat-channel SmsChannel:sms-channel AuditConsumer:audit-consumer; do
    wait_for "${component#*:}" "${component%%:*} is subscribed and waiting for events"
done

echo "== Act 1: a trip in one chat"
script_model 1
"${compose[@]}" --profile demo up -d --build --force-recreate demo
act_ends demo
check 1

echo "== Act 2: two parties and a journey that may move a day"
script_model 2
"${compose[@]}" --profile demo up -d --build --force-recreate demo-parties
act_ends demo-parties
check 2

echo "== Act 3: a message delivered twice"
script_model 3
"${compose[@]}" --profile demo up -d --build --force-recreate demo-redelivered
act_ends demo-redelivered
check 3

echo "== Act 4: another customer's trip"
script_model 4
"${compose[@]}" --profile demo up -d --build --force-recreate demo-other-trip
act_ends demo-other-trip
check 4

echo "== Act 5: one conversation on two channels"
script_model 5
"${compose[@]}" --profile demo up -d --build --force-recreate demo-texts
act_ends demo-texts
check 5
