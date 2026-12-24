"""The research job's bookkeeping: an explicit candidate list and a record of every try.

Candidates come from a file, not from a search that grows by itself. Every candidate that is run
gets a trial record, winner or loser, so a pitch can say how many were tried (spec:
``research-job``). Nothing here touches IB Gateway, Notion or orders.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import msgspec
import msgspec.yaml

from nautilus_trading.pipeline.validation import ValidationError

OUTCOMES = ("rejected", "frozen", "pitched", "no_data")


class Candidate(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    """A registered strategy and one fixed parameter set. ``source`` says where the idea came from."""

    name: str
    strategy: str
    params: dict[str, Any] = {}
    source: str = "list"


def candidate_id(candidate: Candidate) -> str:
    """Stable id of exactly this strategy and parameter set (the name does not count)."""
    canonical = json.dumps(
        {"strategy": candidate.strategy, "params": candidate.params},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def load_candidates(path: Path) -> list[Candidate]:
    """Read the candidate list. A repeated strategy and parameter set is refused."""
    try:
        found = msgspec.yaml.decode(path.read_bytes(), type=dict[str, list[Candidate]])
    except (OSError, msgspec.DecodeError, msgspec.ValidationError) as err:
        raise ValidationError(f"candidate list unreadable: {err}") from err
    candidates = found.get("candidates", [])
    seen: set[str] = set()
    for cand in candidates:
        ident = candidate_id(cand)
        if ident in seen:
            raise ValidationError(f"candidate {cand.name} repeats an earlier strategy and params")
        seen.add(ident)
    return candidates


@dataclass(frozen=True)
class Trial:
    candidate_id: str
    name: str
    source: str
    window: tuple[str, str]
    outcome: str
    reason: str
    net_pnl: float | None = None


def record_trial(state_dir: Path, run: str, trial: Trial) -> None:
    """Append one line to the run's trial file. The file only grows."""
    if trial.outcome not in OUTCOMES:
        raise ValidationError(f"unknown outcome {trial.outcome!r}")
    path = state_dir / "trials" / f"{run}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    line = {
        "candidate_id": trial.candidate_id,
        "name": trial.name,
        "source": trial.source,
        "window": list(trial.window),
        "outcome": trial.outcome,
        "reason": trial.reason,
        "net_pnl": trial.net_pnl,
    }
    with path.open("a") as handle:
        handle.write(json.dumps(line) + "\n")


def read_trials(state_dir: Path, run: str) -> list[dict[str, Any]]:
    path = state_dir / "trials" / f"{run}.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def tries_in_run(state_dir: Path, run: str) -> int:
    """How many different candidates were tried in this run (what a pitch must state)."""
    return len({t["candidate_id"] for t in read_trials(state_dir, run)})


def run_name(today: date, label: str = "") -> str:
    return f"{today.isoformat()}{('-' + label) if label else ''}"


# --- backtest of one candidate (task 1.2) -------------------------------------------------------

_DAY_NS = 86_400_000_000_000
_START_MONEY = 1_000_000.0


@dataclass(frozen=True)
class Costs:
    """Fee per fill in currency, and slippage in whole ticks. The stress multiplies both."""

    fee_per_fill: float = 1.0
    slippage_ticks: int = 1

    def stressed(self, factor: int) -> Costs:
        return Costs(self.fee_per_fill * factor, self.slippage_ticks * factor)


@dataclass(frozen=True)
class RunResult:
    """What one engine run produced, all after fees and slippage."""

    net_pnl: float
    max_drawdown: float
    time_exposed: float
    fills: int
    equity: tuple[float, ...] = ()  # profit so far at each daily close
    round_trips: int = 0  # positions opened and closed again
    wins: int = 0  # of those, how many made money after costs


