# GERT Observatory

The observatory changes GERT's role from one contestant into the referee
for everyone. It is a prospective, hash-chained ledger of ERCOT load
forecasts. Every forecast is written before its hour, every upstream byte
is stored by content hash, and every score and gate decision is recomputed
from those two stores alone.

```text
GitHub Actions, every 6 h  (.github/workflows/observatory.yml)
  ├─ snapshot  ERCOT public reports + Open-Meteo ensemble → content-addressed store
  ├─ observe   actual load → ledger (first-published value kept, revisions appended)
  ├─ learn     newly observed hours → ACI offsets (delayed feedback)
  ├─ issue     ERCOT official · GERT uncertainty layer · 3 baselines · arena entries
  ├─ adequacy  net-margin Monte Carlo for the next 168 h
  ├─ score     pinball, coverage, exceedance runs, skill, leaderboard
  ├─ gates     anytime-valid confidence sequences (gate spec 2.0)
  ├─ publish   static JSON + bulletin + RSS → branch `observatory-ledger`
  └─ verify    the whole hash chain and every snapshot, every run
Next.js /observatory  reads the published JSON; it computes nothing itself
```

## What changed, and why

| | v1 (research path) | Observatory |
|---|---|---|
| GERT's role | One model, judged by its own contract | Referee for every forecaster, GERT included |
| Risk object | Load | Net margin = available capacity − supply shocks − load |
| Baseline | Frozen month×hour seasonal mean | ERCOT's own seven-day forecast (and three simple baselines) |
| Validation | One frozen window, judged once | Every forecast, judged continuously as hours arrive |
| Preregistration | A document someone must commit in time | A ledger rule: forecasts are refused at or after their hour |
| Reproducibility | Upstream revisions broke regeneration (v1.5) | Raw bytes stored by SHA-256; scores use the first-published value |
| Tail calibration | Fixed shrinkage constants | Online quantile tracking (ACI) per quantile and lead time |
| Far tail | Empirical q99 | Generalized-Pareto tail above P95, P99.9 published |
| Independent replication | Waiting for others to re-run GERT | Others submit forecasts to the same ledger (arena) |
| Hosting | FastAPI + database | Static JSON from a scheduled job; near-zero running cost |

The v1 contract and its decisions are unchanged. v1.4 remains rejected and
v1.5 remains evidence-only. The observatory governs only forecasts written
to its own ledger.

## Data sources (all public, no credentials)

| Source | Use | Notes |
|---|---|---|
| ERCOT MIS 12312 (NP3-561-CD) | Official seven-day load forecast | Published hourly |
| ERCOT MIS 13101 (NP6-345-CD) | Actual system load (the observation) | Daily |
| ERCOT MIS 12315 (NP3-763-CD) | Short-Term System Adequacy: available capacity | Seven days ahead |
| ERCOT MIS 13028 / 13483 | Wind / solar forecast and actual | Renewable-error scale |
| Open-Meteo ensemble API | 30-member GFS temperature ensemble at four load-weighted zone points | Mean and spread become features |
| Open-Meteo historical-forecast API | Forecasts as issued in the past | Training and hindcasts; no reanalysis leakage |
| EIA-930 six-month bulk files | ERCO day-ahead forecast and demand, 2019 onward | Bootstrap training; keyless |
| EIA-930 API | Same series for short windows | `EIA_API_KEY` optional, `DEMO_KEY` otherwise |

Time convention: every timestamp is the UTC instant at which the hour ends.
EIA's `period` and ERCOT's converted `HourEnding` agree (checked on
2026-12-10: EIA `T07` = 49,590 MW, ERCOT 12/10 HE01 = 49,603.72 MW).

### Source health

Each cycle writes `this_cycle.source_health` in `status.json` and the
same six entries in a `source_health` ledger record. The observatory page
shows which inputs were available at that cycle. Older copies without a
health record show that it was unreported.

An `ok` source supplied parsed data. An unchanged daily actual-load report
still counts, but an empty file does not. A failed source carries its first
failure time in UTC and a count of consecutive failed cycles. A successful
read resets both fields for that source.

