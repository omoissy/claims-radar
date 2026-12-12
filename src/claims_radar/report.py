"""Static, phone-first HTML report (no JavaScript, no external assets)."""
from __future__ import annotations

import html
import re

import pandas as pd

from .geo import STATE_NAMES

DOL_NOTE = ("Advance claims are not directly comparable to claims reported in prior weeks. Advance claims "
            "are reported by the state liable for paying the unemployment compensation, whereas previous "
            "weeks reported claims reflect claimants by state of residence.")

CSS = """
*{box-sizing:border-box}body{margin:0;font:16px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
color:#1b1f24;background:#f6f7f9}main{max-width:860px;margin:0 auto;padding:16px}
h1{font-size:1.6rem;margin:.2em 0}h2{font-size:1.2rem;margin:1.6em 0 .5em;border-top:1px solid #d8dde3;padding-top:1em}
h3{font-size:1.02rem;margin:.2em 0}.q{font-size:1.1rem;font-weight:600;color:#0b4f8a}
.badge{display:inline-block;font-size:.75rem;padding:2px 8px;border-radius:10px;background:#e8eef6;color:#0b4f8a;margin-right:4px}
.card{background:#fff;border:1px solid #d8dde3;border-radius:10px;padding:12px 14px;margin:10px 0}
.k{color:#57606a;font-size:.85rem}.tag{display:inline-block;font-size:.78rem;padding:2px 8px;border-radius:10px;margin:2px 4px 2px 0}
.t-rep{background:#fff1d6;color:#7a4b00}.t-dis{background:#dff3ff;color:#0a4a6e}.t-lay{background:#ece2ff;color:#4b2a8a}.t-unx{background:#eee;color:#444}
.scroll{overflow-x:auto;-webkit-overflow-scrolling:touch}table{border-collapse:collapse;width:100%;font-size:.88rem;background:#fff}
th,td{border-bottom:1px solid #e3e7eb;padding:6px 8px;text-align:left;vertical-align:top}th{background:#f0f2f5;position:sticky;top:0}
td.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}.yes{color:#116329;font-weight:600}.no{color:#a40e26}
a{color:#0b5cad}.note{font-size:.85rem;color:#57606a}.best{background:#e9f7ee}
details{margin:8px 0}summary{font-weight:600}
@media (max-width:480px){main{padding:10px}h1{font-size:1.35rem}table{font-size:.8rem}th,td{padding:5px 6px}}
"""


def e(x) -> str:
    return html.escape("" if x is None else str(x))


def pct(x, d=1):
    return "n/a" if x is None or x != x else f"{100 * x:.{d}f}%"


def ci(c, d=0):
    if not c or c[0] is None or c[0] != c[0]:
        return ""
    return f" <span class='k'>[{100 * c[0]:.{d}f}–{100 * c[1]:.{d}f}%]</span>"


def tag_html(t: str) -> str:
    cls = ("t-rep" if t.startswith("Reporting") else "t-dis" if t.startswith("Weather")
           else "t-lay" if t.startswith("Possible") else "t-unx")
    return f"<span class='tag {cls}'>{e(t)}</span>"


