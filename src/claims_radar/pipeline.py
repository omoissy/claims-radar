"""End-to-end offline run: warehouse -> replay -> metrics -> briefs -> report."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import platform
import subprocess
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import __version__, build, labels, replay
from . import calendar as cal
from . import context as ctxmod
from .brief import build_facts, template_brief, verify
from .config import REPORTS, ROOT, SAMPLE_DIR, config_hash, load


def _git(*args) -> str:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        return "unknown"


def _jsonable(o):
    if isinstance(o, dict):
        return {k: _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating, float)):
        return None if (o != o) else round(float(o), 4)
    if isinstance(o, (pd.Timestamp, dt.date)):
        return str(o)[:10]
    return o


def run(out_dir: Path = REPORTS, synthetic_n: int = 40, model: str | None = None) -> dict:
    t0 = time.time()
    cfg = load()
    con = build.load_warehouse(path=":memory:")
    vint = con.execute("SELECT * FROM release_vintages").df()
    for c in ("release_date", "week_ending"):
        vint[c] = pd.to_datetime(vint[c])
    eta = con.execute("SELECT * FROM eta539_snapshot").df()
    fema = con.execute("SELECT * FROM fema_declarations").df()
    warn = con.execute("SELECT * FROM warn_notices_wa").df()
    notices = con.execute("SELECT * FROM official_notices").df()
    comments = con.execute("SELECT * FROM state_comments").df()
    lab = labels.load()

    scores = replay.score_all(vint, eta, cfg)
    cidx = ctxmod.ContextIndex(fema, warn, notices, comments, ctxmod.release_notes(vint), cfg)
    scores = replay.attach_context(scores, cidx)
    ev_mask = replay.eval_mask(scores)
    df = scores[ev_mask].copy()
    flags = replay.detection_flags(df)
    ev = replay.evaluate_events(df, flags, lab)
    ctrl_tg = replay.control_mask(df, lab, cal.is_holiday_control_week)
    ctrl_hol = replay.control_mask(df, lab, cal.is_any_holiday_week)
    summary = replay.summarize(df, flags, ev, lab, ctrl_tg, ctrl_hol)

    release_urls = dict(vint.drop_duplicates("release_date").set_index("release_date")["source_url"])
    audit = replay.brief_audit(df, cidx, release_urls)
    synth = replay.synthetic_backlogs(vint, eta, cfg, lab, n=synthetic_n)

    # revision analysis: first-revised (release) vs latest ETA 539 file
    rv = vint[(vint["status"] == "revised") & (vint["metric"] == "initial_claims")][["state", "week_ending", "value"]]
    m = rv.merge(eta[["state", "week_ending", "initial_claims"]], on=["state", "week_ending"])
    m = m[(m["value"] > 0)]
    later = (m["initial_claims"] / m["value"] - 1).abs()
    adv_rev = df["prev_revision_pct"].dropna().abs()
    revisions = {"first_revised_vs_latest_median_abs_pct": float(later.median()),
                 "first_revised_vs_latest_p95_abs_pct": float(later.quantile(0.95)),
                 "first_revised_vs_latest_share_identical": float((later == 0).mean()),
                 "pairs": int(len(m)),
                 "advance_to_revised_median_abs_pct": float(adv_rev.median()),
                 "advance_to_revised_p95_abs_pct": float(adv_rev.quantile(0.95))}

    # latest release triage + Maryland case study
    latest_rd = scores["release_date"].max()
    latest = scores[scores["release_date"] == latest_rd].copy()
    triage = latest[latest["radar_alert"].notna() | latest["dq_flags"].fillna("").ne("")
                    | latest["wow_alert"].notna() | latest["zscore_alert"].notna()]
    briefs = []
    for r in pd.concat([triage, latest[latest["state"] == "MD"]]).drop_duplicates("state").itertuples(index=False):
        row = r._asdict()
        c = cidx.lookup(row["state"], row["week_ending"], row["release_date"])
        tags = ctxmod.tags_for(row, c) if (row.get("radar_alert") or row.get("dq_flags") or c.records) else []
        facts = build_facts(row, c, release_urls.get(row["release_date"], ""))
        b = template_brief(row, facts, tags or [ctxmod.TAG_UNEXPLAINED])
        v = verify(b, {f.id: f for f in facts})
        briefs.append({"row": row, "facts": facts, "brief": b, "verified": v.ok, "problems": v.problems,
                       "context": c, "tags": tags})
    md_snap = eta[(eta["state"] == "MD")].sort_values("week_ending").tail(3)
    rep_rate = float(eta["repeat_of_prior_week"].mean())
    repeat_latest = eta[(eta["week_ending"] == eta["week_ending"].max()) & eta["repeat_of_prior_week"]]["state"].tolist()

    model_eval = None
    saved = out_dir / "model_eval.json"
    if model:
        model_eval = run_model_eval(df, cidx, release_urls, model)
        model_eval["run_id"] = f"run-{dt.datetime.now():%Y%m%dT%H%M%S}"
        out_dir.mkdir(parents=True, exist_ok=True)
        saved.write_text(json.dumps(_jsonable(model_eval), indent=2))
    elif saved.exists():
        model_eval = json.loads(saved.read_text())
        model_eval["from_saved_file"] = str(saved.relative_to(ROOT))

    manifest = {
        "run_id": f"run-{dt.datetime.now():%Y%m%dT%H%M%S}",
        "version": __version__, "git_sha": _git("rev-parse", "HEAD"),
        "git_dirty": bool(_git("status", "--porcelain", "--", ".", ":!reports")), "config_sha256_16": config_hash(),
        "python": platform.python_version(), "duckdb": __import__("duckdb").__version__,
        "pandas": pd.__version__, "inputs": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()[:16]
                                             for p in sorted(SAMPLE_DIR.glob("*")) if p.is_file()},
        "labels_sha256_16": hashlib.sha256(Path(labels.LABELS_PATH).read_bytes()).hexdigest()[:16],
        "eta539_as_of": str(eta["as_of"].max())[:10], "latest_release": str(latest_rd.date()),
        "seconds": round(time.time() - t0, 1), "synthetic_seed": synth["seed"],
    }
    results = {"summary": summary, "events": ev.to_dict("records"), "brief_audit": audit,
               "synthetic_backlog": synth, "revisions": revisions, "model_eval": model_eval,
               "eta539_repeat_rate": rep_rate, "eta539_repeat_states_latest_week": repeat_latest,
               "maryland_eta539_tail": md_snap[["week_ending", "initial_claims", "continued_claims",
                                                 "repeat_of_prior_week"]].to_dict("records"),
               "manifest": manifest}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "results.json").write_text(json.dumps(_jsonable(results), indent=2))
    (out_dir / "run_manifest.json").write_text(json.dumps(_jsonable(manifest), indent=2))
    ev.to_csv(out_dir / "event_detection.csv", index=False)
    keep = ["release_date", "state", "week_ending", "value", "status", "rs_expected", "rs_z", "excess",
            "excess_per_100k", "wow_alert", "zscore_alert", "radar_alert", "severity", "dq_flags", "tags"]
    latest[keep].to_csv(out_dir / "latest_release_scores.csv", index=False)
    from .report import render
    html = render(results, briefs, latest, notices)
    (out_dir / "claims_radar_report.html").write_text(html)
    return results


def run_model_eval(df, cidx, release_urls, model_id: str, n: int = 30, seed: int = 5) -> dict:
    from .brief import NUM, DATE, ModelWriter, model_brief

    writer = ModelWriter(model_id)
    flagged = df[df["radar_alert"].notna()].sample(n, random_state=seed)
    recs = []
    for r in flagged.itertuples(index=False):
        row = r._asdict()
        c = cidx.lookup(row["state"], row["week_ending"], row["release_date"])
        tags = ctxmod.tags_for(row, c)
        facts = build_facts(row, c, release_urls.get(row["release_date"], ""))
        b, info = model_brief(row, facts, tags, writer)
        v = verify(b, {f.id: f for f in facts})
        recs.append({"fallback": info["fallback"], "parsed": info["parsed"],
                     "unsupported_numbers": info["unsupported_numbers"],
                     "causal_rejections": sum("causal" in p for p in info["problems"]),
                     "published_ok": v.ok})
    d = pd.DataFrame(recs)
    return {"model": model_id, "n": int(len(d)), "parsed": int(d["parsed"].sum()),
            "fallback_to_template": int(d["fallback"].sum()),
            "briefs_with_unsupported_numbers_before_verifier": int((d["unsupported_numbers"] > 0).sum()),
            "causal_rejections": int(d["causal_rejections"].sum()),
            "published_briefs_failing_verifier": int((~d["published_ok"]).sum())}
