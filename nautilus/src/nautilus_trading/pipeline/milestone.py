"""The broker milestone's logic: verify the contract, place two orders, reconcile each fill.

One stock order and one dated futures order. The futures position ends flat before the cutoff
and is never rolled. Everything here runs in Nautilus's engine or against a fake venue; the real
paper run (task 6.2) only swaps the venue (spec: ``broker-milestone``).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import pandas as pd  # type: ignore[import-untyped]
from nautilus_trader.model.data import Bar, BarType
from nautilus_trader.model.enums import OrderSide
from nautilus_trader.model.identifiers import InstrumentId
from nautilus_trader.model.objects import Quantity

from nautilus_trading.pipeline.ledger import FillLedger, fills_from_orders, reconcile
from nautilus_trading.pipeline.risk import PotStrategy, PotStrategyConfig


class ContractMismatch(Exception):  # noqa: N818 - reads as the fact it reports
    """The instrument is not the contract that was asked for."""


@dataclass(frozen=True)
class ContractTerms:
    """What must be true of the futures contract before any order."""

    expiry: str  # ISO date
    multiplier: int
    tick: float
    currency: str
    exchange: str


def verify_contract(instrument: object, terms: ContractTerms, *, today: str) -> None:
    """Fail naming the first term that differs, or if the contract is expired or undated."""
    expiration = getattr(instrument, "expiration_ns", 0)
    if not expiration:
        raise ContractMismatch("the contract has no expiry: a dated contract is required")
    expiry = str(pd.Timestamp(expiration, tz="UTC").date())
    found = {
        "expiry": expiry,
        "multiplier": int(instrument.multiplier),  # type: ignore[attr-defined]
        "tick": float(instrument.price_increment),  # type: ignore[attr-defined]
        "currency": str(instrument.quote_currency),  # type: ignore[attr-defined]
        "exchange": str(instrument.id.venue),  # type: ignore[attr-defined]
    }
    for name, value in found.items():
        if value != getattr(terms, name):
            raise ContractMismatch(
                f"{name} differs: expected {getattr(terms, name)!r}, got {value!r}"
            )
    if expiry <= today:
        raise ContractMismatch(f"the contract expires {expiry}, not after {today}")


class MilestoneConfig(PotStrategyConfig, frozen=True, kw_only=True):
    stock_id: InstrumentId
    stock_bar_type: BarType
    future_id: InstrumentId
    future_bar_type: BarType
    stock_size: Decimal = Decimal(1)
    future_size: Decimal = Decimal(1)
    close_future_on_bar: int = 5  # flat before the cutoff: close the future on this bar


class MilestoneStrategy(PotStrategy):
    """Buys one stock and one future on the first bars, then closes the future. Records everything."""

    def __init__(self, config: MilestoneConfig) -> None:
        super().__init__(config)
        self._ledger = FillLedger(Path(config.state_dir) / "milestone.sqlite")
        self._bars = 0
        self._sent = False

    def on_start(self) -> None:
        self.subscribe_bars(self.config.stock_bar_type)
        self.subscribe_bars(self.config.future_bar_type)

    def on_bar(self, bar: Bar) -> None:
        if bar.bar_type != self.config.future_bar_type:
            return
        self._bars += 1
        if not self._sent:
            self._sent = True
            for instrument, size in (
                (self.config.stock_id, self.config.stock_size),
                (self.config.future_id, self.config.future_size),
            ):
                order = self.order_factory.market(
                    instrument, OrderSide.BUY, Quantity.from_str(str(size))
                )
                self._ledger.record_order(
                    str(order.client_order_id), str(instrument), "BUY", float(size)
                )
                self.submit_order(order)
        elif self._bars == self.config.close_future_on_bar:
            self.close_all_positions(self.config.future_id)

    def on_stop(self) -> None:
        self.cancel_all_orders(self.config.future_id)
        self.close_all_positions(self.config.future_id)
        self.close_all_positions(self.config.stock_id)

    def sync_fills(self) -> int:
        """Reconcile the venue's reported fills into the ledger. Returns how many were new."""
        reported = fills_from_orders(self.cache.orders(strategy_id=self.id))
        for order in self.cache.orders(strategy_id=self.id):
            self._ledger.record_order(
                str(order.client_order_id),
                str(order.instrument_id),
                order.side.name,
                float(order.quantity),
            )
        return len(reconcile(self._ledger, reported))

    def problems(self) -> list[str]:
        return self._ledger.mismatches()

    def close_ledger(self) -> None:
        self._ledger.close()
