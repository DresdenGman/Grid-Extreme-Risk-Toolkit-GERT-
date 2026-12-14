"""EIA-930 Hourly Electric Grid Monitor (U.S. Energy Information Administration).

One adapter covers every U.S. balancing authority.  For each respondent the
API publishes hourly demand (``D``) and the balancing authority's own
day-ahead demand forecast (``DF``) -- the operator baseline that GERT's
uncertainty layer sits on top of.

Time convention: the API ``period`` for ``frequency=hourly`` is a UTC hour
label (EIA-930 hours are hour-ending).  The observatory uses that label as
``target_time`` for both demand and forecasts, so they always align.

``EIA_API_KEY`` is a free key from https://www.eia.gov/opendata/register.php.
Without one the public ``DEMO_KEY`` is used, which is heavily rate-limited
and only suitable for development.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable

import httpx

from observatory.timeutil import iso, parse_utc

BASE_URL = "https://api.eia.gov/v2/electricity/rto/region-data/data/"
PAGE_LENGTH = 5000

# GERT region id -> EIA-930 respondent code.  ERCOT is the deep pilot; the
# others get load-tail coverage through the same adapter.
RESPONDENTS: dict[str, str] = {
    "ERCOT_SYSTEM": "ERCO",
    "CAISO": "CISO",
    "PJM": "PJM",
    "MISO": "MISO",
    "NYISO": "NYIS",
    "ISONE": "ISNE",
    "SPP": "SWPP",
}


@dataclass
class EIASeries:
    respondent: str
    demand: dict[str, float] = field(default_factory=dict)
    day_ahead_forecast: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class RawPage:
    raw: bytes
    request: dict[str, Any]


def api_key() -> str:
    return os.getenv("EIA_API_KEY", "").strip() or "DEMO_KEY"


def build_params(
    respondent: str, start: datetime, end: datetime, offset: int, key: str
) -> list[tuple[str, str]]:
    return [
        ("api_key", key),
        ("frequency", "hourly"),
        ("data[0]", "value"),
        ("facets[respondent][]", respondent),
        ("facets[type][]", "D"),
        ("facets[type][]", "DF"),
        ("start", parse_utc(start).strftime("%Y-%m-%dT%H")),
        ("end", parse_utc(end).strftime("%Y-%m-%dT%H")),
        ("sort[0][column]", "period"),
        ("sort[0][direction]", "asc"),
        ("offset", str(offset)),
        ("length", str(PAGE_LENGTH)),
    ]


def fetch_pages(
    respondent: str,
    start: datetime,
    end: datetime,
    client: httpx.Client | None = None,
    key: str | None = None,
) -> list[RawPage]:
    key = key or api_key()
    own = client is None
    client = client or httpx.Client(timeout=60.0)
    pages: list[RawPage] = []
    try:
        offset = 0
        while True:
            params = build_params(respondent, start, end, offset, key)
            response = _get_with_backoff(client, params)
            payload = response.json()
            pages.append(
                RawPage(
                    raw=response.content,
                    request={
                        "url": BASE_URL,
                        "respondent": respondent,
                        "start": iso(start),
                        "end": iso(end),
                        "offset": offset,
                        "api_key": key,
                    },
                )
            )
            rows = payload.get("response", {}).get("data", [])
            total = int(payload.get("response", {}).get("total", 0) or 0)
            offset += len(rows)
            if not rows or offset >= total:
                break
    finally:
        if own:
            client.close()
    return pages


def _get_with_backoff(client: httpx.Client, params: list[tuple[str, str]], tries: int = 7) -> httpx.Response:
    """GET with exponential backoff on 429/5xx (DEMO_KEY is tightly limited)."""
    delay = 5.0
    for attempt in range(tries):
        response = client.get(BASE_URL, params=params)
        if response.status_code not in (429, 500, 502, 503, 504) or attempt == tries - 1:
            response.raise_for_status()
            return response
        retry_after = response.headers.get("Retry-After", "")
        wait = float(retry_after) if retry_after.isdigit() else delay
        time.sleep(min(wait, 120.0))
        delay *= 2
    raise RuntimeError("unreachable")


def parse_pages(raw_pages: Iterable[bytes], respondent: str) -> EIASeries:
    series = EIASeries(respondent=respondent)
    for raw in raw_pages:
        payload = json.loads(raw.decode("utf-8"))
        for row in payload.get("response", {}).get("data", []):
            if row.get("respondent") != respondent:
                continue
            value = row.get("value")
            if value in (None, ""):
                continue
            try:
                number = float(value)
            except (TypeError, ValueError):
                continue
            if number <= 0:
                continue
            stamp = iso(parse_utc(row["period"]))
            if row.get("type") == "D":
                series.demand[stamp] = number
            elif row.get("type") == "DF":
                series.day_ahead_forecast[stamp] = number
    return series


# -- bulk six-month files (no key, no rate limit) ---------------------------
BULK_URL = "https://www.eia.gov/electricity/gridmonitor/sixMonthFiles/EIA930_BALANCE_{year}_{half}.csv"


def bulk_files(start: datetime, end: datetime) -> list[str]:
    start, end = parse_utc(start), parse_utc(end)
    urls = []
    for year in range(start.year, end.year + 1):
        for half, months in (("Jan_Jun", (1, 6)), ("Jul_Dec", (7, 12))):
            first = datetime(year, months[0], 1, tzinfo=start.tzinfo)
            last = datetime(year + (months[1] == 12), (months[1] % 12) + 1, 1, tzinfo=start.tzinfo)
            if first <= end and last > start:
                urls.append(BULK_URL.format(year=year, half=half))
    return urls


def extract_bulk(
    text_lines: Iterable[str], respondent: str, start: datetime, end: datetime
) -> bytes:
    """Filter one bulk CSV to a respondent and window, re-encoded in the API's
    JSON shape so ``parse_pages`` reads it unchanged."""
    import csv
    from datetime import datetime as _dt, timezone as _tz

    reader = csv.DictReader(text_lines)
    data = []
    start, end = parse_utc(start), parse_utc(end)
    for row in reader:
        if row.get("Balancing Authority") != respondent:
            continue
        stamp = _dt.strptime(row["UTC Time at End of Hour"], "%m/%d/%Y %I:%M:%S %p").replace(tzinfo=_tz.utc)
        if not start <= stamp <= end:
            continue
        period = stamp.strftime("%Y-%m-%dT%H")
        for column, kind in (("Demand (MW)", "D"), ("Demand Forecast (MW)", "DF")):
            value = (row.get(column) or "").replace(",", "").strip()
            if value:
                data.append({"period": period, "respondent": respondent, "type": kind, "value": value})
    payload = {"response": {"total": len(data), "data": data, "source": "EIA-930 six-month bulk file"}}
    return json.dumps(payload, sort_keys=True).encode("utf-8")


def fetch_bulk(
    respondent: str, start: datetime, end: datetime, client: httpx.Client | None = None
) -> list[RawPage]:
    """Stream each six-month file once; keep only the respondent's rows.

    The snapshot stores the extracted rows; the request records the source
    URL and the SHA-256 of the full file as served, so the extract can be
    checked against EIA's file."""
    import hashlib

    own = client is None
    client = client or httpx.Client(timeout=300.0, follow_redirects=True)
    pages: list[RawPage] = []
    try:
        for url in bulk_files(start, end):
            digest = hashlib.sha256()
            lines: list[str] = []
            with client.stream("GET", url) as response:
                response.raise_for_status()
                buffer = b""
                for chunk in response.iter_bytes():
                    digest.update(chunk)
                    buffer += chunk
                    *complete, buffer = buffer.split(b"\n")
                    for raw_line in complete:
                        line = raw_line.decode("utf-8-sig", errors="replace")
                        if not lines or line.startswith(respondent + ","):
                            lines.append(line)
                if buffer:
                    lines.append(buffer.decode("utf-8", errors="replace"))
            raw = extract_bulk(lines, respondent, start, end)
            pages.append(
                RawPage(
                    raw=raw,
                    request={
                        "url": url,
                        "respondent": respondent,
                        "start": iso(start),
                        "end": iso(end),
                        "full_file_sha256": digest.hexdigest(),
                    },
                )
            )
    finally:
        if own:
            client.close()
    return pages
