"""The second pot: long when the fast EMA is above the slow one, flat otherwise.

Long only, one size, no leverage tricks. It is a plain trend rule on purpose, so the baseline
comparison says whether even this beats holding after costs.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from nautilus_trader.indicators import ExponentialMovingAverage
from nautilus_trader.model.data import Bar, BarType
from nautilus_trader.model.enums import OrderSide
from nautilus_trader.model.identifiers import InstrumentId
from nautilus_trader.model.objects import Quantity
from pydantic import PositiveInt

from nautilus_trading.pipeline.risk import PotStrategy, PotStrategyConfig
from nautilus_trading.specs import StrategySpec


class EmaTrendConfig(PotStrategyConfig, frozen=True, kw_only=True):  # type: ignore[call-arg]
    instrument_id: InstrumentId
    bar_type: BarType
    trade_size: Decimal = Decimal(1)
    fast_ema_period: PositiveInt = 10
    slow_ema_period: PositiveInt = 30


class EmaTrendStrategy(PotStrategy):
    def __init__(self, config: EmaTrendConfig) -> None:
        super().__init__(config)
        if config.fast_ema_period >= config.slow_ema_period:
            raise ValueError("fast_ema_period must be smaller than slow_ema_period")
        self.fast = ExponentialMovingAverage(config.fast_ema_period)
        self.slow = ExponentialMovingAverage(config.slow_ema_period)

    def on_start(self) -> None:
        self.register_indicator_for_bars(self.config.bar_type, self.fast)
        self.register_indicator_for_bars(self.config.bar_type, self.slow)
        self.subscribe_bars(self.config.bar_type)

    def on_bar(self, bar: Bar) -> None:  # noqa: ARG002
        if not self.indicators_initialized():
            return
        # This pot's own position: portfolio.is_flat() would also count the other pots' positions.
        is_flat = not self.cache.positions_open(
            instrument_id=self.config.instrument_id, strategy_id=self.id
        )
        if self.fast.value > self.slow.value and is_flat:
            self.submit_order(
                self.order_factory.market(
                    self.config.instrument_id,
                    OrderSide.BUY,
                    Quantity.from_str(str(self.config.trade_size)),
                )
            )
        elif self.fast.value < self.slow.value and not is_flat:
            self.close_all_positions(self.config.instrument_id)

    def on_stop(self) -> None:
        self.cancel_all_orders(self.config.instrument_id)
        self.close_all_positions(self.config.instrument_id)
        self.unsubscribe_bars(self.config.bar_type)


class _EmaTrendBuilder:
    def build(self, args: dict[str, Any]) -> dict[str, Any]:
        for key in ("pot_id", "state_dir", "instrument_id", "bar_type"):
            if not args.get(key):
                raise ValueError(f"ema_trend requires {key}")
        keys = (
            "pot_id", "state_dir", "instrument_id", "bar_type", "trade_size", "start_money",
            "strategy_id", "oms_type", "order_id_tag",
            "fast_ema_period", "slow_ema_period", "daily_loss_limit", "drawdown_stop_pct",
            "max_position_notional",
        )  # fmt: skip
        return {key: args[key] for key in keys if args.get(key) is not None}


STRATEGY_SPEC = StrategySpec(
    name="ema_trend",
    builder=_EmaTrendBuilder(),
    strategy_path="strategies.futures.ema_trend:EmaTrendStrategy",
    config_path="strategies.futures.ema_trend:EmaTrendConfig",
)
