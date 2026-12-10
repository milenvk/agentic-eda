"""Unit tests for the Planner's setting of its own, read when it starts."""

import importlib

import pytest

from planner.settings import rank_rows


@pytest.mark.parametrize("written, read", [(None, 60), ("", 60), ("30", 30), (" 100 ", 100), ("1", 1)])  # fmt: skip
def test_the_rows_ranked_are_a_whole_number_of_at_least_one_60_by_default(monkeypatch, written, read):  # fmt: skip
    if written is None:
        monkeypatch.delenv("PLANNER_RANK_ROWS", raising=False)
    else:
        monkeypatch.setenv("PLANNER_RANK_ROWS", written)
    assert rank_rows() == read


@pytest.mark.parametrize("written", ["0", "-5", "sixty", "60.5", "1e2"])
def test_any_other_value_stops_the_planner_at_start_with_a_clear_message(monkeypatch, written):
    monkeypatch.setenv("PLANNER_RANK_ROWS", written)

    with pytest.raises(RuntimeError, match="PLANNER_RANK_ROWS must be a whole number of at least 1"):  # fmt: skip
        rank_rows()

    import planner.agent

    with pytest.raises(RuntimeError, match="PLANNER_RANK_ROWS"):  # the agent is built at start
        importlib.reload(planner.agent)
