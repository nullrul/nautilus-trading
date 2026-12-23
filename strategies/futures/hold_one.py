"""Baseline pot: buy a fixed size on the first bar and hold it.

It is the honest yardstick for every other pot: the same costs, the same risk layer, no signal.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from nautilus_trader.model.data import Bar, BarType
from nautilus_trader.model.enums import OrderSide
from nautilus_trader.model.identifiers import InstrumentId
from nautilus_trader.model.objects import Quantity

from nautilus_trading.pipeline.risk import PotStrategy, PotStrategyConfig
from nautilus_trading.specs import StrategySpec


class HoldOneConfig(PotStrategyConfig, frozen=True, kw_only=True):  # type: ignore[call-arg]
    instrument_id: InstrumentId
    bar_type: BarType
    trade_size: Decimal = Decimal(1)


class HoldOneStrategy(PotStrategy):
    def __init__(self, config: HoldOneConfig) -> None:
        super().__init__(config)
        self._entered = False

    def on_start(self) -> None:
        self.subscribe_bars(self.config.bar_type)

    def on_bar(self, bar: Bar) -> None:  # noqa: ARG002
        if self._entered:
            return
        self._entered = True
        self.submit_order(
            self.order_factory.market(
                self.config.instrument_id,
                OrderSide.BUY,
                Quantity.from_str(str(self.config.trade_size)),
            )
        )

    def on_stop(self) -> None:
        self.cancel_all_orders(self.config.instrument_id)
        self.close_all_positions(self.config.instrument_id)
        self.unsubscribe_bars(self.config.bar_type)


class _HoldOneBuilder:
    def build(self, args: dict[str, Any]) -> dict[str, Any]:
        for key in ("pot_id", "state_dir", "instrument_id", "bar_type"):
            if not args.get(key):
                raise ValueError(f"hold_one requires {key}")
        keys = (
            "pot_id", "state_dir", "instrument_id", "bar_type", "trade_size", "start_money",
            "strategy_id", "oms_type", "order_id_tag",
            "daily_loss_limit", "drawdown_stop_pct", "max_position_notional",
        )  # fmt: skip
        return {key: args[key] for key in keys if args.get(key) is not None}


STRATEGY_SPEC = StrategySpec(
    name="hold_one",
    builder=_HoldOneBuilder(),
    strategy_path="strategies.futures.hold_one:HoldOneStrategy",
    config_path="strategies.futures.hold_one:HoldOneConfig",
)
