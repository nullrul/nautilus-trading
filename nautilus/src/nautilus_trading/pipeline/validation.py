"""Validation: honest baselines, cost stress, freeze-then-score-once and single-use approval.

Everything here is plain arithmetic and small files, so it can be tested without an engine.
Money is per contract: ``multiplier`` turns a price move into currency (spec: ``validation``).
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import msgspec.yaml

from nautilus_trading.pipeline.manifest import Manifest


class ValidationError(Exception):
    """Inputs are missing or inconsistent, so nothing can be scored."""


class AlreadyScored(ValidationError):  # noqa: N818 - reads as the state it names
    """A frozen candidate has been scored; it cannot be scored again."""


@dataclass(frozen=True)
class Scorecard:
    net_pnl: float
    max_drawdown: float  # positive number: the deepest fall of cumulative P&L from its peak
    time_exposed: float  # share of sessions with a position, 0.0 to 1.0


def score_positions(
    prices: Sequence[float],
    positions: Sequence[int],
    *,
    multiplier: float,
    fee_per_side: float,
    cost_factor: float = 1.0,
) -> Scorecard:
    """P&L of holding ``positions[i]`` contracts over the move from ``prices[i]`` to ``prices[i+1]``.

    Every change of position pays ``fee_per_side`` per contract, times ``cost_factor`` (the stress).
    """
    if len(prices) < 2 or len(positions) != len(prices) - 1:  # noqa: PLR2004
        raise ValidationError("need prices for every session and one position per move")
    if multiplier <= 0 or fee_per_side < 0:
        raise ValidationError("multiplier must be positive and fee cannot be negative")
    cumulative = peak = drawdown = 0.0
    previous = 0
    for i, held in enumerate(positions):
        cumulative -= abs(held - previous) * fee_per_side * cost_factor
        cumulative += held * (prices[i + 1] - prices[i]) * multiplier
        previous = held
        peak = max(peak, cumulative)
        drawdown = max(drawdown, peak - cumulative)
    cumulative -= abs(previous) * fee_per_side * cost_factor  # close at the end
    drawdown = max(drawdown, peak - cumulative)
    exposed = sum(1 for held in positions if held != 0) / len(positions)
    return Scorecard(net_pnl=cumulative, max_drawdown=drawdown, time_exposed=exposed)


def baseline_flat(sessions: int) -> Scorecard:
    if sessions < 1:
        raise ValidationError("no sessions")
    return Scorecard(net_pnl=0.0, max_drawdown=0.0, time_exposed=0.0)


def baseline_one_contract(
    prices: Sequence[float], *, multiplier: float, fee_per_side: float, cost_factor: float = 1.0
) -> Scorecard:
    """Hold one contract through every eligible session, same costs as the candidate."""
    return score_positions(
        prices,
        [1] * (len(prices) - 1),
        multiplier=multiplier,
        fee_per_side=fee_per_side,
        cost_factor=cost_factor,
    )


@dataclass(frozen=True)
class Decision:
    propose: bool
    reason: str


def decide(  # noqa: PLR0913 - the inputs of one honest comparison
    prices: Sequence[float] | None,
    positions: Sequence[int] | None,
    *,
    multiplier: float | None,
    fee_per_side: float | None,
    stress_factor: float = 2.0,
) -> Decision:
    """Propose only if the candidate beats both baselines after costs are stressed."""
    if not prices or positions is None or multiplier is None or fee_per_side is None:
        return Decision(False, "inputs missing: no proposal")
    try:
        cand = score_positions(
            prices,
            positions,
            multiplier=multiplier,
            fee_per_side=fee_per_side,
            cost_factor=stress_factor,
        )
        fixed = baseline_one_contract(
            prices, multiplier=multiplier, fee_per_side=fee_per_side, cost_factor=stress_factor
        )
        flat = baseline_flat(len(positions))
    except ValidationError as err:
        return Decision(False, f"inputs invalid: {err}")
    if cand.net_pnl <= flat.net_pnl:
        return Decision(False, "loses to staying flat after the cost stress")
    if cand.net_pnl <= fixed.net_pnl:
        return Decision(False, "loses to fixed one-contract exposure after the cost stress")
    return Decision(True, "beats both baselines after the cost stress")


def manifest_id(manifest: Manifest) -> str:
    """A stable id for exactly this manifest: every field counts."""
    import hashlib  # noqa: PLC0415

    return hashlib.sha256(msgspec.yaml.encode(manifest)).hexdigest()[:32]


def _create_once(path: Path, text: str) -> bool:
    """Create ``path`` with ``text``. Returns False if it already exists."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w") as handle:
        handle.write(text)
    return True


@dataclass(frozen=True)
class Window:
    """A chronological span of dates (ISO strings sort correctly)."""

    start: str
    end: str


def freeze(state_dir: Path, manifest: Manifest, *, develop: Window, score: Window) -> str:
    """Freeze a candidate. The scoring window must come after the window it was developed on."""
    if not develop.start < develop.end or not score.start < score.end:
        raise ValidationError("a window must end after it starts")
    if score.start <= develop.end:
        raise ValidationError("the scoring window must come after the development window")
    ident = manifest_id(manifest)
    _create_once(
        state_dir / "frozen" / f"{ident}.yaml",
        f"develop: [{develop.start}, {develop.end}]\nscore: [{score.start}, {score.end}]\n",
    )
    return ident


def score_once(state_dir: Path, manifest: Manifest, result: Scorecard) -> None:
    """Record the one score of a frozen candidate. A second score is refused."""
    ident = manifest_id(manifest)
    if not (state_dir / "frozen" / f"{ident}.yaml").exists():
        raise ValidationError("candidate is not frozen")
    text = (
        f"net_pnl: {result.net_pnl}\nmax_drawdown: {result.max_drawdown}\n"
        f"time_exposed: {result.time_exposed}\n"
    )
    if not _create_once(state_dir / "scored" / f"{ident}.yaml", text):
        raise AlreadyScored(f"candidate {ident} has already been scored")


def approve(state_dir: Path, manifest: Manifest) -> bool:
    """Approve exactly this manifest. True if this call activated it, False if it already was."""
    ident = manifest_id(manifest)
    if not (state_dir / "scored" / f"{ident}.yaml").exists():
        raise ValidationError("only a scored candidate can be approved")
    return _create_once(
        state_dir / "approvals" / f"{ident}.yaml", msgspec.yaml.encode(manifest).decode()
    )


def is_approved(state_dir: Path, manifest: Manifest) -> bool:
    """Changed inputs change the id, so a changed manifest is not approved."""
    return (state_dir / "approvals" / f"{manifest_id(manifest)}.yaml").exists()
