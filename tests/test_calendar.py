import datetime as dt

from claims_radar import calendar as cal


def test_week_ending_is_saturday():
    assert cal.week_ending(dt.date(2026, 12, 9)) == dt.date(2026, 12, 12)
    assert cal.week_ending(dt.date(2026, 12, 12)) == dt.date(2026, 12, 12)


def test_thanksgiving_dates():
    assert cal.holidays(2026)["thanksgiving"] == dt.date(2026, 11, 26)
    assert cal.holidays(2025)["thanksgiving"] == dt.date(2025, 11, 27)
    assert cal.holidays(2024)["labor_day"] == dt.date(2024, 9, 2)
    assert cal.holidays(2024)["memorial_day"] == dt.date(2024, 5, 27)


def test_thanksgiving_weeks_share_a_key_across_years():
    # Thanksgiving week ends Nov 28, 2026 and Nov 29, 2025; Nov 30, 2024 -> same key
    keys = {cal.seasonal_key(d) for d in (dt.date(2026, 11, 28), dt.date(2025, 11, 29), dt.date(2024, 11, 30))}
    assert keys == {"thanksgiving+0"}
    # a plain week-number match would compare Thanksgiving week with a normal week
    assert cal.seasonal_key(dt.date(2026, 11, 21)) == "thanksgiving-1"


def test_holidays_in_week_and_controls():
    assert cal.holidays_in_week(dt.date(2026, 11, 28)) == ["thanksgiving"]
    assert cal.is_holiday_control_week(dt.date(2026, 12, 5))      # week after Thanksgiving
    assert not cal.is_holiday_control_week(dt.date(2026, 10, 10))


def test_pandemic_window():
    assert cal.in_pandemic(dt.date(2020, 4, 4))
    assert not cal.in_pandemic(dt.date(2022, 1, 8))
