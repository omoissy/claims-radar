"""'What do we know?': context records and deterministic driver tags.

Context is never treated as a cause. A record is attached only if it was
public on or before the release date (no lookahead) and overlaps the claims
week. Tags come from fixed rules in this file, not from a model.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import pandas as pd

TAG_REPORTING = "Reporting disruption or unusual filing pattern (needs review)"
TAG_DISASTER = "Weather/disaster context"
TAG_LAYOFF = "Possible layoff wave"
TAG_UNEXPLAINED = "Unexplained"
TAG_ORDER = [TAG_REPORTING, TAG_DISASTER, TAG_LAYOFF, TAG_UNEXPLAINED]
NO_EVIDENCE = ("No corroborating layoff notice, disaster declaration or outage notice was found "
               "for this state and week.")


@dataclass
class ContextRecord:
    kind: str          # fema | dol_release_note | warn | official_notice | state_comment
    title: str
    url: str
    published: dt.date | None
    detail: str = ""


@dataclass
class Context:
    records: list[ContextRecord] = field(default_factory=list)


class ContextIndex:
    def __init__(self, fema: pd.DataFrame, warn: pd.DataFrame, notices: pd.DataFrame,
                 comments: pd.DataFrame, vint_notes: pd.DataFrame, cfg: dict):
        self.cfg = cfg["context"]
        self.fema = {s: g for s, g in fema.groupby("state")}
        self.warn = {s: g for s, g in warn.groupby("state")} if len(warn) else {}
        self.notices = {s: g for s, g in notices.groupby("state")}
        c = comments.copy()
        if len(c):
            c["release_date"] = pd.to_datetime(c["release_date"])
            c["week_ending"] = pd.to_datetime(c["week_ending"])
        self.comments = {s: g for s, g in c.groupby("state")} if len(c) else {}
        self.notes = vint_notes

    def lookup(self, state: str, week: pd.Timestamp, release: pd.Timestamp) -> Context:
        ctx = Context()
        c = self.cfg
        f = self.fema.get(state)
        if f is not None:
            m = f[(f["declaration_date"] <= release)
                  & (f["incident_begin"] <= week)
                  & (f["incident_begin"] >= week - pd.Timedelta(days=c["disaster_lookback_days"]))]
            for r in m.itertuples():
                ctx.records.append(ContextRecord(
                    "fema", f"FEMA {r.declaration_type}-{r.disaster_number}: {str(r.title).title()}",
                    r.source_url, r.declaration_date.date(),
                    f"incident began {r.incident_begin.date()}, declared {r.declaration_date.date()}"))
        key = (state, release)
        if key in self.notes:
            for note, url in self.notes[key]:
                ctx.records.append(ContextRecord("dol_release_note", f"DOL release footnote: {note}", url,
                                                 release.date()))
        w = self.warn.get(state)
        if w is not None:
            m = w[(w["received"] <= release) & (w["workers"] >= c["warn_min_workers"])
                  & (w["layoff_start"] >= week - pd.Timedelta(days=c["warn_before_days"]))
                  & (w["layoff_start"] <= week + pd.Timedelta(days=c["warn_after_days"]))]
            for r in m.itertuples():
                ctx.records.append(ContextRecord(
                    "warn", f"WARN notice: {r.company} ({int(r.workers)} workers)", r.source_url,
                    r.received.date(), f"layoff start {r.layoff_start.date()}, {r.layoff_type}"))
        n = self.notices.get(state)
        if n is not None:
            pad = pd.Timedelta(weeks=c["notice_pad_weeks"])
            end = n["end_date"].fillna(pd.Timestamp.max.normalize())
            m = n[(n["published_date"] <= release) & (n["start_date"] - pad <= week) & (end + pad >= week)]
            for r in m.itertuples():
                ctx.records.append(ContextRecord("official_notice", f"{r.publisher}: {r.title}",
                                                 r.source_url, r.published_date.date(),
                                                 f"published {r.published_date.date()}"))
        cm = self.comments.get(state)
        if cm is not None:
            m = cm[cm["release_date"] == release]
            for r in m.itertuples():
                if r.comment and r.comment.strip().lower().rstrip(". 0123456789") != "no comment":
                    ctx.records.append(ContextRecord(
                        "state_comment", f"State comment on week ending {pd.Timestamp(r.week_ending).date()} "
                        f"(change {int(r.change):+,})", r.source_url, release.date(), r.comment.strip()))
        return ctx


def release_notes(vint: pd.DataFrame) -> dict:
    """(state, release) -> [(event_note, url)] for DOL footnotes like 'Affected by Hurricane Irma'."""
    v = vint[vint["event_note"].notna()].drop_duplicates(["state", "release_date", "event_note"])
    out: dict = {}
    for r in v.itertuples():
        out.setdefault((r.state, pd.Timestamp(r.release_date)), []).append((r.event_note, r.source_url))
    return out


def tags_for(row: dict, ctx: Context) -> list[str]:
    kinds = {r.kind for r in ctx.records}
    dq = set(filter(None, str(row.get("dq_flags") or "").split(",")))
    tags = []
    if ("official_notice" in kinds or dq & {"missing", "estimated", "repeat_of_prior_week",
                                          "cw_repeat_of_prior_week", "large_revision"}
            or row.get("radar_alert") == "down" or row.get("drop_rebound")):
        tags.append(TAG_REPORTING)
    if kinds & {"fema", "dol_release_note"}:
        tags.append(TAG_DISASTER)
    comment_layoff = any(r.kind == "state_comment" and "layoff" in r.detail.lower()
                         and not r.detail.lower().startswith("fewer") for r in ctx.records)
    if "warn" in kinds or (comment_layoff and row.get("radar_alert") == "up"):
        tags.append(TAG_LAYOFF)
    if not tags:
        tags.append(TAG_UNEXPLAINED)
    return tags
