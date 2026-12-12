"""Refresh live data into data/sample/, and load data/sample/ into DuckDB.

refresh (network): DOL release archive PDFs -> release vintages + state comments;
                   ETA 539 CSV snapshot; OpenFEMA declarations; WA WARN database.
load (offline):    data/sample/*.parquet + curated CSVs -> DuckDB warehouse.
"""
from __future__ import annotations

import datetime as dt
import hashlib
from collections import Counter
from pathlib import Path

import pandas as pd

from . import archive
from .config import ROOT, SAMPLE_DIR, WAREHOUSE

RAW = ROOT / "data" / "raw"
FIRST_ARCHIVE_YEAR = 2014


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def releases_to_frames(pdf_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    from .ingest import dol_releases as dr

    rows, comments = [], []
    for p in sorted(pdf_dir.glob("*.pdf")):
        rd = dt.date.fromisoformat(p.stem)
        url, sha = dr.archive_url(rd), _sha(p)
        text = dr.pdf_to_text(p)
        for r in dr.parse_release_text(text, rd, url):
            d = r.__dict__.copy()
            d["source_sha256"] = sha
            rows.append(d)
        comments.extend(dr.parse_release_comments(text, rd, url))
    vint = pd.DataFrame(rows)
    vint = add_missing_rows(vint)
    com = pd.DataFrame(comments)
    return vint, com


def add_missing_rows(vint: pd.DataFrame) -> pd.DataFrame:
    """A state absent from a release's advance table gets explicit 'missing' rows."""
    adv = vint[vint["source_table"] == "advance_state_claims"]
    if adv.empty:
        return vint
    counts = Counter(adv.drop_duplicates(["release_date", "state"])["state"])
    n_rel = adv["release_date"].nunique()
    expected = {s for s, c in counts.items() if c >= 0.9 * n_rel}
    extra = []
    for (rd, metric), g in adv.groupby(["release_date", "metric"]):
        week = g["week_ending"].mode().iloc[0]
        url = g["source_url"].iloc[0]
        sha = g["source_sha256"].iloc[0] if "source_sha256" in g else None
        for st in sorted(expected - set(g["state"])):
            extra.append(dict(release_date=rd, state=st, week_ending=week, metric=metric,
                              status="missing", value=None, source_url=url,
                              source_table="advance_state_claims", estimate_note=None,
                              event_note=None, source_sha256=sha))
    if extra:
        vint = pd.concat([vint, pd.DataFrame(extra)], ignore_index=True)
    return vint


def refresh(years: range | None = None, out: Path = SAMPLE_DIR) -> dict:
    """Pull live data. Needs network and pdftotext (poppler-utils)."""
    from .ingest import dol_539, dol_releases, fema, warn_wa

    years = years or range(FIRST_ARCHIVE_YEAR, dt.date.today().year + 1)
    pdf_dir = RAW / "releases"
    for y in years:
        got = dol_releases.download_year(y, pdf_dir)
        print(f"releases {y}: {len(got)}")
    vint, com = releases_to_frames(pdf_dir)
    out.mkdir(parents=True, exist_ok=True)
    for c in ("release_date", "week_ending"):
        vint[c] = pd.to_datetime(vint[c])
    vint["value"] = vint["value"].astype("Int64")
    vint.to_parquet(out / "release_vintages.parquet", index=False)
    com.to_parquet(out / "state_comments.parquet", index=False)
    snap = dol_539.download()
    snap.to_parquet(out / "eta539_snapshot.parquet", index=False)
    fema.fetch_declarations("2010-01-01").to_parquet(out / "fema_declarations.parquet", index=False)
    warn_wa.fetch_all().to_parquet(out / "warn_notices_wa.parquet", index=False)
    summary = {"releases": int(vint["release_date"].nunique()), "vintage_rows": len(vint),
               "comments": len(com), "eta539_rows": len(snap)}
    print(summary)
    return summary


def load_warehouse(sample: Path = SAMPLE_DIR, path: Path | str = WAREHOUSE):
    """Build the DuckDB warehouse from committed files (no network)."""
    if path != ":memory:" and Path(path).exists():
        Path(path).unlink()
    con = archive.connect(path)
    vint = pd.read_parquet(sample / "release_vintages.parquet")
    archive.append_vintages(con, vint)
    for name in ("state_comments", "eta539_snapshot", "fema_declarations", "warn_notices_wa"):
        df = pd.read_parquet(sample / f"{name}.parquet")
        con.register("tmp", df)
        con.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM tmp")
        con.unregister("tmp")
    notices = pd.read_csv(sample / "official_notices.csv",
                          parse_dates=["start_date", "end_date", "published_date"])
    con.register("tmp", notices)
    con.execute("CREATE OR REPLACE TABLE official_notices AS SELECT * FROM tmp")
    con.unregister("tmp")
    return con
