"""Checks on the committed sample data and labels."""
import pandas as pd

from claims_radar import labels
from claims_radar.config import SAMPLE_DIR


def test_labels_cite_sources():
    lab = labels.load()
    assert len(lab) >= 20
    assert lab["source_url"].str.startswith("https://").all()
    assert set(lab["event_type"]) <= {"disaster", "layoff", "reporting_disruption"}
    assert (lab["window_end"] >= lab["window_start"]).all()


def test_maryland_dec_10_release_value():
    v = pd.read_parquet(SAMPLE_DIR / "release_vintages.parquet")
    r = v[(v.state == "MD") & (v.release_date == "2026-12-10") & (v.metric == "initial_claims")
          & (v.status == "advance")]
    assert r["value"].tolist() == [2232]
    assert str(r["week_ending"].iloc[0].date()) == "2026-12-05"


def test_missing_rows_are_null():
    v = pd.read_parquet(SAMPLE_DIR / "release_vintages.parquet")
    assert v.loc[v.status == "missing", "value"].isna().all()
    assert v.loc[v.status != "missing", "value"].notna().all()


def test_revised_values_published_after_their_week():
    v = pd.read_parquet(SAMPLE_DIR / "release_vintages.parquet")
    assert (v["release_date"] > v["week_ending"]).all()
