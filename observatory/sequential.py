"""Anytime-valid gates: confidence sequences instead of one frozen window.

The v1 contract judged a candidate once, on one window.  With 96 hours a
perfectly calibrated model passed all four coverage gates only ~26% of the
time, and every evaluation needed a preregistration that someone had to
remember to commit in time.

A confidence sequence (CS) is a sequence of intervals that contains the true
coverage *simultaneously at every time* with probability >= 1 - alpha.  So
the gate can be checked after every new observation, forever, without any
peeking penalty:

* ``pass``      the whole CS lies inside the tolerance band around tau;
* ``fail``      the CS lies entirely outside the band;
* ``undecided`` otherwise -- keep collecting, nothing is concluded.

Implementation: the betting CS of Waudby-Smith & Ramdas (2023, JRSS-B),
"hedged capital" with the predictable plug-in bet.  It is valid for any
bounded [0, 1] observations with a fixed conditional mean.

Serial dependence: hourly misses cluster.  We therefore feed the CS block
means -- the miss rate of each consecutive block of ``block_hours`` hours --
and treat blocks as independent.  That is an explicit, stated assumption; a
longer block is more conservative.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

import numpy as np

GRID = np.linspace(0.0005, 0.9995, 1999)


def block_means(values: Sequence[float], block: int) -> np.ndarray:
    arr = np.asarray(values, dtype=float)
    usable = (len(arr) // block) * block
    if usable == 0:
        return np.empty(0)
    return arr[:usable].reshape(-1, block).mean(axis=1)


def betting_cs_path(
    x: Iterable[float], alpha: float = 0.05, c: float = 0.5, grid: np.ndarray = GRID
) -> tuple[np.ndarray, np.ndarray]:
    """Running-intersection betting confidence sequence for a [0,1] mean.

    Returns arrays ``(lower[t], upper[t])`` valid simultaneously for all t.
    """
    xs = np.clip(np.asarray(list(x), dtype=float), 0.0, 1.0)
    lowers = np.zeros(xs.size)
    uppers = np.ones(xs.size)
    log_k_plus = np.zeros_like(grid)
    log_k_minus = np.zeros_like(grid)
    mu_sum, var_sum = 0.5, 0.25
    lo, hi = 0.0, 1.0
    threshold = np.log(1.0 / alpha)
    for t, value in enumerate(xs, start=1):
        mu_hat = mu_sum / t
        sigma2 = var_sum / t
        lam = min(float(np.sqrt(2 * np.log(2 / alpha) / (sigma2 * t * np.log(1 + t)))), c)
        lam_plus = np.minimum(lam, c / grid)
        lam_minus = np.minimum(lam, c / (1 - grid))
        log_k_plus += np.log1p(lam_plus * (value - grid))
        log_k_minus += np.log1p(-lam_minus * (value - grid))
        log_k = np.logaddexp(log_k_plus, log_k_minus) + np.log(0.5)
        inside = grid[log_k < threshold]
        if inside.size:
            lo = max(lo, float(inside.min()))
            hi = min(hi, float(inside.max()))
        if lo > hi:  # numerical edge: the intersection emptied
            lo = hi = float(np.clip(xs[:t].mean(), 0.0, 1.0))
        lowers[t - 1], uppers[t - 1] = lo, hi
        mu_sum += value
        var_sum += (value - mu_hat) ** 2
    return lowers, uppers


def betting_cs(x: Iterable[float], alpha: float = 0.05, c: float = 0.5) -> tuple[float, float]:
    """Bounds of the betting confidence sequence after the last observation."""
    lowers, uppers = betting_cs_path(x, alpha=alpha, c=c)
    if lowers.size == 0:
        return 0.0, 1.0
    return float(lowers[-1]), float(uppers[-1])


@dataclass(frozen=True)
class GateDecision:
    name: str
    status: str  # "pass" | "fail" | "undecided"
    estimate: float
    lower: float
    upper: float
    band: tuple[float, float]
    n_hours: int
    n_blocks: int

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "status": self.status,
            "estimate": round(self.estimate, 5),
            "cs_lower": round(self.lower, 5),
            "cs_upper": round(self.upper, 5),
            "band": [round(self.band[0], 5), round(self.band[1], 5)],
            "n_hours": self.n_hours,
            "n_blocks": self.n_blocks,
        }


def decide(name: str, lower: float, upper: float, band: tuple[float, float]) -> str:
    if band[0] <= lower and upper <= band[1]:
        return "pass"
    if upper < band[0] or lower > band[1]:
        return "fail"
    return "undecided"


def coverage_gate(
    hits: Sequence[bool],
    tau: float,
    tolerance: float,
    *,
    block_hours: int,
    alpha: float = 0.05,
) -> GateDecision:
    """Hits must be in target-time order for a single forecast stream."""
    blocks = block_means([1.0 if h else 0.0 for h in hits], block_hours)
    lower, upper = betting_cs(blocks, alpha=alpha)
    band = (max(0.0, tau - tolerance), min(1.0, tau + tolerance))
    estimate = float(np.mean(hits)) if len(hits) else float("nan")
    return GateDecision(
        name=f"coverage q{round(tau * 100):d}",
        status=decide("", lower, upper, band) if blocks.size else "undecided",
        estimate=estimate,
        lower=lower,
        upper=upper,
        band=band,
        n_hours=len(hits),
        n_blocks=int(blocks.size),
    )


def skill_gate(
    own_losses: Sequence[float],
    reference_losses: Sequence[float],
    *,
    block_hours: int,
    alpha: float = 0.05,
) -> GateDecision:
    """Pass when the candidate beats the reference in more than half of the
    blocks with confidence: a bounded, anytime-valid win-rate test on
    block-mean pinball loss."""
    own = block_means(own_losses, block_hours)
    ref = block_means(reference_losses, block_hours)
    wins = (own < ref).astype(float) + 0.5 * (own == ref)
    lower, upper = betting_cs(wins, alpha=alpha)
    band = (0.5, 1.0)
    if wins.size == 0:
        status = "undecided"
    elif lower > 0.5:
        status = "pass"
    elif upper < 0.5:
        status = "fail"
    else:
        status = "undecided"
    return GateDecision(
        name="skill vs reference (block win rate)",
        status=status,
        estimate=float(wins.mean()) if wins.size else float("nan"),
        lower=lower,
        upper=upper,
        band=band,
        n_hours=len(own_losses),
        n_blocks=int(wins.size),
    )


def simulate_time_to_decision(
    tau: float,
    tolerance: float,
    true_coverage: float,
    *,
    block_hours: int,
    max_days: int = 730,
    trials: int = 200,
    alpha: float = 0.05,
    seed: int = 0,
) -> dict:
    """Monte Carlo: how many days until the gate decides, and how often it
    decides each way, for a model whose true coverage is ``true_coverage``.
    Assumes independent hours (optimistic); use a longer block for
    dependence."""
    rng = np.random.default_rng(seed)
    days_to_pass: list[int] = []
    outcomes = {"pass": 0, "fail": 0, "undecided": 0}
    checkpoints = list(range(7, max_days + 1, 7))
    band = (tau - tolerance, tau + tolerance)
    for _ in range(trials):
        hits = rng.random(max_days * 24) < true_coverage
        blocks = block_means(hits.astype(float), block_hours)
        lowers, uppers = betting_cs_path(blocks, alpha=alpha)
        decided = "undecided"
        for day in checkpoints:
            index = (day * 24) // block_hours - 1
            status = decide("", float(lowers[index]), float(uppers[index]), band)
            if status != "undecided":
                decided = status
                if status == "pass":
                    days_to_pass.append(day)
                break
        outcomes[decided] += 1
    return {
        "tau": tau,
        "tolerance": tolerance,
        "true_coverage": true_coverage,
        "block_hours": block_hours,
        "trials": trials,
        "outcomes": outcomes,
        "median_days_to_pass": float(np.median(days_to_pass)) if days_to_pass else None,
    }
