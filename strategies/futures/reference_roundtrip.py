"""Reference strategy: buy on one bar, close on a later one.

It exists so the pipeline can be proved end to end on a result known by hand: no signal, no
indicator, just two orders on fixed bars. It exits with ``close_all_positions``, as every pot
strategy must in hedging mode.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from nautilus_trader.config import StrategyConfig
from nautilus_trader.model.data import Bar, BarType
from nautilus_trader.model.enums import OrderSide
from nautilus_trader.model.identifiers import InstrumentId
from nautilus_trader.model.objects import Quantity
from nautilus_trader.trading.strategy import Strategy
from pydantic import PositiveInt

from nautilus_trading.specs import StrategySpec


class ReferenceRoundTripConfig(StrategyConfig, frozen=True):  # type: ignore[call-arg]
    instrument_id: InstrumentId
    bar_type: BarType
    trade_size: Decimal
    entry_bar: PositiveInt = 1  # buy when this bar closes (counting bars from 1)
    exit_bar: PositiveInt = 3  # close everything when this bar closes


class ReferenceRoundTripStrategy(Strategy):
    def __init__(self, config: ReferenceRoundTripConfig) -> None:
        super().__init__(config)
        self._bars_seen = 0

    def on_start(self) -> None:
        self.subscribe_bars(self.config.bar_type)

    def on_bar(self, bar: Bar) -> None:  # noqa: ARG002
        self._bars_seen += 1
        if self._bars_seen == self.config.entry_bar:
            self.submit_order(
                self.order_factory.market(
                    self.config.instrument_id,
                    OrderSide.BUY,
                    Quantity.from_str(str(self.config.trade_size)),
                )
            )
        elif self._bars_seen == self.config.exit_bar:
            self.close_all_positions(self.config.instrument_id)

    def on_stop(self) -> None:
        self.cancel_all_orders(self.config.instrument_id)
        self.close_all_positions(self.config.instrument_id)
        self.unsubscribe_bars(self.config.bar_type)


class _ReferenceBuilder:
    """Builds the config dict from CLI or YAML args."""

    def build(self, args: dict[str, Any]) -> dict[str, Any]:
        for key in ("instrument_id", "bar_type", "trade_size"):
            if not args.get(key):
                raise ValueError(f"reference_roundtrip requires {key}")
        out = {key: args[key] for key in ("instrument_id", "bar_type", "trade_size")}
        for key in ("entry_bar", "exit_bar"):
            if args.get(key):
                out[key] = args[key]
        return out


STRATEGY_SPEC = StrategySpec(
    name="reference_roundtrip",
    builder=_ReferenceBuilder(),
    strategy_path="strategies.futures.reference_roundtrip:ReferenceRoundTripStrategy",
    config_path="strategies.futures.reference_roundtrip:ReferenceRoundTripConfig",
)
