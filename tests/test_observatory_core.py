"""Snapshot store, ledger, scoring, sequential gates, ACI, EVT, scenarios."""

from __future__ import annotations

import gzip
import json
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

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
