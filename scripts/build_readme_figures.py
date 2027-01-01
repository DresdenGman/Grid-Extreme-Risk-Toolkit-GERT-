"""Build the animated SVG figures used by the README.

Every chart reads committed data only:

* public/observatory/forecast.json, adequacy.json, hindcast/*.json  (first cycle)
* evidence/observatory_bootstrap.json                               (bootstrap)
* evidence/gate_v2_power.json                                       (gate power)

Diagrams (cycle, hash chain, arena) are illustrations and say so.
Animations use SMIL and CSS inside the SVG, which GitHub renders in <img>.

    python scripts/build_readme_figures.py
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from observatory.sequential import betting_cs_path, block_means  # noqa: E402

OUT = ROOT / "docs" / "assets" / "observatory"
PUBLIC = ROOT / "public" / "observatory"
CENTRAL = ZoneInfo("America/Chicago")

INK = "#141414"
PAPER = "#f7f6f2"
RULE = "#d9d6cf"
MUTED = "#6d6b66"
ORANGE = "#ff4d00"
RUST = "#a83400"
TEAL = "#175a73"
GREEN = "#2f6b4f"
RED = "#c52f19"
SERIF = "Georgia, 'Source Serif 4', 'Times New Roman', serif"
MONO = "'IBM Plex Mono', ui-monospace, SFMono-Regular, Menlo, monospace"
SANS = "'IBM Plex Sans', -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def frame(width: int, height: int, body: str, title: str, desc: str) -> str:
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img" aria-labelledby="t d">
<title id="t">{title}</title><desc id="d">{desc}</desc>
<style>
  .serif {{ font-family: {SERIF}; }}
  .mono {{ font-family: {MONO}; }}
  .sans {{ font-family: {SANS}; }}
  .label {{ font-family: {MONO}; font-size: 11px; letter-spacing: .08em; text-transform: uppercase; fill: {MUTED}; }}
  .tick {{ font-family: {MONO}; font-size: 10px; fill: {MUTED}; }}
  .draw {{ stroke-dasharray: 1; stroke-dashoffset: 0; animation: draw 2.6s ease-out backwards; }}
  .fade {{ animation: fade .9s ease-out backwards; }}
  @keyframes draw {{ from {{ stroke-dashoffset: 1; }} }}
  @keyframes fade {{ from {{ opacity: 0; }} }}
  @media (prefers-reduced-motion: reduce) {{ .draw, .fade {{ animation: none; }} }}
</style>
<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" fill="{PAPER}" stroke="{INK}"/>
{body}
</svg>
"""


def scale(values, lo, hi, out_lo, out_hi):
    values = np.asarray(values, dtype=float)
    return out_lo + (values - lo) / (hi - lo) * (out_hi - out_lo)


def polyline(xs, ys) -> str:
    return " ".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys))


def band(xs, low, high) -> str:
    top = [f"{x:.1f},{y:.1f}" for x, y in zip(xs, high)]
    bottom = [f"{x:.1f},{y:.1f}" for x, y in zip(xs[::-1], low[::-1])]
    return "M" + " L".join(top + bottom) + " Z"


def axis_mw(lo: float, hi: float, y0: float, y1: float, x0: float, x1: float, step: float) -> str:
    out = []
    v = np.ceil(lo / step) * step
    while v <= hi:
        y = float(scale([v], lo, hi, y1, y0)[0])
        out.append(f'<line x1="{x0}" x2="{x1}" y1="{y:.1f}" y2="{y:.1f}" stroke="{RULE}"/>')
        out.append(f'<text class="tick" x="{x0 - 8}" y="{y + 3:.1f}" text-anchor="end">{v / 1000:.0f}k</text>')
        v += step
    return "\n".join(out)


def day_ticks(times: list[str], xs, y: float) -> str:
    out = []
    for t, x in zip(times, xs):
        local = datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(CENTRAL)
        if local.hour == 0:
            out.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{y - 4}" y2="{y}" stroke="{MUTED}"/>')
            out.append(f'<text class="tick" x="{x + 3:.1f}" y="{y + 13}">{local:%a %b %-d}</text>')
    return "\n".join(out)


