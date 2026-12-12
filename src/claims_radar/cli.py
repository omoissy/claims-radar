"""Command line: claims-radar demo | refresh | labels."""
from __future__ import annotations

import argparse
import json


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="claims-radar", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("demo", help="offline replay from data/sample (no network)")
    d.add_argument("--synthetic", type=int, default=40, help="number of SYNTHETIC backlog cases")
    d.add_argument("--model", default=None,
                   help="optional local model id for brief wording, e.g. Qwen/Qwen2.5-0.5B-Instruct")
    sub.add_parser("refresh", help="pull live data from DOL, OpenFEMA and WA ESD into data/sample")
    sub.add_parser("labels", help="rebuild data/labels/events.csv from the labeling rules")
    a = p.parse_args(argv)
    if a.cmd == "refresh":
        from .build import refresh
        refresh()
    elif a.cmd == "labels":
        from .labels import write
        print(f"{len(write())} labeled events written")
    else:
        from .pipeline import run
        res = run(synthetic_n=a.synthetic, model=a.model)
        m = res["summary"]["methods"]
        print(json.dumps({k: {"alerts_per_week": round(v["alerts_per_week_mean"], 2),
                              "thanksgiving_false_alarms": v["thanksgiving_false_alarms"],
                              "events_detected": f"{v['events_detected']}/{v['events']}"}
                          for k, v in m.items()}, indent=2))
        print("report: reports/claims_radar_report.html")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
