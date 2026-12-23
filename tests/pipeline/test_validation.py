"""Scenarios of specs/validation and specs/run-manifest, all without an engine except one."""

from __future__ import annotations

from pathlib import Path

import pytest

from nautilus_trading.pipeline.known_answer import run_round_trip, write_validated_run
from nautilus_trading.pipeline.ledger import FillLedger, FillRecord, reconcile
from nautilus_trading.pipeline.manifest import build_manifest, load_manifest
from nautilus_trading.pipeline.validation import (
    AlreadyScored,
    Scorecard,
    ValidationError,
    Window,
    approve,
    baseline_flat,
    baseline_one_contract,
    decide,
    freeze,
    is_approved,
    score_once,
    score_positions,
)

PRICES = [100.0, 101.0, 102.0, 101.0, 103.0]


def _manifest(**config: object):
    return build_manifest(
        pot_id="ref",
        strategy="reference_roundtrip",
        config={"trade_size": 1, **config},
        catalog_version="synthetic-1",
        instrument_id="TSTH7.SIM",
        code_commit="abc",
        nautilus_version="1.231.0",
    )


DEV, SCORE = Window("2026-01-01", "2026-06-30"), Window("2026-07-01", "2026-12-01")


def test_scoring_matches_hand_arithmetic() -> None:
    # hold through all four moves: (+1 +1 -1 +2) = 3 points * 10 = 30, fees 1 in + 1 out = 2
    card = score_positions(PRICES, [1, 1, 1, 1], multiplier=10, fee_per_side=1)
    assert card.net_pnl == 28.0
    assert card.max_drawdown == 10.0  # the fall from 102 to 101
    assert card.time_exposed == 1.0


def test_baselines() -> None:
    assert baseline_flat(4) == Scorecard(0.0, 0.0, 0.0)
    fixed = baseline_one_contract(PRICES, multiplier=10, fee_per_side=1)
    assert fixed.net_pnl == 28.0
    assert fixed.time_exposed == 1.0


def test_costs_erase_the_result() -> None:
    # Two quick round trips earn 20 gross; the fees of 4 sides at 3 each (12) at normal cost leave
    # 8, but the stress (x2) costs 24 and loses to staying flat.
    prices = [100.0, 101.0, 100.0, 101.0, 100.0]
    positions = [1, 0, 1, 0]
    normal = score_positions(prices, positions, multiplier=10, fee_per_side=3)
    stressed = score_positions(prices, positions, multiplier=10, fee_per_side=3, cost_factor=2.0)
    assert normal.net_pnl > 0 > stressed.net_pnl
    decision = decide(prices, positions, multiplier=10, fee_per_side=3)
    assert not decision.propose
    assert "flat" in decision.reason


def test_missing_inputs_give_no_proposal() -> None:
    assert not decide(None, [1], multiplier=10, fee_per_side=1).propose
    assert not decide(PRICES, [1, 1, 1, 1], multiplier=None, fee_per_side=1).propose
    assert not decide(PRICES, [1, 1], multiplier=10, fee_per_side=1).propose  # lengths disagree


def test_a_candidate_that_beats_both_baselines_is_proposed() -> None:
    # Skips the one down move: better than holding through it, and positive after stressed costs.
    decision = decide(PRICES, [1, 1, 0, 1], multiplier=10, fee_per_side=1)
    assert decision.propose, decision.reason


def test_a_candidate_that_loses_to_holding_is_not_proposed() -> None:
    prices = [100.0, 101.0, 102.0, 103.0, 104.0]
    decision = decide(prices, [1, 0, 0, 0], multiplier=10, fee_per_side=1)
    assert not decision.propose
    assert "fixed" in decision.reason


def test_freeze_then_score_once(tmp_path: Path) -> None:
    manifest = _manifest()
    freeze(tmp_path, manifest, develop=DEV, score=SCORE)
    score_once(tmp_path, manifest, Scorecard(10.0, 2.0, 0.5))
    with pytest.raises(AlreadyScored):
        score_once(tmp_path, manifest, Scorecard(99.0, 0.0, 0.5))


def test_cannot_score_before_freezing(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="not frozen"):
        score_once(tmp_path, _manifest(), Scorecard(1.0, 0.0, 0.1))


def test_scoring_window_must_come_after_development(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="after the development"):
        freeze(tmp_path, _manifest(), develop=DEV, score=Window("2026-03-01", "2026-09-01"))


def test_duplicate_approval_activates_once(tmp_path: Path) -> None:
    manifest = _manifest()
    freeze(tmp_path, manifest, develop=DEV, score=SCORE)
    score_once(tmp_path, manifest, Scorecard(10.0, 2.0, 0.5))
    assert approve(tmp_path, manifest) is True
    assert approve(tmp_path, manifest) is False
    assert len(list((tmp_path / "approvals").iterdir())) == 1
    assert is_approved(tmp_path, manifest)


def test_changed_inputs_need_a_new_review(tmp_path: Path) -> None:
    manifest = _manifest()
    freeze(tmp_path, manifest, develop=DEV, score=SCORE)
    score_once(tmp_path, manifest, Scorecard(10.0, 2.0, 0.5))
    approve(tmp_path, manifest)
    assert not is_approved(tmp_path, _manifest(trade_size=2))


def test_unscored_candidate_cannot_be_approved(tmp_path: Path) -> None:
    manifest = _manifest()
    freeze(tmp_path, manifest, develop=DEV, score=SCORE)
    with pytest.raises(ValidationError, match="scored"):
        approve(tmp_path, manifest)


def test_restart_books_each_fill_once(tmp_path: Path) -> None:
    fill = FillRecord("O-1", "T-1", "TSTH7.SIM", "BUY", 1.0, 100.0)
    ledger = FillLedger(tmp_path / "fills.sqlite")
    ledger.record_order("O-1", "TSTH7.SIM", "BUY", 1.0)
    assert ledger.record_fill(fill)
    ledger.close()
    # restart: a new ledger on the same file, and the venue reports the fill again plus a new one
    again = FillLedger(tmp_path / "fills.sqlite")
    second = FillRecord("O-1", "T-2", "TSTH7.SIM", "BUY", 1.0, 100.5)
    booked = reconcile(again, [fill, second])
    assert booked == [second]
    assert [f.fill_id for f in again.fills()] == ["T-1", "T-2"]
    again.close()


def test_fill_without_an_order_is_a_break(tmp_path: Path) -> None:
    ledger = FillLedger(tmp_path / "fills.sqlite")
    ledger.record_fill(FillRecord("O-9", "T-1", "TSTH7.SIM", "BUY", 1.0, 100.0))
    assert ledger.unknown_fills() == ["O-9"]
    ledger.close()


def test_passing_backtest_leaves_manifest_and_fill_log(tmp_path: Path) -> None:
    result = run_round_trip(slippage_ticks=1)
    assert result.net_pnl == 3.0
    manifest = _manifest()
    write_validated_run(tmp_path, result, manifest)
    loaded = load_manifest(
        tmp_path / "manifest.yaml",
        catalog_version="synthetic-1",
        instrument_id="TSTH7.SIM",
        code_commit="abc",
        nautilus_version="1.231.0",
    )
    assert loaded == manifest
    ledger = FillLedger(tmp_path / "fills.sqlite")
    assert [f.side for f in ledger.fills()] == ["BUY", "SELL"]
    assert ledger.unknown_fills() == []
    ledger.close()