# -- 1. hero ----------------------------------------------------------------
def hero() -> str:
    data = load(PUBLIC / "forecast.json")
    hours = data["hours"]
    times = [h["target_time"] for h in hours]
    official = np.array([h["official_mw"] for h in hours])
    q50 = np.array([h["gert_q50"] for h in hours])
    q90 = np.array([h["gert_q90"] for h in hours])
    q99 = np.array([h["gert_q99"] for h in hours])
    x0, x1, y0, y1 = 70, 930, 150, 360
    lo, hi = official.min() - 2000, q99.max() + 1500
    xs = np.linspace(x0, x1, len(hours))
    Y = lambda v: scale(v, lo, hi, y1, y0)  # noqa: E731
    blocks = []
    for i in range(8):
        bx = 70 + i * 110
        delay = 0.6 + i * 0.35
        blocks.append(
            f'<g class="fade" style="animation-delay:{delay:.2f}s">'
            f'<rect x="{bx}" y="392" width="92" height="22" fill="{INK}"/>'
            f'<text class="mono" x="{bx + 46}" y="407" fill="{PAPER}" font-size="10" text-anchor="middle">#{(0x6037a3c2 * (i + 3)) % 0xFFFFFF:06x}…</text>'
            + (f'<line x1="{bx + 92}" x2="{bx + 110}" y1="403" y2="403" stroke="{INK}" stroke-width="2"/>' if i < 7 else "")
            + "</g>"
        )
    body = f"""
<text class="label" x="70" y="44" fill="{RUST}" style="fill:{RUST}">GERT Observatory · ERCOT · issued {data['issued_at'][:16].replace('T', ' ')} UTC</text>
<text class="serif" x="70" y="88" font-size="38" fill="{INK}">ERCOT says the line.</text>
<text class="serif" x="70" y="128" font-size="38" fill="{RUST}" font-style="italic">GERT says how far past it.</text>
<g class="sans" font-size="12" fill="{INK}">
  <rect x="640" y="60" width="14" height="10" fill="{ORANGE}" opacity=".35"/><text x="660" y="69">P50–P90</text>
  <rect x="730" y="60" width="14" height="10" fill="{ORANGE}" opacity=".16"/><text x="750" y="69">P90–P99</text>
  <line x1="820" x2="840" y1="65" y2="65" stroke="{INK}" stroke-width="2"/><text x="846" y="69">ERCOT official</text>
</g>
{axis_mw(lo, hi, y0, y1, x0, x1, 5000)}
<path d="{band(xs, Y(q90), Y(q99))}" fill="{ORANGE}" opacity=".16">
  <animate attributeName="opacity" from="0" to=".16" begin="1.4s" dur="1s" fill="freeze"/></path>
<path d="{band(xs, Y(q50), Y(q90))}" fill="{ORANGE}" opacity=".35">
  <animate attributeName="opacity" from="0" to=".35" begin="1s" dur="1s" fill="freeze"/></path>
<polyline class="draw" pathLength="1" points="{polyline(xs, Y(official))}" fill="none" stroke="{INK}" stroke-width="2"/>
<polyline class="draw" pathLength="1" style="animation-delay:1.6s" points="{polyline(xs, Y(q99))}" fill="none" stroke="{RUST}" stroke-width="1.4" stroke-dasharray="1"/>
{day_ticks(times, xs, y1 + 2)}
<text class="label" x="70" y="386">hash-chained ledger · every forecast written before its hour</text>
{''.join(blocks)}
<circle r="4" fill="{ORANGE}"><animateMotion dur="6s" repeatCount="indefinite" path="M70,403 L940,403"/></circle>
"""
    return frame(960, 430, body, "GERT Observatory hero",
                 "ERCOT's official seven-day forecast with GERT's P50-P99 tail from the first observatory cycle, above a growing hash chain.")


