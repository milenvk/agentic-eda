#!/usr/bin/env bash
# Runs the library's integration gate: the library's mechanisms on Kafka and PostgreSQL, in a
# small bank built on the library alone. It needs no .env, no key, no model, and no host port.
# The stack is a Compose project of its own (agentic-eda-integration), removed with its
# volumes however the run ends, so no chapter's stack or data is touched.
set -euo pipefail
cd "$(dirname "$0")"
# Two partitions a topic for two replicas: each replica reads its own partition of each topic.
export KAFKA_NUM_PARTITIONS=2

compose=(docker compose -f compose.integration.yaml)

paused=""  # the replica paused by the last case, while it is paused

finish() {
    status=$?
    if [ -n "$paused" ]; then
        docker unpause "$paused" > /dev/null || true
    fi
    if [ "$status" -ne 0 ]; then
        echo "== the gate failed; the desk's last lines follow"
        "${compose[@]}" logs --no-color --tail 80 transfer-desk || true
    fi
    "${compose[@]}" --profile tests down --volumes --remove-orphans
    exit "$status"
}
trap finish EXIT

# Run the tests carrying one marker: a phase of the gate. Its summary names every test with
# its outcome (`-rA`), so the output shows which tests ran.
phase() {
    "${compose[@]}" --profile tests run --rm tests-integration pytest -q -rA -p no:cacheprovider -m "$1"
}

# Wait until a container's log holds a line, or give up after two minutes. A third argument
# is a time: only lines logged since then count.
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

# A file left by a phase in the tests' volume.
left_by_a_phase() {
    "${compose[@]}" --profile tests run --rm -T tests-integration cat "/state/$1"
}

now() {
    date -u +%Y-%m-%dT%H:%M:%SZ
}

"${compose[@]}" --profile tests build
"${compose[@]}" up -d --wait --scale transfer-desk=2
replicas=$("${compose[@]}" ps -q transfer-desk)
if [ "$(echo "$replicas" | wc -l | tr -d ' ')" -ne 2 ]; then
    echo "the Transfer desk runs as $(echo "$replicas" | wc -l | tr -d ' ') replicas, not 2"
    exit 1
fi
# A replica receives what is published after it has subscribed, so the tests wait for that.
for replica in $replicas; do
    wait_for "$replica" "TransferDesk is subscribed and waiting for events"
done
sleep 5  # the group settles on who reads which partition

echo "== several answers collected on one state"
phase collected

echo "== states created with the aggregate"
phase created

echo "== a key of two fields"
phase two_fields

echo "== a stale commit refused and run again, across two replicas"
phase refused

echo "== a replica paused past its session timeout in an activation, beside the other replica"
phase before_the_pause
# The receipt of the transfer's last answer names the replica receiving it, by its host name,
# which is its container's short id. The replica waits before the answer's commit, and the
# script pauses it meanwhile.
to_pause=$(left_by_a_phase paused_replica)
if ! echo "$replicas" | grep "^$to_pause" > /dev/null; then
    echo "the answer's receipt names $to_pause, no replica of the Transfer desk"
    exit 1
fi
docker pause "$to_pause"
paused=$to_pause
# Past the session timeout, the group gives the paused replica's partitions to the other one,
# which receives the answer again and commits it: the phase waits for that commit.
phase while_paused
docker unpause "$paused"
paused=""
unpaused=$(now)
# Back from its pause, the replica commits its own activation of the answer: the store refuses
# the commit, and the activation runs again on the committed Transfer and finds the answer
# handled. Neither leaves a record, so the script requires their lines in the replica's log.
answered=$(left_by_a_phase paused_answer)
wait_for "$to_pause" "the activation runs again on the committed state" "$unpaused"
wait_for "$to_pause" "TransferDesk already handled $answered" "$unpaused"
wait_for "$to_pause" "TransferDesk is subscribed and waiting for events" "$unpaused"
sleep 5  # the group settles on who reads which partition
phase after_the_pause

echo "The library's integration gate passed."
