# Claims Radar

[![ci](https://github.com/omoissy/claims-radar/actions/workflows/ci.yml/badge.svg)](https://github.com/omoissy/claims-radar/actions/workflows/ci.yml)
![python](https://img.shields.io/badge/python-3.11%2B-blue)
![license](https://img.shields.io/badge/license-MIT-green)
![status](https://img.shields.io/badge/status-prototype-orange)

**Can a weekly claims monitor distinguish a labor-market signal from a reporting disruption?**

Claims Radar is a weekly triage tool for state workforce and unemployment-insurance (UI) analysts. For each
state it says which initial-claims numbers deserve a closer look, which are not trustworthy yet, and what
evidence to check next. A spike alone cannot tell you whether it came from layoffs, a storm, a filing backlog
or a system outage, so the tool keeps **"What moved?"** (numbers) separate from **"What do we know?"**
(official context), and it never treats a coinciding event as the cause.

It is a prototype and a public-interest use case. No agency uses it, and no impact has been measured.

```bash
git clone https://github.com/omoissy/claims-radar && cd claims-radar
python -m pip install -e ".[dev]" && claims-radar demo     # offline, about 2 minutes, no network
open reports/claims_radar_report.html                      # phone-friendly static report
```

## The Maryland example, done right

The DOL release of **Dec 10, 2026** lists **2,232** advance initial claims for Maryland for the week ending
Dec 5, against 2,194 (revised) the week before. That is +38, not a spike. DOL also prints this under the table:

> Advance claims are not directly comparable to claims reported in prior weeks. Advance claims are reported by
> the state liable for paying the unemployment compensation, whereas previous weeks reported claims reflect
> claimants by state of residence.

What Claims Radar reports for that week:

- **What moved?** 2,232 claims against about 2,394 expected for this holiday-aligned week (robust z −0.8).
  No statistical alert.
- **What is not trustworthy yet?** In DOL's ETA 539 file downloaded Dec 12, Maryland's row for the week ending
  Dec 5 exactly repeats the week before (2,194 initial, 20,441 continued). Exact repeats are rare in that file
  (0.04% of rows since 2009) and Maryland is the only state with one that week. That is a data-quality flag,
  not a finding.
- **What do we know?** Maryland took its BEACON claims portal offline after a cybersecurity incident, by
  Wednesday Dec 9; new claims and weekly certifications were paused
  ([MD Labor FAQ](https://labor.maryland.gov/unemployment-insurance/beacon-cybersecurity-faqs.shtml)). The
  week ending Dec 5 had already closed, so the 2,232 figure predates the outage. An outage could hold filings
  down and a backlog could lift them later, but neither effect is established by this release.
- **Next check:** the Dec 17 release (week ending Dec 12) and its revision a week later.

## Method (short version; details in [docs/methodology.md](docs/methodology.md))

1. **Vintage archive.** Every archived DOL weekly release since 2015 is parsed into an append-only DuckDB
   table: claims week, release (as-of) date, state, metric, and status `advance`, `revised`, `estimated` or
   `missing`. A missing value stays NULL; a published value can never be overwritten. Replays only see rows
   published on or before the replay date.
2. **Baselines.** Two simple rules to beat (week-over-week change, plain 52-week z-score) and the radar: a
   robust seasonal-ratio baseline (13-week median level × median seasonal ratio for the same holiday-aligned
   week in up to five prior years, with pandemic weeks excluded), adjusted for each state's usual
   advance-vs-revised gap, with a MAD-based scale. An alert needs a robust z of at least 3.5 **and** at least 250
   excess claims **and** at least 15 excess claims per 100k covered workers, so small states cannot top the list
   on percentages alone. Drops are flagged as well as rises.
3. **Data-quality alerts** fire even without a spike: missing or estimated figures, exact repeats, and large
   advance-to-revised revisions. Other features: drop-then-rebound pairs, initial-vs-continued divergence and
   the state's residual against its Census division.
4. **Context, not cause.** FEMA declarations (OpenFEMA), DOL release footnotes (for example "Affected by
   Hurricane Irma"), DOL state-supplied comments, Washington WARN notices and official agency notices are
   attached only if they were public by the release date. Deterministic tags: *Possible layoff wave*,
   *Weather/disaster context*, *Reporting disruption or unusual filing pattern (needs review)*, *Unexplained*.
5. **Auditable briefs.** Python computes every number. Templates insert numbers, dates and units. A verifier
   checks that each cited fact matches the state, week and release, that every number in the text comes from a
   cited fact, and that there is no causal or accusatory wording; anything else falls back to the template. An
   optional small open model (Qwen2.5-0.5B-Instruct on CPU) may choose which facts to explain and write a
   headline with no numbers.

## Results (offline replay, 454 weekly releases, 24,061 state-weeks, 2016 to Dec 10, 2026)

Pandemic weeks (Mar 2020 to Dec 2021) are excluded. Thresholds were fixed in [config/radar.toml](config/radar.toml)
before the first run. The labeled set has 39 events, each with a source: 23 hurricane disasters (FEMA rule),
12 layoff events (10 Washington WARN notices of 1,500+ workers, plus the 2023 UAW strike in Michigan and Ohio)
and 4 claims-system cutovers. Brackets are 95% intervals (Wilson for proportions, bootstrap over weeks for
alert rates).

| Metric | Week-over-week rule | Plain z-score | Radar (statistical) | Radar + data-quality |
|---|---:|---:|---:|---:|
| Alerts per week, mean | 8.07 [7.51–8.63] | 1.15 [0.95–1.36] | 2.53 [2.34–2.74] | 3.78 [3.54–4.02] |
| Thanksgiving false alarms / control state-weeks | 391 / 829 | 38 / 829 | 34 / 829 | 45 / 829 |
| All major-holiday false alarms / control state-weeks | 1,123 / 4,330 | 209 / 4,330 | 203 / 4,330 | 297 / 4,330 |
| Labeled events detected | 26 / 39 (67%) [51–79%] | 11 / 39 (28%) [17–44%] | 17 / 39 (44%) [29–59%] | 18 / 39 (46%) [32–61%] |
| … disasters | 20 / 23 | 10 / 23 | 12 / 23 | 12 / 23 |
| … layoff events | 2 / 12 | 0 / 12 | 2 / 12 | 2 / 12 |
| … reporting disruptions | 4 / 4 | 1 / 4 | 3 / 4 | 4 / 4 |
| Median detection delay (weeks) | 1 | 1 | 2 | 1 |
| Labeled-set precision | 4% [3–5%] | 8% [5–12%] | 16% [12–21%] | 13% [10–17%] |
| SYNTHETIC backlog detected (40 cases) | 39 / 40 | 11 / 40 | 35 / 40 | — |

Labeled-set precision = alerts inside event windows ÷ (those + alerts in holiday control weeks).

**Brief audit.** 400 template briefs: 0 verifier failures, numeric hallucination rate of published briefs 0%.
In a stress test the verifier caught 400/400 changed numbers, 400/400 wrong-state mentions, 400/400 inserted
causal phrases, 399/399 facts borrowed from another state-week and 400/400 accusatory terms. Model mode
(Qwen2.5-0.5B-Instruct, 30 briefs): 23 outputs parsed, 7 fell back to the template, 0 published briefs failed
verification.

**Reading it plainly.** The radar cuts alert volume by about two-thirds and Thanksgiving false alarms by about
90% compared with the week-over-week rule, and its labeled-set precision is about four times higher. But the
noisy rule catches more labeled events (26 vs 18) and is faster. Single-employer layoffs, even of 2,000+
workers, are mostly invisible in weekly state totals for every method. The answer to the headline question,
so far: partly. The radar separates reporting disruptions from ordinary noise well on the cases we have
(4 of 4 with data-quality alerts, 35 of 40 synthetic backlogs), but the labeled set is small and the
disaster recall is mixed.

Every number above comes from `reports/results.json`, produced by `claims-radar demo` with the run manifest
in `reports/run_manifest.json` (code SHA, config hash, input hashes).

## Limitations

- Prototype; no agency adoption and no measured impact.
- Vintages come from archived DOL release PDFs (advance and first-revised values). DOL does not archive past
  versions of the ETA 539 file, so later revisions are only visible from the first refresh onward (snapshots
  are kept). Before July 2015 the archive PDFs could not be parsed for state tables, so baselines for 2016–2019
  use ETA 539 values for those early weeks; first-revised values match the latest file exactly in 66% of
  state-weeks, with a 95th-percentile difference of 1.8%.
- DOL published no releases from Oct 2 to Nov 13, 2025 (lapse in appropriations). Those weeks have no vintage,
  and some baselines are unavailable for several weeks afterwards.
- Only Washington's WARN database is read in phase 1. NOAA Storm Events are not used yet.
- The labeled set is small (39 events) and built from fixed rules; holiday control weeks may contain real events.
- Context is never causal evidence. Unusual patterns are marked "needs review", never as wrongdoing.

## Data sources and terms

| Source | Use | Terms |
|---|---|---|
| [DOL weekly claims releases](https://oui.doleta.gov/unemploy/claims_arch.asp) and [ETA 539 CSV](https://oui.doleta.gov/unemploy/DataDownloads.asp) | claims vintages, state comments, footnotes | U.S. government work, public domain |
| [OpenFEMA Disaster Declarations Summaries](https://www.fema.gov/openfema-data-page/disaster-declarations-summaries-v2) | disaster context and labels | public domain; [OpenFEMA terms](https://www.fema.gov/about/openfema/terms-conditions) ask users not to imply FEMA endorsement |
| [Washington ESD WARN database](https://fortress.wa.gov/esd/file/warn/Public/SearchWARN.aspx) | layoff context and labels | Washington State public records |
| State agency notices (MD, OR, NV, MT) and one news report (IA) | outage and cutover context | links only; see [docs/data-sources.md](docs/data-sources.md) |

## Quickstart and commands

```bash
make setup      # pip install -e ".[dev]"
make demo       # offline replay from data/sample/ -> reports/
make test       # pytest
make refresh    # live pull: DOL, OpenFEMA, WA ESD (needs network and poppler-utils)
make llm-demo   # optional: brief wording with a small local open model on CPU
```

Project layout: `src/claims_radar/` (ingest, archive, scoring, context, brief, replay, report),
`data/sample/` (committed processed data), `data/labels/` (event labels and their rules), `config/`
(frozen thresholds), `reports/` (latest run), `docs/`.

## Roadmap

See [ROADMAP.md](ROADMAP.md): weekly scheduled runs, a published brief and CSV, an RSS digest, an audit log,
a multi-week alert state machine, more backtest events, a methodology note and outreach to real users.

## License

MIT. Copyright (c) 2026 omoissy.
