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
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Protocol

from nautilus_trader.adapters.interactive_brokers.common import IBContract
from nautilus_trader.adapters.interactive_brokers.config import (
    InteractiveBrokersDataClientConfig,
    InteractiveBrokersExecClientConfig,
    InteractiveBrokersInstrumentProviderConfig,
)
from nautilus_trader.config import ImportableStrategyConfig, LoggingConfig, TradingNodeConfig

from nautilus_trading.cli._strategy_specs import get_strategy_specs
from nautilus_trading.pipeline.manifest import Manifest, ManifestError, load_manifest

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


def provider_config(
    load_contracts: frozenset[IBContract] | None = None,
) -> InteractiveBrokersInstrumentProviderConfig:
    """The instrument provider config, with stocks named ``SYMBOL.SMART`` as the pots expect.

    Left alone, Nautilus names SPY after its primary exchange (``SPY.ARCX``), so a bar
    subscription for ``SPY.SMART`` fails with "instrument not found". Each SMART-routed stock
    is therefore mapped to the venue SMART. Futures keep their exchange (``MESH7.CME``).
    """
    if not load_contracts:
        return InteractiveBrokersInstrumentProviderConfig()
    smart = {
        c.symbol: "SMART" for c in load_contracts if c.secType == "STK" and c.exchange == "SMART"
    }
    return InteractiveBrokersInstrumentProviderConfig(
        load_contracts=load_contracts, symbol_to_mic_venue=smart
    )


def build_ibkr_node_config(
    manifests: Manifest | Sequence[Manifest],
    *,
    account_id: str,
    host: str = "127.0.0.1",
    port: int = 4002,
    log_level: str = "INFO",
    market_data_type: object | None = None,
    load_contracts: frozenset[IBContract] | None = None,
    client_id: int | None = None,
) -> TradingNodeConfig:
    """The node config for the manifests' strategies on IBKR, one pot each. Nothing connects.

    ``market_data_type`` (e.g. delayed), ``load_contracts`` and ``client_id`` are passed to the
    IB clients when given.
    """
    pots = [manifests] if isinstance(manifests, Manifest) else list(manifests)
    ids = [m.pot_id for m in pots]
    if not pots or len(set(ids)) != len(ids):
        raise ManifestError("each pot needs its own manifest and its own pot_id")
    specs = get_strategy_specs()
    strategies = []
    for manifest in pots:
        if manifest.strategy not in specs:
            raise KeyError(f"no strategy named {manifest.strategy!r} is registered")
        spec = specs[manifest.strategy]
        strategies.append(
            ImportableStrategyConfig(
                strategy_path=spec.strategy_path,
                config_path=spec.config_path,
                config=dict(manifest.config),
            )
        )
    provider = provider_config(load_contracts)
    data_extra: dict[str, object] = {}
    if market_data_type is not None:
        data_extra["market_data_type"] = market_data_type
    ids_extra: dict[str, object] = {} if client_id is None else {"ibg_client_id": client_id}
    return TradingNodeConfig(
        trader_id="PAPER-" + "-".join(ids).replace("_", "-"),
        logging=LoggingConfig(log_level=log_level),
        data_clients={
            IBKR: InteractiveBrokersDataClientConfig(
                ibg_host=host,
                ibg_port=port,
                instrument_provider=provider,
                **data_extra,  # type: ignore[arg-type]
                **ids_extra,  # type: ignore[arg-type]
            )
        },
        exec_clients={
            IBKR: InteractiveBrokersExecClientConfig(
                ibg_host=host,
                ibg_port=port,
                account_id=account_id,
                instrument_provider=provider,
                **ids_extra,  # type: ignore[arg-type]
            )
        },
        strategies=strategies,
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
        manifest_path: Path | Sequence[Path],
        *,
        catalog_version: str,
        instrument_id: str | Sequence[str],
        account_id: str,
        connect: Callable[[], Gateway],
        run_node: Callable[[TradingNodeConfig], None] = run_ibkr_node,
        code_commit: str | None = None,
        nautilus_version: str | None = None,
        node_options: Mapping[str, object] | None = None,
    ) -> None:
        self._node_options = dict(node_options or {})
        paths = [manifest_path] if isinstance(manifest_path, Path) else list(manifest_path)
        instruments = (
            [instrument_id] * len(paths) if isinstance(instrument_id, str) else list(instrument_id)
        )
        if len(paths) != len(instruments):
            raise ValueError("one instrument id per manifest")
        self._pots = list(zip(paths, instruments, strict=True))
        self._expected = {
            "catalog_version": catalog_version,
            "code_commit": code_commit,
            "nautilus_version": nautilus_version,
        }
        self._account_id = account_id
        self._connect = connect
        self._run_node = run_node

    def start(self) -> None:
        # Every manifest is checked before any connection opens: one failure stops both pots.
        manifests = [
            load_manifest(path, instrument_id=instrument, **self._expected)  # type: ignore[arg-type]
            for path, instrument in self._pots
        ]
        ids = [m.pot_id for m in manifests]
        if len(set(ids)) != len(ids):
            raise ManifestError("each pot needs its own manifest and its own pot_id")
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
            build_ibkr_node_config(
                manifests,
                account_id=self._account_id,
                port=gateway.port,
                **self._node_options,  # type: ignore[arg-type]
            )
        )
