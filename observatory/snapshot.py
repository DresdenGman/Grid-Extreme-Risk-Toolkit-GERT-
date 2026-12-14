"""Content-addressed store for raw upstream responses.

Upstream sources revise history (the v1.5 regeneration found that ERCOT
returned different load for the same hours weeks later).  The only robust
answer is to keep the exact bytes that a forecast or a score was computed
from, addressed by their SHA-256.

Layout under ``root``::

    objects/ab/abcdef....gz   gzip of the raw bytes, named by sha256(raw)
    manifest.jsonl            one line per fetch: sha256, source, request, time

Storing the same bytes twice writes one object and two manifest lines, so
the manifest is also a record of *when* each version was seen.
"""

from __future__ import annotations

import gzip
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator, Mapping

from observatory.timeutil import iso, utc_now


class SnapshotIntegrityError(RuntimeError):
    """A stored object no longer matches its address."""


@dataclass(frozen=True)
class SnapshotRef:
    sha256: str
    source: str
    fetched_at: str
    size: int


class SnapshotStore:
    def __init__(self, root: Path | str):
        self.root = Path(root)

    @property
    def manifest_path(self) -> Path:
        return self.root / "manifest.jsonl"

    def _object_path(self, digest: str) -> Path:
        return self.root / "objects" / digest[:2] / f"{digest}.gz"

    def put(
        self,
        raw: bytes,
        *,
        source: str,
        request: Mapping[str, Any] | None = None,
        fetched_at: datetime | None = None,
    ) -> SnapshotRef:
        digest = hashlib.sha256(raw).hexdigest()
        path = self._object_path(digest)
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            # mtime=0 keeps the gzip bytes deterministic.
            tmp.write_bytes(gzip.compress(raw, mtime=0))
            tmp.replace(path)
        ref = SnapshotRef(
            sha256=digest,
            source=source,
            fetched_at=iso(fetched_at or utc_now()),
            size=len(raw),
        )
        entry = {
            "sha256": ref.sha256,
            "source": source,
            "fetched_at": ref.fetched_at,
            "size": ref.size,
            "request": _redact(dict(request or {})),
        }
        self.root.mkdir(parents=True, exist_ok=True)
        with self.manifest_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, sort_keys=True) + "\n")
        return ref

    def get(self, digest: str) -> bytes:
        path = self._object_path(digest)
        if not path.exists():
            raise KeyError(digest)
        raw = gzip.decompress(path.read_bytes())
        if hashlib.sha256(raw).hexdigest() != digest:
            raise SnapshotIntegrityError(f"object {digest} does not match its hash")
        return raw

    def get_json(self, digest: str) -> Any:
        return json.loads(self.get(digest).decode("utf-8"))

    def manifest(self) -> Iterator[dict[str, Any]]:
        if not self.manifest_path.exists():
            return
        with self.manifest_path.open(encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    yield json.loads(line)

    def verify(self) -> list[str]:
        """Return every manifest digest whose object is missing or corrupt."""
        bad: list[str] = []
        for entry in self.manifest():
            try:
                self.get(entry["sha256"])
            except (KeyError, SnapshotIntegrityError):
                bad.append(entry["sha256"])
        return bad


_SECRET_KEYS = {"api_key", "apikey", "password", "token", "subscription_key"}


def _redact(request: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in request.items():
        if key.lower() in _SECRET_KEYS:
            out[key] = "REDACTED"
        elif isinstance(value, dict):
            out[key] = _redact(value)
        else:
            out[key] = value
    return out