def _engine_run(
    candidate: Candidate, closes: Sequence[tuple[str, float]], costs: Costs, state: Path
):  # noqa: ANN202
    """Run the candidate's real strategy in Nautilus's engine on daily bars of one equity."""
    import pandas as pd  # type: ignore[import-untyped]  # noqa: PLC0415 - heavy import
    from nautilus_trader.backtest.engine import BacktestEngine  # noqa: PLC0415
    from nautilus_trader.backtest.models import FixedFeeModel  # noqa: PLC0415
    from nautilus_trader.config import (  # noqa: PLC0415
        BacktestEngineConfig,
        ImportableStrategyConfig,
        LoggingConfig,
    )
    from nautilus_trader.model.currencies import USD  # noqa: PLC0415
    from nautilus_trader.model.data import Bar, BarType  # noqa: PLC0415
    from nautilus_trader.model.enums import AccountType, OmsType  # noqa: PLC0415
    from nautilus_trader.model.identifiers import Venue  # noqa: PLC0415
    from nautilus_trader.model.objects import Money, Price, Quantity  # noqa: PLC0415
    from nautilus_trader.test_kit.providers import TestInstrumentProvider  # noqa: PLC0415

    from nautilus_trading.cli._strategy_specs import get_strategy_specs  # noqa: PLC0415
    from nautilus_trading.pipeline.costs import TickSlippageFillModel  # noqa: PLC0415

    specs = get_strategy_specs()
    if candidate.strategy not in specs:
        raise ValidationError(f"strategy {candidate.strategy!r} is not registered")
    spec = specs[candidate.strategy]
    inst = TestInstrumentProvider.equity(symbol="SPY", venue="XNAS")
    bar_type = BarType.from_str(f"{inst.id}-1-DAY-LAST-EXTERNAL")
    args = {
        "pot_id": "Research",
        "state_dir": str(state),
        "instrument_id": str(inst.id),
        "bar_type": str(bar_type),
        **candidate.params,
    }
    engine = BacktestEngine(
        BacktestEngineConfig(
            logging=LoggingConfig(bypass_logging=True),
            strategies=[
                ImportableStrategyConfig(
                    strategy_path=spec.strategy_path,
                    config_path=spec.config_path,
                    config=spec.builder.build(args),
                )
            ],
        )
    )
    engine.add_venue(
        venue=Venue("XNAS"),
        oms_type=OmsType.NETTING,
        account_type=AccountType.MARGIN,
        base_currency=USD,
        starting_balances=[Money(_START_MONEY, USD)],
        fill_model=TickSlippageFillModel(costs.slippage_ticks),
        fee_model=FixedFeeModel(commission=Money(costs.fee_per_fill, USD)),
    )
    engine.add_instrument(inst)
    bars = []
    for day, close in closes:
        ts = int(pd.Timestamp(day, tz="UTC").value) + _DAY_NS - 1_000_000_000
        px = Price.from_str(f"{close:.2f}")
        bars.append(Bar(bar_type, px, px, px, px, Quantity.from_int(1_000), ts, ts))
    engine.add_data(bars)
    return engine, bars


def run_candidate(
    candidate: Candidate, closes: Sequence[tuple[str, float]], costs: Costs, state: Path
) -> RunResult:
    """One backtest. ``closes`` is (ISO date, close) in time order; nothing later than a bar is seen."""
    from nautilus_trader.model.events import OrderFilled  # noqa: PLC0415

    if len(closes) < 2:  # noqa: PLR2004
        raise ValidationError("need at least two daily closes")
    engine, bars = _engine_run(candidate, closes, costs, state)
    try:
        engine.run()
        events = sorted(
            (e for o in engine.cache.orders() for e in o.events if isinstance(e, OrderFilled)),
            key=lambda e: e.ts_event,
        )
        book = _Book()
        index = 0
        curve: list[float] = []
        peak = drawdown = 0.0
        exposed = 0
        for bar in bars:
            while index < len(events) and events[index].ts_event <= bar.ts_event:
                book.apply(events[index])
                index += 1
            equity = book.cash + book.held * float(bar.close)
            curve.append(equity)
            peak = max(peak, equity)
            drawdown = max(drawdown, peak - equity)
            exposed += book.held != 0
        for ev in events[index:]:  # fills after the last bar (the closing order)
            book.apply(ev)
        final = book.cash + book.held * float(bars[-1].close)
        return RunResult(
            final, drawdown, exposed / len(bars), len(events), tuple(curve), book.trips, book.wins
        )
    finally:
        engine.dispose()


