"""Spike part 2: a per-pot risk layer inside the strategy base class, run in a backtest.

Run: cd nautilus && uv run --with 'nautilus_trader[ib]==1.224.0' python <this file>
No IB Gateway, no orders. Every order a pot submits passes `PotStrategy.submit_order`, so a strategy
cannot skip the checks the way it can skip RiskGuard's voluntary `_check_order` call.
"""
import os
import sqlite3
import tempfile
from datetime import datetime, timezone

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

TMP = tempfile.mkdtemp()
KILL = os.path.join(TMP, "KILL")
DB = os.path.join(TMP, "audit.sqlite")
inst = TestInstrumentProvider.equity(symbol="AAA", venue="XNAS")
bar_type = BarType.from_str(f"{inst.id}-1-HOUR-LAST-EXTERNAL")


class PotCfg(StrategyConfig, frozen=True):
    start_money: float = 10_000.0
    daily_loss_limit: float = 1e12  # money
    drawdown_stop_pct: float = 1e12  # percent of start money, stays paused until resumed
    max_position_notional: float = 1e12
    qty: int = 10


class PotStrategy(Strategy):
    """Base class every pot strategy extends; the checks live in submit_order."""

    def __init__(self, config: PotCfg) -> None:
        super().__init__(config)
        self.last = 0.0
        self.day = None
        self.day_start_equity = config.start_money
        self.day_halted = False
        self.paused = False  # drawdown stop: needs a human resume
        self.db = sqlite3.connect(DB)
        self.db.execute("CREATE TABLE IF NOT EXISTS audit(ts TEXT, pot TEXT, side TEXT, qty INT, accepted INT, reason TEXT)")

    def pot_equity(self) -> float:
        eq = self.config.start_money
        for p in self.cache.positions(strategy_id=self.id):
            eq += p.realized_pnl.as_double()
            if p.is_open and self.last:
                eq += p.unrealized_pnl(Price.from_str(f"{self.last:.2f}")).as_double()
        return eq

    def open_notional(self) -> float:
        return sum(float(p.quantity) * self.last for p in self.cache.positions_open(strategy_id=self.id))

    def _audit(self, ts: int, order, ok: bool, reason: str) -> None:
        self.db.execute("INSERT INTO audit VALUES (?,?,?,?,?,?)",
                        (pd.Timestamp(ts, tz="UTC").isoformat(), str(self.id), order.side.name, int(order.quantity), int(ok), reason))
        self.db.commit()

    def submit_order(self, order, position_id=None, client_id=None, params=None) -> None:  # type: ignore[override]
        ts = self.clock.timestamp_ns()
        closing = order.is_reduce_only
        reason = ""
        if os.path.exists(KILL):
            reason = "kill_switch"
        elif not closing:
            eq = self.pot_equity()
            if self.paused or (self.config.start_money - eq) / self.config.start_money * 100 >= self.config.drawdown_stop_pct:
                self.paused = True
                reason = "drawdown_stop"
            elif self.day_halted or self.day_start_equity - eq >= self.config.daily_loss_limit:
                self.day_halted = True
                reason = "daily_loss"
            elif self.open_notional() + float(order.quantity) * self.last > self.config.max_position_notional:
                reason = "position_cap"
        self._audit(ts, order, reason == "", reason)
        if reason == "":
            super().submit_order(order, position_id, client_id, params)

    def on_bar(self, bar: Bar) -> None:
        self.last = bar.close.as_double()
        day = datetime.fromtimestamp(bar.ts_event / 1e9, tz=timezone.utc).date()
        if day != self.day:  # new trading day: reset the daily limit
            self.day, self.day_halted, self.day_start_equity = day, False, self.pot_equity()
        self.submit_order(self.order_factory.market(inst.id, OrderSide.BUY, Quantity.from_int(self.config.qty)))


class Operator(Strategy):
    """Stands in for the human: flips the kill switch at hour 60."""

    def on_start(self) -> None:
        self.subscribe_bars(bar_type)
        self.n = 0

    def on_bar(self, bar: Bar) -> None:
        self.n += 1
        if self.n == 60:
            open(KILL, "w").close()


class Pot(PotStrategy):
    def on_start(self) -> None:
        self.subscribe_bars(bar_type)


def price_at(i: int) -> float:
    return 100.0 if i < 24 else (100.0 - 12.0 * (i - 24) / 23 if i < 48 else 88.0)


bars = []
t0 = int(pd.Timestamp("2026-01-05", tz="UTC").value)
for i in range(72):
    ts = t0 + i * 3_600_000_000_000
    p = price_at(i)
    bars.append(Bar(bar_type, Price.from_str(f"{p:.2f}"), Price.from_str(f"{p+.01:.2f}"), Price.from_str(f"{p-.01:.2f}"),
                    Price.from_str(f"{p:.2f}"), Quantity.from_int(1000), ts + 3_599_000_000_000, ts + 3_599_000_000_000))

engine = BacktestEngine(BacktestEngineConfig(logging=LoggingConfig(bypass_logging=True)))
engine.add_venue(venue=Venue("XNAS"), oms_type=OmsType.NETTING, account_type=AccountType.MARGIN,
                 base_currency=USD, starting_balances=[Money(1_000_000, USD)])
engine.add_instrument(inst)
engine.add_data(bars)
for sid, cfg in {"A": PotCfg(daily_loss_limit=300), "B": PotCfg(drawdown_stop_pct=5.0), "C": PotCfg(max_position_notional=2000)}.items():
    engine.add_strategy(Pot(PotCfg(**{k: getattr(cfg, k) for k in ("start_money","daily_loss_limit","drawdown_stop_pct","max_position_notional","qty")}, strategy_id=f"Pot{sid}-001", oms_type="HEDGING")))
engine.add_strategy(Operator())
engine.run()

db = sqlite3.connect(DB)
def n(pot, reason, day=None):
    q = "SELECT COUNT(*) FROM audit WHERE pot LIKE ? AND reason=?"
    a = [f"Pot{pot}%", reason]
    if day:
        q += " AND ts LIKE ?"; a.append(f"2026-01-{day}%")
    return db.execute(q, a).fetchone()[0]

print("rows:", db.execute("SELECT pot, accepted, reason, COUNT(*) FROM audit GROUP BY 1,2,3 ORDER BY 1,2,3").fetchall())
assert n("A", "daily_loss", "06") > 0, "A should stop for the rest of day 2"
assert db.execute("SELECT COUNT(*) FROM audit WHERE pot LIKE 'PotA%' AND accepted=1 AND ts LIKE '2026-01-07%' AND ts < '2026-01-07T12'").fetchone()[0] > 0, "A resumes on day 3"
assert n("B", "drawdown_stop", "07") > 0, "B stays paused on day 3"
assert n("C", "position_cap") > 0
assert all(n(p, "kill_switch") > 0 for p in "ABC"), "kill switch stops every pot"
print("PASS: daily loss, drawdown stop, position cap, kill switch and audit log all work in a backtest")
