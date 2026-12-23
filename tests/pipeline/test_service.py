"""The paper service and the pots run, against fakes. No gateway, no sockets, no subprocess."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import pytest
from ibapi.common import MarketDataTypeEnum

from nautilus_trading.pipeline import pots_run, service

OPEN = datetime(2026, 12, 23, 15, 0, tzinfo=UTC)  # Wednesday 10:00 New York
CLOSED = datetime(2026, 12, 23, 8, 0, tzinfo=UTC)  # 03:00 New York
SATURDAY = datetime(2026, 12, 26, 15, 0, tzinfo=UTC)


@dataclass
class FakeRunner:
    codes: dict[str, list[int]]
    calls: list[str] = field(default_factory=list)

    def __call__(self, module: str) -> int:
        self.calls.append(module)
        return self.codes[module].pop(0)


def test_it_waits_while_the_market_is_closed(tmp_path: Path) -> None:
    runner = FakeRunner({})
    assert service.tick(tmp_path, run=runner, now=CLOSED) == "waiting for the market"
    assert service.tick(tmp_path, run=runner, now=SATURDAY) == "waiting for the market"
    assert runner.calls == []


def test_milestone_first_then_the_pots(tmp_path: Path) -> None:
    runner = FakeRunner({"milestone_run": [0], "pots_run": [0, 0]})
    assert service.tick(tmp_path, run=runner, now=OPEN) == "milestone passed"
    assert service.tick(tmp_path, run=runner, now=OPEN) == "pots ran"
    assert runner.calls == ["milestone_run", "pots_run"]
    # the next day the milestone is not repeated
    assert service.tick(tmp_path, run=runner, now=OPEN) == "pots ran"
    assert runner.calls == ["milestone_run", "pots_run", "pots_run"]


def test_the_pots_never_start_before_the_milestone_passes(tmp_path: Path) -> None:
    runner = FakeRunner({"milestone_run": [1, 1, 1]})
    results = [service.tick(tmp_path, run=runner, now=OPEN) for _ in range(3)]
    assert results[0].startswith("milestone failed, try 1")
    assert results[2].startswith("halted")
    assert "pots_run" not in runner.calls
    assert (tmp_path / "HALT").exists()


def test_a_non_paper_refusal_halts_at_once(tmp_path: Path) -> None:
    runner = FakeRunner({"milestone_run": [2]})
    assert service.tick(tmp_path, run=runner, now=OPEN).startswith("halted")
    assert service.tick(tmp_path, run=runner, now=OPEN).startswith("halted")  # stays halted
    assert runner.calls == ["milestone_run"]


def test_the_kill_file_stops_everything(tmp_path: Path) -> None:
    (tmp_path / "KILL").touch()
    runner = FakeRunner({})
    assert service.tick(tmp_path, run=runner, now=OPEN).startswith("killed")
    assert runner.calls == []


def test_the_milestone_passed_is_remembered_across_a_restart(tmp_path: Path) -> None:
    runner = FakeRunner({"milestone_run": [0], "pots_run": [0]})
    service.tick(tmp_path, run=runner, now=OPEN)
    assert service.load_state(tmp_path).milestone_passed is True
    again = FakeRunner({"pots_run": [0]})
    service.tick(tmp_path, run=again, now=OPEN)
    assert again.calls == ["pots_run"]


# the pots run -------------------------------------------------------------------------------


@dataclass
class FakeGateway:
    port: int = 4002
    account: str = "DU1234567"

    def account_id(self) -> str:
        return self.account

    def close(self) -> None:
        pass


class Decisions:
    def __init__(self, *approved: str) -> None:
        self.keys = set(approved)

    def approved(self, pot_id: str) -> bool:
        return pot_id in self.keys


def _run_pots(
    tmp_path: Path,
    *,
    gateway: FakeGateway,
    now: datetime,
    pots: Decisions | None = None,
):
    nodes: list[object] = []
    code = pots_run.run(
        {},
        connect=lambda: gateway,
        run_node=nodes.append,
        now=lambda: now,
        state_root=tmp_path,
        pots=pots if pots is not None else Decisions("Base-001", "Trend-001"),
    )
    return code, nodes


def test_the_pots_run_starts_both_pots_in_one_node(tmp_path: Path) -> None:
    code, nodes = _run_pots(tmp_path, gateway=FakeGateway(), now=OPEN)
    assert code == 0
    (config,) = nodes
    paths = [s.strategy_path for s in config.strategies]  # type: ignore[attr-defined]
    assert paths == [
        "strategies.futures.hold_one:HoldOneStrategy",
        "strategies.futures.ema_trend:EmaTrendStrategy",
    ]
    ids = [s.config["strategy_id"] for s in config.strategies]  # type: ignore[attr-defined]
    assert ids == ["Base-001", "Trend-001"]
    assert int(config.data_clients["IBKR"].market_data_type) == int(MarketDataTypeEnum.DELAYED)  # type: ignore[attr-defined]


def test_the_pots_run_refuses_a_live_account(tmp_path: Path) -> None:
    code, nodes = _run_pots(tmp_path, gateway=FakeGateway(account="U1234567"), now=OPEN)
    assert code == 2
    assert nodes == []


def test_the_pots_run_refuses_a_live_port(tmp_path: Path) -> None:
    code, nodes = _run_pots(tmp_path, gateway=FakeGateway(port=4001), now=OPEN)
    assert code == 2
    assert nodes == []


def test_the_pots_run_refuses_a_closed_market(tmp_path: Path) -> None:
    code, nodes = _run_pots(tmp_path, gateway=FakeGateway(), now=CLOSED)
    assert code == 3
    assert nodes == []


def test_the_pots_stop_before_the_close() -> None:
    assert pots_run.seconds_until_stop(OPEN) == pytest.approx(5 * 3600 + 50 * 60)
    late = datetime(2026, 12, 23, 20, 55, tzinfo=UTC)  # 15:55 New York
    assert pots_run.seconds_until_stop(late) == 0.0


def test_each_pot_has_its_own_limits_and_state_folder(tmp_path: Path) -> None:
    base, trend = pots_run.pot_manifests(tmp_path)
    assert base.pot_id != trend.pot_id
    assert base.config["state_dir"] != trend.config["state_dir"]
    assert base.config["daily_loss_limit"] == trend.config["daily_loss_limit"] == 100.0


def test_only_approved_pots_start(tmp_path: Path) -> None:
    code, nodes = _run_pots(tmp_path, gateway=FakeGateway(), now=OPEN, pots=Decisions("Base-001"))
    assert code == 0
    (config,) = nodes
    assert [s.config["strategy_id"] for s in config.strategies] == ["Base-001"]  # type: ignore[attr-defined]


def test_no_approved_pot_means_no_node(tmp_path: Path) -> None:
    code, nodes = _run_pots(tmp_path, gateway=FakeGateway(), now=OPEN, pots=Decisions())
    assert code == 3
    assert nodes == []


def test_no_notion_setup_means_no_node(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("nautilus_trading.pipeline.pots_run.load_notion_approvals", lambda _e: None)
    nodes: list[object] = []
    code = pots_run.run(
        {}, connect=FakeGateway, run_node=nodes.append, now=lambda: OPEN, state_root=tmp_path
    )
    assert code == 3
    assert nodes == []
