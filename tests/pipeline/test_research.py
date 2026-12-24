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


# --- task 1.2: the engine run, checked by hand ---------------------------------------------------


def _days(n: int) -> list[str]:
    import pandas as pd  # noqa: PLC0415

    return [d.date().isoformat() for d in pd.bdate_range("2026-01-05", periods=n)]


def test_hold_one_matches_the_hand_answer(tmp_path: Path) -> None:
    from nautilus_trading.pipeline.research import Costs, run_candidate  # noqa: PLC0415

    closes = list(zip(_days(6), [100.0, 100.0, 101.0, 102.0, 103.0, 104.0], strict=True))
    hold = Candidate("hold", "hold_one", {})
    result = run_candidate(hold, closes, Costs(fee_per_fill=1.0, slippage_ticks=0), tmp_path)
    # buys one share at the next bar's price (100), closed at the end at the last close (104)
    assert result.fills == 2
    assert result.net_pnl == pytest.approx(4.0 - 2.0)
    assert result.time_exposed > 0


# --- task 1.3: freeze, score once, cost stress ---------------------------------------------------


def _path(prices_by_phase: list[tuple[int, float, float]]) -> list[tuple[str, float]]:
    """(days, start, end) legs joined into one daily close series."""
    closes: list[float] = []
    for days, start, end in prices_by_phase:
        closes += [start + (end - start) * i / max(days - 1, 1) for i in range(days)]
    return list(zip(_days(len(closes)), closes, strict=True))


TREND = Candidate("trend", "ema_trend", {"fast_ema_period": 3, "slow_ema_period": 8})


def test_missing_data_records_a_reason_and_no_result(tmp_path: Path) -> None:
    from nautilus_trading.pipeline.research import Costs, evaluate  # noqa: PLC0415

    closes = _path([(40, 100.0, 120.0)])
    ev = evaluate(
        TREND, closes, develop=("2026-01-05", "2026-02-20"), score=("2026-02-23", "2027-12-31"),
        costs=Costs(), state_dir=tmp_path, run="r", catalog_version="v1",
    )  # fmt: skip
    assert ev.outcome == "no_data"
    assert "does not cover" in ev.reason
    assert read_trials(tmp_path, "r")[0]["outcome"] == "no_data"


def test_loser_on_a_falling_market_is_rejected_with_reason(tmp_path: Path) -> None:
    from nautilus_trading.pipeline.research import Costs, evaluate  # noqa: PLC0415

    closes = _path([(30, 100.0, 100.5), (30, 100.5, 99.0)])  # no trend to follow
    ev = evaluate(
        TREND, closes, develop=("2026-01-05", "2026-02-13"), score=("2026-02-16", "2026-03-27"),
        costs=Costs(fee_per_fill=50.0), state_dir=tmp_path, run="r", catalog_version="v1",
    )  # fmt: skip
    assert ev.outcome == "rejected"
    assert read_trials(tmp_path, "r")[0]["reason"] == ev.reason


def test_pass_then_fail_is_rejected_after_scoring_once(tmp_path: Path) -> None:
    from nautilus_trading.pipeline.research import Costs, evaluate  # noqa: PLC0415
    from nautilus_trading.pipeline.validation import (  # noqa: PLC0415
        AlreadyScored,
        Scorecard,
        score_once,
    )

    # rise, fall, rise to win the develop window; then a choppy sideways market that whipsaws it
    chop = [(6, 100.0, 108.0), (6, 108.0, 100.0)] * 6
    closes = _path([(30, 100.0, 130.0), (30, 130.0, 100.0), (30, 100.0, 140.0), *chop])
    days = [d for d, _ in closes]
    ev = evaluate(
        TREND, closes, develop=(days[0], days[89]), score=(days[90], days[-1]),
        costs=Costs(), state_dir=tmp_path, run="r", catalog_version="v1",
    )  # fmt: skip
    assert ev.develop is not None and ev.develop.net_pnl > 0
    assert ev.manifest_id is not None  # it was frozen and scored
    assert ev.outcome == "rejected"
    assert "later window" in ev.reason
    scored = list((tmp_path / "scored").glob("*.yaml"))
    assert len(scored) == 1
    from nautilus_trading.pipeline.manifest import build_manifest  # noqa: PLC0415

    manifest = build_manifest(
        pot_id=f"Res-{candidate_id(TREND)}", strategy="ema_trend", config=TREND.params,
        catalog_version="v1", instrument_id="SPY.XNAS",
    )  # fmt: skip
    with pytest.raises(AlreadyScored):
        score_once(tmp_path, manifest, Scorecard(0.0, 0.0, 0.0))


def test_winner_beats_flat_and_baseline_under_double_costs(tmp_path: Path) -> None:
    from nautilus_trading.pipeline.research import Costs, evaluate  # noqa: PLC0415

    # rise, fall, rise: a trend rule that sits out the fall beats holding through it
    closes = _path(
        [
            (30, 100.0, 130.0),
            (30, 130.0, 100.0),
            (30, 100.0, 140.0),
            (30, 140.0, 100.0),
            (30, 100.0, 150.0),
        ]
    )
    days = [d for d, _ in closes]
    ev = evaluate(
        TREND, closes, develop=(days[0], days[59]), score=(days[60], days[-1]),
        costs=Costs(), state_dir=tmp_path, run="r", catalog_version="v1",
    )  # fmt: skip
    assert ev.outcome == "pitched", ev.reason
    assert ev.scored is not None and ev.baseline_scored is not None
    assert ev.scored.net_pnl > ev.baseline_scored.net_pnl > -1e12


