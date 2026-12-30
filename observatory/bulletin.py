"""Daily tail-risk bulletin: plain language, published, and itself scored.

Audience: the people with no control-room tools -- newsrooms, schools,
community groups, households that depend on powered medical equipment.  The
bulletin states the probability of tight conditions over the next seven
days, names the tightest hour, and says how far the official forecast could
plausibly be exceeded.  Every bulletin is also hashed into the ledger, so
"how good were the warnings?" can be checked later.
"""

from __future__ import annotations

import hashlib
import html
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping
from zoneinfo import ZoneInfo

from observatory.timeutil import iso, parse_utc

CENTRAL = ZoneInfo("America/Chicago")
SITE = "https://gert-d.vercel.app"


def _pct(p: float) -> str:
    if p < 0.001:
        return "<0.1%"
    if p < 0.01:
        return f"{p * 100:.1f}%"
    return f"{p * 100:.0f}%"


def _local(stamp: str) -> str:
    dt = parse_utc(stamp).astimezone(CENTRAL)
    return dt.strftime("%a %b %-d, hour ending %-I %p %Z")


def level(p_any_tight: float) -> str:
    if p_any_tight >= 0.20:
        return "ELEVATED"
    if p_any_tight >= 0.05:
        return "WATCH"
    return "LOW"


def compose(adequacy: Mapping[str, Any], forecast: Mapping[str, Any], gate_overall: str, now: datetime) -> dict[str, Any]:
    window = adequacy.get("window", {})
    hours = adequacy.get("hours", [])
    peak = max(forecast.get("hours", []), key=lambda h: h.get("official_mw", 0), default=None)
    lines: list[str] = []
    if not hours or not window:
        # No margin hours this cycle (adequacy report missing, or no trained
        # uncertainty layer). Publish no probabilities: "not computed" is not "safe".
        p_tight: float | None = None
        p_short: float | None = None
        tightest = None
        level_name = "UNAVAILABLE"
        lines.append("Seven-day outlook level: UNAVAILABLE.")
        lines.append(
            "The reserve-margin outlook could not be computed this cycle, so no probabilities are published. "
            "This is not a statement that conditions are safe."
        )
    else:
        p_tight = float(window.get("p_any_below_eea_like_2500", 0.0))
        p_short = float(window.get("p_any_shortfall", 0.0))
        tightest = window.get("tightest_hour")
        tight_row = next((h for h in hours if h["target_time"] == tightest), None)
        level_name = level(p_tight)
        lines.append(f"Seven-day outlook level: {level_name}.")
        lines.append(
            f"Chance that the reserve margin drops below 2,500 MW at least once: {_pct(p_tight)}; "
            f"chance of any supply shortfall: {_pct(p_short)}."
        )
        if tight_row:
            lines.append(
                f"Tightest hour: {_local(tightest)} -- median margin {tight_row['margin_p50_mw']:,.0f} MW, "
                f"1-in-100 margin {tight_row['margin_p01_mw']:,.0f} MW."
            )
    if peak:
        if peak.get("gert_q99") is not None:
            lines.append(
                f"Highest official forecast: {peak['official_mw']:,.0f} MW ({_local(peak['target_time'])}); "
                f"GERT's 1-in-100 upper bound for that hour is {peak['gert_q99']:,.0f} MW."
            )
        else:
            lines.append(
                f"Highest official forecast: {peak['official_mw']:,.0f} MW ({_local(peak['target_time'])})."
            )
    lines.append(
        "Model status: "
        + {
            "pass": "calibration demonstrated on the live ledger.",
            "fail": "calibration gate FAILED on the live ledger -- treat tail numbers with caution.",
        }.get(gate_overall, "calibration not yet demonstrated on the live ledger (gate undecided); numbers are provisional.")
    )
    lines.append("Supply-side figures rest on stated assumptions; this is research decision support, not an ERCOT notice.")
    body = {
        "issued_at": iso(now),
        "level": level_name,
        "p_any_below_2500": p_tight,
        "p_any_shortfall": p_short,
        "tightest_hour": tightest,
        "gate": gate_overall,
        "text": lines,
    }
    body["sha256"] = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    return body


def write(bulletin: Mapping[str, Any], folder: Path, history_limit: int = 30) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "bulletin.json").write_text(json.dumps(bulletin, indent=1) + "\n")
    (folder / "bulletin.md").write_text(
        f"# GERT tail-risk bulletin -- {bulletin['issued_at']}\n\n" + "\n\n".join(bulletin["text"]) + "\n"
    )
    history_path = folder / "bulletin-history.json"
    history = json.loads(history_path.read_text()) if history_path.exists() else []
    if not history or history[-1]["sha256"] != bulletin["sha256"]:
        history.append({k: bulletin[k] for k in ("issued_at", "level", "p_any_below_2500", "p_any_shortfall", "tightest_hour", "gate", "text", "sha256")})
    history = history[-history_limit:]
    history_path.write_text(json.dumps(history, indent=1) + "\n")
    (folder / "feed.xml").write_text(rss(history))


def rss(history: list[Mapping[str, Any]]) -> str:
    items = []
    for entry in reversed(history):
        stamp = parse_utc(entry["issued_at"]).strftime("%a, %d %b %Y %H:%M:%S +0000")
        items.append(
            "<item>"
            f"<title>{html.escape(entry['level'])}: ERCOT 7-day tail-risk outlook</title>"
            f"<link>{SITE}/observatory</link>"
            f"<guid isPermaLink=\"false\">gert-bulletin-{entry['sha256'][:16]}</guid>"
            f"<pubDate>{stamp}</pubDate>"
            f"<description>{html.escape(' '.join(entry['text']))}</description>"
            "</item>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0"><channel>'
        "<title>GERT tail-risk bulletin</title>"
        f"<link>{SITE}/observatory</link>"
        "<description>Probabilistic seven-day outlook for ERCOT reserve margins, from an open, prospectively scored ledger.</description>"
        + "".join(items)
        + "</channel></rss>\n"
    )
