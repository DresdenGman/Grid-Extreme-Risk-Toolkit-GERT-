"""Snapshot store, ledger, scoring, sequential gates, ACI, EVT, scenarios."""

from __future__ import annotations

import gzip
import json
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from observatory.aci import QuantileTracker
from observatory.evt import TailModel
from observatory.ledger import Forecast, Ledger, LedgerError, Observation
from observatory.scenarios import estimate_rho, inverse_cdf, sample_trajectories
from observatory.scoring import energy_score, horizon_bucket, join, pinball, summarize
from observatory.sequential import betting_cs, coverage_gate, simulate_time_to_decision, skill_gate
from observatory.snapshot import SnapshotIntegrityError, SnapshotStore

T0 = datetime(2026, 12, 12, 0, tzinfo=timezone.utc)


def forecast(target_h: int, q: dict[float, float], issuer: str = "gert", issued: datetime = T0) -> Forecast:
    return Forecast(issuer, "m1", "ERCOT_SYSTEM", issued, issued + timedelta(hours=target_h), q)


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


# -- ledger ----------------------------------------------------------------
def test_ledger_accepts_prospective_and_refuses_late(tmp_path):
    ledger = Ledger(tmp_path)
    ledger.append_forecast(forecast(6, {0.5: 50000, 0.9: 52000}), written_at=T0)
    with pytest.raises(LedgerError, match="before its target"):
        ledger.append_forecast(forecast(1, {0.5: 1.0}), written_at=T0 + timedelta(hours=2))
    with pytest.raises(LedgerError, match="cross"):
        ledger.append_forecast(forecast(6, {0.5: 50000, 0.9: 49000}), written_at=T0)
    assert ledger.verify()["records"] == 1


def test_ledger_chain_detects_tampering(tmp_path):
    ledger = Ledger(tmp_path)
    ledger.append_forecast(forecast(6, {0.5: 50000}), written_at=T0)
    ledger.append_forecast(forecast(7, {0.5: 51000}), written_at=T0)
    path = next((tmp_path / "records").glob("*.jsonl"))
    lines = path.read_text().splitlines()
    record = json.loads(lines[0])
    record["quantiles"]["0.5"] = 1.0
    lines[0] = json.dumps(record, sort_keys=True)
    path.write_text("\n".join(lines) + "\n")
    with pytest.raises(LedgerError, match="modified"):
        ledger.verify()


def test_ledger_moves_forward_only(tmp_path):
    ledger = Ledger(tmp_path)
    ledger.append_forecast(forecast(6, {0.5: 1.0}), written_at=T0 + timedelta(hours=1))
    with pytest.raises(LedgerError, match="forward"):
        ledger.append_forecast(forecast(6, {0.5: 1.0}), written_at=T0)


def test_observations_track_revisions(tmp_path):
    ledger = Ledger(tmp_path)
    obs = Observation("ERCOT_SYSTEM", T0, 50000.0, "src")
    assert len(ledger.append_observations([obs], written_at=T0 + timedelta(hours=1))) == 1
    assert ledger.append_observations([obs], written_at=T0 + timedelta(hours=2)) == []
    revised = Observation("ERCOT_SYSTEM", T0, 50100.0, "src")
    written = ledger.append_observations([revised], written_at=T0 + timedelta(hours=3))
    assert written[0]["revision"] == 1
    assert ledger.observations("ERCOT_SYSTEM", "first")["2026-12-12T00:00:00Z"] == 50000.0
    assert ledger.observations("ERCOT_SYSTEM", "latest")["2026-12-12T00:00:00Z"] == 50100.0
    with pytest.raises(LedgerError):
        ledger.append_observations([Observation("ERCOT_SYSTEM", T0 + timedelta(days=1), 1.0, "s")], written_at=T0 + timedelta(hours=4))


def test_documents_join_the_chain(tmp_path):
    ledger = Ledger(tmp_path)
    ledger.append_document("gate_spec", {"sha256": "abc"}, written_at=T0)
    ledger.append_forecast(forecast(6, {0.5: 1.0}), written_at=T0)
    assert [r["kind"] for r in ledger.records()] == ["gate_spec", "forecast"]
    assert ledger.verify()["records"] == 2


# -- scoring ---------------------------------------------------------------
def test_pinball_and_buckets():
    assert float(pinball(10, 8, 0.9)) == pytest.approx(1.8)
    assert float(pinball(8, 10, 0.9)) == pytest.approx(0.2)
    assert horizon_bucket(1) == "0-6h" and horizon_bucket(24) == "6-24h" and horizon_bucket(168) == "96-168h"


def test_summarize_coverage_and_skill(tmp_path):
    ledger = Ledger(tmp_path)
    obs = {}
    for h in range(1, 41):
        ledger.append_forecast(forecast(h, {0.9: 100.0}), written_at=T0)
        ledger.append_forecast(forecast(h, {0.9: 200.0}, issuer="ref"), written_at=T0)
        obs[(T0 + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ")] = 90.0 if h % 10 else 110.0
    rows = join(ledger.forecasts(), obs)
    summary = {(s["issuer"], s["bucket"]): s for s in summarize(rows, reference_issuer="ref")}
    gert = summary[("gert", "24-48h")]
    assert gert["coverage"] == pytest.approx(14 / 16)  # h = 25..40, misses at 30 and 40
    assert gert["pinball_skill"] > 0


def test_energy_score_prefers_the_truth():
    rng = np.random.default_rng(0)
    truth = np.array([1.0, 2.0, 3.0])
    good = truth + rng.normal(0, 0.1, (200, 3))
    bad = truth + 2 + rng.normal(0, 0.1, (200, 3))
    assert energy_score(good, truth) < energy_score(bad, truth)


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
    assert skill_gate(own, own + 0.5, block_hours=12).status == "pass"
    assert skill_gate(own + 0.5, own, block_hours=12).status == "fail"


def test_gate_helpers_require_block_hours_keyword():
    hits = [True] * 24
    losses = [1.0] * 24
    with pytest.raises(TypeError):
        coverage_gate(hits, 0.9, 0.03)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        coverage_gate(hits, 0.9, 0.03, 12)  # type: ignore[misc]
    with pytest.raises(TypeError):
        skill_gate(losses, losses)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        skill_gate(losses, losses, 12)  # type: ignore[misc]
    with pytest.raises(TypeError):
        simulate_time_to_decision(0.9, 0.03, 0.9)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        simulate_time_to_decision(0.9, 0.03, 0.9, 12)  # type: ignore[misc]
    sim = simulate_time_to_decision(0.9, 0.03, 0.9, block_hours=12, max_days=14, trials=2)
    assert sim["block_hours"] == 12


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


def test_trajectories_keep_marginals_and_correlation():
    q = {0.5: 100.0, 0.9: 120.0, 0.95: 126.0, 0.99: 140.0}
    paths = sample_trajectories([q] * 48, n_paths=20000, rho=0.8, seed=1)
    assert np.quantile(paths[:, 10], 0.9) == pytest.approx(120.0, abs=1.5)
    assert np.median(paths[:, 10]) == pytest.approx(100.0, abs=1.0)
    assert np.corrcoef(paths[:, 10], paths[:, 11])[0, 1] > 0.6
    assert inverse_cdf(q, np.array([0.995]))[0] > 140.0
    assert estimate_rho(np.cumsum(np.random.default_rng(0).normal(size=500))) > 0.8