# -- 2. cycle ---------------------------------------------------------------
def cycle() -> str:
    steps = [
        ("SNAPSHOT", "ERCOT + weather bytes, by SHA-256"),
        ("OBSERVE", "actual load, first value kept"),
        ("LEARN", "ACI offsets from observed hours"),
        ("ISSUE", "official · GERT · baselines · arena"),
        ("ADEQUACY", "net-margin Monte Carlo, 168 h"),
        ("SCORE", "pinball · coverage · skill"),
        ("GATE", "confidence sequences"),
        ("PUBLISH", "JSON · bulletin · RSS · verify"),
    ]
    cx, cy, r = 480, 215, 150
    n = len(steps)
    dur = 8.0
    nodes = []
    for i, (name, note) in enumerate(steps):
        a = -np.pi / 2 + 2 * np.pi * i / n
        x, y = cx + r * 2.0 * np.cos(a), cy + r * np.sin(a)
        begin = dur * i / n
        nodes.append(
            f'<g><rect x="{x - 96:.1f}" y="{y - 24:.1f}" width="192" height="48" fill="{PAPER}" stroke="{INK}">'
            f'<animate attributeName="fill" values="{PAPER};{ORANGE};{PAPER}" keyTimes="0;0.06;0.2" dur="{dur}s" begin="{begin:.2f}s" repeatCount="indefinite"/></rect>'
            f'<text class="mono" x="{x:.1f}" y="{y - 4:.1f}" font-size="12" font-weight="600" text-anchor="middle" fill="{INK}">{i + 1:02d} {name}</text>'
            f'<text class="sans" x="{x:.1f}" y="{y + 13:.1f}" font-size="10.5" text-anchor="middle" fill="{MUTED}">{note}</text></g>'
        )
    ellipse = f"M{cx},{cy - r} A{r * 1.9},{r} 0 1,1 {cx - 0.1},{cy - r} Z"
    body = f"""
<text class="label" x="28" y="34">The observatory cycle · GitHub Actions · every 6 hours</text>
<path d="{ellipse}" fill="none" stroke="{RULE}" stroke-width="2" stroke-dasharray="4 6"/>
<circle r="7" fill="{ORANGE}" stroke="{INK}"><animateMotion dur="{dur}s" repeatCount="indefinite" path="{ellipse}"/></circle>
{''.join(nodes)}
<text class="serif" x="{cx}" y="{cy - 6}" font-size="24" text-anchor="middle" fill="{INK}">one ledger,</text>
<text class="serif" x="{cx}" y="{cy + 22}" font-size="24" text-anchor="middle" font-style="italic" fill="{RUST}">one referee</text>
"""
    return frame(960, 430, body, "Observatory cycle", "Eight steps of the six-hourly observatory cycle, from snapshots to publication.")


# -- 3. hash chain ----------------------------------------------------------
def hash_chain() -> str:
    dur = 9
    blocks = []
    for i in range(6):
        x = 30 + i * 155
        appear = i * 0.6 / dur
        rest = []
        tamper = i >= 2
        fill_vals = f"{PAPER};{PAPER};{'#f6d6cf' if tamper else PAPER};{PAPER}"
        blocks.append(f"""
<g opacity="1"><animate attributeName="opacity" values="0;1;1;0" keyTimes="0;{appear + 0.05:.3f};0.95;1" dur="{dur}s" repeatCount="indefinite"/>
  <rect x="{x}" y="70" width="130" height="96" stroke="{INK}" fill="{PAPER}">
    <animate attributeName="fill" values="{fill_vals}" keyTimes="0;0.55;0.62;1" dur="{dur}s" repeatCount="indefinite"/></rect>
  <text class="mono" x="{x + 10}" y="90" font-size="10" fill="{MUTED}">seq {137 + i}</text>
  <text class="mono" x="{x + 10}" y="108" font-size="11" fill="{INK}">{['forecast', 'forecast', 'forecast', 'observation', 'forecast', 'bulletin'][i]}</text>
  <text class="mono" x="{x + 10}" y="128" font-size="10" fill="{MUTED}">prev {(0xa1b2c3 * (i + 1)) % 0xFFFFFF:06x}…</text>
  <text class="mono" x="{x + 10}" y="146" font-size="10" fill="{INK}">hash {(0xa1b2c3 * (i + 2)) % 0xFFFFFF:06x}…</text>
  {'' if i == 5 else f'<line x1="{x + 130}" x2="{x + 155}" y1="118" y2="118" stroke="{INK}" stroke-width="2"/>'}
  {rest}
</g>""".replace("[]", ""))
    body = f"""
<text class="label" x="30" y="40">Hash chain · each record carries the hash of the one before it</text>
{''.join(blocks)}
<g opacity="0"><animate attributeName="opacity" values="0;0;1;1;0" keyTimes="0;0.5;0.55;0.9;1" dur="{dur}s" repeatCount="indefinite"/>
  <text class="mono" x="340" y="105" font-size="12" fill="{RED}">✎ value edited</text>
  <line x1="290" x2="340" y1="185" y2="185" stroke="{RED}" stroke-width="2"/>
  <text class="sans" x="30" y="212" font-size="15" fill="{RED}">verify → "record 139 was modified after it was written" · every later link breaks · CI fails</text>
</g>
<g opacity="1"><animate attributeName="opacity" values="0;1;1;0;0" keyTimes="0;0.4;0.5;0.52;1" dur="{dur}s" repeatCount="indefinite"/>
  <text class="sans" x="30" y="212" font-size="15" fill="{GREEN}">verify → chain intact · forecasts provably written before their hours</text>
</g>
"""
    return frame(960, 240, body, "Hash chain", "Ledger records linked by hashes; editing one breaks every later link. Illustration.")


