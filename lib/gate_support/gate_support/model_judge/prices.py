"""Model route prices and cost accounting for the model judge, matching the evaluations' table."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path

from gate_support.model_judge.items import Verdict


class JudgeRefused(Exception):
    """A pass refused before any request: unpriced route, unknown rubric, or mismatched freeze."""


class UnmeasuredSpend(Exception):
    """A `--spent-in` record holds a call answered without token usage (exit 5)."""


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


def _front_desk_turn_cost(turn: dict, model: str, where: str) -> float:
    if "request_tokens" not in turn:
        raise JudgeRefused(f"{where} holds a Front Desk turn without per-request request_tokens")
    if turn.get("unmeasured"):
        raise UnmeasuredSpend(f"{where} holds a Front Desk turn answered with no usage")
    if turn.get("input_tokens") is None:
        first = turn.get("first")
        first_cost = 0.0 if first is None else _front_desk_turn_cost(first, model, where)
        return 10 * request_cost(model, 35_000, 4_000) + first_cost
    return sum(
        request_cost(model, int(each["input_tokens"]), int(each["output_tokens"]))
        for each in turn["request_tokens"]
    )


def spent_in_files(paths: Iterable[Path]) -> float:
    """Sum of recorded USD spent across verdict or evaluation record JSONL files."""
    total = 0.0
    for path in paths:
        if not path.is_file():
            raise JudgeRefused(f"spent-in file {path} does not exist")
        for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            where = f"{path}:{line_no}"
            row = json.loads(line)
            if "votes" in row:
                for vote in row["votes"]:
                    if vote.get("input_tokens") is None or vote.get("output_tokens") is None:
                        raise UnmeasuredSpend(f"{where} holds a vote with no usage")
                    total += request_cost(
                        vote["model"], int(vote["input_tokens"]), int(vote["output_tokens"])
                    )
            elif "turns" in row or "request_tokens" in row or ("counts" in row and "unmeasured" in row):
                model = str(row.get("model") or "")
                turns = row["turns"] if "turns" in row else [row]
                for turn in turns:
                    total += _front_desk_turn_cost(turn, model, where)
            elif "usage" in row or row.get("model") == "rule":
                if row.get("model") == "rule":
                    continue
                if "usage" not in row:
                    raise JudgeRefused(f"{where} holds a Booking record with no per-call usage")
                for call in row["usage"]:
                    if call.get("failed"):
                        total += request_cost(call["model"], 45_000, 16_000)
                    elif call.get("input_tokens") is None or call.get("output_tokens") is None:
                        raise UnmeasuredSpend(f"{where} holds a Booking call answered with no usage")
                    else:
                        total += request_cost(
                            call["model"], int(call["input_tokens"]), int(call["output_tokens"])
                        )
            elif "reused" in row or ("calls" in row and "revision" in row):
                calls = row.get("calls") or []
                if "reused" not in row or any("usage_read" not in each for each in calls):
                    raise JudgeRefused(f"{where} holds a plan record with no per-call usage_read")
                if row["reused"] or row.get("model") == "no model":
                    continue
                model = str(row["model"])
                for call in calls:
                    if call["usage_read"]:
                        total += request_cost(
                            model, int(call["input_tokens"]), int(call["output_tokens"])
                        )
                    elif call.get("failed"):
                        total += request_cost(model, 50_000, 8_000)
                    else:
                        raise UnmeasuredSpend(f"{where} holds a plan call answered with no usage")
            elif "requests" in row and isinstance(row["requests"], list):
                if "commit" not in row or "development" not in row:
                    raise JudgeRefused(f"{where} holds an unstamped Planner record")
                if row.get("model") == "perfect":
                    continue
                model = str(row["model"])
                for req in row["requests"]:
                    if req.get("usage_read"):
                        total += request_cost(
                            model, int(req["input_tokens"]), int(req["output_tokens"])
                        )
                    elif req.get("failed"):
                        total += request_cost(model, 50_000, 8_000)
                    else:
                        raise UnmeasuredSpend(f"{where} holds a Planner call answered with no usage")
            else:
                raise JudgeRefused(f"{where} holds no readable per-request token usage")
    return total
