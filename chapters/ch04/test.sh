#!/usr/bin/env bash
# Runs every chapter 4 test suite, each inside its component's own image.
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
    tests-event-dashboard
    tests-event-dashboard-page
    tests-scripted-llm-sim
    tests-trips-view
    tests-trips-view-on-booking
    tests-chat-channel
    tests-chat-channel-postgres
    tests-front-desk
    tests-front-desk-postgres
    tests-chapter
)

# Four suites start the database, and one of them TripsView beside it; stop them however
# the run ends.
tmp_judge="$(mktemp -d)"
trap 'rm -rf "${tmp_judge}"; docker compose -f compose.tests.yaml down --volumes --remove-orphans' EXIT

for suite in "${suites[@]}"; do
    echo "== ${suite}"
    docker compose -f compose.tests.yaml run --build --rm "${suite}"
done

echo "== prices equality across the four evaluation images"
gate_prices="$(docker compose -f compose.tests.yaml run --rm -T tests-gate-support python -m gate_support.model_judge --prices)"
for pair in \
    "tests-planner:evals/planner_eval.py" \
    "tests-booking-agent:evals/coordinator_eval.py" \
    "tests-front-desk:evals/front_desk_eval.py"; do
    service="${pair%%:*}"
    script="${pair#*:}"
    image_prices="$(docker compose -f compose.tests.yaml run --rm -T "${service}" python "${script}" --prices)"
    if [[ "${image_prices}" != "${gate_prices}" ]]; then
        echo "Price table mismatch between tests-gate-support and ${service}:" >&2
        echo "  tests-gate-support: ${gate_prices}" >&2
        echo "  ${service}: ${image_prices}" >&2
        exit 1
    fi
done

echo "== Front Desk committed items check and specimen verdict reading"
docker compose -f compose.tests.yaml run --rm -T \
    -v "$PWD/../../components/front_desk/evals/items_fixture.jsonl:/items/front_desk.jsonl:ro" \
    -v "${tmp_judge}:/out" \
    tests-gate-support python -m gate_support.model_judge check /items/front_desk.jsonl --specimen /out/front_desk_specimen.jsonl
docker compose -f compose.tests.yaml run --rm -T \
    -v "${tmp_judge}:/out" \
    tests-front-desk python evals/front_desk_eval.py --scripted --runs 1 --cases A2,B10 --out /out/front_desk_records.jsonl
docker compose -f compose.tests.yaml run --rm -T \
    -v "${tmp_judge}:/out" \
    tests-front-desk python evals/front_desk_eval.py --read /out/front_desk_records.jsonl --verdicts /out/front_desk_specimen.jsonl

echo "All chapter 4 suites passed."
