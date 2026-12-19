"""Hindcast theatre: what would GERT have said, using only what was known?

For each historical case the replay uses ERCOT's *own day-ahead forecast*
for each hour (EIA-930 ``DF``) and temperatures from the Open-Meteo
historical-forecast archive (forecasts as issued, not reanalysis), then runs
the current uncertainty layer.  Every case is labelled honestly:

* ``out_of_sample`` -- the case lies outside the model's training span;
* ``in_sample``     -- the model was trained on these hours; the replay is
                       illustrative and says nothing about skill.

Usage::

    python -m observatory.hindcast --data ledger-data --out public/observatory/hindcast
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

import numpy as np

from observatory.snapshot import SnapshotStore
from observatory.sources import eia930, open_meteo
from observatory.timeutil import iso, parse_utc, utc_now
from observatory.uncertainty import MODEL_ID, FeatureRow, UncertaintyLayer


@dataclass(frozen=True)
class Case:
    case_id: str
    title: str
    start: str  # YYYY-MM-DD, local-ish window (UTC dates)
    end: str


CASES: tuple[Case, ...] = (
    Case("winter-storm-2021", "Winter Storm Uri, February 2021", "2021-02-13", "2021-02-17"),
    Case("winter-storm-2024", "January 2024 cold snap", "2024-01-14", "2024-01-17"),
    Case("summer-2023", "August 2023 heat", "2023-08-09", "2023-08-11"),
    Case("spring-2023", "April 2023 shoulder season", "2023-04-10", "2023-04-12"),
)


def replay(case: Case, layer: UncertaintyLayer, store: SnapshotStore) -> dict[str, Any]:
    start = parse_utc(case.start)
    end = parse_utc(case.end) + timedelta(hours=23)
    pages = eia930.fetch_bulk("ERCO", start, end)
    hashes = [store.put(p.raw, source="eia930-bulk", request=p.request).sha256 for p in pages]
    series = eia930.parse_pages([p.raw for p in pages], "ERCO")

    temperature: dict[str, float] = {}
    weather_note = "Open-Meteo historical-forecast archive"
    try:
        raw = open_meteo.fetch_historical_forecast(case.start, case.end)
        hashes += [store.put(r.raw, source="open-meteo-historical-forecast", request=r.request).sha256 for r in raw]
        temperature = open_meteo.weighted_series({r.request["point"]: r.raw for r in raw})
    except Exception as exc:  # archive coverage varies by year
        weather_note = f"no archived forecast weather for this window ({type(exc).__name__}); temperature feature left missing"

    rows: list[FeatureRow] = []
    actual: list[float] = []
    for stamp in sorted(series.demand):
        official = series.day_ahead_forecast.get(stamp)
        if official is None:
            continue
        rows.append(
            FeatureRow(
                target_time=stamp,
                horizon_h=24.0,
                official_mw=official,
                temp_mean_c=temperature.get(iso(parse_utc(stamp) - timedelta(hours=1)), float("nan")),
            )
        )
        actual.append(series.demand[stamp])
    if not rows:
        return {"case": case.__dict__, "error": "EIA-930 has no day-ahead forecast for this window"}

    predictions = layer.predict(rows)
    first = parse_utc(layer.metadata.get("first_target", "1970-01-01T00:00:00Z"))
    last = parse_utc(layer.metadata.get("last_target", "1970-01-01T00:00:00Z"))
    in_sample = any(first <= parse_utc(r.target_time) <= last for r in rows)
    hours = []
    for row, value, q in zip(rows, actual, predictions):
        hours.append(
            {
                "target_time": row.target_time,
                "actual_mw": value,
                "official_mw": row.official_mw,
                **{f"gert_q{_label(t)}": round(v, 1) for t, v in sorted(q.items())},
            }
        )
    y = np.array(actual)
    official = np.array([r.official_mw for r in rows])
    q99 = np.array([p[0.99] for p in predictions])
    return {
        "case": case.__dict__,
        "model_id": layer.metadata.get("model_id", MODEL_ID),
        "sample": "in_sample" if in_sample else "out_of_sample",
        "sample_note": (
            "The model was trained on these hours; this replay is illustrative only."
            if in_sample
            else "These hours are outside the model's training span."
        ),
        "weather": weather_note,
        "inputs": sorted(set(hashes)),
        "summary": {
            "hours": len(rows),
            "peak_actual_mw": float(y.max()),
            "peak_official_mw": float(official.max()),
            "hours_actual_above_official": int(np.sum(y > official)),
            "hours_actual_above_gert_q99": int(np.sum(y > q99)),
            "max_shortfall_vs_official_mw": round(float(np.max(y - official)), 1),
        },
        "hours": hours,
        "caveat": "Demand is metered load. In February 2021 ERCOT shed load, so recorded demand understates what customers would have used.",
    }


def _label(tau: float) -> str:
    return f"{tau * 100:g}".replace(".", "")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Replay historical cases with the current layer")
    parser.add_argument("--data", default="ledger-data")
    parser.add_argument("--out", default="public/observatory/hindcast")
    parser.add_argument("--case", action="append")
    args = parser.parse_args(argv)
    data = Path(args.data)
    layer = UncertaintyLayer.load(data / "models" / MODEL_ID)
    store = SnapshotStore(data / "snapshots")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    index = []
    for case in CASES:
        if args.case and case.case_id not in args.case:
            continue
        result = replay(case, layer, store)
        result["generated_at"] = iso(utc_now())
        (out / f"{case.case_id}.json").write_text(json.dumps(result, indent=1) + "\n")
        index.append({"case_id": case.case_id, "title": case.title, "sample": result.get("sample"), "summary": result.get("summary"), "error": result.get("error")})
        print(case.case_id, result.get("sample"), result.get("summary") or result.get("error"))
    (out / "index.json").write_text(json.dumps({"cases": index}, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