If either the official load forecast or actual load is missing for two
consecutive cycles, `python -m observatory.run cycle` finishes writing
the evidence and exits with code 3. The scheduled job verifies and publishes
the ledger before reporting this failure. A single miss or a missing
optional source is visible without failing the job. Always check the issue
time on a forecast or bulletin, as the last copy can survive a failed fetch.

## The ledger

`observatory/ledger.py`. These are the rules, enforced on write and
re-checked by `verify`:

- `written_at < target_time` for every forecast; `issued_at ≤ written_at`.
- Quantiles are non-decreasing in level and finite.
- Each record carries `prev_hash` and its own SHA-256, so editing any past
  line breaks the chain.
- `written_at` never moves backwards.
- Observations: the first-published value is kept. Revisions are appended
  with `revision = n`, and scoring uses `first` by default.
- Governance documents (gate spec, model cards, bulletins) are hashed into
  the same chain.

The scheduled job commits the ledger to the orphan branch
`observatory-ledger`. The git history gives each chain head an independent
public timestamp.

## The uncertainty layer

`observatory/uncertainty.py`. The target is the residual of ERCOT's own
forecast, `actual − official`. One gradient-boosted quantile regressor is
fitted per served quantile, using these features:
lead time, local hour, weekday, month, the forecast level, and the
ensemble's mean and spread. Recent errors count more (180-day half-life),
because the operator's bias drifts. ERCOT over-forecast by a median of about
500–900 MW for most of 2025, and by much less in 2026. Outputs are sorted,
then shifted by online ACI offsets (`observatory/aci.py`). P99.9 comes from a
GPD tail (`observatory/evt.py`).

Bootstrap (`python -m observatory.train`): EIA-930 day-ahead pairs,
2023-01-01 → 2026-12-09, 34,457 rows. The last 90 days were held out and
replayed hour by hour, with ACI fed by observations at least 24 hours old.
**This is a retrospective holdout, not a gate:**

| Quantile | Static model | With ACI (24 h feedback delay) |
|---|---|---|
| P50 | 0.151 | 0.493 |
| P90 | 0.674 | 0.908 |
| P95 | 0.808 | 0.952 |
| P99 | 0.983 | 0.991 |

The static column shows how far a frozen model drifts when the operator's
bias changes. The ACI column shows why the observatory recalibrates online.
Neither replaces the prospective gate.

Bootstrap limits: day-ahead pairs only (lead time fixed at 24 h, no ensemble
spread in history). Per-lead-time behaviour is learned online by ACI, and by
retraining on the ledger's own as-issued pairs once enough are scored
(`--from-ledger`).

## Gate spec 2.0

`observatory/gate_spec.json`, enforced by `observatory/gates.py` and
`observatory/sequential.py`.

- Coverage tolerance scales with the tail: q50 ±0.05, q90 ±0.03, q95 ±0.02,
  q99 ±0.01.
- Gated lead times: 6–24 h and 24–48 h.
- Miss indicators are averaged in 12-hour blocks, and the blocks are treated
  as independent (a stated assumption).
- For each quantile, a betting confidence sequence (Waudby-Smith & Ramdas)
  at α = 0.05. The gate is *pass* when the whole sequence sits inside the
  band, *fail* when it sits entirely outside, and *undecided* otherwise.
  Checking after every observation is valid by construction.
- Skill: a block win rate against `official-plus-static-residual-v1` (ERCOT's
  forecast plus its historical error quantiles), tested the same way.
- At least 30 blocks are required before any pass.

How long a decision takes was computed **before any data**
(`python scripts/gate_v2_power.py`, 200 simulated models per row,
independent hours):

| Quantile | Calibrated model: pass rate · median days | Off by 2× tolerance: fail rate |
|---|---|---|
| q50 ±0.05 | 200/200 · 98 days | 200/200 |
| q90 ±0.03 | 200/200 · 147 days | 200/200 |
| q95 ±0.02 | 200/200 · 217 days | 200/200 |
| q99 ±0.01 | 200/200 · 357 days | 200/200 |

