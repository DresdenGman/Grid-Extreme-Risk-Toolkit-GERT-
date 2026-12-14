"""Open-Meteo ensemble and historical-forecast weather (no key required).

Ensemble members carry the weather uncertainty that dominates load tails.
For ERCOT the system temperature is a load-share weighted average of four
zone points (the same weights GERT's live monitor uses).

The historical-forecast endpoint returns forecasts as they were issued in
the past, which is what an honest hindcast needs (realized reanalysis
weather would leak the future into the replay).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

import httpx
import numpy as np

from observatory.timeutil import iso, parse_utc

ENSEMBLE_URL = "https://ensemble-api.open-meteo.com/v1/ensemble"
HISTORICAL_FORECAST_URL = "https://historical-forecast-api.open-meteo.com/v1/forecast"

ERCOT_POINTS: tuple[tuple[str, float, float, float], ...] = (
    ("NORTH", 32.7767, -96.7970, 0.3448663984031006),
    ("SOUTH", 29.4241, -98.4936, 0.26127382930701115),
    ("WEST", 31.9973, -102.0779, 0.1319804768720815),
    ("HOUSTON", 29.7604, -95.3698, 0.2618792954178068),
)

_MEMBER = re.compile(r"^temperature_2m(?:_member(\d+))?$")


@dataclass(frozen=True)
class RawWeather:
    raw: bytes
    request: dict[str, Any]


@dataclass
class EnsembleTemperature:
    times: list[str]
    members: np.ndarray  # shape (n_members, n_times), weighted system temperature in C

    def at(self, target_time: str) -> np.ndarray | None:
        try:
            index = self.times.index(target_time)
        except ValueError:
            return None
        column = self.members[:, index]
        return column[np.isfinite(column)]


def fetch_ensemble(
    points: Sequence[tuple[str, float, float, float]] = ERCOT_POINTS,
    forecast_days: int = 8,
    model: str = "gfs_seamless",
    client: httpx.Client | None = None,
) -> list[RawWeather]:
    own = client is None
    client = client or httpx.Client(timeout=60.0)
    out: list[RawWeather] = []
    try:
        for name, lat, lon, _ in points:
            params = {
                "latitude": lat,
                "longitude": lon,
                "hourly": "temperature_2m",
                "models": model,
                "forecast_days": forecast_days,
                "timezone": "GMT",
            }
            response = client.get(ENSEMBLE_URL, params=params)
            response.raise_for_status()
            out.append(RawWeather(response.content, {"url": ENSEMBLE_URL, "point": name, **params}))
    finally:
        if own:
            client.close()
    return out


def parse_ensemble(
    raw_by_point: Mapping[str, bytes],
    points: Sequence[tuple[str, float, float, float]] = ERCOT_POINTS,
) -> EnsembleTemperature:
    weights = {name: weight for name, _, _, weight in points}
    total_weight = sum(weights[name] for name in raw_by_point)
    times: list[str] | None = None
    combined: np.ndarray | None = None
    for name, raw in raw_by_point.items():
        hourly = json.loads(raw.decode("utf-8"))["hourly"]
        point_times = [iso(parse_utc(t)) for t in hourly["time"]]
        columns = sorted(
            (int(m.group(1) or 0), key)
            for key in hourly
            if (m := _MEMBER.match(key))
        )
        matrix = np.array(
            [[np.nan if v is None else float(v) for v in hourly[key]] for _, key in columns]
        )
        if times is None:
            times = point_times
            combined = np.zeros_like(matrix)
        if point_times != times or matrix.shape != combined.shape:
            raise ValueError("ensemble points returned different grids")
        combined = combined + matrix * (weights[name] / total_weight)
    if times is None or combined is None:
        raise ValueError("no ensemble data")
    return EnsembleTemperature(times=times, members=combined)


def fetch_historical_forecast(
    start_date: str,
    end_date: str,
    points: Sequence[tuple[str, float, float, float]] = ERCOT_POINTS,
    client: httpx.Client | None = None,
) -> list[RawWeather]:
    own = client is None
    client = client or httpx.Client(timeout=60.0)
    out: list[RawWeather] = []
    try:
        for name, lat, lon, _ in points:
            params = {
                "latitude": lat,
                "longitude": lon,
                "start_date": start_date,
                "end_date": end_date,
                "hourly": "temperature_2m",
                "timezone": "GMT",
            }
            response = client.get(HISTORICAL_FORECAST_URL, params=params)
            response.raise_for_status()
            out.append(
                RawWeather(response.content, {"url": HISTORICAL_FORECAST_URL, "point": name, **params})
            )
    finally:
        if own:
            client.close()
    return out


def weighted_series(
    raw_by_point: Mapping[str, bytes],
    points: Sequence[tuple[str, float, float, float]] = ERCOT_POINTS,
) -> dict[str, float]:
    """Load-weighted single series (deterministic forecast or reanalysis)."""
    ensemble = parse_ensemble(raw_by_point, points)
    values = ensemble.members[0]
    return {t: float(v) for t, v in zip(ensemble.times, values) if np.isfinite(v)}
