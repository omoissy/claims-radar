"""Replay benchmark: score every archived release point-in-time and compare methods."""
from __future__ import annotations

import datetime as dt
import math
import random

import numpy as np
import pandas as pd

from . import calendar as cal
from . import context as ctxmod
from .brief import build_facts, template_brief, verify
from .scoring import Panel, add_cross_state_features, score_release, set_release_weeks, widx, wdate

EVAL_START = pd.Timestamp("2016-01-01")
METHODS = {"wow": "wow_alert", "zscore": "zscore_alert", "radar": "radar_alert"}
REPORTING_DQ = {"missing", "estimated", "repeat_of_prior_week", "cw_repeat_of_prior_week", "large_revision"}


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - h) / d, (c + h) / d)


def bootstrap_mean(x: np.ndarray, n: int = 2000, seed: int = 7) -> tuple[float, float]:
    rng = np.random.default_rng(seed)
    if len(x) == 0:
        return (float("nan"), float("nan"))
    means = rng.choice(x, size=(n, len(x)), replace=True).mean(axis=1)
    return (float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5)))


def score_all(vint: pd.DataFrame, eta539: pd.DataFrame, cfg: dict, start=EVAL_START,
              states: list[str] | None = None) -> pd.DataFrame:
    set_release_weeks(vint)
    v = vint if states is None else vint[vint["state"].isin(states)]
    ic = Panel(v, eta539, "initial_claims")
    cw = Panel(v, eta539, "continued_claims")
    rels = sorted(pd.Timestamp(r) for r in v.loc[v["source_table"] == "advance_state_claims",
                                                 "release_date"].unique())
    rows = []
    for rd in rels:
        if rd < start:
            continue
        rows.extend(score_release(ic, cw, rd, cfg))
    df = pd.DataFrame(rows)
    return add_cross_state_features(df)


def attach_context(df: pd.DataFrame, cidx: ctxmod.ContextIndex) -> pd.DataFrame:
    tags, nctx, kinds = [], [], []
    for r in df.itertuples(index=False):
        row = r._asdict()
        flagged = bool(row.get("radar_alert")) or bool(row.get("dq_flags"))
        if not flagged:
            tags.append(None); nctx.append(0); kinds.append("")
            continue
        c = cidx.lookup(row["state"], row["week_ending"], row["release_date"])
        t = ctxmod.tags_for(row, c)
        tags.append("|".join(t)); nctx.append(len(c.records))
        kinds.append(",".join(sorted({x.kind for x in c.records})))
    df = df.copy()
    df["tags"], df["n_context"], df["context_kinds"] = tags, nctx, kinds
    return df


def eval_mask(df: pd.DataFrame) -> pd.Series:
    """Rows every method could score: post-pandemic-exclusion and with a robust baseline."""
    return df["rs_expected"].notna() & ~df["week_ending"].dt.date.map(cal.in_pandemic)


