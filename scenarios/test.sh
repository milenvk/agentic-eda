#!/usr/bin/env bash
# Runs the application gate: the walks of design 07 and the paths around them, on the latest
# chapter's stack on Kafka and PostgreSQL, with the scripted LLM in the model's place. It needs
# no .env, no key, and no host port. The stack is a Compose project of its own (scenarios),
# removed with its volumes however the run ends, so no chapter's stack or data is touched.
set -euo pipefail
cd "$(dirname "$0")"
unset KAFKA_NUM_PARTITIONS  # the gate checks the default count

compose=(docker compose -f compose.yaml)
components=(booking-agent planner front-desk chat-channel trips-view audit-consumer scripted-llm)

finish() {
    status=$?
    if [ "$status" -ne 0 ]; then
        echo "== the gate failed; the components' last lines follow"
        "${compose[@]}" logs --no-color --tail 80 "${components[@]}" || true
    fi
    "${compose[@]}" --profile tests down --volumes --remove-orphans
    exit "$status"
}
trap finish EXIT

# Run the tests carrying one marker: a phase of the gate. Its summary names every test with
# its outcome (`-rA`), so the output shows which tests ran.
phase() {
    "${compose[@]}" --profile tests run --rm tests pytest -q -rA -p no:cacheprovider -m "$1"
}

# Wait until a container's log holds a line, or give up after two minutes. A third argument
# is a time of the container runtime's clock: only lines logged since then count.
wait_for() {
    for _ in $(seq 1 60); do
        # grep reads the whole log: leaving at the first match would break the pipe, and
        # `pipefail` would then report the line as missing.
        if docker logs --since "${3:-0}" "$1" 2>&1 | grep "$2" > /dev/null; then
            return 0
        fi
        sleep 2
    done
    echo "$(docker inspect --format '{{.Name}}' "$1") never logged: $2"
    return 1
}

# A component receives what is published after it has subscribed, so the tests wait for that.
wait_until_subscribed() {
    for replica in $("${compose[@]}" ps -q "$1"); do
        wait_for "$replica" "$2 is subscribed and waiting for events"
    done
}

# The same wait for a component started again: only a subscription since each replica's last
# start counts. The start's time is read from the container runtime, so the host's clock is
# never compared with the runtime's.
wait_until_subscribed_again() {
    for replica in $("${compose[@]}" ps -q "$1"); do
        local started
        started=$(docker inspect --format '{{.State.StartedAt}}' "$replica")
        wait_for "$replica" "$2 is subscribed and waiting for events" "$started"
    done
}

# The check that nothing is lost and nothing told twice, at the end of every phase.
nothing_lost() {
    echo "== Nothing lost and nothing told twice, read from the audit record and the stored messages"
    phase nothing_lost
}

echo "== The gate's compose file against the latest chapter's stack, before any component starts"
"${compose[@]}" --profile tests build tests
phase compose

"${compose[@]}" --profile tests build
"${compose[@]}" up -d --wait
wait_until_subscribed booking-agent BookingAgent
wait_until_subscribed planner PlannerAgent
wait_until_subscribed front-desk FrontDesk
wait_until_subscribed chat-channel ChatChannel
wait_until_subscribed audit-consumer AuditConsumer

echo "== Walks 1, 5 and 6 of design 07, and their premises on the trips of two years of days"
phase walks
nothing_lost

echo "== A long trip: nine flights stated in one call, split by the tool into two items and planned"
phase long_trip
nothing_lost

echo "== Around a turn: a message stored first, redeliveries, a trip opened by a script, and changes"
phase around
nothing_lost

echo "== A backlog: messages published while the Front Desk is stopped"
phase backlog_opened
"${compose[@]}" stop front-desk
phase backlog_published
"${compose[@]}" start front-desk
wait_until_subscribed_again front-desk FrontDesk
phase backlog_answered
nothing_lost

echo "== A stale change: two changes composed from one revision while the Booking agent is stopped"
phase stale_opened
"${compose[@]}" stop booking-agent
phase stale_sent
"${compose[@]}" start booking-agent
wait_until_subscribed_again booking-agent BookingAgent
phase stale_settled
nothing_lost

echo "== A failing model: the message kept, the event delivered again, and answered once a rule answers"
phase failing
nothing_lost

echo "The application gate passed."
