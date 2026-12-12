"""Download and parse archived DOL "Unemployment Insurance Weekly Claims" news releases.

Each weekly release is a point-in-time snapshot ("vintage"). It contains:

* the *advance* state initial claims for the latest week and advance insured
  unemployment (continued weeks claimed) for the week before, reported on the
  ETA 538 by the state that is liable for the benefits; and
* the *revised* state figures for the prior week, reported on the ETA 539 by
  the claimant's state of residence.

DOL notes that advance figures are not directly comparable to the prior-week
figures because the two reports assign claims to states differently. We keep
them in separate rows tagged `advance` / `revised` and never difference them
naively.

Archive index: https://oui.doleta.gov/unemploy/claims_arch.asp (POST form).
"""
from __future__ import annotations

import datetime as dt
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

ARCHIVE_FORM = "https://oui.doleta.gov/unemploy/archive.asp"
BASE = "https://oui.doleta.gov"
LATEST = "https://www.dol.gov/ui/data.pdf"
UA = {"User-Agent": "claims-radar/0.1 (+https://github.com/omoissy/claims-radar)"}

STATE_NAMES = {
    "Alabama": "AL", "Alaska": "AK", "Arizona": "AZ", "Arkansas": "AR", "California": "CA",
    "Colorado": "CO", "Connecticut": "CT", "Delaware": "DE", "District of Columbia": "DC",
    "Florida": "FL", "Georgia": "GA", "Hawaii": "HI", "Idaho": "ID", "Illinois": "IL",
    "Indiana": "IN", "Iowa": "IA", "Kansas": "KS", "Kentucky": "KY", "Louisiana": "LA",
    "Maine": "ME", "Maryland": "MD", "Massachusetts": "MA", "Michigan": "MI", "Minnesota": "MN",
    "Mississippi": "MS", "Missouri": "MO", "Montana": "MT", "Nebraska": "NE", "Nevada": "NV",
    "New Hampshire": "NH", "New Jersey": "NJ", "New Mexico": "NM", "New York": "NY",
    "North Carolina": "NC", "North Dakota": "ND", "Ohio": "OH", "Oklahoma": "OK", "Oregon": "OR",
    "Pennsylvania": "PA", "Puerto Rico": "PR", "Rhode Island": "RI", "South Carolina": "SC",
    "South Dakota": "SD", "Tennessee": "TN", "Texas": "TX", "Utah": "UT", "Vermont": "VT",
    "Virgin Islands": "VI", "Virginia": "VA", "Washington": "WA", "West Virginia": "WV",
    "Wisconsin": "WI", "Wyoming": "WY",
}
MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], start=1)}

_NUM = r"\(?-?[\d,]+\)?"


@dataclass(frozen=True)
class ReleaseRow:
    release_date: dt.date
    state: str
    week_ending: dt.date
    metric: str          # "initial_claims" | "continued_claims"
    status: str          # "advance" | "revised"
    value: int | None
    source_url: str
    source_table: str
    estimate_note: str | None = None
    event_note: str | None = None


def list_release_urls(year: int, session=None) -> list[str]:
    """Return archived release PDF URLs for a year, in publication order."""
    import requests

    s = session or requests.Session()
    r = s.post(ARCHIVE_FORM, data={"report": "press", "year": str(year), "submit": "Submit"},
               headers=UA, timeout=60)
    r.raise_for_status()
    links = re.findall(r'href="(/press/\d{4}/\d{6}\.pdf)"', r.text)
    seen, out = set(), []
    for link in links:
        if link not in seen:
            seen.add(link)
            out.append(BASE + link)
    return out


def archive_url(release: dt.date) -> str:
    """Canonical archive URL of a weekly release PDF."""
    return f"{BASE}/press/{release.year}/{release:%m%d%y}.pdf"


def release_date_from_url(url: str) -> dt.date:
    m = re.search(r"/(\d{2})(\d{2})(\d{2})\.pdf$", url)
    if not m:
        raise ValueError(f"unrecognised release url: {url}")
    mm, dd, yy = (int(x) for x in m.groups())
    return dt.date(2000 + yy, mm, dd)


