"""The thin runtime: starts only from a matching manifest, only on a paper account (tasks 4.1-4.3)."""

from dataclasses import dataclass, field
from pathlib import Path

import pytest

from nautilus_trading.pipeline.manifest import ManifestError, build_manifest, write_manifest
from nautilus_trading.pipeline.runtime import NotPaperError, PaperRuntime, build_ibkr_node_config

CONFIG = {
    "instrument_id": "EUR/USD.SIM",
    "bar_type": "EUR/USD.SIM-1-HOUR-MID-EXTERNAL",
    "trade_size": "1000",
    "fast_ema_period": 10,
    "slow_ema_period": 20,
}
NOW = {"code_commit": "abc123", "nautilus_version": "1.231.0"}
EXPECTED = {"catalog_version": "cat-1", "instrument_id": "EUR/USD.SIM", **NOW}


@dataclass
class FakeGateway:
    port: int = 4002
    account: str = "DU1234567"
    closed: bool = False

    def account_id(self) -> str:
        return self.account

    def close(self) -> None:
        self.closed = True


@dataclass
class Spy:
    gateways: list[FakeGateway] = field(default_factory=list)
    nodes_run: list[object] = field(default_factory=list)
    gateway: FakeGateway = field(default_factory=FakeGateway)

    def connect(self) -> FakeGateway:
        self.gateways.append(self.gateway)
        return self.gateway

    def run_node(self, config: object) -> None:
        self.nodes_run.append(config)


def manifest_file(tmp_path: Path) -> Path:
    manifest = build_manifest(
        pot_id="PotA-001",
        strategy="ema_cross",
        config=CONFIG,
        catalog_version="cat-1",
        instrument_id="EUR/USD.SIM",
        **NOW,
    )
    path = tmp_path / "manifest.yaml"
    write_manifest(manifest, path)
    return path


def runtime(path: Path, spy: Spy, **expected: str) -> PaperRuntime:
    return PaperRuntime(
        path,
        **{**EXPECTED, **expected},
        connect=spy.connect,
        run_node=spy.run_node,
        account_id="DU1234567",
    )


def test_node_config_builds_without_connecting(tmp_path: Path) -> None:
    manifest = build_manifest(
        pot_id="PotA-001",
        strategy="ema_cross",
        config=CONFIG,
        catalog_version="cat-1",
        instrument_id="EUR/USD.SIM",
        **NOW,
    )
    config = build_ibkr_node_config(manifest, account_id="DU1234567")
    assert sorted(config.data_clients) == ["IBKR"]
    assert sorted(config.exec_clients) == ["IBKR"]
    assert config.exec_clients["IBKR"].ibg_port == 4002
    strategy = config.strategies[0]
    assert strategy.strategy_path == "strategies.forex.ema_cross:EMACrossStrategy"
    assert strategy.config["slow_ema_period"] == 20


def test_matching_manifest_starts_the_node(tmp_path: Path) -> None:
    spy = Spy()
    runtime(manifest_file(tmp_path), spy).start()
    assert len(spy.nodes_run) == 1


def test_changed_commit_stops_before_any_connection(tmp_path: Path) -> None:
    spy = Spy()
    with pytest.raises(ManifestError, match="code_commit"):
        runtime(manifest_file(tmp_path), spy, code_commit="def456").start()
    assert spy.gateways == []
    assert spy.nodes_run == []


def test_a_live_account_id_shuts_down_without_an_order(tmp_path: Path) -> None:
    spy = Spy(gateway=FakeGateway(account="U7654321"))
    with pytest.raises(NotPaperError, match="account"):
        runtime(manifest_file(tmp_path), spy).start()
    assert spy.gateway.closed
    assert spy.nodes_run == []


@pytest.mark.parametrize("port", [4001, 7496, 1234])
def test_a_live_port_shuts_down_without_an_order(tmp_path: Path, port: int) -> None:
    spy = Spy(gateway=FakeGateway(port=port))
    with pytest.raises(NotPaperError, match="port"):
        runtime(manifest_file(tmp_path), spy).start()
    assert spy.gateway.closed
    assert spy.nodes_run == []


@pytest.mark.parametrize("port", [4002, 7497])
def test_both_paper_ports_are_accepted(tmp_path: Path, port: int) -> None:
    spy = Spy(gateway=FakeGateway(port=port))
    runtime(manifest_file(tmp_path), spy).start()
    assert len(spy.nodes_run) == 1


def test_the_account_number_is_never_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO")
    runtime(manifest_file(tmp_path), Spy()).start()
    assert "DU1234567" not in caplog.text
    assert "paper" in caplog.text


def test_a_different_configured_account_shuts_down(tmp_path: Path) -> None:
    spy = Spy(gateway=FakeGateway(account="DU7654321"))
    with pytest.raises(NotPaperError, match="configured account"):
        runtime(manifest_file(tmp_path), spy).start()
    assert spy.gateway.closed
    assert spy.nodes_run == []
