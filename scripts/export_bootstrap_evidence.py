"""Export the bootstrap evidence behind the README figures.

Reads the stored snapshots (no network) and writes
``evidence/observatory_bootstrap.json`` with:

* the monthly median of ERCOT day-ahead forecast error (actual - forecast);
* the 90-day holdout replayed hour by hour, as weekly coverage for the
  static model and for the model with ACI (24 h feedback delay).

Everything here is retrospective. It is illustration, not a gate.

    python scripts/export_bootstrap_evidence.py --data ledger-data
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from observatory.aci import QuantileTracker  # noqa: E402
from observatory.scoring import horizon_bucket  # noqa: E402
from observatory.snapshot import SnapshotStore  # noqa: E402
from observatory.timeutil import parse_utc  # noqa: E402
from observatory.train import build_rows, history_from_store  # noqa: E402
from observatory.uncertainty import UncertaintyLayer  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", default="ledger-data")
    parser.add_argument("--start", default="2023-01-01")
    parser.add_argument("--end", default="2026-12-09")
    parser.add_argument("--out", default="evidence/observatory_bootstrap.json")
    args = parser.parse_args()

    store = SnapshotStore(Path(args.data) / "snapshots")
    cached = history_from_store(args.start, args.end, store)
    if cached is None:
        raise SystemExit("snapshots for this range are not in the store; run observatory.train first")
    series, temperature, hashes = cached
    rows, actual = build_rows(series, temperature)

    monthly: dict[str, list[float]] = defaultdict(list)
    for row, value in zip(rows, actual):
        monthly[row.target_time[:7]].append(value - row.official_mw)
    drift = [
        {"month": month, "median_error_mw": round(float(np.median(v)), 1), "n": len(v)}
        for month, v in sorted(monthly.items())
    ]

    cutoff = parse_utc(rows[-1].target_time) - timedelta(days=90)
    train = [i for i, r in enumerate(rows) if parse_utc(r.target_time) <= cutoff]
    test = [i for i, r in enumerate(rows) if parse_utc(r.target_time) > cutoff]
    layer = UncertaintyLayer().fit([rows[i] for i in train], [actual[i] for i in train])

    tracker = QuantileTracker()
    pending: list[tuple[float, int, dict[float, float]]] = []
    static_hits: dict[float, list[bool]] = defaultdict(list)
    aci_hits: dict[float, list[bool]] = defaultdict(list)
    weeks: list[str] = []
    for i in test:
        row, value = rows[i], actual[i]
        now = parse_utc(row.target_time).timestamp()
        ready = [p for p in pending if p[0] <= now - 24 * 3600]
        pending = [p for p in pending if p[0] > now - 24 * 3600]
        for _, j, q in ready:
            for tau in layer.quantiles:
                tracker.update(tau, horizon_bucket(rows[j].horizon_h), q[tau], actual[j], rows[j].official_mw, rows[j].target_time)
        adaptive = layer.predict([row], tracker=tracker, extra_tail=())[0]
        static = layer.predict([row], extra_tail=())[0]
        for tau in layer.quantiles:
            static_hits[tau].append(value <= static[tau])
            aci_hits[tau].append(value <= adaptive[tau])
        weeks.append(row.target_time[:10])
        pending.append((now, i, adaptive))

    def weekly(hits: list[bool]) -> list[float]:
        arr = np.array(hits, dtype=float)
        return [round(float(arr[k : k + 168].mean()), 4) for k in range(0, len(arr) - 167, 168)]

    payload = {
        "kind": "retrospective illustration, not a gate",
        "window": {"train_end": rows[train[-1]].target_time, "holdout_start": rows[test[0]].target_time, "holdout_end": rows[test[-1]].target_time},
        "inputs": hashes,
        "monthly_forecast_error": drift,
        "holdout_weekly_coverage": {
            f"{tau:g}": {"static": weekly(static_hits[tau]), "aci": weekly(aci_hits[tau])}
            for tau in layer.quantiles
        },
        "holdout_overall": {
            f"{tau:g}": {
                "static": round(float(np.mean(static_hits[tau])), 4),
                "aci": round(float(np.mean(aci_hits[tau])), 4),
            }
            for tau in layer.quantiles
        },
        "week_starts": [weeks[k] for k in range(0, len(weeks) - 167, 168)],
    }
    Path(args.out).write_text(json.dumps(payload, indent=1) + "\n")
    print(json.dumps(payload["holdout_overall"], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