# --- task 1.4: the run, the pitch file and the CLI ------------------------------------------------


def _write_prices(path: Path, closes: list[tuple[str, float]]) -> None:
    path.write_text("date,close\n" + "\n".join(f"{d},{c}" for d, c in closes) + "\n")


def test_cli_run_pitches_a_winner_and_rejects_a_loser_with_no_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import socket  # noqa: PLC0415

    import msgspec.yaml  # noqa: PLC0415
    from typer.testing import CliRunner  # noqa: PLC0415

    from nautilus_trading.cli import app  # noqa: PLC0415

    def no_network(*_a: object, **_k: object) -> None:
        raise AssertionError("research must not open a connection")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    closes = _path(
        [
            (30, 100.0, 130.0),
            (30, 130.0, 100.0),
            (30, 100.0, 140.0),
            (30, 140.0, 100.0),
            (30, 100.0, 150.0),
        ]
    )
    days = [d for d, _ in closes]
    _write_prices(tmp_path / "spy.csv", closes)
    (tmp_path / "c.yaml").write_text(
        "candidates:\n"
        "  - {name: trend-3-8, strategy: ema_trend, params: {fast_ema_period: 3, slow_ema_period: 8}}\n"
        "  - {name: just-hold, strategy: hold_one, source: idea-generation}\n"
    )
    result = CliRunner().invoke(
        app,
        [
            "research", "run", "--candidates", str(tmp_path / "c.yaml"), "--prices", str(tmp_path / "spy.csv"),
            "--develop", f"{days[0]}:{days[59]}", "--score", f"{days[60]}:{days[-1]}", "--out", str(tmp_path / "out"),
        ],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    assert "Candidates tried: 2" in result.output
    pitch_files = list((tmp_path / "out" / "pitches").glob("*.yaml"))
    assert [p.name for p in pitch_files] == ["Trend-002.yaml"]  # Trend-001 is taken
    doc = msgspec.yaml.decode(pitch_files[0].read_bytes())
    assert doc["candidates_tried_in_run"] == 2
    assert "just-hold (idea-generation): rejected" in result.output
    assert "Decision" not in doc["properties"]
    assert len(list((tmp_path / "out" / "trials").glob("*.jsonl"))) == 1


def test_prices_from_one_minute_bars_become_new_york_days(tmp_path: Path) -> None:
    from nautilus_trading.pipeline.research import load_closes  # noqa: PLC0415

    (tmp_path / "m.csv").write_text(
        "timestamp,open,high,low,close,volume\n"
        "2026-01-05 15:00:00+00:00,1,1,1,10,5\n"
        "2026-01-05 20:59:00+00:00,1,1,1,11,5\n"
        "2026-01-06 15:00:00+00:00,1,1,1,12,5\n"
    )
    assert load_closes(tmp_path / "m.csv") == [("2026-01-05", 11.0), ("2026-01-06", 12.0)]
    (tmp_path / "bad.csv").write_text("a,b\n1,2\n")
    with pytest.raises(ValidationError, match="close column"):
        load_closes(tmp_path / "bad.csv")


def test_timestamp_utc_column_and_newest_first_order(tmp_path: Path) -> None:
    from nautilus_trading.pipeline.research import load_closes  # noqa: PLC0415

    (tmp_path / "m.csv").write_text(
        "timestamp_utc,open,high,low,close,volume\n"
        "2026-01-06T15:00:00+00:00,1,1,1,12,5\n"
        "2026-01-05T20:59:00+00:00,1,1,1,11,5\n"
        "2026-01-05T15:00:00+00:00,1,1,1,10,5\n"
    )
    assert load_closes(tmp_path / "m.csv") == [("2026-01-05", 11.0), ("2026-01-06", 12.0)]


def test_rsi_revert_trades_dips_and_closes_every_position(tmp_path: Path) -> None:
    from nautilus_trading.pipeline.research import Costs, run_candidate  # noqa: PLC0415

    # a saw-tooth of sharp dips and recoveries: the rule must buy and sell more than once
    legs = [(5, 100.0, 94.0), (5, 94.0, 101.0)] * 6
    closes = _path([(8, 100.0, 100.5), *legs])
    cand = Candidate("rsi", "rsi_revert", {"rsi_period": 3, "buy_below": 0.2, "sell_above": 0.7})
    result = run_candidate(cand, closes, Costs(fee_per_fill=0.01, slippage_ticks=0), tmp_path)
    assert result.round_trips >= 3
    assert result.fills == 2 * result.round_trips  # every buy has its sell


def test_rsi_revert_refuses_inverted_thresholds(tmp_path: Path) -> None:
    from nautilus_trading.pipeline.research import Costs, run_candidate  # noqa: PLC0415

    cand = Candidate("bad", "rsi_revert", {"buy_below": 0.7, "sell_above": 0.3})
    with pytest.raises(ValueError, match="buy_below"):
        run_candidate(cand, _path([(10, 100.0, 101.0)]), Costs(), tmp_path)


def test_failure_text_matches_the_kind_of_rule() -> None:
    from nautilus_trading.pipeline.research import _FAILS, next_pot_key  # noqa: PLC0415

    assert "dips" in _FAILS["rsi_revert"] and "trend rule" in _FAILS["ema_trend"]
    assert next_pot_key("rsi_revert", ["Rsi-001"]) == "Rsi-002"
