"""A rehearsal of the real service path against IB Gateway. It places no order.

It does everything the milestone and the pots do before their first order, with the same node
config: connect, confirm the account is paper, load SPY and the March 2027 MES, subscribe to the
same bars, run a node timer that writes to the fill ledger and the audit file from the timer
thread, and, while the US market is open, wait for a bar for each. The strategy has no order
code at all, and the rehearsal fails if the cache ever holds an order. Its files are under
``.rehearsal-state``, apart from the service's. At the 24 December open the milestone failed
for two reasons this would have shown: SPY.SMART was never loaded, and a timer thread could not
use the SQLite files.

Exit code: 0 all checks passed, 1 a check failed, 2 not a paper account, 3 market closed so bars
were not checked (the other checks still ran and passed).
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from nautilus_trader.config import TradingNodeConfig
from nautilus_trader.model.data import Bar, BarType

from nautilus_trading.pipeline.ledger import FillLedger
from nautilus_trading.pipeline.milestone import ContractMismatch, verify_contract
from nautilus_trading.pipeline.milestone_run import (
    FUTURE_BAR,
    FUTURE_ID,
    HOST,
    STOCK_BAR,
    STOCK_ID,
    TERMS,
    IbGateway,
    build_milestone_node_config,
    us_stock_open,
)
from nautilus_trading.pipeline.risk import PotStrategy, PotStrategyConfig
from nautilus_trading.pipeline.runtime import IBKR, Gateway, NotPaperError, check_paper

STATE_DIR = Path(__file__).resolve().parents[3] / ".rehearsal-state"
PROBE_CLIENT_ID = 92  # not the service's probe (91) or node (11) ids
NODE_CLIENT_ID = 93
WAIT_S = 150
EXTERNAL = "EXTERNAL"  # the strategy id Nautilus gives orders it finds already on the account
# The same bars, built by Nautilus from the delayed ticks, in case IB's own bar stream is closed
# to a paper account (IB warning 2188). The rehearsal tries both, so one run shows which works.
STOCK_TICK_BAR = BarType.from_str(f"{STOCK_ID}-1-MINUTE-LAST-INTERNAL")
FUTURE_TICK_BAR = BarType.from_str(f"{FUTURE_ID}-1-MINUTE-LAST-INTERNAL")


class RehearsalConfig(PotStrategyConfig, frozen=True):
    wait_s: int = WAIT_S
    check_bars: bool = True


@dataclass
class Findings:
    """What the rehearsal saw. ``ok`` is true only if nothing failed."""

    checks: dict[str, str] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)

    def passed(self, name: str, detail: str = "ok") -> None:
        self.checks[name] = detail

    def failed(self, name: str, detail: str) -> None:
        self.checks[name] = f"FAILED: {detail}"
        self.failures.append(name)

    @property
    def ok(self) -> bool:
        return not self.failures


class RehearsalStrategy(PotStrategy):
    """Looks, subscribes, writes files from a timer, and never orders."""

    def __init__(
        self, config: RehearsalConfig, *, report: Callable[[RehearsalStrategy], None]
    ) -> None:
        super().__init__(config)
        self.findings = Findings()
        self.report = report
        self.stop_node: Callable[[], None] = lambda: None
        self.exit_code = 1
        self._bars: dict[str, int] = {}
        self._ledger = FillLedger(Path(config.state_dir) / "fills.sqlite")  # this thread
        self._finished = False

    def on_start(self) -> None:
        for name, instrument_id in (("SPY loaded", STOCK_ID), ("MES loaded", FUTURE_ID)):
            instrument = self.cache.instrument(instrument_id)
            if instrument is None:
                self.findings.failed(name, f"{instrument_id} was not loaded by IB")
            else:
                self.findings.passed(name, str(instrument_id))
        mes = self.cache.instrument(FUTURE_ID)
        if mes is not None:
            try:
                verify_contract(mes, TERMS, today=str(self.clock.utc_now().date()))
                self.findings.passed("MES contract terms")
            except ContractMismatch as exc:
                self.findings.failed("MES contract terms", str(exc))
        if self.config.check_bars:
            self.subscribe_bars(STOCK_BAR)
            self.subscribe_bars(FUTURE_BAR)
            self.subscribe_bars(STOCK_TICK_BAR)
            self.subscribe_bars(FUTURE_TICK_BAR)
        now = self.clock.utc_now()
        self.clock.set_time_alert("files", now + timedelta(seconds=5), self._write_files)
        self.clock.set_time_alert(
            "finish",
            now + timedelta(seconds=self.config.wait_s),
            self._finish,
        )

    def _write_files(self, _event: object) -> None:
        """Runs on the node's timer thread, as the pots' approval and wrap-up timers do."""
        try:
            self._ledger.record_order("rehearsal", str(STOCK_ID), "BUY", 0.0)
            fake = SimpleNamespace(side=SimpleNamespace(name="BUY"), quantity=0)
            self._audit(fake, "rehearsal: no order")
            self.findings.passed("files written from a timer")
        except Exception as exc:  # noqa: BLE001 - the whole point is to report any failure
            self.findings.failed("files written from a timer", f"{type(exc).__name__}: {exc}")

    def on_bar(self, bar: Bar) -> None:
        self._bars[str(bar.bar_type)] = self._bars.get(str(bar.bar_type), 0) + 1

    def _finish(self, _event: object) -> None:
        if self._finished:
            return
        self._finished = True
        try:
            if self.config.check_bars:
                for name, own, built in (
                    ("SPY bars", STOCK_BAR, STOCK_TICK_BAR),
                    ("MES bars", FUTURE_BAR, FUTURE_TICK_BAR),
                ):
                    from_ib = self._bars.get(str(own), 0)
                    from_ticks = self._bars.get(str(built), 0)
                    detail = f"{from_ib} from IB bars, {from_ticks} built from ticks"
                    if from_ib or from_ticks:
                        self.findings.passed(name, detail)
                    else:
                        self.findings.failed(name, f"none in {self.config.wait_s} seconds")
            else:
                self.findings.passed("bars", "skipped: the US market is closed")
            # On start Nautilus books any position or order that already sits on the account as an
            # order of its own "EXTERNAL" strategy. Those are not ours; any other order is.
            ours = [o for o in self.cache.orders() if o.strategy_id.value != EXTERNAL]
            outside = len(self.cache.orders()) - len(ours)
            if ours:
                self.findings.failed("no orders", f"{len(ours)} order(s) made by this program")
            else:
                note = f"; {outside} outside order(s) already on the account, not ours"
                self.findings.passed("no orders", "ok" + (note if outside else ""))
            self.exit_code = 0 if self.findings.ok else 1
            self.report(self)
        finally:
            self._ledger.close()
            self.stop_node()


def run_rehearsal_node(
    config: TradingNodeConfig, strategy: RehearsalStrategy
) -> None:  # pragma: no cover - needs IB Gateway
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


def _print_report(strategy: RehearsalStrategy) -> None:
    lines = [f"{name}: {detail}" for name, detail in strategy.findings.checks.items()]
    lines.append("rehearsal " + ("passed" if strategy.findings.ok else "FAILED"))
    text = "\n".join(lines)
    print(text)  # noqa: T201 - the report is stdout by design
    _save(Path(strategy.config.state_dir), text)


def _save(state_dir: Path, text: str) -> None:
    """Keep the last report in a file, so it can be read without the terminal it ran in."""
    stamp = datetime.now(UTC).isoformat(timespec="seconds")
    (state_dir / "last-report.txt").write_text(f"{stamp}\n{text}\n")


def _connect() -> Gateway:  # pragma: no cover - needs IB Gateway
    return IbGateway(client_id=PROBE_CLIENT_ID)


def run(
    *,
    connect: Callable[[], Gateway] = _connect,
    run_node: Callable[[TradingNodeConfig, RehearsalStrategy], None] = run_rehearsal_node,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    state_dir: Path = STATE_DIR,
    env: Mapping[str, str] | None = None,
) -> int:
    """Connect, check paper, then run the node with the strategy. No order is ever sent."""
    gateway = connect()
    try:
        account = gateway.account_id()
        check_paper(gateway.port, account)
        port = gateway.port
        print(f"paper ({account[:2]}...) on port {port}")  # noqa: T201
    except NotPaperError as exc:
        print(f"refused: {exc}")  # noqa: T201
        return 2
    finally:
        gateway.close()
    market_open = us_stock_open(now())
    state_dir.mkdir(parents=True, exist_ok=True)
    strategy = RehearsalStrategy(
        RehearsalConfig(pot_id="Rehearsal", state_dir=str(state_dir), check_bars=market_open),
        report=_print_report,
    )
    try:
        _run(run_node, account, port, state_dir, strategy)
    except Exception as exc:  # noqa: BLE001 - a crash is a result too, and must be readable
        text = f"the node stopped with {type(exc).__name__}: {exc}\nrehearsal FAILED"
        print(text)  # noqa: T201
        _save(state_dir, text)
        return 1
    if strategy.exit_code == 0 and not market_open:
        return 3
    return strategy.exit_code


def _run(
    run_node: Callable[[TradingNodeConfig, RehearsalStrategy], None],
    account: str,
    port: int,
    state_dir: Path,
    strategy: RehearsalStrategy,
) -> None:
    run_node(
        build_milestone_node_config(
            account,
            host=HOST,
            port=port,
            state_dir=state_dir,
            client_id=NODE_CLIENT_ID,
            trader_id="PAPER-Rehearsal",
        ),
        strategy,
    )


def main() -> None:
    try:
        code = run()
    except ConnectionError as exc:
        print(f"refused: {exc}")  # noqa: T201
        code = 1
    sys.exit(code)


if __name__ == "__main__":
    main()