def download_year(year: int, dest: Path, pause: float = 0.5) -> list[Path]:
    import requests

    dest.mkdir(parents=True, exist_ok=True)
    s = requests.Session()
    paths = []
    for url in list_release_urls(year, s):
        p = dest / f"{release_date_from_url(url).isoformat()}.pdf"
        if not p.exists() or p.stat().st_size < 10_000:
            r = s.get(url, headers=UA, timeout=120)
            if r.status_code != 200 or not r.content.startswith(b"%PDF"):
                print(f"skip {url}: HTTP {r.status_code}")
                continue
            p.write_bytes(r.content)
            time.sleep(pause)
        paths.append(p)
    return paths


def pdf_to_text(path: Path) -> str:
    if shutil.which("pdftotext") is None:
        raise RuntimeError("pdftotext (poppler-utils) is required to parse release PDFs")
    return subprocess.run(["pdftotext", "-layout", str(path), "-"], check=True,
                          capture_output=True, text=True).stdout


def _to_int(tok: str) -> int | None:
    tok = tok.strip().replace(",", "")
    if tok in {"", "-", "N/A", "NA"}:
        return None
    neg = tok.startswith("(") and tok.endswith(")")
    tok = tok.strip("()")
    try:
        v = int(tok)
    except ValueError:
        return None
    return -v if neg else v


def _parse_week(text: str, release: dt.date) -> dt.date | None:
    m = re.search(r"(January|February|March|April|May|June|July|August|September|October|"
                  r"November|December)\s+(\d{1,2})", text, re.I)
    if not m:
        return None
    month, day = MONTHS[m.group(1).lower()], int(m.group(2))
    year = release.year if month <= release.month else release.year - 1
    return dt.date(year, month, day)


def _state_line(line: str):
    """Return (state, number tokens, estimate marker) for a table row.

    Leading asterisks mark estimates. Older releases use "*" for a state staff
    estimate and "**" for an OUI (federal) staff estimate; recent releases use
    "*" for an OUI estimate. We record the raw marker and resolve it against the
    footnote printed in the same release.
    """
    stripped = line.lstrip()
    marker = re.match(r"^\*+", stripped)
    mark = marker.group(0) if marker else ""
    body = stripped[len(mark):].lstrip()
    for name in sorted(STATE_NAMES, key=len, reverse=True):
        m = re.match(re.escape(name) + r"([A-Z*]{0,3})[\s]", body)
        if m:
            rest = body[m.end():]
            nums = re.findall(_NUM, rest)
            return STATE_NAMES[name], nums, (mark + m.group(1))
    return None, [], ""


def _estimate_footnotes(text: str) -> dict[str, str]:
    """Footnote markers printed under the advance table.

    "*" / "**" -> "Denotes <who> estimate"; a capital letter -> "Affected by <event>"
    (e.g. "H Affected by Hurricane Harvey." in September 2017 releases).
    """
    notes = {}
    for m in re.finditer(r"^\s*(\*+)\s*Denotes\s+(.+?)\.?\s*$", text, re.M):
        notes[m.group(1)] = m.group(2).strip()
    for m in re.finditer(r"^\s*([A-Z])\s*\n?\s*(Affected by [^\n]+?)\.?\s*$", text, re.M):
        notes[m.group(1)] = m.group(2).strip()
    return notes


def _split_marker(mark: str, notes: dict[str, str]) -> tuple[str | None, str | None]:
    """Return (estimate_note, event_note) for a raw row marker like '*I'."""
    stars = "".join(ch for ch in mark if ch == "*")
    letters = [ch for ch in mark if ch.isalpha()]
    est = (notes.get(stars) or "estimate") if stars else None
    events = [notes[ch] for ch in letters if ch in notes]
    return est, ("; ".join(events) or None)


