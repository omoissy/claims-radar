# Roadmap

Phase 1 (this repo today): vintage archive, baselines, context and tags, verified briefs, replay benchmark,
static report, tests and CI. Everything below is planned, not built.

## Phase 2: run it every week

- **Scheduled run.** Enable `.github/workflows/weekly-refresh.yml` (Thursday, after the 8:30 a.m. ET DOL
  release; the schedule is written but commented out). Publish the brief and a CSV of scores to GitHub Pages.
- **RSS digest** of the weekly brief, generated from the same verified facts.
- **ETA 539 snapshots.** Keep every weekly download of the ETA 539 file so later revisions become measurable.
- **Fill the Oct–Nov 2025 gap** from DOL's claims database, stored with its own as-of date and labeled as
  published late.
- **Audit log.** A hash-chained log entry per weekly brief: data snapshot hash, prompt version, model ID,
  verifier result. Reuse the fail-closed gateway idea from agent-safeguard-runtime, the read-only SQL boundary
  from metrics-agent-genui and the hash-chained log from multi-agent-work-queue.
- **Multi-week alert state machine.** New → Escalating → Persisting → Resolving, with Watch / Warning / Critical
  severity, so a hurricane or a layoff wave produces one evolving alert instead of the same alarm every week.

## Phase 3: better evidence

- **More backtest events** toward a larger labeled set, each with a source: more state WARN feeds (CA, TX, NY
  publish files), NOAA Storm Events, and more system cutovers and outages. Hurricane Ian (FL, 2022) and the 2023
  UAW strike (MI, OH) are already in the labeled set.
- **Maryland BEACON follow-up.** Score the weeks ending Dec 12, 2026 onward once released, and check whether a
  drop and a later rebound appear.
- **Optional STL comparison** against the seasonal-ratio baseline.
- **Choropleth map** of the weekly triage (after the replay story is solid).
- **Methodology note** (OSF Preprints or SSRN): baseline, revision analysis, labeled-set results and the
  verifier stress test.

## Phase 4: real users

- Share the weekly brief with labor economists, local reporters, civic-tech analysts and public-policy faculty,
  and record feedback in the open. Any claim of use will only be made with written confirmation from the user.

## Cut for now

- **Portal-uptime and search-volume early warning.** Fragile, needs scraping, and adds little until the core
  works.
- Dashboards and multi-agent orchestration.
