"""The paper milestone driver (task 6.2) with a fake gateway and no node. No socket opens."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import pytest
from ibapi.common import MarketDataTypeEnum
from nautilus_trader.backtest.engine import BacktestEngine
from nautilus_trader.config import BacktestEngineConfig, LoggingConfig
from nautilus_trader.model.currencies import USD
from nautilus_trader.model.data import BarType
from nautilus_trader.model.enums import AccountType, OmsType
from nautilus_trader.model.objects import Money
from nautilus_trader.test_kit.providers import TestInstrumentProvider

from nautilus_trading.pipeline import milestone_run as mr
from nautilus_trading.pipeline.known_answer import BAR_TYPE as FUT_BAR
from nautilus_trading.pipeline.known_answer import INSTRUMENT_ID as FUT_ID
from nautilus_trading.pipeline.known_answer import VENUE, flat_bars, synthetic_future
from nautilus_trading.pipeline.milestone import ContractTerms, MilestoneConfig
from tests.pipeline.test_milestone import _stock_bars

pytestmark = pytest.mark.filterwarnings("ignore")

ACCOUNT = "DU7654321"
OPEN = datetime(2026, 12, 23, 15, 0, tzinfo=UTC)  # Wednesday 10:00 in New York
CLOSED = datetime(2026, 12, 26, 15, 0, tzinfo=UTC)  # Saturday


@dataclass
class FakeGateway:
    port: int = 4002
    account: str = ACCOUNT
    closed: bool = False

    def account_id(self) -> str:
        return self.account

    def close(self) -> None:
        self.closed = True


@dataclass
class Spy:
    nodes: list[tuple[object, object]] = field(default_factory=list)

    def run_node(self, config: object, strategy: object) -> None:
        self.nodes.append((config, strategy))


class Decisions:
    """A fake proposals table: the pots whose Decision says Approved."""

    def __init__(self, *approved: str) -> None:
        self.keys = set(approved)

    def approved(self, pot_id: str) -> bool:
        return pot_id in self.keys


def go(
    tmp_path: Path, spy: Spy, gateway: FakeGateway | None = None, env=None, now=OPEN, pots=None
) -> int:
    gw = gateway or FakeGateway()
    return mr.run(
        env or {},
        connect=lambda: gw,
        run_node=spy.run_node,
        now=lambda: now,
        state_dir=tmp_path,
        pots=pots if pots is not None else Decisions("Mile-001"),
    )


@pytest.mark.parametrize(
    "gateway",
    [FakeGateway(port=4001), FakeGateway(account="U1234567")],
    ids=["live port", "live acct"],
)
def test_a_live_port_or_account_stops_before_a_node_is_built(
    tmp_path: Path, gateway, capsys
) -> None:
    spy = Spy()
    assert go(tmp_path, spy, gateway) != 0
    assert spy.nodes == [] and gateway.closed
    assert gateway.account not in capsys.readouterr().out


def test_an_account_mismatch_stops_before_a_node_is_built(tmp_path: Path, capsys) -> None:
    spy = Spy()
    assert go(tmp_path, spy, env={"IBKR_PAPER_ACCOUNT": "DU0000001"}) != 0
    assert spy.nodes == []
    out = capsys.readouterr().out
    assert "DU0000001" not in out and ACCOUNT not in out


def test_a_closed_stock_market_orders_nothing(tmp_path: Path) -> None:
    spy = Spy()
    assert go(tmp_path, spy, now=CLOSED) != 0
    assert spy.nodes == []


def test_the_node_config_is_delayed_and_loads_both_instruments(
    tmp_path: Path, capsys, caplog: pytest.LogCaptureFixture
) -> None:
    spy = Spy()
    with caplog.at_level(logging.DEBUG):
        go(tmp_path, spy, env={"IBKR_PAPER_ACCOUNT": ACCOUNT})
    ((config, strategy),) = spy.nodes
    data = config.data_clients[mr.IBKR]  # type: ignore[attr-defined]
    assert data.market_data_type == MarketDataTypeEnum.DELAYED
    assert data.ibg_port == 4002 and data.ibg_client_id != mr.PROBE_CLIENT_ID
    contracts = {(c.secType, c.symbol, c.exchange) for c in data.instrument_provider.load_contracts}
    assert contracts == {("STK", "SPY", "SMART"), ("FUT", "MES", "CME")}
    (fut,) = [c for c in data.instrument_provider.load_contracts if c.secType == "FUT"]
    assert (fut.lastTradeDateOrContractMonth, fut.multiplier) == ("20270319", "5")
    assert strategy.config.stock_size == 1 and strategy.config.future_size == 1  # type: ignore[attr-defined]
    assert ACCOUNT not in capsys.readouterr().out + caplog.text


def test_freshness_and_market_hours() -> None:
    assert mr.is_fresh(10**12, 10**12 - 60 * 10**9)
    assert not mr.is_fresh(10**12, 10**12 - 3600 * 10**9)
    assert mr.us_stock_open(OPEN) and not mr.us_stock_open(CLOSED)


STOCK = TestInstrumentProvider.equity(symbol="AAA", venue="SIM")


def _engine(tmp_path: Path, done: list[str]):
    engine = BacktestEngine(BacktestEngineConfig(logging=LoggingConfig(bypass_logging=True)))
    engine.add_venue(
        venue=VENUE,
        oms_type=OmsType.NETTING,
        account_type=AccountType.MARGIN,
        base_currency=USD,
        starting_balances=[Money(1_000_000, USD)],
    )
    engine.add_instrument(STOCK)
    engine.add_instrument(synthetic_future())
    stock_bar = BarType.from_str(f"{STOCK.id}-1-HOUR-LAST-EXTERNAL")
    engine.add_data(_stock_bars(8))
    engine.add_data(flat_bars([100.0 + i for i in range(8)]))
    strategy = mr.LiveMilestone(
        MilestoneConfig(
            pot_id="Mile-001",
            state_dir=str(tmp_path),
            stock_id=STOCK.id,
            stock_bar_type=stock_bar,
            future_id=FUT_ID,
            future_bar_type=FUT_BAR,
        ),
        today="2026-12-23",
        report=lambda s, reason: done.append(f"{reason}|{s.contract_result}"),
    )
    engine.add_strategy(strategy)
    return engine


def test_a_contract_mismatch_aborts_with_no_order(tmp_path: Path) -> None:
    done: list[str] = []  # the synthetic future has multiplier 10, the driver expects the MES's 5
    engine = _engine(tmp_path, done)
    engine.run()
    try:
        assert len(done) == 1 and "multiplier differs" in done[0]
        assert engine.cache.orders() == []
    finally:
        engine.dispose()


def test_a_matching_contract_orders_both_and_finishes_once(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(mr, "TERMS", ContractTerms("2027-03-19", 10, 0.25, "USD", "SIM"))
    monkeypatch.setattr(mr, "DEADLINE_S", 10**7)  # the test's bars are hourly
    monkeypatch.setattr(mr, "FIRST_BAR_WAIT_S", 10**7)
    done: list[str] = []
    engine = _engine(tmp_path, done)
    engine.run()
    try:
        assert done == ["done|ok"]
        assert {str(o.instrument_id) for o in engine.cache.orders()} >= {str(STOCK.id), str(FUT_ID)}
    finally:
        engine.dispose()


def test_the_milestone_waits_until_it_is_approved_in_notion(tmp_path: Path) -> None:
    spy = Spy()
    assert go(tmp_path, spy, pots=Decisions()) == 3
    assert spy.nodes == []
