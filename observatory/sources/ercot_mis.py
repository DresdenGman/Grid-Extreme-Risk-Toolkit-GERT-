"""ERCOT Market Information System (MIS) public reports -- no credentials.

Public ("P") MIS reports can be listed and downloaded anonymously.  The
observatory uses five of them:

=========  ====================================================  ===========
report id  report                                                 ERCOT code
=========  ====================================================  ===========
12312      Seven-Day Load Forecast by Weather Zone                NP3-561-CD
13101      Actual System Load by Weather Zone                     NP6-345-CD
12315      Short-Term System Adequacy Report                      NP3-763-CD
13028      Wind Power Production - Hourly Averaged Actual/Fcst    NP4-732-CD
13483      Solar Power Production - Hourly Averaged Actual/Fcst   NP4-737-CD
=========  ====================================================  ===========

Time convention: ERCOT reports use Central Prevailing Time hour-ending
labels ("HourEnding" 1..24, with a DST flag on the repeated fall-back hour).
Every parser converts them to the UTC instant at which the hour *ends*, the
same label the EIA-930 adapter uses, so all sources line up.
"""

from __future__ import annotations

import csv
import io
import json
import zipfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo

import httpx

from observatory.timeutil import iso

LIST_URL = "https://www.ercot.com/misapp/servlets/IceDocListJsonWS"
DOWNLOAD_URL = "https://www.ercot.com/misdownload/servlets/mirDownload"
CENTRAL = ZoneInfo("America/Chicago")
USER_AGENT = "GERT-Observatory/1.0 (+open research; public reports only)"

LOAD_FORECAST = 12312
ACTUAL_LOAD = 13101
SYSTEM_ADEQUACY = 12315
WIND = 13028
SOLAR = 13483


@dataclass(frozen=True)
class MISDocument:
    doc_id: str
    report_type_id: int
    friendly_name: str
    publish_date: str  # ISO with offset, as ERCOT publishes it

    @property
    def is_csv(self) -> bool:
        return self.friendly_name.lower().endswith("csv")

    @property
    def published_utc(self) -> datetime:
        return datetime.fromisoformat(self.publish_date).astimezone(timezone.utc)


@dataclass(frozen=True)
class RawReport:
    document: MISDocument
    raw: bytes  # the zip archive exactly as downloaded


def hour_ending_to_utc(day: str, hour_ending: str, repeated: bool = False) -> datetime:
    """Convert ERCOT (MM/DD/YYYY, 'HH' or 'HH:00', DST flag) to UTC hour end."""
    month, dom, year = (int(part) for part in day.split("/"))
    hour = int(hour_ending.split(":")[0])
    # Hour-ending h means the interval [h-1, h).  Build the *start* in local
    # time (always a real wall-clock hour), then add one hour in UTC.
    start_local = datetime(year, month, dom, hour - 1, 0, fold=1 if repeated else 0, tzinfo=CENTRAL)
    return start_local.astimezone(timezone.utc) + timedelta(hours=1)


def list_documents(report_type_id: int, client: httpx.Client) -> list[MISDocument]:
    response = client.get(LIST_URL, params={"reportTypeId": report_type_id})
    response.raise_for_status()
    docs = response.json()["ListDocsByRptTypeRes"]["DocumentList"]
    return [
        MISDocument(
            doc_id=str(item["Document"]["DocID"]),
            report_type_id=report_type_id,
            friendly_name=item["Document"]["FriendlyName"],
            publish_date=item["Document"]["PublishDate"],
        )
        for item in docs
    ]


def latest_csv(report_type_id: int, client: httpx.Client) -> MISDocument:
    docs = [d for d in list_documents(report_type_id, client) if d.is_csv]
    if not docs:
        raise LookupError(f"no CSV documents for ERCOT report {report_type_id}")
    return max(docs, key=lambda d: d.published_utc)


def download(document: MISDocument, client: httpx.Client) -> RawReport:
    response = client.get(DOWNLOAD_URL, params={"doclookupId": document.doc_id})
    response.raise_for_status()
    return RawReport(document=document, raw=response.content)


def client() -> httpx.Client:
    return httpx.Client(timeout=60.0, headers={"User-Agent": USER_AGENT}, follow_redirects=True)


def csv_text(raw_zip: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(raw_zip)) as archive:
        names = [n for n in archive.namelist() if n.lower().endswith(".csv")]
        if not names:
            raise ValueError("archive has no CSV member")
        return archive.read(names[0]).decode("utf-8-sig")


def _rows(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text)))


def _series(
    text: str,
    day_col: str,
    hour_col: str,
    flag_col: str,
    value: Callable[[dict[str, str]], float | None],
) -> dict[str, float]:
    out: dict[str, float] = {}
    for row in _rows(text):
        try:
            stamp = hour_ending_to_utc(
                row[day_col], row[hour_col], repeated=row.get(flag_col, "N").strip().upper() == "Y"
            )
            number = value(row)
        except (KeyError, ValueError):
            continue
        if number is not None:
            out[iso(stamp)] = number
    return out


def _float(row: dict[str, str], column: str) -> float | None:
    text = (row.get(column) or "").strip()
    return float(text) if text else None


def parse_load_forecast(text: str) -> dict[str, float]:
    """Seven-day ERCOT system load forecast (MW) keyed by UTC hour end."""
    return _series(text, "DeliveryDate", "HourEnding", "DSTFlag", lambda r: _float(r, "SystemTotal"))


def parse_actual_load(text: str) -> dict[str, float]:
    return _series(text, "OperDay", "HourEnding", "DSTFlag", lambda r: _float(r, "TOTAL"))


@dataclass(frozen=True)
class AdequacyHour:
    available_capacity_mw: float
    reserve_vs_official_forecast_mw: float


def parse_system_adequacy(text: str) -> dict[str, AdequacyHour]:
    out: dict[str, AdequacyHour] = {}
    for row in _rows(text):
        try:
            stamp = hour_ending_to_utc(
                row["DeliveryDate"],
                row["HourEnding"],
                repeated=row.get("RepeatedHourFlag", "N").strip().upper() == "Y",
            )
            cap = _float(row, "AvailCapGen")
            reserve = _float(row, "AvailCapReserve")
        except (KeyError, ValueError):
            continue
        if cap is not None and reserve is not None:
            out[iso(stamp)] = AdequacyHour(cap, reserve)
    return out


@dataclass(frozen=True)
class RenewableHour:
    actual_mw: float | None
    forecast_mw: float | None


def parse_renewables(text: str, forecast_column: str) -> dict[str, RenewableHour]:
    """Wind (STWPF_SYSTEM_WIDE) or solar (STPPF_SYSTEM_WIDE) actual and forecast."""
    out: dict[str, RenewableHour] = {}
    for row in _rows(text):
        try:
            stamp = hour_ending_to_utc(
                row["DELIVERY_DATE"], row["HOUR_ENDING"],
                repeated=row.get("DSTFlag", "N").strip().upper() == "Y",
            )
        except (KeyError, ValueError):
            continue
        out[iso(stamp)] = RenewableHour(
            actual_mw=_float(row, "SYSTEM_WIDE_GEN"),
            forecast_mw=_float(row, forecast_column),
        )
    return out


def document_request(document: MISDocument) -> dict[str, Any]:
    return {
        "url": DOWNLOAD_URL,
        "report_type_id": document.report_type_id,
        "doc_id": document.doc_id,
        "friendly_name": document.friendly_name,
        "publish_date": document.publish_date,
    }


def as_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, default=lambda o: o.__dict__)
