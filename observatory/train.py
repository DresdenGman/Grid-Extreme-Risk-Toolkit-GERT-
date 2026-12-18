"""Bootstrap the uncertainty layer from public history.

Training pairs: ERCOT's own day-ahead demand forecast and actual demand, both
from EIA-930, joined with the load-weighted system temperature from the
Open-Meteo historical-forecast archive (forecasts as issued, not
reanalysis).  Every raw response goes into the snapshot store and its hash
is written into the model metadata, so the training set can be rebuilt
byte-for-byte even if the upstream data is later revised.

The last ``holdout_days`` are held out and reported as a retrospective
backtest.  A retrospective backtest is *not* a gate: the only gate is the
prospective ledger.  Once the ledger holds enough scored, as-issued pairs,
``--from-ledger`` retrains on those instead (true lead times and ensemble
spread included).

Usage::

    python -m observatory.train --start 2023-01-01 --end 2026-12-10 \
        --data ledger-data
"""

from __future__ import annotations

import argparse
import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import numpy as np

from observatory.ledger import Ledger
from observatory.snapshot import SnapshotStore
from observatory.sources import eia930, open_meteo
from observatory.timeutil import iso, parse_utc, utc_now
from observatory.uncertainty import MODEL_ID, FeatureRow, UncertaintyLayer
from observatory.scenarios import estimate_rho

DAY_AHEAD_HORIZON_H = 24.0


def fetch_history(start: str, end: str, store: SnapshotStore) -> tuple[eia930.EIASeries, dict[str, float], list[str]]:
    hashes: list[str] = []
    # Long ranges come from the keyless six-month bulk files.
    pages = eia930.fetch_bulk("ERCO", parse_utc(start), parse_utc(end) + timedelta(hours=23))
    for page in pages:
        hashes.append(store.put(page.raw, source="eia930-bulk", request=page.request).sha256)
    series = eia930.parse_pages([p.raw for p in pages], "ERCO")

    raw_weather = open_meteo.fetch_historical_forecast(start, end)
    by_point: dict[str, bytes] = {}
    for item in raw_weather:
        hashes.append(store.put(item.raw, source="open-meteo-historical-forecast", request=item.request).sha256)
        by_point[item.request["point"]] = item.raw
    temperature = open_meteo.weighted_series(by_point)
    return series, temperature, hashes


def history_from_store(
    start: str, end: str, store: SnapshotStore
) -> tuple[eia930.EIASeries, dict[str, float], list[str]] | None:
    """Rebuild the training inputs from stored bytes when a previous fetch of
    the same range exists -- no network, and byte-identical inputs."""
    eia: dict[str, str] = {}
    weather: dict[str, str] = {}
    want_start, want_end = iso(parse_utc(start)), iso(parse_utc(end) + timedelta(hours=23))
    for entry in store.manifest():
        request = entry.get("request", {})
        if entry["source"] == "eia930-bulk" and request.get("start") == want_start and request.get("end") == want_end:
            eia[request["url"]] = entry["sha256"]
        if (
            entry["source"] == "open-meteo-historical-forecast"
            and request.get("start_date") == start
            and request.get("end_date") == end
        ):
            weather[request["point"]] = entry["sha256"]
    needed = eia930.bulk_files(parse_utc(start), parse_utc(end))
    if any(url not in eia for url in needed) or len(weather) < len(open_meteo.ERCOT_POINTS):
        return None
    pages = [store.get(eia[url]) for url in needed]
    series = eia930.parse_pages(pages, "ERCO")
    temperature = open_meteo.weighted_series({k: store.get(v) for k, v in weather.items()})
    return series, temperature, sorted(set(eia.values()) | set(weather.values()))


def _hour_start(label: str) -> str:
    """EIA/ERCOT labels mark the hour end; weather is an instantaneous value.
    Use the temperature at the start of the hour."""
    return iso(parse_utc(label) - timedelta(hours=1))


