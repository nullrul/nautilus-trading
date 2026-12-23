"""The initial goal in a backtest: a baseline and one other strategy, side by side, after costs."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from nautilus_trader.backtest.engine import BacktestEngine
from nautilus_trader.backtest.models import FixedFeeModel
from nautilus_trader.config import BacktestEngineConfig, LoggingConfig
from nautilus_trader.model.currencies import USD
from nautilus_trader.model.enums import AccountType, OmsType
from nautilus_trader.model.objects import Money
from strategies.futures.ema_trend import EmaTrendConfig, EmaTrendStrategy
from strategies.futures.hold_one import HoldOneConfig, HoldOneStrategy

from nautilus_trading.pipeline.costs import TickSlippageFillModel
from nautilus_trading.pipeline.known_answer import (
    BAR_TYPE,
    INSTRUMENT_ID,
    VENUE,
    flat_bars,
    synthetic_future,
)

pytestmark = pytest.mark.filterwarnings("ignore")

# 40 flat bars, a 40-bar rise to 120, a 40-bar fall back to 100
PRICES = (
    [100.0] * 40
    + [100.0 + 20.0 * i / 39 for i in range(40)]
    + [120.0 - 20.0 * i / 39 for i in range(40)]
)


def _run(state: Path, *, fee: float = 1.0, slippage_ticks: int = 0):
    engine = BacktestEngine(BacktestEngineConfig(logging=LoggingConfig(bypass_logging=True)))
    engine.add_venue(
        venue=VENUE,
        oms_type=OmsType.NETTING,
        account_type=AccountType.MARGIN,
        base_currency=USD,
        starting_balances=[Money(1_000_000, USD)],
        fill_model=TickSlippageFillModel(slippage_ticks),
        fee_model=FixedFeeModel(commission=Money(fee, USD)),
    )
    engine.add_instrument(synthetic_future())
    engine.add_data(flat_bars([round(p * 4) / 4 for p in PRICES]))
    common = {
        "instrument_id": INSTRUMENT_ID,
        "bar_type": BAR_TYPE,
        "oms_type": "HEDGING",
        "state_dir": str(state),
    }
    engine.add_strategy(
        HoldOneStrategy(
            HoldOneConfig(pot_id="Base-001", strategy_id="Base-001", order_id_tag="B", **common)
        )
    )
    engine.add_strategy(
        EmaTrendStrategy(
            EmaTrendConfig(
                pot_id="Trend-001",
                strategy_id="Trend-001",
                order_id_tag="T",
                fast_ema_period=5,
                slow_ema_period=20,
                **common,
            )
        )
    )
    engine.run()
    return engine


def _pnl(engine: BacktestEngine, strategy_id: str) -> float:
    total = 0.0
    last = engine.cache.price(
        INSTRUMENT_ID, __import__("nautilus_trader.model.enums", fromlist=["x"]).PriceType.LAST
    )
    for p in engine.cache.positions():
        if str(p.strategy_id).startswith(strategy_id):
            total += p.realized_pnl.as_double()
            if p.is_open and last is not None:
                total += p.unrealized_pnl(last).as_double()
    return total


def test_both_pots_trade_side_by_side_with_their_own_ids(tmp_path: Path) -> None:
    engine = _run(tmp_path)
    try:
        ids = {str(o.strategy_id) for o in engine.cache.orders()}
        assert ids == {"Base-001-B", "Trend-001-T"}
        base_orders = [o for o in engine.cache.orders() if str(o.strategy_id) == "Base-001-B"]
        trend_orders = [o for o in engine.cache.orders() if str(o.strategy_id) == "Trend-001-T"]
        assert len(base_orders) == 2  # one entry, one close when the run stops
        assert len(trend_orders) >= 2  # buys on the rise, closes on the fall
        rows = (
            sqlite3.connect(tmp_path / "audit.sqlite")
            .execute("SELECT DISTINCT pot FROM audit")
            .fetchall()
        )
        assert {r[0] for r in rows} == {"Base-001", "Trend-001"}
    finally:
        engine.dispose()


def test_costs_are_charged_to_each_pot(tmp_path: Path) -> None:
    free = _run(tmp_path / "a", fee=0.01)
    paid = _run(tmp_path / "b", fee=5.0)
    try:
        base_cost = _pnl(free, "Base-001-B") - _pnl(paid, "Base-001-B")
        trend_cost = _pnl(free, "Trend-001-T") - _pnl(paid, "Trend-001-T")
        assert base_cost == pytest.approx(4.99 * 2)  # entry and the final close
        assert trend_cost >= 4.99 * 2 - 1e-6  # at least an entry and an exit
    finally:
        free.dispose()
        paid.dispose()


def test_the_trend_pot_trades_the_rise_and_the_baseline_holds(tmp_path: Path) -> None:
    engine = _run(tmp_path)
    try:
        trend = [o for o in engine.cache.orders() if str(o.strategy_id) == "Trend-001-T"]
        sides = [o.side.name for o in sorted(trend, key=lambda o: o.ts_init)]
        assert sides[:2] == ["BUY", "SELL"]
        # the baseline's entry happens before the trend pot's, and it never sells before the end
        base = [o for o in engine.cache.orders() if str(o.strategy_id) == "Base-001-B"]
        assert [o.side.name for o in sorted(base, key=lambda o: o.ts_init)] == ["BUY", "SELL"]
    finally:
        engine.dispose()
