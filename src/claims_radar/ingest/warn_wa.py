"""Washington State ESD WARN database (public records; official state source).

https://fortress.wa.gov/esd/file/warn/Public/SearchWARN.aspx is an ASP.NET
grid. We submit its company search form and read the result table. WARN
notices are context only: a notice says an employer *plans* a layoff on a date;
it does not say how many people filed UI claims or when.
"""
from __future__ import annotations

import re
from html import unescape

import pandas as pd

URL = "https://fortress.wa.gov/esd/file/warn/Public/SearchWARN.aspx"
UA = {"User-Agent": "Mozilla/5.0 (claims-radar; +https://github.com/omoissy/claims-radar)"}


def _hidden(html: str) -> dict[str, str]:
    return {m.group(1): unescape(m.group(2)) for m in re.finditer(
        r'<input type="hidden" name="([^"]+)" id="[^"]*" value="([^"]*)"', html)}


def _rows(html: str) -> list[list[str]]:
    start = html.find('id="ucPSW_gvMain"')
    if start < 0:
        return []
    out = []
    for tr in re.findall(r"<tr[^>]*>([\s\S]*?)</tr>", html[start:]):
        cells = [re.sub(r"<[^>]+>", " ", c) for c in re.findall(r"<td[^>]*>([\s\S]*?)</td>", tr)]
        cells = [re.sub(r"\s+", " ", unescape(c)).strip() for c in cells]
        if len(cells) >= 7 and re.match(r"\d{1,2}/\d{1,2}/\d{4}", cells[6] or ""):
            out.append(cells[:7])
    return out


COLS = ["company", "location", "layoff_start", "workers", "closure_or_layoff", "layoff_type",
        "received"]


def _frame(rows: list[list[str]]) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=COLS)
    if df.empty:
        return df
    df["workers"] = pd.to_numeric(df["workers"].str.replace(",", ""), errors="coerce")
    for c in ("layoff_start", "received"):
        df[c] = pd.to_datetime(df[c], format="%m/%d/%Y", errors="coerce")
    df["state"] = "WA"
    df["source_url"] = URL
    return df.drop_duplicates().reset_index(drop=True)


def fetch_all(max_pages: int = 400, stop_before: str = "2013-01-01") -> pd.DataFrame:
    """Page through the whole database (newest received first)."""
    import requests

    s = requests.Session()
    r = s.get(URL, headers=UA, timeout=60)
    r.raise_for_status()
    rows = _rows(r.text)
    for page in range(2, max_pages + 1):
        form = _hidden(r.text)
        form.update({"__EVENTTARGET": "ucPSW$gvMain", "__EVENTARGUMENT": "Page$" + str(page)})
        r = s.post(URL, data=form, headers=UA, timeout=60)
        if r.status_code != 200:
            break
        batch = _rows(r.text)
        if not batch:
            break
        rows.extend(batch)
        last = pd.to_datetime(batch[-1][6], format="%m/%d/%Y", errors="coerce")
        if pd.notna(last) and last < pd.Timestamp(stop_before):
            break
    return _frame(rows)


def search_company(name: str) -> pd.DataFrame:
    import requests

    s = requests.Session()
    first = s.get(URL, headers=UA, timeout=60)
    first.raise_for_status()
    form = _hidden(first.text)
    form.update({"ucPSW$txtSearch": name, "ucPSW$btnSearchCompany": "Search"})
    r = s.post(URL, data=form, headers=UA, timeout=60)
    r.raise_for_status()
    df = pd.DataFrame(_rows(r.text), columns=["company", "location", "layoff_start", "workers",
                                              "closure_or_layoff", "layoff_type", "received"])
    if df.empty:
        return df
    df["workers"] = pd.to_numeric(df["workers"].str.replace(",", ""), errors="coerce")
    for c in ("layoff_start", "received"):
        df[c] = pd.to_datetime(df[c], format="%m/%d/%Y", errors="coerce")
    df["state"] = "WA"
    df["source_url"] = URL
    return df