class _Book:
    """Cash, shares held and closed round trips, rebuilt from the engine's own fills."""

    def __init__(self) -> None:
        self.cash = self.held = 0.0
        self.trips = self.wins = 0
        self._cash_at_open = 0.0

    def apply(self, ev: Any) -> None:  # noqa: ANN401
        if self.held == 0:
            self._cash_at_open = self.cash
        sign = 1.0 if ev.order_side.name == "BUY" else -1.0
        self.cash -= sign * float(ev.last_qty) * float(ev.last_px) + float(ev.commission)
        self.held += sign * float(ev.last_qty)
        if self.held == 0:
            self.trips += 1
            self.wins += self.cash > self._cash_at_open


# --- develop, freeze, score once, cost stress (task 1.3) ----------------------------------------

STRESS = 2
BASELINE = Candidate("baseline", "hold_one", {}, source="baseline")
INSTRUMENT = "SPY.XNAS"


@dataclass(frozen=True)
class Evaluation:
    candidate: Candidate
    outcome: str  # one of OUTCOMES
    reason: str
    manifest_id: str | None = None
    develop: RunResult | None = None
    scored: RunResult | None = None
    baseline_scored: RunResult | None = None


def _slice(closes: Sequence[tuple[str, float]], window: tuple[str, str]) -> list[tuple[str, float]]:
    return [(d, c) for d, c in closes if window[0] <= d <= window[1]]


def _covers(closes: Sequence[tuple[str, float]], window: tuple[str, str]) -> bool:
    """The catalog covers a window if it has a close on or near both ends (within 5 days)."""
    from datetime import date as _date  # noqa: PLC0415
    from datetime import timedelta

    if not closes:
        return False
    first, last = closes[0][0], closes[-1][0]
    slack = timedelta(days=5)
    return (
        _date.fromisoformat(first) <= _date.fromisoformat(window[0]) + slack
        and _date.fromisoformat(last) >= _date.fromisoformat(window[1]) - slack
    )


def evaluate(  # noqa: PLR0913 - one honest evaluation has these inputs
    candidate: Candidate,
    closes: Sequence[tuple[str, float]],
    *,
    develop: tuple[str, str],
    score: tuple[str, str],
    costs: Costs,
    state_dir: Path,
    run: str,
    catalog_version: str,
) -> Evaluation:
    """Run, freeze, score once on the later window with stressed costs, and decide.

    A candidate is pitched only if it beats staying flat (zero) and the baseline on the scoring
    window after costs of twice the size. Every outcome is written to the trial record.
    """
    from nautilus_trading.pipeline.manifest import build_manifest  # noqa: PLC0415
    from nautilus_trading.pipeline.validation import (  # noqa: PLC0415
        Scorecard,
        Window,
        freeze,
        manifest_id,
        score_once,
    )

    ident = candidate_id(candidate)

    def finish(ev: Evaluation, window: tuple[str, str]) -> Evaluation:
        result = ev.scored or ev.develop
        pnl = result.net_pnl if result else None
        record_trial(
            state_dir,
            run,
            Trial(ident, candidate.name, candidate.source, window, ev.outcome, ev.reason, pnl),
        )
        return ev

    for window in (develop, score):
        if not _covers(closes, window):
            reason = f"the catalog does not cover {window[0]} to {window[1]}"
            return finish(Evaluation(candidate, "no_data", reason), window)
    scratch = state_dir / "scratch"
    dev = run_candidate(candidate, _slice(closes, develop), costs, scratch / "dev")
    base_dev = run_candidate(BASELINE, _slice(closes, develop), costs, scratch / "base-dev")
    if dev.net_pnl <= 0 or dev.net_pnl <= base_dev.net_pnl:
        why = "loses to staying flat" if dev.net_pnl <= 0 else "loses to the baseline"
        return finish(
            Evaluation(candidate, "rejected", f"{why} on the develop window", develop=dev), develop
        )
    manifest = build_manifest(
        pot_id=f"Res-{ident}",
        strategy=candidate.strategy,
        config=candidate.params,
        catalog_version=catalog_version,
        instrument_id=INSTRUMENT,
    )
    freeze(state_dir, manifest, develop=Window(*develop), score=Window(*score))
    stressed = costs.stressed(STRESS)
    out = run_candidate(candidate, _slice(closes, score), stressed, scratch / "score")
    base_out = run_candidate(BASELINE, _slice(closes, score), stressed, scratch / "base-score")
    score_once(state_dir, manifest, Scorecard(out.net_pnl, out.max_drawdown, out.time_exposed))
    mid = manifest_id(manifest)
    if out.net_pnl <= 0:
        outcome, why = "rejected", "loses to staying flat on the later window after the cost stress"
    elif out.net_pnl <= base_out.net_pnl:
        outcome, why = "rejected", "loses to the baseline on the later window after the cost stress"
    else:
        outcome, why = (
            "pitched",
            "beats flat and the baseline on the later window after the cost stress",
        )
    return finish(Evaluation(candidate, outcome, why, mid, dev, out, base_out), score)


