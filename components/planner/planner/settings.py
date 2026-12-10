"""The Planner's settings of its own, each read when the Planner starts."""

import os
import re

RANK_ROWS = 60  # the rows ranked by the model for an item, where PLANNER_RANK_ROWS is unset


def rank_rows() -> int:
    """`PLANNER_RANK_ROWS`: the most rows shown to the ranking step for an item, a whole
    number of at least 1, 60 where unset or empty. Anything else stops the Planner at start."""
    written = os.environ.get("PLANNER_RANK_ROWS", "").strip()
    if not written:
        return RANK_ROWS
    if not re.fullmatch(r"\d+", written) or int(written) < 1:
        raise RuntimeError(
            f"PLANNER_RANK_ROWS must be a whole number of at least 1, such as {RANK_ROWS}; "
            f"it is {written!r}"
        )
    return int(written)
