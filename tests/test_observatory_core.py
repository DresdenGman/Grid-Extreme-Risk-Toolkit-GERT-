"""Snapshot store, ledger, scoring, sequential gates, ACI, EVT, scenarios."""

from __future__ import annotations

import gzip
import json
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from observatory.aci import QuantileTracker
from observatory.evt import TailModel
from observatory.sequential import betting_cs, coverage_gate, skill_gate
from observatory.snapshot import SnapshotIntegrityError, SnapshotStore

T0 = datetime(2026, 12, 12, 0, tzinfo=timezone.utc)


# -- snapshot --------------------------------------------------------------
def test_snapshot_roundtrip_dedupes_and_redacts(tmp_path):
    store = SnapshotStore(tmp_path)
    a = store.put(b'{"x": 1}', source="s", request={"api_key": "secret", "q": 1})
    b = store.put(b'{"x": 1}', source="s", request={"api_key": "secret"})
    assert a.sha256 == b.sha256
    assert store.get_json(a.sha256) == {"x": 1}
    entries = list(store.manifest())
    assert len(entries) == 2 and entries[0]["request"]["api_key"] == "REDACTED"
    assert "secret" not in (tmp_path / "manifest.jsonl").read_text()
    assert store.verify() == []


def test_snapshot_detects_corruption(tmp_path):
    store = SnapshotStore(tmp_path)
    ref = store.put(b"original", source="s")
    path = next((tmp_path / "objects").rglob("*.gz"))
    path.write_bytes(gzip.compress(b"tampered"))
    with pytest.raises(SnapshotIntegrityError):
        store.get(ref.sha256)
    assert store.verify() == [ref.sha256]


# -- sequential gates ------------------------------------------------------
def test_betting_cs_covers_the_mean():
    rng = np.random.default_rng(1)
    misses = 0
    for _ in range(40):
        x = rng.random(300) < 0.9
        lo, hi = betting_cs(x.astype(float))
        misses += not (lo <= 0.9 <= hi)
    assert misses <= 4  # alpha = 0.05, time-uniform


def test_coverage_gate_decides_both_ways():
    rng = np.random.default_rng(2)
    good = coverage_gate(list(rng.random(24 * 400) < 0.9), 0.9, 0.03, block_hours=12)
    bad = coverage_gate(list(rng.random(24 * 400) < 0.80), 0.9, 0.03, block_hours=12)
    early = coverage_gate(list(rng.random(48) < 0.9), 0.9, 0.03, block_hours=12)
    assert good.status == "pass"
    assert bad.status == "fail"
    assert early.status == "undecided"


def test_skill_gate():
    rng = np.random.default_rng(3)
    own = rng.random(24 * 200)
    assert skill_gate(own, own + 0.5, block_hours=24).status == "pass"
    assert skill_gate(own + 0.5, own, block_hours=24).status == "fail"


# -- ACI -------------------------------------------------------------------
def test_aci_restores_coverage_under_shift():
    rng = np.random.default_rng(4)
    tracker = QuantileTracker(eta=0.05)
    misses = []
    for t in range(6000):
        y = rng.normal(500 if t > 1000 else 0, 100)  # level shift the model never sees
        q = 128.0 + tracker.offset(0.9, "6-24h")  # the static model's P90
        misses.append(y > q)
        tracker.update(0.9, "6-24h", q, y, 0.0, f"{t:06d}")
    assert abs(np.mean(misses[-3000:]) - 0.1) < 0.02
    restored = QuantileTracker.from_json(json.loads(json.dumps(tracker.to_json())))
    assert restored.offset(0.9, "6-24h") == pytest.approx(tracker.offset(0.9, "6-24h"))


# -- EVT and scenarios -----------------------------------------------------
def test_tail_model_extrapolates_monotonically():
    rng = np.random.default_rng(5)
    tail = TailModel.fit(rng.standard_exponential(20000) * 1000, threshold_quantile=0.95)
    q99, q999 = tail.quantile(0.99), tail.quantile(0.999)
    assert q999 > q99
    assert q99 == pytest.approx(1000 * np.log(100), rel=0.1)
    assert tail.return_level(1000) == pytest.approx(q999)
