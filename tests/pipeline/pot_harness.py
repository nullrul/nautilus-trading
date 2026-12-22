"""Backtest helpers for the pot tests: one instrument, hourly bars, and an engine. No IB Gateway."""

from __future__ import annotations

import pandas as pd
from nautilus_trader.backtest.engine import BacktestEngine
from nautilus_trader.config import BacktestEngineConfig, LoggingConfig
from nautilus_trader.model.currencies import USD
from nautilus_trader.model.data import Bar, BarType
from nautilus_trader.model.enums import AccountType, OmsType
from nautilus_trader.model.identifiers import Venue
from nautilus_trader.model.objects import Money, Price, Quantity
from nautilus_trader.test_kit.providers import TestInstrumentProvider

INST = TestInstrumentProvider.equity(symbol="AAA", venue="XNAS")
BAR_TYPE = BarType.from_str(f"{INST.id}-1-HOUR-LAST-EXTERNAL")
HOUR_NS = 3_600_000_000_000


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
