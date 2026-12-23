"""A person says yes first, or there is no entry order (spec: pot-risk-layer, approval gate)."""

from __future__ import annotations

import sqlite3
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from nautilus_trader.model.data import Bar
from nautilus_trader.model.enums import OrderSide
from nautilus_trader.model.objects import Quantity

from nautilus_trading.pipeline import approvals
from nautilus_trading.pipeline.approvals import (
    ApprovalRequest,
    MacApproval,
    Verdict,
    set_source,
)
from nautilus_trading.pipeline.risk import PotStrategy, PotStrategyConfig

from .pot_harness import BAR_TYPE, INST, hourly_bars, new_engine

pytestmark = pytest.mark.filterwarnings("ignore")


class Cfg(PotStrategyConfig, frozen=True):  # type: ignore[call-arg]
    pass


class BuyThenClose(PotStrategy):
    """Buys on bar 1, closes on bar 3."""

    n = 0

    def on_start(self) -> None:
        self.subscribe_bars(BAR_TYPE)

    def on_bar(self, bar: Bar) -> None:  # noqa: ARG002
        BuyThenClose.n += 1
        if BuyThenClose.n == 1:
            self.submit_order(
                self.order_factory.market(INST.id, OrderSide.BUY, Quantity.from_int(10))
            )
        elif BuyThenClose.n == 3:
            self.close_all_positions(INST.id)


class BuyEveryBar(PotStrategy):
    def on_start(self) -> None:
        self.subscribe_bars(BAR_TYPE)

    def on_bar(self, bar: Bar) -> None:  # noqa: ARG002
        self.submit_order(self.order_factory.market(INST.id, OrderSide.BUY, Quantity.from_int(10)))


@dataclass
class FakeSource:
    verdicts: list[Verdict]
    asked: list[ApprovalRequest] = field(default_factory=list)

    def ask(self, request: ApprovalRequest, timeout_s: float) -> Verdict:  # noqa: ARG002
        self.asked.append(request)
        return self.verdicts.pop(0) if len(self.verdicts) > 1 else self.verdicts[0]


@pytest.fixture(autouse=True)
def _no_source():
    set_source(None)
    BuyThenClose.n = 0
    yield
    set_source(None)


def _run(state: Path, strategy: type[PotStrategy], mode: str | None, bars: int = 6):
    engine = new_engine()
    engine.add_data(hourly_bars(bars))
    engine.add_strategy(
        strategy(
            Cfg(
                pot_id="PotA-001",
                state_dir=str(state),
                strategy_id="PotA-001",
                oms_type="HEDGING",
                order_id_tag="A",
                approval=mode,
            )
        )
    )
    engine.run()
    return engine


def _reasons(state: Path) -> list[str]:
    conn = sqlite3.connect(state / "audit.sqlite")
    return [r[0] for r in conn.execute("SELECT reason FROM audit ORDER BY rowid")]


def _sides(engine) -> list[str]:
    return [o.side.name for o in engine.cache.orders()]


def test_no_gate_means_no_change(tmp_path: Path) -> None:
    engine = _run(tmp_path, BuyThenClose, None)
    assert _sides(engine)[:1] == ["BUY"]
    engine.dispose()


def test_a_yes_lets_the_entry_through(tmp_path: Path) -> None:
    source = FakeSource([Verdict.APPROVED])
    set_source(source)
    engine = _run(tmp_path, BuyThenClose, "per_trade")
    assert _sides(engine)[0] == "BUY"
    assert [r.side for r in source.asked] == ["BUY"]
    assert "approval_requested" in _reasons(tmp_path)
    engine.dispose()


@pytest.mark.parametrize("verdict", [Verdict.REJECTED, Verdict.EXPIRED])
def test_no_yes_means_no_order(tmp_path: Path, verdict: Verdict) -> None:
    set_source(FakeSource([verdict]))
    engine = _run(tmp_path, BuyThenClose, "per_trade")
    assert _sides(engine) == []
    assert f"approval_{verdict.value}" in _reasons(tmp_path)
    engine.dispose()