def build_rows(series: eia930.EIASeries, temperature: dict[str, float]) -> tuple[list[FeatureRow], list[float]]:
    rows: list[FeatureRow] = []
    actual: list[float] = []
    for stamp in sorted(series.demand):
        official = series.day_ahead_forecast.get(stamp)
        if official is None:
            continue
        rows.append(
            FeatureRow(
                target_time=stamp,
                horizon_h=DAY_AHEAD_HORIZON_H,
                official_mw=official,
                temp_mean_c=temperature.get(_hour_start(stamp), float("nan")),
            )
        )
        actual.append(series.demand[stamp])
    return rows, actual


def rows_from_ledger(ledger: Ledger, region: str = "ERCOT_SYSTEM") -> tuple[list[FeatureRow], list[float]]:
    observed = ledger.observations(region)
    rows: list[FeatureRow] = []
    actual: list[float] = []
    for record in ledger.forecasts(issuer="ercot-official", region=region):
        value = observed.get(record["target_time"])
        if value is None:
            continue
        context = record.get("context") or {}
        rows.append(
            FeatureRow(
                target_time=record["target_time"],
                horizon_h=float(record["horizon_h"]),
                official_mw=float(record["quantiles"]["0.5"]),
                temp_mean_c=_nan(context.get("temp_mean_c")),
                temp_spread_c=_nan(context.get("temp_spread_c")),
            )
        )
        actual.append(value)
    return rows, actual


def _nan(value: Any) -> float:
    return float("nan") if value is None else float(value)


def holdout_report(
    layer: UncertaintyLayer,
    rows: list[FeatureRow],
    actual: list[float],
    feedback_delay_h: int = 24,
) -> dict[str, Any]:
    """Replay the holdout hour by hour as the service would run it: each
    forecast uses the ACI offsets learned from hours observed at least
    ``feedback_delay_h`` earlier.  Reports coverage with and without ACI."""
    from observatory.aci import QuantileTracker
    from observatory.scoring import horizon_bucket

    tracker = QuantileTracker()
    static = layer.predict(rows, extra_tail=())
    pending: list[tuple[float, FeatureRow, dict[float, float], float]] = []
    adaptive: list[dict[float, float]] = []
    for row, value in zip(rows, actual):
        now = parse_utc(row.target_time).timestamp()
        ready = [p for p in pending if p[0] <= now - feedback_delay_h * 3600]
        pending = [p for p in pending if p[0] > now - feedback_delay_h * 3600]
        for _, past_row, past_q, past_y in ready:
            for tau in layer.quantiles:
                tracker.update(tau, horizon_bucket(past_row.horizon_h), past_q[tau], past_y, past_row.official_mw, past_row.target_time)
        q = layer.predict([row], tracker=tracker, extra_tail=())[0]
        adaptive.append(q)
        pending.append((now, row, q, value))
    y = np.asarray(actual)
    report: dict[str, Any] = {
        "n": len(rows),
        "kind": "retrospective holdout, not a gate",
        "feedback_delay_h": feedback_delay_h,
        "official_mae_mw": round(float(np.mean(np.abs(y - np.array([r.official_mw for r in rows])))), 1),
    }
    for tau in layer.quantiles:
        report[f"coverage_q{round(tau * 100)}_static"] = round(float(np.mean(y <= np.array([p[tau] for p in static]))), 4)
        report[f"coverage_q{round(tau * 100)}_with_aci"] = round(float(np.mean(y <= np.array([p[tau] for p in adaptive]))), 4)
    return report


