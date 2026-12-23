"""Pitch a pot: the row a Claude session adds to the Notion table Pot proposals.

``render_pitch`` builds the properties and page text for ONE new row, in the same one-page tear
sheet as the table's default template (thesis, rules, risk limits, backtest, charts, when it
fails, what approving does). Every number goes into a Notion number or date property, never into
the text. A backtest is optional: with none, the page says "Not computed yet" and the number
properties stay empty. A backtest with numbers must name the prices it used and count costs.

It never sets Decision: that field is the person's, and the trading program trades a pot only
after they set it to Approved. A pitch with an account number in it is refused.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

POT_KEY = re.compile(r"^[A-Za-z]+-\d{3}$")
ACCOUNT = re.compile(r"\b[A-Z]{1,2}\d{6,}\b")
RULE_ROWS = ("What it trades", "Entry", "Exit", "Sizing", "Costs counted")
NOT_COMPUTED = "Not computed yet"


class PitchError(ValueError):
    pass


@dataclass(frozen=True)
class Limits:
    """The pot's limits as the run config has them, not as research would like them."""

    daily_loss_limit: float
    drawdown_stop_pct: float
    max_position: float


@dataclass(frozen=True)
class Backtest:
    """A backtest that really ran. ``data_used`` says on which prices; costs must be counted."""

    data_used: str
    start: date
    end: date
    costs_counted: bool
    return_pct: float
    benchmark_return_pct: float
    sharpe: float
    worst_drawdown_pct: float
    win_rate_pct: float
    trades: int


@dataclass(frozen=True)
class Pitch:
    properties: dict[str, str | int | float]
    content: str


def _table(rows: list[tuple[str, str]]) -> list[str]:
    return ["| | |", "|---|---|", *[f"| {key} | {value} |" for key, value in rows]]


def _backtest_section(backtest: Backtest | None, why_none: str) -> list[str]:
    if backtest is None:
        return [
            "## 4. Backtest",
            f"{NOT_COMPUTED}. {why_none.strip()}",
            "",
            "## 5. Charts",
            f"{NOT_COMPUTED}. They need a backtest on real prices.",
        ]
    if not backtest.data_used.strip():
        raise PitchError("a backtest with numbers must say which prices it used")
    if not backtest.costs_counted:
        raise PitchError("a backtest must count costs")
    return [
        "## 4. Backtest",
        *_table(
            [
                ("Prices used", backtest.data_used.strip()),
                ("Period", f"{backtest.start.isoformat()} to {backtest.end.isoformat()}"),
                ("Costs", "Included"),
                (
                    "Result",
                    "See Return %, S&P 500 return %, Sharpe, Worst drawdown %, Win rate % and "
                    "Trades above",
                ),
            ]
        ),
        "",
        "## 5. Charts",
        "Equity curve against holding the S&P 500, and drawdown: attach them below this line.",
    ]


def render_pitch(  # noqa: PLR0913 - one row has these parts
    *,
    pot_key: str,
    name: str,
    thesis: str,
    rules: dict[str, str],
    limits: Limits,
    when_it_fails: str,
    today: date,
    backtest: Backtest | None = None,
    no_backtest_reason: str = "No real-price backtest has been run for this pot.",
) -> Pitch:
    if not POT_KEY.match(pot_key):
        raise PitchError("pot key must look like Base-001")
    if not (thesis.strip() and when_it_fails.strip()):
        raise PitchError("a pitch needs a thesis and a way it fails")
    missing = [row for row in RULE_ROWS if not rules.get(row, "").strip()]
    if missing:
        raise PitchError(f"the rules need: {', '.join(missing)}")
    body = "\n".join(
        [
            "## 1. Thesis",
            thesis.strip(),
            "",
            "## 2. Rules",
            *_table([(row, rules[row].strip()) for row in RULE_ROWS]),
            "",
            "## 3. Risk limits",
            "The limits as the code has them (the numbers are in the properties above). Paper "
            "account only. The pot is blocked while Decision is not Approved.",
            "",
            *_backtest_section(backtest, no_backtest_reason),
            "",
            "## 6. When it fails",
            when_it_fails.strip(),
            "",
            "## 7. What approving does",
            "The pot trades on paper every market day within its limits, with no request per "
            "trade, until you set Retired or Rejected.",
        ]
    )
    if ACCOUNT.search(body) or ACCOUNT.search(name):
        raise PitchError("an account number must not go into Notion")
    properties: dict[str, str | int | float] = {
        "Name": name,
        "Pot key": pot_key,
        "date:Pitched:start": today.isoformat(),
        "date:Pitched:is_datetime": 0,
        "Daily loss limit": limits.daily_loss_limit,
        "Drawdown stop %": limits.drawdown_stop_pct,
        "Max position": limits.max_position,
    }
    if backtest is not None:
        properties |= {
            "Data used": backtest.data_used.strip(),
            "date:Backtest start:start": backtest.start.isoformat(),
            "date:Backtest start:is_datetime": 0,
            "date:Backtest end:start": backtest.end.isoformat(),
            "date:Backtest end:is_datetime": 0,
            "Return %": backtest.return_pct,
            "S&P 500 return %": backtest.benchmark_return_pct,
            "Sharpe": backtest.sharpe,
            "Worst drawdown %": backtest.worst_drawdown_pct,
            "Win rate %": backtest.win_rate_pct,
            "Trades": backtest.trades,
        }
    return Pitch(properties=properties, content=body)
