# Methodology

## 1. Data and vintages

**Releases.** DOL's weekly news release (archive: https://oui.doleta.gov/unemploy/claims_arch.asp) has an
"Advance State Claims" table: advance initial claims for the latest week (ETA 538, reported by the state liable
for benefits) and the revised figure for the prior week (ETA 539, by state of residence), plus the same for
continued claims one week earlier. We parse every archived PDF with `pdftotext -layout`.

Each row in `release_vintages` is one value as published: `(release_date, state, week_ending, metric,
source_table)` with status:

| status | meaning |
|---|---|
| advance | first published (advance) value |
| revised | prior-week value as published one week later |
| estimated | the release marks the advance value with an asterisk (state or OUI estimate; the footnote text is kept) |
| missing | the state is absent from the release's advance table (value NULL) |

Footnote letters such as "I = Affected by Hurricane Irma" are kept as `event_note` and used as context.

**No lookahead.** A score for the release of date R uses the advance value for week W from R and, for weeks
before W, values that had been published by R. The archive is append-only; re-ingesting a release cannot change
a stored value (`VintageConflict`). `tests/test_scoring.py::test_score_is_point_in_time` checks that adding
later vintages does not change a past score.

**Known deviation.** Release PDFs before July 2015 could not be parsed for state tables. For weeks before the
first parsed revised value, the latest ETA 539 values are used (flagged `rev_source = 2`). Measured gap between
first-revised and latest values: identical in 66% of 31,214 state-weeks, 95th percentile 1.8%.

**Advance vs revised.** DOL warns the two are not directly comparable. The radar never differences them
directly: it compares the advance value with an expected value scaled by the state's median advance/revised
ratio over the previous 26 weeks (clipped to 0.85–1.20). The week-over-week baseline does difference them,
on purpose, because that is the naive reading.

## 2. Baselines

- **Week-over-week:** |advance / prior revised − 1| ≥ 30% and |change| ≥ 100.
- **Plain z-score:** (advance − mean) / SD over the last 52 revised weeks (≥ 26 needed), |z| ≥ 3.
- **Radar (robust seasonal ratio):**
  - level = median of the 13 previous revised weeks (≥ 8 needed);
  - seasonal key: weeks near Thanksgiving, Christmas/New Year, July 4, Labor Day and Memorial Day are keyed by
    their offset from the holiday week; other weeks by week of year;
  - for each of up to 5 prior non-pandemic years (looking back up to 8), ratio = value of the same-key week /
    that week's own 13-week median level; at least 3 ratios needed;
  - expected = level × median(ratios) × advance/revised ratio;
  - scale = sqrt(max(1.4826·MAD(log ratios), 0.08)² + 1/expected); z = (ln x − ln expected) / scale.
  - Alert if |z| ≥ 3.5 and |x − expected| ≥ 250 and ≥ 15 per 100k covered employment (ETA 539, 13 weeks
    earlier). Severity: Watch, Warning (z ≥ 6), Critical (z ≥ 10 or ≥ 100 per 100k).
- **Pandemic:** weeks ending 2020-03-14 to 2021-12-25 are excluded from baselines and from scoring.

## 3. Features and data-quality alerts

missing; estimated; exact repeat of the prior week (initial or continued); advance → revised revision ≥ 25%
and ≥ 250 claims; drop-then-rebound (down alert followed by an up alert within two weeks); continued-claims
robust z; initial-minus-continued divergence; state z minus the median z of the other states in its Census
division.

## 4. Context and tags

Context records are attached only if public on or before the release date: FEMA declarations (incident began
within 35 days before the week end), DOL footnotes, DOL state comments (about the prior week), WARN notices
(layoff start within 21 days before to 7 days after the week end, ≥ 250 workers) and official notices (window
± 2 weeks). Tags, in priority order:

1. *Reporting disruption or unusual filing pattern (needs review)*: official outage notice, missing,
   estimated, repeat or large revision, a down alert, or drop-then-rebound;
2. *Weather/disaster context*: FEMA declaration or DOL disaster footnote;
3. *Possible layoff wave*: WARN notice, or an up alert with a state comment citing layoffs;
4. *Unexplained*: none of the above. The brief then says that no corroborating layoff notice, disaster
   declaration or outage notice was found.

## 5. Briefs and verifier

Facts are typed records (state, week, release, value, unit, rendered text, source URL). Briefs are sentences
that cite fact IDs. The verifier fails a brief on unknown or mismatched fact IDs, uncited numbers or dates,
other state names, causal phrases not backed by a source that makes the same attribution, and accusatory
terms. Model output that fails is replaced by the template (fail closed).

## 6. Evaluation

- Labeled set (`data/labels/events.csv`, rules in `src/claims_radar/labels.py`): window = event start week
  to 4 weeks after the event end.
- Holiday controls: Thanksgiving week and the week after (and, separately, all major-holiday weeks), excluding
  state-weeks within 3 weeks of a labeled window or with disaster context.
- Metrics: alerts per week (bootstrap CI over weeks), holiday false alarms, event recall (Wilson CI), median
  delay, labeled-set precision, brief verifier failures, stress test, and SYNTHETIC backlogs (40 seeded
  state-weeks, 60% of claims moved to the next week).
- Run provenance: `reports/run_manifest.json`.
