"""How often would a perfectly calibrated model pass the v1.4 coverage gates?

Simulates 96-hour evaluation windows for a model whose probability integral
transform values are exactly Uniform(0, 1), then applies the predeclared gate
(absolute coverage error <= 0.03 at Q50, Q90, Q95 and Q99). The four coverage
counts come from the same hours, so they are nested and evaluated jointly.

The independent-hours case is the optimistic one. An AR(1) latent Gaussian
series is also reported to show how serial dependence lowers the pass rate;
the rho values are illustrative, not estimated from ERCOT data.

This is a planning aid, not a result about any trained candidate.

    python scripts/gate_power_simulation.py
"""

from __future__ import annotations

import json

import numpy as np
from scipy.stats import binom, norm

HOURS = 96
QUANTILES = np.array([0.50, 0.90, 0.95, 0.99])
TOLERANCE = 0.03
SEED = 0


def _pass_rate(pit: np.ndarray) -> float:
    coverage = np.stack([(pit <= q).mean(axis=1) for q in QUANTILES], axis=1)
    passed = np.abs(coverage - QUANTILES) <= TOLERANCE + 1e-12
    return float(passed.all(axis=1).mean())


def main(windows: int = 400_000, ar_windows: int = 100_000) -> dict:
    rng = np.random.default_rng(SEED)

    marginals = {}
    for q in QUANTILES:
        k = np.arange(HOURS + 1)
        ok = np.abs(k / HOURS - q) <= TOLERANCE + 1e-12
        marginals[f"q{round(q * 100)}"] = float(binom.pmf(k[ok], HOURS, q).sum())

    independent = _pass_rate(rng.random((windows, HOURS)))

    autocorrelated = {}
    for rho in (0.5, 0.8, 0.9):
        z = np.empty((ar_windows, HOURS))
        z[:, 0] = rng.standard_normal(ar_windows)
        shocks = rng.standard_normal((ar_windows, HOURS)) * np.sqrt(1 - rho**2)
        for t in range(1, HOURS):
            z[:, t] = rho * z[:, t - 1] + shocks[:, t]
        autocorrelated[str(rho)] = _pass_rate(norm.cdf(z))

    return {
        "hours": HOURS,
        "tolerance": TOLERANCE,
        "per_quantile_pass_probability_exact": marginals,
        "product_of_marginals": float(np.prod(list(marginals.values()))),
        "joint_pass_rate_independent_hours": independent,
        "joint_pass_rate_ar1_latent": autocorrelated,
        "simulated_windows": {"independent": windows, "ar1_each": ar_windows},
        "seed": SEED,
    }


if __name__ == "__main__":
    print(json.dumps(main(), indent=2))
