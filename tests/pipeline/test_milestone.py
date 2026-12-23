"""Scenarios of specs/broker-milestone with a fake venue: Nautilus's backtest engine. No gateway."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
from nautilus_trader.backtest.engine import BacktestEngine
from nautilus_trader.backtest.models import FixedFeeModel
from nautilus_trader.config import BacktestEngineConfig, LoggingConfig
from nautilus_trader.model.currencies import USD
from nautilus_trader.model.data import Bar, BarType
from nautilus_trader.model.enums import AccountType, OmsType
from nautilus_trader.model.identifiers import InstrumentId
from nautilus_trader.model.objects import Money, Price, Quantity
from nautilus_trader.test_kit.providers import TestInstrumentProvider

from nautilus_trading.pipeline.known_answer import (
    BAR_TYPE as FUT_BAR,
)
from nautilus_trading.pipeline.known_answer import (
    INSTRUMENT_ID as FUT_ID,
)
from nautilus_trading.pipeline.known_answer import (
    VENUE,
    flat_bars,
    synthetic_future,
)
from nautilus_trading.pipeline.ledger import FillLedger
from nautilus_trading.pipeline.milestone import (
    ContractMismatch,
    ContractTerms,
    MilestoneConfig,
    MilestoneStrategy,
    verify_contract,
)

pytestmark = pytest.mark.filterwarnings("ignore")

TERMS = ContractTerms("2027-03-19", 10, 0.25, "USD", "SIM")
STOCK = TestInstrumentProvider.equity(symbol="AAA", venue="SIM")
STOCK_BAR = BarType.from_str(f"{STOCK.id}-1-HOUR-LAST-EXTERNAL")
_HOUR = 3_600_000_000_000


def _stock_bars(n: int) -> list[Bar]:
    start = int(pd.Timestamp("2027-01-04", tz="UTC").value)
    out = []
    for i in range(n):
        ts = start + i * _HOUR + _HOUR - 1_000_000_000  # same close times as the future's bars
        p = Price.from_str("50.00")
        out.append(Bar(STOCK_BAR, p, p, p, p, Quantity.from_int(1000), ts, ts))
    return out


def _run(state: Path, *, contract=None):
    engine = BacktestEngine(BacktestEngineConfig(logging=LoggingConfig(bypass_logging=True)))
    engine.add_venue(
        venue=VENUE,
        oms_type=OmsType.NETTING,
        account_type=AccountType.MARGIN,
        base_currency=USD,
        starting_balances=[Money(1_000_000, USD)],
        fee_model=FixedFeeModel(commission=Money(1, USD)),
    )
    engine.add_instrument(STOCK)
    engine.add_instrument(contract or synthetic_future())
    engine.add_data(_stock_bars(8))
    engine.add_data(flat_bars([100.0 + i for i in range(8)]))
    strategy = MilestoneStrategy(
        MilestoneConfig(
            pot_id="Mile-001",
            state_dir=str(state),
            stock_id=STOCK.id,
            stock_bar_type=STOCK_BAR,
            future_id=FUT_ID,
            future_bar_type=FUT_BAR,
            close_future_on_bar=5,
        )
    )
    engine.add_strategy(strategy)
    return engine, strategy


def test_the_contract_terms_are_verified() -> None:
    verify_contract(synthetic_future(), TERMS, today="2026-12-23")


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"multiplier": 50}, "multiplier"),
        ({"tick": 0.5}, "tick"),
        ({"expiry": "2027-06-18"}, "expiry"),
        ({"currency": "EUR"}, "currency"),
        ({"exchange": "CME"}, "exchange"),
    ],
)
def test_a_wrong_term_is_named(change: dict, field: str) -> None:
    terms = ContractTerms(**{**TERMS.__dict__, **change})
    with pytest.raises(ContractMismatch, match=field):
        verify_contract(synthetic_future(), terms, today="2026-12-23")


def test_an_expired_contract_is_refused() -> None:
    with pytest.raises(ContractMismatch, match="expires"):
        verify_contract(synthetic_future(), TERMS, today="2027-03-19")


def test_both_fills_match_their_orders(tmp_path: Path) -> None:
    engine, strategy = _run(tmp_path)
    engine.run()
    try:
        assert (
            strategy.sync_fills() == 4
        )  # stock buy, future buy, future close, stock close at stop
        assert strategy.problems() == []
    finally:
        strategy.close_ledger()
        engine.dispose()


def test_the_future_ends_flat_and_is_not_rolled(tmp_path: Path) -> None:
    engine, strategy = _run(tmp_path)
    engine.run()
    try:
        future_open = [p for p in engine.cache.positions_open() if p.instrument_id == FUT_ID]
        assert future_open == []
        assert all(str(o.instrument_id) != "TSTM7.SIM" for o in engine.cache.orders())
    finally:
        strategy.close_ledger()
        engine.dispose()


def test_a_restart_after_submission_books_each_fill_once(tmp_path: Path) -> None:
    engine, strategy = _run(tmp_path)
    engine.run()
    try:
        first = strategy.sync_fills()
        strategy.close_ledger()
        # restart: a new ledger on the same file; the venue reports the same fills again
        again = FillLedger(tmp_path / "milestone.sqlite")
        assert len(again.fills()) == first
        assert again.mismatches() == []
        again.close()
        # and a second sync after the restart books nothing new
        strategy._ledger = FillLedger(tmp_path / "milestone.sqlite")  # noqa: SLF001
        assert strategy.sync_fills() == 0
    finally:
        strategy.close_ledger()
        engine.dispose()


def test_a_missing_fill_is_a_break(tmp_path: Path) -> None:
    ledger = FillLedger(tmp_path / "x.sqlite")
    ledger.record_order("O-1", str(InstrumentId.from_str("AAA.SIM")), "BUY", 1.0)
    assert ledger.mismatches() == ["order O-1 has no fill"]
    ledger.close()
