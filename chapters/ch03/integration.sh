#!/usr/bin/env bash
# Runs chapter 3's integration gate: the chapter's components on Kafka and PostgreSQL, with
# the scripted LLM in the model's place. It needs no .env, no key, and no host port.
# The stack is a Compose project of its own (ch03-integration), removed with its volumes
# however the run ends, so the demo stack and its data are left alone.
set -euo pipefail
cd "$(dirname "$0")"
unset KAFKA_NUM_PARTITIONS  # the gate checks the default count

compose=(docker compose -f compose.integration.yaml)
components=(booking-agent planner audit-consumer scripted-llm event-dashboard)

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

# The containers of one service, one id per replica.
replicas_of() {
    "${compose[@]}" ps -q "$1"
}

# A component receives what is published after it has subscribed, so the tests wait for that.
wait_until_subscribed() {
    for replica in $(replicas_of "$1"); do
        wait_for "$replica" "$2 is subscribed and waiting for events"
    done
}

now() {
    date -u +%Y-%m-%dT%H:%M:%SZ
}

"${compose[@]}" --profile tests build
"${compose[@]}" up -d --wait
wait_until_subscribed booking-agent BookingAgent
wait_until_subscribed planner PlannerAgent
wait_until_subscribed audit-consumer AuditConsumer
# The dashboard's client name is generated at each start, `EventDashboard-` and eight hexadecimal
# digits. It reads from the beginning, so it misses nothing published before it subscribes;
# its subscription line shows it is up before the tests read its history.
wait_until_subscribed event-dashboard "EventDashboard-[0-9a-f]\{8\}"

echo "== Acts 1 to 4 of the trip workflow"
phase workflow

echo "== Act 5: second thoughts on the wishes"
phase wishes

echo "== every event of the five acts on the dashboard, published and received"
phase dashboard

echo "== the five acts replayed by a dashboard started after them, in time order"
# A new container has a new client name and a fresh log, so it reads the broker's history from
# the beginning as a new consumer, and the wait below reads its own subscription line alone.
before=$(replicas_of event-dashboard)
"${compose[@]}" up -d --force-recreate --no-deps event-dashboard
after=$(replicas_of event-dashboard)
if [ "$after" = "$before" ]; then
    echo "the dashboard's container was not recreated: it is still $before"
    exit 1
fi
echo "the dashboard's container was recreated: ${before:0:12} became ${after:0:12}"
wait_until_subscribed event-dashboard "EventDashboard-[0-9a-f]\{8\}"
phase dashboard_replay

echo "== the acts' fixed amounts on the trip of every week over two years"
phase amounts

echo "== five answers of one trip delivered at once"
phase five_requested
booking=$(replicas_of booking-agent)
docker pause "$booking"  # the Planner answers while the agent is paused
phase five_answered
docker unpause "$booking"
unpaused=$(now)
phase five_settled
# Whether the five activations met at the store depends on how the client handed them out
# after the pause: one refused commit or several, or none. It is reported, not required.
rerun="the activation runs again on the committed state"
if docker logs --since "$unpaused" "$booking" 2>&1 | grep "$rerun" > /dev/null; then
    echo "the store refused a commit of a settled answer, and its activation ran again"
else
    echo "the five answers were recorded one after another, with no commit refused"
fi

echo "== a replica paused past its session timeout in a proposing turn, beside a second replica"
# The chapter runs one Booking agent. A second one joins here, after the first has created
# the tables, so that the group has somebody to give the paused replica's partitions to.
"${compose[@]}" up -d --no-recreate --scale booking-agent=2 --wait
wait_until_subscribed booking-agent BookingAgent
sleep 5  # the group settles on who reads which partition
phase before_the_change
# `now` writes the time to the second: a second's wait keeps the plans of the phase before out
# of the lines read below, so that only the change's plan can choose the replica.
sleep 1
since=$(now)
phase before_the_pause
# The change plans one item again, and its plan reaches one replica, which runs the turn.
turning=""
for _ in $(seq 1 30); do
    for replica in $(replicas_of booking-agent); do
        if docker logs --since "$since" "$replica" 2>&1 | grep "PlanProposed" > /dev/null; then
            turning=$replica
        fi
    done
    [ -n "$turning" ] && break
    sleep 1
done
if [ -z "$turning" ]; then
    echo "no Booking agent replica received the plan of the change"
    exit 1
fi
sleep 2  # the replica has the plan by now and waits for its model
docker pause "$turning"
sleep 30  # longer than the session timeout: the group gives its partitions to the other replica
docker unpause "$turning"
unpaused=$(now)
# Back from its pause, the replica finds the trip committed by the other one, runs the
# activation again, and finds the plan handled. Only its lines since the pause count: the
# five answers above logged the same line.
wait_for "$turning" "the activation runs again on the committed state" "$unpaused"
wait_for "$turning" "BookingAgent is subscribed and waiting for events" "$unpaused"
sleep 5  # the group settles on who reads which partition
phase after_the_pause
# The replica consumes again: a trip's booking and planning events reach different replicas,
# so the trip opened by the last phase gave each replica something to receive.
if ! docker logs --since "$unpaused" "$turning" 2>&1 | grep "RECEIVED" > /dev/null; then
    echo "the replica received nothing after its pause"
    exit 1
fi
# Whether the group also refused a commit of the replica depends on which came first once it
# ran again: its finished activation or its return to the group. Either is fine, so it is
# reported and not required.
if docker logs --since "$unpaused" "$turning" 2>&1 | grep "could not commit its finished events" > /dev/null; then
    echo "the group refused the replica's commit, and its loop went on"
else
    echo "the replica returned to the group before it had anything to commit"
fi

echo "Chapter 3's integration gate passed."