def test_with_no_way_to_ask_nothing_is_sent(tmp_path: Path) -> None:
    engine = _run(tmp_path, BuyThenClose, "per_trade")
    assert _sides(engine) == []
    assert _reasons(tmp_path) == ["no_approval_source"]
    engine.dispose()


def test_closing_a_position_needs_no_yes(tmp_path: Path) -> None:
    set_source(FakeSource([Verdict.APPROVED]))
    engine = _run(tmp_path, BuyThenClose, "per_trade")
    assert _sides(engine) == ["BUY", "SELL"]  # the close was not asked about
    engine.dispose()


def test_per_day_asks_once_a_day(tmp_path: Path) -> None:
    source = FakeSource([Verdict.APPROVED])
    set_source(source)
    engine = _run(tmp_path, BuyEveryBar, "per_day", bars=72)  # three days of hourly bars
    assert len(source.asked) == 3
    engine.dispose()


def test_per_trade_never_has_two_requests_at_once(tmp_path: Path) -> None:
    source = FakeSource([Verdict.APPROVED])
    set_source(source)
    engine = _run(tmp_path, BuyEveryBar, "per_trade", bars=10)
    assert len(source.asked) == len([s for s in _sides(engine) if s == "BUY"])
    engine.dispose()


# the Mac source ------------------------------------------------------------------------------


def _done(code: int = 0, out: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], code, out, "")


REQUEST = ApprovalRequest("Base-001", "SPY.SMART", "BUY", 1.0)


def test_the_mac_dialog_then_authentication_is_a_yes() -> None:
    calls: list[list[str]] = []

    def run(args: list[str]) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        return _done(0, "button returned:Approve, gave up:false")

    assert MacApproval(run).ask(REQUEST, 120) is Verdict.APPROVED
    assert "administrator privileges" in calls[1][1]  # the second step is the system prompt
    assert "BUY 1 SPY.SMART" in calls[0][1]


def test_failed_authentication_is_a_no() -> None:
    answers = iter([_done(0, "button returned:Approve, gave up:false"), _done(1)])
    assert MacApproval(lambda _a: next(answers)).ask(REQUEST, 120) is Verdict.REJECTED


def test_reject_button_and_closed_dialog_are_a_no() -> None:
    assert (
        MacApproval(lambda _a: _done(0, "button returned:Reject, gave up:false")).ask(REQUEST, 5)
        is Verdict.REJECTED
    )
    assert MacApproval(lambda _a: _done(1)).ask(REQUEST, 5) is Verdict.REJECTED


def test_no_answer_expires() -> None:
    assert (
        MacApproval(lambda _a: _done(0, "button returned:, gave up:true")).ask(REQUEST, 5)
        is Verdict.EXPIRED
    )


def test_the_source_is_swappable() -> None:
    first = FakeSource([Verdict.APPROVED])
    approvals.set_source(first)
    assert approvals.get_source() is first
    approvals.set_source(None)
    assert approvals.get_source() is None


class TwoBuysAtOnce(PotStrategy):
    sent = False

    def on_start(self) -> None:
        self.subscribe_bars(BAR_TYPE)

    def on_bar(self, bar: Bar) -> None:  # noqa: ARG002
        if TwoBuysAtOnce.sent:
            return
        TwoBuysAtOnce.sent = True
        for _ in range(2):
            self.submit_order(
                self.order_factory.market(INST.id, OrderSide.BUY, Quantity.from_int(1))
            )


def test_two_orders_at_once_are_asked_one_after_the_other(tmp_path: Path) -> None:
    TwoBuysAtOnce.sent = False
    source = FakeSource([Verdict.APPROVED, Verdict.REJECTED])
    set_source(source)
    engine = _run(tmp_path, TwoBuysAtOnce, "per_trade")
    assert len(source.asked) == 2
    assert _sides(engine) == ["BUY"]  # the first got a yes, the second a no
    engine.dispose()