Correlated misses slow this down. The honest statement is that a P99 claim
needs roughly a year of prospective evidence. The page says so instead of
implying otherwise.

## Resource adequacy

`observatory/adequacy.py`. For each hour: margin = ERCOT available capacity
− renewable forecast error − unplanned thermal outages − load. Load
trajectories come from the uncertainty layer through a Gaussian copula with
AR(1) dependence (`observatory/scenarios.py`). Outputs are LOLP, EUE,
LOLE-hours and P(margin < 2,500 / 3,000 MW).

The supply-shock parameters are **stated assumptions** with illustrative
defaults, and they are published with every result. One example is the
expected unplanned outage, which grows with the square of the degrees below
−2 °C. They are to be re-estimated from the observatory's own archive of
ERCOT wind/solar errors and outage reports. The 2,500 / 3,000 MW lines are
comparison points, not ERCOT's alert procedures.

## Arena

See [`arena/README.md`](../arena/README.md). Submissions are JSON files
added by pull request. They are checked by `.github/workflows/arena-check.yml`
and ingested by the next cycle, stamped with the ingestion time. A target
hour that has already started is refused.

## Hindcast theatre

`python -m observatory.hindcast` replays four windows with ERCOT's day-ahead
forecast and archived forecast weather. Each case is labelled `in_sample` or
`out_of_sample` against the model's training span. February 2021 is out of
sample. ERCOT shed load during that event, so recorded demand sat far *below*
its own forecast (for example 52,185 MW against 64,516 MW at
2021-02-15 12:00 UTC). A load-only view cannot see that kind of failure,
which is why the observatory scores the margin.

## Bulletin and feed

Each issue cycle writes `bulletin.json`, `bulletin.md`, `feed.xml` and a
30-entry history. The bulletin hash also enters the ledger, so the warnings
can be scored later.

## Running it

```bash
python -m observatory.train --data ledger-data --start 2023-01-01
python -m observatory.run cycle --data ledger-data --public ledger-data/public --force-issue
python -m observatory.run verify --data ledger-data
python -m observatory.hindcast --data ledger-data --out ledger-data/public/hindcast
NEXT_PUBLIC_OBSERVATORY_URL=<url of ledger-data/public> npm run dev   # then open /observatory
```

`public/observatory/` holds a seed copy of one real cycle (2026-12-12), so
local development uses that copy when `NEXT_PUBLIC_OBSERVATORY_URL` is unset.

## Publishing live cycles

In the repository's **Settings → Pages → Build and deployment**, select
**GitHub Actions** as the source once. After verification and the ledger
commit, the workflow uploads `ledger-data/public` and deploys it to Pages.
A persistent outage fails the reporting job after the outage record is live.

The checked-in Vercel build environment points to
`https://dresdengman.github.io/Grid-Extreme-Risk-Toolkit-GERT-/`.
Run a fresh Vercel build to embed this URL in the browser bundle.

For release acceptance, run the Observatory workflow once. Request its output
with the rebuilt app's origin (scheme and host) in `APP_ORIGIN`:

```bash
curl -i -H "Origin: $APP_ORIGIN" https://dresdengman.github.io/Grid-Extreme-Risk-Toolkit-GERT-/status.json
```

Check for HTTP 200, an `Access-Control-Allow-Origin` of `*` or the app's
origin, and a positive `Cache-Control: max-age` measured in minutes
(divide seconds by 60). Open `/observatory` on the rebuilt app and confirm
in the browser's Network panel that the Pages request succeeds. Compare
the displayed cycle time with `generated_at` in the response and verify
that it is less than 12 hours old.

## Known limits

- The prospective record starts on 2026-12-12. Every gate is `undecided`
  until the confidence sequences resolve, which takes months by the numbers
  above.
- The supply-side model uses assumptions, not yet estimates.
- Snapshot storage grows by about 170 KB of raw bytes per cycle (mostly the
  weather ensemble; less after gzip), roughly 0.1–0.25 GB a year. Move the
  snapshot store to release assets or object storage before it outgrows git.
- Bootstrap training covers one lead time only. Longer leads rely on ACI
  until the ledger can supply training pairs.