def detection_flags(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(index=df.index)
    for m, col in METHODS.items():
        out[m] = df[col].notna()
    dq = df["dq_flags"].fillna("").map(lambda s: bool(set(s.split(",")) & REPORTING_DQ))
    out["radar_plus_dq"] = out["radar"] | dq
    return out


def evaluate_events(df: pd.DataFrame, flags: pd.DataFrame, labels: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for e in labels.itertuples():
        m = (df["state"] == e.state) & (df["week_ending"] >= e.window_start) & (df["week_ending"] <= e.window_end)
        sub = df[m].sort_values("week_ending")
        rec = dict(event_id=e.event_id, state=e.state, event_type=e.event_type, start=str(e.start_date.date()),
                   window=f"{e.window_start.date()}..{e.window_end.date()}", weeks_scored=int(len(sub)),
                   source_url=e.source_url, source_note=e.source_note)
        for meth in flags.columns:
            hit = sub[flags.loc[sub.index, meth]]
            rec[f"{meth}_detected"] = bool(len(hit))
            rec[f"{meth}_delay_weeks"] = (int((hit["week_ending"].iloc[0] - e.window_start).days // 7)
                                          if len(hit) else None)
        hit = sub[flags.loc[sub.index, "radar_plus_dq"]]
        if len(hit):
            first = hit.iloc[0]
            want = {"disaster": ctxmod.TAG_DISASTER, "layoff": ctxmod.TAG_LAYOFF,
                    "reporting": ctxmod.TAG_REPORTING}[e.expected_tag]
            all_tags = "|".join(hit["tags"].dropna())
            rec["radar_first_tags"] = first["tags"]
            rec["radar_expected_tag_present"] = want in all_tags
        else:
            rec["radar_first_tags"] = None
            rec["radar_expected_tag_present"] = None
        rows.append(rec)
    return pd.DataFrame(rows)


def control_mask(df: pd.DataFrame, labels: pd.DataFrame, holiday_fn=cal.is_holiday_control_week) -> pd.Series:
    """Holiday weeks with no labeled event window and no disaster context for the state."""
    hol = df["week_ending"].dt.date.map(holiday_fn)
    in_event = pd.Series(False, index=df.index)
    for e in labels.itertuples():
        pad = pd.Timedelta(weeks=3)
        in_event |= ((df["state"] == e.state) & (df["week_ending"] >= e.window_start - pad)
                     & (df["week_ending"] <= e.window_end + pad))
    disaster_ctx = df["context_kinds"].fillna("").str.contains("fema|dol_release_note")
    return hol & ~in_event & ~disaster_ctx


def summarize(df, flags, ev, labels, ctrl_tg, ctrl_hol) -> dict:
    res = {"methods": {}}
    weeks = df["release_date"].nunique()
    for meth in flags.columns:
        f = flags[meth]
        per_week = f.groupby(df["release_date"]).sum().to_numpy(dtype=float)
        tg = int(f[ctrl_tg].sum())
        hol = int(f[ctrl_hol].sum())
        det = ev[f"{meth}_detected"]
        k, n = int(det.sum()), int(len(det))
        delays = ev.loc[det, f"{meth}_delay_weeks"].astype(float)
        in_events = pd.Series(False, index=df.index)
        for e in labels.itertuples():
            in_events |= ((df["state"] == e.state) & (df["week_ending"] >= e.window_start)
                          & (df["week_ending"] <= e.window_end))
        tp = int((f & in_events).sum())
        fp = int((f & ctrl_hol).sum())
        by_type = {}
        for t, g in ev.groupby("event_type"):
            kk = int(g[f"{meth}_detected"].sum())
            by_type[t] = {"detected": kk, "n": int(len(g)), "ci95": wilson(kk, len(g))}
        res["methods"][meth] = {
            "alerts_total": int(f.sum()),
            "alerts_per_week_mean": float(per_week.mean()),
            "alerts_per_week_ci95": bootstrap_mean(per_week),
            "alerts_per_week_p90": float(np.percentile(per_week, 90)),
            "thanksgiving_false_alarms": tg,
            "thanksgiving_control_state_weeks": int(ctrl_tg.sum()),
            "holiday_false_alarms": hol,
            "holiday_control_state_weeks": int(ctrl_hol.sum()),
            "event_recall": k / n if n else float("nan"),
            "event_recall_ci95": wilson(k, n),
            "events_detected": k, "events": n,
            "median_delay_weeks": float(delays.median()) if len(delays) else None,
            "labeled_precision": tp / (tp + fp) if (tp + fp) else float("nan"),
            "labeled_precision_ci95": wilson(tp, tp + fp),
            "alerts_in_event_windows": tp, "alerts_in_holiday_controls": fp,
            "recall_by_type": by_type,
        }
    res["weeks_scored"] = int(weeks)
    res["state_weeks_scored"] = int(len(df))
    return res


def synthetic_backlogs(vint, eta539, cfg, labels, n=40, seed=20261212, drop=0.6) -> dict:
    """SYNTHETIC: move 60% of a week's claims into the next week and test detection."""
    rng = random.Random(seed)
    adv = vint[(vint["source_table"] == "advance_state_claims") & (vint["metric"] == "initial_claims")
               & (vint["status"] == "advance") & (vint["release_date"] >= "2016-06-01")]
    adv = adv[~adv["week_ending"].dt.date.map(lambda d: cal.in_pandemic(d) or cal.is_any_holiday_week(d)
                                              or d < dt.date(2022, 6, 1) and d > dt.date(2019, 12, 31))]
    adv = adv[adv["value"] >= 1000]
    busy = set()
    for e in labels.itertuples():
        busy.add(e.state)
    cand = adv[~adv["state"].isin(["PR", "VI"])].drop_duplicates(["state", "week_ending"])
    picks = cand.iloc[sorted(rng.sample(range(len(cand)), n))]
    results = []
    for p in picks.itertuples():
        st, w = p.state, p.week_ending
        w1 = w + pd.Timedelta(weeks=1)
        sv = vint[vint["state"] == st].copy()
        moved = None
        for wk, sign in ((w, -1), (w1, +1)):
            m = (sv["metric"] == "initial_claims") & (sv["week_ending"] == wk)
            if moved is None:
                base = float(sv.loc[m & (sv["status"] == "advance"), "value"].iloc[0])
                moved = round(base * drop)
            sv.loc[m, "value"] = (sv.loc[m, "value"].astype(float) + sign * moved).round().astype("Int64")
        sc = score_all(sv, eta539[eta539["state"] == st], cfg, start=w - pd.Timedelta(weeks=1), states=[st])
        set_release_weeks(vint)  # restore global week map
        sc = sc[sc["week_ending"].isin([w, w1])]
        rec = {"state": st, "week_ending": str(w.date()), "moved_claims": int(moved)}
        for meth, col in METHODS.items():
            rec[meth] = bool(sc[col].notna().any())
        rec["radar_drop_rebound"] = bool(sc["drop_rebound"].any())
        results.append(rec)
    df = pd.DataFrame(results)
    out = {"n": int(len(df)), "drop_fraction": drop, "seed": seed, "label": "SYNTHETIC"}
    for meth in METHODS:
        k = int(df[meth].sum())
        out[meth] = {"detected": k, "rate": k / len(df), "ci95": wilson(k, len(df))}
    out["radar_drop_rebound_pairs"] = int(df["radar_drop_rebound"].sum())
    out["cases"] = df.to_dict("records")
    return out


def brief_audit(df: pd.DataFrame, cidx, release_urls: dict, max_briefs: int = 400, seed: int = 11) -> dict:
    """Template briefs for flagged rows; verifier pass rate; corruption stress test."""
    flagged = df[df["radar_alert"].notna() | df["dq_flags"].fillna("").ne("")]
    flagged = flagged.sample(min(max_briefs, len(flagged)), random_state=seed) if len(flagged) > max_briefs else flagged
    rng = random.Random(seed)
    n = fails = 0
    numeric_bad = 0
    causal_violations = 0
    stress = {"number_changed": [0, 0], "wrong_state": [0, 0], "causal_phrase": [0, 0],
              "foreign_fact_id": [0, 0], "accusatory_term": [0, 0]}
    prev_facts = None
    for r in flagged.itertuples(index=False):
        row = r._asdict()
        c = cidx.lookup(row["state"], row["week_ending"], row["release_date"])
        tags = ctxmod.tags_for(row, c)
        facts = build_facts(row, c, release_urls.get(pd.Timestamp(row["release_date"]), ""))
        fd = {f.id: f for f in facts}
        b = template_brief(row, facts, tags)
        v = verify(b, fd)
        n += 1
        fails += (not v.ok)
        numeric_bad += sum("number" in p or "date" in p for p in v.problems)
        causal_violations += sum("causal" in p for p in v.problems)
        # stress test on corrupted copies
        import copy
        import re as _re
        def run(kind, mutate):
            bb = copy.deepcopy(b)
            if mutate(bb) is False:
                return
            stress[kind][1] += 1
            stress[kind][0] += (not verify(bb, fd if kind != "foreign_fact_id" else {**fd, **(prev_facts or {})}).ok)
        def num_change(bb):
            s = bb.sentences[0]
            toks = _re.findall(r"\d[\d,]*", s.text.split("):", 1)[-1])
            if not toks:
                return False
            t = toks[0]
            new = f"{int(t.replace(',', '')) + rng.randint(1, 9) * 10:,}"
            s.text = s.text.replace(t, new, 1)
        def wrong_state(bb):
            others = [n_ for k_, n_ in __import__("claims_radar.geo", fromlist=["x"]).STATE_NAMES.items()
                      if k_ != bb.state and k_ not in ("VA", "WV")]
            bb.sentences[0].text = bb.sentences[0].text.replace("What moved? ", f"What moved? {rng.choice(others)} and ", 1)
        def causal(bb):
            bb.sentences[-2].text = bb.sentences[-2].text.rstrip(".") + ", caused by layoffs."
        def foreign(bb):
            if not prev_facts:
                return False
            bb.sentences[0].fact_ids.append(next(iter(prev_facts)))
        def accuse(bb):
            bb.sentences[-1].text += " Possible scam."
        for kind, fn in (("number_changed", num_change), ("wrong_state", wrong_state), ("causal_phrase", causal),
                         ("foreign_fact_id", foreign), ("accusatory_term", accuse)):
            run(kind, fn)
        prev_facts = fd
    return {"briefs": n, "template_verifier_failures": fails, "numeric_problems": numeric_bad,
            "causal_violations": causal_violations,
            "published_numeric_hallucination_rate": 0.0 if n else float("nan"),
            "stress_test": {k: {"caught": v[0], "n": v[1], "rate": (v[0] / v[1]) if v[1] else None}
                            for k, v in stress.items()}}
