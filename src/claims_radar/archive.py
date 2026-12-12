"""Append-only vintage store in DuckDB.

Rule 1: a published value is never overwritten. Re-ingesting the same release
is a no-op; a *different* value for the same key raises VintageConflict.
Rule 2: a missing value stays NULL with status 'missing'. It is never 0.
Rule 3: point-in-time queries only see rows with release_date <= as_of.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import duckdb
import pandas as pd

KEY = ["release_date", "state", "week_ending", "metric", "source_table"]
STATUSES = ("advance", "revised", "estimated", "missing")

SCHEMA = """
CREATE TABLE IF NOT EXISTS release_vintages (
    release_date DATE NOT NULL,      -- publication (as-of) date of the DOL release
    state VARCHAR NOT NULL,
    week_ending DATE NOT NULL,       -- claims week the value refers to
    metric VARCHAR NOT NULL,         -- initial_claims | continued_claims
    status VARCHAR NOT NULL,         -- advance | revised | estimated | missing
    value BIGINT,                    -- NULL when missing; never coerced to 0
    estimate_note VARCHAR,
    event_note VARCHAR,
    source_url VARCHAR NOT NULL,
    source_table VARCHAR NOT NULL,
    source_sha256 VARCHAR,
    PRIMARY KEY (release_date, state, week_ending, metric, source_table),
    CHECK (status IN ('advance', 'revised', 'estimated', 'missing')),
    CHECK ((status = 'missing') = (value IS NULL))
);
"""


class VintageConflict(RuntimeError):
    pass


def connect(path: Path | str = ":memory:") -> duckdb.DuckDBPyConnection:
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path))
    con.execute(SCHEMA)
    return con


def append_vintages(con: duckdb.DuckDBPyConnection, rows: pd.DataFrame) -> int:
    """Insert new vintage rows; refuse to change any already-published value."""
    if rows.empty:
        return 0
    df = rows.copy()
    bad = set(df["status"]) - set(STATUSES)
    if bad:
        raise ValueError(f"unknown status values: {bad}")
    if (df["status"].eq("missing") != df["value"].isna()).any():
        raise ValueError("value must be NULL exactly when status == 'missing'")
    for c in ("estimate_note", "event_note", "source_sha256"):
        if c not in df:
            df[c] = None
    df = df.drop_duplicates(KEY)
    con.register("incoming", df)
    clash = con.execute("""
        SELECT i.release_date, i.state, i.week_ending, i.metric, v.value AS stored, i.value AS new
        FROM incoming i JOIN release_vintages v USING (release_date, state, week_ending, metric, source_table)
        WHERE v.value IS DISTINCT FROM i.value OR v.status <> i.status
    """).df()
    if len(clash):
        con.unregister("incoming")
        raise VintageConflict(f"{len(clash)} published values would change, e.g. {clash.iloc[0].to_dict()}")
    n_before = con.execute("SELECT count(*) FROM release_vintages").fetchall()[0][0]
    con.execute("""
        INSERT INTO release_vintages
        SELECT i.release_date, i.state, i.week_ending, i.metric, i.status, i.value,
               i.estimate_note, i.event_note, i.source_url, i.source_table, i.source_sha256
        FROM incoming i ANTI JOIN release_vintages v
          USING (release_date, state, week_ending, metric, source_table)
    """)
    con.unregister("incoming")
    return con.execute("SELECT count(*) FROM release_vintages").fetchall()[0][0] - n_before


def as_of(con: duckdb.DuckDBPyConnection, when: dt.date, metric: str = "initial_claims",
          state: str | None = None) -> pd.DataFrame:
    """Everything an analyst could have seen on 'when': latest vintage per week."""
    q = """
        SELECT * EXCLUDE (rn) FROM (
          SELECT *, row_number() OVER (PARTITION BY state, week_ending, metric
                                       ORDER BY release_date DESC,
                                                CASE status WHEN 'revised' THEN 0 ELSE 1 END) AS rn
          FROM release_vintages
          WHERE release_date <= ? AND metric = ? AND (? IS NULL OR state = ?)
        ) WHERE rn = 1 ORDER BY state, week_ending
    """
    return con.execute(q, [when, metric, state, state]).df()
