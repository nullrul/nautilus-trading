"""The pots run: the baseline and the trend pot side by side on the IBKR PAPER account.

A daily cycle: refuse unless the port and account are paper and the US market is open, write one
manifest per pot, check them, start one node with both pots on delayed data, and stop it shortly
before the close. Each pot's ``on_stop`` closes its position, so both end the day flat.

Exit codes: 0 finished, 2 not a paper account, 3 market closed, 1 anything else. Every refusal
happens before an order. Run by the service (``service.py``), never from a Claude session.
"""

from __future__ import annotations

import logging
import os
import signal
import sys
import threading
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from nautilus_trader.adapters.interactive_brokers.common import IBContract
from nautilus_trader.adapters.interactive_brokers.factories import (
    InteractiveBrokersLiveDataClientFactory,
    InteractiveBrokersLiveExecClientFactory,
)
from nautilus_trader.config import TradingNodeConfig
from nautilus_trader.live.node import TradingNode

from nautilus_trading.pipeline.manifest import Manifest, build_manifest, write_manifest
from nautilus_trading.pipeline.milestone_run import (
    IbGateway,
    us_stock_open,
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
    PaperRuntime,
    check_paper,
)

log = logging.getLogger(__name__)

STATE_ROOT = Path(__file__).resolve().parents[3] / ".pots-state"
NODE_CLIENT_ID = 12
INSTRUMENT = "SPY.SMART"
BAR_TYPE = f"{INSTRUMENT}-1-MINUTE-LAST-EXTERNAL"
CATALOG_VERSION = "ibkr-delayed"
_NEW_YORK = ZoneInfo("America/New_York")
STOP_BEFORE_CLOSE = timedelta(minutes=10)  # stop at 15:50 New York so positions close in time


def pot_manifests(state_root: Path, approval: str = "pot") -> list[Manifest]:
    """The baseline and the trend pot, each with its own id, size, limits and state folder."""
    common = {
        "instrument_id": INSTRUMENT,
        "bar_type": BAR_TYPE,
        "oms_type": "HEDGING",
        "trade_size": "1",
        "start_money": 10_000.0,
        "daily_loss_limit": 100.0,
        "drawdown_stop_pct": 10.0,
        "max_position_notional": 2_000.0,
        "approval": approval,  # "pot": trades only while the person's decision says Approved
    }
    pots = [
        ("Base-001", "hold_one", "B", {}),
        ("Trend-001", "ema_trend", "T", {"fast_ema_period": 10, "slow_ema_period": 30}),
    ]
    return [
        build_manifest(
            pot_id=pot_id,
            strategy=strategy,
            config={
                **common,
                **extra,
                "pot_id": pot_id,
                "strategy_id": pot_id,
                "order_id_tag": tag,
                "state_dir": str(state_root / pot_id),
            },
            catalog_version=CATALOG_VERSION,
            instrument_id=INSTRUMENT,
        )
        for pot_id, strategy, tag, extra in pots
    ]


def seconds_until_stop(now: datetime) -> float:
    local = now.astimezone(_NEW_YORK)
    close = local.replace(hour=16, minute=0, second=0, microsecond=0)
    return max(0.0, (close - STOP_BEFORE_CLOSE - local).total_seconds())


def node_options() -> dict[str, object]:
    """Delayed data (the paper account has no live subscription) and the one stock to load."""
    from ibapi.common import MarketDataTypeEnum  # type: ignore[import-untyped]  # noqa: PLC0415

    return {
        "log_level": "WARNING",  # keeps the account number, which Nautilus logs at INFO, out
        "market_data_type": MarketDataTypeEnum.DELAYED,
        "load_contracts": frozenset(
            {IBContract(secType="STK", symbol="SPY", exchange="SMART", currency="USD")}
        ),
        "client_id": NODE_CLIENT_ID,
    }


def run_node_until_close(  # pragma: no cover - needs IB Gateway
    config: TradingNodeConfig, now: Callable[[], datetime] = lambda: datetime.now(UTC)
) -> None:
    node = TradingNode(config=config)
    node.add_data_client_factory(IBKR, InteractiveBrokersLiveDataClientFactory)
    node.add_exec_client_factory(IBKR, InteractiveBrokersLiveExecClientFactory)
    node.build()
    # SIGTERM (the service's off switch) stops the node cleanly, so each pot closes its position
    signal.signal(signal.SIGTERM, lambda _signum, _frame: node.stop())
    timer = threading.Timer(seconds_until_stop(now()), node.stop)
    timer.daemon = True
    timer.start()
    try:
        node.run()
    finally:
        timer.cancel()
        node.dispose()


def run(
    env: Mapping[str, str] | None = None,
    *,
    connect: Callable[[], Gateway] = IbGateway,
    run_node: Callable[[TradingNodeConfig], None] = run_node_until_close,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    state_root: Path = STATE_ROOT,
    pots: PotApprovals | None = None,
) -> int:
    env = os.environ if env is None else env
    gateway = connect()
    try:
        account = gateway.account_id()
        check_paper(gateway.port, account)
        if env.get("IBKR_PAPER_ACCOUNT") not in (None, "", account):
            raise NotPaperError("the configured account is not the connected account")
        port = gateway.port
        print(f"paper ({account[:2]}...) on port {port}")  # noqa: T201
    except NotPaperError as exc:
        print(f"refused: {exc}")  # noqa: T201
        return 2
    finally:
        gateway.close()
    if not us_stock_open(now()) or seconds_until_stop(now()) <= 0:
        print("refused: the US stock market is closed or about to close")  # noqa: T201
        return 3
    approvals = pots or load_notion_approvals(env)
    if approvals is None:
        print("waiting: no Notion token or proposals table is set up, so nothing is approved")  # noqa: T201
        return 3
    set_pot_source(approvals)
    manifests = [m for m in pot_manifests(state_root) if approvals.approved(m.pot_id)]
    if not manifests:
        print("waiting: no pot is approved in Notion yet")  # noqa: T201
        return 3
    paths = []
    state_root.mkdir(parents=True, exist_ok=True)
    for manifest in manifests:
        path = state_root / f"{manifest.pot_id}.manifest.yaml"
        write_manifest(manifest, path)
        paths.append(path)
    # the manifests are re-checked from their files, field by field, before the node starts
    PaperRuntime(
        paths,
        catalog_version=CATALOG_VERSION,
        instrument_id=[INSTRUMENT] * len(paths),
        account_id=account,
        connect=connect,
        run_node=run_node,
        node_options=node_options(),
    ).start()
    return 0


def main() -> None:
    try:
        code = run()
    except Exception as exc:  # noqa: BLE001 - the service reads the exit code; say why once
        print(f"stopped: {type(exc).__name__}: {exc}")  # noqa: T201
        code = 1
    sys.exit(code)


if __name__ == "__main__":
    main()
