"""The thin runtime: starts only the validated strategy, and only on a paper account.

It loads the strategy and config from a manifest, checks every manifest field, connects, checks
that the connection is a paper account, and only then starts the node (spec: ``paper-runtime``).
Any failed check stops it before an order can be sent. Tests use a fake gateway and never reach
IB Gateway.
"""

from __future__ import annotations

import logging
import signal
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from nautilus_trader.adapters.interactive_brokers.config import (
    InteractiveBrokersDataClientConfig,
    InteractiveBrokersExecClientConfig,
    InteractiveBrokersInstrumentProviderConfig,
)
from nautilus_trader.config import ImportableStrategyConfig, LoggingConfig, TradingNodeConfig

from nautilus_trading.cli._strategy_specs import get_strategy_specs
from nautilus_trading.pipeline.manifest import Manifest, load_manifest

log = logging.getLogger(__name__)

IBKR = "IBKR"
PAPER_PORTS = frozenset({4002, 7497})  # IB Gateway paper, TWS paper
PAPER_ACCOUNT_PREFIX = "DU"


class NotPaperError(Exception):
    """The connection is not a paper account. The runtime shuts down without an order."""


class Gateway(Protocol):
    """What the runtime needs from a connection: its port, its account id, and a way to close it."""

    port: int

    def account_id(self) -> str: ...

    def close(self) -> None: ...


def check_paper(port: int, account_id: str) -> None:
    """Fail closed unless both the port and the account id are paper ones.

    The messages never contain the account number.
    """
    if port not in PAPER_PORTS:
        raise NotPaperError(f"port {port} is not a paper port")
    if not account_id.startswith(PAPER_ACCOUNT_PREFIX):
        raise NotPaperError("the account is not a paper account")


def build_ibkr_node_config(
    manifest: Manifest,
    *,
    account_id: str,
    host: str = "127.0.0.1",
    port: int = 4002,
    log_level: str = "INFO",
) -> TradingNodeConfig:
    """The node config for the manifest's strategy on IBKR. Builds only; nothing connects."""
    specs = get_strategy_specs()
    if manifest.strategy not in specs:
        raise KeyError(f"no strategy named {manifest.strategy!r} is registered")
    spec = specs[manifest.strategy]
    provider = InteractiveBrokersInstrumentProviderConfig()
    return TradingNodeConfig(
        trader_id=f"PAPER-{manifest.pot_id}".replace("_", "-"),
        logging=LoggingConfig(log_level=log_level),
        data_clients={
            IBKR: InteractiveBrokersDataClientConfig(
                ibg_host=host, ibg_port=port, instrument_provider=provider
            )
        },
        exec_clients={
            IBKR: InteractiveBrokersExecClientConfig(
                ibg_host=host, ibg_port=port, account_id=account_id, instrument_provider=provider
            )
        },
        strategies=[
            ImportableStrategyConfig(
                strategy_path=spec.strategy_path,
                config_path=spec.config_path,
                config=dict(manifest.config),
            )
        ],
    )


def run_ibkr_node(config: TradingNodeConfig) -> None:  # pragma: no cover - needs IB Gateway
    """Boot the node and block until SIGINT or SIGTERM. Only used for a real paper run."""
    from nautilus_trader.adapters.interactive_brokers.factories import (  # noqa: PLC0415
        InteractiveBrokersLiveDataClientFactory,
        InteractiveBrokersLiveExecClientFactory,
    )
    from nautilus_trader.live.node import TradingNode  # noqa: PLC0415

    node = TradingNode(config=config)
    node.add_data_client_factory(IBKR, InteractiveBrokersLiveDataClientFactory)
    node.add_exec_client_factory(IBKR, InteractiveBrokersLiveExecClientFactory)
    node.build()

    def _shutdown(_signum: int, _frame: object) -> None:
        node.stop()
        node.dispose()
        sys.exit(0)

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)
    node.run()


class PaperRuntime:
    """Start order: manifest check, connect, paper check, node. Any failure stops the rest."""

    def __init__(  # noqa: PLR0913 - the expected values and the two seams
        self,
        manifest_path: Path,
        *,
        catalog_version: str,
        instrument_id: str,
        account_id: str,
        connect: Callable[[], Gateway],
        run_node: Callable[[TradingNodeConfig], None] = run_ibkr_node,
        code_commit: str | None = None,
        nautilus_version: str | None = None,
    ) -> None:
        self._manifest_path = manifest_path
        self._expected = {
            "catalog_version": catalog_version,
            "instrument_id": instrument_id,
            "code_commit": code_commit,
            "nautilus_version": nautilus_version,
        }
        self._account_id = account_id
        self._connect = connect
        self._run_node = run_node

    def start(self) -> None:
        manifest = load_manifest(self._manifest_path, **self._expected)  # type: ignore[arg-type]
        gateway = self._connect()
        try:
            connected = gateway.account_id()
            check_paper(gateway.port, connected)
            if connected != self._account_id:
                raise NotPaperError("the configured account is not the connected account")
        except NotPaperError:
            gateway.close()
            raise
        log.info("connected to a paper account on port %s", gateway.port)
        gateway.close()  # the probe is done; the node opens its own connection
        self._run_node(
            build_ibkr_node_config(manifest, account_id=self._account_id, port=gateway.port)
        )
