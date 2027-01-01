# Grid Extreme Risk Toolkit (GERT)

**English** · [简体中文](README.zh-CN.md)

<p align="center"><img src="docs/assets/observatory/hero.svg" alt="ERCOT's official seven-day load forecast with GERT's P50 to P99 tail from the first observatory cycle, above a growing hash chain" width="100%"></p>

[![CI](https://github.com/DresdenGman/Grid-Extreme-Risk-Toolkit-GERT-/actions/workflows/ci.yml/badge.svg)](https://github.com/DresdenGman/Grid-Extreme-Risk-Toolkit-GERT-/actions/workflows/ci.yml)
[![Observatory](https://github.com/DresdenGman/Grid-Extreme-Risk-Toolkit-GERT-/actions/workflows/observatory.yml/badge.svg)](https://github.com/DresdenGman/Grid-Extreme-Risk-Toolkit-GERT-/actions/workflows/observatory.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Software DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.23982226.svg)](https://doi.org/10.5281/zenodo.23982226)
[![Dataset DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.22975251.svg)](https://doi.org/10.5281/zenodo.22975251)
[![Live site](https://img.shields.io/badge/live-gert--d.vercel.app-orange)](https://gert-d.vercel.app)

**A public referee for grid tail risk.** ERCOT publishes the most likely load. GERT writes down, *before each hour arrives*, how far past that line demand could plausibly go and what that means for the reserve margin. Then it scores itself, ERCOT's own forecast, simple baselines and anyone else's entry by the same rules, in public, on a hash-chained ledger nobody can quietly edit.

| What GERT does | How it is kept honest |
| --- | --- |
| Puts a calibrated P50 / P90 / P95 / P99 / P99.9 band on top of **ERCOT's official seven-day forecast** | Every forecast is hash-chained into the ledger before its target hour; late entries are refused by code |
| Turns load uncertainty into **reserve-margin risk**: odds of a tight hour, LOLP, expected unserved energy | Raw upstream bytes are stored by SHA-256, so every score can be recomputed from the same inputs |
| Recalibrates online as ERCOT's own bias drifts (adaptive conformal inference) | Calibration gates are confidence sequences, valid at every hour, hashed into the ledger before data |
| Replays historical storms and heat waves, and opens an **arena** for any forecaster | Out-of-sample and in-sample replays are labeled; arena entries face the same gates |

| 216 hours | Gate rejected | 0 independent retests | Two DOIs |
| --- | --- | --- | --- |
| recorded ERCOT hours in the public Historical Lab — every number in the lab tables below can be recomputed from them | `ercot-delta-quantile-v1.4` scored pinball skill **+0.76 to +0.84** and was **rejected** for missing its calibration gates | Community ledger, updated September 25, 2026: 4 organizer-forwarded reports, 2 hands-on core completions, 1 script-assisted walkthrough, 2 feedback-linked changes. Those reports do not establish adoption or learning effectiveness | Software concept DOI [10.5281/zenodo.23982226](https://doi.org/10.5281/zenodo.23982226) (v1.2.0, published 2026-11-05). Dataset DOI [10.5281/zenodo.22975251](https://doi.org/10.5281/zenodo.22975251) (v1, published 2026-09-26) |

The counted public record is the [Community evidence](https://gert-d.vercel.app/community) page. Survey notes in [docs/FEEDBACK.md](docs/FEEDBACK.md) are author-reported, unverified.

## Start here

| If you want to… | Go here | Time |
| --- | --- | --- |
| See today's outlook: the bulletin, the forecast band and the margin odds | The `/observatory` page (`npm run dev`, then open it) and its [RSS feed](public/observatory/feed.xml) | 1 min |
| Understand how the Observatory works, end to end | The tour below and [`docs/OBSERVATORY.md`](docs/OBSERVATORY.md) | ~15 min |
| Enter your own forecast and be scored next to ERCOT and GERT | [`arena/README.md`](arena/README.md) | ~30 min |
| Run the full app (web + API) in your browser, nothing to install | [Open in GitHub Codespaces](https://codespaces.new/DresdenGman/Grid-Extreme-Risk-Toolkit-GERT-) — setup is automatic and ends by recomputing one Historical Lab case as a smoke check; the app then starts on its own — just trust the folder and allow automatic tasks when VS Code asks (no command to type; `bash start.sh` restarts it) | a few min to build |
| Reproduce the Historical Lab calculations yourself | [Colab reproduction notebook](docs/notebooks/README.md) or [reproduction guide](docs/HISTORICAL_LAB.md) | ~15 min |
| Review the evidence, including why the latest model candidate was rejected | [Evidence page](https://gert-d.vercel.app/review) and the [v1.4 decision record](docs/DECISION_RECORD_ERCOT_v1_4.md) | ~10 min |
| Run GERT with a class or group | [20-minute workshop plan](docs/WORKSHOP.md) | 20 min |

## The GERT Observatory, in eight pictures

The v1 story below ends with an honest verdict: a model with real skill was rejected because 96 hours could not show it was calibrated. The Observatory is the answer to that verdict. Instead of one frozen window, it collects prospective evidence every six hours, forever, and lets the evidence decide.

### 1 · One cycle, every six hours

![The observatory cycle: snapshot, observe, learn, issue, adequacy, score, gate, publish](docs/assets/observatory/cycle.svg)

A GitHub Actions job (`.github/workflows/observatory.yml`) runs at 00:40, 06:40, 12:40 and 18:40 UTC:

1. **Snapshot** ERCOT's public reports (seven-day load forecast NP3-561-CD, actual load NP6-345-CD, short-term adequacy NP3-763-CD, wind and solar forecasts) and the Open-Meteo weather ensemble. Every response is gzipped and stored by its SHA-256.
2. **Observe** recorded load. The first published value is kept for scoring; revisions are recorded next to it.
3. **Learn**: adaptive conformal inference (ACI) moves each quantile a little up after a miss and a little down after a hit, per lead time.
4. **Issue** forecasts for 15 lead times from 1 to 168 hours: ERCOT official, GERT, three baselines and any arena entries.
5. **Adequacy**: 4,000 correlated Monte Carlo paths turn the load band into reserve-margin odds.
6. **Score** with pinball loss, coverage, energy and variogram scores, by lead-time bucket.
7. **Gate** with anytime-valid confidence sequences (gate spec 2.0).
8. **Publish** static JSON, a plain-language bulletin and RSS; verify the whole chain; commit to the `observatory-ledger` branch, never to `main`.

No credentials are needed anywhere in the cycle. The first real cycle ran on 2026-12-12 and wrote 63 forecasts, 72 observations and one bulletin; the chain verified.

### 2 · Written down first

![Hash chain: each ledger record carries the hash of the previous record; editing one breaks every later link](docs/assets/observatory/hash-chain.svg)

Preregistration used to be a document someone had to commit in time (the v1.5 record shows how that can go wrong). In the Observatory it is a property of the data structure: a forecast whose target hour has started is rejected, every record carries the hash of the one before it, and `python -m observatory.run verify` fails in CI if a single byte changes. The gate spec itself is the first record in the ledger.

### 3 · Why predict ERCOT's error instead of the load

![Monthly median of ERCOT day-ahead forecast error, 2023 to 2026](docs/assets/observatory/bias-drift.svg)

ERCOT already forecasts load well (mean absolute error about 750 MW a day ahead over 2023–2026). What nobody publishes is a calibrated statement of how wrong that forecast can be. So GERT models the **residual** (actual − official) with gradient-boosted quantile regression on lead time, hour, weekday, month, the official value and the load-weighted temperature ensemble, plus a generalized-Pareto tail for P99.9.

The chart shows the catch: ERCOT's bias drifts. For most of 2025 it over-forecast by a median of 500–900 MW. Any calibration frozen on past data goes stale. That is why the online layer exists:

![Weekly P90 coverage on a 90-day holdout: the frozen model collapses, ACI holds the target](docs/assets/observatory/aci-coverage.svg)

On the last 90 days, held out and replayed hour by hour with a 24-hour feedback delay, ACI brings every quantile back to its target (P50 0.493, P90 0.908, P95 0.952, P99 0.991). This is a retrospective illustration ([`evidence/observatory_bootstrap.json`](evidence/observatory_bootstrap.json)), not a pass of the gate; only the prospective ledger can do that.

### 4 · Margin, not just load

![ERCOT available capacity against GERT load median and P99 over the next week](docs/assets/observatory/adequacy.svg)

A grid fails when supply runs out, not when demand is high. GERT combines its load paths (Gaussian copula with AR(1) dependence across hours) with ERCOT's own **available capacity** from the Short-Term System Adequacy report, wind and solar forecast error and unplanned outages, including a cold-weather outage term. The result is the probability that the reserve margin drops below 2,500 MW or 3,000 MW in any hour, the probability of any shortfall, and expected unserved energy. The supply-side parameters are stated, illustrative assumptions for now, and are listed as such in every output; the archive the cycle builds is what will be used to estimate them.

### 5 · A gate that can be checked every hour

![A 95% confidence sequence for P90 coverage narrowing into the tolerance band; simulated](docs/assets/observatory/confidence-sequence.svg)

v1.4 was judged on one fixed 96-hour window, where even a perfectly calibrated model would have passed only about a quarter of the time. Gate spec 2.0 ([`observatory/gate_spec.json`](observatory/gate_spec.json)) replaces it with **betting confidence sequences** over 12-hour blocks: intervals that stay valid however often you look, so the gate can be read after every hour without inflating false passes. A quantile passes when its whole interval sits inside the tolerance band and fails when it sits outside. Skill is judged the same way, against the official forecast plus a static residual.

![Median days for a calibrated model to pass each coverage gate](docs/assets/observatory/gate-power.svg)

How long that takes was simulated before any data existed ([`scripts/gate_v2_power.py`](scripts/gate_v2_power.py)). A calibrated P50 passes in about three months; a P99 claim needs about a year. A model off by twice the tolerance failed in every simulated run. These are the numbers to hold the project to.

### 6 · Hindcast theatre: what would GERT have said?

![Winter Storm Uri: ERCOT's day-ahead forecast, recorded load and GERT's band in February 2021](docs/assets/observatory/uri-hindcast.svg)

Four historical cases are replayed with the same pipeline, using only information that existed at issue time (EIA-930 day-ahead forecasts and Open-Meteo historical forecasts): Winter Storm Uri (February 2021, out of sample), the January 2024 cold snap, the August 2023 heat and an April 2023 shoulder week (in sample, illustrative). Uri is the lesson: at one hour on 15 February 2021, ERCOT's forecast was 64,516 MW and recorded load only 52,185 MW, because customers were being cut off. A load-only model would score that hour as a large over-forecast. Only the margin view shows it as the failure it was.

### 7 · The arena

![Forecasters submit to the same ledger and are ranked by the same rules](docs/assets/observatory/arena.svg)

Anyone can drop a JSON file of quantile forecasts into [`arena/inbox/`](arena/inbox/) by pull request. The `arena-check` workflow validates it, the next cycle writes it into the ledger (refusing any hour that has already started) and it is scored on the same observations and gates as ERCOT and GERT.

The [leaderboard](arena/README.md#how-you-are-scored) pairs each entry with the fixed reference in its lead-time bucket. **Hours can differ across rows.** Each entry needs at least 24 paired hours to rank. A skill of 10% means its mean pinball loss was 10% lower than the reference's on that entry's own hours.

### 8 · The page

![The /observatory page: status, bulletin, forecast band, reserve-margin odds, gate, arena and hindcast](docs/assets/observatory/shot-observatory-full.png)

`/observatory` reads only the published JSON. It shows the last cycle and chain head, the seven-day bulletin, the official forecast with GERT's band, the tightest hours by margin, the gate state, the arena leaderboard and the hindcasts. Expand **View hourly forecasts** for ERCOT's official load and GERT's P50, P90, P95, P99 and P99.9 in MW. Forecasts and tightest hours use hour endings in US Central time. The copy in [`public/observatory/`](public/observatory/) is the first real cycle; point `NEXT_PUBLIC_OBSERVATORY_URL` at the ledger branch to serve live data.

### What is not done yet

- Every gate reads **UNDECIDED** and will for months. That is the design, not a delay.
- Supply-side parameters (outage size, renewable error) are assumptions until estimated from the archive.
- The serving model was trained on day-ahead pairs only; longer lead times rely on ACI until the ledger has its own pairs to retrain on.
- The arena has no outside entrants yet.

## Where GERT came from: the v1 record

Everything below documents the first generation — the Historical Lab, the v1.4 rejection and the v1.5 evidence-only record. It is unchanged.

### The problem, in one picture

![Recorded ERCOT load, Aug 9–11 2023, against an assumed 80,000 MW capacity](docs/assets/load-curve.png)

In August 2023, Texas electricity demand crossed an 80,000 MW line 21 times in three days. A grid does not fail at the average — it fails at the tail. GERT exists to make that tail visible early: how close an unlikely-but-plausible demand peak comes to the system boundary, what would have to change to stay clear of it, and — just as visibly — when its own forecasting model is not good enough to be trusted with the answer.

## How a candidate earns the right to serve

![Pipeline: real data, features, quantile model, preregistered gates, then either serving or a 503 with a public record](docs/assets/pipeline.png)

Every model candidate is judged against gates that are written down **before** its evaluation window is opened — and the verdict is published either way.

![v1.4 coverage errors against the preregistered 0.030 gate: Q50 passes, Q90, Q95 and Q99 fail](docs/assets/gate-chart.png)

**Latest probabilistic candidate (`ercot-delta-quantile-v1.4`) — rejected for production, by its own predeclared gates** (frozen 96-hour evaluation window; machine-readable evidence in [`evidence/ercot_v1_4_validation.json`](evidence/ercot_v1_4_validation.json), full record in [`docs/DECISION_RECORD_ERCOT_v1_4.md`](docs/DECISION_RECORD_ERCOT_v1_4.md)):

| Gate | Requirement | Observed | Result |
| --- | --- | --- | --- |
| Pinball skill vs frozen seasonal baseline | > 0 at every quantile | +0.76 to +0.84 | Pass |
| Q50 calibration error | ≤ 0.03 | 0.021 | Pass |
| Q90 calibration error | ≤ 0.03 | 0.035 | **Fail** |
| Q95 calibration error | ≤ 0.03 | 0.044 | **Fail** |
| Q99 calibration error | ≤ 0.03 | 0.032 | **Fail** |
| Quantile crossings | 0 | 0 | Pass |

Ninety-six hourly observations is a small sample for tail quantiles — the [tail sample diagnostic](docs/TAIL_SAMPLE_DIAGNOSTIC.md) documents what this window can and cannot resolve. The gates were applied exactly as predeclared: the thresholds were fixed before the evaluation window was opened and were not relaxed after the failure. Until a candidate passes every gate, the validated-backtest endpoint, and the prediction and scenario endpoints in production, return an explicit `503`. A v1.5 candidate (per-quantile recalibration) has been evaluated. Its record is under review in pull request #23 and is not on main. Its [preregistration](docs/PREREGISTRATION_ERCOT_v1_5.md) was committed on 2026-11-05, after the evaluation window closed on 2026-11-01, so it is a retrospective freeze, not a prospective one.

**Statistical power of the gate.** The coverage gate is strict for a 96-hour window. Assuming independent hours, a perfectly calibrated model would pass all four ±0.03 coverage gates in only about 26% of simulated windows (about 23% if the four quantiles are treated as independent; [`scripts/gate_power_simulation.py`](scripts/gate_power_simulation.py)). Hourly load errors are autocorrelated, which lowers this further (about 15% with a latent AR(1) correlation of 0.5 and about 6% at 0.8; these correlation values are illustrative, not estimated). So the v1.4 rejection is weak evidence that the candidate is miscalibrated; it mainly shows that calibration was not demonstrated. The rejection stands as recorded. A possible plan for v1.5, not yet adopted or run: preregister a longer evaluation window, or replace the fixed ±0.03 band with a per-quantile binomial test (with a stated allowance for serial dependence) whose pass rate for a calibrated model is known in advance.

**Baseline scope.** Pinball skill (+0.76 to +0.84) is measured only against a frozen month×hour seasonal baseline. The candidate predicts a one-hour change from the latest observed load, so a persistence (last-hour) baseline is the more demanding comparison, and it has not been reported yet. The hourly load for the v1.4 evaluation window is not committed to this repository, so it cannot be computed from repository data alone; this is a known gap.

## Historical Lab — the part anyone can run today

![Gap energy above 80,000 MW under 0%, 5%, and 6.393% uniform demand reduction, summer 2023](docs/assets/scenario-chart.png)

**Historical Lab (public, no credentials needed)** — 216 observed hourly ERCOT native-load values across three 72-hour windows (Aug 9–11 2023, Apr 10–12 2023, Feb 14–16 2021). Reference check for one case (`summer-2023`, 72 h, assumed capacity 80,000 MW), recomputed with the repo's independent Python checker (`scripts/verify_historical_report.py`):

| Setting | Hours above capacity | Gap energy | Minimum uniform reduction to clear the peak |
| --- | --- | --- | --- |
| 0% reduction | 21 | 66,683 MWh | 6.393% |
| 5% reduction | 7 | 4,458 MWh | 6.393% |

All figures in this table (21 h, 66,683 MWh, 7 h, 4,458 MWh) come from the 72 summer-2023 hours only, not from all 216 hours. The minimum uniform reduction is a property of the recorded peak (85,464 MW) against the assumed capacity, so it is identical in both rows by definition.

[Open the working lab](https://gert-d.vercel.app/history) ·
[Review it in 10 minutes](https://gert-d.vercel.app/review) ·
[Reproduce the calculations](docs/HISTORICAL_LAB.md) ·
[Run a 20-minute workshop](docs/WORKSHOP.md) ·
[Community evidence](https://gert-d.vercel.app/community) ·
[Author-reported survey notes](docs/FEEDBACK.md)

Select a case, set an assumed capacity and a uniform load reduction, compare outcomes, then export the hourly CSV and a JSON report with sources, assumptions, and checksums. This is deterministic historical analysis: capacity and interventions are counterfactual assumptions, and the calculated gap energy is not a probabilistic forecast, expected unserved energy, or realized savings. Reviewers can use the Historical Lab without credentials or a model server.

## Author-reported survey notes

The chart and quotation below come from the author's own summary of the two sessions the author ran; they are unverified. Raw responses are not in this repository. The public count of trials is the Community evidence page, not this chart.

![Mean participant ratings from the author-reported summary: overall 4.33, engaging 4.23, instructions 4.11, checker ease 3.89 of 5](docs/assets/feedback-chart.png)

> "The checker tool's validation logic felt like a black box; it was hard to deduce why an hour with 94% peak demand was graded incorrect."
> — quoted with consent in the author-reported summary ([full note](docs/FEEDBACK.md))

That criticism was acted on in the open: the checker now explains every rejection field by field — expected value, submitted value, difference, and the likely cause — and the lab page works a real example end to end before asking anyone to trust it.

## See it

The Historical Lab, running on the bundled 216-hour dataset — assumptions on the left, the crossing chart and the three headline numbers on the right, then a worked example that shows every step of one hour's arithmetic:

![The Historical Lab: summer 2023 case at 80,000 MW assumed capacity and 5% reduction — 21 to 7 hours above capacity, 4,458 MWh gap energy, 6.39% needed to clear the peak](docs/assets/shot-lab.png)

<table>
<tr>
<td width="50%"><img src="docs/assets/shot-monitor.png" alt="Live Monitor with the prediction layer gated: model labeled REJECTED, AWAITING MODEL, no forecast substituted"></td>
<td width="50%"><img src="docs/assets/shot-review.png" alt="Review and Reproduce page: Try it. Check it. Challenge it."></td>
</tr>
<tr>
<td><b>Live Monitor.</b> The gate is visible in the product itself: the candidate is labeled REJECTED, the signal reads AWAITING MODEL, and no forecast is substituted or fabricated while the service is unavailable.</td>
<td><b>Review &amp; Reproduce.</b> The standing invitation: a five-minute counterexample, a guided 10-minute review, and full reproduction without the website.</td>
</tr>
</table>

## Public product state

- **Official operating context:** the backend can retrieve current ERCOT load and adequacy data with server-side ERCOT credentials.
- **Weather context:** live weather is retrieved from external public sources with timestamps and provenance.
- **Probabilistic model:** the latest `ercot-delta-quantile-v1.4` candidate is **rejected for production**. It demonstrated positive pinball skill at every reported quantile, but missed the predeclared ±3 percentage-point calibration tolerance at Q90, Q95, and Q99 on the frozen 96-hour evaluation window.
- **Production behavior:** an artifact counts as production-validated only if its metadata is labelled `validated_production` **and** its stored `metrics.json` passes the coverage gate (absolute error ≤ 0.03 at P50/P90/P95/P99), re-checked when the server serves a request; the label alone is not enough. `GET /backtest` applies this check in every `APP_ENV`. `POST /predict` and `POST /scenario` apply it only when `APP_ENV=production`; in `development` and `test` they also serve unvalidated artifacts and the stub. A refused request returns `503` with the reason.
- **Evidence:** sanitized candidate results remain public through `GET /model/evidence` and the Evidence page.
- **Presentation mode:** `?demo=1` is an explicit simulated mode for interface demonstrations. Live mode never falls back to simulated predictions after an error.

> GERT is research and decision-support software, not autonomous grid control. Unvalidated, simulated, fallback, and unavailable states are labeled and never silently promoted to production authority.

The release contract and promotion gates are documented in [`docs/PRODUCT_RELEASE_ACCEPTANCE.md`](docs/PRODUCT_RELEASE_ACCEPTANCE.md).

## Product surfaces

| Surface | Purpose | Authority |
| --- | --- | --- |
| Live Monitor | Official load, capacity context, weather, timestamps, and provenance | Operational context |
| Scenario Lab | Perturb weather and physical drivers through the active model contract | Gated until model validation |
| Event Replay | Explain how tail pressure can evolve during an extreme event | Labeled educational reconstruction |
| Evidence | Publish skill, coverage, promotion gates, provenance, and limitations | Versioned observed evidence |
| Observatory | Official forecast with GERT's band, reserve-margin odds, gates, arena and hindcasts from the ledger | Prospective record; gates undecided until evidence accrues |


## Mathematical core

GERT models a conditional distribution rather than only a conditional mean. For quantile level `q`, training minimizes pinball loss:

```text
Lq(y, y_hat) = max(q(y - y_hat), (q - 1)(y - y_hat))
```

The current research path predicts one-hour load change relative to the latest official load anchor and reconstructs ordered P50/P90/P95/P99 levels. Promotion requires all frozen gates to pass:

1. Positive pinball skill against the frozen month-hour baseline at every served quantile.
2. Absolute empirical-coverage error no greater than `0.03` at P50/P90/P95/P99.
3. Quantile-crossing rate no greater than `0.05`.
4. Finite outputs and serving features available at prediction time.
5. An immutable metadata, evaluation, and evidence bundle.

A failed candidate remains research evidence; thresholds are not changed after the evaluation window is observed.

## Architecture

```text
ERCOT Public API ─┐
                  ├─ FastAPI evidence + data layer ── Next.js product UI
Weather sources ──┘               │
                                  ├─ artifact validation gate
                                  ├─ risk and scenario services
                                  └─ SQLite/PostgreSQL persistence
```

- **Frontend:** Next.js 16, React 18, TypeScript, Tailwind CSS, Recharts.
- **Backend:** FastAPI, Pydantic 2, SQLAlchemy 2, NumPy/SciPy/scikit-learn.
- **Public release:** Vercel Next.js frontend with same-origin `/api/gert` runtime. Historical analysis runs entirely in the browser. FastAPI/Railway remains a separate supported deployment path.
- **Security:** explicit production CORS, request IDs, rate limits, no-store API responses, browser security headers, non-root container, and server-only credentials.

## Local development

To run the public Historical Lab alone:

```bash
npm ci
npm run dev
```

No ERCOT credentials, Python environment, or running backend are required for
that workflow. The optional separate backend setup is below.

Requirements:

- Node.js 22+
- Python 3.12+

```bash
git clone https://github.com/DresdenGman/Grid-Extreme-Risk-Toolkit-GERT-.git
cd Grid-Extreme-Risk-Toolkit-GERT-

npm ci
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt -r requirements-training.txt

cp .env.example .env
```

Run the backend and frontend in separate terminals:

```bash
APP_ENV=development MODEL_BACKEND=stub ./.venv/bin/uvicorn api.app:app --reload --port 8000
NEXT_PUBLIC_API_URL=http://localhost:8000 NEXT_PUBLIC_DATA_MODE=live npm run dev
```

Open `http://localhost:3000`; API documentation is at `http://localhost:8000/docs`.

The stub is available for development, but production deliberately refuses stub predictions. To run a real artifact, set `MODEL_BACKEND=real` and `MODEL_ARTIFACT_DIR` to a validated artifact directory.

## Configuration

Backend secrets belong only in Railway or a local ignored environment file. Never expose them with a `NEXT_PUBLIC_` prefix. The backend loads `.env` from the repository root at startup; variables already set in the process environment take precedence, and a missing file leaves defaults unchanged.

| Variable | Purpose |
| --- | --- |
| `APP_ENV` | `development`, `test`, or `production` |
| `ALLOWED_ORIGINS` | Comma-separated exact frontend origins |
| `DATABASE_URL` | SQLite or PostgreSQL connection string |
| `MODEL_BACKEND` | `stub` or `real` |
| `MODEL_ARTIFACT_DIR` | Required for `MODEL_BACKEND=real` |
| `ERCOT_API_USERNAME` | ERCOT Public API credential, backend only |
| `ERCOT_API_PASSWORD` | ERCOT Public API credential, backend only |
| `ERCOT_API_SUBSCRIPTION_KEY` | ERCOT subscription key, backend only |
| `NEXT_PUBLIC_API_URL` | Public backend base URL compiled into the frontend |
| `NEXT_PUBLIC_DATA_MODE` | `live` for public use; `demo` only for explicit presentation builds |

See [`.env.example`](.env.example) for the full template.

## Verification

```bash
# Backend and model contracts
./.venv/bin/python -m pytest -q

# Frontend
npm run lint
npm run test:frontend
npm run build

# Dependency security
npm audit --audit-level=high
./.venv/bin/pip-audit -r requirements.txt --progress-spinner off

# Container
docker build -t gert-backend .

# Observatory: train the bootstrap model (keyless EIA-930 bulk files, ~10 min),
# run one live cycle into a scratch directory, then verify the chain
./.venv/bin/python -m observatory.train --data ledger-data --start 2023-01-01
./.venv/bin/python -m observatory.run cycle --data ledger-data --public ledger-data/public --force-issue
./.venv/bin/python -m observatory.run verify --data ledger-data

# Rebuild the README figures from committed data
./.venv/bin/python scripts/build_readme_figures.py
```

On 2026-12-21, with the Observatory added: 173 backend and 89 frontend tests passed, and the production build listed `/observatory`.

CI repeats the tests, typecheck, dependency audits, production build, container readiness, production stub gate, CORS checks, and security-header checks.

## API truth-state endpoints

- `GET /health` — process liveness and active backend label.
- `GET /ready` — database readiness.
- `GET /status` — public capability state without configuration or secrets.
- `GET /model/evidence` — versioned sanitized candidate evaluation.
- `GET /load/current?region=ERCOT_SYSTEM` — current operating context.
- `POST /predict` — probabilistic inference; returns `503` when `APP_ENV=production` and no artifact passes the label-and-metrics gate.
- `GET /backtest` — validated backtest; returns `503` in every environment unless the artifact passes the label-and-metrics gate.

## Citation

Grid Extreme Risk Toolkit (GERT).

- Software concept DOI: [10.5281/zenodo.23982226](https://doi.org/10.5281/zenodo.23982226) (v1.2.0, published 2026-11-05).
- Dataset DOI: [10.5281/zenodo.22975251](https://doi.org/10.5281/zenodo.22975251) (v1, published 2026-09-26).
- Automated tests passing on 2026-12-05: 147 backend and 83 frontend.

## License

MIT
