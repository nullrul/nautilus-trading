"""A pitch never decides for the person (spec: pot-risk-layer)."""

from __future__ import annotations

from datetime import date

import pytest

from nautilus_trading.pipeline.pitch import PitchError, render_pitch

ARGS = {
    "pot_key": "Mom-001",
    "name": "Momentum on SPY",
    "what": "Long when the 20-day return is positive.",
    "why": "Tests trend against the baseline.",
    "evidence": {"Return vs baseline": "+0.4 pp", "Costs counted": "yes"},
    "limits": "One share, daily loss limit and drawdown stop as the other pots.",
    "today": date(2026, 12, 23),
}


def test_a_pitch_has_every_section_and_no_decision() -> None:
    pitch = render_pitch(**ARGS)  # type: ignore[arg-type]
    assert "Decision" not in pitch.properties
    assert pitch.properties["Pot key"] == "Mom-001"
    for heading in ("## What it is", "## Why", "## Evidence (after costs)", "## Limits"):
        assert heading in pitch.content
    assert "- Return vs baseline: +0.4 pp" in pitch.content


@pytest.mark.parametrize(
    "change",
    [
        {"pot_key": "momentum"},
        {"evidence": {}},
        {"limits": " "},
        {"why": "Account DU1234567 did well."},
    ],
)
def test_a_bad_pitch_is_refused(change: dict[str, object]) -> None:
    with pytest.raises(PitchError):
        render_pitch(**{**ARGS, **change})  # type: ignore[arg-type]
