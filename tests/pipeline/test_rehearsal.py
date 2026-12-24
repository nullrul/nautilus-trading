"""The no-orders rehearsal (``rehearsal.py``) with a fake gateway and the backtest engine."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import pytest
from nautilus_trader.backtest.engine import BacktestEngine
from nautilus_trader.config import BacktestEngineConfig, LoggingConfig
from nautilus_trader.core.uuid import UUID4
from nautilus_trader.model.currencies import USD
from nautilus_trader.model.data import Bar, BarType
from nautilus_trader.model.enums import AccountType, OmsType, OrderSide
from nautilus_trader.model.identifiers import ClientOrderId, StrategyId, TraderId, Venue
from nautilus_trader.model.objects import Money, Price, Quantity
from nautilus_trader.model.orders import MarketOrder
from nautilus_trader.test_kit.providers import TestInstrumentProvider

from nautilus_trading.pipeline import rehearsal as rh
from nautilus_trading.pipeline.ledger import FillLedger
from nautilus_trading.pipeline.milestone_run import STOCK_BAR, STOCK_ID

pytestmark = pytest.mark.filterwarnings("ignore")

OPEN = datetime(2026, 12, 23, 15, 0, tzinfo=UTC)
CLOSED = datetime(2026, 12, 26, 15, 0, tzinfo=UTC)
MINUTE_NS = 60_000_000_000


@dataclass
class FakeGateway:
    port: int = 4002
    account: str = "DU7654321"

    def account_id(self) -> str:
        return self.account

    def close(self) -> None:
        pass


def _engine_with_spy_only(
    strategy: rh.RehearsalStrategy, bar_type: BarType = STOCK_BAR
) -> BacktestEngine:
    engine = BacktestEngine(BacktestEngineConfig(logging=LoggingConfig(bypass_logging=True)))
    engine.add_venue(
        venue=Venue("SMART"),
        oms_type=OmsType.NETTING,
        account_type=AccountType.MARGIN,
        base_currency=USD,
        starting_balances=[Money(100_000, USD)],
    )
    spy = TestInstrumentProvider.equity(symbol="SPY", venue="SMART")
    assert spy.id == STOCK_ID
    engine.add_instrument(spy)
    t0 = int(pd.Timestamp("2026-12-23 15:00", tz="UTC").value)
    bars = []
    for i in range(4):
        ts = t0 + i * MINUTE_NS
        px = Price.from_str("500.00")
        bars.append(Bar(bar_type, px, px, px, px, Quantity.from_int(100), ts, ts))
    engine.add_data(bars)
    engine.add_strategy(strategy)
    return engine


def _strategy(tmp_path: Path, *, check_bars: bool = True) -> rh.RehearsalStrategy:
    cfg = rh.RehearsalConfig(
        pot_id="Rehearsal", state_dir=str(tmp_path), wait_s=120, check_bars=check_bars
    )
    return rh.RehearsalStrategy(cfg, report=lambda _s: None)


def test_reports_what_is_missing_and_never_orders(tmp_path: Path) -> None:
    strategy = _strategy(tmp_path)
    engine = _engine_with_spy_only(strategy)
    engine.run()
    try:
        checks = strategy.findings.checks
        assert checks["SPY loaded"] == "SPY.SMART"
        assert checks["MES loaded"].startswith("FAILED")  # only SPY exists in this engine
        assert checks["files written from a timer"] == "ok"
        assert checks["SPY bars"] == "3 from IB bars, 0 built from ticks"
        assert checks["MES bars"].startswith("FAILED")
        assert checks["no orders"] == "ok"
        assert strategy.exit_code == 1
        assert not engine.cache.orders()
    finally:
        engine.dispose()


def test_files_can_be_written_from_another_thread(tmp_path: Path) -> None:
    """The failure at the 24 December open: a node timer thread hit a SQLite thread error."""
    strategy = _strategy(tmp_path, check_bars=False)
    engine = _engine_with_spy_only(strategy)
    engine.run()
    try:
        strategy.findings.checks.pop("files written from a timer", None)
        strategy._ledger = FillLedger(tmp_path / "again.sqlite")  # opened on this thread
        thread = threading.Thread(target=lambda: strategy._write_files(None))
        thread.start()
        thread.join()
        assert strategy.findings.checks["files written from a timer"] == "ok"
    finally:
        engine.dispose()


def test_a_live_account_stops_before_any_node(tmp_path: Path) -> None:
    started: list[object] = []
    code = rh.run(
        connect=lambda: FakeGateway(account="U1234567"),
        run_node=lambda *a: started.append(a),
        now=lambda: OPEN,
        state_dir=tmp_path,
    )
    assert code == 2
    assert started == []


def test_closed_market_skips_bars_and_exits_3(tmp_path: Path) -> None:
    seen: list[rh.RehearsalStrategy] = []

    def fake_node(config: object, strategy: rh.RehearsalStrategy) -> None:
        seen.append(strategy)
        strategy.exit_code = 0  # as if every other check had passed

    code = rh.run(
        connect=lambda: FakeGateway(), run_node=fake_node, now=lambda: CLOSED, state_dir=tmp_path
    )
    assert code == 3
    assert seen[0].config.check_bars is False  # type: ignore[attr-defined]


def test_open_market_checks_bars_and_uses_its_own_client_ids(tmp_path: Path) -> None:
    configs: list[object] = []

    def fake_node(config: object, strategy: rh.RehearsalStrategy) -> None:
        configs.append(config)
        strategy.exit_code = 0

    code = rh.run(
        connect=lambda: FakeGateway(), run_node=fake_node, now=lambda: OPEN, state_dir=tmp_path
    )
    assert code == 0
    cfg = configs[0]
    assert cfg.trader_id.value == "PAPER-Rehearsal"  # type: ignore[attr-defined]
    assert cfg.data_clients["IBKR"].ibg_client_id == rh.NODE_CLIENT_ID  # type: ignore[attr-defined]
    assert rh.NODE_CLIENT_ID not in (11, 91) and rh.PROBE_CLIENT_ID not in (11, 91)


def test_the_report_is_saved_and_a_crash_is_readable(tmp_path: Path) -> None:
    def crashing_node(config: object, strategy: rh.RehearsalStrategy) -> None:
        raise RuntimeError("no bars")

    code = rh.run(
        connect=lambda: FakeGateway(), run_node=crashing_node, now=lambda: OPEN, state_dir=tmp_path
    )
    assert code == 1
    assert "RuntimeError: no bars" in (tmp_path / "last-report.txt").read_text()

    strategy = _strategy(tmp_path)
    strategy.findings.passed("SPY loaded", "SPY.SMART")
    rh._print_report(strategy)
    saved = (tmp_path / "last-report.txt").read_text()
    assert "SPY loaded: SPY.SMART" in saved and "rehearsal passed" in saved


def test_bars_built_from_ticks_are_counted_apart_from_ib_bars(tmp_path: Path) -> None:
    strategy = _strategy(tmp_path)
    px = Price.from_str("500.00")
    bar = Bar(rh.STOCK_TICK_BAR, px, px, px, px, Quantity.from_int(100), 1, 1)
    strategy.on_bar(bar)
    assert strategy._bars == {str(rh.STOCK_TICK_BAR): 1}


def _order(strategy_id: str) -> MarketOrder:
    return MarketOrder(
        trader_id=TraderId("TESTER-000"),
        strategy_id=StrategyId(strategy_id),
        instrument_id=STOCK_ID,
        client_order_id=ClientOrderId(f"O-{strategy_id}"),
        order_side=OrderSide.BUY,
        quantity=Quantity.from_int(5),
        init_id=UUID4(),
        ts_init=0,
    )


def test_an_outside_order_already_on_the_account_is_not_ours(tmp_path: Path) -> None:
    strategy = _strategy(tmp_path)
    engine = _engine_with_spy_only(strategy)
    engine.cache.add_order(_order("EXTERNAL"))
    engine.run()
    try:
        assert strategy.findings.checks["no orders"].startswith("ok; 1 outside order")
    finally:
        engine.dispose()


def test_an_order_made_by_this_program_still_fails_the_check(tmp_path: Path) -> None:
    strategy = _strategy(tmp_path)
    engine = _engine_with_spy_only(strategy)
    engine.cache.add_order(_order("Rehearsal-000"))
    engine.run()
    try:
        assert strategy.findings.checks["no orders"] == "FAILED: 1 order(s) made by this program"
    finally:
        engine.dispose()
