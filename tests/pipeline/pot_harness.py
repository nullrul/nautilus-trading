"""Backtest harness for the per-pot risk layer (task 1.2), the starting point for task group 3.

Every order a pot submits passes ``PotStrategy.submit_order``, so a strategy cannot skip the
checks the way it can skip RiskGuard's voluntary ``_check_order`` call. No IB Gateway, no orders.
"""

from __future__ import annotations

import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
from nautilus_trader.backtest.engine import BacktestEngine
from nautilus_trader.config import BacktestEngineConfig, LoggingConfig, StrategyConfig
from nautilus_trader.model.currencies import USD
from nautilus_trader.model.data import Bar, BarType
from nautilus_trader.model.enums import AccountType, OmsType, OrderSide
from nautilus_trader.model.identifiers import Venue
from nautilus_trader.model.objects import Money, Price, Quantity
from nautilus_trader.test_kit.providers import TestInstrumentProvider
from nautilus_trader.trading.strategy import Strategy

INST = TestInstrumentProvider.equity(symbol="AAA", venue="XNAS")
BAR_TYPE = BarType.from_str(f"{INST.id}-1-HOUR-LAST-EXTERNAL")
HOUR_NS = 3_600_000_000_000


class PotCfg(StrategyConfig, frozen=True):  # type: ignore[call-arg]
    start_money: float = 10_000.0
    daily_loss_limit: float = 1e12  # money
    drawdown_stop_pct: float = 1e12  # percent of start money; stays paused until resumed
    max_position_notional: float = 1e12
    qty: int = 10
    kill_path: str = ""
    db_path: str = ""


class PotStrategy(Strategy):
    """Base class every pot strategy extends; the checks live in submit_order."""

    def __init__(self, config: PotCfg) -> None:
        super().__init__(config)
        self.last = 0.0
        self.day = None
        self.day_start_equity = config.start_money
        self.day_halted = False
        self.paused = False  # drawdown stop: needs a person to resume
        self.db = sqlite3.connect(config.db_path)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS audit"
            "(ts TEXT, pot TEXT, side TEXT, qty INT, accepted INT, reason TEXT)"
        )

    def pot_equity(self) -> float:
        eq = self.config.start_money
        for p in self.cache.positions(strategy_id=self.id):
            eq += p.realized_pnl.as_double()
            if p.is_open and self.last:
                eq += p.unrealized_pnl(Price.from_str(f"{self.last:.2f}")).as_double()
        return eq

    def open_notional(self) -> float:
        return sum(
            float(p.quantity) * self.last for p in self.cache.positions_open(strategy_id=self.id)
        )

    def _audit(self, ts: int, order, ok: bool, reason: str) -> None:  # noqa: ANN001
        self.db.execute(
            "INSERT INTO audit VALUES (?,?,?,?,?,?)",
            (
                pd.Timestamp(ts, tz="UTC").isoformat(),
                str(self.id),
                order.side.name,
                int(order.quantity),
                int(ok),
                reason,
            ),
        )
        self.db.commit()

    def submit_order(self, order, position_id=None, client_id=None, params=None) -> None:  # type: ignore[no-untyped-def,override]  # noqa: ANN001
        cfg = self.config
        reason = ""
        if os.path.exists(cfg.kill_path):
            reason = "kill_switch"
        elif not order.is_reduce_only:
            eq = self.pot_equity()
            if self.paused or (cfg.start_money - eq) / cfg.start_money * 100 >= cfg.drawdown_stop_pct:
                self.paused = True
                reason = "drawdown_stop"
            elif self.day_halted or self.day_start_equity - eq >= cfg.daily_loss_limit:
                self.day_halted = True
                reason = "daily_loss"
            elif self.open_notional() + float(order.quantity) * self.last > cfg.max_position_notional:
                reason = "position_cap"
        self._audit(self.clock.timestamp_ns(), order, reason == "", reason)
        if reason == "":
            super().submit_order(order, position_id, client_id, params)

    def on_start(self) -> None:
        self.subscribe_bars(BAR_TYPE)

    def on_bar(self, bar: Bar) -> None:
        self.last = bar.close.as_double()
        day = datetime.fromtimestamp(bar.ts_event / 1e9, tz=UTC).date()
        if day != self.day:  # new trading day: the daily limit resets
            self.day, self.day_halted, self.day_start_equity = day, False, self.pot_equity()
        self.submit_order(
            self.order_factory.market(INST.id, OrderSide.BUY, Quantity.from_int(self.config.qty))
        )


class Operator(Strategy):
    """Stands in for the person: turns the kill switch on at hour 60."""

    def on_start(self) -> None:
        self.subscribe_bars(BAR_TYPE)
        self.n = 0

    def on_bar(self, bar: Bar) -> None:  # noqa: ARG002
        self.n += 1
        if self.n == 60:
            Path(self.config.kill_path).touch()


class OperatorCfg(StrategyConfig, frozen=True):  # type: ignore[call-arg]
    kill_path: str = ""


def price_at(i: int) -> float:
    """Flat for a day, then down 12 over day two, then flat at 88 for day three."""
    if i < 24:
        return 100.0
    return 100.0 - 12.0 * (i - 24) / 23 if i < 48 else 88.0


def hourly_bars(n: int = 72) -> list[Bar]:
    t0 = int(pd.Timestamp("2026-01-05", tz="UTC").value)
    bars = []
    for i in range(n):
        ts = t0 + i * HOUR_NS + HOUR_NS - 1_000_000_000
        p = price_at(i)
        bars.append(
            Bar(
                BAR_TYPE,
                Price.from_str(f"{p:.2f}"),
                Price.from_str(f"{p + 0.01:.2f}"),
                Price.from_str(f"{p - 0.01:.2f}"),
                Price.from_str(f"{p:.2f}"),
                Quantity.from_int(1000),
                ts,
                ts,
            )
        )
    return bars


def new_engine(account_type: AccountType = AccountType.MARGIN) -> BacktestEngine:
    # bypass_logging: Nautilus's Rust logger panics on a second init in one process
    engine = BacktestEngine(BacktestEngineConfig(logging=LoggingConfig(bypass_logging=True)))
    engine.add_venue(
        venue=Venue("XNAS"),
        oms_type=OmsType.NETTING,
        account_type=account_type,
        base_currency=USD,
        starting_balances=[Money(1_000_000, USD)],
    )
    engine.add_instrument(INST)
    return engine
