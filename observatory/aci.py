"""Online quantile tracking (adaptive conformal calibration).

v1.4 calibrated its tails with hand-set shrinkage factors frozen from one
development window.  Here every served quantile carries an additive offset
that is nudged after each scored observation:

    offset <- offset + eta * scale * (miss - (1 - tau))

where ``miss = 1`` when the observation exceeded the calibrated quantile.
This is the quantile-tracking form of adaptive conformal inference (Gibbs &
Candes 2021; Angelopoulos, Candes & Tibshirani 2023): over any long run the
miss rate converges to ``1 - tau`` regardless of distribution shift, with no
retraining.  ``scale`` is an exponentially weighted mean absolute residual,
so the step size is in MW and adapts to the current volatility.

Feedback is delayed: a forecast with horizon h can only update the tracker
once its target hour is observed.  ``update`` is therefore called by the
scoring step, in target-time order, with the quantile *as it was issued*.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Mapping


@dataclass
class TrackerState:
    tau: float
    offset: float = 0.0
    scale: float = 500.0  # MW; replaced by data after the first updates
    n: int = 0
    misses: int = 0
    last_target: str = ""


@dataclass
class QuantileTracker:
    """One tracker per (quantile, horizon bucket)."""

    eta: float = 0.05
    scale_decay: float = 0.02
    states: dict[str, TrackerState] = field(default_factory=dict)

    @staticmethod
    def key(tau: float, bucket: str) -> str:
        return f"{tau:.6g}|{bucket}"

    def state(self, tau: float, bucket: str) -> TrackerState:
        key = self.key(tau, bucket)
        if key not in self.states:
            self.states[key] = TrackerState(tau=float(tau))
        return self.states[key]

    def offset(self, tau: float, bucket: str) -> float:
        return self.state(tau, bucket).offset

    def update(
        self,
        tau: float,
        bucket: str,
        issued_quantile: float,
        observed: float,
        center: float,
        target_time: str = "",
    ) -> TrackerState:
        st = self.state(tau, bucket)
        if target_time and st.last_target and target_time <= st.last_target:
            return st  # already consumed; keeps replays idempotent
        miss = 1.0 if observed > issued_quantile else 0.0
        residual = abs(observed - center)
        st.scale = (1 - self.scale_decay) * st.scale + self.scale_decay * max(residual, 1.0)
        st.offset += self.eta * st.scale * (miss - (1.0 - st.tau))
        st.n += 1
        st.misses += int(miss)
        if target_time:
            st.last_target = target_time
        return st

    def to_json(self) -> dict[str, Any]:
        return {
            "eta": self.eta,
            "scale_decay": self.scale_decay,
            "states": {k: asdict(v) for k, v in sorted(self.states.items())},
        }

    @classmethod
    def from_json(cls, payload: Mapping[str, Any] | None) -> "QuantileTracker":
        if not payload:
            return cls()
        tracker = cls(eta=float(payload.get("eta", 0.05)), scale_decay=float(payload.get("scale_decay", 0.02)))
        for key, value in payload.get("states", {}).items():
            tracker.states[key] = TrackerState(**value)
        return tracker
