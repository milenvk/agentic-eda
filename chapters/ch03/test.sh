#!/usr/bin/env bash
# Runs every chapter 3 test suite, each inside its component's own image.
# Tests have their own compose file so they need no Kafka, model, or .env.
# Equivalent by hand: docker compose -f compose.tests.yaml run --build --rm <suite>
set -euo pipefail
cd "$(dirname "$0")"

suites=(
    tests-agentic-eda
    tests-agentic-eda-postgres
    tests-travel-agency
    tests-gate-support
    tests-supplier-world
    tests-booking-agent
    tests-planner
    tests-airline-reservation-system
    tests-hotel-reservation-system
    tests-audit-consumer
    tests-scripted-llm-sim
    tests-event-dashboard
    tests-event-dashboard-page
    tests-chapter
)

# One suite starts a database; stop it however the run ends.
tmp_judge="$(mktemp -d)"
trap 'rm -rf "${tmp_judge}"; docker compose -f compose.tests.yaml down --volumes --remove-orphans' EXIT

for suite in "${suites[@]}"; do
    echo "== ${suite}"
    docker compose -f compose.tests.yaml run --build --rm "${suite}"
done

echo "== Booking committed items check and specimen verdict reading"
docker compose -f compose.tests.yaml run --rm -T \
    -v "$PWD/../../components/booking_agent/evals/items_fixture.jsonl:/items/booking.jsonl:ro" \
    -v "${tmp_judge}:/out" \
    tests-gate-support python -m gate_support.model_judge check /items/booking.jsonl --specimen /out/booking_specimen.jsonl
docker compose -f compose.tests.yaml run --rm -T \
    -v "${tmp_judge}:/out" \
    tests-booking-agent sh -c 'PYTHONPATH=evals python evals/judged.py --write-fixture-records /out/booking_records.jsonl && python evals/coordinator_eval.py --read /out/booking_records.jsonl --verdicts /out/booking_specimen.jsonl'

echo "All chapter 3 suites passed."
