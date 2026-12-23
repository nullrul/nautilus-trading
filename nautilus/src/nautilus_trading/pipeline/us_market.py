"""US stock market days: full holidays and 13:00 early closes (NYSE), for 2026 and 2027.

The list is typed in by hand from the exchange's published calendar and must be checked each
December for the next year. A day that is missing here is treated as a normal day, and the
fresh-bar rule of the milestone is the second guard.
"""

from __future__ import annotations

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

NEW_YORK = ZoneInfo("America/New_York")
OPEN = time(9, 30)
CLOSE = time(16, 0)
EARLY_CLOSE = time(13, 0)

HOLIDAYS = frozenset(
    {
        date(2026, 1, 1), date(2026, 1, 19), date(2026, 2, 16), date(2026, 4, 3),
        date(2026, 5, 25), date(2026, 6, 19), date(2026, 7, 3), date(2026, 9, 7),
        date(2026, 11, 26), date(2026, 12, 25),
        date(2027, 1, 1), date(2027, 1, 18), date(2027, 2, 15), date(2027, 3, 26),
        date(2027, 5, 31), date(2027, 6, 18), date(2027, 7, 5), date(2027, 9, 6),
        date(2027, 11, 25), date(2027, 12, 24),
    }
)  # fmt: skip
EARLY_CLOSES = frozenset({date(2026, 11, 27), date(2026, 12, 24), date(2027, 11, 26)})


def close_time(day: date) -> time | None:
    """The closing time that day in New York, or None when the market is closed all day."""
    if day.weekday() >= 5 or day in HOLIDAYS:
        return None
    return EARLY_CLOSE if day in EARLY_CLOSES else CLOSE


def session_open(now: datetime) -> bool:
    local = now.astimezone(NEW_YORK)
    close = close_time(local.date())
    return close is not None and OPEN <= local.time() < close


def seconds_to(now: datetime, minutes_before_close: int) -> float:
    """Seconds from now until that many minutes before today's close (0 when none or past)."""
    local = now.astimezone(NEW_YORK)
    close = close_time(local.date())
    if close is None:
        return 0.0
    end = datetime.combine(local.date(), close, tzinfo=NEW_YORK)
    return max(0.0, (end - local).total_seconds() - minutes_before_close * 60)