# --- prices, pitch files and the run (task 1.4) -------------------------------------------------


def load_closes(path: Path) -> list[tuple[str, float]]:
    """Daily closes from a CSV with a date or timestamp column and a close column.

    A file with several rows per New York day (1-minute bars, UTC timestamps) is cut down to the
    last close of each day.
    """
    import pandas as pd  # noqa: PLC0415

    try:
        frame = pd.read_csv(path)
    except (OSError, ValueError) as err:
        raise ValidationError(f"prices unreadable: {err}") from err
    frame.columns = [str(c).strip().lower() for c in frame.columns]
    stamp = next(
        (
            c
            for c in ("date", "timestamp", "timestamp_utc", "datetime", "time")
            if c in frame.columns
        ),
        None,
    )
    if stamp is None or "close" not in frame.columns:
        raise ValidationError("prices need a date (or timestamp) column and a close column")
    when = pd.to_datetime(frame[stamp], utc=True)
    frame["day"] = when.dt.tz_convert("America/New_York").dt.date.astype(str)
    daily = frame.sort_values(stamp).groupby("day", sort=True)["close"].last()
    return [(str(day), float(close)) for day, close in daily.items() if close > 0]


_PREFIX = {"ema_trend": "Trend", "rsi_revert": "Rsi"}
_FAILS_DEFAULT = (
    "It stops working when the market behaves unlike the prices it was tested on, and costs "
    "eat small gains."
)
_FAILS = {
    "ema_trend": (
        "In choppy sideways markets a trend rule buys and sells again and again and costs eat "
        "the gains. In a fast crash it exits late."
    ),
    "rsi_revert": (
        "In a steady fall it keeps buying dips that do not bounce, and it sits out the "
        "strongest part of a rally. Few trades means the test says little."
    ),
}


def next_pot_key(strategy: str, taken: Sequence[str]) -> str:
    """The next free key of this strategy, for example Trend-002 when Trend-001 is taken."""
    prefix = _PREFIX.get(strategy, strategy.split("_")[0].capitalize())
    used = [int(k.rsplit("-", 1)[1]) for k in taken if k.startswith(prefix + "-")]
    return f"{prefix}-{max(used, default=0) + 1:03d}"


def _backtest_for_pitch(
    ev: Evaluation, closes: Sequence[tuple[str, float]], score: tuple[str, str], data_used: str
) -> Any:  # noqa: ANN401
    from statistics import mean, stdev  # noqa: PLC0415

    from nautilus_trading.pipeline.pitch import Backtest  # noqa: PLC0415

    assert ev.scored is not None  # noqa: S101 - only a scored candidate is pitched
    window = _slice(closes, score)
    first, last = window[0][1], window[-1][1]
    steps = [b - a for a, b in zip(ev.scored.equity, ev.scored.equity[1:], strict=False)]
    sharpe = mean(steps) / stdev(steps) * 252**0.5 if len(steps) > 2 and stdev(steps) > 0 else 0.0  # noqa: PLR2004
    trips = ev.scored.round_trips
    return Backtest(
        data_used=data_used,
        start=date.fromisoformat(window[0][0]),
        end=date.fromisoformat(window[-1][0]),
        costs_counted=True,
        return_pct=round(ev.scored.net_pnl / first * 100, 2),
        benchmark_return_pct=round((last / first - 1) * 100, 2),
        sharpe=round(sharpe, 2),
        worst_drawdown_pct=round(ev.scored.max_drawdown / first * 100, 2),
        win_rate_pct=round(ev.scored.wins / trips * 100, 1) if trips else 0.0,
        trades=trips,
    )