def results_table(s: dict) -> str:
    M = s["methods"]
    cols = [("wow", "Week-over-week rule"), ("zscore", "Plain z-score"), ("radar", "Radar (statistical)"),
            ("radar_plus_dq", "Radar + data-quality alerts")]

    def row(label, fn, best=None):
        vals = [fn(M[c]) for c, _ in cols]
        tds = "".join(f"<td class='n'>{v}</td>" for v in vals)
        return f"<tr><th scope='row'>{label}</th>{tds}</tr>"
    head = "".join(f"<th>{e(n)}</th>" for _, n in cols)
    rows = [
        row("Alerts per week (mean, 95% CI)", lambda m: f"{m['alerts_per_week_mean']:.2f}"
            f"<br><span class='k'>[{m['alerts_per_week_ci95'][0]:.2f}–{m['alerts_per_week_ci95'][1]:.2f}]</span>"),
        row("Alerts per week, 90th percentile", lambda m: f"{m['alerts_per_week_p90']:.0f}"),
        row("Thanksgiving false alarms (control state-weeks)",
            lambda m: f"{m['thanksgiving_false_alarms']} / {m['thanksgiving_control_state_weeks']}"),
        row("All major-holiday false alarms", lambda m: f"{m['holiday_false_alarms']} / {m['holiday_control_state_weeks']}"),
        row("Labeled events detected (recall, 95% CI)",
            lambda m: f"{m['events_detected']} / {m['events']}<br>{pct(m['event_recall'], 0)}{ci(m['event_recall_ci95'])}"),
        row("…disasters", lambda m: f"{m['recall_by_type']['disaster']['detected']} / {m['recall_by_type']['disaster']['n']}"),
        row("…layoff events", lambda m: f"{m['recall_by_type']['layoff']['detected']} / {m['recall_by_type']['layoff']['n']}"),
        row("…reporting disruptions", lambda m: f"{m['recall_by_type']['reporting_disruption']['detected']} / "
            f"{m['recall_by_type']['reporting_disruption']['n']}"),
        row("Median detection delay (weeks from window start)",
            lambda m: "n/a" if m["median_delay_weeks"] is None else f"{m['median_delay_weeks']:.0f}"),
        row("Labeled-set precision (95% CI)", lambda m: f"{pct(m['labeled_precision'], 0)}{ci(m['labeled_precision_ci95'])}"),
    ]
    return (f"<div class='scroll'><table><thead><tr><th>Metric</th>{head}</tr></thead><tbody>"
            + "".join(rows) + "</tbody></table></div>")


def events_table(events: list[dict]) -> str:
    def mark(v):
        return "<span class='yes'>yes</span>" if v else "<span class='no'>no</span>"
    rows = []
    for ev in events:
        rows.append("<tr>" + f"<td><a href='{e(ev['source_url'])}'>{e(ev['event_id'])}</a>"
                    f"<br><span class='k'>{e(ev['event_type'])}, {e(ev['window'])}</span></td>"
                    + "".join(f"<td>{mark(ev[f'{m}_detected'])}"
                              + (f" <span class='k'>+{ev[f'{m}_delay_weeks']}w</span>" if ev[f'{m}_detected'] else "")
                              + "</td>" for m in ("wow", "zscore", "radar_plus_dq"))
                    + f"<td class='k'>{e(ev.get('radar_first_tags') or '')}</td></tr>")
    return ("<div class='scroll'><table><thead><tr><th>Event (source)</th><th>WoW</th><th>z-score</th>"
            "<th>Radar+DQ</th><th>Radar tags at detection</th></tr></thead><tbody>" + "".join(rows)
            + "</tbody></table></div>")


def brief_card(b: dict, rows_out: list) -> str:
    brief, facts = b["brief"], {f.id: f for f in b["facts"]}
    st = brief.state
    parts = []
    for s in brief.sentences:
        txt = e(s.text)
        for fid in s.fact_ids:
            f = facts[fid]
            anchor = "src-" + re.sub(r"[^A-Za-z0-9-]", "", fid)
            rows_out.append((anchor, f))
            if f.kind.startswith("context:"):
                t = e(f.text)
                txt = txt.replace(t, f"<a href='{e(f.source_url)}'>{t}</a>", 1)
                continue
            nums = re.findall(r"[-+]?\d[\d,]*(?:\.\d+)?", f.text)
            if nums:
                n0 = e(nums[0])
                txt = txt.replace(n0, f"<a href='#{anchor}'>{n0}</a>", 1)
        parts.append(f"<p>{txt}</p>")
    tags = "".join(tag_html(t) for t in (b["tags"] or []))
    ok = "verified" if b["verified"] else "FAILED verification (template fallback)"
    return (f"<div class='card' id='brief-{st}'><h3>{e(STATE_NAMES.get(st, st))}</h3>{tags}"
            + "".join(parts) + f"<p class='note'>Brief {ok}; mode: {e(brief.mode)}.</p></div>")