# -- 4. bias drift ----------------------------------------------------------
def bias_drift() -> str:
    data = load(ROOT / "evidence" / "observatory_bootstrap.json")["monthly_forecast_error"]
    data = [d for d in data if d["n"] >= 300]
    x0, x1, y0, y1 = 70, 930, 70, 300
    lo, hi = -1100, 700
    width = (x1 - x0) / len(data)
    zero = float(scale([0], lo, hi, y1, y0)[0])
    bars = []
    for i, d in enumerate(data):
        v = d["median_error_mw"]
        y = float(scale([v], lo, hi, y1, y0)[0])
        top, height = (y, zero - y) if v > 0 else (zero, y - zero)
        color = TEAL if v > 0 else RUST
        x = x0 + i * width + 2
        bars.append(
            f'<rect x="{x:.1f}" y="{top:.1f}" width="{width - 4:.1f}" height="{height:.1f}" fill="{color}">'
            f'<animate attributeName="height" from="0" to="{height:.1f}" begin="{i * 0.04:.2f}s" dur=".6s" fill="freeze"/>'
            f'<animate attributeName="y" from="{zero:.1f}" to="{top:.1f}" begin="{i * 0.04:.2f}s" dur=".6s" fill="freeze"/></rect>'
        )
        if d["month"].endswith("-01"):
            bars.append(f'<text class="tick" x="{x:.1f}" y="{y1 + 16}">{d["month"][:4]}</text>')
    ticks = []
    for v in (-1000, -500, 0, 500):
        y = float(scale([v], lo, hi, y1, y0)[0])
        ticks.append(f'<line x1="{x0}" x2="{x1}" y1="{y:.1f}" y2="{y:.1f}" stroke="{RULE if v else INK}"/><text class="tick" x="{x0 - 8}" y="{y + 3:.1f}" text-anchor="end">{v:+d}</text>')
    body = f"""
<text class="label" x="70" y="36">ERCOT day-ahead forecast error · monthly median of (actual − forecast), MW · EIA-930</text>
<text class="sans" x="70" y="56" font-size="13" fill="{INK}">Below zero = ERCOT over-forecast. The bias is not constant, so a frozen calibration goes stale.</text>
{''.join(ticks)}
{''.join(bars)}
"""
    return frame(960, 330, body, "Forecast bias drift", "Monthly median error of ERCOT's day-ahead forecast, 2023 to 2026, from EIA-930.")


