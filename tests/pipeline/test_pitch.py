"""A pitch never decides for the person (spec: pot-risk-layer) and never invents numbers."""

from __future__ import annotations

from datetime import date

import pytest

from nautilus_trading.pipeline.pitch import Backtest, Limits, PitchError, render_pitch

RULES = {
    "What it trades": "SPY, 1-minute bars",
    "Entry": "Long when the 10-bar EMA is above the 30-bar EMA",
    "Exit": "Otherwise flat; flat 10 minutes before the close",
    "Sizing": "One share",
    "Costs counted": "Fee per fill and slippage in ticks",
}
ARGS = {
    "pot_key": "Mom-001",
    "name": "Momentum on SPY",
    "thesis": "Short rises tend to continue a little.",
    "rules": RULES,
    "limits": Limits(daily_loss_limit=100, drawdown_stop_pct=10, max_position=2000),
    "when_it_fails": "Choppy sideways markets.",
    "today": date(2026, 12, 23),
}
BACKTEST = Backtest(
    data_used="IBKR SPY 1-minute bars",
    start=date(2026, 11, 1),
    end=date(2026, 11, 30),
    costs_counted=True,
    return_pct=1.5,
    benchmark_return_pct=2.0,
    sharpe=0.8,
    worst_drawdown_pct=3.0,
    win_rate_pct=48.0,
    trades=120,
)
SECTIONS = (
    "## 1. Thesis",
    "## 2. Rules",
    "## 3. Risk limits",
    "## 4. Backtest",
    "## 5. Charts",
    "## 6. When it fails",
    "## 7. What approving does",
)


def test_a_pitch_has_every_section_and_no_decision() -> None:
    pitch = render_pitch(**ARGS)  # type: ignore[arg-type]
    assert "Decision" not in pitch.properties
    assert pitch.properties["Pot key"] == "Mom-001"
    assert pitch.properties["Daily loss limit"] == 100
    positions = [pitch.content.index(heading) for heading in SECTIONS]
    assert positions == sorted(positions)


def test_without_a_backtest_the_page_says_so_and_the_numbers_stay_empty() -> None:
    pitch = render_pitch(**ARGS)  # type: ignore[arg-type]
    assert "Not computed yet" in pitch.content
    for field in ("Return %", "Sharpe", "Trades", "Data used"):
        assert field not in pitch.properties


def test_a_backtest_puts_its_numbers_in_properties_not_text() -> None:
    pitch = render_pitch(**ARGS, backtest=BACKTEST)  # type: ignore[arg-type]
    assert pitch.properties["Return %"] == 1.5
    assert pitch.properties["date:Backtest end:start"] == "2026-11-30"
    assert "IBKR SPY 1-minute bars" in pitch.content
    assert "1.5" not in pitch.content


@pytest.mark.parametrize(
    "change",
    [
        {"pot_key": "momentum"},
        {"when_it_fails": " "},
        {"rules": {**RULES, "Exit": ""}},
        {"thesis": "Account DU1234567 did well."},
        {"backtest": Backtest(**{**BACKTEST.__dict__, "data_used": " "})},
        {"backtest": Backtest(**{**BACKTEST.__dict__, "costs_counted": False})},
    ],
)
def test_a_bad_pitch_is_refused(change: dict[str, object]) -> None:
    with pytest.raises(PitchError):
        render_pitch(**{**ARGS, **change})  # type: ignore[arg-type]
