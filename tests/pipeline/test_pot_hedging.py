"""Pots keep separate positions on one ticker, and the IBKR node config builds unstarted (task 1.2)."""

import pytest
from nautilus_trader.config import StrategyConfig
from nautilus_trader.model.data import Bar
from nautilus_trader.model.enums import OrderSide
from nautilus_trader.model.objects import Quantity
from nautilus_trader.trading.strategy import Strategy

from .pot_harness import BAR_TYPE, INST, hourly_bars, new_engine

pytestmark = pytest.mark.filterwarnings("ignore")


class OneShotCfg(StrategyConfig, frozen=True):  # type: ignore[call-arg]
    qty: int = 10
    exit_on_bar: int = 0  # 0 = never
    plain_sell: bool = False  # True: exit with a plain SELL instead of close_all_positions


class OneShot(Strategy):
    def on_start(self) -> None:
        self.subscribe_bars(BAR_TYPE)
        self.n = 0

    def on_bar(self, bar: Bar) -> None:  # noqa: ARG002
        self.n += 1
        if self.n == 1:
            self.submit_order(
                self.order_factory.market(
                    INST.id, OrderSide.BUY, Quantity.from_int(self.config.qty)
                )
            )
        if self.config.exit_on_bar and self.n == self.config.exit_on_bar:
            if self.config.plain_sell:
                self.submit_order(
                    self.order_factory.market(
                        INST.id, OrderSide.SELL, Quantity.from_int(self.config.qty)
                    )
                )
            else:
                self.close_all_positions(INST.id)


def run(exit_a: OneShotCfg):
    engine = new_engine()
    engine.add_data(hourly_bars(6))
    engine.add_strategy(
        OneShot(
            OneShotCfg(
                **{
                    **_fields(exit_a),
                    "strategy_id": "PotA-001",
                    "oms_type": "HEDGING",
                    "order_id_tag": "A",
                }
            )
        )
    )
    engine.add_strategy(
        OneShot(OneShotCfg(qty=25, strategy_id="PotB-001", oms_type="HEDGING", order_id_tag="B"))
    )
    engine.run()
    return engine


def _fields(cfg: OneShotCfg) -> dict:
    return {"qty": cfg.qty, "exit_on_bar": cfg.exit_on_bar, "plain_sell": cfg.plain_sell}


def test_two_pots_keep_separate_positions():
    engine = run(OneShotCfg(exit_on_bar=3))
    open_by_pot = {str(p.strategy_id): int(p.quantity) for p in engine.cache.positions_open()}
    assert open_by_pot == {"PotB-001-B": 25}
    engine.dispose()


def test_plain_opposite_order_opens_a_separate_short():
    engine = run(OneShotCfg(exit_on_bar=3, plain_sell=True))
    pot_a = [p for p in engine.cache.positions() if str(p.strategy_id) == "PotA-001-A"]
    assert len(pot_a) == 2  # a long and a separate short
    assert all(p.is_open for p in pot_a)
    engine.dispose()


def test_ibkr_node_config_builds_without_starting():
    from nautilus_trader.adapters.interactive_brokers.config import (
        InteractiveBrokersDataClientConfig,
        InteractiveBrokersExecClientConfig,
        InteractiveBrokersInstrumentProviderConfig,
    )
    from nautilus_trader.config import LiveRiskEngineConfig, TradingNodeConfig

    ip = InteractiveBrokersInstrumentProviderConfig()
    cfg = TradingNodeConfig(
        risk_engine=LiveRiskEngineConfig(max_notional_per_order={"AAA.XNAS": 5000}),
        data_clients={
            "IBKR": InteractiveBrokersDataClientConfig(
                ibg_host="127.0.0.1", ibg_port=4002, instrument_provider=ip
            )
        },
        exec_clients={
            "IBKR": InteractiveBrokersExecClientConfig(
                ibg_host="127.0.0.1", ibg_port=4002, account_id="PAPER", instrument_provider=ip
            )
        },
    )
    assert sorted(cfg.exec_clients) == ["IBKR"]