# -- 5. ACI coverage --------------------------------------------------------
def aci_coverage() -> str:
    ev = load(ROOT / "evidence" / "observatory_bootstrap.json")
    series = ev["holdout_weekly_coverage"]["0.9"]
    overall = ev["holdout_overall"]
    static, aci = np.array(series["static"]), np.array(series["aci"])
    x0, x1, y0, y1 = 70, 600, 80, 300
    lo, hi = 0.3, 1.0
    xs = np.linspace(x0, x1, len(static))
    Y = lambda v: scale(v, lo, hi, y1, y0)  # noqa: E731
    ticks = "".join(
        f'<line x1="{x0}" x2="{x1}" y1="{float(Y([v])[0]):.1f}" y2="{float(Y([v])[0]):.1f}" stroke="{RULE}"/><text class="tick" x="{x0 - 8}" y="{float(Y([v])[0]) + 3:.1f}" text-anchor="end">{v:.1f}</text>'
        for v in (0.4, 0.6, 0.8, 1.0)
    )
    rows = []
    for k, (tau, vals) in enumerate(overall.items()):
        y = 120 + k * 42
        rows.append(
            f'<text class="mono" x="700" y="{y}" font-size="14" fill="{INK}">P{float(tau) * 100:g}</text>'
            f'<text class="mono" x="770" y="{y}" font-size="14" fill="{RUST}">{vals["static"]:.3f}</text>'
            f'<text class="mono" x="860" y="{y}" font-size="14" fill="{GREEN}" font-weight="600">{vals["aci"]:.3f}</text>'
        )
    band_y = (float(Y([0.93])[0]), float(Y([0.87])[0]))
    body = f"""
<text class="label" x="70" y="36">90-day holdout replayed hour by hour · weekly P90 coverage · retrospective, not a gate</text>
<text class="sans" x="70" y="58" font-size="13" fill="{INK}">ACI learns only from hours observed ≥ 24 h earlier, exactly as the service runs.</text>
{ticks}
<rect x="{x0}" y="{band_y[0]:.1f}" width="{x1 - x0}" height="{band_y[1] - band_y[0]:.1f}" fill="{GREEN}" opacity=".12"/>
<line x1="{x0}" x2="{x1}" y1="{float(Y([0.9])[0]):.1f}" y2="{float(Y([0.9])[0]):.1f}" stroke="{GREEN}" stroke-dasharray="5 4"/>
<text class="tick" x="{x1 + 4}" y="{float(Y([0.9])[0]) + 3:.1f}">target 0.90</text>
<polyline class="draw" pathLength="1" points="{polyline(xs, Y(static))}" fill="none" stroke="{RUST}" stroke-width="2"/>
<polyline class="draw" pathLength="1" style="animation-delay:1.2s" points="{polyline(xs, Y(aci))}" fill="none" stroke="{GREEN}" stroke-width="2.5"/>
<text class="sans" x="{x0 + 6}" y="{y1 - 8}" font-size="12" fill="{RUST}">frozen model</text>
<text class="sans" x="{x0 + 6}" y="{y0 + 14}" font-size="12" fill="{GREEN}">with ACI</text>
<text class="label" x="700" y="86">whole holdout</text>
<text class="tick" x="770" y="100">frozen</text><text class="tick" x="860" y="100">with ACI</text>
{''.join(rows)}
<text class="sans" x="700" y="300" font-size="11" fill="{MUTED}">targets 0.50 · 0.90 · 0.95 · 0.99</text>
"""
    return frame(960, 330, body, "ACI coverage", "Weekly P90 coverage on a 90-day holdout for the frozen model and with adaptive conformal recalibration.")


# -- 6. confidence sequence -------------------------------------------------
def confidence_sequence() -> str:
    rng = np.random.default_rng(7)
    hits = rng.random(24 * 240) < 0.9
    blocks = block_means(hits.astype(float), 12)
    lower, upper = betting_cs_path(blocks)
    days = np.arange(1, len(blocks) + 1) / 2
    x0, x1, y0, y1 = 70, 900, 70, 290
    lo, hi = 0.7, 1.0
    xs = scale(days, 0, days.max(), x0, x1)
    Y = lambda v: scale(v, lo, hi, y1, y0)  # noqa: E731
    first_pass = next((d for d, l, u in zip(days, lower, upper) if 0.87 <= l and u <= 0.93), None)
    px = float(scale([first_pass], 0, days.max(), x0, x1)[0]) if first_pass else x1
    ticks = "".join(
        f'<text class="tick" x="{float(scale([d], 0, days.max(), x0, x1)[0]):.1f}" y="{y1 + 16}" text-anchor="middle">day {d}</text>'
        for d in (30, 60, 90, 120, 150, 180, 210, 240)
    )
    body = f"""
<text class="label" x="70" y="36">Gate spec 2.0 · 95% confidence sequence for P90 coverage · simulated calibrated model</text>
<text class="sans" x="70" y="56" font-size="13" fill="{INK}">Valid at every moment, so the gate can be checked after every hour. Pass = the whole interval inside the band.</text>
<rect x="{x0}" y="{float(Y([0.93])[0]):.1f}" width="{x1 - x0}" height="{float(Y([0.87])[0]) - float(Y([0.93])[0]):.1f}" fill="{GREEN}" opacity=".14"/>
<text class="tick" x="{x1 + 4}" y="{float(Y([0.93])[0]) + 3:.1f}">0.93</text><text class="tick" x="{x1 + 4}" y="{float(Y([0.87])[0]) + 3:.1f}">0.87</text>
<path d="{band(xs, Y(lower), Y(upper))}" fill="{TEAL}" opacity=".35"><animate attributeName="opacity" from="0" to=".35" dur="1.5s" fill="freeze"/></path>
<polyline class="draw" pathLength="1" points="{polyline(xs, Y(upper))}" fill="none" stroke="{TEAL}" stroke-width="1.5"/>
<polyline class="draw" pathLength="1" points="{polyline(xs, Y(lower))}" fill="none" stroke="{TEAL}" stroke-width="1.5"/>
<g class="fade" style="animation-delay:2.4s"><line x1="{px:.1f}" x2="{px:.1f}" y1="{y0}" y2="{y1}" stroke="{GREEN}" stroke-width="2"/>
<text class="mono" x="{px + 6:.1f}" y="{y0 + 14}" font-size="12" fill="{GREEN}">PASS · day {first_pass:g}</text></g>
<line x1="{x0}" x2="{x1}" y1="{y1}" y2="{y1}" stroke="{INK}"/>
{ticks}
"""
    return frame(960, 320, body, "Confidence sequence", "A betting confidence sequence for P90 coverage narrowing into the tolerance band; simulated.")


