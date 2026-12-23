"""Candidate list and trial record (research-job tasks 1.1)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from nautilus_trading.pipeline.research import (
    Candidate,
    Trial,
    candidate_id,
    load_candidates,
    read_trials,
    record_trial,
    run_name,
    tries_in_run,
)
from nautilus_trading.pipeline.validation import ValidationError

LIST = """
candidates:
  - name: trend-10-30
    strategy: ema_trend
    params: {fast_ema_period: 10, slow_ema_period: 30}
  - name: trend-20-50
    strategy: ema_trend
    params: {fast_ema_period: 20, slow_ema_period: 50}
    source: idea-generation
"""


def test_candidates_load_in_order_with_source(tmp_path: Path) -> None:
    path = tmp_path / "c.yaml"
    path.write_text(LIST)
    cands = load_candidates(path)
    assert [c.name for c in cands] == ["trend-10-30", "trend-20-50"]
    assert [c.source for c in cands] == ["list", "idea-generation"]


def test_same_strategy_and_params_twice_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "c.yaml"
    path.write_text(
        LIST
        + "  - name: again\n    strategy: ema_trend\n    params: {slow_ema_period: 30, fast_ema_period: 10}\n"
    )
    with pytest.raises(ValidationError, match="repeats"):
        load_candidates(path)


def test_unreadable_list_is_a_validation_error(tmp_path: Path) -> None:
    path = tmp_path / "c.yaml"
    path.write_text("candidates: [{name: x, colour: red}]")
    with pytest.raises(ValidationError, match="unreadable"):
        load_candidates(path)
    with pytest.raises(ValidationError, match="unreadable"):
        load_candidates(tmp_path / "missing.yaml")


def test_id_ignores_name_and_key_order() -> None:
    a = Candidate("a", "ema_trend", {"x": 1, "y": 2})
    b = Candidate("b", "ema_trend", {"y": 2, "x": 1})
    assert candidate_id(a) == candidate_id(b)
    assert candidate_id(a) != candidate_id(Candidate("a", "ema_trend", {"x": 1, "y": 3}))


def test_every_try_is_recorded_and_counted(tmp_path: Path) -> None:
    run = run_name(date(2026, 12, 24), "demo")
    win = ("2020-01-01", "2023-12-31")
    record_trial(tmp_path, run, Trial("c1", "one", "list", win, "rejected", "loses to flat", -5.0))
    record_trial(tmp_path, run, Trial("c2", "two", "list", win, "no_data", "catalog ends 2022"))
    record_trial(
        tmp_path, run, Trial("c1", "one", "list", ("2024-01-01", "2024-12-31"), "rejected", "again")
    )
    assert run == "2026-12-24-demo"
    assert [t["outcome"] for t in read_trials(tmp_path, run)] == ["rejected", "no_data", "rejected"]
    assert tries_in_run(tmp_path, run) == 2
    assert tries_in_run(tmp_path, "other") == 0


def test_unknown_outcome_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="outcome"):
        record_trial(tmp_path, "r", Trial("c", "n", "list", ("a", "b"), "won", ""))
