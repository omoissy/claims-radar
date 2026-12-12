"""Load the frozen detection settings."""
from __future__ import annotations

import hashlib
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config" / "radar.toml"
SAMPLE_DIR = ROOT / "data" / "sample"
LABELS_PATH = ROOT / "data" / "labels" / "events.csv"
WAREHOUSE = ROOT / "data" / "warehouse" / "claims_radar.duckdb"
REPORTS = ROOT / "reports"


def load(path: Path = CONFIG_PATH) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)


def config_hash(path: Path = CONFIG_PATH) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]