# -- 7. adequacy ------------------------------------------------------------
def adequacy() -> str:
    data = load(PUBLIC / "adequacy.json")
    hours = data["hours"]
    times = [h["target_time"] for h in hours]
    cap = np.array([h["available_capacity_mw"] for h in hours])
    p50 = np.array([h["load_p50_mw"] for h in hours])
    p99 = np.array([h["load_p99_mw"] for h in hours])
    x0, x1, y0, y1 = 70, 930, 80, 330
    lo, hi = p50.min() - 4000, cap.max() + 3000
    xs = np.linspace(x0, x1, len(hours))
    Y = lambda v: scale(v, lo, hi, y1, y0)  # noqa: E731
    w = data["window"]
    tight = min(hours, key=lambda h: h["margin_p01_mw"])
    tx = xs[times.index(tight["target_time"])]
    body = f"""
<text class="label" x="70" y="36">Reserve margin, not just load · next 168 h · first cycle {data['issued_at'][:10]}</text>
<text class="sans" x="70" y="58" font-size="13" fill="{INK}">margin = ERCOT available capacity − renewable error − unplanned outages − load (4,000 correlated paths)</text>
{axis_mw(lo, hi, y0, y1, x0, x1, 10000)}
<path d="{band(xs, Y(p99), Y(cap))}" fill="{GREEN}" opacity=".13"><animate attributeName="opacity" from="0" to=".13" begin="1.8s" dur="1s" fill="freeze"/></path>
<polyline class="draw" pathLength="1" points="{polyline(xs, Y(cap))}" fill="none" stroke="{TEAL}" stroke-width="2.2"/>
<polyline class="draw" pathLength="1" style="animation-delay:.6s" points="{polyline(xs, Y(p50))}" fill="none" stroke="{INK}" stroke-width="1.6"/>
<polyline class="draw" pathLength="1" style="animation-delay:1.1s" points="{polyline(xs, Y(p99))}" fill="none" stroke="{RUST}" stroke-width="1.4"/>
<g class="fade" style="animation-delay:2.6s">
  <line x1="{tx:.1f}" x2="{tx:.1f}" y1="{y0}" y2="{y1}" stroke="{ORANGE}" stroke-dasharray="3 3"/>
  <text class="mono" x="{tx + 6:.1f}" y="{y0 + 12}" font-size="11" fill="{RUST}">tightest hour · 1-in-100 margin {tight['margin_p01_mw']:,.0f} MW</text>
</g>
<g class="sans" font-size="12">
  <text x="{x1 - 250}" y="{y1 - 52}" fill="{TEAL}">— available capacity (ERCOT)</text>
  <text x="{x1 - 250}" y="{y1 - 36}" fill="{RUST}">— load P99 (GERT)</text>
  <text x="{x1 - 250}" y="{y1 - 20}" fill="{INK}">— load median (GERT)</text>
</g>
<text class="mono" x="70" y="{y1 + 34}" font-size="12" fill="{INK}">P(any hour &lt; 2,500 MW) {w['p_any_below_eea_like_2500']:.1%} · P(any shortfall) {w['p_any_shortfall']:.1%} · EUE {w['eue_mwh']:.1f} MWh · supply terms are stated assumptions</text>
{day_ticks(times, xs, y1 + 2)}
"""
    return frame(960, 390, body, "Reserve margin outlook", "ERCOT available capacity against GERT load median and P99 for the next week.")


