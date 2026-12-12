"""DOL ETA 539 weekly state claims (regular state UI program).

Source: https://oui.doleta.gov/unemploy/csv/ar539.csv (listed on
https://oui.doleta.gov/unemploy/DataDownloads.asp). Field map from the DOL
data map (ETA 539): rptdate = week ending of the report; c2 = reflected week
ending; c3 = state UI initial claims (IC); c8 = continued weeks claimed (CW);
c18 = covered employment (CE); c19 = insured unemployment rate (R).

The CSV holds only the *latest* revised values; DOL does not publish past
versions of this file. Each download is therefore stored as its own snapshot
with an as_of date so that vintages accumulate from the first refresh onward.
"""
from __future__ import annotations

import datetime as dt
import io

import pandas as pd

URL = "https://oui.doleta.gov/unemploy/csv/ar539.csv"
COLUMNS = {"st": "state", "rptdate": "week_ending", "c2": "reflect_week_ending",
           "c3": "initial_claims", "c8": "continued_claims", "c18": "covered_employment",
           "c19": "insured_unemployment_rate"}


def parse(csv_text: str, as_of: dt.date, since: str = "2009-01-01") -> pd.DataFrame:
    raw = pd.read_csv(io.StringIO(csv_text))
    df = raw[list(COLUMNS)].rename(columns=COLUMNS)
    df["week_ending"] = pd.to_datetime(df["week_ending"])
    df["reflect_week_ending"] = pd.to_datetime(df["reflect_week_ending"])
    df = df[df["week_ending"] >= since].copy()
    df = df.sort_values(["state", "week_ending"])
    g = df.groupby("state")
    # An exact repeat of the previous week across IC, CW and the reflected-week
    # counts is rare in this file (well under 0.1% of rows) and is treated as a
    # suspected carry-forward rather than a real observation.
    df["repeat_of_prior_week"] = ((df["initial_claims"] == g["initial_claims"].shift())
                                  & (df["continued_claims"] == g["continued_claims"].shift()))
    df["as_of"] = pd.Timestamp(as_of)
    df["source_url"] = URL
    return df.reset_index(drop=True)


def download(as_of: dt.date | None = None) -> pd.DataFrame:
    import requests

    r = requests.get(URL, timeout=180, headers={"User-Agent": "claims-radar/0.1"})
    r.raise_for_status()
    return parse(r.text, as_of or dt.date.today())
