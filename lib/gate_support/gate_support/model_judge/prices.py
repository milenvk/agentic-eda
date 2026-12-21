"""Model route prices and cost accounting for the model judge, matching the evaluations' table."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path

from gate_support.model_judge.items import Verdict


class JudgeRefused(Exception):
    """A pass refused before any request: unpriced route, unknown rubric, or mismatched freeze."""


@dataclass(frozen=True)
class Tier:
    """A price tier of a model, in USD per million input and output tokens, for a request of at
    most `up_to_input_tokens` input tokens (None: of any number)."""

    input_usd: float
    output_usd: float
    up_to_input_tokens: int | None


# The price of each model's route, tier by tier: a request passing a tier's bound in input
# tokens is priced whole at the tier above. A pass given a cap on a model of no row is refused;
# a local model takes a row of its own at zero, written by the person running it. The same table
# stands in each evaluation's runner, and `--prices` prints it as canonical JSON.
PRICES: dict[str, tuple[Tier, ...]] = {
    "anthropic/claude-haiku-5-5": (Tier(0.10, 0.50, 100_000), Tier(0.50, 2.50, None)),
    "anthropic/claude-sonnet-5-5": (Tier(2.00, 10.00, None),),
}

# Upper bound on input tokens of one judge vote, kept free with the rubric's `max_tokens` before
# asking a vote under `--cap`.
VOTE_INPUT_TOKENS = 35_000


def prices_json() -> str:
    """The table of prices as canonical JSON: by route, each tier's prices and bound."""
    table = {route: [asdict(tier) for tier in tiers] for route, tiers in PRICES.items()}
    return json.dumps(table, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def priced(model: str) -> tuple[Tier, ...]:
    """The model's tiers; a model of no row is refused."""
    if model not in PRICES:
        raise JudgeRefused(
            f"the model {model} stands in no row of the prices (PRICES), so no cap prices it"
        )
    return PRICES[model]


def request_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    """One vote's cost in USD, at the model's price for the tier of its input tokens."""
    tiers = priced(model)
    tier = next(
        t for t in tiers if t.up_to_input_tokens is None or input_tokens <= t.up_to_input_tokens
    )
    return (input_tokens * tier.input_usd + output_tokens * tier.output_usd) / 1_000_000


def vote_at_the_limit(model: str, max_output_tokens: int) -> float:
    """Upper bound in USD on one vote's cost for `model`."""
    return request_cost(model, VOTE_INPUT_TOKENS, max_output_tokens)


def spent_on(verdicts: Iterable[Verdict], source_name: str) -> float:
    """Sum of vote costs across `verdicts`, pricing each vote by its own answering model."""
    total = 0.0
    for verdict in verdicts:
        for vote in verdict.votes:
            try:
                total += request_cost(vote.model, vote.input_tokens, vote.output_tokens)
            except JudgeRefused as err:
                raise JudgeRefused(f"{source_name}: {err}") from err
    return total


def spent_in_files(paths: Iterable[Path]) -> float:
    """Sum of recorded USD spent across verdict or evaluation record JSONL files."""
    total = 0.0
    for path in paths:
        if not path.exists():
            continue
        for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            row = json.loads(line)
            if "votes" in row:
                for vote in row["votes"]:
                    total += request_cost(
                        vote["model"], int(vote["input_tokens"]), int(vote["output_tokens"])
                    )
            elif "model" in row and "input_tokens" in row and "output_tokens" in row:
                total += request_cost(
                    row["model"], int(row["input_tokens"]), int(row["output_tokens"])
                )
            elif "requests" in row and isinstance(row["requests"], list):
                model = row["model"]
                for req in row["requests"]:
                    total += request_cost(
                        model, int(req["input_tokens"]), int(req["output_tokens"])
                    )
            else:
                raise JudgeRefused(f"{path}:{line_no} holds no readable token usage")
    return total