# -- 8. Uri hindcast --------------------------------------------------------
def uri() -> str:
    data = load(PUBLIC / "hindcast" / "winter-storm-2021.json")
    hours = data["hours"]
    times = [h["target_time"] for h in hours]
    actual = np.array([h["actual_mw"] for h in hours])
    official = np.array([h["official_mw"] for h in hours])
    q50 = np.array([h["gert_q50"] for h in hours])
    q99 = np.array([h["gert_q99"] for h in hours])
    x0, x1, y0, y1 = 70, 930, 80, 320
    lo, hi = actual.min() - 3000, max(q99.max(), official.max()) + 2000
    xs = np.linspace(x0, x1, len(hours))
    Y = lambda v: scale(v, lo, hi, y1, y0)  # noqa: E731
    gap = official - actual
    k = int(np.argmax(gap))
    body = f"""
<text class="label" x="70" y="36">Hindcast theatre · Winter Storm Uri · Feb 13–17 2021 · out of sample</text>
<text class="sans" x="70" y="58" font-size="13" fill="{INK}">Recorded load fell far below ERCOT's own forecast: customers were cut off. Load alone hides a supply failure.</text>
{axis_mw(lo, hi, y0, y1, x0, x1, 10000)}
<path d="{band(xs, Y(q50), Y(q99))}" fill="{ORANGE}" opacity=".22"><animate attributeName="opacity" from="0" to=".22" begin="1s" dur="1s" fill="freeze"/></path>
<polyline class="draw" pathLength="1" points="{polyline(xs, Y(official))}" fill="none" stroke="{INK}" stroke-width="2"/>
<polyline class="draw" pathLength="1" style="animation-delay:1.4s;animation-duration:3.4s" points="{polyline(xs, Y(actual))}" fill="none" stroke="{TEAL}" stroke-width="2.4"/>
<g class="fade" style="animation-delay:4.4s">
  <line x1="{xs[k]:.1f}" x2="{xs[k]:.1f}" y1="{float(Y([official[k]])[0]):.1f}" y2="{float(Y([actual[k]])[0]):.1f}" stroke="{RED}" stroke-width="3"/>
  <text class="mono" x="{xs[k] + 8:.1f}" y="{(float(Y([official[k]])[0]) + float(Y([actual[k]])[0])) / 2:.1f}" font-size="12" fill="{RED}">{gap[k]:,.0f} MW not served</text>
</g>
<g class="sans" font-size="12">
  <text x="{x1 - 230}" y="{y0 + 4}" fill="{INK}">— ERCOT day-ahead forecast</text>
  <text x="{x1 - 230}" y="{y0 + 20}" fill="{TEAL}">— recorded load (EIA-930)</text>
  <text x="{x1 - 230}" y="{y0 + 36}" fill="{RUST}">▮ GERT P50–P99</text>
</g>
{day_ticks(times, xs, y1 + 2)}
<text class="sans" x="70" y="{y1 + 36}" font-size="11" fill="{MUTED}">Gap = forecast − recorded load, an upper-level indication of curtailment, not a measured unserved-energy figure.</text>
"""
    return frame(960, 370, body, "Winter Storm Uri hindcast", "ERCOT day-ahead forecast, recorded load and GERT's band during February 2021.")


