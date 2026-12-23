"""The US market calendar: holidays, early closes and the pots' stop time."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from nautilus_trading.pipeline import pots_run
from nautilus_trading.pipeline.milestone_run import us_stock_open
from nautilus_trading.pipeline.us_market import close_time, seconds_to


def ny(y: int, m: int, d: int, hh: int, mm: int) -> datetime:
    from zoneinfo import ZoneInfo  # noqa: PLC0415

    return datetime(y, m, d, hh, mm, tzinfo=ZoneInfo("America/New_York")).astimezone(UTC)


def test_christmas_day_is_closed() -> None:
    assert close_time(ny(2026, 12, 25, 11, 0).date()) is None
    assert not us_stock_open(ny(2026, 12, 25, 11, 0))


def test_a_weekend_is_closed() -> None:
    assert not us_stock_open(ny(2026, 12, 26, 11, 0))


def test_christmas_eve_closes_at_one() -> None:
    assert us_stock_open(ny(2026, 12, 24, 12, 59))
    assert not us_stock_open(ny(2026, 12, 24, 13, 0))
    assert not us_stock_open(ny(2026, 12, 24, 9, 29))


def test_a_normal_day_runs_to_four() -> None:
    assert us_stock_open(ny(2026, 12, 23, 15, 59))
    assert not us_stock_open(ny(2026, 12, 23, 16, 0))


@pytest.mark.parametrize(
    ("when", "seconds"),
    [
        (ny(2026, 12, 24, 9, 30), 3 * 3600 + 20 * 60),  # stops 12:50 on the early close
        (ny(2026, 12, 23, 9, 30), 6 * 3600 + 20 * 60),  # stops 15:50 on a normal day
        (ny(2026, 12, 24, 12, 55), 0.0),
        (ny(2026, 12, 25, 10, 0), 0.0),
    ],
)
def test_the_pots_stop_ten_minutes_before_the_close(when: datetime, seconds: float) -> None:
    assert pots_run.seconds_until_stop(when) == pytest.approx(seconds)
    assert seconds_to(when, 10) == pytest.approx(seconds)
