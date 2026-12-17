"""Resource-adequacy risk: the distribution of the net margin.

A grid fails when available supply falls short of demand, not when demand
is merely high.  In February 2021 the failure was mainly on the supply side.
So the question GERT answers is about the margin:

    margin_t = available capacity_t - supply shock_t - load_t

* ``available capacity`` -- ERCOT's own Short-Term System Adequacy Report
  (``AvailCapGen``), hour by hour for the next seven days;
* ``load`` -- trajectories from GERT's uncertainty layer (``scenarios``);
* ``supply shock`` -- renewable forecast error plus *unplanned* thermal
  outages whose expected size grows in hard freezes.

Outputs per hour and for the whole window:

* LOLP  -- probability that the margin is negative;
* EUE   -- expected unserved energy, E[max(0, -margin)] summed over hours;
* P(margin < threshold) for operator-style reserve thresholds.

The supply-shock parameters below are **stated assumptions** with
illustrative defaults.  They are published with every result and are meant
to be re-estimated from the observatory's own archive of ERCOT wind/solar
forecast errors and outage reports as it accumulates.  The thresholds
approximate ERCOT's reserve-based alert levels; the margin here is not
ERCOT's Physical Responsive Capability, so they are comparisons, not
replicas of ERCOT's procedures.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Mapping, Sequence

import numpy as np

from observatory.scenarios import ar1_uniforms, sample_trajectories
from scipy import stats


@dataclass(frozen=True)
class SupplyAssumptions:
    wind_error_fraction: float = 0.15
    solar_error_fraction: float = 0.10
    forced_outage_base_mw: float = 1500.0
    forced_outage_sd_mw: float = 1000.0
    freeze_threshold_c: float = -2.0
    freeze_outage_mw_per_c2: float = 250.0
    shock_rho: float = 0.95
    label: str = "illustrative defaults; to be re-estimated from the archive"


DEFAULT_THRESHOLDS: dict[str, float] = {
    "eea_like_2500": 2500.0,
    "watch_like_3000": 3000.0,
}


@dataclass
class HourInputs:
    target_time: str
    available_capacity_mw: float
    load_quantiles: Mapping[float, float]
    wind_forecast_mw: float = 0.0
    solar_forecast_mw: float = 0.0
    temperature_c: float = float("nan")


@dataclass
class AdequacyResult:
    hours: list[dict] = field(default_factory=list)
    window: dict = field(default_factory=dict)
    assumptions: dict = field(default_factory=dict)


def expected_forced_outage(temperature_c: float, a: SupplyAssumptions) -> float:
    if not np.isfinite(temperature_c):
        return a.forced_outage_base_mw
    cold = max(0.0, a.freeze_threshold_c - temperature_c)
    return a.forced_outage_base_mw + a.freeze_outage_mw_per_c2 * cold**2


def simulate(
    hours: Sequence[HourInputs],
    assumptions: SupplyAssumptions = SupplyAssumptions(),
    thresholds: Mapping[str, float] = DEFAULT_THRESHOLDS,
    n_paths: int = 4000,
    load_rho: float = 0.9,
    seed: int = 0,
) -> AdequacyResult:
    if not hours:
        return AdequacyResult(assumptions=asdict(assumptions))
    loads = sample_trajectories(
        [h.load_quantiles for h in hours], n_paths=n_paths, rho=load_rho, seed=seed
    )
    rng = np.random.default_rng(seed + 1)
    # Renewable error: Gaussian, correlated over time.
    u = np.clip(ar1_uniforms(len(hours), n_paths, assumptions.shock_rho, rng), 1e-6, 1 - 1e-6)
    z = stats.norm.ppf(u)
    renewable_sd = np.array(
        [
            np.hypot(
                assumptions.wind_error_fraction * max(0.0, h.wind_forecast_mw),
                assumptions.solar_error_fraction * max(0.0, h.solar_forecast_mw),
            )
            for h in hours
        ]
    )
    renewable_shock = z * renewable_sd  # positive = less supply than forecast
    # Unplanned outages: lognormal-ish via a gamma with temperature-dependent mean.
    u2 = np.clip(ar1_uniforms(len(hours), n_paths, assumptions.shock_rho, rng), 1e-6, 1 - 1e-6)
    means = np.array([expected_forced_outage(h.temperature_c, assumptions) for h in hours])
    sd = assumptions.forced_outage_sd_mw
    shape = (means / sd) ** 2
    scale = sd**2 / means
    outages = stats.gamma.ppf(u2, a=shape, scale=scale)
    capacity = np.array([h.available_capacity_mw for h in hours])
    margin = capacity - renewable_shock - outages - loads  # (paths, hours)

    result = AdequacyResult(assumptions=asdict(assumptions))
    for i, h in enumerate(hours):
        column = margin[:, i]
        entry = {
            "target_time": h.target_time,
            "available_capacity_mw": round(h.available_capacity_mw, 1),
            "load_p50_mw": round(float(np.median(loads[:, i])), 1),
            "load_p99_mw": round(float(np.quantile(loads[:, i], 0.99)), 1),
            "margin_p50_mw": round(float(np.median(column)), 1),
            "margin_p01_mw": round(float(np.quantile(column, 0.01)), 1),
            "lolp": float(np.mean(column < 0)),
            "eue_mwh": round(float(np.mean(np.maximum(0.0, -column))), 3),
        }
        for name, level in thresholds.items():
            entry[f"p_below_{name}"] = float(np.mean(column < level))
        result.hours.append(entry)
    result.window = {
        "hours": len(hours),
        "start": hours[0].target_time,
        "end": hours[-1].target_time,
        "lole_hours": round(float(np.mean(np.sum(margin < 0, axis=1))), 4),
        "eue_mwh": round(float(np.mean(np.sum(np.maximum(0.0, -margin), axis=1))), 2),
        "p_any_shortfall": float(np.mean(np.any(margin < 0, axis=1))),
        **{
            f"p_any_below_{name}": float(np.mean(np.any(margin < level, axis=1)))
            for name, level in thresholds.items()
        },
        "tightest_hour": hours[int(np.argmin(np.median(margin, axis=0)))].target_time,
        "paths": n_paths,
    }
    return result