def parse_release_text(text: str, release: dt.date, source_url: str) -> list[ReleaseRow]:
    """Parse the advance-state table and the revised prior-week state table."""
    rows: list[ReleaseRow] = []
    lines = text.splitlines()
    notes = _estimate_footnotes(text)

    # --- advance table ---------------------------------------------------
    try:
        start = next(i for i, l in enumerate(lines) if "Advance State Claims" in l)
    except StopIteration:
        start = None
    if start is not None:
        header = " ".join(lines[start:start + 4])
        parts = re.split(r"Insured Unemployment For Week Ended", header, flags=re.I)
        ic_week = _parse_week(parts[0].split("Week Ended", 1)[-1], release)
        cw_week = _parse_week(parts[1], release) if len(parts) > 1 else None
        for line in lines[start + 1:start + 75]:
            if line.strip().startswith(("US Total", "U.S. Total", "Total")) or "Note:" in line:
                break
            st, nums, mark = _state_line(line)
            if not st or len(nums) < 5:
                continue
            vals = [_to_int(n) for n in nums[:6]]
            if len(nums) == 5:
                # The change column is blank when advance equals prior week
                # (seen e.g. for continued claims in some releases).
                vals = vals[:3] + [vals[3], vals[4], None]
            est_note, event_note = _split_marker(mark, notes)
            status = "estimated" if est_note else "advance"
            for metric, week, adv, prior in (
                ("initial_claims", ic_week, vals[0], vals[1]),
                ("continued_claims", cw_week, vals[3], vals[4]),
            ):
                if week is None:
                    continue
                rows.append(ReleaseRow(release, st, week, metric, status, adv, source_url,
                                       "advance_state_claims", est_note, event_note))
                # "Prior Wk" in the advance table is the revised (ETA 539) value
                # for the previous week; keep it as a revised observation.
                rows.append(ReleaseRow(release, st, week - dt.timedelta(days=7), metric,
                                       "revised", prior, source_url, "advance_state_claims_prior"))
    rows.extend(_parse_revised_table(lines, release, source_url, have_advance=start is not None))
    return rows


def _parse_revised_table(lines: list[str], release: dt.date, source_url: str,
                         have_advance: bool) -> list[ReleaseRow]:
    """Parse the 'STATE NAME' table of revised prior-week state data.

    Only used when the release has no advance table (early 2014-2015 archive
    files) so that each (release, state, week, metric) appears once.
    """
    if have_advance:
        return []
    try:
        start = next(i for i, l in enumerate(lines) if "INITIAL CLAIMS FILED DURING WEEK ENDED" in l)
    except StopIteration:
        return []
    header = " ".join(lines[start:start + 3])
    weeks = re.findall(r"(JANUARY|FEBRUARY|MARCH|APRIL|MAY|JUNE|JULY|AUGUST|SEPTEMBER|OCTOBER|"
                       r"NOVEMBER|DECEMBER)\s+(\d{1,2})", header)
    if len(weeks) < 2:
        return []
    ic_week = _parse_week(" ".join(weeks[0]), release)
    cw_week = _parse_week(" ".join(weeks[1]), release)
    out = []
    for line in lines[start + 3:start + 90]:
        st, nums, _ = _state_line(line)
        if not st:
            continue
        if len(nums) < 7:
            continue
        ic, cw = _to_int(nums[0]), _to_int(nums[5])
        out.append(ReleaseRow(release, st, ic_week, "initial_claims", "revised", ic, source_url,
                              "state_detail_revised"))
        out.append(ReleaseRow(release, st, cw_week, "continued_claims", "revised", cw, source_url,
                              "state_detail_revised"))
    return out


def parse_release_comments(text: str, release: dt.date, source_url: str) -> list[dict]:
    """State-supplied comments on large weekly changes (official agency context)."""
    out = []
    m = re.search(r"STATES WITH AN INCREASE OF MORE THAN 1,000(.*?)TECHNICAL NOTES", text, re.S)
    if not m:
        return out
    block = m.group(1)
    week = _parse_week(text[max(0, m.start() - 200):m.start()], release)
    cur = None
    for raw in block.splitlines():
        line = raw.strip()
        mm = re.match(r"^([A-Z]{2})\s+([+-][\d,]+)\s*(.*)$", line)
        if mm:
            if cur:
                out.append(cur)
            cur = {"release_date": release, "state": mm.group(1),
                   "change": _to_int(mm.group(2).replace("+", "")),
                   "comment": mm.group(3).strip(), "week_ending": week, "source_url": source_url}
        elif cur and line and not line.startswith(("State", "STATES")):
            cur["comment"] = (cur["comment"] + " " + line).strip()
    if cur:
        out.append(cur)
    return out
