"""``nt research run`` - test candidates on past prices and write pitch files for the winners.

It reads local files and runs Nautilus's backtest engine. It never connects to IB Gateway, never
places an order and never touches Notion, and it has no schedule (spec: ``research-job``).
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Annotated

import typer

from nautilus_trading.pipeline.pitch import Limits
from nautilus_trading.pipeline.research import (
    Costs,
    load_candidates,
    load_closes,
    run_research,
)
from nautilus_trading.pipeline.validation import ValidationError

research_app = typer.Typer(
    help="Research job: test candidates, pitch the winners.", no_args_is_help=True
)


def _window(text: str) -> tuple[str, str]:
    start, _, end = text.partition(":")
    try:
        date.fromisoformat(start)
        date.fromisoformat(end)
    except ValueError as err:
        raise typer.BadParameter("a window looks like 2020-01-01:2023-12-31") from err
    return start, end


@research_app.command("run")
def run(  # noqa: PLR0913 - the options of one run
    candidates: Annotated[Path, typer.Option(help="YAML list of candidates")],
    prices: Annotated[
        Path, typer.Option(help="CSV of SPY closes (daily, or 1-minute with UTC timestamps)")
    ],
    develop: Annotated[str, typer.Option(help="Window candidates are chosen on, START:END")],
    score: Annotated[str, typer.Option(help="Later window, scored once, START:END")],
    out: Annotated[Path, typer.Option(help="Folder for trial records, pitch files and the report")],
    data_used: Annotated[
        str, typer.Option(help="Which prices these are, for the pitch")
    ] = "SPY daily closes",
    taken: Annotated[
        str, typer.Option(help="Pot keys already used, comma separated")
    ] = "Mile-001,Base-001,Trend-001",
    fee_per_fill: Annotated[float, typer.Option()] = 1.0,
    slippage_ticks: Annotated[int, typer.Option()] = 1,
    daily_loss_limit: Annotated[float, typer.Option()] = 200.0,
    drawdown_stop_pct: Annotated[float, typer.Option()] = 10.0,
    max_position: Annotated[float, typer.Option()] = 10_000.0,
    label: Annotated[str, typer.Option()] = "",
) -> None:
    """Run every candidate once and print what was pitched and what was rejected."""
    try:
        summary = run_research(
            load_candidates(candidates),
            load_closes(prices),
            develop=_window(develop),
            score=_window(score),
            costs=Costs(fee_per_fill, slippage_ticks),
            out_dir=out,
            today=date.today(),  # noqa: DTZ011
            taken_keys=[k.strip() for k in taken.split(",") if k.strip()],
            limits=Limits(daily_loss_limit, drawdown_stop_pct, max_position),
            data_used=data_used,
            label=label,
        )
    except ValidationError as err:
        typer.echo(f"research stopped: {err}")
        raise typer.Exit(1) from err
    typer.echo(summary.report.read_text())
    for path in summary.pitch_files:
        typer.echo(f"pitch file: {path}")
