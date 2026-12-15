"""Peaks-over-threshold tail model (generalized Pareto).

Empirical quantiles cannot go beyond the data.  Above a high threshold u,
excesses ``x - u`` are modelled with a generalized Pareto distribution
(Pickands-Balkema-de Haan), which lets GERT state a P99.9 and the size of
a 1-in-N-hours error with an explicit, inspectable tail shape ``xi``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np
from scipy import stats


@dataclass(frozen=True)
class TailModel:
    threshold: float
    threshold_quantile: float
    shape: float  # xi; > 0 heavy tail, 0 exponential, < 0 bounded
    scale: float
    n_excess: int

    @classmethod
    def fit(cls, values: Sequence[float], threshold_quantile: float = 0.95) -> "TailModel":
        arr = np.asarray(values, dtype=float)
        arr = arr[np.isfinite(arr)]
        threshold = float(np.quantile(arr, threshold_quantile))
        excess = arr[arr > threshold] - threshold
        if excess.size < 30:
            raise ValueError("need at least 30 exceedances to fit a GPD tail")
        shape, _, scale = stats.genpareto.fit(excess, floc=0.0)
        # Guard against implausible shapes from small samples.
        shape = float(np.clip(shape, -0.5, 0.5))
        return cls(threshold, threshold_quantile, shape, float(scale), int(excess.size))

    def quantile(self, tau: float) -> float:
        """Unconditional quantile at level tau >= threshold_quantile."""
        if tau <= self.threshold_quantile:
            raise ValueError("tau must be above the threshold quantile")
        p_exceed = 1.0 - self.threshold_quantile
        conditional = 1.0 - (1.0 - tau) / p_exceed
        return self.threshold + float(
            stats.genpareto.ppf(conditional, self.shape, loc=0.0, scale=self.scale)
        )

    def excess_between(self, tau_low: float, tau_high: float) -> float:
        """How much further out tau_high sits than tau_low (both in the tail)."""
        low = self.quantile(tau_low) if tau_low > self.threshold_quantile else self.threshold
        return max(0.0, self.quantile(tau_high) - low)

    def return_level(self, hours: float) -> float:
        """Level exceeded on average once every ``hours`` hours."""
        return self.quantile(1.0 - 1.0 / hours)

    def as_dict(self) -> dict:
        return {
            "threshold": round(self.threshold, 3),
            "threshold_quantile": self.threshold_quantile,
            "shape_xi": round(self.shape, 5),
            "scale": round(self.scale, 3),
            "n_excess": self.n_excess,
        }
