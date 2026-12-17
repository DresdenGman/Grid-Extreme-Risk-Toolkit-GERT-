"""Temporally coherent load trajectories from marginal quantiles.

Gap energy, the longest run above capacity and "how many hours in a row"
are properties of trajectories, not of hourly quantiles.  We draw
trajectories with a Gaussian copula: an AR(1) latent process with lag-one
correlation ``rho`` is mapped through each hour's own predictive
distribution (piecewise-linear between served quantiles, extended to the
tails), so each hour keeps its marginal while hours move together.
"""

from __future__ import annotations

from typing import Mapping, Sequence

import numpy as np
from scipy import stats


def inverse_cdf(quantiles: Mapping[float, float], u: np.ndarray) -> np.ndarray:
    """Piecewise-linear quantile function through the served quantiles.

    Below the lowest and above the highest level the curve is extended with
    the slope of the outermost segment (a conservative linear tail).
    """
    levels = np.array(sorted(quantiles))
    values = np.array([quantiles[level] for level in levels])
    if levels.size == 1:
        return np.full_like(u, values[0], dtype=float)
    # GERT serves the centre and the upper tail.  Mirror the upper spread
    # around the lowest served level to obtain a lower side (a symmetric
    # assumption that only matters for the low half of each marginal).
    if levels[0] >= 0.5:
        center_level, center_value = levels[0], values[0]
        mirror_levels = 2 * center_level - levels[1:][::-1]
        mirror_values = 2 * center_value - values[1:][::-1]
        keep = mirror_levels > 0
        levels = np.concatenate([mirror_levels[keep], levels])
        values = np.concatenate([mirror_values[keep], values])
    out = np.interp(u, levels, values)
    low_slope = (values[1] - values[0]) / (levels[1] - levels[0])
    high_slope = (values[-1] - values[-2]) / (levels[-1] - levels[-2])
    out = np.where(u < levels[0], values[0] - (levels[0] - u) * low_slope, out)
    out = np.where(u > levels[-1], values[-1] + (u - levels[-1]) * high_slope, out)
    return out


def ar1_uniforms(n_hours: int, n_paths: int, rho: float, rng: np.random.Generator) -> np.ndarray:
    z = np.empty((n_paths, n_hours))
    z[:, 0] = rng.standard_normal(n_paths)
    innovation = np.sqrt(max(1e-12, 1.0 - rho**2))
    for t in range(1, n_hours):
        z[:, t] = rho * z[:, t - 1] + innovation * rng.standard_normal(n_paths)
    return stats.norm.cdf(z)


def sample_trajectories(
    hourly_quantiles: Sequence[Mapping[float, float]],
    n_paths: int = 2000,
    rho: float = 0.9,
    seed: int = 0,
) -> np.ndarray:
    """Return an array (n_paths, n_hours) of load trajectories in MW."""
    rng = np.random.default_rng(seed)
    u = ar1_uniforms(len(hourly_quantiles), n_paths, rho, rng)
    u = np.clip(u, 1e-4, 1 - 1e-4)
    columns = [inverse_cdf(q, u[:, i]) for i, q in enumerate(hourly_quantiles)]
    return np.column_stack(columns)


def estimate_rho(residuals: Sequence[float]) -> float:
    """Lag-one autocorrelation of an hourly residual series (normal scores)."""
    arr = np.asarray(residuals, dtype=float)
    arr = arr[np.isfinite(arr)]
    if arr.size < 3:
        return 0.0
    ranks = stats.rankdata(arr) / (arr.size + 1)
    z = stats.norm.ppf(ranks)
    return float(np.clip(np.corrcoef(z[:-1], z[1:])[0, 1], -0.99, 0.99))