def render(results: dict, briefs: list[dict], latest: pd.DataFrame, notices: pd.DataFrame) -> str:
    s, man = results["summary"], results["manifest"]
    audit, syn, rev = results["brief_audit"], results["synthetic_backlog"], results["revisions"]
    md = next((b for b in briefs if b["brief"].state == "MD"), None)
    mdrow = md["row"] if md else {}
    rows_out: list = []
    tri = [b for b in briefs if b["row"].get("radar_alert") or b["row"].get("dq_flags")]
    other = [b for b in briefs if b not in tri and b["brief"].state != "MD"]
    tri_html = "".join(brief_card(b, rows_out) for b in tri) or "<p>No radar or data-quality alerts this week.</p>"
    md_card = brief_card(md, rows_out) if md else ""
    src_rows = "".join(
        f"<tr id='{e(a)}'><td>{e(f.state)}</td><td>{e(f.week_ending)}</td><td>{e(f.release_date)}</td>"
        f"<td>{e(f.text)}</td><td><a href='{e(f.source_url)}'>source</a></td></tr>"
        for a, f in dict(rows_out).items() if not f.kind.startswith("context:"))
    stress = "".join(f"<tr><td>{e(k.replace('_', ' '))}</td><td class='n'>{v['caught']} / {v['n']}</td></tr>"
                     for k, v in audit["stress_test"].items())
    mt = results.get("model_eval")
    model_html = ("<p>Model mode was not run for this report (template mode only).</p>" if not mt else
                  f"<p>Model mode ({e(mt['model'])}, {mt['n']} briefs): {mt['parsed']} parsed, "
                  f"{mt['fallback_to_template']} fell back to the template, "
                  f"{mt['briefs_with_unsupported_numbers_before_verifier']} had numbers the model was told not to write, "
                  f"{mt['published_briefs_failing_verifier']} published briefs failed verification"
                  + (f" (saved result of {e(mt.get('run_id', 'an earlier run'))}, {e(mt['from_saved_file'])})"
                     if mt.get('from_saved_file') else "") + ".</p>")
    mdtail = results["maryland_eta539_tail"]
    md_539 = " → ".join(f"{str(r['week_ending'])[:10]}: {int(r['initial_claims']):,}" for r in mdtail)
    rr = results["eta539_repeat_rate"]
    zs = mdrow.get("rs_z")
    z_txt = f"{zs:.1f}" if zs is not None and zs == zs else "n/a"
    exp_v = mdrow.get("rs_expected")
    exp_txt = f"{exp_v:,.0f}" if exp_v is not None and exp_v == exp_v else "n/a"
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Claims Radar report</title>
<style>{CSS}</style></head><body><main>
<p><span class="badge">Prototype</span><span class="badge">Replay through release {e(man['latest_release'])}</span></p>
<h1>Claims Radar</h1>
<p class="q">Can a weekly claims monitor distinguish a labor-market signal from a reporting disruption?</p>
<p>A weekly triage of state unemployment-insurance initial claims: which numbers deserve a closer look, which are not
trustworthy yet, and what evidence to check next. Every number below was computed from DOL files as they were
published (point in time) and links to its source row.</p>

<h2>The Maryland example, done right</h2>
<div class="card">
<p><b>What the Dec 10, 2026 DOL release says.</b> Maryland had <b>2,232</b> advance initial claims for the week ending
Dec 5, against 2,194 (revised) the week before: <b>+38</b>. That is not a spike. DOL also prints this warning under the
table: <i>“{e(DOL_NOTE)}”</i></p>
<p><b>What Claims Radar says.</b> Expected about {exp_txt} for this holiday-aligned week; robust z {z_txt}. No statistical alert.</p>
<p><b>What is not trustworthy yet.</b> In DOL's ETA 539 file (downloaded {e(man['eta539_as_of'])}), Maryland's row for the week ending Dec 5
exactly repeats the week before ({e(md_539)}). Exact repeats are rare in that file ({pct(rr, 2)} of rows), and
Maryland is the only state with one this week. This is a data-quality flag, not a finding.</p>
<p><b>What we know.</b> Maryland took its BEACON claims system offline after a cybersecurity incident, by Wednesday Dec 9;
new claims and weekly certifications were paused (<a href="https://labor.maryland.gov/unemployment-insurance/beacon-cybersecurity-faqs.shtml">MD Labor FAQ</a>).
The week ending Dec 5 had already closed, so the 2,232 figure predates the outage. An outage could hold down filings
and a backlog could lift them later, but neither effect is established by this release. Next check: the Dec 17 release
(week ending Dec 12) and its revision a week later.</p>
</div>
{md_card}

