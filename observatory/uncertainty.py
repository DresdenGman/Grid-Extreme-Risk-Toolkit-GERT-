"""Uncertainty layer on top of the operator's official load forecast.

GERT does not compete with ERCOT's point forecast.  It predicts how wrong
that forecast will be:

    residual = actual load - official forecast

conditioned on lead time, calendar, the forecast level itself and the
weather ensemble (mean and spread of the load-weighted system temperature).
One gradient-boosted quantile regressor is fitted per served quantile; the
outputs are sorted (no crossings by construction), shifted by the online
ACI offsets, and the far tail beyond the top fitted quantile is extrapolated
with a peaks-over-threshold model (``evt``).

The served quantity is therefore ``official forecast + residual quantile``:
"ERCOT says the most likely value; GERT says how bad it can plausibly get."
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

import joblib
import numpy as np

from observatory.aci import QuantileTracker
from observatory.evt import TailModel
from observatory.scoring import horizon_bucket
from observatory.timeutil import parse_utc

QUANTILES: tuple[float, ...] = (0.5, 0.9, 0.95, 0.99)
FEATURES: tuple[str, ...] = (
    "horizon_h",
    "hour_local",
    "dow_local",
    "month",
    "official_mw",
    "temp_mean_c",
    "temp_spread_c",
)
MODEL_ID = "gert-uncertainty-layer-v2"


@dataclass(frozen=True)
class FeatureRow:
    target_time: str
    horizon_h: float
    official_mw: float
    temp_mean_c: float = float("nan")
    temp_spread_c: float = float("nan")

    def vector(self) -> list[float]:
        local = parse_utc(self.target_time).astimezone(_central())
        return [
            float(self.horizon_h),
            float(local.hour),
            float(local.weekday()),
            float(local.month),
            float(self.official_mw),
            float(self.temp_mean_c),
            float(self.temp_spread_c),
        ]


def _central():
    from zoneinfo import ZoneInfo

    return ZoneInfo("America/Chicago")


@dataclass
class UncertaintyLayer:
    quantiles: tuple[float, ...] = QUANTILES
    models: dict[float, Any] = field(default_factory=dict)
    tail: TailModel | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    # -- training ----------------------------------------------------------
    def fit(
        self,
        rows: Sequence[FeatureRow],
        actual_mw: Sequence[float],
        random_state: int = 42,
        half_life_days: float | None = 180.0,
    ) -> "UncertaintyLayer":
        from sklearn.ensemble import HistGradientBoostingRegressor

        X_full = np.array([r.vector() for r in rows], dtype=float)
        y = np.asarray(actual_mw, dtype=float) - np.array([r.official_mw for r in rows])
        if len(y) < 200:
            raise ValueError("need at least 200 training rows")
        # A feature with no observed values (e.g. ensemble spread in the
        # bootstrap history) cannot be learned; keep only informative ones.
        active = [i for i in range(X_full.shape[1]) if np.isfinite(X_full[:, i]).any() and np.nanstd(X_full[:, i]) > 0]
        self.metadata["active_features"] = [FEATURES[i] for i in active]
        X = X_full[:, active]
        # The operator's forecast bias drifts (ERCOT over-forecast through
        # 2025 and much less in 2026), so recent errors count for more.
        weights = None
        if half_life_days:
            stamps = np.array([parse_utc(r.target_time).timestamp() for r in rows])
            age_days = (stamps.max() - stamps) / 86400.0
            weights = 0.5 ** (age_days / half_life_days)
        for tau in self.quantiles:
            model = HistGradientBoostingRegressor(
                loss="quantile",
                quantile=tau,
                max_iter=250,
                max_depth=5,
                learning_rate=0.06,
                min_samples_leaf=60,
                l2_regularization=1.0,
                random_state=random_state,
            )
            model.fit(X, y, sample_weight=weights)
            self.models[tau] = model
        self.tail = TailModel.fit(y, threshold_quantile=0.95)
        self.metadata.update(
            {
                "model_id": MODEL_ID,
                "features": list(FEATURES),
                "quantiles": list(self.quantiles),
                "training_rows": int(len(y)),
                "recency_half_life_days": half_life_days,
                "residual_mean_mw": float(y.mean()),
                "residual_std_mw": float(y.std()),
            }
        )
        return self

    # -- inference ---------------------------------------------------------
    def _active(self) -> list[int]:
        names = self.metadata.get("active_features") or list(FEATURES)
        return [FEATURES.index(name) for name in names]

    def predict_residuals(self, rows: Sequence[FeatureRow]) -> np.ndarray:
        X = np.array([r.vector() for r in rows], dtype=float)[:, self._active()]
        matrix = np.column_stack([self.models[tau].predict(X) for tau in self.quantiles])
        return np.sort(matrix, axis=1)

    def predict(
        self,
        rows: Sequence[FeatureRow],
        tracker: QuantileTracker | None = None,
        extra_tail: Sequence[float] = (0.999,),
    ) -> list[dict[float, float]]:
        residuals = self.predict_residuals(rows)
        out: list[dict[float, float]] = []
        for row, res in zip(rows, residuals):
            bucket = horizon_bucket(row.horizon_h)
            values = []
            for tau, r in zip(self.quantiles, res):
                offset = tracker.offset(tau, bucket) if tracker else 0.0
                values.append(row.official_mw + r + offset)
            values = list(np.maximum.accumulate(values))  # keep order after offsets
            quantiles = dict(zip(self.quantiles, values))
            if self.tail is not None:
                top_tau = self.quantiles[-1]
                for tau in extra_tail:
                    if tau > top_tau:
                        bump = self.tail.excess_between(top_tau, tau)
                        quantiles[tau] = max(values[-1], values[-1] + bump)
            out.append(quantiles)
        return out

    # -- persistence -------------------------------------------------------
    def save(self, folder: Path | str) -> None:
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        joblib.dump({"models": self.models, "tail": self.tail}, folder / "model.joblib")
        (folder / "metadata.json").write_text(
            json.dumps(self.metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )

    @classmethod
    def load(cls, folder: Path | str) -> "UncertaintyLayer":
        folder = Path(folder)
        bundle = joblib.load(folder / "model.joblib")
        metadata = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))
        return cls(
            quantiles=tuple(metadata["quantiles"]),
            models=bundle["models"],
            tail=bundle["tail"],
            metadata=metadata,
        )


def empirical_residual_quantiles(
    residuals: Sequence[float], quantiles: Sequence[float] = QUANTILES
) -> dict[float, float]:
    arr = np.asarray(residuals, dtype=float)
    arr = arr[np.isfinite(arr)]
    return {float(q): float(np.quantile(arr, q)) for q in quantiles}


def stamp(dt: datetime) -> str:
    return parse_utc(dt).strftime("%Y-%m-%dT%H:%M:%SZ")


def as_mapping(quantiles: Mapping[float, float]) -> dict[float, float]:
    return {float(k): float(v) for k, v in quantiles.items()}