def baseline_statistics(rows: list[FeatureRow], actual: list[float]) -> dict[str, Any]:
    """Frozen statistics for the simple baselines that share the ledger.

    * static residual quantiles   -> official forecast + unconditional error
    * month x hour climatology    -> quantiles of load itself
    * weekly persistence residual -> load one week earlier + its error
    """
    from zoneinfo import ZoneInfo

    from observatory.uncertainty import QUANTILES, empirical_residual_quantiles

    central = ZoneInfo("America/Chicago")
    y = np.asarray(actual, dtype=float)
    official = np.array([r.official_mw for r in rows])
    static = empirical_residual_quantiles(y - official)

    by_cell: dict[str, list[float]] = {}
    by_time = {r.target_time: v for r, v in zip(rows, actual)}
    weekly: list[float] = []
    for r, value in zip(rows, actual):
        local = parse_utc(r.target_time).astimezone(central)
        by_cell.setdefault(f"{local.month}-{local.hour}", []).append(value)
        prior = by_time.get(iso(parse_utc(r.target_time) - timedelta(hours=168)))
        if prior is not None:
            weekly.append(value - prior)
    climatology = {
        cell: {f"{q:.6g}": round(float(np.quantile(v, q)), 1) for q in QUANTILES}
        for cell, v in sorted(by_cell.items())
        if len(v) >= 30
    }
    return {
        "static_residual_quantiles": {f"{k:.6g}": round(v, 1) for k, v in static.items()},
        "weekly_persistence_residual_quantiles": {
            f"{k:.6g}": round(v, 1) for k, v in empirical_residual_quantiles(weekly).items()
        },
        "climatology_month_hour": climatology,
    }


def train(
    rows: list[FeatureRow],
    actual: list[float],
    out: Path,
    provenance: dict[str, Any],
    holdout_days: int = 90,
) -> dict[str, Any]:
    if not rows:
        raise SystemExit("no training rows")
    cutoff = parse_utc(rows[-1].target_time) - timedelta(days=holdout_days)
    train_idx = [i for i, r in enumerate(rows) if parse_utc(r.target_time) <= cutoff]
    test_idx = [i for i, r in enumerate(rows) if parse_utc(r.target_time) > cutoff]
    layer = UncertaintyLayer().fit([rows[i] for i in train_idx], [actual[i] for i in train_idx])
    report = holdout_report(layer, [rows[i] for i in test_idx], [actual[i] for i in test_idx]) if test_idx else {}
    # Refit on everything for serving; the holdout numbers describe the
    # train-on-earlier configuration only.
    layer = UncertaintyLayer().fit(rows, actual)
    residuals = np.asarray(actual) - np.array([r.official_mw for r in rows])
    layer.metadata.update(baseline_statistics(rows, actual))
    layer.metadata.update(
        {
            "trained_at": iso(utc_now()),
            "first_target": rows[0].target_time,
            "last_target": rows[-1].target_time,
            "holdout_days": holdout_days,
            "retrospective_holdout": report,
            "residual_lag1_rho": round(estimate_rho(residuals), 4),
            "tail_model": layer.tail.as_dict() if layer.tail else None,
            **provenance,
        }
    )
    layer.save(out)
    return layer.metadata


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--start", default="2023-01-01")
    parser.add_argument("--end", default=None)
    parser.add_argument("--data", default="ledger-data")
    parser.add_argument("--from-ledger", action="store_true")
    parser.add_argument("--holdout-days", type=int, default=90)
    args = parser.parse_args(argv)

    data = Path(args.data)
    out = data / "models" / MODEL_ID
    if args.from_ledger:
        ledger = Ledger(data / "ledger")
        rows, actual = rows_from_ledger(ledger)
        provenance = {"training_source": "ledger (as-issued ERCOT forecasts)", "ledger_head": ledger.head()["hash"]}
    else:
        end = args.end or (utc_now() - timedelta(days=2)).strftime("%Y-%m-%d")
        store = SnapshotStore(data / "snapshots")
        cached = history_from_store(args.start, end, store)
        series, temperature, hashes = cached or fetch_history(args.start, end, store)
        rows, actual = build_rows(series, temperature)
        provenance = {
            "training_source": "EIA-930 six-month bulk files: ERCO day-ahead demand forecast and demand; Open-Meteo historical-forecast temperature",
            "training_snapshots": sorted(set(hashes)),
            "bootstrap_note": "day-ahead pairs only (horizon fixed at 24 h, no ensemble spread); per-horizon behaviour is learned online by ACI and by --from-ledger retraining",
        }
    metadata = train(rows, actual, out, provenance, args.holdout_days)
    print(json.dumps({k: metadata[k] for k in ("model_id", "training_rows", "retrospective_holdout", "tail_model")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
