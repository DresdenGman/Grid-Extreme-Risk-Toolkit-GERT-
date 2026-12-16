"""Proper scoring of ledger forecasts against ledger observations.

Everything here is a pure function of ledger records, so any reader can
recompute every published number from the ledger alone.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

import numpy as np

HORIZON_BUCKETS: tuple[tuple[float, float, str], ...] = (
    (0.0, 6.0, "0-6h"),
    (6.0, 24.0, "6-24h"),
    (24.0, 48.0, "24-48h"),
    (48.0, 96.0, "48-96h"),
    (96.0, 168.0, "96-168h"),
)


def horizon_bucket(hours: float) -> str:
    for low, high, label in HORIZON_BUCKETS:
        if low < hours <= high:
            return label
    return ">168h" if hours > 168 else "0h"


def pinball(y: float | np.ndarray, q: float | np.ndarray, tau: float) -> np.ndarray:
    diff = np.asarray(y, dtype=float) - np.asarray(q, dtype=float)
    return np.maximum(tau * diff, (tau - 1.0) * diff)


@dataclass(frozen=True)
class ScoredQuantile:
    issuer: str
    model_id: str
    region: str
    target_time: str
    issued_at: str
    horizon_h: float
    bucket: str
    tau: float
    forecast: float
    observed: float

    @property
    def hit(self) -> bool:
        return self.observed <= self.forecast

    @property
    def loss(self) -> float:
        return float(pinball(self.observed, self.forecast, self.tau))


def join(
    forecasts: Iterable[Mapping[str, Any]],
    observations: Mapping[str, float],
) -> list[ScoredQuantile]:
    rows: list[ScoredQuantile] = []
    for record in forecasts:
        observed = observations.get(record["target_time"])
        if observed is None:
            continue
        for key, value in record["quantiles"].items():
            rows.append(
                ScoredQuantile(
                    issuer=record["issuer"],
                    model_id=record["model_id"],
                    region=record["region"],
                    target_time=record["target_time"],
                    issued_at=record["issued_at"],
                    horizon_h=float(record["horizon_h"]),
                    bucket=horizon_bucket(float(record["horizon_h"])),
                    tau=float(key),
                    forecast=float(value),
                    observed=float(observed),
                )
            )
    return rows


def longest_run(flags: Sequence[bool]) -> int:
    best = current = 0
    for flag in flags:
        current = current + 1 if flag else 0
        best = max(best, current)
    return best


def summarize(
    rows: Sequence[ScoredQuantile],
    reference_issuer: str | None = None,
) -> list[dict[str, Any]]:
    """Per (issuer, model, bucket, tau): coverage, pinball, exceedance runs,
    and pinball skill against ``reference_issuer`` on exactly matched
    (target_time, issued_at bucket, tau) pairs."""
    groups: dict[tuple[str, str, str, float], list[ScoredQuantile]] = defaultdict(list)
    for row in rows:
        groups[(row.issuer, row.model_id, row.bucket, row.tau)].append(row)

    reference: dict[tuple[str, str, float], float] = {}
    if reference_issuer:
        for row in rows:
            if row.issuer == reference_issuer:
                reference[(row.target_time, row.bucket, row.tau)] = row.loss

    out: list[dict[str, Any]] = []
    for (issuer, model_id, bucket, tau), items in sorted(groups.items()):
        items = sorted(items, key=lambda r: (r.target_time, r.issued_at))
        hits = np.array([r.hit for r in items], dtype=float)
        losses = np.array([r.loss for r in items])
        misses = [not r.hit for r in items]
        entry: dict[str, Any] = {
            "issuer": issuer,
            "model_id": model_id,
            "bucket": bucket,
            "tau": tau,
            "n": len(items),
            "coverage": float(hits.mean()),
            "coverage_error": float(hits.mean() - tau),
            "mean_pinball": float(losses.mean()),
            "longest_exceedance_run": longest_run(misses) if tau >= 0.5 else None,
        }
        if reference and issuer != reference_issuer:
            pairs = [
                (r.loss, reference[(r.target_time, r.bucket, r.tau)])
                for r in items
                if (r.target_time, r.bucket, r.tau) in reference
            ]
            if pairs:
                own, ref = np.array(pairs).T
                entry["matched_n"] = len(pairs)
                entry["pinball_skill"] = (
                    float(1.0 - own.mean() / ref.mean()) if ref.mean() > 0 else None
                )
        out.append(entry)
    return out


def quantile_score(levels: Sequence[float], values: Sequence[float], y: float) -> float:
    """Average pinball over a quantile set: a discrete approximation of CRPS/2."""
    return float(np.mean([pinball(y, v, t) for t, v in zip(levels, values)]))


def energy_score(ensemble: np.ndarray, observed: np.ndarray) -> float:
    """Energy score for multivariate (trajectory) forecasts.

    ``ensemble`` has shape (members, horizon); ``observed`` has shape (horizon,).
    Lower is better; it rewards getting the joint shape of a trajectory right,
    which marginal quantiles cannot express.
    """
    ens = np.asarray(ensemble, dtype=float)
    obs = np.asarray(observed, dtype=float)
    term1 = np.mean(np.linalg.norm(ens - obs, axis=1))
    diffs = ens[:, None, :] - ens[None, :, :]
    term2 = 0.5 * np.mean(np.linalg.norm(diffs, axis=2))
    return float(term1 - term2)


def variogram_score(ensemble: np.ndarray, observed: np.ndarray, p: float = 0.5) -> float:
    """Variogram score of order p: sensitive to the correlation between hours."""
    ens = np.asarray(ensemble, dtype=float)
    obs = np.asarray(observed, dtype=float)
    obs_v = np.abs(obs[:, None] - obs[None, :]) ** p
    ens_v = np.mean(np.abs(ens[:, :, None] - ens[:, None, :]) ** p, axis=0)
    return float(np.sum((obs_v - ens_v) ** 2))
