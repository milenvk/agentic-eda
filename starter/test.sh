#!/usr/bin/env bash
# Runs the starter's suite inside its own image, and the event dashboard's two suites inside
# theirs, with no Kafka, no model, and no .env.
# Equivalent by hand: docker compose -f compose.tests.yaml run --build --rm <suite>
set -euo pipefail
cd "$(dirname "$0")"

suites=(
    tests
    tests-event-dashboard
    tests-event-dashboard-page
)

# Each run leaves its network behind; remove it however the run ends.
trap 'docker compose -f compose.tests.yaml down --volumes --remove-orphans' EXIT

for suite in "${suites[@]}"; do
    echo "== ${suite}"
    docker compose -f compose.tests.yaml run --build --rm "${suite}"
done

echo "All the starter's suites passed."
