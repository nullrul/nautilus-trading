"""The per-pot risk layer in the package, on a three-pot backtest (spec: pot-risk-layer, task 3.x)."""

import sqlite3
from pathlib import Path

import pytest
from nautilus_trader.model.data import Bar
from nautilus_trader.model.enums import OrderSide
from nautilus_trader.model.objects import Quantity

from nautilus_trading.pipeline.risk import PotStrategy, PotStrategyConfig

from .pot_harness import INST, hourly_bars, new_engine

pytestmark = pytest.mark.filterwarnings("ignore")


class BuyEveryBar(PotStrategy):
    """A pot strategy that never checks anything itself: the base class must."""

    def on_start(self) -> None:
        self.subscribe_bars(BAR_TYPE)

    def on_bar(self, bar: Bar) -> None:  # noqa: ARG002
        self.submit_order(self.order_factory.market(INST.id, OrderSide.BUY, Quantity.from_int(10)))


from .pot_harness import BAR_TYPE  # noqa: E402


class Cfg(PotStrategyConfig, frozen=True):  # type: ignore[call-arg]
    pass


def run_pots(state: Path, pots: dict[str, dict], bars: int = 72, kill_hour: int | None = None):
    engine = new_engine()
    engine.add_data(hourly_bars(bars))
    for tag, limits in pots.items():
        cfg = Cfg(
            pot_id=f"Pot{tag}-001",
            state_dir=str(state),
            start_money=10_000.0,
            **limits,
            strategy_id=f"Pot{tag}-001",
            oms_type="HEDGING",
            order_id_tag=tag,
        )
        engine.add_strategy(BuyEveryBar(cfg))
    engine.run()
    return engine


def rows(state: Path, pot: str, **where) -> list[tuple]:
    conn = sqlite3.connect(state / "audit.sqlite")
    q = "SELECT ts, side, qty, accepted, reason FROM audit WHERE pot LIKE ?"
    args: list = [f"Pot{pot}%"]
    for col, val in where.items():
        q += f" AND {col} = ?"
        args.append(val)
    out = conn.execute(q, args).fetchall()
    conn.close()
    return out


def test_refused_orders_never_reach_the_broker(tmp_path: Path) -> None:
    engine = run_pots(tmp_path, {"C": {"max_position_notional": 2000}})
    accepted = len(rows(tmp_path, "C", accepted=1))
    refused = rows(tmp_path, "C", accepted=0)
    assert refused and all(r[4] == "position_cap" for r in refused)
    assert len(engine.cache.orders()) == accepted
    engine.dispose()


def test_daily_loss_stops_for_the_day_and_releases_the_next(tmp_path: Path) -> None:
    run_pots(tmp_path, {"A": {"daily_loss_limit": 300}}).dispose()
    day_two = [r for r in rows(tmp_path, "A", reason="daily_loss") if r[0].startswith("2026-01-06")]
    day_three_ok = [r for r in rows(tmp_path, "A", accepted=1) if r[0].startswith("2026-01-07")]
    assert day_two
    assert not [
        r for r in rows(tmp_path, "A", reason="daily_loss") if r[0].startswith("2026-01-07")
    ]
    assert day_three_ok


def test_drawdown_stop_pauses_until_a_person_resumes(tmp_path: Path) -> None:
    run_pots(tmp_path, {"B": {"drawdown_stop_pct": 5.0}}).dispose()
    assert [r for r in rows(tmp_path, "B", reason="drawdown_stop") if r[0].startswith("2026-01-07")]
    assert (tmp_path / "paused" / "PotB-001").exists()


def test_resume_clears_the_pause(tmp_path: Path) -> None:
    from nautilus_trading.pipeline.risk import resume_pot

    run_pots(tmp_path, {"B": {"drawdown_stop_pct": 5.0}}).dispose()
    resume_pot(tmp_path, "PotB-001")
    assert not (tmp_path / "paused" / "PotB-001").exists()


def test_kill_switch_survives_a_restart(tmp_path: Path) -> None:
    from nautilus_trading.pipeline.risk import set_kill_switch

    set_kill_switch(tmp_path, on=True)
    run_pots(tmp_path, {"A": {}, "B": {}}, bars=6).dispose()
    for pot in "AB":
        assert len(rows(tmp_path, pot, reason="kill_switch")) == 6
        assert not rows(tmp_path, pot, accepted=1)
    set_kill_switch(tmp_path, on=False)
    assert not (tmp_path / "KILL").exists()


def test_closing_orders_pass_even_when_paused(tmp_path: Path) -> None:
    class BuyThenClose(BuyEveryBar):
        n = 0

        def on_bar(self, bar: Bar) -> None:
            self.n += 1
            if self.n == 72:
                self.close_all_positions(INST.id)
            else:
                super().on_bar(bar)

    engine = new_engine()
    engine.add_data(hourly_bars(72))
    cfg = Cfg(
        pot_id="PotB-001",
        state_dir=str(tmp_path),
        drawdown_stop_pct=5.0,
        strategy_id="PotB-001",
        oms_type="HEDGING",
        order_id_tag="B",
    )
    engine.add_strategy(BuyThenClose(cfg))
    engine.run()
    assert rows(tmp_path, "B", reason="drawdown_stop")  # it was paused...
    assert [
        r for r in rows(tmp_path, "B", accepted=1) if r[1] == "SELL"
    ]  # ...and the close still went
    assert not [p for p in engine.cache.positions_open() if str(p.strategy_id).startswith("PotB")]
    engine.dispose()


def test_each_decision_is_audited_with_its_reason(tmp_path: Path) -> None:
    run_pots(
        tmp_path, {"A": {"daily_loss_limit": 300}, "C": {"max_position_notional": 2000}}
    ).dispose()
    conn = sqlite3.connect(tmp_path / "audit.sqlite")
    bad = conn.execute("SELECT COUNT(*) FROM audit WHERE accepted=0 AND reason=''").fetchone()[0]
    total = conn.execute("SELECT COUNT(*) FROM audit").fetchone()[0]
    conn.close()
    assert bad == 0
    assert total >= 72 * 2
