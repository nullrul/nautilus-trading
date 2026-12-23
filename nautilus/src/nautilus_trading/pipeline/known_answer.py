"""The known-answer backtest: one round trip on a synthetic dated futures contract.

The contract has a multiplier of 10 and a tick of 0.25, so the answer can be worked out by hand.
This runs inside Nautilus's own backtest engine; there is no second simulator.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd  # type: ignore[import-untyped]
from nautilus_trader.backtest.engine import BacktestEngine
from nautilus_trader.backtest.models import FixedFeeModel
from nautilus_trader.config import BacktestEngineConfig, LoggingConfig
from nautilus_trader.model.currencies import USD
from nautilus_trader.model.data import Bar, BarType
from nautilus_trader.model.enums import AccountType, AssetClass, OmsType
from nautilus_trader.model.events import OrderFilled
from nautilus_trader.model.identifiers import InstrumentId, Symbol, Venue
from nautilus_trader.model.instruments import FuturesContract
from nautilus_trader.model.objects import Money, Price, Quantity
from nautilus_trader.trading.strategy import Strategy

from nautilus_trading.pipeline.costs import TickSlippageFillModel
from nautilus_trading.pipeline.ledger import FillLedger, FillRecord
from nautilus_trading.pipeline.manifest import Manifest, write_manifest

VENUE = Venue("SIM")
INSTRUMENT_ID = InstrumentId(Symbol("TSTH7"), VENUE)
BAR_TYPE = BarType.from_str(f"{INSTRUMENT_ID}-1-HOUR-LAST-EXTERNAL")
START_BALANCE = 100_000.0
_HOUR_NS = 3_600_000_000_000


@dataclass(frozen=True)
class RoundTripResult:
    net_pnl: float
    fill_prices: tuple[float, ...]
    fills: tuple[FillRecord, ...]
    final_balance: float
    multiplier: int
    tick: float
    expiry: str


def synthetic_future() -> FuturesContract:
    """A dated contract, expiring 19 March 2027, with every term explicit."""
    return FuturesContract(
        instrument_id=INSTRUMENT_ID,
        raw_symbol=Symbol("TSTH7"),
        asset_class=AssetClass.INDEX,
        currency=USD,
        price_precision=2,
        price_increment=Price.from_str("0.25"),
        multiplier=Quantity.from_int(10),
        lot_size=Quantity.from_int(1),
        underlying="TST",
        activation_ns=int(pd.Timestamp("2026-12-01", tz="UTC").value),
        expiration_ns=int(pd.Timestamp("2027-03-19", tz="UTC").value),
        ts_event=0,
        ts_init=0,
    )


def flat_bars(prices: list[float]) -> list[Bar]:
    """One flat hourly bar per price, so an order fills at exactly the next bar's price."""
    start = int(pd.Timestamp("2027-01-04", tz="UTC").value)
    bars = []
    for i, price in enumerate(prices):
        ts = start + i * _HOUR_NS + _HOUR_NS - 1_000_000_000
        p = Price.from_str(f"{price:.2f}")
        bars.append(Bar(BAR_TYPE, p, p, p, p, Quantity.from_int(100), ts, ts))
    return bars


def run_round_trip(
    *,
    entry_price: float = 100.0,
    exit_price: float = 101.0,
    fee: float = 1.0,
    slippage_ticks: int = 0,
) -> RoundTripResult:
    """Buy at ``entry_price`` and close at ``exit_price`` with the reference strategy."""
    contract = synthetic_future()
    engine = BacktestEngine(BacktestEngineConfig(logging=LoggingConfig(bypass_logging=True)))
    engine.add_venue(
        venue=VENUE,
        oms_type=OmsType.NETTING,
        account_type=AccountType.MARGIN,
        base_currency=USD,
        starting_balances=[Money(START_BALANCE, USD)],
        fill_model=TickSlippageFillModel(slippage_ticks),
        fee_model=FixedFeeModel(commission=Money(fee, USD)),
    )
    engine.add_instrument(contract)
    engine.add_data(flat_bars([entry_price, entry_price, exit_price, exit_price, exit_price]))
    engine.add_strategy(_reference_strategy())
    engine.run()
    try:
        fills = sorted(engine.cache.orders(), key=lambda o: o.ts_init)
        records = tuple(
            FillRecord(
                order_id=str(event.client_order_id),
                fill_id=str(event.trade_id),
                instrument=str(event.instrument_id),
                side=event.order_side.name,
                quantity=float(event.last_qty),
                price=float(event.last_px),
            )
            for order in fills
            for event in order.events
            if isinstance(event, OrderFilled)
        )
        position = engine.cache.positions()[0]
        account = engine.portfolio.account(VENUE)
        return RoundTripResult(
            net_pnl=position.realized_pnl.as_double(),
            fill_prices=tuple(float(o.avg_px) for o in fills),
            fills=records,
            final_balance=account.balance_total(USD).as_double(),
            multiplier=int(contract.multiplier),
            tick=float(contract.price_increment),
            expiry=str(pd.Timestamp(contract.expiration_ns, tz="UTC")),
        )
    finally:
        engine.dispose()


def _reference_strategy() -> Strategy:
    from strategies.futures.reference_roundtrip import (  # type: ignore[import-not-found]  # noqa: PLC0415
        ReferenceRoundTripConfig,
        ReferenceRoundTripStrategy,
    )

    return ReferenceRoundTripStrategy(
        ReferenceRoundTripConfig(
            instrument_id=INSTRUMENT_ID, bar_type=BAR_TYPE, trade_size=1, entry_bar=1, exit_bar=3
        )
    )


def write_validated_run(directory: Path, result: RoundTripResult, manifest: Manifest) -> None:
    """Write the manifest and, beside it, the fill log of the backtest that passed."""
    directory.mkdir(parents=True, exist_ok=True)
    write_manifest(manifest, directory / "manifest.yaml")
    ledger = FillLedger(directory / "fills.sqlite")
    try:
        for fill in result.fills:
            ledger.record_order(fill.order_id, fill.instrument, fill.side, fill.quantity)
            ledger.record_fill(fill)
    finally:
        ledger.close()
