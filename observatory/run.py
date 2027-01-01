"""The observatory cycle, run every six hours by ``.github/workflows/observatory.yml``.

    python -m observatory.run cycle --data ledger-data --public public/observatory

One cycle:

1. snapshot   download ERCOT public reports + weather ensemble; store bytes
2. observe    append new/revised actual-load observations to the ledger
3. learn      feed newly observed hours to the ACI trackers (delayed feedback)
4. issue      on issue hours, write every issuer's forecasts to the ledger
5. adequacy   simulate the net margin for the next 168 hours
6. score      recompute scores, gates and the arena leaderboard from the ledger
7. publish    write static JSON for the website, the bulletin and the RSS feed
8. verify     re-verify the hash chain and every snapshot it references
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol

import numpy as np

from observatory import adequacy as adequacy_mod
from observatory import arena, bulletin, gates, scoring
from observatory.aci import QuantileTracker
from observatory.ledger import Forecast, Ledger, Observation
from observatory.snapshot import SnapshotStore
from observatory.sources import ercot_mis, open_meteo
from observatory.timeutil import floor_hour, iso, parse_utc, utc_now
from observatory.uncertainty import MODEL_ID, FeatureRow, UncertaintyLayer

REGION = "ERCOT_SYSTEM"
SOURCE_OUTAGE_EXIT = 3  # completed cycle, publish its evidence before failing the job
ISSUE_HOURS_UTC = (0, 6, 12, 18)
HORIZONS_H = (1, 2, 3, 6, 12, 18, 24, 30, 36, 48, 72, 96, 120, 144, 168)
OFFICIAL = ("ercot-official", "np3-561-cd-seven-day")
GERT = ("gert", MODEL_ID)
STATIC = ("gert-baseline", "official-plus-static-residual-v1")
CLIMATOLOGY = ("gert-baseline", "climatology-month-hour-v1")
PERSISTENCE = ("gert-baseline", "weekly-persistence-v1")


class Fetcher(Protocol):
    def ercot_latest(self, report_type_id: int) -> tuple[ercot_mis.MISDocument, bytes]: ...
    def ercot_recent(self, report_type_id: int, count: int) -> list[tuple[ercot_mis.MISDocument, bytes]]: ...
    def ensemble(self) -> list[open_meteo.RawWeather]: ...


class LiveFetcher:
    def __init__(self) -> None:
        self.client = ercot_mis.client()

    def ercot_latest(self, report_type_id: int) -> tuple[ercot_mis.MISDocument, bytes]:
        doc = ercot_mis.latest_csv(report_type_id, self.client)
        return doc, ercot_mis.download(doc, self.client).raw

    def ercot_recent(self, report_type_id: int, count: int) -> list[tuple[ercot_mis.MISDocument, bytes]]:
        docs = sorted(
            (d for d in ercot_mis.list_documents(report_type_id, self.client) if d.is_csv),
            key=lambda d: d.published_utc,
        )[-count:]
        return [(d, ercot_mis.download(d, self.client).raw) for d in docs]

    def ensemble(self) -> list[open_meteo.RawWeather]:
        return open_meteo.fetch_ensemble()


@dataclass
class Inputs:
    official: dict[str, float] = field(default_factory=dict)
    official_doc: ercot_mis.MISDocument | None = None
    adequacy: dict[str, ercot_mis.AdequacyHour] = field(default_factory=dict)
    wind: dict[str, ercot_mis.RenewableHour] = field(default_factory=dict)
    solar: dict[str, ercot_mis.RenewableHour] = field(default_factory=dict)
    actual: dict[str, float] = field(default_factory=dict)
    ensemble: open_meteo.EnsembleTemperature | None = None
    hashes: dict[str, list[str]] = field(default_factory=dict)


def snapshot(fetcher: Fetcher, store: SnapshotStore, now: datetime, log: Callable[[str], None]) -> Inputs:
    inputs = Inputs()

    def keep(name: str, doc: ercot_mis.MISDocument, raw: bytes) -> str:
        ref = store.put(raw, source=f"ercot-mis:{doc.report_type_id}", request=ercot_mis.document_request(doc), fetched_at=now)
        inputs.hashes.setdefault(name, []).append(ref.sha256)
        return ercot_mis.csv_text(raw)

    for name, report, apply in (
        ("official", ercot_mis.LOAD_FORECAST, lambda t: inputs.official.update(ercot_mis.parse_load_forecast(t))),
        ("adequacy", ercot_mis.SYSTEM_ADEQUACY, lambda t: inputs.adequacy.update(ercot_mis.parse_system_adequacy(t))),
        ("wind", ercot_mis.WIND, lambda t: inputs.wind.update(ercot_mis.parse_renewables(t, "STWPF_SYSTEM_WIDE"))),
        ("solar", ercot_mis.SOLAR, lambda t: inputs.solar.update(ercot_mis.parse_renewables(t, "STPPF_SYSTEM_WIDE"))),
    ):
        try:
            doc, raw = fetcher.ercot_latest(report)
            apply(keep(name, doc, raw))
            if name == "official":
                inputs.official_doc = doc
        except Exception as exc:  # one missing report must not stop the cycle
            log(f"snapshot {name}: {type(exc).__name__}: {exc}")
    try:
        for doc, raw in fetcher.ercot_recent(ercot_mis.ACTUAL_LOAD, 3):
            inputs.actual.update(ercot_mis.parse_actual_load(keep("actual", doc, raw)))
    except Exception as exc:
        log(f"snapshot actual: {type(exc).__name__}: {exc}")
    try:
        raw_points = fetcher.ensemble()
        for item in raw_points:
            ref = store.put(item.raw, source="open-meteo-ensemble", request=item.request, fetched_at=now)
            inputs.hashes.setdefault("weather", []).append(ref.sha256)
        ensemble = open_meteo.parse_ensemble({r.request["point"]: r.raw for r in raw_points})
        if ensemble.members.shape[1:] != (len(ensemble.times),) or not np.isfinite(ensemble.members).any():
            raise ValueError("no usable ensemble temperatures")
        inputs.ensemble = ensemble
    except Exception as exc:
        log(f"snapshot weather: {type(exc).__name__}: {exc}")
    return inputs


def record_source_health(ledger: Ledger, inputs: Inputs, now: datetime) -> dict[str, dict[str, Any]]:
    """Track parsed inputs. A repeated daily actual-load report is still available."""
    available = {
        "official": any(parse_utc(t) > now for t in inputs.official),
        "actual": any(parse_utc(t) <= now for t in inputs.actual),
        "adequacy": bool(inputs.adequacy),
        "wind": any(row.forecast_mw is not None for row in inputs.wind.values()),
        "solar": any(row.forecast_mw is not None for row in inputs.solar.values()),
        "weather": inputs.ensemble is not None,
    }
    previous = {}
    for record in ledger.records(kind="source_health"):
        previous = record["payload"]
    health = {}
    for name, ok in available.items():
        last = previous.get(name, {})
        health[name] = {
            "status": "ok" if ok else "failed",
            "failing_since": None if ok else last.get("failing_since") or iso(now),
            "consecutive_failures": 0 if ok else last.get("consecutive_failures", 0) + 1,
        }
    ledger.append_document("source_health", health, written_at=now)
    return health


def observe(ledger: Ledger, inputs: Inputs, now: datetime) -> int:
    observations = [
        Observation(REGION, parse_utc(t), v, "ercot-mis:NP6-345-CD", (inputs.hashes.get("actual") or [""])[-1])
        for t, v in sorted(inputs.actual.items())
        if parse_utc(t) <= now
    ]
    return len(ledger.append_observations(observations, written_at=now))


def learn(ledger: Ledger, tracker: QuantileTracker) -> int:
    observed = ledger.observations(REGION)
    updates = 0
    records = sorted(
        (r for r in ledger.forecasts(issuer=GERT[0], model_id=GERT[1], region=REGION) if r["target_time"] in observed),
        key=lambda r: (r["target_time"], r["issued_at"]),
    )
    for record in records:
        center = (record.get("context") or {}).get("official_mw")
        if center is None:
            continue
        bucket = scoring.horizon_bucket(float(record["horizon_h"]))
        for key, value in record["quantiles"].items():
            tau = float(key)
            if tau not in (0.5, 0.9, 0.95, 0.99):
                continue
            state = tracker.state(tau, bucket)
            stamp = f"{record['target_time']}|{record['issued_at']}"
            if state.last_target and stamp <= state.last_target:
                continue
            tracker.update(tau, bucket, float(value), observed[record["target_time"]], float(center), stamp)
            updates += 1
    return updates


def _temperature(inputs: Inputs, target: str) -> tuple[float, float]:
    if inputs.ensemble is None:
        return float("nan"), float("nan")
    members = inputs.ensemble.at(iso(parse_utc(target) - timedelta(hours=1)))
    if members is None or members.size == 0:
        return float("nan"), float("nan")
    return float(np.mean(members)), float(np.std(members))


def _q(mapping: Mapping[str, float]) -> dict[float, float]:
    return {float(k): float(v) for k, v in mapping.items()}


def issue(
    ledger: Ledger,
    inputs: Inputs,
    layer: UncertaintyLayer | None,
    tracker: QuantileTracker,
    now: datetime,
    force: bool = False,
) -> int:
    issued_at = floor_hour(now)
    slot = issue_slot(now)
    already = {
        (r["issuer"], r["model_id"])
        for r in ledger.forecasts(region=REGION)
        if parse_utc(r["issued_at"]) >= slot
    }
    if force:
        already = {
            (r["issuer"], r["model_id"])
            for r in ledger.forecasts(region=REGION)
            if r["issued_at"] == iso(issued_at)
        }
    observed = ledger.observations(REGION, policy="latest")
    official_inputs = inputs.hashes.get("official", [])
    weather_inputs = inputs.hashes.get("weather", [])
    batches: dict[tuple[str, str], list[Forecast]] = {}
    from zoneinfo import ZoneInfo

    central = ZoneInfo("America/Chicago")
    for h in HORIZONS_H:
        target = issued_at + timedelta(hours=h)
        if target <= now:
            continue
        key = iso(target)
        official = inputs.official.get(key)
        if official is None:
            continue
        temp_mean, temp_spread = _temperature(inputs, key)
        context = {"official_mw": official, "temp_mean_c": temp_mean, "temp_spread_c": temp_spread}

        def add(who: tuple[str, str], quantiles: Mapping[float, float], extra: list[str]) -> None:
            batches.setdefault(who, []).append(
                Forecast(who[0], who[1], REGION, issued_at, target, quantiles, official_inputs + extra, context=context)
            )

        add(OFFICIAL, {0.5: official}, [])
        if layer is not None:
            row = FeatureRow(key, float(h), official, temp_mean, temp_spread)
            add(GERT, layer.predict([row], tracker=tracker)[0], weather_inputs)
            meta = layer.metadata
            static = meta.get("static_residual_quantiles")
            if static:
                add(STATIC, {t: official + r for t, r in _q(static).items()}, [])
            local = target.astimezone(central)
            cell = (meta.get("climatology_month_hour") or {}).get(f"{local.month}-{local.hour}")
            if cell:
                add(CLIMATOLOGY, _q(cell), [])
            weekly = meta.get("weekly_persistence_residual_quantiles")
            prior = observed.get(iso(target - timedelta(hours=168)))
            if weekly and prior is not None:
                add(PERSISTENCE, {t: prior + r for t, r in _q(weekly).items()}, [])
    written = 0
    for who, forecasts in batches.items():
        if who in already:
            continue
        written += len(ledger.append_forecasts(forecasts, written_at=now))
    return written


def issue_slot(now: datetime) -> datetime:
    """The most recent scheduled issue time at or before ``now``.  A delayed
    scheduled run still issues once per slot, stamped with its real hour."""
    hour = floor_hour(now)
    for back in range(24):
        candidate = hour - timedelta(hours=back)
        if candidate.hour in ISSUE_HOURS_UTC:
            return candidate
    return hour


def adequacy_outlook(inputs: Inputs, layer: UncertaintyLayer | None, tracker: QuantileTracker, now: datetime) -> dict[str, Any]:
    issued_at = floor_hour(now)
    hours: list[adequacy_mod.HourInputs] = []
    fan: list[dict[str, Any]] = []
    for target in sorted(inputs.official):
        t = parse_utc(target)
        horizon = (t - issued_at).total_seconds() / 3600
        if not 0 < horizon <= 168:
            continue
        official = inputs.official[target]
        temp_mean, temp_spread = _temperature(inputs, target)
        quantiles = (
            layer.predict([FeatureRow(target, horizon, official, temp_mean, temp_spread)], tracker=tracker)[0]
            if layer is not None
            else {0.5: official}
        )
        fan.append(
            {
                "target_time": target,
                "official_mw": official,
                **{f"gert_q{f'{tau * 100:g}'.replace('.', '')}": round(v, 1) for tau, v in sorted(quantiles.items())},
                "temp_mean_c": None if np.isnan(temp_mean) else round(temp_mean, 2),
                "temp_spread_c": None if np.isnan(temp_spread) else round(temp_spread, 2),
            }
        )
        cap = inputs.adequacy.get(target)
        if cap is None or layer is None:
            continue
        wind = inputs.wind.get(target)
        solar = inputs.solar.get(target)
        hours.append(
            adequacy_mod.HourInputs(
                target_time=target,
                available_capacity_mw=cap.available_capacity_mw,
                load_quantiles={k: v for k, v in quantiles.items() if k <= 0.99},
                wind_forecast_mw=(wind.forecast_mw or 0.0) if wind else 0.0,
                solar_forecast_mw=(solar.forecast_mw or 0.0) if solar else 0.0,
                temperature_c=temp_mean,
            )
        )
    rho = float((layer.metadata.get("residual_lag1_rho") if layer else None) or 0.9)
    result = adequacy_mod.simulate(hours, load_rho=max(0.0, min(0.98, rho)))
    return {
        "issued_at": iso(issued_at),
        "forecast": {"hours": fan, "official_source": inputs.official_doc.publish_date if inputs.official_doc else None},
        "adequacy": {"hours": result.hours, "window": result.window, "assumptions": result.assumptions},
    }


def score_and_publish(ledger: Ledger, public: Path, spec: dict[str, Any], spec_hash: str, now: datetime) -> dict[str, Any]:
    rows = scoring.join(ledger.forecasts(region=REGION), ledger.observations(REGION, policy=spec["observation_policy"]))
    summary = scoring.summarize(rows, reference_issuer=None)
    reference = spec["skill_reference"]
    # Skill against the hard baseline, on matched hours.
    ref_rows = [r for r in rows if r.issuer == reference["issuer"] and r.model_id == reference["model_id"]]
    ref_loss = {(r.target_time, r.bucket, r.tau): r.loss for r in ref_rows}
    for entry in summary:
        if (entry["issuer"], entry["model_id"]) == (reference["issuer"], reference["model_id"]):
            continue
        pairs = [
            (r.loss, ref_loss[(r.target_time, r.bucket, r.tau)])
            for r in rows
            if (r.issuer, r.model_id, r.bucket, r.tau) == (entry["issuer"], entry["model_id"], entry["bucket"], entry["tau"])
            and (r.target_time, r.bucket, r.tau) in ref_loss
        ]
        if pairs:
            own, ref = np.array(pairs).T
            entry["skill_vs_reference"] = float(1 - own.mean() / ref.mean()) if ref.mean() > 0 else None
    candidates = sorted({(r.issuer, r.model_id) for r in rows if r.issuer == "gert" or r.issuer.startswith("arena:")})
    gate_results = [gates.evaluate(rows, issuer, model_id, spec) for issuer, model_id in candidates]
    boards = {
        bucket: arena.leaderboard(rows, bucket, skill_reference=reference)
        for _, _, bucket in scoring.HORIZON_BUCKETS
    }
    public.mkdir(parents=True, exist_ok=True)
    _write(public / "scores.json", {"generated_at": iso(now), "observation_policy": spec["observation_policy"], "rows": summary})
    _write(public / "gates.json", {"generated_at": iso(now), "spec_version": spec["version"], "spec_sha256": spec_hash, "results": gate_results})
    _write(public / "leaderboard.json", {
        "generated_at": iso(now),
        "skill_reference": reference,
        "minimum_paired_hours": arena.MIN_PAIRED_HOURS,
        "buckets": boards,
    })
    return {"scored_quantiles": len(rows), "gates": gate_results}


def _write(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_jsonable(payload), indent=1, allow_nan=False) + "\n")


def _jsonable(value: Any) -> Any:
    """Plain JSON values, with null for a number that does not exist yet.

    NaN is not valid JSON, and a browser rejects the whole file for one."""
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, (float, np.floating)):
        return float(value) if np.isfinite(value) else None
    return value


def ensure_gate_spec(ledger: Ledger, spec: dict[str, Any], spec_hash: str, now: datetime) -> None:
    for record in ledger.records(kind="gate_spec"):
        if record["payload"].get("sha256") == spec_hash:
            return
    ledger.append_document("gate_spec", {"version": spec["version"], "sha256": spec_hash}, written_at=now)


def cycle(
    data: Path,
    public: Path,
    fetcher: Fetcher | None = None,
    now: datetime | None = None,
    force_issue: bool = False,
    arena_inbox: Path = Path("arena/inbox"),
) -> dict[str, Any]:
    now = now or utc_now()
    log_lines: list[str] = []
    log = log_lines.append
    ledger = Ledger(data / "ledger")
    store = SnapshotStore(data / "snapshots")
    state_dir = data / "state"
    tracker_path = state_dir / "aci.json"
    tracker = QuantileTracker.from_json(json.loads(tracker_path.read_text()) if tracker_path.exists() else None)
    model_dir = data / "models" / MODEL_ID
    layer = UncertaintyLayer.load(model_dir) if (model_dir / "model.joblib").exists() else None
    if layer is None:
        log("no trained uncertainty layer found; issuing official and baseline-free forecasts only")

    spec, spec_hash = gates.load_spec()
    ensure_gate_spec(ledger, spec, spec_hash, now)

    inputs = snapshot(fetcher or LiveFetcher(), store, now, log)
    observed = observe(ledger, inputs, now)
    learned = learn(ledger, tracker)
    issued = issue(ledger, inputs, layer, tracker, now, force=force_issue)
    ingested = arena.ingest(arena_inbox, ledger, state_dir / "arena.json", now)

    outlook = adequacy_outlook(inputs, layer, tracker, now) if inputs.official else None
    scored = score_and_publish(ledger, public, spec, spec_hash, now)
    gert_gate = next((g["overall"] for g in scored["gates"] if g["issuer"] == "gert"), "undecided")
    if outlook is not None:
        _write(public / "forecast.json", outlook["forecast"] | {"issued_at": outlook["issued_at"]})
        _write(public / "adequacy.json", outlook["adequacy"] | {"issued_at": outlook["issued_at"]})
        if issued:
            note = bulletin.compose(outlook["adequacy"], outlook["forecast"], gert_gate, now)
            bulletin.write(note, public)
            ledger.append_document("bulletin", {"sha256": note["sha256"], "level": note["level"]}, written_at=now)

    state_dir.mkdir(parents=True, exist_ok=True)
    tracker_path.write_text(json.dumps(tracker.to_json(), indent=1) + "\n")
    health = record_source_health(ledger, inputs, now)
    verified = ledger.verify()
    corrupt = set(store.verify())
    missing = sorted({h for hs in inputs.hashes.values() for h in hs if h in corrupt})
    status = {
        "generated_at": iso(now),
        "ledger": verified | {"records_by_kind": _count_kinds(ledger)},
        "this_cycle": {
            "source_health": health,
            "observations_written": observed,
            "tracker_updates": learned,
            "forecasts_written": issued,
            "arena": [r.__dict__ for r in ingested],
            "snapshots": {k: len(v) for k, v in inputs.hashes.items()},
            "log": log_lines,
        },
        "model": {
            "id": MODEL_ID,
            "trained": layer is not None,
            "metadata": {k: v for k, v in (layer.metadata if layer else {}).items() if k in ("trained_at", "training_rows", "retrospective_holdout", "tail_model", "training_source", "bootstrap_note")},
        },
        "aci": tracker.to_json(),
        "gate_overall": gert_gate,
        "snapshot_integrity_errors": missing,
    }
    _write(public / "status.json", status)
    return status


def _count_kinds(ledger: Ledger) -> dict[str, int]:
    counts: dict[str, int] = {}
    for record in ledger.records():
        counts[record["kind"]] = counts.get(record["kind"], 0) + 1
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="GERT observatory")
    sub = parser.add_subparsers(dest="command", required=True)
    run_parser = sub.add_parser("cycle", help="run one observatory cycle")
    run_parser.add_argument("--data", default="ledger-data")
    run_parser.add_argument("--public", default="public/observatory")
    run_parser.add_argument("--force-issue", action="store_true")
    run_parser.add_argument("--arena-inbox", default="arena/inbox")
    verify_parser = sub.add_parser("verify", help="verify the ledger chain and snapshots")
    verify_parser.add_argument("--data", default="ledger-data")
    args = parser.parse_args(argv)
    if args.command == "cycle":
        status = cycle(Path(args.data), Path(args.public), force_issue=args.force_issue, arena_inbox=Path(args.arena_inbox))
        print(json.dumps({"ledger": status["ledger"], "this_cycle": status["this_cycle"] | {"arena": len(status["this_cycle"]["arena"])}, "gate": status["gate_overall"]}, indent=1))
        health = status["this_cycle"]["source_health"]
        missing = [name for name in ("official", "actual") if health[name]["consecutive_failures"] >= 2]
        if missing:
            print(f"Missing for at least two consecutive cycles: {', '.join(missing)}", file=sys.stderr)
            return SOURCE_OUTAGE_EXIT
        return 0
    result = Ledger(Path(args.data) / "ledger").verify()
    bad = SnapshotStore(Path(args.data) / "snapshots").verify()
    print(json.dumps({"ledger": result, "corrupt_snapshots": bad}, indent=1))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
