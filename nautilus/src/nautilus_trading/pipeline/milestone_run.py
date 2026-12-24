"""The paper milestone driver (task 6.2): one SPY order and one MES order, MES closed the same session.

Run by hand, on the IBKR PAPER account, with IB Gateway up on 127.0.0.1:4002:

    cd nautilus && uv run python -m nautilus_trading.pipeline.milestone_run

Optional: ``IBKR_PAPER_ACCOUNT`` must equal the connected account. Otherwise the account id comes
from the connection. The account number is never printed or logged.

Order of work, each step stops the run with no order if it fails:

1. A short read-only probe connection (client id 91) gives the port and account id;
   ``runtime.check_paper`` runs FIRST, then the optional env account is compared.
2. Market guard. Nothing is ordered unless the US stock market is in regular hours
   (Mon-Fri 09:30-16:00 New York, 13:00 on early-close days, closed on holidays) AND a fresh bar
   (at most 30 minutes old, as delayed data runs 15 minutes behind) arrives for BOTH SPY and
   the MES inside 5 minutes of the start. Nothing is queued: on abort every order is cancelled.
3. In ``on_start`` the MES instrument loaded by IB is checked with ``milestone.verify_contract``
   (expiry 2027-03-19, multiplier 5, tick 0.25, USD, CME). A mismatch aborts before any order.
4. Market data is DELAYED: the paper account has no live data subscription.

The summary goes to stdout only: contract check, problems, fill prices and commissions.
State files go to the gitignored ``nautilus/.milestone-state/``.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from ibapi.client import EClient  # type: ignore[import-untyped]
from ibapi.common import MarketDataTypeEnum  # type: ignore[import-untyped]
from ibapi.wrapper import EWrapper  # type: ignore[import-untyped]
from nautilus_trader.adapters.interactive_brokers.common import IBContract
from nautilus_trader.adapters.interactive_brokers.config import (
    InteractiveBrokersDataClientConfig,
    InteractiveBrokersExecClientConfig,
)
from nautilus_trader.config import LoggingConfig, TradingNodeConfig
from nautilus_trader.model.data import BarType
from nautilus_trader.model.events import OrderFilled, PositionClosed
from nautilus_trader.model.identifiers import InstrumentId

from nautilus_trading.pipeline.milestone import (
    ContractMismatch,
    ContractTerms,
    MilestoneConfig,
    MilestoneStrategy,
    verify_contract,
)
from nautilus_trading.pipeline.pot_approvals import (
    PotApprovals,
    load_notion_approvals,
    set_pot_source,
)
from nautilus_trading.pipeline.runtime import (
    IBKR,
    Gateway,
    NotPaperError,
    check_paper,
    provider_config,
)
from nautilus_trading.pipeline.us_market import session_open

log = logging.getLogger(__name__)

HOST = "127.0.0.1"
PORT = 4002
PROBE_CLIENT_ID = 91  # the read-only probe
NODE_CLIENT_ID = 11  # the node's data and exec clients
STATE_DIR = Path(__file__).resolve().parents[3] / ".milestone-state"
TERMS = ContractTerms("2027-03-19", 5, 0.25, "USD", "CME")
STOCK_ID = InstrumentId.from_str("SPY.SMART")
# Assumption (needs the live gateway): IB names the March 2027 MES "MESH7" on venue CME.
FUTURE_ID = InstrumentId.from_str("MESH7.CME")
# PAPER_TRADER_BARS=ticks builds the bars from IB's delayed ticks, for the case that IB's own bar
# stream is closed to the paper account. The default is IB's bars.
_BAR_SOURCE = "INTERNAL" if os.environ.get("PAPER_TRADER_BARS") == "ticks" else "EXTERNAL"
STOCK_BAR = BarType.from_str(f"{STOCK_ID}-1-MINUTE-LAST-{_BAR_SOURCE}")
FUTURE_BAR = BarType.from_str(f"{FUTURE_ID}-1-MINUTE-LAST-{_BAR_SOURCE}")
MAX_BAR_AGE = timedelta(minutes=30)
FIRST_BAR_WAIT_S = 300
DEADLINE_S = 1800
_NEW_YORK = ZoneInfo("America/New_York")


def us_stock_open(now: datetime) -> bool:
    """Regular US stock hours, with holidays and early closes (see ``us_market``)."""
    return session_open(now)


def is_fresh(now_ns: int, bar_ts_ns: int) -> bool:
    return 0 <= now_ns - bar_ts_ns <= int(MAX_BAR_AGE.total_seconds() * 1e9)


class LiveMilestone(MilestoneStrategy):
    """The milestone strategy plus the live guards: contract check, fresh bars, deadlines."""

    def __init__(
        self,
        config: MilestoneConfig,
        *,
        today: str,
        report: Callable[[LiveMilestone, str], None],
    ) -> None:
        super().__init__(config)
        self.today = today
        self.report = report
        self.stop_node: Callable[[], None] = lambda: None  # set by the node runner
        self.contract_result = "not checked"
        self.exit_code = 1
        self._done = False
        self._fresh: set[BarType] = set()

    def on_start(self) -> None:
        instrument = self.cache.instrument(self.config.future_id)
        try:
            if instrument is None:
                raise ContractMismatch(f"{self.config.future_id} was not loaded by IB")
            verify_contract(instrument, TERMS, today=self.today)
        except ContractMismatch as exc:
            self.contract_result = f"MISMATCH: {exc}"
            self._finish("aborted before any order: contract check failed")
            return
        self.contract_result = "ok"
        super().on_start()
        now = self.clock.utc_now()
        self.clock.set_time_alert(
            "first-bars", now + timedelta(seconds=FIRST_BAR_WAIT_S), self._wait_over
        )
        self.clock.set_time_alert("deadline", now + timedelta(seconds=DEADLINE_S), self._deadline)

    def on_bar(self, bar) -> None:
        if self._done:
            return
        if is_fresh(self.clock.timestamp_ns(), bar.ts_event):
            self._fresh.add(bar.bar_type)
        both = {self.config.stock_bar_type, self.config.future_bar_type} <= self._fresh
        if both:  # nothing is ordered until both markets show a fresh bar
            super().on_bar(bar)

    def on_event(self, event) -> None:
        if (
            isinstance(event, PositionClosed)
            and event.instrument_id == self.config.future_id
            and not self._done
        ):
            self.close_all_positions(self.config.stock_id)
            when = self.clock.utc_now() + timedelta(seconds=10)  # let the stock close fill
            self.clock.set_time_alert("wrap-up", when, lambda _e: self._finish("done"))

    def _wait_over(self, _event) -> None:
        if not self._sent:
            self._finish("aborted: no fresh bar for SPY and MES in time, nothing was ordered")

    def _deadline(self, _event) -> None:
        self._finish("aborted: the deadline passed before the MES was closed")

    def _finish(self, reason: str) -> None:
        if self._done:
            return
        self._done = True
        try:
            for instrument in (self.config.stock_id, self.config.future_id):
                self.cancel_all_orders(instrument)  # a market order is never left working
            self.report(self, reason)
        finally:
            self.close_ledger()
            self.stop_node()


def build_milestone_node_config(  # noqa: PLR0913 - the rehearsal reuses this with its own ids
    account_id: str,
    *,
    host: str = HOST,
    port: int = PORT,
    state_dir: Path = STATE_DIR,
    client_id: int = NODE_CLIENT_ID,
    trader_id: str = "PAPER-Mile-001",
) -> TradingNodeConfig:
    """Node config: delayed data, SPY and the March 2027 MES loaded. Nothing connects."""
    provider = provider_config(
        frozenset(
            {
                IBContract(secType="STK", symbol="SPY", exchange="SMART", currency="USD"),
                IBContract(
                    secType="FUT",
                    symbol="MES",
                    exchange="CME",
                    currency="USD",
                    multiplier="5",
                    lastTradeDateOrContractMonth="20270319",
                ),
            }
        )
    )
    state_dir.mkdir(parents=True, exist_ok=True)
    return TradingNodeConfig(
        trader_id=trader_id,
        # WARNING keeps the account number, which Nautilus logs at INFO, out of the output.
        logging=LoggingConfig(log_level="WARNING"),
        data_clients={
            IBKR: InteractiveBrokersDataClientConfig(
                ibg_host=host,
                ibg_port=port,
                ibg_client_id=client_id,
                market_data_type=MarketDataTypeEnum.DELAYED,
                instrument_provider=provider,
            )
        },
        exec_clients={
            IBKR: InteractiveBrokersExecClientConfig(
                ibg_host=host,
                ibg_port=port,
                ibg_client_id=client_id,
                account_id=account_id,
                instrument_provider=provider,
            )
        },
    )


def run_milestone_node(
    config: TradingNodeConfig, strategy: LiveMilestone
) -> None:  # pragma: no cover - needs IB Gateway
    """Boot the node with the strategy; the strategy stops it when it is finished."""
    from nautilus_trader.adapters.interactive_brokers.factories import (  # noqa: PLC0415
        InteractiveBrokersLiveDataClientFactory,
        InteractiveBrokersLiveExecClientFactory,
    )
    from nautilus_trader.live.node import TradingNode  # noqa: PLC0415

    node = TradingNode(config=config)
    node.add_data_client_factory(IBKR, InteractiveBrokersLiveDataClientFactory)
    node.add_exec_client_factory(IBKR, InteractiveBrokersLiveExecClientFactory)
    node.build()
    node.trader.add_strategy(strategy)
    strategy.stop_node = node.stop
    try:
        node.run()
    finally:
        node.dispose()


class IbGateway(EWrapper, EClient):  # pragma: no cover - needs IB Gateway
    """A short-lived read-only connection that learns the account id and nothing else."""

    def __init__(
        self,
        host: str = HOST,
        port: int = PORT,
        timeout: float = 10.0,
        client_id: int = PROBE_CLIENT_ID,
    ) -> None:
        EWrapper.__init__(self)
        EClient.__init__(self, self)
        self.port = port
        self._timeout = timeout
        self._accounts: list[str] = []
        self._ready = threading.Event()
        self.connect(host, port, client_id)
        threading.Thread(target=self.run, daemon=True).start()

    def managedAccounts(self, accountsList: str) -> None:  # noqa: N803 - ibapi name
        self._accounts = [a for a in accountsList.split(",") if a]
        self._ready.set()  # the default handler would log the account list

    def account_id(self) -> str:
        if not self._ready.wait(self._timeout):
            raise ConnectionError(f"no answer from IB Gateway on port {self.port}")
        if len(self._accounts) != 1:
            raise ConnectionError("expected exactly one account on the connection")
        return self._accounts[0]

    def close(self) -> None:
        self.disconnect()


def summary(strategy: LiveMilestone, reason: str) -> str:
    """Plain text: contract check, problems, fills. No account number, no balances."""
    strategy.sync_fills()
    lines = [
        f"result: {reason}",
        f"contract check: {strategy.contract_result}",
        f"problems: {strategy.problems() or 'none'}",
    ]
    for order in strategy.cache.orders(strategy_id=strategy.id):
        for event in order.events:
            if isinstance(event, OrderFilled):
                lines.append(
                    f"fill: {order.instrument_id} {order.side.name} {event.last_qty}"
                    f" at {event.last_px}, commission {event.commission}"
                )
    return "\n".join(lines)


def _report(strategy: LiveMilestone, reason: str) -> None:
    print(summary(strategy, reason))  # noqa: T201 - the summary is stdout by design
    strategy.exit_code = 0 if reason == "done" and not strategy.problems() else 1


def run(
    env: Mapping[str, str] | None = None,
    *,
    connect: Callable[[], Gateway] = IbGateway,
    run_node: Callable[[TradingNodeConfig, LiveMilestone], None] = run_milestone_node,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    state_dir: Path = STATE_DIR,
    pots: PotApprovals | None = None,
) -> int:
    """The checks, then the node. Returns the exit code; every refusal is before any order."""
    env = os.environ if env is None else env
    gateway = connect()
    try:
        account = gateway.account_id()
        check_paper(gateway.port, account)  # first: a live port or account stops everything
        if env.get("IBKR_PAPER_ACCOUNT") not in (None, "", account):
            raise NotPaperError("the configured account is not the connected account")
        port = gateway.port
        print(f"paper ({account[:2]}...) on port {port}")  # noqa: T201
    except NotPaperError as exc:
        print(f"refused: {exc}")  # noqa: T201
        return 2
    finally:
        gateway.close()
    if not us_stock_open(now()):
        print("refused: the US stock market is closed, nothing was ordered")  # noqa: T201
        return 3
    approvals = pots or load_notion_approvals(env)
    if approvals is None or not approvals.approved("Mile-001"):
        print("waiting: the milestone is not approved in Notion yet, nothing was ordered")  # noqa: T201
        return 3
    set_pot_source(approvals)
    strategy = LiveMilestone(
        MilestoneConfig(
            pot_id="Mile-001",
            state_dir=str(state_dir),
            stock_id=STOCK_ID,
            stock_bar_type=STOCK_BAR,
            future_id=FUTURE_ID,
            future_bar_type=FUTURE_BAR,
            stock_size=Decimal(1),
            future_size=Decimal(1),
            approval="pot",  # trades only while its Notion decision says Approved
        ),
        today=str(now().date()),
        report=_report,
    )
    run_node(build_milestone_node_config(account, port=port, state_dir=state_dir), strategy)
    return strategy.exit_code


def main() -> None:
    try:
        code = run()
    except ConnectionError as exc:
        print(f"refused: {exc}")  # noqa: T201
        code = 1
    sys.exit(code)


if __name__ == "__main__":
    main()
