"""Claims-week calendar: week-ending Saturdays, moving holidays, seasonal keys.

UI claims weeks end on Saturday. Holidays that move between weeks (Thanksgiving,
Labor Day, Memorial Day) or between weekdays (Christmas, New Year, July 4)
shift filing volume. Comparing week 48 of one year with week 48 of another can
put Thanksgiving week against a normal week, so the seasonal baseline matches
weeks by their position relative to the holiday instead of by week number.
"""
from __future__ import annotations

import datetime as dt
from functools import lru_cache

PANDEMIC_START = dt.date(2020, 3, 14)   # first claims week with the COVID surge
PANDEMIC_END = dt.date(2021, 12, 25)    # last week excluded from baselines and scoring

# (holiday, offsets in weeks relative to the week containing it); a week can
# match more than one holiday, the first in this order wins.
HOLIDAY_WINDOWS = (
    ("christmas", (-1, 0, 1, 2)),     # +1 contains New Year's Day in most years
    ("thanksgiving", (-1, 0, 1, 2)),
    ("july4", (-1, 0, 1)),
    ("labor_day", (0, 1)),
    ("memorial_day", (0, 1)),
)


def week_ending(d: dt.date) -> dt.date:
    """Saturday that ends the claims week containing d."""
    return d + dt.timedelta(days=(5 - d.weekday()) % 7)


def nth_weekday(year: int, month: int, weekday: int, n: int) -> dt.date:
    d = dt.date(year, month, 1)
    d += dt.timedelta(days=(weekday - d.weekday()) % 7)
    return d + dt.timedelta(weeks=n - 1)


def last_weekday(year: int, month: int, weekday: int) -> dt.date:
    d = dt.date(year, month + 1, 1) - dt.timedelta(days=1) if month < 12 else dt.date(year, 12, 31)
    return d - dt.timedelta(days=(d.weekday() - weekday) % 7)


@lru_cache(maxsize=None)
def holidays(year: int) -> dict[str, dt.date]:
    return {
        "new_year": dt.date(year, 1, 1),
        "memorial_day": last_weekday(year, 5, 0),
        "july4": dt.date(year, 7, 4),
        "labor_day": nth_weekday(year, 9, 0, 1),
        "thanksgiving": nth_weekday(year, 11, 3, 4),
        "christmas": dt.date(year, 12, 25),
    }


def holidays_in_week(week_end: dt.date) -> list[str]:
    start = week_end - dt.timedelta(days=6)
    out = []
    for y in {start.year, week_end.year}:
        for name, day in holidays(y).items():
            if start <= day <= week_end:
                out.append(name)
    return sorted(out)


def seasonal_key(week_end: dt.date) -> str:
    """Key used to match comparable weeks across years."""
    for name, offsets in HOLIDAY_WINDOWS:
        for year in (week_end.year - 1, week_end.year, week_end.year + 1):
            hol_week = week_ending(holidays(year)[name])
            off = (week_end - hol_week).days // 7
            if (week_end - hol_week).days % 7 == 0 and off in offsets:
                return f"{name}{off:+d}"
    woy = min((week_end.timetuple().tm_yday - 1) // 7 + 1, 52)
    return f"w{woy:02d}"


def in_pandemic(week_end: dt.date) -> bool:
    return PANDEMIC_START <= week_end <= PANDEMIC_END


def is_holiday_control_week(week_end: dt.date) -> bool:
    """Thanksgiving week and the week after: classic false-alarm weeks."""
    k = seasonal_key(week_end)
    return k in ("thanksgiving+0", "thanksgiving+1")


def is_any_holiday_week(week_end: dt.date) -> bool:
    k = seasonal_key(week_end)
    return k.endswith(("+0", "+1")) and not k.startswith("w")
