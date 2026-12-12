"""OpenFEMA disaster declarations (public domain, no key required).

API: https://www.fema.gov/api/open/v2/DisasterDeclarationsSummaries
Terms: https://www.fema.gov/about/openfema/terms-conditions
One row per (disaster number, state). Declaration date matters for replay:
a declaration is only usable as context on or after the date FEMA made it.
"""
from __future__ import annotations

import pandas as pd

API = "https://www.fema.gov/api/open/v2/DisasterDeclarationsSummaries"
FIELDS = ["disasterNumber", "state", "declarationType", "declarationDate", "incidentType",
          "declarationTitle", "incidentBeginDate", "incidentEndDate", "designatedArea",
          "ihProgramDeclared", "iaProgramDeclared"]
INCIDENTS = ["Hurricane", "Severe Storm", "Flood", "Fire", "Tornado", "Severe Ice Storm",
             "Winter Storm", "Coastal Storm", "Typhoon", "Snowstorm", "Earthquake", "Mud/Landslide",
             "Tropical Storm"]


def fetch_declarations(since: str = "2010-01-01", page: int = 10000) -> pd.DataFrame:
    import requests

    flt = (f"declarationDate ge '{since}T00:00:00.000Z' and "
           "(declarationType eq 'DR' or declarationType eq 'EM')")
    rows, skip = [], 0
    while True:
        r = requests.get(API, params={"$filter": flt, "$select": ",".join(FIELDS),
                                      "$top": page, "$skip": skip, "$format": "json"}, timeout=120)
        r.raise_for_status()
        batch = r.json().get("DisasterDeclarationsSummaries", [])
        rows.extend(batch)
        if len(batch) < page:
            break
        skip += page
    return summarize(pd.DataFrame(rows))


def summarize(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    df = df[df["incidentType"].isin(INCIDENTS)].copy()
    for c in ("declarationDate", "incidentBeginDate", "incidentEndDate"):
        df[c] = pd.to_datetime(df[c], utc=True).dt.tz_convert(None).dt.normalize()
    out = (df.groupby(["disasterNumber", "state"], as_index=False)
             .agg(declaration_type=("declarationType", "first"),
                  declaration_date=("declarationDate", "min"),
                  incident_type=("incidentType", "first"),
                  title=("declarationTitle", "first"),
                  incident_begin=("incidentBeginDate", "min"),
                  incident_end=("incidentEndDate", "max"),
                  designated_areas=("designatedArea", "nunique"),
                  individual_assistance=("ihProgramDeclared", "max")))
    out = out.rename(columns={"disasterNumber": "disaster_number"})
    out["source_url"] = ("https://www.fema.gov/disaster/" + out["disaster_number"].astype(str))
    return out.sort_values(["declaration_date", "state"]).reset_index(drop=True)
