import datetime as dt

import numpy as np
import pandas as pd
import pytest

from claims_radar.config import load
from claims_radar.scoring import Panel, robust_seasonal, score_release, set_release_weeks, widx

CFG = load()


def synth(state="ZZ", start="2010-01-02", end="2019-12-28", base=2000.0, ce=1_000_000, seed=0,
          spike=None):
    rng = np.random.default_rng(seed)
    weeks = pd.date_range(start, end, freq="W-SAT")
    true = {}
    for w in weeks:
        season = 1.0 + 0.3 * np.cos(2 * np.pi * (w.day_of_year / 365.25))
        true[w] = base * season * (1 + rng.normal(0, 0.03))
    if spike:
        for w, mult in spike.items():
            true[pd.Timestamp(w)] *= mult
    v, e = [], []
    for w, x in true.items():
        adv_rd, rev_rd = w + pd.Timedelta(days=5), w + pd.Timedelta(days=12)
        common = dict(state=state, week_ending=w, metric="initial_claims", source_url="u", estimate_note=None,
                      event_note=None, source_sha256=None)
        v.append(dict(release_date=adv_rd, status="advance", value=round(x), source_table="advance_state_claims", **common))
        v.append(dict(release_date=rev_rd, status="revised", value=round(x), source_table="advance_state_claims_prior", **common))
        e.append(dict(state=state, week_ending=w, initial_claims=round(x), continued_claims=round(5 * x),
                      covered_employment=ce))
    vint = pd.DataFrame(v)
    vint["value"] = vint["value"].astype("Int64")
    # keep the archive starting in 2014, like the real one; earlier weeks come from ETA 539
    vint = vint[vint["week_ending"] >= "2014-01-04"].reset_index(drop=True)
    return vint, pd.DataFrame(e), true


def test_expected_tracks_seasonal_level():
    vint, eta, true = synth()
    p = Panel(vint, eta)
    i = widx("2019-02-02")
    rs = robust_seasonal(p, "ZZ", i, float(round(true[pd.Timestamp("2019-02-02")])), CFG)
    assert rs is not None and rs["n_years"] >= 3
    assert abs(rs["expected"] / true[pd.Timestamp("2019-02-02")] - 1) < 0.12
    assert abs(rs["z"]) < 3.5


def test_past_outlier_does_not_hide_a_new_spike():
    # a huge spike in the same week two years earlier must not widen the baseline
    vint, eta, true = synth(spike={"2017-03-04": 6.0})
    p = Panel(vint, eta)
    i = widx("2019-03-02")
    x = 1.8 * true[pd.Timestamp("2019-03-02")]
    rs = robust_seasonal(p, "ZZ", i, x, CFG)
    assert rs["z"] > 3.5


def test_score_is_point_in_time():
    vint, eta, _ = synth()
    rd = pd.Timestamp("2018-06-07")
    set_release_weeks(vint)
    a = score_release(Panel(vint[vint["release_date"] <= rd], eta), None, rd, CFG)
    set_release_weeks(vint)
    b = score_release(Panel(vint, eta), None, rd, CFG)  # later vintages present
    assert a[0]["rs_expected"] == pytest.approx(b[0]["rs_expected"])
    assert a[0]["value"] == b[0]["value"]


def test_small_state_needs_meaningful_excess():
    # a 60% jump in a tiny state is large in z but small in claims -> no alert
    vint, eta, true = synth(base=150.0, ce=250_000, spike={"2019-05-04": 1.6})
    set_release_weeks(vint)
    p = Panel(vint, eta)
    r = score_release(p, None, pd.Timestamp("2019-05-09"), CFG)[0]
    assert r["excess"] < CFG["alert"]["min_excess_claims"]
    assert r["radar_alert"] is None


def test_drop_is_flagged_as_down():
    vint, eta, _ = synth(base=8000.0, ce=3_000_000, spike={"2019-05-04": 0.35})
    set_release_weeks(vint)
    r = score_release(Panel(vint, eta), None, pd.Timestamp("2019-05-09"), CFG)[0]
    assert r["radar_alert"] == "down"


def test_missing_value_is_not_scored_as_zero():
    vint, eta, _ = synth(base=8000.0)
    m = (vint["week_ending"] == "2019-05-04") & (vint["status"] == "advance")
    vint.loc[m, "status"] = "missing"
    vint.loc[m, "value"] = pd.NA
    set_release_weeks(vint)
    r = score_release(Panel(vint, eta), None, pd.Timestamp("2019-05-09"), CFG)[0]
    assert r["value"] is None and r["status"] == "missing"
    assert "missing" in r["dq_flags"]
    assert r["radar_alert"] is None and r["wow_alert"] is None
