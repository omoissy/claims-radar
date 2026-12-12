"""Build the labeled event set from explicit, reproducible rules.

Every label cites a source. Rules (fixed before the first replay run):

* disaster  FEMA major-disaster (DR) declarations for hurricanes and tropical
            storms with Individual Assistance and >= 30 designated areas,
            incident beginning 2016-01-01 or later, outside the pandemic window.
* layoff    Washington ESD WARN notices with >= 1,500 affected workers and a
            layoff start outside the pandemic window (WA is the one state whose
            WARN database we read in phase 1), plus curated events.
* reporting_disruption  curated official notices of claims-system downtime.

Detection window: the claims weeks from the event start week through four weeks
after the event end (start for single-day events).
"""
from __future__ import annotations

import datetime as dt

import pandas as pd

from . import calendar as cal
from .config import LABELS_PATH, SAMPLE_DIR

WINDOW_AFTER_WEEKS = 4


def _window(start, end) -> tuple[dt.date, dt.date]:
    s = cal.week_ending(pd.Timestamp(start).date())
    e = cal.week_ending(pd.Timestamp(end if pd.notna(end) else start).date())
    return s, e + dt.timedelta(weeks=WINDOW_AFTER_WEEKS)


def build(sample=SAMPLE_DIR, curated_path=LABELS_PATH.parent / "curated_events.csv") -> pd.DataFrame:
    rows = []
    fema = pd.read_parquet(sample / "fema_declarations.parquet")
    d = fema[(fema["declaration_type"] == "DR") & fema["incident_type"].isin(["Hurricane", "Tropical Storm"])
             & (fema["individual_assistance"] == True) & (fema["designated_areas"] >= 30)  # noqa: E712
             & (fema["incident_begin"] >= "2016-01-01")]
    for r in d.itertuples():
        if cal.in_pandemic(r.incident_begin.date()):
            continue
        ws, we = _window(r.incident_begin, r.incident_begin)
        rows.append(dict(event_id=f"DR-{r.disaster_number}-{r.state}", state=r.state, event_type="disaster",
                         start_date=r.incident_begin.date(), end_date=r.incident_begin.date(),
                         window_start=ws, window_end=we, expected_tag="disaster",
                         source_url=r.source_url, source_note=f"FEMA {r.title.title()} (DR-{r.disaster_number}), "
                         f"declared {r.declaration_date.date()}, {r.designated_areas} designated areas",
                         label_rule="fema_hurricane_dr_ia_30plus"))
    warn = pd.read_parquet(sample / "warn_notices_wa.parquet")
    w = warn[(warn["workers"] >= 1500) & warn["layoff_start"].notna()]
    for r in w.itertuples():
        if cal.in_pandemic(r.layoff_start.date()) or r.layoff_start < pd.Timestamp("2016-01-01"):
            continue
        ws, we = _window(r.layoff_start, r.layoff_start)
        rows.append(dict(event_id=f"WARN-WA-{r.layoff_start:%Y%m%d}-{_slug(r.company)}", state="WA",
                         event_type="layoff", start_date=r.layoff_start.date(), end_date=r.layoff_start.date(),
                         window_start=ws, window_end=we, expected_tag="layoff", source_url=r.source_url,
                         source_note=f"WA WARN: {r.company}, {int(r.workers)} workers, layoff start "
                         f"{r.layoff_start.date()}, received {r.received.date()}",
                         label_rule="wa_warn_1500plus"))
    cur = pd.read_csv(curated_path, parse_dates=["start_date", "end_date"])
    for r in cur.itertuples():
        ws, we = _window(r.start_date, r.end_date)
        rows.append(dict(event_id=r.event_id, state=r.state, event_type=r.event_type,
                         start_date=r.start_date.date(), end_date=(r.end_date.date() if pd.notna(r.end_date) else None),
                         window_start=ws, window_end=we, expected_tag=r.expected_tag,
                         source_url=r.source_url, source_note=r.source_note, label_rule="curated"))
    out = pd.DataFrame(rows).sort_values(["start_date", "state"]).reset_index(drop=True)
    return out


def _slug(s: str) -> str:
    return "".join(ch for ch in s.lower() if ch.isalnum())[:16]


def write(path=LABELS_PATH) -> pd.DataFrame:
    df = build()
    df.to_csv(path, index=False)
    return df


def load(path=LABELS_PATH) -> pd.DataFrame:
    return pd.read_csv(path, parse_dates=["start_date", "end_date", "window_start", "window_end"])
