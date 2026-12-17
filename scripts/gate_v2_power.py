"""How long does gate spec 2.0 take to decide, before any data is seen?

Simulates the anytime-valid coverage gate for models whose true coverage is
on target or off target, with the spec's own tolerances, block length and
alpha. Hours are drawn independently, which is optimistic; serially
correlated misses take longer to decide. Output: docs/evidence JSON plus a
Markdown table on stdout.

    python scripts/gate_v2_power.py --trials 200
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from observatory.gates import load_spec  # noqa: E402
from observatory.sequential import simulate_time_to_decision  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--trials", type=int, default=200)
    parser.add_argument("--max-days", type=int, default=1095)
    parser.add_argument("--out", default="evidence/gate_v2_power.json")
    args = parser.parse_args()
    spec, digest = load_spec()
    results = []
    for key, tolerance in spec["coverage_tolerance"].items():
        tau = float(key)
        for label, coverage in (("calibrated", tau), ("off by 2x tolerance", max(0.0, tau - 2 * float(tolerance)))):
            result = simulate_time_to_decision(
                tau, float(tolerance), coverage,
                block_hours=int(spec["block_hours"]), max_days=args.max_days,
                trials=args.trials, alpha=float(spec["alpha"]),
            )
            result["scenario"] = label
            results.append(result)
    payload = {"spec_version": spec["version"], "spec_sha256": digest, "assumption": "independent hours", "results": results}
    Path(args.out).write_text(json.dumps(payload, indent=1) + "\n")
    print("| quantile | tolerance | true coverage | pass | fail | undecided | median days to pass |")
    print("| --- | --- | --- | --- | --- | --- | --- |")
    for r in results:
        o = r["outcomes"]
        print(f"| q{round(r['tau']*100)} | ±{r['tolerance']} | {r['true_coverage']:.2f} ({r['scenario']}) | {o['pass']} | {o['fail']} | {o['undecided']} | {r['median_days_to_pass'] or '—'} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
