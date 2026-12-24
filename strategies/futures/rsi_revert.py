"""A mean-reversion idea: buy a dip, sell the bounce.

Long when the RSI falls below ``buy_below`` and flat once it rises above ``sell_above``. Long only,
one size. It is a research candidate: it exists so the research job has a rule of a different kind
than the trend rule, and it is registered for the same reason as every other strategy.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from nautilus_trader.indicators import RelativeStrengthIndex
from nautilus_trader.model.data import Bar, BarType
from nautilus_trader.model.enums import OrderSide
from nautilus_trader.model.identifiers import InstrumentId
from nautilus_trader.model.objects import Quantity
from pydantic import PositiveInt

from nautilus_trading.pipeline.risk import PotStrategy, PotStrategyConfig
from nautilus_trading.specs import StrategySpec


class RsiRevertConfig(PotStrategyConfig, frozen=True, kw_only=True):  # type: ignore[call-arg]
    instrument_id: InstrumentId
    bar_type: BarType
    trade_size: Decimal = Decimal(1)
    rsi_period: PositiveInt = 5
    buy_below: float = 0.30  # Nautilus's RSI runs from 0.0 to 1.0
    sell_above: float = 0.60


class RsiRevertStrategy(PotStrategy):
    def __init__(self, config: RsiRevertConfig) -> None:
        super().__init__(config)
        if not 0.0 < config.buy_below < config.sell_above < 1.0:
            raise ValueError("need 0 < buy_below < sell_above < 1")
        self.rsi = RelativeStrengthIndex(config.rsi_period)

    def on_start(self) -> None:
        self.register_indicator_for_bars(self.config.bar_type, self.rsi)
        self.subscribe_bars(self.config.bar_type)

    def on_bar(self, bar: Bar) -> None:  # noqa: ARG002
        if not self.indicators_initialized():
            return
        is_flat = not self.cache.positions_open(
            instrument_id=self.config.instrument_id, strategy_id=self.id
        )
        if self.rsi.value < self.config.buy_below and is_flat:
            self.submit_order(
                self.order_factory.market(
                    self.config.instrument_id,
                    OrderSide.BUY,
                    Quantity.from_str(str(self.config.trade_size)),
                )
            )
        elif self.rsi.value > self.config.sell_above and not is_flat:
            self.close_all_positions(self.config.instrument_id)

    def on_stop(self) -> None:
        self.cancel_all_orders(self.config.instrument_id)
        self.close_all_positions(self.config.instrument_id)
        self.unsubscribe_bars(self.config.bar_type)


class _RsiRevertBuilder:
    def build(self, args: dict[str, Any]) -> dict[str, Any]:
        for key in ("pot_id", "state_dir", "instrument_id", "bar_type"):
            if not args.get(key):
                raise ValueError(f"rsi_revert requires {key}")
        keys = (
            "pot_id", "state_dir", "instrument_id", "bar_type", "trade_size", "start_money",
            "strategy_id", "oms_type", "order_id_tag",
            "rsi_period", "buy_below", "sell_above", "daily_loss_limit", "drawdown_stop_pct",
            "max_position_notional",
        )  # fmt: skip
        return {key: args[key] for key in keys if args.get(key) is not None}


STRATEGY_SPEC = StrategySpec(
    name="rsi_revert",
    builder=_RsiRevertBuilder(),
    strategy_path="strategies.futures.rsi_revert:RsiRevertStrategy",
    config_path="strategies.futures.rsi_revert:RsiRevertConfig",
)