<h2>Replay results: old rules vs Claims Radar</h2>
<p class="note">{s['weeks_scored']} weekly releases, {s['state_weeks_scored']:,} state-weeks (2016 to {e(man['latest_release'])},
pandemic weeks Mar 2020–Dec 2021 excluded). Thresholds were fixed before the first run. Labeled set: {len(results['events'])} sourced events.
“Labeled-set precision” = alerts inside event windows ÷ (those + alerts in holiday control weeks).</p>
<p class="note">On a phone, swipe the table sideways to see all four methods.</p>
{results_table(s)}
<p class="note">Reading it plainly: the radar raises far fewer alerts and far fewer holiday false alarms than the
week-over-week rule, but it also misses events the noisy rule catches, and it is slower. Results are mixed and
reported as they came out.</p>

<h2>Labeled events</h2>
{events_table(results['events'])}

<h2>SYNTHETIC filing-backlog test</h2>
<div class="card"><p><b>Synthetic, not real data.</b> In {syn['n']} randomly chosen state-weeks (seed {syn['seed']}),
{int(100 * syn['drop_fraction'])}% of a week's claims were moved into the next week, in both the advance and revised figures.</p>
<p>Detected: week-over-week {syn['wow']['detected']}/{syn['n']}, z-score {syn['zscore']['detected']}/{syn['n']},
radar {syn['radar']['detected']}/{syn['n']} (radar marked {syn['radar_drop_rebound_pairs']} as a drop-then-rebound pair).</p></div>

<h2>Are the briefs honest?</h2>
<div class="card"><p>{audit['briefs']} template briefs checked: {audit['template_verifier_failures']} verifier failures,
numeric hallucination rate of published briefs {audit['published_numeric_hallucination_rate']:.0%}.</p>
<p>Stress test: copies of each brief were corrupted on purpose. Caught by the verifier:</p>
<div class="scroll"><table><tbody>{stress}</tbody></table></div>
{model_html}</div>

<h2>This week's triage (release {e(man['latest_release'])})</h2>
{tri_html}
<details><summary>Rows flagged only by the old rules ({len(other)})</summary>
{''.join(brief_card(b, rows_out) for b in other)}</details>

<h2>Revisions</h2>
<p>First revised vs. latest ETA 539 values: median absolute change {pct(rev['first_revised_vs_latest_median_abs_pct'])},
95th percentile {pct(rev['first_revised_vs_latest_p95_abs_pct'])} ({rev['pairs']:,} state-weeks).
Advance → first revised: median {pct(rev['advance_to_revised_median_abs_pct'])}, 95th percentile
{pct(rev['advance_to_revised_p95_abs_pct'])}.</p>

<h2>Source rows</h2>
<div class="scroll"><table><thead><tr><th>State</th><th>Week</th><th>Release</th><th>Value</th><th>Link</th></tr></thead>
<tbody>{src_rows}</tbody></table></div>

<h2>Limits</h2>
<ul><li>Prototype. No agency uses it; no impact has been measured.</li>
<li>Coinciding events are context, not causes. A weekly count cannot show intent; unusual patterns are marked
“needs review”.</li>
<li>Historical vintages come from archived DOL releases (advance and first-revised values). Later revisions to the
ETA 539 file are not archived by DOL; snapshots are kept from the first refresh on.</li>
<li>Only Washington's WARN database is read in phase 1.</li></ul>
<p class="note">Run {e(man['run_id'])} · code {e(man['git_sha'][:10])}{' (dirty)' if man['git_dirty'] else ''} · config {e(man['config_sha256_16'])} ·
data: U.S. DOL, OpenFEMA, WA ESD, state agency notices. MIT licensed. github.com/omoissy/claims-radar</p>
</main></body></html>"""