def write_pitch_file(  # noqa: PLR0913 - one pitch file has these parts
    out_dir: Path,
    ev: Evaluation,
    closes: Sequence[tuple[str, float]],
    *,
    score: tuple[str, str],
    pot_key: str,
    tries: int,
    data_used: str,
    today: date,
    limits: Any,  # noqa: ANN401
) -> Path:
    """Write one pitch file for a winner. It is a file only: no Notion, and no Decision."""
    from nautilus_trading.pipeline.pitch import render_pitch  # noqa: PLC0415

    cand = ev.candidate
    params = ", ".join(f"{k} {v}" for k, v in sorted(cand.params.items())) or "no parameters"
    pitch = render_pitch(
        pot_key=pot_key,
        name=f"{cand.name} on SPY",
        thesis=(
            f"A rule-based idea ({cand.source}): {cand.name}. It is long SPY while its rule is "
            "on and flat otherwise, and it beat staying flat and holding SPY on prices it was "
            "not tuned on, with costs doubled."
        ),
        rules={
            "What it trades": "SPY, long only",
            "Entry": f"{cand.strategy} rule says long ({params})",
            "Exit": f"{cand.strategy} rule says flat",
            "Sizing": "One share per signal",
            "Costs counted": "A fee on every fill and slippage on every fill, doubled for the test",
        },
        limits=limits,
        when_it_fails=_FAILS.get(cand.strategy, _FAILS_DEFAULT),
        today=today,
        backtest=_backtest_for_pitch(ev, closes, score, data_used),
    )
    path = out_dir / "pitches" / f"{pot_key}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = {
        "manifest_id": ev.manifest_id,
        "candidates_tried_in_run": tries,
        "properties": pitch.properties,
        "content": pitch.content,
    }
    path.write_bytes(msgspec.yaml.encode(doc))
    return path


@dataclass(frozen=True)
class RunSummary:
    run: str
    evaluations: tuple[Evaluation, ...]
    pitch_files: tuple[Path, ...]
    report: Path


def run_research(  # noqa: PLR0913 - one run has these inputs
    candidates: Sequence[Candidate],
    closes: Sequence[tuple[str, float]],
    *,
    develop: tuple[str, str],
    score: tuple[str, str],
    costs: Costs,
    out_dir: Path,
    today: date,
    taken_keys: Sequence[str],
    limits: Any,  # noqa: ANN401
    data_used: str,
    label: str = "",
) -> RunSummary:
    """Evaluate every candidate, write pitch files for winners and a report of every try."""
    run = run_name(today, label)
    version = hashlib.sha256(json.dumps(closes).encode()).hexdigest()[:12]
    evaluations = [
        evaluate(
            cand,
            closes,
            develop=develop,
            score=score,
            costs=costs,
            state_dir=out_dir,
            run=run,
            catalog_version=version,
        )  # fmt: skip
        for cand in candidates
    ]
    tries = tries_in_run(out_dir, run)
    keys = list(taken_keys)
    files: list[Path] = []
    for ev in evaluations:
        if ev.outcome != "pitched":
            continue
        key = next_pot_key(ev.candidate.strategy, keys)
        keys.append(key)
        files.append(
            write_pitch_file(
                out_dir,
                ev,
                closes,
                score=score,
                pot_key=key,
                tries=tries,
                data_used=data_used,
                today=today,
                limits=limits,
            )  # fmt: skip
        )
    lines = [f"# Research run {run}", "", f"Candidates tried: {tries}", ""]
    for ev in evaluations:
        lines.append(f"- {ev.candidate.name} ({ev.candidate.source}): {ev.outcome}, {ev.reason}")
    report = out_dir / "reports" / f"{run}.md"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("\n".join(lines) + "\n")
    return RunSummary(run, tuple(evaluations), tuple(files), report)
