"""Three pots on one ticker through the per-pot risk checks, in a backtest (task 1.2)."""

import sqlite3

import pytest

from .pot_harness import INST, Operator, OperatorCfg, PotCfg, PotStrategy, hourly_bars, new_engine

pytestmark = pytest.mark.filterwarnings("ignore")


class Pot(PotStrategy):
    pass


@pytest.fixture
def audit(tmp_path):
    kill, db = str(tmp_path / "KILL"), str(tmp_path / "audit.sqlite")
    engine = new_engine()
    engine.add_data(hourly_bars())
    pots = {
        "A": {"daily_loss_limit": 300},
        "B": {"drawdown_stop_pct": 5.0},
        "C": {"max_position_notional": 2000},
    }
    for tag, limits in pots.items():
        cfg = PotCfg(kill_path=kill, db_path=db, **limits, strategy_id=f"Pot{tag}-001", oms_type="HEDGING")
        engine.add_strategy(Pot(cfg))
    engine.add_strategy(Operator(OperatorCfg(kill_path=kill)))
    engine.run()
    conn = sqlite3.connect(db)
    yield conn
    conn.close()
    engine.dispose()


def count(conn, pot, reason, day=None):
    q = "SELECT COUNT(*) FROM audit WHERE pot LIKE ? AND reason=?"
    args = [f"Pot{pot}%", reason]
    if day:
        q += " AND ts LIKE ?"
        args.append(f"2026-01-{day}%")
    return conn.execute(q, args).fetchone()[0]


def test_daily_loss_stops_the_pot_for_the_rest_of_day_two(audit):
    assert count(audit, "A", "daily_loss", "06") > 0
    assert count(audit, "A", "daily_loss", "07") == 0


def test_daily_loss_releases_the_next_day(audit):
    accepted_day_three = audit.execute(
        "SELECT COUNT(*) FROM audit WHERE pot LIKE 'PotA%' AND accepted=1 AND ts LIKE '2026-01-07%'"
        " AND ts < '2026-01-07T12'"
    ).fetchone()[0]
    assert accepted_day_three > 0


def test_drawdown_stop_stays_paused_on_day_three(audit):
    assert count(audit, "B", "drawdown_stop", "07") > 0


def test_position_cap_refuses_orders(audit):
    assert count(audit, "C", "position_cap") > 0


def test_kill_switch_stops_every_pot(audit):
    for pot in "ABC":
        assert count(audit, pot, "kill_switch") > 0


def test_every_decision_has_a_reason_or_is_accepted(audit):
    bad = audit.execute("SELECT COUNT(*) FROM audit WHERE accepted=0 AND reason=''").fetchone()[0]
    assert bad == 0
    assert INST.id.value == "AAA.XNAS"
