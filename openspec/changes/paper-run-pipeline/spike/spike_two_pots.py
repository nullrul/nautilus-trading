"""Spike: two pots on one ticker in a NETTING venue, and an IBKR node config built but never started.

Run: cd nautilus && uv run --with 'nautilus_trader[ib]==1.224.0' python <this file>
No IB Gateway, no orders.
"""
from decimal import Decimal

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

inst = TestInstrumentProvider.equity(symbol="AAA", venue="XNAS")
bar_type = BarType.from_str(f"{inst.id}-1-DAY-LAST-EXTERNAL")


class PotCfg(StrategyConfig, frozen=True):
    qty: int = 10
    sell_on_bar: int = 0  # 0 = never


class Pot(Strategy):
    def __init__(self, config: PotCfg) -> None:
        super().__init__(config)
        self.n = 0

    def on_start(self) -> None:
        self.subscribe_bars(bar_type)

    def on_bar(self, bar: Bar) -> None:
        self.n += 1
        if self.n == 1:
            self.submit_order(self.order_factory.market(inst.id, OrderSide.BUY, Quantity.from_int(self.config.qty)))
        if self.config.sell_on_bar and self.n == self.config.sell_on_bar:
            # a plain SELL under HEDGING opens a separate short; exits must close the pot's own position
            self.close_all_positions(inst.id)


bars = []
for i in range(5):
    ts = int(pd.Timestamp("2026-01-05", tz="UTC").value) + i * 86_400_000_000_000
    p = 100 + i
    bars.append(Bar(bar_type, Price.from_str(f"{p}.00"), Price.from_str(f"{p+1}.00"), Price.from_str(f"{p-1}.00"),
                    Price.from_str(f"{p}.50"), Quantity.from_int(1000), ts, ts))

engine = BacktestEngine(BacktestEngineConfig(logging=LoggingConfig(bypass_logging=True)))
engine.add_venue(venue=Venue("XNAS"), oms_type=OmsType.NETTING, account_type=AccountType.MARGIN,
                 base_currency=USD, starting_balances=[Money(100_000, USD)])
engine.add_instrument(inst)
engine.add_data(bars)
# strategy-level HEDGING on a NETTING venue gives each pot its own virtual position
a = Pot(PotCfg(qty=10, sell_on_bar=3, strategy_id="PotA-001", oms_type="HEDGING", order_id_tag="A"))
b = Pot(PotCfg(qty=25, strategy_id="PotB-001", oms_type="HEDGING", order_id_tag="B"))
engine.add_strategy(a)
engine.add_strategy(b)
engine.run()
pos = engine.cache.positions()
for p in pos:
    print("position", p.strategy_id, p.side, p.quantity, "open" if p.is_open else "closed")
open_by = {str(p.strategy_id): int(p.quantity) for p in engine.cache.positions_open()}
print("open positions by pot:", open_by)
for o in engine.cache.orders():
    print("order", o.strategy_id, o.side, o.quantity, o.status)
assert open_by == {"PotB-001-B": 25}, open_by
print("PASS: pots keep separate positions on one ticker in a netting venue")

# IBKR node config, built and never started
from nautilus_trader.adapters.interactive_brokers.config import (  # noqa: E402
    InteractiveBrokersDataClientConfig, InteractiveBrokersExecClientConfig, InteractiveBrokersInstrumentProviderConfig)
from nautilus_trader.config import LiveRiskEngineConfig, TradingNodeConfig  # noqa: E402

ip = InteractiveBrokersInstrumentProviderConfig()
cfg = TradingNodeConfig(
    risk_engine=LiveRiskEngineConfig(max_order_submit_rate="10/00:00:01", max_notional_per_order={"AAA.XNAS": 5000}),
    data_clients={"IBKR": InteractiveBrokersDataClientConfig(ibg_host="127.0.0.1", ibg_port=4002, instrument_provider=ip)},
    exec_clients={"IBKR": InteractiveBrokersExecClientConfig(ibg_host="127.0.0.1", ibg_port=4002, account_id="PAPER", instrument_provider=ip)},
)
print("PASS: IBKR TradingNodeConfig built, not started:", sorted(cfg.exec_clients))