# -- 9. gate power ----------------------------------------------------------
def gate_power() -> str:
    data = load(ROOT / "evidence" / "gate_v2_power.json")
    rows = [r for r in data["results"] if r["scenario"] == "calibrated"]
    x0, x1 = 210, 860
    maxd = 400
    bars = []
    for i, r in enumerate(rows):
        y = 80 + i * 52
        days = r["median_days_to_pass"]
        w = (x1 - x0) * days / maxd
        bars.append(
            f'<text class="mono" x="70" y="{y + 20}" font-size="14" fill="{INK}">P{r["tau"] * 100:g} ±{r["tolerance"]}</text>'
            f'<rect x="{x0}" y="{y}" width="{w:.1f}" height="30" fill="{TEAL}"><animate attributeName="width" from="0" to="{w:.1f}" begin="{i * 0.3:.1f}s" dur="1.2s" fill="freeze"/></rect>'
            f'<text class="mono fade" style="animation-delay:{1 + i * 0.3:.1f}s" x="{x0 + w + 8:.1f}" y="{y + 20}" font-size="13" fill="{INK}">{days:g} days</text>'
        )
    body = f"""
<text class="label" x="70" y="36">How long a perfectly calibrated model needs to pass · median of 200 simulations · computed before any data</text>
<text class="sans" x="70" y="58" font-size="13" fill="{INK}">A model off by twice the tolerance failed in 200 of 200 runs at every quantile.</text>
{''.join(bars)}
<text class="sans" x="70" y="300" font-size="11" fill="{MUTED}">Independent hours assumed; correlated misses take longer. A P99 claim needs about a year of prospective evidence.</text>
"""
    return frame(960, 320, body, "Gate power", "Median days for a calibrated model to pass each coverage gate under gate spec 2.0.")


# -- 10. arena --------------------------------------------------------------
def arena() -> str:
    entrants = [("ercot-official", INK), ("gert", RUST), ("baselines ×3", TEAL), ("arena:your-team", GREEN)]
    rows = []
    for i, (name, color) in enumerate(entrants):
        y = 70 + i * 62
        rows.append(
            f'<rect x="40" y="{y}" width="200" height="40" fill="{PAPER}" stroke="{color}" stroke-width="2"/>'
            f'<text class="mono" x="140" y="{y + 25}" font-size="13" text-anchor="middle" fill="{color}">{name}</text>'
            f'<circle r="6" fill="{color}"><animateMotion dur="3s" begin="{i * 0.7:.1f}s" repeatCount="indefinite" path="M240,{y + 20} C330,{y + 20} 330,200 420,200"/></circle>'
        )
    board = []
    for i, (name, score) in enumerate((("?", "—"), ("?", "—"), ("?", "—"))):
        board.append(f'<text class="mono" x="760" y="{150 + i * 30}" font-size="13" fill="{INK}">{i + 1}. {name}  {score}</text>')
    body = f"""
<text class="label" x="40" y="40">The arena · same gates and reference, hours can differ across rows</text>
{''.join(rows)}
<rect x="420" y="150" width="200" height="100" fill="{INK}"/>
<text class="mono" x="520" y="190" font-size="14" text-anchor="middle" fill="{PAPER}">LEDGER</text>
<text class="mono" x="520" y="212" font-size="11" text-anchor="middle" fill="{ORANGE}">refuses late forecasts</text>
<text class="mono" x="520" y="230" font-size="11" text-anchor="middle" fill="#bdbab3">first-published load</text>
<line x1="620" x2="740" y1="200" y2="200" stroke="{INK}" stroke-width="2" marker-end="url(#arrow)"/>
<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 Z" fill="{INK}"/></marker></defs>
<rect x="740" y="110" width="190" height="150" fill="{PAPER}" stroke="{INK}"/>
<text class="label" x="760" y="130">leaderboard</text>
{''.join(board)}
<text class="sans" x="760" y="250" font-size="11" fill="{MUTED}">24+ paired hours to rank</text>
<text class="sans" x="40" y="330" font-size="12" fill="{MUTED}">Submit by pull request (arena/README.md). Illustration; the live board is on /observatory.</text>
"""
    return frame(960, 350, body, "Arena", "Entries need at least 24 paired hours with the reference to rank. Hours can differ across rows. Illustration.")


FIGURES = {
    "hero.svg": hero,
    "cycle.svg": cycle,
    "hash-chain.svg": hash_chain,
    "bias-drift.svg": bias_drift,
    "aci-coverage.svg": aci_coverage,
    "confidence-sequence.svg": confidence_sequence,
    "adequacy.svg": adequacy,
    "uri-hindcast.svg": uri,
    "gate-power.svg": gate_power,
    "arena.svg": arena,
}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, build in FIGURES.items():
        (OUT / name).write_text(build(), encoding="utf-8")
        print(f"wrote docs/assets/observatory/{name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
