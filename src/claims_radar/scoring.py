"""Point-in-time scoring of every state for every weekly release.

For a release published on date R covering claims week W:

* x       = the advance (or estimated) initial-claims value for W, from R.
* history = first-revised values for weeks before W. Each was published in the
            release one week after its advance figure, so all are known at R.
            Weeks before the release archive begins (March 2014) fall back to
            the ETA 539 file and are flagged; see docs/methodology.md.

Three detectors are computed side by side:

* wow     naive week-over-week rule: |x / revised(W-1) - 1| >= 30% and >= 100 claims.
          (This compares an advance figure with a revised one, which DOL warns
          against; it is included because it is what a quick read of the table does.)
* zscore  plain z-score against the mean and SD of the last 52 revised weeks.
* radar   robust seasonal-ratio baseline: recent level (13-week median) times the
          median seasonal ratio for the same holiday-aligned week in up to five
          prior non-pandemic years, times the state's typical advance/revised
          ratio; residual scale from the MAD of log ratios with a floor and a
          count-noise term. An alert needs |z| >= 3.5 AND >= 250 excess claims
          AND >= 15 excess claims per 100k covered workers.
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import calendar as cal
from .geo import STATE_DIVISION

BASE_WEEK = dt.date(2008, 1, 5)   # a Saturday; week index 0


def widx(d) -> int:
    d = pd.Timestamp(d).date()
    return (d - BASE_WEEK).days // 7


def wdate(i: int) -> dt.date:
    return BASE_WEEK + dt.timedelta(weeks=int(i))


@dataclass
class StateSeries:
    rev: np.ndarray        # first-revised values (NaN = not available)
    rev_src: np.ndarray    # 1 = release archive, 2 = ETA 539 fallback, 0 = none
    adv: np.ndarray        # advance/estimated values (NaN = missing)
    adv_status: np.ndarray  # object array: advance / estimated / missing / ''
    ce: np.ndarray         # covered employment


class Panel:
    """Week-indexed arrays per state, built once from the vintage table."""

    def __init__(self, vint: pd.DataFrame, eta539: pd.DataFrame, metric: str = "initial_claims"):
        self.metric = metric
        v = vint[vint["metric"] == metric].copy()
        v["i"] = [widx(d) for d in v["week_ending"]]
        self.n = max(widx(pd.Timestamp.today()), int(v["i"].max())) + 60
        self.states = sorted(set(v["state"]))
        self.series: dict[str, StateSeries] = {}
        e = eta539.copy()
        e["i"] = [widx(d) for d in e["week_ending"]]
        col = "initial_claims" if metric == "initial_claims" else "continued_claims"
        first_rev_i = int(v.loc[v["status"] == "revised", "i"].min())
        for st in self.states:
            rev = np.full(self.n, np.nan)
            src = np.zeros(self.n, dtype=np.int8)
            adv = np.full(self.n, np.nan)
            ast = np.full(self.n, "", dtype=object)
            ce = np.full(self.n, np.nan)
            es = e[e["state"] == st]
            # ETA 539 fallback only for weeks before the archive starts.
            pre = es[es["i"] < first_rev_i]
            rev[pre["i"].to_numpy()] = pre[col].to_numpy(dtype=float)
            src[pre["i"].to_numpy()] = 2
            ce[es["i"].to_numpy()] = es["covered_employment"].to_numpy(dtype=float)
            sv = v[v["state"] == st]
            r = sv[sv["status"] == "revised"].sort_values("release_date").drop_duplicates("i")
            rev[r["i"].to_numpy()] = r["value"].to_numpy(dtype=float)
            src[r["i"].to_numpy()] = 1
            a = sv[(sv["source_table"] == "advance_state_claims")].sort_values("release_date")
            a = a.drop_duplicates("i", keep="first")
            adv[a["i"].to_numpy()] = a["value"].astype("Float64").to_numpy(dtype=float, na_value=np.nan)
            ast[a["i"].to_numpy()] = a["status"].to_numpy()
            # forward-fill covered employment (quarterly series) without lookahead
            ce = pd.Series(ce).ffill().to_numpy()
            self.series[st] = StateSeries(rev, src, adv, ast, ce)
        self.pandemic = np.array([cal.in_pandemic(wdate(i)) for i in range(self.n)])
        self.keys = np.array([cal.seasonal_key(wdate(i)) for i in range(self.n)], dtype=object)
        self._levels: dict[str, np.ndarray] = {}

    def clean_rev(self, st: str) -> np.ndarray:
        r = self.series[st].rev.copy()
        r[self.pandemic] = np.nan
        return r

    def level(self, st: str, weeks: int, min_weeks: int) -> np.ndarray:
        """level[i] = median of clean revised values in weeks i-weeks .. i-1."""
        key = f"{st}:{weeks}:{min_weeks}"
        if key not in self._levels:
            r = pd.Series(self.clean_rev(st))
            lv = r.shift(1).rolling(weeks, min_periods=min_weeks).median().to_numpy()
            self._levels[key] = lv
        return self._levels[key]


def robust_seasonal(panel: Panel, st: str, i: int, x: float, cfg: dict, adv_series=None):
    """Return dict(expected, z, scale, n_years, level, ratio, adv_rev) or None."""
    c = cfg["robust_seasonal"]
    lv = panel.level(st, c["level_weeks"], c["min_level_weeks"])
    rev = panel.clean_rev(st)
    if i >= len(lv) or not np.isfinite(lv[i]) or lv[i] <= 0 or not np.isfinite(x):
        return None
    key = panel.keys[i]
    ratios = []
    for k in range(1, c["max_lookback_years"] + 1):
        base = i - 52 * k
        best = None
        for off in (0, 1, -1, 2, -2):
            j = base + off
            if 0 <= j < len(rev) and panel.keys[j] == key:
                best = j
                break
        if best is None:
            best = base
        j = best
        if j < 0 or panel.pandemic[j] or not np.isfinite(rev[j]) or not np.isfinite(lv[j]) or lv[j] <= 0:
            continue
        ratios.append(rev[j] / lv[j])
        if len(ratios) >= c["years_back"]:
            break
    if len(ratios) < c["min_years"]:
        return None
    lr = np.log(np.array(ratios))
    med = float(np.median(lr))
    mad = 1.4826 * float(np.median(np.abs(lr - med)))
    # advance vs revised: the two are reported on different bases (state liable
    # vs state of residence); estimate the state's typical ratio from history.
    adv = adv_series if adv_series is not None else panel.series[st].adv
    lo = max(0, i - c["adv_rev_weeks"])
    a_ok = [(adv[j] / rev[j]) for j in range(lo, i)
            if np.isfinite(adv[j]) and np.isfinite(rev[j]) and rev[j] > 0 and adv[j] > 0]
    a = float(np.clip(np.median(a_ok), *c["adv_rev_clip"])) if len(a_ok) >= 8 else 1.0
    expected = float(lv[i] * math.exp(med) * a)
    scale = math.sqrt(max(mad, c["log_scale_floor"]) ** 2 + 1.0 / max(expected, 1.0))
    z = (math.log(max(x, 0.5)) - math.log(expected)) / scale
    return dict(expected=expected, z=z, scale=scale, n_years=len(ratios), level=float(lv[i]),
                ratio=math.exp(med), adv_rev=a)


def zscore_rule(panel: Panel, st: str, i: int, x: float, cfg: dict):
    c = cfg["baseline_zscore"]
    rev = panel.clean_rev(st)[max(0, i - c["weeks"]):i]
    rev = rev[np.isfinite(rev)]
    if len(rev) < c["min_weeks"] or not np.isfinite(x):
        return None
    sd = float(np.std(rev, ddof=1))
    if sd <= 0:
        return None
    return (x - float(np.mean(rev))) / sd


def score_release(panel: Panel, cw_panel: Panel | None, release_date, cfg: dict) -> list[dict]:
    """Score every state for one release; uses nothing published after it."""
    out = []
    ca, cw_cfg = cfg["alert"], cfg["baseline_wow"]
    for st in panel.states:
        s = panel.series[st]
        # the advance week for this release: rows were indexed by week; find W
        # as the week whose advance figure this release published.
        i = release_week_index(release_date)
        status = s.adv_status[i] or "missing"
        x = s.adv[i]
        row = dict(release_date=pd.Timestamp(release_date), state=st, week_ending=pd.Timestamp(wdate(i)),
                   value=None if not np.isfinite(x) else float(x), status=status,
                   seasonal_key=panel.keys[i], holidays=",".join(cal.holidays_in_week(wdate(i))))
        prev_rev = s.rev[i - 1]
        prev_adv = s.adv[i - 1]
        row["prev_revised"] = float(prev_rev) if np.isfinite(prev_rev) else None
        row["prev_advance"] = float(prev_adv) if np.isfinite(prev_adv) else None
        # naive week-over-week
        wow = None
        if np.isfinite(x) and np.isfinite(prev_rev) and prev_rev > 0:
            pct = x / prev_rev - 1
            row["wow_pct"] = pct
            if abs(pct) >= cw_cfg["pct"] and abs(x - prev_rev) >= cw_cfg["min_change"]:
                wow = "up" if pct > 0 else "down"
        row["wow_alert"] = wow
        zs = zscore_rule(panel, st, i, x, cfg)
        row["zscore"] = zs
        row["zscore_alert"] = None if zs is None or abs(zs) < cfg["baseline_zscore"]["z"] else ("up" if zs > 0 else "down")
        rs = robust_seasonal(panel, st, i, x, cfg)
        radar = None
        if rs:
            row.update({f"rs_{k}": v for k, v in rs.items()})
            excess = x - rs["expected"]
            ce = s.ce[max(0, i - 13)]
            per100k = excess / ce * 1e5 if np.isfinite(ce) and ce > 0 else None
            row["excess"] = excess
            row["excess_per_100k"] = per100k
            row["covered_employment"] = float(ce) if np.isfinite(ce) else None
            big = abs(rs["z"]) >= ca["z"] and abs(excess) >= ca["min_excess_claims"] and \
                per100k is not None and abs(per100k) >= ca["min_excess_per_100k"]
            if big:
                radar = "up" if excess > 0 else "down"
                az = abs(rs["z"])
                row["severity"] = ("Critical" if az >= ca["critical_z"] or abs(per100k) >= ca["critical_per_100k"]
                                   else "Warning" if az >= ca["warning_z"] else "Watch")
        row["radar_alert"] = radar
        row["rev_source"] = int(s.rev_src[i - 1])
        # advance -> revised revision for the previous week (both known at R)
        dq = []
        if status == "missing":
            dq.append("missing")
        if status == "estimated":
            dq.append("estimated")
        if np.isfinite(prev_adv) and np.isfinite(prev_rev) and prev_adv > 0:
            rp = prev_rev / prev_adv - 1
            row["prev_revision_pct"] = rp
            dqc = cfg["data_quality"]
            if abs(rp) >= dqc["revision_pct"] and abs(prev_rev - prev_adv) >= dqc["revision_min_claims"]:
                dq.append("large_revision")
        if np.isfinite(x) and np.isfinite(prev_rev) and x == prev_rev and x >= 50:
            dq.append("repeat_of_prior_week")
        # continued claims (advance for W-1) with the same robust method
        if cw_panel is not None and st in cw_panel.series:
            cs = cw_panel.series[st]
            cx = cs.adv[i - 1]
            crs = robust_seasonal(cw_panel, st, i - 1, cx, cfg) if np.isfinite(cx) else None
            row["cw_value"] = float(cx) if np.isfinite(cx) else None
            row["cw_z"] = crs["z"] if crs else None
            if np.isfinite(cx) and np.isfinite(cs.rev[i - 2]) and cx == cs.rev[i - 2] and cx >= 50:
                dq.append("cw_repeat_of_prior_week")
        row["dq_flags"] = ",".join(dq)
        row["division"] = STATE_DIVISION.get(st)
        out.append(row)
    return out


_RELEASE_WEEK: dict = {}


def set_release_weeks(vint: pd.DataFrame) -> None:
    adv = vint[(vint["source_table"] == "advance_state_claims") & (vint["metric"] == "initial_claims")]
    m = adv.groupby("release_date")["week_ending"].agg(lambda s: s.mode().iloc[0])
    _RELEASE_WEEK.clear()
    for rd, w in m.items():
        _RELEASE_WEEK[pd.Timestamp(rd).date()] = widx(w)


def release_week_index(release_date) -> int:
    return _RELEASE_WEEK[pd.Timestamp(release_date).date()]


def add_cross_state_features(df: pd.DataFrame) -> pd.DataFrame:
    """Division residual, drop-then-rebound, spike without continued-claims follow-through."""
    df = df.sort_values(["state", "release_date"]).copy()
    z = df["rs_z"] if "rs_z" in df else pd.Series(np.nan, index=df.index)
    df["rs_z"] = z
    meds = []
    for (rd, div), g in df.groupby(["release_date", "division"], dropna=False):
        for idx in g.index:
            others = g.loc[g.index != idx, "rs_z"].dropna()
            meds.append((idx, float(others.median()) if len(others) and div is not None else np.nan))
    md = pd.Series(dict(meds))
    df["division_median_z"] = md
    df["division_residual_z"] = df["rs_z"] - df["division_median_z"]
    g = df.groupby("state")
    prev_alert = g["radar_alert"].shift(1)
    prev2_alert = g["radar_alert"].shift(2)
    df["drop_rebound"] = (df["radar_alert"] == "up") & ((prev_alert == "down") | (prev2_alert == "down"))
    df["ic_cw_divergence"] = df["rs_z"] - df.get("cw_z")
    # spike two weeks ago whose continued claims did not rise
    df["spike_no_cw_followthrough"] = (prev_alert.eq("up")) & (df["cw_z"].fillna(0) < 1.0)
    return df
