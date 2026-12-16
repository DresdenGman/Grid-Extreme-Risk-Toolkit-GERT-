"""Hash-chained, append-only ledger of forecasts and observations.

Two rules make the ledger a preregistration by construction:

1. A forecast is accepted only if it is written *before* its target hour
   (``written_at < target_time``) and was issued no later than it is written.
2. Every record carries the hash of the record before it.  Editing, deleting
   or reordering any past line breaks the chain, and ``verify`` reports it.

The scheduled workflow commits the ledger to git after every run, so the git
history is an independent, public timestamp for every chain head.

Records are grouped in monthly files ``records/YYYY-MM.jsonl``; ``HEAD.json``
holds the hash and count of the last record so appends stay O(1).
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence

from observatory import LEDGER_SCHEMA_VERSION
from observatory.timeutil import hours_between, iso, parse_utc, utc_now

GENESIS = "0" * 64


class LedgerError(ValueError):
    """A record was refused or the ledger failed verification."""


def canonical(record: Mapping[str, Any]) -> bytes:
    return json.dumps(record, sort_keys=True, separators=(",", ":")).encode("utf-8")


def record_hash(record: Mapping[str, Any]) -> str:
    body = {k: v for k, v in record.items() if k != "hash"}
    return hashlib.sha256(canonical(body)).hexdigest()


def quantile_key(level: float) -> str:
    """Canonical string key for a quantile level, e.g. 0.9 -> '0.9'."""
    if not 0.0 < float(level) < 1.0:
        raise LedgerError(f"quantile level {level} must be in (0, 1)")
    return format(float(level), ".6g")


@dataclass(frozen=True)
class Forecast:
    issuer: str
    model_id: str
    region: str
    issued_at: datetime
    target_time: datetime
    quantiles: Mapping[float, float]
    inputs: Sequence[str] = ()
    note: str = ""
    context: Mapping[str, float] | None = None

    def to_record(self, written_at: datetime) -> dict[str, Any]:
        return {
            "kind": "forecast",
            "schema": LEDGER_SCHEMA_VERSION,
            "issuer": self.issuer,
            "model_id": self.model_id,
            "region": self.region,
            "issued_at": iso(self.issued_at),
            "written_at": iso(written_at),
            "target_time": iso(self.target_time),
            "horizon_h": round(hours_between(self.issued_at, self.target_time), 3),
            "quantiles": {
                quantile_key(level): round(float(value), 3)
                for level, value in sorted(self.quantiles.items())
            },
            "inputs": sorted(set(self.inputs)),
            "note": self.note,
            "context": {
                k: (round(float(v), 4) if math.isfinite(float(v)) else None)
                for k, v in sorted((self.context or {}).items())
            },
        }


@dataclass(frozen=True)
class Observation:
    region: str
    target_time: datetime
    value: float
    source: str
    snapshot: str = ""

    def to_record(self, written_at: datetime, revision: int) -> dict[str, Any]:
        return {
            "kind": "observation",
            "schema": LEDGER_SCHEMA_VERSION,
            "region": self.region,
            "target_time": iso(self.target_time),
            "written_at": iso(written_at),
            "value": round(float(self.value), 3),
            "source": self.source,
            "snapshot": self.snapshot,
            "revision": revision,
        }


def validate_forecast_record(record: Mapping[str, Any]) -> None:
    issued = parse_utc(record["issued_at"])
    written = parse_utc(record["written_at"])
    target = parse_utc(record["target_time"])
    if issued > written:
        raise LedgerError("forecast issued_at is after written_at")
    if written >= target:
        raise LedgerError(
            f"forecast for {record['target_time']} written at {record['written_at']}: "
            "a forecast must be written before its target hour"
        )
    quantiles = record.get("quantiles") or {}
    if not quantiles:
        raise LedgerError("forecast has no quantiles")
    levels = sorted((float(k), float(v)) for k, v in quantiles.items())
    values = [v for _, v in levels]
    if not all(math.isfinite(v) for v in values):
        raise LedgerError("forecast quantiles must be finite")
    if any(b < a for a, b in zip(values, values[1:])):
        raise LedgerError("forecast quantiles cross (must be non-decreasing in level)")
    for field in ("issuer", "model_id", "region"):
        if not str(record.get(field, "")).strip():
            raise LedgerError(f"forecast is missing {field}")


class Ledger:
    def __init__(self, root: Path | str):
        self.root = Path(root)

    # -- storage -----------------------------------------------------------
    @property
    def head_path(self) -> Path:
        return self.root / "HEAD.json"

    def _file_for(self, written_at: str) -> Path:
        return self.root / "records" / f"{written_at[:7]}.jsonl"

    def head(self) -> dict[str, Any]:
        if self.head_path.exists():
            return json.loads(self.head_path.read_text(encoding="utf-8"))
        return {"hash": GENESIS, "count": 0, "updated_at": None}

    def _append(self, record: dict[str, Any]) -> dict[str, Any]:
        head = self.head()
        if head["updated_at"] and parse_utc(record["written_at"]) < parse_utc(head["updated_at"]):
            raise LedgerError("the ledger only moves forward in time; written_at is before HEAD")
        record = dict(record)
        record["seq"] = head["count"]
        record["prev_hash"] = head["hash"]
        record["hash"] = record_hash(record)
        path = self._file_for(record["written_at"])
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, sort_keys=True) + "\n")
        new_head = {
            "hash": record["hash"],
            "count": head["count"] + 1,
            "updated_at": record["written_at"],
        }
        self.head_path.write_text(json.dumps(new_head, indent=2) + "\n", encoding="utf-8")
        return record

    # -- writers -----------------------------------------------------------
    def append_forecast(
        self, forecast: Forecast, written_at: datetime | None = None
    ) -> dict[str, Any]:
        record = forecast.to_record(written_at or utc_now())
        validate_forecast_record(record)
        return self._append(record)

    def append_forecasts(
        self, forecasts: Iterable[Forecast], written_at: datetime | None = None
    ) -> list[dict[str, Any]]:
        stamp = written_at or utc_now()
        accepted: list[dict[str, Any]] = []
        for forecast in forecasts:
            accepted.append(self.append_forecast(forecast, stamp))
        return accepted

    def append_observations(
        self, observations: Iterable[Observation], written_at: datetime | None = None
    ) -> list[dict[str, Any]]:
        """Record new observations and genuine revisions; skip exact repeats."""
        stamp = written_at or utc_now()
        latest: dict[tuple[str, str], dict[str, Any]] = {}
        for record in self.records(kind="observation"):
            latest[(record["region"], record["target_time"])] = record
        written: list[dict[str, Any]] = []
        for obs in observations:
            if not math.isfinite(float(obs.value)):
                continue
            key = (obs.region, iso(obs.target_time))
            if parse_utc(obs.target_time) > stamp:
                raise LedgerError("an observation cannot be in the future")
            prior = latest.get(key)
            if prior is not None and abs(prior["value"] - float(obs.value)) < 1e-6:
                continue
            revision = 0 if prior is None else prior["revision"] + 1
            record = self._append(obs.to_record(stamp, revision))
            latest[key] = record
            written.append(record)
        return written

    def append_document(
        self, kind: str, payload: Mapping[str, Any], written_at: datetime | None = None
    ) -> dict[str, Any]:
        """Hash a governance document (gate spec, bulletin, model card) into
        the chain, proving it existed before every later record."""
        if kind in ("forecast", "observation"):
            raise LedgerError("use append_forecast / append_observations")
        return self._append(
            {
                "kind": kind,
                "schema": LEDGER_SCHEMA_VERSION,
                "written_at": iso(written_at or utc_now()),
                "payload": dict(payload),
            }
        )

    # -- readers -----------------------------------------------------------
    def _files(self) -> list[Path]:
        folder = self.root / "records"
        return sorted(folder.glob("*.jsonl")) if folder.exists() else []

    def records(self, kind: str | None = None) -> Iterator[dict[str, Any]]:
        for path in self._files():
            with path.open(encoding="utf-8") as handle:
                for line in handle:
                    if not line.strip():
                        continue
                    record = json.loads(line)
                    if kind is None or record.get("kind") == kind:
                        yield record

    def forecasts(self, **filters: str) -> list[dict[str, Any]]:
        return [
            r for r in self.records(kind="forecast")
            if all(r.get(k) == v for k, v in filters.items())
        ]

    def observations(self, region: str, policy: str = "first") -> dict[str, float]:
        """Map target_time -> value.  ``first`` scores against the value as
        first published (what a forecaster could have been judged on at the
        time); ``latest`` uses the most recent revision."""
        out: dict[str, float] = {}
        for record in self.records(kind="observation"):
            if record["region"] != region:
                continue
            key = record["target_time"]
            if policy == "first" and key in out:
                continue
            out[key] = float(record["value"])
        return out

    # -- verification ------------------------------------------------------
    def verify(self) -> dict[str, Any]:
        expected_prev = GENESIS
        count = 0
        for record in self.records():
            if record.get("seq") != count:
                raise LedgerError(f"record {count} has seq {record.get('seq')}")
            if record.get("prev_hash") != expected_prev:
                raise LedgerError(f"chain broken at seq {count}")
            if record_hash(record) != record.get("hash"):
                raise LedgerError(f"record {count} was modified after it was written")
            if record.get("kind") == "forecast":
                validate_forecast_record(record)
            expected_prev = record["hash"]
            count += 1
        head = self.head()
        if head["count"] != count or head["hash"] != expected_prev:
            raise LedgerError("HEAD.json does not match the last record")
        return {"records": count, "head": expected_prev}
