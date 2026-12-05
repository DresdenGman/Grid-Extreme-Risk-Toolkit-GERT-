"""Serving-time re-check of the pre-registered calibration gate.

The ``validation_status`` label in ``metadata.json`` is set by hand; the
trainer only ever writes ``provisional_candidate`` or ``rejected_candidate``.
A label alone is therefore not enough to serve production traffic. Before a
model is treated as production-validated, its stored ``metrics.json`` must also
satisfy the same coverage tolerance the trainer applies: absolute coverage
error <= 0.03 at every gated quantile.
"""

from __future__ import annotations

from typing import Mapping, Optional

COVERAGE_TOLERANCE = 0.03
GATED_QUANTILES: dict[str, float] = {
    "q50": 0.50,
    "q90": 0.90,
    "q95": 0.95,
    "q99": 0.99,
}
# Small slack so a value stored as, e.g., 0.0300000001 after JSON round-trips
# is not refused for floating-point noise alone.
_FLOAT_SLACK = 1e-9


def coverage_gate_failure(
    empirical_coverage: Optional[Mapping[str, Optional[float]]],
    sample_count: Optional[int] = None,
) -> Optional[str]:
    """Return a refusal reason, or ``None`` if the stored metrics pass the gate."""
    if sample_count is not None and sample_count <= 0:
        return "stored validation metrics report no evaluation samples"
    if not empirical_coverage:
        return "stored validation metrics have no empirical coverage"
    failures: list[str] = []
    for key, target in GATED_QUANTILES.items():
        observed = empirical_coverage.get(key)
        if observed is None:
            return f"stored validation metrics are missing empirical coverage for {key}"
        try:
            error = abs(float(observed) - target)
        except (TypeError, ValueError):
            return f"stored empirical coverage for {key} is not numeric"
        if error != error:  # NaN
            return f"stored empirical coverage for {key} is not numeric"
        if error > COVERAGE_TOLERANCE + _FLOAT_SLACK:
            failures.append(
                f"{key} coverage error {error:.4f} > {COVERAGE_TOLERANCE:.2f}"
            )
    if failures:
        return "stored validation metrics fail the calibration gate: " + "; ".join(
            failures
        )
    return None
