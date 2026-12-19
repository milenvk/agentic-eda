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

finish() {
    status=$?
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

# Wait until a container's log holds a line, or give up after two minutes.
wait_for() {
    for _ in $(seq 1 60); do
        # grep reads the whole log: leaving at the first match would break the pipe, and
        # `pipefail` would then report the line as missing.
        if docker logs "$1" 2>&1 | grep "$2" > /dev/null; then
            return 0
        fi
        sleep 2
    done
    echo "$(docker inspect --format '{{.Name}}' "$1") never logged: $2"
    return 1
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

echo "The library's integration gate passed."
