import datetime as dt

import pandas as pd
import pytest

from claims_radar import archive


def rows(release, week, value, status="advance", table="advance_state_claims"):
    return pd.DataFrame([dict(release_date=pd.Timestamp(release), state="MD", week_ending=pd.Timestamp(week),
                              metric="initial_claims", status=status, value=value,
                              source_url="https://oui.doleta.gov/press/x.pdf", source_table=table)])


def test_append_is_idempotent_and_refuses_changes():
    con = archive.connect()
    assert archive.append_vintages(con, rows("2026-12-10", "2026-12-05", 2232)) == 1
    assert archive.append_vintages(con, rows("2026-12-10", "2026-12-05", 2232)) == 0
    with pytest.raises(archive.VintageConflict):
        archive.append_vintages(con, rows("2026-12-10", "2026-12-05", 2300))


def test_missing_is_null_not_zero():
    con = archive.connect()
    archive.append_vintages(con, rows("2026-12-10", "2026-12-05", None, status="missing"))
    v = con.execute("SELECT value, status FROM release_vintages").fetchall()
    assert v == [(None, "missing")]
    with pytest.raises(ValueError):
        archive.append_vintages(con, rows("2026-12-17", "2026-12-12", 0, status="missing"))
    with pytest.raises(ValueError):
        archive.append_vintages(con, rows("2026-12-17", "2026-12-12", None, status="advance"))


def test_as_of_never_sees_later_releases():
    con = archive.connect()
    archive.append_vintages(con, rows("2026-12-10", "2026-12-05", 2232))
    archive.append_vintages(con, rows("2026-12-17", "2026-12-05", 2250, status="revised",
                                      table="advance_state_claims_prior"))
    before = archive.as_of(con, dt.date(2026, 12, 16))
    after = archive.as_of(con, dt.date(2026, 12, 17))
    assert before["value"].tolist() == [2232] and before["status"].tolist() == ["advance"]
    assert after["value"].tolist() == [2250] and after["status"].tolist() == ["revised"]


def test_unknown_status_rejected():
    con = archive.connect()
    with pytest.raises(ValueError):
        archive.append_vintages(con, rows("2026-12-10", "2026-12-05", 1, status="final"))
