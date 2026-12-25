"""Apply gate spec 2.0 to the ledger: continuous, anytime-valid decisions."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Sequence

from observatory.scoring import ScoredQuantile
from observatory.sequential import coverage_gate, skill_gate

SPEC_PATH = Path(__file__).with_name("gate_spec.json")


def load_spec(path: Path = SPEC_PATH) -> tuple[dict[str, Any], str]:
    raw = path.read_bytes()
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def evaluate(
    rows: Sequence[ScoredQuantile],
    issuer: str,
    model_id: str,
    spec: dict[str, Any],
) -> dict[str, Any]:
    block = int(spec["block_hours"])
    alpha = float(spec["alpha"])
    reference = spec["skill_reference"]
    own: dict[tuple[str, float], list[ScoredQuantile]] = defaultdict(list)
    ref: dict[tuple[str, str, float], float] = {}
    for row in rows:
        if row.issuer == issuer and row.model_id == model_id:
            own[(row.bucket, row.tau)].append(row)
        elif row.issuer == reference["issuer"] and row.model_id == reference["model_id"]:
            ref[(row.bucket, row.target_time, row.tau)] = row.loss

    decisions: list[dict[str, Any]] = []
    minimum_blocks = int(spec["minimum_blocks"])
    for bucket in spec["gated_buckets"]:
        for key, tolerance in spec["coverage_tolerance"].items():
            tau = float(key)
            stream = _one_per_target(own.get((bucket, tau), []))
            decision = _apply_minimum_blocks(
                coverage_gate([r.hit for r in stream], tau, float(tolerance), block, alpha).as_dict(),
                minimum_blocks,
            )
            decision["bucket"] = bucket
            decisions.append(decision)
        # Skill: matched on (target, tau) across every served quantile.
        own_losses: list[float] = []
        ref_losses: list[float] = []
        for (b, tau), items in own.items():
            if b != bucket:
                continue
            for r in _one_per_target(items):
                other = ref.get((bucket, r.target_time, tau))
                if other is not None:
                    own_losses.append(r.loss)
                    ref_losses.append(other)
        skill = _apply_minimum_blocks(
            skill_gate(own_losses, ref_losses, block, alpha).as_dict(),
            minimum_blocks,
        )
        skill["bucket"] = bucket
        decisions.append(skill)

    statuses = [d["status"] for d in decisions]
    if any(s == "fail" for s in statuses):
        overall = "fail"
    elif statuses and all(s == "pass" for s in statuses):
        overall = "pass"
    else:
        overall = "undecided"
    return {"issuer": issuer, "model_id": model_id, "overall": overall, "decisions": decisions}


def _apply_minimum_blocks(decision: dict[str, Any], minimum_blocks: int) -> dict[str, Any]:
    if decision["n_blocks"] < minimum_blocks and decision["status"] == "pass":
        decision["status"] = "undecided"
        decision["note"] = f"fewer than {minimum_blocks} blocks"
    return decision


def _one_per_target(items: Sequence[ScoredQuantile]) -> list[ScoredQuantile]:
    """Several issues can target the same hour within a bucket; keep the
    latest issue for each target so the stream is one value per hour."""
    latest: dict[str, ScoredQuantile] = {}
    for r in items:
        if r.target_time not in latest or r.issued_at > latest[r.target_time].issued_at:
            latest[r.target_time] = r
    return [latest[k] for k in sorted(latest)]
